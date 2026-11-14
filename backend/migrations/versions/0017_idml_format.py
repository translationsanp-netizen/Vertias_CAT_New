"""Extend job/delivery check constraints for the IDML (InDesign) specialist workflow.

Revision ID: 0017_idml_format
Revises: 0016_mt_llm_gateway
Create Date: 2026-10-27 12:00:00.000000+00:00

Upgrade behavior:
1. Extends `processing_jobs.ck_jobs_type` to permit `'export_idml'` jobs.
2. Extends `export_deliveries.ck_deliveries_format` to permit `'idml'` deliverables.

Downgrade behavior (`0017 -> 0016`):
- Fails closed without mutating or deleting rows if historical IDML records exist
  (`processing_jobs.job_type = 'export_idml'` or
  `export_deliveries.export_format = 'idml'`).
- Otherwise restores the exact `0016` constraints on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0017_idml_format"
down_revision: Union[str, None] = "0016_mt_llm_gateway"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_JOBS_TYPE_EXPR = (
    "job_type IN ("
    "'ingest','export_docx','export_document','export_xlsx','export_pptx',"
    "'export_html','export_xml','export_md','export_json','export_pdf_translated_docx',"
    "'export_idml','export_xliff','tm_import','term_import','render_preview',"
    "'pdf_ocr_reprocess'"
    ")"
)
_OLD_JOBS_TYPE_EXPR = (
    "job_type IN ("
    "'ingest','export_docx','export_document','export_xlsx','export_pptx',"
    "'export_html','export_xml','export_md','export_json','export_pdf_translated_docx',"
    "'export_xliff','tm_import','term_import','render_preview','pdf_ocr_reprocess'"
    ")"
)

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml',"
    "'pdf_translated_docx','xliff12'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','pdf_translated_docx','xliff12'"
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


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    idml_jobs = bind.execute(
        sa.text("SELECT COUNT(*) FROM processing_jobs WHERE job_type = 'export_idml'")
    ).scalar() or 0
    if idml_jobs:
        raise RuntimeError(
            "Refusing to downgrade migration 0017_idml_format: "
            f"{idml_jobs} IDML export job record(s) exist."
        )
    idml_deliveries = bind.execute(
        sa.text("SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'idml'")
    ).scalar() or 0
    if idml_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0017_idml_format: "
            f"{idml_deliveries} IDML delivery record(s) exist."
        )

    if is_sqlite:
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.drop_constraint("ck_jobs_type", type_="check")
            batch_op.create_check_constraint("ck_jobs_type", _OLD_JOBS_TYPE_EXPR)
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint("ck_deliveries_format", _OLD_DELIVERIES_FORMAT_EXPR)
    else:
        op.drop_constraint("ck_jobs_type", "processing_jobs", type_="check")
        op.create_check_constraint("ck_jobs_type", "processing_jobs", _OLD_JOBS_TYPE_EXPR)
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format", "export_deliveries", _OLD_DELIVERIES_FORMAT_EXPR
        )
