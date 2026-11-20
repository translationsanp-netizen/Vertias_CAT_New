# Phase 19 — Enterprise notification delivery, durable outbox & operational automation

**Status:** implemented on the workspace branch, pull request **open for review — not merged, not deployed**.
**Base:** `main` @ `2bda46f417294cd2ebb1e34909f09b117920907f` (Phase 18 merged).
**Branch:** `arena/cfe8cef3-vertias-cat-new`.
**Migration:** `0032_notification_delivery` (additive; `0031_sla_automation` → `0032_notification_delivery`).

This is the architecture decision record required *before* implementation. It records what was
inspected on `main`, every decision that constrains the implementation, and — deliberately — what is
**not** claimed. Anything marked **[not claimed]** must not be repeated as if it were delivered.

---

## 0. What was inspected on `main` before any code was written

| Area | What actually exists on `main` | Consequence for Phase 19 |
| --- | --- | --- |
| In-app notifications | `app.security.permissions.emit_org_notification()` writes one `notifications` row inside the caller's transaction; refuses `client` recipients unless explicitly allowed | **Extend** this function. Do not add a second notification writer. |
| Notification reads | `GET /api/v1/notifications`, `POST /{id}/read`, `POST /read-all` in `app/api/enterprise_routes.py` | Keep paths and shapes; add keys only. |
| Audit | `record_audit_event()` → append-only `audit_events` | Reuse verbatim for preference changes and administrative retries. |
| Tenant isolation | `ActorContext` (user, org, role) + `enforce_client_portal_boundary` in `app/main.py` | Reuse; the client boundary allows `/api/v1/notifications*`, so the **service layer** must refuse client accounts explicitly. |
| Durable worker precedent | `app/services/password_reset_outbox.py` (lease columns, attempt counting, backoff, terminal states, `--once` CLI), Phase 18 `sla_worker.py` (`sla_evaluation_leases`, `sla_evaluation_runs`, `FOR UPDATE SKIP LOCKED`, sanitised run summary) | Copy the *pattern*, not the code. Phase 19 needs its own ledger and its own summary. |
| Startup hooks | `app/main.py` `lifespan` starts the password-reset outbox thread | **No notification-delivery loop is started there.** See decision 5. |
| Email providers | `app/services/password_reset_delivery.py` has a **reset-specific** transport (dev-safe log / SMTP) | A separate, notification-specific abstraction. The reset outbox carries a single-use token envelope; notifications must never grow that capability. |
| Deployment | `render.yaml`: Docker web service, `plan: starter`, SQLite on `/var/data`, **no cron, no worker service** | Run-once CLIs only. No always-on loop, no broker, no `render.yaml` change. |
| Frontend | `components/EnterpriseShell.tsx` (bell popover, nav), `App.tsx` routing, `styles/app.css` design system, `test/phase18_sla_automation_ui.test.tsx` | Extend this surface; no second design system and no second notification UI. |
| Tests | `tests/unit` (pure), `tests/integration` (real app on SQLite), `tests/postgres` (live PostgreSQL 16 via `pgserver`), `scripts/verify_migrations.sh`, `scripts/verify_pg16_migrations.py` | Same three tiers; both verifiers must know the new head and the new test names. |

---

## 1. Delivery model: transactional outbox, in the *same* database and the *same* transaction

**Decision.** `notification_deliveries` is a ledger, not a queue server. One row per
`(notification, channel)` is inserted by `emit_org_notification()` **inside the caller's transaction**,
immediately after `session.flush()` of the notification row.

Consequences, all of them tested:

* a committed notification can never lose its delivery intent (atomic commit);
* a rollback leaves neither the notification nor a delivery row (atomic rollback);
* there is no "publish then persist" window, no broker, no message id to lose;
* the in-app channel row is written **at insert time in the same transaction**, and its state is the
  recipient's real preference decision: `delivered` (with an `accepted` attempt, `provider=in_app`) when
  the category is visible in-app, `suppressed` (reason `preference_disabled`) when the user muted the
  channel or that category. It is never `delivered` merely because a notification exists;
* the email channel row is `pending` and can only be moved by the run-once worker.

**In-app is a pull channel, so the read path enforces preferences too.** The notification list, the
unread count (`/api/v1/auth/me`), the single-notification read and "mark all read" all apply
`notification_service.in_app_visibility_predicate()`, which resolves the same effective preferences the
worker uses. A muted category disappears from all four; a muted row returns the same 404 as somebody
else's row when addressed by id; "mark all read" leaves it untouched so it is still unread when the
user re-enables the channel. Mandatory categories (`security`) are never hidden. Without this the
in-app switch would be cosmetic, which is exactly the defect this revision fixes.

**Why not duplicate the in-app notification?** The `notifications` table remains the single record of
"what the user is told". `notification_deliveries` rows carry *delivery* state (channel, status,
attempts, lease, next attempt) and no user-facing copy, so the two cannot disagree about content.

### 1.1 Delivery lifecycle

```
(insert, same txn as the notification)
   in_app ──► delivered          (preference allows; attempt #1 provider=in_app, outcome accepted)
          └─► suppressed         (user muted the channel/category; reason preference_disabled)

   email ──► pending ──claim──► processing ──accepted──► delivered
                ▲                  │  │
                │                  │  ├─retryable failure & budget left─► retryable_failed ──► (due) pending
                │                  │  ├─permanent failure or budget exhausted─► failed   (terminal)
                │                  │  └─process died during the send─► unknown (terminal, operator-resolved)
                └── preference disallows (checked at delivery time) ───► suppressed (terminal)
```

* `pending` → `processing` happens only through `claim_deliveries()` (SKIP LOCKED on PostgreSQL 16,
  compare-and-set `UPDATE … WHERE status IN (…) AND next_attempt_at <= now AND (lease_expires_at IS NULL
  OR lease_expires_at <= now)` on SQLite), which returns the rows the caller actually won.
* A claim alone never consumes an attempt number. Attempt numbers are consumed by
  `begin_send_attempt()` (email) or `begin_attempt()` (in-app/suppression) at the moment a real attempt
  is recorded, so `(delivery_id, attempt_number)` can never collide — including when a suppressed
  delivery follows a retried one.
* Terminal states: `delivered`, `failed`, `suppressed`, `unknown`. Nothing moves out of them except an
  audited administrative action (decisions 6 and 7).

### 1.1.0 The run always reads a current clock

A run performs bounded work, but "bounded" is not "instant": a batch of slow sends can take many
minutes. The worker therefore takes a **fresh clock reading for every claim, every lease renewal, every
attempt and every status transition**, and uses the run-start value only for the run's own
`started_at`/duration. Reusing a run-start timestamp would mean a later delivery renewing its lease to
an instant that has already passed — an immediately-stealable row, which is the very race the
ownership check is meant to prevent. `now_fn` is injected for tests, so the clock is a single seam.

### 1.1.1 Ownership is re-established immediately before every send

A batch-wide lease stamp is a *hint*, not a guarantee: a batch of 100 rows with one expiry can go stale
while the runner is still working through it. Two mechanisms make that harmless:

1. **Renewal, not renewal-by-hope.** Immediately before the transport call,
   `begin_send_attempt()` runs `UPDATE notification_deliveries SET lease_expires_at = now + ttl WHERE id
   = :row AND status = 'processing' AND lease_owner = :me` and requires `rowcount == 1`. A worker whose
   claim was taken over fails the compare-and-set, sends nothing, consumes no attempt and returns
   `skipped`/`lease_lost`. The check reads the database, never the runner's possibly stale ORM object.
2. **A lease that outlives the transport.** `Settings.effective_delivery_lease_seconds()` is
   `max(configured, 2 × SMTP timeout + margin)`, so a slow-but-successful SMTP exchange cannot outlive
   its own lease. `TMU_CAT_NOTIFICATION_DELIVERY_LEASE_MARGIN_SECONDS` is the margin (default 60 s).
3. **Owner-scoped abandonment.** `_abandon_lease()` will only clear a lease it still owns
   (`lease_owner == worker_id`), so a stale runner cannot hand a newer owner's row to a third runner.

### 1.1.2 Semantics: at-least-once, never silently exactly-once

SMTP has no transaction to roll back and no way to ask a server "did you accept message X?" after the
fact. If the server accepts a message and the process dies before storing the outcome, the platform
cannot distinguish "sent" from "not sent". Phase 19 therefore states **at-least-once**, and closes the
dangerous side of that window:

* Before the external send, attempt `N` is persisted with outcome `started` (a *write-ahead* marker) in
  the same committed transaction as the lease renewal.
* Any claim that expires with an unfinalised marker is moved to `unknown` by
  `reconcile_expired_claims()`, which runs before every claim pass. `unknown` is **terminal and never
  retried automatically** — the possible duplicate cannot be produced by a retry loop.
* An administrator resolves it explicitly through
  `POST /api/v1/notifications/operations/deliveries/{id}/resolve` with a written reason and an audit
  event (`notification.delivery_reconciled`): `confirm_delivered` records that the message arrived and
  sends nothing; `requeue` deliberately accepts the duplicate risk, and the audit metadata says so
  (`duplicate_risk_accepted: true`).
* Message-ID is *not* a de-duplication mechanism and is not described as one: it is derived from the
  delivery id for traceability only. Servers are not obliged to honour it.

**A lost acceptance reply is ambiguous, not retryable.** `smtplib` raises `SMTPServerDisconnected` both
when a connection dies before anything was sent and when the server's final reply is lost after it took
the message. The transport therefore drives the SMTP conversation explicitly (`MAIL`, `RCPT`,
`DATA`, body, final reply) and records the phase it had reached:

| Phase when the failure surfaced | Outcome |
| --- | --- |
| connect, EHLO, STARTTLS, login, `MAIL`, `RCPT`, the `DATA` command | retryable (`smtp_connection_failure` / `smtp_transport_failure`) — no message content reached the server |
| an **explicit** reply at any step (auth, refused recipient/sender, 4xx/5xx to `DATA` or to the body) | retryable or terminal by SMTP code, never ambiguous |
| while transmitting the body, or waiting for the final reply, with **no reply at all** | **ambiguous** (`smtp_acceptance_unconfirmed`) → terminal `unknown`, never retried |

Ambiguity is terminal on purpose: an automatic retry is precisely how a message that already arrived
gets delivered twice. The completion of that conversation is also why the transport encodes the body
itself (CRLF line endings, dot-stuffing, terminating `.`), rather than relying on `smtplib`'s own
send path that hides the phase.

**Envelope replies are read, not assumed.** `smtplib.SMTP.mail()` and `SMTP.rcpt()` **return**
`(code, response)`; they raise nothing for an ordinary refusal — only the higher-level `sendmail()`
converts those codes into `SMTPSenderRefused` / `SMTPRecipientsRefused`. A transport that ignores the
returned tuple would keep going after a `450`/`451`, get a `503 bad sequence of commands` from the next
command, and record a *transient* refusal as a permanent failure. So every envelope reply is checked
before the next command is issued:

| Step | Accepted replies | Anything else |
| --- | --- | --- |
| `MAIL FROM` | `250` | `4xx` → retryable (`smtp_temporary_failure`); `5xx` → terminal (`smtp_sender_refused`) |
| `RCPT TO` | `250`, `251` (will forward), `252` (cannot verify, will accept) | `4xx` → retryable (`smtp_temporary_failure`); `5xx` → terminal (`smtp_recipient_refused`) |
| `DATA` | `354` | `4xx` → retryable; `5xx` → terminal |
| end of body | `250`, `251` | `4xx` → retryable; `5xx` → terminal |

A refusal ends the conversation immediately: `DATA` and the body are **not** sent, so the failure class
always comes from the reply that actually refused the message. `251`/`252` are success, not refusal, and
are recorded as an accepted send.

**Teardown cannot change the outcome.** `smtplib.SMTP` used as a context manager sends `QUIT` from
`__exit__` and raises `SMTPResponseException` when the reply is not `221`. That would either replace the
exception being classified (hiding the phase) or fire after an accepted send and turn it into a
retryable failure. The connection is therefore closed explicitly in a `finally:` block, and a failed
`QUIT` is ignored: it says nothing about whether the message was accepted.

### 1.2 What is stored

`organisation_id`, `notification_id`, `recipient_user_id`, `channel`, `category`, `status`,
`idempotency_key`, `template_key`, `template_version`, `attempt_count`, `max_attempts`, `next_attempt_at`,
`lease_owner`, `lease_expires_at`, `last_error_class`, `last_error_at`, `provider_message_id`,
`delivered_at`, `suppressed_reason`, `created_at`, `updated_at`.

**No** recipient email address, no subject/body copy, no SMTP credential, no token. The address is
resolved from `users` at delivery time, which is also why recipient substitution is impossible: the row
binds a *user id*, and the worker re-verifies that the delivery, the notification and the user agree on
both organisation and user before anything is sent.

### 1.3 Idempotency

Two unique constraints, both enforced by the database:

| Constraint | Guarantees |
| --- | --- |
| `(notification_id, channel)` | one delivery row per channel per notification, ever |
| `(organisation_id, idempotency_key)` | a replayed originating event cannot enqueue a second delivery |

`idempotency_key` is `"{event}:{channel}"`, scoped by the caller when it knows the event identity
(escalation identity, workflow transition identity) and derived from the notification id otherwise. The
channel suffix is required because the *same* event legitimately produces one row per channel; without
it the in-app row would silently swallow the email row (`ON CONFLICT DO NOTHING`), which is exactly the
defect the integration suite caught during development.

---

## 2. Email provider abstraction

**Decision.** `app/services/email_transport.py` defines a narrow protocol — `backend_name`,
`is_available()`, `send(EmailMessageData) -> EmailSendResult` — with four implementations:

| backend | when | behaviour |
| --- | --- | --- |
| `smtp` | `TMU_CAT_EMAIL_BACKEND=smtp` + host + from-address | real `smtplib` send, TLS or STARTTLS, explicit timeouts |
| `dev_log` | `auto` in a development environment | logs a *sanitised* line; never claims delivery |
| `memory_test` | integration tests only; refused in hardened environments | captures messages in-process |
| `disabled` | `auto` in a hardened environment, or an unconfigured `smtp` | fails closed: the worker leaves rows queued |

**Honesty rules, all enforced in code and tested:**

* a message is recorded `delivered` **only** when the server accepted it during an attempt;
* queueing, leasing and retrying never imply delivery;
* if the transport is unavailable the worker **defers** the row: no attempt is consumed, the status
  stays `pending`, and the run summary reports `deferred`;
* a missing `TMU_CAT_PUBLIC_APP_BASE_URL` is treated as "email is not configured", because an email with
  no authenticated link is useless — the row stays queued instead of being sent a dead end.

**Error taxonomy** (persisted as a *class name only*): `smtp_authentication` (retryable),
`smtp_recipient_refused` (terminal), `smtp_sender_refused` (terminal), `smtp_tls_unsupported` (terminal),
`smtp_connection_failure` (retryable), `smtp_temporary_failure` (retryable),
`smtp_permanent_failure` (terminal), `smtp_transport_failure` (retryable). Server responses, banners,
addresses and credentials are never persisted, returned through the API, or logged.

**Timeouts and TLS.** `TMU_CAT_EMAIL_SMTP_TIMEOUT_SECONDS` bounds connection *and* operation time;
`TMU_CAT_EMAIL_SMTP_USE_TLS` (implicit, usually 465) and `TMU_CAT_EMAIL_SMTP_USE_STARTTLS` (usually 587)
are mutually exclusive and validated at startup. Certificate validation uses the platform default
context (`ssl.create_default_context()`); there is no "ignore certificate" switch.

**Templates.** `app/domain/notification_templates.py` holds a versioned catalogue
(`notification_workflow_assignment`, `…_reassignment`, `…_returned`, `notification_sla_warning`,
`…_sla_overdue`, `notification_escalation`, `notification_escalation_update`,
`notification_delivery_available`, `notification_security`, `notification_generic`, `notification_digest`).
The delivery row stores `(template_key, template_version)`, so an already-queued message keeps the exact
wording it was queued with. Rendering is deterministic (no clock, no locale drift), resolves `en-US` for
every locale in this release and falls back explicitly, refuses unknown versions instead of
substituting, strips CR/LF from the subject, and refuses any context carrying translation content
(see below). An email contains structured metadata only: the category label, the recipient's display
name, an optional project/stage name *when a structured field supplies it*, and an absolute
authenticated link.

**The guard is an allowlist, and no notification text is forwarded at all.** `ALLOWED_CONTEXT_KEYS`
enumerates every field a renderer may receive (labels, bounded state names, timestamps, display name,
absolute links); anything else is refused with `TemplateContextRefused`, and digest items may carry a
category label only. `notification_worker._template_context()` no longer reads `notifications.title` or
`notifications.body`: producer-supplied free text is exactly the channel confidential source/target
strings would travel along, and a key-name blocklist cannot reason about *values*. Because the email no
longer carries project/stage names, the workflow templates drop those clauses when the metadata is
absent instead of filling in "a project". Detail stays behind the login.

---

## 3. Preferences

**Decision.** `notification_preferences` is per user **within an organisation**
(`UNIQUE(organisation_id, user_id)`), resolved at *delivery time* by
`notification_outbox.effective_preferences()`.

* Defaults: in-app **on**, email **off**, `immediate`. Nothing starts emailing on upgrade.
* Mandatory categories (`security`) can never be disabled or overridden — refused by the API (422
  `NOTIFICATION_PREFERENCE_INVALID`) *and* ignored by the resolver, so a hand-edited row cannot silence
  a security notice. The read path repeats the check (`channels.in_app_visible()`), so a security
  notice stays visible even with every switch off.
* The in-app switch is enforced in three places, and each is tested: the enqueue status
  (`delivered` vs `suppressed`), the read path (list, unread count, read, read-all), and the worker's
  in-app branch for rows that are still queued.
* Urgent categories (`sla_warning`, `sla_overdue`, `escalation`, `escalation_update`, `security`) are
  never held for a digest.
* `daily_digest` holds non-urgent email until `created_at + digest_window_seconds` (a fixed instant
  derived from the row, so a row cannot creep forward on every poll) and then sends **one combined
  digest email** per recipient per run, with one `accepted` attempt per member (`provider_name="digest"`).
  Because only rows already claimed by the same runner are combined, a large volume can produce more
  than one digest in a window — stated in the operations guide rather than hidden.
* The endpoint takes **no** user parameter: the authenticated actor is always the subject, so there is
  no way to write another user's preferences.
* Every change is audited (`notification.preferences_updated`) with before/after state and an optional
  written reason. No secrets or content are in that payload.

---

## 4. Worker invocation and operational limits

**Decision.** Two run-once commands, no always-on loop, no scheduler:

```
python -m app.workers.notification_delivery --once [--batch-size N]
                                                   [--organisation-id ID] [--max-organisations N]
python -m app.workers.operational_cycle     --once [--sla-batch-size N] [--delivery-batch-size N]
                                                   [--max-organisations N] [--organisation-id ID] [--json]
```

* `--once` is **mandatory**. Invoking without it exits `2` rather than starting an unintended loop.
* The cycle runs `sla_evaluation` **then** `notification_delivery`, so an escalation raised in a cycle
  is deliverable in that same cycle (proved by an integration test that creates a genuinely overdue,
  calendar-backed stage and observes the escalation email accepted in the same cycle).
* Overlap is prevented by a compare-and-set row in `operational_job_locks`
  (`INSERT … ON CONFLICT DO UPDATE … WHERE expires_at <= now OR released_at IS NOT NULL RETURNING
  lock_key`), which behaves identically on SQLite and PostgreSQL 16. A second concurrent cycle exits
  `3` having done nothing.
* Exit codes: `0` all steps succeeded, `1` at least one step failed, `2` misuse, `3` lock held.
* Bounded work: `--batch-size` (default `TMU_CAT_NOTIFICATION_DELIVERY_BATCH_SIZE=100`), bounded
  claims, bounded digest group (50), bounded backoff (`base`, `max`, jitter).
* Every run writes a `notification_delivery_runs` row (counters, transport backend, whether email was
  configured, duration). Worker health is read from that table — never inferred.
* **[not claimed]** A scheduler. The UI and the docs state that the platform runs none, and that
  installed code is not a running worker. `render.yaml` is unchanged.

---

## 5. Security boundaries

* **Tenant isolation**: every read and write is filtered by `actor.organisation_id`; the worker's own
  queries are organisation-scoped or explicitly global (cycle lock only).
* **Ownership**: a user reads only notifications and deliveries addressed to them. "Does not exist" and
  "belongs to someone else" return the same 404.
* **Client portal**: the boundary permits `/api/v1/notifications*`, so every Phase 19 service function
  refuses `client` accounts with `403 AUTHORIZATION_DENIED`. Client recipients additionally never get an
  email delivery row at all, so email can never become an alternate route around handover/download
  authorisation.
* **Administrative operations**: reading the organisation ledger requires `admin`/`pm`; re-queueing a
  failed delivery and resolving an unconfirmed (`unknown`) delivery both require `admin` plus a written
  reason (4–500 characters) and are audited (`notification.delivery_retried`,
  `notification.delivery_reconciled`). Neither path can turn an ordinary failure into "delivered", and
  neither can re-send a delivery that already succeeded.
* **No credential leakage**: credentials live only in the process environment, are never stored, never
  returned by an API and never logged. The health endpoint reports booleans and a sanitised note, not a
  host, user or password. `mask_recipient()` keeps only the domain for any diagnostics.
* **No content leakage**: templates accept allowlisted structured metadata only and the worker forwards
  no notification title/body text at all, so a confidential source/target string has no route into an
  email even if a producer writes it into the notification. The attempt/ledger payloads carry error
  *classes* only. Ordinary recipients never see the sanitised error class; managers do.

---

## 6. Retry and dead-letter semantics

* Retryable failures back off exponentially (`base × 2^(n-1)`, capped at `max`) with deterministic
  jitter derived from the delivery id, so a schedule is reproducible in an incident review while a
  batch of failures does not retry in lockstep.
* When the budget is exhausted the delivery becomes `failed` (terminal) with
  `error_class="max_attempts_exceeded"`; the attempt history is preserved.
* `max_attempts = 0` on a row means "use `TMU_CAT_NOTIFICATION_DELIVERY_MAX_ATTEMPTS`".
* An administrator can re-queue a `failed`/`retryable_failed` **email** delivery with a written reason.
  The action never resets `attempt_count` (the history is append-only); it grants a fresh budget
  (`max_attempts = attempt_count + deployment policy`) and sets the row back to `pending` with
  `next_attempt_at = now`. It is refused for `delivered` (409 — a successful delivery is never re-sent),
  for `suppressed` (409 — the preference was the user's decision), and for in-app rows.
* Audit event: `notification.delivery_retried` with the reason, the previous status and the previous
  error class.
* **Ambiguous acceptance** (`unknown`) is never auto-retried. It is resolved through
  `POST /api/v1/notifications/operations/deliveries/{id}/resolve` with `confirm_delivered` (records that
  the message arrived; nothing is sent) or `requeue` (returns it to the queue and records
  `duplicate_risk_accepted: true`). Audit event: `notification.delivery_reconciled`.
* A run that reconciles rows reports `reconciled` (returned to the queue, nothing was sent) and
  `needs_reconciliation` (moved to `unknown`) separately in its summary and CLI line, so a run can never
  imply a delivery that was not attempted. `GET /api/v1/notifications/operations/health` counts
  `needs_reconciliation` next to the other states. A delivery made ambiguous *during* the run is counted
  as `unconfirmed` and also adds to `needs_reconciliation`; the run summary arithmetic is
  `delivered + suppressed + deferred + retried + failed + skipped + unconfirmed == claimed`, and
  `notification_delivery_runs.unconfirmed` stores that figure so the console never under-reports it.

---

## 7. Backward compatibility

* `0032` only **adds**: five tables, one nullable column (`notifications.category`), indexes. No
  existing column is changed, renamed or dropped; no row is rewritten and no delivery is fabricated for
  historical notifications.
* A pre-Phase-19 notification reads with `category = NULL` and resolves from `kind`
  (`sla_escalation` → `escalation`, `workflow_stage_assigned` → `workflow_assignment`, …).
* `GET /api/v1/notifications` keeps its path, order, 40-row bound and existing keys; it gains
  `category`, `category_label` and `deliveries`.
* Phase 17/18 behaviour is unchanged: the Phase 17 workflow and Phase 18 SLA suites must stay green
  (they do; see the implementation report for exact counts).
* Two behaviour changes are deliberate and are the point of this revision: a recipient who muted in-app
  no longer sees that category in the list/unread count (previously the switch was cosmetic), and email
  bodies no longer include notification text (previously the notification body was forwarded as a
  template `summary`). Both are narrower than before — no notification is lost, and the authoritative
  `notifications` row is untouched.
* Downgrade **fails closed**: if any delivery, attempt, preference, run or lock row exists, `0032 →
  0031` raises before dropping anything, because the ledger is the evidence of what was sent, to whom,
  when and with which attempt outcome. An operator may archive the ledger explicitly and then proceed.

---

## 8. Deliberate non-goals

* No Redis, Celery, RabbitMQ, Kafka or any broker; no queue service; no external scheduler.
* No always-on worker thread in `lifespan`; no change to `render.yaml`, Cloudflare or any deployment
  configuration.
* No SMS, push or webhook channels in this release (the channel model is typed and extensible).
* No per-organisation SMTP configuration (environment only) and no third-party email SDK.
* No digest of *urgent* alerts; no user-suppressible security notifications.
* No claim that SMTP works: it is "configuration-dependent" until an authorised operator configures a
  real provider and observes an accepted message in a completed run.
* No claim of exactly-once email delivery: the contract is **at-least-once**, with an ambiguous
  acceptance isolated in the terminal `unknown` state and never retried automatically.
* No structured per-notification metadata channel in this release, so workflow/SLA emails identify the
  notification by category and link rather than by project/stage name. Adding a structured, allowlisted
  metadata field to `notifications` is the documented follow-up.
