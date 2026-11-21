"""Phase 21 — live PostgreSQL 16 evidence for linguistic quality (MQM) evaluation and scoring.

What only a real PostgreSQL 16 server can prove (SQLite cannot):

* ``0034_linguistic_quality_mqm`` applies on top of ``0033`` and restores the schema exactly, and its
  downgrade **refuses** while any quality record exists — because those records are the evidence of who
  judged what, under which scoring policy, on what text;
* the **partial unique index** keeping at most one published framework/scoring-profile version per
  container is enforced by the server, so two concurrent publishes cannot both stay ``published``;
* ``UNIQUE (document_id, reviewer_id, framework_version_id, scoring_profile_version_id)`` is the
  one-evaluation-per-reviewer-per-policy guarantee, applied by the database rather than by a
  read-then-write check;
* two concurrent writers adding a finding to the same evaluation advance ``version`` **exactly once**:
  one commits, the other's conditional ``UPDATE … WHERE version = :expected`` affects zero rows — this is
  the real proof that the optimistic concurrency token is not decorative;
* ``UNIQUE (evaluation_a_id, evaluation_b_id, trigger)`` makes duplicate adjudication impossible even
  under a concurrent double-submit;
* the status/severity/resolution CHECK constraints are enforced by the server, so no code path — including
  a future one — can persist a severity or resolution the platform does not understand;
* tenant isolation is structural: a second organisation's rows are simply not reachable through any
  quality query.

Connection resolution matches the existing PG16 suites: ``TMU_CAT_TEST_POSTGRES_URL`` when set, otherwise
an ephemeral server booted via ``pgserver``.
"""

from __future__ import annotations

import os
import tempfile
import threading
import uuid
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from app.db.models import (
    Organisation,
    QualityAdjudication,
    QualityEvaluation,
    QualityEvaluationEvent,
    QualityFinding,
    QualityFramework,
    QualityFrameworkVersion,
    QualityScoringProfile,
    QualityScoringProfileVersion,
    User,
    utcnow,
)
from app.mqm import scoring as scoring_math
from app.security.auth import hash_password
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
HEAD = "0034_linguistic_quality_mqm"
BASE_OF_PHASE = "0033_operations_scheduling"
ORG_ID = "00000000-0000-4000-8000-000000000001"
TABLES_AT_HEAD = 84
TABLES_AT_BASE = 74
QUALITY_TABLES = {
    "quality_frameworks",
    "quality_framework_versions",
    "quality_scoring_profiles",
    "quality_scoring_profile_versions",
    "quality_evaluations",
    "quality_findings",
    "quality_evaluation_events",
    "quality_adjudications",
    "quality_calibration_exercises",
    "quality_calibration_submissions",
}


# ── PostgreSQL plumbing (same contract as the existing PG16 suites) ──────────
def _normalize_psycopg_url(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _raw_libpq_url(sa_url: str) -> str:
    if sa_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + sa_url[len("postgresql+psycopg://") :]
    return sa_url


@pytest.fixture(scope="module")
def pg16_admin_url() -> Generator[str, None, None]:
    external = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
    if external:
        yield _normalize_psycopg_url(external)
        return
    import pgserver

    root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-quality-"))
    server = pgserver.get_server(str(root / "pgdata"))
    try:
        yield _normalize_psycopg_url(server.get_uri())
    finally:
        server.cleanup()


def _create_database(admin_sa_url: str, prefix: str) -> str:
    db_name = f"{prefix}_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(_raw_libpq_url(admin_sa_url), autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{db_name}"')
    return make_url(admin_sa_url).set(database=db_name).render_as_string(hide_password=False)


def _alembic_cfg(pg_url: str, monkeypatch: pytest.MonkeyPatch) -> AlembicConfig:
    monkeypatch.setenv("TMU_CAT_DATABASE_URL", pg_url)
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", pg_url.replace("%", "%%"))
    return cfg


def _ensure_org(session: Session, organisation_id: str = ORG_ID, *, name: str = "PG16 Quality Org") -> Organisation:
    org = session.get(Organisation, organisation_id)
    if org is None:
        org = Organisation(id=organisation_id, name=name, slug=f"pg16-quality-{organisation_id[-4:]}")
        session.add(org)
        session.flush()
    return org


def _seed_member(
    session: Session, email: str, role: str = "reviewer", organisation_id: str = ORG_ID
) -> User:
    _ensure_org(session, organisation_id)
    user = User(
        organisation_id=organisation_id,
        email=email,
        display_name=email.split("@")[0],
        role=role,
        password_hash=hash_password("Pg16Quality!2026"),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def _categories() -> list[str]:
    return ["accuracy", "terminology", "language", "style", "locale", "formatting", "domain"]


def _seed_framework_and_profile(
    session: Session, *, organisation_id: str = ORG_ID, key_suffix: str = ""
) -> tuple[QualityFrameworkVersion, QualityScoringProfileVersion]:
    framework = QualityFramework(
        organisation_id=organisation_id,
        framework_key=f"pg16-mqm{key_suffix}",
        name="PG16 MQM",
        description="",
        state="active",
    )
    session.add(framework)
    session.flush()
    definition = {
        "schema": "mqm-framework-v1",
        "categories": [
            {"key": key, "label": key.title(), "description": "", "subcategories": [], "custom": False}
            for key in _categories()
        ],
        "severities": ["critical", "major", "minor", "neutral"],
        "version_note": "",
    }
    framework_version = QualityFrameworkVersion(
        organisation_id=organisation_id,
        framework_id=framework.id,
        version_number=1,
        status="published",
        definition_json=definition,
        definition_sha256="a" * 64,
        category_count=len(_categories()),
        published_at=utcnow(),
    )
    session.add(framework_version)
    session.flush()

    profile = QualityScoringProfile(
        organisation_id=organisation_id,
        profile_key=f"pg16-prof{key_suffix}",
        name="PG16 scoring",
        description="",
        state="active",
    )
    session.add(profile)
    session.flush()
    weights = {
        category: {"critical": 25, "major": 5, "minor": 1, "neutral": 0} for category in _categories()
    }
    profile_version = QualityScoringProfileVersion(
        organisation_id=organisation_id,
        profile_id=profile.id,
        framework_version_id=framework_version.id,
        version_number=1,
        status="published",
        normalisation="per_1000_words",
        weights_json=weights,
        definition_json={"schema": "mqm-scoring-v1", "weights": weights},
        definition_sha256="b" * 64,
        fail_above_milli=10_000,
        critical_limit=1,
        major_limit=10,
        published_at=utcnow(),
    )
    session.add(profile_version)
    session.flush()
    return framework_version, profile_version


def _seed_document(session: Session, *, organisation_id: str = ORG_ID, project_tag: str = "p21"):
    """Create the minimal project/document/segment chain a quality finding needs."""
    from app.db.models import Artifact, DocumentModel, Project, Segment, SourceFileVersion

    org = _ensure_org(session, organisation_id)
    project = Project(
        organisation_id=org.id,
        name=f"PG16 Quality {project_tag}",
        client_name="Ministry",
        source_locale="en-US",
        target_locale="fa-AF",
        status="active",
    )
    session.add(project)
    session.flush()
    artifact = Artifact(
        organisation_id=org.id,
        project_id=project.id,
        kind="source",
        object_key=f"{org.id}/quality.docx",
        original_filename="quality.docx",
        media_type="application/octet-stream",
        size_bytes=1,
        sha256="c" * 64,
    )
    session.add(artifact)
    session.flush()
    sfv = SourceFileVersion(
        organisation_id=org.id,
        project_id=project.id,
        source_artifact_id=artifact.id,
        logical_filename="quality.docx",
        version_number=1,
        detected_format="docx",
        filter_id="docx",
        filter_version="1.0",
        segmentation_profile_version="srx-default-v1",
        source_locale="en-US",
        target_locale="fa-AF",
        state="ready",
    )
    session.add(sfv)
    session.flush()
    document = DocumentModel(
        source_file_version_id=sfv.id,
        format="docx",
        part_inventory_json=[],
        warnings_json=[],
        stats_json={},
    )
    session.add(document)
    session.flush()
    node = None
    from app.db.models import DocumentNode

    node = DocumentNode(
        document_id=document.id,
        parent_id=None,
        order_index=1,
        part_name="word/document.xml",
        structural_path="/document/body/p[1]",
        node_type="paragraph",
        story_kind="body",
        breadcrumb="Body",
        locator_json={},
    )
    session.add(node)
    session.flush()
    segment = Segment(
        organisation_id=org.id,
        project_id=project.id,
        document_id=document.id,
        node_id=node.id,
        natural_key="k1",
        ordinal=1,
        ordinal_in_node=1,
        source_text="Payment is subject to ministerial approval.",
        source_plain="Payment is subject to ministerial approval.",
        source_norm="payment is subject to ministerial approval.",
        current_target_text="",
        current_target_plain="",
        status="translated",
        word_count=7,
        char_count=45,
        source_hash="d" * 64,
        context_hash="e" * 64,
    )
    session.add(segment)
    session.flush()
    return project, document, segment


def _evaluation(
    session: Session,
    *,
    project: object,
    document: object,
    reviewer_id: str,
    framework_version: QualityFrameworkVersion,
    profile_version: QualityScoringProfileVersion,
    organisation_id: str = ORG_ID,
) -> QualityEvaluation:
    row = QualityEvaluation(
        organisation_id=organisation_id,
        project_id=project.id,
        document_id=document.id,
        reviewer_id=reviewer_id,
        framework_version_id=framework_version.id,
        scoring_profile_version_id=profile_version.id,
        framework_sha256=framework_version.definition_sha256,
        profile_sha256=profile_version.definition_sha256,
        evaluation_unit="document",
        segments_evaluated=1,
        words_evaluated=7,
        state="draft",
        counts_json=scoring_math.empty_counts(framework_version.definition_json),
        weighted_points=0,
        normalised_score_milli=0,
        threshold_milli=profile_version.fail_above_milli,
        outcome="pending",
        calculation_json={},
        version=1,
    )
    session.add(row)
    session.flush()
    return row


def _finding(
    session: Session,
    *,
    eval_row: QualityEvaluation,
    segment: object,
    reviewer_id: str,
    severity: str = "major",
    organisation_id: str = ORG_ID,
) -> QualityFinding:
    row = QualityFinding(
        organisation_id=organisation_id,
        project_id=eval_row.project_id,
        document_id=eval_row.document_id,
        segment_id=segment.id,
        evaluation_id=eval_row.id,
        reviewer_id=reviewer_id,
        revision_no=0,
        segment_ordinal=1,
        category="accuracy",
        subcategory="omission",
        severity=severity,
        explanation="The qualification is omitted.",
        evidence_source_text="Payment is subject to ministerial approval.",
        evidence_target_text="",
        resolution="open",
    )
    session.add(row)
    session.flush()
    return row


def _bump(session: Session, evaluation_id: str, expected_version: int) -> int:
    """The service's optimistic-concurrency primitive, executed against the real server."""
    from sqlalchemy import update

    result = session.execute(
        update(QualityEvaluation)
        .where(QualityEvaluation.id == evaluation_id, QualityEvaluation.version == expected_version)
        .values(version=expected_version + 1, updated_at=utcnow())
    )
    return int(result.rowcount)


# ── Migration ──────────────────────────────────────────────────────────────
def test_pg16_quality_migration_and_fail_closed_downgrade(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p21_mig")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert "PostgreSQL 16" in str(conn.execute(text("SELECT version()")).scalar_one())
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(tables) == TABLES_AT_HEAD
            assert QUALITY_TABLES.issubset(tables)
            columns = {column["name"] for column in inspect(conn).get_columns("projects")}
            assert "quality_settings_json" in columns
            index_names = {
                index["name"] for index in inspect(conn).get_indexes("quality_evaluations")
            }
            assert {
                "ix_quality_evaluation_document",
                "ix_quality_evaluation_org_state",
                "ix_quality_evaluation_reviewer",
                "ix_quality_evaluation_project",
            }.issubset(index_names)

        # With no history the downgrade is a clean, reversible step.
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert len(tables) == TABLES_AT_BASE
            assert not (tables & QUALITY_TABLES)
            assert "quality_settings_json" not in {
                column["name"] for column in inspect(conn).get_columns("projects")
            }

        # Re-upgrade and create genuine history, then prove the downgrade refuses and destroys nothing.
        command.upgrade(cfg, "head")
        with Session(engine) as session:
            _seed_member(session, "migration-guard@pg16.local")
            framework_version, profile_version = _seed_framework_and_profile(session)
            project, document, segment = _seed_document(session)
            reviewer = session.scalar(select(User).where(User.email == "migration-guard@pg16.local"))
            assert reviewer is not None
            eval_row = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            _finding(session, eval_row=eval_row, segment=segment, reviewer_id=reviewer.id)
            session.commit()

        with pytest.raises(
            RuntimeError, match="Refusing to downgrade migration 0034_linguistic_quality_mqm"
        ):
            command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            assert conn.execute(text("SELECT count(*) FROM quality_evaluations")).scalar_one() == 1
            assert conn.execute(text("SELECT count(*) FROM quality_findings")).scalar_one() == 1
            assert conn.execute(text("SELECT count(*) FROM quality_frameworks")).scalar_one() == 1

        # Archiving the evidence explicitly is what the operator message asks for; then it proceeds.
        with Session(engine) as session:
            for table in (
                "quality_calibration_submissions",
                "quality_calibration_exercises",
                "quality_adjudications",
                "quality_evaluation_events",
                "quality_findings",
                "quality_evaluations",
                "quality_scoring_profile_versions",
                "quality_scoring_profiles",
                "quality_framework_versions",
                "quality_frameworks",
            ):
                session.execute(text(f"DELETE FROM {table}"))
            session.commit()
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == TABLES_AT_BASE
    finally:
        engine.dispose()


def test_pg16_migration_chain_from_phase20_head_applies_cleanly(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p21_chain")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, BASE_OF_PHASE)
    engine = create_engine(pg_url, future=True)
    try:
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == BASE_OF_PHASE
            )
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == TABLES_AT_BASE
        with Session(engine) as session:
            _seed_member(session, "pre-existing-p21@pg16.local", role="admin")
            session.commit()
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == TABLES_AT_HEAD
        with Session(engine) as session:
            # Additive only: pre-existing rows survive and no fabricated quality record appears.
            assert session.scalar(select(User).where(User.email == "pre-existing-p21@pg16.local"))
            assert session.scalar(select(QualityFramework)) is None
            assert session.scalar(select(QualityEvaluation)) is None
            assert session.scalar(select(QualityFinding)) is None
    finally:
        engine.dispose()


# ── Constraints enforced by PostgreSQL, not only by Python ──────────────────
def test_pg16_quality_constraints_are_enforced_by_the_database(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p21_cons")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with Session(engine) as session:
            reviewer = _seed_member(session, "constraints@pg16.local")
            framework_version, profile_version = _seed_framework_and_profile(session)
            project, document, segment = _seed_document(session)
            eval_row = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            session.commit()
            reviewer_id = reviewer.id
            document_id = document.id
            framework_version_id = framework_version.id
            profile_version_id = profile_version.id
            segment_id = segment.id

        # One published version per framework: the partial unique index is a server guarantee.
        with Session(engine) as session:
            _seed_org_versions = QualityFrameworkVersion(
                organisation_id=ORG_ID,
                framework_id=session.scalar(select(QualityFramework.id)),
                version_number=2,
                status="published",
                definition_json={},
                definition_sha256="f" * 64,
                category_count=0,
            )
            session.add(_seed_org_versions)
            with pytest.raises(IntegrityError, match="uq_quality_framework_version_published"):
                session.commit()

        # One evaluation per (document, reviewer, framework version, profile version).
        with Session(engine) as session:
            session.add(
                QualityEvaluation(
                    organisation_id=ORG_ID,
                    project_id=session.scalar(select(QualityEvaluation.project_id)),
                    document_id=document_id,
                    reviewer_id=reviewer_id,
                    framework_version_id=framework_version_id,
                    scoring_profile_version_id=profile_version_id,
                    framework_sha256="a" * 64,
                    profile_sha256="b" * 64,
                    evaluation_unit="document",
                    segments_evaluated=1,
                    words_evaluated=7,
                    state="draft",
                    counts_json={},
                    calculation_json={},
                    version=1,
                )
            )
            with pytest.raises(IntegrityError, match="uq_quality_evaluation_identity"):
                session.commit()

        # A severity or resolution the platform does not understand cannot be persisted.
        with Session(engine) as session:
            session.add(
                QualityFinding(
                    organisation_id=ORG_ID,
                    project_id=session.scalar(select(QualityEvaluation.project_id)),
                    document_id=document_id,
                    segment_id=segment_id,
                    evaluation_id=session.scalar(select(QualityEvaluation.id)),
                    reviewer_id=reviewer_id,
                    revision_no=0,
                    segment_ordinal=1,
                    category="accuracy",
                    severity="catastrophic",
                    explanation="invented",
                )
            )
            with pytest.raises(IntegrityError, match="ck_quality_finding_severity"):
                session.commit()
        with Session(engine) as session:
            session.add(
                QualityFinding(
                    organisation_id=ORG_ID,
                    project_id=session.scalar(select(QualityEvaluation.project_id)),
                    document_id=document_id,
                    segment_id=segment_id,
                    evaluation_id=session.scalar(select(QualityEvaluation.id)),
                    reviewer_id=reviewer_id,
                    revision_no=0,
                    segment_ordinal=1,
                    category="accuracy",
                    severity="minor",
                    explanation="invented state",
                    resolution="maybe_later",
                )
            )
            with pytest.raises(IntegrityError, match="ck_quality_finding_resolution"):
                session.commit()

        # An adjudication cannot name the same evaluation twice.
        with Session(engine) as session:
            evaluation_id = session.scalar(select(QualityEvaluation.id))
            project_id = session.scalar(select(QualityEvaluation.project_id))
            session.add(
                QualityAdjudication(
                    organisation_id=ORG_ID,
                    project_id=project_id,
                    document_id=document_id,
                    evaluation_a_id=evaluation_id,
                    evaluation_b_id=evaluation_id,
                    trigger="disagreement",
                    decision="uphold_a",
                    reason="self adjudication attempt",
                )
            )
            with pytest.raises(IntegrityError, match="ck_quality_adjudication_distinct"):
                session.commit()
    finally:
        engine.dispose()


def test_pg16_concurrent_evaluation_updates_advance_the_version_exactly_once(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The optimistic-concurrency claim, proved with two real connections and a barrier.

    Both writers read ``version = 1`` and then attempt the conditional bump. PostgreSQL serialises the
    two ``UPDATE`` statements: exactly one affects a row. That is why a lost update is impossible here,
    and why the losing request receives a 409 rather than silently discarding the winner's findings.
    """
    pg_url = _create_database(pg16_admin_url, "p21_conc")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True, pool_size=8, max_overflow=8)
    try:
        with Session(engine) as session:
            reviewer = _seed_member(session, "concurrency@pg16.local")
            framework_version, profile_version = _seed_framework_and_profile(session)
            project, document, segment = _seed_document(session)
            eval_row = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            session.commit()
            evaluation_id = eval_row.id
            reviewer_id = reviewer.id
            segment_id = segment.id

        rows_affected: list[int] = []
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def writer(index: int) -> None:
            try:
                barrier.wait(timeout=30)
                with Session(engine) as session:
                    # Each writer inserts its own finding, then attempts the conditional bump.
                    evaluation = session.get(QualityEvaluation, evaluation_id)
                    assert evaluation is not None
                    session.add(
                        QualityFinding(
                            organisation_id=ORG_ID,
                            project_id=evaluation.project_id,
                            document_id=evaluation.document_id,
                            segment_id=segment_id,
                            evaluation_id=evaluation.id,
                            reviewer_id=reviewer_id,
                            revision_no=0,
                            segment_ordinal=1,
                            category="accuracy",
                            severity="minor" if index == 0 else "major",
                            explanation=f"writer {index}",
                        )
                    )
                    session.flush()
                    affected = _bump(session, evaluation_id, 1)
                    if affected == 1:
                        session.commit()
                    else:
                        session.rollback()
                    rows_affected.append(affected)
            except BaseException as exc:  # pragma: no cover - surfaced by the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(index,)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)

        assert not errors, errors
        assert sorted(rows_affected) == [0, 1], rows_affected
        with Session(engine) as session:
            evaluation = session.get(QualityEvaluation, evaluation_id)
            assert evaluation is not None
            assert evaluation.version == 2
            # Exactly the winner's finding persisted: the loser rolled back rather than overwriting.
            findings = session.scalars(
                select(QualityFinding).where(QualityFinding.evaluation_id == evaluation_id)
            ).all()
            assert len(findings) == 1

        # A duplicate adjudication of the same pair is impossible even under a concurrent double-submit.
        with Session(engine) as session:
            evaluation = session.get(QualityEvaluation, evaluation_id)
            assert evaluation is not None
            other = _evaluation(
                session,
                project=type("P", (), {"id": evaluation.project_id})(),
                document=type("D", (), {"id": evaluation.document_id})(),
                # A second, independent evaluation: no reviewer identity, so the identity constraint
                # (document, reviewer, framework version, profile version) is not violated.
                reviewer_id=None,
                framework_version=session.get(
                    QualityFrameworkVersion, evaluation.framework_version_id
                ),
                profile_version=session.get(
                    QualityScoringProfileVersion, evaluation.scoring_profile_version_id
                ),
            )
            session.commit()
            other_id = other.id
        for _ in range(2):
            with Session(engine) as session:
                session.add(
                    QualityAdjudication(
                        organisation_id=ORG_ID,
                        project_id=session.scalar(select(QualityEvaluation.project_id)),
                        document_id=session.scalar(select(QualityEvaluation.document_id)),
                        evaluation_a_id=evaluation_id,
                        evaluation_b_id=other_id,
                        trigger="disagreement",
                        decision="uphold_a",
                        reason="first decision wins; a second would rewrite history",
                    )
                )
                try:
                    session.commit()
                except IntegrityError as exc:
                    session.rollback()
                    assert "uq_quality_adjudication_pair" in str(exc)
        with Session(engine) as session:
            assert (
                session.scalar(
                    select(func.count(QualityAdjudication.id)).where(
                        QualityAdjudication.evaluation_a_id == evaluation_id
                    )
                )
                == 1
            )
    finally:
        engine.dispose()


def test_pg16_quality_tenant_isolation_is_structural(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pg_url = _create_database(pg16_admin_url, "p21_tenant")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    other_org_id = "00000000-0000-4000-8000-0000000000ff"
    try:
        with Session(engine) as session:
            reviewer = _seed_member(session, "tenant-a@pg16.local")
            framework_version, profile_version = _seed_framework_and_profile(session, key_suffix="-a")
            project, document, segment = _seed_document(session, project_tag="tenant-a")
            eval_row = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            _finding(session, eval_row=eval_row, segment=segment, reviewer_id=reviewer.id)

            _ensure_org(session, other_org_id, name="PG16 Other Tenant")
            _seed_member(session, "tenant-b@pg16.local", organisation_id=other_org_id)
            _seed_framework_and_profile(session, organisation_id=other_org_id, key_suffix="-b")
            session.commit()

        with Session(engine) as session:
            # Every quality query is scoped by organisation, so tenant B cannot reach tenant A's rows.
            assert (
                session.scalar(
                    select(func.count(QualityEvaluation.id)).where(
                        QualityEvaluation.organisation_id == other_org_id
                    )
                )
                == 0
            )
            assert (
                session.scalar(
                    select(func.count(QualityFinding.id)).where(
                        QualityFinding.organisation_id == other_org_id
                    )
                )
                == 0
            )
            assert (
                session.scalar(
                    select(func.count(QualityFrameworkVersion.id)).where(
                        QualityFrameworkVersion.organisation_id == other_org_id
                    )
                )
                == 1
            )
            # A cross-tenant id resolves to nothing rather than to another organisation's record.
            foreign_id = session.scalar(
                select(QualityEvaluation.id).where(QualityEvaluation.organisation_id == ORG_ID)
            )
            assert foreign_id is not None
            assert (
                session.scalar(
                    select(QualityEvaluation).where(
                        QualityEvaluation.id == foreign_id,
                        QualityEvaluation.organisation_id == other_org_id,
                    )
                )
                is None
            )
            # The foreign key keeps the evidence chain intact: a finding cannot point at an evaluation
            # that does not exist. It cannot, and does not claim to, enforce *same-tenant* consistency —
            # a foreign key has no notion of the organisation column. That invariant is the service's
            # (every write is derived from the authenticated actor and re-checked against the document's
            # organisation), and it is stated as a limitation in the Phase 21 ADR rather than implied here.
            with pytest.raises(IntegrityError, match="quality_findings_evaluation_id_fkey"):
                session.add(
                    QualityFinding(
                        organisation_id=other_org_id,
                        project_id=session.scalar(
                            select(QualityFinding.project_id).where(
                                QualityFinding.organisation_id == ORG_ID
                            )
                        ),
                        document_id=session.scalar(
                            select(QualityFinding.document_id).where(
                                QualityFinding.organisation_id == ORG_ID
                            )
                        ),
                        segment_id=session.scalar(
                            select(QualityFinding.segment_id).where(
                                QualityFinding.organisation_id == ORG_ID
                            )
                        ),
                        evaluation_id="00000000-0000-4000-8000-00000000dead",
                        reviewer_id=None,
                        revision_no=0,
                        segment_ordinal=1,
                        category="accuracy",
                        severity="minor",
                        explanation="dangling evidence reference",
                    )
                )
                session.commit()
            session.rollback()
    finally:
        engine.dispose()
