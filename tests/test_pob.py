"""Path of Building 2 wiring: install helpers, MCP check, Claude Code flags."""

import io
import json
import os
import sys
import tarfile

import pytest

from decky_llm import chat as chat_mod
from decky_llm.chat import ChatSession
from decky_llm.claude_code import ClaudeCodeProvider
from decky_llm.pob import Pob2, PobError, list_tools, valid_build_link
from decky_llm.projects import Projects
from decky_llm.providers import Reply
from decky_llm.settings import Settings

POE = {"name": "Path of Exile 2", "appid": 2694490, "steam": True}
STARTERS = os.path.join(os.path.dirname(__file__), "..", "starters")

STUB_SERVER = r'''
import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "stub", "version": "1"}}}), flush=True)
    elif msg.get("method") == "tools/list":
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{"name": "poe2_import_pob"}, {"name": "poe2_tree_path"}]}}), flush=True)
'''


def test_build_links():
    assert valid_build_link("https://pobb.in/AbCd123")
    assert valid_build_link("https://pastebin.com/xYz789")
    assert not valid_build_link("https://evil.com/AbCd123")
    assert not valid_build_link("javascript:alert(1)")
    assert not valid_build_link("")


def _tar(path, members):
    with tarfile.open(path, "w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith("uv") else 0o644
            tar.addfile(info, io.BytesIO(data))


def test_extract_strips_filters_and_refuses_escape(tmp_path):
    archive = tmp_path / "a.tar.gz"
    _tar(archive, {
        "repo-123/backend/mcp_server.py": b"x",
        "repo-123/backend/tests/t.py": b"x",
        "repo-123/frontend/app.js": b"x",
    })
    out = tmp_path / "out"
    Pob2._extract(str(archive), str(out), 1,
                  lambda n: n.startswith("backend/") and not n.startswith("backend/tests/"))
    assert (out / "backend" / "mcp_server.py").is_file()
    assert not (out / "backend" / "tests").exists()
    assert not (out / "frontend").exists()

    evil = tmp_path / "evil.tar.gz"
    _tar(evil, {"repo/../../escape.txt": b"x"})
    with pytest.raises(PobError):
        Pob2._extract(str(evil), str(tmp_path / "out2"), 1, lambda n: True)


def test_list_tools_speaks_mcp(tmp_path):
    stub = tmp_path / "stub.py"
    stub.write_text(STUB_SERVER)
    names = list_tools([sys.executable, "-I", str(stub)], dict(os.environ), timeout=20)
    assert names == ["poe2_import_pob", "poe2_tree_path"]


def test_list_tools_reports_a_dead_server(tmp_path):
    with pytest.raises(PobError, match="fechou"):
        list_tools([sys.executable, "-I", "-c", "import sys; sys.stderr.write('boom')"], dict(os.environ), 20)


def _fake_install(root):
    pob = Pob2(str(root), "/dev/null")
    for rel in ("venv/bin/python", "poa/backend/mcp_server.py", "pob2/src/Launch.lua", "lib/libluajit-5.1.so.2"):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    pob.write_config()
    return pob


def test_config_points_at_the_server_with_trade_checks_off(tmp_path):
    pob = _fake_install(tmp_path / "pob2")
    assert pob.installed()
    data = json.loads(open(pob.config_path).read())["mcpServers"]["pob2"]
    assert data["command"].endswith("venv/bin/python")
    assert data["env"]["TRADE_PRICE_CHECK_ENABLED"] == "false"
    assert data["env"]["POB2_LUAJIT_LIB"].endswith("libluajit-5.1.so.2")


def test_claude_code_gets_only_the_pob_server():
    with_mcp = ClaudeCodeProvider({"model": "sonnet", "guides": {"enabled": True, "sites": []},
                                   "mcp_config": "/x/mcp.json"}).command("claude", "s", [{"role": "user", "text": "oi"}], None)
    assert with_mcp[with_mcp.index("--mcp-config") + 1] == "/x/mcp.json"
    assert "--strict-mcp-config" in with_mcp
    assert "mcp__pob2" in with_mcp[with_mcp.index("--allowedTools") + 1]
    assert "--disallowedTools" not in with_mcp

    without = ClaudeCodeProvider({"model": "sonnet", "guides": {"enabled": True, "sites": []}}).command(
        "claude", "s", [{"role": "user", "text": "oi"}], None)
    assert "--mcp-config" not in without
    assert without[without.index("--disallowedTools") + 1] == "mcp__*"


def test_chat_turns_pob_on_for_poe_with_claude_code(tmp_path, monkeypatch):
    settings = Settings(str(tmp_path / "settings"))
    settings.load()
    projects = Projects(str(tmp_path / "Jogos"), STARTERS)
    pob = _fake_install(tmp_path / "pob2")
    session = ChatSession(settings, str(tmp_path / "runtime"), projects=projects, pob=pob)
    projects.update_config(POE, {"pob2": True, "build_pob": "https://pobb.in/AbCd123"})
    captured = {}

    class P:
        def complete(self, system, messages):
            captured["text"] = messages[-1]["text"]
            return Reply(text="ok", model="sonnet", provider="Claude Code")

    def build(config, timeout=90):
        captured["config"] = config
        return P()

    monkeypatch.setattr(chat_mod, "build_provider", build)
    session.ask("Qual cetro?", None, POE)

    assert captured["config"]["mcp_config"] == pob.config_path
    assert captured["config"]["max_turns"] >= 14
    assert "https://pobb.in/AbCd123" in captured["text"]
    assert "mcp__pob2" in captured["text"]


def test_chat_leaves_pob_off_for_api_provider(tmp_path, monkeypatch):
    settings = Settings(str(tmp_path / "settings"))
    settings.load()
    settings.update({"provider": "anthropic", "anthropic": {"api_key": "sk-test"}})
    projects = Projects(str(tmp_path / "Jogos"), STARTERS)
    session = ChatSession(settings, str(tmp_path / "runtime"), projects=projects,
                          pob=_fake_install(tmp_path / "pob2"))
    captured = {}

    def build(config, timeout=90):
        captured["config"] = config
        class P:
            def complete(self, s, m):
                return Reply(text="ok", model="x", provider="X")
        return P()

    monkeypatch.setattr(chat_mod, "build_provider", build)
    session.ask("Oi", None, POE)
    assert "mcp_config" not in captured["config"]
