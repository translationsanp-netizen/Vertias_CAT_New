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

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
import enum
import hashlib
import hmac
import ipaddress
import itertools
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

_QUOTED_SECRET_VALUE_CORE = (
    r'"(?:\\.|[^"\\])*"'
    r"|'(?:\\.|[^'\\])*'"
    r'|"(?:\\.|[^"\\])*$'
    r"|'(?:\\.|[^'\\])*$"
)

# Credential, PEM key, token, header, hash, DSN, MFA URI, and email patterns scrubbed from strings
_PEM_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 _\-]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 _\-]*PRIVATE KEY-----|$)",
    re.IGNORECASE,
)
_OTPAUTH_URI_RE = re.compile(r"(?i)\botpauth://[^\s,;'\"><\])]+")
_RESET_PASSWORD_URL_RE = re.compile(
    r"(?i)\bhttps?://[^\s,;'\"><\])]*(?:reset-password|password-reset)[^\s,;'\"><\])]*"
)
_QUOTED_URI_USERINFO_RE = re.compile(
    r'(["\'])([a-zA-Z][a-zA-Z0-9+.\-]*://)[^/"\'@:]*:[^@/"\']+@([^"\']*)\1'
)
_URI_USERINFO_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.\-]*://)[^/\s:@]*:[^@\s/]+@")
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
    r"(?i)\b(?:authorization|set-cookie|cookie)['\"]?\s*[:=]\s*"
    r"(?:(?:bearer|basic|digest|token)\s+)?"
    rf"(?:{_QUOTED_SECRET_VALUE_CORE}|[^\s,;'\"><\])]{{3,}})"
)
_BEARER_BASIC_RE = re.compile(
    rf"(?i)\b(?:bearer|basic)\s+(?:{_QUOTED_SECRET_VALUE_CORE}|[A-Za-z0-9._~+/=\-:]{{4,}})"
)
_INLINE_SECRET_KV_RE = re.compile(
    r"(?i)\b(?:password|passwords|passwd|pwd|passphrase|current_password|new_password"
    r"|reset_password|password_hash|passwordhash|reset_token|reset_tokens|resettoken"
    r"|access_token|access_tokens|accesstoken|refresh_token|refresh_tokens|refreshtoken"
    r"|session_token|sessiontoken|id_token|idtoken|csrf_token|csrftoken|auth_token|authtoken"
    r"|bearer_token|bearertoken|token|tokens|client_secret|clientsecret|session_secret|sessionsecret"
    r"|mfa_secret|mfasecret|totp_secret|totpsecret|secret|secrets|api_key|api_keys|apikey"
    r"|private_key|privatekey|recovery_code|recovery_codes|recoverycode|backup_code|backup_codes"
    r"|backupcode|credentials?|dsn|database_url|db_url|totp|otp)['\"]?\s*[=:]\s*"
    rf"(?:{_QUOTED_SECRET_VALUE_CORE}|[^\s&;,'\"\])>]+)"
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
        "token_hmac",
        "token_hmacs",
        "token_digest",
        "token_digests",
        "reset_token",
        "reset_tokens",
        "reset_url",
        "reset_urls",
        "reset_link",
        "reset_links",
        "smtp_password",
        "password_reset_hmac_secret",
        "password_reset_outbox_secret",
        "outbox_secret",
        "envelope_ciphertext",
        "envelope_nonce",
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
        "totp_code",
        "totp_codes",
        "mfa_secret",
        "mfa_secrets",
        "mfa_code",
        "mfa_codes",
        "code",
        "verification_code",
        "otpauth_uri",
        "provisioning_uri",
        "qr_svg",
        "qr_code",
        "challenge_token",
        "challenge_hmac",
        "step_up_token",
        "secret_ciphertext",
        "secret_nonce",
        "code_hmac",
        "mfa_encryption_keys",
        "mfa_hmac_secret",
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
    "_token_hmac",
    "_token_digest",
    "_reset_url",
    "_reset_link",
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


def sanitize_user_agent(raw_user_agent: Any) -> str:
    """Sanitize, redact embedded secrets/PII, strip control chars, and bound User-Agent summary.

    Reuses `_sanitize_metadata_string` (`WP1-F05-A`) so emails, Bearer/Basic authorization
    credentials, JWTs, `tmucat_` session tokens, password hashes, inline secret key/value
    pairs, MFA `otpauth://` URIs, PEM blocks, and DSN credentials are scrubbed consistently
    while retaining non-sensitive browser/client identification and enforcing `<= 240` chars.
    Fails closed (`"[REDACTED_USER_AGENT]"`) without logging or invoking custom formatting on
    unexpected types or internal errors.
    """
    try:
        if raw_user_agent is None:
            return ""
        if type(raw_user_agent) is not str:
            return "[REDACTED_USER_AGENT]"
        if not raw_user_agent:
            return ""
        cleaned = _sanitize_metadata_string(
            raw_user_agent,
            max_output_len=MAX_USER_AGENT_SUMMARY_LEN,
        )
        return cleaned[:MAX_USER_AGENT_SUMMARY_LEN].rstrip()
    except BaseException:
        # Fail closed: never propagate, log, or store raw unsanitized User-Agent input.
        return "[REDACTED_USER_AGENT]"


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


def resolve_effective_client_ip(
    request: Request | None,
    settings: Settings,
) -> str | None:
    """Resolve the canonical validated client IP (`compressed` string) using WP-1 proxy-trust rules.

    Forwarded headers (`CF-Connecting-IP`, `X-Forwarded-For`, `X-Real-IP`) are ignored unless
    `settings.trust_proxy_headers` is enabled AND `request.client.host` matches a validated
    network in `settings.trusted_proxy_cidrs`. Returns `None` when no valid IPv4/IPv6 peer exists.
    """
    if request is None:
        return None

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

    parsed = _parse_ip(effective_ip)
    return parsed.compressed if parsed is not None else None


def extract_client_request_metadata(
    request: Request | None,
    settings: Settings,
) -> ClientRequestMetadata:
    """Extract masked IP, pseudonymous IP HMAC, and sanitized User-Agent from a request."""
    if request is None:
        return ClientRequestMetadata(ip_hmac=None, ip_masked="", user_agent_summary="")

    canonical_ip = resolve_effective_client_ip(request, settings)
    raw_ua = request.headers.get("user-agent", "")
    return ClientRequestMetadata(
        ip_hmac=compute_ip_hmac(canonical_ip, settings),
        ip_masked=mask_ip_address(canonical_ip),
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


def _sanitize_metadata_string(
    raw_val: str,
    *,
    max_output_len: int = MAX_METADATA_STRING_LEN,
) -> str:
    """Scrub secrets, PEM keys, tokens, JWTs, headers, DSN credentials, and raw emails."""
    bounded = raw_val[:MAX_METADATA_SCAN_LEN]
    bounded = _PEM_PRIVATE_KEY_RE.sub("[REDACTED]", bounded)
    cleaned = _CONTROL_CHARS_RE.sub(" ", bounded)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        return ""
    if _looks_like_whole_secret_value(cleaned):
        return "[REDACTED]"

    cleaned = _OTPAUTH_URI_RE.sub("[REDACTED]", cleaned)
    cleaned = _RESET_PASSWORD_URL_RE.sub("[REDACTED]", cleaned)
    cleaned = _QUOTED_URI_USERINFO_RE.sub(r"\1\2[REDACTED]@\3\1", cleaned)
    cleaned = _URI_USERINFO_RE.sub(r"\1[REDACTED]@", cleaned)
    cleaned = _JWT_LIKE_RE.sub("[REDACTED]", cleaned)
    cleaned = _TMUCAT_TOKEN_RE.sub("[REDACTED]", cleaned)
    cleaned = _PASSWORD_HASH_RE.sub("[REDACTED]", cleaned)
    cleaned = _INLINE_AUTH_HEADER_RE.sub("[REDACTED]", cleaned)
    cleaned = _BEARER_BASIC_RE.sub("[REDACTED]", cleaned)
    cleaned = _INLINE_SECRET_KV_RE.sub("[REDACTED]", cleaned)
    cleaned = _EMAIL_ADDRESS_RE.sub("[REDACTED]", cleaned)
    return cleaned[:max_output_len]


def _safe_type_identifier(obj: Any, *, fallback: str = "Object") -> str:
    """Read a controlled class name from `type` without invoking object descriptors or formatting."""
    try:
        raw_name = type.__getattribute__(type(obj), "__name__")
    except BaseException:
        return fallback
    if type(raw_name) is not str:
        return fallback
    safe = re.sub(r"[^A-Za-z0-9_.]", "", raw_name)[:64]
    return safe or fallback


def _safe_key_label(raw_key: Any) -> str:
    if type(raw_key) is str:
        base = raw_key
    elif isinstance(raw_key, enum.Enum):
        try:
            enum_name = object.__getattribute__(raw_key, "_name_")
        except BaseException:
            enum_name = None
        base = enum_name if type(enum_name) is str else _safe_type_identifier(raw_key, fallback="Enum")
    elif raw_key is None or type(raw_key) in (int, float, bool):
        base = str(raw_key)
    elif type(raw_key) is uuid.UUID:
        base = str(raw_key)
    else:
        return f"key_{_safe_type_identifier(raw_key, fallback='Object')[:32]}"
    cleaned = _CONTROL_CHARS_RE.sub(" ", base[:128]).strip()
    if not cleaned:
        return "empty_key"
    return cleaned[:64]


def _sanitize_exception_object(exc: BaseException) -> str:
    """Format an exception safely without calling `__str__`, `__repr__`, or custom properties.

    Reads the C-level `BaseException.args` tuple directly via `BaseException.args.__get__`,
    ignoring custom `__str__`/`__repr__`/`__format__`, overridden `args` properties, custom
    `__getattribute__`, and arbitrary instance attributes (`__dict__`). Only an exact built-in
    `str` in `args[0]` is sanitized and included; non-string or unextractable payloads are
    replaced with a fixed redaction marker.
    """
    exc_type = _safe_type_identifier(exc, fallback="Exception")
    try:
        raw_args = BaseException.args.__get__(exc, type(exc))
    except BaseException:
        return f"{exc_type}: [REDACTED_EXCEPTION_MESSAGE]"
    if type(raw_args) is not tuple:
        return f"{exc_type}: [REDACTED_EXCEPTION_MESSAGE]"
    if len(raw_args) == 0:
        return exc_type
    first_arg = raw_args[0]
    if type(first_arg) is not str:
        return f"{exc_type}: [REDACTED_EXCEPTION_MESSAGE]"
    safe_msg = _sanitize_metadata_string(first_arg)
    if not safe_msg:
        return exc_type
    return f"{exc_type}: {safe_msg}"[:MAX_METADATA_STRING_LEN]


def _sanitize_metadata_value(raw_v: Any, *, _depth: int) -> Any:
    if _depth > MAX_METADATA_DEPTH:
        return "[MAX_DEPTH_EXCEEDED]"
    val_cls = type(raw_v)
    if raw_v is None or val_cls is bool or val_cls is int:
        return raw_v
    if val_cls is float:
        return raw_v if math.isfinite(raw_v) else None
    if val_cls is str:
        return _sanitize_metadata_string(raw_v)
    if issubclass(val_cls, BaseException):
        return _sanitize_exception_object(raw_v)
    if issubclass(val_cls, (bytes, bytearray, memoryview)):
        return "[REDACTED_BYTES]"
    if issubclass(val_cls, enum.Enum):
        try:
            enum_val = object.__getattribute__(raw_v, "_value_")
        except BaseException:
            return f"[REDACTED_OBJECT:{_safe_type_identifier(raw_v, fallback='Enum')}]"
        return _sanitize_metadata_value(enum_val, _depth=_depth + 1)
    if val_cls in (datetime, date):
        return raw_v.isoformat()
    if val_cls in (
        uuid.UUID,
        ipaddress.IPv4Address,
        ipaddress.IPv6Address,
        ipaddress.IPv4Network,
        ipaddress.IPv6Network,
    ):
        return str(raw_v)
    if issubclass(val_cls, Mapping):
        if _depth >= MAX_METADATA_DEPTH:
            return "[MAX_DEPTH_EXCEEDED]"
        return _sanitize_metadata_mapping(raw_v, _depth=_depth + 1)
    if val_cls in (list, tuple, set, frozenset):
        if _depth >= MAX_METADATA_DEPTH:
            return ["[MAX_DEPTH_EXCEEDED]"]
        bounded_items = list(itertools.islice(raw_v, MAX_METADATA_LIST_ITEMS))
        if val_cls in (set, frozenset) and all(
            type(x) in (str, int, bool) for x in bounded_items
        ):
            bounded_items.sort(key=lambda x: (type(x).__name__, x))
        return [
            _sanitize_metadata_value(item, _depth=_depth + 1)
            for item in bounded_items
        ]
    # Never call `str()`, `repr()`, or `__getattribute__` on arbitrary unknown objects or subclasses.
    return f"[REDACTED_OBJECT:{_safe_type_identifier(raw_v)}]"


def _sanitize_metadata_mapping(
    metadata: Mapping[str, Any],
    *,
    _depth: int,
) -> dict[str, Any]:
    if _depth > MAX_METADATA_DEPTH:
        return {}
    cleaned: dict[str, Any] = {}
    for idx, (raw_k, raw_v) in enumerate(itertools.islice(metadata.items(), MAX_METADATA_KEYS)):
        if idx >= MAX_METADATA_KEYS:
            break
        raw_key_for_sensitivity = raw_k if type(raw_k) is str else _safe_key_label(raw_k)
        key = _safe_key_label(raw_k)
        if _is_sensitive_key(raw_key_for_sensitivity):
            cleaned[key] = "[REDACTED]"
            continue
        # Scrub email/token patterns if someone embedded a credential inside the key string itself
        safe_key = _sanitize_metadata_string(key)[:64] or "redacted_key"
        cleaned[safe_key] = _sanitize_metadata_value(raw_v, _depth=_depth)
    return cleaned


def sanitize_security_metadata(
    metadata: Mapping[str, Any] | None,
    *,
    _depth: int = 0,
) -> dict[str, Any]:
    """Recursively scrub secrets, credentials, raw tokens, and raw emails from audit metadata."""
    try:
        if not metadata or not isinstance(metadata, Mapping) or _depth > MAX_METADATA_DEPTH:
            return {}
        return _sanitize_metadata_mapping(metadata, _depth=_depth)
    except BaseException:
        # Fail closed: sanitizer errors must never propagate or leak raw exception/metadata content.
        return {"sanitizer_status": "[REDACTED_SANITIZER_ERROR]"}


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
        user_agent_summary=sanitize_user_agent(resolved_meta.user_agent_summary),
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
