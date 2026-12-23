#!/usr/bin/env bash
# End-to-end macOS packaging script: builds the standalone Python sidecar (PyInstaller)
# with Apple Silicon Metal acceleration (M1/M2/M3/M4) and creates the `.app` + `.dmg` installer.
#
# Usage:
#   ./scripts/build-macos.sh [--install-ai] [--target aarch64-apple-darwin|x86_64-apple-darwin]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
INSTALL_AI=0
TARGET="$(rustc -vV | awk '/^host:/ {print $2}')"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install-ai) INSTALL_AI=1; shift ;;
    --target) TARGET="$2"; shift 2 ;;
    *) echo "Unknown flag: $1" >&2; exit 1 ;;
  esac
done

if [[ ! -x "$BACKEND/.venv/bin/python" ]]; then
  echo "==> Creating backend virtual environment ..."
  python3 -m venv "$BACKEND/.venv"
fi
PY="$BACKEND/.venv/bin/python"

echo "==> Installing core & packaging Python requirements ..."
"$PY" -m pip install -q -r "$BACKEND/requirements.txt" -r "$BACKEND/requirements-dev.txt"

if [[ "$INSTALL_AI" -eq 1 ]]; then
  echo "==> Installing AI packages with Apple Metal acceleration ..."
  "$PY" -m pip install -q faster-whisper rapidocr_onnxruntime
  # whisper.cpp & llama.cpp compile with Metal enabled by default on Apple Silicon
  GGML_METAL=1 CMAKE_ARGS="-DGGML_METAL=on" "$PY" -m pip install -q pywhispercpp llama-cpp-python
fi

"$ROOT/scripts/build-sidecar.sh" "$TARGET"

echo "==> Building Tauri macOS bundle (.app & .dmg) for $TARGET ..."
(
  cd "$FRONTEND"
  [[ -d node_modules ]] || npm install --no-fund --no-audit
  npx tauri build --target "$TARGET" --bundles app,dmg --config src-tauri/tauri.bundle.conf.json
)

echo "==> Build complete! DMG is in frontend/src-tauri/target/$TARGET/release/bundle/dmg/"
