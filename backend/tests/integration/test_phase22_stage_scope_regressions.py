"""Phase 22 review corrections, round 3 — a stage belongs to the person it is assigned to.

The previous correction scoped delivery and escalation data to the actor's *projects*. Independent review
found that this is still too wide for workflow facts, and it is right: a project is worked by several people.
One instance runs per project, and its stages are handed to different assignees — a translation stage to a
translator, an independent-review stage to a reviewer, a QA stage to whoever was named. Holding one document
in the project therefore says nothing about whether a given stage is the actor's work.

Two consequences are tested here, and they need a fixture the earlier suites could not provide: **two
contributors in the same project**, with different documents *and* different stage assignments. A
cross-project fixture cannot fail on this bug, because the leak is confined to the participants of one
project who are not the assignee of the stage in question.

* `sla_compliance` and the `sla_compliance` drill-down must report only the caller's own stages: their count,
  their overdue and breached figures, their completion percentage.
* `blockers` must not disclose a blocked instance id, a blocked reason, or a colleague's overdue stage keys
  merely because the caller holds a document in the same project.
* The delivery sections must not describe a package in terms of documents the caller cannot read. A
  multi-document bundle is the boundary case: the caller may see that the package exists (they are part of
  it) but not how many documents or words belong to the rest of it.

The rule the service now applies is `WorkflowStageExecution.assignee_id`, which is the same column the
workflow surface uses to decide whether an actor may see an instance at all
(`workflow_service._can_view_instance`, `get_project_workflow`). The tests below drive that column through the
real public API wherever possible — the platform's own auto-assignment and re-assignment endpoints — and write
it directly only where the production path would require an activated scheduler (SLA escalation rows), with the
reason stated at the helper.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from app.config import Settings
from app.db.models import (
    DeliveryPackage,
    DocumentModel,
    EscalationPolicy,
    EscalationPolicyVersion,
    SlaEscalationEvent,
    SourceFileVersion,
    User,
    WorkflowInstance,
    WorkflowStageExecution,
    WorkflowTemplateVersion,
)
from app.domain.workflow_definition import stages_from_payload
from app.main import create_app
from app.security.auth import hash_password
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "Phase22StageScope!2026"
REPORTS = "/api/v1/reports"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
#: Two contributors who share a project. `reviewer`/`translator` are the tenant defaults; `_B` are extra users
#: who are *not* project defaults, so their access is only ever explicit assignment.
REVIEWER_A = "reviewer@tmu.local"
TRANSLATOR_A = "translator@tmu.local"
REVIEWER_B = "stage-reviewer-b@tmu.local"
TRANSLATOR_B = "stage-translator-b@tmu.local"


def _settings(tmp_path: Path, name: str) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{name}",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://cat.example.org",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url="https://cat.example.org",
    )


def _docx_bytes() -> bytes:
    doc = PythonDocx()
    doc.add_heading("Stage Scope Evidence", level=1)
    doc.add_paragraph("The Contractor shall deliver the report within thirty days.")
    doc.add_paragraph("Payment is subject to ministerial approval.")
    buf = __import__("io").BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture()
def env(tmp_path: Path) -> Iterator[dict[str, Any]]:
    settings = _settings(tmp_path, "phase22_stage_scope.db")
    app = create_app(settings)
    with TestClient(app) as client:
        engine = app.state.db_manager.engine
        with Session(engine) as session:
            org_id = session.scalar(select(User.organisation_id).where(User.email == "admin@tmu.local"))
            for email, role in ((REVIEWER_B, "reviewer"), (TRANSLATOR_B, "translator")):
                session.add(
                    User(
                        organisation_id=org_id,
                        email=email,
                        display_name=email.split("@")[0].replace("-", " ").title(),
                        role=role,
                        password_hash=hash_password(PASSWORD),
                        is_active=True,
                    )
                )
            session.commit()

        cache: dict[str, dict[str, str]] = {}

        def headers_for(role: str) -> dict[str, str]:
            if role not in cache:
                cache[role] = _login(client, role if "@" in role else f"{role}@tmu.local")
            return cache[role]

        yield {
            "client": client,
            "engine": engine,
            "settings": settings,
            "headers": headers_for,
            "org_id": org_id,
        }


# ── Helpers ─────────────────────────────────────────────────────────────────
def _user_id(env: dict[str, Any], email: str) -> str:
    with Session(env["engine"]) as session:
        value = session.scalar(select(User.id).where(User.email == email))
        assert value is not None, f"no user {email}"
        return str(value)


def _project(env: dict[str, Any]) -> str:
    """One project, with no default translator/reviewer so assignment is only ever explicit."""
    res = env["client"].post(
        "/api/v1/projects",
        headers=env["headers"]("pm"),
        json={
            "name": f"Shared {uuid.uuid4().hex[:6]}",
            "client_name": "Ministry of Shared Work",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _document(env: dict[str, Any], project_id: str, filename: str) -> str:
    res = env["client"].post(
        f"/api/v1/projects/{project_id}/documents",
        headers=env["headers"]("pm"),
        files={"file": (filename, _docx_bytes(), DOCX)},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _assign_document(
    env: dict[str, Any], document_id: str, *, translator: str, reviewer: str
) -> None:
    with Session(env["engine"]) as session:
        sfv_id = session.scalar(
            select(DocumentModel.source_file_version_id).where(DocumentModel.id == document_id)
        )
        assert sfv_id is not None
        session.execute(
            SourceFileVersion.__table__.update()
            .where(SourceFileVersion.id == sfv_id)
            .values(
                assigned_translator_id=_user_id(env, translator),
                assigned_reviewer_id=_user_id(env, reviewer),
            )
        )
        session.commit()


def _start_workflow(env: dict[str, Any], project_id: str) -> str:
    template = env["client"].post(
        "/api/v1/workflows/templates",
        headers=env["headers"]("pm"),
        json={
            "template_key": f"stage-scope-{uuid.uuid4().hex[:8]}",
            "name": "Stage scope workflow",
            "publish": True,
            "use_starter_template": True,
        },
    )
    assert template.status_code == 201, template.text
    configured = env["client"].post(
        f"/api/v1/workflows/projects/{project_id}/configure",
        headers=env["headers"]("pm"),
        json={"template_version_id": template.json()["version"]["id"], "start": True},
    )
    assert configured.status_code == 201, configured.text
    return configured.json()["id"]


def _stages(env: dict[str, Any], instance_id: str) -> list[WorkflowStageExecution]:
    with Session(env["engine"]) as session:
        rows = list(
            session.scalars(
                select(WorkflowStageExecution)
                .where(WorkflowStageExecution.instance_id == instance_id)
                .order_by(WorkflowStageExecution.stage_sequence.asc())
            ).all()
        )
        for row in rows:
            session.expunge(row)
        return rows


def _stage_by_key(env: dict[str, Any], instance_id: str, stage_key: str) -> WorkflowStageExecution:
    for stage in _stages(env, instance_id):
        if stage.stage_key == stage_key:
            return stage
    raise AssertionError(f"no stage {stage_key} in instance {instance_id}")


def _materialise_stages(
    env: dict[str, Any], instance_id: str, *, wanted: tuple[str, ...]
) -> dict[str, WorkflowStageExecution]:
    """Create execution rows for the named stages (plus everything before them), from the pinned definition.

    The platform creates a stage's execution row when that stage is entered, so a running instance holds one
    row. A real workflow quickly holds several — preparation for the PM, translation for the translator,
    independent review for the reviewer — and that is exactly the shape this correction is about. Rows are
    built from the instance's own template definition (real stage key, sequence, responsible roles, SLA
    target), so nothing here is invented by the test.
    """
    with Session(env["engine"]) as session:
        instance = session.get(WorkflowInstance, instance_id)
        assert instance is not None
        version = session.get(WorkflowTemplateVersion, instance.template_version_id)
        assert version is not None
        ordered = sorted(
            stages_from_payload(version.definition_json or []), key=lambda item: item.sequence
        )
        wanted_indexes = {i for i, item in enumerate(ordered) if item.stage_key in wanted}
        assert wanted_indexes, f"none of {wanted} is in the template definition"
        last = max(wanted_indexes)
        existing = {
            str(row.stage_key)
            for row in session.scalars(
                select(WorkflowStageExecution).where(
                    WorkflowStageExecution.instance_id == instance.id
                )
            ).all()
        }
        created: dict[str, WorkflowStageExecution] = {}
        for definition in ordered[: last + 1]:
            if definition.stage_key in existing:
                continue
            row = WorkflowStageExecution(
                organisation_id=instance.organisation_id,
                instance_id=instance.id,
                stage_key=definition.stage_key,
                stage_sequence=definition.sequence,
                attempt=1,
                status="active",
                entered_at=datetime.now(timezone.utc),
                sla_target_minutes=definition.sla_target_minutes,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
            session.add(row)
            created[definition.stage_key] = row
        session.commit()
        for row in created.values():
            session.refresh(row)
            session.expunge(row)
        return created


def _set_stage(
    env: dict[str, Any],
    stage_id: str,
    *,
    assignee: str | None,
    status: str | None = None,
    due_at: datetime | None = None,
) -> None:
    """Point a stage at a person, a status and a due date.

    Assignment itself is a real, audited API operation (`assign_stage`), but it only ever targets the
    *current* stage of an instance, so a fixture that needs two stages held by two different people in one
    instance has to write the column. The report reads the same column the API writes; nothing about the
    reporting test depends on how the value got there, and the paths that *can* be driven through the API
    (auto-assignment on start, re-assignment of the current stage) are exercised separately below.
    """
    with Session(env["engine"]) as session:
        row = session.get(WorkflowStageExecution, stage_id)
        assert row is not None
        if assignee is not None:
            row.assignee_id = _user_id(env, assignee)
        if status is not None:
            row.status = status
        if due_at is not None:
            row.due_at = due_at
        session.commit()


def _escalate(
    env: dict[str, Any], instance: str, stage_id: str, project_id: str, *, level: int = 1
) -> str:
    """One SLA escalation against one stage execution.

    Written directly: the production path is the Phase 18 evaluator, which runs from an operations cycle and
    this phase is expressly not permitted to activate a scheduler. The reporting query under test only reads
    the row, so the row is what has to exist.
    """
    with Session(env["engine"]) as session:
        policy = session.scalar(
            select(EscalationPolicy).where(EscalationPolicy.organisation_id == env["org_id"])
        )
        if policy is None:
            policy = EscalationPolicy(
                organisation_id=env["org_id"],
                policy_key=f"stage-scope-{uuid.uuid4().hex[:6]}",
                name="Stage scope policy",
                state="active",
            )
            session.add(policy)
            session.flush()
        version = session.scalar(
            select(EscalationPolicyVersion).where(
                EscalationPolicyVersion.policy_id == policy.id,
                EscalationPolicyVersion.version_number == 1,
            )
        )
        if version is None:
            version = EscalationPolicyVersion(
                organisation_id=env["org_id"],
                policy_id=policy.id,
                version_number=1,
                status="published",
                definition_json={"rules": []},
                definition_sha256="a" * 64,
                published_at=datetime.now(timezone.utc),
            )
            session.add(version)
            session.flush()
        row = SlaEscalationEvent(
            organisation_id=env["org_id"],
            instance_id=instance,
            stage_execution_id=stage_id,
            project_id=project_id,
            stage_key=session.get(WorkflowStageExecution, stage_id).stage_key,
            policy_id=policy.id,
            policy_version_id=version.id,
            trigger="overdue",
            level=level,
            severity="medium",
            state="open",
            detected_at=datetime.now(timezone.utc),
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(row)
        session.commit()
        return str(row.id)


def _report(env: dict[str, Any], kind: str = "project", *, role: str = "pm", **params: Any) -> dict[str, Any]:
    res = env["client"].get(
        f"{REPORTS}/{kind.replace('_', '-')}", headers=env["headers"](role), params=params
    )
    assert res.status_code == 200, res.text
    return res.json()


def _drill(env: dict[str, Any], section: str, *, role: str, **params: Any) -> dict[str, Any]:
    res = env["client"].get(
        f"{REPORTS}/drill-down/{section}",
        headers=env["headers"](role),
        params={"kind": "project", **params},
    )
    assert res.status_code == 200, res.text
    return res.json()


def _approve(env: dict[str, Any], document_id: str, *, translator: str, reviewer: str) -> None:
    """Drive one document to ``approved`` through the real service path, honouring separation of duties."""
    client = env["client"]
    segments = client.get(
        f"/api/v1/documents/{document_id}/segments", headers=env["headers"](translator)
    ).json()["items"]
    assert segments
    for index, segment in enumerate(segments):
        saved = client.put(
            f"/api/v1/segments/{segment['id']}/target",
            headers=env["headers"](translator),
            json={
                "target_text": f"متن تأییدشده {index}",
                "status": "confirmed",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"stage-scope-{document_id}-{index}",
            },
        )
        assert saved.status_code == 200, saved.text
    moved = client.post(
        f"/api/v1/documents/{document_id}/workflow",
        headers=env["headers"](translator),
        json={"target_workflow_status": "in_review"},
    )
    assert moved.status_code == 200, moved.text
    decision = client.post(
        f"/api/v1/documents/{document_id}/review-decision",
        headers=env["headers"](reviewer),
        json={"decision": "approved", "reason": "Verified linguistic and structural fidelity."},
    )
    assert decision.status_code == 200, decision.text


def _bundle(env: dict[str, Any], project_id: str, document_ids: list[str], *, title: str) -> str:
    """Create one multi-document package and take it to ``delivered``."""
    created = env["client"].post(
        f"/api/v1/projects/{project_id}/delivery-packages",
        headers=env["headers"]("pm"),
        json={
            "document_ids": document_ids,
            "title": title,
            "client_name": "Ministry of Shared Work",
            "delivery_notes": "Handover of the agreed scope.",
            "internal_notes": "INTERNAL: do not disclose the reviewer disagreement on clause 4.",
        },
    )
    assert created.status_code == 201, created.text
    package_id = created.json()["id"]
    for target in ("ready", "delivered"):
        res = env["client"].post(
            f"/api/v1/delivery-packages/{package_id}/transition",
            headers=env["headers"]("pm"),
            json={"target_status": target},
        )
        assert res.status_code == 200, res.text
    return package_id


@pytest.fixture()
def shared(env: dict[str, Any]) -> dict[str, Any]:
    """One project, two contributors, two documents, two stage assignments, two escalations.

    * ``doc_a`` is the tenant translator/reviewer pair's document; ``doc_b`` belongs to the second pair.
    * the ``translation`` stage is assigned to the *second* translator, the ``independent_review`` stage to the
      tenant reviewer. So the two contributors are mirrored across the two kinds of fact: the reviewer holds a
      stage but not the document the other stage covers, and the second translator holds a stage whose
      document is not theirs to read.
    * the instance is then blocked, and both stages carry an SLA escalation and a passed due date.
    """
    project_id = _project(env)
    doc_a = _document(env, project_id, "doc-a.docx")
    doc_b = _document(env, project_id, "doc-b.docx")
    _assign_document(env, doc_a, translator=TRANSLATOR_A, reviewer=REVIEWER_A)
    _assign_document(env, doc_b, translator=TRANSLATOR_B, reviewer=REVIEWER_B)

    instance_id = _start_workflow(env, project_id)
    by_key = _materialise_stages(
        env, instance_id, wanted=("translation", "independent_review")
    )
    translation = by_key["translation"]
    review = by_key["independent_review"]
    primary_stage_key, secondary_stage_key = "translation", "independent_review"

    overdue = datetime.now(timezone.utc) - timedelta(days=3)
    # The translation stage belongs to the *second* translator; independent review to the tenant reviewer.
    # The tenant translator therefore holds a document in this project but no stage at all.
    _set_stage(env, translation.id, assignee=TRANSLATOR_B, status="active", due_at=overdue)
    _set_stage(env, review.id, assignee=REVIEWER_A, status="active", due_at=overdue)

    translation_escalation = _escalate(env, instance_id, translation.id, project_id, level=2)
    review_escalation = _escalate(env, instance_id, review.id, project_id, level=1)

    # Block the instance so the blockers section has a real blocked workflow state to (not) report.
    live = env["client"].get(
        f"/api/v1/workflows/instances/{instance_id}", headers=env["headers"]("pm")
    ).json()
    blocked = env["client"].post(
        f"/api/v1/workflows/instances/{instance_id}/transition",
        headers=env["headers"]("pm"),
        json={
            "action": "block",
            "reason": "Awaiting client terminology sign-off.",
            "expected_revision": live["revision"],
        },
    )
    assert blocked.status_code == 200, blocked.text

    return {
        **env,
        "project_id": project_id,
        "instance_id": instance_id,
        "doc_a": doc_a,
        "doc_b": doc_b,
        "primary_stage": str(translation.id),
        "secondary_stage": str(review.id),
        "primary_stage_key": primary_stage_key,
        "secondary_stage_key": secondary_stage_key,
        "translation_escalation": translation_escalation,
        "review_escalation": review_escalation,
    }


# ── The rule itself: a stage belongs to its assignee ────────────────────────
def test_each_contributor_reports_only_their_own_stage_in_a_shared_project(
    shared: dict[str, Any],
) -> None:
    """The finding: project scope is not stage scope.

    Both contributors hold a document in this project, so the previous rule gave both of them both stages.
    Each must now see exactly the one stage assigned to them, and nothing about the other.
    """
    env = shared

    reviewer_sla = _report(env, "project", role="reviewer")["sections"]["sla_compliance"]
    assert reviewer_sla["stages_with_sla"] == 1, "the reviewer holds one stage in this project, not two"
    assert reviewer_sla["escalations_raised_in_window"] == 1
    assert reviewer_sla["open_overdue"] == 1

    translator_b_sla = _report(env, "project", role=TRANSLATOR_B)["sections"]["sla_compliance"]
    assert translator_b_sla["stages_with_sla"] == 1
    assert translator_b_sla["escalations_raised_in_window"] == 1

    # The tenant translator holds documents in the project but no stage at all: the fail-closed case.
    translator_sla = _report(env, "project", role="translator")["sections"]["sla_compliance"]
    assert translator_sla["stages_with_sla"] == 0
    assert translator_sla["escalations_raised_in_window"] == 0

    # And the manager still sees the whole project — the correction narrows contributors only.
    manager_sla = _report(env, "project", role="pm")["sections"]["sla_compliance"]
    assert manager_sla["stages_with_sla"] >= 2
    assert manager_sla["escalations_raised_in_window"] == 2


def test_the_sla_drill_down_returns_only_the_callers_stage_rows(shared: dict[str, Any]) -> None:
    """The drill-down must not be the wider view: a stage id or due date is the disclosure."""
    env = shared
    for role, own in (
        ("reviewer", env["secondary_stage"]),
        (TRANSLATOR_B, env["primary_stage"]),
    ):
        page = _drill(env, "sla_compliance", role=role, project_id=env["project_id"])
        assert page["total"] == 1
        assert [row["stage_execution_id"] for row in page["items"]] == [own]
        other = env["primary_stage"] if own == env["secondary_stage"] else env["secondary_stage"]
        assert other not in json.dumps(page), "a colleague's stage id reached the drill-down"

    manager_page = _drill(env, "sla_compliance", role="pm", project_id=env["project_id"])
    assert manager_page["total"] >= 2
    assert {env["secondary_stage"], env["primary_stage"]} <= {
        row["stage_execution_id"] for row in manager_page["items"]
    }


def test_the_blockers_section_does_not_disclose_a_colleagues_blocked_work(
    shared: dict[str, Any],
) -> None:
    """A blocked instance id and its reason are facts about the people working it, not the project."""
    env = shared
    # The tenant translator participates in the project but holds no stage: it must learn nothing.
    translator_blockers = _report(env, "project", role="translator")["sections"]["blockers"]
    assert translator_blockers["blocked_instances"] == 0
    assert translator_blockers["blocked_instance_ids"] == []
    assert translator_blockers["blocked_stage_keys"] == []
    assert translator_blockers["overdue_open_stages"] == 0
    assert translator_blockers["overdue_stage_keys"] == []
    assert env["instance_id"] not in json.dumps(translator_blockers)

    # A contributor holding a stage of the blocked instance does see the blocker — it is their work.
    reviewer_blockers = _report(env, "project", role="reviewer")["sections"]["blockers"]
    assert reviewer_blockers["blocked_instances"] == 1
    assert reviewer_blockers["blocked_instance_ids"] == [env["instance_id"]]
    assert reviewer_blockers["overdue_open_stages"] == 1

    # The manager sees the same instance, which proves the figures are real and not empty by construction.
    manager_blockers = _report(env, "project", role="pm")["sections"]["blockers"]
    assert manager_blockers["blocked_instances"] >= 1
    assert env["instance_id"] in manager_blockers["blocked_instance_ids"]
    assert manager_blockers["overdue_open_stages"] >= 2


def test_the_blocker_drill_down_is_scoped_to_the_callers_stages(shared: dict[str, Any]) -> None:
    env = shared
    translator_page = _drill(
        env, "blockers", role="translator", project_id=env["project_id"]
    )
    assert translator_page["total"] == 0
    assert translator_page["items"] == []

    reviewer_page = _drill(env, "blockers", role="reviewer", project_id=env["project_id"])
    assert reviewer_page["total"] == 1
    assert [row["stage_execution_id"] for row in reviewer_page["items"]] == [env["secondary_stage"]]


def test_an_explicit_project_filter_cannot_widen_a_stage_report(shared: dict[str, Any]) -> None:
    """The project filter narrows; it must never be an alternative to the assignment scope."""
    env = shared
    scoped = _report(env, "project", role="translator", project_id=env["project_id"])
    unscoped = _report(env, "project", role="translator")
    assert scoped["sections"]["sla_compliance"]["stages_with_sla"] == 0
    assert unscoped["sections"]["sla_compliance"]["stages_with_sla"] == 0
    # Zero either way: naming the project does not entitle a non-participant to its stages.
    assert scoped["sections"]["blockers"]["blocked_instances"] == 0
    assert unscoped["sections"]["blockers"]["blocked_instances"] == 0


def test_the_progress_section_reports_only_the_callers_stages(shared: dict[str, Any]) -> None:
    """`progress.workflow_stages` is a stage aggregate and had the same defect."""
    env = shared
    translator_progress = _report(env, "project", role="translator")["sections"]["progress"]
    assert translator_progress["workflow_stages"] == [], (
        "a contributor with no stage assignment must not receive stage status counts for the project"
    )
    reviewer_progress = _report(env, "project", role="reviewer")["sections"]["progress"]
    keys = {row["stage_key"] for row in reviewer_progress["workflow_stages"]}
    assert keys == {env["secondary_stage_key"]}
    manager_progress = _report(env, "project", role="pm")["sections"]["progress"]
    assert {env["primary_stage_key"], env["secondary_stage_key"]} <= {
        row["stage_key"] for row in manager_progress["workflow_stages"]
    }


# ── The assignment API is the rule's source, not a test-only convention ─────
def test_reassignment_moves_which_contributor_sees_the_stage(shared: dict[str, Any]) -> None:
    """Drive the real assignment endpoint and watch the report follow it.

    This is what makes `assignee_id` a rule rather than a fixture: the platform's own audited re-assignment
    operation changes what a contributor's report contains, with no reporting code involved.
    """
    env = shared
    live = env["client"].get(
        f"/api/v1/workflows/instances/{env['instance_id']}", headers=env["headers"]("pm")
    ).json()
    moved = env["client"].post(
        f"/api/v1/workflows/instances/{env['instance_id']}/assignment",
        headers=env["headers"]("pm"),
        json={
            "assignee_id": _user_id(env, TRANSLATOR_A),
            "stage_key": env["primary_stage_key"],
            "reason": "Reassigning the translation stage to the project translator.",
            "expected_revision": live["revision"],
        },
    )
    assert moved.status_code == 200, moved.text

    after = _report(env, "project", role="translator")["sections"]["sla_compliance"]
    assert after["stages_with_sla"] == 1, "the re-assigned stage is now the translator's own work"
    assert after["escalations_raised_in_window"] == 1
    # …and it left the previous holder's report.
    previous = _report(env, "project", role=TRANSLATOR_B)["sections"]["sla_compliance"]
    assert previous["stages_with_sla"] == 0
    assert previous["escalations_raised_in_window"] == 0


# ── Delivery-package boundary: a mixed bundle ──────────────────────────────
def test_a_mixed_package_reports_only_the_callers_share_of_the_bundle(
    shared: dict[str, Any],
) -> None:
    """The intended visibility rule, made explicit and tested.

    *A contributor may see that a package exists when it carries a document of theirs, and may see the
    document-level totals of their own documents in it. They may not be told how many documents or words the
    rest of the bundle contains, and no unauthorised document id, filename or digest may reach them.*

    That is why `document_count`/`total_words` are recomputed per package and `document_count_basis` says
    which basis was used: the package row itself is a project-level aggregate, and handing it over unchanged
    would let a contributor infer the size of a colleague's document from a bundle they were half of.
    """
    env = shared
    _approve(env, env["doc_a"], translator=TRANSLATOR_A, reviewer=REVIEWER_A)
    _approve(env, env["doc_b"], translator=TRANSLATOR_B, reviewer=REVIEWER_B)
    package_id = _bundle(env, env["project_id"], [env["doc_a"], env["doc_b"]], title="Mixed bundle")

    with Session(env["engine"]) as session:
        package = session.get(DeliveryPackage, package_id)
        assert package is not None
        full_documents = int(package.document_count)
        full_words = int(package.total_words)
    assert full_documents == 2, "the fixture must actually be a two-document bundle"

    # The manager (and the bundle's own totals) describes the whole package.
    manager_item = _report(env, "project", role="pm")["sections"]["delivery_history"]["items"][0]
    assert manager_item["package_id"] == package_id
    assert manager_item["document_count"] == 2
    assert manager_item["document_count_basis"] == "package"
    assert manager_item["includes_documents_outside_scope"] is False

    # Each contributor sees the package, because each is part of it — but only their own share of it.
    for role, own_doc, other_doc in (
        ("reviewer", env["doc_a"], env["doc_b"]),
        (TRANSLATOR_B, env["doc_b"], env["doc_a"]),
    ):
        history = _report(env, "project", role=role)["sections"]["delivery_history"]
        assert history["count"] == 1, "both contributors are part of this bundle"
        item = history["items"][0]
        assert item["package_id"] == package_id
        # The visibility rule, asserted exactly.
        assert item["document_count"] == 1
        assert item["document_count_basis"] == "assigned_documents"
        assert item["includes_documents_outside_scope"] is True
        assert item["total_words"] < full_words, "one document is smaller than the bundle"

        serialised = json.dumps(history)
        assert other_doc not in serialised, "the other contributor's document id reached the report"
        assert "doc-a.docx" not in serialised and "doc-b.docx" not in serialised, (
            "the bundle's document filenames are not in the report at all — the package row carries none"
        )


def test_a_mixed_package_does_not_let_a_contributor_infer_the_other_half(
    shared: dict[str, Any],
) -> None:
    """Adding a colleague's document to a bundle must not change what the other contributor is told.

    This is the property that makes the recomputed totals safe rather than merely smaller: the same actor's
    view of their own document is invariant to somebody else's bundling decision.
    """
    env = shared
    _approve(env, env["doc_a"], translator=TRANSLATOR_A, reviewer=REVIEWER_A)
    _approve(env, env["doc_b"], translator=TRANSLATOR_B, reviewer=REVIEWER_B)
    _bundle(env, env["project_id"], [env["doc_a"]], title="Solo bundle")

    solo = _report(env, "project", role="reviewer")["sections"]["delivery_history"]["items"][0]
    combined_package = _bundle(
        env, env["project_id"], [env["doc_a"], env["doc_b"]], title="Combined bundle"
    )
    combined = [
        row
        for row in _report(env, "project", role="reviewer")["sections"]["delivery_history"]["items"]
        if row["package_id"] == combined_package
    ][0]

    assert solo["document_count"] == combined["document_count"] == 1
    assert solo["total_words"] == combined["total_words"]
    # Only the "is there more in this bundle than mine" flag changes, which is a fact about the bundle the
    # contributor is already named in — not a figure describing the colleague's document.
    assert solo["includes_documents_outside_scope"] is False
    assert combined["includes_documents_outside_scope"] is True


def test_a_contributors_on_time_figure_uses_their_own_documents_due_date(
    shared: dict[str, Any],
) -> None:
    """`delivery_performance` must measure against the documents the actor may see, at package level.

    The previous query took the earliest due date across the whole *project*, which is both wider than the
    package and wider than the actor. Here only doc_b carries a due date, so the reviewer (whose document has
    none) must read the delivery as unmeasurable rather than inheriting a deadline from a document they cannot
    open.
    """
    env = shared
    _approve(env, env["doc_a"], translator=TRANSLATOR_A, reviewer=REVIEWER_A)
    _approve(env, env["doc_b"], translator=TRANSLATOR_B, reviewer=REVIEWER_B)
    with Session(env["engine"]) as session:
        session.execute(
            SourceFileVersion.__table__.update()
            .where(
                SourceFileVersion.id.in_(
                    select(DocumentModel.source_file_version_id).where(DocumentModel.id == env["doc_b"])
                )
            )
            .values(due_at=datetime.now(timezone.utc) + timedelta(days=10))
        )
        session.commit()
    package_id = _bundle(env, env["project_id"], [env["doc_a"], env["doc_b"]], title="Due-date bundle")

    with Session(env["engine"]) as session:
        package = session.get(DeliveryPackage, package_id)
        assert package is not None
        package.delivered_at = datetime.now(timezone.utc)
        session.commit()

    reviewer = _report(env, "project", role="reviewer")["sections"]["delivery_performance"]
    assert reviewer["packages_delivered"] == 1
    assert reviewer["unmeasurable_no_due_date"] == 1, (
        "the reviewer's own document has no due date, so this delivery is unmeasurable for them"
    )
    assert reviewer["on_time"] == 0
    assert reviewer["on_time_pct"] is None

    manager = _report(env, "project", role="pm")["sections"]["delivery_performance"]
    assert manager["measurable_deliveries"] == 1, "the bundle does carry a due-dated document"
    assert manager["on_time"] == 1


# ── Preservation ───────────────────────────────────────────────────────────
def test_a_manager_keeps_organisation_wide_workflow_reporting(shared: dict[str, Any]) -> None:
    env = shared
    executive = _report(env, "executive", role="pm")
    assert executive["scope"] == "organisation"
    assert executive["sections"]["sla_compliance"]["escalations_raised_in_window"] == 2
    # `blockers` is a project-report section; ask for it where it exists.
    project = _report(env, "project", role="pm", project_id=env["project_id"])
    assert project["sections"]["blockers"]["blocked_instances"] >= 1


def test_a_client_still_receives_no_internal_workflow_data(shared: dict[str, Any]) -> None:
    """The client path is unchanged by this correction, and still prunes everything internal."""
    env = shared
    blocked = env["client"].get(f"{REPORTS}/project", headers=env["headers"]("client"))
    assert blocked.status_code == 403
    blocked_drill = env["client"].get(
        f"{REPORTS}/drill-down/blockers",
        headers=env["headers"]("client"),
        params={"kind": "project"},
    )
    assert blocked_drill.status_code == 403
