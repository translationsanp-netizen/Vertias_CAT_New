"""Add enterprise linguistic quality management: MQM frameworks, scoring and evaluations (Phase 21).

Revision ID: 0034_linguistic_quality_mqm
Revises: 0033_operations_scheduling
Create Date: 2027-03-01 09:00:00.000000+00:00

Why a migration is genuinely required
-------------------------------------
The platform already stores *deterministic* QA findings (``qa_findings``): rule violations the software
can check by inspection, with severities describing machine actionability (``error`` blocks export).
Nothing in the schema can hold a *human linguistic judgement* — "this clause omits a legally material
qualification, which is a critical accuracy omission" — because such a judgement has no rule id, belongs
to a person, is expressed in a shared taxonomy, and carries the source and target text as it stood when
the judgement was made.

Nor can the existing schema hold the two things that make a quality *score* trustworthy:

* **versioned, immutable configuration.** A weighted score is a claim relative to specific category ×
  severity weights, a normalisation unit and a threshold. If those can be edited in place, every
  historical score silently becomes a claim about a policy that never existed.
* **separation of duties between reviewers.** Two reviewers evaluating the same document must produce two
  independent records, neither of which the other can edit, plus a disagreement/adjudication trail.

The ten tables below are additive. No existing table, column, constraint, index or row is modified, and
**no backfill is performed**: fabricating an MQM score no reviewer produced is exactly the invented
evidence this phase exists to prevent.

Upgrade behavior
----------------
1. ``quality_frameworks`` — unique ``(organisation_id, framework_key)``.
2. ``quality_framework_versions`` — unique ``(framework_id, version_number)``; one *published* version per
   framework enforced by a partial unique index (supported by both SQLite and PostgreSQL 16); status and
   digest columns; published versions are immutable in the service layer.
3. ``quality_scoring_profiles`` / ``quality_scoring_profile_versions`` — same versioning discipline for
   weights, normalisation unit and thresholds.
4. ``quality_evaluations`` — one reviewer's evaluation of one document under one framework version and one
   scoring profile version, with the resolved digests, counts, points, normalised score in milli-units,
   threshold, outcome, calculation snapshot, optimistic-concurrency ``version`` and lock/reopen evidence.
   Unique ``(document_id, reviewer_id, framework_version_id, scoring_profile_version_id)``.
5. ``quality_findings`` — category, severity, explanation, reviewer, preserved source/target evidence,
   resolution state, internal note; indexes for per-document severity, per-segment and per-evaluation
   queries.
6. ``quality_evaluation_events`` — append-only lifecycle evidence.
7. ``quality_adjudications`` — unique ``(evaluation_a_id, evaluation_b_id, trigger)`` so a double submit
   cannot record two decisions for one dispute.
8. ``quality_calibration_exercises`` / ``quality_calibration_submissions`` — unique
   ``(exercise_id, reviewer_id)``.

Plus one **nullable** ``projects.quality_settings_json`` for the client-visibility policy. ``NULL`` means
"no project policy", which is exactly the pre-Phase-21 behaviour: client visibility stays off until a
project explicitly enables it.

Downgrade behavior
------------------
Fail closed. If any framework, version, profile, evaluation, finding, event, adjudication or calibration
row exists, the downgrade refuses with a ``RuntimeError`` *before* dropping anything. Those rows are the
record of who judged what, under which policy, on what evidence; dropping them would make a quality
dispute unreconstructable. An operator who really wants to remove the feature must archive or delete those
records explicitly first.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0034_linguistic_quality_mqm"
down_revision = "0033_operations_scheduling"
branch_labels = None
depends_on = None

_PUBLISHED_SQL = "status = 'published'"


def upgrade() -> None:
    # ── 1. Frameworks ───────────────────────────────────────────────────────
    op.create_table(
        "quality_frameworks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("framework_key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(16), nullable=False, server_default="active"),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "framework_key", name="uq_quality_framework_key"),
        sa.CheckConstraint("state IN ('active','archived')", name="ck_quality_framework_state"),
    )
    op.create_index("ix_quality_framework_org", "quality_frameworks", ["organisation_id", "state"])

    op.create_table(
        "quality_framework_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "framework_id",
            sa.String(36),
            sa.ForeignKey("quality_frameworks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("definition_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("category_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("version_note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "published_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("framework_id", "version_number", name="uq_quality_framework_version"),
        sa.CheckConstraint("version_number >= 1", name="ck_quality_framework_version_positive"),
        sa.CheckConstraint(
            "status IN ('draft','published','archived')", name="ck_quality_framework_version_status"
        ),
        sa.CheckConstraint("category_count >= 0", name="ck_quality_framework_version_categories"),
    )
    op.create_index(
        "ix_quality_framework_version_framework",
        "quality_framework_versions",
        ["framework_id", "status", "version_number"],
    )
    # At most one published version per framework: a reader must never have to guess which policy is live.
    op.create_index(
        "uq_quality_framework_version_published",
        "quality_framework_versions",
        ["framework_id"],
        unique=True,
        sqlite_where=sa.text(_PUBLISHED_SQL),
        postgresql_where=sa.text(_PUBLISHED_SQL),
    )

    # ── 2. Scoring profiles ─────────────────────────────────────────────────
    op.create_table(
        "quality_scoring_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("profile_key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(16), nullable=False, server_default="active"),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organisation_id", "profile_key", name="uq_quality_profile_key"),
        sa.CheckConstraint("state IN ('active','archived')", name="ck_quality_profile_state"),
    )
    op.create_index("ix_quality_profile_org", "quality_scoring_profiles", ["organisation_id", "state"])

    op.create_table(
        "quality_scoring_profile_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "profile_id",
            sa.String(36),
            sa.ForeignKey("quality_scoring_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "framework_version_id",
            sa.String(36),
            sa.ForeignKey("quality_framework_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("normalisation", sa.String(32), nullable=False, server_default="per_1000_words"),
        sa.Column("weights_json", sa.JSON(), nullable=False),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("definition_sha256", sa.String(64), nullable=False, server_default=""),
        sa.Column("fail_above_milli", sa.Integer(), nullable=False, server_default="10000"),
        sa.Column("critical_limit", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("major_limit", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("version_note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "published_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_id", "version_number", name="uq_quality_profile_version"),
        sa.CheckConstraint("version_number >= 1", name="ck_quality_profile_version_positive"),
        sa.CheckConstraint(
            "status IN ('draft','published','archived')", name="ck_quality_profile_version_status"
        ),
        sa.CheckConstraint(
            "normalisation IN ('per_1000_words','per_1000_segments','per_segment','raw')",
            name="ck_quality_profile_normalisation",
        ),
        sa.CheckConstraint(
            "fail_above_milli >= 0 AND fail_above_milli <= 1000000000",
            name="ck_quality_profile_threshold",
        ),
        sa.CheckConstraint("critical_limit >= 0", name="ck_quality_profile_critical_limit"),
        sa.CheckConstraint("major_limit >= 0", name="ck_quality_profile_major_limit"),
    )
    op.create_index(
        "ix_quality_profile_version_profile",
        "quality_scoring_profile_versions",
        ["profile_id", "status", "version_number"],
    )
    op.create_index(
        "uq_quality_profile_version_published",
        "quality_scoring_profile_versions",
        ["profile_id"],
        unique=True,
        sqlite_where=sa.text(_PUBLISHED_SQL),
        postgresql_where=sa.text(_PUBLISHED_SQL),
    )

    # ── 3. Evaluations ──────────────────────────────────────────────────────
    op.create_table(
        "quality_evaluations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("document_models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reviewer_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "framework_version_id",
            sa.String(36),
            sa.ForeignKey("quality_framework_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "scoring_profile_version_id",
            sa.String(36),
            sa.ForeignKey("quality_scoring_profile_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("framework_sha256", sa.String(64), nullable=False),
        sa.Column("profile_sha256", sa.String(64), nullable=False),
        sa.Column("evaluation_unit", sa.String(16), nullable=False, server_default="document"),
        sa.Column("segments_evaluated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("words_evaluated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("counts_json", sa.JSON(), nullable=False),
        sa.Column("weighted_points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("normalised_score_milli", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("threshold_milli", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("critical_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("major_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("minor_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("neutral_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("outcome", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("calculation_json", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("final", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "locked_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reopen_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reopened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "reopened_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reopen_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "document_id",
            "reviewer_id",
            "framework_version_id",
            "scoring_profile_version_id",
            name="uq_quality_evaluation_identity",
        ),
        sa.CheckConstraint(
            "state IN ('draft','submitted','locked','reopened','superseded')",
            name="ck_quality_evaluation_state",
        ),
        sa.CheckConstraint(
            "outcome IN ('pass','fail','pending')", name="ck_quality_evaluation_outcome"
        ),
        sa.CheckConstraint(
            "evaluation_unit IN ('segment','document')", name="ck_quality_evaluation_unit"
        ),
        sa.CheckConstraint("segments_evaluated >= 0", name="ck_quality_evaluation_segments"),
        sa.CheckConstraint("words_evaluated >= 0", name="ck_quality_evaluation_words"),
        sa.CheckConstraint("version >= 1", name="ck_quality_evaluation_version"),
        sa.CheckConstraint("reopen_count >= 0", name="ck_quality_evaluation_reopen_count"),
    )
    op.create_index(
        "ix_quality_evaluation_document", "quality_evaluations", ["document_id", "created_at"]
    )
    op.create_index(
        "ix_quality_evaluation_org_state", "quality_evaluations", ["organisation_id", "state"]
    )
    op.create_index(
        "ix_quality_evaluation_reviewer", "quality_evaluations", ["reviewer_id", "created_at"]
    )
    op.create_index("ix_quality_evaluation_project", "quality_evaluations", ["project_id", "created_at"])

    # ── 4. Findings ─────────────────────────────────────────────────────────
    op.create_table(
        "quality_findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("document_models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "segment_id", sa.String(36), sa.ForeignKey("segments.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "evaluation_id",
            sa.String(36),
            sa.ForeignKey("quality_evaluations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reviewer_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revision_no", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("segment_ordinal", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("category", sa.String(48), nullable=False),
        sa.Column("subcategory", sa.String(48), nullable=False, server_default=""),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("evidence_source_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence_target_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("resolution", sa.String(16), nullable=False, server_default="open"),
        sa.Column(
            "resolved_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("internal_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "severity IN ('critical','major','minor','neutral')", name="ck_quality_finding_severity"
        ),
        sa.CheckConstraint(
            "resolution IN ('open','accepted','rejected','resolved','withdrawn')",
            name="ck_quality_finding_resolution",
        ),
        sa.CheckConstraint("revision_no >= 0", name="ck_quality_finding_revision"),
    )
    op.create_index(
        "ix_quality_finding_document_severity",
        "quality_findings",
        ["document_id", "severity", "resolution"],
    )
    op.create_index("ix_quality_finding_segment", "quality_findings", ["segment_id", "created_at"])
    op.create_index("ix_quality_finding_evaluation", "quality_findings", ["evaluation_id", "severity"])
    op.create_index(
        "ix_quality_finding_org_category", "quality_findings", ["organisation_id", "category", "created_at"]
    )

    # ── 5. Append-only evaluation events ────────────────────────────────────
    op.create_table(
        "quality_evaluation_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "evaluation_id",
            sa.String(36),
            sa.ForeignKey("quality_evaluations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column(
            "actor_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor_role", sa.String(32), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "event_type IN ('created','submitted','locked','reopened','adjudicated','superseded')",
            name="ck_quality_event_type",
        ),
    )
    op.create_index(
        "ix_quality_event_evaluation", "quality_evaluation_events", ["evaluation_id", "created_at"]
    )
    op.create_index(
        "ix_quality_event_org_created", "quality_evaluation_events", ["organisation_id", "created_at"]
    )

    # ── 6. Adjudications ────────────────────────────────────────────────────
    op.create_table(
        "quality_adjudications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("document_models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "evaluation_a_id",
            sa.String(36),
            sa.ForeignKey("quality_evaluations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "evaluation_b_id",
            sa.String(36),
            sa.ForeignKey("quality_evaluations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("trigger", sa.String(16), nullable=False, server_default="disagreement"),
        sa.Column(
            "adjudicator_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "final_evaluation_id",
            sa.String(36),
            sa.ForeignKey("quality_evaluations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("locked", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "evaluation_a_id", "evaluation_b_id", "trigger", name="uq_quality_adjudication_pair"
        ),
        sa.CheckConstraint(
            "trigger IN ('disagreement','appeal','calibration')", name="ck_quality_adjudication_trigger"
        ),
        sa.CheckConstraint(
            "decision IN ('uphold_a','uphold_b','merged','rejected')",
            name="ck_quality_adjudication_decision",
        ),
        sa.CheckConstraint("evaluation_a_id <> evaluation_b_id", name="ck_quality_adjudication_distinct"),
    )
    op.create_index(
        "ix_quality_adjudication_document", "quality_adjudications", ["document_id", "created_at"]
    )
    op.create_index(
        "ix_quality_adjudication_org", "quality_adjudications", ["organisation_id", "created_at"]
    )

    # ── 7. Calibration ──────────────────────────────────────────────────────
    op.create_table(
        "quality_calibration_exercises",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "document_id",
            sa.String(36),
            sa.ForeignKey("document_models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "framework_version_id",
            sa.String(36),
            sa.ForeignKey("quality_framework_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "scoring_profile_version_id",
            sa.String(36),
            sa.ForeignKey("quality_scoring_profile_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "reference_evaluation_id",
            sa.String(36),
            sa.ForeignKey("quality_evaluations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False, server_default=""),
        sa.Column("state", sa.String(16), nullable=False, server_default="open"),
        sa.Column("participants_json", sa.JSON(), nullable=False),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("state IN ('open','closed')", name="ck_quality_calibration_state"),
    )
    op.create_index(
        "ix_quality_calibration_org", "quality_calibration_exercises", ["organisation_id", "state"]
    )

    op.create_table(
        "quality_calibration_submissions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "exercise_id",
            sa.String(36),
            sa.ForeignKey("quality_calibration_exercises.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reviewer_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "evaluation_id",
            sa.String(36),
            sa.ForeignKey("quality_evaluations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("agreement_json", sa.JSON(), nullable=False),
        sa.Column("exact_agreement_milli", sa.Integer(), nullable=True),
        sa.Column("adjacent_agreement_milli", sa.Integer(), nullable=True),
        sa.Column("kappa_milli", sa.Integer(), nullable=True),
        sa.Column("unavailable_reason", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("exercise_id", "reviewer_id", name="uq_quality_calibration_submission"),
    )
    op.create_index(
        "ix_quality_calibration_submission_exercise",
        "quality_calibration_submissions",
        ["exercise_id", "created_at"],
    )

    # ── 8. Project client-visibility policy (nullable: NULL = no policy) ────
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("quality_settings_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    tables = (
        "quality_frameworks",
        "quality_framework_versions",
        "quality_scoring_profiles",
        "quality_scoring_profile_versions",
        "quality_evaluations",
        "quality_findings",
        "quality_evaluation_events",
        "quality_adjudications",
        "quality_calibration_exercises",
        "quality_calibration_submissions",
    )
    counts = {
        name: bind.execute(sa.text(f"SELECT COUNT(*) FROM {name}")).scalar() or 0 for name in tables
    }
    present = {name: count for name, count in counts.items() if count}
    if present:
        detail = ", ".join(f"{count} {name} row(s)" for name, count in sorted(present.items()))
        raise RuntimeError(
            "Refusing to downgrade migration 0034_linguistic_quality_mqm: "
            f"{detail} exist. Dropping these tables would destroy the record of who judged what, under "
            "which scoring policy, on what evidence. Archive or remove those records first."
        )

    with op.batch_alter_table("projects") as batch:
        batch.drop_column("quality_settings_json")

    op.drop_index(
        "ix_quality_calibration_submission_exercise", table_name="quality_calibration_submissions"
    )
    op.drop_table("quality_calibration_submissions")
    op.drop_index("ix_quality_calibration_org", table_name="quality_calibration_exercises")
    op.drop_table("quality_calibration_exercises")
    op.drop_index("ix_quality_adjudication_org", table_name="quality_adjudications")
    op.drop_index("ix_quality_adjudication_document", table_name="quality_adjudications")
    op.drop_table("quality_adjudications")
    op.drop_index("ix_quality_event_org_created", table_name="quality_evaluation_events")
    op.drop_index("ix_quality_event_evaluation", table_name="quality_evaluation_events")
    op.drop_table("quality_evaluation_events")
    op.drop_index("ix_quality_finding_org_category", table_name="quality_findings")
    op.drop_index("ix_quality_finding_evaluation", table_name="quality_findings")
    op.drop_index("ix_quality_finding_segment", table_name="quality_findings")
    op.drop_index("ix_quality_finding_document_severity", table_name="quality_findings")
    op.drop_table("quality_findings")
    op.drop_index("ix_quality_evaluation_project", table_name="quality_evaluations")
    op.drop_index("ix_quality_evaluation_reviewer", table_name="quality_evaluations")
    op.drop_index("ix_quality_evaluation_org_state", table_name="quality_evaluations")
    op.drop_index("ix_quality_evaluation_document", table_name="quality_evaluations")
    op.drop_table("quality_evaluations")
    op.drop_index(
        "uq_quality_profile_version_published", table_name="quality_scoring_profile_versions"
    )
    op.drop_index(
        "ix_quality_profile_version_profile", table_name="quality_scoring_profile_versions"
    )
    op.drop_table("quality_scoring_profile_versions")
    op.drop_index("ix_quality_profile_org", table_name="quality_scoring_profiles")
    op.drop_table("quality_scoring_profiles")
    op.drop_index(
        "uq_quality_framework_version_published", table_name="quality_framework_versions"
    )
    op.drop_index(
        "ix_quality_framework_version_framework", table_name="quality_framework_versions"
    )
    op.drop_table("quality_framework_versions")
    op.drop_index("ix_quality_framework_org", table_name="quality_frameworks")
    op.drop_table("quality_frameworks")
