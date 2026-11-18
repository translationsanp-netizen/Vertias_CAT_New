# TMU CAT Studio — Standalone Professional CAT Platform

An independent, clean-room, production-oriented Computer-Assisted Translation (CAT) platform engineered for the Translation Management Unit (TMU). Built from first principles on OOXML package preservation, canonical inline tag ASTs, revision-checked persistence, and deterministic post-export validation.

> **Isolation Guarantee:** This platform is 100% standalone. It shares zero code, database connections, credentials, or runtime services with legacy VeritasCAT or live TMU systems.

---

## Key Capabilities (v1 Standalone Scope)

- **Lossless Tier-A `.docx` Round-Trip Engine (`backend/app/filters/docx/`):**
  - Parses body paragraphs, headings, nested & merged tables (`gridSpan` / `vMerge`), lists (`w:numPr`), hyperlinks, bookmarks, comments, footnotes, endnotes, headers, footers, `mc:AlternateContent` (`wps:txbx` + VML fallback синхronization), and complex fields (`PAGE` / `NUMPAGES` / `REF`).
  - Preserves inline run formatting (`w:rPr`) via canonical paired `<gN>...</gN>`, standalone `<xN/>`, and placeholder `<phN/>` tags supporting grammatical reordering in target languages.
  - Copies all unmodified ZIP/OPC entries (styles, numbering, themes, fonts, images, charts, customXml) **byte-for-byte** from the immutable source archive without recompression drift.
  - Injects `<w:bidi/>` and `<w:rtl/>` run/paragraph properties automatically when exporting RTL targets (`fa-AF` Dari, `ps-AF` Pashto, `ar-*` Arabic) while preserving LTR run islands.
  - Runs a 7-check post-export OPC/XML/relationship/untouched-byte validator before marking any `.docx` deliverable ready for download.
- **Hardened Archive & XML Security (`backend/app/security/archive_guard.py`):**
  - Rejects legacy binary `.doc`/OLE2 files, macro-enabled `.docm`, non-ZIP payloads, path traversal (`../`), POSIX symlinks, entry-flood archives, compression-ratio ZIP bombs, XXE (`resolve_entities=False`, `no_network=True`), and entity-expansion laughs attacks with structured stage-specific error codes.
- **Data Integrity & Optimistic Concurrency (`backend/app/services/segment_service.py`):**
  - Immutable `segment_revisions` history with `based_on_revision_no` conflict checks (`409 CONCURRENCY_REVISION_CONFLICT` + 3-way payload), `idempotency_key` deduplication, and soft segment leases.
  - UI never marks a segment `Saved` until the database transaction commits (`Saved`, `Unsaved Draft`, `Saving…`, `Blocked by QA`, `Revision Conflict`).
- **Translation Memory, Terminology & Interchange (`backend/app/interchange/`):**
  - `101%` context matches, `100%` exact matches, `99%` tag-mismatch downgrades, and `rapidfuzz` + FTS5 trigram fuzzy retrieval with numeric-difference explanations.
  - Arabic/Persian/Pashto script-variant normalization (`ك/ک`, `ي/ی`, `ۀ/ه`, ZWNJ, tatweel, harakat) and Eastern Arabic numeral (`۰-۹`) equivalence in QA checks.
  - TMX 1.4b import/export (with `keep_existing`, `overwrite_with_imported`, `keep_both_unapproved` conflict governance), ISO 30042 TBX & CSV-injection-safe glossary import/export, and OASIS XLIFF 1.2 bilingual export.

---

## Format Compatibility Matrix (v1)

| Format | Support Tier | Status | Notes |
|---|---|---|---|
| `.docx` (OOXML Word) | **Tier A — Full Round-Trip** | **Supported & Verified** | Byte-identical untouched parts; 7-check post-export OPC/XML validator |
| `.tmx` (TMX 1.4b) | **Interchange** | **Supported & Verified** | Import (with duplicate/conflict report) & export |
| `.tbx` / `.csv` | **Interchange** | **Supported & Verified** | Concept glossary import & formula-safe export |
| `.xlf` (XLIFF 1.2) | **Interchange Export** | **Supported & Verified** | Bilingual audit/handoff export preserving `<g>`, `<x/>`, `<ph>` |
| `.xml` (Android `res/values`) | **Full End-to-End (specialist resource workflow)** | **Supported & Verified** | Structural detection (extension never trusted; plain XML never reclassified), identity `android:string#<name>` / `|item=<n>` / `|quantity=<q>` / `|product=<…>`, one CAT segment per plural quantity and array item, `translatable="false"`/`@string` protection, `formatted="false"` literal `%`, `%1$s`/`%2$d`/`%%` protection with reorder-safe tokens, `<xliff:g>` and inline-markup byte blueprints, byte-identical no-op export and byte-surgical translated export with post-export inventory verification, delivery format `android_resources` (`0027`), Tier-1 structural preview only (`docs/android-resource-workflow.md`) |
| `.doc` (Legacy Binary) | Rejected Explicitly | `LEGACY_DOC_UNSUPPORTED` | Clear recovery hint to convert to `.docx` |
| `.docm` (Macro Word) | Rejected Explicitly | `MACRO_DOCUMENT_REJECTED` | Blocked by security policy |
| `.xlsx`, `.pptx`, `.pdf`, `.idml` | Deferred (Phase 2+) | Rejected Explicitly | Never silently lossy-converted |

---

## Quick Start & Automated Verification

### 1. Bootstrap Dependencies & Database Migrations
```bash
./scripts/bootstrap.sh
```

### 2. Run Full Backend + Unmocked Live Frontend E2E Test Suite
```bash
./scripts/run_all_tests.sh
```

### 3. Run Development Servers
```bash
# Terminal 1 — FastAPI Backend (port 8000)
cd backend && ./.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

# Terminal 2 — Vite React CAT Studio (port 5173, proxies /api -> :8000)
npm run dev --prefix frontend
```

---

## Architecture & Engineering Documentation (`docs/`)

- [`docs/research-analysis.md`](docs/research-analysis.md) — Section-cited extraction from *The Real-World Engineering of Professional CAT Tools*
- [`docs/requirements.md`](docs/requirements.md) — L1–L4 normative requirements & v1 compatibility matrix
- [`docs/architecture.md`](docs/architecture.md) — Modular monolith boundaries, 18-table relational schema, OOXML IDR & tag AST design
- [`docs/implementation-roadmap.md`](docs/implementation-roadmap.md) — Stage A–H execution plan & acceptance gates
- [`docs/testing-strategy.md`](docs/testing-strategy.md) — Multi-layer test pyramid & honest verification boundaries
- [`docs/decision-log.md`](docs/decision-log.md) — ADR-001 through ADR-010
- [`docs/risk-register.md`](docs/risk-register.md) — Technical/security risk register & mitigations
- [`docs/operations-and-recovery.md`](docs/operations-and-recovery.md) — Deployment profiles, SQLite backup & recovery boundaries
- [`docs/stage-g-cloud-backup-recovery-runbook.md`](docs/stage-g-cloud-backup-recovery-runbook.md) — Neon PostgreSQL + Cloudflare R2 backup/recovery gates and isolated restore procedure
- [`docs/deploy-render.md`](docs/deploy-render.md) — Turnkey Render (`onrender.com`) Docker & Blueprint deployment guide
- [`docs/tmu-integration.md`](docs/tmu-integration.md) — Phase 2 gated TMU integration specification
- [`docs/release2-enterprise-cat-increment1.md`](docs/release2-enterprise-cat-increment1.md) — Release 2 Increment 1 research mapping, multi-TM/TB cascade, QA profiles, and editor workflow specification
- [`docs/release2-enterprise-cat-increment2.md`](docs/release2-enterprise-cat-increment2.md) — Release 2 Increment 2 professional review workspace, AST-preserving tracked changes, revision comparison/restore, threaded comments, and approval governance
- [`docs/release2-enterprise-cat-increment3.md`](docs/release2-enterprise-cat-increment3.md) — Release 2 Increment 3 controlled delivery packages, sanitized client handover portal, exact revision watermarks, and document lifecycle governance
- [`docs/phase3-visual-rendering-sidecar.md`](docs/phase3-visual-rendering-sidecar.md) — Post-v1 Phase 3 isolated headless LibreOffice Tier-2 visual rendering sidecar, format capability matrix, defense-in-depth security model, font availability telemetry, and Docker runbook
- [`docs/android-resource-workflow.md`](docs/android-resource-workflow.md) — Android `res/values` localization resource workflow: supported constructs, identity & plural semantics, `String.format`/`<xliff:g>`/inline-markup protection, detection precedence, preservation guarantees, security boundaries, and honest capability limits


