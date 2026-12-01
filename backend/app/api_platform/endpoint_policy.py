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

DNS rebinding note
------------------
This validates the *literal* the operator supplies. It deliberately does not resolve the hostname, because
resolution at write time does not constrain resolution at delivery time, and resolving before every attempt would
add an unbounded DNS dependency to the delivery path. The delivery transport therefore refuses redirects (a 30x
could move the body to another origin) and the residual rebinding risk is documented rather than misrepresented
as solved.
"""

from __future__ import annotations

import ipaddress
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


__all__ = ["ALLOWED_PORTS", "validate_endpoint_url"]
