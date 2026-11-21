"""Phase 21 — linguistic quality APIs: frameworks, scoring profiles, evaluations, adjudication, analytics.

Route-ordering rule (the same one Phase 19/20 follow, with a regression test): every literal path is
registered **before** the parameterised ``/{evaluation_id}``-style paths, so a literal segment can never be
captured as an identifier.

Authorisation lives in the service, never here. That is deliberate: a route that forgot a permission check
would be a security bug in the route, whereas a service function that forgets one fails every caller at
once and is caught by the tests. The routes below only translate HTTP into service calls.

No endpoint in this module executes, schedules or emails anything. Adjudication and quality results produce
``audit_events`` rows and in-app state; nothing is sent to a client or a mailbox by a request.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import (
    QualityAdjudicationRequest,
    QualityCalibrationExerciseCreateRequest,
    QualityCalibrationSubmitRequest,
    QualityEvaluationCreateRequest,
    QualityEvaluationTransitionRequest,
    QualityEvaluationUpdateRequest,
    QualityFindingCreateRequest,
    QualityFindingResolveRequest,
    QualityFindingUpdateRequest,
    QualityFrameworkCreateRequest,
    QualityFrameworkVersionCreateRequest,
    QualityScoringProfileCreateRequest,
    QualityScoringProfileVersionCreateRequest,
)
from app.domain.diagnostics import CatDomainError
from app.security.auth import ActorContext
from app.services import quality_analytics_service, quality_service


def _execute(session: Session, func: Callable[..., Any], **kwargs: Any) -> Any:
    """Run a service call, rolling back on any failure.

    A ``CatDomainError`` rolls back before propagating so a refused request cannot leave half-written state
    (for example a finding inserted before a concurrency conflict was detected).
    """
    try:
        result = func(session, **kwargs)
    except CatDomainError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    session.commit()
    return result


def build_quality_router(
    *,
    get_db: Callable[..., Any],
    get_actor: Callable[..., ActorContext],
) -> APIRouter:
    router = APIRouter()
    DB_DEPENDENCY = Depends(get_db)
    ACTOR_DEPENDENCY = Depends(get_actor)

    # ── Literal paths first (rule: before any /{id} route) ─────────────────
    @router.get("/api/v1/quality/analytics")
    def read_quality_analytics(
        level: str = Query(default="project"),
        bucket: str = Query(default="month"),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_analytics_service.analytics(
            session, actor=actor, level=level, bucket=bucket
        )

    @router.get("/api/v1/quality/analytics/categories")
    def read_quality_categories(
        project_id: str | None = Query(default=None),
        window_days: int | None = Query(default=None, ge=1, le=3650),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_analytics_service.category_breakdown(
            session, actor=actor, project_id=project_id, window_days=window_days
        )

    @router.get("/api/v1/quality/analytics/trends")
    def read_quality_trends(
        bucket: str = Query(default="month"),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_analytics_service.trends(session, actor=actor, bucket=bucket)

    @router.get("/api/v1/quality/calibration-exercises")
    def read_calibration_exercises(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.list_calibration_exercises(session, actor=actor)

    @router.post("/api/v1/quality/calibration-exercises", status_code=201)
    def create_calibration_exercise(
        payload: QualityCalibrationExerciseCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.create_calibration_exercise,
            actor=actor,
            document_id=payload.document_id,
            name=payload.name,
            instructions=payload.instructions,
            framework_version_id=payload.framework_version_id,
            scoring_profile_version_id=payload.scoring_profile_version_id,
            reference_evaluation_id=payload.reference_evaluation_id,
            participant_ids=payload.participant_ids,
        )

    @router.post("/api/v1/quality/calibration-exercises/submit")
    def submit_calibration_generic(
        payload: QualityCalibrationSubmitRequest,
        exercise_id: str = Query(min_length=1),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.submit_calibration,
            actor=actor,
            exercise_id=exercise_id,
            evaluation_id=payload.evaluation_id,
        )

    @router.get("/api/v1/quality/frameworks")
    def read_frameworks(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.list_frameworks(session, actor=actor)

    @router.post("/api/v1/quality/frameworks", status_code=201)
    def create_framework(
        payload: QualityFrameworkCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.create_framework,
            actor=actor,
            framework_key=payload.framework_key,
            name=payload.name,
            description=payload.description,
        )

    @router.get("/api/v1/quality/scoring-profiles")
    def read_scoring_profiles(
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.list_scoring_profiles(session, actor=actor)

    @router.post("/api/v1/quality/scoring-profiles", status_code=201)
    def create_scoring_profile(
        payload: QualityScoringProfileCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.create_scoring_profile,
            actor=actor,
            profile_key=payload.profile_key,
            name=payload.name,
            description=payload.description,
            framework_id=payload.framework_id,
        )

    @router.post("/api/v1/quality/adjudications", status_code=201)
    def create_adjudication(
        payload: QualityAdjudicationRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.create_adjudication,
            actor=actor,
            evaluation_a_id=payload.evaluation_a_id,
            evaluation_b_id=payload.evaluation_b_id,
            decision=payload.decision,
            reason=payload.reason,
            trigger=payload.trigger,
            lock_final=payload.lock_final,
        )

    @router.get("/api/v1/quality/adjudications")
    def read_adjudications(
        document_id: str | None = Query(default=None),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.list_adjudications(
            session, actor=actor, document_id=document_id
        )

    # ── Documents ──────────────────────────────────────────────────────────
    @router.get("/api/v1/quality/documents/{document_id}/evaluations")
    def read_document_evaluations(
        document_id: str,
        state: str | None = Query(default=None),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=25, ge=1, le=100),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.list_document_evaluations(
            session, actor=actor, document_id=document_id, state=state, offset=offset, limit=limit
        )

    @router.post("/api/v1/quality/documents/{document_id}/evaluations", status_code=201)
    def start_evaluation(
        document_id: str,
        payload: QualityEvaluationCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.create_evaluation,
            actor=actor,
            document_id=document_id,
            framework_version_id=payload.framework_version_id,
            scoring_profile_version_id=payload.scoring_profile_version_id,
            evaluation_unit=payload.evaluation_unit,
        )

    @router.get("/api/v1/quality/documents/{document_id}/disagreements")
    def read_document_disagreements(
        document_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.list_document_disagreements(
            session, actor=actor, document_id=document_id
        )

    @router.get("/api/v1/quality/client-summary/{project_id}")
    def read_client_summary(
        project_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_analytics_service.client_summary(
            session, actor=actor, project_id=project_id
        )

    # ── Segments (editor click-through) ────────────────────────────────────
    @router.get("/api/v1/quality/segments/{segment_id}/findings")
    def read_segment_findings(
        segment_id: str,
        include_resolved: bool = Query(default=False),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.list_segment_findings(
            session, actor=actor, segment_id=segment_id, include_resolved=include_resolved
        )

    # ── Frameworks: parameterised ──────────────────────────────────────────
    @router.get("/api/v1/quality/frameworks/{framework_id}")
    def read_framework(
        framework_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.get_framework(session, actor=actor, framework_id=framework_id)

    @router.post("/api/v1/quality/frameworks/{framework_id}/versions", status_code=201)
    def create_framework_version(
        framework_id: str,
        payload: QualityFrameworkVersionCreateRequest,
        publish: bool = Query(default=True),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.create_framework_version,
            actor=actor,
            framework_id=framework_id,
            categories=payload.categories,
            version_note=payload.version_note,
            publish=publish,
        )

    # ── Scoring profiles: parameterised ────────────────────────────────────
    @router.post("/api/v1/quality/scoring-profiles/{profile_id}/versions", status_code=201)
    def create_scoring_profile_version(
        profile_id: str,
        payload: QualityScoringProfileVersionCreateRequest,
        framework_version_id: str = Query(min_length=1),
        publish: bool = Query(default=True),
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.create_scoring_profile_version,
            actor=actor,
            profile_id=profile_id,
            framework_version_id=framework_version_id,
            weights=payload.weights,
            normalisation=payload.normalisation,
            fail_above_milli=payload.fail_above_milli,
            critical_limit=payload.critical_limit,
            major_limit=payload.major_limit,
            version_note=payload.version_note,
            publish=publish,
        )

    # ── Evaluations: parameterised ─────────────────────────────────────────
    @router.get("/api/v1/quality/evaluations/{evaluation_id}")
    def read_evaluation(
        evaluation_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.get_evaluation(session, actor=actor, evaluation_id=evaluation_id)

    @router.patch("/api/v1/quality/evaluations/{evaluation_id}")
    def update_evaluation(
        evaluation_id: str,
        payload: QualityEvaluationUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.update_evaluation,
            actor=actor,
            evaluation_id=evaluation_id,
            expected_version=payload.expected_version,
            evaluation_unit=payload.evaluation_unit,
            segments_evaluated=payload.segments_evaluated,
            words_evaluated=payload.words_evaluated,
        )

    @router.get("/api/v1/quality/evaluations/{evaluation_id}/events")
    def read_evaluation_events(
        evaluation_id: str,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return quality_service.list_evaluation_events(
            session, actor=actor, evaluation_id=evaluation_id
        )

    @router.post("/api/v1/quality/evaluations/{evaluation_id}/findings", status_code=201)
    def create_finding(
        evaluation_id: str,
        payload: QualityFindingCreateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.add_finding,
            actor=actor,
            evaluation_id=evaluation_id,
            segment_id=payload.segment_id,
            category=payload.category,
            severity=payload.severity,
            explanation=payload.explanation,
            subcategory=payload.subcategory,
            internal_note=payload.internal_note,
            expected_version=payload.expected_version,
        )

    @router.patch("/api/v1/quality/evaluations/{evaluation_id}/findings/{finding_id}")
    def patch_finding(
        evaluation_id: str,
        finding_id: str,
        payload: QualityFindingUpdateRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.update_finding,
            actor=actor,
            evaluation_id=evaluation_id,
            finding_id=finding_id,
            expected_version=payload.expected_version,
            category=payload.category,
            severity=payload.severity,
            subcategory=payload.subcategory,
            explanation=payload.explanation,
            internal_note=payload.internal_note,
        )

    @router.post("/api/v1/quality/evaluations/{evaluation_id}/findings/{finding_id}/resolve")
    def resolve_finding(
        evaluation_id: str,
        finding_id: str,
        payload: QualityFindingResolveRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.resolve_finding,
            actor=actor,
            evaluation_id=evaluation_id,
            finding_id=finding_id,
            resolution=payload.resolution,
            expected_version=payload.expected_version,
            resolution_note=payload.resolution_note,
        )

    @router.post("/api/v1/quality/evaluations/{evaluation_id}/submit")
    def submit_evaluation(
        evaluation_id: str,
        payload: QualityEvaluationTransitionRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.submit_evaluation,
            actor=actor,
            evaluation_id=evaluation_id,
            expected_version=payload.expected_version,
            reason=payload.reason,
        )

    @router.post("/api/v1/quality/evaluations/{evaluation_id}/lock")
    def lock_evaluation(
        evaluation_id: str,
        payload: QualityEvaluationTransitionRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.lock_evaluation,
            actor=actor,
            evaluation_id=evaluation_id,
            expected_version=payload.expected_version,
            reason=payload.reason,
        )

    @router.post("/api/v1/quality/evaluations/{evaluation_id}/reopen")
    def reopen_evaluation(
        evaluation_id: str,
        payload: QualityEvaluationTransitionRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.reopen_evaluation,
            actor=actor,
            evaluation_id=evaluation_id,
            expected_version=payload.expected_version,
            reason=payload.reason,
        )

    # ── Calibration: parameterised ─────────────────────────────────────────
    @router.post("/api/v1/quality/calibration-exercises/{exercise_id}/submit")
    def submit_calibration(
        exercise_id: str,
        payload: QualityCalibrationSubmitRequest,
        session: Session = DB_DEPENDENCY,
        actor: ActorContext = ACTOR_DEPENDENCY,
    ) -> dict[str, Any]:
        return _execute(
            session,
            quality_service.submit_calibration,
            actor=actor,
            exercise_id=exercise_id,
            evaluation_id=payload.evaluation_id,
        )

    return router
