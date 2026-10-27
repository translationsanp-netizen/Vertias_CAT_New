"""Sanitized Tier-1 Structural Preview builder (Report §18.1, §24.1).

Produces structured JSON blocks (never raw unescaped HTML strings from documents)
with explicit fidelity-tier metadata so the frontend renders XSS-safe semantic React
elements synchronized by segment_id without mistaking Tier-1 preview for Word pagination.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import DocumentModel, DocumentNode, Segment


def build_tier1_structural_preview(session: Session, document_id: str) -> dict[str, Any]:
    doc = session.get(DocumentModel, document_id)
    if doc is None:
        return {"tier": 1, "blocks": []}

    nodes = session.scalars(
        select(DocumentNode)
        .where(DocumentNode.document_id == document_id)
        .order_by(DocumentNode.order_index.asc())
    ).all()

    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == document_id)
        .options(selectinload(Segment.inline_tags))
        .order_by(Segment.ordinal.asc())
    ).all()

    segs_by_node: dict[str, list[Segment]] = {}
    for s in segments:
        segs_by_node.setdefault(s.node_id, []).append(s)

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
                    for s in node_segs
                ],
            }
        )

    return {
        "document_id": document_id,
        "fidelity_tier": 1,
        "fidelity_label": (
            "Tier 1 — Structural Preview: Displays exact logical reading order, headings, "
            "tables, lists, footnotes, comments, and live target text. Final pagination and "
            "font line-breaks are computed by Microsoft Word upon opening the exported .docx."
        ),
        "warnings": doc.warnings_json or [],
        "blocks": blocks,
    }
