# VeritasCAT P0-B WP-3 — Enterprise Password Policy, Password Change & Secure Password Reset Architecture

## 1. Scope & Threats Addressed

P0-B Work Package 3 (WP-3) establishes centralized enterprise password governance, atomic authenticated password rotation, and enumeration-safe single-use self-service password recovery while preserving P0-A RBAC & tenant isolation, WP-1 revocable session lifecycle & security audit guarantees, and WP-2 bounded `scrypt` verification & login abuse protection:

1. **Weak, breached, or predictable password selection across disparate endpoints:** Prevented by a single authoritative `password_policy_service` wired across every password-writing path (`POST /api/v1/auth/password/change`, `PATCH /api/v1/auth/profile`, `POST /api/v1/admin/users`, `PATCH /api/v1/admin/users/{user_id}`, `POST /api/v1/auth/password-reset/confirm`, and `Settings` / `seed_default_identities` bootstrap validation).
2. **Stolen-session persistence after credential compromise (`WP3-F02`):** Prevented by atomically revoking **all** active sessions of the user — including the session performing `POST /api/v1/auth/password/change` **and** `PATCH /api/v1/auth/profile` (`new_password`), as well as all sessions upon `POST /api/v1/auth/password-reset/confirm` and admin password resets — inside the same database transaction that updates `users.password_hash`.
3. **Unauthenticated account enumeration & SMTP timing side channels (`WP3-F01`):** Prevented by uniform HTTP status codes/messages, equivalent upfront CSPRNG/HMAC/AES-GCM cryptographic work and bounded indexed SQL probes across active, inactive, unknown, and email-throttled accounts, and a **durable asynchronous database outbox (`password_reset_delivery_outbox`)** so `POST /api/v1/auth/password-reset/request` never waits for SMTP or external transport I/O.
4. **Reset token database disclosure, replay, cross-tenant confusion, concurrent double-redemption & PostgreSQL lock-order deadlocks (`WP3-F03`):** Prevented by 256-bit `secrets.token_urlsafe(32)` CSPRNG tokens (`tmucat_pwr_...`), domain-separated `HMAC-SHA256` digest-only persistence in `password_reset_tokens`, AES-256-GCM + AAD envelope encryption in `password_reset_delivery_outbox` with SQL-enforced post-delivery scrubbing (`NULL`), a single **canonical PostgreSQL row-lock order (`User -> UserSession -> PasswordResetToken -> PasswordResetDeliveryOutbox`)**, and conditional SQL `UPDATE ... WHERE consumed_at IS NULL AND revoked_at IS NULL AND expires_at > :now` (`rowcount == 1`).
5. **Email-bombing & token-superseding denial of service (DoS):** Prevented by database-backed pseudonymous HMAC rate limiting (`password_reset_rate_limit_buckets`) where per-`(email, IP)` and per-`IP` floods return `429 RATE_LIMIT_EXCEEDED` identically for known and unknown emails, while cross-IP floods exceeding `password_reset_max_requests_per_email` return the uniform `200` response while suppressing token superseding and outbox enqueueing.
6. **Valid reset token loss upon password-policy typo:** Prevented by validating both global and account-contextual password-policy rules before consuming `password_reset_tokens`, leaving a valid token unconsumed when `new_password` fails policy validation.
7. **Raw credential, token, or reset-URL leakage in logs, audit events, or validation errors:** Prevented by `StrictStr` request contracts, FastAPI `RequestValidationError` redaction (`[REDACTED]`), `SafeLocalDev` / `Disabled` / TLS `SMTP` delivery adapters, and extended WP-1 `security_audit_service` scrubbers.

---

## 2. Centralized Password Policy Rules & Rationale

Implemented in `backend/app/services/password_policy_service.py` (`validate_password_policy` / `ensure_password_policy`) and `backend/app/security/common_passwords.py`:

- **Length & Resource Bounds (NIST SP 800-63B / ASVS v4.0 §2.1 aligned):**
  - Minimum length: **`15` Unicode scalar code points** (`PASSWORD_MIN_LENGTH = 15`).
  - Maximum length: **`256` Unicode scalar code points** (`PASSWORD_MAX_LENGTH = 256`) and **`1024` UTF-8 bytes** (`PASSWORD_MAX_UTF8_BYTES = 1024`), checked in `O(1)` before UTF-8 encoding or `hashlib.scrypt` execution.
  - `LoginRequest.password` accepts `1..256` characters so pre-WP-3 shorter password hashes continue to authenticate without forced bulk reset.
- **Unicode, Passphrase & Non-Mutation Guarantees:**
  - Accepts spaces, multi-word passphrases, non-Latin scripts (including Dari/Pashto ZWNJ `U+200C`, CJK, Cyrillic, accented Latin), symbols, and ZWJ `U+200D` emoji.
  - Enforces **zero character-class composition rules** and **zero periodic password rotation**.
  - **Never silently trims, lowercases, or NFC/NFKC-normalizes** the password passed to `hash_password()` or `verify_password()`.
- **Malformed & Control-Character Rejection:**
  - Rejects non-`str` values, all-whitespace strings, lone UTF-16 surrogates, ASCII/C1 control characters (`Cc`), line/paragraph separators (`Zl`, `Zp`), and bidirectional spoofing overrides (`U+202A..U+202E`, `U+2066..U+2069`).
- **Privacy-Preserving Local Blocklist & Identifier Rejection:**
  - Curated in-repository `COMMON_BLOCKLIST_PASSWORDS` + `COMMON_WEAK_ROOTS`, sequence/keyboard-walk/repeat detection, and `AccountPasswordContext` rejection of email/local-part/`display_name`/`organisation` derivations — executed locally with **zero external network calls**.
- **Bootstrap Compatibility:**
  - Standalone development uses `DEFAULT_DEV_DEMO_PASSWORD = "TmuCatDevBootstrap!2026"` (23 chars), permitted **only** for non-hardened bootstrap (`seed_default_identities`) and blocked for interactive password changes and hardened (`staging` / `production`) startup (`Settings.validate_deployment_security()`).

### Password-Writing Path Inventory
| Path | Module / Endpoint | Policy Enforcement | Session / Token / Outbox Side Effects |
|---|---|---|---|
| Dedicated password change | `POST /api/v1/auth/password/change` | `change_authenticated_user_password` (`validate_password_policy` + non-reuse) | Revokes **all** user sessions (including current) + revokes pending reset tokens + cancels/wipes outbox |
| Legacy profile password change (`WP3-F02`) | `PATCH /api/v1/auth/profile` (`new_password`) | Delegated to `change_authenticated_user_password` (`validate_password_policy` + non-reuse) | Revokes **all** user sessions (**including current**) + revokes pending reset tokens + cancels/wipes outbox + returns `reauthentication_required: true` alongside `user` |
| Admin user creation | `POST /api/v1/admin/users` | `ensure_password_policy` | Hashes with canonical `hash_password()` |
| Admin password reset | `PATCH /api/v1/admin/users/{user_id}` (`reset_password`) | `ensure_password_policy` | Revokes **all** target user sessions + revokes pending reset tokens + cancels/wipes outbox |
| Self-service reset confirm | `POST /api/v1/auth/password-reset/confirm` | `validate_password_policy` (non-consuming on failure) | Consumes token + revokes **all** user sessions + revokes sibling tokens + cancels/wipes outbox |
| Bootstrap / demo seeding | `Settings.validate_deployment_security()` & `seed_default_identities()` | `validate_password_policy` | Rotates default hash on env change + revokes sessions & pending reset tokens/outbox |

---

## 3. Authenticated Password Change & Consolidated Profile Path (`WP3-F02`)

Both `POST /api/v1/auth/password/change` and `PATCH /api/v1/auth/profile` (when `new_password` is provided) execute through `change_authenticated_user_password()` in `backend/app/services/password_reset_service.py`:

1. **Live Session Gate:** Calls WP-1 `revalidate_live_actor(session, actor, settings)` and requires `auth_method == "session"` with a non-null `session_id`, then calls `session.rollback()` to release read-only `FOR SHARE` locks before acquiring exclusive `FOR UPDATE` locks.
2. **Verification & Policy:** Locks `User` (`FOR UPDATE`) and `UserSession` (`FOR UPDATE`), verifies `current_password` via bounded `verify_password()`, validates `new_password` against `AccountPasswordContext` (using the updated `display_name` when `PATCH /api/v1/auth/profile` modifies `display_name` in the same request), and rejects current-password reuse. Any failure leaves profile metadata, `password_hash`, and active sessions untouched.
3. **Atomic Conditional Update & All-Session Revocation:** Updates `password_hash` (and optional profile metadata fields) conditionally (`WHERE id = :uid AND organisation_id = :org_id AND is_active = TRUE AND password_hash = :prior_hash`, `rowcount == 1`), revokes **every** active `UserSession` (`exclude_session_id = None`), revokes all pending `PasswordResetToken`s, cancels and cryptographically wipes any pending `PasswordResetDeliveryOutbox` rows, records `auth.password.changed` (plus `user.profile_updated` for profile calls), and commits atomically.
4. **Profile Updates Without Password Change:** When `PATCH /api/v1/auth/profile` omits `new_password`, profile preferences update normally while preserving the current session (`reauthentication_required: false`, `session_revoked: false`).

---

## 4. Cryptographic Design, Domain Separation & Outbox Envelope Protection

- **Token Generation:** `f"tmucat_pwr_{secrets.token_urlsafe(32)}"` (256 bits of CSPRNG entropy; `tmucat_pwr_` prefix explicitly rejected by `resolve_actor()` so reset tokens can never authenticate API sessions).
- **Token Table Digest-Only Rule:** `password_reset_tokens` stores **only** 64-character hex `HMAC-SHA256` digests (`token_hmac`).
- **Outbox AEAD Protection (`WP3-F01`):** Temporary recoverable delivery material (`raw_token`, `recipient_email`, `recipient_display_name`) is never placed in `processing_jobs` or plaintext columns. Inside `password_reset_delivery_outbox`, it is encrypted using `cryptography.hazmat.primitives.ciphers.aead.AESGCM` (`AES-256-GCM`) with a fresh 96-bit (`12`-byte) CSPRNG nonce and injective length-framed Authenticated Associated Data (`AAD`):
  `veritascat:p0b-wp3:outbox-aad:v1|{len}:{outbox_id}|{len}:{token_id}|{len}:{organisation_id}|{len}:{user_id}`.
  Upon transitioning to **any** terminal state (`sent`, `failed`, `cancelled`, `expired`), `envelope_nonce` and `envelope_ciphertext` are set to `NULL` (enforced by SQL `CHECK` constraint `ck_pw_reset_outbox_envelope_lifecycle`).

| Purpose | Root Secret (Fallback Chain) | Domain Separation Label |
|---|---|---|
| Reset `token_hmac` (`password_reset_tokens`) | `PASSWORD_RESET_HMAC_SECRET` -> `SESSION_SECRET` | `veritascat:p0b-wp3:password-reset:token-hmac:v1` |
| Outbox `AES-256-GCM` 256-bit key (`WP3-F01`) | `PASSWORD_RESET_OUTBOX_SECRET` -> `PASSWORD_RESET_HMAC_SECRET` -> `SESSION_SECRET` | `veritascat:p0b-wp3:password-reset:outbox-aes256gcm-key:v1` |
| Reset RL `email` bucket key | `PASSWORD_RESET_HMAC_SECRET` -> `SESSION_SECRET` | `veritascat:p0b-wp3:password-reset:rl-email:v1` |
| Reset RL `ip` bucket key | `PASSWORD_RESET_HMAC_SECRET` -> `SESSION_SECRET` | `veritascat:p0b-wp3:password-reset:rl-ip:v1` |
| Reset RL `email_ip` bucket key | `PASSWORD_RESET_HMAC_SECRET` -> `SESSION_SECRET` | `veritascat:p0b-wp3:password-reset:rl-email-ip:v1` |
| Reset RL `confirm_ip` bucket key | `PASSWORD_RESET_HMAC_SECRET` -> `SESSION_SECRET` | `veritascat:p0b-wp3:password-reset:rl-confirm-ip:v1` |
| Reset token `requested_ip_hmac` / `consumed_ip_hmac` | `PASSWORD_RESET_HMAC_SECRET` -> `SESSION_SECRET` | `veritascat:p0b-wp3:password-reset:ip-correlation:v1` |

---

## 5. Canonical PostgreSQL Row-Lock Ordering (`WP3-F03` & `WP3-F04`)

To prevent multi-table and intra-table lock-order deadlocks under concurrent reset confirmations, reset requests, password changes, profile updates, admin updates/deactivations, bootstrap rotations, outbox worker claims/finalizations, and retention cleanup, **every WP-3 operation acquires PostgreSQL row locks in one strict global table and intra-table key hierarchy**:

1. **`password_reset_rate_limit_buckets`** (`SELECT ... FOR UPDATE` ordered `(scope ASC, bucket_key ASC)`, acquired only prior to `User` or inside an isolated transaction).
2. **`users`** (`SELECT ... FROM users ... ORDER BY id ASC FOR UPDATE`).
3. **`user_sessions`** (`SELECT ... FROM user_sessions ... ORDER BY id ASC FOR UPDATE` -> `UPDATE user_sessions ...`).
4. **`password_reset_tokens`** (`SELECT ... FROM password_reset_tokens ... ORDER BY id ASC FOR UPDATE` -> `INSERT` / `UPDATE` / `DELETE`).
5. **`password_reset_delivery_outbox`** (`SELECT ... FROM password_reset_delivery_outbox ... ORDER BY id ASC FOR UPDATE` -> `INSERT` / `UPDATE` / `DELETE`).

### How Every Operation Obeys the Canonical Hierarchy
- **`confirm_password_reset`:** Executes its per-IP `confirm_ip` bucket check (`#1`) in an isolated transaction (`COMMIT`), then performs an initial **non-locking** `SELECT id, user_id, organisation_id FROM password_reset_tokens WHERE token_hmac = :hmac` solely to identify the account, acquires `User` (`#2`) -> `UserSession` (`#3`, `id ASC FOR UPDATE`) -> `PasswordResetToken` (`#4`, `id ASC FOR UPDATE`), revalidates ownership, `organisation_id`, `consumed_at`, `revoked_at`, `expires_at`, `user.is_active`, and password policy under lock, updates `User` (`#2`) + `UserSession`s (`#3`) + `PasswordResetToken`s (`#4`), and finally locks/cancels `PasswordResetDeliveryOutbox` (`#5`, `id ASC FOR UPDATE`).
- **`request_password_reset`:** Locks `PasswordResetRateLimitBucket` (`#1`) -> `User` (`#2`) -> open `PasswordResetToken`s (`#4`, `id ASC`, flushing superseding updates and `new_tok` first) -> `PasswordResetDeliveryOutbox` (`#5`, `id ASC`, cancelling superseded outbox rows and inserting `outbox_row`). It **never** executes cross-account retention cleanup inline inside the HTTP request transaction (`WP3-F04`).
- **`change_authenticated_user_password`, `PATCH /api/v1/auth/profile`, `PATCH /api/v1/admin/users/{user_id}`, `POST /api/v1/admin/users/{user_id}/revoke-sessions`, and `seed_default_identities`:** Release any `revalidate_live_actor` `FOR SHARE` read lock via `session.rollback()` before locking `User` (`#2`) -> `UserSession` (`#3`, `id ASC`) -> `PasswordResetToken` (`#4`, `id ASC`) -> `PasswordResetDeliveryOutbox` (`#5`, `id ASC`).
- **`purge_expired_password_reset_records` & `run_password_reset_maintenance_cleanup` (`WP3-F04`):** Runs outside HTTP reset requests (via `PasswordResetOutboxWorker` / CLI). Purges expired `PasswordResetRateLimitBucket` rows **first** (`#1`, `(scope ASC, bucket_key ASC)` `FOR UPDATE`, isolated in its own transaction in `run_password_reset_maintenance_cleanup`), performs bounded **non-locking** discovery of affected accounts, and cleans each account in a short transaction acquiring `User` (`#2`, `SKIP LOCKED` in background sweeps so a locked account never stalls cleanup of other accounts) -> `PasswordResetToken` (`#4`, `id ASC`) -> `PasswordResetDeliveryOutbox` (`#5`, `id ASC`), deleting already-locked terminal child outbox rows before parent tokens.

---

## 6. Durable Outbox Lifecycle, Worker Deployment & Operational Recovery (`WP3-F01`, `WP3-F04` & `WP3-F05`)

### Outbox State Machine (`password_reset_delivery_outbox`)
- **`pending`:** Created atomically alongside `PasswordResetToken` in `request_password_reset()`. Holds non-null `envelope_nonce` + `envelope_ciphertext`. HTTP `200` returns immediately after `COMMIT` and a non-blocking `worker.notify()` (`threading.Event.set()`).
- **`processing`:** Claimed by `process_password_reset_outbox_batch()` under canonical locks (`User -> Token -> Outbox`) after verifying the user is active, the token is unconsumed/unrevoked/unexpired, the adapter is available, and the AES-256-GCM + AAD envelope decrypts and matches `token.token_hmac`. Records `lease_owner` and `lease_expires_at = now + lease_seconds`, then commits so **zero DB locks are held during SMTP I/O**.
- **`sent` (terminal):** Transport succeeded; `sent_at` and `provider_message_id` recorded; `envelope_nonce` and `envelope_ciphertext` wiped to `NULL`.
- **`pending` (retry):** Transient `PasswordResetDeliveryError` when `attempt_count < max_attempts` and `now + backoff < token.expires_at`; schedules exponential backoff (`retry_base_seconds * 2^(attempt-1)`).
- **`failed` (terminal):** Max attempts exhausted, adapter unavailable, or envelope integrity failure; **atomically revokes `PasswordResetToken` (`revoked_reason = 'delivery_failed'`)**, wipes `envelope_nonce` / `envelope_ciphertext` to `NULL`, and emits `auth.password_reset.delivery_failed` so an undelivered token is never usable.
- **`cancelled` / `expired` (terminal):** Set automatically when a token is superseded, consumed, revoked (password change / admin reset / deactivation), or past `expires_at`; wipes `envelope_nonce` / `envelope_ciphertext` to `NULL` without sending email.

### Worker Deployment Topologies, Failure Transparency (`WP3-F05`), At-Least-Once Crash Semantics & Operational Recovery
1. **Single-Service / Multi-Replica Web Deployment (Default `TMU_CAT_PASSWORD_RESET_OUTBOX_WORKER_ENABLED=true`):** FastAPI `lifespan` starts `PasswordResetOutboxWorker` on boot (immediately draining any durable `pending` rows surviving a restart and running periodic throttled `run_password_reset_maintenance_cleanup`) and stops cleanly on shutdown. Multiple replicas safely poll the same PostgreSQL database because `FOR UPDATE` claim checks + bounded `lease_expires_at` prevent duplicate sends while a worker lease is active.
2. **Dedicated Worker Process / Cron Topology:** Set `TMU_CAT_PASSWORD_RESET_OUTBOX_WORKER_ENABLED=false` on HTTP pods and run `python -m app.services.password_reset_outbox` (continuous daemon) or `python -m app.services.password_reset_outbox --once` (scheduled outbox drain + forced retention cleanup job).
3. **Transparent, Sanitized Maintenance Failure Handling (`WP3-F05`):**
   - `run_password_reset_maintenance_cleanup()` returns a structured `PasswordResetMaintenanceCleanupResult` (`status` in `{"succeeded", "failed", "throttled"}`, `ok`, `executed`, `bucket_cleanup_succeeded`, `discovery_succeeded`, `discovered_accounts`, `cleaned_accounts`, `failed_accounts`, `failure_count`, `deadlock_count`, and `failures`).
   - Database failures in any stage (`rate_limit_bucket_cleanup`, `candidate_discovery`, or per-account `account_cleanup`) roll back that transaction cleanly, never mark the cleanup throttle interval as completed, isolate per-account failures so healthy accounts are still cleaned, and surface structured sanitized error records (`stage`, `error_class`, `orig_error_class`, validated 5-character `sqlstate` including PostgreSQL `40P01` `DeadlockDetected`, and `is_deadlock`) with **zero** deadlock retry masks and **zero** leakage of SQL statements, bound SQL parameters, raw tokens, encrypted envelopes, email addresses, passwords, or database credentials.
   - `PasswordResetOutboxWorker` distinguishes zero-work passes (`status=succeeded, discovery_succeeded=true, discovered_accounts=0`) from failed passes (`status=failed`), logs sanitized `ERROR` entries (`password_reset.worker_maintenance_failed`), exposes counters via `get_operational_status()`, and remains available for subsequent passes.
   - `python -m app.services.password_reset_outbox --once` exits `0` **only** when both outbox processing and retention cleanup succeed; any database or maintenance failure writes a sanitized `ERROR: password_reset.cli_once_failed ...` diagnostic to `stderr` and exits nonzero (`1`).
4. **Crash & Outage Recovery Procedure (At-Least-Once Delivery / Single-Use Redemption):**
   - **Worker crash mid-SMTP or post-SMTP before Phase C settlement:** Because external SMTP does not support distributed two-phase commit (`2PC`) with PostgreSQL, transport delivery is **at-least-once across hard process crashes (`SIGKILL` / power loss)**: if a worker crashes after transmitting over SMTP in Phase B but before committing `status = 'sent'` in Phase C, once `lease_expires_at` (default `60s`) elapses, the next worker pass reclaims the `processing` row and may re-deliver the same reset link (unless the user already redeemed the link, changed their password, or the token expired in the interim — in which case Phase A cancels/expires and scrubs the envelope without sending). Even if duplicate emails arrive after a crash, `PasswordResetToken` consumption remains strictly **at-most-once (`consumed_at IS NULL` conditional `UPDATE`)**.
   - **Prolonged SMTP outage:** Outbox rows exhaust `max_attempts` (default `3`), mark `status = 'failed'`, scrub `envelope_* = NULL`, and revoke their tokens (`delivery_failed`). After SMTP connectivity is restored, affected users simply submit a fresh reset request; operators can monitor `auth.password_reset.delivery_failed` in `auth_security_events`.

---

## 7. Database Schema (`0011_p0b_wp3_password_reset`) & Configuration Reference

Migration `0011_p0b_wp3_password_reset` additively creates `password_reset_tokens`, `password_reset_rate_limit_buckets`, and `password_reset_delivery_outbox` (`35` total application tables) with full `0001 -> 0011 -> base -> 0011` reversibility.

| Environment Variable | Default | Description |
|---|---|---|
| `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` | `""` (`SESSION_SECRET`) | Optional dedicated `>= 32`-char secret for WP-3 HMAC domains |
| `TMU_CAT_PASSWORD_RESET_OUTBOX_SECRET` | `""` (`HMAC_SECRET`/`SESSION_SECRET`) | Optional dedicated `>= 32`-char secret for AES-256-GCM outbox key |
| `TMU_CAT_PASSWORD_RESET_TOKEN_TTL_SECONDS` | `1800` (30m) | Single-use reset token TTL (`60..7200`) |
| `TMU_CAT_PASSWORD_RESET_MAX_ACTIVE_TOKENS_PER_USER` | `1` | Active tokens retained per user (`1..5`); older tokens marked `superseded` |
| `TMU_CAT_PASSWORD_RESET_OUTBOX_WORKER_ENABLED` | `true` | Run managed durable outbox background worker in FastAPI `lifespan` |
| `TMU_CAT_PASSWORD_RESET_OUTBOX_POLL_INTERVAL_SECONDS` | `1.0` | Worker wake/poll interval (`0.05..300.0`) |
| `TMU_CAT_PASSWORD_RESET_OUTBOX_BATCH_SIZE` | `20` | Max due outbox rows claimed per pass (`1..500`) |
| `TMU_CAT_PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS` | `3` | Max delivery attempts before terminal failure & token revocation (`1..10`) |
| `TMU_CAT_PASSWORD_RESET_OUTBOX_RETRY_BASE_SECONDS` | `5` | Base exponential backoff seconds (`1..3600`) |
| `TMU_CAT_PASSWORD_RESET_OUTBOX_LEASE_SECONDS` | `60` | Worker processing lease TTL before crash reclamation (`5..3600`) |
| `TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND` | `"auto"` | `"auto"`, `"disabled"`, `"dev_safe_log"`, `"memory_test"`, or `"smtp"` |
| `TMU_CAT_PASSWORD_RESET_URL_TEMPLATE` | `"http://localhost:5173/reset-password?token={token}"` | Must use `https://` and include `{token}` when `smtp` is enabled in hardened envs |

---

## 8. Security Audit Events & Explicit WP-4 Boundary

WP-3 emits sanitized events exclusively to `auth_security_events` (never `/api/v1/activity`):
`auth.password.changed`, `auth.password.change_failed`, `auth.password.admin_reset`, `auth.password.bootstrap_rotated`, `auth.password_reset.requested`, `auth.password_reset.rate_limited`, `auth.password_reset.delivery_unavailable`, `auth.password_reset.delivery_failed`, `auth.password_reset.completed`, `auth.password_reset.confirm_failed`, `auth.password_reset.confirm_policy_rejected`, and `auth.password_reset.confirm_rate_limited`.

**Deferred to P0-B WP-4 (MFA / TOTP):** Multi-factor enrollment, TOTP challenges, encrypted TOTP secret storage, and recovery codes remain scoped to WP-4. Because both password change paths (`POST /api/v1/auth/password/change` and `PATCH /api/v1/auth/profile`) and `POST /api/v1/auth/password-reset/confirm` revoke all active sessions and require fresh authentication via `POST /api/v1/auth/login`, WP-4 MFA login challenges will automatically gate post-reset and post-change sign-ins.
