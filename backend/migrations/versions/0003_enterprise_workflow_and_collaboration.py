"""Add enterprise authentication sessions, project/document workflow assignments,
segment comments, export delivery ledger, and user notifications.

Revision ID: 0003_enterprise_workflow_and_collaboration
Revises: 0002_serverless_artifact_blobs
Create Date: 2026-10-28 06:30:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_enterprise_workflow_and_collaboration"
down_revision: Union[str, None] = "0002_serverless_artifact_blobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")
    big_int = sa.Integer() if is_sqlite else sa.BigInteger()

    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("password_hash", sa.String(255), nullable=True))
        batch_op.add_column(sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column("job_title", sa.String(128), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("locale_preference", sa.String(32), nullable=False, server_default="en-US"))
        batch_op.add_column(sa.Column("editor_preferences_json", sa.JSON(), nullable=False, server_default="{}"))

    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(sa.Column("client_name", sa.String(255), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("domain", sa.String(128), nullable=False, server_default="general"))
        batch_op.add_column(sa.Column("project_manager_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("default_translator_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("default_reviewer_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("due_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("qa_settings_json", sa.JSON(), nullable=False, server_default="{}"))
        batch_op.add_column(sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_projects_pm_user", "users", ["project_manager_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key(
            "fk_projects_def_translator", "users", ["default_translator_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key(
            "fk_projects_def_reviewer", "users", ["default_reviewer_id"], ["id"], ondelete="SET NULL"
        )

    with op.batch_alter_table("source_file_versions") as batch_op:
        batch_op.add_column(
            sa.Column("workflow_status", sa.String(32), nullable=False, server_default="in_translation")
        )
        batch_op.add_column(sa.Column("assigned_translator_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("assigned_reviewer_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("due_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.current_timestamp(),
            )
        )
        batch_op.create_foreign_key(
            "fk_sfv_assigned_translator", "users", ["assigned_translator_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key(
            "fk_sfv_assigned_reviewer", "users", ["assigned_reviewer_id"], ["id"], ondelete="SET NULL"
        )

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_user_sessions_user", "user_sessions", ["user_id", "revoked_at"])

    op.create_table(
        "segment_comments",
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
        sa.Column(
            "author_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("comment_kind", sa.String(32), nullable=False, server_default="comment"),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("resolved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "resolved_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "comment_kind IN ('comment','issue','review_feedback','return_for_correction')",
            name="ck_seg_comments_kind",
        ),
    )
    op.create_index("ix_seg_comments_doc", "segment_comments", ["document_id", "resolved"])
    op.create_index("ix_seg_comments_seg", "segment_comments", ["segment_id", "created_at"])

    op.create_table(
        "export_deliveries",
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
        sa.Column(
            "artifact_id",
            sa.String(36),
            sa.ForeignKey("artifacts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("export_format", sa.String(32), nullable=False),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", big_int, nullable=False, server_default="0"),
        sa.Column(
            "exported_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("qa_errors_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("qa_warnings_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("validation_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("export_format IN ('docx','xliff12')", name="ck_deliveries_format"),
    )
    op.create_index("ix_deliveries_project_created", "export_deliveries", ["project_id", "created_at"])
    op.create_index("ix_deliveries_doc_created", "export_deliveries", ["document_id", "created_at"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "recipient_user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(64), nullable=False, server_default="workflow"),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("link_path", sa.String(512), nullable=False, server_default="/dashboard"),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_notifications_recipient", "notifications", ["recipient_user_id", "is_read", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_notifications_recipient", table_name="notifications")
    op.drop_table("notifications")

    op.drop_index("ix_deliveries_doc_created", table_name="export_deliveries")
    op.drop_index("ix_deliveries_project_created", table_name="export_deliveries")
    op.drop_table("export_deliveries")

    op.drop_index("ix_seg_comments_seg", table_name="segment_comments")
    op.drop_index("ix_seg_comments_doc", table_name="segment_comments")
    op.drop_table("segment_comments")

    op.drop_index("ix_user_sessions_user", table_name="user_sessions")
    op.drop_table("user_sessions")

    with op.batch_alter_table("source_file_versions") as batch_op:
        batch_op.drop_constraint("fk_sfv_assigned_reviewer", type_="foreignkey")
        batch_op.drop_constraint("fk_sfv_assigned_translator", type_="foreignkey")
        batch_op.drop_column("updated_at")
        batch_op.drop_column("due_at")
        batch_op.drop_column("assigned_reviewer_id")
        batch_op.drop_column("assigned_translator_id")
        batch_op.drop_column("workflow_status")

    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_constraint("fk_projects_def_reviewer", type_="foreignkey")
        batch_op.drop_constraint("fk_projects_def_translator", type_="foreignkey")
        batch_op.drop_constraint("fk_projects_pm_user", type_="foreignkey")
        batch_op.drop_column("archived_at")
        batch_op.drop_column("qa_settings_json")
        batch_op.drop_column("due_at")
        batch_op.drop_column("default_reviewer_id")
        batch_op.drop_column("default_translator_id")
        batch_op.drop_column("project_manager_id")
        batch_op.drop_column("domain")
        batch_op.drop_column("client_name")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("editor_preferences_json")
        batch_op.drop_column("locale_preference")
        batch_op.drop_column("job_title")
        batch_op.drop_column("is_active")
        batch_op.drop_column("password_hash")
