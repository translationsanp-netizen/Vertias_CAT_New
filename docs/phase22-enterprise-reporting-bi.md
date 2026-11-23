# Phase 22 — Enterprise Reporting, Business Intelligence & Client Reporting

**Status:** implemented on branch `arena/c21883fa-vertias-cat-new`, pull request open and **unmerged**.
**Base:** `main` @ `d16847ab743ddaaacbb31928ae6032e4966dfc43` (Phase 21 merged, PR #61).
**Migration:** `0036_report_snapshots` — **one additive table**, no column, constraint, index or row of any
existing table modified, no backfill, downgrade fails closed while any snapshot exists.
**Deployment state (stated precisely, see §1.9):** nothing was deployed. No staging backend deploy, no
production deploy, no change to Cloudflare/Neon/R2/Render configuration, `render.yaml` untouched, no
scheduler activated, no live TMU/ANP system connected. Pushing the branch causes CI to build **automated
preview deployments** of the frontend (a Cloudflare Pages branch preview and a Vercel preview); those are
previews of a static bundle, not a backend deployment, and this document does not claim otherwise.

---

## 1. Architecture decision record (ADR-22)

### 1.1 The problem: the platform can answer "what is the state of this document", not "what is the state of the business"

Before Phase 22 the platform's read surfaces were per-entity. `GET /api/v1/reports/summary` returns counts
of translation memories, termbases, deliverables and per-user workload; `/api/v1/quality/analytics` returns
MQM aggregates at a fixed set of levels; the delivery and handover endpoints return packages. Every one of
those answers a question about a *thing*. None answers the questions an organisation actually asks on a
Monday morning:

* How much of the portfolio is complete, and of that, how much is on time?
* Are we meeting the SLA targets we set, and is that getting better or worse?
* Is linguistic quality improving across comparable periods, and where are the defects concentrated?
* What can we safely show the client — and what must never be shown to them?
* What did we tell the client on 3 March, exactly?

The temptation is to answer those with a `reporting_metrics` table maintained by a job. That is rejected
below, and the rejection is the central decision of this phase.

### 1.2 Decision 1 — reporting is a query layer, not a data store

Every figure Phase 22 reports is a **grouped query over the table that already owns the fact**:

| Report figure | Owning table(s) | Not a new table because |
| --- | --- | --- |
| Portfolio status, word completion | `projects`, `segments` | segment status *is* the completion fact |
| Delivery performance, on-time % | `delivery_packages`, `source_file_versions.due_at` | the package already records `delivered_at` |
| SLA compliance, breach trends | `workflow_stage_executions`, `sla_escalation_events` | Phase 18 already owns the deadline and the breach |
| Linguistic quality, MQM outcomes | `quality_evaluations`, `quality_findings` | Phase 21 already owns the judgement |
| Calibration, adjudication outcomes | `quality_calibration_exercises` / `_submissions`, `quality_adjudications` | Phase 21 |
| Workload / execution health | `schedule_executions`, `operations_schedule_events`, `scheduler_heartbeats` | Phase 20 |
| Delivery evidence | `delivery_packages` (digest, manifest, attestation) | Phase 16 |

The consequence is a property worth stating explicitly: **a reporting number cannot drift from its evidence,
because it is computed from it at read time**. There is no synchronisation job, no reconciliation, no
"reporting is stale" class of bug, and no possibility that a report and the document page disagree about the
same document. A test asserts that exactly one reporting-shaped table exists in the schema, so a future
change that reintroduces a metric cache fails the suite rather than passing review.

### 1.3 Decision 2 — one thing genuinely had no home, so exactly one table was added

An **issued report** is not a cache, it is evidence. Until Phase 22 the platform never asked "what did the
portfolio look like on 3 March, as this client was shown it". That question cannot be answered from current
rows: reconstructing it produces a plausible figure, not the figure that was issued. `report_snapshots`
therefore stores

* the **verbatim payload** that was rendered (including the section bodies),
* the **resolved window** — the UTC instants *and* the local calendar dates, because "last 30 days" is a
  moving target and a stored preset name alone would silently mean something different next month,
* the **sections** it contained, the **kind**, the **actor and role** that generated it,
* a **SHA-256 over a canonical JSON serialisation** of the payload.

Reading a snapshot never recomputes anything. The hash is re-derived from the stored payload on every read
and compared; a mismatch refuses the read with `409 REPORT_SNAPSHOT_INTEGRITY_FAILED` rather than serving
altered bytes as evidence. The hash deliberately **excludes `generated_at`**: that field records *when a view
happened*, not *what it said*, and including it would make an exported CSV impossible to match against the
JSON it came from (see §1.7).

### 1.4 Decision 3 — scope is applied in SQL, before aggregation, and stated on the payload

Three scopes exist and each is expressed as a query predicate, never as a filter applied to a result set:

| Role | Scope | How it is enforced |
| --- | --- | --- |
| `platform_admin`, `admin`, `pm` | `organisation` | `organisation_id` (and `archived_at IS NULL` for the portfolio) |
| `reviewer`, `translator` | `assigned_documents` | `sfv_assignment_predicate(actor)` — the same predicate the document endpoints and Phase 21 analytics use |
| `client` | `client` | `ProjectClientMembership(organisation_id, user_id)` — the same grant the handover surface reads |

Every payload carries `scope` and the resolved `window`, so a reader can never mistake a portfolio total for
their own workload. Two consequences that were deliberately chosen:

* **A reviewer's portfolio row is narrow.** A project appears in a contributor's report only because they
  hold at least one of its documents — not because they are a member of the project. Project membership is
  not assignment, and a reviewer holding one document must not learn a colleague's document figures from a
  portfolio row.
* **A manager's portfolio is complete.** Every live project in the tenant appears, including one with no
  documents yet. A project that is invisible until its first upload is not a portfolio; this asymmetry is
  intentional and is covered by a test on both sides.

Aggregation is done in grouped queries with `project_id`/`document_id` set-bound subqueries; the performance
suite records the statements the engine executes and asserts the count is bounded by the number of
*sections*, not by the number of documents (300 documents, <60 statements, one report).

**Every** section that aggregates is scoped this way, including the four that do not read a document
directly. A package names a project, not a document, so the contributor scope is resolved one level down:

| Section | Scoped by |
| --- | --- |
| `delivery_performance`, `delivery_history`, `blockers.packages_ready_not_delivered` | `delivery_package_items.document_id ∈ scoped documents` (`_package_scope_clause`); the per-package document and word totals are recomputed over the actor's own documents (`_package_document_scope`) |
| `sla_compliance` stage rows, `blockers` blocked instances and overdue stages, `progress.workflow_stages`, and the `sla_compliance`/`blockers` drill-downs | `workflow_stage_executions.assignee_id = actor` (`_stage_scope_clause`) — a stage belongs to the person it is assigned to, not to the project it happens to sit in |
| `sla_compliance.escalations_raised_in_window` | `sla_escalation_events.stage_execution_id ∈ the actor's stages` (`_escalation_scope_clause`) |
| `progress` document rows, `blockers` document counts, `quality_trends`, `quality_detail` | `document_id ∈ scoped documents` |

A contributor who holds documents in a project but no stage in it sees **no** stage, blocker or escalation
figure for that project. That is deliberate: `workflow_stage_executions.assignee_id` is the only column that
attributes a stage to a person, an unassigned stage therefore belongs to nobody, and a project-level roll-up
presented as the contributor's own would be a claim the data does not support.

Both helpers are *also* applied when an explicit `project_id` is supplied. A project filter therefore only
ever narrows a report: it is `AND`ed with the actor's scope, and asking for a project outside that scope is
refused with the same `404` a nonexistent id produces, so the endpoint cannot be used to discover which
project ids exist. This was the subject of a review correction — the four aggregate queries originally
carried the organisation filter alone, so a contributor's default (unfiltered) `project` report counted
tenant-wide packages and escalations even though it declared `scope: assigned_documents`. The fix is
regression-tested with two contributors, two projects and no project filter: it asserts not only the counts
but that no unauthorised package id, delivery reference, title, client name, filename or digest appears
anywhere in the report JSON, the drill-down or the CSV export. Managers keep the organisation-wide figures
and clients keep their membership-scoped ones; the two tests that pin those paths are unchanged.

### 1.5 Decision 4 — "not measurable" is a distinct answer from "zero"

An empty denominator must never become `0.0%` or `100%`. `_pct(numerator, denominator)` returns `None` when
the denominator is zero, and the frontend renders `None` as "not measurable". The same discipline applies to
each derived metric:

* **On-time delivery**: `delivered_at <= earliest due_at of the documents the package covers`. A package whose
  documents carry no due date is counted as `unmeasurable_no_due_date`, never as on time. An absent deadline
  is not a met deadline.
* **SLA compliance**: `completed_at <= due_at` over completed stages *that carry a target*. Stages without a
  target are reported separately as `stages_without_sla` and excluded from the percentage.
* **Quality trend**: fewer than three evaluations in the window sets `sufficient_for_trend: false` with a note
  explaining why, instead of drawing a line through two points. The threshold lives in exactly one place —
  `MIN_EVALUATIONS_FOR_TREND = 3` — and is published on the payload as `trend_threshold`, which the UI reads
  instead of repeating the number; the note states both the threshold and the actual count and is generated
  from the same comparison as the boolean, so the sentence and the flag cannot disagree. Tests pin the
  boundary at 0, 1, 2 and 3 evaluations. (Review correction: the service used `>= 2` while this document and
  the UI said three.)
* **Improvement across periods**: `comparable` states whether the two periods have the same scope and section
  set; a `delta_milli` is only produced when they do.

### 1.6 Decision 5 — deterministic QA and human MQM are never merged

Phase 21's separation is preserved structurally, not just cosmetically. The quality report carries:

* `quality_detail.signal = "human_mqm"`, with severity and category totals from `quality_findings`;
* `quality_detail.deterministic_qa = { findings_total, blocking_total, signal: "deterministic_qa",
  merged_into_mqm: false }` from `qa_findings`;
* `quality_trends.deterministic_qa_excluded = true`.

There is no code path that adds the two, averages them, or presents them in one number. The two scales mean
different things — machine actionability vs. linguistic judgement — and a report that blended them would be
wrong in a way nobody could detect afterwards. The frontend states the separation in the report body rather
than relying on the reader to know it.

### 1.7 Decision 6 — exports are the same report, and are audited

CSV and PDF are rendered from **one payload**, and the payload's `content_sha256` is carried in the response
header (`X-Report-Content-Sha256`), in the CSV rows, and in the PDF footer. Consequences:

* an export and the JSON view of the same report are provably the same figures;
* a snapshot export reproduces the frozen bytes, not today's data — tested by mutating the underlying data
  after the snapshot and asserting the export still shows the old figure;
* CSV is spreadsheet-safe (`sanitize_csv_cell` defuses formula-leading cells) and UTF-8-BOM encoded so
  Persian/Arabic text is not mangled by Excel, and nested lists become indexed paths
  (`sections.progress.documents[0].filename`) so the detail the PDF summarises survives into the CSV;
* PDF is built with `reportlab` from the same payload and footers the content hash.

Both are audited: `reporting.report_exported` with kind, format, source (`live`/`snapshot`), scope, window,
hash and byte count. Snapshot creation and revocation are audited as `reporting.snapshot_created` and
`reporting.snapshot_revoked`.

### 1.8 Decision 7 — a client reaches reporting only through the handover prefix

`app.security.auth.enforce_client_portal_boundary` confines role `client` to an allow-list
(`/api/v1/auth/*`, `/api/v1/notifications*`, `/api/v1/handover/*`, `/api/v1/artifacts/*/download`,
`/api/v1/delivery-packages/*/download|manifest`). Phase 22 does **not** widen that allow-list. Instead:

* the internal surface `/api/v1/reports/*` is refused to a client account (tested: 403, including the
  catalogue, which would otherwise disclose which reports exist);
* the client-visible report is mounted at `GET /api/v1/handover/reports/client-delivery` (+ `/export`), inside
  the prefix the boundary already permits;
* `reporting_service` re-checks the same rule regardless of which URL is used, so the invariant does not
  depend on where a router happens to be mounted;
* the payload is additionally pruned of internal fields (`_prune_internal` / `CLIENT_FORBIDDEN_FIELDS`:
  internal notes, reviewer identities, explanations, assignee ids, SLA calendar ids), and a test asserts the
  serialised client payload contains none of those names *and* none of the reviewer/translator e-mail
  addresses;
* a client that was not granted a project gets `404 RESOURCE_NOT_FOUND` — identical to a project that does not
  exist, so the endpoint cannot be used to probe for project ids.

Client reporting is a **management decision**, so generating the `client_delivery` report on the internal
surface is manager-only. The client reads the same report through its own prefix.

### 1.9 Decision 8 — no new index without a query that needs it

`report_snapshots` is the only new table, and it carries exactly four indexes, each backing a query the API
runs:

| Index | Query |
| --- | --- |
| `ix_report_snapshot_org_created` | the snapshot list, tenant + recency |
| `ix_report_snapshot_org_kind_created` | the same list filtered by kind (a `kind` filter is the common case) |
| `ix_report_snapshot_project` | "the reports issued for this project" |
| `ix_report_snapshot_generated_by` | a non-manager's "the snapshots I generated" |

No index was added to any existing table. The aggregation queries use indexes that already exist for the
operational paths (`segments.document_id`, `workflow_stage_executions.organisation_id`,
`delivery_packages.organisation_id`, `quality_evaluations.organisation_id`); the performance suite measures
the statement shape rather than guessing, and a report over 300 documents stays inside a 3-second budget.

### 1.10 Rejected alternatives

1. **A materialised reporting schema / nightly rollup.** Rejected: it is a second source of truth, it drifts,
   and reconciling it is work that produces no user value. It also cannot answer "what did we show the client
   in March" — only a snapshot can.
2. **A generic `/api/v1/reports/{kind}` route taking a JSON body.** Rejected: a GET with a body is not
   cacheable or linkable, and a variable first segment collides with the literal `/reports/summary` route that
   already exists. Literal routes are registered before variable ones, and each kind has its own path.
3. **Client reporting behind a query parameter on the internal surface.** Rejected: it would mean widening the
   portal allow-list, which is a security boundary far larger than this phase's requirement.
4. **Timezone handling with fixed UTC offsets.** Rejected: DST exists and Afghanistan's neighbours have
   changed offsets within the last decade. Resolution goes through `zoneinfo`, and a test pins a real DST
   transition (Europe/London, 29 March 2026 — a 23-hour local day).
5. **Snapshot reads that recompute the report and compare hashes.** Rejected: a snapshot whose hash is
   verified by recomputation cannot detect a change in the *underlying data*, only in the stored bytes, and it
   defeats the point of freezing. The hash covers the stored payload; integrity is a statement about the
   record, not about the world.
6. **Report generation inside a background job.** Not needed: no report is expensive enough to justify a queue,
   and a queue would make "generate and show me" asynchronous for no benefit.

### 1.11 Non-goals (honoured)

* No report scheduling or e-mailed report delivery — that would require activating a scheduler, which this
  phase is expressly not permitted to do.
* No BI query language, no arbitrary SQL, no user-defined dashboards. The section catalogue is closed.
* No data warehouse, no ETL, no external BI tool integration.
* No change to any existing table, endpoint, or migration.

---

## 2. Data model

### 2.1 `report_snapshots` (new, `0036_report_snapshots`)

| Column | Type | Why |
| --- | --- | --- |
| `id` | `String(36)` PK | UUID |
| `organisation_id` | FK `organisations.id` `ON DELETE CASCADE`, not null | tenant scope of the evidence |
| `project_id` | FK `projects.id` `ON DELETE SET NULL`, nullable | a project report keeps its row if the project is removed; the payload survives |
| `report_kind` | `String(32)`, CHECK in the closed set | which report this is |
| `title`, `note` | `String(255)`, `Text` | what the issuer called it, and their own note |
| `window_preset`, `window_timezone` | `String(32)`, `String(64)` | the request, as asked |
| `window_start`, `window_end` | `DateTime(timezone=True)`, CHECK `window_end > window_start` | the resolved half-open interval |
| `sections_json` | `JSON` | which sections it contained |
| `payload_json` | `JSON` | the verbatim report |
| `content_sha256` | `String(64)`, CHECK `length = 64` | the integrity claim |
| `status` | `String(16)`, CHECK in (`final`, `revoked`) | honest lifecycle; a revoked row is kept |
| `generated_by_id`, `generated_by_role` | FK `users.id` `SET NULL`, `String(32)` | attribution survives user deletion by role |
| `revoked_at`, `revoked_by_id`, `revoked_reason` | nullable / FK / `Text` | revocation is recorded, never a deletion |
| `created_at`, `updated_at` | `DateTime(timezone=True)` | |

**Downgrade:** refuses with `RuntimeError` while any snapshot exists. A snapshot is the record of a figure
that may already have been exported, mailed or shown to a client; dropping the table makes that figure
unanswerable. The test suite proves the refusal happens *before* anything is dropped.

### 2.2 What was deliberately **not** added

No `report_definitions`, no `report_runs`, no `saved_report_filters`. A saved filter is a UI convenience that
can be recomputed from a URL; storing it would be inventing configuration the requirement did not ask for. The
section catalogue lives in code (`app/reporting/catalogue.py`) where a wrong section name fails a unit test
instead of becoming a row nobody validates.

---

## 3. API surface

All routes are read-only except snapshots and (audited) exports.

| Method | Path | Roles | Purpose |
| --- | --- | --- | --- |
| GET | `/api/v1/reports/catalogue` | internal | kinds, sections, presets, export formats **this role may actually use** |
| GET | `/api/v1/reports/executive` | managers | portfolio health, delivery performance, SLA, quality trends, operational health |
| GET | `/api/v1/reports/project` | internal, scoped | progress, delivery performance, SLA, blockers, delivery history |
| GET | `/api/v1/reports/quality` | managers | MQM trends, quality detail, calibration, improvement |
| GET | `/api/v1/reports/client-delivery` | managers | the client-safe report, generated internally |
| GET | `/api/v1/reports/drill-down/{section}` | as the report | paginated authorised source rows |
| POST | `/api/v1/reports/snapshots` | managers | freeze a report as evidence (201) |
| GET | `/api/v1/reports/snapshots` | internal, scoped | the ledger (managers: tenant; others: own) |
| GET | `/api/v1/reports/snapshots/{id}` | as above | the frozen payload, integrity verified |
| POST | `/api/v1/reports/snapshots/{id}/revoke` | managers | revoke with a reason (≥8 chars) |
| GET | `/api/v1/reports/snapshots/{id}/export` | as the snapshot | CSV or PDF of the frozen payload |
| GET | `/api/v1/reports/export` | as the kind | CSV or PDF of a live report |
| GET | `/api/v1/handover/reports/client-delivery` | client | the client's own delivery report |
| GET | `/api/v1/handover/reports/client-delivery/export` | client | CSV or PDF of it |

The catalogue is the frontend's only source of truth for what to render: it is computed by calling the same
`_require_report_access` predicate the endpoints use (`_may_access_kind`), so a UI control that the API would
refuse is impossible by construction rather than by convention.

### 3.1 Error codes added

`REPORT_INVALID_REQUEST` (422 — malformed kind/section/format/paging),
`REPORT_WINDOW_INVALID` (422 — an unresolvable period),
`REPORT_SNAPSHOT_REVOKED` (409 — revoked twice),
`REPORT_SNAPSHOT_INTEGRITY_FAILED` (409 — stored bytes no longer match the hash),
`REPORT_REASON_REQUIRED` (422 — revocation without a real reason).

Every one names a different remediation, which is the test for whether a code is worth having.

---

## 4. Verification

### 4.1 Suites

| Suite | Result |
| --- | --- |
| `backend/tests/unit/test_phase22_reporting_domain.py` | see §5 |
| `backend/tests/integration/test_phase22_enterprise_reporting.py` | 50 passed |
| `backend/tests/integration/test_phase22_reporting_scope_regressions.py` | 16 passed |
| `backend/tests/integration/test_phase22_stage_scope_regressions.py` | 12 passed |
| `backend/tests/performance/test_phase22_reporting_scale.py` | 7 passed |
| `backend/tests/postgres/test_postgresql16_enterprise_reporting.py` | 7 passed |
| `tests/postgres` (whole directory, PostgreSQL 16) | 69 passed, 0 skipped |
| `scripts/verify_migrations.sh` | PASSED, head `0036_report_snapshots` |
| frontend (`vitest`) | 183 passed / 3 skipped |
| `tsc --noEmit` | clean |
| `npm run build` | ✓ |

### 4.2 What the adversarial tests actually prove

* **Tenant leakage.** Another tenant's snapshot is `404`, byte-identical to a missing one. Two tenants' project
  sets are disjoint, and each tenant sees its own project in its own portfolio.
* **Role escalation.** Reviewer/translator are refused the executive, quality and client reports (403). A
  reviewer may still read *and* export the project report they are entitled to — the export inherits the
  report's scope instead of adding a second, stricter rule. A client cannot forge a snapshot of internal data,
  and the refusal leaves zero rows.
* **Time-window boundaries.** A package delivered at exactly a window's exclusive end appears in the *next*
  window, exactly once. A Kabul window for 1 March starts at `2026-02-28T19:30Z`. A DST day resolves to 23
  hours. Five impossible windows are all `422 REPORT_WINDOW_INVALID`.
* **Empty datasets.** An empty tenant reports `null` percentages and `0` counts, never 0 %/100 %; an empty
  tenant reports before any project exists.
* **Large projects.** 300 documents / 1,200 segments: reports inside budget, statement count bounded by
  sections, progress list truncated *and* saying so, drill-down paged, page size above the maximum rejected.
* **Concurrent generation.** Ten parallel snapshot creations of one period all commit and produce **one**
  digest (SQLite integration test), and eight parallel writers all commit with one digest on live PostgreSQL 16.
* **Integrity.** A tampered payload is refused with `409` rather than served; a snapshot read twice is
  byte-identical while the wall clock and the underlying data move on.

### 4.3 Defects found and fixed while verifying (recorded because each was a real bug, not a typo)

| # | Defect | Why it mattered | Fix |
| --- | --- | --- | --- |
| 1 | `_scoped_project_ids` derived a manager's portfolio from their documents | A project with no upload was invisible; an empty tenant had an empty portfolio. Wrong answer to a simple question. | Managers get the tenant's live projects; contributors keep the document-derived scope. |
| 2 | The content hash covered `generated_at` | The exported CSV could never match the JSON it came from, and two views of unchanged data disagreed. | Hash material excludes `generated_at` and `content_sha256`, documented at the constant. |
| 3 | `build_report` read the clock twice across response and export | Race between the two representations of "the same" report. | `generated_at` is injectable; the hash no longer depends on it at all. |
| 4 | Export applied a second, stricter role list | A reviewer could read a project report but not export it — and the stricter list was a second source of truth for access. | Export inherits the report's own scope rules. |
| 5 | `_section_operational_health` passed `project_id` to a builder that does not take it | 500 on the executive dashboard | dispatched without it, with the reason stated |
| 6 | `_section_operational_health` filtered on `claimed_at` / `state`, which do not exist | 500 on the executive dashboard | uses the real columns (`enabled`, `status`) |
| 7 | A dead `count(QualityAdjudication.id).where(false())` count | noise that reads like a metric | deleted |
| 8 | Quality reporting was open to reviewers/translators | A per-person quality row is a judgement about a colleague; only a manager may draw it | manager-only, with the reasoning in `_require_report_access` |
| 9 | Snapshot listing ran `_require_report_access` on a defaulted kind | An assigned contributor could not list the snapshots they generated | accessible-kinds set computed from the same predicate |
| 10 | The snapshot `window` was re-derived from the two instants | Lost the local calendar dates and the day count the report itself stated | the frozen window is returned verbatim |
| 11 | `delivery_history` omitted the package id | The report could not link to its own evidence | added (already visible to any client that received the package) |
| 12 | The frontend mounted the new workspace on `/reports` for all internal roles | It *loosened* an existing guard: `p0a_security_rbac_ui` asserts linguists are blocked from `/reports` | the guard is restored (`admin`/`pm`); the operational report moved to `/reports/summary` |

Defect 12 is worth calling out: a new feature must not quietly widen an existing access rule, and the
pre-existing test is what caught it. The Phase 22 workspace is manager-by-navigation *and* manager-by-API, and
the API is the enforcement point.

### 4.4 Review corrections (independent review, before merge) — first round

| # | Finding | Fix |
| --- | --- | --- |
| R1 | Four project-report queries applied `organisation_id` but not the assignment scope when `project_id` was absent: the delivery-package count, the package list behind `delivery_history` (and so every field it returns), the `sla_escalation_events` count, and the pending-delivery blocker count. A reviewer or translator asking for the default `project` report saw organisation-wide figures under `scope: assigned_documents`. | `_package_scope_clause` and `_escalation_scope_clause` resolve the actor's scope to a SQL predicate — packages via `delivery_package_items.document_id` in `_scoped_document_ids`, escalations via `sla_escalation_events.project_id` in `_scoped_project_ids` — applied in the `WHERE` before counting or listing. An explicit `project_id` is `AND`ed with it, so a filter can only narrow. |
| R2 | `_section_quality_trends` used `total >= 2` while this ADR and the UI said three. | One exported constant `MIN_EVALUATIONS_FOR_TREND = 3`, also published as `trend_threshold`; the note is generated from the same comparison; the UI renders the served number instead of its own copy. |

Both are now covered by `backend/tests/integration/test_phase22_reporting_scope_regressions.py` (16 tests).
The scope fixture deliberately builds **two** projects, each with a document assigned to a *different*
contributor pair, and requests the report with **no** `project_id` — the only shape that can distinguish a
scoped query from an organisation-wide one. The assertions are about absence as much as presence: the
serialised report JSON, the `delivery_history` drill-down and the CSV export are each searched for the other
contributor's package id, delivery reference, title, client name, filename and `package_sha256`, because a
leak that exposes only a digest is still a leak. Reverting the service to its pre-review state fails eight of
those tests, which is the evidence that they test the fix rather than describe it.

Two clauses deliberately return "no extra restriction": managers get `None` (the organisation is their scope),
and **clients also get `None`** from `_package_scope_clause`, because the client path is narrowed by
`ProjectClientMembership` instead — returning `false()` there would have emptied the client's own delivery
report. Both asymmetries have a test.

### 4.5 Review corrections — second round: a stage belongs to the person it is assigned to

The first round scoped workflow facts to the actor's **projects**. Independent review found that this is still
too wide, and it is right: one workflow instance runs per project and its stages are handed to *different
people*. Holding a single document in a project therefore says nothing about whether a given stage — with its
deadline, its breach and its blocker — is the actor's work. Four places leaked project-wide workflow data to
every contributor in the project: `sla_compliance`, `blockers` (blocked instance ids and reasons, overdue
stage keys), `progress.workflow_stages`, and the `sla_compliance` / `blockers` drill-downs.

**The rule.** `_stage_scope_clause(actor)` returns `WorkflowStageExecution.assignee_id == actor.user_id` for a
contributor and `None` for a manager. That column is the platform's own record of who owns a stage:
`workflow_service` auto-assigns it when an instance starts, `assign_stage` writes it under a compare-and-set
guard with an audit row, and completing a stage assigned to somebody else is refused unless an administrator
performs an audited override. `workflow_service._can_view_instance` and `get_project_workflow` use the same
column as their participation test, so reporting now applies the rule the workflow surface already enforces
rather than inventing one.

**An unassigned stage is visible to nobody.** `assignee_id` is nullable, and there is no column that attributes
an unassigned project-level stage to a particular contributor's authorised work; a fact the model cannot
attribute is not disclosed. Managers still see everything, including unassigned stages. The tests assert the
NULL semantics explicitly, on SQLite and on live PostgreSQL 16 — `NULL = <uuid>` is `NULL`, not false, so a
predicate has to exclude rather than merely fail to include.

`_escalation_scope_clause` follows the same reasoning through `SlaEscalationEvent.stage_execution_id`, which is
required and non-null: an escalation is a statement about one person's stage, so scoping it by project told a
reviewer the breach count of every stage in a project they held one document in.

**Delivery packages: visibility is not entitlement to the package's totals.** A multi-document bundle is
legitimately half one contributor's and half another's. The rule, now explicit and tested:

* a contributor may see that a package exists when it carries a document of theirs, because they were part of it;
* they may see the document-level totals **of their own documents** in it;
* they may not be told how many documents or words the rest of the bundle contains, and no unauthorised
  document id, filename or hash reaches them.

`_package_document_totals` recomputes `document_count`/`total_words` per package over
`_package_document_scope` (one grouped query, no N+1), and each row states `document_count_basis`
(`package` for a manager, `assigned_documents` for a contributor) plus `includes_documents_outside_scope`, a
boolean that keeps the figure from reading as the whole. A test asserts the property that makes this safe rather
than merely smaller: adding a colleague's document to a bundle does not change what the other contributor is
told about their own document.

`delivery_performance` had the same defect in a different form — it measured a delivery against the earliest
due date across the whole *project*. It now measures against the package's own documents the actor may see, so a
contributor cannot inherit a deadline from a document they cannot open, and a bundle is not judged against
documents it does not carry.

**Regression coverage.** `backend/tests/integration/test_phase22_stage_scope_regressions.py` — **12 tests** on a
fixture the earlier suites could not provide: one project, two contributors, different documents *and*
different stage assignments, overdue stages, an SLA escalation per stage, and a blocked instance. It asserts the
project report, the drill-downs and `progress` for both sides, an explicit-project-filter attempt, and that the
real re-assignment endpoint moves the visibility (which is what makes the rule the platform's rather than the
test's). Ten of the twelve fail against the pre-correction service. Preservation is tested too: the manager
keeps organisation-wide figures, and a client is still refused the internal routes.

A seventh PostgreSQL 16 test — `test_pg16_reporting_stage_and_package_scopes_run_on_postgresql`, registered in
`scripts/verify_pg16_migrations.py` — runs the new predicates and the mixed-package aggregate on a real server,
because `count(DISTINCT …)` over a grouped join and the NULL-assignee semantics are exactly the things a
SQLite-only suite can pass while a server answers differently.

---

## 5. Test counts (exact)

Recorded from the runs that produced this document; see the repository for the current run.

Recorded from the run on head `e6009d3` plus the review-correction runs that follow it.

* backend full suite: **2,497 passed / 1 skipped** (of 2,498 collected; the skip is the optional real-Argos
  engine) — the whole `backend/tests` tree: unit 657, security 720, integration 1023, postgres 69, performance 10,
  fidelity 12, e2e 5, concurrency 1, 1 collected at package root
* Phase 22 unit: 24 passed
* Phase 22 integration: 50 passed, plus 16 delivery/escalation scope regression tests and 12 stage-scope
  regression tests
* Phase 22 performance: 7 passed
* Phase 22 PostgreSQL 16: 7 passed
* `tests/postgres`: 69 passed / 0 skipped
* frontend: 183 passed / 3 skipped (the pre-existing skipped set)

---

## 6. Limitations, stated plainly

1. **A snapshot is only as good as the report it froze.** If a section's definition changes in a later phase,
   an old snapshot keeps the *old* numbers but the frontend renders them with the *new* labels. The payload
   carries `sections_included` and the raw figures, and exports always reflect the stored payload, but a
   labelled reading of a very old snapshot can be misleading. This is a real limitation of freezing.
2. **The improvement comparison is scope-sensitive.** It compares two adjacent windows of the same length with
   the same scope; it does not attempt to normalise for a changed portfolio. `comparable` states the basis, and
   an incomparable pair yields no delta.
3. **No scheduled reports.** Deliberate (§1.11). The operational-health section reports what the scheduler
   *did*, and is careful not to imply that it is running unattended in any given deployment.
4. **PDF layout is a summary, not a print-perfect document.** The CSV carries the full detail; the PDF carries
   the figures and the hash.
5. **The client report covers delivery, progress and milestones.** It does not expose MQM scores by default:
   the client-visibility policy for quality remains Phase 21's `project.quality_settings_json`
   `client_visible` flag, which this phase does not change.
