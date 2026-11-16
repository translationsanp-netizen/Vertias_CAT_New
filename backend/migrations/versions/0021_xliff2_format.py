"""Extend the delivery check constraint for the OASIS XLIFF 2.0 workflow.

Revision ID: 0021_xliff2_format
Revises: 0020_sdlxliff_format
Create Date: 2026-10-27 21:00:00.000000+00:00

Upgrade behavior:
1. Extends `export_deliveries.ck_deliveries_format` to permit `'xliff2'` so an XLIFF 2.0
   deliverable is recorded as what it actually is instead of being mislabelled `'xliff12'`.
2. `processing_jobs.ck_jobs_type` is intentionally unchanged: the XLIFF 2.0 filter reuses the
   existing generic `'export_document'` job type, exactly like the YAML (0018),
   gettext/RESX (0019) and SDLXLIFF (0020) workflows.

Downgrade behavior (`0021 -> 0020`):
- Fails closed without mutating or deleting rows if historical XLIFF 2.0 delivery records
  exist (`export_deliveries.export_format = 'xliff2'`).
- Otherwise restores the exact `0020` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_xliff2_format"
down_revision: str | None = "0020_sdlxliff_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff'"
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
    xliff2_deliveries = (
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'xliff2'"
            )
        ).scalar()
        or 0
    )
    if xliff2_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0021_xliff2_format: "
            f"{xliff2_deliveries} XLIFF 2.0 delivery record(s) exist."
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
