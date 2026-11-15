# GNU gettext PO/POT Workflow (Post-v1 Format Track)

Production-quality gettext catalog interchange: upload `.po` / `.pot` files, translate
them in the normal CAT workspace (TM, terminology, MT, QA, revisions, delivery packages),
and export a reconstructed catalog that keeps every comment, flag, reference and obsolete
block of the original file. Selected from **Report §11.5** (PO format row: *"preserve
msgid/msgid_plural, context, references, flags, header; translate msgstr entries; protect
plural forms, #-comments, fuzzy flags, accelerator markers, printf placeholders"*) and
**§2599** (*"PO/RESX … are realistic"*).

Format identifiers: `po` (`filter_id = gettext-po-v1`), `pot` (`filter_id = gettext-pot-v1`).

---

## 1. Architecture

```
Upload (.po / .pot)
  → detector (backend/app/filters/detector.py)
      UTF-8/BOM validation, signature checks, hardened catalog read
      (fail closed with PO_* codes) — `.pot` is disambiguated from legacy
      PowerPoint templates by binary signature (OLE2 ⇒ rejected as Office)
  → catalog reader (backend/app/filters/gettext/catalog.py)
      tokenizer + exact per-field physical lines + header metadata model
  → parser (backend/app/filters/gettext/parser.py)
      one node per catalog entry, one segment per declared msgstr slot
      shared placeholder/ICU/inline-tag machinery (app/filters/base.py)
      strict, language-gated target carry-over (app/filters/gettext/placeholders.py)
  → existing CAT pipeline (editor, QA gate, TM, terminology, MT, revisions)
  → exporter (backend/app/filters/gettext/exporter.py)
      zero-change export = original bytes; translated export rewrites only the
      affected msgstr slots and re-verifies the whole catalog before returning
```

No parallel pipeline: gettext nodes/segments are ordinary `DocumentNode` + `Segment`
rows, so the CDE, QA gate, TM leverage, terminology recognition, MT gateway, review
workflow and Delivery Package bundling apply unchanged.

---

## 2. Supported PO/POT syntax

| Construct | Behaviour |
|---|---|
| `msgid "…"` | Catalog identity (with `msgctxt`), translatable source. |
| `msgstr "…"` | Single translation slot; existing value may be carried over (§4). |
| `msgctxt "…"` | Part of identity; entries sharing a `msgid` with different contexts stay distinct. |
| `msgid_plural` + `msgstr[n]` | Plural entry with one segment per slot the file declares (§5). |
| Header entry (`msgid ""`) | Non-translatable metadata node; `Language:`, `Plural-Forms:`, charset etc. are read and preserved. |
| `#` translator comments | Preserved verbatim; exposed as entry context. |
| `#.` extracted comments | Preserved verbatim; exposed as entry context. |
| `#:` source references | Preserved verbatim; listed in `locator_json.references`. |
| `#,` flags (`fuzzy`, `c-format`, …) | Preserved verbatim; `fuzzy` changes import semantics (§4). |
| `#|` previous msgid/msgstr | Preserved verbatim; previous msgid exposed as context. |
| `#~` obsolete entries | Preserved verbatim, never translated, counted in warnings. |
| Multi-line string literals | Reassembled for translation; original physical lines reused when the field is unchanged. |
| C escapes (`\n`, `\t`, `\"`, `\\`, octal, `\xHH`) | Validated and round-tripped; bad escapes fail closed (`PO_MALFORMED`, reason `bad_escape`). |
| Unicode (Persian/Dari/Pashto/Arabic, CJK) | Extracted and exported as UTF-8 with zero reversal or normalization. |
| UTF-8 BOM, CRLF line endings | Detected and preserved (`stats.gettext.had_bom`, `had_crlf`; reported in `normalization_notes`). |

Header-writing conventions on export: a `.pot` template that carries translations is
promoted to a `.po` catalog and, **only when the template header has no `Language:` field**,
that one header line is inserted (`validation.header_language_updated = true`). An existing
`Language:` value is never rewritten.

---

## 3. Identity rules

- **Node identity** = gettext catalog identity: `msgctxt` + `msgid`.
  `structural_path = "msg#" + sha256(msgctxt \x00 msgid)[:20]` — bounded (≤ 24 chars) and
  stable across re-imports and file re-saves; the raw `msgctxt`/`msgid` stay in
  `locator_json` (`msgctxt`, `msgid`, `msgid_plural`) and in the human breadcrumb.
- **Segment identity** = `natural_key(part_name, structural_path, ordinal_in_node, profile)`,
  the platform-wide convention, so version-to-version carry-over works exactly like other
  formats. `ordinal_in_node` is the **plural slot index**.
- Duplicate `(msgctxt, msgid)` pairs are rejected at import (`PO_DUPLICATE_MESSAGE`) —
  ambiguous identity would silently merge two different messages.
- Header, obsolete blocks and typed metadata become non-translatable inventory nodes in the
  same document, so their position in the file is visible in the structural preview.

---

## 4. Translation carry-over (imported `msgstr` values)

A `msgstr` already present in the uploaded file is imported as segment revision 1 with
`origin = "import"`, `status = "translated"` **only when all** of the following hold:

1. The catalog header `Language:` **exactly equals** the project target locale
   (BCP-47 canonical comparison — `fa` ≠ `fa-AF`; a mismatch is reported as
   `gettext.catalog_language_mismatch` and nothing is imported).
2. The entry is not flagged `fuzzy` (stale machine/partial work is never imported;
   `gettext.fuzzy_targets_skipped`).
3. The value passes inline-structure validation and preserves **exactly** the slot's
   protected placeholder tokens (multiset equality; reordering is allowed, dropping or
   inventing a token is not).

Anything else is reported (`gettext.target_rejected`) and the file's `msgstr` is left
untouched — human-approved work is never silently overwritten, and no translation is ever
fabricated. RESX (monolingual) never imports targets at all; see that workflow doc.

---

## 5. Plural semantics

**Both source forms are preserved; every index is an independent translation slot.**

- A plural entry has two source forms: `msgid` (the singular form) and `msgid_plural` (the
  plural form). Neither is merged into the other and neither is inferred from a numeric
  index. Both survive parse → model → export: `locator_json.source_forms` carries
  `{"singular": …, "plural": …}`, the breadcrumb shows both
  (`cart: item ⇄ items (plural, 6 forms)`), and plural entries mix a `context_key` into the
  structural context hash so a singular and a plural entry with the same `msgid` can never
  collide.
- `msgstr[n]` indices are the **target language's** plural categories, selected by that
  language's own `Plural-Forms` expression. Index `n` therefore carries *no* universal
  grammatical meaning: it is not "singular" or "plural", and it does not map 1:1 onto a
  source form. Consequently **every** indexed slot is sourced from the plural form
  (`msgid_plural`); slot `0` is not special-cased and is never sourced from `msgid`.
  Singular (non-plural) entries still use `msgid`.
- The segment count equals the number of `msgstr[n]` fields the file physically declares,
  which follows the catalog's own `Plural-Forms: nplurals=…`. Slot counts are never assumed
  from the target language and never padded (`nplurals=3` catalogs get three segments;
  `nplurals=2` catalogs get two; `nplurals=6` catalogs get six).
- **Slot-set validation (fail closed, `PO_INVALID_PLURAL`).** The header is parsed before
  the entries are validated, and each plural entry must declare exactly the index set
  `0 … nplurals-1`:

  | Condition | `diagnostics.reason` | Extra diagnostics |
  |---|---|---|
  | Missing index (`nplurals=3`, only `[0]`, `[2]`) | `plural_missing_slots` | `missing_indices`, `expected_indices`, `actual_indices`, `declared_nplurals` |
  | Index outside the declared range (`nplurals=2`, `msgstr[3]`) | `plural_index_out_of_range` | `out_of_range_indices`, `expected_indices`, `actual_indices` |
  | Two `msgstr[1]` fields | `duplicate_plural_index` | `duplicate_index`, `actual_indices` |
  | Malformed index (`msgstr[ 1 ]`) | `malformed_plural_index` | `line` |
  | Invalid declared count (`nplurals=0`, `nplurals=-1`) | `plural_forms_count_invalid` | `declared_nplurals`, `min_nplurals`, `max_nplurals` |
  | Implausible declared count (`nplurals=64`) | `plural_forms_count_exceeded` | `declared_nplurals`, `max_nplurals` |

  Every entry-level diagnostic names the entry (`msgid`, `msgctxt`, `msgid_plural`,
  `entry_number`) so the offending unit can be found without re-reading the catalog.
- A numeric-but-invalid header count is **rejected, not reinterpreted**: `nplurals=0`
  (or a negative value) fails with `plural_forms_count_invalid` instead of being treated
  as "no numeric declaration". Only a genuinely non-numeric placeholder
  (`nplurals=INTEGER`) counts as undeclared.
- A slot that is **present but empty** (`msgstr[0] ""`) is legal and is never confused with
  a missing slot: three empty fields still yield three segments.
- A catalog that declares no usable count (`.pot` templates say `nplurals=INTEGER`) does not
  get an invented one: `declared_nplurals` stays `None`, entry-local indices only need to be
  contiguous, and `gettext.plural_forms_undeclared` is emitted.
- Export refuses to write a translation into an undeclared slot
  (`EXPORT_RECONSTRUCTION_FAILED`) and never fabricates a form for an untranslated slot:
  slots without a translation keep their original (usually empty) value.
- Post-export verification re-reads the output and compares the **exact index set** of every
  entry (`plural_index_set_changed`, `msgstr_field_set_changed`,
  `validation.plural_structure_verified`).

---

## 6. Placeholder protection

Catalog values use printf/format syntax, so protection is textual rather than pure inline
codes. The shared machinery in `app/filters/base.py` protects:

| Token | Example |
|---|---|
| printf conversions | `%s`, `%d`, `%i`, `%f`, positional `%1$s`, precision `%.2f` |
| Python/printf named | `%(name)s` |
| Brace/mustache | `{0}`, `{name}`, `{{var}}`, ternary `{{{var}}}` |
| Rails interpolation | `%{name}` |
| i18next | `$t(key)` |
| Templates | `${var}` |
| ICU / MessageFormat | `{count, plural, one {# file} other {# files}}` — the whole balanced-brace compound is **one** atomic token |
| Inline HTML/React | `<b>…</b>`, `<a href="…">…</a>`, `<br/>` (paired `g` codes, void `x` codes) |

Semantics:

- Tokens render atomically in the CDE; a translator can neither type over nor reflow them.
- Reordering is legal (`%d of %s` → `%s از %d`); the exporter maps reordered target tokens
  back onto the slot's source codes by token identity, so the emitted catalog carries the
  correct placeholder for each argument.
- The QA gate blocks export when a target drops/duplicates a token or introduces unknown
  inline markup (`EXPORT_BLOCKED_BY_QA`).
- The exporter independently re-checks token identity and fails closed
  (`EXPORT_PACKAGE_VALIDATION_FAILED`, reason `placeholder_mismatch`).
- **Accelerator markers** (`&File`, `_File`) are carried as plain text and counted
  (`gettext.accelerator_markers`); no accelerator-alignment QA is claimed.

---

## 7. Preservation guarantees

| Content | Zero-change export | Translated export |
|---|---|---|
| Whole file | Byte-for-byte identical source bytes (SHA-256 verified) | Reconstructed |
| Header block | Original lines | Original lines (one `Language:` line added only for a language-less `.pot` template being promoted) |
| Translator/extracted comments, `#:` refs, `#,` flags, `#|` previous values, `#~` obsolete blocks | Original lines | Original lines (verified line-by-line post-export) |
| Entry order and blank-line separation | Preserved | Preserved |
| Untouched `msgid`/`msgid_plural`/`msgctxt` | Preserved | Preserved and re-verified |
| Untouched `msgstr` | Preserved | Preserved and re-verified |
| Multi-line literal style, escapes | Preserved | Preserved for untouched fields; rewritten fields reuse the original single/multi-line style |
| BOM / CRLF | Preserved | Preserved (`normalization_notes`) |

Translation equal to the value already in the file is not a change: such catalogs still
export byte-identically instead of being re-encoded.

Unavoidable normalizations are reported explicitly in `validation.normalization_notes`
(`crlf_line_endings_preserved`, `utf8_bom_preserved`). No losslessness is claimed for
anything not covered above.

---

## 8. Export validation gates (`validation` payload)

`byte_identical_noop`, `template_promoted_to_po`, `header_language_updated`,
`reconstructed_keys`, `translated_slots_verified`, `catalog_structure_verified`,
`plural_structure_verified`, `comments_and_metadata_preserved`, `deterministic_output`,
`normalization_notes`.

The exporter fails closed (`EXPORT_RECONSTRUCTION_FAILED` /
`EXPORT_PACKAGE_VALIDATION_FAILED`) if: an exported node's entry is missing from the file,
a slot is undeclared, a placeholder set differs, a rewritten value does not match the
requested translation, an untouched field changed, the entry count/identity/obsolete flags
changed, or re-serializing the parsed output is not byte-stable.

Deliverables: `export_format = "po"` for translated catalogs and zero-change `.po` exports;
`export_format = "pot"` when an unchanged `.pot` template is exported as-is. Both reuse the
existing `export_document` job type (no new job taxonomy, migration `0019_gettext_resx`
extends only `export_deliveries.ck_deliveries_format`).

---

## 9. Security limits and rejected structures

| Limit / rejection | Diagnostic |
|---|---|
| Non-UTF-8 / UTF-16 / NUL / binary masquerading as `.po` | `TEXT_ENCODING_INVALID`, `EXTENSION_SIGNATURE_MISMATCH` |
| OLE2 `.pot` (legacy PowerPoint template) | `LEGACY_BINARY_DOC_UNSUPPORTED` |
| Empty file | `UPLOAD_EMPTY_FILE` |
| Syntax error, bare keyword, orphan continuation, bad escape, missing `msgstr` | `PO_MALFORMED` (+ `reason`, `line`) |
| Duplicate `(msgctxt, msgid)` | `PO_DUPLICATE_MESSAGE` |
| Invalid plural structure | `PO_INVALID_PLURAL` |
| Structurally unsupported catalog shape | `PO_UNSUPPORTED_STRUCTURE` |
| Entry count above `settings.max_gettext_entries` (default 100 000) | `PO_LIMIT_EXCEEDED` |

Not supported (explicitly out of scope): vendor `.mo` binaries, PO dialects with non-C
escapes, charset conversion for non-UTF-8 catalogs, and `.pot` files that are actually
legacy Office templates.

---

## 10. Diagnostics and warnings emitted at import

`gettext.missing_header`, `gettext.non_utf8_charset`, `gettext.missing_language`,
`gettext.catalog_language_mismatch`, `gettext.catalog_matches_source_locale`,
`gettext.obsolete_entries_preserved`, `gettext.fuzzy_targets_skipped`,
`gettext.untranslated_entries`, `gettext.template_source`, `gettext.accelerator_markers`,
`gettext.target_rejected`, `gettext.plural_forms_undeclared`.

`stats.gettext` exposes `profile`, `template`, `catalog_language`, `charset`,
`plural_slots`, `nplurals`, `plural_forms_declared`, `entries`, `translatable_entries`,
`plural_entries`, `obsolete_entries`,
`fuzzy_entries`, `untranslated_entries`, `targets_imported`, `targets_rejected`,
`placeholder_tokens`, `accelerator_markers`, `had_bom`, `had_crlf`, `filter_id`.

Preview capability: gettext is **Tier-1 structural only** — no Tier-2 page rendering is
fabricated for catalogs (`support_status = "unsupported"` in both capability matrices, with
structural preview available).

---

## 11. Test coverage

- `backend/tests/integration/test_gettext_po_workflow.py` — identity/plurals/metadata,
  language-gated carry-over, byte-identical no-op (LF/CRLF/BOM/`.pot`), translated export
  with comments/flags/obsolete preservation and re-import, plural-slot discipline,
  `.pot` promotion, multi-line/escape/Unicode/ICU/inline-HTML handling, preview capability,
  MT gateway, delivery + job persistence.
- `backend/tests/security/test_gettext_and_resx_security.py` — malformed shapes, duplicate
  identities, plural structure errors, entry limits, signature/encoding/empty-input
  rejections, `.pot` vs legacy PowerPoint disambiguation, placeholder-corruption refusal,
  stale-model refusal, truncated-skeleton refusal.
- `backend/tests/integration/test_gettext_plural_source_mapping.py` — slot-set validation
  (valid 2/3/6-form catalogs, missing middle/final index, out-of-range, duplicate, malformed,
  explicitly-empty slots) and parse → model → export fidelity of both source forms and every
  indexed translation for 2/3/6 forms (including a full API round trip).
- Fixtures: `backend/tests/fixtures/gettext_factory.py` (all synthetic).
