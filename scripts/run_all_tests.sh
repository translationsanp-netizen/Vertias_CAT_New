#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> [1/3] Executing Backend Pytest Suite (Unit, Security, Fidelity, Concurrency, Scale, E2E)..."
(cd backend && ./.venv/bin/pytest -v)

echo "==> [2/3] Executing Frontend TypeScript Strict Typecheck..."
npm run typecheck --prefix frontend

echo "==> [3/3] Starting Ephemeral Live FastAPI + SQLite Server for Unmocked Frontend E2E Tests..."
TMP_E2E_DIR="$(mktemp -d -t tmu-cat-ui-e2e-XXXXXX)"
cleanup() {
  if [ -n "${UVICORN_PID:-}" ] && kill -0 "$UVICORN_PID" 2>/dev/null; then
    kill "$UVICORN_PID" 2>/dev/null || true
    wait "$UVICORN_PID" 2>/dev/null || true
  fi
  rm -rf "$TMP_E2E_DIR"
}
trap cleanup EXIT

export TMU_CAT_DATABASE_URL="sqlite:///${TMP_E2E_DIR}/ui_e2e.sqlite3"
export TMU_CAT_STORAGE_ROOT="${TMP_E2E_DIR}/storage"

(
  cd backend
  ./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 18089 --log-level warning
) &
UVICORN_PID=$!

for _ in $(seq 1 40); do
  if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18089/api/v1/health')" 2>/dev/null; then
    break
  fi
  sleep 0.2
done

TMU_CAT_LIVE_API_ORIGIN="http://127.0.0.1:18089" npm test --prefix frontend

echo "==> ALL BACKEND + UNMOCKED LIVE FRONTEND E2E SUITES PASSED!"
