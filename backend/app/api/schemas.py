"""Pydantic v2 request contracts for the TMU CAT Studio Enterprise API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, StrictStr


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: StrictStr = Field(max_length=4096)
    new_password: StrictStr = Field(max_length=4096)


class PasswordResetRequestPayload(BaseModel):
    email: StrictStr = Field(max_length=320)


class PasswordResetConfirmPayload(BaseModel):
    token: StrictStr = Field(max_length=512)
    new_password: StrictStr = Field(max_length=4096)


class LoginMfaCompleteRequest(BaseModel):
    challenge_token: StrictStr = Field(min_length=1, max_length=512)
    code: StrictStr = Field(min_length=1, max_length=64)


class MfaStepUpChallengeRequest(BaseModel):
    current_password: StrictStr | None = Field(default=None, max_length=4096)
    code: StrictStr | None = Field(default=None, max_length=64)
    scope: StrictStr | None = Field(default=None, max_length=256)


class MfaEnrollmentStartRequest(BaseModel):
    step_up_token: StrictStr | None = Field(default=None, max_length=512)
    challenge_token: StrictStr | None = Field(default=None, max_length=512)


class MfaEnrollmentConfirmRequest(BaseModel):
    code: StrictStr = Field(min_length=1, max_length=64)
    step_up_token: StrictStr | None = Field(default=None, max_length=512)
    challenge_token: StrictStr | None = Field(default=None, max_length=512)


class MfaStepUpActionRequest(BaseModel):
    step_up_token: StrictStr | None = Field(default=None, max_length=512)


class AdminUpdateOrgMfaPolicyRequest(BaseModel):
    require_mfa_roles: list[StrictStr] = Field(default_factory=list, max_length=16)
    step_up_token: StrictStr | None = Field(default=None, max_length=512)


class AdminResetUserMfaRequest(BaseModel):
    reason: StrictStr = Field(min_length=1, max_length=500)
    step_up_token: StrictStr | None = Field(default=None, max_length=512)


class UpdateProfileRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    job_title: str | None = Field(default=None, max_length=128)
    locale_preference: str | None = Field(default=None, max_length=32)
    editor_preferences: dict[str, Any] | None = None
    current_password: StrictStr | None = Field(default=None, max_length=4096)
    new_password: StrictStr | None = Field(default=None, max_length=4096)


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=2000)
    client_name: str = Field(default="", max_length=255)
    domain: str = Field(default="general", max_length=128)
    source_locale: str = Field(min_length=2, max_length=32)
    target_locale: str = Field(min_length=2, max_length=32)
    project_manager_id: str | None = None
    default_translator_id: str | None = None
    default_reviewer_id: str | None = None
    due_at: str | None = None
    qa_settings: dict[str, Any] | None = None
    create_default_resources: bool = True
    primary_tm_id: str | None = None
    primary_termbase_id: str | None = None


class UpdateProjectRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    client_name: str | None = Field(default=None, max_length=255)
    domain: str | None = Field(default=None, max_length=128)
    status: str | None = Field(default=None, max_length=32)
    project_manager_id: str | None = None
    default_translator_id: str | None = None
    default_reviewer_id: str | None = None
    due_at: str | None = None
    primary_tm_id: str | None = None
    primary_termbase_id: str | None = None
    qa_settings: dict[str, Any] | None = None


class UpdateDocumentRequest(BaseModel):
    assigned_translator_id: str | None = None
    assigned_reviewer_id: str | None = None
    due_at: str | None = None
    workflow_status: str | None = Field(default=None, max_length=32)


class DocumentWorkflowTransitionRequest(BaseModel):
    target_workflow_status: str = Field(min_length=2, max_length=32)
    note: str = Field(default="", max_length=1000)


class SaveSegmentTargetRequest(BaseModel):
    target_text: str = Field(default="")
    status: str = Field(default="draft")
    based_on_revision_no: int = Field(ge=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    origin: str = Field(default="human")
    comment: str = Field(default="", max_length=1000)
    propagate_repetitions: bool = False
    track_changes: bool = False


class SegmentReviewActionRequest(BaseModel):
    action: str = Field(min_length=2, max_length=32)  # approve | return_for_correction | lock | unlock
    note: str = Field(default="", max_length=1000)


class CreateSegmentCommentRequest(BaseModel):
    comment_kind: str = Field(default="comment", max_length=32)
    body: str = Field(min_length=1, max_length=2000)
    parent_comment_id: str | None = Field(default=None, max_length=64)
    mentioned_user_ids: list[str] | None = None


class ResolveSegmentCommentRequest(BaseModel):
    resolved: bool = True
    cascade_replies: bool = True


class ProposeTrackedChangesRequest(BaseModel):
    target_text: str = Field(default="")
    based_on_revision_no: int = Field(ge=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    comment: str = Field(default="", max_length=1000)


class TrackedChangeDecisionRequest(BaseModel):
    decision: str = Field(min_length=4, max_length=16)  # accept | reject
    based_on_revision_no: int = Field(ge=0)
    note: str = Field(default="", max_length=1000)


class RestoreSegmentRevisionRequest(BaseModel):
    based_on_revision_no: int = Field(ge=0)
    reason: str = Field(default="", max_length=1000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class DocumentReviewDecisionRequest(BaseModel):
    decision: str = Field(min_length=4, max_length=32)  # approved | rejected | returned_for_revision
    reason: str = Field(default="", max_length=2000)
    mark_confirmed_as_reviewed: bool = False


class OverrideQaFindingRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ExportDocxRequest(BaseModel):
    require_all_confirmed: bool = False
    notes: str = Field(default="", max_length=1000)


class CreateTmRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=1000)
    source_locale: str = Field(min_length=2, max_length=32)
    target_locale: str = Field(min_length=2, max_length=32)
    is_writable: bool = True


class UpdateTmRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=1000)
    is_writable: bool | None = None


class UpsertTmEntryRequest(BaseModel):
    source_text: str = Field(min_length=1, max_length=4000)
    target_text: str = Field(min_length=1, max_length=4000)
    status: str = Field(default="approved", max_length=32)


class CreateTermbaseRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=1000)


class UpdateTermbaseRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=1000)


class TermItemInput(BaseModel):
    locale: str = Field(min_length=2, max_length=32)
    term_text: str = Field(min_length=1, max_length=512)
    status: str = Field(default="preferred")
    part_of_speech: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=500)


class CreateConceptRequest(BaseModel):
    domain: str = Field(default="", max_length=128)
    definition: str = Field(default="", max_length=2000)
    terms: list[TermItemInput] = Field(min_length=1)


class AdminCreateUserRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    display_name: str = Field(min_length=1, max_length=255)
    role: str = Field(default="translator", max_length=32)
    job_title: str = Field(default="", max_length=128)
    password: StrictStr = Field(max_length=4096)


class AdminUpdateUserRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    role: str | None = Field(default=None, max_length=32)
    job_title: str | None = Field(default=None, max_length=128)
    is_active: bool | None = None
    reset_password: StrictStr | None = Field(default=None, max_length=4096)


class AdminRevokeUserSessionsRequest(BaseModel):
    reason: str = Field(default="", max_length=240)


class TmBindingItemInput(BaseModel):
    tm_id: str = Field(min_length=1, max_length=64)
    priority: int = Field(default=1, ge=1, le=50)
    is_writable: bool = False
    penalty: int = Field(default=0, ge=0, le=30)


class TermbaseBindingItemInput(BaseModel):
    termbase_id: str = Field(min_length=1, max_length=64)
    priority: int = Field(default=1, ge=1, le=50)


class UpdateProjectResourcesRequest(BaseModel):
    tm_bindings: list[TmBindingItemInput] | None = None
    termbase_bindings: list[TermbaseBindingItemInput] | None = None


class PretranslateDocumentRequest(BaseModel):
    min_score: int = Field(default=100, ge=50, le=101)
    confirm_exact: bool = False
    overwrite_drafts: bool = False
    propagate_repetitions: bool = True


class DocumentFindReplaceRequest(BaseModel):
    find_text: str = Field(min_length=1, max_length=500)
    replace_text: str = Field(default="", max_length=500)
    search_in: str = Field(default="target", max_length=16)
    match_case: bool = False
    whole_word: bool = False
    segment_ids: list[str] | None = None
    preview_only: bool = False
    keep_confirmed: bool = False


class QuickAddProjectTermRequest(BaseModel):
    source_term: str = Field(min_length=1, max_length=512)
    target_term: str = Field(min_length=1, max_length=512)
    target_status: str = Field(default="preferred", max_length=32)
    domain: str = Field(default="", max_length=128)
    definition: str = Field(default="", max_length=1000)
    part_of_speech: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=500)
    termbase_id: str | None = None


class RequestVisualPreviewRequest(BaseModel):
    mode: str = Field(default="target", min_length=4, max_length=16)
    dpi: int | None = Field(default=None, ge=72, le=200)
    force_refresh: bool = False


class ReprocessPdfOcrRequest(BaseModel):
    mode: str = Field(default="ocr", min_length=3, max_length=16)
    pages: list[int] | None = Field(default=None, max_length=200)
    ocr_languages: list[str] | None = Field(default=None, max_length=8)
    dpi: int | None = Field(default=None, ge=72, le=300)
    carry_over_translations: bool = True
    idempotency_key: str | None = Field(default=None, max_length=128)


class MtTranslateSegmentRequest(BaseModel):
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=128)


class MtBatchTranslateRequest(BaseModel):
    segment_ids: list[str] | None = Field(default=None, max_length=5000)
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=128)
    mode: str = Field(default="suggest", max_length=16)  # suggest | apply_drafts
    overwrite_drafts: bool = False
    limit: int | None = Field(default=None, ge=1, le=10_000)


class ProjectMtConfigRequest(BaseModel):
    provider_id: str | None = Field(default=None, max_length=64)
    model_id: str | None = Field(default=None, max_length=128)
    enabled: bool = True



# ── Phase 17: enterprise workflow orchestration ─────────────────────────────


class WorkflowStageDefinitionPayload(BaseModel):
    """One stage of a workflow template. Mirrors `app.domain.workflow_definition.StageDefinition`."""

    stage_key: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    stage_type: str = Field(default="custom", max_length=24)
    sequence: int = Field(default=1, ge=1, le=50)
    responsible_roles: list[str] = Field(default_factory=list, max_length=8)
    predecessor_keys: list[str] = Field(default_factory=list, max_length=50)
    completion_criteria: str = Field(default="manual", max_length=32)
    is_mandatory: bool = True
    allow_skip: bool = False
    skip_authorized_roles: list[str] = Field(default_factory=list, max_length=8)
    sla_target_minutes: int | None = Field(default=None, ge=1, le=525_600)
    sla_warning_pct: int = Field(default=75, ge=1, le=99)
    rework_target_key: str | None = Field(default=None, max_length=64)
    instructions: str = Field(default="", max_length=2000)


class WorkflowTemplateCreateRequest(BaseModel):
    template_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    is_default: bool = False
    stages: list[WorkflowStageDefinitionPayload] | None = None
    use_starter_template: bool = False
    change_note: str = Field(default="", max_length=2000)
    publish: bool = False


class WorkflowTemplateUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    is_default: bool | None = None


class WorkflowTemplateStateRequest(BaseModel):
    archived: bool
    reason: str = Field(default="", max_length=1000)


class WorkflowTemplateDuplicateRequest(BaseModel):
    template_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)


class WorkflowVersionCreateRequest(BaseModel):
    stages: list[WorkflowStageDefinitionPayload] | None = None
    change_note: str = Field(default="", max_length=2000)
    clone_from_version_id: str | None = Field(default=None, max_length=36)
    publish: bool = False


class WorkflowVersionUpdateRequest(BaseModel):
    stages: list[WorkflowStageDefinitionPayload] | None = None
    change_note: str | None = Field(default=None, max_length=2000)


class WorkflowPublishRequest(BaseModel):
    change_note: str = Field(default="", max_length=2000)


class WorkflowProjectConfigRequest(BaseModel):
    template_version_id: str = Field(min_length=36, max_length=36)
    start: bool = True
    reason: str = Field(default="", max_length=2000)


class WorkflowTransitionRequest(BaseModel):
    action: str = Field(min_length=3, max_length=24)
    expected_revision: int = Field(ge=1)
    reason: str = Field(default="", max_length=2000)
    target_stage_key: str | None = Field(default=None, max_length=64)
    override_separation_of_duties: bool = False
    override_reason: str | None = Field(default=None, max_length=2000)
    due_at: str | None = Field(default=None, max_length=64)


class WorkflowAssignmentRequest(BaseModel):
    """Stage assignment mutation.

    ``expected_revision`` is mandatory: assignment changes the workflow, so it is guarded by the same
    optimistic-concurrency contract as a transition. Omitting it is a request error (422), not an
    unguarded write.
    """

    assignee_id: str | None = Field(default=None, max_length=36)
    stage_key: str | None = Field(default=None, max_length=64)
    reason: str = Field(default="", max_length=2000)
    expected_revision: int = Field(ge=1)
    override_separation_of_duties: bool = False


class WorkflowSlaPolicyCreateRequest(BaseModel):
    policy_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    target_minutes: int = Field(ge=1, le=525_600)
    warning_threshold_pct: int = Field(default=75, ge=1, le=99)
    description: str = Field(default="", max_length=2000)


class WorkflowSlaPolicyUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    target_minutes: int | None = Field(default=None, ge=1, le=525_600)
    warning_threshold_pct: int | None = Field(default=None, ge=1, le=99)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


# ══════════════════════════════════════════════════════════════════════════════
# Phase 18 — business calendars, SLA escalation governance, worker operations
# ══════════════════════════════════════════════════════════════════════════════


class BusinessCalendarIntervalPayload(BaseModel):
    """One working window, expressed in *local* minutes of the calendar's timezone."""

    # Deliberately not length-constrained to "HH:MM": a malformed value must reach the calendar
    # validator so the operator gets a BUSINESS_CALENDAR_INVALID diagnostic instead of a generic
    # pydantic body error.
    start: str = Field(default="", max_length=8, description="HH:MM local time, e.g. 09:00")
    end: str = Field(default="", max_length=8, description="HH:MM local time, e.g. 17:30")


class BusinessCalendarWeekdayPayload(BaseModel):
    intervals: list[BusinessCalendarIntervalPayload] = Field(default_factory=list)


class BusinessCalendarExceptionPayload(BaseModel):
    date: str = Field(default="", max_length=32, description="YYYY-MM-DD local date")
    intervals: list[BusinessCalendarIntervalPayload] = Field(default_factory=list)
    name: str = Field(default="", max_length=120)
    is_working: bool = Field(
        default=True,
        description=(
            "true = a working-day exception with the given intervals (an empty list means "
            "closed); false = an explicitly non-working day."
        ),
    )


class BusinessCalendarDefinitionPayload(BaseModel):
    """A calendar version's full definition (weekday hours + holidays + exceptions)."""

    timezone: str = Field(min_length=1, max_length=64, description="IANA timezone, e.g. Asia/Kabul")
    weekdays: dict[str, BusinessCalendarWeekdayPayload] = Field(
        default_factory=dict,
        description="Map of 'mon'..'sun' to its working intervals.",
    )
    holidays: list[str] = Field(default_factory=list, description="YYYY-MM-DD dates")
    exceptions: list[BusinessCalendarExceptionPayload] = Field(default_factory=list)


class BusinessCalendarCreateRequest(BaseModel):
    calendar_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    definition: BusinessCalendarDefinitionPayload | None = None
    publish: bool = False
    make_default: bool = False
    use_reference_calendar: bool = False
    change_note: str = Field(default="", max_length=2000)


class BusinessCalendarUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=4000)
    expected_revision: int | None = Field(default=None, ge=1)


class BusinessCalendarVersionCreateRequest(BaseModel):
    definition: BusinessCalendarDefinitionPayload | None = None
    change_note: str = Field(default="", max_length=2000)
    publish: bool = False


class BusinessCalendarVersionUpdateRequest(BaseModel):
    definition: BusinessCalendarDefinitionPayload | None = None
    change_note: str | None = Field(default=None, max_length=2000)


class BusinessCalendarStateRequest(BaseModel):
    state: str = Field(pattern="^(active|archived)$")
    reason: str = Field(default="", max_length=2000)


class BusinessCalendarDuplicateRequest(BaseModel):
    calendar_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)


class BusinessCalendarAssignmentRequest(BaseModel):
    template_id: str = Field(min_length=1, max_length=64)
    calendar_version_id: str | None = Field(default=None, max_length=64)
    reason: str = Field(default="", max_length=2000)


class BusinessCalendarAssignmentClearRequest(BaseModel):
    template_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=10, max_length=2000)


class EscalationRulePayload(BaseModel):
    trigger: str = Field(min_length=1, max_length=32)
    level: int = Field(ge=1, le=10)
    severity: str = Field(default="warning", min_length=1, max_length=16)
    recipient_strategy: str = Field(min_length=1, max_length=32)
    offset_minutes: int = Field(default=0, ge=0, le=525_600)
    roles: list[str] = Field(default_factory=list)
    user_ids: list[str] = Field(default_factory=list)
    is_active: bool = True
    label: str = Field(default="", max_length=120)


class EscalationPolicyDefinitionPayload(BaseModel):
    rules: list[EscalationRulePayload] = Field(default_factory=list)
    notes: str = Field(default="", max_length=4000)


class EscalationPolicyCreateRequest(BaseModel):
    policy_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    definition: EscalationPolicyDefinitionPayload | None = None
    publish: bool = False
    make_default: bool = False
    use_reference_policy: bool = False
    change_note: str = Field(default="", max_length=2000)


class EscalationPolicyVersionCreateRequest(BaseModel):
    definition: EscalationPolicyDefinitionPayload | None = None
    change_note: str = Field(default="", max_length=2000)
    publish: bool = False


class EscalationPolicyStateRequest(BaseModel):
    state: str = Field(pattern="^(active|archived)$")
    reason: str = Field(default="", max_length=2000)


class EscalationAcknowledgementRequest(BaseModel):
    note: str = Field(default="", max_length=2000)


class EscalationResolutionRequest(BaseModel):
    note: str = Field(min_length=3, max_length=2000)


class SlaDeadlineRecalculationRequest(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)
    calendar_version_id: str | None = Field(default=None, max_length=64)


# ══════════════════════════════════════════════════════════════════════════════
# Phase 19 — notification delivery preferences and operations
# ══════════════════════════════════════════════════════════════════════════════


class NotificationPreferencesUpdateRequest(BaseModel):
    """Sparse preference update: only the fields present are changed.

    ``category_overrides`` is a mapping of category key to a partial set of channel booleans, e.g.
    ``{"sla_warning": {"email": false}}``. Mandatory categories are refused by the service layer.
    """

    in_app_enabled: bool | None = None
    email_enabled: bool | None = None
    email_frequency: str | None = Field(default=None, max_length=16)
    digest_window_seconds: int | None = Field(default=None, ge=900, le=604800)
    category_overrides: dict[str, dict[str, bool]] | None = None
    reason: str = Field(default="", max_length=500)


class NotificationDeliveryRetryRequest(BaseModel):
    """Administrative re-queue of a failed delivery. A written reason is mandatory."""

    reason: str = Field(min_length=4, max_length=500)


class NotificationDeliveryResolveRequest(BaseModel):
    """Administrative resolution of a delivery whose acceptance could not be confirmed.

    ``confirm_delivered`` records that the message did arrive (no send happens); ``requeue`` accepts
    the documented duplicate risk explicitly. Both require a written reason and are audited.
    """

    resolution: str = Field(min_length=4, max_length=32)
    reason: str = Field(min_length=4, max_length=500)


class SchedulingScheduleCreateRequest(BaseModel):
    """Administrator request to create an operations schedule.

    The cadence is validated by ``app.domain.scheduling`` rather than by field constraints alone,
    because the combination (cadence + timezone + interval + daily time + weekdays) is what has to be
    coherent. A malformed combination is a 422, never a silent default.
    """

    schedule_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=8, max_length=500)
    description: str = Field(default="", max_length=2000)
    cadence: str = Field(default="interval", max_length=16)
    timezone: str = Field(default="UTC", max_length=64)
    interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    daily_at: str | None = Field(default=None, max_length=8)
    weekdays: list[int] | None = None
    enabled: bool = True
    catch_up_policy: str = Field(default="skip", max_length=16)
    grace_seconds: int = Field(default=300, ge=0, le=86400)
    max_catchup_hours: int = Field(default=24, ge=0, le=720)
    max_attempts: int | None = Field(default=None, ge=1, le=50)
    retry_base_seconds: int | None = Field(default=None, ge=1)
    retry_max_seconds: int | None = Field(default=None, ge=1)
    cycle_batch_size: int = Field(default=100, ge=1, le=1000)


class SchedulingScheduleUpdateRequest(BaseModel):
    """Administrator change to a schedule. Every change is audited with before/after values."""

    reason: str = Field(min_length=8, max_length=500)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    cadence: str | None = Field(default=None, max_length=16)
    timezone: str | None = Field(default=None, max_length=64)
    interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    daily_at: str | None = Field(default=None, max_length=8)
    weekdays: list[int] | None = None
    enabled: bool | None = None
    catch_up_policy: str | None = Field(default=None, max_length=16)
    grace_seconds: int | None = Field(default=None, ge=0, le=86400)
    max_catchup_hours: int | None = Field(default=None, ge=0, le=720)
    max_attempts: int | None = Field(default=None, ge=1, le=50)
    retry_base_seconds: int | None = Field(default=None, ge=1)
    retry_max_seconds: int | None = Field(default=None, ge=1)
    cycle_batch_size: int | None = Field(default=None, ge=1, le=1000)


class SchedulingExecutionRetryRequest(BaseModel):
    """Administrator retry of a failed window. The window keeps its identity; nothing is duplicated."""

    reason: str = Field(min_length=8, max_length=500)


# ══════════════════════════════════════════════════════════════════════════════
# Phase 21 — enterprise linguistic quality management (MQM)
# ══════════════════════════════════════════════════════════════════════════════
class QualityFrameworkCreateRequest(BaseModel):
    """Create an organisation quality framework. Admins/PMs only; audited."""

    framework_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)


class QualityFrameworkVersionCreateRequest(BaseModel):
    """Publish the next version of a taxonomy.

    ``categories`` is optional: omitting it publishes the starter taxonomy (base categories plus their
    starter subcategories). Supplying it lets the organisation refine labels/subcategories and add custom
    domain categories, while the base categories always remain — analytics key off stable identifiers.
    """

    categories: list[dict[str, Any]] | None = None
    version_note: str = Field(default="", max_length=2000)


class QualityScoringProfileCreateRequest(BaseModel):
    """Create an organisation scoring profile container."""

    profile_key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    framework_id: str | None = Field(default=None, max_length=36)


class QualityScoringProfileVersionCreateRequest(BaseModel):
    """Publish the next version of a scoring policy.

    ``weights`` is ``{category: {critical: int, major: int, minor: int, neutral: int}}``. Omitted
    severities fall back to the starter defaults; omitted categories are refused rather than silently
    scored as zero.
    """

    weights: dict[str, dict[str, int]] | None = None
    normalisation: str = Field(default="per_1000_words", max_length=32)
    fail_above_milli: int | None = Field(default=None, ge=0, le=1_000_000_000)
    critical_limit: int | None = Field(default=None, ge=0, le=100000)
    major_limit: int | None = Field(default=None, ge=0, le=100000)
    version_note: str = Field(default="", max_length=2000)


class QualityEvaluationCreateRequest(BaseModel):
    """Start (or return the existing) evaluation by the calling reviewer."""

    framework_version_id: str | None = Field(default=None, max_length=36)
    scoring_profile_version_id: str | None = Field(default=None, max_length=36)
    evaluation_unit: str = Field(default="document", max_length=16)


class QualityEvaluationUpdateRequest(BaseModel):
    """Update the unit counts of an editable evaluation.

    ``expected_version`` is the optimistic-concurrency token: a client that has not seen the latest
    revision must not silently overwrite a concurrent edit.
    """

    expected_version: int = Field(ge=1)
    evaluation_unit: str | None = Field(default=None, max_length=16)
    segments_evaluated: int | None = Field(default=None, ge=0, le=1_000_000)
    words_evaluated: int | None = Field(default=None, ge=0, le=100_000_000)


class QualityFindingCreateRequest(BaseModel):
    """Record one MQM finding against a segment, with preserved evidence taken server-side."""

    segment_id: str = Field(min_length=1, max_length=36)
    category: str = Field(min_length=1, max_length=48)
    severity: str = Field(min_length=1, max_length=16)
    subcategory: str | None = Field(default=None, max_length=48)
    explanation: str = Field(min_length=4, max_length=4000)
    internal_note: str = Field(default="", max_length=4000)
    expected_version: int = Field(ge=1)


class QualityFindingUpdateRequest(BaseModel):
    """Edit a finding owned by the calling reviewer (editable states only)."""

    expected_version: int = Field(ge=1)
    category: str | None = Field(default=None, max_length=48)
    severity: str | None = Field(default=None, max_length=16)
    subcategory: str | None = Field(default=None, max_length=48)
    explanation: str | None = Field(default=None, min_length=4, max_length=4000)
    internal_note: str | None = Field(default=None, max_length=4000)


class QualityFindingResolveRequest(BaseModel):
    """Resolve, accept, reject or withdraw a finding. A reason is required for anything but 'resolved'."""

    expected_version: int = Field(ge=1)
    resolution: str = Field(min_length=1, max_length=16)
    resolution_note: str = Field(default="", max_length=2000)


class QualityEvaluationTransitionRequest(BaseModel):
    """Submit / lock / reopen an evaluation. Reopen always requires a real reason."""

    expected_version: int = Field(ge=1)
    reason: str = Field(default="", max_length=2000)


class QualityAdjudicationRequest(BaseModel):
    """Adjudicate a disagreement, appeal or calibration mismatch between two evaluations."""

    evaluation_a_id: str = Field(min_length=1, max_length=36)
    evaluation_b_id: str = Field(min_length=1, max_length=36)
    trigger: str = Field(default="disagreement", max_length=16)
    decision: str = Field(min_length=1, max_length=16)
    reason: str = Field(min_length=8, max_length=2000)
    lock_final: bool = True


class QualityCalibrationExerciseCreateRequest(BaseModel):
    """Open a calibration round over one document for a set of reviewers."""

    document_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=200)
    instructions: str = Field(default="", max_length=4000)
    framework_version_id: str | None = Field(default=None, max_length=36)
    scoring_profile_version_id: str | None = Field(default=None, max_length=36)
    reference_evaluation_id: str | None = Field(default=None, max_length=36)
    participant_ids: list[str] = Field(default_factory=list)


class QualityCalibrationSubmitRequest(BaseModel):
    """Submit an evaluation into an open calibration round."""

    evaluation_id: str = Field(min_length=1, max_length=36)
