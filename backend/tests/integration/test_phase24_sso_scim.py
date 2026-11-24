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
    ScimGroup,
    ScimGroupMember,
    ScimProvisioningToken,
    User,
    UserMfaAuthenticator,
    UserSession,
)
from app.identity.oidc import b64url_encode
from sqlalchemy import select

from app.api.identity_sso_routes import BROWSER_BINDING_COOKIE
from app.identity import sso_handoff
from tests.integration.phase24_support import (  # noqa: F401 - fixtures are requested by name
    PROVIDER_KEY,
    phase24,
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
    assert params["redirect_uri"] == f"https://cat.example.org/api/v1/auth/sso/{PROVIDER_KEY}/callback"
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
    """The cookie must not outlive the authorization it authorises."""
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
    cookie_header = res.headers.get("set-cookie", "")
    assert BROWSER_BINDING_COOKIE in cookie_header
    # An expiry in the past / empty value is how a cookie is deleted.
    assert 'Max-Age=0' in cookie_header or 'expires=' in cookie_header.lower() or '=""' in cookie_header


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
# THE BROWSER JOURNEY — redirect mode and the one-shot handoff
#
# The callback is reached by a top-level browser navigation, so its answer must be a navigation. What the
# redirect must *not* do is carry a session token: a bearer credential in a query string lands in history, in
# logs and in Referer. So the redirect carries a single-use handoff, which the application redeems over the
# JSON API, and every refusal carries only a code.
# ═══════════════════════════════════════════════════════════════════════════


def test_the_redirect_mode_never_puts_a_token_in_the_url(phase24):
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
    location = res.headers["location"]
    assert location.startswith("/login?")
    query = parse_qs(urlsplit(location).query)
    assert "sso_handoff" in query
    # Nothing sensitive: no token, no challenge, no authorization code, no provider error text.
    assert "access_token" not in location
    assert "challenge_token" not in location
    assert "token" not in {k for k in query if k != "sso_handoff"}
    assert flow["code"] not in location
    # A same-origin path, never a URL — the open-redirect property holds in this mode too.
    assert not location.startswith("//")
    assert "://" not in location

    # The handoff redeems, exactly once, for the ordinary login payload.
    handoff = query["sso_handoff"][0]
    redeemed = env.client.post(f"/api/v1/auth/sso/handoff/{handoff}")
    assert redeemed.status_code == 200
    body = redeemed.json()
    assert body["status"] == "authenticated"
    assert body["access_token"]
    assert redeemed.headers["cache-control"] == "no-store"
    # The session really works.
    me = env.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200

    # A second redemption is refused: single use, and the handoff is gone.
    again = env.client.post(f"/api/v1/auth/sso/handoff/{handoff}")
    assert again.status_code == 410


def test_a_redirect_flow_refusal_carries_only_a_code(phase24):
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
    assert location == "/login?sso_error=sso_failed"
    # The internal reason is on the ledger, not in the browser's URL bar.
    assert "browser_binding" not in location
    assert "state_" not in location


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
    location = res.headers["location"]
    query = parse_qs(urlsplit(location).query)
    assert "challenge_token" not in location
    handoff = query["sso_handoff"][0]

    redeemed = env.client.post(f"/api/v1/auth/sso/handoff/{handoff}")
    assert redeemed.status_code == 200
    body = redeemed.json()
    assert body["status"] == "mfa_required"
    assert body["challenge_token"]
    # The handoff is spent even though it carried a challenge.
    assert env.client.post(f"/api/v1/auth/sso/handoff/{handoff}").status_code == 410

    # And the ordinary MFA completion endpoint finishes the sign-in — no parallel mechanism.
    from app.services.mfa_service import generate_totp_code

    code = generate_totp_code(raw_secret, for_timestamp=datetime.now(UTC).timestamp())
    done = env.client.post(
        "/api/v1/auth/login/mfa",
        json={"challenge_token": body["challenge_token"], "code": code},
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "authenticated"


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
    res = env.client.get(
        f"/api/v1/auth/sso/{created['provider_key']}/callback",
        params={"code": flow["code"], "state": flow["state"], "redirect": "1"},
        follow_redirects=False,
    )
    handoff = parse_qs(urlsplit(res.headers["location"]).query)["sso_handoff"][0]

    # A different tenant cannot redeem it.
    assert (
        sso_handoff.HANDOFFS.redeem(handoff, organisation_id=env.other_org_id) is None
    )
    # ... and because it was popped, the rightful tenant cannot either: a probe is not a free lookup.
    assert sso_handoff.HANDOFFS.redeem(handoff, organisation_id=env.org_id) is None
    assert env.client.post(f"/api/v1/auth/sso/handoff/{handoff}").status_code == 410


def test_an_unknown_or_empty_handoff_is_refused(phase24):
    env = phase24
    assert env.client.post("/api/v1/auth/sso/handoff/not-a-real-token").status_code == 410
