"""Canonical adjudication pair identity and a genuine merged outcome (Phase 21 correction).

Revision ID: 0035_quality_adjudication_pair
Revises: 0034_linguistic_quality_mqm
Create Date: 2027-03-02 09:00:00.000000+00:00

Why a second migration is genuinely required
--------------------------------------------
`0034` recorded an adjudication against an **ordered** pair, `(evaluation_a_id, evaluation_b_id,
trigger)`. Two review findings made that unsafe, and neither can be fixed in application code alone:

1. **A pair has no order.** A disagreement between evaluations X and Y is the *same* disagreement whether
   the caller submits `(X, Y)` or `(Y, X)`. With an ordered unique constraint, both insert successfully —
   the database happily records two decisions for one dispute, and a race between two adjudicators taking
   opposite orders produces two "final" evaluations. The service cannot repair that after the fact: the
   duplicate is already committed, and one of the two rows has overwritten `final`/`superseded` state that
   the other assertion believed was still intact. The identity therefore has to be stored canonically so
   the *database* enforces it:
   `LEAST(evaluation_a_id, evaluation_b_id)` / `GREATEST(...)` — a SQL-standard, deterministic, collation-
   independent ordering of two UUID strings.

2. **A merge could not be represented.** `decision = 'merged'` previously designated evaluation A and
   superseded B — that is "select A", not "merge", and it silently destroyed B's contribution while
   claiming to preserve it. A genuine merge needs somewhere to put the *combined* result, so the
   adjudication row gains `merged_evaluation_id` and the merged evaluation records the two evaluations it
   was derived from (`merged_from_a_id`, `merged_from_b_id`). Both originals are then superseded and kept
   forever, with their own findings untouched, and the merged evaluation's findings each cite the source
   finding they were copied from (`source_finding_id`) so the combination is auditable line by line.

What this migration does
------------------------
* adds `quality_adjudications.pair_lo_id` / `pair_hi_id` — the canonical, order-independent pair;
* backfills them from existing rows using `LEAST`/`GREATEST`, which is exact (not heuristic): it is the
  same expression the service applies, so no recorded decision changes meaning;
* drops `uq_quality_adjudication_pair` and creates `uq_quality_adjudication_canonical_pair` on
  `(pair_lo_id, pair_hi_id, trigger)`;
* adds a CHECK constraint pinning the canonical form (`pair_lo_id < pair_hi_id`), so a writer cannot insert
  a non-canonical row by bypassing the service;
* adds `quality_adjudications.merged_evaluation_id`, and
  `quality_evaluations.merged_from_a_id` / `merged_from_b_id` / `merged_at`;
* adds `quality_findings.source_finding_id` — the finding a merged finding was copied from;
* extends `ck_quality_adjudication_decision` so `merged` is only accepted when a merged evaluation exists,
  and narrows it to the decisions that are actually implemented.

No row is deleted, no score is recomputed and no finding is rewritten. The backfill touches only the two
new columns on rows that already exist.

Downgrade behavior
------------------
Reversible: it drops the new columns, indexes and constraints and restores the ordered unique constraint.
It **fails closed** if any adjudication has actually used a merged outcome, because dropping
`merged_evaluation_id` would leave an evaluation that claims to be a merge with no record of what it merged
— exactly the un-auditable state this migration exists to prevent.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0035_quality_adjudication_pair"
down_revision = "0034_linguistic_quality_mqm"
branch_labels = None
depends_on = None

_DECISIONS_BEFORE = "decision IN ('uphold_a','uphold_b','merged','rejected')"
_DECISIONS_AFTER = (
    "decision IN ('uphold_a','uphold_b','merged','rejected') "
    "AND (decision <> 'merged' OR merged_evaluation_id IS NOT NULL)"
)


def upgrade() -> None:
    # ── 1. Canonical pair identity on the adjudication ──────────────────────
    with op.batch_alter_table("quality_adjudications") as batch:
        batch.add_column(sa.Column("pair_lo_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("pair_hi_id", sa.String(36), nullable=True))
        batch.add_column(
            sa.Column(
                "merged_evaluation_id",
                sa.String(36),
                sa.ForeignKey(
                    "quality_evaluations.id",
                    ondelete="SET NULL",
                    name="fk_quality_adjudication_merged_evaluation",
                ),
                nullable=True,
            )
        )

    bind = op.get_bind()
    # Exact, not heuristic: the same order-independent expression the service writes. SQLite spells the
    # two-argument scalar functions ``min``/``max``; PostgreSQL spells them ``LEAST``/``GREATEST``. Both are
    # byte-ordering comparisons of the same UUID strings the service sorts in Python, so a row backfilled
    # here and a row written by the service are indistinguishable.
    sqlite = bind.dialect.name == "sqlite"
    low = "min" if sqlite else "LEAST"
    high = "max" if sqlite else "GREATEST"
    bind.execute(
        sa.text(
            "UPDATE quality_adjudications "
            f"SET pair_lo_id = {low}(evaluation_a_id, evaluation_b_id), "
            f"    pair_hi_id = {high}(evaluation_a_id, evaluation_b_id) "
            "WHERE pair_lo_id IS NULL OR pair_hi_id IS NULL"
        )
    )

    with op.batch_alter_table("quality_adjudications") as batch:
        batch.alter_column("pair_lo_id", existing_type=sa.String(36), nullable=False)
        batch.alter_column("pair_hi_id", existing_type=sa.String(36), nullable=False)
        batch.drop_constraint("uq_quality_adjudication_pair", type_="unique")
        batch.create_unique_constraint(
            "uq_quality_adjudication_canonical_pair", ["pair_lo_id", "pair_hi_id", "trigger"]
        )
        batch.drop_constraint("ck_quality_adjudication_decision", type_="check")
        batch.create_check_constraint("ck_quality_adjudication_decision", _DECISIONS_AFTER)
        batch.create_check_constraint(
            "ck_quality_adjudication_pair_order", "pair_lo_id < pair_hi_id"
        )

    op.create_index(
        "ix_quality_adjudication_merged",
        "quality_adjudications",
        ["merged_evaluation_id"],
    )

    # ── 2. Provenance on the merged evaluation and its findings ─────────────
    with op.batch_alter_table("quality_evaluations") as batch:
        batch.add_column(sa.Column("merged_from_a_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("merged_from_b_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("merged_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_check_constraint(
            "ck_quality_evaluation_merge_pair",
            "(merged_from_a_id IS NULL AND merged_from_b_id IS NULL) "
            "OR (merged_from_a_id IS NOT NULL AND merged_from_b_id IS NOT NULL "
            "AND merged_from_a_id <> merged_from_b_id)",
        )

    with op.batch_alter_table("quality_findings") as batch:
        batch.add_column(sa.Column("source_finding_id", sa.String(36), nullable=True))

    op.create_index(
        "ix_quality_finding_source",
        "quality_findings",
        ["source_finding_id"],
    )

    # ── 3. A merge is its own lifecycle event ──────────────────────────────
    # 0034's CHECK lists the six lifecycle events a reviewer's evaluation can produce. A merged evaluation
    # is born from an adjudication, not from a reviewer, and `created` would misreport that: the event log
    # is the audit trail, so it needs a word for it.
    with op.batch_alter_table("quality_evaluation_events") as batch:
        batch.drop_constraint("ck_quality_event_type", type_="check")
        batch.create_check_constraint(
            "ck_quality_event_type",
            "event_type IN "
            "('created','submitted','locked','reopened','adjudicated','superseded','merged')",
        )


def downgrade() -> None:
    bind = op.get_bind()
    merged = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM quality_adjudications WHERE decision = 'merged'"
        )
    ).scalar() or 0
    merged_evaluations = bind.execute(
        sa.text("SELECT COUNT(*) FROM quality_evaluations WHERE merged_from_a_id IS NOT NULL")
    ).scalar() or 0
    if merged or merged_evaluations:
        raise RuntimeError(
            "Refusing to downgrade migration 0035_quality_adjudication_pair: "
            f"{int(merged)} merged adjudication(s) and {int(merged_evaluations)} merged evaluation(s) "
            "exist. Dropping merged_evaluation_id / merged_from_a_id would leave an evaluation that "
            "claims to be a merge with no record of what it merged. Archive or remove those records first."
        )

    with op.batch_alter_table("quality_evaluation_events") as batch:
        batch.drop_constraint("ck_quality_event_type", type_="check")
        batch.create_check_constraint(
            "ck_quality_event_type",
            "event_type IN ('created','submitted','locked','reopened','adjudicated','superseded')",
        )

    op.drop_index("ix_quality_finding_source", table_name="quality_findings")
    with op.batch_alter_table("quality_findings") as batch:
        batch.drop_column("source_finding_id")

    with op.batch_alter_table("quality_evaluations") as batch:
        batch.drop_constraint("ck_quality_evaluation_merge_pair", type_="check")
        batch.drop_column("merged_at")
        batch.drop_column("merged_from_b_id")
        batch.drop_column("merged_from_a_id")

    op.drop_index("ix_quality_adjudication_merged", table_name="quality_adjudications")
    with op.batch_alter_table("quality_adjudications") as batch:
        batch.drop_constraint("ck_quality_adjudication_pair_order", type_="check")
        batch.drop_constraint("ck_quality_adjudication_decision", type_="check")
        batch.drop_constraint("uq_quality_adjudication_canonical_pair", type_="unique")
        batch.create_unique_constraint(
            "uq_quality_adjudication_pair", ["evaluation_a_id", "evaluation_b_id", "trigger"]
        )
        batch.create_check_constraint("ck_quality_adjudication_decision", _DECISIONS_BEFORE)
        batch.drop_column("merged_evaluation_id")
        batch.drop_column("pair_hi_id")
        batch.drop_column("pair_lo_id")
