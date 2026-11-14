"""Add Phase 5 MT/LLM gateway project settings and usage-attribution table.

Revision ID: 0016_mt_llm_gateway
Revises: 0015_tiered_pdf_extraction_and_ocr
Create Date: 2026-11-12 12:00:00.000000+00:00

Upgrade behavior:
1. Adds `projects.mt_settings_json` (JSON, NOT NULL, default `{}`) holding the
   project-level MT provider selection (`provider_id`, `model_id`, `enabled`).
   This column never stores provider secrets — those remain environment-configured.
2. Creates `mt_usage_events`: one metadata row per MT/LLM gateway request with
   organisation/project/document/actor ownership, correlation id, provider/model
   attribution, locale pair, outcome (`succeeded`/`failed`), optional error code,
   segment/char counts, optional token usage, latency and fallback origin.
   Rows never contain source/target text, prompts, payloads, or credentials.

Downgrade behavior (`0016 -> 0015`):
- Fails closed without mutating or deleting rows if any `mt_usage_events` records
  exist or any project has non-empty `mt_settings_json`.
- Otherwise drops `mt_usage_events` and `projects.mt_settings_json` cleanly on both
  SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0016_mt_llm_gateway"
down_revision: Union[str, None] = "0015_tiered_pdf_extraction_and_ocr"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    if is_sqlite:
        with op.batch_alter_table("projects") as batch_op:
            batch_op.add_column(
                sa.Column("mt_settings_json", sa.JSON(), nullable=False, server_default="{}")
            )
    else:
        op.add_column(
            "projects",
            sa.Column("mt_settings_json", sa.JSON(), nullable=False, server_default="{}"),
        )

    op.create_table(
        "mt_usage_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "organisation_id",
            sa.String(length=36),
            sa.ForeignKey("organisations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "document_id",
            sa.String(length=36),
            sa.ForeignKey("document_models.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "actor_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("provider_id", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column("source_locale", sa.String(length=32), nullable=False),
        sa.Column("target_locale", sa.String(length=32), nullable=False),
        sa.Column("request_kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("segment_count", sa.Integer(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("provider_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("fallback_from", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "request_kind IN ('single','batch')",
            name="ck_mt_usage_request_kind",
        ),
        sa.CheckConstraint(
            "status IN ('succeeded','failed')",
            name="ck_mt_usage_status",
        ),
        sa.CheckConstraint(
            "segment_count >= 0 AND char_count >= 0 AND provider_calls >= 0",
            name="ck_mt_usage_counts_nonneg",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_mt_usage_org_created", "mt_usage_events", ["organisation_id", "created_at"])
    op.create_index(
        "ix_mt_usage_project_created", "mt_usage_events", ["project_id", "created_at"]
    )
    op.create_index("ix_mt_usage_correlation", "mt_usage_events", ["correlation_id"])


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    usage_count = bind.execute(sa.text("SELECT COUNT(*) FROM mt_usage_events")).scalar() or 0
    if usage_count:
        raise RuntimeError(
            "Refusing to downgrade 0016_mt_llm_gateway: "
            f"{usage_count} MT usage event record(s) exist."
        )
    configured = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM projects WHERE mt_settings_json IS NOT NULL "
            "AND CAST(mt_settings_json AS TEXT) NOT IN ('{}', 'null')"
        )
    ).scalar() or 0
    if configured:
        raise RuntimeError(
            "Refusing to downgrade 0016_mt_llm_gateway: "
            f"{configured} project(s) have MT configuration."
        )

    op.drop_index("ix_mt_usage_correlation", table_name="mt_usage_events")
    op.drop_index("ix_mt_usage_project_created", table_name="mt_usage_events")
    op.drop_index("ix_mt_usage_org_created", table_name="mt_usage_events")
    op.drop_table("mt_usage_events")

    if is_sqlite:
        with op.batch_alter_table("projects") as batch_op:
            batch_op.drop_column("mt_settings_json")
    else:
        op.drop_column("projects", "mt_settings_json")
