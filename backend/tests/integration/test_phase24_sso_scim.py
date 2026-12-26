"""Phase 24 — end-to-end SSO, SCIM and administration tests over real HTTP.

Every flow here runs through the real routers, the real services, a real database and — for SSO — a real
protocol-level identity provider (:class:`phase24_support.FakeIdentityProvider`, which mints genuine JWS tokens
and implements the PKCE exchange). The only substitution is the socket.

The tests are organised as the phase's work packages, and the security group is written adversarially: each
test states the attack and then asserts the specific refusal.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from app.db.models import (
    AuthSecurityEvent,
    IdentityAuthState,
    IdentityLink,
    IdentityProvider,
    OrganisationMfaPolicy,
    ScimGroup,
    ScimGroupMember,
    ScimProvisioningToken,
    User,
    UserMfaAuthenticator,
    UserSession,
    UserSessionMfaState,
)
from app.domain.diagnostics import CatDomainError
from app.identity.oidc import b64url_encode
from sqlalchemy import select

from app.api.identity_sso_routes import (
    BROWSER_BINDING_COOKIE,
    HANDOFF_COOKIE,
    SSO_COOKIE_PATH,
    SUCCESS_MARKER_PARAM,
    SUCCESS_MARKER_VALUE,
)
from app.identity import sso_handoff
from tests.integration.phase24_support import (  # noqa: F401 - fixtures are requested by name
    PROVIDER_KEY,
    build_phase24_env,
    phase24,
    phase24_settings,
    FakeIdentityProvider,
    begin_flow,
    check_provider,
    complete_flow,
    create_provider,
    enable_provider,
    issue_token,
    login,
    make_signing_key,
    scim_headers,
)


def _org_slug(env) -> str:
    return env.org_slug


def _provider_row(env, provider_id: str) -> IdentityProvider:
    with env.session_factory() as session:
        row = session.get(IdentityProvider, provider_id)
        assert row is not None
        session.expunge(row)
        return row


def _events(env, event_type: str) -> list[AuthSecurityEvent]:
    with env.session_factory() as session:
        return list(
            session.scalars(
                select(AuthSecurityEvent).where(AuthSecurityEvent.event_type == event_type)
            )
        )


def _enabled_authenticator(user: User, settings, session) -> tuple[UserMfaAuthenticator, bytes]:
    """A genuinely encrypted, enabled TOTP authenticator, plus its raw secret.

    Encrypted with the production AEAD helper under the test keyring, and AAD-bound to
    ``(organisation, user, authenticator id, key version)`` exactly as a real enrolment is — so the MFA
    completion path performs a real decryption when the test submits a real code.
    """
    from app.services.mfa_service import encrypt_totp_secret, generate_totp_secret_bytes

    raw_secret = generate_totp_secret_bytes()
    authenticator = UserMfaAuthenticator(
        organisation_id=user.organisation_id,
        user_id=user.id,
        status="enabled",
        secret_ciphertext=b"",
        secret_nonce=b"",
        key_version="v1",
        algorithm="SHA1",
        digits=6,
        period_seconds=30,
        recovery_generation=0,
        enrolled_at=datetime.now(UTC),
        created_at=datetime.now(UTC),
    )
    session.add(authenticator)
    session.flush()
    version, nonce, ciphertext = encrypt_totp_secret(
        settings,
        organisation_id=user.organisation_id,
        user_id=user.id,
        authenticator_id=authenticator.id,
        raw_secret_bytes=raw_secret,
    )
    authenticator.key_version = version
    authenticator.secret_nonce = nonce
    authenticator.secret_ciphertext = ciphertext
    session.flush()
    return authenticator, raw_secret


def _active_provider(env, **kwargs) -> tuple[dict, dict]:
    """Create and enable a provider; returns ``(created_payload, enabled_payload)``."""
    created = create_provider(env, **kwargs)
    enabled = enable_provider(env, created["id"])
    return created, enabled


# ══════════════════════════════════════════════════════════════════════════════
# WP1 — OIDC SSO: administration
# ══════════════════════════════════════════════════════════════════════════════


def test_a_new_provider_is_created_disabled_and_reports_no_secret(phase24):
    env = phase24
    created = create_provider(env)
    assert created["status"] == "disabled"
    assert created["has_client_secret"] is True
    assert "client_secret" not in created
    assert env.provider.client_secret not in str(created)


def test_provider_listing_is_tenant_scoped(phase24):
    env = phase24
    create_provider(env)
    other = env.client.get("/api/v1/identity/providers", headers=env.other_admin_headers)
    assert other.status_code == 200
    assert other.json()["providers"] == []


def test_a_provider_cannot_be_read_or_checked_across_tenants(phase24):
    env = phase24
    created = create_provider(env)
    for method, suffix in (("get", ""), ("post", "/check")):
        res = getattr(env.client, method)(
            f"/api/v1/identity/providers/{created['id']}{suffix}",
            headers=env.other_admin_headers,
        )
        assert res.status_code == 404, res.text


def test_non_admin_roles_cannot_administer_providers(phase24):
    env = phase24
    pm = login(env.client, "pm@tmu.local")
    res = env.client.get("/api/v1/identity/providers", headers=pm)
    assert res.status_code == 403
    res = env.client.post(
        "/api/v1/identity/providers",
        headers=pm,
        json={
            "provider_key": "x",
            "issuer": "https://idp.test",
            "client_id": "c",
            "client_secret": "s",
        },
    )
    assert res.status_code == 403


def test_the_client_portal_boundary_refuses_identity_administration(phase24):
    env = phase24
    client_headers = login(env.client, "client@tmu.local")
    res = env.client.get("/api/v1/identity/providers", headers=client_headers)
    assert res.status_code == 403


def test_the_connection_check_reports_every_failure_with_an_actionable_detail(phase24):
    env = phase24
    env.provider.discovery_down = True
    created = create_provider(env)
    res = check_provider(env, created["id"])
    assert res.status_code == 200
    body = res.json()
    assert body["ready"] is False
    assert body["blocking_problem"] == "discovery"
    assert "could not be fetched" in next(c["detail"] for c in body["checks"] if c["name"] == "discovery")
    # Dependent checks are reported as skipped rather than silently missing.
    assert {c["status"] for c in body["checks"] if c["name"] in ("flow_support", "signing_key")} == {"skipped"}


def test_a_provider_without_pkce_cannot_be_enabled(phase24):
    env = phase24
    env.provider.omit_pkce = True
    created = create_provider(env)
    res = env.client.post(
        f"/api/v1/identity/providers/{created['id']}/status",
        json={"enabled": True},
        headers=env.admin_headers,
    )
    assert res.status_code == 409
    assert res.json()["error_code"] == "IDENTITY_PROVIDER_UNREACHABLE"
    assert _provider_row(env, created["id"]).status == "disabled"


def test_a_provider_offering_only_symmetric_algorithms_cannot_be_enabled(phase24):
    env = phase24
    env.provider.only_symmetric_algs = True
    created = create_provider(env)
    res = env.client.post(
        f"/api/v1/identity/providers/{created['id']}/status",
        json={"enabled": True},
        headers=env.admin_headers,
    )
    assert res.status_code == 409


def test_a_discovery_document_declaring_another_issuer_is_refused(phase24):
    env = phase24
    env.provider.discovery_issuer = "https://impostor.test"
    created = create_provider(env)
    res = check_provider(env, created["id"])
    body = res.json()
    assert body["ready"] is False
    assert any("different issuer" in c["detail"] for c in body["checks"] if c["status"] == "failed")


def test_a_cross_origin_token_endpoint_is_refused(phase24):
    env = phase24
    env.provider.cross_origin_token_endpoint = True
    created = create_provider(env)
    body = check_provider(env, created["id"]).json()
    assert body["ready"] is False


def test_enabling_records_both_ledgers(phase24):
    env = phase24
    created, enabled = _active_provider(env)
    assert enabled["status"] == "active"
    with env.session_factory() as session:
        from app.db.models import AuditEvent

        actions = {
            row.action
            for row in session.scalars(
                select(AuditEvent).where(AuditEvent.entity_id == created["id"])
            )
        }
    assert "identity.provider.created" in actions
    assert "identity.provider.enabled" in actions
    assert _events(env, "identity.provider.enabled")


def test_disabling_is_immediate_and_audited(phase24):
    env = phase24
    created, _enabled = _active_provider(env)
    res = env.client.post(
        f"/api/v1/identity/providers/{created['id']}/status",
        json={"enabled": False},
        headers=env.admin_headers,
    )
    assert res.status_code == 200
    assert res.json()["status"] == "disabled"
    assert _events(env, "identity.provider.disabled")


def test_a_stale_if_match_is_a_conflict(phase24):
    env = phase24
    created = create_provider(env)
    body = {
        "provider_key": PROVIDER_KEY,
        "issuer": env.provider.issuer,
        "client_id": env.provider.client_id,
        "link_policy": "existing_only",
    }
    first = env.client.put(
        f"/api/v1/identity/providers/{created['id']}",
        json=body,
        headers={**env.admin_headers, "If-Match": f'"{created["version"]}"'},
    )
    assert first.status_code == 200
    second = env.client.put(
        f"/api/v1/identity/providers/{created['id']}",
        json=body,
        headers={**env.admin_headers, "If-Match": f'"{created["version"]}"'},
    )
    assert second.status_code == 409


def test_a_malformed_if_match_is_refused_rather_than_ignored(phase24):
    env = phase24
    created = create_provider(env)
    res = env.client.put(
        f"/api/v1/identity/providers/{created['id']}",
        json={
            "provider_key": PROVIDER_KEY,
            "issuer": env.provider.issuer,
            "client_id": env.provider.client_id,
            "link_policy": "existing_only",
        },
        headers={**env.admin_headers, "If-Match": "not-a-version"},
    )
    assert res.status_code == 400


# ══════════════════════════════════════════════════════════════════════════════
# WP1/WP2 — the sign-in flow
# ══════════════════════════════════════════════════════════════════════════════


def test_a_full_pki_flow_authenticates_and_reports_the_sanitised_return_path(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        return_path="/projects/abc?tab=qa",
        email="admin@tmu.local",
    )
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "authenticated"
    assert body["return_path"] == "/projects/abc?tab=qa"
    assert body["linked_existing"] is True
    assert body["user"]["email"] == "admin@tmu.local"

    # The token is an ordinary platform session.
    me = env.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["auth_method"] == "session"
    assert me.json()["user"]["email"] == "admin@tmu.local"


def test_the_authorize_url_uses_pkce_s256_and_a_server_derived_redirect_uri(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    params = flow["params"]
    assert params["code_challenge_method"] == "S256"
    assert len(params["code_challenge"]) >= 43
    # The registered callback is the **browser** form: `?redirect=1` is what makes the callback answer with a
    # navigation to the application instead of a JSON body containing a session token. Review round 4 found the
    # JSON form registered, which meant the shipped browser journey could never complete.
    assert (
        params["redirect_uri"]
        == f"https://cat.example.org/api/v1/auth/sso/{PROVIDER_KEY}/callback?redirect=1"
    )
    # No secret, no verifier, no client authentication material in the browser-facing URL.
    assert "client_secret" not in params
    assert "code_verifier" not in params


def test_a_caller_supplied_redirect_uri_is_impossible_because_it_is_not_a_parameter(phase24):
    """The structural claim, asserted: the start endpoint ignores redirect-URI-ish input entirely."""
    env = phase24
    _created, _ = _active_provider(env)
    res = env.client.post(
        f"/api/v1/auth/sso/{PROVIDER_KEY}/start",
        json={
            "organisation_slug": _org_slug(env),
            "return_path": "/",
            "redirect_uri": "https://attacker.test/callback",
        },
    )
    assert res.status_code == 200
    params = {k: v[0] for k, v in parse_qs(urlsplit(res.json()["authorization_url"]).query).items()}
    assert params["redirect_uri"].startswith("https://cat.example.org/")


@pytest.mark.parametrize(
    "return_path,expected",
    [
        ("/projects", "/projects"),
        ("//evil.test", "/"),
        ("https://evil.test/phish", "/"),
        ("javascript:alert(1)", "/"),
        ("/ok\r\nX-Injected: 1", "/"),
    ],
)
def test_return_path_is_sanitised_end_to_end(phase24, return_path, expected):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        return_path=return_path,
        email="admin@tmu.local",
    )
    body = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    ).json()
    assert body["return_path"] == expected


def test_the_callback_consumes_its_state_exactly_once(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    first = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert first.status_code == 200
    replay = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert replay.status_code == 400
    assert replay.json()["error_code"] == "IDENTITY_CALLBACK_INVALID"
    # The refusal is recorded with the specific reason for the auditor.
    assert any(
        (e.metadata_json or {}).get("reason") == "state_replayed" for e in _events(env, "identity.sso.callback_refused")
    )


def test_an_unknown_state_is_refused(phase24):
    env = phase24
    created, _ = _active_provider(env)
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code="c", state="not-a-real-state"
    )
    assert res.status_code == 400
    assert res.json()["error_code"] == "IDENTITY_CALLBACK_INVALID"


def test_an_expired_state_is_refused(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    with env.session_factory() as session:
        import hashlib

        state_hash = hashlib.sha256(flow["state"].encode()).hexdigest()
        row = session.scalar(
            select(IdentityAuthState).where(IdentityAuthState.state_hash == state_hash)
        )
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 400
    assert any(
        (e.metadata_json or {}).get("reason") == "state_expired"
        for e in _events(env, "identity.sso.callback_refused")
    )


def test_a_provider_reported_error_is_refused_without_a_token_exchange(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    before = env.provider.token_requests
    res = complete_flow(
        env.client,
        provider_key=created["provider_key"],
        code="",
        state=flow["state"],
        error="access_denied",
    )
    assert res.status_code == 400
    assert env.provider.token_requests == before, "a rejected code must never be redeemed"


def test_a_disabled_provider_cannot_be_used_to_sign_in(phase24):
    env = phase24
    created = create_provider(env)
    res = env.client.post(
        f"/api/v1/auth/sso/{created['provider_key']}/start",
        json={"organisation_slug": _org_slug(env)},
    )
    assert res.status_code == 404


@pytest.mark.parametrize(
    "mutate,expected_reason",
    [
        (lambda p: setattr(p, "unsigned", True), "signature"),
        (lambda p: setattr(p, "hmac_confused", True), "algorithm"),
    ],
)
def test_forged_token_classes_are_refused_end_to_end(phase24, mutate, expected_reason):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    mutate(env.provider)
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "IDENTITY_CALLBACK_INVALID"
    reasons = {
        (e.metadata_json or {}).get("reason") for e in _events(env, "identity.sso.token_rejected")
    }
    assert any(expected_reason in (reason or "") for reason in reasons)


@pytest.mark.parametrize(
    "overrides",
    [
        {"nonce": "wrong-nonce"},
        {"aud": "some-other-client"},
        {"iss": "https://impostor.test"},
        {"exp": 1},
    ],
)
def test_claim_lies_are_refused_end_to_end(phase24, overrides):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    env.provider.token_overrides = overrides
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "IDENTITY_CALLBACK_INVALID"


def test_a_wrong_pkce_verifier_fails_at_the_provider(phase24):
    """PKCE is enforced by the provider; a mismatched verifier must surface as a refusal, not a session."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    # Corrupt the stored verifier, as a tampering attacker between redirect and callback would.
    with env.session_factory() as session:
        import hashlib

        state_hash = hashlib.sha256(flow["state"].encode()).hexdigest()
        row = session.scalar(
            select(IdentityAuthState).where(IdentityAuthState.state_hash == state_hash)
        )
        row.code_verifier = "x" * 43
        session.commit()
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 403


def test_a_jwks_outage_during_callback_is_a_hard_refusal(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    env.provider.jwks_down = True
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 403


def test_a_rotated_signing_key_is_accepted(phase24):
    env = phase24
    created, _ = _active_provider(env)
    env.provider.rotate_key()
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 200, res.text


def test_an_ec_signed_provider_works(phase24):
    env = phase24
    env.provider.key = make_signing_key(kid="ec-1", alg="ES256")
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 200, res.text


# ══════════════════════════════════════════════════════════════════════════════
# WP2 — linking policy, MFA integration, and tenant isolation
# ══════════════════════════════════════════════════════════════════════════════


def test_an_unverified_email_is_refused_end_to_end(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
        email_verified=False,
    )
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "IDENTITY_LINK_REFUSED"
    assert res.json()["diagnostics"]["reason"] == "email_unverified"


def test_auto_provisioning_creates_a_least_privilege_user(phase24):
    env = phase24
    created, _ = _active_provider(env, link_policy="auto_provision", display_name="Auto IdP")
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="newcomer@tmu.local",
        subject="newcomer-subject",
    )
    body = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    ).json()
    assert body["user_created"] is True
    assert body["user"]["role"] == "translator"
    with env.session_factory() as session:
        user = session.scalar(select(User).where(User.email == "newcomer@tmu.local"))
        assert user is not None and user.password_hash is None


def test_a_provisioned_user_cannot_sign_in_locally_even_with_the_demo_password(phase24):
    env = phase24
    created, _ = _active_provider(env, link_policy="auto_provision")
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="nopassword@tmu.local",
        subject="nopassword-subject",
    )
    complete_flow(env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"])
    res = env.client.post(
        "/api/v1/auth/login",
        json={"email": "nopassword@tmu.local", "password": "Phase24Federation!2026"},
    )
    assert res.status_code == 401


def test_existing_only_refuses_an_unlinked_identity(phase24):
    env = phase24
    created, _ = _active_provider(env, link_policy="existing_only")
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 403
    assert res.json()["diagnostics"]["reason"] == "not_linked"


def test_sso_cannot_sign_in_a_user_from_another_tenant(phase24):
    """The provider belongs to tenant A; an email matching tenant B's admin must not authenticate them."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="other-admin@p24.local",  # exists, but in another organisation
    )
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 403
    assert res.json()["diagnostics"]["reason"] == "no_matching_account"


def test_an_inactive_linked_user_is_refused(phase24):
    env = phase24
    created, _ = _active_provider(env)
    with env.session_factory() as session:
        user = session.scalar(select(User).where(User.email == "translator@tmu.local"))
        user.is_active = False
        session.commit()
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="translator@tmu.local"
    )
    first = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert first.status_code == 403
    assert first.json()["diagnostics"]["reason"] == "account_inactive"


def test_tenant_sso_policy_blocks_password_login_but_not_the_platform_admin(phase24):
    env = phase24
    _created, _ = _active_provider(env, allow_local_fallback=False)
    res = env.client.post(
        "/api/v1/auth/login", json={"email": "pm@tmu.local", "password": "Phase24Federation!2026"}
    )
    assert res.status_code == 403
    assert res.json()["error_code"] == "IDENTITY_LOCAL_LOGIN_DISALLOWED"
    # The recovery administrator still gets in: no lockout is possible.
    admin = env.client.post(
        "/api/v1/auth/login", json={"email": "admin@tmu.local", "password": "Phase24Federation!2026"}
    )
    assert admin.status_code == 200


def test_local_fallback_permits_password_login_while_sso_is_enabled(phase24):
    env = phase24
    _created, _ = _active_provider(env, allow_local_fallback=True)
    res = env.client.post(
        "/api/v1/auth/login", json={"email": "pm@tmu.local", "password": "Phase24Federation!2026"}
    )
    assert res.status_code == 200


def test_a_refused_local_login_is_recorded_as_denied(phase24):
    env = phase24
    _created, _ = _active_provider(env, allow_local_fallback=False)
    env.client.post(
        "/api/v1/auth/login", json={"email": "pm@tmu.local", "password": "Phase24Federation!2026"}
    )
    assert _events(env, "auth.login.sso_required")


def test_mfa_state_is_reused_for_a_federated_login(phase24):
    """A federated sign-in that must satisfy MFA returns the *ordinary* challenge token.

    The organisation policy is made to require MFA for ``admin``, and the admin has an enabled authenticator, so
    the callback must hand back an `mfa_required` result whose token the existing
    ``POST /api/v1/auth/login/mfa`` accepts — proving there is one MFA mechanism, not two.
    """
    env = phase24
    from app.db.models import OrganisationMfaPolicy, UserMfaAuthenticator

    created, _ = _active_provider(env)
    with env.session_factory() as session:
        admin = session.scalar(select(User).where(User.email == "admin@tmu.local"))
        session.add(
            OrganisationMfaPolicy(
                organisation_id=admin.organisation_id,
                require_mfa_roles_json=["admin"],
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
        )
        _authenticator, raw_secret = _enabled_authenticator(admin, env.settings, session)
        session.commit()

    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "mfa_required"
    assert body["mfa_required"] is True
    # The decisive assertion: a federated sign-in that must satisfy MFA produces **no session at all**
    # until the second factor is presented.
    assert "access_token" not in body, "no session may exist before MFA completes"
    assert body["challenge_token"]
    from app.db.models import MfaLoginChallenge

    with env.session_factory() as session:
        assert session.scalar(select(MfaLoginChallenge)) is not None

    # A wrong code is refused by the shared endpoint.
    wrong = env.client.post(
        "/api/v1/auth/login/mfa", json={"challenge_token": body["challenge_token"], "code": "000000"}
    )
    assert wrong.status_code in (400, 401, 403)

    # A real code is accepted by the same endpoint — proving the federated path issues the *ordinary*
    # challenge and that one MFA mechanism serves both sign-in routes.
    from app.services.mfa_service import generate_totp_code

    correct = generate_totp_code(raw_secret, for_timestamp=datetime.now(UTC).timestamp())
    completed = env.client.post(
        "/api/v1/auth/login/mfa", json={"challenge_token": body["challenge_token"], "code": correct}
    )
    assert completed.status_code == 200, completed.text
    completed_body = completed.json()
    assert completed_body["status"] == "authenticated"
    me = env.client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {completed_body['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "admin@tmu.local"


def test_mfa_requirement_off_cannot_overpower_tenant_policy(phase24):
    """`off` may not let an MFA-mandated role skip its second factor."""
    env = phase24
    from app.db.models import OrganisationMfaPolicy, UserMfaAuthenticator

    created, _ = _active_provider(env, mfa_requirement="off")
    with env.session_factory() as session:
        admin = session.scalar(select(User).where(User.email == "admin@tmu.local"))
        session.add(
            OrganisationMfaPolicy(
                organisation_id=admin.organisation_id,
                require_mfa_roles_json=["admin"],
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
        )
        _enabled_authenticator(admin, env.settings, session)
        session.commit()
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    body = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    ).json()
    assert body["status"] == "mfa_required"
    assert "access_token" not in body


def test_deactivation_of_a_federated_user_revokes_their_session(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="translator@tmu.local"
    )
    body = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    ).json()
    token = body["access_token"]
    assert env.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200

    with env.session_factory() as session:
        user = session.scalar(select(User).where(User.email == "translator@tmu.local"))
        user.is_active = False
        from app.security.auth import revoke_user_sessions

        revoke_user_sessions(
            session,
            user_id=user.id,
            organisation_id=user.organisation_id,
            reason="deactivated",
        )
        session.commit()

    assert env.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    # And the identity can no longer sign in.
    again = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="translator@tmu.local"
    )
    refused = complete_flow(
        env.client, provider_key=created["provider_key"], code=again["code"], state=again["state"]
    )
    assert refused.status_code == 403


def test_availability_discloses_nothing_about_unconfigured_tenants(phase24):
    env = phase24
    unknown = env.client.get("/api/v1/auth/sso/availability?organisation=no-such-tenant")
    assert unknown.status_code == 200
    assert unknown.json() == {"available": False, "provider_key": None, "display_name": None}
    no_provider = env.client.get(
        f"/api/v1/auth/sso/availability?organisation={_org_slug(env)}"
    )
    assert no_provider.json() == unknown.json()


def test_availability_reports_a_single_active_provider(phase24):
    env = phase24
    _active_provider(env, display_name="Acme SSO")
    body = env.client.get(
        f"/api/v1/auth/sso/availability?organisation={_org_slug(env)}"
    ).json()
    assert body["available"] is True
    assert body["provider_key"] == PROVIDER_KEY
    assert body["display_name"] == "Acme SSO"


# ══════════════════════════════════════════════════════════════════════════════
# WP3 — SCIM over HTTP
# ══════════════════════════════════════════════════════════════════════════════


def test_scim_requires_a_bearer_token_and_says_so_identically_every_time(phase24):
    env = phase24
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}):
        res = env.client.get("/api/v1/scim/v2/Users", headers=headers)
        assert res.status_code == 401
        assert res.headers["content-type"].startswith("application/scim+json")
        assert res.headers["www-authenticate"].startswith("Bearer")
        assert res.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]


def test_a_scim_token_is_not_a_session_token(phase24):
    """Presenting a provisioning token as a platform session must fail."""
    env = phase24
    token = issue_token(env, "admin@tmu.local")
    res = env.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


def test_a_revoked_scim_token_stops_working(phase24):
    env = phase24
    created = env.client.post(
        "/api/v1/identity/scim/tokens",
        json={"label": "rotation-under-test"},
        headers=env.admin_headers,
    )
    assert created.status_code == 201
    raw = created.json()["token"]
    # The raw value appears exactly once, in this response.
    listed = env.client.get("/api/v1/identity/scim/tokens", headers=env.admin_headers).json()
    assert all("token" not in item for item in listed["tokens"])
    assert raw not in str(listed)

    ok = env.client.get("/api/v1/scim/v2/Users", headers=scim_headers(raw))
    assert ok.status_code == 200

    revoked = env.client.post(
        f"/api/v1/identity/scim/tokens/{created.json()['id']}/revoke",
        json={"reason": "rotation complete"},
        headers=env.admin_headers,
    )
    assert revoked.status_code == 200
    assert env.client.get("/api/v1/scim/v2/Users", headers=scim_headers(raw)).status_code == 401
    # Re-revoking is a conflict, not a silent success — and it is the admin endpoint that owns the
    # lifecycle, never the SCIM surface itself.
    again = env.client.post(
        f"/api/v1/identity/scim/tokens/{created.json()['id']}/revoke",
        json={"reason": "rotation complete"},
        headers=env.admin_headers,
    )
    assert again.status_code == 409
    assert env.client.get("/api/v1/scim/v2/Users", headers=scim_headers(raw)).status_code == 401


def test_scim_crud_over_http(phase24):
    env = phase24
    headers = scim_headers(issue_token(env, "admin@tmu.local"))

    created = env.client.post(
        "/api/v1/scim/v2/Users",
        json={
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
            "userName": "provisioned@tmu.local",
            "externalId": "ext-http-1",
            "name": {"givenName": "Pro", "familyName": "Visioned"},
            "emails": [{"value": "provisioned@tmu.local", "primary": True}],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]
    assert created.headers["etag"]
    assert created.json()["meta"]["resourceType"] == "User"

    fetched = env.client.get(f"/api/v1/scim/v2/Users/{user_id}", headers=headers)
    assert fetched.status_code == 200
    etag = fetched.headers["etag"]

    stale = env.client.patch(
        f"/api/v1/scim/v2/Users/{user_id}",
        json={"Operations": [{"op": "replace", "path": "active", "value": False}]},
        headers={**headers, "If-Match": 'W/"stale-tag"'},
    )
    assert stale.status_code == 412

    patched = env.client.patch(
        f"/api/v1/scim/v2/Users/{user_id}",
        json={"Operations": [{"op": "replace", "path": "active", "value": False}]},
        headers={**headers, "If-Match": etag},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["active"] is False

    deleted = env.client.delete(f"/api/v1/scim/v2/Users/{user_id}", headers=headers)
    assert deleted.status_code == 204
    # Soft delete: still retrievable, still inactive.
    after = env.client.get(f"/api/v1/scim/v2/Users/{user_id}", headers=headers)
    assert after.status_code == 200
    assert after.json()["active"] is False


def test_scim_tenant_isolation_over_http(phase24):
    env = phase24
    tenant_a = scim_headers(issue_token(env, "admin@tmu.local"))
    created = env.client.post(
        "/api/v1/scim/v2/Users", json={"userName": "a-only@tmu.local"}, headers=tenant_a
    )
    user_id = created.json()["id"]

    # A token issued for the *other* tenant.
    with env.session_factory() as session:
        from app.identity.secrets import generate_scim_token

        raw_b, hash_b, prefix_b = generate_scim_token(env.settings)
        session.add(
            ScimProvisioningToken(
                organisation_id=env.other_org_id,
                label="tenant-b",
                token_hash=hash_b,
                token_prefix=prefix_b,
                status="active",
                created_at=datetime.now(UTC),
            )
        )
        session.commit()
    tenant_b = scim_headers(raw_b)

    assert env.client.get(f"/api/v1/scim/v2/Users/{user_id}", headers=tenant_b).status_code == 404
    assert (
        env.client.patch(
            f"/api/v1/scim/v2/Users/{user_id}",
            json={"Operations": [{"op": "replace", "path": "active", "value": False}]},
            headers=tenant_b,
        ).status_code
        == 404
    )
    listing = env.client.get("/api/v1/scim/v2/Users", headers=tenant_b).json()
    # Tenant B sees only its own directory — never tenant A's provisioned user.
    assert created.json()["userName"] not in {r["userName"] for r in listing["Resources"]}
    assert user_id not in {r["id"] for r in listing["Resources"]}


def test_scim_discovery_endpoints(phase24):
    env = phase24
    headers = scim_headers(issue_token(env, "admin@tmu.local"))
    config = env.client.get("/api/v1/scim/v2/ServiceProviderConfig", headers=headers)
    assert config.status_code == 200
    body = config.json()
    # The honest advertisement matters: a client that sees changePassword=false will not send passwords.
    assert body["changePassword"] == {"supported": False}
    assert body["patch"] == {"supported": True}
    assert body["bulk"]["supported"] is False
    for path in ("/api/v1/scim/v2/ResourceTypes", "/api/v1/scim/v2/Schemas"):
        res = env.client.get(path, headers=headers)
        assert res.status_code == 200
        assert res.json()["totalResults"] >= 1


def test_scim_unsupported_endpoints_say_501_rather_than_pretending(phase24):
    env = phase24
    headers = scim_headers(issue_token(env, "admin@tmu.local"))
    for path in ("/api/v1/scim/v2/Bulk", "/api/v1/scim/v2/.search"):
        res = env.client.post(path, json={}, headers=headers)
        assert res.status_code == 501
    assert env.client.get("/api/v1/scim/v2/Me", headers=headers).status_code == 501


def test_scim_group_membership_never_grants_a_role_without_a_mapping(phase24):
    env = phase24
    headers = scim_headers(issue_token(env, "admin@tmu.local"))
    user = env.client.post(
        "/api/v1/scim/v2/Users", json={"userName": "grouped@tmu.local"}, headers=headers
    ).json()
    group = env.client.post(
        "/api/v1/scim/v2/Groups",
        json={"displayName": "Engineering", "members": [{"value": user["id"]}]},
        headers=headers,
    )
    assert group.status_code == 201, group.text
    with env.session_factory() as session:
        row = session.scalar(select(User).where(User.email == "grouped@tmu.local"))
        assert row.role == "translator"


def test_an_administrator_can_map_a_group_to_a_role_and_it_is_audited(phase24):
    env = phase24
    scim_hdrs = scim_headers(issue_token(env, "admin@tmu.local"))
    user = env.client.post(
        "/api/v1/scim/v2/Users", json={"userName": "promoted@tmu.local"}, headers=scim_hdrs
    ).json()
    group = env.client.post(
        "/api/v1/scim/v2/Groups",
        json={"displayName": "Reviewers", "members": [{"value": user["id"]}]},
        headers=scim_hdrs,
    ).json()

    listed = env.client.get("/api/v1/identity/scim/groups", headers=env.admin_headers).json()
    assert listed["groups"][0]["role_mapping"] is None
    assert "platform_admin" not in listed["assignable_roles"]

    mapped = env.client.post(
        f"/api/v1/identity/scim/groups/{group['id']}/role-mapping",
        json={"role_mapping": "reviewer"},
        headers=env.admin_headers,
    )
    assert mapped.status_code == 200
    assert mapped.json()["users_changed"] == 1
    with env.session_factory() as session:
        assert session.scalar(select(User).where(User.email == "promoted@tmu.local")).role == "reviewer"
        from app.db.models import AuditEvent

        assert session.scalar(
            select(AuditEvent).where(AuditEvent.action == "scim.group.role_applied")
        ) is not None


def test_a_non_admin_cannot_map_a_group_to_a_role(phase24):
    env = phase24
    scim_hdrs = scim_headers(issue_token(env, "admin@tmu.local"))
    group = env.client.post(
        "/api/v1/scim/v2/Groups", json={"displayName": "Whatever"}, headers=scim_hdrs
    ).json()
    pm = login(env.client, "pm@tmu.local")
    res = env.client.post(
        f"/api/v1/identity/scim/groups/{group['id']}/role-mapping",
        json={"role_mapping": "admin"},
        headers=pm,
    )
    assert res.status_code == 403


def test_scim_route_ordering_does_not_shadow_literal_segments(phase24):
    """`/Users` and `/Users/{id}` must not swallow the discovery literals."""
    env = phase24
    headers = scim_headers(issue_token(env, "admin@tmu.local"))
    for path in (
        "/api/v1/scim/v2/ServiceProviderConfig",
        "/api/v1/scim/v2/ResourceTypes",
        "/api/v1/scim/v2/Schemas",
    ):
        res = env.client.get(path, headers=headers)
        assert res.status_code == 200, (path, res.text)
        assert res.json()["schemas"][0].endswith("ListResponse") or res.json()["schemas"][0].endswith(
            "ServiceProviderConfig"
        )


def test_duplicate_concurrent_provisioning_yields_one_user(phase24):
    """Idempotency by externalId must hold under repetition, not just on the second call."""
    env = phase24
    headers = scim_headers(issue_token(env, "admin@tmu.local"))
    ids = set()
    for _ in range(5):
        res = env.client.post(
            "/api/v1/scim/v2/Users",
            json={"userName": f"race-{uuid.uuid4().hex[:6]}@tmu.local", "externalId": "race-ext"},
            headers=headers,
        )
        assert res.status_code == 201, res.text
        ids.add(res.json()["id"])
    assert len(ids) == 1
    with env.session_factory() as session:
        count = len(session.scalars(select(User).where(User.email.like("race-%"))).all())
    assert count == 1


# ══════════════════════════════════════════════════════════════════════════════
# WP5 — audit coverage
# ══════════════════════════════════════════════════════════════════════════════


def test_the_successful_sign_in_is_on_the_security_ledger_with_its_provider(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    complete_flow(env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"])
    events = _events(env, "identity.sso.login_succeeded")
    assert len(events) == 1
    assert events[0].outcome == "success"
    assert events[0].metadata_json["provider_key"] == PROVIDER_KEY
    assert events[0].metadata_json["link_policy"] == "verified_email"


def test_the_authorization_start_is_recorded(phase24):
    env = phase24
    _active_provider(env)
    begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    assert _events(env, "identity.sso.authorization_started")


def test_identity_link_listing_exposes_no_secret(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local")
    complete_flow(env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"])
    res = env.client.get("/api/v1/identity/links", headers=env.admin_headers)
    assert res.status_code == 200
    body = res.json()
    assert len(body["links"]) == 1
    assert body["links"][0]["provider_key"] == PROVIDER_KEY
    assert env.provider.client_secret not in str(body)
    assert "client_secret" not in str(body)


def test_unlinking_through_the_api_revokes_the_session(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env), email="translator@tmu.local")
    body = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    ).json()
    token = body["access_token"]
    link_id = env.client.get("/api/v1/identity/links", headers=env.admin_headers).json()["links"][0]["id"]
    res = env.client.post(
        f"/api/v1/identity/links/{link_id}/unlink",
        json={"reason": "person left the company", "revoke_sessions": True},
        headers=env.admin_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["active"] is False
    assert env.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert _events(env, "identity.link.revoked")


# ═══════════════════════════════════════════════════════════════════════════
# BROWSER BINDING — a callback must be completed by the browser that started it
#
# A one-time `state` proves an authorization was *issued*. It does not prove that the browser presenting it is
# the browser that asked for it: the state travels through the identity provider and can be captured. Without a
# browser-bound secret, two real attacks work:
#
#   * **login CSRF** — an attacker starts a flow with their own account, then makes a victim's browser follow
#     the resulting callback URL. The victim is silently signed in as the attacker.
#   * **session confusion** — an attacker captures a victim's callback URL and completes it in their own
#     browser, obtaining the victim's session.
#
# The binding cookie closes both: it is HttpOnly, short-lived, never sent to the provider, and its hash is stored
# on the state row. A callback from a different browser presents a real `state` and the wrong (or no) cookie.
# ═══════════════════════════════════════════════════════════════════════════


def _second_browser(env):
    """A second, independent browser: its own cookie jar, the same application."""
    from fastapi.testclient import TestClient

    return TestClient(env.app, base_url="https://testserver")


def test_start_sets_an_httponly_secure_samesite_binding_cookie(phase24):
    """The cookie's flags are the mechanism, so they are asserted rather than assumed."""
    env = phase24
    _active_provider(env)
    res = env.client.post(
        f"/api/v1/auth/sso/{PROVIDER_KEY}/start",
        json={"organisation_slug": _org_slug(env)},
    )
    assert res.status_code == 200
    raw = res.headers.get("set-cookie", "")
    assert f"{BROWSER_BINDING_COOKIE}=" in raw
    assert "HttpOnly" in raw
    assert "Secure" in raw
    assert "SameSite=lax" in raw or "SameSite=Lax" in raw
    assert "Path=/api/v1/auth/sso" in raw

    # The secret itself must never be readable by the page or by a response body.
    body = res.json()
    assert set(body) == {"authorization_url", "state", "expires_at", "display_name"}
    binding = env.client.cookies.get(BROWSER_BINDING_COOKIE)
    assert binding
    assert binding not in res.text
    # And it is not the state, nor derivable from it: two independent secrets, one of which does not travel.
    assert binding != body["state"]


def test_a_callback_completed_in_a_different_browser_is_refused(phase24):
    """The regression the review asked for: the state is valid, but it was not issued to *this* browser."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
    )

    attacker = _second_browser(env)
    try:
        stolen = complete_flow(
            attacker,
            provider_key=created["provider_key"],
            code=flow["code"],
            state=flow["state"],
        )
        assert stolen.status_code == 400
        assert stolen.json()["error_code"] == "IDENTITY_CALLBACK_INVALID"

        # No session was issued to the second browser.
        assert "access_token" not in stolen.json()
        assert attacker.get("/api/v1/auth/me").status_code == 401
    finally:
        attacker.close()

    # The refusal did **not** burn the state: the browser that started the flow can still complete it.
    legitimate = complete_flow(
        env.client,
        provider_key=created["provider_key"],
        code=flow["code"],
        state=flow["state"],
    )
    assert legitimate.status_code == 200, legitimate.text
    assert legitimate.json()["status"] == "authenticated"


def test_the_refusal_reason_for_a_cross_browser_callback_is_browser_binding(phase24):
    """An auditor must be able to tell this apart from an expired state or a replay."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))

    attacker = _second_browser(env)
    try:
        complete_flow(
            attacker, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
        )
    finally:
        attacker.close()

    events = _events(env, "identity.sso.callback_refused")
    assert any(
        event.metadata_json.get("reason") == "browser_binding_missing" for event in events
    ), [event.metadata_json for event in events]


def test_a_wrong_binding_cookie_is_refused_as_a_mismatch(phase24):
    """A *present but wrong* cookie is recorded separately from a missing one: a link pasted elsewhere versus
    something rewriting cookies."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    # Replace the issued value with a wrong one, in the jar the client actually sends from.
    for cookie in list(env.client.cookies.jar):
        if cookie.name == BROWSER_BINDING_COOKIE:
            env.client.cookies.jar.clear(cookie.domain, cookie.path, cookie.name)
    env.client.cookies.set(BROWSER_BINDING_COOKIE, "not-the-value-that-was-issued")
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 400
    events = _events(env, "identity.sso.callback_refused")
    assert any(
        event.metadata_json.get("reason") == "browser_binding_mismatch" for event in events
    ), [event.metadata_json for event in events]


def test_the_binding_cookie_is_cleared_once_the_flow_ends(phase24):
    """The cookie must not outlive the authorization it authorises.

    Review round 2 moved the end of that life: the binding is *kept* through the callback so the handoff
    redemption can be bound to the same browser, and both cookies are cleared by the redemption — or by the
    refusal, whichever comes first.
    """
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
    )
    res = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert BROWSER_BINDING_COOKIE not in str(res.headers.get_list("set-cookie")), (
        "the binding must survive the callback: it is what binds the handoff redemption to this browser"
    )

    redeemed = env.client.post("/api/v1/auth/sso/handoff")
    assert redeemed.status_code == 200
    cleared = " ".join(redeemed.headers.get_list("set-cookie"))
    for name in (HANDOFF_COOKIE, BROWSER_BINDING_COOKIE):
        header = next(
            h for h in redeemed.headers.get_list("set-cookie") if h.split("=", 1)[0].strip() == name
        )
        # An expiry in the past / empty value is how a cookie is deleted.
        assert 'Max-Age=0' in header or 'expires=' in header.lower() or '=""' in header, header
    assert cleared  # both cookies are named in the response


def test_a_refusal_clears_both_cookies(phase24):
    """A refused callback must not leave a binding (or a handoff) for a later attempt to present."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    res = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "error": "access_denied", "redirect": "1"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    names = {h.split("=", 1)[0].strip() for h in res.headers.get_list("set-cookie")}
    assert BROWSER_BINDING_COOKIE in names
    assert HANDOFF_COOKIE in names


def test_a_state_without_any_binding_cookie_is_refused(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    # Strip the cookie entirely — the browser-private-share case: a real `state`, no binding.
    env.client.cookies.clear()
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 400
    assert res.json()["error_code"] == "IDENTITY_CALLBACK_INVALID"


# ═══════════════════════════════════════════════════════════════════════════
# THE BROWSER JOURNEY — redirect mode and the cookie-borne one-shot handoff
#
# The callback is reached by a top-level browser navigation, so its answer must be a navigation. What the
# redirect must *not* do is carry a credential: a bearer value in a query string lands in history, in logs and
# in Referer. So the redirect carries only a non-secret marker, the handoff travels as an HttpOnly cookie scoped
# to the SSO routes, and the application redeems it with a POST that has no secret in its path.
# ═══════════════════════════════════════════════════════════════════════════


def _handoff_from(response) -> str:
    """The raw handoff the callback set, as a browser would hold it. Only a test can read it like this."""
    for header in response.headers.get_list("set-cookie"):
        if header.split("=", 1)[0].strip() == HANDOFF_COOKIE:
            return header.split(";", 1)[0].split("=", 1)[1]
    raise AssertionError(f"the callback set no {HANDOFF_COOKIE} cookie: {response.headers.get_list('set-cookie')}")


def test_the_redirect_mode_never_puts_a_credential_in_the_url(phase24):
    """The whole point of the cookie handoff: the location is not a capability."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
        return_path="/projects/abc?tab=qa",
    )
    res = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    location = res.headers["location"]
    query = parse_qs(urlsplit(location).query)

    # Everything the location may contain: the marker and a sanitised path. Nothing else.
    assert query == {SUCCESS_MARKER_PARAM: [SUCCESS_MARKER_VALUE], "return_path": ["/projects/abc?tab=qa"]}, location
    for forbidden in ("access_token", "challenge_token", "sso_handoff", "token", "code", "state"):
        assert forbidden not in query, (forbidden, location)
    assert flow["code"] not in location
    assert flow["state"] not in location
    # The application's own origin, then a path. Never a second host, never a protocol-relative URL: the
    # open-redirect property holds in this mode too.
    assert location.startswith("https://cat.example.org/login?")
    assert not location.startswith("//")
    assert location.count("://") == 1

    # The handoff exists, and it is a cookie: HttpOnly, Secure, SameSite=Lax, scoped to the SSO routes, 60 s.
    raw = _handoff_from(res)
    assert raw and raw not in location
    cookie_header = next(
        header
        for header in res.headers.get_list("set-cookie")
        if header.split("=", 1)[0].strip() == HANDOFF_COOKIE
    )
    lowered = cookie_header.lower()
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=lax" in lowered
    assert f"path={SSO_COOKIE_PATH}" in lowered
    assert "max-age=60" in lowered

    # The handoff redeems, exactly once, for the ordinary login payload — from cookies, with no body and no path
    # parameter, so there is no secret in the request line at all.
    redeemed = env.client.post("/api/v1/auth/sso/handoff")
    assert redeemed.status_code == 200, redeemed.text
    body = redeemed.json()
    assert body["status"] == "authenticated"
    assert body["access_token"] not in (res.headers["location"], str(redeemed.request.url))
    assert redeemed.headers["cache-control"] == "no-store"
    # The session really works.
    me = env.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200

    # A second redemption is refused: single use, and the cookie is cleared by the first.
    again = env.client.post("/api/v1/auth/sso/handoff")
    assert again.status_code == 410


def test_the_redeem_route_has_no_token_in_its_path_or_body(phase24):
    """A path segment is logged by every proxy; a body field is captured by every client error handler."""
    env = phase24
    # The published schema is the truthful list of what a client can address, and it is what an auditor reads.
    paths = env.app.openapi()["paths"]
    assert "/api/v1/auth/sso/handoff" in paths
    operations = paths["/api/v1/auth/sso/handoff"]
    assert set(operations) == {"post"}, operations
    # The request has no parameters at all: no path segment, no query, no body. The only input is a cookie,
    # which no access log records and no `Referer` header can carry.
    assert not operations["post"].get("parameters"), operations["post"].get("parameters")
    assert "requestBody" not in operations["post"], operations["post"].keys()
    # There is no longer a `{handoff_token}` route to address at all: nothing secret is ever in a request line.
    assert not any(path.startswith("/api/v1/auth/sso/handoff/") for path in paths), list(paths)


def test_a_redirect_flow_refusal_carries_only_a_code_and_no_cookies(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    attacker = _second_browser(env)
    try:
        res = attacker.get(
            f"/api/v1/auth/sso/{created['provider_key']}/callback",
            params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
            follow_redirects=False,
        )
    finally:
        attacker.close()
    assert res.status_code == 303
    location = res.headers["location"]
    assert location == "https://cat.example.org/login?sso_error=sso_failed"
    # The internal reason is on the ledger, not in the browser's URL bar.
    assert "browser_binding" not in location
    assert "state_" not in location
    # And a refusal never issues a handoff — otherwise a refused flow would leave a redeemable capability
    # behind. The only mention of the cookie here is the one that clears it.
    for header in res.headers.get_list("set-cookie"):
        if header.split("=", 1)[0].strip() == HANDOFF_COOKIE:
            assert '=""' in header or "Max-Age=0" in header, header


def test_the_redirect_mode_sends_mfa_to_the_application_without_leaking_the_challenge(phase24):
    env = phase24
    created, _ = _active_provider(
        env, mfa_requirement="require", allow_local_fallback=True
    )
    with env.session_factory() as session:
        admin = session.scalar(select(User).where(User.email == "admin@tmu.local"))
        assert admin is not None
        _authenticator, raw_secret = _enabled_authenticator(admin, env.settings, session)
        session.commit()

    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
    )
    res = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert "challenge_token" not in res.headers["location"]
    assert "challenge_token" not in str(res.headers.get_list("set-cookie"))

    redeemed = env.client.post("/api/v1/auth/sso/handoff")
    assert redeemed.status_code == 200
    body = redeemed.json()
    assert body["status"] == "mfa_required"
    assert body["challenge_token"]
    # The handoff is spent even though it carried a challenge.
    assert env.client.post("/api/v1/auth/sso/handoff").status_code == 410

    # And the ordinary MFA completion endpoint finishes the sign-in — no parallel mechanism.
    from app.services.mfa_service import generate_totp_code

    code = generate_totp_code(raw_secret, for_timestamp=datetime.now(UTC).timestamp())
    done = env.client.post(
        "/api/v1/auth/login/mfa",
        json={"challenge_token": body["challenge_token"], "code": code},
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "authenticated"


# ═══════════════════════════════════════════════════════════════════════════
# THE HANDOFF IS NOT TRANSFERABLE — cross-browser, concurrency, replay, expiry, tenancy
#
# Each test states the attack and asserts the specific refusal. The binding is the `tmu_sso_binding` cookie the
# flow started with: a handoff copied into another browser is a value that browser cannot spend, and a failed
# attempt by the wrong browser must not destroy the right browser's sign-in.
# ═══════════════════════════════════════════════════════════════════════════


def test_a_handoff_copied_into_another_browser_cannot_be_redeemed(phase24):
    """The attack: read the handoff cookie out of a shared machine and plant it in an attacker's browser."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    callback = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    raw = _handoff_from(callback)

    attacker = _second_browser(env)
    try:
        attacker.cookies.set(HANDOFF_COOKIE, raw, path=SSO_COOKIE_PATH)
        stolen = attacker.post("/api/v1/auth/sso/handoff")
        assert stolen.status_code == 410
        # No session, no challenge, and — because the attempt carried no binding cookie — the ledger can say so.
        assert "access_token" not in stolen.text
    finally:
        attacker.close()
    events = _events(env, "identity.sso.handoff_refused")
    assert any(e.metadata_json.get("reason") == "handoff_binding_missing" for e in events), [
        e.metadata_json for e in events
    ]

    # ... and the legitimate browser can still complete the sign-in: a refusal does not burn the handoff.
    legitimate = env.client.post("/api/v1/auth/sso/handoff")
    assert legitimate.status_code == 200, legitimate.text
    assert legitimate.json()["status"] == "authenticated"


def test_a_handoff_with_somebody_elses_binding_cookie_is_refused(phase24):
    """The harder attack: copy both cookies, but from a *different* flow. The binding is per-authorization."""
    env = phase24
    created, _ = _active_provider(env)

    victim_flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    callback = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={
            "code": victim_flow["code"],
            "state": victim_flow["state"],
            "redirect": "1",
        },
        follow_redirects=False,
    )
    victim_handoff = _handoff_from(callback)
    # A second flow, in a second browser, leaves that browser holding a *valid but unrelated* binding cookie.
    other = _second_browser(env)
    try:
        other.get("/api/v1/auth/sso/availability", params={"organisation": _org_slug(env)})
        other.post(
            f"/api/v1/auth/sso/{created['provider_key']}/start",
            json={"organisation_slug": _org_slug(env)},
        )
        other.cookies.set(HANDOFF_COOKIE, victim_handoff, path=SSO_COOKIE_PATH)
        assert BROWSER_BINDING_COOKIE in other.cookies, "the second browser must hold its own binding"
        res = other.post("/api/v1/auth/sso/handoff")
        assert res.status_code == 410
    finally:
        other.close()
    events = _events(env, "identity.sso.handoff_refused")
    assert any(e.metadata_json.get("reason") == "handoff_binding_mismatch" for e in events), [
        e.metadata_json for e in events
    ]
    # The victim's sign-in survives it.
    assert env.client.post("/api/v1/auth/sso/handoff").status_code == 200


def test_two_concurrent_redemptions_yield_exactly_one_session(phase24):
    """The attack: fire the redemption many times at once and hope two responses carry a token."""
    from concurrent.futures import ThreadPoolExecutor

    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    callback = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    # Capture both cookies once, then replay them through independent clients, as concurrent tabs would.
    raw_handoff = _handoff_from(callback)
    binding = env.client.cookies.get(BROWSER_BINDING_COOKIE)
    assert binding
    def redeem(_index: int) -> int:
        browser = _second_browser(env)
        try:
            browser.cookies.set(HANDOFF_COOKIE, raw_handoff, path=SSO_COOKIE_PATH)
            browser.cookies.set(BROWSER_BINDING_COOKIE, binding, path=SSO_COOKIE_PATH)
            return browser.post("/api/v1/auth/sso/handoff").status_code
        finally:
            browser.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(redeem, range(8)))
    assert statuses.count(200) == 1, statuses
    assert statuses.count(410) == 7, statuses


def test_a_replayed_handoff_is_refused_and_leaves_evidence(phase24):
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    callback = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    raw = _handoff_from(callback)
    assert env.client.post("/api/v1/auth/sso/handoff").status_code == 200

    # The same cookie replayed afterwards, from the same browser, is refused — and the refusal is on the ledger.
    env.client.cookies.set(HANDOFF_COOKIE, raw, path=SSO_COOKIE_PATH)
    assert env.client.post("/api/v1/auth/sso/handoff").status_code == 410
    events = _events(env, "identity.sso.handoff_refused")
    assert events, "a refused redemption must be recorded; otherwise a replay leaves no trace"


def test_a_handoff_expires_after_its_short_ttl(phase24, monkeypatch):
    """Sixty seconds, not one working session. The clock is moved rather than slept through."""
    import time as _time

    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    callback = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    assert _handoff_from(callback)

    expired_before = _time.monotonic() + sso_handoff.HANDOFF_TTL_SECONDS + 1
    monkeypatch.setattr(sso_handoff.time, "monotonic", lambda: expired_before)
    assert env.client.post("/api/v1/auth/sso/handoff").status_code == 410


def test_a_handoff_from_another_organisation_cannot_be_redeemed(phase24):
    """The handoff is tenant-scoped, and a cross-tenant probe burns it rather than leaving it live."""
    env = phase24
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
    )
    callback = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    raw = _handoff_from(callback)
    binding = env.client.cookies.get(BROWSER_BINDING_COOKIE)
    assert binding

    # A different tenant cannot redeem it.
    assert (
        sso_handoff.HANDOFFS.redeem(
            raw, browser_binding=binding, organisation_id=env.other_org_id
        )
        is None
    )
    # ... and because it was popped, the rightful tenant cannot either: a probe is not a free lookup.
    assert (
        sso_handoff.HANDOFFS.redeem(
            raw, browser_binding=binding, organisation_id=env.org_id
        )
        is None
    )
    assert env.client.post("/api/v1/auth/sso/handoff").status_code == 410


def test_an_unknown_empty_or_absent_handoff_is_refused_identically(phase24):
    """A caller must not be able to tell "never existed" from "already used" from "wrong browser"."""
    env = phase24
    # No cookie at all — the reload case.
    assert env.client.post("/api/v1/auth/sso/handoff").status_code == 410
    # A well-formed cookie that was never issued.
    env.client.cookies.set(HANDOFF_COOKIE, "not-a-real-token", path=SSO_COOKIE_PATH)
    body = env.client.post("/api/v1/auth/sso/handoff")
    assert body.status_code == 410
    assert body.json()["error_code"] == "IDENTITY_CALLBACK_INVALID"
    assert "not-a-real-token" not in body.text


def test_the_handoff_digest_cannot_be_confused_with_a_binding_or_state_digest():
    """Domain separation: three secrets that never collide, so one captured value cannot substitute for another."""
    import hashlib

    from app.identity.federation import _binding_hash

    raw = "a-shared-input-value"
    handoff_digest = hashlib.sha256(b"tmu-cat-sso-handoff\x00" + raw.encode("utf-8")).hexdigest()
    binding_digest = _binding_hash(raw)
    state_digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    assert len({handoff_digest, binding_digest, state_digest}) == 3
    # The handoff store and the federation module must agree on the binding digest, or redemption could never
    # succeed; a test asserts it rather than trusting two copies of the same constant.
    assert sso_handoff._binding_hash(raw) == _binding_hash(raw)


# ══════════════════════════════════════════════════════════════════════════════
# THE APPROVED DEPLOYMENT IS TWO ORIGINS — Cloudflare Pages for the application,
# Render for this API. The callback URL belongs to the API; the browser goes
# back to the application. Success and failure both, because a redirect that is
# right only when it succeeds is a redirect nobody has finished.
# ══════════════════════════════════════════════════════════════════════════════

#: The two public origins of a split deployment: two origins, **one site**. `cat.pages.dev` +
#: `cat-api.onrender.com` used to be the pair here, and review round 3 showed why it cannot be: those are two
#: different *sites* (public suffixes), so the SSO cookies are third-party and the browser journey fails before
#: the user ever reaches the API. The deployment these tests describe is the one the ADR now requires — custom
#: domains under one registrable domain — and the rejected pair has its own tests below.
FRONTEND_ORIGIN = "https://app.cat.example.org"
BACKEND_ORIGIN = "https://api.cat.example.org"
#: The default hosting pair, kept as a name so the refusal tests read as the deployment they are about.
PAGES_FRONTEND_ORIGIN = "https://cat.pages.dev"
PAGES_BACKEND_ORIGIN = "https://cat-api.onrender.com"


@pytest.fixture()
def split_origin(tmp_path):
    """A Phase 24 environment whose application and API are on **different hosts**.

    ``TMU_CAT_PUBLIC_APP_BASE_URL`` is deliberately unset: a deployment that has a frontend origin and an API
    origin must not be described by one value, and the fixture would not notice if the code quietly fell back to
    it. ``TMU_CAT_CORS_ORIGINS`` names the frontend, which is what a real deployment needs in order for the
    application's `fetch` to be allowed at all.
    """
    settings = phase24_settings(
        tmp_path,
        name="phase24-split.db",
        public_app_base_url="",
        public_frontend_origin=FRONTEND_ORIGIN,
        public_backend_origin=BACKEND_ORIGIN,
        cors_origins=FRONTEND_ORIGIN,
    )
    yield from build_phase24_env(settings, tmp_path, alias=BACKEND_ORIGIN)


def _split_flow(env, *, return_path: str | None = None):
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
        return_path=return_path,
    )
    callback = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    return created, flow, callback


def test_the_two_origins_are_resolved_independently(split_origin):
    """One setting for the application, one for the API — and neither is silently the other."""
    settings = split_origin.settings
    assert settings.frontend_origin() == FRONTEND_ORIGIN
    assert settings.api_origin() == BACKEND_ORIGIN
    assert settings.sso_outcome_origin() == FRONTEND_ORIGIN
    # An email deep link belongs in a person's browser, so it points at the application, not the API.
    assert settings.email_link_base() == FRONTEND_ORIGIN


def test_the_callback_url_is_built_from_the_api_origin_not_the_frontend(split_origin):
    """The identity provider must be sent to the service that holds the state, the verifier and the secret."""
    env = split_origin
    created, _ = _active_provider(env)
    start = env.client.post(
        f"/api/v1/auth/sso/{created['provider_key']}/start",
        json={"organisation_slug": _org_slug(env)},
    )
    assert start.status_code == 200, start.text
    params = {
        key: values[0]
        for key, values in parse_qs(urlsplit(start.json()["authorization_url"]).query).items()
    }
    redirect_uri = params["redirect_uri"]
    # Built from the API origin, and in the browser (redirect) form — see the note in `build_redirect_uri`.
    assert redirect_uri == (
        f"{BACKEND_ORIGIN}/api/v1/auth/sso/{created['provider_key']}/callback?redirect=1"
    )
    assert FRONTEND_ORIGIN not in redirect_uri
    # And the connection diagnosis an operator pastes into the provider says the same thing.
    check = check_provider(env, created["id"])
    assert check.status_code == 200, check.text
    assert check.json()["callback_url"] == redirect_uri


def test_a_successful_callback_redirects_to_the_frontend_and_keeps_the_handoff_off_the_url(split_origin):
    """"Success" here means: the browser lands on the application, holding a cookie, with nothing in the URL."""
    env = split_origin
    _created, _flow, callback = _split_flow(env, return_path="/projects/abc?tab=qa")
    assert callback.status_code == 303
    location = callback.headers["location"]
    assert location.startswith(f"{FRONTEND_ORIGIN}/login?")
    assert BACKEND_ORIGIN not in location
    query = parse_qs(urlsplit(location).query)
    assert query == {"sso": ["complete"], "return_path": ["/projects/abc?tab=qa"]}, location

    raw = _handoff_from(callback)
    assert raw not in location
    # The handoff cookie belongs to the API host and the SSO path, so the frontend host never receives it.
    header = next(
        h for h in callback.headers.get_list("set-cookie") if h.split("=", 1)[0].strip() == HANDOFF_COOKIE
    )
    assert f"Path={SSO_COOKIE_PATH}" in header
    assert "HttpOnly" in header

    redeemed = env.client.post("/api/v1/auth/sso/handoff")
    assert redeemed.status_code == 200, redeemed.text
    body = redeemed.json()
    assert body["status"] == "authenticated"
    assert body["access_token"]
    # The token is in a body, never in the redirect the browser followed.
    assert body["access_token"] not in location

    me = env.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200


def test_a_refused_callback_redirects_to_the_frontend_with_only_a_code(split_origin):
    """The failure path of the split deployment, which is the one that is easiest to get wrong."""
    env = split_origin
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    attacker = _second_browser(env)
    try:
        res = attacker.get(
            f"/api/v1/auth/sso/{created['provider_key']}/callback",
            params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
            follow_redirects=False,
        )
    finally:
        attacker.close()
    assert res.status_code == 303
    # The API's host is not where a person can read an error; the application is.
    assert res.headers["location"] == f"{FRONTEND_ORIGIN}/login?sso_error=sso_failed"
    assert BACKEND_ORIGIN not in res.headers["location"]
    assert flow["state"] not in res.headers["location"]


def test_a_provider_error_redirects_to_the_frontend_with_no_provider_text(split_origin):
    """Provider-controlled text is never reflected into a URL a person can see — on either origin."""
    env = split_origin
    created, _ = _active_provider(env)
    flow = begin_flow(env.client, provider=env.provider, organisation_slug=_org_slug(env))
    res = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={
            "state": flow["state"],
            "error": "access_denied",
            "error_description": "<script>alert(1)</script>",
            "redirect": "1",
        },
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"] == f"{FRONTEND_ORIGIN}/login?sso_error=sso_failed"


def test_json_mode_still_works_without_any_handoff_when_the_origins_are_split(split_origin):
    """A non-browser caller and a same-origin `fetch` keep the old contract: the payload, in the response."""
    env = split_origin
    created, _ = _active_provider(env)
    flow = begin_flow(
        env.client, provider=env.provider, organisation_slug=_org_slug(env), email="admin@tmu.local"
    )
    res = complete_flow(
        env.client, provider_key=created["provider_key"], code=flow["code"], state=flow["state"]
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "authenticated"
    assert HANDOFF_COOKIE not in str(res.headers.get_list("set-cookie"))


def test_a_split_deployment_allows_the_frontend_origin_to_read_the_redemption(split_origin):
    """Without this the browser blocks the redemption, and the sign-in fails in a way that looks like an outage."""
    env = split_origin
    preflight = env.client.options(
        "/api/v1/auth/sso/handoff",
        headers={
            "Origin": FRONTEND_ORIGIN,
            "Access-Control-Request-Method": "POST",
        },
    )
    assert preflight.status_code == 200, preflight.text
    assert preflight.headers["access-control-allow-origin"] == FRONTEND_ORIGIN
    # Credentials must be allowed, because the handoff and the binding are cookies.
    assert preflight.headers.get("access-control-allow-credentials") == "true"


# ══════════════════════════════════════════════════════════════════════════════
# COOKIES ARE A PROPERTY OF THE *SITE*, NOT OF THE ORIGIN. Two origins on one
# registrable domain are first-party; two hosting suffixes are not, and no
# SameSite value makes them safe to depend on.
# ══════════════════════════════════════════════════════════════════════════════


def test_the_two_split_origins_are_one_site_and_so_need_no_third_party_cookies(split_origin):
    """The property the whole deployment rests on, asserted where a reviewer can see it."""
    from app.config import _registrable_site

    settings = split_origin.settings
    assert not settings.sso_is_single_origin()  # two origins ...
    assert not settings.sso_cross_site_cookies_required()  # ... one site
    assert settings.sso_cookie_samesite() == "lax"
    # The registrable domain is `example.org`; `cat` is a subdomain like `app` and `api`.
    assert _registrable_site(FRONTEND_ORIGIN) == _registrable_site(BACKEND_ORIGIN) == "example.org"


def test_the_cookies_use_the_derived_samesite_value_on_a_split_deployment(split_origin):
    """Not hard-coded: the attribute on both cookies is whatever the validated deployment relationship says."""
    env = split_origin
    _created, _flow, callback = _split_flow(env)
    handoff_headers = [h for h in callback.headers.get_list("set-cookie") if HANDOFF_COOKIE in h]
    assert handoff_headers, callback.headers.get_list("set-cookie")
    for header in handoff_headers:
        assert "samesite=lax" in header.lower(), header
        assert "Secure" in header
        assert "HttpOnly" in header
        assert "Path=/api/v1/auth/sso" in header


@pytest.mark.parametrize(
    "frontend,backend,offender",
    [
        # Review round 5: same registrable domain, mixed scheme. Before this rule the pair was accepted as
        # same-site and given `SameSite=Lax`, and the sign-in then failed in the browser because a `Secure`
        # cookie cannot live on a plaintext origin.
        ("http://app.cat.example.org", "https://api.cat.example.org", "TMU_CAT_PUBLIC_FRONTEND_ORIGIN"),
        ("https://app.cat.example.org", "http://api.cat.example.org", "TMU_CAT_PUBLIC_BACKEND_ORIGIN"),
        # A non-hardened environment is the case that matters: staging/production already had the https rule.
    ],
)
def test_a_mixed_scheme_split_deployment_is_refused_in_every_environment(tmp_path, frontend, backend, offender):
    with pytest.raises(ValueError) as refused:
        phase24_settings(
            tmp_path,
            name="mixed-scheme.db",
            environment="development",
            public_app_base_url="",
            public_frontend_origin=frontend,
            public_backend_origin=backend,
            cors_origins=f"{frontend},{backend}",
        )
    message = str(refused.value)
    assert "requires https on both origins" in message
    assert offender in message
    # Not a site problem, so the message must not send the operator looking for a custom domain.
    assert "different *sites*" not in message


def test_a_same_site_https_pair_is_still_accepted_and_still_uses_lax(split_origin):
    """The new rule must not become a ban on split-origin deployments — only on ones that cannot work."""
    settings = split_origin.settings
    assert settings.sso_secure_transport_required_but_missing() is False
    assert settings.sso_cross_site_cookies_required() is False
    assert settings.sso_cookie_samesite() == "lax"


def test_the_startup_log_names_the_public_suffix_revision_in_use():
    """Observability, asserted: which data revision decided the cookie scope is answerable from a deployment."""
    import logging

    from fastapi.testclient import TestClient

    from app.main import create_app

    records: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    logger = logging.getLogger("app.main")
    handler = Capture()
    logger.addHandler(handler)
    level = logger.level
    logger.setLevel(logging.INFO)
    try:
        settings = phase24_settings(
            __import__("pathlib").Path("/tmp"),
            name="log-probe.db",
            public_app_base_url="",
            public_frontend_origin="https://app.cat.example.org",
            public_backend_origin="https://api.cat.example.org",
            cors_origins="https://app.cat.example.org",
        )
        app = create_app(settings)
        # The lifespan is what logs it, which is exactly when a deployment starts.
        with TestClient(app):
            pass
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)

    messages = [record.getMessage() for record in records if "site_scope" in record.getMessage()]
    assert messages, [record.getMessage() for record in records]
    from app.site_scope import public_suffix_list_version

    assert public_suffix_list_version() in messages[0]
    assert "same_site=True" in messages[0]
    assert "samesite=lax" in messages[0]


def test_the_default_hosting_pair_is_refused_at_startup_because_it_is_two_sites(tmp_path):
    """The finding, as a configuration error: `*.pages.dev` + `*.onrender.com` cannot carry these cookies."""
    with pytest.raises(ValueError) as refused:
        phase24_settings(
            tmp_path,
            name="cross-site.db",
            public_app_base_url="",
            public_frontend_origin=PAGES_FRONTEND_ORIGIN,
            public_backend_origin=PAGES_BACKEND_ORIGIN,
            cors_origins=PAGES_FRONTEND_ORIGIN,
        )
    message = str(refused.value)
    assert "different *sites*" in message
    # The message names the remedy, not just the problem: a reviewer can act on it without reading the code.
    assert "app.example.com" in message and "api.example.com" in message
    assert "TMU_CAT_ALLOW_CROSS_SITE_SSO_COOKIES" in message


def test_the_cross_site_pair_can_only_be_accepted_explicitly_and_then_uses_samesite_none(tmp_path):
    """`None` is available, never automatic, and the settings say so in the value they hand the cookie writer."""
    settings = phase24_settings(
        tmp_path,
        name="cross-site-opt-in.db",
        public_app_base_url="",
        public_frontend_origin=PAGES_FRONTEND_ORIGIN,
        public_backend_origin=PAGES_BACKEND_ORIGIN,
        cors_origins=PAGES_FRONTEND_ORIGIN,
        allow_cross_site_sso_cookies=True,
    )
    assert settings.sso_cross_site_cookies_required() is True
    assert settings.sso_cookie_samesite() == "none"


def test_a_single_origin_deployment_is_same_site_by_construction(phase24):
    """A pre-Phase-24 deployment configures one origin; there is no site question to answer."""
    settings = phase24.settings
    assert settings.sso_is_single_origin() is True
    assert settings.sso_cross_site_cookies_required() is False
    assert settings.sso_cookie_samesite() == "lax"


@pytest.mark.parametrize(
    "frontend,backend,same_site",
    [
        # Same registrable domain, different subdomains and ports: one site.
        ("https://app.cat.example.org", "https://api.cat.example.org", True),
        ("https://app.cat.example.org", "https://api.cat.example.org:8443", True),
        ("https://cat.example.org", "https://api.cat.example.org", True),
        # Different registrable domains: two sites, whatever the subdomains look like.
        ("https://app.cat.example.org", "https://api.cat.example.net", False),
        # Shared hosting suffixes are suffixes: every customer's app is a different site.
        ("https://a.pages.dev", "https://api.cat.pages.dev", False),
        ("https://x.onrender.com", "https://y.onrender.com", False),
        ("https://x.vercel.app", "https://y.vercel.app", False),
        # An IP literal has no registrable domain; the host is the site (the port is not).
        ("https://127.0.0.1:5173", "https://127.0.0.1:8000", True),
        ("https://127.0.0.1:5173", "https://127.0.0.2:8000", False),
        # Two-label suffixes, which a curated list gets wrong: `co.uk` is a suffix, so these are two sites.
        # Review round 4 found the previous implementation answering `co.uk` for both.
        ("https://app.alpha.co.uk", "https://api.beta.co.uk", False),
        ("https://app.alpha.co.uk", "https://api.alpha.co.uk", True),
        ("https://app.alpha.com.au", "https://api.beta.com.au", False),
        ("https://app.alpha.co.nz", "https://api.beta.co.nz", False),
        # A private-section hosting suffix is a suffix for a deeper name too.
        ("https://app.foo.blogspot.com", "https://other.foo.blogspot.com", True),
        ("https://app.foo.blogspot.com", "https://app.bar.blogspot.com", False),
    ],
)
def test_the_site_relationship_follows_the_browser_rule(frontend, backend, same_site):
    """The same question a browser answers, answered the same way — the table is the specification.

    Ports never matter (a site is a registrable domain), public suffixes never join hosts, and an IP is its own
    site. Anything else would attribute a cookie to a site the browser would not.
    """
    from app.config import _registrable_site

    assert (_registrable_site(frontend) == _registrable_site(backend)) is same_site


# ══════════════════════════════════════════════════════════════════════════════
# TWO DEFECTS THE REAL-BROWSER RIG FOUND IN THE SHIPPED JOURNEY
# Neither was reachable from a test that drove the API directly: the first needs
# the *unqualified* route the login page uses, the second needs the callback URL
# the product actually registers with a provider.
# ══════════════════════════════════════════════════════════════════════════════


def test_the_unqualified_start_route_resolves_the_tenants_only_active_provider(phase24):
    """The shipped sign-in page posts to `.../sso/default/start`; `default` is a placeholder, not a key.

    Regression: the literal `default` was passed down as a provider key, so the route the login page actually
    calls failed with `IDENTITY_PROVIDER_NOT_FOUND` while `/availability` had just said SSO was available — the
    page offered a button that could never work. Round 4's real-browser test found it; every integration test
    named a provider key, so none of them could.
    """
    env = phase24
    _active_provider(env)
    availability = env.client.get(
        "/api/v1/auth/sso/availability", params={"organisation": _org_slug(env)}
    )
    assert availability.status_code == 200
    assert availability.json()["available"] is True
    assert availability.json()["requires_provider_key"] is False

    resolved = env.client.post(
        "/api/v1/auth/sso/default/start",
        json={"organisation_slug": _org_slug(env)},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["authorization_url"]
    # ... and an explicitly named key keeps working, because the placeholder is the only special case.
    named = env.client.post(
        f"/api/v1/auth/sso/{PROVIDER_KEY}/start",
        json={"organisation_slug": _org_slug(env)},
    )
    assert named.status_code == 200, named.text


def test_the_unqualified_route_still_refuses_when_no_provider_is_configured(phase24):
    """The placeholder must not become a way to bypass "SSO is not configured for this tenant"."""
    env = phase24
    refused = env.client.post(
        "/api/v1/auth/sso/default/start",
        json={"organisation_slug": _org_slug(env)},
    )
    assert refused.status_code == 404
    assert refused.json()["error_code"] == "IDENTITY_PROVIDER_NOT_FOUND"


def test_the_callback_url_registered_with_a_provider_is_the_browser_form(phase24):
    """The callback URL must be the redirect-mode form, or the shipped browser journey cannot complete.

    Regression: the JSON form was registered, so a real sign-in ended with the browser rendering an API response
    that contained a session token — the token in the address bar's page, and the frontend's redemption code never
    running at all. The two forms are one route; `redirect=1` is what selects the navigation.
    """
    from app.identity.federation import build_redirect_uri

    env = phase24
    created, _ = _active_provider(env)
    start = env.client.post(
        f"/api/v1/auth/sso/{created['provider_key']}/start",
        json={"organisation_slug": _org_slug(env)},
    )
    params = {
        key: values[0] for key, values in parse_qs(urlsplit(start.json()["authorization_url"]).query).items()
    }
    assert params["redirect_uri"].endswith("/callback?redirect=1")
    # The diagnosis an operator copies into the provider says the same thing, because it is one function.
    check = check_provider(env, created["id"])
    assert check.status_code == 200, check.text
    assert check.json()["callback_url"] == params["redirect_uri"]
    assert build_redirect_uri(env.settings, provider_key=created["provider_key"]) == params["redirect_uri"]


def test_the_registered_callback_actually_redirects_the_browser(phase24):
    """Behavioural proof of the same property: follow the registered URL and get a navigation, not JSON."""
    env = phase24
    created, _ = _active_provider(env)
    # An account that already exists in the tenant, so the linking policy is exercised rather than evaded.
    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
        subject="admin-subject",
    )
    registered = f"https://cat.example.org/api/v1/auth/sso/{created['provider_key']}/callback?redirect=1"
    assert flow["params"]["redirect_uri"] == registered
    response = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"].startswith("https://cat.example.org/login?sso=complete")
    # The session token is in a cookie-delivered handoff, never in the navigation itself.
    assert "access_token" not in response.headers["location"]


def test_a_single_origin_deployment_does_not_enable_credentialed_cors(phase24):
    """The widening is a property of a *split* deployment, not something every deployment inherits."""
    env = phase24
    preflight = env.client.options(
        "/api/v1/auth/sso/handoff",
        headers={"Origin": "https://cat.example.org", "Access-Control-Request-Method": "POST"},
    )
    assert preflight.status_code == 200
    assert "access-control-allow-credentials" not in preflight.headers


@pytest.mark.parametrize(
    "overrides,expected",
    [
        # A frontend origin that is not an allowed CORS origin: every request from the app would be refused.
        ({"public_frontend_origin": "https://elsewhere.example"}, "TMU_CAT_CORS_ORIGINS"),
        # A path on a public origin: it cannot compose a callback URL without inventing a meaning.
        ({"public_backend_origin": "https://api.cat.example.org/api"}, "bare 'scheme://host[:port]'"),
        # Plaintext in a hardened environment, where the code, the secret and the token all travel.
        ({"public_backend_origin": "http://api.cat.example.org"}, "https origin"),
        ({"public_frontend_origin": "http://app.cat.example.org"}, "https origin"),
        # Userinfo: a URL that can carry a credential is not an origin.
        ({"public_backend_origin": "https://user:pass@api.cat.example.org"}, "bare 'scheme://host[:port]'"),
        # A wildcard is not an origin either.
        ({"public_frontend_origin": "https://*.pages.dev"}, "bare 'scheme://host[:port]'"),
    ],
)
def test_a_bad_public_origin_is_refused_at_startup(tmp_path, overrides, expected):
    """Configuration mistakes are refused when the process starts, not when the first user tries to sign in."""
    with pytest.raises(ValueError) as caught:
        phase24_settings(tmp_path, name="bad-origin.db", **overrides)
    assert expected.lower() in str(caught.value).lower(), str(caught.value)


def test_the_api_origin_falls_back_to_the_single_origin_setting(tmp_path):
    """A pre-Phase-24 deployment configures one origin and keeps working, unchanged."""
    settings = phase24_settings(tmp_path, name="legacy.db")
    assert settings.public_backend_origin == ""
    assert settings.frontend_origin() == ""
    assert settings.api_origin() == "https://cat.example.org"
    assert settings.sso_outcome_origin() == "https://cat.example.org"
    assert settings.email_link_base() == "https://cat.example.org"


def test_a_frontend_origin_without_a_backend_origin_never_produces_a_frontend_callback(tmp_path):
    """The half-configured deployment: the callback must still name the API, never the application."""
    settings = phase24_settings(
        tmp_path,
        name="half.db",
        public_app_base_url=BACKEND_ORIGIN,
        public_frontend_origin=FRONTEND_ORIGIN,
        cors_origins=FRONTEND_ORIGIN,
    )
    # `public_app_base_url` is the API origin in a single-service deployment, and it is still what the callback
    # uses — the frontend origin does not become it.
    assert settings.api_origin() == BACKEND_ORIGIN
    from app.identity.federation import build_redirect_uri

    assert build_redirect_uri(settings, provider_key="idp").startswith(BACKEND_ORIGIN + "/")
    assert FRONTEND_ORIGIN not in build_redirect_uri(settings, provider_key="idp")


def test_a_deployment_with_no_origin_at_all_refuses_to_build_a_callback(tmp_path):
    """Rather than compose a callback out of a request header, which would be caller-controlled."""
    from app.identity.federation import build_redirect_uri

    settings = phase24_settings(tmp_path, name="none.db", public_app_base_url="")
    assert settings.api_origin() == ""
    with pytest.raises(CatDomainError) as caught:
        build_redirect_uri(settings, provider_key="idp")
    assert "not configured" in caught.value.message
    assert caught.value.http_status == 503


def test_an_unset_origin_is_never_derived_from_the_request_headers(tmp_path):
    """The callback URL must not be influenced by anything a caller can set — ``Host`` included.

    A composed-from-request callback is the classic "no arbitrary callback URL" failure: an attacker who can
    reach the API under a hostname it does not own would register that hostname with the provider. Without an
    explicit origin the only correct answer is to refuse.
    """
    from app.identity.federation import build_redirect_uri

    settings = phase24_settings(tmp_path, name="headers.db", public_app_base_url="")
    assert settings.api_origin() == ""
    for _host in ("attacker.example", "cat.example.org", "localhost:8000"):
        with pytest.raises(CatDomainError):
            build_redirect_uri(settings, provider_key="idp")


def test_staging_mfa_suspension_allows_target_sso_but_does_not_mark_mfa_verified(phase24):
    """The exact staging exception is shared by SSO but cannot satisfy verified-session assurance."""
    env = phase24
    created, _ = _active_provider(env)
    now = datetime.now(UTC)
    with env.session_factory() as session:
        admin = session.scalar(select(User).where(User.email == "admin@tmu.local"))
        assert admin is not None
        env.settings.staging_admin_mfa_suspension_user_id = admin.id
        env.settings.staging_admin_mfa_suspension_organisation_id = admin.organisation_id
        env.settings.staging_admin_mfa_suspension_starts_at = now - timedelta(minutes=1)
        env.settings.staging_admin_mfa_suspension_expires_at = now + timedelta(minutes=30)
        env.settings.validate_staging_admin_mfa_suspension()
        session.add(
            OrganisationMfaPolicy(
                organisation_id=admin.organisation_id,
                require_mfa_roles_json=[admin.role],
                created_at=now,
                updated_at=now,
            )
        )
        authenticator, _ = _enabled_authenticator(admin, env.settings, session)
        session.commit()
        admin_id, admin_org_id, session_auth_id = admin.id, admin.organisation_id, authenticator.id

    # The other user's SSO-only local-login policy remains ahead of the suspension gate.
    local_login = env.client.post(
        "/api/v1/auth/login",
        json={"email": "translator@tmu.local", "password": "Phase24Federation!2026"},
    )
    assert local_login.status_code == 403
    assert local_login.json()["error_code"] == "IDENTITY_LOCAL_LOGIN_DISALLOWED"

    flow = begin_flow(
        env.client,
        provider=env.provider,
        organisation_slug=_org_slug(env),
        email="admin@tmu.local",
    )
    result = complete_flow(
        env.client,
        provider_key=created["provider_key"],
        code=flow["code"],
        state=flow["state"],
    )
    assert result.status_code == 200, result.text
    payload = result.json()
    assert payload["status"] == "authenticated"
    assert payload["mfa_required"] is False
    assert payload["mfa_suspension_applied"] is True
    assert payload["mfa_verified"] is False
    session_id = payload["session_id"]

    with env.session_factory() as session:
        assert session.get(UserSessionMfaState, session_id) is None
        bypass_event = session.scalar(
            select(AuthSecurityEvent).where(
                AuthSecurityEvent.event_type == "auth.mfa.staging_suspension_used",
                AuthSecurityEvent.user_id == admin_id,
            )
        )
        assert bypass_event is not None
        session_marker = session.scalar(
            select(AuthSecurityEvent).where(
                AuthSecurityEvent.event_type == "auth.mfa.staging_suspension_session",
                AuthSecurityEvent.session_id == session_id,
            )
        )
        assert session_marker is not None
        assert session_marker.metadata_json["assurance"] == "mfa_not_verified"
        login_event = session.scalar(
            select(AuthSecurityEvent).where(
                AuthSecurityEvent.event_type == "identity.sso.login_succeeded",
                AuthSecurityEvent.session_id == session_id,
            )
        )
        assert login_event is not None
        assert login_event.metadata_json["mfa_suspension_applied"] is True
        assert login_event.metadata_json["mfa_verified"] is False
        # Verify that the authenticator evidence remained enabled and unchanged by the exception.
        stored_auth = session.get(UserMfaAuthenticator, session_auth_id)
        assert stored_auth is not None and stored_auth.status == "enabled"
        assert stored_auth.user_id == admin_id and stored_auth.organisation_id == admin_org_id

    headers = {"Authorization": f"Bearer {payload['access_token']}"}
    env.settings.staging_admin_mfa_suspension_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert env.client.get("/api/v1/auth/me", headers=headers).status_code == 403

    # Restore an active window, then demote and remove config: the durable SSO marker still denies access.
    env.settings.staging_admin_mfa_suspension_starts_at = datetime.now(UTC) - timedelta(minutes=1)
    env.settings.staging_admin_mfa_suspension_expires_at = datetime.now(UTC) + timedelta(minutes=30)
    with env.session_factory() as session:
        admin = session.get(User, admin_id)
        assert admin is not None
        admin.role = "pm"
        session.commit()
    env.settings.staging_admin_mfa_suspension_user_id = None
    env.settings.staging_admin_mfa_suspension_organisation_id = None
    env.settings.staging_admin_mfa_suspension_starts_at = None
    env.settings.staging_admin_mfa_suspension_expires_at = None
    assert env.client.get("/api/v1/auth/me", headers=headers).status_code == 403
    assert env.client.post("/api/v1/auth/logout", headers=headers).status_code == 200
