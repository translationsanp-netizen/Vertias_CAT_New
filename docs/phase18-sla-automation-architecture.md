# Phase 18 — SLA automation, business calendars & escalation governance: architecture

**Status:** implemented on the workspace branch, PR open for review — **not merged, not deployed**.
**Base:** `main` @ `e5ce05188653378b5d3916abd1e1757425fd77b1` (Phase 17 merged).
**Migration:** `0031_sla_automation` (additive; head `0030_workflow_orchestration` → `0031_sla_automation`).

This document is the architecture decision record required by Work Package 0. It records what was
inspected, every decision that constrains the implementation, and — deliberately — what is *not*
claimed.

---

## 0. What was inspected before any code was written

| Area | What actually exists on `main` | Consequence for Phase 18 |
| --- | --- | --- |
| SLA arithmetic | `backend/app/domain/workflow_definition.py`: `sla_deadline()`, `sla_elapsed_seconds()`, `compute_sla_state()` — pure wall-clock, `entered_at + target_minutes + paused_seconds` | Extend this module's contract; do not create a second SLA calculator |
| Snapshot on entry | `workflow_service._enter_stage()` copies `sla_target_minutes`, `sla_warning_pct` and computes `due_at` onto `workflow_stage_executions` | The snapshot point already exists; Phase 18 adds calendar/mode fields to it |
| Execution model | `workflow_stage_executions` (per attempt), `workflow_instances` (live set `active/paused/blocked`), `workflow_transitions`, `workflow_assignment_history` | Worker scans existing rows; it never writes stage progression |
| Notifications | `app.security.permissions.emit_org_notification()` — **in-app `notifications` rows only**, no email/SMS, refuses `client` recipients by default | "Delivery" is a single DB insert inside the caller's transaction, so idempotency is a DB constraint, not a distributed-systems problem |
| Audit | `app.security.permissions.record_audit_event()` → append-only `audit_events` | Reuse verbatim; every new action gets a typed `action` string |
| Durable worker precedent | `app/services/password_reset_outbox.py`: lease columns (`lease_owner`, `lease_expires_at`), attempt counting, retry backoff, terminal states, `python -m app.services.password_reset_outbox --once` CLI, bounded batches, sanitized error classes | Copy the *pattern*, not the code: Phase 18 needs its own tables and its own summary shape |
| Startup hooks | `app/main.py` `lifespan` starts the password-reset outbox thread | **No SLA loop is started there.** See decision 7 |
| Deployment | `render.yaml`: Docker web service, `plan: starter`, single instance, persistent disk, `TMU_CAT_DATABASE_URL` defaulting to SQLite on that disk | No always-on scheduler, no separate worker service, no broker |
| Auth / tenancy | `ActorContext` (user, org, role), `get_actor`, `enforce_client_portal_boundary` (clients confined to handover paths), `require_roles`/`is_org_manager` | New endpoints reuse these; the worker gets an *internal* context that is still org-scoped per row |
| Frontend | `components/WorkflowOrchestrationViews.tsx` (dashboard, templates, project config, instance), `App.tsx` routing, `EnterpriseShell.tsx` nav, `styles/app.css` design system | Extend this surface; no second design system |
| Tests | `tests/unit` (pure domain), `tests/integration` (real app + SQLite), `tests/postgres` (live PG16 via `pgserver`, pinned head + table count) | Same three tiers, plus a new PG16 case for 0031 |

---

## 1. What is the authoritative source of time and deadline calculation?

**One function pair, extended, not replaced.**

* `app.domain.business_time.evaluate_stage_sla()` is the only place an SLA state is decided. Both the
  API surface (instance view, dashboard, my-tasks) and the worker call it.
* Time is always timezone-aware UTC internally (`datetime.now(UTC)` at the boundary). Local time
  exists only *inside* calendar arithmetic, and only via `zoneinfo`.
* Every evaluation takes an **injected `now`** so tests and replays are deterministic; nothing reads
  the clock from a module global.
* The wall-clock path keeps its exact Phase 17 formula
  (`elapsed = (end − entered) − paused_seconds`), so numbers for existing executions are unchanged.

Two modes exist, snapshotted per stage attempt:

| Mode | Formula | When used |
| --- | --- | --- |
| `wall_clock` | Phase 17 formula, unchanged | default, and **every** stage that has no published calendar |
| `business_hours` | elapsed counted only inside calendar working windows; deadline = `add_business_minutes(entered, target + credited_business_minutes)`, where the credit is the *working* portion of the stage's pauses | only when a published calendar is resolved at stage entry |

A stage's mode is decided **once**, at entry, and stored on the execution. Editing or republishing a
calendar can never flip a running stage's mode.

### 1.1 Pause accounting per mode (review correction P1-A / P1-B)

Wall-clock and business-hours attempts credit pauses in **different units**, because the units are not
interchangeable:

| | `wall_clock` (Phase 17, unchanged) | `business_hours` |
| --- | --- | --- |
| Stored credit | `workflow_stage_executions.paused_seconds` (wall clock) | additionally `sla_paused_business_seconds` (working seconds) |
| Elapsed | `(end − entered) − paused_seconds` | `business_seconds(entered → end) − sla_paused_business_seconds` |
| Deadline | `entered + target + paused_seconds` | `add_business_minutes(entered, target + credit_minutes)` |
| Warning threshold | `entered + warning_pct·target + paused_seconds` | `add_business_minutes(entered, warning_pct·target + credit_minutes)` |
| Ongoing pause | instance `paused_since` is *not* credited (Phase 17 rule) | credited **to the evaluation instant** through the injected `now` |

The credit is produced by `business_seconds_between(pinned_calendar_version, pause_start, pause_end)` —
i.e. only the part of the interval that overlaps working windows. A pause from Friday 17:00 to Monday
09:00 is 64 h of wall clock and **0** business seconds; a pause across a public holiday contributes
nothing for that holiday. Pause seconds are therefore never added to a UTC timestamp: they extend the
*business-minute budget* and are then applied with the calendar.

Rules the implementation follows:

1. **Phase 17 numbers stay bit-identical.** `sla_mode IS NULL` executions keep the wall-clock formula,
   the wall-clock credit and their stored `due_at`. No historical row is rewritten: the new column is
   nullable and older rows read as `0` business credit.
2. **One credit per closed pause, written exactly once** on resume (`accumulate_pause_credit`); the
   resume path and the `paused → blocked`/`paused → cancelled` paths all close through the same helper,
   so a later resume cannot double-count.
3. **The pinned calendar version does the math**, never the currently-published calendar: a republished
   calendar cannot retroactively change what a past pause was worth.
4. **An open pause is evaluated, not ignored.** `evaluate_execution()` receives the instance
   `paused_since` and adds `business_seconds_between(calendar, paused_since, now)` to the credit, so a
   worker run during a legitimate pause sees the stage as less elapsed, not more. The same evaluation
   feeds the dashboard, instance detail, task list and worker, so all surfaces agree.
5. **Blocked time still counts** (Phase 17 rule, unchanged): only `status = paused` pauses accrue
   credit. A stage blocked *while paused* first finalises the pause credit for the elapsed part, then
   stops accruing — time spent blocked is charged to the SLA.
6. **The explanation says what happened.** `sla_explanation.pause_credit` reports
   `mode`, `completed_*`/`ongoing_*` seconds, `credited_seconds`, `credited_business_minutes`,
   `calendar_version_id` and `applied_to = "elapsed_and_deadline"`, and the stage payload also carries
   the accumulated `sla_paused_business_seconds`. The UI renders that as "Pause credit N working time"
   instead of the misleading wall-clock figure.

Canonical check (Mon–Fri 09:00–17:00, 8-business-hour target, started Mon 09:00, paused Mon
12:00–13:00): 60 minutes of the pause are working time, so the deadline moves to **Tue 10:00**, not
Mon 18:00, and the warning threshold to **Mon 16:00**.

## 2. How are business calendars represented and versioned?

Mirrors the template/version pattern Phase 17 already established, because it is already understood
by the codebase and the UI:

```
business_calendars              org-scoped container: key, name, description, state, is_org_default, revision
  └── business_calendar_versions   immutable when published: definition_json + definition_sha256, draft|published|archived
        ├── business_calendar_intervals            weekday 0..6, start_minute, end_minute   (queryable projection)
        ├── business_calendar_holidays             full-day non-working dates
        └── business_calendar_working_exceptions   date-specific working windows (override the weekday)
```

* The **canonical JSON** is the authority (stored with a SHA-256 digest); the child tables are a
  queryable projection of the same definition, and publication re-derives one from the other and
  refuses to publish if they disagree — the same anti-drift check Phase 17 uses for stage definitions.
* The IANA timezone is part of the *version definition*, because changing it changes arithmetic.
* Multiple intervals per weekday are supported; intervals must be non-overlapping and inside
  `00:00–24:00`. **Overnight intervals that wrap midnight are rejected** (documented in
  `phase18-business-calendars-and-escalations.md`) rather than silently mis-computed: an interval
  `22:00–02:00` is expressed instead as `22:00–24:00` plus `00:00–02:00` on the following weekday.
* Duplication copies the latest definition into a new calendar with its own version lineage.

## 3. How do existing workflow instances preserve their current SLA semantics?

Three separate guarantees, because "don't change history" is not one property:

1. **Schema-level**: the new execution columns are **nullable**; `NULL` means `wall_clock`. Every
   row written by Phase 17 keeps `sla_mode IS NULL`, so the Phase 17 code path is byte-for-byte the
   one that runs for it. No backfill, no reinterpretation.
2. **Snapshot-level**: a stage attempt stores the target, warning percentage, mode, calendar id,
   calendar *version* id, definition digest and timezone at entry. A later calendar edit cannot
   affect it, because the worker and the API re-hydrate the *pinned version*, never "the current
   calendar".
3. **Policy-level**: an organisation with no published calendar gets `wall_clock`. Nothing silently
   switches an organisation to business hours; enrolment is an explicit assignment.

Recalculation is possible but never implicit: `POST /api/v1/sla/stage-executions/{id}/recalculate` requires
an administrator, a written reason (≥ 10 characters), and records a typed audit event containing the
before/after snapshot. It is the *only* path that can change an existing stage's deadline.

## 4. How does scheduled execution work without Redis or a message broker?

A **database-backed, run-once worker** with durable leases:

```
python -m app.workers.sla_scheduler --once [--batch-size N] [--max-orgs N] [--max-seconds S]
```

One invocation performs: **discover → claim → evaluate → escalate → summarise**, then exits with a
machine-readable summary and a non-zero exit code only when the run itself failed. The same code path
is callable in-process by tests (`run_once(...)`), so nothing about it is only reachable through a
shell.

There is **no loop in FastAPI**. The `lifespan` hook is untouched; a run-once worker that is never
invoked simply does nothing, and the UI says so (decision 9).

## 5. How do concurrent runners avoid duplicate processing?

Two mechanisms, both database-level:

1. **Durable lease row per monitored stage attempt** (`sla_evaluation_leases`, unique on
   `(organisation_id, stage_execution_id)`), carrying `status`, `attempt_count`, `lease_owner`,
   `lease_expires_at`, `next_check_at`, `last_error_class`, `terminal_reason`.
2. **Claiming** selects due leases `ORDER BY next_check_at LIMIT batch` and takes
   `SELECT … FOR UPDATE SKIP LOCKED` on PostgreSQL 16. A competing runner therefore skips locked rows
   instead of waiting or duplicating. SQLite (tests/local) has no row locks; there the claim is a
   guarded `UPDATE … WHERE id = ? AND (lease_expires_at IS NULL OR lease_expires_at <= now)` and a
   `rowcount == 1` check — the same compare-and-set discipline Phase 17 uses for `revision`.
   The dialect branch is explicit, not accidental.

A lease that expires (process killed mid-run) is re-claimable: `lease_expires_at <= now` makes it due
again, and the attempt counter records what happened.

### 5.1 Discovery is starvation-free and conflict-safe (review corrections P1-C / P2-D)

Discovery is the step *before* claiming: it finds active stage attempts that have **no live lease yet**
and inserts one. Two defects in the naive version are fixed here:

* **Starvation.** The candidate query used to take the oldest `LIMIT` active executions and *then* drop
  the ones that already had a lease. Once the oldest batch was fully leased, every later stage waited
  behind them forever. The query now carries `NOT EXISTS (live lease for this attempt)` **inside SQL**,
  before `LIMIT`, ordered by `(entered_at, id)` for a stable page. Repeated run-once invocations
  therefore walk the whole active set, and a stage cannot be starved by older, already-leased work.
* **Race on the same new stage.** Check-then-insert is not safe even though
  `(organisation_id, stage_execution_id)` is unique: two runners both see "no lease", one insert wins
  and the loser's `IntegrityError` aborts its whole run. Each insert is now
  `INSERT … ON CONFLICT (organisation_id, stage_execution_id) DO NOTHING RETURNING id` on both
  dialects, and the per-stage result counts only when `RETURNING` produced a row. Both runners keep
  running, exactly one lease exists per monitorable attempt, and each summary reports the stages it
  *actually* created (`rowcount` is `-1` for this statement on psycopg, so `RETURNING` is the only
  truthful signal).

"Live" means `status IN ('pending', 'leased')`; `closed` and `failed` leases are terminal history and
are never re-monitored, so a completed attempt cannot be resurrected by discovery. All of it is
org-scoped from `ActorContext`/the CLI's organisation argument, with the loop over organisations
in the worker itself — one organisation's backlog cannot consume another's batch.

Evidence: `backend/tests/integration/test_phase18_sla_automation.py` (batch size 2 over 5 live stages
→ `discovered` = `[2, 2, 1, 0]`, one lease per execution, stale-candidate replay creates nothing) and
`backend/tests/postgres/test_postgresql16_sla_automation.py`
(`test_pg16_concurrent_discovery_creates_exactly_one_lease_per_stage` — two threads behind a barrier,
no exception, exactly one lease per attempt, truthful counts).

## 6. How are failures retried and surfaced?

Per lease: `attempt_count`, `last_error_class` (a sanitized **class name**, never a message body or
SQL), `last_error_at`, exponential backoff into `next_check_at`. After
`TMU_CAT_SLA_MAX_ATTEMPTS` (default 5) the lease becomes `failed` — a terminal state that is *visible*
in `GET /api/v1/sla/worker/health` and in the operations UI, never silently retried forever. A stage that
completes or is cancelled closes its lease (`closed`), which is also kept.

Per run: `sla_evaluation_runs` stores scanned / claimed / processed / skipped / retried / failed
counts, start and finish, duration, and a sanitized error class. `GET /api/v1/sla/worker/health` reports the
last run, the last *successful* run, counts of failed leases, and — explicitly — the invocation
cadence that is **not** provided by the platform.

## 7. How is notification delivery idempotent?

Because there is no external transport, this reduces to one invariant:

> At most one notification and one escalation record per
> `(organisation_id, stage_execution_id, policy_version_id, trigger, level)`.

That is enforced by a **unique constraint** on `sla_escalation_events`, and the insert uses
`ON CONFLICT DO NOTHING` (dialect-aware). The `notifications` row and the audit event are written in
the *same transaction* as that insert, so a duplicate is impossible even if two runners evaluate the
same stage in the same millisecond, and a crash between them cannot leave an escalation without its
notification.

The unique key includes the **policy version**, so publishing a new policy version legitimately
allows a new escalation level to fire, while an edit that does not change the version cannot re-alert.
If a later phase ever adds an external transport, the same row becomes the outbox record — no
`processing_jobs` abuse, no in-memory promise.

## 8. What is actually deployable on the existing Render Free/starter architecture?

**Deployable as-is:** the API, the migration, the calendars, the escalation policies, the dashboard
and *all on-read SLA calculation* (business hours included). Nothing in the request path depends on
the worker.

**Requires an external invocation:** the scheduled evaluation itself. On the current hosting plan
there is no cron primitive that survives a sleeping or restarted service, so Phase 18 provides the
run-once command and documents the cadence an operator must supply (Render Cron Job, a platform
scheduler, or an operator-run loop). It is **not** started from `lifespan`, and no always-on service
was added: that would be a separate, paid operational decision this phase does not make.

## 9. What are the operational limitations if no continuously running worker is available?

Stated plainly, and repeated in the UI:

* No warning or overdue **notification** is emitted unless the command runs. The on-read state
  (`on_track` / `warning` / `overdue`) is always correct and always visible; what is missing is the
  proactive alert.
* Escalations arrive at the next invocation, not at the threshold instant; lateness is bounded by the
  invocation interval and is recorded as `detected_at` vs the threshold time on the event.
* `GET /api/v1/sla/worker/health` reports `last_successful_run = null` until the first successful run, and
  the dashboard shows "scheduler has not run" instead of a green tick.
* Retry/backoff and terminal failures only progress when the command runs.

## 10. Escalation governance model

* **Policies are versioned and organisation-scoped**, published immutably (canonical JSON + digest),
  with one org default. Rules carry `trigger`, `level`, `severity`, `recipient_strategy`, optional
  `offset_minutes`, and an `is_active` flag.
* **Recipients are resolved at fire time** from the *pinned policy version*: the stage assignee, the
  project manager, organisation administrators, or an explicit role/user list. Resolution filters to
  active members of the same organisation and **refuses `client` accounts unconditionally**.
* **Escalation never grants authority.** It writes a notification, an escalation record and an audit
  event. It cannot advance, complete, approve, deliver or skip anything; and it cannot override
  separation of duties. A stage's QA/approval/delivery gates are as authoritative as they were.
* **History is immutable.** Events keep the policy version, calendar version, trigger, level,
  recipients, detection time and the evaluated snapshot. Acknowledging/resolving appends actor and
  timestamp; editing the policy afterwards changes nothing already recorded.
* **Exceptions are explicit.** Pausing a workflow already exists (Phase 17, reasoned + audited);
  Phase 18 adds a reasoned, admin-only deadline recalculation, which is the only supported way to
  change an existing deadline.

## 11. Tenant isolation for an elevated worker

The worker runs without a user session, so it must never become a privilege-escalation path:

* Every query is filtered by `organisation_id`; escalation recipient lookup is bounded by
  `organisation_id` **and** membership.
* The worker constructs an internal `ActorContext` per organisation (`role="system"`) *after* reading
  that organisation's rows, and never accepts an organisation id from outside the process.
* The worker writes only to `sla_*` tables, `notifications` and `audit_events`. It performs **no**
  workflow mutation — no transition, no assignment, no completion — so a worker bug cannot move a
  project forward.
* Read APIs use the caller's own organisation from `ActorContext`; there is no org parameter anywhere
  in the new endpoints.

## 12. Decisions explicitly rejected

| Rejected | Why |
| --- | --- |
| Redis/Kafka/RabbitMQ, Celery | Forbidden by the directive and unnecessary: the database *is* the queue |
| A scheduler thread in `lifespan` | Would duplicate work in every API process and misrepresent a run-once worker as a service |
| Recomputing deadlines on read from the *current* calendar | Silently rewrites history; only snapshotted versions are used |
| Re-deriving historical pause windows from the wall-clock total | Phase 17 stores a wall-clock total and the transitions, not an interval list. Business credit is therefore **forward-only**: it is computed from the real pause/resume instants at resume time (and from `paused_since` while open). Older rows keep `sla_paused_business_seconds = NULL` → `0` credit, and their stored deadlines are never recomputed |
| Adding pause seconds to a UTC timestamp in business-hours mode | Units are different; it is exactly the bug this correction fixes (a 1 h lunch pause would have moved an 8-business-hour deadline eight hours later instead of one working hour) |
| Notifying `client` accounts of internal escalations | Explicit prohibition; enforced in resolution *and* by `emit_org_notification` |
| Auto-advancing or auto-approving on SLA breach | Prohibited; escalation is informational |
| A generic `processing_jobs` reuse | That table's semantics are document processing; SLA monitoring needs its own lease/attempt fields |

## 13. Consequences

* Two new domain modules (`business_time`, `escalation_policy`), one migration, three new service
  modules (`calendar_service`, `sla_service` — evaluation, escalation, recalculation and history —
  and `sla_worker`), one router, one run-once CLI, plus the frontend consoles.
* Phase 17's SLA numbers remain reproducible for every existing execution, and the tests assert the
  equivalence explicitly rather than assuming it.
* The honest operational story ("alerts need a scheduled invocation; the platform does not provide
  one") is a documented limitation, not a hidden one.
