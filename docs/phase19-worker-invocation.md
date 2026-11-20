# Worker invocation guide (Phase 19)

Both commands are **run-once**: they perform one bounded pass and exit. Neither starts a loop, and the
platform runs no scheduler. This is deliberate — the current hosting plan (`render.yaml`: Docker web
service, `plan: starter`, SQLite on `/var/data`) has no cron and no worker service, so an always-on loop
inside `lifespan` would be an unmonitored, untestable thread that nobody has promised to keep alive.

---

## 1. The three commands

| Command | What it does | When to use |
| --- | --- | --- |
| `python -m app.workers.notification_delivery --once` | Claims and attempts queued in-app/email deliveries | When email delivery is configured and you want queued mail attempted |
| `python -m app.workers.sla_scheduler --once` | Evaluates stage SLAs and raises escalations (Phase 18) | When you want SLA alerts evaluated |
| `python -m app.workers.operational_cycle --once` | Runs the SLA pass, **then** the delivery pass, under one overlap lock | **Recommended** on a schedule |

The operational cycle exists because ordering matters: an escalation raised by the SLA pass in this
cycle should be deliverable in the *same* cycle. Running only the delivery worker means a freshly raised
escalation waits for the next delivery invocation.

### Flags

`notification_delivery`:

| Flag | Meaning |
| --- | --- |
| `--once` | **Required.** Without it the command exits `2`. |
| `--batch-size N` | Override `TMU_CAT_NOTIFICATION_DELIVERY_BATCH_SIZE` (default 100). |
| `--organisation-id ID` | Restrict the pass to one organisation (useful after a restore or an incident). |
| `--max-organisations N` | `0` (default) = every organisation with due deliveries. |

`operational_cycle`:

| Flag | Meaning |
| --- | --- |
| `--once` | **Required.** Without it the command exits `2`. |
| `--sla-batch-size N` | SLA-pass batch size. |
| `--delivery-batch-size N` | Delivery-pass batch size. |
| `--organisation-id ID` | Restrict to one organisation. |
| `--max-organisations N` | `0` (default) = all. |
| `--json` | Print the structured summary as JSON instead of one line per step. |

### Exit codes (both commands)

| Code | Meaning |
| --- | --- |
| `0` | Every step succeeded |
| `1` | At least one step reported a failure (some deliveries may still have succeeded) |
| `2` | Invoked without `--once` (misuse) — nothing ran |
| `3` | Another operational cycle holds the lock — **nothing ran**, nothing duplicated |

`3` is not an error to page on: it is the overlap guard doing its job. Look at `notification_delivery_runs`
or the console to confirm the other cycle completed.

---

## 2. Running it from a scheduler you control

Any scheduler that can run a shell command on a host with the application environment and database
access will do — an external cron host, a platform job runner, or an operator running it by hand. The
repository deliberately contains **no** cron configuration and no change to `render.yaml`.

```cron
# Evaluate SLAs and deliver notifications every 15 minutes, logging one JSON line per cycle.
*/15 * * * * cd /app && /app/.venv/bin/python -m app.workers.operational_cycle --once --json >> /var/log/tmu-cat/cycle.log 2>&1
```

Guidance:

* **Interval** bounds both alert latency and email latency. 5–15 minutes is a reasonable start; the SLA
  pass records `detection_lag_seconds` per escalation so lateness is measurable rather than guessed.
* **Overlap** is safe — the cycle takes a database lock (`TMU_CAT_OPERATIONAL_CYCLE_LOCK_SECONDS`,
  default 900). Do not run the cycle more often than roughly half the lock TTL without expecting `3`s.
* **Do not run `notification_delivery` and `operational_cycle` simultaneously with a long cycle TTL** if
  you want strict ordering: they are separate commands and the plain delivery worker does not take the
  cycle lock. Either schedule only the cycle, or schedule the two plain workers with a gap.
* **Secrets** come from the environment, exactly as for the web service. Never pass them as arguments —
  arguments appear in process listings.
* **Verification** of the schedule is your responsibility: this repository cannot prove a scheduler
  exists. The console reads `has_ever_run` / `last_run` / `last_successful_run` from the run table, so
  the difference between "installed" and "actually invoked" is visible on screen.

---

## 3. What a run does, step by step

1. Load settings, validate deployment security, connect to the database (no table creation).
2. (Cycle only) Acquire the row lock. If held, exit `3` immediately.
3. **Reconcile expired claims** (per organisation, before anything is claimed): a claim with no
   write-ahead attempt marker returns to the queue (`reconciled`); a claim whose `started` marker was
   never finalised becomes terminal `unknown` (`needs_reconciliation`) and is not re-sent.
4. Claim up to `batch_size` due rows: `status IN (pending, retryable_failed)`, `next_attempt_at <= now`,
   and no live lease. On PostgreSQL 16 the select uses `FOR UPDATE SKIP LOCKED`; the claim itself is a
   compare-and-set `UPDATE`, so a row can only be won once. The claim stamp is a hint, not a guarantee —
   see step 5.
5. For each claimed row, in its own transaction:
   * re-verify the delivery ↔ notification ↔ user binding (organisation, recipient, active, eligible);
   * resolve preferences **now** — a preference change takes effect on the next attempt;
   * suppress if the channel/category is excluded, or if the delivery is still inside a digest window;
   * defer if there is no transport or no public link base (no attempt consumed);
   * otherwise: renew the lease and write attempt `N` with outcome `started` in one committed
     transaction — but **only** if this runner still owns the row (`UPDATE … WHERE id = ? AND status =
     'processing' AND lease_owner = ?` with `rowcount == 1`). If it does not, nothing is sent and the row
     is counted `skipped`;
   * render the versioned template, send, then finalise that same attempt row (accepted /
     retryable_failure / terminal_failure) with a sanitised error class.
6. Write a `notification_delivery_runs` row with the counters, transport backend, whether email was
   configured, and the duration.
7. Print a one-line (or JSON) summary; exit `0` or `1`.

The run summary's counters always add up:
`delivered + suppressed + deferred + retried + failed + skipped + unconfirmed == claimed`. Two extra
figures describe recovery, not delivery: `reconciled` and `needs_reconciliation`, plus `unconfirmed` for
sends made during this run whose acceptance reply was lost.

Every step reads the clock afresh. A long batch never reuses the run-start timestamp, so a lease renewed
for the tenth delivery is stamped with the time of *that* renewal rather than a value that has already
expired.

An invocation is safe to kill. A row is marked `delivered` only after the transport accepted it. If the
process dies **before** the send, the claim expires and the next run re-queues it. If it dies **during**
the send, the attempt stays `started`, the next run moves the delivery to terminal `unknown`, and it is
never sent again automatically — because SMTP cannot tell us whether the server accepted it. That is the
at-least-once window, and it is resolved by an administrator, not by a retry (operations guide §6.1).

---

## 4. Verifying a deployment

```bash
# 1. Is the code installed at all? (import check, no side effects)
python -c "import app.workers.operational_cycle, app.workers.notification_delivery; print('installed')"

# 2. Has it ever actually run? (authoritative: the run table, via the API)
curl -s -H "Authorization: Bearer <admin token>" \
  https://<host>/api/v1/notifications/operations/health
```

`has_ever_run: false` means nothing has ever been delivered, whatever the deployment manifest says.
`email.configured: false` means email is not configured. Both facts belong in any status report.

---

## 5. Troubleshooting quick reference

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Exit `2` | `--once` omitted | Fix the scheduler command |
| Exit `3` every time | A stale cycle holds the lock, or interval < lock TTL | Wait for the TTL, then check for a long-running process |
| Exit `1`, `deferred` high | No transport or no `TMU_CAT_PUBLIC_APP_BASE_URL` | Configure email (operations guide §4) |
| Rows `skipped` with `lease_lost` | A claim expired before this runner reached the send (large batch, slow provider) | Expected and safe: nothing was sent, the row belongs to another runner |
| `delivered` never increases | Transport not configured, or no due rows | Check `counts.queued` and `counts.retrying` |
| Rows stuck in `processing` | Runner died | Wait for the lease to expire; the next run reconciles them (re-queued or `unknown`) |
| `needs_reconciliation` above zero | A process died inside a send, or the server's acceptance reply was lost (`smtp_acceptance_unconfirmed`) | Open the row, decide with evidence, use **Record resolution** (operations guide §6.1). Never hand-edit `status` |
| `unconfirmed` above zero | A send in this run lost its acceptance reply | Same as above; do not re-queue on suspicion |
| Duplicate emails suspected | Possible if an operator chose `requeue` on an `unknown` delivery | Read the attempt history and the `notification.delivery_reconciled` audit event. Message-ID is traceability only, not de-duplication |

Full failure taxonomy and the administrative re-queue procedure:
[`phase19-notification-operations.md`](phase19-notification-operations.md).
