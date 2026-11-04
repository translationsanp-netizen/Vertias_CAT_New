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

E2E_DEMO_PW="RunAllLiveE2e!2026"
export TMU_CAT_DATABASE_URL="sqlite:///${TMP_E2E_DIR}/ui_e2e.sqlite3"
export TMU_CAT_STORAGE_ROOT="${TMP_E2E_DIR}/storage"
export TMU_CAT_REQUIRE_AUTHENTICATED_SESSION="true"
export TMU_CAT_ALLOW_DEV_ACTOR_HEADER="false"
export TMU_CAT_DEFAULT_DEMO_PASSWORD="${E2E_DEMO_PW}"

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

TMU_CAT_LIVE_API_ORIGIN="http://127.0.0.1:18089" \
TMU_CAT_E2E_PASSWORD="${E2E_DEMO_PW}" \
TMU_CAT_E2E_TRANSLATOR_EMAIL="translator@tmu.local" \
TMU_CAT_E2E_REVIEWER_EMAIL="reviewer@tmu.local" \
TMU_CAT_E2E_PM_EMAIL="pm@tmu.local" \
TMU_CAT_E2E_CLIENT_EMAIL="client@tmu.local" \
TMU_CAT_E2E_ADMIN_EMAIL="admin@tmu.local" \
npm test --prefix frontend

echo "==> ALL BACKEND + UNMOCKED LIVE FRONTEND E2E SUITES PASSED!"
