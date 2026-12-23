"""Hardcoded-subtitle extraction: ROI frames -> frame diffing -> OCR -> timed segments."""
from __future__ import annotations

import difflib
import importlib.util
import re
import threading
from typing import Callable

from . import ffmpeg as ff
from .srt import Segment

ENGINES = ("paddle", "easyocr", "rapidocr", "unlimited_ocr2")
_MODULES = {"paddle": "paddleocr", "easyocr": "easyocr", "rapidocr": "rapidocr_onnxruntime", "unlimited_ocr2": "httpx"}


class OCRMissing(RuntimeError):
    def __init__(self, msg: str, engine: str = ""):
        super().__init__(msg)
        self.engine = engine


def available_engines() -> list[str]:
    return [e for e in ENGINES if importlib.util.find_spec(_MODULES[e]) is not None]


def resolve_engine(name: str) -> str:
    avail = available_engines()
    if name != "auto":
        if name not in avail:
            raise OCRMissing(f"OCR engine '{name}' is not installed (pip install {_MODULES[name]}).", name)
        return name
    if not avail:
        raise OCRMissing("No OCR engine installed. Install paddleocr, easyocr or rapidocr_onnxruntime.")
    return avail[0]


_PADDLE_LANG = {"ar": "arabic", "zh": "ch", "ja": "japan", "ko": "korean", "en": "en", "fr": "fr", "de": "german",
                "es": "es", "ru": "ru", "tr": "tr", "fa": "fa", "ur": "ur", "hi": "hi", "it": "it", "pt": "pt"}


class OCREngine:
    """Thin adapter over PaddleOCR (2.x/3.x), EasyOCR, RapidOCR."""

    def __init__(self, engine: str, languages: str = "en", gpu: bool = False,
                 api_base: str = "http://127.0.0.1:8081/v1", api_model: str = ""):
        self.engine = engine
        self.api_base = (api_base or "http://127.0.0.1:8081/v1").rstrip("/")
        self.api_model = api_model or ""
        langs = [l.strip() for l in languages.split(",") if l.strip()] or ["en"]
        if engine == "paddle":
            from paddleocr import PaddleOCR  # type: ignore
            lang = _PADDLE_LANG.get(langs[0], langs[0])
            try:
                self.impl = PaddleOCR(lang=lang, use_textline_orientation=False)  # 3.x
                self.v3 = True
            except TypeError:
                self.impl = PaddleOCR(lang=lang, use_angle_cls=False, show_log=False)  # 2.x
                self.v3 = False
        elif engine == "easyocr":
            import easyocr  # type: ignore
            from .paths import models_dir
            store = models_dir() / "easyocr"
            store.mkdir(parents=True, exist_ok=True)
            # download_enabled is decided by netguard: without consent any download attempt fails.
            self.impl = easyocr.Reader(langs, gpu=gpu, model_storage_directory=str(store), verbose=False)
        elif engine == "rapidocr":
            from .paths import register_nvidia_dlls
            register_nvidia_dlls()
            from rapidocr_onnxruntime import RapidOCR  # type: ignore
            kw: dict = {}
            try:
                import onnxruntime as ort  # type: ignore
                provs = set(ort.get_available_providers())
                if "CUDAExecutionProvider" in provs:
                    kw = {"det_use_cuda": True, "cls_use_cuda": True, "rec_use_cuda": True,
                          "det_model_path": None, "cls_model_path": None, "rec_model_path": None}
                elif "DmlExecutionProvider" in provs:
                    kw = {"det_use_dml": True, "cls_use_dml": True, "rec_use_dml": True,
                          "det_model_path": None, "cls_model_path": None, "rec_model_path": None}
            except Exception:
                pass
            try:
                self.impl = RapidOCR(**kw)
            except Exception:
                self.impl = RapidOCR()
        elif engine == "unlimited_ocr2":
            from .translator import _assert_local
            _assert_local(self.api_base)
            self.impl = None
        else:
            raise OCRMissing(f"Unknown OCR engine {engine}")

    def read(self, img) -> str:
        if self.engine == "unlimited_ocr2":
            import base64
            import cv2  # type: ignore
            import httpx
            ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if not ok:
                return ""
            b64 = base64.b64encode(buf.tobytes()).decode("ascii")
            # AtomicChat/Unlimited-OCR-2-GGUF: embedded Jinja template automatically injects
            # `<PAGE><__media__>Multi page parsing.` for image-only user content.
            payload = {
                "model": self.api_model or "unlimited-ocr-2",
                "temperature": 0.0,
                "max_tokens": 512,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }],
            }
            r = httpx.post(f"{self.api_base}/chat/completions", json=payload, timeout=60.0)
            r.raise_for_status()
            txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
            # Clean any markdown formatting or page tags returned by the VLM
            txt = re.sub(r"<[^>]+>", "", txt).replace("**", "").strip()
            return "\n".join(ln.strip() for ln in txt.splitlines() if ln.strip())
        lines: list[tuple[float, float, str]] = []  # (y, x, text)
        if self.engine == "paddle":
            if self.v3:
                for res in self.impl.predict(img) or []:
                    data = res.json.get("res", res) if hasattr(res, "json") else res
                    texts = data.get("rec_texts", [])
                    boxes = data.get("rec_polys", data.get("dt_polys", [[[0, i]] for i in range(len(texts))]))
                    scores = data.get("rec_scores", [1.0] * len(texts))
                    for t, b, s in zip(texts, boxes, scores):
                        if s >= 0.5 and t.strip():
                            lines.append((float(b[0][1]), float(b[0][0]), t))
            else:
                for page in self.impl.ocr(img, cls=False) or []:
                    for box, (t, s) in page or []:
                        if s >= 0.5 and t.strip():
                            lines.append((box[0][1], box[0][0], t))
        elif self.engine == "easyocr":
            for box, t, s in self.impl.readtext(img, detail=1, paragraph=False):
                if s >= 0.35 and t.strip():
                    lines.append((box[0][1], box[0][0], t))
        else:
            result, _ = self.impl(img)
            for box, t, s in result or []:
                if float(s) >= 0.5 and t.strip():
                    lines.append((box[0][1], box[0][0], t))
        return _join_lines(lines)


def _join_lines(items: list[tuple[float, float, str]]) -> str:
    """Group boxes into rows by Y, order rows top->bottom and boxes left->right."""
    if not items:
        return ""
    items.sort(key=lambda t: t[0])
    rows: list[list[tuple[float, float, str]]] = []
    for it in items:
        if rows and abs(rows[-1][0][0] - it[0]) < 18:
            rows[-1].append(it)
        else:
            rows.append([it])
    return "\n".join(" ".join(t for _, _, t in sorted(r, key=lambda t: t[1])) for r in rows).strip()


def _norm(t: str) -> str:
    return re.sub(r"[\W_]+", "", t.lower())


def similar(a: str, b: str, thr: float = 0.8) -> bool:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return na == nb
    return na == nb or difflib.SequenceMatcher(None, na, nb).ratio() >= thr


def _thumb(img):
    import numpy as np
    g = img.mean(axis=2)
    h, w = g.shape
    step = max(1, w // 200)
    return g[::step, ::step].astype(np.float32)


def extract_segments(video: str, ffmpeg: str, settings, engine: OCREngine,
                     progress: Callable[[float], None] | None = None,
                     cancel: threading.Event | None = None,
                     on_segment: Callable[[Segment, int], None] | None = None) -> list[Segment]:
    import numpy as np

    info = ff.probe(ffmpeg, video)
    if not info["width"]:
        raise RuntimeError("Could not read video dimensions")
    fps = max(0.5, min(10.0, float(settings.ocr_fps)))
    duration = info["duration"] or 1.0
    step = 1.0 / fps
    segments: list[Segment] = []
    prev_thumb = None
    prev_text = ""
    cur: Segment | None = None

    for ts, frame in ff.iter_frames(ffmpeg, video, fps, settings.ocr_roi, info["width"], info["height"], cancel=cancel):
        th = _thumb(frame)
        changed = prev_thumb is None or th.shape != prev_thumb.shape or \
            float(np.abs(th - prev_thumb).mean()) > settings.ocr_diff_threshold
        prev_thumb = th
        text = engine.read(frame) if changed else prev_text
        prev_text = text

        if cur and text and similar(cur.text, text):
            cur.end = ts + step
            if len(text) > len(cur.text):  # keep the most complete reading
                cur.text = text
        else:
            if cur:
                segments.append(cur)
                if on_segment:
                    on_segment(cur, len(segments))
                cur = None
            if text:
                cur = Segment(ts, ts + step, text)
        if progress:
            progress(min(1.0, ts / duration))
    if cur:
        segments.append(cur)

    # merge flicker: same text separated by a tiny gap
    merged: list[Segment] = []
    for s in segments:
        if merged and similar(merged[-1].text, s.text) and s.start - merged[-1].end <= step * 1.5:
            merged[-1].end = s.end
        elif s.end - s.start >= min(0.4, step):
            merged.append(s)
    return merged
