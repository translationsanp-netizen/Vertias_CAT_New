"""Add Release 2 Increment 3 controlled delivery packages, client handover memberships,
exact document revision watermarks, and immutable delivery lifecycle audit events.

Revision ID: 0007_delivery_packages_handover_and_lifecycle
Revises: 0006_review_tracked_changes_and_governance
Create Date: 2026-11-04 08:30:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_delivery_packages_handover_and_lifecycle"
down_revision: Union[str, None] = "0006_review_tracked_changes_and_governance"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")
    big_int = sa.Integer() if is_sqlite else sa.BigInteger()

    if is_sqlite:
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_constraint("ck_users_role", type_="check")
            batch_op.create_check_constraint(
                "ck_users_role",
                "role IN ('admin','pm','translator','reviewer','client')",
            )
        with op.batch_alter_table("artifacts") as batch_op:
            batch_op.drop_constraint("ck_artifacts_kind", type_="check")
            batch_op.create_check_constraint(
                "ck_artifacts_kind",
                "kind IN ('source','skeleton','preview','export','xliff_export','report','tm_import','term_import','delivery_package','delivery_manifest','delivery_support')",
            )
    else:
        op.drop_constraint("ck_users_role", "users", type_="check")
        op.create_check_constraint(
            "ck_users_role",
            "users",
            "role IN ('admin','pm','translator','reviewer','client')",
        )
        op.drop_constraint("ck_artifacts_kind", "artifacts", type_="check")
        op.create_check_constraint(
            "ck_artifacts_kind",
            "artifacts",
            "kind IN ('source','skeleton','preview','export','xliff_export','report','tm_import','term_import','delivery_package','delivery_manifest','delivery_support')",
        )

    with op.batch_alter_table("document_review_decisions") as batch_op:
        batch_op.add_column(
            sa.Column("approved_revision_no", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("content_sha256", sa.String(64), nullable=False, server_default="")
        )

    with op.batch_alter_table("source_file_versions") as batch_op:
        batch_op.add_column(sa.Column("approved_decision_id", sa.String(36), nullable=True))
        batch_op.add_column(
            sa.Column("approved_revision_no", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("approved_content_sha256", sa.String(64), nullable=False, server_default="")
        )
        batch_op.add_column(sa.Column("approved_by_id", sa.String(36), nullable=True))
        batch_op.add_column(sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column("delivered_revision_no", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_sfv_approved_by",
            "users",
            ["approved_by_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "project_client_memberships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("can_acknowledge", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "granted_by_id",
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
        sa.UniqueConstraint("project_id", "user_id", name="uq_proj_client_member"),
    )
    op.create_index(
        "ix_proj_client_user",
        "project_client_memberships",
        ["user_id", "organisation_id"],
    )

    op.create_table(
        "delivery_packages",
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
        sa.Column("delivery_ref", sa.String(64), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(32), nullable=False, server_default="prepared"),
        sa.Column("source_locale", sa.String(32), nullable=False),
        sa.Column("target_locale", sa.String(32), nullable=False),
        sa.Column("client_name", sa.String(255), nullable=False, server_default=""),
        sa.Column(
            "recipient_user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("recipient_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("recipient_email", sa.String(255), nullable=False, server_default=""),
        sa.Column("recipient_organisation", sa.String(255), nullable=False, server_default=""),
        sa.Column("delivery_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("internal_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("include_xliff", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "package_artifact_id",
            sa.String(36),
            sa.ForeignKey("artifacts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "manifest_artifact_id",
            sa.String(36),
            sa.ForeignKey("artifacts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("manifest_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("package_filename", sa.String(512), nullable=False, server_default=""),
        sa.Column("package_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("package_size_bytes", big_int, nullable=False, server_default="0"),
        sa.Column("document_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_words", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "supersedes_package_id",
            sa.String(36),
            sa.ForeignKey("delivery_packages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "superseded_by_package_id",
            sa.String(36),
            sa.ForeignKey("delivery_packages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revision_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "prepared_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "ready_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "delivered_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "acknowledged_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("acknowledged_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("acknowledgement_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("revised_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint(
            "status IN ('prepared','ready','delivered','acknowledged','revised')",
            name="ck_delivery_pkg_status",
        ),
        sa.CheckConstraint("revision_number >= 1", name="ck_delivery_pkg_rev_pos"),
        sa.UniqueConstraint("organisation_id", "delivery_ref", name="uq_delivery_pkg_org_ref"),
    )
    op.create_index(
        "ix_delivery_pkg_org_status_created",
        "delivery_packages",
        ["organisation_id", "status", "prepared_at"],
    )
    op.create_index(
        "ix_delivery_pkg_proj_created",
        "delivery_packages",
        ["project_id", "prepared_at"],
    )
    op.create_index(
        "ix_delivery_pkg_recipient",
        "delivery_packages",
        ["recipient_user_id", "status"],
    )

    op.create_table(
        "delivery_package_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "package_id",
            sa.String(36),
            sa.ForeignKey("delivery_packages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_kind", sa.String(32), nullable=False, server_default="deliverable"),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("document_models.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "source_file_version_id",
            sa.String(36),
            sa.ForeignKey("source_file_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "approval_decision_id",
            sa.String(36),
            sa.ForeignKey("document_review_decisions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "export_delivery_id",
            sa.String(36),
            sa.ForeignKey("export_deliveries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "artifact_id",
            sa.String(36),
            sa.ForeignKey("artifacts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("logical_filename", sa.String(512), nullable=False),
        sa.Column("deliverable_filename", sa.String(512), nullable=False),
        sa.Column("archive_member_path", sa.String(512), nullable=False),
        sa.Column("file_format", sa.String(32), nullable=False),
        sa.Column("source_locale", sa.String(32), nullable=False, server_default=""),
        sa.Column("target_locale", sa.String(32), nullable=False, server_default=""),
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("approved_revision_no", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("approved_content_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("segment_revisions_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column(
            "approved_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("approved_by_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_segments", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_words", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", big_int, nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
        sa.CheckConstraint(
            "item_kind IN ('deliverable','xliff','supporting')",
            name="ck_delivery_item_kind",
        ),
    )
    op.create_index(
        "ix_delivery_items_pkg",
        "delivery_package_items",
        ["package_id", "item_kind"],
    )
    op.create_index(
        "ix_delivery_items_doc",
        "delivery_package_items",
        ["document_id", "created_at"],
    )
    op.create_index(
        "ix_delivery_items_artifact",
        "delivery_package_items",
        ["artifact_id"],
    )

    op.create_table(
        "delivery_lifecycle_events",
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
            "package_id",
            sa.String(36),
            sa.ForeignKey("delivery_packages.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("document_models.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "source_file_version_id",
            sa.String(36),
            sa.ForeignKey("source_file_versions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("from_state", sa.String(32), nullable=False, server_default=""),
        sa.Column("to_state", sa.String(32), nullable=False, server_default=""),
        sa.Column(
            "actor_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("actor_role", sa.String(32), nullable=False, server_default=""),
        sa.Column("client_visible", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.current_timestamp(),
        ),
    )
    op.create_index(
        "ix_dlv_events_pkg_created",
        "delivery_lifecycle_events",
        ["package_id", "created_at"],
    )
    op.create_index(
        "ix_dlv_events_doc_created",
        "delivery_lifecycle_events",
        ["document_id", "created_at"],
    )
    op.create_index(
        "ix_dlv_events_org_created",
        "delivery_lifecycle_events",
        ["organisation_id", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    op.drop_index("ix_dlv_events_org_created", table_name="delivery_lifecycle_events")
    op.drop_index("ix_dlv_events_doc_created", table_name="delivery_lifecycle_events")
    op.drop_index("ix_dlv_events_pkg_created", table_name="delivery_lifecycle_events")
    op.drop_table("delivery_lifecycle_events")

    op.drop_index("ix_delivery_items_artifact", table_name="delivery_package_items")
    op.drop_index("ix_delivery_items_doc", table_name="delivery_package_items")
    op.drop_index("ix_delivery_items_pkg", table_name="delivery_package_items")
    op.drop_table("delivery_package_items")

    op.drop_index("ix_delivery_pkg_recipient", table_name="delivery_packages")
    op.drop_index("ix_delivery_pkg_proj_created", table_name="delivery_packages")
    op.drop_index("ix_delivery_pkg_org_status_created", table_name="delivery_packages")
    op.drop_table("delivery_packages")

    op.drop_index("ix_proj_client_user", table_name="project_client_memberships")
    op.drop_table("project_client_memberships")

    with op.batch_alter_table("source_file_versions") as batch_op:
        batch_op.drop_constraint("fk_sfv_approved_by", type_="foreignkey")
        batch_op.drop_column("acknowledged_at")
        batch_op.drop_column("delivered_at")
        batch_op.drop_column("delivered_revision_no")
        batch_op.drop_column("approved_at")
        batch_op.drop_column("approved_by_id")
        batch_op.drop_column("approved_content_sha256")
        batch_op.drop_column("approved_revision_no")
        batch_op.drop_column("approved_decision_id")

    with op.batch_alter_table("document_review_decisions") as batch_op:
        batch_op.drop_column("content_sha256")
        batch_op.drop_column("approved_revision_no")

    op.execute(sa.text("DELETE FROM users WHERE role = 'client'"))
    op.execute(
        sa.text(
            "DELETE FROM artifacts WHERE kind IN ('delivery_package','delivery_manifest','delivery_support')"
        )
    )

    if is_sqlite:
        with op.batch_alter_table("artifacts") as batch_op:
            batch_op.drop_constraint("ck_artifacts_kind", type_="check")
            batch_op.create_check_constraint(
                "ck_artifacts_kind",
                "kind IN ('source','skeleton','preview','export','xliff_export','report','tm_import','term_import')",
            )
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_constraint("ck_users_role", type_="check")
            batch_op.create_check_constraint(
                "ck_users_role",
                "role IN ('admin','pm','translator','reviewer')",
            )
    else:
        op.drop_constraint("ck_artifacts_kind", "artifacts", type_="check")
        op.create_check_constraint(
            "ck_artifacts_kind",
            "artifacts",
            "kind IN ('source','skeleton','preview','export','xliff_export','report','tm_import','term_import')",
        )
        op.drop_constraint("ck_users_role", "users", type_="check")
        op.create_check_constraint(
            "ck_users_role",
            "users",
            "role IN ('admin','pm','translator','reviewer')",
        )
