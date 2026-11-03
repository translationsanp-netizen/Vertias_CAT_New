# Release 2 (Increment 1) — Enterprise CAT Functionality & Workflow Expansion

## 1. Research Report Mapping vs. Release 1 Baseline

Prior to implementation, `docs/reference/VeritasCAT_CAT_Engineering_Research_Report.md` (§§1–33) was audited against the deployed Release 1 codebase (`72ccd82`).

| Evaluation Area | Already Implemented in Release 1 (`72ccd82`) | Gaps & Contract Defects Addressed in Release 2 Increment 1 |
| :--- | :--- | :--- |
| **A. Professional Translation Editor** (§§14–16, 20.2, 28.4) | Dense bilingual grid, RTL (`dir="rtl"`) Dari/Pashto support, atomic inline tag pills (`<g1>…</g1>`, `<ph1/>`), missing-tag insertion (`Ctrl+Shift+T`), keyboard confirmation/navigation (`Ctrl+Enter`, `Ctrl+S`, `Alt+Up/Down`, `Ctrl+1..5`), optimistic `based_on_revision_no` concurrency, segment leases, and threaded comments. | Fixed `ApiClientError` diagnostic payload extraction (`payload.diagnostics`); added interactive **3-Way Revision Conflict Resolution Modal** (`base` vs `server` vs `translator draft`), debounced **Background Draft Autosave** + `localStorage` **Local Draft Crash/Offline Recovery**, **AST Tag-Safe Find & Replace** (`Ctrl+H`), rapid navigation (`Ctrl+G`, `Ctrl+Alt+Down`, `F8`, `Ctrl+Shift+A`), and `origin`, `repetitions_only`, `has_comments`, and `any_issue` segment filters with accurate dual counters. |
| **B. Translation Memory** (§§10–13) | Normalized SHA-256 `100%` exact & `101%` context (`prev+next` hash) matching, trigram/token fuzzy candidate scoring, TMX 1.4b import/export with duplicate/conflict policies, and TM entry CRUD. | Fixed `client.ts` match-band normalization (`match_band`); added **Multi-TM Project Cascade** (`project_tm_bindings` with priority, read/write flags, and `0–30%` score penalties), **Word-Level Source Diff Visualization** (`SequenceMatcher` `delete`/`insert` spans), **Multi-TM Bidirectional Concordance** (`source` / `target` / `both` with target-locale Dari normalization), **Document TM Leverage Analysis**, and **Governed Batch Pre-Translation**. |
| **C. Terminology Management** (§§17–18) | Concept-oriented TB schema (`preferred` / `admitted` / `forbidden`), Dari/Arabic Alef/Yeh/diacritic/ZWNJ normalization, TBX & CSV import/export, and Termbase Studio CRUD. | Fixed `recognized_terms` vs `term_hits` API mismatch; added **Multi-Termbase Cascade** (`project_termbase_bindings`), **Exact Character-Span Recognition** (`spans: [[start, end]]`) with inline source highlighting & 1-click target insertion in `SegmentGrid`, rich concept metadata (`domain`, `definition`, `note`), and in-editor **Quick Add Term** (`Ctrl+Shift+A`). |
| **D. Quality Assurance** (§19) | Blocking inline-tag & placeholder validation, Eastern/Western Arabic numeral check, forbidden/preferred terminology check, document-wide repetition inconsistency check, and audited reviewer overrides. | Wired `Project.qa_settings_json` into `qa/engine.py` via `normalize_qa_profile` (`standard`, `strict`, `rapid`, `custom`) with per-rule severity governance (`error` / `warning` / `off`) while keeping XML/tag/placeholder checks unconditionally blocking; added 5 `Report §19.1` rules (`url_email.mismatch`, `text.repeated_word`, `punctuation.unbalanced_brackets`, `whitespace.trailing_mismatch`, `length.expansion_exceeded`). |
| **E. Project & Workflow Management** (§§20–21) | Multi-stage document workflow (`in_translation` → `in_review` → `approved`), translator/reviewer assignments, deadlines, DOCX re-upload version lineage, and audit ledger. | Added **Document Word-Count Leverage Matrix** (`101% Context`, `100% Exact`, `Internal Repetitions`, `95–99%`, `85–94%`, `75–84%`, `No Match`, weighted effort words) and **Batch Pre-Translation** directly in both Project Workspace and CAT Editor. |
| **F. Document Engineering** (§§5–9, 22–24) | High-fidelity OOXML `.docx` parser/reconstructor/validator preserving paragraphs, tables, merged cells, headers, footers, footnotes, endnotes, comments, hyperlinks, inline run properties, and RTL `w:bidi` / `w:rtl` emission. | Preserved 100% of existing OOXML reconstruction fidelity; ensured batch pre-translation and AST Find & Replace strictly validate canonical inline tags before persisting target text. |
| **G. Professional Administration** (§§25–28) | Hardened `Bearer` session authentication, RBAC (`admin`, `pm`, `reviewer`, `translator`), user provisioning, audit trail, backup/restore, and R2 artifact diagnostics. | Added PM/Admin **Multi-TM & Multi-Termbase Cascade Governance** and **Project QA Profile Configuration** with one-click project-wide QA re-evaluation, protected by strict authentication and organisation-boundary isolation. |

---

## 2. Database Migration (`0005_release2_resource_bindings`)

Migration `backend/migrations/versions/0005_release2_resource_bindings.py` introduces two relational cascade tables compatible with both **Neon PostgreSQL** (including offline `alembic upgrade head --sql` DDL generation) and **SQLite**:

- **`project_tm_bindings`**: `(id, project_id, tm_id, priority, is_writable, penalty, created_at)`
  - `UNIQUE (project_id, tm_id)`
  - `CHECK (priority >= 1)`
  - `CHECK (penalty >= 0 AND penalty <= 30)`
  - Composite index `ix_proj_tm_bindings_project_prio (project_id, priority)`
- **`project_termbase_bindings`**: `(id, project_id, termbase_id, priority, created_at)`
  - `UNIQUE (project_id, termbase_id)`
  - `CHECK (priority >= 1)`
  - Composite index `ix_proj_tb_bindings_project_prio (project_id, priority)`

Existing `projects.primary_tm_id` and `projects.primary_termbase_id` columns are retained for backward compatibility and automatically backfilled as `priority = 1` rows during upgrade.

---

## 3. New & Upgraded Authenticated API Endpoints

All endpoints require an authenticated `Bearer` session (`401` when unauthenticated) and enforce strict `organisation_id` tenant isolation (`403`/`404` across organisations):

- `GET /api/v1/projects/{project_id}/resources` — Retrieve ordered TM and Termbase cascade bindings with entry/concept counts.
- `PUT /api/v1/projects/{project_id}/resources` (`admin`, `pm`) — Configure ordered multi-TM bindings (`priority`, `is_writable`, `penalty`) and multi-Termbase bindings, synchronizing `primary_tm_id` / `primary_termbase_id`.
- `POST /api/v1/projects/{project_id}/quick-term` — Add a bilingual glossary concept (`preferred` / `admitted` / `forbidden`, `domain`, `definition`, `note`) directly from the CAT Editor into the project's primary/bound termbase.
- `GET /api/v1/projects/{project_id}/concordance?q=...&side=source|target|both` — Bidirectional normalized concordance search across all bound project TMs.
- `GET /api/v1/documents/{document_id}/analysis` — Compute segment and word-count scoping across standard industry leverage bands (`101%`, `100%`, `Repetitions`, `95–99%`, `85–94%`, `75–84%`, `No Match`) and weighted effort words.
- `POST /api/v1/documents/{document_id}/pretranslate` — Batch pre-translate untranslated (and optionally draft) segments from the Project TM cascade (`origin='tm'`), enforcing AST inline-tag validation and QA gates before auto-confirming `100%`/`101%` matches.
- `POST /api/v1/documents/{document_id}/replace` — Preview or execute AST text-node-only Find & Replace across document segments without mutating `<gN>` / `<phN/>` inline tag markers.
- `PATCH /api/v1/projects/{project_id}` — Extended with `qa_settings` (`standard` / `strict` / `rapid` / `custom` presets, per-rule severity overrides, and `max_length_expansion_pct`).
- `GET /api/v1/documents/{document_id}/segments` — Extended with `origin`, `repetitions_only`, `has_comments`, and `qa=any_issue` filters plus `repetition_count` and `last_origin` metadata.

---

## 4. Cloud Architecture Compatibility

Release 2 Increment 1 introduces **zero** new external services, queues, caches, or paid dependencies, running natively on the verified staging architecture (**Cloudflare Pages**, **Render**, **Neon PostgreSQL**, and **Cloudflare R2**). On container startup, `scripts/render_start.sh` automatically applies Alembic migration `0005_release2_resource_bindings` prior to launching Uvicorn.
