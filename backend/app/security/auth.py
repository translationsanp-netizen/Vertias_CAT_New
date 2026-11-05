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

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import User, UserSession, ensure_utc, utcnow
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=bytes.fromhex(salt),
        n=2**13,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt$8192$8$1${salt}${derived.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    try:
        _, n_s, r_s, p_s, salt_hex, expected_hex = stored_hash.split("$", 5)
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=32,
        )
        return hmac.compare_digest(derived.hex(), expected_hex)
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
        user_agent_summary=(user_agent_summary or "")[:255],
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
    """Atomically revoke all active sessions for a user in an organisation."""
    stmt = update(UserSession).where(
        UserSession.organisation_id == organisation_id,
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None),
    )
    if exclude_session_id is not None:
        stmt = stmt.where(UserSession.id != exclude_session_id)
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
) -> bool:
    """Persist `last_active_at` only when throttle interval has elapsed and session is unrevoked.

    Returns `False` if a concurrent transaction revoked (or deleted) the session row before
    the conditional `UPDATE ... WHERE id = :id AND revoked_at IS NULL` executed.
    """
    last_act = ensure_utc(sess_row.last_active_at) or ensure_utc(sess_row.created_at) or now
    throttle_s = max(1, settings.session_activity_touch_interval_seconds)
    if (now - last_act).total_seconds() < throttle_s:
        return True

    res = session.execute(
        update(UserSession)
        .where(
            UserSession.id == sess_row.id,
            UserSession.revoked_at.is_(None),
        )
        .values(last_active_at=now)
        .execution_options(synchronize_session=False)
    )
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


def resolve_actor(
    session: Session,
    settings: Settings,
    actor_header: str | None = None,
    authorization_header: str | None = None,
) -> ActorContext:
    bearer = extract_bearer_token(authorization_header)
    if bearer:
        token_hash = _hash_session_token(bearer, settings.session_secret)
        sess_row = session.scalar(
            select(UserSession).where(UserSession.token_hash == token_hash)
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

        user = session.get(User, sess_row.user_id)
        if user is None or not user.is_active:
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Account is inactive or no longer exists.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=403,
                recovery_hint="Contact a workspace administrator to reactivate your account.",
            )

        if not touch_session_activity_if_due(
            session,
            sess_row=sess_row,
            now=now,
            settings=settings,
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

    is_prod = settings.environment.lower().startswith(("prod", "vercel-production"))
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
    user = session.get(User, target_user_id)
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
    return ActorContext(
        user_id=user.id,
        organisation_id=user.organisation_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        auth_method=auth_method,
        session_id=None,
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
