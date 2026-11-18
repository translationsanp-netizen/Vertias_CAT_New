"""Extend the delivery check constraint for the Apple localization workflows.

Revision ID: 0028_apple_localization_format
Revises: 0027_android_resources_format
Create Date: 2026-10-27 16:00:00.000000+00:00

Upgrade behavior:
1. Extends ``export_deliveries.ck_deliveries_format`` to permit ``'apple_strings'``,
   ``'apple_stringsdict'`` and ``'xcstrings'``. Each Apple deliverable is recorded as the
   specialist workflow it actually is, because all three keep extensions that the generic
   filters would mislabel:
   ``.strings`` / ``.stringsdict`` are not generic text/XML, and ``.xcstrings`` is not a
   generic JSON resource — collapsing them into ``'json'``/``'xml'`` would misreport the
   delivered format, lose the plural-category and variation identity in reporting, and make
   the capability matrix inconsistent with the bytes actually shipped.
2. ``processing_jobs.ck_jobs_type`` is intentionally unchanged: all three filters reuse the
   existing generic ``'export_document'`` job type, exactly like every previous specialist
   resource workflow (RESX, gettext, SDLXLIFF, XLIFF 2.x, Android). No new job types.
3. Nothing else is touched: no table creation, no column change, no data migration. The
   constraint is dropped and re-created with the superset value list, so every existing row
   stays valid and the migration is a no-op for data.

Downgrade behavior (``0028 -> 0027``):
- Fails closed without mutating or deleting rows if historical Apple localization delivery
  records exist (``export_format IN ('apple_strings','apple_stringsdict','xcstrings')``),
  because deleting or rewriting a recorded deliverable's format label would falsify the
  audit trail.
- Otherwise restores the exact ``0027`` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_apple_localization_format"
down_revision: str | None = "0027_android_resources_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf','xliff21',"
    "'xliff22','android_resources','apple_strings','apple_stringsdict','xcstrings'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12','sdlxliff','xliff2','mqxliff','mxliff','txlf','xliff21',"
    "'xliff22','android_resources'"
    ")"
)

_APPLE_FORMATS = ("apple_strings", "apple_stringsdict", "xcstrings")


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
    apple_deliveries = (
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM export_deliveries WHERE export_format IN "
                "('apple_strings','apple_stringsdict','xcstrings')"
            )
        ).scalar()
        or 0
    )
    if apple_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0028_apple_localization_format: "
            f"{apple_deliveries} Apple localization delivery record(s) exist."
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


__all__ = ["downgrade", "upgrade"]
