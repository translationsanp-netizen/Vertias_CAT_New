# Operations, Deployment, Backup, and Disaster Recovery Guide

## 1. Deployment Profiles

TMU CAT Studio is engineered as a standalone modular monolith with clean storage and database boundaries so it runs identically in local standalone evaluations and multi-user server deployments without touching any legacy VeritasCAT or TMU infrastructure.

### Profile A — Standalone Single-Node (Default)
- **Database:** SQLite 3.38+ with `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`, `BEGIN IMMEDIATE` write serialization, and `FTS5(tokenize='trigram')` fuzzy TM indexing.
- **Artifact Storage:** Content-addressed local immutable store (`data/runtime/storage/objects/`) with quarantine staging (`_quarantine/`), read-only `0444` promotion, and mandatory SHA-256 verification on every read/export.
- **Zero External Daemons Required:** Runs with Python 3.11+ and Node.js 20+.

### Profile B — Multi-User Production Server (PostgreSQL Ready)
- **Database:** PostgreSQL 15+ (`TMU_CAT_DATABASE_URL=postgresql+psycopg://...`) with `pg_trgm` fuzzy candidate indexing and row-level `SELECT ... FOR UPDATE` segment locking.
- **Migrations:** Managed via Alembic (`cd backend && ./.venv/bin/alembic upgrade head`).

---

## 2. Environment Variables (`TMU_CAT_*`)

| Variable | Default | Purpose |
|---|---|---|
| `TMU_CAT_ENVIRONMENT` | `standalone` | Deployment label surfaced in `/api/v1/health` |
| `TMU_CAT_DATABASE_URL` | `sqlite:///.../data/runtime/tmu_cat.sqlite3` | SQLAlchemy 2.0 database URL |
| `TMU_CAT_STORAGE_ROOT` | `.../data/runtime/storage` | Root directory for quarantine & immutable artifacts |
| `TMU_CAT_MAX_UPLOAD_BYTES` | `52428800` (50 MiB) | Maximum accepted upload stream size |
| `TMU_CAT_MAX_UNCOMPRESSED_BYTES` | `209715200` (200 MiB) | Total decompressed ZIP byte ceiling |
| `TMU_CAT_MAX_SINGLE_ENTRY_BYTES` | `52428800` (50 MiB) | Single archive member uncompressed byte ceiling |
| `TMU_CAT_MAX_ZIP_ENTRIES` | `2500` | Maximum ZIP entries per `.docx` package |
| `TMU_CAT_MAX_COMPRESSION_RATIO` | `100.0` | Bomb compression ratio threshold (enforced for entries >64 KiB) |
| `TMU_CAT_MAX_XML_DEPTH` | `256` | Maximum XML element nesting depth |
| `TMU_CAT_LEASE_TTL_SECONDS` | `120` | Soft active-segment lease TTL |

---

## 3. Online Backup & Verified Disaster Recovery

Both the relational database (`segments`, `segment_revisions`, `tm_entries`, `qa_findings`, `audit_events`) **and** the immutable artifact store (`objects/` containing original `.docx` packages required for byte-preserving reconstruction) must be backed up together.

### 3.1 Creating an Online Consistent Backup
`app.storage.backup` uses SQLite's online `Connection.backup()` API so WAL readers/writers are never corrupted, records SHA-256 hashes of the database snapshot and every immutable artifact in `manifest.json`, and writes a compressed `.tar.gz` bundle:

```bash
cd backend
./.venv/bin/python -m app.storage.backup backup \
  --db ../data/runtime/tmu_cat.sqlite3 \
  --storage ../data/runtime/storage \
  --out ../data/backups/tmu_cat_$(date -u +%Y%m%dT%H%M%SZ).tar.gz
```

### 3.2 Verifying and Restoring from Backup
Before overwriting or promoting any restored file, `restore` validates archive member paths against traversal/symlink attacks and checks every file's SHA-256 digest against `manifest.json`:

```bash
cd backend
./.venv/bin/python -m app.storage.backup restore \
  --archive ../data/backups/tmu_cat_20261027T060000Z.tar.gz \
  --db ../data/runtime/tmu_cat.sqlite3 \
  --storage ../data/runtime/storage
```

---

## 4. Health & Stage-Specific Diagnostics

- **`GET /api/v1/health`** verifies database connectivity, reports active dialect, enumerates supported v1 formats, and checks stored artifacts for missing object files (`status: "healthy"` vs `"degraded"`).
- Every failed upload, security rejection, QA block, or export error returns structured JSON:
  ```json
  {
    "error_code": "ARCHIVE_BOMB_RATIO",
    "message": "...",
    "stage": "archive_security",
    "recovery_hint": "...",
    "diagnostics": {}
  }
  ```
- Failed document ingestions roll back partial document rows while persisting an immutable `processing_jobs` diagnostic record (`state = "failed_final"`) visible in the project workspace.
