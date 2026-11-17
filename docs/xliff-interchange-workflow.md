# XLIFF 1.2 Bidirectional Interchange — Post-v1 Format Track

Production-quality **OASIS XLIFF 1.2** import completing the platform's existing
XLIFF 1.2 export: upload `.xlf`/`.xliff` from any CAT tool → edit in VeritasCAT →
export a validated bilingual file back. This closes the loop named in
`docs/requirements.md` (previously *"Export Supported"* only) and the interoperability
goal of **Report §16** (*"Build … XLIFF/TMX interoperability first"*, §16.1–16.2).

**Why this release (candidate ranking):** XLIFF import ranked first across every
criterion — strongest report evidence (§16 core standard, §11.5 format table, §2599
realistic list, §16.2 explicit import rules), highest professional CAT relevance
(SDLXLIFF/MXLIFF/MQXLIFF/TXLF all derive from XLIFF 1.2 but each has its own dialect filter), high enterprise exchange
demand, direct reuse of the existing export/tag/segment/QA/MT architecture, and
excellent testability via self round-trip. Alternatives ranked below it: YAML i18n
(§11.5/§2599, moderate demand, low complexity — next candidate), SRT/VTT subtitles
(§11.5/§790, dedicated-tool market), PO/RESX (§11.5/§2599), RTF (competitor format
lists only; absent from the report's realism list; control-word edge cases).

---

## 1. Architecture

```
Upload (.xlf/.xliff)
  → detector (backend/app/filters/detector.py)
      UTF-8 + hardened XML (XXE/DTD/entity/depth/size) + root='xliff' + version='1.2'
      (Report §16.2 rule 1: dialect detection, not just extension)
  → parser (backend/app/filters/xliff/parser.py)
      <file> keys (original/id, de-duplicated) → <trans-unit> keys (file#index:id)
      one CAT node + ONE segment per unit (units arrive pre-segmented; SRX re-split
      is skipped so interchange identity stays exact)
      inline codes → platform tags; translate="no" → protected inventory nodes
      <target> carry-over → revision 1 origin='import' (strict policy, see §2)
  → existing CAT pipeline (editor, QA, TM, terminology, MT, revisions)
  → exporter (backend/app/filters/xliff/exporter.py) — SKELETON model
      only <target> elements whose content must change are rewritten in place;
      notes, alt-trans, unknown attributes/elements, sources and protected units
      are preserved by never touching them (Report §16.2 rule 2)
```

Key invariants:

- **Zero-change export = source bytes, byte-for-byte** (no unit needs a different
  target than the file already carries), SHA-256 verified.
- **Translated export** rewrites only affected `<target>` elements (content, `state`,
  `approved` derived from segment workflow state); post-export validation re-parses,
  re-counts units/protected units, and compares every rewritten target.
- **Deterministic**: exporting the same document twice yields identical bytes.
- **Stable identity**: `natural_key = sha256(file#tu-index:id | …)` shared by import
  and export; re-ingesting identical bytes yields identical keys; re-importing our own
  export carries targets by exact structural match.
- **RTL**: Dari (`fa-AF`), Pashto (`ps-AF`), Arabic (`ar`) round-trip through the
  shared Unicode-safe pipeline with zero string reversal.

## 2. Target carry-over policy (origin=`import`)

| Condition | Behaviour |
| --- | --- |
| File `target-language` == project target (canonical BCP-47) and target is structurally valid (AST + `validate_target_tags` against source) with identical protected-placeholder texts | Imported as revision 1, `origin='import'`, status from XLIFF `state` (`new→untranslated`, `needs-translation→draft`, `translated→translated`, `signed-off/final→confirmed`) |
| File `target-language` missing/mismatched | **Not imported**; warning `xliff.target_language_mismatch_ignored`; foreign target left untouched in the source file |
| Target drops/alters inline tags or protected placeholders | **Not imported**; warning `xliff.target_rejected_structural`; source file untouched |
| Target passes structural import but fails terminology/number QA | Imported; ingest QA evaluates it with the same engine as human saves (findings + `has_blocking_qa` persisted; export gate applies) |

Prior-version leverage carry-over (same logical filename) still wins over file targets.

## 3. Supported / unsupported inline codes (Report §16.1)

**Supported:** `<g>` (container pair), `<bpt>/<ept>`, `<bx>/<ex>`, `<it>/<et>`
(delimiters — their inner code representation is markup metadata, document text flows
between them), `<ph>` (placeholder, inner text = protected text), `<x/>` (standalone),
`<mrk>` (transparent unwrap + capability warning).

**Fail-closed:** any other inline element → `XLIFF_UNSUPPORTED_INLINE` (HTTP 400) with
the element name and supported list — unknown vendor markup is never silently dropped.
Unbalanced/mismatched codes and missing `<source>` → `XML_MALFORMED`.
XLIFF 1.x other than 1.2, SDLXLIFF / MXLIFF vendor dialects → `UNSUPPORTED_FORMAT_V1`
(§16.2 rule 1). **XLIFF 2.0 is not routed here**: it has its own validated-root filter
(`backend/app/filters/xliff2/`, `docs/xliff2-interchange-workflow.md`), and a 1.2-namespaced
document that declares `version="2.0"` stays rejected instead of being guessed.

**Metadata:** `<note>` preserved untouched; other unknown trans-unit children
(e.g. `<alt-trans>`) preserved by the skeleton exporter and reported once per file
via `xliff.ignored_unit_metadata`.

## 4. Security boundaries

- UTF-8 + `safe_xml_fromstring` (XXE, DTD/ENTITY, size, depth) before any extraction —
  `DOCTYPE` payloads fail closed with `XML_ENTITY_OR_DTD_DISALLOWED`.
- Root/version gate rejects disguised or unsupported documents with actionable hints.
- **Namespace fidelity:** the exact OASIS XLIFF 1.2 namespace
  (`urn:oasis:names:tc:xliff:document:1.2`) is **required** on the root and on all
  structural (`file`, `body`, `trans-unit`, `source`, `target`, `note`) and inline
  (`g`, `ph`, `x`, `bpt`…) elements — prefix-agnostic (`x:xliff` with the correct URI
  is accepted; a bare `<xliff version="1.2">` without the namespace, a foreign
  namespace, an `xmlns=""` reset, or mixed-namespace inline markup fail closed with
  `XLIFF_NAMESPACE_MISMATCH` and structured diagnostics). All elements generated by
  the native and skeleton exporters are created with namespace-qualified QNames, so
  rewritten targets and inline codes remain inside the XLIFF namespace (including
  prefix-variant source documents).
- Unknown/unbalanced inline content and missing sources fail closed at
  `INTERCHANGE_PARSE` with structured diagnostics.
- No new dependencies, no network calls; fixtures are synthetic (zero customer data).

## 5. Testing & evidence

```bash
# XLIFF suites (18 tests: 12 security + 6 workflow)
cd backend && ./.venv/bin/pytest \
  tests/security/test_xliff_import_security.py \
  tests/integration/test_xliff_interchange_workflow.py -v

# Full backend (incl. embedded PostgreSQL 16.2)
cd backend && ./.venv/bin/pytest -q
./scripts/verify_migrations.sh                    # 0017 head (unchanged — no new migration)
./scripts/verify_ocr_docker.sh --check-static
./scripts/verify_sidecar_docker.sh --check-static
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run build
```

CI: runs in the existing Phase 5 backend/frontend workflow plus the IDML/format
workflow (capability-parity spot check). Coverage: detection & inventory, identity
determinism (DB == fresh parse), inline-code round-trip, carry-over origin/status,
protected-unit survival through translated export, zero-change byte-identity +
determinism, translated export re-import, RTL Dari/Pashto/Arabic, target policies
(language mismatch / structural rejection / QA-gated numeric drift), capability
warnings, MT + assistance integration, delivery `xliff12` + job `export_xliff`,
and the full adversarial matrix (§4).

## 6. Migration

**None required.** XLIFF upload uses `job_type='ingest'`; native export reuses the
existing `export_xliff` job type and `export_format='xliff12'` delivery constraint
(`export_document_native` maps `xliff12 → export_xliff`). Migration `0017` remains
head; the full chain is re-verified as regression.

## 7. Preview capability

Tier-1 **Verified XLIFF Bilingual Preview** (sources/targets/states/inline codes).
Tier-2 visual rendering is explicitly `unsupported` on both backend and sidecar
capability matrices (parity contract preserved) — XLIFF has no page layout to render,
and none is fabricated.

## 8. Known limitations / deferred

- Vendor dialects (SDLXLIFF, MXLIFF, MQXLIFF, TXLF, Across XLIFF) and XLIFF 2.1/2.2 are
  **not accepted** by *this* filter — fail closed with a re-export hint (Report §16.2
  defers dialect breadth); core OASIS 1.2 only. SDLXLIFF, memoQ MQXLIFF
  (`docs/mqxliff-memoq-workflow.md`), Phrase/Memsource MXLIFF
  (`docs/mxliff-phrase-workflow.md`), Wordfast TXLF
  (`docs/txlf-wordfast-workflow.md`) and OASIS XLIFF **2.0**
  (`docs/xliff2-interchange-workflow.md`) each have their own filter; none of them shares
  parsing or export code with this one.
- One segment per trans-unit (no SRX re-splitting) — deliberate for interchange
  identity; very long units remain single segments.
- `alt-trans` alternatives and unknown trans-unit metadata are preserved in the file
  but not modeled in the editor (reported via `xliff.ignored_unit_metadata`).
- `<mrk>` segmentation markers are unwrapped (reported); vendor segmentation is not
  reproduced on export — the platform SRX profile governs segment structure.
- Placeholder-content mismatches reject target carry-over rather than normalizing
  (fail-closed; foreign target stays untouched in the source file).
- No schema-validation against the OASIS DTD/XSD (DTDs are rejected as unsafe XML by
  design); validation is structural + round-trip based.
