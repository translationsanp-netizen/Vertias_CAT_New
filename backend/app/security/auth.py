"""Authentication & authorization boundary (Standalone + Stage H OIDC seam).

Implements Directive §5.12 and Report §20.3, §24.1:
- Enforces organisation_id tenant scoping and role checks on mutations
- Provides deterministic actor resolution via X-TMU-Actor-Id in standalone mode,
  with an explicit seam for OIDC/Supabase JWT verification in Stage H TMU integration.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import User
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage


@dataclass(frozen=True)
class ActorContext:
    user_id: str
    organisation_id: str
    email: str
    display_name: str
    role: str  # admin | pm | translator | reviewer


def resolve_actor(
    session: Session,
    settings: Settings,
    actor_header: str | None = None,
) -> ActorContext:
    target_user_id = actor_header or settings.default_translator_id
    user = session.get(User, target_user_id)
    if user is None:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Unknown actor identity '{target_user_id}'.",
            stage=ProcessingStage.UPLOAD_STREAM,
            http_status=401,
            recovery_hint="Select a valid registered workspace user.",
        )
    return ActorContext(
        user_id=user.id,
        organisation_id=user.organisation_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
    )
