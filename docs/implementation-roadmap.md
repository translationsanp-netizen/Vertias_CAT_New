# Implementation Roadmap (`Stages A–H`)

This roadmap translates the phased engineering model from *The Real-World Engineering of Professional CAT Tools* (`Report §30.1–30.3`) and the Master Engineering Directive (`Directive §13`) into executable milestones with verifiable acceptance gates.

---

## Stage A — Research, Environment Verification, and Engineering Specification
- **Scope:** Complete inspection of the 2,757-line research report (`SHA-256: 1db2395e...`), sandbox runtime/constraint audit, requirement extraction, architecture design, ADR log, risk register, and layered test plan.
- **Deliverables:** `docs/research-analysis.md`, `docs/requirements.md`, `docs/architecture.md`, `docs/implementation-roadmap.md`, `docs/testing-strategy.md`, `docs/decision-log.md`, `docs/risk-register.md`, archived reference report.
- **Acceptance Criteria:** Every mandatory/conditional/deferred item from the report is mapped to architecture decisions, modules, and concrete test suites.

---

## Stage B — Technical Foundation & Persistent Data Model
- **Scope:** Clean repository structure (`backend/`, `frontend/`, `docs/`, `scripts/`), Python virtual environment & pinned dependencies, TypeScript/React/Vite configuration, SQLAlchemy 2.0 relational schema (15 core tables + FTS5 trigram index), Alembic migrations, artifact storage registry with SHA-256 verification, structured error/diagnostic taxonomy, and seed/bootstrap helpers.
- **Deliverables:**
  - `backend/pyproject.toml`, `backend/alembic.ini`, `backend/migrations/`
  - `backend/app/config.py`, `backend/app/db/{session,models}.py`, `backend/app/storage/artifacts.py`, `backend/app/domain/diagnostics.py`
  - Database migration execution & verification tests on fresh and pre-populated databases.
- **Acceptance Criteria:**
  - Alembic `upgrade head` executes cleanly on a fresh database and enforces foreign-key, unique, and check constraints at the SQL layer.
  - Artifact storage streams, hashes, and verifies immutable artifacts and rejects tampered hashes.

---

## Stage C — Secure Document Pipeline (Ingestion, DOCX Parsing, Segmentation, Stable Identity)
- **Scope:**
  - Archive & XML security boundary (`archive_guard.py`: file size, ZIP entry count, expanded size, compression ratio, path traversal, symlink rejection, XXE & entity expansion disabled).
  - Format detection & capability checks (rejecting `.docm`, `.doc`, corrupt ZIPs, missing OPC parts with clear stage-specific error codes).
  - Direct OOXML `zipfile` + `lxml` DOCX parser extracting stories (`document.xml`, `header*.xml`, `footer*.xml`, `footnotes.xml`, `endnotes.xml`, `comments.xml`), tables/nested tables/merged cells, headings, lists, text boxes, hyperlinks, multi-run formatting, standalone breaks/tabs/footnote refs/drawings, protected `<w:instrText>` fields, and inline placeholders (`{var}`, `%s`, `{{key}}`).
  - Locale-aware versioned SRX-style sentence segmenter (`srx-default-v1`) covering English, European, CJK, and Arabic/Dari/Pashto (`ps-AF`, `fa-AF`/`prs`) punctuation and abbreviations.
  - Deterministic `natural_key` generation and reprocessing alignment across file versions.
- **Deliverables:** `backend/app/security/archive_guard.py`, `backend/app/filters/detector.py`, `backend/app/filters/docx/parser.py`, `backend/app/segmentation/srx_segmenter.py`, `backend/app/domain/identifiers.py`, gold & adversarial DOCX fixture generator (`backend/tests/fixtures/corpus_builder.py`).
- **Acceptance Criteria:**
  - Gold DOCX corpus files ingest cleanly with 100% expected segment order, inline tags, and structural locators.
  - Adversarial archives (ZIP bomb, path traversal, XXE DTD, malformed XML, `.docm`, `.doc`) fail safely at the exact expected stage without leaving partial DB records.

---

## Stage D — Functional Translation Editor & Concurrent Persistence
- **Scope:**
  - REST API endpoints for projects, document upload/re-upload, windowed/filtered segment queries, segment target saving/confirmation with `based_on_revision_no` + `idempotency_key`, soft segment leases, and Tier-1 Structural HTML preview.
  - Genuine React + TypeScript + `@tanstack/react-virtual` CAT Workspace:
    - Project creation & selection (`source_locale`, `target_locale`, TM/Termbase linking, file upload with diagnostic banner).
    - Virtualized bilingual segment grid with source/target columns, structural breadcrumbs, atomic clickable/keyboard-insertable tag chips, RTL directionality (`ps-AF`, `fa-AF`, `ar`), word/char counts, search & multi-facet filters.
    - Explicit save/confirm (`Ctrl+Enter`, `Ctrl+S`) + debounced autosave with honest state (`Saved`, `Unsaved`, `Saving…`, `Conflict`, `Save Failed`) and 3-way conflict resolution modal on `409 Conflict`.
- **Deliverables:** `backend/app/services/segment_service.py`, `backend/app/services/preview_service.py`, `backend/app/api/routes/*`, `frontend/src/*`.
- **Acceptance Criteria:**
  - Saved translations survive page reload and full backend process restart.
  - Stale `based_on_revision_no` writes never overwrite newer translations silently; `idempotency_key` retries are idempotent.
  - Unsaved status never flips to `Saved` until HTTP persistence succeeds.

---

## Stage E — Deterministic DOCX Reconstruction, Export Gate, and Package Validation
- **Scope:**
  - Deterministic DOCX reconstructor (`exporter.py`) supporting no-op byte preservation, direct run replacement, reordered-tag run reconstruction from `<w:rPr>` / `<w:hyperlink>` / standalone blueprints, `xml:space="preserve"` enforcement, protected fields/bookmarks/comments preservation, and RTL paragraph/run metadata policy.
  - Multi-layer post-export validator (`validator.py`): ZIP `testzip()`, XML parse of all `.xml`/`.rels`, OPC relationship target verification, `[Content_Types].xml` check, untouched-part byte-equality verification, and target text inventory check.
  - Bilingual XLIFF 1.2 export for external audit/interchange.
- **Deliverables:** `backend/app/filters/docx/exporter.py`, `backend/app/filters/docx/validator.py`, `backend/app/interchange/xliff.py`.
- **Acceptance Criteria:**
  - Unchanged package parts (`word/styles.xml`, `word/numbering.xml`, `word/media/*`, `_rels/.rels`) remain byte-for-byte identical.
  - Exported `.docx` files pass all OPC/XML validations AND open cleanly in an independent OOXML reader (`python-docx`) with verified paragraphs, table cells, headers, footers, hyperlinks, and run formatting.
  - Blocking tag/XML errors block export with segment-linked actionable guidance; translator text is never silently stripped.

---

## Stage F — QA Engine, Translation Memory, and Terminology
- **Scope:**
  - Configurable QA Engine (`qa/engine.py`): missing/extra/misnested tags, placeholder mismatches, illegal XML chars, forbidden/missing preferred terms, empty target, identical source copy, number mismatch, whitespace/terminal punctuation warnings, inconsistent translations across identical sources, plus audited warning/policy override workflow.
  - Translation Memory Engine (`tm_service.py` + `interchange/tmx.py`): exact (`100%`), context (`101%`), exact-with-tag-mismatch warning, FTS5 trigram candidate recall + token-Levenshtein / RapidFuzz + number/tag penalty reranker with explanation badges, concordance search, auto-write on segment confirmation, and TMX 1.4b import/export with duplicate/conflict reports.
  - Concept-Oriented Terminology Engine (`term_service.py` + `interchange/tbx.py`): `preferred`/`admitted`/`forbidden` terms, Latin + Pashto/Dari/Arabic-script variant normalization (`ك/ک`, `ي/ی`, ZWNJ), TBX & CSV import/export, automatic segment term recognition, and QA enforcement.
- **Deliverables:** `backend/app/qa/engine.py`, `backend/app/services/{tm_service,term_service}.py`, `backend/app/interchange/{tmx,tbx}.py`, frontend Assistance Dock tabs (TM, Terminology, QA, Revisions, Preview).
- **Acceptance Criteria:**
  - Exact, context (`101%`), and fuzzy matches return deterministic scores and explanations.
  - TMX duplicate/conflicting entries generate explicit conflict counts and obey the selected import policy.
  - Forbidden target terms trigger QA `error` findings that gate confirmation/export unless resolved or explicitly overridden by authorized role with audit reason.

---

## Stage G — Hardening, Performance, Backup/Recovery, and Full Acceptance Verification
- **Scope:**
  - Complete execution of unit, integration, migration, security, concurrency, round-trip fidelity, performance (1,500+ segment realistic DOCX & virtualized rendering), backup/restore drill (`scripts/backup_restore.py`), and unmocked React→FastAPI full-stack workflow tests.
  - Defect triage, regression tests for any discovered edge cases, and live preview verification.
- **Deliverables:** Full automated test suites + `docs/operations-and-recovery.md` + verified live server preview.
- **Acceptance Criteria:** Zero critical/high defects; 100% of executed suites passing and reported honestly with exact command outputs.

---

## Stage H — TMU Integration Preparation (Documentation & Seam Readiness Only)
- **Scope:** Document the exact integration contracts for future authorized cutover into the TMU ecosystem (`docs/tmu-integration.md`): OIDC / Supabase JWT verification adapter, `organisation_id` & RBAC role mapping, PostgreSQL `DATABASE_URL` cutover & RLS guidelines, S3/Supabase Storage `ArtifactStore` adapter, event/webhook payloads, and deployment checklist—without touching any existing VeritasCAT/TMU systems (`Directive §3`, `§13 Stage H`, `§14`).

---

## Post-v1 Expansion Roadmap (Deferred per `Report §30.2 Phases 6–8`)
1. **Phase 2 Formats:** `.xlsx` (`sharedStrings.xml` + cell reference tracking, formula protection), `.pptx` (slide relationship order + text overflow warnings), `.html`/`.xml`, `.md`, `.json`.
2. **Phase 3 Visual Rendering Sidecar:** Sandboxed headless LibreOffice container worker for Tier-2 rendered PDF/image previews with explicit font-availability telemetry (`Report §18.2`).
3. **Phase 4 Tiered PDF & OCR:** Native PDF coordinate extraction + Tesseract/PaddleOCR worker with page-level provenance (`native` vs `ocr`) and translated-DOCX output tier (`Report §10.2–10.4`).
4. **Phase 5 Enterprise MT/LLM Gateway:** Tag-token-protected MT provider connectors (Argos offline / Language Weaver / DeepL / LLM) governed by per-project confidentiality policy (`Report §23.1–23.2`).
