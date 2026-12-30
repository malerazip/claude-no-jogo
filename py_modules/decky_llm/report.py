"""The error report: one text file with what is needed to diagnose a problem.

It holds the plugin and device versions, settings (secrets masked), Claude
Code and voice status, the latest errors and the tail of the plugin log. Any
key or token that still slipped into a log line is masked before writing.

Nothing here imports `decky`.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import deque
from typing import Any, Deque, Dict, List, Optional

LOG_TAIL_LINES = 300

#: Patterns that look like secrets, masked wherever they appear.
_SECRETS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|password|secret|authorization)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]{6,}"),
    re.compile(r"https://claude\.ai/oauth/authorize\S+"),
    re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),
]


def redact(text: str) -> str:
    for pattern in _SECRETS:
        if pattern.groups:
            text = pattern.sub(lambda m: m.group(1) + "[oculto]", text)
        else:
            text = pattern.sub("[oculto]", text)
    return text


class ErrorLog:
    """The last few errors the plugin returned, newest last."""

    def __init__(self, size: int = 30) -> None:
        self._items: Deque[Dict[str, Any]] = deque(maxlen=size)

    def add(self, where: str, error: Dict[str, Any]) -> None:
        self._items.append({
            "quando": time.strftime("%d/%m %H:%M:%S"),
            "onde": where,
            "codigo": error.get("code", ""),
            "mensagem": error.get("message", ""),
            "detalhe": (error.get("detail") or "")[:1500],
        })

    def items(self) -> List[Dict[str, Any]]:
        return list(self._items)


def tail(path: Optional[str], lines: int = LOG_TAIL_LINES) -> str:
    if not path or not os.path.isfile(path):
        return "(log não encontrado)"
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return "".join(deque(handle, maxlen=lines))
    except OSError as exc:
        return f"(não consegui ler o log: {exc})"


def build(sections: Dict[str, Any], errors: List[Dict[str, Any]], log_path: Optional[str]) -> str:
    out = [
        "RELATÓRIO DE ERRO · Claude no Jogo",
        f"Gerado em {time.strftime('%d/%m/%Y %H:%M:%S')}",
        "Não contém chaves de API nem login. Pode mandar este arquivo.",
        "",
    ]
    for title, value in sections.items():
        out.append(f"== {title} ==")
        if isinstance(value, (dict, list)):
            out.append(json.dumps(value, ensure_ascii=False, indent=2, default=str))
        else:
            out.append(str(value))
        out.append("")
    out.append("== Últimos erros ==")
    if errors:
        for item in errors:
            out.append(f"[{item['quando']}] {item['onde']}: {item['mensagem']} ({item['codigo']})")
            if item["detalhe"]:
                out.append(f"    {item['detalhe']}")
    else:
        out.append("(nenhum erro desde que o plugin abriu)")
    out.append("")
    out.append(f"== Final do log ({log_path or 'sem caminho'}) ==")
    out.append(tail(log_path))
    return redact("\n".join(out))


def write(path: str, text: str) -> Dict[str, Any]:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return {"path": path, "size": len(text.encode("utf-8"))}
