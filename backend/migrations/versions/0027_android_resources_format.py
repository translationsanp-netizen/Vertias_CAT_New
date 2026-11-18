"""Extend the delivery check constraint for the Android localization resource workflow.

Revision ID: 0027_android_resources_format
Revises: 0026_xliff22_format
Create Date: 2026-10-27 14:00:00.000000+00:00

Upgrade behavior:
1. Extends ``export_deliveries.ck_deliveries_format`` to permit ``'android_resources'`` so an
   Android ``res/values`` deliverable is recorded as the specialist resource workflow it
   actually is. Android resource files keep the ``.xml`` extension but are **not** generic
   XML: collapsing plural quantity variants, ``translatable="false"`` protection or
   ``<xliff:g>`` payloads into ``export_format='xml'`` would mislabel every such delivery —
   the same reasoning 0026 applied to XLIFF 2.2, 0025 to XLIFF 2.1, 0024 to Wordfast TXLF,
   0023 to Phrase MXLIFF, 0022 to memoQ MQXLIFF and 0021 to XLIFF 2.0.
2. ``processing_jobs.ck_jobs_type`` is intentionally unchanged: the Android filter reuses the
   existing generic ``'export_document'`` job type, exactly like every previous specialist
   resource workflow.
3. Nothing else is touched: no table creation, no column change, no data migration, no
   staging-only branch. The constraint is dropped and re-created with the superset value
   list, so every existing row stays valid.

Downgrade behavior (``0027 -> 0026``):
- Fails closed without mutating or deleting rows if historical Android resource delivery
  records exist (``export_deliveries.export_format = 'android_resources'``).
- Otherwise restores the exact ``0026`` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_android_resources_format"
down_revision: str | None = "0026_xliff22_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf','xliff21',"
    "'xliff22','android_resources'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf','xliff21',"
    "'xliff22'"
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
    android_deliveries = (
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'android_resources'"
            )
        ).scalar()
        or 0
    )
    if android_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0027_android_resources_format: "
            f"{android_deliveries} Android resource delivery record(s) exist."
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
