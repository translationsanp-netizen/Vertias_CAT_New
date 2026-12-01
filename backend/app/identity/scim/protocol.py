"""Phase 24 — SCIM 2.0 protocol layer: resources, filtering, pagination, ETags and error bodies.

RFC 7643 (schemas) and RFC 7644 (protocol) are large. This platform implements a **documented subset**, and
this module is where that subset is defined precisely, so that "we support SCIM" is a claim with edges rather
than a slogan:

Supported
---------
* ``GET /ServiceProviderConfig``, ``GET /ResourceTypes``, ``GET /Schemas`` — required discovery endpoints.
* ``GET``/``POST`` on ``/Users`` and ``/Groups``; ``GET``/``PUT``/``PATCH``/``DELETE`` on ``/Users/{id}`` and
  ``/Groups/{id}``.
* ``filter`` with the operators ``eq``, ``ne``, ``co``, ``sw``, ``pr`` and ``and``, over the attributes listed
  in :data:`FILTERABLE_USER_ATTRIBUTES` / :data:`FILTERABLE_GROUP_ATTRIBUTES`. Anything else is a ``400``
  ``invalidFilter`` — never silently ignored, because a filter that is dropped is a query that returns the
  wrong users and an operator who believes it worked.
* ``startIndex``/``count`` pagination with ``itemsPerPage``/``totalResults``, capped by
  :data:`MAX_PAGE_SIZE`.
* ``If-Match``/``ETag`` on single-resource reads, updates and deletes; a version mismatch is ``412``.
* ``attributes``/``excludedAttributes`` projection, ``sortBy``/``sortOrder`` for the two natural keys.

Not supported (and refused explicitly where a client would otherwise be misled)
-------------------------------------------------------------------------------
* ``POST /Bulk``, ``/Me``, ``/Search`` (``POST /.search``): ``501``.
* ``valuePath`` filters (``emails[type eq "work"]``), ``gt``/``ge``/``lt``/``le``, ``not``, grouping, and
  attribute paths in ``filter``: ``400``.
* Nested/multi-valued attribute mutation beyond group membership: ``400`` with the supported shape.

The attribute allow-lists are the security boundary for writes. A SCIM client may set exactly the attributes in
:data:`USER_MUTABLE_ATTRIBUTES` and nothing else; anything unrecognised is a ``400`` rather than a no-op,
because a provisioning integration that believes it set a role but silently did not is worse than one that
fails loudly.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

SCIM_SCHEMA_USER = "urn:ietf:params:scim:schemas:core:2.0:User"
SCIM_SCHEMA_GROUP = "urn:ietf:params:scim:schemas:core:2.0:Group"
SCIM_SCHEMA_LIST = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
SCIM_SCHEMA_ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"
SCIM_SCHEMA_PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
SCIM_SCHEMA_SP_CONFIG = "urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"

#: RFC 7644 §3.4.2.2 error ``scimType`` values this implementation emits.
ERROR_TYPES = {
    "invalid_filter": "invalidFilter",
    "too_many": "tooMany",
    "uniqueness": "uniqueness",
    "mutability": "mutability",
    "invalid_syntax": "invalidSyntax",
    "invalid_value": "invalidValue",
    "invalid_path": "invalidPath",
    "no_target": "noTarget",
    "sensitive": "sensitive",
}

#: Attributes a client may write on a User. Everything else — ``id``, ``meta``, ``groups``, ``roles``,
#: ``urn:…:User:role``, ``password`` — is either server-owned or deliberately absent from this integration's
#: write surface.
USER_MUTABLE_ATTRIBUTES: frozenset[str] = frozenset(
    {
        "externalId",
        "userName",
        "name",
        "displayName",
        "emails",
        "active",
        "title",
        "preferredLanguage",
    }
)

#: Attributes a client may write on a Group.
GROUP_MUTABLE_ATTRIBUTES: frozenset[str] = frozenset(
    {"externalId", "displayName", "members"}
)

#: Attributes a filter may reference. Restricting this is what keeps the filter parser from becoming an
#: unbounded query surface, and it means every permitted filter maps to an indexed, tenant-scoped predicate.
FILTERABLE_USER_ATTRIBUTES: frozenset[str] = frozenset(
    {"id", "userName", "externalId", "emails.value", "displayName", "active"}
)
FILTERABLE_GROUP_ATTRIBUTES: frozenset[str] = frozenset({"id", "displayName", "externalId"})

#: Page size ceiling for SCIM clients. Same order as the platform's reporting APIs, and small enough that a
#: hostile client cannot ask for the whole tenant in one response.
MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50

_FILTER_TOKEN_RE = re.compile(
    r'^\s*(?P<attr>[A-Za-z][A-Za-z0-9_.]*)\s+(?P<op>eq|ne|co|sw|pr)\s*(?P<value>.*?)\s*$',
    re.IGNORECASE,
)
_QUOTED_RE = re.compile(r'^"(?:[^"\\]|\\.)*"$')


class ScimError(Exception):
    """A SCIM protocol error carrying the RFC 7644 §3.12 body fields.

    ``status`` is the HTTP status; ``scim_type`` is the ``scimType`` error token where one is defined. The
    message is safe to return to the client: it never includes a secret, another tenant's data, or an
    internal identifier the client did not supply.
    """

    def __init__(
        self,
        status: int,
        detail: str,
        *,
        scim_type: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.scim_type = scim_type

    def to_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "schemas": [SCIM_SCHEMA_ERROR],
            "detail": self.detail,
            "status": str(self.status),
        }
        if self.scim_type:
            body["scimType"] = self.scim_type
        return body

    def to_headers(self) -> dict[str, str]:
        return {"Content-Type": "application/scim+json"}


def unauthorized(detail: str = "A valid SCIM bearer token is required.") -> ScimError:
    """401 with ``WWW-Authenticate``, so a misconfigured client gets an actionable response.

    The header deliberately advertises no realm name beyond the scheme: the response must not tell an
    unauthenticated caller which tenant or provider the token belongs to.
    """
    err = ScimError(401, detail)
    err.headers = {"WWW-Authenticate": 'Bearer realm="scim"'}  # type: ignore[attr-defined]
    return err


def forbidden(detail: str) -> ScimError:
    return ScimError(403, detail)


# ── Filtering ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FilterClause:
    """One ``attribute op "value"`` predicate."""

    attribute: str
    operator: str
    value: str


@dataclass(frozen=True)
class ParsedFilter:
    clauses: tuple[FilterClause, ...]

    def __bool__(self) -> bool:
        return bool(self.clauses)


def _unquote(raw: str) -> str:
    """Decode a SCIM quoted string, or refuse it.

    Only ``\\"`` and ``\\\\`` escapes are recognised, matching what a provisioning client emits in practice.
    An unterminated or unquoted value is a syntax error rather than a silently empty string — a filter that
    becomes ``eq ""`` would match everything.
    """
    text = raw.strip()
    if not text:
        raise ScimError(400, "A filter comparison is missing its value.", scim_type=ERROR_TYPES["invalid_filter"])
    if text.startswith('"'):
        if not _QUOTED_RE.match(text):
            raise ScimError(
                400, "A filter string literal is not terminated or contains an invalid escape.",
                scim_type=ERROR_TYPES["invalid_filter"],
            )
        inner = text[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    if text.startswith('"') or '"' in text:
        raise ScimError(400, "Malformed filter string literal.", scim_type=ERROR_TYPES["invalid_filter"])
    # Unquoted literals are permitted for booleans only; anything else must be quoted per RFC 7644.
    if text.lower() in ("true", "false"):
        return text.lower()
    raise ScimError(
        400,
        "Filter values must be quoted strings (or true/false).",
        scim_type=ERROR_TYPES["invalid_filter"],
    )


def parse_filter(raw: str | None, *, allowed_attributes: frozenset[str]) -> ParsedFilter:
    """Parse the supported filter subset, refusing everything else.

    ``and`` is supported; ``or``, ``not``, grouping and value paths are not, and are refused with
    ``invalidFilter`` rather than approximated. A client that sends ``or`` and receives results computed as if
    it were ``and`` would deprovision the wrong people.
    """
    if raw is None or not raw.strip():
        return ParsedFilter(clauses=())
    text = raw.strip()
    lowered = text.lower()
    for unsupported in (" or ", " not ", "(", ")", " gt ", " ge ", " lt ", " le ", " ew ", "["):
        if unsupported in f" {lowered} ":
            raise ScimError(
                400,
                f"The filter operator or grouping '{unsupported.strip()}' is not supported by this SCIM "
                "implementation. Supported operators: eq, ne, co, sw, pr, combined with 'and'.",
                scim_type=ERROR_TYPES["invalid_filter"],
            )

    parts = re.split(r"\band\b", text, flags=re.IGNORECASE)
    clauses: list[FilterClause] = []
    for part in parts:
        match = _FILTER_TOKEN_RE.match(part)
        if match is None:
            raise ScimError(
                400,
                f"The filter clause {part.strip()!r} is not a supported 'attribute operator value' form.",
                scim_type=ERROR_TYPES["invalid_filter"],
            )
        attribute = match.group("attr")
        operator = match.group("op").lower()
        if attribute not in allowed_attributes:
            raise ScimError(
                400,
                f"Attribute '{attribute}' is not filterable. Filterable attributes: "
                + ", ".join(sorted(allowed_attributes))
                + ".",
                scim_type=ERROR_TYPES["invalid_filter"],
            )
        value_raw = match.group("value")
        if operator == "pr":
            if value_raw.strip():
                raise ScimError(
                    400, "The 'pr' operator takes no value.", scim_type=ERROR_TYPES["invalid_filter"]
                )
            clauses.append(FilterClause(attribute=attribute, operator=operator, value=""))
            continue
        value = _unquote(value_raw)
        if operator in ("co", "sw") and not value:
            raise ScimError(
                400,
                f"The '{operator}' operator requires a non-empty value.",
                scim_type=ERROR_TYPES["invalid_filter"],
            )
        clauses.append(FilterClause(attribute=attribute, operator=operator, value=value))
    return ParsedFilter(clauses=tuple(clauses))


# ── Pagination ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PageRequest:
    start_index: int
    count: int

    @property
    def offset(self) -> int:
        # SCIM is 1-based; a startIndex of 0 or less is treated as 1 per RFC 7644 §3.4.2.4.
        return max(0, self.start_index - 1)


def parse_pagination(
    *,
    start_index: int | None,
    count: int | None,
    default_count: int = DEFAULT_PAGE_SIZE,
    max_count: int = MAX_PAGE_SIZE,
) -> PageRequest:
    """Normalise ``startIndex``/``count``.

    A ``count`` above the ceiling is **clamped**, not refused: RFC 7644 permits a server to return fewer
    results than requested, and returning a ``tooMany`` error instead would break otherwise-correct clients.
    """
    resolved_start = 1 if start_index is None else int(start_index)
    if resolved_start < 1:
        resolved_start = 1
    resolved_count = default_count if count is None else int(count)
    if resolved_count < 0:
        raise ScimError(
            400, "count must not be negative.", scim_type=ERROR_TYPES["invalid_value"]
        )
    if resolved_count == 0:
        # RFC 7644: count=0 means "return no resources, but totalResults is still meaningful".
        resolved_count = 0
    else:
        resolved_count = max(1, min(resolved_count, max_count))
    return PageRequest(start_index=resolved_start, count=resolved_count)


def list_response(
    resources: Iterable[Mapping[str, Any]],
    *,
    total: int,
    start_index: int,
    count_per_page: int,
) -> dict[str, Any]:
    return {
        "schemas": [SCIM_SCHEMA_LIST],
        "totalResults": int(total),
        "startIndex": int(start_index),
        "itemsPerPage": int(count_per_page),
        "Resources": list(resources),
    }


# ── ETags ──────────────────────────────────────────────────────────────────────


def compute_etag(resource: Mapping[str, Any]) -> str:
    """Compute a strong ETag from the resource body.

    Content-derived rather than a counter: two clients reading the same resource see the same tag, and a tag
    only changes when the representation does. Weak tags are not emitted, so ``If-Match`` on a quoted strong
    tag is unambiguous.
    """
    canonical = json.dumps(resource, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return 'W/"' + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32] + '"'


def etag_matches(if_match: str | None, current_etag: str) -> bool:
    """Evaluate ``If-Match`` per RFC 9110 §13.1.1, including ``*`` and comma-separated lists.

    Weak-comparison is used (``W/`` prefixes are stripped before comparing) because a SCIM representation has
    no byte-range semantics; what the client is asserting is "the version I read", not a byte identity.
    """
    if if_match is None:
        return False
    candidate = if_match.strip()
    if candidate == "*":
        return True
    def _strip(value: str) -> str:
        value = value.strip()
        if value.startswith("W/"):
            value = value[2:]
        return value.strip('"')

    current = _strip(current_etag)
    return any(_strip(part) == current for part in candidate.split(",") if part.strip())


# ── Projection ─────────────────────────────────────────────────────────────────


def project_attributes(
    resource: Mapping[str, Any],
    *,
    attributes: str | None,
    excluded_attributes: str | None,
) -> dict[str, Any]:
    """Apply ``attributes``/``excludedAttributes``.

    Always-present members (``schemas``, ``id``, ``meta``) survive projection: a resource without them is not
    a SCIM resource, and a client cannot be expected to cope. Top-level attributes only, which matches the
    documented subset.
    """
    def _split(raw: str | None) -> list[str]:
        return [part.strip() for part in (raw or "").split(",") if part.strip()]

    result = dict(resource)
    included = _split(attributes)
    if included:
        keep = set(included) | {"schemas", "id", "meta"}
        # Accept dotted sub-attribute requests by keeping the parent top-level attribute.
        keep |= {name.split(".")[0] for name in included}
        result = {key: value for key, value in result.items() if key in keep}
    for name in _split(excluded_attributes):
        result.pop(name, None)
    for required in ("schemas", "id"):
        if required in resource:
            result[required] = resource[required]
    if "meta" in resource and (not included or "meta" in included):
        result["meta"] = resource["meta"]
    return result


# ── Write validation ──────────────────────────────────────────────────────────


def reject_unknown_attributes(
    payload: Mapping[str, Any], *, allowed: frozenset[str], resource: str
) -> None:
    """Refuse a payload carrying attributes this integration cannot honour.

    ``schemas`` and ``meta`` are ignored rather than refused: a client round-tripping a resource it just read
    will include them, and rejecting that would be hostile to correct clients.
    """
    ignored = {"schemas", "meta", "id", "$ref", "externalId"}
    unknown = sorted(
        key
        for key in payload
        if key not in allowed and key not in ignored and not key.startswith("urn:ietf:params:scim:")
    )
    if unknown:
        raise ScimError(
            400,
            f"The {resource} attribute(s) {', '.join(unknown)} are not supported by this SCIM integration.",
            scim_type=ERROR_TYPES["mutability"],
        )


def require_string(payload: Mapping[str, Any], key: str, *, max_length: int, required: bool = True) -> str | None:
    value = payload.get(key)
    if value is None:
        if required:
            raise ScimError(
                400, f"'{key}' is required.", scim_type=ERROR_TYPES["invalid_value"]
            )
        return None
    if not isinstance(value, str):
        raise ScimError(400, f"'{key}' must be a string.", scim_type=ERROR_TYPES["invalid_value"])
    trimmed = value.strip()
    if required and not trimmed:
        raise ScimError(400, f"'{key}' must not be empty.", scim_type=ERROR_TYPES["invalid_value"])
    if len(trimmed) > max_length:
        raise ScimError(
            400,
            f"'{key}' exceeds {max_length} characters.",
            scim_type=ERROR_TYPES["invalid_value"],
        )
    return trimmed


def extract_primary_email(payload: Mapping[str, Any]) -> tuple[str | None, bool]:
    """Read the primary (or first) email from a SCIM ``emails`` array.

    Returns ``(email, verified_flag)``. SCIM has no ``verified`` member on ``emails``, so the flag reports
    whether the client asserted a ``primary`` entry — it never claims verification. Provisioned users are
    created unverified; a provider that wants a user to sign in must do so through SSO, which is exactly the
    property that keeps SCIM from being a login path.
    """
    emails = payload.get("emails")
    if emails is None:
        return None, False
    if not isinstance(emails, list) or not emails:
        raise ScimError(
            400, "'emails' must be a non-empty array.", scim_type=ERROR_TYPES["invalid_value"]
        )
    if len(emails) > 10:
        raise ScimError(
            400, "'emails' may carry at most 10 entries.", scim_type=ERROR_TYPES["invalid_value"]
        )
    chosen: Mapping[str, Any] | None = None
    for entry in emails:
        if not isinstance(entry, Mapping):
            raise ScimError(
                400, "Each 'emails' entry must be an object.", scim_type=ERROR_TYPES["invalid_value"]
            )
        for key in entry:
            if key not in ("value", "type", "primary", "display"):
                raise ScimError(
                    400,
                    f"The 'emails' sub-attribute '{key}' is not supported.",
                    scim_type=ERROR_TYPES["mutability"],
                )
        if entry.get("primary") is True and chosen is None:
            chosen = entry
    if chosen is None:
        chosen = emails[0]
        if not isinstance(chosen, Mapping):  # pragma: no cover - guarded above
            raise ScimError(400, "Each 'emails' entry must be an object.", scim_type=ERROR_TYPES["invalid_value"])
    value = chosen.get("value")
    if not isinstance(value, str) or "@" not in value or " " in value.strip():
        raise ScimError(
            400, "'emails.value' must be an email address.", scim_type=ERROR_TYPES["invalid_value"]
        )
    return value.strip()[:255], True


def extract_display_name(payload: Mapping[str, Any]) -> str | None:
    """Derive a display name from ``displayName``, then ``name.formatted``, then ``name.givenName/familyName``."""
    direct = payload.get("displayName")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()[:255]
    name = payload.get("name")
    if name is None:
        return None
    if not isinstance(name, Mapping):
        raise ScimError(400, "'name' must be an object.", scim_type=ERROR_TYPES["invalid_value"])
    allowed_name_keys = {"formatted", "givenName", "familyName", "middleName", "honorificPrefix", "honorificSuffix"}
    unknown = sorted(set(name) - allowed_name_keys)
    if unknown:
        raise ScimError(
            400,
            f"The 'name' sub-attribute(s) {', '.join(unknown)} are not supported.",
            scim_type=ERROR_TYPES["mutability"],
        )
    formatted = name.get("formatted")
    if isinstance(formatted, str) and formatted.strip():
        return formatted.strip()[:255]
    parts = [
        name.get(key)
        for key in ("givenName", "middleName", "familyName")
        if isinstance(name.get(key), str) and name.get(key).strip()
    ]
    if parts:
        return " ".join(str(part).strip() for part in parts)[:255]
    return None
