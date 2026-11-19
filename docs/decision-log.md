# Architecture Decision Log (ADRs)

Each decision below records context, alternatives evaluated, evidence from *The Real-World Engineering of Professional CAT Tools* (`25 Oct 2026`), licensing implications, and consequences.

---

## ADR-001: Modular Monolith Backend in Python 3.11 (FastAPI) + React/TypeScript Workspace

- **Status:** Accepted
- **Context:** We need a clean, maintainable, independently testable CAT platform supporting reliable OOXML parsing/reconstruction, relational persistence, TM/terminology/QA, and a responsive browser workspace (`Directive §3, §5`).
- **Evidence:** `Report §1.1`, `§1.7`, `§3.3`, `§6.2`, `§27.1–27.2` recommend React + TypeScript for the browser editor, a modular monolith backend to preserve transactional invariants across segments/revisions/QA/audit, and Python first for document processing (`lxml`, `zipfile`, `rapidfuzz`, `pytest`).
- **Alternatives Considered:**
  1. *Microservices across Node.js + Python + Java + Redis + ActiveMQ (MateCat-like):* Rejected for v1 (`Report §3.3`, `§5.3`, `§32.1`) due to operational complexity without scale justification and weaker cross-service transactional guarantees.
  2. *Pure Node.js/TypeScript backend + DOCX parsing:* Rejected (`Report §6.1`) because CPU-bound XML/OOXML streaming and fuzzy reranking block the Node event loop and Python's `lxml` + `rapidfuzz` ecosystem is measurably stronger for CAT filters.
  3. *Java / Okapi full stack:* Deferred (`Report §5.2`, `§25.1`) because no JVM/Maven runtime is installed in the target sandbox and Python satisfies the complete v1 DOCX/TMX/TBX/XLIFF scope cleanly.
- **Decision:** Build the Application API and isolated Document Engine modules in **Python 3.11 + FastAPI**, and the Translation Workspace in **React 18 + TypeScript + Vite**.

---

## ADR-002: Direct OPC `zipfile` + Hardened `lxml` Engine for DOCX Processing (vs `python-docx`)

- **Status:** Accepted
- **Context:** DOCX fidelity requires preserving styles, numbering, media, relationships, headers, footers, footnotes, comments, hyperlinks, tables, bookmarks, and protected fields (`Directive §6, §7`).
- **Evidence:** `Report §1.3`, `§7`, `§9.1–9.5`, `§29.2–29.3`, `§29.11–29.12` establish that `python-docx` exposes a simplified object model unsuitable as a lossless CAT filter, whereas direct ZIP + `lxml` processing preserves untouched package parts byte-for-byte and maps segments to exact run/text spans.
- **Alternatives Considered:**
  1. *`python-docx` as primary parser/writer:* Rejected for production pipeline; retained **solely in `tests/`** as an independent third-party OOXML reader oracle (`MIT` license).
  2. *LibreOffice DOCX → HTML/ODT → DOCX conversion:* Rejected (`Report §5.6`) as destructive to native Word structures.
- **Decision:** Implement a dedicated `filters/docx/` module using Python `zipfile` + hardened `lxml.etree` (`resolve_entities=False`, `no_network=True`, `dtd_validation=False`, `huge_tree=False`), preserving untouched entries byte-for-byte and reconstructing runs deterministically from stored `<w:rPr>` XML blueprints.

---

## ADR-003: Dual-Target SQLAlchemy 2.0 + Alembic Persistence (SQLite WAL Standalone + PostgreSQL Ready)

- **Status:** Accepted
- **Context:** Persistence must enforce relational integrity at the DB layer, survive restarts, handle concurrent edits safely, and avoid mutating any existing VeritasCAT/TMU database (`Directive §3, §9`). The standalone sandbox provides SQLite `3.40.1` (with `FTS5 trigram`) and no local PostgreSQL daemon, while future TMU integration targets PostgreSQL / Supabase Postgres (`Report §21.1`, `§27.4`, `§28.3`).
- **Decision:** Use **SQLAlchemy 2.0 + Alembic** with strict relational constraints:
  - In standalone mode (`sqlite:///.../tmu_cat.db`), connections automatically enable `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`, and `PRAGMA busy_timeout = 5000`, using SQLite `FTS5(tokenize='trigram')` for indexed TM/concordance candidate recall.
  - When pointed at `postgresql+psycopg://...` during Stage H TMU deployment, the exact same models and Alembic migrations run cleanly and enable `pg_trgm` GIN indexes.

---

## ADR-004: Deterministic Structural `natural_key` + Immutable `SourceFileVersion`

- **Status:** Accepted
- **Context:** Segment identities must not rely solely on visible text or fragile array indices (`Directive §7`; `Report §8.1`, `§12.2`, `§28.1`).
- **Decision:** Compute `natural_key = sha256(part_name | structural_path | ordinal_in_node | segmentation_profile_version)` scoped to an immutable `DocumentModel` / `SourceFileVersion`. Re-uploading a modified document creates a new `SourceFileVersion` and runs deterministic multi-tier alignment (`natural_key + source_hash` → `context_hash + source_hash` → `source_hash`) to carry over valid translations safely.

---

## ADR-005: Canonical Inline Tag Model & Paragraph-Safe Boundary Closure

- **Status:** Accepted
- **Context:** Inline formatting, hyperlinks, standalone elements (`<w:br/>`, `<w:tab/>`, footnote refs, drawings), and `{placeholders}` must survive editing, reordering, and sentence segmentation (`Report §13.2–13.4`).
- **Decision:** Represent tags with canonical tokens (`<g1>...</g1>`, `<x2/>`, `<ph3/>`) backed by `inline_tags` DB rows storing the exact native XML blueprint (`native_ref_json`). When sentence segmentation splits inside a formatted run, close and reopen segment-local `<gN>` pairs per segment while recording `boundary_group` metadata so each segment is self-contained in the editor and reassembles cleanly into valid `<w:r>` nodes on export.

---

## ADR-006: Two-Stage TM Retrieval + Calibrated Tag/Number-Aware Reranking & Concept Termbase

- **Status:** Accepted
- **Context:** `Report §1.5`, `§14.1–14.5`, and `§19.2` show that professional TM separates candidate recall from CAT-aware reranking and explains match penalties, while terminology must be concept-oriented and handle Pashto/Dari/Arabic character variants (`ك/ک`, `ي/ی`, ZWNJ).
- **Decision:**
  1. Hash lookup for `101%` context (`context_hash`) and `100%` exact (`source_hash`), downgrading exact text with mismatched inline tags to `99% (tags differ)` with an explicit warning.
  2. Indexed trigram candidate retrieval (top 75 candidates) followed by token-Levenshtein + character RapidFuzz composite reranking (`MIT` license) with explicit number-mismatch (`-12%`) and tag-mismatch (`-5%`) adjustments and human-readable explanation badges.
  3. Concept-oriented termbase (`term_concepts` → `terms` with `preferred`/`admitted`/`forbidden`) using locale-aware script normalization for Dari/Pashto/Arabic and case-insensitive boundary matching.

---

## ADR-007: Virtualized Bilingual Segment Grid + Atomic Tag Chip Editor (vs Generic WYSIWYG)

- **Status:** Accepted
- **Context:** `Report §1.6`, `§17.1–17.3` advise against starting with a full WYSIWYG Word clone or generic rich-text editor that invents unsupported formatting.
- **Decision:** Build a dedicated CAT Workspace in React + TypeScript using `@tanstack/react-virtual` for dynamic-height row virtualization, paired with a constrained Target Editor featuring atomic tag insertion chips, live tag-integrity validation, keyboard navigation/confirmation shortcuts, and per-segment RTL/LTR directionality.

---

## ADR-008: Soft Segment Leases + Mandatory `based_on_revision_no` Optimistic Concurrency + Idempotency Keys

- **Status:** Accepted
- **Context:** Prevent silent overwrites from stale clients and duplicate revisions on network retries (`Directive §8, §9`; `Report §20.2`, `§28.3–28.4`).
- **Decision:** Every mutation requires `based_on_revision_no` and `idempotency_key`. Mismatched revisions return HTTP `409 Conflict` with `{ base, current, attempted }` for explicit 3-way user resolution; repeated `idempotency_key` requests return the already persisted revision.

---

## ADR-009: Honest Preview Tiering (Tier-1 Structural HTML Preview in Standalone v1)

- **Status:** Accepted
- **Context:** `Report §18.1` and `§32.1` warn against presenting an approximate HTML/LibreOffice preview as proof of Word pagination.
- **Decision:** Provide a fast, sanitized **Tier-1 Structural HTML Preview** synchronized with segment selection (`click segment ↔ scroll preview`), prominently labeled with its exact fidelity tier (`Tier 1 — Logical Structure & Inline Formatting; Word Pagination Determined on Export`).

---

## ADR-010: Dependency & Open-Source Licensing Governance (`Report §7.1`, `§25.1`)

- **Status:** Accepted
- **Context:**OmegaT (`GPLv3+`) and `translate-toolkit` (`GPL-3.0-or-later`) were studied in the research report as behavioral references, not permissively licensed libraries (`Report §5.1`, `§5.4`, `§7.1`).
- **Decision:** Copy zero GPL/AGPL code. Select exclusively permissive, well-maintained libraries for the runtime stack:
  - Backend: `fastapi` (MIT), `uvicorn` (BSD-3), `sqlalchemy` (MIT), `alembic` (MIT), `pydantic` (MIT), `python-multipart` (Apache-2.0), `lxml` (BSD-3), `rapidfuzz` (MIT).
  - Test-only dependencies: `pytest` (MIT), `httpx` (BSD-3), `python-docx` (MIT — test oracle only), `openpyxl` (MIT — test oracle only), `python-pptx` (MIT — test oracle only).
  - Frontend: `react` / `react-dom` (MIT), `@tanstack/react-virtual` (MIT), `lucide-react` (ISC), `vite` (MIT), `vitest` / `@testing-library/*` (MIT).

---

## ADR-011: Unified Lossless Multi-Format Filter Architecture (`.xlsx`, `.pptx`, `.html`, `.xml`, `.md`, `.json`)

- **Status:** Accepted (`2026-11-11`, Migration `0013_multiformat_document_pipeline`)
- **Context:** Post-v1 evaluation compared four deferred roadmap tracks: (1) Multi-format native filters (`XLSX`, `PPTX`, `HTML`, `XML`, `Markdown`, `JSON`), (2) LibreOffice visual rendering sidecar, (3) PDF/OCR pipeline, and (4) cloud MT/LLM gateway. Tracks 2 and 3 require heavy native system binaries (`soffice`, `tesseract`, `poppler`) absent from `python:3.11-slim` and incompatible with Render free/starter memory budgets without paid worker infrastructure; Track 4 requires external paid LLM/MT API keys and egress outside strict air-gapped/tenant policies. Track 1 unlocks immediate localization workflows across spreadsheets, slide decks, web pages, XML bundles, technical docs, and software JSON catalogs for all roles while preserving Render + Neon + Cloudflare Pages (+ R2) deployment architecture intact.
- **Evidence:** `Report §7`, `§9.6–9.8`, `§11.1–11.4`, `§22.2`, `§24.1`.
- **Alternatives Considered:**
  1. *Use `openpyxl` / `python-pptx` / `markdown-it` re-serializers in production:* Rejected for the production write path because high-level Office/Markdown writers normalize styles, strip custom extensions/charts, or reformat untouched code blocks. Instead, `openpyxl` (MIT) and `python-pptx` (MIT) are added strictly to `[project.optional-dependencies].dev` as independent test verification oracles (mirroring `ADR-002`'s treatment of `python-docx`).
  2. *Mutate `xl/sharedStrings.xml` in-place by shared index:* Rejected (`Report §9.6`) because two cells referencing the same English shared string often require distinct context-specific Dari/Pashto translations; mutating in-place silently corrupts aliased cells across sheets.
- **Decision:**
  1. Implement six dedicated format filters (`filters/xlsx`, `filters/pptx`, `filters/html`, `filters/xml`, `filters/markdown`, `filters/json_filter`) behind a unified `filters/registry.py` dispatcher using **only Python stdlib (`zipfile`, `json`, `re`) + hardened `lxml`** in production (`0` extra runtime dependencies).
  2. Guarantee **100% byte-for-byte identity** on zero-change exports across all 7 formats, de-alias `sharedStrings.xml` per cell `(sheet, cell_ref)` while preserving `<f>` formulas untouched in `.xlsx`, coalesce shattered proofing runs while preserving `<p:sldIdLst>` slide order and media in `.pptx`, preserve `<script>`/`<style>`/`translate="no"` and reconstruct inline + attribute translations via `inline_uid` in `.html`/`.xml`, perform exact line-offset surgery preserving fenced code blocks byte-for-byte in `.md`, and preserve key order, primitive types, indentation, ARB `@meta`, and UTF-8 BOM in `.json`.
  3. Apply format-native RTL metadata (`<sheetView rightToLeft="1">` in `.xlsx`, `<a:pPr rtl="1">` in `.pptx`, `lang`/`dir="rtl"` in `.html`, `xml:lang` in `.xml`, and `@@locale` in `.json`) when exporting to RTL target locales (`fa-AF`, `prs-AF`, `ps-AF`, `ar`).
  4. Extend `processing_jobs.ck_jobs_type` and `export_deliveries.ck_deliveries_format` via reversible Alembic migration `0013_multiformat_document_pipeline` verified on both SQLite and PostgreSQL 16.2.

---

## ADR-012: Workflow configuration is versioned data, and workflow state never writes another subsystem's state

- **Status:** Accepted (`2026-11-27`, Migration `0030_workflow_orchestration`)
- **Context:** Phase 17 required configurable production processes without inventing a second
  assignment/approval/notification/audit/lifecycle system. Two temptations were rejected: (a) storing
  stages in `projects.status`, which is a six-value lifecycle enum written by project management, and
  (b) letting a workflow stage advance `source_file_versions.workflow_status` or mint approvals, which
  would make two writers of the review/QA/delivery gates.
- **Decision:**
  1. A process is **data**: an org-scoped template with immutable published versions (canonical JSON +
     SHA-256), never executable code. Publishing validates the whole definition and lists every problem.
  2. Execution is a separate, additive set of tables that *reads* the existing approval/QA/delivery
     evidence as a completion criterion and refuses to complete a stage when it is missing. It never
     writes `source_file_versions`, `document_review_decisions`, `qa_findings` or `delivery_packages`.
  3. Assignment reuses `validate_org_user_assignment`; notifications and audit reuse the existing
     services; document lifecycle stays owned by the review/QA/delivery code paths.
  4. Every mutation is optimistic-concurrency guarded (`revision`), and one live instance per project is
     enforced by a partial unique index valid on both SQLite and PostgreSQL 16.
  5. Reassignment, return, skip, pause, block, cancel and both administrator overrides require a written
     reason and produce a typed transition plus an audit event.
- **Alternatives considered:** (1) *Add stage columns to `projects`* — rejected: cannot express
  per-project ordered stages, versions, attempts or rework edges, and would couple project management to
  workflow semantics. (2) *A generic JSON "state machine" table with a background worker for SLAs* —
  rejected for this phase: no scheduler/broker may be added, so nothing could be honestly claimed as
  automated; SLA state is computed on read instead. (3) *Business-calendar SLA arithmetic* — rejected:
  unsupportable without per-tenant calendars that do not exist.
- **Consequences:** historical runs remain reproducible (digest-pinned versions), the review/QA/delivery
  gates stay authoritative, and the migration is purely additive with a downgrade that fails closed
  rather than destroying workflow history.
- **Post-review amendments (same phase):** (1) stage assignment is a workflow mutation like any other,
  so its `expected_revision` is mandatory and the compare-and-set runs before any dependent write;
  (2) `review`/`qa`/`approval` stages can never be skippable, and an evidence-bearing stage may only
  be skipped once its evidence already exists — a skip is a process shortcut, never a gate result;
  (3) a separation-of-duties override is recorded only for the assignment that actually violates the
  rule, never inferred from a cumulative counter.
