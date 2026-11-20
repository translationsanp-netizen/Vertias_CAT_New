#!/usr/bin/env bash
# ==============================================================================
# Verify reversible Alembic schema migrations (base -> head -> base -> head)
# on an isolated ephemeral SQLite database without touching runtime or staging data.
#
# The chain is asserted against the *expected head revision* so a stale step name or a
# migration that silently stops short can never be reported as verified. The live
# PostgreSQL 16 equivalent (including the 0020/0021/0022/0023/0024/0025/0026/0027/0028/0029/0030/0031/0032/0033 downgrade guards) is
# `backend/tests/postgres/test_postgresql16_security_and_migrations.py`, which the
# "PostgreSQL 16 migration chain (0001 -> 0033_operations_scheduling)" CI step runs and
# `scripts/verify_pg16_migrations.py` re-checks from its JUnit report (that checker requires
# the 0020/0021/0022/0023/0024/0025/0026/0027/0028/0029/0030/0031/0032/0033 migration tests to be present, executed and passing).
# Head here is 0033_operations_scheduling (Phase 20 managed operations scheduling; 0033 adds four
# tables — operations_schedules, schedule_executions, scheduler_heartbeats, operations_schedule_events —
# and modifies none of the existing tables, columns, constraints or values).
# ==============================================================================
set -euo pipefail

EXPECTED_HEAD="${EXPECTED_HEAD:-0033_operations_scheduling}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_MIG_DIR="$(mktemp -d -t tmu-cat-mig-check-XXXXXX)"
cleanup() {
  rm -rf "$TMP_MIG_DIR"
}
trap cleanup EXIT

export TMU_CAT_DATABASE_URL="sqlite:///${TMP_MIG_DIR}/migration_verify.sqlite3"
export TMU_CAT_STORAGE_ROOT="${TMP_MIG_DIR}/artifacts"

cd "${ROOT_DIR}/backend"

current_rev() {
  ./.venv/bin/alembic current 2>/dev/null | grep -Eo '[0-9]{4}_[A-Za-z0-9_]+' | head -n 1
}

assert_head() {
  local stage="$1"
  local rev
  rev="$(current_rev)"
  if [ "${rev}" != "${EXPECTED_HEAD}" ]; then
    echo "ERROR: after ${stage} the database is at '${rev}', expected '${EXPECTED_HEAD}'." >&2
    exit 1
  fi
  echo "    ${stage}: revision ${rev} (expected head) OK"
}

echo "==> Expected head revision: ${EXPECTED_HEAD}"
echo "==> [1/3] Applying forward migrations (base -> ${EXPECTED_HEAD})..."
./.venv/bin/alembic upgrade head
./.venv/bin/alembic current
assert_head "upgrade base -> head"

echo "==> [2/3] Verifying clean rollback (${EXPECTED_HEAD} -> base)..."
./.venv/bin/alembic downgrade base
./.venv/bin/alembic current
if [ -n "$(current_rev)" ]; then
  echo "ERROR: downgrade base left revision '$(current_rev)' applied." >&2
  exit 1
fi
echo "    downgrade head -> base: no revision applied OK"

echo "==> [3/3] Re-applying forward migrations (base -> ${EXPECTED_HEAD})..."
./.venv/bin/alembic upgrade head
./.venv/bin/alembic current
assert_head "re-upgrade base -> head"

echo "==> Migration forward + rollback + re-upgrade verification PASSED (head=${EXPECTED_HEAD})."
