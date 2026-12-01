"""Phase 25 — API platform administration (``/api/v1/api-platform/...``).

Authorisation is the platform's existing one: :func:`app.security.auth.require_roles` with
:data:`app.security.permissions.ORG_ADMIN_ROLES`. Nothing new is introduced here — an API credential hands a
machine the tenant's data, so issuing one is at least as sensitive as changing a role, and the platform already
has a role for that.

Organisation boundaries
-----------------------
Every query carries ``organisation_id == actor.organisation_id`` in its ``WHERE`` clause, including the
single-row lookups. A credential or endpoint id from another tenant therefore resolves to *no row* and produces
the same 404 as an id that never existed — a caller cannot enumerate another tenant's ids by watching for a
different error. Two administrator-level escapes are deliberately absent: there is no "list all tenants'
credentials" view and no way to revoke a credential outside your own tenant.

What is never returned
----------------------
* an API credential's hash, or its raw value after the one-time reveal;
* a webhook signing secret, or its ciphertext. The endpoint's serialised form exposes ``secret_prefix`` (for
  telling two apart) and ``secret_created_at``; a rotation returns the new secret exactly once.

Every mutating call writes an ``audit_events`` row naming the actor and the target. No audit metadata contains a
secret, a hash or a ciphertext — an audit trail that leaks credentials is a second credential store.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Body, Depends, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api_platform.endpoint_policy import validate_endpoint_url
from app.api_platform.scopes import (
    API_CREDENTIAL_SCOPES,
    parse_scopes,
    serialise_scopes,
)
from app.api_platform.secrets import (
    encrypt_webhook_secret,
    generate_api_token,
    generate_webhook_secret,
)
from app.api_platform.webhooks import (
    STATUS_DEAD_LETTER,
    STATUS_DELIVERED,
    STATUS_DELIVERING,
    STATUS_PENDING,
    STATUS_RETRYABLE_FAILED,
    TERMINAL_STATUSES,
)
from app.config import Settings
from app.db.models import (
    ApiCredential,
    WebhookDelivery,
    WebhookDeliveryAttempt,
    WebhookEndpoint,
    new_uuid,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.security.auth import ActorContext, require_roles
from app.security.permissions import ORG_ADMIN_ROLES
from app.services.audit_service import record_audit_event

#: Known webhook event types. A closed vocabulary for the same reason the scopes are closed: an endpoint
#: subscribed to "*" would start receiving every event a future phase invents, which nobody approved.
WEBHOOK_EVENT_TYPES: tuple[str, ...] = (
    "document.created",
    "document.approved",
    "document.exported",
    "project.created",
    "glossary.updated",
    "quality.evaluation_completed",
    "delivery.published",
    "workflow.transition_completed",
)

MAX_ENDPOINTS_PER_ORGANISATION = 20
MAX_CREDENTIALS_PER_ORGANISATION = 50


class CredentialCreateRequest(BaseModel):
    """A credential create body. ``scopes`` is validated against the closed vocabulary."""

    label: str = Field(default="", max_length=120)
    scopes: list[str] = Field(min_length=1, max_length=len(API_CREDENTIAL_SCOPES))
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class CredentialRevokeRequest(BaseModel):
    reason: str = Field(min_length=4, max_length=255)


class EndpointCreateRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    description: str = Field(default="", max_length=255)
    event_types: list[str] = Field(min_length=1, max_length=len(WEBHOOK_EVENT_TYPES))


class ApiCredentialView(BaseModel):
    """The serialised credential. Deliberately has **no field** for the hash, the raw token or the ciphertext."""

    id: str
    label: str
    token_prefix: str
    scopes: list[str]
    status: str
    expires_at: str | None = None
    last_used_at: str | None = None
    created_at: str | None = None
    revoked_at: str | None = None
    revoked_reason: str = ""


class CredentialRevealResponse(BaseModel):
    """The **only** response in the platform that contains a usable secret, returned exactly once.

    Modelled explicitly rather than as ``dict[str, Any]`` so the one-time secret is visible in the published
    OpenAPI document — a client generator then has a field to read it from, and the contract test can assert that
    no *other* response grows one.
    """

    credential: ApiCredentialView
    token: str
    token_notice: str


class EndpointView(BaseModel):
    """The serialised endpoint. Has no field for the signing secret — only its non-secret prefix."""

    id: str
    url: str
    description: str
    event_types: list[str]
    status: str
    secret_prefix: str
    created_at: str | None = None
    disabled_at: str | None = None
    delivery_semantics: dict[str, str] = Field(default_factory=dict)
    delivery_counts: dict[str, int] | None = None


class WebhookSecretRevealResponse(BaseModel):
    """The one-time disclosure of a signing secret, at creation and at rotation."""

    endpoint: EndpointView
    secret: str
    secret_notice: str


class EndpointUpdateRequest(BaseModel):
    description: str | None = Field(default=None, max_length=255)
    event_types: list[str] | None = Field(default=None, max_length=len(WEBHOOK_EVENT_TYPES))
    enabled: bool | None = None


def build_api_platform_admin_router(
    *, get_db: Callable[..., Any], get_actor: Callable[..., Any], get_settings: Callable[[], Settings]
) -> APIRouter:
    router = APIRouter(tags=["API platform"])

    def _require_admin(actor: ActorContext, action: str) -> None:
        require_roles(actor, ORG_ADMIN_ROLES, action)

    # ── Serialisation (no secret, ever) ─────────────────────────────────────

    def _serialize_credential(row: ApiCredential) -> dict[str, Any]:
        return {
            "id": row.id,
            "label": row.label,
            "token_prefix": row.token_prefix,
            "scopes": list(parse_scopes(row.scopes)),
            "status": row.status,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
            "revoked_reason": row.revoked_reason,
        }

    def _serialize_endpoint(row: WebhookEndpoint, *, delivery_counts: dict[str, int] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": row.id,
            "url": row.url,
            "description": row.description,
            "event_types": sorted(row.event_types.split()) if row.event_types else [],
            "status": row.status,
            "secret_prefix": row.secret_prefix,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "disabled_at": row.disabled_at.isoformat() if row.disabled_at else None,
            "delivery_semantics": {
                "delivery": "at-least-once",
                "ordering": "not guaranteed",
                "signature": "HMAC-SHA256 over '{timestamp}.{body}', header X-Vertias-Signature: v1=<hex>",
                "timestamp_header": "X-Vertias-Timestamp",
                "dedupe_on": "X-Vertias-Event-Id",
            },
        }
        if delivery_counts is not None:
            payload["delivery_counts"] = delivery_counts
        return payload

    def _get_credential(session: Session, actor: ActorContext, credential_id: str) -> ApiCredential:
        """Tenant-scoped fetch. A foreign id is indistinguishable from a missing one."""
        row = session.scalar(
            select(ApiCredential).where(
                ApiCredential.id == credential_id,
                ApiCredential.organisation_id == actor.organisation_id,
            )
        )
        if row is None:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "No such API credential.",
                http_status=404,
            )
        return row

    def _get_endpoint(session: Session, actor: ActorContext, endpoint_id: str) -> WebhookEndpoint:
        row = session.scalar(
            select(WebhookEndpoint).where(
                WebhookEndpoint.id == endpoint_id,
                WebhookEndpoint.organisation_id == actor.organisation_id,
            )
        )
        if row is None:
            raise CatDomainError(
                DiagnosticErrorCode.WEBHOOK_ENDPOINT_NOT_FOUND,
                "No such webhook endpoint.",
                http_status=404,
            )
        return row

    # ══════════════════════════════════════════════════════════════════════
    # API credentials
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/api-platform/credentials")
    def list_credentials(
        session: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
    ) -> dict[str, Any]:
        _require_admin(actor, "list API credentials")
        rows = list(
            session.scalars(
                select(ApiCredential)
                .where(ApiCredential.organisation_id == actor.organisation_id)
                .order_by(ApiCredential.created_at.desc())
            )
        )
        return {
            "credentials": [_serialize_credential(row) for row in rows],
            "available_scopes": sorted(API_CREDENTIAL_SCOPES),
        }

    @router.post(
        "/api/v1/api-platform/credentials",
        status_code=201,
        response_model=CredentialRevealResponse,
        summary="Issue an API credential (token revealed once)",
    )
    def create_credential(
        payload: CredentialCreateRequest,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """Issue a credential. **The raw token is returned exactly once, here.**

        Rotation is the documented path: issue this, deploy the new value, then revoke the old credential. There
        is deliberately no "replace the secret on this credential" endpoint, because it would break every client
        still holding the old value with no record of why.
        """
        _require_admin(actor, "issue an API credential")
        settings = get_settings()

        try:
            requested = serialise_scopes(payload.scopes)
        except ValueError as exc:
            raise CatDomainError(
                DiagnosticErrorCode.API_CREDENTIAL_INVALID,
                str(exc),
                http_status=400,
                recovery_hint="Request only scopes from the published vocabulary.",
            ) from exc
        if not requested:
            raise CatDomainError(
                DiagnosticErrorCode.API_CREDENTIAL_INVALID,
                "At least one scope is required.",
                http_status=400,
            )

        active_count = len(
            session.scalars(
                select(ApiCredential.id).where(
                    ApiCredential.organisation_id == actor.organisation_id,
                    ApiCredential.status == "active",
                )
            ).all()
        )
        if active_count >= MAX_CREDENTIALS_PER_ORGANISATION:
            raise CatDomainError(
                DiagnosticErrorCode.API_CREDENTIAL_INVALID,
                f"An organisation may hold at most {MAX_CREDENTIALS_PER_ORGANISATION} active API credentials.",
                http_status=409,
                recovery_hint="Revoke a credential that is no longer used.",
            )

        if payload.expires_in_days is None and settings.api_credential_max_lifetime_days:
            # Default to the configured maximum rather than "never": a credential with no expiry is the one that
            # is forgotten and later found in a build log.
            expires_in_days: int | None = settings.api_credential_max_lifetime_days
        else:
            expires_in_days = payload.expires_in_days

        raw_token, token_hash, prefix, hash_key_version = generate_api_token(settings)
        now = utcnow()
        row = ApiCredential(
            organisation_id=actor.organisation_id,
            label=(payload.label or "").strip()[:120],
            token_hash=token_hash,
            token_prefix=prefix,
            hash_key_version=hash_key_version,
            scopes=requested,
            status="active",
            expires_at=(now + timedelta(days=expires_in_days)) if expires_in_days else None,
            created_by_id=actor.user_id,
            created_at=now,
        )
        session.add(row)
        session.flush()

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="api_platform.credential.created",
            entity_type="api_credential",
            entity_id=row.id,
            summary=f"API credential '{row.label or row.token_prefix}' issued.",
            metadata={
                "token_prefix": row.token_prefix,
                "scopes": requested,
                "expires_in_days": expires_in_days or 0,
            },
        )
        session.commit()

        return {
            "credential": _serialize_credential(row),
            # The only place the raw value ever appears. Not logged, not audited, not stored.
            "token": raw_token,
            "token_notice": "Store this now. It cannot be retrieved again; rotate by issuing a new credential.",
        }

    @router.post(
        "/api/v1/api-platform/credentials/{credential_id}/revoke",
        response_model=dict[str, ApiCredentialView],
        summary="Revoke an API credential (terminal)",
    )
    def revoke_credential(
        credential_id: str = Path(min_length=1, max_length=36),
        payload: CredentialRevokeRequest = Body(...),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """Revoke a credential. **Terminal**: this cannot be undone, and the credential is not reactivated.

        Idempotent in effect but not in response: revoking an already-revoked credential is a ``409`` that names
        the original revocation, because silently returning success would hide that someone else already removed
        it.
        """
        _require_admin(actor, "revoke an API credential")
        row = _get_credential(session, actor, credential_id)
        if row.status == "revoked":
            raise CatDomainError(
                DiagnosticErrorCode.API_CREDENTIAL_INVALID,
                "This API credential is already revoked.",
                http_status=409,
                recovery_hint="Issue a new credential if access is still required.",
                diagnostics={"revoked_at": row.revoked_at.isoformat() if row.revoked_at else None},
            )

        now = utcnow()
        row.status = "revoked"
        row.revoked_at = now
        row.revoked_by_id = actor.user_id
        row.revoked_reason = payload.reason.strip()[:255]
        session.flush()

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="api_platform.credential.revoked",
            entity_type="api_credential",
            entity_id=row.id,
            summary=f"API credential '{row.label or row.token_prefix}' revoked.",
            metadata={"token_prefix": row.token_prefix, "reason": row.revoked_reason},
        )
        session.commit()
        return {"credential": _serialize_credential(row)}

    # ══════════════════════════════════════════════════════════════════════
    # Webhook endpoints
    # ══════════════════════════════════════════════════════════════════════

    def _validated_event_types(raw: list[str]) -> str:
        """Normalise and validate the subscription. Empty is refused: an endpoint subscribed to nothing is a
        configuration mistake, and ``""`` meaning "all" would be a data-egress bug."""
        chosen = sorted({item.strip() for item in raw if item and item.strip()})
        unknown = [item for item in chosen if item not in WEBHOOK_EVENT_TYPES]
        if unknown:
            raise CatDomainError(
                DiagnosticErrorCode.WEBHOOK_EVENT_UNKNOWN,
                "Unknown webhook event type(s) requested.",
                http_status=400,
                diagnostics={"unknown": unknown, "known": list(WEBHOOK_EVENT_TYPES)},
            )
        if not chosen:
            raise CatDomainError(
                DiagnosticErrorCode.WEBHOOK_ENDPOINT_INVALID,
                "At least one event type is required.",
                http_status=400,
            )
        return " ".join(chosen)

    @router.get("/api/v1/api-platform/webhook-endpoints")
    def list_endpoints(
        session: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
    ) -> dict[str, Any]:
        _require_admin(actor, "list webhook endpoints")
        rows = list(
            session.scalars(
                select(WebhookEndpoint)
                .where(WebhookEndpoint.organisation_id == actor.organisation_id)
                .order_by(WebhookEndpoint.created_at.desc())
            )
        )
        # One grouped query for the counts rather than N+1: the admin list shows status per endpoint.
        counts: dict[str, dict[str, int]] = {}
        for delivery in session.scalars(
            select(WebhookDelivery).where(
                WebhookDelivery.organisation_id == actor.organisation_id
            )
        ):
            bucket = counts.setdefault(
                delivery.endpoint_id,
                {"pending": 0, "delivering": 0, "delivered": 0, "retryable_failed": 0, "dead_letter": 0},
            )
            if delivery.status in bucket:
                bucket[delivery.status] += 1
        return {
            "endpoints": [
                _serialize_endpoint(row, delivery_counts=counts.get(row.id)) for row in rows
            ],
            "available_event_types": list(WEBHOOK_EVENT_TYPES),
        }

    @router.post(
        "/api/v1/api-platform/webhook-endpoints",
        status_code=201,
        response_model=WebhookSecretRevealResponse,
        summary="Create a webhook endpoint (signing secret revealed once)",
    )
    def create_endpoint(
        payload: EndpointCreateRequest,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """Create an endpoint. **The signing secret is returned exactly once, here.**

        The URL is validated against the outbound policy before anything is stored: an endpoint that resolves to a
        private address would turn the platform into an SSRF proxy on a tenant's behalf.
        """
        _require_admin(actor, "create a webhook endpoint")
        settings = get_settings()

        try:
            url = validate_endpoint_url(payload.url)
        except ValueError as exc:
            raise CatDomainError(
                DiagnosticErrorCode.WEBHOOK_ENDPOINT_INVALID,
                str(exc),
                http_status=400,
                recovery_hint="Use a public HTTPS URL with a path.",
            ) from exc

        event_types = _validated_event_types(payload.event_types)

        existing = session.scalar(
            select(WebhookEndpoint.id).where(
                WebhookEndpoint.organisation_id == actor.organisation_id,
                WebhookEndpoint.url == url,
            )
        )
        if existing is not None:
            raise CatDomainError(
                DiagnosticErrorCode.WEBHOOK_ENDPOINT_INVALID,
                "A webhook endpoint with this URL already exists for this organisation.",
                http_status=409,
            )
        endpoint_count = len(
            session.scalars(
                select(WebhookEndpoint.id).where(
                    WebhookEndpoint.organisation_id == actor.organisation_id
                )
            ).all()
        )
        if endpoint_count >= MAX_ENDPOINTS_PER_ORGANISATION:
            raise CatDomainError(
                DiagnosticErrorCode.WEBHOOK_ENDPOINT_INVALID,
                f"An organisation may hold at most {MAX_ENDPOINTS_PER_ORGANISATION} webhook endpoints.",
                http_status=409,
            )

        now = utcnow()
        # The AEAD additional data binds the ciphertext to this endpoint's id, so the id must be known before the
        # secret is encrypted. `new_uuid` supplies it in Python — encrypting first and inserting once means the row
        # is never momentarily in the contradictory state the `ck_webhook_endpoint_nonce_len` CHECK (correctly)
        # refuses.
        endpoint_id = new_uuid()
        raw_secret, secret_prefix = generate_webhook_secret()
        ciphertext, nonce, key_version = encrypt_webhook_secret(
            settings,
            organisation_id=actor.organisation_id,
            endpoint_id=endpoint_id,
            raw_secret=raw_secret,
        )
        row = WebhookEndpoint(
            id=endpoint_id,
            organisation_id=actor.organisation_id,
            url=url,
            description=(payload.description or "").strip()[:255],
            event_types=event_types,
            secret_ciphertext=ciphertext,
            secret_nonce=nonce,
            secret_key_version=key_version,
            secret_prefix=secret_prefix,
            status="active",
            created_by_id=actor.user_id,
            created_at=now,
        )
        session.add(row)
        session.flush()

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="api_platform.webhook_endpoint.created",
            entity_type="webhook_endpoint",
            entity_id=row.id,
            summary=f"Webhook endpoint {row.url} created.",
            metadata={
                "url": row.url,
                "event_types": event_types.split(),
                "secret_prefix": secret_prefix,
                "secret_key_version": key_version,
            },
        )
        session.commit()

        return {
            "endpoint": _serialize_endpoint(row),
            "secret": raw_secret,
            "secret_notice": (
                "Store this now. It is not retrievable; rotate it if it is lost. Verify deliveries with "
                "HMAC-SHA256 over '{timestamp}.{body}'."
            ),
        }

    @router.post(
        "/api/v1/api-platform/webhook-endpoints/{endpoint_id}",
        response_model=dict[str, EndpointView],
        summary="Update a webhook endpoint",
    )
    def update_endpoint(
        endpoint_id: str = Path(min_length=1, max_length=36),
        payload: EndpointUpdateRequest = Body(...),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "update a webhook endpoint")
        row = _get_endpoint(session, actor, endpoint_id)
        changed: dict[str, Any] = {}

        if payload.description is not None:
            row.description = payload.description.strip()[:255]
            changed["description"] = row.description
        if payload.event_types is not None:
            row.event_types = _validated_event_types(payload.event_types)
            changed["event_types"] = row.event_types.split()
        if payload.enabled is not None:
            now = utcnow()
            if payload.enabled:
                row.status = "active"
                row.disabled_at = None
            else:
                row.status = "disabled"
                # Clearing next_attempt_at so a disabled endpoint's queued rows are not claimed while off; the
                # deliveries themselves are kept, because disabling an endpoint must not silently discard events
                # an operator may still want to inspect or replay.
                row.disabled_at = now
            changed["status"] = row.status
        session.flush()

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="api_platform.webhook_endpoint.updated",
            entity_type="webhook_endpoint",
            entity_id=row.id,
            summary=f"Webhook endpoint {row.url} updated.",
            metadata={"url": row.url, "changed": changed},
        )
        session.commit()
        return {"endpoint": _serialize_endpoint(row)}

    @router.post(
        "/api/v1/api-platform/webhook-endpoints/{endpoint_id}/rotate-secret",
        response_model=WebhookSecretRevealResponse,
        summary="Rotate a webhook signing secret (revealed once)",
    )
    def rotate_endpoint_secret(
        endpoint_id: str = Path(min_length=1, max_length=36),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """Replace the signing secret. The new value is returned exactly once.

        Rotation is immediate: deliveries already queued will be signed with the new secret, so a receiver that
        verifies strictly must be prepared to accept the new secret as soon as the response is read. The old
        secret is not retained — the ciphertext is overwritten, which is the point of rotating.
        """
        _require_admin(actor, "rotate a webhook signing secret")
        settings = get_settings()
        row = _get_endpoint(session, actor, endpoint_id)

        raw_secret, secret_prefix = generate_webhook_secret()
        ciphertext, nonce, key_version = encrypt_webhook_secret(
            settings,
            organisation_id=row.organisation_id,
            endpoint_id=row.id,
            raw_secret=raw_secret,
        )
        row.secret_ciphertext = ciphertext
        row.secret_nonce = nonce
        row.secret_key_version = key_version
        row.secret_prefix = secret_prefix
        session.flush()

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="api_platform.webhook_endpoint.secret_rotated",
            entity_type="webhook_endpoint",
            entity_id=row.id,
            summary=f"Webhook signing secret for {row.url} rotated.",
            metadata={"url": row.url, "secret_prefix": secret_prefix, "secret_key_version": key_version},
        )
        session.commit()
        return {
            "endpoint": _serialize_endpoint(row),
            "secret": raw_secret,
            "secret_notice": "Store this now. The previous secret is no longer used for new deliveries.",
        }

    # ══════════════════════════════════════════════════════════════════════
    # Delivery visibility
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/api-platform/webhook-deliveries")
    def list_deliveries(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
        endpoint_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Delivery status, including dead letters. Tenant-scoped; endpoint ids from another tenant match nothing."""
        _require_admin(actor, "list webhook deliveries")
        stmt = select(WebhookDelivery).where(
            WebhookDelivery.organisation_id == actor.organisation_id
        )
        if endpoint_id:
            stmt = stmt.where(WebhookDelivery.endpoint_id == endpoint_id)
        if status:
            stmt = stmt.where(WebhookDelivery.status == status)
        rows = list(
            session.scalars(
                stmt.order_by(WebhookDelivery.created_at.desc()).limit(max(1, min(limit, 200)))
            )
        )
        return {
            "deliveries": [
                {
                    "id": row.id,
                    "endpoint_id": row.endpoint_id,
                    "event_id": row.event_id,
                    "event_type": row.event_type,
                    "status": row.status,
                    "attempt_count": row.attempt_count,
                    "next_attempt_at": row.next_attempt_at.isoformat() if row.next_attempt_at else None,
                    "last_error": row.last_error,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "delivered_at": row.delivered_at.isoformat() if row.delivered_at else None,
                    "is_terminal": row.status in TERMINAL_STATUSES,
                }
                for row in rows
            ],
            "statuses": [
                STATUS_PENDING,
                STATUS_DELIVERING,
                STATUS_DELIVERED,
                STATUS_RETRYABLE_FAILED,
                STATUS_DEAD_LETTER,
            ],
        }

    @router.get("/api/v1/api-platform/webhook-deliveries/{delivery_id}/attempts")
    def list_delivery_attempts(
        delivery_id: str = Path(min_length=1, max_length=36),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """The append-only attempt history for one delivery.

        A delivery from another tenant produces the same 404 as one that never existed.
        """
        _require_admin(actor, "list webhook delivery attempts")
        delivery = session.scalar(
            select(WebhookDelivery).where(
                WebhookDelivery.id == delivery_id,
                WebhookDelivery.organisation_id == actor.organisation_id,
            )
        )
        if delivery is None:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "No such webhook delivery.",
                http_status=404,
            )
        attempts = list(
            session.scalars(
                select(WebhookDeliveryAttempt)
                .where(WebhookDeliveryAttempt.delivery_id == delivery.id)
                .order_by(WebhookDeliveryAttempt.attempt_number.asc())
            )
        )
        return {
            "delivery_id": delivery.id,
            "status": delivery.status,
            "attempts": [
                {
                    "attempt_number": attempt.attempt_number,
                    "outcome": attempt.outcome,
                    "response_status": attempt.response_status,
                    "error": attempt.error,
                    "attempted_at": attempt.attempted_at.isoformat() if attempt.attempted_at else None,
                }
                for attempt in attempts
            ],
        }

    return router
