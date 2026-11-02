# TMU CAT Studio — Vercel Staging Deployment Preparation & Architecture Verification

> **Scope & Safety Status:** Prepared from clean, verified `main` commit `67842e8e043da458cc30c6efde494ed9abd0046a` (PR #6 merged) on active branch `arena/6be5566c-vertias-cat-new`. No production systems (`tmu-anp` or legacy VeritasCAT) were touched, no credentials or secrets are recorded in this document, R2 storage remains inactive, and no deployment or Phase 13 integration has been initiated.

---

## 1. Verified Architecture Recommendation

### Repository Baseline Verified
- **Active Branch / Commit:** `arena/6be5566c-vertias-cat-new` at `67842e8e043da458cc30c6efde494ed9abd0046a` (`main` == `origin/main` == PR #6 merge commit).
- **PR #6 Status:** `MERGED` (`2026-10-28T12:57:47Z`, merging `4a3930d7df2904b0190a031a34bb09ba075f772d`). All PR #6 cloud-readiness fixes are confirmed present in the codebase:
  - PostgreSQL `alembic_version.version_num` widened to `VARCHAR(128)` (`0001` & `0003`) for the 42-character revision ID `0003_enterprise_workflow_and_collaboration`.
  - `R2ImmutableArtifactStore` `User-Agent: tmu-cat-studio-r2/1.0` and S3 XML `<Code>` error diagnostics (`backend/app/storage/artifacts.py`).
  - Fast container-safe `/api/v1/health` probe without cold R2 `HEAD` fan-out (`backend/app/main.py`).
  - Non-editable Docker wheel `TMU_CAT_APP_ROOT=/app` path resolution (`Dockerfile`, `backend/app/config.py`).
  - Staging/production startup fail-fast validation (`Settings.validate_deployment_security()`).

### Architecture Comparison: Option A vs. Option B

| Evaluation Dimension | Option A: Vercel Frontend + Vercel Python Backend (`@vercel/python` via `vercel.json` Services) | Option B (Recommended): Vercel Frontend + Separate Docker Python Backend + Managed PostgreSQL + Private R2 |
| :--- | :--- | :--- |
| **DOCX Upload & Export** | Works **only** for small `.docx` files (`< 4.5 MB`). `lxml`, `rapidfuzz`, and `psycopg[binary]` install via `manylinux` wheels, and `R2ImmutableArtifactStore` stages via `/tmp`. | **Full fidelity up to `25 MiB` (`TMU_CAT_MAX_UPLOAD_BYTES`)** for multi-part government, legal, and financial `.docx` packages with embedded graphics, tables, headers, and footers. |
| **File Size & Request-Body Limits** | **Hard Vercel Functions payload ceiling of `4.5 MB`** (`413 FUNCTION_PAYLOAD_TOO_LARGE` enforced by Vercel's edge before FastAPI runs, overriding `25 MiB` app config) on both uploads and binary downloads. | **No `4.5 MB` serverless cap** when the Vercel SPA calls the Docker backend over HTTPS via `VITE_API_BASE_URL` (with strict `TMU_CAT_CORS_ORIGINS`). |
| **Long-Running Document & Batch Operations** | Synchronous in-request `.docx` ingestion, full-document QA (`/api/v1/documents/{id}/qa/run`), and multi-thousand-entry `.tmx` imports (`import_tmx_bytes`) compete against serverless wall-clock timeouts and Hobby CPU throttling. | Persistent `uvicorn` worker in Docker handles `1,200+` segment `.docx` round-trips in `~2.0s` and large TMX/QA batches with predictable CPU and no cold-start penalty. |
| **Background Jobs** | `ProcessingJob` rows (`ingest`, `export_docx`, `export_xliff`, `tm_import`, `term_import`) currently execute synchronously inside HTTP requests, which works for small files, **but** Vercel Python Functions cannot host persistent background workers later. | Supports all current synchronous `ProcessingJob` flows today and allows running an async queue worker from the exact same `Dockerfile` in Phase 2 without re-architecting. |
| **Memory & Execution Limits** | Hobby serverless environment has `512 MB` `/tmp` storage and constrained RAM; parsing near-`100 MiB` expanded OOXML DOMs (`max_uncompressed_bytes=104857600`) while holding quarantine + R2 cache files risks `/tmp` or memory exhaustion. | Dedicated container (`1 GB+` RAM recommended) provides ample headroom for `lxml` DOM trees, `rapidfuzz` Levenshtein scoring, and `zipfile` reconstruction. |
| **Temporary File Handling** | Uses `/tmp/tmu_cat_runtime/{_quarantine,r2_cache}`. Concurrent requests on Fluid Compute share `/tmp`; cached R2 `.docx` objects accumulate toward the `512 MB` `/tmp` ceiling until Lambda recycle. | Uses `/tmp/tmu_cat_r2_cache` (or ephemeral container scratch disk) with multi-GB capacity and warm SHA-256-verified read-through cache across requests. |
| **Persistent Storage & DB Pooling** | **High risk without tuning:** `_default_database_url()` prioritizes `POSTGRES_URL_NON_POOLING` first while `DatabaseManager` creates `QueuePool(pool_size=5, max_overflow=10)` per instance, which can exhaust PostgreSQL connection limits across concurrent cold starts. Vercel also does **not** run `alembic upgrade head` automatically. | Single controlled `QueuePool(pool_size=5, max_overflow=10)` (`<= 15` DB connections per replica), and `scripts/render_start.sh` automatically runs `alembic upgrade head` before starting `uvicorn`. |
| **API Routing & Authentication** | Same-origin `/api/*` rewrite in `vercel.json`. Note that `vertias_cat_new` currently enables Vercel `ssoProtection` (`all_except_custom_domains`) on preview URLs. | Vercel serves the static Vite SPA globally; `VITE_API_BASE_URL` routes `/api/v1/*` directly to the HTTPS Docker backend with `Authorization: Bearer <token>` and strict `TMU_CAT_CORS_ORIGINS` allowlisting. |

### Definitive Recommendation: **Option B (Vercel Frontend + Separate Docker Python Backend + Managed PostgreSQL + Cloudflare R2)**

- **Why a Separate Docker Backend Is Recommended:** While Option A can serve tiny demo documents (`< 4.5 MB`), real-world translation workflows routinely involve `.docx` contracts, tender packages, and `.tmx` memories exceeding Vercel's hard **`4.5 MB` Function request/response body limit**, and require predictable memory/CPU for `lxml` OOXML reconstruction, `rapidfuzz` fuzzy TM scoring, automatic `alembic upgrade head` migrations on startup, and bounded PostgreSQL connection pooling.
- **Minimum Additional Infrastructure Required Beyond Vercel, PostgreSQL, and R2:**
  - **One standalone Docker web service** (`1 vCPU`, `1 GB RAM`, no persistent disk required because state lives in PostgreSQL + Cloudflare R2) running the repository root `Dockerfile` on a container platform such as **Render** (`render.yaml` already included in repo), **Railway**, **Fly.io**, or **Google Cloud Run**.

---

## 2. Exact Frontend Deployment Configuration (Vercel — Project `vertias_cat_new`)

- **Target Vercel Project:** `vertias_cat_new` (**never** modify `tmu-anp`).
- **Frontend Stack (`frontend/package.json`):** React `18.3.1`, TypeScript `5.6.3`, Vite `5.4.x`.
- **API URL Wiring (`frontend/src/api/client.ts`):** `resolveApiUrl()` automatically prefixes all `/api/v1/*` calls with `import.meta.env.VITE_API_BASE_URL` when set at Vite build time.
- **Recommended Vercel Project Settings for Option B (Frontend-Only on Vercel):**
  - **Root Directory:** `frontend`
  - **Framework Preset:** `Vite`
  - **Install Command:** `npm ci`
  - **Build Command:** `npm run build` (`tsc -b && vite build`)
  - **Output Directory:** `dist`
  - **SPA Deep-Link Fallback (`frontend/vercel.json` to add when switching `vertias_cat_new` from Multi-Services to Frontend-Only):**
    ```json
    {
      "$schema": "https://openapi.vercel.sh/vercel.json",
      "rewrites": [
        {
          "source": "/((?!assets/|favicon\\.ico).*)",
          "destination": "/index.html"
        }
      ]
    }
    ```
    *(Note: Until you approve switching from root `vercel.json` Multi-Services to Frontend-Only, do not modify `vercel.json` or trigger a deployment. Keep only `VITE_API_BASE_URL` on Vercel once the backend moves to Docker, and remove backend secrets from Vercel so secrets live exclusively on the backend container host.)*

---

## 3. Exact Backend Hosting Requirements (Docker Python Service)

- **Build Definition:** Repository root `Dockerfile` (multi-stage build; `python:3.11-slim` runtime).
- **System Dependencies:** Zero extra OS packages required — `lxml`, `rapidfuzz`, and `psycopg[binary]` ship self-contained `manylinux` wheels (`python:3.11-slim` uses `glibc`, which matches `manylinux_2_28`).
- **Container Entrypoint (`scripts/render_start.sh`):**
  1. Creates `TMU_CAT_STORAGE_ROOT` (`/tmp/tmu_cat_r2_cache`) if missing.
  2. `cd /app/backend && alembic upgrade head` (applies `0001` → `0002` → `0003` idempotently).
  3. `exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"`.
- **Minimum Sizing for Staging:** `1 vCPU`, `1 GB RAM`, ephemeral `/tmp` storage (`>= 1 GB` free), HTTPS enabled, health check path `/api/v1/health` (expected HTTP `200`, `< 500 ms`).

---

## 4. Exact Environment-Variable Matrix (Public vs. Secret)

All backend variables are verified directly against `Settings` in `backend/app/config.py` (`env_prefix="TMU_CAT_"`). **Never store secret values in Git or frontend `VITE_*` variables.**

### A. Vercel Frontend (`vertias_cat_new`)

| Variable Name | Classification | Required? | Staging Value / Format | Notes |
| :--- | :--- | :---: | :--- | :--- |
| `VITE_API_BASE_URL` | **Public** (baked into JS bundle) | **Yes** (Option B) | `https://<STAGING_BACKEND_CONTAINER_HOST>` | No trailing slash; points browser `/api/v1/*` requests to the standalone staging Docker backend. |

### B. Python Backend Container (`tmu-cat-backend-staging`)

| Variable Name | Classification | Required? | Staging Value / Format | Code Behavior Verified |
| :--- | :--- | :---: | :--- | :--- |
| `TMU_CAT_APP_NAME` | Public config | Recommended | `TMU CAT Studio (Staging)` | Displayed in `/api/v1/health` so staging is unmistakable. |
| `TMU_CAT_ENVIRONMENT` | Public config | **Yes** | `staging` | Activates strict fail-fast security guards in `validate_deployment_security()`. |
| `TMU_CAT_REQUIRE_AUTHENTICATED_SESSION` | Public config | **Yes** | `true` | Startup fails in `staging` if `false`; rejects unauthenticated requests with `401`. |
| `TMU_CAT_ALLOW_DEV_ACTOR_HEADER` | Public config | **Yes** | `false` | Startup fails in `staging` if `true`; blocks `X-TMU-Actor-Id` spoofing. |
| `TMU_CAT_CORS_ORIGINS` | Public config | **Yes** | `https://vertiascatnew.vercel.app` *(comma-separated if adding preview alias)* | Startup fails in `staging` if `*` or empty. |
| `TMU_CAT_STORAGE_BACKEND` | Public config | **Yes** (at cutover) | `r2` *(keep unset/`local` until authorized)* | Switches `create_artifact_store()` to `R2ImmutableArtifactStore`. |
| `TMU_CAT_STORAGE_ROOT` | Public config | Recommended | `/tmp/tmu_cat_r2_cache` | Local quarantine + SHA-256-verified R2 read-through cache directory. |
| `TMU_CAT_PERSIST_ARTIFACTS_IN_DB` | Public config | Recommended | `false` | Keeps binary `.docx` blobs in R2 rather than PostgreSQL `BYTEA`. |
| `TMU_CAT_R2_ENDPOINT_URL` | Public / Account URL | **Yes** (with R2) | `https://<CLOUDFLARE_ACCOUNT_ID>.r2.cloudflarestorage.com` | Account-level S3 endpoint **without** bucket path suffix. |
| `TMU_CAT_R2_BUCKET_NAME` | Public config | **Yes** (with R2) | `<EXACT_STAGING_R2_BUCKET_NAME>` | Startup fails when `storage_backend=r2` if empty. |
| `TMU_CAT_R2_REGION` | Public config | Recommended | `auto` | Used in AWS SigV4 credential scope `{date}/auto/s3/aws4_request`. |
| `TMU_CAT_R2_KEY_PREFIX` | Public config | **Yes** | `staging/` | Ensures all staging object keys remain isolated under `staging/{org_id}/...`. |
| `TMU_CAT_R2_HTTP_TIMEOUT_SECONDS` | Public config | Optional | `30` | Timeout in seconds for R2 `PUT`/`GET`/`HEAD` requests. |
| `TMU_CAT_DB_POOL_SIZE` | Public config | Optional | `5` *(use `1` if Option A serverless)* | SQLAlchemy `QueuePool` base connections. |
| `TMU_CAT_DB_MAX_OVERFLOW` | Public config | Optional | `10` *(use `2` if Option A serverless)* | SQLAlchemy `QueuePool` burst connections. |
| `TMU_CAT_DB_POOL_RECYCLE_SECONDS` | Public config | Optional | `1800` | Recycles idle TLS connections before cloud firewall drop. |
| `TMU_CAT_DATABASE_URL` | **SECRET** | **Yes** | `postgresql+psycopg://<USER>:<PASS>@<HOST>:5432/<STAGING_DB>?sslmode=require` | Canonical DB variable read by both FastAPI and `alembic`. |
| `TMU_CAT_SESSION_SECRET` | **SECRET** | **Yes** | 64-char hex (`secrets.token_hex(32)`) | HMAC-SHA256 key for `user_sessions.token_hash`; minimum 32 chars enforced. |
| `TMU_CAT_DEFAULT_DEMO_PASSWORD` | **SECRET** | **Yes** | `>= 16`-char random string (`secrets.token_urlsafe(24)`) | Initial bootstrap password for seeded standalone accounts; `TmuCat!2026` or `< 12` chars is rejected at startup. |
| `TMU_CAT_R2_ACCESS_KEY_ID` | **SECRET** | **Yes** (with R2) | `<R2_S3_ACCESS_KEY_ID>` | Bucket-scoped Cloudflare R2 S3 Access Key ID. |
| `TMU_CAT_R2_SECRET_ACCESS_KEY` | **SECRET** | **Yes** (with R2) | `<R2_S3_SECRET_ACCESS_KEY>` | Bucket-scoped Cloudflare R2 S3 Secret Access Key. |
| `TMU_CAT_ORIGIN_SHARED_TOKEN` | **SECRET** | Optional | 64-char hex *(set **only** when fronting backend with a reverse proxy that injects `X-TMU-Origin-Token`)* | Leave unset if the browser calls the Docker backend directly via `VITE_API_BASE_URL` + CORS; otherwise browser requests without `X-TMU-Origin-Token` return `403`. |

---

## 5. Cloudflare R2 Configuration Audit & Checklist

### Verified Adapter Contract (`backend/app/storage/artifacts.py`)
- Exact variable names inspected in `Settings`: `TMU_CAT_STORAGE_BACKEND`, `TMU_CAT_R2_ENDPOINT_URL`, `TMU_CAT_R2_BUCKET_NAME`, `TMU_CAT_R2_ACCESS_KEY_ID`, `TMU_CAT_R2_SECRET_ACCESS_KEY`, `TMU_CAT_R2_REGION`, `TMU_CAT_R2_KEY_PREFIX`, and `TMU_CAT_R2_HTTP_TIMEOUT_SECONDS`.
- Object key layout generated by `R2ImmutableArtifactStore`:
  `staging/{organisation_id}/{kind}/{sha256[:2]}/{artifact_id}_{sha256[:16]}.docx`

### Current Variable Presence on Vercel Project `vertias_cat_new` (Values Not Read or Printed)
- `TMU_CAT_R2_ENDPOINT_URL`: **PRESENT** (`plain`, `production` / `preview` / `development`)
- `TMU_CAT_R2_ACCESS_KEY_ID`: **PRESENT** (`sensitive`, `production` / `preview`)
- `TMU_CAT_R2_SECRET_ACCESS_KEY`: **PRESENT** (`sensitive`, `production` / `preview`)
- `TMU_CAT_R2_REGION`: **PRESENT** (`plain`, `production` / `preview` / `development`)
- `TMU_CAT_R2_KEY_PREFIX`: **PRESENT** (`plain`, set to staging-specific prefix)
- `TMU_CAT_R2_BUCKET_NAME`: **MISSING**
- `TMU_CAT_STORAGE_BACKEND`: **MISSING** *(intentionally inactive — currently defaults to `local`)*

### Operator R2 Checklist Before Cutover
- [ ] **Keep Bucket Strictly Private:** Confirm **Public Development URL (`r2.dev`)** and custom public domains are **Disabled** on the staging bucket.
- [ ] **Rotate Previously Pasted R2 API Token:** In **Cloudflare Dashboard → R2 → Manage R2 API Tokens**, revoke the token whose credentials appeared earlier in chat, generate a fresh token scoped strictly to **Object Read & Write** on your **single staging bucket only**, and enter the new key pair directly into your backend host's Secret Manager (never in chat).
- [ ] **Record Exact Bucket Name:** Set `TMU_CAT_R2_BUCKET_NAME` to the exact staging bucket name in your backend host's environment configuration.
- [ ] **Keep Staging Prefix Isolated:** Keep `TMU_CAT_R2_KEY_PREFIX="staging/"` so staging artifacts can never collide with future production prefixes.
- [ ] **Clean Up Unused Secrets on Vercel (When Using Option B):** Once the backend runs on the separate Docker host, delete `TMU_CAT_R2_*` from Vercel `vertias_cat_new` so storage credentials exist only on the Python backend host.

---

## 6. PostgreSQL Provisioning Checklist

### Verified Codebase Database Rules (`backend/app/config.py` & `backend/app/db/session.py`)
1. **Supported Connection Variable Names:**
   - **`TMU_CAT_DATABASE_URL`** is the **canonical variable** and works in **all** contexts (Docker container, `alembic` CLI, CI, and serverless).
   - `POSTGRES_URL_NON_POOLING`, `POSTGRES_URL`, and `DATABASE_URL` are read **only** when `TMU_CAT_DATABASE_URL` is unset **and** `VERCEL` / `VERCEL_ENV` / `AWS_LAMBDA_FUNCTION_NAME` is set in the environment. In a Docker container or CLI migration shell without `VERCEL=1`, omitting `TMU_CAT_DATABASE_URL` causes silent fallback to local SQLite! **Always set `TMU_CAT_DATABASE_URL` explicitly.**
2. **Required Connection String Format:**
   - Installed driver: Psycopg 3 (`psycopg[binary]>=3.1.18,<4.0.0`).
   - `normalize_database_url()` accepts `postgres://...`, `postgresql://...`, or `postgresql+psycopg://...` and normalizes automatically to `postgresql+psycopg://...` in both FastAPI and Alembic (`migrations/env.py`). Do **not** use `+asyncpg` or `+psycopg2`.
3. **Required PostgreSQL Extension:**
   - **`pg_trgm` is mandatory** — created in `0001_initial_cat_schema.py` (`CREATE EXTENSION IF NOT EXISTS pg_trgm`) and indexed via `ix_tm_source_trgm` (`GIN (source_norm gin_trgm_ops)`) to power fuzzy TM candidate recall (`similarity(source_norm, :q) >= 0.18` in `tm_service.py`).
4. **TLS & Connection Pooling:**
   - Require TLS via `?sslmode=require`.
   - **PgBouncer Note:** If you connect via a **transaction-mode pooler** (e.g., Supabase port `6543` or a `-pooler` endpoint in transaction mode), append `&prepare_threshold=0` to `TMU_CAT_DATABASE_URL` so Psycopg 3 disables server-side prepared statements across pooled transactions. With a single staging Docker container (`pool_size=5, max_overflow=10`), a direct or session-mode PostgreSQL 15/16 connection (`?sslmode=require`) works cleanly with zero prepared-statement caveats.

### Provisioning Steps
- [ ] Provision a **brand-new, standalone PostgreSQL 15 or 16 staging instance** (e.g., Neon, Render PostgreSQL, or Supabase) named `tmu_cat_staging` — **strictly separate** from any TMU or VeritasCAT database.
- [ ] Verify the database role has `CREATE` privilege on the database (to enable `pg_trgm` and run Alembic DDL).
- [ ] Store the connection string solely in the backend host's Secret Manager as `TMU_CAT_DATABASE_URL`.

---

## 7. Database Migration Procedure

Alembic manages 3 linear revisions (`0001_initial_cat_schema` → `0002_serverless_artifact_blobs` → `0003_enterprise_workflow_and_collaboration`) creating **22 application tables** plus `alembic_version`.

### Manual Pre-Deploy Verification (Recommended Before First Container Boot)
Run from an operator shell where `TMU_CAT_DATABASE_URL` is exported in memory (without saving to shell history or Git):

```bash
cd backend

# 1. Preview generated PostgreSQL SQL offline (zero network writes):
./.venv/bin/alembic upgrade head --sql > /tmp/tmu_cat_pg_preview.sql

# 2. Apply non-destructive forward migrations to the empty staging database:
./.venv/bin/alembic upgrade head

# 3. Confirm exact head revision:
./.venv/bin/alembic current
# Expected: 0003_enterprise_workflow_and_collaboration (head)
```

*(Note: On container boot, `/app/scripts/render_start.sh` also executes `alembic upgrade head` idempotently before launching `uvicorn`.)*

---

## 8. Ordered Staging Deployment Sequence (When Approved)

Do **not** execute until all blockers in Section 11 are resolved and explicit deployment approval is granted:

1. **Resolve Pre-UAT Blocker (`DEF-010`):** Patch authenticated browser file downloads (`<a href>` → authenticated `fetch` + `Blob` download helper) and update `frontend/vercel.json` for Option B SPA routing if using Frontend-Only mode on Vercel.
2. **Provision Staging PostgreSQL & Rotate R2 Token:** Create isolated `tmu_cat_staging` Postgres 15/16 DB (`?sslmode=require`) and fresh bucket-scoped R2 token on `tmu-cat-staging-artifacts` (or your exact staging bucket name).
3. **Deploy Python Docker Backend (`tmu-cat-backend-staging`):**
   - Connect repo `translationsanp-netizen/Vertias_CAT_New` (`main` branch, root `Dockerfile`).
   - Populate all required variables from Section 4.B (with `TMU_CAT_CORS_ORIGINS="https://vertiascatnew.vercel.app"` and `TMU_CAT_STORAGE_BACKEND="r2"`).
   - Start service and confirm `/api/v1/health` returns HTTP `200` with `"database_dialect": "postgresql"` and `"storage_backend": "r2"`.
4. **Configure & Deploy Vercel Frontend (`vertias_cat_new`):**
   - Set Root Directory = `frontend`, set `VITE_API_BASE_URL="https://<STAGING_BACKEND_CONTAINER_HOST>"`, remove backend-only `TMU_CAT_R2_*` variables from Vercel, and trigger a frontend build.
5. **First-Boot Credential Rotation:**
   - Sign in as `admin@tmu.local` using `TMU_CAT_DEFAULT_DEMO_PASSWORD`, immediately rotate passwords or deactivate unused seeded demo accounts (`pm@tmu.local`, `translator@tmu.local`, `reviewer@tmu.local`) in `/admin`.
6. **Run Automated Live Smoke Suite + Container Restart Check + Word Desktop Visual Sign-Off.**

---

## 9. Health-Check and Smoke-Test Commands

```bash
# 1. Backend Health Check (unauthenticated container probe):
curl -fsS "https://<STAGING_BACKEND_CONTAINER_HOST>/api/v1/health" | python3 -m json.tool
# Verify:
#   "status": "healthy"
#   "environment": "staging"
#   "database_dialect": "postgresql"
#   "storage_backend": "r2"

# 2. Full 11-Gate Live Staging Smoke Suite (synthetic data only + automatic cleanup):
TMU_CAT_SMOKE_PASSWORD="<INITIAL_OR_ROTATED_ADMIN_PASSWORD>" \
  ./backend/.venv/bin/python scripts/smoke_test_staging.py \
  --base-url "https://<STAGING_BACKEND_CONTAINER_HOST>" \
  --expect-postgres \
  --expect-r2 \
  --expect-auth-required

# 3. Cross-Restart R2 + PostgreSQL Persistence Verification:
#    Run smoke_test_staging.py once with --keep-synthetic-data, restart the Docker backend
#    container (wiping /tmp/tmu_cat_r2_cache), verify Document Preview & DOCX Export succeed
#    in the browser at https://vertiascatnew.vercel.app, then archive & delete the synthetic project.
```

---

## 10. Security and Isolation Checks

- [ ] **Zero Production Coupling:** Confirm `tmu-anp` on Vercel, production TMU databases, and legacy VeritasCAT are untouched and share zero credentials, buckets, or DSNs with staging.
- [ ] **No Secrets in Git or Frontend Bundle:** Run `git status` and inspect compiled `frontend/dist/assets/*.js` to ensure only `VITE_API_BASE_URL` (and zero `TMU_CAT_*` secrets) exists in client assets.
- [ ] **Unauthenticated & Forged-Header Rejection:** Confirm `GET /api/v1/projects` without `Authorization: Bearer ...` returns `401`, and `X-TMU-Actor-Id` without a bearer token returns `401` (`Gate 3` of `smoke_test_staging.py`).
- [ ] **CORS Allowlist Enforcement:** Confirm `OPTIONS /api/v1/projects` from `https://untrusted-attacker-origin.invalid` receives **no** `Access-Control-Allow-Origin` header (`Gate 2` of `smoke_test_staging.py`).
- [ ] **Private R2 Bucket Enforcement:** Confirm direct unauthenticated `GET https://<ACCOUNT_ID>.r2.cloudflarestorage.com/<BUCKET>/...` returns `400`/`403` and no `r2.dev` public URL is enabled.
- [ ] **Vercel Preview Protection Awareness:** Note that `vertias_cat_new` currently has Vercel `ssoProtection` (`all_except_custom_domains`) enabled, which gates `*-preview` URLs behind Vercel login while allowing public access on production/custom domain aliases.

---

## 11. Remaining Blockers and Risks Before Deployment

1. **`[CODE BLOCKER — DEF-010]` Browser Anchor Downloads Fail With `401` When `TMU_CAT_REQUIRE_AUTHENTICATED_SESSION=true`:**
   - **Finding:** Inspection of `RightDock.tsx` (lines 592, 601, 617), `DocumentPreviewView.tsx` (line 146), `ProjectsAndWorkspace.tsx` (lines 1106, 1248), and `LinguisticResourcesViews.tsx` (lines 244, 562, 568) shows all 8 binary download buttons (`Download .docx`, `Download .xliff`, Delivery Ledger `Download`, `Export TMX/TBX/CSV`) use plain `<a href={resolveApiUrl(...)}>` links. Because session auth uses `Authorization: Bearer <token>` in `localStorage` rather than cookies, clicking those links in a browser omits the `Authorization` header and triggers `401 AUTHORIZATION_DENIED` in staging/production.
   - **Required Fix Before Browser UAT:** Replace those `<a href>` download links with a small authenticated `fetch()` → `Blob` → `URL.createObjectURL()` download helper in `frontend/src/api/client.ts` (20-line change, zero backend redesign).
2. **`[INFRA BLOCKER]` Missing Exact R2 Bucket Name (`TMU_CAT_R2_BUCKET_NAME`) & Token Rotation:**
   - The staging R2 bucket name has not yet been configured, and the previously pasted R2 API token must be rotated in Cloudflare Dashboard.
3. **`[INFRA BLOCKER]` Dedicated Staging PostgreSQL Not Yet Provisioned:**
   - An isolated PostgreSQL 15/16 database (`pg_trgm` + `?sslmode=require`) is required for `TMU_CAT_DATABASE_URL`.
4. **`[INFRA BLOCKER]` Separate Docker Python Backend Service Not Yet Provisioned (For Recommended Option B):**
   - Provisioning one small Docker service (`Dockerfile` on Render / Railway / Fly.io / Cloud Run) eliminates Vercel's hard `4.5 MB` Function payload limit, prevents serverless `QueuePool` connection storms, and automates `alembic upgrade head` on startup.
5. **`[ACCEPTANCE GATE]` Human Microsoft Word Desktop Visual Review Pending:**
   - Representative Dari (`fa-AF`) and Pashto (`ps-AF`) `.docx` exports must be opened and visually approved in Microsoft Word desktop per `docs/word-desktop-fidelity-review-protocol.md` before Phase 13 TMU integration can be considered.
