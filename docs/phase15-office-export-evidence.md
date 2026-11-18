# Phase 15 — Office Export Evidence Completeness

**Status:** implemented on a dedicated feature branch, PR open for review (not merged, not deployed).
**Migration:** none (no schema change). **Dependencies / infrastructure:** none added.
**Contract changes:** none. Evidence schema `1.1` and manifest schema `1.1` are unchanged; Phase 14
(`app/domain/delivery_evidence.py`) remains the single client-facing projection layer.

This document is the Phase 15 engineering report: the pre-implementation audit, the fields added
and their provenance, the semantics that make them trustworthy, the resulting projection per
Office format, executed test evidence, the remaining limitations, and compatibility and security
considerations.

---

## 1. Why this phase exists

Phase 14 (`docs/phase14-delivery-evidence-and-handover.md`) built one sanitized projection over
`export_deliveries.validation_json` with five outcomes, and deliberately refused to invent evidence
for checks the exporters never recorded. That refusal produced a visible asymmetry: the DOCX, XLSX
and PPTX validators *did* run a substantial package-integrity check on every export, but persisted
only five short summary fields, so the client-facing evidence reported most of the family's
verification as **"not recorded"**.

The Phase 14 report identified this as the honest remedy that remained: *the exporters should
record the checks they already perform* rather than the projection guessing. That is exactly what
this phase does — no new validation engine, no second evidence system, no change to how any format
is reconstructed.

## 2. Audit (before implementation)

### 2.1 What the validators actually perform

`app/filters/docx/validator.py` and the shared `app/filters/opc_validator.py` (used by XLSX and
PPTX) each execute the same seven layers on the reconstructed package:

| # | Check | Where it is enforced |
| --- | --- | --- |
| 1 | ZIP archive opens and every member passes a CRC scan (`testzip`) | `zipfile` / `testzip` |
| 2 | Entry inventory preserved (no part dropped, no part invented) | set difference against the source parts |
| 3 | Every `.xml` / `.rels` part is well-formed and parsed through the hardened (`XXE`-safe) parser | `safe_xml_fromstring` |
| 4 | Every internal OPC relationship `Target` resolves to an entry in the package | `_resolve_opc_target` |
| 5 | Every entry is covered by `[Content_Types].xml` (`Default` or `Override`) | content-type resolution |
| 6 | Every non-whitelisted part is byte-identical to the source | per-part hash comparison |
| 7 | Each expected translated snippet is present in the part it belongs to | snippet scan |

Any failure raises `CatDomainError(EXPORT_PACKAGE_VALIDATION_FAILED)` and no delivery is produced.

### 2.2 What was persisted (before this phase)

| Persisted key | Formats | Which enforced check it came from |
| --- | --- | --- |
| `valid` | docx, xlsx, pptx | "no error was collected" (all seven layers) |
| `checked_xml_parts` / `checked_entries` | docx, xlsx/pptx | layer 3 |
| `checked_relationships` | docx, xlsx/pptx | layer 4 |
| `verified_byte_identical_parts` | docx, xlsx/pptx | layer 6 |
| `modified_parts` | docx, xlsx/pptx | (informational) |
| `format` | xlsx/pptx | (informational) |

### 2.3 What Phase 14 could therefore expose

Measured by projecting a DOCX report of a real translated export through the shipped projection:

```
passed 2   (structure_validated, structure_components)
 skipped 7   (checks that do not apply to docx)
 unavailable 9   (structure_reparse, structure_skeleton, structure_untouched_bytes,
                  placeholders_verified, translation_applied, deterministic_output,
                  quality_gate*, source_unchanged — *quality_gate depends on the export row)
```

Nine checks were reported as not recorded even though layers 1, 2, 4, 5, 6 had been executed and
layer 7 had been executed with its result thrown away, and even though the source artifact had
already been hash-pinned by `ArtifactStore.pinned_verified_path` before the exporter ran.

## 3. What changed

Four files changed behaviour; one is new. No function signature became mandatory, no exporter
started doing a check it did not already do.

### 3.1 `backend/app/filters/office_evidence.py` (new)

Shared helpers, deliberately format-agnostic:

| Helper | Purpose |
| --- | --- |
| `SourceFingerprint` / `capture_source_fingerprint(path)` | SHA-256 + byte size of the pinned source artifact, taken before reconstruction starts |
| `assert_source_unchanged(fingerprint, path, format_label=…)` | Re-hashes the source **after** reconstruction; raises `ARTIFACT_HASH_MISMATCH` if bytes moved, `ARTIFACT_MISSING` if it disappeared |
| `collect_placeholder_texts(registry)` | Reads both placeholder registry dialects (DOCX `slot_kind`, shared-filter `kind`) and returns only the *textual* placeholders that reconstruction re-inserts; structural slots (`<imgN/>`) are excluded because they cannot be verified this way |
| `verify_placeholder_integrity(package_bytes, texts_by_part)` | Confirms each protected placeholder text is present in the delivered part; returns `(intact, checked_count)` |

The digest never leaves the process — only the boolean outcome is persisted, because a source hash
is internal provenance (Phase 14 does not surface `source_pdf_sha256` for the same reason).

### 3.2 `backend/app/filters/docx/validator.py`, `backend/app/filters/opc_validator.py`

Both now persist, in addition to the pre-existing fields:

| New key | Type | Provenance — the check that really ran |
| --- | --- | --- |
| `archive_integrity_verified` | bool | Layer 1: `testzip()` returned no corrupt member |
| `structure_inventory_equal` | bool | Layer 2: `missing` and `unexpected` entry sets are both empty |
| `relationship_targets_verified` | bool | Layer 4: every relationship target resolved |
| `content_types_verified` | bool | Layer 5: every entry has a Default or Override |
| `reparse_ok` | bool | Layer 3: at least one XML part was parsed, and all parsed. **Absent** when no XML part exists (nothing to re-open) |
| `untouched_bytes_verified` | bool | Layer 6: every non-modified entry compared byte-for-byte and matched |
| `verified_targets` | int | Layer 7: count of expected translated snippets found (was computed, previously discarded) |
| `placeholders_intact` | bool | Phase 15 placeholder check: every protected placeholder present in the delivered part |
| `verified_placeholders` | int | Number of distinct placeholder texts verified |
| `source_sha256_unchanged` | bool | Source artifact re-hashed after reconstruction and unchanged |

`opc_validator.validate_reconstructed_opc_package` and
`docx.validate_reconstructed_docx` each gained one **optional** parameter
(`placeholder_texts_by_part`), so every existing caller keeps byte-identical behaviour and the
placeholder check only runs where the exporter genuinely supplies the slots it re-inserted.

### 3.3 `backend/app/filters/{docx,xlsx,pptx}/exporter.py`

Each exporter now (a) fingerprints the source before reading it, (b) re-asserts it after
reconstruction, on both the zero-change and translated paths, and (c) collects the placeholder
texts it is about to re-insert, per part, and hands them to its validator.

The zero-change path records the same keys with verified zeros (`verified_targets: 0`,
`verified_placeholders: 0`) — the package *is* the source, so the checks genuinely hold, and the
delivery does not report "not recorded" merely because no byte needed rewriting.

### 3.4 `backend/app/domain/delivery_evidence.py` (allowlist only)

Two existing rules gained keys that the new report fields satisfy. No rule was added, removed or
re-shaped, no summary text changed, no schema version changed:

* `structure_validated` (was `("valid",)`) now also accepts `archive_integrity_verified`,
  `content_types_verified`, `relationship_targets_verified` under `all_flags`;
* `placeholders_verified` (was `("placeholders_verified",)`) now also accepts `placeholders_intact`.

Because `_safe_bool` only accepts real booleans, adding a *count* key to an `all_flags` rule can
never make a zero read as failure — counters are consumed only by `count` rules.

## 4. Truth rules

1. **Only executed checks are recorded.** Every key above is written inside the validator run that
   performed the check; a key that is absent means "not recorded", never "assumed fine".
2. **A recorded zero is not an unexecuted check.** `verified_targets: 0` and
   `verified_placeholders: 0` are outcomes of a run and project as `passed` with the Phase 14
   wording *"Verified with zero affected items"*. An absent key still projects as `unavailable`.
   `reparse_ok` is intentionally omitted when no XML part exists, so a package with nothing to
   parse cannot collect a vacuous pass.
3. **A failure fails closed, twice.** A failed package check raises before the report exists; a
   lost placeholder raises inside the validator; a source that moved raises `ARTIFACT_HASH_MISMATCH`
   after reconstruction. A `False` that somehow reaches the report still projects as `failed`
   (`all_flags`), so the delivery can never be green over a recorded failure.
4. **No fabricated evidence.** Checks that are *not* performed remain unrecorded and are documented
   as limitations (§6) instead of being inferred.
5. **Nothing confidential is stored.** The report contains booleans, bounded counters and archive
   part names only — no source or target text, no filesystem paths, no digests, no stack traces.
6. **The Phase 14 projection is untouched.** Phase 15 changed report *values*, not the evidence
   pipeline, manifest contract or API shape.

## 5. Resulting client-facing evidence

Measured on real exports driven through `reconstruct_document_package` (translated and zero-change,
`fa-AF` / `ps-AF`) and through the delivered-package API path:

| Outcome | Before Phase 15 (docx) | After Phase 15 (docx, xlsx, pptx) |
| --- | --- | --- |
| `passed` | 2 | **8** — `structure_validated`, `structure_reparse`, `structure_skeleton`, `structure_untouched_bytes`, `structure_components`, `source_unchanged`, `placeholders_verified`, `translation_applied` |
| `warning` | 0–1 (`quality_gate` advisory findings) | unchanged |
| `skipped` | 7 (not applicable to the format) | 7 (unchanged) |
| `unavailable` | 9 | **2** — `structure_metadata`, `deterministic_output` |

All three Office families now project the same eight passed checks, from the same probe
(`build_document_evidence` over the exporter's persisted report), with `failed = 0`:

```
docx noop/translated, xlsx noop/translated, pptx noop/translated
{'total': 18, 'passed': 8, 'failed': 0, 'warning': 0, 'skipped': 7, 'unavailable': 3}
  passed:      structure_validated, structure_reparse, structure_skeleton,
               structure_untouched_bytes, structure_components, source_unchanged,
               placeholders_verified, translation_applied
  unavailable: structure_metadata, deterministic_output, quality_gate (no QA-gate record on the
               raw exporter path; present and truthful on the real delivery path)
```

End-to-end via `GET /api/v1/handover/deliveries/{id}/evidence` for a delivered translated DOCX:

```
status: warning  {'total': 18, 'passed': 8, 'failed': 0, 'warning': 1, 'skipped': 7, 'unavailable': 2}
  structure_validated       passed  ['valid','archive_integrity_verified','content_types_verified','relationship_targets_verified']
  structure_reparse         passed  ['reparse_ok']
  structure_skeleton        passed  ['structure_inventory_equal']
  structure_untouched_bytes passed  ['untouched_bytes_verified']
  structure_components      passed  ['checked_xml_parts','verified_byte_identical_parts'] -> "Verified for 32 item(s)"
  source_unchanged          passed  ['source_sha256_unchanged']
  placeholders_verified     passed  ['placeholders_intact']
  translation_applied       passed  ['verified_targets'] -> "Verified for 3 item(s)"
  quality_gate              warning ['qa_gate','qa_warnings_count'] (3 advisory findings — truthful)
  structure_metadata        unavailable
  deterministic_output      unavailable
```

The `warning` headline is unchanged Phase 14 behaviour: advisory QA findings are reported, not
suppressed.

## 6. Remaining limitations (stated, not hidden)

| Check | Why it is still `unavailable` |
| --- | --- |
| `structure_metadata` | Neither Office validator inspects core/app metadata (author, company, revision) after reconstruction; adding it would mean a new check, which is out of scope for an evidence-only phase |
| `deterministic_output` | No Office exporter re-runs reconstruction and compares the two outputs; recording it without doing so would be fabrication |
| `quality_gate` | Depends on the export-time QA-gate row written by `document_service`; on the raw exporter path there is no gate to report (the real delivery path reports it, including advisory warnings) |
| Placeholder verification depth | Only *textual* placeholders are verified; structural slots (`<imgN/>`, `<w:br/>`, field markup) are proven by layers 2/3/6 (inventory, re-parse, byte identity) rather than by a text scan |
| Source hash provenance | The check proves the source did not change *during* the export. It does not re-compare against the `Artifact` row, because `ArtifactStore.pinned_verified_path` already fails closed if that comparison is wrong |
| Manifest consumers | Unchanged from Phase 14: a client validating against a strict `additionalProperties: false` 1.0 schema must already accept schema `1.1` |
| Pre-existing artifacts | Deliveries exported before this phase keep their old `validation_json` and correctly report the new checks as `unavailable`; nothing is backfilled |

## 7. Test evidence (executed)

All commands run in this sandbox with `pypdf==7.1.0`, Python 3.11:

| Command | Result |
| --- | --- |
| `pytest backend/tests/unit/test_office_export_evidence.py -o addopts="" -q` | **24 passed** |
| `pytest backend/tests/fidelity -o addopts="" -q` | **12 passed** |
| `pytest backend/tests/unit/test_delivery_evidence_projection.py -o addopts="" -q` | **45 passed** |
| `pytest backend/tests/integration/test_phase14_delivery_evidence_and_handover.py -o addopts="" -q` | **14 passed** |
| `pytest backend/tests -o addopts="" -q` (full backend suite) | **1736 passed, 1 skipped** (baseline on `main`: 1712 passed, 1 skipped; +24 new cases) |
| `ruff check` on every changed file | clean for the changed hunks; the four pre-existing findings in `docx/exporter.py` and the two in `xlsx`/`pptx` exporters (`I001` import order, `C414`, `S110`, `BLE001`, unused `S_NS`) are unchanged from `main` and were left untouched to avoid unrelated refactoring |

`backend/tests/unit/test_office_export_evidence.py` covers the ten properties this phase was
required to pin:

1. **real-op correspondence** — `test_counters_match_the_package_that_was_written` recounts
   `checked_entries` / `verified_byte_identical_parts` directly from the written bytes;
2. **correct success evidence** — `test_translated_export_records_counted_evidence` asserts a
   positive `verified_targets` / `verified_placeholders` for a translated export in all three
   formats;
3. **failure cannot appear passed** — `test_recorded_failure_can_never_project_as_passed`
   (`failed` headline, zero passed) plus `test_placeholder_check_fails_the_export_when_a_slot_is_lost`
   and `test_source_mutation_during_export_fails_closed` (the export aborts);
4. **zero-count vs never-ran** — `test_zero_count_is_distinct_from_unexecuted`
   (`passed` + "zero affected items" vs `unavailable` with no observations);
5. **missing → unavailable** — `test_missing_field_is_unavailable_and_never_passed` (a pre-Phase-15
   report gains nothing);
6. **inapplicable → skipped** — covered by the existing projection suite and re-asserted through
   the delivery API (`7 skipped` for docx);
7. **contract compatibility** — `test_projection_contract_keys_are_unchanged` (block/check member
   sets and schema version identical to a legacy report; every `recorded_in` key is allowlisted);
8. **Phase 14 projection exposure** — `test_projection_exposes_the_new_evidence_as_passed` for
   docx/xlsx/pptx, plus the updated integration test that reads the same checks from the client API;
9. **confidentiality** — `test_report_leaks_no_text_paths_or_digests` (no source text, no target
   text, no temp path, no digest-shaped value, only bool/int/part-name values);
10. **DOCX/XLSX/PPTX no-op + translated correctness** — the parametrised
    `test_noop_export_records_verified_zeroes` / `test_translated_export_records_counted_evidence`
    pairs.

One Phase 14 integration test was updated rather than left to fail:
`test_unrecorded_checks_are_never_reported_as_passed` asserted that DOCX reports
`source_unchanged` / `translation_applied` as `unavailable`. That assertion encoded the very gap
this phase closes, so it now asserts those checks are `passed` **with `recorded_in` evidence
present**, and keeps `deterministic_output` as `unavailable` to preserve the invariant that an
unrecorded check is never upgraded.

## 8. Compatibility

* **No migration**, no schema change, no new dependency, no Redis, no external service;
  migration head stays `0028_apple_localization_format`.
* **Backward compatible reports.** All new keys are additive. The validators' new parameter is
  optional, so any other caller of `validate_reconstructed_opc_package` /
  `validate_reconstructed_docx` behaves exactly as before.
* **Forward compatible projection.** Checks absent from an older report stay `unavailable`
  (§6), so historical deliveries are neither re-graded nor backfilled.
* **Manifest/evidence schema unchanged** — `1.1` / `1.1`; no member added or removed.

## 9. Security

* Source integrity is now attested for the three Office families on every path (zero-change and
  translated), matching the `ARTIFACT_HASH_MISMATCH` failure mode the PDF exporter already had.
  A source that changes mid-export aborts the delivery instead of producing a file the evidence
  would otherwise describe as verified.
* Placeholder integrity is fail-closed: a dropped or altered placeholder raises
  `EXPORT_PACKAGE_VALIDATION_FAILED`.
* The report remains sanitized by construction and is re-verified in test: booleans, bounded
  counters and archive part names only — no document text, no target text, no internal paths, no
  digests, no exception detail. `validation_json` is still never returned raw; clients read only
  Phase 14's projection.
* Nothing was weakened: the archive guard, hardened XML parsing, relationship/content-type
  coverage, byte-identity comparison, export QA gate and source-integrity checks are all still
  executed, and the existing error codes are unchanged.
* Tenant isolation, read-only client access and authorization are untouched (no route changed).

## 10. Deliberately out of scope

No PDF/IDML/localization-resource work, no projection or manifest rewrite, no new evidence system,
no staging or production changes, no live TMU/ANP integration, no restructuring of the exporters
beyond the three additions above.
