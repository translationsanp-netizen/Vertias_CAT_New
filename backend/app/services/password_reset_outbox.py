"""Durable asynchronous password-reset delivery outbox & worker (P0-B WP-3 / WP3-F01).

Security & Reliability Invariants:
1. Decouples outbound email/SMTP transport from `POST /api/v1/auth/password-reset/request`
   so the HTTP request performs only bounded database work and never waits on network I/O.
2. Preserves `password_reset_tokens` as strictly `token_hmac` digest-only; never uses the
   general-purpose `processing_jobs` table for security tokens.
3. Encrypts temporary recoverable delivery material (`raw_token`, `recipient_email`,
   `recipient_display_name`) at rest using `AES-256-GCM` (`cryptography` `AESGCM`) with
   per-row 96-bit CSPRNG nonces and Authenticated Associated Data (`AAD`) binding each
   ciphertext to `(outbox_id, token_id, organisation_id, user_id)`.
4. Cryptographically scrubs `envelope_nonce = NULL` and `envelope_ciphertext = NULL` the
   moment an outbox item reaches ANY terminal state (`sent`, `failed`, `cancelled`,
   `expired`), enforced at the SQL schema layer by `ck_pw_reset_outbox_envelope_lifecycle`.
5. Obeys the canonical WP-3 PostgreSQL lock order (`User FOR UPDATE` ->
   `PasswordResetToken FOR UPDATE` -> `PasswordResetDeliveryOutbox FOR UPDATE`) in both
   claim and finalization transactions, holding ZERO database locks across SMTP network I/O.
6. Prevents undelivered usable tokens: terminal transport failures atomically revoke the
   bound `PasswordResetToken` (`revoked_reason = 'delivery_failed'`) and record
   `auth.password_reset.delivery_failed` in `auth_security_events`.
7. Safe under duplicate/multi-worker execution and process restarts via bounded `processing`
   leases (`lease_owner`, `lease_expires_at`). Because external SMTP cannot participate in a
   two-phase commit (`2PC`) with PostgreSQL, delivery is at-least-once across hard worker
   crashes (`SIGKILL` / power loss) that occur after Phase B transmits over SMTP and before
   Phase C commits `status = 'sent'`: once `lease_expires_at` elapses, a recovery worker may
   re-transmit the same reset link (until `sent` commits or `expires_at` elapses), while the
   underlying `PasswordResetToken` remains strictly single-use (`consumed_at IS NULL`).
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import json
import logging
import re
import secrets
import sys
import threading
from typing import TYPE_CHECKING, Any
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, undefer

from app.config import Settings, get_settings
from app.db.models import (
    PasswordResetDeliveryOutbox,
    PasswordResetToken,
    User,
    ensure_utc,
    utcnow,
)
from app.security.auth import ensure_sqlite_immediate_write_tx
from app.services.password_reset_delivery import (
    PasswordResetDeliveryAdapter,
    PasswordResetDeliveryError,
    PasswordResetDeliveryRequest,
    build_password_reset_url,
    create_password_reset_delivery_adapter,
)
from app.services.security_audit_service import record_auth_security_event

if TYPE_CHECKING:
    from app.services.password_reset_service import PasswordResetMaintenanceCleanupResult

logger = logging.getLogger(__name__)

_OUTBOX_SQLSTATE_RE = re.compile(r"^[0-9A-Z]{5}$")


def _extract_sanitized_sql_error_meta(
    exc: BaseException,
) -> tuple[str, str | None, str | None, bool]:
    """Return `(error_class, orig_error_class, sqlstate, is_deadlock)` with zero secret/param exposure."""
    err_cls = type(exc).__name__
    orig = getattr(exc, "orig", None)
    orig_cls = type(orig).__name__ if orig is not None else None
    sqlstate: str | None = None
    for obj in (orig, exc):
        if obj is None:
            continue
        for attr in ("sqlstate", "pgcode"):
            val = getattr(obj, attr, None)
            if isinstance(val, str):
                cleaned = val.strip().upper()
                if _OUTBOX_SQLSTATE_RE.fullmatch(cleaned):
                    sqlstate = cleaned
                    break
        if sqlstate is not None:
            break
    is_deadlock = (sqlstate == "40P01") or (orig_cls == "DeadlockDetected")
    return err_cls, orig_cls, sqlstate, is_deadlock

PW_RESET_OUTBOX_AES256GCM_KEY_DOMAIN = (
    b"veritascat:p0b-wp3:password-reset:outbox-aes256gcm-key:v1"
)
PW_RESET_TOKEN_HMAC_DOMAIN = b"veritascat:p0b-wp3:password-reset:token-hmac:v1"
AESGCM_NONCE_BYTES = 12


class OutboxEnvelopeIntegrityError(RuntimeError):
    """Raised when an outbox AEAD envelope fails authentication or structural validation."""


@dataclass(frozen=True)
class OutboxDecryptedPayload:
    raw_token: str
    recipient_email: str
    recipient_display_name: str


@dataclass(frozen=True)
class _ClaimedOutboxWorkItem:
    outbox_id: str
    token_id: str
    organisation_id: str
    user_id: str
    attempt_count: int
    max_attempts: int
    delivery_request: PasswordResetDeliveryRequest


@dataclass(frozen=True)
class OutboxBatchSummary:
    claimed: int = 0
    sent: int = 0
    retried: int = 0
    failed: int = 0
    cancelled: int = 0
    expired: int = 0
    db_errors: int = 0
    deadlock_errors: int = 0

    @property
    def ok(self) -> bool:
        return self.db_errors == 0


def derive_outbox_aead_key(settings: Settings) -> bytes:
    """Derive a dedicated 256-bit AES-GCM key isolated from all HMAC subkeys."""
    outbox_secret = settings.password_reset_outbox_secret.strip()
    hmac_secret = settings.password_reset_hmac_secret.strip()
    root_secret = (
        outbox_secret
        if outbox_secret
        else (hmac_secret if hmac_secret else settings.session_secret)
    ).encode("utf-8")
    return hmac.new(root_secret, PW_RESET_OUTBOX_AES256GCM_KEY_DOMAIN, hashlib.sha256).digest()


def _compute_token_hmac(raw_token: str, settings: Settings) -> str:
    configured = settings.password_reset_hmac_secret.strip()
    root_secret = (configured if configured else settings.session_secret).encode("utf-8")
    subkey = hmac.new(root_secret, PW_RESET_TOKEN_HMAC_DOMAIN, hashlib.sha256).digest()
    return hmac.new(subkey, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


def build_outbox_aad(
    *,
    outbox_id: str,
    token_id: str,
    organisation_id: str,
    user_id: str,
) -> bytes:
    """Build injective length-framed AAD binding ciphertext to its exact outbox/token/user row."""
    parts = (outbox_id, token_id, organisation_id, user_id)
    framed = "|".join(f"{len(p)}:{p}" for p in parts)
    return f"veritascat:p0b-wp3:outbox-aad:v1|{framed}".encode("utf-8")


def encrypt_outbox_envelope(
    settings: Settings,
    *,
    outbox_id: str,
    token_id: str,
    organisation_id: str,
    user_id: str,
    raw_token: str,
    recipient_email: str,
    recipient_display_name: str,
) -> tuple[bytes, bytes]:
    """Encrypt recoverable delivery fields with AES-256-GCM + row-bound AAD."""
    key = derive_outbox_aead_key(settings)
    nonce = secrets.token_bytes(AESGCM_NONCE_BYTES)
    aad = build_outbox_aad(
        outbox_id=outbox_id,
        token_id=token_id,
        organisation_id=organisation_id,
        user_id=user_id,
    )
    plaintext = json.dumps(
        {
            "v": 1,
            "raw_token": raw_token,
            "recipient_email": recipient_email,
            "recipient_display_name": recipient_display_name,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
    return nonce, ciphertext


def decrypt_outbox_envelope(
    settings: Settings,
    *,
    outbox_id: str,
    token_id: str,
    organisation_id: str,
    user_id: str,
    nonce: bytes | None,
    ciphertext: bytes | None,
) -> OutboxDecryptedPayload:
    """Authenticate and decrypt an outbox AES-256-GCM envelope."""
    if (
        not isinstance(nonce, (bytes, bytearray, memoryview))
        or len(nonce) != AESGCM_NONCE_BYTES
        or not isinstance(ciphertext, (bytes, bytearray, memoryview))
        or len(ciphertext) < 16
    ):
        raise OutboxEnvelopeIntegrityError("Malformed outbox envelope.")
    key = derive_outbox_aead_key(settings)
    aad = build_outbox_aad(
        outbox_id=outbox_id,
        token_id=token_id,
        organisation_id=organisation_id,
        user_id=user_id,
    )
    try:
        raw_bytes = AESGCM(key).decrypt(bytes(nonce), bytes(ciphertext), aad)
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (InvalidTag, UnicodeDecodeError, ValueError, TypeError):
        raise OutboxEnvelopeIntegrityError("Outbox envelope authentication failed.") from None

    if not isinstance(parsed, dict) or parsed.get("v") != 1:
        raise OutboxEnvelopeIntegrityError("Unsupported outbox envelope version.")
    raw_token = parsed.get("raw_token")
    recipient_email = parsed.get("recipient_email")
    recipient_display_name = parsed.get("recipient_display_name")
    if (
        type(raw_token) is not str
        or not raw_token
        or type(recipient_email) is not str
        or not recipient_email
        or type(recipient_display_name) is not str
    ):
        raise OutboxEnvelopeIntegrityError("Incomplete outbox envelope fields.")

    return OutboxDecryptedPayload(
        raw_token=raw_token,
        recipient_email=recipient_email,
        recipient_display_name=recipient_display_name,
    )


def cancel_active_outbox_for_user(
    session: Session,
    *,
    organisation_id: str,
    user_id: str,
    reason_code: str,
    now: datetime | None = None,
    exclude_token_id: str | None = None,
) -> int:
    """Cancel pending/processing outbox entries for `(organisation_id, user_id)` and wipe envelopes.

    Callers MUST hold the canonical locks (`User` -> `PasswordResetToken`) before invoking this.
    On PostgreSQL, pre-locks matching `PasswordResetDeliveryOutbox` rows in deterministic
    `id ASC` order (`FOR UPDATE`) before updating.
    """
    effective_now = now or utcnow()
    safe_reason = (reason_code or "cancelled").strip()[:64] or "cancelled"
    predicates = [
        PasswordResetDeliveryOutbox.organisation_id == organisation_id,
        PasswordResetDeliveryOutbox.user_id == user_id,
        PasswordResetDeliveryOutbox.status.in_(("pending", "processing")),
    ]
    if exclude_token_id:
        predicates.append(PasswordResetDeliveryOutbox.token_id != exclude_token_id)

    if session.get_bind().dialect.name == "postgresql":
        with session.no_autoflush:
            locked_ids = list(
                session.scalars(
                    select(PasswordResetDeliveryOutbox.id)
                    .where(*predicates)
                    .order_by(PasswordResetDeliveryOutbox.id.asc())
                    .with_for_update()
                ).all()
            )
        if not locked_ids:
            return 0
        stmt = update(PasswordResetDeliveryOutbox).where(
            PasswordResetDeliveryOutbox.id.in_(locked_ids),
            PasswordResetDeliveryOutbox.status.in_(("pending", "processing")),
        )
    else:
        stmt = update(PasswordResetDeliveryOutbox).where(*predicates)

    res = session.execute(
        stmt.values(
            status="cancelled",
            envelope_nonce=None,
            envelope_ciphertext=None,
            lease_owner=None,
            lease_expires_at=None,
            last_error_code=safe_reason,
            updated_at=effective_now,
        ).execution_options(synchronize_session=False)
    )
    return int(res.rowcount or 0)


def cancel_active_outbox_for_token_ids(
    session: Session,
    *,
    token_ids: list[str],
    reason_code: str,
    now: datetime | None = None,
) -> int:
    """Cancel pending/processing outbox entries for specific `token_ids` and wipe envelopes."""
    if not token_ids:
        return 0
    effective_now = now or utcnow()
    safe_reason = (reason_code or "superseded").strip()[:64] or "superseded"
    ordered_token_ids = sorted(set(token_ids))
    predicates = [
        PasswordResetDeliveryOutbox.token_id.in_(ordered_token_ids),
        PasswordResetDeliveryOutbox.status.in_(("pending", "processing")),
    ]
    if session.get_bind().dialect.name == "postgresql":
        with session.no_autoflush:
            locked_ids = list(
                session.scalars(
                    select(PasswordResetDeliveryOutbox.id)
                    .where(*predicates)
                    .order_by(PasswordResetDeliveryOutbox.id.asc())
                    .with_for_update()
                ).all()
            )
        if not locked_ids:
            return 0
        stmt = update(PasswordResetDeliveryOutbox).where(
            PasswordResetDeliveryOutbox.id.in_(locked_ids),
            PasswordResetDeliveryOutbox.status.in_(("pending", "processing")),
        )
    else:
        stmt = update(PasswordResetDeliveryOutbox).where(*predicates)

    res = session.execute(
        stmt.values(
            status="cancelled",
            envelope_nonce=None,
            envelope_ciphertext=None,
            lease_owner=None,
            lease_expires_at=None,
            last_error_code=safe_reason,
            updated_at=effective_now,
        ).execution_options(synchronize_session=False)
    )
    return int(res.rowcount or 0)


def _is_outbox_claimable(row: PasswordResetDeliveryOutbox, now: datetime) -> bool:
    if row.status == "pending":
        avail = ensure_utc(row.available_at)
        return avail is None or avail <= now
    if row.status == "processing":
        lease_exp = ensure_utc(row.lease_expires_at)
        return lease_exp is None or lease_exp <= now
    return False


def _lock_canonical_triplet(
    session: Session,
    *,
    organisation_id: str,
    user_id: str,
    token_id: str,
    outbox_id: str,
) -> tuple[User | None, PasswordResetToken | None, PasswordResetDeliveryOutbox | None]:
    """Acquire locks strictly in canonical WP-3 order: User -> PasswordResetToken -> Outbox."""
    dialect_name = session.get_bind().dialect.name
    user_stmt = (
        select(User)
        .where(
            User.id == user_id,
            User.organisation_id == organisation_id,
        )
        .execution_options(populate_existing=True)
    )
    tok_stmt = (
        select(PasswordResetToken)
        .where(PasswordResetToken.id == token_id)
        .execution_options(populate_existing=True)
    )
    ob_stmt = (
        select(PasswordResetDeliveryOutbox)
        .options(
            undefer(PasswordResetDeliveryOutbox.envelope_nonce),
            undefer(PasswordResetDeliveryOutbox.envelope_ciphertext),
        )
        .where(PasswordResetDeliveryOutbox.id == outbox_id)
        .execution_options(populate_existing=True)
    )
    if dialect_name == "postgresql":
        user_stmt = user_stmt.with_for_update()
        tok_stmt = tok_stmt.with_for_update()
        ob_stmt = ob_stmt.with_for_update()

    with session.no_autoflush:
        user_row = session.scalar(user_stmt)
        tok_row = session.scalar(tok_stmt)
        ob_row = session.scalar(ob_stmt)
    return user_row, tok_row, ob_row


def _wipe_outbox_terminal(
    ob_row: PasswordResetDeliveryOutbox,
    *,
    status: str,
    now: datetime,
    error_code: str | None = None,
    sent_at: datetime | None = None,
    provider_message_id: str | None = None,
) -> None:
    ob_row.status = status
    ob_row.envelope_nonce = None
    ob_row.envelope_ciphertext = None
    ob_row.lease_owner = None
    ob_row.lease_expires_at = None
    ob_row.last_error_code = error_code
    if sent_at is not None:
        ob_row.sent_at = sent_at
    if provider_message_id is not None:
        ob_row.provider_message_id = provider_message_id[:128] if provider_message_id else None
    ob_row.updated_at = now


def _revoke_token_if_active(
    session: Session,
    tok_row: PasswordResetToken | None,
    *,
    reason: str,
    now: datetime,
) -> None:
    if tok_row is not None and tok_row.consumed_at is None and tok_row.revoked_at is None:
        session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.id == tok_row.id,
                PasswordResetToken.consumed_at.is_(None),
                PasswordResetToken.revoked_at.is_(None),
            )
            .values(revoked_at=now, revoked_reason=reason[:64])
            .execution_options(synchronize_session=False)
        )


def process_password_reset_outbox_batch(
    session_factory: Callable[[], Session],
    settings: Settings,
    delivery_adapter: PasswordResetDeliveryAdapter,
    *,
    worker_id: str | None = None,
    batch_size: int | None = None,
    now_fn: Callable[[], datetime] = utcnow,
) -> OutboxBatchSummary:
    """Claim, validate, deliver, and finalize up to `batch_size` due reset outbox items."""
    effective_worker_id = (worker_id or f"pwr-worker-{uuid.uuid4().hex[:12]}")[:64]
    effective_batch = batch_size or settings.password_reset_outbox_batch_size

    scan_now = now_fn()
    with session_factory() as scan_session:
        try:
            candidates = list(
                scan_session.execute(
                    select(
                        PasswordResetDeliveryOutbox.id,
                        PasswordResetDeliveryOutbox.token_id,
                        PasswordResetDeliveryOutbox.organisation_id,
                        PasswordResetDeliveryOutbox.user_id,
                    )
                    .where(
                        or_(
                            and_(
                                PasswordResetDeliveryOutbox.status == "pending",
                                PasswordResetDeliveryOutbox.available_at <= scan_now,
                            ),
                            and_(
                                PasswordResetDeliveryOutbox.status == "processing",
                                or_(
                                    PasswordResetDeliveryOutbox.lease_expires_at.is_(None),
                                    PasswordResetDeliveryOutbox.lease_expires_at <= scan_now,
                                ),
                            ),
                        )
                    )
                    .order_by(
                        PasswordResetDeliveryOutbox.available_at.asc(),
                        PasswordResetDeliveryOutbox.created_at.asc(),
                    )
                    .limit(effective_batch)
                ).all()
            )
            scan_session.rollback()
        except SQLAlchemyError as exc:
            scan_session.rollback()
            err_cls, orig_cls, sqlstate, is_deadlock = _extract_sanitized_sql_error_meta(exc)
            logger.error(
                "password_reset.outbox_scan_db_error error_class=%s orig_error_class=%s sqlstate=%s deadlock=%s",
                err_cls,
                orig_cls or "none",
                sqlstate or "none",
                str(is_deadlock).lower(),
            )
            return OutboxBatchSummary(
                db_errors=1,
                deadlock_errors=1 if is_deadlock else 0,
            )

    claimed_cnt = 0
    sent_cnt = 0
    retried_cnt = 0
    failed_cnt = 0
    cancelled_cnt = 0
    expired_cnt = 0
    db_error_cnt = 0
    deadlock_cnt = 0

    for cand_id, cand_token_id, cand_org_id, cand_user_id in candidates:
        claimed_item: _ClaimedOutboxWorkItem | None = None

        # ── Phase A: Canonical-lock-ordered claim & pre-flight validation ──────
        with session_factory() as claim_session:
            try:
                ensure_sqlite_immediate_write_tx(claim_session)
                claim_now = now_fn()
                user_row, tok_row, ob_row = _lock_canonical_triplet(
                    claim_session,
                    organisation_id=cand_org_id,
                    user_id=cand_user_id,
                    token_id=cand_token_id,
                    outbox_id=cand_id,
                )
                if ob_row is None or not _is_outbox_claimable(ob_row, claim_now):
                    claim_session.rollback()
                    continue

                # 1. Verify account still exists & is active
                if user_row is None or not user_row.is_active:
                    _revoke_token_if_active(
                        claim_session,
                        tok_row,
                        reason="ineligible_account",
                        now=claim_now,
                    )
                    _wipe_outbox_terminal(
                        ob_row,
                        status="cancelled",
                        now=claim_now,
                        error_code="ineligible_account",
                    )
                    claim_session.commit()
                    cancelled_cnt += 1
                    continue

                # 2. Verify bound token ownership, non-consumption, non-revocation, and TTL
                if (
                    tok_row is None
                    or tok_row.user_id != ob_row.user_id
                    or tok_row.organisation_id != ob_row.organisation_id
                ):
                    _wipe_outbox_terminal(
                        ob_row,
                        status="cancelled",
                        now=claim_now,
                        error_code="token_missing",
                    )
                    claim_session.commit()
                    cancelled_cnt += 1
                    continue

                if tok_row.consumed_at is not None or tok_row.revoked_at is not None:
                    _wipe_outbox_terminal(
                        ob_row,
                        status="cancelled",
                        now=claim_now,
                        error_code="token_inactive",
                    )
                    claim_session.commit()
                    cancelled_cnt += 1
                    continue

                tok_exp = ensure_utc(tok_row.expires_at)
                ob_exp = ensure_utc(ob_row.expires_at)
                if tok_exp is None or tok_exp <= claim_now or ob_exp is None or ob_exp <= claim_now:
                    _revoke_token_if_active(
                        claim_session,
                        tok_row,
                        reason="expired",
                        now=claim_now,
                    )
                    _wipe_outbox_terminal(
                        ob_row,
                        status="expired",
                        now=claim_now,
                        error_code="token_expired",
                    )
                    claim_session.commit()
                    expired_cnt += 1
                    continue

                # 3. Verify delivery adapter is available
                if not delivery_adapter.is_available():
                    _revoke_token_if_active(
                        claim_session,
                        tok_row,
                        reason="delivery_failed",
                        now=claim_now,
                    )
                    _wipe_outbox_terminal(
                        ob_row,
                        status="failed",
                        now=claim_now,
                        error_code="delivery_unavailable",
                    )
                    record_auth_security_event(
                        claim_session,
                        settings,
                        event_type="auth.password_reset.delivery_failed",
                        outcome="failure",
                        organisation_id=user_row.organisation_id,
                        user_id=user_row.id,
                        email_for_hmac=user_row.email,
                        metadata={
                            "delivery_backend": delivery_adapter.backend_name,
                            "reason": "delivery_unavailable",
                        },
                    )
                    claim_session.commit()
                    failed_cnt += 1
                    continue

                # 4. Authenticate & decrypt AES-256-GCM envelope and cross-check token HMAC
                try:
                    decrypted = decrypt_outbox_envelope(
                        settings,
                        outbox_id=ob_row.id,
                        token_id=tok_row.id,
                        organisation_id=tok_row.organisation_id,
                        user_id=tok_row.user_id,
                        nonce=ob_row.envelope_nonce,
                        ciphertext=ob_row.envelope_ciphertext,
                    )
                    expected_hmac = _compute_token_hmac(decrypted.raw_token, settings)
                    if not hmac.compare_digest(expected_hmac, tok_row.token_hmac):
                        raise OutboxEnvelopeIntegrityError("Token digest mismatch.")
                except OutboxEnvelopeIntegrityError:
                    _revoke_token_if_active(
                        claim_session,
                        tok_row,
                        reason="delivery_failed",
                        now=claim_now,
                    )
                    _wipe_outbox_terminal(
                        ob_row,
                        status="failed",
                        now=claim_now,
                        error_code="envelope_integrity_error",
                    )
                    record_auth_security_event(
                        claim_session,
                        settings,
                        event_type="auth.password_reset.delivery_failed",
                        outcome="failure",
                        organisation_id=user_row.organisation_id,
                        user_id=user_row.id,
                        email_for_hmac=user_row.email,
                        metadata={
                            "delivery_backend": delivery_adapter.backend_name,
                            "reason": "envelope_integrity_error",
                        },
                    )
                    claim_session.commit()
                    failed_cnt += 1
                    continue

                # 5. Claim bounded worker lease and commit BEFORE network I/O
                new_attempt = int(ob_row.attempt_count or 0) + 1
                ob_row.status = "processing"
                ob_row.attempt_count = new_attempt
                ob_row.lease_owner = effective_worker_id
                ob_row.lease_expires_at = claim_now + timedelta(
                    seconds=settings.password_reset_outbox_lease_seconds
                )
                ob_row.updated_at = claim_now

                rem_seconds = max(60, int((tok_exp - claim_now).total_seconds()))
                expires_in_minutes = max(1, (rem_seconds + 59) // 60)
                reset_url = build_password_reset_url(
                    settings.password_reset_url_template,
                    decrypted.raw_token,
                )
                delivery_req = PasswordResetDeliveryRequest(
                    organisation_id=user_row.organisation_id,
                    user_id=user_row.id,
                    recipient_email=user_row.email,
                    recipient_display_name=user_row.display_name,
                    raw_token=decrypted.raw_token,
                    reset_url=reset_url,
                    expires_at=tok_exp,
                    expires_in_minutes=expires_in_minutes,
                    app_name=settings.app_name,
                )
                claimed_item = _ClaimedOutboxWorkItem(
                    outbox_id=ob_row.id,
                    token_id=tok_row.id,
                    organisation_id=user_row.organisation_id,
                    user_id=user_row.id,
                    attempt_count=new_attempt,
                    max_attempts=int(ob_row.max_attempts or settings.password_reset_outbox_max_attempts),
                    delivery_request=delivery_req,
                )
                claim_session.commit()
                claimed_cnt += 1
            except SQLAlchemyError as exc:
                claim_session.rollback()
                db_error_cnt += 1
                err_cls, orig_cls, sqlstate, is_deadlock = _extract_sanitized_sql_error_meta(exc)
                if is_deadlock:
                    deadlock_cnt += 1
                logger.error(
                    "password_reset.outbox_claim_db_error outbox_id=%s error_class=%s orig_error_class=%s sqlstate=%s deadlock=%s",
                    cand_id,
                    err_cls,
                    orig_cls or "none",
                    sqlstate or "none",
                    str(is_deadlock).lower(),
                )
                continue

        if claimed_item is None:
            continue

        # ── Phase B: Execute outbound transport OUTSIDE any DB transaction ─────
        delivered_message_id: str | None = None
        transport_failed = False
        try:
            receipt = delivery_adapter.deliver_reset_instructions(claimed_item.delivery_request)
            delivered_message_id = receipt.message_id
        except PasswordResetDeliveryError:
            transport_failed = True
        except Exception:
            transport_failed = True

        # ── Phase C: Finalize outbox & token state in canonical lock order ─────
        with session_factory() as fin_session:
            try:
                ensure_sqlite_immediate_write_tx(fin_session)
                fin_now = now_fn()
                user_row, tok_row, ob_row = _lock_canonical_triplet(
                    fin_session,
                    organisation_id=claimed_item.organisation_id,
                    user_id=claimed_item.user_id,
                    token_id=claimed_item.token_id,
                    outbox_id=claimed_item.outbox_id,
                )
                if (
                    ob_row is None
                    or ob_row.status != "processing"
                    or ob_row.lease_owner != effective_worker_id
                ):
                    # Cancelled concurrently (e.g. password change / superseded) or lease expired;
                    # never overwrite terminal state or reactivate any token.
                    fin_session.rollback()
                    continue

                if not transport_failed:
                    _wipe_outbox_terminal(
                        ob_row,
                        status="sent",
                        now=fin_now,
                        error_code=None,
                        sent_at=fin_now,
                        provider_message_id=delivered_message_id or "",
                    )
                    fin_session.commit()
                    sent_cnt += 1
                    continue

                backoff_s = settings.password_reset_outbox_retry_base_seconds * (
                    2 ** max(0, claimed_item.attempt_count - 1)
                )
                next_attempt_at = fin_now + timedelta(seconds=backoff_s)
                tok_exp = ensure_utc(tok_row.expires_at) if tok_row is not None else None
                can_retry = (
                    claimed_item.attempt_count < claimed_item.max_attempts
                    and user_row is not None
                    and user_row.is_active
                    and tok_row is not None
                    and tok_row.consumed_at is None
                    and tok_row.revoked_at is None
                    and tok_exp is not None
                    and next_attempt_at < tok_exp
                    and delivery_adapter.is_available()
                )
                if can_retry:
                    ob_row.status = "pending"
                    ob_row.available_at = next_attempt_at
                    ob_row.lease_owner = None
                    ob_row.lease_expires_at = None
                    ob_row.last_error_code = "transport_retry_scheduled"
                    ob_row.updated_at = fin_now
                    fin_session.commit()
                    retried_cnt += 1
                else:
                    # Terminal delivery failure -> revoke undelivered token so it can NEVER be used
                    _revoke_token_if_active(
                        fin_session,
                        tok_row,
                        reason="delivery_failed",
                        now=fin_now,
                    )
                    _wipe_outbox_terminal(
                        ob_row,
                        status="failed",
                        now=fin_now,
                        error_code="delivery_failed",
                    )
                    record_auth_security_event(
                        fin_session,
                        settings,
                        event_type="auth.password_reset.delivery_failed",
                        outcome="failure",
                        organisation_id=claimed_item.organisation_id,
                        user_id=claimed_item.user_id,
                        email_for_hmac=(
                            user_row.email
                            if user_row is not None
                            else claimed_item.delivery_request.recipient_email
                        ),
                        metadata={
                            "delivery_backend": delivery_adapter.backend_name,
                            "attempts": claimed_item.attempt_count,
                        },
                    )
                    fin_session.commit()
                    failed_cnt += 1
            except SQLAlchemyError as exc:
                fin_session.rollback()
                db_error_cnt += 1
                err_cls, orig_cls, sqlstate, is_deadlock = _extract_sanitized_sql_error_meta(exc)
                if is_deadlock:
                    deadlock_cnt += 1
                logger.error(
                    "password_reset.outbox_finalize_db_error outbox_id=%s error_class=%s orig_error_class=%s sqlstate=%s deadlock=%s",
                    claimed_item.outbox_id,
                    err_cls,
                    orig_cls or "none",
                    sqlstate or "none",
                    str(is_deadlock).lower(),
                )

    return OutboxBatchSummary(
        claimed=claimed_cnt,
        sent=sent_cnt,
        retried=retried_cnt,
        failed=failed_cnt,
        cancelled=cancelled_cnt,
        expired=expired_cnt,
        db_errors=db_error_cnt,
        deadlock_errors=deadlock_cnt,
    )


class PasswordResetOutboxWorker:
    """Managed background outbox poller with non-blocking wake signal & operational telemetry (`WP3-F05`)."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        settings: Settings,
        delivery_adapter: PasswordResetDeliveryAdapter,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._delivery_adapter = delivery_adapter
        self._worker_id = f"pwr-bg-{uuid.uuid4().hex[:12]}"
        self._wake_event = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lifecycle_lock = threading.Lock()
        self._batch_lock = threading.Lock()
        self._telemetry_lock = threading.Lock()
        self._last_maintenance_result: PasswordResetMaintenanceCleanupResult | None = None
        self._last_outbox_summary: OutboxBatchSummary | None = None
        self._maintenance_failure_runs: int = 0
        self._maintenance_success_runs: int = 0
        self._maintenance_deadlock_total: int = 0

    @property
    def worker_id(self) -> str:
        return self._worker_id

    @property
    def last_maintenance_result(self) -> PasswordResetMaintenanceCleanupResult | None:
        with self._telemetry_lock:
            return self._last_maintenance_result

    @property
    def maintenance_failure_runs(self) -> int:
        with self._telemetry_lock:
            return self._maintenance_failure_runs

    @property
    def maintenance_success_runs(self) -> int:
        with self._telemetry_lock:
            return self._maintenance_success_runs

    @property
    def maintenance_deadlock_total(self) -> int:
        with self._telemetry_lock:
            return self._maintenance_deadlock_total

    def get_operational_status(self) -> dict[str, Any]:
        """Expose sanitized worker & maintenance status for operational monitoring (`WP3-F05`)."""
        with self._telemetry_lock:
            last_maint = self._last_maintenance_result
            last_outbox = self._last_outbox_summary
            return {
                "worker_id": self._worker_id,
                "maintenance_failure_runs": self._maintenance_failure_runs,
                "maintenance_success_runs": self._maintenance_success_runs,
                "maintenance_deadlock_total": self._maintenance_deadlock_total,
                "last_maintenance_status": (
                    last_maint.status if last_maint is not None else "never_run"
                ),
                "last_maintenance_ok": (
                    last_maint.ok if last_maint is not None else True
                ),
                "last_maintenance_result": (
                    dict(last_maint) if last_maint is not None else None
                ),
                "last_outbox_db_errors": (
                    last_outbox.db_errors if last_outbox is not None else 0
                ),
            }

    def _record_maintenance_result(
        self,
        maint_result: PasswordResetMaintenanceCleanupResult,
    ) -> None:
        with self._telemetry_lock:
            self._last_maintenance_result = maint_result
            if not maint_result.ok:
                self._maintenance_failure_runs += 1
                self._maintenance_deadlock_total += maint_result.deadlock_count
            elif maint_result.executed:
                self._maintenance_success_runs += 1

        if not maint_result.ok:
            logger.error(
                "password_reset.worker_maintenance_failed worker_id=%s %s",
                self._worker_id,
                maint_result.format_sanitized_summary(),
            )
        elif maint_result.executed:
            logger.debug(
                "password_reset.worker_maintenance_succeeded worker_id=%s %s",
                self._worker_id,
                maint_result.format_sanitized_summary(),
            )

    def _has_unsettled_rows(self) -> bool:
        try:
            with self._session_factory() as ro_session:
                found = ro_session.scalar(
                    select(PasswordResetDeliveryOutbox.id)
                    .where(PasswordResetDeliveryOutbox.status.in_(("pending", "processing")))
                    .limit(1)
                )
                ro_session.rollback()
                return found is not None
        except Exception:
            return True

    def start(self) -> None:
        if not self._settings.password_reset_outbox_worker_enabled:
            return
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            if self._has_unsettled_rows():
                self._wake_event.set()  # Immediately drain durable rows surviving a restart!
            else:
                self._wake_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="tmu-cat-pwr-outbox-worker",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        with self._lifecycle_lock:
            thread = self._thread
            if thread is None:
                return
            self._stop_event.set()
            self._wake_event.set()
            self._thread = None
        thread.join(timeout=timeout)

    def notify(self) -> None:
        """Non-blocking O(1) signal waking the background worker without awaiting network I/O."""
        self._wake_event.set()

    def drain_now(
        self,
        *,
        max_batches: int = 10,
        now_fn: Callable[[], datetime] = utcnow,
        run_maintenance: bool = False,
        force_maintenance: bool = False,
    ) -> OutboxBatchSummary:
        """Deterministically process due outbox batches synchronously (for CLI/cron/tests)."""
        totals = OutboxBatchSummary()
        for _ in range(max(1, max_batches)):
            with self._batch_lock:
                batch = process_password_reset_outbox_batch(
                    self._session_factory,
                    self._settings,
                    self._delivery_adapter,
                    worker_id=f"{self._worker_id}-sync-{uuid.uuid4().hex[:6]}",
                    now_fn=now_fn,
                )
            totals = OutboxBatchSummary(
                claimed=totals.claimed + batch.claimed,
                sent=totals.sent + batch.sent,
                retried=totals.retried + batch.retried,
                failed=totals.failed + batch.failed,
                cancelled=totals.cancelled + batch.cancelled,
                expired=totals.expired + batch.expired,
                db_errors=totals.db_errors + batch.db_errors,
                deadlock_errors=totals.deadlock_errors + batch.deadlock_errors,
            )
            if not batch.ok:
                break
            if batch.claimed == 0 and batch.cancelled == 0 and batch.expired == 0 and batch.failed == 0:
                break
        with self._telemetry_lock:
            self._last_outbox_summary = totals
        if run_maintenance:
            from app.services.password_reset_service import (
                run_password_reset_maintenance_cleanup,
            )

            maint_res = run_password_reset_maintenance_cleanup(
                self._session_factory,
                self._settings,
                now_fn=now_fn,
                force=force_maintenance,
            )
            self._record_maintenance_result(maint_res)
        return totals

    def _run_loop(self) -> None:
        from app.services.password_reset_service import (
            run_password_reset_maintenance_cleanup,
        )

        poll_s = float(self._settings.password_reset_outbox_poll_interval_seconds)
        idle_poll_s = poll_s if poll_s < 1.0 else max(poll_s, 30.0)
        next_wait = 0.0 if self._wake_event.is_set() else idle_poll_s
        while not self._stop_event.is_set():
            self._wake_event.wait(timeout=next_wait)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            try:
                had_outbox_db_error = False
                while not self._stop_event.is_set():
                    with self._batch_lock:
                        summary = process_password_reset_outbox_batch(
                            self._session_factory,
                            self._settings,
                            self._delivery_adapter,
                            worker_id=self._worker_id,
                        )
                    with self._telemetry_lock:
                        self._last_outbox_summary = summary
                    if not summary.ok:
                        had_outbox_db_error = True
                        break
                    if summary.claimed < self._settings.password_reset_outbox_batch_size:
                        break
                maint_res = run_password_reset_maintenance_cleanup(
                    self._session_factory,
                    self._settings,
                )
                self._record_maintenance_result(maint_res)
                if had_outbox_db_error or not maint_res.ok or self._has_unsettled_rows():
                    next_wait = poll_s
                else:
                    next_wait = idle_poll_s
            except Exception as exc:
                err_cls, orig_cls, sqlstate, is_deadlock = _extract_sanitized_sql_error_meta(exc)
                logger.error(
                    "password_reset.outbox_worker_iteration_failed worker_id=%s error_class=%s orig_error_class=%s sqlstate=%s deadlock=%s",
                    self._worker_id,
                    err_cls,
                    orig_cls or "none",
                    sqlstate or "none",
                    str(is_deadlock).lower(),
                )
                next_wait = poll_s


def main(argv: list[str] | None = None) -> int:
    """Standalone CLI runner (`python -m app.services.password_reset_outbox [--once]`)."""
    parser = argparse.ArgumentParser(
        description="TMU CAT Platform durable password-reset outbox worker"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Drain currently due outbox batches once, run retention cleanup, and exit.",
    )
    args = parser.parse_args(argv)

    from app.db.session import DatabaseManager

    settings = get_settings()
    settings.validate_deployment_security()
    db_manager = DatabaseManager(settings)
    try:
        try:
            db_manager.initialize_for_runtime(create_tables_if_missing=False)
        except SQLAlchemyError as exc:
            err_cls, orig_cls, sqlstate, is_deadlock = _extract_sanitized_sql_error_meta(exc)
            msg = (
                "password_reset.cli_database_init_failed "
                f"error_class={err_cls} orig_error_class={orig_cls or 'none'} "
                f"sqlstate={sqlstate or 'none'} deadlock={str(is_deadlock).lower()}"
            )
            logger.error("%s", msg)
            sys.stderr.write(f"ERROR: {msg}\n")
            return 1

        adapter = create_password_reset_delivery_adapter(settings)
        worker = PasswordResetOutboxWorker(
            session_factory=db_manager.session_factory,
            settings=settings,
            delivery_adapter=adapter,
        )
        if args.once:
            outbox_summary = worker.drain_now(
                run_maintenance=True,
                force_maintenance=True,
            )
            maint_res = worker.last_maintenance_result
            outbox_ok = outbox_summary.ok
            maint_ok = maint_res is not None and maint_res.ok and maint_res.executed
            if not outbox_ok or not maint_ok:
                maint_summary = (
                    maint_res.format_sanitized_summary()
                    if maint_res is not None
                    else "status=not_executed ok=false"
                )
                msg = (
                    "password_reset.cli_once_failed "
                    f"outbox_ok={str(outbox_ok).lower()} "
                    f"outbox_db_errors={outbox_summary.db_errors} "
                    f"outbox_deadlocks={outbox_summary.deadlock_errors} "
                    f"maintenance_ok={str(maint_ok).lower()} "
                    f"{maint_summary}"
                )
                logger.error("%s", msg)
                sys.stderr.write(f"ERROR: {msg}\n")
                return 1
            return 0

        stop_evt = threading.Event()
        poll_s = float(settings.password_reset_outbox_poll_interval_seconds)
        while not stop_evt.is_set():
            worker.drain_now(run_maintenance=True)
            stop_evt.wait(timeout=poll_s)
        return 0
    finally:
        db_manager.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
