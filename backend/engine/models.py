"""Local model discovery (GGUF folders, hf-cache) and local API status checks."""
from __future__ import annotations

import importlib.util
import os
import struct
import time
from pathlib import Path

from .paths import default_gguf_dirs, default_hf_cache


def _size(p: Path) -> int:
    try:
        if p.is_file():
            return p.stat().st_size
        return sum(f.stat().st_size for f in p.rglob("*") if f.is_file() and not f.is_symlink())
    except OSError:
        return 0


def list_gguf(folder: str = "") -> list[dict]:
    dirs = [Path(folder)] if folder else default_gguf_dirs()
    out, seen = [], set()
    for d in dirs:
        if not d.is_dir():
            continue
        for root, _dirs, files in os.walk(d):
            for f in files:
                if f.lower().endswith(".gguf") and "mmproj" not in f.lower():
                    p = Path(root) / f
                    if str(p) not in seen:
                        seen.add(str(p))
                        out.append({"name": f, "path": str(p), "size": _size(p)})
    return sorted(out, key=lambda x: x["name"].lower())


def hf_cache_dir(custom: str = "") -> Path:
    return Path(custom) if custom else default_hf_cache()


def list_hf(custom: str = "") -> list[dict]:
    root = hf_cache_dir(custom)
    out = []
    if not root.is_dir():
        return out
    for d in root.iterdir():
        if d.is_dir() and d.name.startswith("models--"):
            mid = d.name[len("models--"):].replace("--", "/")
            snaps = d / "snapshots"
            low = mid.lower()
            kind = "whisper" if "whisper" in low else ("ocr" if "ocr" in low else "llm")
            out.append({"id": mid, "path": str(d), "size": _size(d / "blobs"), "kind": kind,
                        "complete": snaps.is_dir() and any(snaps.iterdir())})
    return sorted(out, key=lambda x: x["id"].lower())


def _loaded_only(root: str, models: list[str], raw: list, headers: dict, timeout: float) -> list[str]:
    """Return only the models actually loaded in memory on the local server.
    - llama-server (router mode): entries carry status.value == "loaded"
    - LM Studio: /api/v0/models -> state == "loaded"
    - Ollama: /api/ps -> running models
    Single-model servers (plain llama-server, vLLM) already list just the loaded model.
    """
    import httpx
    # llama-server router / generic "status" field
    flagged = []
    has_flag = False
    for m in raw:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        st = m.get("status") or m.get("state")
        if isinstance(st, dict):
            st = st.get("value")
        if st is not None:
            has_flag = True
            if str(st).lower() in ("loaded", "running", "ready"):
                flagged.append(m["id"])
    if has_flag:
        return flagged
    # LM Studio
    try:
        r = httpx.get(f"{root}/api/v0/models", headers=headers, timeout=timeout)
        if r.status_code == 200:
            data = r.json().get("data", [])
            if data and any("state" in d for d in data):
                return [d["id"] for d in data if d.get("state") == "loaded" and d.get("id")]
    except Exception:
        pass
    # Ollama
    try:
        r = httpx.get(f"{root}/api/ps", timeout=timeout)
        if r.status_code == 200 and "models" in r.json():
            running = [m.get("name") or m.get("model") for m in r.json().get("models", [])]
            return [m for m in running if m]
    except Exception:
        pass
    return models


def api_status(api_base: str, timeout: float = 2.5, api_key: str = "") -> dict:
    """Checks an OpenAI-compatible local server and reports ONLY models loaded in memory."""
    import httpx
    base = api_base.rstrip("/")
    root = base[:-3] if base.endswith("/v1") else base
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        r = httpx.get(f"{base}/models", headers=headers, timeout=timeout)
        if r.status_code == 503:
            return {"status": "loading", "models": [], "detail": "server is loading the model"}
        r.raise_for_status()
        data = r.json()
        raw = data.get("data", []) or []
        models = [m.get("id") for m in raw if isinstance(m, dict) and m.get("id")]
        loaded = _loaded_only(root, models, raw, headers, timeout)
        return {"status": "connected", "models": loaded, "detail": "" if loaded else "no model loaded in memory"}
    except Exception as e:  # noqa: BLE001
        return {"status": "disconnected", "models": [], "detail": str(e)[:200]}


def validate_gguf(raw_path: str) -> dict:
    """Validates a GGUF file: existence, non-empty size, GGUF magic header & version, and llama_cpp availability."""
    cleaned = (raw_path or "").strip().strip('"')
    llama_ok = importlib.util.find_spec("llama_cpp") is not None
    base = {
        "valid": False,
        "path": cleaned,
        "name": Path(cleaned).name if cleaned else "",
        "size_bytes": 0,
        "gguf_version": None,
        "llama_cpp_installed": llama_ok,
        "code": "empty",
        "message": "لم يتم تحديد ملف نموذج GGUF.",
    }
    if not cleaned:
        return base
    p = Path(cleaned).expanduser()
    if not p.exists():
        return {**base, "code": "not_found", "message": f"الملف غير موجود في المسار المحدد: {cleaned}"}
    if not p.is_file():
        return {**base, "code": "not_file", "message": "المسار المحدد هو مجلد وليس ملف .gguf."}
    if p.suffix.lower() != ".gguf":
        return {**base, "code": "wrong_ext", "message": "امتداد الملف يجب أن يكون .gguf."}
    size = _size(p)
    if size < 64:
        return {**base, "code": "empty_file", "size_bytes": size, "message": "ملف الـ GGUF فارغ أو تالف."}
    try:
        with p.open("rb") as f:
            hdr = f.read(8)
        if len(hdr) < 8 or hdr[:4] != b"GGUF":
            return {**base, "code": "bad_magic", "size_bytes": size,
                    "message": "ترويسة الملف ليست بصيغة GGUF صالحة (قد يكون الملف تالفاً أو غير مكتمل التنزيل)."}
        ver = struct.unpack("<I", hdr[4:8])[0]
    except OSError as e:
        return {**base, "code": "read_error", "size_bytes": size, "message": f"تعذر قراءة الملف: {e}"}

    if not llama_ok:
        return {**base, "valid": False, "code": "lib_missing", "size_bytes": size, "gguf_version": ver,
                "message": "ملف GGUF سليم، لكن مكتبة llama-cpp-python غير مثبتة في المحرك."}

    return {**base, "valid": True, "path": str(p.resolve()), "name": p.name, "size_bytes": size,
            "gguf_version": ver, "code": "ok",
            "message": f"✓ ملف النموذج سليم وموجود (GGUF v{ver}) وجاهز للتحميل."}


def test_api(api_base: str, api_key: str = "", api_model: str = "", timeout: float = 4.0) -> dict:
    """Tests connectivity to a local OpenAI-compatible API server and reports latency & models."""
    from . import translator
    cleaned = (api_base or "").strip().rstrip("/")
    if not cleaned:
        return {"ok": False, "status": "disconnected", "latency_ms": None, "models": [],
                "selected_model_found": False, "detail": "", "message": "يرجى إدخال عنوان الـ API أولاً."}
    try:
        translator._assert_local(cleaned)
    except translator.TranslatorError as e:
        return {"ok": False, "status": "disconnected", "latency_ms": None, "models": [],
                "selected_model_found": False, "detail": str(e),
                "message": "مسموح فقط بعناوين الخوادم المحلية (localhost أو الشبكة الداخلية)."}

    t0 = time.perf_counter()
    st = api_status(cleaned, timeout=timeout, api_key=api_key)
    ms = int((time.perf_counter() - t0) * 1000)
    ms_models = st["models"]
    sel = (api_model or "").strip()
    found = (not sel) or (sel in ms_models)
    if st["status"] == "connected":
        if ms_models:
            msg = f"✓ الـ API متصل ({ms} ms) — النموذج المحمّل في الذاكرة: {', '.join(ms_models)}"
            if sel and not found:
                msg += f" (تنبيه: النموذج '{sel}' غير محمّل في الذاكرة)"
        else:
            msg = f"⚠ الخادم متصل ({ms} ms) لكن لا يوجد أي نموذج محمّل في الذاكرة حالياً."
        return {"ok": True, "status": "connected", "latency_ms": ms, "models": ms_models,
                "selected_model_found": found, "detail": st["detail"], "message": msg}
    if st["status"] == "loading":
        return {"ok": False, "status": "loading", "latency_ms": ms, "models": [],
                "selected_model_found": False, "detail": st["detail"],
                "message": f"⏳ الخادم متصل ({ms} ms) لكنه لا يزال يحمّل النموذج في الذاكرة."}
    return {"ok": False, "status": "disconnected", "latency_ms": ms, "models": [],
            "selected_model_found": False, "detail": st["detail"],
            "message": f"✕ تعذر الاتصال بالـ API على {cleaned}"}
