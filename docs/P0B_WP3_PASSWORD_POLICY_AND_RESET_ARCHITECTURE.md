# VeritasCAT P0-B WP-3 — Enterprise Password Policy, Password Change & Secure Password Reset Architecture

## 1. Scope & Threats Addressed

P0-B Work Package 3 (WP-3) establishes centralized enterprise password governance, atomic authenticated password rotation, and enumeration-safe single-use self-service password recovery while preserving P0-A RBAC & tenant isolation, WP-1 revocable session lifecycle & security audit guarantees, and WP-2 bounded `scrypt` verification & login abuse protection:

1. **Weak, breached, or predictable password selection across disparate endpoints:** Prevented by a single authoritative `password_policy_service` wired across every password-writing path (`POST /api/v1/auth/password/change`, `PATCH /api/v1/auth/profile`, `POST /api/v1/admin/users`, `PATCH /api/v1/admin/users/{user_id}`, `POST /api/v1/auth/password-reset/confirm`, and `Settings` / `seed_default_identities` bootstrap validation).
2. **Stolen-session persistence after credential compromise:** Prevented by atomically revoking **all** active sessions of the user — including the session performing `POST /api/v1/auth/password/change` and all sessions upon `POST /api/v1/auth/password-reset/confirm` — inside the same database transaction that updates `users.password_hash`.
3. **Unauthenticated account enumeration & inactive-account probing:** Prevented by uniform HTTP status codes, identical response schemas/messages, and equivalent CSPRNG/HMAC execution paths across existing active, deactivated/ineligible, unknown, and globally email-throttled accounts.
4. **Reset token database disclosure, replay, cross-tenant confusion, and concurrent double-redemption:** Prevented by 256-bit `secrets.token_urlsafe(32)` CSPRNG tokens (`tmucat_pwr_...`), domain-separated `HMAC-SHA256` digest-only persistence (`password_reset_tokens.token_hmac`), explicit `(organisation_id, user_id)` foreign-key binding, PostgreSQL `SELECT ... FOR UPDATE` / SQLite `BEGIN IMMEDIATE` row locking, and conditional SQL `UPDATE ... WHERE consumed_at IS NULL AND revoked_at IS NULL AND expires_at > :now` (`rowcount == 1`).
5. **Email-bombing & token-superseding denial of service (DoS):** Prevented by database-backed pseudonymous HMAC rate limiting (`password_reset_rate_limit_buckets`) where per-`(email, IP)` and per-`IP` floods return `429 RATE_LIMIT_EXCEEDED` identically for known and unknown emails, while cross-IP floods exceeding `password_reset_max_requests_per_email` suppress additional email dispatches and preserve the victim's existing valid reset token without revealing recent reset activity.
6. **Valid reset token loss upon password-policy typo:** Prevented by validating both global and account-contextual password-policy rules before consuming `password_reset_tokens`, leaving a valid token unconsumed when `new_password` fails policy validation.
7. **Raw credential, token, or reset-URL leakage in logs, audit events, or validation errors:** Prevented by `StrictStr` request contracts, a FastAPI `RequestValidationError` redaction handler (`[REDACTED]`), `SafeLocalDev` / `Disabled` / TLS `SMTP` delivery adapters, and extended WP-1 `security_audit_service` token/URL scrubbers.

---

## 2. Centralized Password Policy Rules & Rationale

Implemented in `backend/app/services/password_policy_service.py` (`validate_password_policy` / `ensure_password_policy`) and `backend/app/security/common_passwords.py`:

- **Length & Resource Bounds (NIST SP 800-63B / ASVS v4.0 §2.1 aligned):**
  - Minimum length: **`15` Unicode scalar code points** (`PASSWORD_MIN_LENGTH = 15`).
  - Maximum length: **`256` Unicode scalar code points** (`PASSWORD_MAX_LENGTH = 256`) and **`1024` UTF-8 bytes** (`PASSWORD_MAX_UTF8_BYTES = 1024`), checked in `O(1)` before UTF-8 encoding or `hashlib.scrypt` execution. Coarse Pydantic ceiling (`max_length = 4096`) blocks multi-megabyte JSON bodies at parse time while keeping `15..256` policy diagnostics uniform.
  - `LoginRequest.password` accepts `1..256` characters so existing pre-WP-3 shorter passwords continue to authenticate without forced bulk reset while 256-character WP-3 passwords authenticate seamlessly.
- **Unicode, Passphrase & Non-Mutation Guarantees:**
  - Accepts internal and outer spaces, multi-word passphrases, non-Latin scripts (including Dari/Pashto with ZWNJ `U+200C`, CJK, Cyrillic, accented Latin), symbols, and emoji (including ZWJ `U+200D`).
  - Enforces **zero arbitrary character-class composition rules** and **zero periodic password rotation**.
  - **Never silently trims, lowercases, or NFC/NFKC-normalizes** the password passed to `hash_password()` or `verify_password()`. Transient casefolded / NFKC projections exist strictly in memory during blocklist and identifier checks and are discarded immediately.
- **Malformed & Control-Character Rejection:**
  - Rejects non-`str` values, all-whitespace strings, lone UTF-16 surrogates (`U+D800..U+DFFF`), ASCII/C1 control characters (`Cc`: `\x00`, `\r`, `\n`, `\t`, `\x7f`, `\x80..\x9f`), line/paragraph separators (`Zl`, `Zp`), and bidirectional text-spoofing overrides (`U+202A..U+202E`, `U+2066..U+2069`).
- **Privacy-Preserving Local Blocklist & Identifier Rejection:**
  - Curated in-repository `COMMON_BLOCKLIST_PASSWORDS` + `COMMON_WEAK_ROOTS` (leet-aware root extraction stripping outer digit/symbol padding), monotonic ASCII/digit sequence detection, keyboard-walk detection, and 1–6 char tiled-repeat detection — executed locally with **zero external network calls**.
  - `AccountPasswordContext` rejects passwords containing the normalized account email or trivially derived from the email local-part, `display_name`, `organisation.slug`, or `organisation.name`.
- **Bootstrap & Existing-Account Compatibility:**
  - Pre-existing valid `scrypt` password hashes shorter than 15 characters remain valid for `POST /api/v1/auth/login` and are never bulk-invalidated during migration.
  - Standalone development uses `DEFAULT_DEV_DEMO_PASSWORD = "TmuCatDevBootstrap!2026"` (23 chars), permitted **only** for non-hardened bootstrap (`seed_default_identities`) and blocked for interactive password changes and hardened (`staging` / `production`) startup (`Settings.validate_deployment_security()`). Legacy `"TmuCat!2026"` is also rotated automatically when upgrading a standalone DB into a configured staging/production environment.

### Password-Writing Path Inventory
| Path | Module / Endpoint | Policy Enforcement | Session / Token Side Effects |
|---|---|---|---|
| Self-service password change | `POST /api/v1/auth/password/change` | `validate_password_policy` + non-reuse | Revokes **all** user sessions (including current) + revokes pending reset tokens |
| Profile password update | `PATCH /api/v1/auth/profile` (`new_password`) | `validate_password_policy` + non-reuse | Preserves WP-1 current session, revokes other sessions + revokes pending reset tokens |
| Admin user creation | `POST /api/v1/admin/users` | `ensure_password_policy` | Hashes with canonical `hash_password()` |
| Admin password reset | `PATCH /api/v1/admin/users/{user_id}` (`reset_password`) | `ensure_password_policy` | Revokes **all** target user sessions + revokes pending reset tokens |
| Self-service reset confirm | `POST /api/v1/auth/password-reset/confirm` | `validate_password_policy` (non-consuming on failure) | Consumes token + revokes **all** user sessions + revokes sibling reset tokens |
| Bootstrap / demo seeding | `Settings.validate_deployment_security()` & `seed_default_identities()` | `validate_password_policy` | Rotates default hash on env change + revokes sessions & pending reset tokens |

---

## 3. Authenticated Password Change Lifecycle (`POST /api/v1/auth/password/change`)

1. **Live Session Gate:** Calls WP-1 `revalidate_live_actor(session, actor, settings)` and requires `auth_method == "session"` with a non-null `session_id` (rejecting dev `X-TMU-Actor-Id` headers even in standalone mode).
2. **Deadlock-Free Exclusive Locking:** Releases the read-only `FOR SHARE` snapshot from `revalidate_live_actor` (`session.rollback()`) before entering the write transaction (`ensure_sqlite_immediate_write_tx` on SQLite; `SELECT ... FROM users ... FOR UPDATE` + `SELECT ... FROM user_sessions ... FOR UPDATE` on PostgreSQL 16), eliminating `FOR SHARE -> FOR UPDATE` lock-upgrade deadlocks under concurrent bursts.
3. **Verification & Policy Checks:** Verifies `current_password` via WP-2 bounded `verify_password()`, validates `new_password` via `validate_password_policy()`, and rejects current-password reuse (`policy_rule = "password_reuse"`).
4. **Atomic Conditional Commit:** Executes `UPDATE users SET password_hash = :new_hash WHERE id = :uid AND organisation_id = :org_id AND is_active = TRUE AND password_hash = :prior_hash` (`rowcount == 1`), revokes **all** active `user_sessions` (`exclude_session_id = None`, `reason = "password_changed"`), revokes all pending `password_reset_tokens` (`reason = "password_changed"`), records `auth.password.changed` in `auth_security_events`, and commits in a single transaction, returning `{"status": "password_changed", "reauthentication_required": true, "session_revoked": true, "revoked_sessions_count": N, ...}`.

---

## 4. Password Reset Token Cryptographic Design & Domain Separation

- **Token Generation:** `f"tmucat_pwr_{secrets.token_urlsafe(32)}"` (256 bits of CSPRNG entropy; distinct `tmucat_pwr_` prefix explicitly rejected by `resolve_actor()` so reset tokens can never authenticate API sessions).
- **PRF Domain Separation:** Derived 256-bit `HMAC-SHA256` subkeys from `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` (when set, validated `>= 32` random non-placeholder chars) or `TMU_CAT_SESSION_SECRET`:

| Purpose | Root Secret (Fallback) | Domain Separation Label |
|---|---|---|
| Reset `token_hmac` (`password_reset_tokens`) | `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp3:password-reset:token-hmac:v1` |
| Reset RL `email` bucket key | `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp3:password-reset:rl-email:v1` |
| Reset RL `ip` bucket key | `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp3:password-reset:rl-ip:v1` |
| Reset RL `email_ip` bucket key | `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp3:password-reset:rl-email-ip:v1` |
| Reset RL `confirm_ip` bucket key | `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp3:password-reset:rl-confirm-ip:v1` |
| Reset token `requested_ip_hmac` / `consumed_ip_hmac` | `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` (`SESSION_SECRET`) | `veritascat:p0b-wp3:password-reset:ip-correlation:v1` |

*(Per standing P0-B architectural constraints, one-way `HMAC-SHA256` is used strictly for token digests and pseudonymous correlation/rate-limit keys; future WP-4 MFA/TOTP reversible secret storage must use a vetted authenticated-encryption construction such as `cryptography` `AESGCM` or `Fernet`, never homemade HMAC ciphers.)*

---

## 5. Database Schema & Additive Migration `0011_p0b_wp3_password_reset`

Revises `0010_p0b_wp2_login_abuse_protection` without modifying `0001..0010`, `users`, `user_sessions`, `auth_security_events`, or WP-2 `login_rate_limit_buckets`:

1. **`password_reset_tokens`:**
   - Columns: `id` (PK), `organisation_id` (`FK -> organisations.id ON DELETE CASCADE`), `user_id` (`FK -> users.id ON DELETE CASCADE`), `token_hmac` (`UNIQUE`, `String(64)`), `expires_at`, `consumed_at`, `revoked_at`, `revoked_reason`, `requested_ip_hmac`, `consumed_ip_hmac`, `created_at`.
   - SQL `CHECK` constraints: `ck_pw_reset_tokens_hmac_len` (`length(token_hmac) = 64`), `ck_pw_reset_tokens_ip_hmac_len`, and `ck_pw_reset_tokens_expiry_order` (`expires_at > created_at`).
   - Indexes: `ix_pw_reset_tokens_org_user_active` and `ix_pw_reset_tokens_expires_at`.
2. **`password_reset_rate_limit_buckets`:**
   - Columns: `id` (PK), `scope`, `bucket_key`, `attempt_count`, `blocked_count`, `window_started_at`, `last_attempt_at`, `cooldown_until`, `last_blocked_audit_at`, `expires_at`, `created_at`, `updated_at`.
   - Constraints & indexes: `uq_pw_reset_rl_buckets_scope_key`, `ck_pw_reset_rl_buckets_scope` (`scope IN ('email', 'ip', 'email_ip', 'confirm_ip')`), `ck_pw_reset_rl_buckets_key_len` (`length(bucket_key) = 64`), `ck_pw_reset_rl_buckets_non_negative`, `ix_pw_reset_rl_buckets_expires_at`, and `ix_pw_reset_rl_buckets_cooldown_until`.
3. **Retention & Downgrade Behavior:**
   - `purge_expired_password_reset_records()` deletes expired/consumed/revoked token rows past `password_reset_retention_seconds` (default 24h) and expired rate-limit buckets in bounded batches (`password_reset_cleanup_batch_size = 200`).
   - Downgrade (`0011 -> 0010`) cleanly drops both WP-3 tables and indexes while preserving all users, password hashes, sessions, login rate-limit buckets, and `auth_security_events`.

---

## 6. Reset Request & Confirmation State Machine, Concurrency & Enumeration Controls

### Request Flow (`POST /api/v1/auth/password-reset/request`)
1. **Delivery Availability Gate:** If `delivery_adapter.is_available()` is `False` (default `"disabled"` in hardened environments without SMTP), fails closed (`503 PASSWORD_RESET_DELIVERY_UNAVAILABLE`) **before** any user lookup, recording `auth.password_reset.delivery_unavailable`.
2. **DB-Backed Abuse Protection:** Locks `(scope, bucket_key)` rows in canonical `(scope, bucket_key)` order. Over-limit `ip` or `email_ip` requests return `429 RATE_LIMIT_EXCEEDED` (`Retry-After`) identically for existing and non-existing emails; over-limit global `email` requests return the uniform `200` response while suppressing token minting/superseding and email dispatch.
3. **Token Lifecycle (`active -> superseded | consumed | revoked | expired`):** For active users, supersedes older active tokens beyond `password_reset_max_active_tokens_per_user - 1` (`revoked_reason = "superseded"`), persists the new `PasswordResetToken`, commits, and dispatches via `PasswordResetDeliveryAdapter`. If runtime transport raises `PasswordResetDeliveryError`, the newly minted token is immediately revoked (`revoked_reason = "delivery_failed"`) and `auth.password_reset.delivery_failed` is audited while returning the uniform `200` response. Unknown and inactive accounts never mint tokens or send emails.

### Confirmation Flow (`POST /api/v1/auth/password-reset/confirm`)
1. Checks `confirm_ip` bucket (`429` on flood), then validates account-independent password policy **before** touching token state.
2. Locks `PasswordResetToken` and bound `User` (`FOR UPDATE` on PostgreSQL 16, `BEGIN IMMEDIATE` on SQLite). Malformed, unknown, expired, consumed, revoked, or inactive-user tokens all fail with the identical `400 PASSWORD_RESET_INVALID` payload.
3. Validates account-contextual password policy (`AccountPasswordContext.from_user(user, org)`). Policy rejections commit only `auth.password_reset.confirm_policy_rejected` and return `422 PASSWORD_POLICY_VIOLATION` **without consuming or revoking the valid token**.
4. Executes conditional `UPDATE password_reset_tokens SET consumed_at = :now ... WHERE id = :id AND consumed_at IS NULL AND revoked_at IS NULL AND expires_at > :now` (`rowcount == 1`), updates `user.password_hash` via canonical `hash_password()`, revokes all active `user_sessions` (`reason = "password_reset"`), revokes sibling reset tokens (`reason = "password_reset_completed"`), records `auth.password_reset.completed`, and commits atomically. Any mid-transaction `SQLAlchemyError` rolls back all mutations and fails closed with `503`.

---

## 7. Email Delivery Adapter Architecture & Operational Configuration

Defined in `backend/app/services/password_reset_delivery.py`:
- `DisabledPasswordResetDeliveryAdapter` (`"disabled"`): Hardened default (`"auto"` -> `"disabled"` in `staging`/`production`); `is_available() == False`.
- `SafeLocalDevPasswordResetDeliveryAdapter` (`"dev_safe_log"`): Standalone dev default; logs only `message_id`, `recipient_domain`, and `expires_in_minutes` — **never** raw tokens, digests, full reset URLs, or recipient local-parts; blocked at startup in hardened environments.
- `InMemoryTestPasswordResetDeliveryAdapter` (`"memory_test"`): Thread-safe test capture outbox; blocked via env config in hardened environments.
- `SmtpPasswordResetDeliveryAdapter` (`"smtp"`): Stdlib `smtplib` + `ssl.create_default_context()` supporting `STARTTLS` or implicit TLS (`SMTP_SSL`), CRLF header sanitization, and secret-free error wrapping; hardened startup requires `https://` `TMU_CAT_PASSWORD_RESET_URL_TEMPLATE` and TLS enabled.

| Environment Variable | Default | Description |
|---|---|---|
| `TMU_CAT_PASSWORD_RESET_HMAC_SECRET` | `""` (derived from `SESSION_SECRET`) | Optional dedicated `>= 32`-char root secret for WP-3 HMAC domains |
| `TMU_CAT_PASSWORD_RESET_TOKEN_TTL_SECONDS` | `1800` (30m) | Single-use reset token TTL (`60..7200`) |
| `TMU_CAT_PASSWORD_RESET_MAX_ACTIVE_TOKENS_PER_USER` | `1` | Active tokens retained per user (`1..5`); older tokens marked `superseded` |
| `TMU_CAT_PASSWORD_RESET_REQUEST_WINDOW_SECONDS` | `900` (15m) | Rate-limit window for reset request & confirm buckets |
| `TMU_CAT_PASSWORD_RESET_MAX_REQUESTS_PER_EMAIL` | `3` | Global per-email token/email cap per window |
| `TMU_CAT_PASSWORD_RESET_MAX_REQUESTS_PER_EMAIL_IP` | `3` | Per-`(email, IP)` request cap per window (`429` on excess) |
| `TMU_CAT_PASSWORD_RESET_MAX_REQUESTS_PER_IP` | `10` | Per-client-IP request cap per window (`429` on excess) |
| `TMU_CAT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS_PER_IP` | `15` | Per-client-IP confirmation cap per window (`429` on excess) |
| `TMU_CAT_PASSWORD_RESET_COOLDOWN_SECONDS` | `900` (15m) | Cooldown duration once a reset bucket exceeds threshold |
| `TMU_CAT_PASSWORD_RESET_RETENTION_SECONDS` | `86400` (24h) | Retention window before expired/terminal reset records are purged |
| `TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND` | `"auto"` | `"auto"`, `"disabled"`, `"dev_safe_log"`, `"memory_test"`, or `"smtp"` |
| `TMU_CAT_PASSWORD_RESET_URL_TEMPLATE` | `"http://localhost:5173/reset-password?token={token}"` | Must use `https://` and include `{token}` when `smtp` is enabled in hardened envs |

---

## 8. Security Audit Events & Explicit WP-4 Boundary

WP-3 emits sanitized events exclusively to `auth_security_events` (never operational `/api/v1/activity`, and `NULL`-org events remain hidden from tenant admin queries per WP-1):
- `auth.password.changed`, `auth.password.change_failed`, `auth.password.admin_reset`, `auth.password.bootstrap_rotated`
- `auth.password_reset.requested`, `auth.password_reset.rate_limited`, `auth.password_reset.delivery_unavailable`, `auth.password_reset.delivery_failed`
- `auth.password_reset.completed`, `auth.password_reset.confirm_failed`, `auth.password_reset.confirm_policy_rejected`, `auth.password_reset.confirm_rate_limited`

**Deferred to P0-B WP-4 (MFA / TOTP):** Multi-factor enrollment, TOTP verification challenges on login / password reset / sensitive actions, encrypted TOTP secret storage (`cryptography` `AESGCM` / `Fernet`), and recovery codes are intentionally out of scope for WP-3. Because `POST /api/v1/auth/password/change` revokes all sessions and `POST /api/v1/auth/password-reset/confirm` requires fresh authentication via `POST /api/v1/auth/login` rather than minting a session directly, WP-4 MFA challenges at login will automatically gate post-reset and post-change sign-ins without redesigning WP-3.
