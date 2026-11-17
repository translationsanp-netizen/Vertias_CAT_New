"""Extend the delivery check constraint for the OASIS XLIFF 2.2 workflow.

Revision ID: 0026_xliff22_format
Revises: 0025_xliff21_format
Create Date: 2026-10-27 12:00:00.000000+00:00

Upgrade behavior:
1. Extends ``export_deliveries.ck_deliveries_format`` to permit ``'xliff22'`` so an OASIS
   XLIFF 2.2 deliverable is recorded as what it actually is. XLIFF 2.2 (Committee
   Specification, 13 March 2025) moved the core vocabulary to
   ``urn:oasis:names:tc:xliff:document:2.2`` and introduced the Plural/Gender/Select module,
   so recording it as ``export_format='xliff2'`` or ``'xliff21'`` would mislabel every 2.2
   delivery — the same problem 0025 solved for XLIFF 2.1, 0024 for Wordfast TXLF, 0023 for
   Phrase MXLIFF, 0022 for memoQ MQXLIFF and 0021 for XLIFF 2.0.
2. ``processing_jobs.ck_jobs_type`` is intentionally unchanged: the XLIFF 2.2 filter reuses
   the existing generic ``'export_document'`` job type, exactly like every previous
   specialist interchange workflow.
3. Nothing else is touched: no table creation, no column change, no data migration, no
   staging-only branch. The constraint is dropped and re-created with the superset value list,
   so every existing row stays valid.

Downgrade behavior (``0026 -> 0025``):
- Fails closed without mutating or deleting rows if historical XLIFF 2.2 delivery records
  exist (``export_deliveries.export_format = 'xliff22'``).
- Otherwise restores the exact ``0025`` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_xliff22_format"
down_revision: str | None = "0025_xliff21_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf','xliff21',"
    "'xliff22'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf','xliff21'"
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
    xliff22_deliveries = (
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'xliff22'"
            )
        ).scalar()
        or 0
    )
    if xliff22_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0026_xliff22_format: "
            f"{xliff22_deliveries} XLIFF 2.2 delivery record(s) exist."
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
