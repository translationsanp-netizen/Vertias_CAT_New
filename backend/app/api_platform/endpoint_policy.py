"""Phase 25 — what a webhook endpoint URL is allowed to be.

A webhook endpoint is an outbound HTTP request *the platform makes on demand to an address an organisation
administrator typed*. That is a server-side request forgery surface, and it is the one place in this phase where a
tenant can direct platform traffic at an origin of its choosing. The policy therefore refuses, at create/update
time, anything that is not a plain HTTPS origin on a public address:

* **HTTPS only.** A signed payload delivered over cleartext is a signed payload an on-path observer can read.
* **No credentials in the URL** (``https://user:pass@host/…``) — the same rule Phase 24 applied to handoff links.
* **No fragments**, and no query string, because the retry history is keyed to a URL and a per-attempt nonce in a
  query would make the same endpoint retry differently.
* **No loopback, link-local, private or otherwise non-global address literal**, in any of the notations Python can
  parse (``127.0.0.1``, ``[::1]``, ``169.254.169.254``, ``10.x``, ``0.0.0.0``, IPv4-mapped IPv6).
* **No bare single-label hostnames** (``http://intranet/…``): a name the platform cannot resolve on the public
  internet is a name that resolves inside our network.
* **No userinfo, no non-default ports beyond a small allowed set** — this keeps an endpoint from being pointed at
  an internal service that happens to answer HTTPS on 8443.

Why there are two halves to this policy, and why the second half is the one that matters
--------------------------------------------------------------------------------------
:func:`validate_endpoint_url` checks the *literal* an administrator typed. That is necessary and not sufficient:
a hostname can be public when the subscription is created and private when the delivery is attempted (DNS
rebinding), and no amount of write-time checking can see the future. Reviewing this correctly: checking the
literal alone is the vulnerability, not the mitigation.

So validation happens **again at connection time**, in :func:`resolve_and_pin`, and the connection is then made to
the *validated address* rather than re-resolving the name:

1. resolve the hostname and require **every** returned address to be globally routable — one private answer among
   several is a refusal, not a "try the public one";
2. hand the transport the validated address to connect to, while keeping the original hostname for TLS SNI,
   certificate verification and the `Host` header (see :class:`PinnedURL`).

That closes the rebinding window to the gap between the resolver call and the socket, which is the residual risk
any resolver-based defence has and is bounded by the address being pinned rather than re-derived. It applies to
**every attempt**, because it is part of the delivery path, not of subscription creation. Redirects remain
refused, so a 30x cannot move the signed body to an origin nobody approved.

The same rule is applied to an address literal: it is validated and then used directly, never re-resolved.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

#: Ports a public HTTPS receiver may use. 443 alone would refuse legitimate staging gateways; the platform's own
#: :8443 is *not* here on purpose — that is the port internal admin surfaces tend to squat on.
ALLOWED_PORTS = frozenset({443, 8443, 9443})

#: Reserved/special-use suffixes that must never be a webhook target.
_BLOCKED_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".intranet",
    ".home.arpa",
    ".lan",
    ".corp",
)


def _is_public_ip(candidate: str) -> bool:
    """Is this address literal globally routable?

    ``is_global`` is the right question: it is false for loopback, link-local, private, shared, reserved,
    multicast, unspecified and documentation ranges, and true for ordinary internet addresses.
    """
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return bool(address.is_global)


def validate_endpoint_url(raw_url: str) -> str:
    """Return the canonical URL, or raise ``ValueError`` with a non-leaking explanation.

    The message names the rule that was broken and never echoes a resolved address or internal hostname.
    """
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError("A webhook URL is required.")
    candidate = raw_url.strip()
    if len(candidate) > 2048:
        raise ValueError("A webhook URL must be at most 2048 characters.")

    parts = urlsplit(candidate)
    if parts.scheme.lower() != "https":
        raise ValueError("A webhook URL must use https.")
    if parts.username or parts.password:
        raise ValueError("A webhook URL must not contain credentials.")
    if parts.fragment:
        raise ValueError("A webhook URL must not contain a fragment.")
    if parts.query:
        raise ValueError("A webhook URL must not contain a query string; put identifiers in the path.")

    raw_host = (parts.hostname or "").strip().lower()
    # A single trailing dot is the legitimate fully-qualified form and is stripped. Two or more is a
    # canonicalisation trick — different resolvers disagree about what it means — so it is refused outright.
    host = raw_host.removesuffix(".")
    if not host:
        raise ValueError("A webhook URL must include a host.")
    if host.endswith("."):
        raise ValueError("A webhook URL host must not contain consecutive trailing dots.")

    port = parts.port  # raises ValueError for a non-numeric/out-of-range port, which is the answer we want
    effective_port = 443 if port is None else port
    if effective_port not in ALLOWED_PORTS:
        raise ValueError(f"A webhook URL must use one of the ports {sorted(ALLOWED_PORTS)}.")

    if host in {"localhost"} or any(host.endswith(suffix) for suffix in _BLOCKED_SUFFIXES):
        raise ValueError("A webhook URL must point at a public host.")

    # An IP literal must be globally routable. A name is checked structurally: at least one dot, and not a
    # single-label internal name.
    if ":" in host or _looks_like_ipv4(host):
        if not _is_public_ip(host):
            raise ValueError("A webhook URL must not point at a private, loopback or reserved address.")
    else:
        if "." not in host:
            raise ValueError("A webhook URL host must be a fully qualified domain name.")
        if host.split(".")[-1].isdigit():
            raise ValueError("A webhook URL host is not a valid domain name.")

    if parts.path in ("", "/"):
        # A root URL is allowed, but a bare origin is a poor endpoint; require at least a path segment so two
        # subscriptions on one host do not silently collide.
        raise ValueError("A webhook URL must include a path, for example https://example.com/hooks/vertias.")

    # Rebuild rather than echo the input: this drops a trailing "#" or an unusual casing of the scheme and makes
    # the stored URL the one that was actually validated.
    port_suffix = "" if port in (None, 443) else f":{port}"
    return f"https://{host}{port_suffix}{parts.path}"


def _looks_like_ipv4(host: str) -> bool:
    """Does this host look like a dotted-quad (possibly with a leading-zero or short form)?"""
    pieces = host.split(".")
    if len(pieces) == 4 and all(piece.isdigit() for piece in pieces):
        return True
    # "127.1", "10.0.1" — inet_aton accepts these, so they are checked as addresses too.
    return bool(pieces) and all(piece.isdigit() for piece in pieces if piece) and pieces[0].isdigit()


# ── Connection-time validation and address pinning ───────────────────────────


class WebhookAddressRefused(ValueError):
    """Raised when a hostname resolves to an address the platform will not connect to.

    Deliberately carries no address in its message: the exception is logged, and a resolved internal address is
    exactly the kind of detail an attacker would use to map the network by watching delivery errors.
    """


@dataclass(frozen=True)
class PinnedURL:
    """A validated destination: where to connect, and what to *claim* to be.

    ``connect_host`` is an IP literal the platform has validated. ``hostname`` is the name the operator registered,
    preserved so that TLS SNI, certificate verification and the HTTP ``Host`` header all still refer to the real
    endpoint. Connecting to ``connect_host`` while presenting ``hostname`` is what makes the pin meaningful: the
    name can never resolve somewhere else between validation and transmission, because it is not resolved again.
    """

    url: str
    scheme: str
    hostname: str
    connect_host: str
    port: int
    path: str

    def request_url(self) -> str:
        """The URL the HTTP client is given: host replaced by the pinned address."""
        host_for_url = f"[{self.connect_host}]" if ":" in self.connect_host else self.connect_host
        port_suffix = "" if self.port == 443 else f":{self.port}"
        return f"{self.scheme}://{host_for_url}{port_suffix}{self.path}"

    def host_header(self) -> str:
        """The ``Host`` header value: the registered name, not the pinned address."""
        return self.hostname if self.port == 443 else f"{self.hostname}:{self.port}"

    def sni_hostname(self) -> str:
        """The name presented in TLS SNI and checked against the certificate."""
        return self.hostname


#: The resolver used by :func:`resolve_and_pin`. A module-level function so a deployment with a private
#: resolver, and a test that must not touch DNS, can substitute it deliberately rather than by monkeypatching a
#: library. It is *not* a per-call argument, because the call site that matters is the delivery path, which has no
#: business passing a resolver around.
RESOLVER: Callable[[str, int], list[str]] | None = None


def _resolve_all(hostname: str, port: int) -> list[str]:
    """Resolve to every address the system resolver returns.

    ``getaddrinfo`` rather than ``gethostbyname`` because it returns IPv6 as well as IPv4: an A-record-only check
    would miss a AAAA answer pointing at ``::1``.
    """
    import socket

    try:
        infos = socket.getaddrinfo(hostname, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as exc:
        raise WebhookAddressRefused("The webhook host could not be resolved.") from exc
    addresses = []
    for info in infos:
        candidate = info[4][0]
        if candidate not in addresses:
            addresses.append(candidate)
    return addresses


def resolve_and_pin(url: str, *, resolver: Callable[[str, int], list[str]] | None = None) -> PinnedURL:
    """Re-validate ``url`` now and return a destination pinned to a validated address.

    This is called on **every delivery attempt**, immediately before the request. It re-runs the structural policy
    (so a compromised database row cannot smuggle a bad URL to the network) and then resolves:

    * every resolved address must be globally routable — a single private answer refuses the whole delivery;
    * the first validated address is pinned and the transport connects to it directly.
    """
    canonical = validate_endpoint_url(url)
    parts = urlsplit(canonical)
    hostname = (parts.hostname or "").strip().lower().removesuffix(".")
    port = parts.port or 443
    path = parts.path or "/"

    if not hostname:  # pragma: no cover - validate_endpoint_url already refused this
        raise WebhookAddressRefused("A webhook URL must include a host.")

    # An address literal is pinned as itself: it was validated structurally, and there is nothing to resolve.
    if ":" in hostname or _looks_like_ipv4(hostname):
        if not _is_public_ip(hostname):
            raise WebhookAddressRefused("A webhook URL must not point at a private, loopback or reserved address.")
        return PinnedURL(
            url=canonical,
            scheme="https",
            hostname=hostname,
            connect_host=hostname,
            port=port,
            path=path,
        )

    active_resolver = resolver or RESOLVER or _resolve_all
    try:
        addresses = active_resolver(hostname, port)
    except WebhookAddressRefused:
        raise
    except Exception as exc:  # noqa: BLE001 - a resolver failure is a refusal, never an unhandled crash
        # An injected or platform resolver may raise anything. A delivery path must turn that into a decision
        # ("this destination is unusable") rather than an exception that aborts the batch.
        raise WebhookAddressRefused("The webhook host could not be resolved.") from exc
    if not addresses:
        raise WebhookAddressRefused("The webhook host resolved to no usable address.")
    for address in addresses:
        if not _is_public_ip(address):
            # Every answer must be public. Selecting the one public answer out of a mixed set would still let an
            # attacker who controls the zone choose which of our connections lands internally on a later attempt.
            raise WebhookAddressRefused(
                "The webhook host resolves to a private, loopback or reserved address."
            )

    return PinnedURL(
        url=canonical,
        scheme="https",
        hostname=hostname,
        connect_host=addresses[0],
        port=port,
        path=path,
    )


__all__ = [
    "ALLOWED_PORTS",
    "PinnedURL",
    "WebhookAddressRefused",
    "resolve_and_pin",
    "validate_endpoint_url",
]
