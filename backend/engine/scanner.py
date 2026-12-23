"""Directory scanner: finds videos and detects existing sibling .srt files."""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

_NAT_RE = re.compile(r"(\d+)")


def _natural_key(text: str) -> list:
    return [int(tok) if tok.isdigit() else tok.lower() for tok in _NAT_RE.split(text)]

VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm", ".wmv", ".flv", ".ts"}


def srt_path_for(video_path: str | os.PathLike) -> str:
    """Same folder, same base name: /dir/VideoName.mp4 -> /dir/VideoName.srt"""
    p = Path(video_path)
    return str(p.with_suffix(".srt"))


@dataclass
class VideoEntry:
    path: str
    name: str
    size: int
    has_srt: bool
    srt_path: str

    def to_dict(self):
        return asdict(self)


def scan(folder: str, recursive: bool = False) -> list[VideoEntry]:
    root = Path(folder)
    if not root.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")
    it = root.rglob("*") if recursive else root.iterdir()
    out: list[VideoEntry] = []
    for p in it:
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS and not p.name.startswith("._"):
            srt = srt_path_for(p)
            out.append(VideoEntry(str(p), p.name, p.stat().st_size, os.path.exists(srt), srt))
    out.sort(key=lambda e: _natural_key(e.path))
    return out
