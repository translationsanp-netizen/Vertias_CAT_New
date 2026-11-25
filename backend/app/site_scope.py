"""What a browser means by a *site*: the Public Suffix List, not a guess about dots.

Cookies are scoped to a site, and the cookie specification defines a site as a registrable domain — "the public
suffix, plus one label". Getting that wrong is not a cosmetic detail: an application that believes two hosts are
one site will choose `SameSite=Lax` for a cookie a browser will refuse to send, and the failure appears in
production as a sign-in that does not complete, with nothing in the logs to explain it.

Review round 4 found exactly that. An earlier version of this module kept a hand-written set of suffixes; it
listed `uk` but not `co.uk`, so `app.alpha.co.uk` and `api.beta.co.uk` were both attributed to the site `co.uk`
and accepted as same-site. Their registrable domains are `alpha.co.uk` and `beta.co.uk` — two sites — and a
browser would never have shared a cookie between them. A curated subset cannot be "browser-equivalent", so this
module now reads the real list.

Where the data comes from
-------------------------
`publicsuffixlist` publishes the upstream Mozilla list as a package, with a new version for each upstream
revision (the calendar-suffixed releases, e.g. ``1.1.2.20261124``). It ships the ``.dat`` file *inside* the wheel,
so the parser never needs the network at runtime, and **the ICANN section and the private section are both
used**. That second part matters here: the platform's approved hosting (Cloudflare Pages, Render, Vercel) lives in
the private section, so `a.pages.dev` and `b.pages.dev` are different sites only because the private section says
so. A version that ignored it would accept the very deployment this phase rejects.

The update strategy
-------------------
The list is a **dependency, pinned in `backend/pyproject.toml`**, not a file in this repository:

* updating is a routine dependency bump (`pip install -U publicsuffixlist`) — reviewed like any other, with the
  regression cases in `tests/unit/test_phase24_public_suffix.py` re-run against the new data;
* the exact data revision is observable at runtime (`public_suffix_list_version()`), so an incident can be traced
  to the list it was running;
* if the package is ever missing, the application **refuses to start** rather than silently falling back to a
  heuristic — a fallback here would reintroduce the bug this module exists to prevent, and would do it silently.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from typing import Any

#: ``publicsuffixlist`` is a hard dependency of the backend, but the import is explicit here so that a packaging
#: mistake fails with a message that says what is wrong instead of an AttributeError three frames away.
try:  # pragma: no cover - exercised by the "missing dependency" test through import machinery
    from publicsuffixlist import PublicSuffixList
except ImportError as error:  # pragma: no cover
    raise ImportError(
        "publicsuffixlist is required: the same-site decision for SSO cookies must use the real Public Suffix "
        "List, not a hand-maintained approximation. Install the backend's dependencies "
        "(`pip install -e backend`)."
    ) from error


@lru_cache(maxsize=1)
def _list() -> Any:
    """One parsed list per process.

    Parsing is a few hundred microseconds and the object is immutable once built, so it is cached rather than
    rebuilt per call. `accept_unknown=False` is deliberate: the decision this module makes gates a security
    property, and "unrecognised suffix, assume it is fine" is the wrong way to be wrong.
    """
    return PublicSuffixList(accept_unknown=False)


def public_suffix_list_version() -> str:
    """The data revision in use, for the startup log and for incident diagnosis."""
    import publicsuffixlist

    return getattr(publicsuffixlist, "__version__", "unknown")


@lru_cache(maxsize=1)
def _list_with_unknown() -> Any:
    """A second parser that tolerates a TLD the list has not caught up with.

    A brand-new gTLD is not a reason to fail an unrelated deployment, so an unknown TLD is treated as a suffix —
    the conservative reading, because it can only ever make two hosts *different* sites, never accidentally
    same-site. The strict parser is asked first; this one is the fallback, so the fallback is visible and named.
    """
    return PublicSuffixList(accept_unknown=True)


@lru_cache(maxsize=1)
def _icann_list() -> Any:
    """The ICANN section alone, so "is this suffix a hosting provider's private entry?" is answerable."""
    return PublicSuffixList(accept_unknown=False, only_icann=True)


def _is_ip(host: str) -> bool:
    """True for an IPv4 or IPv6 literal. Brackets and a zone suffix are stripped first."""
    candidate = host.strip("[]")
    candidate = candidate.split("%", 1)[0]
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return False
    return True


def registrable_site(host_or_origin: str) -> str:
    """The registrable domain of a host or `scheme://host[:port]` value — the browser's notion of a site.

    Returns the empty string for input that has no site at all (empty, a bare public suffix such as `co.uk`, or a
    URL whose host is missing). An IP literal is its own site, because it has no registrable domain and the port
    is not part of a site: `https://127.0.0.1:5173` and `https://127.0.0.1:8000` are one site, two different IPs
    are two.
    """
    host = host_of(host_or_origin)
    if not host:
        return ""
    if _is_ip(host):
        return host
    if host == "localhost" or host.endswith(".localhost"):
        # A loopback development deployment: the whole name is the site, so the common localhost:5173 /
        # localhost:8000 pair is one site. (The list does contain `localhost`; handling it explicitly keeps the
        # intent visible and independent of the data revision.)
        return "localhost"
    suffix = _list().publicsuffix(host)
    if suffix is None:
        suffix = _list_with_unknown().publicsuffix(host)
    suffix = str(suffix or "")
    if not suffix or suffix == host:
        # The host *is* a public suffix (`co.uk`, `github.io`) or the list knows nothing about it. Neither has a
        # registrable domain, so nothing can be shared: every such host is its own site.
        return host
    labels = host.split(".")
    suffix_labels = suffix.split(".")
    site = ".".join(labels[-(len(suffix_labels) + 1):])
    return site


def scheme_of(origin: str) -> str:
    """The scheme of a `scheme://host[:port]` value, lowercased, or `""` when there is none."""
    return origin.strip().split("://", 1)[0].lower() if "://" in origin else ""


#: Schemes under which a browser treats a host as trustworthy for `Secure` cookies. `http` is not one of them:
#: a browser refuses to store a `Secure` cookie from a plaintext origin at all, so no amount of `SameSite` debate
#: makes a mixed-scheme pair work.
_SECURE_SCHEMES = frozenset({"https", "wss"})


def is_secure_origin(origin: str) -> bool:
    """Whether the origin is one a browser will accept a `Secure` cookie from (or send one to)."""
    return scheme_of(origin) in _SECURE_SCHEMES


def is_same_site(frontend: str, backend: str) -> bool:
    """The browser's *schemeful* same-site question, for two configured origins.

    The registrable domain decides the site, **and** both origins must be secure. The second half is not a
    preference: every cookie in this flow is `Secure`, so a pair that mixes `https` with `http` cannot complete the
    journey in any browser, and calling such a pair "same site" would let a deployment configure `SameSite=Lax`,
    pass startup, and fail for the first person who tried to sign in. Hardened environments already require https
    by configuration; this makes the same answer hold in every environment, from the rule rather than from the
    environment's name.

    An empty or unparseable origin is never same-site: "we cannot tell" must not read as "it is fine".
    """
    if not frontend.strip() or not backend.strip():
        return False
    if scheme_of(frontend) not in _SECURE_SCHEMES or scheme_of(backend) not in _SECURE_SCHEMES:
        return False
    return registrable_site(frontend) == registrable_site(backend)


def host_of(origin: str) -> str:
    """The hostname of a `scheme://host[:port]` value, lowercased; the port is dropped (it is not part of a site)."""
    value = origin.strip()
    if "://" not in value:
        return value.split("/", 1)[0].split(":", 1)[0].lower()
    host = value.split("://", 1)[1]
    if host.startswith("["):  # IPv6 literal
        return host.split("]", 1)[0].lstrip("[").lower()
    return host.split("/", 1)[0].split(":", 1)[0].lower()


def public_suffix(host_or_origin: str) -> str:
    """The public suffix the list assigns to the host (`co.uk`, `com.au`, `pages.dev`), or `""` for an IP."""
    host = host_of(host_or_origin)
    if not host or _is_ip(host):
        return ""
    suffix = _list().publicsuffix(host)
    if suffix is None:
        suffix = _list_with_unknown().publicsuffix(host)
    return str(suffix or "")


def is_private_suffix(host_or_origin: str) -> bool:
    """Whether the host's suffix comes from the list's *private* section — i.e. a shared hosting provider.

    Computed by asking the ICANN-only parser the same question: when the full list's answer is longer than the
    ICANN-only answer, the extra labels came from the private section. That is the definition, rather than a
    reading of the parser's `is_private` helper, which answers a subtly different question (it reports True for
    an ordinary `app.example.com`, whose registrable domain is a *public* suffix `com`).

    The same-site decision does not need this distinction — a browser does not make it either — but the tests and
    the operator-facing description do, because "this failed because Pages is a shared suffix" is a different
    sentence from "these are two unrelated domains".
    """
    host = host_of(host_or_origin)
    if not host or _is_ip(host):
        return False
    full = public_suffix(host)
    icann_only = str(_icann_list().publicsuffix(host) or "")
    return bool(full) and full != icann_only


def describe_site(host_or_origin: str) -> dict[str, str]:
    """A small dictionary for logs and error messages: host, suffix, site, and which section the suffix is in."""
    return {
        "host": host_of(host_or_origin),
        "suffix": public_suffix(host_or_origin),
        "site": registrable_site(host_or_origin),
        "section": "private" if is_private_suffix(host_or_origin) else "icann",
    }
