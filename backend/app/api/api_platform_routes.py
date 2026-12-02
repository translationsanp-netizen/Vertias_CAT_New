"""Phase 25 — the public API surface (``/api/v1/api/{...}``).

Authentication is an API credential, never a session. The two are kept structurally separate:

* ``resolve_actor`` (the session path) never treats these routes' ``Authorization`` value as a session token, so an
  API credential cannot be replayed against ``/api/v1/auth/*`` or any human endpoint;
* :func:`resolve_api_credential` never produces an ``ActorContext``, so an API request cannot inherit a person's
  role. It carries a *scope list*, and each handler names the scope it needs.

Tenant isolation is applied the same way it is in the SCIM routes: the organisation id from the resolved
credential is in the ``WHERE`` clause of every query, and a miss is the same ``404`` a nonexistent id produces.

Why the surface is small
------------------------
This phase builds the *platform* an API is made of — credentials, scopes, rate limits, idempotency, webhooks,
OpenAPI — and proves each of them. It deliberately does not invent a large parallel write surface for the domain:
a second document-ingestion implementation next to ``document_service`` would be exactly the duplication this
project forbids. What is here is a set of tenant-scoped reads over existing models, plus one real write whose
single-insert side effect is the honest way to demonstrate the idempotency contract end to end.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api_platform.auth import ApiCredentialContext, resolve_api_credential
from app.api_platform.idempotency import (
    IDEMPOTENCY_HEADER,
    idempotent_write,
    request_fingerprint,
)
from app.api_platform.idempotency import (
    record as record_idempotent_outcome,
)
from app.config import Settings
from app.db.models import (
    DocumentModel,
    Project,
    QualityEvaluation,
    SourceFileVersion,
    TranslationMemory,
    utcnow,
)

#: The scope this file's one write endpoint requires. Kept as a constant so the OpenAPI document and the
#: dependency agree by construction.
TM_WRITE_SCOPE = "tm:write"


class TranslationMemoryCreateRequest(BaseModel):
    """A translation-memory container create — a single insert, so a retry must not duplicate it."""

    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=4000)
    source_locale: str = Field(min_length=2, max_length=32)
    target_locale: str = Field(min_length=2, max_length=32)


def build_api_platform_router(
    *, get_db: Callable[..., Any], get_settings: Callable[[], Settings]
) -> APIRouter:
    router = APIRouter(tags=["Public API"])

    def _scoped(required: tuple[str, ...]):
        """Build the dependency that authenticates the credential and enforces ``required`` scopes.

        A closure rather than one parameterised dependency, so the requirement appears explicitly in every route's
        signature — which is what makes the scope part of the published OpenAPI contract instead of a rule hidden
        in a handler body.
        """

        def dependency(
            session: Session = Depends(get_db),
            authorization: str | None = Header(default=None),
            idempotency_key: str | None = Header(default=None, alias=IDEMPOTENCY_HEADER),
        ) -> dict[str, Any]:
            context = resolve_api_credential(
                session,
                settings=get_settings(),
                authorization=authorization,
                required_scopes=required,
            )
            return {
                "context": context,
                "session": session,
                "idempotency_key": idempotency_key,
            }

        return dependency

    def _response(body: Any, ctx: dict[str, Any], *, status: int = 200) -> JSONResponse:
        """Attach the rate-limit headers so a client can back off without parsing the body."""
        headers: dict[str, str] = {"Cache-Control": "no-store"}
        decision = ctx["context"].rate_limit
        if decision is not None:
            headers.update(decision.headers())
        return JSONResponse(status_code=status, content=body, headers=headers)

    # ══════════════════════════════════════════════════════════════════════
    # Who am I — the cheapest way for a client to validate a credential
    # ══════════════════════════════════════════════════════════════════════

    @router.get(
        "/api/v1/api/whoami",
        summary="Describe the calling credential",
        description=(
            "Returns the credential's label, its organisation and its **effective** scopes (including read scopes "
            "implied by a write scope). No secret is returned. Rate-limited like every other endpoint."
        ),
    )
    def whoami(ctx: dict[str, Any] = Depends(_scoped(()))) -> JSONResponse:
        context: ApiCredentialContext = ctx["context"]
        return _response(
            {
                "credential_id": context.credential_id,
                "organisation_id": context.organisation_id,
                "label": context.label,
                "scopes": sorted(context.scopes),
            },
            ctx,
        )

    # ══════════════════════════════════════════════════════════════════════
    # Reads over existing models — scoped, tenant-isolated, paginated
    # ══════════════════════════════════════════════════════════════════════

    @router.get(
        "/api/v1/api/projects",
        summary="List projects",
        description="Tenant-scoped. Requires `projects:read`.",
    )
    def list_projects(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        ctx: dict[str, Any] = Depends(_scoped(("projects:read",))),
    ) -> JSONResponse:
        session: Session = ctx["session"]
        organisation_id = ctx["context"].organisation_id
        total = session.scalar(
            select(func.count(Project.id)).where(Project.organisation_id == organisation_id)
        )
        rows = list(
            session.scalars(
                select(Project)
                .where(Project.organisation_id == organisation_id)
                .order_by(Project.created_at.desc(), Project.id.asc())
                .limit(limit)
                .offset(offset)
            )
        )
        return _response(
            {
                "items": [
                    {
                        "id": row.id,
                        "name": row.name,
                        "status": row.status,
                        "source_locale": row.source_locale,
                        "target_locale": row.target_locale,
                        "created_at": row.created_at.isoformat() if row.created_at else None,
                    }
                    for row in rows
                ],
                "total": int(total or 0),
                "limit": limit,
                "offset": offset,
            },
            ctx,
        )

    @router.get(
        "/api/v1/api/documents",
        summary="List documents",
        description="Tenant-scoped. Requires `documents:read`.",
    )
    def list_documents(
        project_id: str | None = Query(default=None, max_length=36),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        ctx: dict[str, Any] = Depends(_scoped(("documents:read",))),
    ) -> JSONResponse:
        session: Session = ctx["session"]
        organisation_id = ctx["context"].organisation_id
        stmt = (
            select(DocumentModel, SourceFileVersion)
            .join(SourceFileVersion, DocumentModel.source_file_version_id == SourceFileVersion.id)
            .where(SourceFileVersion.organisation_id == organisation_id)
        )
        if project_id:
            stmt = stmt.where(SourceFileVersion.project_id == project_id)
        rows = list(
            session.execute(
                stmt.order_by(SourceFileVersion.updated_at.desc(), DocumentModel.id.asc())
                .limit(limit)
                .offset(offset)
            )
        )
        return _response(
            {
                "items": [
                    {
                        "id": document.id,
                        "project_id": version.project_id,
                        "filename": version.logical_filename,
                        "format": document.format,
                        "state": version.state,
                        "updated_at": version.updated_at.isoformat() if version.updated_at else None,
                    }
                    for document, version in rows
                ],
                "limit": limit,
                "offset": offset,
            },
            ctx,
        )

    @router.get(
        "/api/v1/api/quality-evaluations",
        summary="List quality evaluations",
        description="Tenant-scoped, read-only. Requires `quality:read`.",
    )
    def list_quality_evaluations(
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        ctx: dict[str, Any] = Depends(_scoped(("quality:read",))),
    ) -> JSONResponse:
        session: Session = ctx["session"]
        organisation_id = ctx["context"].organisation_id
        rows = list(
            session.scalars(
                select(QualityEvaluation)
                .where(QualityEvaluation.organisation_id == organisation_id)
                .order_by(QualityEvaluation.created_at.desc(), QualityEvaluation.id.asc())
                .limit(limit)
                .offset(offset)
            )
        )
        return _response(
            {
                "items": [
                    {
                        "id": row.id,
                        "project_id": row.project_id,
                        "document_id": row.document_id,
                        "state": row.state,
                        "outcome": row.outcome,
                        "created_at": row.created_at.isoformat() if row.created_at else None,
                    }
                    for row in rows
                ],
                "limit": limit,
                "offset": offset,
            },
            ctx,
        )

    # ══════════════════════════════════════════════════════════════════════
    # Idempotent write — the contract, demonstrated on a real side effect
    # ══════════════════════════════════════════════════════════════════════

    @router.post(
        "/api/v1/api/translation-memories",
        status_code=201,
        summary="Create a translation memory",
        description=(
            "Idempotent when `Idempotency-Key` is supplied: a repeat with the same key **and the same body** "
            "returns the original `201` response body and creates nothing (the replay carries "
            "`Idempotent-Replayed: true`). The same key with a *different* body is a `409`. Keys are replayable "
            "for the configured retention period (default 24 hours) and are scoped to the calling credential. "
            "Requires `tm:write`."
        ),
        responses={
            201: {"description": "Created."},
            409: {"description": "The key was already used for a different request."},
        },
    )
    def create_translation_memory(
        payload: TranslationMemoryCreateRequest,
        ctx: dict[str, Any] = Depends(_scoped((TM_WRITE_SCOPE,))),
    ) -> JSONResponse:
        session: Session = ctx["session"]
        settings = get_settings()
        context: ApiCredentialContext = ctx["context"]
        body = payload.model_dump()
        key = ctx["idempotency_key"]

        with idempotent_write(
            session,
            settings=settings,
            organisation_id=context.organisation_id,
            credential_id=context.credential_id,
            raw_key=key,
            payload=body,
        ) as replay:
            if replay is not None:
                # The original outcome, verbatim, with no second side effect and no second insert. The rate-limit
                # consumption still commits: a replay is a request and must be charged as one, otherwise an
                # idempotent endpoint would be a free bypass of the limit.
                session.commit()
                return JSONResponse(
                    status_code=replay.status,
                    content=replay.parsed(),
                    headers={"Idempotent-Replayed": "true", "Cache-Control": "no-store"},
                )

            now = utcnow()
            entry = TranslationMemory(
                organisation_id=context.organisation_id,
                name=body["name"],
                description=body["description"],
                source_locale=body["source_locale"],
                target_locale=body["target_locale"],
                created_at=now,
            )
            session.add(entry)
            session.flush()

            response_body = {
                "id": entry.id,
                "name": entry.name,
                "description": entry.description,
                "source_locale": entry.source_locale,
                "target_locale": entry.target_locale,
                "created_at": now.isoformat(),
            }
            if key:
                # Recorded in the same transaction as the insert: if the insert rolls back, so does the record,
                # so a key is never "used" by a write that did not happen.
                record_idempotent_outcome(
                    session,
                    settings=settings,
                    organisation_id=context.organisation_id,
                    credential_id=context.credential_id,
                    key=key,
                    fingerprint=request_fingerprint(body),
                    status=201,
                    body=response_body,
                )
            # One commit for the insert, its idempotency record and the rate-limit consumption together: a retry
            # can only ever observe the *complete* outcome, never a half-recorded one.
            session.commit()
            return _response(response_body, ctx, status=201)

    return router
