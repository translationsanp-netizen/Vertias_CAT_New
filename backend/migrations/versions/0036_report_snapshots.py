"""Add reproducible report snapshots (Phase 22).

Revision ID: 0036_report_snapshots
Revises: 0035_quality_adjudication_pair
Create Date: 2027-03-10 09:00:00.000000+00:00

Why a migration is genuinely required
-------------------------------------
Phase 22 is otherwise **migration-free by design**: the executive dashboard, project progress, SLA
compliance, delivery performance and quality reporting are all grouped queries over tables that already own
those facts (``segments``, ``workflow_stage_executions``, ``delivery_packages``,
``quality_evaluations``/``quality_findings``, ``operations_schedule_events``). Storing those numbers in a
new reporting table would create a second source of truth that drifts from its evidence — exactly what this
project has refused to do in every earlier phase.

One thing genuinely has no home in the existing schema: **a report that was issued**. Until now the platform
never asked "what did the portfolio look like on 3 March, as a specific client was shown it". Rebuilding
that from today's rows would produce a plausible reconstruction, not evidence. A snapshot therefore stores
the exact payload it rendered, the resolved window it covered, the sections it contained, the actor and role
that generated it, and a SHA-256 over a canonical serialisation of the payload so a later reader can prove
the bytes have not changed.

This table is additive. No existing table, column, constraint, index or row is modified, and **no backfill is
performed**: a snapshot nobody generated must not be invented.

Upgrade behavior
----------------
1. ``report_snapshots`` with CHECK constraints for the closed report-kind set, the snapshot status
   (``final``/``revoked``), a positive window (``window_end > window_start``) and a 64-character digest.
2. Four indexes, each justified by a query the API actually runs: tenant+time listing, kind filter, project
   filter, and "my snapshots" for non-manager roles.

Downgrade behavior
------------------
Fail closed. While any snapshot row exists the downgrade refuses with a ``RuntimeError`` *before* dropping
anything. A snapshot is the record of a figure that may already have been exported, mailed or shown to a
client; deleting it makes that figure unanswerable. An operator who really wants to remove the feature must
revoke and delete the snapshots explicitly first.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0036_report_snapshots"
down_revision = "0035_quality_adjudication_pair"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_snapshots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("report_kind", sa.String(32), nullable=False),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("window_preset", sa.String(32), nullable=False, server_default="custom"),
        sa.Column("window_timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sections_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("payload_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("content_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="final"),
        sa.Column(
            "generated_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("generated_by_role", sa.String(32), nullable=False, server_default=""),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "revoked_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revoked_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "report_kind IN ('executive','project','quality','client_delivery')",
            name="ck_report_snapshot_kind",
        ),
        sa.CheckConstraint("status IN ('final','revoked')", name="ck_report_snapshot_status"),
        sa.CheckConstraint("window_end > window_start", name="ck_report_snapshot_window_order"),
        sa.CheckConstraint("length(content_sha256) = 64", name="ck_report_snapshot_sha_len"),
    )
    # Each index backs a query the API runs: the snapshot list (org + recency), the kind filter, the project
    # filter, and a non-manager's "the snapshots I generated" listing.
    op.create_index("ix_report_snapshot_org_created", "report_snapshots", ["organisation_id", "created_at"])
    op.create_index(
        "ix_report_snapshot_org_kind_created",
        "report_snapshots",
        ["organisation_id", "report_kind", "created_at"],
    )
    op.create_index("ix_report_snapshot_project", "report_snapshots", ["project_id", "created_at"])
    op.create_index(
        "ix_report_snapshot_generated_by",
        "report_snapshots",
        ["organisation_id", "generated_by_id", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    existing = int(bind.execute(sa.text("SELECT COUNT(*) FROM report_snapshots")).scalar() or 0)
    if existing:
        raise RuntimeError(
            "Refusing to downgrade migration 0036_report_snapshots: "
            f"{existing} report snapshot(s) exist. Each is the only record of a figure that may already "
            "have been exported or shown to a client, and dropping the table makes that figure "
            "unanswerable. Revoke and delete those snapshots explicitly first."
        )
    op.drop_index("ix_report_snapshot_generated_by", table_name="report_snapshots")
    op.drop_index("ix_report_snapshot_project", table_name="report_snapshots")
    op.drop_index("ix_report_snapshot_org_kind_created", table_name="report_snapshots")
    op.drop_index("ix_report_snapshot_org_created", table_name="report_snapshots")
    op.drop_table("report_snapshots")
