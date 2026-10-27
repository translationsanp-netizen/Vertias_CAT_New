# Research Analysis: *The Real-World Engineering of Professional CAT Tools*

## 1. Verification of Primary Source Inspection

- **Document Title:** *The Real-World Engineering of Professional CAT Tools — Evidence-based architecture, document-processing, translation-memory, editor, and platform research for VeritasCAT / TMU*
- **Report Date:** 25 October 2026
- **Archived Workspace Path:** `docs/reference/VeritasCAT_CAT_Engineering_Research_Report.md`
- **SHA-256 Checksum:** `1db2395e2613463b545269f8df9be730ee68c22b758117b9da9599ddc5772b6a`
- **Byte Size / Line Count:** `206,857` bytes / `2,757` lines
- **Coverage Read & Verified:** Complete inspection of all 33 numbered sections (`§1`–`§33`), comparative matrices (`§3.4`, `§5.7`, `§6.1–6.2`, `§7`, `§25.1`, `§26`), proposed schemas and Mermaid architecture diagrams (`§8.1`, `§10.2`, `§21.2`, `§28.1–28.4`), code-level demonstrations (`§29.1–29.15`), phased roadmap (`§30.1–30.3`), mandatory research-question answers (`§31`, Q1–Q28), risk analysis (`§32.1–32.3`), annotated references (`§33`, `[R1]`–`[R22]`), `Appendix A` (Minimum acceptance checklist), and `Appendix B` (Glossary).

---

## 2. Evidence-Grading Discipline Inherited from the Report (`How to read this report`, `§2.1–2.4`)

The report enforces strict epistemic separation across four evidence levels, which this project preserves across all documentation and architectural decisions:

| Evidence Level | Definition in Report | Examples from Report | Engineering Implication |
|---|---|---|---|
| **L1 — Direct implementation evidence** | Inspected source trees, manifests, schemas, build catalogs, and tests. | OmegaT (`[R1]`, commit `3b45d68`), Okapi (`[R2]`, `1.49.0-SNAPSHOT`), MateCat OSS (`[R3]`, commit `af519cb`), `translate-toolkit` (`[R4]`, commit `d7b7b4c`). | Proves real open-source designs, data structures, and dependency choices; license terms govern code reuse (`§7.1`, `§25.1`). |
| **L2 — Official technical evidence** | Official SDK docs, API specs, format guides, and vendor developer portals. | Trados File Type Support Framework / SDLXLIFF (`[R6]–[R8]`), memoQ WCF/Resources APIs (`[R10]–[R11]`), Phrase MXLIFF & public APIs (`[R12]–[R14]`), Smartcat (`[R15]`), Wordfast (`[R16]`), Across OData/XLIFF (`[R17]`), `translate5` README/changelog after summer 2026 source halt (`[R5]`). | Proves external integration contracts and bilingual interchange patterns; does **not** disclose internal proprietary scoring or parser engines (`§2.4`, `§26`). |
| **L3 — Independent technical evidence** | Maintainer mailing lists and credible technical investigations. | OmegaT GitHub disruption & canonical SourceForge git transition (`[R22]`). | Contextualizes operational/supply-chain realities. |
| **L4 — Engineering inference / proposal** | Architecture and implementation proposals derived from L1–L3 evidence and constraints. | Report `§1.7`, `§6.2`, `§8`, `§9.5`, `§12`, `§14.3`, `§17`, `§19`, `§20.2`, `§21`, `§27`, `§28`, `§29`, `§30`. | Evaluated against our actual sandbox/runtime environment and translated into explicit ADRs (`docs/decision-log.md`). |

**Explicitly Unknown Vendor Internals (`§2.4`, `§4`, `§26`, `§32.2`):** Proprietary fuzzy-matching formulas, internal SDLTM/memoQ/Phrase/Smartcat/Wordfast/Across storage schemas, closed native DOCX/PDF filter implementations, and `translate5`'s post-summer-2026 private source architecture are recorded as **unknown** in the report and are never cited as known facts in this project.

---

## 3. Core Technical Synthesis by Domain

### 3.1 Core Nature of a CAT Platform (`§1`, `§3.1`, `§30.1`)
- A professional CAT tool is a **document compiler and decompiler with a linguistic memory system attached** (`§1`), not a bilingual CRUD table or an LLM wrapper (`§30.1`).
- The canonical system requires eight cooperating subsystems (`§3.1`): (1) Identity, tenancy, and workflow; (2) Immutable artifact store; (3) Ingestion and format filters; (4) Persistent document/segment store; (5) Language resources (TM, termbases, MT connectors); (6) Constrained linguistic editor; (7) QA and validation engine; and (8) Export/reconstruction with package validation.
- Modular monolith + isolated worker boundary (`§1.1`, `§1.7`, `§3.3`, `§27.1–27.2`) is strongly preferred over premature microservices because segment revisions, QA state, locks, audit records, and ingestion state transitions share strong transactional invariants (`§3.3`).

### 3.2 Skeleton + Segments + Provenance (`§1.2`, `§5.1–5.4`, `§12`, `§13`)
- All inspectable CAT architectures converge on preserving the native structure separately from editable translations:
  - Okapi (`[R2]`, `§5.2`): `IFilter` → `Event` / `TextUnit` + `ISkeletonWriter` / `IFilterWriter`.
  - OmegaT (`[R1]`, `§5.1`): StAX-level `OpenXmlFilter` (`filters4/xml/openxml`) buffering paragraphs/runs, creating compact tags (`<g0>...</g0>`), and skipping `<w:instrText>`.
  - Trados (`[R7]`, `§4.1`) & Phrase (`[R13]`, `§4.3`) & MateCat (`[R3]`, `§5.3`): native → XLIFF dialect + skeleton/conversion service → reconstructed native target.
- The Internal Document Representation (IDR, `§12.1–12.2`) must separate:
  1. **Immutable source artifact** (`SourceFileVersion` + `Artifact` with SHA-256 verification).
  2. **Structural hierarchy & typed locators** (`DocumentModel` → `DocumentNode` with typed JSON locators such as part name, paragraph path, table coordinates, header/footer/footnote story, run spans).
  3. **Segment representations** (`source_text` with inline tag tokens, `source_plain` without tags, `source_norm` for deterministic matching, `tag_map` / `InlineTag` records with `native_ref` payloads).
  4. **Append-only revisions** (`SegmentRevision` with `revision_no`, `based_on_revision_no`, `idempotency_key`, `origin`, `author_id`).

### 3.3 DOCX / OOXML Engineering (`§1.3`, `§7`, `§9.1–9.5`, `§29.2–29.3`, `§29.11–29.12`)
- A `.docx` is an Open Packaging Conventions (OPC) ZIP archive containing `[Content_Types].xml`, `_rels/.rels`, `word/document.xml`, `word/styles.xml`, `word/numbering.xml`, `word/settings.xml`, `word/header*.xml`, `word/footer*.xml`, `word/footnotes.xml`, `word/endnotes.xml`, `word/comments.xml`, `word/_rels/document.xml.rels`, and `word/media/*` (`§9.1`).
- High-level libraries like `python-docx` expose a simplified object model and are **not** by themselves lossless CAT filters (`§1.3`, `§7`). Direct `zipfile` + `lxml` XML processing (`§1.3`, `§7`, `§9.5`) preserves untouched ZIP entries byte-for-byte and rewrites only targeted XML parts (`word/document.xml`, selected `header*.xml`, `footer*.xml`, `footnotes.xml`, `endnotes.xml`, `comments.xml`).
- Never assign `paragraph.text = translation` (`§29.11`). Preserve `<w:pPr>`, run formatting (`<w:rPr>`), `xml:space="preserve"` (`§9.2`), hyperlink relationships (`w:hyperlink/@r:id`, `§9.2–9.3`), bookmark/comment anchors (`§9.3`), and protect `<w:instrText>` field instructions (`§5.1`, `§9.2–9.3`).
- Use **direct text-node replacement** when source and target tag signatures match, and a **deterministic run-reconstruction policy** (recording a reconstruction note) when translators reorder/omit/adjust inline formatting spans (`§9.2`, `§9.5`, `§29.11`).
- Promise **structural and formatting-metadata fidelity**, not identical pagination (`§9.4`, `§18.1`, `§31 Q10`), because Word/LibreOffice recompute pagination from translated text length and available fonts.

### 3.4 Segmentation, Inline Tags, and Orphan Tags (`§13.2–13.4`, `§15`, `§16`)
- Segmentation rules must be locale-aware (BCP 47 tags with fallback such as `ps-AF` → `ps` → `default`, `fa-AF` / `prs`, `en-US` → `en`, `§15.2`, `§16.1`), protect abbreviations (`Dr.`, `Mr.`, `e.g.`, `i.e.`, `U.S.A.`), decimals/numbers (`3.14`, `1,000.50`), URLs/emails, placeholders (`{amount}`, `%s`, `{{var}}`), and Arabic/Persian/Pashto sentence punctuation (`۔`, `؟`, `؛`, `§15.2`).
- Segmentation rules must be **versioned on the `SourceFileVersion`** (`segmentation_profile_version`, `§15.3`, `§28.1`).
- Inline tags follow a strict taxonomy (`§13.2`): paired (`open`/`close`), `standalone` (`<w:br/>`, `<w:tab/>`, footnote ref, drawing), `placeholder` (`{var}`, `%s`), and `structure` / boundary orphan tags (`§13.4`) when a sentence split occurs inside a formatted run span.
- Tag validation checks counts, allowed IDs, pairing, legal nesting (`<g1><g2></g1></g2>` rejected), placeholder preservation, and paragraph-level orphan consistency (`§13.3–13.4`).

### 3.5 Translation Memory, Terminology, and QA (`§1.5`, `§14`, `§19`, `§29.7–29.10`)
- TM separates **candidate retrieval** from **CAT-aware reranking** (`§1.5`, `§14.3–14.4`):
  - Exact (`100%`) via `source_hash` on conservatively normalized source text + locale pair (`§14.2`, `§29.7`).
  - Context (`101%`) via `context_hash` combining `source_hash` + previous/next segment context + structural path (`§14.2`).
  - Exact text with differing inline tags flagged explicitly (`exact_tag_mismatch` / penalized score with explanation, `§14.2`).
  - Fuzzy (`50%–99%`) via trigram/token candidate retrieval (`recall@N`) followed by token-Levenshtein / character similarity reranking with explicit penalties for number mismatches, tag mismatches, and TM status/penalties, returning human-readable **match explanation fields** (`§14.3`, `§29.8`).
  - TMX 1.4b import/export must produce duplicate/conflict reports rather than silently overwriting conflicting translations (`§14.5`, `§16.2`, `Appendix A`).
- Terminology (`§19.2`) is **concept-oriented** (`termbase → concept → language → term` with `preferred`, `admitted`, `forbidden` statuses), supporting Latin and Arabic/Pashto/Dari scripts (including ZWNJ `\u200c` and Arabic/Persian character variant normalization `ك/ک`, `ي/ی` for matching while preserving canonical display forms, `§19.2`).
- QA (`§19.1`) executes pure rules across severities (`error`, `warning`, `info`) and scopes (`segment`, `document`, `export`), covering missing/extra/malformed inline tags, placeholder mismatches, empty targets, untranslated source copies, number discrepancies, forbidden/missing required terminology, whitespace/punctuation anomalies, inconsistent translations, XML illegal characters, and post-reconstruction package validity (`§19.1`, `Appendix A`).

### 3.6 Translation Editor, Concurrency, Diagnostics, and Security (`§8.3`, `§17`, `§18`, `§20`, `§24`)
- Editor (`§1.6`, `§17.1–17.3`): virtualized segment grid (`@tanstack/react-virtual`), constrained editing with atomic tag chips, keyboard-first workflow, RTL script support, debounced/explicit saves with honest persistence indicators, and Tier-1 structural HTML preview with explicit fidelity-tier labeling (`§18.1`).
- Concurrency (`§20.2`, `§28.4`): soft segment leases + mandatory optimistic revision check (`based_on_revision_no` + `idempotency_key`), returning structured `409 Conflict` payloads (`base`, `current`, `attempted`) — never silent last-writer-wins.
- Diagnostics (`§8.3`, `§24.2`, `Appendix A`): every processing job tracks explicit stages, error codes, artifact verification hashes, and actionable user/operator messages — eliminating opaque failures like `"Skeleton Preview Unavailable"`.
- Threat model (`§24.1`, `§29.1`): enforce upload byte caps, ZIP entry count caps, total uncompressed byte caps, per-entry compression-ratio caps, path traversal (`..`, leading `/`, backslashes) and symlink rejection, hardened XML parsing (`resolve_entities=False`, `no_network=True`, DTD/entity-expansion rejection against XXE & billion-laughs), HTML preview sanitization, and CSV/spreadsheet formula-injection guards.

---

## 4. Classification of Research Recommendations (`Mandatory` / `Conditional` / `Optional` / `Deferred`)

| ID | Research Recommendation & Report Citation | Classification for Standalone v1 | Rationale & Disposition |
|---|---|---|---|
| **RES-01** | Immutable original artifacts with SHA-256 verification before parsing and export (`§1.2`, `§12.2`, `§21.2`, `Appendix A`) | **Mandatory** | Prevents source corruption and enables deterministic export/reprocessing. |
| **RES-02** | Direct ZIP + `lxml` DOCX filter preserving untouched package parts byte-for-byte (`§1.3`, `§7`, `§9.1–9.5`) | **Mandatory** | Primary initial format; guarantees structural/media/style/relationship preservation. |
| **RES-03** | Typed JSON structural locators + stable segment `natural_key` (`§8.1`, `§12.1–12.2`, `§28.1`) | **Mandatory** | Prevents fragile array-index mapping and silent corruption on re-read/reprocess. |
| **RES-04** | Inline tag taxonomy (`open`, `close`, `standalone`, `placeholder`, `structure`/orphan) + native run mapping (`§9.2`, `§13.2–13.4`) | **Mandatory** | Core requirement for formatting, hyperlinks, fields, and round-trip reconstruction. |
| **RES-05** | Direct run text replacement when tag signatures match + deterministic run reconstruction when tags move (`§9.2`, `§9.5`, `§29.11`) | **Mandatory** | Translators legitimately reorder adjectives/bold spans across languages (e.g., EN ↔ FA/PS/FR). |
| **RES-06** | Multi-layer export validator: ZIP integrity, XML well-formedness, `.rels` resolution, `[Content_Types].xml`, byte-identical untouched parts (`§22.1–22.2`, `§29.12`, `Appendix A`) | **Mandatory** | Prevents delivering corrupt DOCX files to end users. |
| **RES-07** | Hardened archive & XML security boundaries: ZIP bomb, ratio, path traversal, symlinks, XXE, billion-laughs (`§8.1`, `§24.1`, `§29.1`) | **Mandatory** | Uploaded documents are untrusted external inputs. |
| **RES-08** | Stage-explicit job state machine & artifact diagnostics (`§8.1`, `§8.3`, `§21.2`, `§24.2`) | **Mandatory** | Eliminates inconsistent partial project states and opaque preview/ingestion errors. |
| **RES-09** | Append-only `segment_revisions` + `based_on_revision_no` optimistic concurrency + `idempotency_key` + soft leases (`§12.1`, `§20.2`, `§28.3`) | **Mandatory** | Prevents lost translator edits on stale tabs, retries, or concurrent review. |
| **RES-10** | Virtualized React + TypeScript segment editor with atomic tag chips, keyboard workflow, RTL support, and honest save states (`§1.6`, `§17.1–17.3`) | **Mandatory** | Required by Directive `§8` and Report `§17`. |
| **RES-11** | Locale-aware, versioned SRX-style sentence segmentation protecting abbreviations, decimals, placeholders, and RTL punctuation (`§15.1–15.3`, `§16.1`) | **Mandatory** | Prevents destructive splits (`Dr.`, `3.14`, `۔`, `؟`) and versions segmentation rules per file. |
| **RES-12** | TM engine with exact (`100%`), context (`101%`), tag-mismatch detection, trigram candidate retrieval, token-Levenshtein + number/tag reranking, explanations, and TMX 1.4b import/export with conflict report (`§14.1–14.5`, `§16.2`, `Appendix A`) | **Mandatory** | Core CAT productivity & governance pillar (`Directive §10`). |
| **RES-13** | Concept-oriented Terminology engine with `preferred`/`admitted`/`forbidden` terms, Arabic/Persian/Pashto variant normalization, TBX/CSV import, and QA integration (`§16.1`, `§19.2`, `Appendix A`) | **Mandatory** | Core CAT consistency & QA pillar (`Directive §10`). |
| **RES-14** | Configurable QA engine (`error` vs `warning`, audited overrides, confirm & export gates) (`§19.1`, `Appendix A`) | **Mandatory** | Protects deliverables while allowing justified linguist overrides on warnings/soft errors. |
| **RES-15** | Tier-1 Structural HTML Preview synchronized with segments and explicitly tier-labeled (`§18.1–18.2`, `§30.2 Phase 6`) | **Mandatory** | Provides safe visual/structural context without falsely promising Word pagination. |
| **RES-16** | PostgreSQL as target enterprise DB (`§21.1`, `§27.2`, `§28.3`) vs standalone SQLite WAL persistence | **Conditional** | Sandbox has SQLite 3.40.1 (with FTS5 trigram) and no local Postgres daemon. Implemented via SQLAlchemy 2.0 + Alembic supporting **both** persistent SQLite (WAL + strict FK) standalone and PostgreSQL (`DATABASE_URL`) for TMU deployment (`ADR-003`). |
| **RES-17** | Bilingual XLIFF 1.2 interchange export of project documents (`§16.1–16.2`) | **Optional (Included)** | Lightweight, standards-compliant audit/interchange companion alongside native DOCX export. |
| **RES-18** | Pluggable MT suggestion contract with tag-token protection (`§23.1–23.2`) | **Optional (Contract Included, External Cloud Calls Deferred)** | Clean provider interface + deterministic local/mockable tag-safe connector contract included; live paid cloud LLM/MT calls excluded per Directive `§14` and sandbox network rules. |
| **RES-19** | LibreOffice Tier-2 rendered PDF/image preview (`§5.6`, `§18.1`, `§27.1`) | **Deferred** | LibreOffice is not installed in the standalone sandbox environment; Tier-1 structural preview + native DOCX export are delivered cleanly. |
| **RES-20** | Okapi Java sidecar (`§5.2`, `§25.1`, `§27.2`) | **Deferred** | No JVM/Maven runtime in sandbox; Python direct `zipfile`+`lxml` filter satisfies full v1 DOCX scope with zero cross-runtime operational overhead. |
| **RES-21** | XLSX, PPTX, IDML, and PDF/OCR tiered pipelines (`§10`, `§11`, `§30.2 Phases 6 & 8`) | **Deferred** | Explicitly deferred per Directive `§6` ("Prioritize one complete, reliable workflow for a clearly defined initial document format—preferably DOCX"). Filter registry is modular so future filters plug into the same IDR contract. |
| **RES-22** | OpenSearch / Elasticsearch / Redis / ActiveMQ external clusters (`§21.1`, `§21.3`, `§27.1`, `§32.1`) | **Deferred** | Report `§3.3`, `§21.3`, and `§32.1` explicitly warn against introducing search/queue sprawl before scale metrics justify it. |

---

## 5. End-to-End Traceability Matrix (Research → Spec → Architecture → Code → Tests)

| Trace ID | Research Source | Requirement ID | Architecture / ADR | Code Module(s) | Verification Test(s) |
|---|---|---|---|---|---|
| **RES-01** | `§1.2`, `§21.2`, `App. A` | `REQ-04`, `REQ-19` | `ADR-003`, `ADR-004` | `backend/app/storage/artifacts.py`, `backend/app/db/models.py` | `tests/integration/test_pipeline_and_persistence.py`, `tests/security/test_archive_and_xml_security.py` |
| **RES-02** | `§1.3`, `§9.1–9.5` | `REQ-05`–`REQ-08`, `REQ-15` | `ADR-002` | `backend/app/filters/docx/parser.py`, `backend/app/filters/docx/exporter.py` | `tests/fidelity/test_docx_roundtrip_corpus.py` |
| **RES-03** | `§8.1`, `§12.1`, `§28.1` | `REQ-06`, `REQ-20` | `ADR-004` | `backend/app/domain/identifiers.py`, `backend/app/db/models.py` | `tests/unit/test_identifiers_and_segmentation.py` |
| **RES-04** | `§9.2`, `§13.2–13.4` | `REQ-07`, `REQ-13` | `ADR-005` | `backend/app/domain/tags.py`, `backend/app/filters/docx/parser.py` | `tests/unit/test_tags_and_qa.py`, `tests/fidelity/test_docx_roundtrip_corpus.py` |
| **RES-05** | `§9.2`, `§9.5`, `§29.11` | `REQ-15`, `REQ-16` | `ADR-002`, `ADR-005` | `backend/app/filters/docx/exporter.py` | `tests/fidelity/test_docx_roundtrip_corpus.py` |
| **RES-06** | `§22.1–22.2`, `§29.12` | `REQ-16`, `REQ-17` | `ADR-002` | `backend/app/filters/docx/validator.py` | `tests/fidelity/test_docx_roundtrip_corpus.py` |
| **RES-07** | `§8.1`, `§24.1`, `§29.1` | `REQ-04`, `REQ-28` | `ADR-002`, `RISK-01` | `backend/app/security/archive_guard.py` | `tests/security/test_archive_and_xml_security.py` |
| **RES-08** | `§8.1`, `§8.3`, `§24.2` | `REQ-18`, `REQ-29` | `ADR-003` | `backend/app/services/job_service.py`, `backend/app/domain/diagnostics.py` | `tests/integration/test_pipeline_and_persistence.py` |
| **RES-09** | `§20.2`, `§28.3–28.4` | `REQ-10`–`REQ-12`, `REQ-21` | `ADR-008` | `backend/app/services/segment_service.py` | `tests/concurrency/test_optimistic_concurrency.py` |
| **RES-10** | `§1.6`, `§17.1–17.3` | `REQ-09`–`REQ-14` | `ADR-007` | `frontend/src/components/EditorWorkspace.tsx`, `SegmentRow.tsx`, `TagChipEditor.tsx` | `frontend/src/__tests__/workspace.e2e.test.tsx`, `tests/performance/test_large_project_scale.py` |
| **RES-11** | `§15.1–15.3`, `§16.1` | `REQ-06`, `REQ-22` | `ADR-004` | `backend/app/segmentation/srx_segmenter.py` | `tests/unit/test_identifiers_and_segmentation.py` |
| **RES-12** | `§14.1–14.5`, `§16.2` | `REQ-23`–`REQ-25` | `ADR-006` | `backend/app/services/tm_service.py`, `backend/app/interchange/tmx.py` | `tests/unit/test_tm_and_terminology.py`, `tests/integration/test_tm_tmx_tbx_workflow.py` |
| **RES-13** | `§16.1`, `§19.2` | `REQ-26` | `ADR-006` | `backend/app/services/term_service.py`, `backend/app/interchange/tbx.py` | `tests/unit/test_tm_and_terminology.py`, `tests/integration/test_tm_tmx_tbx_workflow.py` |
| **RES-14** | `§19.1`, `App. A` | `REQ-13`, `REQ-27` | `ADR-005` | `backend/app/qa/engine.py` | `tests/unit/test_tags_and_qa.py`, `tests/e2e/test_full_cat_lifecycle.py` |
| **RES-15** | `§18.1–18.2` | `REQ-14` | `ADR-007`, `ADR-009` | `backend/app/services/preview_service.py`, `frontend/src/components/PreviewPane.tsx` | `tests/e2e/test_full_cat_lifecycle.py`, `frontend/src/__tests__/workspace.e2e.test.tsx` |
