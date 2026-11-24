# Phase 23 — Enterprise Scheduled Reporting, Subscription Governance & Automated Distribution

**Status:** implemented on branch `arena/16d4e8f4-vertias-cat-new`, pull request open and **unmerged**.
**Base:** `main` @ `58b220118fe4a2c0fa5a77d893101313f55da614` (Phase 22 merged, PR #62 @ `97106612ae1c830b002e92a7a80c77d47b0b6740`).
**Migration:** `0037_report_subscriptions` — **two additive tables plus four additive columns**, no existing
column, index or row modified, no backfill, downgrade fails closed while any generated report or delivery
evidence exists.
**Deployment state (stated precisely, see §7):** nothing was deployed. No staging backend deploy, no
production deploy, no change to Cloudflare/Neon/R2/Render configuration, `render.yaml` untouched, no
scheduler activated, no SMTP credential created, no customer email sent, no live TMU/ANP system connected.

---

## 1. The problem this phase actually solves

Phase 22 made reporting *derivable*: any authorised actor can ask for an executive, project, quality or
client-delivery report over any window, and freeze it as evidence. What it deliberately did **not** do is
make reporting *happen*. A reporting capability nobody opens is a reporting capability nobody uses, and the
first thing every customer asks for is "mail me the monthly client report on the first working day".

The naive implementation of that request is where reporting systems rot:

* a `scheduled_reports` table with its own copy of the figures (second source of truth, drifts from
  evidence);
* a `while True: sleep(60)` loop inside the web process (duplicated per worker, killed on restart, silent
  when it dies);
* a `report_recipients` table holding a mutable email list, evaluated once when the subscription was
  created (privilege expansion by edit, delivery to an address that lost access three months ago);
* an SMTP call inside a request handler, with a `sent: true` returned whether or not anything was accepted.

Phase 23 is built to be the *governance* layer instead: subscriptions are **policy**, generation goes
through the Phase 22 service, delivery goes through the Phase 19 outbox, and **execution is a bounded
command that nothing in this repository schedules**. Everything else in this document follows from those
four sentences.

---

## 2. Architecture decision record (ADR-23)

### 2.1 Decision 1 — a subscription stores *policy*, never *data*

A subscription row (`report_subscriptions`) stores: which report kind, which sections, which reporting period
(preset or explicit window anchor), which IANA timezone, which cadence, which permitted recipients, and which
delivery channels. It stores **no figures**.

Every generated report is a Phase 22 `report_snapshots` row — the same table, the same
`create_snapshot` payload builder, the same `content_sha256` over the same canonical JSON, the same
integrity-on-read verification. Phase 23 adds **columns** to that table to record provenance
(`subscription_id`, `execution_id`, `report_window_key`) and adds **no new reporting store**. There is
exactly one place a report lives, and it is the Phase 22 place.

The consequence is testable and is tested: a subscription cannot show a number the reporting service would
not produce, because the number *is* the reporting service's output.

### 2.2 Decision 2 — cadence is a bounded extension of Phase 20, not a second scheduler

Phase 20's `ScheduleSpec` supports `interval` and `daily` with a weekday mask and DST-correct local-date
window keys. `daily` + `weekdays=(0,1,2,3,4)` **is** weekly, and `daily` + a monthly anchor is not
expressible. Two options existed:

* **Rejected:** a second scheduler module ("report cron") with its own window arithmetic, its own claims and
  its own lease. Two schedulers mean two idempotency stories, two sets of DST bugs, and a system where
  "why did this run twice" has two answers.
* **Chosen:** extend `app.domain.scheduling` in place with `weekly` and `monthly` cadences that reuse the
  **same** `Window` shape, the **same** local-date window key discipline, and the **same** `fold=0` DST rule.
  `weekly` is `daily` restricted to one weekday; `monthly` is `daily` restricted to one day-of-month, clamped
  to the last day of short months (31 February is 28/29 February, stated on the payload as
  `day_clamped: true`).

`interval`, `daily`, `weekly` and `monthly` are the **explicitly supported** cadences. Nothing else is
accepted: an unknown cadence is a 422 listing the allowed set, never a silent fallback. This is the same
"validated, never guessed" rule Phase 20 established, applied to the new values.

Window keys stay local-date based: `w:<iso-year>-W<iso-week>` for weekly and `m:<year>-<month>` for monthly.
A monthly report for March therefore has exactly one key no matter which worker, timezone or DST state
computed it.

### 2.3 Decision 3 — execution is the Phase 20 tick, extended; it is never a loop

`report_subscription_service.run_reporting_tick(...)` follows the Phase 20 tick contract exactly:

1. take the **organisation-scoped leased lock** (`operational_job_locks`, key
   `reporting-tick:<org>`, renewed by a keeper thread, owner-fenced);
2. recover stale claims (an expired lease on a `running` generation becomes a visible `abandoned` row, never
   a silent re-run);
3. plan due windows **read-only** (correctness queries, no writes, no lease);
4. claim **just in time** per window with a conditional insert, so two concurrent ticks cannot both own one
   `(subscription, window)`;
5. execute under a heartbeat that is renewed while it works;
6. finalise with a truthful per-step outcome (`generation_status`, `delivery_status`) and bounded retry
   backoff;
7. exit with a summary and an exit code.

There is **no scheduler in the FastAPI lifespan**, no thread, no `asyncio` task, no `while True`, and
`render.yaml` is not touched. The command is
`python -m app.workers.reporting --once` (mandatory `--once`; without it the command refuses with exit 2).
Whether anything invokes it is the operator's declared provider (Phase 20's catalogue, unchanged): the
honest default remains "nothing invokes it", and the health payload says so in words rather than implying a
worker is running.

### 2.4 Decision 4 — idempotency is two database constraints, not a promise

| Level | Key | Enforced by |
| --- | --- | --- |
| One execution per scheduled window | `(subscription_id, report_window_key)` | `UNIQUE` on `report_subscription_executions` |
| One report per execution | `(execution_id)` on the snapshot | `report_snapshots.execution_id` + partial `UNIQUE` |
| One delivery per report per recipient per channel | `(organisation_id, idempotency_key)` | Phase 19 `notification_deliveries` (existing) |
| One attempt per delivery attempt number | `(delivery_id, attempt_number)` | Phase 19 `notification_delivery_attempts` (existing) |

The delivery idempotency key is derived, deterministically, from
`subscription:<id>:window:<key>:user:<id>:<channel>`, so a retried generation, a re-delivered tick and a
concurrent worker all converge on the same Phase 19 rows. Nothing deletes a delivery to "retry" it: Phase 19's
terminal states are terminal, and an operator retry grants a fresh budget the way Phase 19 already does.

### 2.5 Decision 5 — recipient authorisation is re-evaluated at generation *and* at delivery

The subscription's recipient list is a **declaration of intent**, not an access grant. At generation the
service resolves each recipient through the same predicates the reporting service uses, and records the
outcome per recipient (`authorized`, `revoked`, `insufficient_role`, `cross_tenant`, `inactive`). At delivery
the Phase 19 worker re-checks its own binding (organisation, user, active, email-eligible role), and Phase 23
adds a **pre-delivery authorisation check** because a delivery can sit queued for hours:

* the recipient must still be an active member of the tenant;
* the recipient must still be permitted the report's kind under the *current* role policy;
* for a project-scoped report, the recipient must still hold access to that project (contributor assignment
  or client membership) — and **a client recipient must never be resolved onto an internal report**, which is
  refused at subscription creation, at generation and at delivery.

A revoked recipient produces a `suppressed`/`revoked` outcome with a reason, never a false `sent`. **This is
the single most important property of the phase**: the recipient list must not become a privilege that
outlives the role that justified it.

### 2.6 Decision 6 — channels are honest by construction

Phase 19 already distinguishes `pending`, `delivered`, `retryable_failed`, `failed`, `suppressed` and
`unknown`, and `DisabledEmailTransport.is_available()` is `False` by default with `backend_name == "disabled"`.
Phase 23 does not widen `EMAIL_ELIGIBLE_ROLES` (clients remain in-app-only), does not construct a transport
of its own, and reports the delivery state *as Phase 19 recorded it*. When email is not configured the tick
summary, the subscription payload and the UI say **`deferred — email transport not configured`**, not
"delivered". A disabled channel is a reported fact, not an exception to swallow.

### 2.7 Decision 7 — separation of duties and audit attribution

Authoring a subscription and manually running one are different privileges from merely reading one:

| Action | Roles |
| --- | --- |
| Read subscriptions / execution history | `admin`, `pm`, `platform_admin` |
| Create / edit / pause / resume / revoke | `admin`, `platform_admin` (a PM may own a project subscription: see below) |
| Manual run | `admin`, `platform_admin` |
| Read a generated report | Phase 22's rule, unchanged |

Company-wide reports (`executive`, `quality`) are **admin-only** to subscribe to: a PM subscribing the whole
company to a portfolio report would be a scope decision above their authority. A PM may create a
**project-scoped** `project` or `client_delivery` subscription for a project they manage, and may not
subscribe anyone but themselves and the project's own client members to it.

Every change is written to `audit_events` (`reporting.subscription_created`, `_updated`, `_paused`,
`_resumed`, `_revoked`, `_manual_run_requested`), **and** to the append-only
`report_subscription_events` ledger, with the actor, the before/after values of the fields that changed, and
a mandatory reason on revoke and on manual run. A change made by the tick (retry scheduling, stale recovery,
generation failure) has `actor_id = NULL` — inventing an actor would be a lie.

### 2.8 Reuse-versus-new schema (the justified minimum)

| Need | Reused primitive | New schema? |
| --- | --- | --- |
| Report content, window, digest, integrity | Phase 22 `report_snapshots` + `create_snapshot` | **No** — 4 additive columns for provenance |
| Window arithmetic, DST, local calendar keys | Phase 20 `app.domain.scheduling` | **No** — two cadences added in place |
| Lease, scope lock, stale recovery, claim, retry | Phase 20 `operational_job_locks`, tick pattern | **No** |
| Delivery ledger, attempts, idempotency, retries | Phase 19 `notification_deliveries` / `_attempts` | **No** |
| Notification content on the in-app side | Phase 19 `notifications` + `emit_org_notification` | **No** |
| Email transport, provider neutrality, disabled state | Phase 19 `email_transport` | **No** |
| Notification category / preferences | Phase 19 `notification_channels` | **No** — one new category, additive |
| Email rendering, allowlisted context | Phase 19 `notification_templates` | **No** — one new `(key, version)` |
| Audit trail | `audit_events` | **No** |
| Subscription definition (policy) | — | **Yes**, `report_subscriptions` (nothing owns it) |
| Execution ledger per window | — | **Yes**, `report_subscription_executions` (Phase 20's table is FK-bound to `operations_schedules`; forcing subscription rows into it would mean a nullable schedule or a fake one) |
| Subscription change ledger | — | **Yes**, `report_subscription_events` (audit rows are cross-cutting; subscription history is queried by subscription) |

Three new tables, all additive, all justified by "no existing table can own this fact without lying about
it". Nothing is denormalised; no figure is copied.

---

## 3. Threat model

Each row states an attacker (or accident), the mitigation, and the test that proves it.

| # | Threat | Mitigation | Proven by |
| --- | --- | --- | --- |
| T1 | **Cross-tenant read**: an admin of tenant A reads, edits, pauses or manually runs tenant B's subscription by guessing an id | Every query is scoped by `organisation_id` in SQL, in the service layer; a foreign id returns the *same* 404 as a missing one | `test_phase23_scheduled_reporting.py::test_another_tenants_subscription_is_indistinguishable_from_a_missing_one`, PG16 equivalent |
| T2 | **Cross-tenant execution**: a tick for tenant A claims tenant B's subscription | Planning and claim both carry `organisation_id`; the execution row has `organisation_id` and a CHECK-consistent FK | `test_pg16_report_subscription_tenant_isolation_is_structural`, concurrency test |
| T3 | **Cross-project leakage**: a project-scoped subscription generated by one actor reports another project's figures | Two independent gates. *Generation* always goes through `create_snapshot(actor=…)`, whose scope clauses are the Phase 22 ones. *Audience* is narrower than read access: a PM is authorised as a recipient only for a project whose `project_manager_id` is that PM — `is_org_manager` includes PM for aggregating the portfolio, and using it for the recipient test would push one project's figures to a manager of another | `test_the_generated_report_is_readable_through_the_phase22_snapshot_route`, `test_a_pm_is_refused_for_a_project_managed_by_someone_else` (both kinds), `test_a_pm_losing_the_project_at_delivery_time_refuses_the_send`, PG16 |
| T4 | **Cross-document leakage** for a contributor's subscription | Contributor-generated project reports are document-scoped by Phase 22's `_scoped_document_ids`; Phase 23 adds no alternate path | unit `test_a_reviewer_assigned_to_a_document_receives_the_project_report` |
| T5 | **Client receives an internal report** | `client_delivery` is the only client-visible kind; a client recipient on an executive/quality/project subscription is refused at create, at edit, at generation and at delivery | `test_a_client_cannot_receive_an_internal_report`, `test_a_client_can_receive_a_client_delivery_report_for_its_own_project` (4 layers), PG16 |
| T6 | **Privilege expansion by edit**: an admin adds a recipient who cannot read the report, or widens kind/sections/scope after creation | Edit is a CAS write against `version`; a recipient change re-validates the *whole* recipient set; a kind/scope change re-validates role authority; every change is audited with before/after | `test_a_recipient_removed_after_authoring_produces_no_delivery_for_them`, `test_a_pm_may_not_author_an_organisation_wide_report`, `test_a_stale_version_is_a_conflict_not_a_silent_overwrite` |
| T7 | **Reassignment / access revocation after generation**: a recipient loses the role or project access between generation and delivery | Authorisation is re-checked in the delivery path; a lost grant yields a `suppressed` row with reason `recipient_revoked`, never a send | `test_a_membership_revoked_after_generation_refuses_the_delivery`, PG16 |
| T8 | **Revoked subscription still runs** | `revoked_at`/`status='revoked'` is terminal; the planner excludes it in SQL; a claimed-but-revoked execution aborts before generation | `test_revoke_is_terminal`, concurrency |
| T9 | **Duplicate generation** under two concurrent ticks | `UNIQUE(subscription_id, report_window_key)` + just-in-time claim | `test_pg16_one_window_can_never_produce_two_executions`, `test_pg16_concurrent_ticks_claim_a_window_once`, `test_running_the_tick_twice_does_not_produce_a_second_report`, PG16 concurrency |
| T9a | **Crash between the snapshot commit and the execution's finalisation**: a worker dies after the report is frozen but before `_finalise` records it, leaving evidence detached from the window that produced it; the retry is then refused by the partial unique index and the execution is stranded — **or the report is adopted and finalised while nobody is told about it** | Provenance is written **in the snapshot's own INSERT** before `create_snapshot` commits, so no committed report can lack it. Recovery reconciles rather than regenerates: `_recover_stale` adopts an existing snapshot onto its execution, `_execute_one` checks for one *before* generating, and both then **resume distribution** through the same `distribute_report` the normal path uses (live re-authorisation, ledger-derived status, outbox deduplication). Both are conditional `UPDATE`s fenced on owner + expired lease + `snapshot_id IS NULL` and a live recovery lease, so two recoverers produce one adoption, one ledger event and one delivery per recipient/channel. A paused or revoked subscription withholds instead of sending | `test_a_worker_killed_after_snapshot_commit_leaves_exactly_one_report` (fault injection), `test_recovery_adopts_an_orphaned_snapshot_instead_of_abandoning_the_window`, `test_executing_a_window_that_already_has_a_snapshot_adopts_it`, `test_pg16_recovery_reconciles_a_snapshot_committed_before_finalisation` (two concurrent recoverers, real server), `test_pg16_snapshot_provenance_is_present_in_the_same_statement_as_the_insert`, `test_recovery_resumes_distribution_rather_than_leaving_the_window_silently_finished`, `test_recovery_suppresses_a_recipient_revoked_after_generation`, `test_pg16_recovery_resumes_distribution_exactly_once_per_recipient_and_channel` |
| T9b | **PM recipient over-grant**: a PM selected through `project_managers` receives a project report for a project they do not manage, because the recipient test reused the portfolio read rule | `_project_access` tests ownership (`projects.project_manager_id == user.id`) for a PM, before the `is_org_manager` branch; cross-tenant and unmanaged projects stay refused; nothing changes for admins, whose breadth is the intent | `test_a_pm_is_refused_for_a_project_managed_by_someone_else` (5 of the new unit tests fail against the previous rule), `test_a_pm_is_authorised_for_a_project_it_manages`, `test_a_pm_is_refused_for_another_tenants_project_even_if_it_names_them`, `test_a_newly_assigned_pm_gains_the_audience_at_delivery_time` |
| T10 | **Duplicate delivery** under retry/concurrency | Phase 19 unique `(organisation_id, idempotency_key)` + derived keys + terminal statuses | `test_pg16_one_execution_can_never_produce_two_reports`, PG16 |
| T11 | **Missed windows** silently disappear | Planner enumerates `windows_since` in the catch-up horizon and records `missed` executions explicitly, counted in the health payload | `test_a_missed_window_is_recorded_rather_than_silently_skipped` |
| T12 | **Stale lease / crashed worker** blocks a window for ever, or two workers run it | Expired `running` claims are recovered to `abandoned` with a recorded reason; recovery is conditional on the lease still being expired and the owner still being the recorded one | `the retry claim's `lease_owner = ""` guard, pinned by `test_a_queued_manual_window_is_claimable_by_the_next_tick` |
| T13 | **Report content in logs / errors / diagnostics** | Ticks log ids, counts and outcome classes only; `error_class` is a sanitised class name; the summary carries no payload, no title, no recipient address | `the tick summary carries ids and outcome classes only (asserted in `test_the_delivery_is_queued_through_the_phase19_outbox`)`, `test_a_membership_revoked_after_generation_refuses_the_delivery` asserts a sanitised verdict class` |
| T14 | **Recipient substitution** (send to a different user than the ledger says) | Phase 19 binds a `user_id`, resolves the address at send time, and re-asserts notification/delivery/recipient agreement; Phase 23 adds no address column | `Phase 19's existing binding check, plus `test_a_verdict_dict_carries_no_address` |
| T15 | **Address injection / template leakage** | Email body renders from `notification_templates` with the allowlisted context only; the new template carries category label, report label, window label and an authenticated link — never a figure, title or recipient address | `the template's closed context (`report_kind_label`, `report_window_label`) plus Phase 19's allowlist test` |
| T16 | **Malicious cadence/config**: absurd timezone, monthly day 31 in February, `weekdays=[]`, 500 recipients | Validation is total and returns 422 with the problem list; recipient count and section list are bounded; a monthly clamp is stated, not silent | `unit `test_phase23_scheduling_domain.py` (the parametrised invalid-config matrix)`, unit `test_phase23_scheduling_domain` |
| T17 | **Unbounded tick**: 10 000 due windows in one invocation | `--max-windows` bounded batch (default 25), stated in the summary as a truncation with a note | `--max-windows` is clipped in `run_reporting_tick`; the truncation note is emitted by `plan_tick` |
| T18 | **Config preview leaking into production state** | Preview is a read-only planning call that writes nothing, claims nothing and returns the resolved windows plus the would-be recipients and their authorisation verdicts | `test_a_preview_states_the_windows_and_audience_without_saving_anything` |
| T19 | **Paused subscription racing a tick** | The planner excludes paused rows in SQL; a claim re-checks status inside the same conditional insert | `test_a_paused_subscription_is_not_executed` |
| T20 | **Report shown to a recipient after revocation of the snapshot** | Delivery re-checks snapshot status; a revoked snapshot is not delivered, and the execution records `delivery_status=withheld` | `_scheduled_report_denial` returns `report_snapshot_revoked` before any send; pinned by `test_phase23_recipients_and_delivery_state.py` |

**Non-goals, stated honestly.** No cryptographic signing of the subscription (the snapshot already carries a
content hash). No encryption of the report body at rest beyond what the database offers (Phase 22 stores
payloads verbatim; that decision is unchanged here). No protection against a malicious *admin*: an
organisation administrator can already read every report, and Phase 23 adds no authority beyond that — what it
does add is that every such action is attributed and append-only.

---

## 4. Data model

### 4.1 `report_subscriptions` (new)

The policy row. Closed vocabularies are CHECKed; `version` is the CAS token.

| Column | Notes |
| --- | --- |
| `id`, `organisation_id` | tenant FK, `ON DELETE CASCADE` |
| `subscription_key` | stable human key, unique per tenant |
| `name`, `description` | bounded |
| `report_kind` | `executive|project|quality|operational|client_delivery` |
| `project_id` | nullable; **required** for `project`/`client_delivery` subscriptions |
| `sections_json` | validated against the Phase 22 catalogue for that kind |
| `window_preset`, `window_days`, `window_end_offset_days` | reporting period; resolved per execution |
| `timezone` | IANA; validated with `ZoneInfo` |
| `cadence`, `interval_minutes`, `daily_at`, `weekdays`, `day_of_month` | Phase 20 vocabulary + `weekly`/`monthly` |
| `anchor_at` | interval anchor / monthly anchor |
| `channels_json` | subset of `in_app|email` |
| `recipient_mode` | `explicit|role` (see 4.4) |
| `recipients_json` | explicit user ids (bounded 1..50) or role tokens |
| `status` | `active|paused|revoked` (terminal), `paused_at`, `paused_by_id` |
| `max_attempts`, `retry_base_seconds`, `retry_max_seconds`, `catch_up_policy` | Phase 20 semantics |
| `version`, `created_by_id`, `updated_by_id`, `created_at`, `updated_at` | CAS + attribution |

**No figures, no cached counts, no email addresses.** The recipients are user ids; addresses are resolved (and
re-checked) at delivery by Phase 19.

### 4.2 `report_subscription_executions` (new)

One row per `(subscription, window)` — the claim, the lease, the attempt ledger and the outcome.

| Column | Notes |
| --- | --- |
| `id`, `organisation_id`, `subscription_id` | tenant-scoped |
| `subscription_version` | the definition version this run used (a later edit does not rewrite history) |
| `report_window_key` | `d:`/`w:`/`m:`/`i:` local-calendar key |
| `window_start_at`, `scheduled_for` | UTC instants |
| `trigger` | `scheduled|catch_up|operator_retry|manual` |
| `status` | `claimed|running|succeeded|failed|abandoned|skipped_overlap|missed|withheld` |
| `attempt_count`, `max_attempts`, `next_attempt_at` | retry budget |
| `lease_owner`, `lease_expires_at`, `heartbeat_at` | lease |
| `snapshot_id` | FK to `report_snapshots` (SET NULL) — the evidence this execution produced |
| `generation_status`, `delivery_status` | per-step truth, recorded separately |
| `recipient_summary_json` | per-recipient verdicts (`authorized/revoked/…`) and per-channel outcome counts — **no addresses** |
| `error_class` | sanitised class name only |
| `requested_by_id` | set for a manual run; NULL for a tick |

`UNIQUE (subscription_id, report_window_key)` is the entire exactly-one-generation-per-window guarantee.

### 4.3 `report_subscription_events` (new, append-only)

`(organisation_id, subscription_id, execution_id?, actor_id?, event, summary, metadata_json, created_at)`.
No update or delete path exists in the service. `actor_id` is nullable for tick-driven events.

### 4.4 `report_snapshots` additive columns

`subscription_id`, `execution_id`, `report_window_key`, and a partial `UNIQUE (execution_id)` where
`execution_id IS NOT NULL` (so a manual, ad-hoc Phase 22 snapshot is unaffected, while one execution can
never produce two reports).

### 4.5 `operational` report kind (additive to Phase 22)

The directive names an `operational` report type. Phase 22's executive report already carries an
`operational_health` section, so the honest move is a **first-class kind** that is that section plus delivery
and SLA execution *facts* — not a new aggregation and not a duplicate calculation:

* `REPORT_KINDS` gains `operational`; `REPORT_SECTIONS["operational"] = ("operational_health",
  "sla_compliance", "delivery_performance")`; `DEFAULT_SECTIONS` matches.
* The existing managers-only rule is preserved (`operational` is manager-only, like `executive`), and clients
  remain restricted to `client_delivery`.
* The snapshot CHECK constraint is widened in `0037` (a constraint widening, not a data change).

`x_scheduling` additions to the notification category catalogue: one new category
`report_delivery`, and one new template `notification_report_delivery` (version 1), rendering **only**
allowlisted metadata: the report label, the window label, and an authenticated link to the snapshot. No
figures, no client names, no recipient addresses.

---

## 5. API surface

All routes are under `/api/v1/reports/subscriptions`. Client accounts cannot reach any of them: the
`client` portal boundary (`enforce_client_portal_boundary`) permits `/api/v1/handover/*` only, so a client
gets Phase 22's existing 403 before any handler runs.

| Method | Path | Authority |
| --- | --- | --- |
| `GET` | `/catalogue` | read-role: kinds, cadences, presets, channels, recipient modes this actor may use |
| `GET` | `/` | `admin`, `pm` (PM: own + project-scoped) |
| `POST` | `/` | `admin` (any kind); `pm` (project-scoped `project`/`client_delivery` only) |
| `GET` | `/{id}` | scoped read |
| `PATCH` | `/{id}` | `admin`; `pm` for own project-scoped, restricted fields |
| `POST` | `/{id}/pause` | `admin`; `pm` own project-scoped |
| `POST` | `/{id}/resume` | same |
| `POST` | `/{id}/revoke` | same; mandatory reason |
| `POST` | `/{id}/preview` | scoped read; **writes nothing** |
| `POST` | `/{id}/run` | `admin`, `platform_admin`; mandatory reason; bounded and rate-limited per subscription |
| `GET` | `/{id}/executions` | scoped read; paged |
| `GET` | `/{id}/events` | scoped read; paged |
| `GET` | `/executions/{execution_id}` | scoped read; includes per-recipient verdicts |
| `GET` | `/health` | `admin`, `pm`; provider declaration, the last real tick, the last dry run, the newest invocation of either kind, a `verified` flag, and due/missed/failed counts |

The health payload separates three things that are easy to conflate, because conflating them is how a system
ends up claiming a worker is running when none is:

* `last_tick` — the most recent **real** reporting pass, or `null`;
* `last_dry_run` — the most recent dry run, kept apart so it can never be read as work completed;
* `last_invocation` — the newest of either, i.e. the honest answer to "when did anything last run?";
* `verified` — true only for a recent, **successful, non-dry-run** pass. A dry run reports
  `verified: false` and `executed: false`, and `scheduler_installed: false` is stated explicitly.

`POST /{id}/run` does **not** generate synchronously in the request. It records an operator-requested
execution for the *current* window (or the next one, if the current window already ran) with
`trigger='manual'`, and returns the queued execution id. The tick claims it. This keeps the request thread out
of report generation and off the delivery path, and means a manual run is subject to exactly the same
authorisation, idempotency and audit as a scheduled one.

### 5.1 Error codes added

| Code | Meaning |
| --- | --- |
| `REPORT_SUBSCRIPTION_INVALID` | definition rejected (cadence/window/recipient/section combination) |
| `REPORT_SUBSCRIPTION_REVOKED` | the subscription is terminal |
| `REPORT_SUBSCRIPTION_CONFLICT` | CAS version mismatch, or a duplicate `subscription_key` |
| `REPORT_RECIPIENT_NOT_AUTHORIZED` | a recipient cannot be given this report |
| `REPORT_EXECUTION_NOT_FOUND` | unknown execution id in this tenant |
| `REPORT_MANUAL_RUN_NOT_READY` | a manual run was requested but the window is already claimed/running |
| `REPORT_REASON_REQUIRED` | a governance action carried a reason shorter than 8 characters once stripped |
| `REPORT_INVALID_REQUEST` | a filter or parameter outside the closed set |

All of these live in `app/domain/diagnostics.py` and are returned as `error_code` in the standard
`CatDomainError` payload. Two of them are worth noting for what they are *not*:

* a role that may not author a kind is refused with `AUTHORIZATION_DENIED` / 403, **not**
  `REPORT_SUBSCRIPTION_INVALID` / 422: the definition was well formed and the caller was not permitted, and
  reporting it as a validation failure would send an administrator looking for a mistake in their input;
* a reason that is too short is refused by the request schema (FastAPI 422 `detail`), and a reason that is
  long enough but blank once stripped reaches the service and returns `REPORT_REASON_REQUIRED`. Eight spaces
  is never accepted as a justification for a governance change.

### 5.2 Frontend

`/reports/subscriptions` — an enterprise subscription workspace behind the existing
`RequireAuth allowedRoles={["admin","pm"]}` guard (no widening of an existing rule):

* list with status, cadence summary, next/last execution, last outcome, and a delivery-state chip per
  channel that reads `Deferred`, `Disabled`, `Queued`, `Delivered`, `Failed`, `Suppressed`, `Unconfirmed`
  from the API (never a hardcoded "Sent");
* create/edit drawer with a **configuration preview**: resolved next three windows in the subscription's own
  timezone, the resolved reporting period for each, the recipient list with its authorisation verdict, and the
  channel plan — all from `POST /{id}/preview` (or a client-side preview of the unsaved draft that calls the
  same validation endpoint);
* explicit `Pause`, `Resume`, `Revoke` (with a typed reason), `Run now` (with a reason) actions, each showing
  the server's recorded event afterwards;
* execution history with per-window status, attempt count, next retry, and per-recipient verdicts;
* the audit/event ledger for the subscription, oldest-last, append-only.

A control the API would refuse is not rendered: the catalogue endpoint returns the actor's allowed kinds,
cadences and actions, and the view renders from that.

---

## 6. Verification plan (what is proved, and how)

Every count below was produced by a fresh run at the current head, not carried forward from a draft.

| Suite | File | Tests | What it pins |
| --- | --- | --- | --- |
| Unit — scheduling | `tests/unit/test_phase23_scheduling_domain.py` | 27 | weekly/monthly window arithmetic, DST in both directions for both cadences, the monthly clamp and its `day_clamped` flag, the closed cadence vocabulary, the full invalid-config matrix (every problem reported at once), key uniqueness and stability |
| Unit — policy | `tests/unit/test_phase23_subscription_policy.py` | 73 | the authority matrix (admin / platform_admin / pm / everyone else), the definition boundary (bounds, slugs, channel and recipient-mode vocabularies, retry and catch-up ceilings), reporting-period resolution including the offset boundary, and the **idempotency key contract** — round-trip, stability per execution, the hash fallback, and the outbox rewriting `rsubn:` into the parsable `rsub:…:{channel}` delivery key |
| Unit — recipients & delivery state | `tests/unit/test_phase23_recipients_and_delivery_state.py` | 55 | every verdict on a real database (authorised, cross-tenant, inactive, insufficient role, project access, client on an internal report, unknown user), role-token resolution and its project boundary, the delivery-time re-check seen changing its answer after a revocation, the no-address summary, and `_channel_state` over the full combination matrix — including that no combination reports `delivered` without an accepted send |
| Integration — lifecycle, generation, distribution, authority, crash recovery | `tests/integration/test_phase23_scheduled_reporting.py` (+ `phase23_support.py`) | 51 | create → tick → Phase 22 snapshot → Phase 19 outbox → ledger → read model, over real HTTP; the snapshot read back through the Phase 22 route; idempotency of a second tick; dry runs; missed-window accounting; the absence of any in-app generation path; the catalogue as the source of truth for controls; PM scope (404 rather than 403 for a project they do not manage); reviewers/translators/clients refused entirely; cross-tenant indistinguishability in reads *and* in every governance action; the authoring refusal when nobody could receive the report; a recipient deactivated after authoring; `deferred` email; suppressed in-app; reason enforcement; pause/resume/revoke; CAS conflicts; manual run queued rather than executed, then claimed by the next tick; preview writing nothing |
| PostgreSQL 16 | `tests/postgres/test_postgresql16_report_subscriptions.py` | 10 | the additive `0036 → 0037` migration and its restore-exactly downgrade, the **fail-closed** downgrade while a subscription exists, the full chain from empty, `UNIQUE (subscription_id, report_window_key)` under two concurrent writers, the *partial* `UNIQUE (execution_id)` admitting unlimited ad-hoc snapshots while refusing a second report per execution, the closed status/trigger/kind vocabularies, and structural tenant isolation |
| Frontend | `frontend/src/test/phase23_subscriptions_ui.test.tsx` | 21 | the delivery-state vocabulary (no word for "sent" a disabled transport can borrow), the no-scheduler disclaimer, per-channel chips rather than one blended badge, controls derived from the catalogue (a PM has no "run now"), the reason requirement refusing a request before it leaves the browser, a manual run that claims nothing was generated, a terminal revoked state, the configuration preview, and an execution list that says "this does not mean healthy" |

Aggregate at the current head:

* backend `tests/unit` + `tests/integration`: **1888 passed, 1 skipped** (the skip is pre-existing and unrelated);
* the *whole* backend tree — `tests/unit`, `tests/security`, `tests/integration`, `tests/e2e`, `tests/postgres`,
  `tests/performance`, `tests/fidelity`, `tests/concurrency` — as CI runs it: **2695 passed, 1 skipped**;
* backend `tests/postgres` (live PostgreSQL 16 via `pgserver`): **79 passed**, and
  `scripts/verify_pg16_migrations.py` reports `tests=79 failed=0 skipped=0` with every registered name present;
* `scripts/verify_migrations.sh`: forward → rollback → re-upgrade at head `0037_report_subscriptions`, **passed**;
* frontend: `tsc --noEmit` clean, **204 passed, 3 skipped** across 24 files, `vite build` succeeds.

Two findings from this verification pass are worth recording because they were *behavioural*, not cosmetic:

1. **A queued manual window was unclaimable.** `_live_execution` treated a `claimed` row with a null lease as
   live, so "Run now" left the subscription permanently deferred: the planner skipped it on every pass because
   the subscription looked busy with work that did not exist. "Live" now means *somebody owns this window* — a
   claim with an owner and an unexpired lease — and the retry claim was narrowed the same way so a tick cannot
   take a window another worker holds.
2. **Phase 23 delivery keys were being re-suffixed by the Phase 19 outbox**, which made every scheduled-report
   delivery key unparseable and silently disabled the delivery-time re-authorisation. The outbox now rewrites
   `rsubn:{subscription}:{execution}:{user}` into `rsub:{subscription}:{execution}:{user}:{channel}`, and a unit
   test pins that transformation as a contract.

CI then found three more, all of which local runs had missed because they ran a narrower set of trees:

3. **A second workflow still pinned the previous migration head.** `idml-format-verify.yml` carries its own
   `EXPECTED_HEAD`, so it failed at the migration-chain step even after the Phase 5 workflow was updated. Both
   workflows now name `0037_report_subscriptions`. The lesson is recorded rather than glossed: a head revision
   reaches CI in more than one place, and a local `verify_migrations.sh` cannot prove a workflow variable.
4. **A Phase 22 guard asserted the wrong property.** `test_the_database_tables_are_the_only_source_of_reporting_figures`
   compared *table names* containing `report` to the single snapshot table. It was wrong in both directions: it
   forbade legitimate policy tables (which is how Phase 23 broke it) and it would have passed a metric table called
   `metric_daily`. It now asserts the property it means, on columns — any reporting table is either the snapshot
   store or holds no payload, no content digest and no metric/aggregate/cache column — and was mutation-tested with
   a `report_metric_cache` table and a `report_snapshot_copy` table, both of which it rejects.
5. **A Phase 18 fixture was date-dependent.** It backdated an overdue stage by 4,000 wall-clock minutes, but the
   deadline is recomputed against a Mon–Fri business calendar, so a stage entered near a weekend could leave the
   next rule (measured in minutes *after* the deadline) still in the future. The suite therefore passed or failed
   depending on the weekday CI ran on. The fixture now backdates two weeks, and a new test pins that the default
   clears the reference policy's 1,440-minute offset for an entry at every hour across four consecutive weeks.
   Running that test against the old 4,000-minute default fails, which is how the fix is shown to address the cause
   rather than the symptom.

Findings 4 and 5 were both failures that a narrow local run could not have shown: 4 needed the `performance` tree
and 5 needed the `integration` tree on a particular day of the week. That is the argument for the whole-tree run
listed above being the number reported, not the subset.

### 6.2 Independent review, third round — recovery must deliver, not only adopt

**P1 — stale recovery finalised a window without distributing its report.** When `_recover_stale` adopted a
snapshot it also wrote `status='succeeded'`, `generation_status='succeeded'`, `delivery_status='pending'`, and
cleared the lease — but it never called `distribute_report` or enqueued anything through the Phase 19 outbox.
The normal path distributes in `_execute_one`; the recovery path did not. So a worker killed after its snapshot
commit left a report that recovery adopted and declared finished while subscribers received nothing, and
`delivery_status='pending'` recorded an intention nobody would ever act on.

Fixed by adding `resume_distribution_for_execution`, called from recovery, which invokes **the same**
`distribute_report` the normal path uses rather than a second implementation — so the live recipient
re-authorisation, the refusal accounting and the outbox deduplication are identical by construction, not by
parallel maintenance. Recovery now finalises honestly: the status is derived from the Phase 19 ledger
(`delivered`/`partial`/`deferred`/`suppressed`), the recipient summary is stored, and the lease is released.

Three details are worth recording because they were decisions, not mechanical edits:

* **A withdrawn instruction withholds.** If the subscription was paused or revoked between generation and
  recovery, the report is **retained as evidence** but nothing is sent, and the execution is recorded
  `withheld` with `withheld_reason`. The same rule was then applied on the execution path, which is the path a
  *graceful* failure actually retries through — until then the two disagreed, and which rule applied depended
  on whether the failed row was lease-bound (recovery) or retryable (execution).
* **Two recoverers must not both resume.** The fence is the recorded owner, the expired lease and the
  delivery status — the acquiring `UPDATE` takes a short live lease, so a second recoverer's
  `lease_expires_at < now` predicate fails. This needed no new status value: adding `delivering` to the closed
  `delivery_status` vocabulary would have required a migration for a state no reader ever observes, so the
  row stays `pending`, which is also the truth.
* **The distribution guard was over-reporting.** On finding an existing in-app delivery, `distribute_report`
  counted every configured channel as `delivered`. That value is normally overwritten by the ledger re-read
  immediately afterwards, so it only ever surfaced for an in-app-suppressed recipient — and it claimed an
  email had been delivered before the transport had run. It now asserts nothing and lets the ledger speak.

**Evidence.** Fault injection now distinguishes the two deaths, because only one of them is a crash: a
`BaseException` (which the tick's own `except Exception` must not catch) leaves the row `running` with a live
lease, exactly as `kill -9` does, and recovery can only act after that lease expires; raising a normal
exception is the *graceful* failure path, which retries through `_execute_one` instead. Both are tested as
what they are. Four integration tests were added and one strengthened: recovery delivers; recovery delivers
exactly once per recipient/channel and a later tick adds nothing; a recipient revoked between generation and
recovery is **suppressed** (not delivered); a subscription revoked in that window is **withheld**. On
PostgreSQL 16, `test_pg16_recovery_resumes_distribution_exactly_once_per_recipient_and_channel` proves the
same on a real server with two eligible recipients and one revoked, asserting the exact set of
recipient/channel pairs, that a second recovery pass adds nothing, and that the final `delivery_status` is
`partial` — the honest answer, since in-app is recorded immediately while email is still queued behind the
Phase 19 worker. All five tests fail against the pre-fix code.

### 6.1 Independent review, second round — two P1 findings

Two defects were reported after the first green CI, both in failure paths that the suite did not exercise.
Both are fixed below, with regression evidence that fails against the previous code.

**P1 — a PM recipient was authorised by the wrong rule.** `ROLE_TOKEN_PROJECT_MANAGERS` is an offered audience
for `project` and `client_delivery`, and `_project_access` resolved a PM through `is_org_manager`, which
includes PM. The reported symptom was the opposite of what the code actually did: a PM was never *refused*
for a project — they were authorised for **every** project in the tenant. That is the more serious direction,
because it is a delivery of one project's figures to a manager of another, and it was invisible because
`is_org_manager` is the correct rule for *reading* a portfolio. The audience rule is now ownership
(`projects.project_manager_id == user.id`), checked for a PM before the manager branch, with cross-tenant and
unmanaged projects remaining refused and admins unchanged. Eight unit tests were added: positive for both
kinds, negative for another manager's project, for an unmanaged project, for a cross-tenant project that even
names the PM, plus delivery-time revocation, delivery-time grant, and the admin non-regression. **Five of them
fail against the previous rule**, which is how the fix is shown to change behaviour rather than merely describe
it. The module docstring already claimed the ownership rule — the defect was a contradiction between the
documented intent and the code, so the docstring now says explicitly why the two rules differ.

**P1 — snapshot creation and execution finalisation were not crash-atomic.** (Precision, per review: this is
**crash recovery**, not one transaction spanning both writes. `create_snapshot` still commits independently and
the execution is finalised afterwards — that is deliberate, because the snapshot is Phase 22 evidence and must
not be rolled back for a Phase 23 bookkeeping failure. What the correction removes is the *orphan* case: the
provenance is committed with the snapshot, and the remaining window is reconciled by recovery rather than
hoped away.) `create_snapshot` committed the
snapshot, and Phase 23 then patched `subscription_id`/`execution_id` onto it in a second statement. A worker
dying in that window left a committed report that did not name its execution; the retry would be refused by
the partial `UNIQUE (execution_id)` and the execution would be stranded as failed against a window that had
actually produced evidence. Three changes:

1. `create_snapshot` gained optional `subscription_id`/`execution_id`/`report_window_key`, written **on the
   inserted row before its commit**. There is now no committed state in which a scheduled snapshot lacks its
   provenance, so the window is closed rather than merely recoverable. Ad-hoc Phase 22 callers are unchanged
   (all three default to `None`), and the audit event records them too.
2. `_recover_stale` **reconciles before it abandons**: if a snapshot exists for the execution, it is adopted,
   the execution is finalised `succeeded` naming it, and an `execution_recovered` event records why. Adoption
   is decided from the database, not from the row's own `snapshot_id` — the two disagree precisely in this
   scenario.
3. `_execute_one` checks for an existing snapshot **before** generating, so a retry that reaches generation
   without a recovery sweep still adopts instead of colliding with the unique index.

Both recovery paths are conditional `UPDATE`s fenced on the recorded owner, the expired lease **and**
`snapshot_id IS NULL`. That last predicate was added because the first version of the fix failed its own new
PostgreSQL test: two concurrent recoverers both adopted the same row and wrote **two** `execution_recovered`
events. The real server caught what SQLite's coarser locking had hidden, which is a good argument for the PG16
half of the evidence existing at all.

Evidence: a fault-injection test monkeypatches `create_snapshot` to commit and then raise, driving a *real*
tick through claim → render → commit → death, then asserting the damaged row is `failed`/retryable, the next
tick produces exactly **one** snapshot, that it is the *original* row (same `content_sha256`, same window, same
payload — a regenerated report would differ and is refused anyway) and that the execution is finalised naming
it. Two further integration tests cover reconciliation directly and the already-has-a-snapshot retry. On
PostgreSQL 16, one test drives the same crash state and runs two concurrent recovery sweeps, asserting one
snapshot, one ledger event and a finalised execution; another asserts provenance is visible on a *fresh*
connection after `create_snapshot` returns, which is what makes it part of the INSERT rather than a later
patch. All three integration tests and both PG16 tests fail against the pre-fix code.


---

## 7. Deployment state

Nothing was deployed. Specifically, and verified rather than asserted:

* **No backend deployment** to staging or production; the branch was pushed only.
* **No infrastructure changes**: `render.yaml`, `vercel.json`, `docker-compose*.yml`, Cloudflare and Neon
  configuration are untouched by this branch.
* **No scheduler activated**: no cron job, no platform scheduler, no systemd timer, no `while True`. The tick
  is a command. `TMU_CAT_OPERATIONS_SCHEDULING_PROVIDER` remains `none` and Phase 23 adds no new provider.
* **No delivery provider activated**: `TMU_CAT_EMAIL_BACKEND` is unchanged; the default remains `disabled`,
  which is exactly the state Phase 23 reports as `Deferred`. No SMTP host, credential or sender address was
  created or configured, and no real customer address was used anywhere in tests (fixtures use the platform's
  own seeded local accounts).
* **No live TMU/ANP integration.**
* Pushing the branch causes CI to build **automated preview deployments** of the frontend (a Vercel preview
  of a static bundle). Those are previews, not a backend deployment, and this document does not claim
  otherwise.

---

## 8. Limitations, stated plainly

1. **Nothing runs unless an operator invokes the tick.** That is deliberate, and it is the same contract as
   Phases 18–20. A subscription with `status='active'` and no invocation accumulates `missed` executions,
   which the health payload reports by count and by name.
2. **Email is inert by default.** `email` channel subscriptions record `pending`→`deferred` rows until an
   operator configures a transport. The UI says `Deferred — transport not configured`, never "Sent".
3. **Clients receive in-app only.** `EMAIL_ELIGIBLE_ROLES` is unchanged; widening it would be a security
   decision for a later phase, not a side effect of this one.
4. **Monthly cadence clamps.** A subscription on day 31 runs on the last day of shorter months; the payload
   says `day_clamped: true` for the affected window rather than silently skipping it.
5. **One window per tick per subscription.** A subscription that missed twenty windows runs at most one
   catch-up window per tick (Phase 20's `run_once` policy), so a long outage does not produce a burst of
   twenty reports.
6. **No cryptographic signing of subscriptions**; the generated report is the evidence, and it already carries
   a content hash verified on read.
7. **The snapshot payload is stored verbatim** (Phase 22 decision, unchanged): a database with a very large
   number of monthly reports grows accordingly. Snapshots are never deleted by this phase.
8. **Tenant equality between an execution and its subscription is a service invariant, not a composite
   foreign key.** `report_subscription_executions.subscription_id` references `report_subscriptions.id`, so a
   row could in principle name a subscription belonging to another organisation. No code path writes one (the
   claim path carries `organisation_id` from the row it loaded), and every read is scoped by `organisation_id`
   in SQL, so such a row would be invisible in both tenants. It is stated here rather than left for a reader
   to discover, and the PG16 suite pins the *reachability* property it does have.
9. **The Phase 19 outbox rewrites Phase 23 keys.** `rsubn:{subscription}:{execution}:{user}` becomes
   `rsub:{subscription}:{execution}:{user}:{channel}` in the delivery ledger. That rewrite is a contract, not
   an implementation detail: the delivery worker parses those keys to re-authorise the recipient at send time,
   and a unit test pins it so a future change to the outbox cannot silently disable the second check.
