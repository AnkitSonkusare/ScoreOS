#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

HOST="${SCOREOS_HOST:-127.0.0.1}"
PORT="${SCOREOS_PORT:-8000}"

echo "Starting ScoreOS at http://${HOST}:${PORT}"
exec "$REPO_ROOT/backend/.venv/bin/uvicorn" app.main:app --app-dir backend --host "$HOST" --port "$PORT"
