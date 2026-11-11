"""Backend client & extensible protocol for the isolated Phase 4 OCR Worker (`tmu_ocr_worker`).

Follows the zero-cost optional worker architecture:
- When `TMU_CAT_OCR_WORKER_URL` is unset (e.g., 512 MiB Render free-tier web service),
  `DisabledOcrWorkerClient` cleanly reports `configured=False, available=False` with
  `installed_lang_packs=[]` — native digital PDF extraction continues to work at full speed.
- When configured, `HttpOcrWorkerClient` communicates over `X-TMU-OCR-Token` authenticated
  multipart HTTP without installing any OCR binaries inside the API process.
- Never silently substitutes missing language packs (`OCR_LANGUAGE_PACK_MISSING` is raised
  with exact `missing_lang_packs` and `installed_lang_packs` diagnostics).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
import uuid
from typing import Any, Protocol

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

_ABS_PATH_REDACT_RE = re.compile(r"/(?:tmp|var|home|usr|opt|etc|app|proc|root)[/A-Za-z0-9._\-]+")

DEFAULT_LANGUAGE_METADATA: tuple[dict[str, Any], ...] = (
    {
        "lang_pack": "eng",
        "label": "English",
        "script": "Latin",
        "rtl": False,
        "bcp47_locales": ["en", "en-US", "en-GB"],
        "installed": False,
        "notes": "Standard Tesseract LSTM English traineddata (`eng.traineddata`).",
    },
    {
        "lang_pack": "fas",
        "label": "Persian / Dari",
        "script": "Arabic-Persian",
        "rtl": True,
        "bcp47_locales": ["fa", "fa-AF", "fa-IR", "prs"],
        "installed": False,
        "notes": (
            "ISO 639-3 Persian traineddata (`fas.traineddata`) used for Dari (`fa-AF`) and Persian (`fa-IR`); "
            "upstream Tesseract shares `fas` script coverage rather than a separate `prs` model."
        ),
    },
    {
        "lang_pack": "pus",
        "label": "Pashto",
        "script": "Pashto-Arabic",
        "rtl": True,
        "bcp47_locales": ["ps", "ps-AF"],
        "installed": False,
        "notes": "ISO 639-3 Pashto traineddata (`pus.traineddata`) supporting Pashto letters (ښ, ځ, څ, ډ, ړ, ڼ, ۀ, ۍ).",
    },
    {
        "lang_pack": "ara",
        "label": "Arabic",
        "script": "Arabic",
        "rtl": True,
        "bcp47_locales": ["ar", "ar-SA", "ar-AE", "ar-EG"],
        "installed": False,
        "notes": "Standard Tesseract LSTM Arabic traineddata (`ara.traineddata`).",
    },
)


def _sanitize_msg(text: str) -> str:
    return _ABS_PATH_REDACT_RE.sub("<redacted-path>", text or "")[:360]


class OcrWorkerClientProtocol(Protocol):
    def get_capabilities(self) -> dict[str, Any]: ...

    def extract_pdf_pages(
        self,
        pdf_bytes: bytes,
        *,
        filename: str,
        page_numbers: list[int],
        source_locale: str,
        explicit_lang_packs: list[str] | None = None,
        dpi: int | None = None,
    ) -> list[dict[str, Any]]: ...


class DisabledOcrWorkerClient:
    """Default client when `TMU_CAT_OCR_WORKER_URL` is not configured."""

    def get_capabilities(self) -> dict[str, Any]:
        return {
            "configured": False,
            "available": False,
            "engine_name": "tesseract",
            "engine_version": None,
            "installed_lang_packs": [],
            "language_details": [dict(item) for item in DEFAULT_LANGUAGE_METADATA],
            "reason": (
                "Isolated OCR worker is not configured in this environment "
                "(TMU_CAT_OCR_WORKER_URL is unset). Native digital PDF extraction remains active."
            ),
        }

    def extract_pdf_pages(
        self,
        pdf_bytes: bytes,
        *,
        filename: str,
        page_numbers: list[int],
        source_locale: str,
        explicit_lang_packs: list[str] | None = None,
        dpi: int | None = None,
    ) -> list[dict[str, Any]]:
        raise CatDomainError(
            DiagnosticErrorCode.OCR_WORKER_UNAVAILABLE,
            "Isolated OCR worker is not configured in this deployment.",
            stage=ProcessingStage.PDF_OCR_EXTRACT,
            http_status=503,
            retryable=True,
            recovery_hint=(
                "Start the optional `tmu-ocr-worker` container (`docker-compose.ocr.yml`) and set "
                "`TMU_CAT_OCR_WORKER_URL` + `TMU_CAT_OCR_WORKER_SHARED_TOKEN`, or upload a digital PDF with embedded text."
            ),
            diagnostics={"requested_pages": page_numbers, "source_locale": source_locale},
        )


def _encode_multipart_formdata(
    fields: dict[str, str],
    *,
    file_field: str,
    filename: str,
    file_bytes: bytes,
    content_type: str = "application/pdf",
) -> tuple[bytes, str]:
    boundary = f"----TmuOcrBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for k, v in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("ascii"))
        chunks.append(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
        chunks.append(str(v).encode("utf-8"))
        chunks.append(b"\r\n")

    safe_fname = re.sub(r'["\\\r\n]', "_", filename or "document.pdf")
    chunks.append(f"--{boundary}\r\n".encode("ascii"))
    chunks.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_fname}"\r\n'.encode(
            "utf-8"
        )
    )
    chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode("ascii"))
    chunks.append(file_bytes)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def map_worker_error_payload_to_domain_error(
    status_code: int,
    payload: dict[str, Any],
) -> CatDomainError:
    raw_code = str(payload.get("error_code") or "OCR_EXTRACTION_FAILED")
    msg = _sanitize_msg(str(payload.get("message") or "OCR worker request failed."))
    diag = payload.get("diagnostics") if isinstance(payload.get("diagnostics"), dict) else {}
    retryable = bool(payload.get("retryable", status_code >= 500))

    code_map: dict[str, DiagnosticErrorCode] = {
        "OCR_LANGUAGE_PACK_MISSING": DiagnosticErrorCode.OCR_LANGUAGE_PACK_MISSING,
        "OCR_WORKER_UNAVAILABLE": DiagnosticErrorCode.OCR_WORKER_UNAVAILABLE,
        "PDF_MALFORMED": DiagnosticErrorCode.PDF_MALFORMED,
        "PDF_ENCRYPTED_UNSUPPORTED": DiagnosticErrorCode.PDF_ENCRYPTED_UNSUPPORTED,
        "PDF_PAGE_LIMIT_EXCEEDED": DiagnosticErrorCode.PDF_PAGE_LIMIT_EXCEEDED,
        "PDF_STREAM_EXPANSION_EXCEEDED": DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
        "PDF_UNSUPPORTED_STREAM_FILTER": DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
        "UPLOAD_TOO_LARGE": DiagnosticErrorCode.UPLOAD_TOO_LARGE,
    }
    mapped_code = code_map.get(raw_code, DiagnosticErrorCode.OCR_EXTRACTION_FAILED)

    if mapped_code == DiagnosticErrorCode.OCR_LANGUAGE_PACK_MISSING:
        hint = (
            "Install the missing `.traineddata` pack(s) inside the isolated `tmu-ocr-worker` container "
            "(for example `tesseract-ocr-fas`, `tesseract-ocr-pus`, `tesseract-ocr-ara`, or `tesseract-ocr-eng`). "
            "TMU CAT Studio never substitutes another OCR language model silently."
        )
    elif mapped_code == DiagnosticErrorCode.OCR_WORKER_UNAVAILABLE:
        hint = "Verify the `tmu-ocr-worker` container is healthy and reachable on the internal network."
    else:
        hint = "Inspect the source PDF scan quality/limits or retry with clean <=300 DPI page scans."

    return CatDomainError(
        mapped_code,
        msg,
        stage=ProcessingStage.PDF_OCR_EXTRACT,
        http_status=status_code if 400 <= status_code < 600 else 502,
        recovery_hint=hint,
        diagnostics=diag,
        retryable=retryable,
    )


class HttpOcrWorkerClient:
    """HTTP client talking to `tmu-ocr-worker` over `X-TMU-OCR-Token` auth."""

    def __init__(
        self,
        *,
        base_url: str,
        shared_token: str,
        timeout_seconds: float = 45.0,
        default_dpi: int = 200,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.shared_token = shared_token
        self.timeout_seconds = max(3.0, float(timeout_seconds))
        self.default_dpi = int(default_dpi)

    def _headers(self) -> dict[str, str]:
        hdrs = {"Accept": "application/json"}
        if self.shared_token:
            hdrs["X-TMU-OCR-Token"] = self.shared_token
        return hdrs

    def get_capabilities(self) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self.base_url}/v1/capabilities",
            headers=self._headers(),
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=min(6.0, self.timeout_seconds)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {
                    "configured": True,
                    "available": bool(data.get("available", False)),
                    "engine_name": data.get("engine_name") or "tesseract",
                    "engine_version": data.get("engine_version"),
                    "installed_lang_packs": list(data.get("installed_lang_packs") or []),
                    "language_details": list(data.get("language_details") or []),
                    "reason": _sanitize_msg(str(data.get("reason") or "")) or None,
                }
        except Exception as exc:
            return {
                "configured": True,
                "available": False,
                "engine_name": "tesseract",
                "engine_version": None,
                "installed_lang_packs": [],
                "language_details": [dict(item) for item in DEFAULT_LANGUAGE_METADATA],
                "reason": f"Isolated OCR worker unreachable: {_sanitize_msg(str(exc))}",
            }

    def extract_pdf_pages(
        self,
        pdf_bytes: bytes,
        *,
        filename: str,
        page_numbers: list[int],
        source_locale: str,
        explicit_lang_packs: list[str] | None = None,
        dpi: int | None = None,
    ) -> list[dict[str, Any]]:
        fields = {
            "page_numbers_json": json.dumps([int(p) for p in page_numbers]),
            "source_locale": source_locale,
            "explicit_lang_packs_json": json.dumps(explicit_lang_packs or []),
            "dpi": str(int(dpi or self.default_dpi)),
        }
        body, content_type = _encode_multipart_formdata(
            fields,
            file_field="file",
            filename=filename,
            file_bytes=pdf_bytes,
        )
        headers = self._headers()
        headers["Content-Type"] = content_type
        req = urllib.request.Request(
            f"{self.base_url}/v1/ocr/pdf-pages",
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                return list(payload.get("pages") or [])
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace")
            try:
                err_json = json.loads(raw_err)
            except ValueError:
                err_json = {"error_code": "OCR_EXTRACTION_FAILED", "message": raw_err}
            raise map_worker_error_payload_to_domain_error(exc.code, err_json) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise CatDomainError(
                DiagnosticErrorCode.OCR_WORKER_UNAVAILABLE,
                f"Isolated OCR worker request failed: {_sanitize_msg(str(exc))}",
                stage=ProcessingStage.PDF_OCR_EXTRACT,
                http_status=503,
                retryable=True,
                recovery_hint="Ensure `tmu-ocr-worker` is running and reachable on the internal network.",
            ) from exc


def build_ocr_worker_client(settings: Settings) -> OcrWorkerClientProtocol:
    url = settings.ocr_worker_url.strip()
    if not url:
        return DisabledOcrWorkerClient()
    return HttpOcrWorkerClient(
        base_url=url,
        shared_token=settings.ocr_worker_shared_token.strip(),
        timeout_seconds=settings.ocr_worker_timeout_seconds,
        default_dpi=settings.ocr_worker_default_dpi,
    )
