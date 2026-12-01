"""Phase 25 — the closed scope vocabulary and its enforcement.

A scope is a *permission to act on a resource class*, not a role. The vocabulary is closed: there is no wildcard
and no "admin" scope, because a wildcard automatically grants every scope added in future phases, which is
precisely how an API surface grows a hole nobody chose.

Enforcement happens in two places, deliberately
----------------------------------------------
1. **Application logic** (`require_scope`) — returns a `CatDomainError`, so the caller sees the platform's normal
   error envelope.
2. **PostgreSQL** (the `0039` migration) — a CHECK constraint on `api_credentials.scopes` rejects any stored
   string outside the vocabulary, and a NOT NULL/format rule rejects an empty scope list.

The second is not redundant. An application check protects the request path; a database check protects the data.
A future code path, a migration, an operator with `psql`, or a bug in a bulk update can all write a scope list
that the application never validated — and only the constraint is positioned to refuse it.
"""

from __future__ import annotations

from collections.abc import Iterable

#: The complete vocabulary. Adding a scope is a code change *and* a migration, and that is intentional: it makes
#: a permission expansion a reviewable event rather than an accident.
API_CREDENTIAL_SCOPES: tuple[str, ...] = (
    "projects:read",
    "projects:write",
    "documents:read",
    "documents:write",
    "tm:read",
    "tm:write",
    "glossary:read",
    "glossary:write",
    "quality:read",
    "reports:read",
    "webhooks:read",
    "webhooks:write",
)

SCOPE_SET: frozenset[str] = frozenset(API_CREDENTIAL_SCOPES)

#: Read scopes are implied by the matching write scope. A credential that may write translations must be able to
#: read what it just wrote, otherwise every client has to request both and half of them get it wrong.
_IMPLIED_BY_WRITE: dict[str, str] = {
    "projects:write": "projects:read",
    "documents:write": "documents:read",
    "tm:write": "tm:read",
    "glossary:write": "glossary:read",
    "webhooks:write": "webhooks:read",
}


def parse_scopes(raw: str | Iterable[str] | None) -> tuple[str, ...]:
    """Parse a stored/delivered scope list into a stable, de-duplicated tuple.

    Accepts the space-joined storage form or any iterable. Raises `ValueError` on anything outside the closed
    vocabulary, so an unknown scope is loudly rejected rather than silently dropped — a silently dropped scope
    looks identical to a granted one until the request that needs it fails in production.
    """
    if raw is None:
        return ()
    if isinstance(raw, str):
        items = raw.split()
    else:
        items = [str(item) for item in raw]
    normalised: list[str] = []
    for item in items:
        candidate = item.strip()
        if not candidate:
            continue
        if candidate not in SCOPE_SET:
            raise ValueError(f"Unknown API scope: {candidate!r}")
        if candidate not in normalised:
            normalised.append(candidate)
    return tuple(normalised)


def serialise_scopes(scopes: Iterable[str]) -> str:
    """Render scopes in vocabulary order, space-joined, so two equal sets store identically."""
    chosen = set(parse_scopes(scopes))
    return " ".join(scope for scope in API_CREDENTIAL_SCOPES if scope in chosen)


def expand_scopes(scopes: Iterable[str]) -> frozenset[str]:
    """The effective grant: the stored scopes plus the read scopes their writes imply."""
    granted = set(parse_scopes(scopes))
    effective = set(granted)
    for write_scope, read_scope in _IMPLIED_BY_WRITE.items():
        if write_scope in granted:
            effective.add(read_scope)
    return frozenset(effective)


def has_scope(granted: Iterable[str], required: str) -> bool:
    """Does this grant satisfy the required scope (directly or by implication)?"""
    return required in expand_scopes(granted)


def missing_scopes(granted: Iterable[str], required: Iterable[str]) -> tuple[str, ...]:
    """Which of the required scopes are not satisfied; empty means the request may proceed."""
    effective = expand_scopes(granted)
    return tuple(scope for scope in required if scope not in effective)


__all__ = [
    "API_CREDENTIAL_SCOPES",
    "SCOPE_SET",
    "expand_scopes",
    "has_scope",
    "missing_scopes",
    "parse_scopes",
    "serialise_scopes",
]
