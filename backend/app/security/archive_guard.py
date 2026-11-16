"""Archive, ZIP-bomb, path-traversal, UTF-8 text, and hardened XML parser guards.

Implements Report §7, §8.1, §11.1–11.5, §24.1, and §29.1:
- Validates binary file signatures before archive or text opening
- Enforces entry count, uncompressed byte total, per-entry compression ratio,
  AND streaming read byte verification (defeating spoofed ZIP headers)
- Rejects path traversal ('..', leading '/', '\\', drive letters, NUL bytes) and symlinks
- Rejects macro-enabled Office formats (.docm, .xlsm, .pptm, .dotm, .xltm, .potm, vbaProject.bin)
- Validates UTF-8 text documents (.html, .xml, .md, .json) and rejects disguised binaries
- Blocks XML DTDs/entities (XXE & billion-laughs) and enforces max XML tree depth
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path, PurePosixPath

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
PDF_MAGIC = b"%PDF-"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"
GIF_MAGICS = (b"GIF87a", b"GIF89a")
UTF8_BOM = b"\xef\xbb\xbf"
UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")

MACRO_EXTENSIONS = {
    ".docm",
    ".dotm",
    ".xlsm",
    ".xltm",
    ".xlam",
    ".pptm",
    ".potm",
    ".ppsm",
    ".ppam",
}
LEGACY_BINARY_OFFICE_EXTENSIONS = {
    ".doc",
    ".dot",
    ".xls",
    ".xlt",
    ".ppt",
    ".pot",
    ".pps",
}

_DOCTYPE_OR_ENTITY_RE = re.compile(
    rb"<!\s*(?:ENTITY\b|DOCTYPE\b[^>]*\[|DOCTYPE\b[^>]*\b(?:SYSTEM|PUBLIC)\b)",
    re.IGNORECASE,
)
_HTML_DANGEROUS_DTD_RE = re.compile(
    rb"<!\s*(?:ENTITY\b|DOCTYPE\b[^>]*\[|DOCTYPE\b[^>]*\bSYSTEM\b)",
    re.IGNORECASE,
)


def _check_zip_archive_entries(archive_path: Path, settings: Settings) -> list[str]:
    """Open a ZIP archive and enforce entry, path, symlink, macro, ratio, and stream-size guards."""
    try:
        zf_ctx = zipfile.ZipFile(archive_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise CatDomainError(
            DiagnosticErrorCode.ARCHIVE_CORRUPT_ZIP,
            f"Archive is corrupt or unreadable as a ZIP package: {exc}",
            stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
            recovery_hint="Re-save the document in its authoring application and verify the file was not truncated.",
        ) from exc

    with zf_ctx as zf:
        infos = zf.infolist()
        if len(infos) > settings.max_zip_entries:
            raise CatDomainError(
                DiagnosticErrorCode.ARCHIVE_TOO_MANY_ENTRIES,
                f"Package contains {len(infos)} entries, exceeding safety limit ({settings.max_zip_entries}).",
                stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                diagnostics={"entry_count": len(infos), "max_zip_entries": settings.max_zip_entries},
            )

        total_declared = 0
        total_actual = 0
        names: list[str] = []

        for info in infos:
            entry_name = info.filename
            if "\x00" in entry_name or "\\" in entry_name or ":" in entry_name:
                raise CatDomainError(
                    DiagnosticErrorCode.ARCHIVE_PATH_TRAVERSAL,
                    f"Unsafe archive entry path rejected: '{entry_name}'.",
                    stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                    diagnostics={"entry": entry_name},
                )

            posix_path = PurePosixPath(entry_name)
            if posix_path.is_absolute() or ".." in posix_path.parts:
                raise CatDomainError(
                    DiagnosticErrorCode.ARCHIVE_PATH_TRAVERSAL,
                    f"Path traversal archive entry rejected: '{entry_name}'.",
                    stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                    diagnostics={"entry": entry_name},
                )

            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise CatDomainError(
                    DiagnosticErrorCode.ARCHIVE_SYMLINK_DISALLOWED,
                    f"Symbolic link entry inside package is disallowed: '{entry_name}'.",
                    stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                    diagnostics={"entry": entry_name},
                )

            lower_entry = entry_name.lower()
            if lower_entry.endswith("vbaproject.bin"):
                raise CatDomainError(
                    DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED,
                    "Package contains embedded VBA macros (vbaProject.bin), which are disallowed.",
                    stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                    recovery_hint="Remove VBA macros and save as a clean macro-free OOXML file (.docx, .xlsx, or .pptx).",
                )

            if lower_entry.endswith((".zip", ".jar", ".tar", ".gz", ".7z")):
                raise CatDomainError(
                    DiagnosticErrorCode.ARCHIVE_NESTED_ARCHIVE_DISALLOWED,
                    f"Nested archive entry '{entry_name}' is disallowed by security policy.",
                    stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                    diagnostics={"entry": entry_name},
                )

            total_declared += max(info.file_size, 0)
            if total_declared > settings.max_uncompressed_bytes:
                raise CatDomainError(
                    DiagnosticErrorCode.ARCHIVE_EXPANDED_SIZE_EXCEEDED,
                    f"Declared uncompressed package size exceeds limit ({settings.max_uncompressed_bytes} bytes).",
                    stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                    diagnostics={"max_uncompressed_bytes": settings.max_uncompressed_bytes},
                )

            if info.file_size > 4096:
                ratio = info.file_size / max(info.compress_size, 1)
                if ratio > settings.max_compression_ratio:
                    raise CatDomainError(
                        DiagnosticErrorCode.ARCHIVE_COMPRESSION_RATIO_EXCEEDED,
                        f"Archive entry '{entry_name}' compression ratio ({ratio:.1f}:1) exceeds safety cap ({settings.max_compression_ratio}:1).",
                        stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                        diagnostics={"entry": entry_name, "ratio": round(ratio, 2)},
                    )

            # Stream-verify actual decompressed bytes to defeat header-spoofing bombs AND catch CRC corruption
            if not info.is_dir():
                try:
                    with zf.open(info, "r") as member_stream:
                        while chunk := member_stream.read(64 * 1024):
                            total_actual += len(chunk)
                            if total_actual > settings.max_uncompressed_bytes:
                                raise CatDomainError(
                                    DiagnosticErrorCode.ARCHIVE_EXPANDED_SIZE_EXCEEDED,
                                    f"Decompressed stream exceeded safety limit ({settings.max_uncompressed_bytes} bytes).",
                                    stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                                )
                except CatDomainError:
                    raise
                except (zipfile.BadZipFile, OSError, EOFError, RuntimeError) as exc:
                    raise CatDomainError(
                        DiagnosticErrorCode.ARCHIVE_CORRUPT_ZIP,
                        f"Corrupt compressed stream in entry '{entry_name}': {exc}",
                        stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
                        diagnostics={"entry": entry_name},
                    ) from exc

            names.append(entry_name)

        return names


def validate_zip_archive_safety(archive_path: Path, filename: str, settings: Settings) -> list[str]:
    """Inspect a candidate Word .docx OPC/ZIP package safely and return its validated entry list."""
    ext = Path(filename).suffix.lower()
    if ext in MACRO_EXTENSIONS:
        raise CatDomainError(
            DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED,
            f"Macro-enabled Office documents ({ext}) are rejected by security policy.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Save the document as a macro-free .docx file in Microsoft Word and upload again.",
            diagnostics={"filename": filename, "extension": ext},
        )
    if ext in LEGACY_BINARY_OFFICE_EXTENSIONS:
        raise CatDomainError(
            DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
            f"Legacy binary Office ({ext}) format is not supported.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Convert the legacy binary Office file to OOXML (.docx, .xlsx, or .pptx) before uploading.",
            diagnostics={"filename": filename, "extension": ext},
        )

    with archive_path.open("rb") as f:
        header = f.read(16)

    if header.startswith(OLE2_MAGIC):
        raise CatDomainError(
            DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
            "Uploaded file is a legacy OLE2 binary Office document, not a .docx OOXML package.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Open the document in Word and save it as .docx (Strict/Transitional OOXML).",
            diagnostics={"filename": filename},
        )

    # NOTE: `.idml` intentionally NOT rejected here — IDML is a ZIP package validated
    # by this same generic entry-safety check before format-specific inspection.
    if header.startswith(PDF_MAGIC) or ext in {".pdf", ".xlsx", ".pptx", ".rtf", ".odt"}:
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            f"Format '{ext or 'pdf'}' is outside the standalone DOCX validator scope.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Upload a valid .docx or .idml document, or use the matching multi-format ingestion path.",
            diagnostics={"filename": filename, "extension": ext},
        )

    if not header.startswith(ZIP_MAGICS):
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            "Uploaded file does not have a valid ZIP-based package signature.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Ensure the file is a genuine .docx or .idml package and has not been renamed from another format.",
            diagnostics={"filename": filename, "extension": ext},
        )

    return _check_zip_archive_entries(archive_path, settings)


def validate_ooxml_zip_archive_safety(archive_path: Path, filename: str, settings: Settings) -> list[str]:
    """Inspect a candidate OOXML (.docx, .xlsx, .pptx) ZIP package safely and return its entry list."""
    ext = Path(filename).suffix.lower()
    if ext in MACRO_EXTENSIONS:
        raise CatDomainError(
            DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED,
            f"Macro-enabled Office files ({ext}) are rejected by security policy.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Save the file as a macro-free OOXML package (.docx, .xlsx, or .pptx) and upload again.",
            diagnostics={"filename": filename, "extension": ext},
        )
    if ext in LEGACY_BINARY_OFFICE_EXTENSIONS:
        raise CatDomainError(
            DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
            f"Legacy binary Office format ({ext}) is not supported directly.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Convert the file to modern OOXML (.docx, .xlsx, or .pptx) before uploading.",
            diagnostics={"filename": filename, "extension": ext},
        )

    with archive_path.open("rb") as f:
        header = f.read(16)

    if header.startswith(OLE2_MAGIC):
        raise CatDomainError(
            DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
            "Uploaded file is a legacy OLE2 binary Office document rather than an OOXML package.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Open the file in Office/LibreOffice and save it as .docx, .xlsx, or .pptx.",
            diagnostics={"filename": filename, "extension": ext},
        )

    if header.startswith(PDF_MAGIC):
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH if ext in {".docx", ".xlsx", ".pptx"} else DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            "Uploaded file has a PDF binary header rather than an OOXML ZIP archive.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="PDF extraction/OCR is outside native CAT scope; upload an editable source file (.docx, .xlsx, .pptx, .html, .xml, .md, or .json).",
            diagnostics={"filename": filename, "extension": ext},
        )

    if not header.startswith(ZIP_MAGICS):
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            f"Uploaded '{ext}' file does not have a valid OOXML/ZIP binary signature.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint=f"Ensure '{filename}' is a genuine {ext} OOXML archive and has not been renamed from another format.",
            diagnostics={"filename": filename, "extension": ext},
        )

    return _check_zip_archive_entries(archive_path, settings)


def validate_utf8_text_document_safety(
    file_path: Path,
    filename: str,
    settings: Settings,
    *,
    check_html_dtd: bool = False,
) -> tuple[str, bool, bytes]:
    """Validate that a text-based source document (.html, .xml, .md, .json) is genuine UTF-8 text.

    Returns `(decoded_text_without_bom, had_utf8_bom, raw_bytes)`.
    """
    ext = Path(filename).suffix.lower()
    raw = file_path.read_bytes()
    if len(raw) == 0:
        raise CatDomainError(
            DiagnosticErrorCode.UPLOAD_EMPTY_FILE,
            "Uploaded file is empty (0 bytes).",
            stage=ProcessingStage.UPLOAD_STREAM,
            recovery_hint="Select a non-empty supported document and upload again.",
        )

    if len(raw) > settings.max_single_xml_bytes:
        raise CatDomainError(
            DiagnosticErrorCode.XML_PART_TOO_LARGE,
            f"Text document '{filename}' ({len(raw)} bytes) exceeds max allowed size ({settings.max_single_xml_bytes} bytes).",
            stage=ProcessingStage.FORMAT_DETECT,
            diagnostics={"filename": filename, "size_bytes": len(raw)},
        )

    header = raw[:16]
    if header.startswith(OLE2_MAGIC):
        raise CatDomainError(
            DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
            f"Uploaded '{filename}' contains a legacy OLE2 binary signature instead of UTF-8 text.",
            stage=ProcessingStage.FORMAT_DETECT,
            diagnostics={"filename": filename, "extension": ext},
        )

    if (
        header.startswith(ZIP_MAGICS)
        or header.startswith(PDF_MAGIC)
        or header.startswith(PNG_MAGIC)
        or header.startswith(JPEG_MAGIC)
        or header.startswith(GIF_MAGICS)
    ):
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            f"Uploaded '{filename}' has a binary file signature inconsistent with '{ext}' UTF-8 text.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint=f"Ensure '{filename}' is a genuine UTF-8 '{ext}' file and has not been renamed from a binary format.",
            diagnostics={"filename": filename, "extension": ext},
        )

    if raw.startswith(UTF16_BOMS):
        raise CatDomainError(
            DiagnosticErrorCode.TEXT_ENCODING_INVALID,
            f"Document '{filename}' is encoded as UTF-16 rather than UTF-8.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Re-save the file encoded as UTF-8 before uploading.",
            diagnostics={"filename": filename, "extension": ext},
        )

    if b"\x00" in raw:
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            f"Uploaded '{filename}' contains NUL binary bytes and is not valid UTF-8 text.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint=f"Ensure '{filename}' is a valid UTF-8 text document.",
            diagnostics={"filename": filename, "extension": ext},
        )

    if check_html_dtd and _HTML_DANGEROUS_DTD_RE.search(raw):
        raise CatDomainError(
            DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED,
            f"HTML document '{filename}' contains disallowed ENTITY or external DTD declarations.",
            stage=ProcessingStage.XML_PARSE,
            recovery_hint="Remove custom XML/SGML ENTITY declarations before uploading.",
            diagnostics={"filename": filename},
        )

    had_bom = raw.startswith(UTF8_BOM)
    payload = raw[len(UTF8_BOM) :] if had_bom else raw
    try:
        text = payload.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.TEXT_ENCODING_INVALID,
            f"Document '{filename}' is not valid UTF-8 text (invalid byte sequence at offset {exc.start}).",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Convert or save the document with UTF-8 character encoding before uploading.",
            diagnostics={"filename": filename, "offset": exc.start},
        ) from exc

    return text, had_bom, raw


def safe_xml_fromstring(
    xml_bytes: bytes,
    part_name: str,
    *,
    max_bytes: int = 25 * 1024 * 1024,
    max_depth: int = 256,
    strip_cdata: bool = True,
) -> etree._Element:
    """Parse XML with XXE, DTD, entity expansion, network, and depth guards.

    ``strip_cdata=False`` keeps CDATA sections as ``CDATA`` nodes so a re-serialization
    re-emits them as CDATA instead of escaping their markup into text. Only formats whose
    payload is *defined* as CDATA-embedded XML need it (memoQ ``mq:details``); every other
    caller keeps the historical default.
    """
    if len(xml_bytes) > max_bytes:
        raise CatDomainError(
            DiagnosticErrorCode.XML_PART_TOO_LARGE,
            f"XML part '{part_name}' ({len(xml_bytes)} bytes) exceeds max allowed XML size ({max_bytes} bytes).",
            stage=ProcessingStage.XML_PARSE,
            diagnostics={"part_name": part_name, "size_bytes": len(xml_bytes)},
        )

    # Reject internal/external ENTITY declarations and inline/SYSTEM DOCTYPE subsets across entire payload
    if _DOCTYPE_OR_ENTITY_RE.search(xml_bytes):
        raise CatDomainError(
            DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED,
            f"XML part '{part_name}' contains disallowed DOCTYPE subset or ENTITY declarations.",
            stage=ProcessingStage.XML_PARSE,
            recovery_hint="Remove custom XML DTD/entity declarations from the file before uploading.",
            diagnostics={"part_name": part_name},
        )

    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        collect_ids=False,
        remove_pis=False,
        strip_cdata=strip_cdata,
    )
    try:
        root = etree.fromstring(xml_bytes, parser=parser)
    except etree.XMLSyntaxError as exc:
        msg = str(exc)
        code = (
            DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED
            if "entity" in msg.lower() or "dtd" in msg.lower()
            else DiagnosticErrorCode.XML_MALFORMED
        )
        raise CatDomainError(
            code,
            f"Malformed or unsafe XML in '{part_name}': {msg}",
            stage=ProcessingStage.XML_PARSE,
            diagnostics={"part_name": part_name},
        ) from exc

    # Verify element nesting depth iteratively
    stack: list[tuple[etree._Element, int]] = [(root, 1)]
    while stack:
        elem, depth = stack.pop()
        if depth > max_depth:
            raise CatDomainError(
                DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
                f"XML part '{part_name}' exceeds maximum element nesting depth ({max_depth}).",
                stage=ProcessingStage.XML_PARSE,
                diagnostics={"part_name": part_name, "max_depth": max_depth},
            )
        for child in elem:
            stack.append((child, depth + 1))

    return root
