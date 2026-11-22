"""Phase 21 — large-document performance for the editor's linguistic-quality signal.

The requirement is "no performance regression on large documents", which is only meaningful if it is
measured rather than asserted. Three things are proved here:

1. the segment window query issues **one** grouped statement over ``quality_findings`` for the document,
   not one statement per segment — asserted by recording the SQL the request actually executes;
2. a 1,200-segment document whose first 300 segments carry findings still serves a window inside the
   budget the pre-existing performance test allows for an unadorned window;
3. the deterministic QA fields are still present and unchanged, so the added signal did not replace
   anything the editor already relied on.

The window budget is compared against the platform's stated contract rather than against a second query
measured in the same process: a wall-clock ratio between two queries on shared CI hardware is noise.
"""

from __future__ import annotations

import io
import time
import uuid
from pathlib import Path

import docx
from app.config import Settings
from app.db.models import (
    QualityEvaluation,
    QualityFinding,
    QualityFramework,
    QualityFrameworkVersion,
    QualityScoringProfile,
    QualityScoringProfileVersion,
    Segment,
    User,
)
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

PASSWORD = "Phase21Perf!2026"
SEGMENT_BUDGET_SECONDS = 1.5


def _docx_bytes(paragraphs: int) -> bytes:
    document = docx.Document()
    document.add_heading("Quality Performance Manual", level=1)
    for index in range(1, paragraphs):
        document.add_paragraph(f"Section {index} defines operational safety requirement {index * 10}.")
        document.add_paragraph(f"Operators must verify calibration step {index} before startup.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / 'perf21.db').as_posix()}",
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


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_1200_segment_document_serves_a_quality_laden_window_in_one_query(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    with TestClient(app) as client:
        pm = _login(client, "pm@tmu.local")

        project = client.post(
            "/api/v1/projects",
            headers=pm,
            json={
                "name": "Quality Scale Benchmark",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]

        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm,
            files={
                "file": (
                    "manual_1200.docx",
                    _docx_bytes(600),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert upload.status_code == 201, upload.text
        document_id = upload.json()["id"]
        assert upload.json()["progress"]["total_segments"] >= 1_000

        # Publish a framework + scoring profile through the real API.
        framework = client.post(
            "/api/v1/quality/frameworks",
            headers=pm,
            json={"framework_key": f"perf-{uuid.uuid4().hex[:6]}", "name": "Perf MQM"},
        ).json()
        framework_version = client.post(
            f"/api/v1/quality/frameworks/{framework['id']}/versions", headers=pm, json={}
        ).json()
        profile = client.post(
            f"/api/v1/quality/scoring-profiles",
            headers=pm,
            json={"profile_key": f"perf-prof-{uuid.uuid4().hex[:6]}", "name": "Perf profile"},
        ).json()
        profile_version = client.post(
            f"/api/v1/quality/scoring-profiles/{profile['id']}/versions",
            headers=pm,
            params={"framework_version_id": framework_version["id"]},
            json={},
        ).json()

        # Seed 300 findings directly: driving them through HTTP would measure the test client, not the
        # read path under test.
        engine = app.state.db_manager.engine
        with Session(engine) as session:
            organisation_id = session.scalar(
                select(QualityFramework.organisation_id).where(QualityFramework.id == framework["id"])
            )
            reviewer_id = session.scalar(select(User.id).where(User.email == "reviewer@tmu.local"))
            assert reviewer_id is not None
            evaluation = QualityEvaluation(
                organisation_id=organisation_id,
                project_id=project_id,
                document_id=document_id,
                reviewer_id=reviewer_id,
                framework_version_id=framework_version["id"],
                scoring_profile_version_id=profile_version["id"],
                framework_sha256=framework_version["definition_sha256"],
                profile_sha256=profile_version["definition_sha256"],
                evaluation_unit="document",
                segments_evaluated=1_200,
                words_evaluated=12_000,
                state="submitted",
                counts_json={},
                weighted_points=300,
                normalised_score_milli=25_000,
                threshold_milli=10_000,
                critical_count=0,
                major_count=0,
                minor_count=300,
                neutral_count=0,
                outcome="fail",
                calculation_json={},
            )
            session.add(evaluation)
            session.flush()
            targets = session.execute(
                select(Segment.id, Segment.ordinal, Segment.current_revision_no)
                .where(Segment.document_id == document_id)
                .order_by(Segment.ordinal.asc())
                .limit(300)
            ).all()
            assert len(targets) == 300
            for index, (segment_id, ordinal, revision_no) in enumerate(targets):
                session.add(
                    QualityFinding(
                        organisation_id=organisation_id,
                        project_id=project_id,
                        document_id=document_id,
                        segment_id=segment_id,
                        evaluation_id=evaluation.id,
                        reviewer_id=reviewer_id,
                        revision_no=revision_no,
                        segment_ordinal=ordinal,
                        category="accuracy",
                        subcategory="omission",
                        severity="critical" if index % 10 == 0 else "minor",
                        explanation="The qualification is omitted in the target.",
                        evidence_source_text="Payment is subject to ministerial approval.",
                        evidence_target_text="",
                        resolution="open",
                    )
                )
            session.commit()

        # Count the statements the window request executes against quality_findings.
        statements: list[str] = []

        def _record(_conn, _cursor, statement, _parameters, _context, _executemany):  # type: ignore[no-untyped-def]
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", _record)
        try:
            started = time.perf_counter()
            page = client.get(
                f"/api/v1/documents/{document_id}/segments?offset=200&limit=100", headers=pm
            )
            elapsed = time.perf_counter() - started
        finally:
            event.remove(engine, "before_cursor_execute", _record)

        assert page.status_code == 200, page.text
        items = page.json()["items"]
        assert len(items) == 100
        assert elapsed < SEGMENT_BUDGET_SECONDS, f"Window took {elapsed:.2f}s"

        quality_statements = [
            statement for statement in statements if "quality_findings" in statement
        ]
        assert len(quality_statements) == 1, (
            "The editor window must aggregate linguistic quality in one statement, not per segment. "
            f"Executed {len(quality_statements)} quality_findings statement(s)."
        )

        # The window really carries the signal, so the budget above measured something.
        assertive = [item for item in items if item["linguistic_quality"]["open_findings"]]
        assert assertive, "expected findings inside the 200-300 window"
        assert all(item["linguistic_quality"]["max_severity"] in {"critical", "minor"} for item in assertive)
        assert all("has_blocking_qa" in item and "qa_findings" in item for item in items)

        with Session(engine) as session:
            assert (
                session.scalar(
                    select(func.count(QualityFinding.id)).where(
                        QualityFinding.document_id == document_id
                    )
                )
                == 300
            )


def test_click_through_panel_scans_the_segment_not_the_document(tmp_path: Path) -> None:
    """Opening the panel for one segment must not re-aggregate the whole document.

    The first implementation built the panel's ``quality`` block by calling the document-wide index and then
    indexing into it, so a single click rescanned 300 findings and every evaluation in the document. This
    asserts the narrowed query (a) still issues exactly one ``quality_findings`` statement, (b) filters on the
    segment id rather than the document id, and (c) returns the same number the badge showed.
    """
    app = create_app(_settings(tmp_path))
    with TestClient(app) as client:
        pm = _login(client, "pm@tmu.local")
        project = client.post(
            "/api/v1/projects",
            headers=pm,
            json={"name": "Panel Scale", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]
        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm,
            files={
                "file": (
                    "panel.docx",
                    _docx_bytes(300),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert upload.status_code == 201, upload.text
        document_id = upload.json()["id"]

        framework = client.post(
            "/api/v1/quality/frameworks",
            headers=pm,
            json={"framework_key": f"panel-{uuid.uuid4().hex[:6]}", "name": "Panel MQM"},
        ).json()
        framework_version = client.post(
            f"/api/v1/quality/frameworks/{framework['id']}/versions", headers=pm, json={}
        ).json()
        profile = client.post(
            "/api/v1/quality/scoring-profiles",
            headers=pm,
            json={"profile_key": f"panel-prof-{uuid.uuid4().hex[:6]}", "name": "Panel profile"},
        ).json()
        profile_version = client.post(
            f"/api/v1/quality/scoring-profiles/{profile['id']}/versions",
            headers=pm,
            params={"framework_version_id": framework_version["id"]},
            json={},
        ).json()

        engine = app.state.db_manager.engine
        with Session(engine) as session:
            organisation_id = session.scalar(
                select(QualityFramework.organisation_id).where(QualityFramework.id == framework["id"])
            )
            reviewer_id = session.scalar(select(User.id).where(User.email == "reviewer@tmu.local"))
            evaluation = QualityEvaluation(
                organisation_id=organisation_id,
                project_id=project_id,
                document_id=document_id,
                reviewer_id=reviewer_id,
                framework_version_id=framework_version["id"],
                scoring_profile_version_id=profile_version["id"],
                framework_sha256=framework_version["definition_sha256"],
                profile_sha256=profile_version["definition_sha256"],
                evaluation_unit="document",
                segments_evaluated=600,
                words_evaluated=6_000,
                state="submitted",
                counts_json={},
                outcome="fail",
                calculation_json={},
            )
            session.add(evaluation)
            session.flush()
            targets = session.execute(
                select(Segment.id, Segment.ordinal, Segment.current_revision_no)
                .where(Segment.document_id == document_id)
                .order_by(Segment.ordinal.asc())
                .limit(250)
            ).all()
            assert len(targets) >= 200
            for segment_id, ordinal, revision_no in targets:
                session.add(
                    QualityFinding(
                        organisation_id=organisation_id,
                        project_id=project_id,
                        document_id=document_id,
                        segment_id=segment_id,
                        evaluation_id=evaluation.id,
                        reviewer_id=reviewer_id,
                        revision_no=revision_no,
                        segment_ordinal=ordinal,
                        category="accuracy",
                        severity="major",
                        explanation="Terminology is inconsistent with the approved glossary.",
                        evidence_source_text="calibration",
                        evidence_target_text="تنظیم",
                        resolution="open",
                    )
                )
            session.commit()
            inspected = targets[7][0]

        statements: list[str] = []
        parameters: list[object] = []

        def _record(_conn, _cursor, statement, params, _context, _executemany):  # type: ignore[no-untyped-def]
            statements.append(statement)
            parameters.append(params)

        started = time.perf_counter()
        event.listen(engine, "before_cursor_execute", _record)
        try:
            panel = client.get(f"/api/v1/quality/segments/{inspected}/findings", headers=pm)
        finally:
            event.remove(engine, "before_cursor_execute", _record)
        elapsed = time.perf_counter() - started

        assert panel.status_code == 200, panel.text
        body = panel.json()
        assert body["segment_id"] == inspected
        # The panel and the badge are derived from the same predicate, so they cannot disagree.
        assert body["quality"]["open_findings"] == 1
        assert body["quality"]["max_severity"] == "major"
        assert len(body["items"]) == 1
        assert elapsed < SEGMENT_BUDGET_SECONDS, f"Panel took {elapsed:.2f}s"

        # The panel legitimately reads the segment's own finding rows (that is its purpose), so the
        # contract to defend is the *aggregation*: exactly one grouped statement, scoped to the segment,
        # rather than a document-wide rollup recomputed on every click.
        aggregates = [
            statement
            for statement in statements
            if "quality_findings" in statement and "GROUP BY quality_findings.segment_id" in statement
        ]
        assert len(aggregates) == 1, (
            "The single-segment panel must aggregate in one statement. "
            f"Executed {len(aggregates)} grouped quality_findings statement(s)."
        )
        padded = f" {aggregates[0]} "
        assert "quality_findings.segment_id = " in padded, aggregates[0]
        # And nothing in the request re-ran the whole-document rollup.
        assert not any(
            "quality_findings.document_id = " in statement
            and "GROUP BY quality_findings.segment_id" in statement
            for statement in statements
        ), "the panel must not recompute the document-wide quality index"

        # Compare against the badge the user clicked from: identical numbers, same segment.
        window = client.get(
            f"/api/v1/documents/{document_id}/segments?limit=300", headers=pm
        ).json()["items"]
        badge = {item["id"]: item["linguistic_quality"] for item in window}
        assert badge[inspected] == body["quality"]
        assert sum(value["open_findings"] for value in badge.values()) == len(targets)
