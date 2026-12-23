"""User & system audit log (append-only JSONL)."""
from __future__ import annotations

import getpass
import json
import platform
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

from .paths import data_dir

_lock = threading.Lock()


def current_user() -> str:
    try:
        return getpass.getuser()
    except Exception:
        return "unknown"


def _file():
    return data_dir() / "audit.jsonl"


def log(action: str, level: str = "info", model: str | None = None, **details: Any) -> dict:
    entry = {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "user": current_user(),
        "host": platform.node(),
        "level": level,
        "action": action,
        "model": model,
        "details": details,
    }
    with _lock:
        with _file().open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def tail(limit: int = 200) -> list[dict]:
    p = _file()
    if not p.exists():
        return []
    with _lock:
        with p.open("r", encoding="utf-8", errors="replace") as f:
            lines = deque(f, maxlen=limit)
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out
