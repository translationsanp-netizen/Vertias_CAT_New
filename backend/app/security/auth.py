"""Enterprise session authentication, password hashing, and server-side RBAC.

Implements Directive Area K, Area N and Report §4.2, §20.3, §24.1:
- Password hashing using Python stdlib `hashlib.scrypt` with per-password random salt
- Revocable database-backed Bearer sessions (`user_sessions` storing SHA-256 of secret token)
- Server-side `require_roles(...)` authorization checks returning structured 403 diagnostics
- Clean isolation between production session enforcement and standalone developer/test mode
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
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


def create_user_session(session: Session, user: User, settings: Settings) -> tuple[str, UserSession]:
    raw_token = f"tmucat_{secrets.token_urlsafe(32)}"
    token_hash = _hash_session_token(raw_token, settings.session_secret)
    expires_at = utcnow() + timedelta(hours=max(1, settings.session_ttl_hours))
    row = UserSession(
        organisation_id=user.organisation_id,
        user_id=user.id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    session.add(row)
    session.flush()
    return raw_token, row


def revoke_session_by_token(session: Session, raw_token: str, settings: Settings) -> bool:
    token_hash = _hash_session_token(raw_token, settings.session_secret)
    row = session.scalar(
        select(UserSession).where(
            UserSession.token_hash == token_hash,
            UserSession.revoked_at.is_(None),
        )
    )
    if row is None:
        return False
    row.revoked_at = utcnow()
    session.flush()
    return True


@dataclass(frozen=True)
class ActorContext:
    user_id: str
    organisation_id: str
    email: str
    display_name: str
    role: str  # admin | pm | translator | reviewer
    auth_method: str = "dev_header"  # session | dev_header | default_standalone


def extract_bearer_token(authorization_header: str | None) -> str | None:
    if not authorization_header:
        return None
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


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
        if sess_row is None or sess_row.revoked_at is not None or (exp and exp <= now):
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Session token is invalid, expired, or revoked. Please sign in again.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=401,
                recovery_hint="Sign in with valid workspace credentials to obtain a fresh session.",
            )
        user = session.get(User, sess_row.user_id)
        if user is None or not user.is_active:
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Account is inactive or no longer exists.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=403,
                recovery_hint="Contact a workspace administrator to reactivate your account.",
            )
        return ActorContext(
            user_id=user.id,
            organisation_id=user.organisation_id,
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            auth_method="session",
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
