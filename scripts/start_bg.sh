#!/usr/bin/env bash
# Start the platform in the background (keeps running after the terminal closes).
# Log file: data/server.log   PID file: data/server.pid
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${APP_PORT:-8000}"
LOG_FILE="$ROOT/data/server.log"
PID_FILE="$ROOT/data/server.pid"
mkdir -p "$ROOT/data"

if curl -s -m 2 "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
  echo "[start] 服务已在运行：http://127.0.0.1:${PORT}/"
  exit 0
fi

nohup "$ROOT/scripts/run_dev.sh" >>"$LOG_FILE" 2>&1 &
echo $! >"$PID_FILE"

for _ in $(seq 1 30); do
  if curl -s -m 2 "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    echo "[start] 已启动：http://127.0.0.1:${PORT}/ （pid $(cat "$PID_FILE")，日志 data/server.log）"
    exit 0
  fi
  sleep 1
done

echo "[start] 启动超时，请查看日志：data/server.log" >&2
tail -n 20 "$LOG_FILE" >&2 || true
exit 1
