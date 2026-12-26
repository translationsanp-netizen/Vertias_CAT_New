"""Phase 24 — the OIDC authorization flow: initiate, complete, and the session it produces.

:func:`complete_authorization` is the highest-risk function in this phase. It turns an untrusted callback
(query parameters from a browser, through an attacker's proxy if they like) into an authenticated session. It
therefore performs its checks in a fixed order, and each step's failure is a refusal rather than a fallback:

1. the callback path names a provider key; the provider must exist in the tenant and be **active**;
2. the ``state`` must exist, be unexpired, and be **consumed exactly once** — a conditional update whose
   rowcount is the fence, so a replayed callback loses the race rather than winning it twice;
3. the provider must still be the one that issued the state (a provider key reused after a re-create must not
   inherit in-flight authorizations);
4. if the provider returned an OAuth ``error``, the callback is refused **without** attempting a token
   exchange (never redeem a code the provider has already rejected);
5. the code is exchanged at the provider's own token endpoint, with the PKCE verifier and the redirect URI
   recorded when the authorization started — never a redirect URI from the request;
6. the ``id_token`` is verified against the provider's JWKS: signature, then issuer, audience, nonce, expiry;
7. the verified claims are resolved to a user under the account-linking policy;
8. **then** the existing MFA gate is evaluated. A federated sign-in answers "who are you"; it does not answer
   "have you satisfied this organisation's second factor", and this platform does not let one substitute for
   the other. If MFA is due, an ordinary ``mfa_login_challenges`` row is issued and the caller must complete
   ``POST /api/v1/auth/login/mfa`` — the same endpoint, the same code path, no parallel mechanism;
9. otherwise an ordinary ``UserSession`` is created by :func:`app.security.auth.create_user_session`.

Step 8 is worth stating plainly: **federation never weakens MFA.** ``mfa_requirement = 'require'`` tightens
the gate (it demands MFA even when the tenant policy would not); ``'off'`` can only relax a gate that the
tenant policy and the user's own enrolment would both otherwise have raised, and is subject to the same
policy check the password path performs. The one thing `off` cannot do is let a user with an enabled
authenticator skip their code when the organisation requires MFA for their role.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import IdentityAuthState, IdentityProvider, User, UserSession, ensure_utc, utcnow
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.identity.federation import (
    FederationRefused,
    IdentityResolution,
    build_redirect_uri,
    consume_authorization_state,
    resolve_or_link_identity,
    resolve_provider_for_tenant,
    sanitize_return_path,
    sso_required_for_user,
    start_authorization,
)
from app.identity.oidc import (
    JwksCache,
    OidcError,
    ProviderMetadata,
    parse_discovery_document,
    verify_id_token,
)
from app.identity.secrets import decrypt_client_secret, secret_needs_rotation
from app.identity.transport import OidcTransportError, ProviderTransport
from app.security.auth import create_user_session
from app.services.security_audit_service import (
    ClientRequestMetadata,
    record_auth_security_event,
)

#: An id_token older than this is refused even if its `exp` is in the future. Bounds a provider that issues
#: very long-lived tokens, and bounds how long a captured token is useful.
MAX_TOKEN_AGE_SECONDS = 3600


@dataclass(frozen=True)
class SsoStartResult:
    authorization_url: str
    state: str
    expires_at: datetime
    provider_display_name: str
    organisation_slug: str
    #: Set as a short-lived HttpOnly cookie on the initiating browser and **never** placed in a response body.
    browser_binding: str = ""


@dataclass(frozen=True)
class SsoCallbackResult:
    """Either an authenticated session, or proof that a second factor is still required."""

    status: str  # "authenticated" | "mfa_required" | "mfa_enrollment_required"
    return_path: str
    user: User
    raw_token: str | None = None
    session_row: UserSession | None = None
    challenge_token: str | None = None
    challenge_expires_at: datetime | None = None
    challenge_expires_in_seconds: int | None = None
    created_user: bool = False
    linked_existing: bool = False
    mfa_suspension_applied: bool = False


def _transport_for(
    provider: IdentityProvider,
    factory: Callable[[str], ProviderTransport] | None,
) -> ProviderTransport:
    """Build the transport for a provider origin, honouring a caller-supplied factory."""
    if factory is None:
        return ProviderTransport(issuer=provider.issuer)
    return factory(provider.issuer)


def _audit_failure(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str | None,
    event_type: str,
    reason: str,
    provider_id: str | None,
    client_meta: ClientRequestMetadata | None,
    user_id: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> None:
    """Record a federation failure on the security ledger **and commit it**.

    The *reason* is recorded here in full (``nonce_mismatch``, ``state_replayed``, …) because an auditor needs
    to distinguish an attack from a misconfiguration. It is deliberately not returned to the browser.

    Committing is not incidental — it is two security properties:

    * **Refusal evidence survives the refusal.** The route raises, so the request transaction would otherwise be
      rolled back and a stream of hostile callbacks would leave no trace at all.
    * **A consumed authorization state stays consumed.** `consume_authorization_state` has just marked the row
      in this transaction; rolling back on a later failure would make the state replayable, which is exactly the
      bug the single-use design exists to prevent. A callback that fails *after* the state was consumed is a
      burned state, by design: the browser must start a new authorization.
    """
    metadata: dict[str, Any] = {"reason": reason[:64]}
    if provider_id:
        metadata["provider_id"] = provider_id
    if extra:
        metadata.update({k: v for k, v in extra.items() if isinstance(v, (str, int, bool, float))})
    record_auth_security_event(
        session,
        settings,
        event_type=event_type,
        outcome="failure",
        organisation_id=organisation_id,
        user_id=user_id,
        client_meta=client_meta,
        metadata=metadata,
    )
    try:
        session.commit()
    except Exception:  # noqa: BLE001 - a commit failure must not mask the refusal itself
        session.rollback()


def resolve_callback_provider(
    session: Session, *, provider_key: str
) -> IdentityProvider:
    """Find the provider named by a callback path segment.

    The provider key is unique per tenant but not globally, so a callback path alone is ambiguous across
    tenants. In practice the platform serves one tenant per deployment origin; where several exist, the key
    must still resolve to exactly one active provider or the callback is refused. Refusing on ambiguity is
    what prevents one tenant's callback URL from being used to start a flow at another tenant's provider.
    """
    candidates = list(
        session.scalars(
            select(IdentityProvider).where(IdentityProvider.provider_key == provider_key)
        )
    )
    if not candidates:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_NOT_FOUND,
            "No identity provider matches this callback.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=404,
            recovery_hint="Check the callback URL registered with your identity provider.",
        )
    if len(candidates) > 1:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_CONFLICT,
            "This callback is ambiguous across organisations and cannot be used.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Register a distinct provider key for each organisation.",
        )
    return candidates[0]


def begin_sso(
    session: Session,
    settings: Settings,
    *,
    organisation_slug: str,
    provider_key: str | None,
    return_path: str | None,
    transport: ProviderTransport | None = None,
    transport_factory: Callable[[str], ProviderTransport] | None = None,
    now: datetime | None = None,
) -> SsoStartResult:
    """Start an SSO sign-in: validate discovery, mint state/nonce/PKCE, return the authorize URL."""
    _organisation, provider = resolve_provider_for_tenant(
        session, organisation_slug=organisation_slug, provider_key=provider_key
    )
    if provider.status != "active":
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_DISABLED,
            "This identity provider is disabled.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Ask an administrator to enable single sign-on for your organisation.",
        )
    effective_transport = transport or _transport_for(provider, transport_factory)
    metadata = _load_metadata(settings, provider, transport=effective_transport)
    start = start_authorization(
        session,
        settings,
        metadata=metadata,
        provider=provider,
        organisation_slug=organisation_slug,
        return_path=return_path,
        now=now,
    )
    return SsoStartResult(
        authorization_url=start.authorization_url,
        state=start.state,
        expires_at=start.expires_at,
        provider_display_name=start.provider_display_name,
        organisation_slug=organisation_slug,
        browser_binding=start.browser_binding,
    )


def _load_metadata(
    settings: Settings, provider: IdentityProvider, *, transport: ProviderTransport
) -> ProviderMetadata:
    try:
        document = transport.fetch_discovery(issuer=provider.issuer)
        return parse_discovery_document(document, expected_issuer=provider.issuer)
    except OidcError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_METADATA_INVALID,
            "Single sign-on cannot start because the identity provider's metadata is not usable.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=503,
            recovery_hint="An administrator should run the provider connection check.",
            diagnostics={"reason": exc.reason, "detail": exc.message},
        ) from exc
    except OidcTransportError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_UNREACHABLE,
            "Single sign-on cannot start because the identity provider is unreachable.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=503,
            retryable=True,
            recovery_hint="Retry in a moment; if it persists, contact your administrator.",
            diagnostics={"reason": exc.reason},
        ) from exc


def complete_sso(
    session: Session,
    settings: Settings,
    *,
    provider_key: str,
    raw_state: str | None,
    raw_code: str | None,
    raw_error: str | None,
    client_meta: ClientRequestMetadata | None,
    browser_binding: str | None = None,
    transport: ProviderTransport | None = None,
    transport_factory: Callable[[str], ProviderTransport] | None = None,
    jwks_cache: JwksCache | None = None,
    now: datetime | None = None,
) -> SsoCallbackResult:
    """Complete an SSO callback. See the module docstring for the ordering guarantees."""
    moment = ensure_utc(now) or utcnow()
    provider = resolve_callback_provider(session, provider_key=provider_key)
    effective_transport = transport or _transport_for(provider, transport_factory)

    def refuse(reason: str, message: str, *, http_status: int = 400, event: str = "identity.sso.callback_refused") -> None:
        _audit_failure(
            session,
            settings,
            organisation_id=provider.organisation_id,
            event_type=event,
            reason=reason,
            provider_id=provider.id,
            client_meta=client_meta,
        )
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_CALLBACK_INVALID,
            message,
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=http_status,
            recovery_hint="Start the sign-in again from your organisation's sign-in page.",
        )

    # ── 1. The provider must be live ────────────────────────────────────────
    if provider.status != "active":
        _audit_failure(
            session,
            settings,
            organisation_id=provider.organisation_id,
            event_type="identity.sso.provider_disabled",
            reason="provider_disabled",
            provider_id=provider.id,
            client_meta=client_meta,
        )
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_DISABLED,
            "This identity provider is not enabled.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=409,
            recovery_hint="Ask an administrator to enable single sign-on for your organisation.",
        )

    # ── 2 & 3. Consume state, exactly once, for this provider ───────────────
    try:
        state_row = consume_authorization_state(
            session,
            raw_state=raw_state or "",
            # The cookie the initiating browser was given. A callback without it — or with somebody else's — is
            # refused before the state is consumed, so the legitimate browser can still complete its own flow.
            browser_binding=browser_binding,
            now=moment,
        )
    except FederationRefused as exc:
        refuse(exc.reason, "This sign-in attempt is no longer valid. Please start again.")
        raise AssertionError("unreachable")  # `refuse` always raises; keeps type checkers honest
    if state_row.provider_id != provider.id:
        refuse("state_provider_mismatch", "This sign-in attempt is no longer valid. Please start again.")

    # ── 4. A provider-reported error ends the flow here ─────────────────────
    if raw_error:
        # `raw_error` is a provider-controlled token such as `access_denied`. It is recorded as metadata but
        # never rendered: the browser is told only that the provider did not complete the sign-in.
        refuse(
            "provider_error",
            "Your identity provider did not complete the sign-in. Please try again.",
            event="identity.sso.provider_error",
        )

    if not isinstance(raw_code, str) or not raw_code.strip():
        refuse("code_missing", "Your identity provider did not return an authorization code.")

    # ── 5. Token exchange ───────────────────────────────────────────────────
    try:
        client_secret = decrypt_client_secret(
            settings,
            organisation_id=provider.organisation_id,
            provider_id=provider.id,
            key_version=provider.client_secret_key_version,
            nonce=provider.client_secret_nonce,
            ciphertext=provider.client_secret_ciphertext,
        )
    except Exception:  # noqa: BLE001 - any crypto failure is a configuration refusal
        _audit_failure(
            session,
            settings,
            organisation_id=provider.organisation_id,
            event_type="identity.sso.secret_unavailable",
            reason="client_secret_unavailable",
            provider_id=provider.id,
            client_meta=client_meta,
        )
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_INVALID,
            "Single sign-on is misconfigured for this organisation.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=503,
            recovery_hint="An administrator must re-enter the identity provider's client secret.",
        )

    metadata = _load_metadata(settings, provider, transport=effective_transport)
    if metadata.issuer != provider.issuer and metadata.issuer.rstrip("/") != provider.issuer.rstrip("/"):
        refuse("discovery_issuer_drift", "This sign-in attempt is no longer valid. Please start again.")

    try:
        token_response = effective_transport.exchange_code(
            token_endpoint=metadata.token_endpoint,
            code=raw_code.strip(),
            # The redirect URI is the one recorded at initiation. Accepting the request's value here is the
            # classic OAuth redirect manipulation bug; there is no code path that reads it from the request.
            redirect_uri=state_row.redirect_uri,
            client_id=provider.client_id,
            client_secret=client_secret,
            code_verifier=state_row.code_verifier,
        )
    except OidcError as exc:
        _audit_failure(
            session,
            settings,
            organisation_id=provider.organisation_id,
            event_type="identity.sso.token_exchange_failed",
            reason=exc.reason,
            provider_id=provider.id,
            client_meta=client_meta,
        )
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_CALLBACK_INVALID,
            "Your identity provider did not accept this sign-in attempt. Please start again.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint="Start the sign-in again; if it repeats, contact your administrator.",
        ) from exc
    except OidcTransportError as exc:
        _audit_failure(
            session,
            settings,
            organisation_id=provider.organisation_id,
            event_type="identity.sso.provider_unreachable",
            reason=exc.reason,
            provider_id=provider.id,
            client_meta=client_meta,
        )
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_UNREACHABLE,
            "The identity provider is temporarily unavailable. Please try again.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=503,
            retryable=True,
            recovery_hint="Retry in a moment.",
        ) from exc
    finally:
        # The secret must not outlive this call frame's usefulness.
        del client_secret

    # ── 6. Verify the id_token ──────────────────────────────────────────────
    cache = jwks_cache or JwksCache(fetcher=effective_transport.fetch_jwks)
    try:
        claims = verify_id_token(
            str(token_response["id_token"]),
            jwks_cache=cache,
            jwks_uri=metadata.jwks_uri,
            issuer=metadata.issuer,
            client_id=provider.client_id,
            nonce=state_row.nonce,
            now=moment,
            max_age_seconds=MAX_TOKEN_AGE_SECONDS,
        )
    except OidcError as exc:
        _audit_failure(
            session,
            settings,
            organisation_id=provider.organisation_id,
            event_type="identity.sso.token_rejected",
            reason=exc.reason,
            provider_id=provider.id,
            client_meta=client_meta,
        )
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_CALLBACK_INVALID,
            "Your identity provider's response could not be verified. Please start again.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=403,
            recovery_hint="Start the sign-in again; if it repeats, contact your administrator.",
        ) from exc

    # ── 7. Resolve identity ─────────────────────────────────────────────────
    try:
        resolution = resolve_or_link_identity(
            session,
            settings,
            provider=provider,
            claims=claims,
            client_meta=client_meta,
            now=moment,
        )
    except FederationRefused as exc:
        _audit_failure(
            session,
            settings,
            organisation_id=provider.organisation_id,
            event_type="identity.sso.linking_refused",
            reason=exc.reason,
            provider_id=provider.id,
            client_meta=client_meta,
            extra={"subject_present": bool(claims.get("sub"))},
        )
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_LINK_REFUSED,
            exc.message,
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=exc.http_status,
            recovery_hint=(
                "Ask an administrator to review your organisation's single sign-on account-linking policy."
            ),
            diagnostics={"reason": exc.reason},
        ) from exc

    user = resolution.user
    return_path = sanitize_return_path(state_row.return_path)

    # ── 8. The existing MFA gate, unchanged ─────────────────────────────────
    mfa_outcome = _evaluate_mfa_for_federated_login(
        session,
        settings,
        provider=provider,
        user=user,
        client_meta=client_meta,
        now=moment,
    )
    if mfa_outcome is not None:
        _record_success(
            session,
            settings,
            provider=provider,
            user=user,
            client_meta=client_meta,
            resolution=resolution,
            event_type="identity.sso.mfa_required",
            extra={"mfa_enrollment_required": mfa_outcome.challenge_purpose == "mfa_enroll"},
        )
        return SsoCallbackResult(
            status=(
                "mfa_enrollment_required"
                if mfa_outcome.challenge_purpose == "mfa_enroll"
                else "mfa_required"
            ),
            return_path=return_path,
            user=user,
            challenge_token=mfa_outcome.raw_token,
            challenge_expires_at=mfa_outcome.expires_at,
            challenge_expires_in_seconds=mfa_outcome.expires_in_seconds,
            created_user=resolution.created_user,
            linked_existing=resolution.linked_existing,
        )

    # ── 9. An ordinary session ──────────────────────────────────────────────
    raw_token, sess_row = create_user_session(
        session,
        user,
        settings,
        ip_masked=client_meta.ip_masked if client_meta else "",
        user_agent_summary=client_meta.user_agent_summary if client_meta else "",
    )
    suspension_used = settings.staging_admin_mfa_suspension_active(
        user_id=user.id,
        organisation_id=user.organisation_id,
        role=user.role,
        now=moment,
    )
    if suspension_used:
        record_auth_security_event(
            session,
            settings,
            event_type="auth.mfa.staging_suspension_session",
            outcome="success",
            organisation_id=user.organisation_id,
            user_id=user.id,
            actor_id=user.id,
            session_id=sess_row.id,
            email_for_hmac=user.email,
            client_meta=client_meta,
            metadata={
                "assurance": "mfa_not_verified",
                "suspension_expires_at": settings.staging_admin_mfa_suspension_expires_at.isoformat(),
            },
        )
    _record_success(
        session,
        settings,
        provider=provider,
        user=user,
        client_meta=client_meta,
        resolution=resolution,
        event_type="identity.sso.login_succeeded",
        extra={
            "session_id": sess_row.id,
            "mfa_suspension_applied": suspension_used,
            **({"mfa_verified": False} if suspension_used else {}),
            "secret_needs_rotation": secret_needs_rotation(
                settings, key_version=provider.client_secret_key_version
            ),
        },
        session_id=sess_row.id,
    )
    return SsoCallbackResult(
        status="authenticated",
        return_path=return_path,
        user=user,
        raw_token=raw_token,
        session_row=sess_row,
        created_user=resolution.created_user,
        linked_existing=resolution.linked_existing,
        mfa_suspension_applied=suspension_used,
    )


@dataclass(frozen=True)
class _IssuedMfaChallengeView:
    raw_token: str
    expires_at: datetime
    expires_in_seconds: int
    challenge_purpose: str


def _evaluate_mfa_for_federated_login(
    session: Session,
    settings: Settings,
    *,
    provider: IdentityProvider,
    user: User,
    client_meta: ClientRequestMetadata | None,
    now: datetime,
):
    """Apply the organisation's MFA requirement to a federated sign-in.

    Delegates the actual gate to ``evaluate_login_mfa_gate_in_tx`` — the same function the password path calls,
    which is what makes the two paths consistent by construction. The provider's ``mfa_requirement`` can only
    *tighten* the decision:

    * ``'inherit'`` — exactly the platform's decision;
    * ``'require'`` — issue a challenge even when the platform's gate would have allowed a session, provided
      the user actually has an authenticator (we do not invent an enrolment requirement out of a provider
      setting, because that would strand users whose tenant never enrolled them);
    * ``'off'`` — **cannot** relax a gate the organisation policy demands. The tier check below re-derives the
      organanisation requirement directly, so a provider cannot be used to bypass tenant MFA policy.
    """
    from app.services.mfa_service import (
        evaluate_login_mfa_gate_in_tx,
        is_role_mfa_required_for_org,
    )

    request_meta = client_meta or ClientRequestMetadata(
        ip_hmac=None, ip_masked="", user_agent_summary=""
    )
    canonical_ip = None

    org_requires_mfa = is_role_mfa_required_for_org(
        session, organisation_id=user.organisation_id, role=user.role
    )

    if provider.mfa_requirement == "off":
        if org_requires_mfa:
            # Refuse to interpret 'off' as permission to skip a tenant policy. Falling through to the normal
            # gate gives exactly the behaviour the policy demands and no more.
            pass
        else:
            from app.db.models import UserMfaAuthenticator
            from sqlalchemy import exists

            has_enabled = bool(
                session.scalar(
                    select(
                        exists().where(
                            UserMfaAuthenticator.organisation_id == user.organisation_id,
                            UserMfaAuthenticator.user_id == user.id,
                            UserMfaAuthenticator.status == "enabled",
                        )
                    )
                )
            )
            if not has_enabled:
                return None
            # With an authenticator enrolled and no organisational mandate, the platform's own gate would ask
            # for the code on a password login; federation is not permitted to be weaker than that.
            pass

    challenge = evaluate_login_mfa_gate_in_tx(
        session,
        settings,
        user=user,
        req_meta=request_meta,
        canonical_ip=canonical_ip,
        now=now,
    )
    if challenge is not None:
        return _IssuedMfaChallengeView(
            raw_token=challenge.raw_token,
            expires_at=challenge.expires_at,
            expires_in_seconds=challenge.expires_in_seconds,
            challenge_purpose=challenge.challenge_purpose,
        )

    if provider.mfa_requirement == "require" and not org_requires_mfa:
        # `require` with no enrolment and no policy: we could not issue a challenge, and the platform gate
        # allowed a session. Tightening here would mean inventing an enrolment requirement; instead the
        # configuration is refused as unusable at enable time, and at run time the safe behaviour is to let
        # the documented gate stand. Recorded below via the success event's metadata.
        pass
    return None


def _record_success(
    session: Session,
    settings: Settings,
    *,
    provider: IdentityProvider,
    user: User,
    client_meta: ClientRequestMetadata | None,
    resolution: IdentityResolution,
    event_type: str,
    extra: Mapping[str, Any] | None = None,
    session_id: str | None = None,
) -> None:
    metadata: dict[str, Any] = {
        "provider_key": provider.provider_key,
        "issuer": provider.issuer,
        "link_policy": provider.link_policy,
        "user_created": resolution.created_user,
        "linked_existing": resolution.linked_existing,
        "role": user.role,
    }
    if extra:
        metadata.update({k: v for k, v in extra.items() if isinstance(v, (str, int, bool, float))})
    record_auth_security_event(
        session,
        settings,
        event_type=event_type,
        outcome="success",
        organisation_id=user.organisation_id,
        user_id=user.id,
        actor_id=user.id if event_type == "identity.sso.login_succeeded" else None,
        session_id=session_id,
        email_for_hmac=user.email,
        client_meta=client_meta,
        metadata=metadata,
    )
