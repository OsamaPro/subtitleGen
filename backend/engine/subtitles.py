"""Detection, extraction, and merging of embedded (container) and external subtitle files."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from . import ocr
from .srt import Segment, parse_srt

SUBTITLE_EXTS = {".srt", ".ass", ".ssa", ".vtt", ".sub", ".sbv", ".smi"}
TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "utf8", "tx3g", "sami"}
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_STREAM_RE = re.compile(r"Stream\s+#0:\d+(?:\[[^\]]+\])?(?:\(([^)]+)\))?.*?:\s*Subtitle:\s*([a-zA-Z0-9_]+)")
_TAG_RE = re.compile(r"\{\\[^}]*\}|<[^>]+>")

_LANG_MAP = {
    "ar": "العربية", "ara": "العربية", "arabic": "العربية",
    "en": "الإنجليزية", "eng": "الإنجليزية", "english": "الإنجليزية",
    "zh": "الصينية", "zho": "الصينية", "chi": "الصينية", "chs": "الصينية", "cht": "الصينية", "chinese": "الصينية",
    "ja": "اليابانية", "jpn": "اليابانية", "japanese": "اليابانية",
    "ko": "الكورية", "kor": "الكورية", "korean": "الكورية",
    "fr": "الفرنسية", "fra": "الفرنسية", "fre": "الفرنسية", "french": "الفرنسية",
    "es": "الإسبانية", "spa": "الإسبانية", "spanish": "الإسبانية",
    "de": "الألمانية", "deu": "الألمانية", "ger": "الألمانية", "german": "الألمانية",
    "it": "الإيطالية", "ita": "الإيطالية", "italian": "الإيطالية",
    "pt": "البرتغالية", "por": "البرتغالية", "portuguese": "البرتغالية",
    "ru": "الروسية", "rus": "الروسية", "russian": "الروسية",
    "tr": "التركية", "tur": "التركية", "turkish": "التركية",
    "fa": "الفارسية", "fas": "الفارسية", "per": "الفارسية", "persian": "الفارسية",
    "ur": "الأردية", "urd": "الأردية", "urdu": "الأردية",
    "hi": "الهندية", "hin": "الهندية", "hindi": "الهندية",
    "id": "الإندونيسية", "ind": "الإندونيسية",
    "nl": "الهولندية", "nld": "الهولندية", "dut": "الهولندية",
    "he": "العبرية", "heb": "العبرية",
    "th": "التايلاندية", "tha": "التايلاندية",
    "el": "اليونانية", "ell": "اليونانية", "gre": "اليونانية",
}


def _lang_label(code: str) -> str:
    c = (code or "").strip().lower().replace("_", "-")
    if not c or c == "und":
        return ""
    if c in _LANG_MAP:
        return _LANG_MAP[c]
    base = c.split("-")[0]
    return _LANG_MAP.get(base, code)


def _guess_text_lang(path: Path) -> tuple[str, str]:
    """Fast heuristic language detection from the first ~4KB of an external subtitle file."""
    try:
        raw = path.read_bytes()[:4096].decode("utf-8-sig", errors="ignore")
    except OSError:
        return "", "غير محددة"
    # Strip ASS header lines, timestamps, and markup tags
    lines = []
    for ln in raw.splitlines():
        s = ln.strip()
        if not s or "-->" in s or s.isdigit() or s.startswith(("[", "Format:", "Style:", "Title:", "ScriptType:", "PlayRes", "WEBVTT")):
            continue
        if s.startswith("Dialogue:"):
            parts = s.split(",", 9)
            s = parts[-1] if len(parts) >= 10 else s
        lines.append(_TAG_RE.sub("", s))
    sample = " ".join(lines)
    if not sample:
        return "", "غير محددة"

    ar = sum(0x0600 <= ord(c) <= 0x06FF for c in sample)
    jp = sum(0x3040 <= ord(c) <= 0x30FF for c in sample)
    cjk = sum(0x4E00 <= ord(c) <= 0x9FFF for c in sample)
    ko = sum(0xAC00 <= ord(c) <= 0xD7AF for c in sample)
    ru = sum(0x0400 <= ord(c) <= 0x04FF for c in sample)
    he = sum(0x0590 <= ord(c) <= 0x05FF for c in sample)
    hi = sum(0x0900 <= ord(c) <= 0x097F for c in sample)
    th = sum(0x0E00 <= ord(c) <= 0x0E7F for c in sample)
    lat = sum(("a" <= c.lower() <= "z") for c in sample)

    counts = [("ar", ar), ("ja", jp), ("zh", cjk), ("ko", ko), ("ru", ru), ("he", he), ("hi", hi), ("th", th), ("en", lat)]
    best_code, best_n = max(counts, key=lambda x: x[1])
    if best_n == 0:
        return "", "غير محددة"
    if best_code == "zh" and jp >= 2:
        best_code = "ja"
    if best_code == "ar":
        if any(ch in sample for ch in "ٹڈڑںے"):
            best_code = "ur"
        elif any(ch in sample for ch in "پچژگ"):
            best_code = "fa"
    elif best_code == "en":
        low = sample.lower()
        if any(ch in low for ch in "ğış"):
            best_code = "tr"
        elif any(ch in low for ch in "¿¡ñ"):
            best_code = "es"
        elif any(ch in low for ch in "ßäöü"):
            best_code = "de"
        elif any(w in f" {low} " for w in (" le ", " la ", " les ", " est ", " je ", " vous ", " pas ")):
            best_code = "fr"
    return best_code, _LANG_MAP.get(best_code, best_code)


def _clean_text(t: str) -> str:
    return _TAG_RE.sub("", t).strip()


def detect_subtitles(ffmpeg: str, video_path: str) -> list[dict]:
    """Finds external sibling subtitle files and embedded text subtitle tracks for a video."""
    vp = Path(video_path)
    stem_low = vp.stem.lower()
    sources: list[dict] = []

    # 1) External subtitle files in the same folder with matching base name
    ext_idx = 0
    if vp.parent.is_dir():
        for f in sorted(vp.parent.iterdir(), key=lambda p: p.name.lower()):
            if not f.is_file() or f.suffix.lower() not in SUBTITLE_EXTS:
                continue
            fstem = f.stem.lower()
            if fstem == stem_low or fstem.startswith(stem_low + "."):
                lang = f.stem[len(vp.stem) + 1:] if fstem.startswith(stem_low + ".") else ""
                lang_lbl = _lang_label(lang)
                if not lang_lbl:
                    g_code, g_lbl = _guess_text_lang(f)
                    lang = lang or g_code
                    lang_lbl = g_lbl
                sources.append({
                    "id": f"ext:{ext_idx}",
                    "kind": "external",
                    "label": f"ملف خارجي: {f.name}",
                    "path": str(f),
                    "format": f.suffix.lstrip(".").lower(),
                    "language": lang,
                    "language_label": lang_lbl,
                    "stream_index": None,
                })
                ext_idx += 1

    # 2) Embedded text subtitle tracks inside the video container
    if ffmpeg and vp.is_file():
        r = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(vp)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=_NO_WINDOW,
        )
        s_idx = 0
        for line in r.stderr.splitlines():
            m = _STREAM_RE.search(line)
            if not m:
                continue
            lang, codec = (m.group(1) or "").strip(), m.group(2).lower()
            if codec in TEXT_CODECS:
                lang_lbl = _lang_label(lang) or "غير محددة"
                sources.append({
                    "id": f"emb:{s_idx}",
                    "kind": "embedded",
                    "label": f"ترجمة مدمجة #{s_idx + 1} ({lang_lbl} — {codec})",
                    "path": str(vp),
                    "format": codec,
                    "language": lang,
                    "language_label": lang_lbl,
                    "stream_index": s_idx,
                })
            s_idx += 1

    return sources


def load_subtitle_segments(ffmpeg: str, source: dict, tmpdir: str) -> list[Segment]:
    """Loads subtitle cues from an external file or embedded stream into `Segment`s."""
    if source["kind"] == "external" and source["format"] == "srt":
        raw = Path(source["path"]).read_text(encoding="utf-8-sig", errors="replace")
        segs = parse_srt(raw)
    else:
        out_srt = os.path.join(tmpdir, "extracted_sub.srt")
        cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", source["path"]]
        if source["kind"] == "embedded" and source["stream_index"] is not None:
            cmd += ["-map", f"0:s:{source['stream_index']}"]
        cmd += ["-f", "srt", out_srt]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=_NO_WINDOW)
        if r.returncode != 0 or not os.path.isfile(out_srt):
            raise RuntimeError(f"فشل استخراج الترجمة المكتشفة: {r.stderr[-400:]}")
        raw = Path(out_srt).read_text(encoding="utf-8-sig", errors="replace")
        segs = parse_srt(raw)

    cleaned: list[Segment] = []
    for s in segs:
        txt = _clean_text(s.text)
        if txt:
            cleaned.append(Segment(s.start, s.end, txt))
    return cleaned


def merge_segments(detected: list[Segment], ocr_segs: list[Segment]) -> list[Segment]:
    """Merges detected subtitle cues with OCR cues, dropping overlapping duplicates."""
    merged = list(detected)
    for o in ocr_segs:
        dup = False
        for d in detected:
            overlaps = o.start <= d.end + 0.5 and o.end >= d.start - 0.5
            if overlaps and ocr.similar(d.text, o.text, 0.72):
                dup = True
                break
        if not dup:
            merged.append(o)
    merged.sort(key=lambda s: (s.start, s.end))
    return merged
