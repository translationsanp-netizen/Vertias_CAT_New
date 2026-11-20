# Phase 19 — implementation report

**Deliverable:** enterprise notification delivery, durable outbox and operational automation.
**Branch:** `arena/cfe8cef3-vertias-cat-new` (the directive's natural name would be
`arena/phase19-notification-delivery`; the actual branch above is what exists and what was pushed).
**Base:** `main` @ `2bda46f417294cd2ebb1e34909f09b117920907f` (Phase 18 merged).
**Migration:** `0032_notification_delivery`, additive, downgrade fail-closed.
**State:** pull request **open — not merged, not deployed**.

**Revision 4 (this document).** A third review of revision 3 (`dc9076c`) found one further P1 defect:
`_transmit()` ignored the `(code, response)` tuples returned by `SMTP.mail()`/`SMTP.rcpt()`, so an
ordinary transient envelope refusal could be misread as a permanent failure (P1-G, §5.0c). It also asked
for the Phase 18 recalculation test to be made deterministic rather than left red — a test-only change,
justified and recorded separately (§4.1b).

**Revision 3.** A second review of revision 2 (`c8b9b87`) found two further P1 defects — a stale batch
timestamp (P1-E) and an ambiguous SMTP disconnect classified as retryable (P1-F). Both were real, both
are fixed and pinned by tests that were verified to fail on the pre-fix behaviour (§5.0b).

**Revision 2.** An independent technical review of revision 1 (`5ccd01c`) raised four
P1 blockers, all of which were reproduced and fixed here; §5.0 records them and §3 lists the new tests.
Nothing in revision 1 was merged or deployed in between, and the migration was still unreleased, so the
two new enum values (`unknown` status, `started`/`unknown` attempt outcomes) are folded into `0032`
rather than added as a `0033`.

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
| POST | `/api/v1/notifications/operations/deliveries/{id}/resolve` | `admin` (+ written reason) — resolves `unknown` only |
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
queue/retry/failed/**needs-review** KPIs, filterable ledger, attempt history, admin-only audited
re-queue, and an admin-only resolution form for `unknown` deliveries that states the duplicate risk in
the confirmation). Routing in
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
| 16 | Phase 17/18 stay green | full-suite run below (**2198 passed, 0 failed, 1 skipped**; the pre-existing Phase 18 time-dependence is corrected test-only in §4.1b) |

The four revision-2 review blockers are covered by `tests/integration/test_phase19_delivery_review_fixes.py`
(20 of its 26 cases) plus the PG16 case `test_pg16_lease_ownership_and_unconfirmed_acceptance`:

| Blocker | Pinned by |
| --- | --- |
| In-app preference was cosmetic | `test_in_app_disable_hides_the_notification_from_the_list_and_unread_count`, `test_in_app_disable_is_recorded_as_suppressed_not_delivered`, `test_per_category_in_app_disable_only_hides_that_category`, `test_mandatory_security_notification_survives_in_app_disable`, `test_muted_notification_cannot_be_read_or_marked_read_by_id`, `test_read_all_does_not_consume_hidden_notifications` |
| Batch lease expiry / stale abandonment | `test_stale_worker_never_sends_a_row_another_runner_owns` (loads the row, steals it in another session, then attempts the send), `test_lease_renewal_is_owner_scoped`, `test_abandoning_a_lease_is_owner_scoped`, `test_expired_claim_without_send_evidence_returns_to_the_queue`, `test_expired_claim_with_a_write_ahead_marker_is_never_resent`, `test_effective_lease_outlives_the_transport_timeout`, PG16 `test_pg16_lease_ownership_and_unconfirmed_acceptance` |
| No exactly-once claim | `test_confirm_delivered_resolution_is_audited_and_sends_nothing`, `test_requeue_resolution_records_the_duplicate_risk_and_can_resend`, `test_resolution_requires_admin_a_reason_and_an_unconfirmed_delivery`, `test_operations_health_surfaces_unconfirmed_deliveries`, `test_expired_claim_with_a_write_ahead_marker_is_never_resent` |
| Template guard bypass via `body` | `test_generic_email_never_carries_notification_text`, `test_security_email_never_carries_notification_text`, `test_template_guard_refuses_a_value_carrying_key_and_unknown_fields`, `test_worker_forwards_no_free_text_into_the_template_context`, unit `test_digest_item_refuses_notification_text` |

Revision 3 adds the two review findings of that round:

| Blocker | Pinned by |
| --- | --- |
| P1-E stale batch timestamp | `test_slow_batch_renews_each_lease_against_a_current_clock`, `test_lease_renewed_during_a_run_outlives_the_renewal_moment`, `test_run_row_keeps_the_real_start_time` |
| P1-F ambiguous SMTP disconnect | unit `test_lost_acceptance_reply_is_ambiguous_never_retryable`, `test_explicit_reply_after_the_body_is_not_ambiguous`, `test_body_encoding_is_crlf_and_dot_stuffed`; integration `test_lost_acceptance_reply_ends_in_unknown_and_is_never_resent`, `test_ambiguous_digest_marks_every_member_unconfirmed`, `test_ambiguous_is_not_counted_as_delivered_or_failed` |

Revision 4 adds the third round's finding:

| Blocker | Pinned by |
| --- | --- |
| P1-G ignored `MAIL`/`RCPT` reply tuples | unit `test_temporary_mail_refusal_is_retryable_and_never_reaches_data` (450, 451), `test_permanent_mail_refusal_is_terminal_sender_refused` (550), `test_temporary_recipient_refusal_is_retryable_and_never_reaches_data` (450, 451), `test_permanent_recipient_refusal_is_terminal_recipient_refused` (550), `test_accepted_recipient_replies_still_send_the_message` (250/251/252) |
| P1-G follow-on: `QUIT` reply re-classifying a send | `test_failed_quit_never_turns_an_accepted_send_into_a_retry`, `test_failed_quit_does_not_mask_the_ambiguous_outcome` |

All three rounds' fixes were verified the hard way: the P1-E tests fail when a single cached timestamp is
reinstated, the P1-F tests fail when the ambiguity branch is disabled, and six P1-G cases fail when the
envelope replies are ignored again — i.e. they are regression tests, not descriptions.

Extra coverage beyond the minimum: route-ordering regression, catalogue/defaults self-description,
preferences round-trip and "cannot write another user's preferences", invocation honesty, CLI refusal of
a loop, run-summary arithmetic, email metadata/link content, digest batching, PG16 fail-closed
downgrade, PG16 chain from the Phase 18 head with pre-existing rows preserved, PG16 constraint
enforcement, PG16 concurrent claim disjointness, PG16 operational lock compare-and-set, PG16 lease
ownership, and 17 frontend cases (states, empty, error, permission refusal, retry reason gate, the
unconfirmed state, resolution reason gate, non-administrator refusal).

---

## 4. Executed evidence

Every command below was run in this workspace against this branch. Nothing is inferred.

### 4.1 Backend suite (SQLite + suite-wide PostgreSQL cases)

```
PYTHONPATH=backend:sidecar:ocr_worker backend/.venv/bin/python -m pytest backend/tests -o addopts="" -q
2198 passed, 1 skipped, 3 warnings in 582.95s (0:09:42)
```

The suite is **fully green** on this revision. Revisions 1–3 carried one red test — the Phase 18
recalculation case — which is analysed and corrected (test-only) in §4.1b; the correction is what turned
the suite green, and nothing else changed in that file.

The single skip is the pre-existing Phase 18 PostgreSQL-only case that skips itself when run outside
`tests/postgres`; it is executed in §4.2.

### 4.1b The Phase 18 recalculation test: time-dependent premise, narrowly corrected

**Diagnosis (not a Phase 19 regression).** `tests/integration/test_phase18_sla_automation.py::test_recalculation_requires_admin_and_records_before_and_after`
created a 60-minute SLA stage on a 09:00–17:00 calendar, published a *narrowed* 09:00–10:00 version, then
asserted the recalculated deadline moved. When the stage starts before 09:00 UTC on a weekday, both
calendars begin consuming at 09:00 and both finish at exactly `10:00`, so the assertion was an identity:

```
E  AssertionError: assert '2026-11-20T10:00:00+00:00' != '2026-11-20T10:00:00+00:00'
```

A 60-minute budget inside a 60-minute window is a perfect fit, so the numbers chosen could not
distinguish the two calendars. The business-time engine itself is correct; driving the pure calendar
function (no application state) shows the narrowed window only moves the deadline once the budget
overflows it:

```
start = Fri 2026-11-20 07:20 UTC (before the 09:00 window), UTC Mon–Fri calendars
wide 09:00-17:00   budget=60 -> 2026-11-20 10:00   budget=90 -> 2026-11-20 10:30
narrow 09:00-10:00 budget=60 -> 2026-11-20 10:00   budget=90 -> 2026-11-23 09:30
```

Reproduced on the untouched revision-1 head in a throwaway worktree at 06:29 UTC (`git worktree add
/tmp/base19 5ccd01c` → `1 failed, 42 deselected`), and observed in CI at `dc9076c` (job `136161915726`),
so it is pre-existing rather than caused by this phase.

**Correction (test-only, one parameter).** The stage budget in that test is now **90 minutes** instead of
60 (`sla_minutes=90`, with a comment stating why), so the narrowed 09:00–10:00 window *cannot* absorb the
budget and the deadline provably moves into the next working day at any hour. Nothing else in the test
changed: the 403 for the project manager, the 422 for a short reason, the 200 recalculation, the
before/after difference, the audit event, its reason and its calendar-version id are all still asserted.
The test was **not** skipped, marked xfail, weakened or deleted, and no production code changed.

Proof that the corrected test is deterministic and still has teeth:

| Check | Result |
| --- | --- |
| Clock pinned to 07:00, 09:30, 13:00, 18:30 UTC on the working Friday, and 11:00 UTC on the Saturday | **1 passed** in all five (a throwaway pytest plugin pins `sla_service._now`; nothing in the repo was modified) |
| Same test reverted to a 60-minute budget with the clock pinned to 07:00 UTC | **1 failed** — the original assertion, i.e. the test still detects a deadline that does *not* move |
| Required backend workflow on the revision-4 code (`1406daa`, run `44707620520`, job `136191040077`) | **success** — step 6 "Full backend suite" success (9m52s), and for the first time in this phase the conditional steps 8 "PostgreSQL 16 migration chain (0001 → 0032)" and 9 "Verify reversible migration chain" actually **ran and passed**; Frontend job `136191039709` also passed, as did IDML, LibreOffice, Tesseract, Cloudflare Pages and Vercel |

### 4.2 Live PostgreSQL 16 suite

```
PYTHONPATH=backend backend/.venv/bin/python -m pytest backend/tests/postgres -o addopts="" -q \
  --junitxml=/tmp/pg19/pg16.xml
36 passed, 2 warnings in 50.69s

backend/.venv/bin/python scripts/verify_pg16_migrations.py /tmp/pg19/pg16.xml
PostgreSQL 16 suite: tests=36 failed=0 skipped=0
0020_sdlxliff_format … 0032_notification_delivery migration evidence (…): present, executed and passing.
```

Seven of the 36 are Phase 19 cases (`test_postgresql16_notification_delivery.py`), including
`test_pg16_lease_ownership_and_unconfirmed_acceptance` (owner-scoped renewal, write-ahead marker,
reconciliation to `unknown`, no re-claim, and the extended CHECK still rejecting invented values) and
`test_pg16_unconfirmed_run_counter_is_stored`, which proves `notification_delivery_runs.unconfirmed` is
`NOT NULL` with a server default on a real server, so a writer that does not know the column cannot
produce a run row that under-reports ambiguous sends.

### 4.3 SQLite migration chain

```
PYTHONPATH=backend PATH="$PWD/backend/.venv/bin:$PATH" bash scripts/verify_migrations.sh
==> Migration forward + rollback + re-upgrade verification PASSED (head=0032_notification_delivery).
```

### 4.4 Frontend

```
./node_modules/.bin/tsc --noEmit                                  → exit 0, no output
./node_modules/.bin/vitest run                                     → Test Files 19 passed | 1 skipped (20)
                                                                     Tests 129 passed | 3 skipped (132)
npm run build                                                      → ✓ built in 4.88s (three consecutive clean builds)
                                                                     dist/assets/index-TPPwcBzl.js  771.52 kB │ gzip: 193.02 kB
                                                                     dist/assets/index-CWLuHa_z.css   25.00 kB │ gzip:   5.43 kB
```

### 4.5 Worker CLI smoke (ephemeral SQLite, migrated to `0032`)

```
python -m app.workers.notification_delivery                      → exit 2 ("run-once by design; pass --once")
python -m app.workers.operational_cycle --once --json            → exit 0, ordering ["sla_evaluation","notification_delivery"],
                                                                   lock_acquired true, lock_released true
python -m app.workers.notification_delivery --once               → exit 0, status=succeeded, transport=dev_log,
                                                                   claimed=0 delivered=0 suppressed=0 deferred=0
                                                                   retried=0 failed=0 skipped=0 unconfirmed=0
                                                                   reconciled=0 needs_reconciliation=0 organisations=0
```

`email_configured=True` here only because the smoke run sets `TMU_CAT_EMAIL_BACKEND=dev_log` in a
development environment, which logs instead of sending; no message is claimed as delivered. The summary
now also reports `reconciled` and `needs_reconciliation`, so a run can never imply a delivery it did not
attempt.

### 4.6 New test counts on this branch

| Suite | Cases |
| --- | --- |
| `tests/unit/test_phase19_notification_domain.py` | 62 |
| `tests/integration/test_phase19_notification_delivery.py` | 35 |
| `tests/integration/test_phase19_delivery_review_fixes.py` | 26 |
| `tests/postgres/test_postgresql16_notification_delivery.py` | 7 |
| `src/test/phase19_notification_delivery_ui.test.tsx` | 17 |

---

## 5.0 Review blockers found after revision 1, and how each was fixed

An independent review of `5ccd01c` rejected the phase on four P1 findings. Every one was a real defect;
green CI did not cover them because no test asserted the property. All four are now fixed and pinned.

**P1-A — the in-app preference was cosmetic.** `enqueue_notification_deliveries()` wrote the in-app row
as `delivered` at enqueue (`_enqueue(..., delivered=True)`), so `in_app_enabled` was never consulted, and
`GET /api/v1/notifications` returned every notification for the recipient regardless of preference.
*Fix:* the enqueue now evaluates the recipient's effective preferences and records either `delivered`
(attempt `accepted`) or `suppressed` (reason `preference_disabled`, attempt `suppressed`); the read path
(`notification_service.in_app_visibility_predicate()` / `notification_is_visible()`) filters the list,
the `/auth/me` unread count, single read/detail and "mark all read", with mandatory `security`
notifications always visible. A muted row addressed by id returns the same 404 as somebody else's, and
"mark all read" leaves it unread so it reappears after the user re-enables the channel. Nothing in the
authoritative `notifications` table is deleted or rewritten.

**P1-B — one batch-wide lease expiry, and abandonment that was not owner-scoped.** `claim_deliveries()`
stamped every claimed row with a single `now + lease_ttl`; the runner then processed rows sequentially
(batch 100, lease 120 s), so later rows could expire mid-batch while the first runner was still sending,
and a second runner could reclaim a row already in flight. `_abandon_lease()` filtered on `id` and
`status` only, so a stale worker could clear a newer owner's lease.
*Fix:* every send is preceded by `begin_send_attempt()`, which (1) renews the lease with an
owner-scoped compare-and-set against the database (`WHERE id = ? AND status = 'processing' AND
lease_owner = ?`, `rowcount == 1`) and (2) persists the write-ahead attempt marker in the same committed
transaction. A worker whose claim was stolen sends nothing, consumes no attempt and returns
`skipped`/`lease_lost`. The lease floor is `2 × SMTP timeout + margin`
(`Settings.effective_delivery_lease_seconds()`), so a slow-but-successful send cannot outlive its own
lease. `_abandon_lease()` now requires `lease_owner == worker_id` and reconciles instead of releasing when
a write-ahead marker exists.

**P1-C — no exactly-once claim (and none is possible).** The SMTP send happened before the `delivered`
commit; a crash or an ambiguous accept meant a resend.
*Fix:* the contract is stated as **at-least-once** in the ADR, the operations guide, the worker module
docstring, the in-product health limitations and this report. The dangerous side is closed: a claim that
expires with an unfinalised `started` marker becomes terminal `unknown` during the pre-claim
reconciliation pass and is **never retried automatically**; an administrator resolves it through the new
audited `POST …/operations/deliveries/{id}/resolve` (`confirm_delivered` sends nothing; `requeue` records
`duplicate_risk_accepted: true`). Message-ID is now described as traceability only, and every comment
that implied remote de-duplication was corrected.

**P1-D — the template guard checked key names only.** `_delivery_metadata()` mapped `notification.body`
to `summary`, which `_generic`/`_security` rendered, so `_assert_no_forbidden_context()` — a blocklist of
*keys* — could not stop free text arriving under any other field name.
*Fix:* the guard is now a strict allowlist (`ALLOWED_CONTEXT_KEYS`, plus `ALLOWED_DIGEST_ITEM_KEYS`);
unknown fields are refused. `_template_context()` no longer reads `notifications.title` or
`notifications.body` at all, and digest items carry a category label only. Templates that used to print
"a project"/"a workflow stage" now omit those clauses when no structured name is supplied, so the email
stays truthful; detail is behind the authenticated link.

## 5.0b Review blockers found after revision 2

**P1-E — the worker reused its own start timestamp for every delivery.** `run_once()` read
`now = now_fn()` once and passed that value to every `process_delivery()`, which forwarded it to
`begin_send_attempt()` → `renew_claim()`. A long batch therefore renewed a lease to `run_start + ttl`:
a value that could already be in the past, leaving the row immediately claimable by another runner even
though the first runner was mid-send. The renewal *mechanism* from revision 2 was right; its clock was
stale.
*Fix:* `run_once()` has a `clock()` helper and takes a **fresh reading per reconcile pass, per claim, per
delivery, and on abandonment**, keeping the run-start value only for `started_at`/duration. Tests:
`test_slow_batch_renews_each_lease_against_a_current_clock` (reads the lease from a separate session at
the instant of each send and requires it to be live at the run's *current* reading),
`test_lease_renewed_during_a_run_outlives_the_renewal_moment`,
`test_run_row_keeps_the_real_start_time`. All three fail when a single cached timestamp is reinstated.

**P1-F — `SMTPServerDisconnected` was classified as retryable.** `smtplib` raises it both before a
message is sent and after the server has taken the message but its final `250` was lost. Treating the
second case as retryable re-sends a message that probably already arrived.
*Fix:* the transport now drives the SMTP conversation explicitly (`MAIL`, `RCPT`, `DATA`, body, final
reply) and classifies a reply-less failure by the phase it had reached. Failures before the body is
offered stay retryable; **explicit** replies are still classified by SMTP code; a break while
transmitting the body or awaiting the final reply is `OUTCOME_AMBIGUOUS`
(`smtp_acceptance_unconfirmed`), which the worker turns into terminal `unknown` — never retried — and
counts as `unconfirmed` in the run summary (`notification_delivery_runs.unconfirmed`). The transport also
encodes the body itself (CRLF, dot-stuffing, terminating `.`) because it no longer uses
`smtplib`'s send path. Tests: unit
`test_lost_acceptance_reply_is_ambiguous_never_retryable` (disconnect/timeout/reset at body **and** at
final reply), `test_explicit_reply_after_the_body_is_not_ambiguous`,
`test_body_encoding_is_crlf_and_dot_stuffed`, and integration
`test_lost_acceptance_reply_ends_in_unknown_and_is_never_resent`,
`test_ambiguous_digest_marks_every_member_unconfirmed`,
`test_ambiguous_is_not_counted_as_delivered_or_failed`.

**Both fixes were proved by deliberately reintroducing the defect.** With the pre-fix behaviour restored
in a scratch edit, the pinning tests fail; with it reverted they pass, and no probe text survives in the
committed tree (`grep -c PROBE` = 0):

| Reintroduced defect | Result |
| --- | --- |
| Freeze the run clock again (one reading reused for every claim, renewal and transition) | 3 P1-E cases fail: `test_slow_batch_renews_each_lease_against_a_current_clock`, `test_lease_renewed_during_a_run_outlives_the_renewal_moment`, `test_run_row_keeps_the_real_start_time` |
| Classify by exception type only (`SMTPServerDisconnected` always retryable) | 10 P1-F unit cases fail across body-phase and final-reply-phase disconnects, timeouts and resets |

## 5.0c Review blocker found after revision 3 (P1-G)

**P1-G — the SMTP envelope replies were ignored.** `_transmit()` called `client.mail(sender)` and
`client.rcpt(recipient)` and discarded both returned `(code, response)` tuples. Standard `smtplib` does
**not** raise `SMTPSenderRefused` / `SMTPRecipientsRefused` from those methods — they return the reply,
and only the higher-level `sendmail()` inspects it. So a real server answering `451` to `MAIL` (or `450`
to `RCPT`) was not classified at all: the transport went on to issue `DATA`, most servers answered `503
bad sequence of commands`, and that `503` was recorded as a **permanent** failure of a message the
provider had only temporarily refused. A permanent recipient refusal was likewise attributed to whatever
`DATA` said rather than to the `RCPT` reply that actually refused it. The revision-3 test double could
not catch this because it simulated envelope refusals by **raising** exceptions, which real `smtplib`
does not do at that boundary.

*Fix:* every envelope reply is inspected before the next command is issued — `MAIL` accepts `250`,
`RCPT` accepts `250`/`251`/`252`, `DATA` requires `354`. A refusal raises immediately with the server's
own code, in a class that carries the right outcome: `4xx` becomes a plain `SMTPResponseException`
(retryable, `smtp_temporary_failure`), `5xx` becomes `SMTPSenderRefused` / `SMTPRecipientsRefused`
(terminal). Nothing is sent after a refusal, so `DATA` and the body are never reached and the `503`
cannot appear. `251` ("user not local, will forward") and `252` ("cannot verify, will accept") are
treated as success, not refusal.

**Session teardown is now outside the outcome.** Reviewing the same code path exposed a second way an
accepted message could be reclassified: `smtplib.SMTP` used as a context manager sends `QUIT` from
`__exit__` and raises `SMTPResponseException` when the reply is not `221`. That exception either replaced
the exception being handled (hiding the phase that decides ambiguity) or fired **after** a successful
acceptance, turning a delivered message into a retryable failure. The connection is now closed explicitly
by `_close_quietly()` in a `finally:` block: a failed `QUIT` is debug-logged and ignored, because it says
nothing about whether the server accepted the message. Pinned by
`test_failed_quit_never_turns_an_accepted_send_into_a_retry` and
`test_failed_quit_does_not_mask_the_ambiguous_outcome`; both fail if teardown is allowed to propagate.

Tests: the double now scripts **reply tuples** (`replies={"mail": (451, b"…")}`), matching the real
`smtplib` API at this boundary, and five test functions (nine parametrised cases) pin the behaviour —
`test_temporary_mail_refusal_is_retryable_and_never_reaches_data` (450, 451),
`test_permanent_mail_refusal_is_terminal_sender_refused` (550),
`test_temporary_recipient_refusal_is_retryable_and_never_reaches_data` (450, 451),
`test_permanent_recipient_refusal_is_terminal_recipient_refused` (550) and
`test_accepted_recipient_replies_still_send_the_message` (250, 251, 252). Each refusal case asserts the
recorded class **and** that `rcpt`/`data`/body were never reached. Reverting the fix (ignoring the
returned tuples again) fails six of them; letting teardown propagate again fails the two `QUIT` cases.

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
reach the database, the API or the logs; templates accept allowlisted structured metadata only and the
worker forwards no notification text at all. In-app visibility is a boundary, not a filter: a muted
category is absent from the list, the unread count and "mark all read", and cannot be read by id.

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
* **At-least-once, not exactly-once.** A process that dies between an SMTP accept and the outcome commit
  leaves a delivery in `unknown`; it is never retried automatically, but resolving it with `requeue`
  deliberately risks a duplicate. That is a property of SMTP, not of this implementation.
* **Emails identify the notification by category, not by project/stage name.** The structured metadata
  needed for richer copy does not exist on `notifications` in this release, and forwarding the existing
  free-text `title`/`body` would reintroduce exactly the leak the review found. Adding an allowlisted,
  structured metadata field is the documented follow-up.
* **Reconciliation runs before a claim, not on a timer.** A stuck row becomes `unknown` on the next
  invocation; with no scheduler that can lag until the next run. It is visible in the health counters and
  the console as soon as it happens.
* **No SMS/push/webhook channel**, no per-tenant SMTP, no read receipts.
* CI on the exact final head is reported separately in the pull request; job logs are not readable from
  this sandbox, so this report does not claim CI conclusions it did not observe.
