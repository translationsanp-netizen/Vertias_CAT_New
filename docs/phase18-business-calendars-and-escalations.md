# Phase 18 — Business calendars, business-hours SLA, escalation policies & the run-once SLA worker

**Status:** implemented on `arena/22cd31ae-vertias-cat-new`, PR open for review — **not merged, not
deployed, not scheduled**.
**Base:** `main` @ `e5ce05188653378b5d3916abd1e1757425fd77b1` (Phase 17 merged).
**Migration:** `0031_sla_automation` (additive; `0030_workflow_orchestration` → `0031_sla_automation`).

This is the operator- and reviewer-facing companion to
[`docs/phase18-sla-automation-architecture.md`](phase18-sla-automation-architecture.md). The ADR
records *why*; this document records *what was built, what it does at the edges, how to run it, and
what it deliberately does not do*.

---

## 1. One-paragraph summary

Phase 17 measured every stage deadline in continuous wall-clock time and computed its state on read.
Phase 18 adds (a) organisation-scoped, **versioned business calendars** so a deadline can be measured
in *working* minutes in a named IANA time zone, (b) a **snapshotted** SLA mode per stage attempt so a
calendar edit can never move a deadline that is already running, (c) **versioned escalation policies**
with recipients resolved only from the owning organisation and never from client accounts, and (d) a
**durable, database-backed, run-once evaluation worker** that records what it scanned, claimed,
processed, retried and failed. Nothing runs on a timer: the worker is invoked explicitly, and every
surface that mentions it says so.

---

## 2. Business calendars

### 2.1 Storage

| Table | Purpose |
| --- | --- |
| `business_calendars` | Organisation-scoped container: `calendar_key`, name, description, `state` (`active`/`archived`), `is_org_default`, `revision` |
| `business_calendar_versions` | `version_number`, `status` (`draft`/`published`/`archived`), canonical `definition_json`, `definition_sha256`, `change_note`, `validation_problems`, `published_at`/`published_by_id` |
| `business_calendar_intervals` | Queryable weekday projection: weekday 0–6, `start_minute`, `end_minute` |
| `business_calendar_holidays` | Full-day non-working dates, with optional names |
| `business_calendar_working_exceptions` | Date-specific working windows that replace the weekday rule (a worked weekend, a short day) |
| `workflow_template_calendars` | Assignment: template → calendar **version**, with a required reason and actor |

Uniqueness is tenant-scoped: `(organisation_id, calendar_key)` on the container and
`(calendar_id, version_number)` on versions. One organisation default at a time, enforced by a partial
unique index.

### 2.2 Canonical definition and digest

The **canonical JSON** is the authority. It is stored with a SHA-256 digest computed over a sorted,
compactly serialised payload (`business_time.calendar_sha256`). Weekdays are keyed `0`–`6`
(Monday = 0) with `[[start_minute, end_minute], …]`; holidays are ISO dates; working exceptions are
`[[iso_date, [[start, end], …]], …]`. The child tables are a projection of the same definition, and
publication re-derives and re-checks the digest, so a projection that has drifted from the canonical
payload cannot be published.

The HTTP surface accepts the friendlier `{"intervals": [{"start": "09:00", "end": "17:00"}]}` form and
converts it to minutes; the two representations are covered by tests so the conversion cannot silently
change meaning.

### 2.3 Lifecycle

```
create (draft, optional immediate publish)
   └── new version (draft) ──> publish (immutable) ──> assign to template
                                │
                                └── duplicate → new calendar, new lineage
archive / restore (reasoned, audited)
```

* A **published version is immutable**: edits are refused (`409`), and a change requires a new
  version. `GET` on a published version returns exactly the definition that was published.
* **Archiving** a calendar is refused while it is the organisation default, and never affects a stage
  that already pinned a version of it.
* **Duplication** copies the latest definition into a new calendar with its own version lineage; the
  copy is independent from the original.
* **Assignment** is per process template and points at a *version*. Re-assignment supersedes the
  pointer for **future** stage entries only.
* Every create / modify / publish / archive / restore / assign / clear writes an audit event
  (`business_calendar.*`, `workflow_template_calendar.*`) with the actor, the reason where one is
  required, and the before/after version identity.

### 2.4 The "no retroactive deadline" guarantee

Four independent mechanisms, so a single missing check cannot break it:

1. `workflow_stage_executions` stores `sla_mode`, `sla_calendar_id`, `sla_calendar_version_id`,
   `sla_calendar_sha256`, `sla_timezone`, `due_at` and `sla_warning_at` **at stage entry**.
2. Evaluation re-hydrates the **pinned version**, never "the current calendar".
3. Publishes, archives and assignments only ever affect stages entered *after* them.
4. The only path that may change a live deadline is an explicit administrator recalculation
   (§6), which requires a written reason and records before/after evidence in the audit trail.

A test asserts the negative: widening a calendar's hours does **not** move an existing deadline, and a
narrower window is required to observe any change (which only a recalculation produces).

### 2.5 Validation

All problems are collected and returned together (`{"problems": [...], "problem_count": n}`), so one
request surfaces everything rather than one error at a time.

| Rule | Rejection |
| --- | --- |
| Time zone must be a resolvable IANA name (`zoneinfo`), ≤ 64 chars | `CALENDAR_DEFINITION_INVALID` |
| Weekday keys limited to `0`–`6` / `mon`…`sun` | same |
| Interval bounds `0 ≤ start < end ≤ 1440` minutes | same |
| Intervals within a day must not overlap | same, with both intervals named |
| An interval that does not end after it starts (overnight wrap) | same — see §3.3 |
| ≤ 12 intervals per day | same |
| Holiday / exception dates must be real ISO dates (`2026-02-30` is rejected) | same |
| Duplicate holiday or duplicate exception date | same |
| ≤ 2000 holidays, ≤ 2000 working exceptions | same |
| Name ≤ 120 chars, description length bound | same |
| A definition with no working time at all | same (a calendar that never works cannot produce a deadline) |

### 2.6 Calendar HTTP surface

| Method & path | Purpose |
| --- | --- |
| `GET /api/v1/sla/calendars` | List (paged, `include_archived`) |
| `GET /api/v1/sla/calendars/reference` | The explicit starter definition (Mon–Fri 09:00–17:00 **UTC**) + note — never applied implicitly |
| `POST /api/v1/sla/calendars` | Create (draft, optional `publish`, optional `make_default`, or `use_reference_calendar`) |
| `GET` / `PATCH /api/v1/sla/calendars/{id}` | Detail / rename (`expected_revision` honoured) |
| `POST /api/v1/sla/calendars/{id}/versions` | New draft version |
| `GET` / `PATCH /api/v1/sla/calendars/{id}/versions/{vid}` | Read / edit a **draft** version |
| `POST /api/v1/sla/calendars/{id}/versions/{vid}/publish` | Publish (immutable afterwards) |
| `POST /api/v1/sla/calendars/{id}/duplicate` | Duplicate into a new calendar |
| `POST /api/v1/sla/calendars/{id}/state` | Archive / restore (reasoned) |
| `POST /api/v1/sla/calendars/{id}/default` | Make the organisation default |
| `POST /api/v1/sla/calendars/{id}/assignments` · `/assignments/clear` | Assign to / unassign from a template (reasoned) |

---

## 3. Working-time arithmetic

### 3.1 The algorithm

* Local time exists **only** inside `zoneinfo` arithmetic. `datetime` values are timezone-aware and
  every stored value is UTC.
* `working_windows_for_date(definition, date)` returns the UTC instants for one *local* date:
  holidays win over weekday rules; a declared working exception replaces the weekday rule entirely.
* `business_seconds_between(calendar, start, end)` sums the overlap of `[start, end)` with those
  windows, scanning one day either side of the range so a boundary window is never missed.
* `add_business_minutes(calendar, start, minutes)` walks windows forward from `start` and returns the
  UTC instant at which the budget is exhausted, or `None` when a bounded horizon
  (`MAX_DEADLINE_HORIZON_DAYS = 800`) is exhausted — in which case the evaluation reports
  `degraded_reason = "deadline_horizon_exhausted"` and keeps the snapshotted due date rather than
  inventing one.
* Everything is pure and takes an injected `now`, so the same inputs always produce the same output.

### 3.2 DST policy (documented, not incidental)

* Local dates and weekday rules are interpreted in the calendar's zone; window boundaries are
  converted with `astimezone(UTC)`.
* An **ambiguous** local time (the repeated hour when clocks fall back) resolves with PEP 495
  `fold = 0`, i.e. the **first** occurrence. An interval that starts inside the repeated hour
  therefore starts at its first occurrence.
* A **non-existent** local time (the skipped hour when clocks spring forward) is normalised by the
  `zoneinfo` rules on conversion; a window that would start in the skipped hour contributes no time,
  and a window that spans the gap contributes the shorter elapsed business time. There is **no naive
  local arithmetic anywhere** — no `utcoffset()` subtraction, no `replace()` on a wall-clock value.
* Because business time is computed from UTC instants, a 09:00–17:00 calendar loses or gains an hour
  of *wall-clock* span on DST days exactly as a person working that day would; eight hours of business
  time remains eight hours of business time.
* Covered by unit tests for both directions (a spring-forward day and a fall-back day) and by an
  integration case that crosses a DST boundary with an injected `now`.

### 3.3 Overnight intervals: rejected, with a documented alternative

`22:00–02:00` is **refused by validation**, and the error text explains the supported form:
declare `22:00–24:00` on that weekday and `00:00–02:00` on the following weekday. This was chosen over
"support and document a policy" because a silently accepted wrapping interval is the classic source of
doubled or dropped hours at exactly the boundary where nobody is watching. A night shift is fully
expressible; it just has to be declared unambiguously.

---

## 4. Business-hours SLA evaluation

### 4.1 Modes

| Mode | Elapsed | Deadline | When |
| --- | --- | --- | --- |
| `wall_clock` (Phase 17) | `(end − entered) − paused_seconds` | `entered + target + paused` | Every existing execution (`sla_mode IS NULL`) and every stage with no published calendar |
| `business_hours` | Business seconds inside the pinned calendar's windows, minus the *working* part of the pauses | `add_business_minutes(entered, target + credited_business_minutes)` | Only when a published calendar version is resolved at stage entry |

### 4.1.1 Pause credit is measured in the mode's own unit

The two modes cannot share one credit number, because the units are not interchangeable. Phase 17's
wall-clock `paused_seconds` is a *duration on the wall clock*; a stage measured on a calendar needs the
overlap of that duration with working windows. Review correction P1-A/P1-B therefore adds one nullable
column, `workflow_stage_executions.sla_paused_business_seconds` (migration `0031_sla_automation`), and
keeps the Phase 17 column untouched:

| | `wall_clock` | `business_hours` |
| --- | --- | --- |
| Credit stored | `paused_seconds` | `sla_paused_business_seconds` (`NULL`/`0` for every pre-existing row) |
| Credit unit | seconds | **working seconds** of the paused interval |
| Applied how | subtracted from elapsed, added to the deadline as seconds | subtracted from elapsed business seconds, added to the **business-minute budget** |
| `paused_adjustment_mode` | `wall_clock_seconds` | `business_seconds` |

Worked examples (Mon–Fri 09:00–17:00, 8-business-hour target, stage entered Mon 09:00):

| Pause | Wall clock | Business credit | Deadline |
| --- | --- | --- | --- |
| Mon 12:00 → Mon 13:00 (lunch) | 1 h | 1 h | **Tue 10:00** (not Mon 18:00) — warning Mon 16:00 |
| Fri 17:00 → Mon 09:00 | 64 h | **0 h** | Mon 17:00 unchanged |
| Thu 16:00 → Mon 09:00 with Friday a holiday | 89 h | 1 h | Mon 10:00 |
| two pauses, 30 min + 45 min | 75 min | 75 min | cumulative, one credit each |

Additional rules:

* **Ongoing pauses are evaluated.** `evaluate_execution()` takes the instance's `paused_since` and adds
  `business_seconds_between(pinned_version, paused_since, evaluated_at)`, so a stage that is
  legitimately paused is never warned or escalated for that time — from the dashboard, the instance
  detail, the task list and the worker alike (they share one evaluation).
* **Each closed pause is persisted exactly once**, on resume, through `accumulate_pause_credit`; the
  same helper closes the credit on `paused → blocked` / `paused → cancelled`.
* **Blocked time still counts.** As in Phase 17, only `status = paused` accrues credit. A stage blocked
  while paused finalises the credit for the elapsed part and then stops accruing.
* **The pinned calendar version does the arithmetic**, so republishing a calendar cannot restate what a
  past pause was worth. Historical wall-clock records are never reinterpreted: their column stays
  `NULL` and their stored `due_at` is unchanged.

### 4.2 What is snapshotted at stage entry

`sla_mode`, `sla_target_minutes`, `sla_warning_pct`, `sla_calendar_id`, `sla_calendar_version_id`,
`sla_calendar_sha256`, `sla_timezone`, `due_at`, `sla_warning_at`. `NULL` mode means wall clock, so
Phase 17 rows need no backfill and behave byte-for-byte as before.

### 4.3 The explain payload

`evaluate_sla` returns the state plus the evidence used to reach it:

```json
{
  "state": "warning",
  "mode": "business_hours",
  "requested_mode": "business_hours",
  "degraded": false,
  "degraded_reason": null,
  "target_minutes": 480,
  "warning_pct": 75,
  "elapsed_seconds": 86200,
  "elapsed_business_minutes": 330.0,
  "remaining_business_minutes": 150.0,
  "overdue_business_minutes": 0.0,
  "budget_business_minutes": 480.0,
  "paused_adjustment_seconds": 3600,
  "paused_adjustment_mode": "business_seconds",
  "sla_paused_business_seconds": 3600,
  "pause_credit": {
    "is_paused": false,
    "mode": "business_seconds",
    "completed_wall_clock_seconds": 43200,
    "completed_business_seconds": 3600,
    "ongoing_wall_clock_seconds": 0,
    "ongoing_business_seconds": 0,
    "credited_seconds": 3600,
    "credited_business_minutes": 60,
    "calendar_version_id": "...",
    "applied_to": "elapsed_and_deadline",
    "explain": "one hour of the pause overlapped working hours"
  },
  "calendar": {"id": "...", "version_id": "...", "definition_sha256": "...", "timezone": "Asia/Kabul"},
  "due_at": "2026-11-30T12:30:00+00:00",
  "warning_at": "2026-11-29T09:15:00+00:00",
  "evaluated_at": "2026-11-27T08:00:00+00:00",
  "explain": "330.0 of 480 business minutes used in calendar Asia/Kabul (paused 3600s credited)."
}
```

`degraded` is only `true` when the requested business-hours evaluation cannot be honoured — a
`calendar_version_unavailable` (the pinned version could not be loaded) or
`deadline_horizon_exhausted`. In the first case the snapshotted due date still decides the state, so
the UI never silently shows a wall-clock number as if it were business time.

### 4.4 The four states an operator must be able to tell apart

| Question | Where the answer is |
| --- | --- |
| Is this measured in wall clock or working time? | `sla_mode` / the row's mode chip |
| How much working time is left? | `remaining_business_minutes` (business hours only) |
| Is time paused right now? | instance status `paused` + `pause_credit.is_paused` / `ongoing_*_seconds` (Phase 17 semantics: block time **is** counted, pause time is credited — in working seconds on a calendar stage) |
| Was the target met? | `met` / `missed` for completed attempts, `overdue` for live ones |

---

## 5. Escalation policies

### 5.1 Structure

`escalation_policies` + immutable published `escalation_policy_versions` (canonical JSON + digest),
mirroring the calendar lifecycle (draft → publish → assign, archive/restore, one org default).

```json
{
  "rules": [
    {"trigger": "warning",           "level": 1, "severity": "low",    "recipient_strategy": "assignee",        "offset_minutes": 0},
    {"trigger": "overdue",           "level": 2, "severity": "medium", "recipient_strategy": "project_manager", "offset_minutes": 0},
    {"trigger": "overdue_extension", "level": 3, "severity": "high",   "recipient_strategy": "org_admins",      "offset_minutes": 1440}
  ],
  "notes": "Escalates to the assignee first, then the PM, then administrators after a day."
}
```

### 5.2 Validation

Triggers `warning` / `overdue` / `overdue_extension`; levels 1–10; severities `info`…`critical`;
strategies `assignee` / `project_manager` / `org_admins` / `roles` / `users`; ≤ 25 rules; ≤ 50 users
and ≤ 4 roles per rule; `offset_minutes` 0…525 600, and **positive** for `overdue_extension`.
`(trigger, level)` must be unique inside a policy — the pair is the durable escalation identity.
`roles`/`users` strategies require a non-empty list. The `client` role is rejected at authoring time
(`ESCALATION_POLICY_INVALID`), in addition to being refused at recipient resolution and by
`emit_org_notification` at delivery.

### 5.3 Recipient resolution

Resolved at fire time from the **pinned policy version**: the stage assignee, the project manager,
active organisation administrators, or an explicit role/user list. Every candidate is filtered to
active members of the **owning organisation**. A cross-tenant or client user id is refused when the
policy is authored, and any candidate that fails eligibility at fire time (unknown user, cross-tenant,
client account, inactive) is dropped with its reason stored in the escalation snapshot as
`skipped_recipients`. A rule whose recipients all fail eligibility still records the escalation with
an empty recipient list — so the breach stays visible and auditable — but sends **no** notification
and never falls back to "everyone".

### 5.4 What escalation may and may not do

**May:** write one `sla_escalation_events` row, one in-app `notifications` row per recipient, and one
`audit_events` row — inside the same transaction.

**May not:** advance, complete, approve, skip, assign, unblock, cancel or deliver anything; bypass a
QA gate, an approval, a delivery approval or separation of duties. The worker holds no workflow
mutation code path at all. Acknowledgement and resolution record *who* and *when* plus an optional
note; they do not change the stage.

### 5.5 History and immutability

Each event keeps the policy version, calendar version, trigger, level, severity, recipient strategy,
resolved recipients, `detected_at`, `threshold_at`, `detection_lag_seconds`, the evaluated snapshot and
the worker provenance (`evaluation_run_id`, `lease_attempt`). Publishing a new policy version cannot
rewrite a row raised under the old one; it only permits a **new** escalation identity to fire later.

---

## 6. Explicit recalculation (the only way a live deadline moves)

```
POST /api/v1/sla/stage-executions/{id}/recalculate
{"reason": "Client moved the delivery date to 12 December", "calendar_version_id": "..."}
```

* Administrator only (PMs are refused with a recovery hint); reason ≥ 10 characters.
* Refused for a completed or cancelled attempt — history is not rewritten.
* Refused if the target calendar version is unpublished or belongs to another organisation.
* The audit event carries `{reason, before{…}, after{…}, calendar_id, calendar_version_id}` where
  before/after each contain `sla_mode`, `sla_calendar_id`, `sla_calendar_version_id`,
  `sla_calendar_sha256`, `sla_timezone`, `due_at`, `sla_warning_at`.

---

## 7. The run-once SLA worker

### 7.1 Command

```bash
python -m app.workers.sla_scheduler --once \
    [--batch-size 100] [--max-organisations 0] [--organisation-id <uuid>] \
    [--next-interval-seconds 300]
```

`--once` is **mandatory**: without it the command prints an explanation and exits `2`. It is not
registered in the FastAPI lifespan, is not a daemon, and starts no loop. Exit code `0` when the run's
status is `succeeded`, `1` when it failed, `2` for a missing `--once`.

Stdout is one line of machine-readable truth, e.g.:

```
sla_scheduler run_id=… status=succeeded scanned=12 discovered=3 claimed=3 processed=3 escalated=2
skipped=0 retried=0 failed=0 closed=0 organisations=1 duration_ms=41
```

### 7.2 Lease lifecycle

```
(idle) ──discover──> pending ──claim──> claimed ──process──> idle (next_check_at)
                                   │                     ├─> retried (backoff, attempt+1)
                                   │                     ├─> failed (terminal, attempt ≥ max)
                                   │                     └─> closed (stage finished/cancelled)
                                   └──lease expiry (crash)──> pending again
```

* `sla_evaluation_leases` is unique on `(organisation_id, stage_execution_id)` and carries
  `status`, `attempt_count`, `lease_owner`, `lease_expires_at`, `next_check_at`, `last_error_class`,
  `last_error_at`, `terminal_reason`.
* Claiming selects due leases ordered by `next_check_at` and, on PostgreSQL 16, takes
  `SELECT … FOR UPDATE SKIP LOCKED`, so two concurrent runners get disjoint sets. On SQLite the claim
  is a guarded `UPDATE … WHERE id = ? AND (lease_expires_at IS NULL OR lease_expires_at <= now)` with a
  `rowcount == 1` check — the same compare-and-set discipline Phase 17 uses for `revision`.
* The lease TTL is `TMU_CAT_SLA_WORKER_LEASE_SECONDS` (default 300 s). A runner that dies mid-batch
  leaves an expired lease that the **next** invocation re-claims; nothing is stranded and nothing is
  processed twice, because the escalation identity is a database unique key.
* Retries use exponential backoff from `TMU_CAT_SLA_WORKER_RETRY_BASE_SECONDS` (60 s) capped at
  `…_RETRY_MAX_SECONDS` (3600 s); after `TMU_CAT_SLA_WORKER_MAX_ATTEMPTS` (5) the lease becomes
  `failed` — a **visible terminal state** in `GET /api/v1/sla/worker/health` and the UI, never an
  endless silent retry.
* `last_error_class` is a sanitised exception **class name**; no message body, SQL text, path or
  identifier is stored.

### 7.3 Idempotency

Three database-level constraints, no application-level "already sent?" check as the primary guard:

1. `uq_sla_escalation_identity (stage_execution_id, policy_version_id, trigger, level)` on
   `sla_escalation_events`;
2. the insert is dialect-aware `ON CONFLICT DO NOTHING`, so a duplicate is a no-op rather than an
   exception;
3. the notification and audit rows are written in the **same transaction** as the escalation row, so a
   crash cannot leave an escalation without its notification or a notification without its escalation.

Re-running the worker, running it twice concurrently, or running it on two hosts therefore cannot
duplicate an alert. A test asserts exactly this on PostgreSQL 16 with two concurrent claims.

### 7.4 Run records

`sla_evaluation_runs` stores per-invocation: `worker_id`, `mode`, `status`
(`running`/`succeeded`/`failed`), `batch_size`, `max_organisations`, `scanned`, `discovered`,
`claimed`, `processed`, `skipped`, `escalated`, `retried`, `failed`, `closed`, `error_class`,
`started_at`, `finished_at`, `duration_ms`. `GET /api/v1/sla/worker/runs` is tenant-scoped; the run's
`organisation_id` is `NULL` only for an unscoped multi-organisation pass, and such rows are never
exposed to a tenant.

### 7.5 Health

`GET /api/v1/sla/worker/health` returns `scheduler_provided_by_platform: false`, the exact
`invocation`, `last_run`, `last_successful_run`, `has_ever_run`, `failed_leases`, `due_leases`,
`open_escalations` and a `limitations` array. It reports an absence of runs as an absence — it never
returns a synthetic "healthy" value.

---

## 8. Operating it

### 8.1 Is anything scheduled today?

**No.** On this repository's hosting (`render.yaml`: one Docker web service, `plan: starter`, SQLite on
a 5 GB disk, no cron service) nothing invokes the worker. Consequences, stated plainly:

* On-read SLA states are **always** correct and current — they are computed per request.
* **Notifications do not exist until the command runs.** No warning or overdue alert is emitted by the
  passage of time alone.
* Escalations arrive at the next invocation; `detected_at` − `threshold_at` records the lateness
  (`detection_lag_seconds`), and the UI shows it.
* The dashboard shows "never run" / "stalled" rather than a green tick.

### 8.2 To enable scheduled evaluation (an operational decision, not made here)

1. Provision an external invoker with access to the same database and the application image — a Render
   Cron Job, the platform scheduler of another host, or an operator-run loop.
2. Invoke `python -m app.workers.sla_scheduler --once` every 5–15 minutes. The cadence bounds alert
   lateness; it does not affect correctness.
3. Point it at the **same** `TMU_CAT_DATABASE_URL`. Two databases mean two independent escalation
   histories.
4. Alert on exit code ≠ 0 and on `GET /api/v1/sla/worker/health` → `failed_leases > 0` or
   `has_ever_run == false` while stages are due.
5. Running two invokers concurrently is **safe** (leases + unique identity) and is the recommended
   availability posture if the invoker itself must survive a missed tick.

This phase adds no always-on service, no broker and no paid dependency; the decision and its cost
belong to the operator.

---

## 9. API reference (all org-scoped, all authenticated)

| Area | Endpoints |
| --- | --- |
| Calendars | `/api/v1/sla/calendars` (+ `/reference`, `/{id}`, `/{id}/state`, `/{id}/default`, `/{id}/duplicate`, `/{id}/versions`, `/{id}/versions/{vid}`, `/{id}/versions/{vid}/publish`, `/{id}/assignments`, `/{id}/assignments/clear`) |
| Escalation policies | `/api/v1/sla/escalation-policies` (+ `/{id}`, `/{id}/versions`, `/{id}/versions/{vid}/publish`, `/{id}/state`, `/{id}/default`) |
| Escalations | `GET /api/v1/sla/escalations`, `POST /api/v1/sla/escalations/{id}/acknowledge`, `…/resolve` |
| Evaluations | `GET /api/v1/sla/evaluations` (per-stage history) |
| Recalculation | `POST /api/v1/sla/stage-executions/{id}/recalculate` |
| Worker | `GET /api/v1/sla/worker/health`, `GET /api/v1/sla/worker/runs` |

Every list endpoint paginates (`page`, `page_size`, server-side cap). No endpoint accepts an
organisation id; the organisation always comes from `ActorContext`. Clients are confined to the client
portal boundary and can reach none of these paths. Mutating handlers roll the session back on any
domain error, so a rejected call leaves no partial state, notification or audit row.

---

## 10. Frontend surfaces

| Surface | Contents |
| --- | --- |
| Workflow Operations (`/workflows`) | Business-hours vs wall-clock KPI split, open/unacknowledged escalations, escalation severity ceiling, scheduler last-run/never-run banner, per-row mode chip with time zone and remaining business time |
| SLA Escalations (`/workflows/escalations`) | Worker health card with the "this platform does not run a scheduler" disclaimer and the literal command, escalation table (severity, trigger, recipients, detection lag, state), severity + unacknowledged filters, acknowledge/resolve, policy list, policy authoring form |
| Business Calendars (`/workflows/calendars`) | Calendar list with time zone and default marker, creation form (key, name, IANA zone, working-day checkboxes, publish, make-default), detail with version history, digest, weekly working minutes, holiday/exception counts, publish-new-version, default, archive/restore, template assignment with a required reason |

Accessibility and honesty rules applied: semantic `table` + `caption` markup, `aria-pressed` scope
buttons, labelled inputs (`getByLabelText` in tests), no colour-only state, no productivity ranking, and
no "automated" wording anywhere the worker has not actually run.

---

## 11. Tenant isolation

* Every calendar, version, policy, escalation, evaluation and run query is filtered by
  `organisation_id` from the caller's `ActorContext`; there is no organisation parameter in the API.
* The worker builds an internal `role="system"` context **per organisation it discovered from the
  data**, never from an argument, and its sessions are still org-filtered.
* Escalation recipients are filtered by organisation **and** membership **and** `role != client`.
* `sla_evaluation_runs` rows with a `NULL` organisation (multi-tenant pass header) are excluded from
  every tenant-visible read.
* The worker writes only `sla_*`, `notifications`, `audit_events` — never a workflow transition,
  assignment or document status.

---

## 12. Migration `0031_sla_automation`

* **Additive only:** eleven new tables and six nullable columns on `workflow_stage_executions`
  (`sla_mode`, `sla_calendar_id`, `sla_calendar_version_id`, `sla_calendar_sha256`, `sla_timezone`,
  `sla_warning_at`), plus `evaluation_run_id` (FK, `ON DELETE SET NULL`), `lease_attempt`, and
  `ix_sla_escalation_run`. No existing column is altered, dropped or backfilled.
* **Downgrade fails closed:** the downgrade raises `RuntimeError("Refusing to downgrade migration
  0031 …")` while any escalation event, evaluation run, published calendar version or published
  escalation policy version exists. Operators who truly want to discard that history must do it
  explicitly; the migration will not do it for them.
* Verified: SQLite `base → 0031 → base → 0031` (`scripts/verify_migrations.sh`) and live PostgreSQL 16
  (`backend/tests/postgres`, pinned head + 65-table count).

---

## 13. Test evidence (this branch, exact commands)

| Suite | Command | Result |
| --- | --- | --- |
| Business-time domain | `pytest backend/tests/unit/test_phase18_business_time.py` | **31 passed** |
| Escalation-policy domain | `pytest backend/tests/unit/test_phase18_escalation_policy.py` | **20 passed** |
| End-to-end SLA automation | `pytest backend/tests/integration/test_phase18_sla_automation.py` | **31 passed** |
| PostgreSQL 16 migrations + concurrency | `pytest backend/tests/postgres` | **28 passed** (24 pre-existing + 4 Phase 18) |
| PG16 evidence checker | `python scripts/verify_pg16_migrations.py <junit.xml>` | exit 0, `tests=28 failed=0 skipped=0` |
| Migration chain | `bash scripts/verify_migrations.sh` | `PASSED (head=0031_sla_automation)` |
| Backend, complete | `pytest backend/tests` | **2047 passed, 1 skipped** (527 s) |
| Frontend types | `npx tsc --noEmit` | clean |
| Frontend tests | `npx vitest run` | **109 passed, 3 skipped** (18 files, 1 skipped) |
| Frontend build | `npm run build` | succeeded (1673 modules; 742.74 kB bundle) |
| Lint | `ruff check` on every new/changed Phase 18 module | clean; changed legacy modules unchanged from `main` (main.py 97, models.py 19, config.py 2 pre-existing findings) |

The concurrency, uniqueness, tenant-isolation, downgrade-guard and constraint tests are asserted on a
**live PostgreSQL 16** server (via `pgserver`), not only on SQLite.

---

## 14. Known limitations

1. **No scheduler is provided.** Without an external invocation there are no notifications, no retry
   progression and no terminal-failure surfacing in time — only on-read state. This is the single
   biggest honest caveat of the phase.
2. **Delivery is in-app only.** A "notification" is a row in `notifications`; there is no email, SMS,
   webhook or push transport. If one is added later, the escalation row is already the outbox record.
3. **Overnight intervals are rejected** rather than modelled (§3.3).
4. **Business pause credit is forward-only.** Phase 17 stored only a wall-clock total and the
   transitions, not an interval list, so the working-seconds credit cannot be re-derived for periods
   before this correction. Those rows keep `sla_paused_business_seconds = NULL` (read as `0`) and their
   stored deadlines. New pauses and pauses closed after this release are measured on the pinned
   calendar version exactly.
5. **`overdue_extension` has no upper bound on repeats.** A policy declares distinct `(trigger, level)`
   pairs, but Phase 18 does not chain an unbounded ladder of extensions; each declared level fires
   once per stage/policy-version/trigger.
6. **Multi-organisation passes are unscoped by design.** `--max-organisations` bounds them, and each
   organisation is processed in its own session; the run header itself is tenant-invisible.
7. **No time-zone editing of a published version.** Changing the zone requires a new version — by
   design, because the zone is part of the arithmetic.
8. **`GET /api/v1/sla/evaluations` reports recorded evaluations** (worker passes and recalculations),
   not a per-request audit of every dashboard read; on-read evaluation is intentionally not persisted.

---

## 15. Deployment prerequisites (for whoever deploys this, later)

1. Run `alembic upgrade head` (→ `0031_sla_automation`). Downgrade is refused while SLA history
   exists — deliberate.
2. Optionally create a business calendar, publish it, and assign it to a template. Until then every
   organisation stays on wall-clock SLA and behaves exactly like Phase 17.
3. Decide the invoker for `python -m app.workers.sla_scheduler --once` (§8.2) and alert on its exit
   code and on `failed_leases`.
4. Set the worker environment: `TMU_CAT_SLA_WORKER_BATCH_SIZE`, `_MAX_ATTEMPTS`, `_LEASE_SECONDS`,
   `_RETRY_BASE_SECONDS`, `_RETRY_MAX_SECONDS`, `_NEXT_INTERVAL_SECONDS` if the defaults (100 / 5 /
   300 s / 60 s / 3600 s / 300 s) do not fit.
5. Expect no behaviour change in the request path beyond the new read-only dashboard fields.

**This branch is not deployed. No staging or production configuration was changed, no cron was
created, and no live TMU/ANP system was contacted.**
