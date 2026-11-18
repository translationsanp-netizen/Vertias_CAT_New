"""Add immutable signed delivery attestations (Phase 16).

Revision ID: 0029_delivery_attestation
Revises: 0028_apple_localization_format
Create Date: 2026-10-27 18:00:00.000000+00:00

Why a migration is genuinely required
-------------------------------------
A signed attestation is client-facing legal/brand evidence and must be byte-stable: the same
detached download has to return the same signature every time, so it cannot be re-signed on each
request, and it cannot be stashed in an existing artifact kind without misrepresenting what that
artifact is:

* ``delivery_package`` is the ZIP the attestation describes — storing the attestation there would
  mean a package artifact that is not the package.
* ``delivery_manifest`` is the exact manifest whose digest the attestation signs; reusing it would
  overwrite the signed-against bytes.
* ``delivery_support`` holds customer-supplied attachments that are themselves signed *members*.

The attestation is therefore its own artifact kind, stored through the existing immutable
content-addressed store (read-only on disk, SHA-256 verified on read), and linked to the package
by a nullable foreign key.

Upgrade behavior
----------------
1. ``artifacts.ck_artifacts_kind`` gains ``'delivery_attestation'`` (drop + recreate with the
   superset list, so every existing row stays valid, on SQLite via batch mode and on PostgreSQL 16
   directly).
2. ``delivery_packages.attestation_artifact_id`` is added as a nullable FK to ``artifacts.id``
   with ``ON DELETE SET NULL``, matching the existing ``package_artifact_id`` /
   ``manifest_artifact_id`` conventions. Existing packages keep ``NULL`` — which is the honest
   "this delivery predates signing" state, never a fabricated one.
3. No table is created, no data is rewritten. Backfill is deliberately *not* performed: signing a
   historical package now would claim an issuance time that never happened.

Downgrade behavior (``0029 -> 0028``)
-------------------------------------
Fails closed without mutating or deleting rows while any signed attestation exists, because
dropping the link would silently turn a delivered, signed package into an unsigned one and destroy
the evidence a client may already hold. Once the operator has explicitly removed/archived those
records, the schema is restored to the exact ``0028`` shape.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_delivery_attestation"
down_revision: str | None = "0028_apple_localization_format"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_ARTIFACTS_KIND_EXPR = (
    "kind IN ("
    "'source','skeleton','preview','export','xliff_export','report','tm_import','term_import',"
    "'delivery_package','delivery_manifest','delivery_support','delivery_attestation'"
    ")"
)
_OLD_ARTIFACTS_KIND_EXPR = (
    "kind IN ("
    "'source','skeleton','preview','export','xliff_export','report','tm_import','term_import',"
    "'delivery_package','delivery_manifest','delivery_support'"
    ")"
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("artifacts") as batch_op:
            batch_op.drop_constraint("ck_artifacts_kind", type_="check")
            batch_op.create_check_constraint("ck_artifacts_kind", _NEW_ARTIFACTS_KIND_EXPR)
        with op.batch_alter_table("delivery_packages") as batch_op:
            batch_op.add_column(
                sa.Column("attestation_artifact_id", sa.String(36), nullable=True)
            )
            batch_op.create_foreign_key(
                "fk_delivery_pkg_attestation_artifact",
                "artifacts",
                ["attestation_artifact_id"],
                ["id"],
                ondelete="SET NULL",
            )
    else:
        op.drop_constraint("ck_artifacts_kind", "artifacts", type_="check")
        op.create_check_constraint("ck_artifacts_kind", "artifacts", _NEW_ARTIFACTS_KIND_EXPR)
        op.add_column(
            "delivery_packages",
            sa.Column("attestation_artifact_id", sa.String(36), nullable=True),
        )
        op.create_foreign_key(
            "fk_delivery_pkg_attestation_artifact",
            "delivery_packages",
            "artifacts",
            ["attestation_artifact_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    bind = op.get_bind()
    signed_packages = (
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM delivery_packages WHERE attestation_artifact_id IS NOT NULL"
            )
        ).scalar()
        or 0
    )
    attestation_artifacts = (
        bind.execute(
            sa.text("SELECT COUNT(*) FROM artifacts WHERE kind = 'delivery_attestation'")
        ).scalar()
        or 0
    )
    if signed_packages or attestation_artifacts:
        raise RuntimeError(
            "Refusing to downgrade migration 0029_delivery_attestation: "
            f"{signed_packages} signed delivery package(s) and {attestation_artifacts} attestation "
            "artifact(s) exist. Removing the link would present a signed delivery as unsigned."
        )

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("delivery_packages") as batch_op:
            batch_op.drop_constraint("fk_delivery_pkg_attestation_artifact", type_="foreignkey")
            batch_op.drop_column("attestation_artifact_id")
        with op.batch_alter_table("artifacts") as batch_op:
            batch_op.drop_constraint("ck_artifacts_kind", type_="check")
            batch_op.create_check_constraint("ck_artifacts_kind", _OLD_ARTIFACTS_KIND_EXPR)
    else:
        op.drop_constraint(
            "fk_delivery_pkg_attestation_artifact", "delivery_packages", type_="foreignkey"
        )
        op.drop_column("delivery_packages", "attestation_artifact_id")
        op.drop_constraint("ck_artifacts_kind", "artifacts", type_="check")
        op.create_check_constraint("ck_artifacts_kind", "artifacts", _OLD_ARTIFACTS_KIND_EXPR)


__all__ = ["downgrade", "upgrade"]
