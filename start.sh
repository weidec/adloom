#!/usr/bin/env sh
set -eu

cd "$(dirname "$0")"
PORT="${1:-${ADLOOM_PORT:-8787}}"

if [ -n "${ADLOOM_PYTHON:-}" ]; then
  PYTHON_BIN="$ADLOOM_PYTHON"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON_BIN=python3
elif command -v python >/dev/null 2>&1; then
  PYTHON_BIN=python
else
  echo "[AdLoom] Python 3.10+ was not found. Install Python, then run: python3 server.py --port 8787" >&2
  exit 1
fi

exec "$PYTHON_BIN" server.py --port "$PORT" --open
