"""Add managed operations scheduling, run governance and scheduler heartbeats (Phase 20).

Revision ID: 0033_operations_scheduling
Revises: 0032_notification_delivery
Create Date: 2027-02-02 09:00:00.000000+00:00

Why a migration is genuinely required
-------------------------------------
Phase 18 and Phase 19 provide run-once commands, not a schedule. Before this revision, "the job is
configured" and "the job ran" were indistinguishable: nothing durable recorded which invocation was
supposed to happen, in which timezone, whether it was missed, how many attempts it had consumed, or
whether the process that was supposed to invoke it was alive.

The four tables below make those questions answerable from evidence rather than from an operator's
memory. They are additive: no existing table, column, constraint or row is modified, and no backfill is
performed (fabricating "these runs happened" would be exactly the false history this phase exists to
prevent).

* ``operations_schedules`` — administrator-owned cadence definitions (cadence + IANA timezone +
  enabled state + retry/catch-up policy). Windows are *derived* from these rows on every tick, so no
  stale future-run queue can drift after an edit.
* ``schedule_executions`` — one row per ``(schedule, window)``, protected by
  ``UNIQUE (schedule_id, window_key)``. That constraint, not an advisory lock, is the
  exactly-one-execution-per-window guarantee. The row is also the lease, the attempt ledger and the run
  record, so a crashed process leaves recoverable evidence instead of silence.
* ``scheduler_heartbeats`` — one row per tick invocation: proof that something invoked the scheduler,
  which is a different claim from "a provider is configured".
* ``operations_schedule_events`` — append-only lifecycle evidence next to the platform-wide
  ``audit_events`` row. ``actor_id`` is nullable because tick-driven events have no human actor.

Upgrade behavior
----------------
1. ``operations_schedules`` — unique ``(organisation_id, schedule_key)`` (a tenant cannot have two
   schedules with one key); ``cadence IN ('interval','daily')``;
   ``catch_up_policy IN ('skip','run_once')``; interval, attempt, grace and catch-up-hour bounds.
2. ``schedule_executions`` — unique ``(schedule_id, window_key)``; status and trigger enumerated by CHECK
   constraints; ``attempt_count >= 0``; indexes for tenant windows, per-schedule history, due retries
   and lease expiry.
3. ``scheduler_heartbeats`` — status enumerated; indexes for the freshness query.
4. ``operations_schedule_events`` — indexes for tenant and per-schedule history.

No secret, SMTP credential, email address or notification content is stored in any of these tables.

Downgrade behavior
------------------
Fail closed. If any schedule, execution, heartbeat or event row exists, the downgrade refuses with a
``RuntimeError`` *before* dropping anything. Those rows are the evidence of what was scheduled, what ran,
what was missed and what failed; dropping them would make an operational dispute unreconstructable. An
operator who really wants to remove the feature must archive or delete those records explicitly first.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0033_operations_scheduling"
down_revision = "0032_notification_delivery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. Schedule definitions ─────────────────────────────────────────────
    op.create_table(
        "operations_schedules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("schedule_key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("cadence", sa.String(16), nullable=False, server_default="interval"),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("interval_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("daily_at", sa.String(8), nullable=False, server_default="06:00"),
        sa.Column("weekdays", sa.String(20), nullable=False, server_default=""),
        sa.Column("anchor_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("catch_up_policy", sa.String(16), nullable=False, server_default="skip"),
        sa.Column("grace_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("max_catchup_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("retry_base_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("retry_max_seconds", sa.Integer(), nullable=False, server_default="3600"),
        sa.Column("cycle_batch_size", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "disabled_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("last_enabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organisation_id", "schedule_key", name="uq_operations_schedule_key"),
        sa.CheckConstraint("cadence IN ('interval','daily')", name="ck_operations_schedule_cadence"),
        sa.CheckConstraint(
            "catch_up_policy IN ('skip','run_once')", name="ck_operations_schedule_catchup"
        ),
        sa.CheckConstraint(
            "interval_minutes >= 1 AND interval_minutes <= 1440",
            name="ck_operations_schedule_interval",
        ),
        sa.CheckConstraint(
            "max_attempts >= 1 AND max_attempts <= 50", name="ck_operations_schedule_max_attempts"
        ),
        sa.CheckConstraint("grace_seconds >= 0", name="ck_operations_schedule_grace"),
        sa.CheckConstraint(
            "max_catchup_hours >= 0", name="ck_operations_schedule_catchup_hours"
        ),
    )
    op.create_index(
        "ix_operations_schedule_org", "operations_schedules", ["organisation_id"]
    )
    op.create_index(
        "ix_operations_schedule_enabled",
        "operations_schedules",
        ["organisation_id", "enabled"],
    )

    # ── 2. Executions: the claim, the lease, the attempt ledger and the run ──
    op.create_table(
        "schedule_executions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "schedule_id",
            sa.String(36),
            sa.ForeignKey("operations_schedules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("schedule_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("window_key", sa.String(48), nullable=False),
        sa.Column("window_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False, server_default="scheduled"),
        sa.Column("status", sa.String(20), nullable=False, server_default="claimed"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_owner", sa.String(64), nullable=False, server_default=""),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("error_class", sa.String(120), nullable=False, server_default=""),
        sa.Column("sla_status", sa.String(20), nullable=False, server_default=""),
        sa.Column("delivery_status", sa.String(20), nullable=False, server_default=""),
        sa.Column("sla_summary_json", sa.JSON(), nullable=False),
        sa.Column("delivery_summary_json", sa.JSON(), nullable=False),
        sa.Column("heartbeat_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("schedule_id", "window_key", name="uq_schedule_execution_window"),
        sa.CheckConstraint(
            "status IN ('claimed','running','succeeded','failed','abandoned',"
            "'skipped_overlap','missed')",
            name="ck_schedule_execution_status",
        ),
        sa.CheckConstraint(
            "trigger IN ('scheduled','catch_up','operator_retry')",
            name="ck_schedule_execution_trigger",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_schedule_execution_attempts"),
    )
    op.create_index(
        "ix_schedule_execution_org_started",
        "schedule_executions",
        ["organisation_id", "window_start_at"],
    )
    op.create_index(
        "ix_schedule_execution_schedule_started",
        "schedule_executions",
        ["schedule_id", "window_start_at"],
    )
    op.create_index(
        "ix_schedule_execution_due", "schedule_executions", ["status", "next_attempt_at"]
    )
    op.create_index(
        "ix_schedule_execution_lease", "schedule_executions", ["status", "lease_expires_at"]
    )

    # ── 3. Heartbeats: proof of invocation, not proof of configuration ──────
    op.create_table(
        "scheduler_heartbeats",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), nullable=True),
        sa.Column("worker_id", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False, server_default=""),
        sa.Column("mode", sa.String(16), nullable=False, server_default="once"),
        sa.Column("status", sa.String(20), nullable=False, server_default="running"),
        sa.Column("schedules_evaluated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("due_windows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("executions_claimed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("executions_completed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("executions_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("executions_deferred", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("missed_windows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stale_recovered", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_class", sa.String(120), nullable=False, server_default=""),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint(
            "status IN ('running','succeeded','failed','skipped_locked')",
            name="ck_scheduler_heartbeat_status",
        ),
    )
    op.create_index("ix_scheduler_heartbeat_started", "scheduler_heartbeats", ["started_at"])
    op.create_index(
        "ix_scheduler_heartbeat_org_started",
        "scheduler_heartbeats",
        ["organisation_id", "started_at"],
    )

    # ── 4. Append-only lifecycle evidence ───────────────────────────────────
    op.create_table(
        "operations_schedule_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "schedule_id",
            sa.String(36),
            sa.ForeignKey("operations_schedules.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "execution_id",
            sa.String(36),
            sa.ForeignKey("schedule_executions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column(
            "actor_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_role", sa.String(32), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_operations_schedule_event_org_created",
        "operations_schedule_events",
        ["organisation_id", "created_at"],
    )
    op.create_index(
        "ix_operations_schedule_event_schedule",
        "operations_schedule_events",
        ["schedule_id", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    schedules = bind.execute(sa.text("SELECT COUNT(*) FROM operations_schedules")).scalar() or 0
    executions = bind.execute(sa.text("SELECT COUNT(*) FROM schedule_executions")).scalar() or 0
    heartbeats = (
        bind.execute(sa.text("SELECT COUNT(*) FROM scheduler_heartbeats")).scalar() or 0
    )
    events = (
        bind.execute(sa.text("SELECT COUNT(*) FROM operations_schedule_events")).scalar() or 0
    )
    if schedules or executions or heartbeats or events:
        raise RuntimeError(
            "Refusing to downgrade migration 0033_operations_scheduling: "
            f"{schedules} schedule(s), {executions} execution record(s), {heartbeats} scheduler "
            f"heartbeat(s) and {events} schedule event(s) exist. Dropping these tables would destroy "
            "the evidence of what was scheduled, what ran, what was missed and what failed. Archive "
            "or remove those records first."
        )

    op.drop_index(
        "ix_operations_schedule_event_schedule", table_name="operations_schedule_events"
    )
    op.drop_index(
        "ix_operations_schedule_event_org_created", table_name="operations_schedule_events"
    )
    op.drop_table("operations_schedule_events")

    op.drop_index("ix_scheduler_heartbeat_org_started", table_name="scheduler_heartbeats")
    op.drop_index("ix_scheduler_heartbeat_started", table_name="scheduler_heartbeats")
    op.drop_table("scheduler_heartbeats")

    op.drop_index("ix_schedule_execution_lease", table_name="schedule_executions")
    op.drop_index("ix_schedule_execution_due", table_name="schedule_executions")
    op.drop_index(
        "ix_schedule_execution_schedule_started", table_name="schedule_executions"
    )
    op.drop_index("ix_schedule_execution_org_started", table_name="schedule_executions")
    op.drop_table("schedule_executions")

    op.drop_index("ix_operations_schedule_enabled", table_name="operations_schedules")
    op.drop_index("ix_operations_schedule_org", table_name="operations_schedules")
    op.drop_table("operations_schedules")
