#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ -n "${TMU_CAT_STORAGE_ROOT:-}" ]; then
  mkdir -p "${TMU_CAT_STORAGE_ROOT}"
fi

cd "${ROOT_DIR}/backend"

echo "==> Running Alembic database migrations..."
alembic upgrade head

echo "==> Starting TMU CAT Studio on 0.0.0.0:${PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
