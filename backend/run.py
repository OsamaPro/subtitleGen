"""Engine entry point. Used by `python run.py` in dev and as the PyInstaller sidecar entry.

Args: --port <n> (default 8765 / $SUBGEN_PORT), --parent-pid <pid> (exit when the Tauri app dies).
"""
from __future__ import annotations

import multiprocessing
import os
import sys
import threading
import time

# Windowed (no-console) builds have no stdio; log stderr to %APPDATA%/SubtitleGen/engine-error.log.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    try:
        _log_base = os.environ.get("APPDATA") or os.path.expanduser("~")
        _log_dir = os.path.join(_log_base, "SubtitleGen")
        os.makedirs(_log_dir, exist_ok=True)
        sys.stderr = open(os.path.join(_log_dir, "engine-error.log"), "a", encoding="utf-8", buffering=1)
    except OSError:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

# The network guard must be installed BEFORE any third-party library is imported.
from engine import netguard  # noqa: E402
from engine.paths import register_nvidia_dlls  # noqa: E402

netguard.install()
register_nvidia_dlls()


def _arg(name: str, default: str | None = None) -> str | None:
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT -> still running
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _watch_parent(pid: int) -> None:
    while True:
        time.sleep(2)
        if not _pid_alive(pid):
            os._exit(0)


def main() -> None:
    import uvicorn
    from engine.api import app

    port = int(_arg("--port", os.environ.get("SUBGEN_PORT", "8765")))
    ppid = _arg("--parent-pid")
    if ppid:
        threading.Thread(target=_watch_parent, args=(int(ppid),), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False, log_config=None)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
