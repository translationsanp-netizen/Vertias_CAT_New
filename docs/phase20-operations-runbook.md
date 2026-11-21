# Phase 20 — Managed Operations Scheduling: operator runbook

**Feature:** managed operations scheduling, run governance and worker reliability.
**Migration:** `0033_operations_scheduling` (additive; `0032_notification_delivery` → `0033_operations_scheduling`), downgrade fails closed.
**Command:** `python -m app.workers.scheduler --once`
**Design and decisions:** [`docs/phase20-operations-scheduling.md`](phase20-operations-scheduling.md).

This runbook is written for the person who has to answer, from evidence, three questions that were
previously unanswerable:

1. *What was supposed to run, and when?* — a schedule row plus derived windows.
2. *Did it run?* — one `schedule_executions` row per `(schedule, window)`, plus a `scheduler_heartbeats` row per tick.
3. *If it did not run, why?* — the execution row's `status`, `error_class`, `attempt_count`, `next_attempt_at`, and the append-only event stream.

---

## 1. What this phase does — and does not do

| Does | Does not |
| --- | --- |
| Stores cadence definitions (interval or daily + IANA timezone) per organisation, with audit before/after | Install, purchase or enable any scheduler |
| Derives windows from the definition on every tick (no future-run queue that can drift after an edit) | Guess what a window "should" have done when the process was never invoked |
| Claims each window exactly once, enforced by `UNIQUE (schedule_id, window_key)` | Provide exactly-once *delivery* (Phase 19 remains at-least-once by design) |
| Runs the existing Phase 19 cycle: SLA evaluation **then** notification delivery | Re-implement SLA evaluation, escalation, notification or audit |
| Records per-step truth (`sla_status`, `delivery_status`, `exit_code`, `error_class`) | Report a failed first step as a completed cycle |
| Retries failed windows with a bounded, jittered backoff on the same row | Create a second execution row for a window |
| Recovers a dead worker's lease as `abandoned` evidence and requeues only while attempts remain | Silently re-run a window that may already have partially executed |
| Reports missed windows (inside `max_catchup_hours`) without inventing runs | Backfill a backlog of runs that never happened |
| Writes a heartbeat on every invocation | Claim that a configured provider is a running provider |

The default provider is `none` and it reports `configured: false`. **Nothing on the approved staging topology
runs this command**, and Phase 20 installs no scheduler (no Render Cron Job, no Cloudflare Cron Trigger, no
paid scheduler). A schedule that is created, enabled and "idle" will report missed windows until something
invokes the tick.

---

## 2. Current hosting facts (unchanged by this phase)

> Note on scope: the repository's `render.yaml` still describes a **legacy single-service profile** — one
> Docker web service with a mounted SQLite data disk. That file is **not** modified by this phase and is
> **not** the approved staging topology. The table below states the approved isolated staging architecture,
> in which the container filesystem is ephemeral and durable state lives in Neon PostgreSQL + Cloudflare R2.

The **approved isolated staging architecture** is Cloudflare Pages + Render (Docker, free) + Neon PostgreSQL +
Cloudflare R2. Phase 20 was written against exactly this topology and **changes none of it**.

| Component | Approved staging value | Consequence for this phase |
| --- | --- | --- |
| Frontend | Cloudflare Pages (`tmu-cat-staging-frontend.pages.dev`), Free plan | Static SPA only; it never hosts the tick. The scheduling console is a normal admin page behind the API |
| Backend | Render **Docker** web service (`vertias-cat-staging-api.onrender.com`), **Free** plan | **The web service can spin down after inactivity**, and its **container filesystem is ephemeral** — there is no persistent disk. Nothing here should be read as an always-running or stateful process: the first request after idle is slow (cold start), and anything written to the container is lost on restart. Durable state lives in Neon and R2, never on the container |
| Database | **Neon PostgreSQL** (dedicated `tmu-cat-staging` project) | The authoritative store for schedules, executions, heartbeats and lock rows. Multi-writer, so the leases and conditional updates in this phase are the ones that matter |
| Artifact storage | **Cloudflare R2** Standard bucket `tmu-cat-staging-artifacts`, prefix `tmu-cat-staging/` | Document/export bytes only. Phase 20 stores no artifacts |
| Scheduler on the host | **none installed** | `provider = none` remains the truthful default; nothing runs unless a human invokes the tick |
| `render.yaml`, Cloudflare, Neon, R2 and deployment config | **not modified by this phase** | No infrastructure write, no service purchased, no plan changed |

Two consequences worth stating explicitly, because they are easy to assume away:

* **Free tier ≠ cron.** The Render Free plan does not provide a scheduler for this deployment, and Phase 20
  does not add one (no Render Cron Job, no Cloudflare Cron Trigger, no systemd timer, no paid scheduler).
  Nothing in this phase may be read as "a cron now exists".
* **Ephemeral disk + spin-down.** SQLite is a *local development* convenience, never the staging database:
  a container that can be recycled and a filesystem that does not persist cannot be authoritative. Neon is.
  The same reasoning is why this phase installs no in-process loop or timer: a process that may already be
  asleep cannot be relied on to schedule anything, and a container that can be recycled cannot hold a
  schedule in memory.

The provider catalogue (`GET /api/v1/operations/scheduling/providers`) states this per option:

| Provider | `available_on_current_hosting` | Cost assumption | What it means |
| --- | --- | --- | --- |
| `none` (default) | `true` | £0 — nothing is invoked | Windows accumulate as *missed*; nothing pretends otherwise |
| `manual` | `true` | £0 — operator runs the command | Fine for evaluation and low-volume use; a human is the scheduler |
| `external_cron` | `false` | Depends on a publisher or host you already pay for | The operator owns the crontab/trigger entry; this repository installs nothing |
| `systemd_timer` | `false` | £0 — self-hosted only | Not provisioned; only correct on a host you control (not the approved staging topology) |
| `platform_scheduler` | `null` (unknown) | Would require **purchasing** a scheduler add-on | Unknown availability is reported as unknown, never as available |

> **Do not** set `TMU_CAT_OPERATIONS_SCHEDULING_PROVIDER` to a provider you have not actually
> provisioned. It changes only what the platform *reports*; it does not start anything, and a wrong value
> is a false claim in the UI.
>
> **Do not** run ticks against staging as part of this phase's acceptance. Every command in §3 is documented
> for the operator but is **not** authorised here: this phase performed no staging or production write, no
> deployment, and no scheduler configuration.

---

## 3. Everyday operation

### 3.1 Confirm the truth first

```
GET /api/v1/operations/scheduling/health          (admin, pm)
```

Read the fields in this order — each answers a different question:

| Field | Question | How to read it |
| --- | --- | --- |
| `provider.configured` | Is a provider *declared*? | `false` for `none` and for an unrecognised name (fail-closed) |
| `provider.problem` | Is the declared name valid? | Non-empty ⇒ nothing is assumed; no tick can run until corrected |
| `provider.available_on_current_hosting` | Can that provider run here? | `false` ⇒ it must be provisioned elsewhere (`null` ⇒ unknown, stated as unknown) |
| `heartbeat.has_ever_run` | Has anything ever been invoked? | `false` ⇒ no tick has ever run for this organisation. A **dry run counts here** — it proves the command ran |
| `heartbeat.mode` / `is_dry_run` | What kind of invocation was the last one? | `once` = a real tick; `dry_run` = it claimed and executed nothing |
| `heartbeat.verified` | Is the scheduler *working*? | `true` **only** for a non-dry-run tick that succeeded inside the freshness window. Never set by a dry run |
| `heartbeat.last_operational_tick` / `operational_age_seconds` | When did real work last happen? | The newest non-dry-run tick, however recent the dry runs are |
| `heartbeat.is_fresh` | Is it being invoked now? | `false` while `age_seconds > stale_after_seconds` (default 900), and always `false` for a dry run |
| `schedules[].state` | What is each schedule doing? | `never_run` / `idle` / `due` / `running` / `failing` / `missed` / `disabled` |
| `schedules[].missed_windows` | How many eligible windows were skipped? | Reported, **not** run |
| `executions_last_24h` | Did the cycles succeed? | Counts per status, from execution rows only |
| `backlog` | What would the next cycle have to do? | Pending deliveries and due SLA leases |

`configured: true` + `verified: false` is the normal, honest state of a declared-but-unprovisioned
provider. It is not an error; it is the platform refusing to claim a worker exists.

**A dry run is not a health check, and it changes nothing.** `--dry-run` plans the windows it would claim
and claims none; it does not recover, requeue or abandon executions, write execution events, or run
SLA/delivery work. The heartbeat it writes carries `mode=dry_run`, so afterwards `has_ever_run` is `true`
(something genuinely ran) but `verified` stays `false`. Only a real tick — `mode=once` with
`status=succeeded` — can verify the worker. If the console says "Not verified: only a dry run has been
recorded", the scheduler has never done any work; go to §3.2.

One honest caveat: a dry run holds the scope's gate key while it plans. That never corrupts anything, but a
**concurrent global tick can report `skipped_locked`** because of it. A dry run is not free of side effects
on *scheduling*; it is free of side effects on *data*.

### 3.2 Run one tick

```
cd backend
./.venv/bin/python -m app.workers.scheduler --once            # one-line summary
./.venv/bin/python -m app.workers.scheduler --once --json     # structured summary
./.venv/bin/python -m app.workers.scheduler --once --dry-run  # what *would* be claimed; claims nothing
./.venv/bin/python -m app.workers.scheduler --once --organisation-id <uuid>
./.venv/bin/python -m app.workers.scheduler --once --max-windows 5
```

Without `--once` the command exits **2** on purpose: it is run-once by design and will not start a loop.

| Exit | Meaning | Operator action |
| --- | --- | --- |
| `0` | Tick finished, nothing failed | None |
| `1` | At least one cycle failed, or the provider name is invalid | Read `error_class` and the execution rows |
| `2` | Misuse (no `--once`) | Pass `--once` |
| `3` | Another tick holds the per-scope lock | Nothing; the other tick is doing the work. Retry later if this persists. The lock is renewed for the whole tick, so a long tick keeps it legitimately; an expired lease is never renewable and needs no cleanup |

One tick claims at most `--max-windows` (default `TMU_CAT_OPERATIONS_SCHEDULER_MAX_WINDOWS_PER_TICK=25`)
windows, then says so in `note`. Deferred windows are picked up by the next tick — bounding deferred work,
not dropping it.

### 3.3 Invoke it from somewhere (when authorised to do so)

Any of these is acceptable **only** once someone with hosting authority has approved it. None of them is
configured by this phase, and none of them exists on the approved staging topology today:

* an operator running the command (manual) — the only option that needs no new infrastructure;
* an external cron on a host that already exists (not the Render Free service: it provides no cron);
* a `systemd` timer on a self-hosted node (not applicable to Cloudflare Pages + Render).

Whatever the mechanism, invoke it **more often than the shortest interval you configure**. A five-minute
schedule invoked hourly produces four missed windows per run, correctly reported and never invented.

---

## 4. Procedures

### 4.1 Create or change a schedule

`POST /api/v1/operations/scheduling/schedules` (admin only) and
`PATCH /api/v1/operations/scheduling/schedules/{id}` (admin only). Both require a written
`reason` of at least 8 characters, which is stored in `audit_events` together with the before/after state
and in the schedule's own append-only event stream.

Field notes:

* `cadence`: `interval` (grid anchored at creation time, so the grid does not move when you edit) or
  `daily` (a local wall-clock time plus an optional weekday mask, evaluated in `timezone`).
* `timezone`: any IANA name (`Asia/Kabul`, `Europe/Berlin`). A typo is a `422`
  `OPERATIONS_SCHEDULE_INVALID` with the exact problem listed — it is never silently defaulted.
* `grace_seconds`: do not run a window until this long after it opened (clock-skew tolerance).
* `max_catchup_hours`: how far back a missed window is still eligible. Older windows are reported as
  missed and never run.
* `catch_up_policy`: `skip` (report, never run late) or `run_once` (claim **one** missed window per tick).
* `max_attempts`, `retry_base_seconds`, `retry_max_seconds`: the retry budget for a failing window.

**Daylight saving.** Daily windows use the *local* wall-clock time with `fold=0`. On a spring-forward day
the 02:30 window runs once at 03:30 local (01:30 UTC for Berlin); on a fall-back day the repeated hour is
**not** run twice. This is deliberate: a duplicated cycle would double-run a delivery pass, and this phase
prefers one honest run to two speculative ones.

### 4.2 A window failed

```
GET /api/v1/operations/scheduling/executions?status=failed
```

Read `sla_status`, `delivery_status`, `error_class`, `attempt_count/max_attempts`, `next_attempt_at`.

1. If `next_attempt_at` is set, the platform will retry by itself; wait for the next tick after that time.
2. If the budget is exhausted (`attempt_count == max_attempts`), raise `max_attempts` on the schedule
   (audited) or retry explicitly:

   ```
   POST /api/v1/operations/scheduling/executions/{execution_id}/retry
   {"reason": "Investigated the SMTP refusal and re-queued the window"}
   ```

   The retry **re-uses the same row**. It never creates a second execution for the window, so the
   exactly-one-execution-per-window guarantee is unchanged. A completed (`succeeded`) window is refused
   with `409 OPERATIONS_EXECUTION_RETRY_REFUSED`.

A failed first step is never reported as success: `status=failed` with `sla_status=failed` and
`delivery_status=succeeded` is a truthful, visible partial cycle.

### 4.3 A window was abandoned

`status=abandoned`, `error_class=worker_abandoned` means a process died while holding the window's lease.
The evidence is kept (attempt count included) and the window becomes due again **only** if attempts
remain. An abandoned window whose budget is spent stays terminal until an administrator retries it.

Recovery is deliberately conservative, so this status means the worker really did stop:

* it runs **inside** the per-scope lock — a tick reporting `skipped_locked` did no recovery at all, and a
  global tick skips any organisation whose own scope lock it could not take (`scopes_deferred`);
* the transition is a single conditional `UPDATE` fenced on `status IN ('claimed','running') AND
  lease_expires_at <= now`, so a worker that finishes or renews a moment earlier is not abandoned, and two
  racing invocations produce exactly one transition and one event;
* a running cycle renews its own lease every `clamp(lease/3, 5s, 300s)`, so a slow-but-alive cycle is not
  recovered past its original lease.

Read `summary.recovered_executions` (`execution_id`, `schedule_id`, `window_key`) to see exactly what the
last tick abandoned. A recovered window with attempts left is retried **in the same tick** that recovered
it, so `abandoned` usually appears as an intermediate state in the event stream rather than as the final
row status.

`lease_renewals_lost` on an execution means that execution lost ownership while running (its renewals were
rejected). Treat a non-empty value as an infrastructure alarm: the same scope is being worked on
concurrently, or the database was unreachable for longer than a lease. Investigate before assuming the
cycle's own work was sound.

### 4.4 Windows were missed

`state=missed` with `missed_windows > 0` and `oldest_missed_window_at` means the tick was not invoked
(or was invoked too rarely). Nothing was fabricated. Either:

* accept the gap (the honest record stays), or
* set `catch_up_policy=run_once` so the next ticks take one missed window each, within
  `max_catchup_hours`, or
* invoke the tick more often.

### 4.5 Stop scheduling without losing history

`PATCH …/schedules/{id}` with `{"reason": "…", "enabled": false}` (admin). The schedule stops being
evaluated; its rows, events and audit trail are untouched. There is **no delete endpoint** — the record of
what was scheduled and what ran is not removable through the API.

### 4.6 Read the evidence

* `GET /api/v1/operations/scheduling/events?limit=25` — append-only lifecycle events
  (`schedule_created`, `schedule_updated`, `schedule_unchanged`, `execution_completed`,
  `execution_failed`, `execution_abandoned`, `execution_retry_requested`).
* `GET /api/v1/operations/scheduling/schedules/{id}` — the definition plus its 20 most recent executions
  and events.
* `audit_events` (`operations.schedule_created`, `operations.schedule_updated`,
  `operations.execution_retry_requested`) for the platform-wide governance view.

---

## 5. Configuration reference

| Setting (env prefix `TMU_CAT_`) | Default | Meaning |
| --- | --- | --- |
| `OPERATIONS_SCHEDULING_PROVIDER` | `none` | Declared provider (reporting only) |
| `OPERATIONS_SCHEDULER_LOCK_SECONDS` | `900` | Per-scope tick lock lease |
| `OPERATIONS_SCHEDULER_LEASE_SECONDS` | `900` | Execution lease floor (covers a whole cycle) |
| `OPERATIONS_SCHEDULER_HEARTBEAT_STALE_SECONDS` | `900` | Freshness threshold for `heartbeat.is_fresh` |
| `OPERATIONS_SCHEDULER_MAX_WINDOWS_PER_TICK` | `25` | Hard bound on windows claimed per tick (max 200) |
| `OPERATIONS_SCHEDULER_DEFAULT_MAX_ATTEMPTS` | `3` | Default retry budget per window |
| `OPERATIONS_SCHEDULER_RETRY_BASE_SECONDS` | `300` | Backoff base |
| `OPERATIONS_SCHEDULER_RETRY_MAX_SECONDS` | `3600` | Backoff ceiling |
| `OPERATIONS_SCHEDULER_BATCH_SIZE` | `100` | Per-cycle batch size for both steps |

Backoff is `base × 2^(attempt-1)` capped at the ceiling, with a deterministic jitter of
`±TMU_CAT_NOTIFICATION_DELIVERY_JITTER_RATIO` (default ±25%) derived from a hash of
`schedule_id:window_key`, floored at one second. Jitter can therefore make a delay *shorter* than the
base; it never makes it negative and never unbounded.

---

## 6. Migration and rollback

```bash
cd backend
./.venv/bin/alembic upgrade head                     # ... -> 0035_quality_adjudication_pair (current head)
./.venv/bin/alembic current                          # expect 0035_quality_adjudication_pair
# To roll the Phase 20 layer itself back, step down through the later, additive revisions first:
./.venv/bin/alembic downgrade 0033_operations_scheduling   # only with no Phase 21 quality rows present
./.venv/bin/alembic downgrade 0032_notification_delivery
```

The head moved with Phase 21 (`0034_linguistic_quality_mqm` + its `0035_quality_adjudication_pair`
correction), both additive on top of `0033`. `0034` itself refuses to downgrade while any quality record
exists, so a rollback below `0035` needs those rows archived first — see the Phase 21 ADR §5.

The downgrade is **fail-closed**: while any schedule, execution, heartbeat or event row exists it raises
`RuntimeError: Refusing to downgrade migration 0033_operations_scheduling: N schedule(s), … exist.` and
drops nothing. Those rows are the evidence of what was scheduled, what ran, what was missed and what
failed; destroying them would make an operational dispute unreconstructable. To roll the schema back you
must explicitly archive or delete that history first, and that decision belongs to the operator, not to a
migration.

The upgrade adds four tables (`operations_schedules`, `schedule_executions`, `scheduler_heartbeats`,
`operations_schedule_events`) and modifies no existing table, column, constraint or row. No backfill and
no fabricated run is created — an empty history is the truth about a feature that did not exist.

Verify the whole chain on the current checkout:

```bash
./scripts/verify_migrations.sh                        # SQLite: base -> 0033 -> base -> 0033
cd backend && ./.venv/bin/pytest -q tests/postgres \
  --junitxml=/tmp/pg16-migrations.xml                 # PostgreSQL 16, incl. the Phase 20 evidence
cd .. && python3 scripts/verify_pg16_migrations.py /tmp/pg16-migrations.xml
```

The SQLite run above is a *local* migration check, not a statement about staging: the approved staging
database is Neon PostgreSQL (§2), which is why the PostgreSQL 16 evidence is the one that counts there.
Apply `0033` to Neon through the normal `scripts/render_start.sh` path (`alembic upgrade head`) during an
authorised deployment — **not** as part of this phase, which performed no deployment.

---

## 7. Known limitations

1. **Nothing on the current hosting invokes the tick.** Phase 20 installs and configures no scheduler: the
   Render Free service does not provide cron, no Cloudflare Cron Trigger and no paid scheduler were added,
   and `provider = none` remains the default. Until an operator (or an external scheduler the operator
   already runs) invokes the tick, windows are reported as missed and no cycle runs. This is the central
   limitation of the phase, and it is stated in the API payload, the UI banner and the provider catalogue.
2. **No broker, no always-on worker, no distributed scheduler.** Scheduling is bounded, run-once and
   database-backed by design; there is no Celery beat, Redis, or Kafka-equivalent process to operate.
3. **Ticks are bounded.** At most 25 windows per tick (configurable, hard ceiling 200) and at most one
   catch-up window per schedule per tick. A long outage therefore drains gradually and visibly instead of
   in one burst.
4. **Exactly-once is per `(schedule, window)` execution, not per delivery.** The cycle is the Phase 19
   cycle, whose delivery contract remains at-least-once; the Phase 19 `unknown` state still exists.
5. **`skipped_overlap` is not produced by this tick.** Overlap is prevented by the lease check plus the
   per-scope lock, which defer the schedule instead of inserting a placeholder row. The status exists in
   the schema's CHECK constraint so a future implementation cannot invent a different string.
6. **SQLite is single-writer** (local development only — staging is Neon PostgreSQL, §2). Two simultaneous
   ticks are handled correctly even there (a lock miss, or a lost unique-claim), but sustained concurrency
   belongs on PostgreSQL 16, which is what the approved staging database is.
7. **The UI covers creation, enable/disable and retry.** Changing interval, timezone, weekday mask or
   retry budget on an existing schedule is currently an API operation
   (`PATCH …/schedules/{id}`) with an audited reason; the console shows the resulting state.
8. **Scheduling failures are not emailed.** The Phase 20 evidence is the health payload, the execution
   rows and the event stream; alerting on them is an operational concern, not a silent background job.
9. **No production TMU, SMTP or deployment change is part of this phase.** No real customer email was
   sent while testing; delivery tests used `memory_test` transport.

---

## 8. Quick troubleshooting

| Symptom | Likely cause | Check | Fix |
| --- | --- | --- | --- |
| `heartbeat.has_ever_run: false` | Nothing has invoked the tick | `provider.configured`, hosting facts (§2) | Provision an external invocation, or run `--once` |
| `heartbeat.is_fresh: false` but rows exist | Invocation stopped | `heartbeat.age_seconds` vs `stale_after_seconds` | Restore the caller; nothing else is broken |
| `state: never_run` forever | No tick, or `grace_seconds` not yet elapsed | `latest_window`, `grace_seconds` | Wait past the grace window, or lower it (audited) |
| `missed_windows` climbing | Tick invoked less often than the cadence | `schedules[].cadence` vs invocation frequency | Invoke more often, or widen the cadence |
| Exit `3` repeatedly | Another tick holds the scope lock (a live one, or one whose lease has not yet expired) | `heartbeat.last.worker_id`, `lock_key` | Wait for `OPERATIONS_SCHEDULER_LOCK_SECONDS`, or investigate the holder. An expired lease is never renewable, so no cleanup is needed |
| `error_class: provider_invalid` | Declared provider name is unknown | `provider.problem` | Set a real provider, or `none` |
| `409 OPERATIONS_EXECUTION_RETRY_REFUSED` | Window is completed, or its budget is spent | `status`, `attempt_count/max_attempts` | Raise `max_attempts` on the schedule (audited) |
| `422 OPERATIONS_SCHEDULE_INVALID` | Incoherent cadence/timezone combination | `diagnostics.problems` | Fix the definition; nothing was stored |
| Downgrade raises `RuntimeError` | Schedule/execution/heartbeat/event history exists | Message names the counts | Archive or delete that history first — deliberately not automatic |

## 9. Reading the reliability counters

| Signal | Where | Meaning |
| --- | --- | --- |
| `recovered_executions` | tick summary | Windows this invocation abandoned and requeued. Empty is the healthy answer |
| `lease_renewals_lost` | tick summary, per execution | Renewals rejected because ownership moved or the database was unreachable past a lease. Non-empty = alarm |
| `heartbeat.mode` / `is_dry_run` | health | What the newest invocation was; `dry_run` never verifies |
| `heartbeat.verified` | health | The only field that may be read as "the scheduler works" |
| `heartbeat.has_operational_tick` | health | Whether a real (`non-dry-run`) tick has *ever* succeeded |
| `executions_claimed` on a dry run | tick summary | Always `0`; planned windows are listed with `claimed=false`, `reason="dry_run"` |

## 10. Scope locks: what a long tick and a deferred scope mean

A tick holds a **leased** scope lock (`operational_job_locks`) and renews it every `lock_ttl / 3` for the
whole run, plus immediately before every claim. You will see these fields in a tick summary:

| Field | Meaning |
| --- | --- |
| `lock_key` | The scope this tick tried to hold (`scheduler:all` for a global tick, `scheduler:<org>` for a tenant tick) |
| `lock_ttl_seconds` / `lock_renewal_seconds` | `operations_scheduler_lock_seconds` and how often it is renewed |
| `tick_lock_renewals` | How many successful renewals (counted per key). `> 0` on a long tick is normal and healthy |
| `tick_lock_lost` | Keys this tick no longer holds — because a later owner took them, or because its own lease expired. **Non-empty = this tick was superseded or stalled** |
| `lock_released` | Whether *this* tick released the key. `false` after a loss is correct — it must not touch the new owner's row |
| `scopes_deferred` | (global ticks) organisations a tenant tick was working; deliberately left untouched |
| `scope_lost` / `error_class=scope_lock_lost` | The tick stopped claiming mid-run. Its completed windows are real; the rest belong to the new owner |

If you see `scope_lock_lost`, the tick did not fail because of bad data: it lost its scope. Two causes, and
both are now detected rather than papered over:

* another invocation took the scope (a lock expired while this process was stalled, or was taken out of
  band);
* this tick's own lease expired while it was stalled, and — importantly — it **cannot renew it back**: an
  expired lease is never renewable, even by the owner whose name is still in the row. Expiry ends ownership.

Check `tick_lock_renewals` and `tick_lock_lost`, confirm the newer invocation finished the scope, and only
then investigate the windows that were left over. An expired lease left behind by a stalled tick is *not*
released by that tick: the next invocation leases it normally, so no cleanup is needed.

`scopes_deferred` on a global tick is **not** an error: it means a tenant tick held that organisation, which
is the intended division of labour. The organisation's windows are handled by whoever holds its lock.
