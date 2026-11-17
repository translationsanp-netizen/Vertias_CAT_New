# PostgreSQL 16 Verification and CI Guide (P0-A §6)

This document describes how VeritasCAT (`TMU CAT Platform`) verifies relational schema migrations (`0001`–`0025`, head `0025_xliff21_format`), native PostgreSQL constraints, transaction/locking behavior, P0-A RBAC authorization queries, project/document assignment isolation, cross-tenant FK validation, and delivery immutability against **PostgreSQL 16**, while keeping the fast SQLite regression suite intact.

---

## 1. Dual-Engine Test Architecture

| Suite | Location | Engine | What It Exercises |
| --- | --- | --- | --- |
| Default Unit / Integration / Security / Fidelity / E2E Suite | `backend/tests/{unit,security,integration,fidelity,concurrency,performance,e2e}` | SQLite (`sqlite3` with `PRAGMA foreign_keys=ON`) | All 79 unit, DOCX round-trip fidelity, SRX/BCP-47, QA, concurrency, P0-A RBAC/isolation/governance, and full lifecycle tests |
| Live PostgreSQL 16 Suite | `backend/tests/postgres/test_postgresql16_security_and_migrations.py` | **PostgreSQL 16** (`postgresql+psycopg` via `psycopg 3.x`) | Real PostgreSQL 16 DDL (`0001..0025`, head `0025_xliff21_format`: `upgrade head` -> `downgrade base` -> `upgrade head`), the per-revision constraint/downgrade-guard cases for `0020`–`0025` (SDLXLIFF, XLIFF 2.0, memoQ MQXLIFF, Phrase MXLIFF, Wordfast TXLF, OASIS XLIFF 2.1), native `CHECK` (`ck_users_role` including `platform_admin`) & `FOREIGN KEY` constraints, correlated `EXISTS` assignment-isolation subqueries, `SELECT ... FOR UPDATE` row locking & rollback recovery, cross-tenant FK & notification isolation, and `review-action` approval watermark invalidation + delivery immutability |

---

## 2. Running Locally

Run the standalone PostgreSQL 16 verification script (automatically uses `TMU_CAT_TEST_POSTGRES_URL` when set, or boots an ephemeral local PostgreSQL 16 server in `/tmp` via `pgserver`):

```bash
./scripts/verify_postgres16.sh
```

Or run the entire backend suite (SQLite + PostgreSQL 16 together):

```bash
cd backend
./.venv/bin/pytest -v
```

### Running Against an External Docker `postgres:16` Instance (With `pg_trgm` Contrib)

Embedded `pgserver` ships a minimal PostgreSQL 16.2 server binary without contrib extension `.control` files (`pg_trgm` is unavailable there, so migration `0001`, `db/session.py`, and `tm_service.py` automatically verify `pg_available_extensions` / `pg_extension` and fall back cleanly without aborting PostgreSQL transactions). To exercise the native `pg_trgm` GIN index path in addition to core PostgreSQL 16:

```bash
docker run --rm -d --name tmu-cat-pg16 \
  -e POSTGRES_PASSWORD=postgres \
  -p 55432:5432 \
  postgres:16-alpine

TMU_CAT_TEST_POSTGRES_URL="postgresql://postgres:postgres@127.0.0.1:55432/postgres" \
  ./scripts/verify_postgres16.sh
```

---

## 3. GitHub Actions CI Workflow Template

A ready-to-enable GitHub Actions workflow using the official `postgres:16-alpine` service container (with `pg_trgm` enabled) alongside the SQLite backend suite and frontend Vitest + TypeScript build is provided in [`docs/ci/postgresql16-ci.yml`](./ci/postgresql16-ci.yml). Copy it to `.github/workflows/postgresql16-ci.yml` with a repository admin token that holds the `workflows` permission scope.
