# YAML Localization Workflow — Vue i18n & Ruby on Rails (Post-v1 Format Track)

Production-quality YAML localization interchange: upload `.yml`/`.yaml` locale
dictionaries, translate in the CAT workspace, and export reconstructed YAML with the
original localization structure intact. This is the next post-v1 format milestone
after XLIFF 1.2 (PR #37), selected from **Report §2599** (*"JSON/YAML … are
realistic"*) and **§11.5** (YAML format row: *"Use a round-trip parser such as
ruamel.yaml where comments matter"*), reusing the proven JSON filter architecture.

---

## 1. Architecture

```
Upload (.yml/.yaml)
  → detector (backend/app/filters/detector.py)
      UTF-8 validation + hardened load (syntax, duplicate keys, alias cap,
      tag whitelist, depth/node limits, mapping root) — fail closed with YAML_* codes
  → parser (backend/app/filters/yaml_filter/parser.py)
      profile detection (rails | vue) + known non-localization signature rejection
      one CAT node per translatable string leaf; identity = /{locale}/key.path
      shared placeholder machinery + ICU balanced-brace protection
      JSON-filter inline-tag converter reused for HTML/React-style markup
  → existing CAT pipeline (editor, QA, TM, terminology, MT, revisions)
  → exporter (backend/app/filters/yaml_filter/exporter.py) — round-trip skeleton
      zero-change export = original bytes (byte-for-byte, comments included)
      translated export mutates ONLY targeted leaf strings in the ruamel
      round-trip tree; comments, key order, anchors/aliases, arrays, non-string
      values and locale roots are preserved; post-export skeleton validation
```

Key invariants:

- **Source immutability**: zero-change export returns the original bytes (SHA-256
  verified); the source file is never rewritten.
- **Deterministic identity**: `natural_key = sha256(part | /{locale}/path | ordinal |
  profile)` — locale + key path; stable across re-ingests with the same logical
  filename (version carry-over keys on it, platform convention shared with JSON/MD).
- **Deterministic export**: same document exported twice → identical bytes.
- **RTL**: Dari (`fa-AF`), Pashto (`ps-AF`), Arabic (`ar`) through the shared
  Unicode-safe SRX segmenter, zero string reversal.
- **No silent loss**: untranslated keys keep their original values; arrays, non-string
  scalars (numbers/bools/null) and empty strings are preserved and counted; unknown
  structures fail closed or are explicitly warned.

## 2. Supported profiles & compatibility boundaries

### Rails (locale-rooted)
- Every top-level key is a registered locale tag (`en:`, `fa:`, `pt-BR:`, `zh-Hans-CN:`,
  plus Dari/Pashto extras `prs`/`fas`/`pus`/`arb`/`ckb`) whose value is a mapping.
- Multiple roots supported: the root matching the project source language is
  extracted; other roots are preserved untouched with `yaml.other_locale_roots_ignored`.
  A single mismatched root is extracted with `yaml.source_locale_mismatch`.
- Nested keys, plural categories (`zero/one/two/few/many/other`) as ordinary leaves —
  keys are never translated, values are extracted with full key path context.
- Mixed locale-rooted + dictionary top-level keys → `YAML_UNSUPPORTED_PROFILE`
  (`ambiguous_locale_roots`, offending keys listed).

### Vue i18n (root dictionary)
- No locale roots: the whole document is the locale dictionary; segment identity
  assumes the project source locale (`yaml.source_locale_assumed` warning).
- Nested string keys, interpolation `{name}`/`{count}`, pipe pluralization
  (`no | one | {count}` as one leaf), inline HTML/React tags via the shared JSON
  converter.

### Translation integrity
- `{var}`, `{{key}}`, `%{name}` (Rails), `%s`/`%d`/`%1$s`, `$t(key)` protected via
  the shared placeholder machinery (the `%{...}` grammar was added to
  `UNIVERSAL_PLACEHOLDER_RE` for Rails interpolation).
- ICU messages (`{count, plural, ...}` / `{name, select, ...}`) protected as a
  **single balanced-brace unit** (nested arms included) — never partially translated;
  malformed/unbalanced ICU → `YAML_UNSUPPORTED_STRUCTURE` (`invalid_icu_message`).
- Inline HTML/React tags reuse `convert_json_string_to_tagged` (JSON filter).
- QA integration: missing/altered placeholders surface as blocking
  `placeholder.mismatch` findings and gate export (`EXPORT_BLOCKED_BY_QA`).

### Intentional limitations
- Bare 3-letter ISO-639-3 locale roots without a region subtag (e.g. `hsb:`) are
  treated as Vue dictionary keys, not Rails roots (use ISO 639-1 / region forms).
- Arrays are preserved but **not** extracted (`yaml.array_values_not_translated`).
- Merge keys (`<<: *anchor`) are supported via ruamel round-trip expansion; anchor
  targets become readable leaves.
- No language detection: Vue dictionaries are assumed to be in the project source
  locale (a mismatched Rails root warns; it is not auto-detected).
- Generic non-localization YAML is rejected only for the well-known signatures
  (Kubernetes, Docker Compose, GitHub Actions); other config files may ingest as
  Vue-style dictionaries — upload localization files only.

## 3. Security (untrusted YAML)

| Threat | Control |
| --- | --- |
| Arbitrary object construction (`!!python/...`) | ruamel round-trip loader never constructs Python objects; tag whitelist rejects explicit custom tags → `YAML_UNSUPPORTED_TAG` with key path |
| Duplicate keys (silent data loss) | `allow_duplicate_keys=False` → `YAML_DUPLICATE_KEY` with line number |
| Alias/anchor expansion bombs | Event-level alias-token cap (`max_yaml_aliases`, default 1000) **before** composition + memoized tree walk (shared/cyclic references walked once) + ruamel's shared-reference resolution (verified against a nested-doubling bomb — no exponential materialization) |
| Depth / node bombs | `max_yaml_depth` (64) and `max_yaml_nodes` (100 000) → `YAML_LIMIT_EXCEEDED` with reason + key path |
| Non-string keys, non-mapping root, empty docs | `YAML_UNSUPPORTED_STRUCTURE` with structured diagnostics |
| Mis-uploaded config files | Kubernetes / Docker Compose / GitHub Actions signatures → `UNSUPPORTED_FORMAT_V1` with the reason |
| Size | Existing upload cap (25 MiB) + UTF-8 validation before parsing |

No weakening of existing upload/archive protections; no new network calls; fixtures
are synthetic (zero customer data).

## 4. Testing & evidence

```bash
# YAML suites (22 tests: 16 security + 6 workflow)
cd backend && ./.venv/bin/pytest \
  tests/security/test_yaml_import_security.py \
  tests/integration/test_yaml_localization_workflow.py -v

# Full backend (incl. embedded PostgreSQL 16.2)
cd backend && ./.venv/bin/pytest -q
./scripts/verify_migrations.sh                    # 0018 head
./scripts/verify_ocr_docker.sh --check-static
./scripts/verify_sidecar_docker.sh --check-static
npm --prefix frontend run typecheck
npm --prefix frontend test -- --run
npm --prefix frontend run build
```

Coverage: Vue nested dictionaries; Rails locale-rooted plurals/interpolation; multi-root
selection + mismatch warnings; empty/non-string/array handling; `{name}`/`%{name}`/ICU
protection; Pashto/Dari/Arabic/mixed RTL; deterministic identity (DB == fresh parse);
byte-identical no-op export (comments + BOM/CRLF preserved); translated round-trip with
skeleton verification, determinism and re-import; QA placeholder gate; MT gateway smoke;
delivery `yaml` + job `export_document` persistence; and the full adversarial matrix
(malformed, duplicates, custom tags, non-string keys, list root, alias/depth/node bombs,
k8s/compose/workflow signatures, ambiguous profiles, unbalanced ICU, empty documents).

## 5. Migration

`0018_yaml_format` extends `export_deliveries.ck_deliveries_format` with `'yaml'`
(fail-closed downgrade while YAML deliveries exist). YAML native export reuses the
existing `export_document` job type — `processing_jobs.ck_jobs_type` unchanged.
Model `__table_args__` updated to match (test schemas are created from models).

## 6. Preview capability

Tier-1 **Verified YAML Localization Preview** (key paths, pluralization leaves,
protected placeholders). Tier-2 visual rendering is explicitly `unsupported` on both
backend and sidecar matrices (parity preserved) — localization dictionaries have no
page layout and none is fabricated.

## 7. CI

Runs on every PR to `main` through the existing Phase 5 backend/full-suite + frontend
workflow (YAML suites are part of the full backend run) and the IDML/format workflow
(Phase 3 capability-parity spot check + migration chain verification).
