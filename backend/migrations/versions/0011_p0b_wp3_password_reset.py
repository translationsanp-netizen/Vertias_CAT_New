"""P0-B WP-3: Enterprise password reset tokens, reset rate-limit buckets, and durable delivery outbox.

Revision ID: 0011_p0b_wp3_password_reset
Revises: 0010_p0b_wp2_login_abuse_protection
Create Date: 2026-11-07 11:00:00.000000+00:00

Upgrade behavior:
1. Creates `password_reset_tokens` storing only 64-char hex HMAC-SHA256 digests (`token_hmac`),
   bound by `FOREIGN KEY` to `organisations.id` and `users.id` (`ON DELETE CASCADE`), with SQL
   `CHECK` constraints (`length(token_hmac) = 64`, 64-char optional IP HMAC lengths,
   `expires_at > created_at`) and composite lookup / retention indexes.
2. Creates `password_reset_rate_limit_buckets` storing pseudonymous 64-char hex HMAC-SHA256
   rate-limit counters (`scope IN ('email', 'ip', 'email_ip', 'confirm_ip')`) without modifying
   WP-2 `login_rate_limit_buckets` or any prior migration (`0001`..`0010`).
3. Creates `password_reset_delivery_outbox` (`WP3-F01`) storing AES-256-GCM encrypted
   recoverable delivery envelopes (`envelope_nonce`, `envelope_ciphertext` bound with `AAD`
   to `(id, token_id, organisation_id, user_id)`), worker lease/retry metadata, and SQL
   `CHECK` constraint `ck_pw_reset_outbox_envelope_lifecycle` forcing `envelope_nonce` and
   `envelope_ciphertext` to `NULL` upon reaching any terminal state (`sent`, `failed`,
   `cancelled`, `expired`).
4. Purely additive: does NOT rewrite existing `users.password_hash` values or invalidate
   existing `user_sessions` during schema migration.

Downgrade behavior (`0011 -> 0010`):
- Drops `password_reset_delivery_outbox`, `password_reset_rate_limit_buckets`, and
  `password_reset_tokens` along with their indexes, leaving all users, active/revoked
  sessions, login rate-limit buckets, and `auth_security_events` intact.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011_p0b_wp3_password_reset"
down_revision: Union[str, None] = "0010_p0b_wp2_login_abuse_protection"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("token_hmac", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(length=64), nullable=True),
        sa.Column("requested_ip_hmac", sa.String(length=64), nullable=True),
        sa.Column("consumed_ip_hmac", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hmac", name="uq_pw_reset_tokens_token_hmac"),
        sa.CheckConstraint(
            "length(token_hmac) = 64",
            name="ck_pw_reset_tokens_hmac_len",
        ),
        sa.CheckConstraint(
            "(requested_ip_hmac IS NULL OR length(requested_ip_hmac) = 64) "
            "AND (consumed_ip_hmac IS NULL OR length(consumed_ip_hmac) = 64)",
            name="ck_pw_reset_tokens_ip_hmac_len",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_pw_reset_tokens_expiry_order",
        ),
    )
    op.create_index(
        "ix_pw_reset_tokens_org_user_active",
        "password_reset_tokens",
        ["organisation_id", "user_id", "consumed_at", "revoked_at", "expires_at"],
    )
    op.create_index(
        "ix_pw_reset_tokens_expires_at",
        "password_reset_tokens",
        ["expires_at"],
    )

    op.create_table(
        "password_reset_rate_limit_buckets",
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
        sa.UniqueConstraint("scope", "bucket_key", name="uq_pw_reset_rl_buckets_scope_key"),
        sa.CheckConstraint(
            "scope IN ('email', 'ip', 'email_ip', 'confirm_ip')",
            name="ck_pw_reset_rl_buckets_scope",
        ),
        sa.CheckConstraint(
            "length(bucket_key) = 64",
            name="ck_pw_reset_rl_buckets_key_len",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND blocked_count >= 0",
            name="ck_pw_reset_rl_buckets_non_negative",
        ),
    )
    op.create_index(
        "ix_pw_reset_rl_buckets_expires_at",
        "password_reset_rate_limit_buckets",
        ["expires_at"],
    )
    op.create_index(
        "ix_pw_reset_rl_buckets_cooldown_until",
        "password_reset_rate_limit_buckets",
        ["cooldown_until"],
    )

    op.create_table(
        "password_reset_delivery_outbox",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("token_id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("envelope_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("envelope_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_owner", sa.String(length=64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provider_message_id", sa.String(length=128), nullable=True),
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["token_id"], ["password_reset_tokens.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_id", name="uq_pw_reset_outbox_token_id"),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'sent', 'failed', 'cancelled', 'expired')",
            name="ck_pw_reset_outbox_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND max_attempts >= 1",
            name="ck_pw_reset_outbox_attempts",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_pw_reset_outbox_expiry_order",
        ),
        sa.CheckConstraint(
            "((status IN ('pending', 'processing') "
            "AND envelope_nonce IS NOT NULL AND envelope_ciphertext IS NOT NULL) "
            "OR (status IN ('sent', 'failed', 'cancelled', 'expired') "
            "AND envelope_nonce IS NULL AND envelope_ciphertext IS NULL))",
            name="ck_pw_reset_outbox_envelope_lifecycle",
        ),
    )
    op.create_index(
        "ix_pw_reset_outbox_dispatch",
        "password_reset_delivery_outbox",
        ["status", "available_at", "lease_expires_at"],
    )
    op.create_index(
        "ix_pw_reset_outbox_org_user_status",
        "password_reset_delivery_outbox",
        ["organisation_id", "user_id", "status"],
    )
    op.create_index(
        "ix_pw_reset_outbox_expires_at",
        "password_reset_delivery_outbox",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_pw_reset_outbox_expires_at",
        table_name="password_reset_delivery_outbox",
    )
    op.drop_index(
        "ix_pw_reset_outbox_org_user_status",
        table_name="password_reset_delivery_outbox",
    )
    op.drop_index(
        "ix_pw_reset_outbox_dispatch",
        table_name="password_reset_delivery_outbox",
    )
    op.drop_table("password_reset_delivery_outbox")

    op.drop_index(
        "ix_pw_reset_rl_buckets_cooldown_until",
        table_name="password_reset_rate_limit_buckets",
    )
    op.drop_index(
        "ix_pw_reset_rl_buckets_expires_at",
        table_name="password_reset_rate_limit_buckets",
    )
    op.drop_table("password_reset_rate_limit_buckets")

    op.drop_index("ix_pw_reset_tokens_expires_at", table_name="password_reset_tokens")
    op.drop_index("ix_pw_reset_tokens_org_user_active", table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")
