"""Extend delivery check constraint for the YAML localization workflow.

Revision ID: 0018_yaml_format
Revises: 0017_idml_format
Create Date: 2026-10-27 14:00:00.000000+00:00

Upgrade behavior:
1. Extends `export_deliveries.ck_deliveries_format` to permit `'yaml'` deliverables.
   (YAML native export reuses the existing `export_document` job type, so
   `processing_jobs.ck_jobs_type` is intentionally unchanged.)

Downgrade behavior (`0018 -> 0017`):
- Fails closed without mutating or deleting rows if historical YAML delivery
  records exist (`export_deliveries.export_format = 'yaml'`).
- Otherwise restores the exact `0017` constraint on both SQLite and PostgreSQL 16.
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0018_yaml_format"
down_revision: Union[str, None] = "0017_idml_format"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','yaml',"
    "'pdf_translated_docx','xliff12'"
    ")"
)
_OLD_DELIVERIES_FORMAT_EXPR = (
    "export_format IN ("
    "'docx','xlsx','pptx','html','xml','md','json','idml','pdf_translated_docx','xliff12'"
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
    yaml_deliveries = bind.execute(
        sa.text("SELECT COUNT(*) FROM export_deliveries WHERE export_format = 'yaml'")
    ).scalar() or 0
    if yaml_deliveries:
        raise RuntimeError(
            "Refusing to downgrade migration 0018_yaml_format: "
            f"{yaml_deliveries} YAML delivery record(s) exist."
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
