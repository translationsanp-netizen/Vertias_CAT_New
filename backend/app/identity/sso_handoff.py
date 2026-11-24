"""Phase 24 — the one-shot handoff between the callback and the application.

Why this exists
---------------
An OpenID Connect callback is a **top-level browser navigation**. The identity provider redirects the browser to
``https://api.example.org/api/v1/auth/sso/{key}/callback?code=…&state=…``, and the platform's answer to that
navigation must itself be a navigation — a ``JSONResponse`` would leave the user staring at a JSON document.

The obvious shortcut is to put the issued session token in the redirect:

    Location: /dashboard#access_token=eyJ…

That is wrong for three independent reasons, any one of which is enough to reject it:

* a token in a URL lands in browser history, in the ``Referer`` header of every subsequent request to a third
  party, and in any proxy or access log along the way;
* it moves a bearer credential into the *application* layer, which then has to be trusted to strip it before
  anything else renders;
* it makes the redirect the authority on who is signed in, when the API already is.

The near-miss is to fix only the first: mint a one-shot handoff and then put **that** in the redirect query
string (``Location: /login?sso_handoff=…``). It is still a bearer capability in a URL — shorter-lived than a
session token, but equally written to history, ``Referer`` headers and access logs, and still collectable by
anything that can read a URL. The handoff therefore never touches a URL at all:

    Location: https://app.example.org/login?sso=complete
    Set-Cookie: tmu_sso_handoff=<one-shot>; HttpOnly; Secure; Path=/api/v1/auth/sso; Max-Age=60

The browser is sent to the frontend with a **non-secret marker**, and the handoff travels in an ``HttpOnly``
cookie scoped to the SSO routes. The application redeems it with ``POST /api/v1/auth/sso/handoff`` — no secret
in the path, none in the body, none in the query — and receives the ordinary JSON login payload in the response
body. The session token exists only inside that response body.

Binding the handoff to the initiating browser
---------------------------------------------
A cookie on its own is a capability: anyone who can plant the value in a browser can use it. So redemption
requires **two** cookies that were issued to the same browser for the same attempt:

* ``tmu_sso_handoff`` — minted at the callback, and
* ``tmu_sso_binding`` — the browser transaction secret set when the flow *started*, which never travelled
  through the identity provider.

The store keeps only the domain-separated SHA-256 of the binding secret, and compares it with
:func:`hmac.compare_digest` **before** consuming anything. A redemption presenting a valid handoff without the
matching binding is refused *without burning the handoff*, exactly like a mismatched callback does not burn an
authorization state: an attacker who copies a cookie out of a shared machine cannot spend the legitimate
browser's sign-in, and the legitimate browser can still complete it.

What a handoff token is — and is not
------------------------------------
It is **not** an authorization. By the time one is minted:

1. the provider was found and is active;
2. the authorization state was consumed exactly once *and* matched the initiating browser's cookie;
3. the code was exchanged and the ``id_token`` verified against the provider's JWKS (signature, issuer,
   audience, nonce, expiry);
4. the claims were resolved to a user under the account-linking policy;
5. the MFA gate was evaluated — and if it demanded a step, the handoff carries the **challenge**, not a session.

A handoff therefore redeems a result that has *already been decided*. It cannot be used to authenticate
anything, only to collect the outcome of an authentication that happened a moment ago. It is:

* **single-use** — the entry is removed inside the same critical section that validates it, so two concurrent
  redemptions cannot both win;
* **60 seconds old at most** — it only has to survive one page load;
* **bound to its organisation** — the payload is created for one tenant and a probe for another is refused;
* stored as a **SHA-256 hash only**, exactly like the session tokens and SCIM tokens, so a memory dump cannot
  reconstruct a usable value.

In memory, not in the database
------------------------------
The handoff is a ~60-second artefact with no evidentiary value: it is not audit evidence (the security ledger
records the *login*, not the handoff), it must not survive a restart in a usable form, and adding an eighth
table to ``0038`` for something this short-lived would be schema for a cache. A bounded, process-local,
thread-safe map is the right store. The trade-off is explicit: in a multi-process deployment a handoff minted
by worker A cannot be redeemed at worker B, so the redemption must reach the same worker. That is why the token
is only ever used by the browser that received it, in the request immediately following the redirect — and why
the deployment note in ``docs/phase24-identity-federation.md`` says the ``redirect=1`` mode requires sticky
routing or a single API process. The JSON mode has no such requirement.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

#: How long a handoff may be redeemed. One page load, not one working session.
HANDOFF_TTL_SECONDS = 60

#: A bound on concurrent handoffs, so an unauthenticated caller looping the callback cannot grow this without
#: limit. Reaching the bound evicts the oldest entry rather than refusing the sign-in: a user must never be
#: unable to sign in because an attacker filled a cache.
MAX_LIVE_HANDOFFS = 4096


@dataclass(frozen=True)
class HandoffPayload:
    """The already-decided outcome of one callback, waiting to be collected exactly once."""

    organisation_id: str
    result: dict[str, Any]
    expires_at: float
    #: SHA-256 of the *browser binding* secret of the browser that started this flow. Redemption must present
    #: the raw value as the `tmu_sso_binding` cookie. This is what makes the handoff non-transferable: a value
    #: copied into another browser is a value that browser cannot use.
    binding_hash: str


def _hash(raw: str) -> str:
    """Hash a handoff token, domain-separated so it cannot collide with any other stored digest."""
    return hashlib.sha256(b"tmu-cat-sso-handoff\x00" + raw.encode("utf-8")).hexdigest()


class HandoffStore:
    """A bounded, thread-safe, process-local store of one-shot handoff payloads.

    Deliberately small and boring: a dict, a lock, and an eviction rule that prefers expiry over size.
    """

    def __init__(self, *, ttl_seconds: int = HANDOFF_TTL_SECONDS, max_live: int = MAX_LIVE_HANDOFFS) -> None:
        self._ttl = ttl_seconds
        self._max_live = max_live
        self._lock = threading.Lock()
        self._entries: dict[str, HandoffPayload] = {}

    def mint(
        self, *, organisation_id: str, result: dict[str, Any], binding_hash: str
    ) -> tuple[str, float]:
        """Create a handoff token. Returns ``(raw_token, expires_at_epoch_seconds)``.

        The raw value is returned here and nowhere else: it is written into one ``Set-Cookie`` header and then
        forgotten by the server, which keeps only its hash.
        """
        raw = secrets.token_urlsafe(32)
        now = time.monotonic()
        payload = HandoffPayload(
            organisation_id=organisation_id,
            result=result,
            expires_at=now + self._ttl,
            binding_hash=binding_hash,
        )
        with self._lock:
            self._evict_locked(now)
            if len(self._entries) >= self._max_live:
                # Evict the entry closest to expiry. Refusing a *new* sign-in to protect an old one would be
                # the wrong trade: the oldest handoff is the one least likely to still be needed.
                oldest = min(self._entries.items(), key=lambda item: item[1].expires_at)
                self._entries.pop(oldest[0], None)
            self._entries[_hash(raw)] = payload
        return raw, time.time() + self._ttl

    def redeem(
        self,
        raw_token: str | None,
        *,
        browser_binding: str | None = None,
        organisation_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Consume a handoff, for this browser and this tenant only.

        Unknown, expired and already-redeemed are one answer on purpose: a caller holding a stale value learns
        nothing about whether it was ever valid.

        A **binding** mismatch is different, and is handled differently: the entry is left in place, because a
        refused attempt from the *wrong* browser must not destroy the *right* browser's sign-in. Nothing is
        leaked to the refused caller either way, and the attempt is recorded on the security ledger by the
        route that calls this.
        """
        if not isinstance(raw_token, str) or not raw_token.strip():
            return None
        key = _hash(raw_token.strip())
        presented_binding = _binding_hash((browser_binding or "").strip())
        now = time.monotonic()
        with self._lock:
            payload = self._entries.get(key)
            if payload is None:
                self._evict_locked(now)
                return None
            if payload.expires_at <= now:
                self._entries.pop(key, None)
                self._evict_locked(now)
                return None
            if not hmac.compare_digest(payload.binding_hash, presented_binding):
                # Not this browser. The entry survives so the browser it *was* issued to can still collect it.
                return None
            if organisation_id is not None and payload.organisation_id != organisation_id:
                # The token was minted for another tenant, so it is unusable and is dropped rather than left
                # for a legitimate redemption that cannot exist.
                self._entries.pop(key, None)
                return None
            self._entries.pop(key, None)
            self._evict_locked(now)
        return payload.result

    def _evict_locked(self, now: float) -> None:
        expired = [key for key, entry in self._entries.items() if entry.expires_at <= now]
        for key in expired:
            self._entries.pop(key, None)

    def clear(self) -> None:
        """Drop everything. Used by tests, and by nothing in production."""
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:  # pragma: no cover - introspection only
        with self._lock:
            return len(self._entries)


def _binding_hash(raw: str) -> str:
    """Domain-separated hash of a browser binding secret.

    Identical construction to `app.identity.federation._binding_hash` and deliberately re-stated here rather
    than imported: the two modules must agree on the digest, and a test asserts that they do. Importing it
    would make `identity.federation` → `identity.sso_handoff` a cycle for the sake of one `sha256` call.
    """
    return hashlib.sha256(b"tmu-cat-sso-browser-binding\x00" + raw.encode("utf-8")).hexdigest()


#: The process-wide store. One per worker, by design (see the module docstring).
HANDOFFS = HandoffStore()


__all__ = [
    "HANDOFFS",
    "HANDOFF_TTL_SECONDS",
    "MAX_LIVE_HANDOFFS",
    "HandoffPayload",
    "HandoffStore",
]
