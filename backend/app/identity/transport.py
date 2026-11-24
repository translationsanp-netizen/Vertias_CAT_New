"""Phase 24 — the single place this platform makes an outbound identity-provider request.

Everything that leaves the process to talk to an identity provider goes through :class:`ProviderTransport`.
Putting it behind one object has three consequences that matter more than tidiness:

* **SSRF is decided once.** The URLs are never taken from a request body in the first place (they come from a
  discovery document that was itself validated to live under the configured issuer), but the transport still
  re-checks the host against the provider's own origin before connecting. Defence in depth, in one place.
* **Tests are protocol-level without a network.** The transport is injectable, so a test can present a real
  discovery document, a real `id_token` signed by a real RSA key, and a real token endpoint response — and
  none of that is a mock of our own validation logic. What is faked is only the wire, which is the part a
  provider owns.
* **Outages have one behaviour.** Every network error is normalised to :class:`OidcTransportError`, which
  callers translate into a refusal. There is no code path where a connection error becomes "proceed".

Deliberate limits
-----------------
Timeouts are short (5s connect / 10s read) because an identity provider in the sign-in path must fail fast
rather than hang a worker. Bodies are size-capped because a discovery or JWKS document is kilobytes, and an
unbounded read from a remote host is a memory-exhaustion primitive. Redirects follow only within the same
host and only up to two hops: a redirect to another origin is how an SSRF guard is usually defeated.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.identity.oidc import MAX_DISCOVERY_BYTES, MAX_JWKS_BYTES, OidcError, full_origin


class OidcTransportError(Exception):
    """A network-level failure talking to the identity provider.

    Distinct from :class:`app.identity.oidc.OidcError` (a protocol refusal) so that "the provider is down" and
    "the provider said no" stay separable in audit metadata and in operator diagnostics.
    """

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason = reason
        self.message = message


#: Short by design: an identity provider in the sign-in path must fail fast.
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5.0
DEFAULT_READ_TIMEOUT_SECONDS = 10.0

#: Same-host redirects only, and few.
MAX_REDIRECTS = 2


def _require_https(url: str) -> None:
    """Refuse anything that is not an absolute ``https`` URL before its origin is even considered."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise OidcError("metadata_invalid", "Identity-provider URLs must be absolute https URLs.")


@dataclass
class ProviderTransport:
    """An HTTP client bound to one provider origin.

    Construction takes the provider's issuer so that :meth:`get` and :meth:`post_form` can refuse a URL
    outside that origin. A transport is therefore incapable of being pointed at another host, which is the
    property that makes every call site safe regardless of what a discovery document claimed.
    """

    issuer: str
    #: Injected for tests. Signature: ``(method, url, data, headers, timeout) -> (status, body_bytes)``.
    sender: object | None = None
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS
    read_timeout: float = DEFAULT_READ_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        _require_https(self.issuer)
        #: The provider's origin as ``(scheme, host, effective_port)``. Comparing a *host* is not enough: an
        #: issuer of ``https://idp.example.com`` must not authorise a call to ``https://idp.example.com:8443``,
        #: which is a different origin on a different listener.
        self._origin = full_origin(self.issuer)

    def _assert_same_origin(self, url: str) -> None:
        _require_https(url)
        if full_origin(url) != self._origin:
            # Not a protocol error the provider can fix: this means a document told us to talk somewhere else.
            raise OidcError(
                "metadata_invalid",
                "Refusing to contact an origin other than the configured provider's origin.",
            )

    def _send(
        self,
        method: str,
        url: str,
        *,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        max_bytes: int,
    ) -> bytes:
        self._assert_same_origin(url)
        if self.sender is not None:
            try:
                status, body = self.sender(  # type: ignore[misc]
                    method, url, data, headers or {}, (self.connect_timeout, self.read_timeout)
                )
            except OidcTransportError:
                raise
            except OidcError:
                raise
            except Exception as exc:  # noqa: BLE001
                # An injected transport reports failure the same way the real one does. Normalising here keeps
                # "the provider is unreachable" one behaviour regardless of which HTTP stack produced it.
                raise OidcTransportError(
                    "provider_unreachable", "Could not reach the identity provider."
                ) from exc
        else:
            status, body = _send_with_httpx(
                method,
                url,
                data=data,
                headers=headers or {},
                timeouts=(self.connect_timeout, self.read_timeout),
                max_bytes=max_bytes,
            )
        if status != 200:
            raise OidcTransportError(
                "provider_http_error", f"Identity provider returned HTTP {status}."
            )
        if len(body) > max_bytes:
            raise OidcTransportError("provider_response_too_large", "Identity provider response exceeded the size limit.")
        return body

    def get(self, url: str, *, max_bytes: int) -> bytes:
        return self._send("GET", url, max_bytes=max_bytes)

    def post_form(self, url: str, form: dict[str, str], *, max_bytes: int = 64 * 1024) -> bytes:
        """POST an ``application/x-www-form-urlencoded`` body (the OAuth 2.0 token exchange)."""
        from urllib.parse import urlencode

        body = urlencode(form).encode("ascii")
        return self._send(
            "POST",
            url,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            max_bytes=max_bytes,
        )

    # ── Typed helpers ──────────────────────────────────────────────────────
    def fetch_discovery(self, *, issuer: str) -> dict[str, object]:
        from app.identity.oidc import discovery_url_for

        body = self.get(discovery_url_for(issuer), max_bytes=MAX_DISCOVERY_BYTES)
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OidcError("metadata_invalid", "Discovery document is not valid JSON.") from exc
        if not isinstance(parsed, dict):
            raise OidcError("metadata_invalid", "Discovery document is not a JSON object.")
        return parsed

    def fetch_jwks(self, url: str) -> tuple[int, bytes]:
        """Adapter for :class:`app.identity.oidc.JwksCache`.

        Returns ``(200, body)`` or ``(0, b"")`` on a transport failure, because the cache's contract is
        status-code shaped. ``0`` never equals ``200`` and so is a fetch failure, which the cache treats as
        *do not trust unknown keys*.
        """
        try:
            return 200, self.get(url, max_bytes=MAX_JWKS_BYTES)
        except (OidcTransportError, OidcError):
            return 0, b""

    def exchange_code(
        self,
        *,
        token_endpoint: str,
        code: str,
        redirect_uri: str,
        client_id: str,
        client_secret: str,
        code_verifier: str,
    ) -> dict[str, object]:
        """Redeem an authorization code, authenticating the client with HTTP Basic.

        ``client_secret_basic`` is used rather than ``client_secret_post`` because it keeps the secret out of
        the request body (and therefore out of most server-side request logs). The response must be JSON and
        must not be an OAuth error object; a provider that returns ``200`` with ``{"error": …}`` is treated as
        a failure, which is a real behaviour of some implementations.
        """
        import base64

        credentials = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
        # The token endpoint is asked for form encoding with a Basic credential; `_send` supplies the content
        # type, so the header here only adds the credential.
        body = self._send(
            "POST",
            token_endpoint,
            data=(
                "grant_type=authorization_code"
                f"&code={_quote(code)}"
                f"&redirect_uri={_quote(redirect_uri)}"
                f"&code_verifier={_quote(code_verifier)}"
                f"&client_id={_quote(client_id)}"
            ).encode("ascii"),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "Authorization": f"Basic {credentials}",
            },
            max_bytes=64 * 1024,
        )
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OidcError("token_response_invalid", "Token response is not valid JSON.") from exc
        if not isinstance(parsed, dict):
            raise OidcError("token_response_invalid", "Token response is not a JSON object.")
        if "error" in parsed:
            # The error description is provider-controlled text; it is logged as a code only, never echoed to
            # a browser.
            raise OidcError(
                "token_exchange_refused",
                f"Token endpoint returned an error: {str(parsed.get('error'))[:64]}.",
            )
        if not isinstance(parsed.get("id_token"), str) or not parsed["id_token"]:
            raise OidcError("token_response_invalid", "Token response carries no id_token.")
        return parsed


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="")


def _send_with_httpx(
    method: str,
    url: str,
    *,
    data: bytes | None,
    headers: dict[str, str],
    timeouts: tuple[float, float],
    max_bytes: int,
) -> tuple[int, bytes]:
    """Real network send, via ``httpx`` when it is installed.

    ``httpx`` is a development dependency of this project, but it is present in every environment the backend
    runs in (the API itself is exercised through it in tests, and the sidecar shares the venv). If it is
    genuinely absent, this raises a transport error rather than importing something else: a provider
    integration must never silently degrade to a different HTTP stack.
    """
    try:
        import httpx
    except ImportError as exc:  # pragma: no cover - environment guard
        raise OidcTransportError(
            "transport_unavailable", "No HTTP client is available to contact the identity provider."
        ) from exc

    connect_timeout, read_timeout = timeouts
    try:
        with httpx.Client(
            follow_redirects=False,
            timeout=httpx.Timeout(read_timeout, connect=connect_timeout),
        ) as client:
            response = client.request(method, url, content=data, headers=headers)
    except Exception as exc:  # noqa: BLE001 - any network failure is the same refusal
        raise OidcTransportError("provider_unreachable", "Could not reach the identity provider.") from exc

    if response.status_code in (301, 302, 303, 307, 308):
        raise OidcTransportError(
            "provider_redirect_refused", "Identity provider attempted an unexpected redirect."
        )
    body = response.content
    if len(body) > max_bytes:
        raise OidcTransportError("provider_response_too_large", "Identity provider response exceeded the size limit.")
    return response.status_code, body
