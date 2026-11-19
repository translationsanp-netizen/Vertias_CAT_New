# Phase 19 — implementation report

**Deliverable:** enterprise notification delivery, durable outbox and operational automation.
**Branch:** `arena/cfe8cef3-vertias-cat-new` (the directive's natural name would be
`arena/phase19-notification-delivery`; the actual branch above is what exists and what was pushed).
**Base:** `main` @ `2bda46f417294cd2ebb1e34909f09b117920907f` (Phase 18 merged).
**Migration:** `0032_notification_delivery`, additive, downgrade fail-closed.
**State:** pull request **open — not merged, not deployed**.

---

## 1. Problem statement

Phase 17/18 wrote in-app notifications inside the transaction that produced them. That is correct for
in-app delivery and completely inadequate for email:

* an SMTP call inside a request or inside the SLA worker's per-stage transaction either blocks a
  workflow mutation on a remote server or loses the intent to deliver when the process dies;
* there was no channel model, no delivery state, no attempt history, no per-user preference and no
  operator visibility, so "did the platform tell the reviewer?" had no answer;
* the hosting plan has no broker, no worker service and no cron, so any answer had to work with a
  run-once process and a single relational database.

Phase 19 answers those with a durable outbox in the same database and the same transaction, typed
channels, an append-only attempt ledger, delivery-time preferences, and run-once workers with an
overlap guard — without adding infrastructure the platform cannot operate.

## 2. What changed

### 2.1 Database (one additive migration, `0032_notification_delivery`)

| Object | Purpose |
| --- | --- |
| `notification_deliveries` | one row per `(notification, channel)`: intent, status, lease, attempt counter, next attempt, sanitised last error, template pointer |
| `notification_delivery_attempts` | immutable, append-only attempt history (`accepted` / `retryable_failure` / `terminal_failure` / `suppressed`) |
| `notification_preferences` | per-user, per-organisation channel/category preferences, digest window |
| `notification_delivery_runs` | one truthful row per run-once invocation (worker health) |
| `operational_job_locks` | compare-and-set lock row preventing overlapping operational cycles |
| `notifications.category` | **nullable**; `NULL` means "derive from `kind`", i.e. the pre-Phase-19 meaning |

Constraints enforced by the database: unique `(notification_id, channel)`, unique
`(organisation_id, idempotency_key)`, unique `(delivery_id, attempt_number)`, unique
`(organisation_id, user_id)` on preferences, plus CHECKs on channel, status, attempt/outcome,
`template_version >= 1`, `attempt_count >= 0`, `max_attempts >= 0` (0 = deployment policy), email
frequency and digest window. Indexes cover due-scan per organisation, lease expiry, recipient lookup,
notification lookup and per-organisation run history.

No backfill. No row rewritten. No delivery invented for a historical notification.

### 2.2 Backend

New: `domain/notification_channels.py` (typed catalogue, kind→category derivation, mandatory/urgent
sets, email eligibility), `domain/notification_templates.py` (versioned, deterministic, localisation-
ready templates that refuse translation content), `services/email_transport.py` (SMTP / dev-log /
memory-test / disabled + `email_transport_status`), `services/notification_outbox.py` (enqueue,
effective preferences, backoff, payloads), `services/notification_worker.py` (claim, attempt, retry,
digest, run summary, CLI), `services/notification_service.py` (API layer: catalogue, own detail,
preferences, operations ledger, health, topology, retry — every entry point refuses `client`),
`services/operational_cycle.py` (lock + SLA→delivery cycle + CLI), `api/notification_routes.py`,
`workers/notification_delivery.py`, `workers/operational_cycle.py`.

Modified (additive): `db/models.py`, `config.py`, `domain/diagnostics.py`, `api/schemas.py`,
`main.py`, `security/permissions.py`, `services/sla_service.py`, `services/workflow_service.py`,
`api/enterprise_routes.py` (list shape extended via the shared payload builder), `services/sla_worker.py`
(one sanitised warning on a failed lease).

### 2.3 API surface

| Method | Path | Roles |
| --- | --- | --- |
| GET | `/api/v1/notifications/catalogue` | internal |
| GET/PUT | `/api/v1/notifications/preferences` | internal (self only) |
| GET | `/api/v1/notifications/deliveries` | internal (own) |
| GET | `/api/v1/notifications/{id}` | internal (own; 404 otherwise) |
| GET | `/api/v1/notifications/operations/deliveries` | `admin`, `pm` |
| GET | `/api/v1/notifications/operations/deliveries/{id}/attempts` | `admin`, `pm` |
| POST | `/api/v1/notifications/operations/deliveries/{id}/retry` | `admin` (+ written reason) |
| GET | `/api/v1/notifications/operations/health` | `admin`, `pm` |
| GET | `/api/v1/notifications/operations/topology` | `admin`, `pm` |

Phase 17 `GET /api/v1/notifications`, `POST /{id}/read`, `POST /read-all` keep their paths, order, bound
and keys. Literal segments are registered before `/{notification_id}`; a regression test asserts that
`/preferences`, `/catalogue`, `/deliveries` and `/operations/...` never resolve as ids.

### 2.4 Frontend

`components/NotificationDeliveryViews.tsx` — **Notification centre** (category, per-channel delivery
state, honest "queued is not sent" notice, empty + error states), **Preferences** (channel toggles,
frequency, per-category matrix with locked mandatory rows, audited change note), **Delivery operations**
(worker health with the "no scheduler / installed is not invoked" disclaimer, sanitised transport status,
queue/retry/failed KPIs, filterable ledger, attempt history, admin-only audited re-queue). Routing in
`App.tsx` (`/notifications`, `/settings/notifications`, `/admin/notification-delivery`), nav entries and
a previews/preferences affordance in the shell bell, and Phase 19 shapes in `types/cat.ts` /
`api/client.ts`. Keyboard-operable buttons and labelled inputs throughout; responsive via the existing
design system.

### 2.5 Docs

[`phase19-notification-delivery-architecture.md`](phase19-notification-delivery-architecture.md) (ADR),
[`phase19-notification-operations.md`](phase19-notification-operations.md),
[`phase19-worker-invocation.md`](phase19-worker-invocation.md),
[`phase19-notification-environment.md`](phase19-notification-environment.md),
[`phase19-notification-security-privacy.md`](phase19-notification-security-privacy.md), and a roadmap
entry in [`implementation-roadmap.md`](implementation-roadmap.md).

---

## 3. The sixteen mandatory scenarios, and where each is proved

| # | Scenario | Test |
| --- | --- | --- |
| 1 | Notification + outbox commit atomically | `test_notification_and_delivery_records_commit_together` |
| 2 | Rollback leaves neither | `test_rollback_leaves_neither_notification_nor_delivery` |
| 3 | Duplicate event → no duplicate delivery | `test_replayed_event_does_not_create_a_duplicate_delivery`, `test_one_delivery_per_notification_and_channel_is_enforced_by_the_database` |
| 4 | Concurrent workers claim once | `test_concurrent_workers_claim_each_delivery_at_most_once`, PG16 `test_pg16_concurrent_workers_claim_each_delivery_once` |
| 5 | Expired lease recovery | `test_expired_lease_is_recovered_and_delivered`, `test_interrupted_run_leaves_work_recoverable` |
| 6 | Retryable → bounded backoff | `test_retryable_error_schedules_backoff_and_records_the_attempt`, unit `test_backoff_is_exponential_bounded_and_monotonic`, `test_jitter_is_bounded_and_deterministic` |
| 7 | Permanent failure → terminal | `test_permanent_failure_becomes_terminal_and_is_not_retried`, `test_attempt_budget_exhaustion_is_terminal` |
| 8 | No SMTP credentials in logs/API | `test_credentials_never_appear_in_api_responses`, unit `test_smtp_failures_never_log_credentials_or_recipients`, `test_transport_status_reports_configuration_without_secrets` |
| 9 | Not delivered before transport acceptance | `test_queued_delivery_is_not_reported_as_delivered_before_acceptance`, `test_delivery_status_*` unit cases |
| 10 | Preferences enforced at delivery time | `test_email_preference_is_applied_at_delivery_time`, `test_category_override_suppresses_only_that_category`, `test_digest_holds_non_urgent_mail_but_never_an_urgent_alert`, `test_digest_batches_held_notifications_into_one_email` |
| 11 | Mandatory notifications unsuppressable | `test_mandatory_category_cannot_be_disabled_and_is_audited`, unit `test_mandatory_category_survives_every_override` |
| 12 | Cross-tenant impossible | `test_operations_are_organisation_scoped`, `test_own_notification_detail_includes_delivery_state_without_internals` (404), `test_client_accounts_cannot_use_the_delivery_surface`, `test_clients_are_never_emailed_and_never_receive_internal_alerts` |
| 13 | Admin retry authorised + audited | `test_administrative_retry_is_authorized_audited_and_refuses_delivered` |
| 14 | Successful delivery not re-sendable | `test_successful_delivery_is_never_sent_twice`, plus the 409 in 13 |
| 15 | Interruption/restart correctness | `test_interrupted_run_leaves_work_recoverable` |
| 16 | Phase 17/18 stay green | full-suite run below (2146 passed, 1 skipped) |

Extra coverage beyond the minimum: route-ordering regression, catalogue/defaults self-description,
preferences round-trip and "cannot write another user's preferences", invocation honesty, CLI refusal of
a loop, run-summary arithmetic, email metadata/link content, digest batching, PG16 fail-closed
downgrade, PG16 chain from the Phase 18 head with pre-existing rows preserved, PG16 constraint
enforcement, PG16 concurrent claim disjointness, PG16 operational lock compare-and-set, and 14 frontend
cases (states, empty, error, permission refusal, retry reason gate).

---

## 4. Executed evidence

Every command below was run in this workspace against this branch. Nothing is inferred.

### 4.1 Backend suite (SQLite + suite-wide PostgreSQL cases)

```
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests -o addopts="" -q
2146 passed, 1 skipped, 3 warnings in 566.80s (0:09:26)
```

The single skip is the pre-existing Phase 18 PostgreSQL-only case that skips itself when run outside
`tests/postgres`; it is executed in 4.2.

### 4.2 Live PostgreSQL 16 suite

```
PYTHONPATH=backend backend/.venv/bin/python -m pytest backend/tests/postgres -o addopts="" -q \
  --junitxml=/tmp/pg19/pg16.xml
34 passed, 2 warnings in 47.09s

backend/.venv/bin/python scripts/verify_pg16_migrations.py /tmp/pg19/pg16.xml
PostgreSQL 16 suite: tests=34 failed=0 skipped=0
0020_sdlxliff_format … 0032_notification_delivery migration evidence (…): present, executed and passing.
```

Five of the 34 are new Phase 19 cases (`test_postgresql16_notification_delivery.py`).

### 4.3 SQLite migration chain

```
PYTHONPATH=backend PATH="$PWD/backend/.venv/bin:$PATH" bash scripts/verify_migrations.sh
==> Migration forward + rollback + re-upgrade verification PASSED (head=0032_notification_delivery).
```

### 4.4 Frontend

```
./node_modules/.bin/tsc --noEmit                                  → exit 0, no output
./node_modules/.bin/vitest run                                     → Test Files 19 passed | 1 skipped (20)
                                                                     Tests 126 passed | 3 skipped (129)
npm run build                                                      → ✓ built in 3.48s
                                                                     dist/assets/index-DpgXGVGR.js  768.90 kB │ gzip: 192.52 kB
                                                                     dist/assets/index-CWLuHa_z.css   25.00 kB │ gzip:   5.43 kB
```

### 4.5 Worker CLI smoke (ephemeral SQLite, migrated to `0032`)

```
python -m app.workers.notification_delivery                      → exit 2 ("run-once by design; pass --once")
python -m app.workers.operational_cycle --once --json            → exit 0, ordering ["sla_evaluation","notification_delivery"],
                                                                   lock_acquired true, lock_released true
python -m app.workers.notification_delivery --once               → exit 0, status=succeeded, transport=dev_log,
                                                                   email_configured=False, claimed=0
```

`email_configured=False` is the honest result of an unconfigured environment: nothing was pretended to
be sent.

### 4.6 New test counts on this branch

| Suite | Cases |
| --- | --- |
| `tests/unit/test_phase19_notification_domain.py` | 38 |
| `tests/integration/test_phase19_notification_delivery.py` | 35 |
| `tests/postgres/test_postgresql16_notification_delivery.py` | 5 |
| `src/test/phase19_notification_delivery_ui.test.tsx` | 14 |

---

## 5. Defects found and fixed during implementation

These are recorded because each is now pinned by a test that would fail on the earlier code.

1. **Duplicate delivery keys silently dropped the email row.** A single event key reused for both
   channels violated `(organisation_id, idempotency_key)`, so `ON CONFLICT DO NOTHING` swallowed the
   second row. Keys are now channel-scoped (`…:in_app` / `…:email`) and hashed when they would exceed
   the column width.
2. **Conflict target was too narrow.** The enqueue named only `(notification_id, channel)`, so the
   *other* unique key could surface as an `IntegrityError` and abort the business transaction that
   produced the notification. The insert is now target-less `ON CONFLICT DO NOTHING`.
3. **`SMTPConnectError` was classified as a temporary response.** It is an `SMTPResponseException`
   subclass, so "could not connect" was indistinguishable from "server answered 4xx". Connection-level
   failures are now matched first.
4. **`(delivery_id, attempt_number)` collision.** In-app, suppressed and max-attempts terminal paths
   recorded an attempt without consuming a number, so a suppressed delivery following a retry could
   collide. All attempt writes now go through `begin_attempt()`.
5. **Workflow idempotency key was too coarse.** It keyed on the instance, so re-entering the same stage
   later produced a duplicate-key failure in the producing transaction. It now keys on the stage
   attempt (`execution_id`).
6. **Duplicate escalation recipients aborted the SLA worker's transaction.** A recipient strategy can
   resolve the same person twice (an admin who is also the PM); recipients are now de-duplicated before
   enqueueing.
7. **Digest was documented but not batched.** Held rows shared a fixed due instant but each produced its
   own email. The worker now composes one digest email per recipient per run over the rows it holds,
   recording one `accepted` attempt per member with `provider_name="digest"`.
8. **Timestamps were serialised without an offset**, so a browser would read stored UTC as local time.
   All delivery/attempt timestamps are now ISO-8601 with an explicit `+00:00`.
9. **The health endpoint reported the ambient process settings** rather than the application's settings,
   which made it claim `memory_test`/`disabled` inconsistently. It now receives the app's settings
   through the router.
10. **The Phase 17 list endpoint did not carry the new state.** It now delegates to the shared payload
    builder, so the bell popover and the notification centre cannot drift.

## 6. Security boundaries verified

Cross-tenant reads and retries are impossible (org scoping plus identical 404s); `client` accounts are
refused by every Phase 19 entry point even though the portal boundary permits the path prefix; client
recipients never get an email delivery row; the worker re-verifies delivery↔notification↔user binding
before sending; administrative re-queue requires `admin` plus a written reason and is audited; preference
changes are audited with before/after; credentials, addresses, server banners and message bodies never
reach the database, the API or the logs; templates refuse translation content and non-absolute links.

## 7. Limitations, stated plainly

* **Email is configuration-dependent, not operational.** No real provider was configured, and no
  credential was invented. SMTP is exercised only against a scripted in-process server. Until an
  authorised operator configures a provider and observes a message accepted in a completed run, email
  must be described as *queued*.
* **No scheduler exists.** Nothing delivers email unless an operator or an external scheduler invokes a
  run-once command. The console and the docs say so; `render.yaml` is unchanged.
* **No broker, no always-on worker.** Consequence: latency is bounded by how often the command is
  invoked, and a backlog requires repeated invocations.
* **Digest is per-run, not global.** A very large volume can produce more than one digest email per
  window.
* **No dead-letter export.** The `failed` filter plus the attempt history is the dead-letter list;
  exporting it is a follow-up.
* **No SMS/push/webhook channel**, no per-tenant SMTP, no read receipts.
* CI on the exact final head is reported separately in the pull request; job logs are not readable from
  this sandbox, so this report does not claim CI conclusions it did not observe.
