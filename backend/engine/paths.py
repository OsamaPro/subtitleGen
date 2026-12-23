"""Platform-aware paths: app data dir, bundled binaries, HF cache, model dirs."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "SubtitleGen"


def data_dir() -> Path:
    env = os.environ.get("SUBGEN_DATA_DIR")
    if env:
        p = Path(env)
    elif sys.platform == "win32":
        p = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        p = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def bin_dir() -> Path:
    """Folder where user-approved downloaded binaries (e.g. ffmpeg) live."""
    p = data_dir() / "bin"
    p.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> Path:
    p = data_dir() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


def bundle_dirs() -> list[Path]:
    """Directories that may contain binaries shipped with the app bundle."""
    dirs: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs += [Path(meipass), Path(meipass) / "bin"]
    exe_dir = Path(sys.executable).resolve().parent
    dirs += [exe_dir, exe_dir / "bin"]
    if sys.platform == "darwin":
        dirs.append(exe_dir.parent / "Resources")
    dirs.append(Path(__file__).resolve().parent.parent / "bin")
    return dirs


def default_hf_cache() -> Path:
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def default_gguf_dirs() -> list[Path]:
    """Common places users keep GGUF files (LM Studio, Ollama-agnostic, custom)."""
    home = Path.home()
    cands = [
        models_dir() / "gguf",
        home / ".lmstudio" / "models",
        home / ".cache" / "lm-studio" / "models",
        home / "models",
    ]
    return [c for c in cands if c.exists()]


def register_nvidia_dlls() -> None:
    """On Windows, expose CUDA runtime DLLs installed via pip (`nvidia/*/bin`) so
    `ctranslate2` and `onnxruntime-gpu` work without a system-wide CUDA Toolkit."""
    if sys.platform != "win32":
        return
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass) / "nvidia")
    for sp in sys.path:
        cand = Path(sp) / "nvidia"
        if cand.is_dir():
            roots.append(cand)
    added: list[str] = []
    for root in roots:
        if not root.is_dir():
            continue
        for b in sorted({dll.parent for dll in root.rglob("*.dll")}):
            s = str(b.resolve())
            if s not in added:
                added.append(s)
                try:
                    os.add_dll_directory(s)
                except OSError:
                    pass
    if added:
        os.environ["PATH"] = os.pathsep.join(added) + os.pathsep + os.environ.get("PATH", "")
