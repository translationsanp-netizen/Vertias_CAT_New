"""Project linguistic resource cascade management (Multi-TM & Multi-Termbase bindings).

Maintains ordered Translation Memory and Termbase cascades per project while keeping
`Project.primary_tm_id` and `Project.primary_termbase_id` synchronized for full
backward compatibility.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Project,
    ProjectTermbaseBinding,
    ProjectTmBinding,
    TermConcept,
    Termbase,
    TmEntry,
    TranslationMemory,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.domain.identifiers import locales_compatible
from app.security.auth import ActorContext
from app.services.audit_service import record_audit_event


@dataclass(frozen=True)
class ResolvedTmBinding:
    tm: TranslationMemory
    priority: int
    is_writable: bool
    penalty: int


@dataclass(frozen=True)
class ResolvedTermbaseBinding:
    termbase: Termbase
    priority: int


def get_project_tm_cascade(session: Session, project: Project) -> list[ResolvedTmBinding]:
    """Return ordered TM bindings for a project, falling back seamlessly to `primary_tm_id`."""
    rows = session.execute(
        select(ProjectTmBinding, TranslationMemory)
        .join(TranslationMemory, TranslationMemory.id == ProjectTmBinding.tm_id)
        .where(
            ProjectTmBinding.project_id == project.id,
            TranslationMemory.organisation_id == project.organisation_id,
        )
        .order_by(ProjectTmBinding.priority.asc(), ProjectTmBinding.created_at.asc())
    ).all()

    resolved: list[ResolvedTmBinding] = []
    seen_tm_ids: set[str] = set()
    for binding, tm in rows:
        seen_tm_ids.add(tm.id)
        resolved.append(
            ResolvedTmBinding(
                tm=tm,
                priority=binding.priority,
                is_writable=bool(binding.is_writable and tm.is_writable),
                penalty=max(0, min(30, int(binding.penalty or 0))),
            )
        )

    if project.primary_tm_id and project.primary_tm_id not in seen_tm_ids:
        primary_tm = session.get(TranslationMemory, project.primary_tm_id)
        if primary_tm is not None and primary_tm.organisation_id == project.organisation_id:
            resolved.insert(
                0,
                ResolvedTmBinding(
                    tm=primary_tm,
                    priority=1,
                    is_writable=bool(primary_tm.is_writable),
                    penalty=0,
                ),
            )

    return resolved


def get_project_termbase_cascade(session: Session, project: Project) -> list[ResolvedTermbaseBinding]:
    """Return ordered Termbase bindings for a project, falling back to `primary_termbase_id`."""
    rows = session.execute(
        select(ProjectTermbaseBinding, Termbase)
        .join(Termbase, Termbase.id == ProjectTermbaseBinding.termbase_id)
        .where(
            ProjectTermbaseBinding.project_id == project.id,
            Termbase.organisation_id == project.organisation_id,
        )
        .order_by(ProjectTermbaseBinding.priority.asc(), ProjectTermbaseBinding.created_at.asc())
    ).all()

    resolved: list[ResolvedTermbaseBinding] = []
    seen_tb_ids: set[str] = set()
    for binding, tb in rows:
        seen_tb_ids.add(tb.id)
        resolved.append(ResolvedTermbaseBinding(termbase=tb, priority=binding.priority))

    if project.primary_termbase_id and project.primary_termbase_id not in seen_tb_ids:
        primary_tb = session.get(Termbase, project.primary_termbase_id)
        if primary_tb is not None and primary_tb.organisation_id == project.organisation_id:
            resolved.insert(0, ResolvedTermbaseBinding(termbase=primary_tb, priority=1))

    return resolved


def sync_primary_resource_bindings(session: Session, project: Project) -> None:
    """Ensure `project.primary_tm_id` and `project.primary_termbase_id` are represented in cascade tables."""
    if project.primary_tm_id:
        existing_tm = session.scalar(
            select(ProjectTmBinding).where(
                ProjectTmBinding.project_id == project.id,
                ProjectTmBinding.tm_id == project.primary_tm_id,
            )
        )
        tm = session.get(TranslationMemory, project.primary_tm_id)
        if existing_tm is None and tm is not None and tm.organisation_id == project.organisation_id:
            # Bump other priorities >= 1 if needed
            others = session.scalars(
                select(ProjectTmBinding)
                .where(ProjectTmBinding.project_id == project.id)
                .order_by(ProjectTmBinding.priority.asc())
            ).all()
            for idx, ob in enumerate(others, start=2):
                ob.priority = idx
            session.add(
                ProjectTmBinding(
                    project_id=project.id,
                    tm_id=tm.id,
                    priority=1,
                    is_writable=bool(tm.is_writable),
                    penalty=0,
                )
            )

    if project.primary_termbase_id:
        existing_tb = session.scalar(
            select(ProjectTermbaseBinding).where(
                ProjectTermbaseBinding.project_id == project.id,
                ProjectTermbaseBinding.termbase_id == project.primary_termbase_id,
            )
        )
        tb = session.get(Termbase, project.primary_termbase_id)
        if existing_tb is None and tb is not None and tb.organisation_id == project.organisation_id:
            others_tb = session.scalars(
                select(ProjectTermbaseBinding)
                .where(ProjectTermbaseBinding.project_id == project.id)
                .order_by(ProjectTermbaseBinding.priority.asc())
            ).all()
            for idx, ob in enumerate(others_tb, start=2):
                ob.priority = idx
            session.add(
                ProjectTermbaseBinding(
                    project_id=project.id,
                    termbase_id=tb.id,
                    priority=1,
                )
            )
    session.flush()


def serialize_project_resource_bindings(session: Session, project: Project) -> dict[str, Any]:
    """Serialize full TM and Termbase cascade metadata with entry/concept counts."""
    tm_cascade = get_project_tm_cascade(session, project)
    tb_cascade = get_project_termbase_cascade(session, project)

    tm_ids = [b.tm.id for b in tm_cascade]
    tm_counts: dict[str, int] = {}
    if tm_ids:
        for tmid, cnt in session.execute(
            select(TmEntry.tm_id, func.count(TmEntry.id))
            .where(TmEntry.tm_id.in_(tm_ids), TmEntry.status != "deprecated")
            .group_by(TmEntry.tm_id)
        ).all():
            tm_counts[str(tmid)] = int(cnt)

    tb_ids = [b.termbase.id for b in tb_cascade]
    tb_counts: dict[str, int] = {}
    if tb_ids:
        for tbid, cnt in session.execute(
            select(TermConcept.termbase_id, func.count(TermConcept.id))
            .where(TermConcept.termbase_id.in_(tb_ids))
            .group_by(TermConcept.termbase_id)
        ).all():
            tb_counts[str(tbid)] = int(cnt)

    return {
        "tm_bindings": [
            {
                "tm_id": b.tm.id,
                "name": b.tm.name,
                "source_locale": b.tm.source_locale,
                "target_locale": b.tm.target_locale,
                "priority": b.priority,
                "is_writable": b.is_writable,
                "tm_allows_writes": bool(b.tm.is_writable),
                "penalty": b.penalty,
                "entry_count": tm_counts.get(b.tm.id, 0),
            }
            for b in tm_cascade
        ],
        "termbase_bindings": [
            {
                "termbase_id": b.termbase.id,
                "name": b.termbase.name,
                "priority": b.priority,
                "concept_count": tb_counts.get(b.termbase.id, 0),
            }
            for b in tb_cascade
        ],
    }


def update_project_resource_bindings(
    session: Session,
    *,
    project: Project,
    tm_bindings_input: list[dict[str, Any]] | None,
    termbase_bindings_input: list[dict[str, Any]] | None,
    actor: ActorContext,
) -> dict[str, Any]:
    """Validate and replace ordered TM and/or Termbase cascades for a project."""
    if tm_bindings_input is not None:
        seen_tms: set[str] = set()
        validated_tms: list[tuple[TranslationMemory, int, bool, int]] = []
        for idx, item in enumerate(tm_bindings_input, start=1):
            tm_id = str(item.get("tm_id") or "").strip()
            if not tm_id or tm_id in seen_tms:
                continue
            tm = session.get(TranslationMemory, tm_id)
            if tm is None or tm.organisation_id != project.organisation_id:
                raise CatDomainError(
                    DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                    f"Translation Memory '{tm_id}' not found in organisation.",
                    http_status=404,
                )
            if not (
                locales_compatible(tm.source_locale, project.source_locale)
                and locales_compatible(tm.target_locale, project.target_locale)
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.LOCALE_PAIR_MISMATCH,
                    f"TM '{tm.name}' ({tm.source_locale}->{tm.target_locale}) does not match "
                    f"project language pair ({project.source_locale}->{project.target_locale}).",
                    http_status=422,
                )
            prio = max(1, int(item.get("priority") or idx))
            penalty = max(0, min(30, int(item.get("penalty") or 0)))
            req_writable = bool(item.get("is_writable", idx == 1))
            effective_writable = bool(req_writable and tm.is_writable)
            seen_tms.add(tm_id)
            validated_tms.append((tm, prio, effective_writable, penalty))

        validated_tms.sort(key=lambda t: t[1])
        session.execute(
            delete(ProjectTmBinding).where(ProjectTmBinding.project_id == project.id)
        )
        for norm_prio, (tm, _raw_prio, writable, penalty) in enumerate(validated_tms, start=1):
            session.add(
                ProjectTmBinding(
                    project_id=project.id,
                    tm_id=tm.id,
                    priority=norm_prio,
                    is_writable=writable,
                    penalty=penalty,
                )
            )
        # Keep primary_tm_id aligned with top writable TM (or top TM, or None)
        if validated_tms:
            first_writable = next((tm.id for tm, _, w, _ in validated_tms if w), None)
            project.primary_tm_id = first_writable or validated_tms[0][0].id
        else:
            project.primary_tm_id = None

    if termbase_bindings_input is not None:
        seen_tbs: set[str] = set()
        validated_tbs: list[tuple[Termbase, int]] = []
        for idx, item in enumerate(termbase_bindings_input, start=1):
            tb_id = str(item.get("termbase_id") or "").strip()
            if not tb_id or tb_id in seen_tbs:
                continue
            tb = session.get(Termbase, tb_id)
            if tb is None or tb.organisation_id != project.organisation_id:
                raise CatDomainError(
                    DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                    f"Termbase '{tb_id}' not found in organisation.",
                    http_status=404,
                )
            prio = max(1, int(item.get("priority") or idx))
            seen_tbs.add(tb_id)
            validated_tbs.append((tb, prio))

        validated_tbs.sort(key=lambda t: t[1])
        session.execute(
            delete(ProjectTermbaseBinding).where(ProjectTermbaseBinding.project_id == project.id)
        )
        for norm_prio, (tb, _raw_prio) in enumerate(validated_tbs, start=1):
            session.add(
                ProjectTermbaseBinding(
                    project_id=project.id,
                    termbase_id=tb.id,
                    priority=norm_prio,
                )
            )
        project.primary_termbase_id = validated_tbs[0][0].id if validated_tbs else None

    project.updated_at = utcnow()
    session.flush()
    serialized = serialize_project_resource_bindings(session, project)
    record_audit_event(
        session,
        organisation_id=project.organisation_id,
        project_id=project.id,
        actor_id=actor.user_id,
        action="project.resources_updated",
        entity_type="project",
        entity_id=project.id,
        summary=(
            f"Updated linguistic resource cascade for '{project.name}' "
            f"({len(serialized['tm_bindings'])} TM(s), {len(serialized['termbase_bindings'])} Termbase(s))."
        ),
        metadata=serialized,
    )
    return serialized
