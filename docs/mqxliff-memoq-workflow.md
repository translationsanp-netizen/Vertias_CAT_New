# memoQ MQXLIFF Interchange Workflow (post-v1 format track)

Status: **implemented** (dedicated filter `backend/app/filters/mqxliff/`; Phase 8, "memoQ
MQXLIFF specialist workflow"). This document is the specification, the evidence record and
the honest support boundary for that filter.

MQXLIFF is **memoQ's bilingual working format**, not "XLIFF 1.2 with another extension". Its
segment granularity, state model, locking convention and header metadata are memoQ-specific
and load-bearing. The filter therefore never reuses the generic XLIFF 1.2 parser, never
reuses the SDLXLIFF parser (different segmentation model), and never guesses memoQ semantics
from either.

---

## 0. Evidence: what is verified and what is assumed

Report §16.2 rule 1 ("import XLIFF by dialect detection, not only extension") and rule 2
("preserve unknown vendor extensions on round trip") are the governing requirements.

| Fact | Status | Evidence |
|---|---|---|
| `.mqxliff` is memoQ's **uncompressed XLIFF 1.2** bilingual export (optionally with a live preview part) | **Verified** | memoQ documentation: bilingual export settings; memoQ support article on MQXLIFF |
| `.mqxlz` is a **ZIP package** (`document.mqxliff` + `skeleton.xml`) and is *not* an interchange file | **Verified** | memoQ documentation (MQXLZ export); `docs/memoq` help "mqxlz" |
| Root element is `xliff` in the OASIS namespace `urn:oasis:names:tc:xliff:document:1.2` with `version="1.2"`, and the memoQ namespace URI is the **literal string `MQXliff`** (conventionally bound to `mq:`) | **Verified** | real memoQ 10.0.6 export (public gist, see §9); independent audit of 5 real memoQ 7.8–11.6 exports (Folith PR #213) |
| Root also carries `xsi:schemaLocation` pointing at `xliff-core-1.2-transitional.xsd` | **Verified** | real export |
| `<file>` carries `mq:id` (document GUID), `mq:projectid`, `source-language`/`target-language` in memoQ's own tag spelling (`en-us`, `it-it`), `original`, `datatype` | **Verified** | real export |
| `<header>` carries `<tool tool-id="MQ" tool-name="MemoQ" …>` plus memoQ header payload: `mq:export-path`, `mq:docinformation` (doc/version/filter-config data), `mq:versioninfos`/`mq:minorversioninfo` with **CDATA-embedded** `mq:details`, `mq:tagdefinition`/`mq:tagdefelement`/`mq:tagdefattribute`, `mq:externalpreviewinfo` | **Verified** | real export |
| **One `<trans-unit>` per segment**; there is **no `seg-source` and no `<mrk mtype="seg">`** | **Verified** | real export (trans-units are direct children of `<body>`, no grouping wrapper); audit of 145 trans-units across 6 samples: 0 `seg-source`, 0 `mrk` |
| A `<trans-unit>` holds exactly one `<source>` and (usually) one `<target>`, each containing inline codes as **direct children** | **Verified** | real export |
| Per-segment state/КPI lives on the `<trans-unit>` element: `mq:status`, `mq:percent`, `mq:segmentguid`, `mq:minorversionstart`, `mq:minorversionend`, `mq:lastchangedtimestamp`, `mq:lastchanginguser`, `mq:maxlengthchars`, `mq:firstlabel`, `mq:lastlabel`, `mq:nosplitjoin`, `mq:reviewer1commitusername`, `mq:reviewer1committimestamp` | **Verified** | real export |
| `mq:status` domain: `NotStarted`, `PartiallyEdited`, `MachineTranslated`, `PreTranslated`, `ManuallyConfirmed`, `Reviewer1Confirmed`, `Proofread` | **Verified** | real exports (audit) + memoQ-derived tooling documentation |
| `Rejected` also exists in the status domain in newer memoQ versions | **Assumed** (single third-party report) → treated as *unknown vendor value*: preserved, never imported, never upgraded |
| Locking is `translate="no"` **plus** `mq:locked="locked"` (presence-as-value, not `"true"`) on the `<trans-unit>` | **Verified** | real locked-segment reports (Trados memoQ filter, memoQ MT tooling) |
| `mq:segmentproofread="segmentproofread"` is a presence-as-value proofread flag | **Verified** | QA Distiller XPath reference ("Proofread" = `//trans-unit[@mq:segmentproofread='segmentproofread']`) |
| `mq:percent` values `100` (100 %), `101` (101 %), `102` (context/XLT 102 %) | **Verified** | QA Distiller XPath reference |
| Inline codes are standard XLIFF 1.2 `bpt`/`ept`, `bx`/`ex`, `it`/`et`, `ph`, `x`, `g`; memoQ's code text is its own tag representation (e.g. `<bpt id="1" ctype="x-sub">{}</bpt>`); `<ph>` may contain memoQ elements such as `<mq:rxt>` | **Verified** | real export; memoQ-format tooling reports |
| Input codes inside `<source>`/`<target>` otherwise follow XLIFF 1.2 rules; `mq` attributes may appear on `<source>` (`mq:segpart`, `mq:hasfollowingobject`) | **Verified** | real export |
| `<trans-unit>` children include memoQ state/history payload: `mq:minorversions`/`mq:historical-unit` (with their own nested `<source>`/`<target>` copies), `mq:startingws`, `mq:endingws`, `mq:commitinfos`/`commitinfo`, `mq:nosplitjoins`, `mq:originalsource`, `mq:insertedmatch` (with nested `<source>`/`<target>`), `mq:warnings40`/`mq:errorwarning`, `context-group`/`context[@context-type="x-mmq-structural-context"]` | **Verified** | real export |
| `mq:segmentguid` is **not stable across re-exports** (same source segment got a different GUID in a later export) | **Verified** | audit of two exports of the same document |
| Exporting comments as standard `<note>` is an **option** in memoQ's XLIFF filter ("Export comment as XLIFF 1 note", off by default); memoQ keeps pre-existing notes | **Verified** | memoQ XLIFF filter documentation |
| memoQ MQXLIFF comments have a second, memoQ-specific representation alongside `<note>` | **Assumed** (audit note) → both are preserved but neither is interpreted |
| "Plain XLIFF for other tools" from memoQ still produces a `.mqxliff` file with **no memoQ namespace usage** | **Verified** (documented memoQ export option; consistent with the audit's "renamed to .xlf it opens but all rows show fuzzy" report) | memoQ export documentation |
| MXLIFF (Phrase/Memsource) is a **different dialect** (`m:` namespace, `m:confirmed` read with `m:level`, `m:locked="true"`, inline marks as `{n}` text tokens) and must not be conflated with MQXLIFF | **Verified** | Phrase MXLIFF documentation + seven genuine public files (see `docs/mxliff-phrase-workflow.md` §0) |
| memoQ recomputes segment statistics / re-reads `mq:percent` on import of an mqxliff | **Unverified** → percent values are preserved untouched and never recomputed |

Anything not in the "Verified" rows is either preserved but not interpreted, or rejected
(§1.4). No MQXLIFF behaviour in this filter is inferred from generic XLIFF or from SDLXLIFF.

---

## 1. Verified specification profile

### 1.1 Root, envelope and dialect evidence

* `xliff` must be in the OASIS XLIFF 1.2 namespace with `version="1.2"`; anything else is
  rejected with a typed diagnostic (`MQXLIFF_UNSUPPORTED_VERSION`,
  `XLIFF_NAMESPACE_MISMATCH`).
* The dialect is proven by **memoQ namespace usage**, not by the file name and not by a bare
  `xmlns:mq` declaration:
  any element in the `MQXliff` namespace (`mq:docinformation`, `mq:tagdefinition`,
  `mq:export-path`, `mq:minorversions`, `mq:insertedmatch`, …) **or** any attribute in the
  `MQXliff` namespace (`mq:id`, `mq:status`, `mq:percent`, `mq:locked`, …).
* Consequences, all covered by tests:
  * `.mqxliff` **with** memoQ evidence → `detected_format="mqxliff"`;
  * `.mqxliff` **without** memoQ evidence → `MQXLIFF_DIALECT_UNRECOGNIZED` (this is memoQ's
    "plain XLIFF for other tools" export; silently importing it as MQXLIFF would invent
    semantics, silently importing it through the generic filter would ignore that the user
    asked for a memoQ file — the diagnostic says to rename it to `.xlf`);
  * `.xlf`/`.xliff` **with** memoQ evidence → `detected_format="mqxliff"` (dialect-first
    detection, Report §16.2 rule 1);
  * `.xlf`/`.xliff` without evidence → unchanged generic XLIFF 1.2 behaviour (no regression);
  * `.mqxlz` → `MQXLIFF_PACKAGE_UNSUPPORTED` (ZIP package with `skeleton.xml`, not an
    interchange document);
  * a **Phrase/Memsource** document renamed `.mqxliff` (Phrase `m:` namespace usage) →
    `MXLIFF_DIALECT_UNRECOGNIZED` with a "rename to `.mxliff`" hint, because Phrase MXLIFF is a
    *supported* dialect served by its own filter (`docs/mxliff-phrase-workflow.md`) and has a
    different state and inline model — never parsed here. (`.mxliff` itself is routed to the
    Phrase filter by extension and dialect, never to this one.)

### 1.2 Structural model (modelled, editable)

* One CAT node per `<trans-unit>`; **one CAT segment per `<trans-unit>`** (memoQ already
  segments). `segment_sentences=False`, exactly like the SDLXLIFF filter for Studio's
  pre-segmented marks — re-segmenting an mqxliff would fabricate a segmentation memoQ never
  wrote.
* Unit ids (`@id`) are required, unique per file, and are the segment identity carrier
  (§1.3).
* `translate="no"` **or** `mq:locked="locked"` → protected unit: modelled as a non-editable
  inventory node, never offered for translation, never rewritten, target never imported.
* `<seg-source>`, `<mrk mtype="seg">`, more than one direct `<source>`/`<target>`, a
  `<trans-unit>` nested inside another `<trans-unit>`, and missing `<source>` are rejected
  (`MQXLIFF_UNSUPPORTED_STRUCTURE` / `MQXLIFF_MALFORMED`): each of them would require
  inventing a segment model memoQ did not write.
* Inline vocabulary: `g`, `bpt`/`ept`, `bx`/`ex`, `it`/`et`, `ph`, `x`, non-`seg` `mrk`.
  Pairs must be matched (same element kind, same `id`, same nesting), unbalanced/crossed
  pairs are rejected, and `<ph>` children (e.g. `<mq:rxt>`) are captured as inner XML so a
  rewrite cannot silently drop memoQ's own placeholder payload.
* Text-level placeholders (`{var}`, `%s`, ICU messages, …) are protected exactly as in the
  other filters (`<phN/>`), so QA/TM see them as non-translatable.

### 1.3 Identity model

`file_key` = `@original` (else `@id`, else `file-N`, duplicate-suffixed);
`unit_key` = `<file_key>#tu-<document-order-index>:<unit-id>`;
segment `structural_path` = the `unit_key` (one TU = one segment).

`mq:segmentguid` is **never** used for identity: it is verified not to be stable across
re-exports. Unit ids plus document order are stable for the document that is being
imported and exported, which is the only guarantee a round trip needs, and a changed unit
inventory is caught by the export-time structural inventory check (§4).

### 1.4 Preserved but not interpreted (byte-preserved in the skeleton)

`<header>` (whole subtree, including CDATA `mq:details`), `<file>` attributes,
`mq:docinformation`/`mq:versioninfos`/`mq:tagdefinition`/`mq:externalpreviewinfo`,
`mq:minorversions`/`mq:historical-unit`, `mq:insertedmatch`, `mq:commitinfos`,
`mq:startingws`/`mq:endingws`, `mq:nosplitjoins`, `mq:originalsource`,
`mq:warnings40`/`mq:warnings`, `context-group`/`context`, `<note>`, `<alt-trans>`,
unknown `mq:*` elements/attributes, and every attribute on `<source>`/`<target>` that the
filter does not model (including `mq:segpart`, `mq:hasfollowingobject`, `xml:space`).

They are read for statistics/capability reporting and never rewritten. The export verifies
that their counts did not decrease (§4.3).

### 1.5 Explicitly unsupported (fail closed, never approximated)

* `.mqxlz` packages (ZIP + skeleton) — not an interchange document.
* Phrase/Memsource `.mxliff` — a different dialect with its own filter
  (`docs/mxliff-phrase-workflow.md`); never parsed here.
* memoQ "live preview" documents where the preview content is interleaved as extra
  `<file>` parts: supported as ordinary files (they are ordinary `<file>` elements) but the
  preview payload is preserved, not rendered (Tier-1 preview only, §6).
* Segments whose `mq:status` is outside the verified 7-value domain: imported as
  `untranslated` with a warning (never upgraded to a confirmed state), and **refused at
  export if they would have to be rewritten** (the filter will not overwrite an unknown
  vendor state with a guessed one).
* memoQ-only constructs that have no VeritasCAT equivalent and no preservation slot:
  none known — everything observed is either modelled or preserved.

---

## 2. Compatibility matrix

### 2.1 Supported and verified (modelled → editable → round-trip tested)

| Capability | Behaviour |
|---|---|
| Dialect detection | memoQ namespace usage (never the extension alone); `.mqxliff`, `.xlf`, `.xliff` accepted as containers |
| File/unit inventory | multi-file documents, `<group>` nesting, direct `<body>` children, document order preserved |
| Segment structure | one segment per trans-unit; unit id is the segment id |
| Locking | `translate="no"` and/or `mq:locked="locked"` → protected, untouched, reported |
| States | 7-value domain mapped (§3); unknown values preserved and reported |
| `mq:segmentproofread` | read as an additional proofread signal; preserved |
| `mq:percent` | read for reporting; **never rewritten** |
| Comments / notes | standard `<note>`, `context-group` and any memoQ comment representation preserved verbatim and reported as context |
| Inline codes | `g`, `bpt/ept`, `bx/ex`, `it/et`, `ph`, `x`, non-seg `mrk`; ids, attributes, code text and `<ph>` inner XML preserved |
| Placeholders | protected in the editor, validated on import and export |
| Target carry-over | strict, gated on language + state + lock + structure (§3) |
| Zero-change export | byte-identical to the uploaded file (BOM included) |
| Translated export | rewrites only `<target>` content and `mq:status` of changed segments |

### 2.2 Preserved but not interpreted

memoQ document/version metadata, tag definitions, preview metadata, translation history
(`mq:minorversions`), inserted-match provenance (`mq:insertedmatch`), QA warnings,
`mq:startingws`/`mq:endingws`, commit info, `mq:nosplitjoin*`, `mq:originalsource`,
`mq:maxlengthchars`, reviewer commit attributes, `mq:firstlabel`/`mq:lastlabel`,
`mq:autosplitjoinstate`, `mq:lastmodifrole`, `mq:multipleexactmatch`, `mq:segmentguid`,
`mq:lastchangedtimestamp`, `mq:lastchanginguser`, `mq:minorversionstart/end`, and any
element/attribute in the `MQXliff` namespace that the filter does not model.

### 2.3 Honestly *not* supported

* No Tier-2 visual page preview (an mqxliff has no page geometry). Tier-1 structural preview
  only; the capability matrix and the sidecar declare `supported: false` with a plain
  explanation.
* No memoQ project/TM round trip: only the bilingual document is exchanged.
* No `.mqxlz` skeleton reconciliation, and no "update bilingual" (`AfterBilingualUpdate`)
  workflow.
* No comment authoring/export: memoQ comments are only preserved if the file already
  carries them (memoQ exports them only when its filter option is enabled).
* No recomputation of memoQ match statistics (`mq:percent`) or of memoQ's leading/trailing
  whitespace records (`mq:startingws`/`mq:endingws`).

---

## 3. State mapping and target carry-over

### 3.1 Import: `mq:status` → platform segment status

| `mq:status` | Platform status | Shipped `<target>` imported? |
|---|---|---|
| `NotStarted` (or absent) | `untranslated` | no (target text is a source copy or empty) |
| `PartiallyEdited` | `translated` | yes |
| `PreTranslated` | `draft` | yes, as draft |
| `MachineTranslated` | `draft` | yes, as draft |
| `ManuallyConfirmed` | `confirmed` | yes |
| `Reviewer1Confirmed` | `reviewed` | yes |
| `Proofread` | `reviewed` | yes |
| anything else (e.g. `Rejected`) | `untranslated` | no — reported as an unknown vendor state |

`mq:segmentproofread="segmentproofread"` is reported; it never overrides `mq:status`.
Locking always wins: a locked unit's target is never imported.

### 3.2 Export: platform status → `mq:status` (rewritten segments only)

| Platform status | `mq:status` written |
|---|---|
| `draft` | `PreTranslated` |
| `translated` | `PartiallyEdited` |
| `confirmed` | `ManuallyConfirmed` |
| `reviewed` | `Proofread` |
| `locked` | (never rewritten — locked units are read-only) |

Round-trip fixed points: `draft ↔ PreTranslated`, `translated ↔ PartiallyEdited`,
`confirmed ↔ ManuallyConfirmed`, `reviewed ↔ Proofread`. Documented normalisations:
`Reviewer1Confirmed → reviewed → Proofread` and `MachineTranslated → draft → PreTranslated`
(the original machine-translation provenance is reported on import but not re-asserted on
export, because asserting "machine translated" for human draft work would be false).

### 3.3 Strict target carry-over (`origin='import'`)

A shipped `<target>` becomes revision 1 of the segment only when **all** hold:

1. the file declares `target-language` and it canonicalises (BCP 47) to the project target;
2. the unit is not locked (`translate="no"`, `mq:locked="locked"`), and its `mq:status` is in
   the importable domain above;
3. the target has non-empty text;
4. the target's inline codes/placeholders match its own source segment structurally
   (multiset of `id`+attributes+element and placeholder content);
5. the unit passes the structural model checks of §1.2.

Everything else is reported per unit (`mqxliff.target_*` warnings) and left untouched in the
source file — never blanked, never replaced with source text.

---

## 4. Export model, guarantees and honest limitations

The uploaded MQXLIFF is the **skeleton**. The exporter never re-serialises a document that
needs no change, and when it does re-serialise, it only rewrites `<target>` content and
`mq:status` on the units whose translation actually changed.

### 4.1 Guarantees

1. **Zero-change export is byte-identical** (BOM, declaration, namespace declarations,
   CDATA sections, attribute order as parsed). Verified by hash comparison in tests.
2. **Translated export** rewrites only the affected `<target>` elements (plus `mq:status`);
   every other part of the document — source markup, header, history, inserted matches,
   warnings, notes, unknown memoQ metadata, locked/protected units, units without a
   VeritasCAT translation — is untouched.
3. **Deterministic**: exporting the same document twice yields identical bytes.
4. **Post-export structural inventory verification** (re-parses the output):
   * per-file ordered unit-id inventory unchanged;
   * per-unit `<source>` signature unchanged and no source element rewritten;
   * protected/locked unit count unchanged;
   * `MQXliff`-namespace element and attribute counts did not decrease;
   * each rewritten unit re-parses to exactly the expected translation text and inline-code
     signature;
   * each rewritten unit carries the mapped `mq:status`.
   Any deviation raises `EXPORT_PACKAGE_VALIDATION_FAILED` instead of shipping the file.
5. **Fail closed on tag loss**: a translation that lost, renamed, duplicated or re-nested an
   inline code / placeholder is refused (`EXPORT_RECONSTRUCTION_FAILED`) rather than written.

### 4.2 `xml:space`, whitespace and code text

`<target xml:space="preserve">` is preserved when present and written on newly created
targets. memoQ's own leading/trailing whitespace records (`mq:startingws`/`mq:endingws`) and
its inline code text (e.g. `{}` inside `bpt`) are preserved verbatim; they are memoQ's
bookkeeping and are not recomputed.

### 4.3 State attributes written on a rewritten unit (and the one attribute removed)

On a rewritten unit the exporter writes exactly two things: the `<target>` content and
`mq:status` (from the platform status, §3.2). Every other `mq:*` attribute of that unit —
`mq:percent`, `mq:segmentguid`, `mq:minorversionstart/end`, label/role/match bookkeeping,
reviewer commit stamps, versioned warning payloads — is preserved verbatim.

The **single** memoQ attribute this filter may delete is `mq:segmentproofread`:

* `mq:segmentproofread="segmentproofread"` is a *presence-as-value* flag that asserts the
  segment text was proofread. Once the translation changes, that assertion no longer holds.
* Therefore, on a rewritten unit whose mapped state is **not** `Proofread`, the flag is
  removed (`proofread_flags_cleared` in the export report). When the mapped state *is*
  `Proofread` the document's own flag is kept; a unit that is not rewritten is never touched.
* The post-export verifier expects exactly this: it recomputes the unit's attribute snapshot
  with the cleared flag and refuses the deliverable (`EXPORT_PACKAGE_VALIDATION_FAILED`) if
  any other memoQ attribute differs. memoQ's namespace element/attribute inventory is
  compared against a floor that accounts for the cleared flags and for nothing else.

### 4.4 Known limitations (honest)

* The exporter cannot make a *changed* document byte-identical (lxml re-serialises the whole
  document). The changed-export contract is structural, verified by re-parsing (§4.1.4).
* `mq:percent` (match rate) is not recomputed; a rewritten segment keeps memoQ's original
  match-rate attribute. VeritasCAT does not invent memoQ statistics.
* `mq:startingws`/`mq:endingws` and `mq:minorversion*`/history are not updated to reflect
  VeritasCAT edits; memoQ itself advances minor versions when it next saves the project.
* memoQ will only accept the delivered document if the source document names/datatype still
  match the project, exactly as for any bilingual round trip.
* Comments: preserved when present, never authored; memoQ's own comment export is an opt-in
  filter setting.

### 4.5 Preflight before handing a file to memoQ

1. Export from VeritasCAT, keep the original file name (`@original`/`mq:id` must still
   resolve in the project).
2. Do not rename a `.mqxliff` to `.xlf` for memoQ import.
3. If memoQ reports that segments are "not translated", confirm the segments in VeritasCAT
   (status `confirmed`/`reviewed` → `ManuallyConfirmed`/`Proofread`) instead of relying on
   unofficial status edits.

---

## 5. Security boundaries

MQXLIFF is a single XML document (never a ZIP in this filter's scope), so the boundary is the
shared hardened XML reader:

* UTF-8/BOM validation and text-document safety checks (`validate_utf8_text_document_safety`)
  before parsing;
* DTD/DOCTYPE, external entities, parameter entities, XInclude and entity-expansion are
  rejected by `safe_xml_fromstring` (XXE fail-closed); the input size and XML depth limits
  are enforced (`max_single_xml_bytes`, `max_xml_depth`);
* `max_mqxliff_trans_units` / `max_mqxliff_segments` bound document size;
* duplicate unit ids, missing/ambiguous structure, unbalanced or crossed inline codes and
  unknown vendor states fail with typed diagnostics (never partial imports);
* `.mqxlz` (ZIP) is rejected before any archive handling, so no new archive surface is
  introduced;
* no network access, no external schema resolution (`xsi:schemaLocation` is never fetched).

---

## 6. Platform integration

| Surface | Integration |
|---|---|
| Format detection | `app/filters/detector.py`: `mqxliff` in `SUPPORTED_DOCUMENT_FORMATS`, `FORMAT_MEDIA_TYPES` (`application/x-mqxliff+xml; charset=utf-8`), `FORMAT_CANONICAL_EXTENSIONS` (`.mqxliff`), `EXTENSION_TO_FORMAT`; MQ evidence routing for `.xlf`/`.xliff`; `.mqxlz` package rejection and Phrase-renamed-`.mqxliff` dialect confusion |
| Parse/reconstruct dispatch | `app/filters/registry.py` (`mqxliff` branches next to `xliff`/`sdlxliff`/`xliff2`) |
| Pipeline | reuses the existing `export_document` job type and the existing `export_document` delivery path; no new job taxonomy, no new service |
| Delivery record | `export_deliveries.export_format = 'mqxliff'` (Alembic `0022_mqxliff_format`, extends only the format check constraint) |
| Health/capabilities | `/health` `supported_formats_v1` + interchange list |
| Tier-1 preview | `preview_service` text (bilingual segment view; no page geometry) |
| Tier-2 visual preview | `visual_preview_service` capability matrix + `sidecar/tmu_render_sidecar/capability_matrix.py`: `supported: false`, `support_status: unsupported`, honest explanation (a bilingual file has no page geometry) |
| Frontend | `NativeDocumentFormat` (`"mqxliff"`), `SUPPORTED_SOURCE_ACCEPT` (`.mqxliff`), `resolveFormatExtension`, `formatExportFormatLabel` ("memoQ (.mqxliff)") |
| Shared code touched | `app/security/archive_guard.py` gained an opt-in `strip_cdata` parameter (default `True`, so every other caller is unchanged) because memoQ stores its `mq:details` history payload as CDATA-embedded XML and stripping it would re-escape that payload on a rewritten export |

---

## 7. Test recipe

```bash
cd backend
./.venv/bin/python -m pytest tests/integration/test_mqxliff_workflow.py \
    tests/security/test_mqxliff_import_security.py -q
./.venv/bin/python -m pytest -q                       # full backend suite
./.venv/bin/python -m pytest tests/postgres -q        # PG16 + migration chain
cd .. && ./scripts/verify_migrations.sh               # sqlite up/down/up
cd frontend && npm ci && npm run typecheck && npm test && npm run build
```

Test modules: `tests/integration/test_mqxliff_workflow.py` (end-to-end import/export/
delivery/detection/capability, including a parametrized rejection matrix) and
`tests/security/test_mqxliff_import_security.py` (XXE/DTD, depth, size, encoding,
dialect-confusion, structural and limit fail-closed cases plus an API-level control). Migration
evidence runs in `tests/postgres/test_postgresql16_security_and_migrations.py`
(`test_pg16_migration_0022_mqxliff_constraint_and_downgrade_guard`), which
`scripts/verify_pg16_migrations.py` requires to be present, executed and passing (skips fail
the gate).

Test coverage (see the PR body for exact counts): dialect detection and false positives,
segment identity and ordering, inline-code preservation and reordering, states/locks/protected
segments, comments/notes/vendor metadata preservation, strict target carry-over, byte-identical
no-change export, changed-target export and re-import, malformed XML / duplicate ids / missing
references / unsupported structures, deterministic output and structural inventory, XXE and
document-limit security.

---

## 8. Source evidence (public)

* Real memoQ 10.0.6 MQXLIFF export (public gist, `gabrielebrignoli/72bf361699465050d185a29f224ee243`)
  — root/envelope, `mq:` header payload, CDATA `mq:details`, trans-unit shape, per-unit state
  payload, inline code spelling.
* Independent audit of five real memoQ 7.8–11.6 exports (`xueyang-dev/Folith` PR #213) —
  one-TU-per-segment, literal `MQXliff` namespace URI, presence-as-value flags, 7-value status
  domain, unstable `mq:segmentguid`, versioned `mq:warnings40`.
* memoQ documentation: bilingual export (`.mqxliff`), MQXLZ package, XLIFF filter comment/state
  options, MXLIFF (Phrase) filter (distinct dialect).
* QA Distiller XPath reference for memoQ XLIFF (`mq:percent` values, `mq:segmentproofread`,
  `mq:locked`, `mq:status="ManuallyConfirmed"`).
* Trados community reports for locked memoQ segments (`translate="no"` + `mq:locked="locked"`).
* OASIS XLIFF 1.2 specification (core structure and inline code semantics).
