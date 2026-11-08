"""P0-B WP-4: Enterprise Multi-Factor Authentication (MFA), recovery codes, challenges, step-up, and org MFA policy.

Revision ID: 0012_p0b_wp4_enterprise_mfa
Revises: 0011_p0b_wp3_password_reset
Create Date: 2026-10-27 12:00:00.000000+00:00

Upgrade behavior:
1. Creates `organisation_mfa_policies` storing additive role-based mandatory MFA policy
   (`require_mfa_roles_json`, empty by default so existing organisations are never silently
   locked out upon schema upgrade).
2. Creates `user_session_mfa_states` tracking per-session MFA completion (`mfa_verified_at`,
   `mfa_method IN ('totp', 'recovery_code')`) bound to `user_sessions.id` (`ON DELETE CASCADE`)
   without modifying `user_sessions` or any prior migration (`0001`..`0011`).
3. Creates `user_mfa_authenticators` storing AES-256-GCM encrypted RFC 6238 TOTP secrets
   (`secret_nonce`, `secret_ciphertext`, `key_version`), pending/enabled lifecycle invariants,
   and monotonic `last_accepted_counter` replay protection.
4. Creates `user_mfa_recovery_codes` storing only 64-char hex HMAC-SHA256 digests (`code_hmac`)
   bound to `(authenticator_id, generation_no)`.
5. Creates `mfa_login_challenges` storing only 64-char hex HMAC-SHA256 digests (`challenge_hmac`)
   for pre-session MFA verification (`mfa_verify`) and mandatory enrollment (`mfa_enroll`).
6. Creates `mfa_step_up_grants` storing only 64-char hex HMAC-SHA256 digests (`token_hmac`)
   bound to `(organisation_id, user_id, session_id)` for sensitive security operations.
7. Creates `mfa_rate_limit_buckets` storing pseudonymous 64-char hex HMAC-SHA256 rate-limit
   counters (`scope IN ('challenge_ip', 'challenge_user_ip', 'stepup_user', 'stepup_ip')`).

Downgrade behavior (`0012 -> 0011`):
- Drops all seven WP-4 MFA tables and indexes cleanly in reverse foreign-key dependency order,
  preserving all existing users, active/revoked sessions, password reset tokens/outbox rows,
  login rate-limit buckets, and `auth_security_events`.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0012_p0b_wp4_enterprise_mfa"
down_revision: Union[str, None] = "0011_p0b_wp3_password_reset"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "organisation_mfa_policies",
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("require_mfa_roles_json", sa.JSON(), nullable=False),
        sa.Column("updated_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("organisation_id"),
    )

    op.create_table(
        "user_session_mfa_states",
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("mfa_verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mfa_method", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["user_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id"),
        sa.CheckConstraint(
            "mfa_method IN ('totp', 'recovery_code')",
            name="ck_user_session_mfa_states_method",
        ),
    )
    op.create_index(
        "ix_user_session_mfa_states_org_user",
        "user_session_mfa_states",
        ["organisation_id", "user_id"],
    )

    op.create_table(
        "user_mfa_authenticators",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("key_version", sa.String(length=32), nullable=False),
        sa.Column("secret_nonce", sa.LargeBinary(), nullable=False),
        sa.Column("secret_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("algorithm", sa.String(length=16), server_default="SHA1", nullable=False),
        sa.Column("digits", sa.Integer(), server_default="6", nullable=False),
        sa.Column("period_seconds", sa.Integer(), server_default="30", nullable=False),
        sa.Column(
            "last_accepted_counter",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column("recovery_generation", sa.Integer(), server_default="0", nullable=False),
        sa.Column("pending_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "status", name="uq_user_mfa_auth_user_status"),
        sa.CheckConstraint(
            "status IN ('pending', 'enabled')",
            name="ck_user_mfa_auth_status",
        ),
        sa.CheckConstraint(
            "length(key_version) >= 1",
            name="ck_user_mfa_auth_key_version_nonempty",
        ),
        sa.CheckConstraint(
            "algorithm IN ('SHA1', 'SHA256', 'SHA512')",
            name="ck_user_mfa_auth_algorithm",
        ),
        sa.CheckConstraint(
            "digits IN (6, 8) AND period_seconds = 30 AND recovery_generation >= 0",
            name="ck_user_mfa_auth_params",
        ),
        sa.CheckConstraint(
            "last_accepted_counter IS NULL OR last_accepted_counter >= 0",
            name="ck_user_mfa_auth_counter_nonneg",
        ),
        sa.CheckConstraint(
            "((status = 'pending' AND pending_expires_at IS NOT NULL AND enrolled_at IS NULL) "
            "OR (status = 'enabled' AND pending_expires_at IS NULL AND enrolled_at IS NOT NULL))",
            name="ck_user_mfa_auth_status_lifecycle",
        ),
    )
    op.create_index(
        "ix_user_mfa_auth_org_user_status",
        "user_mfa_authenticators",
        ["organisation_id", "user_id", "status"],
    )
    op.create_index(
        "ix_user_mfa_auth_key_version",
        "user_mfa_authenticators",
        ["key_version"],
    )
    op.create_index(
        "ix_user_mfa_auth_pending_exp",
        "user_mfa_authenticators",
        ["pending_expires_at"],
    )

    op.create_table(
        "user_mfa_recovery_codes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("authenticator_id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("generation_no", sa.Integer(), nullable=False),
        sa.Column("code_hmac", sa.String(length=64), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["authenticator_id"],
            ["user_mfa_authenticators.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "authenticator_id",
            "code_hmac",
            name="uq_user_mfa_recovery_auth_hmac",
        ),
        sa.CheckConstraint(
            "length(code_hmac) = 64 AND generation_no >= 1",
            name="ck_user_mfa_recovery_hmac_gen",
        ),
    )
    op.create_index(
        "ix_user_mfa_recovery_user_active",
        "user_mfa_recovery_codes",
        ["organisation_id", "user_id", "consumed_at"],
    )

    op.create_table(
        "mfa_login_challenges",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("challenge_hmac", sa.String(length=64), nullable=False),
        sa.Column("challenge_purpose", sa.String(length=24), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="5", nullable=False),
        sa.Column("requested_ip_hmac", sa.String(length=64), nullable=True),
        sa.Column("ip_masked", sa.String(length=64), server_default="", nullable=False),
        sa.Column("user_agent_summary", sa.String(length=255), server_default="", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_method", sa.String(length=32), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("challenge_hmac", name="uq_mfa_login_challenges_hmac"),
        sa.CheckConstraint(
            "length(challenge_hmac) = 64",
            name="ck_mfa_login_challenges_hmac_len",
        ),
        sa.CheckConstraint(
            "challenge_purpose IN ('mfa_verify', 'mfa_enroll')",
            name="ck_mfa_login_challenges_purpose",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1",
            name="ck_mfa_login_challenges_attempts",
        ),
        sa.CheckConstraint(
            "requested_ip_hmac IS NULL OR length(requested_ip_hmac) = 64",
            name="ck_mfa_login_challenges_ip_hmac_len",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_mfa_login_challenges_expiry_order",
        ),
    )
    op.create_index(
        "ix_mfa_challenges_org_user_open",
        "mfa_login_challenges",
        ["organisation_id", "user_id", "consumed_at", "revoked_at", "expires_at"],
    )
    op.create_index(
        "ix_mfa_challenges_expires_at",
        "mfa_login_challenges",
        ["expires_at"],
    )

    op.create_table(
        "mfa_step_up_grants",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("token_hmac", sa.String(length=64), nullable=False),
        sa.Column(
            "scope",
            sa.String(length=64),
            server_default="account_security",
            nullable=False,
        ),
        sa.Column("verified_method", sa.String(length=32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id"], ["user_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hmac", name="uq_mfa_step_up_grants_hmac"),
        sa.CheckConstraint(
            "length(token_hmac) = 64",
            name="ck_mfa_step_up_grants_hmac_len",
        ),
        sa.CheckConstraint(
            "verified_method IN ('password', 'totp', 'recovery_code', "
            "'password_and_totp', 'password_and_recovery_code')",
            name="ck_mfa_step_up_grants_method",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_mfa_step_up_grants_expiry_order",
        ),
    )
    op.create_index(
        "ix_mfa_step_up_session_open",
        "mfa_step_up_grants",
        ["session_id", "consumed_at", "revoked_at", "expires_at"],
    )
    op.create_index(
        "ix_mfa_step_up_org_user_open",
        "mfa_step_up_grants",
        ["organisation_id", "user_id", "consumed_at", "revoked_at"],
    )
    op.create_index(
        "ix_mfa_step_up_expires_at",
        "mfa_step_up_grants",
        ["expires_at"],
    )

    op.create_table(
        "mfa_rate_limit_buckets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("scope", sa.String(length=24), nullable=False),
        sa.Column("bucket_key", sa.String(length=64), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("blocked_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_blocked_audit_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope", "bucket_key", name="uq_mfa_rl_buckets_scope_key"),
        sa.CheckConstraint(
            "scope IN ('challenge_ip', 'challenge_user_ip', 'stepup_user', 'stepup_ip')",
            name="ck_mfa_rl_buckets_scope",
        ),
        sa.CheckConstraint(
            "length(bucket_key) = 64",
            name="ck_mfa_rl_buckets_key_len",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND blocked_count >= 0",
            name="ck_mfa_rl_buckets_non_negative",
        ),
    )
    op.create_index(
        "ix_mfa_rl_buckets_expires_at",
        "mfa_rate_limit_buckets",
        ["expires_at"],
    )
    op.create_index(
        "ix_mfa_rl_buckets_cooldown_until",
        "mfa_rate_limit_buckets",
        ["cooldown_until"],
    )


def downgrade() -> None:
    op.drop_index("ix_mfa_rl_buckets_cooldown_until", table_name="mfa_rate_limit_buckets")
    op.drop_index("ix_mfa_rl_buckets_expires_at", table_name="mfa_rate_limit_buckets")
    op.drop_table("mfa_rate_limit_buckets")

    op.drop_index("ix_mfa_step_up_expires_at", table_name="mfa_step_up_grants")
    op.drop_index("ix_mfa_step_up_org_user_open", table_name="mfa_step_up_grants")
    op.drop_index("ix_mfa_step_up_session_open", table_name="mfa_step_up_grants")
    op.drop_table("mfa_step_up_grants")

    op.drop_index("ix_mfa_challenges_expires_at", table_name="mfa_login_challenges")
    op.drop_index("ix_mfa_challenges_org_user_open", table_name="mfa_login_challenges")
    op.drop_table("mfa_login_challenges")

    op.drop_index("ix_user_mfa_recovery_user_active", table_name="user_mfa_recovery_codes")
    op.drop_table("user_mfa_recovery_codes")

    op.drop_index("ix_user_mfa_auth_pending_exp", table_name="user_mfa_authenticators")
    op.drop_index("ix_user_mfa_auth_key_version", table_name="user_mfa_authenticators")
    op.drop_index("ix_user_mfa_auth_org_user_status", table_name="user_mfa_authenticators")
    op.drop_table("user_mfa_authenticators")

    op.drop_index(
        "ix_user_session_mfa_states_org_user",
        table_name="user_session_mfa_states",
    )
    op.drop_table("user_session_mfa_states")

    op.drop_table("organisation_mfa_policies")
