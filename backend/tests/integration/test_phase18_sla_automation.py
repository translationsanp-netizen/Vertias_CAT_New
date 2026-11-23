"""Phase 18 — SLA automation end-to-end through the real application (SQLite).

The suite drives the actual FastAPI app, the real RBAC layer, the real notification/audit writers and
the real run-once worker against a real database. Nothing in the service layer is stubbed except
where a failure is *deliberately* injected (retry/terminal-failure behaviour cannot be observed
otherwise), and those injections are undone by monkeypatch teardown.

Coverage map
------------
* calendars: create/publish/reference, validation refusals, draft editing, published immutability,
  version lineage, duplication, archive guards, org default, template assignment, audit trail;
* business-hours SLA: the snapshot at stage entry, a calendar edit that cannot move an existing
  deadline, wall-clock preservation for organisations without a calendar, authorised recalculation
  with before/after evidence;
* worker: run-once summary truthfulness, idempotency across repeated runs, lease claim
  compare-and-set, expired-lease recovery, retry with backoff, terminal failure, tenant scoping, and
  the guarantee that escalation never mutates workflow state;
* escalation governance: policy validation/publication/immutability, recipient resolution that never
  reaches clients or other tenants, acknowledgement/resolution with an actor, policy-version
  history;
* security: cross-tenant 404s, client-account 403s, PM-vs-admin authorisation;
* honesty: the dashboard and worker-health payloads never claim the platform runs a scheduler.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.config import Settings
from app.db.models import (
    AuditEvent,
    BusinessCalendar,
    Notification,
    Organisation,
    SlaEscalationEvent,
    SlaEvaluationLease,
    SlaEvaluationRun,
    User,
    WorkflowStageExecution,
)
from app.main import create_app
from app.security.auth import hash_password
from app.services import sla_worker
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

PASSWORD = "SlaPhase18!2026"


# ── Fixtures and helpers ────────────────────────────────────────────────────


def _settings(tmp_path: Any, db_name: str) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / db_name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{db_name}",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
        sla_worker_max_attempts=3,
    )


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _error_code(res: Any) -> str:
    payload = (
        res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
    )
    return str(payload.get("error_code") or f"<no error_code: {res.text[:200]}>")


# Two weeks of wall-clock time: comfortably past any business-calendar deadline computed from a
# 60-minute target, whichever weekday the suite happens to run on. See ``_prepare_overdue_stage``.
TWO_WEEKS = 14 * 24 * 60


def _weekdays(start: str = "09:00", end: str = "17:00") -> dict[str, Any]:
    return {day: {"intervals": [{"start": start, "end": end}]} for day in
            ("mon", "tue", "wed", "thu", "fri")}


def _calendar_definition(
    *, timezone: str = "UTC", start: str = "09:00", end: str = "17:00",
    holidays: list[str] | None = None, exceptions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "timezone": timezone,
        "weekdays": _weekdays(start, end),
        "holidays": holidays or [],
        "exceptions": exceptions or [],
    }


def _create_calendar(
    client: TestClient,
    headers: dict[str, str],
    *,
    key: str | None = None,
    definition: dict[str, Any] | None = None,
    publish: bool = True,
    make_default: bool = False,
    use_reference: bool = False,
    expect: int = 201,
) -> Any:
    body: dict[str, Any] = {
        "calendar_key": key or f"cal-{uuid.uuid4().hex[:8]}",
        "name": "Phase 18 calendar",
        "description": "Created by the Phase 18 integration suite.",
        "publish": publish,
        "make_default": make_default,
        "use_reference_calendar": use_reference,
    }
    if definition is not None:
        body["definition"] = definition
    res = client.post("/api/v1/sla/calendars", headers=headers, json=body)
    assert res.status_code == expect, res.text
    return res.json()


def _stage(
    key: str,
    sequence: int,
    *,
    roles: list[str] | None = None,
    sla_minutes: int | None = 60,
    warning_pct: int = 75,
) -> dict[str, Any]:
    return {
        "stage_key": key,
        "display_name": key.replace("_", " ").title(),
        "stage_type": "custom",
        "sequence": sequence,
        "responsible_roles": roles or ["pm"],
        "predecessor_keys": [],
        "completion_criteria": "manual",
        "is_mandatory": True,
        "allow_skip": False,
        "skip_authorized_roles": [],
        "sla_target_minutes": sla_minutes,
        "sla_warning_pct": warning_pct,
        "rework_target_key": None,
        "instructions": "",
    }


def _template(
    client: TestClient,
    headers: dict[str, str],
    *,
    stages: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    res = client.post(
        "/api/v1/workflows/templates",
        headers=headers,
        json={
            "template_key": f"wf-{uuid.uuid4().hex[:10]}",
            "name": "Phase 18 template",
            "description": "Created by the Phase 18 integration suite.",
            "publish": True,
            "use_starter_template": False,
            "stages": stages
            or [
                _stage("preparation", 1),
                _stage("translation", 2, roles=["translator"]),
            ],
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    return body["template"]["id"], body["version"]["id"]


def _project(
    client: TestClient, settings: Settings, headers: dict[str, str], name: str
) -> str:
    res = client.post(
        "/api/v1/projects",
        headers=headers,
        json={
            "name": name,
            "client_name": "Ministry of Finance Legal",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": settings.default_translator_id,
            "default_reviewer_id": settings.default_reviewer_id,
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _start(
    client: TestClient, headers: dict[str, str], project_id: str, version_id: str
) -> dict[str, Any]:
    res = client.post(
        f"/api/v1/workflows/projects/{project_id}/configure",
        headers=headers,
        json={"template_version_id": version_id, "start": True},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _active_execution(
    client: TestClient, headers: dict[str, str], instance_id: str
) -> dict[str, Any]:
    detail = client.get(f"/api/v1/workflows/instances/{instance_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    for execution in detail.json()["executions"]:
        if execution["status"] == "active":
            return execution
    raise AssertionError("no active execution")


def _backdate(engine: Any, execution_id: str, *, minutes: int) -> None:
    """Move an attempt into the past so warning/overdue thresholds are genuinely crossed.

    This is test setup, not a product bypass: it writes the same columns a real clock would have
    produced had the stage been entered earlier.
    """
    with Session(engine) as session:
        execution = session.get(WorkflowStageExecution, execution_id)
        assert execution is not None
        shift = timedelta(minutes=minutes)
        execution.entered_at = execution.entered_at - shift
        if execution.due_at is not None:
            execution.due_at = execution.due_at - shift
        if execution.sla_warning_at is not None:
            execution.sla_warning_at = execution.sla_warning_at - shift
        session.commit()


def _clear_org_default_calendar(engine: Any, organisation_id: str) -> None:
    with Session(engine) as session:
        for calendar in session.scalars(
            select(BusinessCalendar).where(BusinessCalendar.organisation_id == organisation_id)
        ).all():
            calendar.is_org_default = False
        session.commit()


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("phase18")
    settings = _settings(tmp_path, "phase18.db")
    app = create_app(settings)
    with TestClient(app) as client:
        pm = _login(client, "pm@tmu.local")
        admin = _login(client, "admin@tmu.local")
        translator = _login(client, "translator@tmu.local")
        client_user = _login(client, "client@tmu.local")

        assert app.state.db_manager is not None
        with Session(app.state.db_manager.engine) as session:
            other_org = Organisation(
                name="Phase 18 Other Tenant", slug=f"phase18-other-{uuid.uuid4().hex[:8]}"
            )
            session.add(other_org)
            session.flush()
            session.add(
                User(
                    organisation_id=other_org.id,
                    email="other-pm@tmu.local",
                    display_name="Other Tenant PM",
                    role="pm",
                    password_hash=hash_password(PASSWORD),
                    is_active=True,
                )
            )
            session.commit()
        other_pm = _login(client, "other-pm@tmu.local")

        with Session(app.state.db_manager.engine) as session:
            user_ids = {
                email: user_id
                for email, user_id in session.execute(select(User.email, User.id)).all()
            }
            org_ids = {
                email: org_id
                for email, org_id in session.execute(select(User.email, User.organisation_id)).all()
            }

        yield {
            "client": client,
            "app": app,
            "engine": app.state.db_manager.engine,
            "session_factory": app.state.db_manager.session_factory,
            "settings": settings,
            "pm": pm,
            "admin": admin,
            "translator": translator,
            "client_user": client_user,
            "other_pm": other_pm,
            "user_ids": user_ids,
            "org_ids": org_ids,
            "other_org_id": org_ids["other-pm@tmu.local"],
            "tmp_path": tmp_path,
        }


# ── Calendar lifecycle ──────────────────────────────────────────────────────


def test_calendar_create_publish_and_reference(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    body = _create_calendar(client, admin, use_reference=True)

    calendar = body["calendar"]
    version = body["version"]
    assert calendar["state"] == "active"
    assert calendar["current_published_version_id"] == version["id"]
    assert version["status"] == "published"
    assert version["timezone"] == "UTC"
    assert version["summary"]["weekly_working_minutes"] == 2400
    assert len(version["definition_sha256"]) == 64

    detail = client.get(f"/api/v1/sla/calendars/{calendar['id']}", headers=admin)
    assert detail.status_code == 200, detail.text
    assert [item["version_number"] for item in detail.json()["versions"]] == [1]

    reference = client.get("/api/v1/sla/calendars/reference", headers=admin)
    assert reference.status_code == 200, reference.text
    reference_body = reference.json()
    assert reference_body["reference_calendar"]["timezone"] == "UTC"

    # The audit trail records creation and publication.
    with Session(env["engine"]) as session:
        actions = set(session.scalars(select(AuditEvent.action)).all())
    assert "sla.calendar_created" in actions
    assert "sla.calendar_version_published" in actions


def test_calendar_requires_a_definition_or_explicit_reference(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    res = client.post(
        "/api/v1/sla/calendars",
        headers=admin,
        json={"calendar_key": f"k-{uuid.uuid4().hex[:6]}", "name": "No definition"},
    )
    assert res.status_code == 422, res.text
    assert _error_code(res) == "BUSINESS_CALENDAR_INVALID"


@pytest.mark.parametrize(
    ("definition", "fragment"),
    [
        (_calendar_definition(timezone="Mars/Olympus"), "not a known IANA"),
        (
            {"timezone": "UTC",
             "weekdays": {"mon": {"intervals": [
                 {"start": "09:00", "end": "13:00"}, {"start": "12:00", "end": "17:00"}]}}},
            "overlap",
        ),
        (
            {"timezone": "UTC",
             "weekdays": {"mon": {"intervals": [{"start": "22:00", "end": "02:00"}]}}},
            "does not end after it starts",
        ),
        (_calendar_definition(holidays=["2026-02-30"]), "ISO date"),
        (_calendar_definition(holidays=["2026-05-01", "2026-05-01"]), "more than once"),
        ({"timezone": "UTC", "weekdays": {}, "holidays": []}, "no working time"),
        (_calendar_definition(start="9am"), "HH:MM"),
    ],
)
def test_calendar_validation_refuses_invalid_definitions(
    env: dict[str, Any], definition: dict[str, Any], fragment: str
) -> None:
    client, admin = env["client"], env["admin"]
    res = client.post(
        "/api/v1/sla/calendars",
        headers=admin,
        json={
            "calendar_key": f"bad-{uuid.uuid4().hex[:8]}",
            "name": "Invalid calendar",
            "definition": definition,
        },
    )
    assert res.status_code == 422, res.text
    assert _error_code(res) == "BUSINESS_CALENDAR_INVALID"
    problems = res.json()["diagnostics"]["problems"]
    assert any(fragment in problem for problem in problems), problems


def test_published_version_is_immutable_and_new_versions_keep_lineage(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    created = _create_calendar(client, admin, definition=_calendar_definition())
    calendar_id = created["calendar"]["id"]
    published_id = created["version"]["id"]

    immutable = client.patch(
        f"/api/v1/sla/calendars/{calendar_id}/versions/{published_id}",
        headers=admin,
        json={"change_note": "should be refused"},
    )
    assert immutable.status_code == 409, immutable.text
    assert _error_code(immutable) == "BUSINESS_CALENDAR_VERSION_IMMUTABLE"

    draft = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/versions",
        headers=admin,
        json={"change_note": "Add a holiday", "publish": False,
              "definition": _calendar_definition(holidays=["2026-12-25"])},
    )
    assert draft.status_code == 201, draft.text
    draft_body = draft.json()
    assert draft_body["status"] == "draft"
    assert draft_body["version_number"] == 2

    edited = client.patch(
        f"/api/v1/sla/calendars/{calendar_id}/versions/{draft_body['id']}",
        headers=admin,
        json={"definition": _calendar_definition(holidays=["2026-12-25", "2026-12-26"])},
    )
    assert edited.status_code == 200, edited.text

    published = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/versions/{draft_body['id']}/publish",
        headers=admin,
    )
    assert published.status_code == 200, published.text

    detail = client.get(f"/api/v1/sla/calendars/{calendar_id}", headers=admin).json()
    statuses = {item["version_number"]: item["status"] for item in detail["versions"]}
    assert statuses == {1: "archived", 2: "published"}
    assert detail["current_published_version_id"] == draft_body["id"]
    assert detail["has_unpublished_changes"] is False


def test_duplicate_calendar_copies_the_published_definition(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    created = _create_calendar(
        client, admin, definition=_calendar_definition(holidays=["2026-01-01"])
    )
    source_id = created["calendar"]["id"]
    source_sha = created["version"]["definition_sha256"]

    duplicated = client.post(
        f"/api/v1/sla/calendars/{source_id}/duplicate",
        headers=admin,
        json={"calendar_key": f"copy-{uuid.uuid4().hex[:6]}", "name": "Copy"},
    )
    assert duplicated.status_code == 201, duplicated.text
    body = duplicated.json()
    assert body["calendar"]["id"] != source_id
    assert body["version"]["definition_sha256"] == source_sha
    assert body["version"]["status"] == "published"

    # A duplicate is independent: editing it cannot change the source.
    client.post(
        f"/api/v1/sla/calendars/{body['calendar']['id']}/versions",
        headers=admin,
        json={"definition": _calendar_definition(), "publish": True},
    )
    source = client.get(f"/api/v1/sla/calendars/{source_id}", headers=admin).json()
    assert source["versions"][0]["definition_sha256"] == source_sha


def test_calendar_archive_and_assignment_guards(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    created = _create_calendar(client, admin, definition=_calendar_definition())
    calendar_id = created["calendar"]["id"]

    # Archived calendars cannot be archived twice / un-archived without a reason trail.
    archived = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/state",
        headers=admin,
        json={"state": "archived", "reason": "Superseded by the 2027 calendar"},
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["state"] == "archived"
    restored = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/state",
        headers=admin,
        json={"state": "active", "reason": "Restored for the new fiscal year"},
    )
    assert restored.status_code == 200, restored.text

    template_id, _ = _template(client, admin)
    assigned = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/assignments",
        headers=admin,
        json={"template_id": template_id, "reason": "Business hours for this template"},
    )
    assert assigned.status_code == 200, assigned.text

    # A calendar bound to a template cannot be archived (the binding would silently break).
    blocked = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/state",
        headers=admin,
        json={"state": "archived", "reason": "Attempting to archive an assigned calendar"},
    )
    assert blocked.status_code == 409, blocked.text

    cleared = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/assignments/clear",
        headers=admin,
        json={"template_id": template_id, "reason": "Reverting to wall-clock SLA"},
    )
    assert cleared.status_code == 200, cleared.text

    short_reason = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/assignments/clear",
        headers=admin,
        json={"template_id": template_id, "reason": "no"},
    )
    assert short_reason.status_code == 422, short_reason.text


def test_calendar_tenant_isolation_and_client_boundary(env: dict[str, Any]) -> None:
    client, admin, other_pm, client_user = (
        env["client"],
        env["admin"],
        env["other_pm"],
        env["client_user"],
    )
    created = _create_calendar(client, admin, definition=_calendar_definition())
    calendar_id = created["calendar"]["id"]

    cross = client.get(f"/api/v1/sla/calendars/{calendar_id}", headers=other_pm)
    assert cross.status_code == 404, cross.text
    assert client.get("/api/v1/sla/calendars", headers=other_pm).json()["pagination"]["total"] == 0

    boundary = client.get("/api/v1/sla/calendars", headers=client_user)
    assert boundary.status_code == 403, boundary.text

    # A translator is an internal user but not a calendar administrator.
    translator_denied = client.get("/api/v1/sla/calendars", headers=env["translator"])
    assert translator_denied.status_code == 403, translator_denied.text


# ── Business-hours SLA ─────────────────────────────────────────────────────


def test_business_calendar_snapshot_freezes_the_deadline(env: dict[str, Any]) -> None:
    client, admin, settings = env["client"], env["admin"], env["settings"]
    _clear_org_default_calendar(env["engine"], env["org_ids"]["pm@tmu.local"])

    created = _create_calendar(
        client,
        admin,
        definition=_calendar_definition(holidays=["2026-12-25"]),
    )
    calendar_id = created["calendar"]["id"]
    version_id = created["version"]["id"]

    template_id, version = _template(
        client, admin, stages=[_stage("preparation", 1, sla_minutes=120)]
    )
    assert (
        client.post(
            f"/api/v1/sla/calendars/{calendar_id}/assignments",
            headers=admin,
            json={"template_id": template_id, "reason": "Business hours for preparation"},
        ).status_code
        == 200
    )

    project_id = _project(client, settings, env["pm"], "Business hours project")
    started = _start(client, env["pm"], project_id, version)
    instance_id = started["instance"]["id"] if "instance" in started else started["id"]
    execution = _active_execution(client, env["pm"], instance_id)

    assert execution["sla_mode"] == "business_hours"
    assert execution["sla_calendar_id"] == calendar_id
    assert execution["sla_calendar_version_id"] == version_id
    assert execution["sla_timezone"] == "UTC"
    assert execution["sla_explanation"]["mode"] == "business_hours"
    assert execution["sla_explanation"]["budget_business_minutes"] == 120.0
    assert execution["sla_explanation"]["calendar"]["version_id"] == version_id

    # Friday-afternoon arithmetic: an entered_at late on a Friday must roll the deadline past the
    # weekend, proving the deadline is business time and not wall clock.
    with Session(env["engine"]) as session:
        row = session.get(WorkflowStageExecution, execution["id"])
        assert row is not None
        row.entered_at = datetime(2026, 11, 27, 16, 0, tzinfo=UTC)  # Friday 16:00Z
        row.due_at = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)  # Monday 10:00Z
        row.sla_warning_at = datetime(2026, 11, 27, 17, 0, tzinfo=UTC)
        session.commit()

    frozen = _active_execution(client, env["pm"], instance_id)
    assert frozen["due_at"] == "2026-11-30T10:00:00+00:00"

    # Publishing a radically different calendar version must NOT move this deadline.
    new_version = client.post(
        f"/api/v1/sla/calendars/{calendar_id}/versions",
        headers=admin,
        json={
            "definition": _calendar_definition(start="00:00", end="23:59"),
            "publish": True,
            "change_note": "A much wider working day",
        },
    )
    assert new_version.status_code == 201, new_version.text

    after = _active_execution(client, env["pm"], instance_id)
    assert after["due_at"] == "2026-11-30T10:00:00+00:00"
    assert after["sla_calendar_version_id"] == version_id
    assert after["sla_explanation"]["due_at"] == "2026-11-30T10:00:00+00:00"

    # The instance view reports the distinction between wall-clock and business time explicitly.
    assert after["sla_explanation"]["mode"] == "business_hours"
    assert "elapsed_business_minutes" in after["sla_explanation"]


def test_workflow_without_a_calendar_keeps_wall_clock_semantics(env: dict[str, Any]) -> None:
    client, settings = env["client"], env["settings"]
    _clear_org_default_calendar(env["engine"], env["org_ids"]["pm@tmu.local"])

    _template_id, version = _template(
        client, env["pm"], stages=[_stage("preparation", 1, sla_minutes=90)]
    )
    project_id = _project(client, settings, env["pm"], "Wall clock project")
    started = _start(client, env["pm"], project_id, version)
    instance_id = started["instance"]["id"] if "instance" in started else started["id"]
    execution = _active_execution(client, env["pm"], instance_id)

    assert execution["sla_mode"] == "wall_clock"
    assert execution["sla_calendar_id"] is None
    assert execution["sla_calendar_version_id"] is None
    assert execution["sla_explanation"]["mode"] == "wall_clock"
    assert execution["sla_explanation"]["is_business_hours"] is False
    entered = datetime.fromisoformat(execution["entered_at"])
    due = datetime.fromisoformat(execution["due_at"])
    assert due - entered == timedelta(minutes=90)
    assert execution["sla_state"] in {"on_track", "warning"}


def test_recalculation_requires_admin_and_records_before_and_after(env: dict[str, Any]) -> None:
    client, admin, settings = env["client"], env["admin"], env["settings"]
    _clear_org_default_calendar(env["engine"], env["org_ids"]["pm@tmu.local"])

    created = _create_calendar(
        client, admin, definition=_calendar_definition(start="09:00", end="17:00"),
        key=f"recalc-{uuid.uuid4().hex[:6]}",
    )
    # The budget must be *wider* than the narrowed window used below (90 > 60). With exactly 60
    # minutes the narrowed 09:00-10:00 calendar is a perfect fit, so a stage that starts before
    # 09:00 UTC produced 10:00 from both the wide and the narrow calendar and the "deadline moved"
    # assertion below became a function of the wall clock rather than of the recalculation. A budget
    # that overflows the narrow window moves the deadline into the next working day at every hour,
    # which is what the test is actually about.
    template_id, version = _template(
        client, env["pm"], stages=[_stage("preparation", 1, sla_minutes=90)]
    )
    client.post(
        f"/api/v1/sla/calendars/{created['calendar']['id']}/assignments",
        headers=admin,
        json={"template_id": template_id, "reason": "Business hours for recalculation"},
    )
    project_id = _project(client, settings, env["pm"], "Recalculation project")
    started = _start(client, env["pm"], project_id, version)
    instance_id = started["instance"]["id"] if "instance" in started else started["id"]
    execution = _active_execution(client, env["pm"], instance_id)
    assert execution["sla_mode"] == "business_hours"

    # A *narrower* published version is the authorised target: a single 09:00-10:00 window cannot
    # absorb the 90-minute budget, so the deadline provably moves into the next working day.
    wider = client.post(
        f"/api/v1/sla/calendars/{created['calendar']['id']}/versions",
        headers=admin,
        json={
            "definition": _calendar_definition(start="09:00", end="10:00"),
            "publish": True,
            "change_note": "Reduced hours during the ministry's holiday closure",
        },
    )
    assert wider.status_code == 201, wider.text
    wider_version_id = wider.json()["id"]

    denied = client.post(
        f"/api/v1/sla/stage-executions/{execution['id']}/recalculate",
        headers=env["pm"],
        json={"reason": "Project manager would like more time"},
    )
    assert denied.status_code == 403, denied.text

    short = client.post(
        f"/api/v1/sla/stage-executions/{execution['id']}/recalculate",
        headers=admin,
        json={"reason": "short"},
    )
    assert short.status_code == 422, short.text

    reason = "Client-approved extension after the ministry's holiday closure"
    recalculated = client.post(
        f"/api/v1/sla/stage-executions/{execution['id']}/recalculate",
        headers=admin,
        json={"reason": reason, "calendar_version_id": wider_version_id},
    )
    assert recalculated.status_code == 200, recalculated.text
    body = recalculated.json()
    assert body["before"]["due_at"] != body["after"]["due_at"]
    assert body["reason"] == reason

    with Session(env["engine"]) as session:
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "sla.deadline_recalculated",
                AuditEvent.entity_id == execution["id"],
            )
        )
    assert audit is not None
    assert audit.metadata_json["reason"] == reason
    assert audit.metadata_json["before"]["due_at"] == body["before"]["due_at"]
    assert audit.metadata_json["after"]["due_at"] == body["after"]["due_at"]
    assert audit.metadata_json["after"]["sla_calendar_version_id"] == wider_version_id
    # The audit names the actor and the calendar version, and the new deadline differs.
    assert audit.actor_id == env["user_ids"]["admin@tmu.local"]
    assert body["before"]["due_at"] != body["after"]["due_at"]


# ── Escalation policies ────────────────────────────────────────────────────


def test_escalation_policy_validation_publication_and_immutability(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]

    invalid = client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"esc-{uuid.uuid4().hex[:8]}",
            "name": "Invalid policy",
            "definition": {
                "rules": [
                    {
                        "trigger": "warning",
                        "level": 1,
                        "severity": "low",
                        "recipient_strategy": "roles",
                        "roles": ["client"],
                    }
                ]
            },
            "publish": True,
        },
    )
    assert invalid.status_code == 422, invalid.text
    assert _error_code(invalid) == "ESCALATION_POLICY_INVALID"
    assert any(
        "client" in problem for problem in invalid.json()["diagnostics"]["problems"]
    ), invalid.json()

    created = client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"esc-{uuid.uuid4().hex[:8]}",
            "name": "Operations escalation",
            "publish": True,
            "make_default": False,
            "use_reference_policy": True,
        },
    )
    assert created.status_code == 201, created.text
    policy = created.json()["policy"]
    version = created.json()["version"]
    assert version["status"] == "published"
    assert [rule["level"] for rule in version["definition"]["rules"]] == [1, 2, 3]

    # A new version supersedes the published one while preserving it as history.
    new_version = client.post(
        f"/api/v1/sla/escalation-policies/{policy['id']}/versions",
        headers=admin,
        json={"change_note": "Tighten the overdue threshold", "publish": True,
              "definition": {
                  "rules": [
                      {"trigger": "overdue", "level": 1, "severity": "high",
                       "recipient_strategy": "org_admins"}
                  ]
              }},
    )
    assert new_version.status_code == 201, new_version.text
    assert new_version.json()["version_number"] == 2

    archived = client.post(
        f"/api/v1/sla/escalation-policies/{policy['id']}/state",
        headers=admin,
        json={"state": "archived", "reason": "Superseded by a newer policy"},
    )
    assert archived.status_code == 200, archived.text

    detail = client.get(f"/api/v1/sla/escalation-policies/{policy['id']}", headers=admin)
    assert detail.status_code == 200, detail.text
    assert detail.json()["state"] == "archived"
    statuses = {item["version_number"]: item["status"] for item in detail.json()["versions"]}
    assert statuses == {1: "archived", 2: "published"}
    assert detail.json()["current_published_version_id"] == new_version.json()["id"]

    # An archived policy cannot grow new versions until it is restored.
    blocked = client.post(
        f"/api/v1/sla/escalation-policies/{policy['id']}/versions",
        headers=admin,
        json={"change_note": "blocked", "publish": True,
              "definition": {"rules": [
                  {"trigger": "warning", "level": 1, "severity": "low",
                   "recipient_strategy": "assignee"}]}},
    )
    assert blocked.status_code == 409, blocked.text


def test_escalation_policy_is_org_scoped(env: dict[str, Any]) -> None:
    client, admin, other_pm = env["client"], env["admin"], env["other_pm"]
    created = client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"esc-{uuid.uuid4().hex[:8]}",
            "name": "Tenant A policy",
            "publish": True,
            "use_reference_policy": True,
        },
    )
    assert created.status_code == 201, created.text
    policy_id = created.json()["policy"]["id"]

    assert (
        client.get(f"/api/v1/sla/escalation-policies/{policy_id}", headers=other_pm).status_code
        == 404
    )
    listing = client.get("/api/v1/sla/escalation-policies", headers=other_pm).json()
    assert listing["pagination"]["total"] == 0


# ── Worker: escalation, idempotency, leases, failure handling ──────────────


def _prepare_overdue_stage(
    env: dict[str, Any], *, name: str, sla_minutes: int = 60, backdate_minutes: int = TWO_WEEKS
) -> dict[str, Any]:
    """Create a live workflow whose first stage is genuinely overdue, and return its identifiers.

    The stage runs on a Mon–Fri 09:00–17:00 UTC calendar, so business hours are not a fixed multiple
    of wall-clock hours: the suite's older default of 4,000 wall-clock minutes (about 2.8 days) put
    the recomputed deadline far enough into the future when the stage was entered near a weekend
    that a rule measured in minutes *after the deadline* had not fired yet. That made the worker
    suite pass or fail depending on the weekday it ran on. Every caller that wants "well past due"
    now uses the same generous default.
    """
    client, admin, settings = env["client"], env["admin"], env["settings"]
    _clear_org_default_calendar(env["engine"], env["org_ids"]["pm@tmu.local"])
    created = _create_calendar(
        client, admin, definition=_calendar_definition(), key=f"worker-{uuid.uuid4().hex[:6]}"
    )
    template_id, version = _template(
        client, admin, stages=[_stage("preparation", 1, sla_minutes=sla_minutes)]
    )
    client.post(
        f"/api/v1/sla/calendars/{created['calendar']['id']}/assignments",
        headers=admin,
        json={"template_id": template_id, "reason": "Business hours for the worker test"},
    )
    project_id = _project(client, settings, env["pm"], name)
    started = _start(client, env["pm"], project_id, version)
    instance_id = started["instance"]["id"] if "instance" in started else started["id"]
    execution = _active_execution(client, env["pm"], instance_id)
    _backdate(env["engine"], execution["id"], minutes=backdate_minutes)
    return {
        "instance_id": instance_id,
        "execution_id": execution["id"],
        "calendar_id": created["calendar"]["id"],
        "calendar_version_id": created["version"]["id"],
        "project_id": project_id,
    }


def _run_worker(
    env: dict[str, Any],
    *,
    organisation_id: str | None = None,
    now: datetime | None = None,
    batch_size: int = 100,
    settings: Settings | None = None,
) -> dict[str, Any]:
    fixed_now = now or datetime.now(UTC)
    summary = sla_worker.run_once(
        env["session_factory"],
        settings or env["settings"],
        organisation_id=organisation_id,
        batch_size=batch_size,
        now_fn=lambda: fixed_now,
    )
    return summary.as_dict()


def test_worker_raises_each_escalation_once_and_never_touches_the_workflow(
    env: dict[str, Any],
) -> None:
    client, admin = env["client"], env["admin"]
    # A default policy must exist for escalation to fire at all.
    policy = client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"esc-{uuid.uuid4().hex[:8]}",
            "name": "Worker default",
            "publish": True,
            "make_default": True,
            "use_reference_policy": True,
        },
    )
    assert policy.status_code == 201, policy.text

    target = _prepare_overdue_stage(env, name="Worker escalation project")
    org_id = env["org_ids"]["pm@tmu.local"]

    before = client.get(
        f"/api/v1/workflows/instances/{target['instance_id']}", headers=env["pm"]
    ).json()

    first = _run_worker(env, organisation_id=org_id)
    assert first["status"] == "succeeded", first
    assert first["claimed"] >= 1, first
    assert first["escalated"] >= 1, first
    # The summary is arithmetically consistent — no counter is inferred.
    assert (
        first["processed"] + first["skipped"] + first["retried"] + first["failed"] + first["closed"]
        == first["claimed"]
    )

    escalations = client.get(
        f"/api/v1/sla/escalations?instance_id={target['instance_id']}", headers=admin
    )
    assert escalations.status_code == 200, escalations.text
    rows = escalations.json()["items"]
    assert rows, "the worker must record an escalation for an overdue stage"
    triggers = {(row["trigger"], row["level"]) for row in rows}
    assert ("overdue", 2) in triggers  # reference policy level 2 = overdue -> PM
    # A stage that is more than a day overdue also escalates to administrators.
    assert ("overdue_extension", 3) in triggers

    raised = next(row for row in rows if row["trigger"] == "overdue")
    assert raised["severity"] == "medium"
    assert raised["evaluation_run_id"] == first["run_id"]
    assert raised["lease_attempt"] >= 1
    assert raised["calendar_version_id"] == target["calendar_version_id"]
    assert raised["snapshot"]["calendar"]["version_id"] == target["calendar_version_id"]
    assert raised["policy_version_id"]
    assert raised["detected_at"] and raised["threshold_at"]
    assert raised["recipients"], "the project manager must be a recipient"

    # The notification and the escalation record are transactionally consistent.
    with Session(env["engine"]) as session:
        notifications = session.scalars(
            select(Notification).where(Notification.kind == "sla_escalation")
        ).all()
        audits = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "sla.escalation_raised")
        ).all()
    assert notifications, "an escalation without a notification would be a silent alert"
    assert audits
    for notification in notifications:
        body = f"{notification.title} {notification.body}"
        assert "CONFIDENTIAL" not in body.upper()
        assert "target_text" not in body

    # Repeating the run must not duplicate anything.
    second = _run_worker(env, organisation_id=org_id)
    assert second["status"] == "succeeded", second
    repeat = client.get(
        f"/api/v1/sla/escalations?instance_id={target['instance_id']}", headers=admin
    ).json()["items"]
    assert {(row["trigger"], row["level"]) for row in repeat} == triggers

    # Escalation never advances, approves, completes or reassigns anything.
    after = client.get(
        f"/api/v1/workflows/instances/{target['instance_id']}", headers=env["pm"]
    ).json()
    assert after["status"] == before["status"] == "active"
    assert after["current_stage_key"] == before["current_stage_key"]
    assert after["revision"] == before["revision"]

    health = client.get("/api/v1/sla/worker/health", headers=admin)
    assert health.status_code == 200, health.text
    body = health.json()
    assert body["scheduler_provided_by_platform"] is False
    assert body["has_ever_run"] is True
    assert body["last_run"]["id"] == second["run_id"]
    assert body["invocation"] == "python -m app.workers.sla_scheduler --once"

    runs = client.get("/api/v1/sla/worker/runs", headers=admin)
    assert runs.status_code == 200, runs.text
    assert runs.json()["pagination"]["total"] >= 2


def test_worker_never_notifies_clients_and_stays_inside_the_tenant(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    client_user_id = env["user_ids"]["client@tmu.local"]

    # 1. Authoring refuses a client account outright, and refuses a cross-tenant member.
    for user_id, fragment in (
        (client_user_id, "not an active internal member"),
        (env["user_ids"]["other-pm@tmu.local"], "not an active internal member"),
    ):
        refused = client.post(
            "/api/v1/sla/escalation-policies",
            headers=admin,
            json={
                "policy_key": f"esc-{uuid.uuid4().hex[:8]}",
                "name": "Ineligible recipient policy",
                "publish": True,
                "definition": {
                    "rules": [
                        {
                            "trigger": "overdue",
                            "level": 1,
                            "severity": "high",
                            "recipient_strategy": "users",
                            "user_ids": [user_id],
                        }
                    ]
                },
            },
        )
        assert refused.status_code == 422, refused.text
        assert "ESCALATION_POLICY_INVALID" == _error_code(refused)
        assert fragment in refused.json()["message"], refused.text

    # 2. Even if a client account somehow becomes the stage assignee (written directly here, which
    #    the product's assignment governance would refuse), delivery still skips it.
    target = _prepare_overdue_stage(env, name="Client boundary project")
    with Session(env["engine"]) as session:
        execution = session.get(WorkflowStageExecution, target["execution_id"])
        assert execution is not None
        execution.assignee_id = client_user_id
        session.commit()

    policy = client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"esc-{uuid.uuid4().hex[:8]}",
            "name": "Assignee escalation policy",
            "publish": True,
            "make_default": True,
            "definition": {
                "rules": [
                    {
                        "trigger": "overdue",
                        "level": 1,
                        "severity": "high",
                        "recipient_strategy": "assignee",
                    }
                ]
            },
        },
    )
    assert policy.status_code == 201, policy.text

    org_id = env["org_ids"]["pm@tmu.local"]
    _run_worker(env, organisation_id=org_id)

    rows = client.get(
        f"/api/v1/sla/escalations?instance_id={target['instance_id']}", headers=admin
    ).json()["items"]
    assert rows
    for row in rows:
        assert row["recipients"] == []
        skipped = {item["reason"] for item in row["snapshot"]["skipped_recipients"]}
        assert "client_account_never_notified" in skipped

    with Session(env["engine"]) as session:
        client_notifications = session.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.recipient_user_id == client_user_id,
                Notification.kind == "sla_escalation",
            )
        )
    assert client_notifications == 0

    # The client account cannot even read the escalation history.
    assert client.get("/api/v1/sla/escalations", headers=env["client_user"]).status_code == 403
    # And the other tenant sees none of it.
    assert (
        client.get(
            f"/api/v1/sla/escalations?instance_id={target['instance_id']}", headers=env["other_pm"]
        ).json()["pagination"]["total"]
        == 0
    )


def test_worker_run_scoped_to_another_organisation_claims_nothing(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    target = _prepare_overdue_stage(env, name="Scoped worker project")
    # Ensure a default policy exists so an unscoped run would escalate.
    client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"esc-{uuid.uuid4().hex[:8]}",
            "name": "Scoped policy",
            "publish": True,
            "make_default": True,
            "use_reference_policy": True,
        },
    )

    summary = _run_worker(env, organisation_id=env["other_org_id"])
    assert summary["claimed"] == 0, summary
    assert summary["escalated"] == 0, summary
    rows = client.get(
        f"/api/v1/sla/escalations?instance_id={target['instance_id']}", headers=admin
    ).json()["items"]
    assert rows == []


def test_lease_claim_is_a_compare_and_set(env: dict[str, Any]) -> None:
    target = _prepare_overdue_stage(env, name="Lease claim project")
    org_id = env["org_ids"]["pm@tmu.local"]
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        sla_worker.discover_leases(session, organisation_id=org_id, limit=50, now=now)
        session.commit()
        first = sla_worker.claim_leases(
            session, worker_id="worker-a", now=now, batch_size=50, organisation_id=org_id
        )
        second = sla_worker.claim_leases(
            session, worker_id="worker-b", now=now, batch_size=50, organisation_id=org_id
        )
    assert first, "the worker must be able to claim a due lease"
    assert second == [], "a lease claimed by another runner must not be claimable"
    with Session(env["engine"]) as session:
        lease = session.scalar(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == target["execution_id"]
            )
        )
    assert lease is not None
    assert lease.lease_owner == "worker-a"
    assert lease.attempt_count == 1


def test_worker_recovers_an_expired_lease(env: dict[str, Any]) -> None:
    target = _prepare_overdue_stage(env, name="Lease recovery project")
    org_id = env["org_ids"]["pm@tmu.local"]
    now = datetime.now(UTC)

    with Session(env["engine"]) as session:
        sla_worker.discover_leases(session, organisation_id=org_id, limit=50, now=now)
        session.commit()
        claimed = sla_worker.claim_leases(
            session, worker_id="crashed-worker", now=now, batch_size=50, organisation_id=org_id
        )
    assert claimed
    # Simulate a process killed mid-run: the lease stays claimed but expires.
    with Session(env["engine"]) as session:
        for lease in session.scalars(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == target["execution_id"]
            )
        ).all():
            lease.lease_expires_at = now - timedelta(seconds=1)
        session.commit()

    later = now + timedelta(minutes=1)
    recovered = _run_worker(env, organisation_id=org_id, now=later)
    assert recovered["claimed"] >= 1, recovered
    assert recovered["status"] == "succeeded", recovered
    with Session(env["engine"]) as session:
        lease = session.scalar(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == target["execution_id"]
            )
        )
    assert lease is not None
    assert lease.status in {"pending", "idle"}
    assert lease.lease_owner is None


def test_worker_retries_with_backoff_then_fails_terminally(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _prepare_overdue_stage(env, name="Retry project")
    org_id = env["org_ids"]["pm@tmu.local"]
    settings = env["settings"].model_copy(update={"sla_worker_max_attempts": 2})

    def _explode(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("simulated evaluation failure with sensitive detail")

    monkeypatch.setattr("app.services.sla_service.evaluate_and_escalate", _explode)

    now = datetime.now(UTC)
    first = _run_worker(env, organisation_id=org_id, now=now, settings=settings)
    assert first["retried"] >= 1, first
    assert first["failed"] == 0, first
    assert first["error_class"] == "RuntimeError"

    with Session(env["engine"]) as session:
        lease = session.scalar(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == target["execution_id"]
            )
        )
    assert lease is not None
    assert lease.attempt_count == 1
    assert lease.last_error_class == "RuntimeError"
    # The stored error is a class name, never the message (which could contain data).
    assert "sensitive" not in (lease.last_error_class or "")
    from app.db.models import ensure_utc

    assert ensure_utc(lease.next_check_at) > now, "a retry must wait for its backoff"

    # The next run is inside the backoff window, so the lease is not due yet.
    immediate = _run_worker(env, organisation_id=org_id, now=now + timedelta(seconds=5),
                            settings=settings)
    assert immediate["claimed"] == 0, immediate

    second = _run_worker(
        env, organisation_id=org_id, now=now + timedelta(minutes=10), settings=settings
    )
    assert second["failed"] >= 1, second
    with Session(env["engine"]) as session:
        lease = session.scalar(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == target["execution_id"]
            )
        )
    assert lease is not None
    assert lease.status == "failed"
    assert "max_attempts_exceeded" in (lease.terminal_reason or "")

    monkeypatch.undo()
    # A terminally failed lease is surfaced in worker health rather than retried forever.
    health = env["client"].get("/api/v1/sla/worker/health", headers=env["admin"]).json()
    assert health["failed_leases"] >= 1


def test_worker_closes_the_lease_when_the_stage_finishes(env: dict[str, Any]) -> None:
    target = _prepare_overdue_stage(env, name="Closing project", backdate_minutes=0)
    org_id = env["org_ids"]["pm@tmu.local"]
    now = datetime.now(UTC)
    with Session(env["engine"]) as session:
        sla_worker.discover_leases(session, organisation_id=org_id, limit=50, now=now)
        session.commit()
        sla_worker.claim_leases(
            session, worker_id="closer", now=now, batch_size=50, organisation_id=org_id
        )
    with Session(env["engine"]) as session:
        execution = session.get(WorkflowStageExecution, target["execution_id"])
        assert execution is not None
        execution.status = "completed"
        execution.completed_at = now
        for row in session.scalars(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == target["execution_id"]
            )
        ).all():
            # The claim from the previous runner is still held; expire it so the next pass re-claims
            # the lease and *then* observes that the stage is finished.
            row.lease_expires_at = now - timedelta(seconds=1)
        session.commit()

    summary = _run_worker(env, organisation_id=org_id, now=now + timedelta(minutes=1))
    assert summary["closed"] >= 1, summary
    with Session(env["engine"]) as session:
        lease = session.scalar(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == target["execution_id"]
            )
        )
    assert lease is not None
    assert lease.status == "closed"


def test_cli_refuses_to_start_a_loop(env: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = sla_worker.run_cli([])
    assert exit_code == 2
    assert "--once" in capsys.readouterr().err


# ── Escalation history: acknowledgement and resolution ────────────────────


def test_acknowledgement_and_resolution_record_the_actor(env: dict[str, Any]) -> None:
    client, admin, pm = env["client"], env["admin"], env["pm"]
    target = _prepare_overdue_stage(env, name="Acknowledgement project")
    client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"esc-{uuid.uuid4().hex[:8]}",
            "name": "Acknowledgement policy",
            "publish": True,
            "make_default": True,
            "use_reference_policy": True,
        },
    )
    _run_worker(env, organisation_id=env["org_ids"]["pm@tmu.local"])
    rows = client.get(
        f"/api/v1/sla/escalations?instance_id={target['instance_id']}&unacknowledged_only=true",
        headers=admin,
    ).json()["items"]
    assert rows
    escalation_id = rows[0]["id"]

    denied = client.post(
        f"/api/v1/sla/escalations/{escalation_id}/acknowledge",
        headers=env["translator"],
        json={"note": "not mine"},
    )
    assert denied.status_code == 403, denied.text

    acknowledged = client.post(
        f"/api/v1/sla/escalations/{escalation_id}/acknowledge",
        headers=pm,
        json={"note": "Picked up the review backlog"},
    )
    assert acknowledged.status_code == 200, acknowledged.text
    assert acknowledged.json()["state"] == "acknowledged"
    assert acknowledged.json()["acknowledged_by_id"] == env["user_ids"]["pm@tmu.local"]

    requires_note = client.post(
        f"/api/v1/sla/escalations/{escalation_id}/resolve", headers=pm, json={"note": ""}
    )
    assert requires_note.status_code == 422, requires_note.text

    resolved = client.post(
        f"/api/v1/sla/escalations/{escalation_id}/resolve",
        headers=pm,
        json={"note": "Stage re-planned with the client"},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["state"] == "resolved"
    assert resolved.json()["resolved_at"]

    # History is append-only: the acknowledgement survives the resolution.
    detail = client.get(
        f"/api/v1/sla/escalations?instance_id={target['instance_id']}", headers=admin
    ).json()["items"]
    resolved_row = next(row for row in detail if row["id"] == escalation_id)
    assert resolved_row["acknowledged_by_id"] == env["user_ids"]["pm@tmu.local"]
    assert resolved_row["resolution_note"] == "Stage re-planned with the client"

    cross_tenant = client.post(
        f"/api/v1/sla/escalations/{escalation_id}/acknowledge",
        headers=env["other_pm"],
        json={"note": "not mine"},
    )
    assert cross_tenant.status_code == 404, cross_tenant.text


def test_evaluation_history_is_org_scoped(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    history = client.get("/api/v1/sla/evaluations", headers=admin)
    assert history.status_code == 200, history.text
    body = history.json()
    assert "items" in body and "pagination" in body

    other = client.get("/api/v1/sla/evaluations", headers=env["other_pm"])
    assert other.status_code == 200, other.text
    assert other.json()["pagination"]["total"] == 0


# ── Dashboard honesty ─────────────────────────────────────────────────────


def test_dashboard_reports_sla_truthfully(env: dict[str, Any]) -> None:
    client, admin = env["client"], env["admin"]
    res = client.get("/api/v1/workflows/dashboard", headers=admin)
    assert res.status_code == 200, res.text
    body = res.json()

    assert "sla" in body
    scheduler = body["sla"]["scheduler"]
    assert scheduler["provided_by_platform"] is False
    assert scheduler["invocation"] == "python -m app.workers.sla_scheduler --once"
    assert "escalations_by_severity" in body["sla"]
    assert body["sla"]["escalations_open"] >= 1
    assert "escalations_open" in body["kpis"]
    assert "business_hours_sla_count" in body["kpis"]

    # The limitation text never claims automation the platform does not provide.
    joined = " ".join(body["limitations"]).lower()
    assert "does not run a scheduler" in joined
    assert "no background escalation" not in joined

    # Every live item distinguishes business time from wall clock.
    for item in body["items"]:
        assert item["sla_mode"] in {"wall_clock", "business_hours"}
        if item["sla_mode"] == "business_hours":
            assert item["sla_timezone"]
            assert item["sla_calendar_id"]


def test_worker_health_before_any_run_is_honest(env: dict[str, Any]) -> None:
    """A fresh tenant that has never run the worker must say so, not imply it is running."""
    client, other_pm = env["client"], env["other_pm"]
    health = client.get("/api/v1/sla/worker/health", headers=other_pm)
    assert health.status_code == 200, health.text
    body = health.json()
    assert body["scheduler_provided_by_platform"] is False
    assert body["limitations"]
    with Session(env["engine"]) as session:
        run_count = session.scalar(select(func.count()).select_from(SlaEvaluationRun)) or 0
    # `has_ever_run` is a fact about the database, not a UI convention.
    if run_count:
        assert body["has_ever_run"] is True
    else:
        assert body["has_ever_run"] is False


def test_workflow_instance_payload_exposes_business_time_metadata(env: dict[str, Any]) -> None:
    client = env["client"]
    target = _prepare_overdue_stage(env, name="Metadata project")
    detail = client.get(
        f"/api/v1/workflows/instances/{target['instance_id']}", headers=env["pm"]
    )
    assert detail.status_code == 200, detail.text
    current = detail.json()["current_stage"]
    assert current["sla_mode"] == "business_hours"
    explanation = current["sla_explanation"]
    assert explanation["mode"] == "business_hours"
    assert explanation["elapsed_business_minutes"] is not None
    assert explanation["paused_adjustment_seconds"] == 0
    assert explanation["calendar"]["definition_sha256"]
    assert current["sla_state"] in {"overdue", "warning"}


# ══════════════════════════════════════════════════════════════════════════════
# Pause accounting (Phase 18 review correction P1-A / P1-B)
# ══════════════════════════════════════════════════════════════════════════════
#
# These tests drive the real pause/resume/block transitions through the API and read the real
# evaluation payload. The workflow service's clock is frozen so "paused for two hours" is a fact
# rather than a sleep. Freezing `app.services.workflow_service._now` is test instrumentation only: it
# writes exactly the timestamps a real clock would have produced.


def _freeze_workflow_clock(monkeypatch: pytest.MonkeyPatch, moment: datetime) -> None:
    monkeypatch.setattr("app.services.workflow_service._now", lambda: moment)


def _transition(
    client: TestClient,
    headers: dict[str, str],
    instance_id: str,
    action: str,
    reason: str,
) -> dict[str, Any]:
    detail = client.get(f"/api/v1/workflows/instances/{instance_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    res = client.post(
        f"/api/v1/workflows/instances/{instance_id}/transition",
        headers=headers,
        json={"action": action, "expected_revision": detail.json()["revision"], "reason": reason},
    )
    assert res.status_code == 200, res.text
    return res.json()


def _business_stage(
    env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    *,
    name: str,
    entered_at: datetime,
    sla_minutes: int = 480,
    warning_pct: int = 75,
    holidays: list[str] | None = None,
    start_hour: int = 9,
) -> dict[str, Any]:
    """Start a business-hours stage at a controlled instant with a pinned calendar."""
    client, admin, settings = env["client"], env["admin"], env["settings"]
    _clear_org_default_calendar(env["engine"], env["org_ids"]["pm@tmu.local"])
    _freeze_workflow_clock(monkeypatch, entered_at)
    created = _create_calendar(
        client,
        admin,
        definition=_calendar_definition(holidays=holidays),
        key=f"pause-{uuid.uuid4().hex[:6]}",
    )
    template_id, version = _template(
        client,
        admin,
        stages=[
            _stage("preparation", 1, sla_minutes=sla_minutes, warning_pct=warning_pct),
            _stage("translation", 2, roles=["translator"], sla_minutes=None),
        ],
    )
    assigned = client.post(
        f"/api/v1/sla/calendars/{created['calendar']['id']}/assignments",
        headers=admin,
        json={"template_id": template_id, "reason": "Pause accounting test"},
    )
    assert assigned.status_code == 200, assigned.text
    project_id = _project(client, settings, env["pm"], name)
    started = _start(client, env["pm"], project_id, version)
    instance_id = started["instance"]["id"] if "instance" in started else started["id"]
    execution = _active_execution(client, env["pm"], instance_id)
    assert execution["sla_mode"] == "business_hours"
    assert execution["entered_at"] == entered_at.isoformat()
    return {
        "instance_id": instance_id,
        "execution_id": execution["id"],
        "calendar_id": created["calendar"]["id"],
        "calendar_version_id": created["version"]["id"],
        "project_id": project_id,
    }


def _current_execution(env: dict[str, Any], instance_id: str) -> dict[str, Any]:
    detail = env["client"].get(
        f"/api/v1/workflows/instances/{instance_id}", headers=env["pm"]
    )
    assert detail.status_code == 200, detail.text
    return detail.json()["current_stage"]


def _execution_row(env: dict[str, Any], execution_id: str) -> WorkflowStageExecution:
    with Session(env["engine"]) as session:
        row = session.get(WorkflowStageExecution, execution_id)
        assert row is not None
        session.expunge(row)
        return row


def test_business_pause_during_working_hours_moves_the_deadline_in_business_time(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review's worked example, end to end: pause 12:00-13:00 => deadline Tuesday 10:00."""
    stage = _business_stage(
        env, monkeypatch, name="Pause in working hours", entered_at=datetime(2026, 11, 23, 9, tzinfo=UTC)
    )
    before = _current_execution(env, stage["instance_id"])
    assert before["due_at"] == "2026-11-23T17:00:00+00:00"
    assert before["sla_paused_business_seconds"] == 0

    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 12, tzinfo=UTC))
    paused = _transition(env["client"], env["pm"], stage["instance_id"], "pause", "Client review pause")
    assert paused["status"] == "paused"

    # Mid-pause evaluation: the two hours of pause are credited, nothing is overdue.
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 12, tzinfo=UTC))
    mid = _current_execution(env, stage["instance_id"])
    assert mid["sla_explanation"]["pause_credit"]["is_paused"] is True
    assert mid["sla_state"] == "on_track"

    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 13, tzinfo=UTC))
    resumed = _transition(env["client"], env["pm"], stage["instance_id"], "resume", "Client review done")
    assert resumed["status"] == "active"
    active = next(item for item in resumed["executions"] if item["status"] == "active")
    # The wall-clock Phase 17 total and the business credit are separate, both correct.
    assert active["paused_seconds"] == 3600
    assert active["sla_paused_business_seconds"] == 3600

    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 14, tzinfo=UTC))
    after = _current_execution(env, stage["instance_id"])
    assert after["due_at"] == "2026-11-24T10:00:00+00:00"
    assert after["sla_explanation"]["due_at"] == "2026-11-24T10:00:00+00:00"
    assert after["sla_explanation"]["warning_at"] == "2026-11-23T16:00:00+00:00"
    assert after["sla_explanation"]["elapsed_business_minutes"] == 240.0
    credit = after["sla_explanation"]["pause_credit"]
    assert credit["mode"] == "business_seconds"
    assert credit["completed_business_seconds"] == 3600
    assert credit["credited_business_minutes"] == 60.0
    assert "business minutes" in credit["explain"]
    assert after["sla_state"] == "on_track"


def test_pause_spanning_a_weekend_credits_nothing(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = _business_stage(
        env,
        monkeypatch,
        name="Weekend pause",
        entered_at=datetime(2026, 11, 27, 9, tzinfo=UTC),  # Friday
        sla_minutes=960,
    )
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 27, 17, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "pause", "Weekend shutdown")
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 30, 9, tzinfo=UTC))
    resumed = _transition(env["client"], env["pm"], stage["instance_id"], "resume", "Weekend over")
    active = next(item for item in resumed["executions"] if item["status"] == "active")

    # 64 wall-clock hours of pause, zero business seconds: the calendar is what decides.
    assert active["paused_seconds"] == 64 * 3600
    assert active["sla_paused_business_seconds"] == 0
    assert active["due_at"] == "2026-11-30T17:00:00+00:00"

    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 30, 10, tzinfo=UTC))
    current = _current_execution(env, stage["instance_id"])
    assert current["sla_explanation"]["elapsed_business_minutes"] == 540.0
    assert current["sla_explanation"]["pause_credit"]["credited_business_minutes"] == 0.0
    assert current["sla_state"] == "on_track"


def test_pause_spanning_a_holiday_credits_only_working_time(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = _business_stage(
        env,
        monkeypatch,
        name="Holiday pause",
        entered_at=datetime(2026, 12, 24, 9, tzinfo=UTC),  # Thursday
        holidays=["2026-12-25"],  # Friday is a declared holiday
    )
    _freeze_workflow_clock(monkeypatch, datetime(2026, 12, 24, 16, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "pause", "Holiday break")
    _freeze_workflow_clock(monkeypatch, datetime(2026, 12, 28, 9, tzinfo=UTC))
    resumed = _transition(env["client"], env["pm"], stage["instance_id"], "resume", "Back at work")
    active = next(item for item in resumed["executions"] if item["status"] == "active")

    # Thursday 16:00-17:00 only; the holiday Friday and the weekend contribute nothing.
    assert active["paused_seconds"] == 89 * 3600
    assert active["sla_paused_business_seconds"] == 3600
    assert active["due_at"] == "2026-12-28T10:00:00+00:00"


def test_multiple_pause_resume_cycles_accumulate_exactly_once(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = _business_stage(
        env, monkeypatch, name="Multiple pauses", entered_at=datetime(2026, 11, 23, 9, tzinfo=UTC)
    )
    for pause_at, resume_at, expected in (
        (datetime(2026, 11, 23, 10, tzinfo=UTC), datetime(2026, 11, 23, 10, 30, tzinfo=UTC), 1800),
        (datetime(2026, 11, 23, 11, tzinfo=UTC), datetime(2026, 11, 23, 11, 45, tzinfo=UTC), 4500),
    ):
        _freeze_workflow_clock(monkeypatch, pause_at)
        _transition(env["client"], env["pm"], stage["instance_id"], "pause", "Interruption")
        _freeze_workflow_clock(monkeypatch, resume_at)
        resumed = _transition(env["client"], env["pm"], stage["instance_id"], "resume", "Resolved")
        active = next(item for item in resumed["executions"] if item["status"] == "active")
        assert active["sla_paused_business_seconds"] == expected
        assert active["paused_seconds"] == expected

    # A third evaluation must not credit anything again.
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 12, tzinfo=UTC))
    row = _execution_row(env, stage["execution_id"])
    assert row.sla_paused_business_seconds == 4500
    current = _current_execution(env, stage["instance_id"])
    assert current["sla_paused_business_seconds"] == 4500
    assert current["sla_explanation"]["pause_credit"]["completed_business_seconds"] == 4500
    # 3h of window time minus 1.25h credited = 1.75h elapsed of an 8h budget.
    assert current["sla_explanation"]["elapsed_business_minutes"] == 105.0


def test_ongoing_pause_is_credited_before_resume(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = _business_stage(
        env, monkeypatch, name="Ongoing pause", entered_at=datetime(2026, 11, 23, 9, tzinfo=UTC)
    )
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 12, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "pause", "Waiting on the client")

    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 15, tzinfo=UTC))
    current = _current_execution(env, stage["instance_id"])
    credit = current["sla_explanation"]["pause_credit"]
    assert credit["is_paused"] is True
    assert credit["ongoing_business_seconds"] == 3 * 3600
    assert credit["ongoing_wall_clock_seconds"] == 3 * 3600
    assert current["sla_explanation"]["elapsed_business_minutes"] == 180.0
    assert current["due_at"] == "2026-11-24T12:00:00+00:00"
    assert current["sla_state"] == "on_track"

    # Resume persists the completed interval once and the evaluation no longer double-counts it.
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 15, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "resume", "Client answered")
    after = _current_execution(env, stage["instance_id"])
    assert after["sla_paused_business_seconds"] == 3 * 3600
    assert after["sla_explanation"]["pause_credit"]["is_paused"] is False
    assert after["sla_explanation"]["pause_credit"]["completed_business_seconds"] == 3 * 3600
    assert after["sla_explanation"]["elapsed_business_minutes"] == 180.0
    assert after["due_at"] == "2026-11-24T12:00:00+00:00"


def test_ongoing_pause_across_closed_hours_credits_only_working_time(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = _business_stage(
        env,
        monkeypatch,
        name="Overnight pause",
        entered_at=datetime(2026, 11, 27, 9, tzinfo=UTC),  # Friday
    )
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 27, 16, 30, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "pause", "End of week")

    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 30, 10, tzinfo=UTC))
    current = _current_execution(env, stage["instance_id"])
    credit = current["sla_explanation"]["pause_credit"]
    # Friday 16:30-17:00 (30 min) + Monday 09:00-10:00 (60 min).
    assert credit["ongoing_business_seconds"] == 90 * 60
    assert credit["ongoing_wall_clock_seconds"] == int(65.5 * 3600)  # Fri 16:30 -> Mon 10:00
    assert current["sla_explanation"]["elapsed_business_minutes"] == 450.0
    assert current["due_at"] == "2026-11-30T10:30:00+00:00"
    assert current["sla_state"] == "warning"


def test_completed_stage_with_prior_pauses_uses_business_credit(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Completing on Tuesday 09:30 after an hour's pause is 'met', not 'missed'."""
    stage = _business_stage(
        env, monkeypatch, name="Completed after pause", entered_at=datetime(2026, 11, 23, 9, tzinfo=UTC)
    )
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 12, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "pause", "Pause before completion")
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 13, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "resume", "Resume to complete")

    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 24, 9, 30, tzinfo=UTC))
    completed = _transition(
        env["client"], env["pm"], stage["instance_id"], "advance", "Preparation finished"
    )
    finished = next(item for item in completed["executions"] if item["stage_key"] == "preparation")
    assert finished["status"] == "completed"
    # Mon 480 + Tue 30 = 510 gross business minutes; minus the 60 credited = 450 of the 480 budget.
    assert finished["sla_explanation"]["elapsed_business_minutes"] == 450.0
    assert finished["sla_state"] == "met"
    assert finished["sla_paused_business_seconds"] == 3600


def test_paused_then_blocked_finalises_the_pause_and_counts_blocked_time(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Paused -> blocked closes the pause interval once; blocked time then counts (Phase 17 rule)."""
    stage = _business_stage(
        env, monkeypatch, name="Paused then blocked", entered_at=datetime(2026, 11, 23, 9, tzinfo=UTC)
    )
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 12, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "pause", "Waiting on the client")

    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 14, tzinfo=UTC))
    blocked = _transition(
        env["client"], env["pm"], stage["instance_id"], "block", "Client supplied nothing"
    )
    assert blocked["status"] == "blocked"
    assert blocked["paused_at"] is None
    assert blocked["paused_total_seconds"] == 2 * 3600
    active = next(item for item in blocked["executions"] if item["status"] == "active")
    assert active["paused_seconds"] == 2 * 3600
    assert active["sla_paused_business_seconds"] == 2 * 3600

    # Blocked time is NOT credited: at 17:00 seven hours of window elapsed, two of them paused.
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 17, tzinfo=UTC))
    current = _current_execution(env, stage["instance_id"])
    assert current["sla_explanation"]["pause_credit"]["is_paused"] is False
    assert current["sla_explanation"]["elapsed_business_minutes"] == 360.0
    assert current["sla_state"] == "warning"  # 360/480 = 75%
    assert _execution_row(env, stage["execution_id"]).sla_paused_business_seconds == 2 * 3600

    # Resuming a blocked run credits nothing more (blocked time already counted).
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 17, tzinfo=UTC))
    resumed = _transition(env["client"], env["pm"], stage["instance_id"], "resume", "Client responded")
    active = next(item for item in resumed["executions"] if item["status"] == "active")
    assert active["sla_paused_business_seconds"] == 2 * 3600
    assert active["paused_seconds"] == 2 * 3600
    assert active["sla_explanation"]["elapsed_business_minutes"] == 360.0


def test_worker_never_escalates_for_time_that_is_paused(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stage paused before its deadline must not produce a warning or overdue escalation."""
    client, admin = env["client"], env["admin"]
    policy = client.post(
        "/api/v1/sla/escalation-policies",
        headers=admin,
        json={
            "policy_key": f"pause-esc-{uuid.uuid4().hex[:8]}",
            "name": "Overdue only",
            "publish": True,
            "make_default": True,
            "definition": {
                "rules": [
                    {
                        "trigger": "overdue",
                        "level": 2,
                        "severity": "high",
                        "recipient_strategy": "project_manager",
                        "offset_minutes": 0,
                    }
                ],
                "notes": "Escalate only when a stage is genuinely overdue.",
            },
        },
    )
    assert policy.status_code == 201, policy.text

    stage = _business_stage(
        env, monkeypatch, name="Paused escalation guard", entered_at=datetime(2026, 11, 23, 9, tzinfo=UTC)
    )
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 15, tzinfo=UTC))
    _transition(env["client"], env["pm"], stage["instance_id"], "pause", "Waiting on the client")

    # Without the ongoing-pause credit this run would see 9 working hours used of an 8-hour budget.
    evaluation_moment = datetime(2026, 11, 30, 10, tzinfo=UTC)
    _freeze_workflow_clock(monkeypatch, evaluation_moment)
    current = _current_execution(env, stage["instance_id"])
    # Nine days of pause leave only the three hours worked before it: 360 of the 480 budget.
    assert current["sla_explanation"]["elapsed_business_minutes"] == 360.0
    assert current["sla_state"] in {"warning", "on_track"}
    _freeze_workflow_clock(monkeypatch, datetime(2026, 11, 23, 15, tzinfo=UTC))

    summary = _run_worker(env, now=evaluation_moment, organisation_id=env["org_ids"]["pm@tmu.local"])
    assert summary["status"] == "succeeded"
    assert summary["processed"] >= 1
    with Session(env["engine"]) as session:
        escalations = session.scalars(
            select(SlaEscalationEvent).where(
                SlaEscalationEvent.stage_execution_id == stage["execution_id"]
            )
        ).all()
        notifications = session.scalars(
            select(Notification).where(
                Notification.kind == "sla_escalation",
                Notification.link_path == f"/workflows/instances/{stage['instance_id']}",
            )
        ).all()
        lease = session.scalar(
            select(SlaEvaluationLease).where(
                SlaEvaluationLease.stage_execution_id == stage["execution_id"]
            )
        )
    # Other live stages in this shared database may legitimately escalate; this paused stage may not.
    assert escalations == []
    assert notifications == []
    assert lease is not None and lease.last_sla_state in {"warning", "on_track"}


# ── Lease discovery: starvation and concurrency (P1-C / P2-D) ────────────────


def _live_lease_count(env: dict[str, Any], organisation_id: str) -> int:
    with Session(env["engine"]) as session:
        return int(
            session.scalar(
                select(func.count())
                .select_from(SlaEvaluationLease)
                .where(SlaEvaluationLease.organisation_id == organisation_id)
            )
            or 0
        )


def _start_many_business_stages(env: dict[str, Any], count: int) -> list[str]:
    """Create `count` independent live stages, all monitorable by the worker."""
    client, admin, settings = env["client"], env["admin"], env["settings"]
    _clear_org_default_calendar(env["engine"], env["org_ids"]["pm@tmu.local"])
    created = _create_calendar(
        client, admin, definition=_calendar_definition(), key=f"batch-{uuid.uuid4().hex[:6]}"
    )
    execution_ids: list[str] = []
    for index in range(count):
        template_id, version = _template(
            client, admin, stages=[_stage("preparation", 1, sla_minutes=600)]
        )
        client.post(
            f"/api/v1/sla/calendars/{created['calendar']['id']}/assignments",
            headers=admin,
            json={"template_id": template_id, "reason": "Batch discovery test"},
        )
        project_id = _project(client, settings, env["pm"], f"Batch discovery {index}")
        started = _start(client, env["pm"], project_id, version)
        instance_id = started["instance"]["id"] if "instance" in started else started["id"]
        execution_ids.append(_active_execution(client, env["pm"], instance_id)["id"])
    return execution_ids


def test_discovery_covers_more_stages_than_the_batch_size(env: dict[str, Any]) -> None:
    """Five live stages with a batch size of two: three runs must discover every one of them."""
    org_id = env["org_ids"]["pm@tmu.local"]
    execution_ids = _start_many_business_stages(env, 5)
    baseline = _live_lease_count(env, org_id)

    discovered: list[int] = []
    moment = datetime.now(UTC)
    for index in range(4):
        moment = moment + timedelta(seconds=30)
        summary = _run_worker(
            env, now=moment, organisation_id=org_id, batch_size=2
        )
        assert summary["status"] == "succeeded"
        discovered.append(summary["discovered"])

    # Every stage owns exactly one lease, and no run discovered more than the batch size.
    assert _live_lease_count(env, org_id) - baseline == len(execution_ids)
    assert sum(discovered) == len(execution_ids)
    assert all(count <= 2 for count in discovered), discovered
    # The first three runs made progress; the fourth had nothing left to discover (idempotent).
    assert discovered[:3] == [2, 2, 1]
    assert discovered[3] == 0

    with Session(env["engine"]) as session:
        for execution_id in execution_ids:
            leases = session.scalars(
                select(SlaEvaluationLease).where(
                    SlaEvaluationLease.stage_execution_id == execution_id
                )
            ).all()
            assert len(leases) == 1, execution_id


def test_concurrent_discovery_of_the_same_stage_creates_one_lease(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two discovery workers that both selected the same new stage must not fail the run.

    The second call is given the *stale* candidate list the first call saw — exactly what happens when
    two processes read before either writes — and must report zero discoveries instead of raising.
    """
    org_id = env["org_ids"]["pm@tmu.local"]
    execution_ids = _start_many_business_stages(env, 3)
    baseline = _live_lease_count(env, org_id)
    moment = datetime.now(UTC)

    with env["session_factory"]() as first_worker:
        seen = sla_worker._live_stage_query(org_id, limit=10).limit(10)
        stale_rows = list(first_worker.scalars(seen).all())
        assert {row.id for row in stale_rows} >= set(execution_ids)
        created_first = sla_worker.discover_leases(
            first_worker, organisation_id=org_id, limit=10, now=moment
        )
        first_worker.commit()

    def _stale_query(organisation_id: str | None, *, limit: int):
        return select(WorkflowStageExecution).where(
            WorkflowStageExecution.id.in_([row.id for row in stale_rows])
        )

    monkeypatch.setattr(sla_worker, "_live_stage_query", _stale_query)
    with env["session_factory"]() as second_worker:
        created_second = sla_worker.discover_leases(
            second_worker, organisation_id=org_id, limit=10, now=moment
        )
        second_worker.commit()

    assert created_first >= len(execution_ids)
    assert created_second == 0  # every insert hit the unique key and was a no-op
    assert _live_lease_count(env, org_id) - baseline == created_first
    with Session(env["engine"]) as session:
        for execution_id in execution_ids:
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(SlaEvaluationLease)
                    .where(SlaEvaluationLease.stage_execution_id == execution_id)
                )
                == 1
            )


def test_closed_and_failed_leases_are_never_rediscovered(env: dict[str, Any]) -> None:
    """A closed or terminally failed lease is still a lease: no second row, no re-monitoring."""
    org_id = env["org_ids"]["pm@tmu.local"]
    execution_ids = _start_many_business_stages(env, 2)
    moment = datetime.now(UTC)
    _run_worker(env, now=moment, organisation_id=org_id, batch_size=10)

    with Session(env["engine"]) as session:
        for execution_id in execution_ids:
            lease = session.scalar(
                select(SlaEvaluationLease).where(
                    SlaEvaluationLease.stage_execution_id == execution_id
                )
            )
            assert lease is not None
            lease.status = "closed"
            lease.terminal_reason = "test_closed"
            lease.next_check_at = moment + timedelta(days=3650)
        session.commit()
    before = _live_lease_count(env, org_id)
    summary = _run_worker(
        env, now=moment + timedelta(minutes=5), organisation_id=org_id, batch_size=10
    )
    assert summary["discovered"] == 0
    assert _live_lease_count(env, org_id) == before


def test_the_overdue_fixture_is_past_due_on_every_weekday() -> None:
    """The fixture's backdating must not depend on the day the suite runs.

    ``_backdate`` shifts ``entered_at`` and ``due_at`` by the same *wall-clock* amount, and the
    deadline is then recomputed against a Mon-Fri business calendar. So "N minutes back" is not "N
    minutes past the deadline": a stage entered on a Friday night has its deadline recomputed onto
    Monday, and the gap shrinks by a whole weekend. This test pins that the default backdate clears
    the reference policy's ``overdue_extension`` offset (1,440 minutes) for an entry at every hour of
    every weekday - the failing case being the one the worker suite used to hit only on some days.
    """
    from datetime import datetime, timedelta, timezone as tz

    from app.domain.business_time import CalendarDefinition, add_business_minutes

    # Built through the same parser the API uses, so the shape under test is the stored shape:
    # integer weekday keys 0 (Monday) to 4 (Friday) and intervals as minutes past local midnight.
    calendar = CalendarDefinition.from_payload(
        {
            "timezone": "UTC",
            "weekdays": {
                str(day): [{"start_minute": 9 * 60, "end_minute": 17 * 60}] for day in range(5)
            },
            "holidays": [],
        }
    )
    offset_minutes = 1440  # the reference policy's overdue_extension offset

    # 20 October 2025 is a Monday; four whole weeks cover every weekday and both weekend boundaries.
    start = datetime(2025, 10, 20, tzinfo=tz.utc)
    for step in range(28 * 24):
        entered_at = start + timedelta(hours=step)
        due_at = add_business_minutes(calendar, entered_at, 60)
        # What the fixture leaves behind: both instants moved back by the same wall-clock amount.
        backdated_due = due_at - timedelta(minutes=TWO_WEEKS)
        recomputed = add_business_minutes(calendar, entered_at - timedelta(minutes=TWO_WEEKS), 60)
        assert recomputed == backdated_due, (entered_at, recomputed, backdated_due)
        assert backdated_due + timedelta(minutes=offset_minutes) < entered_at, (
            f"a stage entered at {entered_at} would not reach the overdue_extension offset"
        )
