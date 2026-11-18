# Apple String Resources Workflow (`.strings`, `.stringsdict`, `.xcstrings`)

Status: **implemented** (`backend/app/filters/apple_localization/`, delivery formats
`apple_strings`, `apple_stringsdict`, `xcstrings`, migration `0028_apple_localization_format`).
This is a dedicated specialist workflow — **not** the generic text/XML/JSON filters with an
Apple label.

Apple ships three unrelated localization grammars that all look like something else:

* `.strings` is an **OpenStep property list** (`"key" = "value";`) that the generic text
  path would happily treat as prose and re-indent;
* `.stringsdict` is an **XML property list of plural-rule dictionaries**; a generic XML
  round-trip flattens `%#@rooms@` into an ordinary string and loses every plural category;
* `.xcstrings` is **String Catalog JSON** with per-language, per-variation leaves; a generic
  JSON resource import would offer `state`, `extractionState` and device variations to
  translators as if they were text.

Each of those failure modes is silent and corrupts the app at runtime, so this workflow
makes the guarantees explicit, typed and testable.

---

## 1. Supported document shapes

| Format | Grammar | Encodings accepted |
|---|---|---|
| `apple_strings` (`.strings`) | OpenStep/ASCII string table: `"key" = "value";` with `/* … */` and `// …` comments, optional unquoted tokens, C-style escapes (`\n \t \r \" \' \\ \a \b \f \v`, `\Uxxxx` with a lenient `\uxxxx`
spelling, 1–3 digit octal) | UTF-8 (with or without BOM), UTF-16LE/BE **with** BOM |
| `apple_stringsdict` (`.stringsdict`) | XML property list: top-level `<dict>` of key → `<dict>` containing `NSStringLocalizedFormatKey`, one or more variable dictionaries, and plural categories | UTF-8 (with or without BOM), UTF-16LE/BE **with** BOM |
| `xcstrings` (`.xcstrings`) | String Catalog JSON (`version`, `sourceLanguage`, `strings`), versions `1.0` (Xcode 15–25) and `1.1` (Xcode 26) | UTF-8 only (JSON), BOM tolerated |

**Refused by design, with typed diagnostics** (never a best-effort guess):

* UTF-32 (its BOM starts with the UTF-16LE BOM, so it is detected *before* UTF-16 to avoid
  NUL-interleaved garbage), BOM-less UTF-16, and non-UTF-8 byte sequences
  (`APPLE_UNSUPPORTED_ENCODING` with `reason`: `utf32_unsupported`,
  `utf16_without_bom`, `invalid_byte_sequence`);
* the property-list *spelling* of `.strings` (Apple allows it, this workflow does not read
  it) and binary plists — refused with a conversion hint
  (`APPLE_STRINGS_UNSUPPORTED_STRUCTURE`, `reason`: `xml_plist_strings`,
  `binary_plist_strings`), because a plist parser would silently accept a file whose
  comments and layout this workflow promises to preserve;
* octal escapes in the NeXTSTEP high range (`\200`–`\377`): the historical NeXTSTEP →
  Unicode mapping is not applied rather than approximated — `APPLE_STRINGS_MALFORMED_ESCAPE`
  with `reason: "nextstep_high_octal_unsupported"`;
* `.xcstrings` versions outside `1.0`/`1.1`
  (`APPLE_XCSTRINGS_UNSUPPORTED_VERSION` with `catalog_version`), because the schema is not
  public and guessing a future version's semantics would be dishonest.

The `.xcstrings` structure documented here is the **observed** shape emitted by Xcode
(a secondary source, see §10); Apple publishes no schema and no versioned specification, so
unknown fields are always preserved verbatim instead of being "validated away".

---

## 2. Identity and segmentation

| Format | Node identity (`structural_path`) | Unit |
|---|---|---|
| `.strings` | `key:<key>` | the entry's value string |
| `.stringsdict` | `key:<key>\u0001format` and `key:<key>\u0001<variable>\u0001<category>` | the format string, and each plural category of each plural-rule variable |
| `.xcstrings` | `catalog:<key>`, `catalog:<key>\|plural:few`, `catalog:<key>\|plural:one\|device:iphone` | each localization leaf of the source language (or the key itself when the key *is* the source text) |

* One node, one segment (`segment_sentences=False`, ordinal pinned to `0`): a UI string must
  carry its whole placeholder set, so sentence splitting is disabled for all three formats.
  `context_key` is the unit identity, so identical strings in different plural categories,
  device variations or table keys can never share translation memory.
* `.stringsdict` plural categories are **independent units** — never merged and never
  synthesised. Arabics needs six categories where English needs two; a workflow that derives
  target categories from English rules is wrong by construction.
* Duplicate identities are refused, not collapsed: duplicate `.strings` keys
  (`APPLE_STRINGS_DUPLICATE_KEY`), duplicate categories/variables/format keys
  (`APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE`) and duplicate JSON members
  (`APPLE_XCSTRINGS_DUPLICATE_KEY`, detected by the span-exact JSON scanner — Python's
  `json.loads` would silently keep the last one). The exporter additionally refuses to
  invent an identity that is not in the reloaded skeleton.
* Empty values are skipped with `apple.empty_values_skipped` and stay byte-identical on
  export; they are not turned into empty segments.

---

## 3. Detection, isolation and precedence

Detection is **structure first, extension second**. The extension only proposes a candidate
dialect and the dialect's own parser decides:

* `.strings` must parse as an OpenStep string table with at least one entry; XML/plist/JSON
  content under that extension is refused with an explicit code rather than routed to a
  generic filter;
* `.stringsdict` must be a hardened XML parse whose root is `<plist>` with exactly one
  top-level `<dict>`; a non-plist `.stringsdict` is refused;
* `.xcstrings` must be JSON whose root object carries `version` + `sourceLanguage` +
  `strings`;
* a **`.json` file that really is a String Catalog** is detected as `xcstrings` from its
  content (the same three key structural evidence), and a **`.xml` file that really is a
  stringsdict** is detected from its `NSStringLocalizedFormatKey` property-list structure;
* generic JSON (including JSON that has a `version` field) and generic XML stays exactly
  what it was — covered by negative tests in both the unit and security suites.

The Apple formats are registered in the filter registry and take precedence over the generic
text/XML/JSON fall-throughs (which are terminal). They never reclassify an existing
document, never claim a page-preview capability, and never touch the DOCX pipeline.

---

## 4. Value protection

**Foundation format specifiers** are tokenised into atomic `<phN/>` placeholders:
`%[argnum$][flags][width][.precision][length]<conversion>` over Apple's documented
conversions (`@ d D i u U o O x X f F e E g G a A c C s S p`) plus literal `%%`.
Flags (`-+ #0'`), width/precision (including `*`), length modifiers (`hh h ll l q L z t j`)
and positional argument references are part of the token, so a translator cannot turn
`%1$@` into `%1$d`, `%ld` into `%d`, or `%.2f` into `%f`.

Rules enforced at export:

* the **multiset of raw specifiers must match exactly** between source and translation —
  reordering is allowed (positional placeform), removal, duplication, editing and invention
  are refused (`APPLE_PLACEHOLDER_MISMATCH` with `missing_tokens` / `unexpected_tokens`
  counts only);
* a malformed conversion in the *source* is refused at import
  (`APPLE_MALFORMED_PLACEHOLDER` with `reason`: `unknown_conversion` for a letter that is not
  an Apple conversion — `%q`, `%n`, `%b` — `length_modifier_not_allowed` for `%l@`, and
  `argument_index_too_long` / `width_too_long` / `precision_too_long`);
* a single `%` that cannot start a conversion (for example the `%` in `100% complete`) is
  protected as a literal-percent token, counted in `stats.literal_percent_tokens` and
  reported once — Apple requires `%%`, but refusing real-world prose would be worse than
  protecting it, and a translator still cannot add or drop one silently;
* **`%#@name@` references** in a `NSStringLocalizedFormatKey` (and in `.xcstrings`
  substitution-bearing values) are protected whole; a reference to an undeclared
  `.stringsdict` variable is refused (`APPLE_STRINGSDICT_UNKNOWN_VARIABLE_REF` with
  `undeclared_variables`), never silently left to crash at runtime;
* Apple's documented `%n$#@variable@` form is covered by the same token grammar.

**Document-level escaping** is never exposed to translators: `.strings` values are decoded
on import and re-escaped on export (`\" \\ \n \t \r`, `\Uxxxx` for remaining control
characters), `.stringsdict` values are XML-escaped (`& < >` plus `&#13;` for CR), and
`.xcstrings` values are JSON-escaped. The translator edits prose, not syntax.

---

## 5. Preservation guarantees and export verification

* **No-op export is byte-identical.** With no active translation the original bytes are
  returned untouched (no decode/re-encode round trip), for UTF-16 and CRLF files too.
* **Changed export is byte-surgical.** Only the value content span of a translated unit is
  replaced. Comments, key order, whitespace, indentation, quoting style, the XML
  declaration, Apple's plist DOCTYPE, unknown `.stringsdict` metadata, `.xcstrings` states,
  `extractionState`, `shouldTranslate`, `substitutions`, unknown top-level/entry fields and
  every untouched value keep their exact bytes. The exporter then masks the authorised
  spans in the source and in the output and requires the two masked texts to be **equal**.
* **Skeleton tampering is refused.** Every unit carries the SHA-256 of the value it was
  imported from; if the uploaded skeleton's value changed between import and export the
  export fails closed (`EXPORT_RECONSTRUCTION_FAILED`, `reason: "source_value_changed"`)
  instead of writing a translation into the wrong entry.
* **Inventory and identity are re-read from the deliverable**: unit order, identities and
  variation paths are compared with the import, so nothing can be added, dropped or
  reordered.
* **Catalogs are compared against a predicted model.** The exporter rebuilds the expected
  Python structure (source catalog + rewritten values + created target entries) and
  requires exact equality with the re-parsed deliverable — so `sourceLanguage`, `version`,
  language declarations, states and unknown fields must be untouched.
* **Placeholder integrity is re-verified on the emitted value** (not only on the incoming
  translation), and the plan is recomputed to prove **determinism**.

`.xcstrings` translation direction is explicit: the source *language* is the catalog's own
`sourceLanguage`, and the target language is the export job's target locale (exact tag match,
then a unique primary-subtag match; an ambiguous match is reported with
`apple.xcstrings_target_language_ambiguous` instead of guessing).

* If the target localization already exists, **only its `value` changes** — `state` is
  preserved exactly as declared (a `new` string stays `new`, a `needs_review` string stays
  `needs_review`); the filter never invents a state transition.
* If the key declares no localization for the target language at all **and** the source side
  is a flat string, the exporter creates the localization Xcode itself would create:
  `"<target>" : { "stringUnit" : { "state" : "translated", "value" : … } }`. This is counted
  in `validation_report.created_target_localizations` / `created_target_languages` and shown
  in the delivery report.
* If the source declares plural/device variations but the target has no matching variation
  path, the export is **refused** (`APPLE_XCSTRINGS_UNKNOWN_VARIATION`) with the hint to add
  that language in Xcode first: a missing plural category or device variation is never
  fabricated.

`.stringsdict` policy: `other` is required for every plural-rule variable dictionary
(`APPLE_STRINGSDICT_MISSING_OTHER` with the declared categories), a category-like member
that is not a real category (`onee`, `Other`) is refused
(`APPLE_STRINGSDICT_INVALID_CATEGORY`) because the runtime would silently ignore it, and
variable dictionaries whose `NSStringFormatSpecTypeKey` is absent or not
`NSStringPluralRuleType` are preserved untouched and excluded from translation
(`apple.stringsdict_non_plural_variable_preserved`) — their semantics are undocumented, so
inventing behaviour would be worse than leaving them alone.

---

## 6. Security boundaries

* **XXE / entity expansion / custom DTDs** are refused before parsing
  (`APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE`, `reason`: `entity_declaration`,
  `non_standard_doctype`); Apple's standard `PLIST 1.0` external DOCTYPE reference is
  accepted but the DOCTYPE is blanked before the hardened, non-validating, network-free
  parse, so nothing is ever fetched or expanded.
* **Encoding is never guessed** (see §1) — silently decoding Arabic/Dari/Pashto text with
  the wrong codec is worse than refusing the upload.
* **JSON is parsed by own span-exact scanner**, not `json.loads`: duplicate members are
  refused, depth and node counts are capped, and every string token keeps its byte span.
  `.stringsdict` is parsed with the hardened XML guard plus a span scanner whose every
  span is checked to decode to exactly the parsed value (a mismatch is refused).
* **Resource ceilings:** `max_apple_units` (100 000 translatable units),
  `max_apple_structure_depth` (64), `max_apple_structure_nodes` (200 000), plus the shared
  `max_single_xml_bytes` size ceiling. All fail closed with `APPLE_LIMIT_EXCEEDED`.
* **Import is atomic:** a refused document produces no document, node, segment or job
  (covered by the no-partial-import test).
* **Diagnostics never contain source or target text.** They carry structural labels
  (`entry #12`, `unit #4`), reason codes, counts, offsets and declared language tags —
  never a key, a value, or a comment body (asserted by the security suite).

---

## 7. Capability limits (honest)

* **Tier-1 structural preview only.** Each format renders identity, comments,
  plural/device variations, states and protected placeholders from the SHA-256-verified
  file. None of the three has page geometry, so both the backend and the sidecar capability
  matrices report `supported: false`, `support_status: "unsupported"`, `fidelity_tier: null`,
  `adapter_id: null`, `pdf_export_filter: null` with the explanation
  "… no page preview is fabricated". No UI mock-up, screenshot or geometry is invented.
* **One file per upload.** `.lproj` bundles, `.xcstrings` catalogs bundled in an Xcode
  project, `.app`/`.ipa`/`.xcarchive` containers are not opened, discovered or merged.
* **No Xcode/toolchain coupling.** The workflow does not run `genstrings`, `xcodebuild`,
  `plutil` or `xcstringstool`, does not resolve `NSLocalizedString` call sites, does not
  validate `LocalizedStringResource` generated symbols, and does not compile anything.
* **`.stringsdict` and `.xcstrings` structural edge cases are refused, not approximated:**
  unknown `NSStringFormatSpecTypeKey` values, missing `other`, unknown variation kinds,
  unknown localization representations (`stringUnit` **and** `variations` in one node),
  malformed or unsupported catalog versions.
* **Not translated by design:** `.xcstrings` `comment`, `extractionState`,
  `shouldTranslate`, `substitutions` metadata, `state` values, unknown fields; `.stringsdict`
  `NSStringFormatSpecTypeKey` / `NSStringFormatValueTypeKey` and non-plural variable
  dictionaries. All are preserved byte-for-byte and reported.
* **NeXTSTEP octal escapes** in the high range (`\200`–`\377`), letters that are not Apple
  conversions (`%n`, `%b`, `%q`) and the property-list spelling of `.strings` are refused
  rather than decoded or "protected" (see §1 and §4).
* **`.pot`-style template semantics do not exist** for Apple formats: a `.strings` file with
  identical keys and values is a normal source table, not a template.

---

## 8. Platform integration

* **Format keys / media types / extensions / filter ids**
  * `apple_strings` — `text/x-apple-strings; charset=utf-8`, `.strings`, `apple-strings-v1`
  * `apple_stringsdict` — `application/x-apple-plist+xml; charset=utf-8`, `.stringsdict`,
    `apple-stringsdict-v1`
  * `xcstrings` — `application/x-xcode-string-catalog+json; charset=utf-8`, `.xcstrings`,
    `apple-xcstrings-v1`
* **Health & capabilities:** all three appear in `GET /api/v1/health`'s format list, in
  `get_backend_visual_format_capability(...)` and in the isolated sidecar capability matrix
  (Tier-1 structural preview, Tier-2 honestly unsupported).
* **Config:** `max_apple_units` (100 000), `max_apple_structure_depth` (64),
  `max_apple_structure_nodes` (200 000) plus the shared `max_single_xml_bytes`.
* **Jobs:** import uses the existing ingest pipeline; export uses the generic
  `export_document` job type — **no new job type**, `processing_jobs.ck_jobs_type` untouched.
* **Delivery formats:** migration `0028_apple_localization_format` extends
  `export_deliveries.ck_deliveries_format` with the three Apple values. It adds no table and
  no column, and its downgrade fails closed while Apple deliveries exist.
* **Frontend:** `.strings`, `.stringsdict` and `.xcstrings` are in the accepted upload list
  and resolve to their own deliverable extension and label.

---

## 9. Test evidence

All fixtures are synthetic (`backend/tests/fixtures/apple_localization_factory.py`).

| Suite | Coverage |
|---|---|
| `backend/tests/unit/test_apple_localization_placeholders.py` | Foundation grammar: conversions, flags/width/precision, length modifiers, positional arguments, `%%`, literal `%`, malformed conversions, `%#@variable@` references, token multiset comparison (reordering allowed, removal/duplication/edit/invention refused) |
| `backend/tests/unit/test_apple_strings_syntax.py` | OpenStep tokenising: comments, escapes (`\n \t \" \\ \Uxxxx`, octal), unquoted tokens, CRLF, duplicate keys, XML-plist spelling refusal, exact value spans, escaping round-trip |
| `backend/tests/unit/test_apple_stringsdict_syntax.py` | Plist structure: format keys, `%#@` references, six categories, `other` requirement, misspelled categories, non-plural variables, unknown metadata, span alignment, DTD/entity refusal |
| `backend/tests/unit/test_apple_xcstrings_syntax.py` | Span-exact JSON scanner, duplicate members, depth/node limits, versions `1.0`/`1.1`, plural/device and nested variations, states, `shouldTranslate`, unknown fields, target-language resolution |
| `backend/tests/integration/test_apple_localization_workflow.py` | end-to-end for all three formats: inventory/stats, identity, one-segment-per-unit, placeholder protection, UTF-16/CRLF, no-op byte identity, span-surgical export with untouched-byte verification, skeleton-tamper refusal, state preservation, target-localization creation, detection-not-by-extension, capability honesty, and two live API import → translate → export → download lifecycles |
| `backend/tests/security/test_apple_localization_import_security.py` | XXE/entity expansion/custom DTD, encoding refusals (UTF-32, BOM-less UTF-16, Latin-1, UTF-16 catalog), size/unit/node/depth ceilings, malformed JSON/plist, no-partial-import, diagnostics that never leak text, literal-percent smuggling, unknown structural identity, generic JSON/XML non-classification |
| `backend/tests/postgres/test_postgresql16_security_and_migrations.py` | live PostgreSQL 16: `0001 → 0028` chain, `0028` step-wise upgrade, the three format labels accepted, look-alikes rejected, `ck_jobs_type` unchanged, downgrade guard, re-upgrade |
| `backend/tests/e2e/test_multiformat_cat_lifecycle_e2e.py` | health document-format set includes the three Apple formats |

Commands and exact results for this milestone are recorded in the pull-request engineering
report (`python -m pytest backend/tests -o addopts="" -q`, `./scripts/verify_migrations.sh`,
the live PG16 suite with `--junitxml` plus `scripts/verify_pg16_migrations.py`, `ruff`, and
the frontend `tsc` / `vitest` / `vite build`).

---

## 10. References

* Apple — *String Resources* (`developer.apple.com/library/archive/documentation/Cocoa/Conceptual/LoadingResources/Strings/Strings.html`):
  `"key" = "value";` pairs, comments, one file per `.lproj`, `Localizable.strings` default
  table, and the property-list spelling of `.strings` that this workflow refuses.
* Apple — *String Format Specifiers* (archive, same manual):
  the IEEE printf subset Apple documents **plus** positional `%1$@`/`%2$s`, `%@`, `%%`,
  length modifiers (`%ld`, `%lu`, `%zd`) and the `%F`/`%D`/`%U`/`%O`/`%C`/`%S` variants.
* Apple — *Stringsdict File Format* (archive `BPInternational/StringsdictFileFormat`):
  `NSStringLocalizedFormatKey`, `NSStringFormatSpecTypeKey` =
  `NSStringPluralRuleType`, `NSStringFormatValueTypeKey`, the six categories, and the rule
  that `other` is required while the others are language-dependent.
* Apple — *Localizing and varying text with a string catalog*
  (`developer.apple.com/documentation/xcode/localizing-and-varying-text-with-a-string-catalog`):
  default `Localizable.xcstrings`, table names, "Vary by Plural" / "Vary by Device", and the
  fact that plural variants added to a non-source language affect only that language.
* Apple — *Property List Programming Guide* / CoreFoundation `CFOldStylePList.c` semantics
  (secondary sources, conformance discussions): OpenStep quoting, `\Uxxxx`, NeXTSTEP octal
  escapes and the UTF-16/ASCII file convention.
* `.xcstrings` JSON shape: **secondary evidence only** (Xcode-generated files and the
  community documentation of `version`, `sourceLanguage`, `strings`, `stringUnit`,
  `variations`, `substitutions`, `extractionState`, states, and the Xcode 26 `1.1` additions).
  Apple publishes no schema, so this workflow labels the shape as observed, supports only
  versions `1.0`/`1.1`, and preserves every field it does not understand.
