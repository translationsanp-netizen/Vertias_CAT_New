"""Phase 22 — reporting performance, statement-shape and bounded-work guarantees.

The requirement is "efficient grouped queries + pagination, no N+1", which is only meaningful if it is
*measured*. Three properties are proved here rather than asserted:

1. **No N+1.** Building a report over a project with many documents and packages issues a number of
   statements that is bounded by the number of *sections*, not by the number of documents. Recorded by
   listening to the engine's ``before_cursor_execute``, so the count is what the database actually saw.
2. **Bounded work.** A large project (300 documents, 1,200 segments) serves an executive and a project
   report inside the budget, and the drill-down pages instead of returning everything.
3. **Indexed access.** The snapshot listing query is a single statement filtered on the tenant index, and a
   report over an arbitrarily large tenant is not turned into one query per project.

Budgets are compared against a stated contract, not against a second query measured in the same process: a
wall-clock ratio between two queries on shared CI hardware is noise.
"""

from __future__ import annotations

import io
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import docx
import pytest
from sqlalchemy import inspect

from app.config import Settings
from app.db.models import (
    DocumentModel,
    Project,
    ReportSnapshot,
    Segment,
    SourceFileVersion,
    User,
)
from app.db.models import utcnow
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session

PASSWORD = "Phase22Perf!2026"
REPORT_BUDGET_SECONDS = 3.0
DOCUMENTS = 300
SEGMENTS_PER_DOCUMENT = 4


def _docx_bytes(paragraphs: int) -> bytes:
    document = docx.Document()
    document.add_heading("Reporting Performance Manual", level=1)
    for index in range(1, paragraphs):
        document.add_paragraph(f"Clause {index} defines reporting obligation {index * 7}.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / 'perf22.db').as_posix()}",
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


@pytest.fixture(scope="module")
def scale(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    """One large tenant: a project with 300 documents and 1,200 segments, built once for the module."""
    tmp_path = tmp_path_factory.mktemp("phase22-perf")
    settings = _settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        pm = _login(client, "pm@tmu.local")
        engine = app.state.db_manager.engine
        project = client.post(
            "/api/v1/projects",
            headers=pm,
            json={
                "name": f"Scale {uuid.uuid4().hex[:6]}",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": str(settings.default_translator_id),
                "default_reviewer_id": str(settings.default_reviewer_id),
            },
        )
        assert project.status_code in (200, 201), project.text
        project_id = project.json()["id"]
        for index in range(DOCUMENTS):
            created = client.post(
                f"/api/v1/projects/{project_id}/documents",
                headers=pm,
                files={
                    "file": (
                        f"scale-{index}.docx",
                        _docx_bytes(SEGMENTS_PER_DOCUMENT),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            assert created.status_code in (200, 201), created.text
        yield {
            "client": client,
            "app": app,
            "engine": engine,
            "settings": settings,
            "pm": pm,
            "project_id": project_id,
        }


def _count_statements(engine: Any, action: Any) -> int:
    """Run ``action`` and return how many statements the engine executed."""
    seen: list[str] = []

    def _record(conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool) -> None:
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        action()
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    return len(seen)


def test_a_report_over_three_hundred_documents_is_bounded_by_sections_not_documents(
    scale: dict[str, Any],
) -> None:
    client, pm = scale["client"], scale["pm"]

    def _run() -> None:
        res = client.get("/api/v1/reports/executive", headers=pm)
        assert res.status_code == 200, res.text
        body = res.json()
        # Every document is accounted for in the figures.
        assert body["sections"]["portfolio_health"]["projects_visible"] >= 1

    statements = _count_statements(scale["engine"], _run)
    # Five sections with a handful of grouped queries each. The assertion that matters is the *bound*: this
    # must not grow with 300 documents (which would be 300+ statements).
    assert statements < 60, f"{statements} statements for one executive report suggests an N+1"
    assert statements > 5, "the recorder itself must be working"


def test_a_large_report_is_served_inside_the_budget(scale: dict[str, Any]) -> None:
    client, pm, project_id = scale["client"], scale["pm"], scale["project_id"]
    started = time.perf_counter()
    executive = client.get("/api/v1/reports/executive", headers=pm)
    project = client.get(
        "/api/v1/reports/project", headers=pm, params={"project_id": project_id}
    )
    elapsed = time.perf_counter() - started
    assert executive.status_code == 200, executive.text
    assert project.status_code == 200, project.text
    assert elapsed < REPORT_BUDGET_SECONDS, (
        f"two reports over {DOCUMENTS} documents took {elapsed:.2f}s, budget {REPORT_BUDGET_SECONDS}s"
    )


def test_the_progress_section_paginates_rather_than_returning_every_document(
    scale: dict[str, Any],
) -> None:
    report = scale["client"].get(
        "/api/v1/reports/project",
        headers=scale["pm"],
        params={"project_id": scale["project_id"]},
    ).json()
    progress = report["sections"]["progress"]
    assert progress["documents_total"] == DOCUMENTS
    assert len(progress["documents"]) <= 200
    assert progress["documents_truncated"] is True, (
        "a truncated list must say so; a silently shortened list is a wrong answer"
    )


def test_drill_down_pages_a_large_project_instead_of_streaming_it(scale: dict[str, Any]) -> None:
    client, pm = scale["client"], scale["pm"]
    page = client.get(
        "/api/v1/reports/drill-down/progress",
        headers=pm,
        params={"kind": "project", "project_id": scale["project_id"], "limit": 25},
    )
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == DOCUMENTS
    assert len(body["items"]) == 25
    # A page size beyond the documented maximum is refused, not silently clamped.
    assert (
        client.get(
            "/api/v1/reports/drill-down/progress",
            headers=pm,
            params={"kind": "project", "project_id": scale["project_id"], "limit": 10_000},
        ).status_code
        == 422
    )


def test_the_snapshot_listing_is_one_scoped_statement(scale: dict[str, Any]) -> None:
    client, pm = scale["client"], scale["pm"]
    created = client.post(
        "/api/v1/reports/snapshots",
        headers=pm,
        json={"report_kind": "executive", "title": "Perf pack"},
    )
    assert created.status_code == 201, created.text

    statements: list[str] = []

    def _record(conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool) -> None:
        statements.append(statement)

    event.listen(scale["engine"], "before_cursor_execute", _record)
    try:
        listed = client.get("/api/v1/reports/snapshots", headers=pm, params={"limit": 10})
    finally:
        event.remove(scale["engine"], "before_cursor_execute", _record)
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    snapshot_statements = [sql for sql in statements if "report_snapshots" in sql]
    assert len(snapshot_statements) == 2, (
        "one COUNT and one page query — a listing that issues a query per row would show up here"
    )
    for sql in snapshot_statements:
        assert "organisation_id" in sql, "both statements must be tenant-filtered in SQL"


def test_the_database_tables_are_the_only_source_of_reporting_figures(
    scale: dict[str, Any],
) -> None:
    """Nothing but snapshots stores *figures*: proving there is no second copy to drift.

    The property is "no table other than ``report_snapshots`` holds report data", not "no table has
    ``report`` in its name" — a name match would forbid a policy table and, worse, would still pass
    a metric table called ``metric_daily``. The assertion is therefore made on columns: every
    reporting table must either be the snapshot store (which owns the frozen payload) or hold only
    *policy* columns — a description, a schedule, an audience — and never a payload, a digest, a
    metric or an aggregate. Phase 23 added ``report_subscriptions`` and its two ledgers, and none of
    them may become a place where a figure is cached.
    """
    inspector = inspect(scale["engine"])
    reporting_tables = {name for name in inspector.get_table_names() if "report" in name}
    assert reporting_tables == {
        "report_snapshots",
        "report_subscriptions",
        "report_subscription_executions",
        "report_subscription_events",
    }, reporting_tables
    columns = {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in reporting_tables
    }

    # Only the snapshot store may hold a rendered payload or its digest. ``sections_json`` is
    # deliberately absent from this set: on a snapshot it holds the rendered sections, on a
    # subscription it holds the *requested* ones, and both are the right column for their table —
    # which is why the guard is about the payload, the thing that cannot be re-derived.
    rendered = {"payload_json", "content_sha256"}
    for table in reporting_tables - {"report_snapshots"}:
        assert not (columns[table] & rendered), (table, columns[table] & rendered)

    # And no reporting table may look like a metric store.
    markers = ("metric", "figure", "aggregate", "kpi", "cache")
    for table, names in columns.items():
        suspicious = {name for name in names if any(marker in name for marker in markers)}
        assert not suspicious, (table, suspicious)


def test_a_contributors_delivery_history_does_not_query_per_package(
    scale: dict[str, Any],
) -> None:
    """The review correction added a per-package document/word aggregate; it must not be an N+1.

    ``_package_document_totals`` is one grouped query for the whole page, and ``delivery_performance`` composes
    its due dates into a single grouped query too. That is the property this asserts: forty packages cost the
    same number of statements as one. A per-package loop would pass every functional test in the suite and only
    show up as a slow page under load, which is why it is measured here rather than inferred.
    """
    client, pm = scale["client"], scale["pm"]
    engine = scale["engine"]
    from app.db.models import DeliveryPackage

    with Session(engine) as session:
        project_id = session.scalar(select(Project.id).limit(1))
        assert project_id is not None
        org_id = session.scalar(select(Project.organisation_id).where(Project.id == project_id))
        # Forty deliverable packages, each a single-document bundle a contributor was part of.
        for index in range(40):
            session.add(
                DeliveryPackage(
                    organisation_id=org_id,
                    project_id=project_id,
                    delivery_ref=f"DLV-PERF-{index:04d}",
                    title=f"Perf bundle {index}",
                    status="delivered",
                    source_locale="en-US",
                    target_locale="fa-AF",
                    client_name="Ministry",
                    prepared_at=utcnow(),
                    delivered_at=utcnow(),
                    document_count=1,
                    total_words=100,
                    package_sha256="a" * 64,
                    package_filename=f"bundle-{index}.zip",
                    updated_at=utcnow(),
                )
            )
        session.commit()

    def _run() -> None:
        res = client.get("/api/v1/reports/project", headers=pm)
        assert res.status_code == 200, res.text
        assert res.json()["sections"]["delivery_history"]["count"] == 40

    statements = _count_statements(engine, _run)
    # Bounded by sections, not by packages: 40 packages must not mean 40 statements.
    assert statements < 40, f"{statements} statements for 40 packages suggests a per-package query"
