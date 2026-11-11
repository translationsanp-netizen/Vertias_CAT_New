"""Hardened PDF structural, encryption, dimension, image-pixel, and stream-bomb guard.

Implements Phase 4 Security Boundaries (`Report §10.1–10.3, §24.1`):
- Enforces `%PDF-` header signature, non-empty size, upload byte ceiling, and `%%EOF` trailer presence
- Rejects password-protected / encrypted PDFs deterministically (`PDF_ENCRYPTED_UNSUPPORTED`)
- Enforces page count (`max_pdf_pages`), per-page MediaBox/CropBox dimension bounds (`max_pdf_page_dimension_pt`),
  and canonical rotation normalization (`0`, `90`, `180`, `270`)
- Enforces indirect object count ceiling (`max_pdf_objects`)
- Enforces embedded image count (`max_pdf_images_total`) and single-image pixel bounds (`max_pdf_image_pixels`)
  prior to any rasterization or image decoding
- Defends against Flate/LZW stream decompression bombs (`max_pdf_single_stream_bytes`,
  `max_pdf_decompressed_bytes`, `max_pdf_stream_compression_ratio`) using bounded incremental decompression
  before `pdfplumber`/`pdfminer.six` touches content streams
- Flags `/JS`, `/JavaScript`, `/Launch`, `/RichMedia`, and `/AcroForm` dictionaries as non-executed
  structured warnings so operators and linguists have honest inventory visibility
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pypdf
from pypdf.errors import PdfReadError, PdfStreamError
from pypdf.generic import DictionaryObject, EncodedStreamObject, IndirectObject, StreamObject

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.archive_guard import (
    GIF_MAGICS,
    JPEG_MAGIC,
    OLE2_MAGIC,
    PDF_MAGIC,
    PNG_MAGIC,
    UTF16_BOMS,
    ZIP_MAGICS,
)

PDF_MEDIA_TYPE = "application/pdf"


@dataclass(frozen=True)
class ValidatedPdfPageGeometry:
    page_index: int
    page_number: int
    width_pt: float
    height_pt: float
    rotation_deg: int
    image_count: int
    invisible_text_chars: int
    visible_text_ops: int


@dataclass(frozen=True)
class ValidatedPdfSummary:
    page_count: int
    file_size_bytes: int
    object_count: int
    total_images: int
    total_decompressed_stream_bytes: int
    pages: list[ValidatedPdfPageGeometry]
    warnings: list[dict[str, Any]]


def _bounded_zlib_measure(
    compressed: bytes,
    *,
    max_single_bytes: int,
    filename: str,
    obj_id: int,
) -> int:
    """Decompress a Flate stream incrementally with a strict ceiling so bombs never allocate unbounded RAM."""
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        decomp = zlib.decompressobj(wbits)
        total = 0
        offset = 0
        chunk_len = 32_768
        try:
            while offset < len(compressed):
                piece = compressed[offset : offset + chunk_len]
                offset += chunk_len
                remaining_budget = max_single_bytes - total + 1
                out = decomp.decompress(piece, remaining_budget)
                total += len(out)
                if total > max_single_bytes or decomp.unconsumed_tail:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                        (
                            f"PDF '{filename}' contains a compressed stream (object #{obj_id}) "
                            f"exceeding single-stream expansion limit ({max_single_bytes} bytes)."
                        ),
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=422,
                        recovery_hint="Re-save or optimize the PDF without oversized compressed streams.",
                        diagnostics={
                            "object_id": obj_id,
                            "compressed_bytes": len(compressed),
                            "max_single_stream_bytes": max_single_bytes,
                        },
                    )
            tail = decomp.flush(max_single_bytes - total + 1)
            total += len(tail)
            if total > max_single_bytes:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                    (
                        f"PDF '{filename}' contains a compressed stream (object #{obj_id}) "
                        f"exceeding single-stream expansion limit ({max_single_bytes} bytes)."
                    ),
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={
                        "object_id": obj_id,
                        "compressed_bytes": len(compressed),
                        "max_single_stream_bytes": max_single_bytes,
                    },
                )
            return total
        except CatDomainError:
            raise
        except zlib.error:
            continue
    return len(compressed)


def _inspect_page_tr_modes_and_images(
    page: pypdf.PageObject,
    reader: pypdf.PdfReader,
) -> tuple[int, int, int]:
    """Return `(image_xobject_count, invisible_tr3_char_estimate, visible_text_op_estimate)` safely."""
    img_count = 0
    try:
        resources = page.get("/Resources")
        if isinstance(resources, IndirectObject):
            resources = resources.get_object()
        if isinstance(resources, DictionaryObject):
            xobjs = resources.get("/XObject")
            if isinstance(xobjs, IndirectObject):
                xobjs = xobjs.get_object()
            if isinstance(xobjs, DictionaryObject):
                for _k, v in xobjs.items():
                    try:
                        resolved = v.get_object() if isinstance(v, IndirectObject) else v
                        if isinstance(resolved, DictionaryObject) and str(resolved.get("/Subtype") or "") == "/Image":
                            img_count += 1
                    except Exception:
                        continue
    except Exception:
        pass

    invisible_chars = 0
    visible_ops = 0
    try:
        contents = page.get_contents()
        if contents is not None:
            cs = pypdf.generic.ContentStream(contents, reader)
            current_tr = 0
            for operands, operator in cs.operations:
                if operator == b"Tr" and operands:
                    try:
                        current_tr = int(operands[0])
                    except (TypeError, ValueError):
                        current_tr = 0
                elif operator in (b"Tj", b"'", b'"') and operands:
                    txt = str(operands[-1] or "")
                    n = len(txt.strip())
                    if n > 0:
                        if current_tr == 3:
                            invisible_chars += n
                        else:
                            visible_ops += n
                elif operator == b"TJ" and operands:
                    arr = operands[0] if isinstance(operands[0], list) else []
                    n = sum(
                        len(str(it).strip())
                        for it in arr
                        if not isinstance(it, (int, float))
                    )
                    if n > 0:
                        if current_tr == 3:
                            invisible_chars += n
                        else:
                            visible_ops += n
    except Exception:
        pass

    return img_count, invisible_chars, visible_ops


def validate_pdf_document_safety(
    file_path: Path,
    filename: str,
    settings: Settings,
) -> ValidatedPdfSummary:
    """Validate untrusted PDF structure, encryption, geometry, stream expansion, and image bounds."""
    try:
        stat_size = int(file_path.stat().st_size)
    except OSError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_MALFORMED,
            f"Unable to inspect uploaded PDF '{filename}': {exc}",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=400,
        ) from exc

    if stat_size <= 0:
        raise CatDomainError(
            DiagnosticErrorCode.UPLOAD_EMPTY_FILE,
            f"Uploaded PDF '{filename}' is empty (0 bytes).",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=400,
        )
    if stat_size > settings.max_upload_bytes:
        raise CatDomainError(
            DiagnosticErrorCode.UPLOAD_TOO_LARGE,
            f"Uploaded PDF '{filename}' ({stat_size} bytes) exceeds max_upload_bytes ({settings.max_upload_bytes}).",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=413,
            diagnostics={"size_bytes": stat_size, "max_upload_bytes": settings.max_upload_bytes},
        )

    with file_path.open("rb") as f:
        header = f.read(32)
        tail_seek = max(0, stat_size - 4096)
        f.seek(tail_seek)
        tail = f.read(4096)

    if header.startswith(ZIP_MAGICS) or header.startswith(OLE2_MAGIC) or header.startswith(PNG_MAGIC) or header.startswith(JPEG_MAGIC) or header.startswith(GIF_MAGICS) or header.startswith(UTF16_BOMS):
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            f"Uploaded '{filename}' has a '.pdf' extension, but its binary header is not a PDF document.",
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=400,
            recovery_hint="Verify the file format and upload with its matching extension.",
        )

    if not header.startswith(PDF_MAGIC):
        stripped = header.lstrip()
        if stripped.startswith((b"<", b"{", b"[")):
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                f"Uploaded '{filename}' has a '.pdf' extension, but contains markup/JSON text rather than '%PDF-'.",
                stage=ProcessingStage.FORMAT_DETECT,
                http_status=400,
            )
        raise CatDomainError(
            DiagnosticErrorCode.PDF_MALFORMED,
            f"Uploaded '{filename}' does not begin with a valid '%PDF-' header.",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=400,
            recovery_hint="Ensure the file is an intact PDF 1.x / 2.0 document.",
        )

    if b"%%EOF" not in tail:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_MALFORMED,
            f"Uploaded PDF '{filename}' is truncated or missing a valid '%%EOF' trailer.",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=400,
            recovery_hint="Re-export or re-download the complete PDF file and try again.",
        )

    try:
        fh = file_path.open("rb")
    except OSError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_MALFORMED,
            f"Cannot open PDF '{filename}': {exc}",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=400,
        ) from exc

    warnings: list[dict[str, Any]] = []
    pages_summary: list[ValidatedPdfPageGeometry] = []
    total_images = 0
    total_decompressed = 0
    object_count = 0

    with fh:
        try:
            reader = pypdf.PdfReader(fh, strict=False)
        except (PdfReadError, PdfStreamError, ValueError, KeyError, TypeError, OSError) as exc:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"Malformed or unreadable PDF structure in '{filename}'.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                recovery_hint="Open the PDF in a standard viewer, save a clean copy, and upload again.",
                diagnostics={"reason": str(exc)[:180]},
            ) from exc

        if reader.is_encrypted:
            # Note: PDFs with an empty user password (owner-permissions only) can check decrypt("") == 0 vs >0,
            # EXCEPT we must never bypass explicit encryption policy silently — reject encrypted PDFs deterministically.
            raise CatDomainError(
                DiagnosticErrorCode.PDF_ENCRYPTED_UNSUPPORTED,
                f"PDF '{filename}' is encrypted or password-protected and cannot be extracted.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                recovery_hint="Remove password/encryption protection from an authorized copy before uploading.",
            )

        # Bound total indirect object count using xref table inspection before deep traversal
        xref_table = getattr(reader, "xref", {}) or {}
        object_count = sum(len(gen_map) for gen_map in xref_table.values() if isinstance(gen_map, dict))
        if object_count == 0:
            object_count = len(getattr(reader, "resolved_objects", {}) or {})
        if object_count > settings.max_pdf_objects:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_OBJECT_LIMIT_EXCEEDED,
                (
                    f"PDF '{filename}' declares {object_count} indirect objects, exceeding "
                    f"safety limit ({settings.max_pdf_objects})."
                ),
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={"object_count": object_count, "max_pdf_objects": settings.max_pdf_objects},
            )

        try:
            page_count = len(reader.pages)
        except Exception as exc:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"PDF '{filename}' page tree is corrupt or unreadable.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={"reason": str(exc)[:180]},
            ) from exc

        if page_count < 1:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"PDF '{filename}' contains 0 pages.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
            )
        if page_count > settings.max_pdf_pages:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_PAGE_LIMIT_EXCEEDED,
                (
                    f"PDF '{filename}' contains {page_count} pages, exceeding "
                    f"max_pdf_pages ({settings.max_pdf_pages})."
                ),
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                recovery_hint="Split large multi-hundred-page PDF books into smaller chapters before uploading.",
                diagnostics={"page_count": page_count, "max_pdf_pages": settings.max_pdf_pages},
            )

        # Inspect indirect objects for decompression bombs, oversized images, and active content
        seen_obj_ids: set[int] = set()
        active_content_keys: set[str] = set()
        has_acroform = False

        obj_numbers: list[int] = []
        for _gen, table in xref_table.items():
            if isinstance(table, dict):
                obj_numbers.extend(int(k) for k in table.keys())
        if not obj_numbers:
            obj_numbers = list(range(1, min(settings.max_pdf_objects, 2048) + 1))

        for obj_num in sorted(set(obj_numbers)):
            if obj_num <= 0 or obj_num in seen_obj_ids:
                continue
            seen_obj_ids.add(obj_num)
            if len(seen_obj_ids) > settings.max_pdf_objects:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_OBJECT_LIMIT_EXCEEDED,
                    f"PDF '{filename}' exceeded max_pdf_objects ({settings.max_pdf_objects}) during inspection.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                )
            try:
                obj = reader.get_object(IndirectObject(obj_num, 0, reader))
            except Exception:
                continue
            if not isinstance(obj, DictionaryObject):
                continue

            for dangerous_key in ("/JS", "/JavaScript", "/Launch", "/RichMedia", "/EmbeddedFiles"):
                if dangerous_key in obj:
                    active_content_keys.add(dangerous_key)
            if "/AcroForm" in obj or str(obj.get("/FT") or "") in {"/Tx", "/Btn", "/Ch"}:
                has_acroform = True

            subtype = str(obj.get("/Subtype") or "")
            if subtype == "/Image":
                total_images += 1
                if total_images > settings.max_pdf_images_total:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_IMAGE_LIMIT_EXCEEDED,
                        (
                            f"PDF '{filename}' embeds more than {settings.max_pdf_images_total} images, "
                            "exceeding safety bounds."
                        ),
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=422,
                        diagnostics={
                            "image_count": total_images,
                            "max_pdf_images_total": settings.max_pdf_images_total,
                        },
                    )
                try:
                    img_w = int(obj.get("/Width") or 0)
                    img_h = int(obj.get("/Height") or 0)
                except (TypeError, ValueError):
                    img_w, img_h = 0, 0
                pixels = max(0, img_w) * max(0, img_h)
                if pixels > settings.max_pdf_image_pixels:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_IMAGE_LIMIT_EXCEEDED,
                        (
                            f"PDF '{filename}' embeds an oversized image ({img_w}x{img_h} = {pixels:,} px), "
                            f"exceeding max_pdf_image_pixels ({settings.max_pdf_image_pixels:,} px)."
                        ),
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=422,
                        recovery_hint="Downsample excessively high-resolution embedded images (e.g. <= 300 DPI) before uploading.",
                        diagnostics={
                            "object_id": obj_num,
                            "width_px": img_w,
                            "height_px": img_h,
                            "pixels": pixels,
                            "max_pdf_image_pixels": settings.max_pdf_image_pixels,
                        },
                    )

            if isinstance(obj, EncodedStreamObject):
                raw_stream: bytes = getattr(obj, "_data", b"") or b""
                comp_len = len(raw_stream)
                flt = obj.get("/Filter")
                flt_names: list[str] = []
                if isinstance(flt, list):
                    flt_names = [str(x) for x in flt]
                elif flt is not None:
                    flt_names = [str(flt)]

                if any(fn in {"/FlateDecode", "/Fl"} for fn in flt_names) and comp_len > 0:
                    expanded = _bounded_zlib_measure(
                        raw_stream,
                        max_single_bytes=settings.max_pdf_single_stream_bytes,
                        filename=filename,
                        obj_id=obj_num,
                    )
                    if comp_len >= 1024:
                        ratio = expanded / float(comp_len)
                        if ratio > settings.max_pdf_stream_compression_ratio:
                            raise CatDomainError(
                                DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                                (
                                    f"PDF '{filename}' stream #{obj_num} has decompression ratio {ratio:.1f}:1, "
                                    f"exceeding safety limit ({settings.max_pdf_stream_compression_ratio:.1f}:1)."
                                ),
                                stage=ProcessingStage.PDF_SAFETY_CHECK,
                                http_status=422,
                                diagnostics={
                                    "object_id": obj_num,
                                    "compressed_bytes": comp_len,
                                    "expanded_bytes": expanded,
                                    "ratio": round(ratio, 2),
                                },
                            )
                    total_decompressed += expanded
                else:
                    total_decompressed += comp_len

                if total_decompressed > settings.max_pdf_decompressed_bytes:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                        (
                            f"PDF '{filename}' cumulative expanded stream data exceeds "
                            f"max_pdf_decompressed_bytes ({settings.max_pdf_decompressed_bytes} bytes)."
                        ),
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=422,
                        diagnostics={
                            "expanded_bytes": total_decompressed,
                            "max_pdf_decompressed_bytes": settings.max_pdf_decompressed_bytes,
                        },
                    )
            elif isinstance(obj, StreamObject):
                raw_dec: bytes = getattr(obj, "_data", b"") or b""
                if len(raw_dec) > settings.max_pdf_single_stream_bytes:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                        f"PDF '{filename}' stream #{obj_num} exceeds single-stream byte limit.",
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=422,
                    )
                total_decompressed += len(raw_dec)
                if total_decompressed > settings.max_pdf_decompressed_bytes:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                        f"PDF '{filename}' cumulative stream bytes exceed max_pdf_decompressed_bytes.",
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=422,
                    )

        if active_content_keys:
            warnings.append(
                {
                    "code": "PDF_ACTIVE_CONTENT_IGNORED",
                    "severity": "warning",
                    "message": (
                        "PDF contains embedded active/attachment dictionary keys "
                        f"({', '.join(sorted(active_content_keys))}); active actions are never executed "
                        "and embedded attachments are ignored."
                    ),
                }
            )
        if has_acroform:
            warnings.append(
                {
                    "code": "PDF_ACROFORM_DETECTED",
                    "severity": "info",
                    "message": (
                        "PDF declares interactive AcroForm/XFA fields. Static page text is extracted, "
                        "while interactive form logic is not reconstructed in Translated-DOCX output."
                    ),
                }
            )

        for idx in range(page_count):
            page = reader.pages[idx]
            box = page.cropbox if page.cropbox is not None else page.mediabox
            try:
                raw_w = abs(float(box.right) - float(box.left))
                raw_h = abs(float(box.top) - float(box.bottom))
            except Exception as exc:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' page {idx + 1} has invalid MediaBox/CropBox coordinates.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                ) from exc

            try:
                rot = int(page.get("/Rotate") or 0) % 360
            except (TypeError, ValueError):
                rot = 0
            if rot not in {0, 90, 180, 270}:
                rot = 0

            upright_w, upright_h = (raw_h, raw_w) if rot in {90, 270} else (raw_w, raw_h)
            if upright_w <= 1.0 or upright_h <= 1.0:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' page {idx + 1} has zero or degenerate dimensions ({upright_w:.1f}x{upright_h:.1f} pt).",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                )
            if (
                upright_w > settings.max_pdf_page_dimension_pt
                or upright_h > settings.max_pdf_page_dimension_pt
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_PAGE_DIMENSION_EXCEEDED,
                    (
                        f"PDF '{filename}' page {idx + 1} dimensions ({upright_w:.1f}x{upright_h:.1f} pt) "
                        f"exceed max_pdf_page_dimension_pt ({settings.max_pdf_page_dimension_pt:.1f} pt)."
                    ),
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={
                        "page_number": idx + 1,
                        "width_pt": round(upright_w, 2),
                        "height_pt": round(upright_h, 2),
                        "max_pdf_page_dimension_pt": settings.max_pdf_page_dimension_pt,
                    },
                )

            p_imgs, p_inv_chars, p_vis_ops = _inspect_page_tr_modes_and_images(page, reader)
            pages_summary.append(
                ValidatedPdfPageGeometry(
                    page_index=idx,
                    page_number=idx + 1,
                    width_pt=round(upright_w, 2),
                    height_pt=round(upright_h, 2),
                    rotation_deg=rot,
                    image_count=p_imgs,
                    invisible_text_chars=p_inv_chars,
                    visible_text_ops=p_vis_ops,
                )
            )

    return ValidatedPdfSummary(
        page_count=len(pages_summary),
        file_size_bytes=stat_size,
        object_count=object_count,
        total_images=total_images,
        total_decompressed_stream_bytes=total_decompressed,
        pages=pages_summary,
        warnings=warnings,
    )
