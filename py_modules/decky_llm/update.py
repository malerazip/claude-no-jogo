"""Finding a newer version of the plugin.

Two places are checked:

* the player's Downloads folder (and ~/ClaudeNoJogo): any
  claude-no-jogo*.zip whose package.json says it is newer;
* optionally an update link (settings "update_url"): a small JSON file
  {"version": "0.7.0", "url": "https://…/claude-no-jogo.zip", "sha256": "…"}.

The install itself is done by Decky ("utilities/install_plugin"), which asks
the player to confirm and checks the SHA-256 we pass. Settings, projects,
conversations and the voice/PoB2 downloads all live outside the plugin folder,
so an update keeps them.

Nothing here imports `decky`.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import urllib.request
import zipfile
from typing import Any, Dict, List, Optional, Tuple

from .http import _shared_context

PACKAGE_NAME = "claude-no-jogo"
SEARCH_DIRS = ("Downloads", "Download", "ClaudeNoJogo", "Desktop")


def parse_version(text: str) -> Tuple[int, ...]:
    match = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", str(text or ""))
    return tuple(int(part) for part in match.groups()) if match else (0, 0, 0)


def current_version(plugin_dir: str) -> str:
    try:
        with open(os.path.join(plugin_dir, "package.json"), encoding="utf-8") as handle:
            return str(json.load(handle).get("version", "0.0.0"))
    except (OSError, ValueError):
        return "0.0.0"


def zip_info(path: str) -> Optional[Dict[str, Any]]:
    """Version and checksum of a plugin ZIP, or None if it is not ours."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = [n for n in archive.namelist() if n.count("/") == 1 and n.endswith("/package.json")]
            if not names:
                return None
            data = json.loads(archive.read(names[0]).decode("utf-8"))
    except (OSError, ValueError, zipfile.BadZipFile, KeyError):
        return None
    if data.get("name") != PACKAGE_NAME:
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return {
        "path": path,
        "version": str(data.get("version", "0.0.0")),
        "sha256": digest.hexdigest(),
        "source": "arquivo",
    }


def local_candidates(home: str) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    for folder in SEARCH_DIRS:
        for path in glob.glob(os.path.join(home, folder, f"{PACKAGE_NAME}*.zip")):
            info = zip_info(path)
            if info:
                found.append(info)
    return found


def online_candidate(url: str, timeout: float = 15) -> Optional[Dict[str, Any]]:
    if not url or not url.startswith("https://"):
        return None
    request = urllib.request.Request(url, headers={"User-Agent": PACKAGE_NAME})
    with urllib.request.urlopen(request, timeout=timeout, context=_shared_context()) as response:
        data = json.loads(response.read(64_000).decode("utf-8"))
    link = str(data.get("url", ""))
    sha = str(data.get("sha256", "")).lower()
    if not link.startswith("https://") or not re.fullmatch(r"[0-9a-f]{64}", sha):
        return None
    return {"url": link, "version": str(data.get("version", "0.0.0")), "sha256": sha, "source": "internet"}


def check(plugin_dir: str, home: str, update_url: str = "") -> Dict[str, Any]:
    current = current_version(plugin_dir)
    candidates = local_candidates(home)
    online_error = ""
    if update_url:
        try:
            remote = online_candidate(update_url)
            if remote:
                candidates.append(remote)
        except Exception as exc:  # noqa: BLE001 - offline is normal on a handheld
            online_error = str(exc)
    newer = [c for c in candidates if parse_version(c["version"]) > parse_version(current)]
    newer.sort(key=lambda c: parse_version(c["version"]), reverse=True)
    best = newer[0] if newer else None
    if best and best.get("path"):
        best = {**best, "artifact": "file://" + best["path"]}
    elif best:
        best = {**best, "artifact": best["url"]}
    return {"current": current, "update": best, "onlineError": online_error}
