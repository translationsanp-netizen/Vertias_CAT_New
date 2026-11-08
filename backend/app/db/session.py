"""SQLAlchemy engine, WAL/FK pragma enforcement, FTS5 trigram index, and bootstrap."""

from __future__ import annotations

import threading
from collections.abc import Generator
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import (
    DEFAULT_DEV_DEMO_PASSWORD,
    LEGACY_DEV_DEMO_PASSWORD,
    Settings,
    get_settings,
)
from app.db.models import Base, Organisation, User
from app.security.auth import hash_password, revoke_user_sessions, verify_password
from app.services.password_policy_service import validate_password_policy
from app.services.password_reset_service import revoke_outstanding_reset_tokens_for_user
from app.services.security_audit_service import record_auth_security_event


def normalize_database_url(database_url: str) -> str:
    """Normalize cloud provider Postgres URLs (e.g. Render postgres://) for SQLAlchemy 2 + psycopg3."""
    url = database_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def create_db_engine(
    database_url: str,
    *,
    pool_size: int = 5,
    max_overflow: int = 10,
    pool_recycle_seconds: int = 1800,
) -> Engine:
    database_url = normalize_database_url(database_url)
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite and database_url != "sqlite:///:memory:":
        raw_path = database_url.removeprefix("sqlite:///")
        if raw_path:
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)

    connect_args: dict[str, Any] = {}
    engine_kwargs: dict[str, Any] = {
        "connect_args": connect_args,
        "future": True,
        "pool_pre_ping": not is_sqlite,
    }
    if is_sqlite:
        connect_args["check_same_thread"] = False
        connect_args["timeout"] = 10.0
    else:
        engine_kwargs["pool_size"] = pool_size
        engine_kwargs["max_overflow"] = max_overflow
        engine_kwargs["pool_recycle"] = pool_recycle_seconds

    engine = create_engine(database_url, **engine_kwargs)

    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _configure_sqlite(dbapi_conn: Any, _connection_record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute("PRAGMA journal_mode = WAL")
            cursor.execute("PRAGMA synchronous = NORMAL")
            cursor.execute("PRAGMA busy_timeout = 5000")
            cursor.close()

    return engine


def ensure_search_indexes(engine: Engine) -> None:
    """Create dialect-specific candidate search structures idempotently."""
    dialect = engine.dialect.name
    with engine.begin() as conn:
        if dialect == "sqlite":
            conn.execute(
                text(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS tm_entries_fts USING fts5(
                        entry_id UNINDEXED,
                        tm_id UNINDEXED,
                        source_locale UNINDEXED,
                        target_locale UNINDEXED,
                        source_norm,
                        target_plain,
                        tokenize='trigram'
                    )
                    """
                )
            )
        elif dialect == "postgresql":
            conn.execute(
                text(
                    """
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm') THEN
                            CREATE EXTENSION IF NOT EXISTS pg_trgm;
                        END IF;
                    END $$;
                    """
                )
            )
            conn.execute(
                text(
                    """
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm') THEN
                            CREATE INDEX IF NOT EXISTS ix_tm_source_trgm ON tm_entries USING gin (source_norm gin_trgm_ops);
                        END IF;
                    END $$;
                    """
                )
            )
        for ddl in (
            "CREATE INDEX IF NOT EXISTS ix_qa_findings_segment_rev ON qa_findings (segment_id, revision_no)",
            "CREATE INDEX IF NOT EXISTS ix_segments_doc_source_hash ON segments (document_id, source_hash)",
            "CREATE INDEX IF NOT EXISTS ix_segments_node_id ON segments (node_id)",
            "CREATE INDEX IF NOT EXISTS ix_sfv_org_state_updated ON source_file_versions (organisation_id, state, updated_at)",
            "CREATE INDEX IF NOT EXISTS ix_audit_org_created ON audit_events (organisation_id, created_at)",
        ):
            conn.execute(text(ddl))


def seed_default_identities(session: Session, settings: Settings) -> None:
    """Seed standalone TMU organisation and canonical enterprise role accounts."""
    org = session.get(Organisation, settings.default_org_id)
    if org is None:
        org = Organisation(
            id=settings.default_org_id,
            slug=settings.default_org_slug,
            name=settings.default_org_name,
        )
        session.add(org)
        session.flush()

    default_users = [
        (
            settings.default_admin_id,
            "admin@tmu.local",
            "Elena Rostova",
            "admin",
            "Platform Administrator",
        ),
        (
            settings.default_pm_id,
            "pm@tmu.local",
            "Tariq Mansoor",
            "pm",
            "Localization Project Manager",
        ),
        (
            settings.default_translator_id,
            "translator@tmu.local",
            "Mariam Karimi",
            "translator",
            "Senior Legal & Technical Translator",
        ),
        (
            settings.default_reviewer_id,
            "reviewer@tmu.local",
            "Dr. Farhad Rahimi",
            "reviewer",
            "Lead Linguistic Reviewer",
        ),
        (
            settings.default_client_id,
            "client@tmu.local",
            "Nadia Wardak",
            "client",
            "External Client Representative",
        ),
    ]
    # Hardened-environment rejection of `DEFAULT_DEV_DEMO_PASSWORD` is enforced at app
    # boot (`Settings.validate_deployment_security()`); `seed_default_identities` enforces
    # the centralized WP-3 policy on any configured bootstrap password.
    validate_password_policy(
        settings.default_demo_password,
        allow_dev_bootstrap_default=True,
        dev_bootstrap_default_value=DEFAULT_DEV_DEMO_PASSWORD,
    )
    rotate_default_pw = settings.default_demo_password not in {
        DEFAULT_DEV_DEMO_PASSWORD,
        LEGACY_DEV_DEMO_PASSWORD,
    }
    shared_pw_hash: str | None = None
    is_pg = session.get_bind().dialect.name == "postgresql"
    for uid, email, display_name, role, job_title in sorted(
        default_users,
        key=lambda item: item[0],
    ):
        user_stmt = select(User).where(User.id == uid).execution_options(populate_existing=True)
        if is_pg:
            user_stmt = user_stmt.with_for_update()
        with session.no_autoflush:
            existing = session.scalar(user_stmt)
        if existing is None:
            if shared_pw_hash is None:
                shared_pw_hash = hash_password(settings.default_demo_password)
            session.add(
                User(
                    id=uid,
                    organisation_id=org.id,
                    email=email,
                    display_name=display_name,
                    role=role,
                    job_title=job_title,
                    is_active=True,
                    password_hash=shared_pw_hash,
                )
            )
        elif existing.password_hash is None or (
            rotate_default_pw
            and (
                verify_password(DEFAULT_DEV_DEMO_PASSWORD, existing.password_hash)
                or verify_password(LEGACY_DEV_DEMO_PASSWORD, existing.password_hash)
            )
        ):
            had_previous_hash = existing.password_hash is not None
            if shared_pw_hash is None:
                shared_pw_hash = hash_password(settings.default_demo_password)
            existing.password_hash = shared_pw_hash
            if not existing.job_title:
                existing.job_title = job_title
            if had_previous_hash:
                revoked_n = revoke_user_sessions(
                    session,
                    user_id=existing.id,
                    organisation_id=existing.organisation_id,
                    reason="bootstrap_password_rotated",
                )
                revoked_reset_n = revoke_outstanding_reset_tokens_for_user(
                    session,
                    user_id=existing.id,
                    organisation_id=existing.organisation_id,
                    reason="bootstrap_password_rotated",
                )
                record_auth_security_event(
                    session,
                    settings,
                    event_type="auth.password.bootstrap_rotated",
                    outcome="revoked" if revoked_n else "success",
                    organisation_id=existing.organisation_id,
                    user_id=existing.id,
                    email_for_hmac=existing.email,
                    metadata={
                        "revoked_sessions_count": revoked_n,
                        "revoked_reset_tokens_count": revoked_reset_n,
                    },
                )
    session.commit()


class DatabaseManager:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.engine = create_db_engine(
            self.settings.database_url,
            pool_size=self.settings.db_pool_size,
            max_overflow=self.settings.db_max_overflow,
            pool_recycle_seconds=self.settings.db_pool_recycle_seconds,
        )
        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )
        self._initialized = False
        self._init_lock = threading.Lock()

    def initialize_for_runtime(self, create_tables_if_missing: bool = True) -> None:
        from app.services.mfa_service import validate_runtime_mfa_startup_state

        with self._init_lock:
            if create_tables_if_missing:
                Base.metadata.create_all(self.engine)
            ensure_search_indexes(self.engine)
            with self.session_factory() as session:
                seed_default_identities(session, self.settings)
                validate_runtime_mfa_startup_state(session, self.settings)
            self._initialized = True

    def ensure_initialized(self) -> None:
        if not self._initialized:
            self.initialize_for_runtime(create_tables_if_missing=True)

    def get_session(self) -> Generator[Session, None, None]:
        self.ensure_initialized()
        with self.session_factory() as session:
            yield session
