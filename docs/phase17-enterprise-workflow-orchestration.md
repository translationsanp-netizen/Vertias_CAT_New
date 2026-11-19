# Phase 17 — Enterprise Workflow Orchestration, Configurable Process Templates & SLA Governance

**Status:** implemented on branch `arena/4b5ceb35-vertias-cat-new` (the session branch; the
directive's requested name `arena/phase17-workflow-orchestration` could not be created in this
workspace — see §14), PR open for review against `main` @ `7085a76` — **not merged, not deployed**.
**Migration:** `0030_workflow_orchestration` (eight new tables; **no existing table, column,
constraint or row is modified**).
**Dependencies:** none added. Nothing new is required at runtime: no broker, no Redis, no scheduler,
no paid service.
**Contract changes:** purely additive. `POST /api/v1/workflows/*` is a new surface; no existing
endpoint, response shape or document lifecycle field changes.

This document records the discovery and gap matrix, the data model, the state machine, the
authorization and separation-of-duties rules, the SLA semantics, the API and frontend surfaces, the
migration's upgrade/downgrade behaviour, the executed test evidence, and the limitations that remain
true.

---

## 1. Discovery — what already existed, and what was genuinely missing

Phase 17 was required to *extend* the platform, not to rebuild it. The audit therefore started by
enumerating every capability the repository already had.

| Capability | Where it already lived | Phase 17 decision |
| --- | --- | --- |
| Document lifecycle (`in_translation → in_review → qa_check → approved → delivered → acknowledged`) | `source_file_versions.workflow_status`, `POST /api/v1/documents/{id}/workflow` | **Untouched.** A workflow stage *reads* this state as evidence and never writes it. |
| Approval gate | `review_service.validate_document_approval_gates` + `submit_document_review_decision` | **Untouched and authoritative.** The `documents_approved` criterion counts `approved_revision_no`; it cannot approve anything itself. |
| QA gate | blocking `QaFinding` rows, `EXPORT_BLOCKED_BY_QA`, `CONFIRM_BLOCKED_BY_QA` | **Untouched.** The `no_blocking_qa` criterion counts segments with blocking findings. |
| Delivery gate | `delivery_packages` transition rules, signed attestations (Phase 16) | **Untouched.** The `delivery_released` criterion counts released packages. |
| Assignment | `projects.default_translator_id` / `default_reviewer_id`, `source_file_versions.assigned_*`, `validate_org_user_assignment` | **Reused, not duplicated.** A new stage is seeded from the project defaults through the same validator (tenant + active + role). |
| Notifications | `notifications` table via `emit_org_notification` | **Reused.** Workflow events create notification rows in the same transaction. |
| Audit | `audit_events` via `record_audit_event` | **Reused.** Every transition, assignment and override writes an audit row. |
| RBAC / tenant isolation | `ActorContext`, `require_roles`, `require_project_management_permission`, `is_org_manager`, `enforce_client_portal_boundary` | **Reused.** No new role, no new permission system. |
| Project lifecycle | `projects.status` (six values) | **Untouched.** A project can run many sequential workflows; its status is not repurposed as a stage tracker. |

**Gap matrix — what the platform could not do before this phase**

| # | Gap | Consequence before Phase 17 | Closed by |
| --- | --- | --- | --- |
| G1 | Stage vocabulary was hard-coded (six document statuses) | Any production process with a different shape (legal second review, terminology preparation, client sign-off) had to be faked with document statuses | Versioned template definitions (§3) |
| G2 | No versioning of a process | Editing "the process" retroactively changed what historical work meant | Immutable published versions + digest (§3.2) |
| G3 | No stage-level ownership | "Who is doing QA this week?" was unanswerable | Stage executions with assignee + assignment history (§4) |
| G4 | No stage deadlines | Only project/document `due_at` existed; a stage could not carry its own target | SLA snapshot per stage, computed on read (§6) |
| G5 | No rework path within a process | Returning a document was all-or-nothing (`in_translation`) | Declared rework edges, attempt-per-stage history (§5) |
| G6 | No transition provenance | Only free-text audit summaries and document decisions | Typed `workflow_transitions` + revision before/after (§5) |
| G7 | No separation-of-duties enforcement for reviews beyond assignment checks | An author could complete their own review if they held the role | SOD check + audited administrator override (§7) |
| G8 | No PM operations view of stage queues | Dashboards were document-centric | Workflow operations dashboard (§8) |

---

## 2. Non-goals that were deliberately *not* built

* **No second assignment system.** Stage assignment stores a `users` row; it does not introduce a
  parallel "assignment" entity with its own eligibility rules. The eligibility rule is
  `validate_org_user_assignment` with the stage's declared roles.
* **No second approval/QA/delivery logic.** A completion criterion emits a decision, never writes an
  approval, resolves a finding, or releases a package.
* **No background escalation.** SLA warning/overdue is computed **on read**. There is no scheduler,
  no Redis, no broker and no cron in this phase, and no surface claims one. The dashboard response
  states this in `limitations`.
* **No business-calendar arithmetic.** Durations are wall-clock minutes minus explicitly recorded
  pause time. Calendar-aware targets were rejected as unsupportable without an operator-maintained
  holiday calendar per tenant; nothing in the UI implies one.
* **No productivity ranking.** Workload is reported as counts (active / overdue / due soon). No
  score, percentile, ranking or throughput-per-person figure exists, because none of them can be
  computed honestly from the available evidence.

---

## 3. Templates and versions

### 3.1 Model

```
workflow_templates            (org-scoped container, unique template_key per org, is_default)
  └── workflow_template_versions      (immutable once published; version_number unique per template)
        └── workflow_stage_definitions (queryable projection of one stage, unique per key/sequence)
```

`WorkflowTemplateVersion.definition_json` is the canonical snapshot; `definition_sha256` is its
digest. `workflow_stage_definitions` is a projection of the *same* data, used for querying and for
constraint enforcement. At publish time the service rebuilds the projection from the JSON, validates
it, and **refuses to publish if the two disagree** — so a manually edited row can never publish as
though it were the definition an operator approved.

### 3.2 Lifecycle

* **Create** → template + version 1 draft (starter six-stage definition, a single manual stage, or an
  explicit stage list). `publish: true` publishes immediately.
* **Publish** → validates, freezes, records `published_at` / `published_by`, and archives any older
  drafts of the same template. A published version can **never** be edited or re-published
  (`409 WORKFLOW_VERSION_IMMUTABLE`).
* **New version** → clones the latest (or a named) definition into the next draft number.
* **Duplicate** → new template from the newest definition, new key.
* **Archive** → refused while any *live* instance still executes the template
  (`409 WORKFLOW_TEMPLATE_IN_USE`); a live process is never orphaned.
* **Default** → at most one per organisation; setting a new default clears the previous one in the
  same statement.

### 3.3 Validation (never "executable code")

A definition is data only: keys, labels, enumerated types, bounded integers, role names and
declared edges. `app/domain/workflow_definition.py` validates and returns **every** problem at once
(keys, contiguous sequences, ≤ 50 stages, display-name/instruction lengths, role whitelist that
excludes `client`, predecessor existence/uniqueness/back-references/no self-reference, first stage
non-skippable, `allow_skip` implies authorizing roles, rework target must be an earlier stage, SLA
bounds 1..525600 minutes, warning threshold 1–99).

Publishing a definition that fails validation returns `422 WORKFLOW_TEMPLATE_INVALID` with
`diagnostics.problems` — a list, not a single string, so the operator can fix all of it in one pass.

---

## 4. Execution instances

`workflow_instances` binds **one project** to **one immutable version** and stores a snapshot of the
version identity (`template_version_id`, `template_version_number`, `definition_sha256`). Publishing
v2 therefore cannot change what a live v1 run means.

* **One live instance per project** is enforced in the database by a *partial* unique index
  (`uq_wf_instance_live_project … WHERE status IN ('active','paused','blocked')`) supported by both
  SQLite and PostgreSQL 16. Two concurrent "start workflow" calls cannot both win, and a completed
  run does not block a new one.
* Starting a workflow requires a **published** version; a draft is refused
  (`409 WORKFLOW_VERSION_NOT_PUBLISHED`).
* `workflow_stage_executions` records one row per attempt (`instance_id, stage_key, attempt` unique),
  so a returned stage keeps its history instead of being overwritten.
* `workflow_transitions` is append-only provenance: kind, from/to stage, from/to status, actor, role,
  reason, revision before/after, metadata.

---

## 5. Transition state machine

| Action | Actor | Preconditions | Effect |
| --- | --- | --- | --- |
| `advance` | the stage assignee; or a holder of a declared responsible role when the stage is unassigned | instance active; all declared predecessors completed/skipped; completion criterion satisfied; separation of duties respected | attempt completed, next stage entered (attempt 1), or instance completed |
| `return` | the stage assignee (or eligible role when unassigned) | target stage exists, is earlier, and a written reason is present | current attempt `returned`, target re-entered with `attempt+1`, `rework_count+1` |
| `skip` | role in the stage's `skip_authorized_roles` | `allow_skip`, a stage type that is not a control, the declared evidence already satisfied, written reason | attempt `skipped`, next stage entered, audit + transition carrying the evidence snapshot |
| `pause` | PM/admin | instance active, written reason | clock stops (delta recorded on the active execution) |
| `resume` | PM/admin | instance paused or blocked | clock restarts; `paused_total_seconds` includes the pause |
| `block` | PM/admin | instance active or paused, written reason | visibility state; **clock keeps running** |
| `cancel` | PM/admin | not terminal, written reason | terminal; open attempt closed as `returned` with the reason preserved |
| `assign` / `reassign` / `unassign` | PM/admin | eligible role for the stage; **mandatory** `expected_revision`; reason required for reassign/unassign | assignment history row + notification + audit, all after the concurrency guard |

Refusals are typed, not generic:

| Code | HTTP | Meaning |
| --- | --- | --- |
| `WORKFLOW_TRANSITION_INVALID` | 400/409 | unknown action, or the instance state forbids it (e.g. advancing while paused) |
| `WORKFLOW_INSTANCE_TERMINAL` | 409 | the run is completed or cancelled |
| `WORKFLOW_PREDECESSOR_INCOMPLETE` | 422 | a declared predecessor has no completed/skipped attempt |
| `WORKFLOW_COMPLETION_BLOCKED` | 422 | the stage's criterion is not satisfied (includes the evidence) |
| `WORKFLOW_SOD_VIOLATION` | 409 | the actor authored the work under review |
| `WORKFLOW_CONCURRENCY_CONFLICT` | 409 | the caller's revision is stale (`retryable: true`) |
| `WORKFLOW_SKIP_NOT_AUTHORIZED` | 403/409 | the stage is not skippable, or the role may not skip it |
| `WORKFLOW_SKIP_BLOCKED` | 409/422 | a control stage (review/QA/approval) can never be skipped, or the stage's evidence is unmet |
| `WORKFLOW_ASSIGNMENT_INVALID` | 404/422 | the assignee is not an active member with an eligible role |
| `WORKFLOW_OVERRIDE_REASON_REQUIRED` | 422 | a reason/justification is missing or too short |
| `WORKFLOW_VERSION_IMMUTABLE` | 409 | editing or re-publishing a published/archived version |
| `WORKFLOW_VERSION_NOT_PUBLISHED` | 409 | executing or selecting a draft |
| `WORKFLOW_TEMPLATE_INVALID` | 422 | definition rejected, with every problem listed |
| `WORKFLOW_TEMPLATE_IN_USE` | 409 | archiving a template with a live run |

### 5.1 What may be skipped (and what never may)

A skip is a **process shortcut, never a way to produce gate evidence**. Two independent rules apply,
one at publication time and one at execution time:

| Rule | Enforced where | Effect |
| --- | --- | --- |
| `review`, `qa`, `approval` stage types are never skippable | `validate_workflow_definition` (publish) **and** `_apply_skip` (runtime) | a definition that marks one skippable is rejected with every problem listed; a stored definition that predates the rule is still refused at execution with `409 WORKFLOW_SKIP_BLOCKED` |
| `preparation`, `translation`, `handover`, `custom` stages may declare `allow_skip` + `skip_authorized_roles` | publication validation | ordinary process steps can be waived by the declared role |
| a stage carrying an evidence criterion (`all_segments_translated`, `all_segments_reviewed`, `no_blocking_qa`, `documents_approved`, `delivery_released`) may only be skipped once that evidence already exists | `_apply_skip` | unmet evidence → `422 WORKFLOW_SKIP_BLOCKED` with the criterion, the refusal reasons and the evidence snapshot; nothing moves and no skip row is written |
| every skip needs a written reason | `_clean_reason(reason, field="skip reason")` | missing/short reason → `422 WORKFLOW_OVERRIDE_REASON_REQUIRED` |

The consequence is deliberate: the independent-review, QA, approval and delivery gates cannot be
skipped away, and a skip on an evidence-bearing stage is only a *bookkeeping* shortcut over work that
has already happened elsewhere. A skip is recorded as a `skip` transition whose metadata carries the
`stage_type`, the `completion_criteria` and (when evidence was required) the evidence snapshot, plus
an audit event.

### 5.2 Concurrency

Every mutation — transition **and** assignment — carries a mandatory `expected_revision`. The service performs
`UPDATE workflow_instances SET revision = revision + 1, … WHERE id = ? AND revision = ?` and treats
`rowcount == 0` as a conflict. Because the guard runs **before** the dependent writes, a losing
request writes nothing: no stray execution, no assignment history row, no transition, no
notification and no audit event. Assignment validation (eligible role, separation of duties,
reason) happens first and is read-only, so a stale revision is refused even when the request would
otherwise have been accepted. The API returns
`409 WORKFLOW_CONCURRENCY_CONFLICT` with `{expected_revision, current_revision}`, and the UI offers
"Load the latest state" rather than silently retrying.

---

## 6. SLA governance

Each stage definition may carry `sla_target_minutes` and `sla_warning_pct`. Those values are
**copied onto the execution** when the stage is entered (`workflow_stage_executions.sla_target_minutes`,
`sla_warning_pct`, `due_at`), so:

* editing the template later cannot retroactively change the deadline of a run in flight;
* editing a shared `workflow_sla_policies` entry cannot either (the policy library is an authoring
  convenience with a resolved snapshot at publish/execution time).

States: `not_applicable` (no target), `on_track`, `warning` (elapsed ≥ warning % of budget),
`overdue` (elapsed ≥ budget), `met` / `missed` (completed runs). Elapsed time subtracts recorded
pause time; **blocked time counts**, because "blocked" is a visibility state, not an entitlement to
miss a deadline.

All of this is a pure function (`compute_sla_state`) taking `now`, so it is deterministic and
testable without a clock mock.

---

## 7. Authorization, separation of duties and overrides

* Clients are refused by `enforce_client_portal_boundary` *and* by the service
  (`403 AUTHORIZATION_DENIED`).
* Template authoring/publishing and workflow configuration require PM/admin
  (`require_project_management_permission`). SLA policy authoring additionally requires organisation
  admin.
* Dashboard and workload views require PM/admin.
* Linguists see only workflows they participate in (assigned stages, or being the project's default
  translator/reviewer); everything else is a `404`, indistinguishable from "does not exist".
* **Separation of duties.** Completing a `review` or `approval` stage is refused when the actor
  completed or was assigned any earlier stage of the *same instance* (`409 WORKFLOW_SOD_VIOLATION`).
  The same rule applies when *assigning* an author to their own review stage.
* **Overrides are explicit, privileged and audited.** There are exactly two:
  1. *Independence override* on assignment or completion (role in `SOD_OVERRIDE_ROLES`, i.e. an
     organisation administrator).
  2. *Acting on another user's assigned stage* — allowed only for an administrator, only with
     `override_separation_of_duties: true`, and only with a justification of ≥ 10 characters.

  Both increment the execution's `override_count`, write a `sod_override` transition with the
  justification, and write `workflow.sod_override` to `audit_events`. A PM cannot self-authorize
  either.
* **An override is recorded only when the action under way actually violates the rule.** The
  assignment path evaluates *this* assignee against the authors of the content being reviewed; the
  flag alone proves nothing. A cumulative `override_count` from an earlier operation is never read as
  evidence that the current assignment is an exception, so an ordinary reassignment, unassignment or
  independent-reviewer assignment that passes the flag produces only the ordinary assignment records.
  The audit event and the `sod_override` transition therefore always describe the action that
  actually happened: who was assigned, what they were assigned to, the written justification and the
  revision it moved from/to.
* QA, approval and delivery remain authoritative: completing a workflow stage never bypasses
  `EXPORT_BLOCKED_BY_QA`, the review decision endpoint or the delivery transition rules.

---

## 8. API surface

All endpoints are under `/api/v1/workflows`, authenticated, tenant-scoped, and paginated
(`page` / `page_size`, server cap 200).

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/templates` | list templates (archived hidden unless requested) |
| POST | `/templates` | create template (+ version 1 draft/published) |
| GET / PATCH | `/templates/{id}` | detail (versions + SLA library) / rename, description, default |
| POST | `/templates/{id}/state` | archive / restore (refused with a live run) |
| POST | `/templates/{id}/duplicate` | duplicate as a new template |
| POST | `/templates/{id}/versions` | next draft (optionally published) |
| GET / PATCH | `/versions/{id}` | read / edit a **draft** |
| POST | `/versions/{id}/publish` | validate + freeze |
| GET / POST | `/sla-policies` | shared SLA targets (read: any internal role; write: admin) |
| PATCH | `/sla-policies/{id}` | update a policy (never retroactive) |
| GET | `/eligible-assignees` | active members with the given roles |
| GET | `/my-tasks` | my active stage assignments |
| GET | `/dashboard` | operations view (KPIs, filters, workload, throughput) |
| GET | `/projects/{id}` | project's live run + history |
| POST | `/projects/{id}/configure` | select a published version and start (or plan) |
| GET | `/instances/{id}` | full instance (stages, executions, gate evidence) |
| GET | `/instances/{id}/history` | transitions + assignments, ordered, with reasons |
| POST | `/instances/{id}/transition` | validated state change |
| POST | `/instances/{id}/assignment` | assign / reassign / unassign with reason and a **required** `expected_revision` |

Database/model assets: `backend/app/domain/workflow_definition.py` (pure rules),
`backend/app/services/workflow_service.py` (orchestration), `backend/app/api/workflow_routes.py`
(HTTP), `backend/app/db/models.py` (eight models), `backend/migrations/versions/0030_workflow_orchestration.py`.

---

## 9. Frontend

`frontend/src/components/WorkflowOrchestrationViews.tsx` (plus routes in `App.tsx` and a
"Workflows" navigation entry for PM/admin):

* **`/workflows` — Workflow Operations.** KPIs, scope filters (all / unassigned / overdue / due soon /
  blocked / paused / mine), a paginated stage table with the blocking or pause reason inline, my own
  tasks, workload counts, stage throughput for a stated window, and the explicit limitations note.
* **`/workflows/templates` — Process Templates.** Template list, create from the starter or a single
  stage, version table with digests, stage-by-stage definition with roles/criteria/SLA, publish a
  draft, create the next draft, duplicate, set default, archive.
* **`/projects/{id}/workflow` — Project workflow.** The live run (or the configure form, offering
  only *published* versions), plus previous runs.
* **`/workflows/instances/{id}` — Instance.** Status/revision/current stage/SLA cards, a stage
  timeline showing every attempt (including returned/skipped reasons), the live completion-gate
  reason, validated actions with a mandatory reason field, an administrator override control that
  demands a justification, assignment management limited to eligible roles, and the full transition
  and assignment history.

Accessibility and responsiveness: semantic tables with `<caption>`/`<th scope>`, labelled inputs,
`aria-pressed` filter buttons, `aria-current` selection, visible focus styles for new controls,
`role="alert"` / `role="status"` banners, and CSS grid layouts that collapse to a single column.

No confidential content is rendered: every payload used by these views is aggregate/metadata only
(project name, stage, assignee display name, counts, reasons the operator themselves wrote).

---

## 10. Migration `0030_workflow_orchestration`

* **Upgrade:** creates `workflow_sla_policies`, `workflow_templates`, `workflow_template_versions`,
  `workflow_stage_definitions`, `workflow_instances`, `workflow_stage_executions`,
  `workflow_transitions`, `workflow_assignment_history` with their CHECK constraints, unique keys and
  indexes. It modifies **no** existing object, so older API clients and historical rows keep their
  exact semantics.
* **Downgrade:** counts instances and published versions first. If either exists it raises
  `RuntimeError` **without touching a single row** ("Refusing to downgrade migration
  0030_workflow_orchestration: …"). Only after an operator has explicitly removed that history does it
  drop the eight tables.
* Verified on SQLite (`base → 0030 → base → 0030`) via `scripts/verify_migrations.sh` and on live
  PostgreSQL 16 via the suite described in §12.

---

## 11. Notifications and audit

Reused infrastructure, written **in the same transaction as the state change**:

* Notifications (`notifications`): stage entered / assigned (`workflow_stage_entered`,
  `workflow_stage_assigned`), workflow completed (`workflow_completed`). Recipients are validated
  against the organisation and role inside `emit_org_notification`; clients are never notified of
  internal operations.
* Audit (`audit_events`): `workflow.template_created`, `workflow.template_updated`,
  `workflow.template_archived`, `workflow.template_restored`, `workflow.version_created`,
  `workflow.version_updated`, `workflow.version_published`, `workflow.sla_policy_created`,
  `workflow.sla_policy_updated`, `workflow.started`, `workflow.planned`, `workflow.stage_completed`,
  `workflow.stage_skipped`, `workflow.completed`, `workflow.returned_for_rework`, `workflow.paused`,
  `workflow.resumed`, `workflow.blocked`, `workflow.cancelled`, `workflow.sod_override`,
  `workflow.assignment_assign`, `workflow.assignment_reassign`, `workflow.assignment_unassign`.

No transition, reassignment or override exists without a corresponding `workflow_transitions` row and
audit event.

---

## 12. Executed evidence (commands and counts)

Sandbox: Linux, `python3` 3.11, SQLite (bundled), ephemeral PostgreSQL 16 via `pgserver`, Node/Vite.

| Check | Command | Result |
| --- | --- | --- |
| Domain unit tests | `PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests/unit/test_workflow_definition.py -o addopts="" -q` | **55 passed** |
| Phase 17 integration | `… pytest backend/tests/integration/test_phase17_workflow_orchestration.py -o addopts="" -q` | **28 passed** |
| Phase 17 backend, focused | `… pytest backend/tests/unit/test_workflow_definition.py backend/tests/integration/test_phase17_workflow_orchestration.py -o addopts="" -q` | **83 passed** |
| SQLite migration chain | `bash scripts/verify_migrations.sh` | forward/rollback/re-upgrade **PASSED** (head `0030_workflow_orchestration`) |
| PostgreSQL 16 0030 case | `… pytest backend/tests/postgres/test_postgresql16_security_and_migrations.py -o addopts="" -q -k "0030"` | **1 passed** |
| Frontend typecheck | `cd frontend && npx tsc --noEmit` | clean |
| Frontend tests | `cd frontend && npx vitest run` | **95 passed / 3 skipped** (13 new Phase 17 cases) |
| Frontend build | `cd frontend && npm run build` | ✓ |
| Full backend suite | `PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests -o addopts="" -q` | **1951 passed, 1 skipped, 0 failed** in 451.83s (baseline on `7085a76`: 1867 passed, 1 skipped) |

The full-suite run above was executed against the final working tree of this branch. CI for the exact
head commit is reported in the PR description and the turn report; CI job logs are not readable from
this sandbox, so only the check-run conclusions reported by the GitHub API are cited there.

---

## 13. Limitations (still true)

1. **No background automation.** No scheduled job emits SLA warnings, escalates overdue stages,
   auto-advances or auto-unblocks. Every state is computed on read and every change is user-initiated.
   A future phase could add a real, tested worker; until then nothing claims one.
2. **No business calendars.** Targets are wall-clock minutes minus recorded pauses.
3. **Templates are authored through the API/UI, not a visual drag-and-drop designer.** Stages are
   edited as structured data (starter, single-stage, or explicit list); a graphical builder is not
   implemented.
4. **Definitions are per-organisation.** Cross-organisation template sharing/export is not offered.
5. **Workflow evidence is counting, not linguistic.** The dashboard shows stage/queue/deadline facts;
   it deliberately contains no segment text, notes, or productivity ranking.
6. **SQLite is the local/test engine.** Production DB verification remains PostgreSQL 16 only.
7. **Only document-level gates are read.** A stage criterion reflects project-level counts; it does
   not evaluate per-document nuance beyond the existing approval/QA/delivery records.
8. **`platform_admin` is not a substitute for tenant administration.** A platform admin from another
   organisation still receives `404` for another tenant's workflow objects.

---

## 14. Repository governance notes

* The directive asked for a branch named `arena/phase17-workflow-orchestration`. This workspace
  tracks the session branch `arena/4b5ceb35-vertias-cat-new`; work was committed there and the PR is
  opened from it. No other branch was created, renamed or pushed to.
* No production deployment, no staging database write, no Render/Cloudflare/Vercel configuration
  change, and no live TMU/ANP or legacy VeritasCAT access was performed. Automatic ephemeral PR
  previews (Cloudflare Pages / Vercel) are third-party checks, not staging or production.

---

## 15. Post-review corrections (targeted review of `942fe2d`)

Three defects were found in review of the first implementation head. Each is fixed at the layer that
owns the property, not at the call site, and each is pinned by regression tests that fail against the
previous code.

### 15.1 Assignment is now a guarded workflow mutation (P1)

**Defect.** `WorkflowAssignmentRequest.expected_revision` was optional and `assign_stage()` applied
the compare-and-set only when it was supplied. Two operators could therefore assign the same stage
from the same read: the second write silently overwrote the first, and both left history rows.

**Fix.**

* `expected_revision: int = Field(ge=1)` — **mandatory** in the schema (a missing or non-positive
  value is a `422` request error, not an unguarded write), and a required service parameter.
* `_guarded_revision_bump()` now runs on **every** assignment, reassignment and unassignment, after
  read-only validation and **before** any write. The SoD audit row, the assignment history row, the
  transition row, the notification and the assignment audit event are all created after the guard.
* A stale revision returns `409 WORKFLOW_CONCURRENCY_CONFLICT` with
  `{expected_revision, current_revision}` and `retryable: true`; the database is untouched.
* The frontend sends the revision it is displaying (`instance.revision`) and does not optimistically
  update the view when the server refuses.

**Tests.** `test_assignment_requires_expected_revision_and_writes_nothing_without_it`,
`test_stale_assignment_revision_is_refused_with_no_side_effects` (asserts the exact row counts of
assignment history, transitions, audit events and notifications are unchanged),
`test_competing_assignment_mutations_only_the_first_wins` (two requests from one revision: one wins,
one 409, exactly one set of rows), plus two UI cases (the request body carries the loaded revision; a
409 surfaces the conflict and offers a reload without pretending the write landed).

### 15.2 A skip can no longer bypass an authoritative gate (P1)

**Defect.** `_apply_skip()` checked `allow_skip` and `skip_authorized_roles` and nothing else, so an
"authorized" skip could step over a review, QA, approval or delivery stage whose evidence was unmet.

**Fix (rules in §5.1).**

* `PROTECTED_STAGE_TYPES = {review, qa, approval}` can never declare `allow_skip`; publication
  rejects such a definition (`WORKFLOW_TEMPLATE_INVALID`, every problem listed).
* The same rule is enforced at execution time, so a definition published before the rule (or edited
  out of band) is still refused with `409 WORKFLOW_SKIP_BLOCKED`.
* A skippable stage carrying an evidence criterion is only skippable once that evidence already
  exists; otherwise `422 WORKFLOW_SKIP_BLOCKED` with `completion_criteria`, `reasons` and the
  evidence snapshot. The transition and audit event record the evidence that justified the skip.

**Tests.** `test_authoritative_control_stages_are_never_skippable` and
`test_evidence_completion_criteria_are_the_gated_ones` (domain),
`test_a_definition_may_not_mark_a_control_stage_skippable`,
`test_skip_refuses_a_stored_definition_that_marks_a_control_stage_skippable` (legacy-row defence),
`test_skip_cannot_bypass_unmet_evidence_criteria` (all four gated criteria refused with no state
change), `test_skip_is_allowed_when_the_declared_evidence_is_already_satisfied` (legitimate skips
still work and carry the evidence snapshot), plus a UI case that disables the skip button while the
gate is unmet and re-enables it once satisfied. The pre-existing authorized-skip test still passes
unchanged.

### 15.3 Separation-of-duties overrides have honest provenance (P2)

**Defect.** The assignment path decided whether to record an override from
`override_count > 0` *after* incrementing it, i.e. from cumulative state rather than from the
assignment being made. Two consequences: the **first** real violation recorded *no* override
provenance at all (count was still `0` when the condition was evaluated), and later ordinary
assignments that merely passed the flag were stamped as independence exceptions.

**Fix.** The assignment path now computes `sod_override_applied` from *this* assignee against *this*
stage's authors. Only then does it increment `override_count`, write the `workflow.sod_override` audit
event (now carrying `previous_assignee_id`, `assignee_id`, `stage_key` and `instance_revision`) and
write the `sod_override` transition — with a real `before`/`after` revision range instead of a
no-op range. Passing the flag on a non-violating assignment, unassignment or independent-reviewer
change produces only the ordinary assignment records.

**Test.** `test_sod_override_is_recorded_only_for_the_assignment_that_violates_it` walks all three
steps and asserts one audit event, one override transition, an unchanged `override_count`, and that
the recorded reason/assignee belong to the action that actually violated the rule. Verified as a real
regression: with the previous inference restored, the test fails (`0 override transitions recorded
for the actual violation`).

### 15.4 Evidence for this commit

| Check | Result |
| --- | --- |
| `pytest backend/tests/unit/test_workflow_definition.py -o addopts="" -q` | **57 passed** |
| `pytest backend/tests/integration/test_phase17_workflow_orchestration.py -o addopts="" -q` | **36 passed** |
| both Phase 17 files together | **93 passed** |
| `pytest backend/tests -o addopts="" -q` (full suite, final tree) | **1961 passed, 1 skipped, 0 failed** in 472.94s (baseline `7085a76`: 1867 passed, 1 skipped) |
| `cd frontend && npx tsc --noEmit` | clean |
| `cd frontend && npx vitest run` | **17 files passed / 1 skipped, 98 tests passed / 3 skipped** (16 Phase 17 UI cases) |
| `cd frontend && npm run build` | ✓ |
| `bash scripts/verify_migrations.sh` | **PASSED** (`head=0030_workflow_orchestration`) — schema unchanged by these corrections |
| PostgreSQL 16 (`pytest backend/tests/postgres -o addopts="" -q`) | **24 passed** (includes the 0030 constraints, partial unique index and downgrade guard) |

CI conclusions for the exact head commit of this correction are cited in the PR evidence comment;
job logs are not readable from this sandbox, so only check-run/job conclusions are asserted here.
