# VeritasCAT — P0-B WP-4: Enterprise Multi-Factor Authentication (MFA) Architecture & Audit Note

**Work Package:** P0-B WP-4 — Enterprise Multi-Factor Authentication (MFA)  
**Baseline Commit (`main`):** `3315e111ae8d3618df309040e7d8f405dfeadb97` (post WP-3 PR #19 merge)  
**Alembic Migration Revision:** `0012_p0b_wp4_enterprise_mfa` (revises `0011_p0b_wp3_password_reset`)

---

## 1. Mandatory Pre-Implementation Codebase Audit Summary

Before writing any WP-4 code, the merged `main` authentication, session, password, RBAC, audit, migration, and frontend flows were audited end-to-end:

1. **Login & Session Creation (`backend/app/services/login_abuse_service.py`, `backend/app/security/auth.py`):**
   - `POST /api/v1/auth/login` executes `authenticate_with_login_abuse_protection()` in three phases: Phase 1 reserves `login_rate_limit_buckets` (`account`, `account_ip`, `ip`), Phase 2 performs constant-cost `scrypt` verification outside database locks (with per-email HMAC-derived dummy `scrypt` timing equalization), and Phase 3 re-locks buckets + `User` to settle restrictions or issue `create_user_session()`.
   - WP-4 hooks directly into Phase 3C so MFA-enabled accounts and accounts subject to organization `require_mfa_roles` policy **never** call `create_user_session()` during password login; instead they atomically issue a short-lived `MfaLoginChallenge` (`tmucat_mfac_...`) persisted strictly as a 64-char hex HMAC-SHA256 digest.
2. **Authenticated Actor Resolution (`backend/app/security/auth.py`, `backend/app/main.py`):**
   - `get_actor` -> `resolve_actor()` is the single authorization dependency across all workspace, project, document, segment, review, delivery, download, and admin endpoints, paired with `revalidate_live_actor()` (`FOR SHARE` on PostgreSQL) before mutating operations.
   - `resolve_actor()` already rejects `tmucat_pwr_` tokens (`401`). WP-4 extends prefix rejection to `tmucat_mfac_` (login challenges) and `tmucat_mfas_` (step-up grants) and enforces live organization MFA policy (`OrganisationMfaPolicy.require_mfa_roles_json`) via a zero-extra-round-trip `LEFT OUTER JOIN` in `resolve_actor()` and `revalidate_live_actor()`.
3. **User & Organization Schema (`backend/app/db/models.py`, `0011_p0b_wp3_password_reset.py`):**
   - Users belong to exactly one `Organisation` (`users.organisation_id`, six RBAC roles: `platform_admin`, `admin`, `pm`, `reviewer`, `translator`, `client`).
   - Existing migrations `0001`–`0011` and existing tables (`user_sessions`) remain untouched; `0012_p0b_wp4_enterprise_mfa` additively creates seven isolated MFA tables (`35 -> 42` logical tables, including `user_session_mfa_states`) compatible with both SQLite and PostgreSQL 16.
   - Pre-session login MFA challenges (`mfa_verify` and `mfa_enroll`) enforce a fixed `300`-second (`5`-minute) lifetime (`MFA_LOGIN_CHALLENGE_TTL_SECONDS = 300`), rejecting any configuration override.
   - Session-bound step-up grants (`MfaStepUpGrant`) enforce strict operation-level scope binding (`ALLOWED_MFA_STEP_UP_SCOPES = {"mfa_enroll", "mfa_disable", "mfa_recovery_regenerate", "admin_mfa_policy", "admin_mfa_reset"}`), with zero generic or wildcard scopes.
4. **Session Revocation & Canonical Lock Ordering (`backend/app/security/auth.py`, `backend/app/services/password_reset_service.py`):**
   - `revoke_user_sessions()` locks active `UserSession` rows in `id ASC` (`FOR UPDATE` on PostgreSQL) and supports `exclude_session_id` to preserve the current performing session when enabling/disabling MFA while revoking all other sessions on password change/reset, deactivation, or admin MFA reset.
   - Mutating routes call `session.rollback()` after `revalidate_live_actor()` before acquiring exclusive `FOR UPDATE` locks to prevent PostgreSQL `FOR SHARE -> FOR UPDATE` upgrade deadlocks.
5. **Security Audit Sanitization (`backend/app/services/security_audit_service.py`, `backend/app/main.py`):**
   - `record_auth_security_event()` persists structured events to `auth_security_events` (isolated from `/api/v1/activity`), scrubbing sensitive keys, `otpauth://` URIs, and `tmucat_*` tokens. WP-4 expands both `_SENSITIVE_METADATA_KEYS` and FastAPI's `RequestValidationError` `_SENSITIVE_VALIDATION_FIELDS` to redact TOTP codes, recovery codes, MFA secrets, challenge tokens, step-up tokens, and encryption keys.
6. **Admin & `platform_admin` Boundaries (`backend/app/api/enterprise_routes.py`, `backend/app/security/permissions.py`):**
   - Org `admin` accounts are strictly scoped to `actor.organisation_id` (`404` on cross-tenant user IDs) and forbidden (`403`) from mutating or revoking `platform_admin` accounts. WP-4 applies the identical boundary to `POST /api/v1/admin/users/{user_id}/reset-mfa` and protects `platform_admin` inclusion in `PUT /api/v1/admin/mfa-policy`.
7. **Frontend Routing & API Client (`frontend/src/auth/AuthContext.tsx`, `RequireAuth.tsx`, `api/client.ts`, `LoginPage.tsx`, `GovernanceAndAdminViews.tsx`):**
   - `api/client.ts` supports `skipAuthExpiredEvent: true` on `requestJson`, preventing failed MFA code or step-up submissions (`401`) from falsely wiping an active session via `AUTH_SESSION_EXPIRED_EVENT`.
   - `AuthContext` only transitions `status` to `"authenticated"` after `setStoredSessionToken()` + `GET /api/v1/auth/me` succeed; pre-MFA challenge tokens and one-time enrollment secrets/recovery codes are kept strictly in transient React component memory and never written to `localStorage` or `sessionStorage`.

---

## 2. Cryptographic Key Management, AEAD Envelope & Rotation Guide

### 2.1 Authenticator Secret Encryption (`AES-256-GCM`)
- Shared TOTP secrets (160-bit / 20-byte CSPRNG values generated via `secrets.token_bytes(20)`) are encrypted prior to database persistence using `cryptography.hazmat.primitives.ciphers.aead.AESGCM` with a fresh 96-bit CSPRNG nonce (`secrets.token_bytes(12)`) per write.
- Every ciphertext is cryptographically bound via Authenticated Associated Data (`AAD`) to its exact tenant, user, authenticator row, and key version:
  ```text
  veritascat:p0b-wp4:totp-secret:v1|org=<organisation_id>|user=<user_id>|auth=<authenticator_id>|kv=<key_version>
  ```
- Plaintext TOTP secrets are **never** stored in database columns, logs, exception payloads, diagnostics, or audit metadata, and are returned **once** during `POST /api/v1/auth/mfa/enrollment/start`.

### 2.2 Operator Configuration Variables
| Variable | Purpose | Production Requirement |
| --- | --- | --- |
| `TMU_CAT_MFA_ENCRYPTION_KEYS` | Comma-separated versioned 256-bit key ring: `<version>:<base64url-or-hex-32-byte-key>,...` (e.g. `v1:<key1>,v2:<key2>`) | Required whenever `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY=true` or when MFA authenticators / org MFA policies are used in hardened (`staging`/`production`) environments. |
| `TMU_CAT_MFA_ENCRYPTION_ACTIVE_KEY_VERSION` | Key version used for new encryptions (default `v1`) | Must reference a version present in `TMU_CAT_MFA_ENCRYPTION_KEYS`. |
| `TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY` | Force fail-fast startup check requiring `TMU_CAT_MFA_ENCRYPTION_KEYS` even before first enrollment | Recommended `true` in all MFA-enabled `staging`/`production` deployments. |
| `TMU_CAT_MFA_HMAC_SECRET` | Optional dedicated `>=32`-char secret for one-way MFA challenge, step-up, recovery-code, and MFA rate-limit HMAC subkeys | Validated `>=32` non-placeholder chars when set; never used as an AES encryption key. |

### 2.3 Fail-Closed Key Rules & Safe Key Rotation Procedure
- **Strict Key Separation:** Startup validation rejects `TMU_CAT_MFA_ENCRYPTION_KEYS` if any entry reuses `TMU_CAT_SESSION_SECRET`, `TMU_CAT_SECURITY_AUDIT_HMAC_SECRET`, `TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET`, `TMU_CAT_PASSWORD_RESET_HMAC_SECRET`, `TMU_CAT_PASSWORD_RESET_OUTBOX_SECRET`, `TMU_CAT_MFA_HMAC_SECRET`, or the non-production development constant.
- **No Silent Runtime Key Generation:** Hardened environments (`staging`, `production`, `prod*`, `vercel-production*`) never generate ephemeral keys or fall back to development keys. If hardened startup detects persisted MFA authenticators or active org MFA policies without a valid keyring, startup aborts (`RuntimeError`/`ValueError`); if an MFA endpoint requiring encryption is called without configured keys, it fails closed (`503`).
- **Safe Key Rotation:**
  1. Generate a new 32-byte random key (`python3 -c "import secrets, base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`).
  2. Append the new version to `TMU_CAT_MFA_ENCRYPTION_KEYS="v1:<old_key>,v2:<new_key>"` while keeping `v1` present so existing authenticators decrypt seamlessly.
  3. Set `TMU_CAT_MFA_ENCRYPTION_ACTIVE_KEY_VERSION="v2"` so all new enrollments encrypt under `v2` (and verified authenticators opportunistically re-encrypt onto `v2` under row lock).
  4. Retire `v1` from `TMU_CAT_MFA_ENCRYPTION_KEYS` only after `SELECT count(*) FROM user_mfa_authenticators WHERE key_version = 'v1'` returns `0`.

---

## 3. Canonical 11-Level PostgreSQL Row-Lock Hierarchy

All authentication, session, password-reset, and MFA transactions acquire exclusive locks in strictly increasing table and intra-table (`id ASC` / `(scope ASC, bucket_key ASC)`) order:

1. **Level 1:** Rate-limit buckets (`login_rate_limit_buckets`, `password_reset_rate_limit_buckets`, `mfa_rate_limit_buckets`)
2. **Level 2:** `users` (`ORDER BY id ASC FOR UPDATE`)
3. **Level 3:** `mfa_login_challenges` (`ORDER BY id ASC FOR UPDATE`)
4. **Level 4:** `mfa_step_up_grants` (`ORDER BY id ASC FOR UPDATE`)
5. **Level 5:** `user_mfa_authenticators` (`ORDER BY id ASC FOR UPDATE`)
6. **Level 6:** `user_mfa_recovery_codes` (`ORDER BY id ASC FOR UPDATE`)
7. **Level 7:** `user_sessions` (`ORDER BY id ASC FOR UPDATE` / `INSERT` / `UPDATE`)
8. **Level 8:** `user_session_mfa_states` (`ORDER BY session_id ASC FOR UPDATE` / `INSERT` / `DELETE`)
9. **Level 9:** `password_reset_tokens` (`ORDER BY id ASC FOR UPDATE`)
10. **Level 10:** `password_reset_delivery_outbox` (`ORDER BY id ASC FOR UPDATE`)
11. **Level 11:** `organisation_mfa_policies` (`ORDER BY organisation_id ASC FOR UPDATE`)
