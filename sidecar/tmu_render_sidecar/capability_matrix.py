"""Explicit Tier-2 Visual Rendering Format Capability Matrix (`Assignment §3.B`, `Report §18.1–18.2`).

Evaluates every format supported by the Phase 2 CAT pipeline against real headless
LibreOffice capabilities and document-security boundaries:
- `supported_native`: `.docx`, `.xlsx`, `.pptx`
- `supported_via_adapter`: `.html` (strictly offline-sanitized HTML print adapter)
- `unsupported`: `.xml`, `.md`, `.json`, `.idml`, `.xlf`, `.yml`, `.po`, `.pot`, `.resx` (never silently rendered as misleading plain text)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class VisualFormatCapability:
    format: str
    support_status: str  # "supported_native" | "supported_via_adapter" | "unsupported"
    supported: bool
    fidelity_tier: int | None
    libreoffice_component: str | None
    pdf_export_filter: str | None
    adapter_id: str | None
    canonical_extension: str
    fidelity_label: str
    honest_explanation: str
    limitations: tuple[str, ...]
    structural_preview_available: bool = True

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["limitations"] = list(self.limitations)
        return payload


VISUAL_FORMAT_CAPABILITY_MATRIX: dict[str, VisualFormatCapability] = {
    "docx": VisualFormatCapability(
        format="docx",
        support_status="supported_native",
        supported=True,
        fidelity_tier=2,
        libreoffice_component="LibreOffice Writer",
        pdf_export_filter="pdf:writer_pdf_Export",
        adapter_id=None,
        canonical_extension=".docx",
        fidelity_label="Tier 2 — Approximate Rendered Page Preview (LibreOffice Writer)",
        honest_explanation=(
            "Renders WordprocessingML (.docx) pages, tables, headers/footers, footnotes, and RTL paragraph "
            "flow via headless LibreOffice Writer into paginated PDF and page PNGs."
        ),
        limitations=(
            "LibreOffice Writer's line-breaking and pagination engine is not Microsoft Word desktop; page breaks may shift by 1–3 lines.",
            "Missing proprietary Windows/macOS fonts (e.g., Calibri, Cambria, B Nazanin) trigger metric/fallback substitution reported in Font Telemetry.",
            "External linked images, DDE/INCLUDEPICTURE fields, and macros are stripped or blocked for security.",
        ),
    ),
    "xlsx": VisualFormatCapability(
        format="xlsx",
        support_status="supported_native",
        supported=True,
        fidelity_tier=2,
        libreoffice_component="LibreOffice Calc",
        pdf_export_filter="pdf:calc_pdf_Export",
        adapter_id=None,
        canonical_extension=".xlsx",
        fidelity_label="Tier 2 — Approximate Rendered Workbook Preview (LibreOffice Calc)",
        honest_explanation=(
            "Renders SpreadsheetML (.xlsx) visible worksheets, cell borders/styles, merged cells, cached formula values, "
            "and RTL sheet layouts across print page boundaries via headless LibreOffice Calc."
        ),
        limitations=(
            "Wide worksheets split across print pages according to the workbook's OOXML pageSetup / print-area settings.",
            "Hidden worksheets remain hidden in print/PDF output just as in desktop spreadsheet print preview.",
            "External workbook links and macros are blocked in the isolated rendering sandbox.",
        ),
    ),
    "pptx": VisualFormatCapability(
        format="pptx",
        support_status="supported_native",
        supported=True,
        fidelity_tier=2,
        libreoffice_component="LibreOffice Impress",
        pdf_export_filter="pdf:impress_pdf_Export",
        adapter_id=None,
        canonical_extension=".pptx",
        fidelity_label="Tier 2 — Approximate Rendered Slide Preview (LibreOffice Impress)",
        honest_explanation=(
            "Renders PresentationML (.pptx) slides in presentation order, including masters/themes, shapes, "
            "DrawingML tables, grouped shapes, embedded media, and RTL text boxes via headless LibreOffice Impress."
        ),
        limitations=(
            "PowerPoint auto-fit text shrink (`normAutofit`) and SmartArt/3D DrawingML fallbacks can differ from PowerPoint desktop.",
            "Speaker notes are inspected in Tier-1 Structural Preview rather than slide-face PDF export.",
            "Font substitution affects tight slide callouts; inspect Font Telemetry warnings.",
        ),
    ),
    "html": VisualFormatCapability(
        format="html",
        support_status="supported_via_adapter",
        supported=True,
        fidelity_tier=2,
        libreoffice_component="LibreOffice Writer/Web",
        pdf_export_filter="pdf:writer_web_pdf_Export",
        adapter_id="html-offline-sanitized-v1",
        canonical_extension=".html",
        fidelity_label="Tier 2 — Offline-Sanitized HTML Print Adapter Preview (LibreOffice Writer/Web)",
        honest_explanation=(
            "Supported via a safe offline HTML sanitization adapter (`html-offline-sanitized-v1`) that strips scripts, "
            "iframes, event handlers, and external network URLs (`http://`, `https://`, CSS `@import`/`url()`) before "
            "rendering paginated print flow in LibreOffice Writer/Web."
        ),
        limitations=(
            "LibreOffice Writer/Web is a print-oriented HTML renderer, NOT a Chromium/Gecko CSS Grid/Flexbox browser engine.",
            "External stylesheets, web fonts, and remote images are intentionally stripped to enforce zero-egress security.",
            "Use Tier-1 Structural & Attribute Preview alongside target export for interactive web DOM verification.",
        ),
    ),
    "xml": VisualFormatCapability(
        format="xml",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".xml",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural XML Preview)",
        honest_explanation=(
            "Generic and localization XML files (Android resources, W3C ITS catalogs, custom schemas) define "
            "hierarchical data without page geometry or visual presentation rules; rendering raw XML tags in "
            "LibreOffice would produce misleading plain-text dumps rather than an authoritative layout preview."
        ),
        limitations=(
            "Tier-1 Verified Structured XML Preview remains available with full element/attribute hierarchy and inline tag audit.",
        ),
    ),
    "md": VisualFormatCapability(
        format="md",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".md",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural Markdown Preview)",
        honest_explanation=(
            "CommonMark / GFM Markdown files with YAML frontmatter have no intrinsic page dimensions or bound stylesheet, "
            "and LibreOffice opens `.md` as unformatted plain text exposing raw frontmatter and syntax markers. "
            "Rather than fabricating an arbitrary CSS theme, Tier-2 LibreOffice rendering is disabled for Markdown."
        ),
        limitations=(
            "Tier-1 Verified Markdown Preview remains available with rendered headings, lists, blockquotes, and GFM tables.",
        ),
    ),
    "json": VisualFormatCapability(
        format="json",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".json",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural JSON Preview)",
        honest_explanation=(
            "Localization JSON bundles (i18next, Flutter ARB, WebExtension messages) are structured key-value trees "
            "without visual document layout or pagination; LibreOffice cannot meaningfully render JSON."
        ),
        limitations=(
            "Tier-1 Verified JSON Key/Pointer Preview remains available with RFC 6901 pointer paths and developer notes.",
        ),
    ),
    "yaml": VisualFormatCapability(
        format="yaml",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".yaml",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural YAML Preview)",
        honest_explanation=(
            "YAML localization dictionaries are key-value resource trees, not paginated "
            "documents; LibreOffice has no meaningful page layout to render from them."
        ),
        limitations=(
            "Tier-1 Verified YAML Localization Preview remains available for key paths, "
            "pluralization leaves and protected placeholders.",
        ),
    ),
    "xliff": VisualFormatCapability(
        format="xliff",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".xlf",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural XLIFF Preview)",
        honest_explanation=(
            "XLIFF 1.2 is a bilingual interchange container of trans-units, not a "
            "paginated document; LibreOffice has no meaningful page layout to render from it."
        ),
        limitations=(
            "Tier-1 Verified XLIFF Bilingual Preview remains available for sources, "
            "targets, states and inline codes.",
        ),
    ),
    "sdlxliff": VisualFormatCapability(
        format="sdlxliff",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".sdlxliff",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural SDLXLIFF Preview)",
        honest_explanation=(
            "SDLXLIFF is SDL Trados Studio's bilingual working container of Studio segments, confirmation records and vendor metadata, not a paginated document; LibreOffice has no meaningful page layout to render from it."
        ),
        limitations=(
            "Tier-1 Verified SDLXLIFF Bilingual Preview remains available for Studio segments, per-segment state and preserved inline codes.",
        ),
    ),
    "mqxliff": VisualFormatCapability(
        format="mqxliff",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".mqxliff",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural MQXLIFF Preview)",
        honest_explanation=(
            "memoQ MQXLIFF is a bilingual working container of memoQ segments, segment state and vendor metadata, not a paginated document; LibreOffice has no meaningful page layout to render from it."
        ),
        limitations=(
            "Tier-1 Verified MQXLIFF Bilingual Preview remains available for memoQ segments, per-segment status/lock state and preserved inline codes.",
        ),
    ),
    "mxliff": VisualFormatCapability(
        format="mxliff",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".mxliff",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural MXLIFF Preview)",
        honest_explanation=(
            "Phrase/Memsource MXLIFF is a bilingual working container of Phrase segments, "
            "confirmation/lock state and text-token inline marks, not a paginated document; "
            "its embedded in-context preview skeleton is CDATA XHTML authored by Phrase, not "
            "page geometry, so LibreOffice has no meaningful page layout to render from it."
        ),
        limitations=(
            "Tier-1 Verified MXLIFF Bilingual Preview remains available for Phrase segments, "
            "per-segment confirmation/lock state and preserved inline marks.",
        ),
    ),
    "txlf": VisualFormatCapability(
        format="txlf",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".txlf",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural TXLF Preview)",
        honest_explanation=(
            "Wordfast TXLF is a bilingual working container of Wordfast trans-units, XLIFF "
            "state and gs4tr lock/match metadata; its <skl><internal-file> skeleton is escaped "
            "original-document markup, not page geometry, so LibreOffice has no meaningful page "
            "layout to render from it."
        ),
        limitations=(
            "Tier-1 Verified TXLF Bilingual Preview remains available for Wordfast segments, "
            "XLIFF state, gs4tr lock/match state and preserved inline codes.",
        ),
    ),
    "xliff2": VisualFormatCapability(
        format="xliff2",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".xlf",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural XLIFF 2.0 Preview)",
        honest_explanation=(
            "XLIFF 2.0 is a bilingual interchange container of units, segments and "
            "ignorables, not a paginated document; LibreOffice has no meaningful page layout "
            "to render from it."
        ),
        limitations=(
            (
                "Tier-1 Verified XLIFF 2.0 Bilingual Preview remains available for unit/segment "
                "structure, states and inline codes; optional XLIFF 2.0 modules are preserved but "
                "not interpreted."
            ),
        ),
    ),
    "xliff22": VisualFormatCapability(
        format="xliff22",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".xlf",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural XLIFF 2.2 Preview)",
        honest_explanation=(
            "XLIFF 2.2 is a bilingual interchange container of units, segments, ignorables and "
            "inline codes, plus Plural/Gender/Select variant segments and optional ITS "
            "structures; it carries no page geometry, so LibreOffice has no meaningful page "
            "layout to render from it."
        ),
        limitations=(
            "Tier-1 Verified XLIFF 2.2 Bilingual Preview remains available for units, segments, "
            "state/subState, inline codes and Plural/Gender/Select variants; preserved modules "
            "are shown but not interpreted.",
        ),
    ),
    "xliff21": VisualFormatCapability(
        format="xliff21",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".xlf",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural XLIFF 2.1 Preview)",
        honest_explanation=(
            "XLIFF 2.1 is a bilingual interchange container of units, segments, ignorables and "
            "inline codes (plus optional ITS/Change Tracking structures); it carries no page "
            "geometry, so LibreOffice has no meaningful page layout to render from it."
        ),
        limitations=(
            "Tier-1 Verified XLIFF 2.1 Bilingual Preview remains available for units, segments, "
            "state/subState, inline codes and preserved ITS/Change Tracking structures.",
        ),
    ),
    "po": VisualFormatCapability(
        format="po",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".po",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural PO Preview)",
        honest_explanation=(
            "Gettext PO catalogs are keyed message resources without page geometry or "
            "typography; LibreOffice has no meaningful page layout to render from them."
        ),
        limitations=(
            "Tier-1 Verified Gettext Catalog Preview remains available for entries, "
            "contexts, plural slots and protected placeholders.",
        ),
    ),
    "pot": VisualFormatCapability(
        format="pot",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".pot",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural POT Preview)",
        honest_explanation=(
            "Gettext POT templates are untranslated source catalogs without page layout; "
            "no page preview is fabricated."
        ),
        limitations=(
            "Tier-1 Verified Gettext Template Preview remains available for template "
            "entries and extracted metadata.",
        ),
    ),
    "resx": VisualFormatCapability(
        format="resx",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".resx",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural RESX Preview)",
        honest_explanation=(
            ".NET RESX files are XML resource containers (string, typed and binary "
            "payloads) without page geometry; LibreOffice cannot render them."
        ),
        limitations=(
            "Tier-1 Verified RESX Preview remains available for resource keys, values, "
            "comments and protected composite-format placeholders.",
        ),
    ),
    "android_resources": VisualFormatCapability(
        format="android_resources",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".xml",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural Android Resource Preview)",
        honest_explanation=(
            "Android res/values resource tables (strings, string arrays, plural variants) "
            "have no page geometry; LibreOffice cannot render them and no page preview is "
            "fabricated."
        ),
        limitations=(
            "Tier-1 Verified Android Resource Preview remains available for resource "
            "identity, plural quantities, protected format placeholders and <xliff:g> "
            "payloads.",
        ),
    ),
    "apple_strings": VisualFormatCapability(
        format="apple_strings",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".strings",
        fidelity_label=(
            "Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural Apple .strings Preview)"
        ),
        honest_explanation=(
            "Apple .strings files are key/value localization tables without page geometry; "
            "LibreOffice cannot render them and no page preview is fabricated."
        ),
        limitations=(
            "Tier-1 Verified .strings Preview remains available for keys, comments and "
            "protected Foundation format placeholders.",
        ),
    ),
    "apple_stringsdict": VisualFormatCapability(
        format="apple_stringsdict",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".stringsdict",
        fidelity_label=(
            "Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural .stringsdict Preview)"
        ),
        honest_explanation=(
            "Apple .stringsdict plural-rule property lists carry no page geometry; "
            "LibreOffice cannot render them and no page preview is fabricated."
        ),
        limitations=(
            "Tier-1 Verified .stringsdict Preview remains available for format keys, plural "
            "categories and %#@variable@ references.",
        ),
    ),
    "xcstrings": VisualFormatCapability(
        format="xcstrings",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".xcstrings",
        fidelity_label=(
            "Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural String Catalog Preview)"
        ),
        honest_explanation=(
            "Xcode String Catalogs are JSON localization catalogs without page geometry; "
            "LibreOffice cannot render them and no page preview is fabricated."
        ),
        limitations=(
            "Tier-1 Verified String Catalog Preview remains available for keys, plural/device "
            "variations, localization states and comments.",
        ),
    ),
    "idml": VisualFormatCapability(
        format="idml",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=".idml",
        fidelity_label="Unsupported for Tier-2 Visual Rendering (Use Tier-1 Structural IDML Preview)",
        honest_explanation=(
            "InDesign IDML is a desktop-publishing package whose authoritative layout exists only inside "
            "Adobe InDesign; LibreOffice cannot open IDML, so no page preview is fabricated."
        ),
        limitations=(
            "Tier-1 Verified IDML Story Preview remains available; validate final layout with "
            "InDesign-side preflight after translation.",
        ),
    ),
}


def get_visual_format_capability(fmt: str) -> VisualFormatCapability:
    norm = (fmt or "").strip().lower().lstrip(".")
    if norm in {"htm", "xhtml"}:
        norm = "html"
    elif norm == "markdown":
        norm = "md"
    if norm in VISUAL_FORMAT_CAPABILITY_MATRIX:
        return VISUAL_FORMAT_CAPABILITY_MATRIX[norm]
    return VisualFormatCapability(
        format=norm or "unknown",
        support_status="unsupported",
        supported=False,
        fidelity_tier=None,
        libreoffice_component=None,
        pdf_export_filter=None,
        adapter_id=None,
        canonical_extension=f".{norm}" if norm else ".bin",
        fidelity_label="Unsupported Format for Tier-2 Visual Rendering",
        honest_explanation=(
            f"Format '{norm or 'unknown'}' is not supported by the headless LibreOffice visual rendering sidecar. "
            "Use the Tier-1 Verified Structural Preview instead."
        ),
        limitations=("Tier-1 Structural Preview remains available for supported CAT formats.",),
    )


def list_visual_format_capabilities() -> list[dict[str, Any]]:
    return [cap.to_dict() for cap in VISUAL_FORMAT_CAPABILITY_MATRIX.values()]
