"""Build a Phase 25 environment: a real app, a real database, real credentials, no sockets.

What is real and what is substituted, stated precisely because the phase's claims depend on the difference:

* **Real**: the application (:func:`app.main.create_app`), the SQLAlchemy schema (``create_all`` from the ORM
  metadata — the same metadata the migration in ``0039_api_platform`` mirrors), the credential hash derivation, the
  AES-GCM keyring, the rate-limit upsert, the idempotency table and the webhook delivery worker. Every test asserts
  against rows the production code wrote.
* **Substituted**: only the HTTP egress of a webhook delivery, via :class:`RecordingTransport`. That is the part a
  real receiver owns and the part a test must control in order to assert on the signature and the retry schedule.
  Nothing in ``app.api_platform`` knows a test double exists — the transport is passed in by the caller.
* **Not attempted**: there is no live external endpoint anywhere in this phase's tests, by direction.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api_platform.secrets import (
    generate_api_token,
)
from app.config import Settings
from app.db.models import (
    ApiCredential,
    Base,
    Organisation,
    User,
    utcnow,
)
from app.main import create_app
from app.security.auth import hash_password

PASSWORD = "Phase25ApiPlatform!2026"

#: A dedicated 32-byte AES keyring entry, distinct from the session secret, so the platform's key-isolation rules
#: are satisfied and a test can exercise key-version refusal.
MFA_KEY_HEX = "3a5c7e9012b4d6f8091a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f70"
ALT_KEY_HEX = "c1d2e3f405162738495a6b7c8d9ea0b1c2d3e4f5061728394a5b6c7d8e9f0a1b"

SESSION_SECRET = "556677889900aabbccddeeff00112233445566778899aabbccddeeff00112233"

#: The seeded administrator's email, created by the platform's own bootstrap.
ADMIN_EMAIL = "admin@tmu.local"


def phase25_settings(tmp_path: Path, name: str = "phase25.db", **overrides: Any) -> Settings:
    """Settings for a Phase 25 environment: the API platform and its rate limiting on."""
    values: dict[str, Any] = dict(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{name}",
        session_secret=SESSION_SECRET,
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://cat.example.org",
        email_backend="memory_test",
        email_smtp_from_address="no-reply@cat.example.org",
        public_app_base_url="https://cat.example.org",
        # Dedicated key material, one per purpose, deliberately *not* derived from `session_secret`. `Settings`
        # refuses to start with the platform enabled and either of these missing, so the fixtures exercise the
        # same fail-closed rule production does. The credential-hash key is a versioned keyring: even the fixture
        # carries two generations so rotation is exercised against the real shape.
        api_credential_hash_keys=f"v1:{CREDENTIAL_HASH_SECRET_V1},v2:{CREDENTIAL_HASH_SECRET_V2}",
        api_credential_hash_active_key_version="v2",
        api_rate_limit_hmac_secret=RATE_LIMIT_SECRET,
        mfa_encryption_keys=f"v1:{MFA_KEY_HEX}",
        mfa_encryption_active_key_version="v1",
        # The Phase 25 switches. `api_platform_enabled` requires `api_rate_limit_enabled`; Settings refuses the
        # combination where one is on without the other, which is itself asserted in the unit tests.
        api_platform_enabled=True,
        api_rate_limit_enabled=True,
        api_rate_limit_per_credential=10,
        api_rate_limit_per_organisation=25,
        api_rate_limit_window_seconds=60,
        api_rate_limit_retention_seconds=3600,
        api_idempotency_retention_seconds=3600,
        webhook_delivery_max_attempts=3,
        webhook_retry_base_seconds=30,
        webhook_retry_max_seconds=300,
    )
    values.update(overrides)
    return Settings(**values)


#: Dedicated, purpose-specific key material for the Phase 25 fixtures.
#:
#: Two credential-hash generations, with ``v2`` active, so the fixture reproduces the real rotation shape: rows may
#: carry either generation and both must verify. Distinct from ``SESSION_SECRET`` on purpose — a test that derived
#: these from the session secret would not notice the coupling these exist to remove.
CREDENTIAL_HASH_SECRET_V1 = "phase25-credential-hash-generation-one-32+"
CREDENTIAL_HASH_SECRET_V2 = "phase25-credential-hash-generation-two-32+"
RATE_LIMIT_SECRET = "phase25-rate-limit-bucket-key-32-chars+"


#: A public address the fixture resolver returns for any hostname. Public on purpose: the SSRF control must be
#: *satisfied* by these tests, not disabled. Tests that need a refusal substitute their own resolver.
FIXTURE_PUBLIC_ADDRESS = "93.184.216.34"


def install_fixture_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make webhook address resolution deterministic, without DNS.

    The delivery path resolves and pins the destination on every attempt (the DNS-rebinding control), which is
    correct in production but would make the whole suite depend on the sandbox's DNS and on a name that happens to
    resolve publicly. This substitutes the module-level resolver with one that answers with a public address, so the
    control runs and passes rather than being skipped.
    """
    from app.api_platform import endpoint_policy

    monkeypatch.setattr(
        endpoint_policy,
        "RESOLVER",
        lambda hostname, port: [FIXTURE_PUBLIC_ADDRESS],
    )


@dataclass
class RecordingTransport:
    """A transport that records what it was asked to send and answers with a scripted status.

    Deliberately not a mock: it records the *exact* body and headers, which is how the signature tests assert that
    what a receiver would verify matches what the platform claims to sign. A mock returning a canned response could
    not support that assertion.
    """

    statuses: list[int] = field(default_factory=lambda: [200])
    raise_on_call: dict[int, Exception] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)
    _index: int = 0

    def post(self, url: str, *, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, str]:
        call_index = self._index
        self._index += 1
        self.calls.append({"url": url, "body": body, "headers": dict(headers), "timeout": timeout})
        if call_index in self.raise_on_call:
            raise self.raise_on_call[call_index]
        status = self.statuses[min(call_index, len(self.statuses) - 1)]
        return status, "recorded"

    @property
    def call_count(self) -> int:
        return len(self.calls)


@dataclass
class Phase25Env:
    client: TestClient
    app: Any
    settings: Settings
    organisation_id: str
    admin_user_id: str
    session_factory: Any


@pytest.fixture()
def phase25_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Phase25Env]:
    """A running app with an initialised schema and a seeded administrator."""
    # Deterministic address resolution: the delivery path pins a validated address on every attempt, and that
    # control must run (and pass) rather than be skipped for want of DNS.
    install_fixture_resolver(monkeypatch)
    settings = phase25_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app, base_url="https://testserver") as client:
        manager = app.state.db_manager
        engine = manager.engine
        # The unit-level fixture builds the schema from the ORM metadata. The PostgreSQL test suite exercises the
        # Alembic path, which is the one that matters for a real deployment.
        Base.metadata.create_all(engine)
        session_factory = manager.session_factory
        with session_factory() as session:
            org_id = session.query(User.organisation_id).filter(User.email == ADMIN_EMAIL).scalar()
            admin_id = session.query(User.id).filter(User.email == ADMIN_EMAIL).scalar()
            assert org_id and admin_id, "the platform bootstrap must have seeded an administrator"
        yield Phase25Env(
            client=client,
            app=app,
            settings=settings,
            organisation_id=org_id,
            admin_user_id=admin_id,
            session_factory=session_factory,
        )


def login_admin(client: TestClient) -> dict[str, str]:
    """Sign in as the seeded administrator; returns the ``Authorization`` header to send with admin requests.

    The platform's login returns a bearer session token (there is no cookie), so this is the header a real
    administrator's client would send. Returning a header dict rather than mutating the client keeps the two
    authentication models in these tests visibly distinct: a *session* bearer for the admin routes, an *API
    credential* bearer for the public ones.
    """
    response = client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body.get("status") == "authenticated", body
    return {"Authorization": f"Bearer {body['access_token']}"}


def issue_credential(
    env: Phase25Env,
    *,
    scopes: list[str],
    label: str = "test credential",
    expires_in_days: int | None = 30,
    admin_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Issue a credential through the real admin endpoint and return the one-time reveal payload."""
    response = env.client.post(
        "/api/v1/api-platform/credentials",
        json={"label": label, "scopes": scopes, "expires_in_days": expires_in_days},
        headers=admin_headers or login_admin(env.client),
    )
    assert response.status_code == 201, response.text
    return response.json()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def insert_credential(
    env: Phase25Env,
    *,
    scopes: str,
    label: str = "direct",
    organisation_id: str | None = None,
    expires_at: Any = None,
    status: str = "active",
) -> tuple[ApiCredential, str]:
    """Insert a credential directly, bypassing the admin route.

    Used only where a test needs a state the API cannot produce (an already-expired credential, a row in a second
    tenant), so the *authentication* path is still the real one.
    """
    raw, token_hash, prefix, hash_key_version = generate_api_token(env.settings)
    with env.session_factory() as session:
        row = ApiCredential(
            organisation_id=organisation_id or env.organisation_id,
            label=label,
            token_hash=token_hash,
            token_prefix=prefix,
            hash_key_version=hash_key_version,
            scopes=scopes,
            status=status,
            expires_at=expires_at,
            created_at=utcnow(),
        )
        session.add(row)
        session.commit()
        return row, raw


def create_endpoint(
    env: Phase25Env,
    *,
    url: str = "https://receiver.example.org/hooks/vertias",
    event_types: list[str] | None = None,
    admin_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Create a webhook endpoint through the real admin route; returns the one-time secret reveal."""
    response = env.client.post(
        "/api/v1/api-platform/webhook-endpoints",
        json={
            "url": url,
            "description": "test receiver",
            "event_types": event_types or ["document.approved"],
        },
        headers=admin_headers or login_admin(env.client),
    )
    assert response.status_code == 201, response.text
    return response.json()


def make_second_organisation(env: Phase25Env, name: str = "Second Tenant") -> str:
    """Create an unrelated tenant, so cross-tenant isolation is asserted against real rows."""
    with env.session_factory() as session:
        slug = name.lower().replace(" ", "-")
        org = Organisation(name=name, slug=slug)
        session.add(org)
        session.flush()
        org_id = org.id
        session.add(
            User(
                organisation_id=org_id,
                email=f"admin@{name.lower().replace(' ', '-')}.example.org",
                display_name="Second Admin",
                role="admin",
                password_hash=hash_password(PASSWORD),
                is_active=True,
            )
        )
        session.commit()
        return org_id
