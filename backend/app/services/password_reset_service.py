"""Enterprise password change & single-use password reset service (P0-B WP-3).

Canonical WP-3 PostgreSQL Row-Lock Order (`WP3-F03` & `WP3-F04`):
Every operation — including password reset requests, confirmations, authenticated password
changes, profile password changes, admin resets/deactivations, outbox worker claims/settlements,
bootstrap rotations, and retention cleanup — acquires PostgreSQL row locks in ONE strict global
table and intra-table key hierarchy:
  1. `password_reset_rate_limit_buckets` (`FOR UPDATE`, ordered `(scope ASC, bucket_key ASC)`,
     acquired only before any `User` lock or in an isolated short rate-limit transaction)
  2. `users` (`SELECT ... FROM users ... ORDER BY id ASC FOR UPDATE`)
  3. `user_sessions` (`SELECT ... FROM user_sessions ... ORDER BY id ASC FOR UPDATE` / `UPDATE`)
  4. `password_reset_tokens` (`SELECT ... FROM password_reset_tokens ... ORDER BY id ASC FOR UPDATE`)
  5. `password_reset_delivery_outbox` (`SELECT ... FROM password_reset_delivery_outbox ... ORDER BY id ASC FOR UPDATE`)

- In `confirm_password_reset`, an initial NON-LOCKING lookup on `password_reset_tokens`
  identifies `(candidate_token_id, candidate_user_id, candidate_organisation_id)`, after which
  the redemption transaction locks `User` (`#2`) -> `UserSession` (`#3`) ->
  `PasswordResetToken` (`#4`) -> `PasswordResetDeliveryOutbox` (`#5`), revalidating all
  ownership, organisation, expiry, consumption, and revocation invariants under lock.
- In `purge_expired_password_reset_records` / `run_password_reset_maintenance_cleanup`
  (`WP3-F04`), maintenance runs outside HTTP reset-request transactions, purges expired
  `PasswordResetRateLimitBucket` rows first (`#1`), discovers expired/stale token and outbox
  candidates without holding row locks, and processes each account in canonical order
  (`User #2 -> PasswordResetToken #4 -> PasswordResetDeliveryOutbox #5`).

Durable Asynchronous Outbox (`WP3-F01`) & Consolidated Profile Password Change (`WP3-F02`):
- `request_password_reset` never invokes SMTP or outbound delivery transports synchronously;
  eligible resets durably enqueue an `AES-256-GCM` encrypted envelope in
  `password_reset_delivery_outbox` inside the same database transaction and wake the background
  worker non-blockingly (`Event.set()`), while unknown/inactive/throttled paths perform
  equivalent bounded crypto and indexed DB work without creating tokens or outbox messages.
- Both `POST /api/v1/auth/password/change` and `PATCH /api/v1/auth/profile` (`new_password`)
  execute through `change_authenticated_user_password`, atomically revoking ALL active sessions
  for the user — INCLUDING the session performing the change.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from typing import Any
import uuid

from fastapi import Request
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    MfaLoginChallenge,
    MfaStepUpGrant,
    Organisation,
    PasswordResetDeliveryOutbox,
    PasswordResetRateLimitBucket,
    PasswordResetToken,
    User,
    UserSession,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47
from app.security.auth import (
    ActorContext,
    ensure_sqlite_immediate_write_tx,
    hash_password,
    is_session_idle_expired,
    revalidate_live_actor,
    revoke_user_sessions,
    verify_password,
)
from app.services.audit_service import record_audit_event
from app.services.login_abuse_service import (
    UNKNOWN_PEER_SENTINEL,
    raise_auth_service_unavailable,
)
from app.services.password_policy_service import (
    AccountPasswordContext,
    PasswordPolicyViolationError,
    validate_password_policy,
)
from app.services.password_reset_delivery import PasswordResetDeliveryAdapter
from app.services.password_reset_outbox import (
    PasswordResetOutboxWorker,
    cancel_active_outbox_for_token_ids,
    cancel_active_outbox_for_user,
    encrypt_outbox_envelope,
)
from app.services.security_audit_service import (
    record_auth_security_event,
    resolve_effective_client_ip,
)

logger = logging.getLogger(__name__)

_SQLSTATE_RE = re.compile(r"^[0-9A-Z]{5}$")

PW_RESET_TOKEN_HMAC_DOMAIN = b"veritascat:p0b-wp3:password-reset:token-hmac:v1"
PW_RESET_RL_EMAIL_DOMAIN = b"veritascat:p0b-wp3:password-reset:rl-email:v1"
PW_RESET_RL_IP_DOMAIN = b"veritascat:p0b-wp3:password-reset:rl-ip:v1"
PW_RESET_RL_EMAIL_IP_DOMAIN = b"veritascat:p0b-wp3:password-reset:rl-email-ip:v1"
PW_RESET_RL_CONFIRM_IP_DOMAIN = b"veritascat:p0b-wp3:password-reset:rl-confirm-ip:v1"
PW_RESET_IP_CORRELATION_DOMAIN = b"veritascat:p0b-wp3:password-reset:ip-correlation:v1"

RESET_TOKEN_PREFIX = "tmucat_pwr_"
RESET_TOKEN_ENTROPY_BYTES = 32  # 256 bits of CSPRNG entropy
_DUMMY_SENTINEL_UUID = "00000000-0000-0000-0000-000000000000"

UNIFORM_RESET_REQUEST_MESSAGE = (
    "If an eligible account exists for that email address, password reset instructions have been sent."
)
UNIFORM_RESET_INVALID_MESSAGE = "Password reset link is invalid or has expired."
UNIFORM_RESET_INVALID_RECOVERY_HINT = (
    "Request a new password reset link and complete the reset before it expires."
)
UNIFORM_RESET_RATE_LIMIT_MESSAGE = (
    "Too many password reset attempts. Please wait before trying again."
)

_BASIC_EMAIL_SYNTAX_RE = re.compile(
    r"^[^\s@\x00-\x1f\x7f-\x9f]{1,64}@[^\s@\x00-\x1f\x7f-\x9f]{1,190}$"
)
_PLAUSIBLE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{20,200}$")

_reset_cleanup_lock = threading.Lock()
_last_reset_cleanup_mono: float = 0.0


@dataclass(frozen=True)
class PasswordResetBucketKeys:
    email_key: str
    email_ip_key: str
    ip_key: str


@dataclass(frozen=True)
class ProfileMetadataUpdateSpec:
    """Optional profile preference fields applied atomically alongside a password change (`WP3-F02`)."""

    display_name: str | None = None
    job_title: str | None = None
    locale_preference: str | None = None
    editor_preferences: dict[str, Any] | None = None
    emit_profile_audit: bool = False


def _derive_reset_subkey(settings: Settings, domain_label: bytes) -> bytes:
    """Derive a dedicated 256-bit HMAC subkey isolated from session, audit, and login-RL keys."""
    configured = settings.password_reset_hmac_secret.strip()
    root_secret = (configured if configured else settings.session_secret).encode("utf-8")
    return hmac.new(root_secret, domain_label, hashlib.sha256).digest()


def generate_raw_reset_token() -> str:
    """Generate a high-entropy URL-safe single-use password reset token via `secrets` CSPRNG."""
    return f"{RESET_TOKEN_PREFIX}{secrets.token_urlsafe(RESET_TOKEN_ENTROPY_BYTES)}"


def compute_reset_token_hmac(raw_token: str, settings: Settings) -> str:
    """Compute domain-separated 64-character hex HMAC-SHA256 digest of `raw_token`."""
    subkey = _derive_reset_subkey(settings, PW_RESET_TOKEN_HMAC_DOMAIN)
    return hmac.new(subkey, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def compute_reset_ip_correlation_hmac(
    canonical_ip: str | None,
    settings: Settings,
) -> str | None:
    if not canonical_ip:
        return None
    subkey = _derive_reset_subkey(settings, PW_RESET_IP_CORRELATION_DOMAIN)
    return hmac.new(subkey, canonical_ip.encode("ascii"), hashlib.sha256).hexdigest()


def compute_reset_request_bucket_keys(
    normalized_email: str,
    canonical_ip: str | None,
    settings: Settings,
) -> PasswordResetBucketKeys:
    email_bytes = normalized_email.encode("utf-8")
    ip_bytes = canonical_ip.encode("ascii") if canonical_ip else UNKNOWN_PEER_SENTINEL
    framed_email_ip = f"{len(email_bytes)}:".encode("ascii") + email_bytes + b"|" + ip_bytes

    email_subkey = _derive_reset_subkey(settings, PW_RESET_RL_EMAIL_DOMAIN)
    ip_subkey = _derive_reset_subkey(settings, PW_RESET_RL_IP_DOMAIN)
    email_ip_subkey = _derive_reset_subkey(settings, PW_RESET_RL_EMAIL_IP_DOMAIN)

    return PasswordResetBucketKeys(
        email_key=hmac.new(email_subkey, email_bytes, hashlib.sha256).hexdigest(),
        email_ip_key=hmac.new(email_ip_subkey, framed_email_ip, hashlib.sha256).hexdigest(),
        ip_key=hmac.new(ip_subkey, ip_bytes, hashlib.sha256).hexdigest(),
    )


def compute_reset_confirm_ip_bucket_key(
    canonical_ip: str | None,
    settings: Settings,
) -> str:
    ip_bytes = canonical_ip.encode("ascii") if canonical_ip else UNKNOWN_PEER_SENTINEL
    subkey = _derive_reset_subkey(settings, PW_RESET_RL_CONFIRM_IP_DOMAIN)
    return hmac.new(subkey, ip_bytes, hashlib.sha256).hexdigest()


def normalize_and_validate_reset_email(raw_email: object) -> str:
    if type(raw_email) is not str:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "Enter a valid email address.",
            http_status=422,
        )
    normalized = raw_email.strip().lower()
    if (
        len(normalized) < 3
        or len(normalized) > 254
        or not _BASIC_EMAIL_SYNTAX_RE.match(normalized)
        or "." not in normalized.partition("@")[2]
    ):
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "Enter a valid email address.",
            http_status=422,
        )
    return normalized


def raise_uniform_reset_invalid() -> None:
    """Raise the identical external error for invalid, expired, consumed, revoked, or malformed tokens."""
    raise CatDomainError(
        DiagnosticErrorCode.PASSWORD_RESET_INVALID,
        UNIFORM_RESET_INVALID_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=400,
        recovery_hint=UNIFORM_RESET_INVALID_RECOVERY_HINT,
    )


def raise_reset_rate_limited(retry_after_seconds: int) -> None:
    raise CatDomainError(
        DiagnosticErrorCode.RATE_LIMIT_EXCEEDED,
        UNIFORM_RESET_RATE_LIMIT_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=429,
        retryable=True,
        recovery_hint="Wait a few minutes before submitting another password reset request.",
        diagnostics={"retry_after_seconds": max(1, int(retry_after_seconds))},
    )


def revoke_outstanding_reset_tokens_for_user(
    session: Session,
    *,
    user_id: str,
    organisation_id: str,
    reason: str,
    now: datetime | None = None,
    exclude_token_id: str | None = None,
) -> int:
    """Revoke all unconsumed, unrevoked reset tokens AND cancel pending outbox items in canonical order.

    Callers operating on a live account MUST already hold the `User` row lock (`FOR UPDATE` on
    PostgreSQL). Locks & updates `password_reset_tokens` (`id ASC`) first, then locks & updates
    `password_reset_delivery_outbox` (`id ASC`).
    """
    effective_now = now or utcnow()
    safe_reason = (reason or "revoked").strip()[:64] or "revoked"
    predicates = [
        PasswordResetToken.organisation_id == organisation_id,
        PasswordResetToken.user_id == user_id,
        PasswordResetToken.consumed_at.is_(None),
        PasswordResetToken.revoked_at.is_(None),
    ]
    if exclude_token_id:
        predicates.append(PasswordResetToken.id != exclude_token_id)

    revoked_count = 0
    if session.get_bind().dialect.name == "postgresql":
        with session.no_autoflush:
            locked_tok_ids = list(
                session.scalars(
                    select(PasswordResetToken.id)
                    .where(*predicates)
                    .order_by(PasswordResetToken.id.asc())
                    .with_for_update()
                ).all()
            )
        if locked_tok_ids:
            res = session.execute(
                update(PasswordResetToken)
                .where(
                    PasswordResetToken.id.in_(locked_tok_ids),
                    PasswordResetToken.consumed_at.is_(None),
                    PasswordResetToken.revoked_at.is_(None),
                )
                .values(
                    revoked_at=effective_now,
                    revoked_reason=safe_reason,
                )
                .execution_options(synchronize_session=False)
            )
            revoked_count = int(res.rowcount or 0)
    else:
        res = session.execute(
            update(PasswordResetToken)
            .where(*predicates)
            .values(
                revoked_at=effective_now,
                revoked_reason=safe_reason,
            )
            .execution_options(synchronize_session=False)
        )
        revoked_count = int(res.rowcount or 0)

    cancel_active_outbox_for_user(
        session,
        organisation_id=organisation_id,
        user_id=user_id,
        reason_code=safe_reason,
        now=effective_now,
        exclude_token_id=exclude_token_id,
    )
    return revoked_count


@dataclass
class _ResetCleanupAccountPlan:
    organisation_id: str
    user_id: str
    overdue_outbox_ids: set[str] = field(default_factory=set)
    stale_outbox_ids: set[str] = field(default_factory=set)
    stale_token_ids: set[str] = field(default_factory=set)
    referenced_token_ids: set[str] = field(default_factory=set)

    @property
    def all_token_ids(self) -> list[str]:
        return sorted(self.stale_token_ids | self.referenced_token_ids)

    @property
    def all_outbox_ids(self) -> list[str]:
        return sorted(self.overdue_outbox_ids | self.stale_outbox_ids)


def _is_reset_cleanup_due_now(settings: Settings, *, force: bool) -> bool:
    if force:
        return True
    mono_now = time.monotonic()
    with _reset_cleanup_lock:
        return (mono_now - _last_reset_cleanup_mono) >= settings.password_reset_cleanup_interval_seconds


def _mark_reset_cleanup_completed() -> None:
    global _last_reset_cleanup_mono
    mono_now = time.monotonic()
    with _reset_cleanup_lock:
        _last_reset_cleanup_mono = mono_now


@dataclass(frozen=True, slots=True)
class PasswordResetMaintenanceFailure:
    """Sanitized, secret-free record of a database failure during maintenance (`WP3-F05`).

    Never stores raw exception messages, SQL statements, bound SQL parameters, tokens,
    encrypted envelopes, recipient email addresses, passwords, or database credentials.
    """

    stage: str
    error_class: str
    orig_error_class: str | None = None
    sqlstate: str | None = None
    is_deadlock: bool = False

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "error_class": self.error_class,
            "orig_error_class": self.orig_error_class,
            "sqlstate": self.sqlstate,
            "is_deadlock": self.is_deadlock,
        }


def sanitize_sqlalchemy_failure(
    exc: BaseException,
    *,
    stage: str,
) -> PasswordResetMaintenanceFailure:
    """Extract safe diagnostic metadata (including PostgreSQL `SQLSTATE 40P01`) from `exc`."""
    error_class = type(exc).__name__
    orig = getattr(exc, "orig", None)
    orig_error_class = type(orig).__name__ if orig is not None else None

    sqlstate: str | None = None
    for candidate_obj in (orig, exc):
        if candidate_obj is None:
            continue
        for attr_name in ("sqlstate", "pgcode"):
            raw_code = getattr(candidate_obj, attr_name, None)
            if isinstance(raw_code, str):
                cleaned = raw_code.strip().upper()
                if _SQLSTATE_RE.fullmatch(cleaned):
                    sqlstate = cleaned
                    break
        if sqlstate is not None:
            break

    is_deadlock = (sqlstate == "40P01") or (orig_error_class == "DeadlockDetected")
    return PasswordResetMaintenanceFailure(
        stage=stage,
        error_class=error_class,
        orig_error_class=orig_error_class,
        sqlstate=sqlstate,
        is_deadlock=is_deadlock,
    )


@dataclass(frozen=True)
class PasswordResetMaintenanceCleanupResult(Mapping[str, Any]):
    """Structured outcome of `run_password_reset_maintenance_cleanup` (`WP3-F05`).

    Distinguishes throttled skips, normal zero-candidate passes, and stage-specific
    database failures (`rate_limit_bucket_cleanup`, `candidate_discovery`, `account_cleanup`)
    while supporting both typed attribute access and `Mapping` key lookup.
    """

    status: str  # "succeeded" | "failed" | "throttled"
    ok: bool
    executed: bool
    bucket_cleanup_succeeded: bool
    discovery_succeeded: bool
    discovered_accounts: int = 0
    cleaned_accounts: int = 0
    failed_accounts: int = 0
    purged_buckets: int = 0
    purged_tokens: int = 0
    purged_outbox: int = 0
    failure_count: int = 0
    deadlock_count: int = 0
    failures: tuple[PasswordResetMaintenanceFailure, ...] = ()

    def _as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "ok": self.ok,
            "executed": self.executed,
            "bucket_cleanup_succeeded": self.bucket_cleanup_succeeded,
            "discovery_succeeded": self.discovery_succeeded,
            "discovered_accounts": self.discovered_accounts,
            "cleaned_accounts": self.cleaned_accounts,
            "failed_accounts": self.failed_accounts,
            "purged_buckets": self.purged_buckets,
            "purged_tokens": self.purged_tokens,
            "purged_outbox": self.purged_outbox,
            "failure_count": self.failure_count,
            "deadlock_count": self.deadlock_count,
            "failures": [f.to_sanitized_dict() for f in self.failures],
        }

    def __getitem__(self, key: str) -> Any:
        return self._as_dict()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._as_dict())

    def __len__(self) -> int:
        return len(self._as_dict())

    def format_sanitized_summary(self) -> str:
        stages = ",".join(dict.fromkeys(f.stage for f in self.failures)) or "none"
        sqlstates = (
            ",".join(dict.fromkeys(f.sqlstate for f in self.failures if f.sqlstate))
            or "none"
        )
        err_classes = (
            ",".join(
                dict.fromkeys(
                    f"{f.error_class}:{f.orig_error_class}"
                    if f.orig_error_class
                    else f.error_class
                    for f in self.failures
                )
            )
            or "none"
        )
        return (
            f"status={self.status} ok={str(self.ok).lower()} "
            f"executed={str(self.executed).lower()} "
            f"bucket_cleanup_succeeded={str(self.bucket_cleanup_succeeded).lower()} "
            f"discovery_succeeded={str(self.discovery_succeeded).lower()} "
            f"discovered_accounts={self.discovered_accounts} "
            f"cleaned_accounts={self.cleaned_accounts} "
            f"failed_accounts={self.failed_accounts} "
            f"purged_buckets={self.purged_buckets} "
            f"purged_tokens={self.purged_tokens} "
            f"purged_outbox={self.purged_outbox} "
            f"failure_count={self.failure_count} "
            f"deadlock_count={self.deadlock_count} "
            f"failed_stages={stages} "
            f"sqlstates={sqlstates} "
            f"error_classes={err_classes}"
        )


def _purge_expired_rate_limit_buckets_on_session(
    session: Session,
    *,
    effective_now: datetime,
    batch_size: int,
) -> int:
    """Purge expired `PasswordResetRateLimitBucket` rows at Canonical Lock Level #1.

    Uses non-locking discovery followed by `(scope ASC, bucket_key ASC)` `FOR UPDATE` locking
    — identical to `_upsert_and_lock_reset_buckets` — and re-verifies `expires_at <= effective_now`
    under lock so a bucket refreshed concurrently by a live request is never deleted.
    """
    with session.no_autoflush:
        cand_pairs = list(
            session.execute(
                select(
                    PasswordResetRateLimitBucket.scope,
                    PasswordResetRateLimitBucket.bucket_key,
                )
                .where(PasswordResetRateLimitBucket.expires_at <= effective_now)
                .order_by(
                    PasswordResetRateLimitBucket.expires_at.asc(),
                    PasswordResetRateLimitBucket.id.asc(),
                )
                .limit(batch_size)
            ).all()
        )
    if not cand_pairs:
        return 0

    ordered_pairs = sorted({(str(s), str(k)) for s, k in cand_pairs})
    pair_conds = [
        and_(
            PasswordResetRateLimitBucket.scope == s,
            PasswordResetRateLimitBucket.bucket_key == k,
        )
        for s, k in ordered_pairs
    ]
    lock_stmt = (
        select(PasswordResetRateLimitBucket.id)
        .where(
            or_(*pair_conds),
            PasswordResetRateLimitBucket.expires_at <= effective_now,
        )
        .order_by(
            PasswordResetRateLimitBucket.scope.asc(),
            PasswordResetRateLimitBucket.bucket_key.asc(),
        )
    )
    if session.get_bind().dialect.name == "postgresql":
        lock_stmt = lock_stmt.with_for_update()
    with session.no_autoflush:
        locked_ids = list(session.scalars(lock_stmt).all())
    if not locked_ids:
        return 0

    del_res = session.execute(
        delete(PasswordResetRateLimitBucket).where(
            PasswordResetRateLimitBucket.id.in_(locked_ids),
            PasswordResetRateLimitBucket.expires_at <= effective_now,
        )
    )
    return int(del_res.rowcount or 0)


def _discover_reset_cleanup_account_plans(
    session: Session,
    *,
    effective_now: datetime,
    retention_cutoff: datetime,
    batch_size: int,
) -> list[_ResetCleanupAccountPlan]:
    """Bounded non-locking discovery of accounts with overdue or retention-expired reset records."""
    plans_by_account: dict[tuple[str, str], _ResetCleanupAccountPlan] = {}

    def _plan_for(org_id: str, uid: str) -> _ResetCleanupAccountPlan:
        key = (org_id, uid)
        plan = plans_by_account.get(key)
        if plan is None:
            plan = _ResetCleanupAccountPlan(organisation_id=org_id, user_id=uid)
            plans_by_account[key] = plan
        return plan

    with session.no_autoflush:
        overdue_ob_rows = list(
            session.execute(
                select(
                    PasswordResetDeliveryOutbox.id,
                    PasswordResetDeliveryOutbox.token_id,
                    PasswordResetDeliveryOutbox.organisation_id,
                    PasswordResetDeliveryOutbox.user_id,
                )
                .where(
                    PasswordResetDeliveryOutbox.status.in_(("pending", "processing")),
                    PasswordResetDeliveryOutbox.expires_at <= effective_now,
                )
                .order_by(
                    PasswordResetDeliveryOutbox.expires_at.asc(),
                    PasswordResetDeliveryOutbox.id.asc(),
                )
                .limit(batch_size)
            ).all()
        )
        stale_ob_rows = list(
            session.execute(
                select(
                    PasswordResetDeliveryOutbox.id,
                    PasswordResetDeliveryOutbox.token_id,
                    PasswordResetDeliveryOutbox.organisation_id,
                    PasswordResetDeliveryOutbox.user_id,
                )
                .where(
                    PasswordResetDeliveryOutbox.status.in_(
                        ("sent", "failed", "cancelled", "expired")
                    ),
                    or_(
                        PasswordResetDeliveryOutbox.expires_at <= retention_cutoff,
                        PasswordResetDeliveryOutbox.updated_at <= retention_cutoff,
                    ),
                )
                .order_by(
                    PasswordResetDeliveryOutbox.expires_at.asc(),
                    PasswordResetDeliveryOutbox.id.asc(),
                )
                .limit(batch_size)
            ).all()
        )
        stale_tok_rows = list(
            session.execute(
                select(
                    PasswordResetToken.id,
                    PasswordResetToken.organisation_id,
                    PasswordResetToken.user_id,
                )
                .where(
                    or_(
                        PasswordResetToken.expires_at <= retention_cutoff,
                        and_(
                            PasswordResetToken.consumed_at.is_not(None),
                            PasswordResetToken.consumed_at <= retention_cutoff,
                        ),
                        and_(
                            PasswordResetToken.revoked_at.is_not(None),
                            PasswordResetToken.revoked_at <= retention_cutoff,
                        ),
                    )
                )
                .order_by(
                    PasswordResetToken.expires_at.asc(),
                    PasswordResetToken.id.asc(),
                )
                .limit(batch_size)
            ).all()
        )

    for ob_id, tok_id, org_id, uid in overdue_ob_rows:
        p = _plan_for(str(org_id), str(uid))
        p.overdue_outbox_ids.add(str(ob_id))
        p.referenced_token_ids.add(str(tok_id))

    for ob_id, tok_id, org_id, uid in stale_ob_rows:
        p = _plan_for(str(org_id), str(uid))
        p.stale_outbox_ids.add(str(ob_id))
        p.referenced_token_ids.add(str(tok_id))

    for tok_id, org_id, uid in stale_tok_rows:
        p = _plan_for(str(org_id), str(uid))
        p.stale_token_ids.add(str(tok_id))

    return sorted(plans_by_account.values(), key=lambda p: (p.user_id, p.organisation_id))


def _execute_canonical_cleanup_for_plans(
    session: Session,
    plans: list[_ResetCleanupAccountPlan],
    *,
    effective_now: datetime,
    retention_cutoff: datetime,
    max_tokens_to_delete: int,
    max_outbox_to_delete: int,
    skip_locked_users: bool = False,
) -> tuple[int, int]:
    """Execute account-scoped token/outbox cleanup strictly in `User -> Token -> Outbox` lock order."""
    if not plans:
        return (0, 0)

    dialect_name = session.get_bind().dialect.name

    # ── Canonical Lock Level #2: Lock `User` rows in deterministic `id ASC` order ──
    user_conds = [
        and_(User.id == p.user_id, User.organisation_id == p.organisation_id)
        for p in plans
    ]
    user_stmt = (
        select(User.id, User.organisation_id)
        .where(or_(*user_conds))
        .order_by(User.id.asc())
    )
    if dialect_name == "postgresql":
        user_stmt = user_stmt.with_for_update(skip_locked=skip_locked_users)
    with session.no_autoflush:
        locked_user_rows = list(session.execute(user_stmt).all())

    locked_account_keys = {(str(org_id), str(uid)) for uid, org_id in locked_user_rows}
    active_plans = [
        p for p in plans if (p.organisation_id, p.user_id) in locked_account_keys
    ]
    if not active_plans:
        return (0, 0)

    account_conds = [
        and_(
            PasswordResetToken.organisation_id == p.organisation_id,
            PasswordResetToken.user_id == p.user_id,
        )
        for p in active_plans
    ]
    outbox_account_conds = [
        and_(
            PasswordResetDeliveryOutbox.organisation_id == p.organisation_id,
            PasswordResetDeliveryOutbox.user_id == p.user_id,
        )
        for p in active_plans
    ]
    all_target_token_ids = sorted(
        set().union(*(p.all_token_ids for p in active_plans))
    )
    all_target_outbox_ids = sorted(
        set().union(*(p.all_outbox_ids for p in active_plans))
    )
    stale_token_candidate_set = set().union(*(p.stale_token_ids for p in active_plans))
    stale_outbox_candidate_set = set().union(*(p.stale_outbox_ids for p in active_plans))

    # ── Canonical Lock Level #4: Lock `PasswordResetToken` rows in `id ASC` order ──
    locked_tokens: dict[str, PasswordResetToken] = {}
    if all_target_token_ids:
        tok_stmt = (
            select(PasswordResetToken)
            .where(
                or_(*account_conds),
                PasswordResetToken.id.in_(all_target_token_ids),
            )
            .order_by(PasswordResetToken.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect_name == "postgresql":
            tok_stmt = tok_stmt.with_for_update()
        with session.no_autoflush:
            for t in session.scalars(tok_stmt).all():
                locked_tokens[t.id] = t

    # ── Canonical Lock Level #5: Lock `PasswordResetDeliveryOutbox` rows in `id ASC` order ──
    locked_outbox_rows: list[PasswordResetDeliveryOutbox] = []
    ob_match_conds = []
    if all_target_outbox_ids:
        ob_match_conds.append(PasswordResetDeliveryOutbox.id.in_(all_target_outbox_ids))
    if all_target_token_ids:
        ob_match_conds.append(
            PasswordResetDeliveryOutbox.token_id.in_(all_target_token_ids)
        )
    if ob_match_conds:
        ob_stmt = (
            select(PasswordResetDeliveryOutbox)
            .where(
                or_(*outbox_account_conds),
                or_(*ob_match_conds),
            )
            .order_by(PasswordResetDeliveryOutbox.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect_name == "postgresql":
            ob_stmt = ob_stmt.with_for_update()
        with session.no_autoflush:
            locked_outbox_rows = list(session.scalars(ob_stmt).all())

    # ── Mutations on ALREADY-LOCKED rows (zero out-of-order lock acquisitions) ──
    # 1. Transition overdue non-terminal outbox rows to `expired` & scrub AEAD envelopes
    expired_token_ids_to_revoke: list[str] = []
    overdue_outbox_ids_to_expire: list[str] = []
    inactive_outbox_ids_to_cancel: list[str] = []

    for ob in locked_outbox_rows:
        if ob.status not in ("pending", "processing"):
            continue
        bound_tok = locked_tokens.get(ob.token_id)
        ob_exp = ensure_utc(ob.expires_at)
        tok_exp = ensure_utc(bound_tok.expires_at) if bound_tok is not None else None
        if (ob_exp is not None and ob_exp <= effective_now) or (
            tok_exp is not None and tok_exp <= effective_now
        ):
            if (
                bound_tok is not None
                and bound_tok.consumed_at is None
                and bound_tok.revoked_at is None
            ):
                expired_token_ids_to_revoke.append(bound_tok.id)
                bound_tok.revoked_at = effective_now
                bound_tok.revoked_reason = "expired"
            overdue_outbox_ids_to_expire.append(ob.id)
            ob.status = "expired"
            ob.envelope_nonce = None
            ob.envelope_ciphertext = None
            ob.lease_owner = None
            ob.lease_expires_at = None
            ob.last_error_code = "token_expired"
            ob.updated_at = effective_now
        elif bound_tok is not None and (
            bound_tok.consumed_at is not None or bound_tok.revoked_at is not None
        ):
            inactive_outbox_ids_to_cancel.append(ob.id)
            ob.status = "cancelled"
            ob.envelope_nonce = None
            ob.envelope_ciphertext = None
            ob.lease_owner = None
            ob.lease_expires_at = None
            ob.last_error_code = "token_inactive"
            ob.updated_at = effective_now

    if expired_token_ids_to_revoke:
        session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.id.in_(sorted(set(expired_token_ids_to_revoke))),
                PasswordResetToken.consumed_at.is_(None),
                PasswordResetToken.revoked_at.is_(None),
            )
            .values(revoked_at=effective_now, revoked_reason="expired")
            .execution_options(synchronize_session=False)
        )
    if overdue_outbox_ids_to_expire:
        session.execute(
            update(PasswordResetDeliveryOutbox)
            .where(
                PasswordResetDeliveryOutbox.id.in_(sorted(set(overdue_outbox_ids_to_expire))),
                PasswordResetDeliveryOutbox.status.in_(("pending", "processing")),
            )
            .values(
                status="expired",
                envelope_nonce=None,
                envelope_ciphertext=None,
                lease_owner=None,
                lease_expires_at=None,
                last_error_code="token_expired",
                updated_at=effective_now,
            )
            .execution_options(synchronize_session=False)
        )
    if inactive_outbox_ids_to_cancel:
        session.execute(
            update(PasswordResetDeliveryOutbox)
            .where(
                PasswordResetDeliveryOutbox.id.in_(sorted(set(inactive_outbox_ids_to_cancel))),
                PasswordResetDeliveryOutbox.status.in_(("pending", "processing")),
            )
            .values(
                status="cancelled",
                envelope_nonce=None,
                envelope_ciphertext=None,
                lease_owner=None,
                lease_expires_at=None,
                last_error_code="token_inactive",
                updated_at=effective_now,
            )
            .execution_options(synchronize_session=False)
        )

    # 2. Re-verify retention eligibility under lock before deleting any token or outbox row
    outbox_by_token_id = {ob.token_id: ob for ob in locked_outbox_rows}

    verified_delete_token_ids: list[str] = []
    if max_tokens_to_delete > 0:
        ordered_stale_tokens = sorted(
            (
                locked_tokens[tid]
                for tid in stale_token_candidate_set
                if tid in locked_tokens
            ),
            key=lambda t: (ensure_utc(t.expires_at) or effective_now, t.id),
        )
        for tok in ordered_stale_tokens:
            if len(verified_delete_token_ids) >= max_tokens_to_delete:
                break
            t_exp = ensure_utc(tok.expires_at)
            t_cons = ensure_utc(tok.consumed_at)
            t_rev = ensure_utc(tok.revoked_at)
            # Never delete an active, unconsumed, unrevoked, unexpired token!
            if (
                t_cons is None
                and t_rev is None
                and t_exp is not None
                and t_exp > effective_now
            ):
                continue
            past_retention = (
                (t_exp is not None and t_exp <= retention_cutoff)
                or (t_cons is not None and t_cons <= retention_cutoff)
                or (t_rev is not None and t_rev <= retention_cutoff)
            )
            if not past_retention:
                continue
            bound_ob = outbox_by_token_id.get(tok.id)
            if bound_ob is not None and bound_ob.status in ("pending", "processing"):
                continue
            verified_delete_token_ids.append(tok.id)

    verified_delete_token_set = set(verified_delete_token_ids)

    explicit_delete_outbox_ids: list[str] = []
    if max_outbox_to_delete > 0:
        ordered_stale_outbox = sorted(
            (ob for ob in locked_outbox_rows if ob.id in stale_outbox_candidate_set),
            key=lambda o: (ensure_utc(o.expires_at) or effective_now, o.id),
        )
        for ob in ordered_stale_outbox:
            if len(explicit_delete_outbox_ids) >= max_outbox_to_delete:
                break
            if ob.status not in ("sent", "failed", "cancelled", "expired"):
                continue
            o_exp = ensure_utc(ob.expires_at)
            o_upd = ensure_utc(ob.updated_at)
            if (o_exp is not None and o_exp <= retention_cutoff) or (
                o_upd is not None and o_upd <= retention_cutoff
            ):
                explicit_delete_outbox_ids.append(ob.id)

    cascade_child_outbox_ids = [
        ob.id
        for ob in locked_outbox_rows
        if ob.token_id in verified_delete_token_set
        and ob.status in ("sent", "failed", "cancelled", "expired")
    ]
    all_delete_outbox_ids = sorted(
        set(explicit_delete_outbox_ids) | set(cascade_child_outbox_ids)
    )

    # Delete child terminal outbox rows FIRST, then parent tokens (both already locked!)
    purged_outbox = 0
    if all_delete_outbox_ids:
        del_ob = session.execute(
            delete(PasswordResetDeliveryOutbox).where(
                PasswordResetDeliveryOutbox.id.in_(all_delete_outbox_ids),
                PasswordResetDeliveryOutbox.status.in_(
                    ("sent", "failed", "cancelled", "expired")
                ),
            )
        )
        purged_outbox = int(del_ob.rowcount or 0)

    purged_tokens = 0
    if verified_delete_token_ids:
        del_tok = session.execute(
            delete(PasswordResetToken).where(
                PasswordResetToken.id.in_(sorted(verified_delete_token_ids))
            )
        )
        purged_tokens = int(del_tok.rowcount or 0)

    return (purged_tokens, purged_outbox)


def purge_expired_password_reset_records(
    session: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
    force: bool = False,
    skip_locked_users: bool = False,
) -> dict[str, int]:
    """Bounded retention cleanup obeying canonical WP-3 lock order (`WP3-F04`).

    Acquires locks strictly in global hierarchy order:
      1. `password_reset_rate_limit_buckets` (`(scope ASC, bucket_key ASC)` `FOR UPDATE`)
      2. `users` (`id ASC` `FOR UPDATE`)
      3. `password_reset_tokens` (`id ASC` `FOR UPDATE`)
      4. `password_reset_delivery_outbox` (`id ASC` `FOR UPDATE`)
    """
    if not _is_reset_cleanup_due_now(settings, force=force):
        return {"purged_tokens": 0, "purged_buckets": 0, "purged_outbox": 0}

    ensure_sqlite_immediate_write_tx(session)
    effective_now = now or utcnow()
    retention_cutoff = effective_now - timedelta(
        seconds=settings.password_reset_retention_seconds
    )
    batch_size = settings.password_reset_cleanup_batch_size

    # Canonical Lock Level #1: Purge expired rate-limit buckets FIRST
    purged_buckets = _purge_expired_rate_limit_buckets_on_session(
        session,
        effective_now=effective_now,
        batch_size=batch_size,
    )

    # Non-locking bounded candidate discovery -> Canonical Lock Levels #2 -> #4 -> #5
    plans = _discover_reset_cleanup_account_plans(
        session,
        effective_now=effective_now,
        retention_cutoff=retention_cutoff,
        batch_size=batch_size,
    )
    purged_tokens, purged_outbox = _execute_canonical_cleanup_for_plans(
        session,
        plans,
        effective_now=effective_now,
        retention_cutoff=retention_cutoff,
        max_tokens_to_delete=batch_size,
        max_outbox_to_delete=batch_size,
        skip_locked_users=skip_locked_users,
    )
    _mark_reset_cleanup_completed()

    return {
        "purged_tokens": purged_tokens,
        "purged_buckets": purged_buckets,
        "purged_outbox": purged_outbox,
    }


def _log_maintenance_stage_failure(failure: PasswordResetMaintenanceFailure) -> None:
    logger.error(
        "password_reset.maintenance_stage_failed stage=%s error_class=%s orig_error_class=%s sqlstate=%s deadlock=%s",
        failure.stage,
        failure.error_class,
        failure.orig_error_class or "none",
        failure.sqlstate or "none",
        str(failure.is_deadlock).lower(),
    )


def run_password_reset_maintenance_cleanup(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    now_fn: Callable[[], datetime] = utcnow,
    force: bool = False,
    skip_locked_users: bool = True,
    raise_on_error: bool = False,
) -> PasswordResetMaintenanceCleanupResult:
    """Execute bounded maintenance cleanup in isolated short transactions (`WP3-F04` & `WP3-F05`).

    - Transaction 1 (isolated): purges expired `PasswordResetRateLimitBucket` rows (`#1`).
    - Read-only discovery session: identifies affected `(organisation_id, user_id)` accounts
      without holding row locks.
    - Short per-account transactions: each locks a single `User` (`#2`) -> `PasswordResetToken`
      (`#4`, `id ASC`) -> `PasswordResetDeliveryOutbox` (`#5`, `id ASC`), never holding a
      multi-account transaction across unrelated users.
    - Never silently suppresses `SQLAlchemyError` (including PostgreSQL `SQLSTATE 40P01`
      deadlocks): rolls back failed transactions cleanly, logs sanitized structured diagnostics,
      isolates per-account failures so healthy accounts can still be cleaned, and returns an
      explicit `PasswordResetMaintenanceCleanupResult` with `ok=False` / `status='failed'`
      whenever any stage fails (or re-raises when `raise_on_error=True`).
    """
    if not _is_reset_cleanup_due_now(settings, force=force):
        return PasswordResetMaintenanceCleanupResult(
            status="throttled",
            ok=True,
            executed=False,
            bucket_cleanup_succeeded=False,
            discovery_succeeded=False,
        )

    batch_size = settings.password_reset_cleanup_batch_size
    purged_buckets = 0
    purged_tokens = 0
    purged_outbox = 0
    bucket_cleanup_succeeded = False
    discovery_succeeded = False
    discovered_accounts = 0
    cleaned_accounts = 0
    failed_accounts = 0
    failures: list[PasswordResetMaintenanceFailure] = []

    # Isolated Transaction 1: Rate-limit bucket cleanup (`Level #1` only)
    with session_factory() as rl_session:
        try:
            ensure_sqlite_immediate_write_tx(rl_session)
            rl_now = now_fn()
            purged_buckets = _purge_expired_rate_limit_buckets_on_session(
                rl_session,
                effective_now=rl_now,
                batch_size=batch_size,
            )
            rl_session.commit()
            bucket_cleanup_succeeded = True
        except SQLAlchemyError as exc:
            rl_session.rollback()
            purged_buckets = 0
            failure = sanitize_sqlalchemy_failure(exc, stage="rate_limit_bucket_cleanup")
            failures.append(failure)
            _log_maintenance_stage_failure(failure)
            if raise_on_error:
                raise

    # Non-locking discovery session
    disc_now = now_fn()
    disc_cutoff = disc_now - timedelta(seconds=settings.password_reset_retention_seconds)
    plans: list[_ResetCleanupAccountPlan] = []
    with session_factory() as disc_session:
        try:
            plans = _discover_reset_cleanup_account_plans(
                disc_session,
                effective_now=disc_now,
                retention_cutoff=disc_cutoff,
                batch_size=batch_size,
            )
            disc_session.rollback()
            discovery_succeeded = True
            discovered_accounts = len(plans)
        except SQLAlchemyError as exc:
            disc_session.rollback()
            failure = sanitize_sqlalchemy_failure(exc, stage="candidate_discovery")
            failures.append(failure)
            _log_maintenance_stage_failure(failure)
            if raise_on_error:
                raise
            deadlocks = sum(1 for f in failures if f.is_deadlock)
            return PasswordResetMaintenanceCleanupResult(
                status="failed",
                ok=False,
                executed=True,
                bucket_cleanup_succeeded=bucket_cleanup_succeeded,
                discovery_succeeded=False,
                discovered_accounts=0,
                cleaned_accounts=0,
                failed_accounts=0,
                purged_buckets=purged_buckets,
                purged_tokens=0,
                purged_outbox=0,
                failure_count=len(failures),
                deadlock_count=deadlocks,
                failures=tuple(failures),
            )

    # Short per-account canonical transactions (`User -> Token -> Outbox`)
    rem_tokens = batch_size
    rem_outbox = batch_size
    for plan in plans:
        if rem_tokens <= 0 and rem_outbox <= 0 and not plan.overdue_outbox_ids:
            break
        with session_factory() as acct_session:
            try:
                ensure_sqlite_immediate_write_tx(acct_session)
                acct_now = now_fn()
                acct_cutoff = acct_now - timedelta(
                    seconds=settings.password_reset_retention_seconds
                )
                dt, do = _execute_canonical_cleanup_for_plans(
                    acct_session,
                    [plan],
                    effective_now=acct_now,
                    retention_cutoff=acct_cutoff,
                    max_tokens_to_delete=max(0, rem_tokens),
                    max_outbox_to_delete=max(0, rem_outbox),
                    skip_locked_users=skip_locked_users,
                )
                acct_session.commit()
                cleaned_accounts += 1
                purged_tokens += dt
                purged_outbox += do
                rem_tokens = max(0, rem_tokens - dt)
                rem_outbox = max(0, rem_outbox - do)
            except SQLAlchemyError as exc:
                acct_session.rollback()
                failed_accounts += 1
                failure = sanitize_sqlalchemy_failure(exc, stage="account_cleanup")
                failures.append(failure)
                _log_maintenance_stage_failure(failure)
                if raise_on_error:
                    raise

    if failures:
        deadlocks = sum(1 for f in failures if f.is_deadlock)
        return PasswordResetMaintenanceCleanupResult(
            status="failed",
            ok=False,
            executed=True,
            bucket_cleanup_succeeded=bucket_cleanup_succeeded,
            discovery_succeeded=discovery_succeeded,
            discovered_accounts=discovered_accounts,
            cleaned_accounts=cleaned_accounts,
            failed_accounts=failed_accounts,
            purged_buckets=purged_buckets,
            purged_tokens=purged_tokens,
            purged_outbox=purged_outbox,
            failure_count=len(failures),
            deadlock_count=deadlocks,
            failures=tuple(failures),
        )

    _mark_reset_cleanup_completed()
    return PasswordResetMaintenanceCleanupResult(
        status="succeeded",
        ok=True,
        executed=True,
        bucket_cleanup_succeeded=bucket_cleanup_succeeded,
        discovery_succeeded=discovery_succeeded,
        discovered_accounts=discovered_accounts,
        cleaned_accounts=cleaned_accounts,
        failed_accounts=0,
        purged_buckets=purged_buckets,
        purged_tokens=purged_tokens,
        purged_outbox=purged_outbox,
        failure_count=0,
        deadlock_count=0,
        failures=(),
    )


def _upsert_and_lock_reset_buckets(
    session: Session,
    bucket_specs: list[tuple[str, str]],
    *,
    now: datetime,
    initial_expires_at: datetime,
) -> dict[str, PasswordResetRateLimitBucket]:
    """Ensure `(scope, bucket_key)` rows exist and lock them in deterministic order."""
    ordered = sorted(set(bucket_specs))
    dialect_name = session.get_bind().dialect.name
    values = [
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
    if dialect_name == "postgresql":
        ins = pg_insert(PasswordResetRateLimitBucket).values(values).on_conflict_do_nothing(
            index_elements=["scope", "bucket_key"]
        )
        session.execute(ins)
    elif dialect_name == "sqlite":
        ins = sqlite_insert(PasswordResetRateLimitBucket).values(values).on_conflict_do_nothing(
            index_elements=["scope", "bucket_key"]
        )
        session.execute(ins)
    else:
        for row_val in values:
            existing = session.scalar(
                select(PasswordResetRateLimitBucket).where(
                    PasswordResetRateLimitBucket.scope == row_val["scope"],
                    PasswordResetRateLimitBucket.bucket_key == row_val["bucket_key"],
                )
            )
            if existing is None:
                session.add(PasswordResetRateLimitBucket(**row_val))
        session.flush()

    conds = [
        and_(
            PasswordResetRateLimitBucket.scope == scope,
            PasswordResetRateLimitBucket.bucket_key == bkey,
        )
        for scope, bkey in ordered
    ]
    stmt = (
        select(PasswordResetRateLimitBucket)
        .where(or_(*conds))
        .order_by(
            PasswordResetRateLimitBucket.scope.asc(),
            PasswordResetRateLimitBucket.bucket_key.asc(),
        )
        .execution_options(populate_existing=True)
    )
    if dialect_name == "postgresql":
        stmt = stmt.with_for_update()
    rows = session.scalars(stmt).all()
    return {r.scope: r for r in rows}


def _evaluate_and_advance_bucket(
    bucket: PasswordResetRateLimitBucket,
    *,
    now: datetime,
    window_seconds: int,
    max_attempts: int,
    cooldown_seconds: int,
    retention_seconds: int,
) -> tuple[bool, int]:
    """Advance a single locked reset rate-limit bucket; returns `(allowed, retry_after_seconds)`."""
    cooldown_exp = ensure_utc(bucket.cooldown_until)
    if cooldown_exp is not None and cooldown_exp > now:
        bucket.blocked_count = int(bucket.blocked_count or 0) + 1
        bucket.updated_at = now
        bucket.expires_at = max(
            ensure_utc(bucket.expires_at) or now,
            cooldown_exp + timedelta(seconds=retention_seconds),
        )
        retry_s = max(1, int((cooldown_exp - now).total_seconds()))
        return False, retry_s

    if cooldown_exp is not None and cooldown_exp <= now:
        bucket.cooldown_until = None
        bucket.attempt_count = 0
        bucket.blocked_count = 0
        bucket.window_started_at = now

    win_start = ensure_utc(bucket.window_started_at) or now
    if (now - win_start).total_seconds() >= window_seconds:
        bucket.attempt_count = 0
        bucket.blocked_count = 0
        bucket.window_started_at = now

    if int(bucket.attempt_count or 0) >= max_attempts:
        new_cooldown = now + timedelta(seconds=cooldown_seconds)
        bucket.cooldown_until = new_cooldown
        bucket.blocked_count = int(bucket.blocked_count or 0) + 1
        bucket.updated_at = now
        bucket.expires_at = new_cooldown + timedelta(seconds=retention_seconds)
        return False, cooldown_seconds

    bucket.attempt_count = int(bucket.attempt_count or 0) + 1
    bucket.last_attempt_at = now
    bucket.updated_at = now
    bucket.expires_at = now + timedelta(seconds=max(window_seconds, retention_seconds))
    return True, 0


def _should_emit_throttled_block_audit(
    bucket: PasswordResetRateLimitBucket,
    *,
    now: datetime,
    interval_seconds: int,
) -> bool:
    last_aud = ensure_utc(bucket.last_blocked_audit_at)
    if last_aud is None or (now - last_aud).total_seconds() >= interval_seconds:
        bucket.last_blocked_audit_at = now
        return True
    return False


# ── 1. Consolidated Authenticated Password Change (`POST /auth/password/change` & `PATCH /auth/profile`) ─


def change_authenticated_user_password(
    session: Session,
    settings: Settings,
    *,
    actor: ActorContext,
    raw_current_password: object,
    raw_new_password: object,
    request: Request | None = None,
    profile_updates: ProfileMetadataUpdateSpec | None = None,
    user_serializer: Any | None = None,
) -> dict[str, Any]:
    """Atomically verify current password, enforce WP-3 policy, update hash, and revoke ALL sessions.

    Shared authoritative implementation for BOTH:
    - `POST /api/v1/auth/password/change`
    - `PATCH /api/v1/auth/profile` when `new_password` is supplied (`WP3-F02`)

    Lock order (`WP3-F03`): `User` (`FOR UPDATE`) -> `UserSession` (`FOR UPDATE` / `UPDATE`) ->
    `PasswordResetToken` (`UPDATE`) -> `PasswordResetDeliveryOutbox` (`UPDATE`).
    """
    try:
        live_actor = revalidate_live_actor(session, actor, settings)
        # Release read-only `FOR SHARE` locks acquired by `revalidate_live_actor` on PostgreSQL
        # before acquiring exclusive `FOR UPDATE` in canonical order (`User` -> `UserSession`),
        # preventing `FOR SHARE -> FOR UPDATE` lock-upgrade deadlocks.
        session.rollback()
    except SQLAlchemyError:
        session.rollback()
        raise_auth_service_unavailable()

    if live_actor.auth_method != "session" or not live_actor.session_id:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Authentication required. Provide a valid Bearer session token.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=401,
            recovery_hint="Sign in via POST /api/v1/auth/login and retry with a live Bearer session.",
        )

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect_name = session.get_bind().dialect.name
        now = utcnow()

        # Canonical Lock #1: `User` (`FOR UPDATE`)
        user_stmt = (
            select(User)
            .where(
                User.id == live_actor.user_id,
                User.organisation_id == live_actor.organisation_id,
            )
            .execution_options(populate_existing=True)
        )
        if dialect_name == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            locked_user = session.scalar(user_stmt)
            org = (
                session.get(Organisation, locked_user.organisation_id)
                if locked_user is not None
                else None
            )

        if locked_user is None or not locked_user.is_active:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Account is inactive or no longer exists.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=403,
            )

        # Canonical Lock #2: `UserSession` (`id ASC FOR UPDATE`) — locks actor session + all active
        # sibling sessions deterministically before any `PasswordResetToken` lock is requested.
        sess_stmt = (
            select(UserSession)
            .where(
                UserSession.user_id == locked_user.id,
                UserSession.organisation_id == locked_user.organisation_id,
                or_(
                    UserSession.id == live_actor.session_id,
                    UserSession.revoked_at.is_(None),
                ),
            )
            .order_by(UserSession.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect_name == "postgresql":
            sess_stmt = sess_stmt.with_for_update()
        with session.no_autoflush:
            locked_sessions = list(session.scalars(sess_stmt).all())
        locked_sess = next(
            (s for s in locked_sessions if s.id == live_actor.session_id),
            None,
        )
        sess_exp = ensure_utc(locked_sess.expires_at) if locked_sess is not None else None
        if (
            locked_sess is None
            or locked_sess.revoked_at is not None
            or sess_exp is None
            or sess_exp <= now
            or is_session_idle_expired(locked_sess, now, settings)
        ):
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Session token is invalid, expired, or revoked. Please sign in again.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=401,
                recovery_hint="Sign in with valid workspace credentials to obtain a fresh session.",
            )

        change_source = "profile_update" if profile_updates is not None else "password_change"
        prior_hash = locked_user.password_hash
        if (
            type(raw_current_password) is not str
            or not raw_current_password
            or not prior_hash
            or not verify_password(raw_current_password, prior_hash)
        ):
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password.change_failed",
                outcome="failure",
                organisation_id=locked_user.organisation_id,
                user_id=locked_user.id,
                actor_id=live_actor.user_id,
                session_id=live_actor.session_id,
                email_for_hmac=locked_user.email,
                request=request,
                metadata={"reason": "invalid_current_password", "source": change_source},
            )
            session.commit()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Current password is incorrect.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=400,
                recovery_hint="Verify your current password and try again.",
            )

        effective_display_name = (
            profile_updates.display_name.strip()
            if (profile_updates is not None and profile_updates.display_name is not None)
            else locked_user.display_name
        )
        account_ctx = AccountPasswordContext(
            email=locked_user.email,
            display_name=effective_display_name,
            organisation_slug=org.slug if org is not None else "",
            organisation_name=org.name if org is not None else "",
            role=locked_user.role,
        )
        try:
            validate_password_policy(raw_new_password, account_context=account_ctx)
        except PasswordPolicyViolationError as pol_exc:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password.change_failed",
                outcome="failure",
                organisation_id=locked_user.organisation_id,
                user_id=locked_user.id,
                actor_id=live_actor.user_id,
                session_id=live_actor.session_id,
                email_for_hmac=locked_user.email,
                request=request,
                metadata={
                    "reason": "policy_violation",
                    "policy_rule": pol_exc.rule,
                    "source": change_source,
                },
            )
            session.commit()
            raise pol_exc.to_domain_error(http_status=422) from None

        assert type(raw_new_password) is str
        if raw_new_password == raw_current_password or verify_password(raw_new_password, prior_hash):
            reuse_err = PasswordPolicyViolationError(
                rule="password_reuse",
                message="New password must differ from your current password.",
                recovery_hint="Choose a new passphrase that is different from your existing password.",
            )
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password.change_failed",
                outcome="failure",
                organisation_id=locked_user.organisation_id,
                user_id=locked_user.id,
                actor_id=live_actor.user_id,
                session_id=live_actor.session_id,
                email_for_hmac=locked_user.email,
                request=request,
                metadata={
                    "reason": "password_reuse",
                    "policy_rule": "password_reuse",
                    "source": change_source,
                },
            )
            session.commit()
            raise reuse_err.to_domain_error(http_status=422)

        new_hash = hash_password(raw_new_password)
        update_values: dict[str, Any] = {"password_hash": new_hash}
        if profile_updates is not None:
            if profile_updates.display_name is not None:
                update_values["display_name"] = effective_display_name
            if profile_updates.job_title is not None:
                update_values["job_title"] = profile_updates.job_title.strip()
            if profile_updates.locale_preference is not None:
                update_values["locale_preference"] = canonicalize_bcp47(
                    profile_updates.locale_preference
                )
            if profile_updates.editor_preferences is not None:
                update_values["editor_preferences_json"] = {
                    **(locked_user.editor_preferences_json or {}),
                    **profile_updates.editor_preferences,
                }

        upd_res = session.execute(
            update(User)
            .where(
                User.id == locked_user.id,
                User.organisation_id == locked_user.organisation_id,
                User.is_active.is_(True),
                User.password_hash == prior_hash,
            )
            .values(**update_values)
            .execution_options(synchronize_session=False)
        )
        if int(upd_res.rowcount or 0) != 1:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Current password is incorrect.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=400,
                recovery_hint="Verify your current password and try again.",
            )

        # Keep in-memory ORM attributes synchronized for callers serializing `locked_user`
        for attr_k, attr_v in update_values.items():
            setattr(locked_user, attr_k, attr_v)

        # Canonical Lock L3 & L4: revoke open MFA login challenges and MFA step-up grants
        from app.services.mfa_service import revoke_open_mfa_transients_for_user

        revoke_open_mfa_transients_for_user(
            session,
            organisation_id=locked_user.organisation_id,
            user_id=locked_user.id,
            reason="password_changed",
            now=now,
        )

        # Revoke ALL active sessions for the user INCLUDING the session performing the change (`WP3-F02`)
        revoked_sessions_count = revoke_user_sessions(
            session,
            user_id=locked_user.id,
            organisation_id=locked_user.organisation_id,
            reason="password_changed",
            revoked_by_user_id=live_actor.user_id,
            exclude_session_id=None,
        )
        # Canonical Lock #3 & #4: `PasswordResetToken` -> `PasswordResetDeliveryOutbox`
        revoked_reset_tokens_count = revoke_outstanding_reset_tokens_for_user(
            session,
            user_id=locked_user.id,
            organisation_id=locked_user.organisation_id,
            reason="password_changed",
            now=now,
        )
        record_auth_security_event(
            session,
            settings,
            event_type="auth.password.changed",
            outcome="revoked" if revoked_sessions_count else "success",
            organisation_id=locked_user.organisation_id,
            user_id=locked_user.id,
            actor_id=live_actor.user_id,
            session_id=live_actor.session_id,
            email_for_hmac=locked_user.email,
            request=request,
            metadata={
                "source": change_source,
                "revoked_sessions_count": revoked_sessions_count,
                "revoked_current_session": True,
                "revoked_reset_tokens_count": revoked_reset_tokens_count,
                "reauthentication_required": True,
            },
        )
        if profile_updates is not None and profile_updates.emit_profile_audit:
            record_audit_event(
                session,
                organisation_id=locked_user.organisation_id,
                project_id=None,
                actor_id=live_actor.user_id,
                action="user.profile_updated",
                entity_type="user",
                entity_id=locked_user.id,
                summary=f"Updated profile preferences for '{locked_user.display_name}'.",
            )
        serialized_user = user_serializer(locked_user) if callable(user_serializer) else None
        session.commit()
        resp_payload: dict[str, Any] = {
            "status": "password_changed",
            "reauthentication_required": True,
            "session_revoked": True,
            "revoked_sessions_count": revoked_sessions_count,
            "message": "Password updated. All active sessions have been revoked; please sign in again.",
        }
        if serialized_user is not None:
            resp_payload["user"] = serialized_user
        return resp_payload
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_auth_service_unavailable()


# ── 2. Password Reset Request (`POST /api/v1/auth/password-reset/request`) ────


def request_password_reset(
    session: Session,
    settings: Settings,
    *,
    raw_email: object,
    delivery_adapter: PasswordResetDeliveryAdapter,
    outbox_worker: PasswordResetOutboxWorker | None = None,
    request: Request | None = None,
) -> dict[str, Any]:
    """Process a password reset request via durable async outbox (`WP3-F01`) & canonical locks (`WP3-F03`)."""
    normalized_email = normalize_and_validate_reset_email(raw_email)

    # Pure in-memory config availability check BEFORE any user lookup (zero network I/O)
    if not delivery_adapter.is_available():
        try:
            ensure_sqlite_immediate_write_tx(session)
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.delivery_unavailable",
                outcome="denied",
                organisation_id=None,
                user_id=None,
                email_for_hmac=normalized_email,
                request=request,
                metadata={"delivery_backend": delivery_adapter.backend_name},
            )
            session.commit()
        except SQLAlchemyError:
            session.rollback()
            raise_auth_service_unavailable()

        raise CatDomainError(
            DiagnosticErrorCode.PASSWORD_RESET_DELIVERY_UNAVAILABLE,
            "Password reset email delivery is not configured in this environment.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=503,
            retryable=False,
            recovery_hint="Contact a workspace administrator to reset your password.",
        )

    canonical_ip = resolve_effective_client_ip(request, settings)
    bkeys = compute_reset_request_bucket_keys(normalized_email, canonical_ip, settings)
    ip_corr_hmac = compute_reset_ip_correlation_hmac(canonical_ip, settings)

    # Equivalent upfront CSPRNG + HMAC + UUID generation across all account states
    candidate_raw_token = generate_raw_reset_token()
    candidate_token_hmac = compute_reset_token_hmac(candidate_raw_token, settings)
    candidate_token_id = str(uuid.uuid4())
    candidate_outbox_id = str(uuid.uuid4())

    enqueued_outbox = False

    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect_name = session.get_bind().dialect.name
        now = utcnow()
        # NOTE (`WP3-F04`): Cross-account retention cleanup is intentionally NOT run inline inside
        # `request_password_reset`; `PasswordResetOutboxWorker` / CLI runs isolated maintenance.

        initial_exp = now + timedelta(
            seconds=max(
                settings.password_reset_request_window_seconds,
                settings.password_reset_retention_seconds,
            )
        )
        # Canonical Lock #0: Rate-limit buckets in deterministic `(scope, bucket_key)` order
        buckets = _upsert_and_lock_reset_buckets(
            session,
            [
                ("email", bkeys.email_key),
                ("email_ip", bkeys.email_ip_key),
                ("ip", bkeys.ip_key),
            ],
            now=now,
            initial_expires_at=initial_exp,
        )

        ip_ok, ip_retry = _evaluate_and_advance_bucket(
            buckets["ip"],
            now=now,
            window_seconds=settings.password_reset_request_window_seconds,
            max_attempts=settings.password_reset_max_requests_per_ip,
            cooldown_seconds=settings.password_reset_cooldown_seconds,
            retention_seconds=settings.password_reset_retention_seconds,
        )
        email_ip_ok, email_ip_retry = _evaluate_and_advance_bucket(
            buckets["email_ip"],
            now=now,
            window_seconds=settings.password_reset_request_window_seconds,
            max_attempts=settings.password_reset_max_requests_per_email_ip,
            cooldown_seconds=settings.password_reset_cooldown_seconds,
            retention_seconds=settings.password_reset_retention_seconds,
        )

        if not ip_ok or not email_ip_ok:
            blocking_scope = "email_ip" if not email_ip_ok else "ip"
            blocking_bucket = buckets[blocking_scope]
            if _should_emit_throttled_block_audit(
                blocking_bucket,
                now=now,
                interval_seconds=settings.password_reset_blocked_audit_interval_seconds,
            ):
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.password_reset.rate_limited",
                    outcome="denied",
                    organisation_id=None,
                    user_id=None,
                    email_for_hmac=normalized_email,
                    request=request,
                    metadata={
                        "scope": blocking_scope,
                        "blocked_count": int(blocking_bucket.blocked_count or 0),
                    },
                )
            session.commit()
            raise_reset_rate_limited(max(ip_retry, email_ip_retry))

        email_ok, _ = _evaluate_and_advance_bucket(
            buckets["email"],
            now=now,
            window_seconds=settings.password_reset_request_window_seconds,
            max_attempts=settings.password_reset_max_requests_per_email,
            cooldown_seconds=settings.password_reset_cooldown_seconds,
            retention_seconds=settings.password_reset_retention_seconds,
        )

        # Canonical Lock #1: `User` (`FOR UPDATE`)
        user_stmt = select(User).where(func.lower(User.email) == normalized_email)
        if dialect_name == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            target_user = session.scalar(user_stmt)

        # Equivalent AES-256-GCM envelope encryption + bounded active-token index probe on ALL
        # non-429 paths so active, inactive, unknown, and email-throttled requests execute the
        # same cryptographic & SQL query-plan primitives without artificial fixed sleeps.
        probe_org_id = (
            target_user.organisation_id if target_user is not None else _DUMMY_SENTINEL_UUID
        )
        probe_user_id = target_user.id if target_user is not None else _DUMMY_SENTINEL_UUID
        env_nonce, env_ciphertext = encrypt_outbox_envelope(
            settings,
            outbox_id=candidate_outbox_id,
            token_id=candidate_token_id,
            organisation_id=probe_org_id,
            user_id=probe_user_id,
            raw_token=candidate_raw_token,
            recipient_email=target_user.email if target_user is not None else normalized_email,
            recipient_display_name=(
                target_user.display_name if target_user is not None else "Workspace User"
            ),
        )

        # Canonical Lock #4: `PasswordResetToken` (`FOR UPDATE`, ordered by `id ASC`)
        open_tok_stmt = (
            select(PasswordResetToken)
            .where(
                PasswordResetToken.organisation_id == probe_org_id,
                PasswordResetToken.user_id == probe_user_id,
                PasswordResetToken.consumed_at.is_(None),
                PasswordResetToken.revoked_at.is_(None),
            )
            .order_by(PasswordResetToken.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect_name == "postgresql" and target_user is not None:
            open_tok_stmt = open_tok_stmt.with_for_update()
        with session.no_autoflush:
            open_tokens = list(session.scalars(open_tok_stmt).all())
        active_tokens = [
            t for t in open_tokens if (ensure_utc(t.expires_at) or now) > now
        ]

        if not email_ok:
            if _should_emit_throttled_block_audit(
                buckets["email"],
                now=now,
                interval_seconds=settings.password_reset_blocked_audit_interval_seconds,
            ):
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.password_reset.rate_limited",
                    outcome="denied",
                    organisation_id=target_user.organisation_id if target_user is not None else None,
                    user_id=target_user.id if target_user is not None else None,
                    email_for_hmac=normalized_email,
                    request=request,
                    metadata={
                        "scope": "email",
                        "suppressed_delivery": True,
                        "blocked_count": int(buckets["email"].blocked_count or 0),
                    },
                )
            session.commit()
            return {
                "status": "accepted",
                "message": UNIFORM_RESET_REQUEST_MESSAGE,
            }

        if target_user is None:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.requested",
                outcome="failure",
                organisation_id=None,
                user_id=None,
                email_for_hmac=normalized_email,
                request=request,
                metadata={"reason": "unknown_account", "dispatched": False},
            )
            session.commit()
            return {
                "status": "accepted",
                "message": UNIFORM_RESET_REQUEST_MESSAGE,
            }

        if not target_user.is_active:
            revoke_outstanding_reset_tokens_for_user(
                session,
                user_id=target_user.id,
                organisation_id=target_user.organisation_id,
                reason="account_deactivated",
                now=now,
            )
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.requested",
                outcome="denied",
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                email_for_hmac=normalized_email,
                request=request,
                metadata={"reason": "account_inactive", "dispatched": False},
            )
            session.commit()
            return {
                "status": "accepted",
                "message": UNIFORM_RESET_REQUEST_MESSAGE,
            }

        # Supersede oldest active tokens beyond `password_reset_max_active_tokens_per_user - 1`
        active_by_age = sorted(
            active_tokens,
            key=lambda t: (ensure_utc(t.created_at) or now, t.id),
        )
        max_keep_prior = max(0, settings.password_reset_max_active_tokens_per_user - 1)
        tokens_to_supersede = (
            active_by_age[: len(active_by_age) - max_keep_prior]
            if len(active_by_age) > max_keep_prior
            else []
        )
        superseded_ids: list[str] = []
        for old_tok in tokens_to_supersede:
            old_tok.revoked_at = now
            old_tok.revoked_reason = "superseded"
            superseded_ids.append(old_tok.id)

        expires_at = now + timedelta(seconds=settings.password_reset_token_ttl_seconds)
        new_tok = PasswordResetToken(
            id=candidate_token_id,
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            token_hmac=candidate_token_hmac,
            expires_at=expires_at,
            requested_ip_hmac=ip_corr_hmac,
            created_at=now,
        )
        session.add(new_tok)
        # Flush all `PasswordResetToken` (`Level #4`) changes BEFORE touching `Outbox` (`Level #5`)
        session.flush()

        # Canonical Lock #5: Cancel pending/processing outbox entries for superseded tokens + insert new outbox row
        if superseded_ids:
            cancel_active_outbox_for_token_ids(
                session,
                token_ids=superseded_ids,
                reason_code="superseded",
                now=now,
            )

        outbox_row = PasswordResetDeliveryOutbox(
            id=candidate_outbox_id,
            token_id=new_tok.id,
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            status="pending",
            envelope_nonce=env_nonce,
            envelope_ciphertext=env_ciphertext,
            attempt_count=0,
            max_attempts=settings.password_reset_outbox_max_attempts,
            available_at=now,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        session.add(outbox_row)

        record_auth_security_event(
            session,
            settings,
            event_type="auth.password_reset.requested",
            outcome="success",
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            email_for_hmac=normalized_email,
            request=request,
            metadata={
                "delivery_backend": delivery_adapter.backend_name,
                "queued_outbox": True,
                "superseded_tokens_count": len(superseded_ids),
                "expires_in_seconds": settings.password_reset_token_ttl_seconds,
            },
        )
        session.commit()
        enqueued_outbox = True
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_auth_service_unavailable()

    if enqueued_outbox and outbox_worker is not None:
        # Non-blocking O(1) wake signal (`Event.set()`); never waits for SMTP/transport!
        outbox_worker.notify()

    return {
        "status": "accepted",
        "message": UNIFORM_RESET_REQUEST_MESSAGE,
    }


# ── 3. Password Reset Confirmation (`POST /api/v1/auth/password-reset/confirm`) ─


def confirm_password_reset(
    session: Session,
    settings: Settings,
    *,
    raw_token: object,
    raw_new_password: object,
    request: Request | None = None,
) -> dict[str, Any]:
    """Validate new password & reset token, then atomically consume token, update hash, and revoke sessions.

    Enforces Canonical WP-3 Lock Order (`WP3-F03`):
      1. Non-locking token lookup identifies `(cand_token_id, cand_user_id, cand_org_id)`.
      2. Lock `User` (`FOR UPDATE`).
      3. Lock `PasswordResetToken` (`FOR UPDATE`) and revalidate ownership, org binding,
         expiry, consumption, and revocation under lock.
      4. Consume token conditionally, update `User.password_hash`, revoke all `UserSession`s,
         and revoke/cancel sibling `PasswordResetToken`s & `PasswordResetDeliveryOutbox` rows.
    """
    canonical_ip = resolve_effective_client_ip(request, settings)
    confirm_ip_key = compute_reset_confirm_ip_bucket_key(canonical_ip, settings)
    ip_corr_hmac = compute_reset_ip_correlation_hmac(canonical_ip, settings)

    # Step 1: Isolated DB-backed per-IP confirmation rate limit transaction
    try:
        ensure_sqlite_immediate_write_tx(session)
        now = utcnow()
        initial_exp = now + timedelta(
            seconds=max(
                settings.password_reset_request_window_seconds,
                settings.password_reset_retention_seconds,
            )
        )
        confirm_buckets = _upsert_and_lock_reset_buckets(
            session,
            [("confirm_ip", confirm_ip_key)],
            now=now,
            initial_expires_at=initial_exp,
        )
        confirm_ok, confirm_retry = _evaluate_and_advance_bucket(
            confirm_buckets["confirm_ip"],
            now=now,
            window_seconds=settings.password_reset_request_window_seconds,
            max_attempts=settings.password_reset_confirm_max_attempts_per_ip,
            cooldown_seconds=settings.password_reset_cooldown_seconds,
            retention_seconds=settings.password_reset_retention_seconds,
        )
        if not confirm_ok:
            if _should_emit_throttled_block_audit(
                confirm_buckets["confirm_ip"],
                now=now,
                interval_seconds=settings.password_reset_blocked_audit_interval_seconds,
            ):
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.password_reset.confirm_rate_limited",
                    outcome="denied",
                    organisation_id=None,
                    user_id=None,
                    request=request,
                    metadata={
                        "scope": "confirm_ip",
                        "blocked_count": int(confirm_buckets["confirm_ip"].blocked_count or 0),
                    },
                )
            session.commit()
            raise_reset_rate_limited(confirm_retry)
        session.commit()
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_auth_service_unavailable()

    # Step 2: Validate account-independent password policy BEFORE touching any reset token
    try:
        validate_password_policy(raw_new_password, account_context=None)
    except PasswordPolicyViolationError as pol_exc:
        raise pol_exc.to_domain_error(http_status=422) from None

    # Step 3: Validate token structural plausibility and compute HMAC digest
    token_plausible = (
        type(raw_token) is str
        and raw_token.startswith(RESET_TOKEN_PREFIX)
        and bool(_PLAUSIBLE_TOKEN_RE.match(raw_token))
    )
    token_for_hmac = raw_token if token_plausible else f"{RESET_TOKEN_PREFIX}{'0' * 43}"
    assert type(token_for_hmac) is str
    token_hmac = compute_reset_token_hmac(token_for_hmac, settings)

    # Step 4: Canonical-lock-ordered atomic redemption (`User` FOR UPDATE -> `PasswordResetToken` FOR UPDATE)
    try:
        ensure_sqlite_immediate_write_tx(session)
        dialect_name = session.get_bind().dialect.name
        now = utcnow()

        if not token_plausible:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.confirm_failed",
                outcome="failure",
                organisation_id=None,
                user_id=None,
                request=request,
                metadata={"reason": "malformed_token"},
            )
            session.commit()
            raise_uniform_reset_invalid()

        # Step 4a: Non-locking identification lookup ONLY (never trusted as proof of validity!)
        with session.no_autoflush:
            unlocked_ident = session.execute(
                select(
                    PasswordResetToken.id,
                    PasswordResetToken.user_id,
                    PasswordResetToken.organisation_id,
                ).where(PasswordResetToken.token_hmac == token_hmac)
            ).first()

        if unlocked_ident is None:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.confirm_failed",
                outcome="failure",
                organisation_id=None,
                user_id=None,
                request=request,
                metadata={"reason": "unknown_token"},
            )
            session.commit()
            raise_uniform_reset_invalid()

        cand_token_id, cand_user_id, cand_org_id = (
            str(unlocked_ident[0]),
            str(unlocked_ident[1]),
            str(unlocked_ident[2]),
        )

        # Step 4b: Canonical Lock #2 — Lock `User` (`FOR UPDATE`) FIRST
        user_stmt = (
            select(User)
            .where(
                User.id == cand_user_id,
                User.organisation_id == cand_org_id,
            )
            .execution_options(populate_existing=True)
        )
        if dialect_name == "postgresql":
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            target_user = session.scalar(user_stmt)
            org = (
                session.get(Organisation, target_user.organisation_id)
                if target_user is not None
                else None
            )

        # Step 4b.1: Canonical Lock L3 & L4 — Lock open `MfaLoginChallenge` & `MfaStepUpGrant` rows (`id ASC`)
        locked_mfa_challenges: list[MfaLoginChallenge] = []
        locked_mfa_stepups: list[MfaStepUpGrant] = []
        if target_user is not None:
            ch_mfa_stmt = (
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
            su_mfa_stmt = (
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
            if dialect_name == "postgresql":
                ch_mfa_stmt = ch_mfa_stmt.with_for_update()
                su_mfa_stmt = su_mfa_stmt.with_for_update()
            with session.no_autoflush:
                locked_mfa_challenges = list(session.scalars(ch_mfa_stmt).all())
                locked_mfa_stepups = list(session.scalars(su_mfa_stmt).all())

        # Step 4c: Canonical Lock L7 — Lock active `UserSession` rows (`id ASC FOR UPDATE`)
        # BEFORE acquiring `PasswordResetToken` locks so `confirm_password_reset` strictly
        # obeys `User (#2) -> UserSession (#3) -> PasswordResetToken (#4) -> Outbox (#5)`.
        if dialect_name == "postgresql" and target_user is not None:
            with session.no_autoflush:
                session.scalars(
                    select(UserSession.id)
                    .where(
                        UserSession.organisation_id == target_user.organisation_id,
                        UserSession.user_id == target_user.id,
                        UserSession.revoked_at.is_(None),
                    )
                    .order_by(UserSession.id.asc())
                    .with_for_update()
                ).all()

        # Step 4d: Canonical Lock #4 — Lock `PasswordResetToken` rows (`id ASC FOR UPDATE`)
        # (both `cand_token_id` and any open sibling tokens) and revalidate from locked state!
        tok_stmt = (
            select(PasswordResetToken)
            .where(
                or_(
                    and_(
                        PasswordResetToken.id == cand_token_id,
                        PasswordResetToken.token_hmac == token_hmac,
                    ),
                    and_(
                        PasswordResetToken.organisation_id == cand_org_id,
                        PasswordResetToken.user_id == cand_user_id,
                        PasswordResetToken.consumed_at.is_(None),
                        PasswordResetToken.revoked_at.is_(None),
                    ),
                )
            )
            .order_by(PasswordResetToken.id.asc())
            .execution_options(populate_existing=True)
        )
        if dialect_name == "postgresql":
            tok_stmt = tok_stmt.with_for_update()
        with session.no_autoflush:
            locked_tok_rows = list(session.scalars(tok_stmt).all())
        tok_row = next(
            (
                t
                for t in locked_tok_rows
                if t.id == cand_token_id and t.token_hmac == token_hmac
            ),
            None,
        )

        if (
            tok_row is None
            or tok_row.user_id != cand_user_id
            or tok_row.organisation_id != cand_org_id
        ):
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.confirm_failed",
                outcome="failure",
                organisation_id=None,
                user_id=None,
                request=request,
                metadata={"reason": "unknown_token"},
            )
            session.commit()
            raise_uniform_reset_invalid()

        tok_exp = ensure_utc(tok_row.expires_at)
        if (
            tok_row.consumed_at is not None
            or tok_row.revoked_at is not None
            or tok_exp is None
            or tok_exp <= now
        ):
            fail_reason = (
                "already_consumed"
                if tok_row.consumed_at is not None
                else ("revoked" if tok_row.revoked_at is not None else "expired")
            )
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.confirm_failed",
                outcome="failure",
                organisation_id=tok_row.organisation_id,
                user_id=tok_row.user_id,
                request=request,
                metadata={"reason": fail_reason},
            )
            session.commit()
            raise_uniform_reset_invalid()

        if target_user is None or not target_user.is_active:
            tok_row.revoked_at = now
            tok_row.revoked_reason = "ineligible_account"
            cancel_active_outbox_for_token_ids(
                session,
                token_ids=[tok_row.id],
                reason_code="ineligible_account",
                now=now,
            )
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.confirm_failed",
                outcome="denied",
                organisation_id=tok_row.organisation_id,
                user_id=tok_row.user_id,
                email_for_hmac=target_user.email if target_user is not None else None,
                request=request,
                metadata={"reason": "ineligible_account"},
            )
            session.commit()
            raise_uniform_reset_invalid()

        # Step 4d: Account-contextual password-policy validation (NEVER consumes valid token on failure)
        account_ctx = AccountPasswordContext.from_user(target_user, org)
        try:
            validate_password_policy(raw_new_password, account_context=account_ctx)
        except PasswordPolicyViolationError as pol_exc:
            record_auth_security_event(
                session,
                settings,
                event_type="auth.password_reset.confirm_policy_rejected",
                outcome="failure",
                organisation_id=target_user.organisation_id,
                user_id=target_user.id,
                email_for_hmac=target_user.email,
                request=request,
                metadata={"policy_rule": pol_exc.rule},
            )
            session.commit()
            raise pol_exc.to_domain_error(http_status=422) from None

        assert type(raw_new_password) is str

        # Step 4f: Execute mutations on already-locked rows (`User` -> `UserSession` -> `Token` -> `Outbox`)
        new_pw_hash = hash_password(raw_new_password)
        pw_upd_res = session.execute(
            update(User)
            .where(
                User.id == target_user.id,
                User.organisation_id == target_user.organisation_id,
                User.is_active.is_(True),
            )
            .values(password_hash=new_pw_hash)
            .execution_options(synchronize_session=False)
        )
        if int(pw_upd_res.rowcount or 0) != 1:
            session.rollback()
            raise_uniform_reset_invalid()

        for mfa_ch in locked_mfa_challenges:
            mfa_ch.revoked_at = now
            mfa_ch.revoked_reason = "password_reset"
        for mfa_su in locked_mfa_stepups:
            mfa_su.revoked_at = now
            mfa_su.revoked_reason = "password_reset"
        if locked_mfa_challenges or locked_mfa_stepups:
            session.flush()

        revoked_sessions_count = revoke_user_sessions(
            session,
            user_id=target_user.id,
            organisation_id=target_user.organisation_id,
            reason="password_reset",
            revoked_by_user_id=target_user.id,
            exclude_session_id=None,
        )

        consume_res = session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.id == tok_row.id,
                PasswordResetToken.organisation_id == target_user.organisation_id,
                PasswordResetToken.user_id == target_user.id,
                PasswordResetToken.consumed_at.is_(None),
                PasswordResetToken.revoked_at.is_(None),
                PasswordResetToken.expires_at > now,
            )
            .values(
                consumed_at=now,
                consumed_ip_hmac=ip_corr_hmac,
            )
            .execution_options(synchronize_session=False)
        )
        if int(consume_res.rowcount or 0) != 1:
            session.rollback()
            raise_uniform_reset_invalid()

        sibling_rev_res = session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.organisation_id == target_user.organisation_id,
                PasswordResetToken.user_id == target_user.id,
                PasswordResetToken.id != tok_row.id,
                PasswordResetToken.consumed_at.is_(None),
                PasswordResetToken.revoked_at.is_(None),
            )
            .values(
                revoked_at=now,
                revoked_reason="password_reset_completed",
            )
            .execution_options(synchronize_session=False)
        )
        revoked_other_tokens_count = int(sibling_rev_res.rowcount or 0)

        # Canonical Lock #5: Scrub/cancel all active outbox envelopes for this user (`id ASC FOR UPDATE`)
        cancel_active_outbox_for_user(
            session,
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            reason_code="password_reset_completed",
            now=now,
        )
        record_auth_security_event(
            session,
            settings,
            event_type="auth.password_reset.completed",
            outcome="revoked" if revoked_sessions_count else "success",
            organisation_id=target_user.organisation_id,
            user_id=target_user.id,
            actor_id=target_user.id,
            email_for_hmac=target_user.email,
            request=request,
            metadata={
                "revoked_sessions_count": revoked_sessions_count,
                "revoked_other_tokens_count": revoked_other_tokens_count,
                "reauthentication_required": True,
            },
        )
        session.commit()
        return {
            "status": "password_reset_completed",
            "reauthentication_required": True,
            "revoked_sessions_count": revoked_sessions_count,
            "message": "Password has been reset. All prior sessions have been revoked; please sign in with your new password.",
        }
    except CatDomainError:
        raise
    except SQLAlchemyError:
        session.rollback()
        raise_auth_service_unavailable()
