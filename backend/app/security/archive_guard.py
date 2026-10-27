"""Archive, ZIP-bomb, path-traversal, and hardened XML parser guards.

Implements Report §7, §8.1, §24.1, and §29.1:
- Validates binary file signatures before archive opening
- Enforces entry count, uncompressed byte total, per-entry compression ratio,
  AND streaming read byte verification (defeating spoofed ZIP headers)
- Rejects path traversal ('..', leading '/', '\\', drive letters, NUL bytes) and symlinks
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

_DOCTYPE_OR_ENTITY_RE = re.compile(rb"<!\s*(?:ENTITY|DOCTYPE\b[^>]*\[)", re.IGNORECASE)


def validate_zip_archive_safety(archive_path: Path, filename: str, settings: Settings) -> list[str]:
    """Inspect a candidate OPC/ZIP package safely and return its validated entry list."""
    ext = Path(filename).suffix.lower()
    if ext == ".docm":
        raise CatDomainError(
            DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED,
            "Macro-enabled Word documents (.docm) are rejected by security policy.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Save the document as a macro-free .docx file in Microsoft Word and upload again.",
            diagnostics={"filename": filename, "extension": ext},
        )
    if ext == ".doc":
        raise CatDomainError(
            DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
            "Legacy binary Word (.doc) format is not supported in v1.0.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Convert the .doc file to .docx in Microsoft Word before uploading.",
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

    if header.startswith(PDF_MAGIC) or ext in {".pdf", ".xlsx", ".pptx", ".idml", ".rtf", ".odt"}:
        if ext in {".pdf", ".xlsx", ".pptx", ".idml", ".rtf", ".odt"} or header.startswith(PDF_MAGIC):
            raise CatDomainError(
                DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
                f"Format '{ext or 'pdf'}' is outside the initial standalone v1.0 DOCX scope.",
                stage=ProcessingStage.FORMAT_DETECT,
                recovery_hint="Upload a valid .docx document (see Compatibility Matrix in docs/requirements.md).",
                diagnostics={"filename": filename, "extension": ext},
            )

    if not header.startswith(ZIP_MAGICS):
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            "Uploaded file does not have a valid OOXML/ZIP binary signature.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Ensure the file is a genuine .docx document and has not been renamed from another format.",
            diagnostics={"filename": filename, "extension": ext},
        )

    try:
        zf_ctx = zipfile.ZipFile(archive_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise CatDomainError(
            DiagnosticErrorCode.ARCHIVE_CORRUPT_ZIP,
            f"Archive is corrupt or unreadable as a ZIP package: {exc}",
            stage=ProcessingStage.ARCHIVE_SAFETY_CHECK,
            recovery_hint="Re-save the document in Word and verify the file was not truncated in transit.",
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
                    recovery_hint="Remove VBA macros and save as a clean .docx file.",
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


def safe_xml_fromstring(
    xml_bytes: bytes,
    part_name: str,
    *,
    max_bytes: int = 25 * 1024 * 1024,
    max_depth: int = 256,
) -> etree._Element:
    """Parse XML with XXE, DTD, entity expansion, network, and depth guards."""
    if len(xml_bytes) > max_bytes:
        raise CatDomainError(
            DiagnosticErrorCode.XML_PART_TOO_LARGE,
            f"XML part '{part_name}' ({len(xml_bytes)} bytes) exceeds max allowed XML size ({max_bytes} bytes).",
            stage=ProcessingStage.XML_PARSE,
            diagnostics={"part_name": part_name, "size_bytes": len(xml_bytes)},
        )

    # Reject internal/external ENTITY declarations and inline DOCTYPE subsets (XXE & billion-laughs guard)
    head_window = xml_bytes[:65536]
    if _DOCTYPE_OR_ENTITY_RE.search(head_window):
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
