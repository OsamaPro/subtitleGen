"""Managed llama.cpp `llama-server` launcher with Qwen4 Engram (--ple), MTP, Vision (--mmproj),
and Thinking / Non-thinking generation presets.
"""
from __future__ import annotations

import collections
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .settings import Settings

_lock = threading.RLock()
_proc: subprocess.Popen | None = None
_cmd_used: list[str] = []
_started_at: float | None = None
_logs: collections.deque[str] = collections.deque(maxlen=120)

_SHARD_RE = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$", re.IGNORECASE)


def _find_binary(configured: str) -> str | None:
    if configured and Path(configured).is_file():
        return configured
    for name in ("llama-server.exe", "llama-server"):
        hit = shutil.which(name)
        if hit:
            return hit
    return None


def auto_detect_companions(model_path: str) -> dict[str, Any]:
    """Given a GGUF model path (e.g. Qwen4-...-00001-of-00002.gguf), locate:
    - All split shards in the same folder
    - Engram (--ple) file in a sibling/parent `engram/` folder (without moving it)
    - Vision projector (--mmproj) files (mmproj-BF16.gguf / mmproj-F16.gguf / *mmproj*.gguf)
    """
    result: dict[str, Any] = {
        "shards": [],
        "missing_shards": [],
        "ple_candidates": [],
        "mmproj_candidates": [],
    }
    if not model_path:
        return result
    p = Path(model_path)
    if not p.exists():
        return result
    folder = p.parent

    # 1. Split GGUF shards in the same folder
    m = _SHARD_RE.match(p.name)
    if m:
        prefix, _idx, total_s = m.group(1), int(m.group(2)), int(m.group(3))
        for i in range(1, total_s + 1):
            shard = folder / f"{prefix}-{i:05d}-of-{total_s:05d}.gguf"
            if shard.is_file():
                result["shards"].append(str(shard))
            else:
                result["missing_shards"].append(str(shard))
    else:
        result["shards"].append(str(p))

    # 2. Engram (--ple) files in `engram/` folder (same dir or parent dir) — never merged into model dir
    # Per Unsloth Qwen4 docs, engram files use `.gguf_file` (or `.gguf`).
    search_engram_dirs = [folder / "engram", folder.parent / "engram", folder]
    seen_ple: set[str] = set()
    for d in search_engram_dirs:
        if not d.is_dir():
            continue
        for pat in ("*engram*.gguf_file", "*engram*.gguf"):
            for f in sorted(d.glob(pat)):
                s = str(f)
                if s not in seen_ple:
                    seen_ple.add(s)
                    result["ple_candidates"].append(s)

    # 3. Vision mmproj files (prefer BF16, then F16, then any mmproj*.gguf)
    search_mm_dirs = [folder, folder.parent, folder / "mmproj"]
    seen_mm: set[str] = set()
    mm_files: list[Path] = []
    for d in search_mm_dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*mmproj*.gguf")):
            s = str(f)
            if s not in seen_mm:
                seen_mm.add(s)
                mm_files.append(f)
    mm_files.sort(key=lambda f: (0 if "bf16" in f.name.lower() else 1 if "f16" in f.name.lower() else 2, f.name.lower()))
    result["mmproj_candidates"] = [str(f) for f in mm_files]
    return result


def verify_setup(cfg: Settings) -> dict[str, Any]:
    """Verify binary, split shards, Engram (--ple) path, and Vision (--mmproj) path."""
    checks: list[dict[str, Any]] = []
    bin_path = _find_binary(cfg.llama_server_bin)
    version_text = ""
    if bin_path:
        try:
            creation = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            out = subprocess.run([bin_path, "--version"], capture_output=True, text=True, timeout=6, creationflags=creation)
            version_text = (out.stdout or out.stderr or "").strip().splitlines()[0] if (out.stdout or out.stderr) else ""
        except Exception as e:
            version_text = str(e)
        checks.append({"id": "binary", "ok": True, "label": "llama-server", "detail": f"{bin_path} ({version_text})" if version_text else bin_path})
    else:
        checks.append({"id": "binary", "ok": False, "label": "llama-server", "detail": "لم يتم العثور على llama-server.exe — حدّد مساره يدوياً أو أضفه إلى PATH."})

    model_ok = bool(cfg.llama_server_model and Path(cfg.llama_server_model).is_file())
    ple_ok = bool(cfg.llama_server_enable_engram and cfg.llama_server_ple and Path(cfg.llama_server_ple).is_file())
    comp = auto_detect_companions(cfg.llama_server_model) if model_ok else {"shards": [], "missing_shards": [], "ple_candidates": [], "mmproj_candidates": []}
    if not model_ok:
        checks.append({"id": "model", "ok": False, "label": "ملف النموذج (-m)", "detail": "ملف النموذج الأساسي غير محدد أو غير موجود."})
    elif comp["missing_shards"]:
        checks.append({"id": "model", "ok": False, "label": "أجزاء النموذج (Shards)", "detail": f"أجزاء ناقصة مطلوبة في نفس مجلد الجزء الأول: {', '.join(Path(x).name for x in comp['missing_shards'])} (ملف Engram لا يغني عن الجزء الثاني من أوزان النموذج)."})
    else:
        checks.append({"id": "model", "ok": True, "label": "أجزاء النموذج (Shards)", "detail": f"مكتمل ({len(comp['shards'])} جزء/أجزاء) في نفس المجلد."})

    if cfg.llama_server_enable_engram:
        if ple_ok:
            checks.append({"id": "engram", "ok": True, "label": "ملف Engram (--ple)", "detail": f"جاهز في مكانه: {cfg.llama_server_ple}"})
        else:
            checks.append({"id": "engram", "ok": False, "label": "ملف Engram (--ple)", "detail": "مفعّل لكن المسار غير موجود. أبقِ مجلد engram في مكانه واختر ملف Qwen4-...-engram-*.gguf_file."})

    if cfg.llama_server_enable_vision:
        mm_ok = bool(cfg.llama_server_mmproj and Path(cfg.llama_server_mmproj).is_file())
        if mm_ok:
            checks.append({"id": "mmproj", "ok": True, "label": "قراءة الصور (--mmproj)", "detail": f"جاهز: {Path(cfg.llama_server_mmproj).name}"})
        else:
            checks.append({"id": "mmproj", "ok": False, "label": "قراءة الصور (--mmproj)", "detail": "مفعّل لكن ملف mmproj (مثل mmproj-BF16.gguf أو mmproj-F16.gguf) غير موجود."})

    all_ok = all(c["ok"] for c in checks)
    return {
        "ok": all_ok,
        "checks": checks,
        "companions": comp,
        "command": build_command(cfg),
    }


def build_command(cfg: Settings) -> list[str]:
    """Build the exact llama-server CLI command from Settings."""
    bin_path = _find_binary(cfg.llama_server_bin) or cfg.llama_server_bin or "llama-server"
    cmd: list[str] = [bin_path]
    if cfg.llama_server_model:
        cmd += ["-m", cfg.llama_server_model]
    if cfg.llama_server_enable_engram and cfg.llama_server_ple:
        cmd += ["--ple", cfg.llama_server_ple]
    if cfg.llama_server_enable_vision and cfg.llama_server_mmproj:
        cmd += ["--mmproj", cfg.llama_server_mmproj, "--mmproj-offload"]

    # Memory / Engram / MTP flags (Unsloth Qwen4 format)
    if cfg.llama_server_mmap:
        cmd += ["--load-mode", "mmap"]
    if cfg.llama_server_lazy_mode:
        cmd += ["--lazy-mode", "on"]
    if cfg.llama_server_cpu_ple_offload and cfg.llama_server_enable_engram:
        cmd += ["-ot", "per_layer_token_embd=CPU"]
    if cfg.llama_server_enable_mtp:
        spec_type = getattr(cfg, "llama_server_spec_type", "draft-mtp") or "draft-mtp"
        n_max = max(1, int(getattr(cfg, "llama_server_spec_draft_n_max", 2) or 2))
        cmd += ["--spec-type", spec_type, "--spec-draft-n-max", str(n_max)]

    # GPU layers, Context, Flash Attention, KV Cache Quantization, Jinja
    ngl = int(getattr(cfg, "llama_server_ngl", 99) if getattr(cfg, "llama_server_ngl", None) is not None else 99)
    if ngl >= 0:
        cmd += ["-ngl", str(ngl)]
    ctx = max(1024, int(cfg.llama_server_ctx or 32768))
    cmd += ["-c", str(ctx)]
    if getattr(cfg, "llama_server_flash_attn", True):
        cmd += ["-fa", "on"]
    kv = (getattr(cfg, "llama_server_kv_cache", "q8_0") or "f16").lower()
    if kv in ("q8_0", "q4_0"):
        cmd += ["--cache-type-k", kv, "--cache-type-v", kv]
    if getattr(cfg, "llama_server_jinja", True):
        cmd += ["--jinja"]

    # Generation & Thinking/Non-thinking parameters
    preset = (cfg.generation_preset or "non_thinking").lower()
    if preset == "thinking":
        temp, top_p, top_k, min_p, pres = 1.0, 0.95, 20, 0.0, 0.0
        reasoning = "on"
    elif preset == "non_thinking":
        temp, top_p, top_k, min_p, pres = 0.7, 0.8, 20, 0.0, 1.5
        reasoning = "off"
    else:
        temp = float(cfg.temperature)
        top_p = float(cfg.top_p)
        top_k = int(cfg.top_k)
        min_p = float(cfg.min_p)
        pres = float(cfg.presence_penalty)
        reasoning = (cfg.reasoning_mode or "off").lower()

    if reasoning == "off":
        cmd += ["--reasoning", "off"]
    elif reasoning == "on":
        cmd += ["--reasoning-format", "deepseek", "--reasoning", "on"]
    cmd += [
        "--temp", f"{temp:g}",
        "--top-p", f"{top_p:g}",
        "--top-k", str(top_k),
        "--min-p", f"{min_p:g}",
    ]
    if pres > 0:
        cmd += ["--presence-penalty", f"{pres:g}"]

    # Host / port (always loopback for offline safety)
    port = int(cfg.llama_server_port or 8080)
    cmd += ["--host", "127.0.0.1", "--port", str(port)]

    if cfg.llama_server_extra_args and cfg.llama_server_extra_args.strip():
        try:
            cmd += shlex.split(cfg.llama_server_extra_args.strip(), posix=(os.name != "nt"))
        except Exception:
            cmd += cfg.llama_server_extra_args.strip().split()
    return cmd


def _reader_thread(pipe) -> None:
    try:
        for line in iter(pipe.readline, ""):
            if not line:
                break
            _logs.append(line.rstrip())
    except Exception:
        pass


def start(cfg: Settings) -> dict[str, Any]:
    global _proc, _cmd_used, _started_at
    with _lock:
        if _proc is not None and _proc.poll() is None:
            return status(cfg)
        v = verify_setup(cfg)
        if not v["ok"]:
            failed = "; ".join(c["detail"] for c in v["checks"] if not c["ok"])
            raise RuntimeError(f"فشل التحقق قبل التشغيل: {failed}")
        cmd = v["command"]
        _logs.clear()
        creation = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        _proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creation,
        )
        _cmd_used = cmd
        _started_at = time.time()
        if _proc.stdout is not None:
            threading.Thread(target=_reader_thread, args=(_proc.stdout,), daemon=True).start()
        return status(cfg)


def stop() -> dict[str, Any]:
    global _proc, _started_at
    with _lock:
        if _proc is not None and _proc.poll() is None:
            try:
                _proc.terminate()
                _proc.wait(timeout=5)
            except Exception:
                try:
                    _proc.kill()
                except Exception:
                    pass
        _proc = None
        _started_at = None
        return {"running": False, "pid": None, "logs": list(_logs)[-40:]}


_TPS_PROMPT_RE = re.compile(r"prompt eval time.*?([\d.]+)\s+tokens per second", re.IGNORECASE)
_TPS_GEN_RE = re.compile(r"(?<!prompt )eval time.*?([\d.]+)\s+tokens per second", re.IGNORECASE)


def _extract_speeds(lines: list[str]) -> dict[str, float | None]:
    prompt_tps: float | None = None
    gen_tps: float | None = None
    for ln in reversed(lines):
        if gen_tps is None:
            m = _TPS_GEN_RE.search(ln)
            if m:
                gen_tps = float(m.group(1))
        if prompt_tps is None:
            m = _TPS_PROMPT_RE.search(ln)
            if m:
                prompt_tps = float(m.group(1))
        if prompt_tps is not None and gen_tps is not None:
            break
    return {"prompt_tps": prompt_tps, "gen_tps": gen_tps}


def auto_tune() -> dict[str, Any]:
    """Recommend optimal Unsloth Qwen4 llama-server settings based on detected GPU VRAM."""
    vram_gb = 0.0
    gpu_name = "CPU"
    try:
        creation = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4, creationflags=creation,
        )
        if out.returncode == 0 and out.stdout.strip():
            best_mb = 0.0
            for line in out.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 2:
                    mb = float(parts[1])
                    if mb > best_mb:
                        best_mb = mb
                        gpu_name = parts[0]
            vram_gb = round(best_mb / 1024.0, 1)
    except Exception:
        pass

    if vram_gb >= 24.0:
        patch = {
            "llama_server_ngl": 99,
            "llama_server_ctx": 32768,
            "llama_server_flash_attn": True,
            "llama_server_kv_cache": "q8_0",
            "llama_server_mmap": True,
            "llama_server_lazy_mode": True,
            "llama_server_cpu_ple_offload": True,
            "llama_server_enable_mtp": True,
            "llama_server_spec_type": "draft-mtp",
            "llama_server_spec_draft_n_max": 2,
            "llama_server_jinja": True,
        }
        profile = f"أداء فائق ({gpu_name} — {vram_gb} GB VRAM): سياق 32K + KV q8_0 + Flash Attention + MTP + تفريغ Engram على CPU/SSD"
    elif vram_gb >= 12.0:
        patch = {
            "llama_server_ngl": 99,
            "llama_server_ctx": 16384,
            "llama_server_flash_attn": True,
            "llama_server_kv_cache": "q8_0",
            "llama_server_mmap": True,
            "llama_server_lazy_mode": True,
            "llama_server_cpu_ple_offload": True,
            "llama_server_enable_mtp": True,
            "llama_server_spec_type": "draft-mtp",
            "llama_server_spec_draft_n_max": 2,
            "llama_server_jinja": True,
        }
        profile = f"متوازن ({gpu_name} — {vram_gb} GB VRAM): سياق 16K + KV q8_0 + Flash Attention + MTP + تفريغ Engram على CPU"
    else:
        patch = {
            "llama_server_ngl": 0,
            "llama_server_ctx": 8192,
            "llama_server_flash_attn": True,
            "llama_server_kv_cache": "q8_0",
            "llama_server_mmap": True,
            "llama_server_lazy_mode": True,
            "llama_server_cpu_ple_offload": True,
            "llama_server_enable_mtp": True,
            "llama_server_spec_type": "draft-mtp",
            "llama_server_spec_draft_n_max": 2,
            "llama_server_jinja": True,
        }
        profile = f"وضع توفير الذاكرة ({gpu_name} — {vram_gb} GB VRAM): سياق 8K + KV q8_0 + mmap/lazy-mode"

    return {"gpu": gpu_name, "vram_gb": vram_gb, "profile": profile, "patch": patch}


def status(cfg: Settings | None = None) -> dict[str, Any]:
    with _lock:
        running = _proc is not None and _proc.poll() is None
        exit_code = None if running else (_proc.poll() if _proc is not None else None)
        port = int(cfg.llama_server_port or 8080) if cfg else 8080
        recent = list(_logs)[-40:]
        speeds = _extract_speeds(list(_logs))
        return {
            "running": running,
            "pid": _proc.pid if running and _proc else None,
            "exit_code": exit_code,
            "started_at": _started_at if running else None,
            "api_base": f"http://127.0.0.1:{port}/v1",
            "command": _cmd_used if running else (build_command(cfg) if cfg else []),
            "logs": recent,
            "prompt_tps": speeds["prompt_tps"],
            "gen_tps": speeds["gen_tps"],
        }
