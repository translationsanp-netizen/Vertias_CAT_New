# Phase 25 — Enterprise API Platform and Webhooks (implementation)

**Status: IMPLEMENTED on `arena/211377db-vertias-cat-new`, branched from `main` @ `6f0cf58` (the Phase 24 merge
commit). OpenAPI · PG16 · unit · frontend tests run locally and are reported in the PR. Not merged, not deployed,
no staging or production migration applied, no external webhook activated.**

This document records what was built, **why each choice is the one it is**, which acceptance criteria are proven
and by which test, and what remains outside the phase. It follows `docs/phase25-api-platform-design.md`, which
remains the design authority; where implementation had to be more specific than the proposal, the deviation is
called out below rather than quietly absorbed.

---

## 1. What was built

| Area | Module | Purpose |
| --- | --- | --- |
| Secret handling | `app/api_platform/secrets.py` | Domain-separated HMAC hashing for credentials; AES-256-GCM envelope encryption for signing secrets |
| Scope vocabulary | `app/api_platform/scopes.py` | The closed 12-scope set, parsing, write-implies-read expansion |
| Authentication | `app/api_platform/auth.py` | Bearer credential → `ApiCredentialContext`; scope check; rate-limit charge |
| Rate limiting | `app/api_platform/rate_limit.py` | Per-credential and per-organisation fixed windows in PostgreSQL |
| Idempotency | `app/api_platform/idempotency.py` | Fingerprinted replay with stored outcomes and explicit expiry |
| Webhooks | `app/api_platform/webhooks.py` | Signing, bounded exponential retry, append-only attempts, dead-letter |
| Endpoint policy | `app/api_platform/endpoint_policy.py` | Outbound URL validation plus resolve-and-pin for the delivered address (the SSRF surface, §3.5) |
| Events | `app/api_platform/events.py` | The single publishing path: deterministic identity, tenant-scoped fan-out, one typed wrapper per event (§3.12) |
| Retention | `app/services/api_platform_cleanup.py`, `app/workers/api_platform_cleanup.py` | Bounded retention sweeps with an invocation path — CLI and operational-cycle step 3 (§6) |
| Contract | `app/api_platform/openapi_contract.py` | validators for the generated OpenAPI document |
| Admin API | `app/api/api_platform_admin_routes.py` | `/api/v1/api-platform/...` — session-authenticated, admin only |
| Public API | `app/api/api_platform_routes.py` | `/api/v1/api/...` — credential-authenticated, scope-checked |
| Schema | `app/db/models.py` (6 models) + `migrations/versions/0039_api_platform.py` | The six new tables |
| Admin UI | `frontend/src/components/ApiPlatformView.tsx` | `/admin/api-platform` |

Both surfaces are registered only when `TMU_CAT_API_PLATFORM_ENABLED` is on, which `Settings` refuses to accept
unless `TMU_CAT_API_RATE_LIMIT_ENABLED` is also on (§4).

---

## 2. The ten acceptance criteria, and the evidence for each

| # | Criterion | Proven by |
| --- | --- | --- |
| 1 | Tenant isolation, incl. PostgreSQL-level | `TestTenantIsolation` (SQLite, 3 tests), `TestTenantIsolationInPostgreSQL` (PG16, 2), `TestWebhookClaimingInPostgreSQL` |
| 2 | Hash-only storage, one-time reveal, terminal revocation | `TestCredentialSecretHandling` (7), `TestSecretHygiene` (OpenAPI, 4), `TestCredentialKeyRotation` (7) |
| 3 | Closed scope vocabulary in app logic **and** PostgreSQL | `TestScopeVocabulary` (11), `TestScopeVocabularyInPostgreSQL` (PG16, 15) |
| 4 | Idempotency: one side effect, original outcome on replay | `TestIdempotency` (8), `TestIdempotencyInPostgreSQL` (2) |
| 5 | Bounded retry, append-only attempts, terminal dead-letter | `TestRetryAndAttempts` (11), `TestDeliveryWorker` (4) |
| 6 | Signature timestamp + replay refusal | `TestSignature` (6), `TestDeliveredSignatureOverTheWire` (1) |
| 7 | Tenant-isolated rate limiting, fail-closed configuration | `TestRateLimiting` (7), `TestRateLimitConfigurationFailsClosed` (6), `TestRateLimitConcurrency` (PG16, 2) |
| 8 | Backward compatibility of `/api/v1` session behaviour | `TestBackwardCompatibility` (6), `TestBackwardCompatibilityOfTheDocument` (2) |
| 9 | Additive migration, tested downgrade, no hardcoded head | `TestMigrationLadder` (PG16, 5) |
| 10 | Audited mutations with no secret material | `test_raw_token_is_absent_from_the_audit_trail`, `test_reveal_is_the_only_response_that_carries_the_token` |

Two criteria are additionally proved *end to end* rather than unit-by-unit: `tests/unit/test_phase25_publishers.py`
(26) performs real HTTP operations (project creation, a glossary concept, a document upload) and asserts they
produce delivery rows, then drives each operation through the publisher/signed-request loop; and the SSRF criterion
is proved with a real TLS server in `test_phase25_webhook_tls_pin.py` besides the 33 policy tests.

Counts are the test *functions* in each class at the time of writing; the authoritative tally is the pytest/vitest
summary pasted in the pull request.

---

## 3. Decisions that were not obvious, and the measurements behind them

### 3.1 The rate-limit increment is server-side, because a read-modify-write was measured losing updates

The first implementation loaded the bucket row, added one and flushed — the pattern the login-abuse limiter's
shape suggests. A PostgreSQL 16 concurrency test (ten connections, limit five) **allowed all ten**: every
transaction read the same counter and wrote back the same value. The unique constraint does not help, because it
prevents duplicate *inserts*, not lost *updates*.

The implementation now issues `UPDATE … SET request_count = request_count + 1` (atomic under READ COMMITTED),
falls back to an `INSERT` on the first request in a window, and retries the `UPDATE` if it loses the insert race.
The same test now asserts **exactly** `limit` allowed and `10 - limit` refused, and that all ten requests were
counted — a refused request is still a request, and counting it is what stops a client probing for a free window.

Two consequences worth stating:

* The `INSERT` is a Core statement, not `db.add(...)`. A failed `add` leaves the object pending, so the next flush
  at commit retries it and raises again — a handled race becomes a 500.
* The counter is committed before the handler runs (`app/api_platform/auth.py`). A flush alone is rolled back when
  a read-only request's session closes, which would make the limiter count nothing.

### 3.2 The scope CHECK is built by stripping, not by an IN-list

`ck_api_credential_scopes` deletes every occurrence of every vocabulary token from a space-padded copy of the
value and strips the remaining spaces; anything left over means a token outside the vocabulary. Combined with
explicit leading/trailing/doubled-space rejection, the only accepted shapes are `token` and `token token …`.

Why not `scopes IN ('tm:read', …)`: it rejects the whole multi-scope string as soon as it holds two scopes. Why
not a substring match: it accepts `tm:read:everything`, which grants nothing while *looking* granted — the
dangerous direction. Only `length`, `substr` and `replace` are used, so the same expression works on PostgreSQL
16 and on the SQLite schema the unit fixtures build; `instr` was avoided because PostgreSQL does not have it.

The expression is generated from one ordered tuple (`api_credential_scope_check()`) shared by the ORM metadata and
the migration, and a test asserts all three copies of the vocabulary agree.

### 3.3 An expired idempotency key frees its slot

Returning "absent" for an expired record was not enough: the stale row still held the unique constraint, so the
fresh write's record insert collided and the key could **never** be reused — the opposite of the documented
expiry. `lookup` now deletes the expired row it found (and flushes) before reporting absence.

The conflict path also uses a savepoint (`db.begin_nested()`) rather than `db.rollback()`: rolling the whole
session back would discard the caller's write along with the failed record insert.

### 3.4 A webhook signing secret is encrypted, not hashed — and the difference is explained

A credential only ever needs to be *verified*, so it is hashed. A signing secret must be *read back on every
delivery* to compute the MAC, so hashing would make signing impossible. It is therefore AES-256-GCM under the
existing MFA keyring, with additional authenticated data binding the ciphertext to
`(domain, organisation_id, endpoint_id, key_version)`. A ciphertext copied into another endpoint's row — or
another tenant's — fails authentication rather than decrypting into a usable secret, and a test proves both.

### 3.5 The endpoint URL policy resolves DNS **and delivers to the address it checked**

The write-time validator refuses non-HTTPS, credentials in the URL, query strings, fragments,
loopback/link-local/private/reserved address literals in every notation Python parses, single-label hosts,
reserved suffixes, and ports other than 443/8443/9443.

That alone is only half the guarantee: a hostname that resolves publicly when the endpoint is saved can resolve
to `169.254.169.254` when a delivery runs — classic DNS rebinding — and a validator that checks the *name* while
the socket resolves the name again has verified nothing about the connection it actually makes.

So delivery is **resolve-and-pin** (`endpoint_policy.resolve_and_pin`):

* The hostname is resolved once per attempt, and the attempt is refused unless **every** returned `A`/`AAAA`
  address is public — membership, not "the first one". A host with one public and one private answer is a hostile
  host, not a mostly-good one. An empty answer set is also a refusal.
* The socket is then opened to the pinned address (the first, for connect), not to the name, so no second lookup
  can redirect it. `Host` is set to the original hostname, and TLS sends `sni_hostname` from
  `PinnedURL.sni_hostname()` — so certificate verification still names the endpoint the operator approved.
* Resolver exceptions are converted into refusals, and a refusal is terminal for that attempt: its recorded
  `last_error` names the policy, never the resolved address. Echoing the address back would turn the admin UI into
  a port scanner for the operator's own network.
* Redirects stay off, so a `30x` cannot move the signed body to an unapproved origin.

The TLS half is proved with a real server and a real certificate: `tests/unit/test_phase25_webhook_tls_pin.py`
stands up a TLS listener, delivers to a pinned pin and asserts the handshake succeeds, then repeats against a
certificate for a different name and asserts it is refused. Removing the single `sni_hostname` line makes that
test fail — the mechanism is measured, not asserted by inspection.

The residual limit is honest and narrow: the pin protects the connection this worker makes, so it is only as good
as the certificate. A host whose certificate legitimately covers a name it rebinds is out of scope for pinning and
is handled by revoking the endpoint.

### 3.6 Attempt accounting has exactly one increment site

The first version incremented `attempt_count` in two places, producing six attempts for three configured — caught
by `test_exhaustion_produces_a_terminal_dead_letter`. `deliver_one` now increments once, at the top, so every
branch (including the refusals that never reach the network) records exactly one attempt row, and
`_record_attempt` reads the number from that already-incremented counter.

### 3.7 FastAPI wraps included routers lazily

`registered_api_paths` walks `router` **and** `original_router`: this FastAPI version wraps included routers in
`_IncludedRouter` instead of copying their routes into `app.routes`, so a shallow filter found 38 of 271 paths and
reported 235 phantom violations. The walk is now recursive and the validator compares the document against what
the server actually serves.

### 3.8 The OpenAPI secret rule is directional

The first rule flagged `client_secret` and `token` because they legitimately appear in **request** schemas. The
invariant is "a secret may be accepted, never returned": the validator now walks response schemas (following
`$ref` and nesting) and requires that the components carrying `token`/`secret` are referenced only by the three
documented reveal operations and by nothing else. That is stronger than a name blocklist and does not
misidentify a write-only field.

---

## 3.9 Adding a migration must not break the previous phase's tests

This was not planned work, but it is the one change in this phase that touches code outside Phase 25, so it is
recorded rather than left as a surprise in the diff.

Adding `0039_api_platform` failed **eleven** PostgreSQL tests that had nothing to do with the API platform. The cause
was the same defect in every case, and the same defect the Phase 24 review had already found in CI: a test that pins
a global fact about the migration chain to a literal that only the next phase can know.

Three shapes of it, each now fixed at the root rather than by editing literals:

| Shape | What it asserted | Why it broke on a correct migration | Now |
| --- | --- | --- | --- |
| `HEAD = "0038_identity_federation"` | the chain reaches *my* phase | the head moved to `0039_api_platform` | `HEAD = resolved_head()`, read from `alembic heads` |
| `TABLES_AT_HEAD = 95` | the schema has exactly 95 tables | 0039's six tables made it 101 | `assert_schema_matches_metadata()`, comparing the migrated schema to the ORM metadata |
| `head_tables - base_tables == PHASE24_TABLES` | my phase added exactly these tables | a later phase's tables are also in the delta | asserted at `PHASE_REVISION`, then "later phases are additive" at head |

The reasoning matters more than the edits: each replacement is **stronger** than what it replaced. A table count
only catches "the number changed"; comparing the migrated schema against `Base.metadata` also fails when a migration
creates a table no model declares, or a model has no migration — and it needs no edit next phase. Asserting the exact
delta at `PHASE_REVISION` keeps the original precise claim ("0038 adds precisely these seven tables"), which the
version-at-head form had silently weakened to "whatever the head happens to be".

Two guards were added so the assertions cannot rot back into decoration:

* `_migration_head.resolved_head()` raises if the graph has more than one head, so a branched chain is a failure
  rather than a revision mismatch;
* `scripts/verify_migrations.sh` no longer names a revision. It resolves the head from `alembic heads`, requires
  exactly one, and exits non-zero if it cannot — replacing the literal that had already drifted once (it still said
  `0037_report_subscriptions` after 0038 landed).

`scripts/verify_pg16_migrations.py` now requires Phase 25's own server-only evidence by name (the additive 0039
migration and its two fail-closed downgrade guards, the closed scope CHECK, concurrent rate-limit increments, and
disjoint concurrent webhook claims), so Phase 25's PostgreSQL coverage is a named CI result rather than something
buried in an aggregate run.

## 3.10 The Phase 24 browser suite was coupled to a minified name

Adding `frontend/src/components/ApiPlatformView.tsx` failed the Phase 24 Chromium job, and the failure reproduced on
a re-run — so it was a real consequence of this phase, not a flake.

**Cause.** `tests/browser/test_phase24_real_product_browser.py` proves finding 6(a) by rewriting the *built* bundle:
it replaces the compiled `include` credential mode with `same-origin` and asserts the sign-in journey breaks. It
tried the unminified form first, then fell back to a hardcoded **`hp="include"`** — a name esbuild had assigned. One
more module in the chunk shifted esbuild's scope analysis, the constant became `pp`, the mutation matched nothing,
and a correct frontend change failed the suite looking like an SSO regression.

The failure was safe (the guard asserted the mutation changed something, so the job failed rather than passing
vacuously), but the test depended on a build detail it cannot know.

**Fix, and a wrong first fix.** The identifier is derived from the artefact. Accepting any `<id>="include"` binding
was too broad: React ships `a.crossOrigin==="use-credentials"?r.credentials="include"`, so a blanket match rewrote
the bundled framework and contradicted the test's own claim that the only edit is one string. A candidate binding is
now rewritten only when the same chunk also passes it as `credentials: <id>` — exactly what `SSO_CREDENTIALS`
compiles to, and something a member assignment can never satisfy. Against the real built chunk: one binding
rewritten, React's untouched.

`tests/unit/test_phase24_bundle_mutation.py` pins both directions, the "no match on an unknown bundle" case, and
(when `frontend/dist` exists) that the real chunk is mutated exactly once. It is a unit test because the browser job
asserts that exactly 26 tests execute; adding a 27th there would fail its own assertion.

The general lesson matches §3.9: an assertion that names a *derived* value — a head revision, a table count, a
minified identifier — is a test that fails on the next unrelated correct change. Derive it, and assert the property
you actually meant.

## 3.11 A credential outlives the session secret, so its key material is separate and versioned

The first implementation derived the credential hash from `TMU_CAT_SESSION_SECRET`. That is a real bug wearing
config's clothing: rotating the session secret is a routine response to an unrelated incident, and it would have
silently invalidated **every** API credential in the deployment — every integration would start returning the
generic 401 of §5.1, with nothing in the logs saying why. A machine credential is a durable integration contract;
the key beneath it needs its own lifecycle.

Two dedicated settings carry the key material, both refused by config when the platform is enabled and either is
missing:

* `TMU_CAT_API_CREDENTIAL_HASH_KEYS` — a **versioned keyring**, `v1:<secret>[,v2:<secret>…]`.
* `TMU_CAT_API_CREDENTIAL_HASH_ACTIVE_KEY_VERSION` — which generation hashes *new* credentials.
* `TMU_CAT_API_RATE_LIMIT_HMAC_SECRET` — bucket keys only, never shared with the keyring.

The hash is `HMAC-SHA256(keyring[version], "tmu-cat-api-credential-v1|" + version)` — the version is inside the
message, so one secret cannot produce the same digest under two labels. Each `api_credentials` row stores the
generation that hashed it (`hash_key_version`, added by `0039`), and **verification uses the row's own generation,
not the active one**. That single choice is what makes rotation non-disruptive:

| Operation | Effect on live credentials |
| --- | --- |
| Add `v2`, point `ACTIVE` at it | none — `v1` rows keep verifying against `v1` |
| Re-issue or revoke a credential | it is hashed under the active generation from then on |
| Remove `v1` while a `v1` row exists | those credentials stop authenticating (refused, never a silent fallback) |

A row naming a generation that is absent from the keyring is refused rather than tried against every key: trying
all of them would turn rotation into an expensive brute force on every request and would mask a misconfiguration
as a wrong token. Seven tests cover the ladder — issue-under-v2, verify-after-rotation, missing-generation
refusal, digest stability across restarts, and the config validation itself.

The rate-limit key is deliberately *not* versioned: buckets are ephemeral, so rotating it just resets live
counters. It is still separate from both other secrets, because sharing one value across three purposes means one
leak compromises all three.

## 3.12 The event publisher exists so "webhooks" is not a table with no writer

`WebhookEndpoint`, `WebhookDelivery` and the delivery worker were all correct and all unreachable: nothing in the
application ever produced a delivery row. A webhook system that no domain operation feeds is a schema, not a
feature, and no amount of worker correctness would have shown it.

`app/api_platform/events.py` is now the single publishing path, and real request paths call it:

| Event | Identity key | Emitted from |
| --- | --- | --- |
| `document.created` | `(document_id, version_number)` | `document_service` upload |
| `document.approved` | `(document_id)` | `document_service` approval |
| `document.exported` | `(artifact_id)` | `document_service` export |
| `project.created` | `(project_id)` | `main.create_project` |
| `glossary.updated` | `(concept_id)` | `main.add_termbase_concept` |
| `quality.evaluation_completed` | `(evaluation_id)` | `quality_service` |
| `delivery.published` | `(package_id, delivered-transition count)` | `delivery_service` |
| `workflow.transition_completed` | `(instance_id, from_stage, to_stage)` | `workflow_service.transition_instance` |

Three properties of that table are load-bearing:

* **The identity is derived from the business fact, not generated.** `event_identity(event_type, *parts)` is a
  deterministic uuid5 over the event type and its natural key. Replaying the same committed fact therefore
  produces the *same* `event_id`, and the `(endpoint_id, event_id)` unique index absorbs the duplicate inside a
  savepoint. Visibility is not a retry: only the underlying fact being created again can cause a second delivery.
* **Selection is structural.** Tenant and state are filtered in SQL (`organisation_id`, `status='active'`), and
  the `event_types` match is whole-token, so `document.created` never matches a subscription to
  `document.exported`. An event type outside `PUBLISHED_EVENT_TYPES` raises rather than silently fanning out to
  nobody.
* **Fan-out is skipped when nobody listens.** With no subscribed endpoint it is a no-op returning `fanout=0`, so a
  deployment that has configured no webhooks pays nothing for the call site — which is why adding these calls to
  `document_service` did not change the timing or the failure behaviour of any existing operation.

`workflow.transition_completed` is emitted **only when a next stage exists**. A transition that completes an
instance has no successor stage to name, and publishing it from the terminal branch meant the payload builder
dereferenced `None` — five Phase 17 tests caught it immediately. The event says "a transition moved the instance
*to* a stage", so an event with no destination is not a smaller version of this event; it is a different one.

Payload: `{schema_version, event_id, event_type, organisation_id, occurred_at, data}`, sorted keys, refused above
32 KiB. Publishing happens **before** the handler's commit, because this application has no auto-commit and a
publish after the commit point would be unreachable on the error path.

`publish_event` opens a savepoint whose release is independent of the enclosing transaction, so a test cannot
"prove" a phantom event was avoided by publishing and then rolling back — it will still see the row. The tests
drive a real refused request instead, which is what actually keeps the row from being created.

## 4. Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `TMU_CAT_API_PLATFORM_ENABLED` | `false` | Register the admin and public surfaces at all |
| `TMU_CAT_API_RATE_LIMIT_ENABLED` | `false` | Enforce per-credential and per-organisation limits |
| `TMU_CAT_API_RATE_LIMIT_PER_CREDENTIAL` | `600` | Requests per window per credential |
| `TMU_CAT_API_RATE_LIMIT_PER_ORGANISATION` | `3000` | Requests per window across the tenant |
| `TMU_CAT_API_RATE_LIMIT_WINDOW_SECONDS` | `60` | Fixed-window length |
| `TMU_CAT_API_RATE_LIMIT_RETENTION_SECONDS` | `3600` | How long a spent window row is kept |
| `TMU_CAT_API_IDEMPOTENCY_RETENTION_SECONDS` | `86400` | How long a replay key stays replayable |
| `TMU_CAT_API_CREDENTIAL_MAX_LIFETIME_DAYS` | `365` | Default expiry applied when none is requested; `0` disables |
| `TMU_CAT_WEBHOOK_DELIVERY_MAX_ATTEMPTS` | `6` | Attempts before dead-letter |
| `TMU_CAT_WEBHOOK_DELIVERY_TIMEOUT_SECONDS` | `10` | Per-attempt HTTP timeout |
| `TMU_CAT_WEBHOOK_RETRY_BASE_SECONDS` | `30` | First backoff step |
| `TMU_CAT_WEBHOOK_RETRY_MAX_SECONDS` | `3600` | Backoff cap |
| `TMU_CAT_WEBHOOK_DELIVERY_RETENTION_DAYS` | `30` | Terminal deliveries kept before the sweep |
| `TMU_CAT_API_CREDENTIAL_HASH_KEYS` | *(none)* | **Required** when the platform is on — versioned keyring `v1:<secret>[,v2:<secret>]` |
| `TMU_CAT_API_CREDENTIAL_HASH_ACTIVE_KEY_VERSION` | `v1` | Generation used to hash **new** credentials |
| `TMU_CAT_API_RATE_LIMIT_HMAC_SECRET` | *(none)* | **Required** when the platform is on — bucket keys only |

**Fail closed.** `Settings` refuses to start on any of these, rather than running a state that looks protected and
is not:

* the platform enabled with rate limiting disabled;
* a non-positive or out-of-range limit;
* a per-credential limit above the per-organisation limit (a credential could never reach its own documented
  limit);
* a retention shorter than the window (a bucket would expire before its window closed, resetting a client
  mid-window);
* the platform enabled without a credential keyring or without a dedicated rate-limit bucket key;
* a keyring missing its active generation, or an active version that names no secret;
* a keyring secret shorter than 32 characters in a hardened environment.

Neither the credential keyring nor the rate-limit key falls back to `TMU_CAT_SESSION_SECRET`. Config fails to start
instead, because a credential key silently derived from the session secret is the bug §3.11 fixes.

---

## 5. Published contract

### 5.1 Authentication

`Authorization: Bearer tmucat_ak_…`. Every failure — missing, malformed, unknown, revoked, expired — returns the
**same** `401 API_CREDENTIAL_INVALID` body. A distinct "revoked" code would confirm to the holder of a stolen
token that it was once real, and would let a caller enumerate credentials by watching for the difference.

Scopes are checked after authentication and before any data access, so a `403 API_SCOPE_DENIED` is reachable only
by a valid credential and leaks nothing to a stranger. The rate limit is charged last, so a caller who cannot
authenticate cannot consume anyone's quota.

### 5.2 Rate-limit headers

`X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` on every response, and `429 API_RATE_LIMITED`
with `retryable: true` when exceeded.

### 5.3 Idempotency

`Idempotency-Key: <8-128 chars of [A-Za-z0-9._:-]>`. A repeat with the same key **and the same body** returns the
original status and body with `Idempotent-Replayed: true` and performs no second side effect. The same key with a
**different** body is `409 API_IDEMPOTENCY_CONFLICT` — silently answering with the earlier result is the failure
mode that makes teams believe an update applied. Keys are scoped per credential and replayable for
`TMU_CAT_API_IDEMPOTENCY_RETENTION_SECONDS`; after that the key is a new request. This protects against *retries*,
not *concurrency*: two simultaneous first-attempts race, one wins the unique constraint and the loser is told to
retry.

### 5.4 Webhooks

Headers on every delivery:

```
X-Vertias-Timestamp:  <unix seconds>
X-Vertias-Signature:  v1=<hex hmac-sha256(secret, "{timestamp}.{body}")>
X-Vertias-Event-Id:   <stable event id — dedupe on this>
X-Vertias-Event-Type: document.approved
X-Vertias-Delivery-Id: <delivery row id>
X-Vertias-Delivery-Semantics: at-least-once; ordering not guaranteed
```

* **At-least-once.** A receiver may see the same event twice; dedupe on `X-Vertias-Event-Id`.
* **No ordering guarantee.** A retry of an older event can arrive after a newer one.
* **Timestamp inside the MAC.** A captured signature cannot be replayed with a new timestamp. Receivers should
  reject timestamps outside their tolerance (5 minutes recommended).
* **Retry.** Bounded exponential backoff `base · 2^(n-1)` capped at the configured maximum. `4xx` other than
  `408`/`429` dead-letters immediately — retrying a rejection looks like an attack to the receiver. Transport
  exceptions are retryable and persist only the exception *class*, never its message.
* **Terminal dead-letter.** After `TMU_CAT_WEBHOOK_DELIVERY_MAX_ATTEMPTS` the delivery is `dead_letter`, never
  claimed again, visible to administrators with its last error and full attempt history. There is no silent
  infinite retry. `dead_letter` requires a non-empty `last_error`, enforced by a CHECK constraint.
* **Redirects are not followed**, so a `30x` cannot move the signed body to an unapproved origin.
* **The delivered address is the checked address** (§3.5): the hostname is resolved per attempt, every answer must
  be public, and the socket is pinned to it while TLS still verifies the approved hostname.

#### The eight event types

| Event | `data` identity | Subscribed when the endpoint lists |
| --- | --- | --- |
| `document.created` | `document_id`, `version_number` | `document.created` |
| `document.approved` | `document_id` | `document.approved` |
| `document.exported` | `artifact_id` | `document.exported` |
| `project.created` | `project_id` | `project.created` |
| `glossary.updated` | `concept_id` | `glossary.updated` |
| `quality.evaluation_completed` | `evaluation_id` | `quality.evaluation_completed` |
| `delivery.published` | `package_id`, delivered-transition count | `delivery.published` |
| `workflow.transition_completed` | `instance_id`, `from_stage`, `to_stage` | `workflow.transition_completed` |

`PUBLISHED_EVENT_TYPES` is asserted equal to the admin `WEBHOOK_EVENT_TYPES` vocabulary *and* to the eight
`EVENT_*` constants, with exactly one typed wrapper per constant — so a ninth constant cannot be added without a
publisher, and a publisher cannot be added for a type an endpoint cannot subscribe to. `workflow.
transition_completed` is emitted only when the transition has a destination stage (§3.12).

### 5.5 Error contract

The existing `CatDomainError`/`DiagnosticErrorCode` envelope is unchanged and now documented for the API:

```json
{
  "error_code": "API_SCOPE_DENIED",
  "stage": "upload_stream",
  "message": "…",
  "recovery_hint": "…",
  "retryable": false,
  "diagnostics": { "required_scopes": ["projects:read"] }
}
```

Codes added in this phase: `API_CREDENTIAL_INVALID`, `API_CREDENTIAL_EXPIRED`, `API_SCOPE_DENIED`,
`API_RATE_LIMITED`, `API_IDEMPOTENCY_CONFLICT`, `API_IDEMPOTENCY_KEY_INVALID`, `WEBHOOK_ENDPOINT_INVALID`,
`WEBHOOK_ENDPOINT_NOT_FOUND`, `WEBHOOK_EVENT_UNKNOWN`, `WEBHOOK_SECRET_INTEGRITY_FAILED`. The wire value equals
the name, so a client's string comparison is stable; codes are added, never repurposed.

---

## 6. Operations

* **Retention.** `purge_expired_buckets`, `purge_expired_records` and `purge_old_deliveries` each delete in bounded
  batches (default 500) — an unbounded `DELETE` after a long outage would hold locks on a hot table. Attempt rows
  cascade with their delivery, so no orphan history accumulates.
* **Delivery worker.** `run_once(db, settings=…, transport=…)` claims a bounded batch
  (`SELECT … FOR UPDATE SKIP LOCKED` on PostgreSQL) and commits **one transaction per delivery**, so a poisoned
  row cannot stall the batch. Like the platform's other workers it is *not* started by the application lifespan and
  no scheduler was added: running it is an operator decision.
* **Retention worker.** `python -m app.workers.api_platform_cleanup --once` applies all three retention policies
  in one bounded pass (bucket rows, expired idempotency records, terminal deliveries past retention), and is step 3
  of `app.workers.operational_cycle.run_once` when the platform is enabled. `run_once(session_factory, settings,
  batch_size≤5000, max_batches≤100)` reports `more_work_remaining` rather than looping forever, a failure in one
  table does not stop the others (the run is reported `status="failed"` with the per-table detail), and a
  **pending or retrying delivery is never collected** — retention only touches terminal rows, so a sweep can never
  delete work the delivery worker still owes. Without this invocation the retention settings alone collect nothing.
* **Downgrade.** `0039` refuses to drop while any **active** API credential or any **non-terminal** webhook
  delivery exists. Both are live state, not configuration. An inert endpoint does not block a rollback — refusing
  to let an operator remove unused configuration would make the rollback useless.

---

## 7. What this phase does **not** do

* No external integration is activated; no third-party endpoint is contacted by any test or by a default
  configuration. Tests that need a wire either use a recording transport or a TLS server the test itself starts on
  loopback, so no test depends on the network being reachable.
* No Redis, no broker, no paid service, no new infrastructure.
* No change to DNS, Cloudflare, Render, Neon, R2 or Vercel, and no staging or production migration was applied.
* No SMTP or scheduler activation.
* Phases 26–29 are not started.
* The public surface is deliberately small: tenant-scoped reads over existing models plus one real write. A second
  document-ingestion implementation beside `document_service` would be exactly the duplication the directive
  forbids, and this phase is about proving the platform beneath an API, not about re-implementing the domain.
* `API_CREDENTIAL_EXPIRED` exists in the vocabulary but is not currently emitted: an expired credential returns the
  generic 401 like every other authentication failure (§5.1), because distinguishing it would tell a token holder
  that the token was once valid.

## 7a. What CI found that local runs did not

Two frontend tests passed locally and failed on the runner. Both were **real**, and neither was a flake to be
retried away.

**The product bug.** `ApiPlatformView` guarded the credentials table with a loading state but rendered the
endpoint and delivery tables unconditionally. During the in-flight window the screen said *"No endpoints. Events
are not sent anywhere until you add one."* and *"No deliveries yet."* — asserting that a tenant has no webhooks
while the request that would have shown them was still outstanding. The same shape appeared in the per-delivery
attempt history ("No attempts recorded for this delivery yet." while fetching). That is a lie to an operator
reading the page, and it is also why the tests were order-dependent: `findByTestId("delivery-table")` resolved on
the *first* render, so a click on "History" raced the load. All three panels now render a loading state and their
honest empty state only afterwards.

**The test bug.** A Phase 23 assertion waited for a testid that exists before health loads, then read the text
synchronously; the pre-load value is `deliveryStateLabel(undefined)` = "Never executed", so on a slow runner it
read the pre-load text and failed with `Expected "Deferred", received "Email channel: Never executed"`. Both
assertions now `waitFor` the payload rather than the container.

**How these were proved rather than assumed.** Each was reproduced on demand by delaying only the mocked
response — the CI error appeared verbatim at 250–300 ms, and the corrected tests pass at the same delay. A new
test (`never claims an empty platform while the load is still in flight`) pins the product bug: restoring the old
unguarded table makes it fail with the exact `to be null` assertion. All 27 Phase 25 UI tests and all 22 Phase 23
UI tests now pass with every stub delayed by 250–300 ms, not just at full speed.

**The performance test.** `test_1200_segment_docx_ingestion_windowed_query_tm_lookup_and_export` failed once on
the runner with a 2.50s windowed query against a 1.0s limit. The measured route is untouched by this branch (the
diff adds a publish call to write paths only), the query measures ~0.03s locally and ~0.12s with the machine
deliberately saturated 8× — a single wall-clock sample on a shared runner measured the runner. The limit is
unchanged, but it is now applied to the **median of three** identical queries after a warm-up. Proved still
sensitive: injecting a 1.3s per-request delay fails it with `median windowed query took 1.33s`.

---

## 8. Verification performed

| Suite | Command | Result |
| --- | --- | --- |
| Phase 25 unit | `pytest tests/unit/test_phase25_*.py` | 207 passed (72 API platform + 59 webhooks + 15 OpenAPI + 33 SSRF + 2 TLS pinning + 26 publishers) |
| Phase 25 UI | `npx vitest run src/test/phase25_api_platform_ui.test.tsx` | 28 passed (also green with every API stub delayed 250 ms) |
| Phase 25 PostgreSQL 16 | `pytest tests/postgres/test_postgresql16_api_platform.py` | 33 passed |
| PostgreSQL 16, whole chain | `pytest tests/postgres` | 126 passed |
| `verify_pg16_migrations.py` on that JUnit report | `python3 scripts/verify_pg16_migrations.py` | 126 tests, 0 failed, 0 skipped, required evidence present |
| Migration ladder | `bash scripts/verify_migrations.sh` | forward → rollback → re-upgrade, head `0039_api_platform` |
| Backend regression | `pytest tests/unit tests/integration` | 2528 passed, 2 skipped |
| Frontend | `npx vitest run` | 263 passed, 3 skipped (26 files passed, 1 skipped) |
| Phase 24 Chromium (CI) | `pytest tests/browser` | 26 passed, 0 failed, 0 skipped |
| Bundle-mutation unit tests | `pytest tests/unit/test_phase24_bundle_mutation.py` | 10 passed |
| Typecheck | `npm run typecheck` | clean |
| Lint (not a project gate) | `ruff check` on the new modules | 31 remaining, all `B008` (`Depends()` in defaults) |

The PostgreSQL suites boot a real server through `pgserver` (or use `TMU_CAT_TEST_POSTGRES_URL`); the migration
ladder upgrades from `0038_identity_federation`, never from a hardcoded "head", and its downgrade is exercised
with and without data. The same is now true of the phase suites and of `scripts/verify_migrations.sh` (§3.9).

`ruff` is not configured in this repository and no workflow runs it; Phase 24's own modules report 106 findings under
the same default rule set, so the 31 `B008` findings here are not a regression and were deliberately not "fixed" —
replacing `Depends()` defaults with `Annotated[...]` would diverge from every other router in the codebase.
