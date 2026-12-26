"""Enterprise session authentication, password hashing, and server-side RBAC.

Implements Directive Area K, Area N, Report §4.2, §20.3, §24.1, and P0-B WP-1:
- Password hashing using Python stdlib `hashlib.scrypt` with per-password random salt
- Revocable database-backed Bearer sessions (`user_sessions` storing HMAC-SHA256 of secret token)
- Server-enforced idle session expiry alongside absolute session expiry
- Throttled, atomic conditional `last_active_at` updates (`WHERE id = :id AND revoked_at IS NULL`)
  that can never resurrect or undo a concurrent session revocation
- Atomic bulk/single session revocation with monotonic `revoked_at` and structured `revoked_reason`
- Server-side `require_roles(...)` authorization checks returning structured 403 diagnostics
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import secrets
from typing import Any

from sqlalchemy import Select, exists, select, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    AuthSecurityEvent,
    OrganisationMfaPolicy,
    User,
    UserMfaAuthenticator,
    UserSession,
    UserSessionMfaState,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.services.security_audit_service import sanitize_user_agent


SCRYPT_N = 2**13
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SCRYPT_SALT_BYTES = 16

# WP-2 / WP2-F02 approved `scrypt` verification policy bounds:
# - Minimum bounds equal canonical `(8192, 8, 1, 16-byte salt)` so weak-cost stored hashes
#   are rejected before `hashlib.scrypt` and can never undermine login timing equalization.
# - Upper bounds permit a tightly bounded controlled migration envelope (`N <= 16384`, `r == 8`,
#   `p <= 2`, `salt <= 32B`, `128*N*r*p <= 32 MiB`) and transparently rehash non-canonical
#   bounded hashes to canonical `(8192, 8, 1)` upon successful authentication.
SCRYPT_MIN_N = SCRYPT_N
SCRYPT_MAX_N = 2**14
SCRYPT_MIN_R = SCRYPT_R
SCRYPT_MAX_R = SCRYPT_R
SCRYPT_MIN_P = SCRYPT_P
SCRYPT_MAX_P = 2
SCRYPT_MIN_SALT_BYTES = SCRYPT_SALT_BYTES
SCRYPT_MAX_SALT_BYTES = 32
SCRYPT_MAX_HASH_LENGTH = 256
SCRYPT_MAX_WORK_MEMORY_BYTES = 32 * 1024 * 1024
SCRYPT_OPENSSL_MAXMEM_BYTES = 36 * 1024 * 1024
_HEX_CHARS = frozenset("0123456789abcdefABCDEF")


@dataclass(frozen=True)
class ParsedScryptHash:
    """Validated, policy-bounded `scrypt` password hash representation."""

    n: int
    r: int
    p: int
    salt: bytes
    digest: bytes
    is_canonical: bool


def _parse_canonical_uint(raw: str) -> int | None:
    if not (1 <= len(raw) <= 8) or not raw.isascii() or not raw.isdigit():
        return None
    if len(raw) > 1 and raw.startswith("0"):
        return None
    return int(raw)


def _decode_strict_hex(raw: str, *, min_bytes: int, max_bytes: int) -> bytes | None:
    if len(raw) % 2 != 0:
        return None
    byte_len = len(raw) // 2
    if not (min_bytes <= byte_len <= max_bytes):
        return None
    if not all(ch in _HEX_CHARS for ch in raw):
        return None
    try:
        return bytes.fromhex(raw)
    except ValueError:
        return None


def parse_approved_scrypt_hash(stored_hash: str | None) -> ParsedScryptHash | None:
    """Validate `stored_hash` against the approved WP-2 `scrypt` parameter & memory policy.

    Rejects malformed/truncated strings, weak sub-cost parameters (`N < 8192`, non-power-of-two
    `N`, `r < 8`, `p < 1`, `< 16B` salt), and excessive CPU/memory parameters (`N > 16384`,
    `r > 8`, `p > 2`, `> 32B` salt, or `128 * N * r * p > 32 MiB`) before `hashlib.scrypt` runs.
    """
    if not stored_hash or type(stored_hash) is not str:
        return None
    if len(stored_hash) > SCRYPT_MAX_HASH_LENGTH or not stored_hash.startswith("scrypt$"):
        return None
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return None

    n = _parse_canonical_uint(parts[1])
    r = _parse_canonical_uint(parts[2])
    p = _parse_canonical_uint(parts[3])
    if n is None or r is None or p is None:
        return None

    # `n` must be an exact power of two within `[SCRYPT_MIN_N, SCRYPT_MAX_N]`
    if n < SCRYPT_MIN_N or n > SCRYPT_MAX_N or (n & (n - 1)) != 0:
        return None
    if r < SCRYPT_MIN_R or r > SCRYPT_MAX_R:
        return None
    if p < SCRYPT_MIN_P or p > SCRYPT_MAX_P:
        return None
    if (128 * n * r * p) > SCRYPT_MAX_WORK_MEMORY_BYTES:
        return None

    salt = _decode_strict_hex(
        parts[4], min_bytes=SCRYPT_MIN_SALT_BYTES, max_bytes=SCRYPT_MAX_SALT_BYTES
    )
    digest = _decode_strict_hex(
        parts[5], min_bytes=SCRYPT_DKLEN, max_bytes=SCRYPT_DKLEN
    )
    if salt is None or digest is None:
        return None

    canonical_repr = (
        f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"
    )
    is_canonical = (
        n == SCRYPT_N
        and r == SCRYPT_R
        and p == SCRYPT_P
        and len(salt) == SCRYPT_SALT_BYTES
        and stored_hash == canonical_repr
    )
    return ParsedScryptHash(
        n=n,
        r=r,
        p=p,
        salt=salt,
        digest=digest,
        is_canonical=is_canonical,
    )


def needs_scrypt_rehash(stored_hash: str | None) -> bool:
    """Return True iff `stored_hash` is valid within safe legacy bounds but non-canonical."""
    parsed = parse_approved_scrypt_hash(stored_hash)
    return bool(parsed is not None and not parsed.is_canonical)


def hash_password(password: str) -> str:
    if type(password) is not str or not password or len(password) > 256:
        raise ValueError("Password input failed structural bounds check.")
    try:
        pw_bytes = password.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise ValueError("Password input failed UTF-8 encoding check.") from None
    if len(pw_bytes) > 1024:
        raise ValueError("Password input exceeded maximum UTF-8 byte bound.")
    salt = secrets.token_hex(SCRYPT_SALT_BYTES)
    derived = hashlib.scrypt(
        pw_bytes,
        salt=bytes.fromhex(salt),
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_OPENSSL_MAXMEM_BYTES,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt}${derived.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if type(password) is not str or not password or len(password) > 1024:
        return False
    parsed = parse_approved_scrypt_hash(stored_hash)
    if parsed is None:
        return False
    try:
        pw_bytes = password.encode("utf-8", errors="strict")
        if len(pw_bytes) > 4096:
            return False
        derived = hashlib.scrypt(
            pw_bytes,
            salt=parsed.salt,
            n=parsed.n,
            r=parsed.r,
            p=parsed.p,
            maxmem=SCRYPT_OPENSSL_MAXMEM_BYTES,
            dklen=SCRYPT_DKLEN,
        )
        return hmac.compare_digest(derived, parsed.digest)
    except Exception:
        return False


def _hash_session_token(raw_token: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def create_user_session(
    session: Session,
    user: User,
    settings: Settings,
    *,
    ip_masked: str = "",
    user_agent_summary: str = "",
) -> tuple[str, UserSession]:
    raw_token = f"tmucat_{secrets.token_urlsafe(32)}"
    token_hash = _hash_session_token(raw_token, settings.session_secret)
    now = utcnow()
    expires_at = now + timedelta(hours=max(1, settings.session_ttl_hours))
    row = UserSession(
        organisation_id=user.organisation_id,
        user_id=user.id,
        token_hash=token_hash,
        created_at=now,
        last_active_at=now,
        expires_at=expires_at,
        ip_masked=(ip_masked or "")[:64],
        user_agent_summary=sanitize_user_agent(user_agent_summary),
    )
    session.add(row)
    session.flush()
    return raw_token, row


def session_idle_expires_at(sess_row: UserSession, settings: Settings) -> datetime:
    last_act = ensure_utc(sess_row.last_active_at) or ensure_utc(sess_row.created_at) or utcnow()
    abs_exp = ensure_utc(sess_row.expires_at) or last_act
    idle_exp = last_act + timedelta(seconds=max(1, settings.session_idle_timeout_seconds))
    return min(idle_exp, abs_exp)


def is_session_idle_expired(
    sess_row: UserSession,
    now: datetime,
    settings: Settings,
) -> bool:
    last_act = ensure_utc(sess_row.last_active_at) or ensure_utc(sess_row.created_at)
    if last_act is None:
        return True
    idle_limit = max(1, settings.session_idle_timeout_seconds)
    return (now - last_act).total_seconds() >= idle_limit


def classify_session_status(
    sess_row: UserSession,
    now: datetime,
    settings: Settings,
) -> str:
    if sess_row.revoked_at is not None:
        return "revoked"
    exp = ensure_utc(sess_row.expires_at)
    if exp is None or exp <= now:
        return "expired"
    if is_session_idle_expired(sess_row, now, settings):
        return "idle_expired"
    return "active"


def serialize_user_session(
    sess_row: UserSession,
    *,
    current_session_id: str | None,
    now: datetime,
    settings: Settings,
) -> dict[str, Any]:
    created_utc = ensure_utc(sess_row.created_at)
    last_act_utc = ensure_utc(sess_row.last_active_at) or created_utc
    abs_exp_utc = ensure_utc(sess_row.expires_at)
    revoked_utc = ensure_utc(sess_row.revoked_at)
    idle_exp_utc = session_idle_expires_at(sess_row, settings)
    return {
        "id": sess_row.id,
        "user_id": sess_row.user_id,
        "organisation_id": sess_row.organisation_id,
        "is_current": bool(current_session_id and sess_row.id == current_session_id),
        "status": classify_session_status(sess_row, now, settings),
        "ip_masked": sess_row.ip_masked or "",
        "user_agent_summary": sess_row.user_agent_summary or "",
        "created_at": created_utc.isoformat() if created_utc else None,
        "last_active_at": last_act_utc.isoformat() if last_act_utc else None,
        "idle_expires_at": idle_exp_utc.isoformat() if idle_exp_utc else None,
        "expires_at": abs_exp_utc.isoformat() if abs_exp_utc else None,
        "revoked_at": revoked_utc.isoformat() if revoked_utc else None,
        "revoked_reason": sess_row.revoked_reason,
        "revoked_by_user_id": sess_row.revoked_by_user_id,
    }


def build_user_sessions_query(
    *,
    organisation_id: str,
    user_id: str,
    include_inactive: bool,
    now: datetime,
    settings: Settings,
    limit: int,
    offset: int = 0,
) -> Select[tuple[UserSession]]:
    """Build bounded, SQL-filtered user session inventory query (`WP1-F01`).

    Pushes active/inactive status predicates into SQL before `OFFSET`/`LIMIT` so large
    volumes of historical revoked or expired sessions can never hide active sessions.
    """
    safe_limit = max(1, min(int(limit), 100))
    safe_offset = max(0, min(int(offset), 10000))
    stmt = select(UserSession).where(
        UserSession.organisation_id == organisation_id,
        UserSession.user_id == user_id,
    )
    if not include_inactive:
        idle_cutoff = now - timedelta(seconds=max(1, settings.session_idle_timeout_seconds))
        stmt = stmt.where(
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
            UserSession.last_active_at > idle_cutoff,
        )
    return (
        stmt.order_by(
            UserSession.last_active_at.desc(),
            UserSession.created_at.desc(),
            UserSession.id.desc(),
        )
        .offset(safe_offset)
        .limit(safe_limit)
    )


def revoke_session_by_token(
    session: Session,
    raw_token: str,
    settings: Settings,
    *,
    reason: str = "user_logout",
    revoked_by_user_id: str | None = None,
) -> bool:
    token_hash = _hash_session_token(raw_token, settings.session_secret)
    res = session.execute(
        update(UserSession)
        .where(
            UserSession.token_hash == token_hash,
            UserSession.revoked_at.is_(None),
        )
        .values(
            revoked_at=utcnow(),
            revoked_reason=(reason or "user_logout")[:64],
            revoked_by_user_id=revoked_by_user_id,
        )
        .execution_options(synchronize_session=False)
    )
    session.flush()
    return bool(res.rowcount and res.rowcount > 0)


def revoke_session_by_id(
    session: Session,
    *,
    session_id: str,
    user_id: str,
    organisation_id: str,
    reason: str = "user_revoked_session",
    revoked_by_user_id: str | None = None,
) -> tuple[bool, bool]:
    """Atomically revoke one session enforced by SQL ownership + org predicates.

    Returns `(found_for_owner, newly_revoked)`.
    """
    existing_id = session.scalar(
        select(UserSession.id).where(
            UserSession.id == session_id,
            UserSession.user_id == user_id,
            UserSession.organisation_id == organisation_id,
        )
    )
    if existing_id is None:
        return (False, False)

    res = session.execute(
        update(UserSession)
        .where(
            UserSession.id == session_id,
            UserSession.user_id == user_id,
            UserSession.organisation_id == organisation_id,
            UserSession.revoked_at.is_(None),
        )
        .values(
            revoked_at=utcnow(),
            revoked_reason=(reason or "user_revoked_session")[:64],
            revoked_by_user_id=revoked_by_user_id,
        )
        .execution_options(synchronize_session=False)
    )
    session.flush()
    return (True, bool(res.rowcount and res.rowcount > 0))


def revoke_user_sessions(
    session: Session,
    *,
    user_id: str,
    organisation_id: str,
    reason: str,
    revoked_by_user_id: str | None = None,
    exclude_session_id: str | None = None,
) -> int:
    """Atomically revoke all active sessions for a user in an organisation.

    On PostgreSQL, pre-locks matching `user_sessions` rows in deterministic `id ASC` order
    (`FOR UPDATE`) so concurrent session revocations and password operations never acquire
    intra-table `user_sessions` row locks in conflicting physical heap order.
    """
    predicates = [
        UserSession.organisation_id == organisation_id,
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None),
    ]
    if exclude_session_id is not None:
        predicates.append(UserSession.id != exclude_session_id)

    if session.get_bind().dialect.name == "postgresql":
        with session.no_autoflush:
            locked_ids = list(
                session.scalars(
                    select(UserSession.id)
                    .where(*predicates)
                    .order_by(UserSession.id.asc())
                    .with_for_update()
                ).all()
            )
        if not locked_ids:
            return 0
        stmt = update(UserSession).where(
            UserSession.id.in_(locked_ids),
            UserSession.revoked_at.is_(None),
        )
    else:
        stmt = update(UserSession).where(*predicates)

    res = session.execute(
        stmt.values(
            revoked_at=utcnow(),
            revoked_reason=(reason or "session_revoked")[:64],
            revoked_by_user_id=revoked_by_user_id,
        ).execution_options(synchronize_session=False)
    )
    session.flush()
    return int(res.rowcount or 0)


def touch_session_activity_if_due(
    session: Session,
    *,
    sess_row: UserSession,
    now: datetime,
    settings: Settings,
    caller_had_transaction: bool = False,
) -> bool:
    """Persist `last_active_at` only when throttle interval has elapsed and session is unrevoked.

    Returns `False` if a concurrent transaction revoked (or deleted) the session row before
    the conditional `UPDATE ... WHERE id = :id AND revoked_at IS NULL` executed.
    Never auto-flushes or commits unrelated pending ORM/transaction changes on `session`.
    """
    last_act = ensure_utc(sess_row.last_active_at) or ensure_utc(sess_row.created_at) or now
    throttle_s = max(1, settings.session_activity_touch_interval_seconds)
    if (now - last_act).total_seconds() < throttle_s:
        return True

    stmt = (
        update(UserSession)
        .where(
            UserSession.id == sess_row.id,
            UserSession.revoked_at.is_(None),
        )
        .values(last_active_at=now)
        .execution_options(synchronize_session=False)
    )

    has_pending_orm_changes = bool(session.new or session.dirty or session.deleted)
    if caller_had_transaction or has_pending_orm_changes:
        bind = session.get_bind()
        if isinstance(bind, Engine) and bind.dialect.name == "postgresql":
            with bind.begin() as touch_conn:
                res = touch_conn.execute(stmt)
                return bool(res.rowcount and res.rowcount > 0)
        with session.no_autoflush:
            res = session.execute(stmt)
        return bool(res.rowcount and res.rowcount > 0)

    with session.no_autoflush:
        res = session.execute(stmt)
    if not res.rowcount or res.rowcount <= 0:
        session.rollback()
        return False
    session.commit()
    return True


@dataclass(frozen=True)
class ActorContext:
    user_id: str
    organisation_id: str
    email: str
    display_name: str
    role: str  # platform_admin | admin | pm | translator | reviewer | client
    auth_method: str = "dev_header"  # session | dev_header | default_standalone
    session_id: str | None = None


def extract_bearer_token(authorization_header: str | None) -> str | None:
    if not authorization_header:
        return None
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def _raise_invalid_session_401() -> None:
    raise CatDomainError(
        DiagnosticErrorCode.AUTHORIZATION_DENIED,
        "Session token is invalid, expired, or revoked. Please sign in again.",
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=401,
        recovery_hint="Sign in with valid workspace credentials to obtain a fresh session.",
    )


def _enforce_org_mfa_policy_if_required(
    session: Session,
    settings: Settings,
    *,
    user: User,
    raw_policy_roles: Any,
    session_id: str | None,
) -> None:
    """Enforce mandatory MFA and expire sessions that were created under the staging exception."""
    required_roles = {str(r).strip().lower() for r in (raw_policy_roles or []) if r}
    role_requires_mfa = user.role.strip().lower() in required_roles
    administrator_session = user.role.strip().lower() in {"admin", "platform_admin"}
    suspension_target = settings.staging_admin_mfa_suspension_targets_principal(
        user_id=user.id,
        organisation_id=user.organisation_id,
    )
    if not role_requires_mfa and not (session_id and (administrator_session or suspension_target)):
        return

    suspension_session = False
    if session_id and (administrator_session or suspension_target):
        with session.no_autoflush:
            suspension_session = bool(
                session.scalar(
                    select(
                        exists().where(
                            AuthSecurityEvent.session_id == session_id,
                            AuthSecurityEvent.organisation_id == user.organisation_id,
                            AuthSecurityEvent.user_id == user.id,
                            AuthSecurityEvent.event_type == "auth.mfa.staging_suspension_session",
                            AuthSecurityEvent.outcome == "success",
                        )
                    )
                )
            )
        if suspension_session:
            with session.no_autoflush:
                has_enabled_mfa = bool(
                    session.scalar(
                        select(
                            exists().where(
                                UserMfaAuthenticator.organisation_id == user.organisation_id,
                                UserMfaAuthenticator.user_id == user.id,
                                UserMfaAuthenticator.status == "enabled",
                            )
                        )
                    )
                )
            if has_enabled_mfa and settings.staging_admin_mfa_suspension_active(
                user_id=user.id,
                organisation_id=user.organisation_id,
                role=user.role,
            ):
                # Session is explicitly classified by a durable audit row; it is not MFA-verified.
                return
            if not has_enabled_mfa:
                raise CatDomainError(
                    DiagnosticErrorCode.MFA_ENROLLMENT_REQUIRED,
                    "This staging MFA-suspension session has expired; enroll MFA before continuing.",
                    stage=ProcessingStage.UPLOAD_STREAM,
                    http_status=403,
                    diagnostics={"mfa_required": True, "mfa_enrollment_required": True},
                )
            raise CatDomainError(
                DiagnosticErrorCode.MFA_CHALLENGE_REQUIRED,
                "This staging MFA-suspension session has expired; sign in again and complete MFA.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=403,
                diagnostics={"mfa_required": True, "mfa_enrollment_required": False},
            )

    if not role_requires_mfa:
        return

    with session.no_autoflush:
        has_enabled_mfa = bool(
            session.scalar(
                select(
                    exists().where(
                        UserMfaAuthenticator.organisation_id == user.organisation_id,
                        UserMfaAuthenticator.user_id == user.id,
                        UserMfaAuthenticator.status == "enabled",
                    )
                )
            )
        )
        session_mfa_verified = bool(
            session_id
            and session.scalar(
                select(
                    exists().where(
                        UserSessionMfaState.session_id == session_id,
                        UserSessionMfaState.organisation_id == user.organisation_id,
                        UserSessionMfaState.user_id == user.id,
                    )
                )
            )
        )

    if not has_enabled_mfa:
        raise CatDomainError(
            DiagnosticErrorCode.MFA_ENROLLMENT_REQUIRED,
            f"Your organisation requires multi-factor authentication enrollment for the '{user.role}' role.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint="Sign in via POST /api/v1/auth/login to complete mandatory MFA enrollment.",
            diagnostics={
                "mfa_required": True,
                "mfa_enrollment_required": True,
                "role": user.role,
            },
        )
    if not session_mfa_verified:
        raise CatDomainError(
            DiagnosticErrorCode.MFA_CHALLENGE_REQUIRED,
            f"Your organisation requires an MFA-verified session for the '{user.role}' role.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint="Sign in via POST /api/v1/auth/login and complete multi-factor verification.",
            diagnostics={
                "mfa_required": True,
                "mfa_enrollment_required": False,
                "role": user.role,
            },
        )


def enforce_sso_only_login(
    session: Session,
    settings: Settings,
    *,
    user: User,
    client_meta: Any = None,
) -> None:
    """Refuse a local password login when the tenant has made SSO mandatory for this user.

    Called by the password path **after** credentials have been verified and **before** any session or MFA
    challenge exists. Ordering matters: refusing earlier would disclose that the account exists (the uniform
    401 would become a distinguishable SSO refusal for a wrong password), and refusing later would leave a
    usable session behind a refusal.

    The decision itself lives in :func:`app.identity.federation.sso_required_for_user`, which is conservative in
    two ways that exist to prevent lockout:

    * it never applies to ``platform_admin`` — the recovery administrator is the person who fixes a broken
      provider, and a tenant must not be able to lock the platform out of its own recovery path;
    * it never applies when the tenant has zero or more than one active provider, because there is no
      unambiguous provider to insist on.

    A refused attempt is recorded as a *denied* authentication event naming the provider, so an operator can
    see password attempts against an SSO-only tenant — which is either a stale client or somebody probing.
    """
    from app.identity.federation import sso_required_for_user
    from app.services.security_audit_service import record_auth_security_event

    provider = sso_required_for_user(session, user=user)
    if provider is None:
        return
    record_auth_security_event(
        session,
        settings,
        event_type="auth.login.sso_required",
        outcome="denied",
        organisation_id=user.organisation_id,
        user_id=user.id,
        email_for_hmac=user.email,
        client_meta=client_meta,
        metadata={"provider_key": provider.provider_key, "reason": "sso_required"},
    )
    raise CatDomainError(
        DiagnosticErrorCode.IDENTITY_LOCAL_LOGIN_DISALLOWED,
        "This organisation requires single sign-on. Your password was not used.",
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=403,
        recovery_hint=(
            "Continue with single sign-on, or ask an administrator to permit local sign-in for this "
            "organisation."
        ),
        diagnostics={
            "sso_required": True,
            "organisation_slug_required": True,
        },
    )


def resolve_actor(
    session: Session,
    settings: Settings,
    actor_header: str | None = None,
    authorization_header: str | None = None,
    *,
    allow_unverified_mfa_for_logout: bool = False,
) -> ActorContext:
    caller_had_transaction = session.in_transaction() or bool(
        session.new or session.dirty or session.deleted
    )
    bearer = extract_bearer_token(authorization_header)
    if bearer:
        if bearer.startswith(("tmucat_pwr_", "tmucat_mfac_", "tmucat_mfas_")):
            _raise_invalid_session_401()
        token_hash = _hash_session_token(bearer, settings.session_secret)
        with session.no_autoflush:
            sess_row = session.scalar(
                select(UserSession)
                .where(UserSession.token_hash == token_hash)
                .execution_options(populate_existing=True)
            )
            now = utcnow()
            exp = ensure_utc(sess_row.expires_at) if sess_row else None
            if (
                sess_row is None
                or sess_row.revoked_at is not None
                or exp is None
                or exp <= now
                or is_session_idle_expired(sess_row, now, settings)
            ):
                _raise_invalid_session_401()
            assert sess_row is not None

            user_pol_row = session.execute(
                select(User, OrganisationMfaPolicy.require_mfa_roles_json)
                .outerjoin(
                    OrganisationMfaPolicy,
                    OrganisationMfaPolicy.organisation_id == User.organisation_id,
                )
                .where(User.id == sess_row.user_id)
                .execution_options(populate_existing=True)
            ).first()
            user = user_pol_row[0] if user_pol_row is not None else None
            pol_roles = user_pol_row[1] if user_pol_row is not None else None
        if user is None or not user.is_active:
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Account is inactive or no longer exists.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=403,
                recovery_hint="Contact a workspace administrator to reactivate your account.",
            )
        if user.organisation_id != sess_row.organisation_id:
            _raise_invalid_session_401()

        if not allow_unverified_mfa_for_logout:
            _enforce_org_mfa_policy_if_required(
                session,
                settings,
                user=user,
                raw_policy_roles=pol_roles,
                session_id=sess_row.id,
            )

        if not touch_session_activity_if_due(
            session,
            sess_row=sess_row,
            now=now,
            settings=settings,
            caller_had_transaction=caller_had_transaction,
        ):
            _raise_invalid_session_401()

        return ActorContext(
            user_id=user.id,
            organisation_id=user.organisation_id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            auth_method="session",
            session_id=sess_row.id,
        )

    is_prod = settings.is_hardened_environment()
    if settings.require_authenticated_session or (is_prod and not settings.allow_dev_actor_header):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Authentication required. Provide a valid Bearer session token.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=401,
            recovery_hint="Authenticate via POST /api/v1/auth/login.",
        )

    auth_method = "dev_header" if (actor_header and settings.allow_dev_actor_header) else "default_standalone"
    target_user_id = (
        actor_header if (actor_header and settings.allow_dev_actor_header) else settings.default_admin_id
    )
    with session.no_autoflush:
        user_pol_row = session.execute(
            select(User, OrganisationMfaPolicy.require_mfa_roles_json)
            .outerjoin(
                OrganisationMfaPolicy,
                OrganisationMfaPolicy.organisation_id == User.organisation_id,
            )
            .where(User.id == target_user_id)
            .execution_options(populate_existing=True)
        ).first()
        user = user_pol_row[0] if user_pol_row is not None else None
        pol_roles = user_pol_row[1] if user_pol_row is not None else None
    if user is None:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Unknown actor identity '{target_user_id}'.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=401,
            recovery_hint="Select a valid registered workspace user or sign in.",
        )
    if not user.is_active:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"User '{user.display_name}' is deactivated.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint="Contact a workspace administrator.",
        )
    if not allow_unverified_mfa_for_logout:
        _enforce_org_mfa_policy_if_required(
            session,
            settings,
            user=user,
            raw_policy_roles=pol_roles,
            session_id=None,
        )
    return ActorContext(
        user_id=user.id,
        organisation_id=user.organisation_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        auth_method=auth_method,
        session_id=None,
    )


def ensure_sqlite_immediate_write_tx(session: Session) -> None:
    """Acquire an immediate SQLite write lock without auto-flushing or committing caller state.

    On PostgreSQL this is a no-op because row-level `FOR SHARE` / `FOR UPDATE` locks run inside
    the active MVCC transaction. On SQLite (`pysqlite`), read-only `SELECT`s leave the DBAPI
    connection with `in_transaction == False`; issuing `BEGIN IMMEDIATE` under `no_autoflush`
    starts a serialized write transaction without prematurely committing any already-open caller
    DML transaction (`in_transaction == True`) or flushing staged ORM instances.
    """
    if session.get_bind().dialect.name != "sqlite":
        return
    with session.no_autoflush:
        dbapi_conn = session.connection().connection.dbapi_connection
        if dbapi_conn is not None and not getattr(dbapi_conn, "in_transaction", False):
            session.execute(text("BEGIN IMMEDIATE"))


def revalidate_live_actor(
    session: Session,
    actor: ActorContext,
    settings: Settings,
) -> ActorContext:
    """Re-verify live account activation, role, organisation membership, and session validity.

    Called at the database transaction boundary of sensitive write operations (`WP1-F03`) so a
    request authenticated just before concurrent session revocation, account deactivation, or
    role change cannot execute a sensitive mutation using a stale `ActorContext`. On PostgreSQL,
    acquires `FOR SHARE` row locks on the live `users` and `user_sessions` rows for the duration
    of the write transaction.
    """
    is_pg = session.get_bind().dialect.name == "postgresql"
    now = utcnow()

    user_stmt = (
        select(User)
        .where(User.id == actor.user_id)
        .execution_options(populate_existing=True)
    )
    if is_pg:
        user_stmt = user_stmt.with_for_update(read=True)
    with session.no_autoflush:
        live_user = session.scalar(user_stmt)
    if live_user is None or not live_user.is_active:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Account is inactive or no longer exists.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint="Contact a workspace administrator to reactivate your account.",
        )
    if live_user.organisation_id != actor.organisation_id:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Account organisation membership changed during request execution.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint="Sign in again to refresh workspace context.",
        )
    if live_user.role != actor.role:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Account role changed during request execution. Please retry with updated permissions.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint="Refresh your workspace session and verify your assigned role.",
        )

    if actor.auth_method == "session" or actor.session_id is not None:
        if not actor.session_id:
            session.rollback()
            _raise_invalid_session_401()
        sess_stmt = (
            select(UserSession)
            .where(
                UserSession.id == actor.session_id,
                UserSession.user_id == live_user.id,
                UserSession.organisation_id == live_user.organisation_id,
            )
            .execution_options(populate_existing=True)
        )
        if is_pg:
            sess_stmt = sess_stmt.with_for_update(read=True)
        with session.no_autoflush:
            live_sess = session.scalar(sess_stmt)
        exp = ensure_utc(live_sess.expires_at) if live_sess else None
        if (
            live_sess is None
            or live_sess.revoked_at is not None
            or exp is None
            or exp <= now
            or is_session_idle_expired(live_sess, now, settings)
        ):
            session.rollback()
            _raise_invalid_session_401()

    with session.no_autoflush:
        live_pol = session.get(OrganisationMfaPolicy, live_user.organisation_id)
    try:
        _enforce_org_mfa_policy_if_required(
            session,
            settings,
            user=live_user,
            raw_policy_roles=(live_pol.require_mfa_roles_json if live_pol else None),
            session_id=actor.session_id if actor.auth_method == "session" else None,
        )
    except CatDomainError:
        session.rollback()
        raise

    return ActorContext(
        user_id=live_user.id,
        organisation_id=live_user.organisation_id,
        email=live_user.email,
        display_name=live_user.display_name,
        role=live_user.role,
        auth_method=actor.auth_method,
        session_id=actor.session_id,
    )


def require_roles(
    actor: ActorContext,
    allowed_roles: set[str] | frozenset[str] | tuple[str, ...],
    action_label: str,
) -> None:
    effective_allowed = set(allowed_roles)
    if "admin" in effective_allowed:
        effective_allowed.add("platform_admin")
    if actor.role not in effective_allowed:
        allowed_str = ", ".join(sorted(allowed_roles))
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' is not permitted to perform '{action_label}'. Required role: {allowed_str}.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint=f"Sign in as an authorized role ({allowed_str}) or request elevated access.",
            diagnostics={"actor_role": actor.role, "required_roles": sorted(allowed_roles), "action": action_label},
        )


def enforce_client_portal_boundary(actor: ActorContext, request_path: str) -> None:
    """Strictly confine 'client' accounts to sanitized Client Handover & authorized download routes."""
    if actor.role != "client":
        return
    clean_path = (request_path or "").rstrip("/") or "/"
    if (
        clean_path.startswith("/api/v1/auth/")
        or clean_path == "/api/v1/notifications"
        or clean_path.startswith("/api/v1/notifications/")
        or clean_path.startswith("/api/v1/handover/")
        or (clean_path.startswith("/api/v1/artifacts/") and clean_path.endswith("/download"))
        or (
            clean_path.startswith("/api/v1/delivery-packages/")
            and (clean_path.endswith("/download") or clean_path.endswith("/manifest"))
        )
    ):
        return
    raise CatDomainError(
        DiagnosticErrorCode.AUTHORIZATION_DENIED,
        "Client portal accounts can only access authorized Client Handover endpoints.",
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=403,
        recovery_hint="Use the Client Handover Workspace (/handover) to view and acknowledge authorized deliveries.",
        diagnostics={"actor_role": actor.role, "blocked_path": clean_path},
    )
