"""Phase 18 — escalation policy validation (pure domain).

The properties that keep escalation governance safe are enforced here, before any row is written:

* every problem is reported at once (an operator fixes the policy in one pass);
* the escalation identity ``(trigger, level)`` is unique, because that pair is half of the database
  idempotency key that makes duplicate alerts impossible;
* client accounts can never be an escalation recipient, in any spelling;
* ``overdue_extension`` must say *how long after* the deadline it fires;
* ``roles``/``users`` strategies must carry their members;
* the digest is stable and changes with the rules (published versions are reproducible).
"""

from __future__ import annotations

import pytest
from app.domain.escalation_policy import (
    RECIPIENT_ASSIGNEE,
    RECIPIENT_ORG_ADMINS,
    RECIPIENT_PROJECT_MANAGER,
    RECIPIENT_ROLES,
    RECIPIENT_USERS,
    SEVERITY_RANK,
    TRIGGER_OVERDUE,
    TRIGGER_OVERDUE_EXTENSION,
    TRIGGER_WARNING,
    EscalationPolicyDefinition,
    EscalationPolicyError,
    canonical_policy_payload,
    default_policy_definition,
    policy_sha256,
)


def _rule(**overrides: object) -> dict[str, object]:
    rule: dict[str, object] = {
        "trigger": TRIGGER_WARNING,
        "level": 1,
        "severity": "medium",
        "recipient_strategy": RECIPIENT_ASSIGNEE,
        "offset_minutes": 0,
    }
    rule.update(overrides)
    return rule


def _policy(*rules: dict[str, object], notes: str = "") -> EscalationPolicyDefinition:
    return EscalationPolicyDefinition.from_payload({"rules": list(rules), "notes": notes})


def test_default_policy_warns_then_escalates_to_pm_then_admins() -> None:
    policy = default_policy_definition()
    assert [rule.level for rule in policy.rules] == [1, 2, 3]
    assert [rule.recipient_strategy for rule in policy.rules] == [
        RECIPIENT_ASSIGNEE,
        RECIPIENT_PROJECT_MANAGER,
        RECIPIENT_ORG_ADMINS,
    ]
    assert SEVERITY_RANK[policy.rules[0].severity] < SEVERITY_RANK[policy.rules[2].severity]
    # The last resort is the strictest severity and fires only after a full day overdue.
    assert policy.rules[2].trigger == TRIGGER_OVERDUE_EXTENSION
    assert policy.rules[2].offset_minutes == 1440


def test_valid_policy_round_trips_and_sorts_by_level() -> None:
    policy = _policy(
        _rule(trigger=TRIGGER_OVERDUE, level=2, severity="high",
              recipient_strategy=RECIPIENT_ORG_ADMINS),
        _rule(trigger=TRIGGER_WARNING, level=1, severity="low"),
    )
    assert [rule.level for rule in policy.rules] == [1, 2]
    reparsed = EscalationPolicyDefinition.from_payload(canonical_policy_payload(policy))
    assert reparsed.sha256() == policy.sha256()
    assert policy_sha256(reparsed) == policy_sha256(policy)


def test_digest_changes_with_any_rule_change() -> None:
    base = _policy(_rule())
    assert base.sha256() == _policy(_rule()).sha256()
    for changed in (
        _rule(severity="high"),
        _rule(level=3),
        _rule(offset_minutes=30),
        _rule(recipient_strategy=RECIPIENT_PROJECT_MANAGER),
    ):
        assert _policy(changed).sha256() != base.sha256(), changed


@pytest.mark.parametrize(
    ("rules", "fragment"),
    [
        ([], "At least one rule"),
        ([_rule(trigger="whenever")], "unknown trigger"),
        ([_rule(level=0)], "level must be between"),
        ([_rule(level=99)], "level must be between"),
        ([_rule(severity="apocalyptic")], "unknown severity"),
        ([_rule(recipient_strategy="everyone")], "unknown recipient_strategy"),
        ([_rule(offset_minutes=-5)], "offset_minutes"),
        ([_rule(trigger=TRIGGER_OVERDUE_EXTENSION, offset_minutes=0)], "positive offset_minutes"),
        ([_rule(recipient_strategy=RECIPIENT_ROLES)], "requires at least one role"),
        ([_rule(recipient_strategy=RECIPIENT_USERS)], "requires at least one user"),
        ([_rule(roles=["client"])], "client accounts are never notified"),
        ([_rule(roles=["superuser"])], "unknown role"),
        ([_rule(), _rule()], "declared twice"),
    ],
)
def test_invalid_policies_are_rejected(rules: list[dict[str, object]], fragment: str) -> None:
    with pytest.raises(EscalationPolicyError) as exc_info:
        EscalationPolicyDefinition.from_payload({"rules": rules})
    assert any(fragment in problem for problem in exc_info.value.problems), (
        exc_info.value.problems
    )


def test_every_problem_is_reported_at_once() -> None:
    with pytest.raises(EscalationPolicyError) as exc_info:
        EscalationPolicyDefinition.from_payload(
            {
                "rules": [
                    _rule(trigger="nope", severity="nope", roles=["client"]),
                    _rule(recipient_strategy=RECIPIENT_USERS),
                ]
            }
        )
    assert len(exc_info.value.problems) >= 4
    assert exc_info.value.to_dict()["problem_count"] == len(exc_info.value.problems)


def test_role_and_user_strategies_accept_valid_members() -> None:
    policy = _policy(
        _rule(recipient_strategy=RECIPIENT_ROLES, roles=["pm", "reviewer"]),
        _rule(trigger=TRIGGER_OVERDUE, level=2, recipient_strategy=RECIPIENT_USERS,
              user_ids=["user-1", "user-2"]),
    )
    by_level = {rule.level: rule for rule in policy.rules}
    assert by_level[1].roles == ("pm", "reviewer")
    assert by_level[2].user_ids == ("user-1", "user-2")


def test_client_role_is_rejected_even_alongside_valid_roles() -> None:
    with pytest.raises(EscalationPolicyError) as exc_info:
        EscalationPolicyDefinition.from_payload(
            {"rules": [_rule(recipient_strategy=RECIPIENT_ROLES, roles=["pm", "client"])]}
        )
    assert any("client accounts" in problem for problem in exc_info.value.problems)


def test_non_object_payload_is_rejected() -> None:
    with pytest.raises(EscalationPolicyError):
        EscalationPolicyDefinition.from_payload([])  # type: ignore[arg-type]
    with pytest.raises(EscalationPolicyError):
        EscalationPolicyDefinition.from_payload({"rules": "not-a-list"})  # type: ignore[arg-type]
