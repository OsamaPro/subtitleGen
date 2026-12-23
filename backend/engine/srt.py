"""SRT model, formatting and UTF-8 writer."""
from __future__ import annotations

import os
import re
import textwrap
from dataclasses import dataclass


@dataclass
class Segment:
    start: float
    end: float
    text: str
    translation: str = ""


def fmt_ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def wrap(text: str, max_chars: int = 48) -> str:
    text = re.sub(r"\s+", " ", text.replace("\n", " ")).strip()
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    lines = textwrap.wrap(text, width=max(max_chars, len(text) // 2 + 1))
    return "\n".join(lines[:3])


def render(segments: list[Segment], use_translation: bool = True, max_chars: int = 48) -> str:
    blocks = []
    n = 0
    for seg in segments:
        txt = (seg.translation if use_translation and seg.translation else seg.text).strip()
        if not txt:
            continue
        n += 1
        end = seg.end if seg.end > seg.start else seg.start + 1.0
        blocks.append(f"{n}\n{fmt_ts(seg.start)} --> {fmt_ts(end)}\n{wrap(txt, max_chars)}\n")
    return "\n".join(blocks)


def write_srt(path: str, segments: list[Segment], bom: bool = False, max_chars: int = 48) -> str:
    content = render(segments, True, max_chars)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8-sig" if bom else "utf-8", newline="\n") as f:
        f.write(content)
    os.replace(tmp, path)
    return path


_TS = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


def parse_srt(content: str) -> list[Segment]:
    out = []
    for block in re.split(r"\r?\n\s*\r?\n", content.strip().lstrip("\ufeff")):
        lines = block.strip().splitlines()
        for i, line in enumerate(lines):
            m = _TS.search(line)
            if m:
                g = list(map(int, m.groups()))
                st = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
                en = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
                out.append(Segment(st, en, "\n".join(lines[i + 1:])))
                break
    return out
