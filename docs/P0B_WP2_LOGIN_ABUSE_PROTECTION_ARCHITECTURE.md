# VeritasCAT P0-B WP-2 — Enterprise Login Abuse Protection Architecture & Threat Model

## 1. Threats Addressed

WP-2 hardens `POST /api/v1/auth/login` against unauthenticated credential and availability attacks while preserving P0-A RBAC/isolation invariants and WP-1 session-lifecycle and security-audit guarantees:

1. **Single-source online brute force:** Rapid password guessing against a known or guessed email address from a single client IP (`account_ip` dimension).
2. **Single-source credential stuffing & password spraying:** Testing leaked credential pairs or common passwords across many existing and non-existing accounts from one client IP (`ip` dimension).
3. **Distributed multi-IP password guessing against a targeted account:** Coordinated botnet attempts rotating source IPs against one target email (`account` dimension + elevated per-IP sensitivity).
4. **Targeted account-lockout denial of service (DoS):** Adversarial attempts to keep a known executive, PM, or administrator email continuously locked out by repeatedly sending failed logins (`account_ip` / `account` separation + bounded short global burst cooldown).
5. **Account, status, and lockout enumeration (response & timing side channels):** Probing whether an email is registered, whether an account is deactivated, whether a password matched on a deactivated/restricted account, or whether an account is currently rate-limited.
6. **Concurrent burst threshold bypass & lost counter updates:** Parallel HTTP requests racing across multiple workers/connections to exceed configured attempt budgets or overwrite concurrent failure increments.
7. **Security-audit write amplification & PII leakage:** Flooding `auth_security_events` with unbounded rows during sustained attacks or persisting raw emails, passwords, hashes, or raw client IPs.

---

## 2. Attacker Capabilities & Trust Boundaries

- **External unauthenticated network attacker:** Can send arbitrary concurrent `POST /api/v1/auth/login` requests, spoof HTTP headers (`X-Forwarded-For`, `CF-Connecting-IP`, `X-Real-IP`, `User-Agent`), probe arbitrary valid/invalid emails and Unicode/case variants, and measure round-trip HTTP response statuses, bodies, headers, and latencies.
- **Authenticated low-privilege attacker:** May possess one valid credential and attempt to interleave valid logins to reset source-IP spray counters (mitigated: valid login resets only `account_ip`, never `ip` or `account`).
- **Reverse-proxy trust boundary (reusing WP-1 `WP1-F04`):** Client IP headers are untrusted by default (`TMU_CAT_TRUST_PROXY_HEADERS=false`). Forwarded IP headers are consulted **exclusively** through WP-1's `resolve_effective_client_ip()` in `backend/app/services/security_audit_service.py` when `TMU_CAT_TRUST_PROXY_HEADERS=true` **and** `request.client.host` matches a startup-validated CIDR in `TMU_CAT_TRUSTED_PROXY_CIDRS`. WP-2 introduces zero duplicate proxy-parsing paths.
- **Multi-worker / multi-instance application tier:** Application memory is non-authoritative across Gunicorn/Uvicorn workers and horizontal container replicas; PostgreSQL (`login_rate_limit_buckets`) is the single authoritative coordination point.

---

## 3. Rate-Limit Key Design

Every login attempt evaluates three orthogonal database-backed buckets in `login_rate_limit_buckets`, keyed by `(scope, bucket_key)` where `bucket_key` is always a 64-character lowercase hex `HMAC-SHA256` digest:

1. **`scope = "account"`:** `HMAC-SHA256(subkey_account, canonical_email_utf8)` where `canonical_email = email.strip().lower()`.
2. **`scope = "ip"`:** `HMAC-SHA256(subkey_ip, canonical_ip_bytes)` where `canonical_ip` is `ipaddress.ip_address(...).compressed` extracted via WP-1 `resolve_effective_client_ip()`, or constant sentinel `b"<unknown-peer>"` when transport metadata lacks a parseable IP (failing closed rather than skipping IP dimensions on Unix sockets or non-IP peers).
3. **`scope = "account_ip"`:** `HMAC-SHA256(subkey_account_ip, f"{len(email_bytes)}:".encode("ascii") + email_bytes + b"|" + canonical_ip_bytes)` — injective length-prefixed framing prevents delimiter collisions across arbitrary email strings.

No raw email addresses, passwords, password hashes, session tokens, or unmasked IP addresses are ever stored in `login_rate_limit_buckets`.

---

## 4. Cryptographic / HMAC Domain Separation

WP-2 enforces strict PRF domain separation across all secrets and digests:

| Purpose | Root Secret Setting (Fallback) | Domain Separation Label |
|---|---|---|
| Bearer session `token_hash` (WP-1) | `TMU_CAT_SESSION_SECRET` | Direct `HMAC-SHA256` over `tmucat_...` bearer token |
| Audit `email_hmac` (WP-1) | `TMU_CAT_SECURITY_AUDIT_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp1:security-audit:email-hmac:v1` |
| Audit `ip_hmac` (WP-1) | `TMU_CAT_SECURITY_AUDIT_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp1:security-audit:ip-hmac:v1` |
| Rate-limit `account` key (WP-2) | `TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp2:login-rl:account:v1` |
| Rate-limit `ip` key (WP-2) | `TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp2:login-rl:ip:v1` |
| Rate-limit `account_ip` key (WP-2) | `TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp2:login-rl:account-ip:v1` |
| Dummy password `scrypt` salt (WP-2) | `TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp2:login-dummy-scrypt-salt:v1` |

Even when optional dedicated secrets fall back to `TMU_CAT_SESSION_SECRET`, every derived 256-bit subkey (`HMAC-SHA256(root, domain_label)`) is cryptographically independent: `login_rate_limit_buckets.bucket_key` cannot be correlated with `auth_security_events.email_hmac`/`ip_hmac` or `user_sessions.token_hash` without the server secret. (Per standing P0-B cryptographic constraints, one-way `HMAC-SHA256` is used strictly for pseudonymous keying; future WP-4 reversible TOTP secrets must use `cryptography` `AESGCM` or `Fernet`.)

---

## 5. Database Schema, Atomicity & Multi-Worker Concurrency Approach

Additive Alembic migration `0010_p0b_wp2_login_abuse_protection` creates `login_rate_limit_buckets`:
- Columns: `id` (PK), `scope`, `bucket_key`, `failure_count`, `in_flight_count`, `strike_level`, `blocked_count`, `window_started_at`, `in_flight_until`, `last_failure_at`, `restricted_until`, `last_blocked_audit_at`, `expires_at`, `created_at`, `updated_at`.
- Constraints & indexes: `UNIQUE (scope, bucket_key)`, `CHECK (scope IN ('account', 'ip', 'account_ip'))`, `CHECK (length(bucket_key) = 64)`, non-negative counter `CHECK`, `ix_login_rl_buckets_expires_at`, and `ix_login_rl_buckets_restricted_until`.

### Three-Phase Lock-Minimized Atomic Protocol (Zero Lost Increments, Zero Burst Bypass, Zero Pool Starvation)
Holding PostgreSQL `FOR UPDATE` locks across `~20 ms` `scrypt` hashing would allow single-IP floods to stall pooled DB connections; conversely, checking thresholds without reserving in-flight attempts would let 100 simultaneous connections test 100 passwords before attempt #5 commits. WP-2 solves both:

1. **Canonical Deadlock-Free Lock Order:** The 3 bucket keys `(scope, bucket_key)` are always sorted lexicographically (`"account" < "account_ip" < "ip"`), guaranteeing a cycle-free global lock acquisition order across all PostgreSQL workers.
2. **Phase 1 — Atomic Pre-Check, Caller-Scoped Fast Rejection & In-Flight Slot Reservation (`< 1 ms` DB tx, committed before `scrypt`):**
   - Materializes missing bucket rows via `INSERT ... ON CONFLICT (scope, bucket_key) DO NOTHING` (PostgreSQL 16 & SQLite) and locks all 3 rows via `SELECT ... ORDER BY scope ASC, bucket_key ASC FOR UPDATE` on PostgreSQL (`ensure_sqlite_immediate_write_tx` `BEGIN IMMEDIATE` on SQLite).
   - Recovers stale `in_flight_count` if `in_flight_until <= now` (crash-safe self-healing if a worker died mid-request) and decays expired windows/strikes.
   - **Caller-Scoped (`ip` / `account_ip`) Fast Rejection (`WP2-F01`, `WP2-F05`):** Distinguishes caller-scoped restrictions (`ip`, `account_ip`) from cross-IP `account`-only restrictions **before any `users` table query**:
     - `ip` depends solely on the caller's own client IP address (independent of target email, user existence, `is_active`, or password).
     - `account_ip` depends solely on the caller's own prior `(email, ip)` attempts, which transition at identical thresholds for unknown emails, active accounts, and deactivated accounts.
     - Consequently, if `ip` or `account_ip` already has `restricted_until > now` (or hits `in_flight` burst overflow), Phase 1 evaluates and rejects **before loading `User`** (`0` `users` SQL queries and `0` `scrypt` calls), increments `blocked_count`, records throttled `auth.login.rate_limited` (`organisation_id=NULL`, `user_id=NULL`, `fast_rejected=True`) if due, commits immediately, and returns the uniform `401` response — even if valid credentials were submitted. Only requests whose caller-scoped `ip` and `account_ip` buckets are clean proceed to load the `User` candidate.
   - **Cross-IP `account`-Only Restriction Reservation (`WP2-F01`):** If `ip` and `account_ip` are both clean for the caller IP while `account` alone is restricted (or overflowed), Phase 1 sets `admitted = False`, reserves `in_flight_count` on `("ip", "account_ip")`, commits, and **still executes Phase 2 `scrypt`** so a passive clean observer IP cannot infer via response latency whether an email is currently under global `account` restriction.
   - **Admitted Reservation:** When all 3 scopes are unrestricted and below burst capacity, `admitted = True`, `in_flight_count` is incremented on all 3 scopes (`in_flight_until = now + login_in_flight_ttl_seconds`), and Phase 1 commits immediately — releasing all DB locks before `scrypt` runs.
3. **Phase 2 — Policy-Bounded, Timing-Equalized `scrypt` Verification (`~20 ms` CPU, zero DB locks held):**
   - Validates `candidate_pw_hash` via `parse_approved_scrypt_hash()` (`WP2-F02`) before invoking `hashlib.scrypt`.
   - Executes `verify_password()` against the user's validated `scrypt` hash — or against a deterministic HMAC-salted canonical dummy `scrypt` hash (`N=8192, r=8, p=1, dklen=32`) whenever the account is unknown, lacks a password hash, or has an out-of-policy (weak, excessive, or malformed) stored hash.
4. **Phase 3 — Atomic Post-Verification Settlement, Rehash, Session Issuance & Audit (`< 1 ms` DB tx):**
   - Re-acquires the 3 bucket locks in canonical order, decrements `in_flight_count` on `reserved_scopes`, and settles final outcome:
     - If `not admitted` or any bucket became `restricted_until > now`: denies login (`401`) even if valid credentials matched. When `account` alone restricted an invalid-credential probe from a clean IP, `_record_failure_on_buckets` increments `account.blocked_count` (without extending `account.restricted_until`) while incrementing the caller's `ip` and `account_ip` counters so repeated probes from that IP lock `account_ip` after `login_account_ip_elevated_max_attempts` (`2`) attempts and switch to Phase 1 `0`-`scrypt` fast rejection thereafter. Valid credentials arriving during an active `account` restriction are still denied (`401`) without poisoning the caller's clean `ip` / `account_ip` counters.
     - If authentication failed (`user is None`, out-of-policy/empty hash, wrong password, or `!user.is_active`): increments `failure_count`, computes progressive `restricted_until` if threshold reached, records internal `AuthSecurityEvent`, commits, and returns uniform `401`.
     - If authentication succeeded on an active live-rechecked user: resets `account_ip` bucket (`failure_count = 0, strike_level = 0, restricted_until = NULL`), transparently upgrades any bounded non-canonical legacy `scrypt` hash to canonical `scrypt$8192$8$1$<16B-salt>$<32B-digest>` (`WP2-F02`), runs throttled opportunistic retention cleanup if due, issues `UserSession`, records `auth.login.succeeded`, and commits atomically.

---

## 6. Progressive Restriction Policy & Account-DoS Mitigation

| Dimension | Default Window | Default Threshold | Progressive Schedule (`base * 2^(strike-1)`) | Max Cap | Reset on Valid Login? |
|---|---|---|---|---|---|
| `account_ip` | `900s` (15m) | `5` (`2` when `account` elevated) | `60s -> 120s -> 240s -> 480s -> 900s` | `900s` (15m) | **Yes** (`account_ip` only) |
| `ip` | `900s` (15m) | `20` | `60s -> 120s -> 240s -> 480s -> 900s` | `900s` (15m) | **No** (anti-interleaving) |
| `account` | `300s` (5m) | Elevated at `10`; hard burst at `25` | `30s -> 60s -> 120s` | `120s` (2m) | **No** (auto-decays) |

### Account-DoS vs Distributed-Attack Trade-Off Analysis (`WP2-F04`)
- **Aggregate-counter enforcement (no raw IP storage or distinct-IP cardinality table):** `login_rate_limit_buckets` tracks **aggregate** unrestricted failed attempts on `account` (`account.failure_count` within `login_account_window_seconds = 300s`), not an explicit distinct-IP cardinality counter, preserving zero raw-IP storage and bounded O(1) per-account state.
- **Exact piecewise threshold arithmetic under default settings:** Because an already-restricted `account_ip` bucket is fast-rejected in Phase 1 (`blocked_count += 1` only; `account.failure_count` is not incremented):
  - **Single-IP harassment (`1` IP):** Contributes `5` failures before `account_ip` locks for `60s`. Even if that IP waits out its progressive `account_ip` expiries (`t = 61s` -> `+1` failure -> `120s` lock; `t = 182s` -> `+1` failure -> `240s` lock), a single IP can contribute **at most `7` failures** across an entire `300s` `account` window (`7 < 25`) and therefore **can never trigger global `account` restriction**.
  - **Immediate simultaneous multi-IP burst:** The first `2` IPs can each contribute `5` failures (`2 * 5 = 10`, reaching `login_account_elevated_threshold = 10`). Once elevated, subsequent fresh IPs are capped at `login_account_ip_elevated_max_attempts = 2` failures per IP: the next `7` IPs contribute `7 * 2 = 14` failures (`10 + 14 = 24`), and a **`10th` distinct IP** contributes the `25th` failure (`25 >= 25`) that triggers `account` restriction. (If multiple IPs also time retries across `60s`/`120s` `account_ip` expiries within the same `300s` window, **at least `5` distinct IPs** — e.g. `7 + 7 + 4 + 4 + 3 = 25` — are still required; `1–4` IPs cannot reach `25` within `300s`.)
- **Legitimate-user lockout trade-off & enforceable `120s` maximum global duration (`WP2-F06`):** Once `account.failure_count` reaches `25` within `300s`, global `account` restriction engages for `30s` (Strike 1), `60s` (Strike 2), and `120s` (Strike 3+). Both startup configuration validation (`MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS = 120` in `backend/app/config.py`, rejecting any `TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_BASE_SECONDS` or `TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_MAX_SECONDS > 120`) and strike-calculation clamping (`_scope_lockout_bounds("account", settings)` in `login_abuse_service.py`) guarantee that a global `account` restriction **can never exceed `120` seconds (`2` minutes)**, while preserving independent configurability (`<= 86,400s`) on `account_ip` and `ip` restrictions. During an active `30s–120s` global `account` cooldown, a legitimate user signing in from a clean IP is temporarily denied (`401`) so a botnet cannot bypass the cap, while their clean `ip` / `account_ip` counters remain unpoisoned so sign-in succeeds immediately once the `<= 120s` cooldown expires.
- **Automatic decay without administrator intervention:** Blocked hits during an active `restricted_until` window do **not** extend `restricted_until`. Post-expiry failures within `login_escalation_window_seconds` (`3600s`) advance `strike_level` up to the configured cap; quiet periods `>= 3600s` reset `failure_count` and `strike_level` to `0`.

---

## 7. Unknown-Account Behavior

Unknown/non-existent email addresses execute the **exact same** code path and bucket state machine (`account`, `ip`, `account_ip`) as registered accounts:
1. Canonicalized via `email.strip().lower()` and keyed via the identical HMAC subkeys.
2. Subject to identical Phase 1 reservation, Phase 2 `scrypt(8192, 8, 1)` dummy verification, and Phase 3 counter/lockout progression.
3. Never create rows in `users`, never expose existence via HTTP status/body/headers, and log `AuthSecurityEvent` rows with `organisation_id = NULL`, `user_id = NULL`, `email_hmac = compute_email_hmac(...)`.

---

## 8. `scrypt` Parameter Policy, Timing Equalization & Reproducible Benchmarks (`WP2-F01`–`WP2-F03`)

1. **Uniform External Failure Contract:** Unknown email, wrong password, deactivated account (`!user.is_active`), passwordless/ineligible or out-of-policy hash account, and rate-limited/locked-out requests **all** return HTTP `401` with identical JSON (`error_code="AUTHORIZATION_DENIED"`, `message="Invalid email address or password."`, `recovery_hint="Verify your email and password and try again."`) and zero lockout-countdown headers.
   - *Frontend & WP-1 contract note:* Pre-WP-2 `POST /api/v1/auth/login` returned HTTP `403` (`"This user account has been deactivated by an administrator."`) when a deactivated user submitted a matching password, which leaked both account existence and password validity. WP-2 unifies `POST /api/v1/auth/login` to `401` while preserving internal `auth.login.failed_inactive_account` (`outcome="denied"`) in `auth_security_events` and preserving `403` on authenticated post-login endpoints (`/api/v1/auth/me`, protected routes) when an active session's user is subsequently deactivated.
2. **Approved `scrypt` Work-Factor Policy & Bounded Legacy Upgrade (`WP2-F02`):**
   - **Canonical `hash_password()` parameters:** `scrypt$8192$8$1$<16-byte lowercase hex salt>$<32-byte lowercase hex digest>` (`N = 2^13 = 8192`, `r = 8`, `p = 1`, `dklen = 32`).
   - **Policy enforcement before `hashlib.scrypt` (`parse_approved_scrypt_hash()`):**
     - **Input & syntax bounds:** Length `<= 256` chars, exact 6 `$`-delimited fields, canonical unsigned ASCII integer parameters, strict hex salt (`16..32` bytes) and digest (`32` bytes).
     - **Lower-bound enforcement (anti-timing-downgrade):** Rejects `N < 8192`, non-power-of-two `N`, `r < 8`, `p < 1`, or `< 16B` salt before `hashlib.scrypt` runs. On login, rejected weak hashes fall back to `build_dummy_password_hash()` (`N=8192, r=8, p=1`), preventing sub-cost hashes from executing faster than unknown-account dummy verification.
     - **Upper-bound enforcement (anti-CPU/RAM DoS):** Rejects `N > 16384`, `r > 8`, `p > 2`, `> 32B` salt, or `128 * N * r * p > 32 MiB` before `hashlib.scrypt`, and passes explicit `maxmem = 36 MiB` to OpenSSL `hashlib.scrypt` as defense-in-depth.
     - **Controlled legacy rehash:** Any stored hash within the bounded safe envelope (`N in {8192, 16384}`, `r == 8`, `p in {1, 2}`, `16..32B` salt) that is non-canonical (`needs_scrypt_rehash() == True`) authenticates without breaking user access and is **atomically rehashed to canonical `scrypt$8192$8$1$<16B-salt>$<32B-digest>`** in Phase 3 (`password_hash_rehashed=True`).
3. **Algorithm-Matched Dummy `scrypt` Verification & Caller-Scoped Fast Rejection (`WP2-F01`):**
   - When a request is **not** fast-rejected by a caller-scoped (`ip` / `account_ip`) restriction, WP-2 derives a 16-byte per-email salt via `HMAC-SHA256(dummy_salt_subkey, normalized_email)[:16]` and pairs it with an HMAC-derived 32-byte digest formatted as `scrypt$8192$8$1$<salt_hex>$<digest_hex>`, invoking `verify_password()` directly so hex decoding, `hashlib.scrypt`, and `hmac.compare_digest` execute with identical cost on unknown, active, deactivated, ineligible/out-of-policy, and `account`-only restricted states. No `time.sleep()` padding is used.
   - When the caller's own `ip` or `account_ip` bucket is already restricted (or burst-overflowed), Phase 1 rejects immediately with `0` `scrypt` calls; because `ip` depends solely on the caller's IP and `account_ip` transitions identically across unknown, active, and deactivated emails for that caller, fast rejection introduces zero third-party enumeration or password-validity timing oracle.
4. **Reproducible Statistical Benchmark Methodology & Verified Post-Remediation Results (`WP2-F03`, `WP2-F05`):**
   - **Committed benchmark tool (`scripts/benchmark_wp2_login_timing.py`):** Runs rotated interleaved rounds after warmup across all 7 timing-equalized states and all 6 caller-scoped fast-reject states (`existing`, `deactivated`, and `unknown` accounts under both `account_ip` and `ip` restrictions) while instrumenting both `hashlib.scrypt` call counts and SQLAlchemy `users`-table SQL query counts:
     - Live PostgreSQL 16.2 (`N = 40` rounds/condition):
       `./backend/.venv/bin/python scripts/benchmark_wp2_login_timing.py --engine postgres16 --rounds 40`
     - SQLite (`N = 20` rounds/condition, matching the fast automated pytest gate in `backend/tests/security/test_p0b_wp2_login_abuse_protection.py`):
       `./backend/.venv/bin/python scripts/benchmark_wp2_login_timing.py --engine sqlite --rounds 20`
   - **Verified PostgreSQL 16.2 (`N = 40`, `warmup = 4`) post-remediation results:**
     - Timing-equalized conditions (`40 / 40` `scrypt` calls each): `unknown_account` median `34.16 ms`, `wrong_password` median `34.23 ms`, `deactivated_valid_pw` median `34.51 ms`, `ineligible_empty_hash` median `34.51 ms`, `out_of_policy_weak_hash` median `34.83 ms`, `out_of_policy_excessive_hash` median `34.19 ms`, `account_only_restricted_clean_ip` median `33.71 ms` (**overall median spread across all 7 conditions: `1.12 ms`**).
     - Caller-scoped fast-reject conditions (`0 / 40` `scrypt` calls and `0 / 40` `users` SQL queries each): `account_ip_restricted_existing` median `6.98 ms`, `account_ip_restricted_deactivated` median `6.83 ms`, `account_ip_restricted_unknown` median `6.50 ms`, `ip_restricted_existing` median `6.42 ms`, `ip_restricted_deactivated` median `6.51 ms`, `ip_restricted_unknown` median `6.27 ms` (**fast-reject median spread across existing / deactivated / unknown accounts: `0.71 ms`**).
   - **Verified SQLite (`N = 20`, `warmup = 4`) post-remediation results:**
     - Timing-equalized conditions (`20 / 20` `scrypt` calls each): medians `32.26 ms`–`33.92 ms` (**overall median spread across all 7 conditions: `1.66 ms`**).
     - Caller-scoped fast-reject conditions (`0 / 20` `scrypt` calls and `0 / 20` `users` SQL queries each): medians `6.04 ms`–`6.82 ms` (**fast-reject median spread across existing / deactivated / unknown accounts: `0.78 ms`**).
   - **Documented Statistical Limitations:** Python GC pauses, OS thread scheduling, CPU frequency scaling, SQLite/PostgreSQL B-tree cache locality, and network jitter prevent mathematical constant-time guarantees.

---

## 9. Database Outage / Error Behavior (Fail-Closed)

If PostgreSQL/SQLite raises `SQLAlchemyError` (or any unexpected storage exception) during Phase 1 pre-check, user lookup, or Phase 3 settlement:
1. **Fail closed — never fail open:** Rate limiting is **never** bypassed and session tokens are **never** issued when rate-limit state cannot be verified or persisted.
2. The failed DB session is rolled back immediately.
3. A best-effort isolated `auth.login.infrastructure_error` (`outcome="failure"`) security audit write is attempted only if a clean session can commit without error; audit failure is swallowed safely.
4. The API returns HTTP `503` (`DiagnosticErrorCode.INTERNAL_UNEXPECTED`, safe service-unavailable message `"Authentication service is temporarily unavailable."`) with zero SQL, DSN, or schema details disclosed.

---

## 10. Security Audit Event Strategy & Log-Volume Bounds

WP-2 reuses WP-1's `auth_security_events` ledger and `record_auth_security_event()` sanitizer (`WP1-F05`/`WP1-F05-A`), never writing to `/api/v1/activity` (`audit_events`):
- `auth.login.succeeded` (`outcome="success"`): Valid login; includes `recovered_prior_failures` and `recovered_prior_strikes` counts when clearing prior `account_ip` failures.
- `auth.login.failed_invalid_credentials` (`outcome="failure"`): Unrestricted invalid credential (`reason` in `{"unknown_account", "invalid_password", "ineligible_account"}`, preserving WP-1's event taxonomy).
- `auth.login.failed_inactive_account` (`outcome="denied"`): Unrestricted login attempt on deactivated user (retains `organisation_id = user.organisation_id` and `credential_verified` boolean for tenant admin visibility while returning uniform `401` externally).
- `auth.login.lockout_triggered` (`outcome="denied"`): Recorded once each time a bucket transitions into `restricted_until > now` (`triggered_scopes`, `max_strike_level`, `max_restriction_seconds`, `auth_failure_reason`).
- `auth.login.rate_limited` (`outcome="denied"`): **Write-amplification bounded** via `last_blocked_audit_at` + `blocked_count` on the restricting bucket — emitted on the first blocked attempt after restriction onset and at most once per `TMU_CAT_LOGIN_BLOCKED_AUDIT_INTERVAL_SECONDS` (`60s` default) thereafter, summarizing `restricted_scopes` and `total_blocked_in_restriction`. Phase 1 caller-scoped fast rejections (`WP2-F05`) record `organisation_id = NULL` and `user_id = NULL` (`fast_rejected = True`, correlated via `email_hmac`/`ip_hmac`) so fast rejection never queries `users` or leaks across tenant `/api/v1/admin/security-audit` views; Phase 3 cross-IP `account`-only restrictions retain `organisation_id = user.organisation_id` when the account exists. A 50,000-request 15-minute flood against one bucket writes `<= 17` audit rows instead of 50,000.
- `auth.login.infrastructure_error` (`outcome="failure"`): Best-effort diagnostic event when database operations fail during precheck or settlement before failing closed with HTTP `503`.
- Audit failure safety: On denied/failed paths, audit insertion runs inside a nested savepoint so an audit failure never rolls back rate-limit increments or `restricted_until` lockouts and still returns `401`; on the success path, an audit failure rolls back `UserSession` creation and returns `503`.

---

## 11. Retention & Cleanup Behavior

- Every `login_rate_limit_buckets` row carries `expires_at = max(now + login_rate_limit_retention_seconds, restricted_until + 60s)` (default retention `86,400s` / 24h, `>= login_escalation_window_seconds`).
- **Bounded opportunistic cleanup:** At most once per `TMU_CAT_LOGIN_RATE_LIMIT_CLEANUP_INTERVAL_SECONDS` (`60s`), login settlement deletes up to `TMU_CAT_LOGIN_RATE_LIMIT_CLEANUP_BATCH_SIZE` (`200`) expired rows (`WHERE id IN (SELECT id FROM login_rate_limit_buckets WHERE expires_at <= :now ORDER BY expires_at ASC LIMIT :batch)`), leveraging `ix_login_rl_buckets_expires_at` in O(log N) without table-wide locks.
- **Explicit maintenance helper:** `purge_expired_login_rate_limit_buckets(session, settings, now=...)` is exposed for deterministic testing, scheduled cron/worker jobs, and operational runbooks.

---

## 12. Key Rotation Behavior

- Rotating `TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET` switches rate-limit bucket subkeys cleanly **without** invalidating active `user_sessions` (`TMU_CAT_SESSION_SECRET`) and **without** breaking historical `email_hmac`/`ip_hmac` correlation in `auth_security_events` (`TMU_CAT_SECURITY_AUDIT_HMAC_SECRET`).
- Pre-rotation rows in `login_rate_limit_buckets` become inert and are automatically purged once their bounded `expires_at` (`<= 24h`) elapses; the sole transient effect at rotation time is a one-time reset of in-window failure counters.

---

## 13. Operational Configuration & Safe Defaults

All WP-2 settings use `TMU_CAT_*` environment variables and are eagerly validated on `Settings` instantiation and application startup (`Settings._validate_login_abuse_settings` + `validate_deployment_security()`):

- `TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET=""` (when set: must be `>= 32` chars, non-placeholder, non-default; recommended dedicated 64-hex secret in `staging`/`production`).
- `TMU_CAT_LOGIN_ACCOUNT_IP_MAX_ATTEMPTS=5`, `TMU_CAT_LOGIN_ACCOUNT_IP_ELEVATED_MAX_ATTEMPTS=2`, `TMU_CAT_LOGIN_ACCOUNT_IP_WINDOW_SECONDS=900`, `TMU_CAT_LOGIN_ACCOUNT_IP_LOCKOUT_BASE_SECONDS=60`, `TMU_CAT_LOGIN_ACCOUNT_IP_LOCKOUT_MAX_SECONDS=900`.
- `TMU_CAT_LOGIN_IP_MAX_ATTEMPTS=20`, `TMU_CAT_LOGIN_IP_WINDOW_SECONDS=900`, `TMU_CAT_LOGIN_IP_LOCKOUT_BASE_SECONDS=60`, `TMU_CAT_LOGIN_IP_LOCKOUT_MAX_SECONDS=900`.
- `TMU_CAT_LOGIN_ACCOUNT_ELEVATED_THRESHOLD=10`, `TMU_CAT_LOGIN_ACCOUNT_MAX_ATTEMPTS=25`, `TMU_CAT_LOGIN_ACCOUNT_WINDOW_SECONDS=300`, `TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_BASE_SECONDS=30` (`[1, 120]`), `TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_MAX_SECONDS=120` (`[1, 120]`, hard-capped at `MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS = 120` per `WP2-F06`; `account_ip` and `ip` lockout durations remain configurable in `[1, 86400]`).
- `TMU_CAT_LOGIN_ESCALATION_WINDOW_SECONDS=3600`, `TMU_CAT_LOGIN_RATE_LIMIT_RETENTION_SECONDS=86400`, `TMU_CAT_LOGIN_RATE_LIMIT_CLEANUP_INTERVAL_SECONDS=60`, `TMU_CAT_LOGIN_RATE_LIMIT_CLEANUP_BATCH_SIZE=200`, `TMU_CAT_LOGIN_BLOCKED_AUDIT_INTERVAL_SECONDS=60`, `TMU_CAT_LOGIN_IN_FLIGHT_TTL_SECONDS=30`.

Invalid values (`<= 0`, inverted `base > max`, `elevated > standard`, `escalation < window`, `retention < escalation`, or weak/placeholder HMAC secrets) raise `ValueError` immediately at startup.

---

## 14. Residual Risks & Explicitly Deferred Scope

1. **Residual `scrypt` CPU & availability trade-offs (`WP2-F01`):**
   - Caller-scoped (`ip` and `account_ip`) restrictions eliminate `scrypt` CPU work for all subsequent blocked flood requests from that source IP (`0` `scrypt` calls after `5` attempts on `(email, ip)` — `2` when elevated — or `20` spray attempts on `ip`, including concurrent overflow bursts).
   - However, **initial pre-threshold requests** from previously unseen source IPs (`<= 5` per `(email, ip)`, `<= 20` per `ip`) and **first `<= 2` probes per fresh clean IP against an `account`-only restricted email** intentionally execute `scrypt` (`~20–36 ms` CPU) to preserve timing equalization against third-party account/restriction enumeration. A large botnet rotating tens of thousands of fresh IPs at 1–2 requests per IP can therefore still saturate worker CPU without edge protection; volumetric L3/L4/L7 DDoS mitigation remains the responsibility of upstream edge/WAF rate controls (Cloudflare / ingress) outside WP-2 scope.
2. **Sub-millisecond DB lookup variance:** `SELECT ... FROM users WHERE lower(email) = :e` has slight cache/row-fetch variance compared to `0` rows, though dominated by `~20–36 ms` `scrypt` work and network variance.
3. **Explicitly deferred work packages (untouched in WP-2):**
   - **WP-3:** Password policy complexity/breach rules, forced password rotation, and admin/self-service password reset tokens.
   - **WP-4:** Multi-factor authentication (TOTP + recovery codes encrypted with `cryptography` `AESGCM`/`Fernet`).
   - **WP1-F06 / SIEM:** External immutable log shipping and `auth_security_events` archival jobs.
   - **P0-A follow-ups (`N-01`, `N-02`):** Out of scope per governance constraints.
