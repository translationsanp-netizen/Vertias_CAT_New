"""Phase 22 review corrections — contributor scope in every project-report section.

Independent review found that four queries inside the ``project`` report applied the organisation filter but
**not** the assignment scope when no ``project_id`` was supplied:

* ``_section_delivery_performance`` — the delivery-package query;
* ``_section_delivery_history`` — the delivery-package query and therefore every field it returns;
* ``_section_sla_compliance`` — the escalation-event count;
* ``_section_blockers`` — the "ready but not delivered" package count.

A reviewer or translator can request the default ``project`` report with no filter, so each of those was an
organisation-wide disclosure to a role whose report states ``scope: assigned_documents``. This module is the
regression suite for the fix. It is deliberately built on **two contributors, two projects, one document each,
one delivered package each**, because a single-project fixture cannot distinguish "scoped" from "unscoped" —
the failure only appears when somebody else's project exists.

The assertions are about what is *absent*: not merely that the authorised package is present, but that no
identifier, reference, title, client name, filename, digest or timestamp belonging to the other contributor
appears anywhere in the serialised report, in the drill-down, or in an export. A leak that shows only the
package digest is still a leak.

The manager and client paths are asserted in the same module: the fix must narrow an over-wide contributor
query without narrowing the two roles that are *supposed* to see more.
"""

from __future__ import annotations

import csv
import io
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
    Organisation,
    Project,
    QualityEvaluation,
    QualityFrameworkVersion,
    QualityScoringProfileVersion,
    ProjectClientMembership,
    SlaEscalationEvent,
    SourceFileVersion,
    User,
    WorkflowInstance,
    WorkflowStageExecution,
)
from app.main import create_app
from app.security.auth import hash_password
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

PASSWORD = "Phase22Scope!2026"
REPORTS = "/api/v1/reports"
HANDOVER = "/api/v1/handover"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EMAILS = {
    "admin": "admin@tmu.local",
    "pm": "pm@tmu.local",
    "reviewer": "reviewer@tmu.local",
    "translator": "translator@tmu.local",
    "client": "client@tmu.local",
}
#: The two additional contributors. Neither is the tenant default, so neither inherits an implicit assignment.
REVIEWER_B = "reviewer-b@tmu.local"
TRANSLATOR_B = "translator-b@tmu.local"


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


def _docx_bytes(clauses: list[str]) -> bytes:
    doc = PythonDocx()
    doc.add_heading("Scope Evidence", level=1)
    for clause in clauses:
        doc.add_paragraph(clause)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture()
def scope_env(tmp_path: Path) -> Iterator[dict[str, Any]]:
    settings = _settings(tmp_path, "phase22_scope.db")
    app = create_app(settings)
    with TestClient(app) as client:
        assert app.state.db_manager is not None
        engine = app.state.db_manager.engine
        with Session(engine) as session:
            org_id = session.scalar(select(User.organisation_id).where(User.email == EMAILS["admin"]))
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
                cache[role] = _login(client, EMAILS.get(role, role))
            return cache[role]

        yield {
            "client": client,
            "app": app,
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


def _project(env: dict[str, Any], name: str) -> str:
    """A project whose defaults are *nobody* in particular, so assignment is only ever explicit."""
    res = env["client"].post(
        "/api/v1/projects",
        headers=env["headers"]("pm"),
        json={
            "name": f"{name} {uuid.uuid4().hex[:6]}",
            "client_name": f"Client of {name}",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": _user_id(env, TRANSLATOR_B),
            "default_reviewer_id": _user_id(env, REVIEWER_B),
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _document(env: dict[str, Any], project_id: str, filename: str) -> str:
    res = env["client"].post(
        f"/api/v1/projects/{project_id}/documents",
        headers=env["headers"]("pm"),
        files={
            "file": (
                filename,
                _docx_bytes(
                    [
                        "The Contractor shall deliver the report within thirty days.",
                        "Payment is subject to ministerial approval.",
                    ]
                ),
                DOCX,
            )
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _assign(env: dict[str, Any], document_id: str, *, translator: str, reviewer: str) -> None:
    """Assign one document to exactly one translator and one reviewer."""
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


def _approve(env: dict[str, Any], document_id: str, *, translator: str, reviewer: str) -> None:
    """Move a document to ``approved`` through the real service path.

    A delivery package can only carry an approved document, and approval enforces separation of duties: the
    translator writes the target text and the *reviewer* records the decision. Writing both as the PM would
    be refused (correctly) as self-approval, so the two roles are named explicitly.
    """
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
                "idempotency_key": f"scope-{document_id}-{index}",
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


def _deliver(
    env: dict[str, Any],
    project_id: str,
    document_id: str,
    *,
    title: str,
    translator: str = EMAILS["translator"],
    reviewer: str = EMAILS["reviewer"],
) -> str:
    """Take one package from creation to ``delivered``, and return its id."""
    _approve(env, document_id, translator=translator, reviewer=reviewer)
    created = env["client"].post(
        f"/api/v1/projects/{project_id}/delivery-packages",
        headers=env["headers"]("pm"),
        json={
            "document_ids": [document_id],
            "title": title,
            "client_name": f"Recipient of {title}",
            "delivery_notes": "Handover notes.",
            "internal_notes": "INTERNAL: never shown outside the tenant staff.",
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


def _ready_package(
    env: dict[str, Any],
    project_id: str,
    document_id: str,
    *,
    title: str,
    translator: str = EMAILS["translator"],
    reviewer: str = EMAILS["reviewer"],
) -> str:
    """A package left at ``ready`` — the state the blockers section counts."""
    _approve(env, document_id, translator=translator, reviewer=reviewer)
    created = env["client"].post(
        f"/api/v1/projects/{project_id}/delivery-packages",
        headers=env["headers"]("pm"),
        json={
            "document_ids": [document_id],
            "title": title,
            "client_name": f"Recipient of {title}",
            "delivery_notes": "Handover notes.",
            "internal_notes": "INTERNAL: never shown outside the tenant staff.",
        },
    )
    assert created.status_code == 201, created.text
    package_id = created.json()["id"]
    res = env["client"].post(
        f"/api/v1/delivery-packages/{package_id}/transition",
        headers=env["headers"]("pm"),
        json={"target_status": "ready"},
    )
    assert res.status_code == 200, res.text
    return package_id


def _escalation(
    env: dict[str, Any],
    project_id: str,
    *,
    stage_key: str,
    level: int = 1,
    assignee: str | None = None,
) -> str:
    """Record one SLA escalation against a *stage execution*, with the provenance chain the schema requires.

    Written directly because the alternative — driving the Phase 18 worker — would mean activating a
    scheduler, which this phase is expressly not permitted to do. The *reporting* code under test only ever
    reads the row, so the row is the thing to create.

    ``assignee`` names the user the stage belongs to, which is what makes the escalation attributable. The
    report scopes escalations by ``stage_execution_id`` — an escalation is a statement about one person's
    stage — so a fixture that leaves the stage unassigned is testing a row no contributor may see. Passing the
    assignee is how these tests mirror the real auto-assignment the workflow service performs.
    """
    with Session(env["engine"]) as session:
        instance = session.scalar(
            select(WorkflowInstance)
            .where(WorkflowInstance.project_id == project_id)
            .order_by(WorkflowInstance.created_at.desc())
        )
        if instance is None:
            template = env["client"].post(
                "/api/v1/workflows/templates",
                headers=env["headers"]("pm"),
                json={
                    "template_key": f"scope-wf-{uuid.uuid4().hex[:8]}",
                    "name": "Scope workflow",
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
            instance = session.get(WorkflowInstance, configured.json()["id"])
            assert instance is not None
        stage = session.scalar(
            select(WorkflowStageExecution)
            .where(WorkflowStageExecution.instance_id == instance.id)
            .order_by(WorkflowStageExecution.stage_sequence.asc())
        )
        assert stage is not None
        if assignee is not None:
            stage.assignee_id = _user_id(env, assignee)
            session.flush()

        policy = session.scalar(
            select(EscalationPolicy).where(EscalationPolicy.organisation_id == env["org_id"])
        )
        if policy is None:
            policy = EscalationPolicy(
                organisation_id=env["org_id"],
                policy_key=f"scope-policy-{uuid.uuid4().hex[:6]}",
                name="Scope policy",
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
            instance_id=instance.id,
            stage_execution_id=stage.id,
            project_id=project_id,
            stage_key=stage_key,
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


def _count(env: dict[str, Any], model: Any) -> int:
    with Session(env["engine"]) as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


def _quality_configuration(env: dict[str, Any]) -> tuple[str, str]:
    """Publish one MQM framework and scoring profile through the public API, once per environment.

    The tenant does not start with them, and the report only needs the *ids* to be real — the evaluation rows
    are what the trend reads. Published through the Phase 21 API so the fixtures stay on supported paths.
    """
    cached = env.get("_quality_configuration")
    if cached:
        return cached
    suffix = uuid.uuid4().hex[:6]
    client, headers = env["client"], env["headers"]("admin")
    framework = client.post(
        "/api/v1/quality/frameworks",
        headers=headers,
        json={"framework_key": f"scope-mqm-{suffix}", "name": "Scope MQM", "description": ""},
    )
    assert framework.status_code == 201, framework.text
    version = client.post(
        f"/api/v1/quality/frameworks/{framework.json()['id']}/versions",
        headers=headers,
        json={
            "version_note": "scope",
            "categories": [{"key": "legal", "label": "Legal convention", "subcategories": ["citation"]}],
        },
    )
    assert version.status_code == 201, version.text
    framework_version_id = version.json()["id"]

    profile = client.post(
        "/api/v1/quality/scoring-profiles",
        headers=headers,
        json={"profile_key": f"scope-strict-{suffix}", "name": "Scope strict"},
    )
    assert profile.status_code == 201, profile.text
    weights = {
        key: {"critical": 25, "major": 5, "minor": 1, "neutral": 0}
        for key in (
            "accuracy",
            "terminology",
            "language",
            "style",
            "locale",
            "formatting",
            "domain",
            "legal",
        )
    }
    profile_version = client.post(
        f"/api/v1/quality/scoring-profiles/{profile.json()['id']}/versions",
        headers=headers,
        params={"framework_version_id": framework_version_id},
        json={
            "weights": weights,
            "normalisation": "per_1000_words",
            "fail_above_milli": 10_000,
            "critical_limit": 1,
            "major_limit": 10,
        },
    )
    assert profile_version.status_code == 201, profile_version.text
    result = (framework_version_id, profile_version.json()["id"])
    env["_quality_configuration"] = result
    return result


def _evaluation(
    env: dict[str, Any],
    project_id: str,
    document_id: str,
    *,
    reviewer_email: str,
    score_milli: int,
    outcome: str = "pass",
) -> str:
    """One *submitted human* MQM evaluation inside the reporting window.

    Written through the ORM rather than the quality API because the report reads the table and the review
    corrections concern the report's threshold, not the evaluation workflow. ``state='submitted'`` and a
    non-null ``submitted_at`` are what make it count as a human judgement.
    """
    framework_id, profile_id = _quality_configuration(env)
    with Session(env["engine"]) as session:
        framework = session.get(QualityFrameworkVersion, framework_id)
        profile = session.get(QualityScoringProfileVersion, profile_id)
        assert framework is not None and profile is not None
        row = QualityEvaluation(
            organisation_id=env["org_id"],
            project_id=project_id,
            document_id=document_id,
            reviewer_id=_user_id(env, reviewer_email),
            framework_version_id=framework.id,
            scoring_profile_version_id=profile.id,
            framework_sha256=framework.definition_sha256 or "a" * 64,
            profile_sha256=profile.definition_sha256 or "b" * 64,
            evaluation_unit="document",
            segments_evaluated=4,
            words_evaluated=320,
            state="submitted",
            counts_json={},
            normalised_score_milli=score_milli,
            threshold_milli=90000,
            outcome=outcome,
            submitted_at=datetime.now(timezone.utc),
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        session.add(row)
        session.commit()
        return str(row.id)


def _report(env: dict[str, Any], kind: str, *, role: str = "pm", **params: Any) -> dict[str, Any]:
    endpoint = kind.replace("_", "-")
    res = env["client"].get(f"{REPORTS}/{endpoint}", headers=env["headers"](role), params=params)
    assert res.status_code == 200, res.text
    return res.json()


def _drill(
    env: dict[str, Any], section: str, kind: str, *, role: str, **params: Any
) -> dict[str, Any]:
    res = env["client"].get(
        f"{REPORTS}/drill-down/{section}",
        headers=env["headers"](role),
        params={"kind": kind, **params},
    )
    assert res.status_code == 200, res.text
    return res.json()


@pytest.fixture()
def two_contributors(scope_env: dict[str, Any]) -> dict[str, Any]:
    """Two projects, one document each, each assigned to a *different* contributor pair.

    * ``alpha`` — document ``alpha-scope.docx`` assigned to the tenant default reviewer/translator.
    * ``beta`` — document ``beta-secret.docx`` assigned to the second reviewer/translator.

    Each project also carries a delivered package, a ready package (the blocker count) and an SLA escalation,
    so all four reported figures have something unauthorised to leak.
    """
    env = scope_env
    alpha_project = _project(env, "Alpha")
    beta_project = _project(env, "Beta")
    # Two documents per project: one is delivered, the other is left at ``ready`` for the blocker count. A
    # delivered document is locked against silent edits, so the two states cannot share a document.
    alpha_doc = _document(env, alpha_project, "alpha-scope.docx")
    alpha_pending_doc = _document(env, alpha_project, "alpha-pending.docx")
    beta_doc = _document(env, beta_project, "beta-secret.docx")
    beta_pending_doc = _document(env, beta_project, "beta-pending-secret.docx")
    for document in (alpha_doc, alpha_pending_doc):
        _assign(env, document, translator=EMAILS["translator"], reviewer=EMAILS["reviewer"])
    for document in (beta_doc, beta_pending_doc):
        _assign(env, document, translator=TRANSLATOR_B, reviewer=REVIEWER_B)

    alpha_package = _deliver(env, alpha_project, alpha_doc, title="Alpha handover")
    beta_package = _deliver(
        env,
        beta_project,
        beta_doc,
        title="Beta handover",
        translator=TRANSLATOR_B,
        reviewer=REVIEWER_B,
    )
    alpha_ready = _ready_package(
        env, alpha_project, alpha_pending_doc, title="Alpha pending handover"
    )
    beta_ready = _ready_package(
        env,
        beta_project,
        beta_pending_doc,
        title="Beta pending handover",
        translator=TRANSLATOR_B,
        reviewer=REVIEWER_B,
    )

    alpha_escalation = _escalation(
        env, alpha_project, stage_key="review", assignee=EMAILS["reviewer"]
    )
    beta_escalation = _escalation(
        env, beta_project, stage_key="qa", level=2, assignee=REVIEWER_B
    )

    return {
        **env,
        "alpha_project": alpha_project,
        "beta_project": beta_project,
        "alpha_doc": alpha_doc,
        "beta_doc": beta_doc,
        "alpha_package": alpha_package,
        "beta_package": beta_package,
        "alpha_ready": alpha_ready,
        "beta_ready": beta_ready,
        "alpha_escalation": alpha_escalation,
        "beta_escalation": beta_escalation,
    }


def _leak_markers(env: dict[str, Any], package_id: str) -> dict[str, str]:
    """Every string a leaked package would expose. All of them must be absent from an unauthorised report."""
    with Session(env["engine"]) as session:
        package = session.get(DeliveryPackage, package_id)
        assert package is not None
        return {
            "package_id": package.id,
            "delivery_ref": package.delivery_ref,
            "title": package.title,
            "client_name": package.client_name,
            "package_filename": package.package_filename,
            "package_sha256": package.package_sha256,
        }


# ── P1: delivery performance ────────────────────────────────────────────────
def test_delivery_performance_counts_only_the_contributors_own_packages(
    two_contributors: dict[str, Any],
) -> None:
    """No ``project_id``: the default contributor report must not count the tenant's packages."""
    env = two_contributors
    for role in ("translator", "reviewer"):
        report = _report(env, "project", role=role)
        assert report["scope"] == "assigned_documents"
        performance = report["sections"]["delivery_performance"]
        # One delivered package belongs to this contributor (Alpha); Beta's is somebody else's work.
        assert performance["packages_delivered"] == 1, (
            f"{role} saw {performance['packages_delivered']} delivered packages, expected exactly its own one"
        )
        assert performance["packages_total"] == 2, (
            "one delivered + one ready package in the contributor's own project"
        )


def test_a_manager_still_sees_the_whole_organisation_in_delivery_performance(
    two_contributors: dict[str, Any],
) -> None:
    env = two_contributors
    performance = _report(env, "project", role="pm")["sections"]["delivery_performance"]
    assert performance["packages_delivered"] == 2
    assert performance["packages_total"] == 4


def test_explicit_project_filter_cannot_escape_the_assignment_scope(
    two_contributors: dict[str, Any],
) -> None:
    """Asking for the *other* project by id is refused, not silently emptied or unlocked.

    ``build_report`` returns ``404`` for a project the actor holds no document in — deliberately the same
    response as a project that does not exist, so the endpoint cannot be used to enumerate project ids. The
    assertion therefore has two halves: the authorised project reports normally, and the unauthorised one is
    refused *identically* to a random id.
    """
    env = two_contributors
    for role in ("translator", "reviewer"):
        mine = _report(env, "project", role=role, project_id=env["alpha_project"])
        assert mine["sections"]["delivery_performance"]["packages_total"] == 2
        assert mine["sections"]["delivery_history"]["count"] == 2

        theirs = env["client"].get(
            f"{REPORTS}/project",
            headers=env["headers"](role),
            params={"project_id": env["beta_project"]},
        )
        missing = env["client"].get(
            f"{REPORTS}/project",
            headers=env["headers"](role),
            params={"project_id": str(uuid.uuid4())},
        )
        assert theirs.status_code == missing.status_code == 404
        assert theirs.json()["error_code"] == missing.json()["error_code"]
        assert theirs.json()["message"] == missing.json()["message"], (
            "a different refusal would confirm that the id exists in somebody else's scope"
        )

        # The same holds for every drill-down that accepts a project filter.
        for section in ("progress", "delivery_history", "blockers", "sla_compliance"):
            unauthorised = env["client"].get(
                f"{REPORTS}/drill-down/{section}",
                headers=env["headers"](role),
                params={"kind": "project", "project_id": env["beta_project"]},
            )
            if unauthorised.status_code == 200:
                # A section that answers rather than refusing must answer with nothing.
                assert unauthorised.json()["total"] == 0, (
                    f"{section} drill-down exposed rows for an unassigned project"
                )
            else:
                assert unauthorised.status_code == 404


# ── P1: delivery history ────────────────────────────────────────────────────
def test_delivery_history_discloses_nothing_from_an_unauthorised_package(
    two_contributors: dict[str, Any],
) -> None:
    env = two_contributors
    beta_markers = _leak_markers(env, env["beta_package"])
    alpha_markers = _leak_markers(env, env["alpha_package"])

    for role in ("translator", "reviewer"):
        history = _report(env, "project", role=role)["sections"]["delivery_history"]
        serialised = json.dumps(history)

        # Both of this contributor's own packages are reported (one delivered, one still ready)…
        assert history["count"] == 2
        assert {row["package_id"] for row in history["items"]} == {
            env["alpha_package"],
            env["alpha_ready"],
        }
        for name, value in beta_markers.items():
            assert value not in serialised, f"{role} report leaked the other contributor's {name}"
        # And the authorised package really is fully reported (this is not an empty-result test).
        for name, value in alpha_markers.items():
            assert value in serialised, f"the authorised package's {name} is missing"


def test_delivery_history_drill_down_is_scoped_too(two_contributors: dict[str, Any]) -> None:
    env = two_contributors
    beta_markers = _leak_markers(env, env["beta_package"])
    for role in ("translator", "reviewer"):
        page = _drill(env, "delivery_history", "project", role=role)
        assert page["total"] == 2
        assert {row["package_id"] for row in page["items"]} == {
            env["alpha_package"],
            env["alpha_ready"],
        }
        serialised = json.dumps(page)
        for name, value in beta_markers.items():
            assert value not in serialised, f"drill-down leaked the other contributor's {name}"


def test_an_unauthorised_package_is_not_reachable_through_any_report_or_export(
    two_contributors: dict[str, Any],
) -> None:
    """The strongest statement available: the string appears nowhere a contributor can reach."""
    env = two_contributors
    beta_markers = {**_leak_markers(env, env["beta_package"]), **_leak_markers(env, env["beta_ready"])}
    beta_reference = beta_markers["delivery_ref"]

    responses = []
    for role in ("translator", "reviewer"):
        responses.append(env["client"].get(f"{REPORTS}/project", headers=env["headers"](role)))
        for section in ("delivery_history", "progress", "blockers", "sla_compliance"):
            responses.append(
                env["client"].get(
                    f"{REPORTS}/drill-down/{section}",
                    headers=env["headers"](role),
                    params={"kind": "project"},
                )
            )
        responses.append(
            env["client"].get(
                f"{REPORTS}/export",
                headers=env["headers"](role),
                params={"kind": "project", "format": "csv"},
            )
        )
    for response in responses:
        assert response.status_code == 200, response.text
        body = response.content.decode("utf-8-sig")
        assert beta_reference not in body, "an unauthorised delivery reference reached a contributor"
        for value in beta_markers.values():
            assert value not in body


def test_the_contributor_csv_export_matches_its_json_view(two_contributors: dict[str, Any]) -> None:
    """An export must be the same report, not a wider one."""
    env = two_contributors
    live = _report(env, "project", role="translator")
    exported = env["client"].get(
        f"{REPORTS}/export",
        headers=env["headers"]("translator"),
        params={"kind": "project", "format": "csv"},
    )
    assert exported.status_code == 200, exported.text
    rows = dict(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
    assert rows["content_sha256"] == live["content_sha256"]
    assert rows["sections.delivery_history.count"] == "2"


# ── P1: SLA escalation counts ───────────────────────────────────────────────
def test_sla_escalation_counts_are_scoped_to_the_actors_own_stages(
    two_contributors: dict[str, Any],
) -> None:
    """An escalation belongs to the stage it was raised against, and a stage belongs to its assignee.

    The Alpha escalation sits on a stage assigned to the tenant reviewer; the Beta one on a stage assigned to
    the second reviewer. The reviewer therefore counts exactly one and the translator — who is assigned
    documents but no workflow stage in this fixture — counts zero. The zero is the point, not an accident: the
    model attaches a stage execution to a user, never to a document, so there is no reliable way to attribute
    a stage to a translator who was not assigned it, and reporting it to them anyway is what this correction
    removes.
    """
    env = two_contributors
    reviewer_sla = _report(env, "project", role="reviewer")["sections"]["sla_compliance"]
    assert reviewer_sla["escalations_raised_in_window"] == 1
    translator_sla = _report(env, "project", role="translator")["sections"]["sla_compliance"]
    assert translator_sla["escalations_raised_in_window"] == 0
    # Nothing else leaked into the translator's stage figures either.
    assert translator_sla["stages_with_sla"] == 0
    assert translator_sla["completed_stages"] == 0
    # The manager sees both, which proves the count is not simply broken.
    manager = _report(env, "project", role="pm")["sections"]["sla_compliance"]
    assert manager["escalations_raised_in_window"] == 2


# ── P1: pending-delivery blockers ───────────────────────────────────────────
def test_pending_delivery_blockers_count_only_authorised_packages(
    two_contributors: dict[str, Any],
) -> None:
    env = two_contributors
    for role in ("translator", "reviewer"):
        blockers = _report(env, "project", role=role)["sections"]["blockers"]
        assert blockers["packages_ready_not_delivered"] == 1
    manager = _report(env, "project", role="pm")["sections"]["blockers"]
    assert manager["packages_ready_not_delivered"] == 2


# ── Client behaviour is preserved ───────────────────────────────────────────
def test_a_client_still_receives_its_own_delivery_report(
    two_contributors: dict[str, Any],
) -> None:
    """The scope helpers must not empty the client's report: its restriction is the membership grant.

    A third project is delivered *to the client*, which is what grants the membership (the platform's own
    handover path, not a test fixture writing the table). The client must then see that project's packages,
    and must not see the two contributor projects it was never granted.
    """
    env = two_contributors
    granted_project = _project(env, "Client")
    granted_doc = _document(env, granted_project, "client-visible.docx")
    _assign(env, granted_doc, translator=EMAILS["translator"], reviewer=EMAILS["reviewer"])
    _approve(env, granted_doc, translator=EMAILS["translator"], reviewer=EMAILS["reviewer"])
    created = env["client"].post(
        f"/api/v1/projects/{granted_project}/delivery-packages",
        headers=env["headers"]("pm"),
        json={
            "document_ids": [granted_doc],
            "title": "Client handover",
            "recipient_user_id": _user_id(env, EMAILS["client"]),
            "recipient_email": EMAILS["client"],
            "recipient_name": "Client Reviewer",
            "delivery_notes": "Client-visible summary only.",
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

    with Session(env["engine"]) as session:
        grants = list(
            session.scalars(
                select(ProjectClientMembership.project_id).where(
                    ProjectClientMembership.user_id == _user_id(env, EMAILS["client"])
                )
            ).all()
        )
    assert grants == [granted_project], "the client must be granted exactly the project it received"

    report = env["client"].get(
        f"{HANDOVER}/reports/client-delivery",
        headers=env["headers"]("client"),
        params={"project_id": granted_project},
    )
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["scope"] == "client"
    history = body["sections"]["delivery_history"]
    assert history["count"] == 1
    assert history["items"][0]["package_id"] == package_id, (
        "the client's own package must still be reported — the scope fix must not empty the client view"
    )
    assert env["beta_package"] not in json.dumps(body)
    assert env["alpha_package"] not in json.dumps(body)
    # And a project it was never granted is refused exactly like a missing one.
    for project in (env["alpha_project"], env["beta_project"], str(uuid.uuid4())):
        blocked = env["client"].get(
            f"{HANDOVER}/reports/client-delivery",
            headers=env["headers"]("client"),
            params={"project_id": project},
        )
        assert blocked.status_code == 404
        assert blocked.json()["message"] == "Project not found."


def test_a_manager_keeps_its_organisation_wide_report(two_contributors: dict[str, Any]) -> None:
    env = two_contributors
    report = _report(env, "executive", role="pm")
    assert report["scope"] == "organisation"
    health = report["sections"]["portfolio_health"]
    visible = {row["project_id"] for row in health["projects"]}
    assert {env["alpha_project"], env["beta_project"]} <= visible
    assert report["sections"]["delivery_performance"]["packages_delivered"] == 2
    assert report["sections"]["sla_compliance"]["escalations_raised_in_window"] == 2


# ── P2: the MQM trend threshold is three, everywhere ────────────────────────
@pytest.mark.parametrize(
    ("evaluations", "sufficient"),
    [(0, False), (1, False), (2, False), (3, True)],
)
def test_the_mqm_trend_threshold_is_three(
    scope_env: dict[str, Any], evaluations: int, sufficient: bool
) -> None:
    """The boundary that caused the review finding: 2 must be insufficient, 3 must be sufficient.

    ``>= 2`` and "at least three" disagree exactly at two evaluations, so two is the case that matters — but
    zero, one and three are asserted too, so the constant cannot drift in either direction unnoticed.
    """
    env = scope_env
    project_id = _project(env, "Threshold")
    document_id = _document(env, project_id, "threshold.docx")

    # Distinct reviewer ids: the table is unique on (document, reviewer, framework, profile).
    with Session(env["engine"]) as session:
        org_id = env["org_id"]
        existing = {
            row[0]
            for row in session.execute(
                select(User.email).where(User.organisation_id == org_id, User.role == "reviewer")
            ).all()
        }
    reviewer_pool = [EMAILS["reviewer"], REVIEWER_B]
    extra_index = 0
    while len(reviewer_pool) < max(evaluations, 1):
        email = f"threshold-reviewer-{extra_index}@tmu.local"
        if email not in existing:
            with Session(env["engine"]) as session:
                session.add(
                    User(
                        organisation_id=env["org_id"],
                        email=email,
                        display_name=f"Threshold Reviewer {extra_index}",
                        role="reviewer",
                        password_hash=hash_password(PASSWORD),
                        is_active=True,
                    )
                )
                session.commit()
        reviewer_pool.append(email)
        extra_index += 1

    for index in range(evaluations):
        _evaluation(
            env,
            project_id,
            document_id,
            reviewer_email=reviewer_pool[index],
            score_milli=94000 - index * 1000,
        )

    trends = _report(env, "executive", role="pm")["sections"]["quality_trends"]
    assert trends["trend_threshold"] == 3
    assert trends["evaluations_in_window"] == evaluations
    assert trends["sufficient_for_trend"] is sufficient
    # The note and the boolean must tell the same story, in both directions.
    if sufficient:
        assert "at least 3" not in trends["note"] or "too few" not in trends["note"]
        assert "Each point reports the number of evaluations behind it." == trends["note"]
    else:
        assert "at least 3" in trends["note"]
        assert f"contains {evaluations}" in trends["note"]
        assert "too few judgements" in trends["note"]


def test_the_ui_and_the_backend_read_the_same_threshold(scope_env: dict[str, Any]) -> None:
    """The payload carries the number the UI renders, so the screen cannot disagree with the service."""
    from app.services.reporting_service import MIN_EVALUATIONS_FOR_TREND

    env = scope_env
    trends = _report(env, "executive", role="pm")["sections"]["quality_trends"]
    assert MIN_EVALUATIONS_FOR_TREND == 3
    assert trends["trend_threshold"] == MIN_EVALUATIONS_FOR_TREND
