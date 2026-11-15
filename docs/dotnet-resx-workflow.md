# .NET RESX Workflow (Post-v1 Format Track)

Production-quality `.resx` resource interchange: upload a .NET resource file, translate the
plain string resources in the normal CAT workspace, and export a file in which **only the
intended `<value>` texts change** — every other byte of the uploaded document is preserved.
Selected from **Report §11.5** (RESX format row: *"preserve resource keys, `<comment>`,
typed/binary resources; translate string `<value>` only; protect composite-format
placeholders `{0:N2}`/`{1,-10}` with escaped `{{`/`}}`"*) and **§2599**.

Format identifier: `resx` (`filter_id = dotnet-resx-v1`).

---

## 1. Architecture

```
Upload (.resx)
  → detector (backend/app/filters/detector.py)
      UTF-8 / XML-declaration encoding gate (RESX_UNSUPPORTED_ENCODING)
      hardened XML boundary (safe_xml_fromstring: no DTD/entities, no network,
      size + depth ceilings) and RESX root/key inventory
  → document model (backend/app/filters/resx/document.py)
      <root>/<resheader>/<data>/<value>/<comment> inventory; typed-resource detection
  → placeholder protector (backend/app/filters/resx/placeholders.py)
      .NET composite-format scanner (atomic {0}, {1,-10:N2}, {{…}}, stray braces)
  → parser (backend/app/filters/resx/parser.py)
      one node per <data> element, one segment per string resource
  → existing CAT pipeline (editor, QA gate, TM, terminology, MT, revisions)
  → exporter (backend/app/filters/resx/exporter.py + splice.py)
      byte-surgical splice of escaped values into the ORIGINAL bytes, then
      re-parse verification of structure, untouched values and determinism
```

The filter reuses the platform's hardened XML boundary, tag/placeholder machinery and
inline-markup converter — it does not introduce a second XML or placeholder parser.

---

## 2. Supported RESX syntax

| Construct | Behaviour |
|---|---|
| `<root>` + `<xsd:schema>` + `<resheader>` blocks | Preserved verbatim; counted in `stats.resx.resheaders`. |
| `<data name="…">` | One CAT node per resource; `name` is the identity. |
| `<value>` (plain string) | Translatable segment (empty/whitespace values are skipped and counted). |
| `<comment>` | Developer/translator note: exposed as **context** on the node, never translated, always preserved. |
| `xml:space="preserve"` | Honoured; leading/trailing whitespace travels with the value. |
| `type="System.String"` (bare or assembly-qualified) | Still a **plain text** value: translatable segment, and the declaration is preserved verbatim on export. |
| Any other `type=` / `mimetype=` (e.g. `System.Int32`, `System.Drawing.Point`, `ResXFileRef`, `System.Byte[]`, `System.String[]`, serialized graphs) | Typed resource ⇒ non-translatable inventory node, preserved byte-for-byte. |
| `<value>` with child elements (serialized objects) | Same treatment: preserved, never parsed as prose. |
| File references (`ResXFileRef`), MIME/base64 binary | Preserved verbatim; the payload is never decoded, deserialized or executed. |
| XML declaration / encoding | UTF-8 (with or without BOM) only; preserved exactly on export. |
| XML comments before/between/after resources (including comments containing `<data>`/`<value>` text or closing-tag-like text) | Never treated as markup; comment bytes are preserved exactly. |
| CRLF line endings, indentation, attribute order/quoting | Preserved byte-for-byte (splicing, not re-serialization). |

Satellite naming (`Strings.fa.resx`, `AppStrings.pt-BR.resx`) is detected: the file is
reported (`resx.satellite_resource_detected`) with a hint to upload the neutral `.resx`,
and no translation is ever auto-imported from a RESX file (see §4).

---

## 3. Identity rules

- **Node identity** = the .NET resource key (`<data name>`).
  `structural_path = "res#" + sha256(name)[:20]` — bounded, stable across saves; the raw key
  stays in `locator_json.resource_name` and in the breadcrumb (`file / Greeting`).
- **Segment identity** = `natural_key(part_name, structural_path, ordinal_in_node=0,
  profile)`. RESX string resources are discrete UI strings, so sentence re-segmentation is
  disabled — splitting would break `{0}`/`{1}` argument semantics.
- Duplicate resource names are rejected at import (`RESX_DUPLICATE_KEY`, with both resource
  positions reported) because they make translation targeting ambiguous and risk silently
  losing translations.
- Resources without a `name` attribute are rejected (`RESX_UNSUPPORTED_STRUCTURE`) and names
  longer than 400 characters are rejected (`RESX_LIMIT_EXCEEDED`).

---

## 4. Translation model (monolingual by design)

RESX carries no bilingual source/target pairs, so an uploaded file is treated as a
**source resource**, and **no translation is ever imported** from it. There is therefore no
path by which an uploaded or machine-generated value can overwrite human-confirmed,
reviewed or locked translations: those live only in the platform's segment revisions, which
are protected by the existing concurrency/revision rules.

If the filename looks like an already-translated satellite (`Strings.fa.resx`), the import
reports `resx.satellite_resource_detected` (or `resx.culture_name_mismatch` for an unrelated
culture) and extracts its values as source text.

To produce a target-language resource file, translate the neutral `.resx` in the workspace
and export it — the deliverable is named `<stem>_<target-locale>.resx`.

---

## 5. Placeholder protection (.NET composite formatting)

RESX values are consumed by `string.Format` / `AppendFormat`, so the grammar is composite
formatting, not ICU or printf:

| Token | Example | Treatment |
|---|---|---|
| Composite item | `{0}`, `{1,-10}`, `{0,-10:N2}`, `{2:yyyy-MM-dd}` | One atomic placeholder token (index + alignment + format specifier never split). |
| Escaped brace run | `{{customer.name}}`, `{{count}}` | One atomic token — inner placeholder names are **never** translated (template safety). |
| Stray `{{` / `}}` | `Use {{ here` | Protected individually. |
| Lone `{` / `}` or malformed index/alignment/format | `{0`, `}`, `{0,abc}` | Hard failure `RESX_MALFORMED_PLACEHOLDER`; literal braces are never guessed to be prose. |
| HTML/markup and printf tokens in the same value | `<b>…</b>`, `%s` | Handled by the shared inline-markup converter (paired `g` codes). |

Rules enforced end-to-end:

1. The QA gate blocks export if a target drops, duplicates or invents a protected token
   (`EXPORT_BLOCKED_BY_QA`).
2. The exporter re-verifies token identity per segment and fails closed
   (`EXPORT_PACKAGE_VALIDATION_FAILED`, reason `placeholder_mismatch`).
3. A translation of a literal-brace value cannot produce a single unescaped brace, which
   would make `string.Format` throw at runtime.

---

## 6. Preservation guarantees

| Content | Zero-change export | Translated export |
|---|---|---|
| Whole file | Byte-for-byte identical source bytes (SHA-256 verified) | Original bytes with only the targeted `<value>` text spans replaced |
| XML declaration | Original | Original |
| `<xsd:schema>` / `<resheader>` blocks | Original | Original |
| Resource order, `name`/`type`/`mimetype`/`xml:space` attributes | Original | Original (byte-for-byte) |
| `<comment>` elements | Original | Original |
| Typed / serialized / binary / file-ref resources | Original | Original (never rewritten) |
| Untouched string values | Original | Original (re-parsed and compared) |
| Indentation, attribute quoting/order, entity spelling | Original | Original (no re-serialization) |

Implementation note: instead of re-serializing the XML tree (which rewrites entity spelling,
quote style and self-closing forms), the exporter locates each target `<data>` element and
its `<value>` text span **in the original bytes** (`app/filters/resx/splice.py`), proves the
located span unescapes to exactly the value the hardened parser read, and splices an escaped
replacement in. Translations that equal the current value are not writes, so such files
still export byte-identically.

Unavoidable/declared limitations (reported in `validation.normalization_notes`, never
claimed as lossless): values rendered inside a `{{…}}` run are preserved verbatim and not
translatable; a `<value>` containing a CDATA section or child elements is refused rather
than guessed at.

---

## 7. Export validation gates (`validation` payload)

`byte_identical_noop`, `reconstructed_keys`, `translated_values_verified`,
`resource_structure_verified`, `typed_resources_preserved`,
`comments_and_metadata_preserved`, `placeholders_verified`, `deterministic_output`,
`splice_only_modified_values`, `normalization_notes`.

The exporter fails closed (`EXPORT_RECONSTRUCTION_FAILED` /
`EXPORT_PACKAGE_VALIDATION_FAILED`) if: the located `<data>` count differs from the parsed
resource count, a key is duplicated in the raw file, a resource being exported is typed, a
value span is CDATA/child-element based (a comment *inside* `<value>` counts as child
content), a span does not match the parsed value, safe XML boundaries cannot be established
(unterminated comment/CDATA/PI/DOCTYPE ⇒ `reason = "unsafe_xml_boundaries"`), a placeholder
set differs, a rendered translation is empty, a duplicate export node is supplied, the
resource count/metadata changed after splicing, an untouched value changed, or recomputation
is not byte-identical.

### How spans are located (comment-safe, byte-surgical)

`app/filters/resx/splice.py` never re-serializes the document through an XML writer. It
masks non-markup regions of the original text first — XML comments (`<!-- … -->`), CDATA,
processing instructions and DOCTYPE declarations — preserving string length and every
offset, then locates `<data>`/`<value>` matches only outside those regions. Quoted attribute
values are scanned quote-aware, so a `>` inside `name="a > b"` does not terminate a tag.
Consequences:

- A comment such as `<!-- <data name="Fake"><value>x</value></data> -->` produces **no** span.
- Closing-tag-like text inside a comment (`</data>`, `</value>`) cannot unbalance the scan.
- Only real `<value>` text spans are replaced; comments, whitespace, line endings, attribute
  order and namespaces keep their original bytes.
- An unterminated construct makes safe boundaries unprovable, so scanning raises and the
  export fails closed rather than splicing blindly.

Deliverable: `export_format = "resx"`, reusing the existing `export_document` job type
(migration `0019_gettext_resx` extends only `export_deliveries.ck_deliveries_format`).

---

## 8. Security limits and rejected structures

| Limit / rejection | Diagnostic |
|---|---|
| Malformed XML | `RESX_MALFORMED` (+ `reason`) |
| DTD / external or internal entity declarations (XXE, billion-laughs) | `XML_ENTITY_OR_DTD_DISALLOWED` |
| Nesting beyond `settings.max_xml_depth` (libxml2 ceiling included) | `XML_DEPTH_EXCEEDED` |
| Payload above `settings.max_single_xml_bytes` | `XML_PART_TOO_LARGE` |
| UTF-16 or a non-UTF-8 declared encoding | `RESX_UNSUPPORTED_ENCODING` |
| Binary/OLE2/PNG payload renamed to `.resx` | `EXTENSION_SIGNATURE_MISMATCH` / `LEGACY_BINARY_DOC_UNSUPPORTED` |
| Root element is not `<root>` | `EXTENSION_SIGNATURE_MISMATCH` |
| Duplicate `<data name>` | `RESX_DUPLICATE_KEY` |
| Missing key, unsupported structure | `RESX_UNSUPPORTED_STRUCTURE` |
| Malformed composite format string | `RESX_MALFORMED_PLACEHOLDER` |
| More than `settings.max_resx_resources` resources (default 100 000) or an over-long name | `RESX_LIMIT_EXCEEDED` |
| No translatable string resources at all | `DOCUMENT_NO_TRANSLATABLE_CONTENT` |

**Type deserialization is never enabled.** `<data type=…>` payloads are treated as opaque
bytes: they are neither instantiated nor executed, and the parser never resolves external
references. XML parsing uses the platform boundary with `resolve_entities=False`,
`no_network=True`, `load_dtd=False`, `huge_tree=False`.

---

## 9. Diagnostics and warnings emitted at import

`resx.typed_resources_preserved`, `resx.empty_values_skipped`,
`resx.satellite_resource_detected`, `resx.culture_name_mismatch`.

`stats.resx` exposes `profile`, `resources`, `translatable_resources`, `typed_resources`,
`string_typed_resources` (resources carrying an explicit `System.String` declaration),
`empty_values`, `resources_with_comments`, `resheaders`, `composite_placeholders`,
`literal_brace_tokens`, `satellite_culture`, `had_bom`, `had_crlf`, `filter_id`.

Resource nodes record `locator_json.declared_type` and `locator_json.typed_as_string` so an
explicit (but still textual) `System.String` declaration stays auditable.

Preview capability: RESX is **Tier-1 structural only** (`support_status =
"unsupported"` for Tier-2 rendering in both capability matrices, structural preview
available) — resource containers have no page geometry, so no page preview is fabricated.

---

## 10. Test coverage

- `backend/tests/integration/test_dotnet_resx_workflow.py` — resource/typed/comment
  inventory, placeholder protection, satellite reporting, byte-identical no-op
  (LF/CRLF/BOM), translated export with splice verification + every-other-byte preservation,
  re-import identity, delivery/job persistence, preview capability, MT gateway, inline
  markup and printf tokens.
- `backend/tests/security/test_gettext_and_resx_security.py` — malformed XML, XXE/DTD,
  depth ceiling, duplicate/missing keys, malformed composite placeholders, encoding and
  signature rejections, resource limits, typed-resource export refusal, placeholder-dropping
  refusal, unprovable-alignment refusal, and full-file structure preservation.
- `backend/tests/integration/test_resx_typed_and_comment_safety.py` — untyped vs.
  `System.String` vs. assembly-qualified `System.String` vs. non-string/serialized/binary/
  file-ref/array resources; export preserving `type=`/`mimetype=` declarations and every
  unrelated byte; comment-aware scanning (fake `<data>`/`<value>` in comments,
  closing-tag-like comment text, comments before/between/after resources, comment inside a
  value, unterminated comment failing closed) with byte-identical comments in the output.
- Fixtures: `backend/tests/fixtures/resx_factory.py` (all synthetic).
