"""Add Tier-2 visual preview rendering tables and extend processing_jobs.ck_jobs_type.

Revision ID: 0014_visual_rendering_sidecar
Revises: 0013_multiformat_document_pipeline
Create Date: 2026-11-11 10:00:00.000000+00:00

Upgrade behavior:
1. Extends `processing_jobs.ck_jobs_type` to permit `'render_preview'` jobs.
2. Creates `visual_preview_renders` and `visual_preview_pages` linking Tier-2 headless
   LibreOffice visual layout renders and ordered page PNGs to `processing_jobs`, `artifacts`
   (`kind='preview'`), `document_models`, `source_file_versions`, `projects`, and `organisations`.

Downgrade behavior (`0014 -> 0013`):
- Fails closed without mutating or deleting any rows if historical Tier-2 visual preview
  records (`visual_preview_pages`, `visual_preview_renders`, `processing_jobs.job_type = 'render_preview'`,
  or `artifacts.kind = 'preview'`) exist.
- Cleanly drops `visual_preview_pages` and `visual_preview_renders` and restores
  `processing_jobs.ck_jobs_type` to `0013` on both SQLite and PostgreSQL 16 when empty.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0014_visual_rendering_sidecar"
down_revision: Union[str, None] = "0013_multiformat_document_pipeline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_JOBS_TYPE_EXPR = (
    "job_type IN ("
    "'ingest','export_docx','export_document','export_xlsx','export_pptx',"
    "'export_html','export_xml','export_md','export_json','export_xliff',"
    "'tm_import','term_import','render_preview'"
    ")"
)
_OLD_JOBS_TYPE_EXPR = (
    "job_type IN ("
    "'ingest','export_docx','export_document','export_xlsx','export_pptx',"
    "'export_html','export_xml','export_md','export_json','export_xliff',"
    "'tm_import','term_import'"
    ")"
)


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    if is_sqlite:
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.drop_constraint("ck_jobs_type", type_="check")
            batch_op.create_check_constraint("ck_jobs_type", _NEW_JOBS_TYPE_EXPR)
    else:
        op.drop_constraint("ck_jobs_type", "processing_jobs", type_="check")
        op.create_check_constraint("ck_jobs_type", "processing_jobs", _NEW_JOBS_TYPE_EXPR)

    op.create_table(
        "visual_preview_renders",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("source_file_version_id", sa.String(length=36), nullable=False),
        sa.Column("processing_job_id", sa.String(length=36), nullable=False),
        sa.Column("requested_by_id", sa.String(length=36), nullable=True),
        sa.Column("render_mode", sa.String(length=16), nullable=False),
        sa.Column("source_format", sa.String(length=32), nullable=False),
        sa.Column("support_status", sa.String(length=32), nullable=False),
        sa.Column("adapter_id", sa.String(length=64), nullable=True),
        sa.Column("content_watermark_sha256", sa.String(length=64), nullable=False),
        sa.Column("input_candidate_sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("dpi", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("pdf_artifact_id", sa.String(length=36), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("retryable", sa.Boolean(), nullable=False),
        sa.Column("warnings_json", sa.JSON(), nullable=False),
        sa.Column("font_telemetry_json", sa.JSON(), nullable=False),
        sa.Column("environment_json", sa.JSON(), nullable=False),
        sa.Column("diagnostics_json", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("render_mode IN ('target','source')", name="ck_vp_renders_mode"),
        sa.CheckConstraint(
            "support_status IN ('supported_native','supported_via_adapter')",
            name="ck_vp_renders_support_status",
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed')",
            name="ck_vp_renders_status",
        ),
        sa.CheckConstraint("dpi >= 72 AND dpi <= 300", name="ck_vp_renders_dpi"),
        sa.CheckConstraint("page_count >= 0", name="ck_vp_renders_page_count"),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["document_models.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_file_version_id"], ["source_file_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["processing_job_id"], ["processing_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["pdf_artifact_id"], ["artifacts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("processing_job_id"),
    )
    op.create_index(
        "ix_vp_renders_doc_mode_created",
        "visual_preview_renders",
        ["document_id", "render_mode", "created_at"],
    )
    op.create_index(
        "ix_vp_renders_status_created",
        "visual_preview_renders",
        ["status", "created_at"],
    )
    op.create_index(
        "ix_vp_renders_org_created",
        "visual_preview_renders",
        ["organisation_id", "created_at"],
    )
    op.create_index(
        "ix_vp_renders_pdf_artifact",
        "visual_preview_renders",
        ["pdf_artifact_id"],
    )

    op.create_table(
        "visual_preview_pages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("render_id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("image_artifact_id", sa.String(length=36), nullable=False),
        sa.Column("width_px", sa.Integer(), nullable=False),
        sa.Column("height_px", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "size_bytes",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("page_number >= 1", name="ck_vp_pages_number_pos"),
        sa.CheckConstraint("width_px >= 1", name="ck_vp_pages_width_pos"),
        sa.CheckConstraint("height_px >= 1", name="ck_vp_pages_height_pos"),
        sa.CheckConstraint("size_bytes >= 0", name="ck_vp_pages_size_nonneg"),
        sa.ForeignKeyConstraint(
            ["render_id"], ["visual_preview_renders.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["image_artifact_id"], ["artifacts.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("render_id", "page_number", name="uq_vp_pages_render_number"),
    )
    op.create_index(
        "ix_vp_pages_image_artifact",
        "visual_preview_pages",
        ["image_artifact_id"],
    )
    op.create_index(
        "ix_vp_pages_org_render",
        "visual_preview_pages",
        ["organisation_id", "render_id"],
    )


def _assert_safe_downgrade_to_0013(bind: sa.Connection) -> None:
    checks: tuple[tuple[str, str], ...] = (
        ("visual_preview_pages", "SELECT COUNT(*) FROM visual_preview_pages"),
        ("visual_preview_renders", "SELECT COUNT(*) FROM visual_preview_renders"),
        (
            "processing_jobs.render_preview",
            "SELECT COUNT(*) FROM processing_jobs WHERE job_type = 'render_preview'",
        ),
        (
            "artifacts.preview",
            "SELECT COUNT(*) FROM artifacts WHERE kind = 'preview'",
        ),
    )
    blockers: list[str] = []
    for label, sql in checks:
        cnt = int(bind.execute(sa.text(sql)).scalar_one() or 0)
        if cnt > 0:
            blockers.append(f"{label} ({cnt} row(s))")
    if blockers:
        raise RuntimeError(
            "Refusing to downgrade migration 0014_visual_rendering_sidecar because "
            "Tier-2 visual preview records exist: " + "; ".join(blockers)
        )


def downgrade() -> None:
    bind = op.get_bind()
    _assert_safe_downgrade_to_0013(bind)

    op.drop_index("ix_vp_pages_org_render", table_name="visual_preview_pages")
    op.drop_index("ix_vp_pages_image_artifact", table_name="visual_preview_pages")
    op.drop_table("visual_preview_pages")

    op.drop_index("ix_vp_renders_pdf_artifact", table_name="visual_preview_renders")
    op.drop_index("ix_vp_renders_org_created", table_name="visual_preview_renders")
    op.drop_index("ix_vp_renders_status_created", table_name="visual_preview_renders")
    op.drop_index("ix_vp_renders_doc_mode_created", table_name="visual_preview_renders")
    op.drop_table("visual_preview_renders")

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.drop_constraint("ck_jobs_type", type_="check")
            batch_op.create_check_constraint("ck_jobs_type", _OLD_JOBS_TYPE_EXPR)
    else:
        op.drop_constraint("ck_jobs_type", "processing_jobs", type_="check")
        op.create_check_constraint("ck_jobs_type", "processing_jobs", _OLD_JOBS_TYPE_EXPR)
