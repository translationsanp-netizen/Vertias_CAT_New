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
* the in-app channel row is `delivered` at insert time, because the notification row *is* the in-app
  delivery. The attempt ledger records that fact (`in_app` provider, outcome `accepted`);
* the email channel row is `pending` and can only be moved by the run-once worker.

**Why not duplicate the in-app notification?** The `notifications` table remains the single record of
"what the user is told". `notification_deliveries` rows carry *delivery* state (channel, status,
attempts, lease, next attempt) and no user-facing copy, so the two cannot disagree about content.

### 1.1 Delivery lifecycle

```
(insert, same txn as the notification)
   in_app ─────────────────────────► delivered          (attempt #1 recorded, provider=in_app)

   email ──► pending ──claim──► processing ──accepted──► delivered
                ▲                  │  │
                │                  │  └─retryable failure & budget left─► retryable_failed ──► (due) pending
                │                  └─permanent failure or budget exhausted─► failed   (terminal)
                └────── preference disallows (checked at delivery time) ───► suppressed (terminal)
```

* `pending` → `processing` happens only through `claim_deliveries()` (SKIP LOCKED on PostgreSQL 16,
  compare-and-set `UPDATE … WHERE status IN (…) AND next_attempt_at <= now AND (lease_expires_at IS NULL
  OR lease_expires_at <= now)` on SQLite), which returns the rows the caller actually won.
* A claim alone never consumes an attempt number. Attempt numbers are consumed by
  `begin_attempt()` at the moment a real attempt is recorded, so `(delivery_id, attempt_number)` can
  never collide — including when a suppressed delivery follows a retried one.
* Terminal states: `delivered`, `failed`, `suppressed`. Nothing moves out of them except an
  administrative re-queue (decision 6).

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
(`source_text`, `target_text`, `segment_text`, `document_content`, `body`). An email contains metadata
only: category label, project/stage names already present in the in-app title, and an absolute
authenticated link.

---

## 3. Preferences

**Decision.** `notification_preferences` is per user **within an organisation**
(`UNIQUE(organisation_id, user_id)`), resolved at *delivery time* by
`notification_outbox.effective_preferences()`.

* Defaults: in-app **on**, email **off**, `immediate`. Nothing starts emailing on upgrade.
* Mandatory categories (`security`) can never be disabled or overridden — refused by the API (422
  `NOTIFICATION_PREFERENCE_INVALID`) *and* ignored by the resolver, so a hand-edited row cannot silence
  a security notice.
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
  failed delivery requires `admin` plus a written reason (4–500 characters) and is audited.
* **No credential leakage**: credentials live only in the process environment, are never stored, never
  returned by an API and never logged. The health endpoint reports booleans and a sanitised note, not a
  host, user or password. `mask_recipient()` keeps only the domain for any diagnostics.
* **No content leakage**: templates refuse translation content, and the attempt/ledger payloads carry
  error *classes* only. Ordinary recipients never see the sanitised error class; managers do.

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
