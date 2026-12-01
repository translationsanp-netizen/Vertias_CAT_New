"""SQLAlchemy 2.0 relational schema for the TMU CAT Platform.

Implements Report §12.1, §14.1, §19.2, §21.2, and §28.1–28.3 with strict
database-level foreign keys, unique keys, and check constraints, compatible
with both standalone SQLite (WAL + FK enforcement) and PostgreSQL 15+.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, deferred, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('platform_admin','admin','pm','translator','reviewer','client')",
            name="ck_users_role",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="translator")
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    job_title: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    locale_preference: Mapped[str] = mapped_column(String(32), nullable=False, default="en-US")
    editor_preferences_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user", "user_id", "revoked_at"),
        Index(
            "ix_user_sessions_org_user_active",
            "organisation_id",
            "user_id",
            "revoked_at",
            "last_active_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revoked_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    ip_masked: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    user_agent_summary: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AuthSecurityEvent(Base):
    """Dedicated authentication and session-security audit ledger (P0-B WP-1).

    Separated from operational `audit_events` (`/api/v1/activity`) so security telemetry,
    pseudonymous HMAC correlation identifiers, and unauthenticated failed-login events
    never leak to non-admin project roles or cross-organisation tenants.
    """

    __tablename__ = "auth_security_events"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('success','failure','denied','revoked')",
            name="ck_auth_sec_events_outcome",
        ),
        Index("ix_auth_sec_events_org_created", "organisation_id", "created_at"),
        Index("ix_auth_sec_events_user_created", "user_id", "created_at"),
        Index("ix_auth_sec_events_type_created", "event_type", "created_at"),
        Index("ix_auth_sec_events_email_hmac_created", "email_hmac", "created_at"),
        Index("ix_auth_sec_events_ip_hmac_created", "ip_hmac", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=True
    )
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("user_sessions.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    email_hmac: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_hmac: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_masked: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    user_agent_summary: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class LoginRateLimitBucket(Base):
    """Database-backed atomic login rate-limit & progressive lockout state (P0-B WP-2).

    Keyed strictly by domain-separated 64-character hex HMAC-SHA256 digests so raw emails,
    passwords, hashes, tokens, and unmasked IP addresses are never persisted here.
    """

    __tablename__ = "login_rate_limit_buckets"
    __table_args__ = (
        UniqueConstraint("scope", "bucket_key", name="uq_login_rl_buckets_scope_key"),
        CheckConstraint(
            "scope IN ('account', 'ip', 'account_ip')",
            name="ck_login_rl_buckets_scope",
        ),
        CheckConstraint(
            "length(bucket_key) = 64",
            name="ck_login_rl_buckets_key_len",
        ),
        CheckConstraint(
            "failure_count >= 0 AND in_flight_count >= 0 AND strike_level >= 0 AND blocked_count >= 0",
            name="ck_login_rl_buckets_non_negative",
        ),
        Index("ix_login_rl_buckets_expires_at", "expires_at"),
        Index("ix_login_rl_buckets_restricted_until", "restricted_until"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    scope: Mapped[str] = mapped_column(String(24), nullable=False)
    bucket_key: Mapped[str] = mapped_column(String(64), nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    in_flight_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    strike_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    in_flight_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_failure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    restricted_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_blocked_audit_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class PasswordResetToken(Base):
    """Single-use, short-lived, tenant/user-bound password reset token ledger (P0-B WP-3).

    Stores ONLY domain-separated 64-character hex HMAC-SHA256 digests (`token_hmac`);
    raw reset tokens and reset URLs are never persisted anywhere in the database.
    """

    __tablename__ = "password_reset_tokens"
    __table_args__ = (
        UniqueConstraint("token_hmac", name="uq_pw_reset_tokens_token_hmac"),
        CheckConstraint(
            "length(token_hmac) = 64",
            name="ck_pw_reset_tokens_hmac_len",
        ),
        CheckConstraint(
            "(requested_ip_hmac IS NULL OR length(requested_ip_hmac) = 64) "
            "AND (consumed_ip_hmac IS NULL OR length(consumed_ip_hmac) = 64)",
            name="ck_pw_reset_tokens_ip_hmac_len",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_pw_reset_tokens_expiry_order",
        ),
        Index(
            "ix_pw_reset_tokens_org_user_active",
            "organisation_id",
            "user_id",
            "consumed_at",
            "revoked_at",
            "expires_at",
        ),
        Index("ix_pw_reset_tokens_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hmac: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_ip_hmac: Mapped[str | None] = mapped_column(String(64), nullable=True)
    consumed_ip_hmac: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class PasswordResetRateLimitBucket(Base):
    """Database-backed atomic password-reset rate-limit & cooldown buckets (P0-B WP-3).

    Separated from WP-2 `login_rate_limit_buckets` so WP-2 login abuse algorithms and
    thresholds remain untouched, and keyed strictly by domain-separated 64-character
    hex HMAC-SHA256 digests so raw emails and raw IPs are never stored.
    """

    __tablename__ = "password_reset_rate_limit_buckets"
    __table_args__ = (
        UniqueConstraint("scope", "bucket_key", name="uq_pw_reset_rl_buckets_scope_key"),
        CheckConstraint(
            "scope IN ('email', 'ip', 'email_ip', 'confirm_ip')",
            name="ck_pw_reset_rl_buckets_scope",
        ),
        CheckConstraint(
            "length(bucket_key) = 64",
            name="ck_pw_reset_rl_buckets_key_len",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND blocked_count >= 0",
            name="ck_pw_reset_rl_buckets_non_negative",
        ),
        Index("ix_pw_reset_rl_buckets_expires_at", "expires_at"),
        Index("ix_pw_reset_rl_buckets_cooldown_until", "cooldown_until"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    scope: Mapped[str] = mapped_column(String(24), nullable=False)
    bucket_key: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cooldown_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_blocked_audit_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class PasswordResetDeliveryOutbox(Base):
    """Durable, tightly restricted password-reset delivery outbox (P0-B WP-3 / WP3-F01).

    Decouples outbound email/SMTP transport from `POST /api/v1/auth/password-reset/request`
    so HTTP response latency never leaks account existence or eligibility.
    - `password_reset_tokens` remains strictly `token_hmac` digest-only.
    - Temporary recoverable delivery material (`raw_token`, `recipient_email`,
      `recipient_display_name`) is stored ONLY inside `envelope_ciphertext` encrypted with
      vetted `AES-256-GCM` (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`) and
      authenticated associated data (`AAD`) binding `(id, token_id, organisation_id, user_id)`.
    - SQL `CHECK` constraint `ck_pw_reset_outbox_envelope_lifecycle` enforces that as soon as
      a row transitions to any terminal state (`sent`, `failed`, `cancelled`, `expired`),
      `envelope_nonce` and `envelope_ciphertext` MUST be `NULL`.
    """

    __tablename__ = "password_reset_delivery_outbox"
    __table_args__ = (
        UniqueConstraint("token_id", name="uq_pw_reset_outbox_token_id"),
        CheckConstraint(
            "status IN ('pending', 'processing', 'sent', 'failed', 'cancelled', 'expired')",
            name="ck_pw_reset_outbox_status",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1",
            name="ck_pw_reset_outbox_attempts",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_pw_reset_outbox_expiry_order",
        ),
        CheckConstraint(
            "((status IN ('pending', 'processing') "
            "AND envelope_nonce IS NOT NULL AND envelope_ciphertext IS NOT NULL) "
            "OR (status IN ('sent', 'failed', 'cancelled', 'expired') "
            "AND envelope_nonce IS NULL AND envelope_ciphertext IS NULL))",
            name="ck_pw_reset_outbox_envelope_lifecycle",
        ),
        Index(
            "ix_pw_reset_outbox_dispatch",
            "status",
            "available_at",
            "lease_expires_at",
        ),
        Index(
            "ix_pw_reset_outbox_org_user_status",
            "organisation_id",
            "user_id",
            "status",
        ),
        Index("ix_pw_reset_outbox_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    token_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("password_reset_tokens.id", ondelete="CASCADE"), nullable=False
    )
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    envelope_nonce: Mapped[bytes | None] = deferred(mapped_column(LargeBinary, nullable=True))
    envelope_ciphertext: Mapped[bytes | None] = deferred(mapped_column(LargeBinary, nullable=True))
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    lease_owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class OrganisationMfaPolicy(Base):
    """Organisation-scoped role-based mandatory MFA policy (P0-B WP-4).

    Additive and empty (`[]`) by default so existing organisations are never silently
    locked out upon schema upgrade until an authorized administrator configures roles.
    """

    __tablename__ = "organisation_mfa_policies"

    organisation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("organisations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    require_mfa_roles_json: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    updated_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class UserSessionMfaState(Base):
    """Server-side record proving a `UserSession` satisfied MFA verification (P0-B WP-4)."""

    __tablename__ = "user_session_mfa_states"
    __table_args__ = (
        CheckConstraint(
            "mfa_method IN ('totp', 'recovery_code')",
            name="ck_user_session_mfa_states_method",
        ),
        Index(
            "ix_user_session_mfa_states_org_user",
            "organisation_id",
            "user_id",
        ),
    )

    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("user_sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    mfa_verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    mfa_method: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class UserMfaAuthenticator(Base):
    """RFC 6238 TOTP authenticator registration encrypted at rest with AES-256-GCM (P0-B WP-4).

    - Plaintext TOTP secrets are NEVER stored in database columns.
    - `secret_nonce` + `secret_ciphertext` are bound via AEAD `AAD` to
      `(organisation_id, user_id, id, key_version)`.
    - `last_accepted_counter` enforces monotonic TOTP replay protection so a previously
      accepted 30-second time step can never be re-accepted even under high concurrency.
    """

    __tablename__ = "user_mfa_authenticators"
    __table_args__ = (
        UniqueConstraint("user_id", "status", name="uq_user_mfa_auth_user_status"),
        CheckConstraint(
            "status IN ('pending', 'enabled')",
            name="ck_user_mfa_auth_status",
        ),
        CheckConstraint(
            "length(key_version) >= 1",
            name="ck_user_mfa_auth_key_version_nonempty",
        ),
        CheckConstraint(
            "algorithm IN ('SHA1', 'SHA256', 'SHA512')",
            name="ck_user_mfa_auth_algorithm",
        ),
        CheckConstraint(
            "digits IN (6, 8) AND period_seconds = 30 AND recovery_generation >= 0",
            name="ck_user_mfa_auth_params",
        ),
        CheckConstraint(
            "last_accepted_counter IS NULL OR last_accepted_counter >= 0",
            name="ck_user_mfa_auth_counter_nonneg",
        ),
        CheckConstraint(
            "((status = 'pending' AND pending_expires_at IS NOT NULL AND enrolled_at IS NULL) "
            "OR (status = 'enabled' AND pending_expires_at IS NULL AND enrolled_at IS NOT NULL))",
            name="ck_user_mfa_auth_status_lifecycle",
        ),
        Index(
            "ix_user_mfa_auth_org_user_status",
            "organisation_id",
            "user_id",
            "status",
        ),
        Index("ix_user_mfa_auth_key_version", "key_version"),
        Index("ix_user_mfa_auth_pending_exp", "pending_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    key_version: Mapped[str] = mapped_column(String(32), nullable=False)
    secret_nonce: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    secret_ciphertext: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    algorithm: Mapped[str] = mapped_column(String(16), nullable=False, default="SHA1")
    digits: Mapped[int] = mapped_column(Integer, nullable=False, default=6)
    period_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    last_accepted_counter: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), nullable=True
    )
    recovery_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pending_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    enrolled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class UserMfaRecoveryCode(Base):
    """One-way HMAC-SHA256 hashed single-use MFA recovery code ledger (P0-B WP-4)."""

    __tablename__ = "user_mfa_recovery_codes"
    __table_args__ = (
        UniqueConstraint(
            "authenticator_id",
            "code_hmac",
            name="uq_user_mfa_recovery_auth_hmac",
        ),
        CheckConstraint(
            "length(code_hmac) = 64 AND generation_no >= 1",
            name="ck_user_mfa_recovery_hmac_gen",
        ),
        Index(
            "ix_user_mfa_recovery_user_active",
            "organisation_id",
            "user_id",
            "consumed_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    authenticator_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("user_mfa_authenticators.id", ondelete="CASCADE"),
        nullable=False,
    )
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    generation_no: Mapped[int] = mapped_column(Integer, nullable=False)
    code_hmac: Mapped[str] = mapped_column(String(64), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MfaLoginChallenge(Base):
    """Short-lived pre-session MFA challenge ledger storing only 64-hex HMAC digests (P0-B WP-4).

    Strictly isolated from `user_sessions`: possessing a challenge token never grants
    authenticated access to any workspace, project, document, delivery, or admin API.
    """

    __tablename__ = "mfa_login_challenges"
    __table_args__ = (
        UniqueConstraint("challenge_hmac", name="uq_mfa_login_challenges_hmac"),
        CheckConstraint(
            "length(challenge_hmac) = 64",
            name="ck_mfa_login_challenges_hmac_len",
        ),
        CheckConstraint(
            "challenge_purpose IN ('mfa_verify', 'mfa_enroll')",
            name="ck_mfa_login_challenges_purpose",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1",
            name="ck_mfa_login_challenges_attempts",
        ),
        CheckConstraint(
            "requested_ip_hmac IS NULL OR length(requested_ip_hmac) = 64",
            name="ck_mfa_login_challenges_ip_hmac_len",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_mfa_login_challenges_expiry_order",
        ),
        Index(
            "ix_mfa_challenges_org_user_open",
            "organisation_id",
            "user_id",
            "consumed_at",
            "revoked_at",
            "expires_at",
        ),
        Index("ix_mfa_challenges_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    challenge_hmac: Mapped[str] = mapped_column(String(64), nullable=False)
    challenge_purpose: Mapped[str] = mapped_column(String(24), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    requested_ip_hmac: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_masked: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    user_agent_summary: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    consumed_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MfaStepUpGrant(Base):
    """Short-lived session/user/org-bound step-up authorization grant (P0-B WP-4)."""

    __tablename__ = "mfa_step_up_grants"
    __table_args__ = (
        UniqueConstraint("token_hmac", name="uq_mfa_step_up_grants_hmac"),
        CheckConstraint(
            "length(token_hmac) = 64",
            name="ck_mfa_step_up_grants_hmac_len",
        ),
        CheckConstraint(
            "verified_method IN ('password', 'totp', 'recovery_code', "
            "'password_and_totp', 'password_and_recovery_code')",
            name="ck_mfa_step_up_grants_method",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_mfa_step_up_grants_expiry_order",
        ),
        Index(
            "ix_mfa_step_up_session_open",
            "session_id",
            "consumed_at",
            "revoked_at",
            "expires_at",
        ),
        Index(
            "ix_mfa_step_up_org_user_open",
            "organisation_id",
            "user_id",
            "consumed_at",
            "revoked_at",
        ),
        Index("ix_mfa_step_up_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("user_sessions.id", ondelete="CASCADE"), nullable=False
    )
    token_hmac: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[str] = mapped_column(String(64), nullable=False, default="account_security")
    verified_method: Mapped[str] = mapped_column(String(32), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MfaRateLimitBucket(Base):
    """Database-backed atomic MFA verification & step-up rate-limit buckets (P0-B WP-4)."""

    __tablename__ = "mfa_rate_limit_buckets"
    __table_args__ = (
        UniqueConstraint("scope", "bucket_key", name="uq_mfa_rl_buckets_scope_key"),
        CheckConstraint(
            "scope IN ('challenge_ip', 'challenge_user_ip', 'stepup_user', 'stepup_ip')",
            name="ck_mfa_rl_buckets_scope",
        ),
        CheckConstraint(
            "length(bucket_key) = 64",
            name="ck_mfa_rl_buckets_key_len",
        ),
        CheckConstraint(
            "attempt_count >= 0 AND blocked_count >= 0",
            name="ck_mfa_rl_buckets_non_negative",
        ),
        Index("ix_mfa_rl_buckets_expires_at", "expires_at"),
        Index("ix_mfa_rl_buckets_cooldown_until", "cooldown_until"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    scope: Mapped[str] = mapped_column(String(24), nullable=False)
    bucket_key: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cooldown_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_blocked_audit_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class TranslationMemory(Base):
    __tablename__ = "translation_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    target_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    is_writable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Termbase(Base):
    __tablename__ = "termbases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','active','in_review','qa','completed','archived')",
            name="ck_projects_status",
        ),
        CheckConstraint("source_locale <> '' AND target_locale <> ''", name="ck_projects_locales_nonempty"),
        Index("ix_projects_org_status", "organisation_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    client_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    domain: Mapped[str] = mapped_column(String(128), nullable=False, default="general")
    source_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    target_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    segmentation_profile_version: Mapped[str] = mapped_column(
        String(64), nullable=False, default="srx-default-v1"
    )
    primary_tm_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("translation_memories.id", ondelete="SET NULL"), nullable=True
    )
    primary_termbase_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("termbases.id", ondelete="SET NULL"), nullable=True
    )
    project_manager_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    default_translator_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    default_reviewer_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    qa_settings_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # Phase 5 MT/LLM gateway project configuration (provider_id/model_id/enabled) —
    # never contains provider secrets (those live in environment configuration only).
    mt_settings_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Phase 21 — optional project quality policy. ``None`` means "no policy", which is exactly the
    #: pre-Phase-21 behaviour: client visibility of quality summaries stays off until explicitly enabled.
    quality_settings_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProjectTmBinding(Base):
    """Ordered Multi-TM cascade binding for a project (Primary writable + Reference TMs with penalties)."""

    __tablename__ = "project_tm_bindings"
    __table_args__ = (
        CheckConstraint("priority >= 1", name="ck_proj_tm_binding_priority_pos"),
        CheckConstraint("penalty >= 0 AND penalty <= 30", name="ck_proj_tm_binding_penalty_range"),
        UniqueConstraint("project_id", "tm_id", name="uq_proj_tm_binding"),
        Index("ix_proj_tm_bindings_project_prio", "project_id", "priority"),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True, default=new_uuid)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    tm_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("translation_memories.id", ondelete="CASCADE"), nullable=False
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_writable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    penalty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProjectTermbaseBinding(Base):
    """Ordered Multi-Termbase cascade binding for a project."""

    __tablename__ = "project_termbase_bindings"
    __table_args__ = (
        CheckConstraint("priority >= 1", name="ck_proj_tb_binding_priority_pos"),
        UniqueConstraint("project_id", "termbase_id", name="uq_proj_tb_binding"),
        Index("ix_proj_tb_bindings_project_prio", "project_id", "priority"),
    )

    id: Mapped[str] = mapped_column(String(48), primary_key=True, default=new_uuid)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    termbase_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("termbases.id", ondelete="CASCADE"), nullable=False
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('source','skeleton','preview','export','xliff_export','report','tm_import','term_import','delivery_package','delivery_manifest','delivery_support','delivery_attestation')",
            name="ck_artifacts_kind",
        ),
        CheckConstraint(
            "lifecycle_state IN ('quarantined','stored','rejected','archived')",
            name="ck_artifacts_lifecycle",
        ),
        CheckConstraint("size_bytes >= 0", name="ck_artifacts_size_nonneg"),
        UniqueConstraint("organisation_id", "object_key", name="uq_artifacts_org_object_key"),
        Index("ix_artifacts_org_sha256", "organisation_id", "sha256"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), nullable=False)
    media_type: Mapped[str] = mapped_column(String(160), nullable=False, default="application/octet-stream")
    lifecycle_state: Mapped[str] = mapped_column(String(32), nullable=False, default="stored")
    inline_blob: Mapped[bytes | None] = deferred(mapped_column(LargeBinary, nullable=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class SourceFileVersion(Base):
    __tablename__ = "source_file_versions"
    __table_args__ = (
        CheckConstraint(
            "state IN ('uploaded','parsing','ready','failed','superseded')",
            name="ck_sfv_state",
        ),
        UniqueConstraint("project_id", "version_number", "logical_filename", name="uq_sfv_project_file_version"),
        Index("ix_sfv_project_state", "project_id", "state"),
        Index("ix_sfv_org_state_updated", "organisation_id", "state", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    source_artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=False
    )
    logical_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    detected_format: Mapped[str] = mapped_column(String(64), nullable=False)
    filter_id: Mapped[str] = mapped_column(String(64), nullable=False)
    filter_version: Mapped[str] = mapped_column(String(32), nullable=False)
    extraction_options_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    segmentation_profile_version: Mapped[str] = mapped_column(String(64), nullable=False)
    source_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    target_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="uploaded")
    workflow_status: Mapped[str] = mapped_column(String(32), nullable=False, default="in_translation")
    assigned_translator_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_reviewer_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_decision_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    approved_revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approved_content_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    approved_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DocumentModel(Base):
    __tablename__ = "document_models"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    source_file_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_file_versions.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    skeleton_artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True
    )
    format: Mapped[str] = mapped_column(String(64), nullable=False)
    part_inventory_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    warnings_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    stats_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DocumentNode(Base):
    __tablename__ = "document_nodes"
    __table_args__ = (
        UniqueConstraint("document_id", "order_index", name="uq_doc_nodes_order"),
        Index("ix_doc_nodes_doc_part", "document_id", "part_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("document_nodes.id", ondelete="CASCADE"), nullable=True
    )
    node_type: Mapped[str] = mapped_column(String(64), nullable=False)
    story_kind: Mapped[str] = mapped_column(String(64), nullable=False, default="body")
    part_name: Mapped[str] = mapped_column(String(255), nullable=False)
    structural_path: Mapped[str] = mapped_column(String(512), nullable=False)
    breadcrumb: Mapped[str] = mapped_column(String(512), nullable=False)
    locator_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    translatable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Segment(Base):
    __tablename__ = "segments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('untranslated','draft','translated','confirmed','reviewed','locked')",
            name="ck_segments_status",
        ),
        CheckConstraint("ordinal >= 1", name="ck_segments_ordinal_pos"),
        CheckConstraint("current_revision_no >= 0", name="ck_segments_rev_nonneg"),
        UniqueConstraint("document_id", "natural_key", name="uq_segments_doc_natural_key"),
        UniqueConstraint("document_id", "ordinal", name="uq_segments_doc_ordinal"),
        Index("ix_segments_doc_status", "document_id", "status"),
        Index("ix_segments_doc_source_hash", "document_id", "source_hash"),
        Index("ix_segments_node_id", "node_id"),
        Index("ix_segments_project_hash", "project_id", "source_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    node_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_nodes.id", ondelete="CASCADE"), nullable=False
    )
    natural_key: Mapped[str] = mapped_column(String(64), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    ordinal_in_node: Mapped[int] = mapped_column(Integer, nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_plain: Mapped[str] = mapped_column(Text, nullable=False)
    source_norm: Mapped[str] = mapped_column(Text, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    context_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    tag_signature: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="untranslated")
    current_revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_target_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    current_target_plain: Mapped[str] = mapped_column(Text, nullable=False, default="")
    has_blocking_qa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    qa_warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    inline_tags: Mapped[list["InlineTag"]] = relationship(
        "InlineTag", back_populates="segment", cascade="all, delete-orphan", order_by="InlineTag.sequence_no"
    )
    revisions: Mapped[list["SegmentRevision"]] = relationship(
        "SegmentRevision", back_populates="segment", cascade="all, delete-orphan", order_by="SegmentRevision.revision_no"
    )
    qa_findings: Mapped[list["QaFinding"]] = relationship(
        "QaFinding", back_populates="segment", cascade="all, delete-orphan"
    )
    tracked_changes: Mapped[list["SegmentTrackedChange"]] = relationship(
        "SegmentTrackedChange",
        back_populates="segment",
        cascade="all, delete-orphan",
        order_by="SegmentTrackedChange.created_revision_no, SegmentTrackedChange.change_order",
    )


class InlineTag(Base):
    __tablename__ = "inline_tags"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('open','close','standalone','placeholder','structure')",
            name="ck_inline_tags_kind",
        ),
        UniqueConstraint("segment_id", "sequence_no", name="uq_inline_tags_seg_seq"),
        UniqueConstraint("segment_id", "tag_code", "kind", name="uq_inline_tags_code_kind"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    segment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("segments.id", ondelete="CASCADE"), nullable=False
    )
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    tag_code: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    pair_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    display_label: Mapped[str] = mapped_column(String(128), nullable=False)
    native_ref_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    protected_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    segment: Mapped["Segment"] = relationship("Segment", back_populates="inline_tags")


class SegmentRevision(Base):
    __tablename__ = "segment_revisions"
    __table_args__ = (
        CheckConstraint(
            "origin IN ('human','tm','mt','import','leverage','review_edit')",
            name="ck_seg_rev_origin",
        ),
        CheckConstraint("revision_no >= 1", name="ck_seg_rev_pos"),
        UniqueConstraint("segment_id", "revision_no", name="uq_seg_rev_no"),
        UniqueConstraint("segment_id", "idempotency_key", name="uq_seg_rev_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    segment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("segments.id", ondelete="CASCADE"), nullable=False
    )
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    based_on_revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    target_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    target_plain: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tag_snapshot_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    origin: Mapped[str] = mapped_column(String(32), nullable=False, default="human")
    author_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    segment: Mapped["Segment"] = relationship("Segment", back_populates="revisions")


class QaFinding(Base):
    __tablename__ = "qa_findings"
    __table_args__ = (
        CheckConstraint("severity IN ('error','warning','info')", name="ck_qa_severity"),
        CheckConstraint("scope IN ('segment','document','export')", name="ck_qa_scope"),
        Index("ix_qa_doc_severity", "document_id", "severity", "overridden"),
        Index("ix_qa_findings_segment_rev", "segment_id", "revision_no"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    segment_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("segments.id", ondelete="CASCADE"), nullable=True
    )
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rule_id: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    scope: Mapped[str] = mapped_column(String(16), nullable=False, default="segment")
    can_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    overridden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    overridden_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    overridden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    segment: Mapped["Segment | None"] = relationship("Segment", back_populates="qa_findings")


class TmEntry(Base):
    __tablename__ = "tm_entries"
    __table_args__ = (
        CheckConstraint("status IN ('approved','unapproved','deprecated')", name="ck_tm_entries_status"),
        Index("ix_tm_exact", "tm_id", "source_locale", "target_locale", "source_hash"),
        Index("ix_tm_context", "tm_id", "source_locale", "target_locale", "context_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tm_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("translation_memories.id", ondelete="CASCADE"), nullable=False
    )
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    source_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    target_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    target_text: Mapped[str] = mapped_column(Text, nullable=False)
    source_plain: Mapped[str] = mapped_column(Text, nullable=False)
    target_plain: Mapped[str] = mapped_column(Text, nullable=False)
    source_norm: Mapped[str] = mapped_column(Text, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    context_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tag_signature: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="approved")
    origin: Mapped[str] = mapped_column(String(32), nullable=False, default="human")
    provenance_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class TermConcept(Base):
    __tablename__ = "term_concepts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    termbase_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("termbases.id", ondelete="CASCADE"), nullable=False
    )
    domain: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    definition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    terms: Mapped[list["Term"]] = relationship(
        "Term", back_populates="concept", cascade="all, delete-orphan"
    )


class Term(Base):
    __tablename__ = "terms"
    __table_args__ = (
        CheckConstraint("status IN ('preferred','admitted','forbidden')", name="ck_terms_status"),
        Index("ix_terms_tb_locale_norm", "termbase_id", "locale", "term_norm"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    concept_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("term_concepts.id", ondelete="CASCADE"), nullable=False
    )
    termbase_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("termbases.id", ondelete="CASCADE"), nullable=False
    )
    locale: Mapped[str] = mapped_column(String(32), nullable=False)
    term_text: Mapped[str] = mapped_column(String(512), nullable=False)
    term_norm: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="preferred")
    part_of_speech: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    concept: Mapped["TermConcept"] = relationship("TermConcept", back_populates="terms")


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        CheckConstraint(
            "job_type IN ('ingest','export_docx','export_document','export_xlsx','export_pptx','export_html','export_xml','export_md','export_json','export_pdf_translated_docx','export_idml','export_xliff','tm_import','term_import','render_preview','pdf_ocr_reprocess')",
            name="ck_jobs_type",
        ),
        CheckConstraint(
            "state IN ('queued','running','succeeded','failed_retryable','failed_final')",
            name="ck_jobs_state",
        ),
        UniqueConstraint("organisation_id", "idempotency_key", name="uq_jobs_org_idempotency"),
        Index("ix_jobs_project_created", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    source_file_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_file_versions.id", ondelete="SET NULL"), nullable=True
    )
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    current_stage: Mapped[str] = mapped_column(String(64), nullable=False, default="upload_stream")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    input_artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True
    )
    output_artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    diagnostics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_project_created", "project_id", "created_at"),
        Index("ix_audit_org_created", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class MtUsageEvent(Base):
    """Phase 5 MT/LLM gateway usage & attribution record (one row per provider request).

    Privacy invariant: never stores source/target text, prompts, provider payloads,
    credentials, or authorization headers — only metadata, counts and outcomes.
    """

    __tablename__ = "mt_usage_events"
    __table_args__ = (
        CheckConstraint(
            "request_kind IN ('single','batch')",
            name="ck_mt_usage_request_kind",
        ),
        CheckConstraint(
            "status IN ('succeeded','failed')",
            name="ck_mt_usage_status",
        ),
        CheckConstraint(
            "segment_count >= 0 AND char_count >= 0 AND provider_calls >= 0",
            name="ck_mt_usage_counts_nonneg",
        ),
        Index("ix_mt_usage_org_created", "organisation_id", "created_at"),
        Index("ix_mt_usage_project_created", "project_id", "created_at"),
        Index("ix_mt_usage_correlation", "correlation_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="SET NULL"), nullable=True
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_id: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    target_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    request_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    segment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Provider invocation groups charged to the org rate limit (0 = cache hit / no call).
    provider_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fallback_from: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class SegmentComment(Base):
    __tablename__ = "segment_comments"
    __table_args__ = (
        CheckConstraint(
            "comment_kind IN ('comment','issue','review_feedback','return_for_correction')",
            name="ck_seg_comments_kind",
        ),
        Index("ix_seg_comments_doc", "document_id", "resolved"),
        Index("ix_seg_comments_seg", "segment_id", "created_at"),
        Index("ix_seg_comments_parent", "parent_comment_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    segment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("segments.id", ondelete="CASCADE"), nullable=False
    )
    parent_comment_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("segment_comments.id", ondelete="CASCADE"), nullable=True
    )
    author_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    comment_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="comment")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    mentioned_user_ids_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    resolved_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reopened_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ExportDelivery(Base):
    __tablename__ = "export_deliveries"
    __table_args__ = (
        CheckConstraint(
            "export_format IN ('docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx','pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf','xliff21','xliff22','android_resources','apple_strings','apple_stringsdict','xcstrings')",
            name="ck_deliveries_format",
        ),
        Index("ix_deliveries_project_created", "project_id", "created_at"),
        Index("ix_deliveries_doc_created", "document_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    source_file_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_file_versions.id", ondelete="CASCADE"), nullable=False
    )
    artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=False
    )
    export_format: Mapped[str] = mapped_column(String(32), nullable=False)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), nullable=False, default=0)
    exported_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    qa_errors_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    qa_warnings_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    validation_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_recipient", "recipient_user_id", "is_read", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    recipient_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False, default="workflow")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    link_path: Mapped[str] = mapped_column(String(512), nullable=False, default="/dashboard")
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Phase 19 — delivery category (`workflow_assignment`, `sla_overdue`, …). ``NULL`` on every
    #: pre-Phase-19 row means "derive it from :attr:`kind`", so an existing notification keeps exactly
    #: the meaning it had (see ``app.domain.notification_channels``).
    category: Mapped[str | None] = mapped_column(String(48), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class SegmentTrackedChange(Base):
    __tablename__ = "segment_tracked_changes"
    __table_args__ = (
        CheckConstraint(
            "change_type IN ('insert','delete','replace')",
            name="ck_seg_tc_type",
        ),
        CheckConstraint(
            "status IN ('pending','accepted','rejected')",
            name="ck_seg_tc_status",
        ),
        CheckConstraint(
            "base_revision_no >= 0 AND created_revision_no >= 1",
            name="ck_seg_tc_rev_nonneg",
        ),
        Index("ix_seg_tc_doc_status", "document_id", "status"),
        Index("ix_seg_tc_seg_status", "segment_id", "status", "change_order"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    segment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("segments.id", ondelete="CASCADE"), nullable=False
    )
    base_revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    created_revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    resolved_revision_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    change_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    change_type: Mapped[str] = mapped_column(String(16), nullable=False)
    before_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    after_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    before_plain: Mapped[str] = mapped_column(Text, nullable=False, default="")
    after_plain: Mapped[str] = mapped_column(Text, nullable=False, default="")
    context_before: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    context_after: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    current_token_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_token_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    contains_tags: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    author_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    resolved_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    segment: Mapped["Segment"] = relationship("Segment", back_populates="tracked_changes")


class DocumentReviewDecision(Base):
    __tablename__ = "document_review_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('approved','rejected','returned_for_revision')",
            name="ck_doc_rev_dec_kind",
        ),
        Index("ix_doc_rev_dec_doc_created", "document_id", "created_at"),
        Index("ix_doc_rev_dec_org_created", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    source_file_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_file_versions.id", ondelete="CASCADE"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    from_workflow_status: Mapped[str] = mapped_column(String(32), nullable=False)
    to_workflow_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    blocking_qa_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overridden_qa_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pending_tracked_changes_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_segments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reviewed_segments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approved_revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProjectClientMembership(Base):
    """Project-level authorization granting a client portal account access to project deliveries."""

    __tablename__ = "project_client_memberships"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_proj_client_member"),
        Index("ix_proj_client_user", "user_id", "organisation_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    can_acknowledge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    granted_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DeliveryPackage(Base):
    """Controlled single-document or bulk client delivery package with revision lineage."""

    __tablename__ = "delivery_packages"
    __table_args__ = (
        CheckConstraint(
            "status IN ('prepared','ready','delivered','acknowledged','revised')",
            name="ck_delivery_pkg_status",
        ),
        CheckConstraint("revision_number >= 1", name="ck_delivery_pkg_rev_pos"),
        UniqueConstraint("organisation_id", "delivery_ref", name="uq_delivery_pkg_org_ref"),
        Index("ix_delivery_pkg_org_status_created", "organisation_id", "status", "prepared_at"),
        Index("ix_delivery_pkg_proj_created", "project_id", "prepared_at"),
        Index("ix_delivery_pkg_recipient", "recipient_user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    delivery_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="prepared")
    source_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    target_locale: Mapped[str] = mapped_column(String(32), nullable=False)
    client_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    recipient_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    recipient_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    recipient_organisation: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    delivery_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    internal_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    include_xliff: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    package_artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True
    )
    manifest_artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True
    )
    # Phase 16: the immutable, signed attestation for this exact package contents. NULL for
    # packages built without a signing key (or before Phase 16) — rendered as "unsigned", never
    # as "verified".
    attestation_artifact_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "artifacts.id",
            ondelete="SET NULL",
            name="fk_delivery_pkg_attestation_artifact",
        ),
        nullable=True,
    )
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    package_filename: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    package_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    package_size_bytes: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), nullable=False, default=0
    )
    document_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_words: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    supersedes_package_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("delivery_packages.id", ondelete="SET NULL"), nullable=True
    )
    superseded_by_package_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("delivery_packages.id", ondelete="SET NULL"), nullable=True
    )
    revision_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    prepared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ready_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    acknowledged_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    acknowledgement_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    revised_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    items: Mapped[list["DeliveryPackageItem"]] = relationship(
        "DeliveryPackageItem",
        back_populates="package",
        cascade="all, delete-orphan",
    )
    events: Mapped[list["DeliveryLifecycleEvent"]] = relationship(
        "DeliveryLifecycleEvent",
        back_populates="package",
        cascade="all, delete-orphan",
    )


class DeliveryPackageItem(Base):
    """Exact approved document revision or supporting file bundled inside a DeliveryPackage."""

    __tablename__ = "delivery_package_items"
    __table_args__ = (
        CheckConstraint(
            "item_kind IN ('deliverable','xliff','supporting')",
            name="ck_delivery_item_kind",
        ),
        Index("ix_delivery_items_pkg", "package_id", "item_kind"),
        Index("ix_delivery_items_doc", "document_id", "created_at"),
        Index("ix_delivery_items_artifact", "artifact_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    package_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("delivery_packages.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    item_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="deliverable")
    document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="SET NULL"), nullable=True
    )
    source_file_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_file_versions.id", ondelete="SET NULL"), nullable=True
    )
    approval_decision_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("document_review_decisions.id", ondelete="SET NULL"), nullable=True
    )
    export_delivery_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("export_deliveries.id", ondelete="SET NULL"), nullable=True
    )
    artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="CASCADE"), nullable=False
    )
    logical_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    deliverable_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    archive_member_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_format: Mapped[str] = mapped_column(String(32), nullable=False)
    source_locale: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    target_locale: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    approved_revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approved_content_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    segment_revisions_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    approved_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_by_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_segments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_words: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), nullable=False, default=0
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    package: Mapped["DeliveryPackage"] = relationship("DeliveryPackage", back_populates="items")


class DeliveryLifecycleEvent(Base):
    """Immutable delivery package and document lifecycle audit event."""

    __tablename__ = "delivery_lifecycle_events"
    __table_args__ = (
        Index("ix_dlv_events_pkg_created", "package_id", "created_at"),
        Index("ix_dlv_events_doc_created", "document_id", "created_at"),
        Index("ix_dlv_events_org_created", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    package_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("delivery_packages.id", ondelete="CASCADE"), nullable=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=True
    )
    source_file_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_file_versions.id", ondelete="CASCADE"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    from_state: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    to_state: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    client_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    package: Mapped["DeliveryPackage | None"] = relationship("DeliveryPackage", back_populates="events")


class VisualPreviewRender(Base):
    """Tier-2 visual layout preview render record backed by ProcessingJob and ArtifactStore."""

    __tablename__ = "visual_preview_renders"
    __table_args__ = (
        CheckConstraint("render_mode IN ('target','source')", name="ck_vp_renders_mode"),
        CheckConstraint(
            "support_status IN ('supported_native','supported_via_adapter')",
            name="ck_vp_renders_support_status",
        ),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name="ck_vp_renders_status",
        ),
        CheckConstraint("dpi >= 72 AND dpi <= 300", name="ck_vp_renders_dpi"),
        CheckConstraint("page_count >= 0", name="ck_vp_renders_page_count"),
        Index("ix_vp_renders_doc_mode_created", "document_id", "render_mode", "created_at"),
        Index("ix_vp_renders_status_created", "status", "created_at"),
        Index("ix_vp_renders_org_created", "organisation_id", "created_at"),
        Index("ix_vp_renders_pdf_artifact", "pdf_artifact_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    source_file_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_file_versions.id", ondelete="CASCADE"), nullable=False
    )
    processing_job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    requested_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    render_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="target")
    source_format: Mapped[str] = mapped_column(String(32), nullable=False)
    support_status: Mapped[str] = mapped_column(String(32), nullable=False)
    adapter_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_watermark_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_candidate_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    dpi: Mapped[int] = mapped_column(Integer, nullable=False, default=144)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pdf_artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    retryable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    warnings_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    font_telemetry_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    environment_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    diagnostics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    pages: Mapped[list["VisualPreviewPage"]] = relationship(
        "VisualPreviewPage",
        back_populates="render",
        cascade="all, delete-orphan",
        order_by="VisualPreviewPage.page_number",
    )


class VisualPreviewPage(Base):
    """Ordered rasterized PNG page belonging to a VisualPreviewRender."""

    __tablename__ = "visual_preview_pages"
    __table_args__ = (
        CheckConstraint("page_number >= 1", name="ck_vp_pages_number_pos"),
        CheckConstraint("width_px >= 1", name="ck_vp_pages_width_pos"),
        CheckConstraint("height_px >= 1", name="ck_vp_pages_height_pos"),
        CheckConstraint("size_bytes >= 0", name="ck_vp_pages_size_nonneg"),
        UniqueConstraint("render_id", "page_number", name="uq_vp_pages_render_number"),
        Index("ix_vp_pages_image_artifact", "image_artifact_id"),
        Index("ix_vp_pages_org_render", "organisation_id", "render_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    render_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("visual_preview_renders.id", ondelete="CASCADE"), nullable=False
    )
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    image_artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=False
    )
    width_px: Mapped[int] = mapped_column(Integer, nullable=False)
    height_px: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), nullable=False, default=0
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    render: Mapped["VisualPreviewRender"] = relationship("VisualPreviewRender", back_populates="pages")


class PdfDocumentPage(Base):
    """Per-page PDF inventory, geometry, provenance, OCR confidence, and source preview metadata (Phase 4).

    Coordinate convention (`coord_origin = 'top_left_pt'`):
    - `width_pt`, `height_pt` are upright page dimensions in PDF points (`1 pt = 1/72 inch`)
      after applying `rotation_deg` (`0`, `90`, `180`, `270`).
    - Every block/line/word `bbox` inside `blocks_json` is `[x0, top, x1, bottom]` in PDF points
      measured from the top-left corner `(0, 0)` of the upright page (`x0 <= x1`, `top <= bottom`).
    """

    __tablename__ = "pdf_document_pages"
    __table_args__ = (
        CheckConstraint("page_index >= 0", name="ck_pdf_pages_index_nonneg"),
        CheckConstraint("page_number >= 1", name="ck_pdf_pages_number_pos"),
        CheckConstraint("width_pt > 0 AND height_pt > 0", name="ck_pdf_pages_dims_pos"),
        CheckConstraint("rotation_deg IN (0, 90, 180, 270)", name="ck_pdf_pages_rotation"),
        CheckConstraint(
            "extraction_method IN ('native','ocr','hybrid','unreadable')",
            name="ck_pdf_pages_method",
        ),
        CheckConstraint(
            "extraction_status IN ('ready','low_confidence','ocr_required_unavailable','unreadable','failed')",
            name="ck_pdf_pages_status",
        ),
        CheckConstraint(
            "image_count >= 0 AND native_char_count >= 0 AND ocr_char_count >= 0 "
            "AND extracted_block_count >= 0 AND extracted_segment_count >= 0",
            name="ck_pdf_pages_counts_nonneg",
        ),
        CheckConstraint(
            "(ocr_confidence_mean IS NULL OR (ocr_confidence_mean >= 0.0 AND ocr_confidence_mean <= 100.0)) "
            "AND (ocr_confidence_min IS NULL OR (ocr_confidence_min >= 0.0 AND ocr_confidence_min <= 100.0))",
            name="ck_pdf_pages_ocr_conf_range",
        ),
        UniqueConstraint("document_id", "page_number", name="uq_pdf_pages_doc_number"),
        UniqueConstraint("document_id", "page_index", name="uq_pdf_pages_doc_index"),
        Index("ix_pdf_pages_org_doc", "organisation_id", "document_id"),
        Index("ix_pdf_pages_sfv", "source_file_version_id"),
        Index("ix_pdf_pages_preview_artifact", "preview_image_artifact_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    source_file_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_file_versions.id", ondelete="CASCADE"), nullable=False
    )
    source_artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=False
    )
    page_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    width_pt: Mapped[float] = mapped_column(Float, nullable=False)
    height_pt: Mapped[float] = mapped_column(Float, nullable=False)
    rotation_deg: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    coord_origin: Mapped[str] = mapped_column(String(32), nullable=False, default="top_left_pt")
    has_embedded_text: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_invisible_text_layer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_images: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    image_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    image_coverage_ratio: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    is_ocr_candidate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duplicate_layer_suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    extraction_method: Mapped[str] = mapped_column(String(24), nullable=False, default="native")
    extraction_status: Mapped[str] = mapped_column(String(32), nullable=False, default="ready")
    native_char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ocr_char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extracted_block_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extracted_segment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ocr_confidence_mean: Mapped[float | None] = mapped_column(Float, nullable=True)
    ocr_confidence_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    ocr_engine: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ocr_engine_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ocr_lang_packs: Mapped[str | None] = mapped_column(String(128), nullable=True)
    preview_image_artifact_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True
    )
    blocks_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    warnings_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    diagnostics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)





# ══════════════════════════════════════════════════════════════════════════════
# Phase 17 — enterprise workflow orchestration
#
# Eight tables, each with a single responsibility. No parallel assignment,
# approval, notification or lifecycle system is introduced:
#   * assignments point at existing `users` and stay inside one organisation;
#   * approvals remain `document_review_decisions` (a workflow stage *reads* that
#     evidence as a completion criterion, it never mints an approval);
#   * notifications remain `notifications`, audit remains `audit_events`;
#   * document lifecycle remains `source_file_versions.workflow_status`.
# ══════════════════════════════════════════════════════════════════════════════


class WorkflowSlaPolicy(Base):
    """Organisation-scoped, named SLA target used as an authoring convenience.

    A published stage definition stores the *resolved snapshot* of the target it was authored with,
    so editing a policy can never retroactively change the SLA of a historical execution.
    """

    __tablename__ = "workflow_sla_policies"
    __table_args__ = (
        UniqueConstraint("organisation_id", "policy_key", name="uq_wf_sla_org_key"),
        CheckConstraint(
            "target_minutes > 0 AND target_minutes <= 525600", name="ck_wf_sla_target_range"
        ),
        CheckConstraint(
            "warning_threshold_pct >= 1 AND warning_threshold_pct <= 99",
            name="ck_wf_sla_warning_range",
        ),
        Index("ix_wf_sla_org", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    policy_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    target_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    warning_threshold_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=75)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkflowTemplate(Base):
    """A reusable, organisation-scoped production process (container for immutable versions)."""

    __tablename__ = "workflow_templates"
    __table_args__ = (
        UniqueConstraint("organisation_id", "template_key", name="uq_wf_template_org_key"),
        CheckConstraint(
            "state IN ('active','archived')", name="ck_wf_template_state"
        ),
        Index("ix_wf_template_org_state", "organisation_id", "state", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    template_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkflowTemplateVersion(Base):
    """One immutable-once-published definition of a template.

    ``definition_json`` is the canonical, reproducible snapshot and ``definition_sha256`` its digest;
    ``workflow_stage_definitions`` is the queryable projection of the same snapshot. The service
    verifies both agree at publish time, so they cannot drift.
    """

    __tablename__ = "workflow_template_versions"
    __table_args__ = (
        UniqueConstraint("template_id", "version_number", name="uq_wf_version_number"),
        CheckConstraint("version_number >= 1", name="ck_wf_version_number_positive"),
        CheckConstraint("status IN ('draft','published','archived')", name="ck_wf_version_status"),
        CheckConstraint(
            "stage_count >= 1 AND stage_count <= 50", name="ck_wf_version_stage_count"
        ),
        Index("ix_wf_version_template_status", "template_id", "status", "version_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    template_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_templates.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    definition_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    definition_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    stage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    change_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    validation_problems_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkflowStageDefinition(Base):
    """Queryable projection of one stage of a template version (never edited once published)."""

    __tablename__ = "workflow_stage_definitions"
    __table_args__ = (
        UniqueConstraint("template_version_id", "stage_key", name="uq_wf_stage_version_key"),
        UniqueConstraint("template_version_id", "sequence", name="uq_wf_stage_version_seq"),
        CheckConstraint("sequence >= 1", name="ck_wf_stage_sequence_positive"),
        CheckConstraint(
            "completion_criteria IN ('manual','all_segments_translated','all_segments_reviewed',"
            "'no_blocking_qa','documents_approved','delivery_released')",
            name="ck_wf_stage_criteria",
        ),
        CheckConstraint(
            "stage_type IN ('preparation','translation','review','qa','approval','handover','custom')",
            name="ck_wf_stage_type",
        ),
        CheckConstraint(
            "sla_target_minutes IS NULL OR (sla_target_minutes > 0 AND sla_target_minutes <= 525600)",
            name="ck_wf_stage_sla_range",
        ),
        Index("ix_wf_stage_version_seq", "template_version_id", "sequence"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    template_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_template_versions.id", ondelete="CASCADE"), nullable=False
    )
    stage_key: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    stage_type: Mapped[str] = mapped_column(String(24), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    responsible_roles_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    predecessor_keys_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    skip_authorized_roles_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    completion_criteria: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    is_mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_skip: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sla_target_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sla_warning_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=75)
    rework_target_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkflowInstance(Base):
    """A project executing one immutable template version.

    ``revision`` is the optimistic-concurrency token: every state-changing operation must present the
    revision it read, and the guarded UPDATE fails when another actor advanced first.
    """

    __tablename__ = "workflow_instances"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active','paused','blocked','completed','cancelled')",
            name="ck_wf_instance_status",
        ),
        CheckConstraint("revision >= 1", name="ck_wf_instance_revision_positive"),
        CheckConstraint("rework_count >= 0", name="ck_wf_instance_rework_nonneg"),
        CheckConstraint("paused_total_seconds >= 0", name="ck_wf_instance_paused_nonneg"),
        Index("ix_wf_instance_org_status", "organisation_id", "status", "updated_at"),
        Index("ix_wf_instance_project", "project_id", "created_at"),
        # At most one live instance per project: two concurrent "start workflow" calls cannot both
        # win. Partial unique indexes are supported by both SQLite and PostgreSQL 16.
        Index(
            "uq_wf_instance_live_project",
            "project_id",
            unique=True,
            sqlite_where=text("status IN ('active','paused','blocked')"),
            postgresql_where=text("status IN ('active','paused','blocked')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    template_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_templates.id", ondelete="RESTRICT"), nullable=False
    )
    template_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_template_versions.id", ondelete="RESTRICT"), nullable=False
    )
    # Snapshot of the published version identity, so history is readable even if a template is
    # archived later.
    template_version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    definition_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    current_stage_key: Mapped[str] = mapped_column(String(64), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    rework_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    paused_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    blocked_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cancelled_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_total_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkflowStageExecution(Base):
    """One attempt at one stage of one instance (``attempt`` increments on every rework return)."""

    __tablename__ = "workflow_stage_executions"
    __table_args__ = (
        UniqueConstraint("instance_id", "stage_key", "attempt", name="uq_wf_execution_attempt"),
        CheckConstraint("attempt >= 1", name="ck_wf_execution_attempt_positive"),
        CheckConstraint(
            "status IN ('pending','active','completed','skipped','returned')",
            name="ck_wf_execution_status",
        ),
        CheckConstraint("paused_seconds >= 0", name="ck_wf_execution_paused_nonneg"),
        CheckConstraint("override_count >= 0", name="ck_wf_execution_override_nonneg"),
        Index("ix_wf_execution_instance", "instance_id", "stage_key", "attempt"),
        Index("ix_wf_execution_assignee", "organisation_id", "assignee_id", "status"),
        Index("ix_wf_execution_due", "organisation_id", "status", "due_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_instances.id", ondelete="CASCADE"), nullable=False
    )
    stage_key: Mapped[str] = mapped_column(String(64), nullable=False)
    stage_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    assignee_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    entered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sla_target_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sla_warning_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=75)
    paused_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    override_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Phase 18 SLA snapshot. All nullable: `NULL` means "wall clock", which is exactly the Phase 17
    # semantics, so every pre-Phase-18 row keeps its original arithmetic without a backfill.
    sla_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sla_calendar_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sla_calendar_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sla_calendar_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sla_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sla_warning_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Business-time pause credit accumulated at resume/block/cancel, measured against the pinned
    # calendar version. Deliberately separate from ``paused_seconds`` (the Phase 17 wall-clock total):
    # crediting wall-clock seconds against a business-time budget would count weekends as work.
    sla_paused_business_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    skipped_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    skip_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    returned_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    return_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkflowTransition(Base):
    """Append-only provenance for every state change of a workflow instance or its stages.

    Nothing in the platform updates or deletes these rows: `workflow.audit` exists to answer "who
    moved this, when, and why" for a run that may be years old.
    """

    __tablename__ = "workflow_transitions"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('advance','return','skip','pause','resume','block','cancel','assign',"
            "'reassign','unassign','sod_override','sla_override')",
            name="ck_wf_transition_kind",
        ),
        Index("ix_wf_transition_instance", "instance_id", "created_at"),
        Index("ix_wf_transition_org_created", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_instances.id", ondelete="CASCADE"), nullable=False
    )
    stage_execution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("workflow_stage_executions.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    from_stage_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_stage_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    from_status: Mapped[str] = mapped_column(String(24), nullable=False, default="")
    to_status: Mapped[str] = mapped_column(String(24), nullable=False, default="")
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    instance_revision_before: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    instance_revision_after: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class WorkflowAssignmentHistory(Base):
    """Append-only assignment/reassignment trail, with the required reason for every change."""

    __tablename__ = "workflow_assignment_history"
    __table_args__ = (
        CheckConstraint(
            "action IN ('assign','reassign','unassign')", name="ck_wf_assignment_action"
        ),
        Index("ix_wf_assignment_instance", "instance_id", "created_at"),
        Index("ix_wf_assignment_org_created", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_instances.id", ondelete="CASCADE"), nullable=False
    )
    stage_execution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_stage_executions.id", ondelete="CASCADE"), nullable=False
    )
    stage_key: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_assignee_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assignee_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


# ══════════════════════════════════════════════════════════════════════════════
# Phase 18 — business calendars, escalation governance and durable SLA evaluation
#
# Every table below is organisation-scoped. None of them is written by a workflow transition: the
# SLA layer *reads* workflow state and writes only SLA/notification/audit rows, so it can never move
# a project forward, approve a document or bypass a gate.
# ══════════════════════════════════════════════════════════════════════════════


class BusinessCalendar(Base):
    """Org-scoped calendar container; the arithmetic lives in an immutable published *version*."""

    __tablename__ = "business_calendars"
    __table_args__ = (
        UniqueConstraint("organisation_id", "calendar_key", name="uq_biz_calendar_org_key"),
        CheckConstraint("state IN ('active','archived')", name="ck_biz_calendar_state"),
        CheckConstraint("revision >= 1", name="ck_biz_calendar_revision"),
        Index("ix_biz_calendar_org_state", "organisation_id", "state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    calendar_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    is_org_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Deliberately a plain column rather than a foreign key: the calendar and its current version
    # reference each other, and a cyclic FK would make deletion/teardown order-dependent for no gain.
    # Referential integrity for the *version* is enforced by the version table's own FK to the
    # calendar, and a published version is never deleted while a stage pins it (downgrade refuses).
    current_published_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class BusinessCalendarVersion(Base):
    """A calendar definition version. Immutable once published (enforced by the service layer)."""

    __tablename__ = "business_calendar_versions"
    __table_args__ = (
        UniqueConstraint("calendar_id", "version_number", name="uq_biz_calendar_version_number"),
        CheckConstraint("version_number >= 1", name="ck_biz_calendar_version_positive"),
        CheckConstraint(
            "status IN ('draft','published','archived')", name="ck_biz_calendar_version_status"
        ),
        Index("ix_biz_calendar_version_calendar", "calendar_id", "status"),
        Index("ix_biz_calendar_version_org", "organisation_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    calendar_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business_calendars.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    definition_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    change_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    validation_problems_json: Mapped[list[Any]] = mapped_column(
        JSON, nullable=False, default=list
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class BusinessCalendarInterval(Base):
    """Queryable projection of one working window of a calendar version (weekday local minutes)."""

    __tablename__ = "business_calendar_intervals"
    __table_args__ = (
        UniqueConstraint(
            "calendar_version_id", "weekday", "start_minute", name="uq_biz_calendar_interval"
        ),
        CheckConstraint("weekday >= 0 AND weekday <= 6", name="ck_biz_calendar_weekday"),
        CheckConstraint(
            "start_minute >= 0 AND end_minute <= 1440 AND end_minute > start_minute",
            name="ck_biz_calendar_interval_range",
        ),
        Index("ix_biz_calendar_interval_version", "calendar_version_id", "weekday"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    calendar_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business_calendar_versions.id", ondelete="CASCADE"), nullable=False
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    start_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    end_minute: Mapped[int] = mapped_column(Integer, nullable=False)


class BusinessCalendarHoliday(Base):
    """A full non-working local date for a calendar version."""

    __tablename__ = "business_calendar_holidays"
    __table_args__ = (
        UniqueConstraint(
            "calendar_version_id", "holiday_date", name="uq_biz_calendar_holiday_date"
        ),
        Index("ix_biz_calendar_holiday_version", "calendar_version_id", "holiday_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    calendar_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business_calendar_versions.id", ondelete="CASCADE"), nullable=False
    )
    holiday_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")


class BusinessCalendarWorkingException(Base):
    """A date-specific working window that overrides the weekday pattern (e.g. a worked Saturday)."""

    __tablename__ = "business_calendar_working_exceptions"
    __table_args__ = (
        UniqueConstraint(
            "calendar_version_id",
            "exception_date",
            "start_minute",
            name="uq_biz_calendar_exception_window",
        ),
        CheckConstraint(
            "start_minute >= 0 AND end_minute <= 1440 AND end_minute > start_minute",
            name="ck_biz_calendar_exception_range",
        ),
        Index("ix_biz_calendar_exception_version", "calendar_version_id", "exception_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    calendar_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business_calendar_versions.id", ondelete="CASCADE"), nullable=False
    )
    exception_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    start_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    end_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")


class WorkflowTemplateCalendar(Base):
    """Binds a published calendar version to one workflow template (org default is the fallback)."""

    __tablename__ = "workflow_template_calendars"
    __table_args__ = (
        UniqueConstraint("organisation_id", "template_id", name="uq_wf_template_calendar"),
        Index("ix_wf_template_calendar_org", "organisation_id", "calendar_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    template_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_templates.id", ondelete="CASCADE"), nullable=False
    )
    calendar_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business_calendars.id", ondelete="CASCADE"), nullable=False
    )
    calendar_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("business_calendar_versions.id", ondelete="RESTRICT"), nullable=False
    )
    assigned_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class EscalationPolicy(Base):
    """Org-scoped escalation policy container; rules live in an immutable published version."""

    __tablename__ = "escalation_policies"
    __table_args__ = (
        UniqueConstraint("organisation_id", "policy_key", name="uq_escalation_policy_org_key"),
        CheckConstraint("state IN ('active','archived')", name="ck_escalation_policy_state"),
        CheckConstraint("revision >= 1", name="ck_escalation_policy_revision"),
        Index("ix_escalation_policy_org_state", "organisation_id", "state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    policy_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    is_org_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    current_published_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class EscalationPolicyVersion(Base):
    """Immutable published escalation rules (canonical JSON + digest, like the workflow templates)."""

    __tablename__ = "escalation_policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_id", "version_number", name="uq_escalation_version_number"),
        CheckConstraint("version_number >= 1", name="ck_escalation_version_positive"),
        CheckConstraint(
            "status IN ('draft','published','archived')", name="ck_escalation_version_status"
        ),
        Index("ix_escalation_version_policy", "policy_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    policy_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("escalation_policies.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    definition_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    change_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    validation_problems_json: Mapped[list[Any]] = mapped_column(
        JSON, nullable=False, default=list
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class SlaEvaluationRun(Base):
    """One invocation of the run-once SLA scheduler (durable worker health + truthful counters)."""

    __tablename__ = "sla_evaluation_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running','succeeded','failed')", name="ck_sla_run_status"
        ),
        CheckConstraint(
            "mode IN ('once','loop')", name="ck_sla_run_mode"
        ),
        Index("ix_sla_run_started", "started_at"),
        Index("ix_sla_run_org_started", "organisation_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    # NULL scope means "every organisation in this database" (the normal CLI invocation); a scoped
    # run is what tests and per-tenant operations use.
    organisation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=True
    )
    worker_id: Mapped[str] = mapped_column(String(64), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="once")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    batch_size: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    max_organisations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claimed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    escalated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retried: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    closed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_class: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class SlaEvaluationLease(Base):
    """Durable per-stage monitoring lease: claim, attempt, backoff, terminal failure.

    Durable because the row *is* the state machine: a killed process leaves a lease that expires and
    becomes claimable again, with its attempt count and last error class intact.
    """

    __tablename__ = "sla_evaluation_leases"
    __table_args__ = (
        UniqueConstraint(
            "organisation_id", "stage_execution_id", name="uq_sla_lease_stage_execution"
        ),
        CheckConstraint(
            "status IN ('pending','claimed','idle','closed','failed')", name="ck_sla_lease_status"
        ),
        CheckConstraint("attempt_count >= 0", name="ck_sla_lease_attempt_nonneg"),
        Index("ix_sla_lease_due", "status", "next_check_at"),
        Index("ix_sla_lease_org_due", "organisation_id", "status", "next_check_at"),
        Index("ix_sla_lease_expiry", "status", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    stage_execution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_stage_executions.id", ondelete="CASCADE"), nullable=False
    )
    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_instances.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_check_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_sla_state: Mapped[str] = mapped_column(String(24), nullable=False, default="")
    last_error_class: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terminal_reason: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class SlaEscalationEvent(Base):
    """A governed escalation (or its acknowledgement/resolution) — append-only history.

    The unique key is the idempotency guarantee: at most one event per
    (stage execution, policy version, trigger, level), so repeated or concurrent worker runs cannot
    duplicate an alert. Because the policy *version* is part of the key, publishing a new version can
    legitimately escalate further, while editing a draft cannot re-alert.
    """

    __tablename__ = "sla_escalation_events"
    __table_args__ = (
        UniqueConstraint(
            "stage_execution_id",
            "policy_version_id",
            "trigger",
            "level",
            name="uq_sla_escalation_identity",
        ),
        CheckConstraint(
            "state IN ('open','acknowledged','resolved','suppressed')",
            name="ck_sla_escalation_state",
        ),
        CheckConstraint("level >= 1", name="ck_sla_escalation_level"),
        CheckConstraint(
            "trigger IN ('warning','overdue','overdue_extension')", name="ck_sla_escalation_trigger"
        ),
        CheckConstraint(
            "severity IN ('info','low','medium','high','critical')", name="ck_sla_escalation_severity"
        ),
        Index("ix_sla_escalation_org_open", "organisation_id", "state", "created_at"),
        Index("ix_sla_escalation_stage", "stage_execution_id", "created_at"),
        Index("ix_sla_escalation_org_severity", "organisation_id", "severity", "state"),
        Index("ix_sla_escalation_run", "evaluation_run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_instances.id", ondelete="CASCADE"), nullable=False
    )
    stage_execution_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow_stage_executions.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    stage_key: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("escalation_policies.id", ondelete="CASCADE"), nullable=False
    )
    policy_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("escalation_policy_versions.id", ondelete="RESTRICT"), nullable=False
    )
    calendar_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    trigger: Mapped[str] = mapped_column(String(24), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    recipient_strategy: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    recipients_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    notification_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Which scheduler invocation raised this alert, and which attempt of its lease it was — the
    #: last link in the provenance chain (org → instance → stage → calendar version → policy version
    #: → trigger → evaluation timestamp → worker run/attempt → result). NULL when raised outside the
    #: run-once worker (for example a test or a manual recovery).
    evaluation_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("sla_evaluation_runs.id", ondelete="SET NULL"), nullable=True
    )
    lease_attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    threshold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: How late the worker was when it noticed the threshold (bounded by the invocation interval).
    detection_lag_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    acknowledged_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    acknowledgement_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolution_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ══════════════════════════════════════════════════════════════════════════════
# Phase 19 — durable notification delivery outbox, attempt history, preferences
# ══════════════════════════════════════════════════════════════════════════════


class NotificationDelivery(Base):
    """Durable delivery intent for one `(notification, channel)` pair.

    The row is created in the **same transaction** as the in-app notification, so a committed
    notification can never lose its intended delivery and a rollback can never leave an orphan. It is
    a delivery ledger entry, not a second notification: the notification itself still lives exactly
    once in :class:`Notification`.

    ``in_app`` deliveries are complete the moment the notification is committed (the notification row
    *is* the in-app delivery); an attempt history row records that fact. ``email`` deliveries start
    ``pending`` and are moved by the run-once worker only.

    No credential, token or recipient address is ever stored here: the transport configuration lives
    in the process environment and the address is resolved from :class:`User` at delivery time, which
    also makes recipient substitution structurally impossible (the row binds a user id, not an
    address).
    """

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        UniqueConstraint("notification_id", "channel", name="uq_notification_delivery_channel"),
        UniqueConstraint(
            "organisation_id", "idempotency_key", name="uq_notification_delivery_idempotency"
        ),
        CheckConstraint(
            "channel IN ('in_app','email')", name="ck_notification_delivery_channel"
        ),
        CheckConstraint(
            "status IN ('pending','processing','delivered','retryable_failed','failed',"
            "'suppressed','unknown')",
            name="ck_notification_delivery_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_notification_delivery_attempts_nonneg"),
        CheckConstraint("max_attempts >= 0", name="ck_notification_delivery_max_attempts"),
        CheckConstraint(
            "template_version >= 1", name="ck_notification_delivery_template_version"
        ),
        Index("ix_notification_delivery_due", "status", "next_attempt_at"),
        Index(
            "ix_notification_delivery_org_due",
            "organisation_id",
            "status",
            "next_attempt_at",
        ),
        Index("ix_notification_delivery_expiry", "status", "lease_expires_at"),
        Index(
            "ix_notification_delivery_recipient",
            "organisation_id",
            "recipient_user_id",
            "channel",
        ),
        Index("ix_notification_delivery_notification", "notification_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    notification_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )
    recipient_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    #: Stable key that makes enqueueing idempotent: `(organisation_id, idempotency_key)` is unique, so
    #: replaying the same originating event cannot create a second delivery.
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    #: Which versioned, reproducible template renders this delivery. Stored (not looked up later) so a
    #: later template edit cannot change what an already-queued message says.
    template_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    template_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: ``0`` means "use the deployment policy" (``TMU_CAT_NOTIFICATION_DELIVERY_MAX_ATTEMPTS``). An
    #: authorised administrative retry raises this above ``attempt_count`` to grant a fresh budget
    #: instead of resetting the immutable attempt counter.
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    lease_owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Sanitised exception **class name only** — never a message, SMTP response or recipient address.
    last_error_class: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_message_id: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suppressed_reason: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class NotificationDeliveryAttempt(Base):
    """Immutable, append-only record of one delivery attempt.

    Never updated or deleted by the application: the service only inserts. ``(delivery_id,
    attempt_number)`` is unique, so a replayed attempt cannot be double counted. The row records the
    sanitised outcome, never the message body, the recipient address or any transport credential.
    """

    __tablename__ = "notification_delivery_attempts"
    __table_args__ = (
        UniqueConstraint("delivery_id", "attempt_number", name="uq_notification_attempt_number"),
        CheckConstraint("attempt_number >= 1", name="ck_notification_attempt_number"),
        CheckConstraint(
            # ``started`` is a write-ahead marker persisted *before* an external send, so a process
            # that dies mid-send leaves evidence; ``unknown`` records an attempt whose acceptance
            # could never be established (such a delivery is never retried automatically).
            "outcome IN ('accepted','retryable_failure','terminal_failure','suppressed',"
            "'started','unknown')",
            name="ck_notification_attempt_outcome",
        ),
        Index("ix_notification_attempt_delivery", "delivery_id"),
        Index("ix_notification_attempt_org_created", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    delivery_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("notification_deliveries.id", ondelete="CASCADE"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    error_class: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    provider_name: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    provider_message_id: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    retry_delay_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class NotificationPreference(Base):
    """Per-user delivery preferences, organisation-scoped and applied at delivery time.

    Mandatory categories (security/administrative) are *not* stored as overrides and cannot be
    disabled: :func:`app.services.notification_service.update_preferences` refuses such a request and
    the effective-preferences resolver ignores any legacy row that tries.
    """

    __tablename__ = "notification_preferences"
    __table_args__ = (
        UniqueConstraint("organisation_id", "user_id", name="uq_notification_preference_user"),
        CheckConstraint(
            "email_frequency IN ('immediate','daily_digest')",
            name="ck_notification_preference_frequency",
        ),
        CheckConstraint(
            "digest_window_seconds BETWEEN 900 AND 604800",
            name="ck_notification_preference_digest_window",
        ),
        Index("ix_notification_preference_user", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    in_app_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    email_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: ``{"<category>": {"in_app": bool, "email": bool}}`` — validated against the fixed catalogue.
    category_overrides_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    email_frequency: Mapped[str] = mapped_column(String(16), nullable=False, default="immediate")
    #: Only read for ``daily_digest``: how long a non-urgent email is held before it is batched.
    digest_window_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, default=86400
    )
    updated_by_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class NotificationDeliveryRun(Base):
    """One truthful row per run-once delivery invocation (worker health, never inferred)."""

    __tablename__ = "notification_delivery_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running','succeeded','failed')", name="ck_notification_run_status"
        ),
        Index("ix_notification_run_started", "started_at"),
        Index("ix_notification_run_org_started", "organisation_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    worker_id: Mapped[str] = mapped_column(String(64), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="once")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    #: Which transport the process actually resolved — reported so "installed" is never confused with
    #: "configured" or "invoked".
    transport_backend: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    email_configured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    batch_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claimed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    delivered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    suppressed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deferred: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retried: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Acceptance reply lost during the run (``unknown``): neither delivered nor failed, never retried
    #: automatically. Stored because a run summary that cannot represent it would be incomplete.
    unconfirmed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_class: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class OperationalJobLock(Base):
    """Compare-and-set lock row that keeps two operational cycles from overlapping.

    ``INSERT … ON CONFLICT (lock_key) DO UPDATE … WHERE expires_at <= now RETURNING lock_key`` is a
    single atomic statement on both SQLite and PostgreSQL 16, so it needs no broker and no advisory
    lock peculiarities: the row is only handed out when the previous holder's lease has expired.
    """

    __tablename__ = "operational_job_locks"
    __table_args__ = (CheckConstraint("expires_at >= acquired_at", name="ck_operational_job_lock_window"),)

    lock_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ══════════════════════════════════════════════════════════════════════════════
# Phase 20 — managed operations scheduling and run governance
# ══════════════════════════════════════════════════════════════════════════════
class OperationsSchedule(Base):
    """An administrator-owned recurring definition of *what should run, and when*.

    The row stores a cadence and an IANA timezone, never a precomputed queue of future runs: windows are
    derived on every tick (``app.domain.scheduling``), so editing a cadence cannot leave stale future
    rows behind. ``version`` increments on every administrative change, which is what lets an execution
    record say which definition it actually ran under.
    """

    __tablename__ = "operations_schedules"
    __table_args__ = (
        UniqueConstraint("organisation_id", "schedule_key", name="uq_operations_schedule_key"),
        CheckConstraint(
            "cadence IN ('interval','daily')", name="ck_operations_schedule_cadence"
        ),
        CheckConstraint(
            "catch_up_policy IN ('skip','run_once')", name="ck_operations_schedule_catchup"
        ),
        CheckConstraint(
            "interval_minutes >= 1 AND interval_minutes <= 1440",
            name="ck_operations_schedule_interval",
        ),
        CheckConstraint(
            "max_attempts >= 1 AND max_attempts <= 50", name="ck_operations_schedule_max_attempts"
        ),
        CheckConstraint("grace_seconds >= 0", name="ck_operations_schedule_grace"),
        CheckConstraint("max_catchup_hours >= 0", name="ck_operations_schedule_catchup_hours"),
        Index("ix_operations_schedule_org", "organisation_id"),
        Index("ix_operations_schedule_enabled", "organisation_id", "enabled"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    schedule_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cadence: Mapped[str] = mapped_column(String(16), nullable=False, default="interval")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    daily_at: Mapped[str] = mapped_column(String(8), nullable=False, default="06:00")
    #: CSV of 0-6 (Mon-Sun). Empty means "every day" for a daily cadence.
    weekdays: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    anchor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    catch_up_policy: Mapped[str] = mapped_column(String(16), nullable=False, default="skip")
    grace_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    max_catchup_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    retry_base_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    retry_max_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    cycle_batch_size: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    last_enabled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ScheduleExecution(Base):
    """One durable row per ``(schedule, window)``: the claim, the lease, the attempt ledger, the run.

    ``UNIQUE (schedule_id, window_key)`` is the entire exactly-one-execution-per-window guarantee. It is
    enforced by the database rather than by an advisory lock or a read-then-write check, so it holds
    against two concurrent processes on SQLite and on PostgreSQL 16 alike. A retry updates this row; it
    never inserts a second one.
    """

    __tablename__ = "schedule_executions"
    __table_args__ = (
        UniqueConstraint("schedule_id", "window_key", name="uq_schedule_execution_window"),
        CheckConstraint(
            "status IN ('claimed','running','succeeded','failed','abandoned',"
            "'skipped_overlap','missed')",
            name="ck_schedule_execution_status",
        ),
        CheckConstraint(
            "trigger IN ('scheduled','catch_up','operator_retry')",
            name="ck_schedule_execution_trigger",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_schedule_execution_attempts"),
        Index("ix_schedule_execution_org_started", "organisation_id", "window_start_at"),
        Index("ix_schedule_execution_schedule_started", "schedule_id", "window_start_at"),
        Index("ix_schedule_execution_due", "status", "next_attempt_at"),
        Index("ix_schedule_execution_lease", "status", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    schedule_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("operations_schedules.id", ondelete="CASCADE"), nullable=False
    )
    #: The schedule definition version this execution was claimed under. A later edit does not rewrite
    #: history: the row keeps the version it ran with.
    schedule_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    window_key: Mapped[str] = mapped_column(String(48), nullable=False)
    window_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="scheduled")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="claimed")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_owner: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_class: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    #: Per-step truth. ``sla_status`` is recorded separately from ``delivery_status`` so a failed first
    #: step can never be hidden behind a later step that happened to succeed.
    sla_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    delivery_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    sla_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    delivery_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    heartbeat_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class SchedulerHeartbeat(Base):
    """One row per scheduler tick: proof that something invoked it, not proof that it is configured."""

    __tablename__ = "scheduler_heartbeats"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running','succeeded','failed','skipped_locked')",
            name="ck_scheduler_heartbeat_status",
        ),
        Index("ix_scheduler_heartbeat_started", "started_at"),
        Index("ix_scheduler_heartbeat_org_started", "organisation_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    #: NULL means "all organisations in this database", which is the normal CLI scope.
    organisation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    worker_id: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="once")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    schedules_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    due_windows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    executions_claimed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    executions_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    executions_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    executions_deferred: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missed_windows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stale_recovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_class: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class OperationsScheduleEvent(Base):
    """Append-only scheduling evidence, in addition to the platform-wide ``audit_events`` row.

    No update or delete path exists in the service. ``actor_id`` is nullable because tick-driven events
    (stale recovery, automatic retry scheduling) have no human actor — and inventing one would be a lie.
    """

    __tablename__ = "operations_schedule_events"
    __table_args__ = (
        Index("ix_operations_schedule_event_org_created", "organisation_id", "created_at"),
        Index("ix_operations_schedule_event_schedule", "schedule_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    schedule_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("operations_schedules.id", ondelete="CASCADE"), nullable=True
    )
    execution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("schedule_executions.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ══════════════════════════════════════════════════════════════════════════════
# Phase 21 — enterprise linguistic quality management (MQM evaluation & calibration)
#
# These tables are deliberately separate from `qa_findings`. `qa_findings` holds rule violations the
# deterministic engine can prove (tags, placeholders, digits, terminology, punctuation) with a
# *machine-actionability* severity (`error` blocks export). The tables below hold *human linguistic
# judgement* on a versioned MQM taxonomy with its own severity scale. Joining the two would destroy both
# scales and make it impossible for an editor to distinguish "the machine blocked this" from "a colleague
# disagrees with this".
# ══════════════════════════════════════════════════════════════════════════════
class QualityFramework(Base):
    """Organisation-scoped container for an MQM taxonomy (immutable versions live beneath it)."""

    __tablename__ = "quality_frameworks"
    __table_args__ = (
        UniqueConstraint("organisation_id", "framework_key", name="uq_quality_framework_key"),
        CheckConstraint("state IN ('active','archived')", name="ck_quality_framework_state"),
        Index("ix_quality_framework_org", "organisation_id", "state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    framework_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityFrameworkVersion(Base):
    """One version of a taxonomy. Immutable once published: a score must never change meaning."""

    __tablename__ = "quality_framework_versions"
    __table_args__ = (
        UniqueConstraint("framework_id", "version_number", name="uq_quality_framework_version"),
        CheckConstraint("version_number >= 1", name="ck_quality_framework_version_positive"),
        CheckConstraint(
            "status IN ('draft','published','archived')", name="ck_quality_framework_version_status"
        ),
        CheckConstraint("category_count >= 0", name="ck_quality_framework_version_categories"),
        Index("ix_quality_framework_version_framework", "framework_id", "status", "version_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    framework_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_frameworks.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    definition_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    category_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityScoringProfile(Base):
    """Organisation-scoped container for a scoring policy (weights, unit, thresholds)."""

    __tablename__ = "quality_scoring_profiles"
    __table_args__ = (
        UniqueConstraint("organisation_id", "profile_key", name="uq_quality_profile_key"),
        CheckConstraint("state IN ('active','archived')", name="ck_quality_profile_state"),
        Index("ix_quality_profile_org", "organisation_id", "state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    profile_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityScoringProfileVersion(Base):
    """One version of a scoring policy. Immutable once published."""

    __tablename__ = "quality_scoring_profile_versions"
    __table_args__ = (
        UniqueConstraint("profile_id", "version_number", name="uq_quality_profile_version"),
        CheckConstraint("version_number >= 1", name="ck_quality_profile_version_positive"),
        CheckConstraint(
            "status IN ('draft','published','archived')", name="ck_quality_profile_version_status"
        ),
        CheckConstraint(
            "normalisation IN ('per_1000_words','per_1000_segments','per_segment','raw')",
            name="ck_quality_profile_normalisation",
        ),
        CheckConstraint(
            "fail_above_milli >= 0 AND fail_above_milli <= 1000000000",
            name="ck_quality_profile_threshold",
        ),
        CheckConstraint("critical_limit >= 0", name="ck_quality_profile_critical_limit"),
        CheckConstraint("major_limit >= 0", name="ck_quality_profile_major_limit"),
        Index("ix_quality_profile_version_profile", "profile_id", "status", "version_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_scoring_profiles.id", ondelete="CASCADE"), nullable=False
    )
    framework_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_framework_versions.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    normalisation: Mapped[str] = mapped_column(String(32), nullable=False, default="per_1000_words")
    weights_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    definition_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    fail_above_milli: Mapped[int] = mapped_column(Integer, nullable=False, default=10000)
    critical_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    major_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityEvaluation(Base):
    """One reviewer's independent evaluation of one document under one framework and scoring version.

    Everything the score depends on is snapshotted here (both digests, resolved counts, points,
    normalised milli-score, threshold and the calculation breakdown), so the number is reproducible after
    the organisation publishes a newer profile version.
    """

    __tablename__ = "quality_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "reviewer_id",
            "framework_version_id",
            "scoring_profile_version_id",
            name="uq_quality_evaluation_identity",
        ),
        CheckConstraint(
            "state IN ('draft','submitted','locked','reopened','superseded')",
            name="ck_quality_evaluation_state",
        ),
        CheckConstraint("outcome IN ('pass','fail','pending')", name="ck_quality_evaluation_outcome"),
        CheckConstraint(
            "evaluation_unit IN ('segment','document')", name="ck_quality_evaluation_unit"
        ),
        CheckConstraint("segments_evaluated >= 0", name="ck_quality_evaluation_segments"),
        CheckConstraint("words_evaluated >= 0", name="ck_quality_evaluation_words"),
        CheckConstraint("version >= 1", name="ck_quality_evaluation_version"),
        CheckConstraint(
            "(merged_from_a_id IS NULL AND merged_from_b_id IS NULL) "
            "OR (merged_from_a_id IS NOT NULL AND merged_from_b_id IS NOT NULL "
            "AND merged_from_a_id <> merged_from_b_id)",
            name="ck_quality_evaluation_merge_pair",
        ),
        CheckConstraint("reopen_count >= 0", name="ck_quality_evaluation_reopen_count"),
        Index("ix_quality_evaluation_document", "document_id", "created_at"),
        Index("ix_quality_evaluation_org_state", "organisation_id", "state"),
        Index("ix_quality_evaluation_reviewer", "reviewer_id", "created_at"),
        Index("ix_quality_evaluation_project", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    framework_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_framework_versions.id", ondelete="RESTRICT"), nullable=False
    )
    scoring_profile_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("quality_scoring_profile_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    framework_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluation_unit: Mapped[str] = mapped_column(String(16), nullable=False, default="document")
    segments_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    words_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    counts_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    weighted_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Score × 1000 as an integer: exact and identical on SQLite and PostgreSQL 16.
    normalised_score_milli: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    threshold_milli: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    critical_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    major_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    minor_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    neutral_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    calculation_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: Set for the evaluation an adjudicator designates as authoritative. Never inferred from the score.
    final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Set only on an evaluation that *is* a merge: the two independent evaluations it was derived from.
    #: Both originals survive untouched (superseded, never deleted), and every copied finding cites the
    #: source finding it came from, so the combination is auditable line by line.
    merged_from_a_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    merged_from_b_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reopen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reopened_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reopen_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityFinding(Base):
    """One MQM finding: a human judgement about one segment, with preserved evidence."""

    __tablename__ = "quality_findings"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('critical','major','minor','neutral')", name="ck_quality_finding_severity"
        ),
        CheckConstraint(
            "resolution IN ('open','accepted','rejected','resolved','withdrawn')",
            name="ck_quality_finding_resolution",
        ),
        CheckConstraint("revision_no >= 0", name="ck_quality_finding_revision"),
        Index("ix_quality_finding_document_severity", "document_id", "severity", "resolution"),
        Index("ix_quality_finding_segment", "segment_id", "created_at"),
        Index("ix_quality_finding_evaluation", "evaluation_id", "severity"),
        Index("ix_quality_finding_org_category", "organisation_id", "category", "created_at"),
        Index("ix_quality_finding_source", "source_finding_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    segment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("segments.id", ondelete="CASCADE"), nullable=False
    )
    evaluation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_evaluations.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Set on a finding that was carried into a merged evaluation: the finding it was copied from. Lets an
    #: adjudicator see, per line, which of the two original evaluations a merged finding came from.
    source_finding_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    segment_ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    subcategory: Mapped[str] = mapped_column(String(48), nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    #: Evidence is *preserved*, not referenced: a later edit to the segment cannot rewrite what the
    #: reviewer saw and judged.
    evidence_source_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_target_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    resolution: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    resolved_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Internal reviewer commentary. Never serialised to a client account, even through the
    #: policy-gated client summary endpoint.
    internal_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityEvaluationEvent(Base):
    """Append-only lifecycle evidence for an evaluation (created/submitted/locked/reopened/…)."""

    __tablename__ = "quality_evaluation_events"
    __table_args__ = (
        CheckConstraint(
            # ``merged`` records the birth of an evaluation created by a merged adjudication; it is a
            # distinct event because a reader must be able to tell "a reviewer wrote this" from "an
            # adjudicator combined two reviewers' findings".
            "event_type IN "
            "('created','submitted','locked','reopened','adjudicated','superseded','merged')",
            name="ck_quality_event_type",
        ),
        Index("ix_quality_event_evaluation", "evaluation_id", "created_at"),
        Index("ix_quality_event_org_created", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    evaluation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_evaluations.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityAdjudication(Base):
    """A named human decision resolving a disagreement, appeal or calibration mismatch."""

    __tablename__ = "quality_adjudications"
    __table_args__ = (
        # The canonical (order-independent) pair is what makes "one dispute, one decision" a *database*
        # guarantee. A unique constraint on the ordered pair would accept both (X, Y) and (Y, X).
        UniqueConstraint(
            "pair_lo_id", "pair_hi_id", "trigger", name="uq_quality_adjudication_canonical_pair"
        ),
        CheckConstraint(
            "trigger IN ('disagreement','appeal','calibration')", name="ck_quality_adjudication_trigger"
        ),
        CheckConstraint(
            "decision IN ('uphold_a','uphold_b','merged','rejected') "
            "AND (decision <> 'merged' OR merged_evaluation_id IS NOT NULL)",
            name="ck_quality_adjudication_decision",
        ),
        CheckConstraint("evaluation_a_id <> evaluation_b_id", name="ck_quality_adjudication_distinct"),
        CheckConstraint("pair_lo_id < pair_hi_id", name="ck_quality_adjudication_pair_order"),
        Index("ix_quality_adjudication_document", "document_id", "created_at"),
        Index("ix_quality_adjudication_org", "organisation_id", "created_at"),
        Index("ix_quality_adjudication_merged", "merged_evaluation_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    evaluation_a_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_evaluations.id", ondelete="CASCADE"), nullable=False
    )
    evaluation_b_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_evaluations.id", ondelete="CASCADE"), nullable=False
    )
    #: ``LEAST``/``GREATEST`` of the two evaluation ids: the dispute identity, independent of the order the
    #: caller supplied. Written by the service and enforced by ``ck_quality_adjudication_pair_order``.
    pair_lo_id: Mapped[str] = mapped_column(String(36), nullable=False)
    pair_hi_id: Mapped[str] = mapped_column(String(36), nullable=False)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="disagreement")
    adjudicator_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    final_evaluation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("quality_evaluations.id", ondelete="SET NULL"), nullable=True
    )
    #: Only for ``decision = 'merged'``: the *new* evaluation that holds the combined findings. Required by
    #: ``ck_quality_adjudication_decision``, so "merged" can never again mean "we picked A".
    merged_evaluation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("quality_evaluations.id", ondelete="SET NULL"), nullable=True
    )
    locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityCalibrationExercise(Base):
    """A calibration round over one document, scored against the same versions for every participant."""

    __tablename__ = "quality_calibration_exercises"
    __table_args__ = (
        CheckConstraint("state IN ('open','closed')", name="ck_quality_calibration_state"),
        Index("ix_quality_calibration_org", "organisation_id", "state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False
    )
    framework_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_framework_versions.id", ondelete="RESTRICT"), nullable=False
    )
    scoring_profile_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("quality_scoring_profile_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reference_evaluation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("quality_evaluations.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    participants_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class QualityCalibrationSubmission(Base):
    """One reviewer's calibration submission, with the agreement statistics computed at submit time."""

    __tablename__ = "quality_calibration_submissions"
    __table_args__ = (
        UniqueConstraint("exercise_id", "reviewer_id", name="uq_quality_calibration_submission"),
        Index("ix_quality_calibration_submission_exercise", "exercise_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    exercise_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_calibration_exercises.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    evaluation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_evaluations.id", ondelete="CASCADE"), nullable=False
    )
    agreement_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    exact_agreement_milli: Mapped[int | None] = mapped_column(Integer, nullable=True)
    adjacent_agreement_milli: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kappa_milli: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unavailable_reason: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ReportSnapshot(Base):
    """Phase 22 — a frozen, reproducible report: evidence, not a cache.

    The report payload is stored **verbatim** alongside the window it covers and the actor who generated it,
    so a figure shown to a client can always be traced to the instant and the person that produced it even
    after the underlying data moves on. Nothing recomputes it on read.

    Why this is the only new table in Phase 22: every other reporting figure is a grouped query over the
    tables that already own the fact (segments, workflow stages, delivery packages, quality evaluations).
    A *historical* report is the one thing no existing table holds — the platform never asked "what did the
    portfolio look like on 3 March" before — and reconstructing it from current rows is exactly the kind of
    plausible-looking invention this project refuses to ship.

    ``content_sha256`` is a hash over a canonical JSON serialisation of the payload. It is recomputed and
    compared whenever a snapshot is read; a mismatch refuses the read rather than presenting altered bytes as
    evidence.

    Downgrade rule: dropping this table destroys the record of what was reported to whom. The migration
    therefore fails closed while any snapshot exists.
    """

    __tablename__ = "report_snapshots"
    __table_args__ = (
        CheckConstraint(
            "report_kind IN ('executive','project','quality','operational','client_delivery')",
            name="ck_report_snapshot_kind",
        ),
        CheckConstraint("status IN ('final','revoked')", name="ck_report_snapshot_status"),
        CheckConstraint("window_end > window_start", name="ck_report_snapshot_window_order"),
        CheckConstraint("length(content_sha256) = 64", name="ck_report_snapshot_sha_len"),
        Index("ix_report_snapshot_org_created", "organisation_id", "created_at"),
        Index("ix_report_snapshot_org_kind_created", "organisation_id", "report_kind", "created_at"),
        Index("ix_report_snapshot_project", "project_id", "created_at"),
        Index("ix_report_snapshot_generated_by", "organisation_id", "generated_by_id", "created_at"),
        # Phase 23 — one execution can produce at most one report. Partial, so the ad-hoc Phase 22
        # snapshots (``execution_id IS NULL``) are entirely unaffected by the new constraint.
        Index(
            "uq_report_snapshot_execution",
            "execution_id",
            unique=True,
            sqlite_where=text("execution_id IS NOT NULL"),
            postgresql_where=text("execution_id IS NOT NULL"),
        ),
        Index("ix_report_snapshot_subscription", "subscription_id", "window_end"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    report_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The window exactly as resolved (not as requested): a stored "last 30 days" would silently move.
    window_preset: Mapped[str] = mapped_column(String(32), nullable=False, default="custom")
    window_timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    window_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    window_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    sections_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="final")
    generated_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    generated_by_role: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    # ── Phase 23 provenance ─────────────────────────────────────────────────
    #: Which subscription produced this report, and which of its scheduled windows. Both are NULL for an
    #: ad-hoc report a person generated in the workspace — which is most of them — so no existing row
    #: acquires a meaning it did not have.
    subscription_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("report_subscriptions.id", ondelete="SET NULL"), nullable=True
    )
    execution_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("report_subscription_executions.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: The subscription's own local-calendar window key (``m:2026-03``), kept beside the UTC instants so a
    #: reader can see which *scheduled* window this report answers, not just which interval it covers.
    report_window_key: Mapped[str | None] = mapped_column(String(48), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ══════════════════════════════════════════════════════════════════════════════
# Phase 23 — scheduled reporting, subscription governance and automated distribution
# ══════════════════════════════════════════════════════════════════════════════
class ReportSubscription(Base):
    """An administrator-owned *policy*: which report, over which period, for whom, on what cadence.

    This table deliberately stores **no figures and no email addresses**. The report itself is produced by
    the Phase 22 reporting service and frozen in ``report_snapshots``; the recipient list holds user ids,
    because an address stored once is an address that can outlive the access that justified it (Phase 19
    resolves the address at send time, from the user row, after re-checking the binding).

    ``version`` is the compare-and-set token: an edit names the version it read, so two administrators
    editing one subscription cannot silently overwrite each other. ``status`` is a closed set and
    ``revoked`` is terminal — a revoked subscription is never planned again, and reviving one means
    authoring a new subscription, which is exactly the audit trail a governance decision deserves.
    """

    __tablename__ = "report_subscriptions"
    __table_args__ = (
        UniqueConstraint(
            "organisation_id", "subscription_key", name="uq_report_subscription_key"
        ),
        CheckConstraint(
            "report_kind IN ('executive','project','quality','operational','client_delivery')",
            name="ck_report_subscription_kind",
        ),
        CheckConstraint(
            "cadence IN ('interval','daily','weekly','monthly')",
            name="ck_report_subscription_cadence",
        ),
        CheckConstraint(
            "status IN ('active','paused','revoked')", name="ck_report_subscription_status"
        ),
        CheckConstraint(
            "recipient_mode IN ('explicit','role')", name="ck_report_subscription_recipient_mode"
        ),
        CheckConstraint(
            "catch_up_policy IN ('skip','run_once')", name="ck_report_subscription_catchup"
        ),
        CheckConstraint(
            "report_kind NOT IN ('project','client_delivery') OR project_id IS NOT NULL",
            name="ck_report_subscription_project_required",
        ),
        CheckConstraint(
            "day_of_month >= 1 AND day_of_month <= 31",
            name="ck_report_subscription_day_of_month",
        ),
        CheckConstraint(
            "interval_minutes >= 1 AND interval_minutes <= 1440",
            name="ck_report_subscription_interval",
        ),
        CheckConstraint(
            "max_attempts >= 1 AND max_attempts <= 50", name="ck_report_subscription_max_attempts"
        ),
        CheckConstraint("grace_seconds >= 0", name="ck_report_subscription_grace"),
        CheckConstraint(
            "max_catchup_hours >= 0", name="ck_report_subscription_catchup_hours"
        ),
        CheckConstraint("version >= 1", name="ck_report_subscription_version"),
        CheckConstraint(
            "status != 'revoked' OR revoked_at IS NOT NULL",
            name="ck_report_subscription_revoked_at",
        ),
        Index("ix_report_subscription_org_status", "organisation_id", "status"),
        Index("ix_report_subscription_org_kind", "organisation_id", "report_kind"),
        Index("ix_report_subscription_project", "project_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    subscription_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    report_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    project_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    #: Validated against the Phase 22 catalogue for ``report_kind``. Empty means "the kind's default set".
    sections_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    # ── Reporting period ───────────────────────────────────────────────────
    #: A Phase 22 window preset, or ``relative`` for "the N days ending N days ago" (the shape a monthly
    #: report needs: the *previous* calendar month, not the last 30 days).
    window_preset: Mapped[str] = mapped_column(
        String(32), nullable=False, default="relative"
    )
    window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    #: How far the window end lags the run instant. ``1`` for a monthly report run on the 1st, so the
    #: window covers the month that has just finished rather than including today.
    window_end_offset_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Calendar-month granularity: when true the window is the whole previous calendar month in the
    #: subscription's timezone. Expressed as a distinct flag because "last 31 days" is a different period
    #: from "March", and a report that claims to cover March must cover March.
    window_calendar_month: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # ── Cadence (Phase 20 vocabulary + weekly/monthly) ──────────────────────
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    cadence: Mapped[str] = mapped_column(String(16), nullable=False, default="monthly")
    interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    daily_at: Mapped[str] = mapped_column(String(8), nullable=False, default="06:00")
    #: CSV of 0-6 (Mon-Sun). Exactly one entry for ``weekly``; empty for ``monthly``.
    weekdays: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    day_of_month: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    anchor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # ── Distribution ───────────────────────────────────────────────────────
    #: Subset of ``in_app`` / ``email``. Email is only ever *attempted*; a disabled transport leaves the
    #: delivery queued and the payload says ``deferred``.
    channels_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    recipient_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="explicit")
    #: Explicit user ids, or role tokens (``org_admin``, ``project_manager``, ``project_client``). Bounded
    #: and re-validated on every change and at every generation.
    recipients_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    # ── Execution policy (Phase 20 semantics) ──────────────────────────────
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    catch_up_policy: Mapped[str] = mapped_column(String(16), nullable=False, default="skip")
    grace_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    max_catchup_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=72)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    retry_base_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=600)
    retry_max_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)

    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ReportSubscriptionExecution(Base):
    """One row per ``(subscription, scheduled window)``: the claim, the lease, the attempts, the outcome.

    ``UNIQUE (subscription_id, report_window_key)`` is the whole exactly-one-report-per-window guarantee.
    It is enforced by the database rather than by a read-then-write check, so it holds against two
    concurrent ticks on SQLite and on PostgreSQL 16 alike. A retry updates this row; it never inserts a
    second one, and the report it eventually produces is referenced by ``snapshot_id`` rather than copied.

    ``generation_status`` and ``delivery_status`` are recorded separately on purpose: a failed generation
    must never be hidden behind a later delivery step that happened to succeed (Phase 20's rule, applied
    to a phase where the two steps are much more likely to diverge).
    """

    __tablename__ = "report_subscription_executions"
    __table_args__ = (
        UniqueConstraint(
            "subscription_id", "report_window_key", name="uq_report_execution_window"
        ),
        CheckConstraint(
            "status IN ('claimed','running','succeeded','failed','abandoned',"
            "'skipped_overlap','missed','withheld','deferred')",
            name="ck_report_execution_status",
        ),
        CheckConstraint(
            "trigger IN ('scheduled','catch_up','operator_retry','manual')",
            name="ck_report_execution_trigger",
        ),
        CheckConstraint(
            "generation_status IN ('','pending','running','succeeded','failed','skipped')",
            name="ck_report_execution_generation_status",
        ),
        CheckConstraint(
            "delivery_status IN ('','pending','delivered','deferred','partial','failed',"
            "'suppressed','withheld')",
            name="ck_report_execution_delivery_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_report_execution_attempts"),
        Index("ix_report_execution_org_started", "organisation_id", "window_start_at"),
        Index("ix_report_execution_subscription", "subscription_id", "window_start_at"),
        Index("ix_report_execution_due", "status", "next_attempt_at"),
        Index("ix_report_execution_lease", "status", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    subscription_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("report_subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    #: The definition version this execution was claimed under; a later edit does not rewrite history.
    subscription_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    report_window_key: Mapped[str] = mapped_column(String(48), nullable=False)
    window_start_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    scheduled_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="scheduled")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="claimed")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    lease_owner: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: The frozen Phase 22 report this execution produced. NULL means "nothing was produced", which is a
    #: different and equally reportable fact.
    snapshot_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("report_snapshots.id", ondelete="SET NULL"), nullable=True
    )
    generation_status: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    delivery_status: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    #: Per-recipient authorisation verdicts and per-channel outcome counts. **Never an address, never a
    #: figure, never report content** — this is operational metadata a support engineer may read.
    recipient_summary_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    #: Sanitised exception **class name only** — never a message, a payload or an address.
    error_class: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    requested_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ReportSubscriptionEvent(Base):
    """Append-only governance history for one subscription, in addition to the platform audit row.

    The platform-wide ``audit_events`` table answers "what happened in this tenant"; this table answers
    "what happened to **this subscription**", which the workspace renders as a ledger and which a reviewer
    needs in order without paging through tenant-wide audit noise.

    No update or delete path exists in the service. ``actor_id`` is nullable because tick-driven events
    (retry scheduling, stale recovery, a missed window) have no human actor — and inventing one would be a
    lie about who decided something.
    """

    __tablename__ = "report_subscription_events"
    __table_args__ = (
        Index("ix_report_sub_event_org_created", "organisation_id", "created_at"),
        Index("ix_report_sub_event_subscription", "subscription_id", "created_at"),
        Index("ix_report_sub_event_execution", "execution_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    subscription_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("report_subscriptions.id", ondelete="CASCADE"), nullable=False
    )
    execution_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("report_subscription_executions.id", ondelete="SET NULL"), nullable=True
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ══════════════════════════════════════════════════════════════════════════════
# Phase 24 — enterprise identity federation (OIDC SSO) and SCIM 2.0 provisioning
# ══════════════════════════════════════════════════════════════════════════════
class IdentityProvider(Base):
    """A tenant's OIDC identity-provider configuration.

    One row per provider per tenant, and `uq_identity_provider_org_issuer` makes an issuer unambiguous
    inside a tenant: an `id_token` can only ever have been authorised by one configuration. The client
    secret is envelope-encrypted (`client_secret_ciphertext`/`nonce`/`key_version`) with AES-256-GCM whose
    AAD binds `(organisation_id, provider id, key version)`, so a ciphertext copied to another tenant's row
    fails authentication rather than decrypting. No endpoint returns the plaintext or the ciphertext.

    `status` is closed (`active`/`disabled`) and `disabled` requires `disabled_at`, enforced by the database:
    "which providers are live" must be answerable from the row alone. `version` is the compare-and-set token
    for edits, so two administrators cannot silently overwrite each other's configuration.
    """

    __tablename__ = "identity_providers"
    __table_args__ = (
        UniqueConstraint("organisation_id", "provider_key", name="uq_identity_provider_org_key"),
        UniqueConstraint("organisation_id", "issuer", name="uq_identity_provider_org_issuer"),
        CheckConstraint("status IN ('active','disabled')", name="ck_identity_provider_status"),
        CheckConstraint(
            "link_policy IN ('disabled','existing_only','verified_email','auto_provision')",
            name="ck_identity_provider_link_policy",
        ),
        CheckConstraint(
            "mfa_requirement IN ('inherit','require','off')", name="ck_identity_provider_mfa"
        ),
        CheckConstraint("version >= 1", name="ck_identity_provider_version"),
        CheckConstraint(
            "(status = 'disabled' AND disabled_at IS NOT NULL) "
            "OR (status = 'active' AND disabled_at IS NULL)",
            name="ck_identity_provider_disabled_at",
        ),
        CheckConstraint("issuer LIKE 'https://%'", name="ck_identity_provider_issuer_https"),
        CheckConstraint("length(issuer) <= 512", name="ck_identity_provider_issuer_len"),
        CheckConstraint("length(client_id) >= 1", name="ck_identity_provider_client_id"),
        Index("ix_identity_provider_org_status", "organisation_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    provider_key: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    issuer: Mapped[str] = mapped_column(String(512), nullable=False)
    client_id: Mapped[str] = mapped_column(String(256), nullable=False)
    client_secret_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    client_secret_nonce: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    client_secret_key_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    scopes: Mapped[str] = mapped_column(
        String(512), nullable=False, default="openid email profile"
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="disabled")
    link_policy: Mapped[str] = mapped_column(String(24), nullable=False, default="disabled")
    email_claim: Mapped[str] = mapped_column(String(64), nullable=False, default="email")
    name_claim: Mapped[str] = mapped_column(String(64), nullable=False, default="name")
    subject_claim: Mapped[str] = mapped_column(String(64), nullable=False, default="sub")
    require_verified_email: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    mfa_requirement: Mapped[str] = mapped_column(
        String(16), nullable=False, default="inherit"
    )
    allow_local_fallback: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class IdentityLink(Base):
    """The binding between an external `(issuer, subject)` and a platform `User`.

    The row *is* the security decision: it says "this external identity authenticates as this person". It is
    therefore never created implicitly from an unverified claim — see
    `app.identity.federation` for the linking policy — and revocation is a soft, auditable state
    (`revoked_at`/`revoked_reason`) rather than a delete.

    `uq_identity_link_org_issuer_subject` is scoped to the organisation, which is what makes a cross-tenant
    subject collision a **different row** rather than a takeover: tenant A's `sub=alice` and tenant B's
    `sub=alice` are unrelated identities even under a shared issuer. The issuer and subject are copied onto
    the link so a later provider edit cannot rebind an existing link to a different external identity.
    """

    __tablename__ = "identity_links"
    __table_args__ = (
        UniqueConstraint(
            "organisation_id", "issuer", "subject", name="uq_identity_link_org_issuer_subject"
        ),
        Index("ix_identity_link_org_user", "organisation_id", "user_id"),
        Index("ix_identity_link_provider", "provider_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    provider_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_providers.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    issuer: Mapped[str] = mapped_column(String(512), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email_at_link: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    linked_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")


class IdentityAuthState(Base):
    """A single in-flight OIDC authorization: PKCE verifier, nonce, state and expiry.

    The `state` is stored as a hash and is **single-use** (`consumed_at`): a replayed callback finds a row
    that has already been consumed and is refused. `nonce` is stored in plaintext because it is compared
    against the `id_token` and is not itself a credential — it is bound to this session's authorization.

    Rows are short-lived (`expires_at`, minutes) and pruned by the service; nothing here is evidence, so a
    delete is the correct lifecycle. It is a table rather than a signed cookie because a replay must be
    detectable server-side even when the attacker holds a copy of the cookie.

    `browser_binding_hash` binds the row to the browser that started the authorization. `state` is returned
    through the identity provider's redirect and therefore travels through a third party; the binding secret
    never does — it stays in this browser as an HttpOnly cookie. A callback must present both, which is what
    turns "this state was issued once" into "this state was issued to *this* browser".
    """

    __tablename__ = "identity_auth_states"
    __table_args__ = (
        CheckConstraint("length(code_verifier) >= 43", name="ck_identity_auth_state_pkce_len"),
        Index("ix_identity_auth_state_expiry", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    provider_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("identity_providers.id", ondelete="CASCADE"), nullable=False
    )
    state_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    #: SHA-256 of the browser transaction secret. The raw value exists only in a short-lived HttpOnly cookie,
    #: so a `state` captured from one browser cannot be completed in another: the callback must present a
    #: cookie whose hash matches *this* row. One-time use alone proves the state was issued once; this proves
    #: it was issued *to this browser*.
    browser_binding_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    nonce: Mapped[str] = mapped_column(String(128), nullable=False)
    code_verifier: Mapped[str] = mapped_column(String(128), nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(512), nullable=False)
    return_path: Mapped[str] = mapped_column(String(512), nullable=False, default="/")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ScimProvisioningToken(Base):
    """A bearer credential an identity provider uses for SCIM 2.0 provisioning.

    Stored as a **hash only**, domain-separated from session-token hashes so a leaked session table cannot be
    replayed as a provisioning credential (and vice versa). `token_prefix` is a short, non-secret fragment so
    an administrator can tell two tokens apart in the UI without ever seeing either in full.

    Rotation is "create a new token, revoke the old one", not "mutate the hash": a rotation that silently
    replaced the value would strand every provider still holding the old one with no record of why its
    requests began failing. Revocation is terminal (`status='revoked'` requires `revoked_at`).
    """

    __tablename__ = "scim_provisioning_tokens"
    __table_args__ = (
        CheckConstraint("status IN ('active','revoked')", name="ck_scim_token_status"),
        CheckConstraint(
            "status != 'revoked' OR revoked_at IS NOT NULL", name="ck_scim_token_revoked_at"
        ),
        Index("ix_scim_token_org_status", "organisation_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    #: ``tmucat_scim_`` + an 8-character display fragment; 32 leaves headroom.
    token_prefix: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ScimExternalId(Base):
    """A tenant-scoped external identifier for a platform user.

    Deliberately **not** a column on `users`: a person may be provisioned by a provider and also hold a local
    identity, and a stale external id on a shared column would be indistinguishable from a deliberate one.
    `uq_scim_external_id_org` is tenant-scoped because two tenants may legitimately use the same string.
    """

    __tablename__ = "scim_external_ids"
    __table_args__ = (
        UniqueConstraint("organisation_id", "external_id", name="uq_scim_external_id_org"),
        UniqueConstraint("user_id", name="uq_scim_external_id_user"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ScimGroup(Base):
    """A SCIM group, and the *only* place group membership can become privilege.

    `role_mapping` is nullable and closed. A group with no mapping grants nothing: membership is a container
    relation, never an authorisation. A group *with* a mapping is an explicit, audited statement that its
    members receive that role — and the service re-validates that the granted role is one SCIM is permitted
    to assign at all (never `platform_admin`, never `client`) and records an audit event per change.
    """

    __tablename__ = "scim_groups"
    __table_args__ = (
        CheckConstraint(
            "role_mapping IS NULL OR role_mapping IN ('admin','pm','reviewer','translator')",
            name="ck_scim_group_role_mapping",
        ),
        UniqueConstraint("organisation_id", "display_name", name="uq_scim_group_org_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    role_mapping: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ScimGroupMember(Base):
    """Membership of a `ScimGroup`. `uq_scim_group_member` makes re-provisioning idempotent."""

    __tablename__ = "scim_group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_scim_group_member"),
        Index("ix_scim_group_member_org", "organisation_id", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("scim_groups.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ══════════════════════════════════════════════════════════════════════════════
# Phase 25 — Enterprise API platform: credentials, rate limits, webhooks
# ══════════════════════════════════════════════════════════════════════════════

#: The complete set of scopes an API credential may hold. A closed vocabulary, enforced both here (so a typo is
#: caught at write time) and by a CHECK constraint in the migration (so it is caught even if a future code path
#: forgets to validate). There is deliberately no wildcard: `*` would silently grant future scopes to existing
#: credentials, which is the opposite of least privilege.
API_CREDENTIAL_SCOPES: frozenset[str] = frozenset(
    {
        "projects:read",
        "projects:write",
        "documents:read",
        "documents:write",
        "tm:read",
        "tm:write",
        "glossary:read",
        "glossary:write",
        "quality:read",
        "reports:read",
        "webhooks:read",
        "webhooks:write",
    }
)

#: Ordered vocabulary — the order `serialise_scopes` writes in, so two equal scope sets store identically.
API_CREDENTIAL_SCOPE_ORDER: tuple[str, ...] = (
    "projects:read",
    "projects:write",
    "documents:read",
    "documents:write",
    "tm:read",
    "tm:write",
    "glossary:read",
    "glossary:write",
    "quality:read",
    "reports:read",
    "webhooks:read",
    "webhooks:write",
)


def api_credential_scope_check() -> str:
    """The closed-vocabulary CHECK expression for ``api_credentials.scopes``.

    Built here rather than inlined so the ORM metadata (used by the unit-test ``create_all`` fixtures) and the
    Alembic migration (``0039_api_platform``) can share one construction — and a test asserts both equal
    ``app.api_platform.scopes.API_CREDENTIAL_SCOPES``, so a scope added to one place cannot be forgotten in
    another.

    The expression is portable between PostgreSQL and SQLite: it uses only ``length``, ``substr`` and
    ``replace``. ``instr`` is deliberately avoided — SQLite has it, PostgreSQL does not.

    It strips every occurrence of every vocabulary token from a space-padded copy of the value, then strips the
    spaces; anything left over means a non-vocabulary token is present. Combined with rejecting leading,
    trailing and doubled spaces, the only accepted shapes are ``token`` and ``token token …``.
    """
    stripped = "' ' || scopes || ' '"
    for scope in API_CREDENTIAL_SCOPE_ORDER:
        stripped = f"replace({stripped}, '{scope}', '')"
    return (
        "length(scopes) > 0 "
        "AND substr(scopes, 1, 1) <> ' ' "
        "AND substr(scopes, length(scopes), 1) <> ' ' "
        "AND replace(scopes, '  ', '') = scopes "
        f"AND replace({stripped}, ' ', '') = ''"
    )


class ApiCredential(Base):
    """An organisation-scoped bearer credential for the public API.

    Stored as a **hash only**, exactly like `scim_provisioning_tokens` and session tokens, but domain-separated
    from both so a leaked row from one credential class can never be replayed as another. `token_prefix` is a
    short non-secret fragment so an administrator can tell two credentials apart without either being readable.

    Rotation is "create a new credential, then revoke the old one", never "mutate the hash in place": replacing
    the hash silently would strand every client still holding the old value with no record of why its requests
    began failing. Revocation is **terminal** — `status='revoked'` requires `revoked_at`, so a credential can
    never be quietly reactivated by updating a status column.
    """

    __tablename__ = "api_credentials"
    __table_args__ = (
        CheckConstraint("status IN ('active','revoked')", name="ck_api_credential_status"),
        CheckConstraint(
            "status != 'revoked' OR revoked_at IS NOT NULL", name="ck_api_credential_revoked_at"
        ),
        CheckConstraint("length(token_hash) = 64", name="ck_api_credential_hash_len"),
        CheckConstraint("length(scopes) <= 512", name="ck_api_credential_scopes_len"),
        # The closed scope vocabulary, enforced in the database as well as in `app.api_platform.scopes`. The
        # expression is built by `api_credential_scope_check()` so the ORM, the migration and the application
        # vocabulary cannot drift apart.
        CheckConstraint(api_credential_scope_check(), name="ck_api_credential_scopes"),
        Index("ix_api_credentials_org_status", "organisation_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    #: ``tmucat_ak_`` + an 8-character display fragment.
    token_prefix: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: The generation of ``TMU_CAT_API_CREDENTIAL_HASH_KEYS`` that produced ``token_hash``.
    #:
    #: Stored with the hash, not assumed at verification time. That single column is what makes key rotation
    #: non-disruptive: adding a generation and pointing the active version at it leaves every existing credential
    #: verifying against the generation that hashed it, so an operator rotating credential key material does not
    #: lock out every integrator on the estate. Without it, rotation could only mean invalidation.
    hash_key_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    #: Space-joined closed-vocabulary scopes. A separate row per scope would be more relational, but a credential
    #: is always read as a whole and never queried by scope, so this stays one column and one CHECK.
    scopes: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ApiRateLimitBucket(Base):
    """Database-backed atomic request-rate state for API credentials.

    Deliberately the same shape as `login_rate_limit_buckets` — HMAC-keyed, bounded, cleaned up on a schedule —
    because the platform already has one proven pattern for this and a second one would be a second thing to get
    wrong. Keyed by a domain-separated digest so a raw credential id or organisation id is never the lookup key.
    """

    __tablename__ = "api_rate_limit_buckets"
    __table_args__ = (
        UniqueConstraint("scope", "bucket_key", "window_key", name="uq_api_rl_bucket"),
        CheckConstraint(
            "scope IN ('credential','organisation')", name="ck_api_rl_bucket_scope"
        ),
        CheckConstraint("length(bucket_key) = 64", name="ck_api_rl_bucket_key_len"),
        CheckConstraint("request_count >= 0", name="ck_api_rl_bucket_non_negative"),
        Index("ix_api_rl_buckets_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    bucket_key: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The fixed window this row counts within, as an epoch-second bucket index. Fixed windows are chosen over a
    #: sliding log because the row is then a single atomic upsert rather than an unbounded set of timestamps.
    window_key: Mapped[int] = mapped_column(BigInteger, nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ApiIdempotencyRecord(Base):
    """The stored outcome of one idempotency key, so a replay returns the original result.

    Scoped to `(organisation_id, credential_id, key)` rather than to the credential alone: two credentials of the
    same organisation must not be able to occupy each other's keys, and a replayed key from *another* tenant must
    not be able to observe this tenant's response.

    **Expiry is explicit, not implied.** A key older than `expires_at` is treated as absent, so a long-delayed
    replay produces a new side effect. That is documented behaviour, not an oversight: an idempotency guarantee
    that never expires would require unbounded storage.
    """

    __tablename__ = "api_idempotency_records"
    __table_args__ = (
        UniqueConstraint(
            "organisation_id", "credential_id", "idempotency_key", name="uq_api_idempotency_key"
        ),
        CheckConstraint("length(idempotency_key) BETWEEN 1 AND 128", name="ck_api_idem_key_len"),
        Index("ix_api_idempotency_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    credential_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("api_credentials.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    #: A digest of the request the key was first used for. A replay with a *different* body is a client error
    #: rather than a silent early return, because returning the first response for a different request would be
    #: a correctness bug dressed up as idempotency.
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class WebhookEndpoint(Base):
    """An organisation's registered webhook receiver.

    The signing secret is stored **encrypted** with the platform's existing AES-GCM keyring (the same one that
    protects provider client secrets), not hashed: unlike a bearer credential the platform must be able to read
    it back to sign each delivery. It is never returned by any endpoint after creation.
    """

    __tablename__ = "webhook_endpoints"
    __table_args__ = (
        CheckConstraint("status IN ('active','disabled')", name="ck_webhook_endpoint_status"),
        CheckConstraint("length(url) <= 2048", name="ck_webhook_endpoint_url_len"),
        CheckConstraint(
            "(status = 'disabled' AND disabled_at IS NOT NULL) "
            "OR (status = 'active' AND disabled_at IS NULL)",
            name="ck_webhook_endpoint_disabled_at",
        ),
        CheckConstraint("url LIKE 'https://%'", name="ck_webhook_endpoint_https"),
        CheckConstraint("length(secret_nonce) = 12", name="ck_webhook_endpoint_nonce_len"),
        UniqueConstraint("organisation_id", "url", name="uq_webhook_endpoint_org_url"),
        Index("ix_webhook_endpoints_org_status", "organisation_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    #: Space-joined closed vocabulary of subscribed event types; empty means "none", never "all".
    event_types: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    secret_ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    secret_nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    secret_key_version: Mapped[str] = mapped_column(String(32), nullable=False)
    secret_prefix: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WebhookDelivery(Base):
    """One webhook event destined for one endpoint — the durable outbox row.

    Mirrors `notification_deliveries`: a row per (event, endpoint) with a status, an attempt counter, a next
    attempt time and a terminal state. Delivery is **at-least-once** and the API documents that; ordering across
    deliveries is explicitly **not** guaranteed.
    """

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','delivering','delivered','retryable_failed','dead_letter')",
            name="ck_webhook_delivery_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_webhook_delivery_attempt_count"),
        CheckConstraint(
            "status != 'delivered' OR delivered_at IS NOT NULL", name="ck_webhook_delivery_delivered_at"
        ),
        CheckConstraint(
            "status NOT IN ('retryable_failed','dead_letter') OR last_error <> ''",
            name="ck_webhook_delivery_error_present",
        ),
        UniqueConstraint("endpoint_id", "event_id", name="uq_webhook_delivery_event"),
        Index("ix_webhook_deliveries_due", "status", "next_attempt_at"),
        Index("ix_webhook_deliveries_org", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    endpoint_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("webhook_endpoints.id", ondelete="CASCADE"), nullable=False
    )
    event_id: Mapped[str] = mapped_column(String(36), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WebhookDeliveryAttempt(Base):
    """Immutable, append-only record of one delivery attempt.

    `(delivery_id, attempt_number)` is unique, so a replayed or duplicated attempt cannot be double counted —
    the same guarantee `notification_delivery_attempts` makes. No secret, signature or payload body is stored
    here: only the sanatised outcome and a status code.
    """

    __tablename__ = "webhook_delivery_attempts"
    __table_args__ = (
        UniqueConstraint("delivery_id", "attempt_number", name="uq_webhook_attempt_number"),
        CheckConstraint("attempt_number >= 1", name="ck_webhook_attempt_number"),
        CheckConstraint(
            "outcome IN ('delivered','retryable_failure','terminal_failure')",
            name="ck_webhook_attempt_outcome",
        ),
        Index("ix_webhook_attempts_delivery", "delivery_id", "attempt_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    delivery_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("webhook_deliveries.id", ondelete="CASCADE"), nullable=False
    )
    organisation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
