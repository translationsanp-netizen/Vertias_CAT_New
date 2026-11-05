"""Authentication and session-security audit service (P0-B WP-1).

Security invariants enforced by this module:
1. Domain-separated HMAC key derivation (`HMAC-SHA256` subkeys derived with explicit
   context labels) so pseudonymous `email_hmac` and `ip_hmac` digests never share a raw
   key with `user_sessions.token_hash` or with each other.
2. Never persists raw bearer tokens, passwords, password hashes, reset tokens, cookies,
   MFA/TOTP secrets, recovery codes, or unauthenticated raw email addresses.
3. Proxy IP headers (`CF-Connecting-IP`, `X-Forwarded-For`, `X-Real-IP`) are ignored
   unless `settings.trust_proxy_headers` is explicitly enabled (and `request.client.host`
   matches `settings.trusted_proxy_cidrs` when configured).
4. Client IP addresses are masked to `/24` (IPv4) or `/48` (IPv6) for admin display, and
   `User-Agent` headers have all control characters stripped and length bounded to 240 chars.
5. Admin audit queries enforce `organisation_id IS NOT NULL AND organisation_id == actor.organisation_id`
   so cross-organisation events and `NULL`-organisation unknown-email failed-login events
   are never exposed to tenant administrators or same-org `platform_admin` queries.

Architectural cryptographic constraint for subsequent P0-B work packages (WP-4 MFA):
- Pseudonymous `HMAC-SHA256` used here is one-way correlation hashing ONLY.
- When WP-4 introduces reversible storage for TOTP shared secrets, it MUST use a vetted
  authenticated-encryption construction (e.g., `cryptography` `AESGCM` or `Fernet`) with
  explicit key management and deployment startup validation — NEVER a homemade HMAC/hash
  stream cipher and NEVER an assumption that Python's `stdlib` provides AES-GCM.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import ipaddress
import re
from typing import Any

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import AuthSecurityEvent, User, utcnow

EMAIL_HMAC_DOMAIN = b"veritascat:p0b-wp1:security-audit:email-hmac:v1"
IP_HMAC_DOMAIN = b"veritascat:p0b-wp1:security-audit:ip-hmac:v1"

MAX_USER_AGENT_SUMMARY_LEN = 240
MAX_METADATA_KEYS = 32
MAX_METADATA_STRING_LEN = 512

VALID_SECURITY_OUTCOMES = frozenset({"success", "failure", "denied", "revoked"})

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_MULTI_SPACE_RE = re.compile(r"\s+")

_SENSITIVE_METADATA_KEYS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "current_password",
        "new_password",
        "reset_password",
        "password_hash",
        "token",
        "access_token",
        "refresh_token",
        "session_token",
        "raw_token",
        "token_hash",
        "reset_token",
        "secret",
        "session_secret",
        "security_audit_hmac_secret",
        "authorization",
        "bearer",
        "cookie",
        "set_cookie",
        "totp",
        "totp_secret",
        "mfa_secret",
        "recovery_code",
        "recovery_codes",
        "raw_email",
        "unauthenticated_email",
        "email",
    }
)


@dataclass(frozen=True)
class ClientRequestMetadata:
    ip_hmac: str | None
    ip_masked: str
    user_agent_summary: str


def _derive_audit_subkey(settings: Settings, domain_label: bytes) -> bytes:
    """Derive a dedicated 32-byte subkey separated from session-token hashing."""
    configured = settings.security_audit_hmac_secret.strip()
    root_secret = (configured if configured else settings.session_secret).encode("utf-8")
    return hmac.new(root_secret, domain_label, hashlib.sha256).digest()


def compute_email_hmac(email: str | None, settings: Settings) -> str | None:
    """Compute domain-separated HMAC-SHA256 for a normalized email address."""
    if not email:
        return None
    normalized = email.strip().lower()
    if not normalized:
        return None
    subkey = _derive_audit_subkey(settings, EMAIL_HMAC_DOMAIN)
    return hmac.new(subkey, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def _parse_ip(raw_ip: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw_ip:
        return None
    candidate = raw_ip.strip()
    if not candidate:
        return None
    # Handle bracketed IPv6 with port `[2001:db8::1]:443`
    if candidate.startswith("[") and "]" in candidate:
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1 and "." in candidate:
        # Handle IPv4:port `203.0.113.9:54321`
        host_part, port_part = candidate.rsplit(":", 1)
        if port_part.isdigit():
            candidate = host_part
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def compute_ip_hmac(raw_ip: str | None, settings: Settings) -> str | None:
    """Compute domain-separated HMAC-SHA256 for a validated canonical IP address."""
    parsed = _parse_ip(raw_ip)
    if parsed is None:
        return None
    subkey = _derive_audit_subkey(settings, IP_HMAC_DOMAIN)
    return hmac.new(subkey, parsed.compressed.encode("utf-8"), hashlib.sha256).hexdigest()


def mask_ip_address(raw_ip: str | None) -> str:
    """Mask IPv4 to `/24` and IPv6 to `/48`; return empty string for non-IP inputs."""
    parsed = _parse_ip(raw_ip)
    if parsed is None:
        return ""
    if isinstance(parsed, ipaddress.IPv4Address):
        net = ipaddress.ip_network(f"{parsed}/24", strict=False)
        return str(net)
    net6 = ipaddress.ip_network(f"{parsed}/48", strict=False)
    return str(net6)


def sanitize_user_agent(raw_user_agent: str | None) -> str:
    """Strip control characters and bound User-Agent summary length."""
    if not raw_user_agent:
        return ""
    cleaned = _CONTROL_CHARS_RE.sub(" ", raw_user_agent)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) > MAX_USER_AGENT_SUMMARY_LEN:
        return cleaned[:MAX_USER_AGENT_SUMMARY_LEN].rstrip()
    return cleaned


def _is_trusted_proxy_peer(peer_ip: str | None, settings: Settings) -> bool:
    if not settings.trust_proxy_headers:
        return False
    cidrs_raw = settings.trusted_proxy_cidrs.strip()
    if not cidrs_raw:
        return True
    parsed_peer = _parse_ip(peer_ip)
    if parsed_peer is None:
        return False
    for item in cidrs_raw.split(","):
        cidr = item.strip()
        if not cidr:
            continue
        try:
            net = ipaddress.ip_network(cidr, strict=False)
        except ValueError:
            continue
        if parsed_peer in net:
            return True
    return False


def extract_client_request_metadata(
    request: Request | None,
    settings: Settings,
) -> ClientRequestMetadata:
    """Extract masked IP, pseudonymous IP HMAC, and sanitized User-Agent from a request."""
    if request is None:
        return ClientRequestMetadata(ip_hmac=None, ip_masked="", user_agent_summary="")

    peer_host = request.client.host if request.client else None
    effective_ip = peer_host

    if _is_trusted_proxy_peer(peer_host, settings):
        cf_ip = request.headers.get("cf-connecting-ip", "").strip()
        xff = request.headers.get("x-forwarded-for", "").strip()
        x_real = request.headers.get("x-real-ip", "").strip()
        if _parse_ip(cf_ip) is not None:
            effective_ip = cf_ip
        elif xff:
            first_hop = xff.split(",", 1)[0].strip()
            if _parse_ip(first_hop) is not None:
                effective_ip = first_hop
        elif _parse_ip(x_real) is not None:
            effective_ip = x_real

    raw_ua = request.headers.get("user-agent", "")
    return ClientRequestMetadata(
        ip_hmac=compute_ip_hmac(effective_ip, settings),
        ip_masked=mask_ip_address(effective_ip),
        user_agent_summary=sanitize_user_agent(raw_ua),
    )


def _looks_like_secret_value(val: str) -> bool:
    stripped = val.strip()
    lower = stripped.lower()
    if stripped.startswith(("tmucat_", "scrypt$")):
        return True
    if lower.startswith("bearer "):
        return True
    return False


def _is_sensitive_key(key: str) -> bool:
    norm = re.sub(r"[^a-z0-9]+", "_", key.strip().lower()).strip("_")
    if norm in _SENSITIVE_METADATA_KEYS:
        return True
    for bad_suffix in ("_password", "_secret", "_token", "_cookie"):
        if norm.endswith(bad_suffix):
            return True
    return False


def sanitize_security_metadata(
    metadata: dict[str, Any] | None,
    *,
    _depth: int = 0,
) -> dict[str, Any]:
    """Recursively scrub secrets, credentials, raw tokens, and raw emails from audit metadata."""
    if not metadata or not isinstance(metadata, dict) or _depth > 3:
        return {}

    cleaned: dict[str, Any] = {}
    for idx, (raw_k, raw_v) in enumerate(metadata.items()):
        if idx >= MAX_METADATA_KEYS:
            break
        key = str(raw_k)[:64]
        if _is_sensitive_key(key):
            cleaned[key] = "[REDACTED]"
            continue
        if raw_v is None or isinstance(raw_v, (bool, int, float)):
            cleaned[key] = raw_v
        elif isinstance(raw_v, str):
            if _looks_like_secret_value(raw_v):
                cleaned[key] = "[REDACTED]"
            else:
                cleaned_str = _CONTROL_CHARS_RE.sub(" ", raw_v).strip()
                cleaned[key] = cleaned_str[:MAX_METADATA_STRING_LEN]
        elif isinstance(raw_v, dict):
            cleaned[key] = sanitize_security_metadata(raw_v, _depth=_depth + 1)
        elif isinstance(raw_v, (list, tuple)):
            safe_list: list[Any] = []
            for item in list(raw_v)[:25]:
                if item is None or isinstance(item, (bool, int, float)):
                    safe_list.append(item)
                elif isinstance(item, str):
                    safe_list.append(
                        "[REDACTED]"
                        if _looks_like_secret_value(item)
                        else _CONTROL_CHARS_RE.sub(" ", item).strip()[:MAX_METADATA_STRING_LEN]
                    )
                elif isinstance(item, dict):
                    safe_list.append(sanitize_security_metadata(item, _depth=_depth + 1))
            cleaned[key] = safe_list
        else:
            cleaned[key] = str(raw_v)[:MAX_METADATA_STRING_LEN]
    return cleaned


def record_auth_security_event(
    session: Session,
    settings: Settings,
    *,
    event_type: str,
    outcome: str,
    organisation_id: str | None,
    user_id: str | None = None,
    actor_id: str | None = None,
    session_id: str | None = None,
    email_for_hmac: str | None = None,
    request: Request | None = None,
    client_meta: ClientRequestMetadata | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuthSecurityEvent:
    """Append an `AuthSecurityEvent` to the caller's database transaction and flush."""
    if outcome not in VALID_SECURITY_OUTCOMES:
        raise ValueError(f"Unsupported security audit outcome '{outcome}'.")
    resolved_meta = client_meta or extract_client_request_metadata(request, settings)
    row = AuthSecurityEvent(
        organisation_id=organisation_id,
        user_id=user_id,
        actor_id=actor_id,
        session_id=session_id,
        event_type=event_type.strip()[:64],
        outcome=outcome,
        email_hmac=compute_email_hmac(email_for_hmac, settings),
        ip_hmac=resolved_meta.ip_hmac,
        ip_masked=resolved_meta.ip_masked,
        user_agent_summary=resolved_meta.user_agent_summary,
        metadata_json=sanitize_security_metadata(metadata),
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row


def query_org_security_audit_events(
    session: Session,
    *,
    organisation_id: str,
    event_type: str | None = None,
    outcome: str | None = None,
    user_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Return bounded, strictly same-organisation security audit events (`NULL` org excluded)."""
    safe_limit = max(1, min(int(limit), 200))
    safe_offset = max(0, int(offset))

    predicates = [
        AuthSecurityEvent.organisation_id.is_not(None),
        AuthSecurityEvent.organisation_id == organisation_id,
    ]
    if event_type:
        predicates.append(AuthSecurityEvent.event_type == event_type.strip())
    if outcome:
        predicates.append(AuthSecurityEvent.outcome == outcome.strip().lower())
    if user_id:
        predicates.append(AuthSecurityEvent.user_id == user_id.strip())

    total = int(
        session.scalar(select(func.count(AuthSecurityEvent.id)).where(*predicates)) or 0
    )
    rows = session.scalars(
        select(AuthSecurityEvent)
        .where(*predicates)
        .order_by(AuthSecurityEvent.created_at.desc(), AuthSecurityEvent.id.desc())
        .limit(safe_limit)
        .offset(safe_offset)
    ).all()

    referenced_user_ids = {
        uid
        for r in rows
        for uid in (r.user_id, r.actor_id)
        if uid is not None
    }
    users_by_id: dict[str, User] = {}
    if referenced_user_ids:
        for u in session.scalars(
            select(User).where(
                User.organisation_id == organisation_id,
                User.id.in_(referenced_user_ids),
            )
        ).all():
            users_by_id[u.id] = u

    items: list[dict[str, Any]] = []
    for r in rows:
        subj = users_by_id.get(r.user_id or "")
        act = users_by_id.get(r.actor_id or "")
        items.append(
            {
                "id": r.id,
                "organisation_id": r.organisation_id,
                "event_type": r.event_type,
                "outcome": r.outcome,
                "user_id": r.user_id,
                "user_display_name": subj.display_name if subj else None,
                "user_email": subj.email if subj else None,
                "actor_id": r.actor_id,
                "actor_display_name": act.display_name if act else None,
                "actor_role": act.role if act else None,
                "session_id": r.session_id,
                "email_hmac": r.email_hmac,
                "ip_hmac": r.ip_hmac,
                "ip_masked": r.ip_masked,
                "user_agent_summary": r.user_agent_summary,
                "metadata": r.metadata_json or {},
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )

    return {
        "items": items,
        "total": total,
        "limit": safe_limit,
        "offset": safe_offset,
    }
