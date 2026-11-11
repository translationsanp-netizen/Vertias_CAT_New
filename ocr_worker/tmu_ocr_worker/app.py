"""FastAPI HTTP service for the isolated TMU OCR Worker (`tmu_ocr_worker`)."""

from __future__ import annotations

import hmac
import json
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, UploadFile
from fastapi.responses import JSONResponse

from tmu_ocr_worker import __version__
from tmu_ocr_worker.config import OcrWorkerSettings
from tmu_ocr_worker.engine import (
    OcrEngineAdapter,
    OcrWorkerError,
    TesseractCliEngineAdapter,
)


def create_ocr_worker_app(
    settings: OcrWorkerSettings | None = None,
    engine_adapter: OcrEngineAdapter | None = None,
) -> FastAPI:
    cfg = settings or OcrWorkerSettings()
    adapter = engine_adapter or TesseractCliEngineAdapter(cfg)

    app = FastAPI(
        title="TMU CAT Isolated OCR Worker",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = cfg
    app.state.engine_adapter = adapter

    @app.exception_handler(OcrWorkerError)
    def handle_ocr_error(_req: Any, exc: OcrWorkerError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.to_payload())

    def verify_shared_token(
        x_tmu_ocr_token: str | None = Header(default=None, alias="X-TMU-OCR-Token"),
    ) -> None:
        if not cfg.require_auth:
            return
        expected = cfg.shared_token.strip()
        provided = (x_tmu_ocr_token or "").strip()
        if not expected or not provided or not hmac.compare_digest(expected, provided):
            raise OcrWorkerError(
                "AUTHORIZATION_DENIED",
                "Missing or invalid X-TMU-OCR-Token header.",
                http_status=401,
            )

    @app.get("/health")
    def health() -> dict[str, Any]:
        caps = adapter.discover_capabilities()
        return {
            "status": "healthy" if caps.available else "degraded",
            "service": "tmu-ocr-worker",
            "version": __version__,
            "capabilities": caps.to_dict(),
        }

    @app.get("/v1/capabilities", dependencies=[Depends(verify_shared_token)])
    def get_capabilities() -> dict[str, Any]:
        return adapter.discover_capabilities().to_dict()

    @app.post("/v1/ocr/pdf-pages", dependencies=[Depends(verify_shared_token)])
    async def ocr_pdf_pages(
        file: UploadFile = File(...),
        page_numbers_json: str = Form(...),
        source_locale: str = Form(...),
        explicit_lang_packs_json: str = Form(default="[]"),
        dpi: int | None = Form(default=None),
    ) -> dict[str, Any]:
        raw = await file.read(cfg.max_input_bytes + 1)
        if len(raw) > cfg.max_input_bytes:
            raise OcrWorkerError(
                "UPLOAD_TOO_LARGE",
                f"PDF exceeds max_input_bytes ({cfg.max_input_bytes} bytes).",
                http_status=413,
            )
        try:
            pages = [int(x) for x in json.loads(page_numbers_json)]
            explicit_langs = [str(x) for x in json.loads(explicit_lang_packs_json)]
        except (ValueError, TypeError) as exc:
            raise OcrWorkerError(
                "OCR_EXTRACTION_FAILED",
                f"Invalid JSON form parameters: {str(exc)[:100]}",
                http_status=400,
            ) from exc

        results = adapter.extract_pdf_pages(
            raw,
            page_numbers=pages,
            source_locale=source_locale,
            explicit_lang_packs=explicit_langs or None,
            dpi=dpi,
        )
        return {
            "page_count": len(results),
            "pages": [r.to_dict() for r in results],
        }

    return app
