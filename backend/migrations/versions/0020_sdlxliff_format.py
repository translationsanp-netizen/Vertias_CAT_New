"""Extend the delivery check constraint for the SDLXLIFF (SDL Trados Studio) workflow.

Revision ID: 0020_sdlxliff_format
Revises: 0019_gettext_resx
Create Date: 2026-10-27 18:00:00.000000+00:00

Upgrade behavior:
1. Extends `export_deliveries.ck_deliveries_format` to permit `'sdlxliff'` so an SDLXLIFF
   deliverable is recorded as what it actually is (a Studio bilingual file) instead of being
   mislabelled `'xliff12'` or `'docx'`.
2. `processing_jobs.ck_jobs_type` is intentionally unchanged: the SDLXLIFF filter reuses the
   existing generic `'export_document'` job type, exactly like the YAML (0018) and
   gettext/RESX (0019) workflows.

Downgrade behavior (`0020 -> 0019`):
- Fails closed without mutating or deleting rows if historical SDLXLIFF delivery records exist
  (`export_deliveries.export_format = 'sdlxliff'`).
- Otherwise restores the exact `0019` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_sdlxliff_format"
down_revision: str | None = "0019_gettext_resx"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12'"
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
    sdlxliff_deliveries = (
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'sdlxliff'"
            )
        ).scalar()
        or 0
    )
    if sdlxliff_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0020_sdlxliff_format: "
            f"{sdlxliff_deliveries} SDLXLIFF delivery record(s) exist."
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
