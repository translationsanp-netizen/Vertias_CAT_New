"""Structured processing stages, diagnostic error codes, and domain exceptions.

Implements Report §8.3 ("Skeleton Preview Unavailable" diagnostic discipline) and
Report §24.2 (actionable user messages + structured operator diagnostics without
leaking confidential document contents).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ProcessingStage(StrEnum):
    UPLOAD_STREAM = "upload_stream"
    QUARANTINE_HASH = "quarantine_hash"
    ARTIFACT_VERIFY = "artifact_verify"
    FORMAT_DETECT = "format_detect"
    ARCHIVE_SAFETY_CHECK = "archive_safety_check"
    OPC_PACKAGE_INVENTORY = "opc_package_inventory"
    XML_PARSE = "xml_parse"
    SEGMENT_EXTRACT = "segment_extract"
    PERSIST_MODEL = "persist_model"
    QA_GATE = "qa_gate"
    RECONSTRUCT_DOCUMENT = "reconstruct_document"
    PACKAGE_VALIDATE = "package_validate"
    INTERCHANGE_PARSE = "interchange_parse"
    DELIVERY_PACKAGE = "delivery_package"
    VISUAL_RENDER_QUEUED = "visual_render_queued"
    VISUAL_RENDER_RECONSTRUCT = "visual_render_reconstruct"
    VISUAL_RENDER_SIDECAR = "visual_render_sidecar"
    VISUAL_RENDER_PERSIST = "visual_render_persist"
    PDF_SAFETY_CHECK = "pdf_safety_check"
    PDF_PAGE_INVENTORY = "pdf_page_inventory"
    PDF_NATIVE_EXTRACT = "pdf_native_extract"
    PDF_OCR_EXTRACT = "pdf_ocr_extract"
    PDF_HYBRID_SELECT = "pdf_hybrid_select"
    PDF_PAGE_RENDER = "pdf_page_render"
    MT_PROVIDER_CALL = "mt_provider_call"
    COMPLETED = "completed"


class DiagnosticErrorCode(StrEnum):
    UPLOAD_EMPTY_FILE = "UPLOAD_EMPTY_FILE"
    UPLOAD_TOO_LARGE = "UPLOAD_TOO_LARGE"
    ARTIFACT_MISSING = "ARTIFACT_MISSING"
    ARTIFACT_NOT_FOUND = "ARTIFACT_NOT_FOUND"
    ARTIFACT_HASH_MISMATCH = "ARTIFACT_HASH_MISMATCH"
    INTERNAL_UNEXPECTED = "INTERNAL_UNEXPECTED"
    MACRO_FORMAT_DISALLOWED = "MACRO_FORMAT_DISALLOWED"
    LEGACY_BINARY_DOC_UNSUPPORTED = "LEGACY_BINARY_DOC_UNSUPPORTED"
    UNSUPPORTED_FORMAT_V1 = "UNSUPPORTED_FORMAT_V1"
    EXTENSION_SIGNATURE_MISMATCH = "EXTENSION_SIGNATURE_MISMATCH"
    ARCHIVE_CORRUPT_ZIP = "ARCHIVE_CORRUPT_ZIP"
    ARCHIVE_TOO_MANY_ENTRIES = "ARCHIVE_TOO_MANY_ENTRIES"
    ARCHIVE_EXPANDED_SIZE_EXCEEDED = "ARCHIVE_EXPANDED_SIZE_EXCEEDED"
    ARCHIVE_COMPRESSION_RATIO_EXCEEDED = "ARCHIVE_COMPRESSION_RATIO_EXCEEDED"
    ARCHIVE_PATH_TRAVERSAL = "ARCHIVE_PATH_TRAVERSAL"
    ARCHIVE_SYMLINK_DISALLOWED = "ARCHIVE_SYMLINK_DISALLOWED"
    ARCHIVE_NESTED_ARCHIVE_DISALLOWED = "ARCHIVE_NESTED_ARCHIVE_DISALLOWED"
    DOCX_MISSING_REQUIRED_PART = "DOCX_MISSING_REQUIRED_PART"
    PACKAGE_MISSING_REQUIRED_PART = "PACKAGE_MISSING_REQUIRED_PART"
    XML_MALFORMED = "XML_MALFORMED"
    XML_ENTITY_OR_DTD_DISALLOWED = "XML_ENTITY_OR_DTD_DISALLOWED"
    XML_PART_TOO_LARGE = "XML_PART_TOO_LARGE"
    XML_DEPTH_EXCEEDED = "XML_DEPTH_EXCEEDED"
    HTML_MALFORMED = "HTML_MALFORMED"
    JSON_MALFORMED = "JSON_MALFORMED"
    TEXT_ENCODING_INVALID = "TEXT_ENCODING_INVALID"
    DOCX_NO_TRANSLATABLE_CONTENT = "DOCX_NO_TRANSLATABLE_CONTENT"
    DOCUMENT_NO_TRANSLATABLE_CONTENT = "DOCUMENT_NO_TRANSLATABLE_CONTENT"
    TAG_SYNTAX_INVALID = "TAG_SYNTAX_INVALID"
    CONFIRM_BLOCKED_BY_QA = "CONFIRM_BLOCKED_BY_QA"
    EXPORT_BLOCKED_BY_QA = "EXPORT_BLOCKED_BY_QA"
    EXPORT_RECONSTRUCTION_FAILED = "EXPORT_RECONSTRUCTION_FAILED"
    EXPORT_PACKAGE_VALIDATION_FAILED = "EXPORT_PACKAGE_VALIDATION_FAILED"
    CONCURRENCY_REVISION_CONFLICT = "CONCURRENCY_REVISION_CONFLICT"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    AUTHORIZATION_DENIED = "AUTHORIZATION_DENIED"
    PASSWORD_POLICY_VIOLATION = "PASSWORD_POLICY_VIOLATION"
    PASSWORD_RESET_INVALID = "PASSWORD_RESET_INVALID"
    PASSWORD_RESET_DELIVERY_UNAVAILABLE = "PASSWORD_RESET_DELIVERY_UNAVAILABLE"
    MFA_CHALLENGE_REQUIRED = "MFA_CHALLENGE_REQUIRED"
    MFA_ENROLLMENT_REQUIRED = "MFA_ENROLLMENT_REQUIRED"
    MFA_STEP_UP_REQUIRED = "MFA_STEP_UP_REQUIRED"
    MFA_CODE_INVALID = "MFA_CODE_INVALID"
    MFA_CHALLENGE_INVALID = "MFA_CHALLENGE_INVALID"
    MFA_POLICY_VIOLATION = "MFA_POLICY_VIOLATION"
    MFA_UNAVAILABLE = "MFA_UNAVAILABLE"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    INTERCHANGE_INVALID_FORMAT = "INTERCHANGE_INVALID_FORMAT"
    DELIVERY_DOCUMENT_NOT_APPROVED = "DELIVERY_DOCUMENT_NOT_APPROVED"
    DELIVERY_VERSION_SUPERSEDED = "DELIVERY_VERSION_SUPERSEDED"
    DELIVERY_APPROVAL_OUTDATED = "DELIVERY_APPROVAL_OUTDATED"
    DELIVERY_IMMUTABLE_STATE = "DELIVERY_IMMUTABLE_STATE"
    DELIVERY_INVALID_TRANSITION = "DELIVERY_INVALID_TRANSITION"
    DELIVERY_REDELIVERY_REQUIRES_NEW_APPROVAL = "DELIVERY_REDELIVERY_REQUIRES_NEW_APPROVAL"
    VISUAL_PREVIEW_FORMAT_UNSUPPORTED = "VISUAL_PREVIEW_FORMAT_UNSUPPORTED"
    VISUAL_PREVIEW_SIDECAR_UNAVAILABLE = "VISUAL_PREVIEW_SIDECAR_UNAVAILABLE"
    VISUAL_PREVIEW_RENDER_FAILED = "VISUAL_PREVIEW_RENDER_FAILED"
    VISUAL_PREVIEW_NOT_READY = "VISUAL_PREVIEW_NOT_READY"
    PDF_MALFORMED = "PDF_MALFORMED"
    PDF_ENCRYPTED_UNSUPPORTED = "PDF_ENCRYPTED_UNSUPPORTED"
    PDF_PAGE_LIMIT_EXCEEDED = "PDF_PAGE_LIMIT_EXCEEDED"
    PDF_PAGE_DIMENSION_EXCEEDED = "PDF_PAGE_DIMENSION_EXCEEDED"
    PDF_OBJECT_LIMIT_EXCEEDED = "PDF_OBJECT_LIMIT_EXCEEDED"
    PDF_STREAM_EXPANSION_EXCEEDED = "PDF_STREAM_EXPANSION_EXCEEDED"
    PDF_UNSUPPORTED_STREAM_FILTER = "PDF_UNSUPPORTED_STREAM_FILTER"
    PDF_IMAGE_LIMIT_EXCEEDED = "PDF_IMAGE_LIMIT_EXCEEDED"
    PDF_SCANNED_OCR_UNAVAILABLE = "PDF_SCANNED_OCR_UNAVAILABLE"
    OCR_WORKER_UNAVAILABLE = "OCR_WORKER_UNAVAILABLE"
    OCR_LANGUAGE_PACK_MISSING = "OCR_LANGUAGE_PACK_MISSING"
    OCR_EXTRACTION_FAILED = "OCR_EXTRACTION_FAILED"
    # Post-v1 XLIFF interchange
    XLIFF_UNSUPPORTED_INLINE = "XLIFF_UNSUPPORTED_INLINE"
    XLIFF_NAMESPACE_MISMATCH = "XLIFF_NAMESPACE_MISMATCH"
    # Post-v1 YAML localization interchange
    YAML_MALFORMED = "YAML_MALFORMED"
    YAML_DUPLICATE_KEY = "YAML_DUPLICATE_KEY"
    YAML_UNSUPPORTED_TAG = "YAML_UNSUPPORTED_TAG"
    YAML_UNSUPPORTED_STRUCTURE = "YAML_UNSUPPORTED_STRUCTURE"
    YAML_LIMIT_EXCEEDED = "YAML_LIMIT_EXCEEDED"
    YAML_UNSUPPORTED_PROFILE = "YAML_UNSUPPORTED_PROFILE"
    # Post-v1 gettext PO/POT specialist workflow
    PO_MALFORMED = "PO_MALFORMED"
    PO_INVALID_PLURAL = "PO_INVALID_PLURAL"
    PO_DUPLICATE_MESSAGE = "PO_DUPLICATE_MESSAGE"
    PO_UNSUPPORTED_STRUCTURE = "PO_UNSUPPORTED_STRUCTURE"
    PO_LIMIT_EXCEEDED = "PO_LIMIT_EXCEEDED"
    # Post-v1 .NET RESX specialist workflow
    RESX_MALFORMED = "RESX_MALFORMED"
    RESX_DUPLICATE_KEY = "RESX_DUPLICATE_KEY"
    RESX_UNSUPPORTED_STRUCTURE = "RESX_UNSUPPORTED_STRUCTURE"
    RESX_UNSUPPORTED_ENCODING = "RESX_UNSUPPORTED_ENCODING"
    RESX_MALFORMED_PLACEHOLDER = "RESX_MALFORMED_PLACEHOLDER"
    RESX_LIMIT_EXCEEDED = "RESX_LIMIT_EXCEEDED"
    # Post-v1 SDLXLIFF (SDL Trados Studio bilingual) specialist workflow
    SDLXLIFF_DIALECT_UNRECOGNIZED = "SDLXLIFF_DIALECT_UNRECOGNIZED"
    SDLXLIFF_UNSUPPORTED_VERSION = "SDLXLIFF_UNSUPPORTED_VERSION"
    SDLXLIFF_MALFORMED = "SDLXLIFF_MALFORMED"
    SDLXLIFF_UNSUPPORTED_INLINE = "SDLXLIFF_UNSUPPORTED_INLINE"
    SDLXLIFF_UNSUPPORTED_STRUCTURE = "SDLXLIFF_UNSUPPORTED_STRUCTURE"
    SDLXLIFF_DUPLICATE_UNIT_ID = "SDLXLIFF_DUPLICATE_UNIT_ID"
    SDLXLIFF_DUPLICATE_SEGMENT_ID = "SDLXLIFF_DUPLICATE_SEGMENT_ID"
    SDLXLIFF_MISSING_SEGMENT_ID = "SDLXLIFF_MISSING_SEGMENT_ID"
    SDLXLIFF_TARGET_LANGUAGE_MISMATCH = "SDLXLIFF_TARGET_LANGUAGE_MISMATCH"
    SDLXLIFF_LIMIT_EXCEEDED = "SDLXLIFF_LIMIT_EXCEEDED"
    # Phase 5 — MT/LLM gateway
    MT_PROVIDER_NOT_CONFIGURED = "MT_PROVIDER_NOT_CONFIGURED"
    MT_PROVIDER_UNAVAILABLE = "MT_PROVIDER_UNAVAILABLE"
    MT_PROVIDER_TIMEOUT = "MT_PROVIDER_TIMEOUT"
    MT_PROVIDER_AUTH_FAILED = "MT_PROVIDER_AUTH_FAILED"
    MT_PROVIDER_ERROR = "MT_PROVIDER_ERROR"
    MT_INVALID_PROVIDER_RESPONSE = "MT_INVALID_PROVIDER_RESPONSE"
    MT_RATE_LIMITED = "MT_RATE_LIMITED"
    MT_UNSUPPORTED_LANGUAGE_PAIR = "MT_UNSUPPORTED_LANGUAGE_PAIR"
    MT_TEXT_TOO_LARGE = "MT_TEXT_TOO_LARGE"
    MT_BATCH_LIMIT_EXCEEDED = "MT_BATCH_LIMIT_EXCEEDED"
    MT_VALIDATION_FAILED = "MT_VALIDATION_FAILED"
    MT_CIRCUIT_OPEN = "MT_CIRCUIT_OPEN"
    MT_OVERWRITE_PROTECTED = "MT_OVERWRITE_PROTECTED"
    MT_BATCH_DEADLINE_EXCEEDED = "MT_BATCH_DEADLINE_EXCEEDED"


class CatDomainError(Exception):
    """Structured domain exception carrying stage, code, and safe diagnostics."""

    def __init__(
        self,
        code: DiagnosticErrorCode,
        message: str,
        *,
        stage: ProcessingStage = ProcessingStage.UPLOAD_STREAM,
        http_status: int = 400,
        recovery_hint: str | None = None,
        diagnostics: dict[str, Any] | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.stage = stage
        self.http_status = http_status
        self.recovery_hint = recovery_hint or "Inspect the diagnostic details and retry with a valid input."
        self.diagnostics = diagnostics or {}
        self.retryable = retryable

    def to_payload(self) -> dict[str, Any]:
        return {
            "error_code": str(self.code),
            "stage": str(self.stage),
            "message": self.message,
            "recovery_hint": self.recovery_hint,
            "retryable": self.retryable,
            "diagnostics": self.diagnostics,
        }


class ConcurrencyConflictError(CatDomainError):
    """Raised when based_on_revision_no does not match the persisted head revision."""

    def __init__(
        self,
        *,
        segment_id: str,
        based_on_revision_no: int,
        current_revision_no: int,
        base_target_text: str,
        current_target_text: str,
        current_status: str,
        attempted_target_text: str,
    ) -> None:
        super().__init__(
            code=DiagnosticErrorCode.CONCURRENCY_REVISION_CONFLICT,
            message=(
                f"Segment revision conflict: client edited revision {based_on_revision_no}, "
                f"but server is at revision {current_revision_no}."
            ),
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=409,
            recovery_hint=(
                "Review the latest saved translation alongside your changes and choose "
                "whether to merge/keep your version or adopt the server revision."
            ),
            diagnostics={
                "segment_id": segment_id,
                "based_on_revision_no": based_on_revision_no,
                "current_revision_no": current_revision_no,
                "base_target_text": base_target_text,
                "current_target_text": current_target_text,
                "current_status": current_status,
                "attempted_target_text": attempted_target_text,
            },
            retryable=False,
        )
