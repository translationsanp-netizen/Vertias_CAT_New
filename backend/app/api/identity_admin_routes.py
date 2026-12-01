"""Phase 24 — SSO and SCIM administration APIs (``/api/v1/identity/...``).

Authorisation lives in the helpers below rather than in each handler, and it is the *same* authorisation the
rest of the admin surface uses: :func:`app.security.auth.require_roles` with ``{"admin"}`` (which admits
``platform_admin`` through the platform's existing rules) and tenant scoping from the resolved ``ActorContext``.
A client-portal account cannot reach these paths at all — ``enforce_client_portal_boundary`` refuses them
before a handler runs, because they are not under ``/api/v1/handover``.

Two things are true of every response here:

* **No secret is ever returned.** A provider's serialised form has no field for the client secret or its
  ciphertext; the only secret-adjacent values are ``has_client_secret`` and the key version, which exist so an
  operator can see that a secret is stored and whether it needs rotation.
* **A SCIM token's raw value is returned exactly once**, by ``POST /scim/tokens``, and never again. Listing
  tokens shows a short prefix so two can be told apart.

Every mutating call writes ``audit_events`` *and* (for authentication-relevant changes)
``auth_security_events``. There is no endpoint in this file that changes who can sign in without leaving a
record of who changed it.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Callable

from fastapi import APIRouter, Body, Depends, Header, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    IdentityProvider,
    ScimGroup,
    ScimGroupMember,
    ScimProvisioningToken,
    User,
    utcnow as _model_utcnow,
)

utcnow = _model_utcnow
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.identity import federation
from app.identity.diagnostics import diagnose_provider, validate_metadata_for_enable
from app.identity.federation import ProviderInput
from app.api.identity_sso_routes import get_transport_factory
from app.identity.scim import service as scim
from app.identity.transport import ProviderTransport
from app.identity.secrets import generate_scim_token
from app.security.auth import ActorContext, require_roles
from app.services.audit_service import record_audit_event
from app.services.security_audit_service import (
    extract_client_request_metadata,
    record_auth_security_event,
)

#: The roles permitted to administer identity federation. `require_roles` admits `platform_admin` for
#: `admin`, so this is the platform's existing notion of "tenant administrator" and nothing new.
IDENTITY_ADMIN_ROLES: frozenset[str] = frozenset({"admin"})


class ProviderUpsertRequest(BaseModel):
    """A provider create/update body. `client_secret` is write-only and never echoed."""

    provider_key: str = Field(min_length=1, max_length=64)
    display_name: str = Field(default="", max_length=160)
    issuer: str = Field(min_length=1, max_length=512)
    client_id: str = Field(min_length=1, max_length=256)
    client_secret: str | None = Field(default=None, max_length=4096)
    scopes: str = Field(default="openid email profile", max_length=512)
    link_policy: str = Field(default="disabled", max_length=24)
    email_claim: str = Field(default="email", max_length=64)
    name_claim: str = Field(default="name", max_length=64)
    subject_claim: str = Field(default="sub", max_length=64)
    mfa_requirement: str = Field(default="inherit", max_length=16)
    allow_local_fallback: bool = False
    require_verified_email: bool = True


class ProviderStatusRequest(BaseModel):
    enabled: bool
    expected_version: int | None = None


class UnlinkRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=255)
    revoke_sessions: bool = True


class ScimTokenCreateRequest(BaseModel):
    label: str = Field(default="", max_length=120)
    expires_in_days: int | None = Field(default=None, ge=1, le=730)


class ScimTokenRevokeRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


class GroupMappingRequest(BaseModel):
    role_mapping: str | None = Field(default=None, max_length=32)


def build_identity_admin_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., ActorContext],
    get_settings: Callable[[], Settings],
) -> APIRouter:
    router = APIRouter(tags=["Identity federation (SSO & SCIM)"])

    def _require_admin(actor: ActorContext, action: str) -> None:
        require_roles(actor, IDENTITY_ADMIN_ROLES, action)

    def _serialize_token(row: ScimProvisioningToken) -> dict[str, Any]:
        """Serialise a provisioning token. The hash is not exposed and neither is the raw value."""
        return {
            "id": row.id,
            "label": row.label,
            "token_prefix": row.token_prefix,
            "status": row.status,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
            "revoked_reason": row.revoked_reason,
        }

    # ══════════════════════════════════════════════════════════════════════
    # Providers
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/identity/providers")
    def list_identity_providers(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "list identity providers")
        rows = federation.list_providers(session, organisation_id=actor.organisation_id)
        settings = get_settings()
        return {
            "providers": [
                federation.serialize_provider(row, settings=settings) for row in rows
            ],
            "sso_available": any(row.status == "active" for row in rows),
        }

    @router.post("/api/v1/identity/providers", status_code=201)
    def create_identity_provider(
        payload: ProviderUpsertRequest,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "create an identity provider")
        settings = get_settings()
        client_meta = extract_client_request_metadata(request, settings)
        existing = federation.list_providers(session, organisation_id=actor.organisation_id)
        if any(row.provider_key == payload.provider_key.strip() for row in existing):
            raise CatDomainError(
                DiagnosticErrorCode.IDENTITY_PROVIDER_CONFLICT,
                "An identity provider with that key already exists in this organisation.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=409,
                recovery_hint="Choose a different provider key, or edit the existing provider.",
            )
        row = federation.create_provider(
            session,
            settings,
            organisation_id=actor.organisation_id,
            actor_id=actor.user_id,
            payload=ProviderInput(**payload.model_dump()),
            client_meta=client_meta,
        )
        session.commit()
        return federation.serialize_provider(row, settings=settings)

    @router.get("/api/v1/identity/providers/{provider_id}")
    def get_identity_provider(
        provider_id: str = Path(...),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "read an identity provider")
        row = federation.get_provider(
            session, organisation_id=actor.organisation_id, provider_id=provider_id
        )
        return federation.serialize_provider(row, settings=get_settings())

    @router.put("/api/v1/identity/providers/{provider_id}")
    def update_identity_provider(
        provider_id: str = Path(...),
        payload: ProviderUpsertRequest = Body(...),
        if_match: str | None = Header(default=None, alias="If-Match"),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "update an identity provider")
        settings = get_settings()
        row = federation.get_provider(
            session, organisation_id=actor.organisation_id, provider_id=provider_id
        )
        # The provider's `version` is the concurrency token. `If-Match` may carry it as an ETag-shaped value,
        # which is how the admin UI sends it; a numeric query is accepted for scripted callers.
        expected = _parse_expected_version(if_match)
        updated = federation.update_provider(
            session,
            settings,
            organisation_id=actor.organisation_id,
            actor_id=actor.user_id,
            provider=row,
            payload=ProviderInput(**payload.model_dump()),
            expected_version=expected,
        )
        session.commit()
        return federation.serialize_provider(updated, settings=settings)

    @router.post("/api/v1/identity/providers/{provider_id}/status")
    def set_identity_provider_status(
        provider_id: str = Path(...),
        payload: ProviderStatusRequest = Body(...),
        request: Request = None,  # type: ignore[assignment]
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
        transport_factory: Callable[[str], ProviderTransport] = Depends(get_transport_factory),
    ) -> dict[str, Any]:
        _require_admin(
            actor,
            "enable an identity provider" if payload.enabled else "disable an identity provider",
        )
        settings = get_settings()
        row = federation.get_provider(
            session, organisation_id=actor.organisation_id, provider_id=provider_id
        )
        client_meta = (
            extract_client_request_metadata(request, settings) if request is not None else None
        )
        metadata = None
        if payload.enabled:
            # Enabling is gated on a *live* discovery check. Nothing else is sufficient: a saved
            # configuration that no longer works is exactly the state that locks a tenant out.
            metadata = validate_metadata_for_enable(
                settings, row, transport=transport_factory(row.issuer)
            )
        updated = federation.set_provider_status(
            session,
            settings,
            organisation_id=actor.organisation_id,
            actor_id=actor.user_id,
            provider=row,
            enable=payload.enabled,
            metadata=metadata,
            expected_version=payload.expected_version,
            client_meta=client_meta,
        )
        session.commit()
        return federation.serialize_provider(updated, settings=settings)

    @router.post("/api/v1/identity/providers/{provider_id}/check")
    def check_identity_provider(
        provider_id: str = Path(...),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
        transport_factory: Callable[[str], ProviderTransport] = Depends(get_transport_factory),
    ) -> dict[str, Any]:
        """Run the connection check and return an actionable diagnosis. Never mutates the provider."""
        _require_admin(actor, "check an identity provider connection")
        settings = get_settings()
        row = federation.get_provider(
            session, organisation_id=actor.organisation_id, provider_id=provider_id
        )
        diagnosis = diagnose_provider(
            settings, row, transport=transport_factory(row.issuer)
        )
        # A check is an administrative action worth recording even though it changes nothing: a sequence of
        # failed checks before an incident is diagnostic evidence.
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="identity.provider.checked",
            entity_type="identity_provider",
            entity_id=row.id,
            summary=f"Connection check for identity provider '{row.provider_key}' {'passed' if diagnosis.ready else 'failed'}.",
            metadata={
                "ready": diagnosis.ready,
                "blocking_problem": diagnosis.blocking_problem,
                "provider_key": row.provider_key,
            },
        )
        session.commit()
        return diagnosis.to_payload()

    # ══════════════════════════════════════════════════════════════════════
    # Identity links
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/identity/links")
    def list_identity_links(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "list identity links")
        links = federation.list_links_for_org(session, organisation_id=actor.organisation_id)
        user_ids = {link.user_id for link in links}
        provider_ids = {link.provider_id for link in links}
        users = (
            {
                user.id: user
                for user in session.scalars(select(User).where(User.id.in_(user_ids)))
            }
            if user_ids
            else {}
        )
        providers = (
            {
                row.id: row
                for row in session.scalars(
                    select(IdentityProvider).where(IdentityProvider.id.in_(provider_ids))
                )
            }
            if provider_ids
            else {}
        )
        return {
            "links": [
                federation.serialize_link(
                    link, user=users.get(link.user_id), provider=providers.get(link.provider_id)
                )
                for link in links
            ]
        }

    @router.post("/api/v1/identity/links/{link_id}/unlink")
    def unlink_identity(
        link_id: str = Path(...),
        payload: UnlinkRequest = Body(...),
        request: Request = None,  # type: ignore[assignment]
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "unlink a federated identity")
        settings = get_settings()
        client_meta = (
            extract_client_request_metadata(request, settings) if request is not None else None
        )
        link = federation.unlink_identity(
            session,
            settings,
            organisation_id=actor.organisation_id,
            actor_id=actor.user_id,
            link_id=link_id,
            reason=payload.reason,
            revoke_sessions=payload.revoke_sessions,
            client_meta=client_meta,
        )
        user = session.get(User, link.user_id)
        provider = session.get(IdentityProvider, link.provider_id)
        session.commit()
        return federation.serialize_link(link, user=user, provider=provider)

    # ══════════════════════════════════════════════════════════════════════
    # SCIM tokens
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/identity/scim/tokens")
    def list_scim_tokens(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "list SCIM provisioning tokens")
        rows = list(
            session.scalars(
                select(ScimProvisioningToken)
                .where(ScimProvisioningToken.organisation_id == actor.organisation_id)
                .order_by(ScimProvisioningToken.created_at.desc())
            )
        )
        return {"tokens": [_serialize_token(row) for row in rows]}

    @router.post("/api/v1/identity/scim/tokens", status_code=201)
    def create_scim_token(
        payload: ScimTokenCreateRequest,
        request: Request,
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """Issue a provisioning token. **The raw value is returned exactly once, here.**

        There is no read-back endpoint and no way to recover it: a lost token is rotated, which is the behaviour
        a credential should have.
        """
        _require_admin(actor, "issue a SCIM provisioning token")
        settings = get_settings()
        raw_token, token_hash, prefix = generate_scim_token(settings)
        now = utcnow()
        row = ScimProvisioningToken(
            organisation_id=actor.organisation_id,
            label=(payload.label or "").strip()[:120],
            token_hash=token_hash,
            token_prefix=prefix,
            status="active",
            expires_at=(now + timedelta(days=payload.expires_in_days))
            if payload.expires_in_days
            else None,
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
            action="identity.scim_token.created",
            entity_type="scim_token",
            entity_id=row.id,
            summary=f"SCIM provisioning token '{row.label or row.token_prefix}' issued.",
            metadata={"token_prefix": row.token_prefix, "expires_in_days": payload.expires_in_days or 0},
        )
        record_auth_security_event(
            session,
            settings,
            event_type="identity.scim_token.created",
            outcome="success",
            organisation_id=actor.organisation_id,
            actor_id=actor.user_id,
            client_meta=extract_client_request_metadata(request, settings),
            metadata={"token_prefix": row.token_prefix},
        )
        session.commit()
        serialized = _serialize_token(row)
        # `token` is present exactly once, in this response, and never in any other.
        serialized["token"] = raw_token
        serialized["warning"] = (
            "This value is shown once. Store it in your identity provider now; it cannot be retrieved again."
        )
        return serialized

    @router.post("/api/v1/identity/scim/tokens/{token_id}/revoke")
    def revoke_scim_token(
        token_id: str = Path(...),
        payload: ScimTokenRevokeRequest = Body(...),
        request: Request = None,  # type: ignore[assignment]
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        _require_admin(actor, "revoke a SCIM provisioning token")
        settings = get_settings()
        row = session.scalar(
            select(ScimProvisioningToken).where(
                ScimProvisioningToken.id == token_id,
                ScimProvisioningToken.organisation_id == actor.organisation_id,
            )
        )
        if row is None:
            raise CatDomainError(
                DiagnosticErrorCode.SCIM_TOKEN_INVALID,
                "No such provisioning token in this organisation.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=404,
                recovery_hint="Refresh the token list.",
            )
        if row.status == "revoked":
            raise CatDomainError(
                DiagnosticErrorCode.SCIM_TOKEN_INVALID,
                "This provisioning token is already revoked.",
                stage=ProcessingStage.UPLOAD_STREAM,
                http_status=409,
                recovery_hint="Refresh the token list.",
            )
        row.status = "revoked"
        row.revoked_at = utcnow()
        row.revoked_by_id = actor.user_id
        row.revoked_reason = payload.reason.strip()[:255]
        session.flush()
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=None,
            actor_id=actor.user_id,
            action="identity.scim_token.revoked",
            entity_type="scim_token",
            entity_id=row.id,
            summary=f"SCIM provisioning token '{row.label or row.token_prefix}' revoked.",
            metadata={"token_prefix": row.token_prefix, "reason": row.revoked_reason},
        )
        record_auth_security_event(
            session,
            settings,
            event_type="identity.scim_token.revoked",
            outcome="revoked",
            organisation_id=actor.organisation_id,
            actor_id=actor.user_id,
            client_meta=extract_client_request_metadata(request, settings)
            if request is not None
            else None,
            metadata={"token_prefix": row.token_prefix},
        )
        session.commit()
        return _serialize_token(row)

    # ══════════════════════════════════════════════════════════════════════
    # SCIM groups and their role mapping
    # ══════════════════════════════════════════════════════════════════════

    @router.get("/api/v1/identity/scim/groups")
    def list_scim_groups(
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """List provisioned groups **and their role mapping**, which SCIM itself never exposes."""
        _require_admin(actor, "list SCIM groups")
        groups = list(
            session.scalars(
                select(ScimGroup)
                .where(ScimGroup.organisation_id == actor.organisation_id)
                .order_by(ScimGroup.display_name.asc())
            )
        )
        counts = {
            group.id: int(
                session.scalar(
                    select(func.count())
                    .select_from(ScimGroupMember)
                    .where(
                        ScimGroupMember.organisation_id == actor.organisation_id,
                        ScimGroupMember.group_id == group.id,
                    )
                )
                or 0
            )
            for group in groups
        }
        return {
            "groups": [
                {
                    "id": group.id,
                    "display_name": group.display_name,
                    "external_id": group.external_id,
                    "role_mapping": group.role_mapping,
                    "member_count": counts.get(group.id, 0),
                    "updated_at": group.updated_at.isoformat() if group.updated_at else None,
                }
                for group in groups
            ],
            "assignable_roles": sorted(scim.ASSIGNABLE_GROUP_ROLES),
            "reserved_roles_note": (
                "Directory groups can never grant platform_admin (a platform-level role) or client "
                "(the client portal boundary)."
            ),
        }

    @router.post("/api/v1/identity/scim/groups/{group_id}/role-mapping")
    def set_scim_group_role_mapping(
        group_id: str = Path(...),
        payload: GroupMappingRequest = Body(...),
        session: Session = Depends(get_db),
        actor: ActorContext = Depends(get_actor),
    ) -> dict[str, Any]:
        """Set or clear a group's role mapping. This is the **only** place privilege moves with a group."""
        _require_admin(actor, "configure a SCIM group role mapping")
        result = scim.set_group_role_mapping(
            session,
            organisation_id=actor.organisation_id,
            actor_id=actor.user_id,
            group_id=group_id,
            role_mapping=payload.role_mapping,
        )
        session.commit()
        return result

    return router


def _parse_expected_version(if_match: str | None) -> int | None:
    """Read a provider version from an ``If-Match`` header (``"3"``, ``W/"3"`` or bare ``3``)."""
    if not if_match:
        return None
    candidate = if_match.strip()
    if candidate.startswith("W/"):
        candidate = candidate[2:]
    candidate = candidate.strip().strip('"').strip()
    try:
        return int(candidate)
    except ValueError:
        # A malformed concurrency token is not silently ignored: ignoring it would turn a conditional update
        # into an unconditional one, which is the exact failure the header exists to prevent.
        raise CatDomainError(
            DiagnosticErrorCode.IDENTITY_PROVIDER_CONFLICT,
            "The If-Match header must carry the provider version, for example '\"3\"'.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=400,
            recovery_hint="Send the provider's current 'version' value in the If-Match header.",
        ) from None


__all__ = ["build_identity_admin_router", "IDENTITY_ADMIN_ROLES"]
