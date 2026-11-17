# SDLXLIFF Specialist Workflow (SDL Trados Studio) — Post-v1 Format Track

Production-quality **SDLXLIFF** support: upload the bilingual file SDL Trados Studio
works with (`.sdlxliff`) → inspect its Studio structure → translate/QA the CAT segments →
export a validated SDLXLIFF that Studio can reopen with the same segmentation, the same
inline codes and the same vendor metadata.

SDLXLIFF is implemented as a **dedicated filter** (`backend/app/filters/sdlxliff/`) that
extends — and never modifies — the generic OASIS XLIFF 1.2 filter
(`backend/app/filters/xliff/`, see `docs/xliff-interchange-workflow.md`). The two filters
share platform primitives (tagged-text model, `TagSpec` registry, placeholder protection,
segment builder, export summary/validation contracts) but not their vendor parsing.

**Why a separate filter (verified, not assumed):** SDLXLIFF is XLIFF 1.2 *plus* SDL
semantics that the generic filter would destroy. The generic filter models one segment per
`<trans-unit>` and unwraps `<mrk>`; in SDLXLIFF the translation units are the
`<mrk mtype="seg" mid="N">` children of `<seg-source>`, the target marks are paired to the
source marks by `mid`, and the confirmation state lives in `<sdl:seg id="N" conf="…">`.
Reusing the generic filter would collapse every multi-sentence unit into one segment, drop
Studio's segment ids and discard the per-segment state — i.e. corrupt the bilingual file.

---

## 1. Verified dialect scope

Evidence base (public documentation + community samples, no customer data):
OASIS XLIFF 1.2 core (§2.9 `seg-source`/`mid` is standard XLIFF), RWS Trados Studio API
samples, published SDLXLIFF samples, RWS community threads on orphan/merged segments, and
QA-Distiller's documented Studio status XPaths. Everything below was reproduced against
synthetic fixtures in `backend/tests/fixtures/sdlxliff_factory.py`.

### Root and file envelope

```xml
<?xml version="1.0" encoding="utf-8"?>            <!-- UTF-8 BOM in real Studio files -->
<xliff xmlns:sdl="http://sdl.com/FileTypes/SdlXliff/1.0"
       version="1.2" sdl:version="1.0"
       xmlns="urn:oasis:names:tc:xliff:document:1.2">
  <doc-info xmlns="http://sdl.com/FileTypes/SdlXliff/1.0">
    <rep-defs><rep-def id="0"><entry tu="0" seg="0"/></rep-def></rep-defs>
  </doc-info>
  <file original="sample.xml" source-language="en-US" target-language="fa-AF"
        datatype="x-sdlfilterframework2"> … </file>
</xliff>
```

Accepted: OASIS 1.2 namespace on the root (any prefix), `version="1.2"`, at least one
piece of **SDL namespace evidence** (declaration, `sdl:version`, an SDL element or an SDL
attribute). The `.sdlxliff` extension alone is never treated as proof (`SDLXLIFF_DIALECT_UNRECOGNIZED`).

### Body shape (one translatable unit)

```xml
<trans-unit id="6b1f…">
  <source>Plain first sentence. Plain second sentence.</source>   <!-- unsegmented -->
  <seg-source>
    <mrk mtype="seg" mid="1">Plain first sentence.</mrk>
    <mrk mtype="seg" mid="2">Plain second sentence.</mrk>
  </seg-source>
  <target>
    <mrk mtype="seg" mid="1">جمله اول.</mrk>
    <mrk mtype="seg" mid="2"></mrk>
  </target>
  <sdl:seg-defs>
    <sdl:seg id="1" conf="Translated" origin="tm" percent="100">
      <sdl:prev-origin origin="mt"/>
      <sdl:value key="SDL:SegmentIdentityHash">…</sdl:value>
    </sdl:seg>
    <sdl:seg id="2" conf="Draft" origin="interactive"/>
  </sdl:seg-defs>
</trans-unit>
```

## 2. Three-way compatibility matrix

### 2.1 Supported and verified (modelled, editable, round-trip tested)

| Structure | Import behaviour | Export behaviour | Evidence |
| --- | --- | --- | --- |
| `.sdlxliff` root + `sdl` namespace + `version="1.2"` + `sdl:version` | Detected as `sdlxliff` (`filter_id=sdlxliff-studio-v1`) | Root preserved verbatim | `test_sdlxliff_valid_detection_inventory` |
| `<file>` (incl. several files per document) | One *part* per file, key = `original`/`id` de-duplicated | Unchanged | `test_sdlxliff_multifile_groups_and_repeated_segment_ids` |
| `<group>` nesting, `<sdl:cxts>`/`<sdl:cxt>`/`<sdl:node>` | Traversed (units found at any depth); context kept as metadata | Never rewritten | same test |
| `<trans-unit id>` (Studio GUIDs) | Unit key = `part#tu-<index>:<id>`; duplicate ids rejected | Unchanged | `test_sdlxliff_rejects_unsupported_structures` |
| `<seg-source><mrk mtype="seg" mid="N">` | **One CAT segment per mark**, identity = `mid` | Rewritten in place, same `mid` | `test_sdlxliff_ingest_segment_identity_and_studio_state` |
| `<target><mrk mtype="seg" mid="N">` | Target marks must mirror the source mark set; **duplicate `mid`s are rejected before any lookup**, so one target mark can never overwrite another (even when the id *set* still matches). An empty `<target>` with no marks is valid | Only changed marks rewritten; missing marks created in `mid` order | `test_sdlxliff_duplicate_target_segment_ids_are_rejected`, `test_sdlxliff_duplicate_target_ids_rejected_even_when_id_set_matches_source`, `test_sdlxliff_target_mark_without_mid_is_rejected` |
| `<sdl:seg-defs><sdl:seg id conf origin percent locked text-match>` | `conf` → platform status (§4); `locked` → not editable | For **rewritten** segments only: `conf`, `origin="interactive"`, `percent="100"`; all other attributes/children preserved | `test_sdlxliff_translated_export_reimport_and_delivery_record` |
| Unit **without** `<sdl:seg-defs>` (Studio tolerates this) | Imported normally; nothing is presented as an existing translation | Zero-change export is byte-identical; a rewritten segment gains exactly one new `<sdl:seg>` after `<target>` (existing records must all survive) | `test_sdlxliff_unit_without_seg_defs_imports_and_gains_state_on_export` |
| `<sdl:prev-origin>`, `<sdl:value key="…">` (SegmentIdentityHash, created_on, modified_on, ProjectTranslationHash…) | Metadata only | Preserved verbatim | same test |
| Inline `g`, `bpt`/`ept`, `bx`/`ex`, `it`/`et`, `ph`, `x` | Mapped to platform tags; original XLIFF `id`s and attributes stored in `native_ref`. Delimiter codes are only accepted as their **exact documented pair** with matching `id`s (`bpt`→`ept`, `bx`→`ex`, `it`→`et`) | Re-emitted with the **original ids/attributes** and the **exact recorded open/close pair** (a non-canonical closer is refused, never normalized); identifier scope is the segment (§2.4) | `test_sdlxliff_inline_codes_and_placeholders_round_trip`, `test_sdlxliff_malformed_inline_pairing_fails_closed`, `test_sdlxliff_valid_it_et_pair_is_accepted` |
| `<mrk mtype="x-sdl-comment" sdl:cid="…">` comment anchors | Transparent: the text is translatable, the anchor is not a tag the translator must keep | Re-wrapped around the rewritten text (same `sdl:cid`), so the comment survives | `test_sdlxliff_protected_units_comments_and_vendor_metadata` |
| `<note>` | Exposed as context (`sdlxliff.unit_notes_preserved`) | Verbatim | same test |
| `<source>` (unsegmented plain text) | Metadata only — never translatable | Verbatim (post-export verified) | `test_sdlxliff_translated_export_reimport_and_delivery_record` |
| `translate="no"` units/groups/files | Protected inventory node, no segments | Verbatim | `test_sdlxliff_protected_units_comments_and_vendor_metadata` |

### 2.2 Preserved but not editable (never parsed into units, never rewritten)

| Structure | What happens |
| --- | --- |
| `<doc-info>`, `<rep-defs>`/`<rep-def>`/`<entry tu seg>` | Counted in stats (`doc_info_present`), bytes untouched |
| `<header>`: `<sdl:file-info>`, `<sdl:sniff-info>`, `<sdl:filetype-info>/<sdl:filetype-id>`, `<tag-defs>/<tag>/<st>` | Stats only (`file_info_present`, `filetype_ids`, `tag_defs`); bytes untouched |
| `<sdl:cmt-defs>`/`<sdl:cmt>` (comment bodies, severity, user, date) | Reported (`cmt_defs`); never reparsed into CAT content; export preserves every element and the `sdl:cid` link |
| `<alt-trans>` | Preserved verbatim (never used for carry-over) |
| Unknown SDL elements/attributes (`<sdl:vendor-metadata>`, `sdl:vendor-attribute`, future vendor children) | Preserved; reported through `sdlxliff.ignored_unit_metadata`. **Never silently stripped**: post-export verification fails the export if the count of SDL elements or SDL namespaced attributes decreases |
| Text **outside** `<mrk mtype="seg">` (leading/inter-segment text, paragraph-level codes) | Preserved byte-for-byte; reported with `sdlxliff.content_outside_segments`. Only text inside the marks is translatable |
| `<target>` text that is not inside any `<mrk mtype="seg">` (unsegmented target text) | Never imported (`targets_imported` unchanged), preserved byte-for-byte, reported with `sdlxliff.target_without_segment_marks`; zero-change export stays byte-identical |
| Locked segments (`<sdl:seg locked="true">`) | Preserved with content and lock; excluded from the editable segments (breadcrumb reports `N of M segment(s)`) |

### 2.3 Explicitly unsupported and safely rejected (fail closed, no approximation)

| Structure | Diagnostic |
| --- | --- |
| `.sdlxliff` extension without SDL namespace evidence (e.g. a renamed generic XLIFF) | `SDLXLIFF_DIALECT_UNRECOGNIZED` |
| Root not `xliff` / wrong namespace | `EXTENSION_SIGNATURE_MISMATCH` / `XLIFF_NAMESPACE_MISMATCH` |
| XLIFF version other than 1.2 (incl. SDLXLIFF 2.x shapes) | `SDLXLIFF_UNSUPPORTED_VERSION` |
| Translatable unit without `<seg-source>` | `SDLXLIFF_UNSUPPORTED_STRUCTURE` (`translatable_unit_without_seg_source`) — Studio always segments translatable units; guessing one segment would produce a file Studio re-segments |
| `<seg-source>` with no `mtype="seg"` marks | `SDLXLIFF_UNSUPPORTED_STRUCTURE` |
| `<target>` marks that do not mirror the source mark set | `SDLXLIFF_UNSUPPORTED_STRUCTURE` (`target_segment_set_mismatch`) |
| Duplicate `<target>` `mid` (incl. cases where the id *set* still equals the source set) | `SDLXLIFF_DUPLICATE_SEGMENT_ID` (`duplicate_target_segment_id`) — detected before the target lookup dict is built; the export path refuses the same shape on `<seg-source>`/`<target>` |
| `<target>` mark without `mid` | `SDLXLIFF_MISSING_SEGMENT_ID` (`target_segment_mark_without_mid`) |
| Nested `<mrk mtype="seg">` | `SDLXLIFF_UNSUPPORTED_STRUCTURE` |
| Missing `mid`, duplicate `mid` within a file, duplicate `trans-unit id` | `SDLXLIFF_MISSING_SEGMENT_ID`, `SDLXLIFF_DUPLICATE_SEGMENT_ID`, `SDLXLIFF_DUPLICATE_UNIT_ID` |
| Inline elements outside `g/bpt/ept/bx/ex/it/et/ph/x/mrk` (e.g. `sub`, `sdl:ph`) | `SDLXLIFF_UNSUPPORTED_INLINE` / `XLIFF_NAMESPACE_MISMATCH` |
| Delimiter pair closed by the wrong element (`bpt`…`et`, `bx`…`ept`), missing/partial `id`, close without opener, unclosed opener | `SDLXLIFF_MALFORMED` (`delimiter_pair_mismatch`, `delimiter_code_id_mismatch`, `delimiter_code_id_missing`, `delimiter_close_without_opener`, `unbalanced_inline_codes`) |
| A closing delimiter inside a `g`/`mrk` container whose opener is missing (`<g><ept/></g>`, `<mrk><ex/></mrk>`) | `SDLXLIFF_MALFORMED` (`delimiter_close_without_opener`, naming the delimiter contract). The closer can only consume a *delimiter* opener, never the container entry — before the stack separation this produced a nonsensical `<g>`/`<ept>` diagnostic followed by an unhandled `IndexError` (HTTP 500) |
| A delimiter pair that crosses a container boundary — **either direction** (`<bpt/> … <g> … <ept/></g>`, `<g><bpt/>…</g><ept/>`), or closes in a sibling container at the same depth | `SDLXLIFF_MALFORMED` (`delimiter_pair_crosses_container`) — re-emitting it would corrupt the nesting; the diagnostic names the opening and closing container and the `crossing_direction` |
| **Isolated codes** — a lone `<it/>` or `<et/>` (OASIS XLIFF 1.2 allows standalone isolated codes) | `SDLXLIFF_MALFORMED` (`isolated_code_without_pair`). The platform models inline codes as paired-or-void; re-emitting an isolated code as `<g>`/`<x>` would rewrite the vendor markup, so this valid form is **documented as unsupported and rejected explicitly** rather than approximated. A matched `<it>`/`<et>` pair is supported |
| DTD/ENTITY (XXE), depth/size violations | `XML_ENTITY_OR_DTD_DISALLOWED`, `XML_DEPTH_EXCEEDED`/`XML_MALFORMED`, `XML_PART_TOO_LARGE` |
| Segment / unit ceilings (`max_sdlxliff_segments`, `max_sdlxliff_trans_units`) | `SDLXLIFF_LIMIT_EXCEEDED` |
| A translation that lost or renamed source inline codes/placeholders | `EXPORT_RECONSTRUCTION_FAILED` (see §5) |
| A comment anchor covering only part of a segment that must be rewritten | `EXPORT_RECONSTRUCTION_FAILED` (the anchor cannot be repositioned safely) |

`MXLIFF`/`TXLF`, XLIFF 2.x and Studio `.sdltm`/`.sdlppx` package formats remain out of
scope for *this* filter; memoQ MQXLIFF has its own filter (`docs/mqxliff-memoq-workflow.md`)
and a memoQ document named `.sdlxliff` is rejected rather than imported. Note also that `.xlf`/`.xliff` uploads keep their existing routing to the
**generic** XLIFF filter even when they contain SDL namespaces — the generic filter's
behaviour is intentionally unchanged.

### 2.4 Segment-scoped inline identity (Studio reuses code ids)

Studio numbers inline codes per segment: `mid="1"` and `mid="2"` of the same trans-unit may
both contain `id="1"`, with different attributes or content. One extractor still serves the
whole unit (so platform tag codes stay unique: `g1`, `g2`, …), but each code is recorded under
the `mid` that produced it and inline identity is resolved **inside one segment only**.

| Case | Behaviour |
| --- | --- |
| Same `id`, different markup (`bold` vs `italic`) across segments | Each segment keeps its own code; targets are validated against, and exported with, that segment's attributes (`test_sdlxliff_reused_inline_id_keeps_per_segment_identity`) |
| Same `id`, indistinguishable markup shape across segments | Still resolved per segment; export matches the source shape exactly (`test_sdlxliff_reused_inline_id_same_shape_imports_and_exports_per_segment`) |
| Same identity **twice inside one segment** | Ambiguous → fail closed: the codes are dropped from the identity index, the target is not carried over (`sdlxliff.target_rejected_structural`), and the source tags stay addressable for a human edit |

A unit-wide lookup would bind every reused id to whichever code was seen first — a silent
cross-segment formatting swap that also makes a perfectly valid target look un-pairable
(the pre-fix behaviour reproduced in the PR review). The scope is therefore the segment, and
ambiguity is a rejection, never a guess.

### 2.5 Containers vs. delimiters (two independent stacks)

`g` and non-segmentation `mrk` are **containers**: the element encloses the content, so the
walker opens and closes them itself. `bpt/ept`, `bx/ex`, `it/et` are **delimiters**: opener and
closer are siblings around the text. They are tracked in two separate stacks
(`_containers`, `_delimiters`), which gives three guarantees:

1. A closing delimiter only ever inspects and consumes a *delimiter* opener. A lone `<ept/>`
   or `<ex/>` inside a `g`/`mrk` can no longer consume the container entry (which previously
   caused an `IndexError`/HTTP 500 on the container's own pop) — it is a typed
   `SDLXLIFF_MALFORMED` (`delimiter_close_without_opener`).
2. A delimiter pair may not cross a container boundary in **either** direction —
   opened outside and closed inside (`<bpt/> … <g> … <ept/></g>`), opened inside and closed
   outside (`<g><bpt/>…</g><ept/>`), or opened in one container and closed in a *sibling*
   container at the same depth (`delimiter_pair_crosses_container`). Each delimiter records
   the container path `((tag_code, element), …)` it was opened in, so the diagnostic is built
   purely from that recorded path plus the live, bounds-checked stack: it reports
   `opened_container`, `closing_container`, both paths, both depths and `crossing_direction`
   (`opened_outside_closed_inside` / `opened_inside_closed_outside` /
   `opened_in_a_sibling_container`). The reverse direction previously indexed `_containers[-1]`
   after the container had already closed — an empty stack, an unhandled `IndexError` and an
   HTTP 500. No stack entry is ever indexed without a bounds check now.
3. A delimiter opener is popped **only after** every pairing/id check passes, so a malformed
   closer leaves the stack consistent for the diagnostic itself.

Positive controls are tested too: a valid `g` containing a matched `bpt`/`ept` pair and a valid
nested `mrk` containing a matched `it`/`et` pair both import *and* re-export with the container
and the delimiter pair preserved verbatim (no normalization to `<g>`).

## 3. Target carry-over policy (`origin='import'`)

A translation shipped inside the file is imported as revision 1 only when **all** of these
hold; otherwise it stays untouched in the source bytes and a warning explains why.

| Condition | Result |
| --- | --- |
| `<file target-language>` == project target (canonical BCP-47) | required |
| `<file target-language>` missing or different | **not imported** (`sdlxliff.target_language_mismatch_ignored`, `targets_language_skipped`) |
| Segment not locked | required |
| `conf` ∈ `Translated`, `ApprovedTranslation`, `ApprovedSignOff`, `RejectedSignOff` | imported |
| `conf` ∈ `Draft`, `RejectedTranslation`, unknown vendor value, or absent | **not imported** (`sdlxliff.target_state_not_imported` / `sdlxliff.unknown_conf_state`) — unapproved or unrecognised content is never presented as finished work |
| Target inline-code multiset + protected placeholder contents match **its own** source segment mark (Studio pairs codes by `id`, and ids are segment-scoped) | required, else `sdlxliff.target_rejected_structural` |
| Target uses unsupported inline markup | not imported |

## 4. Studio state ↔ platform status

| Studio `conf` | Platform status | Notes |
| --- | --- | --- |
| `Draft` | `draft` | work in progress; target content not imported |
| `Translated` | `translated` | imported |
| `ApprovedTranslation` | `confirmed` | imported |
| `ApprovedSignOff` | `reviewed` | imported |
| `RejectedSignOff` | `confirmed` | the translation itself was approved; sign-off was rejected → imported, and re-emitted as `ApprovedTranslation` only if the segment is rewritten |
| `RejectedTranslation` | `draft` | rejected content; not imported |
| absent / unknown | `untranslated` | never guessed, never upgraded |

Export mapping for a **rewritten** segment: `draft→Draft`, `translated→Translated`,
`confirmed→ApprovedTranslation`, `reviewed/locked→ApprovedSignOff`, plus
`origin="interactive"`, `percent="100"` and removal of a stale `locked="true"`.
Segments whose text did **not** change keep their entire Studio record verbatim (so states
this platform does not reproduce, e.g. `RejectedSignOff` or a `prev-origin` history, are not
silently rewritten by a no-op export).

## 5. Export model, guarantees and honest limitations

Uploaded bytes are the **skeleton**. Only `<mrk mtype="seg">` contents of changed segments
and their `<sdl:seg>` state records are rewritten.

**Guaranteed (tested):**

1. **Zero-change export is byte-for-byte identical** to the upload, UTF-8 BOM included —
   `validation.no_op_byte_identical = true`, artifact SHA-256 equals the source SHA-256 for
   every fixture shape (with/without BOM, multi-file, comments, states, inline codes, RTL).
2. **Structural fidelity of changed exports** (verified by re-parsing the output):
   same file/unit inventory, same per-unit `mid` list, same `<sdl:seg>` id list, every
   rewritten target re-read and compared text-and-codes, protected units still
   `translate="no"`, locked segments unchanged, and the SDL element/attribute inventory not
   smaller than the source.
3. **Deterministic**: exporting twice yields identical bytes and the same SHA-256.
4. **Fail closed on tag loss**: a translation whose inline-code multiset or placeholder
   content differs from its source segment is refused (`EXPORT_RECONSTRUCTION_FAILED`);
   the platform QA gate additionally blocks such segments before the filter runs.
5. **No silent normalization of malformed markup**: a delimiter code is re-emitted as exactly
   the pair recorded at import (open element, close element, both `id`s). A recorded closer
   that is not the documented counterpart aborts the export
   (`EXPORT_RECONSTRUCTION_FAILED`) *before* anything is written, and duplicate target
   `mid`s abort the export (`SDLXLIFF_DUPLICATE_SEGMENT_ID`) instead of collapsing marks.

**Not claimed (documented limitations):**

- **Changed exports are not byte-identical.** lxml re-serialization normalizes the XML
  declaration quoting/encoding case, namespace declaration order and empty-element spacing
  (`<x/>` vs `<x />`). The zero-change path is the only byte-exact path; changed exports are
  verified structurally, not byte-wise. This was measured, not assumed.
- **Studio's internal hashes are not recomputed.** `SDL:SegmentIdentityHash`,
  `ProjectTranslationHash`, `created_on/modified_on` are preserved as-is; Studio recomputes
  its own bookkeeping values when it opens and saves the file.
- **Comment anchors are preserved only when they span the whole segment.** A partial anchor
  inside a segment that must be rewritten makes the export fail closed rather than move or
  drop the anchor.
- **`sdl:seg` records are only updated for rewritten segments** (see §4), so a
  confirmation-without-text-change is not propagated to Studio.
- **No Studio-side re-validation is claimed.** Opening the export in SDL Trados Studio is an
  external preflight step, like InDesign preflight for IDML. No "full Trados compatibility"
  claim is made: only the matrix above is claimed, and only where tests prove it.
- Text-level placeholders in segment text (`{0}`, `%s`) are protected for QA but re-emitted
  as plain text — the exporter never invents `<ph>` elements the source does not contain.

## 6. Platform integration

| Layer | Change |
| --- | --- |
| Detector (`app/filters/detector.py`) | `.sdlxliff` → `fmt="sdlxliff"`, filter `sdlxliff-studio-v1`; hardened UTF-8/XML gate + dialect validation |
| Registry (`app/filters/registry.py`) | `parse_sdlxliff_document` / `reconstruct_sdlxliff_document` dispatch (lazy imports) |
| Diagnostics (`app/domain/diagnostics.py`) | `SDLXLIFF_*` codes (10) next to `XLIFF_*` |
| Limits (`app/config.py`) | `max_sdlxliff_segments=200_000`, `max_sdlxliff_trans_units=100_000` |
| Delivery (`app/services/document_service.py`) | `sdlxliff → export_document` job type; delivery `export_format="sdlxliff"`, extension `.sdlxliff` |
| Migration | `0020_sdlxliff_format` extends `ck_deliveries_format` with `'sdlxliff'` (mirrors `0019`; downgrade fails closed if SDLXLIFF deliveries exist). `ck_jobs_type` unchanged. Verified on live PostgreSQL 16 by `tests/postgres/test_postgresql16_security_and_migrations.py::test_pg16_migration_0020_sdlxliff_constraint_and_downgrade_guard`: `0019` → `0020` step-wise, the constraint rejects `sdlxliff` at `0019` and accepts it at `0020` (while still rejecting an unknown format), the downgrade guard raises and mutates nothing while an SDLXLIFF delivery exists, and the clean downgrade re-narrows the constraint. Both CI jobs assert the head revision (`scripts/verify_migrations.sh` fails unless `alembic current` is exactly `0020_sdlxliff_format`), and `scripts/verify_pg16_migrations.py` fails the PostgreSQL step if the suite skipped, ran empty, or the 0020 test is missing |
| Capability matrices | `sdlxliff` added to `app/services/visual_preview_service.py` and `sidecar/tmu_render_sidecar/capability_matrix.py` as `unsupported` (Tier-1 only), parity test updated to 14 formats |
| Preview | Tier-1 label explaining Studio segments, `mid` identity, state and preserved structure |
| Health | `/api/v1/health` advertises `sdlxliff` in `supported_formats_v1.documents` + interchange list |
| Frontend | `frontend/src/types/cat.ts`: accept list, extension resolution, export label "SDL Trados Studio Bilingual (.sdlxliff)" |

## 7. Test recipe

```bash
cd backend
.venv/bin/python -m pytest tests/integration/test_sdlxliff_workflow.py -q         # 40 tests
.venv/bin/python -m pytest tests/security/test_sdlxliff_import_security.py -q     # 60 tests
# Non-regression of the generic filter:
.venv/bin/python -m pytest tests/integration/test_xliff_interchange_workflow.py \
    tests/security/test_xliff_import_security.py -q
# Live PostgreSQL 16 migration chain (0001 -> 0020_sdlxliff_format) and downgrade guard:
.venv/bin/python -m pytest -v tests/postgres/test_postgresql16_security_and_migrations.py
# SQLite forward/rollback/re-upgrade, asserted against the expected head revision:
cd .. && ./scripts/verify_migrations.sh
```

Fixtures: `backend/tests/fixtures/sdlxliff_factory.py` (synthetic only) — basic bilingual,
multi-file/grouped, every `conf` value, locked + unknown state, inline paired/standalone/
placeholder codes, comment anchors + `cmt-defs` + notes, `translate="no"` + unknown vendor
metadata + `alt-trans`, RTL (`fa-AF`/`ps-AF`/`ar`), target-language mismatch, placeholder
mismatch, a unit without `<sdl:seg-defs>`, a partial comment anchor, and adversarial shapes
(plain XLIFF renamed, duplicate ids, missing `mid`, nested segmentation, unsupported inline,
vendor-namespaced inline, unsegmented unit, target mark mismatch, wrong namespace/version,
XXE, deep nesting, empty).

Review-hardening fixtures added for the three fail-closed rules:

| Fixture | Shape |
| --- | --- |
| `duplicate_target_mid_sdlxliff(duplicate_completes_set=True)` | Two target marks share `mid="1"`; the id *set* still equals the source set |
| `target_mark_without_mid_sdlxliff` | A target mark with no `mid` |
| `unsegmented_target_text_sdlxliff` | Target text outside every segment mark |
| `bpt_closed_by_et_sdlxliff` / `bx_closed_by_ept_sdlxliff` | Delimiter opener closed by the wrong element |
| `delimiter_id_mismatch_sdlxliff` / `delimiter_partial_id_sdlxliff` | Mismatched / half-only code ids |
| `missing_closer_sdlxliff` / `missing_opener_sdlxliff` | Unbalanced pair |
| `lone_isolated_it_sdlxliff` / `lone_isolated_et_sdlxliff` | Standalone isolated code (rejected form) |
| `paired_it_et_sdlxliff` | Matched isolated pair (supported control) |
| `reused_inline_id_sdlxliff` / `reused_inline_id_same_shape_sdlxliff` | Two segments reuse Studio id `1` (different / identical markup) |
| `duplicated_inline_id_in_one_segment_sdlxliff` | Same identity twice inside one segment (ambiguous) |
| `ept_inside_g_without_bpt_sdlxliff` / `ex_inside_mrk_without_bx_sdlxliff` | Lone closer inside a `g` / non-seg `mrk` container (stack-consumption regression) |
| `g_with_valid_bpt_ept_sdlxliff` / `nested_mrk_with_valid_it_et_sdlxliff` | Valid delimiter pair inside a `g` / nested `mrk` (positive controls) |
| `delimiter_crossing_container_sdlxliff` | Delimiter opened outside a `g`, closed inside it (forward crossing) |
| `bpt_in_g_closed_outside_sdlxliff` / `bx_in_mrk_closed_outside_sdlxliff` | Delimiter opened **inside** a `g`/nested `mrk`, closed outside it (reverse crossing — the crash shape) |
| `delimiter_in_sibling_container_sdlxliff` | Delimiter opened in one `g`, closed in a sibling `g` at the same depth |
| `bpt_ept_outside_containers_sdlxliff` / `delimiters_in_nested_containers_sdlxliff` | Matched pairs entirely outside / entirely inside containers (positive controls) |

## 8. Deferred

- MXLIFF (Phrase/Memsource), XLIFF 2.x dialects (memoQ MQXLIFF is implemented by the
  dedicated `mqxliff` filter, `docs/mqxliff-memoq-workflow.md`; Phrase MXLIFF by
  `docs/mxliff-phrase-workflow.md`; Wordfast TXLF by `docs/txlf-wordfast-workflow.md`).
- Automatic comment editing/creation (`cmt-defs`), and Studio "confirmation statistics"
  reporting beyond the per-segment state mapping.
- Studio package (*.sdlppx*/*.sdlrpx*) handling and `.sdltm` memory import.
- Recomputing Studio's internal identity hashes on export.
