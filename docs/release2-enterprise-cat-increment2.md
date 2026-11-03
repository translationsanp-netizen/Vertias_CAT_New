# Release 2 — Increment 2: Professional Review, AST Tracked Changes & Revision Management

**Grounded Engineering Reference:** `docs/reference/VeritasCAT_CAT_Engineering_Research_Report.md` (§§7–9 Inline Tag AST & OOXML Fidelity, §§18–20 Revision Lineage & Optimistic Concurrency, §§22–26 Review Workflow, Tracked Changes, QA Gates & Approval Governance).

---

## 1. Architectural Invariants

1. **Persistent Backend Tracked Changes (`segment_tracked_changes`):**
   - Tracked changes are stored as first-class relational records in PostgreSQL/SQLite (Alembic migration `0006_review_tracked_changes_and_governance`), linked to `segments`, `document_models`, proposing/deciding `users`, and exact `based_on_revision_no` / `proposed_revision_no` / `decided_revision_no` pointers.
   - Every proposed change records `change_type` (`insert`, `delete`, `replace`), canonical tagged fragments (`before_fragment`, `after_fragment`), plain-text previews (`before_plain`, `after_plain`), AST token coordinates (`token_start`, `token_end`), and decision lifecycle (`pending`, `accepted`, `rejected`).
   - While a segment holds unresolved `pending` tracked changes, writable Translation Memory auto-indexing is paused so unapproved redlines never pollute production TMs; once all pending changes on a confirmed/reviewed segment are resolved, writable TMs update automatically.

2. **Canonical Tag-AST Change Tracking & Diffing (`backend/app/domain/tracked_changes.py`):**
   - Structured content is **never** flattened to plain text for diffing, redline generation, or change acceptance/rejection.
   - `_build_balanced_opcodes` expands and coalesces `SequenceMatcher` token hunks until every non-`equal` hunk is AST-balanced across paired `<gN>...</gN>`, standalone `<xN/>`, and placeholder `<phN/>` tags, and no tag code is split across independent tracked changes.
   - Accepting or rejecting **any** individual change or **all** changes in a segment (`apply_change_decision_to_text`, `apply_all_pending_decisions_to_text`) is mathematically guaranteed to parse cleanly via `parse_tagged_text_to_ast` and pass `validate_target_tags_against_source`.
   - `remap_pending_changes_across_edit` shifts untouched `pending` token spans across subsequent translator/reviewer edits (including tag-safe Document Find & Replace) and supersedes overwritten spans cleanly.

3. **Non-Destructive Revision Comparison & Audited Restoration (`backend/app/services/review_service.py`):**
   - Segment-level (`GET /api/v1/segments/{id}/revisions/compare`) and document-level (`GET /api/v1/documents/{id}/revisions/compare`) comparisons produce AST-preserving insertion/deletion/replacement hunks.
   - Restoring any earlier segment revision (`POST /api/v1/segments/{id}/revisions/{no}/restore`) **always** appends a new `SegmentRevision` (`rN+1`) with optimistic concurrency validation (`based_on_revision_no`), QA re-evaluation, audit logging, and historical preservation of every intermediate revision.

4. **Threaded Review Collaboration & Internal `@Mentions` (`segment_comments` + `notifications`):**
   - Extends `segment_comments` with `parent_comment_id`, `mentioned_user_ids_json`, `reopened_count`, `reopened_by_id`, and `reopened_at`.
   - Supports nested threaded replies, resolution and audited reopening, document-wide thread aggregation (`GET /api/v1/documents/{id}/comments`), and organisation-scoped `@mentions` writing directly to the internal `notifications` table (zero external notification services).

5. **Approval Governance & Separation of Duties (`document_review_decisions`):**
   - Blocks approval (`422`) when mandatory blocking QA errors remain open while respecting audited overrides (`status='overridden'`) on overridable rules; structural inline-tag errors (`can_override=False`) remain strictly non-overridable.
   - Blocks approval (`422`) while unresolved `pending` tracked changes remain on the document.
   - Enforces **Separation of Duties** (`403`): a user with role `reviewer` cannot approve a document or segment on which they are the assigned translator or authored human translation revisions (`pm` and `admin` roles retain explicit administrative sign-off authority, recorded in `audit_events` and `document_review_decisions`).
   - Returning a document for revision (`changes_requested`) or rejecting (`rejected`) requires a clear reason (`>= 3` characters), persists an immutable `DocumentReviewDecision`, logs an `AuditEvent`, and notifies the assigned translator.

6. **OOXML RTL Table Reconstruction Fix (`backend/app/filters/docx/exporter.py`):**
   - Resolves live `<w:p>` element pointers up front per XML part before RTL `<w:tblPr>/<w:bidiVisual/>` insertion can shift sibling child indices inside tables that originally lacked `<w:tblPr>`.

---

## 2. REST API Surface Added / Extended

| Method & Path | Purpose |
|---|---|
| `GET /api/v1/reviews/queue` | Dedicated Reviewer Workspace queue, KPI summary, and scope filters |
| `GET /api/v1/documents/{id}/tracked-changes` | List persistent tracked changes across a document (`all`/`pending`/`accepted`/`rejected`) |
| `GET /api/v1/segments/{id}/tracked-changes` | List persistent tracked changes on a segment |
| `POST /api/v1/segments/{id}/tracked-changes` | Propose AST-safe tracked changes against `based_on_revision_no` |
| `POST /api/v1/tracked-changes/{change_id}/decision` | Accept or reject an individual tracked change |
| `POST /api/v1/segments/{id}/tracked-changes/decision-all` | Accept or reject all pending tracked changes in a segment |
| `GET /api/v1/segments/{id}/revisions` | Segment revision lineage with author, origin, and timestamps |
| `GET /api/v1/segments/{id}/revisions/compare` | AST-preserving diff between any two segment revisions |
| `POST /api/v1/segments/{id}/revisions/{no}/restore` | Non-destructive restore creating a new audited revision |
| `GET /api/v1/documents/{id}/revisions` | Chronological document revision feed & review governance ledger |
| `GET /api/v1/documents/{id}/revisions/compare` | Document-level diff across timestamps/snapshots |
| `GET /api/v1/documents/{id}/comments` | Threaded document comments with unresolved counts |
| `POST /api/v1/segments/{id}/comments` / `PATCH /api/v1/comments/{id}` | Threaded replies, org-scoped `@mentions`, resolve & audited reopen |
| `GET/POST /api/v1/documents/{id}/review-decisions` (`/review-decision`) | Governance-enforced approve, return-for-revision, and reject ledger |

---

## 3. Known Limitations & Boundaries

- Tracked changes operate within TMU CAT Studio's canonical segment/tag AST and export clean, finalised translated OOXML `.docx` packages (with all accepted changes applied and rejected changes reverted) rather than emitting raw WordprocessingML `<w:ins>`/`<w:del>` revision markup inside exported `.docx` files.
- Comment threads use a clean two-level hierarchy (root discussion + ordered replies) to keep the CAT editor right dock fast and scannable on dense documents.
- No external email/Slack/webhook services are invoked; all `@mentions`, return-for-revision alerts, and approval notifications stay strictly inside the platform's authenticated `notifications` ledger.
