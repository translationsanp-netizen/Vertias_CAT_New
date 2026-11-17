"""Extend the delivery check constraint for the Wordfast TXLF workflow.

Revision ID: 0024_txlf_format
Revises: 0023_mxliff_format
Create Date: 2026-11-17 09:00:00.000000+00:00

Upgrade behavior:
1. Extends `export_deliveries.ck_deliveries_format` to permit `'txlf'` so a Wordfast bilingual
   deliverable is recorded as what it actually is instead of being mislabelled `'xliff12'`
   (TXLF carries Wordfast's gs4tr lock/score state and its XLIFF 1.2 inline codes, which the
   generic XLIFF 1.2 interchange workflow does not model).
2. `processing_jobs.ck_jobs_type` is intentionally unchanged: the TXLF filter reuses the
   existing generic `'export_document'` job type, exactly like the YAML (0018), gettext/RESX
   (0019), SDLXLIFF (0020), XLIFF 2.0 (0021), memoQ MQXLIFF (0022) and Phrase MXLIFF (0023)
   workflows.

Downgrade behavior (`0024 -> 0023`):
- Fails closed without mutating or deleting rows if historical TXLF delivery records exist
  (`export_deliveries.export_format = 'txlf'`).
- Otherwise restores the exact `0023` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024_txlf_format"
down_revision: str | None = "0023_mxliff_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff'"
    ")"
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint(
                "ck_deliveries_format", _NEW_DELIVERIES_FORMAT_EXPR
            )
    else:
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format", "export_deliveries", _NEW_DELIVERIES_FORMAT_EXPR
        )


def downgrade() -> None:
    bind = op.get_bind()
    txlf_deliveries = (
        bind.execute(
            sa.text("SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'txlf'")
        ).scalar()
        or 0
    )
    if txlf_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0024_txlf_format: "
            f"{txlf_deliveries} Wordfast TXLF delivery record(s) exist."
        )

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint(
                "ck_deliveries_format", _OLD_DELIVERIES_FORMAT_EXPR
            )
    else:
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format", "export_deliveries", _OLD_DELIVERIES_FORMAT_EXPR
        )
