"""Stage B persistence, migration, SQL constraint, and artifact integrity tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    DocumentModel,
    DocumentNode,
    ExportDelivery,
    Organisation,
    ProcessingJob,
    Project,
    Segment,
    SegmentRevision,
    SourceFileVersion,
)
from app.db.session import create_db_engine, normalize_database_url, seed_default_identities
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.storage.artifacts import LocalImmutableArtifactStore


def _make_alembic_cfg(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_upgrade_downgrade_and_fresh_reupgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "mig_test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = _make_alembic_cfg(db_url)

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    expected_tables = {
        "organisations",
        "users",
        "projects",
        "artifacts",
        "source_file_versions",
        "document_models",
        "document_nodes",
        "segments",
        "inline_tags",
        "segment_revisions",
        "qa_findings",
        "translation_memories",
        "tm_entries",
        "termbases",
        "term_concepts",
        "terms",
        "processing_jobs",
        "audit_events",
        "tm_entries_fts",
        "project_tm_bindings",
        "project_termbase_bindings",
    }
    assert expected_tables.issubset(tables)

    command.downgrade(cfg, "base")
    tables_after_down = set(inspect(engine).get_table_names()) - {"alembic_version"}
    assert tables_after_down == set()

    command.upgrade(cfg, "head")
    assert expected_tables.issubset(set(inspect(engine).get_table_names()))
    engine.dispose()


def test_sql_foreign_keys_unique_keys_and_check_constraints_enforced(tmp_path: Path) -> None:
    db_path = tmp_path / "constraints.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    command.upgrade(_make_alembic_cfg(db_url), "head")

    settings = Settings(database_url=db_url, storage_root=tmp_path / "store")
    engine = create_db_engine(db_url)
    store = LocalImmutableArtifactStore(settings.storage_root, max_upload_bytes=1024 * 1024)

    with Session(engine) as session:
        seed_default_identities(session, settings)

        # 1. Foreign key violation rejected at DB layer
        bad_proj = Project(
            organisation_id="non-existent-org-id",
            name="Bad FK",
            source_locale="en-US",
            target_locale="fa-AF",
        )
        session.add(bad_proj)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 2. Check constraint on project status rejected at DB layer
        bad_status_proj = Project(
            organisation_id=settings.default_org_id,
            name="Bad Status",
            source_locale="en-US",
            target_locale="fa-AF",
            status="invalid_status",
        )
        session.add(bad_status_proj)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 3. Valid hierarchy + unique natural_key & revision idempotency constraints
        proj = Project(
            organisation_id=settings.default_org_id,
            name="Valid Project",
            source_locale="en-US",
            target_locale="ps-AF",
        )
        session.add(proj)
        session.flush()

        staged = store.stage_bytes(b"PK\x03\x04dummy", "sample.docx")
        art = store.promote_staged_blob(
            session,
            staged,
            organisation_id=settings.default_org_id,
            project_id=proj.id,
            kind="source",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        sfv = SourceFileVersion(
            organisation_id=settings.default_org_id,
            project_id=proj.id,
            source_artifact_id=art.id,
            logical_filename="sample.docx",
            version_number=1,
            detected_format="docx",
            filter_id="docx-ooxml",
            filter_version="1.0.0",
            segmentation_profile_version="srx-default-v1",
            source_locale="en-US",
            target_locale="ps-AF",
            state="ready",
        )
        session.add(sfv)
        session.flush()

        doc = DocumentModel(source_file_version_id=sfv.id, format="docx")
        session.add(doc)
        session.flush()

        node = DocumentNode(
            document_id=doc.id,
            node_type="paragraph",
            story_kind="body",
            part_name="word/document.xml",
            structural_path="body/p[0]",
            breadcrumb="Body > P1",
            order_index=0,
        )
        session.add(node)
        session.flush()

        seg1 = Segment(
            organisation_id=settings.default_org_id,
            project_id=proj.id,
            document_id=doc.id,
            node_id=node.id,
            natural_key="a" * 64,
            ordinal=1,
            ordinal_in_node=0,
            source_text="Hello.",
            source_plain="Hello.",
            source_norm="hello.",
            source_hash="b" * 64,
            context_hash="c" * 64,
        )
        session.add(seg1)
        session.flush()

        # Duplicate natural_key in same document must fail
        seg_dup = Segment(
            organisation_id=settings.default_org_id,
            project_id=proj.id,
            document_id=doc.id,
            node_id=node.id,
            natural_key="a" * 64,
            ordinal=2,
            ordinal_in_node=1,
            source_text="World.",
            source_plain="World.",
            source_norm="world.",
            source_hash="d" * 64,
            context_hash="e" * 64,
        )
        session.add(seg_dup)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

    engine.dispose()


def test_artifact_store_sha256_tamper_and_upload_limits(tmp_path: Path) -> None:
    db_path = tmp_path / "artifacts.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    command.upgrade(_make_alembic_cfg(db_url), "head")

    settings = Settings(database_url=db_url, storage_root=tmp_path / "store", max_upload_bytes=128)
    engine = create_db_engine(db_url)
    store = LocalImmutableArtifactStore(settings.storage_root, max_upload_bytes=settings.max_upload_bytes)

    # Empty upload rejected
    with pytest.raises(CatDomainError) as exc_empty:
        store.stage_bytes(b"", "empty.docx")
    assert exc_empty.value.code == DiagnosticErrorCode.UPLOAD_EMPTY_FILE

    # Oversized upload rejected
    with pytest.raises(CatDomainError) as exc_large:
        store.stage_bytes(b"x" * 200, "huge.docx")
    assert exc_large.value.code == DiagnosticErrorCode.UPLOAD_TOO_LARGE

    with Session(engine) as session:
        seed_default_identities(session, settings)
        staged = store.stage_bytes(b"immutable-docx-bytes", "../../evil_name.docx")
        art = store.promote_staged_blob(
            session,
            staged,
            organisation_id=settings.default_org_id,
            project_id=None,
            kind="source",
            media_type="application/octet-stream",
        )
        session.commit()

        assert art.original_filename == "evil_name.docx"
        assert store.read_verified_bytes(art) == b"immutable-docx-bytes"

        # Tamper physical file on disk and verify SHA-256 read guard catches it
        phys_path = store.objects_dir / art.object_key
        phys_path.chmod(0o644)
        phys_path.write_bytes(b"corrupted-bytes")

        with pytest.raises(CatDomainError) as exc_tamper:
            store.read_verified_bytes(art)
        assert exc_tamper.value.code == DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH

    engine.dispose()


def test_render_postgres_url_normalization() -> None:
    assert (
        normalize_database_url("postgres://u:p@dpg-123.oregon-postgres.render.com/catdb")
        == "postgresql+psycopg://u:p@dpg-123.oregon-postgres.render.com/catdb"
    )
    assert (
        normalize_database_url("postgresql://u:p@localhost:5432/catdb")
        == "postgresql+psycopg://u:p@localhost:5432/catdb"
    )
    assert normalize_database_url("sqlite:////var/data/tmu_cat.db") == "sqlite:////var/data/tmu_cat.db"


def test_vercel_serverless_runtime_defaults_and_cold_start_artifact_rehydration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db.models import Artifact
    from app.db.session import DatabaseManager

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.setenv("POSTGRES_URL", "postgres://u:p@ep-neon.us-east-1.aws.neon.tech/verceldb?sslmode=require")
    monkeypatch.delenv("TMU_CAT_DATABASE_URL", raising=False)

    vercel_settings = Settings()
    assert vercel_settings.environment == "vercel-production"
    assert vercel_settings.persist_artifacts_in_db is True
    assert "tmu_cat_runtime" in vercel_settings.storage_root.as_posix()
    assert normalize_database_url(vercel_settings.database_url).startswith(
        "postgresql+psycopg://u:p@ep-neon.us-east-1.aws.neon.tech/verceldb"
    )

    # Verify lazy initialization without lifespan + serverless cold-start blob rehydration
    db_path = tmp_path / "serverless_sim.db"
    sim_settings = Settings(
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_root=tmp_path / "ephemeral_tmp_instance_a",
        persist_artifacts_in_db=True,
    )
    db_mgr = DatabaseManager(sim_settings)
    # Call get_session() directly without initialize_for_runtime() (simulates no ASGI lifespan)
    gen = db_mgr.get_session()
    session = next(gen)
    try:
        store_a = LocalImmutableArtifactStore(
            sim_settings.storage_root,
            max_upload_bytes=1024 * 1024,
            persist_blobs_in_db=True,
        )
        staged = store_a.stage_bytes(b"serverless-durable-docx-payload", "contract.docx")
        art = store_a.promote_staged_blob(
            session,
            staged,
            organisation_id=sim_settings.default_org_id,
            project_id=None,
            kind="source",
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        art_id = art.id
        session.commit()
    finally:
        gen.close()

    # Simulate cold start on Function Instance B with a completely empty /tmp directory
    store_b = LocalImmutableArtifactStore(
        tmp_path / "ephemeral_tmp_instance_b",
        max_upload_bytes=1024 * 1024,
        persist_blobs_in_db=True,
    )
    gen2 = db_mgr.get_session()
    session2 = next(gen2)
    try:
        loaded_art = session2.get(Artifact, art_id)
        assert loaded_art is not None
        assert not (store_b.objects_dir / loaded_art.object_key).exists()
        assert store_b.read_verified_bytes(loaded_art) == b"serverless-durable-docx-payload"
        assert (store_b.objects_dir / loaded_art.object_key).is_file()
    finally:
        gen2.close()
    db_mgr.engine.dispose()


def test_postgresql_alembic_sql_widens_version_num_and_enables_pg_trgm() -> None:
    """Verify PostgreSQL offline DDL widens alembic_version.version_num before 42-char 0003 revision."""
    import io
    from contextlib import redirect_stdout

    cfg = _make_alembic_cfg("postgresql+psycopg://cat_user:cat_pass@localhost:5432/tmu_cat_staging")
    buf = io.StringIO()
    with redirect_stdout(buf):
        command.upgrade(cfg, "head", sql=True)
    sql_text = buf.getvalue()

    widen_idx = sql_text.find("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")
    rev3_idx = sql_text.find("0003_enterprise_workflow_and_collaboration")
    trgm_ext_idx = sql_text.find("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    trgm_gin_idx = sql_text.find("CREATE INDEX IF NOT EXISTS ix_tm_source_trgm")

    assert widen_idx != -1, "Missing PostgreSQL alembic_version VARCHAR(128) widening DDL"
    assert widen_idx < rev3_idx, "alembic_version must be widened before writing 42-char revision 0003"
    assert trgm_ext_idx != -1 and trgm_gin_idx != -1 and trgm_ext_idx < trgm_gin_idx


def test_migration_0013_downgrade_fails_closed_preserving_multiformat_history_and_succeeds_when_clean(
    tmp_path: Path,
) -> None:
    """Verify 0013 downgrade never rewrites multi-format history to docx and fails closed cleanly."""
    db_file = tmp_path / "downgrade_0013_guard.db"
    db_url = f"sqlite:///{db_file}"
    cfg = _make_alembic_cfg(db_url)
    command.upgrade(cfg, "head")

    settings = Settings(database_url=db_url, storage_root=tmp_path / "storage")
    engine = create_db_engine(db_url)
    store = LocalImmutableArtifactStore(settings.storage_root, max_upload_bytes=settings.max_upload_bytes)

    with Session(engine) as session:
        seed_default_identities(session, settings)
        proj = Project(
            organisation_id=settings.default_org_id,
            name="Multiformat History Guard",
            source_locale="en-US",
            target_locale="fa-AF",
        )
        session.add(proj)
        session.flush()

        staged = store.stage_bytes(b"PK\x03\x04xlsx", "budget.xlsx")
        art = store.promote_staged_blob(
            session,
            staged,
            organisation_id=settings.default_org_id,
            project_id=proj.id,
            kind="source",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        sfv = SourceFileVersion(
            organisation_id=settings.default_org_id,
            project_id=proj.id,
            source_artifact_id=art.id,
            logical_filename="budget.xlsx",
            version_number=1,
            detected_format="xlsx",
            filter_id="xlsx-ooxml",
            filter_version="1.0.0",
            segmentation_profile_version="srx-default-v1",
            source_locale="en-US",
            target_locale="fa-AF",
            state="ready",
        )
        session.add(sfv)
        session.flush()

        doc = DocumentModel(source_file_version_id=sfv.id, format="xlsx")
        session.add(doc)
        session.flush()

        job = ProcessingJob(
            organisation_id=settings.default_org_id,
            project_id=proj.id,
            source_file_version_id=sfv.id,
            job_type="export_xlsx",
            state="succeeded",
            current_stage="complete",
            idempotency_key="exp-xlsx-guard-1",
        )
        deliv = ExportDelivery(
            organisation_id=settings.default_org_id,
            project_id=proj.id,
            document_id=doc.id,
            source_file_version_id=sfv.id,
            artifact_id=art.id,
            export_format="xlsx",
            filename="budget_fa-AF.xlsx",
            sha256=art.sha256,
            size_bytes=art.size_bytes,
        )
        session.add_all([job, deliv])
        session.commit()
        sfv_id, doc_id, job_id, deliv_id = sfv.id, doc.id, job.id, deliv.id

    # Downgrade MUST fail closed and leave every multi-format record untouched!
    with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0013_multiformat_document_pipeline"):
        command.downgrade(cfg, "0012_p0b_wp4_enterprise_mfa")

    with Session(engine) as session:
        assert session.get(SourceFileVersion, sfv_id).detected_format == "xlsx"
        assert session.get(DocumentModel, doc_id).format == "xlsx"
        assert session.get(ProcessingJob, job_id).job_type == "export_xlsx"
        assert session.get(ExportDelivery, deliv_id).export_format == "xlsx"

        # Removing the incompatible post-0012 records allows clean downgrade + re-upgrade
        session.delete(session.get(ExportDelivery, deliv_id))
        session.delete(session.get(ProcessingJob, job_id))
        session.delete(session.get(DocumentModel, doc_id))
        session.delete(session.get(SourceFileVersion, sfv_id))
        session.commit()

    engine.dispose()
    command.downgrade(cfg, "0012_p0b_wp4_enterprise_mfa")
    command.upgrade(cfg, "head")




