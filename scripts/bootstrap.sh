#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> [1/3] Setting up Python virtual environment in backend/.venv..."
if [ ! -d "backend/.venv" ]; then
  python3 -m venv backend/.venv
fi
backend/.venv/bin/pip install --upgrade pip setuptools wheel
backend/.venv/bin/pip install -e "backend[dev]"

echo "==> [2/3] Running database schema migrations (Alembic upgrade head)..."
(cd backend && ./.venv/bin/alembic upgrade head)

echo "==> [3/3] Installing frontend dependencies..."
npm install --prefix frontend

echo "==> Bootstrap complete."
