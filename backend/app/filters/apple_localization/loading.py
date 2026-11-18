"""Hardened byte loading for Apple localization resources.

Apple ships three unrelated on-disk grammars under three extensions, and each one has a
different encoding story:

* ``.strings`` — OpenStep ("old-style") property-list syntax. Xcode and ``genstrings``
  emit **UTF-16 with a BOM** or **UTF-8**; both are accepted here. Any other codec is
  refused with :attr:`DiagnosticErrorCode.APPLE_UNSUPPORTED_ENCODING` rather than guessed,
  because guessing an encoding silently corrupts non-Latin (Arabic/Dari/Pashto) text.
* ``.stringsdict`` — an XML property list. The bytes go through
  :func:`app.security.archive_guard.safe_xml_fromstring` (no DTD, no external entities, no
  network, depth/size caps) before any span scanning.
* ``.xcstrings`` — a JSON document, parsed by the dedicated bounded scanner in
  :mod:`app.filters.apple_localization.xcstrings_syntax` (duplicate-key detection, depth
  and node ceilings). JSON is UTF-8 only per RFC 8259.

Every loader returns the *decoded text plus the codec*, and asserts that
``encode(decode(raw)) == raw`` for the text formats. That round-trip assertion is what
lets the exporter promise "no-op export is byte-identical" and "changed export re-encodes
with the same codec" without silently normalising untouched bytes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

APPLE_BOM_UTF8 = b"\xef\xbb\xbf"
APPLE_BOM_UTF16_LE = b"\xff\xfe"
APPLE_BOM_UTF16_BE = b"\xfe\xff"

#: Codecs the Apple text resource loaders accept, with the diagnostic reason they exist.
SUPPORTED_APPLE_CODECS: tuple[str, ...] = ("utf-8", "utf-16-le", "utf-16-be")


@dataclass(frozen=True)
class AppleTextFile:
    """Decoded Apple text resource plus everything needed to re-emit it faithfully."""

    text: str
    codec: str
    had_bom: bool
    had_crlf: bool
    size_bytes: int
    raw: bytes

    def encode(self, text: str) -> bytes:
        """Re-encode edited text with the source codec/BOM (byte-stable outside edits)."""
        body = text.encode(self.codec)
        return (self.bom_bytes() + body) if self.had_bom else body

    def bom_bytes(self) -> bytes:
        if self.codec == "utf-8":
            return APPLE_BOM_UTF8
        return APPLE_BOM_UTF16_LE if self.codec == "utf-16-le" else APPLE_BOM_UTF16_BE


def _encoding_error(
    message: str,
    *,
    filename: str,
    reason: str,
    recovery_hint: str,
    **diagnostics: Any,
) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.APPLE_UNSUPPORTED_ENCODING,
        message,
        stage=ProcessingStage.FORMAT_DETECT,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics={"filename": filename, "reason": reason, **diagnostics},
    )


def detect_apple_codec(
    raw: bytes, filename: str, *, allowed: tuple[str, ...]
) -> tuple[str, bool]:
    """Return ``(codec, had_bom)`` for an Apple text resource, or refuse explicitly."""
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        # UTF-32 must be tested *before* UTF-16: its little-endian BOM starts with the
        # UTF-16LE BOM, and reading a UTF-32 file as UTF-16 would produce silently
        # NUL-interleaved garbage instead of a clear refusal.
        raise _encoding_error(
            f"Apple localization file '{filename}' is UTF-32 encoded.",
            filename=filename,
            reason="utf32_unsupported",
            recovery_hint=(
                "Save the file as UTF-8 (or UTF-16 with a BOM) and upload it again; "
                "Apple tooling does not read UTF-32 resource files."
            ),
        )
    elif raw.startswith(APPLE_BOM_UTF8):
        codec, had_bom = "utf-8", True
    elif raw.startswith(APPLE_BOM_UTF16_LE):
        codec, had_bom = "utf-16-le", True
    elif raw.startswith(APPLE_BOM_UTF16_BE):
        codec, had_bom = "utf-16-be", True
    elif _looks_utf16_without_bom(raw):
        raise _encoding_error(
            f"Apple localization file '{filename}' looks like BOM-less UTF-16.",
            filename=filename,
            reason="utf16_without_bom",
            recovery_hint=(
                "Re-save the file as UTF-8 (recommended) or UTF-16 with a byte-order mark; "
                "without a BOM the byte order cannot be determined safely."
            ),
        )
    else:
        codec, had_bom = "utf-8", False

    if codec not in allowed:
        raise _encoding_error(
            f"Apple localization file '{filename}' is {codec} encoded, which is not allowed for this format.",
            filename=filename,
            reason="codec_not_allowed",
            recovery_hint=(
                "String catalogs ('.xcstrings') are JSON and must be UTF-8. Re-export the "
                "catalog from Xcode, or convert the file to UTF-8 before uploading."
            ),
            detected_codec=codec,
        )
    return codec, had_bom


def _looks_utf16_without_bom(raw: bytes) -> bool:
    """Conservative BOM-less UTF-16 heuristic (NUL density in a fixed parity)."""
    sample = raw[:512]
    if len(sample) < 8 or b"\x00" not in sample:
        return False
    even_nuls = sum(1 for i in range(0, len(sample), 2) if sample[i] == 0)
    odd_nuls = sum(1 for i in range(1, len(sample), 2) if sample[i] == 0)
    pairs = max(1, len(sample) // 2)
    return max(even_nuls, odd_nuls) >= pairs * 0.4


def decode_apple_text(
    raw: bytes,
    filename: str,
    *,
    max_bytes: int,
    allowed: tuple[str, ...] = SUPPORTED_APPLE_CODECS,
) -> AppleTextFile:
    """Decode an Apple text resource, enforcing the size ceiling and a lossless round-trip."""
    if not raw:
        raise CatDomainError(
            DiagnosticErrorCode.UPLOAD_EMPTY_FILE,
            "Uploaded file is empty (0 bytes).",
            stage=ProcessingStage.UPLOAD_STREAM,
            recovery_hint="Select a non-empty supported document and upload again.",
            diagnostics={"filename": filename},
        )
    if len(raw) > max_bytes:
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED,
            f"Apple localization file '{filename}' ({len(raw)} bytes) exceeds the allowed size ({max_bytes} bytes).",
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=413,
            diagnostics={
                "filename": filename,
                "size_bytes": len(raw),
                "max_bytes": max_bytes,
            },
        )

    codec, had_bom = detect_apple_codec(raw, filename, allowed=allowed)
    body = raw
    if had_bom:
        body = raw[len(APPLE_BOM_UTF8) :] if codec == "utf-8" else raw[2:]
    try:
        text = body.decode(codec)
    except UnicodeDecodeError as exc:
        raise _encoding_error(
            f"Apple localization file '{filename}' is not valid {codec} text.",
            filename=filename,
            reason="invalid_byte_sequence",
            recovery_hint=(
                "Re-save the file as UTF-8 from Xcode, `plutil`, or a UTF-8 aware editor. "
                "Mixed or legacy single-byte encodings are refused instead of guessed."
            ),
            byte_offset=exc.start,
        ) from exc

    # Lossless re-encode is a prerequisite for the byte-preserving export contract.
    if text.encode(codec) != body:
        raise _encoding_error(
            f"Apple localization file '{filename}' does not round-trip losslessly through {codec}.",
            filename=filename,
            reason="lossy_round_trip",
            recovery_hint=(
                "Re-save the file from Xcode (UTF-8). Byte-identical export is impossible "
                "for content that changes on decode/re-encode."
            ),
        )

    if _has_lone_surrogates(text):
        raise _encoding_error(
            f"Apple localization file '{filename}' contains unpaired UTF-16 surrogates.",
            filename=filename,
            reason="unpaired_surrogate",
            recovery_hint="Repair the affected string in Xcode or a Unicode-aware editor.",
        )

    return AppleTextFile(
        text=text,
        codec=codec,
        had_bom=had_bom,
        had_crlf="\r\n" in text,
        size_bytes=len(raw),
        raw=raw,
    )


def _has_lone_surrogates(text: str) -> bool:
    return any(0xD800 <= ord(ch) <= 0xDFFF for ch in text)


#: The DOCTYPE Apple's own property lists carry. It is an *external* DTD reference (never an
#: internal subset), and the parser is configured with ``load_dtd=False``/``no_network=True``,
#: so it cannot fetch anything. Xcode writes it into every ``.stringsdict``; refusing it would
#: reject every real Apple file, so it is blanked out of the *validation copy* only (the
#: original text keeps its bytes, offsets and line numbers).
_APPLE_PLIST_DOCTYPE_RE = re.compile(
    rb'<!DOCTYPE\s+plist\s+PUBLIC\s+"-//Apple(?:\s+Computer)?//DTD\s+PLIST\s+1\.0//EN"'
    rb'\s+"http://www\.apple\.com/DTDs/PropertyList-1\.0\.dtd"\s*>',
    re.IGNORECASE,
)
_ANY_DOCTYPE_RE = re.compile(rb"<!DOCTYPE", re.IGNORECASE)
_ENTITY_DECL_RE = re.compile(rb"<!ENTITY", re.IGNORECASE)


def _validate_plist_doctype(raw: bytes, filename: str) -> bytes:
    """Blank Apple's standard plist DOCTYPE; refuse everything else that smells like a DTD."""
    if _ENTITY_DECL_RE.search(raw):
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
            (
                f"Stringsdict file '{filename}' declares an XML ENTITY. Apple strings "
                "dictionaries never require one."
            ),
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=400,
            recovery_hint=(
                "Remove the entity declaration and upload the property list again. Entity "
                "expansion is refused by security policy (XXE/billion laughs)."
            ),
            diagnostics={"filename": filename, "reason": "entity_declaration"},
        )
    match = _APPLE_PLIST_DOCTYPE_RE.search(raw)
    if match is None:
        if _ANY_DOCTYPE_RE.search(raw):
            raise CatDomainError(
                DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                (
                    f"Stringsdict file '{filename}' declares a non-standard DOCTYPE or an "
                    "internal DTD subset."
                ),
                stage=ProcessingStage.FORMAT_DETECT,
                http_status=400,
                recovery_hint=(
                    "Re-save the .stringsdict from Xcode (or remove the custom DOCTYPE). "
                    "Only Apple's standard PLIST 1.0 external DTD reference is accepted, and "
                    "it is never loaded."
                ),
                diagnostics={"filename": filename, "reason": "non_standard_doctype"},
            )
        return raw
    blanked = bytes(byte if byte in (0x0A, 0x0D) else 0x20 for byte in match.group(0))
    return raw[: match.start()] + blanked + raw[match.end() :]


def load_xml_plist(
    text: str,
    filename: str,
    *,
    max_bytes: int,
    max_depth: int,
) -> Any:
    """Hardened XML parse of a ``.stringsdict`` property list (no DTD/entities/network)."""
    from app.security.archive_guard import safe_xml_fromstring

    raw = text.encode("utf-8")
    raw = _validate_plist_doctype(raw, filename)
    try:
        root = safe_xml_fromstring(
            raw,
            filename,
            max_bytes=max_bytes,
            max_depth=max_depth,
        )
    except CatDomainError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_STRINGSDICT_MALFORMED,
            f"Stringsdict file '{filename}' is not well-formed XML.",
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=400,
            recovery_hint="Re-save the .stringsdict from Xcode and upload it again.",
            diagnostics={
                "filename": filename,
                "reason": "xml_parse_failed",
                "upstream_code": getattr(exc.code, "value", str(exc.code)),
            },
        ) from exc
    return root


__all__ = [
    "APPLE_BOM_UTF8",
    "APPLE_BOM_UTF16_BE",
    "APPLE_BOM_UTF16_LE",
    "SUPPORTED_APPLE_CODECS",
    "AppleTextFile",
    "decode_apple_text",
    "detect_apple_codec",
    "load_xml_plist",
]
