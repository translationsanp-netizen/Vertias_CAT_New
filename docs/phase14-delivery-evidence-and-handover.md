# Phase 14 — Delivery Evidence & Client Handover Transparency

**Status:** implemented on a dedicated feature branch, PR open for review (not merged, not deployed).
**Migration:** none required (no schema change). **Dependencies / infrastructure:** none added.
**Manifest schema:** `1.0` → `1.1` (additive). **Evidence schema:** `1.1`.

This document is the Phase 14 engineering report: architecture assessment, what changed, the
compatibility contract, the provenance and sanitization rules, the authorization model, the
frontend behaviour, executed-vs-persisted-vs-unavailable evidence, test evidence, security
considerations and the deferred work.

---

## 1. Architecture assessment (before implementation)

### 1.1 What already existed

The platform already performed, and persisted, substantially more verification than it exposed:

| Layer | Existing component | What it produces |
| --- | --- | --- |
| Export | `document_service.export_document_native` | QA gate, pinned source-artifact SHA-256, reconstruction, `ExportDelivery` row |
| Validation | 18 specialist exporters (`app/filters/*/exporter.py`) | per-family `validation_report` → persisted as `export_deliveries.validation_json` |
| Delivery | `delivery_service.create_delivery_package` | `DeliveryPackage` + `DeliveryPackageItem` (with `export_delivery_id`) + ZIP + `delivery_manifest.json` (`schema_version: "1.0"`) |
| Client surface | `handover` routes | strict client-safe serializers, project-grant authorization, acknowledgement |

So the raw material for Phase 14 was already there and *already correct*. Nothing needed to be
re-validated, and no second validation engine was introduced — that would have been the easiest way
to produce evidence that disagrees with what was actually verified at export time.

### 1.2 What was missing

1. **The evidence never reached the client.** `validation_json` lived only on an internal table.
   The manifest carried filenames, revisions and checksums — but not a single word about what was
   checked.
2. **The report vocabulary is internal and heterogeneous.** Across the 18 families the same
   concept appears as `no_op_byte_identical`, `byte_identical_noop`, `byte_identical` or `no_op`;
   `target_language_gate` in seven families and `target_language_validated` in two; and several
   fields are *properties* rather than outcomes (`changed_export_byte_identical`,
   `raw_compressed_streams_preserved`, `utf8_bom_preserved`, `catalog_structure_verified`). A
   naive pass-through would have produced both leaks and lies — `False` in those fields means
   "not applicable" or "expected", not "failed".
3. **No client-authorized read path** existed for evidence, and no schema for one.
4. The XLIFF sidecar item of a package was created with `export_delivery_id=None` even though its
   export writes an `ExportDelivery` row, so its verification was unreachable.

### 1.3 Implementation plan (as executed)

1. A single **projection module** (`app/domain/delivery_evidence.py`) that maps allowlisted report
   fields onto a fixed 18-check vocabulary with explicit semantics, and that classifies every check
   as `passed` / `failed` / `warning` / `skipped` / `unavailable` — with `unavailable` (never
   recorded) and `skipped` (cannot apply to this format) as first-class outcomes.
2. Manifest **schema 1.1**: additive `documents[].validation_evidence` + `evidence_summary`, plus a
   "Verification Evidence" section in `DELIVERY_SUMMARY.txt`.
3. A read-only **client evidence endpoint** computed from persisted rows, reusing the existing
   authorization helpers — so it works for packages created before this change.
4. A **handover evidence panel** in the client workspace, with a defensive "not available" state.
5. Tests at three levels (projection unit suite, lifecycle/authorization integration suite,
   frontend component suite) that pin the truth rules rather than a snapshot.

---

## 2. Files and components changed

| File | Nature of change |
| --- | --- |
| `backend/app/domain/delivery_evidence.py` | **new** — the projection: status vocabulary, check rule table, sanitizers, package checks, aggregation |
| `backend/app/services/delivery_service.py` | manifest 1.1 assembly + per-document evidence + summary; evidence helpers; XLIFF sidecar `export_delivery_id` link; client evidence service; two new client-serializer fields |
| `backend/app/api/delivery_routes.py` | new `GET /api/v1/handover/deliveries/{package_id}/evidence` |
| `frontend/src/types/cat.ts` | evidence types + three new handover DTO fields |
| `frontend/src/api/client.ts` | `getClientHandoverDeliveryEvidence` |
| `frontend/src/components/DeliveryAndHandoverViews.tsx` | `DeliveryEvidencePanel`, status labels/badges/descriptions, mounted in the client handover detail |
| `backend/tests/unit/test_delivery_evidence_projection.py` | **new** — 36 tests |
| `backend/tests/integration/test_phase14_delivery_evidence_and_handover.py` | **new** — 11 tests |
| `frontend/src/test/phase14_delivery_evidence_ui.test.tsx` | **new** — 9 tests |
| `docs/phase14-delivery-evidence-and-handover.md` | **new** — this report |
| `docs/release2-enterprise-cat-increment3.md` | manifest schema 1.1 section + example |
| `docs/architecture.md`, `docs/implementation-roadmap.md`, `docs/testing-strategy.md` | evidence layer, Phase 14 entry, L9 test layer |

No filter, parser, export gate, QA rule, migration or infrastructure file was touched. Specialist
format filters remain independent.

---

## 3. Manifest schema 1.1 (and 1.0 compatibility)

### 3.1 What changed

Two additive members; nothing was renamed, removed or re-typed:

* `documents[].validation_evidence` — the sanitized evidence block for that deliverable;
* `evidence_summary` — the aggregate (overall status, document counts, status counts, package-level
  checks, notes).

`schema_version` becomes `"1.1"` for **new** packages. The following are unchanged: every
pre-existing member of the manifest (top-level keys, `project`, `prepared_by`, `recipient`,
`summary`, `documents[]` fields, `supporting_files[]`), the archive layout
(`deliverables/`, `interchange/`, `supporting/`, `delivery_manifest.json`, `DELIVERY_SUMMARY.txt`),
and the manifest endpoint's headers.

### 3.2 Compatibility, both directions

* **1.0 consumers reading a 1.1 manifest:** unknown members are ignored by any JSON consumer that
  reads named fields; nothing they read changed shape. A consumer that *validates against a strict
  1.0 schema with `additionalProperties: false`* would need to relax it — documented below as a
  known limitation rather than hidden.
* **1.1 consumers reading a 1.0 manifest:** the stored manifest of a pre-1.1 package is served
  **verbatim** (it is immutable once delivered) and is *never* re-versioned on read. The client
  serializer reports `manifest_schema_version: "1.0"` and `evidence_available: false`, and the
  evidence endpoint still returns full evidence because it is derived from the persisted export
  rows — not from the manifest. This is asserted by
  `test_stored_schema_1_0_manifest_stays_readable_and_gains_live_evidence`.

### 3.3 Real example (trimmed from a live package)

```json
{
  "schema_version": "1.1",
  "delivery_ref": "DLV-2026-0001",
  "revision_number": 1,
  "package_timestamp": "2026-11-18T11:01:45.579831+00:00",
  "summary": { "document_count": 1, "deliverable_files_count": 1,
               "supporting_files_count": 0, "total_words": 6 },
  "documents": [
    {
      "deliverable_filename": "charter_fa-AF.docx",
      "format": "docx",
      "sha256": "12f825ce84d3ef3396b554004b5760268736b4a9f068a009d93789753dd1fcda",
      "approval": { "decision_id": "…", "approved_by": "Dr. Farhad Rahimi",
                    "approved_at": "2026-11-18T11:01:45.534779+00:00" },
      "validation_evidence": {
        "evidence_schema_version": "1.1",
        "status": "warning",
        "available": true,
        "counts": { "total": 18, "passed": 2, "failed": 0,
                    "warning": 1, "skipped": 7, "unavailable": 8 },
        "checks": [
          { "id": "structure_validated", "category": "structure",
            "label": "Export validation", "status": "passed",
            "summary": "Verified by the format specialist and recorded on the delivery.",
            "recorded_in": ["valid"], "observations": { "valid": true } },
          { "id": "structure_components", "category": "structure",
            "label": "Structural components verified", "status": "passed",
            "summary": "Verified for 32 item(s) in the deliverable.",
            "recorded_in": ["checked_xml_parts", "verified_byte_identical_parts"],
            "observations": { "checked_xml_parts": 16, "verified_byte_identical_parts": 16 } },
          { "id": "structure_catalog", "category": "structure",
            "label": "String catalog structure", "status": "skipped",
            "summary": "This check is not applicable to docx deliverables." },
          { "id": "quality_gate", "category": "quality",
            "label": "Release quality gate", "status": "warning",
            "summary": "No blocking quality issue was outstanding; 3 advisory finding(s) were open at export time.",
            "recorded_in": ["qa_gate", "qa_warnings_count"],
            "observations": { "blocking_issues": 0, "advisory_findings": 3,
                              "segments_evaluated": 3 } }
        ],
        "characteristics": {},
        "provenance": {
          "source": "export_deliveries.validation_json",
          "recorded_at": "2026-11-18T11:01:45.622198+00:00",
          "export_format": "docx"
        }
      }
    }
  ],
  "evidence_summary": {
    "schema_version": "1.1",
    "overall_status": "warning",
    "documents_total": 1,
    "documents_with_evidence": 1,
    "documents_without_evidence": 0,
    "counts": { "total": 19, "passed": 3, "failed": 0,
                "warning": 1, "skipped": 7, "unavailable": 8 },
    "checks": [
      { "id": "package_artifacts_verified", "category": "package",
        "label": "Packaged files re-verified", "status": "passed",
        "summary": "All 1 packaged file(s) were re-hashed against their recorded checksums while the archive was assembled.",
        "observations": { "deliverables": 1, "artifacts_verified": 1 } }
    ]
  }
}
```

`DELIVERY_SUMMARY.txt` inside the same archive now ends with:

```text
Verification Evidence:
----------------------
Manifest schema    : 1.1 (evidence schema 1.1)
Overall status     : WARNING
Documents validated: 1 of 1
1. charter_fa-AF.docx: WARNING (2 verified, 1 warning, 0 failed, 7 not applicable, 8 not recorded)

Checks that are not applicable to a file type, and checks the exporter did not record, are listed
separately in delivery_manifest.json -> documents[] -> validation_evidence. They are never
reported as passed.
```

The export row additionally stores the `qa_gate` record (§4.1.1) alongside the QA counters. It is
internal provenance: the manifest and the API never embed it verbatim — they only use it to decide
whether the quality check may report `passed`.

---

## 4. Evidence provenance and sanitization rules

### 4.1 Provenance

Every block carries `provenance.source = "export_deliveries.validation_json"`,
`recorded_at` (the export row's `created_at`), and `export_format`. Every individual check that
reports an outcome or a count names the persisted field(s) it was derived from in `recorded_in`,
so a reviewer can trace any claim back to a stored column. Checks with nothing recorded carry **no**
`recorded_in` — provenance is never fabricated either.

Evidence is **read at request time from the persisted row**. It is never recomputed from the current
document state, so a delivery's evidence cannot drift after the fact, and it matches what was
verified when the file was produced.

#### 4.1.1 The quality check and why it needs its own record

Quality findings are the one part of the evidence that does **not** live in
`validation_json`: they are counters on the delivery row (`qa_errors_count`,
`qa_warnings_count`). A counter is a *finding count*, and a finding count of zero is ambiguous — it
is equally consistent with "quality was evaluated and nothing was found" and with "quality was never
evaluated for this content". Reporting `passed` from a zero counter therefore asserts something the
database does not say.

The exporters now write an explicit record next to the counters when they compute them:

```json
"qa_gate": {
  "executed": true,
  "source": "export_qa_gate",
  "evaluated_segments": 42,
  "blocking_errors": 0,
  "advisory_warnings": 3
}
```

This is a record of an evaluation that really happened at export time, against exactly the segments
the deliverable was built from (`blocking_errors` is the same value the export gate uses to refuse a
release, and the row counters are now derived from it rather than written as a literal `0`). The
projection accepts it only if the shape validates — unknown `source`, `executed` not `true`, or a
malformed counter rejects the whole record and degrades to `unavailable` rather than to a guess.

Resolution rules for the `quality_gate` check:

| Persisted state | Reported | Why |
| --- | --- | --- |
| recorded blocking findings > 0 (any provenance) | `failed` | a recorded blocking finding is a failure whatever else is missing |
| no blocking findings, recorded advisory findings > 0 (any provenance) | `warning` | a positive finding count is genuine evidence in its own right |
| gate record present, `evaluated_segments` > 0, both counters zero | `passed`, `recorded_in: ["qa_gate"]` | an executed evaluation that recorded nothing |
| gate record present but `evaluated_segments` == 0 | `unavailable` | a gate that evaluated nothing cannot support a pass |
| no gate record, both counters zero (pre-correction rows) | `unavailable`, no `recorded_in` | the delivery stores no evidence that quality was evaluated |

If the row counter and the gate record ever disagree, the **worse** claim wins — the record can
never make a delivery look better than the counters say.

### 4.2 Executed vs persisted vs unavailable

This distinction is the core of the phase and is stated in the API, the manifest and the UI:

| Question | Answer |
| --- | --- |
| Was the check executed? | Only the exporter knows. The platform records what the exporter reported. |
| Is it persisted? | Yes for every check with a `recorded_in` field; that field is in `validation_json`. |
| Was it not executed, or executed and unrecorded? | The platform cannot distinguish these, so it says neither: the check is `unavailable` — "the export pipeline did not record this check for this format". The quality check has an explicit exception mechanism (§4.1.1): a `qa_gate` record proves the evaluation ran, and without one a zero counter is `unavailable`. |
| Does the check not apply to this file type? | `skipped`, with an explicit reason (e.g. target-language declarations for monolingual DOCX). |

`skipped` and `unavailable` are **not outcomes**: they never lift a block, a document or a package
to `passed`, and they are never counted in the `passed` counter. Conversely `overall_status` is
`passed` only if at least one check actually passed and none failed or warned.

### 4.3 Field semantics (why `False` is not automatically a failure)

| Persisted field | Semantics used | Example |
| --- | --- | --- |
| `valid`, `reparse_ok`, `stories_reparse_ok`, `skeleton_verified`, `placeholders_verified`, `preserved_metadata_verified`, `structure_inventory_equal`, `unit_inventory_verified`, `resource_structure_verified`, `source_texts_unchanged`, `source_sha256_unchanged`, `source_pdf_immutable_verified`, `deterministic_*`, `all_designmap_hrefs_resolve`, `mimetype_first_and_stored`, `unchanged_entry_payloads_and_metadata_match`, `skeleton_tampering_checked`, … | **outcome flag** — `True` passed, `False` failed | `valid: true` → passed |
| `catalog_structure_verified` | **conditional** — only evaluated for `.xcstrings` | `false` on `.strings` → `skipped`, not failed |
| `changed_export_byte_identical` | **not a check** — the exporters document it as "never claimed" | never reported as a check at all |
| `no_op_byte_identical` / `byte_identical_noop` / `byte_identical` / `no_op` | **export property** — `False` on a translated export is expected | surfaced as `characteristics.zero_change_export` |
| `raw_compressed_streams_preserved`, `utf8_bom_preserved`, `header_language_updated`, `template_promoted_to_po`, `had_bom` | **property / conditional** | not reported as checks |
| `protected_units_untouched`, `locked_segments_untouched`, `translated_values_verified`, `checked_xml_parts`, `rewritten_contents`, … | **count** — presence proves the check ran; zero is a valid result | `passed`, "Verified with zero affected items" |
| `qa_errors_count` / `qa_warnings_count` (row columns, not the report) | **findings count** — > 0 → `failed` / `warning`; 0 alone is *not* a pass | 3 open findings → `warning`; 0/0 without a gate record → `unavailable` |
| `qa_gate` (report key written by the exporter) | **provenance record** — validated, never displayed raw; its presence is what allows `passed` | `evaluated_segments: 42` → `passed`, `recorded_in: ["qa_gate"]` |
| Everything else | **not read at all** | — |

### 4.4 Sanitization

Only an allowlisted set of report fields is ever read. Values are projected through type-checked
sanitizers (`bool`, bounded `int`, `str` matching `^[A-Za-z0-9][A-Za-z0-9 ._:+/-]{0,118}$` with
`<`, `>`, quotes and control characters rejected). Concretely, the following **never** leave the
server:

* any source or target segment text (the projection never reads a text field);
* internal package part paths (`modified_parts`, `rewritten_stories`, `Stories/…`, `word/document.xml`);
* skeleton part filenames inside `target_language_gate` (`part`) — only `declared`/`canonical` locale
  values and the count are surfaced;
* structural inventories and alias path lists (`txlf_inventory`, `materialized_alias_paths`,
  `severed_alias_paths`, `languages`);
* exporter-internal identifiers and prose (`validator`, `reason`, `format`, `source_pdf_sha256`);
* free-form `normalization_notes` — only the closed token vocabulary
  (`untouched_bytes_preserved_verbatim`, `value_spans_only_modified`, `bom_preserved`,
  `encoding_preserved:*`) survives;
* stack traces, SQL, credentials, `object_key`s, `organisation_id`s, `export_delivery_id`s and the
  raw `validation_json` document itself.

Tests assert these exclusions against payloads produced by a document whose segment text and
internal notes are sentinels
(`test_client_evidence_contains_no_confidential_or_internal_content`).

---

## 5. Client API

### 5.1 Endpoint

```http
GET /api/v1/handover/deliveries/{package_id}/evidence
```

Read-only by construction: the path only accepts `GET` (other verbs return `405`, asserted in
`test_evidence_endpoint_is_read_only`). There is no write path for evidence anywhere in the API.

### 5.2 Authorization model

Reused, not reinvented:

1. `require_roles(actor, {"client", "admin", "pm"}, …)` — linguists are outside the handover surface.
2. The package is loaded with `organisation_id == actor.organisation_id`, so another tenant's package
   is indistinguishable from a missing one (`404`, no existence leak).
3. `is_client_authorized_for_package(...)` — org manager, or the designated recipient, or a member of
   `ProjectClientMembership` for the package's project (the same helper the existing handover detail
   and download routes use).
4. Package state must be one of `ready`, `delivered`, `acknowledged`, `revised` — the handover detail
   contract.

Evidence is fetched per request; no caching layer is introduced and no cross-request state exists.

### 5.3 Response (trimmed)

```json
{
  "delivery_ref": "DLV-2026-0001",
  "revision_number": 1,
  "title": "Sample",
  "status": "delivered",
  "project_name": "Doc Sample",
  "source_locale": "en-US",
  "target_locale": "fa-AF",
  "delivered_at": "2026-11-18T11:01:45.662617+00:00",
  "acknowledged_at": null,
  "manifest_schema_version": "1.1",
  "evidence_schema_version": "1.1",
  "overall_status": "warning",
  "summary": {
    "evidence_schema_version": "1.1",
    "overall_status": "warning",
    "documents_total": 1,
    "documents_with_evidence": 1,
    "documents_without_evidence": 0,
    "counts": { "total": 19, "passed": 3, "failed": 0, "warning": 1,
                "skipped": 7, "unavailable": 8 }
  },
  "package": {
    "filename": "DLV-2026-0001_Doc Sample_fa-AF.zip",
    "sha256": "8af2e7cb08938ffd62ddc4268a6a606a4b651f9c7dcf2a4cde18dae2fd228363",
    "size_bytes": 37986,
    "checks": [
      { "id": "package_archive_verified", "category": "package",
        "label": "Handover archive integrity", "status": "passed",
        "summary": "Archive sealed with 1 verified deliverable(s); their checksums are re-verified on every download.",
        "observations": { "package_sha256": "8af2…8363", "package_size_bytes": 37986,
                          "deliverables": 1 } }
    ]
  },
  "documents": [
    {
      "deliverable_id": "76a222e7-…",
      "document_name": "charter.docx",
      "deliverable_filename": "charter_fa-AF.docx",
      "file_format": "docx",
      "source_locale": "en-US",
      "target_locale": "fa-AF",
      "sha256": "12f825ce…fcda",
      "size_bytes": 36646,
      "approved_revision_no": 1,
      "evidence": { "evidence_schema_version": "1.1", "status": "warning", "available": true,
                    "reason": null,
                    "counts": { "total": 18, "passed": 2, "failed": 0,
                                "warning": 1, "skipped": 7, "unavailable": 8 },
                    "provenance": { "source": "export_deliveries.validation_json",
                                    "recorded_at": "2026-11-18T11:01:45.622198+00:00",
                                    "export_format": "docx" } }
    }
  ],
  "notes": ["Evidence summarises the verification the export pipeline performed and recorded…"],
  "read_only": true
}
```

The full block per document contains `checks[]` (all 18 with `id`, `category`, `label`, `status`,
`summary`, optional `recorded_in`, optional `observations`), `categories[]` (grouped with their own
status and counts), and `characteristics` (sanitized export properties).

`deliverable_id` is the same identifier the handover detail already exposes as
`deliverables[].id`; no new internal identifier is introduced.

### 5.4 Preserved contracts

`GET /api/v1/handover/deliveries`, `…/{id}`, `…/{id}/acknowledge`,
`GET /api/v1/delivery-packages`, `…/{id}`, `…/{id}/manifest`, `…/{id}/download`,
`/api/v1/reports/deliveries` and `/api/v1/documents/{id}/lifecycle` keep their responses. The only
additions are three opt-in fields on the handover package DTO —
`manifest_schema_version`, `evidence_available`, `evidence_url` — and they are populated for every
role that could already read the DTO.

---

## 6. Frontend behaviour

`DeliveryEvidencePanel` (in `DeliveryAndHandoverViews.tsx`) is mounted in the client handover detail,
immediately above the deliverables table, so a client reads "what was verified" next to "what I am
downloading".

| Element | Behaviour |
| --- | --- |
| Headline status | Badge + plain-language sentence from `describeEvidenceOverall`; only `passed` gets the green success badge |
| Manifest/evidence version + delivery timestamp | Always visible, including for 1.0 packages |
| Per-deliverable block | Filename, format, revision, language pair, status badge, and the counter line `N verified · N advisory · N failed · N not applicable · N not recorded` |
| Recorded checks | Listed individually with icon + text label (`Verified`, `Advisory`, `Failed`) — colour is never the only signal |
| Not-performed checks | Collapsed `<details>` ("Checks not performed for this file type (n)"), each labelled `Not applicable` or `Not recorded` |
| No evidence | Explicit "no linked export validation record…" message and an `unavailable` headline — never a green state |
| Legacy 1.0 package | An explanatory banner: the stored manifest has no evidence summary, the evidence below is read from the recorded export validation |
| Load failure / unauthorized | Banner "Verification evidence not available" and an `unavailable` headline; the rest of the handover page still works |
| Accessibility | `<section aria-labelledby>`, semantic list per document, native `<details>` (keyboard operable), `data-status` attributes for tests, text labels for every status |

The panel validates the payload shape before rendering and degrades to the unavailable state, so a
malformed or older response can never be displayed as evidence.

---

## 7. Test evidence (executed)

All commands were run from the repository root unless noted; the backend virtualenv was rebuilt from
scratch for this milestone.

```bash
# projection unit suite
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/unit/test_delivery_evidence_projection.py -o addopts="" -q

# lifecycle + authorization integration suite
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/integration/test_phase14_delivery_evidence_and_handover.py -o addopts="" -q

# full backend suite
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests -o addopts="" -q

# migrations (no new migration; chain must still verify)
./scripts/verify_migrations.sh

# frontend
cd frontend && npm run typecheck && npm test && npm run build
```

| Suite | Result |
| --- | --- |
| `test_delivery_evidence_projection.py` | **45 passed** |
| `test_phase14_delivery_evidence_and_handover.py` | **14 passed** |
| `phase14_delivery_evidence_ui.test.tsx` | **10 passed** |
| Full backend suite | **1712 passed, 1 skipped** (see §10) |
| Frontend `typecheck` / `test` / `build` | clean / **72 passed, 3 skipped** / **built** (see §10) |

### 7.1 What the tests deliberately pin

**Manifest** — 1.0 members still present with unchanged shape; 1.1 evidence serialization; stored
1.0 packages served verbatim and not re-versioned; missing and partial evidence; passed/failed/
warning/skipped/unavailable all reachable; deterministic output for identical input; sanitization
and confidential-data exclusion; package-level checks; ZIP-embedded manifest and README agreeing
with the endpoint.

**API/authorization** — authorized client 200; same-org un-granted client 403; cross-tenant 404 (no
existence leak); linguists denied; anonymous denied; unknown package 404; cross-project package 403;
read-only (405 for POST/PUT/PATCH/DELETE, repeated reads byte-identical); stable response contract
(exact key sets); displayed evidence equals persisted evidence
(`test_displayed_evidence_matches_persisted_export_validation` compares the manifest block, the API
block and the DB row field by field).

**No fabrication** — `test_unrecorded_checks_are_never_reported_as_passed` asserts that for a DOCX
deliverable the unrecorded checks are `unavailable` **and carry no `recorded_in`**, while the
format-inapplicable ones are `skipped`; `test_missing_validation_evidence_is_reported_as_unavailable`
asserts that unlinking the export row yields `available: false`, `reason_code: "no_export_record"`,
zero checks and zero passed counts; `test_evidence_never_claimed…` semantics are also covered at
unit level (`test_missing_report_yields_unavailable_and_never_passed`,
`test_empty_report_does_not_upgrade_to_passed`,
`test_unknown_only_report_still_yields_no_passed_check_from_that_field`).

**Quality provenance (the correction)** — a zero-valued, non-authoritative error counter cannot
produce `passed` (`test_zero_counters_without_gate_record_are_unavailable_not_passed`); absent QA
execution evidence yields `unavailable` (`test_missing_qa_execution_evidence_yields_unavailable`,
`test_quality_check_is_unavailable_when_the_gate_record_is_absent`); malformed, foreign-sourced or
`executed: false` records are rejected rather than trusted
(`test_malformed_or_unexecuted_gate_record_is_rejected`); a gate that evaluated zero segments cannot
pass; a genuinely recorded warning stays `warning` and a genuinely recorded failure stays `failed`
(`test_recorded_warning_stays_a_warning_without_gate_provenance`,
`test_recorded_failure_stays_a_failure_without_gate_provenance`); a disagreement between the row
counter and the gate record resolves to the worse claim
(`test_gate_record_never_downgrades_a_recorded_finding`); only an executed, successful, non-empty
evaluation produces `passed` (`test_quality_counters_map_to_passed_warning_and_failed`); missing
evidence cannot raise the verdict
(`test_missing_quality_evidence_does_not_raise_the_overall_verdict`). At lifecycle level,
`test_quality_gate_evidence_is_recorded_by_the_export_and_matches_the_row` proves the persisted
counters equal the gate record and that manifest, API and database agree, and
`test_a_recorded_quality_warning_survives_without_gate_provenance` proves a real advisory finding is
still reported when the provenance record is missing.

**Frontend** — all five statuses rendered distinctly; an unrecorded quality check is never rendered
green; partial evidence; empty evidence; legacy 1.0 banner; load-failure state; refetch on package
change; GET-only; native `<details>` keyboard interaction; text (not colour-only) status.

---

## 8. Security and tenant isolation

* No new authentication or authorization primitive: the endpoint composes the existing
  `require_roles`, org filter and `is_client_authorized_for_package`.
* Cross-tenant access returns `404` (the package is resolved inside the actor's organisation), so the
  endpoint does not confirm the existence of another tenant's deliveries.
* Evidence is derived from `export_deliveries` rows loaded with an explicit
  `organisation_id == pkg.organisation_id` filter — a defence-in-depth check even though the item
  rows are already org-scoped.
* No confidential document content, internal notes, reviewer comments, file paths, artefact object
  keys or raw validation payloads can reach the response (allowlist + typed sanitizers + tests with
  sentinel strings).
* The endpoint is read-only; a client cannot alter evidence, and no API path exists that writes
  `validation_json` after the fact.
* No new infrastructure, storage, cache or third-party call is involved; nothing is written to any
  staging or production environment.

---

## 9. Known limitations and deferred work

**L1 — Deeper per-family evidence needs exporter work, not projection work.** Because the projection
never invents evidence, a DOCX delivery currently reports 8 checks as *not recorded* (for example
placeholder re-verification and source-hash equality at export). The honest fix is for the Office
exporters to record those checks in their own `validation_report` — a small, per-family change that
this phase deliberately did not make (it would touch specialist filters for a reporting concern).
Deferred to a follow-up; the UI already renders such fields automatically once they appear, because
the projection is keyed by field name.

**L2 — Strict 1.0 schema validators.** A consumer validating the manifest against a schema with
`additionalProperties: false` must accept the two new members. All other 1.0 consumers are
unaffected; documented rather than worked around.

**L3 — XLIFF sidecars previously carried no evidence link.** Fixed here by linking the interchange
export's own `ExportDelivery` row (`export_delivery_id` is now populated instead of hard-coded
`None`). Packages created before this change keep `NULL` and correctly report `unavailable` with
`reason_code: "no_export_record"` — the truthful state, since no link was stored.

**L4 — Evidence is a snapshot, not a live re-verification.** It describes what was verified when the
deliverable was produced. Download-time SHA-256 verification is separate and is described by the
package-level check, not by the document block.

**L5 — One evidence block per packaged file.** Segment-level QA findings are summarised as counts
(blocking / advisory). Per-finding detail stays in the review workspace, where it belongs; exposing
individual findings to a client would leak linguistic working notes.

**L6 — No external audit export.** A signed, downloadable evidence bundle (e.g. a JSON-LD or
ASN-style attestation) is a plausible next step, but it is not implemented and nothing in the API
claims to be one.

**L7 — The quality verdict describes what the export gate evaluated, not the whole QA suite.** The
`qa_gate` record covers the persisted quality state of the exported segments (blocking findings
outstanding, advisory findings open) at export time. It does not attest that every QA rule was
individually run against the final content, and it does not carry per-rule results — the platform
does not persist a QA-run manifest, and this phase did not invent one. Deliveries created before
the correction carry no `qa_gate` record and therefore report their quality check as
`unavailable`, which is the accurate statement.

**L8 — `qa_errors_count` is recorded, not recomputed at read time.** The projection reads the
persisted counters and the gate record; it never re-queries segments. That is intentional (evidence
must not drift), and it means a delivery whose row was hand-edited outside the application would
report the edited values — the same trust boundary as every other persisted evidence field.

---

## 10. Executed verification results

Run in the development sandbox on the Phase 14 branch; the pull request names the reviewed commit
SHA. Python 3.11, SQLite test databases, Node/Vite as configured in the repository. Nothing below is
inferred: every number is copied from the command that produced it. The full backend suite and the
frontend suite were both re-run after the last source change to the branch.

| Command | Result |
| --- | --- |
| `pytest backend/tests -o addopts="" -q` (full suite) | **1712 passed, 1 skipped**, 1 warning, 434.17s |
| `pytest backend/tests/unit/test_delivery_evidence_projection.py` | **45 passed** |
| `pytest backend/tests/integration/test_phase14_delivery_evidence_and_handover.py` | **14 passed** |
| `./scripts/verify_migrations.sh` | **PASSED** — forward + rollback + re-upgrade, head `0028_apple_localization_format` (unchanged; no migration added) |
| `npm run typecheck` | clean (strict `tsc --noEmit`) |
| `npm test` | **15 files passed, 1 skipped; 72 tests passed, 3 skipped** |
| `npm run build` | **built in 4.08s** — the >500 kB chunk warning is pre-existing |
| `ruff check` on the new module + new suites | **0 findings** |

Baseline for the two pre-existing files that were touched, measured on the same commit pair:

| File | `ruff check` before (`0b4c97f`) | after |
| --- | --- | --- |
| `backend/app/services/delivery_service.py` | 12 | **12** (no new finding) |
| `backend/app/api/delivery_routes.py` | 38 | **40** — +2, both the repo's existing `B008` (function call in argument default) pattern from the `Depends(...)` signature, identical to every other route module |

The full-suite delta versus the pre-milestone baseline is **+59 tests, 0 regressions**: 1653 passed /
1 skipped before this branch, 1712 passed / 1 skipped at the reviewed commit. Of those, 47 cases came
with the milestone and 12 with the quality-provenance correction (9 projection + 3 lifecycle).
The single skip is the same long-standing conditional skip, unrelated to delivery.

**Not executed, and not claimed:** no `.docx`/`.xlsx`/`.pptx` was opened in Microsoft Office or
LibreOffice; no Docker OCR run; no staging or production deployment; no Vercel preview interaction
beyond CI's existing build. Evidence correctness for those paths rests on the exporters' persisted
records and on the projection tests, not on a live client review.

**CI:** recorded on the pull request (lint, backend, migrations, frontend, build). The PR is held
open and unmerged by instruction; merge state is not part of this report.

### 10.1 Pre-existing failures (not caused by this branch)

The backend CI job went red after an upstream **`pypdf` 7.1.1** release landed between two runs of
the same branch. `backend/pyproject.toml` allows `pypdf>=5.0.0,<8.0.0`, so CI resolved 7.1.1 while
the version verified minutes earlier had resolved 7.1.0.

Evidence gathered:

| Observation | Result |
| --- | --- |
| `pytest tests/security/test_pdf_stream_filter_guard.py` on this branch, `pypdf` 7.1.0 | **101 passed** |
| same file on this branch, `pypdf` 7.1.1 | **56 failed, 45 passed** |
| same file on **pristine `main` (`0b4c97f`)**, `pypdf` 7.1.1 | **56 failed, 45 passed** — identical |
| Phase 14 suites under `pypdf` 7.1.1 | **59 passed** (unaffected) |

Root cause: `app/security/pdf_guard.py` subclasses pypdf's `ContentStream` and overrides
`_read_inline_image`. 7.1.1 moved inline-image parsing to a module-level
`read_inline_image(content_stream=…)` and stopped calling the method, while changing the return
contract. The guard's override is therefore no longer used, and the caller raises
`KeyError: 'payload_offset'`, which the guard maps to `PDF_MALFORMED` — so any PDF containing an
inline image is rejected, legitimate or not. The failing tests are exactly the inline-image and
PDF-ingestion suites (`test_pdf_stream_filter_guard.py`, `test_phase4_tiered_pdf_and_ocr.py`).

This is a dependency-compatibility defect in the PDF security filter on `main`, not a delivery-evidence
defect, and it is **not fixed here**: the guard is a security control, and changing either it or the
dependency contract is out of scope for this phase. Recommended follow-up (separate PR): adapt
`_StrictInlineContentStream` to the 7.1.1 hook, or pin `pypdf<7.1.1` until that work lands.
