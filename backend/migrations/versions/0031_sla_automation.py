"""Add SLA automation, business calendars and escalation governance (Phase 18).

Revision ID: 0031_sla_automation
Revises: 0030_workflow_orchestration
Create Date: 2026-12-02 09:00:00.000000+00:00

Why a migration is genuinely required
-------------------------------------
Phase 17 measures an SLA in wall-clock minutes and stores the target, the warning percentage and the
due date on the stage attempt. Phase 18 needs three things the schema cannot express:

* **Business calendars as versioned data** — a weekly interval pattern, holidays and date-specific
  working exceptions, pinned per stage attempt, so an edit cannot rewrite a running deadline.
* **Escalation policy versions** — rules that must survive later edits and are part of the
  idempotency key of the alerts they produce.
* **Durable scheduled-evaluation state** — a lease row per monitored stage attempt (claim, attempt
  count, backoff, terminal failure) and a run record per worker invocation, because a run-once worker
  on the current hosting plan has no other place to keep that state.

Eleven tables are therefore added, plus six **nullable** columns on `workflow_stage_executions`.
`NULL` in those columns means "wall clock", which is exactly the Phase 17 semantics: no backfill is
performed, no existing value is reinterpreted, and every historical execution keeps its original
arithmetic and API shape.

Upgrade behavior
----------------
1. `business_calendars` — org-scoped container, unique `(organisation_id, calendar_key)`.
2. `business_calendar_versions` — `(calendar_id, version_number)` unique; `draft|published|archived`;
   canonical `definition_json` + `definition_sha256` so a published version is reproducible.
3. `business_calendar_intervals` — queryable projection of each version's weekday windows.
4. `business_calendar_holidays` — full non-working local dates.
5. `business_calendar_working_exceptions` — date-specific working windows (e.g. a worked Saturday).
6. `workflow_template_calendars` — binds a published calendar version to a template.
7. `escalation_policies` — org-scoped container, unique `(organisation_id, policy_key)`.
8. `escalation_policy_versions` — immutable published rules + digest.
9. `sla_evaluation_runs` — one row per worker invocation (health, counters, duration).
10. `sla_evaluation_leases` — durable per-stage monitoring lease, unique per
    `(organisation_id, stage_execution_id)`, indexed for due-scan, lease recovery and per-org scans.
11. `sla_escalation_events` — governed escalation history; **unique**
    `(stage_execution_id, policy_version_id, trigger, level)` is the idempotency guarantee that makes
    repeated or concurrent worker runs incapable of duplicating an alert.

Downgrade behavior (``0031 -> 0030``)
-------------------------------------
Fails closed without mutating or deleting rows while any durable history exists: any
`sla_escalation_events`, any `sla_evaluation_runs`, or any *published* calendar / escalation policy
version. Dropping these tables would erase who was warned, when, at which escalation level, and which
calendar version produced the deadline — the exact provenance this phase exists to provide. Once an
operator has explicitly removed those records, the six added columns are dropped and the schema is
restored to the exact `0030` shape.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_sla_automation"
down_revision: str | None = "0030_workflow_orchestration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def upgrade() -> None:
    # ── 1/2. calendars and immutable versions ───────────────────────────────
    op.create_table(
        "business_calendars",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("calendar_key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(16), nullable=False, server_default="active"),
        sa.Column("is_org_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("current_published_version_id", sa.String(36), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "calendar_key", name="uq_biz_calendar_org_key"),
        sa.CheckConstraint("state IN ('active','archived')", name="ck_biz_calendar_state"),
        sa.CheckConstraint("revision >= 1", name="ck_biz_calendar_revision"),
    )
    op.create_index(
        "ix_biz_calendar_org_state", "business_calendars", ["organisation_id", "state"]
    )

    op.create_table(
        "business_calendar_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "calendar_id",
            sa.String(36),
            sa.ForeignKey("business_calendars.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("definition_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("change_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("validation_problems_json", sa.JSON(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "published_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("calendar_id", "version_number", name="uq_biz_calendar_version_number"),
        sa.CheckConstraint("version_number >= 1", name="ck_biz_calendar_version_positive"),
        sa.CheckConstraint(
            "status IN ('draft','published','archived')", name="ck_biz_calendar_version_status"
        ),
    )
    op.create_index(
        "ix_biz_calendar_version_calendar",
        "business_calendar_versions",
        ["calendar_id", "status"],
    )
    op.create_index(
        "ix_biz_calendar_version_org", "business_calendar_versions", ["organisation_id", "status"]
    )

    # ── 3/4/5. projection tables ────────────────────────────────────────────
    op.create_table(
        "business_calendar_intervals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "calendar_version_id",
            sa.String(36),
            sa.ForeignKey("business_calendar_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("start_minute", sa.Integer(), nullable=False),
        sa.Column("end_minute", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "calendar_version_id", "weekday", "start_minute", name="uq_biz_calendar_interval"
        ),
        sa.CheckConstraint("weekday >= 0 AND weekday <= 6", name="ck_biz_calendar_weekday"),
        sa.CheckConstraint(
            "start_minute >= 0 AND end_minute <= 1440 AND end_minute > start_minute",
            name="ck_biz_calendar_interval_range",
        ),
    )
    op.create_index(
        "ix_biz_calendar_interval_version",
        "business_calendar_intervals",
        ["calendar_version_id", "weekday"],
    )

    op.create_table(
        "business_calendar_holidays",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "calendar_version_id",
            sa.String(36),
            sa.ForeignKey("business_calendar_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("holiday_date", sa.Date(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False, server_default=""),
        sa.UniqueConstraint(
            "calendar_version_id", "holiday_date", name="uq_biz_calendar_holiday_date"
        ),
    )
    op.create_index(
        "ix_biz_calendar_holiday_version",
        "business_calendar_holidays",
        ["calendar_version_id", "holiday_date"],
    )

    op.create_table(
        "business_calendar_working_exceptions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "calendar_version_id",
            sa.String(36),
            sa.ForeignKey("business_calendar_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("exception_date", sa.Date(), nullable=False),
        sa.Column("start_minute", sa.Integer(), nullable=False),
        sa.Column("end_minute", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False, server_default=""),
        sa.UniqueConstraint(
            "calendar_version_id",
            "exception_date",
            "start_minute",
            name="uq_biz_calendar_exception_window",
        ),
        sa.CheckConstraint(
            "start_minute >= 0 AND end_minute <= 1440 AND end_minute > start_minute",
            name="ck_biz_calendar_exception_range",
        ),
    )
    op.create_index(
        "ix_biz_calendar_exception_version",
        "business_calendar_working_exceptions",
        ["calendar_version_id", "exception_date"],
    )

    # ── 6. calendar assignment ──────────────────────────────────────────────
    op.create_table(
        "workflow_template_calendars",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "template_id",
            sa.String(36),
            sa.ForeignKey("workflow_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "calendar_id",
            sa.String(36),
            sa.ForeignKey("business_calendars.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "calendar_version_id",
            sa.String(36),
            sa.ForeignKey("business_calendar_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "assigned_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "template_id", name="uq_wf_template_calendar"),
    )
    op.create_index(
        "ix_wf_template_calendar_org", "workflow_template_calendars", ["organisation_id", "calendar_id"]
    )

    # ── 7/8. escalation policies ────────────────────────────────────────────
    op.create_table(
        "escalation_policies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("policy_key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(16), nullable=False, server_default="active"),
        sa.Column("is_org_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("current_published_version_id", sa.String(36), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "policy_key", name="uq_escalation_policy_org_key"),
        sa.CheckConstraint("state IN ('active','archived')", name="ck_escalation_policy_state"),
        sa.CheckConstraint("revision >= 1", name="ck_escalation_policy_revision"),
    )
    op.create_index(
        "ix_escalation_policy_org_state", "escalation_policies", ["organisation_id", "state"]
    )

    op.create_table(
        "escalation_policy_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "policy_id",
            sa.String(36),
            sa.ForeignKey("escalation_policies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("definition_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("change_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("validation_problems_json", sa.JSON(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "published_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("policy_id", "version_number", name="uq_escalation_version_number"),
        sa.CheckConstraint("version_number >= 1", name="ck_escalation_version_positive"),
        sa.CheckConstraint(
            "status IN ('draft','published','archived')", name="ck_escalation_version_status"
        ),
    )
    op.create_index(
        "ix_escalation_version_policy", "escalation_policy_versions", ["policy_id", "status"]
    )

    # ── 9/10. durable worker state ──────────────────────────────────────────
    op.create_table(
        "sla_evaluation_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("worker_id", sa.String(64), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False, server_default="once"),
        sa.Column("status", sa.String(16), nullable=False, server_default="running"),
        sa.Column("batch_size", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("max_organisations", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("discovered", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("claimed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("escalated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retried", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("closed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_class", sa.String(120), nullable=False, server_default=""),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("status IN ('running','succeeded','failed')", name="ck_sla_run_status"),
        sa.CheckConstraint("mode IN ('once','loop')", name="ck_sla_run_mode"),
    )
    op.create_index("ix_sla_run_started", "sla_evaluation_runs", ["started_at"])
    op.create_index(
        "ix_sla_run_org_started", "sla_evaluation_runs", ["organisation_id", "started_at"]
    )

    op.create_table(
        "sla_evaluation_leases",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "stage_execution_id",
            sa.String(36),
            sa.ForeignKey("workflow_stage_executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "instance_id",
            sa.String(36),
            sa.ForeignKey("workflow_instances.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.String(64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sla_state", sa.String(24), nullable=False, server_default=""),
        sa.Column("last_error_class", sa.String(120), nullable=False, server_default=""),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("terminal_reason", sa.String(120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "organisation_id", "stage_execution_id", name="uq_sla_lease_stage_execution"
        ),
        sa.CheckConstraint(
            "status IN ('pending','claimed','idle','closed','failed')", name="ck_sla_lease_status"
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_sla_lease_attempt_nonneg"),
    )
    op.create_index("ix_sla_lease_due", "sla_evaluation_leases", ["status", "next_check_at"])
    op.create_index(
        "ix_sla_lease_org_due",
        "sla_evaluation_leases",
        ["organisation_id", "status", "next_check_at"],
    )
    op.create_index(
        "ix_sla_lease_expiry", "sla_evaluation_leases", ["status", "lease_expires_at"]
    )

    # ── 11. governed escalation history ─────────────────────────────────────
    op.create_table(
        "sla_escalation_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "instance_id",
            sa.String(36),
            sa.ForeignKey("workflow_instances.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "stage_execution_id",
            sa.String(36),
            sa.ForeignKey("workflow_stage_executions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage_key", sa.String(64), nullable=False),
        sa.Column(
            "policy_id",
            sa.String(36),
            sa.ForeignKey("escalation_policies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "policy_version_id",
            sa.String(36),
            sa.ForeignKey("escalation_policy_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("calendar_version_id", sa.String(36), nullable=True),
        sa.Column("trigger", sa.String(24), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("severity", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("recipient_strategy", sa.String(32), nullable=False, server_default=""),
        sa.Column("recipients_json", sa.JSON(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("notification_id", sa.String(36), nullable=True),
        sa.Column(
            "evaluation_run_id",
            sa.String(36),
            sa.ForeignKey("sla_evaluation_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("lease_attempt", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(16), nullable=False, server_default="open"),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("threshold_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detection_lag_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "acknowledged_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("acknowledgement_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "resolved_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolution_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "stage_execution_id",
            "policy_version_id",
            "trigger",
            "level",
            name="uq_sla_escalation_identity",
        ),
        sa.CheckConstraint(
            "state IN ('open','acknowledged','resolved','suppressed')",
            name="ck_sla_escalation_state",
        ),
        sa.CheckConstraint("level >= 1", name="ck_sla_escalation_level"),
        sa.CheckConstraint(
            "trigger IN ('warning','overdue','overdue_extension')",
            name="ck_sla_escalation_trigger",
        ),
        sa.CheckConstraint(
            "severity IN ('info','low','medium','high','critical')",
            name="ck_sla_escalation_severity",
        ),
    )
    op.create_index(
        "ix_sla_escalation_org_open",
        "sla_escalation_events",
        ["organisation_id", "state", "created_at"],
    )
    op.create_index(
        "ix_sla_escalation_stage", "sla_escalation_events", ["stage_execution_id", "created_at"]
    )
    op.create_index(
        "ix_sla_escalation_run", "sla_escalation_events", ["evaluation_run_id"]
    )
    op.create_index(
        "ix_sla_escalation_org_severity",
        "sla_escalation_events",
        ["organisation_id", "severity", "state"],
    )

    # ── SLA snapshot columns on the existing execution table (all nullable) ──
    #
    # Plain ADD COLUMN: nullable, no foreign key, no default, so SQLite and PostgreSQL 16 both handle
    # it without rewriting the table. Existing rows keep NULL, which the service reads as "wall
    # clock" — the literal Phase 17 semantics. No backfill, no reinterpretation.
    op.add_column("workflow_stage_executions", sa.Column("sla_mode", sa.String(16), nullable=True))
    op.add_column(
        "workflow_stage_executions", sa.Column("sla_calendar_id", sa.String(36), nullable=True)
    )
    op.add_column(
        "workflow_stage_executions",
        sa.Column("sla_calendar_version_id", sa.String(36), nullable=True),
    )
    op.add_column(
        "workflow_stage_executions", sa.Column("sla_calendar_sha256", sa.String(64), nullable=True)
    )
    op.add_column(
        "workflow_stage_executions", sa.Column("sla_timezone", sa.String(64), nullable=True)
    )
    op.add_column(
        "workflow_stage_executions",
        sa.Column("sla_warning_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Business-time pause credit, accumulated at resume (and at block/cancel) from the *pinned*
    # calendar version. NULL means "no business pause credit recorded", which is exactly right for
    # every wall-clock attempt and for every pre-existing row. The wall-clock Phase 17 total stays in
    # the untouched ``paused_seconds`` column; the two are never mixed (see the review correction).
    op.add_column(
        "workflow_stage_executions",
        sa.Column("sla_paused_business_seconds", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    escalation_events = bind.execute(sa.text("SELECT COUNT(*) FROM sla_escalation_events")).scalar() or 0
    evaluation_runs = bind.execute(sa.text("SELECT COUNT(*) FROM sla_evaluation_runs")).scalar() or 0
    published_calendars = (
        bind.execute(
            sa.text("SELECT COUNT(*) FROM business_calendar_versions WHERE status = 'published'")
        ).scalar()
        or 0
    )
    published_policies = (
        bind.execute(
            sa.text("SELECT COUNT(*) FROM escalation_policy_versions WHERE status = 'published'")
        ).scalar()
        or 0
    )
    if escalation_events or evaluation_runs or published_calendars or published_policies:
        raise RuntimeError(
            "Refusing to downgrade migration 0031_sla_automation: "
            f"{escalation_events} escalation event(s), {evaluation_runs} worker run(s), "
            f"{published_calendars} published calendar version(s) and "
            f"{published_policies} published escalation policy version(s) exist. Dropping these "
            "tables would destroy the record of who was warned, when, at which escalation level and "
            "which calendar version produced the deadline. Archive or remove those records first."
        )

    op.drop_index("ix_sla_escalation_org_severity", table_name="sla_escalation_events")
    op.drop_index("ix_sla_escalation_stage", table_name="sla_escalation_events")
    op.drop_index("ix_sla_escalation_org_open", table_name="sla_escalation_events")
    op.drop_table("sla_escalation_events")

    op.drop_index("ix_sla_lease_expiry", table_name="sla_evaluation_leases")
    op.drop_index("ix_sla_lease_org_due", table_name="sla_evaluation_leases")
    op.drop_index("ix_sla_lease_due", table_name="sla_evaluation_leases")
    op.drop_table("sla_evaluation_leases")

    op.drop_index("ix_sla_run_org_started", table_name="sla_evaluation_runs")
    op.drop_index("ix_sla_run_started", table_name="sla_evaluation_runs")
    op.drop_table("sla_evaluation_runs")

    op.drop_index("ix_escalation_version_policy", table_name="escalation_policy_versions")
    op.drop_table("escalation_policy_versions")

    op.drop_index("ix_escalation_policy_org_state", table_name="escalation_policies")
    op.drop_table("escalation_policies")

    op.drop_index("ix_wf_template_calendar_org", table_name="workflow_template_calendars")
    op.drop_table("workflow_template_calendars")

    op.drop_index(
        "ix_biz_calendar_exception_version", table_name="business_calendar_working_exceptions"
    )
    op.drop_table("business_calendar_working_exceptions")

    op.drop_index("ix_biz_calendar_holiday_version", table_name="business_calendar_holidays")
    op.drop_table("business_calendar_holidays")

    op.drop_index("ix_biz_calendar_interval_version", table_name="business_calendar_intervals")
    op.drop_table("business_calendar_intervals")

    op.drop_index("ix_biz_calendar_version_org", table_name="business_calendar_versions")
    op.drop_index("ix_biz_calendar_version_calendar", table_name="business_calendar_versions")
    op.drop_table("business_calendar_versions")

    op.drop_index("ix_biz_calendar_org_state", table_name="business_calendars")
    op.drop_table("business_calendars")

    # Last: the snapshot columns added to the pre-existing execution table. Dropped only after every
    # table that references it is gone, so no foreign key is ever left dangling mid-downgrade.
    op.drop_column("workflow_stage_executions", "sla_warning_at")
    op.drop_column("workflow_stage_executions", "sla_timezone")
    op.drop_column("workflow_stage_executions", "sla_calendar_sha256")
    op.drop_column("workflow_stage_executions", "sla_calendar_version_id")
    op.drop_column("workflow_stage_executions", "sla_calendar_id")
    op.drop_column("workflow_stage_executions", "sla_mode")
    op.drop_column("workflow_stage_executions", "sla_paused_business_seconds")
