# VeritasCAT — Phase 6: Isolated Cloud Staging Acceptance Report

## PHASE 6 STAGING ACCEPTANCE DECISION

- **Current Decision:** **`NO-GO — Interim Gate 0 Hold`** *(Completed read-only checks `PS-RO-01` through `PS-RO-05` and Gates `G0-01`, `G0-02`, `G0-03a`, `G0-03b`, `G0-04`, `G0-05`, and `G0-07` — with `G0-07` limited to the `2026-11-09` dashboard usage snapshot and account-scope caveats — remain `PASS`, and **`SEC-RISK-DB-ROLE-01`** is now **`ACCEPTED (BOUNDED EXCEPTION — ISOLATED STAGING ONLY)`** by the **Project Owner** on **`2026-11-09`**. However, Gate 0 remains **`NO-GO`** because: (1) **`SEC-HOLD-01` (`HOLD`)** — mandatory rotation and verification of the previously exposed `neondb_owner` database credential remain outstanding and are **not** waived, and (2) **`G0-06` (`BLOCKED`)** — MFA startup-enforcement hardening (`TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY` absent / defaulting to `false`) remains outstanding. `SEC-RISK-DB-ROLE-01` acceptance does **not** authorize Part B; all write-enabled acceptance tests remain **strictly unauthorized**.)*
- **Assessment Stage:** Gate 0 Reassessment — **Revision 8 (`2026-11-09`)** *(Security assessment of retaining existing Neon owner role `neondb_owner` on `tmu-cat-staging` (`production` branch / database `neondb`) and recording of the Project Owner's `2026-11-09` bounded formal residual-risk acceptance for `SEC-RISK-DB-ROLE-01`, while preserving `SEC-HOLD-01` `HOLD`, `G0-06` `BLOCKED`, mandatory pre-production/Phase 13 role separation, `NO-GO — Interim Gate 0 Hold`, and Part B `UNAUTHORIZED`)*
- **Evaluated Application Release Baseline (`main`):** `75eae8c96f6c8a59e9911ae446043ffdde2988e8` (merging PR #20 tip `97288c8a1c2a6e887f938ad7e102ece150aafefa`; current `main` HEAD `e667a79ec91496991153ad343f256596b4ef6b52` adds documentation-only PR #21)
- **Active Session Branch:** `arena/ab476219-vertias-cat-new` (documentation-only update; zero application code, test, migration, configuration, secret, environment-variable, database-role, cloud, deployment, PR, or Git history changes)
- **Approved Staging Architecture Scope:** Cloudflare Pages Free (`https://tmu-cat-staging-frontend.pages.dev`) + Render Free Docker Web Service (`https://vertias-cat-staging-api.onrender.com`, **no persistent disk**) + Dedicated Neon Free PostgreSQL (`tmu-cat-staging` project, `production` branch, database `neondb`) + Cloudflare R2 Standard Storage (`tmu-cat-staging-artifacts`, prefix `tmu-cat-staging/`). Vercel is **not** part of the approved deployment architecture and is out of scope.
- **Production Readiness & Phase 13 Status:** **NOT PRODUCTION-READY.** Separate migration and runtime database credentials remain **mandatory** before production readiness or Phase 13 TMU/ANP integration, which remains **strictly unauthorized**. Zero production TMU, ANP, or legacy VeritasCAT systems, credentials, domains, or data were accessed or modified.

### Mandatory Security Hold, Bounded Role Exception & Render Restart Caution (`SEC-HOLD-01` Active; `SEC-RISK-DB-ROLE-01` Bounded Exception)

1. **Neon `neondb_owner` Credential Rotation Precondition (`SEC-HOLD-01` — `HOLD`, Outstanding & Not Waived):**
   - The database credential for `neondb_owner` was previously exposed in conversation during verification and **remains subject to mandatory credential-rotation requirements until rotation is executed and verified**.
   - **Formal acceptance of `SEC-RISK-DB-ROLE-01` does NOT waive or relax credential rotation.** Rotating that exposed password remains a mandatory security precondition before authorizing Part B or executing any write-enabled acceptance test.
   - In accordance with strict secret-hygiene controls, **this report neither reproduces the exposed credential nor requests any replacement secret**.
2. **Bounded Residual-Risk Exception for `neondb_owner` (`SEC-RISK-DB-ROLE-01` — `ACCEPTED (BOUNDED EXCEPTION — ISOLATED STAGING ONLY)`):**
   - On **`2026-11-09` (UTC)**, the **Project Owner** recorded formal residual-risk acceptance for temporary use of `neondb_owner` **solely inside the isolated `tmu-cat-staging` environment** (`production` branch / database `neondb`) as an **acknowledged exception to least-privilege practice — NOT a security-equivalent alternative** — restricted strictly to **synthetic data only** (no production, ANP, TMU, client, or personal data; Section 1.4.1).
   - This exception **does NOT waive `SEC-HOLD-01` credential rotation**, **does NOT waive `G0-06` MFA startup-enforcement hardening**, **does NOT remove the mandatory requirement for separate migration and runtime credentials before production readiness or Phase 13 integration**, and **does NOT authorize Part B write-enabled tests**.
3. **Do NOT Edit Render Environment Variables or Restart Render Prematurely:**
   - Inspection of `Dockerfile`, `scripts/render_start.sh`, `backend/app/main.py`, and `backend/app/db/session.py` confirms that **every Render environment-variable update, service restart, redeploy, or cold-start wakeup automatically runs `alembic upgrade head` and `db_manager.initialize_for_runtime()`** (executing database DDL/DML checks and bootstrap identity `INSERT`/`UPDATE` commits against `TMU_CAT_DATABASE_URL`).
   - **Do NOT modify Render environment variables or restart the Render service until the `neondb_owner` credential-rotation procedure (`SEC-HOLD-01`), verified staging database target (`tmu-cat-staging` / `production` branch / `neondb`), `G0-06` hardening change, and explicit maintenance authorization are executed together.**

---

## 1. Verified Phase 6 Evidence & Infrastructure Findings (`2026-11-09`)

### 1.1 Git Release Baseline & P0-B Merge Ancestry (`G0-01` — `PASS`)

| Verification Check | Expected | Verified Evidence | Verdict |
| :--- | :--- | :--- | :---: |
| **Repository & Branch** | `translationsanp-netizen/Vertias_CAT_New` (`main`) | Checked out on `arena/ab476219-vertias-cat-new` branched from `main` (`e667a79ec91496991153ad343f256596b4ef6b52`, documentation-only merge over `75eae8c96f6c8a59e9911ae446043ffdde2988e8`) | **`PASS`** |
| **Evaluated Runtime Baseline Commit** | `75eae8c96f6c8a59e9911ae446043ffdde2988e8` | Zero application code, migration, or test commits since `75eae8c96f6c8a59e9911ae446043ffdde2988e8` | **`PASS`** |
| **PR #17 (`P0-B WP-1`: Session & Security Audit)** | Ancestor of `origin/main` | `973ea53af4d09466eabe6d28d1f6830a35bdcea4` (`2026-11-07T07:11:00Z`) — `git merge-base --is-ancestor` verified | **`PASS`** |
| **PR #18 (`P0-B WP-2`: Login Abuse Protection)** | Ancestor of `origin/main` | `6834587cc7eb979f47e0ac897486bf5cd0f18c5d` (`2026-11-07T10:33:12Z`) — `git merge-base --is-ancestor` verified | **`PASS`** |
| **PR #19 (`P0-B WP-3`: Password Policy & Reset Outbox)** | Ancestor of `origin/main` | `3315e111ae8d3618df309040e7d8f405dfeadb97` (`2026-11-08T08:45:17Z`) — `git merge-base --is-ancestor` verified | **`PASS`** |
| **PR #20 (`P0-B WP-4` + `WP4-F01` / `WP4-F02`: Enterprise MFA)** | `origin/main` HEAD | `75eae8c96f6c8a59e9911ae446043ffdde2988e8` (`2026-11-08T10:34:21Z`, merging `97288c8a1c2a6e887f938ad7e102ece150aafefa`) — verified | **`PASS`** |
| **Package & Schema Versions** | Recorded from baseline | `tmu-cat-backend` `1.0.0`; `tmu-cat-frontend` `1.0.0`; Alembic head `0012_p0b_wp4_enterprise_mfa` (`0001`–`0012`, `42` ORM/migration user tables + `alembic_version` = `43` PostgreSQL `public` tables) | **`PASS`** |

### 1.2 Summary of Completed Read-Only Operator Verification Checks (`2026-11-09` — All `PASS`)

| Check ID | Scope | Verified Evidence (`2026-11-09`) | Verdict |
| :--- | :--- | :--- | :---: |
| **`PS-RO-01`** | Required environment-variable presence & format preflight | Verified presence and structural format of required staging session variables: PostgreSQL DSN (`sslmode='require'`, non-empty DB name), account-level HTTPS R2 S3 endpoint URL without bucket path suffix, bucket `tmu-cat-staging-artifacts`, and object prefix `tmu-cat-staging/`. | **`PASS`** |
| **`PS-RO-02`** | Live Render release, OpenAPI, auth (`401`) & method (`405`) checks | **23/23 checks passed:** `1` `/api/v1/health` check (`200`), `1` `/api/openapi.json` check (`19` P0-B routes + `WP4-F01` `scope` schema), `17` protected endpoint probes returning `401 AUTHORIZATION_DENIED`, and `4` public `POST`-only method checks returning `405` (`Allow: POST`). | **`PASS`** |
| **`PS-RO-03`** | Canonical Cloudflare Pages bundle & CORS alignment | Canonical Pages bundle (`https://tmu-cat-staging-frontend.pages.dev`) contains the Render API URL (`https://vertias-cat-staging-api.onrender.com`); canonical Pages `OPTIONS` preflight succeeds (`HTTP 200` with matching `Access-Control-Allow-Origin`); untrusted origin receives no `ACAO` header. | **`PASS`** |
| **`PS-RO-04`** | Dedicated Neon staging PostgreSQL read-only audit | Retained valid dedicated Neon staging DB evidence: `transaction_read_only=on`, Alembic revision `0012_p0b_wp4_enterprise_mfa`, `42` expected user tables (`43` `public` tables with `alembic_version`), and single canonical `tmu-standalone` organisation. | **`PASS`** |
| **`PS-RO-05`** | Cloudflare R2 signed read-only `ListObjectsV2` check | Signed SigV4 read-only `GET ?list-type=2&max-keys=5&prefix=tmu-cat-staging/` against `tmu-cat-staging-artifacts` succeeded with all returned keys scoped to `tmu-cat-staging/`; zero object writes performed. | **`PASS`** |

### 1.3 Live Render Service & Canonical Cloudflare Pages Frontend (`G0-02`, `G0-03a`, `G0-03b` — `PASS`)

1. **Render Staging Backend (`https://vertias-cat-staging-api.onrender.com`):**
   - `/api/v1/health` (`1` check) returns `200 OK` with `"status": "healthy"`, `"environment": "staging"`, `"database_dialect": "postgresql"`, and `"storage_backend": "r2"`.
   - `/api/openapi.json` (`1` check) exposes all `19` expected P0-B authentication, session, password-reset, MFA, and security-audit routes plus the exact `75eae8c` (`WP4-F01`) nullable `maxLength: 256` schema on `MfaStepUpChallengeRequest.scope`.
   - All **17 actor-protected endpoint probes** (`5 GET + 1 DELETE + 2 empty-body POST + 8 JSON POST + 1 JSON PUT` with valid synthetic payloads and forged `X-TMU-Actor-Id` headers) returned **`401 AUTHORIZATION_DENIED`** (zero `422` validation short-circuits).
   - All **4 public `POST`-only entry-point method checks** (`DELETE` on `/api/v1/auth/login`, `/api/v1/auth/login/mfa`, `/api/v1/auth/password-reset/request`, and `/api/v1/auth/password-reset/confirm`) returned **`405 Method Not Allowed`** with zero DB writes (`1 + 1 + 17 + 4 = 23` total checks).
2. **Canonical Cloudflare Pages Frontend (`https://tmu-cat-staging-frontend.pages.dev`):**
   - GitHub check run on `75eae8c96f6c8a59e9911ae446043ffdde2988e8` (`tmu-cat-staging-frontend`, deployment `e3c24273-53dc-40cf-ad1d-3926cc7c31c4`) completed `success`.
   - `PS-RO-03` (`PASS`) confirmed the compiled Pages bundle embeds `https://vertias-cat-staging-api.onrender.com`, canonical CORS preflight returns `HTTP 200` with `Access-Control-Allow-Origin: https://tmu-cat-staging-frontend.pages.dev`, and untrusted origins receive no `Access-Control-Allow-Origin` header.

### 1.4 Dedicated Neon Staging Database Evidence (`G0-04` — `PASS`), `neondb_owner` Role Security Assessment & Credential-Rotation Hold

- **Recorded Neon Project, Branch, Database & Role Inventory:**
  - **Neon Project:** `tmu-cat-staging` (dedicated isolated standalone staging project; zero production TMU, ANP, or legacy VeritasCAT overlap).
  - **Neon Branch:** `production` *(Neon's default primary branch name inside the isolated `tmu-cat-staging` project — not a production environment)*.
  - **Database & Role Listing:** The `production` branch currently lists **only a single PostgreSQL role, `neondb_owner`**, which **owns database `neondb`**. The operator has expressed a preference to retain `neondb_owner` for isolated staging rather than creating a separate runtime application role.
- **Retained Valid Read-Only Database Evidence (`PS-RO-04` — `PASS`):**
  - Verified strictly under read-only transaction enforcement (`transaction_read_only=on`, zero database writes): Alembic revision **`0012_p0b_wp4_enterprise_mfa`**, all **`42` expected user tables** (`43` `public` tables including `alembic_version`), and the single canonical **`tmu-standalone`** organisation (`00000000-0000-4000-8000-000000000001`).
- **Active Credential-Exposure Security Hold (`SEC-HOLD-01` — `HOLD`):**
  - The database credential for `neondb_owner` was previously exposed in conversation and **remains subject to mandatory credential rotation until rotation is completed and verified** in both Neon and Render (`TMU_CAT_DATABASE_URL`).

#### 1.4.1 Security Assessment of Using `neondb_owner` for the Isolated Staging Application (`SEC-RISK-DB-ROLE-01`)

1. **Non-Equivalence to Least Privilege (Explicit Risk Statement):**
   - **Using `neondb_owner` as the live application database role is NOT equivalent to least privilege and DOES carry material security risk.**
   - In Neon PostgreSQL, `neondb_owner` owns database `neondb`, schema `public`, and all `43` tables, and holds Neon's elevated `neon_superuser` privileges (`CREATEDB`, `CREATEROLE`, `BYPASSRLS`, extension management, and unrestricted DDL/DML).
2. **Migration & Startup Privilege Requirements vs Runtime Over-Privilege:**
   - **Why DDL Privileges Are Currently Exercised at Container Startup:** Under baseline `75eae8c`, Render supplies a **single** `TMU_CAT_DATABASE_URL` to the container. On every deploy, restart, or cold-start wakeup, `scripts/render_start.sh` executes `alembic upgrade head` (requiring DDL/ownership rights across migrations `0001`–`0012`) and `backend/app/db/session.py:78–128, 276–287` (`initialize_for_runtime`) executes `Base.metadata.create_all`, `CREATE EXTENSION IF NOT EXISTS pg_trgm`, and six `CREATE INDEX IF NOT EXISTS ...` statements before `uvicorn` serves requests. Because all `42` tables are owned by `neondb_owner`, an unprivileged DML-only role could not run future migrations, alter `neondb_owner`-owned tables/indexes, or create extensions unless migration/startup DDL credentials were separated from runtime DML credentials.
   - **Specific Security Risks of Running Live HTTP Traffic as `neondb_owner`:**
     - **Unrestricted Destructive & Schema-Mutation Blast Radius:** Any SQL injection defect, unsafe query path, compromised Python dependency, or container compromise in the Render web service could execute `DROP TABLE`, `TRUNCATE`, `ALTER TABLE`, schema replacement, or role/grant changes across the entire `neondb` staging database.
     - **No Database-Layer Append-Only Enforcement on Security & Audit Tables:** Because `neondb_owner` owns `auth_security_events` and `audit_events`, PostgreSQL privilege controls cannot prevent the application connection from modifying, deleting, or truncating security audit logs (`UPDATE`/`DELETE`/`TRUNCATE` remain permitted at the DB role layer).
     - **Row-Level Security Bypass (`BYPASSRLS`):** Roles with `BYPASSRLS` / table ownership bypass PostgreSQL RLS policies unless explicitly constrained (`FORCE ROW LEVEL SECURITY` + `NOBYPASSRLS`). Tenant isolation in VeritasCAT currently relies on application-layer `organisation_id` scoping (`tmu-standalone` only in staging).
     - **Shared Admin/Runtime Credential Surface:** Reusing one owner role across migrations, live web traffic, and operator diagnostics means any credential leak exposes full administrative control of `neondb` (as occurred in `SEC-HOLD-01`).
3. **Recorded Formal Residual-Risk Acceptance & Explicit Boundaries (`SEC-RISK-DB-ROLE-01` — `ACCEPTED (BOUNDED EXCEPTION — ISOLATED STAGING ONLY)`):**
   - **Accepting Authority:** **`Project Owner`** *(role-based acceptance recorded directly per Project Owner instruction in this Phase 6 review session; no individual personal name, handle, or external sign-off identifier was supplied, and none is invented).*
   - **Acceptance Date:** **`2026-11-09` (UTC)**.
   - **Scope & Mandatory Boundaries of Acceptance:**
     1. **Environment Restriction:** Temporary use of Neon `neondb_owner` is accepted **only** for the isolated `tmu-cat-staging` environment (`production` branch / database `neondb`).
     2. **Acknowledged Least-Privilege Exception:** This is an **acknowledged exception to least-privilege practice**, **not** a security-equivalent alternative to a dedicated least-privilege runtime application role.
     3. **Synthetic-Only Data Restriction:** **Synthetic data only**; **no** production, ANP, TMU, client, or personal data/PII may be stored or processed in `tmu-cat-staging` / `neondb` (alongside mandatory `sslmode=require` transport encryption and `conn.read_only = True` / `BEGIN READ ONLY` enforcement on diagnostic inspections).
     4. **Mandatory Credential Rotation Not Waived (`SEC-HOLD-01` = `HOLD`):** Rotation and verification of the previously exposed `neondb_owner` credential remain **outstanding and are NOT waived**.
     5. **MFA Startup-Enforcement Hardening Still Outstanding (`G0-06` = `BLOCKED`):** `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY` (absent / defaulting to `false`) remains **outstanding** and is **not** waived by this acceptance.
     6. **Mandatory Pre-Production & Phase 13 Role Separation:** Separate privileged migration/DDL credentials and dedicated least-privilege runtime DML credentials (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`, no DDL, and append-only audit grants where applicable) remain **mandatory before production readiness or Phase 13 integration**.
     7. **Part B Write-Enabled Tests Remain Unauthorized:** **This acceptance does NOT authorize Part B write-enabled tests** (and no unstated approvals are implied). Completed read-only checks (`PS-RO-01`–`PS-RO-05`, zero writes) remain strictly distinct from write-enabled acceptance testing (`Part B`, still **`UNAUTHORIZED — DO NOT EXECUTE`**).

### 1.5 Infrastructure Plans, Render Ephemeral Filesystem & Verified Cloudflare R2 Configuration and Standard-Storage Usage (`G0-05` — `PASS`; `G0-07` — `PASS`)

1. **Operator-Confirmed Free Plans:**
   - The operator confirmed that **Render**, **Neon**, and **Cloudflare** (Pages & R2) are on **free plans** (zero Redis services provisioned; Vercel out of scope).
2. **Render Free No-Persistent-Disk Limitation & Ephemeral Local Filesystem Behavior:**
   - **Render Free does not provide persistent disks** (unlike the paid Starter disk example in `render.yaml`).
   - In staging (`TMU_CAT_STORAGE_BACKEND=r2`), the application uses **Cloudflare R2 (`R2ArtifactStore` in `backend/app/storage/artifacts.py`) as authoritative artifact storage**, paired with **temporary local quarantine** (`stage_bytes` upload/inspection staging before SHA-256 verification and R2 promotion) and a **bounded, rebuildable local read-through cache** (`TMU_CAT_STORAGE_ROOT`, e.g. `/tmp/tmu_cat_r2_cache`, 128 MiB default LRU cap).
   - **Explicit Persistence Boundary:** **Local files written inside the Render container do NOT survive Render instance replacement, spin-down/cold-start replacement, redeployment, or service restart.** Only promoted objects committed to Cloudflare R2 (under `tmu-cat-staging/`) and relational rows committed to the dedicated Neon PostgreSQL database persist across container lifecycles; local cache entries are rebuilt on demand from R2 (with SHA-256 verification on read), while any in-flight temporary quarantine upload interrupted by an instance restart is lost and must be re-uploaded.
3. **Verified Cloudflare R2 Configuration (`G0-05` — `PASS`):**
   - **Bucket:** `tmu-cat-staging-artifacts`
   - **Storage Class:** **`Standard`** (confirmed in Cloudflare Dashboard)
   - **Key Prefix:** `tmu-cat-staging/`
   - **Public `r2.dev` Development URL:** **Disabled** (verified in Cloudflare Dashboard)
   - **Custom R2 Domains:** **None configured** (verified in Cloudflare Dashboard)
   - **Account ID Alignment:** **Cloudflare Account ID matches the configured `TMU_CAT_R2_ENDPOINT_URL`**
   - **Read-Only Access & Prefix Enforcement:** Verified via signed `PS-RO-05` `ListObjectsV2` check (`PASS`, zero object writes).
4. **Cloudflare R2 Dashboard Usage Snapshot Observed on `2026-11-09` vs Standard Monthly Free Allowances (`G0-07` — `PASS`, Limited to Snapshot & Scope Caveat):**

   | R2 Dashboard Metric (`tmu-cat-staging-artifacts`, Standard Storage) | Dashboard Usage Snapshot Observed on `2026-11-09` | Standard Monthly Free Allowance | Point-in-Time Allowance Comparison |
   | :--- | :---: | :---: | :--- |
   | **Average storage** | **`2.32 MB`** | **`10 GB-month`** | **Comfortably within allowance** (~`0.023%` of monthly free cap at observation time) |
   | **Data retrieved** | **`0 B`** | No data-retrieval fee on Standard storage (`$0` egress) | **Zero retrieval volume / zero retrieval charge** |
   | **Class A operations** *(writes, lists, bucket/object mutations)* | **`10`** | **`1,000,000` (`1 million`) / month** | **Comfortably within allowance** (`0.001%` of monthly free cap at observation time) |
   | **Class B operations** *(reads, `HEAD`/`GET` metadata & object fetches)* | **`27`** | **`10,000,000` (`10 million`) / month** | **Comfortably within allowance** (`0.00027%` of monthly free cap at observation time) |
   | **Request distribution** | **`15`** | *Informational dashboard metric only (not a separate billing allowance)* | Recorded for completeness; billed exclusively via Class A / Class B operation counts above |

   - **Snapshot Scope & Account-Level Allowance Caveat:** The R2 figures above (`2.32 MB` average storage, `0 B` retrieved, `10` Class A operations, `27` Class B operations, and informational request distribution `15`) constitute a **dashboard usage snapshot observed on `2026-11-09`** in the Cloudflare Dashboard; **the exact billing-period start and end dates were not independently recorded**. Accordingly, this assessment is a **point-in-time comparison** against Cloudflare R2's Standard monthly free allowances (`10 GB-month` storage, `1 million` Class A operations, and `10 million` Class B operations) — **not a full-month consumption projection and not a complete billing-period audit**. Furthermore, Cloudflare R2 free allowances **aggregate across all Standard-storage buckets in the owning Cloudflare account**, so R2 usage **must be monitored before and during any future authorized write-enabled testing**.

### 1.6 Runtime Security & Hardening Reconciliation (`G0-06` — `BLOCKED` on Unresolved MFA Startup-Enforcement Hardening)

1. **Password-Reset Delivery — Verified Disabled in Render (`PASS` Within `G0-06`):**
   - **Render Dashboard Metadata Check (`2026-11-09`):** Confirmed that **`TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND` and `TMU_CAT_PASSWORD_RESET_URL_TEMPLATE` are both absent** in Render's service environment.
   - **Effective Runtime Behavior:** In `backend/app/config.py:230, 456–459`, the default `TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND="auto"` resolves fail-closed to **`"disabled"`** in hardened `staging` (`TMU_CAT_ENVIRONMENT="staging"`).
   - **SMTP Requirement Status:** **No SMTP delivery is configured or required while password-reset delivery remains `disabled`** (`backend/app/config.py:953–969`).
2. **MFA Envelope Encryption — Keyring Configured vs Startup Enforcement Inactive (Sole Remaining `G0-06` Blocker):**
   - **Verified Configured:** The MFA AES-256-GCM encryption keyring (`TMU_CAT_MFA_ENCRYPTION_KEYS`) and active key version **`v1`** (`TMU_CAT_MFA_ENCRYPTION_ACTIVE_KEY_VERSION=v1`) are configured and validated (`backend/app/config.py:648–749`).
   - **Unresolved Hardening (`TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY`):** `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY` remains **absent** and defaults to **`False`** (`backend/app/config.py:249`). The WP-4 enterprise MFA architecture recommends setting `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY=true` in staging and production so startup fails closed immediately if the keyring is ever missing or cleared, even before the first user enrolls an authenticator. **Mandatory startup fail-closed enforcement is NOT currently active**, keeping `G0-06` **`BLOCKED`**.

---

## 2. Reconciled Gate 0 Readiness Matrix (Revision 8 — `2026-11-09`)

| Gate ID | Verification Requirement | Status | Verified Evidence & Remaining Requirement |
| :--- | :--- | :---: | :--- |
| **G0-01** | Release baseline `75eae8c96f6c8a59e9911ae446043ffdde2988e8` & PRs #17–#20 ancestry | **`PASS`** | Runtime baseline `75eae8c96f6c8a59e9911ae446043ffdde2988e8` & PRs #17–#20 merge commits verified (`main` `e667a79` adds doc-only PR #21). |
| **G0-02** | Canonical Cloudflare Pages frontend (`https://tmu-cat-staging-frontend.pages.dev/`) | **`PASS`** | Deployment `e3c24273-53dc-40cf-ad1d-3926cc7c31c4` (`75eae8c`) live on canonical alias; **`PS-RO-03` (`PASS`)** confirmed compiled bundle contains `https://vertias-cat-staging-api.onrender.com`. |
| **G0-03a** | Render release identity (`75eae8c`), `/api/v1/health`, OpenAPI routes & unauthenticated `GET` `401` | **`PASS`** | Verified via `/api/v1/health` (`200`), `/api/openapi.json` (`19` P0-B routes + `WP4-F01` `scope` schema), `/login` WP-4 UI, and unauthenticated `GET` `401` JSON responses. |
| **G0-03b** | Non-`GET` unauthenticated `401` (`POST`/`PUT`/`DELETE` with valid schemas) & `405` method checks | **`PASS`** | **`PS-RO-02` (`PASS`, `2026-11-09`):** `23/23` checks passed (`1` health + `1` OpenAPI + `17` protected `401` probes + `4` public `POST`-only `405` method checks; zero writes). |
| **G0-04** | Neon staging DB identity, exclusive staging isolation, startup migration audit & `0012` (`42` tables) check | **`PASS`** | **`PS-RO-04` (`PASS`, read-only):** Dedicated Neon project `tmu-cat-staging` (`production` branch, database `neondb`, sole role `neondb_owner`) verified at `0012_p0b_wp4_enterprise_mfa` with `42` expected user tables and single canonical `tmu-standalone` org (`transaction_read_only=on`). *(Credential rotation & owner-role risk acceptance tracked under **`SEC-HOLD-01`** and **`SEC-RISK-DB-ROLE-01`**.)* |
| **G0-05** | R2 bucket ownership, Dashboard-verified `r2.dev`/custom-domain privacy & `tmu-cat-staging/` prefix | **`PASS`** | **`PS-RO-05` (`PASS`, `2026-11-09`) + Cloudflare Dashboard verification:** Bucket `tmu-cat-staging-artifacts` (`Standard` storage), prefix `tmu-cat-staging/`, `r2.dev` public URL disabled, zero custom R2 domains, Account ID matches R2 endpoint, and signed read-only `ListObjectsV2` passed with zero writes. |
| **G0-06** | Render runtime security env vars, MFA encryption enforcement & password-reset delivery configuration | **`BLOCKED`** | **Verified:** `PS-RO-01` & `PS-RO-03` `PASS`; MFA keyring (`TMU_CAT_MFA_ENCRYPTION_KEYS`) and active version `v1` configured; Render Dashboard check (`2026-11-09`) confirmed `TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND` and `TMU_CAT_PASSWORD_RESET_URL_TEMPLATE` are both absent (`auto` resolves to `disabled` in `staging`; no SMTP configured or required while disabled). **Unresolved:** `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY` is absent and defaults to `false` (startup enforcement **not** active). **Do not edit Render env vars until `SEC-HOLD-01` rotation & restart authorization are established.** |
| **G0-07** | Free-plan confirmation, Render ephemeral-disk boundary, zero-Redis & R2 Standard free-allowance check | **`PASS`** | **Verified (limited to observed snapshot & scope caveat):** Render, Neon, and Cloudflare confirmed on free plans; Render Free has no persistent disk (R2 authoritative + ephemeral local quarantine/rebuildable cache); zero Redis; Vercel out of scope; `tmu-cat-staging-artifacts` uses **Standard storage**, and the **dashboard usage snapshot observed on `2026-11-09`** (`2.32 MB` avg storage, `0 B` retrieved, `10` Class A ops, `27` Class B ops; informational request distribution `15`) is comfortably within the Standard monthly free allowances (`10 GB-month`, `1M` Class A, `10M` Class B) on a **point-in-time comparison** *(exact billing-period start/end dates were not independently recorded; not a full-month projection or billing-period audit; free allowances aggregate across all Standard-storage buckets in the account and usage must be monitored before write-enabled testing)*. |
| **SEC-HOLD-01** | Mandatory rotation of previously exposed `neondb_owner` database credential | **`HOLD`** | **Mandatory Security Precondition (Outstanding & Not Waived):** The `neondb_owner` credential exposed in conversation has **not yet been rotated and verified** (`SEC-RISK-DB-ROLE-01` does not waive rotation); rotation across Neon (`tmu-cat-staging` / `production` branch) and Render `TMU_CAT_DATABASE_URL` under authorized restart control is required before any write-enabled acceptance test. |
| **SEC-RISK-DB-ROLE-01** | Residual-risk exception & compensating controls for temporary `neondb_owner` usage in isolated staging | **`ACCEPTED (BOUNDED EXCEPTION)`** | **Formally Accepted for Isolated Staging Only (`2026-11-09` UTC by `Project Owner`, role-level authority; no individual identity invented):** Acknowledged exception to least-privilege practice (not security-equivalent) strictly for `tmu-cat-staging` (`production` branch / `neondb`) with synthetic data only (no production, ANP, TMU, client, or personal data). **Does NOT waive `SEC-HOLD-01` credential rotation or `G0-06` MFA hardening, does NOT authorize Part B write-enabled tests, and requires separate migration and runtime credentials before production readiness or Phase 13 integration.** |

*(Read-only Gate 0 checks `PS-RO-01`–`PS-RO-05` are complete and `SEC-RISK-DB-ROLE-01` is recorded as a bounded staging exception, whereas **Part B / Gates 1–8 write-enabled acceptance tests** remain **`NOT EXECUTED / UNAUTHORIZED`** behind `SEC-HOLD-01`, `G0-06`, and separate explicit write approval.)*

---

## 3. Technical Audit & Revision History (Revisions 2–8)

### 3.1 Automatic Database Migration & Startup Writes During Render Deployment or Restart (`CRITICAL`)

Code audit of `Dockerfile`, `scripts/render_start.sh`, `backend/alembic.ini`, `backend/migrations/env.py`, `backend/app/config.py`, `backend/app/main.py`, and `backend/app/db/session.py` establishes the exact container startup behavior:

1. **`alembic upgrade head` Runs Automatically on Every Container Boot/Deploy/Restart:**
   - `Dockerfile:41` sets `CMD ["/app/scripts/render_start.sh"]`.
   - `scripts/render_start.sh:2,12–16` runs under `set -euo pipefail`:
     ```bash
     echo "==> Running Alembic database migrations..."
     alembic upgrade head
     echo "==> Starting TMU CAT Studio on 0.0.0.0:${PORT:-8000}..."
     exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
     ```
2. **FastAPI `lifespan` Also Performs Automatic Startup DDL/DML Writes:**
   - `backend/app/main.py:139–141` invokes `db_manager.initialize_for_runtime(create_tables_if_missing=True)` (`backend/app/db/session.py:276–287`), executing `Base.metadata.create_all`, `ensure_search_indexes`, `seed_default_identities` (`INSERT`/`UPDATE` + `session.commit()` for `tmu-standalone` and the 5 bootstrap accounts), and `validate_runtime_mfa_startup_state`.
3. **Operational Implication for `SEC-HOLD-01` & `G0-06`:**
   - Updating `TMU_CAT_DATABASE_URL` (for credential rotation) or setting `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY=true` on Render triggers a container restart that immediately executes `render_start.sh` and `initialize_for_runtime()`. Therefore, all Render environment updates must be sequenced inside a single operator-authorized maintenance step once the rotated Neon credential and dedicated staging database target are ready.

---

### 3.2 `PS-RO-02` Request Payload Schema, Auth Dependency-Order & 23-Check Accounting (`VERIFIED PASS`)

- **Schema-Valid Payloads Required:** HTTP `422` (`RequestValidationError`) proves only schema failure and is never accepted as authentication proof. In particular, `/api/v1/auth/mfa/enrollment/start` and `/api/v1/auth/mfa/enrollment/confirm` validate their Pydantic body before calling `resolve_actor(...)` when `challenge_token` is `None`.
- **Zero-Write Method Probes on Public `POST` Entry Points:** `/api/v1/auth/login`, `/api/v1/auth/login/mfa`, `/api/v1/auth/password-reset/request`, and `/api/v1/auth/password-reset/confirm` write rate-limit/audit rows on `POST`, so `PS-RO-02` probes them via `DELETE` → `405 Method Not Allowed` (`Allow: POST`) as route/method registration proof only.
- **Verified 23-Check Breakdown (`2026-11-09`):**

| Endpoint | Probe Method | Pydantic Request Schema | Auth Check Location | Valid Synthetic Probe Input | Verified HTTP Status (`PS-RO-02`) |
| :--- | :---: | :--- | :--- | :--- | :--- |
| `/api/v1/health` | `GET` | None | Public health endpoint | None | **`200` (`healthy`, `staging`, `postgresql`, `r2`)** |
| `/api/openapi.json` | `GET` | None | Public OpenAPI schema | None | **`200` (`19` P0-B routes + `WP4-F01` `scope` schema)** |
| `/api/v1/auth/sessions?limit=10&offset=0` | `GET` | Query (`limit`, `offset`) | `Depends(get_actor)` | Query params + forged `X-TMU-Actor-Id` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/admin/security-audit?limit=10&offset=0` | `GET` | Query (`limit`, `offset`) | `Depends(get_actor)` | Query params + forged `X-TMU-Actor-Id` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/mfa/status` | `GET` | None | `Depends(get_actor)` | Forged `X-TMU-Actor-Id` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/admin/mfa-policy` | `GET` | None | `Depends(get_actor)` | Forged `X-TMU-Actor-Id` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/projects?limit=10&offset=0` | `GET` | Query (`limit`, `offset`) | `Depends(get_actor)` | Query params + forged `X-TMU-Actor-Id` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/sessions/00000000-0000-4000-8000-000000000099` | `DELETE` | Path `session_id` | `Depends(get_actor)` | Synthetic UUID path param | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/sessions/revoke-others` | `POST` | None | `Depends(get_actor)` | Empty body (no body model) | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/logout` | `POST` | None | `Depends(get_actor)` | Empty body (no body model) | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/admin/users/00000000-0000-4000-8000-000000000099/revoke-sessions` | `POST` | `AdminRevokeUserSessionsRequest` | `Depends(get_actor)` | `{"reason": "synthetic-readonly-auth-probe"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/password/change` | `POST` | `ChangePasswordRequest` (`StrictStr` fields) | `Depends(get_actor)` | `{"current_password": "SyntheticProbeCurrentPhrase_0001", "new_password": "SyntheticProbeReplacementPhrase_0002"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/mfa/challenge` | `POST` | `MfaStepUpChallengeRequest` | `Depends(get_actor)` | `{"current_password": "SyntheticProbeCurrentPhrase_0001", "code": "000000", "scope": "mfa_enroll"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/mfa/enrollment/start` | `POST` | `MfaEnrollmentStartRequest` | Handler body `resolve_actor` *(when `challenge_token` is `None`)* | `{"step_up_token": "tmucat_mfas_synthetic_probe_placeholder"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/mfa/enrollment/confirm` | `POST` | `MfaEnrollmentConfirmRequest` (`code` required) | Handler body `resolve_actor` *(when `challenge_token` is `None`)* | `{"code": "000000", "step_up_token": "tmucat_mfas_synthetic_probe_placeholder"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/mfa/disable` | `POST` | `MfaStepUpActionRequest` | `Depends(get_actor)` | `{"step_up_token": "tmucat_mfas_synthetic_probe_placeholder"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/mfa/recovery-codes/regenerate` | `POST` | `MfaStepUpActionRequest` | `Depends(get_actor)` | `{"step_up_token": "tmucat_mfas_synthetic_probe_placeholder"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/admin/mfa-policy` | `PUT` | `AdminUpdateOrgMfaPolicyRequest` | `Depends(get_actor)` | `{"require_mfa_roles": ["admin"], "step_up_token": "tmucat_mfas_synthetic_probe_placeholder"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/admin/users/00000000-0000-4000-8000-000000000099/reset-mfa` | `POST` | `AdminResetUserMfaRequest` (`reason` required) | `Depends(get_actor)` | `{"reason": "synthetic-readonly-auth-probe", "step_up_token": "tmucat_mfas_synthetic_probe_placeholder"}` | **`401` (`AUTHORIZATION_DENIED`)** |
| `/api/v1/auth/login`, `/api/v1/auth/login/mfa`, `/api/v1/auth/password-reset/request`, `/api/v1/auth/password-reset/confirm` | `DELETE` | Public `POST`-only entry points (4 routes) | Public entry (`POST` writes rate-limit rows) | No body (`DELETE` avoids DB writes) | **`405` (`Method Not Allowed`, `Allow: POST`)** |

---

### 3.3 `PS-RO-05` Cloudflare R2 Privacy, Prefix & Ephemeral-Cache Design (`VERIFIED PASS`)

1. **Combined Dashboard + Signed S3 Proof (`G0-05` `PASS`):** Because unauthenticated S3 API rejection (`400`/`401`/`403`) alone cannot prove `r2.dev` or custom-domain privacy (and `404` is inconclusive), `G0-05` required both signed `PS-RO-05` `ListObjectsV2` verification (`prefix='tmu-cat-staging/'`, zero writes — **`PASS`**) and Cloudflare Dashboard confirmation (`tmu-cat-staging-artifacts`, `r2.dev` disabled, no custom domains, Account ID matching `TMU_CAT_R2_ENDPOINT_URL` — **`PASS`**).
2. **Render Free Ephemeral Local Storage vs Authoritative R2:** On Render Free (no persistent disk), `R2ArtifactStore` stages incoming uploads in a temporary local quarantine directory, verifies size/SHA-256, promotes immutable content to Cloudflare R2 under `tmu-cat-staging/`, and serves subsequent reads via a bounded local read-through cache that verifies SHA-256 on every fetch and rebuilds transparently from R2 after any container replacement or restart.

---

### 3.4 `PS-RO-00` Local Workstation vs Cloud Boundary & `PS-RO-04` Read-Only Isolation Design

- **`PS-RO-00a` vs `PS-RO-00b`:** Distinguishes strictly zero-write workstation inspection (`PS-RO-00a`) from optional local-only `.git/` / `.venv` preparation (`PS-RO-00b`).
- **`PS-RO-04` (`VERIFIED PASS`):** Enforces `conn.read_only = True` while `TransactionStatus.IDLE` before opening the first transaction (`transaction_read_only=on`), validates the exact 42-table migration schema at `0012_p0b_wp4_enterprise_mfa`, queries zero PII columns, and confirms the single canonical `tmu-standalone` organisation row.

---

### 3.5 Revision Trail Summary (Revisions 3, 4, 5, 6, 7 & 8)

- **Revision 3 (`2026-11-09`):** Recorded `PS-RO-02` and `PS-RO-03` `PASS`, corrected R2 key prefix from `staging/` to `tmu-cat-staging/`, and updated protected-probe count from `16` to `17`.
- **Revision 4 (`2026-11-09`):** Reconciled `G0-04` to `PASS` on valid existing `PS-RO-04` evidence, reconciled `PS-RO-02` total check count from `22` to `23`, removed out-of-scope Vercel items, and separated PostgreSQL vs R2 synthetic data isolation rules in Part B.
- **Revision 5 (`2026-11-09`):** Recorded `PS-RO-01` and `PS-RO-05` as `PASS` (all five read-only checks `PS-RO-01`–`PS-RO-05` now `PASS`); updated `G0-05` to `PASS` with Cloudflare Dashboard verification; recorded operator-confirmed free plans for Render, Neon, and Cloudflare plus Render Free's no-persistent-disk / ephemeral-local-file architecture; refined `G0-06` and `G0-07`; and recorded the mandatory Neon database credential-rotation security hold (`SEC-HOLD-01`) and Render restart caution while preserving **`NO-GO — Interim Gate 0 Hold`**.
- **Revision 6 (`2026-11-09`):** Recorded Render Dashboard metadata verification confirming `TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND` and `TMU_CAT_PASSWORD_RESET_URL_TEMPLATE` are both absent (`auto` resolves to `disabled` in hardened `staging`; no SMTP configured or required while disabled); recorded confirmation that Cloudflare R2 bucket `tmu-cat-staging-artifacts` uses **Standard storage** and documented reported usage (`2.32 MB` average storage, `0 B` data retrieved, `10` Class A operations, `27` Class B operations, plus informational request distribution `15`) comfortably within monthly Standard-storage free allowances (`10 GB-month`, `1M` Class A, `10M` Class B); updated **`G0-07` from `BLOCKED` to `PASS`** with scope qualification; retained **`G0-06` as `BLOCKED`** (`TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY` absent / defaulting to `false`), retained **`SEC-HOLD-01` on `HOLD`** (exposed Neon credential not yet rotated), and preserved **`NO-GO — Interim Gate 0 Hold`** with Part B strictly unauthorized.
- **Revision 7 (`2026-11-09`):** Corrected R2 usage wording across the report to clarify that the `2.32 MB` average storage, `0 B` retrieved, `10` Class A operations, `27` Class B operations, and informational request distribution `15` were observed as a **Cloudflare Dashboard usage snapshot on `2026-11-09`** without independently recorded billing-period start and end dates, and therefore represent a **point-in-time comparison** against Standard monthly free allowances rather than a full-month consumption projection or complete billing-period audit; preserved `G0-07` `PASS` (limited to the observed snapshot and subject to account-wide Standard-storage aggregation and pre-write monitoring caveats), `G0-06` `BLOCKED`, `SEC-HOLD-01` `HOLD`, `NO-GO — Interim Gate 0 Hold`, and Part B `UNAUTHORIZED`.
- **Revision 8 (`2026-11-09`):** Recorded that Neon project `tmu-cat-staging`'s `production` branch currently lists only role `neondb_owner` (owner of `neondb`), documented the security assessment of retaining `neondb_owner` (`SEC-RISK-DB-ROLE-01` — explicitly not least-privilege and carrying elevated DDL/destructive, DB-level audit-mutability, `BYPASSRLS`, and shared-credential blast-radius risks while `render_start.sh` and `initialize_for_runtime()` run startup DDL over a single `TMU_CAT_DATABASE_URL`), and recorded the **Project Owner's** formal residual-risk acceptance on **`2026-11-09` (UTC)** *(role-level authority recorded without inventing any individual identity or unstated approval)*: temporary `neondb_owner` use accepted **only** for isolated `tmu-cat-staging` as an acknowledged least-privilege exception (not security-equivalent), strictly limited to synthetic data (zero production, ANP, TMU, client, or personal data), with **separate migration and runtime credentials mandatory before production readiness or Phase 13 integration**, while **`SEC-HOLD-01` (`HOLD` — mandatory credential rotation not waived)** and **`G0-06` (`BLOCKED` — `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY` absent / `false` still outstanding)** remain unresolved, Part B write-enabled tests remain **`UNAUTHORIZED`**, and overall Gate 0 remains **`NO-GO — Interim Gate 0 Hold`**.

---

## 4. Windows PowerShell Operator-Workstation Reference Pack (Rev 8 — `2026-11-09`)

*(All five Gate 0 read-only checks `PS-RO-01` through `PS-RO-05` have been executed and verified **`PASS`** as of `2026-11-09`. The scripts below are retained as the audited read-only reference pack — **do NOT re-run with exposed credentials, and do NOT execute Part B write commands**.)*

### 4.1 Prerequisites & Secret-Safety Rules

- **Supported Shells:** Windows PowerShell `5.1` (`powershell.exe`) or PowerShell `7+` (`pwsh.exe`).
- **Mandatory Zero-Secret Hygiene:**
  1. Run `PS-RO-00a` first so `Set-PSReadLineOption -HistorySaveStyle SaveNothing` disables persistent history for that window.
  2. Never pass passwords, DSNs, R2 keys, or tokens on command lines, and never paste secrets or raw DSNs into chat, screenshots, or reports.
  3. All credentials are entered via masked `Read-Host -AsSecureString` into process-local memory only; all scripts output redacted metadata only.

---

### PART A — Completed Gate 0 Read-Only Verification Commands (`PS-RO-01`–`PS-RO-05` All `PASS` — `2026-11-09`)

#### Step `PS-RO-00a`: Harden PowerShell Session & Inspect Local Checkout (Zero Local Disk Writes & Zero Cloud Writes)

```powershell
# Disable persistent command history in this PowerShell session
if (Get-Module -ListAvailable -Name PSReadLine) {
    Set-PSReadLineOption -HistorySaveStyle SaveNothing
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ErrorActionPreference = "Stop"

$StagingApiBase   = "https://vertias-cat-staging-api.onrender.com"
$StagingPagesBase = "https://tmu-cat-staging-frontend.pages.dev"
$ExpectedSha      = "75eae8c96f6c8a59e9911ae446043ffdde2988e8"

$LocalHead   = (git rev-parse HEAD).Trim()
$DirtyFiles  = @(git status --porcelain)
$VenvExists  = Test-Path ".\backend\.venv\Scripts\python.exe"

Write-Host ("LOCAL_HEAD={0} MATCHES_EXPECTED={1} DIRTY_COUNT={2} VENV_PRESENT={3}" -f `
    $LocalHead, ($LocalHead -eq $ExpectedSha), $DirtyFiles.Count, $VenvExists)
if ($VenvExists) {
    $PythonExe = (Resolve-Path ".\backend\.venv\Scripts\python.exe").Path
}
```

#### Step `PS-RO-00b` *(Optional — Modifies Local Workstation `.git/` & Local `.\backend\.venv` Only; Zero Cloud Writes)*

```powershell
# NOTE: Writes locally to .git/refs/remotes/origin/main (and .\backend\.venv if missing) on your workstation.
# Makes ZERO requests or changes to Render, Neon, Cloudflare Pages, or R2.
git fetch origin main
$OriginMainSha = (git rev-parse origin/main).Trim()
Write-Host ("ORIGIN_MAIN_SHA={0} MATCH_EXPECTED={1}" -f $OriginMainSha, ($OriginMainSha -eq $ExpectedSha))
if ($OriginMainSha -ne $ExpectedSha) {
    throw "STOP: origin/main ($OriginMainSha) has drifted from approved Phase 6 baseline ($ExpectedSha)."
}

if (-not (Test-Path ".\backend\.venv\Scripts\python.exe")) {
    py -3.11 -m venv .\backend\.venv
    .\backend\.venv\Scripts\python.exe -m pip install --upgrade pip
    .\backend\.venv\Scripts\python.exe -m pip install -e ".\backend[dev]"
}
$PythonExe = (Resolve-Path ".\backend\.venv\Scripts\python.exe").Path
```

#### Step `PS-RO-01`: Masked In-Memory Credential Load & Redacted Env-Var Preflight *(`[VERIFIED PASS — 2026-11-09: Required Env-Var Presence & Format Validated]`)*

```powershell
function Set-MaskedSessionEnv {
    param([Parameter(Mandatory=$true)][string]$Name, [Parameter(Mandatory=$true)][string]$Prompt)
    if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($Name, "Process"))) {
        $sec = Read-Host -Prompt $Prompt -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
        try {
            $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
            [Environment]::SetEnvironmentVariable($Name, $plain, "Process")
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }
}

if (-not $env:TMU_CAT_R2_BUCKET_NAME) { $env:TMU_CAT_R2_BUCKET_NAME = "tmu-cat-staging-artifacts" }
if (-not $env:TMU_CAT_R2_KEY_PREFIX)  { $env:TMU_CAT_R2_KEY_PREFIX  = "tmu-cat-staging/" }
if (-not $env:TMU_CAT_R2_REGION)      { $env:TMU_CAT_R2_REGION      = "auto" }

Set-MaskedSessionEnv -Name "TMU_CAT_DATABASE_URL"         -Prompt "Neon Staging PostgreSQL DSN matching Render (masked)"
Set-MaskedSessionEnv -Name "TMU_CAT_R2_ENDPOINT_URL"      -Prompt "Cloudflare R2 Endpoint URL https://<account>.r2.cloudflarestorage.com (masked)"
Set-MaskedSessionEnv -Name "TMU_CAT_R2_ACCESS_KEY_ID"     -Prompt "Cloudflare R2 Staging Access Key ID (masked)"
Set-MaskedSessionEnv -Name "TMU_CAT_R2_SECRET_ACCESS_KEY" -Prompt "Cloudflare R2 Staging Secret Access Key (masked)"

@'
import os
from urllib.parse import urlparse, parse_qs

required = [
    "TMU_CAT_DATABASE_URL",
    "TMU_CAT_R2_ENDPOINT_URL",
    "TMU_CAT_R2_BUCKET_NAME",
    "TMU_CAT_R2_KEY_PREFIX",
    "TMU_CAT_R2_ACCESS_KEY_ID",
    "TMU_CAT_R2_SECRET_ACCESS_KEY",
]
print("=== PS-RO-01 REDACTED PREFLIGHT SUMMARY ===")
for key in required:
    val = (os.environ.get(key) or "").strip()
    print(f"{key}: PRESENT={bool(val)} LENGTH={len(val)}")
    assert val, f"Missing required session variable: {key}"

dsn = os.environ["TMU_CAT_DATABASE_URL"].strip()
parsed_db = urlparse(dsn)
qs = parse_qs(parsed_db.query)
sslmode = qs.get("sslmode", ["<missing>"])[0]
db_name = parsed_db.path.lstrip("/")
print(
    f"DB_URI_CHECK: scheme={parsed_db.scheme!r} sslmode={sslmode!r} db_name_present={bool(db_name)}"
)
assert parsed_db.scheme in ("postgresql", "postgresql+psycopg", "postgres"), f"Unexpected DB scheme: {parsed_db.scheme!r}"
assert sslmode == "require", f"Expected sslmode='require' on Neon staging DSN, got {sslmode!r}"
assert db_name, "Database name missing in TMU_CAT_DATABASE_URL"

r2_ep = os.environ["TMU_CAT_R2_ENDPOINT_URL"].strip()
parsed_r2 = urlparse(r2_ep)
host_parts = (parsed_r2.hostname or "").split(".")
host_suffix = ".".join(host_parts[1:]) if len(host_parts) >= 3 else "<invalid>"
path_is_empty = parsed_r2.path in ("", "/")
print(
    f"R2_CONFIG_CHECK: scheme={parsed_r2.scheme!r} host_suffix={host_suffix!r} "
    f"path_is_empty={path_is_empty} bucket={os.environ.get('TMU_CAT_R2_BUCKET_NAME')!r} "
    f"prefix={os.environ.get('TMU_CAT_R2_KEY_PREFIX')!r}"
)
assert parsed_r2.scheme == "https" and host_suffix == "r2.cloudflarestorage.com", "Invalid R2 S3 endpoint host"
assert path_is_empty, "TMU_CAT_R2_ENDPOINT_URL must be account-level origin without bucket path suffix"
assert os.environ.get("TMU_CAT_R2_BUCKET_NAME") == "tmu-cat-staging-artifacts", "Unexpected R2 staging bucket name"
assert os.environ.get("TMU_CAT_R2_KEY_PREFIX") == "tmu-cat-staging/", "TMU_CAT_R2_KEY_PREFIX must be 'tmu-cat-staging/'"
print("[PASS] PS-RO-01 preflight validated")
'@ | & $PythonExe -
```

#### Step `PS-RO-02`: Audited Live Release, Valid-Schema `401` Auth Enforcement & `405` Route-Method Verification *(`[VERIFIED PASS — 2026-11-09: 1 Health + 1 OpenAPI + 17 Protected 401 Probes + 4 Public 405 Checks = 23/23 Checks Passed]`)*

```powershell
$env:TMU_STAGE_API = $StagingApiBase
@'
import os, httpx

base = os.environ["TMU_STAGE_API"].rstrip("/")
print(f"=== PS-RO-02 AUDITED RELEASE, AUTH (401) & METHOD (405) VERIFICATION ({base}) ===")

FORGED_HEADERS = {"X-TMU-Actor-Id": "00000000-0000-4000-8000-000000000010"}
SYNTH_UUID = "00000000-0000-4000-8000-000000000099"
SYNTH_STEP_UP = "tmucat_mfas_synthetic_probe_placeholder"
SYNTH_CUR_PHRASE = "SyntheticProbeCurrentPhrase_0001"
SYNTH_NEW_PHRASE = "SyntheticProbeReplacementPhrase_0002"

def assert_auth_401(resp: httpx.Response, method: str, path: str) -> None:
    if resp.status_code == 422:
        raise AssertionError(
            f"[FAIL - SCHEMA 422] {method} {path} returned HTTP 422 RequestValidationError "
            f"before/instead of authentication enforcement (422 is NEVER proof of auth): {resp.text}"
        )
    if resp.status_code == 403:
        raise AssertionError(
            f"[FAIL - HTTP 403] {method} {path} returned HTTP 403 (check for ORIGIN_TOKEN_REJECTED "
            f"or unexpected authorization branch): {resp.text}"
        )
    if resp.status_code == 404:
        raise AssertionError(
            f"[FAIL - HTTP 404] {method} {path} returned HTTP 404 (unregistered endpoint or stale deploy): {resp.text}"
        )
    assert resp.status_code == 401, (
        f"[FAIL] Expected HTTP 401 on unauthenticated {method} {path}, got {resp.status_code}: {resp.text}"
    )
    body = resp.json()
    assert body.get("error_code") == "AUTHORIZATION_DENIED", (
        f"[FAIL] Expected error_code='AUTHORIZATION_DENIED' on {method} {path}, got {body}"
    )
    print(f"[PASS] Auth enforced: {method} {path} -> 401 AUTHORIZATION_DENIED")

with httpx.Client(base_url=base, timeout=30.0, follow_redirects=False) as c:
    # 1. Health check (1 check)
    h = c.get("/api/v1/health")
    assert h.status_code == 200, f"Health HTTP {h.status_code}: {h.text}"
    hj = h.json()
    assert hj.get("status") == "healthy"
    assert hj.get("environment") == "staging"
    assert hj.get("database_dialect") == "postgresql"
    assert hj.get("storage_backend") == "r2"
    print(
        f"[PASS] /api/v1/health -> 200 status={hj.get('status')} env={hj.get('environment')} "
        f"dialect={hj.get('database_dialect')} storage={hj.get('storage_backend')} app_name={hj.get('app_name')!r}"
    )

    # 2. OpenAPI route inventory + 75eae8c / 97288c8 WP4-F01 schema fingerprint (1 check)
    oa = c.get("/api/openapi.json")
    assert oa.status_code == 200, f"OpenAPI HTTP {oa.status_code}"
    spec = oa.json()
    paths = spec.get("paths", {})
    expected_routes = [
        "/api/v1/auth/login",
        "/api/v1/auth/login/mfa",
        "/api/v1/auth/logout",
        "/api/v1/auth/sessions",
        "/api/v1/auth/sessions/{session_id}",
        "/api/v1/auth/sessions/revoke-others",
        "/api/v1/admin/users/{user_id}/revoke-sessions",
        "/api/v1/admin/security-audit",
        "/api/v1/auth/password/change",
        "/api/v1/auth/password-reset/request",
        "/api/v1/auth/password-reset/confirm",
        "/api/v1/auth/mfa/status",
        "/api/v1/auth/mfa/challenge",
        "/api/v1/auth/mfa/enrollment/start",
        "/api/v1/auth/mfa/enrollment/confirm",
        "/api/v1/auth/mfa/disable",
        "/api/v1/auth/mfa/recovery-codes/regenerate",
        "/api/v1/admin/mfa-policy",
        "/api/v1/admin/users/{user_id}/reset-mfa",
    ]
    missing = [r for r in expected_routes if r not in paths]
    assert not missing, f"Missing expected P0-B routes in OpenAPI: {missing}"
    scope_prop = (
        spec.get("components", {})
        .get("schemas", {})
        .get("MfaStepUpChallengeRequest", {})
        .get("properties", {})
        .get("scope", {})
    )
    any_of = scope_prop.get("anyOf", [])
    has_256 = any(isinstance(i, dict) and i.get("maxLength") == 256 for i in any_of)
    has_null = any(isinstance(i, dict) and i.get("type") == "null" for i in any_of)
    assert has_256 and has_null, f"WP4-F01 75eae8c schema fingerprint mismatch: {scope_prop}"
    print(f"[PASS] OpenAPI verified: {len(expected_routes)} P0-B routes + WP4-F01 75eae8c schema fingerprint")

    # 3. Unauthenticated GET & DELETE on actor-protected endpoints -> 401 AUTHORIZATION_DENIED (6 checks)
    for path in (
        "/api/v1/auth/sessions?limit=10&offset=0",
        "/api/v1/admin/security-audit?limit=10&offset=0",
        "/api/v1/auth/mfa/status",
        "/api/v1/admin/mfa-policy",
        "/api/v1/projects?limit=10&offset=0",
    ):
        assert_auth_401(c.get(path, headers=FORGED_HEADERS), "GET", path)

    assert_auth_401(
        c.delete(f"/api/v1/auth/sessions/{SYNTH_UUID}", headers=FORGED_HEADERS),
        "DELETE",
        f"/api/v1/auth/sessions/{SYNTH_UUID}",
    )

    # 4. Unauthenticated POST & PUT with valid-shaped synthetic schemas -> 401 AUTHORIZATION_DENIED (11 checks)
    no_body_posts = [
        "/api/v1/auth/sessions/revoke-others",
        "/api/v1/auth/logout",
    ]
    for path in no_body_posts:
        assert_auth_401(c.post(path, headers=FORGED_HEADERS), "POST", path)

    valid_json_mutations = [
        ("POST", f"/api/v1/admin/users/{SYNTH_UUID}/revoke-sessions", {"reason": "synthetic-readonly-auth-probe"}),
        (
            "POST",
            "/api/v1/auth/password/change",
            {"current_password": SYNTH_CUR_PHRASE, "new_password": SYNTH_NEW_PHRASE},
        ),
        (
            "POST",
            "/api/v1/auth/mfa/challenge",
            {"current_password": SYNTH_CUR_PHRASE, "code": "000000", "scope": "mfa_enroll"},
        ),
        ("POST", "/api/v1/auth/mfa/enrollment/start", {"step_up_token": SYNTH_STEP_UP}),
        ("POST", "/api/v1/auth/mfa/enrollment/confirm", {"code": "000000", "step_up_token": SYNTH_STEP_UP}),
        ("POST", "/api/v1/auth/mfa/disable", {"step_up_token": SYNTH_STEP_UP}),
        ("POST", "/api/v1/auth/mfa/recovery-codes/regenerate", {"step_up_token": SYNTH_STEP_UP}),
        ("PUT", "/api/v1/admin/mfa-policy", {"require_mfa_roles": ["admin"], "step_up_token": SYNTH_STEP_UP}),
        (
            "POST",
            f"/api/v1/admin/users/{SYNTH_UUID}/reset-mfa",
            {"reason": "synthetic-readonly-auth-probe", "step_up_token": SYNTH_STEP_UP},
        ),
    ]
    for method, path, payload in valid_json_mutations:
        resp = c.request(method, path, json=payload, headers=FORGED_HEADERS)
        assert_auth_401(resp, method, path)

    # 5. Public POST-only entry points: verify Starlette route & method registration via DELETE -> 405 (4 checks)
    for path in (
        "/api/v1/auth/login",
        "/api/v1/auth/login/mfa",
        "/api/v1/auth/password-reset/request",
        "/api/v1/auth/password-reset/confirm",
    ):
        r = c.delete(path)
        assert r.status_code == 405, (
            f"[FAIL] Expected 405 Method Not Allowed on DELETE {path}, got {r.status_code}: {r.text}"
        )
        allow_hdr = r.headers.get("allow", "")
        assert "POST" in allow_hdr.upper(), f"[FAIL] Expected Allow: POST on {path}, got {allow_hdr!r}"
        print(f"[PASS] Public entry route registered (method check only, zero DB writes): DELETE {path} -> 405 (Allow={allow_hdr!r})")
'@ | & $PythonExe -
```

#### Step `PS-RO-03`: Canonical Cloudflare Pages Bundle & Frontend↔Backend CORS Alignment Check *(`[VERIFIED PASS — 2026-11-09: Bundle API URL + HTTP 200 Allowed CORS + Untrusted Origin Rejected]`)*

```powershell
$env:TMU_STAGE_API = $StagingApiBase
$env:TMU_STAGE_PAGES = $StagingPagesBase
@'
import os, re, httpx

api_base = os.environ["TMU_STAGE_API"].rstrip("/")
pages_base = os.environ["TMU_STAGE_PAGES"].rstrip("/")
print("=== PS-RO-03 CANONICAL FRONTEND & CORS ALIGNMENT ===")

with httpx.Client(timeout=30.0, follow_redirects=True) as c:
    html_res = c.get(f"{pages_base}/login")
    assert html_res.status_code == 200, f"Pages /login HTTP {html_res.status_code}"
    m = re.search(r'src="(/assets/index-[^"]+\.js)"', html_res.text)
    assert m, "Could not locate compiled /assets/index-*.js in Pages HTML"
    bundle_path = m.group(1)
    js_res = c.get(f"{pages_base}{bundle_path}")
    assert js_res.status_code == 200, f"Bundle HTTP {js_res.status_code}"
    js = js_res.text
    assert "RFC 6238 Multi-Factor Authentication" in js, "WP-4 MFA UI copy missing from Pages bundle"
    assert "login-mfa-countdown" in js or "challenge_expires_at" in js or "/api/v1/auth/login/mfa" in js, (
        "WP-4 MFA login flow markers missing from Pages bundle"
    )
    has_api_url = api_base in js
    print(f"[INFO] Pages bundle={bundle_path} bytes={len(js)} contains_render_api_url={has_api_url}")
    assert has_api_url, f"FAIL: Compiled Pages bundle missing VITE_API_BASE_URL={api_base!r}"
    print(f"[PASS] Cloudflare Pages bundle compiled with VITE_API_BASE_URL={api_base}")

    cors_ok = c.options(
        f"{api_base}/api/v1/auth/login",
        headers={
            "Origin": pages_base,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    acao = cors_ok.headers.get("access-control-allow-origin")
    print(f"[INFO] Preflight Origin={pages_base} -> HTTP {cors_ok.status_code} ACAO={acao!r}")
    assert cors_ok.status_code in (200, 204) and acao == pages_base, (
        f"FAIL: Render TMU_CAT_CORS_ORIGINS rejected {pages_base!r} (ACAO={acao!r})"
    )
    print(f"[PASS] Render CORS allows canonical Pages origin {pages_base}")

    evil_origin = "https://untrusted-staging-check.example.org"
    cors_deny = c.options(
        f"{api_base}/api/v1/auth/login",
        headers={"Origin": evil_origin, "Access-Control-Request-Method": "POST"},
    )
    evil_acao = cors_deny.headers.get("access-control-allow-origin")
    assert evil_acao is None, f"FAIL: Untrusted origin received ACAO={evil_acao!r}"
    print("[PASS] Untrusted Origin preflight received no Access-Control-Allow-Origin header")
'@ | & $PythonExe -
```

#### Step `PS-RO-04`: Audited Read-Only Neon PostgreSQL Identity, Isolation & Migration `0012` Verification (`BEGIN READ ONLY`) *(`[VERIFIED PASS — Dedicated Neon Staging DB, transaction_read_only=on, 0012_p0b_wp4_enterprise_mfa, 42 Tables & Canonical 'tmu-standalone' Org Confirmed]`)*

```powershell
@'
import os, sys
import psycopg
from psycopg.pq import TransactionStatus

raw_dsn = (os.environ.get("TMU_CAT_DATABASE_URL") or "").strip()
assert raw_dsn, "TMU_CAT_DATABASE_URL is not set in current session"
pg_dsn = raw_dsn.replace("postgresql+psycopg://", "postgresql://", 1)
if pg_dsn.startswith("postgres://"):
    pg_dsn = "postgresql://" + pg_dsn[len("postgres://"):]

print("=== PS-RO-04 NEON POSTGRESQL READ-ONLY IDENTITY, ISOLATION & SCHEMA AUDIT ===")

EXPECTED_42_TABLES = {
    "organisations", "users", "translation_memories", "termbases", "projects",
    "artifacts", "source_file_versions", "document_models", "document_nodes", "segments",
    "inline_tags", "segment_revisions", "qa_findings", "tm_entries", "term_concepts",
    "terms", "processing_jobs", "audit_events",
    "user_sessions", "segment_comments", "export_deliveries", "notifications",
    "project_tm_bindings", "project_termbase_bindings",
    "segment_tracked_changes", "document_review_decisions",
    "project_client_memberships", "delivery_packages", "delivery_package_items", "delivery_lifecycle_events",
    "auth_security_events",
    "login_rate_limit_buckets",
    "password_reset_tokens", "password_reset_rate_limit_buckets", "password_reset_delivery_outbox",
    "organisation_mfa_policies", "user_session_mfa_states", "user_mfa_authenticators",
    "user_mfa_recovery_codes", "mfa_login_challenges", "mfa_step_up_grants", "mfa_rate_limit_buckets",
}
assert len(EXPECTED_42_TABLES) == 42

EXPECTED_ORG = ("00000000-0000-4000-8000-000000000001", "tmu-standalone")
BOOTSTRAP_USER_IDS = (
    "00000000-0000-4000-8000-000000000010",
    "00000000-0000-4000-8000-000000000011",
    "00000000-0000-4000-8000-000000000012",
    "00000000-0000-4000-8000-000000000013",
    "00000000-0000-4000-8000-000000000014",
)
ALLOWED_SYSTEM_SCHEMAS = {"public", "information_schema", "pg_catalog", "pg_toast", "neon"}

conn = psycopg.connect(pg_dsn, connect_timeout=15)
try:
    assert conn.info.transaction_status == TransactionStatus.IDLE, (
        f"Expected IDLE connection before setting read_only, got {conn.info.transaction_status}"
    )
    conn.read_only = True

    with conn.cursor() as cur:
        cur.execute(
            "SELECT current_schema(), current_setting('server_version'), current_setting('transaction_read_only');"
        )
        schema_name, pg_ver, ro_flag = cur.fetchone()
        print(f"DB_SESSION: schema={schema_name!r} pg_version={pg_ver!r} transaction_read_only={ro_flag!r}")
        assert ro_flag == "on", "Transaction MUST be strictly read-only"

        cur.execute(
            "SELECT schema_name FROM information_schema.schemata "
            "WHERE schema_name NOT LIKE 'pg_temp_%' AND schema_name NOT LIKE 'pg_toast_temp_%' "
            "ORDER BY schema_name;"
        )
        all_schemas = [r[0] for r in cur.fetchall()]
        unexpected_schemas = [s for s in all_schemas if s not in ALLOWED_SYSTEM_SCHEMAS]
        if unexpected_schemas:
            print(f"[HARD STOP - ISOLATION FAILURE] Unexpected non-staging schemas present (count={len(unexpected_schemas)}). Halting.")
            sys.exit(2)

        cur.execute("SELECT extname FROM pg_extension WHERE extname = 'pg_trgm';")
        has_trgm = cur.fetchone() is not None
        print(f"EXTENSION_PG_TRGM: {has_trgm}")
        assert has_trgm, "Expected pg_trgm extension enabled on staging PostgreSQL"

        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;")
        public_tables = [r[0] for r in cur.fetchall()]
        has_alembic = "alembic_version" in public_tables
        user_tables = {t for t in public_tables if t != "alembic_version"}
        missing_tables = sorted(EXPECTED_42_TABLES - user_tables)
        unexpected_tables = sorted(user_tables - EXPECTED_42_TABLES)
        print(
            f"TABLE_AUDIT: public_total={len(public_tables)} (expected 43) "
            f"user_tables={len(user_tables)} (expected 42) "
            f"missing={missing_tables} unexpected_count={len(unexpected_tables)}"
        )
        if unexpected_tables:
            print("[HARD STOP - ISOLATION FAILURE] Unexpected foreign tables found in public schema. Halting.")
            sys.exit(2)
        assert has_alembic and not missing_tables and len(user_tables) == 42, (
            f"Schema incomplete: has_alembic={has_alembic}, missing={missing_tables}"
        )

        cur.execute("SELECT version_num FROM alembic_version;")
        revs = [r[0] for r in cur.fetchall()]
        rev = revs[0] if len(revs) == 1 else str(revs)
        print(f"ALEMBIC_CURRENT_REVISION: {rev!r} (expected '0012_p0b_wp4_enterprise_mfa')")
        assert rev == "0012_p0b_wp4_enterprise_mfa", f"Unexpected Alembic revision: {rev!r}"

        cur.execute("SELECT id, slug FROM organisations ORDER BY id;")
        org_rows = cur.fetchall()
        unexpected_orgs = [row for row in org_rows if row != EXPECTED_ORG]
        if len(org_rows) != 1 or unexpected_orgs:
            print(
                f"[HARD STOP - ISOLATION FAILURE] organisations row audit failed: "
                f"total_org_rows={len(org_rows)} unexpected_org_rows={len(unexpected_orgs)}."
            )
            sys.exit(2)
        print("ORGANISATION_ISOLATION_CHECK: PASS (exact single canonical 'tmu-standalone' org row verified)")

        cur.execute("SELECT COUNT(*) FROM users;")
        total_users = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM users WHERE id = ANY(%s);", (list(BOOTSTRAP_USER_IDS),))
        bootstrap_users = cur.fetchone()[0]
        non_bootstrap_users = total_users - bootstrap_users
        cur.execute("SELECT COUNT(*) FROM projects;")
        projects_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM artifacts;")
        artifacts_count = cur.fetchone()[0]
        print(
            f"AGGREGATE_COUNTS (zero PII): bootstrap_users={bootstrap_users}/5 "
            f"additional_users={non_bootstrap_users} projects={projects_count} artifacts={artifacts_count}"
        )
        print("[PASS] PS-RO-04 Neon PostgreSQL read-only schema & org-isolation audit passed")
finally:
    conn.rollback()
    conn.close()
'@ | & $PythonExe -
```

#### Step `PS-RO-05`: Audited Read-Only Cloudflare R2 S3 Check & `tmu-cat-staging/` Prefix Verification *(`[VERIFIED PASS — 2026-11-09: Signed Read-Only ListObjectsV2 Scoped to 'tmu-cat-staging/'; Zero Object Writes; Dashboard Privacy Confirmed]`)*

```powershell
@'
import datetime as dt
import hashlib
import hmac
import os
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

endpoint = (os.environ.get("TMU_CAT_R2_ENDPOINT_URL") or "").strip().rstrip("/")
bucket = (os.environ.get("TMU_CAT_R2_BUCKET_NAME") or "").strip()
prefix = (os.environ.get("TMU_CAT_R2_KEY_PREFIX") or "").strip()
ak = (os.environ.get("TMU_CAT_R2_ACCESS_KEY_ID") or "").strip()
sk = (os.environ.get("TMU_CAT_R2_SECRET_ACCESS_KEY") or "").strip()
region = (os.environ.get("TMU_CAT_R2_REGION") or "auto").strip() or "auto"

parsed = urllib.parse.urlparse(endpoint)
print("=== PS-RO-05 CLOUDFLARE R2 S3 ENDPOINT & STAGING PREFIX READ-ONLY AUDIT ===")
print(f"R2_TARGET: bucket={bucket!r} prefix={prefix!r} region={region!r}")
assert bucket == "tmu-cat-staging-artifacts", f"Unexpected staging bucket name: {bucket!r}"
assert prefix == "tmu-cat-staging/", f"Expected TMU_CAT_R2_KEY_PREFIX='tmu-cat-staging/', got {prefix!r}"

public_url = f"{endpoint}/{bucket}?list-type=2&max-keys=1"
pub_req = urllib.request.Request(public_url, method="GET", headers={"User-Agent": "tmu-cat-studio-r2/1.0"})
try:
    with urllib.request.urlopen(pub_req, timeout=15) as resp:
        raise AssertionError(f"[CRITICAL NO-GO] Anonymous S3 endpoint request returned HTTP {resp.status}!")
except urllib.error.HTTPError as exc:
    if exc.code == 404:
        raise AssertionError(
            "[INCONCLUSIVE - BLOCKED] Anonymous S3 endpoint probe returned HTTP 404. "
            "Verify TMU_CAT_R2_ENDPOINT_URL account ID and bucket existence."
        ) from None
    assert exc.code in (400, 401, 403), f"Unexpected anonymous S3 HTTP status: {exc.code}"
    print(f"[INFO] Anonymous S3 API request rejected with HTTP {exc.code}")

def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

now = dt.datetime.now(dt.timezone.utc)
amz_date = now.strftime("%Y%m%dT%H%M%SZ")
date_stamp = now.strftime("%Y%m%d")
payload_hash = hashlib.sha256(b"").hexdigest()
canonical_uri = f"/{urllib.parse.quote(bucket, safe='')}"
query_params = [
    ("list-type", "2"),
    ("max-keys", "5"),
    ("prefix", prefix),
]
canonical_qs = "&".join(
    f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}"
    for k, v in sorted(query_params)
)
host = parsed.netloc
canonical_headers = (
    f"host:{host}\n"
    f"x-amz-content-sha256:{payload_hash}\n"
    f"x-amz-date:{amz_date}\n"
)
signed_headers = "host;x-amz-content-sha256;x-amz-date"
canonical_request = f"GET\n{canonical_uri}\n{canonical_qs}\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
scope = f"{date_stamp}/{region}/s3/aws4_request"
string_to_sign = (
    f"AWS4-HMAC-SHA256\n{amz_date}\n{scope}\n"
    f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
)
k_date = _sign(("AWS4" + sk).encode("utf-8"), date_stamp)
k_region = _sign(k_date, region)
k_service = _sign(k_region, "s3")
k_signing = _sign(k_service, "aws4_request")
signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
auth_header = (
    f"AWS4-HMAC-SHA256 Credential={ak}/{scope}, "
    f"SignedHeaders={signed_headers}, Signature={signature}"
)

signed_url = f"{endpoint}{canonical_uri}?{canonical_qs}"
req = urllib.request.Request(
    signed_url,
    method="GET",
    headers={
        "Authorization": auth_header,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
        "User-Agent": "tmu-cat-studio-r2/1.0",
    },
)
with urllib.request.urlopen(req, timeout=20) as resp:
    xml_bytes = resp.read()
    assert resp.status == 200, f"Signed ListObjectsV2 HTTP {resp.status}"

root = ET.fromstring(xml_bytes)
ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
keys = [el.text or "" for el in root.findall(".//s3:Contents/s3:Key", ns)]
if not keys:
    keys = [el.text or "" for el in root.findall(".//Contents/Key")]
all_prefixed = all(k.startswith("tmu-cat-staging/") for k in keys)
assert all_prefixed, "SECURITY/ISOLATION FAILURE: Object returned outside 'tmu-cat-staging/' prefix!"
print(
    f"[PASS] Signed R2 ListObjectsV2 (prefix='tmu-cat-staging/') succeeded: "
    f"sampled_key_count={len(keys)} all_under_staging_prefix={all_prefixed}"
)
'@ | & $PythonExe -
```

---

## 5. Verification Outcomes & Diagnostic Summary (Rev 8 — `2026-11-09`)

| Step | Verified Status (`2026-11-09`) | Recorded Evidence | Diagnostic / Operational Note |
| :--- | :---: | :--- | :--- |
| **`PS-RO-00a` / `00b`** | **`PASS`** | Baseline `75eae8c96f6c8a59e9911ae446043ffdde2988e8` & PowerShell session hardening verified | Local workstation check only; zero cloud mutations. |
| **`PS-RO-01`** | **`PASS` (`2026-11-09`)** | Required env-var presence & format verified (`sslmode='require'`, HTTPS account-level R2 endpoint, bucket `tmu-cat-staging-artifacts`, prefix `tmu-cat-staging/`) | `neondb_owner` credential remains subject to mandatory rotation (`SEC-HOLD-01`) before write tests. |
| **`PS-RO-02`** | **`PASS` (`2026-11-09`)** | **23/23 checks passed:** `1` health (`200`) + `1` OpenAPI (`19` P0-B routes + `WP4-F01` `scope` schema) + `17` protected `401` probes + `4` public `POST`-only `405` method checks | Read-only check; zero `422` validation short-circuits; zero DB writes. |
| **`PS-RO-03`** | **`PASS` (`2026-11-09`)** | Canonical Pages bundle contains `https://vertias-cat-staging-api.onrender.com`; canonical CORS preflight `HTTP 200` (`ACAO` matched); untrusted origin received no `ACAO` header | Read-only check; frontend↔backend origin lock aligned. |
| **`PS-RO-04`** | **`PASS` *(retained, read-only)*** | Dedicated Neon `tmu-cat-staging` (`production` branch / `neondb`) confirmed: `transaction_read_only=on`, revision `0012_p0b_wp4_enterprise_mfa`, `42` expected user tables (`43` `public`), single `tmu-standalone` org | Read-only check valid & unsuperseded; `SEC-RISK-DB-ROLE-01` accepted (`2026-11-09`, `Project Owner`) as bounded staging exception; `SEC-HOLD-01` rotation still `HOLD`. |
| **`PS-RO-05`** | **`PASS` (`2026-11-09`)** | Signed read-only R2 `ListObjectsV2` (`prefix='tmu-cat-staging/'`) passed with zero object writes; Cloudflare Dashboard confirmed `Standard` storage, `r2.dev` disabled, no custom domains, Account ID matching R2 endpoint, and a `2026-11-09` dashboard usage snapshot comfortably within Standard monthly free allowances on a point-in-time comparison | Read-only check; closes `G0-05` and supports `G0-07` `PASS` *(limited to the observed `2026-11-09` dashboard usage snapshot; monitor account-wide R2 usage before write testing)*. |

---

## 6. Outstanding Blockers, Security Preconditions & Exact Remaining Actions

> ### MANDATORY STOP & GATE 0 HOLD (`NO-GO — Interim Gate 0 Hold`)
>
> **Completed Gate 0 checks (`PS-RO-01`–`PS-RO-05` and `G0-01`–`G0-05`, `G0-07`) were strictly READ-ONLY, and `SEC-RISK-DB-ROLE-01` has been recorded as a bounded staging-only residual-risk exception (`2026-11-09` UTC, Accepting Authority: `Project Owner`). However, `SEC-RISK-DB-ROLE-01` acceptance does NOT authorize Part B write-enabled tests and does NOT waive `SEC-HOLD-01` or `G0-06`. Part B (`Gates 1–7`) remains STRICTLY UNAUTHORIZED. Do NOT execute `smoke_test_staging.py`, manual migrations, or uncoordinated Render restarts until ALL remaining Gate 0 preconditions below are completed and verified:**
>
> 1. **`SEC-HOLD-01` — Rotate & Verify the Previously Exposed `neondb_owner` Credential (`HOLD` — Outstanding & Not Waived):**
>    - Inside an explicitly authorized maintenance window: (a) confirm target project `tmu-cat-staging`, branch `production`, database `neondb`, role `neondb_owner` in Neon Console; (b) reset/rotate the `neondb_owner` password in Neon Console; (c) update `TMU_CAT_DATABASE_URL` in Render Dashboard (`vertias-cat-staging-api`) with the rotated credential (`sslmode=require`); and (d) verify that the resulting Render restart (`scripts/render_start.sh` → `alembic upgrade head` + `initialize_for_runtime()`) completes cleanly, `/api/v1/health` returns `200 OK`, and the previously exposed credential is invalidated. *(Never paste the old or rotated secret into chat or reports.)*
> 2. **`G0-06` — Enable MFA Startup Keyring Enforcement (`BLOCKED` — Outstanding):**
>    - During the same single authorized Render maintenance window as `SEC-HOLD-01` (avoiding extra container restarts), set `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY=true` on Render alongside the existing `TMU_CAT_MFA_ENCRYPTION_KEYS` (`v1`) configuration so startup fails closed if the MFA encryption keyring is ever absent.
> 3. **Pre-Write R2 Allowance Check & Separate Explicit Part B Write Authorization (`PENDING` / `UNAUTHORIZED`):**
>    - Re-check Cloudflare R2 account-wide Standard-storage usage before write testing (per the `G0-07` snapshot caveat) and obtain **separate explicit authorization** to initiate **Part B write-enabled acceptance tests** using synthetic data only (`SEC-RISK-DB-ROLE-01` acceptance does **not** authorize Part B) — keeping **PostgreSQL synthetic test records exclusively inside `tmu-cat-staging` / `neondb`** and **Cloudflare R2 synthetic files/artifacts strictly under `tmu-cat-staging/`**.
> 4. **Mandatory Pre-Production / Phase 13 Remediation Gate (`TRACKED MANDATORY REQUIREMENT`):**
>    - Enforce the `SEC-RISK-DB-ROLE-01` boundary that **separate privileged migration credentials and dedicated least-privilege runtime credentials remain mandatory before any production readiness approval or Phase 13 TMU/ANP integration** (`neondb_owner` runtime usage is accepted temporarily for isolated synthetic `tmu-cat-staging` only).

---

### PART B — Gate-Controlled Write Commands (`UNAUTHORIZED — DO NOT EXECUTE` While Hold Remains Active)

1. **Data, Storage, Role & Ephemeral-Disk Isolation Rules:**
   - **Read-Only vs Write-Enabled Boundary:** Part A (`PS-RO-01`–`PS-RO-05`) performed zero cloud writes; Part B (`smoke_test_staging.py` and manual UI workflows) mutates PostgreSQL rows and R2 objects and **must not run** until `SEC-HOLD-01` credential rotation, `G0-06` MFA startup hardening, and **separate explicit Part B write authorization** are all complete (`SEC-RISK-DB-ROLE-01` acceptance does **not** authorize Part B).
   - **PostgreSQL Synthetic Test Records:** All database records created during future authorized Part B testing **must remain exclusively in the isolated staging Neon database (`tmu-cat-staging` / `production` branch / `neondb`)**, accessed only via the **rotated** `neondb_owner` credential under the `SEC-RISK-DB-ROLE-01` bounded staging exception (synthetic data only; no production, ANP, TMU, client, or personal data).
   - **Cloudflare R2 Synthetic Files & Artifacts:** All object-storage payloads created during future authorized Part B testing **must use the `tmu-cat-staging/` object key prefix** inside private Standard-storage bucket `tmu-cat-staging-artifacts`.
   - **Render Free Ephemeral Local Disk:** Local container files (temporary quarantine staging and bounded local read-through cache) do **not** survive Render restarts or instance replacement; never rely on local container paths for durable storage.
   - Zero production, client, ANP, or TMU data or PII may be written to either store.
2. **Migration Status Note (No Blind `alembic upgrade head`):**
   - `PS-RO-04` (`G0-04` `PASS`) already confirmed `ALEMBIC_CURRENT_REVISION: '0012_p0b_wp4_enterprise_mfa'` on `neondb`. **Do NOT run manual `alembic upgrade head`** unless an empty staging database is intentionally being initialized under explicit operator authorization.
3. **Synthetic 11-Gate Staging Smoke Verification (`DO NOT EXECUTE` Until `SEC-HOLD-01`, `G0-06` & Separate Explicit Part B Write Authorization Are Complete):**
   ```powershell
   # UNAUTHORIZED — DO NOT RUN UNTIL NEON CREDENTIAL ROTATION (SEC-HOLD-01), G0-06 MFA
   # ENFORCEMENT HARDENING, AND SEPARATE EXPLICIT PART B WRITE AUTHORIZATION ARE COMPLETED
   # (SEC-RISK-DB-ROLE-01 BOUNDED ACCEPTANCE DOES NOT AUTHORIZE PART B)
   Set-MaskedSessionEnv -Name "TMU_CAT_SMOKE_PASSWORD" -Prompt "Staging Admin Password for admin@tmu.local (masked)"
   & $PythonExe .\scripts\smoke_test_staging.py `
       --base-url $StagingApiBase `
       --email "admin@tmu.local" `
       --expect-postgres `
       --expect-r2 `
       --expect-auth-required
   ```
