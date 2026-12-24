#!/usr/bin/env bash
# Run automated backend tests in an isolated temporary data directory.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -x ".venv/bin/python" ]; then
  echo "Python virtual environment not found. Run scripts/setup.sh first." >&2
  exit 1
fi

PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" .venv/bin/python -m pytest backend/tests "$@"
