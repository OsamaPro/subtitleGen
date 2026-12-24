"""FastAPI app exposing the engine to the Tauri UI (bound to 127.0.0.1 only)."""
from __future__ import annotations

from contextlib import asynccontextmanager
import os
import platform
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import __version__, asr, audit, consent, folderdb, llama_server, models, netguard, ocr, scanner, settings as st, subtitles, translator
from . import ffmpeg as ff
from .paths import data_dir, default_hf_cache
from .pipeline import manager
from .srt import parse_srt

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    audit.log("engine_started", version=__version__, netguard=netguard.is_installed())
    yield
    llama_server.stop()


app = FastAPI(title="SubtitleGen Engine", version=__version__, lifespan=_lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(tauri://localhost|https?://tauri\.localhost|https?://(localhost|127\.0\.0\.1)(:\d+)?)$",
    allow_methods=["*"], allow_headers=["*"],
)


def _err(e: Exception, code: int = 400):
    raise HTTPException(status_code=code, detail=str(e))


# ------------------------------------------------------------------ system
@app.get("/api/health")
def health():
    return {"ok": True, "version": __version__, "netguard": netguard.is_installed()}


@app.get("/api/system")
def system():
    s = st.load()
    return {"user": audit.current_user(), "host": platform.node(), "os": f"{platform.system()} {platform.release()}",
            "machine": platform.machine(), "python": sys.version.split()[0], "version": __version__,
            "data_dir": str(data_dir()), "hf_cache": str(models.hf_cache_dir(s.hf_cache_dir)),
            "default_hf_cache": str(default_hf_cache()), "netguard": netguard.is_installed()}


def _accelerators() -> dict:
    ort_provs: list[str] = []
    try:
        import onnxruntime as ort  # type: ignore
        ort_provs = list(ort.get_available_providers())
    except Exception:
        pass
    cuda = asr.cuda_available() or ("CUDAExecutionProvider" in ort_provs)
    directml = "DmlExecutionProvider" in ort_provs
    metal = sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64")
    return {"cuda": cuda, "directml": directml, "metal": metal, "onnx_providers": ort_provs}


@app.get("/api/capabilities")
def capabilities():
    s = st.load()
    path = ff.find_ffmpeg(s.ffmpeg_path)
    import importlib.util as iu
    acc = _accelerators()
    return {
        "ffmpeg": {"path": path, "version": ff.version(path) if path else ""},
        "ocr_engines": ocr.available_engines(),
        "asr_backends": asr.available_backends(),
        "translator_backends": ["openai"] + [n for n, m in (("llama_cpp", "llama_cpp"), ("transformers", "transformers"))
                                            if iu.find_spec(m)],
        "cuda": acc["cuda"],
        "directml": acc["directml"],
        "metal": acc["metal"],
        "accelerators": acc,
        "platform": sys.platform,
        "whisper_local": {n: asr.resolve_faster_whisper(n, s.hf_cache_dir) is not None for n in asr.WHISPER_REPOS},
        "whisper_manual": asr.validate_asr_path(s.whisper_model_dir, s.asr_backend, s.whisper_model)
        if s.whisper_model_dir.strip() else None,
    }


# ------------------------------------------------------------------ settings
@app.get("/api/settings")
def get_settings():
    return st.load().to_dict()


@app.put("/api/settings")
def put_settings(body: dict):
    before = st.load().to_dict()
    s = st.save(body)
    changed = {k: v for k, v in s.to_dict().items() if before.get(k) != v and k != "api_key"}
    if changed:
        audit.log("settings_changed", changes=changed)
    return s.to_dict()


# ------------------------------------------------------------------ models
@app.get("/api/models/status")
def model_status():
    s = st.load()
    if s.translator_backend == "openai":
        try:
            translator._assert_local(s.api_base)
        except translator.TranslatorError as e:
            return {"backend": "openai", "status": "disconnected", "models": [], "detail": str(e)}
        return {"backend": "openai", **models.api_status(s.api_base, api_key=s.api_key)}
    ls = translator.loading_state
    status = {"loading": "loading", "loaded": "connected"}.get(ls["status"], "disconnected")
    target = s.gguf_model_path if s.translator_backend == "llama_cpp" else s.hf_model_id
    ok = bool(target) and (os.path.isfile(target) if s.translator_backend == "llama_cpp" else True)
    detail = "loaded in memory" if status == "connected" else ("model will load on first use" if ok else "no model selected")
    return {"backend": s.translator_backend, "status": status if status != "disconnected" or not ok else "ready",
            "models": [target] if target else [], "detail": detail}


@app.get("/api/models/local")
def local_models(gguf_dir: str = "", hf_cache: str = ""):
    s = st.load()
    return {"gguf": models.list_gguf(gguf_dir or s.gguf_dir), "hf": models.list_hf(hf_cache or s.hf_cache_dir),
            "hf_cache": str(models.hf_cache_dir(hf_cache or s.hf_cache_dir))}


class GGUFValidateBody(BaseModel):
    path: str | None = None


@app.post("/api/models/validate-gguf")
def validate_gguf_endpoint(b: GGUFValidateBody):
    s = st.load()
    raw = s.gguf_model_path if b.path is None else b.path
    res = models.validate_gguf(raw)
    if raw.strip():
        audit.log("gguf_model_validated", level="info" if res["valid"] else "warn",
                  path=raw, valid=res["valid"], code=res["code"])
    return res


class APITestBody(BaseModel):
    api_base: str | None = None
    api_key: str | None = None
    api_model: str | None = None


@app.post("/api/models/test-api")
def test_api_endpoint(b: APITestBody):
    s = st.load()
    base = s.api_base if b.api_base is None else b.api_base
    key = s.api_key if b.api_key is None else b.api_key
    model = s.api_model if b.api_model is None else b.api_model
    res = models.test_api(base, key, model)
    audit.log("api_tested", level="info" if res["ok"] else "warn", api_base=base, status=res["status"])
    return res


def _memory_telemetry() -> dict:
    """Reads GPU VRAM (via nvidia-smi) and system RAM usage without extra packages."""
    gpu = None
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        if r.returncode == 0 and r.stdout.strip():
            parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 4:
                gpu = {
                    "name": parts[0],
                    "vram_used_mb": int(float(parts[1])),
                    "vram_total_mb": int(float(parts[2])),
                    "utilization_pct": int(float(parts[3])),
                }
    except Exception:
        pass

    ram = None
    if sys.platform == "win32":
        try:
            import ctypes
            class MEMSTAT(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MEMSTAT()
            ms.dwLength = ctypes.sizeof(MEMSTAT)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                tot = int(ms.ullTotalPhys // (1024 * 1024))
                used = int((ms.ullTotalPhys - ms.ullAvailPhys) // (1024 * 1024))
                ram = {"used_mb": used, "total_mb": tot, "percent": int(ms.dwMemoryLoad)}
        except Exception:
            pass
    return {"gpu": gpu, "ram": ram}


@app.get("/api/models/runtime")
def models_runtime():
    s = st.load()
    tr = translator.active_info()
    if s.translator_backend == "openai":
        stt = model_status()
        tr = {"loaded": stt["status"] == "connected",
              "label": s.api_model or (stt["models"][0] if stt["models"] else s.api_base),
              "status": stt["status"], "backend": "openai"}
    else:
        tr["backend"] = s.translator_backend
    asr_info = asr.active_info()
    ocr_info = {"loaded": manager._ocr_engine is not None,
                "label": getattr(manager._ocr_engine, "engine", "") if manager._ocr_engine else ""}
    return {"translator": tr, "asr": asr_info, "ocr": ocr_info, **_memory_telemetry()}


class LoadModelBody(BaseModel):
    target: str = "translator"  # "translator" | "asr"


@app.post("/api/models/load")
def load_model_endpoint(b: LoadModelBody):
    if manager.is_busy():
        _err(RuntimeError("لا يمكن تحميل نموذج جديد أثناء وجود مهمة قيد التشغيل."), 409)
    s = st.load()
    try:
        if b.target == "translator":
            if s.translator_backend == "openai":
                res = models.test_api(s.api_base, s.api_key, s.api_model)
                if not res["ok"]:
                    _err(RuntimeError(res["message"]), 400)
                return {"ok": True, "label": s.api_model or s.api_base, "message": res["message"]}
            translator.unload()
            bk = translator.get_backend(s)
            audit.log("model_loaded", target="translator", label=bk.label)
            return {"ok": True, "label": bk.label, "message": f"✓ تم تحميل نموذج الترجمة ({bk.label}) وهو يعمل الآن في الذاكرة."}
        if b.target == "asr":
            asr.unload()
            manual = s.whisper_model_dir.strip()
            path = asr.resolve_faster_whisper(s.whisper_model, s.hf_cache_dir, manual)
            if not path:
                _err(RuntimeError("نموذج Whisper غير موجود محلياً."), 404)
            asr._load_faster_whisper(path, s.whisper_device)
            lbl = Path(path).name
            audit.log("model_loaded", target="asr", label=lbl)
            return {"ok": True, "label": lbl, "message": f"✓ تم تحميل نموذج الصوت ({lbl}) وهو يعمل الآن في الذاكرة."}
        _err(ValueError(f"Unknown target: {b.target}"))
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        _err(e)


class EjectBody(BaseModel):
    target: str = "all"  # "translator" | "asr" | "ocr" | "all"


@app.post("/api/models/eject")
def eject_models(b: EjectBody):
    if manager.is_busy():
        _err(RuntimeError("لا يمكن تفريغ النماذج أثناء وجود مهمة قيد التشغيل — أوقف المهمة أولاً."), 409)
    ejected: list[str] = []
    if b.target in ("translator", "all") and translator.unload():
        ejected.append("translator")
    if b.target in ("asr", "all") and asr.unload():
        ejected.append("asr")
    if b.target in ("ocr", "all") and manager.unload_ocr():
        ejected.append("ocr")
    audit.log("model_ejected", target=b.target, ejected=ejected)
    return {"ok": True, "target": b.target, "ejected": ejected,
            "message": "✓ تم تفريغ النموذج وتحرير الذاكرة (RAM/VRAM) بنجاح." if ejected else "الذاكرة فارغة بالفعل (لا يوجد نموذج محمّل حالياً)."}


class ASRValidateBody(BaseModel):
    path: str | None = None
    backend: str | None = None
    model: str | None = None
    device: str | None = None
    load_test: bool = False


@app.post("/api/asr/validate")
def asr_validate(b: ASRValidateBody):
    s = st.load()
    raw = s.whisper_model_dir if b.path is None else b.path
    backend = b.backend or s.asr_backend
    model = b.model if b.model is not None else s.whisper_model
    device = b.device or s.whisper_device
    res = asr.verify_asr_model(raw, backend, model, device, load_test=b.load_test)
    if raw.strip():
        audit.log("asr_model_validated", level="info" if res["valid"] else "warn",
                  path=raw, resolved=res["resolved_path"], valid=res["valid"],
                  code=res["code"], load_test=b.load_test)
    return res


# ------------------------------------------------------------------ llama-server (Engram / MTP / mmproj)
class LlamaDetectBody(BaseModel):
    model_path: str


class LlamaOverridesBody(BaseModel):
    settings: dict | None = None


@app.get("/api/llama-server/status")
def llama_server_status():
    return llama_server.status(st.load())


@app.post("/api/llama-server/detect")
def llama_server_detect(b: LlamaDetectBody):
    return llama_server.auto_detect_companions(b.model_path)


@app.post("/api/llama-server/verify")
def llama_server_verify(b: LlamaOverridesBody):
    cfg = st.load()
    if b.settings:
        merged = cfg.to_dict()
        merged.update({k: v for k, v in b.settings.items() if k in merged})
        cfg = st.Settings.from_dict(merged)
    return llama_server.verify_setup(cfg)


@app.post("/api/llama-server/start")
def llama_server_start(b: LlamaOverridesBody):
    try:
        cfg = st.save(b.settings) if b.settings else st.load()
        res = llama_server.start(cfg)
        st.save({"translator_backend": "openai", "api_base": res["api_base"]})
        audit.log("llama_server_started", pid=res.get("pid"), api_base=res.get("api_base"))
        return res
    except Exception as e:  # noqa: BLE001
        _err(e)


@app.post("/api/llama-server/stop")
def llama_server_stop():
    res = llama_server.stop()
    audit.log("llama_server_stopped")
    return res


@app.post("/api/llama-server/auto-tune")
def llama_server_auto_tune():
    return llama_server.auto_tune()


class ItemActionBody(BaseModel):
    item_id: str


@app.post("/api/job/retry-item")
def job_retry_item(b: ItemActionBody):
    try:
        return manager.retry_item(b.item_id)
    except Exception as e:  # noqa: BLE001
        _err(e)


@app.post("/api/job/clear-item")
def job_clear_item(b: ItemActionBody):
    try:
        return manager.clear_item(b.item_id)
    except Exception as e:  # noqa: BLE001
        _err(e)


class ReorderItemBody(BaseModel):
    item_id: str
    direction: int  # -1 (up) | +1 (down)


@app.post("/api/job/reorder-item")
def job_reorder_item(b: ReorderItemBody):
    try:
        return manager.reorder_item(b.item_id, b.direction)
    except Exception as e:  # noqa: BLE001
        _err(e)


@app.get("/api/translation/prompt")
def get_translation_prompt():
    s = st.load()
    default_p = translator._system_prompt(
        s.target_language, s.source_language, s.custom_prompt,
        getattr(s, "name_translation_mode", "standard"),
        custom_system_prompt="",
    )
    custom_p = (getattr(s, "custom_system_prompt", "") or "").strip()
    return {
        "default_prompt": default_p,
        "active_prompt": custom_p or default_p,
        "is_custom": bool(custom_p),
    }


# ------------------------------------------------------------------ SRT editor (view / edit / translate one line)
class SrtCue(BaseModel):
    start: float
    end: float
    text: str


class SrtSaveBody(BaseModel):
    path: str
    cues: list[SrtCue]


class TranslateLineBody(BaseModel):
    text: str
    before: list[list[str]] = []   # [[source, translation], ...]
    after: list[str] = []


@app.get("/api/srt")
def srt_load(path: str):
    p = Path(path)
    if not p.is_file():
        _err(FileNotFoundError(f"ملف الترجمة غير موجود: {path}"), 404)
    raw = p.read_bytes().decode("utf-8-sig", errors="replace")
    segs = parse_srt(raw)

    # Load intermediate original-language and English SRTs from <folder>/lang/ if present
    lang_dir = p.parent / "lang"
    orig_p = lang_dir / f"{p.stem}.orig.srt"
    if not orig_p.is_file():
        legacy = p.parent / f"{p.stem}.ocr.orig.srt"
        if legacy.is_file():
            orig_p = legacy
    en_p = lang_dir / f"{p.stem}.en.srt"

    orig_segs = parse_srt(orig_p.read_bytes().decode("utf-8-sig", errors="replace")) if orig_p.is_file() else []
    en_segs = parse_srt(en_p.read_bytes().decode("utf-8-sig", errors="replace")) if en_p.is_file() else []

    cues = []
    for i, x in enumerate(segs):
        cues.append({
            "start": x.start,
            "end": x.end,
            "text": x.text,
            "orig": orig_segs[i].text if i < len(orig_segs) else "",
            "en": en_segs[i].text if i < len(en_segs) else "",
        })
    return {
        "path": str(p),
        "has_orig": bool(orig_segs),
        "has_en": bool(en_segs),
        "cues": cues,
    }


@app.put("/api/srt")
def srt_save(b: SrtSaveBody):
    from .srt import Segment, write_srt
    s = st.load()
    segs = [Segment(c.start, c.end, c.text, c.text) for c in b.cues]
    write_srt(b.path, segs, bom=s.srt_bom, max_chars=s.max_line_chars)
    audit.log("srt_edited", path=b.path, cues=len(segs))
    return {"ok": True, "cues": len(segs)}


@app.post("/api/srt/translate-line")
def srt_translate_line(b: TranslateLineBody):
    try:
        s = st.load()
        out = translator.translate_line(
            b.text, s,
            before=[(x[0], x[1] if len(x) > 1 else "") for x in b.before],
            after=b.after,
        )
        return {"text": out}
    except Exception as e:  # noqa: BLE001
        _err(e)


# ------------------------------------------------------------------ OCR visual frame preview
class OcrFrameBody(BaseModel):
    video_path: str
    timestamp: float | None = None
    ratio: float | None = None  # 0.0 .. 1.0 of video duration


@app.post("/api/ocr/frame")
def ocr_frame_preview(b: OcrFrameBody):
    import base64
    p = Path(b.video_path)
    if not p.is_file():
        _err(FileNotFoundError(f"ملف الفيديو غير موجود: {b.video_path}"), 404)
    try:
        s = st.load()
        ffmpeg = ff.require_ffmpeg(s.ffmpeg_path)
        info = ff.probe(ffmpeg, str(p))
        dur = float(info.get("duration") or 0.0)
        if b.timestamp is not None:
            ts = max(0.0, min(b.timestamp, max(0.0, dur - 0.2))) if dur > 0 else max(0.0, b.timestamp)
        else:
            r = 0.25 if b.ratio is None else max(0.0, min(1.0, b.ratio))
            ts = round(dur * r, 2) if dur > 0 else 5.0
        creation = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error",
            "-ss", f"{ts:.2f}", "-i", str(p),
            "-frames:v", "1", "-vf", "scale='min(960,iw)':-2",
            "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "5", "pipe:1",
        ]
        out = subprocess.run(cmd, capture_output=True, timeout=15, creationflags=creation)
        if out.returncode != 0 or not out.stdout:
            raise RuntimeError(out.stderr.decode("utf-8", errors="replace")[:200] or "تعذر استخراج لقطة من الفيديو")
        b64 = base64.b64encode(out.stdout).decode("ascii")
        return {
            "image": f"data:image/jpeg;base64,{b64}",
            "duration": dur,
            "timestamp": ts,
            "video_path": str(p),
        }
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        _err(e)


# ------------------------------------------------------------------ scan & job
@app.get("/api/scan")
def do_scan(folder: str, recursive: bool = False, check_subs: bool = True):
    try:
        entries = scanner.scan(folder, recursive)
        if not check_subs or not entries:
            return [e.to_dict() for e in entries]
        from concurrent.futures import ThreadPoolExecutor
        s = st.load()
        ffmpeg = ff.find_ffmpeg(s.ffmpeg_path) or ""

        def inspect(e):
            d = e.to_dict()
            subs = subtitles.detect_subtitles(ffmpeg, e.path)
            ext = [x for x in subs if x["kind"] == "external"]
            emb = [x for x in subs if x["kind"] == "embedded"]
            d["subtitles"] = subs
            d["has_external_sub"] = bool(ext)
            d["has_embedded_sub"] = bool(emb)
            d["external_formats"] = sorted({x["format"].upper() for x in ext})
            d["embedded_formats"] = sorted({x["format"].upper() for x in emb})
            d["external_languages"] = sorted({x.get("language_label") or "غير محددة" for x in ext})
            d["embedded_languages"] = sorted({x.get("language_label") or "غير محددة" for x in emb})
            return d

        workers = min(8, max(1, (os.cpu_count() or 4)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(inspect, entries))
    except Exception as e:  # noqa: BLE001
        _err(e)


class StartBody(BaseModel):
    folder: str = ""
    folders: list[str] | None = None
    recursive: bool | None = None
    overwrite: bool | None = None


@app.post("/api/job/start")
def job_start(b: StartBody):
    try:
        targets = b.folders if b.folders else ([b.folder] if b.folder else [])
        return manager.start(targets, b.recursive, b.overwrite)
    except Exception as e:  # noqa: BLE001
        _err(e)


@app.get("/api/folder/state")
def folder_state(folder: str):
    try:
        return folderdb.inspect_folder_db(folder)
    except Exception as e:  # noqa: BLE001
        _err(e)


class LoadFolderStateBody(BaseModel):
    folder: str
    restore_settings: bool = True


@app.post("/api/folder/load-state")
def folder_load_state(b: LoadFolderStateBody):
    try:
        return manager.load_folder_state(b.folder, b.restore_settings)
    except Exception as e:  # noqa: BLE001
        _err(e)


class RestoreBody(BaseModel):
    folder: str
    video_name: str | None = None


@app.post("/api/folder/restore-srt")
def folder_restore_srt(b: RestoreBody):
    try:
        s = st.load()
        restored = folderdb.restore_srt(b.folder, b.video_name, bom=s.srt_bom)
        manager.sync_restored_items(b.folder, b.video_name)
        audit.log("srt_restored", folder=b.folder, video=b.video_name, count=len(restored))
        return {"restored": restored, "count": len(restored)}
    except Exception as e:  # noqa: BLE001
        _err(e)


class DeleteBackupBody(BaseModel):
    folder: str
    video_name: str
    remove_srt_file: bool = False


@app.post("/api/folder/delete-backup")
def folder_delete_backup(b: DeleteBackupBody):
    try:
        res = folderdb.delete_video_backup(b.folder, b.video_name, b.remove_srt_file)
        manager.clear_item_backup(b.folder, b.video_name)
        audit.log("srt_backup_deleted", level="warn", folder=b.folder, video=b.video_name,
                  remove_srt_file=b.remove_srt_file)
        return res
    except Exception as e:  # noqa: BLE001
        _err(e)


class RetranslateBody(BaseModel):
    folder: str
    video_path: str
    video_name: str


@app.post("/api/job/retranslate")
def job_retranslate(b: RetranslateBody):
    try:
        return manager.retranslate_single(b.folder, b.video_path, b.video_name)
    except Exception as e:  # noqa: BLE001
        _err(e)


@app.get("/api/job")
def job_state():
    return manager.snapshot()


@app.post("/api/job/approve")
def job_approve():
    try:
        return manager.approve()
    except Exception as e:  # noqa: BLE001
        _err(e, 409)


@app.post("/api/job/reject")
def job_reject(discard: bool = True):
    try:
        return manager.reject(discard)
    except Exception as e:  # noqa: BLE001
        _err(e, 409)


class SubtitleChoiceBody(BaseModel):
    choice: str
    source_id: str | None = None
    apply_to_all: bool = False


@app.post("/api/job/subtitle-choice")
def job_subtitle_choice(b: SubtitleChoiceBody):
    try:
        return manager.choose_subtitle(b.choice, b.source_id, b.apply_to_all)
    except Exception as e:  # noqa: BLE001
        _err(e, 409)


@app.post("/api/job/pause")
def job_pause():
    return manager.pause()


@app.post("/api/job/resume")
def job_resume():
    return manager.resume()


@app.post("/api/job/stop")
def job_stop(mode: str = "immediate"):
    return manager.stop(mode)


@app.post("/api/preflight")
def preflight():
    """Checks requirements before starting; returns issues (with downloadable item ids when applicable)."""
    s = st.load()
    issues = []
    if not ff.find_ffmpeg(s.ffmpeg_path):
        issues.append({"code": "ffmpeg", "message": "FFmpeg not found", "download": "ffmpeg"})
    if s.source_mode == "asr":
        if not asr.available_backends():
            issues.append({"code": "asr_lib", "message": "faster-whisper / pywhispercpp not installed", "download": None})
        elif s.whisper_model_dir.strip():
            val = asr.validate_asr_path(s.whisper_model_dir, s.asr_backend, s.whisper_model)
            if not val["valid"]:
                issues.append({"code": "whisper_manual_dir",
                               "message": f"مجلد نموذج الصوت المحدد يدوياً غير صالح: {val['message']}",
                               "download": None})
        elif s.asr_backend == "whisper_cpp":
            if not asr.resolve_whisper_cpp(s.whisper_model):
                issues.append({"code": "whisper_model", "message": f"whisper.cpp model '{s.whisper_model}' missing",
                               "download": f"whispercpp:{s.whisper_model}"})
        elif not asr.resolve_faster_whisper(s.whisper_model, s.hf_cache_dir):
            dl = f"whisper:{s.whisper_model}" if s.whisper_model in asr.WHISPER_REPOS else None
            issues.append({"code": "whisper_model", "message": f"Whisper model '{s.whisper_model}' missing locally",
                           "download": dl})
    else:
        try:
            ocr.resolve_engine(s.ocr_engine)
        except ocr.OCRMissing as e:
            issues.append({"code": "ocr_lib", "message": str(e), "download": None})
    if s.translator_backend == "openai":
        stt = model_status()
        if stt["status"] != "connected":
            issues.append({"code": "api", "message": f"Local model API not connected ({s.api_base})", "download": None})
    elif s.translator_backend == "llama_cpp" and not os.path.isfile(s.gguf_model_path or ""):
        issues.append({"code": "gguf", "message": "Select a GGUF model file", "download": None})
    elif s.translator_backend == "transformers" and not s.hf_model_id:
        issues.append({"code": "hf", "message": "Select a model from hf-cache", "download": None})
    return {"ok": not issues, "issues": issues}


# ------------------------------------------------------------------ consent / downloads
@app.get("/api/downloads/catalog")
def dl_catalog():
    return consent.catalog()


@app.get("/api/downloads")
def dl_list():
    return consent.list_requests()


class DlBody(BaseModel):
    item_id: str


@app.post("/api/downloads/request")
def dl_request(b: DlBody):
    try:
        return consent.request(b.item_id)
    except KeyError as e:
        _err(e, 404)


@app.post("/api/downloads/{rid}/approve")
def dl_approve(rid: str):
    try:
        return consent.approve(rid)
    except KeyError as e:
        _err(e, 404)


@app.post("/api/downloads/{rid}/deny")
def dl_deny(rid: str):
    try:
        return consent.deny(rid)
    except KeyError as e:
        _err(e, 404)


# ------------------------------------------------------------------ audit & files
@app.get("/api/audit")
def audit_log(limit: int = 200):
    return audit.tail(limit)


class PathBody(BaseModel):
    path: str
    reveal: bool = False


@app.post("/api/open")
def open_path(b: PathBody):
    p = Path(b.path)
    if not p.exists():
        _err(FileNotFoundError(b.path), 404)
    target = str(p.parent if b.reveal and p.is_file() else p)
    if sys.platform == "win32":
        if b.reveal and p.is_file():
            subprocess.Popen(["explorer", "/select,", str(p)])
        else:
            os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(p)] if b.reveal else ["open", target])
    else:
        subprocess.Popen(["xdg-open", target])
    audit.log("file_opened", path=str(p))
    return {"ok": True}


@app.get("/api/srt")
def read_srt(path: str, limit: int = 0):
    if not path.lower().endswith(".srt") or not os.path.isfile(path):
        _err(FileNotFoundError(path), 404)
    content = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    segs = parse_srt(content)
    if limit:
        segs = segs[:limit]
    return {"path": path, "count": len(parse_srt(content)),
            "segments": [{"start": s.start, "end": s.end, "text": s.text} for s in segs]}
