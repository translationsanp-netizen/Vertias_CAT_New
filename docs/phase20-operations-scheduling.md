# Phase 20 — Managed Operations Scheduling, Worker Reliability & Run Governance

**Status:** implemented on branch `arena/b184dd36-vertias-cat-new`, pull request open and **unmerged**.
**Base:** `main` @ `9383827e4031ce041197d5b8bac5ac85f065261b` (Phase 19 / PR #59 merged).
**Migration:** `0033_operations_scheduling` (additive, downgrade fail-closed).
**Deployment impact:** none. The approved isolated staging topology — Cloudflare Pages
(`tmu-cat-staging-frontend.pages.dev`), Render Free **Docker** backend
(`vertias-cat-staging-api.onrender.com`), **Neon PostgreSQL** and Cloudflare R2 Standard
(`tmu-cat-staging-artifacts`, prefix `tmu-cat-staging/`) — is used as-is. `render.yaml`, Cloudflare, Neon,
R2 and every external scheduler setting are untouched. No provider is added, purchased or assumed.

---

## 1. Architecture decision record (ADR-20)

### 1.1 Context

Phases 18 and 19 produce two run-once commands:

```bash
python -m app.workers.sla_scheduler --once        # Phase 18: evaluate SLA stages, raise escalations
python -m app.workers.notification_delivery --once # Phase 19: deliver queued notifications
python -m app.workers.operational_cycle --once     # Phase 19: both, in the safe order
```

`operational_cycle` already enforces the ordering that matters: **SLA evaluation first, delivery
second**, so an escalation raised in a pass is deliverable in the same pass. It also takes a leased
compare-and-set row in `operational_job_locks`, so two overlapping cycles cannot both run.

What does not exist is everything around invocation: nobody records *which* invocation was supposed to
happen, *when*, in *which timezone*, whether it was missed, whether it is being retried, or whether the
process that was supposed to invoke it is alive at all. "The cron job is configured" has been
indistinguishable from "the cron job ran", and "the job completed" from "the job did what it claims".

### 1.2 Decision

Add a **durable scheduling and run-governance layer in the same relational database**, driven by an
idempotent, run-once **tick** command. No broker, no Celery, no Redis, no always-on loop, no new paid
service, and no assumption that the approved staging topology (Cloudflare Pages + Render Free Docker + Neon
PostgreSQL + Cloudflare R2) offers cron — it does not.

Four tables (`0033_operations_scheduling`):

| Table | Purpose |
| --- | --- |
| `operations_schedules` | Administrator-owned recurring definitions: cadence, IANA timezone, enabled flag, catch-up policy, retry budget, owning organisation. |
| `schedule_executions` | One durable row per **(schedule, scheduled window)**, with a database-unique constraint. This row *is* the claim, the lease, the attempt ledger and the run record. |
| `scheduler_heartbeats` | One row per tick invocation, per process: proof that a scheduler is actually being invoked (not merely configured). |
| `operations_schedule_events` | Append-only lifecycle evidence (created / updated / enabled / disabled / retried), in addition to the platform-wide `audit_events` rows. |

### 1.3 Why a tick, and why that is still "managed"

A tick is a single bounded invocation:

```
compute due windows → claim each window exactly once → run operational_cycle
                     → record outcome → apply bounded retry/backoff → exit
```

Because claiming is a database-unique insert and the cycle lock is a leased compare-and-set row, the tick
is **idempotent and safe to invoke twice, late, early, or after a crash**. That property is what lets the
platform stay provider-neutral: *anything* that can run a command on a timetable — an operator, a systemd
timer, a CI schedule, a hosted cron — is a valid provider, and none of them is required for correctness.
The tick never loops, never sleeps and never outlives its own bounded batch.

### 1.4 Rejected alternatives

| Alternative | Why rejected |
| --- | --- |
| Celery / Redis / RabbitMQ | New infrastructure the deployment does not run; the platform already has durable rows, leases and compare-and-set locks. A broker would add a second source of truth for "what is due". |
| An always-on worker loop in `lifespan` | Every replica would run cycles; the process cannot be restarted or scaled without duplicating work; and hosting restarts would silently multiply runners. |
| In-process `asyncio` timer in the API | Same duplication problem, plus a request-serving process would be doing background work with no lease, no heartbeat and no run record. |
| Assuming the Render **Free** service provides cron | It does not provide a scheduler for this deployment. Assumed capability is exactly the false claim this phase exists to remove. |
| Storing "next run" as precomputed rows | A precomputed queue drifts after a cadence change and duplicates the window logic. Windows are **derived** from the cadence; only *claimed* windows are stored. |
| A separate notification/SLA subsystem for scheduling | Forbidden by the existing architecture: the tick invokes `operational_cycle`, which is the Phase 19 orchestrator over the Phase 18/19 workers. |

### 1.5 Provider-neutral scheduling abstraction

`app/domain/scheduling.py` exposes a fixed catalogue. Selecting a provider only changes *what the
platform reports and documents* — it never installs, enables or pays for anything.

| Provider key | Kind | Invocation | Available on the approved staging topology? | Cost assumption |
| --- | --- | --- | --- | --- |
| `none` (default) | none | — | n/a | £0. Nothing runs unless an operator invokes a tick. |
| `manual` | operator | `… app.workers.scheduler --once` | yes | £0, paid in operator attention. |
| `external_cron` | external scheduler | same command, invoked by a cron the operator already operates | **`false`** — the approved staging topology (Render **Free** Docker web service) provides no cron, and this phase configures none | depends on the operator's scheduler |
| `systemd_timer` | self-hosted OS timer | same command under a `systemd` unit | **`false`** — only meaningful for a self-hosted install, not for Cloudflare Pages + Render | £0 |
| `platform_scheduler` | managed platform cron | not provisioned | **`null` (unknown)** — would require an explicit purchase decision | would require an explicit purchase decision |

Rules enforced in code and tested:

* the resolved provider must be one of the catalogue keys; an unknown value **fails closed** and is
  reported as `provider_invalid` instead of silently behaving like `none`;
* `provider_configured` is reported **separately** from `provider_verified` (a heartbeat exists inside the
  freshness window) and from `has_ever_run`; it is true only for a **resolvable** provider other than
  `none`, so neither the honest default nor a typo can make the console claim a provider is in place;
* choosing `platform_scheduler` does not create anything; it only records the operator's intent in the
  health payload, with `available: false` until an operator provisions it.

### 1.6 Honesty rules encoded in the API

The health payload answers four different questions with four different fields, so none of them can be
mistaken for another:

| Question | Field | Semantics |
| --- | --- | --- |
| Is a provider configured? | `provider.configured` | a *recognised* provider other than `none` is declared (`none` and unknown names are both `false`) |
| Is anything actually invoking it? | `heartbeat.mode`, `heartbeat.is_dry_run`, `heartbeat.age_seconds` | the most recent invocation and what mode it ran in; a dry run is invocation evidence only |
| Is the scheduler *working*? | `heartbeat.verified`, `heartbeat.last_operational_tick` | a **non-dry-run** tick succeeded inside the freshness window; a dry run can never set this |
| Did the last window happen? | `schedules[].last_execution`, `next_window_at`, `missed_windows` | derived from claimed execution rows, never from a counter |
| Did it deliver? | `schedules[].last_execution.delivery` + notification health | delivery counters come from the Phase 19 ledger, and `unknown`/`unconfirmed` is reported separately from `delivered` |

A run whose SLA step failed is **never** recorded as `succeeded`, and a delivery step that was skipped or
failed is visible in the same record.

---

## 2. Implementation plan (executed in this order)

1. **Domain (`app/domain/scheduling.py`)** — cadence arithmetic, IANA timezone and DST handling, window
   keys, retry backoff, provider catalogue. Pure functions, no database, no clock of its own.
2. **Schema (`0033_operations_scheduling`)** — four tables, the unique `(schedule_id, window_key)` claim
   constraint, status/cadence CHECK constraints, indexes, fail-closed downgrade.
3. **Service (`app/services/schedule_service.py`)** — administrator CRUD with audit, tenant scoping,
   tick runner (`run_tick`), bounded retry/backoff, stale-run recovery, missed-window detection,
   heartbeat, health payload.
4. **CLI (`app/workers/scheduler.py`)** — `--once`, `--organisation-id`, `--json`, `--dry-run`,
   exit codes `0/1/2/3`.
5. **API (`app/api/operations_routes.py`)** — `/api/v1/operations/scheduling/*` read + admin write,
   literal paths first, tenant-scoped 404s, audited operator actions.
6. **Frontend** — `OperationsSchedulingView`, API client methods, types, tests; route
   `/admin/operations-scheduling`.
7. **Tests** — unit (cadence/DST/backoff/providers), integration (tick, duplicates, overlap, misses,
   retries, crash recovery, RBAC, tenant isolation, audit, SLA-before-delivery, failed-first-step),
   PostgreSQL 16 (exactly one execution per window under concurrency), frontend.
8. **Docs** — this ADR, `phase20-operations-runbook.md`, roadmap update, migration verification scripts.

---

## 3. Data model

### 3.1 `operations_schedules`

`id`, `organisation_id` (NOT NULL — a schedule is always tenant-owned), `schedule_key` (unique per
organisation), `name`, `description`, `cadence` (`interval` | `daily`), `interval_minutes`,
`daily_at` (`HH:MM`), `weekdays` (CSV of `0`–`6`, empty = every day), `timezone` (IANA), `anchor_at`
(UTC instant the interval cadence is measured from), `enabled`, `catch_up_policy` (`skip` | `run_once`),
`grace_seconds`, `max_catchup_hours`, `max_attempts`, `retry_base_seconds`, `retry_max_seconds`,
`cycle_batch_size`, `created_by_id`, `updated_by_id`, `created_at`, `updated_at`, `disabled_at`,
`disabled_by_id`, `last_enabled_at`, `version`.

No secret, address or message content is stored here. `version` increments on every administrative
change and is what makes an execution attributable to the definition it ran under.

### 3.2 `schedule_executions`

`id`, `organisation_id`, `schedule_id`, `schedule_version`, `window_key`, `window_start_at`,
`scheduled_for`, `trigger` (`scheduled` | `catch_up` | `operator_retry`), `status`
(`claimed` | `running` | `succeeded` | `failed` | `abandoned` | `skipped_overlap` | `missed`),
`attempt_count`, `max_attempts`, `next_attempt_at`, `lease_owner`, `lease_expires_at`, `started_at`,
`finished_at`, `duration_ms`, `exit_code`, `error_class`, `sla_status`, `delivery_status`,
`sla_summary_json`, `delivery_summary_json`, `heartbeat_id`, `created_at`, `updated_at`.

Uniqueness: **`UNIQUE (schedule_id, window_key)`**. That single constraint is the exactly-one-execution-per-
window guarantee, on both SQLite and PostgreSQL 16; it is what the concurrency test exercises with two
real connections.

### 3.3 `scheduler_heartbeats`

`id`, `organisation_id` (NULL = all organisations), `worker_id`, `provider`, `mode`, `status`
(`running` | `succeeded` | `failed` | `skipped_locked`), `schedules_evaluated`, `executions_claimed`,
`executions_completed`, `executions_failed`, `executions_deferred`, `missed_windows`,
`stale_recovered`, `due_windows`, `error_class`, `started_at`, `finished_at`, `duration_ms`.

### 3.4 `operations_schedule_events`

`id`, `organisation_id`, `schedule_id` (nullable for schedule-independent events), `event_type`,
`actor_id` (nullable for worker events), `actor_role`, `summary`, `metadata_json`, `created_at`.
Append-only: no update or delete path exists in the service.

### 3.5 Tick summary (the JSON the worker prints)

`worker_id`, `provider`, `status`, `exit_code`, `dry_run`, `started_at`, `finished_at`,
`heartbeat_id`, `schedules_evaluated`, `due_windows`, `executions_claimed`, `executions_completed`,
`executions_failed`, `executions_deferred`, `missed_windows`, `stale_recovered`, `recovered_executions`,
`executions[]`, `schedule_errors[]`, `provider_problem`, `note`, `scheduler_installed_by_platform`, and the
scope-lock fields described in §11: `lock_key`, `lock_acquired`, `lock_released`, `lock_ttl_seconds`,
`lock_renewal_seconds`, `tick_lock_renewals`, `tick_lock_lost`, `locks_held`, `scopes`, `scopes_deferred`,
`scopes_released`, `scope_lost`.

---

## 4. Window and cadence semantics

### 4.1 Interval cadence

Windows are `anchor_at + k × interval_minutes` in UTC. The window key is the UTC bucket start
(`i:<ISO-8601 Z>`), so the cadence is immune to DST: "every 15 minutes" really is every 15 minutes.

### 4.2 Daily cadence (timezone-aware)

A window is a **local calendar date** in the schedule's IANA timezone, at `daily_at`, restricted to the
`weekdays` mask. The key is `d:<local-date>`, so:

* **DST spring-forward** (a wall-clock time that does not exist, e.g. 02:30 in `Europe/Berlin` on the
  transition day): the occurrence resolves to the first valid instant at or after the nominal local time.
  It still happens exactly once, and the key is still the local date.
* **DST fall-back** (a wall-clock time that occurs twice): the **first** occurrence (fold 0) is used, and
  the single local-date key guarantees the second occurrence cannot produce a second run.
* A timezone change (e.g. the operator edits `Europe/Berlin` → `Asia/Kabul`) changes future windows only;
  past execution rows keep their original window keys and remain attributable to `schedule_version`.

### 4.3 Due, missed and catch-up

For an enabled schedule at instant *now*:

* **due** — the newest window with `window_start_at <= now` that has no execution row and whose lateness
  is within `grace_seconds` + `max_catchup_hours`;
* **missed** — any window with `window_start_at + grace_seconds <= now` and no execution row, counted (not
  silently invented) by the health payload;
* **catch-up** — with `catch_up_policy = run_once`, the tick claims **at most one** missed window per
  schedule per tick (the newest), never a burst. With `skip`, missed windows are reported and left
  unexecuted, and operators can see exactly how many were skipped.

Windows older than `max_catchup_hours` are never claimed: a three-week outage must not produce three weeks
of cycles at once.

### 4.4 Overlap

Two independent guards, both already part of the platform:

1. the tick acquires an organisation-scoped leased row in `operational_job_locks`
   (`scheduler:<organisation_id>`), so two ticks cannot evaluate the same tenant concurrently;
2. `operational_cycle` itself keeps its own `operational_cycle:<organisation_id>` lock, so even a tick
   that somehow overlapped another cycle cannot run two cycles at once;
3. the tick refuses to claim a new window for a schedule that already has a **live** execution
   (`status IN ('claimed','running')` and `lease_expires_at > now`), recording `skipped_overlap` instead.

---

## 5. Retry, backoff and crash recovery

* An execution attempt increments `attempt_count` before the cycle starts (write-ahead), so an attempt
  that dies is visible rather than invisible.
* A failure records `error_class`, `exit_code` and the per-step statuses, then sets `next_attempt_at`
  using exponential backoff with bounded jitter (`retry_base_seconds × 2^(n-1)`, capped at
  `retry_max_seconds`).
* When `attempt_count >= max_attempts` the execution is terminal `failed`; it is **never** silently
  retried again, and the API refuses an operator retry without an admin role and a written reason.
* **Stale runs.** A `running` execution whose `lease_expires_at <= now` is marked `abandoned`
  (`error_class = worker_abandoned`) and re-queued if attempts remain. This is safe — and the reason it is
  safe is the whole point of Phase 18/19 — because the underlying workers are lease-based and idempotent:
  the SLA worker re-claims per-stage leases and the delivery worker claims per-delivery rows, so re-running
  a cycle cannot double-escalate or double-send. The scheduler adds attempt accounting and evidence, it
  does not weaken those guarantees.
* **Graceful shutdown.** The tick finishes its current bounded batch and records the outcome; there is no
  signal handler that could leave a `running` row without a lease. A process killed outright leaves the
  lease to expire, which is exactly the recovery path above.
* Retries reuse the **same** execution row (same window key), so a retried window can never become a
  second execution.

---

## 6. Security model

| Capability | Roles |
| --- | --- |
| Read scheduling status, executions, health, providers | `admin`, `pm` (`platform_admin` included) |
| Create / edit / enable / disable a schedule | `admin` only, with a written reason on every change |
| Operator retry of a failed execution | `admin` only, with a written reason, audited |
| Anything at all | `client` accounts are refused explicitly, not merely by path prefix |

* Every query is scoped by the actor's `organisation_id`; an id from another tenant returns the same
  `404` as a non-existent id (no existence oracle).
* Schedule changes write an `audit_events` row **and** an `operations_schedule_events` row, with
  before/after values for cadence, timezone, enabled state and retry policy.
* No secret is read, stored or returned: the scheduler executes the existing cycle command, whose SMTP
  credentials live only in the process environment. Error classes are sanitised tokens, never exception
  text.
* The tick is a command, not an HTTP endpoint: no request path can invoke a cycle, so there is no
  unauthenticated or CSRF-reachable execution surface.

---

## 7. Operational model (summary — see runbook)

```
# The only supported invocation. Run it as often as your provider allows (e.g. every 5 minutes).
python -m app.workers.scheduler --once

# Dry run: report what would be claimed, claim nothing.
python -m app.workers.scheduler --once --dry-run --json
```

Exit codes: `0` tick completed (including "nothing due"), `1` a step failed or the tick failed,
`2` misuse (no `--once`), `3` another tick holds the organisation lock and this invocation did nothing.

**Configured is not running.** Until a heartbeat row exists inside the freshness window, the health
payload reports `heartbeat.is_fresh = false` and the dashboard says so in words. Nothing in this phase
claims that the platform itself schedules anything.

---

## 8. Limitations, stated plainly

* **No scheduler is installed by this phase.** The tick must be invoked by an operator or by an external
  scheduler the operator already runs. `render.yaml` is unchanged, the approved staging topology
  (Cloudflare Pages + Render Free Docker + Neon PostgreSQL + Cloudflare R2) is not assumed to provide cron,
  and no Cloudflare Cron Trigger, Render Cron Job, systemd timer or paid scheduler was added.
* **Resolution is bounded by the invocation interval.** A tick every 15 minutes cannot deliver an
  escalation faster than 15 minutes; the minimum interval is 1 minute and the recommended production
  cadence is documented, not enforced.
* **Missed windows are reported, not backfilled wholesale.** `run_once` catch-up claims at most one window
  per schedule per tick, by design: a long outage must not produce a storm of cycles.
* **A retried execution is a retried cycle, not a retried email.** Delivery-level retry semantics remain
  those of Phase 19 (bounded attempts, `unknown` for ambiguous acceptance, never auto-resend).
* **Heartbeat freshness is a property of the row, not of the host.** A scheduler that is configured but
  whose host is dead is visible only through a stale heartbeat, which is why the dashboard reports the age
  in seconds rather than a boolean alone.
* **Email stays configuration-dependent.** Phase 20 does not configure SMTP and cannot make email
  operational.

---

## 9. Implementation notes — what the tests changed

Three defects were found by the suites written for this phase and fixed before the phase was reported
complete. They are recorded because each one was a silent lie in a different layer.

1. **An invalid cadence was a 500, not a refusal.** `create_schedule` and `update_schedule` let
   `ScheduleSpecError` escape, so a bad timezone produced an unhandled server error instead of
   `422 OPERATIONS_SCHEDULE_INVALID` with `diagnostics.problems`. Both paths now translate it, and a
   refused change stores nothing.
2. **Retry claims failed on SQLite with `TypeError`.** The atomic retry `UPDATE` was ORM-enabled, so
   SQLAlchemy's `evaluate` strategy compared a naive `next_attempt_at` (as SQLite returns it) with an
   aware `now` in Python before the statement reached the database. The statement now runs with
   `synchronize_session=False`; the database is the authority and the caller re-reads the row.
3. **A tick lost its work on PostgreSQL with `DetachedInstanceError`.** ORM instances were carried across
   session boundaries after a commit, which expires them; on SQLite a single-window tick happened to hide
   it, whereas the PG16 suite failed immediately. The execution phase now uses a plain
   `_ClaimedWindow` snapshot, and `_finalise_execution` returns a dict rather than an expired row.

The same suites also added two guarantees that are easy to get wrong and are now pinned by tests: health
never reports an unrecognised provider as configured, and a schedule state is `missed`/`failing` rather
than `idle` whenever the evidence says so.

---

## 10. Reliability corrections after review (execution leases, recovery, dry runs, transport)

Four defects were found in review of the first implementation and are corrected here. Each one is a case
where the code claimed more than it could prove, so each is pinned by a regression test rather than a
comment.

### 10.1 Leases started at claim time, for the whole batch

The first implementation planned *and claimed* every due window in one pass, then executed them in
sequence. Every lease was therefore stamped at `t0`, while the last window might only start at `t0 + n ×
cycle_duration`. A tick that took longer than one lease per cycle left later windows with an expired lease
before they had done anything — so another tick could legitimately recover (abandon) a window that was
merely queued, and the attempt budget would be spent on work that never started.

**Correction — planning is read-only, claims are just-in-time.**

1. A planning pass decides which windows *would* run (bounded by `--max-windows`) and writes nothing: no
   execution row, no lease, no counter.
2. Each planned window is claimed immediately before its cycle starts, so `started_at ≈ claim time` and
   the full lease covers execution.
3. A window that is actually executing renews its own lease from a keeper thread every
   `clamp(lease_seconds / 3, 5s, 300s)`, using an owner-fenced conditional `UPDATE`. A cycle longer than one
   lease stays live for as long as it runs, and losing ownership is recorded (`lease_renewals_lost`) rather
   than fought over.
4. Recovery is fenced both ways: it can only move rows that are still live and still expired, and a row
   that renews or finishes first is left alone.

Net effect: **a window waiting in the batch holds no lease to expire**, because it is not claimed yet.

### 10.2 Recovery ran outside the scope lock and was not conditional

Recovery used to run before the per-scope lock was acquired, and it read candidate rows and then mutated
them in Python (`row.status = abandoned`) with no re-check. Two invocations could both decide the same row
was stale and both write `execution_abandoned` evidence; a worker that finished between the read and the
write could be marked abandoned after succeeding.

**Correction — inside the lock, one conditional statement per row, evidence only from `RETURNING`.**

* Recovery now runs **after** the per-scope lock is taken. A tick that cannot take the lock recovers
  nothing (`skipped_locked`) and says so; the holder owns the scope's recovery.
* `recover_execution()` performs
  `UPDATE … WHERE id = :id AND status IN ('claimed','running') AND lease_expires_at IS NOT NULL AND lease_expires_at <= :now … RETURNING …`.
  The predicate is re-evaluated by the database (PostgreSQL `READ COMMITTED`), so a row that changed in the
  meantime matches zero rows.
* The `execution_abandoned` event is emitted only for the row the `RETURNING` clause actually returned.
  No transition, no evidence — and `summary.stale_recovered`/`summary.recovered_executions` report exactly
  what this invocation did.

### 10.3 A dry run looked like a healthy worker

A successful dry run wrote a `succeeded` heartbeat, and health treated any recent `succeeded` heartbeat as
verified — so running `--dry-run` made the platform look operational while nothing had been claimed.

**Correction — mode is part of the evidence.**

* A dry run still takes the scope gate key while it plans and still writes a heartbeat, now explicitly
  `mode=dry_run`. Invocation evidence is preserved: something really did run. It is **non-mutating, not
  side-effect free**: because it holds the gate, it can temporarily exclude a concurrent invocation on the
  same scope (§12).
* `heartbeat.verified` (and therefore `provider.verified`) is computed **only** from non-dry-run
  heartbeats. `heartbeat` also exposes `mode`, `is_dry_run`, `has_operational_tick`,
  `operational_age_seconds` and `last_operational_tick`, and `last` carries its own `mode`/`is_dry_run`.
* Guidance gains a dedicated line when the most recent invocation was a dry run, and the console shows a
  warning banner plus a "Not verified" line instead of a green state.

A dry run also no longer downgrades an established healthy state: if a real tick verified the worker 30
seconds ago, a dry run afterwards still reports `verified: true` (with `mode=dry_run` naming the newest
invocation). It neither verifies nor un-verifies.

### 10.4 The injected transport was dropped

`_execute_cycle()` accepted a `transport` argument and then called `operational_cycle.run_cycle()` without
it, so every scheduled cycle silently constructed a fresh transport from settings. Tests that injected a
capture transport were passing only because they asserted on summaries, not on the transport.

**Correction.** The supplied transport is forwarded to `run_cycle()` (which already forwarded it to
`notification_worker.run_once()`), and a regression test proves the *exact object* reaches the worker and
is the one that actually sends a queued email — asserted through `InMemoryEmailTransport.sent`, not through
a mock counting calls.

### 10.5 What did not change

The database-enforced guarantee (`UNIQUE (schedule_id, window_key)`), the per-scope lock, the Phase 19
cycle and its SLA-before-delivery ordering, tenant isolation, RBAC, audit/event evidence, the fail-closed
downgrade and the migration itself are untouched. The corrections changed *when* a lease is written, *how*
a stale row is transitioned, *what* a heartbeat may prove, and *whether* a transport is forwarded.

---

## 11. Scope locking: one lease per scope, renewed for the whole tick (follow-up review)

Section 10 fixed *execution* leases. This section fixes the **tick** lock, which had the same shape of
defect one level up: it was acquired with a fixed TTL and never renewed, and the key layout let a global
tick and a tenant tick overlap.

### 11.1 The lock is now renewed for the complete tick lifecycle

`operational_job_locks` is a lease table (`acquired_at`, `expires_at`, `released_at`), so a lock with a
fixed TTL is a lock that *expires while its owner is still working* if the owner runs longer than the TTL.
A tick with many windows, or with cycles slower than expected, is exactly such an owner: another invocation
would take the scope while the first tick was still recovering, planning and claiming in it. Both would
then believe they were the scope owner, which is the situation the lock exists to prevent.

The fix has three parts, and all three are needed:

1. **Owner-fenced conditional renewal on a live lease** — `operational_cycle.renew_lock()` is a single
   statement:

   ```sql
   UPDATE operational_job_locks SET expires_at = :now + :ttl
    WHERE lock_key = :key AND owner = :owner
      AND released_at IS NULL AND acquired_at <= :now
      AND expires_at > :now              -- the lease must still be live
   RETURNING *  -- rowcount == 1 means "still mine"
   ```

   `owner = :owner` is the fence: an owner whose lease was taken over can never extend it, and
   `released_at IS NULL` means a released lock is never renewed back into existence. `acquired_at <= :now`
   keeps the deadline monotonic, so the `expires_at >= acquired_at` check constraint cannot be violated by
   a clock that stepped backwards. **`expires_at > :now` is what makes expiry mean something**: without it
   a process paused past its TTL could resume and renew the dead lease whenever no challenger had already
   taken the row — resurrection of an expired lock, and ownership ending "when the TTL does" would only be
   true by luck of scheduling. With it, an expired lease is never renewable, by anyone, ever: the owner
   column matching is not enough.
2. **A keeper thread for the whole tick** — `_ScopeLocks.start_keeper()` renews the whole held set every
   `clamp(ttl / 3, 5 s, 300 s)`, so a long tick keeps its scope for as long as it is alive.
3. **A renewal immediately before every claim** — `_run_tick_body()` renews before claiming each window,
   not just "we took the lock at the start". If the renewal is refused the tick marks `scope_lost`, returns
   **failed** with `error_class=scope_lock_lost`, and claims nothing further: the invocation that owns the
   scope now finishes the work. A tick never claims under a lock it does not hold.

Release is owner-fenced too (`release_lock` matches on `owner`), so a tick that lost its scope cannot
release or overwrite the later owner's row — `summary.lock_released` and `summary.tick_lock_lost` report
exactly which keys were released and which were lost.

**What this does not claim**: renewal is a *lease extension*, not a distributed fence over the whole
database. If a tick's process is frozen for longer than the TTL, its lease genuinely expires — and, because
renewal requires a live lease, it cannot take the lease back either. Any later invocation may acquire the
scope, and the frozen tick discovers the loss at its next renewal attempt and stops
(`error_class=scope_lock_lost`). Bounded by the TTL, never unbounded, and never resurrectable.

Expiry is checked by the database, not by the application: the predicate is part of the same conditional
`UPDATE`, so it holds under concurrency and on both supported engines (SQLite for the fast suites,
PostgreSQL 16 for the evidence). `_ScopeLocks` propagates a refusal as a lost scope — the key joins `lost`,
is never renewed again, is never re-acquired by that instance, and is not released (the row belongs to
nobody, or to a later owner, and is left alone for the next invocation to lease).

### 11.2 Global and tenant ticks: exclusion per scope, not global serialisation

The old layout created `scheduler:all` for a global tick and `scheduler:<org>` for a tenant tick. Those are
different rows, so a global tick and a tenant tick could work the **same organisation** at the same time: it
could claim the same window (harmless, the unique constraint stops it) and, worse, both could run recovery
for that organisation (not harmless — that is a decision about another worker's lease).

The final layout is one key per *scope of work*, and the lock is taken for exactly the scope being touched:

| Invocation | Keys held |
| --- | --- |
| Tenant tick (`--organisation-id X`) | `scheduler:X` |
| Global tick (no organisation) | `scheduler:all` (gate), **plus** `scheduler:X` for each organisation it is working, in sorted order |

* `scheduler:all` is a **gate between global ticks**: two global invocations exclude each other, so the
  scope of a global tick is never split between two processes.
* `scheduler:X` is the **scope guard**: whoever holds it does organisation X's recovery, planning and
  claiming, and nobody else touches X. That is what makes global-vs-tenant exclusion hold *in both
  directions*, without a schema change and without an unbounded set of acquisitions.
* Two tenants still tick in parallel: tenant A holding `scheduler:A` never blocks tenant B, and the gate is
  not taken by tenant ticks at all.

A global tick that cannot take an organisation's key **defers that organisation entirely** — it does not
plan it, claim it, or recover its executions — and records it in `summary.scopes_deferred`. That is why
`scopes_deferred` is the field to read when a global tick reports less work than expected: a tenant tick was
working that organisation, which is the correct division of labour, not an error.

Consequence for operators: a global tick and a tenant tick for the same organisation do not queue, they
*defer*. The deferred side finishes its pass and reports `scopes_deferred`/`skipped_locked`; it does not
retry within the same invocation. The next tick picks the scope up normally.

### 11.3 Why this is safe even if the lock were lost

The lock is not the correctness guarantee, and the design does not pretend it is. Correctness rests on:

* `UNIQUE (schedule_id, window_key)` — a second execution row for a window is impossible;
* conditional claims (`UPDATE … WHERE status … RETURNING`) — one winner, no read-then-write;
* conditional, fenced recovery (`status IN ('claimed','running') AND lease_expires_at <= now`) — a live
  lease is never stolen, and evidence is only written for a row that actually transitioned;
* execution leases with their own keeper — a running cycle is not recovered underneath itself.

The lock prevents *wasted duplicate work and competing recovery decisions*; the database constraints
prevent *duplicate state*. Both are tested.

### 11.4 Tests added for §11

Integration (SQLite, deterministic virtual clock): tick outliving its TTL keeps the scope and refuses a
concurrent tick; a stale owner can neither renew nor release a lock a later owner took; a tick that loses
its scope stops claiming and reports `scope_lock_lost`; global-tick-defers-tenant; tenant-vs-global; one
busy tenant does not serialise another.

PostgreSQL 16: `renew_lock` owner fencing (renew, refusal, takeover, released-lock resurrection);
a renewed tick lock keeps a concurrent tick out across two real connections, with the clock advanced in
10 s steps across a 30 s lease (each step waited on, so the renewal is observed rather than assumed);
global-vs-tenant deferral with an abandoned execution that the global tick must *not* recover; tenant
refusal for a scope a global tick holds; and a true race where both invocations run at once and produce one
row, one recovery and one abandonment event.

**Expiry is never resurrectable** (§11.1) has its own evidence on both engines: an owner past its deadline is
refused however long it waits and however empty the field is, the row is left byte-for-byte unchanged, and the
boundary is real (one second before the deadline a renewal still succeeds). PostgreSQL 16 additionally races
the paused owner's renewal against a challenger's acquisition at the same instant: whichever statement runs
first, exactly one live owner remains and the dead lease is never revived. At tick level, a tick whose scope
lease expired mid-run reports `failed`/`scope_lock_lost`, claims no further window, leaves the dead lease
unextended and unreleased, and the next invocation acquires the scope normally.

---

## 12. A dry run is operationally non-mutating (follow-up review)

A dry run is a **preview of the plan**, not a rehearsal. The first implementation planned correctly (no
claims) but still ran recovery, which mutates: it would abandon an expired execution, requeue it, write an
`execution_abandoned` event and, with attempts remaining, make it due again. Nothing about that is
"dry". Now:

| Dry run behaviour | Guarantee |
| --- | --- |
| Recovery | **Not run.** An expired execution keeps its status, lease owner, lease deadline, attempt count, `next_attempt_at`, `finished_at`, `error_class` and its event history |
| Claiming | Not run. Planned windows are listed with `claimed=false`, `reason="dry_run"` |
| Cycle | Not run. No SLA evaluation, no delivery, no transport use |
| Events | None written |
| Heartbeat | Written, `mode=dry_run` — evidence of a *dry-run invocation*, nothing more |
| Health | `has_ever_run` becomes `true`; `verified`, `is_fresh` and `provider.verified` stay `false` unless a real tick already verified them |

**Does a dry run need the lock?** Yes — and it is honest about what that costs. A dry run takes the scope's
gate key for the duration of its planning pass so that the plan it reports is a coherent snapshot rather
than a mix of two different moments. Because it holds that key:

* a concurrent **global** tick reports `skipped_locked` while a dry run is planning;
* a concurrent **tenant** tick for the same organisation is *not* blocked by the gate alone, but may find
  `scheduler:X` busy if a dry run took it — the dry run takes only the gate, so in practice tenant ticks are
  unaffected.

So the accurate statement is: **a dry run can temporarily exclude a concurrent global invocation.** It
cannot corrupt anything, it cannot claim work, and it releases the key in its `finally` block; but it is not
free of side effects on scheduling. It is also *not* a health check — see §10.3.

### 12.1 Tests added for §12

Integration: an expired execution's full row and event history are byte-identical before and after a dry run
(and the next *real* tick does recover it, proving the dry run did not rather than could not); a dry run
refused by a held gate reports `skipped_locked` with a `mode=dry_run` heartbeat. PostgreSQL 16: the same
immutability proof plus "no cycle ran" and the labelled heartbeat.
