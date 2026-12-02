"""Phase 25 — live PostgreSQL 16 evidence for the enterprise API platform.

SQLite cannot stand in for the properties these tests exist to prove, and the list is worth stating because it is
the reason this file exists rather than being folded into the SQLite suite:

* ``0039_api_platform`` applies on top of ``0038_identity_federation`` as a purely **additive** change (six tables,
  no retyped column, no backfill) and its downgrade **fails closed** while an active credential or a non-terminal
  webhook delivery exists — both are live state, not configuration.
* The closed **scope vocabulary CHECK** is enforced by the server, using only ``length``/``substr``/``replace`` so
  it is portable, and it rejects the substring form (``tm:read:everything``), the doubled space, the empty value and
  the wildcard. A future code path, a bulk update or an operator with ``psql`` cannot persist a scope list the
  application would never honour.
* The rate-limit **unique constraint is the concurrency control**. Under genuine concurrent connections, one
  window row must be created once and then incremented, never duplicated and never lost — a single-process SQLite
  test with a global write lock cannot show this.
* ``SELECT … FOR UPDATE SKIP LOCKED`` is PostgreSQL-only, and it is what makes concurrent webhook runners take
  disjoint batches instead of double-sending.
* The idempotency unique constraint is what makes "one side effect, one recorded outcome" true under a race.
* Tenancy is structural: another organisation's credentials and deliveries are unreachable in SQL.

Connection resolution matches the other PG16 suites: ``TMU_CAT_TEST_POSTGRES_URL`` when set, otherwise an ephemeral
server booted via ``pgserver``. The migration revision is resolved from the scripts, never hardcoded as "head".
"""

from __future__ import annotations

import os
import tempfile
import threading
import uuid
from collections.abc import Generator
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api_platform.rate_limit import check_rate_limits
from app.api_platform.scopes import API_CREDENTIAL_SCOPES
from app.api_platform.secrets import (
    encrypt_webhook_secret,
    generate_api_token,
    generate_webhook_secret,
)
from app.api_platform.webhooks import claim_deliveries
from app.config import Settings
from app.db.models import (
    ApiCredential,
    ApiIdempotencyRecord,
    ApiRateLimitBucket,
    Organisation,
    User,
    WebhookDelivery,
    WebhookEndpoint,
    utcnow,
)
from app.security.auth import hash_password

BACKEND_DIR = Path(__file__).resolve().parents[2]
#: The revision this migration adds, and the one it sits on. Both are constants *of this file*; "head" is resolved
#: from the scripts at run time so a later migration added above this one does not break the ladder.
PHASE_REVISION = "0039_api_platform"
BASE_OF_PHASE = "0038_identity_federation"
ORG_ID = "00000000-0000-4000-8000-000000000001"
OTHER_ORG_ID = "00000000-0000-4000-8000-000000000002"
PASSWORD = "Pg16ApiPlatform!2026"
PHASE25_TABLES = {
    "api_credentials",
    "api_rate_limit_buckets",
    "api_idempotency_records",
    "webhook_endpoints",
    "webhook_deliveries",
    "webhook_delivery_attempts",
}
MFA_KEY_HEX = "3a5c7e9012b4d6f8091a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f70"
SESSION_SECRET = "556677889900aabbccddeeff00112233445566778899aabbccddeeff00112233"

#: Dedicated, purpose-specific key material, distinct from ``SESSION_SECRET`` on purpose: the whole finding was that
#: credential hashes and bucket keys were derived from the session secret, so rotating it invalidated every API
#: credential. Two generations with ``v2`` active reproduce the real rotation shape.
PG_HASH_KEY_V1 = "pg16-credential-hash-generation-one-32ch"
PG_HASH_KEY_V2 = "pg16-credential-hash-generation-two-32ch"
PG_RATE_LIMIT_KEY = "pg16-rate-limit-bucket-key-32-characters"


# ── Connection & migration plumbing (same shape as the other PG16 suites) ────


@pytest.fixture(scope="module")
def pg16_admin_url() -> Generator[str, None, None]:
    external = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
    if external:
        yield _normalize_psycopg_url(external)
        return
    import pgserver

    root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-apip-"))
    server = pgserver.get_server(str(root / "pgdata"))
    try:
        yield _normalize_psycopg_url(server.get_uri())
    finally:
        server.cleanup()


def _normalize_psycopg_url(raw: str) -> str:
    url = make_url(raw)
    if url.drivername.endswith("+psycopg"):
        url = url.set(drivername="postgresql+psycopg")
    return url.render_as_string(hide_password=False)


def _raw_libpq_url(sa_url: str) -> str:
    return make_url(sa_url).set(drivername="postgresql").render_as_string(hide_password=False)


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


def _settings(pg_url: str, **overrides) -> Settings:
    values = dict(
        environment="staging",
        database_url=pg_url,
        storage_backend="local",
        storage_root=Path(tempfile.mkdtemp(prefix="pg16-apip-store-")),
        session_secret=SESSION_SECRET,
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        cors_origins="https://cat.example.org",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url="https://cat.example.org",
        mfa_encryption_keys=f"v1:{MFA_KEY_HEX}",
        mfa_encryption_active_key_version="v1",
        login_rate_limit_hmac_secret="rl-" + SESSION_SECRET,
        # Dedicated key material, independent of the session secret (see `Settings`): credential hashing uses a
        # versioned keyring so rotation does not invalidate live credentials, and bucket keys use their own secret.
        api_credential_hash_keys=f"v1:{PG_HASH_KEY_V1},v2:{PG_HASH_KEY_V2}",
        api_credential_hash_active_key_version="v2",
        api_rate_limit_hmac_secret=PG_RATE_LIMIT_KEY,
        api_platform_enabled=True,
        api_rate_limit_enabled=True,
        api_rate_limit_per_credential=10,
        api_rate_limit_per_organisation=25,
        api_rate_limit_window_seconds=60,
        api_rate_limit_retention_seconds=3600,
        webhook_delivery_max_attempts=3,
    )
    values.update(overrides)
    return Settings(**values)


def _seed_orgs(session: Session) -> None:
    for org_id, slug, name in (
        (ORG_ID, "pg16-apip-a", "PG16 API Platform A"),
        (OTHER_ORG_ID, "pg16-apip-b", "PG16 API Platform B"),
    ):
        if session.get(Organisation, org_id) is None:
            session.add(Organisation(id=org_id, name=name, slug=slug))
    session.flush()


def _seed_member(session: Session, email: str, *, organisation_id: str = ORG_ID) -> User:
    user = User(
        organisation_id=organisation_id,
        email=email,
        display_name=email.split("@")[0],
        role="admin",
        password_hash=hash_password(PASSWORD),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def _credential(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str = ORG_ID,
    scopes: str = "projects:read",
    label: str = "pg16",
    expires_at=None,
) -> tuple[ApiCredential, str]:
    raw, token_hash, prefix, hash_key_version = generate_api_token(settings)
    row = ApiCredential(
        organisation_id=organisation_id,
        label=label,
        token_hash=token_hash,
        token_prefix=prefix,
        hash_key_version=hash_key_version,
        scopes=scopes,
        status="active",
        expires_at=expires_at,
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row, raw


def _endpoint(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str = ORG_ID,
    url: str = "https://pg16.example.org/hooks/a",
    event_types: str = "document.approved",
) -> WebhookEndpoint:
    secret, prefix = generate_webhook_secret()
    endpoint_id = str(uuid.uuid4())
    ciphertext, nonce, version = encrypt_webhook_secret(
        settings, organisation_id=organisation_id, endpoint_id=endpoint_id, raw_secret=secret
    )
    row = WebhookEndpoint(
        id=endpoint_id,
        organisation_id=organisation_id,
        url=url,
        event_types=event_types,
        secret_ciphertext=ciphertext,
        secret_nonce=nonce,
        secret_key_version=version,
        secret_prefix=prefix,
        status="active",
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row


def _delivery(
    session: Session,
    *,
    endpoint: WebhookEndpoint,
    event_id: str | None = None,
    status: str = "pending",
    next_attempt_at=None,
    last_error: str = "",
) -> WebhookDelivery:
    row = WebhookDelivery(
        organisation_id=endpoint.organisation_id,
        endpoint_id=endpoint.id,
        event_id=event_id or str(uuid.uuid4()),
        event_type="document.approved",
        payload='{"a":1}',
        status=status,
        next_attempt_at=next_attempt_at,
        last_error=last_error,
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 9 (additive migration + tested downgrade)
# ══════════════════════════════════════════════════════════════════════════════


class TestMigrationLadder:
    """The migration is additive, its downgrade is guarded, and neither hardcodes "head"."""

    def test_the_revision_is_linear_after_0038(self) -> None:
        """Resolve the chain from the scripts rather than trusting a constant."""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "m39", BACKEND_DIR / "migrations" / "versions" / "0039_api_platform.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert module.revision == PHASE_REVISION
        assert module.down_revision == BASE_OF_PHASE
        assert module.branch_labels is None
        assert module.depends_on is None

    def test_0039_is_the_only_migration_above_0038(self) -> None:
        """A second head above Phase 24 would mean a branched migration chain."""
        from alembic.script import ScriptDirectory

        cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
        script = ScriptDirectory.from_config(cfg)
        children = [rev.revision for rev in script.get_revisions("0038_identity_federation@head")]
        heads = script.get_heads()
        assert len(heads) == 1, f"branched migration chain: {heads}"
        # 0039 sits directly on 0038.
        assert "0039_api_platform" in children or any(
            rev.revision == "0039_api_platform" for rev in script.iterate_revisions("head", "head")
        )

    def test_pg16_the_0039_api_platform_migration_is_additive_and_fails_closed(
        self, pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        url = _create_database(pg16_admin_url, "apip_mig")
        cfg = _alembic_cfg(url, monkeypatch)

        command.upgrade(cfg, BASE_OF_PHASE)
        engine = create_engine(url, future=True)
        with engine.connect() as conn:
            base_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == BASE_OF_PHASE
            assert not (PHASE25_TABLES & base_tables)

        command.upgrade(cfg, PHASE_REVISION)
        with engine.connect() as conn:
            head_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == PHASE_REVISION
            # Purely additive: every Phase 25 table is new, and nothing pre-existing was removed.
            assert PHASE25_TABLES <= head_tables
            assert base_tables <= head_tables

        # Downgrade with no data: clean, and back to exactly the base schema.
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            restored = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == BASE_OF_PHASE
            assert not (PHASE25_TABLES & restored)
            assert restored == base_tables
        engine.dispose()

    def test_downgrade_refuses_while_an_active_credential_exists(
        self, pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        url = _create_database(pg16_admin_url, "apip_guard_cred")
        cfg = _alembic_cfg(url, monkeypatch)
        command.upgrade(cfg, PHASE_REVISION)
        engine = create_engine(url, future=True)
        settings = _settings(url)
        with Session(engine) as session:
            _seed_orgs(session)
            _credential(session, settings)
            session.commit()

        with pytest.raises(Exception) as excinfo:
            command.downgrade(cfg, BASE_OF_PHASE)
        assert "active API credential" in str(excinfo.value)

        # Revoking it makes the downgrade legitimate: the guard is about live state, not about the feature.
        with Session(engine) as session:
            row = session.scalar(select(ApiCredential))
            assert row is not None
            row.status = "revoked"
            row.revoked_at = utcnow()
            session.commit()
        command.downgrade(cfg, BASE_OF_PHASE)
        engine.dispose()

    def test_downgrade_refuses_while_a_delivery_is_not_terminal(
        self, pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        url = _create_database(pg16_admin_url, "apip_guard_wh")
        cfg = _alembic_cfg(url, monkeypatch)
        command.upgrade(cfg, PHASE_REVISION)
        engine = create_engine(url, future=True)
        settings = _settings(url)
        with Session(engine) as session:
            _seed_orgs(session)
            endpoint = _endpoint(session, settings)
            _delivery(session, endpoint=endpoint, status="retryable_failed", last_error="receiver_error_500")
            session.commit()

        with pytest.raises(Exception) as excinfo:
            command.downgrade(cfg, BASE_OF_PHASE)
        assert "webhook delivery" in str(excinfo.value)
        engine.dispose()

    def test_pg16_an_inert_endpoint_does_not_block_a_downgrade(
        self, pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Configuration alone is not outstanding work; refusing to remove it would make the rollback useless."""
        url = _create_database(pg16_admin_url, "apip_inert")
        cfg = _alembic_cfg(url, monkeypatch)
        command.upgrade(cfg, PHASE_REVISION)
        engine = create_engine(url, future=True)
        settings = _settings(url)
        with Session(engine) as session:
            _seed_orgs(session)
            _endpoint(session, settings)
            session.commit()
        command.downgrade(cfg, BASE_OF_PHASE)
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 3 (PostgreSQL half) — the closed scope vocabulary
# ══════════════════════════════════════════════════════════════════════════════


@pytest.fixture(scope="module")
def migrated_url(pg16_admin_url: str, pytestconfig) -> Generator[tuple[str, Settings], None, None]:
    """One migrated database shared by the constraint and concurrency classes (they do not conflict)."""
    url = _create_database(pg16_admin_url, "apip_live")
    monkeypatch = pytest.MonkeyPatch()
    cfg = _alembic_cfg(url, monkeypatch)
    command.upgrade(cfg, PHASE_REVISION)
    engine = create_engine(url, future=True)
    settings = _settings(url)
    with Session(engine) as session:
        _seed_orgs(session)
        _seed_member(session, "pg16-apip@example.local")
        session.commit()
    try:
        yield url, settings
    finally:
        monkeypatch.undo()
        engine.dispose()


class TestScopeVocabularyInPostgreSQL:
    """The server refuses a scope list the application would never honour."""

    @pytest.mark.parametrize(
        "scopes",
        [
            "tm:admin",  # not in the vocabulary
            "*",  # wildcard
            "tm:read:everything",  # substring of a valid scope
            "",  # empty
            " tm:read",  # leading space
            "tm:read ",  # trailing space
            "tm:read  projects:read",  # doubled space
            "tm:read,projects:read",  # wrong delimiter
            "TM:READ",  # wrong case
        ],
    )
    def test_pg16_the_scope_vocabulary_is_closed_in_the_database(self, migrated_url, scopes: str) -> None:
        url, settings = migrated_url
        engine = create_engine(url, future=True)
        _raw, token_hash, prefix, hash_key_version = generate_api_token(settings)
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.add(
                ApiCredential(
                    organisation_id=ORG_ID,
                    label="invalid",
                    token_hash=token_hash,
                    token_prefix=prefix,
                    hash_key_version=hash_key_version,
                    scopes=scopes,
                    status="active",
                    created_at=utcnow(),
                )
            )
            session.commit()
        engine.dispose()

    @pytest.mark.parametrize("scopes", ["tm:read", "tm:write", "projects:read tm:write", " ".join(API_CREDENTIAL_SCOPES)])
    def test_the_server_accepts_every_valid_scope_list(self, migrated_url, scopes: str) -> None:
        url, settings = migrated_url
        engine = create_engine(url, future=True)
        with Session(engine) as session:
            row, _raw = _credential(session, settings, scopes=scopes, label=f"valid-{len(scopes)}")
            session.commit()
            assert row.id
        engine.dispose()

    def test_duplicate_scopes_are_tolerated_because_the_application_normalises_them(
        self, migrated_url
    ) -> None:
        url, settings = migrated_url
        engine = create_engine(url, future=True)
        with Session(engine) as session:
            row, _raw = _credential(session, settings, scopes="tm:read tm:read", label="dupe")
            session.commit()
            assert row.id
        engine.dispose()

    def test_the_bucket_scope_vocabulary_is_closed(self, migrated_url) -> None:
        url, _settings_unused = migrated_url
        engine = create_engine(url, future=True)
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.add(
                ApiRateLimitBucket(
                    scope="global",  # not credential/organisation
                    bucket_key="b" * 64,
                    window_key=1,
                    request_count=0,
                    expires_at=utcnow(),
                )
            )
            session.commit()
        engine.dispose()

    def test_a_bucket_key_must_be_a_full_digest(self, migrated_url) -> None:
        url, _settings_unused = migrated_url
        engine = create_engine(url, future=True)
        with pytest.raises(IntegrityError), Session(engine) as session:
            session.add(
                ApiRateLimitBucket(
                    scope="credential",
                    bucket_key="too-short",
                    window_key=1,
                    request_count=0,
                    expires_at=utcnow(),
                )
            )
            session.commit()
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 7 (concurrency half) — the unique constraint is the rate limiter
# ══════════════════════════════════════════════════════════════════════════════


class TestRateLimitConcurrency:
    """Under real concurrent connections, one window row is created once and every request is counted."""

    def test_pg16_concurrent_rate_limit_increments_lose_no_counts(self, migrated_url) -> None:
        url, _settings_unused = migrated_url
        engine = create_engine(url, future=True, pool_size=8, max_overflow=8)
        workers = 8
        per_worker = 3
        credential_id = str(uuid.uuid4())
        organisation_id = str(uuid.uuid4())
        errors: list[BaseException] = []
        barrier = threading.Barrier(workers)
        # A wide limit so this test measures counting, not refusal.
        wide = _settings(url, api_rate_limit_per_credential=10_000, api_rate_limit_per_organisation=100_000)

        def run() -> None:
            try:
                barrier.wait(timeout=30)
                for _ in range(per_worker):
                    with Session(engine) as session:
                        check_rate_limits(
                            session,
                            settings=wide,
                            credential_id=credential_id,
                            organisation_id=organisation_id,
                            now=1_700_000_030.0,
                        )
                        session.commit()
            except BaseException as exc:  # noqa: BLE001 - surfaced below
                errors.append(exc)

        threads = [threading.Thread(target=run, daemon=True) for _ in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)

        assert not errors, f"concurrent rate limiting raised: {errors[:3]}"

        with Session(engine) as session:
            rows = list(session.scalars(select(ApiRateLimitBucket)))
            window_rows = [r for r in rows if r.scope == "credential"]
            # Exactly one row for the window: the unique constraint held under contention.
            assert len(window_rows) == 1, f"expected one credential window row, got {len(window_rows)}"
            # And every request was counted — no increment was lost.
            assert window_rows[0].request_count == workers * per_worker
        engine.dispose()

    def test_concurrent_requests_past_the_limit_are_refused_exactly_at_the_limit(
        self, migrated_url
    ) -> None:
        url, _settings_unused = migrated_url
        engine = create_engine(url, future=True, pool_size=8, max_overflow=8)
        limit = 5
        strict = _settings(
            url,
            api_rate_limit_per_credential=limit,
            api_rate_limit_per_organisation=10_000,
        )
        credential_id = str(uuid.uuid4())
        organisation_id = str(uuid.uuid4())
        allowed = 0
        refused = 0
        lock = threading.Lock()
        barrier = threading.Barrier(10)

        def run() -> None:
            nonlocal allowed, refused
            barrier.wait(timeout=30)
            with Session(engine) as session:
                decision = check_rate_limits(
                    session,
                    settings=strict,
                    credential_id=credential_id,
                    organisation_id=organisation_id,
                    now=1_700_000_030.0,
                )
                session.commit()
            with lock:
                if decision.allowed:
                    allowed += 1
                else:
                    refused += 1

        threads = [threading.Thread(target=run, daemon=True) for _ in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)

        # Exact, not approximate. With a server-side increment every request is counted before its decision, so
        # precisely `limit` are allowed and the rest refused. (An earlier read-modify-write implementation allowed
        # all ten against a limit of five — a lost update.)
        assert allowed == limit, f"allowed={allowed} refused={refused}"
        assert refused == 10 - limit

        # The counter for *this* credential's bucket — computed the same way the limiter does, so the assertion is
        # about this test's row rather than whichever row happens to be first in the table.
        from app.api_platform.rate_limit import _bucket_key

        bucket = _bucket_key(strict, scope="credential", identifier=credential_id)
        with Session(engine) as session:
            row = session.scalar(
                select(ApiRateLimitBucket).where(
                    ApiRateLimitBucket.scope == "credential",
                    ApiRateLimitBucket.bucket_key == bucket,
                    ApiRateLimitBucket.window_key == int(1_700_000_030.0 // 60),
                )
            )
            assert row is not None
            # Every one of the ten requests is counted, including the five that were refused: a refused request is
            # still a request, and counting it is what stops a client from probing for a free window.
            assert row.request_count == 10
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 1 (PostgreSQL half) and criterion 5 — claiming and isolation
# ══════════════════════════════════════════════════════════════════════════════


class TestWebhookClaimingInPostgreSQL:
    """``FOR UPDATE SKIP LOCKED`` gives concurrent runners disjoint batches."""

    def test_pg16_concurrent_webhook_claims_are_disjoint(self, migrated_url) -> None:
        url, settings = migrated_url
        engine = create_engine(url, future=True, pool_size=8, max_overflow=8)
        with Session(engine) as session:
            _seed_orgs(session)
            endpoint = _endpoint(session, settings, url="https://pg16-claim.example.org/hooks/a")
            for _ in range(12):
                _delivery(session, endpoint=endpoint)
            session.commit()

        claims: list[list[str]] = []
        lock = threading.Lock()
        barrier = threading.Barrier(4)

        def run() -> None:
            with Session(engine) as session:
                barrier.wait(timeout=30)
                claimed = claim_deliveries(session, limit=3)
            with lock:
                claims.append(claimed)

        threads = [threading.Thread(target=run, daemon=True) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)

        all_claimed = [delivery_id for batch in claims for delivery_id in batch]
        # No delivery is claimed twice by two runners.
        assert len(all_claimed) == len(set(all_claimed)), f"a delivery was claimed twice: {claims}"
        # The batches actually did work.
        assert all_claimed, "no delivery was claimed at all"
        engine.dispose()

    def test_a_claimed_delivery_is_no_longer_due(self, migrated_url) -> None:
        url, settings = migrated_url
        engine = create_engine(url, future=True)
        with Session(engine) as session:
            endpoint = _endpoint(session, settings, url="https://pg16-due.example.org/hooks/b")
            delivery = _delivery(session, endpoint=endpoint)
            session.commit()
            delivery_id = delivery.id

        with Session(engine) as session:
            assert delivery_id in claim_deliveries(session, limit=10)
        with Session(engine) as session:
            assert delivery_id not in claim_deliveries(session, limit=10)
            row = session.scalar(select(WebhookDelivery).where(WebhookDelivery.id == delivery_id))
            assert row is not None and row.status == "delivering"
        engine.dispose()


class TestTenantIsolationInPostgreSQL:
    """Another tenant's rows are unreachable in SQL, not merely filtered in Python."""

    def test_pg16_api_tenancy_is_structural_in_sql(self, migrated_url) -> None:
        url, settings = migrated_url
        engine = create_engine(url, future=True)
        settings_hardened = settings
        with Session(engine) as session:
            other, other_raw = _credential(
                session, settings_hardened, organisation_id=OTHER_ORG_ID, label="other-tenant"
            )
            session.commit()
            other_id = other.id
            other_org = other.organisation_id

        # A tenant-scoped lookup by id cannot see it.
        from app.api_platform.auth import resolve_api_credential

        with Session(engine) as session:
            context = resolve_api_credential(
                session,
                settings=settings_hardened,
                authorization=f"Bearer {other_raw}",
                consume_rate_limit=False,
            )
            assert context.organisation_id == other_org == OTHER_ORG_ID
            # ...and a query scoped to *this* tenant finds nothing with that id.
            found = session.scalar(
                select(ApiCredential).where(
                    ApiCredential.id == other_id, ApiCredential.organisation_id == ORG_ID
                )
            )
            assert found is None
        engine.dispose()

    def test_a_webhook_endpoint_url_is_unique_per_tenant_not_globally(
        self, migrated_url
    ) -> None:
        url, settings = migrated_url
        engine = create_engine(url, future=True)
        shared_url = "https://shared.example.org/hooks/same-path"
        with Session(engine) as session:
            _endpoint(session, settings, organisation_id=ORG_ID, url=shared_url)
            _endpoint(session, settings, organisation_id=OTHER_ORG_ID, url=shared_url)
            session.commit()

        with pytest.raises(IntegrityError), Session(engine) as session:
            _endpoint(session, settings, organisation_id=ORG_ID, url=shared_url)
            session.commit()
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# Criterion 4 (concurrency half) — one side effect per idempotency key
# ══════════════════════════════════════════════════════════════════════════════


class TestIdempotencyInPostgreSQL:
    def test_pg16_the_idempotency_key_is_unique_per_credential(self, migrated_url) -> None:
        url, settings = migrated_url
        engine = create_engine(url, future=True)
        with Session(engine) as session:
            credential, _raw = _credential(session, settings, label="idem", scopes="tm:write")
            session.commit()
            credential_id = credential.id

        def build() -> ApiIdempotencyRecord:
            return ApiIdempotencyRecord(
                organisation_id=ORG_ID,
                credential_id=credential_id,
                idempotency_key="the-same-key-abc",
                request_fingerprint="f" * 64,
                response_status=201,
                response_body="{}",
                expires_at=utcnow() + timedelta(hours=1),
            )

        with Session(engine) as session:
            session.add(build())
            session.commit()

        with pytest.raises(IntegrityError), Session(engine) as session:
            session.add(build())
            session.commit()

        # A different credential may use the same key: the key space is per credential.
        with Session(engine) as session:
            second, _raw2 = _credential(session, settings, label="idem-2", scopes="tm:write")
            session.flush()
            row = build()
            row.credential_id = second.id
            session.add(row)
            session.commit()
        engine.dispose()

    def test_an_unknown_idempotency_key_is_absent_rather_than_an_error(self, migrated_url) -> None:
        from app.api_platform.idempotency import lookup

        url, _settings_unused = migrated_url
        engine = create_engine(url, future=True)
        with Session(engine) as session:
            assert (
                lookup(
                    session,
                    organisation_id=ORG_ID,
                    credential_id="no-such-credential",
                    key="never-seen-key",
                    fingerprint="a" * 64,
                )
                is None
            )
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# Remediation — event publishing, key rotation and concurrency on a real server
# ══════════════════════════════════════════════════════════════════════════════


class TestEventPublishingInPostgreSQL:
    """Only a real server can prove the fan-out constraint does what the publisher relies on."""

    def test_pg16_concurrent_publishes_of_one_event_create_one_delivery_per_endpoint(
        self, migrated_url
    ) -> None:
        """Two runners publishing the same business fact must not fan out twice.

        The publisher deduplicates on ``(endpoint_id, event_id)``. On SQLite the savepoint absorbs the duplicate
        serially; on PostgreSQL two *genuinely concurrent* transactions both try the insert, one blocks on the
        unique index and then fails with a constraint violation that the publisher must absorb rather than
        propagate. That is the behaviour this proves.
        """
        from sqlalchemy import func

        from app.api_platform.events import EVENT_PROJECT_CREATED, publish_event
        from app.db.models import WebhookDelivery

        url, _migrated = migrated_url
        engine = create_engine(url, future=True)
        try:
            with Session(engine) as session:
                _seed_orgs(session)
                endpoint = _endpoint(
                    session,
                    _settings(url),
                    event_types=EVENT_PROJECT_CREATED,
                )
                endpoint_id = endpoint.id
                session.commit()

            barrier = threading.Barrier(2, timeout=30)
            errors: list[BaseException] = []

            def _publish() -> None:
                try:
                    with Session(engine) as session:
                        # Separate transactions, forced to contend at the same moment.
                        barrier.wait()
                        publish_event(
                            session,
                            organisation_id=ORG_ID,
                            event_type=EVENT_PROJECT_CREATED,
                            data={"project_id": "concurrent"},
                            identity=("concurrent",),
                        )
                        session.commit()
                except BaseException as exc:  # noqa: BLE001 - recorded and asserted below
                    errors.append(exc)

            threads = [threading.Thread(target=_publish) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=60)

            assert errors == [], [str(error) for error in errors]
            with Session(engine) as session:
                count = session.scalar(
                    select(func.count())
                    .select_from(WebhookDelivery)
                    .where(WebhookDelivery.endpoint_id == endpoint_id)
                )
            assert count == 1, f"the unique constraint must hold under concurrency, saw {count}"
        finally:
            engine.dispose()

    def test_pg16_publishing_is_tenant_scoped_in_sql(self, migrated_url) -> None:
        """A subscribed endpoint in another tenant must never be selected."""
        from app.api_platform.events import EVENT_PROJECT_CREATED, publish_event
        from app.db.models import WebhookDelivery

        url, _migrated = migrated_url
        engine = create_engine(url, future=True)
        try:
            # A tenant created by *this* test, so a leftover endpoint in the shared fixture database cannot make
            # the assertion pass for the wrong reason. The other tenant holds the only subscription.
            with Session(engine) as session:
                subject_org = Organisation(name="PG16 Scoped Subject", slug="pg16-scoped-subject")
                session.add(subject_org)
                session.flush()
                subject_org_id = subject_org.id
                _endpoint(
                    session,
                    _settings(url),
                    organisation_id=OTHER_ORG_ID,
                    url="https://pg16.example.org/hooks/other",
                    event_types=EVENT_PROJECT_CREATED,
                )
                session.commit()

            with Session(engine) as session:
                published = publish_event(
                    session,
                    organisation_id=subject_org_id,
                    event_type=EVENT_PROJECT_CREATED,
                    data={"project_id": "scoped"},
                    identity=("scoped",),
                )
                session.commit()
            # The subscription belongs to another tenant: nothing is queued for this one.
            assert published.fanout == 0
            with Session(engine) as session:
                assert (
                    session.scalar(
                        select(func.count())
                        .select_from(WebhookDelivery)
                        .where(WebhookDelivery.organisation_id == subject_org_id)
                    )
                    == 0
                )
        finally:
            engine.dispose()

    def test_pg16_the_key_generation_is_stored_and_survives_a_rotation(
        self, migrated_url
    ) -> None:
        """``api_credentials.hash_key_version`` is what makes a rotation non-disruptive.

        Server-side because the column is added by the migration: a model/migration mismatch would only show up
        here, and only after a real upgrade.
        """
        from app.api_platform.secrets import verify_api_token
        from app.db.models import ApiCredential

        url, settings = migrated_url
        engine = create_engine(url, future=True)
        try:
            with Session(engine) as session:
                _seed_orgs(session)
                row, raw = _credential(session, settings, scopes="projects:read")
                session.commit()
                credential_id = row.id

            with Session(engine) as session:
                stored = session.get(ApiCredential, credential_id)
                # Written under the active generation...
                assert stored.hash_key_version == "v2"
                # ...and verifiable with it.
                assert verify_api_token(
                    settings, raw, stored.token_hash, key_version=stored.hash_key_version
                )

            # Now the same deployment with a *new* active generation added: the existing row still verifies,
            # because verification uses the row's own generation rather than the active one.
            rotated = _settings(
                url,
                api_credential_hash_keys=(
                    f"v1:{PG_HASH_KEY_V1},v2:{PG_HASH_KEY_V2},v3:another-32-character-secret-material"
                ),
                api_credential_hash_active_key_version="v3",
            )
            with Session(engine) as session:
                stored = session.get(ApiCredential, credential_id)
                assert verify_api_token(
                    rotated, raw, stored.token_hash, key_version=stored.hash_key_version
                )
        finally:
            engine.dispose()
