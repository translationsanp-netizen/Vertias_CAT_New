# TMU CAT Studio — Cloudflare Architecture Proposal & Standalone Staging Runbook

## 1. Purpose & Scope

This document audits the actual merged runtime dependencies, persistence patterns, file-processing pipelines, and concurrency invariants of **TMU CAT Studio**, and establishes the concrete **Cloudflare deployment architecture** and **standalone staging rollout plan**.

**Standing Operational Rule:** Keep **TMU CAT Studio** completely standalone in staging until formal user acceptance sign-off. Do **not** connect to production TMU databases, identity providers, or legacy VeritasCAT storage without explicit authorization.

---

## 2. Verified Backend Dependency & Runtime Compatibility Audit

Inspection of `backend/pyproject.toml`, `backend/app/**`, and `backend/migrations/**` establishes the exact runtime constraints of each subsystem:

| Subsystem / Dependency | Version & Implementation | Native C / OS Requirements | Standard Cloudflare Python Workers (Pyodide / workerd) | Containerized CPython 3.11+ (`Dockerfile`) |
|---|---|---|---|---|
| **OOXML Parser, Reconstructor & OPC Validator** (`lxml`) | `lxml>=5.2.0,<6.0.0` (`app/filters/docx/*`, `app/interchange/*`, `app/security/archive_guard.py`) | Compiled Cython bindings over native `libxml2` / `libxslt` (`resolve_entities=False`, `huge_tree=False`, DOM parent/index traversal) | **Incompatible / High Risk:** Arbitrary C wheels and full `lxml.etree` features are not generally supported across production Workers Python isolates; large `.docx` XML trees risk Workers CPU millisecond limits. | **100% Compatible & Verified** (`lxml 5.4.0` wheel, deterministic memory & CPU profile). |
| **TM Fuzzy Similarity Reranker** (`rapidfuzz`) | `rapidfuzz>=3.9.0,<4.0.0` (`app/services/tm_service.py`) | Compiled C++ SIMD token/character Levenshtein extensions | **Incompatible:** Native C++ wheel not bundled in standard Workers Pyodide runtime. | **100% Compatible & Verified** (`rapidfuzz 3.14.6`). |
| **Relational ORM & Migrations** (`sqlalchemy`, `alembic`, `psycopg[binary]`) | `SQLAlchemy 2.0`, `Alembic 1.13+`, `psycopg[binary] 3.x` (`app/db/*`, `migrations/versions/0001..0003`) | Synchronous DBAPI transactions, `SELECT ...` optimistic revision checks, `pg_trgm` GIN index, multi-table atomic commits (`segments` + `segment_revisions` + `qa_findings` + `audit_events` + `tm_entries`) | **Incompatible as-is:** Synchronous SQLAlchemy + `psycopg` C-extension cannot run directly inside `workerd` V8 isolates without rewriting the entire data layer to async HTTP/JS bindings. | **100% Compatible & Verified** against PostgreSQL 15+ (`postgresql+psycopg://`) and local SQLite WAL. |
| **ZIP / OPC Random-Access Archive Processing** (`zipfile`) | Python `zipfile` (`app/security/archive_guard.py`, `app/filters/docx/*`) | Seekable file descriptors / bounded memory buffers up to 25 MiB compressed / 100 MiB uncompressed | **Constrained:** Workers 128 MB isolate memory cap is tight when holding concurrent 25–100 MiB OOXML packages + DOM trees. | **100% Compatible & Verified** with quarantine staging + read-through cache. |
| **Immutable Artifact Storage** (`app/storage/artifacts.py`) | `LocalImmutableArtifactStore` & `R2ImmutableArtifactStore` (Pure-Python AWS SigV4 `PUT`/`GET`/`HEAD` + SHA-256 verification) | HTTPS outbound client + ephemeral `/tmp` cache directory | Edge Worker can inspect/route, while Python container talks directly to **Cloudflare R2** S3 API. | **100% Compatible & Verified** (`test_cloudflare_r2_multi_instance_persistence_and_tamper_detection`). |
| **Frontend SPA** (`frontend/`) | React 18 + TypeScript + Vite 5 (`dist/` static bundle: ~96 KB gzipped JS, ~3.5 KB gzipped CSS) | Pure static HTML/CSS/JS assets + HTML5 History SPA routing | **100% Native Fit:** **Cloudflare Workers Static Assets** (`[assets]` with `not_found_handling = "single-page-application"`). | Also served directly by FastAPI in single-container local/Docker mode. |

---

## 3. Concrete Cloudflare Architecture Decision

Do **not** force `lxml`, `rapidfuzz`, `SQLAlchemy 2.0`, and `Alembic` into Cloudflare Python Workers isolates. Instead, adopt a clean split architecture where each Cloudflare service is used strictly where it is natively strong:

```
                         ┌──────────────────────────────────────────────┐
  Translator / Reviewer  │  Cloudflare Edge Network (Workers + Assets)  │
  Browser (HTTPS / TLS) ─▶  cloudflare/worker/src/index.ts              │
                         │  • Serves React/Vite SPA (12 routes, CDN)    │
                         │  • Enforces 25 MiB edge upload guard (413)   │
                         │  • Injects X-Request-Id & security headers   │
                         │  • Streams /api/* to Python Runtime          │
                         └──────────────────────┬───────────────────────┘
                                                │ HTTPS / Private Origin
                                                ▼
                         ┌──────────────────────────────────────────────┐
                         │  Python 3.11+ Container Runtime (Dockerfile) │
                         │  • Option A: Cloudflare Containers           │
                         │  • Option B: Render / Cloud Run / Fly.io     │
                         │  • FastAPI + lxml + RapidFuzz + SQLAlchemy   │
                         └───────────┬──────────────────────┬───────────┘
                                     │ TLS (libpq/psycopg3) │ HTTPS (S3 SigV4 + SHA-256)
                                     ▼                      ▼
                         ┌───────────────────────┐  ┌───────────────────────────┐
                         │ Managed PostgreSQL 15+│  │ Cloudflare R2 Bucket      │
                         │ • Tables 0001..0003   │  │ • Source .docx packages   │
                         │ • pg_trgm GIN TM index│  │ • Exported .docx / XLIFF  │
                         │ • ACID revision locks │  │ • Zero egress fees        │
                         └───────────────────────┘  └───────────────────────────┘
```

### 3.1 Service-by-Service Justification

1. **Cloudflare Workers + Static Assets (`cloudflare/worker/src/index.ts`) — ADOPTED for Edge Gateway & SPA:**
   - Hosts the compiled Vite SPA (`frontend/dist`) globally with zero cold start and native HTML5 History fallback (`not_found_handling = "single-page-application"`).
   - Intercepts `/api/*` (`run_worker_first = ["/api/*"]`), rejects oversized uploads (`413 UPLOAD_TOO_LARGE`) at the edge before consuming backend bandwidth, attaches `X-Request-Id` and security headers, and streams requests/downloads to the Python container without rewriting `/api/v1/...` paths.
2. **Cloudflare D1 vs. Managed PostgreSQL — CHOOSE MANAGED POSTGRESQL (REJECT D1 FOR CORE CAT DB):**
   - **Why D1 is unsuitable here:** D1 is single-writer edge SQLite accessed via Worker JS bindings or HTTP REST API. It does not expose a stateful transactional PostgreSQL/DBAPI socket to an external Python SQLAlchemy 2.0 process, does not support PostgreSQL `pg_trgm` GIN indexes (`ix_tm_source_trgm`), caps individual database size at 10 GB, and would require rewriting Alembic migrations and multi-table unit-of-work transactions (`save_segment_target` atomically updating `segments`, `segment_revisions`, `qa_findings`, `tm_entries`, and `audit_events`).
   - **Why Managed PostgreSQL wins:** `TMU CAT Studio` already ships `psycopg[binary]>=3.1.18`, `normalize_database_url()`, `pg_trgm` similarity candidate recall (`DEF-008`), connection pooling (`pool_pre_ping=True`, `TMU_CAT_DB_POOL_SIZE`), and tested Alembic migrations `0001`–`0003`. Use a dedicated staging PostgreSQL instance (e.g., Neon, Supabase Postgres, RDS, or Cloud SQL in the closest region to your Python container). If Workers ever query Postgres read-replicas directly in the future, **Cloudflare Hyperdrive** can be attached without schema changes.
3. **Cloudflare R2 (`R2ImmutableArtifactStore`) — ADOPTED for Document & Export Artifact Storage:**
   - `.docx` uploads, exported `.docx` / XLIFF / TMX / TBX packages, and backups are immutable binary blobs keyed by `{prefix}{org_id}/{kind}/{sha256[:2]}/{artifact_id}_{sha256[:16]}.docx`.
   - `backend/app/storage/artifacts.py` now includes `R2ImmutableArtifactStore`, which signs `PUT`, `GET`, and `HEAD` requests with AWS Signature V4 (`x-amz-content-sha256` enforced on upload) and maintains a local SHA-256-verified read-through cache per container instance. Any container replica can ingest a `.docx` while any other replica serves Document Preview or `.docx` Export with verified SHA-256 integrity and zero egress fees.
4. **Python Container Runtime — CHOOSE CLOUDFLARE CONTAINERS OR DEDICATED CONTAINER HOST:**
   - **Option A (Single-Vendor Cloudflare):** Run the repository root `Dockerfile` on **Cloudflare Containers** bound directly behind `tmu-cat-studio-gateway`.
   - **Option B (Immediate GA Container Host + Cloudflare Edge & R2):** Run the root `Dockerfile` on Render / Google Cloud Run / Fly.io with `TMU_CAT_STORAGE_BACKEND=r2` pointing at Cloudflare R2 and `TMU_CAT_DATABASE_URL` pointing at Managed PostgreSQL, fronted by the Cloudflare Worker Gateway. Both options use the exact same `Dockerfile` and `.env.staging.example` with zero code divergence.
5. **Cloudflare Queues / Workflows — DEFER TO PHASE 2 (ASYNC HEAVY BATCHING):**
   - Verified benchmark (`test_large_project_scale.py`) confirms synchronous `.docx` ingestion, segmentation, and reconstruction of **1,200+ segments** completes in **< 2.5 seconds** inside the Python container, well below Cloudflare's 100-second HTTP origin timeout.
   - Introduce **Cloudflare Queues** (declared as a ready template comment in `cloudflare/wrangler.toml.example`) only when adding multi-document `.zip` batch pre-translation, neural MT batch pipelines, or >10,000-segment background TMX imports.

---

## 4. Required Cloudflare & Database Account-Side Actions (Staging Only)

Perform these steps in a **dedicated staging project/bucket** (never touch production TMU):

1. **Create a Cloudflare R2 Bucket:**
   - Bucket name: `tmu-cat-staging-artifacts`
   - Location hint: matching your Python container & PostgreSQL region (e.g., Western Europe / Middle East / Asia-Pacific).
   - Generate an **R2 API Token** scoped strictly to **Object Read & Write** on `tmu-cat-staging-artifacts` only. Record:
     - `Account ID` → `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`
     - `Access Key ID`
     - `Secret Access Key`
2. **Provision a Standalone Staging PostgreSQL 15+ Database:**
   - Database name: `tmu_cat_staging`
   - Ensure the database user can enable `CREATE EXTENSION IF NOT EXISTS pg_trgm;` (standard on Neon, Supabase, RDS, Cloud SQL).
   - Require TLS (`?sslmode=require`).
3. **Configure Staging Environment Secrets on the Python Container Runtime:**
   - Copy `.env.staging.example` values into your container platform's secret manager (do **not** commit `.env.staging` to Git):
     - Generate a strong session secret: `python3 -c "import secrets; print(secrets.token_hex(32))"` → `TMU_CAT_SESSION_SECRET`
     - Generate a strong initial bootstrap password (>= 12 random chars, never `TmuCat!2026`): `python3 -c "import secrets; print(secrets.token_urlsafe(24))"` → `TMU_CAT_DEFAULT_DEMO_PASSWORD`
     - Generate a shared edge-to-origin lock token: `python3 -c "import secrets; print(secrets.token_hex(32))"` → `TMU_CAT_ORIGIN_SHARED_TOKEN`
     - Set `TMU_CAT_ENVIRONMENT=staging`
     - Set `TMU_CAT_REQUIRE_AUTHENTICATED_SESSION=true`
     - Set `TMU_CAT_ALLOW_DEV_ACTOR_HEADER=false`
     - Set `TMU_CAT_STORAGE_BACKEND=r2` and the four `TMU_CAT_R2_*` variables
     - Set `TMU_CAT_DATABASE_URL` to the staging PostgreSQL DSN
     - Set `TMU_CAT_CORS_ORIGINS` to your exact Cloudflare Worker / custom staging origin (wildcard `*` is rejected in staging/production)
   - Note: `Settings.validate_deployment_security()` will **refuse to boot** if `TMU_CAT_ENVIRONMENT=staging` or `production` is started with the default dev session secret, default `TmuCat!2026` bootstrap password, wildcard `*` CORS, unauthenticated mode, dev actor headers enabled, or missing R2 credentials.
4. **Run Non-Destructive Forward Database Migrations:**
   ```bash
   cd backend
   TMU_CAT_DATABASE_URL="postgresql+psycopg://..." ./.venv/bin/alembic upgrade head
   TMU_CAT_DATABASE_URL="postgresql+psycopg://..." ./.venv/bin/alembic current
   ```
   Expected head revision: `0003_enterprise_workflow_and_collaboration (head)`.
5. **Deploy the Cloudflare Gateway Worker & Static SPA:**
   ```bash
   cp cloudflare/wrangler.toml.example cloudflare/wrangler.toml
   # Edit cloudflare/wrangler.toml to set BACKEND_ORIGIN_URL to your Python staging container URL
   npm install --prefix cloudflare/worker
   (cd cloudflare/worker && npx wrangler secret put ORIGIN_SHARED_TOKEN --config ../wrangler.toml --env staging)
   npm run deploy:staging --prefix cloudflare/worker
   ```
6. **Execute the Live 11-Gate Staging Smoke Verification Suite (Synthetic Data Only):**
   ```bash
   TMU_CAT_SMOKE_PASSWORD="<INITIAL_ADMIN_PASSWORD>" \
     ./backend/.venv/bin/python scripts/smoke_test_staging.py \
     --base-url "https://<YOUR_CLOUDFLARE_STAGING_URL>" \
     --expect-postgres \
     --expect-r2 \
     --expect-auth-required
   ```

---

## 5. Multi-Instance Staging Acceptance Checklist

Before approving TMU integration, execute and sign off on every item below in the deployed staging environment:

- [ ] **Health & Admin Diagnostics:** Sign in as `admin@tmu.local` (then immediately rotate password in `/settings` and `/admin`), open `/admin` → **System Diagnostics**, and confirm:
  - `Database Dialect: POSTGRESQL`
  - `Artifact Store: R2` (`Cloudflare R2 (SigV4 + SHA-256)`)
  - Zero `operational_warnings`
- [ ] **Translator Chrome Isolation (`DEF-003`):** Sign in as a Translator (`translator` role) and verify zero database/storage strings appear in the top header and `/admin` returns `403`.
- [ ] **Session Security (`DEF-004`):** Confirm unauthenticated `GET /api/v1/projects` returns `401` and forged `X-TMU-Actor-Id` headers without a valid bearer session are rejected with `401`.
- [ ] **Cross-Instance Persistence & R2 Verification (`DEF-001`):**
  1. Upload a real `.docx` containing headings, merged tables, hyperlinks, headers, footers, and Dari/Pashto/English mixed formatting.
  2. Restart or scale the Python container to 2 replicas (clearing local `/tmp` cache).
  3. Open **Document Preview** and export the translated `.docx` — verify `200 OK` with SHA-256 verification fetched cleanly from Cloudflare R2.
- [ ] **Microsoft Word Desktop Compatibility (`DEF-007`):** Open exported English → Dari (`fa-AF`) and English → Pashto (`ps-AF`) `.docx` files directly in Microsoft Word desktop (Windows/macOS) without any "unreadable content" repair prompt; verify right-to-left paragraph flow (`w:bidi`), right-to-left table column order (`w:bidiVisual`), Complex Script bold/italic rendering (`w:bCs`/`w:iCs`), clickable hyperlinks, and live `PAGE` fields in headers/footers.
- [ ] **Backup & Rollback Readiness:** Take a PostgreSQL snapshot + R2 bucket versioning check prior to any schema upgrade; verify `./scripts/verify_migrations.sh` passes in CI before every release.

---

## 6. Known Limitations & Residual Risk Register

1. **Supported Native Document Formats (v1):**
   - Native structural round-trip extraction and reconstruction currently supports **`.docx` (ECMA-376 WordprocessingML)** plus **XLIFF 1.2**, **TMX 1.4b**, **TBX (ISO 30042)**, and **CSV** glossary interchange.
   - **Supported natively:** `.docx`, `.xlsx`, `.pptx`, `.html`/`.htm`, `.xml`, `.md`/`.markdown`, `.json`, `.pdf` (native/OCR/hybrid extraction), `.idml` (InDesign structural round-trip; layout preflight happens in InDesign), `.xlf`/`.xliff` (OASIS XLIFF 1.2 bilingual interchange, import + export), and `.yml`/`.yaml` (Vue i18n / Rails locale dictionaries). **Not yet supported:** legacy binary Office (`.doc`/`.xls`/`.ppt`), FrameMaker/Quark-class sources — convert those to a modern format prior to upload.
2. **Complex Word Authoring Constructs:**
   - Tracked deletions (`<w:del>`) are intentionally skipped (with `TRACKED_CHANGES_PRESENT` warning) while tracked insertions (`<w:ins>`) are extracted as visible text; translators/PMs should still "Accept All Changes" in Word before uploading legal originals when possible.
   - OMML mathematical formulas (`<m:oMath>`) are protected as atomic `<xN/>` inline tags so equations cannot be corrupted, and embedded Excel chart XML parts (`word/charts/*.xml`) emit `UNTRANSLATED_EMBEDDED_CHART` warnings rather than being silently ignored.
3. **Synchronous Upload Processing Ceiling:**
   - Document ingestion currently executes synchronously within the upload request (25 MiB upload cap, ~2s for 1,200 segments). Documents >5,000 segments or batch multi-file ZIP uploads should move to Cloudflare Queues in Phase 2.
4. **Initial Seeded Accounts:**
   - `seed_default_identities` creates initial standalone accounts (`admin@tmu.local`, `pm@tmu.local`, `translator@tmu.local`, `reviewer@tmu.local`) using `TMU_CAT_DEFAULT_DEMO_PASSWORD`. In staging/production, set a strong `TMU_CAT_DEFAULT_DEMO_PASSWORD` before first boot and deactivate unused demo accounts via `/admin`.
