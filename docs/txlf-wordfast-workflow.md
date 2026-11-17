# Wordfast TXLF specialist workflow (`txlf`)

Dedicated Wordfast (TXLF — *Translation eXchange LocaLisation File*) bilingual filter:
`backend/app/filters/txlf/` (`dialect.py`, `segments.py`, `inline.py`, `signature.py`,
`parser.py`, `exporter.py`, `language.py`). Filter id **`txlf-wordfast-v1`**, version `1.0.0`,
media type `application/x-txlf+xml; charset=utf-8`, canonical extension `.txlf`.

TXLF is **not** "OASIS XLIFF 1.2 with a different file extension". It is XLIFF 1.2 *plus* the
**gs4tr extension namespace** (`http://www.gs4tr.org/schema/xliff-ext`), inherited from
GlobalSight (which Wordfast acquired), and Wordfast writes state, lock, match-provenance and
skeleton data into that extension. A `.txlf` extension alone therefore proves nothing: routing is
decided by namespace **usage**, and a plain XLIFF renamed `.txlf` is refused rather than silently
processed as if it were a Wordfast job.

---

## 0. Evidence record (verified vs inferred vs unsupported)

### 0.1 Sources

| Id | Source | Used for |
|----|--------|----------|
| S1 | Wordfast 5.0.0 / 5.1.0 User Guides (`wordfast.com/pdf/Wordfast_5.0.0_User_Guide.pdf`, `…5.1.0_User_Guide.pdf`) | "Native format is TXLF, an XML-based pivot format"; source files are converted to TXLF; Clean Up turns a bilingual TXLF back into the target format; "Edit Source" keeps the original source inside the TXLF; split/merge happen at TU granularity |
| S2 | `wordfast.com/WFP/5.10/t2431482.html`, `wordfast.com/WFP/4.4/c1000380.html` | split/merge by TU/part/word; files are converted to TXLF automatically |
| S3 | `wordfast.net/wiki/Migrating_from_Wordfast_Pro_3_to_Wordfast_Pro_5` | one TXLF is created per source file per target language |
| S4 | `docs.rs/bilingua-wordfast` (`Txlf`) | independent implementation statement: "The Wordfast Pro TXLF filter (**XLIFF 1.2 with the gs4tr extension**)"; `load_targets` treats already-confirmed segments as read-only; `include_locked` extracts locked/non-translatable segments |
| S5 | `alchemysoftware.com` Knowledgewell export-format reference | genuine TXLF `<file>` signature: `gs4tr:filter-configuration=""`, `gs4tr:editor-options="canaddformatting=false;…"`, `original=…`, `datatype="x-xliff"`, `source-language` |
| S6 | RWS Community threads on GlobalSight/Wordfast XLIFF (e.g. `community.rws.com/…/36481`) | root declaration `xliff version="1.2"` + `xmlns:gs4tr="http://www.gs4tr.org/schema/xliff-ext"`; `file` attributes `gs4tr:uuid`, `gs4tr:target-encoding`, `gs4tr:total-segment-count`, `gs4tr:target-eol`, `gs4tr:md5checksum`, `gs4tr:wordcount`, `gs4tr:translated-segment-count`, `gs4tr:simplifier`; unit `gs4tr:segmented="true"`; target `gs4tr:score`/`gs4tr:repscore` with `state`/`state-qualifier`; `gs4tr:locked="true"` for locked segments |
| S7 | RWS Community `…/56286` (GlobalSight TXLF) | locked segments carry `gs4tr:locked="true"` |
| S8 | `github.com/idimitriadis0/TheCafeTranFiles` (CafeTran support notes) | WFP6 TXLF supported; TXLF notes map to platform notes; **WFP6 segment status is not round-tripped faithfully by third-party tools** — recorded as an interoperability caveat, not as a promise of this filter |
| S9 | Genuine vendor-generated samples inspected during this work (public repositories): `AlissaSabre/disfr` *The Man in the Moon_txt.txlf* and `bb-io/OpenAI` *Markdown entry #1…html.txlf* | element/attribute inventory, nesting shape, `gs4tr:seginfo` payload, `gs4tr:ws` padding element |
| S10 | OASIS XLIFF 1.2 OASIS Standard, 1 Feb 2008 (`docs.oasis-open.org/xliff/v1.2/os/xliff-core.html`), §3.3.1 `state` and the `<target>` element definition | the complete 10-value `state` domain and its meanings (`translated` included); `state` = "the status of a particular translation in a `<target>` or `<bin-target>`"; `needs-*` values are work items on an existing translation |
| S11 | LILT "XLIFF Status Handling" (`support.lilt.com/kb/xliff-status-handling`) | independent importer: `needs-adaptation` / `needs-review-adaptation` → target populated from the "available translation" |
| S12 | Lokalise XLIFF docs (`docs.lokalise.com/…/1400816-xliff-xlf-xliff`) | independent importer: `needs-adaptation`, `needs-l10n`, `needs-review-adaptation` → unverified (present) translation |

Fixtures in `backend/tests/fixtures/txlf_factory.py` are **synthetic** reproductions of those
shapes and are labelled as such. No live Wordfast installation, no Wordfast account, no vendor API
and no live Wordfast round trip is involved anywhere in this repository.

### 0.2 Verified facts used by this filter

1. **Root / dialect identity.** `<xliff version="1.2">` in the OASIS XLIFF 1.2 namespace
   (`urn:oasis:names:tc:xliff:document:1.2`), plus the gs4tr namespace declaration **and usage**
   (S4, S6, S9).
2. **`<file>` attributes.** `original`, `source-language`, `target-language`, `datatype`
   (`x-regexp`, `x-xliff`, `html`, …) plus `gs4tr:uuid`, `gs4tr:xliff-module-version`,
   `gs4tr:wordcount`, `gs4tr:total-segment-count`, `gs4tr:translated-segment-count`,
   `gs4tr:target-encoding`, `gs4tr:target-eol`, `gs4tr:md5checksum`, `gs4tr:simplifier`,
   `gs4tr:system-attributes`, and (Wordfast Pro) `gs4tr:filter-configuration`,
   `gs4tr:editor-options` (S5, S6, S9).
3. **`<header>` carries the original document.** `<skl><internal-file>` holds the escaped
   original markup with per-paragraph placeholders; `<phase-group>`/`<phase>` and `<tool>`
   (`tool-id="PD"`, `tool-name="ProjectDirector"`, `tool-version=…`) record the converter (S9).
4. **Body hierarchy.** `<body>` → nested `<group>` elements (`restype="x-page"`,
   `restype="x-paragraph"`, `gs4tr:segmented="true"`) → `<trans-unit id="…">`. Unit ids are
   location-derived (`1-1-1`, `1-1-2`, …) and stable across exports of the same job (S6, S9).
5. **Segmentation is pre-computed by Wordfast.** One `<trans-unit>` normally equals one segment;
   documents produced by converters that keep sentence segmentation add `<seg-source>` with
   `<mrk mtype="seg" mid="n">` marks, and the shipped target mirrors those marks (S1, S9).
6. **State.** OASIS `state` / `state-qualifier` on `<target>` (values observed in genuine TXLF
   samples: `needs-translation`, `translated`, `final`, `signed-off`, with qualifiers `x-no-match`,
   `exact-match`, `fuzzy-match`, `mt-suggestion`; the remaining documented states are handled by
   their OASIS XLIFF 1.2 §3.3.1 meaning — see §3) plus gs4tr `gs4tr:editStatus`
   (`leveraged`/`modified`), `gs4tr:score`/`gs4tr:repscore` and the escaped audit payload
   `gs4tr:seginfo` (`username`, `timestamp`, `tool-name`, `tool-version`, `set`) (S6, S9).
7. **Protection.** Locked units carry `gs4tr:locked="true"`; non-translatable units carry the
   OASIS `translate="no"` (S4, S7, S9).
8. **Inline vocabulary.** The OASIS XLIFF 1.2 code set: `<g>`, `<bpt>/<ept>`, `<bx>/<ex>`,
   `<it>/<et>`, `<ph>`, `<x>`; `<mrk mtype="seg">` only inside `<seg-source>` (S9; there is no
   vendor placeholder token language such as Phrase `{1}` or memoQ `mq:` payloads).
9. **Whitespace padding.** `<ws xmlns="http://www.gs4tr.org/schema/xliff-ext" pos="after"/>`
   may sit beside a `<target>` inside the unit; it is structural data, not segment text (S9).
10. **Per-language files.** One TXLF per source file **per target language**; Clean Up produces the
    final target document from it (S1, S3).

### 0.3 Explicitly *not* verified (never relied on)

- **No public Wordfast TXLF schema or specification.** Wordfast documents TXLF as its "XML-based
  pivot format" and describes the workflow, but the gs4tr attribute semantics are only observable
  from files and from GlobalSight-era documentation. Anything not listed in §0.2 is treated as
  **unsupported**, never guessed.
- **`gs4tr:uuid` is a job/interchange identifier**, not a segment identifier (S3, S6). Identity
  here is file key + unit id, and `gs4tr:uuid` is preserved verbatim.
- **`gs4tr:md5checksum` / `gs4tr:wordcount` / `gs4tr:total-segment-count` /
  `gs4tr:translated-segment-count` are *not* recomputed** on export. Recomputing them would claim
  knowledge of Wordfast's own counting and checksum algorithms, which is unverified; a stale
  counter is preserved (and reported in `txlf_inventory`) rather than fabricated.
- **WFP6 confirmation round-trip.** CafeTran's support notes (S8) state that WFP6
  confirmed/unconfirmed/locked status is *not* faithfully round-tripped by third-party tools. We do
  not claim to solve that: the filter writes the OASIS `state` it is told to write and preserves
  everything else.
- **Wordfast-side import behaviour of an edited TXLF** (what WFP does with a delivered file, e.g.
  whether it re-validates `gs4tr:md5checksum`) is unverified. §10 lists the preflight a human must
  run before trusting a production round trip.
- **WFP package formats** (`.glp` zipped packages, S8) are out of scope: only a single plain-XML
  `.txlf` is accepted, and a ZIP payload is refused with an explicit message.

### 0.4 TXLF vs generic XLIFF 1.2 — the differences that justify a separate filter

| Aspect | Generic XLIFF 1.2 (`.xlf`/`.xliff`) | Wordfast TXLF |
|--------|-------------------------------------|---------------|
| Vendor namespace | none (or preserved unknown) | gs4tr **used**: file counters, `uuid`, lock, `editStatus`, `score`, `seginfo`, `ws` |
| Protection | `translate="no"` | `translate="no"` **or** `gs4tr:locked="true"` |
| State | `state`/`state-qualifier` (platform maps its own statuses) | same attributes, but Wordfast *also* ships `gs4tr:editStatus` and match scores that must survive |
| Skeleton | `<skl>` rare | `<header><skl><internal-file>` is the norm (the original document lives there) |
| Segmentation | `<seg-source>`/`<mrk>` common | already segmented per unit; marks only in converter output |
| Whitespace | — | `gs4tr:ws` padding element beside the target |
| Language pair | per `<file>` | per `<file>`, one file per target language, and Wordfast imports under that declaration |

A TXLF therefore cannot be handed to the generic XLIFF filter without losing lock state, match
provenance and the `ws` padding, and it certainly cannot be *written* by it. Conversely the
generic XLIFF filter must keep rejecting TXLF (unchanged behaviour, asserted by
`tests/integration/test_xliff_interchange_workflow.py`).

---

## 1. Detection (`app/filters/detector.py` + `filters/txlf/dialect.py`)

1. The upload is first classified by the shared, hardened pre-checks (extension family → binary
   signature → UTF-8 text safety → `safe_xml_fromstring` with DTD/entity/network disabled and the
   configured depth/size caps).
2. `detect_and_validate_document` treats `.txlf` as a *text XML* candidate. `txlf_evidence(root)`
   then collects **concrete gs4tr usage sites**: gs4tr attributes on `<file>`/`<trans-unit>`/
   `<target>`, gs4tr elements (`<ws>`, `<seginfo>`), and nested group/unit shapes.
3. Decision:
   - gs4tr usage present → `validate_dialect_root` (XLIFF 1.2 root, OASIS namespace, `version`
     attribute) → detected format `txlf`, filter `txlf-wordfast-v1`, warning
     `txlf.dialect_detected` listing the evidence.
   - `.txlf` extension **without** gs4tr usage → `TXLF_DIALECT_UNRECOGNIZED`
     (`reason="no_gs4tr_usage"`) with the hint to use the generic XLIFF filter. A renamed plain
     XLIFF never becomes a Wordfast document.
   - An XLIFF 2.0 or memoQ MQXLIFF document renamed `.txlf` → `TXLF_DIALECT_UNRECOGNIZED` /
     `TXLF_UNSUPPORTED_VERSION`, naming the dialect that was recognised.
   - **Genuine TXLF renamed `.xlf`** is still detected as `txlf`, because evidence, not the
     extension, is authoritative.
   - A bare `xmlns:gs4tr` declaration with no usage is **not** evidence.
4. A ZIP/`.glp` payload is refused (`TXLF_MALFORMED` with an explicit "single XML file" message);
   non-UTF-8 payloads are refused by the shared text-safety gate.

Existing XLIFF / SDLXLIFF / MQXLIFF / MXLIFF behaviour is untouched; the registry only gains a new
entry.

## 2. Document model

```
xliff@version=1.2 (+xmlns:gs4tr)            → package root (validated, preserved)
  file  (part key = original|@original, index)   → "part"
    header/skl/internal-file                  → preserved skeleton (never edited)
    header/phase-group, header/tool           → preserved
    body/group…/trans-unit@id=…               → one CAT node per unit  ("struct_key")
        source                                → source text (inline codes → tagged text)
        target @state @state-qualifier…       → shipped translation (carry-over candidate)
        seg-source/mrk@mid                    → one segment per mark (when present)
        note, alt-trans, context-group, ws    → preserved metadata
```

- **Identity.** `node.structural_path = "<file key>::<unit id>"`; the file key is
  `original` (or `file#<index>` when `original` is missing/duplicated) — never `gs4tr:uuid`.
  Segment identity inside a split unit appends the mark id. Deterministic across parses.
- **Breadcrumb.** `"<part> / trans-unit <id>"` (+ `" (N segmentation marks)"`, or
  `" (protected)"` for non-translatable units).
- **Protected units** (`gs4tr:locked="true"` or `translate="no"`) are stored as
  `txlf_protected_unit` nodes with `translatable = False`, `locator_json.reason` =
  `gs4tr_locked` / `translate_no`, and no segments; they are counted and previewed but never
  offered for translation and never rewritten.
- **Locator JSON** carries `tu_key`, `unit_id`, `tag_registry`, `glue_plan`, `segment_mids`,
  `state` (full snapshot), `unit_attributes`, `xliff_children`, `notes`, `context_values`,
  `has_seg_source`, `gs4tr_ws_count` — everything the exporter needs to rebuild the unit without
  re-reading Wordfast semantics.
- **Limits** (config): `max_txlf_trans_units` (100 000), `max_txlf_segments` (200 000),
  `max_txlf_group_depth` (32). Exceeding any of them fails closed with `TXLF_LIMIT_EXCEEDED`.

## 3. State model (`filters/txlf/segments.py`)

`SPEC_STATES` is the complete OASIS XLIFF 1.2 §3.3.1 `state` domain — **10 values**, `translated`
included (the specification table lists it as "Indicates that the item has been translated"). The
specification defines `state` as *"the status of a particular translation in a `<target>` or
`<bin-target>` element"*, so every value except `new` and `needs-translation` describes an
**existing** translation. `KNOWN_STATES == SPEC_STATES`: no vendor-specific state is assumed to
carry translatable content.

| OASIS `state` | OASIS meaning (§3.3.1) | Imported? | Platform status |
|---|---|---|---|
| `translated` | the item has been translated | **yes** | `translated` |
| `needs-review-translation` | only the text needs to be reviewed | **yes** | `translated` |
| `needs-adaptation` | only non-textual information needs adaptation | **yes** | `translated` (reported as `txlf.adaptation_state_imported`) |
| `needs-l10n` | text and non-textual information need adaptation | **yes** | `translated` (reported as `txlf.adaptation_state_imported`) |
| `needs-review-adaptation` | only non-textual information needs review | **yes** | `translated` (reported as `txlf.adaptation_state_imported`) |
| `needs-review-l10n` | text and non-textual information need review | **yes** | `translated` (reported as `txlf.adaptation_state_imported`) |
| `final` | the terminating state | **yes** | `reviewed` |
| `signed-off` | changes are reviewed and approved | **yes** | `reviewed` |
| `needs-translation` | the item needs to be translated | no | — (`txlf.target_state_not_imported`) |
| `new` | the item is new | no | — (`txlf.target_state_not_imported`) |
| any other value (e.g. `translated-by-robot`) | not defined by XLIFF 1.2 | no | — (`txlf.unknown_state_preserved`) |

`IMPORTABLE_STATES` and `NON_IMPORTABLE_STATES` therefore partition `KNOWN_STATES` exactly, and the
import decision reads `UnitState.importable` (which consults `IMPORTABLE_STATES` only). A test
asserts the partition over the whole domain, so a state can never silently fall between the two
constants.

**Why the adaptation states are imported.** The specification describes them as work items *on an
existing translation* ("only **non-textual** information needs adaptation" is explicitly not a
statement that the text is missing), so the shipped `<target>` is a real translation whose
non-textual aspects (formatting, images, layout) may still need work. Refusing it would delete
translator work on import. The text is imported as the **unverified** platform status `translated`
— never `confirmed` — so the outstanding work stays visible. Independent XLIFF importers read the
same values the same way: LILT populates its target from `needs-adaptation` and
`needs-review-adaptation` ("available translation"), and Lokalise maps `needs-adaptation`,
`needs-l10n` and `needs-review-adaptation` to an unverified translation. Because the platform
status cannot express "needs adaptation", every such import is also reported
(`txlf.adaptation_state_imported`, count in `stats["txlf"]["adaptation_state_targets"]`) so the
outstanding work is never silently presented as finished. This is OASIS-spec and
cross-importer evidence, not TXLF-specific evidence: the genuine TXLF samples inspected for this
milestone ship `state="needs-translation"`, `translated`, `final` and `signed-off` only, so no
Wordfast-specific behaviour is claimed for the adaptation states — they are handled exactly as the
XLIFF 1.2 attribute they are.

`state="needs-translation"`/`new` means "no translation yet": the shipped text is preserved in the
file and **not** imported as a translation (`txlf.target_state_not_imported`). An unknown `state`
is never guessed: the content is not imported, the value is preserved byte-for-byte, and the unit
is counted in `stats["txlf"]["unknown_state_units"]` with warning `txlf.unknown_state_preserved`.

Export mapping (platform status → written `state`): `draft → needs-translation`,
`translated → translated`, `confirmed → final`, `reviewed → signed-off`. Any other platform status
fails closed with `TXLF_STATE_NOT_REPRESENTABLE` (never silently coerced).

`gs4tr:editStatus`, `gs4tr:score`, `gs4tr:repscore` and `gs4tr:seginfo` are preserved. When a
target's text is replaced, the stale *match* attributes on that target (`state-qualifier`,
`gs4tr:score`, `gs4tr:repscore`, `gs4tr:seginfo`) are dropped, because they describe the previous
content; this is reported in `validation["stale_match_attributes_cleared"]`. Untouched units keep
theirs.

## 4. Inline model (`filters/txlf/inline.py`)

| XLIFF 1.2 element | Platform code | Notes |
|---|---|---|
| `<g>`, non-`seg` `<mrk mtype="generic">` | `<gN> … </gN>` | container pair, children re-nested |
| `<bpt>/<ept>`, `<bx>/<ex>` | `<gN> … </gN>` | delimiter pair matched by `id`; payload (`<b>`) is code, not text |
| `<it>`, `<et>` | `<xN/>` | isolated: modelled standalone, never paired |
| `<ph>` | `<phN/>` | payload preserved verbatim |
| `<x>` | `<xN/>` | standalone code |

Anything else fails closed: unknown XLIFF-namespace inline element (`TXLF_UNSUPPORTED_INLINE`),
foreign-namespace element, a gs4tr element *inside* segment content (it belongs beside the target),
`<mrk>` with a meaning-bearing `mtype` (`protected`, `term`, `comment`, … — flattening those into a
formatting code would invent semantics), `<mrk mtype="seg">` outside `<seg-source>`
(`TXLF_UNSUPPORTED_STRUCTURE`), unbalanced/crossed pairs (`TXLF_UNBALANCED_INLINE`).

Wordfast renumbers `bpt`/`ept` ids between source and target containers, so codes are minted per
unit (continuous across segmentation marks) and a target's codes are remapped onto *its own*
source's codes positionally; a length mismatch or conflicting reuse rejects the target
(`txlf.target_rejected_structural`) instead of importing a tag-mangled translation.

Placeholders in plain text (`{0}`, `%s`, `${name}`, ICU) are protected with the platform's shared
protection and must survive export.

## 5. Segment signatures (`filters/txlf/signature.py`)

`SegmentSignature(text, codes, kinds)` — normalized NFC/whitespace-collapsed text plus the ordered
inline-code profile. Comparison ignores `kinds` (which distinguishes `g:bold` from
`delimiter:x-bold:0`) and compares the ordered `codes` tuple, so two containers whose codes were
renumbered by Wordfast still match. `container_signature` is used for the source side,
`tagged_signature` for the platform's tagged text; they are directly comparable.
`profiles_match` / `describe_profile` produce the diagnostics.

## 6. Export (`filters/txlf/exporter.py`)

The uploaded TXLF **is** the skeleton. `reconstruct_txlf_document(source_path, export_nodes, …)`
never rebuilds the document from the platform model:

1. **Language gate first** (`filters/txlf/language.py`), on both the no-op and the rewrite path.
   Declared `source-language`/`target-language` values are read byte-for-byte and classified with
   the platform's single BCP 47 classifier (reused from `filters/mxliff/language.py`; no second
   normalisation system). Malformed → `TXLF_TARGET_LANGUAGE_MISMATCH` (`reason=…malformed`,
   http 422); mismatch → `reason=target_language_mismatch`.
2. **Plan.** For every unit: protected → refuse if a translation was supplied
   (`EXPORT_RECONSTRUCTION_FAILED`, `reason=protected_unit_has_node`), otherwise skip. Otherwise
   compute the desired segments; `None` target means "still untranslated ⇒ leave Wordfast's own
   target alone" (never replaced with source, never blanked).
3. **Apply.** Only the changed slots are rewritten: the `<target>` content (or, in a
   `<seg-source>` document, the matching `<mrk mtype="seg" mid>` content), the `state` attribute,
   and the removal of stale match attributes. `bpt`/`ept`/`ph`/`x`/`g` elements are rebuilt from
   the recorded `element_xml`, so ids, `ctype`, payload and nesting are byte-exact.
4. **Verify by re-parsing** the produced bytes: unit inventory (units, groups, skeletons, phases,
   tools, notes, alt-trans, `ws`, seg marks), per-unit source signatures, inline structure,
   protected units, language declarations and metadata must all match the source document; a
   `seg_marks` set may only grow (a previously target-less unit gaining a target). Failure ⇒
   `EXPORT_PACKAGE_VALIDATION_FAILED`, and the caller sees no deliverable.
5. **Determinism.** Repeated exports of the same inputs produce identical bytes (asserted).

**Zero-change export is byte-identical**, including a UTF-8 BOM and the original XML declaration:
the no-op path returns the stored source bytes without re-serialising, after the full validation
(language gate, inventory, protected units) has run — the no-op path cannot bypass validation.

Preserved verbatim on every rewrite: `<source>` content, the whole `<header>`
(`<skl><internal-file>`, `<phase-group>`, `<tool>`), every gs4tr file attribute, all unknown
attributes and elements, `<note>`, `<alt-trans>`, `<context-group>`, `gs4tr:ws`, `xml:lang` values
and the `<file>` declarations.

## 7. Security model

Import boundary (all asserted in `tests/security/test_txlf_import_security.py`):

- DTD/DOCTYPE and entity references → `XML_ENTITY_OR_DTD_DISALLOWED` (no entity expansion, no
  network, `huge_tree` never enabled);
- depth beyond `max_xml_depth` → `XML_DEPTH_EXCEEDED`; size beyond `max_single_xml_bytes` →
  `XML_PART_TOO_LARGE`;
- empty/UTF-16/ZIP/PDF/OLE2 payloads → typed refusals (`UPLOAD_EMPTY_FILE`,
  `TEXT_ENCODING_INVALID`, `TXLF_MALFORMED`, `EXTENSION_SIGNATURE_MISMATCH`,
  `LEGACY_BINARY_DOC_UNSUPPORTED`);
- malformed XML → `XML_MALFORMED`;
- dialect confusion (plain XLIFF, memoQ, XLIFF 2.0 named `.txlf`) → `TXLF_DIALECT_UNRECOGNIZED` /
  `TXLF_UNSUPPORTED_VERSION`;
- duplicate/missing unit ids → `TXLF_DUPLICATE_UNIT_ID` / `TXLF_MISSING_UNIT_ID`;
- unbalanced/foreign inline markup → `TXLF_UNBALANCED_INLINE` / `TXLF_UNSUPPORTED_INLINE`;
- limit breaches → `TXLF_LIMIT_EXCEEDED`;
- every rejection is a typed 4xx at the API boundary — never a 500 and never a silent
  down-conversion.

## 8. Fixtures and test commands

Fixtures: `backend/tests/fixtures/txlf_factory.py` — **synthetic**, reproducing the verified
genuine shapes (`basic_txlf`, `inline_codes_txlf`, `seg_source_txlf`,
`invalid_target_language_txlf`, `missing_target_language_txlf`, `mixed_language_files_txlf`,
`unknown_state_txlf`, `duplicate_unit_id_txlf`, `missing_unit_id_txlf`, `unbalanced_inline_txlf`,
`foreign_inline_txlf`, `plain_xliff_txlf`, `xliff2_named_txlf`, `memoq_named_txlf`, `xxe_txlf`,
`deep_group_txlf`, `many_units_txlf`).

```bash
# focused workflow + security suites
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest -q \
  backend/tests/integration/test_txlf_workflow.py \
  backend/tests/security/test_txlf_import_security.py -p no:randomly

# neighbouring dialects (cross-format regression)
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest -q \
  backend/tests/integration/test_xliff_interchange_workflow.py \
  backend/tests/integration/test_sdlxliff_workflow.py \
  backend/tests/integration/test_mqxliff_workflow.py \
  backend/tests/integration/test_mxliff_workflow.py \
  backend/tests/integration/test_xliff2_interchange_workflow.py -p no:randomly

# whole back end, PostgreSQL 16, migration chain
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests -q -p no:randomly
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests/postgres -q -p no:randomly
./scripts/verify_migrations.sh

# front end (format type / accept list / export label)
cd frontend && npm run typecheck && npm test && npm run build
```

### Test results (final verification run)

| Suite | Result |
|---|---|
| `test_txlf_workflow.py` | **63 passed**, 0 failed, 0 skipped |
| `test_txlf_import_security.py` | **23 passed**, 0 failed, 0 skipped |
| whole back end (`backend/tests`) | **1160 collected → 1159 passed**, 1 skipped (pre-existing: real Argos engine needs the optional `[argos]` dependency), 0 failed |
| PostgreSQL 16 suite (`backend/tests/postgres`) | **18 passed**, 0 failed (includes the new `0024` constraint/downgrade-guard test) |
| migration chain (`scripts/verify_migrations.sh`) | **PASSED**, head `0024_txlf_format` |
| neighbouring dialect regressions (XLIFF 1.2, SDLXLIFF, MQXLIFF, MXLIFF ×2, XLIFF 2.0) | **305 passed**, 0 failed, 0 skipped |
| front end typecheck / tests / build | typecheck clean; **62 passed, 3 skipped** (pre-existing skips); build succeeded |
| ruff on the new package/tests/migration | clean |

Counts are the collected totals of the run recorded for this revision (pytest JUnit XML,
`-p no:randomly`); nothing that was skipped is reported as passed.

## 9. Limitations (honest scope)

- **Tier-1 structural preview only.** A TXLF is a bilingual working file with a `<skl>`
  skeleton, not a paginated document; Tier-2 visual rendering is reported as **unsupported** in
  both the backend and sidecar capability matrices. No page preview is fabricated.
- **Counters and checksums are not recomputed** (`gs4tr:wordcount`,
  `gs4tr:total-segment-count`, `gs4tr:translated-segment-count`, `gs4tr:md5checksum`). They are
  preserved; see §0.3 and §10.
- **WFP6 confirmation semantics** are not claimed to round-trip (S8).
- **`gs4tr:system-attributes`** is an escaped vendor payload and is preserved, not parsed.
- **`<alt-trans>` is never imported** as a translation (matches the platform's interchange policy
  for other dialects).
- **Zipped Wordfast packages (`.glp`) are not supported** — a single plain-XML `.txlf` only.
- **Not implemented:** TXLF round-trip validation against a live Wordfast Pro installation; any
  Wordfast TM/TMX integration beyond the existing TMX workflow; split/merge of TXLF at TU
  granularity inside VeritasCAT (Wordfast's own split/merge remains the authority).

## 10. Wordfast-side preflight (before relying on a real round trip)

Run these once against the exact Wordfast edition in use, with a real job, before handing a
delivered TXLF to a customer:

1. Export a small job from Wordfast Pro → open the `.txlf` (a single XML file, not `.glp`) →
   confirm it carries `xmlns:gs4tr="http://www.gs4tr.org/schema/xliff-ext"` on the root and
   `gs4tr:*` attributes on `<file>`.
2. Upload it here, translate, export, and **re-import the deliverable** — segment count, identity
   and text must match.
3. Import the deliverable back into Wordfast Pro and check: segments show the translations; locked
   / `translate="no"` units are still locked; notes are intact; the original skeleton still opens
   in the target editor.
4. Run Wordfast's **Clean Up** on the deliverable and confirm the generated target document is the
   expected one.
5. Check whether the edition complains about `gs4tr:md5checksum` / `gs4tr:translated-segment-count`
   being stale after an external edit. If it does, record the behaviour: recomputing those values
   is **not** implemented (the algorithms are unverified) and would need a separate, evidence-based
   phase.
6. If a third-party tool is in the chain, verify the WFP6 confirmation status caveat (S8) against
   the actual edition rather than assuming it.
