# Phase 0 — Research Traceability, Repository Audit, Defect Register & Enterprise Product Blueprint

**Date:** 2026-10-28  
**Branch:** `arena/89c7c9d7-vertias-cat-new`  
**Primary Engineering Reference:** *The Real-World Engineering of Professional CAT Tools* (`docs/reference/VeritasCAT_CAT_Engineering_Research_Report.md`, Sections 1–33 & Appendices A–B, 2,758 lines, read in full)

---

## 1. Research Traceability Matrix (Report Findings → Architecture, Product Requirements & Tests)

Per Report *"How to read this report"* (L1–L4 evidence discipline), vendor internals that are publicly undisclosed remain marked **unknown**; all TMU CAT Studio design choices are labeled as **engineering decisions** grounded in L1/L2 findings.

| Report Reference | Evidence Level & Core Finding | TMU CAT Studio Requirement & Architecture Decision | Verification / Test Gate |
|---|---|---|---|
| **§1, §1.2, §5.2 (`IFilter` / `ISkeletonWriter` / `TextUnit`), §13.1** | **L1 (Okapi, OmegaT) / L2 (Trados SDLXLIFF, Phrase MXLIFF):** Durable CAT engines preserve the original package as an immutable skeleton and map segments to native locators rather than flattening files to plain text. | Preserve immutable source `.docx` artifact with SHA-256 verification; store `DocumentModel`, `DocumentNode` (`locator_json`), `Segment`, and `InlineTag` separately from target revisions. | `tests/fidelity/test_docx_roundtrip_corpus.py`, `tests/integration/test_migrations_and_constraints.py` |
| **§1.3, §5.1 (`MsOfficeFileFilter`, `OpenXmlFilter`), §9.1–9.5** | **L1 (OmegaT, Okapi):** Sentences span multiple `<w:r>` runs, hyperlinks (`r:id`), footnotes, headers/footers, comments, and text boxes; `<w:instrText>` must be protected and untouched ZIP entries preserved byte-for-byte. | Direct `zipfile` + hardened `lxml` parser/exporter (`backend/app/filters/docx/*`) with run-span tag mapping, byte-identical preservation of untouched OPC parts, and post-export validator (`validator.py`). | `test_docx_roundtrip_corpus.py` (untouched byte equality, XML well-formedness, relationship checks) |
| **§3.2–3.3, §27.2** | **L1 (MateCat OSS) / L2 (Phrase API-first editor) / L4:** Modular monolith API + relational DB + immutable artifact store avoids premature microservice sprawl while preserving transactional invariants across segments, revisions, QA, and audit. | FastAPI modular monolith (`backend/app/`) + SQLAlchemy 2.0 / Alembic (`0001`–`0003`) + React 18 / TypeScript SPA built entirely on public `/api/v1/*` endpoints. | `tests/e2e/test_full_cat_lifecycle.py`, `frontend/src/test/live_e2e_ui.test.tsx` |
| **§4.2 (memoQ WS API security warning), §20.3, §24.1** | **L2 (memoQ docs) / L4:** Unauthenticated or super-user integration surfaces create severe privilege risks; RBAC and tenant scoping must be enforced server-side on every endpoint and artifact read. | Session-authenticated users (`user_sessions`, `scrypt` password hashes, HMAC-signed bearer tokens) + server-side `require_roles(...)` RBAC (`admin`, `pm`, `reviewer`, `translator`); dev quick-switch explicitly isolated to standalone dev/test mode. | `tests/security/test_rbac_and_auth.py` |
| **§8.3 ("Skeleton Preview Unavailable" diagnostic model), §18.1–18.2** | **L4:** Preview failures must be diagnosed across the chain: job state → artifact registry → physical object existence & SHA-256 → parser/model state → permission check. Tier-1 structural preview must be labeled honestly (not Word pagination). | Single-request `/api/v1/documents/{id}/preview` resolves canonical `DocumentModel` (or `SourceFileVersion`), enforces tenant/project access, verifies physical/rehydrated `.docx` artifact SHA-256, and returns structured blocks + side-by-side comparison + OOXML part inventory. | `tests/integration/test_preview_and_counts_regression.py`, `live_e2e_ui.test.tsx` |
| **§14.1–14.5, §29.7–29.8** | **L1 (OmegaT `FuzzyMatcher`, Okapi Pensieve, translate-toolkit `lshtein.py`) / L4:** Separate candidate recall (hash + trigram) from calibrated token-Levenshtein reranking with number/tag penalties and human-readable explanations; govern TMX duplicate conflicts explicitly. | 101% context, 100% exact, 99% tag-mismatch, and calibrated fuzzy matchers (`tm_service.py`), full TM CRUD + entry editor + TMX 1.4b import/export conflict report. | `tests/unit/test_tm_and_terminology.py`, `tests/integration/test_tm_tmx_tbx_workflow.py` |
| **§15.1–15.3, §16.1** | **L1 (OmegaT `defaultRules.srx`, Okapi `SRXSegmenter`):** Version segmentation rules on projects/documents; protect abbreviations, decimals, URLs, and Dari/Pashto/Arabic punctuation (`۔`, `؟`, `؛`). | `srx_segmenter.py` (`srx-default-v1`) + BCP 47 canonicalization (`fa-AF`, `ps-AF`, `ar-SA`, RTL BiDi isolation). | `tests/unit/test_identifiers_and_segmentation.py` |
| **§17.1–17.3, §13.2–13.4** | **L1 (MateCat React + virtualized segment list, OmegaT `TagValidation`):** Editor must be a dense segment grid with atomic tag chips, keyboard-first workflow, virtualized rendering, and strict tag validation. | Flagship tabular `SegmentGrid` (`@tanstack/react-virtual`), atomic tag chips, inline recognized-term highlights, keyboard shortcuts (`Ctrl+Enter`, `Ctrl+S`, `Alt+Ins`, `Ctrl+Shift+T`, `Alt+Up/Down`, `Ctrl+1..5`, `Ctrl+K`, `?`), configurable 6-tab Right Dock. | `tests/performance/test_large_project_scale.py`, `frontend/src/test/tags.test.ts`, `live_e2e_ui.test.tsx` |
| **§19.1–19.2, §20.1–20.2** | **L1 (Okapi `lib-verification`, `lib-terminology`) / L4:** QA rules run inline, on confirm, and at export gate; concurrent work uses soft leases + mandatory `based_on_revision_no` optimistic locking + audited review revisions/comments. | Segment/document/cross-project QA engine, audited overrides, `segment_comments`, reviewer approve / return-for-correction workflow, `export_deliveries` ledger, and 409 3-way conflict resolution UI. | `tests/concurrency/test_optimistic_concurrency.py`, `tests/unit/test_tags_and_qa.py` |
| **§24.1–24.2** | **L4:** Treat uploaded archives/XML as hostile (ZIP bombs, traversal, symlinks, XXE/DTD); keep jobs/artifacts auditable and recoverable via tested backup/restore drills. | `archive_guard.py` + `LocalImmutableArtifactStore` (with DB `inline_blob` cold-start rehydration) + `backup.py` + Admin Diagnostics console. | `tests/security/test_archive_and_xml_security.py`, `tests/integration/test_backup_and_restore.py` |

---

## 2. Current-State Repository Inventory (Categories A–F)

### A. Working and Verified (Preserve Core Engine)
- **OOXML `.docx` Ingestion, Reconstruction & Validation (`backend/app/filters/docx/*`)**: Preserves `[Content_Types].xml`, `_rels`, styles, media, headers/footers, footnotes/endnotes, comments, tables, hyperlinks, text boxes, and `<w:instrText>`; verified by 3 corpus fidelity tests.
- **Archive & XML Security (`backend/app/security/archive_guard.py`)**: Enforces entry count, uncompressed byte cap, compression ratio, traversal/symlink rejection, and `resolve_entities=False, no_network=True` XML parsing; verified by 5 adversarial tests.
- **SRX Segmentation & Tag Integrity (`backend/app/segmentation/srx_segmenter.py`, `domain/tags.py`)**: Handles English/European abbreviations, decimals, URLs, CJK, and Dari/Pashto RTL punctuation; strict pairing/nesting/placeholder checks.
- **Optimistic Concurrency & Idempotent Saves (`backend/app/services/segment_service.py`)**: Enforces `based_on_revision_no` (`409` with 3-way payload), `idempotency_key` replay safety, soft leases, and live QA gate.
- **TM, Terminology & Interchange Core (`tm_service.py`, `term_service.py`, `interchange/*`)**: 101%/100%/fuzzy matching, longest-span term recognition (including Arabic/Persian `ك/ک`, `ي/ی`, ZWNJ normalization), TMX 1.4b, TBX ISO 30042, CSV, and XLIFF 1.2 export.

### B. Implemented but Insufficiently Tested
- **Multi-version document leverage UI**: Backend creates `v2` and marks `v1` as `superseded` when re-uploading the same filename, carrying over confirmed translations, but UI lacks version history inspection and clear active-vs-superseded badges.
- **Serverless cold-start durability**: `artifacts.inline_blob` rehydrates `.docx` blobs, but `/api/v1/health` vs Admin Diagnostics needs explicit warnings if a multi-worker serverless deployment uses `/tmp` SQLite instead of PostgreSQL.

### C. Partially Implemented
- **Frontend UI (`frontend/src/*`)**: Only 4 view components (`App.tsx`, `ProjectWorkspaceView.tsx`, `CatEditorView.tsx`, `RightDock.tsx`) with no URL routing, no sidebar/shell, basic card layout, and no dedicated TM, Termbase, QA, Reports, My Work, Activity, Settings, or Admin pages.
- **Project & Document Workflow**: Projects lack client, domain, deadline, PM, team assignments, settings editing, archive/restore; documents lack translator/reviewer assignment, deadlines, and review workflow transitions (`in_translation` → `in_review` → `approved` → `delivered`).
- **TM & Termbase Management**: Only inline add-term and import/export buttons inside the editor right dock; no standalone browse/search/edit/delete resource studios.

### D. Broken (Confirmed Screenshot Defects)
- **`DEF-001` — Preview Panel `"Document not found"` Error** (see §3 below for full trace).
- **`DEF-002` — Inconsistent Project & Document Counts** (see §3 below for full trace).
- **`DEF-003` — Raw Infrastructure Leakage (`API: healthy (sqlite)`) in End-User Header**.

### E. Missing
- Enterprise Application Shell (collapsible `#101B31` deep navy sidebar, breadcrumbs, `Ctrl+K` Global Search / Command Launcher, Notifications center, User Profile & Settings).
- Persistent Segment Comments & Review Feedback (`segment_comments`), Delivery Package History (`export_deliveries`), User Notifications (`notifications`), Workload & QA Reporting (`/reports`), Cross-Project QA Center (`/qa`), My Work Queue (`/my-work`), and Admin User/Role/Diagnostics Console (`/admin`).

### F. Unsafe or Architecturally Unsuitable
- **`DEF-004` — Unauthenticated Header Role Selector & Missing Backend RBAC**: `App.tsx` exposes a raw `Role:` dropdown passing `X-TMU-Actor-Id` without session tokens or passwords, and backend endpoints perform zero role authorization checks (`translator` vs `reviewer` vs `pm` vs `admin`).

---

## 3. Root-Cause Defect Register (All Critical & High Defects Resolved & Verified)

| ID | Status | Severity | Symptom & Reproduction Steps | Root Cause (Verified in Source) | Fix & Regression Test |
|---|---|---|---|---|---|
| **DEF-001** | **CLOSED — VERIFIED** | **Critical** | Opening a document in the CAT Editor and clicking **Preview** displayed `"Document '<uuid>' not found."` in an error banner with an empty preview pane. | (1) `frontend/src/api/client.ts` previously fired two parallel concurrent HTTP requests (`Promise.all([GET /documents/{id}, GET /documents/{id}/preview])`), hitting isolated serverless `/tmp` containers. (2) Backend preview only queried `DocumentModel.id` (rejecting `SourceFileVersion.id`) and did not verify physical/inline artifact SHA-256 via `LocalImmutableArtifactStore.resolve_verified_path()`. | Consolidated `GET /api/v1/documents/{id}/preview` (`build_verified_document_preview`) into a **single atomic verified endpoint** accepting `DocumentModel.id` or `SourceFileVersion.id`, verifying org ownership + SHA-256 artifact integrity, and returning Target Flow + Side-by-Side Comparison + OOXML Part Inventory in one payload. Verified in `test_def001_preview_identity_chain_and_artifact_integrity` and `live_e2e_ui.test.tsx`. |
| **DEF-002** | **CLOSED — VERIFIED** | **High** | Project overview showed `0 docs` (or `1 doc`) in the project list while `Project Documents (2)` displayed a different count in the selected project panel. | `_serialize_project_summary` counted only `SourceFileVersion.state == 'ready'`, whereas `get_project_detail` returned **all** `SourceFileVersion` rows including `superseded` (`v1`, `v2`), and frontend state did not refresh project summaries after ingestion. | Established a single authoritative count contract across `/dashboard`, `/projects`, and `/projects/{id}`: `documents` strictly contains active `ready` versions (`len(documents) === active_documents_count`), while superseded versions are explicitly separated into `version_history`, and failed uploads increment `failed_jobs_count` without polluting active document counts. Verified in `test_def002_authoritative_project_and_document_counts` and `live_e2e_ui.test.tsx`. |
| **DEF-003** | **CLOSED — VERIFIED** | **Medium** | Top application header displayed raw `API: healthy (sqlite)` string to translators and reviewers. | Prototype `App.tsx` formatted `health.database_dialect` directly into the global header. | Removed all database/infrastructure strings from `EnterpriseShell.tsx`; isolated live SHA-256 artifact sweep, DB dialect, and security limits inside admin-gated `GET /api/v1/admin/diagnostics` (`/admin`). Verified in `live_e2e_ui.test.tsx`. |
| **DEF-004** | **CLOSED — VERIFIED** | **High** | Any user could switch roles via header `<select>` and execute administrative, PM, or reviewer actions without backend permission checks. | `auth.py` trusted raw `X-TMU-Actor-Id` without session verification and endpoints lacked role checks. | Implemented `user_sessions` + `scrypt` password hashing + HMAC-SHA256 revocable bearer tokens (`/api/v1/auth/login`, `/logout`, `/me`), disabled dev headers in production (`401`), and enforced `require_roles(...)` (`403`) across reviewer, PM, and admin mutations. Verified in `test_enterprise_session_auth_production_isolation_rbac_and_collaboration`. |
| **DEF-005** | **CLOSED — VERIFIED** | **High** | Prototype UI lacked route structure, sidebar navigation, dense CAT editing grid, keyboard shortcut discoverability, and dedicated management views. | Initial UI was a 2-screen state toggle with plain cards rather than an enterprise CAT workbench. | Implemented deep-navy `#101B31` `EnterpriseShell`, HTML5 History router across 12 navigable routes, virtualized dense tabular `SegmentGrid` (`# | Source | Target | Status/QA`), full keyboard workflow, and dedicated Dashboard, My Work, Projects, Preview, TM, Termbase, QA, Reports, Settings, and Admin modules. Verified in `enterprise_shell_and_editor.test.tsx` and `live_e2e_ui.test.tsx`. |
| **DEF-006** | **CLOSED — VERIFIED** | **High** | Translating formatted decimals/thousands such as `$1,250.50` into standard Afghan Dari typography `۱٬۲۵۰٫۵۰` triggered a false-positive `number.mismatch` QA warning (`['1250.50']` vs `['1', '250', '50']`) and a `-12%` TM fuzzy similarity penalty. | `_DIGIT_TRANSLATION` in `backend/app/qa/engine.py` normalized Persian/Arabic digits (`۰-۹`, `٠-٩`) to `0-9` but did not map Arabic decimal separator `٫` (`U+066B`) to `.` or Arabic thousands separator `٬` (`U+066C`) to `,`. | Added `\u066b -> .` and `\u066c -> ,` to `_DIGIT_TRANSLATION` in `backend/app/qa/engine.py`. Verified in `test_end_to_end_english_to_afghan_dari_acceptance_workflow`. |
| **DEF-007** | **CLOSED — VERIFIED** | **High** | Exported RTL `.docx` files (`en-US -> fa-AF`) appended `<w:bidi/>` at the end of `<w:pPr>` (after `<w:jc>` and `<w:rPr>`), appended `<w:rtl/>` after `<w:lang>` in `<w:rPr>`, omitted Complex Script `<w:bCs/>` / `<w:iCs/>` / `<w:szCs/>`, left `<w:jc w:val="left"/>` on RTL paragraphs, and omitted `<w:bidiVisual/>` on translated RTL tables. | `exporter.py` used `etree.SubElement(...)` instead of inserting elements in canonical `ECMA-376` (`CT_PPr`, `CT_RPr`, `CT_TblPr`) sequence order and did not mirror non-CS bold/italic/font-size properties to Complex Script equivalents for Microsoft Word desktop. | Added `ECMA-376` sequence-aware insertion & Complex Script mirroring (`bCs`, `iCs`, `szCs`, `rtl`, `bidi`, `bidiVisual`, `jc="left"->"right"` adaptation) plus recursive AST text snippet verification in `backend/app/filters/docx/exporter.py`. Verified in `test_end_to_end_english_to_afghan_dari_acceptance_workflow`. |
| **DEF-008** | **CLOSED — VERIFIED** | **Medium** | On PostgreSQL deployments with >200 TM entries, `lookup_tm_matches` bypassed the `pg_trgm` GIN index (`ix_tm_source_trgm`) and `search_concordance` scanned only the most recent 500 entries in Python. | `tm_service.py` implemented FTS5 candidate recall only for `dialect == 'sqlite'` despite `db/session.py` creating `ix_tm_source_trgm` on PostgreSQL. | Added PostgreSQL `similarity(source_norm, :q)` candidate recall in `lookup_tm_matches` and SQL/FTS5 candidate pushdown in `search_concordance` (`backend/app/services/tm_service.py`). |
| **DEF-009** | **CLOSED — VERIFIED** | **Low** | Re-saving a repeated segment with an active `consistency.inconsistent_target` QA warning emitted a SQLAlchemy `SAWarning` attempting to delete an already-deleted `QaFinding` row. | `save_segment_target` in `segment_service.py` deleted `seg.qa_findings` rows and flushed without expiring `seg.qa_findings` before loading `same_hash_segs` in the same session. | Added `session.expire(seg, ["qa_findings"])` after flushing new revision findings in `backend/app/services/segment_service.py`. Verified zero `SAWarning` in `test_end_to_end_english_to_afghan_dari_acceptance_workflow`. |

---

## 4. Enterprise Design System Specification

### 4.1 Color Tokens (`frontend/src/styles/tokens.css`)
- **Navigation & Brand:** `--navy-950: #101B31`, `--navy-900: #162442`, `--navy-800: #1E3158`
- **Primary Accent:** `--primary-600: #2457D6`, `--primary-700: #1C46B0`, `--primary-50: #EAF1FF`, `--primary-100: #D6E4FF`
- **Workspace Surfaces:** `--bg-canvas: #F5F7FA`, `--bg-surface: #FFFFFF`, `--bg-subtle: #F8FAFC`, `--bg-hover: #EEF2F7`
- **Typography:** `--text-primary: #172338`, `--text-secondary: #66748A`, `--text-muted: #8492A6`, `--text-on-navy: #F1F5F9`
- **Borders & Dividers:** `--border-default: #DCE3EC`, `--border-strong: #C4D0DF`
- **Semantic Status:** `--status-success: #168653` (`--status-success-bg: #E8F7F0`), `--status-warning: #B7791F` (`--status-warning-bg: #FEF6E7`), `--status-error: #C83C46` (`--status-error-bg: #FDECEE`), `--status-info: #2457D6` (`--status-info-bg: #EAF1FF`)

### 4.2 Typography, Density & Accessibility
- **Font Stack:** `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Naskh Arabic", "Noto Sans Arabic", sans-serif`; monospace `JetBrains Mono, ui-monospace, SFMono-Regular, Menlo, monospace` for tag codes, hashes, and locators.
- **Scale & Heights:** Compact enterprise sizing — 34px standard control height (`30px` compact toolbar control), `13px`/`14px` dense grid body text, `11px` uppercase tracked table headers, crisp `1px solid var(--border-default)` borders, subtle `0 1px 2px rgba(16, 27, 49, 0.05)` elevation.
- **Icons & Motion:** Exclusive use of `lucide-react` stroke icons (zero emojis); visible `:focus-visible` `2px solid #2457D6` rings; `@media (prefers-reduced-motion: reduce)` respected globally.

---

## 5. Complete Product Information Architecture & Route Map

| Route | Module Area | Access Policy | Core Backing Endpoints |
|---|---|---|---|
| `/dashboard` | **A1. Operational Dashboard** | All authenticated roles | `GET /api/v1/dashboard` |
| `/my-work` | **A2. My Work Queue** | All authenticated roles | `GET /api/v1/my-work` |
| `/projects` | **B1, B2, B5. Projects Directory** | All read; `admin`/`pm` create/archive/delete | `GET/POST /api/v1/projects`, `POST .../archive`, `.../restore`, `DELETE` |
| `/projects/:projectId` | **B3, B4, C1–C4, J, K. Project Workspace** | Project/org members (`admin`/`pm` settings & assignments) | `GET/PATCH /api/v1/projects/{id}`, `POST .../documents`, `PATCH /api/v1/documents/{id}`, `GET .../deliveries` |
| `/projects/:projectId/documents/:documentId/editor` | **D1–D7, E1–E4, H, I. Flagship CAT Editor** | Assigned/authorized translators, reviewers, PM, admin | `GET /api/v1/documents/{id}/segments`, `PUT /segments/{id}/target`, `GET /documents/{id}/preview`, `GET/POST /segments/{id}/comments`, `POST /documents/{id}/workflow`, `POST /documents/{id}/export` |
| `/resources/tm` | **F. Translation Memories** | All read/search; `admin`/`pm`/`reviewer` curate/import | `GET/POST /api/v1/tms`, `GET/POST/PATCH/DELETE /api/v1/tms/{id}/entries`, `.../import-tmx`, `.../export-tmx` |
| `/resources/termbases` | **G. Terminology & Glossaries** | All read; `admin`/`pm`/`reviewer` curate/import | `GET/POST /api/v1/termbases`, `GET/POST/PATCH/DELETE .../concepts`, `.../import`, `.../export-tbx`, `.../export-csv` |
| `/qa` | **H. Quality Assurance Center** | All authenticated roles | `GET /api/v1/qa/overview`, `POST /api/v1/documents/{id}/qa/run`, `POST /api/v1/qa-findings/{id}/override` |
| `/reports` | **L. Resource & Project Reporting** | All authenticated roles (`admin`/`pm` full workload) | `GET /api/v1/reports/summary` |
| `/activity` | **A3. Recent Activity Stream** | All authenticated roles | `GET /api/v1/activity` |
| `/admin` | **K, M, N, O. Enterprise Administration** | `admin`, `pm` (user mutations & diagnostics `admin`-gated) | `GET/POST/PATCH /api/v1/admin/users`, `GET /api/v1/admin/diagnostics`, `GET /api/v1/admin/audit`, `GET /api/v1/admin/integration-readiness` |
| `/settings` | **M. Profile, Preferences & Shortcuts** | All authenticated roles | `GET/PATCH /api/v1/auth/profile` |

---

## 6. Phased Implementation Plan & Gates

- **Phase 0 (Completed):** Complete Report traceability, repository A–F audit, screenshot defect reproduction & root-cause register, design system tokens, and 12-route IA blueprint.
- **Phase 1 (Enterprise Shell & Design System):** Tokens, reusable accessible UI kit, collapsible `#101B31` sidebar, header with `Ctrl+K` Global Search, notifications popover, profile/auth menu, HTML5 router + SPA server fallback.
- **Phase 2 (Dashboard, My Work & Project Lifecycle):** Authoritative document/version/word/segment counts (`DEF-002` fixed), project creation/settings/archive/restore, deadlines, PM/translator/reviewer assignments.
- **Phase 3 & 5 (Document Pipeline, Preview Root-Cause Fix & Delivery Ledger):** Single-request SHA-256-verified structural & side-by-side comparison preview (`DEF-001` fixed), OOXML part inspector, version carry-over history, `export_deliveries` reproducible export ledger.
- **Phase 4 (Flagship Professional CAT Editor):** Dense tabular virtualized bilingual grid, atomic tag pills + inline term highlights, full keyboard workflow + shortcut reference, autosave/draft recovery, 409 conflict merger, 6-tab configurable Right Dock.
- **Phase 6 (TM & Terminology Studios):** Standalone TM browser/editor/concordance/TMX studio and Concept-oriented Termbase/TBX/CSV studio.
- **Phase 7 (QA Center, Review Workflow & Collaboration):** Dedicated `/qa` workspace, batch QA rerun, `segment_comments` discussions & issue resolution, reviewer approve / return-for-correction workflow transitions.
- **Phase 8 (Enterprise Administration, Auth/RBAC & Reporting):** Session authentication (`scrypt` + HMAC tokens), backend `require_roles` RBAC (`DEF-004` fixed), Team & Role Admin, System Diagnostics (`DEF-003` fixed), Audit log explorer, `/reports` analytics.
- **Phase 9 & 10 (Hardening, Full E2E Verification & TMU Integration Readiness):** Full pytest + Vitest live E2E + LibreOffice/OOXML export verification + documented TMU integration contracts (`/admin` & `docs/tmu-integration.md`).
