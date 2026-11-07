"""P0-B WP-2: Enterprise login abuse protection rate-limit buckets.

Revision ID: 0010_p0b_wp2_login_abuse_protection
Revises: 0009_p0b_wp1_session_hardening_and_security_audit
Create Date: 2026-11-07 07:30:00.000000+00:00

Upgrade behavior:
1. Creates `login_rate_limit_buckets` with `(scope, bucket_key)` unique key, strict SQL
   `CHECK` invariants (`scope IN ('account', 'ip', 'account_ip')`, `length(bucket_key) = 64`,
   non-negative counters), and B-tree indexes on `expires_at` and `restricted_until`.
2. Purely additive: does NOT modify `0009`, `users`, `user_sessions`, or `auth_security_events`.

Downgrade behavior (`0010 -> 0009`):
- Drops `ix_login_rl_buckets_restricted_until`, `ix_login_rl_buckets_expires_at`, and
  `login_rate_limit_buckets`, discarding ephemeral active rate-limit and restriction counters
  while leaving all user accounts, active/revoked sessions, and `auth_security_events` intact.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0010_p0b_wp2_login_abuse_protection"
down_revision: Union[str, None] = "0009_p0b_wp1_session_hardening_and_security_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "login_rate_limit_buckets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("scope", sa.String(length=24), nullable=False),
        sa.Column("bucket_key", sa.String(length=64), nullable=False),
        sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("in_flight_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("strike_level", sa.Integer(), server_default="0", nullable=False),
        sa.Column("blocked_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("in_flight_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("restricted_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_blocked_audit_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope", "bucket_key", name="uq_login_rl_buckets_scope_key"),
        sa.CheckConstraint(
            "scope IN ('account', 'ip', 'account_ip')",
            name="ck_login_rl_buckets_scope",
        ),
        sa.CheckConstraint(
            "length(bucket_key) = 64",
            name="ck_login_rl_buckets_key_len",
        ),
        sa.CheckConstraint(
            "failure_count >= 0 AND in_flight_count >= 0 AND strike_level >= 0 AND blocked_count >= 0",
            name="ck_login_rl_buckets_non_negative",
        ),
    )
    op.create_index(
        "ix_login_rl_buckets_expires_at",
        "login_rate_limit_buckets",
        ["expires_at"],
    )
    op.create_index(
        "ix_login_rl_buckets_restricted_until",
        "login_rate_limit_buckets",
        ["restricted_until"],
    )


def downgrade() -> None:
    op.drop_index("ix_login_rl_buckets_restricted_until", table_name="login_rate_limit_buckets")
    op.drop_index("ix_login_rl_buckets_expires_at", table_name="login_rate_limit_buckets")
    op.drop_table("login_rate_limit_buckets")
