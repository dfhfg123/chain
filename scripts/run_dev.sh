#!/usr/bin/env bash
# Start the FastAPI backend (which also serves the built React frontend).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -x ".venv/bin/python" ]; then
  echo "Python virtual environment not found. Run scripts/setup.sh first." >&2
  exit 1
fi

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export APP_DATA_DIR="${APP_DATA_DIR:-$ROOT/data}"
mkdir -p "$APP_DATA_DIR"

if [ ! -f "frontend/dist/index.html" ]; then
  echo "[run] frontend build not found, building..."
  (cd frontend && npm install && npm run build)
fi

HOST="${APP_HOST:-127.0.0.1}"
PORT="${APP_PORT:-8000}"

echo "[run] data dir : $APP_DATA_DIR"
echo "[run] open UI  : http://${HOST}:${PORT}/"
echo "[run] API docs : http://${HOST}:${PORT}/docs"
exec .venv/bin/python -m uvicorn backend.app.main:app --host "$HOST" --port "$PORT"
