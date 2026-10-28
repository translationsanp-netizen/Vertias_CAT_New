# TMU CAT Studio — Phase 12 Pre-Deployment Audit, Operator Provisioning Checklist & Readiness Report

## 1. Release Verification & Pre-Deployment Audit Summary (Step A)

- **Verified Merged `main` Commit (PR #5):** `356eff887d7dcabc29062cd47e21614836274250` (merging `cfe2258d47f5097ae7805525dce5d29dacb6c63a` at `2026-10-28T12:39:56Z`).
- **Clean Checkout Test Suite on `356eff887d7dcabc29062cd47e21614836274250`:** Passed `bootstrap.sh`, `npm run build --prefix frontend`, Cloudflare Worker `tsc`, `verify_migrations.sh` (SQLite), `pytest` (`39 passed`), and live unmocked `vitest` E2E (`5 passed`).
- **Docker Engine Availability in Sandbox:** No `docker` / `podman` / `buildah` daemon is installed inside the Arena sandbox (`/usr/local/bin` verified). We audited `Dockerfile` and `scripts/render_start.sh` line-by-line, built the non-editable Python wheel (`pip wheel --no-deps ./backend` → `tmu_cat_backend-1.0.0-py3-none-any.whl`), staged an exact `/app` container directory layout, and verified `render_start.sh` + SPA serving + 11-gate HTTP smoke execution against it. Real `docker build` execution must still run in CI or on your container host during Step C.

### Pre-Deployment Issues Discovered in Step A.5 & Remediated on Branch `arena/f098b267-vertias-cat-new`

1. **`[CRITICAL BLOCKER]` PostgreSQL `alembic_version.version_num VARCHAR(32)` Truncation on Revision `0003`:**
   - **Cause:** Alembic initializes `alembic_version.version_num` as `VARCHAR(32)`. Revision ID `0003_enterprise_workflow_and_collaboration` is **42 characters**. SQLite ignores `VARCHAR(32)` length bounds, masking the issue locally, whereas PostgreSQL aborts `alembic upgrade head` with `StringDataRightTruncation: value too long for type character varying(32)`.
   - **Fix:** Added `ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)` for PostgreSQL in `0001_initial_cat_schema.py` and `0003_enterprise_workflow_and_collaboration.py`, plus offline PostgreSQL DDL regression test `test_postgresql_alembic_sql_widens_version_num_and_enables_pg_trgm`.
2. **`[HIGH]` Cloudflare Worker Upstream `Host` Header Forwarding (`cloudflare/worker/src/index.ts`):**
   - **Cause:** Cloning `new Headers(request.headers)` forwarded the incoming Worker `Host` header to `BACKEND_ORIGIN_URL`, causing SNI/vhost reverse proxies (Render, Cloud Run, Fly.io, Cloudflare-fronted origins) to return `421 Misdirected Request`, `Error 1003`, or `404`.
   - **Fix:** Stripped `host`, `connection`, `keep-alive`, and `transfer-encoding` before `fetch(targetUrl)` while preserving `X-Forwarded-Host` and `X-Forwarded-Proto`.
3. **`[HIGH]` Cloudflare R2 `Python-urllib` Bot Block & S3 Error Diagnostics (`backend/app/storage/artifacts.py`):**
   - **Cause:** `urllib.request.Request` defaulted to `User-Agent: Python-urllib/3.11`, which Cloudflare Bot Integrity Check / WAF rules frequently reject with HTTP `403` (`Error 1010`).
   - **Fix:** Added explicit `User-Agent: tmu-cat-studio-r2/1.0` and safe S3 `<Code>` diagnostic extraction (`SignatureDoesNotMatch`, `NoSuchBucket`, `AccessDenied`) without exposing credentials.
4. **`[HIGH]` Cold Container `/api/v1/health` Latency With `TMU_CAT_STORAGE_BACKEND=r2` (`backend/app/main.py`):**
   - **Cause:** `GET /api/v1/health` iterated up to 100 `Artifact` rows calling `is_artifact_present()`, which on a cold R2-backed container replica triggers up to 100 sequential HTTPS `HEAD` requests per orchestrator probe.
   - **Fix:** Scoped `/api/v1/health` to fast SQL connectivity + `COUNT(*)` checks on R2 backends while keeping deep per-object R2 `GET`/`HEAD` + SHA-256 verification in `GET /api/v1/admin/diagnostics`.
5. **`[MEDIUM]` Non-Editable Docker Wheel `REPO_ROOT` Resolution & `render.yaml` Security Variables:**
   - **Cause:** Non-editable `pip install ./backend` places `app` under `site-packages`, breaking `Path(__file__).resolve().parents[2]` if started outside `/app/backend`; `render.yaml` also lacked the Phase 11 required staging/production security variables.
   - **Fix:** Added `TMU_CAT_APP_ROOT=/app` fallback in `backend/app/config.py` + `Dockerfile`, updated `render.yaml` with generated security secrets and `TMU_CAT_CORS_ORIGINS`, and expanded `scripts/smoke_test_staging.py` to test logout revocation, synthetic translator RBAC (`403`), account deactivation, untrusted CORS origin rejection, invalid `.docx` error payloads (`400 EXTENSION_SIGNATURE_MISMATCH`), and post-export `/api/v1/admin/diagnostics` SHA-256 verification.

> **Action Before Cloud Deployment:** Review and merge the Phase 12 pre-deployment patch PR from `arena/f098b267-vertias-cat-new` into `main` so your staging deployment includes the PostgreSQL `alembic_version VARCHAR(128)` and Worker/R2 fixes.

---

## 2. Exact Staging Infrastructure & Secret-Manager Checklist (Step B)

Keep all staging resources **100% isolated** from TMU production and legacy VeritasCAT. Never paste secrets into chat or commit `.env.staging` / `cloudflare/wrangler.toml` to Git.

### A. External Account Resources Required

| Layer | Service | Recommended Staging Resource Name | Required Capability |
| :--- | :--- | :--- | :--- |
| **1. Relational DB** | Managed PostgreSQL 15+ (Neon / Supabase / RDS / Cloud SQL / Render PG) | Database: `tmu_cat_staging`<br>Role: `tmu_cat_staging_app` | TLS (`sslmode=require`) + permission to run `CREATE EXTENSION IF NOT EXISTS pg_trgm;` |
| **2. Object Storage** | Cloudflare R2 | Bucket: `tmu-cat-staging-artifacts` | Scoped R2 S3 API Token (**Object Read & Write** on `tmu-cat-staging-artifacts` only) |
| **3. Python Container** | Render Docker Web Service / Cloud Run / Fly.io / Cloudflare Containers | Service: `tmu-cat-backend-staging` | Builds root `Dockerfile`; exposes `$PORT` (`8000`); health check path `/api/v1/health` |
| **4. Edge Gateway + SPA** | Cloudflare Workers + Static Assets | Worker: `tmu-cat-studio-staging` | Serves `frontend/dist` with SPA fallback + proxies `/api/*` to `BACKEND_ORIGIN_URL` |

### B. Secret-Manager & Configuration Variables

#### Python Container Service (`tmu-cat-backend-staging`)

| Variable | Kind | Staging Value / Generation Rule |
| :--- | :--- | :--- |
| `TMU_CAT_APP_NAME` | Plain config | `TMU CAT Studio (Staging)` |
| `TMU_CAT_ENVIRONMENT` | Plain config | `staging` |
| `TMU_CAT_REQUIRE_AUTHENTICATED_SESSION` | Plain config | `true` |
| `TMU_CAT_ALLOW_DEV_ACTOR_HEADER` | Plain config | `false` |
| `TMU_CAT_CORS_ORIGINS` | Plain config | Exact Worker URL, e.g. `https://tmu-cat-studio-staging.<SUBDOMAIN>.workers.dev` (never `*`) |
| `TMU_CAT_STORAGE_BACKEND` | Plain config | `r2` |
| `TMU_CAT_STORAGE_ROOT` | Plain config | `/tmp/tmu_cat_r2_cache` |
| `TMU_CAT_PERSIST_ARTIFACTS_IN_DB` | Plain config | `false` |
| `TMU_CAT_R2_ENDPOINT_URL` | Plain config | `https://<CLOUDFLARE_ACCOUNT_ID>.r2.cloudflarestorage.com` |
| `TMU_CAT_R2_BUCKET_NAME` | Plain config | `tmu-cat-staging-artifacts` |
| `TMU_CAT_R2_REGION` | Plain config | `auto` |
| `TMU_CAT_R2_KEY_PREFIX` | Plain config | `staging/` |
| `TMU_CAT_DATABASE_URL` | **Secret** | `postgresql+psycopg://<USER>:<PASS>@<PG_HOST>:5432/tmu_cat_staging?sslmode=require` |
| `TMU_CAT_SESSION_SECRET` | **Secret** | 64-hex random string: `python3 -c "import secrets; print(secrets.token_hex(32))"` |
| `TMU_CAT_DEFAULT_DEMO_PASSWORD` | **Secret** | >= 16-char random bootstrap password (never `TmuCat!2026`): `python3 -c "import secrets; print(secrets.token_urlsafe(24))"` |
| `TMU_CAT_ORIGIN_SHARED_TOKEN` | **Secret** | 64-hex random string shared with Worker `ORIGIN_SHARED_TOKEN` |
| `TMU_CAT_R2_ACCESS_KEY_ID` | **Secret** | Cloudflare R2 Token Access Key ID |
| `TMU_CAT_R2_SECRET_ACCESS_KEY` | **Secret** | Cloudflare R2 Token Secret Access Key |

#### Cloudflare Worker (`tmu-cat-studio-staging`)

| Variable / Secret | Where Configured | Value |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `cloudflare/wrangler.toml` `[env.staging]` | `"staging"` |
| `MAX_UPLOAD_BYTES` | `cloudflare/wrangler.toml` `[env.staging]` | `"26214400"` |
| `BACKEND_ORIGIN_URL` | `cloudflare/wrangler.toml` `[env.staging]` | HTTPS URL of `tmu-cat-backend-staging` (no trailing slash) |
| `ORIGIN_SHARED_TOKEN` | `wrangler secret put ORIGIN_SHARED_TOKEN --env staging` | Exact value matching `TMU_CAT_ORIGIN_SHARED_TOKEN` on Python container |

---

## 3. Exact Operator Deployment & Live Verification Sequence (Steps C, D & E)

### Step C.1 — Provision R2 Bucket & Scoped Token (Cloudflare Dashboard)
1. Open **Cloudflare Dashboard → R2 Object Storage → Create bucket** → name `tmu-cat-staging-artifacts`.
2. Open **R2 → Manage R2 API Tokens → Create API token**:
   - Permissions: **Object Read & Write**
   - Specify bucket(s): **Apply to specific buckets only → `tmu-cat-staging-artifacts`**
   - Copy `Access Key ID`, `Secret Access Key`, and S3 endpoint `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` directly into your container secret manager.

### Step C.2 — Provision Staging PostgreSQL & Apply Migrations
```bash
# Verify Docker image builds cleanly on your operator workstation / CI runner:
docker build -t tmu-cat-studio:staging .

# Apply non-destructive forward migrations to isolated staging PostgreSQL:
cd backend
TMU_CAT_DATABASE_URL="postgresql+psycopg://<USER>:<PASS>@<PG_HOST>:5432/tmu_cat_staging?sslmode=require" \
  ./.venv/bin/alembic upgrade head

TMU_CAT_DATABASE_URL="postgresql+psycopg://<USER>:<PASS>@<PG_HOST>:5432/tmu_cat_staging?sslmode=require" \
  ./.venv/bin/alembic current
# Expected output: 0003_enterprise_workflow_and_collaboration (head)
```

### Step C.3 — Deploy Python Container & Cloudflare Worker Gateway
1. Deploy root `Dockerfile` to your container host with the 18 environment/secret entries in Section 2.B (`render_start.sh` also runs `alembic upgrade head` idempotently before starting `uvicorn`).
2. Verify container liveness directly: `curl -fsS https://<BACKEND_ORIGIN_HOST>/api/v1/health` → `"status": "healthy"`, `"database_dialect": "postgresql"`, `"storage_backend": "r2"`.
3. Deploy the Cloudflare Worker + compiled React SPA:
   ```bash
   cp cloudflare/wrangler.toml.example cloudflare/wrangler.toml
   # Edit cloudflare/wrangler.toml (git-ignored) and set BACKEND_ORIGIN_URL under [env.staging]
   npm install --prefix cloudflare/worker
   (cd cloudflare/worker && npx wrangler secret put ORIGIN_SHARED_TOKEN --config ../wrangler.toml --env staging)
   npm run deploy:staging --prefix cloudflare/worker
   ```

### Step D — Execute Live 11-Gate Staging Smoke Verification (PostgreSQL + Real R2 + Auth)
```bash
# 1. Run all 11 end-to-end gates through the public Cloudflare Worker URL using synthetic data only:
TMU_CAT_SMOKE_PASSWORD="<INITIAL_ADMIN_BOOTSTRAP_PASSWORD>" \
  ./backend/.venv/bin/python scripts/smoke_test_staging.py \
  --base-url "https://<YOUR_CLOUDFLARE_WORKER_STAGING_URL>" \
  --expect-postgres \
  --expect-r2 \
  --expect-auth-required

# 2. Verify direct origin bypass protection on the Python container URL (without X-TMU-Origin-Token -> HTTP 403):
curl -i "https://<BACKEND_ORIGIN_HOST>/api/v1/projects"

# 3. Verify persistence across container restart:
#    Re-run with --keep-synthetic-data, restart/redeploy the Python container (wiping /tmp/tmu_cat_r2_cache),
#    then open Document Preview and export the synthetic Dari .docx in the browser UI before deleting the synthetic project.
```

### Step E — Human Microsoft Word Desktop Visual Fidelity Review
1. Exported Dari (`fa-AF`) and Pashto (`ps-AF`) review deliverables can be generated locally (`./backend/.venv/bin/python scripts/generate_word_fidelity_samples.py`) **and** must also be exported directly from the live staging UI.
2. Open both `.docx` files in **Microsoft Word desktop (Windows or macOS)** and complete every row of `docs/word-desktop-fidelity-review-protocol.md` before signing off Phase 12.
