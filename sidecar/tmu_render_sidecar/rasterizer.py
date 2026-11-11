"""PDF verification and deterministic multi-page PNG rasterizer (`pypdf` + `pypdfium2`)."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from typing import Any

import pypdf
import pypdfium2 as pdfium
from PIL import Image

from tmu_render_sidecar.config import SidecarSettings
from tmu_render_sidecar.security_guard import PDF_MAGIC, SidecarSecurityError


@dataclass(frozen=True)
class RenderedPageImage:
    page_number: int  # 1-based page index
    png_bytes: bytes
    sha256: str
    size_bytes: int
    width_px: int
    height_px: int
    pdf_width_pt: float
    pdf_height_pt: float


@dataclass(frozen=True)
class RasterizedPdfBundle:
    pdf_bytes: bytes
    pdf_sha256: str
    pdf_size_bytes: int
    page_count: int
    dpi: int
    pages: list[RenderedPageImage]


def validate_and_rasterize_pdf(
    pdf_bytes: bytes,
    settings: SidecarSettings,
    *,
    requested_dpi: int | None = None,
) -> RasterizedPdfBundle:
    """Verify rendered PDF structure/bounds and rasterize every page in exact 1..N order."""
    if not pdf_bytes or not pdf_bytes.startswith(PDF_MAGIC):
        raise SidecarSecurityError(
            "RENDER_INVALID_PDF_OUTPUT",
            "LibreOffice conversion did not produce a valid PDF header.",
            http_status=500,
            retryable=False,
        )
    if len(pdf_bytes) > settings.max_pdf_bytes:
        raise SidecarSecurityError(
            "RENDER_OUTPUT_LIMIT_EXCEEDED",
            f"Rendered PDF ({len(pdf_bytes)} bytes) exceeds max_pdf_bytes ({settings.max_pdf_bytes}).",
            http_status=413,
            retryable=False,
        )

    try:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        if reader.is_encrypted:
            raise SidecarSecurityError(
                "RENDER_ENCRYPTED_DOCUMENT_UNSUPPORTED",
                "Rendered PDF is unexpectedly encrypted.",
                http_status=422,
            )
        num_pages = len(reader.pages)
    except SidecarSecurityError:
        raise
    except Exception as exc:
        raise SidecarSecurityError(
            "RENDER_INVALID_PDF_OUTPUT",
            "Rendered PDF failed structural verification.",
            http_status=500,
            diagnostics={"reason": str(exc)[:160]},
        ) from exc

    if num_pages < 1:
        raise SidecarSecurityError(
            "RENDER_INVALID_PDF_OUTPUT",
            "Rendered PDF contains 0 pages.",
            http_status=500,
        )
    if num_pages > settings.max_pages:
        raise SidecarSecurityError(
            "RENDER_PAGE_LIMIT_EXCEEDED",
            f"Rendered document has {num_pages} pages, exceeding the Tier-2 preview limit ({settings.max_pages} pages).",
            http_status=422,
            diagnostics={"page_count": num_pages, "max_pages": settings.max_pages},
        )

    dpi = int(requested_dpi or settings.default_dpi)
    dpi = max(settings.min_dpi, min(settings.max_dpi, dpi))
    base_scale = dpi / 72.0

    pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    running_bytes = len(pdf_bytes)
    rendered_pages: list[RenderedPageImage] = []

    pdf_doc = pdfium.PdfDocument(pdf_bytes)
    try:
        if len(pdf_doc) != num_pages:
            num_pages = len(pdf_doc)
        for idx in range(num_pages):
            page = pdf_doc[idx]
            try:
                w_pt, h_pt = page.get_size()
                scale = base_scale
                max_dim_expected = max(w_pt * scale, h_pt * scale)
                if max_dim_expected > settings.max_page_dimension_px and max_dim_expected > 0:
                    scale = scale * (settings.max_page_dimension_px / max_dim_expected)

                bitmap = page.render(scale=scale)
                pil_img = bitmap.to_pil()
                if pil_img.mode not in {"RGB", "RGBA"}:
                    pil_img = pil_img.convert("RGB")

                png_buf = io.BytesIO()
                pil_img.save(png_buf, format="PNG", optimize=False)
                png_bytes = png_buf.getvalue()

                # Independent Pillow verification of generated PNG dimensions & integrity
                with Image.open(io.BytesIO(png_bytes)) as verify_img:
                    width_px, height_px = verify_img.size

                running_bytes += len(png_bytes)
                if running_bytes > settings.max_total_output_bytes:
                    raise SidecarSecurityError(
                        "RENDER_OUTPUT_LIMIT_EXCEEDED",
                        f"Combined rendered PDF and page PNGs exceed {settings.max_total_output_bytes} bytes.",
                        http_status=413,
                    )

                rendered_pages.append(
                    RenderedPageImage(
                        page_number=idx + 1,
                        png_bytes=png_bytes,
                        sha256=hashlib.sha256(png_bytes).hexdigest(),
                        size_bytes=len(png_bytes),
                        width_px=int(width_px),
                        height_px=int(height_px),
                        pdf_width_pt=round(float(w_pt), 2),
                        pdf_height_pt=round(float(h_pt), 2),
                    )
                )
            finally:
                page.close()
    finally:
        pdf_doc.close()

    return RasterizedPdfBundle(
        pdf_bytes=pdf_bytes,
        pdf_sha256=pdf_sha256,
        pdf_size_bytes=len(pdf_bytes),
        page_count=len(rendered_pages),
        dpi=dpi,
        pages=rendered_pages,
    )
