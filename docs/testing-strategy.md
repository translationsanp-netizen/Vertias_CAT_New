# Layered Testing & Evidence Strategy (`Directive §12`)

## 1. Governing Testing Principles

1. **Evidence Separation (`Directive §4`, `§12`):** Type-checking, production bundling, unit tests, persistence/migration tests, security boundary tests, round-trip document fidelity tests, and full-stack UI-to-DB workflow tests prove distinct properties and are executed and reported separately.
2. **Zero Mocked End-to-End Claims (`Directive §12`):** Full-stack end-to-end tests execute against a **real running FastAPI application, real Alembic-migrated on-disk SQLite WAL database, real filesystem artifact store, and real binary `.docx` / `.tmx` / `.tbx` files**. Frontend E2E workflow tests in Vitest mount the real React `<App />` workspace and communicate over real TCP HTTP (`fetch`) to a live Uvicorn backend instance—never mocked API responses.
3. **Independent Oracle Verification (`Report §22.2`):** Because our CAT DOCX filter uses direct `zipfile` + `lxml` OOXML manipulation, round-trip fidelity tests verify exported `.docx` files using **three independent checks**:
   - Our multi-layer OPC/XML/relationship/untouched-byte validator (`validator.py`).
   - An independent third-party OOXML library (`python-docx`) opening the reconstructed `.docx` and inspecting paragraphs, runs, bold/italic/underline/color/superscript attributes, tables, headers, footers, and hyperlinks.
   - Structural XML tree assertions (`lxml`) verifying bookmarks, comment ranges, footnote IDs, protected `<w:instrText>` fields, and `w:bidi` RTL flags.

---

## 2. Test Layers & Suites

| Layer | Suite Path | What It Verifies |
|---|---|---|
| **L1 — Unit Tests** | `backend/tests/unit/test_identifiers_and_segmentation.py` | Deterministic `natural_key` stability, BCP 47 locale fallback, SRX sentence segmentation across English abbreviations (`Dr.`, `e.g.`, `U.S.A.`), decimals (`3.14`, `1,250.00`), placeholders (`{amount}`, `%s`), CJK (`。`, `？`), and Pashto/Dari/Arabic (`۔`, `؟`, `؛`). |
| **L1 — Unit Tests** | `backend/tests/unit/test_tags_and_qa.py` | Inline tag parser/serializer (`<g1>`, `<x1/>`, `<ph1/>`), nesting validation (`<g1><g2></g1></g2>` caught), missing/extra/duplicate tag detection, placeholder verification, illegal XML char check, number mismatch, whitespace/punctuation rules, consistency checks. |
| **L1 — Unit Tests** | `backend/tests/unit/test_tm_and_terminology.py` | Normalisation pipeline (preserving raw display text), `100%` exact hash, `101%` context hash, exact-with-tag-mismatch downgrade, token-Levenshtein + number penalty scoring & explanations, Pashto/Dari/Persian character normalization (`ك→ک`, `ي→ی`, ZWNJ), longest-match term recognition, forbidden-term QA rule. |
| **L2 — Migration & Persistence Integration** | `backend/tests/integration/test_migrations_and_constraints.py` | Fresh Alembic `upgrade head` execution, pre-existing state migration, SQL-level foreign key enforcement, unique constraint enforcement (`(document_id, natural_key)`, `(segment_id, revision_no)`, `(segment_id, idempotency_key)`), artifact SHA-256 tamper detection, backup & restore round trip. |
| **L2 — Pipeline & Interchange Integration** | `backend/tests/integration/test_tm_tmx_tbx_workflow.py` | TMX 1.4b import/export including duplicate & conflicting translation governance reports; TBX & CSV glossary import/export; XLIFF 1.2 bilingual export verification; document re-upload version alignment & translation carry-over. |
| **L3 — Security & Adversarial Tests** | `backend/tests/security/test_archive_and_xml_security.py` & `backend/tests/security/test_multiformat_security_boundaries.py` | Corrupt/truncated files, fake OOXML/text binaries, cross-OOXML extension spoofing (`.docx`↔`.xlsx`↔`.pptx`), legacy OLE2 (`.doc`/`.xls`/`.ppt`), macro packages (`.docm`/`.xlsm`/`.pptm` + injected `vbaProject.bin`), path traversal, symlinks, ZIP bombs, HTML/XML XXE & DTD entity expansion (including >64 KiB padded preambles), invalid UTF-8/UTF-16 streams, excessive XML/HTML/JSON nesting depth, and P0-A/P0-B auth/RBAC/session/MFA suites. |
| **L4 — Concurrency & Idempotency Tests** | `backend/tests/concurrency/test_optimistic_concurrency.py` | Concurrent stale client edits (`based_on_revision_no` mismatch → HTTP `409 Conflict` with 3-way payload, zero silent overwrite), network retry idempotency (`idempotency_key` replay returns exact same revision without duplicate rows), soft segment lease acquisition & expiry. |
| **L5 — Multi-Format Gold Corpus Fidelity Tests** | `backend/tests/fidelity/test_docx_roundtrip_corpus.py` & `backend/tests/fidelity/test_multiformat_roundtrip_corpus.py` | Deterministic zero-change byte-identity AND translated + tag-reordered Dari/Pashto (`fa-AF`, `ps-AF`) round-trip verification across all 7 native formats (`.docx` verified via `python-docx`, `.xlsx` de-aliased sharedStrings/formulas/rich-runs/comments/RTL verified via `openpyxl`, `.pptx` slides/tables/notes/media/RTL verified via `python-pptx`, `.html` full-doc + fragments + attributes + `<script>` protection, `.xml` mixed-content + ITS/Android rules, `.md` YAML frontmatter + GFM tables + fenced code blocks, and `.json` i18next/ARB/WebExtension + UTF-8 BOM). |
| **L6 — Performance & Scale Tests** | `backend/tests/performance/test_large_project_scale.py` | Realistic 1,200+ segment multi-section DOCX ingestion timing, paginated segment retrieval latency, indexed FTS5/trigram TM lookup latency over 2,000+ TM entries, and full DOCX reconstruction timing. |
| **L7 — Full-Stack End-to-End, Visual Sidecar, Tiered PDF/OCR & PostgreSQL 16 Tests** | `backend/tests/e2e/test_full_cat_lifecycle.py`, `backend/tests/e2e/test_multiformat_cat_lifecycle_e2e.py`, `backend/tests/integration/test_phase3_visual_rendering_sidecar.py`, `backend/tests/unit/test_ocr_worker_unit.py`, `backend/tests/integration/test_phase4_tiered_pdf_and_ocr.py`, `backend/tests/postgres/test_postgresql16_security_and_migrations.py`, `frontend/src/test/{live_e2e_ui,multiformat_workspace_ui,phase3_visual_preview_ui,phase4_pdf_extraction_ui}.test.tsx` | Complete multi-format user journeys across `.docx`, `.xlsx`, `.pptx`, `.html`, `.xml`, `.md`, `.json`, and `.pdf` (`pdf_translated_docx`), Phase 3 Tier-2 visual sidecar verification, Phase 4 Tier 1/2/3 PDF extraction + isolated OCR worker + RTL logical order + duplicate-layer suppression + adversarial PDF limits, live embedded PostgreSQL 16.2 `0001`–`0015` (`45` tables) migrations/constraints, and isolated Docker Tesseract 5 (`eng`/`fas`/`pus`/`ara`) CI verification (`scripts/verify_ocr_docker.sh`). |
| **L8 — Cross-Format Lifecycle & Export Language Integrity** | `backend/tests/integration/test_crossformat_lifecycle_shared_services.py`, `backend/tests/integration/test_crossformat_export_language_integrity.py` | 16 specialist families driven through the same services (detection, unique `natural_key` + `context_hash`, tier-1 preview honesty from the SHA-256-verified artifact, byte-identical zero-change export, deterministic translated export, re-import identity and per-family carry-over semantics, typed refusal of a garbage upload with no document created), the 25-format contract (media type / canonical extension / extension route / health entry / `ck_deliveries_format`), and the platform-wide bilingual target-language gate (XLIFF 1.2, XLIFF 2.0/2.1/2.2, SDLXLIFF, memoQXLIFF, gettext PO/POT; refusal before any byte is rewritten, positive controls, absent-declaration case, one code per family). |
| **L9 — Delivery Evidence & Handover Transparency** | `backend/tests/unit/test_delivery_evidence_projection.py`, `backend/tests/integration/test_phase14_delivery_evidence_and_handover.py`, `frontend/src/test/phase14_delivery_evidence_ui.test.tsx` | The sanitized evidence projection (all five outcomes reachable, absence never upgraded to `passed`, property-vs-outcome field semantics, allowlist/sanitizer exclusions, determinism, package checks), the complete delivery lifecycle across the three client surfaces (manifest 1.1 fetched from the endpoint *and* from inside the ZIP, `DELIVERY_SUMMARY.txt`, evidence API), schema-1.0 packages served verbatim while still gaining live evidence, displayed-evidence-equals-persisted-evidence field-by-field, tenant/project/role isolation (403/404 distinctions), read-only enforcement (`405` on writes, byte-identical repeated reads), and the client UI states (verified/advisory/failed/not applicable/not recorded, partial, empty, legacy, load failure, keyboard-operable disclosure). |

---

## 3. Environment Testing Disclosures (`Directive §4`, `§12`)

> **Status note (post-Phase 14):** the counts below are the historical Stage-G snapshot. Current evidence for the full suite, the 25-format matrix and the three fixes landed by the format-ecosystem consolidation milestone is in [`docs/format-ecosystem-consolidation-audit.md`](format-ecosystem-consolidation-audit.md) (full backend suite: 1653 passed, 1 skipped; migration head `0028_apple_localization_format`). Delivery-evidence coverage (L9, manifest schema 1.1) and its executed results are in [`docs/phase14-delivery-evidence-and-handover.md`](phase14-delivery-evidence-and-handover.md).

- **Executed in this Sandbox:** Python `pytest` suites (`183 passed` across unit, integration, security, concurrency, multi-format fidelity, performance, E2E, and live embedded PostgreSQL 16.2), Alembic migrations (`0001`–`0013` forward/downgrade/re-upgrade on both SQLite and PostgreSQL 16.2, plus fail-closed `0013` downgrade guard preserving post-v1 multi-format history), TypeScript `tsc --noEmit` strict type checks, Vite production bundle build, Vitest + React Testing Library (`55 passed` across `12` test files including unmocked HTTP E2E against a live Uvicorn server), and independent `python-docx`, `openpyxl`, and `python-pptx` reader verification of reconstructed Office deliverables.
- **Not Executed in this Sandbox (Explicitly Reported):**
  - Opening exported `.docx`/`.xlsx`/`.pptx` files inside Microsoft Word/Excel/PowerPoint desktop (Windows/macOS proprietary binaries unavailable on Linux) or LibreOffice `soffice` (not installed in container; apt outbound blocked). Mitigated via strict 7-layer OPC/XML/relationship validation + independent `python-docx`, `openpyxl`, and `python-pptx` verification oracles.
  - Native Chromium pixel rasterization via Playwright (no Chromium binary pre-installed in container; CDN outbound blocked). Mitigated via unmocked Vitest + Testing Library + `jsdom` interactive tests hitting a live FastAPI server.

---

## 4. Commands to Run All Tests

```bash
# 1. Verify reversible Alembic migrations (base -> 0013 -> base -> 0013)
./scripts/verify_migrations.sh

# 2. Verify live PostgreSQL 16 migrations, SQL constraints, RBAC, and multi-format pipeline
./scripts/verify_postgres16.sh

# 3. Execute full backend pytest suite (183 tests) + TypeScript check + live FastAPI/React Vitest suites (55 tests)
./scripts/run_all_tests.sh
```
