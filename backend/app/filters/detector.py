"""Multi-format package inspection and format detector for TMU VeritasCAT.

Supports lossless native document formats:
- `docx` (`.docx` — WordprocessingML OPC)
- `xlsx` (`.xlsx` — SpreadsheetML OPC)
- `pptx` (`.pptx` — PresentationML OPC)
- `html` (`.html`, `.htm` — HTML5 / XHTML DOM)
- `xml`  (`.xml` — Hardened Generic / Localization XML)
- `md`   (`.md`, `.markdown` — CommonMark + GFM + Frontmatter)
- `json` (`.json` — Structured Localization JSON)
- `idml` (`.idml` — Adobe InDesign Markup ZIP package)
- `xliff` (`.xlf`, `.xliff` — OASIS XLIFF 1.2 bilingual interchange)
- `yaml` (`.yml`, `.yaml` — Vue i18n & Ruby on Rails locale dictionaries)

Preserves `detect_and_validate_docx` intact for direct WordprocessingML callers while
exposing `detect_and_validate_document` for unified multi-format ingestion.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.archive_guard import (
    LEGACY_BINARY_OFFICE_EXTENSIONS,
    MACRO_EXTENSIONS,
    OLE2_MAGIC,
    PDF_MAGIC,
    safe_xml_fromstring,
    validate_ooxml_zip_archive_safety,
    validate_utf8_text_document_safety,
    validate_zip_archive_safety,
)

CT_NS = "{http://schemas.openxmlformats.org/package/2006/content-types}"

MACRO_CONTENT_TYPES = {
    "application/vnd.ms-word.document.macroenabled.main+xml",
    "application/vnd.ms-word.template.macroenabledtemplate.main+xml",
    "application/vnd.ms-excel.sheet.macroenabled.main+xml",
    "application/vnd.ms-excel.template.macroenabled.main+xml",
    "application/vnd.ms-powerpoint.presentation.macroenabled.main+xml",
    "application/vnd.ms-powerpoint.template.macroenabled.main+xml",
    "application/vnd.ms-powerpoint.slideshow.macroenabled.main+xml",
    "application/vnd.ms-office.vbaproject",
}
DOCX_MAIN_CONTENT_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
}
XLSX_MAIN_CONTENT_TYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml",
}
PPTX_MAIN_CONTENT_TYPES = {
    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
    "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml",
    "application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml",
}

REQUIRED_DOCX_PARTS = {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
REQUIRED_XLSX_PARTS = {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml"}
REQUIRED_PPTX_PARTS = {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml"}
DESIGNMAP_ENTRY = "designmap.xml"

SUPPORTED_DOCUMENT_FORMATS: tuple[str, ...] = (
    "docx",
    "xlsx",
    "pptx",
    "html",
    "xml",
    "md",
    "json",
    "pdf",
    "idml",
    "xliff",
    "yaml",
    "po",
    "pot",
    "resx",
    # Android `res/values` resource files keep the `.xml` extension and are distinguished
    # from generic/localization XML by *structural evidence*, never by the extension.
    "android_resources",
    # Apple localization resources: three distinct grammars (OpenStep `.strings`, XML
    # property-list `.stringsdict`, JSON String Catalog `.xcstrings`). Registered as
    # separate format keys so delivery labels and capability reporting stay honest.
    "apple_strings",
    "apple_stringsdict",
    "xcstrings",
    "sdlxliff",
    "mqxliff",
    "mxliff",
    "txlf",
    "xliff2",
    "xliff21",
    "xliff22",
)

FORMAT_MEDIA_TYPES: dict[str, str] = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "html": "text/html; charset=utf-8",
    "xml": "application/xml; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "pdf": "application/pdf",
    "idml": "application/vnd.adobe.indesign-idml-package",
    "xliff": "application/xliff+xml",
    "yaml": "application/yaml",
    "po": "text/x-gettext-translation; charset=utf-8",
    "pot": "text/x-gettext-translation-template; charset=utf-8",
    "resx": "application/x-dotnet-resx+xml; charset=utf-8",
    # Android values files are plain XML; no registered media type exists for the
    # resource-table shape, so the informative vendor type is used for deliveries.
    "android_resources": "application/x-android-resources+xml; charset=utf-8",
    # Apple `.strings` files are usually UTF-16 on disk; deliveries are always written back
    # in the uploaded codec, so the charset parameter describes the canonical UTF-8 form.
    "apple_strings": "text/x-apple-strings; charset=utf-8",
    "apple_stringsdict": "application/x-apple-plist+xml; charset=utf-8",
    "xcstrings": "application/x-xcode-string-catalog+json; charset=utf-8",
    "sdlxliff": "application/x-sdlxliff+xml; charset=utf-8",
    # memoQ bilingual exports are OASIS XLIFF 1.2 documents with a vendor namespace; the
    # format key keeps them explicitly separate from plain XLIFF 1.2.
    "mqxliff": "application/x-mqxliff+xml; charset=utf-8",
    # Phrase/Memsource bilingual documents are XLIFF 1.2 with the Phrase `m:` namespace; the
    # format key keeps them explicitly separate from plain XLIFF 1.2 and from memoQ MQXLIFF.
    "mxliff": "application/x-mxliff+xml; charset=utf-8",
    # Wordfast TXLF is OASIS XLIFF 1.2 with the gs4tr extension namespace; the format key keeps
    # it separate from plain XLIFF 1.2 and from the other vendor dialects.
    "txlf": "application/x-txlf+xml; charset=utf-8",
    # XLIFF 2.0 shares the registered XLIFF media type; the format key keeps the version
    # explicit so exports/deliveries are never mislabelled as XLIFF 1.2.
    "xliff2": "application/xliff+xml",
    # XLIFF 2.1 shares the registered XLIFF media type *and* the XLIFF 2.0 core namespace;
    # the format key keeps the declared version explicit so a 2.1 deliverable is never
    # recorded as a 2.0 one (or as XLIFF 1.2).
    "xliff21": "application/xliff+xml",
    # XLIFF 2.2 uses its own core namespace, so the media type is the registered
    # XLIFF one but the format key keeps the version explicit for deliveries.
    "xliff22": "application/xliff+xml",
}

FORMAT_CANONICAL_EXTENSIONS: dict[str, str] = {
    "docx": ".docx",
    "xlsx": ".xlsx",
    "pptx": ".pptx",
    "html": ".html",
    "xml": ".xml",
    "md": ".md",
    "json": ".json",
    "pdf": ".docx",  # PDF exports to editable Translated-DOCX (.docx), never overwriting source PDF
    "idml": ".idml",
    "xliff": ".xlf",
    "yaml": ".yaml",
    "po": ".po",
    "pot": ".pot",
    "resx": ".resx",
    "android_resources": ".xml",
    "apple_strings": ".strings",
    "apple_stringsdict": ".stringsdict",
    "xcstrings": ".xcstrings",
    "sdlxliff": ".sdlxliff",
    "mqxliff": ".mqxliff",
    "mxliff": ".mxliff",
    "txlf": ".txlf",
    "xliff2": ".xlf",
    "xliff21": ".xlf",
    "xliff22": ".xlf",
}

EXTENSION_TO_FORMAT: dict[str, str] = {
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".pptx": "pptx",
    ".html": "html",
    ".htm": "html",
    ".xml": "xml",
    ".md": "md",
    ".markdown": "md",
    ".json": "json",
    ".pdf": "pdf",
    ".idml": "idml",
    ".xlf": "xliff",
    ".xliff": "xliff",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".po": "po",
    ".pot": "pot",
    ".resx": "resx",
    # Apple localization resources. The extension only proposes a candidate dialect; each
    # Apple branch validates the *structure* before the format is accepted.
    ".strings": "apple_strings",
    ".stringsdict": "apple_stringsdict",
    ".xcstrings": "xcstrings",
    ".sdlxliff": "sdlxliff",
    ".mqxliff": "mqxliff",
    ".mxliff": "mxliff",
    ".txlf": "txlf",
}

# Apple localization dialect keys and their delivery metadata (the values live in
# FORMAT_MEDIA_TYPES / FORMAT_CANONICAL_EXTENSIONS so the rest of the system sees one map).
_APPLE_EXTENSION_FORMATS: frozenset[str] = frozenset(
    {"apple_strings", "apple_stringsdict", "xcstrings"}
)
_APPLE_FILTER_IDS: dict[str, str] = {
    "apple_strings": "apple-strings-v1",
    "apple_stringsdict": "apple-stringsdict-v1",
    "xcstrings": "apple-xcstrings-v1",
}

# Vendor bilingual extensions that VeritasCAT recognises but deliberately does not import.
# Each one gets a precise, format-specific diagnostic instead of a generic "unsupported
# format" message, because the user's next step differs per dialect.
VENDOR_DIALECT_EXTENSION_HINTS: dict[str, dict[str, str]] = {
    ".mqxlz": {
        "code": "mqxliff_package",
        "message": (
            "'.mqxlz' is a compressed memoQ bilingual package (a ZIP holding "
            "'document.mqxliff' plus 'skeleton.xml'), not an interchange document."
        ),
        "hint": (
            "In memoQ, export the bilingual document as MQXLIFF ('Export bilingual' with the "
            "XLIFF/MQXLIFF option) and upload the resulting '.mqxliff' file instead."
        ),
    },
}


@dataclass(frozen=True)
class DetectedDocumentPackage:
    detected_format: str
    filter_id: str
    filter_version: str
    entry_names: list[str]
    part_inventory: list[dict[str, Any]]
    package_warnings: list[dict[str, Any]]
    media_type: str = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    canonical_extension: str = ".docx"


# Backward-compatible alias for DOCX callers/tests
DetectedDocxPackage = DetectedDocumentPackage


def _inspect_opc_content_types_and_inventory(
    archive_path: Path,
    *,
    expected_main_types: set[str],
    expected_label: str,
    settings: Settings,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    warnings: list[dict[str, Any]] = []
    part_inventory: list[dict[str, Any]] = []

    with zipfile.ZipFile(archive_path, "r") as zf:
        ct_root = safe_xml_fromstring(
            zf.read("[Content_Types].xml"),
            "[Content_Types].xml",
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        found_main = False
        override_types: dict[str, str] = {}
        default_types: dict[str, str] = {}
        for elem in ct_root:
            ctype = (elem.attrib.get("ContentType") or "").strip()
            ctype_low = ctype.lower()
            if ctype_low in MACRO_CONTENT_TYPES:
                raise CatDomainError(
                    DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED,
                    "Macro-enabled content type detected inside [Content_Types].xml.",
                    stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                    recovery_hint=f"Save the document as a standard macro-free {expected_label} file.",
                )
            if ctype_low in expected_main_types:
                found_main = True
            part_attr = (elem.attrib.get("PartName") or "").lstrip("/")
            ext_attr = (elem.attrib.get("Extension") or "").lstrip(".").lower()
            if part_attr and ctype:
                override_types[part_attr] = ctype
            elif ext_attr and ctype:
                default_types[ext_attr] = ctype

        if not found_main:
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                f"[Content_Types].xml does not declare a {expected_label} main document part.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            )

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
            p_ext = pname.rsplit(".", 1)[-1].lower() if "." in pname else ""
            resolved_ctype = (
                override_types.get(pname)
                or default_types.get(p_ext)
                or "OOXML Package Part"
            )
            is_translatable_part = (
                pname
                in {
                    "word/document.xml",
                    "word/footnotes.xml",
                    "word/endnotes.xml",
                    "word/comments.xml",
                    "xl/sharedStrings.xml",
                }
                or (
                    pname.startswith(("word/header", "word/footer"))
                    and pname.endswith(".xml")
                )
                or (pname.startswith("xl/worksheets/sheet") and pname.endswith(".xml"))
                or (pname.startswith("xl/comments") and pname.endswith(".xml"))
                or (pname.startswith("ppt/slides/slide") and pname.endswith(".xml"))
                or (
                    pname.startswith("ppt/notesSlides/notesSlide")
                    and pname.endswith(".xml")
                )
            )
            part_inventory.append(
                {
                    "part_name": pname,
                    "size_bytes": info.file_size,
                    "compress_size": info.compress_size,
                    "content_type": resolved_ctype,
                    "translatable": is_translatable_part,
                }
            )
            if pname.startswith(
                ("word/charts/", "xl/charts/", "ppt/charts/")
            ) and pname.endswith(".xml"):
                warnings.append(
                    {
                        "code": "UNTRANSLATED_EMBEDDED_CHART",
                        "part_name": pname,
                        "message": (
                            f"Embedded chart part '{pname}' will be preserved byte-for-byte "
                            "(chart XML series extraction is preserved without mutation)."
                        ),
                    }
                )
            elif pname.startswith(
                ("word/diagrams/", "xl/diagrams/", "ppt/diagrams/")
            ) and pname.endswith(".xml"):
                warnings.append(
                    {
                        "code": "UNTRANSLATED_SMARTART_DIAGRAM",
                        "part_name": pname,
                        "message": (
                            f"SmartArt diagram part '{pname}' will be preserved byte-for-byte."
                        ),
                    }
                )

    return part_inventory, warnings


def detect_and_validate_docx(
    archive_path: Path, filename: str, settings: Settings
) -> DetectedDocxPackage:
    """Validate archive safety and OPC structure for a Word .docx package."""
    entry_names = validate_zip_archive_safety(archive_path, filename, settings)
    name_set = set(entry_names)

    if "xl/workbook.xml" in name_set or "ppt/presentation.xml" in name_set:
        kind = "xlsx" if "xl/workbook.xml" in name_set else "pptx"
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            f"Uploaded OOXML package is a '{kind}' file rather than a Word .docx document.",
            stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            recovery_hint="Upload a Word .docx document or use a matching file extension (.xlsx / .pptx).",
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

    part_inventory, warnings = _inspect_opc_content_types_and_inventory(
        archive_path,
        expected_main_types=DOCX_MAIN_CONTENT_TYPES,
        expected_label="WordprocessingML (.docx)",
        settings=settings,
    )

    return DetectedDocxPackage(
        detected_format="docx",
        filter_id="docx-ooxml-direct",
        filter_version="1.0.0",
        entry_names=entry_names,
        part_inventory=part_inventory,
        package_warnings=warnings,
        media_type=FORMAT_MEDIA_TYPES["docx"],
        canonical_extension=".docx",
    )


def detect_and_validate_xlsx(
    archive_path: Path, filename: str, settings: Settings
) -> DetectedDocumentPackage:
    """Validate archive safety and OPC structure for an Excel .xlsx workbook."""
    entry_names = validate_ooxml_zip_archive_safety(archive_path, filename, settings)
    name_set = set(entry_names)

    if "word/document.xml" in name_set or "ppt/presentation.xml" in name_set:
        actual = "docx" if "word/document.xml" in name_set else "pptx"
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            f"Uploaded '{filename}' has a '.xlsx' extension, but its OPC structure is '{actual}'.",
            stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            recovery_hint=f"Rename or re-save the file with the matching '.{actual}' extension.",
            diagnostics={"detected_ooxml_package": actual},
        )

    missing_required = sorted(REQUIRED_XLSX_PARTS - name_set)
    if missing_required:
        raise CatDomainError(
            DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART,
            f"Malformed .xlsx package is missing required OPC part(s): {', '.join(missing_required)}.",
            stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            recovery_hint="Ensure the file is a valid Excel .xlsx workbook containing xl/workbook.xml.",
            diagnostics={"missing_parts": missing_required},
        )

    part_inventory, warnings = _inspect_opc_content_types_and_inventory(
        archive_path,
        expected_main_types=XLSX_MAIN_CONTENT_TYPES,
        expected_label="SpreadsheetML (.xlsx)",
        settings=settings,
    )

    return DetectedDocumentPackage(
        detected_format="xlsx",
        filter_id="xlsx-ooxml-direct",
        filter_version="1.0.0",
        entry_names=entry_names,
        part_inventory=part_inventory,
        package_warnings=warnings,
        media_type=FORMAT_MEDIA_TYPES["xlsx"],
        canonical_extension=".xlsx",
    )


def detect_and_validate_pptx(
    archive_path: Path, filename: str, settings: Settings
) -> DetectedDocumentPackage:
    """Validate archive safety and OPC structure for a PowerPoint .pptx presentation."""
    entry_names = validate_ooxml_zip_archive_safety(archive_path, filename, settings)
    name_set = set(entry_names)

    if "word/document.xml" in name_set or "xl/workbook.xml" in name_set:
        actual = "docx" if "word/document.xml" in name_set else "xlsx"
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            f"Uploaded '{filename}' has a '.pptx' extension, but its OPC structure is '{actual}'.",
            stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            recovery_hint=f"Rename or re-save the file with the matching '.{actual}' extension.",
            diagnostics={"detected_ooxml_package": actual},
        )

    missing_required = sorted(REQUIRED_PPTX_PARTS - name_set)
    if missing_required:
        raise CatDomainError(
            DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART,
            f"Malformed .pptx package is missing required OPC part(s): {', '.join(missing_required)}.",
            stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            recovery_hint="Ensure the file is a valid PowerPoint .pptx presentation containing ppt/presentation.xml.",
            diagnostics={"missing_parts": missing_required},
        )

    part_inventory, warnings = _inspect_opc_content_types_and_inventory(
        archive_path,
        expected_main_types=PPTX_MAIN_CONTENT_TYPES,
        expected_label="PresentationML (.pptx)",
        settings=settings,
    )

    return DetectedDocumentPackage(
        detected_format="pptx",
        filter_id="pptx-ooxml-direct",
        filter_version="1.0.0",
        entry_names=entry_names,
        part_inventory=part_inventory,
        package_warnings=warnings,
        media_type=FORMAT_MEDIA_TYPES["pptx"],
        canonical_extension=".pptx",
    )


def _detect_mqxliff_package(
    root: Any,
    filename: str,
    raw: bytes,
    evidence: list[str],
) -> DetectedDocumentPackage:
    """Build the detected-package record for a validated memoQ MQXLIFF document."""
    from app.filters.mqxliff.dialect import MQ_NS

    return DetectedDocumentPackage(
        detected_format="mqxliff",
        filter_id="mqxliff-memoq-v1",
        filter_version="1.0.0",
        entry_names=[filename],
        part_inventory=[
            {
                "part_name": filename,
                "size_bytes": len(raw),
                "compress_size": len(raw),
                "content_type": FORMAT_MEDIA_TYPES["mqxliff"],
                "translatable": True,
            }
        ],
        package_warnings=[
            {
                "code": "mqxliff.dialect_detected",
                "message": (
                    "memoQ bilingual (MQXLIFF) detected via memoQ namespace "
                    f"'{MQ_NS}' usage: {', '.join(evidence[:8])}."
                ),
                "evidence": evidence,
            }
        ],
        media_type=FORMAT_MEDIA_TYPES["mqxliff"],
        canonical_extension=".mqxliff",
    )


def _detect_txlf_package(
    root: etree._Element,
    filename: str,
    raw: bytes,
    evidence: list[str],
) -> DetectedDocumentPackage:
    """Wordfast TXLF detection result (evidence: concrete gs4tr usage sites)."""
    from app.filters.txlf.dialect import TXLF_NS

    return DetectedDocumentPackage(
        detected_format="txlf",
        filter_id="txlf-wordfast-v1",
        filter_version="1.0.0",
        entry_names=[filename],
        part_inventory=[
            {
                "part_name": filename,
                "size_bytes": len(raw),
                "compress_size": len(raw),
                "content_type": FORMAT_MEDIA_TYPES["txlf"],
                "translatable": True,
            }
        ],
        package_warnings=[
            {
                "code": "txlf.dialect_detected",
                "message": (
                    f"Wordfast TXLF (OASIS XLIFF 1.2 + gs4tr extension namespace "
                    f"'{TXLF_NS}') detected from usage evidence: {', '.join(evidence[:6])}."
                ),
            }
        ],
        media_type=FORMAT_MEDIA_TYPES["txlf"],
        canonical_extension=".txlf",
    )


def _detect_mxliff_package(
    root: Any,
    filename: str,
    raw: bytes,
    evidence: list[str],
) -> DetectedDocumentPackage:
    """Build the detected-package record for a validated Phrase/Memsource MXLIFF document."""
    from app.filters.mxliff.dialect import MX_NS

    return DetectedDocumentPackage(
        detected_format="mxliff",
        filter_id="mxliff-phrase-v1",
        filter_version="1.0.0",
        entry_names=[filename],
        part_inventory=[
            {
                "part_name": filename,
                "size_bytes": len(raw),
                "compress_size": len(raw),
                "content_type": FORMAT_MEDIA_TYPES["mxliff"],
                "translatable": True,
            }
        ],
        package_warnings=[
            {
                "code": "mxliff.dialect_detected",
                "message": (
                    "Phrase/Memsource bilingual (MXLIFF) detected via Phrase namespace "
                    f"'{MX_NS}' usage: {', '.join(evidence[:8])}."
                ),
                "evidence": evidence,
            }
        ],
        media_type=FORMAT_MEDIA_TYPES["mxliff"],
        canonical_extension=".mxliff",
    )


def _looks_like_android_resources_root(raw: bytes) -> bool:
    """Cheap, structural pre-check used only when the hardened parser already failed.

    A document whose *root* element is ``<resources>`` is an attempted Android values file;
    it is worth re-running through the Android loader so the caller receives the Android
    typing (``ANDROID_MALFORMED``/``XML_DEPTH_EXCEEDED``) instead of a generic XML error.
    """
    payload = raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw
    text = payload.lstrip()
    if text.startswith(b"<?xml"):
        declaration_end = text.find(b"?>")
        if declaration_end == -1:
            return False
        text = text[declaration_end + 2 :].lstrip()
    return text.startswith(b"<resources") and text[10:11] in {
        b" ",
        b"\t",
        b"\r",
        b"\n",
        b">",
        b"/",
    }


def _android_typed_parse_failure(
    raw: bytes, filename: str, settings: Settings, xml_exc: CatDomainError
) -> CatDomainError:
    """Re-type an XML parse failure through the Android loader when the root is Android."""
    if not _looks_like_android_resources_root(raw):
        return xml_exc
    from app.filters.android_resources.document import load_android_document

    try:
        load_android_document(
            raw,
            filename,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
            max_resources=settings.max_android_resources,
        )
    except CatDomainError as android_exc:
        if str(android_exc.code).startswith("ANDROID_") or (
            android_exc.code == DiagnosticErrorCode.XML_DEPTH_EXCEEDED
        ):
            return android_exc
    return xml_exc


def detect_and_validate_document(
    file_path: Path,
    filename: str,
    settings: Settings,
) -> DetectedDocumentPackage:
    """Unified multi-format detector and security gate for all supported CAT source formats."""
    ext = Path(filename).suffix.lower()

    if ext in MACRO_EXTENSIONS:
        raise CatDomainError(
            DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED,
            f"Macro-enabled Office files ({ext}) are rejected by security policy.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Save the file without macros as .docx, .xlsx, or .pptx and upload again.",
            diagnostics={"filename": filename, "extension": ext},
        )

    with file_path.open("rb") as f:
        header = f.read(16)

    # NOTE: `.pot` is ambiguous — GNU gettext *template* catalogs and legacy PowerPoint
    # templates share the extension. The binary signature decides: OLE2 payloads are
    # rejected below as legacy Office, real gettext templates are UTF-8 text catalogs.
    pot_is_gettext_template = ext == ".pot" and not header.startswith(OLE2_MAGIC)

    if ext in LEGACY_BINARY_OFFICE_EXTENSIONS and not pot_is_gettext_template:
        raise CatDomainError(
            DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
            f"Legacy binary Office format ({ext}) is not supported directly.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Open the file in Office/LibreOffice and save as .docx, .xlsx, or .pptx before uploading.",
            diagnostics={"filename": filename, "extension": ext},
        )

    if header.startswith(OLE2_MAGIC):
        raise CatDomainError(
            DiagnosticErrorCode.LEGACY_BINARY_DOC_UNSUPPORTED,
            "Uploaded file is a legacy OLE2 binary Office document rather than a supported modern format.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Save the document as .docx, .xlsx, or .pptx before uploading.",
            diagnostics={"filename": filename, "extension": ext},
        )

    if ext not in EXTENSION_TO_FORMAT:
        if header.startswith(PDF_MAGIC):
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                f"Uploaded '{filename}' has extension '{ext or '(none)'}', but its binary header is '%PDF-'.",
                stage=ProcessingStage.FORMAT_DETECT,
                recovery_hint="Rename the file with a '.pdf' extension before uploading.",
                diagnostics={
                    "filename": filename,
                    "extension": ext,
                    "detected_signature": "pdf",
                },
            )
        vendor_hint = VENDOR_DIALECT_EXTENSION_HINTS.get(ext)
        if vendor_hint is not None:
            raise CatDomainError(
                DiagnosticErrorCode.MQXLIFF_PACKAGE_UNSUPPORTED,
                f"Uploaded '{filename}': {vendor_hint['message']}",
                stage=ProcessingStage.FORMAT_DETECT,
                recovery_hint=vendor_hint["hint"],
                diagnostics={
                    "filename": filename,
                    "extension": ext,
                    "vendor_dialect": vendor_hint["code"],
                    "reason": "unsupported_vendor_bilingual_container",
                },
            )
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            f"File extension '{ext or '(none)'}' is not a supported CAT source document format.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint=(
                "Supported formats: .docx, .xlsx, .pptx, .html, .xml, .md, .json, .pdf, "
                ".idml, .xlf, .xliff, .sdlxliff, .mqxliff, .mxliff, .txlf, .yml, .yaml, .po, "
                ".pot, .resx, .strings, .stringsdict, and .xcstrings."
            ),
            diagnostics={
                "filename": filename,
                "extension": ext,
                "supported_formats": list(SUPPORTED_DOCUMENT_FORMATS),
            },
        )

    fmt = EXTENSION_TO_FORMAT[ext]
    if fmt != "pdf" and header.startswith(PDF_MAGIC):
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            f"Uploaded '{filename}' has a '{ext}' extension, but its binary header is '%PDF-'.",
            stage=ProcessingStage.FORMAT_DETECT,
            recovery_hint="Rename the file with a '.pdf' extension before uploading.",
            diagnostics={
                "filename": filename,
                "extension": ext,
                "detected_signature": "pdf",
            },
        )
    if fmt == "pdf":
        from app.security.pdf_guard import PDF_MEDIA_TYPE, validate_pdf_document_safety

        pdf_summary = validate_pdf_document_safety(file_path, filename, settings)
        part_inv = [
            {
                "part_name": f"pdf/page-{p.page_number:04d}",
                "page_number": p.page_number,
                "width_pt": p.width_pt,
                "height_pt": p.height_pt,
                "rotation_deg": p.rotation_deg,
                "image_count": p.image_count,
                "size_bytes": pdf_summary.file_size_bytes if p.page_number == 1 else 0,
                "compress_size": pdf_summary.file_size_bytes
                if p.page_number == 1
                else 0,
                "content_type": PDF_MEDIA_TYPE,
                "translatable": True,
            }
            for p in pdf_summary.pages
        ]
        return DetectedDocumentPackage(
            detected_format="pdf",
            filter_id="pdf-tiered-v1",
            filter_version="1.0.0",
            entry_names=[f"pdf/page-{p.page_number:04d}" for p in pdf_summary.pages],
            part_inventory=part_inv,
            package_warnings=pdf_summary.warnings,
            media_type=PDF_MEDIA_TYPE,
            canonical_extension=".docx",
        )
    if fmt == "docx":
        # Check cross-OOXML mismatch clearly for multi-format users
        entry_names = validate_ooxml_zip_archive_safety(file_path, filename, settings)
        name_set = set(entry_names)
        if "xl/workbook.xml" in name_set or "ppt/presentation.xml" in name_set:
            actual = "xlsx" if "xl/workbook.xml" in name_set else "pptx"
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                f"Uploaded '{filename}' has a '.docx' extension, but its OPC structure is '{actual}'.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                recovery_hint=f"Rename the file with a '.{actual}' extension before uploading.",
                diagnostics={"detected_ooxml_package": actual},
            )
        return detect_and_validate_docx(file_path, filename, settings)
    if fmt == "xlsx":
        return detect_and_validate_xlsx(file_path, filename, settings)
    if fmt == "pptx":
        return detect_and_validate_pptx(file_path, filename, settings)

    if fmt == "idml":
        from app.filters.idml.package import IDML_MIMETYPE

        entry_names = validate_zip_archive_safety(file_path, filename, settings)
        name_set = set(entry_names)
        # Cross-format disguises: an OOXML/OPC package renamed to .idml.
        if "[Content_Types].xml" in name_set or "word/document.xml" in name_set:
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                f"Uploaded '{filename}' has a '.idml' extension, but its package structure is OOXML/OPC.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                recovery_hint="Rename the file to its real extension (.docx/.xlsx/.pptx) before uploading.",
                diagnostics={"detected_package": "ooxml"},
            )
        if "mimetype" not in name_set:
            raise CatDomainError(
                DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART,
                f"IDML package '{filename}' is missing the required 'mimetype' entry.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                http_status=400,
                diagnostics={"filename": filename, "missing_entry": "mimetype"},
            )
        if DESIGNMAP_ENTRY not in name_set:
            raise CatDomainError(
                DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART,
                f"IDML package '{filename}' is missing the required 'designmap.xml' entry.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                http_status=400,
                diagnostics={"filename": filename, "missing_entry": "designmap.xml"},
            )
        with zipfile.ZipFile(file_path, "r") as zf:
            try:
                mimetype_raw = zf.read("mimetype")
            except KeyError as exc:  # pragma: no cover — name_set already checked
                raise CatDomainError(
                    DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART,
                    f"IDML package '{filename}' is missing 'mimetype'.",
                    stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                    http_status=400,
                ) from exc
            infos = zf.infolist()

        # IDML/UCF packaging rule (Adobe IDML specification; same OCF convention as
        # EPUB/ODF): `mimetype` MUST be the FIRST archive entry AND stored WITHOUT
        # compression so readers can sniff the package type from the opening bytes.
        # InDesign rejects packages that violate this (fail closed).
        if not infos or infos[0].filename != "mimetype":
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                (
                    f"IDML package '{filename}' is non-conforming: 'mimetype' must be the "
                    "FIRST entry in the ZIP archive."
                ),
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                http_status=400,
                recovery_hint=(
                    "Repack the IDML with 'mimetype' first and uncompressed "
                    "(e.g. `zip -X0 out.idml mimetype` then `zip -rX9 out.idml * -x mimetype`)."
                ),
                diagnostics={
                    "filename": filename,
                    "reason": "mimetype_not_first_entry",
                    "first_entry": infos[0].filename if infos else None,
                },
            )
        if infos[0].compress_type != zipfile.ZIP_STORED:
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                (
                    f"IDML package '{filename}' is non-conforming: the 'mimetype' entry "
                    "must be stored uncompressed (ZIP_STORED)."
                ),
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                http_status=400,
                recovery_hint=(
                    "Repack the IDML with an uncompressed 'mimetype' entry "
                    "(e.g. `zip -X0 out.idml mimetype` then `zip -rX9 out.idml * -x mimetype`)."
                ),
                diagnostics={
                    "filename": filename,
                    "reason": "mimetype_compressed",
                    "compress_type": int(infos[0].compress_type),
                },
            )
        if len(mimetype_raw) > 256:
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                f"IDML package '{filename}' has an oversized 'mimetype' entry.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                diagnostics={"filename": filename, "size_bytes": len(mimetype_raw)},
            )
        if mimetype_raw.decode("utf-8", errors="replace").strip() != IDML_MIMETYPE:
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                f"Uploaded '{filename}' has a '.idml' extension, but its mimetype is not an InDesign IDML package.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                recovery_hint="Export a genuine Adobe InDesign IDML package and upload again.",
                diagnostics={"filename": filename, "expected_mimetype": IDML_MIMETYPE},
            )
        part_inventory = [
            {
                "part_name": info.filename,
                "size_bytes": info.file_size,
                "compress_size": info.compress_size,
                "translatable": info.filename.startswith("Stories/")
                and info.filename.endswith(".xml"),
            }
            for info in infos
        ]
        return DetectedDocumentPackage(
            detected_format="idml",
            filter_id="idml-package-v1",
            filter_version="1.0.0",
            entry_names=entry_names,
            part_inventory=part_inventory,
            package_warnings=[],
            media_type=FORMAT_MEDIA_TYPES["idml"],
            canonical_extension=".idml",
        )

    if fmt == "mqxliff":
        # memoQ bilingual format: routed to its own filter, never to the generic XLIFF 1.2
        # filter (one trans-unit per memoQ segment, memoQ state on the unit itself).
        from app.filters.mqxliff import dialect as _mqxliff_dialect

        _mq_text, _mq_bom, mq_raw = validate_utf8_text_document_safety(
            file_path, filename, settings, check_html_dtd=False
        )
        if mq_raw.startswith(b"\xef\xbb\xbf"):
            mq_raw = mq_raw[3:]
        mq_root = safe_xml_fromstring(
            mq_raw,
            filename,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        if not _mqxliff_dialect.mq_evidence(mq_root):
            # A Phrase MXLIFF renamed to `.mqxliff` is a supported format under the *wrong*
            # extension: say so precisely instead of "this is not memoQ".
            from app.filters.mxliff import dialect as _mxliff_dialect

            if _mxliff_dialect.mx_evidence(mq_root):
                raise CatDomainError(
                    DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED,
                    (
                        f"Uploaded '{filename}' carries Phrase/Memsource MXLIFF namespace "
                        f"usage ('{_mxliff_dialect.MX_NS}'), not memoQ MQXLIFF. It was not "
                        "imported with the memoQ filter because the two dialects have "
                        "different segment state and inline-tag models."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint=(
                        "Rename the file to '.mxliff' to import it with the Phrase/Memsource "
                        "MXLIFF filter."
                    ),
                    diagnostics={
                        "filename": filename,
                        "expected_format": "mqxliff",
                        "detected_format": "mxliff",
                        "reason": "phrase_mxliff_dialect_detected",
                    },
                )
        _mqxliff_dialect.validate_dialect_root(mq_root, filename)
        return _detect_mqxliff_package(
            mq_root, filename, mq_raw, _mqxliff_dialect.mq_evidence(mq_root)
        )

    if fmt == "txlf":
        # Wordfast TXLF is its own dialect (XLIFF 1.2 + gs4tr extension). Never routed through
        # the generic XLIFF, SDLXLIFF, memoQ or Phrase filters.
        from app.filters.txlf import dialect as _txlf_dialect

        with file_path.open("rb") as probe:
            head = probe.read(4)
        if head.startswith((b"PK\x03\x04", b"PK\x05\x06", OLE2_MAGIC)):
            raise CatDomainError(
                DiagnosticErrorCode.TXLF_MALFORMED,
                (
                    f"Uploaded '{filename}' is a binary/ZIP container, but a Wordfast TXLF "
                    "document is a single plain-XML file."
                ),
                stage=ProcessingStage.FORMAT_DETECT,
                http_status=400,
                recovery_hint=(
                    "Upload the '.txlf' file Wordfast Pro writes (a single XML file), not a "
                    "zipped project package."
                ),
                diagnostics={
                    "filename": filename,
                    "extension": ext,
                    "detected_signature": "zip" if head.startswith(b"PK") else "ole2",
                },
            )
        _txlf_text, _txlf_bom, txlf_raw = validate_utf8_text_document_safety(
            file_path, filename, settings, check_html_dtd=False
        )
        if txlf_raw.startswith(b"\xef\xbb\xbf"):
            txlf_raw = txlf_raw[3:]
        txlf_root = safe_xml_fromstring(
            txlf_raw,
            filename,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
            # Wordfast keeps the original skeleton as CDATA in <skl><internal-file>.
            strip_cdata=False,
        )
        evidence = _txlf_dialect.validate_dialect_root(txlf_root, filename)
        return _detect_txlf_package(txlf_root, filename, txlf_raw, evidence)

    if fmt == "mxliff":
        # Phrase/Memsource bilingual format: its own dialect (m:confirmed/m:level state, inline
        # marks as text tokens). Never routed through the memoQ, SDL or generic XLIFF filters.
        from app.filters.mxliff import dialect as _mxliff_dialect

        with file_path.open("rb") as probe:
            head = probe.read(4)
        if head.startswith((b"PK\x03\x04", b"PK\x05\x06", OLE2_MAGIC)):
            raise CatDomainError(
                DiagnosticErrorCode.MXLIFF_PACKAGE_UNSUPPORTED,
                (
                    f"Uploaded '{filename}' is a binary/ZIP container, but a Phrase/Memsource "
                    "MXLIFF document is a single plain-XML file."
                ),
                stage=ProcessingStage.FORMAT_DETECT,
                http_status=400,
                recovery_hint=(
                    "Download the job as 'Bilingual MXLIFF' from Phrase TMS (a single .mxliff "
                    "XML file) — not an .mxlz package or an archive — and upload that file."
                ),
                diagnostics={
                    "filename": filename,
                    "extension": ext,
                    "vendor_dialect": "mxliff_package",
                    "detected_signature": "zip" if head.startswith(b"PK") else "ole2",
                },
            )
        _mx_text, _mx_bom, mx_raw = validate_utf8_text_document_safety(
            file_path, filename, settings, check_html_dtd=False
        )
        if mx_raw.startswith(b"\xef\xbb\xbf"):
            mx_raw = mx_raw[3:]
        mx_root = safe_xml_fromstring(
            mx_raw,
            filename,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        _mxliff_dialect.validate_dialect_root(mx_root, filename)
        return _detect_mxliff_package(
            mx_root, filename, mx_raw, _mxliff_dialect.mx_evidence(mx_root)
        )

    if fmt == "sdlxliff":
        # generic XLIFF 1.2 filter (segment identity lives in <mrk mtype="seg" mid="…">).
        from app.filters.sdlxliff import dialect as _sdlxliff_dialect

        _sdl_text, _sdl_bom, sdl_raw = validate_utf8_text_document_safety(
            file_path, filename, settings, check_html_dtd=False
        )
        if sdl_raw.startswith(b"\xef\xbb\xbf"):
            sdl_raw = sdl_raw[3:]
        sdl_root = safe_xml_fromstring(
            sdl_raw,
            filename,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        _sdlxliff_dialect.validate_dialect_root(sdl_root, filename)
        return DetectedDocumentPackage(
            detected_format="sdlxliff",
            filter_id="sdlxliff-studio-v1",
            filter_version="1.0.0",
            entry_names=[filename],
            part_inventory=[
                {
                    "part_name": filename,
                    "size_bytes": len(sdl_raw),
                    "compress_size": len(sdl_raw),
                    "content_type": FORMAT_MEDIA_TYPES["sdlxliff"],
                    "translatable": True,
                }
            ],
            package_warnings=[
                {
                    "code": "sdlxliff.dialect_detected",
                    "message": (
                        "SDL Trados Studio bilingual (SDLXLIFF 1.0) detected via SDL "
                        f"namespace '{_sdlxliff_dialect.SDL_NS}' evidence: "
                        f"{', '.join(_sdlxliff_dialect.sdl_evidence(sdl_root)[:6])}."
                    ),
                }
            ],
            media_type=FORMAT_MEDIA_TYPES["sdlxliff"],
            canonical_extension=".sdlxliff",
        )

    if fmt == "xliff":
        _xliff_text, _xliff_bom, xliff_raw = validate_utf8_text_document_safety(
            file_path, filename, settings, check_html_dtd=False
        )
        if xliff_raw.startswith(b"\xef\xbb\xbf"):
            xliff_raw = xliff_raw[3:]
        xliff_root = safe_xml_fromstring(
            xliff_raw,
            filename,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )

        def _local(tag: object) -> str:
            return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""

        if _local(xliff_root.tag) != "xliff":
            raise CatDomainError(
                DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
                f"Uploaded '{filename}' has an XLIFF extension but its root element is "
                f"'{_local(xliff_root.tag) or '(none)'}', not 'xliff'.",
                stage=ProcessingStage.INTERCHANGE_PARSE,
                recovery_hint="Export a genuine OASIS XLIFF 1.2 document and upload again.",
                diagnostics={
                    "filename": filename,
                    "root_element": _local(xliff_root.tag),
                },
            )
        # Exact OASIS namespace required (prefix-agnostic: `x:xliff` with the
        # correct URI is accepted; missing/foreign namespaces fail closed).
        from app.interchange.xliff import XLIFF_NS as _XLIFF_NS

        root_ns = (
            xliff_root.tag.split("}", 1)[0][1:]
            if isinstance(xliff_root.tag, str) and xliff_root.tag.startswith("{")
            else ""
        )
        # OASIS XLIFF 2.0 shares the `.xlf`/`.xliff` extensions with 1.2, so the version is
        # decided by the *validated root* (namespace + @version), never by the extension.
        from app.filters.xliff2.dialect import XLIFF2_NS as _XLIFF2_NS
        from app.filters.xliff21 import dialect as _xliff21_dialect
        from app.filters.xliff21.dialect import (
            XLIFF21_VERSION,
            XLIFF22_CORE_NS,
        )

        if root_ns == _XLIFF2_NS:
            # XLIFF 2.0 and 2.1 share this core namespace, so the *declared version* on the
            # validated root is the discriminator. A missing/unknown version is refused by
            # both profiles instead of falling through to the XLIFF 1.2 filter.
            #
            # The comparison is exact against the RAW attribute value: no ``strip()`` and no
            # normalisation, so a whitespace-padded " 2.1 " can never enter the 2.1 workflow.
            raw_declared = xliff_root.get("version")
            declared = "" if raw_declared is None else str(raw_declared)
            if declared == XLIFF21_VERSION:
                return _detect_xliff21_package(xliff_root, filename, xliff_raw)
            if declared.strip() == XLIFF21_VERSION:
                # A padded 2.1 is neither a 2.1 document nor an unsupported *2.0* version, so
                # it must not be reported through the 2.0 profile. Delegate to the 2.1
                # validator, which raises XLIFF21_VERSION_UNSUPPORTED with the raw value
                # preserved in its diagnostics (single source of truth for that message).
                _xliff21_dialect.validate_root(xliff_root, filename)
            return _detect_xliff2_package(xliff_root, filename, xliff_raw)
        if root_ns == XLIFF22_CORE_NS:
            # OASIS XLIFF 2.2 (Committee Specification, 13 March 2025) moved the core
            # vocabulary to its own namespace, so *here* the namespace alone is decisive —
            # but only together with an exact, raw @version="2.2". The 2.2 validator is the
            # single source of truth for that gate: it refuses a whitespace-padded "2.2",
            # a 2.0/2.1 declaration inside the 2.2 namespace, and a missing version with the
            # raw value preserved in its diagnostics. A 2.0/2.1 *root namespace* never
            # reaches this branch, so those workflows keep their existing behaviour.
            from app.filters.xliff22 import dialect as _xliff22_dialect

            _xliff22_dialect.validate_root(xliff_root, filename)
            return _detect_xliff22_package(xliff_root, filename, xliff_raw)
        # Report §16.2 rule 1: XLIFF is imported by *dialect* detection, not by extension.
        # A memoQ MQXLIFF document saved as `.xlf`/`.xliff` carries memoQ namespace usage and
        # must go to the memoQ filter; a plain XLIFF 1.2 file (including memoQ's own "plain
        # XLIFF for other tools" export) carries none and keeps the generic path.
        if root_ns == _XLIFF_NS:
            from app.filters.mqxliff import dialect as _mq_dialect

            mq_evidence = _mq_dialect.mq_evidence(xliff_root)
            if mq_evidence:
                _mq_dialect.validate_dialect_root(xliff_root, filename)
                return _detect_mqxliff_package(
                    xliff_root, filename, xliff_raw, mq_evidence
                )
            # Same rule for Phrase MXLIFF: a genuine Phrase bilingual file saved as .xlf/.xliff
            # is MXLIFF, not generic XLIFF 1.2.
            from app.filters.mxliff import dialect as _mxliff_dialect

            mx_evidence = _mxliff_dialect.mx_evidence(xliff_root)
            if mx_evidence:
                _mxliff_dialect.validate_dialect_root(xliff_root, filename)
                return _detect_mxliff_package(
                    xliff_root, filename, xliff_raw, mx_evidence
                )
            # And the same rule for Wordfast TXLF: a genuine TXLF saved as .xlf/.xliff carries
            # gs4tr usage and must reach the TXLF filter, never the generic XLIFF 1.2 path.
            from app.filters.txlf import dialect as _txlf_dialect

            txlf_evidence = _txlf_dialect.txlf_evidence(xliff_root)
            if txlf_evidence:
                _txlf_dialect.validate_dialect_root(xliff_root, filename)
                return _detect_txlf_package(
                    xliff_root, filename, xliff_raw, txlf_evidence
                )
        if root_ns != _XLIFF_NS:
            raise CatDomainError(
                DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH,
                (
                    f"Uploaded '{filename}': the XLIFF root element must use the OASIS "
                    f"XLIFF 1.2 namespace '{_XLIFF_NS}'; found "
                    f"'{root_ns or '(none)'}'."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                recovery_hint=(
                    'Declare xmlns="urn:oasis:names:tc:xliff:document:1.2" on the root '
                    "element (any prefix such as `x:` is accepted). A plain "
                    '<xliff version="1.2"> without the namespace is not valid XLIFF 1.2.'
                ),
                diagnostics={
                    "filename": filename,
                    "element": "xliff",
                    "expected_namespace": _XLIFF_NS,
                    "actual_namespace": root_ns or "(none)",
                    "reason": "root_namespace_missing_or_wrong",
                },
            )
        version = str(xliff_root.get("version") or "").strip()
        if version != "1.2":
            raise CatDomainError(
                DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
                (
                    f"XLIFF version '{version or 'unknown'}' is not supported in the OASIS "
                    "XLIFF 1.2 namespace; VeritasCAT supports OASIS XLIFF 1.2 and OASIS "
                    "XLIFF 2.0 (which uses its own namespace and filter)."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                recovery_hint=(
                    "Re-export the file as OASIS XLIFF 1.2 from your CAT tool. Vendor "
                    "dialects are imported by their own specialists instead: SDLXLIFF "
                    "(.sdlxliff), memoQ MQXLIFF (.mqxliff) and Phrase/Memsource MXLIFF "
                    "(.mxliff)."
                ),
                diagnostics={"filename": filename, "xliff_version": version},
            )
        return DetectedDocumentPackage(
            detected_format="xliff",
            filter_id="xliff-interchange-v1",
            filter_version="1.0.0",
            entry_names=[filename],
            part_inventory=[
                {
                    "part_name": filename,
                    "size_bytes": len(xliff_raw),
                    "compress_size": len(xliff_raw),
                    "content_type": FORMAT_MEDIA_TYPES["xliff"],
                    "translatable": True,
                }
            ],
            package_warnings=[],
            media_type=FORMAT_MEDIA_TYPES["xliff"],
            canonical_extension=".xlf",
        )

    if fmt == "yaml":
        from app.filters.yaml_filter.loader import load_yaml_document

        yaml_text, _yaml_bom, yaml_raw = validate_utf8_text_document_safety(
            file_path, filename, settings, check_html_dtd=False
        )
        # Full hardened load: syntax, duplicate keys, alias cap, tag whitelist,
        # depth/node limits and mapping-root check (fail closed with YAML_* codes).
        # Validate all YAML safety limits here (fail closed before any extraction).
        load_yaml_document(yaml_text, filename, settings)
        part_inv = [
            {
                "part_name": filename,
                "size_bytes": len(yaml_raw),
                "compress_size": len(yaml_raw),
                "content_type": FORMAT_MEDIA_TYPES["yaml"],
                "translatable": True,
            }
        ]
        return DetectedDocumentPackage(
            detected_format="yaml",
            filter_id="yaml-localization-v1",
            filter_version="1.0.0",
            entry_names=[filename],
            part_inventory=part_inv,
            package_warnings=[],
            media_type=FORMAT_MEDIA_TYPES["yaml"],
            canonical_extension=FORMAT_CANONICAL_EXTENSIONS["yaml"],
        )

    if fmt in {"po", "pot"}:
        from app.filters.gettext.catalog import load_catalog

        _po_text, _po_bom, po_raw = validate_utf8_text_document_safety(
            file_path, filename, settings, check_html_dtd=False
        )
        # Full hardened catalog read: syntax, escapes, duplicate identities, plural
        # structure and entry limits (fail closed with PO_* codes before extraction).
        load_catalog(_po_text, filename, max_entries=settings.max_gettext_entries)
        return DetectedDocumentPackage(
            detected_format=fmt,
            filter_id="gettext-pot-v1" if fmt == "pot" else "gettext-po-v1",
            filter_version="1.0.0",
            entry_names=[filename],
            part_inventory=[
                {
                    "part_name": filename,
                    "size_bytes": len(po_raw),
                    "compress_size": len(po_raw),
                    "content_type": FORMAT_MEDIA_TYPES[fmt],
                    "translatable": True,
                }
            ],
            package_warnings=[],
            media_type=FORMAT_MEDIA_TYPES[fmt],
            canonical_extension=FORMAT_CANONICAL_EXTENSIONS[fmt],
        )

    if fmt == "resx":
        from app.filters.resx.document import check_resx_encoding, load_resx_document

        # Encoding gate first: a UTF-16/code-page `.resx` gets the RESX-specific diagnostic
        # rather than the generic text-encoding one.
        check_resx_encoding(file_path.read_bytes(), filename)
        _resx_text, _resx_bom, resx_raw = validate_utf8_text_document_safety(
            file_path, filename, settings, check_html_dtd=False
        )
        # Hardened XML parse (DTD/XXE/depth/size) + RESX root/resource-key inventory.
        load_resx_document(
            resx_raw,
            filename,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
            max_resources=settings.max_resx_resources,
        )
        return DetectedDocumentPackage(
            detected_format="resx",
            filter_id="dotnet-resx-v1",
            filter_version="1.0.0",
            entry_names=[filename],
            part_inventory=[
                {
                    "part_name": filename,
                    "size_bytes": len(resx_raw),
                    "compress_size": len(resx_raw),
                    "content_type": FORMAT_MEDIA_TYPES["resx"],
                    "translatable": True,
                }
            ],
            package_warnings=[],
            media_type=FORMAT_MEDIA_TYPES["resx"],
            canonical_extension=FORMAT_CANONICAL_EXTENSIONS["resx"],
        )

    # Apple localization resources. The extension is only a candidate: each dialect's own
    # hardened reader must accept the *structure* before the format is claimed, so a
    # `.strings` that is really an XML plist, a `.stringsdict` that is not a property list or
    # a `.xcstrings` that is generic JSON is refused with a format-specific diagnostic.
    if fmt in _APPLE_EXTENSION_FORMATS:
        from app.filters.apple_localization.document import validate_apple_document

        raw = file_path.read_bytes()
        validate_apple_document(raw, filename, fmt=fmt, settings=settings)
        return DetectedDocumentPackage(
            detected_format=fmt,
            filter_id=_APPLE_FILTER_IDS[fmt],
            filter_version="1.0.0",
            entry_names=[filename],
            part_inventory=[
                {
                    "part_name": filename,
                    "size_bytes": len(raw),
                    "compress_size": len(raw),
                    "content_type": FORMAT_MEDIA_TYPES[fmt],
                    "translatable": True,
                }
            ],
            package_warnings=[],
            media_type=FORMAT_MEDIA_TYPES[fmt],
            canonical_extension=FORMAT_CANONICAL_EXTENSIONS[fmt],
        )

    # Text-based native formats: html, xml, md, json
    _text, _had_bom, raw = validate_utf8_text_document_safety(
        file_path,
        filename,
        settings,
        check_html_dtd=(fmt == "html"),
    )
    if fmt == "xml":
        # A `.stringsdict` renamed to `.xml` is still a stringsdict: `NSStringLocalizedFormatKey`
        # in a property list is unambiguous structural evidence.
        from app.filters.apple_localization.document import apple_stringsdict_evidence

        if apple_stringsdict_evidence(raw):
            from app.filters.apple_localization.document import validate_apple_document

            validate_apple_document(
                raw, filename, fmt="apple_stringsdict", settings=settings
            )
            return DetectedDocumentPackage(
                detected_format="apple_stringsdict",
                filter_id="apple-stringsdict-v1",
                filter_version="1.0.0",
                entry_names=[filename],
                part_inventory=[
                    {
                        "part_name": filename,
                        "size_bytes": len(raw),
                        "compress_size": len(raw),
                        "content_type": FORMAT_MEDIA_TYPES["apple_stringsdict"],
                        "translatable": True,
                    }
                ],
                package_warnings=[],
                media_type=FORMAT_MEDIA_TYPES["apple_stringsdict"],
                canonical_extension=FORMAT_CANONICAL_EXTENSIONS["apple_stringsdict"],
            )
        try:
            xml_root = safe_xml_fromstring(
                raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw,
                filename,
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )
        except CatDomainError as xml_exc:
            raise _android_typed_parse_failure(
                raw, filename, settings, xml_exc
            ) from xml_exc
        # `.xml` never decides the dialect on its own: an Android `res/values` document is
        # recognised by its resource-table structure (see `android_resource_evidence`).
        # Anything else keeps the existing generic/localization XML behaviour unchanged.
        from app.filters.android_resources.document import android_resource_evidence

        evidence = android_resource_evidence(xml_root)
        if not evidence["is_android"] and evidence.get("android_intent"):
            # Recognised as a *broken* Android values file: refuse with the Android typing
            # rather than quietly importing it through the generic XML workflow.
            raise CatDomainError(
                DiagnosticErrorCode.ANDROID_MALFORMED,
                (
                    f"Android resource file '{filename}' declares tools:locale but has no "
                    "resource with a valid Android resource name."
                ),
                stage=ProcessingStage.FORMAT_DETECT,
                http_status=400,
                recovery_hint=(
                    "Give every <string>, <string-array> and <plurals> element a valid "
                    "aapt2 resource name (lowercase a-z, 0-9 and underscore)."
                ),
                diagnostics={
                    "filename": filename,
                    "reason": str(evidence["android_intent"]),
                },
            )
        if evidence["is_android"]:
            return DetectedDocumentPackage(
                detected_format="android_resources",
                filter_id="android-resources-v1",
                filter_version="1.0.0",
                entry_names=[filename],
                part_inventory=[
                    {
                        "part_name": filename,
                        "size_bytes": len(raw),
                        "compress_size": len(raw),
                        "content_type": FORMAT_MEDIA_TYPES["android_resources"],
                        "translatable": True,
                    }
                ],
                package_warnings=[],
                media_type=FORMAT_MEDIA_TYPES["android_resources"],
                canonical_extension=FORMAT_CANONICAL_EXTENSIONS["android_resources"],
            )

    if fmt == "json":
        # A String Catalog uploaded with a `.json` extension keeps its specialist workflow:
        # `sourceLanguage` + `strings` + `version` is unambiguous catalog evidence, and the
        # catalog reader validates it before the format is claimed.
        from app.filters.apple_localization.document import (
            apple_json_catalog_evidence,
            validate_apple_document,
        )

        if apple_json_catalog_evidence(raw).get("is_catalog"):
            validate_apple_document(raw, filename, fmt="xcstrings", settings=settings)
            return DetectedDocumentPackage(
                detected_format="xcstrings",
                filter_id="apple-xcstrings-v1",
                filter_version="1.0.0",
                entry_names=[filename],
                part_inventory=[
                    {
                        "part_name": filename,
                        "size_bytes": len(raw),
                        "compress_size": len(raw),
                        "content_type": FORMAT_MEDIA_TYPES["xcstrings"],
                        "translatable": True,
                    }
                ],
                package_warnings=[],
                media_type=FORMAT_MEDIA_TYPES["xcstrings"],
                canonical_extension=FORMAT_CANONICAL_EXTENSIONS["xcstrings"],
            )

    filter_ids = {
        "html": "html-dom-v1",
        "xml": "xml-lxml-v1",
        "md": "markdown-ast-v1",
        "json": "json-structured-v1",
    }
    return DetectedDocumentPackage(
        detected_format=fmt,
        filter_id=filter_ids[fmt],
        filter_version="1.0.0",
        entry_names=[filename],
        part_inventory=[
            {
                "part_name": filename,
                "size_bytes": len(raw),
                "compress_size": len(raw),
                "content_type": FORMAT_MEDIA_TYPES[fmt],
                "translatable": True,
            }
        ],
        package_warnings=[],
        media_type=FORMAT_MEDIA_TYPES[fmt],
        canonical_extension=FORMAT_CANONICAL_EXTENSIONS[fmt],
    )


def _detect_xliff21_package(
    root: object, filename: str, raw: bytes
) -> DetectedDocumentPackage:
    """Build the detection record for an OASIS XLIFF 2.1 document.

    The root decision (shared 2.x core namespace + ``@version="2.1"`` exactly) is taken by
    :func:`app.filters.xliff21.dialect.validate_root`, which also rejects a 2.2 core
    namespace, a 2.2 version, an invalid ``xs:language`` tag and a non-``2.0`` ``its:version``.
    """
    from app.filters.xliff21 import dialect as _xliff21_dialect

    version = _xliff21_dialect.validate_root(root, filename)  # type: ignore[arg-type]
    src_lang = str(root.get("srcLang") or "").strip()  # type: ignore[attr-defined]
    trg_lang = str(root.get("trgLang") or "").strip()  # type: ignore[attr-defined]
    return DetectedDocumentPackage(
        detected_format="xliff21",
        filter_id="xliff21-core-v1",
        filter_version="1.0.0",
        entry_names=[filename],
        part_inventory=[
            {
                "part_name": filename,
                "size_bytes": len(raw),
                "compress_size": len(raw),
                "content_type": FORMAT_MEDIA_TYPES["xliff21"],
                "translatable": True,
            }
        ],
        package_warnings=[
            {
                "code": "xliff21.dialect_detected",
                "message": (
                    "OASIS XLIFF 2.1 core document detected via the shared XLIFF 2.x "
                    f"core namespace '{_xliff21_dialect.XLIFF21_CORE_NS}' and the declared "
                    f'version="{version}" (srcLang "{src_lang}", trgLang "'
                    f'{trg_lang or "(unset)"}"). XLIFF 2.1 reuses the 2.0 core namespace '
                    "and core schema, so the declared version — not the namespace — "
                    "selected this profile. The ITS Module and Change Tracking extension "
                    "are validated and preserved but not interpreted."
                ),
            }
        ],
        media_type=FORMAT_MEDIA_TYPES["xliff21"],
        canonical_extension=".xlf",
    )


def _detect_xliff22_package(
    root: object, filename: str, raw: bytes
) -> DetectedDocumentPackage:
    """Build the detection record for an OASIS XLIFF 2.2 document.

    The root decision (the 2.2 core namespace *and* the exact raw ``@version="2.2"``) has
    already been taken by :func:`app.filters.xliff22.dialect.validate_root`, which is also the
    single source of truth for the refusal messages (2.0/2.1 namespace, padded version,
    invalid language tag, non-``2.0`` ``its:version``).
    """
    from app.filters.xliff22 import dialect as _xliff22_dialect

    version = _xliff22_dialect.validate_root(root, filename)  # type: ignore[arg-type]
    src_lang = str(root.get("srcLang") or "").strip()  # type: ignore[attr-defined]
    trg_lang = str(root.get("trgLang") or "").strip()  # type: ignore[attr-defined]
    return DetectedDocumentPackage(
        detected_format="xliff22",
        filter_id="xliff22-core-v1",
        filter_version="1.0.0",
        entry_names=[filename],
        part_inventory=[
            {
                "part_name": filename,
                "size_bytes": len(raw),
                "compress_size": len(raw),
                "content_type": FORMAT_MEDIA_TYPES["xliff22"],
                "translatable": True,
            }
        ],
        package_warnings=[
            {
                "code": "xliff22.dialect_detected",
                "message": (
                    "OASIS XLIFF 2.2 core document detected via the XLIFF 2.2 core namespace "
                    f"'{_xliff22_dialect.XLIFF22_CORE_NS}' and the declared "
                    f'version="{version}" (srcLang "{src_lang}", trgLang "'
                    f'{trg_lang or "(unset)"}"). XLIFF 2.2 is an OASIS Committee '
                    "Specification (13 March 2025), not an OASIS Standard. The Plural, "
                    "Gender and Select module is interpreted per variant; the ITS module is "
                    "structurally validated and preserved; the metadata/matches/glossary/"
                    "fs/resourcedata/sizerestriction/validation modules are preserved but "
                    "not interpreted; the Change Tracking extension was removed from 2.2 and "
                    "is preserved as extension data only."
                ),
            }
        ],
        media_type=FORMAT_MEDIA_TYPES["xliff22"],
        canonical_extension=".xlf",
    )


def _detect_xliff2_package(
    root: object, filename: str, raw: bytes
) -> DetectedDocumentPackage:
    """Build the detection record for an OASIS XLIFF 2.0 document.

    The root namespace/version decision has already been taken by
    :func:`detect_and_validate_document`; this helper re-validates the root through the
    dedicated 2.0 dialect module (version + mandatory ``srcLang``) so a 2.0-shaped file with
    a foreign version fails closed instead of falling through to the 1.2 filter.
    """
    from app.filters.xliff2 import dialect as _xliff2_dialect

    version = _xliff2_dialect.validate_root(root, filename)  # type: ignore[arg-type]
    _ = version  # exact-2.0 gate; a 2.1 document is dispatched to its own profile
    src_lang = str(root.get("srcLang") or "").strip()  # type: ignore[attr-defined]
    trg_lang = str(root.get("trgLang") or "").strip()  # type: ignore[attr-defined]
    return DetectedDocumentPackage(
        detected_format="xliff2",
        filter_id="xliff2-core-v1",
        filter_version="1.0.0",
        entry_names=[filename],
        part_inventory=[
            {
                "part_name": filename,
                "size_bytes": len(raw),
                "compress_size": len(raw),
                "content_type": FORMAT_MEDIA_TYPES["xliff2"],
                "translatable": True,
            }
        ],
        package_warnings=[
            {
                "code": "xliff2.dialect_detected",
                "message": (
                    "OASIS XLIFF 2.0 core document detected via root namespace "
                    f"'{_xliff2_dialect.XLIFF2_NS}' and version=\"{version}\" "
                    f"(srcLang '{src_lang}', trgLang '{trg_lang or '(unset)'}'). Optional "
                    "XLIFF 2.0 modules are preserved but not interpreted."
                ),
            }
        ],
        media_type=FORMAT_MEDIA_TYPES["xliff2"],
        canonical_extension=".xlf",
    )
