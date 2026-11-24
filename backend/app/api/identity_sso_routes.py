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

    Two response modes, because there are two legitimate callers:

    * **``redirect=1``** — the browser journey. The platform redirects back to its own application, never to a
      third party: success goes to the sanitised ``return_path``, and every refusal goes to ``/login`` with a
      short machine-readable ``sso_error`` code. The session token is deliberately **not** placed in that URL
      (a token in a query string lands in history, in logs and in Referer), so the application redeems the
      callback through the JSON API under its own origin instead.
    * **default (JSON)** — the same result as an object, for the application's own ``fetch`` and for
      non-browser callers.

To that end the callback accepts an optional **``handoff``** token: a single-use, 60-second credential that
stands in for the authorization code when a browser could not present it directly. It redeems only the
not-yet-issued result of a callback that has already been fully verified — the state was consumed, the id_token
was verified, and the MFA gate was evaluated *before* the handoff was minted. See
:mod:`app.identity.sso_handoff`.

**Browser binding.** ``start`` sets a short-lived ``HttpOnly``, ``Secure``, ``SameSite=Lax`` cookie carrying a
browser transaction secret; the callback must present it. A ``state`` alone proves "this authorization was
issued"; the cookie is what proves "it was issued to *this browser*", which is the property that defeats login
CSRF and cross-browser session confusion.

No endpoint here accepts a redirect URI, a code, an issuer, a client id, or a scope from the caller. That is the
structural answer to "no arbitrary callback URLs": there is no parameter to abuse.
"""

from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import IdentityProvider, Organisation, User
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.identity.federation import sanitize_return_path
from app.identity import sso_handoff, sso_service
from app.identity.transport import ProviderTransport
from app.security.auth import session_idle_expires_at
from app.services.security_audit_service import (
    extract_client_request_metadata,
    record_auth_security_event,
)


#: The cookie name carrying the browser transaction secret. Deliberately a *browser* cookie (`HttpOnly`, no
#: expiry beyond the authorization, `SameSite=Lax`) so it is invisible to the application's JavaScript: no
#: compromised front-end bundle can read it, and only the browser can replay it.
BROWSER_BINDING_COOKIE = "tmu_sso_binding"

#: Three hundred seconds: the authorization itself lives that long, so a longer-lived binding cookie would
#: outlive the only thing it can authorise.
BROWSER_BINDING_MAX_AGE_SECONDS = 300

#: Where a browser is sent when the flow is refused. The application's own login page, with a code — never a
#: free-text message, because the reason text is recorded on the security ledger and not shown to the browser.
LOGIN_PATH = "/login"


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
        response = JSONResponse(
            {
                "authorization_url": result.authorization_url,
                "state": result.state,
                "expires_at": result.expires_at.isoformat(),
                "display_name": result.provider_display_name,
            }
        )
        # The browser transaction secret: HttpOnly so no script (including our own) can read it, Secure so it is
        # never sent over plaintext, SameSite=Lax so a cross-site POST cannot carry it — while still surviving
        # the provider's top-level GET redirect back to us, which is exactly the navigation it must survive.
        response.set_cookie(
            BROWSER_BINDING_COOKIE,
            result.browser_binding,
            max_age=BROWSER_BINDING_MAX_AGE_SECONDS,
            httponly=True,
            secure=True,
            samesite="lax",
            path="/api/v1/auth/sso",
        )
        return response

    @router.get("/api/v1/auth/sso/{provider_key}/callback")
    def sso_callback(
        request: Request,
        provider_key: str = Path(..., max_length=64),
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        redirect: str | None = None,
        session: Session = Depends(get_db),
        transport_factory: Callable[[str], ProviderTransport] = Depends(get_transport_factory),
    ) -> Any:
        """Complete the authorization.

        A failure is a ``CatDomainError`` whose message is deliberately generic; the *reason* is on the security
        ledger. A callback that told a caller "the nonce was wrong" would be a callback that helps somebody forge
        one.

        ``redirect=1`` turns every outcome into a same-origin navigation, because this endpoint is reached by a
        top-level browser navigation and a JSON body would leave the user looking at JSON. In that mode **no
        token and no challenge ever appears in the URL**: success carries a single-use ``handoff`` value that the
        application redeems over the JSON API, and failure carries only a short code.
        """
        settings = get_settings()
        wants_redirect = (redirect or "") in {"1", "true", "yes"}
        try:
            result = sso_service.complete_sso(
                session,
                settings,
                provider_key=provider_key,
                raw_state=state,
                raw_code=code,
                raw_error=error,
                client_meta=extract_client_request_metadata(request, settings),
                # The cookie the initiating browser was given. Absent or foreign means this callback is being
                # completed in a browser that did not start the flow — refused before the state is consumed.
                browser_binding=request.cookies.get(BROWSER_BINDING_COOKIE),
                transport_factory=transport_factory,
            )
        except CatDomainError:
            if not wants_redirect:
                raise
            # The reason is already on the security ledger. The browser gets a code it can display, never the
            # internal reason, and never a free-text message that could be reflected.
            return _redirect_to_login(settings, code="sso_failed")
        except Exception:
            # A redirect-mode caller gets the same generic code; the detail is on the security ledger and, for an
            # unexpected error, in the application log. A JSON caller keeps the exception, which is the
            # behaviour every other endpoint has.
            if not wants_redirect:
                raise
            return _redirect_to_login(settings, code="sso_failed")
        session.commit()

        if result.status != "authenticated":
            # The challenge was already issued inside the service on the same transaction; committing here makes
            # it usable by `POST /api/v1/auth/login/mfa`, which is the existing completion endpoint.
            assert result.challenge_token is not None
            body = {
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
            if not wants_redirect:
                return body
            # A challenge token in a URL would be a second factor's ticket in browser history. The browser is
            # sent to the application, which redeems the handoff and receives this same body over the API.
            handoff = _mint_handoff(session, result, body=body)
            return _redirect_to_login(settings, code=None, handoff=handoff, return_path=result.return_path)

        assert result.raw_token is not None and result.session_row is not None
        body = {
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
        if not wants_redirect:
            return body
        handoff = _mint_handoff(session, result, body=body)
        return _redirect_to_login(settings, code=None, handoff=handoff, return_path=result.return_path)

    @router.post("/api/v1/auth/sso/handoff/{handoff_token}")
    def redeem_sso_handoff(
        handoff_token: str = Path(..., max_length=256),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        """Redeem a one-shot handoff for the result of a callback that has **already** been verified.

        This is the application's half of ``redirect=1``: it is called with a same-origin ``fetch`` immediately
        after the redirect, so the session token is delivered in a response body rather than in a URL. The
        handoff proves nothing on its own — it is collectable exactly once, for sixty seconds, and only by a
        caller that already received it from the browser.
        """
        settings = get_settings()
        result = sso_handoff.HANDOFFS.redeem(handoff_token)
        if result is None:
            raise CatDomainError(
                DiagnosticErrorCode.IDENTITY_CALLBACK_INVALID,
                "This sign-in has already been completed or has expired. Please sign in again.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=410,
                recovery_hint="Start the sign-in again from the sign-in page.",
            )
        body = dict(result)
        # `no-store` because the body contains a bearer token; it must not sit in any cache between the API and
        # the application.
        return JSONResponse(body, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    return router


def _mint_handoff(session: Session, result: Any, *, body: dict[str, Any]) -> str:
    """Mint the single-use handoff that stands in for a token in a redirect URL."""
    raw, _expires = sso_handoff.HANDOFFS.mint(
        organisation_id=result.user.organisation_id, result=body
    )
    return raw


def _redirect_to_login(
    settings: Settings,
    *,
    code: str | None,
    handoff: str | None = None,
    return_path: str | None = None,
) -> RedirectResponse:
    """Send the browser back to the platform's own login page, carrying nothing sensitive.

    Only three values can appear in the query: a fixed refusal code, a one-shot handoff, and a sanitised path.
    There is no code path that puts a session token, an MFA challenge, an authorization code or an error message
    from the provider into this URL.
    """
    params: dict[str, str] = {}
    if code:
        params["sso_error"] = code
    if handoff:
        params["sso_handoff"] = handoff
    if return_path:
        params["return_path"] = sanitize_return_path(return_path)
    query = f"?{urlencode(params)}" if params else ""
    response = RedirectResponse(url=f"{LOGIN_PATH}{query}", status_code=303)
    # The binding cookie has done its job: the state it was bound to is consumed. Clearing it here means a
    # second callback in the same browser cannot reuse it, and a shared machine does not retain it.
    response.delete_cookie(BROWSER_BINDING_COOKIE, path="/api/v1/auth/sso")
    return response


__all__ = [
    "build_identity_sso_router",
    "default_transport_factory",
    "get_transport_factory",
    "SsoStartRequest",
]
