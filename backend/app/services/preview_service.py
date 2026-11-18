"""Verified Tier-1 Structural & Side-by-Side Comparison Preview builder (Report §8.3, §18.1, §24.1).

Traces the complete document chain on every preview request:
1. Canonical DocumentModel resolution (accepts DocumentModel.id or SourceFileVersion.id)
2. Tenant & organisation authorization check
3. Backing immutable source/skeleton artifact existence + SHA-256 verification via LocalImmutableArtifactStore
4. XSS-safe structured JSON blocks (headings, paragraphs, list items, table grids, textboxes, headers/footers, footnotes, comments)
   carrying both source and target text, inline tag descriptors, and QA indicators for live side-by-side comparison.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Artifact, DocumentModel, DocumentNode, Segment, SourceFileVersion
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import is_rtl_locale
from app.security.auth import ActorContext
from app.services.document_service import resolve_document_and_version
from app.services.visual_preview_service import get_backend_visual_format_capability
from app.storage.artifacts import ArtifactStore


def build_verified_document_preview(
    session: Session,
    *,
    document_or_version_id: str,
    actor: ActorContext,
    store: ArtifactStore,
) -> dict[str, Any]:
    doc, sfv = resolve_document_and_version(session, document_or_version_id, actor)

    artifact_id = doc.skeleton_artifact_id or sfv.source_artifact_id
    artifact = session.get(Artifact, artifact_id) if artifact_id else None
    if artifact is None:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Registered source/skeleton artifact for document '{doc.id}' was not found in the artifact registry.",
            stage=ProcessingStage.QUARANTINE_HASH,
            http_status=500,
            recovery_hint="Re-upload the original document or restore artifacts from backup.",
            diagnostics={"document_id": doc.id, "source_file_version_id": sfv.id},
        )

    # Verify physical blob existence (rehydrating from inline_blob if serverless cold start) + SHA-256 checksum
    with store.pinned_verified_path(artifact) as verified_path:
        verified_size_bytes = int(verified_path.stat().st_size)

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

    total_segments = len(segments)
    translated_segments = 0

    blocks: list[dict[str, Any]] = []
    for nd in nodes:
        node_segs = segs_by_node.get(nd.id, [])
        loc = nd.locator_json or {}
        p_style = str(loc.get("p_style") or "")
        block_kind = "paragraph"
        heading_level: int | None = None
        if p_style.lower().startswith("heading"):
            digits = "".join(ch for ch in p_style if ch.isdigit())
            heading_level = int(digits) if digits.isdigit() else 1
            block_kind = "heading"
        elif nd.node_type == "heading":
            heading_level = 1
            block_kind = "heading"
        elif loc.get("is_list_item") or nd.node_type == "list_item":
            block_kind = "list_item"
        elif loc.get("in_table") or nd.node_type in {"cell", "table_cell"}:
            block_kind = "table_cell"
        elif loc.get("in_textbox") or nd.node_type == "blockquote":
            block_kind = "textbox"
        elif nd.node_type in {"attribute", "metadata", "json_value"}:
            block_kind = "paragraph"

        seg_items: list[dict[str, Any]] = []
        for s in node_segs:
            is_trans = s.current_revision_no > 0 and bool(s.current_target_plain.strip())
            if is_trans:
                translated_segments += 1
            seg_items.append(
                {
                    "segment_id": s.id,
                    "ordinal": s.ordinal,
                    "status": s.status,
                    "source_text": s.source_text,
                    "target_text": s.current_target_text,
                    "source_plain": s.source_plain,
                    "target_plain": s.current_target_plain,
                    "display_plain": s.current_target_plain if is_trans else s.source_plain,
                    "display_tagged": s.current_target_text if is_trans else s.source_text,
                    "is_translated": is_trans,
                    "has_blocking_qa": s.has_blocking_qa,
                    "qa_warning_count": s.qa_warning_count,
                    "inline_tags": [
                        {
                            "tag_code": t.tag_code,
                            "kind": t.kind,
                            "pair_code": t.pair_code,
                            "display_label": t.display_label,
                            "protected_text": t.protected_text,
                        }
                        for t in sorted(s.inline_tags, key=lambda x: x.sequence_no)
                    ],
                }
            )

        blocks.append(
            {
                "node_id": nd.id,
                "story_kind": nd.story_kind,
                "part_name": nd.part_name,
                "breadcrumb": nd.breadcrumb,
                "style_name": p_style or None,
                "block_kind": block_kind,
                "heading_level": heading_level,
                "page_number": int(loc["page_number"]) if loc.get("page_number") is not None else None,
                "pdf_bbox": (
                    [float(x) for x in loc["bbox"]]
                    if isinstance(loc.get("bbox"), list) and len(loc["bbox"]) == 4
                    else None
                ),
                "extraction_source": str(loc["extraction_source"]) if loc.get("extraction_source") else None,
                "ocr_confidence": (
                    float(loc["ocr_confidence"])
                    if loc.get("ocr_confidence") is not None
                    else None
                ),
                "table_coords": (
                    {
                        "table_index": int(loc.get("table_index", 0)),
                        "row_index": int(loc.get("row_index", 0)),
                        "cell_index": int(loc.get("cell_index", 0)),
                        "grid_span": int(loc.get("grid_span", 1)),
                    }
                    if loc.get("in_table")
                    else None
                ),
                "segments": seg_items,
            }
        )

    detected_fmt = (sfv.detected_format or doc.format or "docx").strip().lower()
    format_labels = {
        "docx": (
            "Tier 1 — Verified Structural & Formatting Preview: Renders exact logical reading order, "
            "headings, tables, lists, headers/footers, footnotes, comments, and inline formatting spans "
            "backed by SHA-256-verified OOXML package metadata. Final pagination is computed by Word/LibreOffice upon opening exported .docx."
        ),
        "xlsx": (
            "Tier 1 — Verified Workbook Grid & Rich-Cell Preview: Renders worksheets in tab order, "
            "cell coordinates, comments, and rich-text runs backed by SHA-256-verified SpreadsheetML (.xlsx) "
            "metadata while preserving formulas and styles untouched."
        ),
        "pptx": (
            "Tier 1 — Verified Slide Deck & Speaker Notes Preview: Renders slides in presentation order, "
            "shapes, DrawingML tables, speaker notes, and inline formatting backed by SHA-256-verified PresentationML (.pptx) metadata."
        ),
        "html": (
            "Tier 1 — Verified HTML5 DOM & Attribute Preview: Renders document metadata, headings, lists, "
            "tables, inline links/tags, and translatable attributes backed by SHA-256-verified UTF-8 HTML source."
        ),
        "xml": (
            "Tier 1 — Verified Structured XML Preview: Renders mixed-content elements, inline XML tags, "
            "placeholders, and translatable attributes backed by SHA-256-verified XML source."
        ),
        "md": (
            "Tier 1 — Verified Markdown & Frontmatter Preview: Renders YAML frontmatter, ATX headings, "
            "lists, blockquotes, GFM tables, and protected code/link spans backed by SHA-256-verified Markdown source."
        ),
        "json": (
            "Tier 1 — Verified Structured JSON Key/Pointer Preview: Renders RFC 6901 JSON Pointer paths, "
            "developer descriptions, and protected placeholders backed by SHA-256-verified JSON source."
        ),
        "yaml": (
            "Tier 1 — Verified YAML Localization Preview: Renders locale key paths, "
            "pluralization leaves and protected placeholders from the SHA-256-verified "
            "YAML source. Localization dictionaries have no page layout; use this "
            "structural view instead of a fabricated page preview."
        ),
        "xliff": (
            "Tier 1 — Verified XLIFF 1.2 Bilingual Preview: Renders trans-unit sources, "
            "targets and inline codes from the SHA-256-verified interchange file. This is "
            "a bilingual working document, not a page-layout document; there is no visual "
            "page geometry to render."
        ),
        "sdlxliff": (
            "Tier 1 — Verified SDLXLIFF (SDL Trados Studio) Bilingual Preview: Renders Studio "
            "trans-units, per-segment source/target text with segment ids (mid), confirmation/"
            "lock state, and preserved inline codes from the SHA-256-verified SDLXLIFF file. "
            "Structure outside the segment marks is shown as preserved-but-not-editable; this is "
            "a bilingual working file, not a page-layout document."
        ),
        "mqxliff": (
            "Tier 1 — Verified memoQ MQXLIFF Bilingual Preview: Renders memoQ "
            "trans-units (one segment per unit), per-segment source/target text, memoQ "
            "status/lock state, structural context and preserved inline codes (bpt/ept, g, "
            "ph, x) from the SHA-256-verified bilingual file. memoQ metadata such as "
            "translation history, inserted matches and warnings is shown as "
            "preserved-but-not-editable; an mqxliff has no page geometry, so no page preview "
            "is fabricated."
        ),
        "mxliff": (
            "Tier 1 — Verified Phrase/Memsource MXLIFF Bilingual Preview: Renders Phrase "
            "trans-units (one segment per unit), per-segment source/target text, confirmation "
            "and lock state (m:confirmed relative to the file's m:level, m:locked), group "
            "context and preserved inline marks ({1}, {2>…<2}) from the SHA-256-verified "
            "bilingual file. Phrase metadata such as TM/MT matches (alt-trans), comments, "
            "annotations and the embedded in-context preview skeleton is shown as "
            "preserved-but-not-editable; an mxliff has no page geometry, so no page preview is "
            "fabricated."
        ),
        "txlf": (
            "Tier 1 — Verified Wordfast TXLF Bilingual Preview: Renders Wordfast "
            "trans-units (one segment per unit, or per segmentation mark), per-segment "
            "source/target text, XLIFF state plus gs4tr lock/match state and preserved inline "
            "codes (g, bpt/ept, bx/ex, ph, x) from the SHA-256-verified bilingual file. "
            "Preserved-but-not-editable: the <skl> original-document skeleton, phase/tool "
            "metadata, notes, alt-trans, context and gs4tr file counters; a txlf has no page "
            "geometry, so no page preview is fabricated."
        ),
        "xliff2": (
            "Tier 1 — Verified XLIFF 2.0 Bilingual Preview: Renders XLIFF 2.0 "
            "<file>/<group>/<unit>/<segment>/<ignorable> structure, per-segment sources, "
            "targets and core inline codes (cp, ph, pc, sc/ec, mrk, sm/em) from the "
            "SHA-256-verified file. XLIFF 2.0 is a bilingual interchange container, not a "
            "page-layout document: there is no visual page geometry to render, and optional "
            "XLIFF 2.0 modules are shown as preserved-but-not-interpreted."
        ),
        "xliff21": (
            "Tier 1 — Verified XLIFF 2.1 Bilingual Preview: Renders XLIFF 2.1 "
            "<file>/<group>/<unit>/<segment>/<ignorable> structure, per-segment sources, "
            "targets and core inline codes (cp, ph, pc, sc/ec, mrk, sm/em) from the "
            "SHA-256-verified file. XLIFF 2.1 is a bilingual interchange container, not a "
            "page-layout document: there is no visual page geometry to render. The ITS "
            "Module and the Change Tracking extension are validated and preserved but shown "
            "as preserved-not-interpreted."
        ),
        "xliff22": (
            "Tier 1 — Verified XLIFF 2.2 Bilingual Preview: Renders XLIFF 2.2 "
            "<file>/<group>/<unit>/<segment>/<ignorable> structure, per-segment sources, "
            "targets and core inline codes (cp, ph, pc, sc/ec, mrk, sm/em) from the "
            "SHA-256-verified file, plus the Plural/Gender/Select variants as independent "
            "segments. XLIFF 2.2 is a bilingual interchange container, not a page-layout "
            "document: there is no visual page geometry to render. The ITS Module is "
            "structurally validated and preserved, the other modules are preserved without "
            "interpretation, and the Change Tracking extension (removed from 2.2) is shown as "
            "preserved extension data."
        ),
        "po": (
            "Tier 1 — Verified Gettext Catalog Preview: Renders msgctxt/msgid identity, "
            "translator and extracted comments, source references, fuzzy/obsolete flags, "
            "plural slots and protected placeholders from the SHA-256-verified PO catalog. "
            "Catalogs have no page layout; use this structural view."
        ),
        "pot": (
            "Tier 1 — Verified Gettext Template Preview: Renders template entries "
            "(empty msgstr slots), extracted comments, references and flags from the "
            "SHA-256-verified POT template. Templates carry no translations."
        ),
        "resx": (
            "Tier 1 — Verified .NET RESX Preview: Renders resource keys, values, developer "
            "comments and protected composite-format placeholders ({0}, {1,-10:N2}, {{, }}) "
            "from the SHA-256-verified RESX file. Typed/serialized resources are listed as "
            "preserved but are never treated as prose."
        ),
        "android_resources": (
            "Tier 1 — Verified Android Resource Preview: Renders Android resource identity "
            "(type + name + product), plural quantity variants (zero/one/two/few/many/other), "
            "string-array item positions, protected String.format placeholders (%1$s, %2$d, "
            "%%), <xliff:g> payloads and inline markup from the SHA-256-verified values file. "
            "translatable=\"false\" values and unsupported resource types are listed as "
            "preserved — there is no page rendering because Android has no page geometry."
        ),
        "apple_strings": (
            "Tier 1 — Verified Apple .strings Preview: Renders the ordered key/value table "
            "with each key's developer comment and protected Foundation format specifiers "
            "(%@, %1$d, %ld, %.2f, %%) from the SHA-256-verified string table. Apple "
            "localization tables have no page layout; this structural view is the honest "
            "preview."
        ),
        "apple_stringsdict": (
            "Tier 1 — Verified Apple .stringsdict Preview: Renders each plural-rule entry as "
            "NSStringLocalizedFormatKey plus its variable dictionaries and every declared "
            "plural category (zero/one/two/few/many/other) as a separate unit, with "
            "%#@variable@ references and Foundation specifiers protected. Non-plural "
            "variable dictionaries are listed as preserved."
        ),
        "xcstrings": (
            "Tier 1 — Verified Xcode String Catalog Preview: Renders every catalog key with "
            "its source-language value, plural and device variations, localization state, "
            "developer comment and extraction state from the SHA-256-verified .xcstrings "
            "file. Variations are never flattened into one string and states are shown "
            "exactly as declared."
        ),
        "idml": (
            "Tier 1 — Verified InDesign IDML Story Preview: Renders story/paragraph/character-style "
            "runs, hyperlink anchors, table cells, and protected fields from the SHA-256-verified "
            "IDML package. Authoritative page layout exists only inside Adobe InDesign — run "
            "InDesign-side preflight on exported packages before release."
        ),
        "pdf": (
            "Tier 1 — Verified PDF Extraction & Provenance Preview: Renders extracted page blocks, headings, "
            "evidenced tables, native/OCR/hybrid provenance, OCR confidence scores, and RTL reading order "
            "backed by the SHA-256-verified immutable source PDF. Switch to 'PDF Source Page Context' to "
            "inspect the exact source PDF page image and bounding boxes."
        ),
    }

    return {
        "document_id": doc.id,
        "source_file_version_id": sfv.id,
        "version_number": sfv.version_number,
        "filename": sfv.logical_filename,
        "format": detected_fmt,
        "workflow_status": sfv.workflow_status,
        "source_locale": sfv.source_locale,
        "target_locale": sfv.target_locale,
        "source_rtl": is_rtl_locale(sfv.source_locale),
        "target_rtl": is_rtl_locale(sfv.target_locale),
        "fidelity_tier": 1,
        "fidelity_label": format_labels.get(detected_fmt, format_labels["docx"]),
        "visual_preview_capability": get_backend_visual_format_capability(detected_fmt),
        "artifact_verification": {
            "verified": True,
            "artifact_id": artifact.id,
            "original_filename": artifact.original_filename,
            "sha256": artifact.sha256,
            "size_bytes": verified_size_bytes,
            "media_type": artifact.media_type,
            "part_inventory": doc.part_inventory_json or [],
        },
        "summary": {
            "total_blocks": len(blocks),
            "total_segments": total_segments,
            "translated_segments": translated_segments,
            "untranslated_segments": max(0, total_segments - translated_segments),
        },
        "warnings": doc.warnings_json or [],
        "blocks": blocks,
    }


def build_tier1_structural_preview(session: Session, document_id: str) -> dict[str, Any]:
    """Legacy internal helper for pure DB block serialization when store verification is already performed."""
    doc = session.get(DocumentModel, document_id)
    if doc is None:
        return {"tier": 1, "blocks": []}
    sfv = session.get(SourceFileVersion, doc.source_file_version_id)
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

    blocks = []
    for nd in nodes:
        loc = nd.locator_json or {}
        p_style = str(loc.get("p_style") or "")
        block_kind = "paragraph"
        heading_level = None
        if p_style.lower().startswith("heading"):
            digits = "".join(ch for ch in p_style if ch.isdigit())
            heading_level = int(digits) if digits.isdigit() else 1
            block_kind = "heading"
        elif loc.get("is_list_item"):
            block_kind = "list_item"
        elif loc.get("in_table"):
            block_kind = "table_cell"
        elif loc.get("in_textbox"):
            block_kind = "textbox"
        blocks.append(
            {
                "node_id": nd.id,
                "story_kind": nd.story_kind,
                "part_name": nd.part_name,
                "breadcrumb": nd.breadcrumb,
                "block_kind": block_kind,
                "heading_level": heading_level,
                "table_coords": (
                    {
                        "table_index": loc.get("table_index", 0),
                        "row_index": loc.get("row_index", 0),
                        "cell_index": loc.get("cell_index", 0),
                        "grid_span": loc.get("grid_span", 1),
                    }
                    if loc.get("in_table")
                    else None
                ),
                "segments": [
                    {
                        "segment_id": s.id,
                        "ordinal": s.ordinal,
                        "status": s.status,
                        "source_plain": s.source_plain,
                        "target_plain": s.current_target_plain,
                        "display_plain": (
                            s.current_target_plain
                            if s.current_revision_no > 0 and s.current_target_plain.strip()
                            else s.source_plain
                        ),
                        "is_translated": s.current_revision_no > 0 and bool(s.current_target_plain.strip()),
                        "has_blocking_qa": s.has_blocking_qa,
                    }
                    for s in segs_by_node.get(nd.id, [])
                ],
            }
        )
    return {
        "document_id": doc.id,
        "source_locale": sfv.source_locale if sfv else "en-US",
        "target_locale": sfv.target_locale if sfv else "fr-FR",
        "fidelity_tier": 1,
        "fidelity_label": "Tier 1 — Structural Preview",
        "warnings": doc.warnings_json or [],
        "blocks": blocks,
    }
