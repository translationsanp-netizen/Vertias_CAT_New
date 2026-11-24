"""Phase 24 — public SSO endpoints: availability, initiation and callback.

These are the only unauthenticated Phase 24 routes, and each is deliberately shaped to give an anonymous caller
as little as possible.

``GET /api/v1/auth/sso/availability``
    Whether an organisation offers SSO, by slug. Returns ``{"available": false, …}`` for an unknown slug and for
    a tenant with no active provider **identically**, so it cannot be used to enumerate tenants or to learn which
    of them have federation. It never returns an issuer, a client id, a provider list or a callback URL.

``POST /api/v1/auth/sso/{provider_key}/start``
    Mints the one-time state/nonce/PKCE verifier and returns the provider's authorize URL. The redirect URI is
    derived from server configuration and recorded; it is never accepted from the caller. ``return_path`` is
    sanitised to a same-origin absolute path before it is stored. The response also carries the ``state`` so a
    single-page client can correlate the callback — it does not need to, because the callback carries it, but a
    client that wants to bind the attempt to its own view can.

``GET /api/v1/auth/sso/{provider_key}/callback``
    Completes the flow. On success it returns an ordinary session token — the *same* token shape, expiry and
    idle rules as a password login — and the sanitised path to continue to. On ``mfa_required`` it returns the
    ordinary MFA challenge token, which is completed through the existing ``POST /api/v1/auth/login/mfa``.

No endpoint here accepts a redirect URI, a code, an issuer, a client id, or a scope from the caller. That is the
structural answer to "no arbitrary callback URLs": there is no parameter to abuse.
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import IdentityProvider, Organisation, User
from app.identity import sso_service
from app.identity.transport import ProviderTransport
from app.security.auth import session_idle_expires_at
from app.services.security_audit_service import (
    extract_client_request_metadata,
    record_auth_security_event,
)


def default_transport_factory(issuer: str) -> ProviderTransport:
    """The production transport for a provider origin: a real HTTPS client with a short timeout."""
    return ProviderTransport(issuer=issuer)


def get_transport_factory() -> Callable[[str], ProviderTransport]:
    """FastAPI dependency returning the transport factory.

    This exists so the transport can be substituted through ``app.dependency_overrides`` in tests, which is the
    idiomatic seam: no test double is reachable from production code, and the application never branches on
    "are we in a test". The service layer already accepts a transport explicitly, so overriding this dependency
    is the *only* substitution needed to drive the whole flow against a protocol-level fake.
    """
    return default_transport_factory


class SsoStartRequest(BaseModel):
    organisation_slug: str = Field(min_length=1, max_length=120)
    provider_key: str | None = Field(default=None, max_length=64)
    return_path: str | None = Field(default=None, max_length=512)


def build_identity_sso_router(
    *,
    get_db: Callable[..., Any],
    get_settings: Callable[[], Settings],
    #: ``(session, user) -> payload``. Supplied by `main` from the enterprise router, so the SSO callback
    #: returns a `user` object byte-identical to `POST /api/v1/auth/login` — including its MFA summary — without
    #: this module importing the enterprise router (a circular import and a second copy of the shape).
    user_serializer: Callable[[Session, User], dict[str, Any]],
) -> APIRouter:
    router = APIRouter(tags=["Single sign-on"])

    @router.get("/api/v1/auth/sso/availability")
    def sso_availability(
        organisation: str,
        session: Session = Depends(get_db),
    ) -> dict[str, Any]:
        """Report whether SSO can be used for an organisation slug, disclosing nothing else."""
        slug = (organisation or "").strip().lower()
        unavailable = {"available": False, "provider_key": None, "display_name": None}
        if not slug:
            return unavailable
        org = session.scalar(select(Organisation).where(Organisation.slug == slug))
        if org is None:
            return unavailable
        providers = list(
            session.scalars(
                select(IdentityProvider).where(
                    IdentityProvider.organisation_id == org.id,
                    IdentityProvider.status == "active",
                )
            )
        )
        usable = [p for p in providers if p.link_policy != "disabled"]
        if not usable:
            return unavailable
        if len(usable) > 1:
            # Ambiguous: the caller must name a provider, and we say so without naming any of them.
            return {
                "available": True,
                "provider_key": None,
                "display_name": None,
                "requires_provider_key": True,
            }
        return {
            "available": True,
            "provider_key": usable[0].provider_key,
            "display_name": usable[0].display_name or usable[0].provider_key,
            "requires_provider_key": False,
        }

    @router.post("/api/v1/auth/sso/{provider_key}/start")
    def sso_start(
        payload: SsoStartRequest,
        request: Request,
        provider_key: str = Path(..., max_length=64),
        session: Session = Depends(get_db),
        transport_factory: Callable[[str], ProviderTransport] = Depends(get_transport_factory),
    ) -> dict[str, Any]:
        settings = get_settings()
        result = sso_service.begin_sso(
            session,
            settings,
            organisation_slug=payload.organisation_slug,
            provider_key=payload.provider_key or provider_key,
            return_path=payload.return_path,
            transport_factory=transport_factory,
        )
        record_auth_security_event(
            session,
            settings,
            event_type="identity.sso.authorization_started",
            outcome="success",
            organisation_id=None,
            client_meta=extract_client_request_metadata(request, settings),
            metadata={
                "provider_key": result.provider_display_name[:64],
                "organisation_slug": result.organisation_slug[:120],
            },
        )
        session.commit()
        return {
            "authorization_url": result.authorization_url,
            "state": result.state,
            "expires_at": result.expires_at.isoformat(),
            "display_name": result.provider_display_name,
        }

    @router.get("/api/v1/auth/sso/{provider_key}/callback")
    def sso_callback(
        request: Request,
        provider_key: str = Path(..., max_length=64),
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        session: Session = Depends(get_db),
        transport_factory: Callable[[str], ProviderTransport] = Depends(get_transport_factory),
    ) -> dict[str, Any]:
        """Complete the authorization.

        A failure is a ``CatDomainError`` whose message is deliberately generic; the *reason* is on the security
        ledger. A callback that told a caller "the nonce was wrong" would be a callback that helps somebody forge
        one.
        """
        settings = get_settings()
        result = sso_service.complete_sso(
            session,
            settings,
            provider_key=provider_key,
            raw_state=state,
            raw_code=code,
            raw_error=error,
            client_meta=extract_client_request_metadata(request, settings),
            transport_factory=transport_factory,
        )
        session.commit()

        if result.status != "authenticated":
            # The challenge was already issued inside the service on the same transaction; committing here makes
            # it usable by `POST /api/v1/auth/login/mfa`, which is the existing completion endpoint.
            assert result.challenge_token is not None
            return {
                "status": result.status,
                "mfa_required": True,
                "mfa_enrollment_required": result.status == "mfa_enrollment_required",
                "challenge_token": result.challenge_token,
                "challenge_expires_at": (
                    result.challenge_expires_at.isoformat()
                    if result.challenge_expires_at
                    else None
                ),
                "expires_in_seconds": result.challenge_expires_in_seconds,
                "methods": (
                    ["totp_enrollment"]
                    if result.status == "mfa_enrollment_required"
                    else ["totp", "recovery_code"]
                ),
                "return_path": result.return_path,
                "user_created": result.created_user,
                "linked_existing": result.linked_existing,
            }

        assert result.raw_token is not None and result.session_row is not None
        return {
            "status": "authenticated",
            "mfa_required": False,
            "mfa_enrollment_required": False,
            "access_token": result.raw_token,
            "token_type": "bearer",
            "session_id": result.session_row.id,
            "expires_at": result.session_row.expires_at.isoformat(),
            "idle_expires_at": session_idle_expires_at(result.session_row, settings).isoformat(),
            "return_path": result.return_path,
            "user_created": result.created_user,
            "linked_existing": result.linked_existing,
            "user": user_serializer(session, result.user),
        }

    return router


__all__ = [
    "build_identity_sso_router",
    "default_transport_factory",
    "get_transport_factory",
    "SsoStartRequest",
]
