"""Append-only structured audit trail service (Report §20.3)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditEvent


def record_audit_event(
    session: Session,
    *,
    organisation_id: str,
    project_id: str | None,
    actor_id: str | None,
    action: str,
    entity_type: str,
    entity_id: str,
    summary: str,
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    ev = AuditEvent(
        organisation_id=organisation_id,
        project_id=project_id,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        metadata_json=metadata or {},
    )
    session.add(ev)
    session.flush()
    return ev
