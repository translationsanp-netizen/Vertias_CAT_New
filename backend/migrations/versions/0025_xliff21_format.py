"""Extend the delivery check constraint for the OASIS XLIFF 2.1 workflow.

Revision ID: 0025_xliff21_format
Revises: 0024_txlf_format
Create Date: 2026-10-27 10:00:00.000000+00:00

Upgrade behavior:
1. Extends `export_deliveries.ck_deliveries_format` to permit `'xliff21'` so an OASIS
   XLIFF 2.1 deliverable is recorded as what it actually is. XLIFF 2.1 shares the 2.0 core
   namespace (``urn:oasis:names:tc:xliff:document:2.0``) and the 2.0 core schema, so
   ``export_format='xliff2'`` would mislabel every 2.1 delivery — the same problem 0024
   solved for Wordfast TXLF, 0023 for Phrase MXLIFF, 0022 for memoQ MQXLIFF and 0021 for
   XLIFF 2.0.
2. `processing_jobs.ck_jobs_type` is intentionally unchanged: the XLIFF 2.1 filter reuses the
   existing generic `'export_document'` job type, exactly like the YAML (0018),
   gettext/RESX (0019), SDLXLIFF (0020), XLIFF 2.0 (0021), memoQ MQXLIFF (0022), Phrase
   MXLIFF (0023) and Wordfast TXLF (0024) workflows.

Downgrade behavior (`0025 -> 0024`):
- Fails closed without mutating or deleting rows if historical XLIFF 2.1 delivery records
  exist (`export_deliveries.export_format = 'xliff21'`).
- Otherwise restores the exact `0024` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_xliff21_format"
down_revision: str | None = "0024_txlf_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf','xliff21'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf'"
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
    xliff21_deliveries = (
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'xliff21'"
            )
        ).scalar()
        or 0
    )
    if xliff21_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0025_xliff21_format: "
            f"{xliff21_deliveries} XLIFF 2.1 delivery record(s) exist."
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
