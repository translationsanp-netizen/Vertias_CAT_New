"""Enterprise Multi-Factor Authentication (MFA) service (P0-B WP-4).

Provides:
- RFC 6238 TOTP generation, `otpauth://` provisioning URI construction, constant-time
  `±1` step verification, and atomic monotonic time-step replay prevention (`cryptography`).
- Vetted `AES-256-GCM` (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`) envelope
  encryption for authenticator secrets with Authenticated Associated Data (`AAD`) bound to
  `(organisation_id, user_id, authenticator_id, key_version)` and explicit key rotation.
- High-entropy single-use CSPRNG recovery codes (10 per enrollment/regeneration) stored
  strictly as domain- and generation-bound HMAC-SHA256 digests.
- Pre-session MFA login challenges (`tmucat_mfac_...`) for both MFA verification
  (`mfa_verify`) and mandatory policy enrollment (`mfa_enroll`), guaranteeing zero
  `UserSession` creation prior to MFA completion.
- Backend-enforced session/user/org-bound step-up grants (`tmucat_mfas_...`) for enabling/
  disabling MFA, regenerating recovery codes, updating org MFA policy, and admin MFA resets.
- Canonical 10-level PostgreSQL row-lock ordering (`L1 buckets -> L2 users -> L3 challenges ->
  L4 step_up -> L5 authenticators -> L6 recovery_codes -> L7 user_sessions -> L8 pw_reset_tokens ->
  L9 pw_reset_outbox -> L10 org_mfa_policies`).
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from typing import Any, Callable
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from fastapi import Request
from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, undefer

from app.config import (
    DEFAULT_DEV_MFA_AES256_KEY_HEX,
    DEFAULT_DEV_MFA_KEY_VERSION,
    MFA_LOGIN_CHALLENGE_TTL_SECONDS,
    Settings,
)
from app.db.models import (
    MfaLoginChallenge,
    MfaRateLimitBucket,
    MfaStepUpGrant,
    Organisation,
    OrganisationMfaPolicy,
    User,
    UserMfaAuthenticator,
    UserMfaRecoveryCode,
    UserSession,
    UserSessionMfaState,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.auth import (
    ActorContext,
    create_user_session,
    ensure_sqlite_immediate_write_tx,
    require_roles,
    revalidate_live_actor,
    revoke_user_sessions,
    session_idle_expires_at,
    verify_password,
)
ALL_ROLES = frozenset({"platform_admin", "admin", "pm", "translator", "reviewer", "client"})
from app.services.audit_service import record_audit_event
from app.services.security_audit_service import (
    ClientRequestMetadata,
    extract_client_request_metadata,
    record_auth_security_event,
    resolve_effective_client_ip,
)

logger = logging.getLogger(__name__)

# ── Cryptographic Constants & Domain Labels ──────────────────────────────────

TOTP_SECRET_BYTES = 20  # 160-bit CSPRNG secret (RFC 4226 / RFC 6238 SHA-1 standard)
TOTP_DEFAULT_DIGITS = 6
TOTP_DEFAULT_PERIOD_SECONDS = 30
TOTP_DEFAULT_ALGORITHM = "SHA1"
TOTP_SKEW_STEPS = 1  # ±1 step (30s backward / 30s forward)

AESGCM_NONCE_BYTES = 12
RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
RECOVERY_CODE_RAW_LEN = 12  # 60 bits of CSPRNG entropy per recovery code

MFA_CHALLENGE_TOKEN_PREFIX = "tmucat_mfac_"
MFA_STEP_UP_TOKEN_PREFIX = "tmucat_mfas_"
MFA_TOKEN_ENTROPY_BYTES = 32  # 256 bits of CSPRNG entropy

# Centralized explicit allowlist of operation-bound MFA step-up scopes (no generic/wildcard scope)
MFA_STEP_UP_SCOPE_ENROLL = "mfa_enroll"
MFA_STEP_UP_SCOPE_DISABLE = "mfa_disable"
MFA_STEP_UP_SCOPE_RECOVERY_REGENERATE = "mfa_recovery_regenerate"
MFA_STEP_UP_SCOPE_ADMIN_MFA_POLICY = "admin_mfa_policy"
MFA_STEP_UP_SCOPE_ADMIN_MFA_RESET = "admin_mfa_reset"

ALLOWED_MFA_STEP_UP_SCOPES: frozenset[str] = frozenset(
    {
        MFA_STEP_UP_SCOPE_ENROLL,
        MFA_STEP_UP_SCOPE_DISABLE,
        MFA_STEP_UP_SCOPE_RECOVERY_REGENERATE,
        MFA_STEP_UP_SCOPE_ADMIN_MFA_POLICY,
        MFA_STEP_UP_SCOPE_ADMIN_MFA_RESET,
    }
)
ADMIN_ONLY_MFA_STEP_UP_SCOPES: frozenset[str] = frozenset(
    {
        MFA_STEP_UP_SCOPE_ADMIN_MFA_POLICY,
        MFA_STEP_UP_SCOPE_ADMIN_MFA_RESET,
    }
)


def validate_mfa_step_up_scope(raw_scope: object) -> str:
    """Strictly validate `raw_scope` against `ALLOWED_MFA_STEP_UP_SCOPES` without truncation."""
    if not isinstance(raw_scope, str) or raw_scope not in ALLOWED_MFA_STEP_UP_SCOPES:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "Invalid or unsupported MFA step-up scope.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=422,
            diagnostics={"allowed_scopes": sorted(ALLOWED_MFA_STEP_UP_SCOPES)},
        )
    return raw_scope

MFA_CHALLENGE_HMAC_DOMAIN = b"veritascat:p0b-wp4:mfa:challenge-hmac:v1"
MFA_STEP_UP_HMAC_DOMAIN = b"veritascat:p0b-wp4:mfa:stepup-hmac:v1"
MFA_RECOVERY_HMAC_DOMAIN = b"veritascat:p0b-wp4:mfa:recovery-code-hmac:v1"
MFA_RL_CHALLENGE_IP_DOMAIN = b"veritascat:p0b-wp4:mfa:rl-challenge-ip:v1"
MFA_RL_CHALLENGE_USER_IP_DOMAIN = b"veritascat:p0b-wp4:mfa:rl-challenge-user-ip:v1"
MFA_RL_STEPUP_USER_DOMAIN = b"veritascat:p0b-wp4:mfa:rl-stepup-user:v1"
MFA_RL_STEPUP_IP_DOMAIN = b"veritascat:p0b-wp4:mfa:rl-stepup-ip:v1"
MFA_IP_CORRELATION_DOMAIN = b"veritascat:p0b-wp4:mfa:ip-correlation:v1"

UNKNOWN_PEER_SENTINEL = b"<unknown-peer>"

_PLAUSIBLE_MFA_TOKEN_RE = re.compile(r"^tmucat_mfa[cs]_[A-Za-z0-9_\-]{24,160}$")
_CANONICAL_RECOVERY_CODE_RE = re.compile(r"^[A-HJ-NP-Z2-9]{12}$")

UNIFORM_MFA_CHALLENGE_INVALID_MESSAGE = (
    "Multi-factor authentication session is invalid or has expired. Please sign in again."
)
UNIFORM_MFA_CODE_INVALID_MESSAGE = (
    "Invalid authentication code. Enter a current 6-digit authenticator code or unused recovery code."
)
UNIFORM_MFA_STEP_UP_REQUIRED_MESSAGE = (
    "Step-up verification is required or has expired. Confirm your credentials to continue."
)
UNIFORM_MFA_RATE_LIMIT_MESSAGE = (
    "Too many multi-factor verification attempts. Please wait before trying again."
)
UNIFORM_MFA_UNAVAILABLE_MESSAGE = (
    "Multi-factor authentication service is temporarily unavailable."
)

_mfa_cleanup_lock = threading.Lock()
_last_mfa_cleanup_mono: float = 0.0


class MfaCryptoUnavailableError(RuntimeError):
    """Raised when MFA encryption keys are absent or unusable in a hardened deployment."""


class MfaSecretIntegrityError(RuntimeError):
    """Raised when an authenticator ciphertext fails AES-256-GCM authentication."""


@dataclass(frozen=True)
class IssuedMfaChallenge:
    challenge_id: str
    raw_token: str
    challenge_purpose: str
    expires_at: datetime
    expires_in_seconds: int


# ── 1. HMAC Subkey Derivation & Token Digest Helpers ─────────────────────────


def _derive_mfa_hmac_subkey(settings: Settings, domain_label: bytes) -> bytes:
    """Derive a domain-separated 256-bit HMAC key strictly for one-way MFA digests."""
    configured = settings.mfa_hmac_secret.strip()
    root_secret = (configured if configured else settings.session_secret).encode("utf-8")
    return hmac.new(root_secret, domain_label, hashlib.sha256).digest()


def generate_raw_mfa_challenge_token() -> str:
    return f"{MFA_CHALLENGE_TOKEN_PREFIX}{secrets.token_urlsafe(MFA_TOKEN_ENTROPY_BYTES)}"


def generate_raw_mfa_step_up_token() -> str:
    return f"{MFA_STEP_UP_TOKEN_PREFIX}{secrets.token_urlsafe(MFA_TOKEN_ENTROPY_BYTES)}"


def is_plausible_mfa_challenge_token(raw_token: object) -> bool:
    return (
        isinstance(raw_token, str)
        and raw_token.startswith(MFA_CHALLENGE_TOKEN_PREFIX)
        and bool(_PLAUSIBLE_MFA_TOKEN_RE.fullmatch(raw_token))
    )


def is_plausible_mfa_step_up_token(raw_token: object) -> bool:
    return (
        isinstance(raw_token, str)
        and raw_token.startswith(MFA_STEP_UP_TOKEN_PREFIX)
        and bool(_PLAUSIBLE_MFA_TOKEN_RE.fullmatch(raw_token))
    )


def compute_mfa_challenge_hmac(raw_token: str, settings: Settings) -> str:
    subkey = _derive_mfa_hmac_subkey(settings, MFA_CHALLENGE_HMAC_DOMAIN)
    return hmac.new(subkey, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def compute_mfa_step_up_hmac(raw_token: str, settings: Settings) -> str:
    subkey = _derive_mfa_hmac_subkey(settings, MFA_STEP_UP_HMAC_DOMAIN)
    return hmac.new(subkey, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def compute_mfa_ip_correlation_hmac(
    canonical_ip: str | None,
    settings: Settings,
) -> str | None:
    if not canonical_ip:
        return None
    subkey = _derive_mfa_hmac_subkey(settings, MFA_IP_CORRELATION_DOMAIN)
    return hmac.new(subkey, canonical_ip.encode("ascii"), hashlib.sha256).hexdigest()


def compute_recovery_code_hmac(
    settings: Settings,
    *,
    organisation_id: str,
    user_id: str,
    authenticator_id: str,
    generation_no: int,
    canonical_code: str,
) -> str:
    """Compute a tenant-, user-, authenticator-, and generation-bound HMAC-SHA256 digest."""
    subkey = _derive_mfa_hmac_subkey(settings, MFA_RECOVERY_HMAC_DOMAIN)
    framed = (
        f"org={organisation_id}|user={user_id}|auth={authenticator_id}|"
        f"gen={generation_no}|code={canonical_code}"
    ).encode("utf-8")
    return hmac.new(subkey, framed, hashlib.sha256).hexdigest()


# ── 2. AES-256-GCM Authenticator Secret Envelope & Key Rotation ──────────────


def resolve_mfa_encryption_keyring(settings: Settings) -> tuple[str, dict[str, bytes]]:
    """Return `(active_key_version, {version: 32_byte_key})` or fail closed in hardened envs."""
    try:
        parsed = settings.parsed_mfa_encryption_keyring()
    except ValueError as exc:
        raise MfaCryptoUnavailableError(str(exc)) from exc

    if parsed is not None:
        return parsed

    if settings.is_hardened_environment() or settings.mfa_require_encryption_key:
        raise MfaCryptoUnavailableError(
            "MFA encryption keyring (TMU_CAT_MFA_ENCRYPTION_KEYS) is required in this environment."
        )

    dev_bytes = bytes.fromhex(DEFAULT_DEV_MFA_AES256_KEY_HEX)
    return DEFAULT_DEV_MFA_KEY_VERSION, {DEFAULT_DEV_MFA_KEY_VERSION: dev_bytes}


def _log_mfa_unavailable(stage: str, exc: Exception) -> None:
    """Log only a stable stage and exception class; never log exception text or MFA material."""
    logger.error(
        "mfa.unavailable stage=%s error_class=%s",
        stage,
        type(exc).__name__,
    )


def ensure_mfa_encryption_ready(settings: Settings) -> None:
    """Fail closed (`503 MFA_UNAVAILABLE`) if MFA encryption keyring is missing/unusable."""
    try:
        resolve_mfa_encryption_keyring(settings)
    except MfaCryptoUnavailableError as exc:
        _log_mfa_unavailable("keyring_readiness", exc)
        raise_mfa_service_unavailable()


def validate_runtime_mfa_startup_state(session: Session, settings: Settings) -> None:
    """Validate persisted MFA authenticators and org policies against startup key config."""
    parsed = settings.parsed_mfa_encryption_keyring()
    has_authenticators = bool(
        session.scalar(select(exists().where(UserMfaAuthenticator.id.is_not(None))))
    )
    org_policies = session.scalars(select(OrganisationMfaPolicy)).all()
    has_enforced_org_policy = any(
        bool(pol.require_mfa_roles_json) for pol in org_policies
    )

    if parsed is None:
        if settings.is_hardened_environment() and (
            has_authenticators or has_enforced_org_policy
        ):
            raise ValueError(
                f"Refusing to start in '{settings.environment}' without TMU_CAT_MFA_ENCRYPTION_KEYS "
                "when MFA authenticators or organisation MFA policies exist in the database."
            )
        return

    _, keyring = parsed
    if has_authenticators:
        persisted_versions = set(
            session.scalars(select(UserMfaAuthenticator.key_version).distinct()).all()
        )
        missing_versions = sorted(v for v in persisted_versions if v not in keyring)
        if missing_versions:
            raise ValueError(
                "Refusing to start: persisted MFA authenticators require key version(s) "
                f"{missing_versions} missing from TMU_CAT_MFA_ENCRYPTION_KEYS."
            )


def build_totp_secret_aad(
    *,
    organisation_id: str,
    user_id: str,
    authenticator_id: str,
    key_version: str,
) -> bytes:
    return (
        f"veritascat:p0b-wp4:totp-secret:v1|"
        f"org={organisation_id}|user={user_id}|auth={authenticator_id}|kv={key_version}"
    ).encode("utf-8")


def encrypt_totp_secret(
    settings: Settings,
    *,
    organisation_id: str,
    user_id: str,
    authenticator_id: str,
    raw_secret_bytes: bytes,
) -> tuple[str, bytes, bytes]:
    """Encrypt a raw TOTP secret using AES-256-GCM under the active key version."""
    if len(raw_secret_bytes) < 16:
        raise ValueError("TOTP secret must be at least 128 bits (16 bytes).")
    active_version, keyring = resolve_mfa_encryption_keyring(settings)
    key_bytes = keyring[active_version]
    nonce = secrets.token_bytes(AESGCM_NONCE_BYTES)
    aad = build_totp_secret_aad(
        organisation_id=organisation_id,
        user_id=user_id,
        authenticator_id=authenticator_id,
        key_version=active_version,
    )
    ciphertext = AESGCM(key_bytes).encrypt(nonce, raw_secret_bytes, aad)
    return active_version, nonce, ciphertext


def decrypt_totp_secret(
    settings: Settings,
    *,
    organisation_id: str,
    user_id: str,
    authenticator_id: str,
    key_version: str,
    nonce: bytes,
    ciphertext: bytes,
) -> tuple[bytes, bool]:
    """Decrypt and authenticate an AES-256-GCM TOTP secret; return `(secret_bytes, needs_key_rotation)`."""
    active_version, keyring = resolve_mfa_encryption_keyring(settings)
    key_bytes = keyring.get(key_version)
    if key_bytes is None:
        raise MfaCryptoUnavailableError(
            f"Configured MFA keyring does not contain required key_version '{key_version}'."
        )
    if not isinstance(nonce, (bytes, bytearray)) or len(nonce) != AESGCM_NONCE_BYTES:
        raise MfaSecretIntegrityError("Invalid MFA secret nonce length.")
    if not isinstance(ciphertext, (bytes, bytearray)) or len(ciphertext) < 32:
        raise MfaSecretIntegrityError("Invalid MFA secret ciphertext length.")
    aad = build_totp_secret_aad(
        organisation_id=organisation_id,
        user_id=user_id,
        authenticator_id=authenticator_id,
        key_version=key_version,
    )
    try:
        plaintext = AESGCM(key_bytes).decrypt(bytes(nonce), bytes(ciphertext), aad)
    except InvalidTag as exc:
        raise MfaSecretIntegrityError("MFA authenticator secret failed AEAD authentication.") from exc
    if len(plaintext) < 16:
        raise MfaSecretIntegrityError("Decrypted MFA secret violated minimum length invariant.")
    return plaintext, (key_version != active_version)


# ── 3. RFC 6238 TOTP & Recovery Code Primitives ──────────────────────────────


def _resolve_totp_hash_algorithm(
    algorithm: str,
) -> hashes.SHA1 | hashes.SHA256 | hashes.SHA512:
    norm = algorithm.strip().upper()
    if norm == "SHA1":
        return hashes.SHA1()
    if norm == "SHA256":
        return hashes.SHA256()
    if norm == "SHA512":
        return hashes.SHA512()
    raise ValueError(f"Unsupported TOTP hash algorithm '{algorithm}'.")


def generate_totp_secret_bytes() -> bytes:
    return secrets.token_bytes(TOTP_SECRET_BYTES)


def encode_totp_secret_base32(raw_secret_bytes: bytes) -> str:
    return base64.b32encode(raw_secret_bytes).decode("ascii").rstrip("=")


def decode_totp_secret_base32(base32_secret: str) -> bytes:
    cleaned = re.sub(r"\s+", "", base32_secret.strip()).upper()
    padded = cleaned + ("=" * ((8 - (len(cleaned) % 8)) % 8))
    return base64.b32decode(padded.encode("ascii"), casefold=False)


def build_totp_provisioning_uri(
    *,
    raw_secret_bytes: bytes,
    account_email: str,
    issuer_name: str,
    digits: int = TOTP_DEFAULT_DIGITS,
    period_seconds: int = TOTP_DEFAULT_PERIOD_SECONDS,
    algorithm: str = TOTP_DEFAULT_ALGORITHM,
) -> str:
    totp = TOTP(
        raw_secret_bytes,
        digits,
        _resolve_totp_hash_algorithm(algorithm),
        period_seconds,
        enforce_key_length=True,
    )
    return totp.get_provisioning_uri(account_email.strip(), issuer_name.strip())


def generate_totp_code(
    raw_secret_bytes: bytes,
    *,
    for_timestamp: int | float,
    digits: int = TOTP_DEFAULT_DIGITS,
    period_seconds: int = TOTP_DEFAULT_PERIOD_SECONDS,
    algorithm: str = TOTP_DEFAULT_ALGORITHM,
) -> str:
    if for_timestamp < 0:
        raise ValueError("TOTP timestamp must be non-negative.")
    totp = TOTP(
        raw_secret_bytes,
        digits,
        _resolve_totp_hash_algorithm(algorithm),
        period_seconds,
        enforce_key_length=True,
    )
    return totp.generate(int(for_timestamp)).decode("ascii")


def is_strict_numeric_totp_code(raw_code: object, *, digits: int = TOTP_DEFAULT_DIGITS) -> bool:
    return (
        isinstance(raw_code, str)
        and len(raw_code) == digits
        and raw_code.isascii()
        and raw_code.isdigit()
    )


def verify_totp_code_window(
    raw_secret_bytes: bytes,
    raw_code: object,
    *,
    now_timestamp: int | float,
    last_accepted_counter: int | None = None,
    digits: int = TOTP_DEFAULT_DIGITS,
    period_seconds: int = TOTP_DEFAULT_PERIOD_SECONDS,
    algorithm: str = TOTP_DEFAULT_ALGORITHM,
    skew_steps: int = TOTP_SKEW_STEPS,
) -> tuple[bool, int | None, str]:
    """Verify a TOTP code across `[-skew_steps, +skew_steps]` in constant time with replay check."""
    if not is_strict_numeric_totp_code(raw_code, digits=digits):
        return False, None, "malformed_totp"
    assert isinstance(raw_code, str)
    if now_timestamp < 0:
        return False, None, "invalid_timestamp"

    code_bytes = raw_code.encode("ascii")
    totp = TOTP(
        raw_secret_bytes,
        digits,
        _resolve_totp_hash_algorithm(algorithm),
        period_seconds,
        enforce_key_length=True,
    )
    base_counter = int(now_timestamp) // period_seconds

    matched_counter: int | None = None
    for delta in range(-skew_steps, skew_steps + 1):
        step_counter = base_counter + delta
        if step_counter < 0:
            continue
        expected_bytes = totp.generate(step_counter * period_seconds)
        is_eq = hmac.compare_digest(code_bytes, expected_bytes)
        if is_eq and matched_counter is None:
            matched_counter = step_counter

    if matched_counter is None:
        return False, None, "invalid_code"

    if last_accepted_counter is not None and matched_counter <= last_accepted_counter:
        return False, matched_counter, "replay_detected"

    return True, matched_counter, "verified"


def generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> list[str]:
    """Generate `count` distinct high-entropy single-use recovery codes (`XXXX-XXXX-XXXX`)."""
    generated: list[str] = []
    seen: set[str] = set()
    while len(generated) < count:
        raw_chars = "".join(
            secrets.choice(RECOVERY_CODE_ALPHABET) for _ in range(RECOVERY_CODE_RAW_LEN)
        )
        if raw_chars in seen:
            continue
        seen.add(raw_chars)
        formatted = f"{raw_chars[0:4]}-{raw_chars[4:8]}-{raw_chars[8:12]}"
        generated.append(formatted)
    return generated


def normalize_recovery_code(raw_code: object) -> str | None:
    """Normalize a user-supplied recovery code (`XXXX-XXXX-XXXX` -> 12 uppercase chars) or None."""
    if not isinstance(raw_code, str):
        return None
    stripped = raw_code.strip()
    if not stripped or len(stripped) > 32 or not stripped.isascii():
        return None
    compact = stripped.replace("-", "").upper()
    if not _CANONICAL_RECOVERY_CODE_RE.fullmatch(compact):
        return None
    return compact


# ── 4. Domain Errors ─────────────────────────────────────────────────────────


def raise_mfa_challenge_invalid() -> None:
    raise CatDomainError(
        DiagnosticErrorCode.MFA_CHALLENGE_INVALID,
        UNIFORM_MFA_CHALLENGE_INVALID_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=401,
        recovery_hint="Return to sign-in and verify your email and password again.",
    )


def raise_mfa_code_invalid() -> None:
    raise CatDomainError(
        DiagnosticErrorCode.MFA_CODE_INVALID,
        UNIFORM_MFA_CODE_INVALID_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=401,
        recovery_hint="Check your authenticator app or enter an unused recovery code.",
    )


def raise_mfa_step_up_required() -> None:
    raise CatDomainError(
        DiagnosticErrorCode.MFA_STEP_UP_REQUIRED,
        UNIFORM_MFA_STEP_UP_REQUIRED_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=403,
        recovery_hint="Complete step-up authentication before performing this security action.",
    )


def raise_mfa_rate_limited(retry_after_seconds: int) -> None:
    clamped = max(1, int(retry_after_seconds))
    raise CatDomainError(
        DiagnosticErrorCode.RATE_LIMIT_EXCEEDED,
        UNIFORM_MFA_RATE_LIMIT_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=429,
        retryable=True,
        recovery_hint=f"Wait {clamped} seconds before retrying verification.",
        diagnostics={"retry_after_seconds": clamped},
    )


def raise_mfa_service_unavailable() -> None:
    raise CatDomainError(
        DiagnosticErrorCode.MFA_UNAVAILABLE,
        UNIFORM_MFA_UNAVAILABLE_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=503,
        retryable=True,
        recovery_hint="Contact your platform operator or retry in a moment.",
    )


# ── 5. Database-Backed MFA Rate Limiting (Canonical Lock Level #1) ───────────


def _compute_mfa_rl_bucket_key(
    domain_label: bytes,
    raw_material: bytes,
    settings: Settings,
) -> str:
    subkey = _derive_mfa_hmac_subkey(settings, domain_label)
    return hmac.new(subkey, raw_material, hashlib.sha256).hexdigest()


def _upsert_and_lock_mfa_buckets(
    session: Session,
    targets: list[tuple[str, str]],
    *,
    now: datetime,
    initial_expires_at: datetime,
) -> dict[str, MfaRateLimitBucket]:
    ordered = sorted(set(targets))
    dialect = session.get_bind().dialect.name
    seed_rows = [
        {
            "id": str(uuid.uuid4()),
            "scope": scope,
            "bucket_key": bkey,
            "attempt_count": 0,
            "blocked_count": 0,
            "window_started_at": now,
            "last_attempt_at": None,
            "cooldown_until": None,
            "last_blocked_audit_at": None,
            "expires_at": initial_expires_at,
            "created_at": now,
            "updated_at": now,
        }
        for scope, bkey in ordered
    ]
    if dialect == "postgresql":
        stmt_ins = pg_insert(MfaRateLimitBucket).values(seed_rows)
        stmt_ins = stmt_ins.on_conflict_do_nothing(
            constraint="uq_mfa_rl_buckets_scope_key"
        )
        session.execute(stmt_ins)
    elif dialect == "sqlite":
        stmt_ins_sq = sqlite_insert(MfaRateLimitBucket).values(seed_rows)
        stmt_ins_sq = stmt_ins_sq.on_conflict_do_nothing(
            index_elements=["scope", "bucket_key"]
        )
        session.execute(stmt_ins_sq)
    else:
        for row_data in seed_rows:
            exists_row = session.scalar(
                select(MfaRateLimitBucket.id).where(
                    MfaRateLimitBucket.scope == row_data["scope"],
                    MfaRateLimitBucket.bucket_key == row_data["bucket_key"],
                )
            )
            if exists_row is None:
                session.add(MfaRateLimitBucket(**row_data))
        session.flush()

    conds = [
        and_(
            MfaRateLimitBucket.scope == scope,
            MfaRateLimitBucket.bucket_key == bkey,
        )
        for scope, bkey in ordered
    ]
    sel = (
        select(MfaRateLimitBucket)
        .where(or_(*conds))
        .order_by(MfaRateLimitBucket.scope.asc(), MfaRateLimitBucket.bucket_key.asc())
        .execution_options(populate_existing=True)
    )
    if dialect == "postgresql":
        sel = sel.with_for_update()
    with session.no_autoflush:
        rows = list(session.scalars(sel).all())
    return {r.scope: r for r in rows}


def _evaluate_and_advance_mfa_bucket(
    bucket: MfaRateLimitBucket,
    *,
    now: datetime,
    window_seconds: int,
    max_attempts: int,
    cooldown_seconds: int,
    retention_seconds: int,
) -> tuple[bool, int]:
    cd_until = ensure_utc(bucket.cooldown_until)
    if cd_until is not None:
        if cd_until > now:
            bucket.blocked_count = int(bucket.blocked_count or 0) + 1
            bucket.updated_at = now
            retry_s = max(1, int((cd_until - now).total_seconds() + 0.999))
            return False, retry_s
        bucket.cooldown_until = None
        bucket.attempt_count = 0
        bucket.blocked_count = 0
        bucket.last_blocked_audit_at = None
        bucket.window_started_at = now

    win_start = ensure_utc(bucket.window_started_at) or now
    if (now - win_start).total_seconds() >= window_seconds:
        bucket.attempt_count = 0
        bucket.window_started_at = now

    if bucket.attempt_count >= max_attempts:
        new_cd = now + timedelta(seconds=cooldown_seconds)
        bucket.cooldown_until = new_cd
        bucket.blocked_count = int(bucket.blocked_count or 0) + 1
        bucket.updated_at = now
        bucket.expires_at = max(
            now + timedelta(seconds=retention_seconds),
            new_cd + timedelta(seconds=60),
        )
        return False, cooldown_seconds

    bucket.attempt_count = int(bucket.attempt_count or 0) + 1
    bucket.last_attempt_at = now
    bucket.updated_at = now
    bucket.expires_at = now + timedelta(seconds=retention_seconds)
    return True, 0


def _enforce_mfa_rate_limit_tx(
    session: Session,
    settings: Settings,
    *,
    bucket_specs: list[tuple[str, str, int]],
    audit_event_type: str,
    organisation_id: str | None,
    user_id: str | None,
    request: Request | None,
) -> None:
    """Run an isolated Canonical Level #1 rate-limit check & commit before acquiring User locks."""
    ensure_sqlite_immediate_write_tx(session)
    now = utcnow()
    init_exp = now + timedelta(
        seconds=max(settings.mfa_rate_limit_window_seconds, settings.mfa_retention_seconds)
    )
    buckets = _upsert_and_lock_mfa_buckets(
        session,
        [(scope, bkey) for scope, bkey, _ in bucket_specs],
        now=now,
        initial_expires_at=init_exp,
    )
    blocked_scopes: list[str] = []
    max_retry = 0
    for scope, _bkey, limit in bucket_specs:
        allowed, retry_s = _evaluate_and_advance_mfa_bucket(
            buckets[scope],
            now=now,
            window_seconds=settings.mfa_rate_limit_window_seconds,
            max_attempts=limit,
            cooldown_seconds=settings.mfa_cooldown_seconds,
            retention_seconds=settings.mfa_retention_seconds,
        )
        if not allowed:
            blocked_scopes.append(scope)
            max_retry = max(max_retry, retry_s)

    if blocked_scopes:
        emit_audit = False
        for sc in blocked_scopes:
            b = buckets[sc]
            last_aud = ensure_utc(b.last_blocked_audit_at)
            if (
                last_aud is None
                or (now - last_aud).total_seconds() >= settings.mfa_blocked_audit_interval_seconds
            ):
                b.last_blocked_audit_at = now
                emit_audit = True
        if emit_audit:
            record_auth_security_event(
                session,
                settings,
                event_type=audit_event_type,
                outcome="denied",
                organisation_id=organisation_id,
                user_id=user_id,
                request=request,
                metadata={"restricted_scopes": blocked_scopes},
            )
        session.commit()
        raise_mfa_rate_limited(max_retry)

    session.commit()


# ── 6. Organisation MFA Policy & User MFA State Queries ──────────────────────


def normalize_mfa_policy_roles(raw_roles: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    cleaned: set[str] = set()
    for item in raw_roles:
        if not isinstance(item, str):
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "Each role in require_mfa_roles must be a string.",
                http_status=422,
            )
        role_norm = item.strip().lower()
        if role_norm not in ALL_ROLES:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                f"Invalid workspace role '{role_norm}' in MFA policy.",
                http_status=422,
            )
        cleaned.add(role_norm)
    return sorted(cleaned)


def get_org_required_mfa_roles(session: Session, organisation_id: str) -> list[str]:
    pol = session.get(OrganisationMfaPolicy, organisation_id)
    if pol is None or not pol.require_mfa_roles_json:
        return []
    return sorted({str(r).strip().lower() for r in pol.require_mfa_roles_json if r})


def is_role_mfa_required_for_org(
    session: Session,
    *,
    organisation_id: str,
    role: str,
) -> bool:
    required = get_org_required_mfa_roles(session, organisation_id)
    return role.strip().lower() in required


def get_user_enabled_authenticator(
    session: Session,
    *,
    organisation_id: str,
    user_id: str,
) -> UserMfaAuthenticator | None:
    return session.scalar(
        select(UserMfaAuthenticator).where(
            UserMfaAuthenticator.organisation_id == organisation_id,
            UserMfaAuthenticator.user_id == user_id,
            UserMfaAuthenticator.status == "enabled",
        )
    )


def get_users_mfa_summary_map(
    session: Session,
    *,
    organisation_id: str,
) -> tuple[set[str], dict[str, datetime | None]]:
    """Return `(required_roles_set, {user_id: enrolled_at})` for an organisation in 2 O(1) queries."""
    required_roles = set(get_org_required_mfa_roles(session, organisation_id))
    rows = session.execute(
        select(UserMfaAuthenticator.user_id, UserMfaAuthenticator.enrolled_at).where(
            UserMfaAuthenticator.organisation_id == organisation_id,
            UserMfaAuthenticator.status == "enabled",
        )
    ).all()
    enrolled_map = {str(r[0]): ensure_utc(r[1]) for r in rows}
    return required_roles, enrolled_map


def record_session_mfa_verified_in_tx(
    session: Session,
    *,
    session_id: str,
    organisation_id: str,
    user_id: str,
    mfa_method: str,
    now: datetime,
) -> None:
    """Persist or update `UserSessionMfaState` inside an active write transaction."""
    existing = session.get(UserSessionMfaState, session_id)
    if existing is not None:
        existing.mfa_verified_at = now
        existing.mfa_method = mfa_method
    else:
        session.add(
            UserSessionMfaState(
                session_id=session_id,
                organisation_id=organisation_id,
                user_id=user_id,
                mfa_verified_at=now,
                mfa_method=mfa_method,
                created_at=now,
            )
        )


def revoke_open_mfa_transients_for_user(
    session: Session,
    *,
    organisation_id: str,
    user_id: str,
    reason: str,
    now: datetime | None = None,
    only_session_id: str | None = None,
) -> tuple[int, int]:
    """Revoke open `MfaLoginChallenge` (L3) and `MfaStepUpGrant` (L4) rows in canonical lock order.

    Must be called while holding `User FOR UPDATE` (`L2`) and BEFORE locking `UserSession` (`L7`)
    or `PasswordResetToken` (`L8`) when combined in a multi-table transaction.
    """
    effective_now = now or utcnow()
    dialect = session.get_bind().dialect.name
    revoked_challenges = 0
    revoked_stepups = 0

    if only_session_id is None:
        ch_stmt = (
            select(MfaLoginChallenge)
            .where(
                MfaLoginChallenge.organisation_id == organisation_id,
                MfaLoginChallenge.user_id == user_id,
                MfaLoginChallenge.consumed_at.is_(None),
                MfaLoginChallenge.revoked_at.is_(None),
            )
            .order_by(MfaLoginChallenge.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            ch_stmt = ch_stmt.with_for_update()
        with session.no_autoflush:
            open_challenges = list(session.scalars(ch_stmt).all())
        for ch in open_challenges:
            ch.revoked_at = effective_now
            ch.revoked_reason = reason
            revoked_challenges += 1

    su_conds = [
        MfaStepUpGrant.organisation_id == organisation_id,
        MfaStepUpGrant.user_id == user_id,
        MfaStepUpGrant.consumed_at.is_(None),
        MfaStepUpGrant.revoked_at.is_(None),
    ]
    if only_session_id is not None:
        su_conds.append(MfaStepUpGrant.session_id == only_session_id)

    su_stmt = (
        select(MfaStepUpGrant)
        .where(*su_conds)
        .order_by(MfaStepUpGrant.id.asc())
        .execution_options(populate_existing=True)
    )
    if dialect == "postgresql":
        su_stmt = su_stmt.with_for_update()
    with session.no_autoflush:
        open_stepups = list(session.scalars(su_stmt).all())
    for su in open_stepups:
        su.revoked_at = effective_now
        su.revoked_reason = reason
        revoked_stepups += 1

    session.flush()
    return revoked_challenges, revoked_stepups


# ── 7. Pre-Session Login Challenge Issuance & Verification ───────────────────


def evaluate_login_mfa_gate_in_tx(
    session: Session,
    settings: Settings,
    *,
    user: User,
    req_meta: ClientRequestMetadata,
    canonical_ip: str | None,
    now: datetime,
) -> IssuedMfaChallenge | None:
    """Evaluate inside `authenticate_password_login` Phase 3C (`User` L2 already held).

    Returns `None` when standard single-factor session creation is permitted, or issues an
    `MfaLoginChallenge` (`L3`) WITHOUT creating any `UserSession`.
    """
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
        role_requires_mfa = is_role_mfa_required_for_org(
            session,
            organisation_id=user.organisation_id,
            role=user.role,
        )

    now = ensure_utc(now) or utcnow()
    if has_enabled_mfa and settings.staging_admin_mfa_suspension_active(
        user_id=user.id,
        organisation_id=user.organisation_id,
        role=user.role,
        now=now,
    ):
        # This exception is not MFA verification: no UserSessionMfaState is created. Audit must flush
        # in the same transaction before the caller is allowed to create a session.
        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.staging_suspension_used",
            outcome="success",
            organisation_id=user.organisation_id,
            user_id=user.id,
            actor_id=user.id,
            client_meta=req_meta,
            metadata={
                "assurance": "mfa_not_verified",
                "suspension_expires_at": settings.staging_admin_mfa_suspension_expires_at.isoformat(),
            },
        )
        return None

    if not has_enabled_mfa and not role_requires_mfa:
        return None

    # Fail closed if MFA crypto keyring is unusable in hardened deployment before issuing challenge
    ensure_mfa_encryption_ready(settings)
    if (
        type(settings.mfa_challenge_ttl_seconds) is bool
        or not isinstance(settings.mfa_challenge_ttl_seconds, int)
        or settings.mfa_challenge_ttl_seconds != MFA_LOGIN_CHALLENGE_TTL_SECONDS
    ):
        raise ValueError(
            f"Login MFA challenge TTL must equal exactly {MFA_LOGIN_CHALLENGE_TTL_SECONDS} seconds."
        )
    now = ensure_utc(now) or utcnow()

    purpose = "mfa_verify" if has_enabled_mfa else "mfa_enroll"
    dialect = session.get_bind().dialect.name

    # Canonical Lock Level #3: lock open `mfa_login_challenges` for this user (`id ASC`)
    open_stmt = (
        select(MfaLoginChallenge)
        .where(
            MfaLoginChallenge.organisation_id == user.organisation_id,
            MfaLoginChallenge.user_id == user.id,
            MfaLoginChallenge.consumed_at.is_(None),
            MfaLoginChallenge.revoked_at.is_(None),
        )
        .order_by(MfaLoginChallenge.id.asc())
        .execution_options(populate_existing=True)
    )
    if dialect == "postgresql":
        open_stmt = open_stmt.with_for_update()
    with session.no_autoflush:
        open_rows = list(session.scalars(open_stmt).all())

    active_unexpired: list[MfaLoginChallenge] = []
    for ch in open_rows:
        ch_exp = ensure_utc(ch.expires_at)
        if ch_exp is None or ch_exp <= now:
            ch.revoked_at = now
            ch.revoked_reason = "expired"
        else:
            active_unexpired.append(ch)

    active_by_age = sorted(
        active_unexpired,
        key=lambda c: (ensure_utc(c.created_at) or now, c.id),
    )
    max_keep = max(0, settings.mfa_max_active_challenges_per_user - 1)
    if len(active_by_age) > max_keep:
        for stale_ch in active_by_age[: len(active_by_age) - max_keep]:
            stale_ch.revoked_at = now
            stale_ch.revoked_reason = "superseded"

    raw_token = generate_raw_mfa_challenge_token()
    challenge_hmac = compute_mfa_challenge_hmac(raw_token, settings)
    expires_at = now + timedelta(seconds=MFA_LOGIN_CHALLENGE_TTL_SECONDS)
    ip_hmac = compute_mfa_ip_correlation_hmac(canonical_ip, settings)

    challenge_row = MfaLoginChallenge(
        id=str(uuid.uuid4()),
        organisation_id=user.organisation_id,
        user_id=user.id,
        challenge_hmac=challenge_hmac,
        challenge_purpose=purpose,
        attempt_count=0,
        max_attempts=settings.mfa_challenge_max_attempts,
        requested_ip_hmac=ip_hmac,
        ip_masked=req_meta.ip_masked,
        user_agent_summary=req_meta.user_agent_summary,
        expires_at=expires_at,
        created_at=now,
    )
    session.add(challenge_row)
    session.flush()

    record_auth_security_event(
        session,
        settings,
        event_type="auth.mfa.challenge.issued",
        outcome="success",
        organisation_id=user.organisation_id,
        user_id=user.id,
        actor_id=user.id,
        email_for_hmac=user.email,
        client_meta=req_meta,
        metadata={
            "purpose": purpose,
            "role": user.role,
            "policy_required": role_requires_mfa,
            "expires_in_seconds": MFA_LOGIN_CHALLENGE_TTL_SECONDS,
        },
    )

    return IssuedMfaChallenge(
        challenge_id=challenge_row.id,
        raw_token=raw_token,
        challenge_purpose=purpose,
        expires_at=expires_at,
        expires_in_seconds=MFA_LOGIN_CHALLENGE_TTL_SECONDS,
    )


def _verify_factor_on_locked_authenticator(
    session: Session,
    settings: Settings,
    *,
    auth_row: UserMfaAuthenticator,
    raw_code: object,
    now: datetime,
) -> tuple[bool, str, int, str]:
    """Verify either a 6-digit TOTP code or a recovery code on an ALREADY-LOCKED `UserMfaAuthenticator`.

    Locks `UserMfaRecoveryCode` (`L6`) in `id ASC` order when evaluating recovery codes.
    Returns `(verified_ok, method_used, remaining_recovery_codes, failure_reason)`.
    """
    dialect = session.get_bind().dialect.name

    # Lock recovery codes at Canonical Level #6 (`id ASC`) so both TOTP and recovery paths
    # can accurately report `remaining_recovery_codes` and atomically consume recovery codes.
    rc_stmt = (
        select(UserMfaRecoveryCode)
        .where(
            UserMfaRecoveryCode.authenticator_id == auth_row.id,
            UserMfaRecoveryCode.generation_no == auth_row.recovery_generation,
            UserMfaRecoveryCode.consumed_at.is_(None),
        )
        .order_by(UserMfaRecoveryCode.id.asc())
        .execution_options(populate_existing=True)
    )
    if dialect == "postgresql":
        rc_stmt = rc_stmt.with_for_update()
    with session.no_autoflush:
        active_rc_rows = list(session.scalars(rc_stmt).all())

    remaining_count = len(active_rc_rows)

    # Branch A: 6-digit numeric TOTP verification with atomic replay protection
    if is_strict_numeric_totp_code(raw_code, digits=auth_row.digits):
        raw_secret, needs_rotation = decrypt_totp_secret(
            settings,
            organisation_id=auth_row.organisation_id,
            user_id=auth_row.user_id,
            authenticator_id=auth_row.id,
            key_version=auth_row.key_version,
            nonce=auth_row.secret_nonce,
            ciphertext=auth_row.secret_ciphertext,
        )
        totp_ok, accepted_counter, reason = verify_totp_code_window(
            raw_secret,
            raw_code,
            now_timestamp=now.timestamp(),
            last_accepted_counter=auth_row.last_accepted_counter,
            digits=auth_row.digits,
            period_seconds=auth_row.period_seconds,
            algorithm=auth_row.algorithm,
        )
        if not totp_ok or accepted_counter is None:
            return False, "totp", remaining_count, reason

        # Conditional SQL UPDATE enforces monotonic counter atomically at the DB engine level
        upd = session.execute(
            update(UserMfaAuthenticator)
            .where(
                UserMfaAuthenticator.id == auth_row.id,
                UserMfaAuthenticator.status == "enabled",
                or_(
                    UserMfaAuthenticator.last_accepted_counter.is_(None),
                    UserMfaAuthenticator.last_accepted_counter < accepted_counter,
                ),
            )
            .values(
                last_accepted_counter=accepted_counter,
                last_verified_at=now,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        if (upd.rowcount or 0) != 1:
            return False, "totp", remaining_count, "replay_detected"

        auth_row.last_accepted_counter = accepted_counter
        auth_row.last_verified_at = now
        auth_row.updated_at = now

        if needs_rotation:
            new_kv, new_nonce, new_ct = encrypt_totp_secret(
                settings,
                organisation_id=auth_row.organisation_id,
                user_id=auth_row.user_id,
                authenticator_id=auth_row.id,
                raw_secret_bytes=raw_secret,
            )
            auth_row.key_version = new_kv
            auth_row.secret_nonce = new_nonce
            auth_row.secret_ciphertext = new_ct
            auth_row.updated_at = now

        session.flush()
        return True, "totp", remaining_count, "verified"

    # Branch B: 12-character CSPRNG recovery code verification with atomic single-use consumption
    canonical_rc = normalize_recovery_code(raw_code)
    if canonical_rc is not None:
        target_hmac = compute_recovery_code_hmac(
            settings,
            organisation_id=auth_row.organisation_id,
            user_id=auth_row.user_id,
            authenticator_id=auth_row.id,
            generation_no=auth_row.recovery_generation,
            canonical_code=canonical_rc,
        )
        matched_rc: UserMfaRecoveryCode | None = None
        for rc_row in active_rc_rows:
            is_match = hmac.compare_digest(
                rc_row.code_hmac.encode("ascii"),
                target_hmac.encode("ascii"),
            )
            if is_match and matched_rc is None:
                matched_rc = rc_row

        if matched_rc is None:
            return False, "recovery_code", remaining_count, "invalid_recovery_code"

        rc_upd = session.execute(
            update(UserMfaRecoveryCode)
            .where(
                UserMfaRecoveryCode.id == matched_rc.id,
                UserMfaRecoveryCode.consumed_at.is_(None),
            )
            .values(consumed_at=now)
            .execution_options(synchronize_session=False)
        )
        if (rc_upd.rowcount or 0) != 1:
            return False, "recovery_code", remaining_count, "recovery_code_already_used"

        matched_rc.consumed_at = now
        auth_row.last_verified_at = now
        auth_row.updated_at = now
        session.flush()
        return True, "recovery_code", max(0, remaining_count - 1), "verified"

    return False, "unknown", remaining_count, "malformed_code"


def complete_mfa_login(
    session: Session,
    settings: Settings,
    *,
    raw_challenge_token: object,
    raw_code: object,
    user_serializer: Callable[[User], dict[str, Any]],
    request: Request | None = None,
    now_override: datetime | None = None,
) -> dict[str, Any]:
    """Atomically verify an MFA login challenge + TOTP/recovery code and create a `UserSession`.

    Lock order:
      Step 1: `L1` (`mfa_rate_limit_buckets`) isolated rate-limit transaction.
      Step 2: Non-locking lookup of `mfa_login_challenges` -> `(cand_ch_id, cand_user_id, cand_org_id)`.
      Step 3: `L2 (users)` -> `L3 (mfa_login_challenges)` -> `L5 (user_mfa_authenticators)` ->
              `L6 (user_mfa_recovery_codes)` -> `L7 (INSERT user_sessions + user_session_mfa_states)`.
    """
    ensure_mfa_encryption_ready(settings)
    req_meta = extract_client_request_metadata(request, settings)
    canonical_ip = resolve_effective_client_ip(request, settings)
    ip_bytes = canonical_ip.encode("ascii") if canonical_ip else UNKNOWN_PEER_SENTINEL

    token_plausible = is_plausible_mfa_challenge_token(raw_challenge_token)
    challenge_hmac = (
        compute_mfa_challenge_hmac(str(raw_challenge_token), settings)
        if token_plausible
        else ""
    )

    # Non-locking preview to include per-(user, IP) rate-limit scope when challenge exists
    preview_user_id: str | None = None
    preview_org_id: str | None = None
    if token_plausible:
        try:
            row_prev = session.execute(
                select(
                    MfaLoginChallenge.user_id,
                    MfaLoginChallenge.organisation_id,
                ).where(MfaLoginChallenge.challenge_hmac == challenge_hmac)
            ).first()
            if row_prev is not None:
                preview_user_id = str(row_prev[0])
                preview_org_id = str(row_prev[1])
            session.rollback()
        except SQLAlchemyError as exc:
            _log_mfa_unavailable("challenge_preview_db", exc)
            session.rollback()
            raise_mfa_service_unavailable()

    rl_specs: list[tuple[str, str, int]] = [
        (
            "challenge_ip",
            _compute_mfa_rl_bucket_key(MFA_RL_CHALLENGE_IP_DOMAIN, ip_bytes, settings),
            settings.mfa_max_verify_attempts_per_ip,
        )
    ]
    if preview_user_id is not None:
        user_ip_raw = preview_user_id.encode("ascii") + b"|" + ip_bytes
        rl_specs.append(
            (
                "challenge_user_ip",
                _compute_mfa_rl_bucket_key(
                    MFA_RL_CHALLENGE_USER_IP_DOMAIN, user_ip_raw, settings
                ),
                settings.mfa_max_verify_attempts_per_user_ip,
            )
        )

    try:
        _enforce_mfa_rate_limit_tx(
            session,
            settings,
            bucket_specs=rl_specs,
            audit_event_type="auth.mfa.challenge.rate_limited",
            organisation_id=preview_org_id,
            user_id=preview_user_id,
            request=request,
        )
    except CatDomainError:
        raise
    except SQLAlchemyError as exc:
        _log_mfa_unavailable("rate_limit_db", exc)
        session.rollback()
        raise_mfa_service_unavailable()

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect = session.get_bind().dialect.name
        now = ensure_utc(now_override) or utcnow()
        _maybe_opportunistic_mfa_cleanup_unlocked_check(settings)

        if not token_plausible:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.challenge.failed",
                outcome="failure",
                client_meta=req_meta,
                metadata={"reason": "malformed_challenge_token"},
            )
            session.commit()
            raise_mfa_challenge_invalid()

        with session.no_autoflush:
            ident = session.execute(
                select(
                    MfaLoginChallenge.id,
                    MfaLoginChallenge.user_id,
                    MfaLoginChallenge.organisation_id,
                ).where(MfaLoginChallenge.challenge_hmac == challenge_hmac)
            ).first()

        if ident is None:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.challenge.failed",
                outcome="failure",
                client_meta=req_meta,
                metadata={"reason": "unknown_challenge"},
            )
            session.commit()
            raise_mfa_challenge_invalid()

        cand_ch_id, cand_user_id, cand_org_id = (
            str(ident[0]),
            str(ident[1]),
            str(ident[2]),
        )

        # Canonical Lock #2: `users` (`FOR UPDATE`)
        user_stmt = (
            select(User)
            .where(User.id == cand_user_id, User.organisation_id == cand_org_id)
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            target_user = session.scalar(user_stmt)

        # Canonical Lock #3: `mfa_login_challenges` (`id ASC FOR UPDATE`)
        ch_stmt = (
            select(MfaLoginChallenge)
            .where(
                or_(
                    MfaLoginChallenge.id == cand_ch_id,
                    and_(
                        MfaLoginChallenge.organisation_id == cand_org_id,
                        MfaLoginChallenge.user_id == cand_user_id,
                        MfaLoginChallenge.consumed_at.is_(None),
                        MfaLoginChallenge.revoked_at.is_(None),
                    ),
                )
            )
            .order_by(MfaLoginChallenge.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            ch_stmt = ch_stmt.with_for_update()
        with session.no_autoflush:
            locked_challenges = list(session.scalars(ch_stmt).all())

        ch_row = next(
            (
                c
                for c in locked_challenges
                if c.id == cand_ch_id and c.challenge_hmac == challenge_hmac
            ),
            None,
        )
        if ch_row is None:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.challenge.failed",
                outcome="failure",
                client_meta=req_meta,
                metadata={"reason": "unknown_challenge"},
            )
            session.commit()
            raise_mfa_challenge_invalid()

        ch_exp = ensure_utc(ch_row.expires_at)
        if (
            ch_row.consumed_at is not None
            or ch_row.revoked_at is not None
            or ch_exp is None
            or ch_exp <= now
            or ch_row.challenge_purpose != "mfa_verify"
            or ch_row.attempt_count >= ch_row.max_attempts
        ):
            reason = (
                "already_consumed"
                if ch_row.consumed_at is not None
                else (
                    "revoked"
                    if ch_row.revoked_at is not None
                    else (
                        "expired"
                        if (ch_exp is None or ch_exp <= now)
                        else (
                            "wrong_challenge_purpose"
                            if ch_row.challenge_purpose != "mfa_verify"
                            else "max_attempts_exceeded"
                        )
                    )
                )
            )
            if ch_row.consumed_at is None and ch_row.revoked_at is None and (ch_exp is None or ch_exp <= now):
                ch_row.revoked_at = now
                ch_row.revoked_reason = "expired"
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.challenge.failed",
                outcome="denied" if reason == "max_attempts_exceeded" else "failure",
                organisation_id=ch_row.organisation_id,
                user_id=ch_row.user_id,
                email_for_hmac=target_user.email if target_user is not None else None,
                client_meta=req_meta,
                metadata={"reason": reason},
            )
            session.commit()
            raise_mfa_challenge_invalid()

        if target_user is None or not target_user.is_active:
            ch_row.revoked_at = now
            ch_row.revoked_reason = "inactive_account"
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.challenge.failed",
                outcome="denied",
                organisation_id=ch_row.organisation_id,
                user_id=ch_row.user_id,
                email_for_hmac=target_user.email if target_user is not None else None,
                client_meta=req_meta,
                metadata={"reason": "inactive_account"},
            )
            session.commit()
            raise_mfa_challenge_invalid()

        # Canonical Lock #5: `user_mfa_authenticators` (`id ASC FOR UPDATE` + undefer secrets)
        auth_stmt = (
            select(UserMfaAuthenticator)
            .options(
                undefer(UserMfaAuthenticator.secret_nonce),
                undefer(UserMfaAuthenticator.secret_ciphertext),
            )
            .where(
                UserMfaAuthenticator.organisation_id == target_user.organisation_id,
                UserMfaAuthenticator.user_id == target_user.id,
                UserMfaAuthenticator.status == "enabled",
            )
            .order_by(UserMfaAuthenticator.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            auth_stmt = auth_stmt.with_for_update()
        with session.no_autoflush:
            auth_row = session.scalar(auth_stmt)

        if auth_row is None:
            ch_row.revoked_at = now
            ch_row.revoked_reason = "authenticator_missing"
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.challenge.failed",
                outcome="denied",
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                email_for_hmac=target_user.email,
                client_meta=req_meta,
                metadata={"reason": "authenticator_missing"},
            )
            session.commit()
            raise_mfa_challenge_invalid()

        # Verify factor (`L5` + `L6`)
        verified_ok, method_used, remaining_rc, fail_reason = _verify_factor_on_locked_authenticator(
            session,
            settings,
            auth_row=auth_row,
            raw_code=raw_code,
            now=now,
        )

        if not verified_ok:
            ch_row.attempt_count = int(ch_row.attempt_count or 0) + 1
            exhausted = ch_row.attempt_count >= ch_row.max_attempts
            if exhausted:
                ch_row.revoked_at = now
                ch_row.revoked_reason = "max_attempts_exceeded"
            record_auth_security_event(
                session,
                settings,
                event_type=(
                    "auth.mfa.challenge.locked" if exhausted else "auth.mfa.challenge.failed"
                ),
                outcome="denied" if exhausted else "failure",
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                email_for_hmac=target_user.email,
                client_meta=req_meta,
                metadata={
                    "reason": fail_reason,
                    "attempt_count": ch_row.attempt_count,
                    "max_attempts": ch_row.max_attempts,
                },
            )
            session.commit()
            if exhausted:
                raise_mfa_challenge_invalid()
            raise_mfa_code_invalid()

        # Atomically consume challenge (`L3`, already locked!) and supersede sibling open challenges
        ch_upd = session.execute(
            update(MfaLoginChallenge)
            .where(
                MfaLoginChallenge.id == ch_row.id,
                MfaLoginChallenge.consumed_at.is_(None),
                MfaLoginChallenge.revoked_at.is_(None),
                MfaLoginChallenge.expires_at > now,
            )
            .values(consumed_at=now, consumed_method=method_used)
            .execution_options(synchronize_session=False)
        )
        if (ch_upd.rowcount or 0) != 1:
            session.rollback()
            raise_mfa_challenge_invalid()

        ch_row.consumed_at = now
        ch_row.consumed_method = method_used
        for other_ch in locked_challenges:
            if other_ch.id != ch_row.id and other_ch.consumed_at is None and other_ch.revoked_at is None:
                other_ch.revoked_at = now
                other_ch.revoked_reason = "superseded"
        session.flush()

        # Canonical Lock #7: NOW create the authenticated WP-1 `UserSession` + `UserSessionMfaState`!
        raw_session_token, sess_row = create_user_session(
            session,
            target_user,
            settings,
            ip_masked=req_meta.ip_masked,
            user_agent_summary=req_meta.user_agent_summary,
        )
        record_session_mfa_verified_in_tx(
            session,
            session_id=sess_row.id,
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            mfa_method=method_used,
            now=now,
        )

        if method_used == "recovery_code":
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.recovery_code.used",
                outcome="success",
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                actor_id=target_user.id,
                session_id=sess_row.id,
                email_for_hmac=target_user.email,
                client_meta=req_meta,
                metadata={
                    "context": "login",
                    "remaining_recovery_codes": remaining_rc,
                },
            )
            if remaining_rc == 0:
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.mfa.recovery_codes.exhausted",
                    outcome="success",
                    organisation_id=target_user.organisation_id,
                    user_id=target_user.id,
                    actor_id=target_user.id,
                    session_id=sess_row.id,
                    email_for_hmac=target_user.email,
                    client_meta=req_meta,
                    metadata={"context": "login"},
                )

        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.challenge.succeeded",
            outcome="success",
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            actor_id=target_user.id,
            session_id=sess_row.id,
            email_for_hmac=target_user.email,
            client_meta=req_meta,
            metadata={
                "method": method_used,
                "remaining_recovery_codes": remaining_rc,
            },
        )
        record_auth_security_event(
            session,
            settings,
            event_type="auth.login.succeeded",
            outcome="success",
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            actor_id=target_user.id,
            session_id=sess_row.id,
            email_for_hmac=target_user.email,
            client_meta=req_meta,
            metadata={
                "role": target_user.role,
                "mfa_verified": True,
                "mfa_method": method_used,
            },
        )
        session.commit()

        user_payload = user_serializer(target_user)
        return {
            "status": "authenticated",
            "mfa_required": False,
            "mfa_verified": True,
            "mfa_method": method_used,
            "recovery_codes_remaining": remaining_rc,
            "access_token": raw_session_token,
            "token_type": "bearer",
            "session_id": sess_row.id,
            "expires_at": sess_row.expires_at.isoformat(),
            "idle_expires_at": session_idle_expires_at(sess_row, settings).isoformat(),
            "user": user_payload,
        }
    except CatDomainError:
        raise
    except (MfaCryptoUnavailableError, MfaSecretIntegrityError) as exc:
        _log_mfa_unavailable("factor_crypto", exc)
        session.rollback()
        _best_effort_crypto_error_audit(
            session,
            settings,
            organisation_id=preview_org_id,
            user_id=preview_user_id,
            request=request,
            error_kind=type(exc).__name__,
        )
        raise_mfa_service_unavailable()
    except SQLAlchemyError as exc:
        _log_mfa_unavailable("verification_db", exc)
        session.rollback()
        raise_mfa_service_unavailable()


# ── 8. Step-Up Authentication (`POST /api/v1/auth/mfa/challenge`) ────────────


def issue_mfa_step_up_grant(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext,
    scope: object,
    raw_current_password: str | None = None,
    raw_code: str | None = None,
    request: Request | None = None,
    now_override: datetime | None = None,
) -> dict[str, Any]:
    """Verify current credentials and issue a short-lived operation-scoped `MfaStepUpGrant` (`L4`)."""
    actor = revalidate_live_actor(session, actor, settings)
    if actor.auth_method != "session" or not actor.session_id:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "An authenticated Bearer session is required for step-up verification.",
            http_status=401,
        )

    try:
        scope_clean = validate_mfa_step_up_scope(scope)
        if scope_clean in ADMIN_ONLY_MFA_STEP_UP_SCOPES:
            require_roles(actor, {"admin"}, "issue administrative MFA step-up grant")
    except CatDomainError:
        session.rollback()
        raise
    # Snapshot password hash & MFA state before releasing `FOR SHARE` read lock
    snap_user = session.get(User, actor.user_id)
    if snap_user is None or not snap_user.is_active:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Authenticated account is inactive.",
            http_status=403,
        )
    snap_pw_hash = snap_user.password_hash
    snap_has_mfa = get_user_enabled_authenticator(
        session,
        organisation_id=actor.organisation_id,
        user_id=actor.user_id,
    ) is not None
    session.rollback()

    if snap_has_mfa:
        ensure_mfa_encryption_ready(settings)

    canonical_ip = resolve_effective_client_ip(request, settings)
    ip_bytes = canonical_ip.encode("ascii") if canonical_ip else UNKNOWN_PEER_SENTINEL

    try:
        _enforce_mfa_rate_limit_tx(
            session,
            settings,
            bucket_specs=[
                (
                    "stepup_user",
                    _compute_mfa_rl_bucket_key(
                        MFA_RL_STEPUP_USER_DOMAIN,
                        actor.user_id.encode("ascii"),
                        settings,
                    ),
                    settings.mfa_max_step_up_attempts_per_user,
                ),
                (
                    "stepup_ip",
                    _compute_mfa_rl_bucket_key(
                        MFA_RL_STEPUP_IP_DOMAIN,
                        ip_bytes,
                        settings,
                    ),
                    settings.mfa_max_step_up_attempts_per_ip,
                ),
            ],
            audit_event_type="auth.mfa.step_up.rate_limited",
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            request=request,
        )
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()

    # Evaluate `scrypt` outside database locks when supplied or required
    pw_supplied = bool(raw_current_password is not None and raw_current_password != "")
    pw_verified = False
    if pw_supplied:
        pw_verified = bool(
            snap_pw_hash and verify_password(raw_current_password or "", snap_pw_hash)
        )

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect = session.get_bind().dialect.name
        now = ensure_utc(now_override) or utcnow()

        # Canonical Lock #2: `users` (`FOR UPDATE`)
        user_stmt = (
            select(User)
            .where(User.id == actor.user_id, User.organisation_id == actor.organisation_id)
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            live_user = session.scalar(user_stmt)

        if live_user is None or not live_user.is_active:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Authenticated account is no longer active.",
                http_status=403,
            )
        if pw_supplied and live_user.password_hash != snap_pw_hash:
            pw_verified = False

        # Canonical Lock #4: existing open `mfa_step_up_grants` for this session (`id ASC FOR UPDATE`)
        su_stmt = (
            select(MfaStepUpGrant)
            .where(
                MfaStepUpGrant.organisation_id == actor.organisation_id,
                MfaStepUpGrant.user_id == actor.user_id,
                MfaStepUpGrant.session_id == actor.session_id,
                MfaStepUpGrant.consumed_at.is_(None),
                MfaStepUpGrant.revoked_at.is_(None),
            )
            .order_by(MfaStepUpGrant.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            su_stmt = su_stmt.with_for_update()
        with session.no_autoflush:
            prior_grants = list(session.scalars(su_stmt).all())

        # Canonical Lock #5: `user_mfa_authenticators` (`id ASC FOR UPDATE`)
        auth_stmt = (
            select(UserMfaAuthenticator)
            .options(
                undefer(UserMfaAuthenticator.secret_nonce),
                undefer(UserMfaAuthenticator.secret_ciphertext),
            )
            .where(
                UserMfaAuthenticator.organisation_id == actor.organisation_id,
                UserMfaAuthenticator.user_id == actor.user_id,
                UserMfaAuthenticator.status == "enabled",
            )
            .order_by(UserMfaAuthenticator.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            auth_stmt = auth_stmt.with_for_update()
        with session.no_autoflush:
            auth_row = session.scalar(auth_stmt)

        verified_method = ""
        remaining_rc: int | None = None

        if auth_row is not None:
            # MFA-enabled account: MUST verify TOTP or recovery code; if password also supplied, must match!
            if pw_supplied and not pw_verified:
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.mfa.step_up.failed",
                    outcome="failure",
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    actor_id=actor.user_id,
                    session_id=actor.session_id,
                    email_for_hmac=live_user.email,
                    request=request,
                    metadata={"reason": "invalid_password", "scope": scope_clean},
                )
                session.commit()
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "Invalid current password or authentication code.",
                    http_status=401,
                )
            if not raw_code:
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.mfa.step_up.failed",
                    outcome="failure",
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    actor_id=actor.user_id,
                    session_id=actor.session_id,
                    email_for_hmac=live_user.email,
                    request=request,
                    metadata={"reason": "missing_mfa_code", "scope": scope_clean},
                )
                session.commit()
                raise_mfa_code_invalid()

            factor_ok, factor_method, rem_rc, fail_reason = _verify_factor_on_locked_authenticator(
                session,
                settings,
                auth_row=auth_row,
                raw_code=raw_code,
                now=now,
            )
            if not factor_ok:
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.mfa.step_up.failed",
                    outcome="failure",
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    actor_id=actor.user_id,
                    session_id=actor.session_id,
                    email_for_hmac=live_user.email,
                    request=request,
                    metadata={"reason": fail_reason, "scope": scope_clean},
                )
                session.commit()
                raise_mfa_code_invalid()

            remaining_rc = rem_rc
            verified_method = (
                f"password_and_{factor_method}" if pw_supplied else factor_method
            )
            if factor_method == "recovery_code":
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.mfa.recovery_code.used",
                    outcome="success",
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    actor_id=actor.user_id,
                    session_id=actor.session_id,
                    email_for_hmac=live_user.email,
                    request=request,
                    metadata={
                        "context": "step_up",
                        "remaining_recovery_codes": rem_rc,
                    },
                )
                if rem_rc == 0:
                    record_auth_security_event(
                        session,
                        settings,
                        event_type="auth.mfa.recovery_codes.exhausted",
                        outcome="success",
                        organisation_id=actor.organisation_id,
                        user_id=actor.user_id,
                        actor_id=actor.user_id,
                        session_id=actor.session_id,
                        email_for_hmac=live_user.email,
                        request=request,
                        metadata={"context": "step_up"},
                    )
        else:
            # Non-MFA account: MUST verify current password!
            if not pw_supplied or not pw_verified:
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.mfa.step_up.failed",
                    outcome="failure",
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    actor_id=actor.user_id,
                    session_id=actor.session_id,
                    email_for_hmac=live_user.email,
                    request=request,
                    metadata={"reason": "invalid_password", "scope": scope_clean},
                )
                session.commit()
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "Current password is incorrect.",
                    http_status=401,
                )
            verified_method = "password"

        # Supersede prior open step-up grants on this session (`L4` already locked!)
        for old_su in prior_grants:
            old_su.revoked_at = now
            old_su.revoked_reason = "superseded"

        raw_step_up_token = generate_raw_mfa_step_up_token()
        token_hmac = compute_mfa_step_up_hmac(raw_step_up_token, settings)
        expires_at = now + timedelta(seconds=settings.mfa_step_up_ttl_seconds)

        new_grant = MfaStepUpGrant(
            id=str(uuid.uuid4()),
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            session_id=actor.session_id,
            token_hmac=token_hmac,
            scope=scope_clean,
            verified_method=verified_method,
            expires_at=expires_at,
            created_at=now,
        )
        session.add(new_grant)
        session.flush()

        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.step_up.succeeded",
            outcome="success",
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=live_user.email,
            request=request,
            metadata={
                "scope": scope_clean,
                "verified_method": verified_method,
                "expires_in_seconds": settings.mfa_step_up_ttl_seconds,
            },
        )
        session.commit()

        res: dict[str, Any] = {
            "status": "verified",
            "step_up_token": raw_step_up_token,
            "scope": scope_clean,
            "verified_method": verified_method,
            "expires_at": expires_at.isoformat(),
            "expires_in_seconds": settings.mfa_step_up_ttl_seconds,
        }
        if remaining_rc is not None:
            res["recovery_codes_remaining"] = remaining_rc
        return res
    except CatDomainError:
        raise
    except (MfaCryptoUnavailableError, MfaSecretIntegrityError) as exc:
        session.rollback()
        _best_effort_crypto_error_audit(
            session,
            settings,
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            request=request,
            error_kind=type(exc).__name__,
        )
        raise_mfa_service_unavailable()
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()


def _lock_and_validate_step_up_grant(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    user_id: str,
    session_id: str | None,
    raw_step_up_token: object,
    expected_scope: str,
    require_mfa_factor_when_enabled: bool,
    user_has_enabled_mfa: bool,
    consume: bool,
    now: datetime,
) -> MfaStepUpGrant:
    """Validate (and optionally consume) an operation-scoped, session-bound `MfaStepUpGrant` (`L4`)."""
    expected_scope_clean = validate_mfa_step_up_scope(expected_scope)
    if not session_id or not is_plausible_mfa_step_up_token(raw_step_up_token):
        raise_mfa_step_up_required()

    token_hmac = compute_mfa_step_up_hmac(str(raw_step_up_token), settings)
    dialect = session.get_bind().dialect.name

    su_stmt = (
        select(MfaStepUpGrant)
        .where(
            MfaStepUpGrant.organisation_id == organisation_id,
            MfaStepUpGrant.user_id == user_id,
            MfaStepUpGrant.session_id == session_id,
            MfaStepUpGrant.token_hmac == token_hmac,
        )
        .order_by(MfaStepUpGrant.id.asc())
        .execution_options(populate_existing=True)
    )
    if dialect == "postgresql":
        su_stmt = su_stmt.with_for_update()
    with session.no_autoflush:
        grant = session.scalar(su_stmt)

    if grant is None:
        raise_mfa_step_up_required()

    exp = ensure_utc(grant.expires_at)
    if (
        grant.consumed_at is not None
        or grant.revoked_at is not None
        or exp is None
        or exp <= now
    ):
        raise_mfa_step_up_required()

    stored_scope = grant.scope if isinstance(grant.scope, str) else ""
    if (
        stored_scope not in ALLOWED_MFA_STEP_UP_SCOPES
        or not hmac.compare_digest(
            stored_scope.encode("utf-8"),
            expected_scope_clean.encode("utf-8"),
        )
    ):
        raise_mfa_step_up_required()

    # Defense-in-depth: verify the bound UserSession is still active & unrevoked even if
    # a caller invokes step-up validation without prior revalidate_live_actor().
    with session.no_autoflush:
        live_sess = session.get(UserSession, session_id)
    sess_exp = ensure_utc(live_sess.expires_at) if live_sess is not None else None
    if (
        live_sess is None
        or live_sess.user_id != user_id
        or live_sess.organisation_id != organisation_id
        or live_sess.revoked_at is not None
        or sess_exp is None
        or sess_exp <= now
    ):
        grant.revoked_at = now
        grant.revoked_reason = "session_revoked"
        session.flush()
        raise_mfa_step_up_required()

    if require_mfa_factor_when_enabled and user_has_enabled_mfa:
        if grant.verified_method not in (
            "totp",
            "recovery_code",
            "password_and_totp",
            "password_and_recovery_code",
        ):
            raise_mfa_step_up_required()

    if consume:
        upd = session.execute(
            update(MfaStepUpGrant)
            .where(
                MfaStepUpGrant.id == grant.id,
                MfaStepUpGrant.scope == expected_scope_clean,
                MfaStepUpGrant.consumed_at.is_(None),
                MfaStepUpGrant.revoked_at.is_(None),
                MfaStepUpGrant.expires_at > now,
            )
            .values(consumed_at=now)
            .execution_options(synchronize_session=False)
        )
        if (upd.rowcount or 0) != 1:
            raise_mfa_step_up_required()
        grant.consumed_at = now
        session.flush()

    return grant


# ── 9. MFA Status, Enrollment Start & Enrollment Confirm ─────────────────────


def get_own_mfa_status(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext,
) -> dict[str, Any]:
    now = utcnow()
    auths = session.scalars(
        select(UserMfaAuthenticator).where(
            UserMfaAuthenticator.organisation_id == actor.organisation_id,
            UserMfaAuthenticator.user_id == actor.user_id,
        )
    ).all()
    enabled_auth = next((a for a in auths if a.status == "enabled"), None)
    pending_auth = next(
        (
            a
            for a in auths
            if a.status == "pending"
            and a.pending_expires_at is not None
            and ensure_utc(a.pending_expires_at) > now
        ),
        None,
    )
    remaining_rc = 0
    if enabled_auth is not None:
        remaining_rc = int(
            session.scalar(
                select(func.count(UserMfaRecoveryCode.id)).where(
                    UserMfaRecoveryCode.authenticator_id == enabled_auth.id,
                    UserMfaRecoveryCode.generation_no == enabled_auth.recovery_generation,
                    UserMfaRecoveryCode.consumed_at.is_(None),
                )
            )
            or 0
        )

    required_roles = get_org_required_mfa_roles(session, actor.organisation_id)
    role_required = actor.role in required_roles
    return {
        "mfa_enabled": enabled_auth is not None,
        "enrolled_at": enabled_auth.enrolled_at.isoformat() if (enabled_auth and enabled_auth.enrolled_at) else None,
        "key_version": enabled_auth.key_version if enabled_auth else None,
        "last_verified_at": (
            enabled_auth.last_verified_at.isoformat()
            if (enabled_auth and enabled_auth.last_verified_at)
            else None
        ),
        "remaining_recovery_codes": remaining_rc,
        "recovery_codes_remaining": remaining_rc,
        "pending_enrollment": pending_auth is not None,
        "has_pending_enrollment": pending_auth is not None,
        "pending_expires_at": (
            pending_auth.pending_expires_at.isoformat()
            if (pending_auth and pending_auth.pending_expires_at)
            else None
        ),
        "mfa_required_by_org": role_required,
        "org_mfa_required_for_role": role_required,
        "org_required_roles": required_roles,
        "org_required_mfa_roles": required_roles,
        "can_disable_mfa": bool(enabled_auth is not None and not role_required),
        "issuer": settings.mfa_issuer_name.strip(),
    }


def start_mfa_enrollment(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext | None,
    raw_step_up_token: str | None = None,
    raw_challenge_token: str | None = None,
    request: Request | None = None,
    now_override: datetime | None = None,
) -> dict[str, Any]:
    """Start TOTP enrollment (pending encrypted secret + one-time secret & `otpauth://` URI).

    Supports:
    - Mode A (Authenticated Account Security): requires active `UserSession` + valid `step_up_token`.
    - Mode B (Mandatory Policy Login Flow): requires valid unconsumed `mfa_enroll` `challenge_token`.
    """
    ensure_mfa_encryption_ready(settings)
    req_meta = extract_client_request_metadata(request, settings)

    if actor is not None:
        actor = revalidate_live_actor(session, actor, settings)
        if actor.auth_method != "session" or not actor.session_id:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "An authenticated Bearer session is required to enroll MFA.",
                http_status=401,
            )
        session.rollback()

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect = session.get_bind().dialect.name
        now = ensure_utc(now_override) or utcnow()

        target_user: User | None = None
        active_session_id: str | None = None
        enroll_mode = "authenticated_step_up"

        if actor is not None:
            active_session_id = actor.session_id
            user_stmt = (
                select(User)
                .where(User.id == actor.user_id, User.organisation_id == actor.organisation_id)
                .execution_options(populate_existing=True)
            )
            if dialect == "postgresql":
                user_stmt = user_stmt.with_for_update()
            with session.no_autoflush:
                target_user = session.scalar(user_stmt)
            if target_user is None or not target_user.is_active:
                session.rollback()
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "Authenticated account is inactive.",
                    http_status=403,
                )

            # Canonical Lock #4: validate (without consuming yet) `mfa_step_up_grants`
            try:
                _lock_and_validate_step_up_grant(
                    session,
                    settings,
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    session_id=actor.session_id,
                    raw_step_up_token=raw_step_up_token,
                    expected_scope=MFA_STEP_UP_SCOPE_ENROLL,
                    require_mfa_factor_when_enabled=False,
                    user_has_enabled_mfa=False,
                    consume=False,
                    now=now,
                )
            except CatDomainError:
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.mfa.enrollment.denied",
                    outcome="denied",
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    actor_id=actor.user_id,
                    session_id=actor.session_id,
                    email_for_hmac=target_user.email,
                    client_meta=req_meta,
                    metadata={
                        "reason": "step_up_required",
                        "expected_scope": MFA_STEP_UP_SCOPE_ENROLL,
                    },
                )
                session.commit()
                raise
        else:
            enroll_mode = "mandatory_login_challenge"
            if not is_plausible_mfa_challenge_token(raw_challenge_token):
                session.rollback()
                raise_mfa_challenge_invalid()
            ch_hmac = compute_mfa_challenge_hmac(str(raw_challenge_token), settings)
            with session.no_autoflush:
                ident = session.execute(
                    select(
                        MfaLoginChallenge.id,
                        MfaLoginChallenge.user_id,
                        MfaLoginChallenge.organisation_id,
                    ).where(MfaLoginChallenge.challenge_hmac == ch_hmac)
                ).first()
            if ident is None:
                session.rollback()
                raise_mfa_challenge_invalid()
            cand_ch_id, cand_uid, cand_oid = str(ident[0]), str(ident[1]), str(ident[2])

            # Canonical Lock #2: `users` (`FOR UPDATE`)
            user_stmt = (
                select(User)
                .where(User.id == cand_uid, User.organisation_id == cand_oid)
                .execution_options(populate_existing=True)
            )
            if dialect == "postgresql":
                user_stmt = user_stmt.with_for_update()
            with session.no_autoflush:
                target_user = session.scalar(user_stmt)

            # Canonical Lock #3: `mfa_login_challenges` (`FOR UPDATE`)
            ch_stmt = (
                select(MfaLoginChallenge)
                .where(
                    MfaLoginChallenge.id == cand_ch_id,
                    MfaLoginChallenge.challenge_hmac == ch_hmac,
                )
                .execution_options(populate_existing=True)
            )
            if dialect == "postgresql":
                ch_stmt = ch_stmt.with_for_update()
            with session.no_autoflush:
                ch_row = session.scalar(ch_stmt)

            ch_exp = ensure_utc(ch_row.expires_at) if ch_row is not None else None
            if (
                target_user is None
                or not target_user.is_active
                or ch_row is None
                or ch_row.challenge_purpose != "mfa_enroll"
                or ch_row.consumed_at is not None
                or ch_row.revoked_at is not None
                or ch_exp is None
                or ch_exp <= now
                or ch_row.attempt_count >= ch_row.max_attempts
            ):
                if (
                    ch_row is not None
                    and ch_row.consumed_at is None
                    and ch_row.revoked_at is None
                    and (ch_exp is None or ch_exp <= now)
                ):
                    ch_row.revoked_at = now
                    ch_row.revoked_reason = "expired"
                    session.commit()
                else:
                    session.rollback()
                raise_mfa_challenge_invalid()

        assert target_user is not None

        # Canonical Lock #5: `user_mfa_authenticators` (`id ASC FOR UPDATE`)
        auth_stmt = (
            select(UserMfaAuthenticator)
            .where(
                UserMfaAuthenticator.organisation_id == target_user.organisation_id,
                UserMfaAuthenticator.user_id == target_user.id,
            )
            .order_by(UserMfaAuthenticator.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            auth_stmt = auth_stmt.with_for_update()
        with session.no_autoflush:
            existing_auths = list(session.scalars(auth_stmt).all())

        if any(a.status == "enabled" for a in existing_auths):
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.MFA_POLICY_VIOLATION,
                "Multi-factor authentication is already enabled for this account.",
                http_status=409,
                recovery_hint="Disable existing MFA with step-up verification before enrolling a new authenticator.",
            )

        for stale_pending in existing_auths:
            if stale_pending.status == "pending":
                session.delete(stale_pending)
        session.flush()

        new_auth_id = str(uuid.uuid4())
        raw_secret_bytes = generate_totp_secret_bytes()
        secret_b32 = encode_totp_secret_base32(raw_secret_bytes)
        otpauth_uri = build_totp_provisioning_uri(
            raw_secret_bytes=raw_secret_bytes,
            account_email=target_user.email,
            issuer_name=settings.mfa_issuer_name,
            digits=TOTP_DEFAULT_DIGITS,
            period_seconds=TOTP_DEFAULT_PERIOD_SECONDS,
            algorithm=TOTP_DEFAULT_ALGORITHM,
        )
        key_version, nonce, ciphertext = encrypt_totp_secret(
            settings,
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            authenticator_id=new_auth_id,
            raw_secret_bytes=raw_secret_bytes,
        )
        pending_expires_at = now + timedelta(seconds=settings.mfa_pending_enrollment_ttl_seconds)

        pending_row = UserMfaAuthenticator(
            id=new_auth_id,
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            status="pending",
            key_version=key_version,
            secret_nonce=nonce,
            secret_ciphertext=ciphertext,
            algorithm=TOTP_DEFAULT_ALGORITHM,
            digits=TOTP_DEFAULT_DIGITS,
            period_seconds=TOTP_DEFAULT_PERIOD_SECONDS,
            last_accepted_counter=None,
            recovery_generation=0,
            pending_expires_at=pending_expires_at,
            enrolled_at=None,
            last_verified_at=None,
            created_at=now,
            updated_at=now,
        )
        session.add(pending_row)
        session.flush()

        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.enrollment.started",
            outcome="success",
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            actor_id=target_user.id,
            session_id=active_session_id,
            email_for_hmac=target_user.email,
            client_meta=req_meta,
            metadata={
                "enrollment_mode": enroll_mode,
                "key_version": key_version,
                "expires_in_seconds": settings.mfa_pending_enrollment_ttl_seconds,
            },
        )
        session.commit()

        return {
            "status": "pending_confirmation",
            "enrollment_id": new_auth_id,
            "secret": secret_b32,
            "otpauth_uri": otpauth_uri,
            "issuer": settings.mfa_issuer_name.strip(),
            "account_name": target_user.email,
            "algorithm": TOTP_DEFAULT_ALGORITHM,
            "digits": TOTP_DEFAULT_DIGITS,
            "period_seconds": TOTP_DEFAULT_PERIOD_SECONDS,
            "expires_at": pending_expires_at.isoformat(),
        }
    except CatDomainError:
        raise
    except (MfaCryptoUnavailableError, MfaSecretIntegrityError) as exc:
        session.rollback()
        _best_effort_crypto_error_audit(
            session,
            settings,
            organisation_id=actor.organisation_id if actor else None,
            user_id=actor.user_id if actor else None,
            request=request,
            error_kind=type(exc).__name__,
        )
        raise_mfa_service_unavailable()
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()


def confirm_mfa_enrollment(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext | None,
    raw_code: object,
    raw_step_up_token: str | None = None,
    raw_challenge_token: str | None = None,
    user_serializer: Callable[[User], dict[str, Any]] | None = None,
    request: Request | None = None,
    now_override: datetime | None = None,
) -> dict[str, Any]:
    """Confirm pending TOTP enrollment, generate 10 single-use recovery codes, and revoke other sessions."""
    ensure_mfa_encryption_ready(settings)
    req_meta = extract_client_request_metadata(request, settings)
    canonical_ip = resolve_effective_client_ip(request, settings)
    ip_bytes = canonical_ip.encode("ascii") if canonical_ip else UNKNOWN_PEER_SENTINEL

    if actor is not None:
        actor = revalidate_live_actor(session, actor, settings)
        if actor.auth_method != "session" or not actor.session_id:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "An authenticated Bearer session is required to confirm MFA enrollment.",
                http_status=401,
            )
        session.rollback()

    try:
        _enforce_mfa_rate_limit_tx(
            session,
            settings,
            bucket_specs=[
                (
                    "challenge_ip",
                    _compute_mfa_rl_bucket_key(MFA_RL_CHALLENGE_IP_DOMAIN, ip_bytes, settings),
                    settings.mfa_max_verify_attempts_per_ip,
                )
            ],
            audit_event_type="auth.mfa.enrollment.rate_limited",
            organisation_id=actor.organisation_id if actor else None,
            user_id=actor.user_id if actor else None,
            request=request,
        )
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect = session.get_bind().dialect.name
        now = ensure_utc(now_override) or utcnow()

        target_user: User | None = None
        active_session_id: str | None = None
        locked_challenge: MfaLoginChallenge | None = None
        sibling_challenges: list[MfaLoginChallenge] = []
        locked_step_up: MfaStepUpGrant | None = None

        if actor is not None:
            active_session_id = actor.session_id
            # Canonical Lock #2: `users`
            user_stmt = (
                select(User)
                .where(User.id == actor.user_id, User.organisation_id == actor.organisation_id)
                .execution_options(populate_existing=True)
            )
            if dialect == "postgresql":
                user_stmt = user_stmt.with_for_update()
            with session.no_autoflush:
                target_user = session.scalar(user_stmt)
            if target_user is None or not target_user.is_active:
                session.rollback()
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "Authenticated account is inactive.",
                    http_status=403,
                )

            # Canonical Lock #3: open challenges (to revoke once confirmed)
            ch_open_stmt = (
                select(MfaLoginChallenge)
                .where(
                    MfaLoginChallenge.organisation_id == actor.organisation_id,
                    MfaLoginChallenge.user_id == actor.user_id,
                    MfaLoginChallenge.consumed_at.is_(None),
                    MfaLoginChallenge.revoked_at.is_(None),
                )
                .order_by(MfaLoginChallenge.id.asc())
                .execution_options(populate_existing=True)
            )
            if dialect == "postgresql":
                ch_open_stmt = ch_open_stmt.with_for_update()
            with session.no_autoflush:
                sibling_challenges = list(session.scalars(ch_open_stmt).all())

            # Canonical Lock #4: validate step-up grant (consume only after TOTP code succeeds!)
            try:
                locked_step_up = _lock_and_validate_step_up_grant(
                    session,
                    settings,
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    session_id=actor.session_id,
                    raw_step_up_token=raw_step_up_token,
                    expected_scope=MFA_STEP_UP_SCOPE_ENROLL,
                    require_mfa_factor_when_enabled=False,
                    user_has_enabled_mfa=False,
                    consume=False,
                    now=now,
                )
            except CatDomainError:
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.mfa.enrollment.denied",
                    outcome="denied",
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    actor_id=actor.user_id,
                    session_id=actor.session_id,
                    email_for_hmac=target_user.email,
                    client_meta=req_meta,
                    metadata={
                        "reason": "step_up_required",
                        "expected_scope": MFA_STEP_UP_SCOPE_ENROLL,
                    },
                )
                session.commit()
                raise
        else:
            if not is_plausible_mfa_challenge_token(raw_challenge_token):
                session.rollback()
                raise_mfa_challenge_invalid()
            ch_hmac = compute_mfa_challenge_hmac(str(raw_challenge_token), settings)
            with session.no_autoflush:
                ident = session.execute(
                    select(
                        MfaLoginChallenge.id,
                        MfaLoginChallenge.user_id,
                        MfaLoginChallenge.organisation_id,
                    ).where(MfaLoginChallenge.challenge_hmac == ch_hmac)
                ).first()
            if ident is None:
                session.rollback()
                raise_mfa_challenge_invalid()
            cand_ch_id, cand_uid, cand_oid = str(ident[0]), str(ident[1]), str(ident[2])

            # Canonical Lock #2: `users`
            user_stmt = (
                select(User)
                .where(User.id == cand_uid, User.organisation_id == cand_oid)
                .execution_options(populate_existing=True)
            )
            if dialect == "postgresql":
                user_stmt = user_stmt.with_for_update()
            with session.no_autoflush:
                target_user = session.scalar(user_stmt)

            # Canonical Lock #3: `mfa_login_challenges` (`id ASC FOR UPDATE`)
            ch_stmt = (
                select(MfaLoginChallenge)
                .where(
                    or_(
                        MfaLoginChallenge.id == cand_ch_id,
                        and_(
                            MfaLoginChallenge.organisation_id == cand_oid,
                            MfaLoginChallenge.user_id == cand_uid,
                            MfaLoginChallenge.consumed_at.is_(None),
                            MfaLoginChallenge.revoked_at.is_(None),
                        ),
                    )
                )
                .order_by(MfaLoginChallenge.id.asc())
                .execution_options(populate_existing=True)
            )
            if dialect == "postgresql":
                ch_stmt = ch_stmt.with_for_update()
            with session.no_autoflush:
                all_ch = list(session.scalars(ch_stmt).all())

            locked_challenge = next(
                (c for c in all_ch if c.id == cand_ch_id and c.challenge_hmac == ch_hmac),
                None,
            )
            sibling_challenges = [c for c in all_ch if c.id != cand_ch_id]
            ch_exp = ensure_utc(locked_challenge.expires_at) if locked_challenge else None
            if (
                target_user is None
                or not target_user.is_active
                or locked_challenge is None
                or locked_challenge.challenge_purpose != "mfa_enroll"
                or locked_challenge.consumed_at is not None
                or locked_challenge.revoked_at is not None
                or ch_exp is None
                or ch_exp <= now
                or locked_challenge.attempt_count >= locked_challenge.max_attempts
            ):
                if (
                    locked_challenge is not None
                    and locked_challenge.consumed_at is None
                    and locked_challenge.revoked_at is None
                    and (ch_exp is None or ch_exp <= now)
                ):
                    locked_challenge.revoked_at = now
                    locked_challenge.revoked_reason = "expired"
                    session.commit()
                else:
                    session.rollback()
                raise_mfa_challenge_invalid()

        assert target_user is not None

        # Canonical Lock #5: `user_mfa_authenticators` (`id ASC FOR UPDATE` + undefer secrets)
        auth_stmt = (
            select(UserMfaAuthenticator)
            .options(
                undefer(UserMfaAuthenticator.secret_nonce),
                undefer(UserMfaAuthenticator.secret_ciphertext),
            )
            .where(
                UserMfaAuthenticator.organisation_id == target_user.organisation_id,
                UserMfaAuthenticator.user_id == target_user.id,
            )
            .order_by(UserMfaAuthenticator.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            auth_stmt = auth_stmt.with_for_update()
        with session.no_autoflush:
            auth_rows = list(session.scalars(auth_stmt).all())

        if any(a.status == "enabled" for a in auth_rows):
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.MFA_POLICY_VIOLATION,
                "Multi-factor authentication is already enabled for this account.",
                http_status=409,
            )

        pending_row = next((a for a in auth_rows if a.status == "pending"), None)
        pend_exp = ensure_utc(pending_row.pending_expires_at) if pending_row else None
        if pending_row is None or pend_exp is None or pend_exp <= now:
            if pending_row is not None:
                session.delete(pending_row)
                session.commit()
            else:
                session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.MFA_POLICY_VIOLATION,
                "No active MFA enrollment is pending confirmation, or enrollment has expired.",
                http_status=400,
                recovery_hint="Start a new MFA enrollment and scan the new QR code.",
            )

        raw_secret, _ = decrypt_totp_secret(
            settings,
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            authenticator_id=pending_row.id,
            key_version=pending_row.key_version,
            nonce=pending_row.secret_nonce,
            ciphertext=pending_row.secret_ciphertext,
        )
        totp_ok, accepted_counter, fail_reason = verify_totp_code_window(
            raw_secret,
            raw_code,
            now_timestamp=now.timestamp(),
            last_accepted_counter=None,
            digits=pending_row.digits,
            period_seconds=pending_row.period_seconds,
            algorithm=pending_row.algorithm,
        )
        if not totp_ok or accepted_counter is None:
            if locked_challenge is not None:
                locked_challenge.attempt_count = int(locked_challenge.attempt_count or 0) + 1
                if locked_challenge.attempt_count >= locked_challenge.max_attempts:
                    locked_challenge.revoked_at = now
                    locked_challenge.revoked_reason = "max_attempts_exceeded"
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.enrollment.confirm_failed",
                outcome="failure",
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                actor_id=target_user.id,
                session_id=active_session_id,
                email_for_hmac=target_user.email,
                client_meta=req_meta,
                metadata={"reason": fail_reason},
            )
            session.commit()
            raise_mfa_code_invalid()

        # Consume step-up grant (`L4`) or mandatory login challenge (`L3`) now that TOTP is verified!
        if locked_step_up is not None:
            su_upd = session.execute(
                update(MfaStepUpGrant)
                .where(
                    MfaStepUpGrant.id == locked_step_up.id,
                    MfaStepUpGrant.scope == MFA_STEP_UP_SCOPE_ENROLL,
                    MfaStepUpGrant.consumed_at.is_(None),
                    MfaStepUpGrant.revoked_at.is_(None),
                    MfaStepUpGrant.expires_at > now,
                )
                .values(consumed_at=now)
                .execution_options(synchronize_session=False)
            )
            if (su_upd.rowcount or 0) != 1:
                session.rollback()
                raise_mfa_step_up_required()
            locked_step_up.consumed_at = now

        if locked_challenge is not None:
            ch_upd = session.execute(
                update(MfaLoginChallenge)
                .where(
                    MfaLoginChallenge.id == locked_challenge.id,
                    MfaLoginChallenge.consumed_at.is_(None),
                    MfaLoginChallenge.revoked_at.is_(None),
                    MfaLoginChallenge.expires_at > now,
                )
                .values(consumed_at=now, consumed_method="totp_enrollment")
                .execution_options(synchronize_session=False)
            )
            if (ch_upd.rowcount or 0) != 1:
                session.rollback()
                raise_mfa_challenge_invalid()
            locked_challenge.consumed_at = now
            locked_challenge.consumed_method = "totp_enrollment"

        for sib in sibling_challenges:
            if sib.consumed_at is None and sib.revoked_at is None:
                sib.revoked_at = now
                sib.revoked_reason = "mfa_enrolled"

        # Activate `UserMfaAuthenticator` (`L5`)
        generation_no = 1
        pending_row.status = "enabled"
        pending_row.pending_expires_at = None
        pending_row.enrolled_at = now
        pending_row.last_verified_at = now
        pending_row.last_accepted_counter = accepted_counter
        pending_row.recovery_generation = generation_no
        pending_row.updated_at = now
        session.flush()

        # Canonical Lock #6: insert 10 hashed single-use `UserMfaRecoveryCode` rows
        plaintext_recovery_codes = generate_recovery_codes(RECOVERY_CODE_COUNT)
        for formatted_rc in plaintext_recovery_codes:
            canonical_rc = normalize_recovery_code(formatted_rc)
            assert canonical_rc is not None
            rc_hmac = compute_recovery_code_hmac(
                settings,
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                authenticator_id=pending_row.id,
                generation_no=generation_no,
                canonical_code=canonical_rc,
            )
            session.add(
                UserMfaRecoveryCode(
                    id=str(uuid.uuid4()),
                    authenticator_id=pending_row.id,
                    organisation_id=target_user.organisation_id,
                    user_id=target_user.id,
                    generation_no=generation_no,
                    code_hmac=rc_hmac,
                    consumed_at=None,
                    created_at=now,
                )
            )
        session.flush()

        # Canonical Lock #7: revoke other `UserSession`s & mark/issue MFA-verified session
        session_payload: dict[str, Any] | None = None
        if active_session_id is not None:
            revoked_sessions_count = revoke_user_sessions(
                session,
                user_id=target_user.id,
                organisation_id=target_user.organisation_id,
                reason="mfa_enabled",
                revoked_by_user_id=target_user.id,
                exclude_session_id=active_session_id,
            )
            record_session_mfa_verified_in_tx(
                session,
                session_id=active_session_id,
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                mfa_method="totp",
                now=now,
            )
        else:
            revoked_sessions_count = revoke_user_sessions(
                session,
                user_id=target_user.id,
                organisation_id=target_user.organisation_id,
                reason="mfa_enabled",
                revoked_by_user_id=target_user.id,
                exclude_session_id=None,
            )
            raw_sess_tok, new_sess = create_user_session(
                session,
                target_user,
                settings,
                ip_masked=req_meta.ip_masked,
                user_agent_summary=req_meta.user_agent_summary,
            )
            active_session_id = new_sess.id
            record_session_mfa_verified_in_tx(
                session,
                session_id=new_sess.id,
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                mfa_method="totp",
                now=now,
            )
            session_payload = {
                "access_token": raw_sess_tok,
                "token_type": "bearer",
                "session_id": new_sess.id,
                "expires_at": new_sess.expires_at.isoformat(),
                "idle_expires_at": session_idle_expires_at(new_sess, settings).isoformat(),
                "user": user_serializer(target_user) if user_serializer else {"id": target_user.id},
            }

        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.enrollment.confirmed",
            outcome="success",
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            actor_id=target_user.id,
            session_id=active_session_id,
            email_for_hmac=target_user.email,
            client_meta=req_meta,
            metadata={
                "key_version": pending_row.key_version,
                "recovery_codes_issued": len(plaintext_recovery_codes),
                "revoked_other_sessions_count": revoked_sessions_count,
                "enrollment_mode": (
                    "mandatory_login_challenge"
                    if locked_challenge is not None
                    else "authenticated_step_up"
                ),
            },
        )
        if session_payload is not None:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.login.succeeded",
                outcome="success",
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                actor_id=target_user.id,
                session_id=active_session_id,
                email_for_hmac=target_user.email,
                client_meta=req_meta,
                metadata={
                    "role": target_user.role,
                    "mfa_verified": True,
                    "mfa_method": "totp_enrollment",
                },
            )
        session.commit()

        result: dict[str, Any] = {
            "status": "mfa_enabled",
            "mfa_enabled": True,
            "enrolled_at": now.isoformat(),
            "recovery_codes": plaintext_recovery_codes,
            "recovery_codes_count": len(plaintext_recovery_codes),
            "recovery_codes_remaining": len(plaintext_recovery_codes),
            "revoked_other_sessions_count": revoked_sessions_count,
        }
        if session_payload is not None:
            result["session"] = session_payload
            result.update(session_payload)
        return result
    except IntegrityError:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.MFA_POLICY_VIOLATION,
            "Multi-factor authentication is already enabled for this account.",
            http_status=409,
        )
    except CatDomainError:
        raise
    except (MfaCryptoUnavailableError, MfaSecretIntegrityError) as exc:
        session.rollback()
        _best_effort_crypto_error_audit(
            session,
            settings,
            organisation_id=actor.organisation_id if actor else None,
            user_id=actor.user_id if actor else None,
            request=request,
            error_kind=type(exc).__name__,
        )
        raise_mfa_service_unavailable()
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()


# ── 10. Disable Own MFA & Regenerate Recovery Codes ──────────────────────────


def disable_own_mfa(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext,
    raw_step_up_token: object,
    request: Request | None = None,
) -> dict[str, Any]:
    """Disable own MFA after backend MFA-factor step-up; blocked if org policy mandates MFA."""
    actor = revalidate_live_actor(session, actor, settings)
    if actor.auth_method != "session" or not actor.session_id:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "An authenticated Bearer session is required to disable MFA.",
            http_status=401,
        )
    session.rollback()

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect = session.get_bind().dialect.name
        now = utcnow()

        # Canonical Lock #2: `users`
        user_stmt = (
            select(User)
            .where(User.id == actor.user_id, User.organisation_id == actor.organisation_id)
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            live_user = session.scalar(user_stmt)
        if live_user is None or not live_user.is_active:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Authenticated account is inactive.",
                http_status=403,
            )

        if is_role_mfa_required_for_org(
            session,
            organisation_id=actor.organisation_id,
            role=live_user.role,
        ):
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.disable_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=live_user.email,
                request=request,
                metadata={"reason": "required_by_org_policy", "role": live_user.role},
            )
            session.commit()
            raise CatDomainError(
                DiagnosticErrorCode.MFA_POLICY_VIOLATION,
                f"Your organisation requires multi-factor authentication for the '{live_user.role}' role.",
                http_status=403,
                recovery_hint="Contact an organisation administrator if you need to rotate your authenticator.",
            )

        # Canonical Lock #3 + #4: validate & consume step-up grant + revoke open transients
        try:
            _lock_and_validate_step_up_grant(
                session,
                settings,
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                session_id=actor.session_id,
                raw_step_up_token=raw_step_up_token,
                expected_scope=MFA_STEP_UP_SCOPE_DISABLE,
                require_mfa_factor_when_enabled=True,
                user_has_enabled_mfa=True,
                consume=True,
                now=now,
            )
        except CatDomainError:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.disable_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=live_user.email,
                request=request,
                metadata={
                    "reason": "step_up_required",
                    "expected_scope": MFA_STEP_UP_SCOPE_DISABLE,
                },
            )
            session.commit()
            raise

        revoke_open_mfa_transients_for_user(
            session,
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            reason="mfa_disabled",
            now=now,
        )

        # Canonical Lock #5 + #6: lock & delete authenticators + recovery codes
        auth_stmt = (
            select(UserMfaAuthenticator)
            .where(
                UserMfaAuthenticator.organisation_id == actor.organisation_id,
                UserMfaAuthenticator.user_id == actor.user_id,
            )
            .order_by(UserMfaAuthenticator.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            auth_stmt = auth_stmt.with_for_update()
        with session.no_autoflush:
            auth_rows = list(session.scalars(auth_stmt).all())

        had_enabled = any(a.status == "enabled" for a in auth_rows)
        if not had_enabled:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.MFA_POLICY_VIOLATION,
                "Multi-factor authentication is not currently enabled.",
                http_status=400,
            )

        session.execute(
            delete(UserMfaRecoveryCode)
            .where(
                UserMfaRecoveryCode.organisation_id == actor.organisation_id,
                UserMfaRecoveryCode.user_id == actor.user_id,
            )
            .execution_options(synchronize_session=False)
        )
        for a_row in auth_rows:
            session.delete(a_row)
        session.flush()

        # Canonical Lock #7: revoke all OTHER active sessions + clear MFA session states
        revoked_other_count = revoke_user_sessions(
            session,
            user_id=actor.user_id,
            organisation_id=actor.organisation_id,
            reason="mfa_disabled",
            revoked_by_user_id=actor.user_id,
            exclude_session_id=actor.session_id,
        )
        session.execute(
            delete(UserSessionMfaState)
            .where(
                UserSessionMfaState.organisation_id == actor.organisation_id,
                UserSessionMfaState.user_id == actor.user_id,
            )
            .execution_options(synchronize_session=False)
        )

        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.disabled",
            outcome="revoked" if revoked_other_count else "success",
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=live_user.email,
            request=request,
            metadata={"revoked_other_sessions_count": revoked_other_count},
        )
        session.commit()
        return {
            "status": "disabled",
            "mfa_enabled": False,
            "revoked_other_sessions_count": revoked_other_count,
        }
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()


def regenerate_own_recovery_codes(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext,
    raw_step_up_token: object,
    request: Request | None = None,
) -> dict[str, Any]:
    """Atomically invalidate all prior recovery codes and issue 10 fresh codes after step-up."""
    actor = revalidate_live_actor(session, actor, settings)
    if actor.auth_method != "session" or not actor.session_id:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "An authenticated Bearer session is required to regenerate recovery codes.",
            http_status=401,
        )
    session.rollback()

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect = session.get_bind().dialect.name
        now = utcnow()

        # Canonical Lock #2: `users`
        user_stmt = (
            select(User)
            .where(User.id == actor.user_id, User.organisation_id == actor.organisation_id)
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            live_user = session.scalar(user_stmt)
        if live_user is None or not live_user.is_active:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Authenticated account is inactive.",
                http_status=403,
            )

        # Canonical Lock #4: validate & consume step-up grant
        try:
            _lock_and_validate_step_up_grant(
                session,
                settings,
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                session_id=actor.session_id,
                raw_step_up_token=raw_step_up_token,
                expected_scope=MFA_STEP_UP_SCOPE_RECOVERY_REGENERATE,
                require_mfa_factor_when_enabled=True,
                user_has_enabled_mfa=True,
                consume=True,
                now=now,
            )
        except CatDomainError:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.recovery_codes.regenerate_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=live_user.email,
                request=request,
                metadata={
                    "reason": "step_up_required",
                    "expected_scope": MFA_STEP_UP_SCOPE_RECOVERY_REGENERATE,
                },
            )
            session.commit()
            raise

        # Canonical Lock #5: `user_mfa_authenticators`
        auth_stmt = (
            select(UserMfaAuthenticator)
            .where(
                UserMfaAuthenticator.organisation_id == actor.organisation_id,
                UserMfaAuthenticator.user_id == actor.user_id,
                UserMfaAuthenticator.status == "enabled",
            )
            .order_by(UserMfaAuthenticator.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            auth_stmt = auth_stmt.with_for_update()
        with session.no_autoflush:
            auth_row = session.scalar(auth_stmt)

        if auth_row is None:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.MFA_POLICY_VIOLATION,
                "Multi-factor authentication must be enabled before regenerating recovery codes.",
                http_status=400,
            )

        new_gen = int(auth_row.recovery_generation or 0) + 1
        auth_row.recovery_generation = new_gen
        auth_row.updated_at = now
        session.flush()

        # Canonical Lock #6: delete all prior recovery codes & insert 10 fresh ones
        session.execute(
            delete(UserMfaRecoveryCode)
            .where(UserMfaRecoveryCode.authenticator_id == auth_row.id)
            .execution_options(synchronize_session=False)
        )
        plaintext_codes = generate_recovery_codes(RECOVERY_CODE_COUNT)
        for formatted_rc in plaintext_codes:
            canonical_rc = normalize_recovery_code(formatted_rc)
            assert canonical_rc is not None
            rc_hmac = compute_recovery_code_hmac(
                settings,
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                authenticator_id=auth_row.id,
                generation_no=new_gen,
                canonical_code=canonical_rc,
            )
            session.add(
                UserMfaRecoveryCode(
                    id=str(uuid.uuid4()),
                    authenticator_id=auth_row.id,
                    organisation_id=actor.organisation_id,
                    user_id=actor.user_id,
                    generation_no=new_gen,
                    code_hmac=rc_hmac,
                    consumed_at=None,
                    created_at=now,
                )
            )
        session.flush()

        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.recovery_codes.regenerated",
            outcome="success",
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=live_user.email,
            request=request,
            metadata={
                "generation_no": new_gen,
                "recovery_codes_issued": len(plaintext_codes),
            },
        )
        session.commit()
        return {
            "status": "regenerated",
            "recovery_codes": plaintext_codes,
            "recovery_codes_remaining": len(plaintext_codes),
            "generated_at": now.isoformat(),
        }
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()


# ── 11. Organisation MFA Policy & Administrator MFA Reset ────────────────────


def get_admin_org_mfa_policy(
    session: Session,
    *,
    actor: ActorContext,
) -> dict[str, Any]:
    require_roles(actor, {"admin"}, "view organisation MFA policy")
    pol = session.get(OrganisationMfaPolicy, actor.organisation_id)
    required_roles = (
        sorted({str(r).strip().lower() for r in (pol.require_mfa_roles_json or []) if r})
        if pol is not None
        else []
    )
    users = session.scalars(
        select(User).where(
            User.organisation_id == actor.organisation_id,
            User.is_active.is_(True),
        )
    ).all()
    _, enrolled_map = get_users_mfa_summary_map(
        session, organisation_id=actor.organisation_id
    )
    active_users_count = len(users)
    enrolled_active_count = sum(1 for u in users if u.id in enrolled_map)
    pending_required_enrollment_count = sum(
        1 for u in users if u.role in required_roles and u.id not in enrolled_map
    )
    return {
        "organisation_id": actor.organisation_id,
        "require_mfa_roles": required_roles,
        "available_roles": sorted(ALL_ROLES),
        "active_users_count": active_users_count,
        "enrolled_active_users_count": enrolled_active_count,
        "pending_required_enrollment_count": pending_required_enrollment_count,
        "updated_at": pol.updated_at.isoformat() if (pol and pol.updated_at) else None,
        "updated_by_user_id": pol.updated_by_user_id if pol else None,
    }


def update_admin_org_mfa_policy(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext,
    raw_roles: list[str],
    raw_step_up_token: object,
    request: Request | None = None,
) -> dict[str, Any]:
    """Update organisation `require_mfa_roles` with step-up, tenant isolation, and audit."""
    actor = revalidate_live_actor(session, actor, settings)
    require_roles(actor, {"admin"}, "configure organisation MFA policy")
    if actor.auth_method != "session" or not actor.session_id:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "An authenticated Bearer session is required to modify organisation MFA policy.",
            http_status=401,
        )
    normalized_roles = normalize_mfa_policy_roles(raw_roles)
    if normalized_roles:
        ensure_mfa_encryption_ready(settings)

    has_mfa = (
        get_user_enabled_authenticator(
            session,
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
        )
        is not None
    )
    session.rollback()

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect = session.get_bind().dialect.name
        now = utcnow()

        # Canonical Lock #2: `users` (actor)
        user_stmt = (
            select(User)
            .where(User.id == actor.user_id, User.organisation_id == actor.organisation_id)
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            admin_user = session.scalar(user_stmt)
        if admin_user is None or not admin_user.is_active:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Authenticated account is inactive.",
                http_status=403,
            )

        # Canonical Lock #4: validate & consume step-up grant
        try:
            _lock_and_validate_step_up_grant(
                session,
                settings,
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                session_id=actor.session_id,
                raw_step_up_token=raw_step_up_token,
                expected_scope=MFA_STEP_UP_SCOPE_ADMIN_MFA_POLICY,
                require_mfa_factor_when_enabled=True,
                user_has_enabled_mfa=has_mfa,
                consume=True,
                now=now,
            )
        except CatDomainError:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.policy.update_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=admin_user.email,
                request=request,
                metadata={
                    "reason": "step_up_required",
                    "expected_scope": MFA_STEP_UP_SCOPE_ADMIN_MFA_POLICY,
                },
            )
            session.commit()
            raise

        # Canonical Lock #10: `organisation_mfa_policies` (`FOR UPDATE`)
        pol_stmt = (
            select(OrganisationMfaPolicy)
            .where(OrganisationMfaPolicy.organisation_id == actor.organisation_id)
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            pol_stmt = pol_stmt.with_for_update()
        with session.no_autoflush:
            pol = session.scalar(pol_stmt)

        previous_roles = (
            sorted({str(r).strip().lower() for r in (pol.require_mfa_roles_json or []) if r})
            if pol is not None
            else []
        )

        # Protect `platform_admin` MFA policy from weakening by non-`platform_admin`
        if (
            "platform_admin" in previous_roles
            and "platform_admin" not in normalized_roles
            and actor.role != "platform_admin"
        ):
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.policy.update_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=admin_user.email,
                request=request,
                metadata={"reason": "cannot_remove_platform_admin_mfa_requirement"},
            )
            session.commit()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Only a platform operator can remove mandatory MFA for the platform_admin role.",
                http_status=403,
            )

        if pol is None:
            pol = OrganisationMfaPolicy(
                organisation_id=actor.organisation_id,
                require_mfa_roles_json=normalized_roles,
                updated_by_user_id=actor.user_id,
                created_at=now,
                updated_at=now,
            )
            session.add(pol)
        else:
            pol.require_mfa_roles_json = normalized_roles
            pol.updated_by_user_id = actor.user_id
            pol.updated_at = now
        session.flush()

        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.policy.updated",
            outcome="success",
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=admin_user.email,
            request=request,
            metadata={
                "previous_require_mfa_roles": previous_roles,
                "require_mfa_roles": normalized_roles,
            },
        )
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="admin.mfa_policy_updated",
            entity_type="organisation",
            entity_id=actor.organisation_id,
            summary=(
                f"Updated organisation mandatory MFA roles to: "
                f"{', '.join(normalized_roles) if normalized_roles else 'none'}."
            ),
        )
        session.commit()
        return get_admin_org_mfa_policy(session, actor=actor)
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()


def admin_reset_user_mfa(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext,
    target_user_id: str,
    raw_reason: str,
    raw_step_up_token: object,
    request: Request | None = None,
) -> dict[str, Any]:
    """Perform an audited administrator MFA reset within the same org (never org-admin -> platform_admin)."""
    actor = revalidate_live_actor(session, actor, settings)
    require_roles(actor, {"admin"}, "reset user multi-factor authentication")
    if actor.auth_method != "session" or not actor.session_id:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "An authenticated Bearer session is required to reset user MFA.",
            http_status=401,
        )

    clean_reason = (raw_reason or "").strip()
    if len(clean_reason) < 5 or len(clean_reason) > 500:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "An explicit administrative reason (5 to 500 characters) is required to reset MFA.",
            http_status=422,
        )
    if target_user_id == actor.user_id:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.MFA_POLICY_VIOLATION,
            "Administrators cannot perform an emergency admin MFA reset on their own account.",
            http_status=422,
            recovery_hint="Manage your own authenticator from Account Security settings.",
        )

    actor_has_mfa = (
        get_user_enabled_authenticator(
            session,
            organisation_id=actor.organisation_id,
            user_id=actor.user_id,
        )
        is not None
    )
    session.rollback()

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect = session.get_bind().dialect.name
        now = utcnow()

        # Canonical Lock #2: lock BOTH `{actor.user_id, target_user_id}` in `users` (`ORDER BY id ASC FOR UPDATE`)!
        user_ids_sorted = sorted({actor.user_id, target_user_id})
        u_stmt = (
            select(User)
            .where(User.id.in_(user_ids_sorted))
            .order_by(User.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            u_stmt = u_stmt.with_for_update()
        with session.no_autoflush:
            locked_users = {u.id: u for u in session.scalars(u_stmt).all()}

        admin_user = locked_users.get(actor.user_id)
        if admin_user is None or not admin_user.is_active:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Authenticated account is inactive.",
                http_status=403,
            )

        target_user = locked_users.get(target_user_id)
        if target_user is None or target_user.organisation_id != actor.organisation_id:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "User not found.",
                http_status=404,
            )

        if target_user.role == "platform_admin" and actor.role != "platform_admin":
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.admin_reset_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=target_user.id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=target_user.email,
                request=request,
                metadata={"reason": "target_is_platform_admin"},
            )
            session.commit()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Only a platform operator can reset multi-factor authentication for a platform_admin account.",
                http_status=403,
            )

        # Canonical Lock #3: revoke target's open login challenges (`id ASC FOR UPDATE`)
        ch_stmt = (
            select(MfaLoginChallenge)
            .where(
                MfaLoginChallenge.organisation_id == target_user.organisation_id,
                MfaLoginChallenge.user_id == target_user.id,
                MfaLoginChallenge.consumed_at.is_(None),
                MfaLoginChallenge.revoked_at.is_(None),
            )
            .order_by(MfaLoginChallenge.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            ch_stmt = ch_stmt.with_for_update()
        with session.no_autoflush:
            target_open_challenges = list(session.scalars(ch_stmt).all())

        # Canonical Lock #4: validate & consume actor's step-up grant + lock target's open step-up grants (`id ASC`)
        try:
            _lock_and_validate_step_up_grant(
                session,
                settings,
                organisation_id=actor.organisation_id,
                user_id=actor.user_id,
                session_id=actor.session_id,
                raw_step_up_token=raw_step_up_token,
                expected_scope=MFA_STEP_UP_SCOPE_ADMIN_MFA_RESET,
                require_mfa_factor_when_enabled=True,
                user_has_enabled_mfa=actor_has_mfa,
                consume=True,
                now=now,
            )
        except CatDomainError:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.admin_reset_denied",
                outcome="denied",
                organisation_id=actor.organisation_id,
                user_id=target_user.id,
                actor_id=actor.user_id,
                session_id=actor.session_id,
                email_for_hmac=target_user.email,
                request=request,
                metadata={
                    "reason": "step_up_required",
                    "expected_scope": MFA_STEP_UP_SCOPE_ADMIN_MFA_RESET,
                },
            )
            session.commit()
            raise

        su_target_stmt = (
            select(MfaStepUpGrant)
            .where(
                MfaStepUpGrant.organisation_id == target_user.organisation_id,
                MfaStepUpGrant.user_id == target_user.id,
                MfaStepUpGrant.consumed_at.is_(None),
                MfaStepUpGrant.revoked_at.is_(None),
            )
            .order_by(MfaStepUpGrant.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            su_target_stmt = su_target_stmt.with_for_update()
        with session.no_autoflush:
            target_open_stepups = list(session.scalars(su_target_stmt).all())

        for ch in target_open_challenges:
            ch.revoked_at = now
            ch.revoked_reason = "admin_mfa_reset"
        for su in target_open_stepups:
            su.revoked_at = now
            su.revoked_reason = "admin_mfa_reset"
        session.flush()

        # Canonical Lock #5 + #6: lock & delete target's authenticators + recovery codes
        auth_stmt = (
            select(UserMfaAuthenticator)
            .where(
                UserMfaAuthenticator.organisation_id == target_user.organisation_id,
                UserMfaAuthenticator.user_id == target_user.id,
            )
            .order_by(UserMfaAuthenticator.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect == "postgresql":
            auth_stmt = auth_stmt.with_for_update()
        with session.no_autoflush:
            target_auths = list(session.scalars(auth_stmt).all())

        had_enabled_mfa = any(a.status == "enabled" for a in target_auths)
        had_pending_mfa = any(a.status == "pending" for a in target_auths)

        session.execute(
            delete(UserMfaRecoveryCode)
            .where(
                UserMfaRecoveryCode.organisation_id == target_user.organisation_id,
                UserMfaRecoveryCode.user_id == target_user.id,
            )
            .execution_options(synchronize_session=False)
        )
        for a_row in target_auths:
            session.delete(a_row)
        session.flush()

        # Canonical Lock #7: revoke ALL active `UserSession`s of target user!
        revoked_sessions_count = revoke_user_sessions(
            session,
            user_id=target_user.id,
            organisation_id=target_user.organisation_id,
            reason="admin_mfa_reset",
            revoked_by_user_id=actor.user_id,
            exclude_session_id=None,
        )
        session.execute(
            delete(UserSessionMfaState)
            .where(
                UserSessionMfaState.organisation_id == target_user.organisation_id,
                UserSessionMfaState.user_id == target_user.id,
            )
            .execution_options(synchronize_session=False)
        )

        re_enrollment_required = is_role_mfa_required_for_org(
            session,
            organisation_id=target_user.organisation_id,
            role=target_user.role,
        )

        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.admin_reset",
            outcome="revoked",
            organisation_id=actor.organisation_id,
            user_id=target_user.id,
            actor_id=actor.user_id,
            session_id=actor.session_id,
            email_for_hmac=target_user.email,
            request=request,
            metadata={
                "reason": clean_reason,
                "target_role": target_user.role,
                "had_enabled_mfa": had_enabled_mfa,
                "had_pending_mfa": had_pending_mfa,
                "revoked_sessions_count": revoked_sessions_count,
                "revoked_challenges_count": len(target_open_challenges),
                "re_enrollment_required": re_enrollment_required,
            },
        )
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="admin.user_mfa_reset",
            entity_type="user",
            entity_id=target_user.id,
            summary=(
                f"Reset multi-factor authentication for '{target_user.display_name}' "
                f"(revoked {revoked_sessions_count} session(s); reason: {clean_reason})."
            ),
        )
        session.commit()
        return {
            "status": "mfa_reset",
            "user_id": target_user.id,
            "had_mfa_enabled": had_enabled_mfa,
            "had_enabled_mfa": had_enabled_mfa,
            "revoked_sessions_count": revoked_sessions_count,
            "mfa_re_enrollment_required": re_enrollment_required,
            "re_enrollment_required": re_enrollment_required,
            "reset_at": now.isoformat(),
        }
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_mfa_service_unavailable()


# ── 12. Bounded Retention Cleanup for Expired MFA Transients ─────────────────


def _maybe_opportunistic_mfa_cleanup_unlocked_check(settings: Settings) -> bool:
    global _last_mfa_cleanup_mono
    now_mono = time.monotonic()
    with _mfa_cleanup_lock:
        if now_mono - _last_mfa_cleanup_mono < settings.mfa_cleanup_interval_seconds:
            return False
        _last_mfa_cleanup_mono = now_mono
        return True


def purge_expired_mfa_records(
    session: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Purge stale rate-limit buckets, challenges, step-up grants, and expired pending enrollments.

    Obeys canonical lock order (`L1 -> L2 -> L3 -> L4 -> L5`) and NEVER deletes active
    `enabled` `UserMfaAuthenticator` rows or active unconsumed `MfaLoginChallenge`s.
    """
    effective_now = now or utcnow()
    retention_cutoff = effective_now - timedelta(seconds=settings.mfa_retention_seconds)
    batch_limit = settings.mfa_cleanup_batch_size
    dialect = session.get_bind().dialect.name

    ensure_sqlite_immediate_write_tx(session)

    # 1. Level #1: expired MFA rate-limit buckets
    stale_rl_ids = list(
        session.scalars(
            select(MfaRateLimitBucket.id)
            .where(
                MfaRateLimitBucket.expires_at <= effective_now,
                or_(
                    MfaRateLimitBucket.cooldown_until.is_(None),
                    MfaRateLimitBucket.cooldown_until <= effective_now,
                ),
            )
            .order_by(MfaRateLimitBucket.expires_at.asc())
            .limit(batch_limit)
        ).all()
    )
    deleted_rl = 0
    if stale_rl_ids:
        res_rl = session.execute(
            delete(MfaRateLimitBucket)
            .where(MfaRateLimitBucket.id.in_(stale_rl_ids))
            .execution_options(synchronize_session=False)
        )
        deleted_rl = int(res_rl.rowcount or 0)
    session.commit()

    # 2. Discover candidate accounts for expired challenges, step-up grants, and pending authenticators
    ch_candidates = session.execute(
        select(MfaLoginChallenge.id, MfaLoginChallenge.user_id, MfaLoginChallenge.organisation_id)
        .where(MfaLoginChallenge.expires_at <= retention_cutoff)
        .order_by(MfaLoginChallenge.expires_at.asc())
        .limit(batch_limit)
    ).all()
    su_candidates = session.execute(
        select(MfaStepUpGrant.id, MfaStepUpGrant.user_id, MfaStepUpGrant.organisation_id)
        .where(MfaStepUpGrant.expires_at <= retention_cutoff)
        .order_by(MfaStepUpGrant.expires_at.asc())
        .limit(batch_limit)
    ).all()
    pend_candidates = session.execute(
        select(
            UserMfaAuthenticator.id,
            UserMfaAuthenticator.user_id,
            UserMfaAuthenticator.organisation_id,
        )
        .where(
            UserMfaAuthenticator.status == "pending",
            UserMfaAuthenticator.pending_expires_at.is_not(None),
            UserMfaAuthenticator.pending_expires_at <= effective_now,
        )
        .order_by(UserMfaAuthenticator.pending_expires_at.asc())
        .limit(batch_limit)
    ).all()

    user_ids = sorted(
        {str(r[1]) for r in ch_candidates}
        | {str(r[1]) for r in su_candidates}
        | {str(r[1]) for r in pend_candidates}
    )
    if not user_ids:
        return {
            "deleted_rate_limit_buckets": deleted_rl,
            "deleted_challenges": 0,
            "deleted_step_up_grants": 0,
            "deleted_expired_pending_authenticators": 0,
        }

    ensure_sqlite_immediate_write_tx(session)
    # Level #2: lock `users` (`id ASC`)
    u_stmt = select(User.id).where(User.id.in_(user_ids)).order_by(User.id.asc())
    if dialect == "postgresql":
        u_stmt = u_stmt.with_for_update()
    with session.no_autoflush:
        session.scalars(u_stmt).all()

    # Level #3: `mfa_login_challenges`
    ch_ids = sorted({str(r[0]) for r in ch_candidates})
    deleted_ch = 0
    if ch_ids:
        res_ch = session.execute(
            delete(MfaLoginChallenge)
            .where(
                MfaLoginChallenge.id.in_(ch_ids),
                MfaLoginChallenge.expires_at <= retention_cutoff,
            )
            .execution_options(synchronize_session=False)
        )
        deleted_ch = int(res_ch.rowcount or 0)

    # Level #4: `mfa_step_up_grants`
    su_ids = sorted({str(r[0]) for r in su_candidates})
    deleted_su = 0
    if su_ids:
        res_su = session.execute(
            delete(MfaStepUpGrant)
            .where(
                MfaStepUpGrant.id.in_(su_ids),
                MfaStepUpGrant.expires_at <= retention_cutoff,
            )
            .execution_options(synchronize_session=False)
        )
        deleted_su = int(res_su.rowcount or 0)

    # Level #5: expired `pending` `user_mfa_authenticators` ONLY
    pend_ids = sorted({str(r[0]) for r in pend_candidates})
    deleted_pend = 0
    if pend_ids:
        res_pend = session.execute(
            delete(UserMfaAuthenticator)
            .where(
                UserMfaAuthenticator.id.in_(pend_ids),
                UserMfaAuthenticator.status == "pending",
                UserMfaAuthenticator.pending_expires_at.is_not(None),
                UserMfaAuthenticator.pending_expires_at <= effective_now,
            )
            .execution_options(synchronize_session=False)
        )
        deleted_pend = int(res_pend.rowcount or 0)

    session.commit()
    return {
        "deleted_rate_limit_buckets": deleted_rl,
        "deleted_challenges": deleted_ch,
        "deleted_step_up_grants": deleted_su,
        "deleted_expired_pending_authenticators": deleted_pend,
    }


def _best_effort_crypto_error_audit(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str | None,
    user_id: str | None,
    request: Request | None,
    error_kind: str,
) -> None:
    try:
        ensure_sqlite_immediate_write_tx(session)
        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.crypto_unavailable",
            outcome="failure",
            organisation_id=organisation_id,
            user_id=user_id,
            request=request,
            metadata={"error_kind": error_kind},
        )
        session.commit()
    except Exception as exc:
        session.rollback()
        _log_mfa_unavailable("crypto_audit_write", exc)
