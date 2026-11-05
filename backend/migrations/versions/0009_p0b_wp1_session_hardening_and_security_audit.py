"""P0-B WP-1 session lifecycle hardening and authentication security audit ledger.

Revision ID: 0009_p0b_wp1_session_hardening_and_security_audit
Revises: 0008_p0a_platform_admin_role_constraint
Create Date: 2026-11-05 09:00:00

Upgrade summary:
- Extends `user_sessions` with `last_active_at`, `revoked_reason`, `revoked_by_user_id`
  (FK -> `users.id` ON DELETE SET NULL), `ip_masked`, `user_agent_summary`, and
  composite index `ix_user_sessions_org_user_active`, safely backfilling pre-existing
  rows (`last_active_at = created_at`, empty client metadata strings, and
  `revoked_reason = 'legacy_revoked'` for previously revoked sessions) before applying
  NOT NULL constraints.
- Creates dedicated `auth_security_events` ledger table with outcome CHECK constraint
  and tenant/actor/type/HMAC indexes.

Downgrade data-discard notice (NOT zero-data-loss):
- Reversing `0009 -> 0008` drops `auth_security_events` (permanently discarding all
  recorded authentication/session security audit rows) and removes the WP-1 columns
  (`last_active_at`, `revoked_reason`, `revoked_by_user_id`, `ip_masked`,
  `user_agent_summary`) from `user_sessions`, while preserving core `user_sessions`
  rows (`id`, `organisation_id`, `user_id`, `token_hash`, `expires_at`, `revoked_at`,
  `created_at`).
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_p0b_wp1_session_hardening_and_security_audit"
down_revision: Union[str, None] = "0008_p0a_platform_admin_role_constraint"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")

    # 1. Add new columns as nullable first so existing `user_sessions` rows migrate safely.
    op.add_column(
        "user_sessions",
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "user_sessions",
        sa.Column("revoked_reason", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "user_sessions",
        sa.Column("revoked_by_user_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "user_sessions",
        sa.Column("ip_masked", sa.String(length=64), nullable=True, server_default=""),
    )
    op.add_column(
        "user_sessions",
        sa.Column("user_agent_summary", sa.String(length=255), nullable=True, server_default=""),
    )

    # 2. Deterministic backfill for any pre-existing `user_sessions` rows.
    op.execute(
        "UPDATE user_sessions SET last_active_at = created_at WHERE last_active_at IS NULL"
    )
    op.execute("UPDATE user_sessions SET ip_masked = '' WHERE ip_masked IS NULL")
    op.execute(
        "UPDATE user_sessions SET user_agent_summary = '' WHERE user_agent_summary IS NULL"
    )
    op.execute(
        "UPDATE user_sessions SET revoked_reason = 'legacy_revoked' "
        "WHERE revoked_at IS NOT NULL AND revoked_reason IS NULL"
    )

    # 3. Enforce NOT NULL constraints, FK (`revoked_by_user_id` -> `users.id`), and index.
    if is_sqlite:
        with op.batch_alter_table("user_sessions") as batch_op:
            batch_op.alter_column(
                "last_active_at",
                existing_type=sa.DateTime(timezone=True),
                nullable=False,
            )
            batch_op.alter_column(
                "ip_masked",
                existing_type=sa.String(length=64),
                nullable=False,
                server_default="",
            )
            batch_op.alter_column(
                "user_agent_summary",
                existing_type=sa.String(length=255),
                nullable=False,
                server_default="",
            )
            batch_op.create_foreign_key(
                "fk_user_sessions_revoked_by_user_id",
                "users",
                ["revoked_by_user_id"],
                ["id"],
                ondelete="SET NULL",
            )
    else:
        op.alter_column(
            "user_sessions",
            "last_active_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )
        op.alter_column(
            "user_sessions",
            "ip_masked",
            existing_type=sa.String(length=64),
            nullable=False,
            server_default="",
        )
        op.alter_column(
            "user_sessions",
            "user_agent_summary",
            existing_type=sa.String(length=255),
            nullable=False,
            server_default="",
        )
        op.create_foreign_key(
            "fk_user_sessions_revoked_by_user_id",
            "user_sessions",
            "users",
            ["revoked_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_index(
        "ix_user_sessions_org_user_active",
        "user_sessions",
        ["organisation_id", "user_id", "revoked_at", "last_active_at"],
    )

    # 4. Create dedicated authentication & session security audit table.
    op.create_table(
        "auth_security_events",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column(
            "organisation_id",
            sa.String(length=36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "actor_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "session_id",
            sa.String(length=36),
            sa.ForeignKey("user_sessions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("email_hmac", sa.String(length=64), nullable=True),
        sa.Column("ip_hmac", sa.String(length=64), nullable=True),
        sa.Column("ip_masked", sa.String(length=64), nullable=False, server_default=""),
        sa.Column(
            "user_agent_summary", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('success','failure','denied','revoked')",
            name="ck_auth_sec_events_outcome",
        ),
    )
    op.create_index(
        "ix_auth_sec_events_org_created",
        "auth_security_events",
        ["organisation_id", "created_at"],
    )
    op.create_index(
        "ix_auth_sec_events_user_created",
        "auth_security_events",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_auth_sec_events_type_created",
        "auth_security_events",
        ["event_type", "created_at"],
    )
    op.create_index(
        "ix_auth_sec_events_email_hmac_created",
        "auth_security_events",
        ["email_hmac", "created_at"],
    )
    op.create_index(
        "ix_auth_sec_events_ip_hmac_created",
        "auth_security_events",
        ["ip_hmac", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    op.drop_index("ix_auth_sec_events_ip_hmac_created", table_name="auth_security_events")
    op.drop_index("ix_auth_sec_events_email_hmac_created", table_name="auth_security_events")
    op.drop_index("ix_auth_sec_events_type_created", table_name="auth_security_events")
    op.drop_index("ix_auth_sec_events_user_created", table_name="auth_security_events")
    op.drop_index("ix_auth_sec_events_org_created", table_name="auth_security_events")
    op.drop_table("auth_security_events")

    op.drop_index("ix_user_sessions_org_user_active", table_name="user_sessions")

    if is_sqlite:
        with op.batch_alter_table("user_sessions") as batch_op:
            batch_op.drop_constraint("fk_user_sessions_revoked_by_user_id", type_="foreignkey")
            batch_op.drop_column("user_agent_summary")
            batch_op.drop_column("ip_masked")
            batch_op.drop_column("revoked_by_user_id")
            batch_op.drop_column("revoked_reason")
            batch_op.drop_column("last_active_at")
    else:
        op.drop_constraint(
            "fk_user_sessions_revoked_by_user_id", "user_sessions", type_="foreignkey"
        )
        op.drop_column("user_sessions", "user_agent_summary")
        op.drop_column("user_sessions", "ip_masked")
        op.drop_column("user_sessions", "revoked_by_user_id")
        op.drop_column("user_sessions", "revoked_reason")
        op.drop_column("user_sessions", "last_active_at")
