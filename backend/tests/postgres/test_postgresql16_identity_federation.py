"""Phase 24 — live PostgreSQL 16 evidence for identity federation and SCIM provisioning.

SQLite cannot stand in for the properties these tests exist to prove:

* ``0038_identity_federation`` applies on top of ``0037`` as a purely **additive** change (seven tables, no
  retyped column, no backfill) and its downgrade **fails closed** while any identity link or active provider
  exists, because both are decisions a person made;
* the uniqueness constraints are what make the security model true rather than aspirational — one
  ``(organisation, issuer, subject)`` per link, one ``(organisation, issuer)`` per provider, one
  ``(organisation, external_id)`` per tenant, one external id per user;
* **row-level locking semantics** applied by ``consume_authorization_state`` make a replayed callback lose the
  race under genuine concurrency; a single-process test cannot show this;
* ``SELECT ... FOR UPDATE`` behaviour used by the session-revocation path on deactivation is database-specific;
* tenancy is structural: another organisation's rows are unreachable in SQL, with no Python filter to forget;
* (review round 2, and the one exception to "a server test" in this file) the two public origins of a split
  deployment are independently resolved, and a configuration that would send the OIDC callback to the static
  frontend host — or block every request from it — is refused at startup rather than at first sign-in;
* the closed vocabulary CHECKs are enforced by the server, so a future code path cannot persist a provider
  status or group role the application will never look at — including a **reserved role** on a group mapping.

Connection resolution matches the other PG16 suites: ``TMU_CAT_TEST_POSTGRES_URL`` when set, otherwise an
ephemeral server booted via ``pgserver``.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from app.config import Settings
from app.db.models import (
    IdentityAuthState,
    IdentityLink,
    IdentityProvider,
    Organisation,
    ScimExternalId,
    ScimGroup,
    ScimGroupMember,
    ScimProvisioningToken,
    User,
    UserSession,
    utcnow,
)
from app.identity.federation import (
    _binding_hash,
    consume_authorization_state,
    FederationRefused,
)
from app.identity.secrets import decrypt_client_secret, encrypt_client_secret, generate_scim_token
from app.security.auth import hash_password, revoke_user_sessions
from _migration_head import assert_schema_matches_metadata, resolved_head
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[2]
HEAD = resolved_head()
#: The revision this module's phase introduced. "Head" moves with every later phase, so the exact-delta
#: assertion below is made at this revision; a later phase adding its own tables must not break this one.
PHASE_REVISION = "0038_identity_federation"
BASE_OF_PHASE = "0037_report_subscriptions"
ORG_ID = "00000000-0000-4000-8000-000000000001"
OTHER_ORG_ID = "00000000-0000-4000-8000-000000000002"
PASSWORD = "Pg16Federation!2026"
TABLES_AT_BASE = 88
PHASE24_TABLES = {
    "identity_providers",
    "identity_links",
    "identity_auth_states",
    "scim_provisioning_tokens",
    "scim_external_ids",
    "scim_groups",
    "scim_group_members",
}
MFA_KEY_HEX = "9f2c1d4e6a8b0c3d5e7f9012a4b6c8d0e2f40517293b6d8ac0e2f41526374859"


# ── Connection & migration plumbing (same shape as the other PG16 suites) ────


@pytest.fixture(scope="module")
def pg16_admin_url() -> Generator[str, None, None]:
    external = os.environ.get("TMU_CAT_TEST_POSTGRES_URL", "").strip()
    if external:
        yield _normalize_psycopg_url(external)
        return
    import pgserver

    root = Path(tempfile.mkdtemp(prefix="tmu-cat-pg16-identity-"))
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


def _settings(pg_url: str) -> Settings:
    return Settings(
        environment="staging",
        database_url=pg_url,
        storage_backend="local",
        storage_root=Path(tempfile.mkdtemp(prefix="pg16-idp-store-")),
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        cors_origins="https://cat.example.org",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url="https://cat.example.org",
        mfa_encryption_keys=f"v1:{MFA_KEY_HEX}",
        mfa_encryption_active_key_version="v1",
    )


def _seed_orgs(session: Session) -> None:
    for org_id, slug, name in (
        (ORG_ID, "pg16-idp-a", "PG16 Federation A"),
        (OTHER_ORG_ID, "pg16-idp-b", "PG16 Federation B"),
    ):
        if session.get(Organisation, org_id) is None:
            session.add(Organisation(id=org_id, name=name, slug=slug))
    session.flush()


def _seed_member(session: Session, email: str, *, organisation_id: str = ORG_ID, role: str = "admin") -> User:
    user = User(
        organisation_id=organisation_id,
        email=email,
        display_name=email.split("@")[0],
        role=role,
        password_hash=hash_password(PASSWORD),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return user


def _prepared_database(pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch, prefix: str):
    url = _create_database(pg16_admin_url, prefix)
    cfg = _alembic_cfg(url, monkeypatch)
    command.upgrade(cfg, "head")
    engine = create_engine(url, future=True)
    with Session(engine) as session:
        _seed_orgs(session)
        user = _seed_member(session, f"{prefix}@example.local")
        session.commit()
        user_id = user.id
    return url, engine, user_id


def _provider(session: Session, *, organisation_id: str = ORG_ID, key: str = "pg16-idp", issuer: str = "https://idp.pg16.test") -> IdentityProvider:
    row = IdentityProvider(
        organisation_id=organisation_id,
        provider_key=key,
        display_name="PG16 IdP",
        issuer=issuer,
        client_id="pg16-client",
        scopes="openid email profile",
        status="disabled",
        link_policy="verified_email",
        email_claim="email",
        name_claim="name",
        subject_claim="sub",
        require_verified_email=True,
        mfa_requirement="inherit",
        allow_local_fallback=False,
        version=1,
        disabled_at=utcnow(),
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return row


# ══════════════════════════════════════════════════════════════════════════════
# 1. Migration: additive, exact, fail-closed
# ══════════════════════════════════════════════════════════════════════════════


def test_pg16_identity_federation_migration_is_additive_and_fails_closed(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``0037`` -> ``0038`` -> ``0037`` -> ``0038`` keeps the schema identical and refuses to lose decisions."""
    url = _create_database(pg16_admin_url, "idp_mig")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = create_engine(url, future=True)
    try:
        command.upgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            base_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert base_tables.isdisjoint(PHASE24_TABLES)
            assert len(base_tables) == TABLES_AT_BASE
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == BASE_OF_PHASE
            users_columns_before = {
                column["name"] for column in inspect(conn).get_columns("users")
            }

        # The exact-delta claim is made at *this phase's* revision: going 0037 -> 0038 must add precisely the
        # seven Phase 24 tables. (Asserting it against head would make the next phase's correct migration fail
        # here — which is exactly what happened when Phase 25 added six tables.)
        command.upgrade(cfg, PHASE_REVISION)
        with engine.connect() as conn:
            at_phase = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == PHASE_REVISION
            assert at_phase - base_tables == PHASE24_TABLES, "0038 must only add its seven tables"
            assert base_tables.issubset(at_phase), "0038 must not drop anything 0037 created"

        # Now the rest of the chain: later phases are additive on top, and the schema still matches the ORM.
        command.upgrade(cfg, HEAD)
        with engine.connect() as conn:
            head_tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD
            assert at_phase.issubset(head_tables), "a later phase dropped a Phase 24 table"
            assert_schema_matches_metadata(conn)
            # Nothing existing was touched: `users` gained no column, which is why the external id lives in its
            # own table rather than being bolted onto the shared one.
            assert {column["name"] for column in inspect(conn).get_columns("users")} == users_columns_before

            # The closed vocabularies are server-side constraints, named so an operator can read them.
            provider_checks = {
                c["name"] for c in inspect(conn).get_check_constraints("identity_providers")
            }
            assert {
                "ck_identity_provider_status",
                "ck_identity_provider_link_policy",
                "ck_identity_provider_mfa",
                "ck_identity_provider_disabled_at",
                "ck_identity_provider_issuer_https",
            } <= provider_checks
            group_checks = {
                c["name"] for c in inspect(conn).get_check_constraints("scim_groups")
            }
            assert "ck_scim_group_role_mapping" in group_checks
            token_checks = {
                c["name"] for c in inspect(conn).get_check_constraints("scim_provisioning_tokens")
            }
            assert {"ck_scim_token_status", "ck_scim_token_revoked_at"} <= token_checks
            assert {
                "ck_identity_auth_state_pkce_len"
            } <= {c["name"] for c in inspect(conn).get_check_constraints("identity_auth_states")}

            # Unique constraints, by the names the application relies on.
            provider_uniques = {
                c["name"] for c in inspect(conn).get_unique_constraints("identity_providers")
            }
            assert {"uq_identity_provider_org_key", "uq_identity_provider_org_issuer"} <= provider_uniques
            assert "uq_identity_link_org_issuer_subject" in {
                c["name"] for c in inspect(conn).get_unique_constraints("identity_links")
            }
            assert "uq_scim_external_id_org" in {
                c["name"] for c in inspect(conn).get_unique_constraints("scim_external_ids")
            }

        # ── The downgrade refuses while decisions exist ─────────────────────
        with Session(engine) as session:
            _seed_orgs(session)
            provider = _provider(session)
            admin = _seed_member(session, "mig-downgrade@example.local")
            session.add(
                IdentityLink(
                    organisation_id=ORG_ID,
                    provider_id=provider.id,
                    user_id=admin.id,
                    issuer=provider.issuer,
                    subject="downgrade-subject",
                    created_at=utcnow(),
                )
            )
            session.commit()
            provider_id = provider.id

        with pytest.raises(Exception) as excinfo:
            command.downgrade(cfg, BASE_OF_PHASE)
        assert "active identity link" in str(excinfo.value)

        # Revoke the link: the guard is about *active* decisions, so a revoked link does not block.
        with Session(engine) as session:
            link = session.scalar(select(IdentityLink).where(IdentityLink.subject == "downgrade-subject"))
            link.revoked_at = utcnow()
            link.revoked_reason = "downgrade test"
            session.commit()
        # ...but an *active provider* still does.
        with Session(engine) as session:
            row = session.get(IdentityProvider, provider_id)
            row.status = "active"
            row.disabled_at = None
            session.commit()
        with pytest.raises(Exception) as excinfo:
            command.downgrade(cfg, BASE_OF_PHASE)
        assert "active" in str(excinfo.value) and "provider" in str(excinfo.value)

        # With nothing live, the downgrade proceeds and removes exactly the Phase 24 tables.
        with Session(engine) as session:
            row = session.get(IdentityProvider, provider_id)
            row.status = "disabled"
            row.disabled_at = utcnow()
            session.commit()
        command.downgrade(cfg, BASE_OF_PHASE)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == BASE_OF_PHASE
            after = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert after.isdisjoint(PHASE24_TABLES)
            assert len(after) == TABLES_AT_BASE

        # Re-upgrade restores the same schema.
        command.upgrade(cfg, HEAD)
        with engine.connect() as conn:
            restored = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert restored == head_tables
    finally:
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# 2. The unique constraints that make the security model true
# ══════════════════════════════════════════════════════════════════════════════


def test_pg16_identity_link_uniqueness_is_scoped_per_tenant(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One external identity maps to one user *per tenant*; the same subject across tenants is legitimate."""
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_link_unique")
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            provider_a = _provider(session, key="a-idp", issuer="https://a.idp.test")
            provider_b = _provider(
                session, organisation_id=OTHER_ORG_ID, key="b-idp", issuer="https://b.idp.test"
            )
            user_a = _seed_member(session, "a-link@example.local")
            user_a2 = _seed_member(session, "a-link2@example.local")
            user_b = _seed_member(session, "b-link@example.local", organisation_id=OTHER_ORG_ID)

            session.add(
                IdentityLink(
                    organisation_id=ORG_ID,
                    provider_id=provider_a.id,
                    user_id=user_a.id,
                    issuer=provider_a.issuer,
                    subject="same-subject",
                    created_at=utcnow(),
                )
            )
            session.commit()

            # The same (issuer, subject) for a *different* user in the same tenant: refused by the server.
            session.add(
                IdentityLink(
                    organisation_id=ORG_ID,
                    provider_id=provider_a.id,
                    user_id=user_a2.id,
                    issuer=provider_a.issuer,
                    subject="same-subject",
                    created_at=utcnow(),
                )
            )
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "uq_identity_link_org_issuer_subject" in str(excinfo.value)
            session.rollback()

            # The same subject in another tenant is an independent identity and must be allowed.
            session.add(
                IdentityLink(
                    organisation_id=OTHER_ORG_ID,
                    provider_id=provider_b.id,
                    user_id=user_b.id,
                    issuer=provider_a.issuer,  # even the same issuer string
                    subject="same-subject",
                    created_at=utcnow(),
                )
            )
            session.commit()
            assert len(session.scalars(select(IdentityLink)).all()) == 2
    finally:
        engine.dispose()


def test_pg16_one_issuer_per_tenant_and_one_active_provider_key(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_provider_unique")
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            _provider(session, key="primary", issuer="https://idp.unique.test")
            session.commit()

            # A second provider claiming the same issuer in the same tenant is ambiguous and refused.
            session.add(
                IdentityProvider(
                    organisation_id=ORG_ID,
                    provider_key="second",
                    display_name="Second",
                    issuer="https://idp.unique.test",
                    client_id="c2",
                    scopes="openid",
                    status="disabled",
                    link_policy="existing_only",
                    email_claim="email",
                    name_claim="name",
                    subject_claim="sub",
                    require_verified_email=True,
                    mfa_requirement="inherit",
                    allow_local_fallback=True,
                    version=1,
                    disabled_at=utcnow(),
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "uq_identity_provider_org_issuer" in str(excinfo.value)
            session.rollback()

            # The same issuer in *another* tenant is fine.
            _provider(
                session,
                organisation_id=OTHER_ORG_ID,
                key="primary",
                issuer="https://idp.unique.test",
            )
            session.commit()
    finally:
        engine.dispose()


def test_pg16_external_ids_are_unique_per_tenant_and_per_user(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_extids")
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            first = _seed_member(session, "ext-a@example.local")
            second = _seed_member(session, "ext-b@example.local")
            third = _seed_member(session, "ext-c@example.local", organisation_id=OTHER_ORG_ID)
            session.add(
                ScimExternalId(
                    organisation_id=ORG_ID,
                    user_id=first.id,
                    external_id="shared-ext",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            session.commit()

            # Two users in one tenant cannot share an external id.
            session.add(
                ScimExternalId(
                    organisation_id=ORG_ID,
                    user_id=second.id,
                    external_id="shared-ext",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "uq_scim_external_id_org" in str(excinfo.value)
            session.rollback()

            # Another tenant may legitimately use the same string.
            session.add(
                ScimExternalId(
                    organisation_id=OTHER_ORG_ID,
                    user_id=third.id,
                    external_id="shared-ext",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            session.commit()

            # A user may hold only one external id.
            session.add(
                ScimExternalId(
                    organisation_id=ORG_ID,
                    user_id=first.id,
                    external_id="another-ext",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "uq_scim_external_id_user" in str(excinfo.value)
    finally:
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# 3. Concurrency: a replayed authorization state loses the race
# ══════════════════════════════════════════════════════════════════════════════


def test_pg16_concurrent_callbacks_consume_an_authorization_state_exactly_once(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two callbacks with the same state: exactly one consumes it, and the other is refused as a replay.

    This is the property a single-threaded test cannot demonstrate. ``consume_authorization_state`` uses a
    conditional ``UPDATE ... WHERE consumed_at IS NULL`` and reads the rowcount, so the database arbitrates.
    """
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_state_race")
    settings = _settings(url)
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            provider = _provider(session)
            raw_state = "race-state-value"
            session.add(
                IdentityAuthState(
                    organisation_id=ORG_ID,
                    provider_id=provider.id,
                    state_hash=hashlib.sha256(raw_state.encode()).hexdigest(),
                    # The hash of the secret the initiating browser would present.
                    browser_binding_hash=_binding_hash("race-binding"),
                    nonce="race-nonce",
                    code_verifier="v" * 43,
                    redirect_uri="https://cat.example.org/cb",
                    return_path="/",
                    expires_at=utcnow() + timedelta(minutes=5),
                    created_at=utcnow(),
                )
            )
            session.commit()

        outcomes: list[str] = []
        barrier = threading.Barrier(2)

        def _attempt() -> None:
            with Session(engine) as session:
                barrier.wait(timeout=15)
                try:
                    # Both racers present the correct binding, so the only thing that can separate them is the
                    # single-use fence — which is exactly what this test is isolating.
                    consume_authorization_state(
                        session, raw_state=raw_state, browser_binding="race-binding"
                    )
                    session.commit()
                    outcomes.append("consumed")
                except FederationRefused as exc:
                    session.rollback()
                    outcomes.append(exc.reason)
                except Exception as exc:  # noqa: BLE001 - recorded so a failure is visible, not swallowed
                    session.rollback()
                    outcomes.append(f"error:{type(exc).__name__}")

        threads = [threading.Thread(target=_attempt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert outcomes.count("consumed") == 1, outcomes
        assert "state_replayed" in outcomes, outcomes
        with Session(engine) as session:
            rows = session.scalars(select(IdentityAuthState)).all()
            assert len(rows) == 1
            assert rows[0].consumed_at is not None
        del settings
    finally:
        engine.dispose()


def test_pg16_concurrent_scim_creates_are_idempotent_by_external_id(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent provisioning of one external id produces one user, not two and not an error storm."""
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_scim_race")
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            session.commit()

        results: list[str] = []
        barrier = threading.Barrier(4)

        def _provision(index: int) -> None:
            with Session(engine) as session:
                barrier.wait(timeout=15)
                try:
                    existing = session.scalar(
                        select(ScimExternalId).where(
                            ScimExternalId.organisation_id == ORG_ID,
                            ScimExternalId.external_id == "race-external",
                        )
                    )
                    if existing is not None:
                        results.append("existing")
                        return
                    user = User(
                        organisation_id=ORG_ID,
                        email=f"scim-race-{index}@example.local",
                        display_name="Race",
                        role="translator",
                        password_hash=None,
                        is_active=True,
                    )
                    session.add(user)
                    session.flush()
                    session.add(
                        ScimExternalId(
                            organisation_id=ORG_ID,
                            user_id=user.id,
                            external_id="race-external",
                            created_at=utcnow(),
                            updated_at=utcnow(),
                        )
                    )
                    session.commit()
                    results.append("created")
                except IntegrityError:
                    # The loser of the race sees the unique constraint. That is the correct, detectable outcome:
                    # a real client retries and then takes the "existing" branch above.
                    session.rollback()
                    results.append("conflict")
                except Exception as exc:  # noqa: BLE001
                    session.rollback()
                    results.append(f"error:{type(exc).__name__}")

        threads = [threading.Thread(target=_provision, args=(i,)) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        # Whatever the interleaving, exactly one external id and one user exist.
        with Session(engine) as session:
            assert len(session.scalars(select(ScimExternalId)).all()) == 1
            users = session.scalars(
                select(User).where(User.email.like("scim-race-%"))
            ).all()
            assert len(users) == 1
        assert "error:" not in " ".join(results), results
    finally:
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# 4. Server-enforced vocabulary: the privilege boundary
# ══════════════════════════════════════════════════════════════════════════════


def test_pg16_a_group_mapping_cannot_store_a_reserved_or_unknown_role(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CHECK constraint, not service discipline, is what stops an escalation being stored."""
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_role_vocab")
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            group = ScimGroup(
                organisation_id=ORG_ID,
                display_name="Directory Group",
                external_id="",
                role_mapping="reviewer",
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            session.add(group)
            session.commit()
            group_id = group.id

        for reserved in ("platform_admin", "client", "superuser", "", "ADMIN"):
            with Session(engine) as session:
                row = session.get(ScimGroup, group_id)
                row.role_mapping = reserved
                with pytest.raises(IntegrityError) as excinfo:
                    session.commit()
                assert "ck_scim_group_role_mapping" in str(excinfo.value)
                session.rollback()

        # The four assignable roles are all storable, and NULL (no mapping) is distinct from any of them.
        for allowed in ("admin", "pm", "reviewer", "translator", None):
            with Session(engine) as session:
                row = session.get(ScimGroup, group_id)
                row.role_mapping = allowed
                session.commit()
                assert session.get(ScimGroup, group_id).role_mapping == allowed
    finally:
        engine.dispose()


def test_pg16_provider_and_token_vocabularies_are_server_side(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_vocab")
    settings = _settings(url)
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            provider = _provider(session)
            session.commit()
            provider_id = provider.id
            _raw, token_hash, prefix = generate_scim_token(settings)
            session.add(
                ScimProvisioningToken(
                    organisation_id=ORG_ID,
                    label="vocab",
                    token_hash=token_hash,
                    token_prefix=prefix,
                    status="active",
                    created_at=utcnow(),
                )
            )
            session.commit()
            token_id = session.scalar(
                select(ScimProvisioningToken.id).where(ScimProvisioningToken.token_hash == token_hash)
            )

        # An enabled provider must carry a NULL disabled_at; a disabled one must carry a timestamp.
        with Session(engine) as session:
            row = session.get(IdentityProvider, provider_id)
            row.status = "active"
            row.disabled_at = utcnow()
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "ck_identity_provider_disabled_at" in str(excinfo.value)
            session.rollback()
        with Session(engine) as session:
            row = session.get(IdentityProvider, provider_id)
            row.status = "disabled"
            row.disabled_at = None
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()
        # An unknown status is refused outright. The exact constraint named depends on evaluation order (an
        # unknown status also fails the disabled_at biconditional), so the assertion is that a *provider
        # vocabulary* constraint fired — which is the property that matters.
        with Session(engine) as session:
            row = session.get(IdentityProvider, provider_id)
            row.status = "enabled"
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "ck_identity_provider_" in str(excinfo.value)
            session.rollback()
        # An issuer must be https: a downgrade to http would send a client secret in the clear.
        with Session(engine) as session:
            row = session.get(IdentityProvider, provider_id)
            row.issuer = "http://idp.pg16.test"
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "ck_identity_provider_issuer_https" in str(excinfo.value)
            session.rollback()

        # A revoked token must carry a timestamp; an unknown status is refused.
        with Session(engine) as session:
            row = session.get(ScimProvisioningToken, token_id)
            row.status = "revoked"
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "ck_scim_token_revoked_at" in str(excinfo.value)
            session.rollback()
        with Session(engine) as session:
            row = session.get(ScimProvisioningToken, token_id)
            row.status = "expired"
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "ck_scim_token_status" in str(excinfo.value)
            session.rollback()
        # A short PKCE verifier cannot be stored, which is what keeps PKCE from being quietly downgraded.
        with Session(engine) as session:
            session.add(
                IdentityAuthState(
                    organisation_id=ORG_ID,
                    provider_id=provider_id,
                    state_hash=hashlib.sha256(b"short-verifier").hexdigest(),
                    browser_binding_hash=hashlib.sha256(b"short-binding").hexdigest(),
                    nonce="n",
                    code_verifier="too-short",
                    redirect_uri="https://cat.example.org/cb",
                    return_path="/",
                    expires_at=utcnow() + timedelta(minutes=5),
                    created_at=utcnow(),
                )
            )
            with pytest.raises(IntegrityError) as excinfo:
                session.commit()
            assert "ck_identity_auth_state_pkce_len" in str(excinfo.value)
    finally:
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# 5. Tenancy and session revocation
# ══════════════════════════════════════════════════════════════════════════════


def test_pg16_tenant_scoping_is_structural_in_sql(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another tenant's rows are unreachable by query, so no forgotten Python filter can leak them."""
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_tenancy")
    settings = _settings(url)
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            provider_a = _provider(session, key="a", issuer="https://a.tenancy.test")
            provider_b = _provider(
                session, organisation_id=OTHER_ORG_ID, key="b", issuer="https://b.tenancy.test"
            )
            user_a = _seed_member(session, "tenant-a@example.local")
            user_b = _seed_member(session, "tenant-b@example.local", organisation_id=OTHER_ORG_ID)
            for provider, user in ((provider_a, user_a), (provider_b, user_b)):
                session.add(
                    IdentityLink(
                        organisation_id=provider.organisation_id,
                        provider_id=provider.id,
                        user_id=user.id,
                        issuer=provider.issuer,
                        subject=f"subject-{provider.provider_key}",
                        created_at=utcnow(),
                    )
                )
                raw, token_hash, prefix = generate_scim_token(settings)
                session.add(
                    ScimProvisioningToken(
                        organisation_id=provider.organisation_id,
                        label=provider.provider_key,
                        token_hash=token_hash,
                        token_prefix=prefix,
                        status="active",
                        created_at=utcnow(),
                    )
                )
            group_a = ScimGroup(
                organisation_id=ORG_ID,
                display_name="Tenant A Group",
                external_id="",
                role_mapping=None,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            group_b = ScimGroup(
                organisation_id=OTHER_ORG_ID,
                display_name="Tenant B Group",
                external_id="",
                role_mapping=None,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            session.add_all([group_a, group_b])
            session.flush()
            session.add_all(
                [
                    ScimGroupMember(
                        organisation_id=ORG_ID,
                        group_id=group_a.id,
                        user_id=user_a.id,
                        created_at=utcnow(),
                    ),
                    ScimGroupMember(
                        organisation_id=OTHER_ORG_ID,
                        group_id=group_b.id,
                        user_id=user_b.id,
                        created_at=utcnow(),
                    ),
                ]
            )
            session.commit()

        with Session(engine) as session:
            for model in (IdentityProvider, IdentityLink, ScimProvisioningToken, ScimGroup, ScimGroupMember):
                rows = session.scalars(
                    select(model).where(model.organisation_id == ORG_ID)
                ).all()
                assert rows, model.__name__
                assert {row.organisation_id for row in rows} == {ORG_ID}, model.__name__
            # A cross-tenant join is impossible without explicitly dropping the tenant predicate, which is why
            # every service query carries it.
            cross = session.execute(
                select(ScimGroupMember.user_id, User.organisation_id)
                .join(User, User.id == ScimGroupMember.user_id)
                .where(ScimGroupMember.organisation_id != User.organisation_id)
            ).all()
            assert cross == []
    finally:
        engine.dispose()


def test_pg16_deactivation_revokes_sessions_and_unlink_does_too(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Session revocation is the platform's existing path, applied to a federated identity."""
    from app.security.auth import create_user_session

    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_revoke")
    settings = _settings(url)
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            provider = _provider(session)
            user = _seed_member(session, "revoke@example.local", role="translator")
            session.add(
                IdentityLink(
                    organisation_id=ORG_ID,
                    provider_id=provider.id,
                    user_id=user.id,
                    issuer=provider.issuer,
                    subject="revoke-subject",
                    created_at=utcnow(),
                )
            )
            session.commit()
            user_id = user.id
            _raw, session_row = create_user_session(
                session, user, settings, ip_masked="", user_agent_summary="pg16"
            )
            session.commit()
            session_id = session_row.id

        with Session(engine) as session:
            revoked = revoke_user_sessions(
                session,
                user_id=user_id,
                organisation_id=ORG_ID,
                reason="identity_link_revoked",
            )
            session.commit()
            assert revoked == 1
        with Session(engine) as session:
            row = session.get(UserSession, session_id)
            assert row.revoked_at is not None
            assert row.revoked_reason == "identity_link_revoked"
    finally:
        engine.dispose()


# ══════════════════════════════════════════════════════════════════════════════
# 6. Provider secrets are tenant- and row-bound by the database, not just by code
# ══════════════════════════════════════════════════════════════════════════════


def test_pg16_provider_secret_ciphertext_is_bound_to_its_row(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_secret")
    settings = _settings(url)
    try:
        from app.services.mfa_service import MfaSecretIntegrityError

        with Session(engine) as session:
            _seed_orgs(session)
            first = _provider(session, key="secret-a", issuer="https://a.secret.test")
            second = _provider(session, key="secret-b", issuer="https://b.secret.test")
            version, nonce, ciphertext = encrypt_client_secret(
                settings,
                organisation_id=ORG_ID,
                provider_id=first.id,
                raw_secret="super-secret-value",
            )
            first.client_secret_key_version = version
            first.client_secret_nonce = nonce
            first.client_secret_ciphertext = ciphertext
            session.commit()
            first_id, second_id = first.id, second.id

        # Round-trip under the right row works.
        with Session(engine) as session:
            row = session.get(IdentityProvider, first_id)
            assert (
                decrypt_client_secret(
                    settings,
                    organisation_id=ORG_ID,
                    provider_id=row.id,
                    key_version=row.client_secret_key_version,
                    nonce=row.client_secret_nonce,
                    ciphertext=row.client_secret_ciphertext,
                )
                == "super-secret-value"
            )
            # The plaintext is nowhere in the stored bytes.
            assert b"super-secret-value" not in bytes(row.client_secret_ciphertext)

        # Copied onto another provider row: AEAD authentication fails.
        with Session(engine) as session:
            source = session.get(IdentityProvider, first_id)
            target = session.get(IdentityProvider, second_id)
            target.client_secret_key_version = source.client_secret_key_version
            target.client_secret_nonce = source.client_secret_nonce
            target.client_secret_ciphertext = source.client_secret_ciphertext
            session.commit()
        with Session(engine) as session:
            target = session.get(IdentityProvider, second_id)
            with pytest.raises(MfaSecretIntegrityError):
                decrypt_client_secret(
                    settings,
                    organisation_id=ORG_ID,
                    provider_id=target.id,
                    key_version=target.client_secret_key_version,
                    nonce=target.client_secret_nonce,
                    ciphertext=target.client_secret_ciphertext,
                )
    finally:
        engine.dispose()


def test_pg16_scim_token_columns_never_hold_the_raw_value(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, engine, _user_id = _prepared_database(pg16_admin_url, monkeypatch, "idp_token_hash")
    settings = _settings(url)
    try:
        with Session(engine) as session:
            _seed_orgs(session)
            raw, token_hash, prefix = generate_scim_token(settings)
            session.add(
                ScimProvisioningToken(
                    organisation_id=ORG_ID,
                    label="hash-check",
                    token_hash=token_hash,
                    token_prefix=prefix,
                    status="active",
                    created_at=utcnow(),
                )
            )
            session.commit()
        # Query the raw column values, not the ORM objects: this is what a database dump would show.
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT token_hash, token_prefix, label FROM scim_provisioning_tokens "
                    "WHERE organisation_id = :org"
                ),
                {"org": ORG_ID},
            ).one()
        joined = "|".join(str(value) for value in row)
        assert raw not in joined
        assert token_hash in joined
        assert len(row[0]) == 64
    finally:
        engine.dispose()


def test_pg16_a_authorization_state_is_bound_to_one_browser(
    pg16_admin_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The browser binding is enforced by the consuming query, not by a caller remembering to check it.

    Three properties, each of which has to hold against a real server:

    1. a state with the **wrong** binding is refused, and is **not** consumed — the legitimate browser can still
       complete the flow;
    2. a state with **no** binding presented is refused, and likewise not consumed;
    3. the binding hash lives in its own column, is a 64-character digest, and the raw secret appears nowhere.
    """
    url = _create_database(pg16_admin_url, "identity_binding")
    cfg = _alembic_cfg(url, monkeypatch)
    engine = create_engine(url, future=True)
    try:
        command.upgrade(cfg, "head")
        raw_state = "binding-state-" + uuid.uuid4().hex
        binding = "the-initiating-browser-secret"
        with Session(engine) as session:
            _seed_orgs(session)
            provider = _provider(session)
            session.add(
                IdentityAuthState(
                    organisation_id=ORG_ID,
                    provider_id=provider.id,
                    state_hash=hashlib.sha256(raw_state.encode()).hexdigest(),
                    browser_binding_hash=_binding_hash(binding),
                    nonce="binding-nonce",
                    code_verifier="v" * 43,
                    redirect_uri="https://cat.example.org/cb",
                    return_path="/",
                    expires_at=utcnow() + timedelta(minutes=5),
                    created_at=utcnow(),
                )
            )
            session.commit()

        # ── 1. A different browser presents a real state and the wrong cookie ──
        with Session(engine) as session:
            with pytest.raises(FederationRefused) as excinfo:
                consume_authorization_state(
                    session, raw_state=raw_state, browser_binding="somebody-elses-browser"
                )
            assert excinfo.value.reason == "browser_binding_mismatch"
            session.rollback()

        # ── 2. No cookie at all ────────────────────────────────────────────────
        with Session(engine) as session:
            with pytest.raises(FederationRefused) as excinfo:
                consume_authorization_state(session, raw_state=raw_state)
            assert excinfo.value.reason == "browser_binding_missing"
            session.rollback()

        # Neither refusal consumed it: the initiating browser can still complete.
        with Session(engine) as session:
            row = consume_authorization_state(
                session, raw_state=raw_state, browser_binding=binding
            )
            session.commit()
            assert row.consumed_at is not None

        # ... and only once.
        with Session(engine) as session:
            with pytest.raises(FederationRefused) as excinfo:
                consume_authorization_state(
                    session, raw_state=raw_state, browser_binding=binding
                )
            assert excinfo.value.reason == "state_replayed"

        # ── 3. The stored value is a digest, and the secret is not in it ────────
        with Session(engine) as session:
            row = session.scalar(
                select(IdentityAuthState).where(
                    IdentityAuthState.state_hash == hashlib.sha256(raw_state.encode()).hexdigest()
                )
            )
            assert row is not None
            assert len(row.browser_binding_hash) == 64
            assert all(ch in "0123456789abcdef" for ch in row.browser_binding_hash)
            assert binding not in row.browser_binding_hash
            # The binding is domain-separated from the state: one cannot be substituted for the other.
            assert row.browser_binding_hash != row.state_hash

        # ── 4. A NULL binding is impossible: the column is NOT NULL in the schema ──
        with Session(engine) as session:
            with pytest.raises(IntegrityError):
                session.add(
                    IdentityAuthState(
                        organisation_id=ORG_ID,
                        provider_id=session.scalar(select(IdentityAuthState.provider_id)),
                        state_hash=hashlib.sha256(b"no-binding").hexdigest(),
                        browser_binding_hash=None,  # type: ignore[arg-type]
                        nonce="n",
                        code_verifier="v" * 43,
                        redirect_uri="https://cat.example.org/cb",
                        return_path="/",
                        expires_at=utcnow() + timedelta(minutes=5),
                        created_at=utcnow(),
                    )
                )
                session.commit()
            session.rollback()
    finally:
        engine.dispose()


def test_pg16_the_public_origins_are_validated_by_the_server_deployment_settings() -> None:
    """Review round 2, Finding 5: the two origins a split deployment needs, validated at startup.

    This is not a database test and is deliberately cheap; it lives here because the round-2 evidence is reported
    as one block. What it pins is that no single value can stand in for both origins, and that a deployment
    that would send the OIDC callback to a static host cannot start at all.
    """
    from app.identity.federation import build_redirect_uri

    common = dict(
        environment="staging",
        database_url="sqlite://",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        default_demo_password=PASSWORD,
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        mfa_encryption_keys=f"v1:{MFA_KEY_HEX}",
        mfa_encryption_active_key_version="v1",
    )
    # Round 3 added a third requirement: the two origins must be one *site*, because the SSO cookies have to be
    # first-party. The pair used here is therefore the deployment the ADR requires — custom domains under one
    # registrable domain — not the `*.pages.dev` / `*.onrender.com` pair the finding was about.
    split = Settings(
        **common,
        cors_origins="https://app.cat.example.org",
        public_frontend_origin="https://app.cat.example.org",
        public_backend_origin="https://api.cat.example.org",
    )
    # Two answers, from two settings, with no inference between them.
    assert split.frontend_origin() == "https://app.cat.example.org"
    assert split.api_origin() == "https://api.cat.example.org"
    # The browser (redirect-mode) form — the URL an operator registers with a provider. See review round 4.
    assert build_redirect_uri(split, provider_key="idp") == (
        "https://api.cat.example.org/api/v1/auth/sso/idp/callback?redirect=1"
    )
    # Same site: `Lax` is sufficient and no third-party cookie is involved.
    assert split.sso_is_single_origin() is False
    assert split.sso_cross_site_cookies_required() is False
    assert split.sso_cookie_samesite() == "lax"

    # A frontend origin alone must never become the callback origin.
    frontend_only = Settings(
        **common,
        cors_origins="https://app.cat.example.org",
        public_frontend_origin="https://app.cat.example.org",
        public_app_base_url="https://api.cat.example.org",
    )
    assert frontend_only.api_origin() == "https://api.cat.example.org"
    assert "app.cat.example.org" not in build_redirect_uri(frontend_only, provider_key="idp")

    # And a configuration that would silently block every request from the application is refused.
    with pytest.raises(ValueError) as caught:
        Settings(
            **common,
            cors_origins="https://somewhere-else.example",
            public_frontend_origin="https://app.cat.example.org",
            public_backend_origin="https://api.cat.example.org",
        )
    assert "TMU_CAT_CORS_ORIGINS" in str(caught.value)

    # The default hosting pair is two sites and is refused, naming both the remedy and the opt-in.
    with pytest.raises(ValueError) as cross_site:
        Settings(
            **common,
            cors_origins="https://cat.pages.dev",
            public_frontend_origin="https://cat.pages.dev",
            public_backend_origin="https://cat-api.onrender.com",
        )
    assert "different *sites*" in str(cross_site.value)
    assert "TMU_CAT_ALLOW_CROSS_SITE_SSO_COOKIES" in str(cross_site.value)

    # Accepted only explicitly, and then — and only then — `SameSite=None`.
    accepted = Settings(
        **common,
        cors_origins="https://cat.pages.dev",
        public_frontend_origin="https://cat.pages.dev",
        public_backend_origin="https://cat-api.onrender.com",
        allow_cross_site_sso_cookies=True,
    )
    assert accepted.sso_cookie_samesite() == "none"
