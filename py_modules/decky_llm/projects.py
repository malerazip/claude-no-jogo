"""One project folder per game, in the player's home so it shows in Desktop Mode.

    ~/ClaudeNoJogo/Jogos/<Nome do jogo>/
        instrucoes.md   rules for this game, added to the system prompt
        projeto.json    {"sites": [...], "modelo": "rapido|equilibrado|melhor"}
        memoria.txt     the character memory (see memory.py)
        arquivos/       reference files Claude reads (guides, notes, prints)
        conversas/      this game's saved conversations (see conversations.py)

A new folder is seeded from a bundled starter project when one exists for the
game (matched by Steam app id or name), otherwise from a short template.

Nothing here imports `decky`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import unicodedata
from typing import Any, Dict, List, Optional

from .memory import game_key

INSTRUCTIONS_FILE = "instrucoes.md"
CONFIG_FILE = "projeto.json"
MEMORY_FILE = "memoria.txt"
FILES_DIR = "arquivos"
CONVERSATIONS_DIR = "conversas"

MAX_INSTRUCTIONS = 6000
#: Text files inlined for providers that cannot open files themselves.
INLINE_SUFFIXES = (".md", ".txt", ".json", ".csv")
INLINE_MAX_FILE = 12_000
INLINE_MAX_TOTAL = 30_000
MAX_LISTED_FILES = 40

TIER_NAMES = {
    "rapido": "fast", "rápido": "fast", "fast": "fast",
    "equilibrado": "balanced", "balanced": "balanced",
    "melhor": "best", "best": "best",
}

TEMPLATE = """# Instruções para {name}

Escreva aqui as regras que o Claude deve seguir só neste jogo. Exemplos:
- qual build ou estilo você está seguindo e de qual guia
- o que ele nunca deve sugerir (ex.: gastar um recurso que você está guardando)
- como você quer as respostas (ex.: sempre dizer o teleporte mais próximo)

Coloque guias, anotações e prints na pasta "arquivos" ao lado deste arquivo.
"""


def folder_name(game: Any) -> Optional[str]:
    """A readable, filesystem-safe folder name: the game's own name."""
    if not isinstance(game, dict):
        return None
    name = game.get("name")
    if not isinstance(name, str):
        return None
    name = re.sub(r"[\x00-\x1f/\\:*?\"<>|]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip().strip(".").strip()[:80]
    return name or None


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class Projects:
    def __init__(self, root: str, starters_dir: Optional[str] = None) -> None:
        self.root = root
        self.starters_dir = starters_dir
        self._lock = threading.Lock()

    # -- folders ------------------------------------------------------------

    def dir_for(self, game: Any, create: bool = True) -> Optional[str]:
        name = folder_name(game)
        if not name:
            return None
        path = os.path.join(self.root, name)
        if create and not os.path.isdir(path):
            with self._lock:
                if not os.path.isdir(path):
                    self._create(path, game, name)
        return path if os.path.isdir(path) or not create else None

    def _starter_for(self, game: Any) -> Optional[str]:
        if not self.starters_dir or not os.path.isdir(self.starters_dir):
            return None
        candidates = [game_key(game) or ""]
        name = folder_name(game)
        if name:
            candidates.append("name-" + _slug(name))
        for candidate in candidates:
            path = os.path.join(self.starters_dir, candidate)
            if candidate and os.path.isdir(path):
                return path
        return None

    def _create(self, path: str, game: Any, name: str) -> None:
        starter = self._starter_for(game)
        if starter:
            shutil.copytree(starter, path)
        else:
            os.makedirs(path)
            with open(os.path.join(path, INSTRUCTIONS_FILE), "w", encoding="utf-8") as handle:
                handle.write(TEMPLATE.format(name=name))
        os.makedirs(os.path.join(path, FILES_DIR), exist_ok=True)
        os.makedirs(os.path.join(path, CONVERSATIONS_DIR), exist_ok=True)

    def memory_path(self, game: Any) -> Optional[str]:
        path = self.dir_for(game)
        return os.path.join(path, MEMORY_FILE) if path else None

    def conversations_dir(self, game: Any) -> Optional[str]:
        path = self.dir_for(game)
        return os.path.join(path, CONVERSATIONS_DIR) if path else None

    # -- contents -----------------------------------------------------------

    def instructions(self, game: Any) -> str:
        path = self.dir_for(game)
        if not path:
            return ""
        try:
            with open(os.path.join(path, INSTRUCTIONS_FILE), encoding="utf-8") as handle:
                text = handle.read().strip()
        except OSError:
            return ""
        if text == TEMPLATE.format(name=folder_name(game)).strip():
            return ""  # untouched template: nothing the player asked for
        return text[:MAX_INSTRUCTIONS]

    def set_instructions(self, game: Any, text: str) -> str:
        path = self.dir_for(game)
        if not path:
            raise ValueError("no game")
        body = (text or "").strip()[:MAX_INSTRUCTIONS]
        with open(os.path.join(path, INSTRUCTIONS_FILE), "w", encoding="utf-8") as handle:
            handle.write(body + "\n")
        return body

    def config(self, game: Any) -> Dict[str, Any]:
        path = self.dir_for(game)
        if not path:
            return {}
        try:
            with open(os.path.join(path, CONFIG_FILE), encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        sites = [
            s.strip().lower() for s in data.get("sites", [])
            if isinstance(s, str) and re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", s.strip().lower())
        ]
        tier = TIER_NAMES.get(str(data.get("modelo", "")).strip().lower(), "")
        result: Dict[str, Any] = {"sites": sites[:12], "tier": tier}
        if data.get("pob2") is True:
            result["pob2"] = True
            link = data.get("build_pob")
            result["build_pob"] = link.strip() if isinstance(link, str) else ""
        return result

    def update_config(self, game: Any, patch: Dict[str, Any]) -> Dict[str, Any]:
        """Change keys of projeto.json, keeping the rest of the file."""
        path = self.dir_for(game)
        if not path:
            raise ValueError("no game")
        file = os.path.join(path, CONFIG_FILE)
        try:
            with open(file, encoding="utf-8") as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        data.update(patch)
        with open(file, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        return self.config(game)

    def files(self, game: Any) -> List[Dict[str, Any]]:
        path = self.dir_for(game)
        if not path:
            return []
        base = os.path.join(path, FILES_DIR)
        found: List[Dict[str, Any]] = []
        for dirpath, _dirs, names in os.walk(base):
            for filename in sorted(names):
                if filename.startswith("."):
                    continue
                full = os.path.join(dirpath, filename)
                try:
                    size = os.path.getsize(full)
                except OSError:
                    continue
                found.append({"name": os.path.relpath(full, base), "path": full, "size": size})
                if len(found) >= MAX_LISTED_FILES:
                    return found
        return found

    def info(self, game: Any) -> Dict[str, Any]:
        path = self.dir_for(game)
        if not path:
            return {"path": None}
        config = self.config(game)
        return {
            "path": path,
            "name": folder_name(game),
            "instructions": self.instructions(game),
            "files": [{"name": f["name"], "size": f["size"]} for f in self.files(game)],
            "sites": config.get("sites", []),
            "tier": config.get("tier", ""),
            "pob2": bool(config.get("pob2")),
            "build_pob": config.get("build_pob", ""),
        }

    # -- what the model sees -----------------------------------------------

    def system_block(self, game: Any) -> str:
        text = self.instructions(game)
        if not text:
            return ""
        return f"## Instruções do jogador para {folder_name(game)}\n{text}"

    def context_block(self, game: Any, can_read_files: bool) -> str:
        files = self.files(game)
        if not files:
            return ""
        if can_read_files:
            lines = ["[Arquivos de referência do jogador para este jogo; abra com Read quando ajudarem]"]
            lines += [f"- {f['path']}" for f in files]
            return "\n".join(lines)
        lines = ["[Arquivos de referência do jogador para este jogo]"]
        total = 0
        for f in files:
            if not f["name"].lower().endswith(INLINE_SUFFIXES) or f["size"] > INLINE_MAX_FILE:
                lines.append(f"- {f['name']} (não incluído)")
                continue
            if total + f["size"] > INLINE_MAX_TOTAL:
                lines.append(f"- {f['name']} (não incluído: limite de tamanho)")
                continue
            try:
                with open(f["path"], encoding="utf-8", errors="replace") as handle:
                    body = handle.read()
            except OSError:
                continue
            total += f["size"]
            lines.append(f"--- {f['name']} ---\n{body.strip()}")
        return "\n".join(lines)
