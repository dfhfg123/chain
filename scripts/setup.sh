#!/usr/bin/env bash
# One-shot environment setup: Python venv + backend deps + frontend build.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"

if [ ! -d ".venv" ]; then
  echo "[setup] creating Python virtual environment (.venv)"
  "$PYTHON_BIN" -m venv .venv
fi

echo "[setup] installing Python dependencies"
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r backend/requirements.txt

if [ ! -d "frontend/node_modules" ]; then
  echo "[setup] installing frontend dependencies"
  (cd frontend && npm install)
fi

echo "[setup] building frontend"
(cd frontend && npm run build)

mkdir -p data
echo "[setup] done. Start the platform with: scripts/run_dev.sh"
