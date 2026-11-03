"""Add Release 2 Increment 2 persistent tracked changes, threaded comment collaboration,
and document review decision governance ledger.

Revision ID: 0006_review_tracked_changes_and_governance
Revises: 0005_release2_resource_bindings
Create Date: 2026-11-03 14:15:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_review_tracked_changes_and_governance"
down_revision: Union[str, None] = "0005_release2_resource_bindings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")

    with op.batch_alter_table("segment_comments") as batch_op:
        batch_op.add_column(sa.Column("parent_comment_id", sa.String(36), nullable=True))
        batch_op.add_column(
            sa.Column("mentioned_user_ids_json", sa.JSON(), nullable=False, server_default="[]")
        )
        batch_op.add_column(sa.Column("reopened_by", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_seg_comments_parent",
            "segment_comments",
            ["parent_comment_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.create_foreign_key(
            "fk_seg_comments_reopened_by",
            "users",
            ["reopened_by"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_seg_comments_parent", ["parent_comment_id"])

    op.create_table(
        "segment_tracked_changes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("document_models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "segment_id",
            sa.String(36),
            sa.ForeignKey("segments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("base_revision_no", sa.Integer(), nullable=False),
        sa.Column("created_revision_no", sa.Integer(), nullable=False),
        sa.Column("resolved_revision_no", sa.Integer(), nullable=True),
        sa.Column("change_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("change_type", sa.String(16), nullable=False),
        sa.Column("before_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("after_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("before_plain", sa.Text(), nullable=False, server_default=""),
        sa.Column("after_plain", sa.Text(), nullable=False, server_default=""),
        sa.Column("context_before", sa.String(128), nullable=False, server_default=""),
        sa.Column("context_after", sa.String(128), nullable=False, server_default=""),
        sa.Column("current_token_start", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("current_token_end", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("contains_tags", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column(
            "author_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column(
            "resolved_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=False, server_default=""),
        sa.CheckConstraint(
            "change_type IN ('insert','delete','replace')",
            name="ck_seg_tc_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending','accepted','rejected')",
            name="ck_seg_tc_status",
        ),
        sa.CheckConstraint(
            "base_revision_no >= 0 AND created_revision_no >= 1",
            name="ck_seg_tc_rev_nonneg",
        ),
    )
    op.create_index(
        "ix_seg_tc_doc_status",
        "segment_tracked_changes",
        ["document_id", "status"],
    )
    op.create_index(
        "ix_seg_tc_seg_status",
        "segment_tracked_changes",
        ["segment_id", "status", "change_order"],
    )

    op.create_table(
        "document_review_decisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("document_models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "source_file_version_id",
            sa.String(36),
            sa.ForeignKey("source_file_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("from_workflow_status", sa.String(32), nullable=False),
        sa.Column("to_workflow_status", sa.String(32), nullable=False),
        sa.Column(
            "reviewer_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("blocking_qa_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("overridden_qa_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "pending_tracked_changes_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("total_segments", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reviewed_segments", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint(
            "decision IN ('approved','rejected','returned_for_revision')",
            name="ck_doc_rev_dec_kind",
        ),
    )
    op.create_index(
        "ix_doc_rev_dec_doc_created",
        "document_review_decisions",
        ["document_id", "created_at"],
    )
    op.create_index(
        "ix_doc_rev_dec_org_created",
        "document_review_decisions",
        ["organisation_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_doc_rev_dec_org_created", table_name="document_review_decisions")
    op.drop_index("ix_doc_rev_dec_doc_created", table_name="document_review_decisions")
    op.drop_table("document_review_decisions")

    op.drop_index("ix_seg_tc_seg_status", table_name="segment_tracked_changes")
    op.drop_index("ix_seg_tc_doc_status", table_name="segment_tracked_changes")
    op.drop_table("segment_tracked_changes")

    with op.batch_alter_table("segment_comments") as batch_op:
        batch_op.drop_index("ix_seg_comments_parent")
        batch_op.drop_constraint("fk_seg_comments_reopened_by", type_="foreignkey")
        batch_op.drop_constraint("fk_seg_comments_parent", type_="foreignkey")
        batch_op.drop_column("reopened_at")
        batch_op.drop_column("reopened_by")
        batch_op.drop_column("mentioned_user_ids_json")
        batch_op.drop_column("parent_comment_id")
