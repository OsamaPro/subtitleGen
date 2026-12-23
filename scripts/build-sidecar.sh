#!/usr/bin/env bash
# Builds the standalone Python engine (`onedir` layout) via PyInstaller directly into
# `frontend/src-tauri/engine-dist/`, ready for Tauri `bundle.resources`.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
TAURI_DIR="$ROOT/frontend/src-tauri"
ENGINE_OUT="$TAURI_DIR/engine-dist"

pkill -f "subtitlegen-engine" 2>/dev/null || true

PY="$BACKEND/.venv/bin/python"
if [[ ! -x "$PY" ]]; then PY="python3"; fi

echo "==> Building standalone Python engine (onedir) ..."
(
  cd "$BACKEND"
  "$PY" -m PyInstaller --noconfirm --clean --distpath "$TAURI_DIR" subtitlegen-engine.spec
)

chmod +x "$ENGINE_OUT/subtitlegen-engine"

if [[ "$(uname -s)" == "Darwin" ]]; then
  find "$ENGINE_OUT" -type f \( -name "*.dylib" -o -name "*.so" -o -name "subtitlegen-engine" \) -exec codesign --force -s - {} + || true
fi

echo "==> Engine ready: $ENGINE_OUT/subtitlegen-engine"
