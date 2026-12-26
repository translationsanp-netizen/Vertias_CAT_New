"""Enterprise login abuse protection service (P0-B WP-2).

Enforces database-backed atomic login rate limiting, progressive bounded restrictions
with account-DoS separation, algorithm-matched dummy `scrypt` timing equalization,
enumeration-resistant uniform failure responses, bounded security-audit integration,
and fail-closed database error handling.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import threading
import time
from typing import Any
import uuid

from fastapi import Request
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS, Settings
from app.db.models import LoginRateLimitBucket, User, UserSession, ensure_utc, utcnow
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.auth import (
    SCRYPT_DKLEN,
    SCRYPT_N,
    SCRYPT_P,
    SCRYPT_R,
    SCRYPT_SALT_BYTES,
    create_user_session,
    ensure_sqlite_immediate_write_tx,
    hash_password,
    needs_scrypt_rehash,
    parse_approved_scrypt_hash,
    verify_password,
)
from app.services.security_audit_service import (
    ClientRequestMetadata,
    extract_client_request_metadata,
    record_auth_security_event,
    resolve_effective_client_ip,
)

RL_ACCOUNT_KEY_DOMAIN = b"veritascat:p0b-wp2:login-rl:account:v1"
RL_IP_KEY_DOMAIN = b"veritascat:p0b-wp2:login-rl:ip:v1"
RL_ACCOUNT_IP_KEY_DOMAIN = b"veritascat:p0b-wp2:login-rl:account-ip:v1"
DUMMY_PW_SALT_DOMAIN = b"veritascat:p0b-wp2:login-dummy-scrypt-salt:v1"
DUMMY_PW_DIGEST_DOMAIN = b"veritascat:p0b-wp2:login-dummy-scrypt-digest:v1"

UNKNOWN_PEER_SENTINEL = b"<unknown-peer>"
MAX_STRIKE_EXPONENT = 16

UNIFORM_LOGIN_FAILURE_MESSAGE = "Invalid email address or password."
UNIFORM_LOGIN_FAILURE_RECOVERY_HINT = "Verify your email and password and try again."
UNIFORM_AUTH_UNAVAILABLE_MESSAGE = "Authentication service is temporarily unavailable."
UNIFORM_AUTH_UNAVAILABLE_RECOVERY_HINT = "Retry sign-in in a moment."

_cleanup_throttle_lock = threading.Lock()
_last_opportunistic_cleanup_mono: float = 0.0


@dataclass(frozen=True)
class LoginBucketKeys:
    account_key: str
    account_ip_key: str
    ip_key: str


@dataclass(frozen=True)
class AuthenticatedLoginResult:
    user: User
    raw_token: str | None = None
    session_row: UserSession | None = None
    mfa_required: bool = False
    mfa_enrollment_required: bool = False
    challenge_token: str | None = None
    challenge_expires_at: datetime | None = None
    challenge_expires_in_seconds: int | None = None
    mfa_suspension_applied: bool = False


def _derive_rl_subkey(settings: Settings, domain_label: bytes) -> bytes:
    """Derive a dedicated 256-bit HMAC subkey strictly separated from session & audit keys."""
    configured = settings.login_rate_limit_hmac_secret.strip()
    root_secret = (configured if configured else settings.session_secret).encode("utf-8")
    return hmac.new(root_secret, domain_label, hashlib.sha256).digest()


def normalize_login_email(raw_email: str) -> str:
    return raw_email.strip().lower()


def compute_login_bucket_keys(
    normalized_email: str,
    canonical_ip: str | None,
    settings: Settings,
) -> LoginBucketKeys:
    """Compute domain-separated 64-hex HMAC-SHA256 keys for `account`, `ip`, and `account_ip`."""
    email_bytes = normalized_email.encode("utf-8")
    ip_bytes = canonical_ip.encode("ascii") if canonical_ip else UNKNOWN_PEER_SENTINEL
    framed_account_ip = f"{len(email_bytes)}:".encode("ascii") + email_bytes + b"|" + ip_bytes

    acct_subkey = _derive_rl_subkey(settings, RL_ACCOUNT_KEY_DOMAIN)
    ip_subkey = _derive_rl_subkey(settings, RL_IP_KEY_DOMAIN)
    acct_ip_subkey = _derive_rl_subkey(settings, RL_ACCOUNT_IP_KEY_DOMAIN)

    return LoginBucketKeys(
        account_key=hmac.new(acct_subkey, email_bytes, hashlib.sha256).hexdigest(),
        account_ip_key=hmac.new(acct_ip_subkey, framed_account_ip, hashlib.sha256).hexdigest(),
        ip_key=hmac.new(ip_subkey, ip_bytes, hashlib.sha256).hexdigest(),
    )


def is_valid_configured_scrypt_hash(stored_hash: str | None) -> bool:
    """Return True iff `stored_hash` satisfies the approved WP-2 `scrypt` work-factor & memory policy."""
    return parse_approved_scrypt_hash(stored_hash) is not None


def build_dummy_password_hash(normalized_email: str, settings: Settings) -> str:
    """Construct a valid dummy `scrypt` hash with identical cost parameters (`N, r, p, dklen`).

    Derives a deterministic 16-byte per-email salt via HMAC-SHA256 and a 32-byte HMAC
    target digest encoded in lowercase hex so `verify_password()` executes the exact
    `bytes.fromhex` + `hashlib.scrypt` + `hmac.compare_digest` code path without
    performing two `scrypt` computations per unknown-account login.
    """
    salt_subkey = _derive_rl_subkey(settings, DUMMY_PW_SALT_DOMAIN)
    digest_subkey = _derive_rl_subkey(settings, DUMMY_PW_DIGEST_DOMAIN)
    salt = hmac.new(
        salt_subkey, normalized_email.encode("utf-8"), hashlib.sha256
    ).digest()[:SCRYPT_SALT_BYTES]
    digest = hmac.new(digest_subkey, salt, hashlib.sha256).digest()[:SCRYPT_DKLEN]
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def raise_uniform_login_failure() -> None:
    """Raise the identical external `401` error used across all non-infrastructure login rejections."""
    raise CatDomainError(
        DiagnosticErrorCode.AUTHORIZATION_DENIED,
        UNIFORM_LOGIN_FAILURE_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=401,
        recovery_hint=UNIFORM_LOGIN_FAILURE_RECOVERY_HINT,
    )


def raise_auth_service_unavailable() -> None:
    """Fail closed (`503`) when the rate-limit / authentication datastore is unavailable."""
    raise CatDomainError(
        DiagnosticErrorCode.INTERNAL_UNEXPECTED,
        UNIFORM_AUTH_UNAVAILABLE_MESSAGE,
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=503,
        retryable=True,
        recovery_hint=UNIFORM_AUTH_UNAVAILABLE_RECOVERY_HINT,
    )


def _compute_bucket_expiry(
    settings: Settings,
    now: datetime,
    restricted_until: datetime | None,
) -> datetime:
    base_exp = now + timedelta(seconds=settings.login_rate_limit_retention_seconds)
    if restricted_until is not None:
        rest_utc = ensure_utc(restricted_until)
        if rest_utc is not None:
            min_rest_exp = rest_utc + timedelta(seconds=60)
            if min_rest_exp > base_exp:
                return min_rest_exp
    return base_exp


def _scope_window_seconds(scope: str, settings: Settings) -> int:
    if scope == "account_ip":
        return settings.login_account_ip_window_seconds
    if scope == "ip":
        return settings.login_ip_window_seconds
    return settings.login_account_window_seconds


def _scope_lockout_bounds(scope: str, settings: Settings) -> tuple[int, int]:
    if scope == "account_ip":
        return (
            settings.login_account_ip_lockout_base_seconds,
            settings.login_account_ip_lockout_max_seconds,
        )
    if scope == "ip":
        return (
            settings.login_ip_lockout_base_seconds,
            settings.login_ip_lockout_max_seconds,
        )
    capped_max = min(
        settings.login_account_lockout_max_seconds,
        MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS,
    )
    capped_base = min(settings.login_account_lockout_base_seconds, capped_max)
    return (capped_base, capped_max)


def _effective_max_attempts(
    scope: str,
    account_bucket: LoginRateLimitBucket,
    settings: Settings,
) -> int:
    if scope == "account_ip":
        if account_bucket.failure_count >= settings.login_account_elevated_threshold:
            return settings.login_account_ip_elevated_max_attempts
        return settings.login_account_ip_max_attempts
    if scope == "ip":
        return settings.login_ip_max_attempts
    return settings.login_account_max_attempts


def _refresh_bucket_state(
    bucket: LoginRateLimitBucket,
    *,
    effective_max: int,
    settings: Settings,
    now: datetime,
) -> None:
    """Apply crash-safe in-flight recovery, restriction expiry, strike decay, and window decay."""
    if bucket.in_flight_count > 0:
        inf_until = ensure_utc(bucket.in_flight_until)
        if inf_until is None or inf_until <= now:
            bucket.in_flight_count = 0
            bucket.in_flight_until = None

    last_fail = ensure_utc(bucket.last_failure_at)
    escalation_cutoff = now - timedelta(seconds=settings.login_escalation_window_seconds)

    rest_until = ensure_utc(bucket.restricted_until)
    if rest_until is not None and rest_until <= now:
        bucket.restricted_until = None
        bucket.blocked_count = 0
        bucket.last_blocked_audit_at = None
        if last_fail is not None and last_fail > escalation_cutoff and bucket.strike_level > 0:
            # Post-restriction probation: permit 1 clean attempt; a subsequent failure escalates strike.
            bucket.failure_count = max(0, effective_max - 1)
            bucket.window_started_at = now
        else:
            bucket.failure_count = 0
            bucket.strike_level = 0
            bucket.window_started_at = now
        return

    if rest_until is None:
        if last_fail is not None and last_fail <= escalation_cutoff:
            bucket.strike_level = 0
            bucket.failure_count = 0
            bucket.window_started_at = now
            return

        win_start = ensure_utc(bucket.window_started_at) or now
        window_secs = _scope_window_seconds(bucket.scope, settings)
        if (now - win_start).total_seconds() >= window_secs:
            if bucket.strike_level > 0 and last_fail is not None and last_fail > escalation_cutoff:
                bucket.failure_count = max(0, effective_max - 1)
            else:
                bucket.failure_count = 0
            bucket.window_started_at = now


def _lock_and_load_buckets(
    session: Session,
    keys: LoginBucketKeys,
    settings: Settings,
    now: datetime,
) -> dict[str, LoginRateLimitBucket]:
    """Atomically materialize and lock `(account, account_ip, ip)` rows in canonical order."""
    ordered_targets: list[tuple[str, str]] = sorted(
        [
            ("account", keys.account_key),
            ("account_ip", keys.account_ip_key),
            ("ip", keys.ip_key),
        ]
    )
    dialect = session.get_bind().dialect.name
    initial_exp = _compute_bucket_expiry(settings, now, None)

    seed_rows = [
        {
            "id": str(uuid.uuid4()),
            "scope": scope,
            "bucket_key": bkey,
            "failure_count": 0,
            "in_flight_count": 0,
            "strike_level": 0,
            "blocked_count": 0,
            "window_started_at": now,
            "in_flight_until": None,
            "last_failure_at": None,
            "restricted_until": None,
            "last_blocked_audit_at": None,
            "expires_at": initial_exp,
            "created_at": now,
            "updated_at": now,
        }
        for scope, bkey in ordered_targets
    ]

    where_clause = or_(
        *[
            and_(
                LoginRateLimitBucket.scope == scope,
                LoginRateLimitBucket.bucket_key == bkey,
            )
            for scope, bkey in ordered_targets
        ]
    )

    with session.no_autoflush:
        if dialect == "sqlite":
            ensure_sqlite_immediate_write_tx(session)
            stmt_ins = sqlite_insert(LoginRateLimitBucket).values(seed_rows)
            stmt_ins = stmt_ins.on_conflict_do_nothing(index_elements=["scope", "bucket_key"])
            session.execute(stmt_ins)
            rows = list(
                session.scalars(
                    select(LoginRateLimitBucket)
                    .where(where_clause)
                    .order_by(
                        LoginRateLimitBucket.scope.asc(),
                        LoginRateLimitBucket.bucket_key.asc(),
                    )
                    .execution_options(populate_existing=True)
                ).all()
            )
        elif dialect == "postgresql":
            rows = []
            for _ in range(3):
                stmt_pg = pg_insert(LoginRateLimitBucket).values(seed_rows)
                stmt_pg = stmt_pg.on_conflict_do_nothing(index_elements=["scope", "bucket_key"])
                session.execute(stmt_pg)
                rows = list(
                    session.scalars(
                        select(LoginRateLimitBucket)
                        .where(where_clause)
                        .order_by(
                            LoginRateLimitBucket.scope.asc(),
                            LoginRateLimitBucket.bucket_key.asc(),
                        )
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    ).all()
                )
                if len(rows) == 3:
                    break
        else:
            # Fallback for other SQL dialects
            existing = {
                (r.scope, r.bucket_key): r
                for r in session.scalars(select(LoginRateLimitBucket).where(where_clause)).all()
            }
            for item in seed_rows:
                pair = (str(item["scope"]), str(item["bucket_key"]))
                if pair not in existing:
                    obj = LoginRateLimitBucket(**item)
                    session.add(obj)
            session.flush()
            rows = list(
                session.scalars(
                    select(LoginRateLimitBucket)
                    .where(where_clause)
                    .order_by(
                        LoginRateLimitBucket.scope.asc(),
                        LoginRateLimitBucket.bucket_key.asc(),
                    )
                    .execution_options(populate_existing=True)
                ).all()
            )

    if len(rows) != 3:
        raise RuntimeError(
            f"Expected 3 login rate-limit buckets after atomic upsert, loaded {len(rows)}."
        )
    return {r.scope: r for r in rows}


def _refresh_all_three_buckets(
    buckets: dict[str, LoginRateLimitBucket],
    settings: Settings,
    now: datetime,
) -> None:
    acct = buckets["account"]
    _refresh_bucket_state(
        acct,
        effective_max=settings.login_account_max_attempts,
        settings=settings,
        now=now,
    )
    _refresh_bucket_state(
        buckets["ip"],
        effective_max=settings.login_ip_max_attempts,
        settings=settings,
        now=now,
    )
    _refresh_bucket_state(
        buckets["account_ip"],
        effective_max=_effective_max_attempts("account_ip", acct, settings),
        settings=settings,
        now=now,
    )


def _record_failure_on_buckets(
    buckets: dict[str, LoginRateLimitBucket],
    settings: Settings,
    now: datetime,
) -> tuple[list[str], int, int]:
    """Increment failure counters across `account`, `ip`, `account_ip` and return newly triggered lockouts."""
    newly_triggered: list[str] = []
    max_strike = 0
    max_lockout_secs = 0

    # Update `account` first so elevated threshold immediately tightens `account_ip`
    for scope in ("account", "ip", "account_ip"):
        b = buckets[scope]
        rest_until = ensure_utc(b.restricted_until)
        if rest_until is not None and rest_until > now:
            # Already restricted: count blocked hit without extending `restricted_until`
            b.blocked_count += 1
            b.updated_at = now
            b.expires_at = _compute_bucket_expiry(settings, now, b.restricted_until)
            continue

        b.failure_count += 1
        b.last_failure_at = now
        eff_max = _effective_max_attempts(scope, buckets["account"], settings)
        if b.failure_count >= eff_max:
            b.strike_level = min(b.strike_level + 1, MAX_STRIKE_EXPONENT + 1)
            base_s, max_s = _scope_lockout_bounds(scope, settings)
            exponent = max(0, min(b.strike_level - 1, MAX_STRIKE_EXPONENT))
            duration_s = min(base_s * (1 << exponent), max_s)
            b.restricted_until = now + timedelta(seconds=duration_s)
            b.last_blocked_audit_at = None
            newly_triggered.append(scope)
            max_strike = max(max_strike, b.strike_level)
            max_lockout_secs = max(max_lockout_secs, duration_s)

        b.updated_at = now
        b.expires_at = _compute_bucket_expiry(settings, now, b.restricted_until)

    return newly_triggered, max_strike, max_lockout_secs


def _should_emit_rate_limited_audit(
    restricting_buckets: list[LoginRateLimitBucket],
    settings: Settings,
    now: datetime,
) -> tuple[bool, int]:
    """Throttle `auth.login.rate_limited` audit rows per restricting bucket to prevent write amplification."""
    emit = False
    total_blocked = 0
    interval = settings.login_blocked_audit_interval_seconds
    for b in restricting_buckets:
        total_blocked = max(total_blocked, b.blocked_count)
        last_aud = ensure_utc(b.last_blocked_audit_at)
        if last_aud is None or (now - last_aud).total_seconds() >= interval:
            emit = True
    if emit:
        for b in restricting_buckets:
            b.last_blocked_audit_at = now
    return emit, total_blocked


def purge_expired_login_rate_limit_buckets(
    session: Session,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> int:
    """Bounded O(log N) batch deletion of expired `login_rate_limit_buckets` rows."""
    effective_now = ensure_utc(now) or utcnow()
    dialect = session.get_bind().dialect.name
    id_query = (
        select(LoginRateLimitBucket.id)
        .where(LoginRateLimitBucket.expires_at <= effective_now)
        .order_by(LoginRateLimitBucket.expires_at.asc())
        .limit(settings.login_rate_limit_cleanup_batch_size)
    )
    if dialect == "postgresql":
        id_query = id_query.with_for_update(skip_locked=True)

    with session.no_autoflush:
        stale_ids = list(session.scalars(id_query).all())
        if not stale_ids:
            return 0
        res = session.execute(
            delete(LoginRateLimitBucket)
            .where(LoginRateLimitBucket.id.in_(stale_ids))
            .execution_options(synchronize_session=False)
        )
        return int(res.rowcount or 0)


def _maybe_opportunistic_cleanup(
    session: Session,
    settings: Settings,
    now: datetime,
) -> None:
    global _last_opportunistic_cleanup_mono
    mono_now = time.monotonic()
    with _cleanup_throttle_lock:
        if mono_now - _last_opportunistic_cleanup_mono < settings.login_rate_limit_cleanup_interval_seconds:
            return
        _last_opportunistic_cleanup_mono = mono_now

    try:
        with session.begin_nested():
            purge_expired_login_rate_limit_buckets(session, settings, now=now)
    except SQLAlchemyError:
        # Never allow opportunistic retention cleanup contention to disrupt login processing.
        pass


def _safe_record_denied_audit_event(
    session: Session,
    settings: Settings,
    **kwargs: Any,
) -> None:
    """Record a denied/failed login security event inside a savepoint.

    If audit-row construction or insertion fails, only the savepoint rolls back so
    rate-limit counter increments and `restricted_until` lockouts still commit and
    authentication still fails closed (`401`).
    """
    try:
        with session.begin_nested():
            record_auth_security_event(session, settings, **kwargs)
    except Exception:
        pass


def _best_effort_infrastructure_error_audit(
    session: Session,
    settings: Settings,
    req_meta: ClientRequestMetadata,
    normalized_email: str,
    phase: str,
) -> None:
    """Best-effort security audit record when the primary rate-limit DB operation fails."""
    try:
        session.rollback()
        record_auth_security_event(
            session,
            settings,
            event_type="auth.login.infrastructure_error",
            outcome="failure",
            organisation_id=None,
            email_for_hmac=normalized_email,
            client_meta=req_meta,
            metadata={"phase": phase},
        )
        session.commit()
    except Exception:
        try:
            session.rollback()
        except Exception:
            pass


def authenticate_with_login_abuse_protection(
    session: Session,
    settings: Settings,
    *,
    raw_email: str,
    raw_password: str,
    request: Request | None,
    now_override: datetime | None = None,
) -> AuthenticatedLoginResult:
    """Execute hardened `POST /api/v1/auth/login` with atomic rate limiting & timing equalization.

    Guarantees:
    1. Multi-worker atomic `account`, `ip`, and `account_ip` rate limiting & progressive lockouts.
    2. Safe source-scoped (`ip` / `account_ip`) Phase 1 fast rejection (`0` `scrypt` calls) for
       already-restricted or burst-overflowed caller traffic while preserving `scrypt` timing
       equalization on `account`-only cross-IP restrictions so third-party clean observers cannot
       infer account existence or restriction status (`WP2-F01`).
    3. Three-phase execution releasing all DB locks before `~20 ms` `scrypt` password verification
       while reserving in-flight slots so concurrent bursts cannot bypass attempt thresholds.
    4. Policy-bounded `scrypt` verification (`WP2-F02`) with identical external `401` response across
       unknown email, wrong password, deactivated account, ineligible/out-of-policy hash, and
       restricted account states, plus transparent canonical rehash on valid login when needed.
    5. Fail-closed `503` behavior if database operations fail (never bypassing rate limits).
    """
    normalized_email = normalize_login_email(raw_email)
    canonical_ip = resolve_effective_client_ip(request, settings)
    keys = compute_login_bucket_keys(normalized_email, canonical_ip, settings)
    req_meta = extract_client_request_metadata(request, settings)

    # ── Phase 1: Atomic Pre-Check & In-Flight Reservation (< 1 ms, commits before scrypt) ──
    admitted = False
    reserved_scopes: tuple[str, ...] = ()
    candidate_user_id: str | None = None
    candidate_pw_hash: str | None = None

    try:
        phase1_now = ensure_utc(now_override) or utcnow()
        buckets = _lock_and_load_buckets(session, keys, settings, phase1_now)
        _refresh_all_three_buckets(buckets, settings, phase1_now)

        # WP2-F01: Distinguish caller-scoped (`ip`, `account_ip`) restrictions from cross-IP
        # `account`-only restrictions.
        # - `ip` depends solely on the caller's IP address.
        # - `account_ip` depends solely on the caller's own prior `(email, ip)` attempts, which
        #   transition identically for unknown emails, active users, and deactivated users.
        # Therefore fast-rejecting `ip` / `account_ip` restrictions in Phase 1 leaks zero bits
        # about account existence, status, or password validity while eliminating `scrypt` CPU
        # work during sustained blocked floods.
        source_restricted = [
            buckets[scope]
            for scope in ("ip", "account_ip")
            if buckets[scope].restricted_until is not None
            and ensure_utc(buckets[scope].restricted_until) > phase1_now
        ]
        source_in_flight_overflow = [
            buckets[scope]
            for scope in ("ip", "account_ip")
            if buckets[scope] not in source_restricted
            and (
                buckets[scope].failure_count + buckets[scope].in_flight_count
                >= _effective_max_attempts(scope, buckets["account"], settings)
            )
        ]

        account_bucket = buckets["account"]
        account_currently_restricted = (
            account_bucket.restricted_until is not None
            and ensure_utc(account_bucket.restricted_until) > phase1_now
        )
        account_in_flight_overflow = (
            not account_currently_restricted
            and (
                account_bucket.failure_count + account_bucket.in_flight_count
                >= _effective_max_attempts("account", account_bucket, settings)
            )
        )

        # 1A. Caller-scoped (`ip` / `account_ip`) active restriction or burst overflow (`WP2-F01`, `WP2-F05`):
        # Evaluate and reject BEFORE any `User` table lookup so existing, deactivated, and
        # nonexistent accounts follow the exact same SQL path (`0` `users` queries, `0` `scrypt` calls).
        if source_restricted or source_in_flight_overflow:
            if source_restricted:
                all_active_restricted = (
                    [account_bucket, *source_restricted]
                    if account_currently_restricted
                    else list(source_restricted)
                )
                for b in all_active_restricted:
                    b.blocked_count += 1
                    b.updated_at = phase1_now
                    b.expires_at = _compute_bucket_expiry(
                        settings, phase1_now, b.restricted_until
                    )
                audit_targets = all_active_restricted
                restricted_scope_names = [b.scope for b in all_active_restricted]
            else:
                for b in source_in_flight_overflow:
                    b.blocked_count += 1
                    b.updated_at = phase1_now
                    b.expires_at = _compute_bucket_expiry(
                        settings, phase1_now, b.restricted_until
                    )
                audit_targets = source_in_flight_overflow
                restricted_scope_names = ["concurrent_burst"]

            should_emit, total_blocked = _should_emit_rate_limited_audit(
                audit_targets, settings, phase1_now
            )
            if should_emit:
                _safe_record_denied_audit_event(
                    session,
                    settings,
                    event_type="auth.login.rate_limited",
                    outcome="denied",
                    organisation_id=None,
                    user_id=None,
                    email_for_hmac=normalized_email,
                    client_meta=req_meta,
                    metadata={
                        "restricted_scopes": restricted_scope_names,
                        "total_blocked_in_restriction": total_blocked,
                        "fast_rejected": True,
                    },
                )

            _maybe_opportunistic_cleanup(session, settings, phase1_now)
            session.commit()
            raise_uniform_login_failure()

        # 1B / 1C. Caller's `ip` and `account_ip` are clean -> safe to load `User` candidate
        # before releasing locks for Phase 2 `scrypt`.
        with session.no_autoflush:
            user_row = session.scalar(
                select(User).where(func.lower(User.email) == normalized_email)
            )
            if user_row is not None:
                candidate_user_id = user_row.id
                candidate_pw_hash = user_row.password_hash

        # - If `account` is also unrestricted: admit across all 3 scopes (`admitted = True`).
        # - If `account` alone is restricted / overflowed: keep `admitted = False` so even valid
        #   credentials cannot bypass the restriction, reserve `in_flight` on `("ip", "account_ip")`
        #   to bound concurrent probes from this IP, and still execute Phase 2 `scrypt` so a clean
        #   third-party observer IP cannot detect `account`-wide restriction via response timing.
        if not account_currently_restricted and not account_in_flight_overflow:
            admitted = True
            reserved_scopes = ("account", "ip", "account_ip")
        else:
            admitted = False
            reserved_scopes = ("ip", "account_ip")

        inf_until = phase1_now + timedelta(seconds=settings.login_in_flight_ttl_seconds)
        for scope in reserved_scopes:
            b = buckets[scope]
            b.in_flight_count += 1
            b.in_flight_until = inf_until
            b.updated_at = phase1_now
            b.expires_at = _compute_bucket_expiry(settings, phase1_now, b.restricted_until)

        session.commit()
    except CatDomainError:
        raise
    except Exception:
        _best_effort_infrastructure_error_audit(
            session, settings, req_meta, normalized_email, phase="precheck"
        )
        raise_auth_service_unavailable()

    # ── Phase 2: Timing-Equalized `scrypt` Verification (zero DB locks held) ──
    has_usable_hash = is_valid_configured_scrypt_hash(candidate_pw_hash)
    target_scrypt_hash = (
        str(candidate_pw_hash)
        if (candidate_user_id is not None and has_usable_hash)
        else build_dummy_password_hash(normalized_email, settings)
    )
    scrypt_ok = verify_password(raw_password, target_scrypt_hash)
    password_matched = bool(
        scrypt_ok and candidate_user_id is not None and has_usable_hash
    )

    # ── Phase 3: Atomic Post-Verify Settlement, Audit & Session Issuance ──
    try:
        phase3_now = ensure_utc(now_override) or utcnow()
        buckets = _lock_and_load_buckets(session, keys, settings, phase3_now)

        for scope in reserved_scopes:
            b = buckets[scope]
            if b.in_flight_count > 0:
                b.in_flight_count -= 1
                if b.in_flight_count == 0:
                    b.in_flight_until = None

        _refresh_all_three_buckets(buckets, settings, phase3_now)

        live_user: User | None = None
        if candidate_user_id is not None:
            with session.no_autoflush:
                user_stmt = (
                    select(User)
                    .where(User.id == candidate_user_id)
                    .execution_options(populate_existing=True)
                )
                if session.get_bind().dialect.name == "postgresql":
                    if password_matched or needs_scrypt_rehash(candidate_pw_hash):
                        user_stmt = user_stmt.with_for_update()
                    else:
                        user_stmt = user_stmt.with_for_update(read=True)
                live_user = session.scalar(user_stmt)

        # Re-verify hash equivalence if user rotated password concurrently during Phase 2
        if live_user is None or not is_valid_configured_scrypt_hash(live_user.password_hash):
            password_matched = False
        elif live_user.password_hash != candidate_pw_hash:
            password_matched = False

        subject_user_id = live_user.id if live_user is not None else None
        subject_org_id = live_user.organisation_id if live_user is not None else None
        user_is_active = bool(live_user is not None and live_user.is_active)

        if live_user is None:
            failure_reason = "unknown_account"
        elif not is_valid_configured_scrypt_hash(live_user.password_hash):
            failure_reason = "ineligible_account"
        elif not user_is_active:
            failure_reason = "inactive_account"
        elif not password_matched:
            failure_reason = "invalid_password"
        else:
            failure_reason = "none"

        credentials_valid_and_active = bool(
            live_user is not None and password_matched and user_is_active
        )

        active_restricted_buckets = [
            buckets[scope]
            for scope in ("account", "ip", "account_ip")
            if buckets[scope].restricted_until is not None
            and ensure_utc(buckets[scope].restricted_until) > phase3_now
        ]
        source_active_restricted = [
            buckets[scope]
            for scope in ("ip", "account_ip")
            if buckets[scope].restricted_until is not None
            and ensure_utc(buckets[scope].restricted_until) > phase3_now
        ]

        # 3A. Blocked by active restriction OR concurrent `account` burst reservation denial
        if active_restricted_buckets or not admitted:
            newly_triggered: list[str] = []
            max_strike = 0
            max_lock_s = 0

            if source_active_restricted:
                # Concurrent sibling request restricted `ip` or `account_ip` during Phase 2:
                # increment `blocked_count` only on restricting bucket(s) without escalating `account`.
                for b in active_restricted_buckets:
                    b.blocked_count += 1
                    b.updated_at = phase3_now
                    b.expires_at = _compute_bucket_expiry(
                        settings, phase3_now, b.restricted_until
                    )
            elif not credentials_valid_and_active:
                # `account`-only restriction or `account` burst overflow from a clean IP with
                # invalid credentials: `_record_failure_on_buckets` increments `blocked_count`
                # on already-restricted `account` (without re-extending `account.restricted_until`)
                # AND increments `ip` / `account_ip` so repeated probes from this IP trigger
                # `account_ip` restriction after `login_account_ip_elevated_max_attempts` (`2`)
                # and fast-reject with `0` `scrypt` calls thereafter.
                newly_triggered, max_strike, max_lock_s = _record_failure_on_buckets(
                    buckets, settings, phase3_now
                )
            elif active_restricted_buckets:
                # Valid credentials arriving during active `account` restriction: deny (`401`)
                # without poisoning the legitimate caller's clean `ip` / `account_ip` counters.
                for b in active_restricted_buckets:
                    b.blocked_count += 1
                    b.updated_at = phase3_now
                    b.expires_at = _compute_bucket_expiry(
                        settings, phase3_now, b.restricted_until
                    )

            if newly_triggered:
                _safe_record_denied_audit_event(
                    session,
                    settings,
                    event_type="auth.login.lockout_triggered",
                    outcome="denied",
                    organisation_id=subject_org_id,
                    user_id=subject_user_id,
                    email_for_hmac=normalized_email,
                    client_meta=req_meta,
                    metadata={
                        "triggered_scopes": newly_triggered,
                        "max_strike_level": max_strike,
                        "max_restriction_seconds": max_lock_s,
                        "auth_failure_reason": failure_reason,
                    },
                )
            else:
                audit_targets = (
                    active_restricted_buckets
                    if active_restricted_buckets
                    else [buckets["account_ip"], buckets["ip"], buckets["account"]]
                )
                if not active_restricted_buckets:
                    for b in audit_targets:
                        b.blocked_count += 1
                        b.updated_at = phase3_now
                should_emit, total_blocked = _should_emit_rate_limited_audit(
                    audit_targets, settings, phase3_now
                )
                if should_emit:
                    restricted_scope_names = (
                        [b.scope for b in active_restricted_buckets]
                        if active_restricted_buckets
                        else ["concurrent_burst"]
                    )
                    _safe_record_denied_audit_event(
                        session,
                        settings,
                        event_type="auth.login.rate_limited",
                        outcome="denied",
                        organisation_id=subject_org_id,
                        user_id=subject_user_id,
                        email_for_hmac=normalized_email,
                        client_meta=req_meta,
                        metadata={
                            "restricted_scopes": restricted_scope_names,
                            "total_blocked_in_restriction": total_blocked,
                        },
                    )

            _maybe_opportunistic_cleanup(session, settings, phase3_now)
            session.commit()
            raise_uniform_login_failure()

        # 3B. Admitted, unrestricted, but authentication failed (unknown, wrong pw, inactive, ineligible)
        if not credentials_valid_and_active:
            newly_triggered, max_strike, max_lock_s = _record_failure_on_buckets(
                buckets, settings, phase3_now
            )
            acct_ip_failures = buckets["account_ip"].failure_count

            # Preserve inactive-account audit distinction alongside lockout transition when applicable
            if live_user is not None and not user_is_active:
                _safe_record_denied_audit_event(
                    session,
                    settings,
                    event_type="auth.login.failed_inactive_account",
                    outcome="denied",
                    organisation_id=subject_org_id,
                    user_id=subject_user_id,
                    email_for_hmac=normalized_email,
                    client_meta=req_meta,
                    metadata={
                        "reason": "inactive_account",
                        "credential_verified": bool(password_matched),
                        "account_ip_failures": acct_ip_failures,
                    },
                )
                if newly_triggered:
                    _safe_record_denied_audit_event(
                        session,
                        settings,
                        event_type="auth.login.lockout_triggered",
                        outcome="denied",
                        organisation_id=subject_org_id,
                        user_id=subject_user_id,
                        email_for_hmac=normalized_email,
                        client_meta=req_meta,
                        metadata={
                            "triggered_scopes": newly_triggered,
                            "max_strike_level": max_strike,
                            "max_restriction_seconds": max_lock_s,
                            "auth_failure_reason": "inactive_account",
                        },
                    )
            else:
                _safe_record_denied_audit_event(
                    session,
                    settings,
                    event_type="auth.login.failed_invalid_credentials",
                    outcome="failure",
                    organisation_id=subject_org_id,
                    user_id=subject_user_id,
                    email_for_hmac=normalized_email,
                    client_meta=req_meta,
                    metadata={
                        "reason": failure_reason,
                        "account_ip_failures": acct_ip_failures,
                    },
                )
                if newly_triggered:
                    _safe_record_denied_audit_event(
                        session,
                        settings,
                        event_type="auth.login.lockout_triggered",
                        outcome="denied",
                        organisation_id=subject_org_id,
                        user_id=subject_user_id,
                        email_for_hmac=normalized_email,
                        client_meta=req_meta,
                        metadata={
                            "triggered_scopes": newly_triggered,
                            "max_strike_level": max_strike,
                            "max_restriction_seconds": max_lock_s,
                            "auth_failure_reason": failure_reason,
                        },
                    )

            _maybe_opportunistic_cleanup(session, settings, phase3_now)
            session.commit()
            raise_uniform_login_failure()

        # 3C. Valid, active, unrestricted login -> reset `account_ip` ONLY (preserve `ip` & `account`)
        assert live_user is not None
        acct_ip_bucket = buckets["account_ip"]
        prior_failures = acct_ip_bucket.failure_count
        prior_strikes = acct_ip_bucket.strike_level

        acct_ip_bucket.failure_count = 0
        acct_ip_bucket.strike_level = 0
        acct_ip_bucket.blocked_count = 0
        acct_ip_bucket.restricted_until = None
        acct_ip_bucket.last_failure_at = None
        acct_ip_bucket.last_blocked_audit_at = None
        acct_ip_bucket.window_started_at = phase3_now
        acct_ip_bucket.updated_at = phase3_now
        acct_ip_bucket.expires_at = _compute_bucket_expiry(settings, phase3_now, None)

        for scope in ("account", "ip"):
            b_other = buckets[scope]
            b_other.updated_at = phase3_now
            b_other.expires_at = _compute_bucket_expiry(
                settings, phase3_now, b_other.restricted_until
            )

        rehashed_to_canonical = False
        if needs_scrypt_rehash(live_user.password_hash):
            live_user.password_hash = hash_password(raw_password)
            rehashed_to_canonical = True

        # Phase 24 — tenant-mandated SSO. Checked *after* credentials verified (so a uniform 401 still hides
        # account existence from a wrong password) and *before* the MFA gate or any session (so a refusal can
        # never leave a usable session behind). The decision and its lockout safeguards live in
        # `app.identity.federation.sso_required_for_user`.
        from app.security.auth import enforce_sso_only_login

        try:
            enforce_sso_only_login(
                session, settings, user=live_user, client_meta=req_meta
            )
        except CatDomainError:
            _maybe_opportunistic_cleanup(session, settings, phase3_now)
            session.commit()
            raise

        # WP-4 Pre-Session MFA Gate: if the user has MFA enabled OR their organisation policy
        # requires MFA for their role, issue a short-lived digest-only challenge (`L3`) and
        # NEVER create a usable `UserSession` (`L7`) before MFA completion.
        from app.services.mfa_service import evaluate_login_mfa_gate_in_tx

        mfa_challenge = evaluate_login_mfa_gate_in_tx(
            session,
            settings,
            user=live_user,
            req_meta=req_meta,
            canonical_ip=canonical_ip,
            now=phase3_now,
        )
        if mfa_challenge is not None:
            _maybe_opportunistic_cleanup(session, settings, phase3_now)
            session.commit()
            return AuthenticatedLoginResult(
                user=live_user,
                raw_token=None,
                session_row=None,
                mfa_required=True,
                mfa_enrollment_required=(mfa_challenge.challenge_purpose == "mfa_enroll"),
                challenge_token=mfa_challenge.raw_token,
                challenge_expires_at=mfa_challenge.expires_at,
                challenge_expires_in_seconds=mfa_challenge.expires_in_seconds,
            )

        raw_token, sess_row = create_user_session(
            session,
            live_user,
            settings,
            ip_masked=req_meta.ip_masked,
            user_agent_summary=req_meta.user_agent_summary,
        )
        suspension_used = settings.staging_admin_mfa_suspension_active(
            user_id=live_user.id,
            organisation_id=live_user.organisation_id,
            role=live_user.role,
            now=phase3_now,
        )
        success_meta: dict[str, Any] = {"role": live_user.role}
        if suspension_used:
            success_meta.update(
                {"mfa_suspension_applied": True, "mfa_verified": False}
            )
            record_auth_security_event(
                session,
                settings,
                event_type="auth.mfa.staging_suspension_session",
                outcome="success",
                organisation_id=live_user.organisation_id,
                user_id=live_user.id,
                actor_id=live_user.id,
                session_id=sess_row.id,
                email_for_hmac=live_user.email,
                client_meta=req_meta,
                metadata={
                    "assurance": "mfa_not_verified",
                    "suspension_expires_at": settings.staging_admin_mfa_suspension_expires_at.isoformat(),
                },
            )
        if prior_failures > 0 or prior_strikes > 0:
            success_meta["recovered_prior_failures"] = prior_failures
            success_meta["recovered_prior_strikes"] = prior_strikes
        if rehashed_to_canonical:
            success_meta["password_hash_rehashed"] = True

        record_auth_security_event(
            session,
            settings,
            event_type="auth.login.succeeded",
            outcome="success",
            organisation_id=live_user.organisation_id,
            user_id=live_user.id,
            actor_id=live_user.id,
            session_id=sess_row.id,
            email_for_hmac=live_user.email,
            client_meta=req_meta,
            metadata=success_meta,
        )

        _maybe_opportunistic_cleanup(session, settings, phase3_now)
        session.commit()
        return AuthenticatedLoginResult(
            user=live_user,
            raw_token=raw_token,
            session_row=sess_row,
            mfa_suspension_applied=suspension_used,
        )
    except CatDomainError:
        raise
    except Exception:
        _best_effort_infrastructure_error_audit(
            session, settings, req_meta, normalized_email, phase="settlement"
        )
        raise_auth_service_unavailable()
