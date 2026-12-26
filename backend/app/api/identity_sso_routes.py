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

    * **``redirect=1``** — the browser journey. The platform redirects to its own application, never to a
      third party, and never with a credential in the URL: success goes to the sanitised ``return_path``
      carrying only the marker ``sso=complete``, and every refusal goes to ``/login`` with a short
      machine-readable ``sso_error`` code. The session token, the MFA challenge and the handoff that stands in
      for them are **all** delivered in ``Set-Cookie``/response bodies, never in a location.
    * **default (JSON)** — the same result as an object, for the application's own ``fetch`` and for
      non-browser callers.

To that end the callback mints a **handoff**: a single-use, 60-second credential that redeems only the
not-yet-collected result of a callback that has already been fully verified — the state was consumed, the
``id_token`` was verified, and the MFA gate was evaluated *before* the handoff existed. It is delivered as an
``HttpOnly`` cookie scoped to ``/api/v1/auth/sso`` and redeemed by ``POST /api/v1/auth/sso/handoff``, so the
value appears in no URL, in no browser history entry, in no ``Referer`` header and in no access log. Redemption
additionally requires the ``tmu_sso_binding`` cookie set when the flow *started*, which is what makes the
handoff non-transferable to another browser. See :mod:`app.identity.sso_handoff`.

**Cookies are a property of the site, not the origin.** `Lax` is used whenever the application and the API share
a registrable domain, which is the deployment the project requires; a cross-site pair is refused at startup
unless third-party cookies are explicitly accepted, because a browser will not send a `Lax` cookie on a
cross-site `fetch` and Chromium will not even store one. See ``Settings.sso_cookie_samesite`` and ADR-24 §2.14.

**Two origins, not one.** The approved deployment serves the application from Cloudflare Pages and this API
from Render. The callback URL given to the identity provider is built from the **API** origin
(``settings.api_origin()``) because that is the service holding the state; the browser is then sent to the
**frontend** origin (``settings.sso_outcome_origin()``). A single-service deployment configures neither and
keeps the old same-origin behaviour.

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

#: The path every cookie in this flow is scoped to. It is the SSO router's own prefix, so a browser never sends
#: one of these cookies to any other route — including the application's ``/login`` page on the same host.
SSO_COOKIE_PATH = "/api/v1/auth/sso"

#: The cookie carrying the one-shot handoff. Scoped to the SSO routes, `HttpOnly` (no script can read it, ours
#: included) and short-lived (60 s). It is the *only* way a handoff reaches the application: putting the same
#: value in the redirect query string would write a bearer capability into history, `Referer` headers and every
#: access log between here and the browser.
HANDOFF_COOKIE = "tmu_sso_handoff"

#: Where a browser is sent when the flow is refused. The application's own login page, with a code — never a
#: free-text message, because the reason text is recorded on the security ledger and not shown to the browser.
LOGIN_PATH = "/login"

#: The non-secret marker a successful callback puts in the redirect. It tells the application "a handoff cookie
#: is waiting for you" without saying anything that could be replayed; the cookie itself is the capability.
SUCCESS_MARKER_PARAM = "sso"
SUCCESS_MARKER_VALUE = "complete"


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
        # ``default`` is not a provider key, it is the login page saying "resolve the tenant's provider for me".
        # The shipped sign-in page never names a provider — it posts to `.../sso/default/start` and the API is
        # responsible for resolving the tenant's single active provider from the organisation slug. Passing the
        # literal ``"default"`` down as a key made that path unresolvable, so every unqualified SSO sign-in
        # failed with `IDENTITY_PROVIDER_NOT_FOUND` even though `/availability` had just reported it available.
        # (Found by the real-stack browser test in `tests/browser/`, which drives the real login page; the
        # integration suite always named a key, which is why it never saw this.)
        requested_key = payload.provider_key or provider_key
        if requested_key == "default":
            requested_key = None
        result = sso_service.begin_sso(
            session,
            settings,
            organisation_slug=payload.organisation_slug,
            provider_key=requested_key,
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
        # never sent over plaintext, and `SameSite` derived from the deployment's *site* layout rather than
        # assumed. `Lax` is right whenever the application and the API share a registrable domain: the cookie is
        # then first-party on the redemption `fetch`, and a cross-site POST still cannot carry it. `None` is
        # required only for a cross-site deployment that has explicitly accepted third-party cookies — and it is
        # `None; Secure`, never bare `None`, because `SameSite=None` without `Secure` is rejected outright by
        # every current browser.
        response.set_cookie(
            BROWSER_BINDING_COOKIE,
            result.browser_binding,
            max_age=BROWSER_BINDING_MAX_AGE_SECONDS,
            httponly=True,
            secure=True,
            samesite=settings.sso_cookie_samesite(),
            path=SSO_COOKIE_PATH,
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

        ``redirect=1`` turns every outcome into a navigation inside our own origins, because this endpoint is
        reached by a top-level browser navigation and a JSON body would leave the user looking at JSON. In that
        mode **nothing of value ever appears in the URL**: success carries only the marker ``sso=complete``
        together with a one-shot handoff set as an ``HttpOnly`` cookie, failure carries only a short code, and
        the handoff is redeemed by ``POST /api/v1/auth/sso/handoff`` — no secret in any path, query or body.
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
            return _refusal_response(settings, code="sso_failed")
        except Exception:
            # A redirect-mode caller gets the same generic code; the detail is on the security ledger and, for an
            # unexpected error, in the application log. A JSON caller keeps the exception, which is the
            # behaviour every other endpoint has.
            if not wants_redirect:
                raise
            return _refusal_response(settings, code="sso_failed")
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
            handoff = _mint_handoff(
                session,
                result,
                body=body,
                binding=request.cookies.get(BROWSER_BINDING_COOKIE),
            )
            return _redirect_to_app(settings, handoff=handoff, return_path=result.return_path)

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
            **(
                {"mfa_suspension_applied": True, "mfa_verified": False}
                if result.mfa_suspension_applied
                else {}
            ),
        }
        if not wants_redirect:
            return body
        handoff = _mint_handoff(
            session, result, body=body, binding=request.cookies.get(BROWSER_BINDING_COOKIE)
        )
        return _redirect_to_app(settings, handoff=handoff, return_path=result.return_path)

    @router.post("/api/v1/auth/sso/handoff")
    def redeem_sso_handoff(
        request: Request,
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        """Redeem the one-shot handoff cookie for the result of a callback that has **already** been verified.

        This is the application's half of ``redirect=1``: it is called with a same-origin ``fetch`` immediately
        after the redirect, so the session token is delivered in a response body rather than anywhere in a URL.

        Three properties, and each one is load-bearing:

        * **the secret is in a cookie, not the request.** There is no ``{token}`` path segment to log, no body
          field to capture and no query parameter to leak through ``Referer``. An unknown or missing cookie is
          refused identically, so a caller learns nothing by guessing.
        * **it must be the same browser that started the flow.** The ``tmu_sso_binding`` cookie set at ``start``
          is compared against the digest stored beside the handoff, before anything is consumed. A copied
          handoff cookie is therefore useless in another browser — and a failed attempt by that browser does
          *not* burn the legitimate one's sign-in.
        * **it is single use.** The entry is removed in the same critical section that validates it.
        """
        settings = get_settings()
        raw_handoff = request.cookies.get(HANDOFF_COOKIE)
        body = sso_handoff.HANDOFFS.redeem(
            raw_handoff,
            browser_binding=request.cookies.get(BROWSER_BINDING_COOKIE),
        )
        if body is None:
            # One answer for unknown, expired, already redeemed and wrong browser: the caller holding a stale
            # or stolen cookie learns nothing about which of those it was.
            record_auth_security_event(
                session,
                settings,
                event_type="identity.sso.handoff_refused",
                outcome="failure",
                organisation_id=None,
                client_meta=extract_client_request_metadata(request, settings),
                metadata={"reason": _handoff_refusal_reason(request, raw_handoff)},
            )
            # Committed before raising, for the same reason federation refusals are: the route raises, the
            # request transaction would roll back, and a stream of stolen handoffs would leave no evidence.
            try:
                session.commit()
            except Exception:  # noqa: BLE001 - a commit failure must not mask the refusal itself
                session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.IDENTITY_CALLBACK_INVALID,
                "This sign-in has already been completed or has expired. Please sign in again.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=410,
                recovery_hint="Start the sign-in again from the sign-in page.",
            )
        # `no-store` because the body contains a bearer token; it must not sit in any cache between the API and
        # the application. The handoff cookie is cleared here: it is spent, and a reload must not retry it.
        response = JSONResponse(
            dict(body),
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )
        response.delete_cookie(HANDOFF_COOKIE, path=SSO_COOKIE_PATH)
        response.delete_cookie(BROWSER_BINDING_COOKIE, path=SSO_COOKIE_PATH)
        return response

    return router


def _handoff_refusal_reason(request: Request, raw_handoff: str | None) -> str:
    """Classify a refused redemption for the security ledger, disclosing nothing to the caller.

    The three cases are genuinely different to an operator: *no cookie at all* is a reload, a bookmark or a
    redirect that lost its cookie; *a binding cookie but no handoff* is a spent handoff; *a handoff with the
    wrong binding* is the cross-browser case, which is the one worth alerting on.
    """
    if not (raw_handoff or "").strip():
        return "handoff_missing"
    if not (request.cookies.get(BROWSER_BINDING_COOKIE) or "").strip():
        return "handoff_binding_missing"
    return "handoff_binding_mismatch"


def _mint_handoff(
    session: Session,
    result: Any,
    *,
    body: dict[str, Any],
    binding: str | None,
) -> str:
    """Mint the single-use handoff that stands in for a token in a redirect URL.

    The binding handed in is the raw cookie the initiating browser presented at the callback. Only its digest is
    kept, and the same cookie must be presented again when the handoff is redeemed — which is what stops the
    handoff from being collected by any browser other than the one that just completed the authorization.
    """
    raw, _expires = sso_handoff.HANDOFFS.mint(
        organisation_id=result.user.organisation_id,
        result=body,
        binding_hash=sso_handoff._binding_hash((binding or "").strip()),
    )
    return raw


def _redirect_to_application(settings: Settings, *, code: str) -> str:
    """Where a *refusal* sends the browser: the frontend origin, at ``/login``, with a code and nothing else."""
    query = urlencode({"sso_error": code})
    return f"{settings.sso_outcome_origin()}{LOGIN_PATH}?{query}"


def _refusal_response(settings: Settings, *, code: str) -> RedirectResponse:
    """Send the browser back to the sign-in page with a fixed code and no other value.

    The code is drawn from a closed set (`sso_failed`): the internal reason is on the security ledger, and
    provider-supplied text is never rendered. Every cookie this flow set is spent the moment it is refused.
    """
    response = RedirectResponse(url=_redirect_to_application(settings, code=code), status_code=303)
    # Every cookie this flow set is spent the moment it is refused. Clearing them here means a second callback
    # in the same browser cannot present them, and a shared machine retains nothing.
    response.delete_cookie(BROWSER_BINDING_COOKIE, path=SSO_COOKIE_PATH)
    response.delete_cookie(HANDOFF_COOKIE, path=SSO_COOKIE_PATH)
    return response


def _redirect_to_app(
    settings: Settings,
    *,
    handoff: str,
    return_path: str | None,
) -> RedirectResponse:
    """Send the browser to the application with a **non-secret** marker, and the handoff in a cookie.

    The URL carries ``sso=complete`` and the sanitised ``return_path``. The handoff — the only thing here that
    is worth stealing — is an ``HttpOnly``, ``Secure``, ``SameSite=Lax`` cookie scoped to the SSO routes. It
    therefore appears in no address bar, no history entry, no ``Referer`` header and no access log, and no
    script (including our own) can read it.

    ``SameSite`` is derived from the deployment (see :attr:`Settings.sso_cookie_samesite`), not hard-coded:
    ``Lax`` for a same-site deployment — where it is first-party on the redemption and still refused on a
    cross-site ``POST`` — and ``None`` only for a cross-site one that has explicitly accepted third-party
    cookies. ``Strict`` is wrong in both cases: the redirect is a top-level navigation arriving from the
    identity provider's site, and ``Strict`` would drop the cookie on exactly the navigation it exists for.

    The cookie's ``Path`` is what keeps it away from the frontend host: a browser never sends a
    ``/api/v1/auth/sso`` cookie to ``/login``, so the application page that follows cannot echo it either.
    """
    params: dict[str, str] = {SUCCESS_MARKER_PARAM: SUCCESS_MARKER_VALUE}
    sanitized = sanitize_return_path(return_path) if return_path else ""
    if sanitized and sanitized != "/":
        params["return_path"] = sanitized
    location = f"{settings.sso_outcome_origin()}{LOGIN_PATH}?{urlencode(params)}"
    response = RedirectResponse(url=location, status_code=303)
    response.set_cookie(
        HANDOFF_COOKIE,
        handoff,
        max_age=sso_handoff.HANDOFF_TTL_SECONDS,
        httponly=True,
        secure=True,
        samesite=settings.sso_cookie_samesite(),
        path=SSO_COOKIE_PATH,
    )
    # The binding cookie stays for the handoff redemption — it is the proof that the same browser is
    # collecting the result — and is cleared by that route.
    return response


__all__ = [
    "BROWSER_BINDING_COOKIE",
    "HANDOFF_COOKIE",
    "SSO_COOKIE_PATH",
    "SUCCESS_MARKER_PARAM",
    "SUCCESS_MARKER_VALUE",
    "build_identity_sso_router",
    "default_transport_factory",
    "get_transport_factory",
    "SsoStartRequest",
]
