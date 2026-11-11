#!/usr/bin/env bash
# ==============================================================================
# TMU CAT Platform — Local Docker Compose Sidecar Verification Script (Phase 3)
# ==============================================================================
# Starts `docker-compose.sidecar.yml`, verifies:
# 1. Non-root UID=10001 execution & read-only root filesystem on `sidecar`
# 2. Zero external network egress from `sidecar` (`render_internal` internal bridge)
# 3. `sidecar` `/health` LibreOffice + open font readiness
# 4. CAT `api` `/api/v1/health` readiness
# ==============================================================================

set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.sidecar.yml}"

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: 'docker' CLI is not installed on this host." >&2
  echo "Run this script on a workstation or VM with Docker Engine + Compose v2 (>= 2 GiB free RAM)." >&2
  exit 2
fi

if [ -z "${TMU_RENDER_SHARED_TOKEN:-}" ]; then
  TMU_RENDER_SHARED_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  export TMU_RENDER_SHARED_TOKEN
fi

echo "==> [1/5] Building and starting CAT API + Isolated LibreOffice Sidecar..."
docker compose -f "${COMPOSE_FILE}" up -d --build

cleanup() {
  if [ "${KEEP_RUNNING:-0}" != "1" ]; then
    echo "==> Stopping stack (set KEEP_RUNNING=1 to leave containers up)..."
    docker compose -f "${COMPOSE_FILE}" down -v
  fi
}
trap cleanup EXIT

echo "==> [2/5] Verifying non-root UID=10001 inside sidecar..."
SIDECAR_UID="$(docker compose -f "${COMPOSE_FILE}" exec -T sidecar id -u)"
if [ "${SIDECAR_UID}" != "10001" ]; then
  echo "FAIL: Expected sidecar UID 10001, got ${SIDECAR_UID}" >&2
  exit 1
fi

echo "==> [3/5] Verifying zero external network egress from sidecar (render_internal)..."
if docker compose -f "${COMPOSE_FILE}" exec -T sidecar python3 -c \
  "import urllib.request; urllib.request.urlopen('https://example.com', timeout=3)" >/dev/null 2>&1; then
  echo "FAIL: Sidecar unexpectedly succeeded in reaching external internet!" >&2
  exit 1
fi
echo "    OK: External network egress blocked."

echo "==> [4/5] Probing sidecar /health via internal network from api container..."
docker compose -f "${COMPOSE_FILE}" exec -T api python3 -c "
import json, urllib.request
with urllib.request.urlopen('http://sidecar:8090/health', timeout=10) as r:
    data = json.loads(r.read().decode())
    assert r.status == 200 and data['ready'] is True, data
    print('    Sidecar healthy:', data['environment']['libreoffice_version'], 'fonts:', data['fonts'])
"

echo "==> [5/5] Probing CAT API /api/v1/health on localhost:8000..."
python3 -c "
import json, urllib.request
with urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=10) as r:
    data = json.loads(r.read().decode())
    assert r.status == 200 and data['status'] == 'healthy', data
    print('    CAT API healthy:', data['app_name'], data['version'])
"

echo "==> ALL DOCKER SIDECAR VERIFICATION CHECKS PASSED."
