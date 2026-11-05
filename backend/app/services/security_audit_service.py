"""Authentication and session-security audit service (P0-B WP-1).

Security invariants enforced by this module:
1. Domain-separated HMAC key derivation (`HMAC-SHA256` subkeys derived with explicit
   context labels) so pseudonymous `email_hmac` and `ip_hmac` digests never share a raw
   key with `user_sessions.token_hash` or with each other.
2. Never persists raw bearer tokens, passwords, password hashes, reset tokens, cookies,
   MFA/TOTP secrets, recovery codes, or unauthenticated raw email addresses.
3. Proxy IP headers (`CF-Connecting-IP`, `X-Forwarded-For`, `X-Real-IP`) are ignored
   unless `settings.trust_proxy_headers` is explicitly enabled AND `request.client.host`
   matches a validated network in `settings.trusted_proxy_cidrs`.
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
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
import enum
import hashlib
import hmac
import ipaddress
import math
import re
from typing import Any
import uuid

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import AuthSecurityEvent, User, utcnow

EMAIL_HMAC_DOMAIN = b"veritascat:p0b-wp1:security-audit:email-hmac:v1"
IP_HMAC_DOMAIN = b"veritascat:p0b-wp1:security-audit:ip-hmac:v1"

MAX_USER_AGENT_SUMMARY_LEN = 240
MAX_METADATA_DEPTH = 3
MAX_METADATA_KEYS = 32
MAX_METADATA_LIST_ITEMS = 25
MAX_METADATA_STRING_LEN = 512
MAX_METADATA_SCAN_LEN = 4096

VALID_SECURITY_OUTCOMES = frozenset({"success", "failure", "denied", "revoked"})

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_MULTI_SPACE_RE = re.compile(r"\s+")
_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])")

# Credential, token, header, hash, DSN, MFA URI, and email patterns scrubbed from string values
_OTPAUTH_URI_RE = re.compile(r"(?i)\botpauth://[^\s,;'\"><\])]+")
_URI_USERINFO_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.\-]*://)[^/\s:@]+:[^@\s/]+@")
_JWT_LIKE_RE = re.compile(
    r"\beyJ[A-Za-z0-9_\-=]{4,}\.[A-Za-z0-9_\-=]{4,}(?:\.[A-Za-z0-9_\-=]*)*"
)
_TMUCAT_TOKEN_RE = re.compile(r"\btmucat_[A-Za-z0-9_\-]+")
_PASSWORD_HASH_RE = re.compile(
    r"(?:\bscrypt\$[^\s,;'\"><\])]+"
    r"|\$argon2(?:id|i|d)\$[^\s,;'\"><\])]+"
    r"|\$2[abxy]\$\d{2}\$[./A-Za-z0-9]{20,}"
    r"|\bpbkdf2_[a-z0-9_]+\$[^\s,;'\"><\])]+)",
    re.IGNORECASE,
)
_INLINE_AUTH_HEADER_RE = re.compile(
    r"(?i)\b(?:authorization|set-cookie|cookie)\s*[:=]\s*"
    r"(?:(?:bearer|basic|digest|token)\s+)?[^\s,;'\"><\])]{3,}"
)
_BEARER_BASIC_RE = re.compile(
    r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=\-:]{4,}"
)
_INLINE_SECRET_KV_RE = re.compile(
    r"(?i)\b(?:password|passwords|passwd|pwd|passphrase|current_password|new_password"
    r"|reset_password|password_hash|reset_token|reset_tokens|access_token|access_tokens"
    r"|refresh_token|refresh_tokens|session_token|id_token|csrf_token|token|tokens"
    r"|client_secret|session_secret|mfa_secret|totp_secret|secret|secrets"
    r"|api_key|api_keys|apikey|private_key|recovery_code|recovery_codes"
    r"|backup_code|backup_codes|totp|otp)\s*[=:]\s*['\"]?[^\s&;,'\"\])>]+['\"]?"
)
_EMAIL_ADDRESS_RE = re.compile(
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,63}"
)

_SENSITIVE_METADATA_KEYS = frozenset(
    {
        "password",
        "passwords",
        "passwd",
        "passwds",
        "pwd",
        "pwds",
        "passphrase",
        "passphrases",
        "current_password",
        "new_password",
        "reset_password",
        "password_hash",
        "password_hashes",
        "hash",
        "hashes",
        "token",
        "tokens",
        "access_token",
        "access_tokens",
        "refresh_token",
        "refresh_tokens",
        "session_token",
        "session_tokens",
        "id_token",
        "id_tokens",
        "csrf_token",
        "csrf_tokens",
        "raw_token",
        "raw_tokens",
        "token_hash",
        "token_hashes",
        "reset_token",
        "reset_tokens",
        "jwt",
        "jwts",
        "secret",
        "secrets",
        "client_secret",
        "client_secrets",
        "session_secret",
        "security_audit_hmac_secret",
        "api_key",
        "api_keys",
        "apikey",
        "apikeys",
        "private_key",
        "private_keys",
        "signing_key",
        "signing_keys",
        "encryption_key",
        "encryption_keys",
        "credential",
        "credentials",
        "authorization",
        "authorizations",
        "authorization_header",
        "authorization_headers",
        "auth_header",
        "auth_headers",
        "bearer",
        "bearers",
        "cookie",
        "cookies",
        "set_cookie",
        "set_cookies",
        "totp",
        "totps",
        "otp",
        "otps",
        "totp_secret",
        "totp_secrets",
        "mfa_secret",
        "mfa_secrets",
        "mfa_code",
        "mfa_codes",
        "recovery_code",
        "recovery_codes",
        "backup_code",
        "backup_codes",
        "raw_email",
        "raw_emails",
        "unauthenticated_email",
        "unauthenticated_emails",
        "email",
        "emails",
        "user_email",
        "user_emails",
        "target_email",
        "target_emails",
        "recipient_email",
        "recipient_emails",
    }
)

_SENSITIVE_KEY_SUFFIXES = (
    "_password",
    "_passwords",
    "_passwd",
    "_pwd",
    "_passphrase",
    "_secret",
    "_secrets",
    "_token",
    "_tokens",
    "_jwt",
    "_jwts",
    "_cookie",
    "_cookies",
    "_apikey",
    "_api_key",
    "_api_keys",
    "_private_key",
    "_private_keys",
    "_credential",
    "_credentials",
    "_recovery_code",
    "_recovery_codes",
    "_backup_code",
    "_backup_codes",
    "_totp",
    "_otp",
    "_email",
    "_emails",
    "_password_hash",
    "_token_hash",
    "_auth_header",
    "_authorization",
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
    if not candidate or "%" in candidate:
        return None
    # Handle bracketed IPv6 with port `[2001:db8::1]:443`
    if candidate.startswith("[") and "]" in candidate:
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1 and "." in candidate:
        # Handle IPv4:port `203.0.113.9:54321`
        host_part, port_part = candidate.rsplit(":", 1)
        if port_part.isdigit():
            candidate = host_part
    if "%" in candidate:
        return None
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


def _peer_in_network(
    peer: ipaddress.IPv4Address | ipaddress.IPv6Address,
    net: ipaddress.IPv4Network | ipaddress.IPv6Network,
) -> bool:
    if peer.version == net.version and peer in net:
        return True
    if isinstance(peer, ipaddress.IPv6Address) and peer.ipv4_mapped is not None:
        if net.version == 4 and peer.ipv4_mapped in net:
            return True
    return False


def _is_trusted_proxy_peer(peer_ip: str | None, settings: Settings) -> bool:
    if not settings.trust_proxy_headers:
        return False
    networks = settings.parsed_trusted_proxy_networks()
    if not networks:
        return False
    parsed_peer = _parse_ip(peer_ip)
    if parsed_peer is None:
        return False
    return any(_peer_in_network(parsed_peer, net) for net in networks)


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


def _normalize_metadata_key(key: str) -> str:
    decamel = _CAMEL_BOUNDARY_RE.sub(r"\1_\2", key[:128].strip())
    return re.sub(r"[^a-z0-9]+", "_", decamel.lower()).strip("_")


def _is_sensitive_key(key: str) -> bool:
    norm = _normalize_metadata_key(key)
    if not norm:
        return False
    if norm in _SENSITIVE_METADATA_KEYS:
        return True
    return any(norm.endswith(sfx) for sfx in _SENSITIVE_KEY_SUFFIXES)


def _looks_like_whole_secret_value(val: str) -> bool:
    stripped = val.strip()
    if not stripped:
        return False
    lower = stripped.lower()
    if stripped.startswith(("tmucat_", "scrypt$", "$argon2", "$2a$", "$2b$", "$2y$", "pbkdf2_")):
        return True
    if lower.startswith(("bearer ", "basic ", "otpauth://")):
        return True
    if _JWT_LIKE_RE.fullmatch(stripped):
        return True
    if _EMAIL_ADDRESS_RE.fullmatch(stripped):
        return True
    return False


def _sanitize_metadata_string(raw_val: str) -> str:
    """Scrub secrets, tokens, JWTs, headers, DSN credentials, and raw emails from a bounded string."""
    bounded = raw_val[:MAX_METADATA_SCAN_LEN]
    cleaned = _CONTROL_CHARS_RE.sub(" ", bounded)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        return ""
    if _looks_like_whole_secret_value(cleaned):
        return "[REDACTED]"

    cleaned = _OTPAUTH_URI_RE.sub("[REDACTED]", cleaned)
    cleaned = _URI_USERINFO_RE.sub(r"\1[REDACTED]@", cleaned)
    cleaned = _JWT_LIKE_RE.sub("[REDACTED]", cleaned)
    cleaned = _TMUCAT_TOKEN_RE.sub("[REDACTED]", cleaned)
    cleaned = _PASSWORD_HASH_RE.sub("[REDACTED]", cleaned)
    cleaned = _INLINE_AUTH_HEADER_RE.sub("[REDACTED]", cleaned)
    cleaned = _BEARER_BASIC_RE.sub("[REDACTED]", cleaned)
    cleaned = _INLINE_SECRET_KV_RE.sub("[REDACTED]", cleaned)
    cleaned = _EMAIL_ADDRESS_RE.sub("[REDACTED]", cleaned)
    return cleaned[:MAX_METADATA_STRING_LEN]


def _safe_key_label(raw_key: Any) -> str:
    if isinstance(raw_key, str):
        base = raw_key
    elif isinstance(raw_key, enum.Enum):
        base = str(raw_key.name)
    elif isinstance(raw_key, (int, float, bool)) or raw_key is None:
        base = str(raw_key)
    elif isinstance(raw_key, uuid.UUID):
        base = str(raw_key)
    else:
        return f"key_{type(raw_key).__name__[:32]}"
    cleaned = _CONTROL_CHARS_RE.sub(" ", base[:128]).strip()
    if not cleaned:
        return "empty_key"
    return cleaned[:64]


def _sanitize_metadata_value(raw_v: Any, *, _depth: int) -> Any:
    if _depth > MAX_METADATA_DEPTH:
        return "[MAX_DEPTH_EXCEEDED]"
    if raw_v is None or isinstance(raw_v, (bool, int)):
        return raw_v
    if isinstance(raw_v, float):
        return raw_v if math.isfinite(raw_v) else None
    if isinstance(raw_v, str):
        return _sanitize_metadata_string(raw_v)
    if isinstance(raw_v, (bytes, bytearray, memoryview)):
        return "[REDACTED_BYTES]"
    if isinstance(raw_v, enum.Enum):
        return _sanitize_metadata_value(raw_v.value, _depth=_depth + 1)
    if isinstance(raw_v, (datetime, date)):
        return raw_v.isoformat()
    if isinstance(
        raw_v,
        (
            uuid.UUID,
            ipaddress.IPv4Address,
            ipaddress.IPv6Address,
            ipaddress.IPv4Network,
            ipaddress.IPv6Network,
        ),
    ):
        return str(raw_v)
    if isinstance(raw_v, BaseException):
        exc_type = type(raw_v).__name__[:64]
        try:
            raw_msg = str(raw_v)
        except Exception:
            return f"{exc_type}: [UNREPRESENTABLE_EXCEPTION]"
        safe_msg = _sanitize_metadata_string(raw_msg)
        combined = f"{exc_type}: {safe_msg}" if safe_msg else exc_type
        return combined[:MAX_METADATA_STRING_LEN]
    if isinstance(raw_v, Mapping):
        if _depth >= MAX_METADATA_DEPTH:
            return "[MAX_DEPTH_EXCEEDED]"
        return sanitize_security_metadata(raw_v, _depth=_depth + 1)
    if isinstance(raw_v, (list, tuple, set, frozenset)):
        if _depth >= MAX_METADATA_DEPTH:
            return ["[MAX_DEPTH_EXCEEDED]"]
        items_iter = (
            sorted(raw_v, key=lambda x: (type(x).__name__, str(x) if isinstance(x, (str, int, float, bool)) else ""))
            if isinstance(raw_v, (set, frozenset))
            else list(raw_v)
        )
        return [
            _sanitize_metadata_value(item, _depth=_depth + 1)
            for item in items_iter[:MAX_METADATA_LIST_ITEMS]
        ]
    # Never call `str()` or `repr()` on arbitrary unknown objects (ORM models, Settings, Request, wrappers).
    return f"[REDACTED_OBJECT:{type(raw_v).__name__[:64]}]"


def sanitize_security_metadata(
    metadata: Mapping[str, Any] | None,
    *,
    _depth: int = 0,
) -> dict[str, Any]:
    """Recursively scrub secrets, credentials, raw tokens, and raw emails from audit metadata."""
    if not metadata or not isinstance(metadata, Mapping) or _depth > MAX_METADATA_DEPTH:
        return {}

    cleaned: dict[str, Any] = {}
    for idx, (raw_k, raw_v) in enumerate(metadata.items()):
        if idx >= MAX_METADATA_KEYS:
            break
        raw_key_for_sensitivity = raw_k if isinstance(raw_k, str) else _safe_key_label(raw_k)
        key = _safe_key_label(raw_k)
        if _is_sensitive_key(raw_key_for_sensitivity):
            cleaned[key] = "[REDACTED]"
            continue
        # Scrub email/token patterns if someone embedded a credential inside the key string itself
        safe_key = _sanitize_metadata_string(key)[:64] or "redacted_key"
        cleaned[safe_key] = _sanitize_metadata_value(raw_v, _depth=_depth)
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
