"""Unified Multi-Format CAT Filter Registry (`docx`, `xlsx`, `pptx`, `html`, `xml`, `md`, `json`, `pdf`, `idml`, `xliff`, `xliff2`, `xliff21`, `xliff22`, `yaml`, `po`, `pot`, `resx`, `sdlxliff`, `mqxliff`, `mxliff`, `txlf`).

Dispatches source document parsing and deterministic native reconstruction across all
supported CAT formats while enforcing archive/UTF-8/XML security invariants.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import DocumentExportSummary, NodeExportInput
from app.filters.detector import (
    FORMAT_CANONICAL_EXTENSIONS,
    FORMAT_MEDIA_TYPES,
    SUPPORTED_DOCUMENT_FORMATS,
    detect_and_validate_document,
)
from app.filters.docx.exporter import reconstruct_docx_package
from app.filters.gettext import parse_gettext_document, reconstruct_gettext_document
from app.filters.docx.parser import ParsedDocxResult, parse_docx_package
from app.filters.html import parse_html_document, reconstruct_html_document
from app.filters.idml import parse_idml_package, reconstruct_idml_package
from app.filters.xliff import parse_xliff_document, reconstruct_xliff_document
from app.filters.yaml_filter import parse_yaml_document, reconstruct_yaml_document
from app.filters.json_filter import parse_json_document, reconstruct_json_document
from app.filters.markdown import parse_markdown_document, reconstruct_markdown_document
from app.filters.pdf import build_translated_docx_from_pdf, parse_pdf_document
from app.filters.pptx import parse_pptx_package, reconstruct_pptx_package
from app.filters.resx import parse_resx_document, reconstruct_resx_document
from app.filters.xlsx import parse_xlsx_package, reconstruct_xlsx_package
from app.filters.xml import parse_xml_document, reconstruct_xml_document
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT
from app.services.ocr_worker_client import OcrWorkerClientProtocol


def parse_document_package(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
    ocr_worker_client: OcrWorkerClientProtocol | None = None,
) -> ParsedDocxResult:
    """Detect format, enforce security boundaries, and parse into canonical IDR nodes & segments."""
    detected = detect_and_validate_document(file_path, filename, settings)
    fmt = detected.detected_format

    if fmt == "docx":
        return parse_docx_package(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "xlsx":
        return parse_xlsx_package(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "pptx":
        return parse_pptx_package(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "html":
        return parse_html_document(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "xml":
        return parse_xml_document(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "md":
        return parse_markdown_document(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "json":
        return parse_json_document(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "yaml":
        return parse_yaml_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "xliff":
        return parse_xliff_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "mqxliff":
        # memoQ bilingual documents are their own dialect (one trans-unit per memoQ segment,
        # memoQ state on the unit itself); never routed through the generic XLIFF or
        # SDLXLIFF parsers.
        from app.filters.mqxliff.parser import parse_mqxliff_document

        return parse_mqxliff_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "mxliff":
        # Phrase/Memsource bilingual documents are their own dialect (m:confirmed/m:level
        # state, inline marks as text tokens); never routed through the generic XLIFF, SDLXLIFF
        # or memoQ MQXLIFF parsers.
        from app.filters.mxliff.parser import parse_mxliff_document

        return parse_mxliff_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "txlf":
        # Wordfast TXLF is its own dialect (OASIS XLIFF 1.2 + the gs4tr extension namespace,
        # XLIFF state plus gs4tr lock/score/seginfo state); never routed through the generic
        # XLIFF, SDLXLIFF, memoQ or Phrase parsers.
        from app.filters.txlf.parser import parse_txlf_document

        return parse_txlf_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "sdlxliff":
        from app.filters.sdlxliff.parser import parse_sdlxliff_document

        return parse_sdlxliff_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "xliff2":
        # OASIS XLIFF 2.0 is a dedicated filter: it shares the `.xlf`/`.xliff` extension
        # with XLIFF 1.2 but not the document model, so it never routes through the 1.2
        # filter, the SDLXLIFF filter or the 1.2 audit-exchange exporter.
        from app.filters.xliff2.parser import parse_xliff2_document

        return parse_xliff2_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "xliff21":
        # OASIS XLIFF 2.1: same core namespace and core schema as 2.0, dispatched here by the
        # *declared version* only. It runs the shared 2.x engine through the 2.1 profile, so it
        # never routes through the 2.0, 1.2, SDLXLIFF or vendor filters.
        from app.filters.xliff21.parser import parse_xliff21_document

        return parse_xliff21_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "xliff22":
        # OASIS XLIFF 2.2 (Committee Specification, 13 March 2025) moved the core vocabulary
        # to its own namespace, so it is a format of its own — never routed through the 2.0
        # or 2.1 profiles, and never through the 1.2 / SDLXLIFF / vendor filters.
        from app.filters.xliff22.parser import parse_xliff22_document

        return parse_xliff22_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt in {"po", "pot"}:
        return parse_gettext_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "android_resources":
        # Android `res/values` files are their own resource-table grammar (plural quantity
        # identities, printf placeholders, `<xliff:g>` payloads); they must never route
        # through the generic XML filter, which would treat `<string>` as prose and flatten
        # plural variants.
        from app.filters.android_resources.parser import (
            parse_android_resources_document,
        )

        return parse_android_resources_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt in ("apple_strings", "apple_stringsdict", "xcstrings"):
        # Apple localization resources have three unrelated grammars (OpenStep string table,
        # XML property list, String Catalog JSON). They must never route through the generic
        # JSON/XML filters, which would flatten plural categories and device variations and
        # lose the key identity that export needs.
        from app.filters.apple_localization.parser import (
            parse_apple_localization_document,
        )

        return parse_apple_localization_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
            fmt=fmt,
        )
    if fmt == "resx":
        return parse_resx_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "idml":
        return parse_idml_package(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )
    if fmt == "pdf":
        return parse_pdf_document(
            file_path,
            filename,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
            detected=detected,
            ocr_worker_client=ocr_worker_client,
        )

    raise CatDomainError(
        DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
        f"Unsupported document format '{fmt}'.",
        stage=ProcessingStage.FORMAT_DETECT,
        diagnostics={"format": fmt, "supported_formats": list(SUPPORTED_DOCUMENT_FORMATS)},
    )


def reconstruct_document_package(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    detected_format: str,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a native deliverable in its original format and run post-export validation."""
    fmt = detected_format.strip().lower()

    if fmt == "docx":
        docx_summary = reconstruct_docx_package(
            source_path,
            export_nodes,
            target_locale=target_locale,
            settings=settings,
        )
        return DocumentExportSummary(
            output_bytes=docx_summary.docx_bytes,
            export_format="docx",
            media_type=FORMAT_MEDIA_TYPES["docx"],
            canonical_extension=".docx",
            modified_parts=docx_summary.modified_parts,
            reconstructed_nodes=docx_summary.reconstructed_paragraphs,
            untouched_parts_count=docx_summary.untouched_parts_count,
            validation_report=docx_summary.validation_report,
        )
    if fmt == "xlsx":
        return reconstruct_xlsx_package(
            source_path,
            export_nodes,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "pptx":
        return reconstruct_pptx_package(
            source_path,
            export_nodes,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "html":
        return reconstruct_html_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "xml":
        return reconstruct_xml_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "md":
        return reconstruct_markdown_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "json":
        return reconstruct_json_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "yaml":
        return reconstruct_yaml_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "xliff":
        return reconstruct_xliff_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "mqxliff":
        from app.filters.mqxliff.exporter import reconstruct_mqxliff_document

        return reconstruct_mqxliff_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "mxliff":
        from app.filters.mxliff.exporter import reconstruct_mxliff_document

        return reconstruct_mxliff_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "txlf":
        from app.filters.txlf.exporter import reconstruct_txlf_document

        return reconstruct_txlf_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "sdlxliff":
        from app.filters.sdlxliff.exporter import reconstruct_sdlxliff_document

        return reconstruct_sdlxliff_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "xliff2":
        from app.filters.xliff2.exporter import reconstruct_xliff2_document

        return reconstruct_xliff2_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "xliff21":
        from app.filters.xliff21.exporter import reconstruct_xliff21_document

        return reconstruct_xliff21_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "xliff22":
        from app.filters.xliff22.exporter import reconstruct_xliff22_document

        return reconstruct_xliff22_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt in {"po", "pot"}:
        return reconstruct_gettext_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "android_resources":
        from app.filters.android_resources.exporter import (
            reconstruct_android_resources_document,
        )

        return reconstruct_android_resources_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt in ("apple_strings", "apple_stringsdict", "xcstrings"):
        from app.filters.apple_localization.exporter import (
            reconstruct_apple_localization_document,
        )

        return reconstruct_apple_localization_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "resx":
        return reconstruct_resx_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "idml":
        return reconstruct_idml_package(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )
    if fmt == "pdf":
        return build_translated_docx_from_pdf(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
        )

    raise CatDomainError(
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
        f"No native reconstructor registered for document format '{detected_format}'.",
        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        diagnostics={
            "format": detected_format,
            "supported_formats": list(FORMAT_CANONICAL_EXTENSIONS.keys()),
        },
    )
