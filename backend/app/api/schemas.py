"""Pydantic v2 request contracts for the TMU CAT Studio Enterprise API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class UpdateProfileRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    job_title: str | None = Field(default=None, max_length=128)
    locale_preference: str | None = Field(default=None, max_length=32)
    editor_preferences: dict[str, Any] | None = None
    current_password: str | None = Field(default=None, max_length=255)
    new_password: str | None = Field(default=None, min_length=8, max_length=255)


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


class SegmentReviewActionRequest(BaseModel):
    action: str = Field(min_length=2, max_length=32)  # approve | return_for_correction | lock | unlock
    note: str = Field(default="", max_length=1000)


class CreateSegmentCommentRequest(BaseModel):
    comment_kind: str = Field(default="comment", max_length=32)
    body: str = Field(min_length=1, max_length=2000)


class ResolveSegmentCommentRequest(BaseModel):
    resolved: bool = True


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
    password: str = Field(min_length=8, max_length=255)


class AdminUpdateUserRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    role: str | None = Field(default=None, max_length=32)
    job_title: str | None = Field(default=None, max_length=128)
    is_active: bool | None = None
    reset_password: str | None = Field(default=None, min_length=8, max_length=255)
