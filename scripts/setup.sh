#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "==> ScoreOS Local Setup"

PY_BIN=""
for cand in python3.12 python3.13 python3.11 python3; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
      PY_BIN="$(command -v "$cand")"
      break
    fi
  fi
done
if [ -z "$PY_BIN" ]; then
  echo "Error: Python 3.11+ (3.12 or 3.13 recommended) is required." >&2
  exit 1
fi
echo "    Using Python: $("$PY_BIN" --version)"

command -v node >/dev/null 2>&1 || { echo "Error: Node.js 22.22+ (or 24 LTS) is required." >&2; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "Error: npm is required." >&2; exit 1; }
if ! node -e 'const [maj,min,pat]=process.versions.node.split(".").map(Number); process.exit((maj>=24 || (maj===22 && (min>22 || (min===22 && pat>=2)))) ? 0 : 1)'; then
  echo "Error: Node.js v$(node -p process.versions.node) is too old. Install Node.js 22.22.2+ or 24 LTS." >&2
  exit 1
fi
echo "    Using Node.js: v$(node -p process.versions.node)"

if [ ! -x "$REPO_ROOT/backend/.venv/bin/python" ]; then
  echo "==> Creating Python virtual environment..."
  if ! "$PY_BIN" -m venv "$REPO_ROOT/backend/.venv"; then
    echo "Error: Failed to create venv. On Debian/Ubuntu run: sudo apt install python3-venv" >&2
    exit 1
  fi
fi

echo "==> Installing backend dependencies..."
"$REPO_ROOT/backend/.venv/bin/python" -m pip install --upgrade pip --quiet
"$REPO_ROOT/backend/.venv/bin/python" -m pip install --prefer-binary -r "$REPO_ROOT/backend/requirements.txt"

if [ "${WITH_OFFLINE_EMBEDDINGS:-0}" = "1" ]; then
  echo "==> Installing optional offline embeddings (fastembed)..."
  "$REPO_ROOT/backend/.venv/bin/python" -m pip install --prefer-binary "fastembed>=0.6.0"
fi

echo "==> Installing frontend dependencies & building..."
if [ -f "$REPO_ROOT/frontend/package-lock.json" ]; then
  npm --prefix "$REPO_ROOT/frontend" ci --no-audit --no-fund || npm --prefix "$REPO_ROOT/frontend" install --no-audit --no-fund
else
  npm --prefix "$REPO_ROOT/frontend" install --no-audit --no-fund
fi
npm --prefix "$REPO_ROOT/frontend" run build

if [ ! -f "$REPO_ROOT/.env" ] && [ -f "$REPO_ROOT/.env.example" ]; then
  cp "$REPO_ROOT/.env.example" "$REPO_ROOT/.env"
  echo "==> Created .env from .env.example"
fi

echo ""
echo "Setup complete! Start ScoreOS with: ./scripts/start.sh"
