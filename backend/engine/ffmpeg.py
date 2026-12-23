"""FFmpeg helpers: locate binary, probe, extract 16 kHz WAV, stream cropped frames."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Iterator

from .paths import bin_dir, bundle_dirs

_EXE = ".exe" if sys.platform == "win32" else ""
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class FFmpegMissing(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


def find_ffmpeg(custom: str = "") -> str | None:
    if custom and Path(custom).is_file():
        return custom
    for d in [bin_dir(), *bundle_dirs()]:
        p = d / f"ffmpeg{_EXE}"
        if p.is_file():
            return str(p)
    return shutil.which("ffmpeg")


def require_ffmpeg(custom: str = "") -> str:
    p = find_ffmpeg(custom)
    if not p:
        raise FFmpegMissing("FFmpeg not found. Approve the FFmpeg download or set its path in settings.")
    return p


def version(ffmpeg: str) -> str:
    try:
        out = subprocess.run([ffmpeg, "-version"], capture_output=True, text=True, timeout=10,
                             creationflags=_NO_WINDOW).stdout
        return out.splitlines()[0] if out else ""
    except Exception:
        return ""


def probe(ffmpeg: str, video: str) -> dict:
    """Returns {'duration': float, 'width': int, 'height': int, 'has_audio': bool} via `ffmpeg -i` stderr."""
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", video], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
    err = r.stderr
    info = {"duration": 0.0, "width": 0, "height": 0, "has_audio": "Audio:" in err}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"Stream.*Video:.*?(\d{2,5})x(\d{2,5})", err)
    if m:
        info["width"], info["height"] = int(m.group(1)), int(m.group(2))
    return info


class _Proc:
    """Tracks a running subprocess so it can be killed on cancel."""

    def __init__(self, cancel: threading.Event | None):
        self.cancel = cancel
        self.proc: subprocess.Popen | None = None

    def check(self):
        if self.cancel is not None and self.cancel.is_set():
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
            raise Cancelled()


def extract_audio(ffmpeg: str, video: str, out_wav: str, duration: float = 0.0,
                  progress: Callable[[float], None] | None = None,
                  cancel: threading.Event | None = None) -> str:
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-i", video, "-vn",
           "-af", "highpass=f=80,dynaudnorm=f=150:g=15",
           "-ac", "1", "-ar", "16000",
           "-c:a", "pcm_s16le", "-progress", "pipe:1", "-nostats", out_wav]
    t = _Proc(cancel)
    t.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
    stderr_buf: list[str] = []
    threading.Thread(target=lambda: stderr_buf.extend(t.proc.stderr), daemon=True).start()
    for line in t.proc.stdout:
        t.check()
        if line.startswith("out_time_ms=") and duration > 0 and progress:
            try:
                progress(min(1.0, int(line.split("=")[1]) / 1e6 / duration))
            except ValueError:
                pass
    t.proc.wait()
    t.check()
    if t.proc.returncode != 0:
        raise RuntimeError("FFmpeg audio extraction failed: " + "".join(stderr_buf)[-800:])
    return out_wav


def iter_frames(ffmpeg: str, video: str, fps: float, roi: dict, width: int, height: int,
                max_width: int = 1280, cancel: threading.Event | None = None) -> Iterator[tuple[float, "object"]]:
    """Yields (timestamp_seconds, RGB ndarray HxWx3) of the cropped subtitle region."""
    import numpy as np

    top, bottom = float(roi.get("top", 0.7)), float(roi.get("bottom", 1.0))
    left, right = float(roi.get("left", 0.0)), float(roi.get("right", 1.0))
    cw = max(16, int(width * (right - left)) // 2 * 2)
    ch = max(16, int(height * (bottom - top)) // 2 * 2)
    cx, cy = int(width * left), int(height * top)
    ow, oh = cw, ch
    if cw > max_width:
        ow = max_width
        oh = max(2, int(ch * max_width / cw) // 2 * 2)
    vf = f"fps={fps},crop={cw}:{ch}:{cx}:{cy},scale={ow}:{oh}"
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-i", video, "-an", "-vf", vf,
           "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    t = _Proc(cancel)
    t.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                              bufsize=ow * oh * 3 * 4)
    frame_bytes = ow * oh * 3
    idx = 0
    try:
        while True:
            t.check()
            buf = t.proc.stdout.read(frame_bytes)
            if not buf or len(buf) < frame_bytes:
                break
            yield idx / fps, np.frombuffer(buf, dtype=np.uint8).reshape(oh, ow, 3)
            idx += 1
    finally:
        if t.proc.poll() is None:
            t.proc.kill()
        t.proc.wait()


def cleanup(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
