"""Phase 24 — account-linking policy and provider governance.

These are the tests that decide whether federation can be used to take over an account. They run against a real
database (SQLite, the platform's test default) and real service functions, with no HTTP layer, so a failure
points at the policy rather than at a route.

The policy matrix is the core of the file:

==========================  =========================  ============================  =====================
scenario                     link_policy                outcome                       why
==========================  =========================  ============================  =====================
unlinked, email unverified   verified_email             refused: email_unverified     takeover guard
unlinked, email verified     verified_email             linked                        the documented path
unlinked, no email           verified_email             refused: email_missing        nothing to verify
unlinked, email verified     existing_only              refused: not_linked           tenant provisions itself
unlinked, email verified     auto_provision             new user at default role      never adopts
unlinked, email matches one  auto_provision             refused: account_exists…      adoption is policy 4
==========================  =========================  ============================  =====================
"""

from __future__ import annotations

import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.db.models import (
    IdentityLink,
    IdentityProvider,
    Organisation,
    User,
    UserSession,
)
from app.identity.federation import (
    FederationRefused,
    ProviderInput,
    create_provider,
    resolve_or_link_identity,
    sanitize_return_path,
    serialize_provider,
    set_provider_status,
    sso_required_for_user,
    unlink_identity,
    update_provider,
)
from app.identity.secrets import decrypt_client_secret, encrypt_client_secret
from app.security.auth import (
    create_user_session,
    hash_password,
    revoke_user_sessions,
)
from sqlalchemy import select

NOW = datetime(2027, 6, 14, 12, 0, tzinfo=UTC)

#: This module needs only the database, not the app, so it builds its schema directly. Making it depend on the
#: integration harness would couple a unit test to the HTTP fixture for no reason.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))
from phase24_support import phase24_settings  # noqa: E402


@pytest.fixture()
def env(tmp_path):
    """A provider-management environment: a real database, one tenant, one provider record."""
    from app.db.models import Base
    from app.db.session import DatabaseManager

    settings = phase24_settings(tmp_path, "linking.db")
    manager = DatabaseManager(settings=settings)
    Base.metadata.create_all(manager.engine)
    session = manager.session_factory()
    try:
        org = Organisation(name="Linking Tenant", slug=f"link-{uuid.uuid4().hex[:8]}")
        session.add(org)
        session.flush()
        admin = User(
            organisation_id=org.id,
            email=f"admin-{uuid.uuid4().hex[:6]}@link.test",
            display_name="Admin",
            role="admin",
            password_hash=hash_password("LinkingAdmin!2026"),
            is_active=True,
        )
        session.add(admin)
        session.flush()
        yield {"session": session, "settings": settings, "org": org, "admin": admin}
    finally:
        session.close()
        manager.engine.dispose()


def _provider_input(**overrides) -> ProviderInput:
    base = dict(
        provider_key="link-idp",
        display_name="Link IdP",
        issuer="https://idp.link.test",
        client_id="link-client",
        client_secret="link-secret-value",
        scopes="openid email profile",
        link_policy="verified_email",
        email_claim="email",
        name_claim="name",
        subject_claim="sub",
        mfa_requirement="inherit",
        allow_local_fallback=False,
        require_verified_email=True,
    )
    base.update(overrides)
    return ProviderInput(**base)


def _claims(**overrides) -> dict:
    base = {
        "iss": "https://idp.link.test",
        "sub": f"subject-{uuid.uuid4().hex[:8]}",
        "aud": "link-client",
        "exp": int((NOW + timedelta(minutes=5)).timestamp()),
        "iat": int(NOW.timestamp()),
        "nonce": "n",
        "email": f"person-{uuid.uuid4().hex[:6]}@link.test",
        "email_verified": True,
        "name": "Federated Person",
    }
    base.update(overrides)
    return base


def _make_provider(env, **overrides) -> IdentityProvider:
    return create_provider(
        env["session"],
        env["settings"],
        organisation_id=env["org"].id,
        actor_id=env["admin"].id,
        payload=_provider_input(**overrides),
    )


# ══════════════════════════════════════════════════════════════════════════════
# Provider creation and secrets
# ══════════════════════════════════════════════════════════════════════════════


def test_new_providers_are_created_disabled(env):
    """The phase's "disabled by default" requirement, asserted on the created row."""
    provider = _make_provider(env)
    assert provider.status == "disabled"
    assert provider.disabled_at is not None
    assert provider.version == 1


def test_the_client_secret_is_never_stored_in_plaintext_and_round_trips(env):
    provider = _make_provider(env)
    assert provider.client_secret_ciphertext is not None
    assert b"link-secret-value" not in bytes(provider.client_secret_ciphertext)
    decrypted = decrypt_client_secret(
        env["settings"],
        organisation_id=env["org"].id,
        provider_id=provider.id,
        key_version=provider.client_secret_key_version,
        nonce=provider.client_secret_nonce,
        ciphertext=provider.client_secret_ciphertext,
    )
    assert decrypted == "link-secret-value"


def test_a_ciphertext_copied_to_another_provider_row_fails_authentication(env):
    """AAD binds the ciphertext to one tenant and one provider; a copy must not decrypt."""
    first = _make_provider(env)
    second = _make_provider(env, provider_key="other-idp", issuer="https://idp2.link.test")
    from app.services.mfa_service import MfaSecretIntegrityError

    with pytest.raises(MfaSecretIntegrityError):
        decrypt_client_secret(
            env["settings"],
            organisation_id=env["org"].id,
            provider_id=second.id,  # wrong provider id for this ciphertext
            key_version=first.client_secret_key_version,
            nonce=first.client_secret_nonce,
            ciphertext=first.client_secret_ciphertext,
        )


def test_a_ciphertext_copied_to_another_tenant_fails_authentication(env):
    other_org = Organisation(name="Other", slug=f"other-{uuid.uuid4().hex[:8]}")
    env["session"].add(other_org)
    env["session"].flush()
    provider = _make_provider(env)
    from app.services.mfa_service import MfaSecretIntegrityError

    with pytest.raises(MfaSecretIntegrityError):
        decrypt_client_secret(
            env["settings"],
            organisation_id=other_org.id,
            provider_id=provider.id,
            key_version=provider.client_secret_key_version,
            nonce=provider.client_secret_nonce,
            ciphertext=provider.client_secret_ciphertext,
        )


def test_serialize_provider_exposes_no_secret_material(env):
    provider = _make_provider(env)
    payload = serialize_provider(provider, settings=env["settings"])
    assert "client_secret" not in payload
    assert "client_secret_ciphertext" not in payload
    assert payload["has_client_secret"] is True
    flat = repr(payload)
    assert "link-secret-value" not in flat


def test_verified_email_policy_without_verification_enforcement_is_refused(env):
    from app.domain.diagnostics import CatDomainError

    with pytest.raises(CatDomainError) as excinfo:
        _make_provider(env, require_verified_email=False)
    assert "verified" in excinfo.value.message.lower()


def test_offline_access_scope_is_refused(env):
    from app.domain.diagnostics import CatDomainError

    with pytest.raises(CatDomainError) as excinfo:
        _make_provider(env, scopes="openid offline_access")
    assert "offline_access" in excinfo.value.message


def test_openid_scope_is_required(env):
    from app.domain.diagnostics import CatDomainError

    with pytest.raises(CatDomainError) as excinfo:
        _make_provider(env, scopes="email profile")
    assert "openid" in excinfo.value.message


def test_federation_disabled_without_local_fallback_is_refused(env):
    """That combination means nobody can sign in at all."""
    from app.domain.diagnostics import CatDomainError

    with pytest.raises(CatDomainError) as excinfo:
        _make_provider(env, link_policy="disabled", allow_local_fallback=False)
    assert "fallback" in excinfo.value.message.lower()


@pytest.mark.parametrize(
    "issuer",
    ["http://idp.link.test", "https://localhost", "https://127.0.0.1", "idp.link.test", "https://idp.link.test?q=1"],
)
def test_unsafe_issuers_are_refused_at_creation(env, issuer):
    from app.domain.diagnostics import CatDomainError

    with pytest.raises(CatDomainError):
        _make_provider(env, issuer=issuer)


def test_a_duplicate_issuer_in_one_tenant_is_refused_by_the_database(env):
    """Uniqueness is enforced by the schema, not only by the service: two providers cannot claim one issuer."""
    from sqlalchemy.exc import IntegrityError

    _make_provider(env)
    with pytest.raises(IntegrityError):
        _make_provider(env, provider_key="second-key")
        env["session"].flush()


# ══════════════════════════════════════════════════════════════════════════════
# Provider updates: concurrency and issuer immutability
# ══════════════════════════════════════════════════════════════════════════════


def test_a_stale_version_update_is_refused_and_writes_nothing(env):
    from app.domain.diagnostics import CatDomainError

    provider = _make_provider(env)
    update_provider(
        env["session"],
        env["settings"],
        organisation_id=env["org"].id,
        actor_id=env["admin"].id,
        provider=provider,
        payload=_provider_input(link_policy="existing_only"),
        expected_version=1,
    )
    env["session"].flush()
    assert provider.version == 2 and provider.link_policy == "existing_only"
    with pytest.raises(CatDomainError) as excinfo:
        update_provider(
            env["session"],
            env["settings"],
            organisation_id=env["org"].id,
            actor_id=env["admin"].id,
            provider=provider,
            payload=_provider_input(link_policy="auto_provision"),
            expected_version=1,  # stale
        )
    assert excinfo.value.http_status == 409
    assert provider.link_policy == "existing_only"


def test_the_issuer_cannot_change_while_identity_links_exist(env):
    from app.domain.diagnostics import CatDomainError

    provider = _make_provider(env)
    user = env["admin"]
    env["session"].add(
        IdentityLink(
            organisation_id=env["org"].id,
            provider_id=provider.id,
            user_id=user.id,
            issuer=provider.issuer,
            subject="linked-subject",
            created_at=NOW,
        )
    )
    env["session"].flush()
    with pytest.raises(CatDomainError) as excinfo:
        update_provider(
            env["session"],
            env["settings"],
            organisation_id=env["org"].id,
            actor_id=env["admin"].id,
            provider=provider,
            payload=_provider_input(issuer="https://new-idp.link.test"),
            expected_version=None,
        )
    assert excinfo.value.http_status == 409
    assert "issuer" in excinfo.value.message.lower()


# ══════════════════════════════════════════════════════════════════════════════
# The linking policy matrix
# ══════════════════════════════════════════════════════════════════════════════


def _linked_user(env, email: str, *, role: str = "translator", active: bool = True) -> User:
    user = User(
        organisation_id=env["org"].id,
        email=email,
        display_name=email.split("@")[0],
        role=role,
        password_hash=hash_password("LocalPassword!2026"),
        is_active=active,
    )
    env["session"].add(user)
    env["session"].flush()
    return user


def test_an_unverified_email_is_never_linked(env):
    """The single most important refusal in the phase."""
    provider = _make_provider(env)
    victim = _linked_user(env, "victim@link.test")
    with pytest.raises(FederationRefused) as excinfo:
        resolve_or_link_identity(
            env["session"],
            env["settings"],
            provider=provider,
            claims=_claims(email="victim@link.test", email_verified=False),
            client_meta=None,
            now=NOW,
        )
    assert excinfo.value.reason == "email_unverified"
    assert excinfo.value.http_status == 403
    # No link was created for the victim.
    assert (
        env["session"].scalar(
            select(IdentityLink).where(IdentityLink.user_id == victim.id)
        )
        is None
    )


def test_an_absent_email_verification_claim_is_treated_as_unverified(env):
    provider = _make_provider(env)
    _linked_user(env, "victim2@link.test")
    claims = _claims(email="victim2@link.test")
    claims.pop("email_verified")
    with pytest.raises(FederationRefused) as excinfo:
        resolve_or_link_identity(
            env["session"], env["settings"], provider=provider, claims=claims, client_meta=None, now=NOW
        )
    assert excinfo.value.reason == "email_unverified"


def test_a_verified_email_links_to_exactly_one_matching_user(env):
    provider = _make_provider(env)
    victim = _linked_user(env, "matched@link.test")
    resolution = resolve_or_link_identity(
        env["session"],
        env["settings"],
        provider=provider,
        claims=_claims(sub="matched-subject", email="matched@link.test"),
        client_meta=None,
        now=NOW,
    )
    assert resolution.user.id == victim.id
    assert resolution.linked_existing is True
    assert resolution.created_user is False
    assert resolution.link.subject == "matched-subject"
    assert resolution.link.issuer == provider.issuer


def test_linking_never_changes_the_users_role(env):
    provider = _make_provider(env)
    user = _linked_user(env, "reviewer@link.test", role="reviewer")
    resolve_or_link_identity(
        env["session"],
        env["settings"],
        provider=provider,
        claims=_claims(email="reviewer@link.test"),
        client_meta=None,
        now=NOW,
    )
    assert user.role == "reviewer"


def test_an_inactive_matching_account_is_refused(env):
    provider = _make_provider(env)
    _linked_user(env, "inactive@link.test", active=False)
    with pytest.raises(FederationRefused) as excinfo:
        resolve_or_link_identity(
            env["session"],
            env["settings"],
            provider=provider,
            claims=_claims(email="inactive@link.test"),
            client_meta=None,
            now=NOW,
        )
    assert excinfo.value.reason == "account_inactive"
    assert excinfo.value.http_status == 403


def test_existing_only_never_links_an_unlinked_identity(env):
    provider = _make_provider(env, link_policy="existing_only")
    _linked_user(env, "existing@link.test")
    with pytest.raises(FederationRefused) as excinfo:
        resolve_or_link_identity(
            env["session"],
            env["settings"],
            provider=provider,
            claims=_claims(email="existing@link.test"),
            client_meta=None,
            now=NOW,
        )
    assert excinfo.value.reason == "not_linked"


def test_auto_provision_creates_a_new_user_and_never_adopts_an_existing_one(env):
    provider = _make_provider(env, link_policy="auto_provision")
    email = "brand-new@link.test"
    resolution = resolve_or_link_identity(
        env["session"],
        env["settings"],
        provider=provider,
        claims=_claims(sub="new-subject", email=email),
        client_meta=None,
        now=NOW,
    )
    assert resolution.created_user is True
    assert resolution.linked_existing is False
    assert resolution.user.email == email
    # Least privilege, and no local credential to brute-force.
    assert resolution.user.role == "translator"
    assert resolution.user.password_hash is None


def test_auto_provision_refuses_when_the_email_already_belongs_to_an_unlinked_user(env):
    """Adoption is what `verified_email` is for, under its stricter rules."""
    provider = _make_provider(env, link_policy="auto_provision")
    _linked_user(env, "already@link.test")
    with pytest.raises(FederationRefused) as excinfo:
        resolve_or_link_identity(
            env["session"],
            env["settings"],
            provider=provider,
            claims=_claims(email="already@link.test"),
            client_meta=None,
            now=NOW,
        )
    assert excinfo.value.reason == "account_exists_unlinked"
    assert excinfo.value.http_status == 409


def test_a_revoked_link_is_a_refusal_and_not_a_re_link(env):
    provider = _make_provider(env)
    user = _linked_user(env, "revoked@link.test")
    link = IdentityLink(
        organisation_id=env["org"].id,
        provider_id=provider.id,
        user_id=user.id,
        issuer=provider.issuer,
        subject="revoked-subject",
        created_at=NOW,
    )
    env["session"].add(link)
    env["session"].flush()
    unlink_identity(
        env["session"],
        env["settings"],
        organisation_id=env["org"].id,
        actor_id=env["admin"].id,
        link_id=link.id,
        reason="person left",
        revoke_sessions=False,
    )
    with pytest.raises(FederationRefused) as excinfo:
        resolve_or_link_identity(
            env["session"],
            env["settings"],
            provider=provider,
            claims=_claims(sub="revoked-subject", email="revoked@link.test"),
            client_meta=None,
            now=NOW,
        )
    assert excinfo.value.reason == "link_revoked"


def test_an_existing_link_wins_over_a_changed_email_claim(env):
    """Once linked, the subject is authoritative; a provider changing the email cannot move the link."""
    provider = _make_provider(env)
    user = _linked_user(env, "stable@link.test")
    first = resolve_or_link_identity(
        env["session"],
        env["settings"],
        provider=provider,
        claims=_claims(sub="stable-subject", email="stable@link.test"),
        client_meta=None,
        now=NOW,
    )
    second = resolve_or_link_identity(
        env["session"],
        env["settings"],
        provider=provider,
        claims=_claims(sub="stable-subject", email="someone-else@link.test"),
        client_meta=None,
        now=NOW,
    )
    assert second.user.id == user.id == first.user.id
    assert second.link.id == first.link.id


def test_one_external_identity_cannot_link_to_two_users_in_a_tenant(env):
    """The schema makes this impossible; the assertion documents the guarantee."""
    from sqlalchemy.exc import IntegrityError

    provider = _make_provider(env)
    first = _linked_user(env, "a@link.test")
    second = _linked_user(env, "b@link.test")
    env["session"].add(
        IdentityLink(
            organisation_id=env["org"].id,
            provider_id=provider.id,
            user_id=first.id,
            issuer=provider.issuer,
            subject="shared-subject",
            created_at=NOW,
        )
    )
    env["session"].flush()
    env["session"].add(
        IdentityLink(
            organisation_id=env["org"].id,
            provider_id=provider.id,
            user_id=second.id,
            issuer=provider.issuer,
            subject="shared-subject",
            created_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        env["session"].flush()


def test_the_same_subject_under_two_tenants_is_two_independent_identities(env):
    """A cross-tenant subject collision must resolve to *different* users, never a shared one."""
    provider = _make_provider(env)
    user = _linked_user(env, "cross@link.test")
    resolve_or_link_identity(
        env["session"],
        env["settings"],
        provider=provider,
        claims=_claims(sub="same-subject", email="cross@link.test"),
        client_meta=None,
        now=NOW,
    )
    # A second tenant with the identical issuer and subject.
    other = Organisation(name="Tenant B", slug=f"b-{uuid.uuid4().hex[:8]}")
    env["session"].add(other)
    env["session"].flush()
    other_provider = create_provider(
        env["session"],
        env["settings"],
        organisation_id=other.id,
        actor_id=None,
        payload=_provider_input(provider_key="b-idp", link_policy="auto_provision"),
    )
    resolution = resolve_or_link_identity(
        env["session"],
        env["settings"],
        provider=other_provider,
        claims=_claims(sub="same-subject", email="cross-tenant-b@link.test"),
        client_meta=None,
        now=NOW,
    )
    assert resolution.user.id != user.id
    assert resolution.user.organisation_id == other.id
    # The identical (issuer, subject) pair produced a *separate* link in a separate tenant: a subject collision
    # across tenants can never resolve to one shared account.
    links = list(
        env["session"].scalars(
            select(IdentityLink).where(IdentityLink.subject == "same-subject")
        )
    )
    assert len(links) == 2
    assert {link.user_id for link in links} == {user.id, resolution.user.id}


def test_auto_provision_across_tenants_refuses_an_email_used_elsewhere_without_disclosing_it(env):
    """`users.email` is globally unique, so a cross-tenant collision must be a clean refusal, not a 500."""
    provider = _make_provider(env, link_policy="auto_provision")
    _linked_user(env, "taken-in-a@link.test")
    other = Organisation(name="Tenant C", slug=f"c-{uuid.uuid4().hex[:8]}")
    env["session"].add(other)
    env["session"].flush()
    other_provider = create_provider(
        env["session"],
        env["settings"],
        organisation_id=other.id,
        actor_id=None,
        payload=_provider_input(provider_key="c-idp", link_policy="auto_provision"),
    )
    with pytest.raises(FederationRefused) as excinfo:
        resolve_or_link_identity(
            env["session"],
            env["settings"],
            provider=other_provider,
            claims=_claims(sub="c-subject", email="taken-in-a@link.test"),
            client_meta=None,
            now=NOW,
        )
    assert excinfo.value.reason == "email_unavailable"
    # The refusal names no tenant and no user from the other organisation.
    assert "tenant" not in excinfo.value.message.lower()
    del provider


def test_a_subject_bound_to_another_provider_row_is_refused(env):
    first = _make_provider(env)
    second = _make_provider(env, provider_key="second", issuer="https://idp2.link.test")
    user = _linked_user(env, "bound@link.test")
    env["session"].add(
        IdentityLink(
            organisation_id=env["org"].id,
            provider_id=first.id,
            user_id=user.id,
            issuer=first.issuer,
            subject="bound-subject",
            created_at=NOW,
        )
    )
    env["session"].flush()
    # Second provider's issuer, same subject: a different link identity entirely, so this creates a new one —
    # but a link that names the *first* provider's issuer must not be honoured through the second.
    with pytest.raises(FederationRefused) as excinfo:
        resolve_or_link_identity(
            env["session"],
            env["settings"],
            provider=second,
            claims=_claims(iss=first.issuer, sub="bound-subject", email="bound@link.test"),
            client_meta=None,
            now=NOW,
        )
    assert excinfo.value.reason == "link_provider_mismatch"


# ══════════════════════════════════════════════════════════════════════════════
# SSO enforcement and lockout prevention
# ══════════════════════════════════════════════════════════════════════════════


def _activate(session, settings, provider) -> None:
    """Flip to active without a network call; enablement's own gate is tested via HTTP."""
    provider.status = "active"
    provider.disabled_at = None
    session.flush()


def test_sso_is_required_when_the_single_provider_forbids_fallback(env):
    provider = _make_provider(env, allow_local_fallback=False)
    _activate(env["session"], env["settings"], provider)
    user = _linked_user(env, "must-sso@link.test")
    assert sso_required_for_user(env["session"], user=user) is not None


def test_sso_is_not_required_when_local_fallback_is_permitted(env):
    provider = _make_provider(env, allow_local_fallback=True)
    _activate(env["session"], env["settings"], provider)
    user = _linked_user(env, "may-local@link.test")
    assert sso_required_for_user(env["session"], user=user) is None


def test_platform_admin_is_never_locked_out_by_tenant_sso(env):
    """The recovery administrator must always be able to get in; they are the one who fixes a broken provider."""
    provider = _make_provider(env, allow_local_fallback=False)
    _activate(env["session"], env["settings"], provider)
    platform_admin = User(
        organisation_id=env["org"].id,
        email="platform@p24.test",
        display_name="Platform",
        role="platform_admin",
        password_hash=hash_password("Platform!2026x"),
        is_active=True,
    )
    env["session"].add(platform_admin)
    env["session"].flush()
    assert sso_required_for_user(env["session"], user=platform_admin) is None


def test_sso_is_not_required_when_two_providers_are_active(env):
    """With two, there is no unambiguous provider to insist on, so guessing would lock people out."""
    first = _make_provider(env)
    second = _make_provider(env, provider_key="second", issuer="https://idp2.link.test")
    _activate(env["session"], env["settings"], first)
    _activate(env["session"], env["settings"], second)
    user = _linked_user(env, "ambiguous@link.test")
    assert sso_required_for_user(env["session"], user=user) is None


def test_a_disabled_provider_never_requires_sso(env):
    provider = _make_provider(env, allow_local_fallback=False)
    assert provider.status == "disabled"
    user = _linked_user(env, "still-local@link.test")
    assert sso_required_for_user(env["session"], user=user) is None


def test_disabling_a_provider_is_allowed_even_with_no_metadata(env):
    """Disabling is the emergency lever: it must never be gated."""
    provider = _make_provider(env)
    _activate(env["session"], env["settings"], provider)
    disabled = set_provider_status(
        env["session"],
        env["settings"],
        organisation_id=env["org"].id,
        actor_id=env["admin"].id,
        provider=provider,
        enable=False,
        metadata=None,
        expected_version=None,
    )
    assert disabled.status == "disabled"
    assert disabled.disabled_at is not None


def test_enabling_without_validated_metadata_is_refused(env):
    from app.domain.diagnostics import CatDomainError

    provider = _make_provider(env)
    with pytest.raises(CatDomainError) as excinfo:
        set_provider_status(
            env["session"],
            env["settings"],
            organisation_id=env["org"].id,
            actor_id=env["admin"].id,
            provider=provider,
            enable=True,
            metadata=None,
            expected_version=None,
        )
    assert excinfo.value.http_status == 409


def test_enabling_a_disabled_policy_provider_is_refused(env):
    from app.domain.diagnostics import CatDomainError

    provider = _make_provider(env, link_policy="disabled", allow_local_fallback=True)
    from app.identity.oidc import parse_discovery_document

    metadata = parse_discovery_document(
        {
            "issuer": provider.issuer,
            "authorization_endpoint": f"{provider.issuer}/authorize",
            "token_endpoint": f"{provider.issuer}/token",
            "jwks_uri": f"{provider.issuer}/jwks",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"],
        },
        expected_issuer=provider.issuer,
    )
    with pytest.raises(CatDomainError):
        set_provider_status(
            env["session"],
            env["settings"],
            organisation_id=env["org"].id,
            actor_id=env["admin"].id,
            provider=provider,
            enable=True,
            metadata=metadata,
            expected_version=None,
        )


# ══════════════════════════════════════════════════════════════════════════════
# Unlinking
# ══════════════════════════════════════════════════════════════════════════════


def test_unlinking_revokes_sessions_when_asked(env):
    provider = _make_provider(env)
    user = _linked_user(env, "unlink-me@link.test")
    link = IdentityLink(
        organisation_id=env["org"].id,
        provider_id=provider.id,
        user_id=user.id,
        issuer=provider.issuer,
        subject="unlink-subject",
        created_at=NOW,
    )
    env["session"].add(link)
    env["session"].flush()
    _, session_row = create_user_session(
        env["session"], user, env["settings"], ip_masked="", user_agent_summary="pytest"
    )
    assert session_row.revoked_at is None
    unlink_identity(
        env["session"],
        env["settings"],
        organisation_id=env["org"].id,
        actor_id=env["admin"].id,
        link_id=link.id,
        reason="device lost",
        revoke_sessions=True,
    )
    env["session"].refresh(session_row)
    assert session_row.revoked_at is not None
    assert session_row.revoked_reason == "identity_link_revoked"


def test_unlinking_the_only_sign_in_path_is_refused(env):
    """Unlinking would be a deactivation nobody described as one, so it must be an explicit deactivation."""
    from app.domain.diagnostics import CatDomainError

    provider = _make_provider(env, allow_local_fallback=False)
    _activate(env["session"], env["settings"], provider)
    user = User(
        organisation_id=env["org"].id,
        email="passwordless@link.test",
        display_name="Passwordless",
        role="translator",
        password_hash=None,  # provisioned through SSO; no local credential
        is_active=True,
    )
    env["session"].add(user)
    env["session"].flush()
    link = IdentityLink(
        organisation_id=env["org"].id,
        provider_id=provider.id,
        user_id=user.id,
        issuer=provider.issuer,
        subject="only-way-in",
        created_at=NOW,
    )
    env["session"].add(link)
    env["session"].flush()
    with pytest.raises(CatDomainError) as excinfo:
        unlink_identity(
            env["session"],
            env["settings"],
            organisation_id=env["org"].id,
            actor_id=env["admin"].id,
            link_id=link.id,
            reason="cleanup",
            revoke_sessions=False,
        )
    assert excinfo.value.http_status == 409
    assert "no way to sign in" in excinfo.value.message


# ══════════════════════════════════════════════════════════════════════════════
# Open-redirect guard
# ══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("/projects/abc", "/projects/abc"),
        ("/projects/abc?tab=qa#seg", "/projects/abc?tab=qa#seg"),
        (None, "/"),
        ("", "/"),
        ("//evil.test/path", "/"),
        ("/\\evil.test", "/"),
        ("https://evil.test", "/"),
        ("javascript:alert(1)", "/"),
        ("/path\r\nSet-Cookie: x=1", "/"),
        ("/path\x00", "/"),
        ("relative/path", "/"),
        ("/" + "a" * 600, "/"),
    ],
)
def test_return_path_is_sanitised_to_a_same_origin_absolute_path(raw, expected):
    assert sanitize_return_path(raw) == expected
