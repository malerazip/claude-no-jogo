"""Conversation state: one screenshot, then as many follow-up turns as you like.

`ChatSession` owns the message list, decides which turns get resent to the
provider, and keeps base64 image data away from the frontend -- the UI only
ever receives text plus a small preview thumbnail.
"""

from __future__ import annotations

import glob
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import capture as capture_mod
from . import context as context_mod
from . import memory as memory_mod
from .conversations import ConversationStore, new_id
from .projects import Projects
from . import pob as pob_mod
from .album import Album
from .errors import ConfigError
from .log import logger
from .providers import Reply, build_provider, encode_image, guide_domains
from .settings import Settings

#: Longest edge of the preview thumbnail sent to the UI, in pixels.
PREVIEW_MAX_EDGE = 320

#: Refuse to inline anything larger than this as a data: URL. Base64 inflates
#: by a third, and this crosses the plugin websocket.
PREVIEW_MAX_BYTES = 400_000

#: How many capture files to keep on disk before pruning the oldest.
KEEP_CAPTURES = 12


@dataclass
class Turn:
    role: str
    text: str
    image: Optional[Dict[str, str]] = None
    #: The screenshot file behind `image`, for providers that read files
    #: (Claude Code opens it with its Read tool).
    image_path: Optional[str] = None
    #: More prints sent with the same question, after `image`.
    more_images: List[Dict[str, str]] = field(default_factory=list)
    more_image_paths: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    #: The model that wrote an assistant turn, so the transcript can say so.
    model: str = ""
    #: Context block sent ahead of a user turn's text (game, device, OS).
    #: Sent to the provider, never shown in the transcript.
    context: str = ""
    #: The game a user turn was asked about, for the transcript.
    game: str = ""
    #: Guide pages an assistant turn drew on: [{"title", "url"}].
    sources: List[Dict[str, str]] = field(default_factory=list)

    def public(self) -> Dict[str, Any]:
        """The frontend-safe view: no base64, just a flag."""
        return {
            "role": self.role,
            "text": self.text,
            "hasImage": self.image is not None,
            "imageCount": (1 + len(self.more_images)) if self.image is not None else 0,
            "createdAt": self.created_at,
            "model": self.model,
            "game": self.game,
            "sources": self.sources,
        }

    def to_dict(self) -> Dict[str, Any]:
        """What is saved to disk: text only, never image data."""
        return {
            "role": self.role,
            "text": self.text,
            "created_at": self.created_at,
            "model": self.model,
            "context": self.context,
            "game": self.game,
            "sources": self.sources,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Turn":
        return cls(
            role="assistant" if data.get("role") == "assistant" else "user",
            text=str(data.get("text", "")),
            created_at=float(data.get("created_at") or time.time()),
            model=str(data.get("model", "")),
            context=str(data.get("context", "")),
            game=str(data.get("game", "")),
            sources=[s for s in data.get("sources", []) if isinstance(s, dict)],
        )

    def wire_text(self) -> str:
        return f"{self.context}\n\n{self.text}" if self.context else self.text


class ChatSession:
    def __init__(
        self,
        settings: Settings,
        runtime_dir: str,
        memory_dir: Optional[str] = None,
        projects: Optional[Projects] = None,
        pob: Optional["pob_mod.Pob2"] = None,
        home: Optional[str] = None,
    ) -> None:
        self.pob = pob
        self.album = Album(home)
        self.settings = settings
        self.runtime_dir = runtime_dir
        self.projects = projects
        self.memory = memory_mod.GameMemory(
            memory_dir or os.path.join(runtime_dir, "memory"),
            path_for=projects.memory_path if projects else None,
        )
        # The game this conversation belongs to, and the conversation's id.
        self.game: Optional[Dict[str, Any]] = None
        self.conversation_id = new_id()
        self.turns: List[Turn] = []
        self.screenshot_path: Optional[str] = None
        self._image: Optional[Dict[str, str]] = None
        # Whether `_image` has gone out with a question yet. Tracked per
        # capture, so a fresh "Capture again" mid-conversation is sent with
        # the next question instead of being silently ignored.
        self._image_sent = False
        # The question currently being answered, so a panel that was closed
        # and reopened mid-request can show that something is in flight.
        self.pending: Optional[str] = None
        # One question at a time: the chat panel and the full-screen page can
        # both send, and interleaved turns would scramble the transcript.
        self._ask_lock = threading.Lock()
        # Claude Code keeps its own conversation; follow-ups resume it.
        self._claude_code_session: Optional[str] = None

    # -- state ----------------------------------------------------------

    def reset(self) -> None:
        """Start a new conversation. The old one stays saved with its game."""
        self._save_current()
        self.conversation_id = new_id()
        self._clear()

    def _clear(self) -> None:
        self.turns = []
        self.screenshot_path = None
        self._image = None
        self._image_sent = False
        self._claude_code_session = None

    def history(self) -> List[Dict[str, Any]]:
        return [turn.public() for turn in self.turns]

    # -- one conversation per game ----------------------------------------

    def _store(self, game: Any) -> Optional[ConversationStore]:
        if not self.projects:
            return None
        folder = self.projects.conversations_dir(game)
        return ConversationStore(folder) if folder else None

    def _save_current(self) -> None:
        if not self.turns or not self.game:
            return
        store = self._store(self.game)
        if store is None:
            return
        try:
            store.save(
                self.conversation_id,
                [turn.to_dict() for turn in self.turns],
                self._claude_code_session,
            )
        except Exception as exc:  # noqa: BLE001 - never lose an answer to this
            logger.warning("decky-llm: saving the conversation failed: %s", exc)

    def _load(self, data: Optional[Dict[str, Any]]) -> bool:
        self._clear()
        if not data:
            self.conversation_id = new_id()
            return False
        self.conversation_id = str(data.get("id") or new_id())
        self.turns = [Turn.from_dict(t) for t in data["turns"] if isinstance(t, dict)]
        session = data.get("claude_session")
        self._claude_code_session = session if isinstance(session, str) and session else None
        return bool(self.turns)

    def sync_game(self, game: Any, inside_ask: bool = False) -> Dict[str, Any]:
        """Follow the running game: save this conversation, resume that game's.

        No game detected keeps the current conversation, so closing a game
        and opening the menu does not hide what was just said.
        """
        key = memory_mod.game_key(game)
        label = context_mod.game_label(game)
        if not key:
            return {"switched": False, "game": context_mod.game_label(self.game)}
        if self.game is not None and memory_mod.game_key(self.game) == key:
            self.game = dict(game)
            return {"switched": False, "game": label}
        if self.pending and not inside_ask:
            return {"switched": False, "game": context_mod.game_label(self.game), "busy": True}
        previous = context_mod.game_label(self.game)
        self._save_current()
        self.game = dict(game)
        store = self._store(game)
        resumed = self._load(store.latest() if store else None)
        return {
            "switched": True,
            "game": label,
            "previous": previous,
            "resumed": resumed,
            "turns": len(self.turns),
        }

    def list_conversations(self) -> Dict[str, Any]:
        store = self._store(self.game) if self.game else None
        items = store.list() if store else []
        return {
            "game": context_mod.game_label(self.game),
            "current": self.conversation_id,
            "conversations": items,
        }

    def open_conversation(self, conv_id: str) -> Dict[str, Any]:
        if self.pending:
            raise ConfigError("Espere a resposta atual terminar.")
        store = self._store(self.game) if self.game else None
        data = store.load(conv_id) if store else None
        if not data:
            raise ConfigError("Não achei essa conversa.")
        self._save_current()
        self._load(data)
        return {"history": self.history(), "current": self.conversation_id}

    # -- screenshot -----------------------------------------------------

    def take_screenshot(self) -> Dict[str, Any]:
        """Capture the current frame and attach it to the next question.

        Returns metadata plus a small preview the UI can render, so the user
        can confirm they grabbed the frame they meant to.
        """
        config = dict(self.settings.data.get("capture", {}))
        shot = capture_mod.capture(self.runtime_dir, config)
        self.screenshot_path = shot.path
        self._image = encode_image(shot.path)
        self._image_sent = False
        self.album.add_capture(shot.path)
        self._prune_captures()

        logger.info(
            "decky-llm: captured %s via %s (%d bytes)",
            shot.path,
            shot.strategy,
            shot.size_bytes,
        )
        return {
            "path": shot.path,
            "strategy": shot.strategy,
            "sizeBytes": shot.size_bytes,
            "mediaType": shot.media_type,
            "preview": self._preview_data_url(shot.path),
            "notes": shot.notes,
        }

    def _preview_data_url(self, path: str) -> Optional[str]:
        """Build a small data: URL for the UI, or None if we cannot shrink it.

        We deliberately do not fall back to sending the full-size image: pushing
        a megabyte of base64 over the plugin's websocket to draw a thumbnail is
        not a good trade.
        """
        import base64

        if capture_mod._converter() is None:
            # Without a converter, postprocess() would just copy the full-size
            # image under a "preview" name. Say we have no preview instead.
            return None

        preview_base = os.path.join(self.runtime_dir, "preview")
        try:
            preview = capture_mod.postprocess(
                path, preview_base, PREVIEW_MAX_EDGE, "jpeg", 70
            )
        except Exception as exc:  # pragma: no cover - converter-dependent
            logger.warning("decky-llm: preview generation failed: %s", exc)
            return None

        # A failed conversion falls back to copying the original, so check the
        # size rather than trusting that we got a thumbnail.
        try:
            if os.path.getsize(preview) > PREVIEW_MAX_BYTES:
                return None
        except OSError:
            return None

        try:
            with open(preview, "rb") as handle:
                data = base64.standard_b64encode(handle.read()).decode("ascii")
        except OSError:
            return None
        return f"data:{capture_mod.media_type_for(preview)};base64,{data}"

    # -- prints for the next question -------------------------------------

    def album_state(self, previews: bool = True) -> Dict[str, Any]:
        items = self.album.items()
        return {
            "items": [
                {
                    "path": item["path"],
                    "source": item["source"],
                    "time": item["time"],
                    "preview": self._preview_data_url(item["path"]) if previews else None,
                }
                for item in items
            ],
            "max": 8,
        }

    def album_remove(self, path: str) -> Dict[str, Any]:
        self.album.remove(path)
        return self.album_state()

    def album_clear(self) -> Dict[str, Any]:
        self.album.clear()
        return self.album_state(previews=False)

    def _import_print(self, path: str, index: int) -> str:
        """Shrink a Steam screenshot into our folder, like our own captures."""
        config = dict(self.settings.data.get("capture", {}))
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            return capture_mod.postprocess(
                path,
                os.path.join(self.runtime_dir, f"frame-{stamp}-steam{index}"),
                int(config.get("max_edge", 1280)),
                config.get("format", "jpeg"),
                int(config.get("jpeg_quality", 82)),
            )
        except Exception as exc:  # noqa: BLE001 - fall back to the original file
            logger.warning("decky-llm: could not shrink %s: %s", path, exc)
            return path

    def _prune_captures(self) -> None:
        files = sorted(
            glob.glob(os.path.join(self.runtime_dir, "frame-*")),
            key=os.path.getmtime,
            reverse=True,
        )
        for stale in files[KEEP_CAPTURES:]:
            try:
                os.unlink(stale)
            except OSError:
                pass

    # -- asking ---------------------------------------------------------

    def capture_and_ask(
        self,
        question: str,
        tier: Optional[str] = None,
        game: Any = None,
        lookup: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """One-press flow: grab the current frame, then ask about it.

        The question is checked first so an empty preset does not cost a
        capture. A failed capture raises before anything is sent, so the
        question is never asked about a stale frame.
        """
        if not (question or "").strip():
            raise ConfigError("Type a question first.")
        # Switch to this game's conversation first, so the new frame is not
        # cleared by the switch.
        self.sync_game(game)
        screenshot = self.take_screenshot()
        result = self.ask(question, tier, game, lookup)
        result["screenshot"] = screenshot
        return result

    def ask(
        self,
        question: str,
        tier: Optional[str] = None,
        game: Any = None,
        lookup: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Send `question` (plus the screenshot, when appropriate) and reply.

        `tier` picks the model level; None means the typed-question level
        (`chat_tier`).
        """
        question = (question or "").strip()
        if not question:
            raise ConfigError("Type a question first.")

        if not self._ask_lock.acquire(blocking=False):
            raise ConfigError(
                "Still answering the previous question. Wait for it to finish."
            )
        try:
            self.pending = question
            return self._ask_locked(question, tier, game, lookup)
        finally:
            self.pending = None
            self._ask_lock.release()

    def _ask_locked(
        self,
        question: str,
        tier: Optional[str],
        game: Any = None,
        lookup: Optional[bool] = None,
    ) -> Dict[str, Any]:
        data = self.settings.data
        timeout = float(data.get("request_timeout", 90))
        self.sync_game(game, inside_ask=True)
        project: Dict[str, Any] = {}
        if self.projects and memory_mod.game_key(game):
            project = self.projects.config(game)
            if tier is None and project.get("tier"):
                tier = project["tier"]
        config = self.settings.provider_config(tier=tier)
        if project.get("sites"):
            sites = config["guides"].get("sites", [])
            config["guides"]["sites"] = list(dict.fromkeys(project["sites"] + sites))
        project_dir = (
            self.projects.dir_for(game) if self.projects and memory_mod.game_key(game) else None
        )
        if project_dir and config.get("provider") == "claudecode":
            config["extra_dirs"] = [project_dir]
        use_pob = bool(
            project.get("pob2")
            and config.get("provider") == "claudecode"
            and self.pob is not None
            and self.pob.installed()
        )
        if use_pob:
            config["mcp_config"] = self.pob.config_path
            config["max_turns"] = max(int(config.get("max_turns", 8)), 14)
            config["timeout"] = max(float(config.get("timeout", 180)), 300)

        # Guide lookups: on in settings, for a provider that can, and not
        # switched off for this question (a quick question can opt out).
        guides = config["guides"]
        if lookup is False:
            guides["enabled"] = False
        guide_url = ""
        if guides.get("enabled"):
            guide_url = context_mod.guide_url_for(game, data.get("game_guides"))
            if guide_url:
                # Fetch tools only open links present in the conversation, and
                # with "only these sites" only on those: name it, allow its site.
                config["guide_extra_domain"] = context_mod.guide_host(guide_url)
        if config.get("provider") == "claudecode":
            config["resume_session"] = self._claude_code_session

        # Build the provider before touching the transcript: a missing API key
        # raises here, and leaving a stray user turn behind for that would show
        # the question in the history with no answer under it.
        provider = build_provider(config, timeout=timeout)

        # Every print taken since the last question goes with this one:
        # Steam screenshots (Steam + R1) and the plugin's own captures.
        attach_paths: List[str] = []
        pending_prints = self.album.items()
        for index, item in enumerate(pending_prints):
            path = item["path"]
            if item["source"] == "steam":
                path = self._import_print(path, index)
            attach_paths.append(path)
        attach_images = [encode_image(path) for path in attach_paths]
        if not attach_images and self._image is not None and (
            not self._image_sent or data.get("resend_image_each_turn", False)
        ):
            # The last frame: not sent yet, or resent on every turn by choice.
            attach_images = [self._image]
            attach_paths = [self.screenshot_path] if self.screenshot_path else []
        attach_image: Optional[Dict[str, str]] = attach_images[0] if attach_images else None

        parts: List[str] = []
        if data.get("include_context", True):
            mode = "Game Mode" if capture_mod._find_gamescope_runtime_dir() else "Desktop Mode"
            parts.append(context_mod.describe(game, mode))
        if guides.get("enabled"):
            parts.append(
                context_mod.describe_lookups(
                    guide_domains(config), guide_url, bool(guides.get("only_these_sites"))
                )
            )
        use_memory = bool(data.get("memory_enabled", True)) and bool(
            memory_mod.game_key(game)
        )
        if use_memory:
            parts.append(self.memory.describe(game))
        if use_pob:
            link = project.get("build_pob", "")
            parts.append(
                pob_mod.GUIDE.format(
                    build=f"Build do jogador no PoB2: {link}\n" if link
                    else "O jogador ainda não ligou a build dele (peça o link do pobb.in se precisar).\n"
                )
            )
        if len(attach_images) > 1:
            parts.append(
                f"[{len(attach_images)} prints anexados a esta pergunta, do mais antigo ao mais "
                "recente. Olhe todos antes de responder.]"
            )
        if project_dir:
            files_block = self.projects.context_block(
                game, can_read_files=config.get("provider") == "claudecode"
            )
            if files_block:
                parts.append(files_block)
        self.turns.append(
            Turn(
                role="user",
                text=question,
                image=attach_image,
                image_path=attach_paths[0] if attach_paths else None,
                more_images=attach_images[1:],
                more_image_paths=attach_paths[1:len(attach_images)],
                context="\n".join(parts),
                game=context_mod.game_label(game),
            )
        )
        wire = self._wire_messages(int(data.get("history_limit", 12)))

        try:
            system = data.get("system_prompt", "")
            if project_dir:
                block = self.projects.system_block(game)
                if block:
                    system = f"{system}\n\n{block}".strip()
            if use_memory:
                system = f"{system}\n\n{memory_mod.INSTRUCTIONS}".strip()
            reply: Reply = provider.complete(system, wire)
        except Exception:
            # Drop the user turn we optimistically appended so a retry does not
            # duplicate it in the transcript.
            self.turns.pop()
            raise

        answer = reply.text
        memory_changes: Dict[str, List[str]] = {"added": [], "removed": []}
        if use_memory:
            try:
                answer, memory_changes = self.memory.apply(game, reply.text)
            except Exception as exc:  # noqa: BLE001 - never lose an answer to this
                logger.warning("decky-llm: memory update failed: %s", exc)
                answer = memory_mod.parse_updates(reply.text)[0]
        else:
            answer = memory_mod.parse_updates(reply.text)[0]

        if attach_image is not None:
            self._image_sent = True
            self.album.clear(pending_prints)
        if reply.session_id:
            self._claude_code_session = reply.session_id
        self.turns.append(
            Turn(
                role="assistant",
                text=answer,
                model=reply.model or config["model"],
                sources=list(reply.sources),
            )
        )
        self._save_current()
        return {
            "reply": answer,
            "memory": memory_changes,
            "model": reply.model or config["model"],
            "tier": config["tier"],
            "provider": reply.provider,
            "stopReason": reply.stop_reason,
            "usage": reply.usage,
            "sources": reply.sources,
            "history": self.history(),
        }

    def _wire_messages(self, limit: int) -> List[Dict[str, Any]]:
        """The trailing window of turns to send, in provider-neutral form.

        The window always keeps the turn carrying the latest screenshot, even
        when it has scrolled out of `limit` -- otherwise a long conversation
        silently loses the image it is about. Older screenshots that are still
        inside the window are sent as they are.
        """
        window = self.turns[-limit:] if limit > 0 else list(self.turns)

        image_turn = next((turn for turn in reversed(self.turns) if turn.image), None)
        # Identity, not equality: two turns with the same text and timestamp
        # would compare equal as dataclasses and hide a real omission.
        if image_turn is not None and not any(turn is image_turn for turn in window):
            window = [image_turn] + window

        return [
            {
                "role": turn.role,
                "text": turn.wire_text(),
                "image": turn.image,
                "image_path": turn.image_path,
                "images": ([turn.image] + turn.more_images) if turn.image else [],
                "image_paths": ([turn.image_path] if turn.image_path else []) + turn.more_image_paths,
            }
            for turn in window
        ]
