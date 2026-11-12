"""Hardened PDF structural, encryption, dimension, image-pixel, and stream-filter guard.

Implements Phase 4 Security Boundaries (`Report §10.1–10.3, §24.1`):
- Enforces `%PDF-` header signature, non-empty size, upload byte ceiling, and `%%EOF` trailer presence
- Rejects password-protected / encrypted PDFs deterministically (`PDF_ENCRYPTED_UNSUPPORTED`)
- Enforces indirect object count ceiling (`max_pdf_objects`) prior to page-tree or content-stream traversal
- Inspects all PDF stream filters and filter chains (`/FlateDecode` & `/Fl`, `/LZWDecode` & `/LZW`,
  `/ASCII85Decode` & `/A85`, `/ASCIIHexDecode` & `/AHx`, `/RunLengthDecode` & `/RL`, and terminal
  `/Subtype /Image` codecs `/DCTDecode` & `/DCT`, `/JPXDecode`, `/CCITTFaxDecode` & `/CCF`, `/JBIG2Decode`)
- Enforces bounded, incremental decoded-size accounting per stream (`max_pdf_single_stream_bytes`),
  cumulatively across all streams (`max_pdf_decompressed_bytes`), and by expansion ratio
  (`max_pdf_stream_compression_ratio`) BEFORE `pypdf` content parsing or `pdfplumber`/`pdfminer.six`
  extraction processes those streams
- Rejects unsupported, external, ambiguous, or unsafe stream filter combinations with structured
  `PDF_UNSUPPORTED_STREAM_FILTER` diagnostics rather than silently treating compressed bytes as decoded content
- Enforces page count (`max_pdf_pages`), per-page MediaBox/CropBox dimension bounds (`max_pdf_page_dimension_pt`),
  embedded/inline image count (`max_pdf_images_total`), and single-image pixel bounds (`max_pdf_image_pixels`)
- Flags `/JS`, `/JavaScript`, `/Launch`, `/RichMedia`, `/EmbeddedFiles`, and `/AcroForm` dictionaries as
  non-executed structured warnings so operators and linguists have honest inventory visibility
"""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pypdf
from pypdf._configuration import apply_configuration
from pypdf.errors import LimitReachedError, PdfReadError, PdfStreamError, PyPdfError
from pypdf.filters import FlateDecode as _PypdfFlateDecode
from pypdf.generic import (
    ArrayObject,
    ContentStream,
    DecodedStreamObject,
    DictionaryObject,
    EncodedStreamObject,
    IndirectObject,
    NameObject,
    NullObject,
    StreamObject,
    read_object,
)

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

_PDF_WHITESPACE_BYTES = b"\x00\t\n\x0c\r "
_STREAM_SLICE_BYTES = 32_768
_ASCII85_SLICE_BYTES = 16_384

FLATE_FILTERS: frozenset[str] = frozenset({"/FlateDecode", "/Fl"})
LZW_FILTERS: frozenset[str] = frozenset({"/LZWDecode", "/LZW"})
ASCII85_FILTERS: frozenset[str] = frozenset({"/ASCII85Decode", "/A85"})
ASCIIHEX_FILTERS: frozenset[str] = frozenset({"/ASCIIHexDecode", "/AHx"})
RUNLENGTH_FILTERS: frozenset[str] = frozenset({"/RunLengthDecode", "/RL"})

BYTE_STREAM_FILTERS: frozenset[str] = (
    FLATE_FILTERS | LZW_FILTERS | ASCII85_FILTERS | ASCIIHEX_FILTERS | RUNLENGTH_FILTERS
)
TERMINAL_IMAGE_FILTERS: frozenset[str] = frozenset(
    {"/DCTDecode", "/DCT", "/JPXDecode", "/CCITTFaxDecode", "/CCF", "/JBIG2Decode"}
)
ALL_SUPPORTED_FILTERS: frozenset[str] = BYTE_STREAM_FILTERS | TERMINAL_IMAGE_FILTERS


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


def _resolve_pdf_obj(val: Any, *, filename: str, context: str) -> Any:
    """Safely dereference indirect PDF objects without unbounded recursion."""
    seen_ids: set[tuple[int, int]] = set()
    cur = val
    while isinstance(cur, IndirectObject):
        ref_key = (int(cur.idnum), int(cur.generation))
        if ref_key in seen_ids or len(seen_ids) > 32:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"Circular or excessively deep indirect reference in {context} of '{filename}'.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={"context": context, "object_id": ref_key[0]},
            )
        seen_ids.add(ref_key)
        try:
            cur = cur.get_object()
        except CatDomainError:
            raise
        except Exception as exc:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"Corrupt indirect reference in {context} of '{filename}'.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={"context": context, "reason": str(exc)[:160]},
            ) from exc
    return cur


def _raise_stream_limit_exceeded(
    *,
    filename: str,
    obj_id: int,
    filter_name: str,
    filter_chain: list[str],
    stage_index: int,
    compressed_bytes: int,
    decoded_so_far: int,
    single_limit: int,
    prior_cumulative: int,
    cumulative_limit: int,
) -> None:
    exceeded_single = decoded_so_far > single_limit
    if exceeded_single:
        msg = (
            f"PDF '{filename}' contains a stream (object #{obj_id}, filter {filter_name}) "
            f"exceeding single-stream decoded byte limit ({single_limit} bytes)."
        )
    else:
        msg = (
            f"PDF '{filename}' cumulative decoded stream bytes "
            f"({prior_cumulative + decoded_so_far} bytes at object #{obj_id}) exceed "
            f"max_pdf_decompressed_bytes ({cumulative_limit} bytes)."
        )
    raise CatDomainError(
        DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
        msg,
        stage=ProcessingStage.PDF_SAFETY_CHECK,
        http_status=422,
        recovery_hint="Re-save or optimize the PDF without oversized compressed streams.",
        diagnostics={
            "object_id": obj_id,
            "filter": filter_name,
            "filter_chain": filter_chain,
            "stage_index": stage_index,
            "compressed_bytes": compressed_bytes,
            "decoded_bytes_observed": decoded_so_far,
            "max_single_stream_bytes": single_limit,
            "cumulative_decompressed_bytes_prior": prior_cumulative,
            "max_pdf_decompressed_bytes": cumulative_limit,
            "limit_kind": "single_stream" if exceeded_single else "cumulative_streams",
        },
    )


def _extract_stream_filters_and_parms(
    stream_obj: DictionaryObject,
    *,
    filename: str,
    obj_id: int,
    max_chain_depth: int,
    allow_inline_abbreviations: bool = False,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Extract and validate `/Filter` and `/DecodeParms` on a PDF stream dictionary."""
    if not allow_inline_abbreviations:
        for forbidden_ext_key in ("/FFilter", "/FDecodeParms", "/F"):
            if forbidden_ext_key in stream_obj:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                    (
                        f"PDF '{filename}' stream #{obj_id} declares '{forbidden_ext_key}' "
                        "(external or ambiguous file-stream specification), which is not permitted."
                    ),
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    recovery_hint="Embed all PDF resources directly using standard internal `/Filter` entries.",
                    diagnostics={
                        "object_id": obj_id,
                        "forbidden_key": forbidden_ext_key,
                        "reason": "external_or_ambiguous_file_stream_filter",
                    },
                )
        if "/DP" in stream_obj:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                (
                    f"PDF '{filename}' indirect stream #{obj_id} uses inline-only '/DP' key "
                    "instead of '/DecodeParms'."
                ),
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={"object_id": obj_id, "reason": "ambiguous_inline_dp_on_indirect_stream"},
            )

    raw_flt_val = (
        stream_obj.get("/F", stream_obj.get("/Filter"))
        if allow_inline_abbreviations
        else stream_obj.get("/Filter")
    )
    resolved_flt = _resolve_pdf_obj(raw_flt_val, filename=filename, context=f"stream #{obj_id} /Filter")

    filters: list[str] = []
    if resolved_flt is None or isinstance(resolved_flt, NullObject):
        filters = []
    elif isinstance(resolved_flt, NameObject):
        fname = str(resolved_flt)
        if not fname.startswith("/"):
            raise CatDomainError(
                DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                f"PDF '{filename}' stream #{obj_id} has invalid filter name '{fname}'.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={"object_id": obj_id, "reason": "invalid_filter_name"},
            )
        filters = [fname]
    elif isinstance(resolved_flt, (ArrayObject, list, tuple)):
        for item in resolved_flt:
            item_res = _resolve_pdf_obj(item, filename=filename, context=f"stream #{obj_id} /Filter array")
            if not isinstance(item_res, NameObject) or not str(item_res).startswith("/"):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                    f"PDF '{filename}' stream #{obj_id} contains a non-Name entry in '/Filter'.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={"object_id": obj_id, "reason": "invalid_filter_entry_type"},
                )
            filters.append(str(item_res))
    else:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            f"PDF '{filename}' stream #{obj_id} has malformed '/Filter' type ({type(resolved_flt).__name__}).",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={"object_id": obj_id, "reason": "invalid_filter_specification"},
        )

    if len(filters) > max_chain_depth:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            (
                f"PDF '{filename}' stream #{obj_id} chains {len(filters)} filters, "
                f"exceeding max_pdf_filter_chain_depth ({max_chain_depth})."
            ),
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={
                "object_id": obj_id,
                "filters": filters,
                "max_filter_chain_depth": max_chain_depth,
                "reason": "filter_chain_depth_exceeded",
            },
        )

    raw_dp_val = (
        stream_obj.get("/DP", stream_obj.get("/DecodeParms"))
        if allow_inline_abbreviations
        else stream_obj.get("/DecodeParms")
    )
    resolved_dp = _resolve_pdf_obj(raw_dp_val, filename=filename, context=f"stream #{obj_id} /DecodeParms")

    if not filters:
        if resolved_dp is None or isinstance(resolved_dp, NullObject):
            return [], []
        if isinstance(resolved_dp, DictionaryObject) and len(resolved_dp) == 0:
            return [], []
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            f"PDF '{filename}' stream #{obj_id} specifies '/DecodeParms' without any '/Filter'.",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={"object_id": obj_id, "reason": "decode_parms_without_filter"},
        )

    params_list: list[dict[str, Any]] = []
    if resolved_dp is None or isinstance(resolved_dp, NullObject):
        params_list = [{} for _ in filters]
    elif isinstance(resolved_dp, DictionaryObject):
        if len(filters) == 1:
            params_list = [dict(resolved_dp)]
        elif len(resolved_dp) == 0:
            params_list = [{} for _ in filters]
        else:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                (
                    f"PDF '{filename}' stream #{obj_id} chains {len(filters)} filters but provides "
                    "a single non-empty '/DecodeParms' dictionary instead of a matching array."
                ),
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={
                    "object_id": obj_id,
                    "filters": filters,
                    "reason": "decode_parms_array_required_for_filter_chain",
                },
            )
    elif isinstance(resolved_dp, (ArrayObject, list, tuple)):
        if len(resolved_dp) != len(filters):
            raise CatDomainError(
                DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                (
                    f"PDF '{filename}' stream #{obj_id} '/DecodeParms' array length ({len(resolved_dp)}) "
                    f"does not match '/Filter' array length ({len(filters)})."
                ),
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={
                    "object_id": obj_id,
                    "filters": filters,
                    "decode_parms_len": len(resolved_dp),
                    "reason": "decode_parms_length_mismatch",
                },
            )
        for p_item in resolved_dp:
            p_res = _resolve_pdf_obj(
                p_item,
                filename=filename,
                context=f"stream #{obj_id} /DecodeParms element",
            )
            if p_res is None or isinstance(p_res, NullObject):
                params_list.append({})
            elif isinstance(p_res, DictionaryObject):
                params_list.append(dict(p_res))
            else:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                    f"PDF '{filename}' stream #{obj_id} contains an invalid '/DecodeParms' array element.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={"object_id": obj_id, "reason": "invalid_decode_parms_element"},
                )
    else:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            f"PDF '{filename}' stream #{obj_id} has invalid '/DecodeParms' type.",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={"object_id": obj_id, "reason": "invalid_decode_parms_type"},
        )

    return filters, params_list


def _bounded_ascii_hex_decode(
    data: bytes,
    *,
    stage_ceiling: int,
    filename: str,
    obj_id: int,
    filter_name: str,
    filter_chain: list[str],
    stage_index: int,
    raw_compressed_bytes: int,
    single_limit: int,
    prior_cumulative: int,
    cumulative_limit: int,
) -> bytes:
    """Incrementally decode `/ASCIIHexDecode` (`/AHx`) with strict output byte accounting."""
    eod = data.find(b">")
    if eod >= 0 and data[eod + 1:].strip(_PDF_WHITESPACE_BYTES):
        raise CatDomainError(
            DiagnosticErrorCode.PDF_MALFORMED, "Trailing data after ASCIIHex EOD.",
            stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
        )
    work_end = eod if eod >= 0 else len(data)
    out = bytearray()
    carry = b""
    offset = 0

    while offset < work_end:
        piece = data[offset : min(offset + _STREAM_SLICE_BYTES, work_end)]
        offset += _STREAM_SLICE_BYTES
        stripped = carry + piece.translate(None, _PDF_WHITESPACE_BYTES)
        if not stripped:
            carry = b""
            continue
        if len(stripped) % 2 == 1:
            carry = stripped[-1:]
            even_hex = stripped[:-1]
        else:
            carry = b""
            even_hex = stripped

        if even_hex:
            new_len = len(out) + (len(even_hex) // 2)
            if new_len > stage_ceiling:
                _raise_stream_limit_exceeded(
                    filename=filename,
                    obj_id=obj_id,
                    filter_name=filter_name,
                    filter_chain=filter_chain,
                    stage_index=stage_index,
                    compressed_bytes=raw_compressed_bytes,
                    decoded_so_far=new_len,
                    single_limit=single_limit,
                    prior_cumulative=prior_cumulative,
                    cumulative_limit=cumulative_limit,
                )
            try:
                out.extend(binascii.unhexlify(even_hex))
            except binascii.Error as exc:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' stream #{obj_id} contains invalid hexadecimal data in {filter_name}.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                    diagnostics={"object_id": obj_id, "filter": filter_name},
                ) from exc

    if carry:
        if len(out) + 1 > stage_ceiling:
            _raise_stream_limit_exceeded(
                filename=filename,
                obj_id=obj_id,
                filter_name=filter_name,
                filter_chain=filter_chain,
                stage_index=stage_index,
                compressed_bytes=raw_compressed_bytes,
                decoded_so_far=len(out) + 1,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative,
                cumulative_limit=cumulative_limit,
            )
        try:
            out.extend(binascii.unhexlify(carry + b"0"))
        except binascii.Error as exc:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"PDF '{filename}' stream #{obj_id} contains invalid trailing nibble in {filter_name}.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={"object_id": obj_id, "filter": filter_name},
            ) from exc

    return bytes(out)


def _bounded_ascii85_decode(
    data: bytes,
    *,
    stage_ceiling: int,
    filename: str,
    obj_id: int,
    filter_name: str,
    filter_chain: list[str],
    stage_index: int,
    raw_compressed_bytes: int,
    single_limit: int,
    prior_cumulative: int,
    cumulative_limit: int,
) -> bytes:
    """Incrementally decode `/ASCII85Decode` (`/A85`) with strict output byte accounting."""
    # Skip leading PDF whitespace and optional Adobe `<~` prefix before scanning for closing `~>` EOD
    work_start = 0
    n_raw = len(data)
    while work_start < n_raw and data[work_start] in _PDF_WHITESPACE_BYTES:
        work_start += 1
    if data[work_start : work_start + 2] == b"<~":
        work_start += 2

    tilde_pos = data.find(b"~", work_start)
    if tilde_pos >= 0:
        tail_after_tilde = data[tilde_pos + 1 :].lstrip(_PDF_WHITESPACE_BYTES)
        if not tail_after_tilde.startswith(b">"):
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"PDF '{filename}' stream #{obj_id} has malformed '~>' EOD marker in {filter_name}.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={"object_id": obj_id, "filter": filter_name},
            )
        if tail_after_tilde[1:].strip(_PDF_WHITESPACE_BYTES):
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED, "Trailing data after ASCII85 EOD.",
                stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
            )
        work_end = tilde_pos
    else:
        work_end = n_raw

    out = bytearray()
    group = bytearray()
    offset = work_start

    while offset < work_end:
        piece = data[offset : min(offset + _ASCII85_SLICE_BYTES, work_end)]
        offset += _ASCII85_SLICE_BYTES
        stripped = piece.translate(None, _PDF_WHITESPACE_BYTES)
        if not stripped:
            continue

        # Fast C-backed path when aligned at group start and no 'z' zero-run shorthand is present
        if not group and b"z" not in stripped:
            full_len = (len(stripped) // 5) * 5
            if full_len > 0:
                projected = len(out) + (full_len // 5) * 4
                if projected > stage_ceiling:
                    _raise_stream_limit_exceeded(
                        filename=filename,
                        obj_id=obj_id,
                        filter_name=filter_name,
                        filter_chain=filter_chain,
                        stage_index=stage_index,
                        compressed_bytes=raw_compressed_bytes,
                        decoded_so_far=projected,
                        single_limit=single_limit,
                        prior_cumulative=prior_cumulative,
                        cumulative_limit=cumulative_limit,
                    )
                try:
                    out.extend(base64.a85decode(stripped[:full_len], adobe=False))
                except ValueError as exc:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_MALFORMED,
                        f"PDF '{filename}' stream #{obj_id} contains invalid data in {filter_name}.",
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=400,
                        diagnostics={"object_id": obj_id, "filter": filter_name},
                    ) from exc
            group.extend(stripped[full_len:])
            continue

        for b in stripped:
            if b == 122:  # 'z' -> 4 zero bytes
                if group:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_MALFORMED,
                        f"PDF '{filename}' stream #{obj_id} has 'z' inside a 5-tuple in {filter_name}.",
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=400,
                        diagnostics={"object_id": obj_id, "filter": filter_name},
                    )
                if len(out) + 4 > stage_ceiling:
                    _raise_stream_limit_exceeded(
                        filename=filename,
                        obj_id=obj_id,
                        filter_name=filter_name,
                        filter_chain=filter_chain,
                        stage_index=stage_index,
                        compressed_bytes=raw_compressed_bytes,
                        decoded_so_far=len(out) + 4,
                        single_limit=single_limit,
                        prior_cumulative=prior_cumulative,
                        cumulative_limit=cumulative_limit,
                    )
                out.extend(b"\x00\x00\x00\x00")
            elif 33 <= b <= 117:
                group.append(b)
                if len(group) == 5:
                    val = (
                        ((((group[0] - 33) * 85 + (group[1] - 33)) * 85 + (group[2] - 33)) * 85 + (group[3] - 33))
                        * 85
                        + (group[4] - 33)
                    )
                    if val > 0xFFFFFFFF:
                        raise CatDomainError(
                            DiagnosticErrorCode.PDF_MALFORMED,
                            f"PDF '{filename}' stream #{obj_id} has 32-bit overflow in {filter_name}.",
                            stage=ProcessingStage.PDF_SAFETY_CHECK,
                            http_status=400,
                            diagnostics={"object_id": obj_id, "filter": filter_name},
                        )
                    if len(out) + 4 > stage_ceiling:
                        _raise_stream_limit_exceeded(
                            filename=filename,
                            obj_id=obj_id,
                            filter_name=filter_name,
                            filter_chain=filter_chain,
                            stage_index=stage_index,
                            compressed_bytes=raw_compressed_bytes,
                            decoded_so_far=len(out) + 4,
                            single_limit=single_limit,
                            prior_cumulative=prior_cumulative,
                            cumulative_limit=cumulative_limit,
                        )
                    out.extend(val.to_bytes(4, "big"))
                    group.clear()
            else:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' stream #{obj_id} contains out-of-range byte 0x{b:02x} in {filter_name}.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                    diagnostics={"object_id": obj_id, "filter": filter_name},
                )

    if group:
        if len(group) == 1:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"PDF '{filename}' stream #{obj_id} ends with an invalid 1-byte remainder in {filter_name}.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={"object_id": obj_id, "filter": filter_name},
            )
        rem_bytes = len(group) - 1
        if len(out) + rem_bytes > stage_ceiling:
            _raise_stream_limit_exceeded(
                filename=filename,
                obj_id=obj_id,
                filter_name=filter_name,
                filter_chain=filter_chain,
                stage_index=stage_index,
                compressed_bytes=raw_compressed_bytes,
                decoded_so_far=len(out) + rem_bytes,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative,
                cumulative_limit=cumulative_limit,
            )
        padded = bytes(group) + (b"u" * (5 - len(group)))
        val = (
            ((((padded[0] - 33) * 85 + (padded[1] - 33)) * 85 + (padded[2] - 33)) * 85 + (padded[3] - 33))
            * 85
            + (padded[4] - 33)
        )
        if val > 0xFFFFFFFF:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"PDF '{filename}' stream #{obj_id} has final-group overflow in {filter_name}.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={"object_id": obj_id, "filter": filter_name},
            )
        out.extend(val.to_bytes(4, "big")[:rem_bytes])

    return bytes(out)


def _validate_and_apply_predictor(
    data: bytes,
    params: dict[str, Any],
    *,
    reconstruct_bytes: bool,
    filename: str,
    obj_id: int,
    filter_name: str,
) -> tuple[bytes, int]:
    """Validate TIFF/PNG `/Predictor` parameters and reconstruct bytes when chained."""
    if not params or "/Predictor" not in params:
        return data, len(data)

    raw_pred = _resolve_pdf_obj(params.get("/Predictor"), filename=filename, context=f"stream #{obj_id} /Predictor")
    if not isinstance(raw_pred, int) or isinstance(raw_pred, bool):
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            f"PDF '{filename}' stream #{obj_id} has non-integer '/Predictor' in {filter_name}.",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={"object_id": obj_id, "filter": filter_name, "reason": "invalid_predictor"},
        )
    predictor = int(raw_pred)
    if predictor == 1:
        return data, len(data)
    if predictor != 2 and not (10 <= predictor <= 15):
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            f"PDF '{filename}' stream #{obj_id} uses unsupported '/Predictor' ({predictor}) in {filter_name}.",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={"object_id": obj_id, "filter": filter_name, "predictor": predictor},
        )

    def _int_param(key: str, default: int) -> int:
        val = _resolve_pdf_obj(params.get(key, default), filename=filename, context=f"stream #{obj_id} {key}")
        if not isinstance(val, int) or isinstance(val, bool) or val < 1:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                f"PDF '{filename}' stream #{obj_id} has invalid '{key}' ({val!r}) in {filter_name} predictor.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={"object_id": obj_id, "filter": filter_name, "parameter": key},
            )
        return int(val)

    columns = _int_param("/Columns", 1)
    colors = _int_param("/Colors", 1)
    bpc = _int_param("/BitsPerComponent", 8)
    if columns > 250_000 or colors > 16 or bpc not in {1, 2, 4, 8, 16}:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            (
                f"PDF '{filename}' stream #{obj_id} predictor geometry "
                f"(Columns={columns}, Colors={colors}, BPC={bpc}) is outside supported bounds."
            ),
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={
                "object_id": obj_id,
                "filter": filter_name,
                "columns": columns,
                "colors": colors,
                "bits_per_component": bpc,
            },
        )

    raw_row_bytes = (columns * colors * bpc + 7) // 8
    if raw_row_bytes <= 0 or raw_row_bytes > 4_000_000:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            f"PDF '{filename}' stream #{obj_id} predictor row length ({raw_row_bytes}) exceeds safety bounds.",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={"object_id": obj_id, "filter": filter_name, "row_bytes": raw_row_bytes},
        )

    if not data:
        return b"", 0

    if predictor == 2:
        if not reconstruct_bytes:
            return data, len(data)
        bpp = max(1, (colors * bpc + 7) // 8)
        buf = bytearray(data)
        for i in range(len(buf)):
            if (i % raw_row_bytes) >= bpp:
                buf[i] = (buf[i] + buf[i - bpp]) & 0xFF
        return bytes(buf), len(buf)

    # PNG predictors 10..15: validate per-row filter byte (0..4)
    png_row_len = raw_row_bytes + 1
    rem = len(data) % png_row_len
    if rem:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_MALFORMED,
            f"PDF '{filename}' stream #{obj_id} has an incomplete PNG predictor row.",
            stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
        )
    padded = data
    for row_offset in range(0, len(padded), png_row_len):
        fbyte = padded[row_offset]
        if fbyte > 4:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"PDF '{filename}' stream #{obj_id} has invalid PNG predictor row filter byte ({fbyte}).",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={"object_id": obj_id, "filter": filter_name, "png_filter_byte": fbyte},
            )

    post_len = (len(padded) // png_row_len) * raw_row_bytes
    if not reconstruct_bytes:
        return b"", post_len

    reconstructed = _PypdfFlateDecode._decode_png_prediction(padded, columns, png_row_len)
    return reconstructed, len(reconstructed)


def _bounded_flate_decode(
    data: bytes,
    params: dict[str, Any],
    *,
    reconstruct_bytes: bool,
    stage_ceiling: int,
    filename: str,
    obj_id: int,
    filter_name: str,
    filter_chain: list[str],
    stage_index: int,
    raw_compressed_bytes: int,
    single_limit: int,
    prior_cumulative: int,
    cumulative_limit: int,
) -> tuple[bytes, int]:
    """Incrementally decompress `/FlateDecode` (`/Fl`) with strict output byte accounting."""
    last_zlib_err: Exception | None = None
    # A recognized zlib header MUST validate its checksum; never retry corrupt zlib as raw.
    wrapped = len(data) >= 2 and data[0] & 15 == 8 and (data[0] * 256 + data[1]) % 31 == 0
    for wbits in ((zlib.MAX_WBITS,) if wrapped else (-zlib.MAX_WBITS,)):
        decomp = zlib.decompressobj(wbits)
        out = bytearray()
        offset = 0
        try:
            while offset < len(data):
                piece = data[offset : offset + _STREAM_SLICE_BYTES]
                offset += len(piece)
                budget = stage_ceiling - len(out) + 1
                chunk_out = decomp.decompress(piece, budget)
                out.extend(chunk_out)
                if len(out) > stage_ceiling:
                    _raise_stream_limit_exceeded(
                        filename=filename,
                        obj_id=obj_id,
                        filter_name=filter_name,
                        filter_chain=filter_chain,
                        stage_index=stage_index,
                        compressed_bytes=raw_compressed_bytes,
                        decoded_so_far=len(out),
                        single_limit=single_limit,
                        prior_cumulative=prior_cumulative,
                        cumulative_limit=cumulative_limit,
                    )
                while decomp.unconsumed_tail and not decomp.eof:
                    budget = stage_ceiling - len(out) + 1
                    more = decomp.decompress(decomp.unconsumed_tail, budget)
                    out.extend(more)
                    if len(out) > stage_ceiling:
                        _raise_stream_limit_exceeded(
                            filename=filename,
                            obj_id=obj_id,
                            filter_name=filter_name,
                            filter_chain=filter_chain,
                            stage_index=stage_index,
                            compressed_bytes=raw_compressed_bytes,
                            decoded_so_far=len(out),
                            single_limit=single_limit,
                            prior_cumulative=prior_cumulative,
                            cumulative_limit=cumulative_limit,
                        )
                    if not more:
                        break

            # flush(length) only sizes its initial allocation: it is NOT an output cap.
            # All output must come through decompress(..., max_length), including buffered output.
            if not decomp.eof:
                raise zlib.error("Incomplete compressed stream (missing EOF/checksum)")
            trailing = decomp.unused_data + data[offset:]
            if trailing.strip(_PDF_WHITESPACE_BYTES):
                raise zlib.error("Non-whitespace trailing data after compressed EOF")

            raw_decompressed_len = len(out)
            post_bytes, post_len = _validate_and_apply_predictor(
                bytes(out),
                params,
                reconstruct_bytes=reconstruct_bytes,
                filename=filename,
                obj_id=obj_id,
                filter_name=filter_name,
            )
            return post_bytes, max(raw_decompressed_len, post_len)
        except CatDomainError:
            raise
        except zlib.error as exc:
            last_zlib_err = exc
            continue

    raise CatDomainError(
        DiagnosticErrorCode.PDF_MALFORMED,
        f"PDF '{filename}' stream #{obj_id} contains corrupt or undecodable {filter_name} data.",
        stage=ProcessingStage.PDF_SAFETY_CHECK,
        http_status=400,
        diagnostics={
            "object_id": obj_id,
            "filter": filter_name,
            "filter_chain": filter_chain,
            "reason": str(last_zlib_err)[:160] if last_zlib_err else "zlib_decode_failed",
        },
    )


def _bounded_lzw_decode(
    data: bytes,
    params: dict[str, Any],
    *,
    reconstruct_bytes: bool,
    stage_ceiling: int,
    filename: str,
    obj_id: int,
    filter_name: str,
    filter_chain: list[str],
    stage_index: int,
    raw_compressed_bytes: int,
    single_limit: int,
    prior_cumulative: int,
    cumulative_limit: int,
) -> tuple[bytes, int]:
    """Incrementally decompress `/LZWDecode` (`/LZW`) per ISO 32000-1 §7.4.4.2 with strict byte limits."""
    raw_ec = _resolve_pdf_obj(
        params.get("/EarlyChange", 1) if params else 1,
        filename=filename,
        context=f"stream #{obj_id} /EarlyChange",
    )
    if not isinstance(raw_ec, int) or isinstance(raw_ec, bool) or raw_ec not in {0, 1}:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            f"PDF '{filename}' stream #{obj_id} has unsupported LZW '/EarlyChange' value ({raw_ec!r}).",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            diagnostics={"object_id": obj_id, "filter": filter_name, "early_change": str(raw_ec)},
        )
    early_change = int(raw_ec)
    bump_10 = 511 if early_change == 1 else 512
    bump_11 = 1023 if early_change == 1 else 1024
    bump_12 = 2047 if early_change == 1 else 2048

    base_literals = [bytes([i]) for i in range(256)]
    table: list[bytes] = base_literals + [b"", b""]
    bits_to_get = 9
    bit_buffer = 0
    bits_in_buffer = 0
    byte_pos = 0
    data_len = len(data)
    prev_entry: bytes | None = None
    out = bytearray()

    while True:
        while bits_in_buffer < bits_to_get and byte_pos < data_len:
            bit_buffer = (bit_buffer << 8) | data[byte_pos]
            byte_pos += 1
            bits_in_buffer += 8

        if bits_in_buffer < bits_to_get:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"PDF '{filename}' stream #{obj_id} has incomplete LZW code or missing EOD.",
                stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
            )

        shift = bits_in_buffer - bits_to_get
        code = (bit_buffer >> shift) & ((1 << bits_to_get) - 1)
        bits_in_buffer = shift
        bit_buffer &= (1 << shift) - 1 if shift > 0 else 0

        if code == 257:  # EOD; only zero padding bits and PDF whitespace may follow.
            if bit_buffer or data[byte_pos:].strip(_PDF_WHITESPACE_BYTES):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' stream #{obj_id} has trailing data after LZW EOD.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
                )
            break
        if code == 256:  # CLEAR_TABLE
            table = base_literals + [b"", b""]
            bits_to_get = 9
            prev_entry = None
            continue

        if prev_entry is None:
            if code >= len(table):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' stream #{obj_id} has out-of-range initial LZW code ({code}).",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                    diagnostics={"object_id": obj_id, "filter": filter_name, "lzw_code": code},
                )
            emitted = table[code]
            projected = len(out) + len(emitted)
            if projected > stage_ceiling:
                _raise_stream_limit_exceeded(
                    filename=filename,
                    obj_id=obj_id,
                    filter_name=filter_name,
                    filter_chain=filter_chain,
                    stage_index=stage_index,
                    compressed_bytes=raw_compressed_bytes,
                    decoded_so_far=projected,
                    single_limit=single_limit,
                    prior_cumulative=prior_cumulative,
                    cumulative_limit=cumulative_limit,
                )
            out.extend(emitted)
            prev_entry = emitted
            continue

        if code < len(table):
            emitted = table[code]
        elif code == len(table):
            emitted = prev_entry + prev_entry[:1]
        else:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                (
                    f"PDF '{filename}' stream #{obj_id} contains corrupt LZW code ({code}) "
                    f"at table size {len(table)}."
                ),
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                diagnostics={
                    "object_id": obj_id,
                    "filter": filter_name,
                    "lzw_code": code,
                    "table_size": len(table),
                },
            )

        projected = len(out) + len(emitted)
        if projected > stage_ceiling:
            _raise_stream_limit_exceeded(
                filename=filename,
                obj_id=obj_id,
                filter_name=filter_name,
                filter_chain=filter_chain,
                stage_index=stage_index,
                compressed_bytes=raw_compressed_bytes,
                decoded_so_far=projected,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative,
                cumulative_limit=cumulative_limit,
            )
        out.extend(emitted)

        if len(table) < 4096:
            table.append(prev_entry + emitted[:1])
            tlen = len(table)
            if tlen == bump_10:
                bits_to_get = 10
            elif tlen == bump_11:
                bits_to_get = 11
            elif tlen == bump_12:
                bits_to_get = 12

        prev_entry = emitted

    raw_decompressed_len = len(out)
    post_bytes, post_len = _validate_and_apply_predictor(
        bytes(out),
        params,
        reconstruct_bytes=reconstruct_bytes,
        filename=filename,
        obj_id=obj_id,
        filter_name=filter_name,
    )
    return post_bytes, max(raw_decompressed_len, post_len)


def _bounded_run_length_decode(
    data: bytes,
    *,
    stage_ceiling: int,
    filename: str,
    obj_id: int,
    filter_name: str,
    filter_chain: list[str],
    stage_index: int,
    raw_compressed_bytes: int,
    single_limit: int,
    prior_cumulative: int,
    cumulative_limit: int,
) -> bytes:
    """Incrementally decode `/RunLengthDecode` (`/RL`) PackBits runs with strict byte limits."""
    out = bytearray()
    idx = 0
    saw_eod = False
    n = len(data)
    while idx < n:
        header_byte = data[idx]
        idx += 1
        if header_byte == 128:  # EOD
            saw_eod = True
            if data[idx:].strip(_PDF_WHITESPACE_BYTES):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' stream #{obj_id} has trailing data after RunLength EOD.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
                )
            break
        if header_byte < 128:
            run_len = header_byte + 1
            if idx + run_len > n:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' stream #{obj_id} has truncated literal run in {filter_name}.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                    diagnostics={"object_id": obj_id, "filter": filter_name},
                )
            projected = len(out) + run_len
            if projected > stage_ceiling:
                _raise_stream_limit_exceeded(
                    filename=filename,
                    obj_id=obj_id,
                    filter_name=filter_name,
                    filter_chain=filter_chain,
                    stage_index=stage_index,
                    compressed_bytes=raw_compressed_bytes,
                    decoded_so_far=projected,
                    single_limit=single_limit,
                    prior_cumulative=prior_cumulative,
                    cumulative_limit=cumulative_limit,
                )
            out.extend(data[idx : idx + run_len])
            idx += run_len
        else:
            if idx >= n:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' stream #{obj_id} is missing repeated byte in {filter_name}.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                    diagnostics={"object_id": obj_id, "filter": filter_name},
                )
            run_len = 257 - header_byte
            projected = len(out) + run_len
            if projected > stage_ceiling:
                _raise_stream_limit_exceeded(
                    filename=filename,
                    obj_id=obj_id,
                    filter_name=filter_name,
                    filter_chain=filter_chain,
                    stage_index=stage_index,
                    compressed_bytes=raw_compressed_bytes,
                    decoded_so_far=projected,
                    single_limit=single_limit,
                    prior_cumulative=prior_cumulative,
                    cumulative_limit=cumulative_limit,
                )
            out.extend(bytes([data[idx]]) * run_len)
            idx += 1

    if not saw_eod:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_MALFORMED,
            f"PDF '{filename}' stream #{obj_id} is missing RunLength EOD.",
            stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
        )

    return bytes(out)


def _inspect_and_measure_pdf_stream(
    stream_obj: StreamObject,
    *,
    filename: str,
    obj_id: int,
    is_image_stream: bool,
    image_width_px: int,
    image_height_px: int,
    prior_cumulative_bytes: int,
    settings: Settings,
    decoded_content: list[bytes] | None = None,
) -> int:
    """Validate stream filter chain and return bounded accounted decoded byte count."""
    raw_stream: bytes = getattr(stream_obj, "_data", b"") or b""
    raw_comp_len = len(raw_stream)
    single_limit = settings.max_pdf_single_stream_bytes
    cumulative_limit = settings.max_pdf_decompressed_bytes
    remaining_cumulative = cumulative_limit - prior_cumulative_bytes

    if remaining_cumulative < 0:
        _raise_stream_limit_exceeded(
            filename=filename,
            obj_id=obj_id,
            filter_name="unfiltered",
            filter_chain=[],
            stage_index=0,
            compressed_bytes=raw_comp_len,
            decoded_so_far=raw_comp_len,
            single_limit=single_limit,
            prior_cumulative=prior_cumulative_bytes,
            cumulative_limit=cumulative_limit,
        )

    filters, params_list = _extract_stream_filters_and_parms(
        stream_obj,
        filename=filename,
        obj_id=obj_id,
        max_chain_depth=settings.max_pdf_filter_chain_depth,
        allow_inline_abbreviations=False,
    )

    stage_ceiling = min(single_limit, remaining_cumulative)

    if not filters:
        if raw_comp_len > stage_ceiling:
            _raise_stream_limit_exceeded(
                filename=filename,
                obj_id=obj_id,
                filter_name="unfiltered",
                filter_chain=[],
                stage_index=0,
                compressed_bytes=raw_comp_len,
                decoded_so_far=raw_comp_len,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative_bytes,
                cumulative_limit=cumulative_limit,
            )
        if decoded_content is not None:
            decoded_content.append(raw_stream)
        return raw_comp_len

    # Pre-validate every filter in the chain before decoding any bytes
    for stage_idx, flt_name in enumerate(filters):
        if flt_name in BYTE_STREAM_FILTERS:
            continue
        if flt_name in TERMINAL_IMAGE_FILTERS:
            if not is_image_stream:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                    (
                        f"PDF '{filename}' stream #{obj_id} applies image-only filter '{flt_name}' "
                        "to a non-image stream."
                    ),
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={
                        "object_id": obj_id,
                        "filter": flt_name,
                        "filters": filters,
                        "reason": "image_filter_on_non_image_stream",
                    },
                )
            if stage_idx != len(filters) - 1:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                    (
                        f"PDF '{filename}' image stream #{obj_id} places terminal image codec "
                        f"'{flt_name}' before downstream filter(s) {filters[stage_idx + 1 :]}."
                    ),
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={
                        "object_id": obj_id,
                        "filter": flt_name,
                        "filters": filters,
                        "reason": "non_terminal_image_filter",
                    },
                )
            continue

        raise CatDomainError(
            DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
            f"PDF '{filename}' stream #{obj_id} uses unsupported stream filter '{flt_name}'.",
            stage=ProcessingStage.PDF_SAFETY_CHECK,
            http_status=422,
            recovery_hint="Re-export the PDF using standard Flate, LZW, ASCII85, ASCIIHex, or standard image filters.",
            diagnostics={
                "object_id": obj_id,
                "filter": flt_name,
                "filters": filters,
                "reason": "unsupported_filter",
            },
        )

    current_bytes = raw_stream
    peak_decoded_bytes = 0
    saw_compression_filter = False
    last_stage_idx = len(filters) - 1

    for stage_idx, (flt_name, stage_params) in enumerate(zip(filters, params_list)):
        has_next_stage = stage_idx < last_stage_idx

        if flt_name in ASCIIHEX_FILTERS:
            current_bytes = _bounded_ascii_hex_decode(
                current_bytes,
                stage_ceiling=stage_ceiling,
                filename=filename,
                obj_id=obj_id,
                filter_name=flt_name,
                filter_chain=filters,
                stage_index=stage_idx,
                raw_compressed_bytes=raw_comp_len,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative_bytes,
                cumulative_limit=cumulative_limit,
            )
            peak_decoded_bytes = max(peak_decoded_bytes, len(current_bytes))

        elif flt_name in ASCII85_FILTERS:
            current_bytes = _bounded_ascii85_decode(
                current_bytes,
                stage_ceiling=stage_ceiling,
                filename=filename,
                obj_id=obj_id,
                filter_name=flt_name,
                filter_chain=filters,
                stage_index=stage_idx,
                raw_compressed_bytes=raw_comp_len,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative_bytes,
                cumulative_limit=cumulative_limit,
            )
            peak_decoded_bytes = max(peak_decoded_bytes, len(current_bytes))

        elif flt_name in FLATE_FILTERS:
            saw_compression_filter = True
            current_bytes, stage_peak = _bounded_flate_decode(
                current_bytes,
                stage_params,
                reconstruct_bytes=has_next_stage or decoded_content is not None,
                stage_ceiling=stage_ceiling,
                filename=filename,
                obj_id=obj_id,
                filter_name=flt_name,
                filter_chain=filters,
                stage_index=stage_idx,
                raw_compressed_bytes=raw_comp_len,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative_bytes,
                cumulative_limit=cumulative_limit,
            )
            peak_decoded_bytes = max(peak_decoded_bytes, stage_peak)

        elif flt_name in LZW_FILTERS:
            saw_compression_filter = True
            current_bytes, stage_peak = _bounded_lzw_decode(
                current_bytes,
                stage_params,
                reconstruct_bytes=has_next_stage or decoded_content is not None,
                stage_ceiling=stage_ceiling,
                filename=filename,
                obj_id=obj_id,
                filter_name=flt_name,
                filter_chain=filters,
                stage_index=stage_idx,
                raw_compressed_bytes=raw_comp_len,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative_bytes,
                cumulative_limit=cumulative_limit,
            )
            peak_decoded_bytes = max(peak_decoded_bytes, stage_peak)

        elif flt_name in RUNLENGTH_FILTERS:
            saw_compression_filter = True
            current_bytes = _bounded_run_length_decode(
                current_bytes,
                stage_ceiling=stage_ceiling,
                filename=filename,
                obj_id=obj_id,
                filter_name=flt_name,
                filter_chain=filter_chain if (filter_chain := filters) else [],
                stage_index=stage_idx,
                raw_compressed_bytes=raw_comp_len,
                single_limit=single_limit,
                prior_cumulative=prior_cumulative_bytes,
                cumulative_limit=cumulative_limit,
            )
            peak_decoded_bytes = max(peak_decoded_bytes, len(current_bytes))

        elif flt_name in {"/DCTDecode", "/DCT"}:
            trimmed = current_bytes.lstrip(_PDF_WHITESPACE_BYTES)
            if trimmed and not trimmed.startswith(b"\xff\xd8"):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' image stream #{obj_id} declares {flt_name} without a valid JPEG SOI header.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                    diagnostics={"object_id": obj_id, "filter": flt_name},
                )
            if len(current_bytes) > stage_ceiling:
                _raise_stream_limit_exceeded(
                    filename=filename,
                    obj_id=obj_id,
                    filter_name=flt_name,
                    filter_chain=filters,
                    stage_index=stage_idx,
                    compressed_bytes=raw_comp_len,
                    decoded_so_far=len(current_bytes),
                    single_limit=single_limit,
                    prior_cumulative=prior_cumulative_bytes,
                    cumulative_limit=cumulative_limit,
                )
            peak_decoded_bytes = max(peak_decoded_bytes, len(current_bytes))

        elif flt_name == "/JPXDecode":
            trimmed = current_bytes.lstrip(_PDF_WHITESPACE_BYTES)
            if trimmed and not trimmed.startswith((b"\x00\x00\x00\x0cjP  ", b"\xff\x4f\xff\x51")):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_MALFORMED,
                    f"PDF '{filename}' image stream #{obj_id} declares /JPXDecode without a valid JPEG2000 header.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=400,
                    diagnostics={"object_id": obj_id, "filter": flt_name},
                )
            if len(current_bytes) > stage_ceiling:
                _raise_stream_limit_exceeded(
                    filename=filename,
                    obj_id=obj_id,
                    filter_name=flt_name,
                    filter_chain=filters,
                    stage_index=stage_idx,
                    compressed_bytes=raw_comp_len,
                    decoded_so_far=len(current_bytes),
                    single_limit=single_limit,
                    prior_cumulative=prior_cumulative_bytes,
                    cumulative_limit=cumulative_limit,
                )
            peak_decoded_bytes = max(peak_decoded_bytes, len(current_bytes))

        elif flt_name in {"/CCITTFaxDecode", "/CCF"}:
            saw_compression_filter = True
            raw_cols = _resolve_pdf_obj(
                stage_params.get("/Columns", image_width_px or 1728),
                filename=filename,
                context=f"stream #{obj_id} /Columns",
            )
            raw_rows = _resolve_pdf_obj(
                stage_params.get("/Rows", 0),
                filename=filename,
                context=f"stream #{obj_id} /Rows",
            )
            if (
                not isinstance(raw_cols, int)
                or isinstance(raw_cols, bool)
                or raw_cols < 1
                or not isinstance(raw_rows, int)
                or isinstance(raw_rows, bool)
                or raw_rows < 0
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                    f"PDF '{filename}' image stream #{obj_id} has invalid CCITT '/Columns' or '/Rows' parameters.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={"object_id": obj_id, "filter": flt_name},
                )
            eff_rows = raw_rows if raw_rows > 0 else max(image_height_px, 1)
            if raw_cols * eff_rows > settings.max_pdf_image_pixels:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_IMAGE_LIMIT_EXCEEDED,
                    (
                        f"PDF '{filename}' CCITT image stream #{obj_id} declares {raw_cols}x{eff_rows} px, "
                        f"exceeding max_pdf_image_pixels ({settings.max_pdf_image_pixels:,} px)."
                    ),
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={
                        "object_id": obj_id,
                        "width_px": raw_cols,
                        "height_px": eff_rows,
                        "max_pdf_image_pixels": settings.max_pdf_image_pixels,
                    },
                )
            ccitt_decoded = ((raw_cols + 7) // 8) * eff_rows
            if ccitt_decoded > stage_ceiling:
                _raise_stream_limit_exceeded(
                    filename=filename,
                    obj_id=obj_id,
                    filter_name=flt_name,
                    filter_chain=filters,
                    stage_index=stage_idx,
                    compressed_bytes=raw_comp_len,
                    decoded_so_far=ccitt_decoded,
                    single_limit=single_limit,
                    prior_cumulative=prior_cumulative_bytes,
                    cumulative_limit=cumulative_limit,
                )
            peak_decoded_bytes = max(peak_decoded_bytes, ccitt_decoded, len(current_bytes))

        elif flt_name == "/JBIG2Decode":
            saw_compression_filter = True
            jbig2_decoded = ((max(image_width_px, 1) + 7) // 8) * max(image_height_px, 1)
            if jbig2_decoded > stage_ceiling:
                _raise_stream_limit_exceeded(
                    filename=filename,
                    obj_id=obj_id,
                    filter_name=flt_name,
                    filter_chain=filters,
                    stage_index=stage_idx,
                    compressed_bytes=raw_comp_len,
                    decoded_so_far=jbig2_decoded,
                    single_limit=single_limit,
                    prior_cumulative=prior_cumulative_bytes,
                    cumulative_limit=cumulative_limit,
                )
            peak_decoded_bytes = max(peak_decoded_bytes, jbig2_decoded, len(current_bytes))

    accounted_bytes = max(peak_decoded_bytes, len(current_bytes))

    if saw_compression_filter:
        ratio = accounted_bytes / float(max(1, raw_comp_len))
        if not is_image_stream:
            if accounted_bytes >= 1_048_576 and ratio > settings.max_pdf_stream_compression_ratio:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                    (
                        f"PDF '{filename}' stream #{obj_id} ({filters}) has decompression ratio {ratio:.1f}:1, "
                        f"exceeding safety limit ({settings.max_pdf_stream_compression_ratio:.1f}:1)."
                    ),
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={
                        "object_id": obj_id,
                        "filter_chain": filters,
                        "compressed_bytes": raw_comp_len,
                        "expanded_bytes": accounted_bytes,
                        "ratio": round(ratio, 2),
                    },
                )
        else:
            # Legitimate solid-white scanned page images can compress >300:1 while staying within
            # their declared raster geometry; reject disguised bombs exceeding declared geometry.
            max_expected_raster_bytes = ((max(image_width_px, 1) * 4 * 2) + 1) * max(image_height_px, 1) + 4096
            if (
                accounted_bytes > max_expected_raster_bytes
                and accounted_bytes >= 262_144
                and ratio > settings.max_pdf_stream_compression_ratio
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                    (
                        f"PDF '{filename}' image stream #{obj_id} expands to {accounted_bytes} bytes "
                        f"({ratio:.1f}:1), exceeding its declared raster geometry."
                    ),
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={
                        "object_id": obj_id,
                        "filter_chain": filters,
                        "compressed_bytes": raw_comp_len,
                        "expanded_bytes": accounted_bytes,
                        "ratio": round(ratio, 2),
                    },
                )

    if decoded_content is not None:
        decoded_content.append(current_bytes)
    return accounted_bytes


class _StrictInlineContentStream(ContentStream):
    """Security-only parser: never use pypdf's heuristic EI recovery.

    The FIRST whitespace-delimited EI is the sole candidate. Byte codecs must validate
    their complete EOD at that boundary. Ambiguous embedded EI is rejected, not skipped.
    Raster codecs without a byte wrapper require a codec-specific boundary parser;
    JPEG has one in pypdf, other opaque codecs must use an ASCII85/Hex wrapper.
    """

    def _read_inline_image(self, stream: Any, parsing_budget: Any) -> dict[str, Any]:
        from pypdf._utils import read_non_whitespace
        from pypdf.generic._data_structures import extract_inline__dct_decode

        settings = DictionaryObject()
        for _ in range(64):
            token = read_non_whitespace(stream)
            if not token:
                raise PdfReadError("Inline dictionary missing ID")
            stream.seek(-1, 1)
            if token == b"I":
                if stream.read(2) != b"ID":
                    raise PdfReadError("Invalid inline ID operator")
                delimiter = stream.read(1)
                if delimiter not in [bytes([c]) for c in _PDF_WHITESPACE_BYTES]:
                    raise PdfReadError("Invalid inline ID delimiter")
                if delimiter == b"\r":
                    nxt = stream.read(1)
                    if nxt not in (b"\n", b""):
                        # Standalone CR: this byte belongs to the encoded image payload.
                        stream.seek(-1, 1)
                    # CRLF is one EOL delimiter (ISO 32000-1 inline-image syntax); b""
                    # means the stream ended immediately after CR and stays at EOF.
                break
            key = read_object(stream, self.pdf, parsing_budget=parsing_budget)
            if not isinstance(key, NameObject) or key in settings:
                raise PdfReadError("Invalid or duplicate inline setting")
            read_non_whitespace(stream)
            stream.seek(-1, 1)
            value = read_object(stream, self.pdf, parsing_budget=parsing_budget)
            if isinstance(value, IndirectObject):
                raise PdfReadError("Indirect inline settings are not permitted")
            settings[key] = value
        else:
            raise PdfReadError("Oversized inline dictionary")

        for short, long in (("/F", "/Filter"), ("/DP", "/DecodeParms"),
                            ("/W", "/Width"), ("/H", "/Height")):
            if short in settings and long in settings:
                raise PdfReadError("Ambiguous inline aliases")
        if any(k in settings for k in ("/FFilter", "/FDecodeParms")):
            raise CatDomainError(
                DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                "External inline image filters are not permitted.",
                stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=422,
            )
        filters, _ = _extract_stream_filters_and_parms(
            settings, filename="inline image", obj_id=-1,
            max_chain_depth=self.guard_settings.max_pdf_filter_chain_depth,
            allow_inline_abbreviations=True,
        )
        for index, name in enumerate(filters):
            if name not in ALL_SUPPORTED_FILTERS or (name in TERMINAL_IMAGE_FILTERS and index != len(filters) - 1):
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                    "Unsupported or non-terminal inline image filter.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=422,
                )
        first = filters[0] if filters else None
        if first in TERMINAL_IMAGE_FILTERS and first not in {"/DCTDecode", "/DCT"}:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                "Opaque inline raster codecs require ASCII85/ASCIIHex framing for unambiguous boundaries.",
                stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=422,
            )
        start = stream.tell()
        rest = stream.getbuffer()[start:]
        # A single candidate, never scan ahead after a decode failure.
        match = re.search(rb"[\x00\t\n\x0c\r ]EI(?=[\x00\t\n\x0c\r ]|$)", rest)
        if match is None:
            raise PdfReadError("Inline image missing delimited EI")
        payload = bytes(rest[:match.start()])
        if first in ASCII85_FILTERS and not payload.rstrip(_PDF_WHITESPACE_BYTES).endswith(b"~>"):
            raise PdfReadError("Inline ASCII85 missing EOD or ambiguous EI")
        if first in ASCIIHEX_FILTERS and not payload.rstrip(_PDF_WHITESPACE_BYTES).endswith(b">"):
            raise PdfReadError("Inline ASCIIHex missing EOD or ambiguous EI")
        if first in {"/DCTDecode", "/DCT"}:
            # Structural JPEG segment parser, NOT pixel decompression. Require agreement with
            # the first EI candidate to prevent parser differential / hidden payloads.
            jpeg_data = extract_inline__dct_decode(stream)
            if jpeg_data != payload.rstrip(_PDF_WHITESPACE_BYTES):
                raise PdfReadError("Ambiguous JPEG inline boundary")
        stream.seek(start + match.end())
        return {"settings": settings, "data": payload, "payload_offset": start}


def _inspect_page_tr_modes_and_images(
    page: pypdf.PageObject,
    reader: pypdf.PdfReader,
    *,
    filename: str,
    page_number: int,
    prior_total_images: int,
    inline_budget: list[int],
    inspected_contents: set[tuple[Any, ...]],
    settings: Settings,
) -> tuple[int, int, int, int]:
    """Return `(page_image_count, inline_image_count_added, invisible_tr3_chars, visible_text_ops)` safely."""
    img_count = 0
    inline_imgs_added = 0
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
            raw_contents = page.raw_get("/Contents")
            refs = raw_contents if isinstance(raw_contents, ArrayObject) else [raw_contents]
            spans = []
            offset = 0
            for ref in refs:
                source = ref.get_object()
                if not isinstance(source, StreamObject):
                    raise PdfReadError("Non-stream content entry")
                source_data = source.get_data()
                key = (ref.idnum, ref.generation) if isinstance(ref, IndirectObject) else (id(ref),)
                spans.append((offset, offset + len(source_data), key))
                offset += len(source_data)
                if isinstance(raw_contents, ArrayObject) and not source_data.endswith(b"\n"):
                    offset += 1
            cs = _StrictInlineContentStream(contents, reader)
            cs.guard_settings = settings
            current_tr = 0
            for operands, operator in cs.operations:
                if operator == b"INLINE IMAGE" and isinstance(operands, dict):
                    inline_settings = operands.get("settings")
                    if isinstance(inline_settings, DictionaryObject):
                        img_count += 1
                        inline_imgs_added += 1
                        if prior_total_images + inline_imgs_added > settings.max_pdf_images_total:
                            raise CatDomainError(
                                DiagnosticErrorCode.PDF_IMAGE_LIMIT_EXCEEDED,
                                (
                                    f"PDF '{filename}' embeds more than {settings.max_pdf_images_total} "
                                    "images (including inline images), exceeding safety bounds."
                                ),
                                stage=ProcessingStage.PDF_SAFETY_CHECK,
                                http_status=422,
                                diagnostics={
                                    "page_number": page_number,
                                    "max_pdf_images_total": settings.max_pdf_images_total,
                                },
                            )
                        try:
                            iw = int(inline_settings.get("/W", inline_settings.get("/Width", 0)) or 0)
                            ih = int(inline_settings.get("/H", inline_settings.get("/Height", 0)) or 0)
                        except (TypeError, ValueError):
                            iw, ih = 0, 0
                        if max(0, iw) * max(0, ih) > settings.max_pdf_image_pixels:
                            raise CatDomainError(
                                DiagnosticErrorCode.PDF_IMAGE_LIMIT_EXCEEDED,
                                (
                                    f"PDF '{filename}' page {page_number} embeds an oversized inline image "
                                    f"({iw}x{ih} px), exceeding max_pdf_image_pixels ({settings.max_pdf_image_pixels:,} px)."
                                ),
                                stage=ProcessingStage.PDF_SAFETY_CHECK,
                                http_status=422,
                                diagnostics={
                                    "page_number": page_number,
                                    "width_px": iw,
                                    "height_px": ih,
                                    "max_pdf_image_pixels": settings.max_pdf_image_pixels,
                                },
                            )
                        if iw <= 0 or ih <= 0:
                            raise PdfReadError("Inline image dimensions must be positive")
                        normalized = StreamObject()
                        normalized.update(inline_settings)
                        for short, long in (("/F", "/Filter"), ("/DP", "/DecodeParms")):
                            if short in normalized:
                                normalized[NameObject(long)] = normalized.pop(short)
                        payload = operands.get("data")
                        if not isinstance(payload, bytes):
                            raise PdfReadError("Missing inline payload")
                        normalized._data = payload
                        # Parent content bytes have already been charged. Replace this payload's
                        # encoded contribution with its peak decoded size, never add both.
                        position = operands["payload_offset"]
                        for span_start, span_end, source_key in spans:
                            if span_start <= position and position + len(payload) <= span_end:
                                payload_key = (*source_key, position - span_start)
                                break
                        else:
                            raise PdfReadError("Inline payload crosses content-stream boundary")
                        if payload_key in inspected_contents:
                            continue
                        inspected_contents.add(payload_key)
                        credit = len(payload)
                        measured = _inspect_and_measure_pdf_stream(
                            normalized, filename=filename, obj_id=-page_number,
                            is_image_stream=True, image_width_px=iw, image_height_px=ih,
                            prior_cumulative_bytes=inline_budget[0] - credit,
                            settings=settings,
                        )
                        inline_budget[0] += max(0, measured - credit)
                elif operator == b"Tr" and operands:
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
    except CatDomainError:
        raise
    except LimitReachedError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
            "PDF content parsing exceeded safety limits.",
            stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=422,
        ) from exc
    except Exception as exc:
        raise CatDomainError(
            DiagnosticErrorCode.PDF_MALFORMED,
            f"PDF '{filename}' has malformed or ambiguous inline/content syntax.",
            stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
        ) from exc

    return img_count, inline_imgs_added, invisible_chars, visible_ops


def validate_pdf_document_safety(
    file_path: Path,
    filename: str,
    settings: Settings,
) -> ValidatedPdfSummary:
    """Validate untrusted PDF structure, encryption, geometry, stream filter chains, and image bounds."""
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

    if (
        header.startswith(ZIP_MAGICS)
        or header.startswith(OLE2_MAGIC)
        or header.startswith(PNG_MAGIC)
        or header.startswith(JPEG_MAGIC)
        or header.startswith(GIF_MAGICS)
        or header.startswith(UTF16_BOMS)
    ):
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

    pypdf_stream_cap = min(settings.max_pdf_single_stream_bytes, settings.max_pdf_decompressed_bytes)

    with (
        fh,
        apply_configuration(
            zlib_maximum_output_length=pypdf_stream_cap,
            lzw_maximum_output_length=pypdf_stream_cap,
            run_length_maximum_output_length=pypdf_stream_cap,
            brotli_maximum_output_length=pypdf_stream_cap,
            jbig2_maximum_output_length=pypdf_stream_cap,
            maximum_declared_stream_length=max(pypdf_stream_cap, settings.max_upload_bytes),
            stream_filters_maximum_length=settings.max_pdf_filter_chain_depth,
            jbig2dec_binary=None,
        ),
    ):
        try:
            reader = pypdf.PdfReader(fh, strict=False)
        except LimitReachedError as exc:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                f"PDF '{filename}' cross-reference or structural stream exceeded safety limits.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={"reason": str(exc)[:180]},
            ) from exc
        except NotImplementedError as exc:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                f"PDF '{filename}' uses an unsupported cross-reference stream filter.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={"reason": str(exc)[:180]},
            ) from exc
        except (PdfReadError, PdfStreamError, PyPdfError, ValueError, KeyError, TypeError, OSError) as exc:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_MALFORMED,
                f"Malformed or unreadable PDF structure in '{filename}'.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=400,
                recovery_hint="Open the PDF in a standard viewer, save a clean copy, and upload again.",
                diagnostics={"reason": str(exc)[:180]},
            ) from exc

        if reader.is_encrypted:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_ENCRYPTED_UNSUPPORTED,
                f"PDF '{filename}' is encrypted or password-protected and cannot be extracted.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                recovery_hint="Remove password/encryption protection from an authorized copy before uploading.",
            )

        # Bound total indirect object count using xref + xref_objStm tables BEFORE traversing pages/streams
        xref_table = getattr(reader, "xref", {}) or {}
        xref_objstm_table = getattr(reader, "xref_objStm", {}) or {}
        resolved_cache = getattr(reader, "resolved_objects", {}) or {}

        direct_refs: list[tuple[int, int]] = []
        for gen_no, gen_map in xref_table.items():
            if isinstance(gen_map, dict):
                g_int = int(gen_no)
                for k in gen_map.keys():
                    if int(k) > 0:
                        direct_refs.append((int(k), g_int))

        for (g_int, k_int) in resolved_cache.keys():
            if int(k_int) > 0:
                direct_refs.append((int(k_int), int(g_int)))

        objstm_refs: list[tuple[int, int]] = [
            (int(k), 0) for k in xref_objstm_table.keys() if int(k) > 0
        ]

        ordered_refs: list[tuple[int, int]] = []
        seen_ref_set: set[tuple[int, int]] = set()
        # Inspect direct xref objects FIRST so all StreamObjects (including /ObjStm containers)
        # are validated for filter chains and expansion limits BEFORE any compressed object inside
        # `/ObjStm` is resolved via `.get_object()`.
        for ref in sorted(set(direct_refs)) + sorted(set(objstm_refs)):
            if ref not in seen_ref_set:
                seen_ref_set.add(ref)
                ordered_refs.append(ref)

        if not ordered_refs:
            ordered_refs = [(i, 0) for i in range(1, min(settings.max_pdf_objects, 2048) + 1)]

        object_count = len(ordered_refs) if (xref_table or xref_objstm_table or resolved_cache) else 0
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

        inspected_count = 0
        active_content_keys: set[str] = set()
        has_acroform = False
        form_refs: list[tuple[int, int]] = []
        type3_fonts: list[DictionaryObject] = []

        for obj_num, gen_num in ordered_refs:
            inspected_count += 1
            if inspected_count > settings.max_pdf_objects:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_OBJECT_LIMIT_EXCEEDED,
                    f"PDF '{filename}' exceeded max_pdf_objects ({settings.max_pdf_objects}) during inspection.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                )
            try:
                obj = reader.get_object(IndirectObject(obj_num, gen_num, reader))
            except LimitReachedError as exc:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                    f"PDF '{filename}' object #{obj_num} exceeded stream decoding limits.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={"object_id": obj_num, "reason": str(exc)[:180]},
                ) from exc
            except NotImplementedError as exc:
                raise CatDomainError(
                    DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER,
                    f"PDF '{filename}' object #{obj_num} uses an unsupported stream filter.",
                    stage=ProcessingStage.PDF_SAFETY_CHECK,
                    http_status=422,
                    diagnostics={"object_id": obj_num, "reason": str(exc)[:180]},
                ) from exc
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
            if isinstance(obj, StreamObject) and (subtype == "/Form" or obj.get("/PatternType") == 1):
                form_refs.append((obj_num, gen_num))
            if subtype == "/Type3":
                type3_fonts.append(obj)
            is_image_stream = subtype == "/Image"
            img_w = 0
            img_h = 0

            if is_image_stream:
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
                    raw_w_obj = _resolve_pdf_obj(obj.get("/Width"), filename=filename, context=f"image #{obj_num} /Width")
                    raw_h_obj = _resolve_pdf_obj(obj.get("/Height"), filename=filename, context=f"image #{obj_num} /Height")
                    img_w = int(raw_w_obj or 0)
                    img_h = int(raw_h_obj or 0)
                except CatDomainError:
                    raise
                except (TypeError, ValueError):
                    img_w, img_h = 0, 0

                if img_w <= 0 or img_h <= 0:
                    raise CatDomainError(
                        DiagnosticErrorCode.PDF_MALFORMED,
                        f"PDF '{filename}' image object #{obj_num} has missing or non-positive dimensions ({img_w}x{img_h}).",
                        stage=ProcessingStage.PDF_SAFETY_CHECK,
                        http_status=400,
                        diagnostics={"object_id": obj_num, "width_px": img_w, "height_px": img_h},
                    )

                pixels = img_w * img_h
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

            if isinstance(obj, (EncodedStreamObject, StreamObject)):
                decoded_content: list[bytes] = []
                expanded = _inspect_and_measure_pdf_stream(
                    obj,
                    filename=filename,
                    obj_id=obj_num,
                    is_image_stream=is_image_stream,
                    image_width_px=img_w,
                    image_height_px=img_h,
                    prior_cumulative_bytes=total_decompressed,
                    settings=settings,
                    decoded_content=decoded_content if not is_image_stream else None,
                )
                if isinstance(obj, EncodedStreamObject) and decoded_content:
                    # Reuse precisely the guarded decoding for content parsing (including aliases
                    # and EarlyChange=0), not pypdf's more permissive decoder. Source is immutable.
                    obj.decoded_self = DecodedStreamObject()
                    obj.decoded_self.set_data(decoded_content[0])
                total_decompressed += expanded
                if total_decompressed > settings.max_pdf_decompressed_bytes:
                    _raise_stream_limit_exceeded(
                        filename=filename,
                        obj_id=obj_num,
                        filter_name="cumulative",
                        filter_chain=[],
                        stage_index=0,
                        compressed_bytes=len(getattr(obj, "_data", b"") or b""),
                        decoded_so_far=expanded,
                        single_limit=settings.max_pdf_single_stream_bytes,
                        prior_cumulative=total_decompressed - expanded,
                        cumulative_limit=settings.max_pdf_decompressed_bytes,
                    )

        # Now that all stream objects and /ObjStm containers have passed bounded filter inspection,
        # safely inspect the page tree and page geometry.
        try:
            page_count = len(reader.pages)
        except CatDomainError:
            raise
        except LimitReachedError as exc:
            raise CatDomainError(
                DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED,
                f"PDF '{filename}' page tree exceeded structural limits.",
                stage=ProcessingStage.PDF_SAFETY_CHECK,
                http_status=422,
                diagnostics={"reason": str(exc)[:180]},
            ) from exc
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

        inline_budget = [total_decompressed]
        inspected_contents: set[tuple[Any, ...]] = set()
        # Forms, tiling patterns and Type3 glyph programs can also carry inline images.
        # Resolve CharProcs only AFTER indirect stream preflight has completed.
        for font in type3_fonts:
            charprocs = _resolve_pdf_obj(font.get("/CharProcs"), filename=filename, context="Type3 CharProcs")
            if isinstance(charprocs, DictionaryObject):
                for ref in charprocs.values():
                    if not isinstance(ref, IndirectObject):
                        raise CatDomainError(
                            DiagnosticErrorCode.PDF_MALFORMED, "Type3 CharProcs must reference stream objects.",
                            stage=ProcessingStage.PDF_SAFETY_CHECK, http_status=400,
                        )
                    form_refs.append((ref.idnum, ref.generation))
        for obj_num, gen_num in dict.fromkeys(form_refs):
            pseudo_page = pypdf.PageObject(reader)
            pseudo_page[NameObject("/Contents")] = IndirectObject(obj_num, gen_num, reader)
            _, added, _, _ = _inspect_page_tr_modes_and_images(
                pseudo_page, reader, filename=filename, page_number=0,
                prior_total_images=total_images, inline_budget=inline_budget,
                inspected_contents=inspected_contents, settings=settings,
            )
            total_images += added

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

            p_imgs, inl_added, p_inv_chars, p_vis_ops = _inspect_page_tr_modes_and_images(
                page,
                reader,
                filename=filename,
                page_number=idx + 1,
                prior_total_images=total_images,
                inline_budget=inline_budget,
                inspected_contents=inspected_contents,
                settings=settings,
            )
            total_images += inl_added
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
        object_count=object_count or inspected_count,
        total_images=total_images,
        total_decompressed_stream_bytes=inline_budget[0],
        pages=pages_summary,
        warnings=warnings,
    )
