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
| **L3 — Security & Adversarial Tests** | `backend/tests/security/test_archive_and_xml_security.py` | Corrupt/truncated files, fake `.docx` (text/EXE renamed to `.docx`), legacy `.doc` (OLE2), macro `.docm`, path traversal (`../../etc/passwd`), symlink ZIP entries, ZIP bomb (high compression ratio / excessive expanded size / excessive entry count), XML External Entity (`<!ENTITY xxe SYSTEM "file:///etc/passwd">`), XML billion-laughs entity expansion, and failed-job state rollback checks. |
| **L4 — Concurrency & Idempotency Tests** | `backend/tests/concurrency/test_optimistic_concurrency.py` | Concurrent stale client edits (`based_on_revision_no` mismatch → HTTP `409 Conflict` with 3-way payload, zero silent overwrite), network retry idempotency (`idempotency_key` replay returns exact same revision without duplicate rows), soft segment lease acquisition & expiry. |
| **L5 — DOCX Gold Corpus Fidelity Tests** | `backend/tests/fidelity/test_docx_roundtrip_corpus.py` | Deterministic gold corpus of 10 representative & edge-case `.docx` files: (1) plain paragraphs & headings, (2) mixed multi-run formatting (`bold`, `italic`, `underline`, `color`, `superscript`), (3) hyperlinks (`r:id` preserved), (4) tables, nested tables & merged cells, (5) numbered & bulleted lists, (6) headers & footers with protected `PAGE`/`NUMPAGES` fields, (7) footnotes & endnotes, (8) comments & bookmarks, (9) inline images (`word/media/logo.png` byte-identical) & text boxes & embedded-chart warning, (10) multilingual Unicode, CJK & RTL Dari/Pashto (`fa-AF`, `ps-AF`) with placeholders `{amount}` and reordered tags. Tests both **no-op round trip** and **translated + tag-reordered round trip**, opened and verified in `python-docx`. |
| **L6 — Performance & Scale Tests** | `backend/tests/performance/test_large_project_scale.py` | Realistic 1,200+ segment multi-section DOCX ingestion timing, paginated segment retrieval latency, indexed FTS5/trigram TM lookup latency over 2,000+ TM entries, and full DOCX reconstruction timing. |
| **L7 — Full-Stack End-to-End Tests (Backend + Restart + UI)** | `backend/tests/e2e/test_full_cat_lifecycle.py` & `frontend/src/__tests__/workspace.e2e.test.tsx` | Complete user journey: create project → upload real `.docx` → inspect segments & tags → edit via keyboard & tag chips → save & confirm → verify TM auto-population & suggestion on later segment → trigger & resolve QA error + audited warning override → simulate backend restart & reopen project → resolve `409` concurrent conflict → export `.docx` → open exported `.docx` in `python-docx` and verify all translated segments and formatting! |

---

## 3. Environment Testing Disclosures (`Directive §4`, `§12`)

- **Executed in this Sandbox:** Python `pytest` suites (L1–L7), Alembic database migrations against real SQLite WAL databases, TypeScript `tsc --noEmit` strict type checks, Vite production bundle build, Vitest + React Testing Library full-stack interactive tests running over real TCP HTTP against a live Uvicorn backend server, and independent `python-docx` + `lxml` OOXML verification of exported deliverables.
- **Not Executed in this Sandbox (Explicitly Reported):**
  - Opening exported `.docx` files inside Microsoft Word desktop (Windows/macOS proprietary binary unavailable on Linux) or LibreOffice `soffice` (not installed in container; apt outbound blocked). Mitigated via strict OPC/XML/relationship validation + independent `python-docx` reader verification.
  - Native Chromium pixel rasterization via Playwright (no Chromium binary pre-installed in container; CDN outbound blocked). Mitigated via unmocked Vitest + Testing Library + `jsdom` interactive tests hitting a live FastAPI server, plus live preview server verification (`start_process`). A ready-to-run Playwright specification (`frontend/e2e/cat-workflow.spec.ts`) is also included and clearly marked as unexecuted in this container.
  - PostgreSQL server daemon execution (no `postgres` binary in container). SQLAlchemy 2.0 + Alembic migrations avoid SQLite-only column types on shared tables and isolate SQLite FTS5 vs PostgreSQL `pg_trgm` behind dialect inspection in the migration and TM repository; PostgreSQL live verification is documented as a required Stage H pre-integration check.

---

## 4. Commands to Run All Tests

```bash
# 1. Backend database migrations + complete pytest suite (unit, integration, security, concurrency, fidelity, performance, e2e)
cd backend && ./.venv/bin/alembic upgrade head && ./.venv/bin/pytest -v

# 2. Frontend strict TypeScript check + production build + Vitest UI & live-backend E2E tests
cd frontend && npm run typecheck && npm run build && npm test
```
