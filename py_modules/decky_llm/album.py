"""The prints that go with the next question.

Two sources, mixed in the order they were taken:

* Steam screenshots (Steam + R1) taken since the last question, found in
  Steam's own folder: ~/.local/share/Steam/userdata/<id>/760/remote/<app>/
  screenshots/*.jpg. The player keeps using the button they know.
* Frames the plugin captures itself (quick questions, the capture button,
  the voice shortcut).

Up to MAX_PRINTS go with one question; the oldest are dropped past that.

Nothing here imports `decky`.
"""

from __future__ import annotations

import glob
import os
import time
from typing import Any, Dict, List, Optional, Set

MAX_PRINTS = 8

STEAM_ROOTS = (
    ".local/share/Steam/userdata",
    ".steam/steam/userdata",
    ".steam/root/userdata",
)


def steam_screenshots(home: str, since: float) -> List[Dict[str, Any]]:
    """Steam screenshots newer than `since`, oldest first."""
    seen: Set[str] = set()
    found: List[Dict[str, Any]] = []
    for root in STEAM_ROOTS:
        pattern = os.path.join(home, root, "*", "760", "remote", "*", "screenshots", "*.jpg")
        for path in glob.glob(pattern):
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if mtime > since:
                found.append({"path": path, "time": mtime, "source": "steam"})
    found.sort(key=lambda item: item["time"])
    return found


class Album:
    def __init__(self, home: Optional[str]) -> None:
        self.home = home
        self.captures: List[Dict[str, Any]] = []
        self.since = time.time()
        self.skipped: Set[str] = set()

    def add_capture(self, path: str) -> None:
        self.captures = [c for c in self.captures if c["path"] != path]
        self.captures.append({"path": path, "time": time.time(), "source": "plugin"})
        self.captures = self.captures[-MAX_PRINTS:]

    def items(self) -> List[Dict[str, Any]]:
        steam = steam_screenshots(self.home, self.since) if self.home else []
        merged = [i for i in steam + self.captures
                  if i["path"] not in self.skipped and os.path.isfile(i["path"])]
        merged.sort(key=lambda item: item["time"])
        return merged[-MAX_PRINTS:]

    def remove(self, path: str) -> None:
        self.captures = [c for c in self.captures if c["path"] != path]
        self.skipped.add(path)

    def clear(self, sent: Optional[List[Dict[str, Any]]] = None) -> None:
        """Start fresh: nothing pending, and older Steam prints stay out.

        `sent` are the prints that just went out; anything up to the newest of
        them stays out even if the clock and the file times disagree."""
        newest = max((item["time"] for item in sent or []), default=0.0)
        self.captures = []
        self.skipped = set()
        self.since = max(time.time(), newest)
