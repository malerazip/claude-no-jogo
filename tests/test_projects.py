"""Per-game projects and per-game conversations."""

import json
import os

from decky_llm import chat as chat_mod
from decky_llm.chat import ChatSession
from decky_llm.conversations import ConversationStore
from decky_llm.projects import Projects, folder_name
from decky_llm.providers import Reply
from decky_llm.settings import Settings

POE = {"name": "Path of Exile 2", "appid": 2694490, "steam": True}
WITCHER = {"name": "The Witcher 3: Wild Hunt", "appid": 292030, "steam": True}
STARTERS = os.path.join(os.path.dirname(__file__), "..", "starters")


class FakeProvider:
    def __init__(self, reply="Ok."):
        self.reply = reply
        self.calls = []

    def complete(self, system, messages):
        self.calls.append({"system": system, "messages": messages})
        return Reply(text=self.reply, model="fake", provider="Fake", session_id="sess-1")


def test_folder_name_is_readable_and_safe():
    assert folder_name(WITCHER) == "The Witcher 3 Wild Hunt"
    assert folder_name({"name": "../../etc"}) == ".. etc"
    assert folder_name({"name": ".."}) is None
    assert folder_name(None) is None


def test_new_game_gets_template_and_folders(tmp_path):
    projects = Projects(str(tmp_path), STARTERS)
    path = projects.dir_for({"name": "Hollow Knight", "appid": 367520, "steam": True})
    assert os.path.isfile(os.path.join(path, "instrucoes.md"))
    assert os.path.isdir(os.path.join(path, "arquivos"))
    # The untouched template is not sent as instructions.
    assert projects.instructions({"name": "Hollow Knight", "appid": 367520}) == ""


def test_starter_project_is_copied_for_poe(tmp_path):
    projects = Projects(str(tmp_path), STARTERS)
    info = projects.info(POE)
    assert "Spirit Walker" in info["instructions"]
    assert info["tier"] == "balanced"
    assert "poe2db.tw" in info["sites"]
    assert any(f["name"] == "guia-da-build.md" for f in info["files"])
    with open(projects.memory_path(POE), encoding="utf-8") as handle:
        assert "Clamor Oponente" in handle.read()


def test_witcher_starter_matches_by_app_id(tmp_path):
    projects = Projects(str(tmp_path), STARTERS)
    assert "placa de teleporte" in projects.instructions(WITCHER)
    assert projects.config(WITCHER)["tier"] == "fast"


def test_context_inlines_text_files_for_api_and_lists_paths_for_claude_code(tmp_path):
    projects = Projects(str(tmp_path), STARTERS)
    api_block = projects.context_block(POE, can_read_files=False)
    cc_block = projects.context_block(POE, can_read_files=True)
    assert "Tame Beast" in api_block
    assert "guia-da-build.md" in cc_block and "Tame Beast" not in cc_block


def test_bad_config_is_ignored(tmp_path):
    projects = Projects(str(tmp_path))
    path = projects.dir_for(POE)
    with open(os.path.join(path, "projeto.json"), "w") as handle:
        handle.write("{not json")
    assert projects.config(POE) == {}
    with open(os.path.join(path, "projeto.json"), "w") as handle:
        json.dump({"sites": ["ok.com", "javascript:alert(1)"], "modelo": "???"}, handle)
    assert projects.config(POE) == {"sites": ["ok.com"], "tier": ""}


def test_store_saves_lists_and_prunes(tmp_path):
    store = ConversationStore(str(tmp_path))
    store.save("1000000000001", [{"role": "user", "text": "Qual cetro?"}], "s1")
    store.save("1000000000002", [{"role": "user", "text": "Onde fica o chefe?"}], None)
    items = store.list()
    assert [i["title"] for i in items][0] in ("Onde fica o chefe?", "Qual cetro?")
    assert store.load("1000000000001")["claude_session"] == "s1"


def _session(tmp_path):
    settings = Settings(str(tmp_path / "settings"))
    settings.load()
    settings.update({"provider": "anthropic", "anthropic": {"api_key": "sk-test"}})
    projects = Projects(str(tmp_path / "Jogos"), STARTERS)
    return ChatSession(settings, str(tmp_path / "runtime"), projects=projects)


def test_switching_games_keeps_each_conversation(tmp_path, monkeypatch):
    session = _session(tmp_path)
    provider = FakeProvider("Resposta PoE.")
    monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: provider)

    session.ask("Pergunta no PoE", "fast", POE)
    assert session.history()[-1]["text"] == "Resposta PoE."

    provider.reply = "Resposta Witcher."
    session.ask("Pergunta no Witcher", "fast", WITCHER)
    assert [t["text"] for t in session.history()] == ["Pergunta no Witcher", "Resposta Witcher."]

    result = session.sync_game(POE)
    assert result["switched"] and result["resumed"]
    assert [t["text"] for t in session.history()] == ["Pergunta no PoE", "Resposta PoE."]
    # The Claude Code session id came back with the conversation.
    assert session._claude_code_session == "sess-1"


def test_no_game_keeps_current_conversation(tmp_path, monkeypatch):
    session = _session(tmp_path)
    monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: FakeProvider())
    session.ask("Oi", "fast", POE)
    assert session.sync_game(None)["switched"] is False
    assert len(session.history()) == 2


def test_new_conversation_and_reopen_old(tmp_path, monkeypatch):
    session = _session(tmp_path)
    monkeypatch.setattr(chat_mod, "build_provider", lambda *a, **k: FakeProvider())
    session.ask("Primeira", "fast", POE)
    first = session.conversation_id
    session.reset()
    session.ask("Segunda", "fast", POE)

    listed = session.list_conversations()
    assert len(listed["conversations"]) == 2
    opened = session.open_conversation(first)
    assert opened["history"][0]["text"] == "Primeira"


def test_project_rules_files_sites_and_tier_reach_the_provider(tmp_path, monkeypatch):
    session = _session(tmp_path)
    captured = {}

    def build(config, timeout=90):
        captured.update(config)
        return provider

    provider = FakeProvider()
    monkeypatch.setattr(chat_mod, "build_provider", build)
    session.ask("Qual gema?", None, POE)

    assert "Instruções do jogador para Path of Exile 2" in provider.calls[0]["system"]
    assert "Tame Beast" in provider.calls[0]["messages"][-1]["text"]
    assert captured["tier"] == "balanced"
    assert captured["guides"]["sites"][0] == "poe2db.tw"
