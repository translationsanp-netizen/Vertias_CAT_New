# Phrase / Memsource MXLIFF specialist workflow (`mxliff`)

Status: implemented (`backend/app/filters/mxliff/`), delivery format `mxliff`
(Alembic `0023_mxliff_format`). Report §16.1–16.2 rule 1 (import XLIFF **by dialect**, never by
extension) and rule 2 (preserve unknown vendor extensions) govern this filter.

MXLIFF is **not** a renamed SDLXLIFF, memoQ MQXLIFF or generic XLIFF 1.2 file. It carries a
different namespace, a different segment-state model and — decisively — a different inline-markup
model (text-encoded `{n}` tokens instead of XLIFF inline elements). It is therefore implemented by
its own filter and is never routed through the memoQ, SDLXLIFF or generic XLIFF 1.2 parsers.

---

## 0. Evidence record (verified vs assumed)

### 0.1 Sources

| # | Source | What it establishes |
|---|---|---|
| E1 | Phrase Developer Hub — *Work with MXLIFF files*, `developers.phrase.com/en/guides/mxliff` (element/attribute reference + element tree) | namespace URI, root form, `file`/`group`/`trans-unit` structure, every `m:*` element and attribute listed below, `m:confirmed` semantics, mark/tag model, `m:comment` deprecation |
| E2 | Phrase Support — *Tags (TMS)* | MXLIFF stores inline marks as **plain-text numbered placeholders** (`{1}`, `{2>translatable<2}`) and stores their real content in `m:tunit-metadata` / `m:tunit-target-metadata`; **"MXLIFF does not use the XLIFF inline elements `<g>`, `<x>`, `<bpt>` or `<ept>`"** |
| E3 | Phrase Support — *Quality Assurance (QA)* | the same `{n}` / `{n>…<n}` notation in tag QA, joined-segment `{j}` tags, nested-tag checks |
| E4 | RWS Community — *Segment status mapping for mxliff files* | a reviewer-step file (`m:level="2"`) round-trips confirmation as `m:confirmed`, so **`m:confirmed` must be read together with `m:level`** |
| E5 | `jessegood/Leo.FileTypeSupport.MXLIFF` (`MXLIFFParser.cs`/`MXLIFFWriter.cs`), `RWS/Sdl-Community` *MXLIFF File Type* (`MXLIFFParser.cs`/`MXLIFFWriter.cs`/`MXLIFFSniffer.cs`), `bb-io/Phrase-TMS Apps.Memsource` (`MXLIFFHelper.cs`) | real-world readers: `m:confirmed` handled as an integer (`"0"`/`"1"`), `m:locked=="true"`, `<m:users>` used as the id→username map for comment authors, empty `<target>` falls back to `alt-trans` **in those tools only** |
| E6 | `gengo/memsource-wrap` (`memsource/lib/mxliff.py`), `piotr-bienkowski/XLIFF2Editor` (MXLIFF converter docs) | `m:score`/`m:gross-score` are `0..1` floats; numeric `{n}` ids reference `m:mark` entries while **letter ids (`{b>…<b}`, `{i>…<i}`) are intrinsic formatting and have no metadata entry**; the `{n>`/`<n}` markers are *flat and independent*, so "the notation permits sequences that do not nest cleanly" |
| F1–F7 | Seven genuine public MXLIFF files (see §8) | the concrete shapes this filter is tested against: two `m:version` generations (`2.5`, `2.9`, `2.15`), `m:level` `1`/`2`/`3`, `m:confirmed` values `0`/`1`/`2`/`3`, letter-id and numeric-id marks, `m:trans-origin="null"` (an **undocumented** value), empty `<target/>` + empty `<alt-trans><target/></alt-trans>`, `<m:extra><m:users>`, prefixed **and** unprefixed `<in-ctx-preview-skel>` |

### 0.2 Verified facts used by this filter

1. **Namespace.** `xmlns:m="http://www.memsource.com/mxlf/2.0"`, prefix `m`. The document root is
   the OASIS XLIFF 1.2 namespace with `version="1.2"` plus `m:version` and `m:level`
   (`<xliff xmlns="urn:oasis:names:tc:xliff:document:1.2" xmlns:m="http://www.memsource.com/mxlf/2.0"
   version="1.2" m:version="2.9" m:level="1">` — F1).
2. **`m:version`** is a converter version. E1 states it increments with each release and that
   readers must therefore **ignore unrecognised elements/attributes rather than fail**: unknown
   `m:*` payload is preserved, never interpreted.
3. **`m:level`** is the workflow level of the job the file was exported from (`1` = translate,
   `2`… = review steps; F1–F7 show `1`, `2`, `3`).
4. **`m:confirmed`** is *the workflow level at which the segment is confirmed* (E1), an integer,
   `0` = not confirmed (F1–F7 show `0`–`3`; E4 shows why it cannot be read without `m:level`).
5. **`m:locked`** ∈ `true`/`false` (E1; F1–F7 only show `false`). `m:locked-by` /
   `m:locked-by-detail` explain who locked a unit and are opaque to us.
6. **Inline marks are text tokens, not elements.** `{n}` standalone, `{n>…<n}` paired with
   translatable content, letter ids (`{i>…<i}`) for intrinsic formatting. Numeric ids are matched
   to `<m:mark id="n">` entries in `m:tunit-metadata` (source side) / `m:tunit-target-metadata`
   (target side) — E1/E2/E6. Standard XLIFF inline elements are *not* used.
7. **`<target>` holds the committed translation**; `<alt-trans origin="machine-trans"|"memsource-tm">`
   holds *suggestions* (with `match-quality`, `m:mt-id`/`tm-id`) and may be empty even when the
   target is not (F1, F4). The fallback some third-party tools implement (E5) is **not** Phrase
   behaviour and is not implemented here: importing an `alt-trans` suggestion as if it were the
   translator's committed text would fabricate a translation.
8. **`m:trans-origin`** is documented as `mt|tm|nt|rb` (E1, `rb` deprecated) but F4 contains
   `m:trans-origin="null"` ⇒ real files carry values outside the documented list. Provenance is
   therefore **preserved, never interpreted, never rewritten**.
9. **Metadata to preserve verbatim:** the whole `<header>` (`<note>`, `<m:metadata-schema>`,
   `<m:in-ctx-preview-skel>` — which appears both prefixed and unprefixed in the wild — and any
   unknown content), `<m:extra><m:users>`, `<context-group>` values, `<m:in-ctx-preview-metadata>`,
   `<m:prop>`, `<m:latest-trans-props>`, `<m:tunit-metadata>`, `<m:tunit-target-metadata>`,
   `<m:editing-stats>`, `<m:annotations>`, `<m:metadata>`, the deprecated `<m:comment>`, all `m:*`
   attributes, `<alt-trans>` and every unknown `m:*` element.
10. **Unit identity is positional, not id-based.** The public `trans-unit/@id` is
    `<task-uid>:<segment-index>` (`task-id:0`, `xyIwt4ilHYsXmzip_dc5:299`). Two exports of the
    *same* document in F3 carry different prefixes (`vNU1U475z55sQW0v1_dc6:0` vs
    `sSU1U475z55sQW0v1_dc5:0`) while the numeric suffix is unchanged ⇒ the **id prefix is an
    unstable per-export job/task uid**. Identity is `file + document-order index`, and the vendor
    id is only recorded (and required to be unique) for diagnostics.
11. **`.mxliff` is a plain UTF-8 XML document** (F1–F7); there is no evidence of a zipped MXLIFF
    container. Binary payloads are rejected with a dedicated diagnostic instead of being guessed.

### 0.3 Explicitly *not* verified (never relied on)

* Whether Phrase renumbers inline mark ids when a translator reorders tags.
* `m:confirmed` values above `m:level`, or in workflows with more than three levels.
* `<m:status>` — it appears in older third-party tooling discussions and in a stale VeritasCAT
  message, but **it is not in the Phrase reference and not in any of the seven genuine files**.
  This filter does not read, write or require it, and the code/docs no longer mention it as a
  MXLIFF state attribute.
* Whether an exported file is byte-stable across Phrase re-exports (F3 proves it is **not**: the
  same document exported twice differs in ids, attribute order and `m:version`). Re-import
  therefore relies on structural identity only.
* ICU `sub-trans-unit` context semantics, `m:repetition-exception`, `m:annotations` interpretation,
  comment authoring, match-rate/QPS recomputation.

---

## 1. Detection (`app/filters/detector.py` + `filters/mxliff/dialect.py`)

`.mxliff` maps to format `mxliff` (`SUPPORTED_DOCUMENT_FORMATS`, `EXTENSION_TO_FORMAT`), media type
`application/x-mxliff+xml; charset=utf-8`, canonical extension `.mxliff`.

Evidence-based validation, in order:

1. root element is `xliff` → otherwise `EXTENSION_SIGNATURE_MISMATCH`;
2. root is in the **exact** OASIS XLIFF 1.2 namespace → otherwise `XLIFF_NAMESPACE_MISMATCH`;
3. `version="1.2"` → otherwise `MXLIFF_UNSUPPORTED_VERSION` (XLIFF 2.0 keeps its own filter);
4. **Phrase `m:` namespace *usage*** (`m:version`/`m:level` on the root, or any `m:*` element /
   attribute — `m:confirmed`, `m:locked`, `tunit-metadata`, `mark`, `editing-stats`, `users`, …) →
   otherwise `MXLIFF_DIALECT_UNRECOGNIZED`.

A bare `xmlns:m` declaration with no usage is **not** evidence (a generic XLIFF file can declare an
unused prefix); the diagnostic reports `mx_namespace_declared_without_usage`.

Confusion handling (all fail closed, none silently falls back to another parser):

| Upload | Result |
|---|---|
| genuine MXLIFF named `.xlf` / `.xliff` | routed to this filter (dialect, not extension) |
| generic XLIFF 1.2 named `.mxliff` | `MXLIFF_DIALECT_UNRECOGNIZED` + "rename to `.xlf`" hint |
| memoQ MQXLIFF named `.mxliff` | `MXLIFF_DIALECT_UNRECOGNIZED` + "this is memoQ, rename to `.mqxliff`" hint |
| Phrase MXLIFF named `.mqxliff` | `MXLIFF_DIALECT_UNRECOGNIZED` + "rename to `.mxliff`" hint |
| Phrase MXLIFF named `.sdlxliff` | `SDLXLIFF_DIALECT_UNRECOGNIZED` (unchanged) |
| ZIP/OLE2 payload named `.mxliff` | `MXLIFF_PACKAGE_UNSUPPORTED` |
| `.mqxliff`, `.sdlxliff`, `.xlf` XLIFF 1.2 and XLIFF 2.0 documents | **unchanged** detection |

The import path re-validates everything after detection (`.mxliff` extension alone is never
trusted anywhere in the pipeline).

## 2. Document model

* `<file>` → one *part*; key = `@original` (fallback `@id`, `m:task-id`, `file-<index>`), duplicates
  suffixed. `source-language`/`target-language` are validated and used for carry-over gating.
* `<body>` → `<group>` (nested, depth-capped) → `<trans-unit>`.
* **One CAT node and one CAT segment per `<trans-unit>`** — Phrase already segmented the document
  (no `<seg-source>`, no `<mrk mtype="seg">`). Node `structural_path` = `"<part>#tu-<index>"`,
  segment key = `"… #seg-0"`. Sentence re-segmentation is disabled.
* Protected (never offered for translation, never rewritten): `m:locked="true"` (or any value that
  is not an explicit "not locked"), `translate="no"` on the unit, a group, or the file. Unknown
  `m:locked` values are treated as locked and reported.
* `<m:extra>`, `<header>`, comments, annotations and all vendor metadata are preserved and reported
  as *preserved but not editable*.

## 3. State model (`filters/mxliff/segments.py`)

Read (`m:level` = file workflow level, `m:confirmed` = level at which confirmed):

| file condition | platform status |
|---|---|
| locked / `translate="no"` | *protected* (no segment) |
| `m:confirmed` absent, no target text | `untranslated` |
| `m:confirmed="0"` + target text | `translated` (unconfirmed content) |
| `0 < confirmed < level` | `confirmed` (confirmed at an earlier workflow step) |
| `level > 1` and `confirmed >= level` | `reviewed` (confirmed at the file's review step) |
| `level == 1` and `confirmed >= 1` | `confirmed` |
| non-integer / negative / `confirmed > level` | **unknown state**: preserved, imported as unconfirmed, export refused |

Write (only for units whose translation actually changed):

| platform status | `m:confirmed` written |
|---|---|
| `draft`, `translated` | `"0"` |
| `confirmed` | `"1"` |
| `reviewed` | `str(level)` — requires `level >= 2`, otherwise `MXLIFF_STATE_NOT_REPRESENTABLE` |

Nothing else is recomputed: `m:locked`, `m:score`, `m:gross-score`, `m:trans-origin`,
`m:trans-origin-detail`, `m:latest-trans-props`, `alt-trans`, `m:created-*`, `m:modified-*`,
`m:editing-stats` and `m:level-edited` are never touched (§5 of E1: Phrase recomputes match
statistics on re-import; we refuse to fabricate provenance).

## 4. Inline model (`filters/mxliff/inline.py`)

The segment text is tokenised into the platform's canonical tagged representation. Three distinct
identifiers are involved and are **not** interchangeable:

1. the **vendor identifier** — Phrase's own mark id, the `n` in `{n}` / `{n>…<n}` (numeric), or
   `i` in `{i>…<i}` (letter, intrinsic formatting). This is the id `m:tunit-metadata` /
   `m:tunit-target-metadata` and Phrase QA refer to;
2. the **platform tag code** — the `<xN/>` / `<gN>` / `<phN>` code stored in `Segment` text and in
   the editor. It is *not* the vendor id: codes are allocated as sequential per-family counters in
   **first-appearance order of the source segment** (`x1, x2, …` for standalone marks, `g1, g2, …`
   for paired marks — numeric and letter ids share the `g` counter — `ph1, ph2, …` for
   placeholders). `{5}` therefore becomes `<x1/>`, not `<x5/>`;
3. the **`native_ref`** recorded in the tag registry for each code, which keeps the vendor identity
   (and, for placeholders, the exact protected text) so export can re-emit the original spelling.

| MXLIFF token | platform tag | registry `native_ref` |
|---|---|---|
| `{n}` | `<xK/>` (K = next `x` counter) | `{"kind": "mx_standalone", "mx_id": "n", "intrinsic": false}` |
| `{n>text<n}` | `<gK>text</gK>` (K = next `g` counter) | `{"kind": "mx_pair", "mx_id": "n", "intrinsic": false}` |
| `{i>text<i}` (letter id) | `<gK>text</gK>` | `{"kind": "mx_pair", "mx_id": "i", "intrinsic": true}` |
| `{var}`, `{{var}}`, `%s`, ICU, literal `<g1>` lookalikes | `<phK/>` | `{"kind": "placeholder", "raw": "<original text>"}` |

Example (source `{1}{2>grassetto<2} e {i>Page <i}{3} con {{user}}.`):

```
tagged:  <x1/><g1>grassetto</g1> e <g2>Page </g2><x2/> con <ph1/>.
         x1 ← vendor id 1     g1 ← vendor id 2
         g2 ← vendor id i     x2 ← vendor id 3     ph1 ← "{{user}}"
```

How the identifiers are used, and why the indirection matters:

* **Reconstruction is by `native_ref`, not by code arithmetic.** `render_segment_text` walks the
  tagged AST and looks each code up in the registry, emitting `{mx_id}` / `{mx_id>…<mx_id}` /
  `{i>…<i}` (or the protected raw text for a placeholder). A re-indexed platform code therefore
  cannot change the vendor spelling in the deliverable.
* **A carried-over target is expressed on the source's codes.** Tokenising a `<target>` passes the
  source registry as `reuse_registry`, so the same vendor id receives the same platform code
  regardless of target word order; a vendor id that the source does not declare fails closed
  (`MXLIFF_UNSUPPORTED_INLINE`, reason `unknown_mark_id`) instead of inventing a tag.
* **Order-insensitive compatibility.** Source/target comparison uses the *vendor* multiset
  (`token_ids`, `placeholder_raws`), never the platform code numbers, so a legitimate tag
  reordering still matches while a dropped/added/duplicated mark does not (see §5).
* Pairing is validated with a stack: an unpaired opener, a stray closer, a crossed pair or a
  standalone use of an open id fails closed with `MXLIFF_UNSUPPORTED_INLINE` (E6 documents that the
  notation can produce sequences that do not nest; those are refused, never flattened).
* Nested pairs are supported and preserved. Text ordering, attributes and vendor ids are preserved.
* Mark *content* (`m:tunit-metadata`/`m:tunit-target-metadata`) is never regenerated; because the
  vendor-id set of a translation must equal the source's, the existing metadata stays valid.

## 5. Segment signatures (`filters/mxliff/signature.py`)

A signature is `(text, ordered code descriptors, placeholder multiset)`. Both sides go through the
*same* renderer (`render_segment_text`) before comparison, so a live `<target>` and platform tagged
text can never produce false mismatches. `structural_profile()` sorts codes and placeholders, so a
legitimately reordered translation still matches; `current == desired` (ordered) is used for no-op
detection.

Target carry-over (`parser.py`) imports a shipped translation as revision 1 with `origin="import"`
only when **all** of these hold:

1. the unit is not locked / `translate="no"`;
2. the file declares `target-language` and it matches the project target locale;
3. the state is not unknown;
4. `<target>` has text (empty target ⇒ nothing to import; `alt-trans` is never used);
5. tokenising the target succeeds and its mx-token multiset + placeholder multiset equal the
   source's.

Otherwise nothing is imported, the original bytes stay untouched, and a typed warning explains why
(`mxliff.target_rejected_structural`, `mxliff.target_state_not_imported`,
`mxliff.targets_language_skipped`, …).

## 6. Export (`filters/mxliff/exporter.py`)

Guarantees, each asserted by the tests:

1. **Zero change ⇒ the uploaded bytes are returned unchanged** (byte-identical, BOM included,
   `no_op_byte_identical: true`).
2. **Only verified fields are rewritten**: the `<target>` character data of changed units and
   `m:confirmed`. `<source>`, `<header>`, `<m:extra>`, metadata, comments, annotations, notes,
   context, `alt-trans`, locked units and unknown extensions are untouched.
3. **Fail closed**: a translation that loses/reorders/duplicates an mx token, a stale/unknown
   state, an unrepresentable status, or a multi-segment payload raises
   `EXPORT_RECONSTRUCTION_FAILED` / `MXLIFF_UNKNOWN_STATE` / `MXLIFF_STATE_NOT_REPRESENTABLE` /
   `MXLIFF_UNSUPPORTED_INLINE`.
4. **The deliverable is re-parsed and validated** before it is returned: unit inventory, per-unit
   source signature, protected-unit state, preserved-metadata inventory (`m:*` element/attribute
   counts never decrease), the expected target signature, and that untouched units kept both their
   attributes and their targets. Any deviation raises `EXPORT_PACKAGE_VALIDATION_FAILED`.
5. **Deterministic**: the same input twice produces identical bytes.
6. `strip_cdata=False` is used when parsing (the header preview skeleton and `m:mark` contents are
   CDATA-defined XHTML payloads; re-escaping them would corrupt them).

### 6.1 Export-side target-language integrity (`filters/mxliff/language.py`)

Import declines to carry over shipped targets when the declared language does not match the
project (§5). Export enforces the mirror rule, because writing translations into a document that
declares a different language would hand Phrase a bilingual file labelled with the wrong language:

| Check (runs **before** any modification, on both the no-op and the rewritten path) | Reason on failure |
|---|---|
| The authoritative export locale (project / source-file-version `target_locale`, passed by `export_document_native`) exists | `export_target_locale_missing` |
| …has no raw structural defect and is a usable BCP 47 tag | `export_target_locale_malformed` / `_unsupported` / `_unusable` |
| The document contains at least one `<file>` | `no_file_elements` |
| Every `<file>` declares a `target-language` | `target_language_missing` |
| Every declared value has no raw structural defect and is a usable BCP 47 tag | `target_language_malformed` / `_unsupported` / `_unusable` |
| All `<file>` elements declare the *same* language (no mixed-language package) | `mixed_target_languages` |
| That language equals the authoritative export locale (canonical BCP 47 via `app.domain.identifiers.canonicalize_bcp47`) | `target_language_mismatch` |

Top-level code is always `MXLIFF_TARGET_LANGUAGE_MISMATCH` (HTTP 422). The diagnostics carry
`bcp47_class`, `bcp47_violation` (the specific production or policy rule) and, for the file path,
`rejected_target_languages` with one entry per offending `<file>`.

* The authoritative locale is the **project/source-file-version** target locale; the filename and the
  document's own declaration are never trusted as the source of truth.
* Comparison uses the platform's single canonicalisation utility, so `it-it` (Phrase's spelling),
  `it-IT` and `IT_it` are the same language, while `fa-AF`/`prs` remain distinct from `ps-AF`.
* **Raw structure is checked before normalisation.** `canonicalize_bcp47` fixes case and `_`/`-`
  separators **and drops empty subtags**, so `it-`, `-it` and `it--IT` canonicalise to `it` / `it-IT`.
  A check made only on the canonical form therefore accepted malformed declarations (a real defect
  in an earlier revision). The *original* value is validated first —
  `leading_separator`, `trailing_separator`, `consecutive_separators`, `surrounding_whitespace`,
  `internal_whitespace`, `invalid_character` — and only then normalised. The canonicalizer is
  unchanged and remains the single normaliser; padding is **not** silently trimmed, for file
  declarations or for the project locale.
* **The raw declaration reaches the gate unmodified.** `declared_file_languages()` returns the
  `target-language` attribute **byte-for-byte**; it does not `.strip()`, case-fold or otherwise
  repair it. An earlier revision trimmed it there, which defeated the raw check entirely: `" it-IT"`
  and `"it-IT "` arrived already repaired (the canonicalizer trims the ends too) and exported
  successfully. The same function feeds the post-export `verify_languages_unchanged()` comparison,
  so keeping the value raw is also what makes "declarations are never rewritten" checkable
  byte-for-byte. `source-language` is informational only (it is not part of the gate) and stays
  trimmed for readable diagnostics. No other code path trims the declaration before validation: the
  parser canonicalises a *copy* for its mismatch warning and never writes it back, and the exporter
  serialises the attributes verbatim.
* **Syntax is validated, not just normalised.** After normalisation the tag is walked against the
  RFC 5646 §2.1 productions — `language` (2–8 alpha) `["-" script]` (4 alpha) `["-" region]`
  (2 alpha / 3 digits) `*("-" variant)` (5–8 alphanum, or digit + 3 alphanum, unique)
  `*("-" extension)` (non-`x` singleton + 1+ subtags of 2–8 alphanum, unique singletons)
  `["-" privateuse]` (`x` + 1+ subtags of 1–8 alphanum), plus the `privateuse` and `grandfathered`
  productions. Malformed sequences a permissive "dash-separated chunks" pattern would accept are
  refused: `it-a` (empty extension), `it-12` (two-digit subtag), `en-US-x` (empty private use),
  `de-DE-1901-1901` (duplicate variant), `en-a-foo-a-bar` (duplicate singleton),
  `it-123456789` (nine-character subtag).

### 6.1.1 Three refusal classes (terminology)

RFC 5646 defines three productions — `langtag`, `privateuse`, `grandfathered` — and **not every
well-formed tag identifies a target language this filter can use**. Refusals are therefore reported
in three distinct classes (`bcp47_class`), and the diagnostic reason suffix matches the class. A
policy refusal is never described as malformed syntax:

| `bcp47_class` | Meaning | Examples | Reason suffix |
|---|---|---|---|
| `invalid_syntax` | Not well-formed BCP 47 | `it-`, `-it`, `it--IT`, `it-a`, `it-12`, `en-US-x`, `de-DE-1901-1901`, `x` | `_malformed` |
| `unsupported_form` | **Well-formed** BCP 47 this filter refuses by policy | `i-klingon`, `en-GB-oed`, `zh-min-nan`, `sgn-BE-FR` (registered **grandfathered**); `zh-cmn-Hans`, `it-abc` (**extlang**) | `_unsupported` |
| `unusable_target` | **Well-formed** BCP 47 that cannot identify one target language | `und`, `und-US`, `mul`, `zxx`, `x-private` (**private-use-only**) | `_unusable` |

Why the two non-syntax refusals exist:

* **grandfathered** tags are registered BCP 47 (RFC 5646 §2.2.8). They are refused rather than
  mapped to their modern equivalents (`i-klingon` → `tlh`): the mapping is a registration detail, and
  silently substituting a different tag in a deliverable is exactly the kind of inference this
  filter avoids. Phrase writes modern tags.
* **extlang** forms (`zh-cmn-Hans`, and any 3-letter subtag in extlang position, registered or not)
  cannot be distinguished from unregistered junk without a subtag registry, which this platform does
  not bundle. Fail closed instead of guessing; `it-abc` and `zh-cmn-Hans` are therefore reported as
  `unverifiable_extlang` — an unsupported form, **not** a syntax error.
* **private-use-only** (`x-private`) is valid `privateuse` syntax but declares no language.
  `und` / `mul` / `zxx` are legal ISO 639-2 codes that likewise do not identify one language.

`check_bcp47_tag()` answers the **syntax** question (all three classes above except
`invalid_syntax` return `True`); `classify_bcp47_tag()` and `is_usable_target_language_tag()` answer
the **usability** question. No claim of complete RFC 5646 *support* is made — the filter validates
syntax and refuses the forms above by policy.
* Language declarations are **never rewritten** to make validation pass; after reconstruction the
  `source-language` / `target-language` attributes are re-read and compared with the input
  (`EXPORT_PACKAGE_VALIDATION_FAILED`, reason `language_declaration_changed`).
* The gate is recorded in `validation_report` (`target_language_validated: true` plus the per-file
  `languages` inventory) so a delivery can be audited after the fact.
* Both the byte-identical path and the rewrite path run the gate: a no-op export cannot bypass it.

## 7. Security model

* Hardened XML boundary shared with every XML format: no DTD/DOCTYPE, no entity expansion, no
  network, `huge_tree=False`, depth cap (`max_xml_depth` + `max_mxliff_group_depth`), per-part size
  cap (`max_single_xml_bytes`).
* Per-file ceilings: `max_mxliff_trans_units` (100 000), `max_mxliff_segments` (200 000) →
  `MXLIFF_LIMIT_EXCEEDED`.
* Export language integrity (§6.1): a missing/invalid/differing `target-language`, or a
  mixed-language package, aborts the export with `MXLIFF_TARGET_LANGUAGE_MISMATCH` before the
  document is modified; language declarations are re-verified unchanged afterwards.
* Structural rejection: duplicate / missing unit ids, multiple `<source>` or `<target>`,
  `<seg-source>`, `<mrk mtype="seg">`, nested `<trans-unit>`, foreign-namespace elements inside a
  unit, memoQ constructs inside a unit, unsupported inline markup.
* No execution, no resolution of any vendor URL, no network access of any kind.
* Tenant isolation, authentication and artifact handling are untouched: MXLIFF is served by the
  existing `export_document` job path.

## 8. Fixtures and test commands

Genuine public fixtures consulted for the model (not redistributed; the tests use synthetic
fixtures to avoid third-party redistribution and licensing questions):

| id | file |
|---|---|
| F1 | `capybara-translation/xlfql` — `data/sample.mxliff` (`m:version="2.15"`, `m:level="1"`, `m:tunit-metadata`, `<m:extra><m:users>`, unprefixed `<in-ctx-preview-skel>`) |
| F2 | `bountonw/translate` — `.tms/assets/__GC_lo/__cat_01_raw/GC08-en-lo-T.mxliff` (`m:version="2.9"`, prefixed `m:in-ctx-preview-skel`, 540 groups) |
| F4 | `bountonw/translate` — `.tms/assets/__GC_lo/__cat_01_raw/GC11-en-lo-T.mxliff` (letter-id pairs `{i>Page <i}`, `m:trans-origin="mt"`, empty `alt-trans` targets) |
| F3 | `ufal/nmt-pe-effects-2021` — `docs/memsource/revisions/revision-1-en-cs-R.mxliff`, `revision-7-en-cs-R.mxliff` (same document exported twice ⇒ unstable id prefixes) |
| F5 | `bountonw/translate` — `.tms/assets/__CS_lo_01_raw/CS_01-en-lo-T.mxliff` (`m:level="2"`, `m:confirmed` `1` **and** `2`) |
| F6 | `bountonw/translate` — `.tms/assets/__random_th_02_edit/OHC_298_4-en-th-RE.mxliff` (`m:level="3"`, `m:confirmed="3"`) |
| F7 | `bountonw/translate` — `.tms/assets/__random_th_02_edit/ST_18870818_10-en-th-RE.mxliff` |

Synthetic fixtures: `backend/tests/fixtures/mxliff_factory.py` (clearly labelled synthetic — no
customer, project or vendor data).

```bash
# focused
backend/.venv/bin/python -m pytest -q backend/tests/integration/test_mxliff_workflow.py
backend/.venv/bin/python -m pytest -q backend/tests/integration/test_mxliff_export_language_integrity.py
backend/.venv/bin/python -m pytest -q backend/tests/security/test_mxliff_import_security.py
# regression of the neighbouring dialects
backend/.venv/bin/python -m pytest -q backend/tests/integration/test_mqxliff_workflow.py \
  backend/tests/integration/test_sdlxliff_workflow.py backend/tests/integration/test_xliff_interchange_workflow.py
# full back end + PostgreSQL 16
backend/.venv/bin/python -m pytest -q backend/tests
python scripts/verify_pg16_migrations.py /tmp/pg16.xml
./scripts/verify_migrations.sh
# front end
cd frontend && npm run typecheck && npm test && npm run build
```

### Test results (final verification run)

| Suite | Result |
|---|---|
| `backend/tests/integration/test_mxliff_workflow.py` | 69 passed, 0 failed, 0 skipped |
| `backend/tests/integration/test_mxliff_export_language_integrity.py` | 104 passed, 0 failed, 0 skipped |
| `backend/tests/security/test_mxliff_import_security.py` | 38 passed, 0 failed, 0 skipped |
| `backend/tests/integration/test_mqxliff_workflow.py` (memoQ regression) | 54 passed, 0 failed, 0 skipped |
| `backend/tests/security/test_mqxliff_import_security.py` (memoQ regression) | 36 passed, 0 failed, 0 skipped |
| exact format-inventory suites (e2e multiformat, IDML, Phase 3 sidecar, Phase 4 PDF/OCR, YAML) | 45 passed, 0 failed, 0 skipped |
| SDLXLIFF / XLIFF 1.2 / XLIFF 2.0 suites (incl. the XLIFF interchange format inventory) | 78 passed, 0 failed, 0 skipped |
| full backend suite (`backend/tests`) | **1073 passed, 1 skipped** (the skip is the pre-existing optional Argos real-engine suite: `install backend[argos]`), 0 failed |
| PostgreSQL 16 suite (`backend/tests/postgres`) | **17 passed**, 0 failed, 0 skipped |
| `scripts/verify_migrations.sh` | PASSED — base → `0023_mxliff_format` → base → `0023_mxliff_format` (head asserted) |
| frontend | `npm run typecheck` clean, `npm test` **62 passed / 3 skipped** (pre-existing skips), `npm run build` OK |
| lint | `ruff check` clean on every **new** file (`filters/mxliff/*`, the fixture factory, both test files, `0023_mxliff_format.py`, `scripts/verify_pg16_migrations.py`). The modified pre-existing files keep their pre-existing rule profile (`ISC004` implicit concatenation in `capability_matrix.py`, `SIM117` nested `with` in the PG16 suite — the new entries follow the same local style as their neighbours); `ruff check` is not a CI gate in this repository |

## 9. Limitations (honest scope)

* **No visual rendering.** MXLIFF is a bilingual working container with no page geometry; Tier-1
  structural preview only, `supported=False` in the backend and sidecar capability matrices. The
  embedded `<m:in-ctx-preview-skel>` XHTML is preserved, **not** rendered as a page preview.
* **No live Phrase testing.** Nothing in this milestone was verified against a live Phrase TMS
  account, a real job download, or the Phrase API. Everything above is either public
  documentation, public real-world files, or synthetic fixtures derived from them.
* **States beyond the verified model are refused, not guessed**: unrepresentable `reviewed` on a
  `m:level="1"` file, unknown `m:confirmed` values, unknown `m:locked` values.
* **Language tags are syntax-validated, not registry-validated.** Well-formedness follows RFC 5646
  §2.1; subtag *registration* is not checked (no subtag registry is bundled). Grandfathered tags,
  extlang forms, private-use-only tags and `und`/`mul`/`zxx` are **well-formed but out of scope** and
  are refused with the matching class rather than interpreted (§6.1.1). A declaration can therefore
  be rejected for being unsupported or unusable — never silently rewritten or "corrected".
* **Provenance is preserved, not recomputed**: `m:score`, `m:gross-score`, `m:trans-origin`,
  `m:latest-trans-props` and `alt-trans` keep their original values on rewritten units. Phrase
  recalculates match statistics when the deliverable is imported back; we do not fabricate QPS.
* **Not implemented**: `.mxlz`/zipped containers, `<m:status>` (not part of the verified model),
  `m:annotations` authoring, ICU `sub-trans-unit` handling, `m:repetition-exception` semantics,
  comment authoring, XLIFF 2.x Phrase exports, and any Phrase API integration.
* **Metadata is preserved as-is**: `m:modified-at`/`m:modified-by` are not updated (VeritasCAT users
  are not Phrase users; inventing a Phrase user id would be false attribution).

## 10. Phrase-side preflight (before relying on a real round trip)

1. Download a job as **Bilingual MXLIFF** from Phrase TMS (not "MXLIFF for external tools" if that
   option exists; not a `.mxlz` package).
2. Confirm the file starts with `<xliff ... version="1.2" m:version="…" m:level="…">` and contains
   `<m:tunit-metadata>` / `m:confirmed`.
3. Import → translate → export in VeritasCAT, then upload the deliverable back into the same Phrase
   job and check: segment count unchanged, source text unchanged, tags not reported as broken by
   Phrase QA (Tags & formatting), confirmation level as intended.
4. Verify comments/annotations/custom fields are still visible in Phrase after the round trip.
5. If the job runs a review workflow (`m:level` ≥ 2), confirm the mapping of `reviewed` →
   `m:confirmed="<level>"` matches the reviewer step in that account.
