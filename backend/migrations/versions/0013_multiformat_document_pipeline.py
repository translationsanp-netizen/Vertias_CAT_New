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
- Fails closed without mutating any rows if historical records incompatible with schema `0012`
  exist (`processing_jobs`, `export_deliveries`, `source_file_versions`, `document_models`,
  or `delivery_package_items` referencing post-v1 formats `xlsx`, `pptx`, `html`, `xml`,
  `md`, `json`, or `export_document`).
- Never silently relabels multi-format history to `docx` / `export_docx`.
- Restores the exact prior `0001`/`0003` check constraints cleanly on both SQLite and
  PostgreSQL 16 when only `0012`-compatible records exist.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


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


def _assert_safe_downgrade_to_0012(bind: sa.Connection) -> None:
    """Abort downgrade before any DDL or data mutation if post-v1 multi-format records exist."""
    checks: tuple[tuple[str, str], ...] = (
        (
            "processing_jobs.job_type",
            "SELECT job_type, COUNT(*) FROM processing_jobs "
            "WHERE job_type NOT IN ('ingest','export_docx','export_xliff','tm_import','term_import') "
            "GROUP BY job_type ORDER BY job_type",
        ),
        (
            "export_deliveries.export_format",
            "SELECT export_format, COUNT(*) FROM export_deliveries "
            "WHERE export_format NOT IN ('docx','xliff12') "
            "GROUP BY export_format ORDER BY export_format",
        ),
        (
            "source_file_versions.detected_format",
            "SELECT detected_format, COUNT(*) FROM source_file_versions "
            "WHERE detected_format <> 'docx' "
            "GROUP BY detected_format ORDER BY detected_format",
        ),
        (
            "document_models.format",
            "SELECT format, COUNT(*) FROM document_models "
            "WHERE format <> 'docx' "
            "GROUP BY format ORDER BY format",
        ),
        (
            "delivery_package_items.file_format",
            "SELECT file_format, COUNT(*) FROM delivery_package_items "
            "WHERE item_kind = 'deliverable' AND file_format <> 'docx' "
            "GROUP BY file_format ORDER BY file_format",
        ),
    )

    blockers: list[str] = []
    for label, sql in checks:
        rows = bind.execute(sa.text(sql)).fetchall()
        if rows:
            summary = ", ".join(f"{val!r} ({int(cnt)} row(s))" for val, cnt in rows)
            blockers.append(f"{label}: {summary}")

    if blockers:
        raise RuntimeError(
            "Refusing to downgrade migration 0013_multiformat_document_pipeline -> "
            "0012_p0b_wp4_enterprise_mfa: non-v1 multi-format records exist and must not be "
            "silently relabeled or truncated. Incompatible records: "
            + "; ".join(blockers)
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    _assert_safe_downgrade_to_0012(bind)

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
