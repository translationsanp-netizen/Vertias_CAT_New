"""Isolated FastAPI HTTP Worker for the LibreOffice Tier-2 Rendering Sidecar."""

from __future__ import annotations

import base64
import hashlib
import hmac
import threading
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.responses import JSONResponse

from tmu_render_sidecar.capability_matrix import list_visual_format_capabilities
from tmu_render_sidecar.config import SidecarSettings
from tmu_render_sidecar.font_telemetry import scan_installed_fonts
from tmu_render_sidecar.security_guard import SidecarSecurityError
from tmu_render_sidecar.soffice_runner import (
    build_environment_metadata,
    execute_sandboxed_render_job,
    probe_libreoffice_version,
    resolve_soffice_binary,
)


def create_sidecar_app(settings: SidecarSettings | None = None) -> FastAPI:
    cfg = settings or SidecarSettings()
    render_semaphore = threading.BoundedSemaphore(max(1, int(cfg.max_concurrent_renders)))

    # Pre-scan installed TrueType/OpenType fonts at worker startup
    font_catalog = scan_installed_fonts(cfg.parsed_font_dirs())
    soffice_path = resolve_soffice_binary(cfg.soffice_bin)
    soffice_version = probe_libreoffice_version(soffice_path)

    app = FastAPI(
        title=cfg.service_name,
        version=cfg.service_version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = cfg
    app.state.font_catalog = font_catalog

    def _verify_worker_auth(
        x_tmu_render_token: str = Header(default=""),
    ) -> None:
        if not cfg.require_auth:
            return
        expected = cfg.shared_token.strip()
        if not expected or not x_tmu_render_token or not hmac.compare_digest(x_tmu_render_token, expected):
            raise SidecarSecurityError(
                "RENDER_AUTH_REJECTED",
                "Unauthorized sidecar request; valid X-TMU-Render-Token is required.",
                http_status=401,
            )

    @app.exception_handler(SidecarSecurityError)
    async def _handle_sidecar_error(_req: Request, exc: SidecarSecurityError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.http_status,
            content={
                "error_code": exc.error_code,
                "message": exc.message,
                "retryable": exc.retryable,
                "diagnostics": exc.diagnostics,
            },
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(_req: Request, _exc: Exception) -> JSONResponse:
        # Never leak internal stack traces, paths, or environment variables
        return JSONResponse(
            status_code=500,
            content={
                "error_code": "RENDER_INTERNAL_ERROR",
                "message": "Internal rendering worker failure.",
                "retryable": True,
                "diagnostics": {},
            },
        )

    @app.get("/health")
    def sidecar_health() -> JSONResponse:
        live_soffice = resolve_soffice_binary(cfg.soffice_bin)
        live_ver = soffice_version if live_soffice == soffice_path else probe_libreoffice_version(live_soffice)
        env_meta = build_environment_metadata(
            cfg,
            soffice_path=live_soffice,
            soffice_version=live_ver,
        )
        ready = live_soffice is not None and (not cfg.require_auth or bool(cfg.shared_token.strip()))
        return JSONResponse(
            status_code=200 if ready else 503,
            content={
                "status": "healthy" if ready else "degraded",
                "ready": ready,
                "auth_configured": (not cfg.require_auth) or bool(cfg.shared_token.strip()),
                "environment": env_meta,
                "fonts": {
                    "installed_families_count": font_catalog["installed_families_count"],
                    "dari_pashto_capable_families": font_catalog["dari_pashto_capable_families"],
                },
                "capabilities": list_visual_format_capabilities(),
            },
        )

    @app.get("/v1/capabilities")
    def read_capabilities(_auth: None = Depends(_verify_worker_auth)) -> dict[str, Any]:
        return {
            "items": list_visual_format_capabilities(),
        }

    @app.post("/v1/render")
    def render_document(
        file: UploadFile = File(...),
        declared_format: str = Form(...),
        target_rtl: bool = Form(default=False),
        dpi: int = Form(default=144),
        expected_sha256: str = Form(default=""),
        _auth: None = Depends(_verify_worker_auth),
    ) -> dict[str, Any]:
        # Read bounded bytes (max_input_bytes + 1) to reject oversized streams before buffering unboundedly
        raw = file.file.read(cfg.max_input_bytes + 1)
        if len(raw) > cfg.max_input_bytes:
            raise SidecarSecurityError(
                "RENDER_INPUT_TOO_LARGE",
                f"Input stream exceeds configured max_input_bytes ({cfg.max_input_bytes} bytes).",
                http_status=413,
            )

        computed_sha = hashlib.sha256(raw).hexdigest()
        if expected_sha256.strip() and not hmac.compare_digest(computed_sha, expected_sha256.strip().lower()):
            raise SidecarSecurityError(
                "RENDER_INPUT_HASH_MISMATCH",
                "Input artifact SHA-256 digest did not match expected_sha256.",
                http_status=400,
            )

        acquired = render_semaphore.acquire(timeout=float(cfg.conversion_timeout_seconds))
        if not acquired:
            raise SidecarSecurityError(
                "RENDER_WORKER_BUSY",
                "Rendering worker concurrency limit reached; retry shortly.",
                http_status=503,
                retryable=True,
            )
        try:
            live_soffice = resolve_soffice_binary(cfg.soffice_bin)
            live_ver = soffice_version if live_soffice == soffice_path else probe_libreoffice_version(live_soffice)
            result = execute_sandboxed_render_job(
                raw_bytes=raw,
                declared_format=declared_format,
                settings=cfg,
                target_rtl=target_rtl,
                requested_dpi=dpi,
                cached_font_catalog=font_catalog,
                cached_soffice_version=live_ver,
            )
        finally:
            render_semaphore.release()

        bundle = result.raster_bundle
        return {
            "status": "succeeded",
            "input_sha256_verified": computed_sha,
            "format": result.format,
            "support_status": result.support_status,
            "adapter_id": result.adapter_id,
            "fidelity_tier": 2,
            "fidelity_label": result.fidelity_label,
            "duration_ms": result.duration_ms,
            "dpi": bundle.dpi,
            "page_count": bundle.page_count,
            "pdf": {
                "sha256": bundle.pdf_sha256,
                "size_bytes": bundle.pdf_size_bytes,
                "content_b64": base64.b64encode(bundle.pdf_bytes).decode("ascii"),
            },
            "pages": [
                {
                    "page_number": pg.page_number,
                    "sha256": pg.sha256,
                    "size_bytes": pg.size_bytes,
                    "width_px": pg.width_px,
                    "height_px": pg.height_px,
                    "pdf_width_pt": pg.pdf_width_pt,
                    "pdf_height_pt": pg.pdf_height_pt,
                    "content_b64": base64.b64encode(pg.png_bytes).decode("ascii"),
                }
                for pg in bundle.pages
            ],
            "font_telemetry": result.font_telemetry,
            "environment": result.environment,
            "warnings": result.warnings,
        }

    return app
