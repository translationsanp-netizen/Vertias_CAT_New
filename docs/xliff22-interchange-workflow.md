# OASIS XLIFF 2.2 Specialist Bilingual Workflow

Upload an OASIS **XLIFF 2.2** bilingual interchange file (`.xlf`/`.xliff`) → inspect its
`notes`/`metadata`/`file`/`group`/`unit`/`segment`/`ignorable` structure and its Plural/Gender/
Select, ITS and module structures → translate and QA the CAT segments → export a validated
XLIFF 2.2 deliverable that keeps the original skeleton, notes, original data, inline codes,
module/vendor extensions, ITS standoff content and namespace declarations.

XLIFF 2.2 is implemented as a **dedicated version-specific profile** that *reuses* the merged
2.x engine only where the standard says the assumption still holds. It is **not** a version-string
alias for 2.1 and **not** a renamed 2.1 filter: 2.2 has its **own core namespace**, its own
root contract, its own `note/@ref` scoping, its own Plural/Gender/Select module, and it **removed**
the Change Tracking extension that 2.1 preserved.

| Layer | Location | What is version-specific |
| --- | --- | --- |
| Standards / dialect rules | `backend/app/filters/xliff22/dialect.py` | root contract (`@version`, core ns, `srcLang`/`trgLang`, language tags), root child ordering/cardinality, core-namespace uniformity, `note/@ref` resolution, Plural/Gender/Select, ITS/ITSM inventory, Change Tracking accounting |
| Profile (stats, warnings, capability) | `backend/app/filters/xliff22/profile.py` | 2.2 statistics keys, preservation warnings, capability matrix, shared-code relabelling |
| Import / export entry points | `backend/app/filters/xliff22/{parser,exporter}.py` | thin entry points that scope the shared engine to the 2.2 core namespace and pass `PROFILE_22` |
| Shared 2.x engine (reused, semantics unchanged) | `backend/app/filters/xliff2/{profile,parser,exporter,inline,signature,dialect}.py` | traversal, identities, inline engine, structural inventory, export skeleton rebuild |

The single change made to the shared engine is that its **core-namespace predicates became
scoped instead of hardcoded** (a `ContextVar`, defaulting to the 2.0 namespace). That is a
correctness fix, not a widening: both the 2.0 and the 2.1 profiles still gate the root namespace
inside their own `validate_root` *before* any traversal, so a 2.2 document can never enter a
2.0/2.1 code path (and vice versa). It also fixed a real latent bug in
`filters/xliff2/signature.py`: `document_inventory`/`inline_inventory` used to hardcode the 2.0
namespace, so a 2.2 document inventoried as `{files: 0, units: 0, containers: 0}` and
`structure_inventory_equal` was **vacuously true**. They now infer the core namespace from the
element they are handed.

---

## 1. Verified specification profile (evidence base)

Primary evidence, fetched and read in full:

| Document | URL | Status |
| --- | --- | --- |
| XLIFF 2.2 Part 1: Core | `https://docs.oasis-open.org/xliff/xliff-core/v2.2/cs01/xliff-core-v2.2-part1.html` | **OASIS Committee Specification 01, 13 March 2025** |
| XLIFF 2.2 Part 2: Extended | `https://docs.oasis-open.org/xliff/xliff-core/v2.2/cs01/xliff-extended-v2.2-part2.html` | **OASIS Committee Specification 01, 13 March 2025** |
| Schema index | `https://docs.oasis-open.org/xliff/xliff-core/v2.2/cs01/schemas/` | catalog: `xliff_core_2.2.xsd`, `its.xsd`, `itsm.xsd`, `plural_gender_select.xsd`, `metadata.xsd`, `matches.xsd`, `glossary.xsd`, `fs.xsd`, `resource_data.xsd`, `size_restriction.xsd`, `validation.xsd`, `catalog.xml`, **no `change_tracking.xsd`** (all dated 13 March 2025) |

Editors: Rodolfo M. Raya, Lucía Morado Vázquez.

> **Status discipline.** XLIFF 2.2 is an **OASIS Committee Specification**, *not* an OASIS
> Standard. It is never called ratified in this repository, in the UI, in the capability matrix
> (`CAPABILITY_22["is_oasis_standard"] = False`) or in the diagnostics. The capability profile
> reports `specification_status: "committee_specification"`,
> `specification_date: "2025-03-13"`, `specification_stage: "cs01 (latest stage)"`.

> **Evidence limitation (stated, not hidden).** The normative `.xsd` files listed in the index
> are **not retrievable** from this environment: every `…/schemas/*.xsd` request returns HTTP 500
> from the OASIS document server. The implementation is therefore derived from the normative
> **prose** of Parts 1 and 2 (which is what the schemas encode) plus the schema *index* above.
> Where the prose and the shipped schema file name disagree about a namespace, the discrepancy is
> recorded in §1.4 and handled explicitly instead of being resolved silently.

### 1.1 The core namespace changed

**Declared XML namespaces (Part 1, "Declared XML Namespaces"; Part 2 §1.2):**

| Purpose | URI |
| --- | --- |
| XLIFF 2.2 **core** | `urn:oasis:names:tc:xliff:document:2.2` |
| XLIFF 2.0/2.1 core (the shared 2.x namespace) | `urn:oasis:names:tc:xliff:document:2.0` |
| `mda` metadata module | `urn:oasis:names:tc:xliff:metadata:2.0` |
| `matches`, `glossary`, `fs`, `res`, `slr`, `val` modules | `…:{matches,glossary,fs,resourcedata,sizerestriction,validation}:2.0` |
| W3C ITS | `http://www.w3.org/2005/11/its` |
| XLIFF ITS Module | `urn:oasis:names:tc:xliff:itsm:2.0` |
| **Plural/Gender/Select module (new in 2.2)** | `urn:oasis:names:tc:xliff:pgs:1.0` |

This is the decisive difference from 2.1. XLIFF 2.1 deliberately kept the 2.0 namespace *and*
the 2.0 core schema, so it had to be dispatched on the declared `@version` alone. XLIFF 2.2 moved
the core vocabulary to its own namespace, so dispatch can — and does — key on the namespace, and
`@version` is confirmed as a second, independent gate.

### 1.2 What 2.2 actually changed (Part 2 Appendix D)

* **Item 09 — Change Tracking Extension removed entirely.** In 2.1 it had already been demoted to
  informative; in 2.2 it is gone and no schema is published for it. CAT therefore treats
  `urn:oasis:names:tc:xliff:changetracking:2.0` (and the stray `:2.1` spelling) as *extension
  content*: preserved verbatim, counted, reported, never validated against a schema that no
  longer exists, never interpreted.
* **Item 10 — the Plural, Gender and Select module added** (see §1.3).
* **Items 07/08/12/13** — schema imports updated, `res:resourceItem` may carry `<notes>`, and the
  specification was split into Part 1 (Core) and Part 2 (Extended).
* **§1.1 / Appendix D, "Backward compatibility"**: "All valid XLIFF 2.0 and 2.1 files are valid
  XLIFF 2.2 files." That is the *standard's* claim about the core grammar, and it is why reusing
  the traversal/inline/identity/signature layers is sound. It is **not** a licence to accept
  2.0/2.1 *documents* in the 2.2 profile: those keep their own namespaces, their own profiles and
  their own contracts (§3).

### 1.3 The Plural/Gender/Select module (Part 2 §4.9)

* Namespace `urn:oasis:names:tc:xliff:pgs:1.0`, schema `plural_gender_select.xsd`, registered
  fragment-identification prefix `pgs`.
* **No module elements.** PGS is expressed with exactly two attributes:
  * `pgs:switch` on `<unit>` — a space-separated list of `selector:variable` pairs, selector
    keyword ∈ {`plural`, `ordinal`, `gender`, `select`} **only**;
  * `pgs:case` on `<segment>` — a space-separated tuple of values, parallel to the `switch` list.
* **Arity rule:** the number of values in a `case` MUST equal the number of selectors in the
  unit's `switch`.
* **Value spaces:** `plural`/`ordinal` → a number **or** one of `zero|one|two|few|many|other`;
  `gender` → `feminine|masculine|neuter|other` **or** free-form text; `select` → anything, with
  `other` as the conventional fallback.
* Recommended practices §4.9.7: translator-readable ids, selector order preserved, notes for
  plural explanations.

### 1.4 The ITSM namespace discrepancy (handled, not resolved)

The declared-namespace lists of Part 1 and Part 2 both name `urn:oasis:names:tc:xliff:itsm:2.0`
for the XLIFF ITS Module. The only occurrence of `urn:oasis:names:tc:xliff:itsm:2.1` in the 2.2
package is a single `<mrk>` wildcard sentence in Part 1 §3.2.3.6. As with the analogous 2.1
Change Tracking discrepancy, both spellings are **accounted for** rather than one being blessed:
`:2.0` is the module namespace, `:2.1` is counted separately as a *legacy spelling*, reported with
`xliff22.its_legacy_namespace`, and **never rewritten** in the exported document.

### 1.5 `version` is described as `2.0 | 2.1 | 2.2`

Part 1 §3.3.1.42 states that "for this specification the version is `2.2`" and describes the
value space as `2.0`, `2.1` **or** `2.2`. Read literally, a root in the 2.2 namespace declaring
`version="2.1"` is schema-shaped. It is nevertheless **refused** here, and deliberately:

* XLIFF 2.1 is defined in the 2.0 namespace; "2.1 vocabulary in the 2.2 namespace" is not a
  document any conformance clause describes, and
* accepting it would silently create a third, unlabelled dialect whose preservation obligations
  nobody has defined.

So the 2.2 profile requires the exact pair *2.2 core namespace* **and** raw `@version="2.2"`,
and refuses each mismatch with its own typed diagnostic (§3).

---

### 1.6 Fragment identification: the whole expression is validated (Part 2 §2.1–§2.3)

`<note>/@ref` is a fragment identifier, and Part 2 §2 constrains the **entire expression**, not
just the selector that finally names an element. A resolver that only looks at the last selector
accepts `#f=wrong/u=u1/s1`, `#u=u1/f=f1/s1`, `#f=f1/f=f1/u=u1/s1` and `#s1/s2` — all
non-conformant. The 2.2 resolver therefore parses the expression into selectors, validates the
expression **as a whole**, and only then resolves the terminal selector inside the enclosing unit.

Grammar and constraints implemented (all from §2, §2.1, §2.3):

| Rule (normative text) | What is enforced |
| --- | --- |
| `#` `[/]` `selector {"/" selector}`; `selector ::= [prefix "="] id`; both are **NMTOKEN**s | lexical parse against the **exact** XML 1.0 (Fifth Edition) `NameChar` production (§1.7); empty selectors and non-NMTOKEN prefixes/ids are refused |
| "There MUST NOT be two identical prefixes in the expression." | duplicate `f`, `g`, `u`, module or terminal prefixes refused |
| "the following selectors MUST be declared in this order: file selector, group selector and unit selector" | `f` before `g` before `u`; any other order refused |
| "Only one of them MAY be used" (module/extension, `note`, `segment`/`ignorable`/source-inline, target-inline, `data`) | a second terminal selector is refused |
| "The one used MUST be the last selector" | an ancestor selector after a terminal one, or a terminal that is not last, is refused |
| §2.1 — `f`/`g`/`u` name real `<file>`/`<group>`/`<unit>` ids | a declared ancestor selector must equal the enclosing file id, be an ancestor group id of the unit, or equal the unit id; otherwise the reference does not resolve |
| §2.2 — module selectors use registered prefixes | `n`/`d`/module prefixes are recognised, then refused as note-ref targets (§3.3.1.27 only allows a `segment`, `source` or `target`); an unregistered prefix is refused separately |
| §2.3 — "Any unit, group or file selector missing to resolve the relative reference is obtained from the immediate enclosing unit, group or file elements." | a reference without a leading `/` inherits the omitted `f`/`g`/`u` from the enclosing ancestry; an **absolute** reference inherits nothing, so it must name the enclosing file and unit |
| §2.1 — `t` addresses the target side, a bare id the source side | side-aware lookup: a source and a target inline element may share one id, so the side is chosen by the selector, never "first match" |

Every refusal keeps the existing typed diagnostic (`XLIFF22_NOTE_REF_INVALID`) and adds a precise
`reason` plus the offending expression part (`selectors`, `declared_file`/`enclosing_file`,
`declared_group`/`enclosing_groups`, `declared_unit`/`enclosing_unit`, `duplicate_prefix`,
`ancestor_selectors`, `selector_prefix`, `terminal_id`, `terminal_selector`, `missing_selectors`):

| `reason` | Meaning |
| --- | --- |
| `not_a_fragment_identifier` | the value is not a `#` fragment at all (an external IRI cannot name an element of the unit) |
| `empty_fragment`, `empty_selector`, `malformed_selector` | lexical grammar violations |
| `duplicate_prefix` | the same prefix appears twice |
| `selectors_out_of_order` | `f`/`g`/`u` not in file→group→unit order |
| `multiple_terminal_selectors`, `terminal_selector_not_last` | the "exactly one, and last" terminal rule |
| `missing_terminal_selector` | the expression names no `segment`/`source`/`target` at all |
| `file_selector_mismatch`, `group_selector_mismatch`, `unit_selector_mismatch` | a declared ancestor selector contradicts the real ancestry |
| `group_selector_outside_enclosing_group`, `file_selector_outside_enclosing_file` | the selector names an ancestor kind the note's unit does not have |
| `absolute_reference_missing_ancestor_selector` | an absolute expression omitted `f`/`u`, which §2.3 does not inherit |
| `unresolved`, `unresolved_target_inline` | the terminal id does not exist in the unit (on the requested side) |
| `ambiguous_reference` | defence in depth: an id collides between element kinds, so the resolver refuses instead of guessing |
| `references_note_or_data`, `references_module_element`, `references_builtin_code`, `unregistered_selector_prefix` | a terminal that §3.3.1.27 does not permit for `note/@ref` |

Success is reported as `segment`, `ignorable`, `source-inline` or `target-inline`, so a caller can
tell which kind of element an annotation actually addresses. The same resolver runs at the export
boundary, so a tampered skeleton whose earlier selector was rewritten is refused there too.

**Deliberate scope boundary:** the merged XLIFF **2.1** profile keeps its own `note/@ref` handling
unchanged. This correction is made to the 2.2 resolver only, so no 2.0/2.1 behaviour and no merged
contract moved.

### 1.7 The selector character set is the exact XML `NMTOKEN` production

Part 2 §2 types `<prefix>` and `<id>` as **`NMTOKEN`**, i.e. XML Schema production [7], which is
XML 1.0 (Fifth Edition) §2.3:

```
NMTOKEN        ::= (NameChar)+
NameChar       ::= NameStartChar | "-" | "." | [0-9] | #xB7
                   | [#x0300-#x036F] | [#x203F-#x2040]
NameStartChar  ::= ":" | [A-Z] | "_" | [a-z] | [#xC0-#xD6] | [#xD8-#xF6] | [#xF8-#x2FF]
                   | [#x370-#x37D] | [#x37F-#x1FFF] | [#x200C-#x200D] | [#x2070-#x218F]
                   | [#x2C00-#x2FEF] | [#x3001-#xD7FF] | [#xF900-#xFDCF] | [#xFDF0-#xFFFD]
                   | [#x10000-#xEFFFF]
```

The character set is implemented **exactly**, as an explicit range table
(`_XML_NAME_START_CHAR_RANGES` + `_XML_NAME_CHAR_EXTRA_RANGES` →
`_XML_NAME_CHAR_RANGES`), and exposed once as `dialect.is_xml_nmtoken()` so the resolver and its
tests share a single definition.

Python's `\w` is deliberately **not** used, because it is wrong in both directions:

| Direction | Example | `\w` | XML `NameChar` | Consequence of using `\w` |
| --- | --- | --- | --- | --- |
| False reject | `U+0300`–`U+036F` combining marks (Persian/Arabic harakat, Devanagari nukta, Vietnamese tone marks) | no | **yes** | a conformant `<segment id="فقرةً">` / `#فقرةً` reference would be refused |
| False accept | `U+00AA` ª, `U+00B2` ² | yes | no | a malformed expression would be accepted |

What this means in practice:

* `#فقرةً`, `#مَلَف`, `#क़`, `#á`, `#中文`, `#.s-1`, `#1`, `#my:elem` are **accepted** — every
  one of them is a legal `NMTOKEN`.
* `#a b`, `#a\tb`, `#a/b`, `#a=b=c`, `#a#b`, `#ª1`, `#a²`, `U+037E` (the `#x370-#x37D` /
  `#x37F` gap), `U+FFFE`, `U+FFFF` and control characters are **refused** with
  `reason=malformed_selector` (or `empty_selector` for a `//` gap) and the offending selector in
  `diagnostics["selector"]`.
* Non-BMP identifiers (`#x10000`–`#xEFFFF`) are accepted; the range is written for Python's
  Unicode strings, so no surrogate splitting is involved.

Verification is not by inspection: `test_xliff22_fragment_nmtoken_is_the_exact_xml_production`
compares `is_xml_nmtoken()` against an **independently written** copy of the production at every
range edge and its neighbours (so an off-by-one cannot pass), plus named accept/reject cases, and
`test_xliff22_note_ref_accepts_nmtoken_identifiers` proves a combining-mark and a punctuation id
survive import **and** a byte-identical no-op export. Locally the same comparison was also run
exhaustively over all 1 114 112 code points of `U+0000`–`U+10FFFF`: **0 mismatches**.

**Scope:** this is lexical compatibility for the 2.2 fragment resolver only. Identifier
*declarations* (`<unit>/@id`, `<segment>/@id`, …) are not restricted by this filter beyond the
uniqueness rules Part 1 §3.3.1.21 states, so no document that imported before is refused now.

## 2. Requirement → implementation → test (evidence table)

Every applicable 2.2 requirement this milestone implements, with the code that enforces it and
the test that proves it. Test names are unqualified; integration tests live in
`backend/tests/integration/test_xliff22_workflow.py`, security tests in
`backend/tests/security/test_xliff22_import_security.py`.

| # | 2.2 requirement / risk | Implementation decision | Test coverage |
| --- | --- | --- | --- |
| 1 | Core namespace is `…:document:2.2`, distinct from 2.0/2.1 | `XLIFF22_CORE_NS`; detector branch on the validated root; `PROFILE_22.core_namespace` | `test_xliff22_detection_uses_the_dedicated_core_namespace`, `test_xliff22_profile_declares_the_export_and_import_contract` |
| 2 | Exact raw `@version == "2.2"`; no trim/case-fold/normalise | `dialect22.validate_root` compares the raw attribute; the shared core engine never sees an unvalidated root | `test_xliff22_rejects_whitespace_padded_versions_and_preserves_the_raw_value` (`" 2.2 "`, `"2.2 "`, `" 2.2"`), `test_xliff22_rejects_any_version_that_is_not_exactly_2_2` (`2.0`, `2.1`, `2.2.0`, `2.20`, `""`, `V2.2`) |
| 3 | Raw invalid value must survive into diagnostics | `declared_version_raw` / `declared_version_repr` / `declared_version_trimmed` + `reason: version_has_surrounding_whitespace` (never "normalised into" acceptance) | same test; `test_xliff22_rejects_a_missing_version` |
| 4 | Namespace/version confusion must be refused, in both directions | 2.2 ns + 2.0/2.1 `@version` → `XLIFF22_VERSION_UNSUPPORTED`; 2.0/2.1 ns + `version="2.2"` → `XLIFF22_CORE_NAMESPACE_UNSUPPORTED` (own parser) / `XLIFF2_VERSION_UNSUPPORTED` (2.0 detector, unchanged) | `test_xliff22_rejects_a_2_0_namespace_document_with_2_2_version`, `test_xliff22_rejects_the_shared_2_0_namespace`, `test_xliff22_rejects_a_foreign_namespace_claiming_2_2`, `test_xliff22_rejects_a_mixed_core_namespace_tree` |
| 5 | A mixed core-namespace tree is namespace confusion, not a structure error | `validate_core_namespace_uniformity` runs **before** `validate_root_children` at the parser boundary | `test_xliff22_rejects_a_mixed_core_namespace_tree` |
| 6 | 2.0 and 2.1 profiles must still refuse 2.2 | each profile's own root validator is unchanged; parser and exporter both re-validate | `test_xliff22_parser_refuses_a_genuine_2_0_document`, `test_xliff22_parser_refuses_a_genuine_2_1_document`, `test_xliff22_detector_keeps_routing_2_0_and_2_1_documents`, `test_a_2_0_document_still_uses_the_2_0_profile`, `test_a_2_1_document_still_uses_the_2_1_profile`, `test_xliff21_parser_still_refuses_a_2_2_document` |
| 7 | Root content model `notes? → mda:metadata? → file+`, strict order and cardinality | `validate_root_children` (order table + occurrence counters) | `test_xliff22_rejects_metadata_before_notes`, `test_xliff22_rejects_notes_after_file`, `test_xliff22_rejects_duplicate_root_notes`, `test_xliff22_rejects_duplicate_root_metadata`, `test_xliff22_rejects_an_unknown_root_child`, `test_xliff22_rejects_a_document_without_files` |
| 8 | Root-level `<notes>` and root-level `<mda:metadata>` are legal *and* preserved | counted in stats (`root_notes`, `root_metadata`), preserved verbatim, exported unchanged | `test_xliff22_full_core_structures_are_preserved_and_counted`, `test_xliff22_pgs_unit_nested_in_a_group_is_scoped_correctly` (`root_notes`), `test_xliff22_metadata_module_keeps_its_2_0_namespace` |
| 9 | No `metadata:2.2` module exists, so no root position for it | `MODULE_NAMESPACES_22` keeps the `…:2.0` module set; an undefined `…:metadata:2.2` root child is a root-structure violation | `test_xliff22_metadata_2_2_namespace_is_not_the_metadata_module` |
| 10 | `version` and `srcLang` are REQUIRED; `srcLang`/`trgLang` must be `xs:language` | `validate_root` + `validate_language_tag` (no rewriting, no second normalisation system — `app.domain.identifiers.canonicalize_bcp47` only) | `test_xliff22_rejects_a_missing_src_lang`, `test_xliff22_rejects_an_invalid_src_lang`, `test_xliff22_rejects_a_padded_src_lang` |
| 11 | `trgLang` REQUIRED **iff** any `<target>` exists (Part 1 §3.2.2.1) | import refusal + export guard (`requires_target_language_for_export`) that fires **before** a single target byte is written; zero-change byte copy still allowed | `test_xliff22_rejects_targets_without_trg_lang`, `test_xliff22_export_refuses_a_skeleton_that_lost_its_trg_lang` |
| 12 | `xml:lang` on `source`/`target` must agree with the declared language | comparison after canonicalisation, attribute never rewritten | `test_xliff22_rejects_a_source_xml_lang_mismatch`, `test_xliff22_rejects_a_target_xml_lang_mismatch` |
| 13 | `note/@ref` must target a `segment`/`source`/`target` **in the enclosing unit** (§3.3.1.27) | `validate_note_refs` with side-aware lookup (`t=` → target side only, bare → source side only) and unit scoping | `test_xliff22_note_ref_forms_resolve_within_the_unit`, `test_xliff22_rejects_a_note_ref_pointing_outside_the_unit`, `test_xliff22_rejects_a_file_level_note_ref`, `test_xliff22_rejects_an_unresolved_note_ref`, `test_xliff22_rejects_a_note_ref_to_a_note`, `test_xliff22_export_refuses_a_tampered_note_ref` |
| 13a | The **whole fragment expression** must be validated — grammar, no duplicate prefixes, `f`→`g`→`u` order, one terminal selector, last; declared ancestor selectors must match the real ancestry; relative references inherit omitted selectors (§2.1–§2.3) | `_parse_fragment_expression` → `_selector_structure_error` → `_resolve_fragment` (`dialect.py`) | `test_xliff22_note_ref_rejects_a_wrong_ancestor_selector` (4), `…rejects_duplicate_or_misordered_ancestor_selectors` (4), `…rejects_invalid_terminal_selectors` (6), `…rejects_a_malformed_expression` (2), `…accepts_truthful_expressions` (8), `…t_inline_selectors_are_side_aware` (2), `…ambiguity_is_refused_not_guessed`, `test_xliff22_export_refuses_a_skeleton_with_a_wrong_ancestor_selector` |
| 13b | `<prefix>`/`<id>` are `NMTOKEN`s (§2 grammar), i.e. the exact XML `NameChar` set — not a `\w` approximation | `is_xml_nmtoken()` over an explicit XML 1.0 (Fifth Edition) range table (§1.7) | `test_xliff22_fragment_nmtoken_is_the_exact_xml_production`, `…note_ref_accepts_nmtoken_identifiers` (combining mark, punctuation), `…note_ref_rejects_a_non_nmtoken_character` (`U+00AA`), `…note_ref_rejects_other_non_nmtoken_selectors` |
| 14 | Plural/Gender/Select: `switch`/`case` grammar, keywords, value spaces, arity | `parse_switch` + `validate_pgs`; a PGS module **element** is refused (the module defines none) | `test_xliff22_pgs_selector_kinds_are_accepted` (plural/ordinal/gender/select/combined), `test_xliff22_rejects_an_unknown_selector_keyword`, `test_xliff22_rejects_a_switch_item_without_a_colon`, `test_xliff22_rejects_an_empty_switch`, `test_xliff22_rejects_a_case_without_a_switch`, `test_xliff22_rejects_a_case_arity_mismatch`, `test_xliff22_rejects_a_case_value_incompatible_with_its_selector`, `test_xliff22_rejects_the_icu_equals_spelling`, `test_xliff22_rejects_a_pgs_module_element`, `test_xliff22_rejects_a_pgs_attribute_on_the_wrong_element`, `test_xliff22_export_refuses_tampered_pgs_arity` |
| 15 | Variants must never be flattened into one string | every `case` segment is an **independent CAT segment** with its own source/target; the `switch`/`case` attributes are never rewritten | `test_xliff22_pgs_variants_are_independent_segments_never_flattened`, `test_xliff22_pgs_selector_kinds_are_accepted` (asserts verbatim `switch` after a changed export) |
| 16 | ITS Module (§4.8) structure, attributes, references | `validate_its`: container placement (`ITS_ELEMENT_PARENTS`), `its:version`, `xml:id` uniqueness + ≥1 record child, document-wide standoff refs, data-category attribute counting, ITSM-namespace element counting, legacy `itsm:2.1` accounting | `test_xliff22_its_is_validated_and_preserved_but_not_interpreted`, `test_xliff22_its_legacy_namespace_is_reported_not_rewritten`, `test_xliff22_rejects_a_misplaced_its_element`, `test_xliff22_rejects_an_its_version_other_than_2_0`, `test_xliff22_rejects_an_unresolved_its_standoff_reference` |
| 17 | Change Tracking is **removed** in 2.2 (Appendix D item 09) | no schema is consulted; content is counted, reported (`xliff22.change_tracking_removed`) and preserved byte-for-byte; never mapped to CAT state | `test_xliff22_change_tracking_is_preserved_as_removed_extension_data` (byte-identical zero-change export incl. the CT elements) |
| 18 | Unknown extensions must survive safely and never be silently dropped | vendor-namespace content is preserved verbatim; vendor markup *inside* `source`/`target` is refused (no defined inline semantics) | `test_xliff22_vendor_extensions_survive_a_changed_export`, `test_xliff22_rejects_vendor_markup_inside_source` (`XLIFF2_UNSUPPORTED_INLINE`) |
| 19 | Stable identity across import → export → re-import | shared deterministic `natural_key` + `<file>#u:<unit>` / `<unit>/seg:<id>` identity | `test_xliff22_reimport_after_changed_export_keeps_identity`, `test_xliff22_api_upload_translate_export_delivery_and_reimport` |
| 20 | Inline/pairing integrity, `translate="no"` protection, `state`/`subState` mapping | shared inline engine (`cp/ph/pc/sc/ec/mrk/sm/em`) under the 2.2 core namespace; protected units are never written | `test_xliff22_protected_content_is_never_overwritten`, `test_xliff22_rejects_a_dangling_inline_start_ref`, `test_xliff22_does_not_disturb_the_2_0_document_model` |
| 21 | `target/@order` validated against §4.8.2 of the core (2.0 text, unchanged in 2.2) | shared validation; preserved, never applied | `test_xliff22_target_order_is_validated_but_never_applied` |
| 22 | Zero-change export must be byte-identical (incl. BOM and XML declaration) | shared no-op path returns the original bytes | `test_xliff22_zero_change_export_is_byte_identical` (incl. the BOM fixture) |
| 23 | Changed export: only authorised targets change; structural equivalence proven | exporter re-parses its own output and compares `document_inventory` | `test_xliff22_changed_export_rewrites_only_the_authorised_target`, `test_xliff22_export_structure_diff_is_empty`, `test_xliff22_inventory_detects_a_preserved_structure_change` |
| 24 | Deterministic repeated export | no clock/randomness/dict-order dependence | `test_xliff22_changed_export_is_deterministic` |
| 25 | Export skeleton is re-validated, never trusted | `PROFILE_22.validate_root` runs again at the exporter boundary, before the rebuild | `test_xliff22_export_refuses_a_skeleton_that_lost_its_2_2_namespace`, `test_xliff22_export_refuses_a_padded_version_skeleton`, `test_xliff22_export_refuses_a_skeleton_that_lost_its_files` |
| 26 | Fail closed on XML attacks | shared `archive_guard` / `safe_xml_fromstring` boundary: DTD and external entities rejected, entity-expansion guard, size/depth/encoding limits | `test_xliff22_rejects_doctype_and_external_entities`, `test_xliff22_rejects_entity_expansion_bomb`, `test_xliff22_rejects_malformed_xml`, `test_xliff22_rejects_excessive_group_nesting` |
| 27 | Bounded resource use | `max_xliff2_units/segments/group_depth` + new `max_xliff22_pgs_variants=500` | `test_xliff22_enforces_the_per_unit_variant_ceiling`, `test_xliff22_limits_accept_a_document_within_the_unit_ceiling` |
| 28 | Refusals are typed, actionable, leak no paths/secrets, and persist **nothing** | 13 `XLIFF22_*` codes; API 4xx before any write | `test_xliff22_api_rejection_is_typed_and_leaves_no_records` (5 payloads × 0 documents/versions/segments), `test_xliff22_root_validator_is_callable_without_the_detector` |
| 29 | Diagnostics must not mislabel the version | shared-engine codes relabelled at the 2.2 boundary; `xliff_profile == "2.2"` | every security test via `_assert_typed` |
| 30 | Honest capability declarations | `test_xliff22_capability_matrix_is_truthful`, `test_xliff22_health_advertises_the_format`, `test_xliff22_visual_capability_is_structural_only` |
| 31 | Delivery format + additive migration + downgrade guard | `0026_xliff22_format` extends `ck_deliveries_format` only; job type stays `export_document` | `test_pg16_migration_0026_xliff22_constraint_and_downgrade_guard`; `test_xliff22_api_upload_translate_export_delivery_and_reimport` |
| 32 | Frontend format mapping | `NativeDocumentFormat` union, `.xlf` extension, label `XLIFF 2.2 (.xlf)` | `frontend/src/test/multiformat_workspace_ui.test.tsx` |

---

## 3. Dispatch rules (namespace first, exact version second)

```
root QName {urn:oasis:names:tc:xliff:document:2.2}xliff
├── @version == "2.2"        → detected_format "xliff22", filter_id "xliff22-core-v1" (PROFILE_22)
├── @version == " 2.2 " / "2.2 " / " 2.2"
│                            → XLIFF22_VERSION_UNSUPPORTED,
│                              reason "version_has_surrounding_whitespace",
│                              declared_version_raw preserved (never trimmed into acceptance)
├── @version == "2.0"/"2.1"  → XLIFF22_VERSION_UNSUPPORTED (supported_versions ["2.2"])
└── anything else            → XLIFF22_VERSION_UNSUPPORTED
root QName {urn:oasis:names:tc:xliff:document:2.0}xliff
├── @version == "2.0"        → xliff2  (PROFILE_20)      unchanged
├── @version == "2.1"        → xliff21 (PROFILE_21)      unchanged
└── @version == "2.2"        → XLIFF2_VERSION_UNSUPPORTED (2.0 version gate, unchanged)
root QName {urn:oasis:names:tc:xliff:document:1.2}xliff    → the XLIFF 1.2 filter (unchanged)
```

* Routing happens on the **validated root**, after the XML security boundary and before any
  content is read.
* The 2.2 validator is the single source of truth for the 2.2 gate: the detector calls it, the
  parser calls it again, and the exporter calls it a third time. No layer trusts another.
* Prefixes are irrelevant — only namespace URIs are compared (`test_xliff22_prefix_variation_is_accepted`).
* A document that mixes 2.2 and 2.0 elements is refused as namespace confusion **before** the
  content model is evaluated, so the diagnostic names the actual problem.
* `xliff2`, `xliff21` and `xliff22` deliberately share the registered media type
  `application/xliff+xml` and the canonical extension `.xlf`: those are format-level facts, and
  the honest discriminator is the `format` key plus the declared version and namespace.

---

## 4. Import contract

* **Identity.** `natural_key` (64-hex content hash) plus `<file>#u:<unit>` and
  `<unit>/seg:<id>` ordinals, shared with 2.0/2.1 so re-import after export keeps every segment
  address stable.
* **Sources and targets.** `source` text is extracted with inline codes reconstructed; an existing
  `target` is carried over only when it matches the declared language, is not protected, and its
  inline structure is compatible — otherwise it is reported, never guessed.
* **Inline codes.** `cp`, `ph`, `pc`, `sc`/`ec`, `mrk`, `sm`/`em` with id uniqueness, pairing,
  nesting and `startRef`/`dataRef` validation, all in the 2.2 core namespace.
* **Plural/Gender/Select.** Each `case` becomes its own segment (never concatenated). The
  `pgs:switch` / `pgs:case` attributes are carried on the segment metadata and re-emitted
  verbatim; the variant *set* is never re-modelled.
* **Notes.** Root `<notes>`, `file`/`group`/`unit` `<notes>` and `note/@ref` are validated and
  preserved. Root-level notes are counted (`root_notes`).
* **Protected content.** `translate="no"` units are inventoried and never written.
* **Limits.** 2.2 adds `max_xliff22_pgs_variants` (default 500) to the shared unit/segment/depth
  limits; exceeding any limit is `XLIFF22_LIMIT_EXCEEDED` with the limit name in the diagnostics.

## 5. Export contract

* **Unchanged export** returns the original bytes byte-for-byte — XML declaration, BOM, prefix
  spelling, attribute order, whitespace, comments and every preserved module/extension included.
  The no-op path is proven on the BOM fixture, not claimed.
* **Changed export** rebuilds the document from the original skeleton, rewriting only the
  authorised `<target>` content (and a `<state>`/`<subState>` that the workflow owns).
  `trgLang` must already exist: an export that would have to *create* a target in a target-less
  document is refused (`XLIFF22_TARGET_LANGUAGE_REQUIRED`), because §3.2.2.1 makes that document
  con-formant only while it has no target.
* **Verification.** After the rebuild the exporter re-parses its own output and compares a
  structural inventory (`document_inventory`: root, namespace map, per-file/group/unit/segment
  counts, core-element census, foreign-element hashes, per-segment source signatures) against the
  import inventory. Volatile fields (`target_present`, `target_inline`) are excluded; everything
  else must match (`structure_inventory_equal`). Any drift is a hard
  `EXPORT_RECONSTRUCTION_FAILED`/`EXPORT_PACKAGE_VALIDATION_FAILED`, never a silent normalisation.
* **Determinism.** Two identical exports of the same input produce identical bytes.

### Honest limitations

* **Semantic editing of Plural/Gender/Select is supported per variant only.** Translators edit
  each `case` segment; the tool never adds, removes, reorders or re-selects variants, and never
  rewrites `switch`/`case`. Remodelling a variant set is explicitly unsupported.
* **`validation`, `matches`, `glossary`, `fs`, `resourcedata`, `sizerestriction`, `metadata` and
  ITS are preserved and (for ITS) structurally validated — they are not interpreted.** Validation
  *rules* are not evaluated against CAT content; the module content is carriage, not behaviour.
* **`subFlows` and `<skeleton>` reconstruction** remain uninterpreted, exactly as in 2.0/2.1.
* **Reference-artifact limitation.** The normative XSDs could not be downloaded in this
  environment (HTTP 500), so schema-level validation is reproduced from the normative prose and
  the schema index. This is stated here rather than presented as schema-validated.

---

## 6. Module capability matrix

The four categories the milestone requires, applied to every module/feature of Part 2:

| Module / feature | Namespace | Category | What actually happens |
| --- | --- | --- | --- |
| Core grammar (`file`/`group`/`unit`/`segment`/`ignorable`, inline, `notes`, `originalData`, `state`/`subState`) | `…:document:2.2` | **Fully interpreted** | parsed into CAT nodes/segments, edited, exported |
| Plural / Gender / Select variant **separation** | `…:pgs:1.0` (`switch`/`case`) | **Fully interpreted** (per variant) | each `case` is an independent segment; variant *sets* are never remodelled |
| `note/@ref` | core | **Validated and preserved**, not interpreted | resolution against the enclosing unit enforced on import and re-verified on export |
| ITS / ITSM (`its:`, `itsm:` elements) | W3C ITS + `…:itsm:2.0` | **Validated and preserved**, not interpreted | placement, `its:version`, `xml:id`, standoff references and counts validated; content re-emitted verbatim |
| Change Tracking | `…:changetracking:2.0` / `:2.1` | **Preserved without interpretation** (module **removed** in 2.2) | counted, reported, byte-preserved; no schema consulted (none published) |
| `metadata` (`mda`) | `…:metadata:2.0` | **Preserved without interpretation** | position validated, content carried through |
| `matches` | `…:matches:2.0` | **Preserved without interpretation** | carried through |
| `glossary` | `…:glossary:2.0` | **Preserved without interpretation** | carried through |
| `fs` (format style) | `…:fs:2.0` | **Preserved without interpretation** | carried through |
| `resourcedata` | `…:resourcedata:2.0` | **Preserved without interpretation** | carried through |
| `sizerestriction` | `…:sizerestriction:2.0` | **Preserved without interpretation** | carried through |
| `validation` | `…:validation:2.0` | **Preserved without interpretation** | rules carried through; **not evaluated** |
| Vendor / unknown extensions | any other URI | **Preserved without interpretation** | element/attribute hashes enter the inventory, so a change is detectable |
| `…:metadata:2.2`, `…:changetracking:2.1` at root | — | **Explicitly refused / reclassified** | no `:2.2` module exists → root-structure refusal; `:2.1` CT spelling → reported extension, not a module |
| PGS variant-set remodelling | — | **Explicitly refused** | not offered in the API/UI; not attempted on export |

`CAPABILITY_22["plural_gender_select"] = "interpreted_per_variant_metadata_preserved"` and every
other string in that matrix is emitted by `/health` and asserted by
`test_xliff22_capability_matrix_is_truthful`, so the running system cannot over-claim.

---

## 7. Security boundary

| Threat | Control | Test |
| --- | --- | --- |
| DTD / XXE / external entities | shared hardened parser rejects any DOCTYPE and every external entity reference | `test_xliff22_rejects_doctype_and_external_entities` |
| Entity-expansion ("billion laughs") | entity guard at the XML boundary | `test_xliff22_rejects_entity_expansion_bomb` |
| Malformed XML | `XLIFF22_MALFORMED` with filename and parse position, no filesystem path | `test_xliff22_rejects_malformed_xml` |
| Namespace confusion | core-namespace uniformity check before the content model; foreign claims refused | `test_xliff22_rejects_a_mixed_core_namespace_tree`, `test_xliff22_rejects_a_foreign_namespace_claiming_2_2` |
| Version confusion | exact raw comparison at three boundaries (detector, parser, exporter) | `test_xliff22_rejects_any_version_that_is_not_exactly_2_2`, `test_xliff22_export_refuses_a_padded_version_skeleton` |
| Duplicate ids | unit/segment id uniqueness → `XLIFF22_DUPLICATE_ID` | `test_xliff22_rejects_a_duplicate_unit_id`, `test_xliff22_rejects_a_duplicate_segment_id` |
| Invalid references (`note/@ref`, ITS standoff, inline `startRef`) | unit-scoped resolution + shared inline engine | `test_xliff22_rejects_a_note_ref_pointing_outside_the_unit`, `test_xliff22_rejects_an_unresolved_its_standoff_reference`, `test_xliff22_rejects_a_dangling_inline_start_ref` |
| Malformed Plural/Gender/Select | grammar, keyword, value-space and arity validation | 7 `test_xliff22_rejects_*` PGS tests |
| Unexpected module elements | PGS defines none; ITS element placement table | `test_xliff22_rejects_a_pgs_module_element`, `test_xliff22_rejects_a_misplaced_its_element` |
| Invalid root-child ordering | ordered content model with occurrence counters | `test_xliff22_rejects_metadata_before_notes`, `test_xliff22_rejects_notes_after_file` |
| Malformed language declarations | `xs:language` check on every declared and `xml:lang` value | `test_xliff22_rejects_an_invalid_src_lang`, `test_xliff22_rejects_a_padded_src_lang`, `…xml_lang_mismatch` pair |
| Export-skeleton tampering | skeleton re-validated at the exporter boundary, then structurally diffed | 6 `test_xliff22_export_refuses_*` tests |
| Protected-content mutation | `translate="no"` inventory enforced on write | `test_xliff22_protected_content_is_never_overwritten` |
| Resource exhaustion | size/depth/unit/segment/variant ceilings | `test_xliff22_rejects_excessive_group_nesting`, `test_xliff22_enforces_the_per_unit_variant_ceiling` |
| Partial persistence on refusal | every refusal happens before a DB write; API returns typed 4xx | `test_xliff22_api_rejection_is_typed_and_leaves_no_records` |

No diagnostic message contains a filesystem path, a DSN, a hostname or a secret; only the uploaded
filename, the element/attribute names and the declared values appear.

---

## 8. Platform integration

| Surface | Change |
| --- | --- |
| Detector | `_detect_xliff22_package`, reached only from the validated 2.2-namespace root; `FORMAT_MEDIA_TYPES`/`FORMAT_EXTENSIONS` entries |
| Registry | `xliff22` → `PROFILE_22`, `parse_document_package`/`reconstruct_document_package` dispatch |
| API / health | `xliff22` in `documents` and `interchange` capability lists; Tier-2 visual rendering remains `unsupported` (structural preview only) |
| Services | document, preview and visual-preview services accept the format (Tier-1 structural rendering) |
| Sidecar | `capability_matrix.py` mirrors the backend: format advertised, visual rendering `unsupported` — no fabricated rendering |
| Config | `max_xliff22_pgs_variants` (default 500) |
| Delivery/DB | migration `0026_xliff22_format` extends `ck_deliveries_format` with `'xliff22'` (additive, reversible, downgrade-guarded). Job type stays the generic `export_document`; `ck_jobs_type` untouched |
| Frontend | `NativeDocumentFormat` union, `.xlf` extension, label `XLIFF 2.2 (.xlf)` |
| CI/verification | `scripts/verify_migrations.sh` expected head `0026_xliff22_format`; PG16 verifier requires the 0026 evidence test; two workflow `EXPECTED_HEAD` values updated |

Migration details (`backend/migrations/versions/0026_xliff22_format.py`):

* down-revision `0025_xliff21_format`, revision `0026_xliff22_format` — derived from the actual
  head, no renumbering, no history rewrite;
* upgrade drops and recreates `ck_deliveries_format` with the previous member set **plus**
  `'xliff22'` (superset: no existing row can become invalid);
* downgrade refuses while any `xliff22` delivery exists
  (`"Refusing to downgrade migration 0026_xliff22_format: N XLIFF 2.2 delivery record(s) exist."`);
* no data migration, no table drop, no staging step.

## 9. Test recipe and results

All commands were executed in this repository, in this order, on the branch this document ships
with. Counts are the actual reported numbers.

```bash
# XLIFF 2.2 workflow (import → PGS/ITS/CT preservation → export → re-import → API)
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/integration/test_xliff22_workflow.py -o addopts="" -q
# → 35 passed, 1 warning

# XLIFF 2.2 adversarial / security / export-boundary tampering
# (includes the 28 fragment-identification cases of §1.6)
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/security/test_xliff22_import_security.py -o addopts="" -q
# → 108 passed, 1 warning

# The four XLIFF 2.x suites together (2.2 + 2.1 workflow/security)
# → 241 passed, 1 warning

# Whole backend suite, one tree (the PostgreSQL-16 directory included; the single skip is the
# pre-existing optional-extra Argos engine test, reported as a skip — never as a pass)
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests -o addopts="" -q
# → 1403 passed, 1 skipped

# PostgreSQL 16 directory + migration verifier
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest \
  backend/tests/postgres/test_postgresql16_security_and_migrations.py \
  -o addopts="" -q --junitxml=/tmp/pg16-migrations.xml
# → 20 passed
backend/.venv/bin/python scripts/verify_pg16_migrations.py /tmp/pg16-migrations.xml
# → PostgreSQL 16 suite: tests=20 failed=0 skipped=0
#   0020..0026 migration evidence: present, executed and passing

# SQLite forward + rollback + re-upgrade of the whole chain
./scripts/verify_migrations.sh
# → PASSED (head=0026_xliff22_format)

# Lint
backend/.venv/bin/ruff check backend/app/filters/xliff22/ backend/tests/fixtures/xliff22_factory.py \
  backend/tests/integration/test_xliff22_workflow.py \
  backend/tests/security/test_xliff22_import_security.py \
  backend/migrations/versions/0026_xliff22_format.py
# → All checks passed!

# Frontend
cd frontend && npx tsc --noEmit && npx vitest run && npx vite build
# → tsc: exit 0; vitest: 62 passed | 3 skipped (14 files passed | 1 skipped); vite: built
```

Continuous integration on the milestone commit: *Backend MT Gateway Suites & Full Suite
(incl. PostgreSQL 16.2)* **pass** (7m21s), *Frontend Typecheck, Tests & Production Build*
**pass** (1m15s), *IDML Filter Security, Round-Trip & Migration Chain* **pass** (56s), the two
isolated Docker runtime checks **pass**, Cloudflare Pages preview build **pass**. The Vercel commit
status reports `fail` pointing at Vercel's own project-collaboration troubleshooting page — an
integration/permission issue on the Vercel side, not a build result for this commit; no Vercel
configuration was changed by this work.

Non-regression is covered by the unchanged suites: XLIFF 1.2, SDLXLIFF, XLIFF 2.0, XLIFF 2.1,
TXLF, MXLIFF, MQXLIFF, IDML, YAML and the multi-format end-to-end lifecycle all still pass with
their assertions intact. The only 2.1 test edits were the three that asserted "a 2.2 document is
refused at detection": detection now legitimately routes it to the 2.2 profile, so those tests
assert the stronger, still-refusing behaviour of the 2.1 **parser**
(`XLIFF21_CORE_NAMESPACE_UNSUPPORTED`) plus the new routing. No assertion was weakened or deleted.

## 10. Known limitations

1. **Semantic PGS editing is per variant only** — variant-set remodelling, selector rewriting and
   cross-locale CLDR resolve are not implemented and not offered.
2. **`validation` rules are carriage only** — not evaluated against CAT segments.
3. **`matches`/`glossary`/`fs`/`resourcedata`/`sizerestriction`/`metadata` are not interpreted.**
4. **Change Tracking is not validated** (2.2 publishes no schema for it) — only preserved and
   reported.
5. **XSD-level (schema) validation is reproduced from normative prose**, because the OASIS
   schema files were not retrievable from this environment.
6. **Tier-1 structural preview only** — no visual/pixel rendering, no fabricated rendering.
7. **`subFlows` and `<skeleton>` reconstruction** remain uninterpreted, as in 2.0/2.1.

## 11. References

* OASIS, *XLIFF Version 2.2 Part 1: Core*, Committee Specification 01, 13 March 2025 —
  `https://docs.oasis-open.org/xliff/xliff-core/v2.2/cs01/xliff-core-v2.2-part1.html`
  (declared namespaces; §3.2.2 root/file/group/unit content models; §3.2.3 inline; §3.3.1.42
  `version`; §3.3.1.43 `srcLang`; §3.3.1.44 `trgLang`).
* OASIS, *XLIFF Version 2.2 Part 2: Extended*, Committee Specification 01, 13 March 2025 —
  `https://docs.oasis-open.org/xliff/xliff-core/v2.2/cs01/xliff-extended-v2.2-part2.html`
  (§1.1 changes and backward compatibility; §2 fragment identification; §4.7 validation module;
  §4.8 ITS module; §4.9 Plural/Gender/Select; Appendix C grammar; Appendix D change summary).
* OASIS, XLIFF 2.2 schema index, 13 March 2025 —
  `https://docs.oasis-open.org/xliff/xliff-core/v2.2/cs01/schemas/`.
* [docs/xliff21-interchange-workflow.md](xliff21-interchange-workflow.md) — the 2.1 predecessor,
  whose engine contract this profile reuses.
* [docs/xliff2-interchange-workflow.md](xliff2-interchange-workflow.md) — the shared 2.x engine.
