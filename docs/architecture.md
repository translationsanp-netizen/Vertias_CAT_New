# System Architecture: TMU CAT Platform (`Vertias_CAT_New`)

## 1. Verified Runtime & Environment Baseline (`Directive §5`)

Before selecting the architecture and stack, the execution environment was inspected directly:

| Dimension | Verified Environment State | Architectural Consequence |
|---|---|---|
| OS & Hardware | Linux `6.1.158+` x86_64, 2 vCPU, 3.8 GiB RAM | Lightweight modular monolith + in-repo worker avoids multi-JVM/cluster memory exhaustion. |
| Python Runtime | Python `3.11.2` (`venv`, `pip`, built-in `sqlite3` `3.40.1` with `FTS5 trigram` enabled) | Ideal runtime for FastAPI application backend, SQLAlchemy 2.0 + Alembic migrations, direct `zipfile` + `lxml` OOXML processing, and `rapidfuzz` matching (`Report §1.3`, `§6.2`, `§7`). |
| Node Runtime | Node.js `v22.22.3`, `npm 10.9.8`, `yarn 1.22.22` | Ideal runtime for React + TypeScript + Vite + `@tanstack/react-virtual` translation workspace (`Report §6.2`, `§17.2–17.3`). |
| Database Daemon | No local PostgreSQL/Redis server pre-installed; SQLite `3.40.1` available locally | Persistence engineered with **SQLAlchemy 2.0 + Alembic** supporting **persistent SQLite (WAL mode + strict `PRAGMA foreign_keys=ON`)** in standalone operation AND **PostgreSQL 15+ / Supabase Postgres** via `DATABASE_URL` without code rewrites (`ADR-003`). |
| Office / Browser Binaries | No `soffice` (LibreOffice) or system `chromium` binary installed | Tier-1 Structural HTML preview built natively (`Report §18.1`); independent OOXML verification performed via `lxml` + OPC validator + independent `python-docx` reader; full-stack React-to-FastAPI E2E tests run via Vitest + Testing Library over real HTTP against a live Uvicorn server (`ADR-009`). |
| Outbound Network | Restricted to `github.com`, `registry.npmjs.org`, `pypi.org` | Zero reliance on external cloud APIs, CDNs, or SaaS builders; 100% reproducible offline/self-hosted operation once dependencies are installed. |

---

## 2. High-Level Modular Monolith Architecture (`Report §3.1`, `§3.3`, `§27.1–27.2`)

Following `Report §3.3` and `§27.1–27.2`, the platform is architected as a **strictly layered Modular Monolith** with explicit domain contracts, immutable artifact storage, and a database-backed job state machine.

```mermaid
flowchart LR
  subgraph Client["Browser Workspace (React + TypeScript + Vite)"]
    SH[Project & Resource Shell]
    GRID[Virtualized Segment Grid\n@tanstack/react-virtual]
    TAGED[Constrained Segment & Tag Editor]
    DOCK[Assistance Dock:\nTM / Terms / QA / Revisions / Tier-1 Preview]
  end

  subgraph Server["Backend Modular Monolith (Python 3.11 + FastAPI)"]
    AUTH[Auth & Tenancy Boundary]
    PROJ[Project & Audit Module]
    JOBS[Job Orchestrator & Diagnostics]
    SEGSVC[Segment & Concurrency Service]
    TMSVC[TM Retrieval & Reranking Engine]
    TERMSVC[Concept Termbase & Recognizer]
    QASVC[Configurable QA Engine]
    PREVSVC[Tier-1 Structural Preview Builder]
    INTER[TMX / TBX / XLIFF Interchange]

    subgraph DocEngine["Isolated Document Pipeline Boundary"]
      GUARD[Upload & Archive/XML Security Guard]
      DETECT[Format Detector & Capability Registry]
      DOCX_IN[DOCX OPC Parser & Story Extractor\nzipfile + hardened lxml]
      SRX[Versioned Locale SRX Segmenter]
      DOCX_OUT[Deterministic DOCX Reconstructor]
      VAL[Multi-Layer OPC & XML Validator]
    end
  end

  subgraph DataPlane["Persistence & Immutable Storage"]
    DB[(Relational DB\nSQLite WAL Standalone /\nPostgreSQL Ready)]
    STORE[(Immutable Artifact Store\nContent-Addressed + Quarantine)]
  end

  Client <-->|Relative /api/v1 JSON & Multipart| Server
  JOBS --> DocEngine
  DocEngine --> STORE
  Server --> DB
  Server --> STORE
```

### Mapping of the 13 Architectural Responsibilities (`Directive §5`)

| # | Responsibility (`Directive §5`) | Concrete Module Path | Key Contract / Invariant |
|---|---|---|---|
| 1 | Application shell & project management | `backend/app/api/routes/projects.py`, `frontend/src/components/ProjectDashboard.tsx` | Organisation-scoped projects, BCP 47 locales, linked TMs/termbases. |
| 2 | Document ingestion & format detection | `backend/app/security/{archive_guard,pdf_guard}.py`, `backend/app/filters/detector.py`, `backend/app/filters/registry.py` | Quarantine stream, SHA-256, magic-byte + OPC/UTF-8/`%PDF-`/IDML-mimetype signature check across `.docx`, `.xlsx`, `.pptx`, `.html`/`.htm`, `.xml`, `.md`/`.markdown`, `.json`, `.pdf`, `.idml`, `.xlf`/`.xliff`, and `.yml`/`.yaml`; macro/OLE2/archive-bomb/XXE/Flate-bomb/PDF-limit guard. |
| 3 | Document parsing & structural representation | `backend/app/filters/{docx,xlsx,pptx,html,xml,markdown,json_filter,pdf,idml,xliff,yaml_filter}/parser.py`, `backend/app/filters/base.py`, `ocr_worker/` | Immutable `SourceFileVersion` → `DocumentModel` → ordered `DocumentNode` tree (+ `PdfDocumentPage` provenance in `pdf_top_left_pt` coordinates across Tier 1 Native, Tier 2 Isolated Tesseract OCR, and Tier 3 Hybrid extraction). |
| 4 | Segmentation & stable segment identity | `backend/app/segmentation/srx_segmenter.py`, `backend/app/domain/identifiers.py` | Versioned SRX rules (`srx-default-v1`) + single-unit mode for attributes/keys + deterministic `natural_key` SHA-256 identity. |
| 5 | Translation workspace & editor state | `frontend/src/components/CatEditorView.tsx`, `RightDock.tsx`, `DocumentPreviewView.tsx` | Virtualized rows, atomic tag chips, honest save state machine, 3-way conflict modal, AST tracked changes, RTL support, format-aware preview & export. |
| 6 | Translation persistence & revision control | `backend/app/services/segment_service.py`, `backend/app/db/models.py` | Immutable source; append-only `SegmentRevision` with `based_on_revision_no` + `idempotency_key`. |
| 7 | Inline tags, placeholders & formatting preservation | `backend/app/domain/tags.py`, `backend/app/filters/base.py`, `backend/app/filters/docx/run_mapper.py` | Paired/standalone/placeholder tags (`<gN>`, `<xN/>`, `<phN/>`) carrying native OOXML/HTML/XML/Markdown/JSON blueprints and protected placeholders (`{{var}}`, `%1$s`, `{0}`). |
| 8 | Translation memory & terminology | `backend/app/services/tm_service.py`, `backend/app/services/term_service.py`, `backend/app/interchange/` | Multi-TM/TB cascade, FTS5/trigram candidate recall + token/number/tag reranker; concept-oriented termbase + TBX/TMX. |
| 9 | QA & validation | `backend/app/qa/engine.py` | Pure rule functions (`error` vs `warning`), audited warning overrides, hard confirm/export tag & placeholder gates across every implemented format (18 families / 25 formats — see `docs/format-ecosystem-consolidation-audit.md`). |
| 10 | Document reconstruction & export | `backend/app/filters/{docx,xlsx,pptx,html,xml,markdown,json_filter,pdf,idml,xliff,yaml_filter}/exporter.py`, `backend/app/filters/opc_validator.py` | Zero-change byte-identical output for native formats; de-aliased `sharedStrings.xml`; untouched slide/sheet/code-block byte preservation; 7-layer OPC & DOM/JSON/Markdown validation; plus Reflowed Translated-DOCX (`pdf_translated_docx`) export for immutable PDF sources (`docs/phase4-pdf-extraction-and-ocr.md`). |
| 11 | Project progress, audit history & diagnostics | `backend/app/services/audit_service.py`, `backend/app/services/job_service.py` | Stage-tracked `ProcessingJob` records + append-only `AuditEvent` log + health diagnostics endpoint. |
| 12 | Authentication & authorization boundaries | `backend/app/security/auth.py` | Server-side `ActorContext` (`user_id`, `organisation_id`, `role`: `admin`, `pm`, `translator`, `reviewer`); standalone local actor header/session with clean OIDC/Supabase JWTverifier seam for Stage H. |
| 13 | Automated & integration testing | `backend/tests/{unit,integration,security,concurrency,fidelity,performance,e2e}/`, `frontend/src/__tests__/` | Multi-layer deterministic pytest + Vitest real-HTTP full-stack test suites. |

### 2.1 Format ecosystem — one lifecycle, 18 specialist families, 25 formats

Post-v1 added eleven specialist format workflows on top of the original seven native ones. They
share one lifecycle and one persistence contract, and each keeps its own grammar:

`detect (structure, never extension)` → `security/quarantine` → `native parse into the IDR` →
`stable node/segment identity` → `placeholder + inline-tag protection` → `editing/revisions` →
`TM + terminology` → `QA/review` → `deterministic reconstruction` → `post-export verification` →
`delivery packaging/audit`.

| Layer | Single implementation | Per-family variation |
|---|---|---|
| Dispatch | `filters/detector.py`, `filters/registry.py` | detection rules, accepted dialects |
| IDR contract | `filters/base.py` (`natural_key`, 101 % `context_hash`, `tag_signature`, `<phN/>` protection, `finalize_parsed_document`) | grammar, identity scheme, placeholder syntax |
| Ingest | `services/document_service.py` | extraction stats/warnings |
| Editing | `services/segment_service.py` | status vocabulary → six platform statuses |
| TM / QA / review | `services/{tm_service,term_service,review_service}.py`, `qa/engine.py` | — |
| Export | `services/document_service.export_document_native` → `filters/registry.reconstruct_document_package` | skeleton-preserving rewrite strategy + verification strategy |
| Delivery | `services/delivery_service.py` | `file_format` / `ck_deliveries_format` value |

Two invariants hold for every format and are enforced centrally rather than per filter:

1. **No false fidelity claims.** Only formats with page geometry may report a visual tier; the
   backend and sidecar capability matrices agree on all behavioural fields, and unknown formats
   resolve to tier-1 structural preview with `supported: false`.
2. **No wrong-language delivery.** Every bilingual format (`xliff`, `xliff2`, `xliff21`, `xliff22`,
   `sdlxliff`, `mqxliff`, `mxliff`, `txlf`, `po`, `pot`) declares its target language *inside the
   file*, and the receiving CAT tool trusts that declaration. Export therefore refuses to write
   translations into a skeleton that declares anything other than the authoritative
   project/version target locale
   (`filters/base.assert_export_target_language_matches`, typed `*_TARGET_LANGUAGE_MISMATCH`
   codes, enforced on the zero-change path too). Missing declarations are never invented.

Full matrix, evidence, defect register and known limitations:
[`docs/format-ecosystem-consolidation-audit.md`](format-ecosystem-consolidation-audit.md).

### 2.2 Delivery evidence — one projection, three surfaces

The exporters' verification results are persisted per export in
`export_deliveries.validation_json` (per-family vocabulary: flags, counters, conditional checks and
plain export properties are mixed together). Phase 14 adds exactly one reader,
`domain/delivery_evidence.py`, and no second validation engine:

`export_deliveries.validation_json` → **projection** (allowlisted fields → 18 checks × 8 categories,
five-state outcomes) → {`manifest.documents[].validation_evidence` + `evidence_summary` (schema 1.1),
`GET /api/v1/handover/deliveries/{id}/evidence`, client handover evidence panel}.

Invariants:

1. **Absence is never success.** A field the exporter did not record yields `unavailable`, not
   `passed`; a check that cannot apply to the format yields `skipped` with a reason. Neither can lift
   a document or a package to `passed`.
2. **One reader, one truth.** The manifest, the API and the UI all render the same projection of the
   same persisted row, so a client cannot be told something the database does not say. Evidence is
   read at request time and never recomputed from current document state.
3. **Allowlist, not pass-through.** Only named fields are read, through type-checked sanitizers; no
   segment text, part path, internal identifier, free-form note or raw report member can be exposed.
4. **Additive compatibility.** Manifest 1.1 only adds members; stored 1.0 manifests are served
   verbatim and still gain live evidence through the read path.

Design, provenance rules, field-semantics table and limitations:
[`docs/phase14-delivery-evidence-and-handover.md`](phase14-delivery-evidence-and-handover.md).

---

## 3. Data Model & Persistence Design (`Directive §9`, `Report §28`)

### 3.1 Core Relational Entities (`backend/app/db/models.py`)

1. **`organisations`** (`id`, `slug`, `name`, `created_at`) — Tenant isolation root (`Report §28.1`).
2. **`users`** (`id`, `organisation_id`, `email`, `display_name`, `role`, `created_at`) — Actor identity for revisions, leases, overrides, and audit logs.
3. **`projects`** (`id`, `organisation_id`, `name`, `description`, `source_locale`, `target_locale`, `status`, `segmentation_profile_version`, `primary_tm_id`, `primary_termbase_id`, `created_by`, `created_at`, `updated_at`).
4. **`artifacts`** (`id`, `organisation_id`, `project_id`, `kind` [`source`, `skeleton`, `preview`, `export`, `xliff_export`, `report`, `tm_import`, `term_import`], `storage_Path`, `original_filename`, `sha256`, `size_bytes`, `media_type`, `lifecycle_state`, `created_at`) — Every file on disk is registered with its SHA-256 hash and verified on read (`Report §21.2`).
5. **`source_file_versions`** (`id`, `organisation_id`, `project_id`, `source_artifact_id`, `version_number`, `original_name`, `detected_format`, `filter_id`, `filter_version`, `extraction_options_json`, `segmentation_profile_version`, `source_locale`, `target_locale`, `state` [`uploaded`, `parsing`, `ready`, `failed`, `superseded`], `created_at`).
6. **`document_models`** (`id`, `source_file_version_id` [UNIQUE], `skeleton_artifact_id`, `format`, `part_inventory_json`, `warnings_json`, `stats_json`, `created_at`).
7. **`document_nodes`** (`id`, `document_id`, `parent_id`, `node_type` [`part`, `table`, `table_row`, `table_cell`, `paragraph`, `footnote`, `endnote`, `comment`, `textbox`], `story_kind`, `part_name`, `locator_json`, `order_index`, `translatable`, UNIQUE `(document_id, order_index)`).
8. **`segments`** (`id`, `organisation_id`, `project_id`, `document_id`, `node_id`, `natural_key`, `ordinal`, `ordinal_in_node`, `source_text`, `source_plain`, `source_norm`, `source_hash`, `context_hash`, `tag_signature`, `word_count`, `char_count`, `status` [`untranslated`, `draft`, `translated`, `confirmed`, `reviewed`, `locked`], `current_revision_no`, `current_target_text`, `current_target_plain`, `has_blocking_qa`, `qa_warning_count`, `lease_user_id`, `lease_expires_at`, `updated_at`, UNIQUE `(document_id, natural_key)`, UNIQUE `(document_id, ordinal)`).
9. **`inline_tags`** (`id`, `segment_id`, `tag_code` [`g1`, `x1`, `ph1`], `kind` [`open`, `close`, `standalone`, `placeholder`, `structure`], `pair_code`, `sequence_no`, `display_label`, `native_ref_json`, `protected_text`, UNIQUE `(segment_id, sequence_no)`).
10. **`segment_revisions`** (`id`, `segment_id`, `revision_no`, `based_on_revision_no`, `target_text`, `target_plain`, `tag_snapshot_json`, `status`, `origin` [`human`, `tm`, `mt`, `import`, `leverage`, `review_edit`], `author_id`, `idempotency_key`, `comment`, `created_at`, UNIQUE `(segment_id, revision_no)`, UNIQUE `(segment_id, idempotency_key)`).
11. **`qa_findings`** (`id`, `segment_id`, `document_id`, `rule_id`, `severity` [`error`, `warning`, `info`], `scope`, `message`, `details_json`, `overridden`, `override_reason`, `overridden_by`, `overridden_at`, `revision_no`, `created_at`).
12. **`translation_memories`** & **`tm_entries`** (`id`, `tm_id`, `organisation_id`, `source_locale`, `target_locale`, `source_text`, `target_text`, `source_plain`, `target_plain`, `source_norm`, `source_hash`, `context_hash`, `tag_signature`, `status`, `origin`, `provenance_json`, `usage_count`, `created_at`, `updated_at`) + FTS5 trigram virtual index `tm_entries_fts` on SQLite (and `pg_trgm` GIN migration support for PostgreSQL).
13. **`termbases`**, **`term_concepts`**, & **`terms`** (`id`, `concept_id`, `termbase_id`, `locale`, `term_text`, `term_norm`, `status` [`preferred`, `admitted`, `forbidden`], `part_of_speech`, `note`, `created_at`).
14. **`processing_jobs`** (`id`, `organisation_id`, `project_id`, `source_file_version_id`, `job_type` [`ingest`, `export_docx`, `export_document`, `export_xlsx`, `export_pptx`, `export_html`, `export_xml`, `export_md`, `export_json`, `export_idml`, `export_xliff`, `tm_import`, `term_import`], `state` [`queued`, `running`, `succeeded`, `failed_retryable`, `failed_final`], `current_stage`, `attempt_count`, `idempotency_key`, `input_artifact_id`, `output_artifact_id`, `error_code`, `user_message`, `diagnostics_json`, `started_at`, `completed_at`, `created_at`) — Extended alongside `export_deliveries.ck_deliveries_format` (`docx`, `xlsx`, `pptx`, `html`, `xml`, `md`, `json`, `idml`, `xliff12`) — `idml` added by migration `0017_idml_format`, the rest by `0013_multiformat_document_pipeline` across 42 relational tables (`0001`–`0013`), with fail-closed `downgrade()` refusing to silently relabel post-v1 multi-format records.
15. **`audit_events`** (`id`, `organisation_id`, `project_id`, `actor_id`, `action`, `entity_type`, `entity_id`, `summary`, `metadata_json`, `created_at`).

### 3.2 Stable Segment Identity Behavior (`Directive §7`, `Report §28.1`)

Each segment's `natural_key` is computed deterministically:
```text
natural_key = sha256(
  f"{part_name}|{structural_node_locator}|{ordinal_in_node}|{segmentation_profile_version}"
)
```
Where `structural_node_locator` encodes stable structural hierarchy (e.g., `body/tbl[0]/tr[2]/tc[1]/p[0]` or `footnotes/footnote[@w:id='2']/p[0]`, plus Word `w14:paraId` recorded in metadata when present).
- **On reload / server restart:** `segment.id` and `natural_key` are completely unchanged.
- **On document re-upload / modified version:** A new `SourceFileVersion` is created. Leverage alignment matches segments first by `(natural_key, source_hash)` (101% exact structural + text carry-over), second by `(context_hash, source_hash)` (101% context carry-over when a paragraph shifted down due to an inserted paragraph above it!), and third by `source_hash` (100% exact text carry-over), marking modified sentences for translator review rather than misaligning translations onto wrong paragraphs!

---

## 4. DOCX Extraction, Inline Tag Blueprint, and Reconstruction Pipeline (`Report §9.5`)

### 4.1 Representation of Source vs Target Tags
In internal storage and API payloads, tags use canonical XML-safe markers inside `source_text` and `target_text`:
- Paired formatting / hyperlink spans: `<g1>30 days</g1>` (`InlineTag` pair: `g1` `open` + `g1` `close`, carrying the exact serialized `<w:rPr>` XML and optional `hyperlink` `{r_id, anchor, tooltip}` metadata).
- Standalone inline objects: `<x2/>` (`w:br`, `w:tab`, `w:footnoteReference`, `w:endnoteReference`, `w:drawing`, carrying the exact serialized XML of that non-text OOXML child).
- Protected inline placeholders: `<ph3/>` (wrapping `{variable}`, `%s`, `%1$s`, `{{token}}` with `protected_text` stored in `InlineTag` so placeholders cannot be misspelled).
- Boundary/orphan tags: if sentence segmentation splits a paragraph inside an active formatting span, each resulting segment receives balanced segment-local paired tags `<g1>...</g1>` referencing the underlying run's `<w:rPr>` blueprint so every segment remains independently validatable and reconstructible at paragraph assembly time! (Wait—think how clean and bug-free that design is: when a paragraph's segments are reassembled during export, consecutive runs with identical `<w:rPr>` and hyperlink context can either stay separate valid `<w:r>` elements or coalesce cleanly, completely eliminating dangling XML tags!)

### 4.2 Paragraph-Level Reassembly & Run Reconstruction on Export
During export (`backend/app/filters/docx/exporter.py`):
1. All segments belonging to a `DocumentNode` (`<w:p>`) are ordered by `ordinal_in_node` and joined with their preserved inter-segment whitespace separator (stored in `node.locator_json["inter_segment_Glue"]` so original spacing between sentences in multi-sentence paragraphs is 100% preserved even on a no-op round trip!).
2. Non-translatable structural children of `<w:p>` (`<w:pPr>`, `<w:bookmarkStart>`, `<w:bookmarkEnd>`, `<w:commentRangeStart>`, `<w:commentRangeEnd>`, complex field runs `<w:fldChar>` / `<w:instrText>`) are anchored in the paragraph blueprint (`node.locator_json["paragraph_blueprint"]`).
3. **No-op / Unedited Segment Optimization:** If a paragraph has zero translated segments (or is exported in source-verification mode), or when target tokens match the exact source span slots, direct `<w:t>` replacement preserves the original XML structure.
4. **Translated / Reordered Tag Reconstruction:** Target segment text is parsed into an AST of text chunks and validated `InlineTag` nodes (`gN`, `xN`, `phN`), generating well-formed `<w:r>` and `<w:hyperlink r:id="...">` elements using the stored `<w:rPr>` XML blueprints, setting `xml:space="preserve"` whenever text starts/ends with whitespace or contains multiple spaces, and preserving anchored bookmarks/comment ranges/fields!

---

## 5. Concurrency, Diagnostics, and Failure Recovery (`Directive §8, §9, §11`)

- **Optimistic Revision Control:** `PUT /api/v1/segments/{segment_id}/target` runs inside a database transaction (`BEGIN IMMEDIATE` on SQLite / row lock `FOR UPDATE` on PostgreSQL):
  1. Checks `idempotency_key` in `segment_revisions`: if already committed for this segment, returns the existing response (`200 OK`).
  2. Compares `request.based_on_revision_no` against `segment.current_revision_no`: if unequal, aborts mutation and returns `409 Conflict` with `{ current_revision_no, current_target_text, base_target_text, attempted_target_text }`.
  3. Runs segment-level QA rules (`tag.*`, `placeholder.*`, `xml.*`, `term.*`, `number.*`, etc.). If `status` requested is `confirmed` or `reviewed` and blocking `error` findings exist without a permitted override, rejects confirmation (`422 Unprocessable Entity` with structured `qa_findings`) while allowing `draft` saves only if configured or returning actionable tag repair diagnostics. (Note: per `Report §30.2 Phase 3` — *"no save path can persist an unpaired critical tag without an error or explicit audited override"* — unpaired/corrupt tag syntax cannot be confirmed, and even drafts flag `has_blocking_qa=True` immediately so export is gated!).
  4. Inserts `SegmentRevision(revision_no = current + 1)`, updates `segments`, updates writable TM when `status in ('confirmed', 'reviewed')` and `has_blocking_qa == False`, writes `AuditEvent`, and commits atomically.
- **Stage-Specific Diagnostics (`Report §8.3`):** Every `ProcessingJob` records `current_stage`, `error_code` (from a typed enum: `ARCHIVE_CORRUPT_ZIP`, `ARCHIVE_BOMB_LIMIT_EXCEEDED`, `ARCHIVE_PATH_TRAVERSAL`, `XML_MALFORMED_OR_XXE`, `DOCX_MISSING_REQUIRED_PART`, `MACRO_FORMAT_DISALLOWED`, `LEGACY_BINARY_DOC_UNSUPPORTED`, `EXPORT_BLOCKED_BY_QA`, `EXPORT_PACKAGE_VALIDATION_FAILED`), user-friendly recovery guidance, and artifact verification hashes.

---

## 6. Isolated Tier-2 Visual Rendering Sidecar (`Report §5.6 & §18.2`, Migration `0014`)

- **Strict Process & Memory Boundary:** Headless LibreOffice never runs inside the FastAPI modular monolith (`backend/`). Instead, `sidecar/` (`tmu-render-sidecar`) executes as an independent non-root (`UID=10001`), read-only, zero-egress container (`docker-compose.sidecar.yml`) reached solely over an internal bridge (`X-TMU-Render-Token`).
- **Job & Artifact Reuse:** `VisualPreviewRender` and `VisualPreviewPage` (`0014_visual_rendering_sidecar`) bind directly to `ProcessingJob` (`job_type='render_preview'`) and `ArtifactStore` (`kind='preview'`), assembling transient source/target candidate packages without mutating `SourceFileVersion` or `ExportDelivery`. See [`docs/phase3-visual-rendering-sidecar.md`](phase3-visual-rendering-sidecar.md).

