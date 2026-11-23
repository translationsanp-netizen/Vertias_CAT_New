"""Phase 23 — recipient authorisation and delivery-state honesty, against a real database.

Two properties are pinned here, and both are the reason the phase exists:

1. **A recipient list is a declaration, not a grant.** Every recipient is re-resolved against live access at
   generation and at delivery. The tests drive the same functions the worker will use, so a regression in
   either moment fails here rather than in a customer's inbox.
2. **No channel is ever reported as delivered unless something was accepted.** ``_channel_state`` is a pure
   function from Phase 19 ledger counts to a state; the tests enumerate the combinations that would otherwise
   flatter the system (a queued email, a transport-less deployment, a suppressed preference).

SQLite, ``Base.metadata.create_all``, no HTTP: this is the module contract, not the route contract.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from app.config import Settings
from app.db.models import (
    Artifact,
    Base,
    DocumentModel,
    Organisation,
    Project,
    ProjectClientMembership,
    SourceFileVersion,
    User,
)
from app.reporting import recipients as rcpts
from app.reporting.recipients import (
    VERDICT_AUTHORIZED,
    VERDICT_CLIENT_INTERNAL,
    VERDICT_CROSS_TENANT,
    VERDICT_INACTIVE,
    VERDICT_INSUFFICIENT_ROLE,
    VERDICT_PROJECT_ACCESS,
    VERDICT_REVOKED,
    VERDICT_UNKNOWN_USER,
    RecipientVerdict,
    reauthorize_recipient,
    resolve_recipients,
    summarise,
)
from app.reporting.subscriptions import (
    RECIPIENT_MODE_EXPLICIT,
    RECIPIENT_MODE_ROLE,
    ROLE_TOKEN_ORG_ADMINS,
    ROLE_TOKEN_PROJECT_CLIENTS,
    ROLE_TOKEN_PROJECT_MANAGERS,
    RecipientPlan,
)
from app.security.auth import hash_password
from sqlalchemy.orm import Session

PASSWORD = "Phase23Recipients!2026"


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / 'recipients.db').as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / "store",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://cat.example.org",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url="https://cat.example.org",
    )


@pytest.fixture()
def world(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Two tenants, one project each, and one user per role in each. No HTTP, no seeded demo data."""
    engine = __import__("sqlalchemy").create_engine(
        _settings(tmp_path).database_url, future=True
    )
    Base.metadata.create_all(engine)
    session = Session(engine, expire_on_commit=False)
    try:
        org = Organisation(name="Phase 23 Tenant", slug=f"p23-{uuid.uuid4().hex[:8]}")
        other = Organisation(name="Phase 23 Other", slug=f"p23o-{uuid.uuid4().hex[:8]}")
        session.add_all([org, other])
        session.flush()

        users: dict[str, User] = {}
        for role in ("admin", "pm", "reviewer", "translator", "client"):
            users[role] = User(
                organisation_id=org.id,
                email=f"{role}@p23.local",
                display_name=f"{role.title()} Person",
                role=role,
                password_hash=hash_password(PASSWORD),
                is_active=True,
            )
        users["other_admin"] = User(
            organisation_id=other.id,
            email="other@p23.local",
            display_name="Other Tenant Admin",
            role="admin",
            password_hash=hash_password(PASSWORD),
            is_active=True,
        )
        users["inactive"] = User(
            organisation_id=org.id,
            email="inactive@p23.local",
            display_name="Inactive Person",
            role="pm",
            password_hash=hash_password(PASSWORD),
            is_active=False,
        )
        session.add_all(users.values())
        session.flush()

        project = Project(
            organisation_id=org.id,
            name="Recipient Project",
            source_locale="en-US",
            target_locale="fa-AF",
            created_by=users["pm"].id,
            project_manager_id=users["pm"].id,
        )
        other_project = Project(
            organisation_id=other.id,
            name="Other Tenant Project",
            source_locale="en-US",
            target_locale="fa-AF",
            created_by=users["other_admin"].id,
        )
        session.add_all([project, other_project])
        session.flush()

        session.add(
            ProjectClientMembership(
                project_id=project.id,
                user_id=users["client"].id,
                organisation_id=org.id,
            )
        )
        session.commit()

        yield {
            "session": session,
            "engine": engine,
            "org_id": org.id,
            "other_org_id": other.id,
            "project_id": project.id,
            "other_project_id": other_project.id,
            "users": {name: user.id for name, user in users.items()},
        }
    finally:
        session.close()
        engine.dispose()


def _resolve(world: dict[str, Any], *, kind: str, entries: list[str], mode: str = "explicit",
             project_id: str | None = None, extra: tuple[str, ...] = ()) -> list[RecipientVerdict]:
    return resolve_recipients(
        world["session"],
        organisation_id=world["org_id"],
        report_kind=kind,
        project_id=project_id,
        plan=RecipientPlan(mode=mode, entries=tuple(entries)),
        extra_user_ids=extra,
    )


# ── Verdicts ────────────────────────────────────────────────────────────────
def test_an_active_admin_in_the_tenant_is_authorised_for_an_executive_report(
    world: dict[str, Any],
) -> None:
    verdicts = _resolve(world, kind="executive", entries=[world["users"]["admin"]])
    assert [v.verdict for v in verdicts] == [VERDICT_AUTHORIZED]
    assert verdicts[0].authorized
    assert verdicts[0].email_eligible, "admin is in Phase 19's email-eligible role set"
    assert verdicts[0].display_name == "Admin Person"


def test_a_client_cannot_receive_an_internal_report(world: dict[str, Any]) -> None:
    verdicts = _resolve(
        world, kind="executive", entries=[world["users"]["client"]]
    )
    assert [v.verdict for v in verdicts] == [VERDICT_CLIENT_INTERNAL]
    assert not verdicts[0].authorized


def test_a_client_can_receive_a_client_delivery_report_for_its_own_project(
    world: dict[str, Any],
) -> None:
    verdicts = _resolve(
        world,
        kind="client_delivery",
        entries=[world["users"]["client"]],
        project_id=world["project_id"],
    )
    assert [v.verdict for v in verdicts] == [VERDICT_AUTHORIZED]
    # Clients are not email-eligible in Phase 19; the report is portal-delivered only.
    assert verdicts[0].email_eligible is False


def test_a_client_without_a_membership_on_the_project_is_refused_project_access(
    world: dict[str, Any],
) -> None:
    """A membership is per project: holding one elsewhere in the tenant grants nothing here."""
    session = world["session"]
    second = Project(
        organisation_id=world["org_id"],
        name="Second Project",
        source_locale="en-US",
        target_locale="fa-AF",
        created_by=world["users"]["pm"],
    )
    session.add(second)
    session.commit()
    verdicts = _resolve(
        world,
        kind="client_delivery",
        entries=[world["users"]["client"]],
        project_id=second.id,
    )
    assert [v.verdict for v in verdicts] == [VERDICT_PROJECT_ACCESS]


def test_a_reviewer_may_receive_a_project_report_but_not_an_executive_one(
    world: dict[str, Any],
) -> None:
    allowed = _resolve(
        world,
        kind="project",
        entries=[world["users"]["reviewer"]],
        project_id=world["project_id"],
    )
    assert [v.verdict for v in allowed] == [VERDICT_PROJECT_ACCESS], (
        "a reviewer with no assignment in this project may not receive its report"
    )
    refused = _resolve(world, kind="executive", entries=[world["users"]["reviewer"]])
    assert [v.verdict for v in refused] == [VERDICT_INSUFFICIENT_ROLE]


def test_a_reviewer_assigned_to_a_document_receives_the_project_report(
    world: dict[str, Any],
) -> None:
    """The positive half of the contributor rule: with a real assignment, access is granted.

    This also pins the join in ``_project_access``. The assignment predicate reads *both* ``projects`` and
    ``source_file_versions``, so a missing join is a cartesian product — a **wider** answer than the document
    endpoints would give. The negative test above cannot catch that; this one can.
    """
    session = world["session"]
    project_id = world["project_id"]
    project = session.get(Project, project_id)
    project.project_manager_id = world["users"]["pm"]
    artifact = Artifact(
        organisation_id=world["org_id"],
        project_id=project_id,
        kind="source",
        object_key=f"phase23/{uuid.uuid4().hex}.docx",
        original_filename="assigned.docx",
        sha256="1" * 64,
        size_bytes=16,
    )
    session.add(artifact)
    session.flush()
    sfv = SourceFileVersion(
        organisation_id=world["org_id"],
        project_id=project_id,
        source_artifact_id=artifact.id,
        logical_filename="assigned.docx",
        version_number=1,
        detected_format="docx",
        filter_id="docx",
        filter_version="1",
        segmentation_profile_version="1",
        source_locale="en-US",
        target_locale="fa-AF",
        assigned_reviewer_id=world["users"]["reviewer"],
    )
    session.add(sfv)
    session.flush()
    session.add(
        DocumentModel(
            source_file_version_id=sfv.id,
            format="docx",
            part_inventory_json=[],
            warnings_json=[],
            stats_json={},
        )
    )
    session.commit()

    verdicts = _resolve(
        world,
        kind="project",
        entries=[world["users"]["reviewer"]],
        project_id=project_id,
    )
    assert [v.verdict for v in verdicts] == [VERDICT_AUTHORIZED]

    # A translator with no assignment in the same project is still refused, so the grant is personal.
    translator = _resolve(
        world,
        kind="project",
        entries=[world["users"]["translator"]],
        project_id=project_id,
    )
    assert [v.verdict for v in translator] == [VERDICT_PROJECT_ACCESS]


def test_a_translator_is_not_offered_a_quality_report(world: dict[str, Any]) -> None:
    verdicts = _resolve(world, kind="quality", entries=[world["users"]["translator"]])
    assert [v.verdict for v in verdicts] == [VERDICT_INSUFFICIENT_ROLE]


def test_a_pm_may_receive_an_operational_report_but_a_reviewer_may_not(
    world: dict[str, Any],
) -> None:
    pm_verdicts = _resolve(world, kind="operational", entries=[world["users"]["pm"]])
    assert [v.verdict for v in pm_verdicts] == [VERDICT_AUTHORIZED]
    reviewer_verdicts = _resolve(world, kind="operational", entries=[world["users"]["reviewer"]])
    assert [v.verdict for v in reviewer_verdicts] == [VERDICT_INSUFFICIENT_ROLE]


def test_a_user_from_another_tenant_is_refused_and_the_verdict_leaks_nothing(
    world: dict[str, Any],
) -> None:
    verdicts = _resolve(world, kind="executive", entries=[world["users"]["other_admin"]])
    assert [v.verdict for v in verdicts] == [VERDICT_CROSS_TENANT]
    payload = verdicts[0].to_dict()
    assert payload["display_name"] == "" and payload["role"] == ""
    assert payload["authorized"] is False


def test_an_inactive_account_is_refused(world: dict[str, Any]) -> None:
    verdicts = _resolve(world, kind="executive", entries=[world["users"]["inactive"]])
    assert [v.verdict for v in verdicts] == [VERDICT_INACTIVE]


def test_an_unknown_user_id_is_refused_without_an_oracle(world: dict[str, Any]) -> None:
    unknown = str(uuid.uuid4())
    verdicts = _resolve(world, kind="executive", entries=[unknown])
    assert [v.verdict for v in verdicts] == [VERDICT_UNKNOWN_USER]
    assert verdicts[0].user_id == unknown


def test_a_revoked_membership_is_seen_at_delivery_time(world: dict[str, Any]) -> None:
    """Generation authorised the client; delivery must not, because the membership is gone."""
    client_id = world["users"]["client"]
    before = _resolve(
        world,
        kind="client_delivery",
        entries=[client_id],
        project_id=world["project_id"],
    )
    assert before[0].authorized

    session = world["session"]
    membership = session.query(ProjectClientMembership).filter_by(user_id=client_id).one()
    session.delete(membership)
    session.commit()

    after = reauthorize_recipient(
        session,
        organisation_id=world["org_id"],
        report_kind="client_delivery",
        project_id=world["project_id"],
        user_id=client_id,
    )
    assert after.verdict == VERDICT_PROJECT_ACCESS
    assert after.authorized is False


def test_the_delivery_time_check_refuses_a_deactivated_account(world: dict[str, Any]) -> None:
    """The same user id, the same report, a different answer — which is the point of checking twice."""
    session = world["session"]
    admin_id = world["users"]["admin"]
    assert reauthorize_recipient(
        session,
        organisation_id=world["org_id"],
        report_kind="executive",
        project_id=None,
        user_id=admin_id,
    ).authorized
    user = session.get(User, admin_id)
    user.is_active = False
    session.commit()
    assert (
        reauthorize_recipient(
            session,
            organisation_id=world["org_id"],
            report_kind="executive",
            project_id=None,
            user_id=admin_id,
        ).verdict
        == VERDICT_INACTIVE
    )


def test_the_delivery_time_check_refuses_a_user_moved_to_another_tenant(
    world: dict[str, Any],
) -> None:
    session = world["session"]
    pm_id = world["users"]["pm"]
    user = session.get(User, pm_id)
    user.organisation_id = world["other_org_id"]
    session.commit()
    verdict = reauthorize_recipient(
        session,
        organisation_id=world["org_id"],
        report_kind="operational",
        project_id=None,
        user_id=pm_id,
    )
    assert verdict.verdict == VERDICT_CROSS_TENANT


def test_the_delivery_time_check_refuses_a_deleted_user(world: dict[str, Any]) -> None:
    session = world["session"]
    ghost_id = str(uuid.uuid4())
    verdict = reauthorize_recipient(
        session,
        organisation_id=world["org_id"],
        report_kind="executive",
        project_id=None,
        user_id=ghost_id,
    )
    assert verdict.verdict == VERDICT_UNKNOWN_USER


# ── Role tokens ─────────────────────────────────────────────────────────────
def test_the_org_admin_token_resolves_to_the_tenants_admins_only(world: dict[str, Any]) -> None:
    verdicts = _resolve(
        world, kind="executive", entries=[ROLE_TOKEN_ORG_ADMINS], mode=RECIPIENT_MODE_ROLE
    )
    assert [v.user_id for v in verdicts] == [world["users"]["admin"]]
    assert all(v.authorized for v in verdicts)


def test_the_project_manager_token_is_scoped_to_the_project(world: dict[str, Any]) -> None:
    verdicts = _resolve(
        world,
        kind="operational",
        entries=[ROLE_TOKEN_PROJECT_MANAGERS],
        mode=RECIPIENT_MODE_ROLE,
    )
    assert world["users"]["pm"] in [v.user_id for v in verdicts]
    assert world["users"]["other_admin"] not in [v.user_id for v in verdicts]


def test_the_client_token_never_crosses_a_project_boundary(world: dict[str, Any]) -> None:
    verdicts = _resolve(
        world,
        kind="client_delivery",
        entries=[ROLE_TOKEN_PROJECT_CLIENTS],
        mode=RECIPIENT_MODE_ROLE,
        project_id=world["project_id"],
    )
    assert [v.user_id for v in verdicts] == [world["users"]["client"]]
    assert verdicts[0].authorized


def test_a_role_token_for_another_project_resolves_to_nobody(world: dict[str, Any]) -> None:
    verdicts = _resolve(
        world,
        kind="client_delivery",
        entries=[ROLE_TOKEN_PROJECT_CLIENTS],
        mode=RECIPIENT_MODE_ROLE,
        project_id=world["other_project_id"],
    )
    assert verdicts == [], "no membership in that project means no candidate, not a wildcard"


def test_a_role_plan_never_returns_the_same_person_twice(world: dict[str, Any]) -> None:
    verdicts = _resolve(
        world,
        kind="operational",
        entries=[ROLE_TOKEN_ORG_ADMINS, ROLE_TOKEN_PROJECT_MANAGERS, ROLE_TOKEN_ORG_ADMINS],
        mode=RECIPIENT_MODE_ROLE,
    )
    ids = [v.user_id for v in verdicts]
    assert len(ids) == len(set(ids))


def test_an_explicit_plan_preserves_the_authors_ordering_with_extras_last(
    world: dict[str, Any],
) -> None:
    users = world["users"]
    admin_id = users["admin"]
    verdicts = _resolve(
        world,
        kind="executive",
        entries=[users["pm"], admin_id],
        extra=(str(uuid.uuid4()),),
    )
    assert verdicts[0].user_id == users["pm"]
    assert verdicts[1].user_id == admin_id
    assert verdicts[2].verdict == VERDICT_UNKNOWN_USER


def test_extra_user_ids_do_not_duplicate_a_listed_recipient(world: dict[str, Any]) -> None:
    admin_id = world["users"]["admin"]
    verdicts = _resolve(world, kind="executive", entries=[admin_id], extra=(admin_id,))
    assert len(verdicts) == 1


# ── Summary ─────────────────────────────────────────────────────────────────
def test_the_summary_counts_verdicts_without_naming_the_refused(world: dict[str, Any]) -> None:
    users = world["users"]
    verdicts = _resolve(
        world,
        kind="executive",
        entries=[users["admin"], users["pm"], users["reviewer"], users["other_admin"]],
    )
    summary = summarise(verdicts)
    assert summary["requested"] == 4
    assert summary["authorized"] == 2
    assert summary["denied"] == 2
    assert summary["denied_by_verdict"] == {VERDICT_INSUFFICIENT_ROLE: 1, VERDICT_CROSS_TENANT: 1}
    named = {entry["user_id"] for entry in summary["recipients"]}
    assert named == {users["admin"], users["pm"]}
    # No address, and nothing about the refused recipients beyond the count.
    assert not any("@" in str(entry) for entry in summary["recipients"])
    assert all(set(entry) == {"user_id", "display_name", "email_eligible"} for entry in summary["recipients"])


def test_an_empty_audience_summarises_honestly() -> None:
    summary = summarise([])
    assert summary == {
        "requested": 0,
        "authorized": 0,
        "denied": 0,
        "verdict_counts": {},
        "denied_by_verdict": {},
        "recipients": [],
    }


def test_every_verdict_has_a_sentence_an_operator_can_read() -> None:
    for verdict in (
        VERDICT_AUTHORIZED,
        VERDICT_REVOKED,
        VERDICT_INSUFFICIENT_ROLE,
        VERDICT_CROSS_TENANT,
        VERDICT_INACTIVE,
        VERDICT_UNKNOWN_USER,
        VERDICT_PROJECT_ACCESS,
        VERDICT_CLIENT_INTERNAL,
    ):
        assert verdict in rcpts.VERDICT_LABELS
        assert rcpts.VERDICT_LABELS[verdict] != verdict


def test_a_verdict_dict_carries_no_address(world: dict[str, Any]) -> None:
    verdicts = _resolve(world, kind="executive", entries=[world["users"]["admin"]])
    payload = verdicts[0].to_dict()
    assert "@" not in str(payload)
    assert set(payload) == {
        "user_id",
        "display_name",
        "role",
        "verdict",
        "verdict_label",
        "authorized",
        "email_eligible",
    }


def test_project_scoped_kind_matches_the_subscription_rule() -> None:
    assert rcpts.project_scoped_kind("project") is True
    assert rcpts.project_scoped_kind("client_delivery") is True
    assert rcpts.project_scoped_kind("executive") is False
    assert rcpts.project_scoped_kind("quality") is False


# ── Delivery-state honesty (pure function) ──────────────────────────────────
def _channel_state(counts: dict[str, int]) -> str:
    from app.services.report_subscription_service import _channel_state

    return _channel_state(counts)


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ({}, "not_run"),
        ({"delivered": 0}, "not_run"),
        ({"delivered": 3}, "delivered"),
        ({"suppressed": 2}, "suppressed"),
        ({"deferred": 4}, "deferred"),
        ({"disabled": 1}, "deferred"),
        ({"pending": 2}, "pending"),
        ({"processing": 1}, "pending"),
        ({"retryable_failed": 1}, "pending"),
        ({"failed": 1}, "failed"),
        ({"unknown": 1}, "unknown"),
        # A mix resolves to the worst thing that happened, never to the best.
        ({"delivered": 2, "failed": 1}, "failed"),
        ({"delivered": 2, "unknown": 1}, "unknown"),
        ({"delivered": 2, "deferred": 1}, "deferred"),
        ({"delivered": 2, "pending": 1}, "partial"),
        ({"suppressed": 1, "delivered": 1}, "delivered"),
        ({"suppressed": 1, "failed": 1}, "failed"),
    ],
)
def test_a_channels_state_is_the_worst_thing_that_actually_happened(
    counts: dict[str, int], expected: str
) -> None:
    assert _channel_state(counts) == expected


def test_no_state_combination_reports_delivered_without_an_accepted_send() -> None:
    """The flattering-but-false combinations: queued, transport-less, and preference-suppressed."""
    for counts in (
        {"pending": 1},
        {"pending": 1, "retryable_failed": 2},
        {"deferred": 1},
        {"disabled": 1},
        {"suppressed": 1},
        {"unknown": 1},
        {"failed": 1},
        {},
    ):
        assert _channel_state(counts) != "delivered", counts


def test_the_severity_order_is_stated_and_total() -> None:
    from app.services.report_subscription_service import DELIVERY_STATE_LABELS, _STATE_SEVERITY

    assert _STATE_SEVERITY[0] == "failed"
    assert _STATE_SEVERITY[-1] == "delivered"
    for state in _STATE_SEVERITY:
        assert state in DELIVERY_STATE_LABELS


# ── A PM's project audience: ownership, not portfolio visibility ────────────
# ``ROLE_TOKEN_PROJECT_MANAGERS`` is an offered audience for ``project`` and ``client_delivery``. The rule
# that makes it safe is ownership (``projects.project_manager_id``), not ``is_org_manager`` — a PM may
# aggregate the tenant's portfolio but must not be *sent* another manager's project report.
def _unmanaged_project(world: dict[str, Any], *, manager_id: str | None) -> str:
    """A second project in the same tenant, managed by somebody else (or by nobody)."""
    session = world["session"]
    project = Project(
        organisation_id=world["org_id"],
        name=f"Another Manager's Project {uuid.uuid4().hex[:6]}",
        source_locale="en-US",
        target_locale="fa-AF",
        created_by=world["users"]["admin"],
        project_manager_id=manager_id,
    )
    session.add(project)
    session.commit()
    return project.id


@pytest.mark.parametrize("kind", ["project", "client_delivery"])
def test_a_pm_is_authorised_for_a_project_it_manages(world: dict[str, Any], kind: str) -> None:
    """The positive half: both supported project-shaped kinds, resolved by role token."""
    pm_id = world["users"]["pm"]
    verdicts = _resolve(
        world, kind=kind, entries=[ROLE_TOKEN_PROJECT_MANAGERS], mode="role",
        project_id=world["project_id"],
    )
    pm_verdicts = [verdict for verdict in verdicts if verdict.user_id == pm_id]
    assert len(pm_verdicts) == 1, [verdict.verdict for verdict in verdicts]
    assert pm_verdicts[0].verdict == VERDICT_AUTHORIZED
    assert pm_verdicts[0].authorized is True
    assert pm_verdicts[0].email_eligible is True


@pytest.mark.parametrize("kind", ["project", "client_delivery"])
def test_a_pm_is_refused_for_a_project_managed_by_someone_else(
    world: dict[str, Any], kind: str
) -> None:
    """The negative half: the same PM, the same kinds, a project that is not theirs.

    This is the assertion that fails against a rule written as ``is_org_manager``. A PM reading the
    tenant's portfolio is a Phase 22 read decision; *delivering* one project's figures to a PM who
    manages a different one is a Phase 23 audience decision, and the audience is narrower.
    """
    pm_id = world["users"]["pm"]
    other_project = _unmanaged_project(world, manager_id=world["users"]["admin"])
    verdict = reauthorize_recipient(
        world["session"],
        organisation_id=world["org_id"],
        report_kind=kind,
        project_id=other_project,
        user_id=pm_id,
    )
    assert verdict.verdict == VERDICT_PROJECT_ACCESS
    assert verdict.authorized is False


def test_a_pm_is_refused_for_a_project_with_no_manager(world: dict[str, Any]) -> None:
    """Unassigned is not "everybody's": an empty ``project_manager_id`` authorises nobody by ownership."""
    pm_id = world["users"]["pm"]
    orphan = _unmanaged_project(world, manager_id=None)
    verdict = reauthorize_recipient(
        world["session"],
        organisation_id=world["org_id"],
        report_kind="project",
        project_id=orphan,
        user_id=pm_id,
    )
    assert verdict.verdict == VERDICT_PROJECT_ACCESS


def test_a_pm_is_refused_for_another_tenants_project_even_if_it_names_them(
    world: dict[str, Any],
) -> None:
    """Ownership does not cross the tenant wall, even with a (storable) cross-tenant manager reference."""
    session = world["session"]
    pm_id = world["users"]["pm"]
    foreign = Project(
        organisation_id=world["other_org_id"],
        name="Foreign Project",
        source_locale="en-US",
        target_locale="fa-AF",
        created_by=world["users"]["other_admin"],
        project_manager_id=pm_id,  # storable: a plain FK, which is why the check is explicit
    )
    session.add(foreign)
    session.commit()
    verdict = reauthorize_recipient(
        session,
        organisation_id=world["other_org_id"],
        report_kind="project",
        project_id=foreign.id,
        user_id=pm_id,
    )
    assert verdict.verdict == VERDICT_CROSS_TENANT
    assert verdict.authorized is False


def test_a_pm_losing_the_project_at_delivery_time_refuses_the_send(world: dict[str, Any]) -> None:
    """The delivery-time half of the ownership rule.

    Generation says yes because the PM manages the project. Between generation and delivery the project is
    reassigned — the exact event the double check exists for — and the second resolution must say no. A
    cached verdict would still say yes, which is why this is asserted through ``reauthorize_recipient``.
    """
    session = world["session"]
    pm_id = world["users"]["pm"]
    project_id = world["project_id"]
    assert reauthorize_recipient(
        session,
        organisation_id=world["org_id"],
        report_kind="client_delivery",
        project_id=project_id,
        user_id=pm_id,
    ).authorized

    project = session.get(Project, project_id)
    project.project_manager_id = world["users"]["admin"]
    session.commit()

    after = reauthorize_recipient(
        session,
        organisation_id=world["org_id"],
        report_kind="client_delivery",
        project_id=project_id,
        user_id=pm_id,
    )
    assert after.verdict == VERDICT_PROJECT_ACCESS
    assert after.authorized is False


def test_a_newly_assigned_pm_gains_the_audience_at_delivery_time(world: dict[str, Any]) -> None:
    """Ownership is live in both directions: an assignment *grants* the send, it is not only a revocation."""
    session = world["session"]
    pm_id = world["users"]["pm"]
    project_id = _unmanaged_project(world, manager_id=world["users"]["admin"])
    assert not reauthorize_recipient(
        session,
        organisation_id=world["org_id"],
        report_kind="project",
        project_id=project_id,
        user_id=pm_id,
    ).authorized

    project = session.get(Project, project_id)
    project.project_manager_id = pm_id
    session.commit()

    assert reauthorize_recipient(
        session,
        organisation_id=world["org_id"],
        report_kind="project",
        project_id=project_id,
        user_id=pm_id,
    ).authorized


def test_an_admin_remains_authorised_for_any_project_in_the_tenant(world: dict[str, Any]) -> None:
    """The PM narrowing must not narrow admins: they are organisation-wide by design."""
    other_project = _unmanaged_project(world, manager_id=None)
    for kind in ("project", "client_delivery"):
        verdict = reauthorize_recipient(
            world["session"],
            organisation_id=world["org_id"],
            report_kind=kind,
            project_id=other_project,
            user_id=world["users"]["admin"],
        )
        assert verdict.verdict == VERDICT_AUTHORIZED, kind
