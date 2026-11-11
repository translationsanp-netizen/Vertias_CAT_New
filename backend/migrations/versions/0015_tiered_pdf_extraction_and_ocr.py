"""Add Phase 4 PDF page provenance table and extend job/delivery check constraints.

Revision ID: 0015_tiered_pdf_extraction_and_ocr
Revises: 0014_visual_rendering_sidecar
Create Date: 2026-11-12 10:00:00.000000+00:00

Upgrade behavior:
1. Extends `processing_jobs.ck_jobs_type` to permit `'export_pdf_translated_docx'` and
   `'pdf_ocr_reprocess'` jobs.
2. Extends `export_deliveries.ck_deliveries_format` to permit `'pdf_translated_docx'`.
3. Creates `pdf_document_pages` storing per-page PDF dimensions, coordinate origin,
   embedded/invisible-layer/image inventory, `native`/`ocr`/`hybrid` provenance,
   honest OCR confidence & engine metadata, block/line/word bounding boxes, warnings,
   and optional source-page preview PNG artifact references.

Downgrade behavior (`0015 -> 0014`):
- Fails closed without mutating or deleting any rows if historical Phase 4 PDF/OCR
  records exist (`pdf_document_pages`, `source_file_versions.detected_format = 'pdf'`,
  `document_models.format = 'pdf'`, `export_deliveries.export_format = 'pdf_translated_docx'`,
  or `processing_jobs.job_type IN ('export_pdf_translated_docx', 'pdf_ocr_reprocess')`).
- Cleanly drops `pdf_document_pages` and restores `0014` constraints on both SQLite
  and PostgreSQL 16 when empty.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0015_tiered_pdf_extraction_and_ocr"
down_revision: Union[str, None] = "0014_visual_rendering_sidecar"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_JOBS_TYPE_EXPR = (
    "job_type IN ("
    "'ingest','export_docx','export_document','export_xlsx','export_pptx',"
    "'export_html','export_xml','export_md','export_json','export_pdf_translated_docx',"
    "'export_xliff','tm_import','term_import','render_preview','pdf_ocr_reprocess'"
    ")"
)
_OLD_JOBS_TYPE_EXPR = (
    "job_type IN ("
    "'ingest','export_docx','export_document','export_xlsx','export_pptx',"
    "'export_html','export_xml','export_md','export_json','export_xliff',"
    "'tm_import','term_import','render_preview'"
    ")"
)

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','pdf_translated_docx','xliff12'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','xliff12'"
    ")"
)


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    if is_sqlite:
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.drop_constraint("ck_jobs_type", type_="check")
            batch_op.create_check_constraint("ck_jobs_type", _NEW_JOBS_TYPE_EXPR)
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint("ck_deliveries_format", _NEW_DELIVERIES_FORMAT_EXPR)
    else:
        op.drop_constraint("ck_jobs_type", "processing_jobs", type_="check")
        op.create_check_constraint("ck_jobs_type", "processing_jobs", _NEW_JOBS_TYPE_EXPR)
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format", "export_deliveries", _NEW_DELIVERIES_FORMAT_EXPR
        )

    op.create_table(
        "pdf_document_pages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organisation_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("source_file_version_id", sa.String(length=36), nullable=False),
        sa.Column("source_artifact_id", sa.String(length=36), nullable=False),
        sa.Column("page_index", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("width_pt", sa.Float(), nullable=False),
        sa.Column("height_pt", sa.Float(), nullable=False),
        sa.Column("rotation_deg", sa.Integer(), nullable=False),
        sa.Column("coord_origin", sa.String(length=32), nullable=False),
        sa.Column("has_embedded_text", sa.Boolean(), nullable=False),
        sa.Column("has_invisible_text_layer", sa.Boolean(), nullable=False),
        sa.Column("has_images", sa.Boolean(), nullable=False),
        sa.Column("image_count", sa.Integer(), nullable=False),
        sa.Column("image_coverage_ratio", sa.Float(), nullable=False),
        sa.Column("is_ocr_candidate", sa.Boolean(), nullable=False),
        sa.Column("duplicate_layer_suppressed", sa.Boolean(), nullable=False),
        sa.Column("extraction_method", sa.String(length=24), nullable=False),
        sa.Column("extraction_status", sa.String(length=32), nullable=False),
        sa.Column("native_char_count", sa.Integer(), nullable=False),
        sa.Column("ocr_char_count", sa.Integer(), nullable=False),
        sa.Column("extracted_block_count", sa.Integer(), nullable=False),
        sa.Column("extracted_segment_count", sa.Integer(), nullable=False),
        sa.Column("ocr_confidence_mean", sa.Float(), nullable=True),
        sa.Column("ocr_confidence_min", sa.Float(), nullable=True),
        sa.Column("ocr_engine", sa.String(length=64), nullable=True),
        sa.Column("ocr_engine_version", sa.String(length=64), nullable=True),
        sa.Column("ocr_lang_packs", sa.String(length=128), nullable=True),
        sa.Column("preview_image_artifact_id", sa.String(length=36), nullable=True),
        sa.Column("blocks_json", sa.JSON(), nullable=False),
        sa.Column("warnings_json", sa.JSON(), nullable=False),
        sa.Column("diagnostics_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("page_index >= 0", name="ck_pdf_pages_index_nonneg"),
        sa.CheckConstraint("page_number >= 1", name="ck_pdf_pages_number_pos"),
        sa.CheckConstraint("width_pt > 0 AND height_pt > 0", name="ck_pdf_pages_dims_pos"),
        sa.CheckConstraint("rotation_deg IN (0, 90, 180, 270)", name="ck_pdf_pages_rotation"),
        sa.CheckConstraint(
            "extraction_method IN ('native','ocr','hybrid','unreadable')",
            name="ck_pdf_pages_method",
        ),
        sa.CheckConstraint(
            "extraction_status IN ('ready','low_confidence','ocr_required_unavailable','unreadable','failed')",
            name="ck_pdf_pages_status",
        ),
        sa.CheckConstraint(
            "image_count >= 0 AND native_char_count >= 0 AND ocr_char_count >= 0 "
            "AND extracted_block_count >= 0 AND extracted_segment_count >= 0",
            name="ck_pdf_pages_counts_nonneg",
        ),
        sa.CheckConstraint(
            "(ocr_confidence_mean IS NULL OR (ocr_confidence_mean >= 0.0 AND ocr_confidence_mean <= 100.0)) "
            "AND (ocr_confidence_min IS NULL OR (ocr_confidence_min >= 0.0 AND ocr_confidence_min <= 100.0))",
            name="ck_pdf_pages_ocr_conf_range",
        ),
        sa.ForeignKeyConstraint(["organisation_id"], ["organisations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["document_models.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_file_version_id"], ["source_file_versions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["source_artifact_id"], ["artifacts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["preview_image_artifact_id"], ["artifacts.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "page_number", name="uq_pdf_pages_doc_number"),
        sa.UniqueConstraint("document_id", "page_index", name="uq_pdf_pages_doc_index"),
    )
    op.create_index(
        "ix_pdf_pages_org_doc",
        "pdf_document_pages",
        ["organisation_id", "document_id"],
    )
    op.create_index(
        "ix_pdf_pages_sfv",
        "pdf_document_pages",
        ["source_file_version_id"],
    )
    op.create_index(
        "ix_pdf_pages_preview_artifact",
        "pdf_document_pages",
        ["preview_image_artifact_id"],
    )


def _assert_safe_downgrade_to_0014(bind: sa.Connection) -> None:
    checks: tuple[tuple[str, str], ...] = (
        ("pdf_document_pages", "SELECT COUNT(*) FROM pdf_document_pages"),
        (
            "source_file_versions.pdf",
            "SELECT COUNT(*) FROM source_file_versions WHERE detected_format = 'pdf'",
        ),
        (
            "document_models.pdf",
            "SELECT COUNT(*) FROM document_models WHERE format = 'pdf'",
        ),
        (
            "export_deliveries.pdf_translated_docx",
            "SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'pdf_translated_docx'",
        ),
        (
            "processing_jobs.phase4_pdf_ocr",
            "SELECT COUNT(*) FROM processing_jobs "
            "WHERE job_type IN ('export_pdf_translated_docx', 'pdf_ocr_reprocess')",
        ),
    )
    blockers: list[str] = []
    for label, sql in checks:
        cnt = int(bind.execute(sa.text(sql)).scalar_one() or 0)
        if cnt > 0:
            blockers.append(f"{label} ({cnt} row(s))")
    if blockers:
        raise RuntimeError(
            "Refusing to downgrade migration 0015_tiered_pdf_extraction_and_ocr because "
            "Phase 4 PDF/OCR records exist: " + "; ".join(blockers)
        )


def downgrade() -> None:
    bind = op.get_bind()
    _assert_safe_downgrade_to_0014(bind)

    op.drop_index("ix_pdf_pages_preview_artifact", table_name="pdf_document_pages")
    op.drop_index("ix_pdf_pages_sfv", table_name="pdf_document_pages")
    op.drop_index("ix_pdf_pages_org_doc", table_name="pdf_document_pages")
    op.drop_table("pdf_document_pages")

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint("ck_deliveries_format", _OLD_DELIVERIES_FORMAT_EXPR)
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.drop_constraint("ck_jobs_type", type_="check")
            batch_op.create_check_constraint("ck_jobs_type", _OLD_JOBS_TYPE_EXPR)
    else:
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format", "export_deliveries", _OLD_DELIVERIES_FORMAT_EXPR
        )
        op.drop_constraint("ck_jobs_type", "processing_jobs", type_="check")
        op.create_check_constraint("ck_jobs_type", "processing_jobs", _OLD_JOBS_TYPE_EXPR)
