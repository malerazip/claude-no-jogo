"""Per-game character memory.

What the player tells the assistant about their character (build, level,
items, decisions, what they are saving for) is kept in one small text file per
game and sent with every question about that game, so answers fit *their*
character instead of a generic one.

The model keeps the file up to date itself. When a turn teaches it something
durable, it ends the reply with a block like::

    <memoria>
    + Build: Caçadora Spirit Walker, lacaios
    - Nível 12
    + Nível 18
    </memoria>

`+ fact` adds a line, `- fact` removes the line that matches it. The block is
stripped from the reply before the player sees it, and the changes are
reported back so the UI can say what was saved.

Nothing here imports `decky`, so it is tested like the rest of the backend.
"""

from __future__ import annotations

import os
import re
import tempfile
import threading
import unicodedata
from typing import Any, Callable, Dict, List, Optional, Tuple

#: Hard caps so a runaway model cannot grow the file without bound.
MAX_LINES = 60
MAX_LINE_LENGTH = 240
MAX_CHARS = 6000

_BLOCK = re.compile(r"<memoria>(.*?)(?:</memoria>|\Z)", re.IGNORECASE | re.DOTALL)

#: Appended to the system prompt whenever memory is on. Kept out of the
#: user-editable prompt so editing that cannot break the protocol.
INSTRUCTIONS = """
## Memória do personagem
Cada pergunta pode trazer um bloco "Memória do personagem" com o que o jogador \
já contou sobre o personagem dele neste jogo. Use essa memória para adaptar a \
resposta (build, nível, itens, decisões, recursos que ele está guardando).

Quando o jogador disser algo duradouro sobre o personagem dele (classe, build, \
nível, itens equipados ou guardados, escolhas de história, metas), ou quando \
algo da memória ficar desatualizado, termine a resposta com um bloco assim:

<memoria>
+ fato novo, curto, em uma linha
- texto exato de uma linha da memória que deixou de valer
</memoria>

Regras: só fatos que ele afirmou ou que aparecem claramente na tela; nada de \
palpites, dicas suas ou coisas passageiras. Para atualizar um valor (ex.: \
nível), remova a linha antiga e adicione a nova. Se nada mudou, não escreva o \
bloco. Nunca mencione o bloco nem a memória na resposta.
""".strip()


def game_key(game: Any) -> Optional[str]:
    """A stable file name for a game: the Steam app id, or a slug of the name."""
    if not isinstance(game, dict):
        return None
    appid = game.get("appid")
    if isinstance(appid, int) and appid > 0 and game.get("steam", True):
        return f"steam-{appid}"
    name = game.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    slug = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")[:60]
    return f"name-{slug}" if slug else None


def _normalize(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip().lstrip("-*•").strip()).casefold()


def _clean_lines(text: str) -> List[str]:
    lines: List[str] = []
    for raw in (text or "").splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if line:
            lines.append(line[:MAX_LINE_LENGTH])
    return lines[-MAX_LINES:]


def parse_updates(reply: str) -> Tuple[str, List[str], List[str]]:
    """Split a reply into (visible text, lines to add, lines to remove)."""
    adds: List[str] = []
    removes: List[str] = []
    for block in _BLOCK.findall(reply or ""):
        for raw in block.splitlines():
            line = raw.strip()
            if line.startswith("+"):
                fact = line[1:].strip()
                if fact:
                    adds.append(fact[:MAX_LINE_LENGTH])
            elif line.startswith("-"):
                fact = line[1:].strip()
                if fact:
                    removes.append(fact)
    visible = _BLOCK.sub("", reply or "").rstrip()
    return visible, adds, removes


class GameMemory:
    """One text file per game: `path_for(game)`, or `<root>/<game key>.txt`."""

    def __init__(
        self, root: str, path_for: Optional[Callable[[Any], Optional[str]]] = None
    ) -> None:
        self.root = root
        self.path_for = path_for
        self._lock = threading.Lock()

    def _path(self, game: Any) -> Optional[str]:
        if not game_key(game):
            return None
        if self.path_for is not None:
            return self.path_for(game)
        return os.path.join(self.root, f"{game_key(game)}.txt")

    def get(self, game: Any) -> str:
        path = self._path(game)
        if not path:
            return ""
        try:
            with open(path, encoding="utf-8") as handle:
                return handle.read().strip()
        except OSError:
            return ""

    def set(self, game: Any, text: str) -> str:
        path = self._path(game)
        if not path:
            raise ValueError("no game")
        folder = os.path.dirname(path)
        lines = _clean_lines(text)
        body = "\n".join(lines)
        while len(body) > MAX_CHARS and lines:
            lines.pop(0)
            body = "\n".join(lines)
        with self._lock:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            if not body:
                try:
                    os.unlink(path)
                except OSError:
                    pass
                return ""
            fd, tmp = tempfile.mkstemp(dir=folder, prefix=".mem-")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(body + "\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        return body

    def clear(self, game: Any) -> None:
        self.set(game, "")

    def apply(self, game: Any, reply: str) -> Tuple[str, Dict[str, List[str]]]:
        """Strip the memory block from `reply` and apply it to this game.

        Returns the visible reply and what actually changed.
        """
        visible, adds, removes = parse_updates(reply)
        changes: Dict[str, List[str]] = {"added": [], "removed": []}
        if not game_key(game) or not (adds or removes):
            return visible, changes
        lines = _clean_lines(self.get(game))
        for fact in removes:
            wanted = _normalize(fact)
            kept = [line for line in lines if _normalize(line) != wanted]
            if len(kept) != len(lines):
                changes["removed"].append(fact)
            lines = kept
        existing = {_normalize(line) for line in lines}
        for fact in adds:
            if _normalize(fact) not in existing:
                lines.append(fact)
                existing.add(_normalize(fact))
                changes["added"].append(fact)
        if changes["added"] or changes["removed"]:
            self.set(game, "\n".join(lines))
        return visible, changes

    def describe(self, game: Any) -> str:
        """The block sent with a question, or "" when there is nothing saved."""
        text = self.get(game)
        if not text:
            return "[Memória do personagem neste jogo: vazia ainda]"
        return "[Memória do personagem neste jogo, salva pelo jogador]\n" + text
