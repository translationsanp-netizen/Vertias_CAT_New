"""Extend processing_jobs and export_deliveries check constraints for multi-format document pipeline.

Revision ID: 0013_multiformat_document_pipeline
Revises: 0012_p0b_wp4_enterprise_mfa
Create Date: 2026-11-11 08:00:00.000000+00:00

Upgrade behavior:
1. Extends `processing_jobs.ck_jobs_type` to permit native reconstruction jobs across all
   supported CAT document formats (`export_docx`, `export_document`, `export_xlsx`,
   `export_pptx`, `export_html`, `export_xml`, `export_md`, `export_json`) alongside
   `ingest`, `export_xliff`, `tm_import`, and `term_import`.
2. Extends `export_deliveries.ck_deliveries_format` to permit native deliverable records for
   `docx`, `xlsx`, `pptx`, `html`, `xml`, `md`, and `json` alongside `xliff12`.

Downgrade behavior (`0013 -> 0012`):
- Normalizes any post-v1 native export job/delivery rows back to `export_docx` / `docx`
  and restores the exact prior check constraints cleanly on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op


revision: str = "0013_multiformat_document_pipeline"
down_revision: Union[str, None] = "0012_p0b_wp4_enterprise_mfa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_JOBS_TYPE_EXPR = (
    "job_type IN ("
    "'ingest','export_docx','export_document','export_xlsx','export_pptx',"
    "'export_html','export_xml','export_md','export_json','export_xliff',"
    "'tm_import','term_import'"
    ")"
)
_OLD_JOBS_TYPE_EXPR = (
    "job_type IN ('ingest','export_docx','export_xliff','tm_import','term_import')"
)

_NEW_DELIVERIES_FMT_EXPR = (
    "export_format IN ('docx','xlsx','pptx','html','xml','md','json','xliff12')"
)
_OLD_DELIVERIES_FMT_EXPR = "export_format IN ('docx','xliff12')"


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    if is_sqlite:
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.drop_constraint("ck_jobs_type", type_="check")
            batch_op.create_check_constraint("ck_jobs_type", _NEW_JOBS_TYPE_EXPR)
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint("ck_deliveries_format", _NEW_DELIVERIES_FMT_EXPR)
    else:
        op.drop_constraint("ck_jobs_type", "processing_jobs", type_="check")
        op.create_check_constraint("ck_jobs_type", "processing_jobs", _NEW_JOBS_TYPE_EXPR)
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format",
            "export_deliveries",
            _NEW_DELIVERIES_FMT_EXPR,
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    op.execute(
        "UPDATE processing_jobs SET job_type = 'export_docx' "
        "WHERE job_type IN ('export_document','export_xlsx','export_pptx','export_html','export_xml','export_md','export_json')"
    )
    op.execute(
        "UPDATE export_deliveries SET export_format = 'docx' "
        "WHERE export_format IN ('xlsx','pptx','html','xml','md','json')"
    )

    if is_sqlite:
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.drop_constraint("ck_jobs_type", type_="check")
            batch_op.create_check_constraint("ck_jobs_type", _OLD_JOBS_TYPE_EXPR)
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint("ck_deliveries_format", _OLD_DELIVERIES_FMT_EXPR)
    else:
        op.drop_constraint("ck_jobs_type", "processing_jobs", type_="check")
        op.create_check_constraint("ck_jobs_type", "processing_jobs", _OLD_JOBS_TYPE_EXPR)
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format",
            "export_deliveries",
            _OLD_DELIVERIES_FMT_EXPR,
        )
