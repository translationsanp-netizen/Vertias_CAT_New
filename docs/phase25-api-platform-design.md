# Phase 25 — Enterprise API Platform and Webhooks (design)

**Status: IMPLEMENTED in `docs/phase25-api-platform-implementation.md`, which is the record of what was built.**
This document remains the design authority (scope, exclusions, acceptance criteria); the implementation document
records the decisions the design left open, the measurements that forced them, and the test evidence for each
criterion below. Nothing is deployed, no staging or production migration has been applied, and no external
webhook has been activated.

Originally prepared while Phase 24 (PR #64) awaited owner approval, per the standing rule that no dependent
implementation branch is created from an unmerged base. Phase 24 has since merged (`main` @ `6f0cf58`) and the
implementation was branched from that commit.

Roadmap note: the repository roadmap currently ends at Phase 24. Phases 25–29 are *proposals* from the master
directive, not existing roadmap entries, and this document does not modify the roadmap sequence.

---

## 1. What already exists, and must not be duplicated

The directive says "inspect existing APIs before designing new ones". That inspection (this branch,
`2a4d3ad`) found:

| Capability | Where it exists today | Consequence for Phase 25 |
| --- | --- | --- |
| HTTP API | `app/api/*.py`, 15 router modules, all under `/api/v1` | A v1 contract already exists; Phase 25 documents and hardens it rather than inventing v2 |
| Idempotency keys | `app/api/schemas.py` `idempotency_key` (1–128 chars), used by ingestion and delivery routes | Reuse the existing field and semantics; do not add a parallel mechanism |
| Durable outbox | `notification_deliveries` + `notification_delivery_attempts` (`uq_notification_attempt_number`) + `notification_delivery_runs` | **The webhook delivery ledger should reuse this shape**, not a second queue |
| Org-scoped bearer credential | `scim_provisioning_tokens`: hash-only, `token_prefix`, rotation = create-new-then-revoke, terminal revocation | Directly the right pattern for org API credentials |
| Abuse limiting | `login_rate_limit_*` HMAC-bucketed login abuse protection | Extend the same approach to API credentials; do not add a separate store |
| Audit | `record_audit_event` / `record_auth_security_event` | Every credential and webhook mutation must emit one |
| Tenant isolation | `organisation_id` on every scoped query, enforced structurally in services | New tables must follow the same structural rule, not middleware-only |

**What does not exist and is genuinely new:** a public/documented API contract, org-scoped API credentials with
scopes, per-credential rate limits, webhook endpoint registration, signed delivery, and delivery receipts exposed
to an administrator.

---

## 2. Proposed scope

### 2.1 Credentials and scopes (new tables)

- `api_credentials`: `organisation_id`, `name`, `token_hash` (domain-separated from session and SCIM hashes),
  `token_prefix`, `scopes` (closed vocabulary), `status`, `revoked_at`, `created_by`, `last_used_at`.
- Rotation is create-new-then-revoke, mirroring `scim_provisioning_tokens`, because silent hash replacement
  strands holders with no record of why calls began failing.
- Scopes are a **closed set** validated by a CHECK constraint, following the Phase 24 precedent for the closed
  role vocabulary (`admin`/`pm`/`reviewer`/`translator`). No wildcard scope.
- The raw token appears in no column and in no log; only `token_prefix` is displayable.

### 2.2 Rate limits and abuse protection

- Per-credential and per-organisation limits, bucketed in PostgreSQL (the approved coordination layer — **no
  Redis**, per the standing constraint).
- Follow the `login_rate_limit_*` design: keyed HMAC buckets, bounded retention, a named cleanup interval.
- Limits are configuration with safe defaults, and a missing configuration must fail closed on the protected
  route rather than silently unlimited.

### 2.3 Idempotency

- Reuse the existing `idempotency_key` field and its semantics. A replayed key returns the original outcome, not
  a second side effect.
- Storage is bounded and expires; an expired key is a new request, and that is documented rather than implied.

### 2.4 Webhooks

- `webhook_endpoints`: `organisation_id`, `url`, `secret_hash`/rotation fields, `status`, `event_types`.
- Delivery reuses the notification-outbox shape: a delivery row plus an append-only attempt history with a
  uniqueness constraint on `(delivery_id, attempt_number)` so a replayed attempt cannot be double counted.
- **Signed delivery** with a timestamped HMAC over the raw body, so a receiver can reject replays; the signature
  scheme is standard HMAC-SHA256, **no custom cryptography**.
- Retry with bounded exponential backoff and a terminal dead-letter state; attempts and receipts are visible to
  an administrator.
- Duplicate delivery is at-least-once and stated as such; ordering is **not** promised, which the documentation
  must say plainly rather than imply.

### 2.5 Contract and docs

- Export OpenAPI from the application (there is none today) and validate it in CI so the published contract cannot
  silently diverge from the routes.
- Stable error contract: the existing `CatDomainError`/`DiagnosticErrorCode` shape is already the product's error
  vocabulary and should be documented rather than replaced.

---

## 3. Explicit exclusions

- No real external integration is activated and no production webhook is sent.
- No new paid service, no Redis, no broker.
- No change to the approved staging architecture, DNS, Render, Neon, R2 or Cloudflare.
- No weakening of any Phase 24 SSO/SCIM control.
- No v2 API — this phase governs and documents v1.

---

## 4. Acceptance criteria (to be proven, not asserted)

1. **Tenant isolation** — a credential from organisation A cannot read or mutate organisation B, proven at the
   service layer and by a PostgreSQL concurrency test.
2. **Credential security** — hash-only storage; the raw token is in no column, log or audit payload; rotation
   invalidates the old credential; revocation is terminal.
3. **Scope enforcement** — a credential lacking a scope is refused, with a closed vocabulary enforced by a
   database CHECK.
4. **Idempotency** — a replayed key produces one side effect and returns the original result.
5. **Delivery reliability** — a failing endpoint retries with backoff, records every attempt, and reaches a
   terminal state that is visible in the attempt history.
6. **Replay protection** — an out-of-window or re-signed payload is rejected by the receiver contract, and the
   test proves the rejection.
7. **Rate limiting** — a burst is throttled with a documented response, and the bucket does not leak across
   tenants.
8. **Backward compatibility** — existing `/api/v1` behaviour is unchanged for session-authenticated clients.
9. **Migration governance** — a new linear revision after `0038_identity_federation`, additive, with a tested
   downgrade path, and **no hardcoded head in CI** (the round-6 defect must not recur).
10. **Auditability** — every credential and webhook mutation emits an audit event with no secret material.

---

## 5. Sequencing constraint

This design must not be implemented until:

1. Phase 24 (PR #64) is **merged by the owner**, and
2. the implementation branches from the resulting `main`, not from an unmerged Phase 24 branch.

The Phase 24 head is currently `2a4d3adf2125120aa2fcf7c84e9d135b038f364b` on branch
`arena/e7eca60b-vertias-cat-new`; branching Phase 25 from it would put Phase 25 on top of unreviewed work, which
the directive forbids.
