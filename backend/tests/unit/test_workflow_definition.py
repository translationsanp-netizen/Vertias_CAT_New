"""Phase 17 unit tests — the pure workflow-definition domain.

Everything here is stdlib + the module under test: no database, no HTTP, no fixtures. That keeps the
publication rules (what a workflow *may* say) separable from persistence and authorization, so a
failure points at exactly one layer.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import pairwise

import pytest
from app.domain.workflow_definition import (
    CRITERION_ALL_SEGMENTS_REVIEWED,
    CRITERION_ALL_SEGMENTS_TRANSLATED,
    CRITERION_DELIVERY_RELEASED,
    CRITERION_DOCUMENTS_APPROVED,
    CRITERION_LABELS,
    CRITERION_MANUAL,
    CRITERION_NO_BLOCKING_QA,
    EVIDENCE_COMPLETION_CRITERIA,
    EXECUTION_STATUSES,
    INSTANCE_STATUSES,
    LIVE_INSTANCE_STATUSES,
    MAX_STAGES,
    PROTECTED_STAGE_TYPES,
    REVIEW_LIKE_STAGE_TYPES,
    SKIPPABLE_STAGE_TYPES,
    SLA_MET,
    SLA_MISSED,
    SLA_NOT_APPLICABLE,
    SLA_ON_TRACK,
    SLA_OVERDUE,
    SLA_STATES,
    SLA_WARNING,
    STAGE_TYPES,
    STARTER_TEMPLATE_KEY,
    TRANSITION_KINDS,
    WORKFLOW_ROLE_NAMES,
    CompletionEvidence,
    StageDefinition,
    WorkflowDefinitionError,
    canonical_definition_payload,
    canonical_json_bytes,
    compute_sla_state,
    definition_sha256,
    evaluate_completion_criterion,
    sla_deadline,
    sla_elapsed_seconds,
    stages_from_payload,
    starter_stages,
    validate_definition,
)

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def _stage(**overrides: object) -> StageDefinition:
    base: dict[str, object] = {
        "stage_key": "translation",
        "display_name": "Translation",
        "stage_type": "translation",
        "sequence": 1,
        "responsible_roles": ("translator",),
    }
    base.update(overrides)
    return StageDefinition(**base)  # type: ignore[arg-type]


# ── Vocabulary ──────────────────────────────────────────────────────────────


def test_vocabularies_are_disjoint_and_client_cannot_be_responsible() -> None:
    assert "client" not in WORKFLOW_ROLE_NAMES
    assert set(WORKFLOW_ROLE_NAMES) == {"platform_admin", "admin", "pm", "translator", "reviewer"}
    assert len(STAGE_TYPES) == 7
    assert LIVE_INSTANCE_STATUSES == frozenset({"active", "paused", "blocked"})
    assert LIVE_INSTANCE_STATUSES.issubset(INSTANCE_STATUSES)
    assert len(TRANSITION_KINDS) == 12
    assert EXECUTION_STATUSES == frozenset({"pending", "active", "completed", "skipped", "returned"})
    assert SLA_STATES == frozenset(
        {"on_track", "warning", "overdue", "met", "missed", "not_applicable"}
    )
    # QA resolution is deliberately *not* review-like: fixing findings is the author's job.
    assert REVIEW_LIKE_STAGE_TYPES == frozenset({"review", "approval"})


def test_every_criterion_has_a_human_label() -> None:
    for criterion in (
        CRITERION_MANUAL,
        CRITERION_ALL_SEGMENTS_TRANSLATED,
        CRITERION_ALL_SEGMENTS_REVIEWED,
        CRITERION_NO_BLOCKING_QA,
        CRITERION_DOCUMENTS_APPROVED,
        CRITERION_DELIVERY_RELEASED,
    ):
        assert CRITERION_LABELS[criterion].strip()


# ── The starter reference definition ────────────────────────────────────────


def test_starter_definition_is_valid_and_follows_the_documented_shape() -> None:
    stages = starter_stages()
    validate_definition(stages)
    assert [s.stage_key for s in stages] == [
        "project_preparation",
        "translation",
        "independent_review",
        "qa_resolution",
        "final_approval",
        "client_handover",
    ]
    assert [s.sequence for s in stages] == [1, 2, 3, 4, 5, 6]
    assert stages[0].predecessor_keys == ()
    # Each later stage names its immediate predecessor, so "missing predecessor" is testable.
    for previous, stage in pairwise(stages):
        assert stage.predecessor_keys == (previous.stage_key,)
    # Review rework points backwards to translation: returning work is a declared edge.
    assert stages[2].rework_target_key == "translation"
    assert STARTER_TEMPLATE_KEY == "standard-linguistic-production"


def test_starter_definition_carries_sla_targets_and_only_the_first_stage_is_critical() -> None:
    stages = starter_stages()
    assert all(stage.sla_target_minutes for stage in stages)
    for stage in stages:
        assert stage.sla_target_minutes is not None
        assert 1 <= stage.sla_target_minutes <= 525_600
        assert 1 <= stage.sla_warning_pct <= 99
    # Skipping is opt-in, and only the terminal handover documents allow it in the reference.
    assert [s.stage_key for s in stages if s.allow_skip] == ["client_handover"]
    assert stages[-1].skip_authorized_roles == ("admin", "pm")


def test_starter_digest_is_reproducible_and_ignores_input_order() -> None:
    forward = starter_stages()
    shuffled = list(reversed(starter_stages()))
    assert definition_sha256(forward) == definition_sha256(shuffled)
    assert definition_sha256(forward) == definition_sha256(starter_stages())
    assert len(definition_sha256(forward)) == 64


# ── Validation: accepted shapes ─────────────────────────────────────────────


def test_single_stage_and_minimal_definition_are_valid() -> None:
    validate_definition([_stage()])


def test_every_stage_type_is_accepted() -> None:
    stages = [
        _stage(
            stage_key=f"stage_{index}",
            display_name=f"Stage {index}",
            stage_type=stage_type,
            sequence=index + 1,
        )
        for index, stage_type in enumerate(sorted(STAGE_TYPES))
    ]
    validate_definition(stages)


def test_rework_and_predecessor_edges_may_point_backwards_only() -> None:
    validate_definition(
        [
            _stage(stage_key="translation", sequence=1, completion_criteria="all_segments_translated"),
            _stage(
                stage_key="review",
                display_name="Review",
                stage_type="review",
                sequence=2,
                responsible_roles=("reviewer",),
                predecessor_keys=("translation",),
                rework_target_key="translation",
            ),
        ]
    )


def test_skippable_stage_requires_an_authorized_role() -> None:
    validate_definition(
        [
            _stage(stage_key="prep", display_name="Prep", stage_type="preparation", sequence=1),
            _stage(
                stage_key="handover",
                display_name="Handover",
                stage_type="handover",
                sequence=2,
                responsible_roles=("pm",),
                allow_skip=True,
                skip_authorized_roles=("admin",),
            ),
        ]
    )


def test_authoritative_control_stages_are_never_skippable() -> None:
    """A skip is a process shortcut; it must never be able to stand in for a control.

    Review, QA and approval are the platform's independent-review, QA and approval gates. Allowing a
    definition to mark one skippable would let an "authorized" operator bypass exactly the control the
    gate exists to provide, so publication refuses it.
    """
    assert PROTECTED_STAGE_TYPES == {"review", "qa", "approval"}
    assert SKIPPABLE_STAGE_TYPES == {"preparation", "translation", "handover", "custom"}
    assert PROTECTED_STAGE_TYPES | SKIPPABLE_STAGE_TYPES == STAGE_TYPES
    assert not (PROTECTED_STAGE_TYPES & SKIPPABLE_STAGE_TYPES)

    for stage_type in sorted(PROTECTED_STAGE_TYPES):
        with pytest.raises(WorkflowDefinitionError) as exc:
            validate_definition(
                [
                    _stage(
                        stage_key="prep",
                        display_name="Prep",
                        stage_type="preparation",
                        sequence=1,
                    ),
                    _stage(
                        stage_key="control",
                        display_name="Control",
                        stage_type=stage_type,
                        sequence=2,
                        responsible_roles=("reviewer", "pm"),
                        predecessor_keys=("prep",),
                        allow_skip=True,
                        skip_authorized_roles=("admin",),
                    ),
                ]
            )
        assert any("authoritative control" in problem for problem in exc.value.problems), (
            stage_type,
            exc.value.problems,
        )

    # An ordinary (non-control) stage may still be skippable. The first stage never may be, because
    # nothing would have run, so each definition starts with an unskippable preparation stage.
    for stage_type in sorted(SKIPPABLE_STAGE_TYPES):
        validate_definition(
            [
                _stage(
                    stage_key="prep",
                    display_name="Prep",
                    stage_type="preparation",
                    sequence=1,
                    responsible_roles=("pm",),
                ),
                _stage(
                    stage_key="optional_step",
                    display_name="Optional step",
                    stage_type=stage_type,
                    sequence=2,
                    responsible_roles=("pm",),
                    predecessor_keys=("prep",),
                    allow_skip=True,
                    skip_authorized_roles=("pm",),
                ),
            ]
        )


def test_evidence_completion_criteria_are_the_gated_ones() -> None:
    """Exactly the criteria that read another subsystem's gate are "evidence" criteria."""
    assert EVIDENCE_COMPLETION_CRITERIA == {
        "all_segments_translated",
        "all_segments_reviewed",
        "no_blocking_qa",
        "documents_approved",
        "delivery_released",
    }
    assert CRITERION_MANUAL not in EVIDENCE_COMPLETION_CRITERIA


# ── Validation: rejections ──────────────────────────────────────────────────


def test_empty_definition_is_rejected() -> None:
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition([])
    assert "at least one stage" in str(exc.value)


def test_too_many_stages_is_rejected() -> None:
    stages = [
        _stage(stage_key=f"stage_{index}", display_name=f"S{index}", sequence=index + 1)
        for index in range(MAX_STAGES + 1)
    ]
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition(stages)
    assert any(str(MAX_STAGES) in problem for problem in exc.value.problems)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"stage_key": "Translation"}, "stage_key must match"),
        ({"stage_key": ""}, "stage_key must match"),
        ({"stage_key": "1_translation"}, "stage_key must match"),
        ({"display_name": "   "}, "display_name is required"),
        ({"display_name": "x" * 121}, "at most 120 characters"),
        ({"stage_type": "deployment"}, "unknown stage_type"),
        ({"completion_criteria": "vibes"}, "unknown completion_criteria"),
        ({"responsible_roles": ()}, "at least one responsible role"),
        ({"responsible_roles": ("client",)}, "cannot be responsible"),
        ({"responsible_roles": ("translator", "owner")}, "cannot be responsible"),
        ({"sequence": 0}, "sequence must be a positive integer"),
        ({"sla_target_minutes": 0}, "sla_target_minutes must be between"),
        ({"sla_target_minutes": 525_601}, "sla_target_minutes must be between"),
        ({"sla_warning_pct": 0}, "sla_warning_pct must be between 1 and 99"),
        ({"sla_warning_pct": 100}, "sla_warning_pct must be between 1 and 99"),
        ({"instructions": "x" * 2001}, "instructions must be at most"),
        ({"allow_skip": True}, "allow_skip requires at least one role"),
        (
            {"allow_skip": True, "skip_authorized_roles": ("client",)},
            "skip_authorized_roles contains unknown role",
        ),
    ],
)
def test_stage_level_problems_are_all_reported(
    overrides: dict[str, object], expected: str
) -> None:
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition([_stage(**overrides)])
    assert any(expected in problem for problem in exc.value.problems), exc.value.problems


def test_duplicate_keys_and_sequences_are_both_reported() -> None:
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition(
            [
                _stage(stage_key="translation", sequence=1),
                _stage(stage_key="translation", sequence=1),
            ]
        )
    joined = "; ".join(exc.value.problems)
    assert "Duplicate stage keys: translation" in joined
    assert "Duplicate stage sequence numbers: 1" in joined


def test_sequence_must_be_contiguous_from_one() -> None:
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition(
            [
                _stage(stage_key="prep", stage_type="preparation", sequence=1),
                _stage(stage_key="handover", stage_type="handover", sequence=3),
            ]
        )
    assert any("contiguous" in problem for problem in exc.value.problems)


def test_first_stage_cannot_be_skippable() -> None:
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition(
            [
                _stage(
                    allow_skip=True,
                    skip_authorized_roles=("admin",),
                )
            ]
        )
    assert any("first stage cannot be skippable" in problem for problem in exc.value.problems)


@pytest.mark.parametrize(
    ("stages", "expected"),
    [
        # Self-reference.
        ({"predecessor_keys": ("translation",)}, "cannot list itself"),
        # Missing stage.
        ({"predecessor_keys": ("nonexistent",)}, "does not exist in this definition"),
        # Duplicate entry.
        ({"predecessor_keys": ("prep", "prep")}, "listed twice"),
        # Forward reference / cycle.
        ({"predecessor_keys": ("later",)}, "must come earlier in the sequence"),
    ],
)
def test_predecessor_problems(stages: dict[str, object], expected: str) -> None:
    definition = [
        _stage(
            stage_key="prep",
            display_name="Prep",
            stage_type="preparation",
            sequence=1,
        ),
        _stage(stage_key="translation", sequence=2, **stages),
        _stage(stage_key="later", display_name="Later", stage_type="qa", sequence=3),
    ]
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition(definition)
    assert any(expected in problem for problem in exc.value.problems), exc.value.problems


def test_rework_target_must_be_an_earlier_stage() -> None:
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition(
            [
                _stage(stage_key="translation", sequence=1, rework_target_key="review"),
                _stage(
                    stage_key="review",
                    display_name="Review",
                    stage_type="review",
                    sequence=2,
                    responsible_roles=("reviewer",),
                ),
            ]
        )
    assert any("must be an earlier stage" in p for p in exc.value.problems)

    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition([_stage(rework_target_key="nowhere")])
    assert any("does not exist in this definition" in p for p in exc.value.problems)


def test_error_lists_every_problem_not_only_the_first() -> None:
    with pytest.raises(WorkflowDefinitionError) as exc:
        validate_definition(
            [
                _stage(stage_key="Bad Key", display_name="", sequence=0, responsible_roles=()),
            ]
        )
    assert len(exc.value.problems) >= 4
    payload = exc.value.to_dict()
    assert payload["problem_count"] == len(exc.value.problems)
    assert payload["problems"] == exc.value.problems


# ── Canonical form and serialization ────────────────────────────────────────


def test_stage_round_trips_through_dict() -> None:
    stage = _stage(
        responsible_roles=("translator", "reviewer"),
        predecessor_keys=("prep",),
        completion_criteria=CRITERION_ALL_SEGMENTS_REVIEWED,
        allow_skip=True,
        skip_authorized_roles=("pm",),
        sla_target_minutes=1440,
        sla_warning_pct=60,
        rework_target_key="prep",
        instructions="Check every segment.",
    )
    assert StageDefinition.from_dict(stage.to_dict()) == stage


def test_definition_payload_is_ordered_by_sequence_and_parses_back() -> None:
    stages = starter_stages()
    payload = canonical_definition_payload(list(reversed(stages)))
    assert [item["sequence"] for item in payload] == [1, 2, 3, 4, 5, 6]
    assert stages_from_payload(payload) == stages


def test_canonical_json_is_deterministic_and_key_sorted() -> None:
    assert canonical_json_bytes({"b": 1, "a": 2}) == b'{"a":2,"b":1}'
    assert canonical_json_bytes({"a": [1, 2]}) == canonical_json_bytes({"a": [1, 2]})


def test_digest_changes_when_any_field_changes() -> None:
    base = definition_sha256(starter_stages())
    reordered_display = starter_stages()
    reordered_display[1] = StageDefinition.from_dict(
        {**reordered_display[1].to_dict(), "display_name": "Translation (revised)"}
    )
    assert definition_sha256(reordered_display) != base

    sla_changed = starter_stages()
    sla_changed[0] = StageDefinition.from_dict(
        {**sla_changed[0].to_dict(), "sla_target_minutes": 481}
    )
    assert definition_sha256(sla_changed) != base


def test_unknown_and_malformed_payloads_are_rejected() -> None:
    with pytest.raises(WorkflowDefinitionError):
        stages_from_payload({"stages": []})
    with pytest.raises(WorkflowDefinitionError):
        stages_from_payload(["not-a-stage"])
    with pytest.raises(WorkflowDefinitionError):
        stages_from_payload(None)


# ── Completion criteria ─────────────────────────────────────────────────────


def test_manual_criterion_always_completes() -> None:
    assert evaluate_completion_criterion(CRITERION_MANUAL, CompletionEvidence()) == (True, [])


def test_all_segments_translated_requires_evidence_and_no_pending_work() -> None:
    assert evaluate_completion_criterion(
        CRITERION_ALL_SEGMENTS_TRANSLATED, CompletionEvidence(total_segments=0)
    )[0] is False
    satisfied, reasons = evaluate_completion_criterion(
        CRITERION_ALL_SEGMENTS_TRANSLATED,
        CompletionEvidence(total_segments=10, translated_segments=7),
    )
    assert satisfied is False
    assert "3 of 10" in reasons[0]
    assert evaluate_completion_criterion(
        CRITERION_ALL_SEGMENTS_TRANSLATED,
        CompletionEvidence(total_segments=10, translated_segments=10),
    ) == (True, [])


def test_all_segments_reviewed_and_no_blocking_qa() -> None:
    assert evaluate_completion_criterion(
        CRITERION_ALL_SEGMENTS_REVIEWED,
        CompletionEvidence(total_segments=4, reviewed_segments=4),
    ) == (True, [])
    assert evaluate_completion_criterion(
        CRITERION_ALL_SEGMENTS_REVIEWED,
        CompletionEvidence(total_segments=4, reviewed_segments=3),
    )[0] is False
    satisfied, reasons = evaluate_completion_criterion(
        CRITERION_NO_BLOCKING_QA,
        CompletionEvidence(total_segments=4, blocking_qa_segments=2),
    )
    assert satisfied is False
    assert "QA finding" in reasons[0]
    assert evaluate_completion_criterion(
        CRITERION_NO_BLOCKING_QA, CompletionEvidence(total_segments=4)
    ) == (True, [])


def test_documents_approved_and_delivery_released_criteria() -> None:
    assert evaluate_completion_criterion(
        CRITERION_DOCUMENTS_APPROVED,
        CompletionEvidence(total_documents=2, approved_documents=1),
    )[0] is False
    assert evaluate_completion_criterion(
        CRITERION_DOCUMENTS_APPROVED,
        CompletionEvidence(total_documents=2, approved_documents=2),
    ) == (True, [])
    assert evaluate_completion_criterion(
        CRITERION_DELIVERY_RELEASED, CompletionEvidence()
    )[0] is False
    assert evaluate_completion_criterion(
        CRITERION_DELIVERY_RELEASED, CompletionEvidence(released_delivery_packages=1)
    ) == (True, [])


def test_unknown_criterion_fails_closed() -> None:
    satisfied, reasons = evaluate_completion_criterion("auto_approve", CompletionEvidence())
    assert satisfied is False
    assert "Unknown completion criterion" in reasons[0]


def test_evidence_serializes_for_diagnostics() -> None:
    evidence = CompletionEvidence(total_segments=10, translated_segments=4, blocking_qa_segments=1)
    payload = evidence.to_dict()
    assert payload["total_segments"] == 10
    assert set(payload) == {
        "total_segments",
        "translated_segments",
        "reviewed_segments",
        "blocking_qa_segments",
        "total_documents",
        "approved_documents",
        "released_delivery_packages",
    }


# ── SLA maths ───────────────────────────────────────────────────────────────


def test_sla_not_applicable_without_target_or_entry() -> None:
    base = {
        "entered_at": NOW,
        "completed_at": None,
        "target_minutes": 60,
        "warning_pct": 75,
        "paused_seconds": 0,
        "now": NOW,
    }
    assert compute_sla_state(**{**base, "target_minutes": None}) == SLA_NOT_APPLICABLE
    assert compute_sla_state(**{**base, "entered_at": None}) == SLA_NOT_APPLICABLE


def test_sla_states_progress_on_track_warning_overdue() -> None:
    def state(minutes: float) -> str:
        return compute_sla_state(
            entered_at=NOW,
            completed_at=None,
            target_minutes=60,
            warning_pct=75,
            paused_seconds=0,
            now=NOW + timedelta(minutes=minutes),
        )

    assert state(0) == SLA_ON_TRACK
    assert state(44) == SLA_ON_TRACK
    assert state(45) == SLA_WARNING  # exactly the 75% threshold
    assert state(59.9) == SLA_WARNING
    assert state(60) == SLA_OVERDUE
    assert state(120) == SLA_OVERDUE


def test_paused_seconds_stop_the_sla_clock() -> None:
    # 90 wall-clock minutes, 45 of them paused -> 45 active minutes of a 60 minute budget = 75%.
    assert (
        compute_sla_state(
            entered_at=NOW,
            completed_at=None,
            target_minutes=60,
            warning_pct=75,
            paused_seconds=2700,
            now=NOW + timedelta(minutes=90),
        )
        == SLA_WARNING
    )
    # Without the pause the same wall clock would already be overdue.
    assert (
        compute_sla_state(
            entered_at=NOW,
            completed_at=None,
            target_minutes=60,
            warning_pct=75,
            paused_seconds=0,
            now=NOW + timedelta(minutes=90),
        )
        == SLA_OVERDUE
    )
    assert (
        sla_elapsed_seconds(
            entered_at=NOW,
            completed_at=None,
            paused_seconds=2700,
            now=NOW + timedelta(minutes=90),
        )
        == 2700
    )


def test_completed_executions_report_met_or_missed() -> None:
    assert (
        compute_sla_state(
            entered_at=NOW,
            completed_at=NOW + timedelta(minutes=30),
            target_minutes=60,
            warning_pct=75,
            paused_seconds=0,
            now=NOW + timedelta(days=1),
        )
        == SLA_MET
    )
    assert (
        compute_sla_state(
            entered_at=NOW,
            completed_at=NOW + timedelta(minutes=90),
            target_minutes=60,
            warning_pct=75,
            paused_seconds=0,
            now=NOW + timedelta(days=1),
        )
        == SLA_MISSED
    )


def test_elapsed_never_goes_negative() -> None:
    assert (
        sla_elapsed_seconds(
            entered_at=NOW,
            completed_at=None,
            paused_seconds=10 * 3600,
            now=NOW + timedelta(hours=1),
        )
        == 0
    )
    assert sla_elapsed_seconds(entered_at=None, completed_at=None, paused_seconds=0, now=NOW) == 0


def test_deadline_accounts_for_paused_time() -> None:
    assert sla_deadline(NOW, 60) == NOW + timedelta(minutes=60)
    assert sla_deadline(NOW, 60, paused_seconds=900) == NOW + timedelta(minutes=75)
