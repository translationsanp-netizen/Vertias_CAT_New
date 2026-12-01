# Notification delivery operations guide (Phase 19)

**Scope:** how to operate the durable notification outbox in this release — what runs, what does not,
how to tell a queued email from a delivered one, and what to do when something fails.

**Status of email in this release:** *configuration-dependent.* The code path exists and is tested
against a scripted SMTP server, but **SMTP must not be described as operational until an authorised
operator configures a real provider and observes a message accepted in a completed run.** Until then
every email delivery stays `pending` (or `suppressed` by preference) and is never reported as sent.

---

## 1. What the platform does and does not run

| Action | Who performs it | When |
| --- | --- | --- |
| Write the notification + delivery intent | The application, inside the request/worker transaction | Immediately, atomically |
| Deliver in-app notifications | The same transaction (the notification row *is* the in-app delivery) | Immediately |
| Deliver email | `python -m app.workers.notification_delivery --once` (or the operational cycle) | Only when invoked |
| Evaluate SLA and raise escalations | `python -m app.workers.sla_scheduler --once` (Phase 18) | Only when invoked |
| Both, safely ordered | `python -m app.workers.operational_cycle --once` | Only when invoked |

**The platform runs no scheduler.** There is no background thread for notifications in the application
`lifespan`, no cron entry and no worker service in `render.yaml`. Installed code is not a running
worker: if nobody invokes one of the commands above, queued email stays queued forever and the
administrative console says so ("No delivery run recorded yet").

---

## 2. Invoking the workers

Full details and flags: [`phase19-worker-invocation.md`](phase19-worker-invocation.md).

```bash
# Deliver queued notifications (bounded single pass, then exit)
python -m app.workers.notification_delivery --once

# Recommended on a schedule: SLA evaluation first, then delivery, under an overlap lock
python -m app.workers.operational_cycle --once --json
```

Exit codes (identical for both): `0` success, `1` a step failed, `2` invoked without `--once`,
`3` another operational cycle holds the lock.

---

## 3. Reading delivery state honestly

Every delivery row has exactly one of these states:

| State | Operator meaning | Recipient meaning |
| --- | --- | --- |
| `pending` | Intent recorded; no attempt has happened yet | "Queued" |
| `processing` | A run holds a live lease and is attempting it | "Delivering" |
| `delivered` | **The transport accepted it** (or, for in-app, the notification is committed) | "Delivered" |
| `retryable_failed` | Attempt failed temporarily; `next_attempt_at` says when | "Retrying" |
| `failed` | Permanent failure or attempt budget exhausted | "Failed" |
| `suppressed` | The recipient's preference excluded this channel/category | "Not sent — preference" |
| `unknown` | **Acceptance could not be confirmed** (the process died inside the SMTP call). Terminal, never retried automatically; an administrator must resolve it | "Unconfirmed — needs review" |

Rules that must not be violated when writing runbooks or on-call notes:

* `pending` and `processing` are **not** delivery. Never report them as sent.
* `delivered` for email means *the mail server accepted the message*, not that the human read it.
* `suppressed` is a legitimate outcome, not an error: the user chose it.
* A `deferred` count in a run summary means the row was not attempted at all (no transport configured,
  or a digest window still open). No attempt number was consumed.
* `unknown` is **not** "probably delivered" and **not** "failed". It is the honest statement that the
  platform does not know. Never clear it by marking rows `delivered` by hand: use the audited
  resolution endpoint (section 6.1).
* A run summary reports `reconciled` (expired claims returned to the queue — provably nothing was sent),
  `unconfirmed` (a send made during this run whose acceptance reply was lost) and `needs_reconciliation`
  (all `unknown` outcomes, including both of the above). They are never folded into `delivered` or
  `failed`.

### 3.1 Delivery semantics you may promise a customer

Email delivery is **at-least-once**. Two distinct situations produce it, and both stop in `unknown`
instead of being retried:

* a process dies between the mail server accepting a message and the platform storing that outcome;
* the server accepts the message but its final reply is lost (connection dropped or timed out after the
  body was transmitted) — classified `smtp_acceptance_unconfirmed`.

The design contains that window instead of pretending it away: such a delivery stops in `unknown` and is
never retried automatically, so a duplicate can only happen if an operator explicitly re-queues it
(audited, with `duplicate_risk_accepted: true`). Do not promise exactly-once email delivery.

Message-ID is derived from the delivery id for traceability only. It is **not** a de-duplication
guarantee and must not be used as one in customer communication.

### 3.2 In-app notifications and preferences

In-app is a pull channel, so the recipient's preference is applied where they read:

* a muted category (globally or per category) disappears from the notification list, the unread count
  and "mark all read";
* a muted notification cannot be read or marked read by id — the API returns the same 404 as for
  somebody else's notification;
* re-enabling the channel makes the notification visible again, still unread (nothing is destroyed);
* `security` notifications are never hidden.

### Where to look

* **Recipient:** notification centre (`/notifications`) and `/settings/notifications`.
* **Administrator/PM:** `/admin/notification-delivery` — worker health, queue counts, the ledger with
  filters, immutable attempt history per delivery, and the administrative re-queue action.
* **API:** `GET /api/v1/notifications/operations/{health,topology,deliveries}` and
  `GET /api/v1/notifications/operations/deliveries/{id}/attempts`.

Health comes from `notification_delivery_runs`, written by the worker itself. If
`has_ever_run` is false, nothing has ever been delivered — that is a fact, not a guess.

---

## 4. Configuring email (authorised operator only)

Do **not** invent credentials and do not put them in the repository, a database row or a log.

1. Choose a provider and obtain SMTP credentials out-of-band.
2. Set the environment variables on the service (see
   [`phase19-notification-environment.md`](phase19-notification-environment.md)):

   ```
   TMU_CAT_EMAIL_BACKEND=smtp
   TMU_CAT_EMAIL_SMTP_HOST=<host>
   TMU_CAT_EMAIL_SMTP_PORT=587
   TMU_CAT_EMAIL_SMTP_USE_STARTTLS=true      # or USE_TLS=true on 465, never both
   TMU_CAT_EMAIL_SMTP_USERNAME=<user>
   TMU_CAT_EMAIL_SMTP_PASSWORD=<secret>      # environment only
   TMU_CAT_EMAIL_SMTP_FROM_ADDRESS=<verified sender>
   TMU_CAT_PUBLIC_APP_BASE_URL=https://<public-origin>
   ```

3. Redeploy, then confirm the configuration from the administrative console or:

   ```bash
   curl -s -H "Authorization: Bearer <token>" \
     https://<host>/api/v1/notifications/operations/health
   ```

   `email.backend == "smtp"`, `email.configured == true`, `email.available == true`.
   If neither `TMU_CAT_PUBLIC_APP_BASE_URL` nor (for a split deployment) `TMU_CAT_PUBLIC_FRONTEND_ORIGIN` is set
   the transport reports *not configured*, deliberately: an
   email without a working authenticated link must not be sent.
4. Invoke the delivery worker and confirm a real message is accepted by the provider — a run summary
   with `delivered >= 1` and `transport_backend=smtp`, plus a delivery row that moved to `delivered`
   with an attempt outcome of `accepted`.
5. Only then may the platform be described as sending email.

**Never** verify by using the recipient list of a live translation project, and never send real
translation content: the templates refuse translation content by construction, and a test message
should come from a purpose-made notification (for example a security notice) or a staging tenant.

---

## 5. Failure playbook

### 5.1 `email_not_configured` (deferrals, not failures)

Symptom: run summary `deferred > 0`, deliveries stay `pending`, `email.configured=false`.

Cause: no SMTP transport, or `TMU_CAT_PUBLIC_APP_BASE_URL` unset. This is the expected state of this
release. Action: configure email (section 4) or accept that email is queued-only. **Do not** mark rows
delivered to "clear" them.

### 5.2 `smtp_authentication` (retryable)

The provider rejected the credentials. Check that the secret is present and not stale. Retries continue
with bounded backoff; after the budget is exhausted the row becomes `failed`. Rotate credentials, then
re-queue the affected failures (section 6) once a run succeeds.

### 5.2b `smtp_acceptance_unconfirmed` (ambiguous — **not** retryable)

The server took the message and then the conversation broke before its final reply arrived (or the
connection dropped while the body was being transmitted). The message **may already have been
delivered**, so the delivery becomes terminal `unknown` and is never retried automatically. The run
summary counts it as `unconfirmed` and in `needs_reconciliation`.

Action: check the provider log or ask the recipient, then resolve it (section 6.1). Do **not** re-queue
on suspicion — that is how a duplicate is produced.

### 5.3 `smtp_connection_failure` / `smtp_temporary_failure` (retryable)

These are failures *before* the server accepted the message (connect, EHLO, STARTTLS, login, `MAIL`,
`RCPT`, the `DATA` command) or an explicit 4xx reply. Nothing was delivered, so a retry is safe.

Network, DNS, TLS handshake, provider 4xx (rate limit) or timeout. Usually self-healing on the next
run. If it persists, check egress rules and provider status. Certificate validation is never disabled.

### 5.4 `smtp_recipient_refused` / `smtp_sender_refused` / `smtp_permanent_failure` (terminal)

Wrong address, blocked recipient, unverified sender or policy rejection. The attempt history holds the
class only — never the server's text or the address. Fix the underlying data (user record, sender
verification), then re-queue. Rows reach `failed` and are visible in the console's `Failed` filter.

`MAIL FROM` accepts only `250`; `RCPT TO` accepts `250`, `251` (will forward) and `252` (cannot verify,
will accept). The reply that refuses the envelope decides the class, and the conversation stops there —
`DATA` and the body are never sent after a refusal, so a `503` caused by continuing past a refusal can
never be mistaken for a permanent rejection of the message. A `4xx` at `MAIL` or `RCPT` (greylisting,
rate limiting, a full mailbox) is classified `smtp_temporary_failure` and retried with backoff; treat it
as transient, not as a wrong address.

### 5.5 `max_attempts_exceeded`

The budget (`TMU_CAT_NOTIFICATION_DELIVERY_MAX_ATTEMPTS`, default 5, or a per-row grant) is spent. Treat
it like a terminal failure: fix the cause, then re-queue.

### 5.6 `template_*` errors

A template key/version is missing or refused (unknown version, translation content in the context). This
is a code/config defect, not a provider problem — it is terminal on purpose so the system never sends a
guessed message. Escalate to engineering; do not hand-edit rows.

### 5.7 Stuck `processing`

A runner died. When the lease expires, the next run's reconciliation pass decides between two outcomes,
using the write-ahead attempt marker:

* **no `started` attempt marker** — the runner died before touching the mail server. The row returns to
  the queue (`reconciled` in the summary) and is delivered normally.
* **unfinalised `started` marker** — the runner died during the send. The row becomes `unknown`
  (`needs_reconciliation` in the summary) and the message is **not** sent again.

There is no manual unlock; do not edit `status` or `lease_owner` by hand. The lease
(`TMU_CAT_NOTIFICATION_DELIVERY_LEASE_SECONDS`, default 120, and never shorter than twice the SMTP
timeout plus the margin) exists so a slow-but-successful send cannot be stolen by a second runner.

### 5.8 Exit code `3` from the cycle

Another cycle holds the operational lock. This is the designed behaviour: nothing ran, nothing
duplicated. Confirm a run happened by looking at the console or the run table; if the previous process
died, the lock expires after `TMU_CAT_OPERATIONAL_CYCLE_LOCK_SECONDS` (default 900).

---

## 6. Administrative re-queue (audited)

Requirements: role `admin`, and a written reason of at least 4 characters.

* Allowed only for an **email** delivery in `failed` or `retryable_failed`.
* Refused (HTTP 409) for `delivered` (a successful delivery is never re-sent), for `suppressed` (the
  preference was the user's), and for in-app rows.
* The action sets the row to `pending` with `next_attempt_at = now` and grants a fresh budget
  (`max_attempts = attempt_count + deployment policy`). The attempt counter is **never** reset: history
  is append-only.
* Audit event `notification.delivery_retried` records the reason, previous status and previous error
  class.

Console path: **Delivery Operations → Inspect a failed row → Re-queue delivery**.

### 6.1 Resolving an unconfirmed (`unknown`) delivery (audited)

Requirements: role `admin`, a written reason of at least 4 characters, and a delivery in `unknown`.

```
POST /api/v1/notifications/operations/deliveries/{delivery_id}/resolve
{ "resolution": "confirm_delivered" | "requeue", "reason": "…" }
```

* `confirm_delivered` — you have evidence the message arrived (provider log, recipient confirmation). The
  delivery becomes `delivered`; **nothing is sent**. The attempt stays `unknown` in the history.
* `requeue` — you have evidence it did not arrive. The row goes back to `pending` with a fresh budget and
  **may be sent again**: this is the documented duplicate window, and the audit event records
  `duplicate_risk_accepted: true`.
* Refused (HTTP 409) for any state other than `unknown`, so an ordinary failure cannot be laundered into
  "delivered" and a successful delivery cannot be re-sent through this path.
* Audit event `notification.delivery_reconciled` records the reason, the resolution and the operator.

Console path: **Delivery Operations → filter "Unconfirmed — needs review" → Inspect → Record resolution**.

---

## 7. Volume, limits and known limitations

* `TMU_CAT_NOTIFICATION_DELIVERY_BATCH_SIZE` (default 100) bounds one pass. A backlog needs repeated
  invocations or several workers; there is no infinite drain.
* Two workers may run concurrently (each claims disjoint rows via `SKIP LOCKED` on PostgreSQL 16 and a
  compare-and-set `UPDATE` on SQLite). A batch-wide claim stamp is only a hint: ownership is re-proved
  with an owner-scoped compare-and-set immediately before every send, so a runner whose claim went stale
  sends nothing. Leases are 120 s by default and never shorter than twice the SMTP timeout plus
  `TMU_CAT_NOTIFICATION_DELIVERY_LEASE_MARGIN_SECONDS`.
* Digest mode sends **one email per recipient per run** over the rows that same runner claimed, capped
  at 50 items. A very large volume can therefore produce more than one digest per window — it is not a
  single global batch.
* Only the `in_app` and `email` channels exist. No SMS, push or webhook.
* Email addresses are resolved at send time from the user record; there is no per-tenant SMTP
  configuration and no address override.
* There is no dead-letter *export*; the `failed` filter plus the attempt history is the dead-letter
  list. Exporting it is a follow-up, not a claim of this phase.
* Nothing here changes handover/download/QA authorisation: email is a notification channel, never a
  delivery route.

---

## 8. Backup, restore and the ledger

The delivery ledger lives in the same database as everything else, so existing backup/restore practice
covers it. Two specific rules:

* **Restoring an older backup** can re-queue messages that were delivered afterwards. Check the
  `delivered` rows in the console before invoking the worker after a restore, and prefer invoking with
  `--organisation-id` to bound the blast radius.
* **Downgrading the schema** past `0032` is refused while any delivery, attempt, preference, run or
  lock row exists. That is intentional: the ledger is the evidence of what was sent. Archive it
  explicitly if a downgrade is genuinely required.
