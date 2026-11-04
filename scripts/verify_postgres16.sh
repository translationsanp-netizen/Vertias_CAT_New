#!/usr/bin/env bash
# ==============================================================================
# Verify VeritasCAT / TMU CAT Platform on live PostgreSQL 16:
#   - Alembic reversible migrations (0001 -> 0008 -> base -> 0008)
#   - PostgreSQL 16 CHECK & Foreign-Key constraints (including platform_admin)
#   - P0-A RBAC matrix, correlated EXISTS assignment-isolation queries,
#     cross-tenant FK/notification scoping, FOR UPDATE locking, and
#     review-action approval watermark invalidation + delivery immutability.
#
# Connection modes:
#   1. External PostgreSQL 16 (e.g., CI `postgres:16-alpine` service container):
#        TMU_CAT_TEST_POSTGRES_URL="postgresql://postgres:postgres@127.0.0.1:5432/postgres" \
#          ./scripts/verify_postgres16.sh
#   2. Local embedded PostgreSQL 16 (`pgserver` in backend/.venv):
#        ./scripts/verify_postgres16.sh
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}/backend"

echo "==> Inspecting PostgreSQL 16 test runtime..."
./.venv/bin/python - <<'PY'
import os
import tempfile
from pathlib import Path
import psycopg

ext = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
if ext:
    libpq = ext.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(libpq) as conn, conn.cursor() as cur:
        cur.execute("SELECT version()")
        ver = cur.fetchone()[0]
        cur.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm'")
        has_trgm = cur.fetchone() is not None
        print(f"Connected to external PostgreSQL: {ver} (pg_trgm available={has_trgm})")
else:
    import pgserver
    tmp = Path(tempfile.mkdtemp(prefix="tmu-pg16-probe-"))
    srv = pgserver.get_server(str(tmp / "pgdata"))
    try:
        uri = srv.get_uri().replace("postgresql+psycopg://", "postgresql://")
        with psycopg.connect(uri) as conn, conn.cursor() as cur:
            cur.execute("SELECT version()")
            ver = cur.fetchone()[0]
            cur.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm'")
            has_trgm = cur.fetchone() is not None
            print(f"Booted embedded pgserver PostgreSQL: {ver} (pg_trgm available={has_trgm})")
    finally:
        srv.cleanup()
PY

echo "==> Executing live PostgreSQL 16 migration, constraint, RBAC, isolation, and governance suite..."
./.venv/bin/pytest tests/postgres/test_postgresql16_security_and_migrations.py -v

echo "==> PostgreSQL 16 verification PASSED."
