"""Extend the delivery check constraint for the Phrase/Memsource MXLIFF workflow.

Revision ID: 0023_mxliff_format
Revises: 0022_mqxliff_format
Create Date: 2026-10-27 12:00:00.000000+00:00

Upgrade behavior:
1. Extends `export_deliveries.ck_deliveries_format` to permit `'mxliff'` so a Phrase/Memsource
   bilingual deliverable is recorded as what it actually is instead of being mislabelled
   `'xliff12'` (Phrase confirmation/lock state and its text-token inline marks are not generic
   XLIFF, and they are not memoQ MQXLIFF either).
2. `processing_jobs.ck_jobs_type` is intentionally unchanged: the MXLIFF filter reuses the
   existing generic `'export_document'` job type, exactly like the YAML (0018), gettext/RESX
   (0019), SDLXLIFF (0020), XLIFF 2.0 (0021) and memoQ MQXLIFF (0022) workflows.

Downgrade behavior (`0023 -> 0022`):
- Fails closed without mutating or deleting rows if historical MXLIFF delivery records exist
  (`export_deliveries.export_format = 'mxliff'`).
- Otherwise restores the exact `0022` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_mxliff_format"
down_revision: str | None = "0022_mqxliff_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff'"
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
    mxliff_deliveries = (
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'mxliff'"
            )
        ).scalar()
        or 0
    )
    if mxliff_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0023_mxliff_format: "
            f"{mxliff_deliveries} Phrase/Memsource MXLIFF delivery record(s) exist."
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
