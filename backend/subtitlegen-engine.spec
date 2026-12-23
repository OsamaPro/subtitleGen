# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for SubtitleGen's Python sidecar (`subtitlegen-engine`, onedir layout).

Uses `onedir` (`COLLECT`) so large GPU libraries (CUDA cuDNN/cuBLAS, ONNX Runtime, Whisper)
start instantaneously without unpacking gigabytes into `%TEMP%` on every launch and never hit
single-EXE archive size limits. Bundled by Tauri via `bundle.resources` (`engine-dist/`).
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

HERE = Path(SPECPATH).resolve()
sys.path.insert(0, str(HERE))
from engine.paths import register_nvidia_dlls  # noqa: E402
register_nvidia_dlls()

datas: list[tuple[str, str]] = []
binaries: list[tuple[str, str]] = []
hiddenimports: list[str] = [
    "engine",
    "engine.api",
    "engine.asr",
    "engine.audit",
    "engine.consent",
    "engine.ffmpeg",
    "engine.folderdb",
    "engine.models",
    "engine.netguard",
    "engine.ocr",
    "engine.paths",
    "engine.pipeline",
    "engine.scanner",
    "engine.settings",
    "engine.srt",
    "engine.subtitles",
    "engine.translator",
    *collect_submodules("uvicorn"),
    *collect_submodules("fastapi"),
    "anyio._backends._asyncio",
]

# Bundle local ffmpeg/ffprobe if placed in backend/bin/
bin_folder = HERE / "bin"
if bin_folder.is_dir():
    for f in bin_folder.iterdir():
        if f.is_file():
            binaries.append((str(f), "bin"))

# Dynamically include any installed AI / acceleration libraries
OPTIONAL_PKGS = [
    "faster_whisper",
    "ctranslate2",
    "tokenizers",
    "onnxruntime",
    "rapidocr_onnxruntime",
    "paddleocr",
    "paddle",
    "easyocr",
    "llama_cpp",
    "pywhispercpp",
    "transformers",
]

for pkg in OPTIONAL_PKGS:
    if importlib.util.find_spec(pkg) is not None:
        d, b, h = collect_all(pkg)
        datas += [(s, t) for (s, t) in d if not s.endswith((".lib", ".a", ".h", ".cuh"))]
        binaries += b
        hiddenimports += h

# Bundle pip-installed NVIDIA CUDA runtime DLLs (`site-packages/nvidia/**/*.dll`, CUDA 12 & 13 layouts)
seen_nv: set[str] = set()
for sp in sys.path:
    nv_root = Path(sp) / "nvidia"
    if nv_root.is_dir():
        for dll in nv_root.rglob("*.dll"):
            rel_dir = str(Path("nvidia") / dll.parent.relative_to(nv_root))
            key = f"{rel_dir}/{dll.name}".lower()
            if key not in seen_nv:
                seen_nv.add(key)
                binaries.append((str(dll), rel_dir))

a = Analysis(
    [str(HERE / "run.py")],
    pathex=[str(HERE)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "pytest", "IPython", "onnxruntime.quantization"],
    noarchive=False,
    optimize=0,
)

# Drop unused TensorRT provider DLL pulled by PyInstaller's built-in onnxruntime hook
a.binaries = [b for b in a.binaries if "tensorrt" not in b[0].lower()]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="subtitlegen-engine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="engine-dist",
)
