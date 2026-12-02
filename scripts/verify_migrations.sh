#!/usr/bin/env bash
# ==============================================================================
# Verify reversible Alembic schema migrations (base -> head -> base -> head)
# on an isolated ephemeral SQLite database without touching runtime or staging data.
#
# The chain is asserted against the *expected head revision* so a stale step name or a
# migration that silently stops short can never be reported as verified. The live
# PostgreSQL 16 equivalent (including the 0020/0021/0022/0023/0024/0025/0026/0027/0028/0029/0030/0031/0032/0033/0034 downgrade guards) is
# `backend/tests/postgres/test_postgresql16_security_and_migrations.py`, which the
# "PostgreSQL 16 migration chain (0001 -> current head)" CI step runs and
# `scripts/verify_pg16_migrations.py` re-checks from its JUnit report (that checker requires
# the 0020/0021/0022/0023/0024/0025/0026/0027/0028/0029/0030/0031/0032/0033/0034/0035 migration tests to be present, executed and passing).
# The head is resolved at run time (see EXPECTED_HEAD below), so this file never names a revision that a later
# phase has to update. Phase 25 (0039_api_platform) adds six additive tables: api_credentials,
# api_rate_limit_buckets, api_idempotency_records, webhook_endpoints, webhook_deliveries and
# webhook_delivery_attempts, with fail-closed downgrade guards on live credentials and non-terminal deliveries.
# The chain below it is Phase 21 (0034 added ten
# tables — quality_frameworks, quality_framework_versions, quality_scoring_profiles,
# quality_scoring_profile_versions, quality_evaluations, quality_findings, quality_evaluation_events,
# quality_adjudications, quality_calibration_exercises, quality_calibration_submissions — plus one
# nullable projects.quality_settings_json column. 0035 is the review correction: it adds no table, it
# canonicalises the adjudication pair, gives a genuine merged outcome a home, and widens one CHECK).
# 0036 adds one table (report_snapshots) for reproducible reports; Phase 22 needs no other schema.
# None of these migrations modifies an existing row, so forward + rollback + re-upgrade stays data-neutral
# while no report snapshot exists (0036's downgrade fails closed once one does).
# ==============================================================================
set -euo pipefail

# Resolve the expected head from the migration scripts, never from a literal in this file.
#
# A hardcoded head is a guaranteed future failure: the Phase 24 review found this line still naming
# `0037_report_subscriptions` after 0038 had been added, so the step would have failed on the first runner that
# executed it — and the fix at the time was to change the literal to `0038`, which only resets the same trap for
# Phase 25. Resolving it from `alembic heads` means the assertion still has teeth (the chain must reach *the* head,
# and exactly one head must exist) without any literal that can drift.
if [ -z "${EXPECTED_HEAD:-}" ]; then
  EXPECTED_HEAD="$(cd "$(dirname "${BASH_SOURCE[0]}")/../backend" && ./.venv/bin/alembic heads 2>/dev/null \
    | grep -Eo '[0-9]{4}_[A-Za-z0-9_]+' | head -n 1 || true)"
fi
if [ -z "${EXPECTED_HEAD:-}" ]; then
  echo "ERROR: could not resolve the head revision from 'alembic heads'; refusing to report verification." >&2
  exit 1
fi
HEAD_COUNT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../backend" && ./.venv/bin/alembic heads 2>/dev/null \
  | grep -cEo '[0-9]{4}_[A-Za-z0-9_]+' || true)"
if [ "${HEAD_COUNT}" != "1" ]; then
  echo "ERROR: expected exactly one head revision, found ${HEAD_COUNT}. The migration chain is branched." >&2
  exit 1
fi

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
