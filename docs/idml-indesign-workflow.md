# IDML (Adobe InDesign) Specialist Workflow — Post-v1 Format Track

Production-quality CAT filter for **Adobe InDesign Markup (IDML)** packages:
secure package inspection → story/`Content` extraction with deterministic identity →
CAT editor/QA/TM/terminology/MT integration → deterministic in-place reconstruction
→ validated `.idml` export.

**Specification basis (why this milestone):** the original engineering research report
lists IDML explicitly as a Phase 8 deliverable — *"IDML specialist workflow"* under
**Report §30.2 Phase 8 (Advanced formats, AI, and scale)** — defines the intended
pipeline in **§11.4** (*"ingest → translate → export IDML → require InDesign-side
preflight for final layout approval"*), and records IDML as a realistic specialist
format (**§26/§30.2**), deferring only *IDML perfection* (§27.1). `docs/requirements.md`
had scheduled PDF/IDML as deferred post-v1 formats; PDF shipped in Phase 4, leaving
IDML as the next explicitly-specified format capability (Phase 5 delivered the other
Phase 8 item, the MT/LLM gateway).

---

## 1. Architecture

```
Upload (.idml)
  → detector (backend/app/filters/detector.py)
      ZIP magic + generic archive safety (traversal/symlink/ratio/size/nested/macro guards)
      + required `mimetype` (application/vnd.adobe.indesign-idml-package) + `designmap.xml`
      + OOXML cross-format disguise rejection
  → parser (backend/app/filters/idml/parser.py)
      design-map story order (href scan, name-agnostic) → Stories/*.xml in document order
      one CAT node per `Content` element (protected ancestors skipped)
      shared SRX segmentation + placeholder <phN/> protection + natural-key identity
  → existing CAT pipeline (nodes/segments/QA/TM/terminology/MT/translations)
  → exporter (backend/app/filters/idml/exporter.py)
      glue-join segment targets → restore literal placeholders → rewrite ONLY changed
      `Content` elements → preserve every other ZIP entry payload + metadata → validate
```

Key invariants:

- **Source immutability** — the exporter only ever reads the pinned, SHA-256-verified
  source artifact; a zero-change export is **byte-for-byte identical** to the upload.

### 1.1 ZIP preservation guarantees (three distinct levels)

| Level | Guarantee | Proven by |
| --- | --- | --- |
| **Zero-change export** (no target differs from source) | The original source package bytes are returned unchanged — full byte-for-byte identity, including raw compressed streams | `test_idml_no_op_export_is_byte_identical_and_source_immutable` (SHA-256 equality) |
| **Translated export — unchanged entries** | Entry names, archive order, timestamps, compression method, CRC, and **uncompressed payloads** are preserved and verified by the exporter's post-export validation (`unchanged_entry_payloads_and_metadata_match`) | Exporter validation + `test_idml_translated_roundtrip...` (per-entry payload + ZipInfo metadata assertions) |
| **Translated export — raw compressed streams** | **NOT guaranteed.** Unchanged entries are re-deflated with their original compression method; the raw compressed byte stream may differ from the source (CRC/inflated content are what readers verify — the same behaviour as standard ODF/EPUB repacking tools) | Explicitly reported as `raw_compressed_streams_preserved: false` in the export validation report |

Raw compressed-stream preservation for unchanged entries was evaluated and **rejected as
unnecessary**: any translated export must rewrite the package regardless, ZIP readers
(including InDesign) validate via CRC + inflated content, and splicing raw streams would
require manual local-header/ZIP64/data-descriptor parsing with real corruption risk and
no consumer benefit. The stronger byte-for-byte property is retained where it matters —
the zero-change path.
- **Deterministic identity** — `natural_key = sha256(part | structural_path |
  ordinal_in_node | segmentation_profile)` with `structural_path =
  Stories/<story>.xml#content-<n>`; re-ingesting identical bytes yields identical keys
  (and version re-upload carries translations over by natural key).
- **Structure-preserving rewrite** — paragraph/character style ranges, `Br` breaks,
  hyperlink objects, tables, fields, spreads, resources and design map are never
  re-serialized unless their own `Content` text changed; modified stories re-parse
  cleanly in post-export validation.
- **Protected content** — `Content` under field/geometry/metadata ancestors (page
  numbers, tab lists, link geometry...) is never extracted nor rewritten.
- **RTL** — Dari (`fa-AF`), Pashto (`ps-AF`) and Arabic (`ar`) pass through the shared
  Unicode-safe segmenter; no string reversal anywhere.

## 2. Capability matrix (honest reporting)

| Area | Status | Notes |
| --- | --- | --- |
| Stories, paragraphs, character-style runs | **Supported** | `Content`-level extraction; style XML untouched |
| Multiple stories & spreads | **Supported** | Design-map order + package fallback; spread/text-frame inventory in stats |
| Inline placeholders (`{var}`, `%s`…) | **Supported** | Protected as `<phN/>`, restored byte-exactly on export |
| Hyperlinks (`HyperlinkTextObject`) | **Supported (structural)** | Anchor text translatable; destination keys preserved verbatim (destinations not validated) |
| Tables (`Table/Row/Cell`) | **Supported (structural)** | Cell text translatable; row/column operations not exposed in v1 |
| Fields / protected config | **Protected** | Never extracted or rewritten (e.g. `%%PAGE%%`) |
| Notes/footnotes, anchored objects, TOC | **Partial** | Their `Content` text is extracted when present; dedicated structures are preserved opaquely — no special CAT affordances yet |
| Content elements with nested children | **Partial** | Direct text extracted; nested `Content` handled independently; `idml.content_with_child_elements` warning emitted |
| Visual (Tier-2) preview | **Unsupported by design** | Authoritative layout exists only in InDesign; Tier-1 Structural Story Preview + capability label tell the truth; InDesign-side preflight required after export (Report §11.4) |
| InDesign application-open / pixel fidelity | **Not claimed** | No InDesign in CI; round-trip validation is structural + byte-level, not desktop rendering |

## 3. Security boundaries

- Generic ZIP guards (archive_guard): entry count, total/stream size, compression
  ratio, path traversal (`..`/absolute/`\`/`:`/NUL), symlink entries, nested archives,
  VBA macros — all fail closed before parsing.
- Required-part + mimetype content validation; **UCF packaging rule enforced**: the
  `mimetype` entry must be the **first ZIP entry and stored uncompressed** (Adobe IDML
  specification / UCF-OCF convention shared with EPUB and ODF — readers sniff the
  package type from the opening bytes; InDesign rejects non-conforming packages).
  Violations fail closed with `EXTENSION_SIGNATURE_MISMATCH`
  (`reason=mimetype_not_first_entry` / `mimetype_compressed`), and the exporter applies
  the same checks to its output (`EXPORT_PACKAGE_VALIDATION_FAILED`).
- OOXML-renamed-to-`.idml` cross-format rejection.
- All XML parsed through `safe_xml_fromstring` (XXE/DTD/entity/depth/size guards).
- Export validation: entry inventory/order identical, mimetype intact, design-map
  hrefs resolve, rewritten stories re-parse and match expected target text.
- Zero new dependencies, zero external services; fixtures are synthetic (no customer
  documents anywhere in the corpus).

## 4. Testing & evidence

```bash
# IDML-focused suites
cd backend && ./.venv/bin/pytest \
  tests/security/test_idml_package_security.py \
  tests/integration/test_idml_indesign_workflow.py -v

# Full backend (incl. embedded PostgreSQL 16.2 migration/security tests)
cd backend && ./.venv/bin/pytest -q

./scripts/verify_migrations.sh                    # 0017 chain
./scripts/verify_ocr_docker.sh --check-static
./scripts/verify_sidecar_docker.sh --check-static

npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run build
```

CI: `.github/workflows/idml-format-verify.yml` runs the IDML suites + migration chain
on every pull request (full backend/frontend coverage runs in the Phase 5 workflow).

## 5. Migration

`0017_idml_format` extends `processing_jobs.ck_jobs_type` (`export_idml`) and
`export_deliveries.ck_deliveries_format` (`idml`) with a fail-closed downgrade that
refuses to run while IDML records exist. No tables added; migration `0015`/`0016`
untouched.

## 6. Known limitations / deferred

- No Adobe InDesign application-open validation in CI (structural round-trip only) —
  layout approval remains an explicit InDesign-side preflight step (Report §11.4).
- Hyperlink destinations, cross-references, TOC generation, index markers, and
  anchored-object semantics are preserved opaquely, not modeled.
- Conditional text, layered object states, and table styling operations are out of scope.
- Story↔spread linkage relies on href/reference presence when available; spread
  inventory is informational (extraction never depends on it).
- `IDML perfection` remains deferred per Report §27.1; this workflow targets the
  documented specialist subset with fail-closed diagnostics for everything else.
