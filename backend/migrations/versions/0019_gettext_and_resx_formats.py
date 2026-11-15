"""Extend delivery check constraint for the gettext PO/POT and .NET RESX workflows.

Revision ID: 0019_gettext_resx
Revises: 0018_yaml_format
Create Date: 2026-10-27 16:00:00.000000+00:00

Upgrade behavior:
1. Extends `export_deliveries.ck_deliveries_format` to permit `'po'` (GNU gettext catalog
   deliverables — a translated `.pot` template is delivered as a `.po` catalog), `'pot'`
   (unchanged/zero-change template exports are delivered as the `.pot` itself) and `'resx'`
   (.NET resource deliverables).
2. `processing_jobs.ck_jobs_type` is intentionally unchanged: both formats reuse the
   existing generic `'export_document'` job type, exactly like the YAML workflow (0018).

Downgrade behavior (`0019 -> 0018`):
- Fails closed without mutating or deleting rows if historical gettext/RESX delivery
  records exist (`export_deliveries.export_format IN ('po','resx')`).
- Otherwise restores the exact `0018` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0019_gettext_resx"
down_revision: Union[str, None] = "0018_yaml_format"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml','po','pot','resx',"
    "'pdf_translated_docx','xliff12'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml',"
    "'pdf_translated_docx','xliff12'"
    ")"
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint("ck_deliveries_format", _NEW_DELIVERIES_FORMAT_EXPR)
    else:
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format", "export_deliveries", _NEW_DELIVERIES_FORMAT_EXPR
        )


def downgrade() -> None:
    bind = op.get_bind()
    resource_deliveries = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM export_deliveries "
            "WHERE export_format IN ('po','pot','resx')"
        )
    ).scalar() or 0
    if resource_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0019_gettext_resx: "
            f"{resource_deliveries} gettext/RESX delivery record(s) exist."
        )

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("export_deliveries") as batch_op:
            batch_op.drop_constraint("ck_deliveries_format", type_="check")
            batch_op.create_check_constraint("ck_deliveries_format", _OLD_DELIVERIES_FORMAT_EXPR)
    else:
        op.drop_constraint("ck_deliveries_format", "export_deliveries", type_="check")
        op.create_check_constraint(
            "ck_deliveries_format", "export_deliveries", _OLD_DELIVERIES_FORMAT_EXPR
        )
