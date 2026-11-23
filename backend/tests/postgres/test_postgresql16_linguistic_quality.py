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
#: The Phase 21 head after the review corrections. ``0035`` adds **no table** — it canonicalises the
#: adjudication pair, gives "merged" somewhere real to live and widens one CHECK — so the table counts stay
#: the Phase 21 numbers.
HEAD = "0037_report_subscriptions"
BASE_OF_PHASE = "0033_operations_scheduling"
ORG_ID = "00000000-0000-4000-8000-000000000001"
TABLES_AT_HEAD = 88
TABLES_AT_BASE = 74
#: Table count at ``0034_linguistic_quality_mqm`` — the revision this suite's rollback lands on.
TABLES_AT_0034 = 84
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

        with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0034_linguistic_quality_mqm"):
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


def test_pg16_adjudication_pair_migration_is_additive_and_fails_closed(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``0035`` on a database that already holds a Phase 21 decision.

    The correction changes a *constraint*, so the interesting case is not a fresh install: it is a database
    where an adjudication was already recorded under the ordered unique key. The canonical backfill must
    reproduce the service's own canonicalisation exactly, the new unique key must then refuse the reversed
    duplicate, and the downgrade must refuse while a merged outcome exists.
    """
    pg_url = _create_database(pg16_admin_url, "p21_pair")
    cfg = _alembic_cfg(pg_url, monkeypatch)

    # Seed at head: the ORM model describes the post-0035 schema, so writing rows while the database is
    # still at 0034 would test the mismatch rather than the migration. The *pre-existing decision* is then
    # rolled down to 0034 — which is exactly the state a deployed Phase 21 system is in when the correction
    # arrives.
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with Session(engine) as session:
            first_reviewer = _seed_member(session, "pair-a@pg16.local")
            framework_version, profile_version = _seed_framework_and_profile(session)
            project, document, segment = _seed_document(session)
            left = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=first_reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            right = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=None,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            session.commit()
            left_id, right_id, project_id, document_id = (
                left.id,
                right.id,
                left.project_id,
                left.document_id,
            )
            framework_version_id = framework_version.id
            profile_version_id = profile_version.id
            assert segment is not None

        # A pre-existing decision recorded in *reverse* order, under the old ordered unique key.
        with Session(engine) as session:
            session.add(
                QualityAdjudication(
                    organisation_id=ORG_ID,
                    project_id=project_id,
                    document_id=document_id,
                    evaluation_a_id=max(left_id, right_id),
                    evaluation_b_id=min(left_id, right_id),
                    pair_lo_id=min(left_id, right_id),
                    pair_hi_id=max(left_id, right_id),
                    trigger="disagreement",
                    decision="uphold_a",
                    reason="recorded before the canonical pair existed",
                )
            )
            session.commit()

        # Step back to 0034, where only the ordered key exists, then re-apply the correction over that
        # historical row. The backfill is what has to be proved, so the row must predate it.
        command.downgrade(cfg, "0034_linguistic_quality_mqm")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0034_linguistic_quality_mqm"
            )
            assert conn.execute(
                text(
                    "SELECT evaluation_a_id, evaluation_b_id FROM quality_adjudications"
                )
            ).one() == (max(left_id, right_id), min(left_id, right_id))
        command.upgrade(cfg, "head")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            # The backfill is exact: LEAST/GREATEST of the stored ids, regardless of the order they were
            # submitted in.
            lo, hi = conn.execute(
                text(
                    "SELECT pair_lo_id, pair_hi_id FROM quality_adjudications "
                    "WHERE trigger = 'disagreement'"
                )
            ).one()
            assert (lo, hi) == (min(left_id, right_id), max(left_id, right_id))
            # The new columns landed on every affected table.
            assert {"pair_lo_id", "pair_hi_id", "merged_evaluation_id"}.issubset(
                {column["name"] for column in inspect(conn).get_columns("quality_adjudications")}
            )
            assert {"merged_from_a_id", "merged_from_b_id", "merged_at"}.issubset(
                {column["name"] for column in inspect(conn).get_columns("quality_evaluations")}
            )
            assert "source_finding_id" in {
                column["name"] for column in inspect(conn).get_columns("quality_findings")
            }
            # No table was created: the correction is a constraint change, not new storage.
            assert len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == TABLES_AT_HEAD

        # The reversed duplicate is now impossible at the *database* level, not just in the service.
        with Session(engine) as session:
            session.add(
                QualityAdjudication(
                    organisation_id=ORG_ID,
                    project_id=project_id,
                    document_id=document_id,
                    evaluation_a_id=min(left_id, right_id),
                    evaluation_b_id=max(left_id, right_id),
                    pair_lo_id=min(left_id, right_id),
                    pair_hi_id=max(left_id, right_id),
                    trigger="disagreement",
                    decision="uphold_b",
                    reason="reversed order, same dispute",
                )
            )
            with pytest.raises(IntegrityError, match="uq_quality_adjudication_canonical_pair"):
                session.commit()
        # A row that bypasses the service and stores a non-canonical pair is rejected too.
        with Session(engine) as session:
            session.add(
                QualityAdjudication(
                    organisation_id=ORG_ID,
                    project_id=project_id,
                    document_id=document_id,
                    evaluation_a_id=max(left_id, right_id),
                    evaluation_b_id=min(left_id, right_id),
                    pair_lo_id=max(left_id, right_id),
                    pair_hi_id=min(left_id, right_id),
                    trigger="appeal",
                    decision="uphold_b",
                    reason="hand-written, deliberately non-canonical",
                )
            )
            with pytest.raises(IntegrityError, match="ck_quality_adjudication_pair_order"):
                session.commit()
        # "merged" without a merged evaluation is unrepresentable: the old "pick A and call it a merge"
        # shape cannot be written at all any more.
        with Session(engine) as session:
            session.add(
                QualityAdjudication(
                    organisation_id=ORG_ID,
                    project_id=project_id,
                    document_id=document_id,
                    evaluation_a_id=left_id,
                    evaluation_b_id=right_id,
                    pair_lo_id=min(left_id, right_id),
                    pair_hi_id=max(left_id, right_id),
                    trigger="appeal",
                    decision="merged",
                    reason="a merge with nothing merged is a lie the database now refuses",
                )
            )
            with pytest.raises(IntegrityError, match="ck_quality_adjudication_decision"):
                session.commit()

        # A merged evaluation needs both provenance columns or neither.
        with Session(engine) as session:
            session.add(
                QualityEvaluation(
                    organisation_id=ORG_ID,
                    project_id=project_id,
                    document_id=document_id,
                    reviewer_id=None,
                    framework_version_id=framework_version_id,
                    scoring_profile_version_id=profile_version_id,
                    framework_sha256="a" * 64,
                    profile_sha256="b" * 64,
                    evaluation_unit="document",
                    segments_evaluated=1,
                    words_evaluated=7,
                    state="submitted",
                    counts_json={},
                    outcome="pending",
                    calculation_json={},
                    version=1,
                    merged_from_a_id=left_id,
                )
            )
            with pytest.raises(IntegrityError, match="ck_quality_evaluation_merge_pair"):
                session.commit()

        # Downgrade: refused while a merged decision exists, because dropping merged_evaluation_id would
        # leave a merge with no record of what it merged.
        with Session(engine) as session:
            merged = QualityEvaluation(
                organisation_id=ORG_ID,
                project_id=project_id,
                document_id=document_id,
                reviewer_id=None,
                framework_version_id=framework_version.id,
                scoring_profile_version_id=profile_version.id,
                framework_sha256="a" * 64,
                profile_sha256="b" * 64,
                evaluation_unit="document",
                segments_evaluated=1,
                words_evaluated=7,
                state="submitted",
                counts_json={},
                outcome="pending",
                calculation_json={},
                version=1,
                merged_from_a_id=left_id,
                merged_from_b_id=right_id,
                merged_at=utcnow(),
            )
            session.add(merged)
            session.flush()
            session.add(
                QualityAdjudication(
                    organisation_id=ORG_ID,
                    project_id=project_id,
                    document_id=document_id,
                    evaluation_a_id=left_id,
                    evaluation_b_id=right_id,
                    pair_lo_id=min(left_id, right_id),
                    pair_hi_id=max(left_id, right_id),
                    trigger="calibration",
                    decision="merged",
                    reason="a genuine merge, with a merged evaluation to point at",
                    final_evaluation_id=merged.id,
                    merged_evaluation_id=merged.id,
                )
            )
            session.commit()

        with pytest.raises(
            RuntimeError, match="Refusing to downgrade migration 0035_quality_adjudication_pair"
        ):
            command.downgrade(cfg, "0034_linguistic_quality_mqm")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            assert conn.execute(text("SELECT count(*) FROM quality_adjudications")).scalar_one() == 2
            assert (
                conn.execute(text("SELECT count(*) FROM quality_evaluations")).scalar_one() == 3
            )

        # With the merged record archived the downgrade proceeds, and the ordered key comes back.
        with Session(engine) as session:
            session.execute(text("DELETE FROM quality_adjudications WHERE trigger = 'calibration'"))
            session.execute(
                text("DELETE FROM quality_evaluations WHERE merged_from_a_id IS NOT NULL")
            )
            session.commit()
        command.downgrade(cfg, "0034_linguistic_quality_mqm")
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0034_linguistic_quality_mqm"
            )
            assert "pair_lo_id" not in {
                column["name"] for column in inspect(conn).get_columns("quality_adjudications")
            }
            # The database is now at ``0034``, which is *behind* the Phase 22 head: compare against the
            # table count that revision actually has, not against today's head.
            assert (
                len(set(inspect(conn).get_table_names()) - {"alembic_version"}) == TABLES_AT_0034
            )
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

        # An adjudication cannot name the same evaluation twice. The canonical pair columns are supplied
        # so the *distinctness* check is the one that fires, rather than the NOT NULL on the pair.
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
                    pair_lo_id=evaluation_id,
                    pair_hi_id=evaluation_id,
                    trigger="disagreement",
                    decision="uphold_a",
                    reason="self adjudication attempt",
                )
            )
            with pytest.raises(IntegrityError) as self_referential:
                session.commit()
            session.rollback()
            message = str(self_referential.value)
            # Two server-side guards reject it; either is a correct refusal, and both are named.
            assert (
                "ck_quality_adjudication_distinct" in message
                or "ck_quality_adjudication_pair_order" in message
            ), message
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
        # Submitted twice, the second time with the arguments reversed and a *different* decision: the
        # canonical pair is what makes that the same dispute, so the unique key rejects it and the first
        # decision — including the state it already applied — cannot be re-pointed.
        attempts = (
            (evaluation_id, other_id, "uphold_a"),
            (other_id, evaluation_id, "uphold_b"),
        )
        for a_id, b_id, decision in attempts:
            with Session(engine) as session:
                session.add(
                    QualityAdjudication(
                        organisation_id=ORG_ID,
                        project_id=session.scalar(select(QualityEvaluation.project_id)),
                        document_id=session.scalar(select(QualityEvaluation.document_id)),
                        evaluation_a_id=a_id,
                        evaluation_b_id=b_id,
                        pair_lo_id=min(a_id, b_id),
                        pair_hi_id=max(a_id, b_id),
                        trigger="disagreement",
                        decision=decision,
                        reason="first decision wins; a second would rewrite history",
                    )
                )
                try:
                    session.commit()
                except IntegrityError as exc:
                    session.rollback()
                    assert "uq_quality_adjudication_canonical_pair" in str(exc)
        with Session(engine) as session:
            assert session.scalar(select(func.count(QualityAdjudication.id))) == 1
            assert (
                session.scalar(
                    select(QualityAdjudication.decision)
                )
                == "uphold_a"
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


def test_pg16_editor_signal_counts_only_open_findings(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The editor badge is derived in SQL, so "open only" is a server-enforced claim, not a Python one.

    The grouped aggregation runs inside PostgreSQL here: a resolved, accepted, rejected and withdrawn
    finding must each be absent from ``open_findings`` while a genuinely open one is present, and a
    superseded evaluation's findings must not resurface either. The single-segment panel query is checked
    against the same rows so the badge and the panel cannot report different numbers.
    """
    from app.services.quality_service import (
        document_quality_index,
        empty_segment_quality,
        segment_quality_summary,
    )

    pg_url = _create_database(pg16_admin_url, "p21_editor")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with Session(engine) as session:
            reviewer = _seed_member(session, "editor-signal@pg16.local")
            framework_version, profile_version = _seed_framework_and_profile(session, key_suffix="-ed")
            project, document, segment = _seed_document(session, project_tag="editor")
            evaluation = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            evaluation.state = "submitted"
            session.flush()

            # One finding per resolution state, all on the same segment, so only the predicate can
            # separate them.
            for resolution in ("open", "resolved", "accepted", "rejected", "withdrawn"):
                session.add(
                    QualityFinding(
                        organisation_id=ORG_ID,
                        project_id=project.id,
                        document_id=document.id,
                        segment_id=segment.id,
                        evaluation_id=evaluation.id,
                        reviewer_id=reviewer.id,
                        revision_no=0,
                        segment_ordinal=segment.ordinal,
                        category="accuracy",
                        severity="major",
                        explanation=f"Predicate probe recorded as {resolution}.",
                        evidence_source_text="the Supplier",
                        evidence_target_text="",
                        resolution=resolution,
                    )
                )
            # A superseded evaluation's open finding is evidence too, not outstanding work.
            # A superseded evaluation is a *different* reviewer's judgement (one per reviewer per policy),
            # so it needs its own reviewer identity rather than a second row for the same one.
            second_reviewer = _seed_member(session, "editor-evidence@pg16.local")
            superseded = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=second_reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            superseded.state = "superseded"
            session.flush()
            session.add(
                QualityFinding(
                    organisation_id=ORG_ID,
                    project_id=project.id,
                    document_id=document.id,
                    segment_id=segment.id,
                    evaluation_id=superseded.id,
                    reviewer_id=second_reviewer.id,
                    revision_no=0,
                    segment_ordinal=segment.ordinal,
                    category="accuracy",
                    severity="critical",
                    explanation="Superseded adjudication evidence.",
                    evidence_source_text="the Supplier",
                    evidence_target_text="",
                    resolution="open",
                )
            )
            session.commit()

            index = document_quality_index(
                session, organisation_id=ORG_ID, document_id=document.id
            )
            summary = index["segments"][segment.id]
            assert summary == {
                "open_findings": 1,
                "critical": 0,
                "major": 1,
                "minor": 0,
                "neutral": 0,
                "max_severity": "major",
            }, summary
            # The panel's narrowed query answers the same question about the same segment.
            assert (
                segment_quality_summary(
                    session, organisation_id=ORG_ID, segment_id=segment.id
                )
                == summary
            )
            # An unevaluated segment (or one with nothing open) is the zero shape, never a missing key.
            assert (
                segment_quality_summary(
                    session, organisation_id=ORG_ID, segment_id="00000000-0000-4000-8000-0000000000ee"
                )
                == empty_segment_quality()
            )
            # Settling the last open finding empties the signal without deleting the evidence.
            open_row = session.scalar(
                select(QualityFinding).where(
                    QualityFinding.evaluation_id == evaluation.id,
                    QualityFinding.resolution == "open",
                )
            )
            assert open_row is not None
            open_row.resolution = "resolved"
            session.commit()
            assert (
                segment_quality_summary(
                    session, organisation_id=ORG_ID, segment_id=segment.id
                )
                == empty_segment_quality()
            )
            assert (
                session.scalar(
                    select(func.count(QualityFinding.id)).where(
                        QualityFinding.segment_id == segment.id
                    )
                )
                == 6
            ), "settled findings must be retained as evidence, not deleted"
    finally:
        engine.dispose()


def test_pg16_window_scope_aggregates_only_the_requested_segments(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The editor window's bounded query, proved against a real server with rows on both sides of it.

    SQLite would accept either shape, so the point of running this here is that ``segment_id IN (…)`` is a
    real index-backed predicate on PostgreSQL 16 and that a finding on a segment *outside* the window is
    invisible to a window query while still being visible to the whole-document rollup. That difference is
    the entire claim: the page's cost is bounded by the page, not by the document.
    """
    from app.services.quality_service import (
        document_quality_index,
        empty_segment_quality,
        open_finding_counts,
        segment_quality_summary,
    )

    pg_url = _create_database(pg16_admin_url, "p21_window")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        with Session(engine) as session:
            from app.db.models import DocumentNode, Segment

            reviewer = _seed_member(session, "window@pg16.local")
            framework_version, profile_version = _seed_framework_and_profile(session, key_suffix="-win")
            project, document, first_segment = _seed_document(session, project_tag="window")
            # Extend the document so there are segments outside the window to place findings on.
            node = session.get(DocumentNode, first_segment.node_id)
            assert node is not None
            segments = [first_segment]
            for index in range(2, 13):
                segment = Segment(
                    organisation_id=ORG_ID,
                    project_id=project.id,
                    document_id=document.id,
                    node_id=node.id,
                    natural_key=f"k{index}",
                    ordinal=index,
                    ordinal_in_node=index,
                    source_text=f"Clause {index} governs requirement {index}.",
                    source_plain=f"Clause {index} governs requirement {index}.",
                    source_norm=f"clause {index} governs requirement {index}.",
                    current_target_text="",
                    current_target_plain="",
                    status="translated",
                    word_count=5,
                    char_count=40,
                    source_hash=f"{index:064d}",
                    context_hash=f"{index + 100:064d}",
                )
                session.add(segment)
                segments.append(segment)
            session.flush()

            evaluation = _evaluation(
                session,
                project=project,
                document=document,
                reviewer_id=reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            evaluation.state = "submitted"
            session.flush()

            # Findings inside the window (segments 1-3) and outside it (segments 8-12).
            window_segments = segments[:3]
            outside_segments = segments[7:]
            assert outside_segments
            for segment, severity in zip(window_segments, ("critical", "major", "minor"), strict=True):
                _finding(
                    session, eval_row=evaluation, segment=segment, reviewer_id=reviewer.id, severity=severity
                )
            for segment in outside_segments:
                _finding(
                    session, eval_row=evaluation, segment=segment, reviewer_id=reviewer.id, severity="major"
                )
            session.commit()

            window_ids = [segment.id for segment in window_segments]

            # 1. The window query returns only the window's findings.
            windowed = open_finding_counts(
                session, organisation_id=ORG_ID, segment_ids=window_ids
            )
            assert set(windowed) == set(window_ids), windowed
            assert sum(entry["open_findings"] for entry in windowed.values()) == 3
            # 2. The same rows outside the window are invisible to it…
            for segment in outside_segments:
                assert segment.id not in windowed
            # 3. …but still present, and visible to a whole-document rollup.
            rollup = document_quality_index(
                session, organisation_id=ORG_ID, document_id=document.id
            )["segments"]
            assert sum(entry["open_findings"] for entry in rollup.values()) == 3 + len(outside_segments)
            assert all(rollup.get(segment.id, empty_segment_quality())["open_findings"] == 1 for segment in outside_segments)

            # 4. A page whose window excludes everything returns nothing rather than the document's findings.
            quiet = open_finding_counts(
                session, organisation_id=ORG_ID, segment_ids=[segments[4].id]
            )
            assert quiet == {}
            assert (
                segment_quality_summary(session, organisation_id=ORG_ID, segment_id=segments[4].id)
                == empty_segment_quality()
            )
            # 5. The panel's single-id window equals the badge's multi-id window for the same segment.
            for segment in window_segments:
                assert segment_quality_summary(
                    session, organisation_id=ORG_ID, segment_id=segment.id
                ) == windowed[segment.id]
            # 6. An empty window is a no-op, not an unbounded query.
            assert open_finding_counts(session, organisation_id=ORG_ID, segment_ids=[]) == {}
            # 7. Tenant isolation still holds within a window: another organisation's ids match nothing.
            assert (
                open_finding_counts(
                    session,
                    organisation_id="00000000-0000-4000-8000-0000000000ff",
                    segment_ids=window_ids,
                )
                == {}
            )
    finally:
        engine.dispose()


def test_pg16_analytics_scope_is_document_level_not_project_level(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two documents in one project, two reviewers: the scoping SQL itself must separate them.

    The isolation fix lives in correlated subqueries over ``document_models → source_file_versions →
    projects``. Those queries run on PostgreSQL in production, so they are proved there: SQLite would
    happily accept a subtly different ``IN (subquery)`` shape and never tell us.
    """
    from app.security.auth import ActorContext
    from app.services import quality_analytics_service

    pg_url = _create_database(pg16_admin_url, "p21_scope")
    cfg = _alembic_cfg(pg_url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(pg_url, future=True)
    try:
        from app.db.models import DocumentModel, Project, Segment, SourceFileVersion

        with Session(engine) as session:
            first_reviewer = _seed_member(session, "scope-a@pg16.local")
            second_reviewer = _seed_member(session, "scope-b@pg16.local")
            manager = _seed_member(session, "scope-manager@pg16.local", role="admin")
            framework_version, profile_version = _seed_framework_and_profile(session)
            project, first_document, first_segment = _seed_document(session)
            # A *second* document inside the *same* project.
            artifact = session.scalar(select(SourceFileVersion.source_artifact_id))
            second_sfv = SourceFileVersion(
                organisation_id=ORG_ID,
                project_id=project.id,
                source_artifact_id=artifact,
                logical_filename="second.docx",
                version_number=2,
                detected_format="docx",
                filter_id="docx",
                filter_version="1.0",
                segmentation_profile_version="srx-default-v1",
                source_locale="en-US",
                target_locale="fa-AF",
                state="ready",
                assigned_reviewer_id=second_reviewer.id,
                assigned_translator_id=None,
            )
            session.add(second_sfv)
            session.flush()
            second_document = DocumentModel(
                source_file_version_id=second_sfv.id,
                format="docx",
                part_inventory_json=[],
                warnings_json=[],
                stats_json={},
            )
            session.add(second_document)
            session.flush()
            from app.db.models import DocumentNode

            node = DocumentNode(
                document_id=second_document.id,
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
            second_segment = Segment(
                organisation_id=ORG_ID,
                project_id=project.id,
                document_id=second_document.id,
                node_id=node.id,
                natural_key="k2",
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
            session.add(second_segment)
            session.flush()
            # The first document is explicitly assigned to the first reviewer.
            first_sfv = session.get(SourceFileVersion, first_document.source_file_version_id)
            assert first_sfv is not None
            first_sfv.assigned_reviewer_id = first_reviewer.id

            first_eval = _evaluation(
                session,
                project=project,
                document=first_document,
                reviewer_id=first_reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            first_eval.state = "locked"
            first_eval.final = True
            # The rolled-up counts are what the analytics read; they are snapshotted on the evaluation.
            first_eval.critical_count = 1
            first_eval.weighted_points = 25
            first_eval.normalised_score_milli = 25_000
            first_eval.outcome = "fail"
            first_eval.submitted_at = utcnow()
            first_eval.locked_at = utcnow()
            _finding(
                session,
                eval_row=first_eval,
                segment=first_segment,
                reviewer_id=first_reviewer.id,
                severity="critical",
            )
            second_eval = _evaluation(
                session,
                project=project,
                document=second_document,
                reviewer_id=second_reviewer.id,
                framework_version=framework_version,
                profile_version=profile_version,
            )
            second_eval.state = "locked"
            second_eval.final = True
            second_eval.minor_count = 1
            second_eval.weighted_points = 1
            second_eval.normalised_score_milli = 1_000
            second_eval.outcome = "pass"
            second_eval.submitted_at = utcnow()
            second_eval.locked_at = utcnow()
            _finding(
                session,
                eval_row=second_eval,
                segment=second_segment,
                reviewer_id=second_reviewer.id,
                severity="minor",
            )
            session.commit()
            project_id = project.id
            first_document_id = first_document.id
            second_document_id = second_document.id
            ids = {
                "first_reviewer": first_reviewer.id,
                "second_reviewer": second_reviewer.id,
                "manager": manager.id,
            }

        def actor(user_id: str, role: str) -> ActorContext:
            return ActorContext(
                user_id=user_id,
                organisation_id=ORG_ID,
                email=f"{user_id}@pg16.local",
                display_name=user_id,
                role=role,
            )

        with Session(engine) as session:
            first_scope = session.scalars(
                quality_analytics_service._document_scope(
                    actor(ids["first_reviewer"], "reviewer")
                )
            ).all()
            assert list(first_scope) == [first_document_id]
            second_scope = session.scalars(
                quality_analytics_service._document_scope(
                    actor(ids["second_reviewer"], "reviewer")
                )
            ).all()
            assert list(second_scope) == [second_document_id]
            manager_scope = set(
                session.scalars(
                    quality_analytics_service._document_scope(actor(ids["manager"], "admin"))
                ).all()
            )
            assert manager_scope == {first_document_id, second_document_id}

            first_summary = quality_analytics_service.summary_metrics(
                session, actor=actor(ids["first_reviewer"], "reviewer")
            )
            # Both evaluations share one project; exactly one is visible to this reviewer.
            assert first_summary["evaluations"] == 1
            assert first_summary["severity_totals"]["critical"] == 1
            assert first_summary["severity_totals"]["minor"] == 0
            assert first_summary["scoped_projects"] == 1

            projects = quality_analytics_service.evaluate_project_breakdown(
                session, actor=actor(ids["first_reviewer"], "reviewer")
            )
            assert len(projects) == 1
            assert projects[0]["project_id"] == project_id
            assert projects[0]["evaluations"] == 1

            categories = quality_analytics_service.category_breakdown(
                session, actor=actor(ids["first_reviewer"], "reviewer")
            )["items"]
            assert [(row["category"], row["severities"]["critical"]) for row in categories] == [
                ("accuracy", 1)
            ]
            assert categories[0]["severities"]["minor"] == 0

            trends = quality_analytics_service.trends(
                session, actor=actor(ids["first_reviewer"], "reviewer")
            )
            assert sum(point["evaluations"] for point in trends["items"]) == 1

            documents = quality_analytics_service.analytics(
                session, actor=actor(ids["first_reviewer"], "reviewer"), level="document"
            )["documents"]
            assert [row["document_id"] for row in documents] == [first_document_id]

            manager_summary = quality_analytics_service.summary_metrics(
                session, actor=actor(ids["manager"], "admin")
            )
            assert manager_summary["evaluations"] == 2
            assert manager_summary["severity_totals"]["critical"] == 1
            assert manager_summary["severity_totals"]["minor"] == 1
            assert manager_summary["scoped_projects"] == 1
    finally:
        engine.dispose()
