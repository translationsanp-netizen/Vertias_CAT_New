"""Phase 18 — business calendar authoring, versioning and assignment.

The service follows the Phase 17 template/version discipline exactly, because that discipline is the
reason a deadline is reproducible: a *published* version is immutable, carries a canonical JSON
definition plus its SHA-256 digest, and a queryable projection that is re-derived and compared before
publication so code and data cannot drift apart.

Nothing here recalculates a deadline. Assignment only affects *future* stage entries; changing an
existing stage's deadline requires the explicit, reasoned recalculation operation in
:mod:`app.services.sla_service`.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import (
    BusinessCalendar,
    BusinessCalendarHoliday,
    BusinessCalendarInterval,
    BusinessCalendarVersion,
    BusinessCalendarWorkingException,
    Project,
    WorkflowStageExecution,
    WorkflowTemplate,
    WorkflowTemplateCalendar,
    ensure_utc,
    utcnow,
)
from app.domain.business_time import (
    CALENDAR_STATE_ARCHIVED,
    CALENDAR_STATE_DRAFT,
    CALENDAR_STATE_PUBLISHED,
    CalendarDefinition,
    CalendarDefinitionError,
    calendar_sha256,
    canonical_calendar_payload,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.security.auth import ActorContext
from app.security.permissions import is_org_manager
from app.services.audit_service import record_audit_event

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 200
MAX_VERSIONS_LISTED = 50


# ── helpers ─────────────────────────────────────────────────────────────────


def _now() -> datetime:
    return utcnow()


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return ensure_utc(value).isoformat()


def _pagination(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
    return page, page_size


def _clean_text(value: str | None, *, field: str, minimum: int = 1, maximum: int = 120) -> str:
    text = (value or "").strip()
    if len(text) < minimum:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            f"A {field} of at least {minimum} characters is required.",
            http_status=422,
        )
    return text[:maximum]


def _require_manager(actor: ActorContext, action: str) -> None:
    """Calendar and escalation administration is PM/admin only; clients never reach it."""
    if actor.role == "client":
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Client accounts cannot access internal SLA governance.",
            http_status=403,
        )
    if not is_org_manager(actor):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' may not {action}.",
            http_status=403,
            diagnostics={"role": actor.role},
        )


def _require_admin(actor: ActorContext, action: str) -> None:
    if actor.role != "admin":
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Only an organisation administrator may {action}.",
            http_status=403,
            diagnostics={"role": actor.role},
        )


def _calendar_or_404(session: Session, calendar_id: str, actor: ActorContext) -> BusinessCalendar:
    calendar = session.get(BusinessCalendar, calendar_id)
    if calendar is None or calendar.organisation_id != actor.organisation_id:
        # Cross-tenant access is indistinguishable from a missing resource.
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Business calendar '{calendar_id}' was not found.",
            http_status=404,
        )
    return calendar


def _version_or_404(
    session: Session, version_id: str, actor: ActorContext
) -> BusinessCalendarVersion:
    version = session.get(BusinessCalendarVersion, version_id)
    if version is None or version.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Business calendar version '{version_id}' was not found.",
            http_status=404,
        )
    return version


def _definition_of(version: BusinessCalendarVersion) -> CalendarDefinition:
    try:
        return CalendarDefinition.from_payload(version.definition_json or {})
    except CalendarDefinitionError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "The stored calendar definition could not be read.",
            http_status=500,
            diagnostics=exc.to_dict(),
        ) from exc


def _definition_from_request(payload: dict[str, Any] | None) -> CalendarDefinition:
    try:
        return CalendarDefinition.from_payload(payload or {})
    except CalendarDefinitionError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "The business calendar is not valid.",
            http_status=422,
            recovery_hint="Fix every listed problem, then save or publish again.",
            diagnostics=exc.to_dict(),
        ) from exc


def _sync_projection(session: Session, version: BusinessCalendarVersion) -> None:
    """Rewrite the queryable projection from the canonical definition (delete + insert)."""
    for model in (
        BusinessCalendarInterval,
        BusinessCalendarHoliday,
        BusinessCalendarWorkingException,
    ):
        session.execute(delete(model).where(model.calendar_version_id == version.id))
    definition = _definition_of(version)
    for weekday, intervals in sorted(definition.weekday_intervals.items()):
        for interval in intervals:
            session.add(
                BusinessCalendarInterval(
                    organisation_id=version.organisation_id,
                    calendar_version_id=version.id,
                    weekday=weekday,
                    start_minute=interval.start_minute,
                    end_minute=interval.end_minute,
                )
            )
    for holiday in definition.holidays:
        session.add(
            BusinessCalendarHoliday(
                organisation_id=version.organisation_id,
                calendar_version_id=version.id,
                holiday_date=holiday,
            )
        )
    for day, intervals in sorted(definition.working_exceptions.items()):
        for interval in intervals:
            session.add(
                BusinessCalendarWorkingException(
                    organisation_id=version.organisation_id,
                    calendar_version_id=version.id,
                    exception_date=day,
                    start_minute=interval.start_minute,
                    end_minute=interval.end_minute,
                )
            )
    session.flush()


def _projection_payload(session: Session, version: BusinessCalendarVersion) -> dict[str, Any]:
    """Re-derive a definition from the projection rows (the anti-drift check used before publish)."""
    weekdays: dict[str, list[list[int]]] = {}
    rows = session.scalars(
        select(BusinessCalendarInterval)
        .where(BusinessCalendarInterval.calendar_version_id == version.id)
        .order_by(BusinessCalendarInterval.weekday, BusinessCalendarInterval.start_minute)
    ).all()
    for row in rows:
        weekdays.setdefault(str(row.weekday), []).append([row.start_minute, row.end_minute])
    holidays = [
        row.holiday_date.isoformat()
        for row in session.scalars(
            select(BusinessCalendarHoliday)
            .where(BusinessCalendarHoliday.calendar_version_id == version.id)
            .order_by(BusinessCalendarHoliday.holiday_date)
        ).all()
    ]
    exceptions: dict[str, list[list[int]]] = {}
    for row in session.scalars(
        select(BusinessCalendarWorkingException)
        .where(BusinessCalendarWorkingException.calendar_version_id == version.id)
        .order_by(
            BusinessCalendarWorkingException.exception_date,
            BusinessCalendarWorkingException.start_minute,
        )
    ).all():
        exceptions.setdefault(row.exception_date.isoformat(), []).append(
            [row.start_minute, row.end_minute]
        )
    return {
        "timezone": version.timezone,
        "weekdays": weekdays,
        "holidays": holidays,
        "working_exceptions": exceptions,
    }


def _version_payload(
    session: Session, version: BusinessCalendarVersion, *, include_definition: bool = True
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": version.id,
        "calendar_id": version.calendar_id,
        "version_number": version.version_number,
        "status": version.status,
        "timezone": version.timezone,
        "definition_sha256": version.definition_sha256,
        "change_note": version.change_note,
        "validation_problems": list(version.validation_problems_json or []),
        "published_at": _iso(version.published_at),
        "published_by_id": version.published_by_id,
        "created_at": _iso(version.created_at),
        "updated_at": _iso(version.updated_at),
    }
    if include_definition:
        payload["definition"] = canonical_calendar_payload(_definition_of(version))
        payload["summary"] = _definition_of(version).describe()
    return payload


def _calendar_payload(
    session: Session, calendar: BusinessCalendar, *, include_versions: bool = False
) -> dict[str, Any]:
    published = (
        session.get(BusinessCalendarVersion, calendar.current_published_version_id)
        if calendar.current_published_version_id
        else None
    )
    draft = session.scalar(
        select(BusinessCalendarVersion)
        .where(
            BusinessCalendarVersion.calendar_id == calendar.id,
            BusinessCalendarVersion.status == CALENDAR_STATE_DRAFT,
        )
        .order_by(BusinessCalendarVersion.version_number.desc())
        .limit(1)
    )
    payload: dict[str, Any] = {
        "id": calendar.id,
        "calendar_key": calendar.calendar_key,
        "name": calendar.name,
        "description": calendar.description,
        "state": calendar.state,
        "is_org_default": bool(calendar.is_org_default),
        "revision": int(calendar.revision),
        "current_published_version_id": calendar.current_published_version_id,
        "timezone": published.timezone if published is not None else None,
        "published_version_number": published.version_number if published is not None else None,
        "draft_version_id": draft.id if draft is not None else None,
        "has_unpublished_changes": draft is not None,
        "created_at": _iso(calendar.created_at),
        "updated_at": _iso(calendar.updated_at),
    }
    if published is not None:
        payload["summary"] = _definition_of(published).describe()
    if include_versions:
        payload["versions"] = [
            _version_payload(session, version, include_definition=False)
            for version in session.scalars(
                select(BusinessCalendarVersion)
                .where(BusinessCalendarVersion.calendar_id == calendar.id)
                .order_by(BusinessCalendarVersion.version_number.desc())
                .limit(MAX_VERSIONS_LISTED)
            ).all()
        ]
    return payload


def _next_version_number(session: Session, calendar_id: str) -> int:
    current = session.scalar(
        select(func.max(BusinessCalendarVersion.version_number)).where(
            BusinessCalendarVersion.calendar_id == calendar_id
        )
    )
    return int(current or 0) + 1


def _drop_drafts(session: Session, calendar_id: str) -> None:
    for draft in session.scalars(
        select(BusinessCalendarVersion).where(
            BusinessCalendarVersion.calendar_id == calendar_id,
            BusinessCalendarVersion.status == CALENDAR_STATE_DRAFT,
        )
    ).all():
        session.delete(draft)
    session.flush()


def _assert_draft(version: BusinessCalendarVersion) -> None:
    if version.status != CALENDAR_STATE_DRAFT:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_VERSION_IMMUTABLE,
            (
                f"Version {version.version_number} is {version.status} and cannot be edited. "
                "Create a new draft version instead."
            ),
            http_status=409,
            recovery_hint="POST to /versions with the change you need; published versions are frozen.",
        )


# ── calendar lifecycle ──────────────────────────────────────────────────────


def list_calendars(
    session: Session,
    *,
    actor: ActorContext,
    include_archived: bool = False,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> dict[str, Any]:
    _require_manager(actor, "list business calendars")
    page, page_size = _pagination(page, page_size)
    stmt = select(BusinessCalendar).where(
        BusinessCalendar.organisation_id == actor.organisation_id
    )
    if not include_archived:
        stmt = stmt.where(BusinessCalendar.state == "active")
    total = int(
        session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    )
    rows = session.scalars(
        stmt.order_by(BusinessCalendar.is_org_default.desc(), BusinessCalendar.name.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_calendar_payload(session, row) for row in rows],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size if page_size else 0,
        },
    }


def create_calendar(
    session: Session,
    *,
    actor: ActorContext,
    calendar_key: str,
    name: str,
    description: str = "",
    definition: dict[str, Any] | None = None,
    publish: bool = False,
    make_default: bool = False,
    use_reference_calendar: bool = False,
) -> dict[str, Any]:
    """Create a calendar and its first version.

    ``use_reference_calendar`` is explicit: without a definition *and* without that flag the request
    is refused rather than silently inventing working hours for an organisation.
    """
    _require_manager(actor, "create business calendars")
    key = _clean_text(calendar_key, field="calendar key", maximum=64)
    if not key.replace("-", "").replace("_", "").isalnum() or not key[0].isalpha():
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "calendar_key must start with a letter and contain only letters, digits, '-' or '_'.",
            http_status=422,
        )
    existing = session.scalar(
        select(BusinessCalendar.id).where(
            BusinessCalendar.organisation_id == actor.organisation_id,
            BusinessCalendar.calendar_key == key,
        )
    )
    if existing is not None:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            f"A calendar with key '{key}' already exists.",
            http_status=409,
        )
    if definition is None:
        if not use_reference_calendar:
            raise CatDomainError(
                DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
                "Provide a calendar definition, or request the reference calendar explicitly.",
                http_status=422,
                recovery_hint="Send `definition`, or set `use_reference_calendar` to true.",
            )
        definition = reference_calendar_payload()
    parsed = _definition_from_request(definition)
    now = _now()

    calendar = BusinessCalendar(
        organisation_id=actor.organisation_id,
        calendar_key=key,
        name=_clean_text(name, field="calendar name"),
        description=(description or "").strip()[:4000],
        state="active",
        is_org_default=False,
        revision=1,
        created_by_id=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(calendar)
    session.flush()

    version = BusinessCalendarVersion(
        organisation_id=actor.organisation_id,
        calendar_id=calendar.id,
        version_number=1,
        status=CALENDAR_STATE_DRAFT,
        definition_json=canonical_calendar_payload(parsed),
        definition_sha256=calendar_sha256(parsed),
        timezone=parsed.timezone,
        change_note="Initial version.",
        validation_problems_json=[],
        created_by_id=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(version)
    session.flush()
    _sync_projection(session, version)

    if publish:
        _publish_in_session(session, actor=actor, version=version, now=now)
    if make_default:
        _set_default_in_session(session, actor=actor, calendar=calendar, now=now)

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_created",
        entity_type="business_calendar",
        entity_id=calendar.id,
        summary=f"Business calendar '{calendar.name}' ({calendar.calendar_key}) created.",
        metadata={
            "timezone": parsed.timezone,
            "weekly_working_minutes": parsed.weekly_working_minutes(),
            "published": bool(publish),
        },
    )
    session.commit()
    return {
        "calendar": _calendar_payload(session, calendar, include_versions=True),
        "version": _version_payload(session, version),
    }


def get_calendar(session: Session, *, actor: ActorContext, calendar_id: str) -> dict[str, Any]:
    _require_manager(actor, "read business calendars")
    calendar = _calendar_or_404(session, calendar_id, actor)
    detail = _calendar_payload(session, calendar, include_versions=True)
    detail["assignments"] = _assignments_payload(session, actor=actor, calendar_id=calendar.id)
    return detail


def update_calendar(
    session: Session,
    *,
    actor: ActorContext,
    calendar_id: str,
    name: str | None = None,
    description: str | None = None,
    expected_revision: int | None = None,
) -> dict[str, Any]:
    _require_manager(actor, "edit business calendars")
    calendar = _calendar_or_404(session, calendar_id, actor)
    if expected_revision is not None and int(expected_revision) != int(calendar.revision):
        raise CatDomainError(
            DiagnosticErrorCode.WORKFLOW_CONCURRENCY_CONFLICT,
            (
                "This calendar was changed by someone else while you were editing it "
                f"(you had revision {expected_revision}, the stored revision is {calendar.revision})."
            ),
            http_status=409,
            retryable=True,
            diagnostics={
                "expected_revision": int(expected_revision),
                "current_revision": int(calendar.revision),
            },
        )
    changed: dict[str, Any] = {}
    if name is not None:
        clean = _clean_text(name, field="calendar name")
        if clean != calendar.name:
            changed["name"] = [calendar.name, clean]
            calendar.name = clean
    if description is not None:
        clean_desc = description.strip()[:4000]
        if clean_desc != calendar.description:
            changed["description"] = [calendar.description, clean_desc]
            calendar.description = clean_desc
    if not changed:
        return _calendar_payload(session, calendar, include_versions=True)
    calendar.revision = int(calendar.revision) + 1
    calendar.updated_at = _now()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_updated",
        entity_type="business_calendar",
        entity_id=calendar.id,
        summary=f"Business calendar '{calendar.name}' metadata updated.",
        metadata={"changes": changed},
    )
    session.commit()
    return _calendar_payload(session, calendar, include_versions=True)


def create_version(
    session: Session,
    *,
    actor: ActorContext,
    calendar_id: str,
    definition: dict[str, Any] | None = None,
    change_note: str = "",
    publish: bool = False,
) -> dict[str, Any]:
    """Create the next draft, seeded from the current published definition when none is supplied."""
    _require_manager(actor, "version business calendars")
    calendar = _calendar_or_404(session, calendar_id, actor)
    if calendar.state == CALENDAR_STATE_ARCHIVED:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "An archived calendar cannot receive new versions; restore it first.",
            http_status=409,
        )
    if definition is None:
        published = (
            session.get(BusinessCalendarVersion, calendar.current_published_version_id)
            if calendar.current_published_version_id
            else None
        )
        if published is None:
            raise CatDomainError(
                DiagnosticErrorCode.BUSINESS_CALENDAR_NOT_PUBLISHED,
                "This calendar has no published version to copy; supply a full definition.",
                http_status=422,
            )
        definition = canonical_calendar_payload(_definition_of(published))
    parsed = _definition_from_request(definition)
    now = _now()
    _drop_drafts(session, calendar.id)
    version = BusinessCalendarVersion(
        organisation_id=actor.organisation_id,
        calendar_id=calendar.id,
        version_number=_next_version_number(session, calendar.id),
        status=CALENDAR_STATE_DRAFT,
        definition_json=canonical_calendar_payload(parsed),
        definition_sha256=calendar_sha256(parsed),
        timezone=parsed.timezone,
        change_note=(change_note or "").strip()[:2000],
        validation_problems_json=[],
        created_by_id=actor.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(version)
    session.flush()
    _sync_projection(session, version)
    calendar.updated_at = now
    calendar.revision = int(calendar.revision) + 1
    if publish:
        _publish_in_session(session, actor=actor, version=version, now=now)
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_version_created",
        entity_type="business_calendar_version",
        entity_id=version.id,
        summary=(
            f"Calendar '{calendar.name}' version {version.version_number} created"
            f"{' and published' if publish else ''}."
        ),
        metadata={"version_number": version.version_number, "published": bool(publish)},
    )
    session.commit()
    return _version_payload(session, version)


def get_version(session: Session, *, actor: ActorContext, version_id: str) -> dict[str, Any]:
    _require_manager(actor, "read business calendar versions")
    return _version_payload(session, _version_or_404(session, version_id, actor))


def update_version(
    session: Session,
    *,
    actor: ActorContext,
    version_id: str,
    definition: dict[str, Any] | None = None,
    change_note: str | None = None,
) -> dict[str, Any]:
    """Edit a *draft* only. Published versions are frozen — the immutability guarantee is here."""
    _require_manager(actor, "edit business calendar versions")
    version = _version_or_404(session, version_id, actor)
    _assert_draft(version)
    now = _now()
    if definition is not None:
        parsed = _definition_from_request(definition)
        version.definition_json = canonical_calendar_payload(parsed)
        version.definition_sha256 = calendar_sha256(parsed)
        version.timezone = parsed.timezone
        _sync_projection(session, version)
    if change_note is not None:
        version.change_note = change_note.strip()[:2000]
    version.updated_at = now
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_version_updated",
        entity_type="business_calendar_version",
        entity_id=version.id,
        summary=f"Calendar version {version.version_number} draft updated.",
        metadata={"definition_sha256": version.definition_sha256},
    )
    session.commit()
    return _version_payload(session, version)


def publish_version(
    session: Session, *, actor: ActorContext, version_id: str
) -> dict[str, Any]:
    _require_manager(actor, "publish business calendar versions")
    version = _version_or_404(session, version_id, actor)
    _assert_draft(version)
    _publish_in_session(session, actor=actor, version=version, now=_now())
    session.commit()
    return _version_payload(session, version)


def _publish_in_session(
    session: Session,
    *,
    actor: ActorContext,
    version: BusinessCalendarVersion,
    now: datetime,
) -> None:
    """Validate everything, prove the projection matches, then freeze the version."""
    calendar = session.get(BusinessCalendar, version.calendar_id)
    if calendar is None:  # pragma: no cover - FK guarantees this
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "The calendar for this version no longer exists.",
            http_status=404,
        )
    definition = _definition_of(version)
    # Anti-drift: the canonical payload stored on the version must equal the payload re-derived from
    # the projection tables, or the queryable copy is stale and publishing would ship a lie.
    projected = _projection_payload(session, version)
    canonical = canonical_calendar_payload(definition)
    if _normalise_projection(projected) != _normalise_projection(canonical):
        problems = [
            (
                "The stored definition and its queryable projection disagree; "
                "save the definition again before publishing."
            )
        ]
        version.validation_problems_json = problems
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "The calendar definition is not publishable.",
            http_status=422,
            diagnostics={"problems": problems, "problem_count": len(problems)},
        )
    previous = calendar.current_published_version_id
    if previous and previous != version.id:
        previous_row = session.get(BusinessCalendarVersion, previous)
        if previous_row is not None and previous_row.status == CALENDAR_STATE_PUBLISHED:
            previous_row.status = CALENDAR_STATE_ARCHIVED
            previous_row.updated_at = now
    version.status = CALENDAR_STATE_PUBLISHED
    version.published_at = now
    version.published_by_id = actor.user_id
    version.updated_at = now
    version.validation_problems_json = []
    calendar.current_published_version_id = version.id
    calendar.revision = int(calendar.revision) + 1
    calendar.updated_at = now
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_version_published",
        entity_type="business_calendar_version",
        entity_id=version.id,
        summary=(
            f"Calendar '{calendar.name}' version {version.version_number} published "
            f"({definition.timezone}, {definition.weekly_working_minutes()} weekly working minutes)."
        ),
        metadata={
            "definition_sha256": version.definition_sha256,
            "timezone": definition.timezone,
            "previous_published_version_id": previous,
            "holiday_count": len(definition.holidays),
            "working_exception_count": len(definition.working_exceptions),
        },
    )


def _normalise_projection(payload: dict[str, Any]) -> dict[str, Any]:
    weekdays = {
        str(day): sorted(
            [int(start), int(end)] for start, end in (payload.get("weekdays") or {}).get(str(day), [])
        )
        for day in range(7)
    }
    exceptions = {
        str(day): sorted([int(start), int(end)] for start, end in intervals)
        for day, intervals in sorted((payload.get("working_exceptions") or {}).items())
    }
    return {
        "timezone": payload.get("timezone"),
        "weekdays": weekdays,
        "holidays": sorted(str(day) for day in payload.get("holidays") or []),
        "working_exceptions": exceptions,
    }


def duplicate_calendar(
    session: Session,
    *,
    actor: ActorContext,
    calendar_id: str,
    calendar_key: str,
    name: str,
) -> dict[str, Any]:
    _require_manager(actor, "duplicate business calendars")
    source = _calendar_or_404(session, calendar_id, actor)
    published = (
        session.get(BusinessCalendarVersion, source.current_published_version_id)
        if source.current_published_version_id
        else None
    )
    if published is None:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_NOT_PUBLISHED,
            "Only a calendar with a published version can be duplicated.",
            http_status=422,
        )
    result = create_calendar(
        session,
        actor=actor,
        calendar_key=calendar_key,
        name=name,
        description=f"Copy of {source.name}.",
        definition=canonical_calendar_payload(_definition_of(published)),
        publish=True,
        make_default=False,
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_duplicated",
        entity_type="business_calendar",
        entity_id=result["calendar"]["id"],
        summary=f"Calendar '{source.name}' duplicated as '{name}'.",
        metadata={
            "source_calendar_id": source.id,
            "source_version_id": published.id,
            "source_version_number": published.version_number,
        },
    )
    session.commit()
    return result


def set_calendar_state(
    session: Session,
    *,
    actor: ActorContext,
    calendar_id: str,
    state: str,
    reason: str = "",
) -> dict[str, Any]:
    _require_manager(actor, "archive or restore business calendars")
    calendar = _calendar_or_404(session, calendar_id, actor)
    if state not in {"active", "archived"}:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "state must be 'active' or 'archived'.",
            http_status=422,
        )
    if state == "archived" and calendar.is_org_default:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "The organisation default calendar cannot be archived; choose another default first.",
            http_status=409,
        )
    if state == "archived":
        in_use = session.scalar(
            select(func.count())
            .select_from(WorkflowTemplateCalendar)
            .where(WorkflowTemplateCalendar.calendar_id == calendar.id)
        )
        if in_use:
            raise CatDomainError(
                DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
                (
                    f"This calendar is assigned to {int(in_use)} workflow template(s). "
                    "Remove those assignments first."
                ),
                http_status=409,
            )
    calendar.state = state
    calendar.revision = int(calendar.revision) + 1
    calendar.updated_at = _now()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_archived" if state == "archived" else "sla.calendar_restored",
        entity_type="business_calendar",
        entity_id=calendar.id,
        summary=f"Business calendar '{calendar.name}' {state}.",
        metadata={"reason": (reason or "").strip()[:1000], "state": state},
    )
    session.commit()
    return _calendar_payload(session, calendar, include_versions=True)


def set_default_calendar(
    session: Session, *, actor: ActorContext, calendar_id: str
) -> dict[str, Any]:
    _require_manager(actor, "set the organisation default calendar")
    calendar = _calendar_or_404(session, calendar_id, actor)
    if calendar.state == CALENDAR_STATE_ARCHIVED:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "An archived calendar cannot be the organisation default.",
            http_status=409,
        )
    _set_default_in_session(session, actor=actor, calendar=calendar, now=_now())
    session.commit()
    return _calendar_payload(session, calendar, include_versions=True)


def _set_default_in_session(
    session: Session, *, actor: ActorContext, calendar: BusinessCalendar, now: datetime
) -> None:
    if calendar.is_org_default:
        return
    for other in session.scalars(
        select(BusinessCalendar).where(
            BusinessCalendar.organisation_id == calendar.organisation_id,
            BusinessCalendar.is_org_default.is_(True),
        )
    ).all():
        other.is_org_default = False
        other.updated_at = now
    calendar.is_org_default = True
    calendar.updated_at = now
    calendar.revision = int(calendar.revision) + 1
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_default_set",
        entity_type="business_calendar",
        entity_id=calendar.id,
        summary=f"Business calendar '{calendar.name}' is now the organisation default.",
        metadata={},
    )


# ── assignment to workflow templates ────────────────────────────────────────


def _assignments_payload(
    session: Session, *, actor: ActorContext, calendar_id: str
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(WorkflowTemplateCalendar).where(
            WorkflowTemplateCalendar.organisation_id == actor.organisation_id,
            WorkflowTemplateCalendar.calendar_id == calendar_id,
        )
    ).all()
    payload: list[dict[str, Any]] = []
    for row in rows:
        template = session.get(WorkflowTemplate, row.template_id)
        version = session.get(BusinessCalendarVersion, row.calendar_version_id)
        payload.append(
            {
                "template_id": row.template_id,
                "template_name": template.name if template is not None else None,
                "calendar_version_id": row.calendar_version_id,
                "calendar_version_number": version.version_number if version is not None else None,
                "reason": row.reason,
                "created_at": _iso(row.created_at),
            }
        )
    return payload


def assign_calendar(
    session: Session,
    *,
    actor: ActorContext,
    calendar_id: str,
    template_id: str | None,
    calendar_version_id: str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Bind a published calendar version to a workflow template."""
    _require_manager(actor, "assign business calendars")
    calendar = _calendar_or_404(session, calendar_id, actor)
    template = session.get(WorkflowTemplate, template_id)
    if template is None or template.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Workflow template '{template_id}' was not found.",
            http_status=404,
        )
    version = (
        _version_or_404(session, calendar_version_id, actor)
        if calendar_version_id
        else session.get(BusinessCalendarVersion, calendar.current_published_version_id)
    )
    if version is None or version.status != CALENDAR_STATE_PUBLISHED:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_NOT_PUBLISHED,
            "Only a published calendar version can be assigned.",
            http_status=409,
        )
    if version.calendar_id != calendar.id:
        raise CatDomainError(
            DiagnosticErrorCode.BUSINESS_CALENDAR_INVALID,
            "The supplied version does not belong to this calendar.",
            http_status=422,
        )
    now = _now()
    row = session.scalar(
        select(WorkflowTemplateCalendar).where(
            WorkflowTemplateCalendar.organisation_id == actor.organisation_id,
            WorkflowTemplateCalendar.template_id == template.id,
        )
    )
    previous_version_id = row.calendar_version_id if row is not None else None
    if row is None:
        row = WorkflowTemplateCalendar(
            organisation_id=actor.organisation_id,
            template_id=template.id,
            calendar_id=calendar.id,
            calendar_version_id=version.id,
            assigned_by_id=actor.user_id,
            reason=(reason or "").strip()[:2000],
            created_at=now,
            updated_at=now,
        )
        session.add(row)
    else:
        row.calendar_id = calendar.id
        row.calendar_version_id = version.id
        row.assigned_by_id = actor.user_id
        row.reason = (reason or "").strip()[:2000]
        row.updated_at = now
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_assigned",
        entity_type="workflow_template",
        entity_id=template.id,
        summary=(
            f"Calendar '{calendar.name}' version {version.version_number} assigned to workflow "
            f"template '{template.name}'."
        ),
        metadata={
            "calendar_id": calendar.id,
            "calendar_version_id": version.id,
            "previous_calendar_version_id": previous_version_id,
            "reason": (reason or "").strip()[:1000],
            "applies_to": "future stage entries only",
        },
    )
    session.commit()
    return {
        "template_id": template.id,
        "calendar_id": calendar.id,
        "calendar_version_id": version.id,
        "applies_to": "future stage entries only",
    }


def clear_assignment(
    session: Session, *, actor: ActorContext, template_id: str, reason: str
) -> dict[str, Any]:
    _require_manager(actor, "clear business calendar assignments")
    template = session.get(WorkflowTemplate, template_id)
    if template is None or template.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Workflow template '{template_id}' was not found.",
            http_status=404,
        )
    row = session.scalar(
        select(WorkflowTemplateCalendar).where(
            WorkflowTemplateCalendar.organisation_id == actor.organisation_id,
            WorkflowTemplateCalendar.template_id == template_id,
        )
    )
    if row is None:
        return {"template_id": template_id, "calendar_id": None}
    session.delete(row)
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=None,
        actor_id=actor.user_id,
        action="sla.calendar_assignment_cleared",
        entity_type="workflow_template",
        entity_id=template_id,
        summary=f"Calendar assignment removed from workflow template '{template.name}'.",
        metadata={"reason": (reason or "").strip()[:1000], "calendar_id": row.calendar_id},
    )
    session.commit()
    return {"template_id": template_id, "calendar_id": None}


def template_assignment(
    session: Session, *, organisation_id: str, template_id: str
) -> WorkflowTemplateCalendar | None:
    return session.scalar(
        select(WorkflowTemplateCalendar).where(
            WorkflowTemplateCalendar.organisation_id == organisation_id,
            WorkflowTemplateCalendar.template_id == template_id,
        )
    )


def org_default_calendar(session: Session, *, organisation_id: str) -> BusinessCalendar | None:
    return session.scalar(
        select(BusinessCalendar).where(
            BusinessCalendar.organisation_id == organisation_id,
            BusinessCalendar.is_org_default.is_(True),
            BusinessCalendar.state == "active",
        )
    )


def reference_calendar_payload() -> dict[str, Any]:
    """A Monday–Friday 09:00–17:00 calendar, offered explicitly (never applied silently)."""
    return {
        "timezone": "UTC",
        "weekdays": {
            str(day): [[9 * 60, 17 * 60]] for day in range(5)  # Mon–Fri
        },
        "holidays": [],
        "working_exceptions": {},
    }


def published_calendar_usage(session: Session, *, organisation_id: str) -> dict[str, int]:
    """How many stages currently pin a published business calendar (dashboard/health context)."""
    rows = session.scalar(
        select(func.count())
        .select_from(WorkflowStageExecution)
        .where(
            WorkflowStageExecution.organisation_id == organisation_id,
            WorkflowStageExecution.sla_mode == "business_hours",
        )
    )
    return {"business_hours_executions": int(rows or 0)}


def project_ids_for_org(session: Session, *, organisation_id: str) -> Sequence[str]:
    return list(
        session.scalars(select(Project.id).where(Project.organisation_id == organisation_id)).all()
    )


__all__ = [
    "assign_calendar",
    "clear_assignment",
    "create_calendar",
    "create_version",
    "duplicate_calendar",
    "get_calendar",
    "get_version",
    "list_calendars",
    "org_default_calendar",
    "publish_version",
    "reference_calendar_payload",
    "set_calendar_state",
    "set_default_calendar",
    "template_assignment",
    "update_calendar",
    "update_version",
]
