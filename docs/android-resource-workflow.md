# Android `res/values` Localization Resource Workflow

Status: **implemented** (`backend/app/filters/android_resources/`, delivery format
`android_resources`, migration `0027_android_resources_format`). This is a dedicated
specialist workflow — **not** the generic XML filter with an Android label.

Android string resources are a *typed key/value resource table*, not prose. A generic XML
round-trip that treats `<string name="app_name">` as an unnamed text leaf silently loses the
resource identity (`R.string.app_name`), merges plural quantity variants into one string,
offers `translatable="false"` secrets to translators, and rewrites `%1$s` / `<xliff:g>`
payloads as translatable words. This workflow makes each of those guarantees explicit and
testable.

---

## 1. Supported document shapes

A file is handled by this workflow only when its root element is `<resources>` and it carries
Android resource-table evidence (see §3). Supported resource types:

| Construct | Example | CAT treatment |
|---|---|---|
| String resource | `<string name="app_name">Vertias</string>` | one CAT node + one CAT segment |
| String array | `<string-array name="planets"><item>Mars</item><item>Venus</item></string-array>` | one segment **per `<item>`**, position-addressed |
| Plurals | `<plurals name="songs"><item quantity="one">%d song</item>…</plurals>` | one segment **per `<item quantity>`** — variants are never merged |
| Product variant | `<string name="brand" product="tablet">…</string>` | distinct resource identity (`product` is part of the key) |
| `translatable="false"` | `<string name="api_key" translatable="false">…</string>` | preserved, inventoried, **never** translatable |
| Container-level `translatable="false"` | `<string-array translatable="false">…</string-array>`, `<plurals translatable="false">…` | inherited by **every** nested `<item>` — the attribute lives on the resource element |
| Resource reference | `<string name="alias">@string/app_name</string>` | preserved, inventoried, never translatable |
| `formatted="false"` | `<string name="discount" formatted="false">50% off</string>` | literal `%` is prose, **not** a placeholder |
| Empty value | `<string name="empty"></string>` (or `<string name="x"/>`) | skipped with an explicit warning, bytes preserved |
| Unknown resource type | `<dimen>`, `<color>`, `<style>`, `<item type=…>`, `<declare-styleable>`, `<public>`, `<overlayable>`, `<skip>`, … | preserved byte-for-byte **and explicitly reported** (`android.unknown_resource_types_preserved`) |

Attributes the workflow reads: `name`, `product`, `translatable`, `formatted`, `quantity`.

`translatable` and `formatted` are **resource-element** attributes in AAPT2: for a nested
`<item>` the enclosing `<string-array>`/`<plurals>` is authoritative. Reading only the `<item>`
would publish every item of a `translatable="false"` array/plurals block to translators (and
would honour `formatted="false"` only when repeated on every item). The loader therefore resolves
both attributes container-first, accepts an item-level attribute only when it agrees, and refuses a
contradicting pair (`ANDROID_UNSUPPORTED_STRUCTURE`, `reason: "conflicting_resource_attribute"`)
instead of guessing which one AAPT2 would keep. `<resources>` itself is never treated as the
container: AAPT2 does not accept these attributes there.
Every other attribute (including `tools:ignore`, `tools:targetApi`, `xml:space`,
`xliff:g/@id`, `xliff:g/@example`) is carried through untouched; attributes are never
rewritten on export.

Root-level namespace declarations (`xmlns:tools`, `xmlns:xliff`, `xmlns:android`) and
`tools:locale` are preserved exactly as written.

### Plural quantities

`zero`, `one`, `two`, `few`, `many`, `other` (the AAPT2 `getQuantityString` categories). Each
quantity is a separate CAT segment with its own identity, revision history and status, because
Arabic/Pashto/Dari need up to six forms where English needs two. A missing or duplicated
`quantity`, or a quantity outside that vocabulary, is a typed refusal
(`ANDROID_INVALID_PLURAL_QUANTITY` / `ANDROID_DUPLICATE_PLURAL_QUANTITY`). A `<plurals>` block
without `other` is accepted but reported (`android.plurals_missing_other`) — Android falls back
to `other` at runtime, so silently inventing it would be wrong.

---

## 2. Identity and segmentation

Identity is derived from the Android resource table, never from byte position:

```
android:string#<name>[|product=<product>]
android:string-array#<name>[|product=<product>]|item=<n>
android:plurals#<name>[|product=<product>]|quantity=<quantity>
```

* `name` is validated against the AAPT2 identifier grammar (`[A-Za-z_][A-Za-z0-9_.]*`, ≤ 200
  characters) before it can become identity.
* `product` (≤ 64 characters, `[A-Za-z0-9_][A-Za-z0-9_.-]*`) participates in the key because
  `product="tablet"` is a *different* compiled resource.
* Array item position is part of the identity because Android arrays are positional by
  definition; the position is read from the document order of `<item>` children of that
  `<string-array>`, never from the position of the array in the file.
* The identity is stable across re-import, re-export and file re-ordering: inserting a new
  `<string>` above an existing one does not renumber anything.

Each identity maps to exactly one CAT node and one CAT segment (`glue_plan` is recorded, and
leading/trailing value whitespace is captured so re-rendering reproduces it). Sentence splitting
is **not** applied: an Android resource value is one UI string, and splitting it would let a
translator's segment carry only part of the placeholder set.

`context_key` is set to the structural identity so the 101 % context match hash can never
collide between two plural variants or two product variants that share source text.

---

## 3. Detection, isolation and precedence

`.xml` alone never decides the dialect (Android values files use the same extension as every
other XML document). The detector parses the file with the hardened XML boundary and then
evaluates **structural evidence** (`android_resource_evidence`):

1. **Decisive** — at least one `<string>`, `<string-array>` or `<plurals>` child of a
   `<resources>` root carrying a valid Android resource `name` (`reason: "string_resource_name"`).
2. **Explicit values-file marker** — `tools:locale` on `<resources>` plus at least one named
   child (`reason: "tools_locale_marker"`).
3. **AAPT2 table shape** — three or more named children of the broad resource vocabulary, at
   least one of them shaped like a typed `<item type=…>` (`reason: "aapt_values_shape"`).

ITS counter-evidence is evaluated before any evidence tier, so the precedence is deterministic.

Counter-evidence rejects the Android interpretation outright, and the document keeps the
existing generic XML behaviour:

* root element is not `resources` — a `<resources>` *child* of another root is not Android;
* the root element is in a foreign namespace (for example an RDF/XML `<resources>` vocabulary);
* any child element is in a namespace Android does not use;
* an Android namespace declaration (`xmlns:android`) with no resource-shaped evidence — a
  namespace declaration alone is **never** evidence;
* W3C ITS usage anywhere in the document (`its:translate`, `its:locNote`, an ITS-namespaced
  element). ITS is the W3C localization mechanism for generic XML — which the generic XML filter
  already supports — while Android expresses the same intent with `translatable="false"` /
  `tools:locale`. A `<resources>` document that uses ITS therefore keeps the generic XML workflow,
  even when its `<string name>` shape would otherwise look decisive.

Precedence is deterministic and documented here rather than implied. Files that carry an
Android-only marker (`tools:locale`) but no usable resource names are a *broken Android file*,
not generic XML: they are refused with `ANDROID_MALFORMED`
(`reason: "tools_locale_without_valid_resource_names"`) instead of being silently demoted to the
generic workflow. The same applies to a `<resources>`-rooted document that fails the hardened XML
parse or the depth guard: the detector re-types the failure through the Android loader so the
caller receives `ANDROID_MALFORMED` / `XML_DEPTH_EXCEEDED` rather than an unattributed XML error.

The generic XML filter (`xml-lxml-v1`) is untouched; `<resources>`-rooted documents without
Android evidence keep their previous behaviour, including documents that only declare
`xmlns:android`.

---

## 4. Value protection

Values are converted into the platform's canonical tagged text (`<gN>…</gN>`, `<xN/>`,
`<phN/>`) with a tag registry per node, so every protected construct survives editing, TM
matching and QA.

**`String.format` placeholders** (`backend/app/filters/android_resources/placeholders.py`)
follow the `java.util.Formatter` grammar:
`%[argument_index$][flags][width][.precision]conversion`, plus `%t<date/time-suffix>` and `%%`.
Recognised conversions: `b B h H s S c C d o x X e E g G a A f` — including the Java
decimal-float conversion `%f` (`%.2f`, `%1$.10f`, `%,.2f`) — and the date/time suffixes
`H I k l M S L N p z Z s Q B b h A a C Y y j m d e R T r D F c`.

`%F` (the uppercase C spelling) is **accepted and protected but not claimed to be valid Java**:
`java.util.Formatter` defines only lowercase `%f`. Values inherited from C toolchains can contain
it, so refusing the whole file would be worse than translating it, but the token is never
rewritten and the import emits `android.uppercase_float_conversion_preserved` with the item count
and a "rewrite as `%f`" hint, so the limitation is visible rather than silent.

* Positional (`%1$s`, `%2$d`), non-positional (`%d`), width/precision (`%1$,.2f`), explicit
  argument re-use (`%1$s … %1$s`) and literal percent (`%%`) are all supported.
* Reordering placeholders in a translation is **allowed** (the token multiset is compared, not
  the order) — required for RTL and for languages with different argument order.
* Removing, duplicating, editing or inventing a placeholder is refused.
* A translator typing a *new* argument-consuming `%` sequence (`%s`, `%d`, `%,.2f`) is refused
  (`ANDROID_MALFORMED_PLACEHOLDER`) because `String.format` would rebind the runtime arguments;
  `%%` and `%n` remain legal.
* Structurally malformed payloads (`100%`, `%q`, `%.f`, `%0$s`, `%1$tJ`) are refused at import
  with `ANDROID_MALFORMED_PLACEHOLDER` and an actionable recovery hint.
* `formatted="false"` disables placeholder processing entirely: the value is treated as literal
  text (subject only to the generic `<phN/>`-collision guard), which is exactly the AAPT2 escape
  hatch for `Save 50%`.

**`<xliff:g>`** payloads become one atomic placeholder token whose identity is the element's
exact source bytes (including `id`/`example`). The translator sees `%1$s` (the inner text) but
cannot edit the element: export re-emits the original bytes, so `id`/`example` can never drift.

**Inline styling markup** — the Android-documented set `b, i, u, big, small, font, tt, s,
strike, del, sup, sub, ul, li, br, div, span, p, cite, dfn, em, annotation` — becomes paired
`<gN>` tags (standalone `<xN/>` for empty elements such as `<br/>`). Each pair carries the exact
source open/close bytes as its blueprint, so attributes, prefix spelling and quote style are
reproduced verbatim even inside a rewritten value.

Comments and processing instructions are preserved; a comment that sits *inside* a value becomes
an atomic `<xN/>` token so it cannot be dropped by editing.

**Entities and CDATA.** `&amp;`, `&lt;`, `&gt;`, numeric character references and CDATA sections
are parsed by the hardened XML parser and re-emitted escaped (or as CDATA when the whole value was
a single CDATA section). Values are never whitespace-normalised, never case-folded and never
NFC/NFD-normalised: Android's own compile-time whitespace collapsing is a runtime concern, not a
licence to rewrite the source bytes.

---

## 5. Preservation guarantees and export verification

Import and export share one byte-level scanner (`splice.py`) that models every element,
comment and CDATA section in the raw text. A value is spliced only if the scanner's located bytes
agree with the hardened parse on element QName, attribute values and text content; disagreement is
a refusal, not a guess.

* **No-op export is byte-identical.** With no translated values, the original bytes (BOM included)
  are returned untouched, with `byte_identical_noop: true`.
* **Changed export is byte-surgical.** Only the values of translated resources are rewritten
  (`splice_only_modified_values: true`). Everything else — comments, namespace declarations,
  attribute order and quoting, unknown resource elements, `<style>` bodies, `tools:` metadata, the
  XML declaration, CRLF line endings, the trailing newline — keeps its original bytes
  (`untouched_bytes_verified: true`). A self-closing `<string name="x"/>` that receives a
  translation is expanded to `<string name="x">…</string>` (reported as
  `self_closing_value_expanded`).
* **Post-export reparse and inventory verification.** The deliverable is rescanned and reparsed;
  resource count, identity sequence, per-resource translated/untouched state, attribute values and
  the element/comment sequence are compared with the source model
  (`resource_inventory_verified`, `attributes_and_structure_verified`).
* **Skeleton tampering is refused.** Each value's import-time SHA-256 is stored with the node; if
  the source file changed after import, export fails closed (`source_value_changed`) instead of
  overwriting an unknown edit. A value that no longer matches the stored source is refused as well.
* **Protection is enforced at the exporter boundary,** not only in the UI: a protected
  (`translatable="false"`) resource can never receive prose, even from a crafted export payload
  (`protected_resource`).
* **Deterministic output.** Exporting twice yields identical bytes (`deterministic_output: true`).
* **Stable re-import identity.** Re-importing an exported deliverable yields the same identities,
  the same plural variants and the same array positions.

Report keys produced by the exporter: `byte_identical_noop`, `reconstructed_resources`,
`translated_values_verified`, `resource_inventory_verified`,
`attributes_and_structure_verified`, `comments_and_unknown_elements_preserved`,
`placeholders_verified`, `untouched_bytes_verified`, `deterministic_output`,
`splice_only_modified_values`, `normalization_notes`.

---

## 6. Security boundaries

Android values files are parsed with the platform's hardened XML boundary (`safe_xml_fromstring`):
DTDs and entity declarations are rejected, external entities are never resolved, network access is
off, `huge_tree` is off, and both byte size (`max_single_xml_bytes`) and nesting depth
(`max_xml_depth`) are capped. UTF-8 (with or without BOM) and ASCII are accepted; UTF-16 and a
declared non-UTF-8 encoding are refused.

Every refusal is a structured typed diagnostic with `stage`, `message`, `recovery_hint` and
machine-readable `diagnostics`; a rejected import leaves **no** document, node, segment or queued
job behind (only the terminal `failed_final` ingest job audit record with the error code).

| Code | Raised when |
|---|---|
| `ANDROID_MALFORMED` | not well-formed XML under an Android root; raw/parse drift; broken `tools:locale` file |
| `ANDROID_UNSUPPORTED_STRUCTURE` | unsupported attribute value (e.g. `translatable="maybe"`), malformed structure |
| `ANDROID_UNSUPPORTED_ENCODING` | declared non-UTF-8 encoding |
| `ANDROID_DUPLICATE_RESOURCE` | same `(type, name, product)` defined twice |
| `ANDROID_DUPLICATE_PLURAL_QUANTITY` | same `quantity` twice in one `<plurals>` |
| `ANDROID_INVALID_PLURAL_QUANTITY` | unknown or missing `quantity` |
| `ANDROID_INVALID_RESOURCE_NAME` | missing/invalid `name` or invalid `product` |
| `ANDROID_MALFORMED_PLACEHOLDER` | malformed `String.format` payload, or a translation that invents one |
| `ANDROID_LIMIT_EXCEEDED` | `max_android_resources` (default 100 000) or an identity-length cap exceeded |

Export-side refusals reuse the platform codes `EXPORT_RECONSTRUCTION_FAILED` (unauthorized write,
protected resource, source drift, unsafe XML boundaries) and `EXPORT_PACKAGE_VALIDATION_FAILED`
(placeholder mismatch, empty translation, inventory/attribute/untouched-byte/determinism
violations), each with a `reason`.

**Never accepted:** DTD/XXE payloads, external entities, entity-expansion bombs, UTF-16,
duplicate identities, invalid plural categories, malformed placeholders, and translations that add
or drop protected tokens. Unknown *resource types* are not a security boundary but a fidelity
boundary: they are preserved and reported, never translated and never dropped.

---

## 7. Capability limits (honest)

* **Tier-1 structural preview only.** The preview renders resource identity, plural variants,
  array positions, protected placeholders and preserved unknown resources from the SHA-256-verified
  file. Android has no page geometry, so the backend and sidecar capability matrices report
  `supported: false`, `support_status: "unsupported"`, `fidelity_tier: null`,
  `adapter_id: null`, `pdf_export_filter: null` — no page preview is fabricated.
* **Single `.xml` file per upload.** `res/values/` is a directory convention, not a package
  format: multi-locale folder trees, `.aab`/`.apk` bundles and `values-xx/` satellite files are
  not auto-discovered or auto-imported. Each locale's `strings.xml` is its own document (uploading
  a satellite as the *source* is not blocked, but nothing is merged implicitly).
* **No AAPT2 compilation.** The workflow does not compile resources, validate `R.*` references,
  resolve `@string/…` references, evaluate `product` selection rules or detect every aapt2 lint
  rule. Structural validity is checked; build success is not claimed.
* **Not translated by design:** `dimen`, `color`, `bool`, `integer`, `fraction`, `drawable`,
  `style`, `attr`, `declare-styleable`, `<item type=…>`, `<array>`, `<integer-array>`,
  `<public>`, `<overlayable>`, `<skip>`, `<eat-comment>`, and any foreign-namespace element.
* **Unsupported by explicit refusal:** duplicate resource identities, invalid plural categories,
  malformed format strings with `formatted` not `false`, non-UTF-8 encodings, and DTD/entity
  payloads. There is no "best effort" fallback for any of them.

---

## 8. Platform integration

* **Format key** `android_resources`, media type `application/x-android-resources+xml;
  charset=utf-8`, canonical extension `.xml`, filter id `android-resources-v1`.
* **Health & capabilities:** advertised in `GET /api/v1/health`, in
  `get_backend_visual_format_capability("android_resources")` and in the isolated sidecar
  capability matrix (Tier-1 structural preview, Tier-2 unsupported).
* **Config:** `max_android_resources` (default 100 000) plus the shared
  `max_single_xml_bytes` / `max_xml_depth` guards.
* **Jobs:** import uses the existing ingest pipeline; export uses the generic `export_document`
  job type — **no new job type**, `processing_jobs.ck_jobs_type` untouched.
* **Delivery format:** migration `0027_android_resources_format` extends
  `export_deliveries.ck_deliveries_format` with `'android_resources'`. It adds no table and no
  column, and its downgrade fails closed while Android deliveries exist.
* **Frontend:** `.xml` stays in the accepted upload list, `android_resources` resolves to the
  `.xml` deliverable extension, and the format is labelled as the Android resource workflow.

---

## 9. Test evidence

Suites (all fixtures are synthetic, `backend/tests/fixtures/android_resources_factory.py`):

| Suite | Coverage |
|---|---|
| `backend/tests/integration/test_android_resources_workflow.py` | end-to-end import → translate → export (incl. container-level `translatable="false"`/`formatted="false"` inheritance, the `%f`/`%F` float contract, and item/container attribute-conflict refusal): inventory/stats, identity, plural variants as distinct segments, `<xliff:g>` and printf placeholders, `translatable="false"` protection, `formatted="false"`, RTL/Dari/Pashto and Unicode, CDATA, CRLF/BOM, product variants, byte-identical no-op, byte-surgical changed export with untouched-byte verification, re-import identity, delivery/job persistence, capability reporting, generic-XML non-regression |
| `backend/tests/security/test_android_resources_import_security.py` | DTD/XXE and entity expansion, malformed XML, deep nesting, broken `tools:locale` files, UTF-16/CP1252, duplicate identities and plural quantities, invalid quantities, five malformed-placeholder shapes, resource-count limit, protected-resource mutation, skeleton tampering, placeholder deletion/duplication/invention with reordering allowed, determinism, no-partial-import, plain-XML non-classification |
| `backend/tests/postgres/test_postgresql16_security_and_migrations.py` | live PostgreSQL 16: `0001 → 0027` chain, `0027` step-wise upgrade, constraint acceptance/rejection, downgrade guard, re-upgrade |
| `backend/tests/e2e/test_multiformat_cat_lifecycle_e2e.py` | health document-format set includes `android_resources` |

Commands and exact results for the milestone are recorded in the pull-request engineering report
(`python -m pytest backend/tests -o addopts="" -q`, `./scripts/verify_migrations.sh`, the live
PG16 suite with `--junitxml` plus `scripts/verify_pg16_migrations.py`, `ruff`, and the frontend
`tsc` / `vitest` / `vite build`).

---

## 10. References

* Android Developers — *String resources* (`developer.android.com/guide/topics/resources/string-resource`):
  `<string>`, `<string-array>`, `<plurals>` quantities, escaping table, `formatted="false"`,
  styling tags and `<annotation>`.
* Android Developers — *Localize your app*: `<xliff:g>` marking of non-translatable payloads and
  positional `%1$s` placeholders.
* `java.util.Formatter` — format-specifier grammar, argument index, flags, width, precision and
  date/time conversions.
* AAPT2 `ResourceParser.cpp` — `translatable`, `formatted`, `product` and the
  non-positional-format warning that motivates positional placeholders.
