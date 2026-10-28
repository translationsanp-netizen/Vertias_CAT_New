#!/usr/bin/env bash
# ==============================================================================
# Verify reversible Alembic schema migrations (0001 -> 0002 -> 0003 -> base -> head)
# on an isolated ephemeral SQLite database without touching runtime or staging data.
# ==============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_MIG_DIR="$(mktemp -d -t tmu-cat-mig-check-XXXXXX)"
cleanup() {
  rm -rf "$TMP_MIG_DIR"
}
trap cleanup EXIT

export TMU_CAT_DATABASE_URL="sqlite:///${TMP_MIG_DIR}/migration_verify.sqlite3"
export TMU_CAT_STORAGE_ROOT="${TMP_MIG_DIR}/artifacts"

cd "${ROOT_DIR}/backend"

echo "==> [1/3] Applying forward migrations (base -> head)..."
./.venv/bin/alembic upgrade head
./.venv/bin/alembic current

echo "==> [2/3] Verifying clean rollback (head -> base)..."
./.venv/bin/alembic downgrade base
./.venv/bin/alembic current

echo "==> [3/3] Re-applying forward migrations (base -> head)..."
./.venv/bin/alembic upgrade head
./.venv/bin/alembic current

echo "==> Migration forward + rollback + re-upgrade verification PASSED."
