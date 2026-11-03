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
from app.storage.artifacts import ArtifactStore


def build_verified_document_preview(
    session: Session,
    *,
    document_or_version_id: str,
    actor: ActorContext,
    store: ArtifactStore,
) -> dict[str, Any]:
    doc = session.get(DocumentModel, document_or_version_id)
    if doc is None:
        doc = session.scalar(
            select(DocumentModel).where(DocumentModel.source_file_version_id == document_or_version_id)
        )
    if doc is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Document '{document_or_version_id}' not found.",
            stage=ProcessingStage.QUARANTINE_HASH,
            http_status=404,
            recovery_hint="Verify the document exists in the selected project. On multi-instance serverless deployments, attach PostgreSQL (TMU_CAT_DATABASE_URL) rather than ephemeral /tmp SQLite.",
            diagnostics={"requested_id": document_or_version_id},
        )

    sfv = session.get(SourceFileVersion, doc.source_file_version_id)
    if sfv is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Source file version for document '{doc.id}' is missing.",
            stage=ProcessingStage.QUARANTINE_HASH,
            http_status=404,
        )

    if sfv.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Access denied to document preview.",
            stage=ProcessingStage.QUARANTINE_HASH,
            http_status=403,
        )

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
        elif loc.get("is_list_item"):
            block_kind = "list_item"
        elif loc.get("in_table"):
            block_kind = "table_cell"
        elif loc.get("in_textbox"):
            block_kind = "textbox"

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

    return {
        "document_id": doc.id,
        "source_file_version_id": sfv.id,
        "version_number": sfv.version_number,
        "filename": sfv.logical_filename,
        "workflow_status": sfv.workflow_status,
        "source_locale": sfv.source_locale,
        "target_locale": sfv.target_locale,
        "source_rtl": is_rtl_locale(sfv.source_locale),
        "target_rtl": is_rtl_locale(sfv.target_locale),
        "fidelity_tier": 1,
        "fidelity_label": (
            "Tier 1 — Verified Structural & Formatting Preview: Renders exact logical reading order, "
            "headings, tables, lists, headers/footers, footnotes, comments, and inline formatting spans "
            "backed by SHA-256-verified OOXML package metadata. Final pagination is computed by Word/LibreOffice upon opening exported .docx."
        ),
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
