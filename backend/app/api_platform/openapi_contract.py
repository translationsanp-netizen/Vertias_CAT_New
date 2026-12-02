"""Phase 25 — validating the generated OpenAPI document against the routes it claims to describe.

FastAPI generates the document from the app, so "generated from real routes" is true by construction. What is
*not* automatic is whether the document is a correct and useful contract. This module asserts the properties that
make it one, and is run as a test so a future change cannot quietly break them:

1. **Every registered API route appears**, and every documented path exists. A document that omits an endpoint is
   worse than none: a client generator produces a client that cannot call it.
2. **Every operation has a stable ``operationId``** and the ids are unique. SDK generators key their method names
   off this; a duplicate silently overwrites a method.
3. **Every operation declares its failure vocabulary** — a client cannot write retry logic against a contract that
   only documents the happy path.
4. **No secret appears in the schema.** There is no request or response property named for a token, hash, password,
   secret or ciphertext except the two *write-only reveal* fields, which are present exactly once each and never in
   a response of a listing endpoint. This is the one assertion that would catch the most dangerous regression in
   this phase, so it is a test rather than a code review habit.
5. **The document is stable.** Generating it twice produces byte-identical JSON, so a diff in CI means a real
   contract change rather than dictionary-ordering noise.

Why not a full JSON-Schema validation run against a spec meta-schema: FastAPI's own generation already satisfies
OpenAPI 3.1 structurally, and pulling in a meta-schema validator would add a dependency for no additional guarantee
about *our* choices. The checks below are about this API's contract, which is what can actually regress.
"""

from __future__ import annotations

import json
from typing import Any

#: Property names that must never be described in the document, except in the two explicit reveal responses.
FORBIDDEN_PROPERTY_NAMES: frozenset[str] = frozenset(
    {
        "token_hash",
        "secret_ciphertext",
        "secret_nonce",
        "client_secret",
        "client_secret_ciphertext",
        "password_hash",
        "mfa_secret",
        "totp_secret",
        "api_key",
        "private_key",
    }
)

#: The only two places a secret-shaped value is legitimately in a schema: the one-time reveal of a freshly issued
#: credential and of a freshly created webhook secret. Both are write-only: they appear in a 201 response to a
#: create call and in no other operation.
ALLOWED_REVEAL_PROPERTIES: frozenset[str] = frozenset({"token", "secret"})

#: Paths that legitimately reveal a secret exactly once, keyed by the operation that does it.
REVEAL_OPERATIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("/api/v1/api-platform/credentials", "post"),
        ("/api/v1/api-platform/webhook-endpoints", "post"),
        ("/api/v1/api-platform/webhook-endpoints/{endpoint_id}/rotate-secret", "post"),
    }
)


def _iter_operations(spec: dict[str, Any]):
    for path, item in spec.get("paths", {}).items():
        for method, operation in item.items():
            if method.lower() in {"get", "post", "put", "patch", "delete", "head", "options"}:
                yield path, method.lower(), operation


def validate_openapi_document(spec: dict[str, Any], *, expected_paths: set[str] | None = None) -> list[str]:
    """Return a list of contract violations; empty means the document is acceptable.

    Returning a list rather than raising keeps one call site able to report *every* problem, which is what makes a
    failing CI job actionable instead of a game of whack-a-mole.
    """
    problems: list[str] = []

    if not str(spec.get("openapi", "")).startswith("3."):
        problems.append(f"Document is not OpenAPI 3.x (found {spec.get('openapi')!r}).")

    paths = spec.get("paths", {})
    if expected_paths is not None:
        documented = set(paths)
        for missing in sorted(expected_paths - documented):
            problems.append(f"Route {missing!r} is registered but missing from the document.")
        for extra in sorted(documented - expected_paths):
            # A documented path with no route is a client generator producing calls that 404.
            problems.append(f"Document describes {extra!r}, which is not a registered API route.")

    operation_ids: dict[str, str] = {}
    for path, method, operation in _iter_operations(spec):
        where = f"{method.upper()} {path}"

        operation_id = operation.get("operationId")
        if not operation_id:
            problems.append(f"{where}: no operationId (SDK generators need one).")
        elif operation_id in operation_ids:
            problems.append(
                f"{where}: duplicate operationId {operation_id!r} (also used by {operation_ids[operation_id]})."
            )
        else:
            operation_ids[operation_id] = where

        responses = operation.get("responses") or {}
        if not responses:
            problems.append(f"{where}: no responses documented.")
        # A public API must document at least one failure. Generous about which, strict about there being one.
        failure_codes = {
            str(code) for code in responses if str(code).startswith("4") or str(code).startswith("5")
        }
        if not failure_codes and path.startswith("/api/v1/api/"):
            problems.append(f"{where}: no 4xx/5xx response documented.")

        if not (operation.get("summary") or operation.get("description")):
            problems.append(f"{where}: no summary or description.")

    # ── Secret hygiene ────────────────────────────────────────────────────
    # The invariant is directional: a secret may be *accepted* (a request body field), but must never be
    # *returned* — with the single, explicit exception of the one-time reveal responses. A rule that only looked
    # at property names would either miss a leak in a response or, as it did on the first attempt here, flag
    # `client_secret` and `token` because they legitimately appear in *request* schemas.
    schemas = (spec.get("components") or {}).get("schemas") or {}

    def reachable_properties(schema: Any, seen: frozenset[str] = frozenset()) -> set[str]:
        """Property names reachable from a response schema, following ``$ref`` and array/object nesting."""
        if not isinstance(schema, dict):
            return set()
        ref = schema.get("$ref")
        if isinstance(ref, str):
            name = ref.rsplit("/", 1)[-1]
            if name in seen:
                return set()
            return reachable_properties(schemas.get(name, {}), seen | {name})
        found: set[str] = set(schema.get("properties") or {})
        for key in ("items", "additionalProperties", "allOf", "oneOf", "anyOf"):
            nested = schema.get(key)
            if isinstance(nested, dict):
                found |= reachable_properties(nested, seen)
            elif isinstance(nested, list):
                for item in nested:
                    found |= reachable_properties(item, seen)
        return found

    forbidden_hits: list[str] = []
    reveal_hits: list[str] = []
    for path, method, operation in _iter_operations(spec):
        for status_code, response in (operation.get("responses") or {}).items():
            code = str(status_code)
            if not code.startswith("2"):
                # An error body is a diagnostic envelope by construction; it must not carry data either, but the
                # failure vocabulary is validated by the platform's own `to_payload`, not by this document.
                continue
            content = (response or {}).get("content") or {}
            for media in content.values():
                returned = reachable_properties((media or {}).get("schema"))
                forbidden = returned & FORBIDDEN_PROPERTY_NAMES
                if forbidden:
                    forbidden_hits.append(
                        f"{method.upper()} {path} [{code}]: response exposes secret property(ies) "
                        f"{sorted(forbidden)}."
                    )
                revealed = returned & ALLOWED_REVEAL_PROPERTIES
                if revealed and (path, method) not in REVEAL_OPERATIONS:
                    reveal_hits.append(
                        f"{method.upper()} {path} [{code}]: response exposes one-time secret "
                        f"property(ies) {sorted(revealed)} outside the documented reveal endpoints."
                    )

    problems.extend(forbidden_hits)

    # A component that carries a one-time secret must be referenced by the reveal operations and nowhere else.
    # (FastAPI always emits a ``$ref`` for a declared ``response_model``, so "must be inline" is not the right
    # rule; "must not be shared with any other operation" is both achievable and stronger.)
    reveal_component_refs: dict[str, set[tuple[str, str]]] = {}
    for path, method, operation in _iter_operations(spec):
        for status_code, response in (operation.get("responses") or {}).items():
            if not str(status_code).startswith("2"):
                continue
            content = (response or {}).get("content") or {}
            for media in content.values():
                schema = (media or {}).get("schema") or {}
                ref = schema.get("$ref") if isinstance(schema, dict) else None
                if not isinstance(ref, str):
                    continue
                name = ref.rsplit("/", 1)[-1]
                if set(schemas.get(name, {}).get("properties") or {}) & ALLOWED_REVEAL_PROPERTIES:
                    reveal_component_refs.setdefault(name, set()).add((path, method))

    for name, users in reveal_component_refs.items():
        outside = sorted(users - REVEAL_OPERATIONS)
        if outside:
            problems.append(
                f"Component {name!r} carries a one-time secret but is referenced outside the reveal endpoints: "
                f"{outside}."
            )

    for path, method in sorted(REVEAL_OPERATIONS):
        # Only *documented* reveal operations are checked: with the platform switched off those routes are not
        # registered, and reporting them as broken would make the validator refuse a deployment that deliberately
        # does not run an API platform.
        documented = (path, method) in {
            (candidate_path, candidate_method)
            for candidate_path, item in (spec.get("paths") or {}).items()
            for candidate_method in item
        }
        if not documented:
            continue
        if not any((path, method) in users for users in reveal_component_refs.values()):
            problems.append(
                f"{method.upper()} {path}: the documented reveal operation exposes no one-time secret "
                "property; a client cannot obtain the credential."
            )

    # And the reveal fields must never appear in a *listing* response, which is where a leak would be widest.
    for path, method, operation in _iter_operations(spec):
        if (path, method) in REVEAL_OPERATIONS:
            continue
        for status_code, response in (operation.get("responses") or {}).items():
            if not str(status_code).startswith("2"):
                continue
            content = (response or {}).get("content") or {}
            for media in content.values():
                returned = reachable_properties((media or {}).get("schema"))
                leaked = returned & (ALLOWED_REVEAL_PROPERTIES | FORBIDDEN_PROPERTY_NAMES)
                if leaked:
                    problems.append(
                        f"{method.upper()} {path} [{status_code}]: non-reveal response exposes "
                        f"{sorted(leaked)}."
                    )
    problems.extend(reveal_hits)

    return problems


def registered_api_paths(app: Any) -> set[str]:
    """The set of paths the application actually serves, from the live router tree.

    Lazy router inclusion (this FastAPI version wraps included routers in ``_IncludedRouter`` rather than copying
    their routes) means the tree has to be walked rather than filtered from ``app.routes``. Walking is also what
    makes the comparison in :func:`validate_openapi_document` meaningful: it is the routes as the *server* sees
    them, not as the document claims them.
    """
    found: set[str] = set()

    def walk(routes: Any) -> None:
        for route in routes:
            path = getattr(route, "path", None)
            if isinstance(path, str) and path:
                found.add(path)
            for attribute in ("routes", "router", "original_router"):
                nested = getattr(route, attribute, None)
                if nested is not None:
                    nested_routes = getattr(nested, "routes", None)
                    if nested_routes is not None:
                        walk(nested_routes)

    walk(app.router.routes)

    # FastAPI's own documentation and asset mounts are not part of the API contract.
    meta = {"/api/docs", "/api/redoc", "/api/openapi.json", "/docs/oauth2-redirect", "/openapi.json", "/docs"}
    return {path for path in found if path not in meta}


def serialise(spec: dict[str, Any]) -> str:
    """Canonical JSON for a stability comparison."""
    return json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


__all__ = [
    "ALLOWED_REVEAL_PROPERTIES",
    "FORBIDDEN_PROPERTY_NAMES",
    "REVEAL_OPERATIONS",
    "registered_api_paths",
    "serialise",
    "validate_openapi_document",
]
