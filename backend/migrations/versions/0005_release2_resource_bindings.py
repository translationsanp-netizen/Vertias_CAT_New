"""Add Release 2 multi-TM and multi-termbase project resource cascade bindings.

Revision ID: 0005_release2_resource_bindings
Revises: 0004_release1_performance_indexes
Create Date: 2026-11-03 11:30:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_release2_resource_bindings"
down_revision: Union[str, None] = "0004_release1_performance_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")

    op.create_table(
        "project_tm_bindings",
        sa.Column("id", sa.String(48), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "tm_id",
            sa.String(36),
            sa.ForeignKey("translation_memories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_writable", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("penalty", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint("priority >= 1", name="ck_proj_tm_binding_priority_pos"),
        sa.CheckConstraint("penalty >= 0 AND penalty <= 30", name="ck_proj_tm_binding_penalty_range"),
        sa.UniqueConstraint("project_id", "tm_id", name="uq_proj_tm_binding"),
    )
    op.create_index(
        "ix_proj_tm_bindings_project_prio",
        "project_tm_bindings",
        ["project_id", "priority"],
    )

    op.create_table(
        "project_termbase_bindings",
        sa.Column("id", sa.String(48), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "termbase_id",
            sa.String(36),
            sa.ForeignKey("termbases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint("priority >= 1", name="ck_proj_tb_binding_priority_pos"),
        sa.UniqueConstraint("project_id", "termbase_id", name="uq_proj_tb_binding"),
    )
    op.create_index(
        "ix_proj_tb_bindings_project_prio",
        "project_termbase_bindings",
        ["project_id", "priority"],
    )

    # Backfill existing primary_tm_id / primary_termbase_id links using ANSI SQL
    op.execute(
        """
        INSERT INTO project_tm_bindings (id, project_id, tm_id, priority, is_writable, penalty)
        SELECT 'ptm:' || p.id, p.id, p.primary_tm_id, 1, tm.is_writable, 0
        FROM projects p
        JOIN translation_memories tm ON tm.id = p.primary_tm_id
        WHERE p.primary_tm_id IS NOT NULL
        """
    )
    op.execute(
        """
        INSERT INTO project_termbase_bindings (id, project_id, termbase_id, priority)
        SELECT 'ptb:' || p.id, p.id, p.primary_termbase_id, 1
        FROM projects p
        JOIN termbases tb ON tb.id = p.primary_termbase_id
        WHERE p.primary_termbase_id IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_index("ix_proj_tb_bindings_project_prio", table_name="project_termbase_bindings")
    op.drop_table("project_termbase_bindings")
    op.drop_index("ix_proj_tm_bindings_project_prio", table_name="project_tm_bindings")
    op.drop_table("project_tm_bindings")
