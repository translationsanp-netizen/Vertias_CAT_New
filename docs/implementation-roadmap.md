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

## Post-v1 Expansion Roadmap (`Report §30.2 Phases 6–8`)

### Implemented Post-v1 Releases on Repository Baseline
- **Release 2 Increments 1–3 (`0005`–`0007`):** Multi-TM & Multi-Termbase cascades, batch pre-translation, Find & Replace, segment-AST tracked changes (`propose`/`accept`/`reject`), revision compare & non-destructive audited restore, threaded `@mention` comments, Separation-of-Duties reviewer approval governance, watermarked controlled Delivery Packages (`DLV-YYYY-NNNN` streaming ZIP + SHA-256 `delivery_manifest.json`), and dedicated Client Handover Portal.
- **Phase 0 Security Hardening (`0008`–`0012`):** Strict RBAC & assignment-level tenant isolation, `platform_admin` governance separation, revocable server-validated Bearer sessions, HMAC login abuse protection, encrypted-outbox password policy/reset, and AES-256-GCM RFC 6238 TOTP MFA + step-up grants.
- **Post-v1 Phase 2 — Multi-Format Document Pipeline (`0013_multiformat_document_pipeline` — IMPLEMENTED):**
  - End-to-end native ingestion, deterministic `natural_key` identity, SRX/single-unit segmentation, inline tag & placeholder (`<gN>`, `<xN/>`, `<phN/>`) preservation, Dari/Pashto/Arabic (`fa-AF`, `ps-AF`, `ar`) RTL adaptation, zero-change byte-identity, verified Tier-1 structural preview, native export validation, and multi-format Delivery Package bundling across:
    1. **Excel OOXML (`.xlsx`):** De-aliased `xl/sharedStrings.xml` + rich-text cell runs + inline strings + comments, strict `<f>` formula protection, hidden-sheet warning/skip policy, RTL `<sheetView rightToLeft="1">`, and 7-layer OPC validation (`filters/xlsx/`).
    2. **PowerPoint OOXML (`.pptx`):** `<p:sldIdLst>` slide presentation order, coalesced shattered proofing runs, DrawingML tables (`a:tbl`), group shapes (`p:grpSp`), speaker notes (`ppt/notesSlides/`), RTL `<a:pPr rtl="1">`, and byte-identical preservation of slide masters/layouts/themes/media (`filters/pptx/`).
    3. **HTML5 / XHTML (`.html`, `.htm`):** Full documents & fragments, `<script>`/`<style>`/`translate="no"`/`.notranslate` exclusion, inline paired/void tag blueprints, translatable attributes (`alt`, `title`, `placeholder`, `aria-label`, `<meta content>`), and RTL `lang`/`dir="rtl"` (`filters/html/`).
    4. **Generic & Localization XML (`.xml`):** Namespaced element & mixed-content extraction, W3C ITS `its:translate="no"` & Android `translatable="false"` support, translatable attribute extraction, and hardened `lxml` reconstruction (`filters/xml/`).
    5. **CommonMark / GFM Markdown (`.md`, `.markdown`):** Line-offset surgery preserving fenced code blocks and non-translatable YAML keys byte-for-byte while extracting YAML prose frontmatter, ATX headings, lists/task-lists, blockquotes, GFM pipe tables (with `\|` escaping), inline formatting, links/images, and protected backtick code spans (`filters/markdown/`).
    6. **Structured Localization JSON (`.json`):** RFC 6901 JSON Pointer hierarchy supporting nested key-value JSON, i18next plural suffixes, Flutter ARB (`@key` developer notes preserved untouched, `@@locale` updated on export), and Chrome WebExtension `{message, description}` bundles while preserving key order, non-string types, indentation, and UTF-8 BOM (`filters/json_filter/`).
- **Post-v1 Phase 3 — Isolated Visual Rendering Sidecar (`0014_visual_rendering_sidecar` — IMPLEMENTED):**
  - Separate non-root (`UID=10001`), zero-egress (`internal: true` Docker network + proxy blackhole), read-only container headless LibreOffice worker (`sidecar/tmu_render_sidecar/`, `sidecar/Dockerfile`, `docker-compose.sidecar.yml`) rendering `.docx` (`writer_pdf_Export`), `.xlsx` (`calc_pdf_Export`), and `.pptx` (`impress_pdf_Export`) natively (`supported_native`) and `.html` via offline-sanitized print adapter `html-offline-sanitized-v1` (`supported_via_adapter`) into verified PDFs + ordered multi-page PNGs via `pypdf` + `pypdfium2`, while honestly rejecting `.xml`, `.md`, and `.json` (`unsupported`) and preserving Tier-1 Structural Preview without regression.
  - Integrated into `ProcessingJob` (`job_type='render_preview'`), `ArtifactStore` (`kind='preview'`), `VisualPreviewRender` / `VisualPreviewPage`, `VisualPreviewRenderWorker`, RBAC + assignment-isolated authenticated PDF/PNG endpoints, `fontTools` + PDF `/BaseFont` Font Availability Telemetry (including Dari/Pashto RTL open font coverage & honest substitution-detection limitation reporting), and `DocumentPreviewView` Tier-2 UI (`docs/phase3-visual-rendering-sidecar.md`).
- **Post-v1 Phase 4 — Tiered PDF Extraction & Isolated OCR (`0015_tiered_pdf_extraction_and_ocr` — IMPLEMENTED):**
  - Three-tier PDF pipeline (`backend/app/filters/pdf/`, `backend/app/security/pdf_guard.py`, `backend/app/services/pdf_service.py`): Tier 1 Native embedded coordinate/font/ruled-table extraction (`pdfplumber` + `pypdf`, zero unnecessary rasterization), Tier 2 Isolated Non-Root (`10002:10002`) Tesseract 5 OCR Worker (`ocr_worker/`, `docker-compose.ocr.yml` with verified `eng`, `fas`, `pus`, and `ara` traineddata, zero OCR binaries in the 512 MiB API image, and fail-closed `OCR_LANGUAGE_PACK_MISSING` enforcement), and Tier 3 Per-Page Hybrid selection with `3 Tr` invisible-layer duplicate suppression and versioned `POST /api/v1/documents/{id}/pdf/reprocess-ocr` carry-over.
  - Canonical `pdf_document_pages` provenance table (`45` non-alembic tables), `pdf_top_left_pt` bounding-box coordinate space, bounded `pypdfium2` + `Pillow` source-page PNG preview with interactive SVG bbox overlays & click-to-jump (`DocumentPreviewView`), logical Unicode RTL unwrapping for Dari (`fa-AF`), Pashto (`ps-AF`), and Arabic (`ar`), and Editable Reflowed Translated-DOCX deliverable export (`export_format = 'pdf_translated_docx'`, OPC + `python-docx` validated while keeping source PDFs SHA-256 immutable; `docs/phase4-pdf-extraction-and-ocr.md`).

### Remaining Deferred Post-v1 Roadmap Tracks

1. **Phase 5 Enterprise MT/LLM Gateway (`0016_mt_llm_gateway` — IMPLEMENTED):** Centralized provider-independent MT/LLM gateway (`backend/app/mt/`, `backend/app/services/mt_service.py`) with deterministic routing, tag-token-protected connectors (deterministic offline `mock`, generic OpenAI-compatible, LibreTranslate-compatible self-hosted path), bounded retries/circuit breaker/explicit-fallback policy, per-org rate limiting, `mt_usage_events` attribution, project pinning + PM/admin configuration, origin=`mt` suggestion/draft pipeline with approved-human overwrite protection, and RightDock MT tab (`docs/phase5-mt-llm-gateway.md`). The **Argos Translate offline adapter** (`argos`, `backend/app/mt/argos_provider.py`) is implemented as an additive, optional local engine: `argostranslate` is an optional extra never required by the API install, models are provisioned only by an explicit operator action (the adapter reads the local package directory and never downloads, installs or bundles anything), capability reporting is derived strictly from installed models (`argos:<src>-><tgt>` model ids and real pairs only — no fabricated Pashto/Arabic/Dari coverage, with an explicit opt-in `prs:fa` alias), deterministic BCP 47 tag→engine-code matching through a new default-preserving `MtProviderAdapter.supports_pair()` hook, distinct typed classification for dependency-missing / model-missing / unsupported-pair / empty-oversized payload / engine failure, in-process inference with no network egress and no content in diagnostics, and full reuse of the existing registry, routing precedence, project pinning, tag protection, validation, usage attribution, cache, breaker and fallback policy (`docs/phase5-mt-llm-gateway.md` §2.1). Vendor adapters (Language Weaver / DeepL / hosted LLMs) remain deferred behind the adapter guide (`Report §23.1–23.2`).
2. **Post-v1 IDML (InDesign) specialist workflow (`0017_idml_format` — IMPLEMENTED):** Spec-informed Adobe InDesign Markup filter (`backend/app/filters/idml/`) with hardened ZIP/XML package inspection, design-map-ordered story extraction, deterministic `Content`-level segment identity, protected field/geometry content, placeholder `<phN/>` round-trips, RTL (Dari/Pashto/Arabic) coverage, byte-identical no-op export, changed-`Content`-only reconstruction with post-export package validation, Tier-1-only honest preview capability, and fail-closed capability warnings (`docs/idml-indesign-workflow.md`; Report §11.4, §30.2 Phase 8). InDesign application-open fidelity remains an explicit external preflight step (Report §27.1 defers *IDML perfection*).

4. **Post-v1 YAML localization (Vue i18n & Ruby on Rails) (IMPLEMENTED):** Round-trip YAML localization filter (`backend/app/filters/yaml_filter/`, ruamel.yaml per Report §11.5) with hardened safe loading (duplicate-key rejection, alias-bomb cap, tag whitelist, depth/node limits, non-localization signature rejection), profile-aware Rails locale-root detection and Vue dictionary handling, locale+key-path segment identity, `{name}`/`%{name}`/`%s`/`%1$s`/ICU-message protection, array/non-string/empty preservation with explicit warnings, byte-identical comment-preserving no-op export, skeleton-verified translated export with determinism, Tier-1-only preview, and delivery via `0018_yaml_format` (`docs/yaml-localization-workflow.md`; Report §11.5, §2599).

4. **Post-v1 gettext PO/POT and .NET RESX specialist workflows (`0019_gettext_resx` — IMPLEMENTED):** Production-quality bidirectional resource-catalog support intentionally paired in one increment (both are keyed string-resource formats rather than prose documents):
   - **GNU gettext (`.po`, `.pot`)** in `backend/app/filters/gettext/` (`catalog.py` tokenizer with per-field physical-line preservation, `parser.py`, `exporter.py`, `placeholders.py`): catalog identity = `msgctxt` + `msgid` (`msg#<sha256[:20]>`), one segment per declared `msgstr[n]` slot with slot-faithful plural semantics, header/`Plural-Forms` metadata, translator & extracted comments, `#:` references, `#,` flags, `#|` previous values and `#~` obsolete blocks preserved verbatim, printf/positional/Python/ICU/inline-HTML placeholder protection with reorder-safe token remapping, exact-match language-gated target carry-over (`origin='import'`), byte-identical zero-change export, translated export that rewrites only affected slots and re-verifies catalog structure/plural counts/untouched fields/determinism before returning, and `.pot` template promotion to a `.po` deliverable.
   - **.NET RESX (`.resx`)** in `backend/app/filters/resx/` (`document.py`, `placeholders.py`, `splice.py`, `parser.py`, `exporter.py`): resource-key identity (`res#<sha256[:20]>`), plain-string `<value>` translation only with `<comment>` context, typed/serialized/file-ref/MIME-base64 resources preserved byte-for-byte and never deserialized or executed, dedicated `.NET` composite-format protector (`{0}`, `{1,-10:N2}`, `{0:yyyy-MM-dd}`, atomic `{{…}}` runs, fail-closed lone braces), UTF-8/XML-declaration encoding gate, byte-surgical export that splices escaped values into the original bytes (no re-serialization normalization), and post-export verification of resource structure, untouched values, placeholder integrity and determinism. Satellite files (`Strings.fa.resx`) are reported, never auto-imported.
   - Both formats add Tier-1-only capability parity (`po`/`pot`/`resx` entries in the backend + sidecar visual matrices), delivery formats `po`/`pot`/`resx` (job type stays `export_document`, exactly like YAML), and frontend format mapping (`docs/gettext-po-workflow.md`, `docs/dotnet-resx-workflow.md`; Report §11.5, §2599).
4. **Post-v1 SDLXLIFF (SDL Trados Studio) specialist workflow (`0020_sdlxliff_format` — IMPLEMENTED):** Dedicated bilingual filter (`backend/app/filters/sdlxliff/`: `dialect.py`, `segments.py`, `inline.py`, `signature.py`, `parser.py`, `exporter.py`) that extends — never modifies — the generic XLIFF 1.2 architecture: SDL-namespace dialect detection (extension is never trusted alone), **one CAT segment per `<mrk mtype="seg" mid="N">`** with Studio's `mid` as the stable identity, `seg-source`/`target` mark-set mirroring, `<sdl:seg-defs>` confirmation/lock mapping (`Draft`/`Translated`/`ApprovedTranslation`/`ApprovedSignOff`/`RejectedTranslation`/`RejectedSignOff`), supported inline codes (`g`, `bpt/ept`, `bx/ex`, `it/et`, `ph`, `x`, comment `mrk` anchors) re-emitted with their original Studio ids, `translate="no"`/locked/vendor-metadata/`alt-trans`/`doc-info`/`file-info`/`cmt-defs` preservation with post-export inventory verification, byte-identical zero-change export, deterministic changed export that rewrites only affected segment marks + state records, strict language/structure-gated target carry-over, fail-closed rejection of unsegmented units, nested segmentation, duplicate/missing `mid`s, unsupported vendor inline markup and tag-losing translations, delivery format `sdlxliff` (job type stays `export_document`), Tier-1-only capability parity (14 formats), and frontend format mapping (`docs/sdlxliff-trados-workflow.md`; Report §16.1–16.2, §30.2 Phase 8).

### Post-v1 Phase 8 — OASIS XLIFF 2.0 specialist workflow (`0021_xliff2_format` — IMPLEMENTED)

Dedicated XLIFF **2.0 core** filter (`backend/app/filters/xliff2/`: `dialect.py`, `inline.py`, `signature.py`, `parser.py`, `exporter.py`). XLIFF 2.0 is a new standard, not an extension of the 1.2 or SDLXLIFF parsers: detection by validated root QName + OASIS 2.0 namespace + `version="2.0"` (the `.xlf`/`.xliff` extension is never trusted, and a 1.2-namespaced document declaring `version="2.0"` stays rejected rather than guessed), `xliff`/`file`/`group`/`unit`/`segment`/`ignorable` structure with nested groups, deterministic `<file>#u:<unit>` + `<unit>/seg:<id>` identity shared by import and export, the full core inline vocabulary (`cp`, `ph`, `pc`, `sc`/`ec`, `mrk`, `sm`/`em`) with id/pairing/nesting/`startRef`/`dataRef` validation, `state`/`subState` mapping (both are `<segment>` attributes, never `<target>` attributes), `target/@order` validated against §4.8.2 (positive integer, 1..N of the unit's `segment`+`ignorable` children, unique after resolving implicit sibling positions — violations are `XLIFF2_INVALID_TARGET_ORDER`), preserved verbatim on export and re-import with the limitation `xliff2.target_order_not_interpreted` reported per file because content is never reordered by it, `translate`/`canResegment`/`xml:space` validation, `<notes>`/`<originalData>`/`<skeleton>`/module-namespace/vendor-namespace preservation (reported as preserved-but-not-interpreted), strict target carry-over (declared language, protected content, approved state, inline structural compatibility), byte-identical zero-change export, skeleton-preserving changed export verified by a re-parsed structural inventory (per-segment source SHA-256, attribute snapshots, foreign-element hashes) with fail-closed `EXPORT_RECONSTRUCTION_FAILED` / `EXPORT_PACKAGE_VALIDATION_FAILED` instead of silent normalization, delivery format `xliff2` via `0021_xliff2_format` (job type stays the generic `export_document`; `ck_jobs_type` untouched), Tier-1-only capability parity across backend and sidecar (15 formats, `supported=False`, no fabricated visual rendering), health/capability and frontend exposure (`XLIFF 2.0 (.xlf)` label), and honest scope: XLIFF **2.0 only** — 2.1/2.2 and interpretation of the optional modules, `subFlows` and `<skeleton>` reconstruction are explicitly deferred (`docs/xliff2-interchange-workflow.md`; Report §16.1–16.2, §30.2 Phase 8). *Follow-up: XLIFF 2.1 is now implemented as a version-dispatched profile over this engine — see the Phase 9 entry above; the 2.0 filter, its fixtures and its behaviour are unchanged. XLIFF 2.2 is now implemented as
its own Phase 10 profile (see below).*
### Post-v1 Phase 8 — memoQ MQXLIFF specialist workflow (`0022_mqxliff_format` — IMPLEMENTED)

Dedicated memoQ bilingual filter (`backend/app/filters/mqxliff/`: `dialect.py`, `segments.py`,
`inline.py`, `signature.py`, `parser.py`, `exporter.py`). MQXLIFF is **not** a renamed XLIFF 1.2
file, so it is neither a `.mqxliff` entry in the generic XLIFF filter nor an extension of the
SDLXLIFF parser:

- **Dialect detection by evidence, never by extension.** Root `xliff` + OASIS 1.2 namespace +
  `version="1.2"` **plus** memoQ namespace *usage* (the literal `MQXliff` URI on attributes and
  elements such as `mq:id`, `mq:status`, `mq:docinformation`, `mq:tagdefinition`). A `.mqxliff`
  upload without that usage is refused (`MQXLIFF_DIALECT_UNRECOGNIZED`, with the "plain XLIFF for
  other tools" re-export hint) instead of being guessed into the generic filter; conversely a
  genuine memoQ file saved as `.xlf`/`.xliff` is routed to this filter. `.mqxlz` (ZIP package) is
  refused as `MQXLIFF_PACKAGE_UNSUPPORTED`; a memoQ document renamed `.mxliff` is refused as
  `MXLIFF_DIALECT_UNRECOGNIZED` (`reason="memoq_dialect_detected"`) with a rename hint, because
  Phrase/Memsource MXLIFF is now its own supported dialect (see the entry below).
- **Segment model.** One CAT node and **one CAT segment per `<trans-unit>`** (memoQ already
  segmented the document: no `<seg-source>`, no `<mrk mtype="seg">`), identity
  `<file-key>#tu-<index>:<id>`; `mq:segmentguid` is never used as identity because memoQ does not
  keep it stable across re-exports. Locked units (`translate="no"` and/or `mq:locked="locked"`) and
  empty units are preserved and reported, never offered for translation.
- **State mapping (verified 7-value domain).** `NotStarted` → untranslated (shipped text never
  imported), `PartiallyEdited` → `translated`, `PreTranslated`/`MachineTranslated` → `draft`,
  `ManuallyConfirmed` → `confirmed`, `Reviewer1Confirmed`/`Proofread` → `reviewed`; unknown values
  are preserved, reported and refused on export (`MQXLIFF_UNKNOWN_STATE`). The export mapping is a
  round-trip fixed point (`draft`↔`PreTranslated`, `translated`↔`PartiallyEdited`,
  `confirmed`↔`ManuallyConfirmed`, `reviewed`↔`Proofread`); `mq:percent` and memoQ history are
  never recomputed.
- **Preservation.** The whole `<header>` (tool block, `mq:export-path`, `mq:docinformation`,
  CDATA-embedded `mq:details` inside `mq:versioninfos`, `mq:tagdefinition`), per-unit history
  (`mq:minorversions`/`mq:historical-unit`, `mq:insertedmatch`, `mq:commitinfos`,
  `mq:startingws`/`mq:endingws`), versioned `mq:warnings*`, `<note>`, `alt-trans`,
  `<context-group>` (`x-mmq-structural-context`) and unknown memoQ attributes are never rewritten.
  memoQ inline codes (`g`, `bpt/ept`, `bx/ex`, `it/et`, `ph` with nested `mq:rxt` payload, `x`,
  non-seg `mrk`) are re-emitted as the elements they were, on their original ids; targets whose
  ids memoQ renumbered per container are paired structurally (element kind + nesting depth), never
  by a global id map.
- **Export.** Byte-identical zero-change export (source bytes returned untouched, BOM included);
  changed export rewrites only the affected `<target>` content plus `mq:status` (and clears a stale
  `mq:segmentproofread` flag on rewritten, non-`Proofread` units), then re-parses the deliverable
  and verifies the unit inventory, per-unit source signatures, protected-unit state, memoQ
  element/attribute counts and the expected translation signature — any deviation raises
  `EXPORT_PACKAGE_VALIDATION_FAILED`; tag-losing translations and multi-segment payloads raise
  `EXPORT_RECONSTRUCTION_FAILED`. Output is deterministic.
- **Integration.** Delivery format `mqxliff` via `0022_mqxliff_format` (only the
  `ck_deliveries_format` check constraint changes; the job type stays the generic
  `export_document`), health/capability lists, Tier-1-only preview with an honest
  "no page geometry, no fabricated page preview" Tier-2 capability in both the backend matrix and
  the sidecar, and frontend format mapping (`memoQ (.mqxliff)`).
- **Honest scope.** MQXLIFF only (XLIFF 1.2 based): `.mqxlz` packages, memoQ `mq:insertedmatch`
  content interpretation, XLIFF 2.x memoQ exports, comment *authoring* and match-rate recalculation
  are explicitly out of scope and documented (`docs/mqxliff-memoq-workflow.md`; Report §16.1–16.2,
  §30.2 Phase 8).

3. **Post-v1 XLIFF 1.2 bidirectional interchange (IMPLEMENTED):** OASIS XLIFF 1.2 import completing the existing export (`backend/app/filters/xliff/`): hardened XML detection (root/version/XXE guards), deterministic `file#tu-index:id` segment identity, supported inline-code mapping (`g`, `bpt/ept`, `bx/ex`, `it/et`, `ph`, `x`, `mrk` unwrap) with fail-closed `XLIFF_UNSUPPORTED_INLINE`, protected `translate="no"` inventory, strict target carry-over (`origin='import'`, language/structural/QA gating), skeleton export preserving notes/vendor metadata byte-for-byte with byte-identical zero-change output and validated translated export, RTL coverage, honest Tier-1-only preview (`docs/xliff-interchange-workflow.md`; Report §16.1–16.2). Vendor dialects are **not** handled by this filter: SDLXLIFF, OASIS XLIFF 2.0, memoQ MQXLIFF, Phrase/Memsource MXLIFF and Wordfast TXLF are implemented by their own dedicated filters (see the Phase 8 entries below), XLIFF **2.2** has its own Phase 10 workflow with its own core namespace (Report §16.2 rule 1).

### Post-v1 Phase 8 — Phrase/Memsource MXLIFF specialist workflow (`0023_mxliff_format` — IMPLEMENTED)

Dedicated Phrase TMS (formerly Memsource) bilingual filter (`backend/app/filters/mxliff/`:
`dialect.py`, `segments.py`, `inline.py`, `signature.py`, `parser.py`, `exporter.py`). MXLIFF is
XLIFF 1.2 *shaped* but not XLIFF 1.2 *semantically*: it has no `<seg-source>`, no `<mrk>`
segmentation, no `state`/`state-qualifier`, and **no XLIFF inline elements at all** — inline
markup is encoded as `{n}`/`{n>text<n}` tokens inside the text. It is therefore neither a
`.mxliff` entry in the generic XLIFF filter, an extension of the SDLXLIFF parser, nor a variant
of the memoQ filter:

- **Dialect detection by evidence, never by extension.** Root `xliff` + OASIS 1.2 namespace +
  `version="1.2"` **plus** the literal `http://www.memsource.com/mxlf/2.0` namespace declared
  **and used** (`m:version`, `m:level`, `m:confirmed`, `m:tunit-metadata`, …). A `.mxliff` upload
  with only a declared-but-unused `m:` prefix, or none at all, is refused
  (`MXLIFF_DIALECT_UNRECOGNIZED`, reason `mx_namespace_declared_without_usage` /
  `no_mx_namespace_evidence`) with the "re-export as plain XLIFF for other tools" hint instead of
  being guessed into the generic filter. Conversely a genuine Phrase file saved as `.xlf`/`.xliff`
  is routed here, a memoQ file renamed `.mxliff` is refused as dialect confusion, and a Phrase
  file renamed `.mqxliff` is refused by the memoQ filter with a rename hint.
- **Segment model.** One CAT node and **one CAT segment per `<trans-unit>`** (Phrase already
  segmented the document), identity `<file-key>#tu-<index>:<id>`; the TU `@id` prefix
  (`<task-uid>:<index>`) is *not* stable across re-exports, so it is preserved but never used as
  identity. Empty units (`<source/>`) and locked/protected units (`m:locked="true"`,
  `translate="no"`) are preserved and reported, never offered for translation.
- **State mapping (verified `m:confirmed` × `m:level` model).** There is no `m:status`. Import:
  `m:confirmed="0"` with text → `translated`; `0 < confirmed < level` → `confirmed`;
  `level > 1 && confirmed >= level` → `reviewed`; `level == 1 && confirmed >= 1` → `confirmed`;
  no target and no confirmation → `untranslated` (never imported). Unknown or inconsistent
  combinations are preserved, reported and refused on export (`MXLIFF_UNKNOWN_STATE`). Export:
  `draft`/`translated` → `"0"`, `confirmed` → `"1"`, `reviewed` → `str(m:level)` — a `reviewed`
  segment on a `m:level="1"` file is refused (`MXLIFF_STATE_NOT_REPRESENTABLE`) rather than
  silently downgraded.
- **Inline model.** `{n}` → `<xN/>`, `{n>translatable<n}` → `<gN>…</gN>`, letter-id pairs
  (`{i>…<i}`, intrinsic formatting with no `m:mark` entry) → `<gN>` with `intrinsic=True`,
  `{n}`/`{{var}}`-style prototype placeholders → `<phN/>`. Crossed, unpaired or unknown marks, and
  placeholder detail that disagrees with the encodings Phrase documents, raise
  `MXLIFF_MALFORMED`/`MXLIFF_UNSUPPORTED_INLINE`; nothing is flattened or dropped.
- **Preservation.** `<m:in-ctx-preview-skel>` (prefixed **or** unprefixed, CDATA XHTML),
  `<m:metadata-schema>`/`<m:metadata>`, `<m:annotations>`, `<m:comment>`, `<note>`,
  `<context-group>` (`x-file-part`, `x-key`, `x-max-len`, `sub-trans-unit`), `<m:extra><m:users>`,
  `<m:tunit-metadata>`/`<m:tunit-target-metadata>`, `<m:latest-trans-props>`, `alt-trans`
  (`match-quality`, `origin`), `m:score`/`m:gross-score`/`m:trans-origin`/`m:trans-origin-detail`,
  `m:created-*`/`m:modified-*` and unknown `m:*` items (the namespace is versioned, `m:version`
  increments) are never rewritten. Phrase is not a VeritasCAT user, so no Phrase metadata is
  fabricated on export.
- **Export language integrity.** Every `<file target-language="…">` is validated against the
  authoritative project/source-file-version target locale *before* anything is modified — missing,
  structurally malformed, unsupported, unusable, differing or mixed-language declarations are
  refused with `MXLIFF_TARGET_LANGUAGE_MISMATCH`, declarations are re-verified unchanged afterwards,
  and the byte-identical no-op path runs the same gate. Validation happens in three stages: raw
  separator/character structure (before the platform canonicalizer, which drops empty subtags), RFC
  5646 syntax, then usability for a target language — so policy refusals (grandfathered, extlang,
  private-use-only, `und`/`mul`/`zxx`) are reported in their own class rather than as malformed
  syntax (`docs/mxliff-phrase-workflow.md` §6.1, §6.1.1).
- **Export.** Byte-identical zero-change export (source bytes returned untouched, BOM preserved);
  changed export rewrites only the affected `<target>` content plus `m:confirmed` (and only the
  required `m:*` fields), then re-parses the deliverable and verifies the unit inventory,
  per-unit source signatures, protected-unit state, Phrase element/attribute counts, metadata
  preservation and the expected translation signature — deviations raise
  `EXPORT_PACKAGE_VALIDATION_FAILED`; tag-losing translations and multi-segment payloads raise
  `EXPORT_RECONSTRUCTION_FAILED`. Output is deterministic.
- **Integration.** Delivery format `mxliff` via `0023_mxliff_format` (only the
  `ck_deliveries_format` check constraint changes; the job type stays the generic
  `export_document`), health/capability lists, Tier-1-only preview with an honest "no page
  geometry, no fabricated page preview" Tier-2 capability in both the backend matrix and the
  sidecar, and frontend format mapping (`Phrase/Memsource Bilingual (.mxliff)`).
- **Honest scope.** Bilingual MXLIFF only: `.mxlz`/zipped packages, ICU `sub-trans-unit`
  semantics, `m:repetition-exception` semantics, comment/annotation *authoring*, match-rate
  recalculation and any Phrase API integration are explicitly out of scope and documented
  (`docs/mxliff-phrase-workflow.md`; Report §16.1–16.2, §30.2 Phase 8).

### Post-v1 Phase 9 — OASIS XLIFF 2.1 specialist bilingual workflow (`0025_xliff21_format` — IMPLEMENTED)

A **version-dispatched XLIFF 2.1 profile** over the merged 2.0 engine
(`backend/app/filters/xliff21/{dialect,profile,parser,exporter}.py` + the shared
`backend/app/filters/xliff2/*` primitives). XLIFF 2.1 (OASIS Standard, 13 February 2018) keeps
the 2.0 core namespace *and* the 2.0 core schema, so the namespace proves nothing: dispatch is an
exact, allow-listed comparison of `@version` on the validated root QName.

- **Dialect evidence.** 2.1 changed two things and demoted one (Appendix C): *Advanced Validation
  methods* (Schematron/NVDL), *native ITS 2.0 support* (new ITS Module), and Change Tracking
  demoted to an **informative extension** (no longer XLIFF-defined). A core-XSD bug fix typed
  `srcLang`/`trgLang` as `xs:language`, and the omitted `xml:lang` constraint on `<source>` was
  restored. The published Schematron asserts nothing about `@version`, so version rules are not
  delegated to it.
- **Enforced 2.1-only constraints.** `trgLang` required iff a `<target>` exists (§4.2.2.1);
  `xs:language` lexical space; explicit `xml:lang` must equal the document language
  (§4.2.2.12/13); ITS Module structure and reference resolution (§5.9.11/§5.9.12); document-wide
  `xml:id` uniqueness; Change Tracking shape (§5.6.4). 2.2 content is never accepted here: a
  `version="2.2"` declaration in the 2.0/2.1 namespace is `XLIFF2_VERSION_UNSUPPORTED`, and a
  2.2-core-namespace document handed to the 2.1 parser is
  `XLIFF21_CORE_NAMESPACE_UNSUPPORTED` — while *detection* routes it to the dedicated 2.2
  profile (Phase 10). Nothing is ever downgraded.
- **ITS and Change Tracking.** Structurally validated, counted and **preserved verbatim**; data
  categories and revision semantics are explicitly **not interpreted**, and the machine-readable
  `capability_profile` plus a preservation warning say so. The `changetracking:2.1` spelling
  (which appears only in a stray Schematron `<sch:ns>`) is treated as extension content and
  reported, not silently normalised.
- **Round-trip.** Byte-identical zero-change export (BOM/declaration intact); changed export
  rewrites only authorised `<target>`/`state` content and is proven by re-parsing, re-validating
  the 2.1 constraints and comparing the structural inventory (per-`<source>` SHA-256, ITS/CT/
  module foreign-content digests, target attribute snapshots); deterministic output; stable
  re-import identity. `version="2.1"` is never normalised to `"2.0"`.
- **Integration.** Delivery format `xliff21` via `0025_xliff21_format` (only
  `ck_deliveries_format` changes; the job type stays the generic `export_document`), config knob
  `max_xliff21_its_items` (unit/segment/depth ceilings reuse `max_xliff2_*`), 11 typed
  `XLIFF21_*` diagnostics, health/capability metadata, Tier-1-only preview with an honest
  "no page geometry, no fabricated page preview" Tier-2 capability in the backend matrix **and**
  the sidecar, and frontend mapping (`XLIFF 2.1 (.xlf)`).
- **Honest scope.** ITS interpretation, Change Tracking accept/reject, Schematron/NVDL execution
  and zipped `.xlf` packages are out of scope and documented in
  `docs/xliff21-interchange-workflow.md`. XLIFF 2.2 is implemented separately in Phase 10.

### Post-v1 Phase 10 — OASIS XLIFF 2.2 specialist bilingual workflow (`0026_xliff22_format` — IMPLEMENTED)

A **dedicated XLIFF 2.2 profile** (`backend/app/filters/xliff22/{dialect,profile,parser,exporter}.py`)
that reuses the shared 2.x engine only where the standard says the assumption still holds. XLIFF
2.2 is an **OASIS Committee Specification (13 March 2025)**, *not* an OASIS Standard, and it is
never described as ratified.

- **The decisive change: its own core namespace.** 2.2 moved the core vocabulary to
  `urn:oasis:names:tc:xliff:document:2.2`, so — unlike 2.1 — dispatch can key on the namespace,
  with the exact raw `@version="2.2"` confirmed as an independent second gate. Every 2.0 module
  keeps its `…:2.0` URI; ITS (`http://www.w3.org/2005/11/its`), ITSM (`…:itsm:2.0`) and the new
  Plural/Gender/Select module (`…:pgs:1.0`) are added. Part 2 §1.1 states that all valid 2.0/2.1
  files remain valid 2.2 files, which is why the traversal/inline/identity layers are shared —
  not because the versions are treated as interchangeable.
- **Shared-engine change, scoped not widened.** The engine's core-namespace predicates became a
  `ContextVar` (default: the 2.0 namespace) and `document_inventory`/`inline_inventory` now infer
  the namespace from the element they are handed. The latter fixed a real latent bug: a 2.2
  document previously inventoried as `{files:0, units:0, containers:0}`, making
  `structure_inventory_equal` vacuously true. The 2.0 and 2.1 profiles still gate the root
  namespace inside their own `validate_root` before any traversal, so neither became more
  permissive.
- **Enforced 2.2-only constraints.** Root content model `notes? → mda:metadata? → file+` with
  strict order and cardinality; `version`+`srcLang` required and `trgLang` required **iff** a
  `<target>` exists; `xs:language` on `srcLang`/`trgLang` and `xml:lang` agreement;
  `note/@ref` resolved against the **enclosing unit** (side-aware: `t=` prefix → target side only)
  with the **whole fragment expression** validated (Part 2 §2.1–§2.3: grammar, no duplicate
  prefixes, `f`→`g`→`u` order, exactly one terminal selector and last, declared ancestor
  selectors matched against the real ancestry, relative references inheriting omitted selectors,
  absolute references required to name the unit) and with the selector character set being the
  **exact** XML 1.0 ``NMTOKEN``/``NameChar`` production rather than a ``\w`` approximation
  (combining marks accepted, ``U+00AA``/``U+00B2`` refused);
  mixed 2.0/2.2 core namespaces refused as namespace confusion before the content model runs;
  13 typed `XLIFF22_*` diagnostics.
- **Plural / Gender / Select (§4.9).** Namespace `urn:oasis:names:tc:xliff:pgs:1.0`, schema
  `plural_gender_select.xsd`, **no module elements**: `pgs:switch` on `<unit>` and `pgs:case` on
  `<segment>`, selector keywords `plural|ordinal|gender|select`, per-selector value spaces and the
  arity rule (`switch` length MUST equal `case` length) are all validated. **Each `case` segment
  is an independent CAT segment — variants are never flattened**, and `switch`/`case` are never
  rewritten. Variant-set remodelling is explicitly unsupported and not offered.
- **Change Tracking removed.** Appendix D item 09 deleted the extension from 2.2 and no schema is
  published for it, so the content is preserved byte-for-byte and reported
  (`xliff22.change_tracking_removed`) instead of being validated against a specification that no
  longer defines it.
- **Module matrix (honest).** Fully interpreted: core grammar + PGS variant separation.
  Validated-and-preserved, not interpreted: `note/@ref`, ITS/ITSM. Preserved without
  interpretation: `metadata`, `matches`, `glossary`, `fs`, `resourcedata`, `sizerestriction`,
  `validation`, vendor extensions. Explicitly refused/reclassified: an undefined
  `…:metadata:2.2` root child and the stray `changetracking:2.1` spelling.
- **Round-trip.** Byte-identical zero-change export (BOM/declaration intact); changed export
  rewrites only authorised `<target>`/`state` content, is re-validated at the exporter boundary
  and is proven by re-parsing and comparing the structural inventory; deterministic output; stable
  re-import identity.
- **Integration.** Delivery format `xliff22` via `0026_xliff22_format` (only
  `ck_deliveries_format` changes; the job type stays the generic `export_document`), config knob
  `max_xliff22_pgs_variants` (default 500; unit/segment/depth ceilings reuse `max_xliff2_*`),
  health/capability metadata, Tier-1-only structural preview in backend **and** sidecar, and
  frontend mapping (`XLIFF 2.2 (.xlf)`).
- **Evidence limitation (recorded).** The normative 2.2 XSDs are not retrievable from this
  environment (every `…/schemas/*.xsd` request returns HTTP 500), so schema-level rules are
  reproduced from the normative prose of Parts 1 and 2 plus the schema index. This is stated in
  `docs/xliff22-interchange-workflow.md` rather than presented as schema-validated.

### Post-v1 Phase 11 — Android `res/values` localization resource workflow (`0027_android_resources_format` — IMPLEMENTED)

A **dedicated Android string-resource filter** (`backend/app/filters/android_resources/`:
`document.py`, `placeholders.py`, `splice.py`, `parser.py`, `exporter.py`). Android values files
are typed resource tables (`R.string.*`), not prose: a generic XML round-trip would lose resource
identity, merge plural quantity variants, offer `translatable="false"` secrets to translators and
rewrite `%1$s` / `<xliff:g>` payloads as words. The generic XML filter is untouched and plain XML
documents are never reclassified.

- **Detection by evidence, never by extension.** `.xml` is shared by every XML document. A
  document is Android only when its root is `<resources>` (no foreign root namespace, no child in
  a namespace Android does not use) **and** structural evidence exists: a `<string>`,
  `<string-array>` or `<plurals>` child with a valid AAPT2 resource `name` (decisive), or
  `tools:locale` plus a named child, or a three-or-more-entry AAPT2 resource table. A bare
  `xmlns:android` declaration, a `<resources>` *child* of another root and a foreign-namespace
  `<resources>` vocabulary (RDF/XML) are all counter-evidence and keep the generic XML workflow.
  A `tools:locale` values file with unusable names is refused as `ANDROID_MALFORMED` rather than
  silently demoted; a `<resources>`-rooted document that fails the hardened parse or depth guard
  is re-typed through the Android loader so the caller still gets `ANDROID_MALFORMED` /
  `XML_DEPTH_EXCEEDED`.
- **Identity.** `android:string#<name>[|product=…]`,
  `android:string-array#<name>[|product=…]|item=<n>`,
  `android:plurals#<name>[|product=…]|quantity=<q>` — type + name + product + plural quantity +
  array position, bounded (`name` ≤ 200, `product` ≤ 64, identity ≤ 480 characters). `product`
  variants are distinct resources; array position is part of the identity because Android arrays
  are positional. One node/segment per unit (`context_key` = the identity, so 101 % context
  matches can never collide between plural variants); no sentence splitting, because a UI string
  must carry its whole placeholder set.
- **Plural semantics.** `zero/one/two/few/many/other` are **independent CAT segments** with
  independent revisions/status — never merged, never flattened. Missing, duplicated or unknown
  quantities are typed refusals; a `<plurals>` without `other` is accepted and reported
  (`android.plurals_missing_other`) instead of being invented.
- **Value protection.** `java.util.Formatter` grammar (`%[index$][flags][width][.precision]
  conversion`, `%t<suffix>`, `%%`) — including the decimal-float `%f` — is tokenised into `<phN/>`
  (the uppercase `%F` is protected and reported as non-Java rather than silently accepted); positional reordering is allowed
  (token multiset, not order), removal/duplication/editing/invention is refused, malformed payloads
  are refused at import with an actionable hint, and `formatted="false"` keeps literal `%` as
  prose. `<xliff:g>` is one atomic token keyed by its exact source bytes (so `id`/`example` can
  never drift); the documented inline styling elements become paired `<gN>` tags with exact
  open/close byte blueprints; comments inside a value become atomic `<xN/>` tokens.
- **Preservation & verification.** Byte-identical zero-change export (BOM preserved). Changed
  export splices only authorized value spans — comments, namespaces, attribute quoting/order,
  unknown resource elements, `<style>` bodies, `tools:` metadata, XML declaration, CRLF and the
  trailing newline keep their bytes — then rescans/reparses the deliverable and verifies resource
  inventory, identity sequence, attributes, untouched bytes, placeholders and determinism, plus
  the import-time value digest (source skeleton tampering is refused). Protection is enforced at
  the exporter boundary: a `translatable="false"` resource can never receive prose.
- **Security.** Hardened XML boundary (DTD/XXE/entity/depth/size), UTF-8-only encoding gate,
  duplicate-identity and duplicate-quantity rejection, `max_android_resources` (default 100 000),
  and nine typed `ANDROID_*` diagnostics. A refused import leaves no document, node, segment or
  queued job (only the terminal `failed_final` ingest audit record).
- **Integration.** Delivery format `android_resources` via `0027_android_resources_format` (only
  `ck_deliveries_format` changes; the job type stays the generic `export_document`, so
  `ck_jobs_type` is untouched), health/capability metadata, frontend mapping (`.xml` deliverable,
  "Android resource" label), and Tier-1-only structural preview in the backend **and** sidecar
  (`supported=False`, `fidelity_tier=null`, no fabricated page rendering — Android resources have
  no page geometry).
- **Honest scope.** Single `.xml` file per upload: no `values-xx/` tree discovery, no `.aab`/`.apk`
  inspection, no AAPT2 compilation or `R.*` reference resolution. Resource types the workflow does
  not translate (`dimen`, `color`, `bool`, `integer`, `fraction`, `drawable`, `style`, `attr`,
  `declare-styleable`, `<item type>`, `<array>`, `<integer-array>`, `<public>`, `<overlayable>`,
  `<skip>`, `<eat-comment>`, foreign-namespace elements) are preserved byte-for-byte and reported,
  never flattened into prose (`docs/android-resource-workflow.md`).

### Post-v1 Phase 12 — Apple `.strings` / `.stringsdict` / `.xcstrings` localization workflow (`0028_apple_localization_format` — IMPLEMENTED)

A **dedicated Apple string-resource filter** (`backend/app/filters/apple_localization/`:
`loading.py`, `placeholders.py`, `strings_syntax.py`, `stringsdict_syntax.py`,
`xcstrings_syntax.py`, `splice.py`, `document.py`, `parser.py`, `exporter.py`). The three Apple
formats are unrelated grammars that all masquerade as something generic: an OpenStep `.strings`
table looks like prose to a text filter, a `.stringsdict` looks like ordinary XML, and an
`.xcstrings` looks like a plain JSON resource. Each generic route silently destroys plural
categories, variation paths, localization states and key identity, so they were never wired to
the generic filters.

- **Detection by structure, never by extension.** The extension only proposes a dialect and the
  dialect's own hardened reader must accept the structure: `.strings` must parse as an OpenStep
  table (an XML-plist `.strings` or binary plist is refused with a conversion hint),
  `.stringsdict` must be a `<plist>` with exactly one top-level `<dict>`, and `.xcstrings` must
  be JSON whose root carries `version` + `sourceLanguage` + `strings`. Conversely a `.json` file
  that is really a String Catalog and a `.xml` file that is really a stringsdict are recognised
  from their content, while generic JSON (even with a `version` field) and generic XML keep their
  existing workflows.
- **Identity and segmentation.** `key:<key>` for `.strings`;
  `key:<key>\u0001format` plus `key:<key>\u0001<variable>\u0001<category>` for `.stringsdict`;
  `catalog:<key>` / `catalog:<key>|plural:few` / `catalog:<key>|plural:one|device:iphone` for
  `.xcstrings`. One node and one segment per unit (`context_key` = identity, no sentence
  splitting, so 101 % context matches cannot collide between plural categories or device
  variants). Duplicate keys, duplicate JSON members and duplicate categories are typed refusals,
  never silent last-wins overwrites.
- **Value protection.** Apple's Foundation format grammar — `%[argnum$][flags][width][.precision][length]<conversion>`
  over `@ d D i u U o O x X f F e E g G a A c C s S p` plus `%%` — is tokenised into `<phN/>`;
  `%#@variable@` references are atomic tokens; a literal `%` that cannot start a conversion is
  protected as a literal-percent token and reported. Reordering is allowed (token multiset),
  while removal, duplication, editing and invention are refused; malformed source conversions
  are refused at import and an undefined stringsdict variable reference is refused rather than
  left to crash at runtime. Document syntax (OpenStep escapes, XML entities, JSON escapes) is
  decoded on import and re-applied on export, so translators never edit syntax.
- **Plural and variation semantics.** `.stringsdict` categories are independent units, `other` is
  required (`APPLE_STRINGSDICT_MISSING_OTHER`), category-like misspellings are refused and
  non-plural variable dictionaries are preserved untouched rather than interpreted. In
  `.xcstrings`, every plural/device leaf (including device variations nested inside plural
  variations) is its own unit; existing localization `state`s are never rewritten, an existing
  target localization only has its `value` replaced, and a wholly missing target localization is
  created only in the shape Xcode writes (`stringUnit` with `state: translated`), counted in the
  validation report. A missing matching variation path is refused — no category or device
  variation is ever fabricated.
- **Preservation & verification.** Byte-identical zero-change export (UTF-16 and CRLF included).
  Changed export splices only authorised value spans (comments, key order, layout, XML
  declaration and DOCTYPE, unknown metadata, states, `substitutions` and untouched values keep
  their bytes), then masks the authorised spans in source and output and requires equality,
  re-reads the deliverable to compare inventory/identity/variation paths, re-verifies the emitted
  placeholder tokens, compares `.xcstrings` against a predicted catalogue model (so states,
  `sourceLanguage`, `version` and unknown fields cannot drift), refuses import-time skeleton
  tampering via per-unit SHA-256, and re-runs the plan for determinism.
- **Security.** Encoding is never guessed (UTF-32, BOM-less UTF-16, Latin-1 and UTF-16 JSON are
  refused with `APPLE_UNSUPPORTED_ENCODING`), XXE/entity expansion and non-standard DOCTYPEs are
  refused before parsing while Apple's standard plist DOCTYPE is blanked before a network-free
  non-validating parse, the String Catalog is read by a span-exact JSON scanner that refuses
  duplicate members, and `max_apple_units` / `max_apple_structure_depth` /
  `max_apple_structure_nodes` / `max_single_xml_bytes` fail closed with `APPLE_LIMIT_EXCEEDED`.
  Diagnostics carry structural labels, reason codes, counts and declared language tags only —
  never source or target text.
- **Integration.** Delivery formats `apple_strings`, `apple_stringsdict` and `xcstrings` via
  `0028_apple_localization_format` (only `ck_deliveries_format` changes; the job type stays the
  generic `export_document`, so `ck_jobs_type` is untouched), health/capability metadata,
  frontend upload/deliverable mapping, and Tier-1-only structural preview in the backend **and**
  sidecar (`supported=False`, `fidelity_tier=null`, no fabricated page rendering — none of the
  three formats has page geometry).
- **Honest scope.** One file per upload: no `.lproj` tree, `.xcstrings` project bundle,
  `.app`/`.ipa` discovery, no `genstrings`/`xcodebuild`/`plutil` invocation, no `NSLocalizedString`
  call-site resolution, no generated-symbol validation and no compilation. The `.xcstrings`
  surface is documented as **observed** (Apple publishes no schema): versions `1.0`/`1.1` only,
  every unknown field preserved verbatim (`docs/apple-localization-workflow.md`).

### Post-v1 Phase 8 — Wordfast TXLF specialist workflow (`0024_txlf_format` — IMPLEMENTED)

Dedicated Wordfast bilingual filter (`backend/app/filters/txlf/`: `dialect.py`, `segments.py`,
`inline.py`, `signature.py`, `parser.py`, `exporter.py`, `language.py`). TXLF is XLIFF 1.2 *plus*
the **gs4tr extension namespace** (`http://www.gs4tr.org/schema/xliff-ext`, inherited from
GlobalSight); the extension carries file counters, `gs4tr:uuid`, `gs4tr:locked`, `gs4tr:editStatus`,
`gs4tr:score`/`gs4tr:repscore`, the escaped `gs4tr:seginfo` audit payload and the `gs4tr:ws`
whitespace padding element, and `<header><skl><internal-file>` holds the original document. It is
therefore neither a `.txlf` entry in the generic XLIFF filter, an extension of the SDLXLIFF/memoQ/
Phrase parsers, nor an alias of any of them.

- **Dialect detection (evidence, never the extension).** `txlf-wordfast-v1` requires actual gs4tr
  **usage**; a bare namespace declaration is not evidence, a plain XLIFF renamed `.txlf` is refused
  as `TXLF_DIALECT_UNRECOGNIZED` with a "use the generic XLIFF filter" hint, memoQ/XLIFF 2.0 files
  renamed `.txlf` are named as the dialect they are, and a genuine TXLF renamed `.xlf` is still
  detected as `txlf`.
- **Import.** One node per `<trans-unit>` with deterministic identity `file key::unit id` (never
  `gs4tr:uuid`), one segment per unit or one per `<mrk mtype="seg" mid>` mark, OASIS inline codes
  (`g`, `bpt/ept`, `bx/ex`, `it`, `et`, `ph`, `x`, non-seg `mrk`) mapped to platform tagged text
  with fail-closed `TXLF_UNSUPPORTED_INLINE`/`TXLF_UNBALANCED_INLINE`, protected inventory for
  `gs4tr:locked="true"` and `translate="no"`, and strict target carry-over gated on lock state,
  file/client target language, the XLIFF `state` domain and structural/placeholder validation.
  Unknown states are preserved and never guessed (`txlf.unknown_state_preserved`).
- **State.** OASIS `state`/`state-qualifier` plus gs4tr `editStatus`/scores/`seginfo` are modelled
  read-only; export writes only `draft→needs-translation`, `translated→translated`,
  `confirmed→final`, `reviewed→signed-off`, and refuses anything else with
  `TXLF_STATE_NOT_REPRESENTABLE`.
- **Export.** Byte-identical zero-change export (source bytes returned untouched, BOM preserved);
  changed export rewrites only the affected `<target>` content (or the matching target mark), the
  `state` attribute and the removal of stale match attributes on that target, then re-parses the
  deliverable and verifies unit inventory, per-unit source signatures, inline structure, protected
  units, language declarations and metadata — deviations raise `EXPORT_PACKAGE_VALIDATION_FAILED`,
  tag-losing translations and writes into protected units raise `EXPORT_RECONSTRUCTION_FAILED`.
  Output is deterministic. The target-language gate runs before anything is modified, including on
  the no-op path.
- **Integration.** Delivery format `txlf` via `0024_txlf_format` (only the `ck_deliveries_format`
  check constraint changes; the job type stays the generic `export_document`), config limits
  (`max_txlf_trans_units`, `max_txlf_segments`, `max_txlf_group_depth`), 11 typed `TXLF_*`
  diagnostics, Tier-1-only preview with an honest "no page geometry, no fabricated page preview"
  Tier-2 capability in both the backend matrix and the sidecar, and frontend format mapping
  (`Wordfast TXLF (.txlf)`).
- **Honest scope.** Single plain-XML `.txlf` only: `.glp`/zipped Wordfast packages, Wordfast-side
  import behaviour, recomputation of `gs4tr:wordcount`/`gs4tr:total-segment-count`/
  `gs4tr:translated-segment-count`/`gs4tr:md5checksum` (the algorithms are unverified), WFP6
  confirmation round-trip fidelity, and TXLF split/merge inside VeritasCAT are explicitly out of
  scope and documented (`docs/txlf-wordfast-workflow.md`; Report §16.1–16.2, §30.2 Phase 8).

### Post-v1 Phase 13 — Format Ecosystem Consolidation (post-Phase 12 audit — IMPLEMENTED, no migration)

A **verification-and-fix milestone, not a new format**. Every implemented format was audited
against the eleven-step lifecycle and exercised end-to-end through the running application
(18 specialist families / 25 formats), then three real defects were fixed. The full matrix,
evidence and defect register live in
[`docs/format-ecosystem-consolidation-audit.md`](format-ecosystem-consolidation-audit.md).

- **Audit result.** The shared spine is genuinely shared: detection/security, IDR identity
  (`natural_key` + 101 % `context_hash` + `tag_signature`), placeholder/inline-tag protection,
  revision/idempotency editing, TM/terminology, QA/review, deterministic reconstruction, delivery
  packaging and audit all run through one implementation. Only grammar, detection rules, identity
  scheme, status vocabulary and verification strategy are per-family. Registry parity verified by
  execution: 25/25 formats have a media type, canonical extension, extension route, tier-1 preview
  label and `ck_deliveries_format` value; the backend and sidecar capability matrices agree on every
  behavioural field.
- **D1 (fixed) — export wrote translations into a deliverable that declared another language.**
  Export-side target-language integrity existed only in the MXLIFF and TXLF filters:
  `xliff`, `xliff2`, `xliff21`, `xliff22`, `sdlxliff`, `mqxliff` and `po`/`pot` produced
  `<name>_<project-locale>.<ext>` deliverables whose own in-file declaration said `fr-FR` / `de-DE`
  / `ps-AF` / `it-it` / `de`, which Trados/memoQ/Phrase/`msgfmt` trust. New shared gate
  `filters/base.assert_export_target_language_matches()` compares the declared value canonically
  with the authoritative project/version target locale, refuses with a typed 422 at
  `reconstruct_document` **before** any byte is rewritten (zero-change path included), never edits
  a declaration and never invents a missing one. New codes: `XLIFF_TARGET_LANGUAGE_MISMATCH`,
  `XLIFF2_/XLIFF21_/XLIFF22_TARGET_LANGUAGE_MISMATCH` (profile-selected), `PO_TARGET_LANGUAGE_MISMATCH`,
  `MQXLIFF_TARGET_LANGUAGE_MISMATCH`; `SDLXLIFF_TARGET_LANGUAGE_MISMATCH` (declared since `0020` but
  never raised) is now actually enforced. Each exporter records `target_language_gate` in
  `validation_report`.
- **D2 (fixed) — `txlf` was missing from `/api/v1/health`.** Wordfast TXLF was importable,
  exportable, delivery-constrained (`0024`) and previewable while invisible to every API client that
  reads the supported-format contract. The health payload now lists it (24 `documents` + `pdf`
  under `pdf_extraction` = 25 supported formats).
- **D3 (fixed) — `.xcstrings` target-language values were neither imported nor reported.** The only
  bilingual Apple dialect: a vendor return that already carries target text looked like an empty
  return. The reader now counts non-empty target leaves and the parser emits
  `apple.xcstrings_target_values_not_imported` (count only, never a key or a value); import behaviour
  is unchanged (source-locale driven, values preserved and re-applied by leverage).
- **Known limitations left in place (documented, not silently fixed).** Classic monolingual formats
  never receive `target_locale` at import (they have no per-segment declaration to validate;
  `html`'s `lang` is written correctly on export but not validated on upload); three exporters spell
  the zero-change flag differently (`no_op_byte_identical` / `byte_identical_noop` / `byte_identical`)
  and two report `validation.format` with a leading dot — renaming persisted report keys would break
  consumers for no functional gain.
- **Integration.** No migration, no new dependency, no infra change; migration head stays
  `0028_apple_localization_format`. Tests: +32 cases in two new cross-format suites
  (`test_crossformat_export_language_integrity.py`, `test_crossformat_lifecycle_shared_services.py`),
  +2 Apple cases, and the old dialect-scoped "other dialects are unaffected" test replaced by eight
  platform-wide cases. Full backend suite: 1653 passed, 1 skipped.
- **Next milestone.** Post-v1 Phase 14 — surface the per-format export evidence that exporters
  already compute (`export_deliveries.validation_json`) in the delivery manifest and client handover
  view (manifest schema 1.1), so the platform can prove to a recipient what it verified.

### Post-v1 Phase 14 — Delivery Evidence & Client Handover Transparency (IMPLEMENTED, no migration)

**Problem.** Every exporter already computed and persisted a post-reconstruction verification report
(`export_deliveries.validation_json`), but none of it reached the client: the manifest carried
filenames, revisions and SHA-256 checksums only, and `validation_json` was readable by nobody outside
the backend. The delivery was auditable by the platform and un-auditable by the recipient.

**Implemented.**

- **One projection, no second engine.** `app/domain/delivery_evidence.py` maps an allowlist of
  persisted report fields onto 18 checks in 8 categories with five outcomes
  (`passed` / `failed` / `warning` / `skipped` / `unavailable`). It reads; it never re-validates.
  Field semantics are declared per check because the raw vocabulary is not self-describing — e.g.
  `changed_export_byte_identical: False` means "never claimed", `catalog_structure_verified: False`
  on `.strings` means "does not apply", and `no_op_byte_identical: False` on a translated export is
  the expected result rather than a failure. None of those is reported as a failure.
- **Manifest schema 1.1 (additive).** `documents[].validation_evidence` + `evidence_summary`; every
  1.0 member unchanged; `DELIVERY_SUMMARY.txt` gains a matching section. Stored 1.0 manifests are
  served verbatim and never re-versioned, while still gaining live evidence through the read path.
- **Client evidence API.** `GET /api/v1/handover/deliveries/{package_id}/evidence` — read-only,
  computed per request from persisted rows, authorized through the existing
  `require_roles` + org filter + `is_client_authorized_for_package`. Cross-tenant access returns 404
  (no existence leak); linguists stay outside the handover surface.
- **Handover UI.** A "Verification & Integrity Evidence" panel in the client workspace: headline
  status with a plain-language explanation, manifest/evidence version and delivery timestamp,
  per-deliverable counters, individual recorded checks, and a collapsed "Checks not performed for
  this file type" group that separates *not applicable* from *not recorded*. Absence renders as
  "not available", never as green.
- **Small defect closed on the way.** Package XLIFF sidecars were linked with
  `export_delivery_id=None` although their export writes an `ExportDelivery` row, so their
  verification was unreachable; the row is now linked.
- **Evidence-truth correction (review feedback).** `export_document_native` wrote
  `qa_errors_count=0` as a literal, and the projection treated a zero/zero counter pair as a
  passed quality check. A zero finding count is equally consistent with "quality ran and found
  nothing" and "quality never ran", so it is not evidence of anything. The count is now derived
  from the same persisted state the export gate evaluates, the exporter records an explicit
  `qa_gate` record next to it, and the quality check passes only when that record validates and
  covered at least one segment — otherwise it is `unavailable`. Recorded *positive* counts still
  report `warning`/`failed` on their own.

**Known limitations (documented in the phase report).** Several DOCX/Office checks are reported as
*not recorded* rather than fixed by inventing evidence — the honest remedy is for those exporters to
record the checks, a per-family change deliberately deferred; consumers validating the manifest
against a strict `additionalProperties: false` 1.0 schema must accept the two new members; packages
created before this milestone keep `NULL` evidence links and correctly report `unavailable`.

**Integration.** No migration, no new dependency, no infra change; migration head stays
`0028_apple_localization_format`. Tests: 36 projection unit cases, 11 lifecycle/authorization
integration cases, 9 frontend cases. Report:
[`docs/phase14-delivery-evidence-and-handover.md`](phase14-delivery-evidence-and-handover.md).

### Post-v1 Phase 15 — Office Export Evidence Completeness (IMPLEMENTED, no migration)

**Problem.** Phase 14 could only project what the exporters persisted, and the DOCX/XLSX/PPTX
validators persisted five short summary fields for seven executed layers. The projection therefore
reported most of the Office families' real verification as *not recorded*: on a real translated DOCX
export, 2 checks were `passed` and 9 were `unavailable`.

**Implemented.**

- **Exporter-side evidence, no second engine.** `app/filters/office_evidence.py` adds a shared
  source-artifact fingerprint/re-assert pair (`ARTIFACT_HASH_MISMATCH` if the pinned source moves
  during export, matching the PDF exporter), a registry-aware placeholder collector, and a
  text-presence verifier. The DOCX validator and the shared `opc_validator` now persist
  `archive_integrity_verified`, `structure_inventory_equal`, `relationship_targets_verified`,
  `content_types_verified`, `reparse_ok` (only when an XML part was really re-parsed),
  `untouched_bytes_verified`, `verified_targets` (the snippet count that was previously computed and
  discarded), `placeholders_intact`, `verified_placeholders` and `source_sha256_unchanged`.
- **Zero-change exports record verified zeros** (`verified_targets: 0`,
  `verified_placeholders: 0`) instead of omitting the keys, so "checked, nothing affected" is
  distinguishable from "never checked" — which is exactly what the Phase 14 `count` semantics
  require.
- **Projection allowlist only.** Two existing rules (`structure_validated`, `placeholders_verified`)
  accept the new boolean fields. No rule was added or reshaped, no summary text changed, no schema
  version moved (`evidence 1.1` / `manifest 1.1`).
- **Result.** All three Office families now project 8 `passed`, 0 `failed`, 7 `skipped`, 2
  `unavailable` (`structure_metadata`, `deterministic_output`) — the two remaining gaps are
  documented limitations, not inferred successes.

**Review correction (second revision).** The first revision represented expected placeholders as a
`set[str]`, which silently accepted "two identical placeholders expected, one delivered", and
verified parts with a plain `etree.fromstring()`. Expectations are now per-occurrence counts
(`{text: count}` per part, accumulated across nodes) and verification fails when the delivered part
holds fewer occurrences than expected, while still passing valid repeats. The check now parses
through the shared hardened `safe_xml_fromstring` path with the configured size/depth limits — no
second, weaker parser. Reporting shape is unchanged (`placeholders_intact` + `verified_placeholders`,
same allowlist, evidence schema 1.1); only the integer's semantics are stronger.

**Integration.** No migration, no new dependency, no infra change; migration head stays
`0028_apple_localization_format`. Tests: +36 cases in
`backend/tests/unit/test_office_export_evidence.py` (including duplicate/missing/repeated
placeholders for DOCX, XLSX and PPTX and the hardened-parser regression), one Phase 14 integration
expectation updated to the now-truthful statuses; full backend suite 1748 passed, 1 skipped.
Report: [`docs/phase15-office-export-evidence.md`](phase15-office-export-evidence.md).

### Post-v1 Phase 16 — Cryptographically Signed Delivery Evidence & Independent Client Verification (IMPLEMENTED, migration `0029_delivery_attestation`)

**Problem.** Phase 14/15 evidence is *self-reported*: it records what the issuing platform says it
verified, but it travels inside the same ZIP it describes, so anyone able to rewrite the archive can
rewrite the evidence and recompute any checksum. A client archiving a delivery had no way to prove,
later and independently, that the bytes on their disk were the bytes we issued.

**Implemented.**

- **Real asymmetric authenticity.** Every eligible delivery carries an Ed25519 attestation (existing
  `cryptography` dependency; no second crypto library) over the manifest fingerprint and a complete,
  path-sorted inventory of expected archive members with their SHA-256 and size. The ZIP's own digest
  is never signed (the attestation is inside it) — the verifier independently inspects the archive
  against the signed inventory instead.
- **Two surfaces, one set of bytes.** The attestation is embedded at the stable path
  `delivery_attestation.json` **and** persisted as an immutable artifact (`delivery_attestation` kind)
  that the client can download detached. Repeated downloads are byte-identical — no fresh timestamp
  or signature per request.
- **Standalone verifier.** `scripts/verify_delivery_attestation.py` runs on the recipient's machine
  with no database, API, session or workspace: signature, pinned key identity, manifest digest,
  per-member SHA-256 and size, missing/unexpected/duplicate/unsafe members, corrupt archives and
  safety limits, with ten distinct exit codes. A public key carried inside the attestation is never
  treated as proof of trust; the key must be pinned out of band.
- **Key management.** Environment-only keyring (`TMU_CAT_DELIVERY_ATTESTATION_*`) with active-key
  selection, multiple key ids, retained historical public keys for rotation, and fail-closed
  validation (malformed, duplicated, placeholder, low-entropy or reused-secret keys are refused;
  `policy=required` refuses startup without a key).
- **Client API.** Additive: the Phase 14 handover evidence response gains an `attestation` block, and
  two read-only endpoints serve the detached attestation and the public-key information. Tenant
  isolation, project/recipient authorization, `require_roles`, 404-vs-403 distinction and read-only
  enforcement are inherited from the existing handover surface.
- **Frontend.** The Phase 14 evidence panel gains a signed-attestation section with five truthful
  states (Signed and verified / Signature unavailable / Verification failed / Signing-key untrusted /
  Legacy package without attestation), the binding facts, both downloads and the independent
  verification instructions. Green requires a server-verified signature, never the presence of a file.
- **Honest policy when unsigned.** With no key configured, deliveries are still produced and every
  surface reports `unavailable` — distinguishing "predates signing" from "this workspace has no
  signing authority". Nothing is retro-signed or fabricated.

**Review corrections made during implementation.** (1) `verify_delivery_attestation` treated a parsed
registry document as a raw `{key_id: bytes}` map, which would have reported an authentic delivery as
`untrusted_key`; inputs are now normalised. (2) A payload edited without re-encoding its signed bytes
was reported as `unsupported_attestation`; a distinct `AttestationTamperedError` now maps it to
`payload_tampered`, so "cannot read this" is never confused with "this was edited". (3) An all-zero
seed passed validation (structurally valid Ed25519); a low-entropy check now refuses it. (4) An
unparseable stored attestation reported `available: false`; it now reports `available: true` with
`failed`, because unreadable evidence is a failure, not "not applicable".

**Integration.** One migration (artifact kind + nullable FK, fail-closed downgrade), no new dependency,
no infra change. Executed: 52 crypto/config unit cases, 30 adversarial package-verification unit cases,
36 end-to-end integration cases (including the verifier as a separate process against tampered
archives), 23 live PostgreSQL 16 cases (0029 kind rejected→accepted, nullable FK with
`ON DELETE SET NULL`, downgrade guard) with the JUnit checker, full backend suite 1867 passed /
1 skipped (baseline 1748 / 1), frontend typecheck + build clean and 82 passed / 3 skipped (10 new
cases). A security review then tightened three things — the archive must carry its own attestation
member (exit 6 otherwise), embedded vs detached comparison covers the whole document rather than only
the signed bytes, and verification is memory-bounded (path input, 1 MiB chunks, one decompression
pass). Report:
[`docs/phase16-signed-delivery-attestations.md`](phase16-signed-delivery-attestations.md).

### Post-v1 Phase 17 — Enterprise Workflow Orchestration, Configurable Process Templates & SLA Governance (IMPLEMENTED, migration `0030_workflow_orchestration`)

**Problem.** Production process knowledge was hard-coded. The platform knew six document statuses and
per-document assignment, so any organisation whose process differed (a second legal review, a
terminology-preparation gate, a client sign-off stage) had to express it by misusing document status,
and every process change silently changed the meaning of historical work. There was no stage owner,
no stage deadline, no rework path inside a process, and no typed provenance for "who moved this to
that stage, when, and why".

**Implemented.**

- **Versioned, org-scoped templates.** `workflow_templates` + immutable published
  `workflow_template_versions` (canonical `definition_json` + `definition_sha256`) with a queryable
  `workflow_stage_definitions` projection. Draft/published lifecycle, publish-time validation that
  returns *every* problem, new-version, duplicate, archive (refused while a run is live), one default
  per organisation. A published version can never be edited or re-published.
- **Configurable stages, data not code.** Stage key/label/type/order, responsible roles, declared
  predecessors, completion criteria (`manual`, `all_segments_translated`, `all_segments_reviewed`,
  `no_blocking_qa`, `documents_approved`, `delivery_released`), mandatory/skippable + who may skip,
  SLA target, rework target and instructions — validated by a pure domain module with strict rules
  (role whitelist excluding `client`, contiguous sequences, backward-only edges, SLA bounds).
- **Execution.** One project runs one immutable version; `workflow_instances` + per-attempt
  `workflow_stage_executions` + append-only `workflow_transitions`, with a partial unique index that
  allows exactly one live instance per project (SQLite and PostgreSQL 16 alike) and optimistic
  concurrency (`revision`) on every mutation.
- **Assignment & separation of duties.** Stage assignment reuses `validate_org_user_assignment`
  (tenant + active + role) and the project's existing default translator/reviewer; every change is
  recorded in `workflow_assignment_history` with a required reason. Review/approval stages refuse an
  author (`WORKFLOW_SOD_VIOLATION`); the only escapes are two explicit, administrator-only, written
  and audited overrides (`sod_override` transition + `workflow.sod_override` audit event).
- **SLA governance.** Targets are snapshotted onto the execution at stage entry, warning/overdue/met/
  missed are computed on read, pause time is subtracted, and blocked time is not. No scheduler, no
  broker, no Redis, and no claim of automated escalation.
- **Operations dashboard.** PM/admin view of live stages, unassigned/overdue/due-soon/blocked/paused
  filters, workload counts, stage throughput for a stated window, pagination and an explicit
  limitations note. No productivity ranking and no translation content.
- **Notifications & audit.** Existing `emit_org_notification` / `record_audit_event` in the same
  transaction as the state change; no silent transition, reassignment or override.

**Non-goals honoured.** No parallel assignment, approval, notification, audit or document-lifecycle
system was created; `source_file_versions.workflow_status`, the review decision endpoint, the QA gate
and the delivery gate are untouched and remain authoritative.

**Integration.** One purely additive migration (eight tables, nothing modified, fail-closed
downgrade), no new runtime dependency, no new infrastructure. Executed: 57 domain unit cases,
36 end-to-end integration cases, 16 frontend cases, SQLite `base → 0030 → base → 0030`, and a live
PostgreSQL 16 0030 case (constraints, partial unique index, downgrade guard).

**Review corrections.** A targeted review of the first implementation head found three defects, all
fixed and pinned by regression tests that fail against the previous code: stage assignment was an
*unguarded* workflow mutation (`expected_revision` now mandatory, compare-and-set applied before every
write, so a stale revision is a 409 that writes no history, transition, notification or audit row); an
authorized skip could step over an unmet review/QA/approval/delivery gate (control stage types can
never be skippable, and an evidence-bearing stage may only be skipped once its evidence exists); and
assignment inferred a separation-of-duties override from a cumulative `override_count` (it now records
one only for the assignment that actually violates the rule — previously the *first* real violation
recorded none). Report: §15 of
[`docs/phase17-enterprise-workflow-orchestration.md`](phase17-enterprise-workflow-orchestration.md).

### Post-v1 Phase 18 — SLA Automation, Business Calendars & Escalation Governance (IMPLEMENTED, migration `0031_sla_automation`)

**Problem.** Phase 17 could tell you a stage was late, but only in *continuous* time: a deadline that
landed at 02:00 on a Friday night, or inside a two-week national holiday, was already "overdue" before
anyone could act on it. Countries with a Sunday–Thursday week, or a working Saturday, could not be
expressed at all. And because SLA state was computed only when a page was loaded, nothing was ever
*escalated* — a stage could breach its deadline and be discovered a week later by whoever happened to
open the dashboard.

**Implemented.**

- **Versioned, org-scoped business calendars.** `business_calendars` + immutable published
  `business_calendar_versions` (canonical JSON + SHA-256), with weekday intervals, multiple windows per
  day, full-day holidays, date-specific working exceptions, and an IANA timezone *inside* the version.
  Duplication, archive/restore, one org default, template assignment with a required reason, and audit
  events for every lifecycle action. Validation returns **all** problems at once (bad timezone,
  overlapping or wrapped intervals, malformed dates, duplicate holidays, empty calendar).
- **Business-hours SLA that cannot rewrite history.** The mode, target, warning percentage, calendar
  id, calendar *version*, definition digest and timezone are snapshotted at stage entry; evaluation
  re-hydrates the pinned version, never "the current calendar". Existing executions keep
  `sla_mode IS NULL` ⇒ wall clock, so Phase 17 numbers are unchanged and no backfill was needed. DST is
  handled with `zoneinfo` (PEP 495 `fold=0` on ambiguity, no naive local arithmetic) and overnight
  wrapping intervals are rejected with a documented alternative rather than silently mis-summed. The
  evaluation returns an explain payload (mode, calendar version + digest, elapsed/remaining/overdue
  business minutes, and a pause credit labelled with the unit it was measured in) so a disputed
  deadline can be reconstructed.
- **Durable, run-once scheduled evaluation.** `python -m app.workers.sla_scheduler --once` performs
  discover → claim → evaluate → escalate → summarise against `sla_evaluation_leases` with a TTL,
  attempt counter, backoff, sanitised error class and a visible terminal `failed` state. Claiming uses
  `SELECT … FOR UPDATE SKIP LOCKED` on PostgreSQL 16 and a compare-and-set `UPDATE` on SQLite, so
  concurrent invocations never overlap. Nothing is registered in the FastAPI lifespan and `--once`
  is mandatory: a run-once command that is never invoked does nothing, and the UI says exactly that.
- **Versioned, org-scoped escalation policies.** Triggers (`warning`, `overdue`, `overdue_extension`),
  levels, severities, recipient strategies (assignee, project manager, org admins, explicit roles or
  users) and per-rule offsets, validated as a whole policy. Recipients are resolved at fire time from
  the pinned policy version, filtered to active internal members of the owning organisation, and
  client accounts are refused at authoring, at resolution and at delivery.
- **Notification and audit integrity by database constraint.** One escalation per
  `(stage_execution_id, policy_version_id, trigger, level)` via a unique index plus dialect-aware
  `ON CONFLICT DO NOTHING`; the escalation row, the in-app notifications and the audit event are
  written in one transaction. Alerts carry stage/project labels and a link — never source text,
  translations or confidential segment content.
- **Governance boundaries preserved.** Escalation cannot advance, complete, approve, skip, assign,
  unblock or deliver anything, and cannot bypass QA, approval, delivery approval or separation of
  duties. The only operation that may move a live deadline is an administrator-only
  `POST /api/v1/sla/stage-executions/{id}/recalculate`, which requires a written reason and stores the
  before/after snapshot in the audit trail.
- **Operator surface.** Dashboard KPIs for business-hours vs wall-clock stages, open and
  unacknowledged escalations, severity ceiling, and an honest scheduler card ("never run" / "stalled"
  with the literal invocation); an escalation console with worker health, filters, acknowledgement and
  resolution plus policy authoring; and a calendar console with version history, publication, default,
  archive and template assignment.

**Non-goals honoured.** No Redis, broker, Celery or SaaS scheduler; no always-on service and no change
to `render.yaml`; no auto-advance/approve/skip; no cross-organisation calendar sharing; no change to
Phase 17 transition, assignment, approval, QA or delivery semantics.

**Integration.** One purely additive migration (eleven tables, seven nullable columns, no backfill,
downgrade that refuses to destroy calendar/evaluation/escalation history). Executed: 59 domain unit
cases, 43 end-to-end integration cases, 14 frontend cases, SQLite `base → 0031 → base → 0031`, and five
live PostgreSQL 16 cases (constraints and idempotency, concurrent disjoint claims with no double
escalation, concurrent *discovery* with exactly one lease per attempt, tenant isolation,
upgrade/downgrade/fail-closed guard). Full suites re-run on the branch: backend 2068 passed / 1 skipped,
frontend 112 passed / 3 skipped, `tsc --noEmit` clean, production build succeeds (743.21 kB js /
25.00 kB css).

**Review corrections (post-review head).** A targeted review of the first Phase 18 head found four
defects; each fix is pinned by a regression test that fails against the previous code.

1. **Business-hours pause accounting was wrong (P1-A).** Wall-clock `paused_seconds` was subtracted
   from, and added to, *business* time, so a one-hour lunch pause moved an 8-business-hour deadline by
   eight hours. The working portion of each pause is now measured against the pinned calendar version
   (`business_seconds_between`), stored in the new nullable
   `workflow_stage_executions.sla_paused_business_seconds`, and applied to the business-minute budget:
   `due = add_business_minutes(entered, target + credit_minutes)`. The canonical case (Mon 09:00 start,
   target 8 business hours, paused 12:00–13:00) is now **Tue 10:00**, not Mon 18:00. Phase 17
   wall-clock arithmetic, and every stored deadline on a pre-existing execution, is unchanged; old rows
   read `NULL` → zero credit rather than being recalculated.
2. **An ongoing pause could escalate (P1-B).** Evaluation only saw the accumulated total, so a worker
   run during a legitimate pause could warn or breach. The instance's `paused_since` is now passed
   through the injected evaluation timestamp, credited up to `now` on the pinned calendar, and returned
   as `pause_credit` with `completed_*`/`ongoing_*` seconds; dashboard, instance detail, task list and
   worker share the one evaluation. Each closed pause is persisted exactly once on resume, and a stage
   blocked *while paused* finalises the credit for the elapsed part then stops accruing — blocked time
   still counts toward the SLA, as in Phase 17.
3. **Lease discovery could starve later stages (P1-C).** The candidate page took the oldest active
   executions and *then* dropped already-leased rows, so a fully-leased head blocked everything behind
   it. `NOT EXISTS (live lease)` is now in SQL before `LIMIT`, ordered by `(entered_at, id)`; closed and
   failed leases are terminal history and never re-monitored. Proven with batch size 2 over 5 live
   stages: `discovered = [2, 2, 1, 0]` across four run-once invocations, exactly one lease per attempt.
4. **Concurrent discovery could abort a run (P2-D).** Check-then-insert raced despite the unique
   `(organisation_id, stage_execution_id)`. Inserts are now
   `INSERT … ON CONFLICT DO NOTHING RETURNING id` on both dialects (psycopg reports `rowcount = -1`
   for this statement, so `RETURNING` is the only truthful count). Verified on a live PostgreSQL 16
   server with two threads behind a barrier: no exception either side, exactly one lease per monitorable
   attempt, truthful per-runner counts.

**Operational limitation, stated in the UI and in the docs.** The platform provides no scheduler, and
Phase 18 installed none. The worker must be invoked externally for warnings and overdue alerts to exist at
all; on-read SLA state is correct without it. That remains true of the approved isolated staging topology:
the Render **Free** Docker service does **not** provide a cron scheduler for this deployment, so there is no
host-provided invocation to switch on. Any external scheduler — a host cron on a machine the operator
already runs, a CI schedule, or a paid platform scheduling product — would be a *separate* arrangement that
someone with hosting authority must provision and authorise independently; it is not installed by this
phase, not available on this topology, and not assumed anywhere in code, configuration or documentation.
Lateness is bounded by the invocation interval and recorded per escalation as `detection_lag_seconds`.
Reports:
[`docs/phase18-sla-automation-architecture.md`](phase18-sla-automation-architecture.md) and
[`docs/phase18-business-calendars-and-escalations.md`](phase18-business-calendars-and-escalations.md).

### Post-v1 Phase 19 — Enterprise Notification Delivery, Durable Outbox & Operational Automation (IMPLEMENTED, migration `0032_notification_delivery`)

**Status:** implemented on the workspace branch, pull request **open — not merged, not deployed**.
**Base:** `main` @ `2bda46f417294cd2ebb1e34909f09b117920907f` (Phase 18 merged).
**Report:** [`docs/phase19-notification-delivery-implementation-report.md`](phase19-notification-delivery-implementation-report.md).

**What was added.** A durable, transactional notification outbox in the existing database, extending the
existing in-app notification rather than duplicating it. `emit_org_notification()` now inserts one
delivery row per `(notification, channel)` **inside the caller's transaction**, so a committed
notification can never lose its delivery intent and a rollback leaves neither. Email joins in-app as a
typed channel: `pending → processing → delivered | retryable_failed → failed | suppressed`, with an
append-only attempt history, stable idempotency keys enforced by two database unique constraints,
durable leases (PostgreSQL 16 `FOR UPDATE SKIP LOCKED`, SQLite compare-and-set `UPDATE`), bounded
exponential backoff with deterministic jitter, a per-delivery attempt budget, and terminal failure that
never silently drops a message.

**Delivery is honest.** A delivery is recorded `delivered` only when the SMTP server accepted it during
an attempt. Queueing, leasing and retrying never imply delivery. With no provider configured the worker
**defers** rows: no attempt is consumed, nothing is marked sent, and the run summary says `deferred`.
The contract is **at-least-once**, not exactly-once: a write-ahead `started` attempt marker is committed
before every external send, and a claim that dies inside a send becomes terminal `unknown` — never
retried automatically — resolved only through an audited administrator endpoint
(`POST …/operations/deliveries/{id}/resolve`). Message-ID is traceability, not de-duplication.

**Ownership before send.** A batch-wide lease is only a hint: immediately before each send the worker
re-proves ownership with an owner-scoped compare-and-set (`WHERE status='processing' AND lease_owner=:me`)
and sends nothing if it lost the claim. Leases are floored at `2 × SMTP timeout + margin`, and lease
abandonment is owner-scoped, so a stale runner can neither send a stolen row nor clear a newer owner's
lease. Every claim, renewal, attempt and transition reads the clock afresh, so a long batch never renews
a lease to an already-expired instant. Expired claims are reconciled *before* claiming: no marker → back
to the queue; unfinalised marker → `unknown`.

**Ambiguity is detected at the protocol level.** The SMTP transport drives `MAIL`/`RCPT`/`DATA`/body/
final-reply itself and classifies a reply-less failure by the phase reached: before the body is offered
it is retryable, but a break after the server answered `354` (while transmitting, or while awaiting the
accepting `250`) is `ambiguous` → terminal `unknown`, never retried. Only ambiguous sends can produce a
duplicate, and only by an explicit audited operator decision.

**Envelope replies are checked, not assumed.** `smtplib` returns `(code, response)` from `mail()` and
`rcpt()` and raises nothing for an ordinary refusal, so the transport inspects every reply before issuing
the next command: `MAIL` requires `250`; `RCPT` accepts `250`/`251`/`252`; `DATA` requires `354`. A `4xx`
is retryable, a `5xx` terminal, and nothing is sent after a refusal — so a transient `450`/`451` can no
longer be turned into a permanent failure by the `503` that continuing past it would provoke. The
session is closed explicitly rather than through `smtplib`'s context manager, whose non-`221` `QUIT`
reply would otherwise reclassify an already-accepted message.

**Email provider abstraction.** `smtp` (TLS or STARTTLS, explicit connection/operation timeouts, never
disabling certificate validation), `dev_log`, `memory_test` (both refused in hardened environments) and
`disabled` (fail-closed). Auth, transient, permanent-recipient, sender, TLS-unsupported and
connection failures are classified into eight sanitised error classes. Versioned, reproducible,
localisation-ready templates render an **allowlisted** set of structured metadata and refuse every other
field (`ALLOWED_CONTEXT_KEYS`); no notification title or body text is forwarded at all, so a confidential
source/target string written by a producer cannot reach an email.
No credential, address or body is ever stored, returned or logged.

**Preferences (org-safe, and actually enforced).** Per user within an organisation, applied at *delivery
time*, defaults in-app on / email off / immediate, per-category overrides, optional digest (urgent alerts
are never digested), mandatory `security` notifications unsuppressable in both the API and the resolver,
every change audited with before/after state. The in-app switch is enforced in three places: the enqueue
records `suppressed` (never a false `delivered`), the read path filters the list / unread count / read /
"mark all read" through the same effective-preferences resolver, and the worker re-evaluates queued
in-app rows. Re-enabling the channel makes a notification visible again; nothing is destroyed.

**Run-once workers, no scheduler.** `python -m app.workers.notification_delivery --once`,
`python -m app.workers.sla_scheduler --once` (Phase 18) and
`python -m app.workers.operational_cycle --once` which runs SLA evaluation **then** delivery under a
compare-and-set lock row, so an escalation raised in a cycle is deliverable in that same cycle. Exit
codes `0/1/2/3`, bounded batches, sanitised structured summaries, no always-on loop in `lifespan`, no
change to `render.yaml`.

**API + UI.** `GET /api/v1/notifications/{catalogue,preferences,deliveries,{id}}`,
`GET|PUT /api/v1/notifications/preferences`, and the administrative
`GET /api/v1/notifications/operations/{deliveries,deliveries/{id}/attempts,health,topology}` plus
`POST …/operations/deliveries/{id}/retry` and the audited
`POST …/operations/deliveries/{id}/resolve` (unconfirmed acceptances only). Literal paths are registered before the dynamic id segment.
The Phase 17 `GET /api/v1/notifications` keeps its path, order, 40-row bound and existing keys, gaining
`category`, `category_label` and per-channel `deliveries`. Frontend: a notification centre with delivery
state, a preferences screen with locked mandatory categories, and an administrative delivery-operations
console showing pending/delivered/retrying/terminal states, attempt history, and truthful
installed-versus-invoked worker status — all keyboard-accessible, with empty and error states.

**Migration.** One additive migration: five tables (`notification_deliveries`,
`notification_delivery_attempts`, `notification_preferences`, `notification_delivery_runs`,
`operational_job_locks`), one nullable `notifications.category` column and delivery indexes. No backfill,
no rewritten row, no fabricated delivery for history. Downgrade fails closed while any delivery,
attempt, preference, run or lock row exists. SQLite `base → 0032 → base → 0032` and live PostgreSQL 16
upgrade/downgrade/fail-closed are both verified in CI.

**Non-goals honoured.** No Redis, Celery, RabbitMQ, Kafka or broker; no always-on worker; no scheduler
assumption; no `render.yaml`, Cloudflare or deployment change; no SMS/push/webhook channel; no
per-tenant SMTP; no user-suppressible security notification; no claim that SMTP works before an
authorised operator configures and tests a real provider.

**Operational limitation, stated in the UI and the docs.** The platform provides no scheduler. Queued
email is delivered only when an operator or an external scheduler invokes one of the run-once commands;
in-app notifications are unaffected and appear immediately. Diagnostics:
[`docs/phase19-notification-delivery-architecture.md`](phase19-notification-delivery-architecture.md),
[`docs/phase19-notification-operations.md`](phase19-notification-operations.md),
[`docs/phase19-worker-invocation.md`](phase19-worker-invocation.md),
[`docs/phase19-notification-environment.md`](phase19-notification-environment.md),
[`docs/phase19-notification-security-privacy.md`](phase19-notification-security-privacy.md).

### Post-v1 Phase 20 — Managed Operations Scheduling, Worker Reliability & Run Governance (MERGED, migration `0033_operations_scheduling`)

**Status:** **merged** to `main` (PR #60, merge commit `99da996dd76187b25a6f626523c12e7d9da56fe2`).
**Base:** `main` @ `9383827e4031ce041197d5b8bac5ac85f065261b` (Phase 19 merged).
**Deployment:** not deployed. Merging the code does not install, configure or activate a scheduler; the
approved staging topology is unchanged and `provider = none` remains the default.
**Design/ADR:** [`docs/phase20-operations-scheduling.md`](phase20-operations-scheduling.md).
**Operator runbook:** [`docs/phase20-operations-runbook.md`](phase20-operations-runbook.md).

**What was added.** A durable, provider-neutral scheduling and run-governance layer over the Phase 18 SLA
worker and the Phase 19 delivery outbox — in the existing database, with no broker and no always-on
worker. An administrator owns a *cadence definition* (interval grid anchored at creation, or a daily local
wall-clock time plus a weekday mask, in any IANA timezone); windows are **derived from that definition on
every tick**, so an edit cannot leave a stale queue of future runs behind. Each window is claimed exactly
once, and the guarantee is the database, not application logic: `UNIQUE (schedule_id, window_key)` on
`schedule_executions`. The row is simultaneously the claim, the lease, the attempt ledger and the run
record, so a process that dies mid-cycle leaves recoverable evidence instead of silence.

**One tick, bounded and honest.** `python -m app.workers.scheduler --once` (also `--organisation-id`,
`--max-windows`, `--dry-run`, `--json`; without `--once` it exits `2` by design — no loop, no daemon). A
tick takes a per-scope **leased** lock (renewed for the whole tick, owner-fenced), recovers stale execution
leases inside it, evaluates every enabled schedule, claims at most `--max-windows` (default 25, hard ceiling
200) windows just in time, and runs the **existing** Phase 19 cycle — SLA evaluation first, then
notification delivery — recording per-step truth (`sla_status`, `delivery_status`, `exit_code`,
`error_class`). Exit codes `0/1/2/3`. A failed first step can
never be reported as completion, and a delivery step that still ran is visible in the same record.

**Retries, recovery and missed windows, without invention.** A failed window is retried by a conditional
`UPDATE` on its own row (bounded attempts, exponential backoff with deterministic sha256-seeded jitter,
floored at one second), so two ticks cannot both start the same attempt and no retry ever creates a second
row. A lease that outlives its process is recovered as `abandoned` evidence and requeued only while
attempts remain. Windows nobody ran are counted as *missed* inside `max_catchup_hours` — with
`catch_up_policy=run_once` at most **one** missed window per schedule per tick, so a long outage drains
visibly instead of producing a storm of cycles. An administrator retry (`POST …/executions/{id}/retry`,
reason ≥ 8 characters, audited) re-uses the same row; a completed window is refused with `409`.

**Configured is not running.** The health payload separates four questions that were previously conflated:
`provider.configured` (a *recognised* provider other than `none` is declared — `none` and unknown names
are both `false`), `provider.available_on_current_hosting` / `cost_assumption` (the catalogue states what
each option would require), `heartbeat.has_ever_run` / `is_fresh` / `age_seconds` (the only proof anything
invoked the tick) and `schedules[].state` (`never_run`, `idle`, `due`, `running`, `failing`, `missed`,
`disabled`). The UI shows a banner stating that the platform installs no scheduler and runs no background
loop, and names the command that must be invoked.

**API + UI.** `GET /api/v1/operations/scheduling/{health,providers,events,executions}`,
`GET|POST /api/v1/operations/scheduling/schedules`, `GET|PATCH …/schedules/{id}` and
`POST …/executions/{id}/retry`. Literal paths are registered before the `{schedule_id}` segment; there is
deliberately **no execution endpoint** (running a cycle stays a bounded CLI tick). Read access is
`admin`/`pm`; writes and retries are `admin` only, always with a written reason; client accounts are
refused; every query is scoped by the actor's organisation, so another tenant's id is a `404` identical to
a missing one. Frontend: an operations-scheduling console at `/admin/operations-scheduling` with provider
honesty, heartbeat age, per-schedule state and missed counts, window/execution history with per-step
outcome, administrative enable/disable and retry (reason required), an append-only event stream and the
provider catalogue including its cost assumptions.

**Migration.** One additive migration: four tables (`operations_schedules`, `schedule_executions`,
`scheduler_heartbeats`, `operations_schedule_events`), CHECK constraints for cadence, catch-up policy,
status, trigger and attempt bounds, and indexes for tenant windows, per-schedule history, due retries and
lease expiry. No existing table, column, constraint or row is touched, and no backfill fabricates runs that
never happened. Downgrade **fails closed** while any schedule, execution, heartbeat or event row exists.
SQLite `base → 0033 → base → 0033` and live PostgreSQL 16 upgrade/downgrade/fail-closed are both verified
in CI, together with the exactly-one-execution-per-window constraint, two concurrent ticks claiming one
window once, the atomic retry claim and structural tenant isolation.

**Non-goals honoured.** No Redis, Celery, RabbitMQ, Kafka or any broker; no unbounded background loop or
always-on worker; no scheduler installed or configured — the approved isolated staging topology (Cloudflare
Pages `tmu-cat-staging-frontend.pages.dev`, Render Free **Docker** backend
`vertias-cat-staging-api.onrender.com`, **Neon PostgreSQL**, Cloudflare R2 Standard
`tmu-cat-staging-artifacts` with prefix `tmu-cat-staging/`) provides no cron and gained none, and
`provider = none` remains the default; no paid service added; no `render.yaml`, Cloudflare, Neon, R2 or
deployment change; no SMTP credentials or real customer email; no production TMU integration; no Phase 21
work.

**Operational limitation, stated in the UI and the docs.** The platform ships the schedule, the claim and
the evidence, but nothing on the approved staging topology invokes the tick: `provider = none` stays the
default, and no Render Cron Job, Cloudflare Cron Trigger, systemd timer or paid scheduler exists. Until an
operator (or an external scheduler the operator already runs) invokes it, windows are reported as *missed*
and no cycle runs — which is exactly what the health payload and the provider catalogue say, rather than a
green tick that means nothing.

---

### Post-v1 Phase 21 — Enterprise Linguistic Quality Management (MQM evaluation, adjudication & reviewer calibration) (IMPLEMENTED, migrations `0034_linguistic_quality_mqm` + `0035_quality_adjudication_pair`)

**Status:** implemented on the workspace branch, pull request **open — not merged, not deployed**.
**Base:** `main` @ `99da996dd76187b25a6f626523c12e7d9da56fe2` (Phase 20 merged).
**Review corrections applied on the same branch:** document-level analytics scoping (not project-level),
assignment-checked client summary, a genuine auditable *merged* outcome, canonical order-independent
adjudication pair identity, and translator attribution by the judged revision's author. See §"Review
corrections" below and the ADR.
**Design/ADR:** [`docs/phase21-linguistic-quality-mqm.md`](phase21-linguistic-quality-mqm.md).

**What was added.** Human linguistic quality as a first-class, auditable record — frameworks, weighted
scoring profiles, per-reviewer evaluations, MQM findings with preserved evidence, structural disagreement
detection, adjudication, calibration and role-scoped analytics — in the existing database, with no second
source of truth and no new service. The machine's deterministic QA gate is deliberately **not** touched:
`qa_findings`, `has_blocking_qa` and the export gate stay exactly as they were, and a new `backend/app/mqm/`
package (`framework`, `scoring`, `agreement`) holds the taxonomy, the arithmetic and the statistics.

**Two signals, never one.** A segment now carries `linguistic_quality` (open findings by severity, worst
severity) next to the existing deterministic fields. The CAT editor renders a human finding as an
*outlined* MQM pill in its own colour family with its own click-through panel; the filled amber/red QA
pills are unchanged. The two are never blended into one score, because "a rule fired" and "a named
reviewer judged this" are different claims with different consequences.

**Immutability is the design.** A published framework version or scoring profile version can never be
edited: the definition carries a `definition_sha256`, and a partial unique index allows exactly one
`published` row per container. An evaluation snapshots the version ids, both digests, the weights, the
unit counts, `weighted_points`, `normalised_score_milli`, `threshold_milli`, the outcome and a
`calculation_json` breakdown, so a historical score is reproducible years later even after the policy is
superseded. The arithmetic is integer-only (`*_milli`, three decimals) because a float score cannot be
reproduced identically across dialects.

**Policy, stated as policy.** Weights are integers 0–1000 with `neutral = 0` and
`critical ≥ major ≥ minor ≥ 1`; severities are `critical | major | minor | neutral`; normalisation is one of
`per_1000_words | per_1000_segments | per_segment | raw`. An evaluation **fails** when the normalised score
exceeds the threshold, or when the critical/major counts exceed their limits — equality passes, and the
reason list says which rule fired. The defaults are labelled as defaults, with an explicit warning that an
organisation should ratify its own matrix: the platform makes the arithmetic transparent, it does not
claim an industry-standard weight table.

**Disagreement, adjudication, reopening.** Detection is structural, not statistical and not semantic: two
submitted evaluations of the same document whose scores differ beyond tolerance, or whose severity
assignments differ on the same segment/category, are surfaced as a disagreement — detection never mutates
either evaluation. Adjudication is a named human act by `admin`/`pm` who is not a disputant, requires a
reason, records a decision (`uphold_a | uphold_b | merged | rejected`), is unique per evaluation pair (so a
double-click cannot produce two decisions) and marks the designated evaluation `final` while the other is
retained as superseded evidence. There is **no automatic and no AI adjudication**. Reopening a locked
evaluation needs `admin`/`pm`, a reason of at least 8 characters, and writes both an `audit_events` row and
a `quality_evaluation_events` row; a reviewer cannot reopen their own locked evaluation.

**Calibration and privacy.** Calibration rounds invite several reviewers to evaluate the same reference
work; agreement (exact, adjacent, κ) is computed with the honesty rule that a κ from one rater is *not a
number*, so it is reported as `null` with an explicit reason instead of a fabricated perfect agreement. All
analytics are grouped SQL scoped by organisation **and** by the actor's *document* visibility (see the
review corrections below; project membership is not a sufficient boundary); named
reviewer/translator rows are returned only to `admin`/`pm` (everyone else gets aggregate counts with
`anonymised: true`), `internal_note` is never serialised to a client, and the client summary endpoint
requires `projects.quality_settings_json.client_visible = true` — otherwise it **refuses** rather than
returning an empty-but-successful payload that a client could mistake for "no quality issues".

**API + UI.** 29 routes under `/api/v1/quality` (literal paths registered before `{id}` segments):
frameworks and versions, scoring profiles and versions, document evaluations, evaluation lifecycle
(submit/lock/reopen), findings (create/edit/resolve), disagreements, adjudications, calibration exercises
and submissions, analytics (organisation/project/language-pair/document/translator/reviewer/segment), the
per-segment finding panel and the policy-gated client summary. Frontend: a Linguistic Quality console at
`/quality` (frameworks, profiles with their normalisation stated, analytics with "lower is better" wording,
trends, "is quality improving?" that refuses a delta from a single evaluation, calibration with
`unavailable_reason` shown verbatim), an MQM tab in the editor dock, and the outlined segment badge with
its finding panel.

**Migration.** Two additive migrations: `0034_linguistic_quality_mqm` — ten tables
(`quality_frameworks`, `quality_framework_versions`, `quality_scoring_profiles`,
`quality_scoring_profile_versions`, `quality_evaluations`, `quality_findings`,
`quality_evaluation_events`, `quality_adjudications`, `quality_calibration_exercises`,
`quality_calibration_submissions`) plus one nullable column `projects.quality_settings_json`, with CHECK
constraints for every enumerated state, explicit `ondelete` foreign keys and the indexes the analytics and
document queries use. **No backfill**: an MQM score nobody produced would be an invented number. Downgrade
**fails closed** while any framework, version, profile, evaluation, finding, event, adjudication or
calibration row exists) — and `0035_quality_adjudication_pair` (a review correction: **no new table**; it
canonicalises the adjudication pair, gives a genuine merged outcome a home, adds merge provenance and widens
one CHECK; its downgrade fails closed while a merged outcome exists). SQLite
`base → 0035 → base → 0035` and live PostgreSQL 16 (head revision, table count 84, fail-closed downgrades,
chain from `0033`, server-enforced constraints, canonical pair uniqueness proved with reversed duplicate
submissions, merge provenance constraints, two-thread conditional-version bump, document-level analytics
scope, structural tenant isolation) are both verified in CI.

**Verified suites.** Unit `tests/unit/test_phase21_mqm_domain.py` (31), integration
`tests/integration/test_phase21_linguistic_quality.py` (35, including the review-correction groups),
performance `tests/performance/test_phase21_quality_scale.py` (one grouped `quality_findings` statement per
editor window; 100 segments of a 1 200-segment document with 300 findings inside the budget), PostgreSQL 16
`tests/postgres/test_postgresql16_linguistic_quality.py` (7), and the frontend
`src/test/phase21_quality_ui.test.tsx` (22).

**Bugs found and fixed during verification.** (1) `submit_evaluation` recomputed the score in memory and
then called the conditional `_bump_version` + `session.refresh`, which — under the repo-wide
`autoflush=False` session factory — discarded the recomputed score, so a submitted evaluation reported
`weighted_points = 0` and its draft `calculation_json`; the recalculation now flushes first. (2)
`document_quality_index` ranked severities with item access (`SEVERITY_RANK[...]`), which raised on an
unrecognised severity; it now uses `.get(severity, 99)` so the worst recognised severity wins and an
unknown one ranks last instead of crashing the editor query.

**Review corrections (same branch, after independent review).** An independent review found five defects in
the first Phase 21 head; each is corrected in code, in the schema where the guarantee has to be structural,
and in the tests:

1. **Analytics leaked across documents in one project.** Scoping was *project*-level, so a reviewer assigned
   to one document could read every document's evaluations and findings in the same project. Scope is now
   **document-level**: a single `_document_scope(actor)` subquery built on the same
   `sfv_assignment_predicate` the document endpoints already use (managers organisation-wide; reviewers and
   translators only their assignments; any other role an empty, fail-closed scope), and every aggregate —
   summary, category breakdown, trends, improvement, per-project breakdown, per-reviewer and per-translator
   rows, and the document list — filters on `quality_evaluations.document_id` /
   `quality_findings.document_id` rather than `project_id`. Tests create **two documents in one project
   assigned to two different reviewers** and assert each sees exactly one evaluation, one category row, one
   trend point, one improvement row and one person row, while the manager still sees both.
2. **The client summary trusted organisation membership.** Any reviewer in the tenant could read any
   project's client-visible summary. A reviewer now has to hold at least one document in the requested
   project under the same scope predicate, and an unassigned reviewer gets `404` — indistinguishable from a
   missing project, exactly as for every other document-scoped quality endpoint. Their payload is also
   limited to their own documents, so the assignment check cannot be walked around with a single project id.
   Tests cover the unassigned reviewer (negative), the assigned reviewer (positive, including past the
   policy gate) and the manager/client paths.
3. **`merged` was a lie.** `decision = 'merged'` designated evaluation A, superseded B and merged nothing.
   It now creates a **new** evaluation that is the union of both evaluations' non-withdrawn findings (each
   copy citing its source finding in `quality_findings.source_finding_id`), scores it with the same engine
   used for every other evaluation, marks it `final`/`locked`, and supersedes **both** originals, which keep
   their own findings forever. `ck_quality_adjudication_decision` requires a `merged_evaluation_id` for
   `merged`, so the old behaviour is no longer representable; a merge across different framework or profile
   versions is refused with `409` rather than silently producing a score that omits defects.
4. **Pair identity was order-dependent.** `UNIQUE (evaluation_a_id, evaluation_b_id, trigger)` accepted both
   `(X, Y)` and `(Y, X)`, so a retry or two concurrent adjudicators could record two decisions for one
   dispute and the second could re-point `final`/`superseded`. The pair is now canonicalised to
   `(LEAST, GREATEST)` in the service **and** stored in `pair_lo_id`/`pair_hi_id` with
   `UNIQUE (pair_lo_id, pair_hi_id, trigger)` and `CHECK (pair_lo_id < pair_hi_id)`, so a writer that
   bypasses the service is rejected too. Tests prove a reversed duplicate cannot be created, that concurrent
   reversed submissions produce exactly one adjudication, and that a duplicate changes no state at all.
5. **Translator attribution was wrong after a reassignment.** Per-translator figures credited
   `source_file_versions.assigned_translator_id` — "who holds this document now" — instead of the author of
   the revision the finding was raised against. Attribution now joins
   `quality_findings.revision_no → segment_revisions.author_id`; a revision with no recorded author is
   reported in an explicit `unattributed` bucket rather than being assigned to somebody, and a regression
   test reassigns a document mid-flight and asserts the finding does not move.

The review-correction tests are part of the suites quoted above (integration 35, PostgreSQL 16 7);
`0035_quality_adjudication_pair` is the schema half of corrections 3 and 4, and its downgrade fails closed
while a merged outcome exists.

**Non-goals honoured.** No AI/automatic adjudication; no extension of the deterministic `QaFinding` table;
no second database or service; no scheduler, no background loop, no notification provider added; no
production TMU integration; no change to the approved isolated staging topology (Cloudflare Pages
`tmu-cat-staging-frontend.pages.dev`, Render Free **Docker** backend
`vertias-cat-staging-api.onrender.com`, **Neon PostgreSQL**, Cloudflare R2 `tmu-cat-staging-artifacts` with
prefix `tmu-cat-staging/`) and no deployment change; no paid service; no `render.yaml`, Cloudflare, Neon or
R2 edit; no SMTP credentials or real customer email.

---

### Post-v1 Phase 22 — Enterprise Reporting, Business Intelligence & Client Reporting (IMPLEMENTED, migration `0036_report_snapshots`)

**Status.** Implemented on branch `arena/c21883fa-vertias-cat-new`, branched from `main` @
`d16847ab743ddaaacbb31928ae6032e4966dfc43` (Phase 21 merged, PR #61). Pull request open and **unmerged** for
independent review. Full architecture decision record: `docs/phase22-enterprise-reporting-bi.md`.

**What Phase 21 left, and what Phase 22 had to add.** Phase 21 made human linguistic judgement a first-class,
versioned record and exposed it through `/api/v1/quality/analytics`. Everything else a manager needs — is the
portfolio on time, are we meeting the SLA targets we set, is quality improving across comparable periods, and
what exactly may a client see — had no single view. The platform could answer questions about a *document*;
it could not answer questions about the *business*.

**The central decision: reporting is a query layer, not a data store.** Every figure is a grouped query over
the table that already owns the fact — `projects`/`segments` (progress, word completion),
`delivery_packages` + `source_file_versions.due_at` (on-time performance), `workflow_stage_executions` +
`sla_escalation_events` (SLA), `quality_evaluations`/`quality_findings` (MQM), `schedule_executions` (operational
health). A metric table would have been a second source of truth that drifts; a test asserts exactly one
reporting-shaped table exists so a future cache fails the suite rather than passing review.

**One thing genuinely had no home, so exactly one table was added.** An *issued* report is evidence, not a
cache: "what did the portfolio look like on 3 March, as this client was shown it" cannot be reconstructed from
current rows. `report_snapshots` stores the verbatim payload, the **resolved** window (UTC instants *and* local
calendar dates — a stored preset name would silently mean something different next month), the sections, the
generator and role, and a SHA-256 over a canonical serialisation. Reads never recompute; the hash is re-derived
from the stored payload and a mismatch is refused (`409 REPORT_SNAPSHOT_INTEGRITY_FAILED`) rather than served as
evidence. Downgrade fails closed while any snapshot exists.

**Scope before aggregation, always in SQL.** Managers see the tenant's live projects; reviewers/translators see
only projects where they hold at least one document, via `sfv_assignment_predicate` (the same predicate the
document endpoints and Phase 21 analytics use); clients see only their `ProjectClientMembership` projects. Every
payload states `scope` and the resolved `window`. The client report is *not* mounted under `/api/v1/reports` —
the client portal allow-list was not widened; it lives at `/api/v1/handover/reports/client-delivery`, and the
service re-checks the same rule regardless of URL, so the invariant does not depend on router mounting.

**"Not measurable" is a distinct answer from zero.** `_pct` returns `None` on an empty denominator; a package
with no due date is `unmeasurable_no_due_date`, never on time; stages without an SLA target are excluded from
compliance rather than counted as met; a trend with fewer than three evaluations says
`sufficient_for_trend: false` instead of drawing a line through two points.

**Deterministic QA and human MQM stay separate.** The quality report carries `signal: "human_mqm"` and a
distinct `deterministic_qa` block with `merged_into_mqm: false`; no code path adds or averages them.

**Exports are the same report, and are audited.** CSV (spreadsheet-safe, UTF-8-BOM for Persian/Arabic, nested
lists as indexed paths) and PDF (reportlab, content hash in the footer) are rendered from one payload whose
`content_sha256` travels in a response header, in the CSV rows and in the PDF footer — so an export and the JSON
view are provably the same figures, and a snapshot export reproduces the frozen bytes after the underlying data
has moved on. Generation, export and revocation are audited (`reporting.snapshot_created`,
`reporting.report_exported`, `reporting.snapshot_revoked`).

**API.** `/api/v1/reports/{catalogue,executive,project,quality,client-delivery}`, `/drill-down/{section}`,
`/snapshots` (create/list/get/revoke/export), `/export`, plus the two client routes under `/handover/reports`.
Five new diagnostic codes; each names a different remediation.

**Frontend.** `/reports` now renders an enterprise reporting workspace (`ReportingWorkspaceView`) with the
report-kind tabs driven by the API catalogue (so a control the API would refuse cannot be rendered), period and
timezone filters, KPI cards, inline-SVG bar charts that draw an unmeasured period as a gap rather than a zero
bar, per-section drill-down drawers with pagination, the issued-report ledger (open / export / revoke with a
reason, revoked rows kept and labelled) and a metric-definitions disclosure. The previous operational summary
moved to `/reports/summary`; the `admin`/`pm` route guard on `/reports` is unchanged (a new feature must not
widen an existing access rule — the pre-existing RBAC test is what caught an early attempt to do so).

**Verification.** Backend full suite **2,497 passed / 1 skipped** (of 2,498 collected; the skip is the optional
real-Argos engine. Whole `backend/tests` tree: unit 657, security 720, integration 1023, postgres 69,
performance 10, fidelity 12, e2e 5, concurrency 1, and 1 collected at package root); Phase 22 unit 24,
integration 50 + 16 + 12, performance 7; PostgreSQL 16 Phase 22 7 and the whole `tests/postgres` directory 69
passed / 0 skipped; `verify_migrations.sh` PASSED at head `0036_report_snapshots` at the time of that merge
(later superseded by `0037_report_subscriptions`; 86 tables at the Phase 21
merge, 85 tables at `0036` — the count at head, excluding `alembic_version`); frontend 183 passed / 3 skipped,
`tsc` clean, `npm run build` ✓. Adversarial coverage: tenant leakage (identical 404s, disjoint portfolios), role
escalation (403s including the catalogue, and no partial write), time-window boundaries (exclusive end, Kabul
offset, a real DST day, five impossible windows), empty datasets (`null` not 0 %), 300-document scale (bounded
statement count, budget, honest truncation, paged drill-down), and concurrent snapshot generation (ten parallel
writers, one digest, zero rows lost — on SQLite and on live PostgreSQL 16).

**Review corrections, second round (independent review, before merge).** One finding, and it is the same
class of mistake one level down. The first round scoped workflow facts to the actor's *projects*; a project is
worked by several people and one instance runs per project, so `sla_compliance`, `blockers`
(blocked instance ids and reasons, overdue stage keys), `progress.workflow_stages` and the two drill-downs all
still described every stage in a project to everyone holding one of its documents. Stage visibility is now
`workflow_stage_executions.assignee_id = actor` (`_stage_scope_clause`) — the column the workflow surface
already uses to decide whether an actor may see an instance — with an unassigned stage visible to nobody, since
the model has no way to attribute it. Escalations follow the same reasoning through their non-null
`stage_execution_id`. Delivery packages gained a stated boundary rule: a contributor may see that a bundle
exists when it carries their document, and the totals *of their own documents* in it, but the per-package
document and word counts are recomputed over their scope and each row says which basis it used
(`document_count_basis`, `includes_documents_outside_scope`) — a mixed bundle must not let either half infer the
other's size. `delivery_performance` now measures on-time against the package's own visible documents instead of
the earliest due date across the whole project. `backend/tests/integration/test_phase22_stage_scope_regressions.py`
adds 12 tests on one project with two contributors holding different documents and different stage assignments,
plus overdue stages, an escalation per stage and a blocked instance; 10 of the 12 fail against the previous
service. A seventh PostgreSQL 16 test runs the new predicates and the mixed-package aggregate on a real server,
and is registered as required migration evidence.

**Review corrections (independent review, before merge).** Two findings, both fixed on the same branch:
(1) four project-report sections — delivery performance, delivery history, the SLA escalation count and the
pending-delivery blocker count — applied the organisation scope but not the contributor assignment scope
when no `project_id` was supplied, so a reviewer's or translator's default report counted tenant-wide
packages and escalations while declaring `scope: assigned_documents`. Scoping now happens in SQL before
aggregation: packages through `delivery_package_items.document_id` in the actor's assigned documents,
escalations through `sla_escalation_events.project_id` in the actor's assigned projects, and both are `AND`ed
with any explicit project filter so a filter can only narrow. Manager (organisation-wide) and client
(membership-scoped) behaviour is unchanged and pinned by unchanged tests. The new
`tests/integration/test_phase22_reporting_scope_regressions.py` builds two projects for two different
contributors with no project filter, and asserts the report JSON, the drill-down and the CSV export contain no
unauthorised package id, delivery reference, title, client name, filename, digest or timestamp — eight of its
tests fail against the pre-fix service, which is how the suite proves it would have caught the defect.
(2) the MQM trend used `total >= 2` in the service while ADR-22 and the UI said three; it now uses the single
constant `MIN_EVALUATIONS_FOR_TREND = 3`, publishes it as `trend_threshold`, derives the note from the same
comparison, and the UI reads the served number instead of repeating it. Boundary tests cover 0, 1, 2 and 3.

**Defects found and fixed while verifying.** Twelve, recorded in ADR-22 §4.3. The substantive ones:
`_scoped_project_ids` hid a project with no uploads from a manager's portfolio; the content hash covered
`generated_at`, so an export could never match its JSON; export applied a second, stricter role list (a second
source of truth for access); a per-person quality report was open to contributors; the snapshot window was
re-derived instead of being returned verbatim; and the new workspace initially mounted on `/reports` for all
internal roles, which loosened an existing guard.

**Non-goals honoured.** No deployment of any kind: no staging backend deploy, no production deploy, no
Cloudflare/Neon/R2/Render configuration change, `render.yaml` untouched, no scheduler activated, no live
TMU/ANP system connected, no paid service, no SMTP credentials or real customer e-mail. Pushing the branch does
cause CI to build automated frontend **preview** deployments (a Cloudflare Pages branch preview and a Vercel
preview); those are previews of a static bundle, not a backend deployment, and nothing in this phase promotes
them. No scheduled or e-mailed reports (that would require activating a scheduler); no BI query language or
user-defined dashboards (the section catalogue is closed); no data warehouse or ETL; no change to any existing
table, endpoint or migration.

### Post-v1 Phase 23 — Scheduled Reporting, Subscription Governance & Automated Distribution (IMPLEMENTED, migration `0037_report_subscriptions`)

**Status.** Implemented on branch `arena/16d4e8f4-vertias-cat-new`, branched from `main` @
`58b220118fe4a2c0fa5a77d893101313f55da614` (Phase 22 merged, PR #62). **Merged to `main`** as PR #63, merge commit
`ebb8cb5fdd0081678f5fc6ca84f8e8943e9d06e4` — which is the base Phase 24 branches from. Full architecture
decision record: `docs/phase23-scheduled-reporting.md`.

**The central decision: a subscription is policy, not storage.** Phase 22 made a report an *issued* object — a
frozen `report_snapshots` row whose hash is re-derived on read. Phase 23 adds the standing instruction that
produces one on a cadence, and splits the two cleanly: a subscription stores "which report, over which period
rule, for whom, on what cadence" and nothing else; the report it produces is an ordinary Phase 22 snapshot with
added provenance (`subscription_id`, `execution_id`, `report_window_key`) and a **partial** `UNIQUE (execution_id)`
so one execution can never produce two reports while every ad-hoc Phase 22 snapshot is untouched. A test asserts
authoring a subscription produces zero snapshots.

**Cadence is a bounded extension, not a second scheduler.** Phase 20's `ScheduleSpec` gained `weekly` and
`monthly` (keys `w:` and `m:`) with the same properties the existing cadences have: a key is unique per calendar
unit so DST can neither duplicate nor skip a run, `fold=0` resolves an ambiguous local time to its first
occurrence, a non-existent local time resolves forward under the same local-date key, and a monthly rule on day
29–31 is **clamped** to the last day of a shorter month and reports `day_clamped: true` rather than skipping.

**Execution is a command; the platform owns no scheduler.** `python -m app.workers.reporting --once` claims
bounded work, generates, queues distribution, writes a heartbeat and exits 0/1/2/3. Nothing in the lifespan, a
request or a thread calls it — exactly the Phase 18–20 contract. What follows is stated rather than glossed: an
active subscription on a deployment nobody invokes accumulates `missed` executions, and the health payload
separates `last_tick` (a real pass), `last_dry_run`, `last_invocation` and a narrow `verified` flag that is true
only for a recent, successful, **non-dry-run** pass. A test drives real traffic through the app and asserts no
snapshot was produced.

**Distribution is Phase 19's outbox, and the platform says when it cannot deliver.** Generation writes
notifications and delivery rows; sending is the Phase 19 worker's job. With no transport configured the email
channel records `deferred` and the UI says `Deferred — transport not configured` — the vocabulary has no word for
"sent" that a disabled transport can borrow. `_channel_state` maps each channel's own ledger counts to the worst
thing that actually happened, and a unit test enumerates the combinations that would otherwise flatter the system.

**A recipient list is a declaration, never a grant.** `app/reporting/recipients.py` resolves the audience against
live access at generation **and** again at delivery, from the same functions, so the two answers cannot drift. A
closed verdict vocabulary says *why* somebody will not receive a report instead of dropping them silently, and the
stored summary counts refusals without naming them. A membership revoked after generation produces a terminal
failure at send time, which is the property the phase exists for.

**Governance is evidence.** Separation of duties in the authority matrix (admins author all five kinds
organisation-wide and may run by hand; a PM authors only project-shaped kinds for projects they manage and may
not run by hand; reviewers, translators and clients may not author at all), CAS on `version` so a stale edit is a
409 rather than a silent overwrite, a mandatory reason on every change, and two append-only ledgers (the
per-subscription event table and the tenant-wide audit log) written with the same actor. Revocation is terminal.

**API.** `/api/v1/reports/subscriptions` — `catalogue`, `health`, collection `GET`/`POST`, `GET`/`PATCH /{id}`,
`/{id}/pause|resume|revoke|preview|run`, `/{id}/executions`, `/{id}/events`, `/executions/{id}`; plus Phase 22's
`GET /api/v1/reports/operational`. Eight new diagnostic codes, each naming a different remediation; a role that
may not author is a 403 (`AUTHORIZATION_DENIED`) rather than a 422, because the definition was well formed.

**Frontend.** `/reports/subscriptions` behind the *unchanged* `RequireAuth allowedRoles={["admin","pm"]}` guard,
with controls derived from the API catalogue (a PM has no "run now" button because the service would refuse it),
per-channel delivery chips rather than one blended badge, a configuration preview that writes nothing, and an
execution list whose empty state says "this does not mean the subscription is healthy".

**Defects found and fixed while verifying.** Six, and two of them were behavioural rather than cosmetic.
(1) `_live_execution` treated *any* `claimed` row as live, so a window queued by "Run now" (no owner, no lease)
left the subscription permanently deferred — the planner skipped it every pass because it looked busy with work
that did not exist; "live" now means an owned claim with an unexpired lease, and the retry claim was narrowed the
same way so a tick cannot take a window another worker holds. (2) The Phase 19 outbox re-suffixed Phase 23
delivery keys with `:{channel}`, which made every scheduled-report key unparseable and therefore **silently
disabled the delivery-time re-authorisation**; the outbox now rewrites `rsubn:…` into `rsub:…:{channel}` and a
unit test pins the transformation as a contract. (3) `_project_access` joined `source_file_versions` to
`document_models` without `projects`, producing a cartesian product — a *wider* access answer than the document
endpoints give. (4) `_channel_state` could not label `partial`. (5) The health payload conflated a dry run with a
real pass. (6) Migration `0037` used `sa.inspect` in offline (`--sql`) mode, where there is no connection to
inspect.

A second independent review then found two P1 defects in failure paths the suite did not exercise, and both
were fixed on the same branch without reopening the phase. (10) **A PM recipient was authorised by the wrong
rule.** `_project_access` resolved a PM through `is_org_manager`, which includes PM, so a PM was authorised as
a recipient for *every* project in the tenant — the reported symptom was a refusal, but the real defect was an
over-grant in the more serious direction. The audience rule is now ownership
(`projects.project_manager_id == user.id`), checked before the manager branch; admins are unchanged and
cross-tenant or unmanaged projects stay refused. Eight tests were added and five fail against the old rule.
(11) **Snapshot creation and execution finalisation were not crash-atomic.** `create_snapshot` committed the
snapshot and Phase 23 patched provenance on afterwards, so a worker dying between the two left evidence that
did not name its execution — and the retry was then refused by the partial `UNIQUE (execution_id)`, stranding
the execution. `create_snapshot` now takes optional provenance and writes it in the INSERT before committing;
`_recover_stale` reconciles an existing snapshot rather than abandoning the window; `_execute_one` checks for
one before generating. Both recovery paths are conditional `UPDATE`s fenced on owner, expired lease and
`snapshot_id IS NULL` — the last predicate added because the first version failed its own new PostgreSQL test,
where two concurrent recoverers both adopted and wrote two ledger events. A fault-injection test commits a real
snapshot and raises, then proves the next tick produces exactly one snapshot with the original
`content_sha256` and payload, finalised onto the execution; two PG16 tests cover concurrent recovery and
provenance visible on a fresh connection. All five fail against the pre-fix code.

A third review round found one more P1, and it is the most consequential of the three rounds because the
symptom was silence. (12) **Recovery could finish a window without distributing it.** `_recover_stale` adopted
a snapshot and wrote `status='succeeded'`/`delivery_status='pending'`, then cleared the lease — but never
called `distribute_report`. The normal path distributes in `_execute_one`; recovery did not. A worker killed
after its snapshot commit therefore left a report that recovery adopted and declared finished while
subscribers received nothing. Recovery now calls `resume_distribution_for_execution`, which invokes the *same*
`distribute_report` the normal path uses, so live re-authorisation, refusal accounting and outbox deduplication
are identical by construction; the execution is finalised from the Phase 19 ledger rather than from a constant.
A paused or revoked subscription withholds rather than sends (applied on the execution path too, which is where
a graceful failure retries — the two paths had disagreed). Two recoverers cannot both resume because the
acquiring `UPDATE` takes a short live lease, so no new status value or migration was needed. The test helper now
distinguishes a real crash (`BaseException`, leaving the row `running` with a live lease, as `kill -9` does)
from a graceful failure (`RuntimeError`, retried through `_execute_one`) — an earlier version of the helper
conflated them and quietly tested the wrong path. Five tests fail against the pre-fix code, including a PG16
test proving one delivery per eligible recipient/channel on a real server and that a revoked recipient stays
suppressed.

CI had earlier surfaced three more, each invisible to a narrower local run. (7) A **second** workflow,
`idml-format-verify.yml`, carries its own `EXPECTED_HEAD` and still named `0036_report_snapshots`; both workflows
now name the new head. (8) Phase 22's "no second copy of report data" guard asserted on *table names* containing
`report`, which forbade legitimate policy tables — and would have passed a metric table called `metric_daily`; it
now asserts on columns (no payload, no digest, no metric/aggregate/cache column outside `report_snapshots`) and
was mutation-tested against a `report_metric_cache` and a `report_snapshot_copy` table, both rejected. (9) A
Phase 18 fixture backdated an overdue stage by 4,000 wall-clock minutes while the deadline is recomputed against a
Mon–Fri business calendar, so the "a day late" rule had not fired when the stage was entered near a weekend — the
suite passed or failed depending on the weekday CI ran. It now backdates two weeks, and a new test proves the
default clears the 1,440-minute offset for an entry at every hour across four consecutive weeks (and fails against
the old default).

**Verification.** Backend `tests/unit` + `tests/integration`: **1888 passed, 1 skipped** (the skip is the
pre-existing optional real-Argos engine); the whole backend tree as CI runs it (adding `security`, `e2e`,
`postgres`, `performance`, `fidelity` and `concurrency`): **2715 passed, 1 skipped**. Phase 23 suites: unit 27
(scheduling) + 73 (policy) + 55 (recipients and delivery state), integration 51, PostgreSQL 16 10. Whole `tests/postgres` directory on live PostgreSQL 16 via
`pgserver`: **76 passed**, and `scripts/verify_pg16_migrations.py` reports `tests=76 failed=0 skipped=0` with every
registered name present; `verify_migrations.sh` PASSED forward → rollback → re-upgrade at head
`0037_report_subscriptions` (88 tables excluding `alembic_version`). Frontend: `tsc` clean, **204 passed / 3
skipped** across 24 files, `vite build` ✓. The worker CLI exits 2 without `--once` and 0 for a dry run and a real
pass, and its scope lock key (`reporting-tick`) is distinct from Phase 20's.

**Non-goals honoured.** No deployment of any kind: no staging or production backend deploy, no
Cloudflare/Neon/R2/Render configuration change, `render.yaml` and `vercel.json` untouched, **no scheduler
activated** (no cron, timer, `while True`, and `TMU_CAT_OPERATIONS_SCHEDULING_PROVIDER` remains `none`), **no
delivery provider activated** (`TMU_CAT_EMAIL_BACKEND` unchanged; no SMTP host, credential or sender address was
created, and no real customer address appears in any test). No change to an existing table's meaning, endpoint or
behaviour: `0037` is additive and performs no backfill, and the existing `/reports` route guard is unchanged.
Pushing the branch produces automated frontend **preview** builds; those are previews of a static bundle, not a
backend deployment.

### Post-v1 Phase 24 — Identity Federation: SSO, Account Linking & Directory Provisioning (IMPLEMENTED, migration `0038_identity_federation`)

**Status.** Implemented on branch `arena/e7eca60b-vertias-cat-new`, branched from `main` @
`ebb8cb5fdd0081678f5fc6ca84f8e8943e9d06e4`. Pull request open and **unmerged** for independent review. Full
architecture decision record: `docs/phase24-identity-federation.md`.

**The central decision: a provider is configuration the platform *verifies* before it trusts it, and a person
is their subject, not their e-mail address.** Phase 24 adds OIDC single sign-on and an inbound SCIM 2.0 subset,
and refuses the four shapes that make enterprise SSO a liability: a callback URL taken from the request, an
e-mail address treated as the identity, a "link or create" default nobody chose, and MFA quietly skipped because
the provider said it did some. The callback is derived from configuration and only *displayed* to an operator;
an `IdentityLink` is `(organisation, issuer, subject)` under `uq_identity_link_org_issuer_subject`; linking is an
explicit four-value policy (`disabled` / `existing_only` / `verified_email` / `auto_provision`) of which exactly
one creates accounts; and a federated sign-in passes through the *existing* `evaluate_login_mfa_gate_in_tx`, so a
provider row can tighten MFA but can never switch off what the organisation requires. A challenge response
carries no `access_token` at all, which the integration suite asserts by key absence.

**Seven additive tables, no existing table touched.** `identity_providers`, `identity_links`,
`identity_auth_states`, `scim_provisioning_tokens`, `scim_external_ids`, `scim_groups`, `scim_group_members` —
`TABLES_AT_BASE = 88` → `TABLES_AT_HEAD = 95`, `users` unchanged, no backfill, and a downgrade that **fails
closed** while any link or provider is still live. Because the head moved, the earlier phases' "this migration is
additive" tests were pinned to *their own* revision (`PHASE_REVISION`) instead of the moving `head`: an assertion
about what 0036 adds must not grow every time a later phase adds a table, and pinning it is what keeps 0037's
three tables and 0038's seven asserted by the phase that introduced them.

**Secrets are absent by construction, not by redaction.** The provider DTO has no field for the client secret or
its ciphertext — only `has_client_secret`, `client_secret_key_version` and `secret_needs_rotation` — so no
template can render one. At rest the secret is AES-256-GCM with AAD binding it to `(organisation_id, provider_id)`
on the existing MFA keyring; the PostgreSQL suite copies a ciphertext onto another provider row and proves it
fails `MfaSecretIntegrityError` and that the plaintext appears in no column. A SCIM token is
`tmucat_scim_` + 20 characters, stored only as a SHA-256 hash plus a display prefix, returned exactly once in the
201 that created it, and terminal on revocation (`409` on a second attempt, `401` — indistinguishable from
unknown — to the directory).

**Four real defects the integration tests found, all fixed.** (1) Federation refusal audit rows were rolled back
with the request transaction, so a hostile callback stream left no evidence. (2) The same rollback un-consumed
the authorization state, so "single-use" held only for *successful* exchanges — a captured callback was
replayable. Both are fixed by committing in `_audit_failure`; a burned state is by design. (3) Enabling SSO
locked out the administrator who enabled it, making an IdP outage unrecoverable by configuration — `admin` is now
break-glass alongside `platform_admin` (non-escalation: `admin` already owns `allow_local_fallback`), while
`pm`/`reviewer`/`translator` remain fully subject to the policy. (4) The injected transport's network error was
not an `OidcTransportError`, so `/check` mis-classified "unreachable" as an internal failure.

**Two defects only PostgreSQL exposed.** `scim_provisioning_tokens.token_prefix` was `VARCHAR(16)` against a
20-character generated prefix — silently stored by SQLite, `StringDataRightTruncation` on every insert on a real
server; and `ck_identity_provider_disabled_at` was an *implication*, permitting an `active` provider that also
carried a `disabled_at`. The first is now `VARCHAR(32)`, the second a biconditional between status and timestamp.
These two are the argument for the PG16 suite existing rather than trusting SQLite.

**Review round 1 — three findings, all closed.** An independent review of the first head raised three issues
plus two documentation inconsistencies, and all five are fixed rather than argued with:

1. **SSO was not connected to the sign-in experience.** The backend existed; the journey did not. The login page
   now carries a workspace-slug field and an SSO button that navigates to the provider; `/login` redeems a
   **one-shot handoff** (single-use, 60 seconds, hash-only, organisation-scoped) so the session token is
   delivered in a response body and **never in a redirect URL**; an MFA challenge raised by a federated sign-in
   is routed into the existing second-factor form; and `sso_error` is mapped to words. Ten frontend tests drive
   the journey, including the "already used" and refusal-code paths.
2. **The authorization state was not bound to the initiating browser.** A one-time `state` proves an
   authorization was *issued*, not that *this* browser asked for it — so login CSRF and cross-browser session
   confusion were both possible. `start` now mints a browser transaction secret, stores only its SHA-256 on the
   state row (`browser_binding_hash`), and sets it as an `HttpOnly`, `Secure`, `SameSite=Lax` cookie scoped to
   `/api/v1/auth/sso` for 300 seconds. The callback must present it, and the check runs **before** consumption so
   an attacker's attempt cannot burn the legitimate browser's state. Tests prove a second browser is refused
   while the first still completes, and that the reason is recorded distinctly (`browser_binding_missing` versus
   `browser_binding_mismatch`).
3. **The origin check ignored ports.** `https://idp.example.com` accepted `https://idp.example.com:8443` — the
   same host and a different listener. `oidc.full_origin()` now compares scheme, hostname and effective port (443
   made explicit for https), and both the discovery validator and the transport use it. Regressions cover a
   different port, a different scheme, the explicit default port, and a transport bound to a non-default port.
4. The migration docstring said "four tables" while the upgrade creates seven; corrected, and the three SCIM
   tables it omitted are now described.
5. The Phase 23 entry above said "unmerged"; PR #63 merged as `ebb8cb5`, this branch's base.

**Review round 2 — two findings, both closed.** A second review of `a4fab09` raised two issues, and both were
correct:

1. **The handoff was a bearer credential in a URL.** Round 1 kept the session token out of the redirect but left
   the one-shot *handoff* in the query string (`/login?sso_handoff=…`) — still written to browser history,
   `Referer` headers and access logs, and still collectable by anything that can read a URL. The redirect now
   carries only the marker `sso=complete` plus the sanitised `return_path`; the handoff is an `HttpOnly`,
   `Secure` cookie scoped to `/api/v1/auth/sso` with a 60-second life (`SameSite` from the Deployment decision
   below), redeemed by
   `POST /api/v1/auth/sso/handoff` — a route with no path parameter, no query and no body (the OpenAPI document
   for it has neither `parameters` nor `requestBody`, and a test asserts that). Redemption additionally requires
   the `tmu_sso_binding` cookie from the start of the flow, compared before consumption, so the handoff is not
   transferable: a copied value is refused in another browser *and the legitimate browser can still complete*.
   Adversarial tests cover cross-browser redemption (missing and mismatched binding), eight concurrent
   redemptions (exactly one `200`), replay after success, expiry, and organisation isolation; a refused
   redemption is committed to the ledger as `identity.sso.handoff_refused` before the error is raised, which is
   the same defect class round 1 found in the callback.
2. **One setting cannot describe a two-origin deployment.** `TMU_CAT_PUBLIC_APP_BASE_URL` was being used as the
   API origin (OIDC callback), the frontend origin (outcome redirect) and the base of email deep links. The
   approved deployment serves Cloudflare Pages and Render as separate hosts, so those are three different
   answers. `TMU_CAT_PUBLIC_BACKEND_ORIGIN` and `TMU_CAT_PUBLIC_FRONTEND_ORIGIN` are now separate settings with
   independent validation — bare `scheme://host[:port]`, https in a hardened environment, and the frontend
   origin present in `TMU_CAT_CORS_ORIGINS`. `build_redirect_uri` uses the API origin and never falls back to the
   frontend; outcome redirects use the frontend and never the API. `TMU_CAT_PUBLIC_APP_BASE_URL` remains the
   single-origin fallback, so existing deployments need no new variable. The split-origin suite runs against
   `https://cat.pages.dev` and `https://cat-api.onrender.com` and asserts the callback URL, the success redirect,
   the refusal redirect, the provider-error redirect, the unchanged JSON mode, the credentialed CORS the handoff
   cookie requires, and six rejected configurations.

**Round 3 — one finding, answered by a change of architecture.** `startSso()` called `requestJson()` without
`credentials: "include"`, and both SSO cookies were `SameSite=Lax` while the approved deployment puts the
application on `*.pages.dev` and the API on `*.onrender.com` — two different **sites**, not merely two origins.
A real Chromium confirms the consequence: a `Lax` `Set-Cookie` from a cross-site response is dropped *before it
reaches the cookie jar*, so the binding was never established and the flow could not complete. The fix is not a
different `SameSite` value:

* `startSso()` and `redeemSsoHandoff()` send `credentials: "include"` via a named constant, with a real-browser
  regression test that fails if it is removed (the same call without it stores nothing);
* **the application and the API must share a registrable domain** — `app.<domain>` on Pages and `api.<domain>`
  on Render, as custom domains. Cookies are then first-party, `Lax` suffices, and there is no third-party-cookie
  dependency at all; `Settings` computes the relationship with the browser's own public-suffix rule and
  `validate_public_origin_configuration` **refuses to start** on a different-site pair;
* `SameSite=None` exists only behind an explicit `TMU_CAT_ALLOW_CROSS_SITE_SSO_COOKIES` opt-in that documents the
  dependency it accepts, and is never selected automatically;
* the required DNS, hosts, TLS, environment variables and sticky routing are written down in
  `docs/phase24-identity-federation.md` §7.1 — documented only, **nothing was applied**.

Evidence is a real Chromium 158 driven by Playwright across two HTTPS origins (`backend/tests/browser/`, **17
passed**): binding establishment with and without credentials, the top-level callback presenting the binding,
the handoff cookie and marker-only redirect, redemption receiving both cookies, a second browser refused,
replay and six-way concurrency staying single-use, expiry and refusal, nothing credential-bearing in any URL, and
the cross-site pair failing with `Lax` while working with `None`. The third-party-cookie-blocked case is *not*
claimed: this browser ignores the blocking flags, which is exactly why the design does not depend on them.

**Round 4 — two evidence failures, and two product defects the new evidence found.** Review round 4 accepted the
architecture and challenged the proof.

1. **The public-suffix calculation was incomplete** (blocking). The hand-maintained set knew `uk` but not `co.uk`,
   so `app.alpha.co.uk` and `api.beta.co.uk` — two registrable domains — were accepted as one site, and the
   application would have chosen `SameSite=Lax` for a cookie flow a browser would refuse. The rule is now the real
   **Public Suffix List** (`app/site_scope.py`, dependency `publicsuffixlist`, both ICANN and private sections, no
   fallback heuristic, revision logged at startup, updated as a reviewed dependency bump). 30 regression cases:
   `co.uk`, `com.au`, `co.nz`, private hosting suffixes, IPv4/IPv6 literals, ordinary `.com`, and agreement with
   the installed list rather than with a second table.
2. **The browser tests proved cookie mechanics, not the product.** They drove servers written for the test and
   chose `credentials: 'include'` themselves. `tests/browser/test_phase24_real_product_browser.py` now runs the
   real FastAPI app, a synthetic database, the phase's fake provider through the production transport seam, and
   **the production bundle** in Chromium: the browser clicks the real sign-in button, and a mutation test rewrites
   `credentials: "include"` out of the built artefact and requires the journey to break.

Driving the shipped path found **two defects that no existing test could reach**, which is the argument for this
kind of evidence:

* `/api/v1/auth/sso/default/start` — the route the shipped login page actually calls — passed the literal
  `default` down as a provider key, so every unqualified sign-in failed with `IDENTITY_PROVIDER_NOT_FOUND` right
  after `/availability` had reported SSO available. `default` is now the documented "resolve the tenant's provider"
  value, and it is not a legal provider key.
* `build_redirect_uri` produced the **JSON** callback, so the URL registered with every provider ended the journey
  by rendering a body containing a session token, and the round-2 redemption design could never run. The registered
  callback is now `…/callback?redirect=1`, the browser form the redirect-mode service was always emitting.

Both are fixed, with integration *and* browser regressions.

**Round 5 — one pin, one scheme.** Three focused corrections, scope otherwise unchanged.

1. **The Public Suffix List is exactly pinned.** `publicsuffixlist==1.1.2.20261124` replaces the range, because a
   range would let two installs of this commit make different cookie-scope decisions. The data file's SHA-256 and
   rule count are asserted, the declaration is parsed out of `pyproject.toml` and checked for exactness, and the
   startup log still reports the revision.
2. **Same-site is now schemeful.** `site_scope.is_same_site()` requires both origins to be `https` as well as
   sharing a registrable domain, so a mixed-scheme pair is no longer granted `SameSite=Lax`; startup refuses it in
   **every** environment with a message whose remedy is a certificate, not a custom domain, and the site refusal can
   no longer say "different *sites*" when the sites are equal.
3. **Regressions** for both, with the existing PSL, private-suffix, browser and mutation tests unchanged.

Strict same-origin return-path validation is unchanged: `sanitize_return_path` is applied on the way in and again
on the way out, and it is the only non-marker value a redirect ever carries.

**Verification.** Phase 24 suites: `test_phase24_oidc_protocol.py` **99**, `test_phase24_account_linking.py`
**53**, `test_phase24_scim.py` **85**, `test_phase24_public_suffix.py` **55**,
`tests/integration/test_phase24_sso_scim.py` **132**, and the new
`tests/postgres/test_postgresql16_identity_federation.py` **14 passed** on live PostgreSQL 16 (additive
migration and fail-closed downgrade; per-tenant uniqueness of subject, issuer, active key and external id; the
authorization state bound to one browser and refused — without being consumed — for a wrong or missing binding;
**two concurrent callbacks consume one state exactly once** — one `consumed`, one `state_replayed`; four
concurrent SCIM creates of one `externalId` yield one user and one external id; the closed role vocabulary
refuses `platform_admin`, `client`, `''` and `ADMIN` but stores `admin`/`pm`/`reviewer`/`translator`/`NULL`;
structural tenant scoping; unlink revoking sessions; AAD-bound secret; and a `token_hash` of 64 hex characters
with the raw token in no column). `verify_migrations.sh` PASSED forward → rollback → re-upgrade at head
`0038_identity_federation` (95 tables excluding `alembic_version`), and all fourteen new tests are registered in
`scripts/verify_pg16_migrations.py`. Frontend: `tsc` clean, **234 passed / 3 skipped** across 26 files including
20 federation-console tests and 11 SSO-journey tests, `vite build` ✓.

**Configuration a split deployment must set (documented here, applied nowhere).** One registrable domain with
`app.<domain>` on Cloudflare Pages and `api.<domain>` on Render as **custom domains** — not `*.pages.dev` and
`*.onrender.com`, which are different sites and are refused at startup — plus `TMU_CAT_PUBLIC_FRONTEND_ORIGIN`
(the `app` origin), `TMU_CAT_PUBLIC_BACKEND_ORIGIN` (the `api` origin), that frontend origin in
`TMU_CAT_CORS_ORIGINS`, `TMU_CAT_ALLOW_CROSS_SITE_SSO_COOKIES` left unset, and one instance or session affinity
(the handoff store is process-local). A single-origin deployment keeps `TMU_CAT_PUBLIC_APP_BASE_URL` alone and
behaves exactly as it did before Phase 24. Full table: `docs/phase24-identity-federation.md` §7.1.

**CI is finally real, and it caught a defect local runs could not.** On
`eb184629fce24fa2e9afd0e92398fc0e0b49fb55` all seven checks executed and passed — Phase 5 backend (including the
live PostgreSQL 16 migration chain and the reversible chain), Phase 5 frontend, Phase 3 and Phase 4 Docker, IDML,
Vercel and Cloudflare Pages (runs `46577377737`, `46577377782`, `46577377878`, `46577377703`). The earlier
`steps=0` failures were an account billing restriction, not a configuration fault. Review round 6 found that two
workflows still pinned `EXPECTED_HEAD: "0037_report_subscriptions"` after `0038_identity_federation` became the
head — a guaranteed failure on the first runner that executed it, reproduced locally as exit 1 and now passing in
CI in both workflows that run it. The pin was removed rather than updated, so the script's own default (the
current head) is the single source of truth and cannot drift again.

**The browser gap is now closed.** A dedicated workflow, `Phase 24 Real-Browser Verification`, provisions
Playwright's CI Chromium plus the system libraries it needs and runs the 26 tests that every other workflow
skipped: **passed=26, skipped=0, failed=0** on head **`b1b5407cd2d13060632ca6381f6cb930a63990d0`**, run
**`46615969646`** — the head on which the exact driver pin was exercised and against which every other Phase 24
check was verified. (The workflow re-runs on every push, so the authoritative result for any later head is that
head's own check run; a documentation-only commit does not change it, as `b8ae32d`/`46620331285` confirms.) The
intermediate runs (`8ddf774` failed on a snap-shim Chromium; `584e0db` and `8a015ee`
passed with log-only and then API-readable counts; `25f0a5a` passed with a version range) are superseded and are
not cited as evidence. The driver is pinned exactly to `playwright-core@1.65.1` —
the version that produced the evidence — because a range would let npm pick a newer patch and change the browser
under test. Two guards make the result evidence rather than assertion: the job fails if the browser is unusable
before the suite, and fails unless exactly 26 pass with zero skips after it. `scripts/build_chromium_nss.sh` was
found to be unrunnable (wrong NSPR/NSS extraction paths and a 404 NSS repository) and is repaired, though CI no
longer needs it.

**Non-goals honoured.** No deployment of any kind: no staging or production backend deploy, **no identity provider
was contacted**, no tenant directory was connected, no Cloudflare/Neon/R2/Render configuration change, `render.yaml`
and `vercel.json` untouched, and no customer credential, secret, token or real address exists in this repository
or in any test (the integration suite's `FakeIdentityProvider` mints its own keys and enforces PKCE locally). No
SAML, no SCIM write-back to the directory, no IdP-initiated sign-in, no password migration. `0038` is additive and
performs no backfill; no existing endpoint changes behaviour, and the new `/admin/identity` route guard (`admin`)
is **narrower** than the `/admin` area it sits in (`admin` + `pm`). Pushing the branch produces automated frontend
**preview** builds; those are previews of a static bundle, not a backend deployment.
