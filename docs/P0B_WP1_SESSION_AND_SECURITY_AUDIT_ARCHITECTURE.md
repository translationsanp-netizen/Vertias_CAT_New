# VeritasCAT P0-B WP-1 — Session Lifecycle Hardening, Security Audit Ledger & Platform Admin UI Parity

## 1. Scope Implemented in WP-1

WP-1 establishes the server-side session lifecycle, revocation concurrency guarantees, dedicated authentication security audit ledger, and `platform_admin` same-organisation UI parity required before rate limiting (WP-2), recovery/password-policy workflows (WP-3), and MFA/TOTP (WP-4).

1. **Server-Enforced Idle & Absolute Session Expiry (`backend/app/security/auth.py`):**
   - `user_sessions.expires_at` enforces absolute session lifetime (`TMU_CAT_SESSION_TTL_HOURS`, default 168h).
   - `user_sessions.last_active_at` enforces server-side idle timeout (`TMU_CAT_SESSION_IDLE_TIMEOUT_SECONDS`, default 43,200s / 12h).
   - Expired, idle-expired, or revoked sessions are rejected immediately with `401 AUTHORIZATION_DENIED`.

2. **Throttled, Concurrency-Safe Activity Tracking & Atomic Revocation:**
   - `last_active_at` writes are throttled by `TMU_CAT_SESSION_ACTIVITY_TOUCH_INTERVAL_SECONDS` (default 300s), issuing **zero** extra SQL writes during high-frequency CAT segment editing within the throttle window.
   - When an activity touch is due, it executes an atomic conditional SQL statement:
     `UPDATE user_sessions SET last_active_at = :now WHERE id = :id AND revoked_at IS NULL`.
   - All revocations execute atomic SQL `UPDATE user_sessions ... WHERE ... AND revoked_at IS NULL` setting monotonic `revoked_at`, `revoked_reason`, and `revoked_by_user_id`. Because no code path ever writes `revoked_at = NULL`, and due touches fail closed (`rowcount == 0 -> 401`) if concurrently revoked, an in-flight request can never resurrect or bypass a revoked session.

3. **Automatic Session Revocation Across All Credential, Role, and Status Mutation Paths:**
   - Self-service password change (`PATCH /api/v1/auth/profile`): revokes all other active sessions (`reason="password_changed"`), preserving the authenticated session that verified `current_password`.
   - Admin password reset (`PATCH /api/v1/admin/users/{user_id}` with `reset_password`): revokes all active sessions of target user (`reason="admin_password_reset"`).
   - Role mutation (`PATCH /api/v1/admin/users/{user_id}` when `role` changes): revokes all active sessions of target user (`reason="role_changed"`).
   - Account deactivation (`PATCH /api/v1/admin/users/{user_id}` with `is_active=false`): revokes all active sessions of target user (`reason="account_deactivated"`).
   - Bootstrap default password rotation (`seed_default_identities` in `backend/app/db/session.py`): revokes any pre-existing sessions using rotated bootstrap credentials (`reason="bootstrap_password_rotated"`).

4. **Dedicated Authentication Security Audit Ledger (`auth_security_events`):**
   - Strictly separated from operational `audit_events` (`/api/v1/activity`).
   - Uses domain-separated HMAC-SHA256 subkeys (`veritascat:p0b-wp1:security-audit:email-hmac:v1` and `...:ip-hmac:v1`) distinct from session-token hashing.
   - Masks IPv4 to `/24` and IPv6 to `/48`, ignores untrusted proxy headers unless `TMU_CAT_TRUST_PROXY_HEADERS=true` (and optional `TMU_CAT_TRUSTED_PROXY_CIDRS` matches), strips control characters from `User-Agent` (bounded to 240 chars), and recursively redacts secret keys/token patterns in `metadata_json`.
   - Exposed exclusively via `GET /api/v1/admin/security-audit` to same-organisation `admin` and `platform_admin` roles (`organisation_id IS NOT NULL AND organisation_id == actor.organisation_id`).

5. **Migration `0009_p0b_wp1_session_hardening_and_security_audit` Downgrade Notice:**
   - Upgrading `0008 -> 0009` is additive and backfills pre-existing `user_sessions` rows (`last_active_at = created_at`, `ip_masked = ''`, `user_agent_summary = ''`, `revoked_reason = 'legacy_revoked'` where `revoked_at IS NOT NULL`).
   - Downgrading `0009 -> 0008` is **not zero-data-loss**: it drops `auth_security_events` (discarding recorded authentication security audit rows) and drops the five WP-1 metadata columns on `user_sessions` while preserving core `user_sessions` rows.

---

## 2. Mandatory Cryptographic Architecture Constraint for WP-4 (MFA / TOTP)

- WP-1 uses `HMAC-SHA256` strictly for **one-way** pseudonymous correlation digests (`email_hmac`, `ip_hmac`) and bearer session token hashing (`token_hash`).
- Python's standard library does **not** provide AES-GCM.
- When WP-4 introduces encrypted storage for reversible TOTP shared secrets:
  1. It **must** use a vetted authenticated-encryption construction from a peer-reviewed cryptographic library (specifically `cryptography.hazmat.primitives.ciphers.aead.AESGCM` or `cryptography.fernet.Fernet`).
  2. It **must never** use a homemade HMAC/SHA stream cipher or unauthenticated encryption.
  3. It **must** enforce explicit encryption key configuration and startup validation in `Settings.validate_deployment_security()` for `staging` and `production`.
