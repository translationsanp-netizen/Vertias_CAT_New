"""Add nullable inline_blob column on artifacts for serverless durability.

Revision ID: 0002_serverless_artifact_blobs
Revises: 0001_initial_cat_schema
Create Date: 2026-10-28 00:00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_serverless_artifact_blobs"
down_revision: Union[str, None] = "0001_initial_cat_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("artifacts") as batch_op:
        batch_op.add_column(sa.Column("inline_blob", sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("artifacts") as batch_op:
        batch_op.drop_column("inline_blob")
