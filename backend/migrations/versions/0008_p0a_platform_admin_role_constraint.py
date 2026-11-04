"""Extend ck_users_role constraint for P0-A platform_admin operator role.

Revision ID: 0008_p0a_platform_admin_role_constraint
Revises: 0007_delivery_packages_handover_and_lifecycle
Create Date: 2026-11-04 12:00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0008_p0a_platform_admin_role_constraint"
down_revision: Union[str, None] = "0007_delivery_packages_handover_and_lifecycle"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")

    if is_sqlite:
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_constraint("ck_users_role", type_="check")
            batch_op.create_check_constraint(
                "ck_users_role",
                "role IN ('platform_admin','admin','pm','translator','reviewer','client')",
            )
    else:
        op.drop_constraint("ck_users_role", "users", type_="check")
        op.create_check_constraint(
            "ck_users_role",
            "users",
            "role IN ('platform_admin','admin','pm','translator','reviewer','client')",
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    op.execute("UPDATE users SET role = 'admin' WHERE role = 'platform_admin'")
    if is_sqlite:
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_constraint("ck_users_role", type_="check")
            batch_op.create_check_constraint(
                "ck_users_role",
                "role IN ('admin','pm','translator','reviewer','client')",
            )
    else:
        op.drop_constraint("ck_users_role", "users", type_="check")
        op.create_check_constraint(
            "ck_users_role",
            "users",
            "role IN ('admin','pm','translator','reviewer','client')",
        )
