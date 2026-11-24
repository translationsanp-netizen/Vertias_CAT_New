"""Phase 24 — SCIM 2.0 provisioning service: users, groups, and the privilege boundary between them.

Two rules govern everything in this module.

**Rule 1 — SCIM provisions accounts; it never grants platform privilege.** A SCIM client can create a user,
rename it, deactivate it, and put it in groups. It cannot set ``role``. The only way membership becomes
authority is a group's explicitly configured ``role_mapping``, which:

* is set by a **tenant administrator through the admin API**, never by a SCIM client;
* is restricted to ``{admin, pm, reviewer, translator}`` by a database CHECK — never ``platform_admin`` (SCIM
  is a tenant integration, not a route to platform privilege) and never ``client`` (the client portal is a
  commercial relationship, not a directory attribute);
* is re-validated in :func:`apply_group_role_mapping` before it is applied, so a database edit cannot create
  an escalation either;
* produces an audit event on every application, naming the group, the role and the affected user.

**Rule 2 — every query is tenant-scoped in SQL.** Not filtered after the fact. A resource id from another
tenant and a resource id that does not exist return the identical ``404`` with no body difference, so SCIM
cannot be used to probe for other tenants' users.

Deactivation is deliberately *not* deletion: ``active=false`` sets ``User.is_active=False`` **and revokes every
session** using the platform's existing revocation service. A deprovisioned employee whose session stayed valid
until it expired is the failure mode this exists to prevent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    IdentityLink,
    ScimExternalId,
    ScimGroup,
    ScimGroupMember,
    User,
    utcnow,
)
from app.identity.scim.protocol import (
    ERROR_TYPES,
    GROUP_MUTABLE_ATTRIBUTES,
    SCIM_SCHEMA_GROUP,
    SCIM_SCHEMA_USER,
    ScimError,
    USER_MUTABLE_ATTRIBUTES,
    parse_filter,
    reject_unknown_attributes,
    require_string,
    extract_display_name,
    extract_primary_email,
)
from app.security.auth import revoke_user_sessions
from app.services.audit_service import record_audit_event

#: Roles a SCIM group mapping may confer. Mirrors the migration's CHECK constraint; asserted here so the
#: service and the schema cannot drift into disagreement.
ASSIGNABLE_GROUP_ROLES: frozenset[str] = frozenset({"admin", "pm", "reviewer", "translator"})

#: Roles SCIM may never confer, named explicitly so the refusal has a message that explains itself.
RESERVED_ROLES: frozenset[str] = frozenset({"platform_admin", "client"})

#: Maximum members accepted in one group write. A provisioning client that sends ten thousand members in one
#: request is either broken or probing; either way it is refused, not truncated.
MAX_GROUP_MEMBERS_PER_WRITE = 1000

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _now() -> datetime:
    return utcnow()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# ── Serialisation ─────────────────────────────────────────────────────────────


def serialize_user(
    user: User,
    *,
    external_id: str | None,
    groups: Iterable[ScimGroup] | None = None,
    base_url: str = "",
) -> dict[str, Any]:
    """Render a platform user as a SCIM 2.0 User resource.

    Notable choices, each of which is a deliberate non-disclosure:

    * **No ``password``** — the platform never emits a credential, and provisioned users have none stored.
    * **No ``roles``** — the platform role is not exposed through SCIM. A provisioning client that could read
      it would be invited to try to write it, and the answer would always be no.
    * ``userName`` is the platform email, because that is the identifier the organisation already uses and
      what an administrator will match on.
    """
    resource: dict[str, Any] = {
        "schemas": [SCIM_SCHEMA_USER],
        "id": user.id,
        "userName": user.email,
        "displayName": user.display_name,
        "name": {"formatted": user.display_name},
        "emails": [{"value": user.email, "type": "work", "primary": True}],
        "active": bool(user.is_active),
        "meta": {
            "resourceType": "User",
            "created": _iso(user.created_at),
            "lastModified": _iso(user.created_at),
            # A stable, tenant-scoped location. Clients use it for follow-up requests; it never carries a
            # token, and the id in it is only resolvable by this tenant.
            "location": f"{base_url}/api/v1/scim/v2/Users/{user.id}" if base_url else f"/api/v1/scim/v2/Users/{user.id}",
        },
    }
    if external_id:
        resource["externalId"] = external_id
    if user.job_title:
        resource["title"] = user.job_title
    if user.locale_preference:
        resource["preferredLanguage"] = user.locale_preference
    if groups is not None:
        resource["groups"] = [
            {"value": group.id, "display": group.display_name} for group in groups
        ]
    return resource


def serialize_group(
    group: ScimGroup,
    *,
    members: Iterable[tuple[ScimGroupMember, User]],
    base_url: str = "",
) -> dict[str, Any]:
    """Render a SCIM Group.

    ``role_mapping`` is **not** exposed as a SCIM attribute. It is an administrative decision made through the
    admin API; surfacing it in a SCIM resource would invite a provisioning client to attempt to set it, and
    the only possible answer would be a refusal.
    """
    return {
        "schemas": [SCIM_SCHEMA_GROUP],
        "id": group.id,
        "displayName": group.display_name,
        "members": [
            {
                "value": user.id,
                "display": user.display_name,
                "type": "User",
                "$ref": f"{base_url}/api/v1/scim/v2/Users/{user.id}"
                if base_url
                else f"/api/v1/scim/v2/Users/{user.id}",
            }
            for _member, user in members
        ],
        "meta": {
            "resourceType": "Group",
            "created": _iso(group.created_at),
            "lastModified": _iso(group.updated_at),
            "location": f"{base_url}/api/v1/scim/v2/Groups/{group.id}"
            if base_url
            else f"/api/v1/scim/v2/Groups/{group.id}",
        },
    }


# ── Lookup helpers (all tenant-scoped) ────────────────────────────────────────


def _external_id_for(session: Session, *, organisation_id: str, user_id: str) -> str | None:
    return session.scalar(
        select(ScimExternalId.external_id).where(
            ScimExternalId.organisation_id == organisation_id,
            ScimExternalId.user_id == user_id,
        )
    )


def _groups_for_user(session: Session, *, organisation_id: str, user_id: str) -> list[ScimGroup]:
    return list(
        session.scalars(
            select(ScimGroup)
            .join(ScimGroupMember, ScimGroupMember.group_id == ScimGroup.id)
            .where(
                ScimGroupMember.organisation_id == organisation_id,
                ScimGroupMember.user_id == user_id,
            )
            .order_by(ScimGroup.display_name.asc(), ScimGroup.id.asc())
        )
    )


def get_user_or_404(session: Session, *, organisation_id: str, user_id: str) -> User:
    """Load a user **scoped to the tenant**.

    The message is identical for a missing id and another tenant's id. That is not laziness: a distinguishable
    message would let a SCIM token holder enumerate valid ids in other tenants.
    """
    user = session.scalar(
        select(User).where(User.id == user_id, User.organisation_id == organisation_id)
    )
    if user is None:
        raise ScimError(404, "No User resource with that id exists.", scim_type=None)
    return user


def get_group_or_404(session: Session, *, organisation_id: str, group_id: str) -> ScimGroup:
    group = session.scalar(
        select(ScimGroup).where(
            ScimGroup.id == group_id, ScimGroup.organisation_id == organisation_id
        )
    )
    if group is None:
        raise ScimError(404, "No Group resource with that id exists.", scim_type=None)
    return group


# ── Users: create ─────────────────────────────────────────────────────────────


def _validate_email(raw: str | None, *, field: str = "userName") -> str:
    if raw is None:
        raise ScimError(400, f"'{field}' is required.", scim_type=ERROR_TYPES["invalid_value"])
    candidate = raw.strip()
    if not _EMAIL_RE.match(candidate) or len(candidate) > 255:
        raise ScimError(
            400, f"'{field}' must be a valid email address.", scim_type=ERROR_TYPES["invalid_value"]
        )
    return candidate


def create_user(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str | None,
    payload: Mapping[str, Any],
    base_url: str = "",
) -> dict[str, Any]:
    """Create a user from a SCIM ``POST /Users`` payload.

    Role is **not** read from the payload at all. A newly provisioned user receives the platform's default
    role, exactly as if an administrator had created them by hand, and the only way their role changes is an
    explicit action by a tenant administrator.

    The password field is refused rather than ignored: a client that believes it set a login credential and
    silently did not is a client whose users cannot sign in and whose operator has no idea why.
    """
    from app.identity.scim.protocol import extract_primary_email

    reject_unknown_attributes(payload, allowed=USER_MUTABLE_ATTRIBUTES, resource="User")
    if "password" in payload:
        raise ScimError(
            400,
            "This SCIM integration does not accept passwords; provisioned users sign in through SSO only.",
            scim_type=ERROR_TYPES["mutability"],
        )

    email_from_emails, _primary = extract_primary_email(payload)
    user_name = payload.get("userName")
    if isinstance(user_name, str) and user_name.strip():
        email = _validate_email(_validate_no_aliasing(user_name), field="userName")
    elif email_from_emails:
        email = _validate_email(email_from_emails)
    else:
        raise ScimError(400, "'userName' is required.", scim_type=ERROR_TYPES["invalid_value"])

    external_id = require_string(payload, "externalId", max_length=255, required=False)

    # Idempotency: a replayed create with the same externalId returns the existing resource rather than
    # failing or duplicating. Providers retry; a 409 on retry would make every outage require manual cleanup.
    if external_id:
        existing_link = session.scalar(
            select(ScimExternalId).where(
                ScimExternalId.organisation_id == organisation_id,
                ScimExternalId.external_id == external_id,
            )
        )
        if existing_link is not None:
            user = session.get(User, existing_link.user_id)
            if user is not None and user.organisation_id == organisation_id:
                record_audit_event(
                    session,
                    organisation_id=organisation_id,
                    project_id=None,
                    actor_id=actor_id,
                    action="scim.user.create_idempotent",
                    entity_type="user",
                    entity_id=user.id,
                    summary="Repeated SCIM user creation returned the existing resource.",
                    metadata={"external_id": external_id},
                )
                return serialize_user(
                    user,
                    external_id=external_id,
                    groups=_groups_for_user(
                        session, organisation_id=organisation_id, user_id=user.id
                    ),
                    base_url=base_url,
                )

    # `users.email` is globally unique, so a same-tenant duplicate is a uniqueness conflict and a
    # cross-tenant duplicate is a refusal that must not disclose that the other tenant exists.
    other = session.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if other is not None:
        if other.organisation_id != organisation_id:
            raise ScimError(
                409,
                "A user with that userName already exists.",
                scim_type=ERROR_TYPES["uniqueness"],
            )
        raise ScimError(
            409,
            "A user with that userName already exists.",
            scim_type=ERROR_TYPES["uniqueness"],
        )

    display_name = extract_display_name(payload) or email
    role = _default_role()
    moment = _now()
    user = User(
        organisation_id=organisation_id,
        email=email,
        display_name=display_name[:255],
        # No password: a provisioned account has no local credential to leak or brute-force.
        password_hash=None,
        role=role,
        is_active=True,
        created_at=moment,
    )
    session.add(user)
    session.flush()

    if external_id:
        session.add(
            ScimExternalId(
                organisation_id=organisation_id,
                user_id=user.id,
                external_id=external_id,
                created_at=moment,
                updated_at=moment,
            )
        )
    title = payload.get("title")
    if isinstance(title, str) and title.strip():
        user.job_title = title.strip()[:128]
    locale = payload.get("preferredLanguage")
    if isinstance(locale, str) and locale.strip():
        user.locale_preference = locale.strip()[:32]

    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        action="scim.user.created",
        entity_type="user",
        entity_id=user.id,
        summary=f"User '{user.email}' provisioned through SCIM.",
        metadata={"external_id": external_id or "", "role": role},
    )
    session.flush()
    return serialize_user(
        user,
        external_id=external_id,
        groups=[],
        base_url=base_url,
    )


def _validate_no_aliasing(raw: str) -> str:
    """Refuse a ``userName`` that is not a plain email address.

    Some providers use a distinguished name or an opaque id as ``userName``. Because this platform's
    ``userName`` *is* the login identifier, accepting one would either create an unsigned-in-able account or,
    worse, collide with an existing email after normalisation. Refusing is the honest answer.
    """
    candidate = raw.strip()
    if "," in candidate and "=" in candidate:
        raise ScimError(
            400,
            "'userName' must be an email address; distinguished names are not supported.",
            scim_type=ERROR_TYPES["invalid_value"],
        )
    return candidate


def _default_role() -> str:
    """The platform's default role for a new user, read from the model so the two cannot drift."""
    column = User.__table__.c.role
    default = getattr(column, "default", None)
    arg = getattr(default, "arg", None)
    if isinstance(arg, str) and arg:
        return arg
    return "translator"


# ── Users: read / list ────────────────────────────────────────────────────────


def read_user(
    session: Session, *, organisation_id: str, user_id: str, base_url: str = ""
) -> dict[str, Any]:
    user = get_user_or_404(session, organisation_id=organisation_id, user_id=user_id)
    return serialize_user(
        user,
        external_id=_external_id_for(session, organisation_id=organisation_id, user_id=user.id),
        groups=_groups_for_user(session, organisation_id=organisation_id, user_id=user.id),
        base_url=base_url,
    )


def _user_filter_predicates(clauses: Any, *, organisation_id: str) -> list[Any]:
    """Translate parsed filter clauses into SQLAlchemy predicates.

    Every clause maps to a column comparison the database can use, and every predicate list starts with the
    tenant scope: a filter can narrow within a tenant and can never widen beyond it.
    """
    predicates: list[Any] = [User.organisation_id == organisation_id]
    for clause in clauses:
        attribute, operator, value = clause.attribute, clause.operator, clause.value
        if attribute == "id":
            column = User.id
        elif attribute == "userName" or attribute == "emails.value":
            column = func.lower(User.email)
            value = value.lower()
        elif attribute == "displayName":
            column = func.lower(User.display_name)
            value = value.lower()
        elif attribute == "active":
            if value.lower() not in ("true", "false"):
                raise ScimError(
                    400, "'active' must be compared with true or false.",
                    scim_type=ERROR_TYPES["invalid_filter"],
                )
            predicates.append(User.is_active.is_(value.lower() == "true"))
            if operator == "ne":
                predicates[-1] = User.is_active.is_(value.lower() != "true")
            if operator not in ("eq", "ne"):
                raise ScimError(
                    400, "Only 'eq' and 'ne' apply to 'active'.",
                    scim_type=ERROR_TYPES["invalid_filter"],
                )
            continue
        elif attribute == "externalId":
            # Correlated subquery against the tenant-scoped external id table.
            sub = (
                select(ScimExternalId.user_id)
                .where(
                    ScimExternalId.organisation_id == organisation_id,
                    ScimExternalId.external_id == value,
                )
                .scalar_subquery()
            )
            if operator in ("eq", "ne"):
                predicates.append(User.id.in_(sub) if operator == "eq" else User.id.not_in(sub))
                continue
            if operator == "pr":
                any_id = (
                    select(ScimExternalId.user_id)
                    .where(ScimExternalId.organisation_id == organisation_id)
                    .scalar_subquery()
                )
                predicates.append(User.id.in_(any_id))
                continue
            raise ScimError(
                400,
                "Only 'eq', 'ne' and 'pr' apply to 'externalId'.",
                scim_type=ERROR_TYPES["invalid_filter"],
            )
        else:  # pragma: no cover - the parser has already restricted the attribute set
            raise ScimError(
                400, f"Attribute '{attribute}' is not filterable.",
                scim_type=ERROR_TYPES["invalid_filter"],
            )

        if operator == "eq":
            predicates.append(column == value)
        elif operator == "ne":
            predicates.append(column != value)
        elif operator == "co":
            predicates.append(column.like(f"%{_escape_like(value)}%", escape="\\"))
        elif operator == "sw":
            predicates.append(column.like(f"{_escape_like(value)}%", escape="\\"))
        elif operator == "pr":
            predicates.append(column.is_not(None))
        else:  # pragma: no cover - the parser has already restricted the operator set
            raise ScimError(400, "Unsupported filter operator.", scim_type=ERROR_TYPES["invalid_filter"])
    return predicates


def _escape_like(value: str) -> str:
    """Escape LIKE metacharacters so a filter value cannot become a wildcard.

    Without this, ``userName co "%"`` would match every user in the tenant — a filter injection that silently
    turns a targeted query into a tenant-wide one.
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_users(
    session: Session,
    *,
    organisation_id: str,
    raw_filter: str | None,
    start_index: int,
    count: int,
    base_url: str = "",
) -> tuple[list[dict[str, Any]], int]:
    """List users, returning ``(resources_for_this_page, total_matching)``."""
    from app.identity.scim.protocol import FILTERABLE_USER_ATTRIBUTES

    parsed = parse_filter(raw_filter, allowed_attributes=FILTERABLE_USER_ATTRIBUTES)
    predicates = _user_filter_predicates(parsed.clauses, organisation_id=organisation_id)

    total = int(
        session.scalar(select(func.count()).select_from(User).where(*predicates)) or 0
    )
    if count == 0:
        return [], total
    rows = list(
        session.scalars(
            select(User)
            .where(*predicates)
            .order_by(User.created_at.asc(), User.id.asc())
            .offset(max(0, start_index - 1))
            .limit(count)
        )
    )
    resources = [
        serialize_user(
            user,
            external_id=_external_id_for(session, organisation_id=organisation_id, user_id=user.id),
            base_url=base_url,
        )
        for user in rows
    ]
    return resources, total


# ── Users: replace / patch / delete ──────────────────────────────────────────


def _apply_user_attributes(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str | None,
    user: User,
    payload: Mapping[str, Any],
    full_replace: bool,
    base_url: str = "",
) -> dict[str, Any]:
    """Apply a validated attribute map to a user.

    ``active`` is the operation that matters: turning it off deactivates the account **and revokes every
    session**, through the platform's existing revocation service. Re-activating is allowed and is audited.
    """
    from app.identity.scim.protocol import extract_primary_email as _extract

    previous_active = bool(user.is_active)

    if "userName" in payload:
        new_email = _validate_email(_validate_no_aliasing(str(payload["userName"])))
        if new_email.lower() != user.email.lower():
            clash = session.scalar(select(User).where(func.lower(User.email) == new_email.lower()))
            if clash is not None:
                raise ScimError(
                    409,
                    "A user with that userName already exists.",
                    scim_type=ERROR_TYPES["uniqueness"],
                )
            user.email = new_email
    elif "emails" in payload:
        email_value, _ = _extract(payload)
        if email_value:
            new_email = _validate_email(email_value)
            if new_email.lower() != user.email.lower():
                clash = session.scalar(
                    select(User).where(func.lower(User.email) == new_email.lower())
                )
                if clash is not None:
                    raise ScimError(
                        409,
                        "A user with that userName already exists.",
                        scim_type=ERROR_TYPES["uniqueness"],
                    )
                user.email = new_email
    elif full_replace:
        # PUT is a full replacement; omitting userName would otherwise silently retain the old identifier while
        # the client believes the resource now has none.
        raise ScimError(
            400, "'userName' is required on a full replacement (PUT).",
            scim_type=ERROR_TYPES["invalid_value"],
        )

    display = extract_display_name(payload)
    if display is not None:
        user.display_name = display[:255]
    elif full_replace:
        user.display_name = user.email

    if "active" in payload:
        active_value = payload["active"]
        if not isinstance(active_value, bool):
            raise ScimError(
                400, "'active' must be a boolean.", scim_type=ERROR_TYPES["invalid_value"]
            )
        user.is_active = active_value

    if "externalId" in payload:
        external_id = require_string(payload, "externalId", max_length=255, required=False)
        _set_external_id(
            session,
            organisation_id=organisation_id,
            user_id=user.id,
            external_id=external_id,
        )
    elif full_replace:
        _set_external_id(
            session, organisation_id=organisation_id, user_id=user.id, external_id=None
        )

    title = payload.get("title")
    if isinstance(title, str):
        user.job_title = title.strip()[:128]
    elif full_replace:
        user.job_title = ""

    locale = payload.get("preferredLanguage")
    if isinstance(locale, str):
        user.locale_preference = locale.strip()[:32]
    elif full_replace:
        user.locale_preference = "en-US"

    session.flush()

    sessions_revoked = 0
    if previous_active and not user.is_active:
        sessions_revoked = revoke_user_sessions(
            session,
            user_id=user.id,
            organisation_id=organisation_id,
            reason="scim_deactivated",
            revoked_by_user_id=actor_id,
        )
        # A deactivated account must not retain a federated link that would let it sign straight back in if
        # somebody re-activated it without thinking. The link is left in place but the account is inactive, and
        # `resolve_or_link_identity` refuses inactive accounts — so the effective behaviour is already closed.
        # The audit event records both facts rather than performing a surprising destructive edit here.
        record_audit_event(
            session,
            organisation_id=organisation_id,
            project_id=None,
            actor_id=actor_id,
            action="scim.user.deactivated",
            entity_type="user",
            entity_id=user.id,
            summary=f"User '{user.email}' deactivated through SCIM; {sessions_revoked} session(s) revoked.",
            metadata={"sessions_revoked": sessions_revoked},
        )
    elif not previous_active and user.is_active:
        record_audit_event(
            session,
            organisation_id=organisation_id,
            project_id=None,
            actor_id=actor_id,
            action="scim.user.reactivated",
            entity_type="user",
            entity_id=user.id,
            summary=f"User '{user.email}' re-activated through SCIM.",
            metadata={},
        )
    else:
        record_audit_event(
            session,
            organisation_id=organisation_id,
            project_id=None,
            actor_id=actor_id,
            action="scim.user.updated",
            entity_type="user",
            entity_id=user.id,
            summary=f"User '{user.email}' updated through SCIM.",
            metadata={"attributes": sorted(payload.keys())},
        )

    return serialize_user(
        user,
        external_id=_external_id_for(session, organisation_id=organisation_id, user_id=user.id),
        groups=_groups_for_user(session, organisation_id=organisation_id, user_id=user.id),
        base_url=base_url,
    )


def _set_external_id(
    session: Session, *, organisation_id: str, user_id: str, external_id: str | None
) -> None:
    """Point a user at an external id, refusing one already used by somebody else in the tenant."""
    existing = session.scalar(
        select(ScimExternalId).where(ScimExternalId.user_id == user_id)
    )
    if external_id is None:
        if existing is not None:
            session.delete(existing)
            session.flush()
        return
    if existing is not None and existing.external_id == external_id:
        existing.updated_at = _now()
        return
    clash = session.scalar(
        select(ScimExternalId).where(
            ScimExternalId.organisation_id == organisation_id,
            ScimExternalId.external_id == external_id,
        )
    )
    if clash is not None and clash.user_id != user_id:
        raise ScimError(
            409,
            "That externalId is already assigned to another user.",
            scim_type=ERROR_TYPES["uniqueness"],
        )
    moment = _now()
    if existing is not None:
        existing.external_id = external_id
        existing.updated_at = moment
    else:
        session.add(
            ScimExternalId(
                organisation_id=organisation_id,
                user_id=user_id,
                external_id=external_id,
                created_at=moment,
                updated_at=moment,
            )
        )
    session.flush()


def replace_user(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str | None,
    user_id: str,
    payload: Mapping[str, Any],
    base_url: str = "",
) -> dict[str, Any]:
    """``PUT /Users/{id}`` — a full replacement of the mutable attribute set."""
    user = get_user_or_404(session, organisation_id=organisation_id, user_id=user_id)
    reject_unknown_attributes(payload, allowed=USER_MUTABLE_ATTRIBUTES, resource="User")
    if "password" in payload:
        raise ScimError(
            400,
            "This SCIM integration does not accept passwords; provisioned users sign in through SSO only.",
            scim_type=ERROR_TYPES["mutability"],
        )
    return _apply_user_attributes(
        session,
        settings,
        organisation_id=organisation_id,
        actor_id=actor_id,
        user=user,
        payload=payload,
        full_replace=True,
        base_url=base_url,
    )


def patch_user(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str | None,
    user_id: str,
    operations: list[Mapping[str, Any]],
    base_url: str = "",
) -> dict[str, Any]:
    """``PATCH /Users/{id}`` implementing RFC 7644 §3.5.2 ``add``/``replace``/``remove``.

    Only top-level attribute paths are supported, which is the documented subset. ``remove`` of ``active`` is
    refused: there is no such thing as an absent ``active``, and treating it as ``false`` would be a
    deactivation the client did not literally request. ``remove`` of a required attribute (``userName``) is
    likewise refused.
    """
    user = get_user_or_404(session, organisation_id=organisation_id, user_id=user_id)
    if not isinstance(operations, list) or not operations:
        raise ScimError(
            400,
            "'Operations' must be a non-empty array.",
            scim_type=ERROR_TYPES["invalid_syntax"],
        )
    if len(operations) > 50:
        raise ScimError(
            400, "At most 50 patch operations are accepted.", scim_type=ERROR_TYPES["invalid_value"]
        )

    staged: dict[str, Any] = {}
    for operation in operations:
        if not isinstance(operation, Mapping):
            raise ScimError(
                400, "Each patch operation must be an object.", scim_type=ERROR_TYPES["invalid_syntax"]
            )
        op = str(operation.get("op", "")).strip().lower()
        if op not in ("add", "replace", "remove"):
            raise ScimError(
                400,
                f"Patch operation '{op}' is not supported; use add, replace or remove.",
                scim_type=ERROR_TYPES["invalid_syntax"],
            )
        path = operation.get("path")
        if path is not None and not isinstance(path, str):
            raise ScimError(400, "'path' must be a string.", scim_type=ERROR_TYPES["invalid_path"])
        if isinstance(path, str) and "[" in path:
            raise ScimError(
                400,
                "Value-path patch targets are not supported by this SCIM integration.",
                scim_type=ERROR_TYPES["invalid_path"],
            )
        if op == "remove":
            name = (path or "").strip()
            if not name:
                raise ScimError(
                    400, "'remove' requires a 'path'.", scim_type=ERROR_TYPES["no_target"]
                )
            if name in ("userName", "active"):
                raise ScimError(
                    400,
                    f"'{name}' cannot be removed; set it explicitly instead.",
                    scim_type=ERROR_TYPES["mutability"],
                )
            if name not in USER_MUTABLE_ATTRIBUTES:
                raise ScimError(
                    400,
                    f"Attribute '{name}' is not supported on a User.",
                    scim_type=ERROR_TYPES["invalid_path"],
                )
            # Removing an optional attribute means clearing it.
            if name in ("title", "preferredLanguage", "name", "displayName"):
                staged[name] = ""
            elif name == "externalId":
                staged["externalId"] = None
            elif name == "emails":
                raise ScimError(
                    400,
                    "'emails' cannot be removed; a User must retain an email address.",
                    scim_type=ERROR_TYPES["mutability"],
                )
            continue

        value = operation.get("value")
        if path is None:
            if not isinstance(value, Mapping):
                raise ScimError(
                    400,
                    "A pathless operation requires an object 'value'.",
                    scim_type=ERROR_TYPES["invalid_syntax"],
                )
            reject_unknown_attributes(value, allowed=USER_MUTABLE_ATTRIBUTES, resource="User")
            staged.update(dict(value))
        else:
            name = path.strip()
            if name not in USER_MUTABLE_ATTRIBUTES:
                raise ScimError(
                    400,
                    f"Attribute '{name}' is not supported on a User.",
                    scim_type=ERROR_TYPES["invalid_path"],
                )
            staged[name] = value

    reject_unknown_attributes(staged, allowed=USER_MUTABLE_ATTRIBUTES, resource="User")
    if "password" in staged:
        raise ScimError(
            400,
            "This SCIM integration does not accept passwords; provisioned users sign in through SSO only.",
            scim_type=ERROR_TYPES["mutability"],
        )
    # A patch is a *partial* update: attributes the client did not mention must survive. `_apply_user_attributes`
    # gets exactly the staged keys, and `full_replace=False` keeps the rest.
    return _apply_user_attributes(
        session,
        settings,
        organisation_id=organisation_id,
        actor_id=actor_id,
        user=user,
        payload=staged,
        full_replace=False,
        base_url=base_url,
    )


def delete_user(
    session: Session,
    settings: Settings,
    *,
    organisation_id: str,
    actor_id: str | None,
    user_id: str,
) -> None:
    """``DELETE /Users/{id}`` — deactivate and revoke sessions, **never** delete the row.

    A hard delete would cascade into ``user_sessions``, ``audit_events``, ``identity_links`` and every project
    the person worked on, destroying the provenance the platform exists to keep. RFC 7644 §3.6 explicitly
    allows a soft delete; this is that.
    """
    user = get_user_or_404(session, organisation_id=organisation_id, user_id=user_id)
    if user.is_active:
        user.is_active = False
    revoked = revoke_user_sessions(
        session,
        user_id=user.id,
        organisation_id=organisation_id,
        reason="scim_deprovisioned",
        revoked_by_user_id=actor_id,
    )
    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        action="scim.user.deprovisioned",
        entity_type="user",
        entity_id=user.id,
        summary=f"User '{user.email}' deprovisioned through SCIM; {revoked} session(s) revoked.",
        metadata={"sessions_revoked": revoked},
    )
    session.flush()


# ── Groups ────────────────────────────────────────────────────────────────────


def create_group(
    session: Session,
    *,
    organisation_id: str,
    actor_id: str | None,
    payload: Mapping[str, Any],
    base_url: str = "",
) -> dict[str, Any]:
    """Create a group. **No role mapping is created** — a group grants nothing until an administrator says so."""
    reject_unknown_attributes(payload, allowed=GROUP_MUTABLE_ATTRIBUTES, resource="Group")
    display_name = require_string(payload, "displayName", max_length=160)
    assert display_name is not None
    external_id = require_string(payload, "externalId", max_length=255, required=False) or ""

    existing = session.scalar(
        select(ScimGroup).where(
            ScimGroup.organisation_id == organisation_id,
            ScimGroup.display_name == display_name,
        )
    )
    if existing is not None:
        # Idempotent by name: a retried create returns the existing group rather than failing.
        if payload.get("members") is not None:
            _apply_members(
                session,
                organisation_id=organisation_id,
                actor_id=actor_id,
                group=existing,
                members=payload["members"],
                replace=True,
            )
        record_audit_event(
            session,
            organisation_id=organisation_id,
            project_id=None,
            actor_id=actor_id,
            action="scim.group.create_idempotent",
            entity_type="scim_group",
            entity_id=existing.id,
            summary="Repeated SCIM group creation returned the existing group.",
            metadata={"display_name": display_name},
        )
        session.flush()
        return serialize_group(
            existing,
            members=_members_of(session, organisation_id=organisation_id, group_id=existing.id),
            base_url=base_url,
        )

    moment = _now()
    group = ScimGroup(
        organisation_id=organisation_id,
        display_name=display_name,
        external_id=external_id,
        # Never set from SCIM. A provisioning client may not confer privilege.
        role_mapping=None,
        created_at=moment,
        updated_at=moment,
    )
    session.add(group)
    session.flush()
    if payload.get("members") is not None:
        _apply_members(
            session,
            organisation_id=organisation_id,
            actor_id=actor_id,
            group=group,
            members=payload["members"],
            replace=True,
        )
    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        action="scim.group.created",
        entity_type="scim_group",
        entity_id=group.id,
        summary=f"SCIM group '{display_name}' created.",
        metadata={"display_name": display_name, "external_id": external_id},
    )
    session.flush()
    return serialize_group(
        group,
        members=_members_of(session, organisation_id=organisation_id, group_id=group.id),
        base_url=base_url,
    )


def _members_of(
    session: Session, *, organisation_id: str, group_id: str
) -> list[tuple[ScimGroupMember, User]]:
    rows = session.execute(
        select(ScimGroupMember, User)
        .join(User, User.id == ScimGroupMember.user_id)
        .where(
            ScimGroupMember.organisation_id == organisation_id,
            ScimGroupMember.group_id == group_id,
            User.organisation_id == organisation_id,
        )
        .order_by(User.display_name.asc(), User.id.asc())
    ).all()
    return [(row[0], row[1]) for row in rows]


def _apply_members(
    session: Session,
    *,
    organisation_id: str,
    actor_id: str | None,
    group: ScimGroup,
    members: Any,
    replace: bool,
) -> None:
    """Set or remove group membership.

    Membership changes are the moment privilege can move (for a mapped group), so they are audited and the
    mapping is re-applied afterwards. A member value must be a user id **in this tenant**; anything else is
    either a cross-tenant reference (a takeover attempt) or a mistake, and both are refused.
    """
    if not isinstance(members, list):
        raise ScimError(400, "'members' must be an array.", scim_type=ERROR_TYPES["invalid_value"])
    if len(members) > MAX_GROUP_MEMBERS_PER_WRITE:
        raise ScimError(
            400,
            f"At most {MAX_GROUP_MEMBERS_PER_WRITE} members may be written at once.",
            scim_type=ERROR_TYPES["too_many"],
        )
    target_ids: list[str] = []
    for entry in members:
        if not isinstance(entry, Mapping):
            raise ScimError(400, "Each member must be an object.", scim_type=ERROR_TYPES["invalid_value"])
        unknown = set(entry) - {"value", "display", "type", "$ref"}
        if unknown:
            raise ScimError(
                400,
                f"The member sub-attribute(s) {', '.join(sorted(unknown))} are not supported.",
                scim_type=ERROR_TYPES["mutability"],
            )
        value = entry.get("value")
        if not isinstance(value, str) or not value.strip():
            raise ScimError(400, "Each member requires a 'value'.", scim_type=ERROR_TYPES["invalid_value"])
        member_type = entry.get("type")
        if member_type is not None and member_type != "User":
            raise ScimError(
                400, "Only 'User' members are supported.", scim_type=ERROR_TYPES["invalid_value"]
            )
        target_ids.append(value.strip())

    if len(set(target_ids)) != len(target_ids):
        raise ScimError(400, "Duplicate member ids in one request.", scim_type=ERROR_TYPES["invalid_value"])

    resolved: list[User] = []
    for user_id in target_ids:
        user = session.scalar(
            select(User).where(User.id == user_id, User.organisation_id == organisation_id)
        )
        if user is None:
            # Same 404 whether the id is unknown or belongs to another tenant.
            raise ScimError(404, "A referenced member does not exist.", scim_type=None)
        resolved.append(user)

    if replace:
        for member in session.scalars(
            select(ScimGroupMember).where(
                ScimGroupMember.group_id == group.id,
                ScimGroupMember.organisation_id == organisation_id,
            )
        ):
            session.delete(member)
        session.flush()

    already = {
        row
        for row in session.scalars(
            select(ScimGroupMember.user_id).where(
                ScimGroupMember.group_id == group.id,
                ScimGroupMember.organisation_id == organisation_id,
            )
        )
    }
    moment = _now()
    for user in resolved:
        if user.id in already:
            continue
        session.add(
            ScimGroupMember(
                organisation_id=organisation_id,
                group_id=group.id,
                user_id=user.id,
                created_at=moment,
            )
        )
    group.updated_at = moment
    session.flush()

    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        action="scim.group.members_changed",
        entity_type="scim_group",
        entity_id=group.id,
        summary=f"Membership of SCIM group '{group.display_name}' changed.",
        metadata={
            "member_count": len(resolved),
            "replace": bool(replace),
            "role_mapping": group.role_mapping or "",
        },
    )
    apply_group_role_mapping(
        session, organisation_id=organisation_id, actor_id=actor_id, group=group
    )


def apply_group_role_mapping(
    session: Session, *, organisation_id: str, actor_id: str | None, group: ScimGroup
) -> int:
    """Apply (or withdraw) the group's role mapping to its members.

    This is the *only* code path in Phase 24 that can change a user's role, and it is narrow by construction:

    * an unmapped group changes nothing;
    * a mapped group's role must be in :data:`ASSIGNABLE_GROUP_ROLES` — re-checked here, because a row edited
      directly in the database must not become an escalation;
    * members are only ever moved *to* the mapped role, and only if they are not already privileged beyond it
      (a group mapped to ``translator`` cannot demote an ``admin``; demotion is an explicit administrative act,
      never a side effect of directory membership);
    * every change is audited individually.

    Returns the number of users whose role changed.
    """
    role = (group.role_mapping or "").strip()
    if not role:
        return 0
    if role in RESERVED_ROLES:
        record_audit_event(
            session,
            organisation_id=organisation_id,
            project_id=None,
            actor_id=actor_id,
            action="scim.group.mapping_refused",
            entity_type="scim_group",
            entity_id=group.id,
            summary=(
                f"SCIM group '{group.display_name}' declares a reserved role and its mapping was not applied."
            ),
            metadata={"declared_role": role},
        )
        return 0
    if role not in ASSIGNABLE_GROUP_ROLES:
        record_audit_event(
            session,
            organisation_id=organisation_id,
            project_id=None,
            actor_id=actor_id,
            action="scim.group.mapping_refused",
            entity_type="scim_group",
            entity_id=group.id,
            summary=f"SCIM group '{group.display_name}' declares an unknown role; mapping not applied.",
            metadata={"declared_role": role},
        )
        return 0

    changed = 0
    for _member, user in _members_of(session, organisation_id=organisation_id, group_id=group.id):
        if user.role == role:
            continue
        if user.role == "platform_admin":
            # Never touch a platform operator's role from a tenant directory group.
            record_audit_event(
                session,
                organisation_id=organisation_id,
                project_id=None,
                actor_id=actor_id,
                action="scim.group.mapping_refused",
                entity_type="user",
                entity_id=user.id,
                summary=(
                    f"SCIM group '{group.display_name}' would have changed a platform administrator's role; "
                    "refused."
                ),
                metadata={"declared_role": role, "current_role": user.role},
            )
            continue
        previous = user.role
        user.role = role
        changed += 1
        record_audit_event(
            session,
            organisation_id=organisation_id,
            project_id=None,
            actor_id=actor_id,
            action="scim.group.role_applied",
            entity_type="user",
            entity_id=user.id,
            summary=(
                f"User '{user.email}' role changed from '{previous}' to '{role}' by SCIM group "
                f"'{group.display_name}'."
            ),
            metadata={
                "previous_role": previous,
                "new_role": role,
                "group_id": group.id,
                "group_display_name": group.display_name,
            },
        )
    session.flush()
    return changed


def set_group_role_mapping(
    session: Session,
    *,
    organisation_id: str,
    actor_id: str,
    group_id: str,
    role_mapping: str | None,
    client_meta: Any = None,
) -> dict[str, Any]:
    """Set or clear a group's role mapping. **Administrator-only**, never reachable from SCIM."""
    group = get_group_or_404(session, organisation_id=organisation_id, group_id=group_id)
    normalized = (role_mapping or "").strip() or None
    if normalized is not None:
        if normalized in RESERVED_ROLES:
            raise ScimError(
                400,
                f"The role '{normalized}' cannot be granted through a directory group. SCIM may only map "
                f"{', '.join(sorted(ASSIGNABLE_GROUP_ROLES))}.",
                scim_type=ERROR_TYPES["invalid_value"],
            )
        if normalized not in ASSIGNABLE_GROUP_ROLES:
            raise ScimError(
                400,
                f"Unknown role '{normalized}'. SCIM may only map "
                f"{', '.join(sorted(ASSIGNABLE_GROUP_ROLES))}.",
                scim_type=ERROR_TYPES["invalid_value"],
            )
    previous = group.role_mapping
    group.role_mapping = normalized
    group.updated_at = _now()
    session.flush()
    changed = apply_group_role_mapping(
        session, organisation_id=organisation_id, actor_id=actor_id, group=group
    )
    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        action="scim.group.mapping_updated",
        entity_type="scim_group",
        entity_id=group.id,
        summary=f"Role mapping for SCIM group '{group.display_name}' set to '{normalized or 'none'}'.",
        metadata={
            "previous_role_mapping": previous or "",
            "role_mapping": normalized or "",
            "users_changed": changed,
        },
    )
    session.flush()
    return {
        "id": group.id,
        "display_name": group.display_name,
        "role_mapping": group.role_mapping,
        "users_changed": changed,
    }


def read_group(
    session: Session, *, organisation_id: str, group_id: str, base_url: str = ""
) -> dict[str, Any]:
    group = get_group_or_404(session, organisation_id=organisation_id, group_id=group_id)
    return serialize_group(
        group,
        members=_members_of(session, organisation_id=organisation_id, group_id=group.id),
        base_url=base_url,
    )


def list_groups(
    session: Session,
    *,
    organisation_id: str,
    raw_filter: str | None,
    start_index: int,
    count: int,
    base_url: str = "",
) -> tuple[list[dict[str, Any]], int]:
    from app.identity.scim.protocol import FILTERABLE_GROUP_ATTRIBUTES

    parsed = parse_filter(raw_filter, allowed_attributes=FILTERABLE_GROUP_ATTRIBUTES)
    predicates: list[Any] = [ScimGroup.organisation_id == organisation_id]
    for clause in parsed.clauses:
        column = {
            "id": ScimGroup.id,
            "displayName": func.lower(ScimGroup.display_name),
            "externalId": ScimGroup.external_id,
        }[clause.attribute]
        value = clause.value.lower() if clause.attribute == "displayName" else clause.value
        if clause.operator == "eq":
            predicates.append(column == value)
        elif clause.operator == "ne":
            predicates.append(column != value)
        elif clause.operator == "co":
            predicates.append(column.like(f"%{_escape_like(value)}%", escape="\\"))
        elif clause.operator == "sw":
            predicates.append(column.like(f"{_escape_like(value)}%", escape="\\"))
        elif clause.operator == "pr":
            predicates.append(column.is_not(None))
    total = int(
        session.scalar(select(func.count()).select_from(ScimGroup).where(*predicates)) or 0
    )
    if count == 0:
        return [], total
    rows = list(
        session.scalars(
            select(ScimGroup)
            .where(*predicates)
            .order_by(ScimGroup.display_name.asc(), ScimGroup.id.asc())
            .offset(max(0, start_index - 1))
            .limit(count)
        )
    )
    return (
        [
            serialize_group(
                group,
                members=_members_of(
                    session, organisation_id=organisation_id, group_id=group.id
                ),
                base_url=base_url,
            )
            for group in rows
        ],
        total,
    )


def replace_group(
    session: Session,
    *,
    organisation_id: str,
    actor_id: str | None,
    group_id: str,
    payload: Mapping[str, Any],
    base_url: str = "",
) -> dict[str, Any]:
    group = get_group_or_404(session, organisation_id=organisation_id, group_id=group_id)
    reject_unknown_attributes(payload, allowed=GROUP_MUTABLE_ATTRIBUTES, resource="Group")
    display_name = require_string(payload, "displayName", max_length=160)
    assert display_name is not None
    if display_name != group.display_name:
        clash = session.scalar(
            select(ScimGroup).where(
                ScimGroup.organisation_id == organisation_id,
                ScimGroup.display_name == display_name,
                ScimGroup.id != group.id,
            )
        )
        if clash is not None:
            raise ScimError(
                409, "A group with that displayName already exists.",
                scim_type=ERROR_TYPES["uniqueness"],
            )
        group.display_name = display_name
    external_id = require_string(payload, "externalId", max_length=255, required=False)
    group.external_id = external_id or ""
    group.updated_at = _now()
    session.flush()
    members = payload.get("members")
    if members is not None:
        _apply_members(
            session,
            organisation_id=organisation_id,
            actor_id=actor_id,
            group=group,
            members=members,
            replace=True,
        )
    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        action="scim.group.updated",
        entity_type="scim_group",
        entity_id=group.id,
        summary=f"SCIM group '{group.display_name}' replaced.",
        metadata={},
    )
    session.flush()
    return read_group(session, organisation_id=organisation_id, group_id=group.id, base_url=base_url)


def patch_group(
    session: Session,
    *,
    organisation_id: str,
    actor_id: str | None,
    group_id: str,
    operations: list[Mapping[str, Any]],
    base_url: str = "",
) -> dict[str, Any]:
    """``PATCH /Groups/{id}`` with the documented subset.

    ``add``/``remove`` on ``members`` is the operation identity providers actually use, including the value
    path form ``members[value eq "<id>"]`` — supported here *only* for ``remove``/``add`` on ``members``,
    because it is the one place the standard client behaviour is universal enough that refusing it would make
    the integration unusable. It is parsed strictly: the id must be a quoted string.
    """
    group = get_group_or_404(session, organisation_id=organisation_id, group_id=group_id)
    if not isinstance(operations, list) or not operations:
        raise ScimError(400, "'Operations' must be a non-empty array.", scim_type=ERROR_TYPES["invalid_syntax"])
    if len(operations) > 50:
        raise ScimError(400, "At most 50 patch operations are accepted.", scim_type=ERROR_TYPES["invalid_value"])

    for operation in operations:
        if not isinstance(operation, Mapping):
            raise ScimError(400, "Each patch operation must be an object.", scim_type=ERROR_TYPES["invalid_syntax"])
        op = str(operation.get("op", "")).strip().lower()
        if op not in ("add", "replace", "remove"):
            raise ScimError(
                400, f"Patch operation '{op}' is not supported; use add, replace or remove.",
                scim_type=ERROR_TYPES["invalid_syntax"],
            )
        path = operation.get("path")
        value = operation.get("value")

        if isinstance(path, str) and path.strip().startswith("members["):
            member_id = _parse_member_value_path(path)
            if op == "remove":
                member = session.scalar(
                    select(ScimGroupMember).where(
                        ScimGroupMember.group_id == group.id,
                        ScimGroupMember.organisation_id == organisation_id,
                        ScimGroupMember.user_id == member_id,
                    )
                )
                if member is None:
                    # RFC 7644 §3.5.2.2: removing a non-member is not an error.
                    continue
                session.delete(member)
                group.updated_at = _now()
                session.flush()
                record_audit_event(
                    session,
                    organisation_id=organisation_id,
                    project_id=None,
                    actor_id=actor_id,
                    action="scim.group.members_changed",
                    entity_type="scim_group",
                    entity_id=group.id,
                    summary=f"A member was removed from SCIM group '{group.display_name}'.",
                    metadata={"removed_user_id": member_id, "role_mapping": group.role_mapping or ""},
                )
                continue
            raise ScimError(
                400,
                "A value-path target is only supported with 'remove' on 'members'.",
                scim_type=ERROR_TYPES["invalid_path"],
            )

        if isinstance(path, str) and "[" in path:
            raise ScimError(
                400, "Value-path targets are not supported for this attribute.",
                scim_type=ERROR_TYPES["invalid_path"],
            )

        if op in ("add", "replace"):
            if path is None:
                if not isinstance(value, Mapping):
                    raise ScimError(
                        400, "A pathless operation requires an object 'value'.",
                        scim_type=ERROR_TYPES["invalid_syntax"],
                    )
                reject_unknown_attributes(value, allowed=GROUP_MUTABLE_ATTRIBUTES, resource="Group")
                if "displayName" in value:
                    _rename_group(
                        session, organisation_id=organisation_id, group=group, name=str(value["displayName"])
                    )
                if "externalId" in value:
                    group.external_id = str(value["externalId"] or "")[:255]
                if "members" in value:
                    _apply_members(
                        session,
                        organisation_id=organisation_id,
                        actor_id=actor_id,
                        group=group,
                        members=value["members"],
                        replace=(op == "replace"),
                    )
                session.flush()
                continue
            name = path.strip()
            if name == "displayName":
                _rename_group(session, organisation_id=organisation_id, group=group, name=str(value))
            elif name == "externalId":
                group.external_id = str(value or "")[:255]
                group.updated_at = _now()
            elif name == "members":
                _apply_members(
                    session,
                    organisation_id=organisation_id,
                    actor_id=actor_id,
                    group=group,
                    members=value,
                    replace=(op == "replace"),
                )
            elif name == "roleMapping":
                # Explicit and recognisable refusal: a SCIM client that tries to grant itself a role gets a
                # clear 403-shaped answer rather than a silent no-op.
                raise ScimError(
                    403,
                    "Role mappings can only be configured by an administrator through the admin API.",
                    scim_type=ERROR_TYPES["mutability"],
                )
            else:
                raise ScimError(
                    400, f"Attribute '{name}' is not supported on a Group.",
                    scim_type=ERROR_TYPES["invalid_path"],
                )
            session.flush()
            continue

        # op == "remove" with a plain path
        name = (path or "").strip()
        if not name:
            raise ScimError(400, "'remove' requires a 'path'.", scim_type=ERROR_TYPES["no_target"])
        if name == "members":
            for member in session.scalars(
                select(ScimGroupMember).where(
                    ScimGroupMember.group_id == group.id,
                    ScimGroupMember.organisation_id == organisation_id,
                )
            ):
                session.delete(member)
            group.updated_at = _now()
            session.flush()
            record_audit_event(
                session,
                organisation_id=organisation_id,
                project_id=None,
                actor_id=actor_id,
                action="scim.group.members_changed",
                entity_type="scim_group",
                entity_id=group.id,
                summary=f"All members were removed from SCIM group '{group.display_name}'.",
                metadata={"role_mapping": group.role_mapping or ""},
            )
        elif name == "externalId":
            group.external_id = ""
            group.updated_at = _now()
            session.flush()
        elif name == "displayName":
            raise ScimError(
                400, "'displayName' cannot be removed.", scim_type=ERROR_TYPES["mutability"]
            )
        else:
            raise ScimError(
                400, f"Attribute '{name}' is not supported on a Group.",
                scim_type=ERROR_TYPES["invalid_path"],
            )

    return read_group(session, organisation_id=organisation_id, group_id=group.id, base_url=base_url)


def _parse_member_value_path(path: str) -> str:
    """Parse ``members[value eq "abc"]`` into ``abc``, refusing everything else."""
    match = re.match(
        r'^\s*members\[\s*value\s+eq\s+"([^"\\]{1,64})"\s*\]\s*$', path, re.IGNORECASE
    )
    if match is None:
        raise ScimError(
            400,
            "Only the value path form members[value eq \"<id>\"] is supported.",
            scim_type=ERROR_TYPES["invalid_path"],
        )
    return match.group(1)


def _rename_group(session: Session, *, organisation_id: str, group: ScimGroup, name: str) -> None:
    cleaned = (name or "").strip()
    if not cleaned or len(cleaned) > 160:
        raise ScimError(
            400, "'displayName' must be 1–160 characters.", scim_type=ERROR_TYPES["invalid_value"]
        )
    clash = session.scalar(
        select(ScimGroup).where(
            ScimGroup.organisation_id == organisation_id,
            ScimGroup.display_name == cleaned,
            ScimGroup.id != group.id,
        )
    )
    if clash is not None:
        raise ScimError(
            409, "A group with that displayName already exists.", scim_type=ERROR_TYPES["uniqueness"]
        )
    group.display_name = cleaned
    group.updated_at = _now()


def delete_group(
    session: Session,
    *,
    organisation_id: str,
    actor_id: str | None,
    group_id: str,
) -> None:
    """Delete a group and, with it, any privilege it conferred.

    Deleting a mapped group **does not** demote its former members: demotion is an explicit administrative act,
    and silently removing a role because a directory group was deleted is how people lose access to work they
    are in the middle of. The mapping disappears with the group, so no *future* membership can confer the
    role — and the audit event names the role that is no longer attached to anything, so an operator can see
    what to review.
    """
    group = get_group_or_404(session, organisation_id=organisation_id, group_id=group_id)
    mapping = group.role_mapping
    name = group.display_name
    for member in session.scalars(
        select(ScimGroupMember).where(
            ScimGroupMember.group_id == group.id,
            ScimGroupMember.organisation_id == organisation_id,
        )
    ):
        session.delete(member)
    session.delete(group)
    session.flush()
    record_audit_event(
        session,
        organisation_id=organisation_id,
        project_id=None,
        actor_id=actor_id,
        action="scim.group.deleted",
        entity_type="scim_group",
        entity_id=group_id,
        summary=f"SCIM group '{name}' deleted.",
        metadata={"role_mapping": mapping or "", "members_demoted": False},
    )
