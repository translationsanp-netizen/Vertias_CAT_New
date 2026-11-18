"""Tier-2 Headless LibreOffice Visual Preview orchestration, sidecar client, and worker.

Implements Post-v1 Phase 3 (`Report §5.6, §18.2, §24.1`):
- Explicit Format Capability Matrix (`supported_native`, `supported_via_adapter`, `unsupported`)
  across all 7 CAT filters (`docx`, `xlsx`, `pptx`, `html`, `xml`, `md`, `json`).
- Non-mutating source/target candidate document assembly via `reconstruct_document_package`
  preserving immutable source artifacts and keeping preview renders strictly separate from
  authoritative `ExportDelivery` / `DeliveryPackage` artifacts.
- `ProcessingJob` (`job_type='render_preview'`) + `ArtifactStore` (`kind='preview'`) integration
  with end-to-end SHA-256 verification.
- Background daemon worker (`VisualPreviewRenderWorker`) with instant event wake-up, stale-job
  recovery, and sanitized failure diagnostics (zero internal path/credential/stack-trace leakage).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import threading
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Callable, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    Artifact,
    AuditEvent,
    DocumentModel,
    DocumentNode,
    ProcessingJob,
    Segment,
    SourceFileVersion,
    VisualPreviewPage,
    VisualPreviewRender,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import is_rtl_locale
from app.domain.tags import TagSpec, parse_tagged_text_to_ast, render_plain_text, validate_target_tags
from app.filters.docx.exporter import NodeExportInput
from app.filters.registry import reconstruct_document_package
from app.security.auth import ActorContext
from app.services.document_service import FORMAT_CANONICAL_EXTENSIONS, resolve_document_and_version
from app.storage.artifacts import ArtifactStore

logger = logging.getLogger("tmu_cat.visual_preview")

_ABS_PATH_REDACT_RE = re.compile(r"/(?:tmp|var|home|usr|opt|etc|app|proc|root)[/A-Za-z0-9._\-]+")

# Canonical Format Capability Matrix mirrored with `tmu_render_sidecar.capability_matrix`
VISUAL_FORMAT_CAPABILITY_MATRIX: dict[str, dict[str, Any]] = {
    "docx": {
        "format": "docx",
        "support_status": "supported_native",
        "supported": True,
        "canonical_extension": ".docx",
        "pdf_export_filter": "pdf:writer_pdf_Export",
        "adapter_id": None,
        "fidelity_tier": 2,
        "fidelity_label": "Tier 2 — Visual Layout Preview (LibreOffice Writer)",
        "honest_explanation": (
            "Rendered via headless LibreOffice Writer. Pagination, tables, headers/footers, "
            "and RTL paragraph runs approximate print layout using open-source fonts installed "
            "in the sidecar container (exact Microsoft Word pagination may vary slightly when "
            "proprietary fonts are substituted)."
        ),
        "security_notes": [
            "Macros/VBA streams and legacy binary OLE2 containers are rejected.",
            "External relationships and DDE/INCLUDEPICTURE/INCLUDETEXT fields are neutralized offline.",
        ],
    },
    "xlsx": {
        "format": "xlsx",
        "support_status": "supported_native",
        "supported": True,
        "canonical_extension": ".xlsx",
        "pdf_export_filter": "pdf:calc_pdf_Export",
        "adapter_id": None,
        "fidelity_tier": 2,
        "fidelity_label": "Tier 2 — Visual Sheet Preview (LibreOffice Calc)",
        "honest_explanation": (
            "Rendered via headless LibreOffice Calc across workbook sheets using print-page pagination. "
            "Wide worksheets may split across multiple pages according to workbook print setup."
        ),
        "security_notes": [
            "Macros/VBA streams (`vbaProject.bin`, `xl/macrosheets`) and external workbook links are rejected or stripped.",
            "External links and network recalculation are disabled.",
        ],
    },
    "pptx": {
        "format": "pptx",
        "support_status": "supported_native",
        "supported": True,
        "canonical_extension": ".pptx",
        "pdf_export_filter": "pdf:impress_pdf_Export",
        "adapter_id": None,
        "fidelity_tier": 2,
        "fidelity_label": "Tier 2 — Visual Slide Preview (LibreOffice Impress)",
        "honest_explanation": (
            "Rendered slide-by-slide via headless LibreOffice Impress. Slide geometry, shapes, "
            "and table text boxes are preserved; speaker notes remain inspectable in Tier-1 Structural Preview."
        ),
        "security_notes": [
            "Macros/VBA projects and external media/action relationships are rejected or neutralized.",
        ],
    },
    "html": {
        "format": "html",
        "support_status": "supported_via_adapter",
        "supported": True,
        "canonical_extension": ".html",
        "pdf_export_filter": "pdf:writer_web_pdf_Export",
        "adapter_id": "html-offline-sanitized-v1",
        "fidelity_tier": 2,
        "fidelity_label": "Tier 2 — Sanitized Offline Print Adapter (LibreOffice Writer/Web)",
        "honest_explanation": (
            "Rendered through a controlled offline HTML print-layout adapter (`html-offline-sanitized-v1`). "
            "Scripts, iframes, forms, event handlers, external stylesheets, external images/fonts, and CSS "
            "`@import`/`url(...)` fetches are stripped prior to conversion. Output reflects static print "
            "flow rather than an interactive web browser viewport."
        ),
        "security_notes": [
            "All `<script>`, `<iframe>`, `<object>`, `<embed>`, `<base>`, `<link>`, `<meta http-equiv>`, and `on*` handlers are removed.",
            "All external `http://`, `https://`, `file://`, and protocol-relative URLs and CSS `url(...)` references are stripped.",
        ],
    },
    "xml": {
        "format": "xml",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".xml",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "Arbitrary XML files represent structured data trees without an intrinsic visual page stylesheet "
            "(XSL-FO/CSS). Rendering raw XML as paginated prose would misrepresent document layout; use the "
            "verified Tier-1 Structural & Side-by-Side Preview instead."
        ),
        "security_notes": [
            "Rejected before sidecar invocation to prevent misleading layout representation or XSLT/entity processing.",
        ],
    },
    "yaml": {
        "format": "yaml",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".yaml",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "YAML localization dictionaries (Vue i18n / Rails locale files) are "
            "key-value resource trees without page geometry, typography or pagination. "
            "LibreOffice cannot render meaningful pages from them, so no page preview "
            "is fabricated; use Tier-1 Structural Preview to inspect key paths, "
            "pluralization leaves and protected placeholders."
        ),
        "security_notes": [
            "YAML imports use safe round-trip parsing with duplicate-key, alias, depth, node and custom-tag rejection.",
        ],
    },
    "xliff": {
        "format": "xliff",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".xlf",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "XLIFF 1.2 is a bilingual interchange container (trans-units with source/"
            "target text), not a paginated page-layout document. LibreOffice cannot "
            "render meaningful pages from it, so no page preview is fabricated; use "
            "Tier-1 Structural Preview to inspect sources, targets, states and inline codes."
        ),
        "security_notes": [
            "XLIFF imports are hardened XML (XXE/DTD/entity/depth/size guards) before parsing.",
        ],
    },
    "sdlxliff": {
        "format": "sdlxliff",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".sdlxliff",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "SDLXLIFF is SDL Trados Studio's bilingual working container (Studio segments "
            'inside <mrk mtype="seg" mid="N">, per-segment confirmation state and Studio '
            "metadata). It has no page geometry, so LibreOffice cannot render meaningful "
            "pages from it and no page preview is fabricated; use Tier-1 Structural Preview "
            "to inspect segments, Studio state and preserved inline codes."
        ),
        "security_notes": [
            "SDLXLIFF imports use the hardened XML boundary (XXE/DTD/entity/depth/size guards) plus duplicate segment-id and unsupported-vendor-structure rejection.",
        ],
    },
    "mqxliff": {
        "format": "mqxliff",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".mqxliff",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "memoQ MQXLIFF is a bilingual working container (one trans-unit per memoQ "
            "segment, memoQ state and heavy vendor metadata), not a paginated page-layout "
            "document. LibreOffice cannot render meaningful pages from it, so no page "
            "preview is fabricated; use Tier-1 Structural Preview to inspect segments, memoQ "
            "status/lock state and preserved inline codes."
        ),
        "security_notes": [
            "MQXLIFF imports use the hardened XML boundary (XXE/DTD/entity/depth/size guards) plus memoQ-namespace evidence, duplicate-id and inline-structure rejection.",
        ],
    },
    "mxliff": {
        "format": "mxliff",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".mxliff",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "Phrase/Memsource MXLIFF is a bilingual working container (Phrase trans-units, "
            "confirmation/lock state, TM/MT matches and text-token inline marks), not a "
            "paginated page-layout document. Its embedded in-context preview skeleton is CDATA "
            "XHTML authored by Phrase, not renderable page geometry, so LibreOffice cannot render "
            "meaningful pages and no page preview is fabricated; use Tier-1 Structural Preview "
            "to inspect segments, Phrase confirmation state and preserved inline marks."
        ),
        "security_notes": [
            "MXLIFF imports use the hardened XML boundary (XXE/DTD/entity/depth/size guards) plus Phrase-namespace evidence, duplicate-id and inline-mark-structure rejection.",
        ],
    },
    "txlf": {
        "format": "txlf",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".txlf",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "Wordfast TXLF is a bilingual working container (Wordfast trans-units, XLIFF state, "
            "gs4tr lock/match metadata and inline codes), not a paginated page-layout document. "
            "Its <skl><internal-file> skeleton is escaped original-document markup rather than "
            "renderable page geometry, so LibreOffice cannot render meaningful pages and no page "
            "preview is fabricated; use Tier-1 Structural Preview to inspect segments, Wordfast "
            "state/lock and preserved inline codes."
        ),
        "security_notes": [
            "TXLF imports use the hardened XML boundary (XXE/DTD/entity/depth/size guards) plus gs4tr-usage evidence, duplicate-id and inline-structure rejection.",
        ],
    },
    "xliff2": {
        "format": "xliff2",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".xlf",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "XLIFF 2.0 is a bilingual interchange container (units, segments, ignorables and "
            "inline codes), not a paginated page-layout document. LibreOffice cannot render "
            "meaningful pages from it, so no page preview is fabricated; use Tier-1 Structural "
            "Preview to inspect units, segments, state/subState and preserved inline codes."
        ),
        "security_notes": [
            "XLIFF 2.0 imports use the hardened XML boundary (XXE/DTD/entity/depth/size guards) plus duplicate-id, invalid-reference and inline-structure rejection.",
        ],
    },
    "xliff22": {
        "format": "xliff22",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".xlf",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "XLIFF 2.2 is a bilingual interchange container (units, segments, ignorables, "
            "inline codes, Plural/Gender/Select variants, optional ITS structures), not a "
            "paginated page-layout document. LibreOffice cannot render meaningful pages from "
            "it, so no page preview is fabricated; use Tier-1 Structural Preview to inspect "
            "units, segments, state/subState, pgs variants and preserved inline codes."
        ),
        "security_notes": [
            "XLIFF 2.2 imports use the hardened XML boundary (XXE/DTD/entity/depth/size guards) plus exact raw-version dispatch on its own core namespace, core-namespace-uniformity enforcement, Plural/Gender/Select arity and selector-typing validation, note/@ref unit scoping, ITS structure validation, duplicate-id, invalid-reference and inline-structure rejection.",
        ],
    },
    "xliff21": {
        "format": "xliff21",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".xlf",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "XLIFF 2.1 is a bilingual interchange container (units, segments, ignorables, "
            "inline codes, optional ITS/Change Tracking structures), not a paginated "
            "page-layout document. LibreOffice cannot render meaningful pages from it, so no "
            "page preview is fabricated; use Tier-1 Structural Preview to inspect units, "
            "segments, state/subState and preserved inline codes."
        ),
        "security_notes": [
            "XLIFF 2.1 imports use the hardened XML boundary (XXE/DTD/entity/depth/size guards) plus exact-version dispatch, ITS/Change Tracking structure validation, duplicate-id, invalid-reference and inline-structure rejection.",
        ],
    },
    "po": {
        "format": "po",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".po",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "Gettext PO catalogs are keyed message resources (msgid/msgstr pairs with "
            "comments and plural slots), not paginated documents; LibreOffice cannot "
            "render meaningful pages from them, so no page preview is fabricated. "
            "Tier-1 Structural Preview shows catalog entries, contexts, plural slots and "
            "protected placeholders."
        ),
        "security_notes": [
            "PO imports use a hardened catalog reader (escape validation, duplicate-identity rejection, entry limits).",
        ],
    },
    "pot": {
        "format": "pot",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".pot",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "Gettext POT templates are untranslated source catalogs (empty msgstr slots) "
            "without page layout; no page preview is fabricated. Tier-1 Structural "
            "Preview shows template entries and their extracted metadata."
        ),
        "security_notes": [
            "POT templates are validated exactly like PO catalogs; template semantics are enforced at export.",
        ],
    },
    "resx": {
        "format": "resx",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".resx",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            ".NET RESX files are XML resource key/value containers (plus typed and binary "
            "payloads) with no page geometry; LibreOffice cannot render them. Tier-1 "
            "Structural Preview shows resource keys, values, comments and protected "
            "composite-format placeholders."
        ),
        "security_notes": [
            "RESX is parsed with the hardened XML boundary (DTD/XXE/entity/depth/size guards); typed payloads are never deserialized.",
        ],
    },
    "android_resources": {
        "format": "android_resources",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".xml",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "Android resource values files (res/values/*.xml) are typed key/value resource "
            "tables — strings, string arrays and plural quantity variants — with no page "
            "geometry; neither LibreOffice nor the render sidecar can draw them, and no page "
            "preview is fabricated. Tier-1 Structural Preview shows resource identity, plural "
            "variants, protected String.format placeholders and <xliff:g> payloads."
        ),
        "security_notes": [
            "Android values files are parsed with the hardened XML boundary (DTD/XXE/entity/depth/size guards).",
            "Only values with Android resource evidence are classified as Android; other .xml files keep the generic XML workflow.",
        ],
    },
    "apple_strings": {
        "format": "apple_strings",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".strings",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": (
            "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Apple .strings Preview Active)"
        ),
        "honest_explanation": (
            "Apple .strings files are ordered key/value tables with no page geometry; "
            "neither LibreOffice nor the render sidecar can draw them, and no page preview is "
            "fabricated. Tier-1 Structural Preview shows keys, developer comments and "
            "protected Foundation format placeholders."
        ),
        "security_notes": [
            "Apple .strings files are read as OpenStep text with strict escape validation; unsupported or ambiguous encodings are refused instead of guessed.",
        ],
    },
    "apple_stringsdict": {
        "format": "apple_stringsdict",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".stringsdict",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": (
            "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural .stringsdict Preview Active)"
        ),
        "honest_explanation": (
            "Apple .stringsdict files are XML property lists of plural-rule dictionaries "
            "with no page geometry; no page preview is fabricated. Tier-1 Structural Preview "
            "shows NSStringLocalizedFormatKey, every declared plural category and protected "
            "%#@variable@ references."
        ),
        "security_notes": [
            "Stringsdict files are parsed with the hardened XML boundary (no DTD loading, no entities, depth/size guards); non-plural variable dictionaries are preserved, never interpreted.",
        ],
    },
    "xcstrings": {
        "format": "xcstrings",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".xcstrings",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": (
            "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural String Catalog Preview Active)"
        ),
        "honest_explanation": (
            "Xcode String Catalogs are JSON localization catalogs with no page geometry; "
            "no page preview is fabricated. Tier-1 Structural Preview shows keys, "
            "plural/device variations, localization states and comments exactly as declared."
        ),
        "security_notes": [
            "String catalogs are parsed by a dedicated bounded JSON reader (duplicate-key detection, depth/node ceilings, strict escapes); unknown fields are preserved verbatim.",
        ],
    },
    "idml": {
        "format": "idml",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".idml",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "InDesign IDML is a desktop-publishing package whose authoritative layout "
            "exists only inside Adobe InDesign (frame geometry, linked assets, fonts, "
            "and composer settings). Tier-2 LibreOffice rendering cannot open IDML, so "
            "no page preview is fabricated; use Tier-1 Structural Preview and validate "
            "final layout with InDesign-side preflight after translation."
        ),
        "security_notes": [
            "IDML packages are validated as hardened ZIP archives (traversal/symlink/zip-bomb limits) before parsing.",
        ],
    },
    "md": {
        "format": "md",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".md",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "Plain-text CommonMark/Markdown files have no authoritative page geometry, typography, or stylesheet "
            "until published into a downstream target site or theme. Tier-2 paginated rendering is disabled to "
            "avoid fabricating non-authoritative page layout; use Tier-1 Structural Preview instead."
        ),
        "security_notes": [
            "Rejected cleanly; Tier-1 structural preview safely renders headings, lists, blockquotes, and tables.",
        ],
    },
    "json": {
        "format": "json",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": ".json",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": None,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            "JSON localization bundles store key/value string resources without visual page layout. Tier-2 "
            "LibreOffice rendering does not apply to structured data resources; use Tier-1 Structural Preview "
            "to inspect keys, source strings, and target translations."
        ),
        "security_notes": [
            "Rejected cleanly; Tier-1 structural preview preserves JSON pointer paths and value inspection.",
        ],
    },
}

_PDF_DIRECT_SOURCE_CAPABILITY: dict[str, Any] = {
    "format": "pdf",
    "support_status": "unsupported",
    "supported": False,
    "canonical_extension": ".docx",
    "pdf_export_filter": None,
    "adapter_id": None,
    "fidelity_tier": None,
    "fidelity_label": "Direct PDF Source Page Context Active (Deliverable: Reflowed Translated-DOCX)",
    "honest_explanation": (
        "PDF source pages are rendered directly in the PDF Source Page Context viewer via bounded PDFium "
        "rasterization with bounding-box overlays — no LibreOffice sidecar is required. Translated output "
        "is delivered as an editable reflowed Translated-DOCX (.docx), not a pixel-identical PDF replica."
    ),
    "security_notes": [
        "Immutable source PDF is verified via SHA-256 and never overwritten; active scripts/actions are ignored.",
    ],
}


def get_backend_visual_format_capability(fmt: str) -> dict[str, Any]:
    norm = (fmt or "").strip().lower().lstrip(".")
    if norm == "markdown":
        norm = "md"
    elif norm == "htm":
        norm = "html"
    if norm == "pdf":
        return dict(_PDF_DIRECT_SOURCE_CAPABILITY)
    cap = VISUAL_FORMAT_CAPABILITY_MATRIX.get(norm)
    if cap is not None:
        return dict(cap)
    return {
        "format": norm or "unknown",
        "support_status": "unsupported",
        "supported": False,
        "canonical_extension": f".{norm}" if norm else "",
        "pdf_export_filter": None,
        "adapter_id": None,
        "fidelity_tier": 1,
        "fidelity_label": "Unsupported for Tier-2 Visual Rendering (Tier-1 Structural Preview Active)",
        "honest_explanation": (
            f"Format '{norm or 'unknown'}' is not supported for Tier-2 LibreOffice visual layout rendering. "
            "Use Tier-1 Structural Preview."
        ),
        "security_notes": ["Unknown formats are rejected before sidecar dispatch."],
    }


def _sanitize_error_message(raw: str, *, fallback: str = "Visual preview rendering failed.") -> str:
    if not raw:
        return fallback
    cleaned = _ABS_PATH_REDACT_RE.sub("[redacted-path]", str(raw))
    collapsed = " ".join(cleaned.split())
    return collapsed[:280] if collapsed else fallback


@dataclass(frozen=True)
class SidecarClientPageOutput:
    page_number: int
    png_bytes: bytes
    sha256: str
    size_bytes: int
    width_px: int
    height_px: int
    pdf_width_pt: float
    pdf_height_pt: float


@dataclass(frozen=True)
class SidecarClientRenderOutput:
    format: str
    support_status: str
    adapter_id: str | None
    fidelity_label: str
    duration_ms: int
    dpi: int
    page_count: int
    pdf_bytes: bytes
    pdf_sha256: str
    pdf_size_bytes: int
    pages: list[SidecarClientPageOutput]
    font_telemetry: dict[str, Any]
    environment: dict[str, Any]
    warnings: list[str]


class SidecarClientError(Exception):
    """Structured error raised when the sidecar worker rejects a job or is unreachable."""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        retryable: bool = False,
        http_status: int = 502,
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = _sanitize_error_message(message)
        self.retryable = retryable
        self.http_status = http_status
        self.diagnostics = diagnostics or {}


class RenderSidecarClient(Protocol):
    def is_configured(self) -> bool: ...

    def render_candidate(
        self,
        *,
        candidate_bytes: bytes,
        filename: str,
        declared_format: str,
        target_rtl: bool,
        dpi: int,
        expected_sha256: str,
    ) -> SidecarClientRenderOutput: ...


def _parse_and_verify_sidecar_payload(payload: dict[str, Any]) -> SidecarClientRenderOutput:
    """Decode Base64 PDF + PNG pages from sidecar JSON and verify SHA-256 integrity of every blob."""
    pdf_meta = payload.get("pdf") or {}
    pdf_b64 = pdf_meta.get("content_b64") or ""
    if not pdf_b64:
        raise SidecarClientError(
            "RENDER_INVALID_SIDECAR_RESPONSE",
            "Rendering worker returned an empty PDF payload.",
            retryable=False,
        )
    pdf_bytes = base64.b64decode(pdf_b64)
    actual_pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    expected_pdf_sha = str(pdf_meta.get("sha256") or "").lower()
    if not pdf_bytes.startswith(b"%PDF-") or (expected_pdf_sha and actual_pdf_sha != expected_pdf_sha):
        raise SidecarClientError(
            "RENDER_OUTPUT_HASH_MISMATCH",
            "Rendered PDF failed SHA-256 or PDF header integrity verification.",
            retryable=True,
        )

    raw_pages = payload.get("pages") or []
    if not raw_pages:
        raise SidecarClientError(
            "RENDER_EMPTY_PAGES",
            "Rendering worker returned 0 rasterized preview pages.",
            retryable=False,
        )

    verified_pages: list[SidecarClientPageOutput] = []
    for idx, item in enumerate(raw_pages, start=1):
        pg_num = int(item.get("page_number") or idx)
        png_bytes = base64.b64decode(item.get("content_b64") or "")
        actual_png_sha = hashlib.sha256(png_bytes).hexdigest()
        expected_png_sha = str(item.get("sha256") or "").lower()
        if not png_bytes.startswith(b"\x89PNG\r\n\x1a\n") or (
            expected_png_sha and actual_png_sha != expected_png_sha
        ):
            raise SidecarClientError(
                "RENDER_PAGE_HASH_MISMATCH",
                f"Rendered PNG for page {pg_num} failed signature or SHA-256 verification.",
                retryable=True,
            )
        verified_pages.append(
            SidecarClientPageOutput(
                page_number=pg_num,
                png_bytes=png_bytes,
                sha256=actual_png_sha,
                size_bytes=len(png_bytes),
                width_px=max(1, int(item.get("width_px") or 1)),
                height_px=max(1, int(item.get("height_px") or 1)),
                pdf_width_pt=float(item.get("pdf_width_pt") or 0.0),
                pdf_height_pt=float(item.get("pdf_height_pt") or 0.0),
            )
        )

    verified_pages.sort(key=lambda p: p.page_number)
    return SidecarClientRenderOutput(
        format=str(payload.get("format") or ""),
        support_status=str(payload.get("support_status") or "supported_native"),
        adapter_id=payload.get("adapter_id"),
        fidelity_label=str(payload.get("fidelity_label") or "Tier 2 — Visual Layout Preview"),
        duration_ms=max(1, int(payload.get("duration_ms") or 1)),
        dpi=max(72, int(payload.get("dpi") or 144)),
        page_count=len(verified_pages),
        pdf_bytes=pdf_bytes,
        pdf_sha256=actual_pdf_sha,
        pdf_size_bytes=len(pdf_bytes),
        pages=verified_pages,
        font_telemetry=dict(payload.get("font_telemetry") or {}),
        environment=dict(payload.get("environment") or {}),
        warnings=[_sanitize_error_message(str(w), fallback="") for w in (payload.get("warnings") or []) if str(w).strip()],
    )


def _encode_multipart_formdata(
    fields: dict[str, str],
    *,
    file_field: str,
    filename: str,
    file_bytes: bytes,
) -> tuple[bytes, str]:
    boundary = f"----TmuRenderBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, val in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("ascii"))
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        chunks.append(str(val).encode("utf-8"))
        chunks.append(b"\r\n")

    safe_fname = re.sub(r'[^A-Za-z0-9._\-]', "_", filename or "document.bin")
    chunks.append(f"--{boundary}\r\n".encode("ascii"))
    chunks.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_fname}"\r\n'.encode("utf-8")
    )
    chunks.append(b"Content-Type: application/octet-stream\r\n\r\n")
    chunks.append(file_bytes)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class HttpRenderSidecarClient:
    """Zero-dependency HTTP client communicating with the isolated LibreOffice sidecar container."""

    def __init__(
        self,
        *,
        base_url: str,
        shared_token: str,
        timeout_seconds: float = 45.0,
    ) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        self.shared_token = (shared_token or "").strip()
        self.timeout_seconds = max(2.0, float(timeout_seconds))

    def is_configured(self) -> bool:
        return bool(self.base_url)

    def render_candidate(
        self,
        *,
        candidate_bytes: bytes,
        filename: str,
        declared_format: str,
        target_rtl: bool,
        dpi: int,
        expected_sha256: str,
    ) -> SidecarClientRenderOutput:
        if not self.base_url:
            raise SidecarClientError(
                "VISUAL_PREVIEW_SIDECAR_UNAVAILABLE",
                "Tier-2 LibreOffice rendering sidecar URL is not configured in this deployment.",
                retryable=True,
                http_status=503,
            )

        body, content_type = _encode_multipart_formdata(
            {
                "declared_format": declared_format,
                "target_rtl": "true" if target_rtl else "false",
                "dpi": str(dpi),
                "expected_sha256": expected_sha256,
            },
            file_field="file",
            filename=filename,
            file_bytes=candidate_bytes,
        )
        headers = {
            "Content-Type": content_type,
            "Accept": "application/json",
        }
        if self.shared_token:
            headers["X-TMU-Render-Token"] = self.shared_token

        req = urllib.request.Request(
            url=f"{self.base_url}/v1/render",
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                raw_json = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            err_raw = ""
            try:
                err_raw = exc.read().decode("utf-8", errors="ignore")
            except Exception:
                err_raw = ""
            parsed_err: dict[str, Any] = {}
            if err_raw:
                try:
                    parsed_err = json.loads(err_raw)
                except Exception:
                    parsed_err = {}
            code = str(parsed_err.get("error_code") or "VISUAL_PREVIEW_RENDER_FAILED")
            msg = str(
                parsed_err.get("message")
                or f"Rendering sidecar rejected conversion with HTTP {exc.code}."
            )
            retryable = bool(parsed_err.get("retryable", exc.code in {429, 502, 503, 504}))
            diag = parsed_err.get("diagnostics") if isinstance(parsed_err.get("diagnostics"), dict) else {}
            raise SidecarClientError(
                code,
                msg,
                retryable=retryable,
                http_status=int(exc.code),
                diagnostics=diag,
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise SidecarClientError(
                "VISUAL_PREVIEW_SIDECAR_UNAVAILABLE",
                "Tier-2 LibreOffice rendering sidecar is unreachable or timed out.",
                retryable=True,
                http_status=503,
            ) from exc

        try:
            payload = json.loads(raw_json)
        except Exception as exc:
            raise SidecarClientError(
                "RENDER_INVALID_SIDECAR_RESPONSE",
                "Rendering sidecar returned malformed JSON.",
                retryable=True,
            ) from exc

        return _parse_and_verify_sidecar_payload(payload)


def compute_document_visual_watermark(
    session: Session,
    *,
    doc: DocumentModel,
    sfv: SourceFileVersion,
    source_artifact: Artifact,
    mode: str,
) -> str:
    """Compute a deterministic SHA-256 watermark over source artifact + segment revision state."""
    hasher = hashlib.sha256()
    hasher.update(f"v1|{mode}|{doc.id}|{sfv.id}|{source_artifact.sha256}|{sfv.target_locale}|".encode("utf-8"))
    if mode == "target":
        rows = session.execute(
            select(
                Segment.id,
                Segment.current_revision_no,
                Segment.status,
                Segment.current_target_text,
            )
            .where(Segment.document_id == doc.id)
            .order_by(Segment.ordinal.asc())
        ).all()
        for seg_id, rev_no, status, target_text in rows:
            t_sha = hashlib.sha256((target_text or "").encode("utf-8")).hexdigest()[:16]
            hasher.update(f"{seg_id}:{rev_no}:{status}:{t_sha};".encode("utf-8"))
    return hasher.hexdigest()


def _build_safe_candidate_bytes(
    session: Session,
    *,
    doc: DocumentModel,
    sfv: SourceFileVersion,
    source_artifact: Artifact,
    mode: str,
    store: ArtifactStore,
    settings: Settings,
) -> tuple[bytes, list[str]]:
    """Assemble candidate input bytes without mutating `SourceFileVersion` or `ExportDelivery`."""
    detected_fmt = (doc.format or sfv.detected_format or "docx").lower()
    if mode == "source":
        return store.read_verified_bytes(source_artifact), []

    nodes = session.scalars(
        select(DocumentNode)
        .where(DocumentNode.document_id == doc.id)
        .order_by(DocumentNode.order_index.asc())
    ).all()
    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .options(selectinload(Segment.inline_tags))
        .order_by(Segment.ordinal.asc())
    ).all()

    segs_by_node: dict[str, list[Segment]] = {}
    for s in segments:
        segs_by_node.setdefault(s.node_id, []).append(s)

    preview_warnings: list[str] = []
    export_inputs: list[NodeExportInput] = []

    for nd in nodes:
        seg_tuples: list[tuple[int, int, str, str]] = []
        for s in segs_by_node.get(nd.id, []):
            candidate_target = s.current_target_text or ""
            rev_no = s.current_revision_no
            if rev_no > 0 and candidate_target.strip():
                source_specs = [
                    TagSpec(
                        tag_code=t.tag_code,
                        kind=t.tag_kind,
                        pair_code=t.pair_code,
                        display_label=t.display_label,
                        native_ref=t.native_ref_json or {},
                        protected_text=t.protected_text,
                    )
                    for t in (s.inline_tags or [])
                ]
                ast, syntax_issues = parse_tagged_text_to_ast(candidate_target)
                tag_issues = validate_target_tags(source_specs, candidate_target)
                has_fatal_tag_error = ast is None or bool(syntax_issues) or any(
                    iss.rule_id in {"tag.extra", "tag.malformed_syntax", "tag.nesting"}
                    for iss in tag_issues
                )
                if has_fatal_tag_error:
                    # Preserve the translator's draft wording as plain text without crashing reconstruction
                    plain_draft = render_plain_text(candidate_target).replace("<", "").replace(">", "")
                    candidate_target = plain_draft if plain_draft.strip() else s.source_text
                    if len(preview_warnings) < 8:
                        preview_warnings.append(
                            f"Segment #{s.ordinal} contains incomplete or invalid inline tags in draft target; "
                            "rendered plain candidate text for preview safety."
                        )
            seg_tuples.append((s.ordinal_in_node, rev_no, s.source_text, candidate_target))

        export_inputs.append(
            NodeExportInput(
                node_id=nd.id,
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json or {},
                segments=seg_tuples,
            )
        )

    with store.pinned_verified_path(source_artifact) as verified_src_path:
        summary = reconstruct_document_package(
            verified_src_path,
            export_inputs,
            detected_format=detected_fmt,
            filename=sfv.logical_filename,
            target_locale=sfv.target_locale,
            settings=settings,
        )

    return summary.output_bytes, preview_warnings


def serialize_visual_preview_render(
    session: Session,
    render: VisualPreviewRender,
    *,
    current_watermark_sha256: str,
) -> dict[str, Any]:
    job = session.get(ProcessingJob, render.processing_job_id)
    pages = sorted(render.pages or [], key=lambda p: p.page_number)
    doc_id = render.document_id
    pdf_url = (
        f"/api/v1/documents/{doc_id}/visual-preview/renders/{render.id}/pdf"
        if render.status == "succeeded" and render.pdf_artifact_id
        else None
    )
    return {
        "render_id": render.id,
        "processing_job_id": render.processing_job_id,
        "processing_job_state": job.state if job is not None else render.status,
        "processing_stage": job.current_stage if job is not None else "completed",
        "document_id": doc_id,
        "source_file_version_id": render.source_file_version_id,
        "render_mode": render.render_mode,
        "source_format": render.source_format,
        "support_status": render.support_status,
        "adapter_id": render.adapter_id,
        "status": render.status,
        "is_stale": render.content_watermark_sha256 != current_watermark_sha256,
        "content_watermark_sha256": render.content_watermark_sha256,
        "input_candidate_sha256": render.input_candidate_sha256,
        "dpi": render.dpi,
        "page_count": render.page_count,
        "duration_ms": render.duration_ms,
        "pdf_artifact_id": render.pdf_artifact_id,
        "pdf_download_url": pdf_url,
        "pages": [
            {
                "page_number": pg.page_number,
                "artifact_id": pg.image_artifact_id,
                "width_px": pg.width_px,
                "height_px": pg.height_px,
                "sha256": pg.sha256,
                "size_bytes": pg.size_bytes,
                "pdf_width_pt": (pg.metadata_json or {}).get("pdf_width_pt"),
                "pdf_height_pt": (pg.metadata_json or {}).get("pdf_height_pt"),
                "image_url": f"/api/v1/documents/{doc_id}/visual-preview/renders/{render.id}/pages/{pg.page_number}.png",
            }
            for pg in pages
        ],
        "warnings": list(render.warnings_json or []),
        "font_telemetry": dict(render.font_telemetry_json or {}),
        "environment": dict(render.environment_json or {}),
        "error_code": render.error_code,
        "error_message": render.error_message,
        "retryable": bool(render.retryable),
        "created_at": render.created_at.isoformat() if render.created_at else None,
        "started_at": render.started_at.isoformat() if render.started_at else None,
        "completed_at": render.completed_at.isoformat() if render.completed_at else None,
    }


def _are_render_artifacts_present(
    session: Session,
    render: VisualPreviewRender,
    store: ArtifactStore,
) -> bool:
    if not render.pdf_artifact_id:
        return False
    pdf_art = session.get(Artifact, render.pdf_artifact_id)
    if pdf_art is None or not store.is_artifact_present(pdf_art):
        return False
    for pg in render.pages or []:
        img_art = session.get(Artifact, pg.image_artifact_id)
        if img_art is None or not store.is_artifact_present(img_art):
            return False
    return len(render.pages or []) > 0


def get_visual_preview_state(
    session: Session,
    *,
    document_or_version_id: str,
    actor: ActorContext,
    store: ArtifactStore,
    sidecar_client: RenderSidecarClient,
    mode: str = "target",
) -> dict[str, Any]:
    norm_mode = (mode or "target").strip().lower()
    if norm_mode not in {"target", "source"}:
        raise CatDomainError(
            DiagnosticErrorCode.VISUAL_PREVIEW_RENDER_FAILED,
            f"Unsupported visual preview mode '{mode}'; expected 'target' or 'source'.",
            http_status=400,
        )

    doc, sfv = resolve_document_and_version(session, document_or_version_id, actor)
    detected_fmt = (doc.format or sfv.detected_format or "docx").lower()
    capability = get_backend_visual_format_capability(detected_fmt)

    source_art = session.get(Artifact, sfv.source_artifact_id)
    if source_art is None:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Source artifact for document '{doc.id}' was not found.",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=500,
        )

    watermark = compute_document_visual_watermark(
        session,
        doc=doc,
        sfv=sfv,
        source_artifact=source_art,
        mode=norm_mode,
    )

    latest = session.scalar(
        select(VisualPreviewRender)
        .where(
            VisualPreviewRender.organisation_id == actor.organisation_id,
            VisualPreviewRender.document_id == doc.id,
            VisualPreviewRender.render_mode == norm_mode,
        )
        .options(selectinload(VisualPreviewRender.pages))
        .order_by(VisualPreviewRender.created_at.desc())
        .limit(1)
    )

    return {
        "document_id": doc.id,
        "source_file_version_id": sfv.id,
        "filename": sfv.logical_filename,
        "format": detected_fmt,
        "source_locale": sfv.source_locale,
        "target_locale": sfv.target_locale,
        "source_rtl": is_rtl_locale(sfv.source_locale),
        "target_rtl": is_rtl_locale(sfv.target_locale),
        "mode": norm_mode,
        "tier1_preserved": True,
        "sidecar_configured": sidecar_client.is_configured(),
        "capability": capability,
        "current_content_watermark_sha256": watermark,
        "latest_render": (
            serialize_visual_preview_render(session, latest, current_watermark_sha256=watermark)
            if latest is not None
            else None
        ),
    }


def request_visual_preview_render(
    session: Session,
    *,
    document_or_version_id: str,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
    sidecar_client: RenderSidecarClient,
    mode: str = "target",
    dpi: int | None = None,
    force_refresh: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Enqueue or reuse a Tier-2 visual preview render job (`returns (payload, newly_enqueued)`)."""
    norm_mode = (mode or "target").strip().lower()
    if norm_mode not in {"target", "source"}:
        raise CatDomainError(
            DiagnosticErrorCode.VISUAL_PREVIEW_RENDER_FAILED,
            f"Unsupported visual preview mode '{mode}'; expected 'target' or 'source'.",
            http_status=400,
        )

    effective_dpi = max(72, min(int(dpi or settings.render_sidecar_default_dpi), 200))
    doc, sfv = resolve_document_and_version(session, document_or_version_id, actor)
    detected_fmt = (doc.format or sfv.detected_format or "docx").lower()
    capability = get_backend_visual_format_capability(detected_fmt)

    if not capability["supported"]:
        raise CatDomainError(
            DiagnosticErrorCode.VISUAL_PREVIEW_FORMAT_UNSUPPORTED,
            capability["honest_explanation"],
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=422,
            recovery_hint="Use the verified Tier-1 Structural & Side-by-Side Preview tab for this format.",
            diagnostics={
                "format": detected_fmt,
                "support_status": capability["support_status"],
                "tier1_preserved": True,
            },
        )

    if not sidecar_client.is_configured():
        raise CatDomainError(
            DiagnosticErrorCode.VISUAL_PREVIEW_SIDECAR_UNAVAILABLE,
            "Tier-2 LibreOffice rendering sidecar is not configured in this runtime environment. "
            "Tier-1 Structural Preview remains fully operational.",
            stage=ProcessingStage.VISUAL_RENDER_SIDECAR,
            http_status=503,
            retryable=True,
            recovery_hint=(
                "Start the isolated LibreOffice sidecar (`docker compose -f docker-compose.sidecar.yml up`) "
                "and configure TMU_CAT_RENDER_SIDECAR_URL + TMU_CAT_RENDER_SIDECAR_SHARED_TOKEN."
            ),
            diagnostics={"sidecar_configured": False, "tier1_preserved": True},
        )

    source_art = session.get(Artifact, sfv.source_artifact_id)
    if source_art is None:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Source artifact for document '{doc.id}' was not found.",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=500,
        )

    # Verify source artifact integrity before scheduling any sidecar work
    with store.pinned_verified_path(source_art):
        pass

    watermark = compute_document_visual_watermark(
        session,
        doc=doc,
        sfv=sfv,
        source_artifact=source_art,
        mode=norm_mode,
    )

    if not force_refresh:
        existing_candidates = session.scalars(
            select(VisualPreviewRender)
            .where(
                VisualPreviewRender.organisation_id == actor.organisation_id,
                VisualPreviewRender.document_id == doc.id,
                VisualPreviewRender.render_mode == norm_mode,
                VisualPreviewRender.content_watermark_sha256 == watermark,
                VisualPreviewRender.dpi == effective_dpi,
                VisualPreviewRender.status.in_(("queued", "running", "succeeded")),
            )
            .options(selectinload(VisualPreviewRender.pages))
            .order_by(VisualPreviewRender.created_at.desc())
            .limit(3)
        ).all()
        for existing in existing_candidates:
            if existing.status in {"queued", "running"} or _are_render_artifacts_present(
                session, existing, store
            ):
                return (
                    {
                        "document_id": doc.id,
                        "source_file_version_id": sfv.id,
                        "filename": sfv.logical_filename,
                        "format": detected_fmt,
                        "source_locale": sfv.source_locale,
                        "target_locale": sfv.target_locale,
                        "source_rtl": is_rtl_locale(sfv.source_locale),
                        "target_rtl": is_rtl_locale(sfv.target_locale),
                        "mode": norm_mode,
                        "tier1_preserved": True,
                        "sidecar_configured": True,
                        "capability": capability,
                        "current_content_watermark_sha256": watermark,
                        "latest_render": serialize_visual_preview_render(
                            session, existing, current_watermark_sha256=watermark
                        ),
                    },
                    False,
                )

    now = utcnow()
    idem_key = f"render_preview:{doc.id}:{norm_mode}:{watermark[:16]}:{uuid.uuid4().hex[:12]}"
    job = ProcessingJob(
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        source_file_version_id=sfv.id,
        job_type="render_preview",
        state="queued",
        current_stage=str(ProcessingStage.VISUAL_RENDER_QUEUED),
        attempt_count=1,
        idempotency_key=idem_key,
        input_artifact_id=source_art.id,
        diagnostics_json={
            "render_mode": norm_mode,
            "format": detected_fmt,
            "dpi": effective_dpi,
            "content_watermark_sha256": watermark,
        },
        created_at=now,
    )
    session.add(job)
    session.flush()

    render = VisualPreviewRender(
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        document_id=doc.id,
        source_file_version_id=sfv.id,
        processing_job_id=job.id,
        requested_by_id=actor.user_id,
        render_mode=norm_mode,
        source_format=detected_fmt,
        support_status=capability["support_status"],
        adapter_id=capability["adapter_id"],
        content_watermark_sha256=watermark,
        input_candidate_sha256="",
        status="queued",
        dpi=effective_dpi,
        page_count=0,
        created_at=now,
        updated_at=now,
    )
    session.add(render)
    session.flush()

    session.add(
        AuditEvent(
            organisation_id=actor.organisation_id,
            project_id=sfv.project_id,
            actor_id=actor.user_id,
            action="document.visual_preview_requested",
            entity_type="visual_preview_render",
            entity_id=render.id,
            summary=f"Requested Tier-2 visual preview ({norm_mode}, {detected_fmt.upper()}, {effective_dpi} DPI)",
            metadata_json={
                "document_id": doc.id,
                "processing_job_id": job.id,
                "render_mode": norm_mode,
                "format": detected_fmt,
                "support_status": capability["support_status"],
                "adapter_id": capability["adapter_id"],
            },
        )
    )
    session.commit()
    session.refresh(render)

    payload = {
        "document_id": doc.id,
        "source_file_version_id": sfv.id,
        "filename": sfv.logical_filename,
        "format": detected_fmt,
        "source_locale": sfv.source_locale,
        "target_locale": sfv.target_locale,
        "source_rtl": is_rtl_locale(sfv.source_locale),
        "target_rtl": is_rtl_locale(sfv.target_locale),
        "mode": norm_mode,
        "tier1_preserved": True,
        "sidecar_configured": True,
        "capability": capability,
        "current_content_watermark_sha256": watermark,
        "latest_render": serialize_visual_preview_render(
            session, render, current_watermark_sha256=watermark
        ),
    }
    return payload, True


def resolve_authorized_visual_preview_pdf(
    session: Session,
    *,
    document_or_version_id: str,
    render_id: str,
    actor: ActorContext,
) -> tuple[VisualPreviewRender, Artifact]:
    doc, _sfv = resolve_document_and_version(session, document_or_version_id, actor)
    render = session.scalar(
        select(VisualPreviewRender).where(
            VisualPreviewRender.id == render_id,
            VisualPreviewRender.document_id == doc.id,
            VisualPreviewRender.organisation_id == actor.organisation_id,
        )
    )
    if render is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Visual preview render '{render_id}' not found.",
            http_status=404,
        )
    if render.status != "succeeded" or not render.pdf_artifact_id:
        raise CatDomainError(
            DiagnosticErrorCode.VISUAL_PREVIEW_NOT_READY,
            f"Visual preview render '{render_id}' is currently '{render.status}' and has no completed PDF.",
            http_status=409,
            retryable=render.status in {"queued", "running"},
        )
    pdf_art = session.get(Artifact, render.pdf_artifact_id)
    if pdf_art is None or pdf_art.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            "Rendered preview PDF artifact is missing.",
            http_status=404,
        )
    return render, pdf_art


def resolve_authorized_visual_preview_page(
    session: Session,
    *,
    document_or_version_id: str,
    render_id: str,
    page_number: int,
    actor: ActorContext,
) -> tuple[VisualPreviewRender, VisualPreviewPage, Artifact]:
    doc, _sfv = resolve_document_and_version(session, document_or_version_id, actor)
    render = session.scalar(
        select(VisualPreviewRender).where(
            VisualPreviewRender.id == render_id,
            VisualPreviewRender.document_id == doc.id,
            VisualPreviewRender.organisation_id == actor.organisation_id,
        )
    )
    if render is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Visual preview render '{render_id}' not found.",
            http_status=404,
        )
    if render.status != "succeeded":
        raise CatDomainError(
            DiagnosticErrorCode.VISUAL_PREVIEW_NOT_READY,
            f"Visual preview render '{render_id}' is '{render.status}'.",
            http_status=409,
            retryable=render.status in {"queued", "running"},
        )
    page = session.scalar(
        select(VisualPreviewPage).where(
            VisualPreviewPage.render_id == render.id,
            VisualPreviewPage.organisation_id == actor.organisation_id,
            VisualPreviewPage.page_number == page_number,
        )
    )
    if page is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Page {page_number} not found in visual preview render '{render_id}'.",
            http_status=404,
        )
    img_art = session.get(Artifact, page.image_artifact_id)
    if img_art is None or img_art.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Preview page {page_number} image artifact is missing.",
            http_status=404,
        )
    return render, page, img_art


def process_single_visual_preview_render(
    session_factory: Callable[[], Session],
    *,
    render_id: str,
    store: ArtifactStore,
    settings: Settings,
    sidecar_client: RenderSidecarClient,
) -> bool:
    """Execute one queued `VisualPreviewRender` end-to-end across short DB transactions."""
    # Phase 1: Claim queued render -> running
    with session_factory() as session:
        render = session.get(VisualPreviewRender, render_id)
        if render is None or render.status != "queued":
            return False
        job = session.get(ProcessingJob, render.processing_job_id)
        doc = session.get(DocumentModel, render.document_id)
        sfv = session.get(SourceFileVersion, render.source_file_version_id)
        if job is None or doc is None or sfv is None:
            render.status = "failed"
            render.error_code = str(DiagnosticErrorCode.RESOURCE_NOT_FOUND)
            render.error_message = "Associated document or processing job no longer exists."
            render.completed_at = utcnow()
            render.updated_at = utcnow()
            session.commit()
            return False

        source_art = session.get(Artifact, sfv.source_artifact_id)
        if source_art is None:
            now = utcnow()
            render.status = "failed"
            render.error_code = str(DiagnosticErrorCode.ARTIFACT_MISSING)
            render.error_message = "Source document artifact is missing."
            render.completed_at = now
            render.updated_at = now
            job.state = "failed_final"
            job.error_code = str(DiagnosticErrorCode.ARTIFACT_MISSING)
            job.user_message = render.error_message
            job.completed_at = now
            session.commit()
            return False

        now = utcnow()
        render.status = "running"
        render.started_at = now
        render.updated_at = now
        job.state = "running"
        job.current_stage = str(ProcessingStage.VISUAL_RENDER_RECONSTRUCT)
        job.started_at = now
        session.commit()

    # Phase 2: Reconstruct candidate bytes without mutating source artifact
    candidate_bytes: bytes
    candidate_warnings: list[str]
    declared_format: str
    logical_filename: str
    target_rtl: bool
    dpi: int
    org_id: str
    proj_id: str
    mode: str

    try:
        with session_factory() as session:
            render = session.get(VisualPreviewRender, render_id)
            if render is None:
                return False
            doc = session.get(DocumentModel, render.document_id)
            sfv = session.get(SourceFileVersion, render.source_file_version_id)
            if doc is None or sfv is None:
                raise SidecarClientError(
                    str(DiagnosticErrorCode.RESOURCE_NOT_FOUND),
                    "Document was deleted while preview was starting.",
                    retryable=False,
                )
            source_art = session.get(Artifact, sfv.source_artifact_id)
            if source_art is None:
                raise SidecarClientError(
                    str(DiagnosticErrorCode.ARTIFACT_MISSING),
                    "Source artifact missing.",
                    retryable=False,
                )
            candidate_bytes, candidate_warnings = _build_safe_candidate_bytes(
                session,
                doc=doc,
                sfv=sfv,
                source_artifact=source_art,
                mode=render.render_mode,
                store=store,
                settings=settings,
            )
            declared_format = render.source_format
            ext = FORMAT_CANONICAL_EXTENSIONS.get(declared_format, f".{declared_format}")
            logical_filename = f"preview_candidate{ext}"
            target_rtl = is_rtl_locale(sfv.target_locale) if render.render_mode == "target" else is_rtl_locale(sfv.source_locale)
            dpi = render.dpi
            org_id = render.organisation_id
            proj_id = render.project_id
            mode = render.render_mode

            candidate_sha = hashlib.sha256(candidate_bytes).hexdigest()
            render.input_candidate_sha256 = candidate_sha
            job = session.get(ProcessingJob, render.processing_job_id)
            if job is not None:
                job.current_stage = str(ProcessingStage.VISUAL_RENDER_SIDECAR)
            session.commit()

        # Phase 3: Dispatch over network/HTTP to isolated headless LibreOffice sidecar (no DB lock held!)
        sidecar_out = sidecar_client.render_candidate(
            candidate_bytes=candidate_bytes,
            filename=logical_filename,
            declared_format=declared_format,
            target_rtl=target_rtl,
            dpi=dpi,
            expected_sha256=candidate_sha,
        )

        # Phase 4: Persist verified PDF + page PNGs via ArtifactStore (`kind='preview'`)
        staged_blobs = []
        try:
            stem = f"visual_preview_{render_id[:8]}_{mode}"
            pdf_staged = store.stage_bytes(sidecar_out.pdf_bytes, f"{stem}.pdf")
            staged_blobs.append(pdf_staged)

            page_staged_list = []
            for pg in sidecar_out.pages:
                pg_staged = store.stage_bytes(pg.png_bytes, f"{stem}_page_{pg.page_number:03d}.png")
                staged_blobs.append(pg_staged)
                page_staged_list.append((pg, pg_staged))

            with session_factory() as session:
                render = session.get(VisualPreviewRender, render_id)
                if render is None:
                    return False
                job = session.get(ProcessingJob, render.processing_job_id)
                if job is not None:
                    job.current_stage = str(ProcessingStage.VISUAL_RENDER_PERSIST)

                pdf_art = store.promote_staged_blob(
                    session,
                    pdf_staged,
                    organisation_id=org_id,
                    project_id=proj_id,
                    kind="preview",
                    media_type="application/pdf",
                    lifecycle_state="stored",
                )
                for pg, pg_staged in page_staged_list:
                    img_art = store.promote_staged_blob(
                        session,
                        pg_staged,
                        organisation_id=org_id,
                        project_id=proj_id,
                        kind="preview",
                        media_type="image/png",
                        lifecycle_state="stored",
                    )
                    session.add(
                        VisualPreviewPage(
                            render_id=render.id,
                            organisation_id=org_id,
                            page_number=pg.page_number,
                            image_artifact_id=img_art.id,
                            width_px=pg.width_px,
                            height_px=pg.height_px,
                            sha256=img_art.sha256,
                            size_bytes=pg.size_bytes,
                            metadata_json={
                                "pdf_width_pt": pg.pdf_width_pt,
                                "pdf_height_pt": pg.pdf_height_pt,
                            },
                        )
                    )

                now = utcnow()
                merged_warnings = list(candidate_warnings) + list(sidecar_out.warnings)
                render.status = "succeeded"
                render.page_count = sidecar_out.page_count
                render.pdf_artifact_id = pdf_art.id
                render.duration_ms = sidecar_out.duration_ms
                render.warnings_json = merged_warnings
                render.font_telemetry_json = sidecar_out.font_telemetry
                render.environment_json = sidecar_out.environment
                render.error_code = None
                render.error_message = ""
                render.retryable = False
                render.completed_at = now
                render.updated_at = now

                if job is not None:
                    job.state = "succeeded"
                    job.current_stage = str(ProcessingStage.COMPLETED)
                    job.output_artifact_id = pdf_art.id
                    job.completed_at = now
                    job.diagnostics_json = {
                        **(job.diagnostics_json or {}),
                        "page_count": sidecar_out.page_count,
                        "duration_ms": sidecar_out.duration_ms,
                        "pdf_sha256": pdf_art.sha256,
                        "warnings_count": len(merged_warnings),
                    }

                session.add(
                    AuditEvent(
                        organisation_id=org_id,
                        project_id=proj_id,
                        actor_id=render.requested_by_id,
                        action="document.visual_preview_completed",
                        entity_type="visual_preview_render",
                        entity_id=render.id,
                        summary=(
                            f"Completed Tier-2 visual preview ({mode}, {sidecar_out.page_count} page(s), "
                            f"{sidecar_out.duration_ms} ms)"
                        ),
                        metadata_json={
                            "document_id": render.document_id,
                            "processing_job_id": render.processing_job_id,
                            "pdf_artifact_id": pdf_art.id,
                            "pdf_sha256": pdf_art.sha256,
                            "page_count": sidecar_out.page_count,
                        },
                    )
                )
                session.commit()
                return True
        finally:
            for st in staged_blobs:
                store.cleanup_staged(st)

    except (SidecarClientError, CatDomainError) as exc:
        err_code = exc.error_code if isinstance(exc, SidecarClientError) else str(exc.code)
        err_msg = _sanitize_error_message(exc.message)
        is_retryable = bool(exc.retryable)
        diag = exc.diagnostics if isinstance(exc.diagnostics, dict) else {}
        _mark_render_failed(
            session_factory,
            render_id=render_id,
            error_code=err_code,
            error_message=err_msg,
            retryable=is_retryable,
            diagnostics=diag,
        )
        return False
    except Exception:
        logger.warning("Unexpected failure while processing visual preview render %s", render_id)
        _mark_render_failed(
            session_factory,
            render_id=render_id,
            error_code=str(DiagnosticErrorCode.VISUAL_PREVIEW_RENDER_FAILED),
            error_message="Unexpected internal error while generating Tier-2 visual preview.",
            retryable=True,
            diagnostics={},
        )
        return False


def _mark_render_failed(
    session_factory: Callable[[], Session],
    *,
    render_id: str,
    error_code: str,
    error_message: str,
    retryable: bool,
    diagnostics: dict[str, Any],
) -> None:
    now = utcnow()
    safe_msg = _sanitize_error_message(error_message)
    with session_factory() as session:
        render = session.get(VisualPreviewRender, render_id)
        if render is None:
            return
        render.status = "failed"
        render.error_code = error_code[:64]
        render.error_message = safe_msg
        render.retryable = bool(retryable)
        render.diagnostics_json = diagnostics
        render.completed_at = now
        render.updated_at = now

        job = session.get(ProcessingJob, render.processing_job_id)
        if job is not None:
            job.state = "failed_retryable" if retryable else "failed_final"
            job.error_code = error_code[:64]
            job.user_message = safe_msg
            job.diagnostics_json = {**(job.diagnostics_json or {}), "failure": diagnostics}
            job.completed_at = now

        session.add(
            AuditEvent(
                organisation_id=render.organisation_id,
                project_id=render.project_id,
                actor_id=render.requested_by_id,
                action="document.visual_preview_failed",
                entity_type="visual_preview_render",
                entity_id=render.id,
                summary=f"Tier-2 visual preview failed ({error_code})",
                metadata_json={
                    "document_id": render.document_id,
                    "error_code": error_code,
                    "retryable": bool(retryable),
                },
            )
        )
        session.commit()


class VisualPreviewRenderWorker:
    """Managed daemon worker draining queued `VisualPreviewRender` jobs."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        store: ArtifactStore,
        settings: Settings,
        sidecar_client_getter: Callable[[], RenderSidecarClient],
        poll_seconds: float = 0.75,
    ) -> None:
        self._session_factory = session_factory
        self._store = store
        self._settings = settings
        self._sidecar_client_getter = sidecar_client_getter
        self._poll_seconds = max(0.1, float(poll_seconds))
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._poll_count: int = 0

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def poll_count(self) -> int:
        return self._poll_count

    def notify(self) -> None:
        """Wake the worker immediately after a render job is queued."""
        self._wake_event.set()

    def start(self) -> bool:
        if not self._settings.render_worker_enabled:
            return False
        sidecar_client = self._sidecar_client_getter()
        if sidecar_client is None or not sidecar_client.is_configured():
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="tmu-visual-preview-worker",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self, *, timeout: float = 5.0) -> None:
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None

    def _recover_stale_running_renders(self) -> None:
        cutoff = utcnow() - timedelta(seconds=max(30, int(self._settings.render_worker_stale_running_seconds)))
        with self._session_factory() as session:
            stale_ids = list(
                session.scalars(
                    select(VisualPreviewRender.id).where(
                        VisualPreviewRender.status == "running",
                        VisualPreviewRender.started_at.is_not(None),
                        VisualPreviewRender.started_at < cutoff,
                    )
                ).all()
            )
        for rid in stale_ids:
            _mark_render_failed(
                self._session_factory,
                render_id=rid,
                error_code="VISUAL_PREVIEW_WORKER_INTERRUPTED",
                error_message="Previous visual preview worker run timed out or restarted; click Retry to render again.",
                retryable=True,
                diagnostics={},
            )

    def run_once(self, *, max_jobs: int = 5) -> int:
        self._poll_count += 1
        self._recover_stale_running_renders()
        processed = 0
        for _ in range(max_jobs):
            if self._stop_event.is_set():
                break
            with self._session_factory() as session:
                next_id = session.scalar(
                    select(VisualPreviewRender.id)
                    .where(VisualPreviewRender.status == "queued")
                    .order_by(VisualPreviewRender.created_at.asc())
                    .limit(1)
                )
            if not next_id:
                break
            process_single_visual_preview_render(
                self._session_factory,
                render_id=next_id,
                store=self._store,
                settings=self._settings,
                sidecar_client=self._sidecar_client_getter(),
            )
            processed += 1
        return processed

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wake_event.clear()
            try:
                count = self.run_once(max_jobs=4)
                if count > 0:
                    continue
            except Exception:
                logger.warning("Visual preview worker iteration error (sanitized).")
            self._wake_event.wait(timeout=self._poll_seconds)
