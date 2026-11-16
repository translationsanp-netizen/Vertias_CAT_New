# OASIS XLIFF 2.0 Interchange Workflow (post-v1 format track)

Upload an OASIS **XLIFF 2.0** bilingual interchange file (`.xlf`/`.xliff`) → inspect its
`file`/`group`/`unit`/`segment`/`ignorable` structure → translate and QA the CAT segments →
export a validated XLIFF 2.0 deliverable that keeps the original skeleton, notes, original
data, inline codes, module/vendor extensions and namespace declarations.

XLIFF 2.0 is implemented as a **dedicated filter** (`backend/app/filters/xliff2/`) with its own
dialect, inline, signature, parser and exporter modules. It never routes through the generic
XLIFF 1.2 filter (`backend/app/filters/xliff/`, see `docs/xliff-interchange-workflow.md`), the
SDLXLIFF filter (`backend/app/filters/sdlxliff/`, see `docs/sdlxliff-trados-workflow.md`) or
the XLIFF 1.2 audit-exchange exporter (`backend/app/interchange/xliff.py`). Those three paths
are unchanged by this milestone and are covered by non-regression tests.

**Why a separate filter (verified, not assumed).** XLIFF 2.0 is a different standard, not a
version bump: the translation unit is `<unit>` → `<segment>` (plus `<ignorable>`), groups nest
arbitrarily, the inline vocabulary is `cp`/`ph`/`pc`/`sc`+`ec`/`mrk`/`sm`+`em` (no
`bpt`/`ept`/`bx`/`ex`/`it`/`et`/`x`/`g`), `<ph>` is *always empty*, and the per-segment state
lives on `<segment state="…" subState="…">` with the closed vocabulary
`initial|translated|reviewed|final`. Reusing the 1.2 walker would collapse multi-segment units
and mis-key identity; reusing the SDLXLIFF `mrk mtype="seg" mid="N"` identity would invent
segments that do not exist in 2.0.

---

## 1. Verified specification profile

Evidence base: the OASIS Standard **XLIFF Version 2.0, 05 August 2014**
(`https://docs.oasis-open.org/xliff/xliff-core/v2.0/os/xliff-core-v2.0-os.html`), its element
and attribute tables (§4.2, §4.3), and the OASIS XLIFF European Master Best-Practice material
on `state`/`subState`. Every rule below is reproduced against synthetic fixtures in
`backend/tests/fixtures/xliff2_factory.py`; nothing is inferred from the file extension.

### Root and envelope

```xml
<?xml version="1.0" encoding="utf-8"?>
<xliff xmlns="urn:oasis:names:tc:xliff:document:2.0" version="2.0"
       srcLang="en-US" trgLang="fa-AF">
  <file id="f1" original="report.docx">
    <skeleton href="original/report.docx"/>          <!-- optional, preserved verbatim -->
    <notes><note id="n1">File note</note></notes>
    <group id="g1" name="Chapter one">
      <unit id="u1" name="title">
        <notes><note id="n2">Unit note</note></notes>
        <originalData><data id="d1">&lt;b&gt;</data></originalData>
        <segment id="s1" state="translated">
          <source>Hello <pc id="1" dataRefStart="d1" dataRefEnd="d1">world</pc></source>
          <target>سلام <pc id="1">دنیا</pc></target>
        </segment>
        <ignorable id="i1"><source> </source></ignorable>
      </unit>
    </group>
  </file>
</xliff>
```

Accepted: root `xliff` in exactly `urn:oasis:names:tc:xliff:document:2.0` (any prefix — only
the URI is compared), `version="2.0"`, mandatory `srcLang`, optional `trgLang`.

**Not accepted:** the XLIFF 1.0/1.1/1.2 namespaces (those are 1.x documents — the 1.2 filter
handles 1.2 and rejects the rest), `version` values other than `2.0` (2.1/2.2 are rejected
rather than partially interpreted: `XLIFF2_VERSION_UNSUPPORTED`), a missing/empty `srcLang`,
DTD/entity declarations, malformed XML and payloads beyond the XML size/depth limits.

This milestone implements the **XLIFF 2.0 core** specification only. It does **not** claim
XLIFF 2.x support in general.

### Element and attribute scope

| Element | Attributes honoured | Content model enforced |
| --- | --- | --- |
| `xliff` | `version`, `srcLang`, `trgLang` | 1+ `file`; module/vendor children preserved |
| `file` | `id` (required), `original`, `canResegment`, `translate`, `srcDir`, `trgDir`, `xml:space` | `skeleton`? `notes`? then `unit`/`group`+ |
| `group` | `id` (required), `name`, `canResegment`, `translate`, `srcDir`, `trgDir`, `type`, `xml:space` | nested `group`/`unit` |
| `unit` | `id` (required), `name`, `canResegment`, `translate`, `srcDir`, `trgDir`, `type`, `xml:space` | `notes`? `originalData`? then `segment`/`ignorable`+ (≥1 `segment`) |
| `segment`/`ignorable` | `id` (optional), `canResegment`, `state`, `subState`, `xml:space` | exactly one `source`, then 0–1 `target` |
| `source`/`target` | `dir`, `xml:space` | text + core inline elements |
| `originalData`/`data` | `data@id` (required), `dir`, `xml:space` | `data`+ |
| `notes`/`note` | `note@id` (unique in enclosing `notes`) | preserved verbatim |

`yes`/`no` flags and `xml:space` values are validated; an invalid value is a typed
`XLIFF2_MALFORMED`, never silently defaulted.

### Identity model

| Level | Key | Uniqueness enforced |
| --- | --- | --- |
| file | `file/@id` | unique within `<xliff>` (`XLIFF2_DUPLICATE_ID`) |
| group | `group/@id` | unique within `<file>` |
| unit | `"<file id>#u:<unit id>"` | unique within `<file>` |
| segment/ignorable | `"<unit key>/seg:<id>"` / `"…/ign:<id>"`, falling back to the document-order ordinal when `segment/@id` is absent | ids unique within `<unit>` (one scope shared with inline ids) |
| CAT segment ordinal | position of the `<segment>` inside its `<unit>` (ignorables never consume an ordinal) | — |

Import and export derive keys with the same functions (`app/filters/xliff2/dialect.py`), so
import → edit → export → re-import keeps `natural_key` stable (proved by
`test_xliff2_identity_is_deterministic_across_repeated_imports` and the API re-import test).

### Inline vocabulary (2.0 semantics only)

| Element | 2.0 meaning | CAT representation | Export behaviour |
| --- | --- | --- | --- |
| `cp` | a Unicode code point (`hex`, required; always empty) | standalone `phN`, protected text = the character | source element cloned verbatim |
| `ph` | placeholder, **always empty**; original data via `dataRef` | standalone `phN` | source element cloned verbatim |
| `pc` | paired code whose content sits between start/end | pair `gN`…`</gN>` | rebuilt from the recorded attribute snapshot |
| `sc`+`ec` | start/end markers; `ec/@startRef` → `sc/@id` | pair `gN`…`</gN>` | `<sc …/>` + content + `<ec …/>`, original attributes |
| `mrk` | annotation span (translatable) | pair `gN`…`</gN>` | rebuilt from the recorded attribute snapshot |
| `mrk translate="no"` | protected span | standalone `phN` (content never enters the text) | source element cloned verbatim |
| `sm`+`em` | annotation start/end markers; `em/@startRef` → `sm/@id` | pair `gN`…`</gN>` | `<sm …/>` + content + `<em …/>` |

Validated on import (all fail closed): required `id`s, id uniqueness inside the unit, id reuse
rules (target inline elements **must** reuse their source counterpart's ids and may not invent
new ones), `startRef` presence and pairing, crossing markers, unclosed markers, `cp/@hex`
scalar validity, `dataRef`/`dataRefStart`/`dataRefEnd` resolvability against the unit's
`<originalData>`, non-empty `<ph>` content and nested markup inside `<ph>`.

---

## 2. Compatibility matrix

### 2.1 Supported and verified (modelled, editable, round-trip tested)

| Structure | Import | Export | Evidence |
| --- | --- | --- | --- |
| Root namespace + `version="2.0"` + `srcLang`/`trgLang` | `detected_format="xliff2"`, `filter_id=xliff2-core-v1` | root preserved verbatim | `test_xliff2_detection_uses_validated_root_not_extension` |
| `x:` prefix with the correct URI | accepted (URI-only comparison) | prefix preserved | `test_xliff2_prefix_variant_is_accepted` |
| Multiple `<file>` | one part per file, key = `file/@id` | unchanged | `test_xliff2_structure_groups_units_segments_and_ignorables` |
| Nested `<group>` (to `max_xliff2_group_depth`) | traversed, group path stored in the unit locator | unchanged | same test |
| `<unit>` with several `<segment>`s | one CAT segment per `<segment>`, ordinal = document order | only affected targets rewritten | `test_xliff2_changed_export_preserves_skeleton_and_is_deterministic` |
| `<ignorable>` | **not** a segment; inline structure validated, content preserved | untouched | `test_xliff2_structure_groups_units_segments_and_ignorables` |
| `segment/@id` optional | ordinal-based key when absent | unchanged | `test_xliff2_minimal_document_and_optional_segment_id` |
| `state`/`subState` | mapped to platform status (§3) | written for rewritten segments only; stale `subState` cleared | `test_xliff2_target_carry_over_states`, `test_xliff2_export_clears_stale_substate_when_state_changes` |
| Full core inline vocabulary | mapped to platform tags with a per-unit `TagSpec` registry | re-emitted from the source elements / attribute snapshots | `test_xliff2_inline_vocabulary_is_preserved_and_typed` |
| `<originalData>`/`<data>` | `data` ids validated, `dataRef`s resolved | verbatim | `test_xliff2_notes_original_data_modules_and_vendor_extensions` |
| `<notes>`/`<note>` (file + unit) | validated ids, exposed as context | verbatim | same test |
| `<skeleton>` | counted and reported | verbatim | same test |
| `translate="no"` on file/group/unit | protected inventory node, no segments | untouched | `test_xliff2_protected_units_and_mrk_spans` |
| `<mrk translate="no">` | protected placeholder (content never translatable) | source element cloned verbatim | same test |
| RTL targets (`ps-AF`, `fa-AF`, `ar`) | imported and preserved character-for-character | byte-identical when unchanged | `test_xliff2_rtl_targets_are_preserved_verbatim` |

### 2.2 Preserved but not interpreted

| Structure | What happens |
| --- | --- |
| Optional modules — `metadata`, `glossary`, `matches`, `fs`, `resourcedata`, `changetracking`, `sizerestriction`, `validation` (`urn:oasis:names:tc:xliff:<name>:2.0`) | Preserved verbatim; reported with `xliff2.unsupported_module_preserved`. Never parsed into segments, never rewritten. |
| Unknown vendor namespaces (`other:*`) on `xliff`/`file`/`unit`/`segment`/`ignorable` | Preserved verbatim; reported with `xliff2.vendor_extension_preserved`. Namespace declarations survive the export (verified by inventory comparison). |
| `<skeleton>` | Preserved; the original (non-XLIFF) format is never reconstructed |
| `<notes>`/`<note>` bodies | Preserved; exposed as context only |
| `subFlows`/`subFlowsStart`/`subFlowsEnd` | Attribute values preserved; sub-flow content is **not** modelled as separate segments (reported with `xliff2.sub_flows_not_interpreted`) |

### 2.3 Explicitly unsupported and safely rejected (fail closed)

| Structure | Diagnostic |
| --- | --- |
| XLIFF 1.x namespace on a `.xlf` upload | `UNSUPPORTED_FORMAT_V1` (1.2 filter) / `XLIFF2_NAMESPACE_MISMATCH` (export) |
| `version` ≠ `2.0` (e.g. 2.1/2.2) | `XLIFF2_VERSION_UNSUPPORTED` |
| Missing `srcLang` | `XLIFF2_MALFORMED` |
| DTD / external entity | `XML_ENTITY_OR_DTD_DISALLOWED` |
| Malformed XML, depth/size limits | `XML_MALFORMED`, `XML_DEPTH_EXCEEDED`, `XML_PART_TOO_LARGE` |
| Missing `file`/`group`/`unit`/`data` id; duplicate id in its scope; missing `<source>`; two `<target>`s; `<target>` before `<source>`; unit without `<segment>`; invalid `state`/`subState`/flags | `XLIFF2_MALFORMED`, `XLIFF2_DUPLICATE_ID` |
| Core element outside the 2.0 model (`<trans-unit>`, `<body>`, `<metadata>` in the core namespace…) | `XLIFF2_UNSUPPORTED_STRUCTURE` |
| Inline element outside the 2.0 vocabulary (`g`, `bpt`, `x`, `it`…), vendor/mixed-namespace inline markup, nested markup inside `<ph>`, non-empty `<ph>` | `XLIFF2_UNSUPPORTED_INLINE` / `XLIFF2_INLINE_MALFORMED` |
| Missing/duplicate inline id, dangling `startRef`, crossing `sc`/`ec` or `sm`/`em`, unclosed marker, missing `startRef` | `XLIFF2_INVALID_REFERENCE`, `XLIFF2_INLINE_MALFORMED` |
| `dataRef*` naming no `<data>` of the unit | `XLIFF2_INVALID_REFERENCE` |
| Unit/segment/group ceilings | `XLIFF2_LIMIT_EXCEEDED` |

A rejected document never produces a partially imported file and never an HTTP 500: every case
above is a typed `CatDomainError` with a stage, HTTP status, recovery hint and diagnostics
(`tests/security/test_xliff2_import_security.py`, 38 tests).

---

## 3. Target carry-over policy (`origin='import'`)

A `<target>` shipped in the file becomes revision 1 only when **all** of these hold; otherwise
it stays untouched in the source bytes (the skeleton export never rewrites it) and a warning
explains why.

| Condition | Result |
| --- | --- |
| `trgLang` equals the project target (canonical BCP-47) | required |
| `trgLang` missing | not imported (`xliff2.target_language_missing`, `targets_language_skipped`) |
| `trgLang` different from the project target | not imported (`xliff2.target_language_mismatch_ignored`, `targets_language_skipped`) |
| `srcLang` different from the project source | imported, plus `xliff2.source_language_mismatch` (the project locale stays authoritative for QA/segmentation) |
| Unit not `translate="no"` | required (protected content is never imported as work) |
| `state` ∈ `translated`/`reviewed`/`final` | imported |
| `state="initial"` (or absent), or an approved state with **no** `<target>` content | not imported (`xliff2.target_state_not_imported`, `xliff2.state_without_target`) |
| `subState` marking draft/rejected/work-in-progress (either half of `prefix:sub-value`) | not imported (`xliff2.target_substate_not_approved`) |
| Target inline codes reuse the source ids exactly, ids resolvable, placeholder content identical, tag multiset/pairing valid | required, else `xliff2.target_rejected_structural` |
| Target uses unsupported/foreign inline markup | not imported |

State ↔ platform status (import):

| XLIFF 2.0 `state` | Platform status | Imported |
| --- | --- | --- |
| absent / `initial` | `untranslated` | no |
| `translated` | `translated` | yes |
| `reviewed` | `reviewed` | yes |
| `final` | `confirmed` | yes |
| `draft` (platform-only status) | — | never produced by import |

Export mapping for a **rewritten** segment: `translated|draft → translated`,
`reviewed → reviewed`, `confirmed|locked → final`, `untranslated → initial`. A stale
`subState` is deleted when the state is written (the specification requires writers that change
`state` to update or remove `subState`). Segments whose text did not change keep their original
`state`/`subState` verbatim, so a no-op export is a no-op.

---

## 4. Export model, guarantees and honest limitations

The uploaded file **is** the skeleton; export re-parses it and rewrites only the `<target>`
content of segments that carry an active translation, plus their `<segment state>`.

**Guaranteed (tested):**

1. **Zero-change export is byte-for-byte identical** to the upload — including a UTF-8 BOM and
   the original XML declaration — because the original bytes are returned untouched when no
   target needs to change (`validation.no_op_byte_identical = true`).
2. **Structural fidelity of changed exports** is verified by re-parsing the output and
   comparing a deterministic inventory (`app/filters/xliff2/signature.py`): namespace
   declarations, file/group/unit/segment/ignorable keys, structural attributes, `notes` /
   `originalData` / `skeleton` presence, module and vendor element hashes, and a SHA-256 of
   **every** `<source>` subtree. Any divergence aborts with
   `EXPORT_PACKAGE_VALIDATION_FAILED`. Each rewritten target is re-extracted and compared to
   the expected translation.
3. **Deterministic**: exporting the same document twice yields identical bytes.
4. **Fail closed**: a tag that cannot be rebuilt, a placeholder whose source counterpart is
   missing, or a target whose inline content is unreadable aborts the export with
   `EXPORT_RECONSTRUCTION_FAILED` before anything is written.
5. **Malformed markup is never normalized**: placeholders (`ph`, `cp`, `mrk translate="no"`)
   are re-emitted by cloning the exact source element; paired codes are re-emitted with the
   attribute snapshot recorded at import.

**Not claimed (documented limitations):**

- **Changed exports are not byte-identical.** lxml re-serialization normalizes the XML
  declaration quoting/encoding case, namespace-declaration order and empty-element spacing.
  The zero-change path is the only byte-exact path; changed exports are verified
  *structurally* (`changed_export_byte_identical = false` is reported, deliberately).
- **Only rewritten segments get a new `state`.** A confirmation without a text change is not
  propagated (the file's own state is left alone), the same conservative policy as SDLXLIFF.
- **Optional modules are preserved, not interpreted.** `metadata`, `glossary`, `matches`,
  `fs`, `resourcedata`, `changetracking`, `sizerestriction` and `validation` content can never
  drive import, export or QA decisions in this milestone.
- **`subFlows` are not segmented.** Codes referencing sub-flows are preserved with their
  attributes but the referenced content is not modelled as separate segments.
- **Skeleton reconstruction is out of scope.** A `<skeleton>` is preserved, never used to
  regenerate the original non-XLIFF document.
- **`translate="no"` content is preserved, not inspected.** Protected units are validated for
  core structure only; their inline content is carried verbatim and reported as not
  interpreted.
- **No CAT-tool-side re-validation is claimed.** Opening the export in a third-party XLIFF 2.0
  editor (Trados/MemoQ/XTM/Okapi/translate5…) is an **external preflight step**, exactly like
  InDesign preflight for IDML. Only the matrix above is claimed, and only where tests prove it.

### Preflight before handing a file to an external 2.0 tool

1. Confirm the partner accepts XLIFF **2.0** (not 2.1/2.2) and the core profile only.
2. Re-open the exported file in the target tool and check unit/segment counts and states.
3. If the partner needs module content (`metadata`, `its:`, `glossary`) interpreted, treat that
   as out of scope: it is preserved byte-for-byte but not translated.
4. Files containing `subFlows`, crossing inline codes, or vendor inline markup are rejected at
   import by design — do not attempt to work around this with hand-edited XML.

---

## 5. Security boundaries

- UTF-8 only; UTF-16/BOM-mismatch is rejected (`TEXT_ENCODING_INVALID`).
- No DTDs, no external/internal entities, no XInclude (`XML_ENTITY_OR_DTD_DISALLOWED`).
- XML size (`max_single_xml_bytes`) and depth (`max_xml_depth`) limits precede parsing.
- Structural ceilings: `max_xliff2_units` (per file), `max_xliff2_segments` (segments +
  ignorables per document) and `max_xliff2_group_depth` → `XLIFF2_LIMIT_EXCEEDED`.
- Id collisions and dangling references are rejected rather than resolved by guessing.
- Foreign/module content is preserved and reported; it never silently enters the CAT model.
- No staging/production database, no external service and no vendor content is used by the
  tests: every fixture is synthetic and generated in memory.

---

## 6. Platform integration

| Layer | Change |
| --- | --- |
| Detector (`app/filters/detector.py`) | `.xlf`/`.xliff` → root QName + namespace + `version` decide `xliff` (1.2) vs `xliff2` (2.0); 2.0 root is re-validated (`srcLang`, version) with `filter_id=xliff2-core-v1` |
| Registry (`app/filters/registry.py`) | `parse_xliff2_document` / `reconstruct_xliff2_document` dispatch (lazy imports) |
| Diagnostics (`app/domain/diagnostics.py`) | 9 new `XLIFF2_*` codes |
| Limits (`app/config.py`) | `max_xliff2_units=100_000`, `max_xliff2_segments=200_000`, `max_xliff2_group_depth=32` |
| Delivery (`app/services/document_service.py`) | `xliff2 → export_document` job type; delivery `export_format="xliff2"`, extension `.xlf` |
| Migration | `0021_xliff2_format` extends `ck_deliveries_format` with `'xliff2'` (mirrors `0019`/`0020`; downgrade fails closed while XLIFF 2.0 deliveries exist; `ck_jobs_type` untouched). Verified on live PostgreSQL 16 by `test_pg16_migration_0021_xliff2_constraint_and_downgrade_guard` (step-wise `0020 → 0021`, accept/reject behaviour, downgrade guard, re-upgrade). Both CI jobs assert the head revision `0021_xliff2_format`, and `scripts/verify_pg16_migrations.py` fails the step if the suite skipped or the 0020/0021 tests are missing |
| Capability matrices | `xliff2` added to `app/services/visual_preview_service.py` and `sidecar/tmu_render_sidecar/capability_matrix.py` as `unsupported` (Tier-1 only); parity test now covers 15 formats |
| Preview | Tier-1 structural description (units/segments/ignorables/states/inline codes); **no** Tier-2 visual rendering is advertised |
| Health | `/api/v1/health` advertises `xliff2` in `supported_formats_v1.documents` and `xliff2 (OASIS XLIFF 2.0 core, 2014)` in the interchange list |
| Frontend | `frontend/src/types/cat.ts`: `NativeDocumentFormat` member, `.xlf` extension resolution, export label `XLIFF 2.0 (.xlf)` (distinct from `XLIFF 1.2 (.xlf)`) |

---

## 7. Test recipe

```bash
cd backend
.venv/bin/python -m pytest tests/integration/test_xliff2_workflow.py -q          # 23 tests
.venv/bin/python -m pytest tests/security/test_xliff2_import_security.py -q      # 38 tests
# Non-regression of the existing interchange filters:
.venv/bin/python -m pytest tests/integration/test_xliff_interchange_workflow.py \
    tests/security/test_xliff_import_security.py \
    tests/integration/test_sdlxliff_workflow.py \
    tests/security/test_sdlxliff_import_security.py -q
# Live PostgreSQL 16 migration chain (0001 -> 0021_xliff2_format) and both downgrade guards:
.venv/bin/python -m pytest -v tests/postgres/test_postgresql16_security_and_migrations.py
# SQLite forward/rollback/re-upgrade, asserted against the expected head revision:
cd .. && ./scripts/verify_migrations.sh
```

Fixtures (synthetic only, `backend/tests/fixtures/xliff2_factory.py`): minimal 2.0 document,
multi-file + nested groups + ignorables, the full inline vocabulary, `state`/`subState`
variants, RTL (`ps-AF`/`fa-AF`/`ar`), protected units and `<mrk translate="no">`, notes +
`originalData` + `metadata` module + vendor namespace + `<skeleton>`, BOM and prefixed-root
variants, and adversarial shapes (wrong namespace/version, missing `srcLang`, duplicate/missing
ids, dangling `startRef`, crossing/unclosed markers, dangling `dataRef`, vendor inline markup,
1.2 inline vocabulary, non-empty `ph`, unsupported core elements, unit without segment, target
before source, two targets, invalid state/subState, deep groups, many units, DTD/XXE,
malformed XML).

---

## 8. Deferred

- XLIFF 2.1 / 2.2 (they are different versions with new core attributes; not partially
  interpreted here).
- Interpretation of the optional modules (`metadata`, `glossary`, `matches`, `changetracking`,
  `validation`, `sizerestriction`, `fs`, `resourcedata`).
- `subFlows` modelling as separate segments.
- Reconstruction of the original non-XLIFF document from `<skeleton>`.
- Import/export of XLIFF 2.0 *packages* (project packages / `.xliff` bundles).
