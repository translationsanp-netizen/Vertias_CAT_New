"""Phase 24 — OIDC federation service: provider governance, authorization, callback and account linking.

This module owns the two decisions that make federated login safe, and it owns them in one place so that
there is exactly one answer to each:

1. **Which provider may speak for which tenant** — :func:`resolve_provider_for_tenant`. An authorization
   request names a *tenant* and either an explicit provider key or nothing (the tenant's single active
   provider). It never names an issuer, a client id, or a redirect URI chosen by the caller.
2. **Which platform user an external identity becomes** — :func:`resolve_or_link_identity`. This is the
   account-takeover surface, and the policy is deliberately conservative:

   ==================  ==========================================================================
   ``link_policy``      behaviour on a first federated sign-in
   ==================  ==========================================================================
   ``disabled``         Federation is not offered at all; a callback is refused before it starts.
   ``existing_only``    Only an already-linked identity may sign in. No linking, no provisioning.
   ``verified_email``   An unlinked identity may bind to an existing user **only** when the provider
                        asserts ``email_verified: true``, the configuration additionally requires it,
                        exactly one user in this tenant matches, that user is active, and the identity is
                        not already linked to somebody else.
   ``auto_provision``   An unlinked identity with a verified email that matches nobody creates a
                        **new** user with the tenant's default role — it never adopts an existing one.
   ==================  ==========================================================================

   The asymmetry between the last two rows is the point: "link to an existing account" is the dangerous
   operation, so it happens only under the strict verification path, and "create a new account" is the safe
   operation, so it is available under the policy that explicitly opts into provisioning.

What this module reuses rather than reimplements
----------------------------------------------
* **Sessions**: :func:`app.security.auth.create_user_session` — the same raw token format, the same hashed
  storage, the same expiry. A federated session is not a second kind of session.
* **MFA**: :func:`app.services.mfa_service.evaluate_login_mfa_gate_in_tx` — the same pre-session gate, the
  same challenge token and hence the same ``POST /api/v1/auth/login/mfa`` completion endpoint. A federated
  login that must satisfy MFA gets an ordinary MFA challenge, not a bespoke one.
* **RBAC**: the role on the user row is authoritative and federation never writes it. ``link_policy`` can
  create a user at the tenant's default role; nothing here can promote one.
* **Audit**: :func:`app.services.security_audit_service.record_auth_security_event` for everything an
  attacker or an auditor cares about, and :func:`app.services.audit_service.record_audit_event` for
  configuration governance. No new ledger.
* **Sessions/revocation**: :func:`app.security.auth.revoke_user_sessions` on deactivation.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping
from urllib.parse import urlencode, urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    IdentityAuthState,
    IdentityLink,
    IdentityProvider,
    Organisation,
    User,
    UserSession,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.identity.oidc import (
    JwksCache,
    OidcError,
    ProviderMetadata,
    discovery_url_for,
    generate_pkce_verifier,
    normalize_issuer,
    parse_discovery_document,
    pkce_challenge_for,
    verify_id_token,
)
from app.identity.secrets import (
    decrypt_client_secret,
    encrypt_client_secret,
    secret_needs_rotation,
)
from app.security.auth import create_user_session, revoke_user_sessions
from app.services.audit_service import record_audit_event
from app.services.security_audit_service import (
    ClientRequestMetadata,
    record_auth_security_event,
)

#: How long an authorization may stay in flight. Short, because it bounds how long a stolen `state` row is
#: useful and how many rows can accumulate: a user who abandons a sign-in leaves one row for five minutes.
AUTHORIZATION_TTL_SECONDS = 300

#: The only claims this service reads from an id_token. Kept explicit so an attribute-allow-list review has
#: exactly one place to look, and so a provider returning extra claims cannot smuggle anything into metadata.
ALLOWED_LINK_CLAIMS: frozenset[str] = frozenset(
    {"iss", "sub", "aud", "exp", "iat", "nonce", "email", "email_verified", "name", "auth_time", "azp"}
)

#: Maximum length of the post-login `return_path` we will redirect to. Long enough for a deep link, short
#: enough that it cannot be used to smuggle a payload.
MAX_RETURN_PATH_LENGTH = 512

#: Policies in which federation may be used at all.
_ACTIVE_LINK_POLICIES = frozenset({"existing_only", "verified_email", "auto_provision"})

#: Roles that always retain local password login even when the tenant mandates SSO. See
#: :func:`sso_required_for_user` for why this cannot be an escalation.
_SSO_BREAK_GLASS_ROLES = frozenset({"platform_admin", "admin"})


class FederationRefused(Exception):
    """An authentication refusal whose reason is safe to record in audit metadata."""

    def __init__(self, reason: str, message: str, *, http_status: int = 400) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason = reason
        self.message = message
        self.http_status = http_status


# ── Provider resolution & governance ───────────────────────────────────────────


def _now() -> datetime:
    return utcnow()


def get_provider(
    session: Session, *, organisation_id: str, provider_id: str
) -> IdentityProvider:
    """Load one provider **scoped to a tenant**. A provider id from another tenant is a 404, not a 403."""
    row = session.scalar(
        select(IdentityProvider).where(
            IdentityProvider.id == provider_id,
            IdentityProvider.organisation_id == organisation_id,
        )
    )
    if row is None:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_NOT_FOUND,
            "No such identity provider in this organisation.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=404,
            recovery_hint="Refresh the provider list; the provider may have been removed.",
        )
    return row


def list_providers(session: Session, *, organisation_id: str) -> list[IdentityProvider]:
    return list(
        session.scalars(
            select(IdentityProvider)
            .where(IdentityProvider.organisation_id == organisation_id)
            .order_by(IdentityProvider.created_at.asc(), IdentityProvider.id.asc())
        )
    )


def resolve_provider_for_tenant(
    session: Session,
    *,
    organisation_slug: str | None,
    provider_key: str | None,
) -> tuple[Organisation, IdentityProvider]:
    """Resolve the tenant and its provider for a login initiation.

    Only *active* providers are returned. The tenant is resolved from an explicit slug because the login
    page must work before anyone is authenticated; an unknown slug and a tenant with no SSO configured are
    deliberately indistinguishable to the caller (both are "SSO is not available"), so this endpoint cannot be
    used to enumerate tenants or to learn which of them have federation.
    """
    unavailable = CatDomainError(
        DiagnosticErrorCode.IDENTITY_PROVIDER_NOT_FOUND,
        "Single sign-on is not available for that organisation.",
        stage=ProcessingStage.UPLOAD_STREAM,
        http_status=404,
        recovery_hint="Check the organisation slug, or sign in with your local account.",
    )
    if not organisation_slug or not organisation_slug.strip():
        raise unavailable
    org = session.scalar(
        select(Organisation).where(Organisation.slug == organisation_slug.strip().lower())
    )
    if org is None:
        raise unavailable
    stmt = select(IdentityProvider).where(
        IdentityProvider.organisation_id == org.id,
        IdentityProvider.status == "active",
    )
    if provider_key and provider_key.strip():
        stmt = stmt.where(IdentityProvider.provider_key == provider_key.strip())
    providers = list(session.scalars(stmt.order_by(IdentityProvider.created_at.asc())))
    if not providers:
        raise unavailable
    if len(providers) > 1:
        # Ambiguity is refused rather than guessed. Silently picking one would mean a tenant with two
        # providers could never be sure which one an unqualified link used.
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_CONFLICT,
            "This organisation has more than one active identity provider; specify which one to use.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Retry with the provider key of the identity provider you intend to use.",
            diagnostics={"provider_keys": sorted(p.provider_key for p in providers)},
        )
    provider = providers[0]
    if provider.link_policy not in _ACTIVE_LINK_POLICIES:
        raise unavailable
    return org, provider


def sso_required_for_user(session: Session, *, user: User) -> IdentityProvider | None:
    """Return the tenant's active provider when this user is **required** to use SSO.

    "Required" means: the tenant has exactly one active provider, and that provider does not permit local
    password login as a fallback. This is the function local login consults, and its two conservative
    choices are deliberate:

    * **Two active providers means SSO is not required.** There is no unambiguous way to insist a user use
      "their" provider, and guessing would lock people out.
    * **``allow_local_fallback`` unset means required** for every role except the break-glass roles. The
      default is *not* to keep a password door open, because that would make "we enabled SSO" a claim the
      platform does not actually enforce.

    A break-glass path always remains: ``platform_admin`` and ``admin`` accounts always keep local password
    login (see the exemption below for why that cannot be an escalation). Recovery is never contingent on the
    identity provider being up.
    """
    if user.role in _SSO_BREAK_GLASS_ROLES:
        # Administrators are the break-glass path and are never forced through SSO, for a reason that is
        # strictly about recoverability: an identity-provider outage would otherwise leave a tenant with nobody
        # able to disable the provider, and the platform would have made itself unrecoverable *by configuration*.
        #
        # The exemption grants no authority that the role does not already have. ``admin`` is exactly the role
        # permitted to configure federation and to flip ``allow_local_fallback``, so an administrator choosing
        # to sign in with a password rather than SSO is not bypassing a control — they own the control. The
        # requirement ("enforce per-org SSO without locking out recovery admins") is satisfied without
        # weakening enforcement for the roles it exists for.
        return None
    providers = list(
        session.scalars(
            select(IdentityProvider).where(
                IdentityProvider.organisation_id == user.organisation_id,
                IdentityProvider.status == "active",
            )
        )
    )
    if len(providers) != 1:
        return None
    provider = providers[0]
    if provider.allow_local_fallback:
        return None
    if provider.link_policy not in _ACTIVE_LINK_POLICIES:
        return None
    return provider


@dataclass(frozen=True)
class ProviderInput:
    """A validated provider configuration write."""

    provider_key: str
    display_name: str
    issuer: str
    client_id: str
    client_secret: str | None
    scopes: str
    link_policy: str
    email_claim: str
    name_claim: str
    subject_claim: str
    mfa_requirement: str
    allow_local_fallback: bool
    require_verified_email: bool


def _validate_claim_name(raw: str, field_name: str) -> str:
    """Claim names are dotted JSON paths we will read; restrict them to what a claim can legally be."""
    candidate = (raw or "").strip()
    if not candidate or len(candidate) > 64:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            f"The {field_name} must be a non-empty claim name of at most 64 characters.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Use the claim name your provider publishes, for example 'email' or 'name'.",
        )
    if not re.match(r"^[A-Za-z0-9_.:\-]+$", candidate):
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            f"The {field_name} contains characters that cannot appear in a claim name.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Use letters, digits, dots, colons, dashes or underscores only.",
        )
    return candidate


def _validate_provider_input(payload: ProviderInput, *, existing: IdentityProvider | None) -> ProviderInput:
    """Validate a provider write, refusing the configurations that would be unsafe rather than unhelpful."""
    key = (payload.provider_key or "").strip()
    if not key or len(key) > 64:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "The provider key must be 1–64 characters.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Use a short stable slug such as 'okta' or 'entra'.",
        )
    if not re.match(r"^[a-z0-9][a-z0-9_-]*$", key):
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "The provider key must be lowercase letters, digits, dashes or underscores.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Use a short stable slug such as 'okta' or 'entra'.",
        )
    try:
        issuer = normalize_issuer(payload.issuer)
    except OidcError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            f"The issuer is not acceptable: {exc.message}",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Use the https issuer URL your provider publishes in its discovery document.",
            diagnostics={"reason": exc.reason},
        ) from exc

    client_id = (payload.client_id or "").strip()
    if not client_id or len(client_id) > 256:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "The client id must be 1–256 characters.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Copy the client (application) id from your identity provider.",
        )

    if payload.link_policy not in {"disabled", "existing_only", "verified_email", "auto_provision"}:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "Unknown account-linking policy.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Choose disabled, existing_only, verified_email or auto_provision.",
        )
    if payload.mfa_requirement not in {"inherit", "require", "off"}:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "Unknown MFA requirement.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Choose inherit, require or off.",
        )
    if payload.link_policy == "verified_email" and not payload.require_verified_email:
        # This combination is the takeover path: link on an email the provider never verified. It is not a
        # configuration we are willing to save, because an operator choosing `verified_email` has already
        # said the email is the only evidence available.
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "The 'verified_email' linking policy requires verified-email enforcement.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Enable verified-email enforcement, or choose a different linking policy.",
        )
    if payload.link_policy == "disabled" and not payload.allow_local_fallback:
        # Federation disabled + no local fallback = nobody can sign in at all.
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "Federation cannot be disabled while local login fallback is also disabled.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Enable local login fallback, or enable a linking policy.",
        )

    scopes = " ".join((payload.scopes or "").split()) or "openid email profile"
    scope_set = set(scopes.split(" "))
    if "openid" not in scope_set:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "The 'openid' scope is required for an OIDC provider.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Add 'openid' to the requested scopes.",
        )
    if "offline_access" in scope_set:
        # We never store refresh tokens, so asking for offline access would obtain a credential we would have
        # to either discard (pointless) or protect (a new secret class). Refuse it explicitly.
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "The 'offline_access' scope is not supported; this platform never stores refresh tokens.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Remove 'offline_access' from the requested scopes.",
        )
    if len(scopes) > 512:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "The scope list is too long.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
        )

    if existing is None and not (payload.client_secret and payload.client_secret.strip()):
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "A client secret is required when creating an identity provider.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Enter the client secret issued by your identity provider.",
        )

    return ProviderInput(
        provider_key=key,
        display_name=(payload.display_name or "").strip()[:160] or key,
        issuer=issuer,
        client_id=client_id,
        client_secret=(payload.client_secret.strip() if payload.client_secret else None),
        scopes=scopes,
        link_policy=payload.link_policy,
        email_claim=_validate_claim_name(payload.email_claim, "email claim"),
        name_claim=_validate_claim_name(payload.name_claim, "name claim"),
        subject_claim=_validate_claim_name(payload.subject_claim, "subject claim"),
        mfa_requirement=payload.mfa_requirement,
        allow_local_fallback=bool(payload.allow_local_fallback),
        require_verified_email=bool(payload.require_verified_email),
    )


def provider_audit(
    session: Session,
    *,
    actor_id: str | None,
    organisation_id: str,
    provider: IdentityProvider,
    action: str,
    summary: str,
    metadata: Mapping[str, Any] | None = None,
    settings: Settings | None = None,
    client_meta: ClientRequestMetadata | None = None,
) -> None:
    """Record a provider change on **both** ledgers.

    ``audit_events`` answers "what changed in this tenant"; ``auth_security_events`` answers "what happened to
    authentication". A provider enable/disable is both, and writing only one would leave one of the two
    questions unanswerable. Neither write contains the client secret.
    """
    safe_metadata = dict(metadata or {})
    # Belt and braces: even though callers never pass it, strip anything secret-shaped before it is stored.
    for forbidden in ("client_secret", "secret", "token", "password"):
        safe_metadata.pop(forbidden, None)
    safe_metadata.setdefault("provider_key", provider.provider_key)
    safe_metadata.setdefault("issuer", provider.issuer)
    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        # Namespaced exactly like the security event beside it, so a single audit query can find both halves of
        # one provider change without string-matching two vocabularies.
        action=f"identity.provider.{action}",
        entity_type="identity_provider",
        entity_id=provider.id,
        summary=summary,
        metadata=safe_metadata,
    )
    if settings is not None:
        record_auth_security_event(
            session,
            settings,
            event_type=f"identity.provider.{action}",
            outcome="success",
            organisation_id=organisation_id,
            actor_id=actor_id,
            client_meta=client_meta,
            metadata=safe_metadata,
        )


def create_provider(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str,
    payload: ProviderInput,
    client_meta: ClientRequestMetadata | None = None,
) -> IdentityProvider:
    """Create a provider. New providers are **always disabled**, whatever the payload asks for."""
    validated = _validate_provider_input(payload, existing=None)
    now = _now()
    row = IdentityProvider(
        organisation_id=organisation_id,
        provider_key=validated.provider_key,
        display_name=validated.display_name,
        issuer=validated.issuer,
        client_id=validated.client_id,
        scopes=validated.scopes,
        # Disabled by default: a provider becomes live only through an explicit, audited enable after a
        # successful discovery check. This is the phase's "providers disabled by default" requirement
        # expressed as a property of the code rather than of a caller's discipline.
        status="disabled",
        link_policy=validated.link_policy,
        email_claim=validated.email_claim,
        name_claim=validated.name_claim,
        subject_claim=validated.subject_claim,
        require_verified_email=validated.require_verified_email,
        mfa_requirement=validated.mfa_requirement,
        allow_local_fallback=validated.allow_local_fallback,
        version=1,
        created_by_id=actor_id,
        updated_by_id=actor_id,
        disabled_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()

    version, nonce, ciphertext = encrypt_client_secret(
        settings,
        organisation_id=organisation_id,
        provider_id=row.id,
        raw_secret=validated.client_secret or "",
    )
    row.client_secret_key_version = version
    row.client_secret_nonce = nonce
    row.client_secret_ciphertext = ciphertext
    session.flush()

    provider_audit(
        session,
        actor_id=actor_id,
        organisation_id=organisation_id,
        provider=row,
        action="created",
        summary=f"Identity provider '{row.provider_key}' created (disabled).",
        metadata={"link_policy": row.link_policy, "status": row.status},
        settings=settings,
        client_meta=client_meta,
    )
    return row


def update_provider(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str,
    provider: IdentityProvider,
    payload: ProviderInput,
    expected_version: int | None,
    client_meta: ClientRequestMetadata | None = None,
) -> IdentityProvider:
    """Update a provider with optimistic concurrency.

    ``expected_version`` is required in practice: two administrators editing the same provider is exactly the
    "concurrent config change with a stale version" the phase asks to be tested. A stale version is a 409 and
    nothing is written.

    Changing the issuer is refused while any identity link exists. Links store ``(issuer, subject)``, so
    re-pointing the issuer would either orphan every link or — worse — silently reinterpret existing subjects
    as belonging to a different identity provider.
    """
    if expected_version is not None and int(expected_version) != int(provider.version):
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_CONFLICT,
            "This identity provider was changed by somebody else; reload and try again.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Reload the provider configuration, review the current values and re-apply.",
            diagnostics={
                "expected_version": int(expected_version),
                "current_version": int(provider.version),
            },
        )
    validated = _validate_provider_input(payload, existing=provider)

    if validated.issuer != provider.issuer:
        link_count = session.scalar(
            select(func.count())
            .select_from(IdentityLink)
            .where(
                IdentityLink.provider_id == provider.id,
                IdentityLink.revoked_at.is_(None),
            )
        )
        if link_count:
            raise CatDomainError(
                DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
                "The issuer cannot be changed while identity links exist for this provider.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=409,
                recovery_hint=(
                    "Unlink the federated identities first, or create a new provider for the new issuer and "
                    "disable this one."
                ),
                diagnostics={"active_links": int(link_count)},
            )

    changing_key = validated.provider_key != provider.provider_key
    if changing_key and provider.status == "active":
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "The provider key cannot be changed while the provider is active.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Disable the provider, change its key, then enable it again.",
        )

    provider.provider_key = validated.provider_key
    provider.display_name = validated.display_name
    provider.issuer = validated.issuer
    provider.client_id = validated.client_id
    provider.scopes = validated.scopes
    provider.link_policy = validated.link_policy
    provider.email_claim = validated.email_claim
    provider.name_claim = validated.name_claim
    provider.subject_claim = validated.subject_claim
    provider.require_verified_email = validated.require_verified_email
    provider.mfa_requirement = validated.mfa_requirement
    provider.allow_local_fallback = validated.allow_local_fallback
    provider.updated_by_id = actor_id
    provider.updated_at = _now()

    if validated.client_secret:
        version, nonce, ciphertext = encrypt_client_secret(
            settings,
            organisation_id=organisation_id,
            provider_id=provider.id,
            raw_secret=validated.client_secret,
        )
        provider.client_secret_key_version = version
        provider.client_secret_nonce = nonce
        provider.client_secret_ciphertext = ciphertext

    # The version is what a stale writer compares against, so it must advance on every accepted write —
    # including a write that only rotated the secret.
    provider.version = int(provider.version) + 1
    session.flush()

    provider_audit(
        session,
        actor_id=actor_id,
        organisation_id=organisation_id,
        provider=provider,
        action="updated",
        summary=f"Identity provider '{provider.provider_key}' updated.",
        metadata={
            "link_policy": provider.link_policy,
            "status": provider.status,
            "secret_rotated": bool(validated.client_secret),
            "version": provider.version,
        },
        settings=settings,
        client_meta=client_meta,
    )
    return provider


def set_provider_status(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str,
    provider: IdentityProvider,
    enable: bool,
    metadata: ProviderMetadata | None,
    expected_version: int | None,
    client_meta: ClientRequestMetadata | None = None,
) -> IdentityProvider:
    """Enable or disable a provider.

    Enabling requires successful discovery validation. "Discovery worked" is a precondition rather than a
    warning because an enabled provider whose metadata is wrong is a tenant whose users cannot sign in — and
    they will blame the platform, not the configuration.

    Disabling is always allowed and always immediate: it is the emergency lever. It does *not* revoke existing
    sessions (an already-authenticated user keeps working until their session expires), because a provider
    outage should not sign everybody out mid-task; revocation is a separate, explicit, audited action.
    """
    if expected_version is not None and int(expected_version) != int(provider.version):
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_CONFLICT,
            "This identity provider was changed by somebody else; reload and try again.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Reload the provider configuration and re-apply the change.",
        )
    now = _now()
    if enable:
        if provider.link_policy == "disabled":
            raise CatDomainError(
                DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
                "A provider with the 'disabled' linking policy cannot be enabled.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=400,
                recovery_hint="Choose a linking policy that permits sign-in before enabling the provider.",
            )
        if metadata is None:
            raise CatDomainError(
                DiagnosticErrorCode.IDENTITY_PROVIDER_UNREACHABLE,
                "The provider's discovery document could not be validated, so it cannot be enabled.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=409,
                recovery_hint="Run the configuration check and resolve the reported problem first.",
            )
        if provider.status != "active":
            provider.status = "active"
            provider.disabled_at = None
            action = "enabled"
    else:
        if provider.status != "disabled":
            provider.status = "disabled"
            provider.disabled_at = now
            action = "disabled"
    provider.updated_by_id = actor_id
    provider.updated_at = now
    provider.version = int(provider.version) + 1
    session.flush()
    provider_audit(
        session,
        actor_id=actor_id,
        organisation_id=organisation_id,
        provider=provider,
        action=action,
        summary=f"Identity provider '{provider.provider_key}' {action}.",
        metadata={"status": provider.status, "version": provider.version},
        settings=settings,
        client_meta=client_meta,
    )
    return provider


# ── Authorization initiation ──────────────────────────────────────────────────


@dataclass(frozen=True)
class AuthorizationStart:
    """Everything a caller needs to redirect a browser to the identity provider.

    ``browser_binding`` is the one field that must **not** reach the provider or any response body: it is set
    as an HttpOnly cookie on the initiating browser and presented again at the callback, where its hash is
    compared with the value stored on the state row.
    """

    authorization_url: str
    state: str
    expires_at: datetime
    provider_display_name: str
    organisation_slug: str
    browser_binding: str = ""


def build_redirect_uri(settings: Settings, *, provider_key: str) -> str:
    """The **only** callback URL this platform will ever use.

    It is derived from configured server state, never from a request parameter. "No arbitrary callback URLs"
    is therefore a structural property: there is no code path that accepts a redirect URI from a caller, and
    the identity provider is given the value from this function. A provider that has been registered with a
    different callback fails at the provider, not silently here.

    It is built from the **API** origin (``settings.api_origin()``), never from the frontend's. In the
    approved deployment the two are different hosts — Cloudflare Pages serves the application and Render
    serves this API — and the identity provider must redirect to the service that holds the authorization
    state, the PKCE verifier and the client secret. Using the application's origin here would send the user,
    the code and the state to a static host.
    """
    base = settings.api_origin()
    if not base:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "Single sign-on cannot start: this API's public origin is not configured.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=503,
            recovery_hint=(
                "Set TMU_CAT_PUBLIC_BACKEND_ORIGIN to the API's public origin (Render), or "
                "TMU_CAT_PUBLIC_APP_BASE_URL for a single-origin deployment."
            ),
        )
    # The provider key is validated to `[a-z0-9_-]`, so it is safe in a path segment, and keeping it in the
    # path means the callback handler can find the provider without trusting a query parameter.
    #
    # The public callback is the *browser* form of the callback — the form the redirect-mode service actually
    # produces (`redirect=1`). Review round 4 found this the other way round: the URL registered with every
    # identity provider was the JSON form, so a real sign-in ended with the browser rendering an API response
    # containing a session token, and the frontend's redemption code could never run at all. The two forms are
    # the same route; the query parameter is what selects the navigation the browser journey needs.
    return f"{base}/api/v1/auth/sso/{provider_key}/callback?redirect=1"


def sanitize_return_path(raw: str | None) -> str:
    """Reduce a post-login deep link to a safe, same-origin, absolute path.

    Anything that is not a plain absolute path becomes ``/``: a full URL, a protocol-relative ``//host``, a
    ``javascript:`` URL, a backslash-laden path a browser might reinterpret, or a control character. This is
    the open-redirect guard, and it is applied on the way *in* (before the value is stored) as well as on the
    way out.
    """
    candidate = (raw or "").strip()
    if not candidate or len(candidate) > MAX_RETURN_PATH_LENGTH:
        return "/"
    if not candidate.startswith("/"):
        return "/"
    if candidate.startswith("//") or candidate.startswith("/\\"):
        return "/"
    if "\\" in candidate or any(ord(ch) < 0x20 or ch == "\x7f" for ch in candidate):
        return "/"
    if any(ch in candidate for ch in ("\r", "\n", "\t")):
        return "/"
    parts = urlsplit(candidate)
    if parts.scheme or parts.netloc:
        return "/"
    return candidate


def start_authorization(
    session: Session,
    settings: Settings,
    *,
    metadata: ProviderMetadata,
    provider: IdentityProvider,
    organisation_slug: str,
    return_path: str | None,
    now: datetime | None = None,
) -> AuthorizationStart:
    """Create a one-time authorization state and return the provider's authorize URL.

    The state is stored as a hash. The nonce and PKCE verifier are stored in plaintext because the server must
    present them *to the provider* during the exchange and re-derive the challenge; they are not credentials
    the browser holds. Note what is **not** here: no `client_secret` in the URL, no `code_verifier` in the URL,
    no `nonce` echoed to the client.
    """
    moment = ensure_utc(now) or _now()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = generate_pkce_verifier()
    # The browser transaction secret. It is deliberately *not* the `state`: `state` is handed to the identity
    # provider and comes back through a redirect, so it is visible to the provider and to any proxy in between.
    # This value never leaves the browser↔platform channel, which is what makes it able to prove *which*
    # browser started the flow.
    browser_binding = secrets.token_urlsafe(32)
    redirect_uri = build_redirect_uri(settings, provider_key=provider.provider_key)
    expires_at = moment + timedelta(seconds=AUTHORIZATION_TTL_SECONDS)

    row = IdentityAuthState(
        organisation_id=provider.organisation_id,
        provider_id=provider.id,
        state_hash=hashlib.sha256(state.encode("utf-8")).hexdigest(),
        browser_binding_hash=_binding_hash(browser_binding),
        nonce=nonce[:128],
        code_verifier=verifier,
        redirect_uri=redirect_uri[:512],
        return_path=sanitize_return_path(return_path),
        expires_at=expires_at,
        created_at=moment,
    )
    session.add(row)

    # Opportunistic pruning: authorization states are short-lived and are not evidence, so old rows are
    # deleted rather than retained. Bounded by the same row we just inserted so this is never a table scan of
    # unbounded work.
    session.flush()
    _prune_expired_states(session, now=moment)

    params = {
        "response_type": "code",
        "client_id": provider.client_id,
        "redirect_uri": redirect_uri,
        "scope": provider.scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": pkce_challenge_for(verifier),
        "code_challenge_method": "S256",
    }
    if metadata.scopes_supported and "email" not in metadata.scopes_supported:
        # The provider does not offer `email`; the configuration is unusable for linking, and discovering that
        # at the callback would be a confusing failure. Surface it now.
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_METADATA_INVALID,
            "The identity provider does not advertise the 'email' scope, which is required for account linking.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Configure a provider that issues email claims, or choose a different provider.",
        )
    return AuthorizationStart(
        authorization_url=f"{metadata.authorization_endpoint}?{urlencode(params)}",
        state=state,
        expires_at=expires_at,
        provider_display_name=provider.display_name or provider.provider_key,
        organisation_slug=organisation_slug,
        browser_binding=browser_binding,
    )


def _prune_expired_states(session: Session, *, now: datetime) -> None:
    """Delete expired authorization states. Called on initiation, where the cost is already paid."""
    stale = list(
        session.scalars(
            select(IdentityAuthState).where(IdentityAuthState.expires_at < now).limit(200)
        )
    )
    for row in stale:
        session.delete(row)


def _binding_hash(raw: str) -> str:
    """Hash a browser binding secret. Domain-separated from `state`, so one cannot be substituted for the other."""
    return hashlib.sha256(b"tmu-cat-sso-browser-binding\x00" + raw.encode("utf-8")).hexdigest()


def consume_authorization_state(
    session: Session,
    *,
    raw_state: str,
    browser_binding: str | None = None,
    now: datetime | None = None,
) -> IdentityAuthState:
    """Look up, **browser-check**, and **atomically consume** an authorization state.

    Two independent properties are enforced, and neither substitutes for the other:

    * **the state is bound to the browser that started the flow.** The row stores the hash of a secret that was
      set as an HttpOnly cookie on that browser and never travelled through the identity provider. A callback
      that presents a valid `state` without that cookie is refused with ``browser_mismatch``. This is what
      defeats login CSRF: an attacker who obtains a callback URL (their own authorization, their own account)
      cannot make a victim's browser complete it, and an attacker who captures a victim's callback cannot
      complete it in their own browser.
    * **the state is single-use.** Replay protection is a conditional `UPDATE ... WHERE consumed_at IS NULL`
      whose rowcount is the fence: two concurrent callbacks carrying the same state race, and exactly one wins.
      This is the same discipline the platform's lease acquisition uses.

    The browser check happens **before** the row is consumed, so a mismatched callback does not burn a state the
    legitimate browser may still be about to present.
    """
    moment = ensure_utc(now) or _now()
    if not isinstance(raw_state, str) or not raw_state.strip():
        raise FederationRefused("state_missing", "The authorization response carried no state.")
    state_hash = hashlib.sha256(raw_state.strip().encode("utf-8")).hexdigest()

    row = session.scalar(
        select(IdentityAuthState).where(IdentityAuthState.state_hash == state_hash)
    )
    if row is None:
        raise FederationRefused("state_unknown", "The authorization state is not recognised.")
    if ensure_utc(row.expires_at) is None or ensure_utc(row.expires_at) < moment:
        raise FederationRefused("state_expired", "The authorization state has expired.")

    # ── The browser binding, checked before anything is consumed ─────────────
    presented = (browser_binding or "").strip()
    if not presented:
        # A callback with no binding cookie at all is the cross-browser case: the state is real, but it was not
        # issued to this browser. Recorded separately from a *wrong* cookie so an operator can tell "a link was
        # pasted into another browser" from "something is rewriting our cookies".
        raise FederationRefused(
            "browser_binding_missing",
            "This sign-in attempt was started in a different browser.",
        )
    if not secrets.compare_digest(_binding_hash(presented), row.browser_binding_hash or ""):
        raise FederationRefused(
            "browser_binding_mismatch",
            "This sign-in attempt was started in a different browser.",
        )

    from sqlalchemy import update as _update

    result = session.execute(
        _update(IdentityAuthState)
        .where(
            IdentityAuthState.id == row.id,
            IdentityAuthState.consumed_at.is_(None),
        )
        .values(consumed_at=moment)
    )
    if result.rowcount != 1:
        # Somebody else consumed it first — this is the replayed-callback case.
        raise FederationRefused("state_replayed", "The authorization state has already been used.")
    session.flush()
    session.refresh(row)
    return row


# ── Identity resolution (the account-linking decision) ───────────────────────


@dataclass(frozen=True)
class IdentityResolution:
    """The outcome of matching a verified external identity to a platform user."""

    user: User
    link: IdentityLink
    created_user: bool
    linked_existing: bool


def _default_role_for_tenant(session: Session, *, organisation_id: str) -> str:
    """The role a newly provisioned user receives: the least-privileged interactive role.

    ``translator`` is the platform's default for a new user (``User.role`` default), so auto-provisioning
    produces exactly what an administrator creating a user by hand would produce. It is read from the model
    default rather than hardcoded here so the two can never drift.
    """
    column = User.__table__.c.role
    default = getattr(column, "default", None)
    arg = getattr(default, "arg", None)
    if isinstance(arg, str) and arg:
        return arg
    return "translator"


def resolve_or_link_identity(
    session: Session,
    settings: Settings,
    *,
    provider: IdentityProvider,
    claims: Mapping[str, Any],
    client_meta: ClientRequestMetadata | None,
    now: datetime | None = None,
) -> IdentityResolution:
    """Turn a **verified** claim set into a platform user, or refuse.

    Preconditions, all established by the caller before this function runs: the signature verified against
    the provider's own JWKS, the issuer/audience/nonce/expiry were validated, and the state was consumed
    exactly once. This function therefore reasons only about *identity*, and every branch below is a security
    decision rather than a lookup:

    1. **An existing active link wins.** It is the authorisation of record; nothing in the token can move a
       subject to a different user.
    2. **A revoked link is a refusal, not a re-link.** An administrator who unlinked an identity intended that
       person to stop using it. Silently re-linking on the next sign-in would undo the decision.
    3. **``existing_only`` never links.** It is the policy for tenants who provision accounts themselves.
    4. **``verified_email`` links only under strict conditions** — provider-asserted and configuration-required
       verification, a *single* matching user in this tenant, that user active, and no existing link for
       either side. Any ambiguity is a refusal, because choosing between two candidates is guessing.
    5. **``auto_provision`` creates, never adopts.** If the email matches an existing unlinked user, this
       function refuses rather than linking: adoption is what policy 4 is for, under its stricter rules.
    """
    moment = ensure_utc(now) or _now()
    subject = claims.get("sub")
    issuer = claims.get("iss")
    if not isinstance(subject, str) or not subject:
        raise FederationRefused("subject_missing", "The identity provider returned no subject.")
    if not isinstance(issuer, str) or not issuer:
        raise FederationRefused("issuer_missing", "The identity provider returned no issuer.")

    # ── 1. An existing link is authoritative ────────────────────────────────
    existing = session.scalar(
        select(IdentityLink).where(
            IdentityLink.organisation_id == provider.organisation_id,
            IdentityLink.issuer == issuer,
            IdentityLink.subject == subject,
        )
    )
    if existing is not None:
        if existing.revoked_at is not None:
            raise FederationRefused(
                "link_revoked",
                "This federated identity was unlinked by an administrator and cannot be used to sign in.",
            )
        if existing.provider_id != provider.id:
            # The subject is bound to a *different* provider row in this tenant. Refusing is the only safe
            # answer: honouring it would let provider B inherit provider A's users.
            raise FederationRefused(
                "link_provider_mismatch",
                "This external identity is linked through a different identity provider.",
            )
        user = session.get(User, existing.user_id)
        if user is None or user.organisation_id != provider.organisation_id:
            raise FederationRefused("link_orphaned", "The linked account no longer exists.")
        if not user.is_active:
            raise FederationRefused(
                "account_inactive",
                "The linked account is deactivated. Contact your administrator.",
                http_status=403,
            )
        existing.last_login_at = moment
        return IdentityResolution(user=user, link=existing, created_user=False, linked_existing=False)

    policy = provider.link_policy
    if policy == "existing_only":
        raise FederationRefused(
            "not_linked",
            "No platform account is linked to this federated identity. Ask your administrator to link it.",
            http_status=403,
        )
    if policy not in {"verified_email", "auto_provision"}:
        raise FederationRefused(
            "federation_disabled", "Single sign-on account linking is not enabled for this organisation."
        )

    email = claims.get("email")
    email_verified = bool(claims.get("email_verified"))
    if not isinstance(email, str) or not email:
        raise FederationRefused(
            "email_missing",
            "The identity provider did not return an email address, which this linking policy requires.",
            http_status=403,
        )
    if not email_verified:
        # The single most important refusal in this module. An unverified email is an unauthenticated claim
        # that anybody can put in a token; linking on it is account takeover.
        raise FederationRefused(
            "email_unverified",
            "The identity provider has not verified this email address, so it cannot be linked.",
            http_status=403,
        )
    if provider.require_verified_email is False and policy == "verified_email":
        # Unreachable through the API (validation refuses this combination), but asserted here so that a
        # database edit cannot create the bypass either.
        raise FederationRefused(
            "configuration_refuses_unverified",
            "This provider is not permitted to link accounts by email.",
            http_status=403,
        )

    candidates = list(
        session.scalars(
            select(User).where(
                User.organisation_id == provider.organisation_id,
                func.lower(User.email) == email.lower(),
            )
        )
    )

    if policy == "verified_email":
        if not candidates:
            raise FederationRefused(
                "no_matching_account",
                "No platform account in this organisation matches this email address.",
                http_status=403,
            )
        if len(candidates) > 1:
            # Two users with the same email in one tenant should be impossible (the column is globally
            # unique), but if it ever happens, refusing is the only non-guess.
            raise FederationRefused(
                "ambiguous_account",
                "More than one platform account matches this email address; an administrator must resolve it.",
                http_status=409,
            )
        user = candidates[0]
        if not user.is_active:
            raise FederationRefused(
                "account_inactive",
                "The matching account is deactivated. Contact your administrator.",
                http_status=403,
            )
        already_linked = session.scalar(
            select(func.count())
            .select_from(IdentityLink)
            .where(
                IdentityLink.organisation_id == provider.organisation_id,
                IdentityLink.user_id == user.id,
                IdentityLink.revoked_at.is_(None),
            )
        )
        if already_linked:
            # This user already signs in through a different external identity. Linking a second one would
            # let two different people reach one account.
            raise FederationRefused(
                "user_already_linked",
                "That platform account is already linked to a different federated identity.",
                http_status=409,
            )
        link = IdentityLink(
            organisation_id=provider.organisation_id,
            provider_id=provider.id,
            user_id=user.id,
            issuer=issuer,
            subject=subject[:255],
            email_at_link=email[:255],
            linked_by_id=None,  # linked by policy, not by an administrator
            created_at=moment,
            last_login_at=moment,
        )
        session.add(link)
        session.flush()
        return IdentityResolution(user=user, link=link, created_user=False, linked_existing=True)

    # ── policy == "auto_provision": create, never adopt ────────────────────
    if candidates:
        raise FederationRefused(
            "account_exists_unlinked",
            "A platform account already exists for this email address but is not linked to this identity "
            "provider. An administrator must link it.",
            http_status=409,
        )

    # `users.email` is globally unique, so an address already used by *another* tenant would fail at the
    # database with an opaque integrity error. Refusing explicitly here keeps the failure a refusal rather
    # than a 500 — and, critically, it must not disclose that the address exists elsewhere, so the message is
    # the same shape as any other provisioning refusal and names no tenant.
    foreign = session.scalar(
        select(func.count())
        .select_from(User)
        .where(
            func.lower(User.email) == email.lower(),
            User.organisation_id != provider.organisation_id,
        )
    )
    if foreign:
        raise FederationRefused(
            "email_unavailable",
            "This email address cannot be used to provision an account here. Contact your administrator.",
            http_status=409,
        )
    display_name = claims.get("name")
    role = _default_role_for_tenant(session, organisation_id=provider.organisation_id)
    user = User(
        organisation_id=provider.organisation_id,
        email=email[:255],
        display_name=(display_name if isinstance(display_name, str) and display_name.strip() else email)[
            :255
        ],
        # Provisioned accounts have **no password**: there is no credential to leak, and local login for this
        # user is impossible by construction rather than by policy.
        password_hash=None,
        role=role,
        is_active=True,
        created_at=moment,
    )
    session.add(user)
    session.flush()
    link = IdentityLink(
        organisation_id=provider.organisation_id,
        provider_id=provider.id,
        user_id=user.id,
        issuer=issuer,
        subject=subject[:255],
        email_at_link=email[:255],
        linked_by_id=None,
        created_at=moment,
        last_login_at=moment,
    )
    session.add(link)
    session.flush()
    record_audit_event(
        session,
        organisation_id=provider.organisation_id,
        project_id=None,
        actor_id=None,
        action="identity.user.provisioned",
        entity_type="user",
        entity_id=user.id,
        summary=f"User '{user.email}' provisioned by identity provider '{provider.provider_key}'.",
        metadata={
            "provider_key": provider.provider_key,
            "issuer": issuer,
            "role": role,
            "policy": policy,
        },
    )
    return IdentityResolution(user=user, link=link, created_user=True, linked_existing=False)


# ── Unlinking ─────────────────────────────────────────────────────────────────


def unlink_identity(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str,
    link_id: str,
    reason: str,
    revoke_sessions: bool,
    client_meta: ClientRequestMetadata | None = None,
) -> IdentityLink:
    """Revoke an identity link, optionally ending that user's sessions.

    Revocation is soft and recorded. It is refused when it would leave the tenant's users with no way in: if
    the provider does not permit local fallback and this is the user's only link, unlinking them would be a
    deactivation that nobody described as one. That case must be an explicit deactivation instead, so the
    audit trail says so.
    """
    link = session.scalar(
        select(IdentityLink).where(
            IdentityLink.id == link_id,
            IdentityLink.organisation_id == organisation_id,
        )
    )
    if link is None:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_LINK_NOT_FOUND,
            "No such identity link in this organisation.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=404,
            recovery_hint="Refresh the identity links list.",
        )
    if link.revoked_at is not None:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_LINK_REFUSED,
            "This identity link is already revoked.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Refresh the identity links list.",
        )
    provider = session.get(IdentityProvider, link.provider_id)
    user = session.get(User, link.user_id)
    if provider is not None and user is not None and user.role != "platform_admin":
        remaining = session.scalar(
            select(func.count())
            .select_from(IdentityLink)
            .where(
                IdentityLink.organisation_id == organisation_id,
                IdentityLink.user_id == link.user_id,
                IdentityLink.revoked_at.is_(None),
                IdentityLink.id != link.id,
            )
        )
        if (
            provider.status == "active"
            and not provider.allow_local_fallback
            and not remaining
            and user.password_hash is None
        ):
            raise CatDomainError(
                DiagnosticErrorCode.IDENTITY_LINK_REFUSED,
                "Unlinking would leave this account with no way to sign in.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=409,
                recovery_hint=(
                    "Deactivate the user explicitly, or give the account a local password, before unlinking "
                    "its only federated identity."
                ),
            )

    moment = _now()
    link.revoked_at = moment
    link.revoked_by_id = actor_id
    link.revoked_reason = (reason or "").strip()[:255]
    session.flush()

    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        action="identity.link.revoked",
        entity_type="identity_link",
        entity_id=link.id,
        summary="Federated identity unlinked from its platform account.",
        metadata={
            "provider_key": provider.provider_key if provider else "",
            "user_id": link.user_id,
            "subject": link.subject,
            "sessions_revoked": bool(revoke_sessions),
        },
    )
    record_auth_security_event(
        session,
        settings,
        event_type="identity.link.revoked",
        outcome="revoked",
        organisation_id=organisation_id,
        user_id=link.user_id,
        actor_id=actor_id,
        client_meta=client_meta,
        metadata={"subject": link.subject, "sessions_revoked": bool(revoke_sessions)},
    )
    if revoke_sessions:
        revoke_user_sessions(
            session,
            user_id=link.user_id,
            organisation_id=organisation_id,
            reason="identity_link_revoked",
            revoked_by_user_id=actor_id,
        )
    return link


def list_links_for_org(session: Session, *, organisation_id: str) -> list[IdentityLink]:
    return list(
        session.scalars(
            select(IdentityLink)
            .where(IdentityLink.organisation_id == organisation_id)
            .order_by(IdentityLink.created_at.desc(), IdentityLink.id.asc())
        )
    )


def serialize_link(link: IdentityLink, *, user: User | None, provider: IdentityProvider | None) -> dict[str, Any]:
    """Serialise a link without ever exposing a token, secret or raw user agent."""
    return {
        "id": link.id,
        "provider_id": link.provider_id,
        "provider_key": provider.provider_key if provider else "",
        "user_id": link.user_id,
        "user_email": user.email if user else "",
        "user_display_name": user.display_name if user else "",
        "issuer": link.issuer,
        # The subject is an opaque provider identifier; exposing it is necessary for an administrator to
        # correlate with the provider's own directory, and it is not a credential.
        "subject": link.subject,
        "email_at_link": link.email_at_link,
        "created_at": link.created_at.isoformat() if link.created_at else None,
        "last_login_at": link.last_login_at.isoformat() if link.last_login_at else None,
        "revoked_at": link.revoked_at.isoformat() if link.revoked_at else None,
        "revoked_reason": link.revoked_reason,
        "active": link.revoked_at is None,
    }


def serialize_provider(provider: IdentityProvider, *, settings: Settings | None = None) -> dict[str, Any]:
    """Serialise a provider for the admin API **without any secret material**.

    There is no field for the client secret and no field for its ciphertext. The only secret-adjacent output
    is ``has_client_secret`` (so an operator can see one is stored) and ``client_secret_key_version`` (so key
    rotation is observable). This is the "status without exposing secrets" requirement, satisfied by the
    absence of a field rather than by remembering to redact one.
    """
    return {
        "id": provider.id,
        "provider_key": provider.provider_key,
        "display_name": provider.display_name,
        "issuer": provider.issuer,
        "client_id": provider.client_id,
        "scopes": provider.scopes,
        "status": provider.status,
        "link_policy": provider.link_policy,
        "email_claim": provider.email_claim,
        "name_claim": provider.name_claim,
        "subject_claim": provider.subject_claim,
        "require_verified_email": bool(provider.require_verified_email),
        "mfa_requirement": provider.mfa_requirement,
        "allow_local_fallback": bool(provider.allow_local_fallback),
        "version": int(provider.version),
        "has_client_secret": bool(provider.client_secret_ciphertext),
        "client_secret_key_version": provider.client_secret_key_version,
        "secret_needs_rotation": (
            secret_needs_rotation(settings, key_version=provider.client_secret_key_version)
            if settings is not None and provider.client_secret_ciphertext
            else False
        ),
        "disabled_at": provider.disabled_at.isoformat() if provider.disabled_at else None,
        "created_at": provider.created_at.isoformat() if provider.created_at else None,
        "updated_at": provider.updated_at.isoformat() if provider.updated_at else None,
        "callback_path": f"/api/v1/auth/sso/{provider.provider_key}/callback",
    }


__all__ = [
    "ALLOWED_LINK_CLAIMS",
    "AUTHORIZATION_TTL_SECONDS",
    "AuthorizationStart",
    "FederationRefused",
    "IdentityResolution",
    "ProviderInput",
    "build_redirect_uri",
    "consume_authorization_state",
    "create_provider",
    "get_provider",
    "list_links_for_org",
    "list_providers",
    "provider_audit",
    "resolve_or_link_identity",
    "resolve_provider_for_tenant",
    "sanitize_return_path",
    "serialize_link",
    "serialize_provider",
    "set_provider_status",
    "sso_required_for_user",
    "start_authorization",
    "unlink_identity",
    "update_provider",
]
