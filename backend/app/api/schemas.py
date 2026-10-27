"""Pydantic v2 request and response contracts for the TMU CAT API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=2000)
    source_locale: str = Field(min_length=2, max_length=32)
    target_locale: str = Field(min_length=2, max_length=32)
    create_default_resources: bool = True
    primary_tm_id: str | None = None
    primary_termbase_id: str | None = None


class SaveSegmentTargetRequest(BaseModel):
    target_text: str = Field(default="")
    status: str = Field(default="draft")
    based_on_revision_no: int = Field(ge=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    origin: str = Field(default="human")
    comment: str = Field(default="", max_length=1000)
    propagate_repetitions: bool = False


class OverrideQaFindingRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ExportDocxRequest(BaseModel):
    require_all_confirmed: bool = False


class CreateTmRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=1000)
    source_locale: str = Field(min_length=2, max_length=32)
    target_locale: str = Field(min_length=2, max_length=32)
    is_writable: bool = True


class CreateTermbaseRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=1000)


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
