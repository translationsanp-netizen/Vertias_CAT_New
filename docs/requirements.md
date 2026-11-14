# Engineering Requirements Specification

## 1. Purpose and Product Boundary

This specification defines the initial standalone release (`v1.0`) of **TMU CAT Platform** (built cleanly in `Vertias_CAT_New`), an independent, production-oriented Computer-Assisted Translation (CAT) platform engineered for the Translation Management Unit (TMU).

- **Independence Boundary:** Zero code, schema assumptions, or runtime coupling with legacy VeritasCAT (`Directive §3`).
- **Primary Initial Document Format:** **Microsoft Word OOXML (`.docx`)** end-to-end (upload, security & structure validation, OOXML story/run/tag parsing, SRX-based segmentation, persistent editing, revision control, TM/terminology/QA assistance, deterministic OOXML reconstruction, multi-layer package validation, and verified reader compatibility), accompanied by **TMX 1.4b** (translation memory import/export), **TBX / CSV** (terminology import/export), and **XLIFF 1.2** (bilingual audit/interchange export).
- **Explicit Non-Goals in Standalone v1:** Direct live mutation of TMU production databases, silent lossy conversion via HTML/ODT intermediaries (`Report §5.6`), unverified claims of identical PDF layout reconstruction (`Report §1.4`, `§10.4`), or unvalidated raw LLM document rewriting (`Report §23.1`, `§30.1`).

---

## 2. Functional Requirements

### 2.1 Project & Workspace Management
- **REQ-01 (Project Lifecycle):** Users shall create, list, inspect, reopen, and archive translation projects with a name, description, organisation scope (`organisation_id`), source BCP 47 locale (e.g., `en-US`, `ps-AF`, `fa-AF`, `prs-AF`, `fr-FR`, `ar-SA`), target BCP 47 locale, segmentation profile version, and linked Translation Memory / Termbase resources (`Report §16.1`, `§28.3`).
- **REQ-02 (BCP 47 & Script Directionality):** Locale metadata shall preserve full BCP 47 tags (never collapsing `fa-AF`/`prs` and `ps-AF` into ambiguous display labels, `Report §16.1`) and automatically expose script directionality (`ltr` vs `rtl`) to the workspace and DOCX exporter (`w:bidi` / `w:rtl` policy).
- **REQ-03 (Project Progress & Diagnostics):** Projects and documents shall expose accurate real-time statistics: total segments, word counts, character counts, counts by segment status (`untranslated`, `draft`, `translated`, `confirmed`, `reviewed`), open QA error/warning counts, and processing job diagnostics (`Directive §5.11`, `§8`).

### 2.2 Document Ingestion, Validation, and Parsing
- **REQ-04 (Upload Validation & Threat Controls):** Uploaded files shall be streamed to quarantined artifact storage, hashed with SHA-256, and validated for file size, magic bytes, extension agreement, ZIP archive safety (entry count, expanded byte limit, compression ratio, path traversal, symlinks), XML entity safety (no DTD external entities / billion-laughs), and required OPC structure (`[Content_Types].xml`, `_rels/.rels`, `word/document.xml`). Malformed, unsupported, or legacy binary `.doc` / macro-enabled `.docm` files shall be rejected safely with actionable stage-specific diagnostics (`Report §8.1`, `§24.1`; `Directive §6.4`, `§7`).
- **REQ-05 (DOCX Story & Structural Extraction):** The DOCX parser shall inventory all package parts and extract translatable units in deterministic reading order across:
  1. Main document body (`word/document.xml`): headings, paragraphs, lists, tables (including nested tables and merged cells with row/column coordinates), content controls (`w:sdt`), and text boxes (`w:txbxContent` deduplicated against VML fallbacks `mc:Fallback`).
  2. Header stories (`word/header*.xml`) and footer stories (`word/footer*.xml`) linked via `word/_rels/document.xml.rels`.
  3. Footnotes (`word/footnotes.xml`) and endnotes (`word/endnotes.xml`), skipping Word separator/continuation system notes (`w:type="separator"`, `w:type="continuationSeparator"`).
  4. Comments (`word/comments.xml`), configurable via extraction options (enabled by default).
- **REQ-06 (Locale-Aware Segmentation & Stable Identity):** Paragraph/story units shall be segmented using a versioned, locale-aware SRX-compatible segmenter (`segmentation_profile_version`) protecting abbreviations, decimals, dates, URLs/emails, inline placeholders (`{name}`, `%s`, `{{var}}`), and handling Latin, CJK, and Arabic/Pashto/Dari sentence punctuation (`۔`, `؟`, `؛`). Every segment shall receive a deterministic `natural_key` derived from `(source_file_version_id, part_name, node_structural_path, segment_ordinal_in_node, segmentation_profile_version)` (`Report §8.1`, `§15.2`, `§28.1`; `Directive §6.6`, `§7`).
- **REQ-07 (Inline Tag & Formatting Preservation):** Run-level formatting (`bold`, `italic`, `underline`, `strike`, `vertAlign` superscript/subscript, color, highlight, custom font/size, character `rStyle`), hyperlinks (`w:hyperlink` with preserved `r:id` target URL), standalone elements (`w:br`, `w:tab`, `w:footnoteReference`, `w:endnoteReference`, inline drawings/images), and placeholder tokens shall be extracted as structured `InlineTag` entities (`open`, `close`, `standalone`, `placeholder`, `structure`) referencing their exact native OOXML run/element blueprint (`Report §9.2–9.3`, `§13.2`). Field instruction runs (`w:instrText`, e.g., `PAGE`, `NUMPAGES`, `TOC`, `DATE`, `REF`) shall be strictly protected from translation while preserving field structure (`Report §5.1`, `§9.2`).
- **REQ-08 (Reprocessing & Version Isolation):** Re-uploading or reprocessing a document with new extraction or segmentation options shall create a new immutable `SourceFileVersion` and `DocumentModel` (never overwriting prior history in place) and support pre-leveraging unchanged segments by `natural_key` / `source_hash` (`Report §15.3`, `§28.1`; `Directive §7`).

### 2.3 Translation Editor & Persistence
- **REQ-09 (Bilingual Workspace & Virtualization):** The browser workspace shall render clearly separated Source and Target columns with stable segment numbers, structural breadcrumbs, status badges, word/character counts, RTL/LTR script rendering, and row virtualization (`@tanstack/react-virtual`) so projects with thousands of segments remain responsive (`Report §17.1–17.3`; `Directive §8`).
- **REQ-10 (Keyboard-First Editing & Tag Ergonomics):** Translators shall navigate and translate via keyboard shortcuts (`ArrowUp`/`ArrowDown` or `Alt+Up`/`Alt+Down` between segments, `Ctrl+Enter` confirm & move to next untranslated, `Ctrl+S` save draft, `Ctrl+Shift+S` copy source to target, `Alt+1..9` or `Ctrl+Shift+T` insert missing source tag chip, `Alt+M` apply top TM suggestion) as well as clickable atomic tag chips (`Directive §6.9`, `§8`).
- **REQ-11 (Honest Persistence & Autosave):** Target edits shall support both explicit save/confirm and debounced autosave. Each segment shall display explicit state (`Saved`, `Unsaved`, `Saving…`, `Conflict`, `Save Failed`). A segment shall **never** be marked `Saved` until the database commit succeeds and returns the persisted `revision_no` (`Directive §8`). All saved translations and statuses shall survive page refreshes, navigation, network interruptions (preserving unsaved local drafts with retry), and full backend restarts (`Directive §6.10–11`, `§8`).
- **REQ-12 (Optimistic Concurrency & Conflict Resolution):** Every segment mutation shall submit `based_on_revision_no` and an `idempotency_key`. Stale writes where `based_on_revision_no != current_revision_no` shall fail with HTTP `409 Conflict` returning `{ base_revision, current_revision, attempted_target }`, enabling a 3-way conflict UI in the editor without silent overwrites (`Report §20.2`; `Directive §8`, `§9`). Retrying an identical `idempotency_key` shall return the already committed revision idempotently.
- **REQ-13 (Inline Tag & Segment Validation):** Validation errors and warnings shall be attached directly to the affected segment, surfaced inline in the editor, and filterable across the document (`Directive §6.12`, `§8`).
- **REQ-14 (Search, Filtering, and Structural Preview):** Users shall filter segments by source/target substring, segment status, QA issue presence, and document part/story, and view a synchronized **Tier-1 Structural HTML Preview** explicitly labeled with its fidelity tier (`Report §18.1`; `Directive §8`).

### 2.4 Document Reconstruction & Export
- **REQ-15 (Deterministic OOXML Reconstruction):** Exporting a document shall freeze a consistent translation snapshot, verify the immutable original `.docx` artifact's SHA-256 checksum, leave all untouched ZIP entries byte-for-byte identical, and reinsert translated text into targeted XML parts:
  - Using **direct run text replacement** (`xml:space="preserve"` enforced) when target inline tags match the source tag sequence.
  - Using **deterministic run reconstruction** from stored `native_ref` `<w:rPr>` / `<w:hyperlink>` / standalone XML blueprints when translators reorder or adjust formatting tags (`Report §9.2`, `§9.5`, `§29.11`).
  - Applying RTL paragraph/run metadata (`w:bidi` / `w:rtl`) cleanly when exporting to RTL target locales (`ps`, `fa`, `prs`, `ar`, `ur`, `he`) where appropriate without destroying paragraph styles.
  - Never silently deleting translator text or stripping invalid tags to force an export (`Directive §7`).
- **REQ-16 (Export Gate & Override Governance):** Blocking QA errors (such as missing/extra/malformed inline tags, broken tag nesting, or illegal XML characters) shall prevent export unless corrected, while configurable policy/warning issues require either resolution or an explicit, audited user override with recorded reason (`Report §19.1`; `Directive §7`, `§10`).
- **REQ-17 (Post-Export Package & Reader Verification):** Before an export artifact is marked `READY` for download, the system shall validate: (1) ZIP archive integrity (`testzip`), (2) XML well-formedness of every `.xml` and `.rels` entry, (3) OPC relationship resolution (`r:id` targets exist or are `TargetMode="External"`), (4) `[Content_Types].xml` coverage, (5) byte-for-byte identity of non-whitelisted parts, and (6) non-empty expected target text presence (`Report §22.2`, `§29.12`, `Appendix A`).
- **REQ-18 (Failure Safety):** Failed ingestion or export jobs shall roll back partial DB changes, preserve prior valid translations, record structured stage/error diagnostics, and leave the project in a clean recoverable state (`Directive §6.16`, `§11`).

### 2.5 Data Integrity, TM, Terminology, and QA
- **REQ-19 (Relational Integrity):** Foreign keys, unique keys (`(document_id, natural_key)`, `(segment_id, revision_no)`, `(segment_id, idempotency_key)`, `(organisation_id, bucket, object_key)`), and check constraints shall be enforced at the database layer (`Report §28.3`; `Directive §9`).
- **REQ-20 (Separation of Source & Mutable State):** Source artifacts, `SourceFileVersion`, `DocumentModel`, `DocumentNode`, `Segment` source columns, and `InlineTag` definitions shall remain immutable after ingestion; translator edits shall be recorded as new `SegmentRevision` rows updating `segments.current_revision_id` and `segments.status` (`Directive §9`).
- **REQ-21 (Audit Trail):** Project creation, file upload, ingestion completion/failure, segment confirmation, QA override, TM/termbase import, and export generation shall write structured `AuditEvent` records (`Report §20.3`).
- **REQ-22 (Versioned Segmentation Profiles):** Segmentation rule versions (`srx-default-v1`) shall be persisted with each `SourceFileVersion` and tested on English, European, CJK, and Arabic/Dari/Pashto punctuation and abbreviations (`Report §15.2–15.3`).
- **REQ-23 (Translation Memory Engine):** Confirming a segment shall update the project's writable TM (with provenance). TM lookup shall return ranked matches distinguishing `101%` Context Match, `100%` Exact Match, Exact-with-Tag-Mismatch, and calibrated Fuzzy Matches (`50%–99%`) using indexed trigram candidate retrieval + token-Levenshtein reranking + number/tag penalties + human-readable match explanations (`Report §14.1–14.4`).
- **REQ-24 (Concordance Search):** Translators shall search TM source and target entries for arbitrary phrases (`Report §14.5`).
- **REQ-25 (TMX 1.4b Import/Export):** Users shall import and export TMX 1.4b files with explicit duplicate/conflict detection and structured import reports (`inserted`, `exact_duplicates_skipped`, `conflicts_detected`, `policy_applied`) (`Report §14.5`, `§16.2`, `Appendix A`).
- **REQ-26 (Concept-Oriented Terminology & TBX/CSV):** Users shall manage termbases (`concept → language → term` with `preferred`, `admitted`, `forbidden` statuses), import TBX / CSV glossaries, automatically recognize source terms in segments (including Arabic/Persian/Pashto script normalization `ك/ک`, `ي/ی`, ZWNJ), and validate preferred/forbidden target terms (`Report §19.2`, `Appendix A`).
- **REQ-27 (Comprehensive QA Engine):** The QA engine shall evaluate:
  1. `tag.missing`, `tag.extra`, `tag.order_or_nesting`, `tag.orphan_mismatch` (`error`)
  2. `placeholder.mismatch` (`{var}`, `%s`, `{{key}}`) (`error`)
  3. `xml.illegal_char` (XML 1.0 control chars) (`error`)
  4. `term.forbidden` (`error`) and `term.missing_preferred` (`warning`)
  5. `target.empty` (`error` on confirm/export) and `target.identical_to_source` (`warning`)
  6. `number.mismatch` (`warning`)
  7. `whitespace.leading_trailing_or_double` and `punctuation.terminal_mismatch` (`warning`)
  8. `consistency.inconsistent_target` across identical sources in document/project (`warning`)

### 2.6 Security & Operational Diagnostics
- **REQ-28 (Configurable Processing Limits):** Upload size, ZIP entry count, max uncompressed size, max compression ratio, and XML depth/entity limits shall be enforced and configurable via environment settings (`Directive §11`).
- **REQ-29 (Structured Diagnostics & Redaction):** Every processing stage (`upload`, `quarantine_hash`, `archive_check`, `format_detect`, `xml_parse`, `segment_extract`, `persist`, `reconstruct`, `package_validate`) shall emit structured status/error codes without leaking raw confidential document bodies in error logs (`Directive §11`).

---

## 3. Initial Format & Feature Compatibility Matrix (`Directive §6 & §7`)

### 3.1 File Format Matrix (Current Implemented Baseline — Migration `0013`)

| Format | Extension / Signature | Support Status | Scope & Fidelity Guarantee |
|---|---|---|---|
| **Word OOXML Document** | `.docx` (ZIP + `word/document.xml`) | **Full End-to-End** | Ingest, segment, inline tag preservation, edit, TM/Term/QA, reconstruct, 7-layer OPC validate, export. Untouched package parts preserved byte-for-byte. |
| **Excel OOXML Workbook** | `.xlsx` (ZIP + `xl/workbook.xml`) | **Full End-to-End** | Visible sheets in workbook tab order; de-aliased `sharedStrings.xml` + rich-text runs + inline strings + comments; strict `<f>` formula & numeric preservation; RTL `<sheetView rightToLeft="1">`; 7-layer OPC validation. |
| **PowerPoint OOXML Presentation** | `.pptx` (ZIP + `ppt/presentation.xml`) | **Full End-to-End** | `<p:sldIdLst>` slide presentation order; coalesced shattered proofing runs; DrawingML tables (`a:tbl`), group shapes, & speaker notes; RTL `<a:pPr rtl="1">`; untouched slides/masters/themes/media byte-identical. |
| **HTML5 / XHTML Document & Fragment** | `.html`, `.htm` (UTF-8 HTML/XHTML) | **Full End-to-End** | Full documents & fragments; `<script>`, `<style>`, `translate="no"`, & `.notranslate` excluded and preserved verbatim; inline tag blueprints + translatable attributes (`alt`, `title`, `placeholder`, `aria-label`, `<meta content>`); RTL `lang`/`dir="rtl"`. |
| **Generic & Localization XML** | `.xml` (UTF-8 XML 1.0) | **Full End-to-End** | Namespaced prose & mixed-content elements; W3C ITS `its:translate="no"` & Android `translatable="false"` honored; translatable attributes; hardened `lxml` reconstruction & well-formedness verification. |
| **CommonMark / GFM Markdown** | `.md`, `.markdown` (UTF-8 Markdown) | **Full End-to-End** | Exact line-offset replacement preserving fenced code blocks & non-prose YAML keys byte-for-byte; YAML frontmatter prose keys, ATX headings, lists/task-lists, blockquotes, GFM pipe tables (`\|` escaped), links/images, & protected inline code spans. |
| **Structured Localization JSON** | `.json` (UTF-8 / UTF-8 BOM JSON) | **Full End-to-End** | RFC 6901 JSON Pointer extraction across nested JSON, i18next, Flutter ARB (`@meta` preserved, `@@locale` updated), & Chrome WebExtension `{message, description}`; preserves key order, primitive types, indentation, & BOM. |
| **Translation Memory eXchange** | `.tmx` (TMX 1.4b XML) | **Full Interchange** | Import into TM (with duplicate/conflict governance report) and export from TM. |
| **TermBase eXchange / Glossary CSV** | `.tbx` (ISO 30042 XML), `.csv` | **Full Interchange** | Concept-oriented import/export preserving `preferred`/`admitted`/`forbidden` term statuses. |
| **XLIFF Bilingual Interchange** | `.xliff` / `.xlf` (OASIS XLIFF 1.2) | **Full End-to-End (Import + Export)** | Import: hardened XML detection, deterministic unit identity, inline codes (`g`/`bpt`/`ept`/`bx`/`ex`/`it`/`et`/`ph`/`x`/`mrk`), protected `translate="no"` units, target carry-over with `origin="import"`; Export: byte-identical zero-change + validated skeleton rewrite (`docs/xliff-interchange-workflow.md`). Vendor dialects (SDLXLIFF/MXLIFF/MQXLIFF/TXLF) and XLIFF 2.x rejected with re-export hints. |
| **YAML Localization (Vue i18n / Rails)** | `.yml`, `.yaml` (UTF-8 YAML) | **Full End-to-End** | Profile-aware import (Rails locale roots, Vue dictionaries), locale+key-path identity, `{name}`/`%{name}`/ICU/plural protection, safe round-trip parsing (duplicate keys, alias caps, tag whitelist), byte-identical comment-preserving no-op export + skeleton-verified translated export (`docs/yaml-localization-workflow.md`). Known non-localization signatures (Kubernetes/Compose/GitHub Actions) rejected with safe diagnostics. |
| **Macro-Enabled Office Packages** | `.docm`, `.xlsm`, `.pptm`, `.dotm`, `.xltm`, `.potm` / `vbaProject.bin` | **Explicitly Rejected (Safe Diagnostic)** | Rejected by security policy (`MACRO_FORMAT_DISALLOWED`) on both extension and internal ZIP inspection so macros are never ingested or redistributed (`Report §24.1`). |
| **Legacy Binary Office** | `.doc`, `.xls`, `.ppt` (OLE2 `D0 CF 11 E0`) | **Explicitly Rejected (Safe Diagnostic)** | Rejected with `LEGACY_BINARY_DOC_UNSUPPORTED` advising conversion to `.docx`/`.xlsx`/`.pptx` prior to upload. |
| **PDF / IDML** | `.pdf`, `.idml` | **Post-v1: PDF in Phase 4, IDML in the specialist format track (IMPLEMENTED)** | IDML ingests/exports via `backend/app/filters/idml/` with structural round-trip validation; legacy binary Office formats remain rejected with `UNSUPPORTED_FORMAT_V1`. |

### 3.2 DOCX Internal Feature Compatibility Matrix (`Report §9.1–9.4`)

| DOCX Feature | v1.0 Status | Preservation & Behaviour Specification | Tested in Corpus? |
|---|---|---|---|
| Body paragraphs & headings (`w:p`, `w:pStyle`) | **Supported** | `<w:pPr>` preserved intact; text segmented; styles untouched. | Yes |
| Multi-run formatting (`bold`, `italic`, `underline`, `strike`, `color`, `highlight`, `sz`, `rFonts`, `vertAlign`, `rStyle`) | **Supported** | Represented as paired `<gN>...</gN>` tags mapped to exact `<w:rPr>` XML blueprints; restored via direct replacement or deterministic run reconstruction. | Yes |
| Whitespace preservation (`xml:space="preserve"`) | **Supported** | Automatically set whenever leading/trailing spaces exist on reconstructed `<w:t>` nodes. | Yes |
| Hyperlinks (`w:hyperlink` + `r:id`) | **Supported** | Display text translatable inside paired hyperlink tag; target URL in `document.xml.rels` preserved untouched. | Yes |
| Tables, nested tables, merged cells (`w:tbl`, `w:gridSpan`, `w:vMerge`) | **Supported** | Table grid, borders, shading, and cell properties untouched; cell paragraphs extracted with `(tbl, row, cell)` locators. | Yes |
| Lists & numbering (`w:numPr`, `word/numbering.xml`) | **Supported** | `numbering.xml` preserved byte-identical; `<w:pPr><w:numPr>` preserved on list items. | Yes |
| Headers & footers (`word/header*.xml`, `word/footer*.xml`) | **Supported** | Extracted as distinct stories; page number fields inside headers/footers protected. | Yes |
| Footnotes & endnotes (`word/footnotes.xml`, `word/endnotes.xml`) | **Supported** | Reference marker in body represented as standalone `<xN/>` tag preserving `w:id`; note body extracted as separate story segments. | Yes |
| Comments (`word/comments.xml` + range anchors) | **Supported** | Comment range start/end/reference anchors preserved in body; comment text translatable when `translate_comments=true`. | Yes |
| Fields (`w:fldSimple`, complex `w:fldChar` + `w:instrText`) | **Supported (Protected)** | `<w:instrText>` (e.g., `PAGE`, `TOC`, `DATE`, `REF`) strictly excluded from translation and preserved intact; visible static text outside instruction runs preserved/handled safely. | Yes |
| Line breaks & tabs (`w:br`, `w:tab`) | **Supported** | Represented as standalone `<xN/>` tags and reconstructed as exact `<w:br/>` / `<w:tab/>` elements. | Yes |
| Inline images & media (`w:drawing`, `word/media/*`) | **Supported** | Binary `word/media/*` preserved byte-identical; inline drawing anchors protected as standalone `<xN/>` tags; `docPr/@descr` alt-text optionally extractable or preserved. | Yes |
| Text boxes (`w:txbxContent`) | **Supported (Bounded)** | Modern `wps:txbx/w:txbxContent` extracted; duplicate `mc:Fallback` VML copy skipped or synchronized so text is not translated twice, with diagnostic note if fallback exists. | Yes |
| Unicode, non-Latin, CJK, and RTL (`ps-AF`, `fa-AF`, `ar`, `zh`, `ja`, emoji) | **Supported** | Full UTF-8 XML round-trip, ZWNJ preserved, RTL `w:bidi` paragraph/run support on RTL target locales. | Yes |
| Tracked changes (`w:ins`, `w:del`) | **Bounded (Warn & Policy)** | Detected during package inventory: `<w:del>` deleted text is never extracted as live source; `<w:ins>` text is extracted with a document warning recommending accepting revisions in Word before translation (`Report §9.3`). | Yes |
| Embedded charts / SmartArt / OMML Equations (`word/charts/*`, `word/diagrams/*`, `m:oMath`) | **Preserved Untouched (Warn)** | Preserved byte-for-byte without corruption; parser emits explicit `UNTRANSLATED_EMBEDDED_OBJECT_WARNING` in document diagnostics rather than silently pretending chart/equation internals were translated (`Report §9.3`). | Yes |
| Exact visual pagination count | **Out of Scope by OOXML Design** | Documented limitation (`Report §9.4`, `§31 Q10`): Word computes pagination dynamically from target string length and installed fonts. | Documented |
