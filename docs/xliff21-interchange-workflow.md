# OASIS XLIFF 2.1 Specialist Bilingual Workflow

Upload an OASIS **XLIFF 2.1** bilingual interchange file (`.xlf`/`.xliff`) → inspect its
`file`/`group`/`unit`/`segment`/`ignorable` structure and its ITS / Change Tracking structures →
translate and QA the CAT segments → export a validated XLIFF 2.1 deliverable that keeps the
original skeleton, notes, original data, inline codes, module/vendor extensions, ITS standoff
content, Change Tracking records and namespace declarations.

XLIFF 2.1 (OASIS Standard, **13 February 2018**) is implemented as a **version-dispatched
profile** over the merged XLIFF 2.0 engine:

| Layer | Location | What is version-specific |
| --- | --- | --- |
| Standards / dialect rules | `backend/app/filters/xliff21/dialect.py` | root contract, `xs:language`, `xml:lang` agreement, ITS Module, Change Tracking |
| Profile (stats, warnings, capability) | `backend/app/filters/xliff21/profile.py` | 2.1 statistics keys, preservation warnings, capability matrix |
| Import / export entry points | `backend/app/filters/xliff21/{parser,exporter}.py` | thin wrappers that pass `PROFILE_21` to the shared engine |
| Shared 2.x engine (unchanged behaviour) | `backend/app/filters/xliff2/{profile,parser,exporter,inline,signature,dialect}.py` | traversal, identities, inline engine, structural inventory |

This is **not** an alias and **not** a version-string change: the 2.1-only constraints, the ITS
Module validation, the Change Tracking refusal rules and the version-exact dispatch are real,
tested behaviour. The shared parts are shared *because the standard says the core grammar did
not change* — see §1.

---

## 1. Verified specification profile (evidence base)

Primary evidence: the **OASIS Standard XLIFF Version 2.1, 13 February 2018**
(`https://docs.oasis-open.org/xliff/xliff-core/v2.1/os/xliff-core-v2.1-os.html`) together with
its normative validation artifacts (`schemas/xliff_core_2.0.xsd`, `schemas/its.xsd`,
`schemas/itsm.xsd`, `schemas/change_tracking.xsd`, `schemas/xliff_core_2.1.sch`). Every rule
below was read from that package, not inferred from a namespace declaration, and is reproduced
against synthetic fixtures in `backend/tests/fixtures/xliff21_factory.py`.

### 1.1 Why a namespace check cannot detect 2.1

* §1.3 / "Declared XML Namespaces": the 2.1 core namespace **is**
  `urn:oasis:names:tc:xliff:document:2.0`. It is identical to 2.0's.
* Appendix C ("Summary of Changes"): the 2.1 changes "haven't affected the core namespace … or
  the XLIFF Core [XML Schema]". The 2.1 OS package ships the *same* `xliff_core_2.0.xsd`.
* That core XSD declares `<xs:attribute name="version" use="required"/>` with **no type and no
  enumeration**, so the XSD does not constrain `@version` either — a `version="2.2"` document is
  still XSD-valid against it. `@version` is fixed only by prose (§4.3.1.42) and by the
  conformance clause.
* The published 2.1 Schematron (`xliff_core_2.1.sch`) asserts **nothing** about `@version`
  (verified against the file), so version rules cannot be delegated to it.

**Consequence (implemented).** Version is decided by an *exact, allow-listed string comparison*
on the **validated root QName** (`{urn:oasis:names:tc:xliff:document:2.0}xliff` +
`@version == "2.1"`). Never by the file extension, never by a namespace declaration, never by a
prefix/range test (`"2.1"` is not matched by `"2.10"`, and `"2.2"` never falls through).

**The comparison is against the raw attribute value** — no `strip()`, no case folding, no
normalisation — in **both** layers that decide it: the detector's dispatch and
`xliff21.dialect.validate_root` (which the parser and the exporter also run). Whitespace-padded
spellings such as `" 2.1 "`, `"2.1 "` and `" 2.1"` are therefore **rejected**, not silently
trimmed into acceptance, with `XLIFF21_VERSION_UNSUPPORTED` (`reason:
"version_has_surrounding_whitespace"`) and the raw value preserved verbatim in the diagnostics
(`declared_version_raw`; the trimmed form is recorded separately as `declared_version_trimmed`
purely so the defect is diagnosable). A padded 2.1 is deliberately **not** reported through the
2.0 profile either — it is not an unsupported 2.0 version, it is an inexact 2.1 declaration.

### 1.2 What 2.1 actually changed (and what it did not)

| 2.1 change (Appendix C) | Evidence | Decision here |
| --- | --- | --- |
| **Advanced Validation methods** (Schematron + NVDL driver) | `xliff_core_2.1.sch`, NVDL in the OS package | The document-level constraints those artifacts express **are implemented** (see §1.3). The Schematron/NVDL *processors* are **not executed** — this is stated in `stats.xliff21.capability_profile.advanced_validation` (`…schematron_and_nvdl_not_executed`) |
| **Native support for ITS 2.0** (new ITS Module) | §5.9, `its.xsd`, `itsm.xsd`, `its.sch` | Structurally validated + counted + preserved **verbatim**; data categories are **not interpreted** (no inheritance, no `its:annotatorsRef` resolution, no native-format round-trip) |
| **Change Tracking demoted to an informative extension** | §5.6; §1.3 lists the namespace as **NOT XLIFF-defined** | Validated for its documented shape; preserved verbatim; revision semantics **not interpreted**; never converted into CAT state |
| **`srcLang`/`trgLang` now typed `xs:language`** (core-XSD bug fix) | 2.1 core XSD | Enforced (`XLIFF21_LANGUAGE_TAG_INVALID`) — 2.0 accepted any string |
| **Restored omitted `xml:lang` constraint on `<source>`** | §4.2.2.12 | Enforced: an explicit `xml:lang` must equal the document language (`XLIFF21_LANGUAGE_DECLARATION_MISMATCH`) |
| Everything else in the core grammar | Appendix C: "the practical workings of the XLIFF Core hasn't been affected" | Inherited unchanged from the merged 2.0 engine (traversal, identities, inline codes, `state`/`subState`, skeleton/notes/originalData preservation, structural inventory) |

### 1.3 The 2.1-only constraints that are enforced

1. **`trgLang` is REQUIRED iff a `<target>` exists** (§4.2.2.1). Import refuses
   `XLIFF21_TARGET_LANGUAGE_REQUIRED` when targets exist without `trgLang`; export refuses to
   *create* a target in a target-less document (a zero-change byte copy of such a document is
   still allowed — nothing is written). The converse is *not* enforced: `trgLang` without targets
   is schema-valid and must not be rejected.
2. **`xs:language` lexical space** on `srcLang`, `trgLang` and every ITS language attribute
   (`XLIFF21_LANGUAGE_TAG_INVALID`).
3. **`xml:lang` agreement** on `<source>`/`<target>` after the platform's single BCP-47
   canonicalisation (`app.domain.identifiers.canonicalize_bcp47`) — no second normaliser.
4. **ITS Module structure and references** (§5.9.11/§5.9.12):
   * `<its:locQualityIssues>`: parent `<unit>` only, `xml:id` required, ≥1
     `<its:locQualityIssue>`, each with ≥1 of `locQualityIssueType`/`locQualityIssueComment`;
   * `<its:provenanceRecords>`: parents `<file>`/`<group>`/`<unit>`, `xml:id` required, ≥1
     `<its:provenanceRecord>`, each with ≥1 of the twelve provenance attributes;
   * records occur only inside their container and carry no foreign-namespace attributes;
   * `its:locQualityIssuesRef` on `<mrk>`/`<sm>` must resolve to a `locQualityIssues` of the
     **same `<unit>`**; `its:provenanceRecordsRef` on inline elements to the innermost unit, and
     on `<file>`/`<group>`/`<unit>` to that element or an ancestor;
   * `its:version`, when present, must be `"2.0"` (§5.9.12); the attribute is **optional**;
   * unknown elements in the ITS namespace are refused (`its_unknown_element`) rather than
     silently preserved as if they were ITS.
5. **`xml:id` uniqueness across the document** (`XLIFF21_DUPLICATE_XML_ID`).
6. **Change Tracking shape** (§5.6.4): only `changeTrack > revisions > revision > item`,
   `revisions/@appliesTo` and `item/@property` required, unknown `ctr:` elements refused
   (`XLIFF21_CHANGE_TRACKING_INVALID`).
7. **2.2 is never accepted here, and never downgraded.** A root in
   `urn:oasis:names:tc:xliff:document:2.2` handed to the 2.1 parser →
   `XLIFF21_CORE_NAMESPACE_UNSUPPORTED`; `@version="2.2"` under the shared 2.0/2.1 namespace →
   `XLIFF2_VERSION_UNSUPPORTED` (the shared version gate, message listing `["2.0","2.1"]`).
   *Detection* routes a 2.2-namespace document to its own dedicated profile
   ([xliff22-interchange-workflow.md](xliff22-interchange-workflow.md)) since that milestone; it
   is never silently parsed as 2.0 or 2.1.

### 1.4 The Change Tracking namespace discrepancy (handled, not resolved)

The standard's §5.6.2 and the shipped `change_tracking.xsd` both define
`urn:oasis:names:tc:xliff:changetracking:2.0`; the only occurrence of
`urn:oasis:names:tc:xliff:changetracking:2.1` is a stray `<sch:ns>` declaration inside
`xliff_core_2.1.sch`. Rather than pick a winner, **both spellings are treated as extension
content** (validated for shape, preserved verbatim, never interpreted), and the unrecognised
`:2.1` spelling additionally raises the `xliff21.undefined_change_tracking_namespace` warning so
the discrepancy is visible in the import report.

---

## 2. Requirement → implementation → test (evidence table)

| # | 2.1 requirement / risk | Implementation decision | Test coverage |
| --- | --- | --- | --- |
| 1 | Namespace is shared with 2.0, so dispatch must not use it alone (§1.3) | `detector._detect_xliff21_package` reached only when root QName is the 2.x core ns **and** `@version == "2.1"` exactly | `test_xliff21_workflow.py::test_xliff21_detection_uses_declared_version_in_the_shared_namespace`, `…::test_xliff21_a_2_0_document_is_not_imported_as_2_1`; `test_xliff21_import_security.py::test_xliff21_rejects_version_and_namespace_confusion` |
| 2 | 2.0 must not be weakened | `PROFILE_20` is the default of every shared entry point; 2.0 statistics/warnings unchanged; 2.0 diagnostics untouched | `test_xliff2_workflow.py` (28) + `test_xliff2_import_security.py` (55) unchanged and green; `…::test_xliff21_a_2_0_document_still_uses_the_2_0_profile` |
| 3 | No accidental 2.1 acceptance by the 2.0 path | 2.0 root validator still requires `"2.0"` exactly and is re-run by the 2.0 parser (it never trusts the detector) | `test_xliff2_import_security.py::test_xliff2_profile_still_refuses_a_2_1_document` |
| 4 | No accidental 2.2 acceptance | 2.2 core namespace handed to the 2.1 parser → `XLIFF21_CORE_NAMESPACE_UNSUPPORTED` (detection routes it to the dedicated 2.2 profile); `@version="2.2"` → `XLIFF2_VERSION_UNSUPPORTED` | `test_xliff21_import_security.py::test_xliff21_2_2_namespace_refusal_is_actionable`, `…[version_22_xliff21]`, `test_xliff2_import_security.py::test_xliff2_unsupported_version_error_is_actionable` |
| 5 | Prefix variation | only namespace URIs are compared, never prefixes | `test_xliff21_workflow.py::test_xliff21_prefix_variation_is_accepted` |
| 6 | `trgLang` iff targets (§4.2.2.1) | import refusal + export guard that runs **before** any target is written; zero-change byte copy still allowed | `test_xliff21_workflow.py::test_xliff21_export_refuses_to_create_a_target_without_trg_lang`; security `[trg_lang_missing_with_target_xliff21]` |
| 7 | `xs:language` on `srcLang`/`trgLang` | `validate_language_tag` (no rewriting) | security `[invalid_language_tag_xliff21]`, `[invalid_target_language_tag_xliff21]`, `[itsm_bad_lang_xliff21]` |
| 8 | Restored `xml:lang` constraint (§4.2.2.12/13) | equality after `canonicalize_bcp47`, attribute never rewritten | security `[xml_lang_mismatch_source_xliff21]`, `[xml_lang_mismatch_target_xliff21]`; accepted case `test_xliff21_workflow.py::test_xliff21_xml_lang_agreement_is_accepted` |
| 9 | ITS patterns validated, counted, preserved (§5.9) | `validate_its_tree` inventory: containers/records/inline+structural attributes/refs/namespaces/`xml:id`s/orphans | `test_xliff21_workflow.py::test_xliff21_its_structures_are_counted_and_preserved`, `…::test_xliff21_its_attributes_survive_a_changed_export`; 9 ITS refusals in the security suite |
| 10 | ITS must not be over-claimed | `capability_profile.its_module == "structurally_validated_preserved_not_interpreted"`; a preservation warning states exactly that | `test_xliff21_workflow.py` (same tests assert the capability string and the warning) |
| 11 | Change Tracking is an informative extension | shape validation + preservation + `capability_profile.change_tracking`, never mapped to CAT state | `test_xliff21_workflow.py::test_xliff21_change_tracking_is_preserved_but_not_interpreted`; 4 CT refusals in the security suite |
| 12 | 2.0 modules keep `…:2.0`; a `…:metadata:2.1` namespace is **not** a module | `PROFILE_21.module_namespaces` = 2.0 map + ITS/ITSM only; anything else is vendor/extension content | `test_xliff21_workflow.py::test_xliff21_metadata_2_0_module_and_undefined_2_1_namespace_differ` |
| 13 | `state`/`subState` semantics unchanged | inherited 2.0 gating (`initial` never imported; only approved subStates) | `test_xliff21_workflow.py::test_xliff21_state_and_substate_gating` |
| 14 | Protected content must never be written | inherited `translate="no"` protection, verified through an export attempt with a supplied translation | `test_xliff21_workflow.py::test_xliff21_protected_content_is_preserved_and_not_translated`; security `…::test_xliff21_translate_no_units_are_never_written` |
| 15 | Zero-change export byte-identical incl. BOM/declaration | shared no-op path returns the original bytes | `test_xliff21_workflow.py::test_xliff21_zero_change_export_is_byte_identical` (5 documents incl. BOM); security `…::test_xliff21_bom_and_declaration_survive_a_zero_change_export` |
| 16 | Changed export rewrites only authorised content and is proven structurally | shared exporter + `document_inventory`/`diff_structures` re-parse, plus 2.1 re-validation of the skeleton | `…::test_xliff21_changed_export_rewrites_only_targets`, `…::test_xliff21_inventory_tracks_its_and_change_tracking_hashes`; security `…::test_xliff21_export_refuses_tampered_its_content`, `…::test_xliff21_export_refuses_to_drop_its_containers`, `…::test_xliff21_export_refuses_a_skeleton_that_is_no_longer_2_1` |
| 17 | Deterministic output | no clock/randomness/dict-order dependence | `…::test_xliff21_repeated_export_is_deterministic` |
| 18 | Re-import keeps identity and content | shared `natural_key`/ordinal identity | `…::test_xliff21_reimport_after_changed_export_keeps_identity` |
| 19 | Fail closed on XML attacks (DTD/entities, size, depth, encoding) | shared `archive_guard`/`safe_xml_fromstring` boundary | security `…::test_xliff21_rejects_doctype_and_external_entities`, `…entity_expansion_bomb`, `…malformed_xml`, `…excessive_nesting`, `…oversized_document`, `…utf16_encoded_payload` |
| 20 | Refusals are typed, actionable and leave **no partial DB records** | typed `XLIFF21_*` codes; API 4xx before persistence | security `…::test_xliff21_api_upload_refusal_leaves_no_partial_records` (5 payloads, asserts 0 documents/versions/segments), `…::test_xliff21_rejected_upload_does_not_block_a_valid_one` |
| 21 | Diagnostics must not mislabel the version | shared-engine codes are relabelled at the 2.1 boundary; 2.1-authored messages keep their own wording | asserted by every security test (`"XLIFF 2.0" not in message`, `xliff_profile == "2.1"`) |
| 22 | Bounded resource use | 2.1 reuses `max_xliff2_units/segments/group_depth` + the new `max_xliff21_its_items` | `…::test_xliff21_its_item_limit_is_enforced`; shared 2.0 limit tests still green |
| 23 | Honest capability declarations | `xliff21` in health `documents` + `interchange`; Tier-2 visual rendering `unsupported` in backend **and** sidecar; `canonical_extension=".xlf"` | `…::test_xliff21_health_and_capability_declarations`; `test_phase3_visual_rendering_sidecar.py` parity test |
| 24 | Delivery format, migration, PG16 safety | `0025_xliff21_format` extends `ck_deliveries_format` only; downgrade guard; job type unchanged (`export_document`) | `test_postgresql16_security_and_migrations.py::test_pg16_migration_0025_xliff21_constraint_and_downgrade_guard`; `…::test_xliff21_api_upload_translate_export_delivery` |
| 26 | Whitespace-padded `@version` must not be trimmed into acceptance | raw comparison in `detector` dispatch + `xliff21.dialect.validate_root` (parser and exporter both re-validate); raw value preserved in diagnostics; padded 2.1 never reported as a 2.0 problem | `test_xliff21_import_security.py::test_xliff21_rejects_whitespace_padded_version_at_detection` (`" 2.1 "`, `"2.1 "`, `" 2.1"`), `…::test_xliff21_profile_validation_rejects_padded_version_directly`, `…::test_xliff21_export_refuses_a_padded_version_skeleton`, `…::test_xliff21_exact_version_is_still_accepted` |
| 25 | Frontend format mapping | `NativeDocumentFormat` union, `.xlf` extension, label `XLIFF 2.1 (.xlf)` (never collapsing into 2.0/1.2) | `frontend/src/test/multiformat_workspace_ui.test.tsx` |

---

## 3. Dispatch rules (`version` wins, namespace confirms)

```
root QName {urn:oasis:names:tc:xliff:document:2.0}xliff     (raw @version, untrimmed)
├── @version == "2.0"  → detected_format "xliff2",  filter_id "xliff2-core-v1"  (PROFILE_20)
├── @version == "2.1"  → detected_format "xliff21", filter_id "xliff21-core-v1" (PROFILE_21)
├── @version == " 2.1 " / "2.1 " / " 2.1"
│                      → XLIFF21_VERSION_UNSUPPORTED, reason
│                        "version_has_surrounding_whitespace"
│                        (raw value kept in `declared_version_raw`; never trimmed into 2.1,
│                         never reported as an unsupported 2.0 version)
├── @version == "2.2"  → XLIFF2_VERSION_UNSUPPORTED (supported_versions ["2.0","2.1"])
└── anything else      → XLIFF2_VERSION_UNSUPPORTED
root QName {urn:oasis:names:tc:xliff:document:2.2}xliff
                     → the dedicated XLIFF 2.2 profile (never this one); the 2.1 parser
                       refuses it directly with XLIFF21_CORE_NAMESPACE_UNSUPPORTED
root QName {urn:oasis:names:tc:xliff:document:1.2}xliff  → the XLIFF 1.2 filter (unchanged)
```

Only the exact byte sequence `2.1` selects the 2.1 profile. The 2.0 filter's own historical
handling of its `@version` is deliberately untouched: this correction tightens the 2.1 contract
and changes no XLIFF 2.0 behaviour.

Routing happens on the **validated root**, after the XML security boundary, and before any
content is read. `xliff2` and `xliff21` deliberately share the media type
(`application/xliff+xml`) and the `.xlf` extension — the registered XLIFF media type and the
canonical extension are format-level facts, so the honest discriminator is the `format` key plus
the declared version, not a fabricated MIME type.

---

## 4. Import contract

| Area | Handling |
| --- | --- |
| Structure | `file` → (`group`…) → `unit` → `segment`/`ignorable`, identical content model to 2.0 |
| Identity | `file_key_for`/`unit_key_for`/`segment_key_for`; one node per `<unit>`, one segment per `<segment>` (ignorables never consume ordinals) |
| Languages | `srcLang` must equal the project source after canonicalisation (warning when it differs, as in 2.0); `trgLang` compared with the project target for target carry-over |
| Inline codes | `cp`/`ph`/`pc`/`sc`+`ec`/`mrk`/`sm`+`em`, `dataRef*` resolution, pairing, nesting, `subFlows`, `equiv`, `copyOf` — inherited unchanged (`g`/`ph` tagged text + unit-scoped tag registry) |
| `state`/`subState` | closed vocabulary `initial|translated|reviewed|final`; `initial` targets are never imported; a non-approved `subState` blocks carry-over |
| Targets | imported only when the structural/placeholder/tag inventory matches the source, the language matches and the state is importable; otherwise a warning, never a guess |
| Protected content | `translate="no"` on `<unit>`/`<mrk>` is honoured (never segmented, never exported into) |
| Notes / originalData / skeleton | validated for identifiers, preserved verbatim |
| ITS | validated, counted (`its_loc_quality_issues`, `its_*_records`, `its_inline_attributes`, `its_structural_attributes`, `its_standoff_refs`, `its_namespaces`, `xml_ids`, `orphan_standoff_containers`) and preserved |
| Change Tracking | shape-validated, counted (`change_tracking_elements`, `undefined_change_tracking_namespaces`) and preserved |
| Modules / vendor | 2.0 module namespaces and vendor namespaces preserved; classified into `its_module_namespaces`, `change_tracking_extension_namespaces`, `unsupported_modules`, `vendor_namespaces` |

Statistics are exposed under exactly one key (`stats["xliff21"]`) so a 2.1 import can never be
mistaken for a 2.0 one; `stats["xliff21"]["capability_profile"]` is the machine-readable
statement of what was interpreted versus merely preserved.

## 5. Export contract

* **Zero change** → the uploaded bytes are returned untouched (`no_op_byte_identical: true`),
  BOM and XML declaration included.
* **Changes** → only the affected `<target>` content and the owning `<segment state>`
  (`subState` is dropped when the state changes, per §4.3.1.31) are rewritten. A changed export
  is **not** claimed to be byte-identical; it is proven structurally: the output is re-parsed,
  re-validated against the 2.1 document constraints, and compared to the source inventory
  (`structure_inventory_equal`, per-`<source>` SHA-256, foreign-content digests for ITS/CT/module
  content, target attribute snapshots). Any divergence aborts with
  `EXPORT_PACKAGE_VALIDATION_FAILED` instead of shipping a doubtful file.
* **Refusals**: writing a target into a target-less 2.1 document
  (`EXPORT_RECONSTRUCTION_FAILED`, `missing_attribute="trgLang"`), an unrepresentable tag, a
  missing source counterpart, a skeleton that is no longer a valid 2.1 document.
* **Deterministic**: the same document + the same translations produce identical bytes.
* `version="2.1"` is never normalised to `"2.0"`.

### Honest limitations

* ITS data categories are **not interpreted** (no inheritance resolution, no
  `its:annotatorsRef` dereferencing, no locale-filter-based selection, no native-format mapping,
  no LQI authoring UI). Only structural validation, statistics and verbatim preservation.
* Change Tracking revision semantics are **not interpreted** (no accept/reject, no revision
  rendering); the structures are preserved so an external tool still sees them.
* The Schematron/NVDL processors are **not executed**; the constraints they express were
  implemented in code (see §1.3) but this is not a general-purpose Schematron engine.
* 2.0 modules other than ITS (`matches`, `glossary`, `fs`, `metadata`, `resourcedata`,
  `sizerestriction`, `validation`) are preserved, not interpreted.
* `target/@order` is validated and preserved but **never applied** (no reordering), exactly as
  in the 2.0 workflow.
* XLIFF 2.2 is implemented by its own dedicated profile
  ([xliff22-interchange-workflow.md](xliff22-interchange-workflow.md)) with its own core
  namespace; nothing of it is interpreted here.

## 6. Security boundary

The 2.1 path reuses the audited XML boundary (`backend/app/security/archive_guard.py`):
UTF-8 text documents only, Doctype/DTD and any entity declaration refused, bounded bytes and
depth, no network access, no XInclude, no XSLT. Adversarial coverage: wrong/missing version,
2.0-vs-2.1-vs-2.2 confusion, prefix variation, DTD/external entities, entity expansion, excessive
depth/size, UTF-16 payloads, duplicate/malformed identifiers, invalid references, malformed
inline content, invalid ITS/CT structures and namespace confusion, protected-content writes,
skeleton tampering and skeleton loss, BOM/declaration integrity. Every refusal is a typed
`CatDomainError` with a stage, an HTTP status and structured diagnostics, and an upload that
fails leaves **no** document/version/model/segment rows behind.

## 7. Platform integration

* Detection: `SUPPORTED_DOCUMENT_FORMATS` += `xliff21`; media type `application/xliff+xml`;
  canonical extension `.xlf`.
* Filter registry: `parse_document_package` / `reconstruct_document_package` branch on
  `detected_format == "xliff21"` (lazy imports; no import cycles).
* Diagnostics: 11 typed codes — `XLIFF21_NAMESPACE_MISMATCH`, `XLIFF21_VERSION_UNSUPPORTED`,
  `XLIFF21_CORE_NAMESPACE_UNSUPPORTED`, `XLIFF21_MALFORMED`, `XLIFF21_LANGUAGE_TAG_INVALID`,
  `XLIFF21_LANGUAGE_DECLARATION_MISMATCH`, `XLIFF21_TARGET_LANGUAGE_REQUIRED`,
  `XLIFF21_ITS_INVALID`, `XLIFF21_DUPLICATE_XML_ID`, `XLIFF21_CHANGE_TRACKING_INVALID`,
  `XLIFF21_LIMIT_EXCEEDED`. Shared-core violations keep their shared `XLIFF2_*` code (one
  taxonomy per rule) but are re-labelled as XLIFF 2.1 at the boundary and stamped
  `xliff_profile="2.1"`.
* Config: `max_xliff21_its_items` (default 5 000); unit/segment/group-depth ceilings are the
  existing `max_xliff2_*` limits (one limit system, not two).
* Delivery: migration `0025_xliff21_format` extends `ck_deliveries_format` only; the job type
  stays `export_document`. Downgrade fails closed while any `xliff21` delivery exists.
* API/health: `xliff21` in `supported_formats_v1.documents` and in `interchange`
  (`XLIFF 2.1 (OASIS XLIFF 2.1, 2018; core + ITS/Change-Tracking preservation)`).
* Preview: Tier-1 structural preview; Tier-2 visual rendering `unsupported` in both
  `visual_preview_service` and `sidecar/tmu_render_sidecar/capability_matrix.py` (a bilingual
  container has no page geometry — no page preview is fabricated).
* Frontend: `NativeDocumentFormat` includes `xliff21`, `.xlf` mapping, label `XLIFF 2.1 (.xlf)`.

## 8. Test recipe and results

```bash
# 2.1 workflow (import → edit → export → re-import, ITS/CT preservation, capability, API)
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/integration/test_xliff21_workflow.py -o addopts="" -q
# 2.1 adversarial / security
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/security/test_xliff21_import_security.py -o addopts="" -q
# 2.0 non-regression (must stay green, assertions unchanged)
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/integration/test_xliff2_workflow.py \
  backend/tests/security/test_xliff2_import_security.py -o addopts="" -q
# Live PostgreSQL 16 (0001..0025 + every constraint/downgrade guard)
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/postgres -o addopts="" -q
./scripts/verify_migrations.sh
backend/.venv/bin/python scripts/verify_pg16_migrations.py /tmp/pg16-migrations.xml
# Frontend
cd frontend && npx tsc --noEmit && npx vitest run && npx vite build
```

| Suite | Result |
| --- | --- |
| `backend/tests/integration/test_xliff21_workflow.py` | **25 passed**, 0 failed |
| `backend/tests/security/test_xliff21_import_security.py` | **73 passed**, 0 failed |
| `backend/tests/integration/test_xliff2_workflow.py` + `backend/tests/security/test_xliff2_import_security.py` | **83 passed**, 0 failed (2.0 unchanged) |
| `backend/tests/postgres` (live PostgreSQL 16) | **19 passed**, 0 failed (includes the new `0025` case) |
| `scripts/verify_migrations.sh` (SQLite forward → base → head) | **PASSED**, head `0025_xliff21_format` |
| full backend suite (`backend/tests`, incl. PostgreSQL 16) | **1259 passed, 1 skipped**, 0 failed (the single skip is the pre-existing `test_mt_argos_real_engine.py` optional-extra skip) |
| frontend `tsc --noEmit` / `vitest run` / `vite build` | clean / **62 passed, 3 skipped** / built |
| `ruff check` on every new & touched 2.1 module | clean |

Skips are reported as skips, never as passes: the single backend skip is the pre-existing
`test_mt_argos_real_engine.py` optional-extra skip, and the three frontend skips are pre-existing.

## 9. Deferred / out of scope

* **XLIFF 2.2 is out of scope for *this* workflow** (new core namespace, enumerated
  `@version`): the 2.1 parser refuses it with a typed diagnostic rather than accepting or
  downgrading it. It is implemented separately — see
  [xliff22-interchange-workflow.md](xliff22-interchange-workflow.md).
* ITS data-category interpretation, Change Tracking accept/reject, Schematron/NVDL execution,
  `.xlf`-package (zip) variants, and any vendor-specific 2.1 profile.
* No production/staging access, no deployment and no data migration is part of this workflow.

## 10. References

* OASIS XLIFF 2.1 OS: <https://docs.oasis-open.org/xliff/xliff-core/v2.1/os/xliff-core-v2.1-os.html>
* XLIFF 2.1 OS schemas: `…/v2.1/os/schemas/{xliff_core_2.0.xsd,its.xsd,itsm.xsd,change_tracking.xsd,xliff_core_2.1.sch}`
* OASIS XLIFF 2.0 workflow: [`docs/xliff2-interchange-workflow.md`](./xliff2-interchange-workflow.md)
* XLIFF 1.2 / SDLXLIFF / memoQ / Phrase / TXLF workflows: `docs/{xliff,sdlxliff,mqxliff,mxliff,txlf}-*-workflow.md`
* PostgreSQL 16 verification: [`docs/POSTGRESQL_16_VERIFICATION_AND_CI.md`](./POSTGRESQL_16_VERIFICATION_AND_CI.md)
