#!/usr/bin/env bash
# Stop the background instance started by scripts/start_bg.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$ROOT/data/server.pid"

if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    # run_dev.sh execs uvicorn, so the recorded pid is the server process itself.
    pkill -P "$PID" 2>/dev/null || true
    kill "$PID" 2>/dev/null || true
    sleep 1
    kill -9 "$PID" 2>/dev/null || true
    echo "[stop] 已停止 pid $PID"
  fi
  rm -f "$PID_FILE"
else
  echo "[stop] 未找到 data/server.pid，尝试停止本机 ${APP_PORT:-8000} 端口上的服务"
  pkill -f "uvicorn backend.app.main:app" 2>/dev/null && echo "[stop] 已停止 uvicorn" || echo "[stop] 没有运行中的服务"
fi
