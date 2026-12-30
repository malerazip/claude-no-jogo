"""Decky Loader entry point for Decky LLM.

This file is the only place that imports `decky`. It is a thin adapter: it
resolves Decky's directories, wires them into the backend package under
`py_modules/decky_llm/`, and wraps every callable in a uniform result envelope
so the frontend gets a readable error instead of an opaque RPC failure.
"""

from __future__ import annotations

import asyncio
import functools
import os
import shutil
import sys
from typing import Any, Callable, Dict

import decky

# Decky puts <plugin>/py_modules on sys.path for us, but be explicit so the
# plugin still imports when run outside the loader (e.g. a quick REPL check).
_PY_MODULES = os.path.join(os.path.dirname(os.path.realpath(__file__)), "py_modules")
if _PY_MODULES not in sys.path:
    sys.path.insert(0, _PY_MODULES)

from decky_llm import capture as capture_mod  # noqa: E402
from decky_llm import claude_code  # noqa: E402
from decky_llm import local_llm  # noqa: E402
from decky_llm.chat import ChatSession  # noqa: E402
from decky_llm.errors import DeckyLLMError  # noqa: E402
from decky_llm.http import join_url, post_json  # noqa: E402
from decky_llm.providers import build_provider  # noqa: E402
from decky_llm.settings import Settings  # noqa: E402
from decky_llm.voice import Voice  # noqa: E402
from decky_llm.projects import Projects  # noqa: E402
from decky_llm.pob import Pob2, valid_build_link  # noqa: E402
from decky_llm import report as report_mod  # noqa: E402
from decky_llm import context as context_mod  # noqa: E402

#: The latest errors returned to the frontend, for the error report.
ERRORS = report_mod.ErrorLog()

_PLUGIN_DIR = os.path.dirname(os.path.realpath(__file__))


def _home_dir() -> str:
    return getattr(decky, "DECKY_USER_HOME", None) or os.path.expanduser("~")


def _fallback_dir(*parts: str) -> str:
    return os.path.join(os.path.expanduser("~"), ".local", "share", "decky-llm", *parts)


def _settings_dir() -> str:
    return getattr(decky, "DECKY_PLUGIN_SETTINGS_DIR", None) or _fallback_dir("settings")


def _runtime_dir() -> str:
    return getattr(decky, "DECKY_PLUGIN_RUNTIME_DIR", None) or _fallback_dir("runtime")


def result(func: Callable) -> Callable:
    """Wrap a plugin method so it always resolves to a result envelope.

    Decky's RPC turns a raised exception into a generic failure with no message,
    which is useless in a UI. Returning ``{"ok": False, "error": {...}}`` lets
    the frontend show the user what actually went wrong.
    """

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Dict[str, Any]:
        try:
            data = await func(*args, **kwargs)
            return {"ok": True, "data": data}
        except DeckyLLMError as exc:
            decky.logger.warning("decky-llm: %s (%s)", exc.message, exc.detail)
            ERRORS.add(func.__name__, exc.to_dict())
            return {"ok": False, "error": exc.to_dict()}
        except Exception as exc:  # noqa: BLE001 - last line of defence
            decky.logger.exception("decky-llm: unhandled error in %s", func.__name__)
            error = {
                "code": "internal",
                "message": "Algo deu errado dentro do plugin.",
                "detail": f"{type(exc).__name__}: {exc}",
            }
            ERRORS.add(func.__name__, error)
            return {"ok": False, "error": error}

    return wrapper


async def off_thread(func: Callable, *args: Any) -> Any:
    """Run blocking work on a worker thread.

    The backend uses blocking `urllib` and `subprocess` calls. Decky runs every
    plugin on one shared event loop, so calling those directly from an `async
    def` would stall the loader -- and every other installed plugin -- for the
    length of the request. A question can take tens of seconds, so this matters.
    """
    return await asyncio.to_thread(func, *args)


class Plugin:
    # -- lifecycle ------------------------------------------------------

    async def _main(self) -> None:
        self.settings = Settings(_settings_dir())
        self.settings.load()
        # Persist immediately so a fresh install lands a well-formed file with
        # the right permissions rather than creating it on first write.
        self.settings.save()

        self.runtime_dir = _runtime_dir()
        os.makedirs(self.runtime_dir, exist_ok=True)
        # Big downloads (voice models, PoB2) live outside the runtime folder:
        # Decky runs _uninstall on every update, and that folder goes with it.
        self.data_dir = os.path.join(_home_dir(), ".local", "share", "claude-no-jogo")
        home_dir = _home_dir()
        self.projects = Projects(
            os.path.join(home_dir, "ClaudeNoJogo", "Jogos"), os.path.join(_PLUGIN_DIR, "starters")
        )
        self.pob = Pob2(
            os.path.join(self.data_dir, "pob2"), os.path.join(_PLUGIN_DIR, "bin", "libluajit-5.1.so.2")
        )
        self.chat = ChatSession(
            self.settings,
            self.runtime_dir,
            os.path.join(_settings_dir(), "memory"),
            projects=self.projects,
            pob=self.pob,
            home=home_dir,
        )
        # Models for the on-device provider are cached next to captures, so
        # uninstalling removes them too.
        home = getattr(decky, "DECKY_USER_HOME", None) or os.path.expanduser("~")
        local_llm.configure(os.path.join(self.runtime_dir, "models"), home=home)
        claude_code.configure(home)
        self.voice = Voice(os.path.join(self.data_dir, "voice"), os.path.join(_PLUGIN_DIR, "bin"))

        decky.logger.info("decky-llm: ready (provider=%s)", self.settings.data["provider"])

    async def _unload(self) -> None:
        try:
            self.voice.cancel_recording()
            self.voice.stop_speaking()
        except Exception:  # noqa: BLE001 - best effort on the way out
            pass
        decky.logger.info("decky-llm: unloading")

    async def _uninstall(self) -> None:
        """Stop the on-device model and remove captures and downloaded models.
        Settings are left for Decky to clean up."""
        try:
            try:
                await off_thread(local_llm.manager().stop)
            except Exception:  # noqa: BLE001 - best effort; podman may be gone
                pass
            shutil.rmtree(_runtime_dir(), ignore_errors=True)
        finally:
            decky.logger.info("decky-llm: uninstalled")

    # -- settings -------------------------------------------------------

    @result
    async def get_settings(self) -> Dict[str, Any]:
        return self.settings.public()

    @result
    async def update_settings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        return self.settings.update(patch)

    @result
    async def reset_settings(self) -> Dict[str, Any]:
        return self.settings.reset()

    # -- capture --------------------------------------------------------

    @result
    async def take_screenshot(self) -> Dict[str, Any]:
        return await off_thread(self.chat.take_screenshot)

    @result
    async def capture_diagnostics(self) -> Dict[str, Any]:
        return await off_thread(
            capture_mod.diagnostics, self.settings.data.get("capture", {})
        )

    # -- chat -----------------------------------------------------------

    @result
    async def ask(
        self,
        question: str,
        tier: str | None = None,
        game: Dict[str, Any] | None = None,
        lookup: bool | None = None,
    ) -> Dict[str, Any]:
        return await off_thread(self.chat.ask, question, tier, game, lookup)

    @result
    async def capture_and_ask(
        self,
        question: str,
        tier: str | None = None,
        game: Dict[str, Any] | None = None,
        lookup: bool | None = None,
    ) -> Dict[str, Any]:
        return await off_thread(self.chat.capture_and_ask, question, tier, game, lookup)

    @result
    async def claude_code_install(self) -> Dict[str, Any]:
        return claude_code.install()

    @result
    async def claude_code_login(self) -> Dict[str, Any]:
        return await off_thread(
            claude_code.login_start, self.settings.data.get("claudecode", {}).get("path", "")
        )

    @result
    async def claude_code_login_cancel(self) -> Dict[str, Any]:
        claude_code.login_cancel()
        return {"running": False}

    @result
    async def claude_code_status(self) -> Dict[str, Any]:
        return await off_thread(
            claude_code.status, self.settings.data.get("claudecode", {}).get("path", "")
        )

    @result
    async def get_history(self) -> Dict[str, Any]:
        return {
            "history": self.chat.history(),
            "hasScreenshot": self.chat.screenshot_path is not None,
            "pending": self.chat.pending,
        }

    # -- voice ----------------------------------------------------------

    def _voice_config(self) -> Dict[str, Any]:
        return dict(self.settings.data.get("voice", {}))

    @result
    async def voice_status(self) -> Dict[str, Any]:
        return await off_thread(self.voice.status, self._voice_config())

    @result
    async def voice_install(self) -> Dict[str, Any]:
        return self.voice.install(self._voice_config())

    @result
    async def voice_start(self) -> Dict[str, Any]:
        config = self._voice_config()
        if not config.get("enabled", True):
            raise DeckyLLMError("A voz está desligada nas configurações.")
        return await off_thread(self.voice.start_recording, int(config.get("max_seconds", 20)))

    @result
    async def voice_cancel(self) -> Dict[str, Any]:
        await off_thread(self.voice.cancel_recording)
        return {"recording": False}

    @result
    async def voice_stop_and_ask(
        self,
        game: Dict[str, Any] | None = None,
        capture: bool = False,
        tier: str | None = None,
    ) -> Dict[str, Any]:
        """Stop recording, transcribe, ask, and read the answer aloud.

        `capture` grabs the current frame first (the in-game shortcut does;
        the menu panel uses whatever screenshot it already has).
        """
        config = self._voice_config()
        question = await off_thread(self.voice.stop_and_transcribe, config)
        if capture:
            answer = await off_thread(self.chat.capture_and_ask, question, tier, game, None)
        else:
            answer = await off_thread(self.chat.ask, question, tier, game, None)
        spoken = False
        if config.get("speak_replies", True):
            spoken = self.voice.speak(answer["reply"], config)
        return {**answer, "transcript": question, "spoken": spoken}

    @result
    async def voice_transcribe(self) -> Dict[str, Any]:
        """Stop recording and return the text only (for dictating a line)."""
        return {"text": await off_thread(self.voice.stop_and_transcribe, self._voice_config())}

    @result
    async def voice_speak(self, text: str) -> Dict[str, Any]:
        return {"spoken": self.voice.speak(text, self._voice_config())}

    @result
    async def voice_stop_speaking(self) -> Dict[str, Any]:
        self.voice.stop_speaking()
        return {"speaking": False}

    # -- per-game conversations and projects -----------------------------

    @result
    async def sync_game(self, game: Dict[str, Any] | None = None) -> Dict[str, Any]:
        result = await off_thread(self.chat.sync_game, game)
        return {**result, "history": self.chat.history()}

    @result
    async def list_conversations(self) -> Dict[str, Any]:
        return await off_thread(self.chat.list_conversations)

    @result
    async def open_conversation(self, conv_id: str) -> Dict[str, Any]:
        return await off_thread(self.chat.open_conversation, conv_id)

    @result
    async def get_project(self, game: Dict[str, Any] | None = None) -> Dict[str, Any]:
        return await off_thread(self.projects.info, game)

    @result
    async def set_project_instructions(self, game: Dict[str, Any] | None, text: str) -> Dict[str, Any]:
        if not self.projects.dir_for(game):
            raise DeckyLLMError("Nenhum jogo aberto.")
        await off_thread(self.projects.set_instructions, game, text or "")
        return await off_thread(self.projects.info, game)

    # -- Path of Building 2 ---------------------------------------------

    @result
    async def pob_status(self) -> Dict[str, Any]:
        return self.pob.status()

    @result
    async def pob_install(self) -> Dict[str, Any]:
        return self.pob.install()

    @result
    async def pob_check(self) -> Dict[str, Any]:
        return await off_thread(self.pob.check)

    @result
    async def set_project_build(self, game: Dict[str, Any] | None, link: str) -> Dict[str, Any]:
        link = (link or "").strip()
        if link and not valid_build_link(link):
            raise DeckyLLMError("Use um link do pobb.in ou do pastebin (ex.: https://pobb.in/AbCd123).")
        if not self.projects.dir_for(game):
            raise DeckyLLMError("Nenhum jogo aberto.")
        await off_thread(self.projects.update_config, game, {"pob2": True, "build_pob": link})
        return await off_thread(self.projects.info, game)

    # -- updates ----------------------------------------------------------

    @result
    async def check_update(self) -> Dict[str, Any]:
        from decky_llm import update as update_mod

        return await off_thread(
            update_mod.check, _PLUGIN_DIR, _home_dir(), str(self.settings.data.get("update_url", ""))
        )

    # -- prints for the next question ------------------------------------

    @result
    async def album_state(self) -> Dict[str, Any]:
        return await off_thread(self.chat.album_state)

    @result
    async def album_remove(self, path: str) -> Dict[str, Any]:
        return await off_thread(self.chat.album_remove, path)

    @result
    async def album_clear(self) -> Dict[str, Any]:
        return await off_thread(self.chat.album_clear)

    @result
    async def album_add_capture(self) -> Dict[str, Any]:
        """Capture the current frame into the prints for the next question."""
        await off_thread(self.chat.take_screenshot)
        return await off_thread(self.chat.album_state)

    # -- error report ---------------------------------------------------

    def _report_text(self, game: Dict[str, Any] | None) -> str:
        import json as _json
        import platform

        try:
            with open(os.path.join(_PLUGIN_DIR, "package.json"), encoding="utf-8") as handle:
                version = _json.load(handle).get("version", "?")
        except (OSError, ValueError):
            version = "?"
        cc_config = self.settings.data.get("claudecode", {})
        try:
            cc = claude_code.status(cc_config.get("path", ""))
            cc = {k: cc.get(k) for k in ("installed", "path", "version", "signedIn", "detail")}
        except Exception as exc:  # noqa: BLE001 - the report must still be written
            cc = {"erro": str(exc)}
        try:
            voice = self.voice.status(self._voice_config())
        except Exception as exc:  # noqa: BLE001
            voice = {"erro": str(exc)}
        try:
            capture = capture_mod.diagnostics(self.settings.data.get("capture", {}))
        except Exception as exc:  # noqa: BLE001
            capture = {"erro": str(exc)}
        settings = self.settings.public()
        settings["system_prompt"] = f"({len(settings.get('system_prompt', ''))} caracteres)"
        sections = {
            "Versões": {
                "plugin": version,
                "decky": getattr(decky, "DECKY_VERSION", "?"),
                "aparelho": context_mod.device_name(),
                "sistema": context_mod.os_name(),
                "python": platform.python_version(),
            },
            "Jogo aberto": {
                "jogo": context_mod.game_label(game) or "nenhum",
                "projeto": self.projects.dir_for(game, create=False) if game else None,
                "conversa": {"mensagens": len(self.chat.turns), "respondendo": bool(self.chat.pending)},
            },
            "Claude Code": cc,
            "Path of Building 2": self.pob.status(),
            "Voz": voice,
            "Captura de tela": capture,
            "Configurações (chaves ocultas)": settings,
        }
        return report_mod.build(sections, ERRORS.items(), getattr(decky, "DECKY_PLUGIN_LOG", None))

    @result
    async def save_report(self, game: Dict[str, Any] | None = None) -> Dict[str, Any]:
        text = await off_thread(self._report_text, game)
        home_dir = getattr(decky, "DECKY_USER_HOME", None) or os.path.expanduser("~")
        path = os.path.join(home_dir, "ClaudeNoJogo", "relatorio-de-erro.txt")
        saved = await off_thread(report_mod.write, path, text)
        return {**saved, "errors": len(ERRORS.items())}

    # -- character memory -----------------------------------------------

    @result
    async def get_memory(self, game: Dict[str, Any] | None = None) -> Dict[str, Any]:
        from decky_llm.memory import game_key

        return {"game": game_key(game), "text": self.chat.memory.get(game)}

    @result
    async def set_memory(self, game: Dict[str, Any] | None, text: str) -> Dict[str, Any]:
        from decky_llm.memory import game_key

        if not game_key(game):
            raise DeckyLLMError("Nenhum jogo aberto para salvar a memória.")
        return {"game": game_key(game), "text": self.chat.memory.set(game, text or "")}

    @result
    async def clear_memory(self, game: Dict[str, Any] | None = None) -> Dict[str, Any]:
        from decky_llm.memory import game_key

        if game_key(game):
            self.chat.memory.clear(game)
        return {"game": game_key(game), "text": ""}

    @result
    async def reset_chat(self) -> Dict[str, Any]:
        self.chat.reset()
        return {"history": []}

    # -- provider helpers -----------------------------------------------

    @result
    async def test_provider(self, tier: str | None = None) -> Dict[str, Any]:
        """Send a tiny text-only request to prove the key and model work.

        Tests one model level -- the typed-question level unless `tier` says
        otherwise.
        """
        data = self.settings.data
        provider = build_provider(
            self.settings.provider_config(tier=tier),
            timeout=float(data.get("request_timeout", 90)),
        )
        reply = await off_thread(
            provider.complete,
            "Reply with exactly: ok",
            [{"role": "user", "text": "Say ok.", "image": None}],
        )
        return {"provider": reply.provider, "model": reply.model, "reply": reply.text}

    # -- on-device model -------------------------------------------------

    @result
    async def local_status(self) -> Dict[str, Any]:
        local = self.settings.data["local"]
        status = await off_thread(
            local_llm.manager().status, local["model"], local["port"]
        )
        return {**status, "catalog": local_llm.catalog_public()}

    @result
    async def local_start(self) -> Dict[str, Any]:
        local = self.settings.data["local"]
        local_llm.manager().start(
            local["model"], local["port"], local["image"], local["context"]
        )
        return await self.local_status.__wrapped__(self)

    @result
    async def local_stop(self) -> Dict[str, Any]:
        await off_thread(local_llm.manager().stop)
        return await self.local_status.__wrapped__(self)

    @result
    async def list_ollama_models(self) -> Dict[str, Any]:
        """Ask the configured Ollama server which models it has pulled."""
        base_url = self.settings.data.get("ollama", {}).get("base_url", "")
        if not base_url:
            return {"models": []}
        # /api/tags is a GET, but Ollama accepts a POST with an empty body and
        # this keeps us on the one transport helper.
        status, body = await off_thread(
            functools.partial(post_json, join_url(base_url, "/api/tags"), {}, {}, timeout=10)
        )
        if status >= 400 or not isinstance(body, dict):
            return {"models": []}
        return {
            "models": sorted(
                model.get("name", "")
                for model in body.get("models", [])
                if isinstance(model, dict) and model.get("name")
            )
        }
