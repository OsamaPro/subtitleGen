#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/backend/.venv/bin/python"
[[ -x "$PY" ]] || PY="python3"

(cd "$ROOT/backend" && "$PY" run.py --port 8765 --parent-pid "$$") &
ENG_PID=$!
trap 'kill "$ENG_PID" 2>/dev/null || true' EXIT

cd "$ROOT/frontend"
npm run dev
