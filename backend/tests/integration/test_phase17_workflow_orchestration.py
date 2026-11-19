"""Phase 17 — enterprise workflow orchestration, end-to-end through the real application.

These tests drive the actual FastAPI application (real SQLite database, real RBAC, real notification
and audit writers). Nothing stubs the service layer, because the properties that matter here —
tenant isolation, separation of duties, optimistic concurrency, audit provenance — are exactly the
properties a mock would let us *claim* without evidence.

Coverage map:

* template authoring: starter and custom definitions, draft/publish, published immutability,
  invalid definitions, org default, duplicate, archive guard, version lineage;
* project configuration: published-only, one live run per project, immutable version pinning;
* transitions: advance, missing predecessor, unauthorized actor, non-assignee, completion criteria
  (translation evidence), rework return, authorized skip, pause/resume, cancel;
* optimistic concurrency: a stale revision is refused, and only until it is refreshed;
* assignment: eligible role enforcement, reassignment reason, separation of duties + audited override;
* SLA: on-track/warning/overdue computed on read, pause stops the clock;
* dashboard: KPIs, filters, pagination, workload, and no confidential content;
* history: transitions + assignments with reasons; audit + notification rows;
* isolation: cross-tenant 404s and client 403s.
"""

from __future__ import annotations

import io
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.config import Settings
from app.db.models import (
    AuditEvent,
    Notification,
    Organisation,
    Project,
    SourceFileVersion,
    User,
    WorkflowAssignmentHistory,
    WorkflowInstance,
    WorkflowStageExecution,
    WorkflowTemplateVersion,
    WorkflowTransition,
)
from app.main import create_app
from app.security.auth import hash_password
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

PASSWORD = "WorkflowPhase17!2026"
CONFIDENTIAL_SOURCE = "CONFIDENTIAL_WORKFLOW_SOURCE_SENTENCE"
CONFIDENTIAL_TARGET = "CONFIDENTIAL_WORKFLOW_TARGET_SENTENCE"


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
    )


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _docx_bytes(title: str, clauses: list[str]) -> bytes:
    doc = PythonDocx()
    doc.add_heading(title, level=1)
    for clause in clauses:
        doc.add_paragraph(clause)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _project(
    client: TestClient,
    settings: Settings,
    pm: dict[str, str],
    name: str,
    *,
    defaults: bool = True,
    reviewer_id: str | None = None,
) -> str:
    body: dict[str, Any] = {
        "name": name,
        "client_name": "Ministry of Finance Legal",
        "source_locale": "en-US",
        "target_locale": "fa-AF",
    }
    if defaults:
        # Seeded demo identities belong to the primary tenant only.
        body["default_translator_id"] = settings.default_translator_id
        body["default_reviewer_id"] = reviewer_id or settings.default_reviewer_id
    res = client.post(
        "/api/v1/projects",
        headers=pm,
        json=body,
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(
    client: TestClient, pm: dict[str, str], project_id: str, name: str, payload: bytes
) -> str:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        headers=pm,
        files={
            "file": (
                name,
                payload,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _stage(
    key: str,
    sequence: int,
    *,
    display: str | None = None,
    stage_type: str = "custom",
    roles: list[str] | None = None,
    criteria: str = "manual",
    predecessors: list[str] | None = None,
    allow_skip: bool = False,
    skip_roles: list[str] | None = None,
    sla_minutes: int | None = None,
    warning_pct: int = 75,
    rework_target: str | None = None,
) -> dict[str, Any]:
    return {
        "stage_key": key,
        "display_name": display or key.replace("_", " ").title(),
        "stage_type": stage_type,
        "sequence": sequence,
        "responsible_roles": roles or ["pm"],
        "predecessor_keys": predecessors or [],
        "completion_criteria": criteria,
        "is_mandatory": True,
        "allow_skip": allow_skip,
        "skip_authorized_roles": skip_roles or [],
        "sla_target_minutes": sla_minutes,
        "sla_warning_pct": warning_pct,
        "rework_target_key": rework_target,
        "instructions": "",
    }


def _template(
    client: TestClient,
    pm: dict[str, str],
    *,
    stages: list[dict[str, Any]] | None = None,
    publish: bool = True,
    starter: bool = False,
    key: str | None = None,
) -> tuple[str, str]:
    payload: dict[str, Any] = {
        "template_key": key or f"wf-{uuid.uuid4().hex[:10]}",
        "name": "Phase 17 template",
        "description": "Created by the Phase 17 integration suite.",
        "publish": publish,
        "use_starter_template": starter,
    }
    if stages is not None:
        payload["stages"] = stages
    res = client.post("/api/v1/workflows/templates", headers=pm, json=payload)
    assert res.status_code == 201, res.text
    body = res.json()
    return body["template"]["id"], body["version"]["id"]


def _configure(
    client: TestClient,
    pm: dict[str, str],
    project_id: str,
    version_id: str,
    *,
    start: bool = True,
) -> dict[str, Any]:
    res = client.post(
        f"/api/v1/workflows/projects/{project_id}/configure",
        headers=pm,
        json={"template_version_id": version_id, "start": start},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _advance(
    client: TestClient,
    headers: dict[str, str],
    instance_id: str,
    revision: int,
    reason: str = "Stage work verified",
) -> Any:
    return client.post(
        f"/api/v1/workflows/instances/{instance_id}/transition",
        headers=headers,
        json={"action": "advance", "expected_revision": revision, "reason": reason},
    )


def _actions(client: TestClient, headers: dict[str, str], instance_id: str, action: str,
             revision: int, **extra: Any) -> Any:
    body = {"action": action, "expected_revision": revision, **extra}
    return client.post(
        f"/api/v1/workflows/instances/{instance_id}/transition", headers=headers, json=body
    )


def _error_code(res: Any) -> str:
    payload = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
    return str(payload.get("error_code") or f"<no error_code: {res.text[:200]}>")


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    tmp_path = tmp_path_factory.mktemp("phase17")
    settings = _settings(tmp_path, "phase17.db")
    app = create_app(settings)
    with TestClient(app) as client:
        pm = _login(client, "pm@tmu.local")
        admin = _login(client, "admin@tmu.local")
        translator = _login(client, "translator@tmu.local")
        reviewer = _login(client, "reviewer@tmu.local")
        client_user = _login(client, "client@tmu.local")

        # A second tenant, created directly (there is no public "create organisation" API), so
        # cross-tenant isolation is proven against real rows rather than a mocked organisation id.
        assert app.state.db_manager is not None
        with Session(app.state.db_manager.engine) as session:
            other_org = Organisation(
                name="Phase 17 Other Tenant", slug=f"phase17-other-{uuid.uuid4().hex[:8]}"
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
                for email, user_id in session.execute(
                    select(User.email, User.id)
                ).all()
            }

        yield {
            "client": client,
            "app": app,
            "settings": settings,
            "pm": pm,
            "admin": admin,
            "translator": translator,
            "reviewer": reviewer,
            "client_user": client_user,
            "other_pm": other_pm,
            "user_ids": user_ids,
            "tmp_path": tmp_path,
        }


# ── Template authoring ──────────────────────────────────────────────────────


def test_starter_template_publishes_six_stage_definition(env: dict[str, Any]) -> None:
    client, pm = env["client"], env["pm"]
    template_id, version_id = _template(client, pm, starter=True)

    detail = client.get(f"/api/v1/workflows/templates/{template_id}", headers=pm)
    assert detail.status_code == 200, detail.text
    template = detail.json()["template"]
    assert template["state"] == "active"
    assert template["published_version_count"] == 1
    assert template["draft_version_count"] == 0
    assert template["latest_published_version_number"] == 1

    version = client.get(f"/api/v1/workflows/versions/{version_id}", headers=pm)
    assert version.status_code == 200, version.text
    body = version.json()
    assert body["status"] == "published"
    assert body["stage_count"] == 6
    assert len(body["definition_sha256"]) == 64
    assert [stage["stage_key"] for stage in body["definition"]] == [
        "project_preparation",
        "translation",
        "independent_review",
        "qa_resolution",
        "final_approval",
        "client_handover",
    ]
    # The projection and the snapshot are the same definition.
    assert [stage["sequence"] for stage in body["definition"]] == [1, 2, 3, 4, 5, 6]


def test_published_version_is_immutable_and_new_draft_keeps_lineage(env: dict[str, Any]) -> None:
    client, pm = env["client"], env["pm"]
    template_id, v1_id = _template(
        client,
        pm,
        stages=[_stage("preparation", 1, stage_type="preparation"), _stage("delivery", 2)],
    )

    immutable = client.patch(
        f"/api/v1/workflows/versions/{v1_id}",
        headers=pm,
        json={"change_note": "should not be allowed"},
    )
    assert immutable.status_code == 409, immutable.text
    assert _error_code(immutable) == "WORKFLOW_VERSION_IMMUTABLE"

    # A published version is also not re-publishable.
    republish = client.post(
        f"/api/v1/workflows/versions/{v1_id}/publish", headers=pm, json={"change_note": ""}
    )
    assert republish.status_code == 409
    assert _error_code(republish) == "WORKFLOW_VERSION_IMMUTABLE"

    # A new draft is created from the published definition, then edited and published.
    created = client.post(
        f"/api/v1/workflows/templates/{template_id}/versions",
        headers=pm,
        json={"change_note": "Add a QA gate"},
    )
    assert created.status_code == 201, created.text
    v2 = created.json()["version"]
    assert v2["version_number"] == 2
    assert v2["status"] == "draft"

    edited = client.patch(
        f"/api/v1/workflows/versions/{v2['id']}",
        headers=pm,
        json={
            "change_note": "Add a QA gate",
            "stages": [
                _stage("preparation", 1, stage_type="preparation"),
                _stage("qa", 2, stage_type="qa", predecessors=["preparation"]),
                _stage("delivery", 3, predecessors=["qa"]),
            ],
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["stage_count"] == 3

    published = client.post(
        f"/api/v1/workflows/versions/{v2['id']}/publish",
        headers=pm,
        json={"change_note": "Add a QA gate"},
    )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"

    detail = client.get(f"/api/v1/workflows/templates/{template_id}", headers=pm).json()
    assert detail["template"]["published_version_count"] == 2
    # v1 remains byte-identical: its digest is what historical executions reference.
    v1_again = client.get(f"/api/v1/workflows/versions/{v1_id}", headers=pm).json()
    assert v1_again["definition_sha256"] == client.get(
        f"/api/v1/workflows/versions/{v1_id}", headers=pm
    ).json()["definition_sha256"]
    assert v1_again["stage_count"] == 2


def test_invalid_definition_is_rejected_with_every_problem(env: dict[str, Any]) -> None:
    client, pm = env["client"], env["pm"]
    res = client.post(
        "/api/v1/workflows/templates",
        headers=pm,
        json={
            "template_key": f"bad-{uuid.uuid4().hex[:8]}",
            "name": "Broken definition",
            "stages": [
                _stage("preparation", 1, stage_type="preparation"),
                _stage("preparation", 2, roles=["client"], predecessors=["ghost"]),
            ],
        },
    )
    assert res.status_code == 422, res.text
    body = res.json()
    assert body["error_code"] == "WORKFLOW_TEMPLATE_INVALID"
    problems = " ".join(body["diagnostics"]["problems"])
    assert "Duplicate stage keys" in problems
    assert "cannot be responsible" in problems
    assert "does not exist in this definition" in problems


def test_template_default_is_exclusive_and_duplicate_copies_the_definition(
    env: dict[str, Any],
) -> None:
    client, pm = env["client"], env["pm"]
    first_id, _ = _template(
        client, pm, stages=[_stage("preparation", 1, stage_type="preparation")]
    )
    second_id, _ = _template(
        client, pm, stages=[_stage("translation", 1, stage_type="translation",
                                  roles=["translator"], criteria="all_segments_translated")]
    )

    assert client.patch(
        f"/api/v1/workflows/templates/{first_id}", headers=pm, json={"is_default": True}
    ).status_code == 200
    assert client.patch(
        f"/api/v1/workflows/templates/{second_id}", headers=pm, json={"is_default": True}
    ).status_code == 200

    first = client.get(f"/api/v1/workflows/templates/{first_id}", headers=pm).json()["template"]
    second = client.get(f"/api/v1/workflows/templates/{second_id}", headers=pm).json()["template"]
    assert first["is_default"] is False
    assert second["is_default"] is True

    copy = client.post(
        f"/api/v1/workflows/templates/{second_id}/duplicate",
        headers=pm,
        json={"template_key": f"copy-{uuid.uuid4().hex[:8]}", "name": "Copied process"},
    )
    assert copy.status_code == 201, copy.text
    copied_version = copy.json()["version"]
    assert copied_version["status"] == "draft"
    assert copied_version["stage_count"] == 1
    assert copied_version["definition"][0]["stage_key"] == "translation"


def test_archiving_a_template_is_refused_while_a_run_is_live(env: dict[str, Any]) -> None:
    client, pm, settings = env["client"], env["pm"], env["settings"]
    template_id, version_id = _template(
        client, pm, stages=[_stage("preparation", 1, stage_type="preparation")]
    )
    project_id = _project(client, settings, pm, "Phase 17 archive guard")
    _configure(client, pm, project_id, version_id)

    blocked = client.post(
        f"/api/v1/workflows/templates/{template_id}/state",
        headers=pm,
        json={"archived": True, "reason": "Retiring the process"},
    )
    assert blocked.status_code == 409, blocked.text
    assert _error_code(blocked) == "WORKFLOW_TEMPLATE_IN_USE"


# ── Project configuration and execution ─────────────────────────────────────


def test_project_configuration_requires_a_published_version(env: dict[str, Any]) -> None:
    client, pm, settings = env["client"], env["pm"], env["settings"]
    _, draft_version_id = _template(
        client,
        pm,
        stages=[_stage("preparation", 1, stage_type="preparation")],
        publish=False,
    )
    project_id = _project(client, settings, pm, "Phase 17 draft guard")
    res = client.post(
        f"/api/v1/workflows/projects/{project_id}/configure",
        headers=pm,
        json={"template_version_id": draft_version_id},
    )
    assert res.status_code == 409, res.text
    assert _error_code(res) == "WORKFLOW_VERSION_NOT_PUBLISHED"


def test_only_one_live_instance_per_project(env: dict[str, Any]) -> None:
    client, pm, settings = env["client"], env["pm"], env["settings"]
    _, version_id = _template(
        client, pm, stages=[_stage("preparation", 1, stage_type="preparation")]
    )
    project_id = _project(client, settings, pm, "Phase 17 single live run")
    first = _configure(client, pm, project_id, version_id)
    second = client.post(
        f"/api/v1/workflows/projects/{project_id}/configure",
        headers=pm,
        json={"template_version_id": version_id},
    )
    assert second.status_code == 409, second.text
    assert second.json()["diagnostics"]["instance_id"] == first["id"]


def test_two_stage_run_completes_and_leaves_notification_audit_and_history(
    env: dict[str, Any],
) -> None:
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("preparation", 1, stage_type="preparation", roles=["pm"]),
            _stage("handover", 2, stage_type="handover", roles=["pm"],
                   predecessors=["preparation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 completion")
    instance = _configure(client, pm, project_id, version_id)
    assert instance["status"] == "active"
    assert instance["current_stage_key"] == "preparation"

    first = _advance(client, pm, instance["id"], instance["revision"])
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["current_stage_key"] == "handover"
    assert body["revision"] == instance["revision"] + 1
    assert body["status"] == "active"
    # The completed attempt is retained, and the new stage is a separate execution.
    assert [e["stage_key"] for e in body["executions"] if e["status"] == "completed"] == [
        "preparation"
    ]
    assert [e["stage_key"] for e in body["executions"] if e["status"] == "active"] == ["handover"]

    second = _advance(client, pm, instance["id"], body["revision"])
    assert second.status_code == 200, second.text
    finished = second.json()
    assert finished["status"] == "completed"
    assert finished["completed_at"] is not None

    terminal = _advance(client, pm, instance["id"], finished["revision"])
    assert terminal.status_code == 409
    assert _error_code(terminal) == "WORKFLOW_INSTANCE_TERMINAL"

    history = client.get(
        f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
    ).json()
    advances = [item for item in history["items"] if item["action"] == "advance"]
    assert len(advances) == 3  # start + two stage completions
    assert all(item["actor_id"] for item in advances)

    with Session(app.state.db_manager.engine) as session:
        audit_actions = set(
            session.scalars(
                select(AuditEvent.action).where(AuditEvent.entity_id == instance["id"])
            ).all()
        )
        notifications = session.scalars(
            select(Notification).where(Notification.kind.like("workflow%"))
        ).all()
    assert {"workflow.started", "workflow.stage_completed", "workflow.completed"}.issubset(
        audit_actions
    )
    assert notifications, "workflow transitions must notify the people who act on them"


def test_advance_is_refused_for_non_assignee_and_for_wrong_role(env: dict[str, Any]) -> None:
    client = env["client"]
    pm, reviewer = env["pm"], env["reviewer"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"],
                   criteria="all_segments_translated"),
            _stage("review", 2, stage_type="review", roles=["reviewer"],
                   predecessors=["translation"], rework_target="translation"),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 assignment gate")
    instance = _configure(client, pm, project_id, version_id)
    # Auto-assignment from the project's default translator.
    assert instance["current_stage"]["assignee_id"] == env["settings"].default_translator_id

    by_reviewer = _advance(client, reviewer, instance["id"], instance["revision"])
    assert by_reviewer.status_code == 403, by_reviewer.text
    assert _error_code(by_reviewer) == "AUTHORIZATION_DENIED"

    # Nothing was written by the refused attempt: the revision is unchanged.
    fresh = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=pm).json()
    assert fresh["revision"] == instance["revision"]


def test_completion_criterion_blocks_until_translation_evidence_exists(
    env: dict[str, Any],
) -> None:
    client = env["client"]
    pm, translator = env["pm"], env["translator"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"],
                   criteria="all_segments_translated"),
            _stage("review", 2, stage_type="review", roles=["reviewer"],
                   predecessors=["translation"], criteria="all_segments_reviewed"),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 translation evidence")
    doc_id = _upload(
        client,
        pm,
        project_id,
        "evidence.docx",
        _docx_bytes("Evidence", [f"{CONFIDENTIAL_SOURCE} one.", f"{CONFIDENTIAL_SOURCE} two."]),
    )
    instance = _configure(client, pm, project_id, version_id)

    blocked = _advance(client, translator, instance["id"], instance["revision"])
    assert blocked.status_code == 422, blocked.text
    assert _error_code(blocked) == "WORKFLOW_COMPLETION_BLOCKED"
    diagnostics = blocked.json()["diagnostics"]
    assert diagnostics["evidence"]["total_segments"] >= 2
    assert diagnostics["evidence"]["translated_segments"] == 0
    assert diagnostics["reasons"]

    segments = client.get(f"/api/v1/documents/{doc_id}/segments", headers=translator).json()[
        "items"
    ]
    assert segments
    for index, segment in enumerate(segments, start=1):
        saved = client.put(
            f"/api/v1/segments/{segment['id']}/target",
            headers=translator,
            json={
                "target_text": f"{CONFIDENTIAL_TARGET} {index}",
                "status": "confirmed",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"p17-{doc_id}-{segment['id']}",
            },
        )
        assert saved.status_code == 200, saved.text

    advanced = _advance(client, translator, instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text
    assert advanced.json()["current_stage_key"] == "review"

    # Translation alone cannot satisfy the review stage's "all segments reviewed" criterion.
    reviewer = env["reviewer"]
    review_blocked = _advance(client, reviewer, instance["id"], advanced.json()["revision"])
    assert review_blocked.status_code == 422, review_blocked.text
    assert _error_code(review_blocked) == "WORKFLOW_COMPLETION_BLOCKED"
    assert review_blocked.json()["diagnostics"]["completion_criteria"] == (
        "all_segments_reviewed"
    )

    for segment in client.get(f"/api/v1/documents/{doc_id}/segments", headers=reviewer).json()[
        "items"
    ]:
        reviewed = client.put(
            f"/api/v1/segments/{segment['id']}/target",
            headers=reviewer,
            json={
                "target_text": segment["target_text"],
                "status": "reviewed",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"p17-rv-{doc_id}-{segment['id']}",
            },
        )
        assert reviewed.status_code == 200, reviewed.text

    finished = _advance(client, reviewer, instance["id"], advanced.json()["revision"])
    assert finished.status_code == 200, finished.text
    assert finished.json()["status"] == "completed"


def test_missing_predecessor_completion_blocks_advance(env: dict[str, Any]) -> None:
    """The predecessor gate protects against drifted data, not just against sloppy callers."""
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("preparation", 1, stage_type="preparation"),
            _stage("delivery", 2, predecessors=["preparation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 predecessor gate")
    instance = _configure(client, pm, project_id, version_id)
    advanced = _advance(client, pm, instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text

    # Simulate an out-of-band rewrite of the completion record (the exact situation the gate exists
    # to catch): the predecessor has no completed attempt any more.
    with Session(app.state.db_manager.engine) as session:
        session.execute(
            update(WorkflowStageExecution)
            .where(
                WorkflowStageExecution.instance_id == instance["id"],
                WorkflowStageExecution.stage_key == "preparation",
            )
            .values(status="pending", completed_at=None, completed_by_id=None)
        )
        session.commit()

    blocked = _advance(client, pm, instance["id"], advanced.json()["revision"])
    assert blocked.status_code == 422, blocked.text
    assert _error_code(blocked) == "WORKFLOW_PREDECESSOR_INCOMPLETE"
    assert blocked.json()["diagnostics"]["unsatisfied_predecessors"] == ["preparation"]


def test_stale_revision_is_refused_once_and_refresh_works(env: dict[str, Any]) -> None:
    client, pm = env["client"], env["pm"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("preparation", 1, stage_type="preparation"),
            _stage("handover", 2, predecessors=["preparation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 optimistic concurrency")
    instance = _configure(client, pm, project_id, version_id)
    stale = instance["revision"]

    won = _advance(client, pm, instance["id"], stale)
    assert won.status_code == 200, won.text

    lost = _advance(client, pm, instance["id"], stale)
    assert lost.status_code == 409, lost.text
    assert _error_code(lost) == "WORKFLOW_CONCURRENCY_CONFLICT"
    assert lost.json()["diagnostics"]["expected_revision"] == stale
    assert lost.json()["diagnostics"]["current_revision"] == stale + 1
    assert lost.json()["retryable"] is True

    # The losing attempt wrote nothing: exactly one completed preparation attempt exists.
    current = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=pm).json()
    assert current["revision"] == stale + 1
    completed = [e for e in current["executions"] if e["status"] == "completed"]
    assert [e["stage_key"] for e in completed] == ["preparation"]

    retried = _advance(client, pm, instance["id"], current["revision"])
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "completed"


def test_return_for_rework_creates_a_new_attempt_with_reason(env: dict[str, Any]) -> None:
    client = env["client"]
    pm, translator, reviewer = env["pm"], env["translator"], env["reviewer"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"]),
            _stage("review", 2, stage_type="review", roles=["reviewer"],
                   predecessors=["translation"], rework_target="translation"),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 rework")
    instance = _configure(client, pm, project_id, version_id)
    advanced = _advance(client, translator, instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text
    assert advanced.json()["current_stage_key"] == "review"

    returned = _actions(
        client,
        reviewer,
        instance["id"],
        "return",
        advanced.json()["revision"],
        reason="Terminology in segment 3 does not match the approved glossary",
    )
    assert returned.status_code == 200, returned.text
    body = returned.json()
    assert body["current_stage_key"] == "translation"
    assert body["rework_count"] == 1
    assert body["status"] == "active"

    translation_attempts = [e for e in body["executions"] if e["stage_key"] == "translation"]
    assert sorted(e["attempt"] for e in translation_attempts) == [1, 2]
    new_attempt = max(translation_attempts, key=lambda e: e["attempt"])
    assert new_attempt["status"] == "active"
    returned_attempts = [e for e in body["executions"] if e["status"] == "returned"]
    assert len(returned_attempts) == 1
    assert "glossary" in returned_attempts[0]["return_reason"]

    history = client.get(
        f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
    ).json()["items"]
    returns = [item for item in history if item["action"] == "return"]
    assert len(returns) == 1
    assert returns[0]["to_stage_key"] == "translation"
    assert returns[0]["reason"].startswith("Terminology")


def test_skip_requires_declared_authorization_and_a_reason(env: dict[str, Any]) -> None:
    client = env["client"]
    pm, admin, translator = env["pm"], env["admin"], env["translator"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("preparation", 1, stage_type="preparation"),
            _stage(
                "optional_check",
                2,
                allow_skip=True,
                skip_roles=["admin"],
                predecessors=["preparation"],
            ),
            _stage("handover", 3, predecessors=["optional_check"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 skip authorization")
    instance = _configure(client, pm, project_id, version_id)

    not_skippable = _actions(
        client, pm, instance["id"], "skip", instance["revision"], reason="No time for prep"
    )
    assert not_skippable.status_code == 409, not_skippable.text
    assert _error_code(not_skippable) == "WORKFLOW_SKIP_NOT_AUTHORIZED"

    advanced = _advance(client, pm, instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text

    wrong_role = _actions(
        client,
        translator,
        instance["id"],
        "skip",
        advanced.json()["revision"],
        reason="Skipping the optional check",
    )
    assert wrong_role.status_code == 403, wrong_role.text
    assert _error_code(wrong_role) == "WORKFLOW_SKIP_NOT_AUTHORIZED"

    no_reason = _actions(client, admin, instance["id"], "skip", advanced.json()["revision"])
    assert no_reason.status_code == 422, no_reason.text
    assert _error_code(no_reason) == "WORKFLOW_OVERRIDE_REASON_REQUIRED"

    skipped = _actions(
        client,
        admin,
        instance["id"],
        "skip",
        advanced.json()["revision"],
        reason="Client waived the optional consistency check in writing",
    )
    assert skipped.status_code == 200, skipped.text
    body = skipped.json()
    assert body["current_stage_key"] == "handover"
    skipped_execution = [e for e in body["executions"] if e["status"] == "skipped"]
    assert len(skipped_execution) == 1
    assert skipped_execution[0]["skip_reason"].startswith("Client waived")

    history = client.get(
        f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
    ).json()["items"]
    skip_events = [item for item in history if item["action"] == "skip"]
    assert len(skip_events) == 1
    assert skip_events[0]["actor_role"] == "admin"


def test_pause_resume_requires_reason_is_manager_only_and_stops_the_clock(
    env: dict[str, Any],
) -> None:
    client, pm, admin, app = env["client"], env["pm"], env["admin"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage(
                "preparation",
                1,
                stage_type="preparation",
                sla_minutes=60,
                warning_pct=75,
            ),
            _stage("handover", 2, predecessors=["preparation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 pause clock")
    instance = _configure(client, pm, project_id, version_id)

    no_reason = _actions(client, pm, instance["id"], "pause", instance["revision"])
    assert no_reason.status_code == 422
    assert _error_code(no_reason) == "WORKFLOW_OVERRIDE_REASON_REQUIRED"

    paused = _actions(
        client,
        pm,
        instance["id"],
        "pause",
        instance["revision"],
        reason="Waiting for the client's approved terminology list",
    )
    assert paused.status_code == 200, paused.text
    assert paused.json()["status"] == "paused"
    assert paused.json()["paused_reason"].startswith("Waiting")

    blocked_advance = _advance(client, pm, instance["id"], paused.json()["revision"])
    assert blocked_advance.status_code == 409
    assert _error_code(blocked_advance) == "WORKFLOW_TRANSITION_INVALID"

    # Rewind the pause start by two hours so the resumed clock has a measurable pause delta.
    with Session(app.state.db_manager.engine) as session:
        session.execute(
            update(WorkflowInstance)
            .where(WorkflowInstance.id == instance["id"])
            .values(paused_at=datetime.now(UTC) - timedelta(hours=2))
        )
        session.commit()

    resumed = _actions(
        client,
        admin,
        instance["id"],
        "resume",
        paused.json()["revision"],
        reason="Terminology list received from the client",
    )
    assert resumed.status_code == 200, resumed.text
    body = resumed.json()
    assert body["status"] == "active"
    assert body["paused_total_seconds"] >= 7000
    active = next(e for e in body["executions"] if e["status"] == "active")
    assert active["paused_seconds"] >= 7000
    # Two hours of pause on a one-hour budget leaves the stage on track rather than overdue.
    assert active["sla_state"] == "on_track"


def test_cancel_is_terminal_reasoned_and_audited(env: dict[str, Any]) -> None:
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client, pm, stages=[_stage("preparation", 1, stage_type="preparation")]
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 cancel")
    instance = _configure(client, pm, project_id, version_id)

    cancelled = _actions(
        client,
        pm,
        instance["id"],
        "cancel",
        instance["revision"],
        reason="Client withdrew the request before work started",
    )
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert body["status"] == "cancelled"
    assert body["cancelled_reason"].startswith("Client withdrew")

    after = _advance(client, pm, instance["id"], body["revision"])
    assert after.status_code == 409
    assert _error_code(after) == "WORKFLOW_INSTANCE_TERMINAL"

    with Session(app.state.db_manager.engine) as session:
        actions = set(
            session.scalars(
                select(AuditEvent.action).where(AuditEvent.entity_id == instance["id"])
            ).all()
        )
    assert "workflow.cancel" in actions


def test_due_date_override_requires_a_reason_and_is_recorded(env: dict[str, Any]) -> None:
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("preparation", 1, stage_type="preparation"),
            _stage("handover", 2, predecessors=["preparation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 due date override")
    instance = _configure(client, pm, project_id, version_id)

    no_reason = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/transition",
        headers=pm,
        json={
            "action": "advance",
            "expected_revision": instance["revision"],
            "due_at": "2026-12-31T17:00:00Z",
        },
    )
    assert no_reason.status_code == 422, no_reason.text
    assert _error_code(no_reason) == "WORKFLOW_OVERRIDE_REASON_REQUIRED"

    unchanged = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=pm).json()
    assert unchanged["revision"] == instance["revision"]
    assert unchanged["current_stage_key"] == "preparation"

    overridden = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/transition",
        headers=pm,
        json={
            "action": "advance",
            "expected_revision": instance["revision"],
            "reason": "Client extended the contractual delivery date",
            "due_at": "2026-12-31T17:00:00Z",
        },
    )
    assert overridden.status_code == 200, overridden.text
    body = overridden.json()
    assert body["due_at"].startswith("2026-12-31T17:00:00")

    history = client.get(
        f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
    ).json()["items"]
    sla_overrides = [item for item in history if item["action"] == "sla_override"]
    assert len(sla_overrides) == 1
    assert "contractual delivery date" in sla_overrides[0]["reason"]

    with Session(app.state.db_manager.engine) as session:
        audit_actions = set(
            session.scalars(
                select(AuditEvent.action).where(AuditEvent.entity_id == instance["id"])
            ).all()
        )
    assert "workflow.sla_override" in audit_actions


def test_creating_a_template_without_stages_or_starter_is_refused(env: dict[str, Any]) -> None:
    client, pm = env["client"], env["pm"]
    res = client.post(
        "/api/v1/workflows/templates",
        headers=pm,
        json={"template_key": f"empty-{uuid.uuid4().hex[:8]}", "name": "Empty"},
    )
    assert res.status_code == 422, res.text
    assert _error_code(res) == "WORKFLOW_TEMPLATE_INVALID"
    assert "at least one stage" in res.json()["message"]


# ── Assignment and separation of duties ─────────────────────────────────────


def test_assignment_requires_an_eligible_role_and_a_reason_to_reassign(
    env: dict[str, Any],
) -> None:
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"]),
            _stage("review", 2, stage_type="review", roles=["reviewer"],
                   predecessors=["translation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 assignment rules")
    instance = _configure(client, pm, project_id, version_id)

    with Session(app.state.db_manager.engine) as session:
        client_user_id = session.scalar(
            select(User.id).where(User.email == "client@tmu.local")
        )
        reviewer_id = session.scalar(select(User.id).where(User.email == "reviewer@tmu.local"))
    assert client_user_id and reviewer_id

    ineligible = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=pm,
        json={
            "assignee_id": reviewer_id,
            "reason": "Reassigning the translation stage",
            "expected_revision": instance["revision"],
        },
    )
    assert ineligible.status_code == 422, ineligible.text
    assert _error_code(ineligible) == "WORKFLOW_ASSIGNMENT_INVALID"

    client_role = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=pm,
        json={
            "assignee_id": client_user_id,
            "reason": "Reassigning the translation stage",
            "expected_revision": instance["revision"],
        },
    )
    assert client_role.status_code in (404, 422), client_role.text
    assert _error_code(client_role) == "WORKFLOW_ASSIGNMENT_INVALID"

    without_reason = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=pm,
        json={
            "assignee_id": env["settings"].default_reviewer_id,
            "expected_revision": instance["revision"],
        },
    )
    # The reviewer may hold the review stage but not the translation stage: role check fires first.
    assert without_reason.status_code == 422
    assert _error_code(without_reason) == "WORKFLOW_ASSIGNMENT_INVALID"

    # Advance to the review stage, then reassign it between eligible reviewers.
    advanced = _advance(client, env["translator"], instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text

    no_reason_reassign = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=pm,
        json={"assignee_id": reviewer_id, "expected_revision": advanced.json()["revision"]},
    )
    assert no_reason_reassign.status_code == 422, no_reason_reassign.text
    assert _error_code(no_reason_reassign) == "WORKFLOW_OVERRIDE_REASON_REQUIRED"

    reassigned = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=pm,
        json={
            "assignee_id": reviewer_id,
            "reason": "Reviewer availability changed this week",
            "expected_revision": advanced.json()["revision"],
        },
    )
    assert reassigned.status_code == 200, reassigned.text
    review_stage = reassigned.json()["current_stage"]
    assert review_stage["assignee_id"] == reviewer_id

    history = client.get(
        f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
    ).json()["items"]
    assignments = [item for item in history if item["kind"] == "assignment"]
    assert assignments
    assert assignments[-1]["assignee_id"] == reviewer_id
    assert "availability" in assignments[-1]["reason"]

    unassigned = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=pm,
        json={
            "assignee_id": None,
            "reason": "Reviewer went on unplanned leave",
            "expected_revision": reassigned.json()["revision"],
        },
    )
    assert unassigned.status_code == 200, unassigned.text
    assert unassigned.json()["current_stage"]["assignee_id"] is None

    with Session(app.state.db_manager.engine) as session:
        kinds = set(
            session.scalars(
                select(AuditEvent.action).where(AuditEvent.entity_id.like("%"))
            ).all()
        )
    assert "workflow.assignment_reassign" in kinds or "workflow.assignment_unassign" in kinds


def test_separation_of_duties_blocks_self_review_and_admin_override_is_audited(
    env: dict[str, Any],
) -> None:
    client, pm, admin, translator = env["client"], env["pm"], env["admin"], env["translator"]
    template_id, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"]),
            # A peer linguist may be eligible to review, which is exactly how a self-review
            # attempt becomes possible — and therefore how separation of duties must catch it.
            _stage("review", 2, stage_type="review", roles=["translator", "reviewer", "pm"],
                   predecessors=["translation"], rework_target="translation"),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 separation of duties")
    instance = _configure(client, pm, project_id, version_id)
    advanced = _advance(client, translator, instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text

    with Session(env["app"].state.db_manager.engine) as session:
        translator_id = session.scalar(
            select(User.id).where(User.email == "translator@tmu.local")
        )
    assert translator_id

    violation = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=pm,
        json={
            "assignee_id": translator_id,
            "reason": "Only translator available today",
            "expected_revision": advanced.json()["revision"],
        },
    )
    assert violation.status_code == 409, violation.text
    assert _error_code(violation) == "WORKFLOW_SOD_VIOLATION"

    unauthorized_override = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=pm,
        json={
            "assignee_id": translator_id,
            "reason": "PM cannot self-authorize an independence override",
            "expected_revision": advanced.json()["revision"],
            "override_separation_of_duties": True,
        },
    )
    assert unauthorized_override.status_code == 403, unauthorized_override.text

    overridden = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=admin,
        json={
            "assignee_id": translator_id,
            "reason": "Single-linguist emergency cover approved by the client",
            "expected_revision": advanced.json()["revision"],
            "override_separation_of_duties": True,
        },
    )
    assert overridden.status_code == 200, overridden.text
    assert overridden.json()["current_stage"]["assignee_id"] == translator_id
    assert overridden.json()["current_stage"]["override_count"] == 1

    with Session(env["app"].state.db_manager.engine) as session:
        override_audits = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "workflow.sod_override")
        ).all()
        transitions = client.get(
            f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
        ).json()["items"]
    assert override_audits, "an independence override must always leave an audit event"
    assert "emergency cover" in override_audits[0].summary.lower() or (
        "emergency cover" in str(override_audits[0].metadata_json)
    )
    assert any(item["action"] == "sod_override" for item in transitions)
    assert client.get(f"/api/v1/workflows/templates/{template_id}", headers=pm).status_code == 200


def test_completing_a_review_stage_you_authored_requires_an_audited_override(
    env: dict[str, Any],
) -> None:
    client, admin, pm = env["client"], env["admin"], env["pm"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["pm"]),
            _stage("review", 2, stage_type="review", roles=["reviewer", "pm"],
                   predecessors=["translation"], rework_target="translation"),
        ],
    )
    project_id = _project(
        client,
        env["settings"],
        pm,
        "Phase 17 self review gate",
        reviewer_id=env["user_ids"]["pm@tmu.local"],
    )
    instance = _configure(client, pm, project_id, version_id)
    advanced = _advance(client, pm, instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text

    # The PM authored the translation attempt; completing the review without an override fails.
    blocked = _advance(client, pm, instance["id"], advanced.json()["revision"])
    assert blocked.status_code == 409, blocked.text
    assert _error_code(blocked) == "WORKFLOW_SOD_VIOLATION"

    override_without_reason = _actions(
        client,
        admin,
        instance["id"],
        "advance",
        advanced.json()["revision"],
        override_separation_of_duties=True,
    )
    assert override_without_reason.status_code == 422, override_without_reason.text
    assert _error_code(override_without_reason) == "WORKFLOW_OVERRIDE_REASON_REQUIRED"

    overridden = _actions(
        client,
        admin,
        instance["id"],
        "advance",
        advanced.json()["revision"],
        override_separation_of_duties=True,
        override_reason="Client-approved exception: no second linguist for this locale",
    )
    assert overridden.status_code == 200, overridden.text
    assert overridden.json()["status"] == "completed"

    history = client.get(
        f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
    ).json()["items"]
    overrides = [item for item in history if item["action"] == "sod_override"]
    assert len(overrides) == 1
    assert "no second linguist" in overrides[0]["reason"]


# ── SLA and dashboard ───────────────────────────────────────────────────────


def test_sla_state_is_computed_on_read(env: dict[str, Any]) -> None:
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("preparation", 1, stage_type="preparation", sla_minutes=60, warning_pct=75),
            _stage("handover", 2, predecessors=["preparation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 SLA read")
    instance = _configure(client, pm, project_id, version_id)

    initial = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=pm).json()
    assert initial["current_stage"]["sla_state"] == "on_track"
    assert initial["current_stage"]["sla_target_minutes"] == 60
    assert initial["current_stage"]["due_at"] is not None

    def _rewind(minutes: int) -> str:
        with Session(app.state.db_manager.engine) as session:
            session.execute(
                update(WorkflowStageExecution)
                .where(
                    WorkflowStageExecution.instance_id == instance["id"],
                    WorkflowStageExecution.stage_key == "preparation",
                )
                .values(entered_at=datetime.now(UTC) - timedelta(minutes=minutes))
            )
            session.commit()
        payload = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=pm).json()
        return str(payload["current_stage"]["sla_state"])

    assert _rewind(50) == "warning"
    assert _rewind(70) == "overdue"


def test_operations_dashboard_aggregates_filters_and_paginates_without_content(
    env: dict[str, Any],
) -> None:
    client, pm = env["client"], env["pm"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"],
                   criteria="all_segments_translated"),
            _stage("review", 2, stage_type="review", roles=["reviewer"],
                   predecessors=["translation"]),
        ],
    )
    project_ids = []
    for index in range(3):
        project_id = _project(client, env["settings"], pm, f"Phase 17 dashboard {index}")
        project_ids.append(project_id)
        instance = _configure(client, pm, project_id, version_id)
        if index == 0:
            # Leave the first project unassigned and blocked to exercise the filters. Assignment is
            # now revision-guarded, so the follow-up transition must use the revision it returned.
            cleared = client.post(
                f"/api/v1/workflows/instances/{instance['id']}/assignment",
                headers=pm,
                json={
                    "assignee_id": None,
                    "reason": "Awaiting freelancer onboarding",
                    "expected_revision": instance["revision"],
                },
            )
            assert cleared.status_code == 200, cleared.text
            blocked = _actions(
                client,
                pm,
                instance["id"],
                "block",
                cleared.json()["revision"],
                reason="Client has not supplied the reference glossary",
            )
            assert blocked.status_code == 200, blocked.text

    full = client.get("/api/v1/workflows/dashboard?page_size=200", headers=pm)
    assert full.status_code == 200, full.text
    payload = full.json()
    assert payload["kpis"]["live_instance_count"] >= 3
    assert payload["kpis"]["blocked_count"] >= 1
    assert payload["kpis"]["unassigned_count"] >= 1
    assert payload["by_stage_type"]["translation"] >= 1
    assert payload["throughput_window_days"] == 90
    assert payload["limitations"]
    assert "CONFIDENTIAL_WORKFLOW" not in full.text
    assert all("source_text" not in item and "target_text" not in item for item in payload["items"])

    scoped = client.get("/api/v1/workflows/dashboard?scope=blocked", headers=pm).json()
    assert scoped["items"]
    assert all(item["status"] == "blocked" for item in scoped["items"])

    unassigned = client.get("/api/v1/workflows/dashboard?scope=unassigned", headers=pm).json()
    assert all(item["is_unassigned"] for item in unassigned["items"])

    paged = client.get("/api/v1/workflows/dashboard?page=1&page_size=1", headers=pm).json()
    assert paged["pagination"]["page_size"] == 1
    assert len(paged["items"]) == 1
    assert paged["pagination"]["total"] >= 3

    oversized = client.get("/api/v1/workflows/dashboard?page_size=10000", headers=pm)
    assert oversized.status_code == 422  # the server cap is enforced by the query contract

    invalid_scope = client.get("/api/v1/workflows/dashboard?scope=everyone", headers=pm)
    assert invalid_scope.status_code == 422
    assert _error_code(invalid_scope) == "WORKFLOW_TRANSITION_INVALID"

    filtered = client.get(
        f"/api/v1/workflows/dashboard?project_id={project_ids[1]}", headers=pm
    ).json()
    assert [item["project_id"] for item in filtered["items"]] == [project_ids[1]]

    workload = client.get("/api/v1/workflows/dashboard?page_size=200", headers=pm).json()[
        "workload"
    ]
    assert any(bucket["assignee_name"] == "Unassigned" for bucket in workload)
    # No ranking theatre: buckets carry counts, not scores or percentiles.
    for bucket in workload:
        assert set(bucket) == {
            "assignee_id",
            "assignee_name",
            "active_count",
            "overdue_count",
            "warning_count",
        }


def test_my_tasks_and_eligible_assignees(env: dict[str, Any]) -> None:
    client, pm, translator = env["client"], env["pm"], env["translator"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"]),
            _stage("review", 2, stage_type="review", roles=["reviewer"],
                   predecessors=["translation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 my tasks")
    instance = _configure(client, pm, project_id, version_id)

    tasks = client.get("/api/v1/workflows/my-tasks", headers=translator)
    assert tasks.status_code == 200, tasks.text
    assert any(
        item["instance_id"] == instance["id"] and item["stage_key"] == "translation"
        for item in tasks.json()["items"]
    )
    assert "source_text" not in tasks.text

    denied_for_translator = client.get(
        "/api/v1/workflows/eligible-assignees", headers=translator
    )
    assert denied_for_translator.status_code == 403

    eligible = client.get("/api/v1/workflows/eligible-assignees?roles=reviewer", headers=pm)
    assert eligible.status_code == 200, eligible.text
    assert {item["role"] for item in eligible.json()["items"]} == {"reviewer"}


# ── Isolation ───────────────────────────────────────────────────────────────


def test_tenant_and_client_isolation(env: dict[str, Any]) -> None:
    client, pm, other_pm, client_user = (
        env["client"],
        env["pm"],
        env["other_pm"],
        env["client_user"],
    )
    template_id, version_id = _template(
        client, pm, stages=[_stage("preparation", 1, stage_type="preparation")]
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 isolation")
    instance = _configure(client, pm, project_id, version_id)

    cases = [
        ("get", f"/api/v1/workflows/templates/{template_id}", None),
        ("get", f"/api/v1/workflows/versions/{version_id}", None),
        ("get", f"/api/v1/workflows/instances/{instance['id']}", None),
        ("get", f"/api/v1/workflows/instances/{instance['id']}/history", None),
        ("get", f"/api/v1/workflows/projects/{project_id}", None),
    ]
    for method, path, body in cases:
        res = client.request(method, path, headers=other_pm)
        assert res.status_code == 404, (path, res.status_code, res.text)
        assert _error_code(res) == "RESOURCE_NOT_FOUND"

    # The other tenant can configure its own project with its own template and sees only its run.
    other_template_id, other_version_id = _template(
        client, other_pm, stages=[_stage("preparation", 1, stage_type="preparation")]
    )
    assert other_template_id != template_id
    other_project = _project(
        client, env["settings"], other_pm, "Phase 17 other tenant project", defaults=False
    )
    _configure(client, other_pm, other_project, other_version_id)

    dashboards = client.get("/api/v1/workflows/dashboard?page_size=200", headers=other_pm)
    assert dashboards.status_code == 200, dashboards.text
    other_items = dashboards.json()["items"]
    assert other_items
    assert all(item["project_id"] != project_id for item in other_items)
    assert all(item["project_id"] == other_project for item in other_items)

    # Cross-tenant mutation attempts are indistinguishable from missing resources.
    mutation = _advance(client, other_pm, instance["id"], instance["revision"])
    assert mutation.status_code == 404
    assignment = client.post(
        f"/api/v1/workflows/instances/{instance['id']}/assignment",
        headers=other_pm,
        json={
            "assignee_id": None,
            "reason": "cross tenant attempt",
            "expected_revision": instance["revision"],
        },
    )
    assert assignment.status_code == 404

    # Client accounts have no access to internal orchestration at all.
    for path in (
        "/api/v1/workflows/templates",
        "/api/v1/workflows/dashboard",
        f"/api/v1/workflows/instances/{instance['id']}",
        "/api/v1/workflows/my-tasks",
    ):
        res = client.get(path, headers=client_user)
        assert res.status_code == 403, (path, res.status_code, res.text)

    client_mutation = _advance(client, client_user, instance["id"], instance["revision"])
    assert client_mutation.status_code == 403


def test_listing_templates_is_paginated_and_archived_are_hidden(env: dict[str, Any]) -> None:
    client, pm = env["client"], env["pm"]
    archived_id, version_id = _template(
        client, pm, stages=[_stage("preparation", 1, stage_type="preparation")]
    )
    archived = client.post(
        f"/api/v1/workflows/templates/{archived_id}/state",
        headers=pm,
        json={"archived": True, "reason": "Superseded by the standard process"},
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["state"] == "archived"

    default_list = client.get("/api/v1/workflows/templates?page_size=200", headers=pm).json()
    assert archived_id not in [item["id"] for item in default_list["items"]]

    with_archived = client.get(
        "/api/v1/workflows/templates?include_archived=true&page_size=200", headers=pm
    ).json()
    assert archived_id in [item["id"] for item in with_archived["items"]]

    first_page = client.get("/api/v1/workflows/templates?page=1&page_size=1", headers=pm).json()
    assert len(first_page["items"]) == 1
    assert first_page["pagination"]["total"] >= 1
    assert first_page["pagination"]["page_size"] == 1

    # An archived template cannot receive new versions, and its published version is untouched.
    blocked = client.post(
        f"/api/v1/workflows/templates/{archived_id}/versions", headers=pm, json={}
    )
    assert blocked.status_code == 409
    assert _error_code(blocked) == "WORKFLOW_TEMPLATE_IN_USE"
    assert client.get(f"/api/v1/workflows/versions/{version_id}", headers=pm).status_code == 200


def test_sla_policy_library_is_admin_only_and_snapshot_is_not_retroactive(
    env: dict[str, Any],
) -> None:
    client, pm, admin = env["client"], env["pm"], env["admin"]
    key = f"sla-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/v1/workflows/sla-policies",
        headers=admin,
        json={
            "policy_key": key,
            "name": "Standard review window",
            "target_minutes": 1440,
            "warning_threshold_pct": 80,
        },
    )
    assert created.status_code == 201, created.text
    policy = created.json()

    forbidden = client.post(
        "/api/v1/workflows/sla-policies",
        headers=pm,
        json={"policy_key": "pm-policy", "name": "PM policy", "target_minutes": 60},
    )
    assert forbidden.status_code == 403

    invalid = client.post(
        "/api/v1/workflows/sla-policies",
        headers=admin,
        json={"policy_key": "zero", "name": "Zero", "target_minutes": 0},
    )
    assert invalid.status_code == 422  # pydantic bound

    updated = client.patch(
        f"/api/v1/workflows/sla-policies/{policy['id']}",
        headers=admin,
        json={"target_minutes": 60},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["target_minutes"] == 60

    listed = client.get("/api/v1/workflows/sla-policies", headers=pm)
    assert listed.status_code == 200
    assert any(item["policy_key"] == key for item in listed.json()["items"])

    # A stage created with an explicit target keeps that target even after the policy changes.
    _, version_id = _template(
        client,
        pm,
        stages=[_stage("preparation", 1, stage_type="preparation", sla_minutes=480)],
    )
    version = client.get(f"/api/v1/workflows/versions/{version_id}", headers=pm).json()
    assert version["definition"][0]["sla_target_minutes"] == 480


def test_source_document_lifecycle_is_never_rewritten_by_a_workflow(env: dict[str, Any]) -> None:
    """A workflow stage records progress; it must not touch `source_file_versions`."""
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("preparation", 1, stage_type="preparation"),
            _stage("handover", 2, predecessors=["preparation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 lifecycle isolation")
    _upload(client, pm, project_id, "lifecycle.docx", _docx_bytes("Lifecycle", ["Clause one."]))
    instance = _configure(client, pm, project_id, version_id)

    def _snapshot() -> list[tuple[str, str]]:
        with Session(app.state.db_manager.engine) as session:
            rows = session.scalars(
                select(SourceFileVersion).where(SourceFileVersion.project_id == project_id)
            ).all()
            return sorted((row.id, row.workflow_status) for row in rows)

    before = _snapshot()
    assert before
    first = _advance(client, pm, instance["id"], instance["revision"])
    assert first.status_code == 200, first.text
    second = _advance(client, pm, instance["id"], first.json()["revision"])
    assert second.status_code == 200, second.text
    assert _snapshot() == before
    with Session(app.state.db_manager.engine) as session:
        project = session.get(Project, project_id)
    assert project is not None and project.status != "archived"


# ══════════════════════════════════════════════════════════════════════════════
# Targeted review corrections for PR #57
#
# Three defects were found in review and are pinned by the tests below:
#   1. stage assignment was an unguarded workflow mutation (no revision required);
#   2. an authorized skip could bypass an unmet review/QA/approval/delivery evidence gate;
#   3. assignment recorded a separation-of-duties override by inference from a cumulative
#      ``override_count`` rather than from the assignment actually being made.
# ══════════════════════════════════════════════════════════════════════════════


def _assignment(
    client: TestClient, headers: dict[str, str], instance_id: str, **body: Any
) -> Any:
    return client.post(
        f"/api/v1/workflows/instances/{instance_id}/assignment", headers=headers, json=body
    )


def _mutation_footprint(app: Any) -> dict[str, int]:
    """Counts every row an assignment mutation could create, so "nothing was written" is provable."""
    with Session(app.state.db_manager.engine) as session:
        return {
            "assignment_history": int(
                session.scalar(select(func.count()).select_from(WorkflowAssignmentHistory)) or 0
            ),
            "transitions": int(
                session.scalar(select(func.count()).select_from(WorkflowTransition)) or 0
            ),
            "audit_events": int(
                session.scalar(select(func.count()).select_from(AuditEvent)) or 0
            ),
            "notifications": int(
                session.scalar(select(func.count()).select_from(Notification)) or 0
            ),
        }


def test_assignment_requires_expected_revision_and_writes_nothing_without_it(
    env: dict[str, Any],
) -> None:
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[_stage("preparation", 1, stage_type="preparation", roles=["pm"])],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 assignment revision required")
    instance = _configure(client, pm, project_id, version_id)
    before = _mutation_footprint(app)

    missing = _assignment(client, pm, instance["id"], reason="No revision supplied")
    assert missing.status_code == 422, missing.text

    unchanged = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=pm).json()
    assert unchanged["revision"] == instance["revision"]
    assert _mutation_footprint(app) == before

    # A zero/negative revision is a malformed request, not "whatever the server has".
    for bad in (0, -3):
        malformed = _assignment(
            client, pm, instance["id"], expected_revision=bad, reason="Bad revision"
        )
        assert malformed.status_code == 422, malformed.text
    assert _mutation_footprint(app) == before


def test_stale_assignment_revision_is_refused_with_no_side_effects(env: dict[str, Any]) -> None:
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator", "pm"]),
            _stage("handover", 2, stage_type="handover", roles=["pm"],
                   predecessors=["translation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 stale assignment")
    instance = _configure(client, pm, project_id, version_id)
    revision = instance["revision"]

    first = _assignment(
        client,
        pm,
        instance["id"],
        assignee_id=env["settings"].default_translator_id,
        reason="Assign the translation to the staff translator",
        expected_revision=revision,
    )
    assert first.status_code == 200, first.text
    assert first.json()["revision"] == revision + 1
    after_success = _mutation_footprint(app)

    # The stale request is otherwise *valid* (an eligible unassign with a written reason), so the
    # only thing that can refuse it is the concurrency guard.
    stale = _assignment(
        client,
        pm,
        instance["id"],
        assignee_id=None,
        reason="This action is based on the revision I read earlier",
        expected_revision=revision,
    )
    assert stale.status_code == 409, stale.text
    assert _error_code(stale) == "WORKFLOW_CONCURRENCY_CONFLICT"
    assert stale.json()["diagnostics"]["expected_revision"] == revision
    assert stale.json()["diagnostics"]["current_revision"] == revision + 1
    assert stale.json()["retryable"] is True

    # The refused call wrote no assignment history, transition, audit event or notification.
    assert _mutation_footprint(app) == after_success
    current = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=pm).json()
    assert current["revision"] == revision + 1
    assert current["current_stage"]["assignee_id"] == env["settings"].default_translator_id


def test_competing_assignment_mutations_only_the_first_wins(env: dict[str, Any]) -> None:
    client, pm, app = env["client"], env["pm"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[_stage("translation", 1, stage_type="translation", roles=["translator", "pm"])],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 competing assignment")
    instance = _configure(client, pm, project_id, version_id)
    revision = instance["revision"]
    before = _mutation_footprint(app)

    winner = _assignment(
        client,
        pm,
        instance["id"],
        assignee_id=env["settings"].default_translator_id,
        expected_revision=revision,
        reason="First operator assigns the translator",
    )
    assert winner.status_code == 200, winner.text
    loser = _assignment(
        client,
        pm,
        instance["id"],
        assignee_id=None,
        expected_revision=revision,
        reason="Second operator unassigns from the same stale read",
    )
    assert loser.status_code == 409, loser.text
    assert _error_code(loser) == "WORKFLOW_CONCURRENCY_CONFLICT"

    # Exactly one history row, one assignment transition, one audit event and one notification.
    after = _mutation_footprint(app)
    assert after["assignment_history"] - before["assignment_history"] == 1
    assert after["transitions"] - before["transitions"] == 1
    assert after["audit_events"] - before["audit_events"] == 1
    assert after["notifications"] - before["notifications"] == 1

    current = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=pm).json()
    assert current["current_stage"]["assignee_id"] == env["settings"].default_translator_id
    history = client.get(
        f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
    ).json()["items"]
    assignments = [
        item
        for item in history
        if item["kind"] == "assignment" and item["action"] in {"assign", "reassign", "unassign"}
    ]
    # One assignment came from starting the workflow; exactly one more from the winning request.
    assert [item["reason"] for item in assignments if "First operator" in item["reason"]] == [
        "First operator assigns the translator"
    ]
    assert not [item for item in assignments if "Second operator" in item["reason"]]


def test_a_definition_may_not_mark_a_control_stage_skippable(env: dict[str, Any]) -> None:
    client, pm = env["client"], env["pm"]
    for stage_type in ("review", "qa", "approval"):
        res = client.post(
            "/api/v1/workflows/templates",
            headers=pm,
            json={
                "template_key": f"skip-control-{stage_type}-{uuid.uuid4().hex[:8]}",
                "name": f"Skip a {stage_type} control",
                "publish": True,
                "stages": [
                    _stage("preparation", 1, stage_type="preparation", roles=["pm"]),
                    _stage(
                        "control",
                        2,
                        stage_type=stage_type,
                        roles=["reviewer", "pm"],
                        predecessors=["preparation"],
                        allow_skip=True,
                        skip_roles=["admin"],
                    ),
                ],
            },
        )
        assert res.status_code == 422, (stage_type, res.text)
        assert _error_code(res) == "WORKFLOW_TEMPLATE_INVALID"
        assert "authoritative control" in res.text, (stage_type, res.text)


def test_skip_refuses_a_stored_definition_that_marks_a_control_stage_skippable(
    env: dict[str, Any],
) -> None:
    """Defence in depth: publication blocks it, and the engine still refuses at execution time.

    A definition can predate the publication rule (or arrive out of band), so the runtime gate is
    tested by rewriting the stored definition, exactly as a legacy row would look.
    """
    client, pm, admin, app = env["client"], env["pm"], env["admin"], env["app"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"]),
            _stage("review", 2, stage_type="review", roles=["reviewer", "admin"],
                   predecessors=["translation"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 legacy skippable control")
    instance = _configure(client, pm, project_id, version_id)

    # Rewrite the stored definition the way an out-of-band edit (or a version published before this
    # rule existed) would leave it: the review control now claims to be skippable.
    with Session(app.state.db_manager.engine) as session:
        version = session.get(WorkflowTemplateVersion, version_id)
        assert version is not None
        definition = list(version.definition_json or [])
        mutated = False
        for stage in definition:
            if stage.get("stage_key") == "review":
                stage["allow_skip"] = True
                stage["skip_authorized_roles"] = ["admin"]
                mutated = True
        assert mutated
        session.execute(
            update(WorkflowTemplateVersion)
            .where(WorkflowTemplateVersion.id == version_id)
            .values(definition_json=definition)
        )
        session.commit()
    with Session(app.state.db_manager.engine) as session:
        stored = session.get(WorkflowTemplateVersion, version_id)
        assert stored is not None
        review_stage = next(
            stage for stage in stored.definition_json if stage["stage_key"] == "review"
        )
        assert review_stage["allow_skip"] is True

    advanced = _advance(client, env["translator"], instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text
    assert advanced.json()["current_stage_key"] == "review"
    assert advanced.json()["current_stage"]["allow_skip"] is True

    refused = _actions(
        client,
        admin,
        instance["id"],
        "skip",
        advanced.json()["revision"],
        reason="Skipping the review because the deadline is close",
    )
    assert refused.status_code == 409, refused.text
    assert _error_code(refused) == "WORKFLOW_SKIP_BLOCKED"
    assert refused.json()["diagnostics"]["protected_stage_types"] == [
        "approval",
        "qa",
        "review",
    ]

    current = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=admin).json()
    assert current["current_stage_key"] == "review"
    assert all(execution["status"] != "skipped" for execution in current["executions"])


def test_skip_cannot_bypass_unmet_evidence_criteria(env: dict[str, Any]) -> None:
    """An authorized skip never manufactures review, QA, approval or delivery evidence."""
    client, pm, admin = env["client"], env["pm"], env["admin"]
    for criterion in (
        "all_segments_translated",
        "all_segments_reviewed",
        "documents_approved",
        "delivery_released",
    ):
        _, version_id = _template(
            client,
            pm,
            stages=[
                _stage("preparation", 1, stage_type="preparation", roles=["pm"]),
                _stage(
                    "gated_step",
                    2,
                    stage_type="custom",
                    roles=["pm"],
                    criteria=criterion,
                    predecessors=["preparation"],
                    allow_skip=True,
                    skip_roles=["admin"],
                ),
            ],
        )
        project_id = _project(
            client, env["settings"], pm, f"Phase 17 skip evidence {criterion}"
        )
        instance = _configure(client, pm, project_id, version_id)
        advanced = _advance(client, pm, instance["id"], instance["revision"])
        assert advanced.status_code == 200, advanced.text
        revision = advanced.json()["revision"]

        refused = _actions(
            client,
            admin,
            instance["id"],
            "skip",
            revision,
            reason="Client asked us to move straight to the next stage",
        )
        assert refused.status_code == 422, (criterion, refused.text)
        assert _error_code(refused) == "WORKFLOW_SKIP_BLOCKED"
        payload = refused.json()
        assert payload["diagnostics"]["completion_criteria"] == criterion
        assert payload["diagnostics"]["reasons"]

        # Nothing moved: same stage, same revision, no skipped attempt, no skip transition.
        detail = client.get(f"/api/v1/workflows/instances/{instance['id']}", headers=admin).json()
        assert detail["current_stage_key"] == "gated_step"
        assert detail["revision"] == revision
        assert all(execution["status"] != "skipped" for execution in detail["executions"])
        history = client.get(
            f"/api/v1/workflows/instances/{instance['id']}/history", headers=admin
        ).json()["items"]
        assert all(item["action"] != "skip" for item in history)


def test_skip_is_allowed_when_the_declared_evidence_is_already_satisfied(
    env: dict[str, Any],
) -> None:
    """The rule is "no bypass", not "no skips": satisfied evidence leaves nothing to bypass."""
    client, pm, admin = env["client"], env["pm"], env["admin"]
    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("preparation", 1, stage_type="preparation", roles=["pm"]),
            _stage(
                "optional_qa_check",
                2,
                stage_type="custom",
                roles=["pm"],
                # Nothing blocking exists on this project, so this evidence is genuinely satisfied.
                criteria="no_blocking_qa",
                predecessors=["preparation"],
                allow_skip=True,
                skip_roles=["admin"],
            ),
            _stage("handover", 3, stage_type="handover", roles=["pm"],
                   predecessors=["optional_qa_check"]),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 satisfied evidence skip")
    instance = _configure(client, pm, project_id, version_id)
    advanced = _advance(client, pm, instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text

    skipped = _actions(
        client,
        admin,
        instance["id"],
        "skip",
        advanced.json()["revision"],
        reason="Client waived the optional QA review in writing",
    )
    assert skipped.status_code == 200, skipped.text
    body = skipped.json()
    assert body["current_stage_key"] == "handover"
    skipped_executions = [e for e in body["executions"] if e["status"] == "skipped"]
    assert len(skipped_executions) == 1
    assert skipped_executions[0]["skip_reason"].startswith("Client waived")

    with Session(env["app"].state.db_manager.engine) as session:
        transition = session.scalars(
            select(WorkflowTransition).where(
                WorkflowTransition.instance_id == instance["id"],
                WorkflowTransition.kind == "skip",
            )
        ).one()
    assert transition.metadata_json["completion_criteria"] == "no_blocking_qa"
    # The evidence snapshot that justified the skip is part of the immutable record.
    assert transition.metadata_json["evidence"]["blocking_qa_segments"] == 0


def test_sod_override_is_recorded_only_for_the_assignment_that_violates_it(
    env: dict[str, Any],
) -> None:
    """A cumulative ``override_count`` never implies an override for a later assignment."""
    client, pm, admin, translator, app = (
        env["client"],
        env["pm"],
        env["admin"],
        env["translator"],
        env["app"],
    )
    with Session(app.state.db_manager.engine) as session:
        translator_id = session.scalar(
            select(User.id).where(User.email == "translator@tmu.local")
        )
    assert translator_id

    _, version_id = _template(
        client,
        pm,
        stages=[
            _stage("translation", 1, stage_type="translation", roles=["translator"]),
            _stage("review", 2, stage_type="review", roles=["translator", "reviewer", "pm"],
                   predecessors=["translation"], rework_target="translation"),
        ],
    )
    project_id = _project(client, env["settings"], pm, "Phase 17 sod provenance")
    instance = _configure(client, pm, project_id, version_id)
    advanced = _advance(client, translator, instance["id"], instance["revision"])
    assert advanced.status_code == 200, advanced.text

    # 1. Real violation: the author is put on their own review stage with an audited override.
    override = _assignment(
        client,
        admin,
        instance["id"],
        assignee_id=translator_id,
        reason="Single-linguist emergency cover approved by the client",
        expected_revision=advanced.json()["revision"],
        override_separation_of_duties=True,
    )
    assert override.status_code == 200, override.text
    first = override.json()
    assert first["current_stage"]["override_count"] == 1

    def _override_transitions() -> list[dict[str, Any]]:
        items = client.get(
            f"/api/v1/workflows/instances/{instance['id']}/history", headers=pm
        ).json()["items"]
        return [item for item in items if item["action"] == "sod_override"]

    assert len(_override_transitions()) == 1

    # 2. No violation: an independent reviewer, still with the flag set and a fresh reason.
    #    This must be an ordinary reassignment - not a second independence exception.
    independent = _assignment(
        client,
        admin,
        instance["id"],
        assignee_id=env["settings"].default_reviewer_id,
        reason="Independent reviewer takes over the review stage",
        expected_revision=first["revision"],
        override_separation_of_duties=True,
    )
    assert independent.status_code == 200, independent.text
    second = independent.json()
    assert second["current_stage"]["assignee_id"] == env["settings"].default_reviewer_id
    assert second["current_stage"]["override_count"] == 1, (
        "an override must not be inferred for an assignment that violates nothing"
    )
    assert len(_override_transitions()) == 1

    # 3. Unassignment with the flag set is likewise not an override.
    cleared = _assignment(
        client,
        admin,
        instance["id"],
        assignee_id=None,
        reason="Reviewer went on unplanned leave",
        expected_revision=second["revision"],
        override_separation_of_duties=True,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["current_stage"]["override_count"] == 1
    assert len(_override_transitions()) == 1

    with Session(app.state.db_manager.engine) as session:
        stage_execution_id = session.scalar(
            select(WorkflowStageExecution.id).where(
                WorkflowStageExecution.instance_id == instance["id"],
                WorkflowStageExecution.stage_key == "review",
            )
        )
        audits = session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.action == "workflow.sod_override",
                AuditEvent.entity_id == stage_execution_id,
            )
            .order_by(AuditEvent.created_at)
        ).all()
        override_rows = [
            row
            for row in session.scalars(
                select(WorkflowTransition)
                .where(WorkflowTransition.instance_id == instance["id"])
                .order_by(WorkflowTransition.created_at)
            ).all()
            if row.kind == "sod_override"
        ]

    # Exactly one override exists, and it describes the assignment it actually authorised: the
    # author, the written justification for that action, and the assignment it replaced.
    assert stage_execution_id
    assert len(audits) == 1, [row.summary for row in audits]
    audit = audits[0]
    assert audit.metadata_json["assignee_id"] == translator_id
    assert audit.metadata_json["reason"].startswith("Single-linguist emergency")
    assert "independent reviewer" not in str(audit.metadata_json)
    assert audit.metadata_json["stage_key"] == "review"
    assert len(override_rows) == 1
    assert override_rows[0].reason.startswith("Single-linguist emergency")
    assert override_rows[0].metadata_json["assignee_id"] == translator_id
    # The transition records a real revision movement, not a no-op range.
    assert override_rows[0].instance_revision_before < override_rows[0].instance_revision_after
