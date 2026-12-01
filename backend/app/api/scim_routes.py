"""Phase 24 — SCIM 2.0 endpoints (``/api/v1/scim/v2/...``).

Authentication is *not* the platform session: SCIM clients present a provisioning bearer token, which is
resolved to a tenant here. That token is the entire authorisation context — a SCIM request has no
``ActorContext`` because it is not a person, and inventing one would mean a provisioning credential could act
as an administrator everywhere. Instead every handler passes ``organisation_id`` into a service that scopes its
SQL by tenant.

Consequences that are deliberate:

* A SCIM token from tenant A can never read, write or probe tenant B. Ids are resolved with the tenant in the
  ``WHERE`` clause and a miss is an identical ``404``.
* A SCIM token cannot reach any non-SCIM endpoint. It is not a session token, so ``resolve_actor`` never sees
  it and presenting it to ``/api/v1/...`` fails as an invalid session.
* A SCIM token cannot change a user's role. Group membership plus an **administrator-configured**
  ``role_mapping`` is the only path, validated and audited in the service.

Errors are RFC 7644 §3.12 bodies with ``Content-Type: application/scim+json``, because a client's retry logic
depends on distinguishing ``409 uniqueness`` from ``400 invalidValue``.
"""

from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Body, Depends, Header, Path, Query, Request, status as http_status
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ScimProvisioningToken, ensure_utc, utcnow
from app.domain.diagnostics import CatDomainError
from app.identity.scim import service as scim
from app.identity.scim.protocol import (
    ERROR_TYPES,
    MAX_PAGE_SIZE,
    SCIM_SCHEMA_GROUP,
    SCIM_SCHEMA_SP_CONFIG,
    SCIM_SCHEMA_USER,
    ScimError,
    compute_etag,
    etag_matches,
    list_response,
    parse_pagination,
    project_attributes,
    unauthorized,
)
from app.identity.secrets import hash_scim_token, is_plausible_scim_token, verify_scim_token
from app.services.security_audit_service import (
    extract_client_request_metadata,
    record_auth_security_event,
)

SCIM_CONTENT_TYPE = "application/scim+json"

#: A SCIM response body. The router returns raw ``JSONResponse`` objects so the SCIM media type is exact —
#: FastAPI would otherwise negotiate ``application/json`` and some clients branch on the content type.
ScimBody = dict[str, Any]


def build_scim_router(
    *,
    get_db: Callable[..., Any],
    get_settings: Callable[[], Settings],
) -> APIRouter:
    router = APIRouter(tags=["SCIM 2.0"])

    # ── Response helpers ───────────────────────────────────────────────────

    def _respond(body: ScimBody, *, status: int = 200, headers: dict[str, str] | None = None) -> JSONResponse:
        merged: dict[str, str] = {"Content-Type": SCIM_CONTENT_TYPE}
        if headers:
            merged.update(headers)
        merged.setdefault("Cache-Control", "no-store")
        return JSONResponse(status_code=status, content=body, headers=merged)

    def _public_base() -> str:
        """The public origin used in ``meta.location``: configuration, never the ``Host`` header."""
        return get_settings().email_link_base()

    # ── Authentication ────────────────────────────────────────────────────

    def scim_context(
        request: Request,
        session: Session = Depends(get_db),
        authorization: str | None = Header(default=None),
    ) -> tuple[ScimProvisioningToken, str]:
        """Resolve the provisioning bearer token to ``(token_row, organisation_id)``.

        Every failure — missing, malformed, unknown, revoked, expired — produces the *same* 401 body. A caller
        that can distinguish them can enumerate valid tokens; a caller that cannot learns only "no".
        """
        settings = get_settings()
        raw = ""
        if authorization:
            scheme, _sep, value = authorization.partition(" ")
            if scheme.strip().lower() == "bearer":
                raw = value.strip()

        def _deny(reason: str) -> ScimError:
            try:
                record_auth_security_event(
                    session,
                    settings,
                    event_type="scim.auth.rejected",
                    outcome="denied",
                    organisation_id=None,
                    client_meta=extract_client_request_metadata(request, settings),
                    metadata={"reason": reason},
                )
                # Committed on its own so the audit survives the 401 that discards the request transaction.
                session.commit()
            except Exception:  # noqa: BLE001 - auditing must never mask the refusal
                session.rollback()
            return unauthorized()

        if not raw or not is_plausible_scim_token(raw):
            raise _deny("malformed_token")

        row = session.scalar(
            select(ScimProvisioningToken).where(
                ScimProvisioningToken.token_hash == hash_scim_token(settings, raw)
            )
        )
        if row is None:
            raise _deny("unknown_token")
        if row.status != "active" or row.revoked_at is not None:
            raise _deny("revoked_token")
        if not verify_scim_token(settings, raw, row.token_hash):  # pragma: no cover - hash lookup already matched
            raise _deny("token_mismatch")
        expires_at = ensure_utc(row.expires_at)
        if expires_at is not None and expires_at < utcnow():
            raise _deny("expired_token")

        row.last_used_at = utcnow()
        session.flush()
        return row, row.organisation_id

    def _check_preconditions(
        if_match: str | None,
        if_none_match: str | None,
        current: ScimBody,
    ) -> tuple[str, None]:
        """Evaluate ``If-Match``/``If-None-Match`` against the current representation.

        A stale ``If-Match`` is a ``412`` rather than a silent last-write-wins, which is the whole point of
        exposing an ETag. ``If-None-Match`` on a match is a ``304`` with no body.
        """
        etag = compute_etag(current)
        if if_match is not None and not etag_matches(if_match, etag):
            raise ScimError(
                412,
                "The resource has changed since it was read; re-read it and retry.",
                scim_type=None,
            )
        if if_none_match is not None and etag_matches(if_none_match, etag):
            raise ScimError(304, "Not modified.", scim_type=None)
        return etag, None

    def _project(resource: ScimBody, attributes: str | None, excluded: str | None) -> ScimBody:
        return project_attributes(
            resource, attributes=attributes, excluded_attributes=excluded
        )

    # ══════════════════════════════════════════════════════════════════════
    # Discovery (RFC 7644 §4)
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/scim/v2/ServiceProviderConfig")
    def scim_service_provider_config(
        _ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
    ) -> JSONResponse:
        base = _public_base()
        return _respond(
            {
                "schemas": [SCIM_SCHEMA_SP_CONFIG],
                "documentationUri": f"{base}/docs/scim" if base else "",
                "patch": {"supported": True},
                # Bulk is advertised as unsupported rather than omitted: a client that probes this field will
                # correctly fall back to per-resource operations.
                "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
                "filter": {"supported": True, "maxResults": MAX_PAGE_SIZE},
                # Explicitly unsupported: this integration never manages credentials.
                "changePassword": {"supported": False},
                "sort": {"supported": True},
                "etag": {"supported": True},
                "authenticationSchemes": [
                    {
                        "type": "oauthbearertoken",
                        "name": "Provisioning bearer token",
                        "description": (
                            "Issue a provisioning token in the organisation's single sign-on settings and "
                            "send it as a Bearer credential."
                        ),
                        "specUri": "https://www.rfc-editor.org/info/rfc6750",
                        "primary": True,
                    }
                ],
            }
        )

    @router.get("/api/v1/scim/v2/ResourceTypes")
    def scim_resource_types(
        _ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
    ) -> JSONResponse:
        types = [
            {
                "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"],
                "id": "User",
                "name": "User",
                "endpoint": "/Users",
                "description": "Platform user account",
                "schema": SCIM_SCHEMA_USER,
                "schemaExtensions": [],
                "meta": {"resourceType": "ResourceType", "location": "/api/v1/scim/v2/ResourceTypes/User"},
            },
            {
                "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"],
                "id": "Group",
                "name": "Group",
                "endpoint": "/Groups",
                "description": (
                    "Membership container. Privilege is conferred only by an administrator-configured role "
                    "mapping, never by a SCIM client."
                ),
                "schema": SCIM_SCHEMA_GROUP,
                "schemaExtensions": [],
                "meta": {"resourceType": "ResourceType", "location": "/api/v1/scim/v2/ResourceTypes/Group"},
            },
        ]
        return _respond(
            {
                "schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
                "totalResults": len(types),
                "startIndex": 1,
                "itemsPerPage": len(types),
                "Resources": types,
            }
        )

    @router.get("/api/v1/scim/v2/Schemas")
    def scim_schemas(
        _ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
    ) -> JSONResponse:
        resources = [
            {
                "id": SCIM_SCHEMA_USER,
                "name": "User",
                "description": "Platform user account (documented attribute subset)",
                "attributes": [
                    _attr("userName", "string", required=True, uniqueness="server", case_exact=False),
                    _attr("externalId", "string", case_exact=True),
                    _attr("displayName", "string", case_exact=False),
                    _attr("title", "string"),
                    _attr("preferredLanguage", "string"),
                    _attr("active", "boolean"),
                    {
                        "name": "name",
                        "type": "complex",
                        "multiValued": False,
                        "required": False,
                        "mutability": "readWrite",
                        "returned": "default",
                        "subAttributes": [
                            _attr("formatted", "string"),
                            _attr("givenName", "string"),
                            _attr("familyName", "string"),
                        ],
                    },
                    {
                        "name": "emails",
                        "type": "complex",
                        "multiValued": True,
                        "required": False,
                        "mutability": "readWrite",
                        "returned": "default",
                        "subAttributes": [
                            _attr("value", "string", required=True),
                            _attr("type", "string"),
                            _attr("primary", "boolean"),
                        ],
                    },
                ],
                "meta": {"resourceType": "Schema", "location": f"/api/v1/scim/v2/Schemas/{SCIM_SCHEMA_USER}"},
            },
            {
                "id": SCIM_SCHEMA_GROUP,
                "name": "Group",
                "description": "Membership container (documented attribute subset)",
                "attributes": [
                    _attr("displayName", "string", required=True, uniqueness="server", case_exact=False),
                    _attr("externalId", "string", case_exact=True),
                    {
                        "name": "members",
                        "type": "complex",
                        "multiValued": True,
                        "required": False,
                        "mutability": "readWrite",
                        "returned": "default",
                        "subAttributes": [
                            _attr("value", "string", required=True),
                            _attr("display", "string", mutability="readOnly"),
                            _attr("type", "string", mutability="readOnly"),
                        ],
                    },
                ],
                "meta": {"resourceType": "Schema", "location": f"/api/v1/scim/v2/Schemas/{SCIM_SCHEMA_GROUP}"},
            },
        ]
        return _respond(
            {
                "schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
                "totalResults": len(resources),
                "startIndex": 1,
                "itemsPerPage": len(resources),
                "Resources": resources,
            }
        )

    # ══════════════════════════════════════════════════════════════════════
    # Users
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/scim/v2/Users")
    def scim_list_users(
        filter: str | None = Query(default=None),  # noqa: A002 - the RFC's parameter name
        startIndex: int | None = Query(default=None, alias="startIndex"),  # noqa: N803
        count: int | None = Query(default=None),
        attributes: str | None = Query(default=None),
        excludedAttributes: str | None = Query(default=None),  # noqa: N803
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        page = parse_pagination(start_index=startIndex, count=count)
        resources, total = scim.list_users(
            session,
            organisation_id=organisation_id,
            raw_filter=filter,
            start_index=page.start_index,
            count=page.count,
            base_url=_public_base(),
        )
        projected = [_project(r, attributes, excludedAttributes) for r in resources]
        body = list_response(
            projected, total=total, start_index=page.start_index, count_per_page=len(projected)
        )
        return _respond(body)

    @router.post("/api/v1/scim/v2/Users", status_code=http_status.HTTP_201_CREATED)
    def scim_create_user(
        payload: ScimBody = Body(...),
        attributes: str | None = Query(default=None),
        excludedAttributes: str | None = Query(default=None),  # noqa: N803
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        token, organisation_id = ctx
        resource = scim.create_user(
            session,
            get_settings(),
            organisation_id=organisation_id,
            actor_id=None,
            payload=payload,
            base_url=_public_base(),
        )
        session.commit()
        etag = compute_etag(resource)
        return _respond(
            _project(resource, attributes, excludedAttributes),
            status=http_status.HTTP_201_CREATED,
            headers={"ETag": etag, "Location": resource["meta"]["location"]},
        )

    @router.get("/api/v1/scim/v2/Users/{user_id}")
    def scim_get_user(
        user_id: str = Path(...),
        attributes: str | None = Query(default=None),
        excludedAttributes: str | None = Query(default=None),  # noqa: N803
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        resource = scim.read_user(
            session, organisation_id=organisation_id, user_id=user_id, base_url=_public_base()
        )
        return _respond(
            _project(resource, attributes, excludedAttributes),
            headers={"ETag": compute_etag(resource)},
        )

    @router.put("/api/v1/scim/v2/Users/{user_id}")
    def scim_replace_user(
        user_id: str = Path(...),
        payload: ScimBody = Body(...),
        if_match: str | None = Header(default=None, alias="If-Match"),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        current = scim.read_user(
            session, organisation_id=organisation_id, user_id=user_id, base_url=_public_base()
        )
        _check_preconditions(if_match, if_none_match, current)
        resource = scim.replace_user(
            session,
            get_settings(),
            organisation_id=organisation_id,
            actor_id=None,
            user_id=user_id,
            payload=payload,
            base_url=_public_base(),
        )
        session.commit()
        return _respond(resource, headers={"ETag": compute_etag(resource)})

    @router.patch("/api/v1/scim/v2/Users/{user_id}")
    def scim_patch_user(
        user_id: str = Path(...),
        payload: ScimBody = Body(...),
        if_match: str | None = Header(default=None, alias="If-Match"),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        current = scim.read_user(
            session, organisation_id=organisation_id, user_id=user_id, base_url=_public_base()
        )
        _check_preconditions(if_match, if_none_match, current)
        operations = payload.get("Operations")
        resource = scim.patch_user(
            session,
            get_settings(),
            organisation_id=organisation_id,
            actor_id=None,
            user_id=user_id,
            operations=operations,
            base_url=_public_base(),
        )
        session.commit()
        return _respond(resource, headers={"ETag": compute_etag(resource)})

    @router.delete("/api/v1/scim/v2/Users/{user_id}", status_code=http_status.HTTP_204_NO_CONTENT)
    def scim_delete_user(
        user_id: str = Path(...),
        if_match: str | None = Header(default=None, alias="If-Match"),
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        current = scim.read_user(
            session, organisation_id=organisation_id, user_id=user_id, base_url=_public_base()
        )
        if if_match is not None:
            _check_preconditions(if_match, None, current)
        scim.delete_user(
            session,
            get_settings(),
            organisation_id=organisation_id,
            actor_id=None,
            user_id=user_id,
        )
        session.commit()
        return JSONResponse(status_code=http_status.HTTP_204_NO_CONTENT, content=None)

    # ══════════════════════════════════════════════════════════════════════
    # Groups
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/scim/v2/Groups")
    def scim_list_groups(
        filter: str | None = Query(default=None),  # noqa: A002
        startIndex: int | None = Query(default=None),  # noqa: N803
        count: int | None = Query(default=None),
        attributes: str | None = Query(default=None),
        excludedAttributes: str | None = Query(default=None),  # noqa: N803
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        page = parse_pagination(start_index=startIndex, count=count)
        resources, total = scim.list_groups(
            session,
            organisation_id=organisation_id,
            raw_filter=filter,
            start_index=page.start_index,
            count=page.count,
            base_url=_public_base(),
        )
        projected = [_project(r, attributes, excludedAttributes) for r in resources]
        return _respond(
            list_response(
                projected, total=total, start_index=page.start_index, count_per_page=len(projected)
            )
        )

    @router.post("/api/v1/scim/v2/Groups", status_code=http_status.HTTP_201_CREATED)
    def scim_create_group(
        payload: ScimBody = Body(...),
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        resource = scim.create_group(
            session,
            organisation_id=organisation_id,
            actor_id=None,
            payload=payload,
            base_url=_public_base(),
        )
        session.commit()
        return _respond(
            resource,
            status=http_status.HTTP_201_CREATED,
            headers={"ETag": compute_etag(resource), "Location": resource["meta"]["location"]},
        )

    @router.get("/api/v1/scim/v2/Groups/{group_id}")
    def scim_get_group(
        group_id: str = Path(...),
        attributes: str | None = Query(default=None),
        excludedAttributes: str | None = Query(default=None),  # noqa: N803
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        resource = scim.read_group(
            session, organisation_id=organisation_id, group_id=group_id, base_url=_public_base()
        )
        return _respond(
            _project(resource, attributes, excludedAttributes),
            headers={"ETag": compute_etag(resource)},
        )

    @router.put("/api/v1/scim/v2/Groups/{group_id}")
    def scim_replace_group(
        group_id: str = Path(...),
        payload: ScimBody = Body(...),
        if_match: str | None = Header(default=None, alias="If-Match"),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        current = scim.read_group(
            session, organisation_id=organisation_id, group_id=group_id, base_url=_public_base()
        )
        _check_preconditions(if_match, if_none_match, current)
        resource = scim.replace_group(
            session,
            organisation_id=organisation_id,
            actor_id=None,
            group_id=group_id,
            payload=payload,
            base_url=_public_base(),
        )
        session.commit()
        return _respond(resource, headers={"ETag": compute_etag(resource)})

    @router.patch("/api/v1/scim/v2/Groups/{group_id}")
    def scim_patch_group(
        group_id: str = Path(...),
        payload: ScimBody = Body(...),
        if_match: str | None = Header(default=None, alias="If-Match"),
        if_none_match: str | None = Header(default=None, alias="If-None-Match"),
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        current = scim.read_group(
            session, organisation_id=organisation_id, group_id=group_id, base_url=_public_base()
        )
        _check_preconditions(if_match, if_none_match, current)
        operations = payload.get("Operations")
        resource = scim.patch_group(
            session,
            organisation_id=organisation_id,
            actor_id=None,
            group_id=group_id,
            operations=operations,
            base_url=_public_base(),
        )
        session.commit()
        return _respond(resource, headers={"ETag": compute_etag(resource)})

    @router.delete("/api/v1/scim/v2/Groups/{group_id}", status_code=http_status.HTTP_204_NO_CONTENT)
    def scim_delete_group(
        group_id: str = Path(...),
        if_match: str | None = Header(default=None, alias="If-Match"),
        ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
        session: Session = Depends(get_db),
    ) -> JSONResponse:
        _token, organisation_id = ctx
        current = scim.read_group(
            session, organisation_id=organisation_id, group_id=group_id, base_url=_public_base()
        )
        if if_match is not None:
            _check_preconditions(if_match, None, current)
        scim.delete_group(
            session, organisation_id=organisation_id, actor_id=None, group_id=group_id
        )
        session.commit()
        return JSONResponse(status_code=http_status.HTTP_204_NO_CONTENT, content=None)

    # ══════════════════════════════════════════════════════════════════════
    # Explicitly unsupported endpoints (§3.7, §3.9, /Me, /.search)
    # ══════════════════════════════════════════════════════════════════════

    @router.post("/api/v1/scim/v2/Bulk")
    def scim_bulk_unsupported(
        _ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
    ) -> JSONResponse:
        raise ScimError(
            501,
            "Bulk operations are not supported by this SCIM implementation; use individual resource requests.",
            scim_type=ERROR_TYPES["invalid_syntax"],
        )

    @router.get("/api/v1/scim/v2/Me")
    def scim_me_unsupported(
        _ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
    ) -> JSONResponse:
        raise ScimError(
            501,
            "/Me is not supported: SCIM requests are tenant-scoped provisioning operations, not user sessions.",
            scim_type=None,
        )

    @router.post("/api/v1/scim/v2/.search")
    def scim_search_unsupported(
        _ctx: tuple[ScimProvisioningToken, str] = Depends(scim_context),
    ) -> JSONResponse:
        raise ScimError(
            501,
            "POST /.search is not supported; use GET with a filter query parameter.",
            scim_type=None,
        )

    return router


def _attr(
    name: str,
    type_: str,
    *,
    required: bool = False,
    uniqueness: str = "none",
    case_exact: bool = True,
    mutability: str = "readWrite",
) -> dict[str, Any]:
    """Build a Schema attribute definition with the mutually-exclusive members a boolean/integer must omit."""
    definition: dict[str, Any] = {
        "name": name,
        "type": type_,
        "multiValued": False,
        "required": required,
        "mutability": mutability,
        "returned": "default",
        "uniqueness": uniqueness,
    }
    if type_ == "string":
        definition["caseExact"] = case_exact
    return definition


__all__ = ["build_scim_router", "SCIM_CONTENT_TYPE"]
