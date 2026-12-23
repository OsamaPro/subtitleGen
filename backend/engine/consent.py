"""Strict consent gate for every download.

Flow: UI calls request(item_id) -> receives a plan (name, approx size, destination, hosts)
      -> shows the Consent Modal -> user approves -> approve(req_id) runs the download in a
      background thread inside ``netguard.allow(hosts)``. Nothing is ever downloaded otherwise.
"""
from __future__ import annotations

import shutil
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

from . import audit, netguard
from .asr import WHISPER_REPOS
from .paths import bin_dir, models_dir

MB = 1024 * 1024
_WHISPER_SIZES = {"tiny": 75, "base": 145, "small": 485, "medium": 1530, "large-v3": 3090, "large-v3-turbo": 1620}
_WHISPER_FILES = ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt", "vocabulary.json",
                  "preprocessor_config.json"]
_HF_HOSTS = ["huggingface.co", "hf.co"]
_GH_HOSTS = ["github.com", "githubusercontent.com"]


def catalog() -> list[dict]:
    items = []
    for name, size in _WHISPER_SIZES.items():
        items.append({"id": f"whisper:{name}", "name": f"Whisper ({name}) — faster-whisper",
                      "size": size * MB, "dest": str(models_dir() / "whisper" / name),
                      "hosts": _HF_HOSTS, "source": f"https://huggingface.co/{WHISPER_REPOS[name]}"})
    for name, size in {"base": 148, "small": 488, "medium": 1530, "large-v3-turbo": 1620}.items():
        items.append({"id": f"whispercpp:{name}", "name": f"whisper.cpp ggml-{name}.bin (Metal/CPU)",
                      "size": size * MB, "dest": str(models_dir() / "whisper-cpp" / f"ggml-{name}.bin"),
                      "hosts": _HF_HOSTS, "source": "https://huggingface.co/ggerganov/whisper.cpp"})
    if sys.platform == "win32":
        items.append({"id": "ffmpeg", "name": "FFmpeg (BtbN build, win64 GPL)", "size": 190 * MB,
                      "dest": str(bin_dir()), "hosts": _GH_HOSTS,
                      "source": "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"})
    elif sys.platform == "darwin":
        items.append({"id": "ffmpeg", "name": "FFmpeg (evermeet.cx static, macOS)", "size": 50 * MB,
                      "dest": str(bin_dir()), "hosts": ["evermeet.cx"],
                      "source": "https://evermeet.cx/ffmpeg/getrelease/zip"})
    for eng, hosts, size in (("paddle", ["bcebos.com", "baidu.com", "paddlepaddle.org.cn", "modelscope.cn", *_HF_HOSTS], 120),
                             ("easyocr", _GH_HOSTS, 100)):
        items.append({"id": f"ocr:{eng}", "name": f"{eng} OCR detection/recognition models",
                      "size": size * MB, "dest": "engine default model folder", "hosts": hosts,
                      "source": f"{eng} official model hosts"})
    return items


_requests: dict[str, dict] = {}
_lock = threading.Lock()


def _public(r: dict) -> dict:
    return {k: v for k, v in r.items() if not k.startswith("_")}


def list_requests() -> list[dict]:
    with _lock:
        return [_public(r) for r in _requests.values()]


def request(item_id: str) -> dict:
    item = next((i for i in catalog() if i["id"] == item_id), None)
    if not item:
        raise KeyError(f"Unknown downloadable item: {item_id}")
    rid = uuid.uuid4().hex[:10]
    req = {**item, "item_id": item_id, "id": rid, "status": "awaiting_consent", "progress": 0.0,
           "downloaded": 0, "error": "", "created": time.time()}
    with _lock:
        _requests[rid] = req
    audit.log("download_requested", item=item_id, size=item["size"], dest=item["dest"])
    return _public(req)


def deny(rid: str) -> dict:
    with _lock:
        r = _requests[rid]
        r["status"] = "denied"
    audit.log("consent_denied", level="warn", item=r["item_id"])
    return _public(r)


def approve(rid: str) -> dict:
    with _lock:
        r = _requests[rid]
        if r["status"] != "awaiting_consent":
            return _public(r)
        r["status"] = "downloading"
    audit.log("consent_granted", item=r["item_id"], hosts=r["hosts"], dest=r["dest"])
    threading.Thread(target=_run, args=(r,), daemon=True).start()
    return _public(r)


# ----------------------------------------------------------------------------- workers

def _download(r: dict, url: str, dest: Path, base_done: int = 0) -> int:
    import httpx
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    done = 0
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as resp:
        if resp.status_code == 404:
            return -1
        resp.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in resp.iter_bytes(1024 * 256):
                f.write(chunk)
                done += len(chunk)
                r["downloaded"] = base_done + done
                r["progress"] = min(0.99, r["downloaded"] / max(1, r["size"]))
    tmp.replace(dest)
    return done


def _run(r: dict) -> None:
    item = r["item_id"]
    try:
        with netguard.allow(r["hosts"]):
            if item.startswith("whisper:"):
                name = item.split(":", 1)[1]
                repo = WHISPER_REPOS[name]
                dest = Path(r["dest"])
                total = 0
                for fn in _WHISPER_FILES:
                    n = _download(r, f"https://huggingface.co/{repo}/resolve/main/{fn}", dest / fn, total)
                    if n > 0:
                        total += n
                if not (dest / "model.bin").exists():
                    raise RuntimeError("model.bin missing after download")
            elif item.startswith("whispercpp:"):
                name = item.split(":", 1)[1]
                _download(r, f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{name}.bin",
                          Path(r["dest"]))
            elif item == "ffmpeg":
                _install_ffmpeg(r)
            elif item.startswith("ocr:"):
                from .ocr import OCREngine
                from . import settings as st
                r["progress"] = 0.5
                OCREngine(item.split(":", 1)[1], st.load().ocr_languages)  # triggers the engine's own model fetch
            r["status"] = "done"
            r["progress"] = 1.0
        audit.log("download_completed", item=item, dest=r["dest"])
    except Exception as e:  # noqa: BLE001
        r["status"] = "error"
        r["error"] = str(e)[:500]
        audit.log("download_failed", level="error", item=item, error=r["error"])


def _install_ffmpeg(r: dict) -> None:
    zpath = bin_dir() / "ffmpeg-download.zip"
    _download(r, r["source"], zpath)
    exe = ".exe" if sys.platform == "win32" else ""
    wanted = {f"ffmpeg{exe}", f"ffprobe{exe}"}
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            base = Path(info.filename).name
            if base in wanted:
                with z.open(info) as src, open(bin_dir() / base, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if exe == "":
                    (bin_dir() / base).chmod(0o755)
    zpath.unlink(missing_ok=True)
    if not (bin_dir() / f"ffmpeg{exe}").exists():
        raise RuntimeError("ffmpeg binary not found inside archive")
