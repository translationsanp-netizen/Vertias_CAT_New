"""Add enterprise workflow orchestration (Phase 17).

Revision ID: 0030_workflow_orchestration
Revises: 0029_delivery_attestation
Create Date: 2026-11-27 09:00:00.000000+00:00

Why a migration is genuinely required
-------------------------------------
Phase 17 adds *configurable, versioned* production processes. The existing schema cannot express
them without misusing a column:

* `projects.status` is a six-value lifecycle enum; a template may declare any number of stages with
  arbitrary keys, ordering and rework edges.
* `source_file_versions.workflow_status` is per-document and is written by the review and QA gates.
  A workflow instance is per-project and must never become a second writer of that column — the
  approval/QA/delivery gates stay authoritative.
* `document_review_decisions` records *linguistic decisions*; it is the evidence a workflow stage
  reads, not a place to store stage progression.
* `audit_events` is an append-only audit trail; transition provenance needs typed, queryable columns
  (kind, from/to stage, revision before/after) and a stable ordering per instance.

Eight normalized tables are therefore added. No existing table, column, constraint or row is
modified: the migration is purely additive, so every existing API client and every historical
record keeps its exact semantics.

Upgrade behavior
----------------
1. `workflow_sla_policies` — org-scoped named SLA targets (authoring convenience; published stage
   definitions store the resolved snapshot, so editing a policy cannot rewrite history).
2. `workflow_templates` — org-scoped container, unique `(organisation_id, template_key)`.
3. `workflow_template_versions` — `(template_id, version_number)` unique; `draft|published|archived`;
   stores the canonical `definition_json` + `definition_sha256` for reproducibility.
4. `workflow_stage_definitions` — queryable projection of a version's stages, unique per
   `(template_version_id, stage_key)` and per sequence, with CHECK constraints on stage type and
   completion criterion.
5. `workflow_instances` — one project executing one immutable version, `revision` for optimistic
   concurrency, plus a **partial unique index** guaranteeing at most one live instance per project
   (supported by SQLite and PostgreSQL 16 alike).
6. `workflow_stage_executions` — attempt-per-stage history with assignment, SLA and rework columns.
7. `workflow_transitions` — append-only provenance.
8. `workflow_assignment_history` — append-only assignment trail.

Downgrade behavior (``0030 -> 0029``)
-------------------------------------
Fails closed without mutating or deleting rows while any workflow instance **or** any published
template version exists, because dropping these tables would destroy the only record of who ran
which process, when, and why — and would silently make a governed project look ungoverned.
Once an operator has explicitly removed those records, the schema is restored to the exact
``0029`` shape.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_workflow_orchestration"
down_revision: str | None = "0029_delivery_attestation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LIVE_STATUS_SQL = "status IN ('active','paused','blocked')"

_STAGE_CRITERIA_SQL = (
    "completion_criteria IN ('manual','all_segments_translated','all_segments_reviewed',"
    "'no_blocking_qa','documents_approved','delivery_released')"
)
_STAGE_TYPE_SQL = (
    "stage_type IN ('preparation','translation','review','qa','approval','handover','custom')"
)
_TRANSITION_KIND_SQL = (
    "kind IN ('advance','return','skip','pause','resume','block','cancel','assign',"
    "'reassign','unassign','sod_override','sla_override')"
)


def upgrade() -> None:
    op.create_table(
        "workflow_sla_policies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("policy_key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("target_minutes", sa.Integer(), nullable=False),
        sa.Column("warning_threshold_pct", sa.Integer(), nullable=False, server_default="75"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "policy_key", name="uq_wf_sla_org_key"),
        sa.CheckConstraint(
            "target_minutes > 0 AND target_minutes <= 525600", name="ck_wf_sla_target_range"
        ),
        sa.CheckConstraint(
            "warning_threshold_pct >= 1 AND warning_threshold_pct <= 99",
            name="ck_wf_sla_warning_range",
        ),
    )
    op.create_index("ix_wf_sla_org", "workflow_sla_policies", ["organisation_id", "created_at"])

    op.create_table(
        "workflow_templates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("template_key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(16), nullable=False, server_default="active"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "template_key", name="uq_wf_template_org_key"),
        sa.CheckConstraint("state IN ('active','archived')", name="ck_wf_template_state"),
    )
    op.create_index(
        "ix_wf_template_org_state", "workflow_templates", ["organisation_id", "state", "updated_at"]
    )

    op.create_table(
        "workflow_template_versions",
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
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("definition_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("stage_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("change_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("validation_problems_json", sa.JSON(), nullable=False),
        sa.Column(
            "created_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "published_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("template_id", "version_number", name="uq_wf_version_number"),
        sa.CheckConstraint("version_number >= 1", name="ck_wf_version_number_positive"),
        sa.CheckConstraint("status IN ('draft','published','archived')", name="ck_wf_version_status"),
        sa.CheckConstraint("stage_count >= 1 AND stage_count <= 50", name="ck_wf_version_stage_count"),
    )
    op.create_index(
        "ix_wf_version_template_status",
        "workflow_template_versions",
        ["template_id", "status", "version_number"],
    )

    op.create_table(
        "workflow_stage_definitions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "template_version_id",
            sa.String(36),
            sa.ForeignKey("workflow_template_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage_key", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("stage_type", sa.String(24), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("responsible_roles_json", sa.JSON(), nullable=False),
        sa.Column("predecessor_keys_json", sa.JSON(), nullable=False),
        sa.Column("skip_authorized_roles_json", sa.JSON(), nullable=False),
        sa.Column("completion_criteria", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("is_mandatory", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("allow_skip", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sla_target_minutes", sa.Integer(), nullable=True),
        sa.Column("sla_warning_pct", sa.Integer(), nullable=False, server_default="75"),
        sa.Column("rework_target_key", sa.String(64), nullable=True),
        sa.Column("instructions", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("template_version_id", "stage_key", name="uq_wf_stage_version_key"),
        sa.UniqueConstraint("template_version_id", "sequence", name="uq_wf_stage_version_seq"),
        sa.CheckConstraint("sequence >= 1", name="ck_wf_stage_sequence_positive"),
        sa.CheckConstraint(_STAGE_CRITERIA_SQL, name="ck_wf_stage_criteria"),
        sa.CheckConstraint(_STAGE_TYPE_SQL, name="ck_wf_stage_type"),
        sa.CheckConstraint(
            "sla_target_minutes IS NULL OR (sla_target_minutes > 0 AND sla_target_minutes <= 525600)",
            name="ck_wf_stage_sla_range",
        ),
    )
    op.create_index(
        "ix_wf_stage_version_seq", "workflow_stage_definitions", ["template_version_id", "sequence"]
    )

    op.create_table(
        "workflow_instances",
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
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "template_id",
            sa.String(36),
            sa.ForeignKey("workflow_templates.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "template_version_id",
            sa.String(36),
            sa.ForeignKey("workflow_template_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("template_version_number", sa.Integer(), nullable=False),
        sa.Column("definition_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("current_stage_key", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("rework_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("paused_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("blocked_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("cancelled_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paused_total_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('active','paused','blocked','completed','cancelled')",
            name="ck_wf_instance_status",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_wf_instance_revision_positive"),
        sa.CheckConstraint("rework_count >= 0", name="ck_wf_instance_rework_nonneg"),
        sa.CheckConstraint("paused_total_seconds >= 0", name="ck_wf_instance_paused_nonneg"),
    )
    op.create_index(
        "ix_wf_instance_org_status", "workflow_instances", ["organisation_id", "status", "updated_at"]
    )
    op.create_index("ix_wf_instance_project", "workflow_instances", ["project_id", "created_at"])
    # One live instance per project. Partial unique indexes exist in both SQLite and PostgreSQL 16;
    # passing both dialect kwargs keeps a single index name across the two engines.
    op.create_index(
        "uq_wf_instance_live_project",
        "workflow_instances",
        ["project_id"],
        unique=True,
        sqlite_where=sa.text(_LIVE_STATUS_SQL),
        postgresql_where=sa.text(_LIVE_STATUS_SQL),
    )

    op.create_table(
        "workflow_stage_executions",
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
        sa.Column("stage_key", sa.String(64), nullable=False),
        sa.Column("stage_sequence", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column(
            "assignee_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "assigned_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "completed_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sla_target_minutes", sa.Integer(), nullable=True),
        sa.Column("sla_warning_pct", sa.Integer(), nullable=False, server_default="75"),
        sa.Column("paused_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("override_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "skipped_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("skip_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "returned_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("return_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("instance_id", "stage_key", "attempt", name="uq_wf_execution_attempt"),
        sa.CheckConstraint("attempt >= 1", name="ck_wf_execution_attempt_positive"),
        sa.CheckConstraint(
            "status IN ('pending','active','completed','skipped','returned')",
            name="ck_wf_execution_status",
        ),
        sa.CheckConstraint("paused_seconds >= 0", name="ck_wf_execution_paused_nonneg"),
        sa.CheckConstraint("override_count >= 0", name="ck_wf_execution_override_nonneg"),
    )
    op.create_index(
        "ix_wf_execution_instance",
        "workflow_stage_executions",
        ["instance_id", "stage_key", "attempt"],
    )
    op.create_index(
        "ix_wf_execution_assignee",
        "workflow_stage_executions",
        ["organisation_id", "assignee_id", "status"],
    )
    op.create_index(
        "ix_wf_execution_due", "workflow_stage_executions", ["organisation_id", "status", "due_at"]
    )

    op.create_table(
        "workflow_transitions",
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
            sa.ForeignKey("workflow_stage_executions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("from_stage_key", sa.String(64), nullable=True),
        sa.Column("to_stage_key", sa.String(64), nullable=True),
        sa.Column("from_status", sa.String(24), nullable=False, server_default=""),
        sa.Column("to_status", sa.String(24), nullable=False, server_default=""),
        sa.Column(
            "actor_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_role", sa.String(32), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("instance_revision_before", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("instance_revision_after", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(_TRANSITION_KIND_SQL, name="ck_wf_transition_kind"),
    )
    op.create_index(
        "ix_wf_transition_instance", "workflow_transitions", ["instance_id", "created_at"]
    )
    op.create_index(
        "ix_wf_transition_org_created", "workflow_transitions", ["organisation_id", "created_at"]
    )

    op.create_table(
        "workflow_assignment_history",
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
        sa.Column("stage_key", sa.String(64), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column(
            "previous_assignee_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "assignee_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "actor_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("action IN ('assign','reassign','unassign')", name="ck_wf_assignment_action"),
    )
    op.create_index(
        "ix_wf_assignment_instance", "workflow_assignment_history", ["instance_id", "created_at"]
    )
    op.create_index(
        "ix_wf_assignment_org_created",
        "workflow_assignment_history",
        ["organisation_id", "created_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    instances = (
        bind.execute(sa.text("SELECT COUNT(*) FROM workflow_instances")).scalar() or 0
    )
    published_versions = (
        bind.execute(
            sa.text("SELECT COUNT(*) FROM workflow_template_versions WHERE status = 'published'")
        ).scalar()
        or 0
    )
    if instances or published_versions:
        raise RuntimeError(
            "Refusing to downgrade migration 0030_workflow_orchestration: "
            f"{instances} workflow instance(s) and {published_versions} published template "
            "version(s) exist. Dropping these tables would destroy the only record of which process "
            "ran, who moved it and why. Archive or remove those records first."
        )

    op.drop_index("ix_wf_assignment_org_created", table_name="workflow_assignment_history")
    op.drop_index("ix_wf_assignment_instance", table_name="workflow_assignment_history")
    op.drop_table("workflow_assignment_history")

    op.drop_index("ix_wf_transition_org_created", table_name="workflow_transitions")
    op.drop_index("ix_wf_transition_instance", table_name="workflow_transitions")
    op.drop_table("workflow_transitions")

    op.drop_index("ix_wf_execution_due", table_name="workflow_stage_executions")
    op.drop_index("ix_wf_execution_assignee", table_name="workflow_stage_executions")
    op.drop_index("ix_wf_execution_instance", table_name="workflow_stage_executions")
    op.drop_table("workflow_stage_executions")

    op.drop_index("uq_wf_instance_live_project", table_name="workflow_instances")
    op.drop_index("ix_wf_instance_project", table_name="workflow_instances")
    op.drop_index("ix_wf_instance_org_status", table_name="workflow_instances")
    op.drop_table("workflow_instances")

    op.drop_index("ix_wf_stage_version_seq", table_name="workflow_stage_definitions")
    op.drop_table("workflow_stage_definitions")

    op.drop_index("ix_wf_version_template_status", table_name="workflow_template_versions")
    op.drop_table("workflow_template_versions")

    op.drop_index("ix_wf_template_org_state", table_name="workflow_templates")
    op.drop_table("workflow_templates")

    op.drop_index("ix_wf_sla_org", table_name="workflow_sla_policies")
    op.drop_table("workflow_sla_policies")


__all__ = ["downgrade", "upgrade"]
