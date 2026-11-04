"""Deterministic document revision watermarking and lifecycle stage derivation."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Segment, SourceFileVersion


def compute_segments_content_digest(segments: list[Segment]) -> tuple[str, dict[str, Any]]:
    """Compute a deterministic SHA-256 fingerprint over all segment revisions in a document."""
    ordered = sorted(segments, key=lambda s: s.ordinal)
    hasher = hashlib.sha256()
    revisions_by_ordinal: dict[str, int] = {}
    head_revision_sum = 0
    for seg in ordered:
        rev_no = int(seg.current_revision_no or 1)
        head_revision_sum += rev_no
        revisions_by_ordinal[str(seg.ordinal)] = rev_no
        rec = json.dumps(
            [
                seg.id,
                int(seg.ordinal),
                rev_no,
                seg.status,
                seg.current_target_text or "",
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        hasher.update(rec.encode("utf-8"))
        hasher.update(b"\n")
    digest = hasher.hexdigest()
    snapshot = {
        "segment_count": len(ordered),
        "head_revision_sum": head_revision_sum,
        "content_sha256": digest,
        "revisions_by_ordinal": revisions_by_ordinal,
    }
    return digest, snapshot


def compute_document_content_sha256(session: Session, document_id: str) -> tuple[str, dict[str, Any]]:
    """Load ordered segments for `document_id` and return `(content_sha256, snapshot_dict)`."""
    segs = list(
        session.scalars(
            select(Segment)
            .where(Segment.document_id == document_id)
            .order_by(Segment.ordinal.asc())
        ).all()
    )
    return compute_segments_content_digest(segs)


def derive_document_lifecycle_summary(
    sfv: SourceFileVersion,
    *,
    total_segments: int,
    confirmed_segments: int,
    reviewed_segments: int,
    blocking_qa_count: int,
    pending_tracked_changes: int,
) -> dict[str, Any]:
    """Derive auditable document lifecycle flags without issuing extra SQL queries."""
    translation_completed = (
        total_segments > 0
        and confirmed_segments >= total_segments
        and blocking_qa_count == 0
    )
    review_completed = (
        total_segments > 0
        and reviewed_segments >= total_segments
        and blocking_qa_count == 0
        and pending_tracked_changes == 0
    )
    approved_rev = int(sfv.approved_revision_no or 0)
    delivered_rev = int(sfv.delivered_revision_no or 0)
    is_approved = sfv.workflow_status in {"approved", "delivered", "acknowledged"}
    is_delivered = sfv.workflow_status in {"delivered", "acknowledged"} or delivered_rev > 0
    is_acknowledged = sfv.workflow_status == "acknowledged" or sfv.acknowledged_at is not None
    in_revision_cycle = delivered_rev > 0 and sfv.workflow_status in {
        "in_translation",
        "in_review",
        "qa_check",
    }

    if sfv.state == "superseded":
        stage = "superseded"
    elif sfv.state != "ready":
        stage = sfv.state
    elif sfv.workflow_status == "acknowledged":
        stage = "acknowledged"
    elif sfv.workflow_status == "delivered":
        stage = "delivered"
    elif sfv.workflow_status == "approved":
        stage = "approved"
    elif in_revision_cycle:
        stage = "revision"
    elif sfv.workflow_status in {"in_review", "qa_check"}:
        stage = "review_complete" if review_completed else "in_review"
    else:
        stage = "translation_complete" if translation_completed else "in_translation"

    eligible_for_delivery = (
        sfv.state == "ready"
        and sfv.workflow_status in {"approved", "delivered", "acknowledged"}
        and blocking_qa_count == 0
        and pending_tracked_changes == 0
    )

    return {
        "stage": stage,
        "translation_completed": translation_completed,
        "review_completed": review_completed,
        "is_approved": is_approved,
        "approved_revision_no": approved_rev,
        "approved_decision_id": sfv.approved_decision_id,
        "approved_at": sfv.approved_at.isoformat() if sfv.approved_at else None,
        "is_delivered": is_delivered,
        "delivered_revision_no": delivered_rev,
        "delivered_at": sfv.delivered_at.isoformat() if sfv.delivered_at else None,
        "is_acknowledged": is_acknowledged,
        "acknowledged_at": sfv.acknowledged_at.isoformat() if sfv.acknowledged_at else None,
        "in_revision_cycle": in_revision_cycle,
        "eligible_for_delivery": eligible_for_delivery,
    }
