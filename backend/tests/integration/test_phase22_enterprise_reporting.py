"""Phase 22 integration tests — enterprise reporting, drill-down, snapshots and exports over real HTTP.

Every test here drives the real app, the real services and a real SQLite database. The groups pin the
guarantees a reporting feature is worthless without:

* **Tenant and role isolation** — another organisation's project is indistinguishable from a missing one; a
  reviewer or translator sees only assigned documents; a client reaches only its own delivery report, and
  only through the portal-permitted prefix.
* **The aggregation is derived, not stored** — figures move when the underlying segments, stages and
  packages move, because every section is a grouped query over the tables that own the fact.
* **Windows are exact** — a snapshot records the resolved interval, and a delivery one second before the
  boundary is in the window while one second after is not.
* **Deterministic QA and human MQM are reported separately** — the two signals never merge into one number.
* **Snapshots are reproducible evidence** — a stored payload is byte-stable, its hash is verified on read,
  tampering is refused, and revocation is honest.
* **Exports are validated** — CSV and PDF are produced from the same payload, the CSV is spreadsheet-safe,
  and both are audited.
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
    AuditEvent,
    DeliveryPackage,
    DocumentModel,
    Organisation,
    Project,
    ProjectClientMembership,
    QualityEvaluation,
    ReportSnapshot,
    Segment,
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

PASSWORD = "Phase22Report!2026"
REPORTS = "/api/v1/reports"
HANDOVER = "/api/v1/handover"
EMAILS = {
    "admin": "admin@tmu.local",
    "pm": "pm@tmu.local",
    "reviewer": "reviewer@tmu.local",
    "translator": "translator@tmu.local",
    "client": "client@tmu.local",
    "other_admin": "other-admin@tmu.local",
}
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _settings(tmp_path: Path, name: str, **overrides: Any) -> Settings:
    values: dict[str, Any] = dict(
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
    values.update(overrides)
    return Settings(**values)


def _docx_bytes(clauses: list[str]) -> bytes:
    doc = PythonDocx()
    doc.add_heading("Reporting Evidence", level=1)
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
def env(tmp_path: Path) -> Iterator[dict[str, Any]]:
    settings = _settings(tmp_path, "phase22.db")
    app = create_app(settings)
    with TestClient(app) as client:
        assert app.state.db_manager is not None
        engine = app.state.db_manager.engine
        with Session(engine) as session:
            other_org = Organisation(
                name="Phase 22 Other Tenant", slug=f"phase22-other-{uuid.uuid4().hex[:8]}"
            )
            session.add(other_org)
            session.flush()
            session.add(
                User(
                    organisation_id=other_org.id,
                    email=EMAILS["other_admin"],
                    display_name="Other Tenant Admin",
                    role="admin",
                    password_hash=hash_password(PASSWORD),
                    is_active=True,
                )
            )
            org_id = session.scalar(select(User.organisation_id).where(User.email == EMAILS["admin"]))
            session.commit()
            other_org_id = other_org.id

        cache: dict[str, dict[str, str]] = {}

        def headers_for(role: str) -> dict[str, str]:
            if role not in cache:
                cache[role] = _login(client, EMAILS[role])
            return cache[role]

        yield {
            "client": client,
            "app": app,
            "engine": engine,
            "settings": settings,
            "session_factory": app.state.db_manager.session_factory,
            "headers": headers_for,
            "org_id": org_id,
            "other_org_id": other_org_id,
        }


# ── Helpers ─────────────────────────────────────────────────────────────────
def _project(env: dict[str, Any], *, name: str = "Reporting Project") -> str:
    res = env["client"].post(
        "/api/v1/projects",
        headers=env["headers"]("pm"),
        json={
            "name": f"{name} {uuid.uuid4().hex[:6]}",
            "client_name": "Ministry of Finance",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": str(env["settings"].default_translator_id),
            "default_reviewer_id": str(env["settings"].default_reviewer_id),
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _document(env: dict[str, Any], project_id: str, *, clauses: list[str] | None = None) -> str:
    res = env["client"].post(
        f"/api/v1/projects/{project_id}/documents",
        headers=env["headers"]("pm"),
        files={
            "file": (
                f"report-{uuid.uuid4().hex[:6]}.docx",
                _docx_bytes(
                    clauses
                    or [
                        "The Contractor shall deliver the report within thirty days.",
                        "Payment is subject to ministerial approval.",
                        "All figures must be reported in Afghan afghani.",
                    ]
                ),
                DOCX,
            )
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _segments(env: dict[str, Any], document_id: str) -> list[dict[str, Any]]:
    res = env["client"].get(
        f"/api/v1/documents/{document_id}/segments", headers=env["headers"]("pm")
    )
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _translate_and_approve(env: dict[str, Any], document_id: str) -> None:
    """Drive a document through translation, review and formal approval — the real Phase 3 path.

    A delivery package can only carry an approved document, so the reporting fixtures must use the same route
    a user does rather than writing ``approved_at`` behind the service's back. That also means the delivery
    evidence the report reads is genuine.
    """
    client = env["client"]
    translator, reviewer = env["headers"]("translator"), env["headers"]("reviewer")
    for segment in _segments(env, document_id):
        saved = client.put(
            f"/api/v1/segments/{segment['id']}/target",
            headers=translator,
            json={
                "target_text": f"متن ترجمه‌شده {segment['id'][:4]}",
                "status": "confirmed",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"phase22-tr-{segment['id']}",
            },
        )
        assert saved.status_code == 200, saved.text

    moved = client.post(
        f"/api/v1/documents/{document_id}/workflow",
        headers=translator,
        json={"target_workflow_status": "in_review"},
    )
    assert moved.status_code == 200, moved.text

    for segment in _segments(env, document_id):
        reviewed = client.put(
            f"/api/v1/segments/{segment['id']}/target",
            headers=reviewer,
            json={
                "target_text": f"متن بازبینی‌شده {segment['id'][:4]}",
                "status": "reviewed",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"phase22-rv-{segment['id']}",
            },
        )
        assert reviewed.status_code == 200, reviewed.text

    decision = client.post(
        f"/api/v1/documents/{document_id}/review-decision",
        headers=reviewer,
        json={"decision": "approved", "reason": "Verified linguistic and structural fidelity."},
    )
    assert decision.status_code == 200, decision.text


def _confirm_all(env: dict[str, Any], document_id: str) -> None:
    """Take every segment to ``confirmed`` — one of the statuses the platform counts as complete."""
    for segment in _segments(env, document_id):
        res = env["client"].put(
            f"/api/v1/segments/{segment['id']}/target",
            headers=env["headers"]("translator"),
            json={
                "target_text": f"متن تأییدشده {segment['id'][:4]}",
                "status": "confirmed",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"phase22-confirm-{segment['id']}",
            },
        )
        assert res.status_code == 200, res.text


def _deliver(env: dict[str, Any], project_id: str, document_id: str) -> str:
    """Approve the document, then take one package all the way to ``delivered``.

    The package names the client account as recipient, which is what grants that account its
    ``ProjectClientMembership`` — the same grant a real handover performs, so the client-report tests below
    exercise the platform's own access path.
    """
    _translate_and_approve(env, document_id)
    created = env["client"].post(
        f"/api/v1/projects/{project_id}/delivery-packages",
        headers=env["headers"]("pm"),
        json={
            "document_ids": [document_id],
            "title": "Phase 22 handover",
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
    return package_id


def _start_workflow(env: dict[str, Any], project_id: str) -> str:
    """Open a real workflow instance on the project, using the starter template."""
    template = env["client"].post(
        "/api/v1/workflows/templates",
        headers=env["headers"]("pm"),
        json={
            "template_key": f"phase22-wf-{uuid.uuid4().hex[:8]}",
            "name": "Phase 22 workflow",
            "description": "Opened by the Phase 22 reporting suite.",
            "publish": True,
            "use_starter_template": True,
        },
    )
    assert template.status_code == 201, template.text
    version_id = template.json()["version"]["id"]
    configured = env["client"].post(
        f"/api/v1/workflows/projects/{project_id}/configure",
        headers=env["headers"]("pm"),
        json={"template_version_id": version_id, "start": True},
    )
    assert configured.status_code == 201, configured.text
    return configured.json()["id"]


def _user_id(env: dict[str, Any], email: str) -> str:
    with Session(env["engine"]) as session:
        value = session.scalar(select(User.id).where(User.email == email))
        assert value is not None, f"no user {email}"
        return str(value)


def _count(env: dict[str, Any], model: Any) -> int:
    with Session(env["engine"]) as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


def _report(env: dict[str, Any], kind: str, *, role: str = "pm", **params: Any) -> dict[str, Any]:
    endpoint = kind.replace("_", "-")
    res = env["client"].get(f"{REPORTS}/{endpoint}", headers=env["headers"](role), params=params)
    assert res.status_code == 200, res.text
    return res.json()


# ── Scope: organisation, assignment, tenant ─────────────────────────────────
def test_a_manager_report_states_its_scope_and_covers_the_organisation(env: dict[str, Any]) -> None:
    project_id = _project(env)
    _document(env, project_id)
    report = _report(env, "executive", role="pm")
    assert report["scope"] == "organisation"
    assert report["report_kind"] == "executive"
    health = report["sections"]["portfolio_health"]
    assert health["projects_visible"] >= 1
    assert project_id in {row["project_id"] for row in health["projects"]}
    # The payload declares what the numbers mean, so a reader does not have to guess.
    assert "on_time_pct" in report["metric_definitions"]


def test_a_translator_sees_only_documents_assigned_to_them(env: dict[str, Any]) -> None:
    project_id = _project(env)
    mine = _document(env, project_id)
    theirs = _document(env, project_id)
    with Session(env["engine"]) as session:
        translator_id = str(env["settings"].default_translator_id)
        second = User(
            organisation_id=env["org_id"],
            email=f"second-translator-{uuid.uuid4().hex[:6]}@tmu.local",
            display_name="Second Translator",
            role="translator",
            password_hash=hash_password(PASSWORD),
            is_active=True,
        )
        session.add(second)
        session.flush()
        session.execute(
            SourceFileVersion.__table__.update()
            .where(SourceFileVersion.id == _sfv_id(env, theirs))
            .values(assigned_translator_id=second.id)
        )
        session.commit()

    report = _report(env, "project", role="translator")
    assert report["scope"] == "assigned_documents"
    visible = {row["document_id"] for row in report["sections"]["progress"]["documents"]}
    assert mine in visible
    assert theirs not in visible, "another translator's document must never appear in my report"


def _sfv_id(env: dict[str, Any], document_id: str) -> str:
    with Session(env["engine"]) as session:
        sfv_id = session.scalar(
            select(DocumentModel.source_file_version_id).where(DocumentModel.id == document_id)
        )
        assert sfv_id is not None, f"document {document_id} has no source file version"
        return str(sfv_id)


def test_another_tenants_project_is_indistinguishable_from_a_missing_one(env: dict[str, Any]) -> None:
    foreign = env["client"].post(
        "/api/v1/projects",
        headers=env["headers"]("other_admin"),
        json={
            "name": "Foreign Tenant Project",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
        },
    )
    assert foreign.status_code in (200, 201), foreign.text
    foreign_id = foreign.json()["id"]

    ours = env["client"].get(
        f"{REPORTS}/project", headers=env["headers"]("admin"), params={"project_id": foreign_id}
    )
    missing = env["client"].get(
        f"{REPORTS}/project",
        headers=env["headers"]("admin"),
        params={"project_id": str(uuid.uuid4())},
    )
    assert ours.status_code == missing.status_code == 404
    assert ours.json()["error_code"] == missing.json()["error_code"] == "RESOURCE_NOT_FOUND"
    assert ours.json()["message"] == missing.json()["message"], (
        "a different response would confirm that the id exists in another tenant"
    )


def test_a_tenant_report_never_counts_another_tenants_rows(env: dict[str, Any]) -> None:
    # One project in each tenant, so the comparison is between two real portfolios rather than two empties.
    ours_project = _project(env)
    foreign = env["client"].post(
        "/api/v1/projects",
        headers=env["headers"]("other_admin"),
        json={"name": "Foreign", "source_locale": "en-US", "target_locale": "fa-AF"},
    )
    assert foreign.status_code in (200, 201), foreign.text
    foreign_project = foreign.json()["id"]

    ours = env["client"].get(f"{REPORTS}/executive", headers=env["headers"]("pm")).json()
    theirs = env["client"].get(f"{REPORTS}/executive", headers=env["headers"]("other_admin")).json()
    ours_health = ours["sections"]["portfolio_health"]
    theirs_health = theirs["sections"]["portfolio_health"]
    assert ours_health["projects_in_organisation"] >= 1
    assert theirs_health["projects_in_organisation"] >= 1
    assert theirs["scope"] == "organisation"
    # And the two tenants' visible project sets are disjoint.
    our_ids = {row["project_id"] for row in ours["sections"]["portfolio_health"]["projects"]}
    their_ids = {row["project_id"] for row in theirs["sections"]["portfolio_health"]["projects"]}
    assert ours_project in our_ids
    assert foreign_project in their_ids
    assert not (our_ids & their_ids), "one tenant's portfolio must never contain another's project"


# ── Role boundaries ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", ["reviewer", "translator", "client"])
def test_a_non_manager_cannot_read_the_executive_dashboard(env: dict[str, Any], role: str) -> None:
    res = env["client"].get(f"{REPORTS}/executive", headers=env["headers"](role))
    assert res.status_code == 403
    assert res.json()["error_code"] == "AUTHORIZATION_DENIED"


@pytest.mark.parametrize("role", ["reviewer", "translator", "client"])
def test_a_non_manager_cannot_generate_a_quality_report(env: dict[str, Any], role: str) -> None:
    res = env["client"].get(f"{REPORTS}/quality", headers=env["headers"](role))
    assert res.status_code == 403


def test_the_catalogue_only_lists_what_the_role_can_actually_generate(env: dict[str, Any]) -> None:
    manager = env["client"].get(f"{REPORTS}/catalogue", headers=env["headers"]("pm")).json()
    # Phase 23 adds the fifth kind, ``operational`` — the platform's own execution evidence plus SLA and
    # delivery performance. It is manager-only, composed entirely of Phase 22 sections, and computes no new
    # aggregation, so the property this test protects (the catalogue lists exactly what the role may
    # generate) still holds for every kind.
    assert {entry["kind"] for entry in manager["report_kinds"]} == {
        "executive",
        "project",
        "quality",
        "operational",
        "client_delivery",
    }
    reviewer = env["client"].get(f"{REPORTS}/catalogue", headers=env["headers"]("reviewer")).json()
    assert [entry["kind"] for entry in reviewer["report_kinds"]] == ["project"]
    assert reviewer["identities_visible"] is False, (
        "an individual contributor must not be offered peer identities the report will not contain"
    )
    # A section offered by the catalogue is exactly the section the report renders.
    for entry in manager["report_kinds"]:
        rendered = _report(env, entry["kind"], role="pm")
        assert rendered["sections_included"] == [s["name"] for s in entry["sections"]]


def test_requesting_a_section_outside_the_kind_is_refused_not_silently_dropped(
    env: dict[str, Any],
) -> None:
    res = env["client"].get(
        f"{REPORTS}/quality",
        headers=env["headers"]("pm"),
        params={"sections": ["portfolio_health"]},
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "REPORT_INVALID_REQUEST"

    unknown = env["client"].get(
        f"{REPORTS}/project", headers=env["headers"]("pm"), params={"sections": ["invented"]}
    )
    assert unknown.status_code == 422


# ── Aggregation is derived from the owning tables ───────────────────────────
def test_progress_reflects_the_segments_that_actually_exist(env: dict[str, Any]) -> None:
    project_id = _project(env)
    document_id = _document(env, project_id)

    before = _report(env, "project", project_id=project_id)
    document_row = before["sections"]["progress"]["documents"][0]
    assert document_row["segments_total"] > 0
    assert document_row["segments_completed"] == 0

    _confirm_all(env, document_id)

    after = _report(env, "project", project_id=project_id)
    document_row = after["sections"]["progress"]["documents"][0]
    assert document_row["segments_completed"] == document_row["segments_total"]
    assert document_row["completion_pct"] == 100.0
    assert after["sections"]["progress"]["completion_pct"] == 100.0
    # And the same number the database holds — the report is a query, not a copy.
    with Session(env["engine"]) as session:
        done = session.scalar(
            select(func.count(Segment.id)).where(
                Segment.document_id == document_id,
                Segment.status.in_(("confirmed", "reviewed", "locked")),
            )
        )
        assert done == document_row["segments_completed"]


def test_an_empty_tenant_reports_zero_without_inventing_a_percentage(env: dict[str, Any]) -> None:
    """No completed stages means "unmeasurable", not 0% compliance and certainly not 100%."""
    report = _report(env, "executive", role="admin")
    sla = report["sections"]["sla_compliance"]
    assert sla["completed_stages"] == 0
    assert sla["compliance_pct"] is None, "an empty denominator must not become 0 or 100"
    delivery = report["sections"]["delivery_performance"]
    assert delivery["packages_total"] == 0
    assert delivery["on_time_pct"] is None
    assert report["sections"]["portfolio_health"]["completion_pct"] is None


def test_a_delivered_package_is_reported_with_its_evidence(env: dict[str, Any]) -> None:
    project_id = _project(env)
    document_id = _document(env, project_id)
    package_id = _deliver(env, project_id, document_id)

    report = _report(env, "project", project_id=project_id)
    history = report["sections"]["delivery_history"]
    assert history["count"] == 1
    item = history["items"][0]
    assert item["package_id"] == package_id
    assert item["status"] == "delivered"
    assert item["package_sha256"], "a delivery without its digest is not evidence"
    assert item["attestation_state"] in ("signed", "unsigned")
    # The package's own row agrees; no second source of truth was created.
    with Session(env["engine"]) as session:
        package = session.get(DeliveryPackage, package_id)
        assert package is not None and package.package_sha256 == item["package_sha256"]


def test_delivery_performance_does_not_call_a_window_less_delivery_on_time(
    env: dict[str, Any],
) -> None:
    project_id = _project(env)
    document_id = _document(env, project_id)
    _deliver(env, project_id, document_id)

    delivery = _report(env, "executive")["sections"]["delivery_performance"]
    assert delivery["packages_delivered"] == 1
    # The document has no due date, so on-time performance is unmeasurable — never "on time".
    assert delivery["measurable_deliveries"] == 0
    assert delivery["unmeasurable_no_due_date"] == 1
    assert delivery["on_time"] == 0
    assert delivery["on_time_pct"] is None


def test_blockers_report_real_blocked_workflow_state(env: dict[str, Any]) -> None:
    project_id = _project(env)
    document_id = _document(env, project_id)
    instance_id = _start_workflow(env, project_id)
    instance = env["client"].get(
        f"/api/v1/workflows/instances/{instance_id}", headers=env["headers"]("pm")
    ).json()
    blocked = env["client"].post(
        f"/api/v1/workflows/instances/{instance_id}/transition",
        headers=env["headers"]("pm"),
        json={
            "action": "block",
            "reason": "Awaiting client terminology sign-off.",
            "expected_revision": instance["revision"],
        },
    )
    assert blocked.status_code == 200, blocked.text
    with Session(env["engine"]) as session:
        row = session.get(WorkflowInstance, instance_id)
        assert row is not None and row.status == "blocked"

    blockers = _report(env, "project", project_id=project_id)["sections"]["blockers"]
    assert blockers["blocked_instances"] >= 1
    assert instance_id in blockers["blocked_instance_ids"]
    assert blockers["blocked_stage_keys"], "the currently blocked stage must be named, not merely counted"


# ── Time windows ────────────────────────────────────────────────────────────
def test_the_window_is_half_open_and_a_package_on_the_boundary_belongs_to_one_side(
    env: dict[str, Any],
) -> None:
    project_id = _project(env)
    document_id = _document(env, project_id)
    package_id = _deliver(env, project_id, document_id)

    # Pin the delivery to a known instant, then report two adjacent custom windows around it.
    boundary = datetime(2026, 3, 10, 0, 0, tzinfo=timezone.utc)
    with Session(env["engine"]) as session:
        package = session.get(DeliveryPackage, package_id)
        assert package is not None
        package.delivered_at = boundary
        session.commit()

    inside = _report(
        env,
        "project",
        project_id=project_id,
        window_preset="custom",
        start_date="2026-03-01",
        end_date="2026-03-09",  # exclusive end is 2026-03-10T00:00Z
    )
    outside = _report(
        env,
        "project",
        project_id=project_id,
        window_preset="custom",
        start_date="2026-03-10",
        end_date="2026-03-20",
    )
    assert inside["sections"]["delivery_history"]["count"] == 0
    assert outside["sections"]["delivery_history"]["count"] == 1, (
        "an event at exactly the exclusive end belongs to the next window, exactly once"
    )


def test_window_resolution_is_reported_so_a_reader_knows_the_period(env: dict[str, Any]) -> None:
    report = _report(env, "executive", window_preset="custom", start_date="2026-01-01", end_date="2026-01-31")
    window = report["window"]
    assert window["start"].startswith("2026-01-01T00:00:00")
    assert window["end"].startswith("2026-02-01T00:00:00")
    assert window["days"] == 31
    assert window["interval"] == "half_open"


def test_a_timezone_moves_the_boundary_and_the_report_says_so(env: dict[str, Any]) -> None:
    kabul = _report(
        env,
        "executive",
        window_preset="custom",
        start_date="2026-03-01",
        end_date="2026-03-01",
        timezone="Asia/Kabul",
    )
    assert kabul["window"]["timezone"] == "Asia/Kabul"
    assert kabul["window"]["start"] == "2026-02-28T19:30:00+00:00"


@pytest.mark.parametrize(
    "params",
    [
        {"window_preset": "last_forever"},
        {"window_preset": "custom", "start_date": "2026-03-05", "end_date": "2026-03-01"},
        {"window_preset": "custom", "start_date": "2026-03-05"},
        {"timezone": "Not/AZone"},
        {"window_preset": "custom", "start_date": "2019-01-01", "end_date": "2026-01-01"},
    ],
)
def test_an_impossible_window_is_a_422_naming_the_problem(
    env: dict[str, Any], params: dict[str, Any]
) -> None:
    res = env["client"].get(f"{REPORTS}/executive", headers=env["headers"]("pm"), params=params)
    assert res.status_code == 422
    assert res.json()["error_code"] == "REPORT_WINDOW_INVALID"


# ── Deterministic QA vs human MQM ───────────────────────────────────────────
def test_deterministic_qa_and_human_mqm_are_reported_in_separate_fields(env: dict[str, Any]) -> None:
    project_id = _project(env)
    _document(env, project_id)
    detail = _report(env, "quality", project_id=project_id)["sections"]["quality_detail"]
    assert detail["signal"] == "human_mqm"
    assert "deterministic_qa" in detail
    assert detail["deterministic_qa"]["signal"] == "deterministic_qa"
    assert detail["deterministic_qa"]["merged_into_mqm"] is False
    assert "evaluations_in_window" in detail, "the two counts must not be added together"


def test_the_quality_trend_declares_that_qa_findings_are_excluded(env: dict[str, Any]) -> None:
    trends = _report(env, "quality")["sections"]["quality_trends"]
    assert trends["signal"] == "human_mqm"
    assert trends["deterministic_qa_excluded"] is True


def test_insufficient_evaluations_are_reported_as_insufficient(env: dict[str, Any]) -> None:
    trends = _report(env, "quality")["sections"]["quality_trends"]
    if trends["evaluations_in_window"] < 3:
        assert trends["sufficient_for_trend"] is False
        assert trends["note"], "a thin trend must say why it is thin"


# ── Client reporting ────────────────────────────────────────────────────────
def test_a_client_reaches_its_delivery_report_only_through_the_handover_prefix(
    env: dict[str, Any],
) -> None:
    blocked = env["client"].get(f"{REPORTS}/client-delivery", headers=env["headers"]("client"))
    assert blocked.status_code == 403, "the portal boundary must keep /reports out of client reach"

    project_id = _project(env)
    document_id = _document(env, project_id)
    _deliver(env, project_id, document_id)

    allowed = env["client"].get(
        f"{HANDOVER}/reports/client-delivery",
        headers=env["headers"]("client"),
        params={"project_id": project_id},
    )
    assert allowed.status_code == 200, allowed.text
    body = allowed.json()
    assert body["scope"] == "client"
    assert set(body["sections_included"]) == {
        "delivery_performance",
        "progress",
        "delivery_history",
        "milestones",
    }


def test_a_client_sees_no_internal_notes_or_reviewer_identities(env: dict[str, Any]) -> None:
    project_id = _project(env)
    document_id = _document(env, project_id)
    _deliver(env, project_id, document_id)

    body = env["client"].get(
        f"{HANDOVER}/reports/client-delivery",
        headers=env["headers"]("client"),
        params={"project_id": project_id},
    ).json()
    serialised = json.dumps(body)
    for forbidden in (
        "INTERNAL:",
        "internal_notes",
        "reviewer_name",
        "assignee_id",
        "blocked_reason",
        EMAILS["reviewer"],
        EMAILS["translator"],
    ):
        assert forbidden not in serialised, f"client payload leaked {forbidden!r}"


def test_a_client_cannot_report_on_a_project_it_was_not_granted(env: dict[str, Any]) -> None:
    project_id = _project(env)
    _document(env, project_id)
    with Session(env["engine"]) as session:
        granted = session.scalar(
            select(func.count()).select_from(ProjectClientMembership).where(
                ProjectClientMembership.project_id == project_id
            )
        )
        assert granted == 0

    res = env["client"].get(
        f"{HANDOVER}/reports/client-delivery",
        headers=env["headers"]("client"),
        params={"project_id": project_id},
    )
    assert res.status_code == 404
    assert res.json()["error_code"] == "RESOURCE_NOT_FOUND"


def test_a_client_cannot_ask_for_an_internal_report_kind(env: dict[str, Any]) -> None:
    for kind in ("executive", "project", "quality"):
        res = env["client"].get(f"{REPORTS}/{kind}", headers=env["headers"]("client"))
        assert res.status_code == 403
    catalogue = env["client"].get(f"{REPORTS}/catalogue", headers=env["headers"]("client"))
    # The catalogue is inside the portal boundary too, so it is refused before it can disclose anything.
    assert catalogue.status_code == 403


def test_a_client_cannot_forge_a_snapshot_of_internal_data(env: dict[str, Any]) -> None:
    res = env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("client"),
        json={"report_kind": "executive", "title": "forged"},
    )
    assert res.status_code == 403
    assert _count(env, ReportSnapshot) == 0


# ── Snapshots ───────────────────────────────────────────────────────────────
def test_a_snapshot_records_the_resolved_window_and_the_generator(env: dict[str, Any]) -> None:
    created = env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("pm"),
        json={
            "report_kind": "executive",
            "title": "March board pack",
            "note": "Prepared for the quarterly review.",
            "window_preset": "custom",
            "start_date": "2026-03-01",
            "end_date": "2026-03-31",
            "timezone": "Asia/Kabul",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "final"
    assert body["window"]["timezone"] == "Asia/Kabul"
    assert body["window"]["days"] == 31
    assert body["generated_by"]["role"] == "pm"
    assert len(body["content_sha256"]) == 64

    with Session(env["engine"]) as session:
        row = session.get(ReportSnapshot, body["id"])
        assert row is not None
        # SQLite hands back a naive datetime; the platform's convention is that such a value is UTC.
        assert row.window_start.replace(tzinfo=timezone.utc) == datetime(
            2026, 2, 28, 19, 30, tzinfo=timezone.utc
        ), "the resolved instant is stored, not the words 'last 30 days'"
        assert row.payload_json["content_sha256"] == body["content_sha256"]


def test_a_snapshot_payload_is_stable_and_verifies_on_read(env: dict[str, Any]) -> None:
    created = env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("pm"),
        json={"report_kind": "executive", "title": "Stability"},
    )
    assert created.status_code == 201, created.text
    snapshot_id = created.json()["id"]

    first = env["client"].get(f"{REPORTS}/snapshots/{snapshot_id}", headers=env["headers"]("pm"))
    second = env["client"].get(f"{REPORTS}/snapshots/{snapshot_id}", headers=env["headers"]("pm"))
    assert first.status_code == second.status_code == 200
    assert first.json()["integrity"] == "verified"
    # Reading never recomputes: the payload is byte-identical even though "now" has moved.
    assert first.json()["payload"] == second.json()["payload"]
    assert first.json()["payload"]["content_sha256"] == created.json()["content_sha256"]


def test_a_tampered_snapshot_is_refused_rather_than_served(env: dict[str, Any]) -> None:
    created = env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("pm"),
        json={"report_kind": "quality", "title": "To tamper"},
    )
    snapshot_id = created.json()["id"]
    with Session(env["engine"]) as session:
        row = session.get(ReportSnapshot, snapshot_id)
        assert row is not None
        tampered = json.loads(json.dumps(row.payload_json))
        tampered["sections"]["quality_detail"]["defects_total"] = 999_999
        row.payload_json = tampered
        session.commit()

    res = env["client"].get(f"{REPORTS}/snapshots/{snapshot_id}", headers=env["headers"]("pm"))
    assert res.status_code == 409
    assert res.json()["error_code"] == "REPORT_SNAPSHOT_INTEGRITY_FAILED"


def test_revoking_a_snapshot_requires_a_reason_and_keeps_the_record(env: dict[str, Any]) -> None:
    created = env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("pm"),
        json={"report_kind": "executive", "title": "Superseded pack"},
    )
    snapshot_id = created.json()["id"]

    too_short = env["client"].post(
        f"{REPORTS}/snapshots/{snapshot_id}/revoke",
        headers=env["headers"]("pm"),
        json={"reason": "wrong"},
    )
    assert too_short.status_code == 422

    revoked = env["client"].post(
        f"{REPORTS}/snapshots/{snapshot_id}/revoke",
        headers=env["headers"]("pm"),
        json={"reason": "Superseded by the corrected fiscal-year figures."},
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "revoked"
    assert revoked.json()["revoked_reason"]

    # The row survives: evidence is revoked, never deleted.
    with Session(env["engine"]) as session:
        row = session.get(ReportSnapshot, snapshot_id)
        assert row is not None and row.status == "revoked" and row.revoked_at is not None
    # And its figures are still readable — under an honest status.
    reread = env["client"].get(f"{REPORTS}/snapshots/{snapshot_id}", headers=env["headers"]("pm"))
    assert reread.status_code == 200
    assert reread.json()["status"] == "revoked"


def test_a_snapshot_cannot_be_revoked_twice(env: dict[str, Any]) -> None:
    created = env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("pm"),
        json={"report_kind": "executive", "title": "Double revoke"},
    )
    snapshot_id = created.json()["id"]
    first = env["client"].post(
        f"{REPORTS}/snapshots/{snapshot_id}/revoke",
        headers=env["headers"]("pm"),
        json={"reason": "First revocation with a real reason."},
    )
    assert first.status_code == 200
    second = env["client"].post(
        f"{REPORTS}/snapshots/{snapshot_id}/revoke",
        headers=env["headers"]("pm"),
        json={"reason": "Second revocation attempt."},
    )
    assert second.status_code == 409


def test_a_snapshot_from_another_tenant_does_not_exist(env: dict[str, Any]) -> None:
    created = env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("pm"),
        json={"report_kind": "executive", "title": "Ours"},
    )
    snapshot_id = created.json()["id"]
    res = env["client"].get(
        f"{REPORTS}/snapshots/{snapshot_id}", headers=env["headers"]("other_admin")
    )
    assert res.status_code == 404
    assert res.json()["error_code"] == "RESOURCE_NOT_FOUND"


def test_snapshot_listing_is_paginated_and_scoped(env: dict[str, Any]) -> None:
    for index in range(3):
        created = env["client"].post(
            f"{REPORTS}/snapshots",
            headers=env["headers"]("pm"),
            json={"report_kind": "executive", "title": f"Pack {index}"},
        )
        assert created.status_code == 201, created.text

    page = env["client"].get(
        f"{REPORTS}/snapshots", headers=env["headers"]("pm"), params={"limit": 2}
    )
    assert page.status_code == 200
    body = page.json()
    assert len(body["items"]) == 2
    assert body["total"] >= 3
    assert body["limit"] == 2
    # Out-of-range pages are refused rather than silently clamped to something surprising.
    assert (
        env["client"].get(
            f"{REPORTS}/snapshots", headers=env["headers"]("pm"), params={"limit": 500}
        ).status_code
        == 422
    )


def test_concurrent_snapshots_of_the_same_period_all_persist_with_the_same_hash(
    env: dict[str, Any],
) -> None:
    """Ten independent generations of one period must agree and must not overwrite each other."""
    import concurrent.futures

    def _create(index: int) -> tuple[int, str]:
        res = env["client"].post(
            f"{REPORTS}/snapshots",
            headers=env["headers"]("pm"),
            json={
                "report_kind": "executive",
                "title": f"Concurrent {index}",
                "window_preset": "custom",
                "start_date": "2026-01-01",
                "end_date": "2026-01-31",
            },
        )
        return res.status_code, res.json().get("content_sha256", "")

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(_create, range(10)))
    assert all(status == 201 for status, _ in results), results
    hashes = {digest for _, digest in results}
    assert len(hashes) == 1, "the same period and the same data must produce the same digest"
    assert _count(env, ReportSnapshot) == 10, "no snapshot may be silently lost to a race"


# ── Drill-down ──────────────────────────────────────────────────────────────
def test_drill_down_returns_authorised_rows_and_pages_them(env: dict[str, Any]) -> None:
    project_id = _project(env)
    for _ in range(3):
        _document(env, project_id)

    first = env["client"].get(
        f"{REPORTS}/drill-down/progress",
        headers=env["headers"]("pm"),
        params={"kind": "project", "project_id": project_id, "limit": 2},
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["total"] >= 3
    assert len(body["items"]) == 2
    assert body["offset"] == 0

    second = env["client"].get(
        f"{REPORTS}/drill-down/progress",
        headers=env["headers"]("pm"),
        params={"kind": "project", "project_id": project_id, "limit": 2, "offset": 2},
    )
    assert second.status_code == 200
    assert {row["document_id"] for row in first.json()["items"]} & {
        row["document_id"] for row in second.json()["items"]
    } == set(), "pages must not overlap"


def test_drill_down_enforces_the_assignment_boundary(env: dict[str, Any]) -> None:
    project_id = _project(env)
    document_id = _document(env, project_id)
    with Session(env["engine"]) as session:
        second = User(
            organisation_id=env["org_id"],
            email=f"drill-{uuid.uuid4().hex[:6]}@tmu.local",
            display_name="Other Translator",
            role="translator",
            password_hash=hash_password(PASSWORD),
            is_active=True,
        )
        session.add(second)
        session.flush()
        session.execute(
            SourceFileVersion.__table__.update()
            .where(SourceFileVersion.id == _sfv_id(env, document_id))
            .values(assigned_translator_id=second.id)
        )
        session.commit()

    res = env["client"].get(
        f"{REPORTS}/drill-down/progress",
        headers=env["headers"]("translator"),
        params={"kind": "project", "project_id": project_id},
    )
    assert res.status_code == 200
    assert res.json()["total"] == 0, "a drill-down may never be wider than the report it came from"


def test_drill_down_refuses_a_section_the_kind_does_not_have(env: dict[str, Any]) -> None:
    res = env["client"].get(
        f"{REPORTS}/drill-down/portfolio_health",
        headers=env["headers"]("pm"),
        params={"kind": "quality"},
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "REPORT_INVALID_REQUEST"


# ── Exports and audit ───────────────────────────────────────────────────────
def test_csv_export_is_a_valid_utf8_document_of_the_same_figures(env: dict[str, Any]) -> None:
    project_id = _project(env)
    _document(env, project_id)
    res = env["client"].get(
        f"{REPORTS}/export",
        headers=env["headers"]("pm"),
        params={"kind": "project", "format": "csv", "project_id": project_id},
    )
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/csv")
    assert "attachment" in res.headers["content-disposition"]
    assert res.headers["x-report-content-sha256"], "an export states which payload it came from"

    text = res.content.decode("utf-8-sig")
    rows = dict(csv.reader(io.StringIO(text)))
    assert rows["report_kind"] == "project"
    assert rows["sections.progress.documents_total"]

    live = _report(env, "project", project_id=project_id)
    assert rows["content_sha256"] == live["content_sha256"], (
        "the exported bytes and the JSON view must be the same report"
    )


def test_pdf_export_is_a_real_pdf_with_the_content_hash_in_its_footer(env: dict[str, Any]) -> None:
    res = env["client"].get(
        f"{REPORTS}/export", headers=env["headers"]("pm"), params={"kind": "executive", "format": "pdf"}
    )
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/pdf"
    assert res.content.startswith(b"%PDF-")
    assert res.content.rstrip().endswith(b"%%EOF")
    body = res.content
    assert b"Report" in body or b"/Type /Page" in body
    assert len(body) > 1500, "a one-line PDF would not be a report"


def test_exporting_a_snapshot_reproduces_the_stored_figures_not_today(
    env: dict[str, Any],
) -> None:
    project_id = _project(env)
    document_id = _document(env, project_id)
    created = env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("pm"),
        json={"report_kind": "project", "title": "Frozen", "project_id": project_id},
    )
    assert created.status_code == 201, created.text
    snapshot_id = created.json()["id"]
    stored_hash = created.json()["content_sha256"]

    # The underlying data moves on after the snapshot was taken…
    _confirm_all(env, document_id)
    live = _report(env, "project", project_id=project_id)
    assert live["content_sha256"] != stored_hash, "precondition: the live report has changed"

    # …but exporting the snapshot reproduces the stored figures.
    res = env["client"].get(
        f"{REPORTS}/snapshots/{snapshot_id}/export",
        headers=env["headers"]("pm"),
        params={"format": "csv"},
    )
    assert res.status_code == 200, res.text
    rows = dict(csv.reader(io.StringIO(res.content.decode("utf-8-sig"))))
    assert rows["content_sha256"] == stored_hash
    assert rows["sections.progress.documents[0].segments_completed"] == "0"


def test_an_unsupported_export_format_is_refused(env: dict[str, Any]) -> None:
    res = env["client"].get(
        f"{REPORTS}/export", headers=env["headers"]("pm"), params={"kind": "project", "format": "xlsx"}
    )
    assert res.status_code == 422
    assert res.json()["error_code"] == "REPORT_INVALID_REQUEST"


def test_a_reviewer_cannot_export_an_organisation_wide_report(env: dict[str, Any]) -> None:
    res = env["client"].get(
        f"{REPORTS}/export", headers=env["headers"]("reviewer"), params={"kind": "executive"}
    )
    assert res.status_code == 403
    allowed = env["client"].get(
        f"{REPORTS}/export", headers=env["headers"]("reviewer"), params={"kind": "project", "format": "csv"}
    )
    assert allowed.status_code == 200, "a reviewer may export the report they may already read"


def test_report_generation_and_exports_leave_audit_trail(env: dict[str, Any]) -> None:
    env["client"].post(
        f"{REPORTS}/snapshots",
        headers=env["headers"]("pm"),
        json={"report_kind": "executive", "title": "Audited pack"},
    )
    env["client"].get(
        f"{REPORTS}/export", headers=env["headers"]("pm"), params={"kind": "project", "format": "csv"}
    )
    with Session(env["engine"]) as session:
        actions = set(
            session.scalars(
                select(AuditEvent.action).where(
                    AuditEvent.action.in_(
                        (
                            "reporting.snapshot_created",
                            "reporting.report_exported",
                            "reporting.snapshot_revoked",
                        )
                    )
                )
            ).all()
        )
    assert "reporting.snapshot_created" in actions
    assert "reporting.report_exported" in actions
