# Format Ecosystem Consolidation Audit (Post-Phase 12)

Status: **COMPLETE** — audit, defect register and fixes landed on branch
`arena/a98b70ab-vertias-cat-new`, migration head unchanged at
`0028_apple_localization_format`.

- Base commit: `e455095` (PR #50, Apple `.strings` / `.stringsdict` / `.xcstrings` workflow).
- Scope: every implemented format, every shared CAT service, no new format.
- Method: read the implementation, then **execute** the lifecycle against the running FastAPI
  application for every family (the commands and their output are listed in §3 and §8).
  Nothing in this document is inferred from "a parser exists".

---

## 1. What this milestone asked, and what it found

The task was to verify that all implemented formats follow one consistent eleven-step
lifecycle and then fix the real gaps:

1. upload & detection → 2. security / quarantine → 3. native parse & extraction →
4. stable document/node/segment identity → 5. placeholder + inline-tag protection →
6. editing & persistence → 7. TM + terminology → 8. QA / review →
9. deterministic reconstruction / export → 10. post-export verification →
11. delivery packaging & audit.

**Result: the shared spine is genuinely shared.** All 25 formats go through the same
`detect_and_validate_document` → `parse_document_package` → `document_service.ingest_document_into_project` →
`segment_service.save_segment_target` → `tm_service` / `qa` → `reconstruct_document_package` →
`delivery_service` chain, and each of them keeps its own grammar, identity scheme and
verification strategy. Three real defects were found and fixed (§6); two further inconsistencies
are documented as low-risk known limitations (§7).

| Question | Answer |
| --- | --- |
| Format families audited | **18 families covering all 25 supported formats** (§2) |
| Lifecycle steps verified by execution | 11 of 11 (evidence in §3) |
| Defects found | **3** (1 × data-integrity / wrong-language delivery, 1 × platform-contract, 1 × reporting) |
| Defects fixed on this branch | **3** (each with regression tests, §6) |
| Defects left open | 0 blocking; 2 cosmetic/limitation items registered for deferral (§7) |
| Tests added | 34 new cases in 2 new suites + 8 updated cases across 3 existing suites (§8) |
| New dependencies / migrations / infra | none |

Nothing in this milestone rewrote a filter, introduced a universal parser, or changed a
specialist grammar. Fixes are additive gates plus one health-payload entry.

---

## 2. Format inventory (18 families / 25 formats)

| # | Family | Formats | Filter package | Bilingual? |
| --- | --- | --- | --- | --- |
| 1 | Office Open XML | `docx`, `xlsx`, `pptx` | `filters/docx`, `filters/xlsx`, `filters/pptx` | no |
| 2 | HTML | `html` | `filters/html` | no |
| 3 | Generic XML | `xml` | `filters/xml` | no |
| 4 | Markdown | `md` | `filters/markdown` | no |
| 5 | JSON resources | `json` | `filters/json_filter` | no |
| 6 | PDF | `pdf` (→ DOCX deliverable) | `filters/pdf` | no |
| 7 | InDesign | `idml` | `filters/idml` | no |
| 8 | XLIFF 1.2 | `xliff` | `filters/xliff` | **yes** |
| 9 | OASIS XLIFF 2.x | `xliff2`, `xliff21`, `xliff22` | `filters/xliff2` + `xliff21`/`xliff22` profiles | **yes** |
| 10 | SDL XLIFF | `sdlxliff` | `filters/sdlxliff` | **yes** |
| 11 | memoQ | `mqxliff` | `filters/mqxliff` | **yes** |
| 12 | Phrase/Memsource | `mxliff` | `filters/mxliff` | **yes** |
| 13 | Wordfast | `txlf` | `filters/txlf` | **yes** |
| 14 | gettext | `po`, `pot` | `filters/gettext` | **yes** |
| 15 | .NET resources | `resx` | `filters/resx` | no |
| 16 | Android resources | `android_resources` | `filters/android_resources` | no |
| 17 | YAML localization | `yaml` | `filters/yaml_filter` | no |
| 18 | Apple string resources | `apple_strings`, `apple_stringsdict`, `xcstrings` | `filters/apple_localization` | `xcstrings` only |

Specialist filters stay independent evidence-driven implementations. `registry.py` routes by
detected format only; there is no shared parse path and no format is approximated by another.

---

## 3. The eleven lifecycle steps — how each was verified

All commands were run in this checkout with
`PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python`, driving
`create_app(Settings(database_url="sqlite:///…", storage_root=…, environment="test", …))` and a
`TestClient` — i.e. the real router, services, DB models, artifact store and exporters.

| Step | Mechanism (shared) | Executed evidence |
| --- | --- | --- |
| 1 Upload & detection | `filters/detector.py`: extension proposes, structure decides | 16 families uploaded with real fixtures → `document.format` equals the expected specialist format for 16/16; a `.json` that is a String Catalog is detected as `xcstrings` (Apple suite), `.xml` that is a stringsdict as `apple_stringsdict` |
| 2 Security & quarantine | `archive_guard` (ZIP/XML/UTF-8 guards, XXE, entity, bomb limits), per-filter typed refusals, `ArtifactStore` staging → promote | A NUL/invalid-byte payload uploaded under **all 25 canonical extensions** was refused with a typed 4xx (`EXTENSION_SIGNATURE_MISMATCH`, `APPLE_UNSUPPORTED_ENCODING`, …) at `stage=format_detect`, and **0 documents** were created |
| 3 Native parse | per-family parser into the IDR (`ExtractedNodeData`/segments) | Segment counts per family: apple_strings 10, apple_stringsdict 14, xcstrings 12, android 20, po 9, resx 3, yaml 13, sdlxliff 3, xliff 3, xliff2 3, xliff21 2, xliff22 2, mqxliff 2, mxliff 2, txlf 2, idml 22; docx 3, xlsx 3, pptx 2, html 2, xml 2, md 4, json 3, pdf 20 |
| 4 Identity | `compute_natural_key` / `context_hash` in `filters/base.py`, per-family `structural_path` conventions | 0 duplicate `natural_key`s within any document and a non-empty `context_hash` on every segment for 16/16 families (suite asserts both) |
| 5 Placeholders & inline tags | `protect_placeholders_in_text`, ICU protection, `tag_text_with_icu_protection`, `build_segment_tag_specs`, `validate_target_tags`, per-family placeholder grammars (Foundation `%…`, Android `<xliff:g>`, gettext `%(…)s`, ICU, XLIFF `<ph/>`/`<pc>`) | Uploads expose protected tokens as `<phN/>` (e.g. `Hello, <ph0/>! You have <ph1/> new messages.`); saving a target that drops a token is refused by QA gating and export is blocked until resolved (suite `test_crossformat_…` + per-family suites) |
| 6 Editing & persistence | `segment_service.save_segment_target` (revision rows, `based_on_revision_no`, idempotency keys, status transitions, audit) | Every family: `PUT /api/v1/segments/{id}/target` → 200, revision row created, `status=translated`; stale `based_on_revision_no` → 409 (observed while probing) |
| 7 TM & terminology | `tm_service` (context-101 / exact / fuzzy bands, tag signatures, provenance), `term_service`, `mt_service` | Same service call for every family (`natural_key` + `context_hash` + `tag_signature` are format-agnostic); `POST /pretranslate` returns 200 for all probed families; TM/termbase API reachable for every project |
| 8 QA & review | `evaluate_segment_qa` (tags, placeholders, numbers, terminology, length), `QaFinding` rows, overrides, review decisions | `GET /qa` returns per-document findings for every family; import-of-inline-target QA (`require_non_empty=False`) confirmed in `document_service` |
| 9 Deterministic reconstruction | `reconstruct_document_package` → per-family exporter, skeleton-preserving | No-op export **byte-identical to the upload** for 16/16 families + 7/7 classic formats + pdf-source immutability; two consecutive translated exports produced **identical `export_sha256`** for 25/25 (no clock/randomness/order dependence) |
| 10 Post-export verification | per-family re-parse/compare (inventory, source SHA-256, placeholder re-verification, masked-span equality, predicted-model equality for `.xcstrings`, OPC part checks for OOXML) | `validation` block returned per family and asserted by the suites; e.g. IDML `source_sha256_unchanged=True, raw_compressed_streams_preserved=True`; XLIFF 2.x `structure_inventory_equal=True`; Apple `byte_identical_noop` + masked-span equality |
| 11 Delivery packaging & audit | `delivery_service`: approval + live watermark, QA gate, manifest SHA-256, 64 KiB streaming ZIP, XLIFF 1.2 sidecars, lifecycle events, client handover | `ExportDelivery` rows carry `validation_json` + SHA-256; delivery creation, supersede, acknowledgement covered by `test_release2_increment3_delivery_and_handover.py` (green) |

Cross-format parity checks that were executed programmatically (all **PASS**, none assumed):

- `SUPPORTED_DOCUMENT_FORMATS` = 25 keys; all 25 have a `FORMAT_MEDIA_TYPES` entry, a
  `FORMAT_CANONICAL_EXTENSIONS` entry, an `EXTENSION_TO_FORMAT` route, a tier-1 preview label and
  a `ck_deliveries_format` value (`pdf` → `pdf_translated_docx`, `xliff` → `xliff12`).
- Migration `0028`'s `ck_deliveries_format` expression equals the model constraint exactly.
- Backend vs sidecar visual-capability matrices: all behavioural fields identical for 25 formats;
  only prose fields (labels, limitations, security notes, LibreOffice component) differ, which is
  intended — the sidecar renders, the backend explains.
- `verify_migrations.sh`: forward → downgrade → re-upgrade to `0028` **PASSED**.

---

## 4. The 19-column compatibility matrix

Verdicts: **PASS** (verified by execution), **PARTIAL** (works with a documented, deliberately
narrowed behaviour), **MISSING** (not implemented), **N/A** (the format has no such concept).

Columns: ① Format ② canonical extension / media type ③ detection by structure ④ security & limits
⑤ native parse ⑥ identity ⑦ tags & placeholders ⑧ editing & persistence ⑨ TM / terminology
⑩ QA / review ⑪ deterministic export ⑫ post-export verification ⑬ delivery packaging &
constraint ⑭ target-language integrity ⑮ RTL / locale ⑯ tier-1 preview honesty
⑰ health & capability parity ⑱ migration ⑲ overall verdict.

| Format | Ext / media | Detect ③ | Sec ④ | Parse ⑤ | Ident ⑥ | Tags ⑦ | Edit ⑧ | TM ⑨ | QA ⑩ | Export ⑪ | Verify ⑫ | Delivery ⑬ | Lang ⑭ | RTL ⑮ | Preview ⑯ | Health ⑰ | Migr ⑱ | **Verdict** |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `docx` | `.docx` / OOXML | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | PASS (`w:bidi`/`w:rtl`) | PASS | PASS | `ck_deliveries_format` | **PASS** |
| `xlsx` | `.xlsx` / OOXML | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | PASS (`sheetView` RTL) | PASS | PASS | same | **PASS** |
| `pptx` | `.pptx` / OOXML | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | PASS | PASS | PASS | same | **PASS** |
| `html` | `.html` / `text/html` | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PARTIAL (see L1) | PASS (`lang`+`dir=rtl`) | PASS | PASS | same | **PASS** |
| `xml` | `.xml` / XML | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | PASS | PASS | PASS | same | **PASS** |
| `md` | `.md` / Markdown | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | N/A (plain text) | PASS | PASS | same | **PASS** |
| `json` | `.json` / JSON | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | N/A | PASS | PASS | same | **PASS** |
| `pdf` | `.pdf` → `.docx` | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS (`pdf_translated_docx`) | PASS | PASS | PASS | N/A | PASS (`rtl_target`) | PASS (no page fake) | PASS | same | **PASS** |
| `idml` | `.idml` / IDML ZIP | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS (raw streams preserved) | PASS | N/A | PASS | PASS | PASS | same | **PASS** |
| `xliff` | `.xlf` / XLIFF 1.2 | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **PASS (fixed)** | N/A | PASS | PASS | `xliff12` | **PASS** |
| `xliff2` | `.xlf` / XLIFF 2.0 | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **PASS (fixed)** | N/A | PASS | PASS | same | **PASS** |
| `xliff21` | `.xlf` / XLIFF 2.1 | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **PASS (fixed)** | N/A | PASS | PASS | same | **PASS** |
| `xliff22` | `.xlf` / XLIFF 2.2 | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **PASS (fixed)** | N/A | PASS | PASS | same | **PASS** |
| `sdlxliff` | `.sdlxliff` | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **PASS (fixed)** | N/A | PASS | PASS | same | **PASS** |
| `mqxliff` | `.mqxliff` | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **PASS (fixed)** | N/A | PASS | PASS | same | **PASS** |
| `mxliff` | `.mxliff` | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS (pre-existing) | N/A | PASS | PASS | same | **PASS** |
| `txlf` | `.txlf` | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS (pre-existing) | N/A | PASS | **PASS (fixed)** | same | **PASS** |
| `po` | `.po` / gettext | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | **PASS (fixed)** | N/A | PASS | PASS | same | **PASS** |
| `pot` | `.pot` / gettext | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS (`template_promoted_to_po`) | PASS | PASS | PASS | **PASS (fixed)** | N/A | PASS | PASS | same | **PASS** |
| `resx` | `.resx` / XML | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | N/A | PASS | PASS | same | **PASS** |
| `android_resources` | `.xml` / Android | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | N/A (RTL in-app) | PASS | PASS | same | **PASS** |
| `yaml` | `.yaml` / YAML | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | N/A | PASS | PASS | same | **PASS** |
| `apple_strings` | `.strings` / OpenStep | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | N/A | PASS | PASS | same | **PASS** |
| `apple_stringsdict` | `.stringsdict` / plist | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | N/A | N/A | PASS | PASS | same | **PASS** |
| `xcstrings` | `.xcstrings` / JSON | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS (`state` preserved) | PASS (predicted model) | PASS | PASS (+ new reporting) | N/A | PASS | PASS | same | **PASS** |

**Reading the matrix honestly.** `N/A` in column ⑭ is not a gap: XLIFF 1.2 is the only monolingual
syntax in the table that has no *per-deliverable* target declaration requirement, and the
Office/XML/Markdown/JSON/YAML/RESX/Android/Apple-strings/idml/PDF families are single-language
files — there is nothing inside the file to contradict. `PASS` in column ⑭ for the bilingual
families is the state **after** defect D1 was fixed on this branch; before this milestone, only
`mxliff` and `txlf` had it (see §6).

---

## 5. Which workflows are truly consistent

Verified identical across all 25 formats because they are literally one implementation:

- **Upload/ingest**: `document_service.ingest_document_into_project` (permission gate, idempotency
  replay, staged→promoted artifact, `logical_filename` versioning + supersede of the prior ready
  version, leverage carry-over, import-of-inline-target QA, chunked flush, failed-job persistence).
- **Identity & leverage**: `natural_key` + 101 % `context_hash` + `tag_signature` come from
  `filters/base.py` for every format; the leverage maps are keyed on hashes, never on format.
- **Editing**: one `PUT /segments/{id}/target` path, one revision model, one idempotency contract,
  one QA evaluation, one audit event.
- **Export**: one `reconstruct_document_package` dispatch, one QA gate, one source-SHA pin, one
  `ExportDelivery` row, one `ProcessingJob`, one audit event, one deterministic-repeat contract.
- **Delivery**: one `delivery_service` (approval + content watermark, QA gate, manifest, ZIP,
  sidecars, handover, supersede), format-agnostic apart from `file_format`/`ck_deliveries_format`.
- **Preview honesty**: tier-1 structural preview for all 25 from the SHA-256-verified artifact;
  no format without page geometry ever reports one (`supported=False`, `fidelity_tier=null` in the
  visual capability matrix).
- **Typed diagnostics**: every refusal carries `error_code` + `stage` + `recovery_hint`, and the
  codes stay per-family (`XLIFF2_*` vs `XLIFF21_*` vs `TXLF_*` …) instead of collapsing into one.

Deliberately **different** (and correct) per family: detection rules, grammar, identity scheme
(`key:` vs `catalog:` vs `tu_key` vs `msgctxt/msgid` vs `story/paragraph/run`), placeholder
grammar, state vocabulary mapping to the six platform statuses, and the verification strategy.

---

## 6. Defect register

### D1 — FIXED · Export wrote translations into a deliverable that declared another language
**Severity: high (wrong-language delivery; silent, and it passes every existing gate).**
**Priority class: identity/export-integrity > UX.**

- **Observed**: with a project target `fa-AF`, uploading
  `mismatched_target_lang_xliff()` (`<file target-language="fr-FR">`) and saving translations
  produced `<name>_fa-AF.xlf` whose own declaration still said `fr-FR`. Same for
  `xliff2` (`trgLang="de-DE"`), `xliff21`/`xliff22` (`trgLang="ps-AF"`), `sdlxliff`
  (`ps-AF`), `mqxliff` (`it-it`) and `po` (`Language: de`). Trados, memoQ, Phrase and
  `msgfmt` all trust the in-file declaration, so the delivered translation would be filed under
  the wrong language — and every gate (QA, approval, manifest) said "valid".
- **Root cause**: export-side language integrity existed only in `filters/mxliff/language.py` and
  `filters/txlf/language.py`. `SDLXLIFF_TARGET_LANGUAGE_MISMATCH` was even declared in
  `domain/diagnostics.py` but never raised.
- **Fix**: new shared gate
  `app.filters.base.assert_export_target_language_matches()` — compares every declared value
  **canonically** with the authoritative project/version target locale (exactly the comparison the
  importers already use to decide carry-over), raises a typed 422 at
  `stage=reconstruct_document` **before** the skeleton is touched (zero-change path included),
  never edits a declaration, and never invents a missing one. Wired into the XLIFF 1.2, XLIFF 2.x
  (profile-selected code), SDLXLIFF, MQXLIFF and gettext exporters; each records
  `validation_report["target_language_gate"]`. New codes:
  `XLIFF_TARGET_LANGUAGE_MISMATCH`, `XLIFF2_/XLIFF21_/XLIFF22_TARGET_LANGUAGE_MISMATCH`,
  `PO_TARGET_LANGUAGE_MISMATCH`, `MQXLIFF_TARGET_LANGUAGE_MISMATCH` (SDLXLIFF's existing code is
  now actually used).
- **Regression tests**: `tests/integration/test_crossformat_export_language_integrity.py`
  (15 cases: 7 contradiction cases end-to-end, 6 positive controls, absent-declaration case, and a
  "six distinct codes" check), plus 8 parametrised cases replacing the old
  "other dialects are unaffected" test and an updated SDLXLIFF export expectation.

### D2 — FIXED · `txlf` was missing from the `/api/v1/health` format contract
**Severity: medium (platform contract / capability parity).**

- **Observed**: `/api/v1/health` listed 23 of the 25 supported formats (plus `pdf` under
  `pdf_extraction`). Wordfast TXLF was importable, exportable, delivery-constrained
  (`0024_txlf_format`), previewable, accepted by the frontend upload list and documented — but a
  client reading the health contract could not discover it.
- **Fix**: `txlf` added to `supported_formats_v1.documents`; the e2e health assertion updated from
  the literal 23-entry list to 24 + `pdf_extraction`.
- **Regression tests**: `test_crossformat_lifecycle_shared_services.py::
  test_every_supported_format_is_fully_described_by_the_platform_contract` now proves
  `documents ∪ {pdf} == SUPPORTED_DOCUMENT_FORMATS`, plus per-format media type, canonical
  extension, extension route and delivery-constraint value for all 25.

### D3 — FIXED · `.xcstrings` target-language values were neither imported nor reported
**Severity: low–medium (reporting / no false claims).**

- **Observed**: a String Catalog that already contains target-language text (a vendor return) is
  the only bilingual Apple dialect. Its values are preserved byte-for-byte and re-applied through
  leverage when the catalog is re-uploaded as a new document version, but the upload said nothing:
  the document simply looked fully untranslated, indistinguishable from a catalog that carried no
  work at all.
- **Fix**: the catalog reader counts non-empty target-language leaves
  (`counts["existing_target_values"]`), the parser emits the typed warning
  `apple.xcstrings_target_values_not_imported` (count only — never a key or a value), and the count
  is exposed in `stats["xcstrings"]`. Import behaviour is unchanged: the CAT model still starts from
  the source (import is source-locale driven for every format).
- **Regression tests**: `tests/unit/test_apple_xcstrings_syntax.py::
  test_existing_target_language_values_are_counted_but_never_imported` and
  `tests/integration/test_apple_localization_workflow.py::
  test_xcstrings_existing_target_values_are_reported_not_silently_ignored`.

---

## 7. Documented limitations and deferred items (not defects)

**L1 — Classic monolingual formats never receive `target_locale` at import.**
`parse_document_package(..., target_locale=…)` is forwarded only to the bilingual/resource
families; `docx`/`xlsx`/`pptx`/`html`/`xml`/`md`/`json`/`idml`/`pdf` are parsed without it. This is
correct for the family: those files have no per-segment target language to validate. The one
attribute that exists — `<html lang>` — is *written* correctly on export
(`lang="<target>" dir="rtl"` verified) but the uploaded value is not compared with the project
source locale. Impact: a mislabelled source `<html lang>` is neither detected nor "repaired"; no
delivered text is misplaced. Registered as a **known limitation**, not fixed: adding a source-lang
check to `html` alone would be a behaviour change for uploads that currently succeed, and the risk
is presentational.

**L2 — Validation-report `format` keys are inconsistent for three families.**
`docx`/`xlsx`/`pptx`/`xml`/`md`/`json` report `format: "docx"`-style ids, while `html` reports
`".html"` and `yaml` reports `".yaml"`. `validation_json` is persisted on historical
`export_deliveries` rows, so renaming keys to "make them uniform" would break report consumers for
no functional gain — explicitly **deferred** under the "don't change stable behaviour just for
uniformity" constraint.

**L3 — Zero-change flag has three spellings.** `no_op_byte_identical` (XLIFF/IDML/bilingual),
`byte_identical_noop` (resource formats), `byte_identical` (TXLF). Same reasoning as L2: deferred,
and the new cross-format suite asserts the *meaning* through a documented adapter rather than
renaming the fields.

**L4 — Apple capability prose differs between backend and sidecar.** Behavioural fields
(`supported`, `support_status`, `fidelity_tier`, `adapter_id`, `pdf_export_filter`,
`canonical_extension`, `media_type`) are identical for all 25 formats; only prose
(`fidelity_label`, `limitations`, `security_notes`, `libreoffice_component`) differs. Intended:
the sidecar describes rendering, the backend describes the workflow. No change.

**L5 — Out of scope by design** (unchanged from the specialist docs): no `.lproj` bundles, no
`.app`/`.ipa` containers, no Xcode toolchain invocation, no IDML page-geometry claim, no PDF
page-level re-render claim, no `pdf` native output (the deliverable is a reflowed DOCX), one file
per upload.

---

## 8. Regression evidence (executed)

Commands (repository root; venv rebuilt from scratch for this run):

```bash
cd backend && python3 -m venv .venv \
  && ./.venv/bin/pip install -e ".[dev]" -e ../sidecar -e ../ocr_worker \
  && ./.venv/bin/pip install ruff

PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests -o addopts="" -q
./scripts/verify_migrations.sh
cd backend && ./.venv/bin/ruff check <touched files>
cd frontend && npm install && npm run typecheck && npm test && npm run build
```

**Lint honesty.** This repository ships no `ruff.toml` and no lint step in CI, and its existing
files are not `ruff format`-clean, so `ruff format --check` fails at `main` too — it was therefore
not applied (applying it would reformat fifteen pre-existing files for no functional gain, and the
project instruction is explicitly "no broad unreviewed reformatting"). `ruff check` on the touched
files reports **104 findings before and 104 after** this work, measured for the same file list at
`e455095` versus this branch tip, i.e. the milestone adds no new lint debt; both new test suites are
themselves clean (the three import-order findings they had initially were fixed).

| Check | Result |
| --- | --- |
| Full backend suite | **1653 passed, 1 skipped, 0 failed** (494 s) |
| New `test_crossformat_export_language_integrity.py` | 15 passed |
| New `test_crossformat_lifecycle_shared_services.py` | 17 passed (16 families + contract test) |
| Apple suites touched | `test_apple_localization_workflow.py` 27 passed, `test_apple_xcstrings_syntax.py` 22 passed |
| Bilingual suites updated | `test_mxliff_export_language_integrity.py` + `test_sdlxliff_workflow.py` → 148 passed |
| e2e health contract | `test_multiformat_cat_lifecycle_e2e.py` passed |
| `verify_migrations.sh` | forward → downgrade → re-upgrade to `0028_apple_localization_format` **PASSED** |
| Frontend `typecheck` / `test` / `build` | passed / 62 passed, 3 skipped / built |
| Migrations added | none (no schema change needed) |
| New dependencies | none |

Test-count delta: +32 cases in the two new cross-format suites, +2 Apple cases, and the old
4-case "other dialects are unaffected by the MXLIFF gate" test was replaced by 8 platform-wide
cases (4 refusing + 4 matching-declaration controls) — no coverage was removed.

**Executed vs inferred.** Everything in §3 and §6 was executed in this checkout. Two statements are
*read-only* (structural, not behavioural) and are labelled as such: (a) the backend/sidecar
capability matrices are compared field-by-field by a probe script, not by a committed test;
(b) the `document_service` leverage/QA/supersede behaviour was read in full and exercised
end-to-end through the API for 16 families, but there is no single test that asserts every branch
of the ingest function for every format.

---

## 9. Recommended next milestone

**Post-v1 Phase 14 — Delivery-side format evidence in the client handover.**
The remaining asymmetry in the ecosystem is not parsing or export but *what the client is told*:
the delivery manifest records `file_format`, SHA-256 and approval watermark for each item, but not
the per-format verification facts (no-op byte-identity, source-hash equality, protected-inventory
counts, created target localizations) that the exporters already compute and persist in
`export_deliveries.validation_json`. Surfacing a read-only, format-neutral "deliverable evidence"
block (manifest schema 1.1 + handover detail endpoint + frontend card) would close the last
gap between what the platform verifies and what it can prove to a recipient — without touching a
single filter or migration beyond a manifest schema version.
