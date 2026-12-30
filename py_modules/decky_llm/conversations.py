"""Saved conversations, one JSON file each, in the game's project folder.

Only text is saved: screenshots are big and pruned anyway, so a reopened
conversation keeps what was said, not the images. Claude Code's own session id
is saved too, so reopening a conversation resumes the same Claude session.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from typing import Any, Dict, List, Optional

MAX_CONVERSATIONS = 30
_ID = re.compile(r"^\d{10,16}$")


_last_id = 0


def new_id() -> str:
    """Millisecond timestamp, bumped when two are issued in the same ms."""
    global _last_id
    _last_id = max(int(time.time() * 1000), _last_id + 1)
    return str(_last_id)


def _title(turns: List[Dict[str, Any]]) -> str:
    for turn in turns:
        if turn.get("role") == "user" and turn.get("text"):
            text = re.sub(r"\s+", " ", turn["text"]).strip()
            return text[:70] + ("…" if len(text) > 70 else "")
    return "Conversa vazia"


class ConversationStore:
    def __init__(self, folder: str) -> None:
        self.folder = folder

    def _path(self, conv_id: str) -> str:
        if not _ID.match(conv_id or ""):
            raise ValueError("bad conversation id")
        return os.path.join(self.folder, f"{conv_id}.json")

    def save(self, conv_id: str, turns: List[Dict[str, Any]], claude_session: Optional[str]) -> None:
        if not turns:
            return
        os.makedirs(self.folder, exist_ok=True)
        data = {
            "id": conv_id,
            "title": _title(turns),
            "updated": time.time(),
            "claude_session": claude_session,
            "turns": turns,
        }
        fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=".conv-")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
        os.replace(tmp, self._path(conv_id))
        self._prune()

    def load(self, conv_id: str) -> Optional[Dict[str, Any]]:
        try:
            with open(self._path(conv_id), encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("turns"), list):
            return None
        return data

    def list(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        try:
            names = os.listdir(self.folder)
        except OSError:
            return items
        for name in names:
            stem, ext = os.path.splitext(name)
            if ext != ".json" or not _ID.match(stem):
                continue
            data = self.load(stem)
            if data:
                items.append({
                    "id": stem,
                    "title": data.get("title") or _title(data["turns"]),
                    "updated": float(data.get("updated") or 0),
                    "turns": len(data["turns"]),
                })
        items.sort(key=lambda item: item["updated"], reverse=True)
        return items

    def latest(self) -> Optional[Dict[str, Any]]:
        items = self.list()
        return self.load(items[0]["id"]) if items else None

    def delete(self, conv_id: str) -> None:
        try:
            os.unlink(self._path(conv_id))
        except OSError:
            pass

    def _prune(self) -> None:
        for stale in self.list()[MAX_CONVERSATIONS:]:
            self.delete(stale["id"])
