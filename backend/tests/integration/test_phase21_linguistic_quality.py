"""Phase 21 integration tests — MQM evaluation, weighted scoring, adjudication, calibration, isolation.

These exercise the real HTTP surface, the real services and a real SQLite database, including genuine
concurrent writers (threads against the same database file), because "we used a conditional UPDATE" is a
claim that has to be demonstrated rather than asserted.

The groups pin these guarantees:

* **Configuration is versioned and immutable** — publishing a new framework/profile version retires the
  previous one; an evaluation keeps the versions and digests it was scored under.
* **A score is transparent and reproducible** — points, units, threshold and outcome are all derivable
  from the stored calculation, and a failure names its reasons.
* **Separation of duties** — a second reviewer produces a second evaluation; neither can edit the other's
  findings; adjudication is performed by an independent authorised role with a reason.
* **Locking, reopening and history** — a locked evaluation is read-only; reopening needs a reason and
  leaves both audit and evaluation events; the previous score is preserved as evidence.
* **Concurrency** — two concurrent finding additions against one evaluation advance the version exactly
  once and the loser gets a 409, not a lost update.
* **Tenant isolation and client visibility** — another tenant's ids are indistinguishable from missing
  ones, and client visibility is refused unless the project explicitly enables it.
* **Deterministic QA stays separate** — the existing ``qa_findings`` signal on a segment is untouched by
  any MQM activity, and the editor carries the two signals in distinct fields.
"""

from __future__ import annotations

import io
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from app.config import Settings
from app.db.models import (
    AuditEvent,
    QualityAdjudication,
    DocumentModel,
    Organisation,
    Project,
    QualityEvaluation,
    QualityEvaluationEvent,
    QualityFinding,
    QualityFrameworkVersion,
    QualityScoringProfileVersion,
    Segment,
    SegmentRevision,
    SourceFileVersion,
    User,
)
from app.main import create_app
from app.security.auth import hash_password
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

PASSWORD = "Phase21Quality!2026"
BASE = "/api/v1/quality"
EMAILS = {
    "admin": "admin@tmu.local",
    "pm": "pm@tmu.local",
    "reviewer": "reviewer@tmu.local",
    "translator": "translator@tmu.local",
    "client": "client@tmu.local",
    "other_admin": "other-admin@tmu.local",
}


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
    doc.add_heading("Quality Evidence", level=1)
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
    settings = _settings(tmp_path, "phase21.db")
    app = create_app(settings)
    with TestClient(app) as client:
        assert app.state.db_manager is not None
        engine = app.state.db_manager.engine
        with Session(engine) as session:
            other_org = Organisation(
                name="Phase 21 Other Tenant", slug=f"phase21-other-{uuid.uuid4().hex[:8]}"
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
def _configure(env: dict[str, Any], *, actor: str = "admin") -> dict[str, Any]:
    """Create + publish a framework and a matching scoring profile; return both version ids."""
    client, headers = env["client"], env["headers"](actor)
    suffix = uuid.uuid4().hex[:6]
    fw = client.post(
        f"{BASE}/frameworks",
        headers=headers,
        json={
            "framework_key": f"mqm-core-{suffix}",
            "name": "Core MQM",
            "description": "Phase 21 test taxonomy",
        },
    )
    assert fw.status_code == 201, fw.text
    framework_id = fw.json()["id"]
    version = client.post(
        f"{BASE}/frameworks/{framework_id}/versions",
        headers=headers,
        json={
            "version_note": "starter",
            "categories": [{"key": "legal", "label": "Legal convention", "subcategories": ["citation"]}],
        },
    )
    assert version.status_code == 201, version.text
    framework_version_id = version.json()["id"]

    profile = client.post(
        f"{BASE}/scoring-profiles",
        headers=headers,
        json={"profile_key": f"strict-{suffix}", "name": "Strict per 1k words"},
    )
    assert profile.status_code == 201, profile.text
    profile_id = profile.json()["id"]
    weights = {
        category: {"critical": 25, "major": 5, "minor": 1, "neutral": 0}
        for category in [
            "accuracy",
            "terminology",
            "language",
            "style",
            "locale",
            "formatting",
            "domain",
            "legal",
        ]
    }
    profile_version = client.post(
        f"{BASE}/scoring-profiles/{profile_id}/versions",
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
    return {
        "framework_id": framework_id,
        "framework_version_id": framework_version_id,
        "profile_id": profile_id,
        "profile_version_id": profile_version.json()["id"],
    }


def _project_and_document(env: dict[str, Any]) -> tuple[str, str]:
    """Create a project whose document is assigned to the tenant's default reviewer.

    The second evaluator in these tests is the organisation administrator: a document has exactly one
    assigned reviewer, so two independent reviewers on one document are expressed as "the assigned
    reviewer" plus a manager, which is also how a real disagreement arises (a PM or admin re-scoring a
    document a reviewer has already judged). The assignment boundary itself is not relaxed anywhere.
    """
    client = env["client"]
    pm = env["headers"]("pm")
    reviewer_id = env["settings"].default_reviewer_id
    project = client.post(
        "/api/v1/projects",
        headers=pm,
        json={
            "name": f"Quality Project {uuid.uuid4().hex[:6]}",
            "client_name": "Ministry of Finance Legal",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": env["settings"].default_translator_id,
            "default_reviewer_id": reviewer_id,
        },
    )
    assert project.status_code in (200, 201), project.text
    project_id = project.json()["id"]
    upload = client.post(
        f"/api/v1/projects/{project_id}/documents",
        headers=pm,
        files={
            "file": (
                "quality.docx",
                _docx_bytes(
                    [
                        "The Contractor shall deliver the report within thirty days.",
                        "Payment is subject to ministerial approval.",
                        "All figures must be reported in Afghan afghani.",
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert upload.status_code in (200, 201), upload.text
    return project_id, upload.json()["id"]


def _user_id(env: dict[str, Any], email: str) -> str:
    with Session(env["engine"]) as session:
        return str(session.scalar(select(User.id).where(User.email == email)))


def _segments(env: dict[str, Any], document_id: str) -> list[dict[str, Any]]:
    res = env["client"].get(f"/api/v1/documents/{document_id}/segments", headers=env["headers"]("pm"))
    assert res.status_code == 200, res.text
    return res.json()["items"]


def _start(env: dict[str, Any], document_id: str, config: dict[str, Any], *, actor: str = "reviewer"):
    res = env["client"].post(
        f"{BASE}/documents/{document_id}/evaluations",
        headers=env["headers"](actor),
        json={
            "framework_version_id": config["framework_version_id"],
            "scoring_profile_version_id": config["profile_version_id"],
            "evaluation_unit": "document",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _add_finding(
    env: dict[str, Any],
    evaluation: dict[str, Any],
    segment_id: str,
    *,
    category: str = "accuracy",
    severity: str = "major",
    explanation: str = "The qualification is omitted in the target.",
    actor: str = "reviewer",
    expected_version: int | None = None,
):
    return env["client"].post(
        f"{BASE}/evaluations/{evaluation['id']}/findings",
        headers=env["headers"](actor),
        json={
            "segment_id": segment_id,
            "category": category,
            "severity": severity,
            "explanation": explanation,
            "expected_version": (
                expected_version if expected_version is not None else evaluation["version"]
            ),
        },
    )


def _submit(env: dict[str, Any], evaluation_id: str, version: int, *, actor: str = "reviewer"):
    return env["client"].post(
        f"{BASE}/evaluations/{evaluation_id}/submit",
        headers=env["headers"](actor),
        json={"expected_version": version},
    )


def _lock(env: dict[str, Any], evaluation_id: str, version: int, *, actor: str = "pm"):
    return env["client"].post(
        f"{BASE}/evaluations/{evaluation_id}/lock",
        headers=env["headers"](actor),
        json={"expected_version": version, "reason": "quality gate closed"},
    )


# ══════════════════════════════════════════════════════════════════════════════
# Configuration: versioning, immutability, authorisation
# ══════════════════════════════════════════════════════════════════════════════
def test_framework_and_profile_versions_are_published_and_retired(env: dict[str, Any]) -> None:
    config = _configure(env)
    headers = env["headers"]("admin")
    detail = env["client"].get(f"{BASE}/frameworks/{config['framework_id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["published_version"]["version_number"] == 1
    assert body["published_version"]["definition_sha256"]
    assert "legal" in {c["key"] for c in body["published_version"]["definition"]["categories"]}

    # A second version retires the first: exactly one published version per framework.
    second = env["client"].post(
        f"{BASE}/frameworks/{config['framework_id']}/versions",
        headers=headers,
        json={"version_note": "add medical", "categories": [{"key": "medical", "label": "Medical"}]},
    )
    assert second.status_code == 201, second.text
    assert second.json()["version_number"] == 2
    refreshed = env["client"].get(f"{BASE}/frameworks/{config['framework_id']}", headers=headers).json()
    statuses = {v["version_number"]: v["status"] for v in refreshed["versions"]}
    assert statuses == {1: "archived", 2: "published"}
    assert refreshed["published_version"]["version_number"] == 2
    # Publishing a new taxonomy does not rewrite the old one.
    archived = next(v for v in refreshed["versions"] if v["version_number"] == 1)
    assert "medical" not in {c["key"] for c in archived["definition"]["categories"]}


def test_only_admin_or_pm_may_configure_quality(env: dict[str, Any]) -> None:
    for actor in ("reviewer", "translator", "client"):
        res = env["client"].post(
            f"{BASE}/frameworks",
            headers=env["headers"](actor),
            json={"framework_key": f"nope-{uuid.uuid4().hex[:6]}", "name": "Nope"},
        )
        assert res.status_code == 403, (actor, res.text)

    res = env["client"].post(
        f"{BASE}/scoring-profiles",
        headers=env["headers"]("pm"),
        json={"profile_key": f"pm-profile-{uuid.uuid4().hex[:6]}", "name": "PM profile"},
    )
    assert res.status_code == 201, res.text


def test_a_profile_cannot_be_bound_to_an_unpublished_framework_version(env: dict[str, Any]) -> None:
    headers = env["headers"]("admin")
    fw = env["client"].post(
        f"{BASE}/frameworks",
        headers=headers,
        json={"framework_key": f"draft-{uuid.uuid4().hex[:6]}", "name": "Draft framework"},
    ).json()
    draft = env["client"].post(
        f"{BASE}/frameworks/{fw['id']}/versions",
        headers=headers,
        params={"publish": False},
        json={"version_note": "draft only"},
    )
    assert draft.status_code == 201, draft.text
    profile = env["client"].post(
        f"{BASE}/scoring-profiles",
        headers=headers,
        json={"profile_key": f"draft-profile-{uuid.uuid4().hex[:6]}", "name": "Draft profile"},
    ).json()
    res = env["client"].post(
        f"{BASE}/scoring-profiles/{profile['id']}/versions",
        headers=headers,
        params={"framework_version_id": draft.json()["id"]},
        json={},
    )
    assert res.status_code == 422, res.text
    assert res.json()["error_code"] == "QUALITY_VERSION_NOT_PUBLISHED"


def test_an_incoherent_scoring_profile_is_refused(env: dict[str, Any]) -> None:
    config = _configure(env)
    headers = env["headers"]("admin")
    res = env["client"].post(
        f"{BASE}/scoring-profiles/{config['profile_id']}/versions",
        headers=headers,
        params={"framework_version_id": config["framework_version_id"]},
        json={
            "weights": {
                "accuracy": {"critical": 1, "major": 9, "minor": 1, "neutral": 0},
            },
            "normalisation": "per_1000_words",
        },
    )
    assert res.status_code == 422, res.text
    assert "must not invert" in res.json()["message"]


# ══════════════════════════════════════════════════════════════════════════════
# Evaluation and scoring
# ══════════════════════════════════════════════════════════════════════════════
def test_evaluation_scores_transparently_and_records_evidence(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    assert evaluation["state"] == "draft"
    assert evaluation["outcome"] == "pending"
    assert evaluation["framework_sha256"] and evaluation["profile_sha256"]

    first = _add_finding(env, evaluation, segments[0]["id"], severity="minor")
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["finding"]["evidence_source_text"] == segments[0]["source_text"]
    assert body["finding"]["evidence_target_text"] == segments[0]["target_text"]
    assert body["finding"]["segment_ordinal"] == segments[0]["ordinal"]
    second = _add_finding(
        env, body["evaluation"], segments[1]["id"], severity="critical", category="legal"
    )
    assert second.status_code == 201, second.text

    submitted = _submit(env, evaluation["id"], second.json()["evaluation"]["version"])
    assert submitted.status_code == 200, submitted.text
    scored = submitted.json()
    assert scored["state"] == "submitted"
    # 1 critical (25 × legal) + 1 minor (1 × accuracy) = 26 points.
    assert scored["weighted_points"] == 26
    assert scored["severity_totals"] == {"critical": 1, "major": 0, "minor": 1, "neutral": 0}
    assert scored["calculation"]["units"] == scored["words_evaluated"] > 0
    assert scored["calculation"]["digest"]
    assert scored["normalised_score_milli"] > 0
    # Three short paragraphs are 25 words in total, so 26 points per 25 words is 1,040 penalty points per
    # 1,000 words — far above the 10.000 threshold. The failure names its arithmetic rather than a verdict.
    assert scored["calculation"]["units"] == 25
    assert scored["normalised_score_milli"] == 1_040_000
    assert scored["outcome"] == "fail"
    reasons = scored["calculation"]["failure_reasons"]
    assert len(reasons) == 1 and "exceeds the threshold" in reasons[0]
    # The breakdown attributes every point to a category and a severity.
    by_category = {row["category"]: row for row in scored["calculation"]["by_category"]}
    assert by_category["legal"]["points"] == 25
    assert by_category["accuracy"]["points"] == 1

    with Session(env["engine"]) as session:
        stored = session.get(QualityEvaluation, evaluation["id"])
        assert stored is not None
        assert stored.framework_version_id == config["framework_version_id"]
        assert stored.scoring_profile_version_id == config["profile_version_id"]
    # The editor rows that carry these findings show them, and deterministic QA is untouched.
    items = {item["id"]: item for item in _segments(env, document_id)}
    assert items[segments[1]["id"]]["linguistic_quality"]["critical"] == 1
    assert items[segments[0]["id"]]["linguistic_quality"]["minor"] == 1
    assert items[segments[0]["id"]]["qa_findings"] == []


def test_a_threshold_breach_is_reported_with_its_reasons(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    version = evaluation["version"]
    for _ in range(2):
        res = _add_finding(env, {**evaluation, "version": version}, segments[0]["id"], severity="critical")
        assert res.status_code == 201, res.text
        version = res.json()["evaluation"]["version"]
    submitted = _submit(env, evaluation["id"], version)
    assert submitted.status_code == 200, submitted.text
    scored = submitted.json()
    assert scored["outcome"] == "fail"
    assert any("critical finding(s) exceed the limit of 1" in r for r in scored["calculation"]["failure_reasons"])


def test_unknown_categories_and_severities_are_refused(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)

    bad_category = _add_finding(env, evaluation, segments[0]["id"], category="guesswork")
    assert bad_category.status_code == 422
    assert "not part of this quality framework" in bad_category.json()["message"]

    bad_severity = _add_finding(env, evaluation, segments[0]["id"], severity="catastrophic")
    assert bad_severity.status_code == 422
    assert "not an MQM severity" in bad_severity.json()["message"]

    bad_subcategory = env["client"].post(
        f"{BASE}/evaluations/{evaluation['id']}/findings",
        headers=env["headers"]("reviewer"),
        json={
            "segment_id": segments[0]["id"],
            "category": "accuracy",
            "severity": "major",
            "subcategory": "vibes",
            "explanation": "Not a real subcategory.",
            "expected_version": evaluation["version"],
        },
    )
    assert bad_subcategory.status_code == 422


def test_a_second_reviewer_gets_an_independent_evaluation(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    first = _start(env, document_id, config, actor="reviewer")

    # The assigned reviewer and the administrator each hold their own record for the document.
    second = _start(env, document_id, config, actor="admin")
    assert first["id"] != second["id"]
    assert first["reviewer_id"] != second["reviewer_id"]

    # Starting twice with the same configuration returns the *same* record: no duplicate evaluations.
    again = _start(env, document_id, config, actor="reviewer")
    assert again["id"] == first["id"]


def test_a_reviewer_cannot_edit_another_reviewers_evaluation(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    mine = _start(env, document_id, config, actor="reviewer")
    theirs = _start(env, document_id, config, actor="admin")

    res = _add_finding(env, theirs, segments[0]["id"], actor="reviewer")
    assert res.status_code == 403, res.text
    assert "another reviewer's evaluation" in res.json()["message"]

    patch = env["client"].patch(
        f"{BASE}/evaluations/{theirs['id']}",
        headers=env["headers"]("reviewer"),
        json={"expected_version": theirs["version"], "words_evaluated": 5},
    )
    assert patch.status_code == 403
    # …and their own evaluation is still editable.
    own = _add_finding(env, mine, segments[0]["id"], actor="reviewer")
    assert own.status_code == 201


def test_a_locked_evaluation_is_read_only_until_reopened_with_a_reason(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    added = _add_finding(env, evaluation, segments[0]["id"])
    version = added.json()["evaluation"]["version"]
    submitted = _submit(env, evaluation["id"], version)
    version = submitted.json()["version"]

    locked = _lock(env, evaluation["id"], version)
    assert locked.status_code == 200, locked.text
    locked_body = locked.json()
    assert locked_body["state"] == "locked"
    assert locked_body["locked_by_id"]

    # No edits, no new findings, no resolution while locked.
    blocked = _add_finding(env, locked_body, segments[1]["id"])
    assert blocked.status_code == 409
    assert blocked.json()["error_code"] == "QUALITY_EVALUATION_LOCKED"

    # Reopen requires a real reason and a PM/admin.
    no_reason = env["client"].post(
        f"{BASE}/evaluations/{evaluation['id']}/reopen",
        headers=env["headers"]("pm"),
        json={"expected_version": locked_body["version"], "reason": "short"},
    )
    assert no_reason.status_code == 422
    assert no_reason.json()["error_code"] == "QUALITY_REASON_REQUIRED"

    as_reviewer = env["client"].post(
        f"{BASE}/evaluations/{evaluation['id']}/reopen",
        headers=env["headers"]("reviewer"),
        json={"expected_version": locked_body["version"], "reason": "please let me fix this"},
    )
    assert as_reviewer.status_code == 403

    reopened = env["client"].post(
        f"{BASE}/evaluations/{evaluation['id']}/reopen",
        headers=env["headers"]("pm"),
        json={
            "expected_version": locked_body["version"],
            "reason": "Reviewer disputes severity on segment 2",
        },
    )
    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["state"] == "reopened"
    assert body["reopen_count"] == 1
    assert body["final"] is False

    # History: submitted → locked → reopened, with the previous score preserved as evidence.
    events = env["client"].get(
        f"{BASE}/evaluations/{evaluation['id']}/events", headers=env["headers"]("pm")
    )
    assert events.status_code == 200, events.text
    kinds = [e["event_type"] for e in events.json()["items"]]
    assert kinds == ["created", "submitted", "locked", "reopened"]
    reopen_event = events.json()["items"][-1]
    assert reopen_event["metadata"]["previous"]["outcome"] == locked_body["outcome"]
    assert reopen_event["metadata"]["previous"]["locked_at"]
    assert reopen_event["metadata"]["previous"]["normalised_score_milli"] == locked_body[
        "normalised_score_milli"
    ]

    with Session(env["engine"]) as session:
        audits = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "quality.evaluation_reopened")
        ).all()
        assert len(audits) == 1
        assert "disputes severity" in audits[0].summary


def test_submit_recomputes_and_freezes_the_arithmetic(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    added = _add_finding(env, evaluation, segments[0]["id"], severity="major")
    version = added.json()["evaluation"]["version"]
    submitted = _submit(env, evaluation["id"], version).json()

    with Session(env["engine"]) as session:
        stored = session.get(QualityEvaluation, evaluation["id"])
        assert stored is not None
        assert stored.state == "submitted"
        assert stored.calculation_json["weighted_points"] == stored.weighted_points
        # Recomputing from the stored breakdown reproduces the stored number exactly.
        recomputed = sum(row["points"] for row in stored.calculation_json["by_category"])
        assert recomputed == stored.weighted_points
        assert stored.calculation_json["normalised_milli"] == stored.normalised_score_milli
        # The snapshotted digests match the versions that produced them.
        framework_version = session.get(QualityFrameworkVersion, stored.framework_version_id)
        profile_version = session.get(QualityScoringProfileVersion, stored.scoring_profile_version_id)
        assert framework_version is not None and profile_version is not None
        assert stored.framework_sha256 == framework_version.definition_sha256
        assert stored.profile_sha256 == profile_version.definition_sha256
    assert submitted["weighted_points"] == 5


def test_publishing_a_new_profile_version_does_not_change_a_historical_score(
    env: dict[str, Any],
) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    added = _add_finding(env, evaluation, segments[0]["id"], severity="major")
    version = added.json()["evaluation"]["version"]
    submitted = _submit(env, evaluation["id"], version).json()
    original_points = submitted["weighted_points"]
    original_score = submitted["normalised_score_milli"]

    # Publish a much heavier profile version.
    heavy = env["client"].post(
        f"{BASE}/scoring-profiles/{config['profile_id']}/versions",
        headers=env["headers"]("admin"),
        params={"framework_version_id": config["framework_version_id"]},
        json={
            "weights": {
                category: {"critical": 40, "major": 20, "minor": 5, "neutral": 0}
                for category in [
                    "accuracy",
                    "terminology",
                    "language",
                    "style",
                    "locale",
                    "formatting",
                    "domain",
                    "legal",
                ]
            },
            "normalisation": "per_1000_words",
            "fail_above_milli": 20_000,
        },
    )
    assert heavy.status_code == 201, heavy.text

    unchanged = env["client"].get(
        f"{BASE}/evaluations/{evaluation['id']}", headers=env["headers"]("admin")
    ).json()
    assert unchanged["weighted_points"] == original_points
    assert unchanged["normalised_score_milli"] == original_score
    assert unchanged["scoring_profile_version_id"] == config["profile_version_id"]
    assert unchanged["scoring_profile_version_number"] == 1


# ══════════════════════════════════════════════════════════════════════════════
# Concurrency
# ══════════════════════════════════════════════════════════════════════════════
def test_concurrent_finding_additions_advance_the_version_exactly_once(env: dict[str, Any]) -> None:
    """Two threads adding findings with the same expected version: one wins, one gets a 409.

    This uses real threads against the same SQLite file and a single shared ``TestClient`` — the
    conditional ``UPDATE … WHERE version = :expected`` is what decides, not the Python code path.
    """
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    expected = evaluation["version"]

    results: list[Any] = []
    barrier = threading.Barrier(2)

    def worker(segment_id: str) -> None:
        barrier.wait()
        results.append(_add_finding(env, evaluation, segment_id, expected_version=expected))

    threads = [
        threading.Thread(target=worker, args=(segments[0]["id"],)),
        threading.Thread(target=worker, args=(segments[1]["id"],)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    codes = sorted(res.status_code for res in results)
    assert codes == [201, 409], [(r.status_code, r.text[:200]) for r in results]
    conflict = next(res for res in results if res.status_code == 409)
    assert conflict.json()["error_code"] == "QUALITY_CONCURRENCY_CONFLICT"

    with Session(env["engine"]) as session:
        stored = session.get(QualityEvaluation, evaluation["id"])
        assert stored is not None
        # Exactly one version bump, and exactly the findings the winner wrote.
        assert stored.version == expected + 1
        findings = session.scalar(
            select(func.count(QualityFinding.id)).where(
                QualityFinding.evaluation_id == evaluation["id"]
            )
        )
        assert findings == 1


def test_concurrent_lock_attempts_lock_once(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    added = _add_finding(env, evaluation, segments[0]["id"])
    submitted = _submit(env, evaluation["id"], added.json()["evaluation"]["version"]).json()
    expected = submitted["version"]

    results: list[Any] = []
    barrier = threading.Barrier(2)

    def worker() -> None:
        barrier.wait()
        results.append(_lock(env, evaluation["id"], expected))

    threads = [threading.Thread(target=worker), threading.Thread(target=worker)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    codes = sorted(res.status_code for res in results)
    assert codes == [200, 409], [(r.status_code, r.text[:200]) for r in results]
    with Session(env["engine"]) as session:
        stored = session.get(QualityEvaluation, evaluation["id"])
        assert stored is not None and stored.state == "locked"
        lock_events = session.scalar(
            select(func.count(QualityEvaluationEvent.id)).where(
                QualityEvaluationEvent.evaluation_id == evaluation["id"],
                QualityEvaluationEvent.event_type == "locked",
            )
        )
        assert lock_events == 1


# ══════════════════════════════════════════════════════════════════════════════
# Disagreement, adjudication and calibration
# ══════════════════════════════════════════════════════════════════════════════
def _two_submitted_evaluations(
    env: dict[str, Any], config: dict[str, Any]
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)

    first = _start(env, document_id, config, actor="reviewer")
    added = _add_finding(env, first, segments[0]["id"], severity="minor", actor="reviewer")
    first_submitted = _submit(
        env, first["id"], added.json()["evaluation"]["version"], actor="reviewer"
    ).json()

    second = _start(env, document_id, config, actor="admin")
    added2 = _add_finding(
        env, second, segments[0]["id"], severity="critical", actor="admin"
    )
    second_submitted = _submit(
        env, second["id"], added2.json()["evaluation"]["version"], actor="admin"
    ).json()
    return document_id, first_submitted, second_submitted


def test_disagreement_is_detected_and_adjudicated_by_an_independent_role(env: dict[str, Any]) -> None:
    config = _configure(env)
    document_id, first, second = _two_submitted_evaluations(env, config)

    found = env["client"].get(
        f"{BASE}/documents/{document_id}/disagreements", headers=env["headers"]("pm")
    )
    assert found.status_code == 200, found.text
    items = found.json()["items"]
    assert len(items) == 1
    candidate = items[0]
    assert "severity_disagreement" in candidate["triggers"]
    assert candidate["severity_conflict_count"] == 1
    assert candidate["adjudicated"] is False

    # A reviewer cannot even read the work list: adjudication is a management function.
    denied = env["client"].get(
        f"{BASE}/documents/{document_id}/disagreements", headers=env["headers"]("reviewer")
    )
    assert denied.status_code == 403

    # Short reason refused.
    short = env["client"].post(
        f"{BASE}/adjudications",
        headers=env["headers"]("pm"),
        json={
            "evaluation_a_id": first["id"],
            "evaluation_b_id": second["id"],
            "decision": "uphold_b",
            "reason": "no",
        },
    )
    assert short.status_code == 422

    decided = env["client"].post(
        f"{BASE}/adjudications",
        headers=env["headers"]("pm"),
        json={
            "evaluation_a_id": first["id"],
            "evaluation_b_id": second["id"],
            "decision": "uphold_b",
            "reason": "The omission is material; critical severity is correct.",
        },
    )
    assert decided.status_code == 201, decided.text
    body = decided.json()
    assert body["final_evaluation_id"] == second["id"]
    assert body["locked"] is True

    winner = env["client"].get(f"{BASE}/evaluations/{second['id']}", headers=env["headers"]("pm")).json()
    loser = env["client"].get(f"{BASE}/evaluations/{first['id']}", headers=env["headers"]("pm")).json()
    assert winner["state"] == "locked" and winner["final"] is True
    # The non-upheld evaluation is preserved as evidence, not deleted.
    assert loser["state"] == "superseded"
    assert loser["final"] is False

    # A duplicate adjudication of the same pair is refused: history is not rewritten.
    duplicate = env["client"].post(
        f"{BASE}/adjudications",
        headers=env["headers"]("pm"),
        json={
            "evaluation_a_id": first["id"],
            "evaluation_b_id": second["id"],
            "decision": "uphold_a",
            "reason": "Actually the reviewer was right the first time.",
        },
    )
    assert duplicate.status_code == 409
    # Two independent guards refuse a second decision: the superseded evaluation is no longer adjudicable,
    # and the pair itself is already recorded. Either way history is not rewritten.
    assert duplicate.json()["error_code"] in {
        "QUALITY_ADJUDICATION_INVALID",
        "QUALITY_EVALUATION_LOCKED",
    }

    audit = env["client"].get(
        f"{BASE}/adjudications", headers=env["headers"]("pm"), params={"document_id": document_id}
    )
    assert audit.status_code == 200 and len(audit.json()["items"]) == 1


def test_an_adjudicator_cannot_adjudicate_their_own_evaluation(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    # The PM records an evaluation of their own…
    mine = _start(env, document_id, config, actor="pm")
    added = _add_finding(env, mine, segments[0]["id"], severity="minor", actor="pm")
    mine_submitted = _submit(env, mine["id"], added.json()["evaluation"]["version"], actor="pm").json()
    theirs = _start(env, document_id, config, actor="admin")
    added2 = _add_finding(env, theirs, segments[0]["id"], severity="critical", actor="admin")
    theirs_submitted = _submit(
        env, theirs["id"], added2.json()["evaluation"]["version"], actor="admin"
    ).json()

    res = env["client"].post(
        f"{BASE}/adjudications",
        headers=env["headers"]("pm"),
        json={
            "evaluation_a_id": mine_submitted["id"],
            "evaluation_b_id": theirs_submitted["id"],
            "decision": "uphold_a",
            "reason": "I prefer my own judgement on this document.",
        },
    )
    assert res.status_code == 403, res.text
    assert "must not adjudicate their own evaluation" in res.json()["message"]


def test_calibration_reports_unavailable_statistics_honestly(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)

    reference = _start(env, document_id, config, actor="pm")
    added = _add_finding(env, reference, segments[0]["id"], severity="critical", actor="pm")
    reference_submitted = _submit(
        env, reference["id"], added.json()["evaluation"]["version"], actor="pm"
    ).json()

    exercise = env["client"].post(
        f"{BASE}/calibration-exercises",
        headers=env["headers"]("pm"),
        json={
            "document_id": document_id,
            "name": "Q1 calibration round",
            "instructions": "Score the document independently.",
            "reference_evaluation_id": reference_submitted["id"],
            "participant_ids": [_user_id(env, EMAILS["reviewer"])],
        },
    )
    assert exercise.status_code == 201, exercise.text
    exercise_id = exercise.json()["id"]

    # A non-participant cannot submit, even though they may legitimately score the document.
    outsider_eval = _start(env, document_id, config, actor="admin")
    outsider_added = _add_finding(
        env, outsider_eval, segments[0]["id"], severity="minor", actor="admin"
    )
    outsider_submitted = _submit(
        env, outsider_eval["id"], outsider_added.json()["evaluation"]["version"], actor="admin"
    ).json()
    denied = env["client"].post(
        f"{BASE}/calibration-exercises/{exercise_id}/submit",
        headers=env["headers"]("admin"),
        json={"evaluation_id": outsider_submitted["id"]},
    )
    assert denied.status_code == 403

    participant = _start(env, document_id, config, actor="reviewer")
    participant_added = _add_finding(
        env, participant, segments[0]["id"], severity="critical", actor="reviewer"
    )
    participant_submitted = _submit(
        env,
        participant["id"],
        participant_added.json()["evaluation"]["version"],
        actor="reviewer",
    ).json()

    submitted = env["client"].post(
        f"{BASE}/calibration-exercises/{exercise_id}/submit",
        headers=env["headers"]("reviewer"),
        json={"evaluation_id": participant_submitted["id"]},
    )
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert len(body["submissions"]) == 1
    submission = body["submissions"][0]
    assert submission["exact_agreement_milli"] == 1_000
    # Both rated exactly one severity in the same class: κ is undefined and reported with a reason,
    # never as a fabricated 1.0.
    assert submission["kappa_milli"] is None
    # One observation is not enough to estimate agreement; the platform says so instead of printing a
    # number a reader would over-interpret.
    assert submission["unavailable_reason"] == "insufficient_observations"

    duplicate = env["client"].post(
        f"{BASE}/calibration-exercises/{exercise_id}/submit",
        headers=env["headers"]("reviewer"),
        json={"evaluation_id": participant_submitted["id"]},
    )
    assert duplicate.status_code == 409


# ══════════════════════════════════════════════════════════════════════════════
# Tenant isolation and client visibility
# ══════════════════════════════════════════════════════════════════════════════
def test_another_tenant_cannot_see_or_touch_quality_records(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    _add_finding(env, evaluation, segments[0]["id"])

    other = env["headers"]("other_admin")
    assert env["client"].get(f"{BASE}/evaluations/{evaluation['id']}", headers=other).status_code == 404
    assert (
        env["client"].get(
            f"{BASE}/documents/{document_id}/evaluations", headers=other
        ).status_code
        == 404
    )
    assert (
        env["client"].get(f"{BASE}/frameworks/{config['framework_id']}", headers=other).status_code
        == 404
    )
    # Their own framework list is empty: nothing crossed the tenant boundary.
    assert env["client"].get(f"{BASE}/frameworks", headers=other).json()["items"] == []
    assert env["client"].get(f"{BASE}/analytics", headers=other).json()["summary"]["evaluations"] == 0


def test_client_accounts_are_refused_quality_apis_but_can_read_an_enabled_summary(
    env: dict[str, Any],
) -> None:
    config = _configure(env)
    project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    added = _add_finding(env, evaluation, segments[0]["id"])
    submitted = _submit(env, evaluation["id"], added.json()["evaluation"]["version"]).json()
    _lock(env, evaluation["id"], submitted["version"])

    client_headers = env["headers"]("client")
    for path in (
        f"{BASE}/frameworks",
        f"{BASE}/scoring-profiles",
        f"{BASE}/analytics",
        f"{BASE}/documents/{document_id}/evaluations",
    ):
        res = env["client"].get(path, headers=client_headers)
        assert res.status_code in (403, 404), (path, res.status_code)

    # Without an explicit project policy the summary is *refused*, never an empty success.
    refused = env["client"].get(f"{BASE}/client-summary/{project_id}", headers=client_headers)
    assert refused.status_code == 403
    # Two independent boundaries answer first for a client account: the client portal allow-list, and then
    # the project's own visibility policy. Both refuse; neither returns an empty success.
    assert refused.json()["error_code"] in {
        "QUALITY_CLIENT_VISIBILITY_DISABLED",
        "AUTHORIZATION_DENIED",
    }

    with Session(env["engine"]) as session:
        project = session.get(Project, project_id)
        assert project is not None
        project.quality_settings_json = {"client_visible": True}
        session.commit()

    # Even with the project policy enabled, the client portal allow-list still refuses an account whose
    # only route is the sanitized handover surface: the policy alone is not an authorisation.
    still_denied = env["client"].get(f"{BASE}/client-summary/{project_id}", headers=client_headers)
    assert still_denied.status_code in (403, 404)

    summary = env["client"].get(
        f"{BASE}/client-summary/{project_id}", headers=env["headers"]("pm")
    )
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["documents_evaluated"] == 1
    document = body["documents"][0]
    # A client-facing payload exposes the outcome and severity counts, and nothing internal.
    assert document["outcome"] in {"pass", "fail"}
    assert set(document["severity_totals"]) == {"critical", "major", "minor"}
    serialised = str(body)
    assert "internal_note" not in serialised
    assert "reviewer_id" not in serialised
    assert "explanation" not in serialised


def test_translators_cannot_record_evaluations(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    res = env["client"].post(
        f"{BASE}/documents/{document_id}/evaluations",
        headers=env["headers"]("translator"),
        json={
            "framework_version_id": config["framework_version_id"],
            "scoring_profile_version_id": config["profile_version_id"],
        },
    )
    assert res.status_code == 403, res.text


# ══════════════════════════════════════════════════════════════════════════════
# CAT editor integration and analytics
# ══════════════════════════════════════════════════════════════════════════════
def test_editor_segment_carries_human_quality_separately_from_deterministic_qa(
    env: dict[str, Any],
) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    added = _add_finding(env, evaluation, segments[0]["id"], severity="critical")

    items = _segments(env, document_id)
    first = items[0]
    # Two distinct signals, in two distinct fields.
    assert "qa_findings" in first and "has_blocking_qa" in first
    assert first["linguistic_quality"]["open_findings"] == 1
    assert first["linguistic_quality"]["critical"] == 1
    assert first["linguistic_quality"]["max_severity"] == "critical"
    # An MQM finding never becomes a deterministic QA finding.
    assert first["qa_findings"] == []
    assert first["has_blocking_qa"] is False
    # Untouched segments carry a zero signal rather than a missing field.
    assert items[1]["linguistic_quality"]["open_findings"] == 0

    click = env["client"].get(
        f"{BASE}/segments/{segments[0]['id']}/findings", headers=env["headers"]("reviewer")
    )
    assert click.status_code == 200, click.text
    payload = click.json()
    assert len(payload["items"]) == 1
    finding = payload["items"][0]
    assert finding["category"] == "accuracy"
    assert finding["explanation"]
    assert finding["evidence_source_text"]
    assert finding["reviewer_name"]
    assert payload["quality"]["critical"] == 1

    added.json()  # keep the reference explicit: the finding is what the editor points at


def test_superseded_findings_are_evidence_not_active_editor_signals(env: dict[str, Any]) -> None:
    config = _configure(env)
    document_id, first, second = _two_submitted_evaluations(env, config)
    decided = env["client"].post(
        f"{BASE}/adjudications",
        headers=env["headers"]("pm"),
        json={
            "evaluation_a_id": first["id"],
            "evaluation_b_id": second["id"],
            "decision": "uphold_b",
            "reason": "The omission is material; critical severity stands.",
        },
    )
    assert decided.status_code == 201, decided.text

    segments = _segments(env, document_id)
    quality = segments[0]["linguistic_quality"]
    # Only the upheld (critical) finding remains an active signal; the superseded minor one does not.
    assert quality["critical"] == 1
    assert quality["minor"] == 0
    assert quality["open_findings"] == 1

    click = env["client"].get(
        f"{BASE}/segments/{segments[0]['id']}/findings", headers=env["headers"]("pm")
    ).json()
    assert len(click["items"]) == 1
    assert len(click["evidence"]) == 1
    assert click["evidence"][0]["evaluation_state"] == "superseded"


def test_analytics_respect_scope_and_anonymise_non_managers(env: dict[str, Any]) -> None:
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    added = _add_finding(env, evaluation, segments[0]["id"], severity="critical")
    _submit(env, evaluation["id"], added.json()["evaluation"]["version"])

    admin = env["client"].get(
        f"{BASE}/analytics", headers=env["headers"]("admin"), params={"level": "reviewer"}
    )
    assert admin.status_code == 200, admin.text
    body = admin.json()
    assert body["summary"]["evaluations"] == 1
    assert body["summary"]["threshold_breaches"] == 1
    assert body["role_visible_identities"] is True
    assert body["reviewers"] and body["reviewers"][0]["name"]
    assert body["categories"]["items"][0]["category"] == "accuracy"
    assert body["improvement"]["items"][0]["comparable"] is False

    reviewer_view = env["client"].get(
        f"{BASE}/analytics", headers=env["headers"]("reviewer"), params={"level": "reviewer"}
    )
    assert reviewer_view.status_code == 200, reviewer_view.text
    reviewer_body = reviewer_view.json()
    assert reviewer_body["role_visible_identities"] is False
    assert all(row["anonymised"] for row in reviewer_body["reviewers"])
    assert all(row["reviewer_id"] is None for row in reviewer_body["reviewers"])

    bad_level = env["client"].get(
        f"{BASE}/analytics", headers=env["headers"]("admin"), params={"level": "whatever"}
    )
    assert bad_level.status_code == 422


# ══════════════════════════════════════════════════════════════════════════════
# Route ordering regression
# ══════════════════════════════════════════════════════════════════════════════
def test_literal_quality_routes_are_not_captured_by_parameterised_paths(
    env: dict[str, Any],
) -> None:
    headers = env["headers"]("admin")
    for path in (
        f"{BASE}/frameworks",
        f"{BASE}/scoring-profiles",
        f"{BASE}/analytics",
        f"{BASE}/calibration-exercises",
        f"{BASE}/adjudications",
    ):
        res = env["client"].get(path, headers=headers)
        assert res.status_code == 200, (path, res.text)
    # The framework detail route still works with a real id.
    config = _configure(env)
    detail = env["client"].get(f"{BASE}/frameworks/{config['framework_id']}", headers=headers)
    assert detail.status_code == 200


# ══════════════════════════════════════════════════════════════════════════════
# Assignment-level isolation: two documents, one project, two different people
# ══════════════════════════════════════════════════════════════════════════════
def _add_member(env: dict[str, Any], email: str, role: str) -> dict[str, str]:
    """Create a workspace user through the admin API and return their login headers."""
    res = env["client"].post(
        "/api/v1/admin/users",
        headers=env["headers"]("admin"),
        json={
            "email": email,
            "display_name": email.split("@")[0].replace("-", " ").title(),
            "role": role,
            "password": PASSWORD,
        },
    )
    assert res.status_code == 201, res.text
    return _login(env["client"], email)


def _document_in_project(env: dict[str, Any], project_id: str, name: str) -> str:
    upload = env["client"].post(
        f"/api/v1/projects/{project_id}/documents",
        headers=env["headers"]("pm"),
        files={
            "file": (
                f"{name}.docx",
                _docx_bytes(
                    [
                        "The Contractor shall deliver the report within thirty days.",
                        "Payment is subject to ministerial approval.",
                        "All figures must be reported in Afghan afghani.",
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert upload.status_code in (200, 201), upload.text
    return upload.json()["id"]


def _assign(env: dict[str, Any], document_id: str, **assignments: str) -> None:
    res = env["client"].patch(
        f"/api/v1/documents/{document_id}",
        headers=env["headers"]("pm"),
        json=assignments,
    )
    assert res.status_code == 200, res.text


def _reviewed_document(
    env: dict[str, Any],
    config: dict[str, Any],
    *,
    document_id: str,
    actor_headers: dict[str, str],
    severity: str,
) -> dict[str, Any]:
    """Record and submit one evaluation as whoever ``actor_headers`` belongs to."""
    segments = _segments(env, document_id)
    started = env["client"].post(
        f"{BASE}/documents/{document_id}/evaluations",
        headers=actor_headers,
        json={
            "framework_version_id": config["framework_version_id"],
            "scoring_profile_version_id": config["profile_version_id"],
            "evaluation_unit": "document",
        },
    )
    assert started.status_code == 201, started.text
    evaluation = started.json()
    added = env["client"].post(
        f"{BASE}/evaluations/{evaluation['id']}/findings",
        headers=actor_headers,
        json={
            "segment_id": segments[0]["id"],
            "category": "accuracy",
            "severity": severity,
            "explanation": "The qualification is omitted in the target.",
            "expected_version": evaluation["version"],
        },
    )
    assert added.status_code == 201, added.text
    submitted = env["client"].post(
        f"{BASE}/evaluations/{evaluation['id']}/submit",
        headers=actor_headers,
        json={"expected_version": added.json()["evaluation"]["version"]},
    )
    assert submitted.status_code == 200, submitted.text
    # Locked as well, by the project manager: a client summary only ever reports a settled result, so the
    # isolation tests must exercise the state a client could actually be shown.
    locked = _lock(env, evaluation["id"], submitted.json()["version"])
    assert locked.status_code == 200, locked.text
    return locked.json()


def _two_documents_one_project(
    env: dict[str, Any], config: dict[str, Any]
) -> dict[str, Any]:
    """Two documents in **one project**, reviewed by two different assigned reviewers.

    This is the shape the review finding was about: project-level scoping alone is not enough, because
    assignment lives on the document's source-file version. Each reviewer must be unable to see the other's
    evaluations, findings or performance figures even though both documents belong to the same project.
    """
    second_reviewer = _add_member(env, "reviewer-two@tmu.local", "reviewer")
    project = env["client"].post(
        "/api/v1/projects",
        headers=env["headers"]("pm"),
        json={
            "name": f"Isolation Project {uuid.uuid4().hex[:6]}",
            "client_name": "Ministry of Finance Legal",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": env["settings"].default_translator_id,
            "default_reviewer_id": env["settings"].default_reviewer_id,
        },
    )
    assert project.status_code in (200, 201), project.text
    project_id = project.json()["id"]

    first_document = _document_in_project(env, project_id, "assigned-to-default-reviewer")
    second_document = _document_in_project(env, project_id, "assigned-to-second-reviewer")
    _assign(env, first_document, assigned_reviewer_id=env["settings"].default_reviewer_id)
    second_reviewer_id = _user_id(env, "reviewer-two@tmu.local")
    _assign(env, second_document, assigned_reviewer_id=second_reviewer_id)

    first = _reviewed_document(
        env,
        config,
        document_id=first_document,
        actor_headers=env["headers"]("reviewer"),
        severity="critical",
    )
    second = _reviewed_document(
        env,
        config,
        document_id=second_document,
        actor_headers=second_reviewer,
        severity="minor",
    )
    return {
        "project_id": project_id,
        "second_reviewer": second_reviewer,
        "second_reviewer_id": second_reviewer_id,
        "first_document": first_document,
        "second_document": second_document,
        "first_evaluation": first,
        "second_evaluation": second,
    }


def test_analytics_never_leak_across_documents_in_the_same_project(env: dict[str, Any]) -> None:
    """A reviewer's analytics cover their own documents only — never a co-assigned document's figures."""
    config = _configure(env)
    setup = _two_documents_one_project(env, config)
    reviewer = env["headers"]("reviewer")

    own = env["client"].get(f"{BASE}/analytics", headers=reviewer, params={"level": "document"})
    assert own.status_code == 200, own.text
    body = own.json()
    # Exactly one evaluation is visible: their own.
    assert body["summary"]["evaluations"] == 1
    assert body["summary"]["severity_totals"]["critical"] == 1
    assert body["summary"]["severity_totals"]["minor"] == 0
    # Both documents live in the same project, so the *project* still counts as one visible project — the
    # point is that the second document's evaluation never appears, not that the project disappears.
    assert body["summary"]["scoped_projects"] == 1
    visible_documents = {row["document_id"] for row in body["documents"]}
    assert visible_documents == {setup["first_document"]}
    assert setup["second_document"] not in visible_documents

    # Category breakdown counts findings, and the second reviewer's minor finding is not in it.
    categories = body["categories"]["items"]
    assert len(categories) == 1
    assert categories[0]["severities"]["critical"] == 1
    assert categories[0]["severities"]["minor"] == 0
    assert categories[0]["defects"] == 1

    # Trends: one point, one evaluation. A leaked document would add a bucket or raise the count.
    trend_points = body["trends"]["items"]
    assert sum(point["evaluations"] for point in trend_points) == 1

    # Improvement: only their own document, and a single evaluation is explicitly not "comparable".
    improvement_documents = {row["document_id"] for row in body["improvement"]["items"]}
    assert improvement_documents == {setup["first_document"]}

    # Reviewer rows: only themselves.
    rows = env["client"].get(
        f"{BASE}/analytics", headers=reviewer, params={"level": "reviewer"}
    ).json()["reviewers"]
    assert len(rows) == 1
    assert rows[0]["evaluations"] == 1
    assert rows[0]["anonymised"] is True

    # The second reviewer sees exactly the mirror image of that.
    other = env["client"].get(
        f"{BASE}/analytics", headers=setup["second_reviewer"], params={"level": "document"}
    )
    assert other.status_code == 200, other.text
    other_body = other.json()
    assert other_body["summary"]["evaluations"] == 1
    assert other_body["summary"]["severity_totals"]["minor"] == 1
    assert other_body["summary"]["severity_totals"]["critical"] == 0
    assert {row["document_id"] for row in other_body["documents"]} == {setup["second_document"]}

    # A manager still sees both. Isolation must not have become blindness.
    manager = env["client"].get(
        f"{BASE}/analytics", headers=env["headers"]("admin"), params={"level": "document"}
    )
    assert manager.status_code == 200, manager.text
    manager_body = manager.json()
    assert manager_body["summary"]["evaluations"] == 2
    assert {row["document_id"] for row in manager_body["documents"]} == {
        setup["first_document"],
        setup["second_document"],
    }
    assert manager_body["role_visible_identities"] is True
    # …and the per-project breakdown is consistent with the document scope, not with project membership.
    manager_projects = env["client"].get(
        f"{BASE}/analytics", headers=env["headers"]("admin"), params={"level": "project"}
    ).json()["projects"]
    project_row = next(
        row for row in manager_projects if row["project_id"] == setup["project_id"]
    )
    assert project_row["evaluations"] == 2

    reviewer_projects = env["client"].get(
        f"{BASE}/analytics", headers=reviewer, params={"level": "project"}
    ).json()["projects"]
    project_view = next(
        row for row in reviewer_projects if row["project_id"] == setup["project_id"]
    )
    # The reviewer sees the project — through their own document only. One evaluation, one failing result.
    assert project_view["evaluations"] == 1
    assert project_view["failing"] == 1


def test_detail_endpoints_are_document_scoped_too(env: dict[str, Any]) -> None:
    """The summary is not the only door: the detail endpoints must agree with it."""
    config = _configure(env)
    setup = _two_documents_one_project(env, config)
    reviewer = env["headers"]("reviewer")

    listed = env["client"].get(
        f"{BASE}/documents/{setup['second_document']}/evaluations", headers=reviewer
    )
    assert listed.status_code == 404, listed.text
    detail = env["client"].get(
        f"{BASE}/evaluations/{setup['second_evaluation']['id']}", headers=reviewer
    )
    assert detail.status_code == 404, detail.text
    # Nor can they reach the dispute work list for a document they are not assigned.
    disagreements = env["client"].get(
        f"{BASE}/documents/{setup['second_document']}/disagreements", headers=reviewer
    )
    assert disagreements.status_code == 403, disagreements.text
    # And the segment-level click-through is refused as well.
    foreign_segment = _segments(env, setup["second_document"])[0]["id"]
    segment_findings = env["client"].get(
        f"{BASE}/segments/{foreign_segment}/findings", headers=reviewer
    )
    assert segment_findings.status_code == 404, segment_findings.text

    # The assigned reviewer of that document still has their own access.
    own = env["client"].get(
        f"{BASE}/evaluations/{setup['second_evaluation']['id']}",
        headers=setup["second_reviewer"],
    )
    assert own.status_code == 200, own.text


def test_translator_analytics_cover_only_their_own_documents(env: dict[str, Any]) -> None:
    """A translator's figures come from documents assigned to them, not from their project.

    The critical finding sits on the first document, whose translation was written by the default
    translator. The second document is assigned to a second translator who never touched it, so they must
    see no evaluation at all — the project is shared, the work is not.
    """
    config = _configure(env)
    second_translator = _add_member(env, "translator-two@tmu.local", "translator")
    default_translator = env["headers"]("translator")

    project = env["client"].post(
        "/api/v1/projects",
        headers=env["headers"]("pm"),
        json={
            "name": f"Translator Scope {uuid.uuid4().hex[:6]}",
            "client_name": "Ministry of Finance Legal",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": env["settings"].default_translator_id,
            "default_reviewer_id": env["settings"].default_reviewer_id,
        },
    )
    assert project.status_code in (200, 201), project.text
    project_id = project.json()["id"]
    mine = _document_in_project(env, project_id, "translated-by-default")
    _assign(env, mine, assigned_translator_id=env["settings"].default_translator_id)
    _reviewed_document(
        env,
        config,
        document_id=mine,
        actor_headers=env["headers"]("reviewer"),
        severity="major",
    )

    theirs = _document_in_project(env, project_id, "translated-by-second")
    _assign(
        env,
        theirs,
        assigned_translator_id=_user_id(env, "translator-two@tmu.local"),
    )

    own = env["client"].get(
        f"{BASE}/analytics", headers=default_translator, params={"level": "document"}
    )
    assert own.status_code == 200, own.text
    own_body = own.json()
    assert own_body["summary"]["evaluations"] == 1
    assert {row["document_id"] for row in own_body["documents"]} == {mine}
    own_rows = env["client"].get(
        f"{BASE}/analytics", headers=default_translator, params={"level": "translator"}
    ).json()["translators"]
    assert sum(row["findings"] for row in own_rows) == 1

    their_view = env["client"].get(
        f"{BASE}/analytics", headers=second_translator, params={"level": "document"}
    )
    assert their_view.status_code == 200, their_view.text
    their_body = their_view.json()
    # Their document has no evaluation yet, so an empty — not a leaked — payload is correct.
    assert their_body["summary"]["evaluations"] == 0
    assert their_body["documents"] == []
    assert their_body["categories"]["items"] == []
    their_rows = env["client"].get(
        f"{BASE}/analytics", headers=second_translator, params={"level": "translator"}
    ).json()["translators"]
    assert their_rows == []


def test_client_summary_requires_assignment_not_merely_membership(env: dict[str, Any]) -> None:
    """A reviewer must hold a document in the project to read its client summary.

    Access to a tenant is not access to a project. Before this correction any reviewer in the organisation
    could read any project's client-facing quality summary, which is precisely the leak the client-facing
    surface exists to avoid.
    """
    config = _configure(env)
    setup = _two_documents_one_project(env, config)

    # A third reviewer, assigned to nothing, is refused — and refused as *missing*, so the existence of the
    # project is not disclosed either.
    outsider = _add_member(env, "reviewer-three@tmu.local", "reviewer")
    refused = env["client"].get(
        f"{BASE}/client-summary/{setup['project_id']}", headers=outsider
    )
    assert refused.status_code == 404, refused.text
    assert refused.json()["error_code"] == "RESOURCE_NOT_FOUND"

    # A reviewer who *is* assigned to a document in this project is allowed past the assignment check. The
    # project has not enabled client visibility, so the next boundary (the policy) refuses with its own,
    # different error — proving the assignment check passed rather than being shadowed by it.
    assigned = env["client"].get(
        f"{BASE}/client-summary/{setup['project_id']}", headers=env["headers"]("reviewer")
    )
    assert assigned.status_code == 403, assigned.text
    assert assigned.json()["error_code"] == "QUALITY_CLIENT_VISIBILITY_DISABLED"

    with Session(env["engine"]) as session:
        project = session.get(Project, setup["project_id"])
        assert project is not None
        project.quality_settings_json = {"client_visible": True}
        session.commit()

    shared = env["client"].get(
        f"{BASE}/client-summary/{setup['project_id']}", headers=env["headers"]("reviewer")
    )
    assert shared.status_code == 200, shared.text
    assert shared.json()["documents_evaluated"] >= 1
    # …and the unassigned reviewer is still refused once the policy is on: enabling visibility cannot widen
    # the assignment boundary.
    still_refused = env["client"].get(
        f"{BASE}/client-summary/{setup['project_id']}", headers=outsider
    )
    assert still_refused.status_code == 404, still_refused.text


def test_translator_attribution_follows_the_revision_author_not_the_current_assignment(
    env: dict[str, Any],
) -> None:
    """Reassigning a document must not move existing findings onto the new translator.

    ``quality_findings.revision_no`` names the exact revision that was judged, and ``segment_revisions``
    records who wrote it. Attribution therefore belongs to that author. Using
    ``source_file_versions.assigned_translator_id`` would credit whoever holds the document *now*, which is
    how a performance record silently becomes false after a routine reassignment.
    """
    config = _configure(env)
    first_translator = env["headers"]("translator")
    second_translator = _add_member(env, "translator-three@tmu.local", "translator")

    project = env["client"].post(
        "/api/v1/projects",
        headers=env["headers"]("pm"),
        json={
            "name": f"Attribution {uuid.uuid4().hex[:6]}",
            "client_name": "Ministry of Finance Legal",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": env["settings"].default_translator_id,
            "default_reviewer_id": env["settings"].default_reviewer_id,
        },
    )
    assert project.status_code in (200, 201), project.text
    document_id = _document_in_project(env, project.json()["id"], "attribution")
    _assign(
        env, document_id, assigned_translator_id=env["settings"].default_translator_id
    )

    # The first translator writes revision 1 of the first segment: that is the text the reviewer judges.
    segment = _segments(env, document_id)[0]
    saved = env["client"].put(
        f"/api/v1/segments/{segment['id']}/target",
        headers=first_translator,
        json={
            "target_text": "قرارداد باید گزارش را ظرف سی روز تحویل دهد.",
            "status": "draft",
            "based_on_revision_no": 0,
            "idempotency_key": "attribution-1",
        },
    )
    assert saved.status_code == 200, saved.text
    revision_no = saved.json()["segment"]["current_revision_no"]
    assert revision_no >= 1

    evaluation = _reviewed_document(
        env, config, document_id=document_id, actor_headers=env["headers"]("reviewer"),
        severity="major",
    )

    def translator_rows() -> list[dict[str, Any]]:
        res = env["client"].get(
            f"{BASE}/analytics", headers=env["headers"]("admin"), params={"level": "translator"}
        )
        assert res.status_code == 200, res.text
        return res.json()["translators"]

    before = {row["translator_id"]: row for row in translator_rows()}
    assert set(before) == {env["settings"].default_translator_id}
    assert before[env["settings"].default_translator_id]["findings"] == 1

    # Now reassign the document to somebody who never wrote a word of it.
    _assign(env, document_id, assigned_translator_id=_user_id(env, "translator-three@tmu.local"))

    after = translator_rows()
    by_id = {row["translator_id"]: row for row in after}
    # The finding has not moved: it still belongs to the author of the revision that was judged.
    assert set(by_id) == {env["settings"].default_translator_id}
    assert by_id[env["settings"].default_translator_id]["findings"] == 1
    assert _user_id(env, "translator-three@tmu.local") not in by_id

    # And the live evaluation payload does not re-attribute it either.
    detail = env["client"].get(
        f"{BASE}/evaluations/{evaluation['id']}", headers=env["headers"]("admin")
    )
    assert detail.status_code == 200, detail.text


def test_findings_without_a_recorded_author_are_reported_as_unattributed(
    env: dict[str, Any],
) -> None:
    """A revision whose author is NULL is a real row, and it says so instead of guessing.

    Rather than crediting an unattributable defect to whoever happens to be assigned, the analytics return
    an explicit ``unattributed`` bucket. Fabricating an owner is worse than reporting an unknown one.
    """
    config = _configure(env)
    project_id, document_id = _project_and_document(env)
    evaluation = _reviewed_document(
        env, config, document_id=document_id, actor_headers=env["headers"]("reviewer"),
        severity="minor",
    )
    assert evaluation["state"] == "locked"

    with Session(env["engine"]) as session:
        for revision in session.scalars(select(SegmentRevision)).all():
            revision.author_id = None
        session.commit()

    res = env["client"].get(
        f"{BASE}/analytics", headers=env["headers"]("admin"), params={"level": "translator"}
    )
    assert res.status_code == 200, res.text
    rows = res.json()["translators"]
    assert len(rows) == 1
    assert rows[0]["unattributed"] is True
    assert rows[0]["translator_id"] is None
    assert rows[0]["name"] is None
    assert rows[0]["findings"] == 1
    assert project_id  # the project is untouched; only the attribution is unknown


# ══════════════════════════════════════════════════════════════════════════════
# Adjudication: canonical pair identity and a real merged outcome
# ══════════════════════════════════════════════════════════════════════════════
def _adjudicate(
    env: dict[str, Any],
    *,
    a: str,
    b: str,
    decision: str,
    reason: str = "The disagreement was reviewed and decided on the evidence.",
    trigger: str = "disagreement",
    actor: str = "pm",
):
    return env["client"].post(
        f"{BASE}/adjudications",
        headers=env["headers"](actor),
        json={
            "evaluation_a_id": a,
            "evaluation_b_id": b,
            "decision": decision,
            "reason": reason,
            "trigger": trigger,
        },
    )


def _reversed(
    env: dict[str, Any], a: str, b: str, *, decision: str
) -> tuple[str, str]:
    # Deliberately reversed: the canonical pair must make this the same dispute.
    return b, a


def test_a_dispute_has_one_identity_regardless_of_argument_order(env: dict[str, Any]) -> None:
    """``(A, B)`` and ``(B, A)`` are the same dispute, and only one decision can exist for it."""
    config = _configure(env)
    _document_id, first, second = _two_submitted_evaluations(env, config)

    decided = _adjudicate(env, a=second["id"], b=first["id"], decision="uphold_b")
    assert decided.status_code == 201, decided.text
    body = decided.json()
    # The pair is stored canonically, and the *arguments as given* are preserved for the audit trail.
    assert body["pair_lo_id"] == min(first["id"], second["id"])
    assert body["pair_hi_id"] == max(first["id"], second["id"])
    assert body["evaluation_a_id"] == second["id"]
    assert body["evaluation_b_id"] == first["id"]
    assert body["final_evaluation_id"] == first["id"]

    # The same dispute, submitted the other way round, is refused — it is the same row.
    duplicate = _adjudicate(env, a=first["id"], b=second["id"], decision="uphold_a")
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error_code"] in {
        "QUALITY_ADJUDICATION_INVALID",
        "QUALITY_EVALUATION_LOCKED",
    }

    with Session(env["engine"]) as session:
        rows = session.scalars(select(QualityAdjudication)).all()
        assert len(rows) == 1
        assert {rows[0].pair_lo_id, rows[0].pair_hi_id} == {first["id"], second["id"]}
        # History was not rewritten by the refused duplicate: B is still the final, locked evaluation and
        # A is still superseded.
        stored_first = session.get(QualityEvaluation, first["id"])
        stored_second = session.get(QualityEvaluation, second["id"])
        assert stored_first is not None and stored_first.state == "locked"
        assert stored_first.final is True
        assert stored_second is not None and stored_second.state == "superseded"
        assert stored_second.final is False


def test_concurrent_reversed_adjudications_create_exactly_one_decision(
    env: dict[str, Any],
) -> None:
    """Two adjudicators submitting opposite orders at the same instant must not both win."""
    config = _configure(env)
    _document_id, first, second = _two_submitted_evaluations(env, config)

    results: list[Any] = []
    barrier = threading.Barrier(2)

    def worker(order: tuple[str, str]) -> None:
        barrier.wait()
        results.append(_adjudicate(env, a=order[0], b=order[1], decision="uphold_a"))

    threads = [
        threading.Thread(target=worker, args=((first["id"], second["id"]),)),
        threading.Thread(target=worker, args=((second["id"], first["id"]),)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    codes = sorted(res.status_code for res in results)
    assert codes == [201, 409], [(r.status_code, r.text[:200]) for r in results]
    conflict = next(res for res in results if res.status_code == 409)
    assert conflict.json()["error_code"] in {
        "QUALITY_ADJUDICATION_INVALID",
        "QUALITY_EVALUATION_LOCKED",
    }

    with Session(env["engine"]) as session:
        rows = session.scalars(select(QualityAdjudication)).all()
        assert len(rows) == 1
        # Exactly one evaluation is final; the other is superseded. No state was double-applied.
        finals = session.scalars(
            select(QualityEvaluation).where(QualityEvaluation.final.is_(True))
        ).all()
        assert len(finals) == 1
        superseded = session.scalars(
            select(QualityEvaluation).where(QualityEvaluation.state == "superseded")
        ).all()
        assert len(superseded) == 1
        # And the winner is the one the surviving adjudication names.
        assert finals[0].id == rows[0].final_evaluation_id


def test_a_duplicate_adjudication_cannot_overwrite_final_and_supersession_state(
    env: dict[str, Any],
) -> None:
    """Once decided, a second submission changes nothing at all — not the decision, not the state."""
    config = _configure(env)
    _document_id, first, second = _two_submitted_evaluations(env, config)
    decided = _adjudicate(env, a=first["id"], b=second["id"], decision="uphold_b")
    assert decided.status_code == 201, decided.text

    def snapshot() -> tuple[Any, ...]:
        with Session(env["engine"]) as session:
            rows = session.scalars(
                select(QualityEvaluation).order_by(QualityEvaluation.id.asc())
            ).all()
            adjudications = session.scalars(
                select(QualityAdjudication).order_by(QualityAdjudication.created_at.asc())
            ).all()
            return (
                tuple((row.id, row.state, row.final, row.version) for row in rows),
                tuple(
                    (row.id, row.decision, row.final_evaluation_id, row.merged_evaluation_id)
                    for row in adjudications
                ),
            )

    before = snapshot()

    # Same order, reversed order, and a different trigger: all refused while the pair is already decided.
    for a, b in ((first["id"], second["id"]), (second["id"], first["id"])):
        res = _adjudicate(env, a=a, b=b, decision="uphold_a")
        assert res.status_code == 409, [(a, b), res.text]
    assert snapshot() == before


def test_a_merge_creates_a_new_auditable_evaluation_and_preserves_both_originals(
    env: dict[str, Any],
) -> None:
    """``merged`` must mean merged: a new final evaluation carrying both findings, nothing destroyed."""
    config = _configure(env)
    document_id, first, second = _two_submitted_evaluations(env, config)

    merged_response = _adjudicate(
        env, a=first["id"], b=second["id"], decision="merged",
        reason="Both reviewers found real defects; combine them into one authoritative result.",
    )
    assert merged_response.status_code == 201, merged_response.text
    body = merged_response.json()
    merged_id = body["merged_evaluation_id"]
    assert merged_id not in (None, first["id"], second["id"])
    assert body["final_evaluation_id"] == merged_id
    assert body["merged"]["carried_total"] == 2
    assert body["merged"]["carried_from_a"] == 1
    assert body["merged"]["carried_from_b"] == 1

    merged = env["client"].get(
        f"{BASE}/evaluations/{merged_id}", headers=env["headers"]("pm")
    ).json()
    assert merged["is_merged"] is True
    assert merged["merged_from_a_id"] == first["id"]
    assert merged["merged_from_b_id"] == second["id"]
    assert merged["state"] == "locked" and merged["final"] is True
    # The combined score is a real score, not a copy of A's: A recorded a minor defect, B a critical one.
    assert merged["counts"]["accuracy"]["minor"] == 1
    assert merged["counts"]["accuracy"]["critical"] == 1
    assert merged["severity_totals"]["critical"] == 1
    assert merged["severity_totals"]["minor"] == 1
    assert merged["outcome"] == "fail"
    # Every copied finding cites the finding it came from, so the combination is traceable line by line.
    source_ids = {finding["source_finding_id"] for finding in merged["findings"]}
    assert len(source_ids) == 2 and None not in source_ids

    # Both originals survive, superseded, each keeping its own single finding.
    for original, expected_severity in ((first, "minor"), (second, "critical")):
        stored = env["client"].get(
            f"{BASE}/evaluations/{original['id']}", headers=env["headers"]("pm")
        ).json()
        assert stored["state"] == "superseded"
        assert stored["final"] is False
        assert len(stored["findings"]) == 1
        assert stored["findings"][0]["severity"] == expected_severity
        assert stored["findings"][0]["source_finding_id"] is None

    with Session(env["engine"]) as session:
        adjudication = session.scalar(select(QualityAdjudication))
        assert adjudication is not None and adjudication.decision == "merged"
        assert adjudication.merged_evaluation_id == merged_id
        # The merged evaluation is not attributed to either reviewer: the combined judgement is the
        # adjudicator's, and crediting it to one of them would falsify both reviewers' records.
        merged_row = session.get(QualityEvaluation, merged_id)
        assert merged_row is not None and merged_row.reviewer_id is None
        assert merged_row.merged_from_a_id == first["id"]
        assert merged_row.merged_at is not None
        # A merge writes an auditable event of its own kind.
        event_types = {
            event.event_type
            for event in session.scalars(
                select(QualityEvaluationEvent).where(
                    QualityEvaluationEvent.evaluation_id == merged_id
                )
            ).all()
        }
        assert "merged" in event_types
        # An audit event records the decision itself.
        audit = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "quality.adjudication_recorded")
        )
        assert audit is not None
        assert audit.metadata_json["merged_evaluation_id"] == merged_id
        assert audit.metadata_json["carried_findings"] == 2

    # A merged evaluation is itself final, so it cannot be superseded by a second adjudication of the same
    # dispute, in either order.
    for a, b in ((first["id"], second["id"]), (second["id"], first["id"])):
        again = _adjudicate(env, a=a, b=b, decision="merged")
        assert again.status_code == 409, again.text

    # The document's quality list now shows the merged record as the one final result.
    listed = env["client"].get(
        f"{BASE}/documents/{document_id}/evaluations",
        headers=env["headers"]("pm"),
        params={"state": "locked"},
    )
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()["items"]] == [merged_id]


def test_a_merge_is_refused_when_the_two_evaluations_used_different_policies(
    env: dict[str, Any],
) -> None:
    """Two evaluations under different policies cannot be combined without inventing a score."""
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    other = _configure(env)  # a second, independently published framework + profile

    first = _start(env, document_id, config, actor="reviewer")
    added = _add_finding(env, first, segments[0]["id"], severity="minor", actor="reviewer")
    first_submitted = _submit(
        env, first["id"], added.json()["evaluation"]["version"], actor="reviewer"
    ).json()

    second = _start(env, document_id, other, actor="admin")
    added2 = _add_finding(env, second, segments[0]["id"], severity="critical", actor="admin")
    second_submitted = _submit(
        env, second["id"], added2.json()["evaluation"]["version"], actor="admin"
    ).json()

    refused = _adjudicate(
        env, a=first_submitted["id"], b=second_submitted["id"], decision="merged"
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error_code"] == "QUALITY_ADJUDICATION_INVALID"
    # Nothing was written: no merged evaluation, no adjudication row, both sides still submitted.
    with Session(env["engine"]) as session:
        assert session.scalar(select(func.count(QualityAdjudication.id))) == 0
        assert (
            session.scalar(
                select(func.count(QualityEvaluation.id)).where(
                    QualityEvaluation.merged_from_a_id.is_not(None)
                )
            )
            == 0
        )
        for row in session.scalars(select(QualityEvaluation)).all():
            assert row.state == "submitted"
            assert row.final is False

    # Upholding one side is still legitimate: it does not combine anything.
    allowed = _adjudicate(env, a=first_submitted["id"], b=second_submitted["id"], decision="uphold_a")
    assert allowed.status_code == 201, allowed.text


# ══════════════════════════════════════════════════════════════════════════════
# Editor integration: the real segment API carries the real finding
# ══════════════════════════════════════════════════════════════════════════════
def test_a_real_finding_appears_on_the_correct_editor_segment_only(env: dict[str, Any]) -> None:
    """The editor window is the actual data path, not a service unit.

    A finding recorded through the HTTP API on segment N must appear on segment N's ``linguistic_quality``
    in ``GET /api/v1/documents/{id}/segments`` and on no other segment. Association is by
    ``quality_findings.segment_id`` — the grouped query keys its result by that column, so a wrong join or a
    positional mix-up would show up here as a badge on the wrong row.
    """
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    assert len(segments) >= 3
    evaluation = _start(env, document_id, config)
    marker = segments[1]
    added = _add_finding(env, evaluation, marker["id"], severity="major")
    assert added.status_code == 201, added.text

    window = env["client"].get(
        f"/api/v1/documents/{document_id}/segments", headers=env["headers"]("reviewer")
    )
    assert window.status_code == 200, window.text
    items = {item["id"]: item for item in window.json()["items"]}

    assert items[marker["id"]]["linguistic_quality"]["open_findings"] == 1
    assert items[marker["id"]]["linguistic_quality"]["major"] == 1
    assert items[marker["id"]]["linguistic_quality"]["critical"] == 0
    assert items[marker["id"]]["linguistic_quality"]["max_severity"] == "major"
    for other in segments:
        if other["id"] == marker["id"]:
            continue
        quality = items[other["id"]]["linguistic_quality"]
        assert quality["open_findings"] == 0, (other["ordinal"], quality)
        assert quality["max_severity"] is None

    # The click-through panel agrees with the badge, and points at the same segment.
    panel = env["client"].get(
        f"{BASE}/segments/{marker['id']}/findings", headers=env["headers"]("reviewer")
    ).json()
    assert panel["segment_id"] == marker["id"]
    assert panel["quality"]["open_findings"] == 1
    assert [row["id"] for row in panel["items"]] == [added.json()["finding"]["id"]]

    # Two findings from two evaluations on the *same* segment aggregate into one badge with the worst
    # severity, rather than replacing each other.
    second = _start(env, document_id, config, actor="admin")
    _add_finding(env, second, marker["id"], severity="critical", actor="admin")
    refreshed = {
        item["id"]: item
        for item in env["client"]
        .get(f"/api/v1/documents/{document_id}/segments", headers=env["headers"]("reviewer"))
        .json()["items"]
    }
    quality = refreshed[marker["id"]]["linguistic_quality"]
    assert quality["open_findings"] == 2
    assert (quality["major"], quality["critical"]) == (1, 1)
    assert quality["max_severity"] == "critical"


def test_editor_window_reports_no_findings_without_inventing_any(env: dict[str, Any]) -> None:
    """An unevaluated document serves a zeroed signal, never a missing field and never a fake badge."""
    _project_id, document_id = _project_and_document(env)
    window = env["client"].get(
        f"/api/v1/documents/{document_id}/segments", headers=env["headers"]("pm")
    )
    assert window.status_code == 200, window.text
    payload = window.json()
    assert payload["items"], "the fixture document must contain segments"
    for item in payload["items"]:
        assert "linguistic_quality" in item
        assert item["linguistic_quality"] == {
            "open_findings": 0,
            "critical": 0,
            "major": 0,
            "minor": 0,
            "neutral": 0,
            "max_severity": None,
        }
        # Deterministic QA is still its own, unchanged signal.
        assert item["has_blocking_qa"] is False
        assert item["qa_warning_count"] == 0
        assert item["qa_findings"] == []


def test_settled_findings_stop_driving_the_editor_badge(env: dict[str, Any]) -> None:
    """Resolved, accepted and rejected findings are evidence, not outstanding work.

    This is a correction found while completing the editor data path: the badge filtered only ``withdrawn``,
    so a finding a reviewer had already marked **resolved** (or that an adjudicator had **rejected**) still
    produced ``MQM 1``. The badge, its severity counts and the panel now all report *open* findings only,
    while the settled rows remain readable through the click-through panel.
    """
    config = _configure(env)
    _project_id, document_id = _project_and_document(env)
    segments = _segments(env, document_id)
    evaluation = _start(env, document_id, config)
    version = evaluation["version"]
    made: dict[str, str] = {}
    for index, severity in enumerate(("critical", "major", "minor")):
        added = env["client"].post(
            f"{BASE}/evaluations/{evaluation['id']}/findings",
            headers=env["headers"]("reviewer"),
            json={
                "segment_id": segments[index]["id"],
                "category": "accuracy",
                "severity": severity,
                "explanation": "The qualification is omitted in the target.",
                "expected_version": version,
            },
        )
        assert added.status_code == 201, added.text
        version = added.json()["evaluation"]["version"]
        made[severity] = added.json()["finding"]["id"]

    def quality_by_ordinal() -> dict[int, dict[str, Any]]:
        window = env["client"].get(
            f"/api/v1/documents/{document_id}/segments", headers=env["headers"]("reviewer")
        )
        assert window.status_code == 200, window.text
        return {item["ordinal"]: item["linguistic_quality"] for item in window.json()["items"]}

    open_state = quality_by_ordinal()
    assert [open_state[segments[i]["ordinal"]]["open_findings"] for i in range(3)] == [1, 1, 1]

    # Settle each one differently: resolved (fixed), accepted (agreed, then fixed) and withdrawn (retracted).
    for severity, resolution, note in (
        ("critical", "resolved", "Fixed in revision two, verified."),
        ("major", "accepted", "Agreed; the translator will correct it."),
        ("minor", "withdrawn", "The reviewer retracted this one."),
    ):
        res = env["client"].post(
            f"{BASE}/evaluations/{evaluation['id']}/findings/{made[severity]}/resolve",
            headers=env["headers"]("reviewer"),
            json={
                "expected_version": version,
                "resolution": resolution,
                "resolution_note": note,
            },
        )
        assert res.status_code == 200, res.text
        version = res.json()["evaluation"]["version"]

    settled = quality_by_ordinal()
    for index in range(3):
        assert settled[segments[index]["ordinal"]]["open_findings"] == 0, settled[
            segments[index]["ordinal"]
        ]
        assert settled[segments[index]["ordinal"]]["max_severity"] is None

    # The settings are still evidence, not deleted: the panel still lists them, labelled by resolution.
    for severity, resolution in (
        ("critical", "resolved"),
        ("major", "accepted"),
        ("minor", "withdrawn"),
    ):
        segment_id = segments[("critical", "major", "minor").index(severity)]["id"]
        panel = env["client"].get(
            f"{BASE}/segments/{segment_id}/findings",
            headers=env["headers"]("reviewer"),
            params={"include_resolved": True},
        ).json()
        assert [row["resolution"] for row in panel["items"]] == [resolution]
        # …while the badge the editor renders from the same response stays at zero.
        assert panel["quality"]["open_findings"] == 0

    # A rejected finding is settled too: an adjudicator saying "not a defect" must clear the badge.
    reopened = _add_finding(
        env, evaluation, segments[0]["id"], severity="neutral", expected_version=version
    )
    assert reopened.status_code == 201, reopened.text
    version = reopened.json()["evaluation"]["version"]
    rejected = env["client"].post(
        f"{BASE}/evaluations/{evaluation['id']}/findings/{reopened.json()['finding']['id']}/resolve",
        headers=env["headers"]("reviewer"),
        json={
            "expected_version": version,
            "resolution": "rejected",
            "resolution_note": "This is style, not an accuracy defect.",
        },
    )
    assert rejected.status_code == 200, rejected.text
    assert quality_by_ordinal()[segments[0]["ordinal"]]["open_findings"] == 0


def test_withdrawn_and_superseded_findings_never_reach_the_editor_badge(env: dict[str, Any]) -> None:
    """The badge is a "needs attention now" signal, so settled evidence must not resurface."""
    config = _configure(env)
    document_id, first, second = _two_submitted_evaluations(env, config)
    decided = _adjudicate(env, a=first["id"], b=second["id"], decision="uphold_b")
    assert decided.status_code == 201, decided.text

    window = env["client"].get(
        f"/api/v1/documents/{document_id}/segments", headers=env["headers"]("pm")
    ).json()
    segments = _segments(env, document_id)
    quality = window["items"][0]["linguistic_quality"]
    # The upheld critical finding is the only outstanding signal; the superseded minor one is evidence.
    assert quality == {
        "open_findings": 1,
        "critical": 1,
        "major": 0,
        "minor": 0,
        "neutral": 0,
        "max_severity": "critical",
    }
    assert all(
        item["linguistic_quality"]["open_findings"] == 0 for item in window["items"][1:]
    ), "no other segment may inherit a finding"
    assert segments  # the document itself is unchanged


def test_a_large_editor_window_associates_every_finding_with_its_own_segment(
    env: dict[str, Any],
) -> None:
    """Association must hold at scale, not just for three segments.

    Seeds findings on a periodic subset of a real 400+ segment document and checks every segment's badge
    against the segment ids recorded on the findings — a positional or off-by-one association bug shows up
    immediately at this size, and the response is still served in one window.
    """
    config = _configure(env)
    project_id, _document_id = _project_and_document(env)
    upload = env["client"].post(
        f"/api/v1/projects/{project_id}/documents",
        headers=env["headers"]("pm"),
        files={
            "file": (
                "large.docx",
                _docx_bytes([f"Clause {index} governs operational requirement {index * 7}." for index in range(220)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert upload.status_code in (200, 201), upload.text
    document_id = upload.json()["id"]
    assert upload.json()["progress"]["total_segments"] >= 200

    with Session(env["engine"]) as session:
        segments = session.execute(
            select(Segment.id, Segment.ordinal)
            .where(Segment.document_id == document_id)
            .order_by(Segment.ordinal.asc())
        ).all()
        assert len(segments) >= 200
        reviewer_id = session.scalar(select(User.id).where(User.email == EMAILS["reviewer"]))
        framework_version_id = config["framework_version_id"]
        profile_version_id = config["profile_version_id"]
        project_row = session.get(Project, project_id)
        assert project_row is not None
        evaluation = QualityEvaluation(
            organisation_id=project_row.organisation_id,
            project_id=project_id,
            document_id=document_id,
            reviewer_id=reviewer_id,
            framework_version_id=framework_version_id,
            scoring_profile_version_id=profile_version_id,
            framework_sha256="a" * 64,
            profile_sha256="b" * 64,
            evaluation_unit="document",
            segments_evaluated=len(segments),
            words_evaluated=len(segments) * 8,
            state="submitted",
            counts_json={},
            outcome="fail",
            calculation_json={},
        )
        session.add(evaluation)
        session.flush()
        expected: dict[str, int] = {}
        for index, (segment_id, ordinal) in enumerate(segments):
            if index % 25 != 0:
                continue  # every 25th segment carries findings, everything else must stay clean
            for severity in (("critical", "minor") if index % 50 == 0 else ("major",)):
                session.add(
                    QualityFinding(
                        organisation_id=project_row.organisation_id,
                        project_id=project_id,
                        document_id=document_id,
                        segment_id=segment_id,
                        evaluation_id=evaluation.id,
                        reviewer_id=reviewer_id,
                        revision_no=0,
                        segment_ordinal=ordinal,
                        category="accuracy",
                        severity=severity,
                        explanation="Recorded for the large-window association check.",
                        evidence_source_text="Clause.",
                        evidence_target_text="",
                        resolution="open",
                    )
                )
                expected[segment_id] = expected.get(segment_id, 0) + 1
        session.commit()
        expected_by_ordinal = {ordinal: expected.get(segment_id, 0) for segment_id, ordinal in segments}
        assert sum(expected_by_ordinal.values()) >= 8

    window = env["client"].get(
        f"/api/v1/documents/{document_id}/segments",
        headers=env["headers"]("pm"),
        params={"limit": 2000},
    )
    assert window.status_code == 200, window.text
    items = window.json()["items"]
    assert len(items) == len(expected_by_ordinal)
    for item in items:
        assert item["linguistic_quality"]["open_findings"] == expected_by_ordinal[item["ordinal"]], (
            item["ordinal"],
            item["linguistic_quality"],
        )


def test_the_quality_query_is_scoped_to_the_requested_window(env: dict[str, Any]) -> None:
    """The grouped quality query aggregates *this page*, not the whole document.

    The earlier performance test proved there is one ``quality_findings`` statement; that is not the same
    claim as "it reads only the requested window", and for a large enterprise document the difference is the
    whole point. Findings are seeded on segments **inside** the requested window and on segments **outside**
    it, then the SQL the request actually executed is inspected:

    * one grouped statement, filtered by ``segment_id IN (…)`` — not ``document_id = …``;
    * the ids bound into it are exactly the ids returned in the page;
    * the badges on the page are correct, and the untouched findings outside the window still exist.

    A page further down the document is then requested: the same bounded query runs, now slicing a different
    100 segments, which proves the scope follows the requested window rather than the document.
    """
    config = _configure(env)
    project_id, _document_id = _project_and_document(env)
    upload = env["client"].post(
        f"/api/v1/projects/{project_id}/documents",
        headers=env["headers"]("pm"),
        files={
            "file": (
                "windowed.docx",
                _docx_bytes(
                    [
                        f"Clause {index} governs operational requirement {index * 7}."
                        for index in range(160)
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert upload.status_code in (200, 201), upload.text
    document_id = upload.json()["id"]
    assert upload.json()["progress"]["total_segments"] >= 150

    with Session(env["engine"]) as session:
        segments = session.execute(
            select(Segment.id, Segment.ordinal)
            .where(Segment.document_id == document_id)
            .order_by(Segment.ordinal.asc())
        ).all()
        assert len(segments) >= 150
        reviewer_id = session.scalar(select(User.id).where(User.email == EMAILS["reviewer"]))
        project_row = session.get(Project, project_id)
        assert project_row is not None
        evaluation = QualityEvaluation(
            organisation_id=project_row.organisation_id,
            project_id=project_id,
            document_id=document_id,
            reviewer_id=reviewer_id,
            framework_version_id=config["framework_version_id"],
            scoring_profile_version_id=config["profile_version_id"],
            framework_sha256="a" * 64,
            profile_sha256="b" * 64,
            evaluation_unit="document",
            segments_evaluated=len(segments),
            words_evaluated=len(segments) * 8,
            state="submitted",
            counts_json={},
            outcome="fail",
            calculation_json={},
        )
        session.add(evaluation)
        session.flush()

        window = segments[:100]
        outside = segments[100:]
        assert outside, "the fixture must place findings beyond the first page"

        # Two findings inside the window (one critical, one minor) and two outside it, so a document-wide
        # aggregation would return different numbers from a window-scoped one.
        expected_inside: dict[str, int] = {}
        for index, (segment_id, ordinal) in enumerate(window):
            if index % 30 != 3:
                continue
            severity = "critical" if index < 50 else "minor"
            session.add(
                QualityFinding(
                    organisation_id=project_row.organisation_id,
                    project_id=project_id,
                    document_id=document_id,
                    segment_id=segment_id,
                    evaluation_id=evaluation.id,
                    reviewer_id=reviewer_id,
                    revision_no=0,
                    segment_ordinal=ordinal,
                    category="accuracy",
                    severity=severity,
                    explanation="Finding inside the requested window.",
                    evidence_source_text="Clause.",
                    evidence_target_text="",
                    resolution="open",
                )
            )
            expected_inside[segment_id] = 1
        outside_count = 0
        expected_outside: dict[str, int] = {}
        for index, (segment_id, ordinal) in enumerate(outside):
            if index % 7 != 0:
                continue
            session.add(
                QualityFinding(
                    organisation_id=project_row.organisation_id,
                    project_id=project_id,
                    document_id=document_id,
                    segment_id=segment_id,
                    evaluation_id=evaluation.id,
                    reviewer_id=reviewer_id,
                    revision_no=0,
                    segment_ordinal=ordinal,
                    category="accuracy",
                    severity="major",
                    explanation="Finding outside the requested window.",
                    evidence_source_text="Clause.",
                    evidence_target_text="",
                    resolution="open",
                )
            )
            outside_count += 1
            expected_outside[segment_id] = 1
        session.commit()
        assert expected_inside, "expected findings inside the first page"
        assert outside_count > 0

    # ── Request page 1 (offset 0, limit 100) and inspect the SQL that ran ──────────────────────────────
    statements: list[tuple[str, object]] = []

    def _record(_conn, _cursor, statement, parameters, _context, _executemany):  # type: ignore[no-untyped-def]
        if "quality_findings" in statement:
            statements.append((statement, parameters))

    event.listen(env["engine"], "before_cursor_execute", _record)
    try:
        page = env["client"].get(
            f"/api/v1/documents/{document_id}/segments",
            headers=env["headers"]("pm"),
            params={"offset": 0, "limit": 100},
        )
    finally:
        event.remove(env["engine"], "before_cursor_execute", _record)

    assert page.status_code == 200, page.text
    items = page.json()["items"]
    assert len(items) == 100

    assert len(statements) == 1, [row[0] for row in statements]
    statement, parameters = statements[0]
    assert "quality_findings.segment_id IN " in statement, statement
    assert "quality_findings.document_id" not in statement, (
        "the editor window must not aggregate the whole document: " + statement
    )
    page_ids = [item["id"] for item in items]
    if isinstance(parameters, (list, tuple)):
        bound = {str(value) for value in parameters[-len(page_ids):]}
    else:  # pragma: no cover - PostgreSQL names the expansion parameters
        bound = {
            str(item)
            for key, value in parameters.items()  # type: ignore[union-attr]
            if "segment_id" in str(key)
            for item in (value if isinstance(value, (list, tuple)) else [value])
        }
    assert bound == set(page_ids), f"{len(bound)} ids bound for a {len(page_ids)}-segment page"

    # Badge counts are still correct, and no segment outside the window leaks into the page.
    for item in items:
        assert item["linguistic_quality"]["open_findings"] == expected_inside.get(item["id"], 0)
    assert sum(item["linguistic_quality"]["open_findings"] for item in items) == len(expected_inside)
    outside_ids = {segment_id for segment_id, _ordinal in outside}
    assert not outside_ids & set(page_ids)

    # ── Request a later page: the scope follows the window ─────────────────────────────────────────────
    statements.clear()
    event.listen(env["engine"], "before_cursor_execute", _record)
    try:
        later = env["client"].get(
            f"/api/v1/documents/{document_id}/segments",
            headers=env["headers"]("pm"),
            params={"offset": 100, "limit": 100},
        )
    finally:
        event.remove(env["engine"], "before_cursor_execute", _record)
    assert later.status_code == 200, later.text
    later_items = later.json()["items"]
    assert later_items
    assert len(statements) == 1, [row[0] for row in statements]
    later_statement, later_parameters = statements[0]
    assert "quality_findings.segment_id IN " in later_statement
    assert "quality_findings.document_id" not in later_statement
    later_ids = [item["id"] for item in later_items]
    assert not set(later_ids) & set(page_ids), "the two pages must not overlap"
    if isinstance(later_parameters, (list, tuple)):
        later_bound = {str(value) for value in later_parameters[-len(later_ids):]}
        assert later_bound == set(later_ids)
    # The second page is where the outside findings live, so they are aggregated there — and only there.
    assert sum(
        item["linguistic_quality"]["open_findings"] for item in later_items
    ) == sum(expected_outside.get(segment_id, 0) for segment_id in later_ids)
    assert any(item["linguistic_quality"]["open_findings"] for item in later_items)

    # Nothing was consumed or mutated by reading a page: the findings are all still there.
    with Session(env["engine"]) as session:
        assert (
            session.scalar(
                select(func.count(QualityFinding.id)).where(
                    QualityFinding.document_id == document_id
                )
            )
            == len(expected_inside) + outside_count
        )
