"""Path of Building 2 for Claude, through an MCP server on the Deck.

The server is Path of Assistant's MCP mode (MIT, github.com/ariftahab/
path-of-assistant), pinned to the commit that was reviewed. It runs a headless
copy of Path of Building 2, so build numbers (DPS, life, resistances) come
from PoB2 itself. Everything lives in the plugin's own folder and is set up
without a password:

    pob2/uv/uv                 Astral's uv, to get Python and the packages
    pob2/venv/                 Python 3.12 with the server's packages
    pob2/poa/backend/          the server
    pob2/pob2/src/             Path of Building 2's Lua source (calculations)
    pob2/lib/libluajit-5.1.so.2  LuaJIT, built for the plugin (bundled)
    pob2/mcp.json              the config handed to Claude Code

Every download is pinned and checked against a known SHA-256. Live trade
price checks stay off (the server's default).

Nothing here imports `decky`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
import urllib.request
from typing import Any, Dict, List, Optional

from .errors import DeckyLLMError
from .capture import host_env
from .http import _shared_context
from .log import logger

SERVER_NAME = "pob2"

UV_URL = (
    "https://github.com/astral-sh/uv/releases/download/0.14.0/"
    "uv-x86_64-unknown-linux-gnu.tar.gz"
)
UV_SHA256 = "5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9"

POA_COMMIT = "7a5cb2a749dec841b3371698efbb8bad54aa9b8f"
POA_URL = f"https://codeload.github.com/ariftahab/path-of-assistant/tar.gz/{POA_COMMIT}"
POA_SHA256 = "7f03300fc2f76fd57a5afa753b1bc89c6a1eec0c45048761275d75f1f9e2aa7a"

POB2_TAG = "v2.49.3"
POB2_URL = (
    "https://codeload.github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/"
    f"tar.gz/refs/tags/{POB2_TAG}"
)
POB2_SHA256 = "67836d822c82555618a09c5161ad9a91e79e84de167963a96d21a570b086e896"

#: What the server's MCP mode imports (read from its source, see NOTICE.md).
PACKAGES = [
    "mcp>=1.2.0", "httpx>=0.28.0", "pydantic>=2.10.0", "pydantic-settings>=2.7.0",
    "fastapi>=0.115.0", "redis>=5.2.0", "numpy>=1.26", "pillow>=10.3",
]

BUILD_LINK = re.compile(r"^https?://(www\.)?(pobb\.in|pastebin\.com)/[A-Za-z0-9_\-/]{3,64}$")

#: Added to the question when PoB2 is on for this game.
GUIDE = (
    "[Path of Building 2 ligado: ferramentas mcp__pob2__*]\n"
    "{build}"
    "Antes de recomendar item, gema, runa ou passiva, calcule com as ferramentas do PoB2 "
    "(importe a build com poe2_import_pob uma vez por conversa; para itens da tela, "
    "compare o antes e depois). Diga os números que o PoB2 calculou (DPS, vida, "
    "escudo de energia, resistências). Se uma ferramenta falhar, diga isso e siga sem ela."
)


class PobError(DeckyLLMError):
    code = "pob2"


def valid_build_link(link: str) -> bool:
    return bool(BUILD_LINK.match((link or "").strip()))


class Pob2:
    def __init__(self, root: str, bundled_lib: str) -> None:
        self.root = root
        self.bundled_lib = bundled_lib
        self._lock = threading.Lock()
        self._job: Dict[str, Any] = {"running": False, "step": "", "progress": 0, "error": ""}

    # -- paths ------------------------------------------------------------

    def _p(self, *parts: str) -> str:
        return os.path.join(self.root, *parts)

    @property
    def python(self) -> str:
        return self._p("venv", "bin", "python")

    @property
    def server(self) -> str:
        return self._p("poa", "backend", "mcp_server.py")

    @property
    def config_path(self) -> str:
        return self._p("mcp.json")

    def installed(self) -> bool:
        return all(
            os.path.isfile(path)
            for path in (
                self.python,
                self.server,
                self._p("pob2", "src", "Launch.lua"),
                self._p("lib", "libluajit-5.1.so.2"),
                self.config_path,
            )
        )

    def status(self) -> Dict[str, Any]:
        return {"installed": self.installed(), "job": dict(self._job), "root": self.root}

    def server_env(self) -> Dict[str, str]:
        return {
            "POB2_INSTALL_DIR": self._p("pob2"),
            "POB2_LUAJIT_LIB": self._p("lib", "libluajit-5.1.so.2"),
            "TRADE_PRICE_CHECK_ENABLED": "false",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    # -- install ------------------------------------------------------------

    def install(self) -> Dict[str, Any]:
        with self._lock:
            if self._job["running"]:
                return dict(self._job)
            self._job = {"running": True, "step": "Começando", "progress": 0, "error": ""}
        threading.Thread(target=self._install, daemon=True).start()
        return dict(self._job)

    def _set(self, **values: Any) -> None:
        self._job.update(values)

    def _install(self) -> None:
        try:
            os.makedirs(self.root, exist_ok=True)
            uv = self._p("uv", "uv")
            if not os.path.isfile(uv):
                archive = self._p("uv.tar.gz")
                self._download(UV_URL, archive, "Baixando o instalador de Python (17 MB)", UV_SHA256)
                self._extract(archive, self._p("uv"), strip=1, keep=lambda name: name in ("uv",))
                os.unlink(archive)
                os.chmod(uv, 0o755)
            if not os.path.isfile(self.server):
                archive = self._p("poa.tar.gz")
                self._download(POA_URL, archive, "Baixando o servidor do PoB2 (51 MB)", POA_SHA256)
                self._set(step="Instalando o servidor do PoB2")
                shutil.rmtree(self._p("poa"), ignore_errors=True)
                self._extract(
                    archive, self._p("poa"), strip=1,
                    keep=lambda name: name.startswith("backend/")
                    and not name.startswith(("backend/tests/", "backend/evals/")),
                )
                os.unlink(archive)
            if not os.path.isfile(self._p("pob2", "src", "Launch.lua")):
                archive = self._p("pob2.tar.gz")
                self._download(POB2_URL, archive, "Baixando o Path of Building 2 (230 MB)", POB2_SHA256)
                self._set(step="Instalando o Path of Building 2")
                shutil.rmtree(self._p("pob2"), ignore_errors=True)
                self._extract(
                    archive, self._p("pob2"), strip=1,
                    keep=lambda name: name.startswith(("src/", "runtime/lua/")),
                )
                os.unlink(archive)
            os.makedirs(self._p("lib"), exist_ok=True)
            shutil.copyfile(self.bundled_lib, self._p("lib", "libluajit-5.1.so.2"))
            if not os.path.isfile(self.python):
                self._set(step="Preparando o Python", progress=0)
                self._uv(["venv", "--python", "3.12", self._p("venv")])
            self._set(step="Instalando os pacotes do servidor", progress=0)
            self._uv(["pip", "install", "--python", self.python, *PACKAGES])
            self.write_config()
            shutil.rmtree(self._p("cache"), ignore_errors=True)
            self._set(running=False, step="Path of Building 2 pronto", progress=100)
        except Exception as exc:  # noqa: BLE001 - reported through status()
            logger.warning("decky-llm: PoB2 setup failed: %s", exc)
            message = exc.message if isinstance(exc, DeckyLLMError) else (
                f"Falhou: {exc}. Confira a internet do Deck e tente de novo."
            )
            self._set(running=False, step="Falhou", error=message)

    def _uv(self, args: List[str]) -> None:
        env = host_env()
        env.update({
            "UV_CACHE_DIR": self._p("cache"),
            "UV_PYTHON_INSTALL_DIR": self._p("python"),
            "UV_NO_CONFIG": "1",
            # Real copies, so the download cache can be deleted afterwards.
            "UV_LINK_MODE": "copy",
        })
        proc = subprocess.run(
            [self._p("uv", "uv"), *args], capture_output=True, text=True,
            timeout=900, env=env, check=False,
        )
        if proc.returncode != 0:
            raise PobError("A instalação do Python falhou.", detail=proc.stderr[-800:])

    def _download(self, url: str, target: str, label: str, sha256: str) -> None:
        partial = target + ".part"
        digest = hashlib.sha256()
        self._set(step=label, progress=0)
        request = urllib.request.Request(url, headers={"User-Agent": "claude-no-jogo"})
        with urllib.request.urlopen(request, timeout=60, context=_shared_context()) as response, open(partial, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if total:
                    self._set(progress=int(done * 100 / total))
        if digest.hexdigest() != sha256:
            os.unlink(partial)
            raise PobError("O arquivo baixado não confere (checksum).", detail=url)
        os.replace(partial, target)

    @staticmethod
    def _extract(archive: str, dest: str, strip: int, keep) -> None:
        """Unpack the members `keep` accepts, minus `strip` leading folders,
        refusing links and anything that would land outside `dest`."""
        root = os.path.realpath(dest)
        os.makedirs(root, exist_ok=True)
        with tarfile.open(archive) as tar:
            for member in tar:
                parts = member.name.split("/")[strip:]
                name = "/".join(parts)
                if not name or not keep(name):
                    continue
                if member.issym() or member.islnk() or member.isdev():
                    continue
                target = os.path.realpath(os.path.join(root, name))
                if not target.startswith(root + os.sep):
                    raise PobError("Arquivo inesperado no pacote.", detail=member.name)
                if member.isdir():
                    os.makedirs(target, exist_ok=True)
                    continue
                if not member.isfile():
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    continue
                with source, open(target, "wb") as out:
                    shutil.copyfileobj(source, out)
                os.chmod(target, 0o755 if member.mode & 0o111 else 0o644)

    def write_config(self) -> str:
        config = {
            "mcpServers": {
                SERVER_NAME: {
                    "command": self.python,
                    "args": [self.server],
                    "env": self.server_env(),
                }
            }
        }
        with open(self.config_path, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2)
        return self.config_path

    # -- check ----------------------------------------------------------------

    def check(self, timeout: float = 60) -> Dict[str, Any]:
        """Start the server, ask for its tools over MCP, stop it."""
        if not self.installed():
            raise PobError("O Path of Building 2 ainda não foi instalado.")
        tools = list_tools([self.python, self.server], {**host_env(), **self.server_env()}, timeout)
        return {"ok": True, "tools": len(tools), "names": tools[:30]}


def list_tools(command: List[str], env: Dict[str, str], timeout: float = 60) -> List[str]:
    """A minimal MCP stdio client: initialize, then tools/list."""
    proc = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, env=env,
    )
    timer = threading.Timer(timeout, proc.kill)
    timer.start()
    try:
        def send(message: Dict[str, Any]) -> None:
            assert proc.stdin is not None
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()

        def receive(wanted_id: int) -> Dict[str, Any]:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if message.get("id") == wanted_id:
                    return message
            stderr = proc.stderr.read()[-800:] if proc.stderr else ""
            raise PobError("O servidor do PoB2 fechou sem responder.", detail=stderr)

        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "claude-no-jogo", "version": "1"},
        }})
        if "error" in receive(1):
            raise PobError("O servidor do PoB2 recusou a conexão.")
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        reply = receive(2)
        tools = reply.get("result", {}).get("tools", [])
        return [tool.get("name", "") for tool in tools if isinstance(tool, dict)]
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
