"""Audio transcription: faster-whisper (CUDA/CPU) or whisper.cpp via pywhispercpp (Metal on Apple Silicon),
with manual model directory selection and structural validation."""
from __future__ import annotations

import importlib.util
import json
import os
import threading
import wave
from pathlib import Path
from typing import Callable

from .ffmpeg import Cancelled
from .paths import default_hf_cache, models_dir
from .srt import Segment

WHISPER_REPOS = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3": "Systran/faster-whisper-large-v3",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}

_FW_VOCAB_FILES = ("tokenizer.json", "vocabulary.json", "vocabulary.txt")
_FW_OPT_FILES = ("preprocessor_config.json",)


class ASRMissing(RuntimeError):
    def __init__(self, msg: str, download_item: str | None = None):
        super().__init__(msg)
        self.download_item = download_item


def available_backends() -> list[str]:
    out = []
    if importlib.util.find_spec("faster_whisper"):
        out.append("faster_whisper")
    if importlib.util.find_spec("pywhispercpp"):
        out.append("whisper_cpp")
    return out


def _dir_size(d: Path) -> int:
    try:
        if d.is_file():
            return d.stat().st_size
        return sum(f.stat().st_size for f in d.iterdir() if f.is_file())
    except OSError:
        return 0


def _inspect_fw_dir(d: Path) -> dict:
    """Checks whether `d` itself is a valid CTranslate2 faster-whisper directory."""
    detected: list[str] = []
    missing: list[str] = []

    model_bin = d / "model.bin"
    if model_bin.is_file() and model_bin.stat().st_size > 0:
        detected.append("model.bin")
    else:
        missing.append("model.bin")

    cfg = d / "config.json"
    cfg_invalid = False
    if cfg.is_file() and cfg.stat().st_size > 0:
        try:
            json.loads(cfg.read_text(encoding="utf-8"))
            detected.append("config.json")
        except Exception:
            cfg_invalid = True
            missing.append("config.json (JSON تالف)")
    else:
        missing.append("config.json")

    vocab_found = [v for v in _FW_VOCAB_FILES if (d / v).is_file() and (d / v).stat().st_size > 0]
    if vocab_found:
        detected.extend(vocab_found)
    else:
        missing.append("tokenizer.json / vocabulary.txt / vocabulary.json")

    for opt in _FW_OPT_FILES:
        if (d / opt).is_file():
            detected.append(opt)

    has_pytorch = (d / "model.safetensors").is_file() or (d / "pytorch_model.bin").is_file()
    return {
        "ok": not missing and not cfg_invalid,
        "detected": detected,
        "missing": missing,
        "has_model_bin": "model.bin" in detected,
        "has_pytorch": has_pytorch,
        "size": _dir_size(d),
    }


def _latest_snapshot(repo_dir: Path) -> Path | None:
    snaps = repo_dir / "snapshots"
    if not snaps.is_dir():
        return None
    for s in sorted((p for p in snaps.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True):
        if _inspect_fw_dir(s)["ok"]:
            return s
    return None


def _discover_fw_submodels(root: Path) -> list[dict]:
    """Finds valid faster-whisper model directories one level below `root` (or HF `models--*` caches)."""
    found: list[dict] = []
    seen: set[str] = set()
    try:
        children = sorted((c for c in root.iterdir() if c.is_dir()), key=lambda p: p.name.lower())
    except OSError:
        return found

    for c in children:
        cand = _latest_snapshot(c) if c.name.startswith("models--") or (c / "snapshots").is_dir() else None
        target = cand if cand else (c if _inspect_fw_dir(c)["ok"] else None)
        if target:
            rp = str(target.resolve())
            if rp not in seen:
                seen.add(rp)
                label = c.name[len("models--"):].replace("--", "/") if c.name.startswith("models--") else c.name
                found.append({"name": label, "path": rp, "size": _dir_size(target)})
    return found


def validate_asr_path(raw_path: str, backend: str = "faster_whisper", model_name: str = "") -> dict:
    """Validates a manually chosen ASR model directory (or file) and returns rich diagnostics."""
    cleaned = (raw_path or "").strip().strip('"')
    base = {
        "valid": False,
        "input_path": cleaned,
        "resolved_path": None,
        "backend": backend,
        "code": "empty",
        "message": "لم يتم تحديد مسار مجلد مخصص (سيُستخدم الاختيار التلقائي).",
        "detected_files": [],
        "missing_files": [],
        "size_bytes": 0,
        "discovered_models": [],
    }
    if not cleaned:
        return base

    p = Path(cleaned).expanduser()
    if not p.exists():
        return {**base, "code": "not_found", "message": f"المسار غير موجود: {cleaned}"}

    # --------------------------------------------------------- faster-whisper
    if backend == "faster_whisper":
        if p.is_file():
            if p.name.lower() == "model.bin":
                p = p.parent
            elif p.suffix.lower() == ".bin":
                return {**base, "code": "wrong_backend",
                        "message": "هذا ملف نموذج بصيغة whisper.cpp (.bin)؛ غيّر المحرك إلى whisper.cpp أو اختر مجلد faster-whisper."}
            else:
                return {**base, "code": "not_dir", "message": "يرجى اختيار مجلد النموذج وليس ملفاً مفرداً."}

        # 1) Direct model directory
        chk = _inspect_fw_dir(p)
        if chk["ok"]:
            rp = str(p.resolve())
            return {**base, "valid": True, "resolved_path": rp, "code": "ok",
                    "message": "✓ مجلد نموذج faster-whisper صالح ومكتمل.",
                    "detected_files": chk["detected"], "size_bytes": chk["size"]}

        # 2) HuggingFace repo directory containing snapshots/<rev>/model.bin
        snap = _latest_snapshot(p)
        if snap:
            schk = _inspect_fw_dir(snap)
            rp = str(snap.resolve())
            return {**base, "valid": True, "resolved_path": rp, "code": "ok_snapshot",
                    "message": "✓ تم التعرف على مجلد نموذج HuggingFace صالح (snapshot).",
                    "detected_files": schk["detected"], "size_bytes": schk["size"]}

        # 3) Partially populated model dir (e.g., has model.bin but missing config/vocab, or PyTorch weights)
        if chk["has_model_bin"]:
            return {**base, "code": "incomplete", "detected_files": chk["detected"], "missing_files": chk["missing"],
                    "size_bytes": chk["size"],
                    "message": "ملفات النموذج غير مكتملة — الناقص: " + "، ".join(chk["missing"])}

        if chk["has_pytorch"]:
            return {**base, "code": "pytorch_format", "missing_files": chk["missing"],
                    "message": "هذا المجلد يحتوي على نموذج PyTorch/Safetensors خام وليس صيغة CTranslate2 المطلوبة لـ faster-whisper (ملف model.bin غير موجود)."}

        # 4) Parent folder holding one or more Whisper model subfolders
        subs = _discover_fw_submodels(p)
        if subs:
            if model_name:
                mlow = model_name.lower()
                exact = [m for m in subs if Path(m["path"]).name.lower() == mlow or m["name"].lower().endswith(mlow)]
                if len(exact) == 1:
                    t = Path(exact[0]["path"])
                    tchk = _inspect_fw_dir(t)
                    return {**base, "valid": True, "resolved_path": exact[0]["path"], "code": "ok_submodel",
                            "message": f"✓ تم العثور على النموذج '{exact[0]['name']}' داخل المجلد والتحقق منه.",
                            "detected_files": tchk["detected"], "size_bytes": tchk["size"], "discovered_models": subs}
            if len(subs) == 1:
                t = Path(subs[0]["path"])
                tchk = _inspect_fw_dir(t)
                return {**base, "valid": True, "resolved_path": subs[0]["path"], "code": "ok_single_submodel",
                        "message": f"✓ تم اكتشاف النموذج '{subs[0]['name']}' تلقائياً داخل المجلد.",
                        "detected_files": tchk["detected"], "size_bytes": tchk["size"], "discovered_models": subs}
            return {**base, "code": "multiple_models", "discovered_models": subs,
                    "message": f"تم العثور على {len(subs)} نماذج داخل هذا المجلد — اختر أحدها أدناه لتحديده."}

        return {**base, "code": "missing_files", "missing_files": chk["missing"],
                "message": "المجلد لا يحتوي على ملفات نموذج faster-whisper صالحة (يجب توفر model.bin و config.json وملف المفردات)."}

    # --------------------------------------------------------- whisper.cpp
    if p.is_file():
        if p.name.lower() == "model.bin" and (p.parent / "config.json").is_file():
            return {**base, "code": "wrong_backend",
                    "message": "هذا مجلد نموذج faster-whisper (CTranslate2)؛ غيّر المحرك إلى faster-whisper."}
        if p.suffix.lower() != ".bin" or p.stat().st_size < 1024:
            return {**base, "code": "invalid_bin", "message": "يجب اختيار ملف نموذج ggml بصيغة .bin صالح وغير فارغ."}
        rp = str(p.resolve())
        return {**base, "valid": True, "resolved_path": rp, "code": "ok",
                "message": f"✓ ملف نموذج whisper.cpp صالح ({p.name}).",
                "detected_files": [p.name], "size_bytes": p.stat().st_size}

    # Directory mode for whisper.cpp
    if _inspect_fw_dir(p)["ok"]:
        return {**base, "code": "wrong_backend",
                "message": "هذا مجلد نموذج faster-whisper (CTranslate2)؛ غيّر المحرك إلى faster-whisper."}

    bins = [f for f in sorted(p.glob("*.bin")) if f.is_file() and f.stat().st_size >= 1024 and f.name.lower() != "model.bin"]
    subs = [{"name": b.name, "path": str(b.resolve()), "size": b.stat().st_size} for b in bins]
    if not bins:
        return {**base, "code": "missing_files", "missing_files": [f"ggml-{model_name or 'small'}.bin"],
                "message": "المجلد لا يحتوي على أي ملف نموذج whisper.cpp بصيغة ggml-*.bin."}

    if model_name:
        preferred = [b for b in bins if b.name.lower() in (f"ggml-{model_name.lower()}.bin", f"{model_name.lower()}.bin")]
        if len(preferred) == 1:
            b = preferred[0]
            return {**base, "valid": True, "resolved_path": str(b.resolve()), "code": "ok",
                    "message": f"✓ تم التحقق من ملف النموذج {b.name}.",
                    "detected_files": [b.name], "size_bytes": b.stat().st_size, "discovered_models": subs}
    if len(bins) == 1:
        b = bins[0]
        return {**base, "valid": True, "resolved_path": str(b.resolve()), "code": "ok",
                "message": f"✓ تم العثور على ملف النموذج {b.name} والتحقق منه.",
                "detected_files": [b.name], "size_bytes": b.stat().st_size, "discovered_models": subs}
    return {**base, "code": "multiple_models", "discovered_models": subs,
            "message": f"يحتوي المجلد على {len(bins)} ملفات نماذج (.bin) — اختر الملف المطلوب أدناه."}


def _hf_snapshot(repo: str, cache: Path) -> Path | None:
    return _latest_snapshot(cache / ("models--" + repo.replace("/", "--")))


def resolve_faster_whisper(name: str, hf_cache: str = "", manual_dir: str = "") -> str | None:
    """Local dir path for a faster-whisper model or None if not present offline."""
    if manual_dir and manual_dir.strip():
        v = validate_asr_path(manual_dir, "faster_whisper", name)
        return v["resolved_path"] if v["valid"] else None
    if not name:
        return None
    p = Path(name)
    if p.is_dir() and _inspect_fw_dir(p)["ok"]:
        return str(p)
    local = models_dir() / "whisper" / name
    if local.is_dir() and _inspect_fw_dir(local)["ok"]:
        return str(local)
    repo = WHISPER_REPOS.get(name, name if "/" in name else None)
    if repo:
        snap = _hf_snapshot(repo, Path(hf_cache) if hf_cache else default_hf_cache())
        if snap:
            return str(snap)
    return None


def resolve_whisper_cpp(name: str, manual_dir: str = "") -> str | None:
    if manual_dir and manual_dir.strip():
        v = validate_asr_path(manual_dir, "whisper_cpp", name)
        return v["resolved_path"] if v["valid"] else None
    p = Path(name)
    if p.is_file():
        return str(p)
    cand = models_dir() / "whisper-cpp" / f"ggml-{name}.bin"
    return str(cand) if cand.exists() else None


def cuda_available() -> bool:
    try:
        from .paths import register_nvidia_dlls
        register_nvidia_dlls()
        import ctranslate2  # type: ignore
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


_cache: dict[tuple, object] = {}
_cache_lock = threading.Lock()


def active_info() -> dict:
    with _cache_lock:
        if not _cache:
            return {"loaded": False, "label": "", "device": ""}
        key = next(iter(_cache.keys()))
        return {"loaded": True, "label": Path(str(key[1])).name, "device": str(key[2]).upper()}


def unload() -> bool:
    """Ejects any cached Whisper model from RAM & GPU VRAM."""
    import gc
    with _cache_lock:
        had = bool(_cache)
        _cache.clear()
    gc.collect()
    try:
        import torch  # type: ignore
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    return had


def _read_wav_f32(wav_path: str):
    """Reads a 16 kHz mono PCM16 WAV into a float32 numpy array (bypasses PyAV 19 metadata_errors issue)."""
    import numpy as np
    with wave.open(wav_path, "rb") as wf:
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def _load_faster_whisper(path: str, device: str):
    from faster_whisper import WhisperModel  # type: ignore
    if device == "auto":
        device = "cuda" if cuda_available() else "cpu"
    compute = "float16" if device == "cuda" else "int8"
    key = ("fw", path, device)
    with _cache_lock:
        if key not in _cache:
            _cache.clear()
            _cache[key] = WhisperModel(path, device=device, compute_type=compute, local_files_only=True,
                                       cpu_threads=max(1, (os.cpu_count() or 4) - 1))
        return _cache[key]


def verify_asr_model(raw_path: str, backend: str = "faster_whisper", model_name: str = "",
                     device: str = "auto", load_test: bool = False) -> dict:
    """Runs structural validation and, if `load_test=True`, verifies actual engine loading."""
    res = validate_asr_path(raw_path, backend, model_name)
    res["load_verified"] = False
    res["active_device"] = None
    if not res["valid"] or not load_test:
        return res
    try:
        if backend == "faster_whisper":
            if not importlib.util.find_spec("faster_whisper"):
                res["message"] += " (تنبيه: مكتبة faster-whisper غير مثبتة لاختبار التحميل الفعلي)"
                return res
            eff_dev = ("cuda" if cuda_available() else "cpu") if device == "auto" else device
            _load_faster_whisper(res["resolved_path"], eff_dev)
            res["load_verified"] = True
            res["active_device"] = eff_dev
            res["message"] = f"✓ تم التحقق من المجلد وتحميل النموذج بنجاح على ({eff_dev.upper()})."
        else:
            if not importlib.util.find_spec("pywhispercpp"):
                res["message"] += " (تنبيه: مكتبة pywhispercpp غير مثبتة لاختبار التحميل الفعلي)"
                return res
            from pywhispercpp.model import Model  # type: ignore
            Model(res["resolved_path"], print_progress=False, print_realtime=False)
            res["load_verified"] = True
            res["active_device"] = "metal/cpu"
            res["message"] = "✓ تم التحقق من الملف وتحميل نموذج whisper.cpp بنجاح."
    except Exception as e:  # noqa: BLE001
        res["valid"] = False
        res["code"] = "load_failed"
        res["message"] = f"فشل تحميل النموذج فعلياً رغم وجود الملفات: {str(e)[:300]}"
    return res


def transcribe(wav: str, settings, duration: float,
               progress: Callable[[float], None] | None = None,
               cancel: threading.Event | None = None,
               on_segment: Callable[[Segment, int], None] | None = None) -> tuple[list[Segment], str]:
    """Returns (segments, model_label)."""
    lang = None if settings.source_language in ("", "auto") else settings.source_language
    backend = settings.asr_backend
    avail = available_backends()
    if backend not in avail:
        if not avail:
            raise ASRMissing("No ASR backend installed (pip install faster-whisper).")
        backend = avail[0]

    manual = getattr(settings, "whisper_model_dir", "").strip()
    out: list[Segment] = []
    if backend == "faster_whisper":
        if manual:
            val = validate_asr_path(manual, "faster_whisper", settings.whisper_model)
            if not val["valid"]:
                raise ASRMissing(f"مجلد نموذج الصوت المحدد غير صالح: {val['message']}")
            path = val["resolved_path"]
            label = f"faster-whisper:{Path(path).name}"
        else:
            path = resolve_faster_whisper(settings.whisper_model, settings.hf_cache_dir)
            label = f"faster-whisper:{settings.whisper_model}"
        if not path:
            raise ASRMissing(f"Whisper model '{settings.whisper_model}' not found locally.",
                             download_item=f"whisper:{settings.whisper_model}")
        model = _load_faster_whisper(path, settings.whisper_device)
        audio = _read_wav_f32(wav)
        vad_params = {
            "threshold": 0.30,
            "min_speech_duration_ms": 120,
            "min_silence_duration_ms": 500,
            "speech_pad_ms": 300,
        }
        segs, info = model.transcribe(
            audio, language=lang, vad_filter=settings.vad_filter, vad_parameters=vad_params,
            beam_size=5, condition_on_previous_text=False,
            no_speech_threshold=0.80, log_prob_threshold=-1.5, compression_ratio_threshold=2.6,
        )
        total = duration or getattr(info, "duration", 0) or (len(audio) / 16000.0) or 1.0
        for s in segs:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            if s.text.strip():
                seg = Segment(float(s.start), float(s.end), s.text.strip())
                out.append(seg)
                if on_segment:
                    on_segment(seg, len(out))
            if progress:
                progress(min(0.95, s.end / total))

        # Gap-recovery pass: re-check uncovered audio gaps (>= 3.5s) with energy above silence without VAD
        if settings.vad_filter and len(audio) > 0:
            import numpy as np
            sr = 16000
            audio_dur = len(audio) / sr
            gaps: list[tuple[float, float]] = []
            prev_end = 0.0
            for seg in out:
                if seg.start - prev_end >= 3.5:
                    gaps.append((prev_end, seg.start))
                prev_end = max(prev_end, seg.end)
            if audio_dur - prev_end >= 3.5:
                gaps.append((prev_end, audio_dur))

            recovered: list[Segment] = []
            det_lang = lang or getattr(info, "language", None)
            for g0, g1 in gaps:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                sl = audio[int(g0 * sr):int(g1 * sr)]
                if sl.size < sr or float(np.sqrt(np.mean(sl * sl))) < 0.008:
                    continue
                g_segs, _ = model.transcribe(
                    sl, language=det_lang, vad_filter=False, beam_size=5,
                    condition_on_previous_text=False, no_speech_threshold=0.85, log_prob_threshold=-1.5,
                )
                for gs in g_segs:
                    txt = gs.text.strip()
                    if txt:
                        rseg = Segment(g0 + float(gs.start), min(g1, g0 + float(gs.end)), txt)
                        recovered.append(rseg)
                        if on_segment:
                            on_segment(rseg, len(out) + len(recovered))
            if recovered:
                out.extend(recovered)
                out.sort(key=lambda x: (x.start, x.end))
        if progress:
            progress(1.0)
        return out, label

    # whisper.cpp (Metal on macOS)
    from pywhispercpp.model import Model  # type: ignore
    if manual:
        val = validate_asr_path(manual, "whisper_cpp", settings.whisper_model)
        if not val["valid"]:
            raise ASRMissing(f"مسار نموذج whisper.cpp المحدد غير صالح: {val['message']}")
        path = val["resolved_path"]
        label = f"whisper.cpp:{Path(path).name}"
    else:
        path = resolve_whisper_cpp(settings.whisper_model)
        label = f"whisper.cpp:{settings.whisper_model}"
    if not path:
        raise ASRMissing(f"whisper.cpp model 'ggml-{settings.whisper_model}.bin' not found locally.",
                         download_item=f"whispercpp:{settings.whisper_model}")
    model = Model(path, print_progress=False, print_realtime=False)
    for s in model.transcribe(wav, language=lang or "auto"):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        if s.text.strip():
            seg = Segment(s.t0 / 100.0, s.t1 / 100.0, s.text.strip())
            out.append(seg)
            if on_segment:
                on_segment(seg, len(out))
        if progress and duration:
            progress(min(1.0, s.t1 / 100.0 / duration))
    return out, label
