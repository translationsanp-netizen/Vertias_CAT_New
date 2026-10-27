"""OPC package inspection and format detector for DOCX v1.0."""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.archive_guard import safe_xml_fromstring, validate_zip_archive_safety

CT_NS = "{http://schemas.openxmlformats.org/package/2006/content-types}"
MACRO_CONTENT_TYPES = {
    "application/vnd.ms-word.document.macroenabled.main+xml",
    "application/vnd.ms-word.template.macroenabledtemplate.main+xml",
    "application/vnd.ms-office.vbaproject",
}
DOCX_MAIN_CONTENT_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
}
REQUIRED_DOCX_PARTS = {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}


@dataclass(frozen=True)
class DetectedDocxPackage:
    detected_format: str
    filter_id: str
    filter_version: str
    entry_names: list[str]
    part_inventory: list[dict[str, Any]]
    package_warnings: list[dict[str, Any]]


def detect_and_validate_docx(archive_path: Path, filename: str, settings: Settings) -> DetectedDocxPackage:
    """Validate archive safety and OPC structure for a Word .docx package."""
    entry_names = validate_zip_archive_safety(archive_path, filename, settings)
    name_set = set(entry_names)

    if "xl/workbook.xml" in name_set or "ppt/presentation.xml" in name_set:
        kind = "xlsx" if "xl/workbook.xml" in name_set else "pptx"
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            f"Uploaded OOXML package is a '{kind}' file rather than a Word .docx document.",
            stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            recovery_hint="Upload a Word .docx document for v1.0 translation workflows.",
            diagnostics={"detected_ooxml_package": kind},
        )

    missing_required = sorted(REQUIRED_DOCX_PARTS - name_set)
    if missing_required:
        raise CatDomainError(
            DiagnosticErrorCode.DOCX_MISSING_REQUIRED_PART,
            f"Malformed .docx package is missing required OPC part(s): {', '.join(missing_required)}.",
            stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            recovery_hint="Ensure the file is a valid Word .docx archive containing word/document.xml.",
            diagnostics={"missing_parts": missing_required},
        )

    warnings: list[dict[str, Any]] = []
    part_inventory: list[dict[str, Any]] = []

    with zipfile.ZipFile(archive_path, "r") as zf:
        ct_root = safe_xml_fromstring(
            zf.read("[Content_Types].xml"),
            "[Content_Types].xml",
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        found_docx_main = False
        for elem in ct_root:
            ctype = (elem.attrib.get("ContentType") or "").strip().lower()
            if ctype in MACRO_CONTENT_TYPES:
                raise CatDomainError(
                    DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED,
                    "Macro-enabled content type detected inside [Content_Types].xml.",
                    stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                    recovery_hint="Save the document as a standard macro-free .docx file.",
                )
            if ctype in DOCX_MAIN_CONTENT_TYPES:
                found_docx_main = True

        if not found_docx_main:
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                "[Content_Types].xml does not declare a WordprocessingML main document part.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            )

        # Validate _rels/.rels XML syntax upfront
        safe_xml_fromstring(
            zf.read("_rels/.rels"),
            "_rels/.rels",
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )

        for info in zf.infolist():
            if info.is_dir():
                continue
            pname = info.filename
            part_inventory.append(
                {
                    "part_name": pname,
                    "size_bytes": info.file_size,
                    "compress_size": info.compress_size,
                }
            )
            if pname.startswith("word/charts/") and pname.endswith(".xml"):
                warnings.append(
                    {
                        "code": "UNTRANSLATED_EMBEDDED_CHART",
                        "part_name": pname,
                        "message": (
                            f"Embedded chart part '{pname}' will be preserved byte-for-byte "
                            "(chart XML extraction is outside v1.0 scope)."
                        ),
                    }
                )
            elif pname.startswith("word/diagrams/") and pname.endswith(".xml"):
                warnings.append(
                    {
                        "code": "UNTRANSLATED_SMARTART_DIAGRAM",
                        "part_name": pname,
                        "message": (
                            f"SmartArt diagram part '{pname}' will be preserved byte-for-byte "
                            "(diagram extraction is outside v1.0 scope)."
                        ),
                    }
                )

    return DetectedDocxPackage(
        detected_format="docx",
        filter_id="docx-ooxml-direct",
        filter_version="1.0.0",
        entry_names=entry_names,
        part_inventory=part_inventory,
        package_warnings=warnings,
    )
