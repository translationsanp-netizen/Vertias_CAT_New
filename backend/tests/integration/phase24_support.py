"""Build a Phase 24 environment: a real app, a real database, and a **real OIDC provider**.

What "real" means here, precisely, because the distinction matters for the phase's claim that no provider
interoperability is asserted without protocol-level tests:

* The provider is a genuine OIDC implementation of the parts that matter. It publishes a **discovery document**
  and a **JWKS**, mints ``id_token``\\ s as **real compact JWS** signed with a **real RSA or EC private key**
  using real PKCS#1 v1.5 / PSS / ECDSA signatures, and implements the **authorization-code + PKCE S256**
  exchange with a strict verifier check. Its tokens are verified by the production code path
  (:func:`app.identity.oidc.verify_id_token`), not by a stub.
* What is faked is only the wire: :class:`FakeIdentityProvider` is passed in as ``ProviderTransport.sender`` so
  no socket is opened. That is the part a real provider owns and the part a test *should* substitute.
* The provider is deliberately able to misbehave — wrong issuer, wrong audience, wrong nonce, expired token,
  unsigned token, unknown ``kid``, rotated keys, JWKS outage, redirect errors, code reuse — because the phase's
  security tests are about what happens when a provider lies or breaks.

The claim this supports is limited and stated honestly: **the platform correctly implements and enforces the
OIDC authorization-code + PKCE flow against a conforming provider and refuses specific classes of malformed or
hostile responses.** It is not a claim that any particular commercial provider has been tested end to end.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from app.config import Settings
from app.db.models import Organisation, User
from app.identity.oidc import b64url_encode
from app.identity.transport import ProviderTransport
from app.main import create_app
from app.security.auth import hash_password
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from fastapi.testclient import TestClient

from app.api.identity_sso_routes import BROWSER_BINDING_COOKIE
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "Phase24Federation!2026"

#: A dedicated 32-byte AES key for the MFA keyring, written in hex. It is a test fixture, not a credential, and
#: it is different from the session secret so the platform's key-isolation checks are satisfied.
MFA_KEY_HEX = "9f2c1d4e6a8b0c3d5e7f9012a4b6c8d0e2f40517293b6d8ac0e2f41526374859"

#: Provider key used by nearly every test.
PROVIDER_KEY = "test-idp"


def phase24_settings(tmp_path: Path, name: str = "phase24.db", **overrides: Any) -> Settings:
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
        mfa_encryption_keys=f"v1:{MFA_KEY_HEX}",
        mfa_encryption_active_key_version="v1",
    )
    values.update(overrides)
    return Settings(**values)


# ══════════════════════════════════════════════════════════════════════════════
# A real OIDC provider, faked only at the socket
# ══════════════════════════════════════════════════════════════════════════════


@dataclass
class SigningKey:
    """A real asymmetric key pair, plus the JWKS entry that publishes its public half."""

    kid: str
    private_key: Any
    alg: str

    def jwk(self) -> dict[str, Any]:
        from cryptography.hazmat.primitives.asymmetric import ec as _ec, rsa as _rsa

        public = self.private_key.public_key()
        if isinstance(public, _rsa.RSAPublicKey):
            numbers = public.public_numbers()
            size = (numbers.n.bit_length() + 7) // 8
            return {
                "kty": "RSA",
                "kid": self.kid,
                "use": "sig",
                "alg": self.alg,
                "n": b64url_encode(numbers.n.to_bytes(size, "big")),
                "e": b64url_encode(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
            }
        numbers = public.public_numbers()
        curve_name = {256: "P-256", 384: "P-384", 521: "P-521"}[public.curve.key_size]
        coord = (public.curve.key_size + 7) // 8
        return {
            "kty": "EC",
            "kid": self.kid,
            "use": "sig",
            "alg": self.alg,
            "crv": curve_name,
            "x": b64url_encode(numbers.x.to_bytes(coord, "big")),
            "y": b64url_encode(numbers.y.to_bytes(coord, "big")),
        }

    def sign(self, signing_input: bytes) -> bytes:
        if self.alg.startswith("RS"):
            hash_alg = {"RS256": hashes.SHA256, "RS384": hashes.SHA384, "RS512": hashes.SHA512}[self.alg]()
            return self.private_key.sign(signing_input, padding.PKCS1v15(), hash_alg)
        if self.alg.startswith("PS"):
            hash_alg = {"PS256": hashes.SHA256, "PS384": hashes.SHA384, "PS512": hashes.SHA512}[self.alg]()
            return self.private_key.sign(
                signing_input,
                padding.PSS(mgf=padding.MGF1(hash_alg), salt_length=hash_alg.digest_size),
                hash_alg,
            )
        if self.alg.startswith("ES"):
            hash_alg = {"ES256": hashes.SHA256, "ES384": hashes.SHA384, "ES512": hashes.SHA512}[self.alg]()
            der = self.private_key.sign(signing_input, ec.ECDSA(hash_alg))
            r, s = decode_dss_signature(der)
            coord = {"ES256": 32, "ES384": 48, "ES512": 66}[self.alg]
            return r.to_bytes(coord, "big") + s.to_bytes(coord, "big")
        raise AssertionError(f"unsupported alg {self.alg}")


def make_signing_key(*, kid: str = "key-1", alg: str = "RS256") -> SigningKey:
    if alg.startswith("ES"):
        curve = {"ES256": ec.SECP256R1(), "ES384": ec.SECP384R1(), "ES512": ec.SECP521R1()}[alg]
        return SigningKey(kid=kid, private_key=ec.generate_private_key(curve), alg=alg)
    return SigningKey(kid=kid, private_key=rsa.generate_private_key(public_exponent=65537, key_size=2048), alg=alg)


@dataclass
class FakeIdentityProvider:
    """A conforming OIDC provider that can be told to misbehave.

    Every knob below corresponds to a real-world failure mode the phase's security tests must cover:
    ``token_overrides`` for claim lies, ``jwks_down`` for an outage, ``rotate`` for key rotation,
    ``exchange_error`` for a provider-side refusal, ``reuse_code`` for a replay.
    """

    issuer: str = "https://idp.phase24.test"
    client_id: str = "tmu-cat-client"
    client_secret: str = "phase24-client-secret-value"
    key: SigningKey = field(default_factory=make_signing_key)
    #: Extra keys published but not used to sign (rotation targets).
    published_keys: list[SigningKey] = field(default_factory=list)
    #: Claims overlaid onto the minted id_token. `None` values remove the claim.
    token_overrides: dict[str, Any] = field(default_factory=dict)
    #: When True, the JWKS endpoint is unreachable.
    jwks_down: bool = False
    #: When True, discovery is unreachable.
    discovery_down: bool = False
    #: When True, the token endpoint returns an OAuth error.
    exchange_error: str | None = None
    #: When True, the discovery document advertises no PKCE support.
    omit_pkce: bool = False
    #: When True, the discovery document advertises only symmetric algorithms (unusable by us).
    only_symmetric_algs: bool = False
    #: When True, the discovery document declares a different issuer.
    discovery_issuer: str | None = None
    #: When True, the authorization endpoint advertises a host outside the issuer origin.
    cross_origin_token_endpoint: bool = False
    #: When True, tokens are minted without a signature (alg=none).
    unsigned: bool = False
    #: When True, tokens are HMAC-signed with the public JWKS bytes as the key (algorithm confusion attack).
    hmac_confused: bool = False
    #: When True, a used authorization code remains usable (replay).
    reuse_code: bool = True
    #: The body returned by the token endpoint for a successful exchange, before `id_token` is filled in.
    extra_token_response: dict[str, Any] = field(default_factory=dict)

    #: Counters so a test can assert *how many* outbound requests happened (JWKS fetch bounding).
    discovery_requests: int = 0
    jwks_requests: int = 0
    token_requests: int = 0
    #: The codes this provider has issued and not yet redeemed.
    issued_codes: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Every form body the token endpoint received, for PKCE assertions.
    exchange_bodies: list[dict[str, str]] = field(default_factory=list)

    # ── Discovery / JWKS ───────────────────────────────────────────────────
    def discovery_document(self) -> dict[str, Any]:
        jwks_uri = f"{self.issuer}/jwks"
        algs = ["ES256-OFF"] if self.only_symmetric_algs else [self.key.alg, "RS256"]
        if self.only_symmetric_algs:
            algs = ["HS256"]
        return {
            "issuer": self.discovery_issuer or self.issuer,
            "authorization_endpoint": f"{self.issuer}/authorize",
            "token_endpoint": (
                "https://elsewhere.invalid/token"
                if self.cross_origin_token_endpoint
                else f"{self.issuer}/token"
            ),
            "jwks_uri": jwks_uri,
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": algs,
            "code_challenge_methods_supported": ["plain"] if self.omit_pkce else ["S256"],
            "scopes_supported": ["openid", "email", "profile"],
        }

    def jwks_document(self) -> dict[str, Any]:
        keys = [self.key, *self.published_keys]
        return {"keys": [key.jwk() for key in keys]}

    # ── Authorization ──────────────────────────────────────────────────────
    def issue_code(
        self,
        *,
        state: str,
        nonce: str,
        code_challenge: str,
        redirect_uri: str,
        subject: str = "idp-subject-1",
        email: str = "federated@tmu.local",
        email_verified: bool = True,
        claims: dict[str, Any] | None = None,
    ) -> str:
        """Record an authorization grant, as the provider's own authorization step would."""
        code = f"code-{uuid.uuid4().hex}"
        self.issued_codes[code] = {
            "nonce": nonce,
            "code_challenge": code_challenge,
            "redirect_uri": redirect_uri,
            "state": state,
            "sub": subject,
            "email": email,
            "email_verified": email_verified,
            "extra_claims": dict(claims or {}),
        }
        return code

    def mint_id_token(
        self,
        *,
        grant: dict[str, Any],
        now: datetime | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> str:
        """Mint a real compact JWS for a grant."""
        moment = now or datetime.now(UTC)
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.client_id,
            "sub": grant["sub"],
            "exp": int((moment + timedelta(minutes=5)).timestamp()),
            "iat": int(moment.timestamp()),
            "nonce": grant["nonce"],
            "email": grant["email"],
            "email_verified": grant["email_verified"],
            "name": grant.get("name") or "Federated Person",
        }
        claims.update(grant.get("extra_claims") or {})
        claims.update(self.token_overrides)
        if overrides:
            claims.update(overrides)
        claims = {key: value for key, value in claims.items() if value is not None}

        header: dict[str, Any]
        if self.unsigned:
            header = {"alg": "none", "typ": "JWT"}
            signing_input = f"{b64url_encode(json.dumps(header).encode())}.{b64url_encode(json.dumps(claims).encode())}"
            return f"{signing_input}."
        if self.hmac_confused:
            header = {"alg": "HS256", "typ": "JWT", "kid": self.key.kid}
            encoded_header = b64url_encode(json.dumps(header).encode())
            encoded_claims = b64url_encode(json.dumps(claims).encode())
            signing_input = f"{encoded_header}.{encoded_claims}"
            import hmac as _hmac

            signature = _hmac.new(
                json.dumps(self.jwks_document()).encode(), signing_input.encode(), hashlib.sha256
            ).digest()
            return f"{signing_input}.{b64url_encode(signature)}"

        header = {"alg": self.key.alg, "typ": "JWT", "kid": self.key.kid}
        encoded_header = b64url_encode(json.dumps(header).encode())
        encoded_claims = b64url_encode(json.dumps(claims).encode())
        signing_input = f"{encoded_header}.{encoded_claims}"
        signature = self.key.sign(signing_input.encode("ascii"))
        return f"{signing_input}.{b64url_encode(signature)}"

    # ── The wire ───────────────────────────────────────────────────────────
    def sender(
        self,
        method: str,
        url: str,
        data: bytes | None,
        headers: dict[str, str],
        timeouts: tuple[float, float],
    ) -> tuple[int, bytes]:
        """The ``ProviderTransport.sender`` implementation: answers every endpoint from memory."""
        del headers, timeouts
        path = urlsplit(url).path

        if path.endswith("/.well-known/openid-configuration"):
            self.discovery_requests += 1
            if self.discovery_down:
                raise ConnectionError("discovery endpoint is unreachable")
            return 200, json.dumps(self.discovery_document()).encode()

        if path.endswith("/jwks"):
            self.jwks_requests += 1
            if self.jwks_down:
                return 503, b""
            return 200, json.dumps(self.jwks_document()).encode()

        if path.endswith("/token"):
            self.token_requests += 1
            if self.exchange_error:
                return 200, json.dumps(
                    {"error": self.exchange_error, "error_description": "provider refused"}
                ).encode()
            form = {
                key: values[0]
                for key, values in parse_qs((data or b"").decode("ascii")).items()
            }
            self.exchange_bodies.append(form)
            code = form.get("code", "")
            grant = self.issued_codes.get(code)
            if grant is None:
                return 200, json.dumps({"error": "invalid_grant"}).encode()
            # PKCE verification, exactly as a conforming provider does it.
            verifier = form.get("code_verifier", "")
            derived = b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())
            if derived != grant["code_challenge"]:
                return 200, json.dumps({"error": "invalid_grant", "error_description": "PKCE"}).encode()
            if form.get("redirect_uri") != grant["redirect_uri"]:
                return 200, json.dumps(
                    {"error": "invalid_grant", "error_description": "redirect_uri"}
                ).encode()
            if not self.reuse_code:
                self.issued_codes.pop(code, None)
            id_token = self.mint_id_token(grant=grant)
            body = {
                "access_token": f"at-{uuid.uuid4().hex}",
                "token_type": "Bearer",
                "expires_in": 300,
                "id_token": id_token,
                **self.extra_token_response,
            }
            return 200, json.dumps(body).encode()

        return 404, b"not found"

    def transport(self) -> ProviderTransport:
        return ProviderTransport(issuer=self.issuer, sender=self.sender)

    def rotate_key(self, *, kid: str | None = None, alg: str = "RS256") -> SigningKey:
        """Rotate the signing key: the old key stays published, the new one signs."""
        old = self.key
        new = make_signing_key(kid=kid or f"key-{len(self.published_keys) + 2}", alg=alg)
        self.published_keys.append(old)
        self.key = new
        return new


# ══════════════════════════════════════════════════════════════════════════════
# Driving the flow through HTTP
# ══════════════════════════════════════════════════════════════════════════════


def login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def begin_flow(
    client: TestClient,
    *,
    provider: FakeIdentityProvider,
    provider_key: str = PROVIDER_KEY,
    organisation_slug: str,
    return_path: str | None = None,
    subject: str = "idp-subject-1",
    email: str = "federated@tmu.local",
    email_verified: bool = True,
    claims: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Start an SSO flow through the real endpoint and register the grant at the provider.

    Returns the parsed ``authorize`` URL's parameters plus the issued code, ready for :func:`complete_flow`.
    """
    start = client.post(
        f"/api/v1/auth/sso/{provider_key}/start",
        json={
            "organisation_slug": organisation_slug,
            "return_path": return_path or "/projects",
        },
    )
    assert start.status_code == 200, start.text
    payload = start.json()
    params = {
        key: values[0] for key, values in parse_qs(urlsplit(payload["authorization_url"]).query).items()
    }
    assert params["response_type"] == "code"
    assert params["code_challenge_method"] == "S256"
    # The browser binding is a cookie the `start` response set on this client; a TestClient keeps its cookie jar,
    # so the ordinary flow carries it automatically — exactly as a real browser would. Tests that need a
    # *different* browser construct a second client and copy only the callback URL.
    assert BROWSER_BINDING_COOKIE in client.cookies, "start must set the browser binding cookie"
    code = provider.issue_code(
        state=params["state"],
        nonce=params["nonce"],
        code_challenge=params["code_challenge"],
        redirect_uri=params["redirect_uri"],
        subject=subject,
        email=email,
        email_verified=email_verified,
        claims=claims,
    )
    return {
        "params": params,
        "code": code,
        "state": params["state"],
        "organization_payload": payload,
    }


def complete_flow(
    client: TestClient,
    *,
    provider_key: str,
    code: str,
    state: str,
    error: str | None = None,
):
    query = {"code": code, "state": state}
    if error:
        query["error"] = error
    return client.get(
        f"/api/v1/auth/sso/{provider_key}/callback?{urlencode(query)}",
    )


# ══════════════════════════════════════════════════════════════════════════════
# Fixtures
# ══════════════════════════════════════════════════════════════════════════════


@dataclass
class Phase24Env:
    """Everything a Phase 24 test needs, assembled against one real app instance."""

    client: TestClient
    app: Any
    session_factory: Callable[[], Session]
    settings: Settings
    provider: FakeIdentityProvider
    org_slug: str
    org_id: str
    other_org_id: str
    other_org_slug: str
    admin_headers: dict[str, str]
    other_admin_headers: dict[str, str]
    tmp_path: Path
    #: Written by :func:`enable_provider`; tests that need a live provider call it explicitly.
    provider_id: str = ""

    def headers_for(self, email: str) -> dict[str, str]:
        return login(self.client, email)

    def use_provider(self, provider: FakeIdentityProvider | None = None) -> FakeIdentityProvider:
        """Point the application at a (possibly misbehaving) fake provider.

        This is a FastAPI dependency override — the same mechanism the rest of the platform's tests use — so
        the production code path is unchanged and nothing in `app.*` knows a fake exists.
        """
        target = provider if provider is not None else self.provider
        from app.api.identity_sso_routes import get_transport_factory

        self.app.dependency_overrides[get_transport_factory] = lambda: (
            lambda issuer: target.transport()
        )
        return target


def build_phase24_env(
    settings: Settings,
    tmp_path: Path,
    *,
    alias: str = "https://testserver",
) -> Iterator[Phase24Env]:
    """Assemble a Phase 24 environment against one real app instance and one real database.

    ``alias`` is the origin the *API* is reached at. It only affects cookies a `TestClient` collects (the
    browser-binding and handoff cookies are `Secure`, so they are only stored for an https origin) and the
    ``Origin``/``Referer`` headers a test chooses to send; the callback URL and every redirect are computed from
    settings, exactly as in a deployment.
    """
    app = create_app(settings)
    provider = FakeIdentityProvider()
    # The transport is injected per request by the tests through `app.state`, which keeps the fake provider out
    # of production code entirely: nothing in `app.identity` knows a test double exists.
    # `base_url` must be https for two reasons, both of which are properties worth having in a test rather than
    # annoyances: the browser-binding cookie is `Secure` (an http origin would make a real browser refuse to
    # store or send it), and the platform's SSO callback is derived from an https public base URL.
    with TestClient(app, base_url=alias) as client:
        assert app.state.db_manager is not None
        engine = app.state.db_manager.engine
        session_factory = app.state.db_manager.session_factory

        with session_factory() as session:
            org_id = session.scalar(
                select(User.organisation_id).where(User.email == "admin@tmu.local")
            )
            org = session.get(Organisation, org_id)
            assert org is not None
            # A predictable slug so a test can address the tenant the seeded admin belongs to.
            org.slug = f"p24-primary-{uuid.uuid4().hex[:6]}"

            other_org = Organisation(name="Phase 24 Other Tenant", slug=f"p24-other-{uuid.uuid4().hex[:6]}")
            session.add(other_org)
            session.flush()
            session.add(
                User(
                    organisation_id=other_org.id,
                    email="other-admin@p24.local",
                    display_name="Other Tenant Admin",
                    role="admin",
                    password_hash=hash_password(PASSWORD),
                    is_active=True,
                )
            )
            session.commit()
            org_slug = org.slug
            other_org_id = other_org.id
            other_org_slug = other_org.slug

        env = Phase24Env(
            client=client,
            app=app,
            session_factory=session_factory,
            settings=settings,
            provider=provider,
            org_slug=org_slug,
            org_id=org_id,
            other_org_id=other_org_id,
            other_org_slug=other_org_slug,
            admin_headers=login(client, "admin@tmu.local"),
            other_admin_headers=login(client, "other-admin@p24.local"),
            tmp_path=tmp_path,
        )
        env.use_provider()
        yield env
        app.dependency_overrides.clear()


@pytest.fixture()
def phase24(tmp_path: Path) -> Iterator[Phase24Env]:
    """The single-origin environment: the application and the API share one origin."""
    yield from build_phase24_env(phase24_settings(tmp_path), tmp_path)


def create_provider(
    env: Phase24Env,
    *,
    key: str = PROVIDER_KEY,
    link_policy: str = "verified_email",
    allow_local_fallback: bool = False,
    mfa_requirement: str = "inherit",
    scopes: str = "openid email profile",
    **overrides: Any,
) -> dict[str, Any]:
    """Create a provider through the real admin endpoint, using the fake provider's issuer and secret."""
    body: dict[str, Any] = {
        "provider_key": key,
        "display_name": "Test Identity Provider",
        "issuer": env.provider.issuer,
        "client_id": env.provider.client_id,
        "client_secret": env.provider.client_secret,
        "scopes": scopes,
        "link_policy": link_policy,
        "mfa_requirement": mfa_requirement,
        "allow_local_fallback": allow_local_fallback,
    }
    body.update(overrides)
    res = env.client.post(
        "/api/v1/identity/providers", json=body, headers=env.admin_headers
    )
    assert res.status_code == 201, res.text
    return res.json()


def enable_provider(env: Phase24Env, provider_id: str) -> dict[str, Any]:
    """Enable a provider **through the real admin endpoint**.

    Enabling is gated on a live discovery + JWKS check, which runs as a genuine protocol exchange against the
    fake provider. Nothing here writes `status` directly: the test asserts the same gate a deployment has.
    """
    res = env.client.post(
        f"/api/v1/identity/providers/{provider_id}/status",
        json={"enabled": True},
        headers=env.admin_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "active"
    return res.json()


def check_provider(env: Phase24Env, provider_id: str):
    return env.client.post(
        f"/api/v1/identity/providers/{provider_id}/check", headers=env.admin_headers
    )


def issue_token(env: Phase24Env, email: str) -> str:
    """Create a SCIM provisioning token directly (bypassing the one-shot HTTP response) for API tests."""
    from app.identity.secrets import generate_scim_token

    raw, token_hash, prefix = generate_scim_token(env.settings)
    from app.db.models import ScimProvisioningToken

    with env.session_factory() as session:
        session.add(
            ScimProvisioningToken(
                organisation_id=env.org_id,
                label="test token",
                token_hash=token_hash,
                token_prefix=prefix,
                status="active",
                created_at=datetime.now(UTC),
            )
        )
        session.commit()
    return raw


def scim_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
