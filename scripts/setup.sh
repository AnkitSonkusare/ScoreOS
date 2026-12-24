#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "==> ScoreOS Local Setup"

command -v python3 >/dev/null 2>&1 || { echo "Error: python3 (3.11+) is required." >&2; exit 1; }
command -v node >/dev/null 2>&1 || { echo "Error: node (22.22+ or 24+) is required." >&2; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "Error: npm is required." >&2; exit 1; }

if [ ! -x "$REPO_ROOT/backend/.venv/bin/python" ]; then
  echo "==> Creating Python virtual environment..."
  python3 -m venv "$REPO_ROOT/backend/.venv"
fi

echo "==> Installing backend dependencies..."
"$REPO_ROOT/backend/.venv/bin/python" -m pip install --upgrade pip --quiet
"$REPO_ROOT/backend/.venv/bin/python" -m pip install -r "$REPO_ROOT/backend/requirements.txt"

if [ "${WITH_OFFLINE_EMBEDDINGS:-0}" = "1" ]; then
  echo "==> Installing optional offline embeddings (fastembed)..."
  "$REPO_ROOT/backend/.venv/bin/python" -m pip install "fastembed>=0.6.0"
fi

echo "==> Installing frontend dependencies & building..."
npm --prefix "$REPO_ROOT/frontend" install
npm --prefix "$REPO_ROOT/frontend" run build

if [ ! -f "$REPO_ROOT/.env" ] && [ -f "$REPO_ROOT/.env.example" ]; then
  cp "$REPO_ROOT/.env.example" "$REPO_ROOT/.env"
  echo "==> Created .env from .env.example"
fi

echo ""
echo "Setup complete! Start ScoreOS with: ./scripts/start.sh"
