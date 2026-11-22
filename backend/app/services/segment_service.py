"""Segment persistence, optimistic concurrency control, soft leases, live QA, and tag-safe Find & Replace.

Implements Directive §8, §9 and Report §17.1, §20.2, §28.3–28.4:
- Enforces based_on_revision_no (409 Conflict with 3-way payload on stale write)
- Enforces idempotency_key deduplication (safe retries without duplicate revisions)
- Acquires BEGIN IMMEDIATE write lock on SQLite / FOR UPDATE on Postgres
- Evaluates segment + multi-termbase terminology + configurable project QA profile + document consistency
- Blocks confirmation when un-overridden QA error findings exist (422)
- Updates writable Project TM cascade automatically when a segment is confirmed/reviewed
- Provides AST-parsed tag-safe document Find & Replace across target segments
"""

from __future__ import annotations

from datetime import timedelta
import re
from typing import Any, Callable
import uuid

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    DeliveryLifecycleEvent,
    DocumentModel,
    DocumentNode,
    InlineTag,
    Project,
    QaFinding,
    Segment,
    SegmentComment,
    SegmentRevision,
    SegmentTrackedChange,
    SourceFileVersion,
    User,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import (
    CatDomainError,
    ConcurrencyConflictError,
    DiagnosticErrorCode,
    ProcessingStage,
)
from app.domain.lifecycle import (
    assert_document_mutable_for_edit,
    invalidate_document_approval_if_needed,
)
from app.domain.tags import (
    AstNode,
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    TagSpec,
    extract_tag_tokens_snapshot,
    parse_tagged_text_to_ast,
    render_plain_text,
    validate_target_tags,
)
from app.domain.tracked_changes import (
    compute_ast_tracked_changes,
    remap_pending_changes_across_edit,
)
from app.qa.engine import evaluate_document_inconsistencies, evaluate_segment_qa
from app.security.auth import (
    ActorContext,
    ensure_sqlite_immediate_write_tx,
    revalidate_live_actor,
)
from app.security.permissions import REVIEW_CAPABLE_ROLES, assert_segment_access
from app.services.audit_service import record_audit_event
from app.services.document_service import resolve_document_and_version
from app.services.project_resources import get_project_termbase_cascade, get_project_tm_cascade
from app.services.term_service import build_termbase_matcher, recognize_terms_for_segment
from app.services.tm_service import (
    lookup_tm_matches_cascade,
    upsert_tm_entry_from_confirmed_segment,
)

_TAG_LIKE_INJECTION_RE = re.compile(
    r"<(/?)(g\d+|x\d+|ph\d+)(\s*/?)>|</?(?:g|x|ph)\d*[^>]*>|<(?:/?(?:g|x|ph)\b)[^>]*",
    re.IGNORECASE,
)
_WORD_BOUNDARY_CLASS = r"[\w\u0600-\u06ff\u0750-\u077f]"


def _inline_tags_to_specs(tags: list[InlineTag]) -> list[TagSpec]:
    return [
        TagSpec(
            tag_code=t.tag_code,
            kind=t.kind,
            pair_code=t.pair_code,
            display_label=t.display_label,
            native_ref=t.native_ref_json or {},
            protected_text=t.protected_text,
        )
        for t in sorted(tags, key=lambda x: x.sequence_no)
    ]


def serialize_tracked_change_row(
    tc: SegmentTrackedChange,
    users_by_id: dict[str, str],
) -> dict[str, Any]:
    return {
        "id": tc.id,
        "segment_id": tc.segment_id,
        "document_id": tc.document_id,
        "base_revision_no": tc.base_revision_no,
        "created_revision_no": tc.created_revision_no,
        "resolved_revision_no": tc.resolved_revision_no,
        "change_order": tc.change_order,
        "change_type": tc.change_type,
        "before_text": tc.before_text,
        "after_text": tc.after_text,
        "before_plain": tc.before_plain,
        "after_plain": tc.after_plain,
        "context_before": tc.context_before,
        "context_after": tc.context_after,
        "current_token_start": tc.current_token_start,
        "current_token_end": tc.current_token_end,
        "contains_tags": tc.contains_tags,
        "status": tc.status,
        "author_id": tc.author_id,
        "author_name": users_by_id.get(tc.author_id or "", "System"),
        "created_at": tc.created_at.isoformat() if tc.created_at else None,
        "resolved_by_id": tc.resolved_by_id,
        "resolved_by_name": users_by_id.get(tc.resolved_by_id or "") if tc.resolved_by_id else None,
        "resolved_at": tc.resolved_at.isoformat() if tc.resolved_at else None,
        "resolution_note": tc.resolution_note or "",
    }


def serialize_segment_dto(
    seg: Segment,
    breadcrumb: str = "",
    story_kind: str = "body",
    *,
    is_repetition: bool = False,
    repetition_count: int = 1,
    open_comments_count: int = 0,
    last_origin: str = "",
    tracked_changes: list[dict[str, Any]] | None = None,
    locator_json: dict[str, Any] | None = None,
    linguistic_quality: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = utcnow()
    lease_exp = ensure_utc(seg.lease_expires_at)
    lease_active = bool(lease_exp and lease_exp > now)
    loc = locator_json or {}
    page_no = int(loc["page_number"]) if loc.get("page_number") is not None else None
    raw_bbox = loc.get("bbox")
    pdf_bbox = (
        [float(x) for x in raw_bbox]
        if isinstance(raw_bbox, list) and len(raw_bbox) == 4
        else None
    )
    ext_source = str(loc["extraction_source"]) if loc.get("extraction_source") else None
    ocr_conf = float(loc["ocr_confidence"]) if loc.get("ocr_confidence") is not None else None
    active_findings = [
        {
            "id": f.id,
            "rule_id": f.rule_id,
            "severity": f.severity,
            "scope": f.scope,
            "can_override": f.can_override,
            "overridden": f.overridden,
            "override_reason": f.override_reason,
            "message": f.message,
            "details": f.details_json or {},
        }
        for f in seg.qa_findings
        if f.revision_no == seg.current_revision_no
    ]
    tc_list = tracked_changes if tracked_changes is not None else []
    pending_tc_count = sum(1 for tc in tc_list if tc.get("status") == "pending")
    return {
        "id": seg.id,
        "document_id": seg.document_id,
        "node_id": seg.node_id,
        "natural_key": seg.natural_key,
        "ordinal": seg.ordinal,
        "ordinal_in_node": seg.ordinal_in_node,
        "story_kind": story_kind,
        "breadcrumb": breadcrumb,
        "page_number": page_no,
        "pdf_bbox": pdf_bbox,
        "extraction_source": ext_source,
        "ocr_confidence": ocr_conf,
        "source_text": seg.source_text,
        "source_plain": seg.source_plain,
        "target_text": seg.current_target_text,
        "target_plain": seg.current_target_plain,
        "word_count": seg.word_count,
        "char_count": seg.char_count,
        "status": seg.status,
        "current_revision_no": seg.current_revision_no,
        "has_blocking_qa": seg.has_blocking_qa,
        "qa_warning_count": seg.qa_warning_count,
        "is_repetition": is_repetition,
        "repetition_count": max(1, repetition_count),
        "open_comments_count": open_comments_count,
        "pending_tracked_changes_count": pending_tc_count,
        "tracked_changes_count": len(tc_list),
        "tracked_changes": tc_list,
        "last_origin": last_origin,
        "source_hash": seg.source_hash,
        "context_hash": seg.context_hash,
        "inline_tags": [
            {
                "sequence_no": t.sequence_no,
                "tag_code": t.tag_code,
                "kind": t.kind,
                "pair_code": t.pair_code,
                "display_label": t.display_label,
                "protected_text": t.protected_text,
            }
            for t in sorted(seg.inline_tags, key=lambda x: x.sequence_no)
        ],
        "qa_findings": active_findings,
        # Phase 21 — human linguistic quality (MQM) is a *separate* signal from deterministic QA: it is
        # rendered with distinct styling and the editor never blends the two into one score.
        "linguistic_quality": linguistic_quality or {
            "open_findings": 0,
            "critical": 0,
            "major": 0,
            "minor": 0,
            "neutral": 0,
            "max_severity": None,
        },
        "lease": (
            {
                "user_id": seg.lease_user_id,
                "expires_at": seg.lease_expires_at.isoformat() if seg.lease_expires_at else None,
            }
            if lease_active and seg.lease_user_id
            else None
        ),
        "updated_at": seg.updated_at.isoformat() if seg.updated_at else None,
    }


def query_document_segments(
    session: Session,
    *,
    document_id: str,
    search: str | None = None,
    status_filter: str | None = None,
    story_filter: str | None = None,
    page_filter: int | None = None,
    qa_filter: str | None = None,
    origin_filter: str | None = None,
    repetitions_only: bool = False,
    has_comments: bool = False,
    has_tracked_changes: bool = False,
    tracked_change_status: str | None = None,
    offset: int = 0,
    limit: int = 500,
    quality_by_segment: dict[str, dict[str, Any]] | None = None,
    quality_loader: Callable[[list[str]], dict[str, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """One page of segments, with the human-quality signal attached to exactly the rows returned.

    ``quality_loader`` receives the ids of the rows in this page and returns their summaries. It is called
    with the window *after* the page is read, so the caller's grouped quality query is bounded by the page
    rather than by the document: a 100-segment request aggregates at most those 100 segments' findings,
    however large the document is. ``quality_by_segment`` remains as the pre-computed form for callers that
    already hold the numbers (it is also what the loader result is merged into).
    """
    # 1. Document-wide status breakdown & total count (1 grouped query)
    status_counts_raw = session.execute(
        select(Segment.status, func.count(Segment.id))
        .where(Segment.document_id == document_id)
        .group_by(Segment.status)
    ).all()
    status_counts = {str(st): int(cnt) for st, cnt in status_counts_raw}
    total_in_document = sum(status_counts.values())

    # 2. Document repetition counts, open comment counts & tracked change counts
    rep_counts = {
        str(sh): int(cnt)
        for sh, cnt in session.execute(
            select(Segment.source_hash, func.count(Segment.id))
            .where(Segment.document_id == document_id)
            .group_by(Segment.source_hash)
            .having(func.count(Segment.id) > 1)
        ).all()
    }
    comment_counts = {
        str(sid): int(cnt)
        for sid, cnt in session.execute(
            select(SegmentComment.segment_id, func.count(SegmentComment.id))
            .where(SegmentComment.document_id == document_id, SegmentComment.resolved.is_(False))
            .group_by(SegmentComment.segment_id)
        ).all()
    }
    doc_tc_rows = session.scalars(
        select(SegmentTrackedChange)
        .where(SegmentTrackedChange.document_id == document_id)
        .order_by(
            SegmentTrackedChange.created_revision_no.asc(),
            SegmentTrackedChange.change_order.asc(),
        )
    ).all()
    tc_user_ids = {
        uid
        for tc in doc_tc_rows
        for uid in (tc.author_id, tc.resolved_by_id)
        if uid
    }
    tc_users_by_id = (
        {
            str(uid): str(disp)
            for uid, disp in session.execute(
                select(User.id, User.display_name).where(User.id.in_(tc_user_ids))
            ).all()
        }
        if tc_user_ids
        else {}
    )
    tcs_by_seg_id: dict[str, list[dict[str, Any]]] = {}
    pending_tc_seg_ids: set[str] = set()
    any_tc_seg_ids: set[str] = set()
    status_tc_seg_ids: dict[str, set[str]] = {"pending": set(), "accepted": set(), "rejected": set()}
    for tc in doc_tc_rows:
        any_tc_seg_ids.add(tc.segment_id)
        if tc.status in status_tc_seg_ids:
            status_tc_seg_ids[tc.status].add(tc.segment_id)
        if tc.status == "pending":
            pending_tc_seg_ids.add(tc.segment_id)
        tcs_by_seg_id.setdefault(tc.segment_id, []).append(
            serialize_tracked_change_row(tc, tc_users_by_id)
        )

    stmt = (
        select(Segment, DocumentNode.breadcrumb, DocumentNode.story_kind, DocumentNode.locator_json)
        .join(DocumentNode, DocumentNode.id == Segment.node_id)
        .where(Segment.document_id == document_id)
        .options(selectinload(Segment.inline_tags), selectinload(Segment.qa_findings))
    )

    if page_filter is not None and page_filter >= 1:
        stmt = stmt.where(DocumentNode.part_name == f"pdf/page-{int(page_filter):04d}")

    if search and search.strip():
        q = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Segment.source_plain.ilike(q),
                Segment.current_target_plain.ilike(q),
                Segment.source_text.ilike(q),
                Segment.current_target_text.ilike(q),
            )
        )
    if status_filter and status_filter != "all":
        stmt = stmt.where(Segment.status == status_filter)
    if story_filter and story_filter != "all":
        stmt = stmt.where(DocumentNode.story_kind == story_filter)
    if qa_filter == "errors":
        stmt = stmt.where(Segment.has_blocking_qa.is_(True))
    elif qa_filter == "warnings":
        stmt = stmt.where(Segment.qa_warning_count > 0)
    elif qa_filter == "any_issue":
        stmt = stmt.where(or_(Segment.has_blocking_qa.is_(True), Segment.qa_warning_count > 0))

    if repetitions_only:
        if rep_hashes := list(rep_counts.keys()):
            stmt = stmt.where(Segment.source_hash.in_(rep_hashes))
        else:
            stmt = stmt.where(text("1 = 0"))

    if has_comments:
        if commented_ids := list(comment_counts.keys()):
            stmt = stmt.where(Segment.id.in_(commented_ids))
        else:
            stmt = stmt.where(text("1 = 0"))

    effective_tc_filter = (tracked_change_status or "").strip().lower()
    if effective_tc_filter in {"pending", "accepted", "rejected"}:
        matching_tc_ids = list(status_tc_seg_ids[effective_tc_filter])
        if matching_tc_ids:
            stmt = stmt.where(Segment.id.in_(matching_tc_ids))
        else:
            stmt = stmt.where(text("1 = 0"))
    elif effective_tc_filter == "any":
        if any_tc_seg_ids:
            stmt = stmt.where(Segment.id.in_(list(any_tc_seg_ids)))
        else:
            stmt = stmt.where(text("1 = 0"))
    elif has_tracked_changes:
        target_ids = list(pending_tc_seg_ids or any_tc_seg_ids)
        if target_ids:
            stmt = stmt.where(Segment.id.in_(target_ids))
        else:
            stmt = stmt.where(text("1 = 0"))

    if origin_filter and origin_filter != "all":
        stmt = stmt.join(
            SegmentRevision,
            and_(
                SegmentRevision.segment_id == Segment.id,
                SegmentRevision.revision_no == Segment.current_revision_no,
            ),
        ).where(SegmentRevision.origin == origin_filter)

    count_sub = stmt.with_only_columns(func.count(Segment.id)).order_by(None)
    total_matching = int(session.scalar(count_sub) or 0)

    rows = session.execute(
        stmt.order_by(Segment.ordinal.asc()).offset(max(0, offset)).limit(min(max(1, limit), 2000))
    ).all()

    seg_ids = [seg.id for seg, _, _, _ in rows if seg.current_revision_no > 0]
    origins_by_seg_id: dict[str, str] = {}
    if seg_ids:
        for sid, orig in session.execute(
            select(SegmentRevision.segment_id, SegmentRevision.origin)
            .join(
                Segment,
                and_(
                    Segment.id == SegmentRevision.segment_id,
                    Segment.current_revision_no == SegmentRevision.revision_no,
                ),
            )
            .where(SegmentRevision.segment_id.in_(seg_ids))
        ).all():
            origins_by_seg_id[str(sid)] = str(orig)

    # Phase 21 — the human-quality signal is loaded for *this page's* segment ids only, in one grouped
    # query, after the page has been read. Nothing outside the returned window is aggregated.
    window_quality = dict(quality_by_segment or {})
    if quality_loader is not None:
        window_ids = [str(seg.id) for seg, _, _, _ in rows]
        if window_ids:
            window_quality.update(quality_loader(window_ids))

    items = [
        serialize_segment_dto(
            seg,
            crumb,
            skind,
            is_repetition=seg.source_hash in rep_counts,
            repetition_count=rep_counts.get(seg.source_hash, 1),
            open_comments_count=comment_counts.get(seg.id, 0),
            last_origin=origins_by_seg_id.get(seg.id, ""),
            tracked_changes=tcs_by_seg_id.get(seg.id, []),
            locator_json=loc_json,
            linguistic_quality=window_quality.get(seg.id),
        )
        for seg, crumb, skind, loc_json in rows
    ]
    return {
        "document_id": document_id,
        "total_in_document": total_in_document,
        "total_matching": total_matching,
        "matched_count": total_matching,
        "status_counts": status_counts,
        "pending_tracked_changes_total": sum(1 for tc in doc_tc_rows if tc.status == "pending"),
        "tracked_changes_total": len(doc_tc_rows),
        "offset": offset,
        "limit": limit,
        "items": items,
    }


def acquire_segment_lease(
    session: Session,
    *,
    segment_id: str,
    actor: ActorContext,
    settings: Settings,
) -> dict[str, Any]:
    seg = session.get(Segment, segment_id)
    doc_row, sfv_row, _proj = assert_segment_access(session, seg, actor)
    assert seg is not None
    assert_document_mutable_for_edit(session, sfv_row, document_id=doc_row.id)
    now = utcnow()
    expires = now + timedelta(seconds=settings.segment_lease_seconds)
    seg.lease_user_id = actor.user_id
    seg.lease_expires_at = expires
    session.commit()
    return {
        "segment_id": seg.id,
        "lease_user_id": seg.lease_user_id,
        "lease_expires_at": expires.isoformat(),
        "current_revision_no": seg.current_revision_no,
    }


def get_segment_assistance(
    session: Session,
    *,
    segment_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    """Return Multi-TM cascade matches (with source diffs), recognized terminology concepts, and revisions."""
    seg = session.scalar(
        select(Segment)
        .where(Segment.id == segment_id, Segment.organisation_id == actor.organisation_id)
        .options(
            selectinload(Segment.revisions),
            selectinload(Segment.tracked_changes),
        )
    )
    _doc, _sfv, project = assert_segment_access(session, seg, actor)
    assert seg is not None

    tm_cascade = get_project_tm_cascade(session, project)
    raw_hits = lookup_tm_matches_cascade(
        session,
        bindings=tm_cascade,
        source_locale=project.source_locale,
        target_locale=project.target_locale,
        source_text=seg.source_text,
        source_plain=seg.source_plain,
        context_hash=seg.context_hash,
    )
    tm_hits = [
        {
            "entry_id": h.entry_id,
            "tm_id": h.tm_id,
            "tm_name": h.tm_name,
            "is_writable_tm": h.is_writable_tm,
            "penalty_applied": h.penalty_applied,
            "score": h.score,
            "match_band": h.match_band,
            "source_text": h.source_text,
            "target_text": h.target_text,
            "source_plain": h.source_plain,
            "target_plain": h.target_plain,
            "origin": h.origin,
            "status": h.status,
            "usage_count": h.usage_count,
            "updated_at": h.updated_at,
            "explanations": h.explanations,
            "diff_tokens": h.diff_tokens,
        }
        for h in raw_hits
    ]

    tb_cascade = get_project_termbase_cascade(session, project)
    term_hits = recognize_terms_for_segment(
        session,
        termbase_ids=[b.termbase.id for b in tb_cascade],
        source_plain=seg.source_plain,
        source_locale=project.source_locale,
        target_locale=project.target_locale,
    )

    author_ids = {r.author_id for r in seg.revisions if r.author_id} | {
        uid
        for tc in seg.tracked_changes
        for uid in (tc.author_id, tc.resolved_by_id)
        if uid
    }
    authors_by_id = (
        {u.id: u.display_name for u in session.scalars(select(User).where(User.id.in_(author_ids))).all()}
        if author_ids
        else {}
    )

    tcs_by_created_rev: dict[int, int] = {}
    for tc in seg.tracked_changes:
        tcs_by_created_rev[tc.created_revision_no] = (
            tcs_by_created_rev.get(tc.created_revision_no, 0) + 1
        )

    revisions = [
        {
            "revision_no": r.revision_no,
            "based_on_revision_no": r.based_on_revision_no,
            "target_text": r.target_text,
            "target_plain": r.target_plain,
            "status": r.status,
            "origin": r.origin,
            "author_id": r.author_id,
            "author_name": authors_by_id.get(r.author_id or "", "System"),
            "comment": r.comment,
            "tracked_changes_count": tcs_by_created_rev.get(r.revision_no, 0),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in sorted(seg.revisions, key=lambda x: x.revision_no, reverse=True)
    ]

    tracked_changes_serialized = [
        serialize_tracked_change_row(tc, authors_by_id)
        for tc in sorted(
            seg.tracked_changes,
            key=lambda x: (x.created_revision_no, x.change_order),
        )
    ]

    rich_term_hits = [
        {
            "concept_id": th.concept_id,
            "termbase_id": th.termbase_id,
            "termbase_name": th.termbase_name,
            "domain": th.domain,
            "definition": th.definition,
            "source_term": th.source_term,
            "matched_text": th.matched_text or th.source_term,
            "spans": [[s, e] for s, e in th.spans],
            "target_terms": (
                th.target_terms_detail
                if th.target_terms_detail
                else [
                    *[{"term_text": t, "status": "preferred", "part_of_speech": "", "note": ""} for t in th.preferred_targets],
                    *[{"term_text": t, "status": "admitted", "part_of_speech": "", "note": ""} for t in th.admitted_targets],
                    *[{"term_text": t, "status": "forbidden", "part_of_speech": "", "note": ""} for t in th.forbidden_targets],
                ]
            ),
        }
        for th in term_hits
    ]

    return {
        "segment_id": seg.id,
        "tm_matches": tm_hits,
        "term_hits": rich_term_hits,
        "recognized_terms": [
            {
                "concept_id": th.concept_id,
                "source_term": th.source_term,
                "preferred_targets": th.preferred_targets,
                "admitted_targets": th.admitted_targets,
                "forbidden_targets": th.forbidden_targets,
            }
            for th in term_hits
        ],
        "revisions": revisions,
        "tracked_changes": tracked_changes_serialized,
    }


def save_segment_target(
    session: Session,
    *,
    segment_id: str,
    target_text: str,
    requested_status: str,
    based_on_revision_no: int,
    idempotency_key: str,
    origin: str = "human",
    comment: str = "",
    propagate_repetitions: bool = False,
    track_changes: bool = False,
    actor: ActorContext,
    settings: Settings,
    commit: bool = True,
) -> dict[str, Any]:
    """Persist a segment revision atomically with optimistic concurrency and QA enforcement."""
    if requested_status not in {"untranslated", "draft", "translated", "confirmed", "reviewed", "locked"}:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            f"Unsupported segment status '{requested_status}'.",
            stage=ProcessingStage.PERSIST_MODEL,
        )
    if track_changes and actor.role not in REVIEW_CAPABLE_ROLES:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' cannot record reviewer tracked changes. Reviewer, PM, or Admin role required.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=403,
        )
    if requested_status in {"reviewed", "locked"} and actor.role not in REVIEW_CAPABLE_ROLES:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' cannot mark segments as '{requested_status}'. Reviewer, PM, or Admin role required.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=403,
            recovery_hint="Confirm segment as 'confirmed' and submit document for review.",
        )
    if not idempotency_key.strip():
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "idempotency_key is required for segment persistence.",
            stage=ProcessingStage.PERSIST_MODEL,
        )

    # Acquire serialized write transaction on SQLite without prematurely committing caller state
    ensure_sqlite_immediate_write_tx(session)

    stmt = (
        select(Segment)
        .where(Segment.id == segment_id, Segment.organisation_id == actor.organisation_id)
        .execution_options(populate_existing=True)
        .options(
            selectinload(Segment.inline_tags),
            selectinload(Segment.qa_findings),
            selectinload(Segment.revisions),
            selectinload(Segment.tracked_changes),
        )
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    with session.no_autoflush:
        seg = session.scalar(stmt)
    doc_model, sfv_row, project = assert_segment_access(
        session,
        seg,
        actor,
        require_reviewer_assignment=bool(track_changes or requested_status in {"reviewed", "locked"}),
        rollback_on_error=True,
    )
    assert seg is not None
    with session.no_autoflush:
        node = session.get(DocumentNode, seg.node_id)
    assert node is not None

    assert_document_mutable_for_edit(
        session,
        sfv_row,
        document_id=doc_model.id,
        rollback_on_error=True,
    )

    if seg.status == "locked" and actor.role == "translator":
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Segment #{seg.ordinal} is locked by a reviewer or project manager and cannot be modified by a translator.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=403,
            recovery_hint="Add a segment comment requesting a reviewer or PM to unlock this segment.",
        )

    # Phase 5 guard: machine-translation suggestions may never overwrite approved
    # human translations (confirmed/reviewed/locked). This applies to any save that
    # declares origin='mt', including frontend suggestion acceptance.
    if origin == "mt" and seg.status in {"confirmed", "reviewed", "locked"}:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.MT_OVERWRITE_PROTECTED,
            (
                f"Segment #{seg.ordinal} is '{seg.status}' (approved human translation) "
                "and cannot be overwritten by a machine-translation suggestion."
            ),
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=409,
            recovery_hint=(
                "Edit the segment manually as a human revision, or ask a reviewer to "
                "reopen it before applying MT."
            ),
            diagnostics={"segment_id": seg.id, "status": seg.status, "origin": "mt"},
        )

    # 1. Idempotency check
    existing_idem = next(
        (r for r in seg.revisions if r.idempotency_key == idempotency_key),
        None,
    )
    if existing_idem is not None:
        if commit:
            session.commit()
        return {
            "idempotent_replay": True,
            "tm_updated": False,
            "segment": serialize_segment_dto(
                seg,
                node.breadcrumb,
                node.story_kind,
                locator_json=node.locator_json,
            ),
            "propagated_segment_ids": [],
        }

    # 2. Optimistic concurrency check: reject stale writes with 3-way conflict context!
    if based_on_revision_no != seg.current_revision_no:
        base_rev = next(
            (r for r in seg.revisions if r.revision_no == based_on_revision_no),
            None,
        )
        base_txt = base_rev.target_text if base_rev is not None else ""
        cur_rev_no = seg.current_revision_no
        cur_txt = seg.current_target_text
        cur_stat = seg.status
        session.rollback()
        raise ConcurrencyConflictError(
            segment_id=seg.id,
            based_on_revision_no=based_on_revision_no,
            current_revision_no=cur_rev_no,
            base_target_text=base_txt,
            current_target_text=cur_txt,
            current_status=cur_stat,
            attempted_target_text=target_text,
        )

    # 3. Evaluate segment QA rules with Multi-Termbase cascade & Project QA Profile
    tag_specs = _inline_tags_to_specs(seg.inline_tags)
    tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
    tb_cascade = get_project_termbase_cascade(session, project)
    term_hits = recognize_terms_for_segment(
        session,
        termbase_ids=[b.termbase.id for b in tb_cascade],
        source_plain=seg.source_plain,
        source_locale=project.source_locale,
        target_locale=project.target_locale,
    )
    is_confirming = requested_status in {"confirmed", "reviewed"}
    qa_issues = evaluate_segment_qa(
        source_text=seg.source_text,
        source_plain=seg.source_plain,
        target_text=target_text,
        source_tags=tag_specs,
        source_locale=project.source_locale,
        target_locale=project.target_locale,
        recognized_terms=term_hits,
        require_non_empty=is_confirming,
        qa_settings=project.qa_settings_json,
    )

    prior_overridden_rules = {
        f.rule_id: (f.override_reason, f.overridden_by, f.overridden_at)
        for f in seg.qa_findings
        if f.revision_no == seg.current_revision_no and f.overridden and f.can_override
    }
    same_target = target_text == seg.current_target_text

    blocking_unoverridden = [
        iss
        for iss in qa_issues
        if iss.severity == "error"
        and not (same_target and iss.can_override and iss.rule_id in prior_overridden_rules)
    ]

    if is_confirming and blocking_unoverridden:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
            (
                f"Cannot mark segment #{seg.ordinal} as '{requested_status}' because "
                f"{len(blocking_unoverridden)} blocking QA error(s) must be resolved first."
            ),
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            recovery_hint="Fix missing/mismatched inline tags or policy errors (or override policy errors with a reason) before confirming.",
            diagnostics={
                "segment_id": seg.id,
                "ordinal": seg.ordinal,
                "blocking_issues": [
                    {
                        "rule_id": i.rule_id,
                        "severity": i.severity,
                        "can_override": i.can_override,
                        "message": i.message,
                        "details": i.details,
                    }
                    for i in blocking_unoverridden
                ],
            },
        )

    old_target_text = seg.current_target_text
    computed_tcs = []
    if track_changes and not same_target:
        try:
            computed_tcs = compute_ast_tracked_changes(
                old_target_text,
                target_text,
                tag_lookup=tag_lookup,
            )
        except CatDomainError:
            session.rollback()
            raise

    new_rev_no = seg.current_revision_no + 1
    target_plain = render_plain_text(target_text, tag_lookup) if target_text.strip() else ""
    effective_status = (
        "untranslated"
        if not target_text.strip() and requested_status == "untranslated"
        else (requested_status if target_text.strip() else "draft")
    )
    if track_changes and computed_tcs and effective_status == "reviewed":
        # Keep segment in confirmed/translated state until pending tracked changes are accepted
        effective_status = "confirmed" if not blocking_unoverridden else "translated"

    effective_origin = origin if origin in {"human", "tm", "mt", "import", "leverage", "review_edit"} else "human"
    if track_changes or (actor.role == "reviewer" and effective_origin == "human"):
        effective_origin = "review_edit"

    now_ts = utcnow()
    existing_pending_tcs = [tc for tc in seg.tracked_changes if tc.status == "pending"]
    if existing_pending_tcs and not same_target:
        try:
            remapped_spans, superseded_ids = remap_pending_changes_across_edit(
                old_target_text,
                target_text,
                [(tc.id, tc.current_token_start, tc.current_token_end) for tc in existing_pending_tcs],
            )
        except CatDomainError:
            remapped_spans = {}
            superseded_ids = {tc.id for tc in existing_pending_tcs}

        for tc in existing_pending_tcs:
            if tc.id in remapped_spans:
                tc.current_token_start, tc.current_token_end = remapped_spans[tc.id]
            elif tc.id in superseded_ids:
                tc.status = "accepted" if track_changes else "rejected"
                tc.resolved_revision_no = new_rev_no
                tc.resolved_by_id = actor.user_id
                tc.resolved_at = now_ts
                tc.resolution_note = f"Superseded by revision r{new_rev_no}"

    if track_changes and computed_tcs:
        existing_max_order = max((tc.change_order for tc in seg.tracked_changes), default=-1)
        for offset_idx, ctc in enumerate(computed_tcs):
            session.add(
                SegmentTrackedChange(
                    organisation_id=seg.organisation_id,
                    project_id=seg.project_id,
                    document_id=seg.document_id,
                    segment_id=seg.id,
                    base_revision_no=based_on_revision_no,
                    created_revision_no=new_rev_no,
                    change_order=existing_max_order + 1 + offset_idx,
                    change_type=ctc.change_type,
                    before_text=ctc.before_text,
                    after_text=ctc.after_text,
                    before_plain=ctc.before_plain,
                    after_plain=ctc.after_plain,
                    context_before=ctc.context_before,
                    context_after=ctc.context_after,
                    current_token_start=ctc.current_token_start,
                    current_token_end=ctc.current_token_end,
                    contains_tags=ctc.contains_tags,
                    status="pending",
                    author_id=actor.user_id,
                    created_at=now_ts,
                )
            )
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=project.id,
            actor_id=actor.user_id,
            action="tracked_change.created",
            entity_type="segment",
            entity_id=seg.id,
            summary=(
                f"Reviewer '{actor.display_name}' recorded {len(computed_tcs)} tracked change(s) "
                f"on segment #{seg.ordinal} (r{based_on_revision_no} → r{new_rev_no})."
            ),
            metadata={
                "ordinal": seg.ordinal,
                "base_revision_no": based_on_revision_no,
                "created_revision_no": new_rev_no,
                "changes_count": len(computed_tcs),
            },
        )

    rev = SegmentRevision(
        segment_id=seg.id,
        revision_no=new_rev_no,
        based_on_revision_no=based_on_revision_no,
        target_text=target_text,
        target_plain=target_plain,
        tag_snapshot_json=extract_tag_tokens_snapshot(target_text),
        status=effective_status,
        origin=effective_origin,
        author_id=actor.user_id,
        idempotency_key=idempotency_key,
        comment=comment,
    )
    session.add(rev)

    for old_f in list(seg.qa_findings):
        session.delete(old_f)
    session.flush()

    new_findings: list[QaFinding] = []
    for iss in qa_issues:
        was_ov = same_target and iss.can_override and iss.rule_id in prior_overridden_rules
        ov_reason, ov_by, ov_at = prior_overridden_rules.get(iss.rule_id, (None, None, None))
        f_row = QaFinding(
            document_id=seg.document_id,
            segment_id=seg.id,
            revision_no=new_rev_no,
            rule_id=iss.rule_id,
            severity=iss.severity,
            scope=iss.scope,
            can_override=iss.can_override,
            overridden=was_ov,
            override_reason=ov_reason if was_ov else None,
            overridden_by=ov_by if was_ov else None,
            overridden_at=ov_at if was_ov else None,
            message=iss.message,
            details_json=iss.details,
        )
        session.add(f_row)
        new_findings.append(f_row)

    has_blocking = any(f.severity == "error" and not f.overridden for f in new_findings)
    warn_count = sum(1 for f in new_findings if f.severity == "warning" and not f.overridden)

    seg.current_revision_no = new_rev_no
    seg.current_target_text = target_text
    seg.current_target_plain = target_plain
    seg.status = effective_status
    seg.has_blocking_qa = has_blocking
    seg.qa_warning_count = warn_count
    seg.lease_user_id = actor.user_id
    seg.lease_expires_at = utcnow() + timedelta(seconds=settings.segment_lease_seconds)
    seg.updated_at = utcnow()
    project.updated_at = utcnow()
    invalidate_document_approval_if_needed(
        session,
        sfv=sfv_row,
        document_id=seg.document_id,
        segment_ordinal=seg.ordinal,
        new_revision_no=new_rev_no,
        actor=actor,
        action_description="modified",
    )
    session.flush()
    session.expire(seg, ["qa_findings"])

    # Document-level repetition consistency check
    same_hash_segs = session.scalars(
        select(Segment)
        .where(Segment.document_id == seg.document_id, Segment.source_hash == seg.source_hash)
        .options(selectinload(Segment.qa_findings))
    ).all()
    inconsistency_map = evaluate_document_inconsistencies(
        [(s.id, s.ordinal, s.source_hash, s.current_target_plain) for s in same_hash_segs],
        qa_settings=project.qa_settings_json,
    )
    for peer in same_hash_segs:
        for old_inc in [
            f for f in list(peer.qa_findings) if f.rule_id == "consistency.inconsistent_target"
        ]:
            session.delete(old_inc)
        session.flush()
        if peer.id in inconsistency_map:
            inc_issue = inconsistency_map[peer.id]
            session.add(
                QaFinding(
                    document_id=peer.document_id,
                    segment_id=peer.id,
                    revision_no=peer.current_revision_no,
                    rule_id=inc_issue.rule_id,
                    severity=inc_issue.severity,
                    scope=inc_issue.scope,
                    can_override=inc_issue.can_override,
                    overridden=False,
                    message=inc_issue.message,
                    details_json=inc_issue.details,
                )
            )
        session.flush()
        peer_refreshed_findings = session.scalars(
            select(QaFinding).where(
                QaFinding.segment_id == peer.id,
                QaFinding.revision_no == peer.current_revision_no,
            )
        ).all()
        peer.has_blocking_qa = any(
            f.severity == "error" and not f.overridden for f in peer_refreshed_findings
        )
        peer.qa_warning_count = sum(
            1 for f in peer_refreshed_findings if f.severity == "warning" and not f.overridden
        )
        if peer.id == seg.id:
            has_blocking = peer.has_blocking_qa

    has_pending_tcs = bool(computed_tcs) or any(tc.status == "pending" for tc in existing_pending_tcs)

    # Auto-write to all writable bound TMs upon confirmation with zero blocking errors and zero pending tracked changes
    tm_updated = False
    propagated_ids: list[str] = []
    if is_confirming and not has_blocking and not has_pending_tcs:
        tm_cascade = get_project_tm_cascade(session, project)
        for binding in tm_cascade:
            if binding.is_writable:
                entry = upsert_tm_entry_from_confirmed_segment(
                    session,
                    tm=binding.tm,
                    source_locale=project.source_locale,
                    target_locale=project.target_locale,
                    source_text=seg.source_text,
                    target_text=target_text,
                    source_plain=seg.source_plain,
                    target_plain=target_plain,
                    context_hash=seg.context_hash,
                    origin="human" if actor.role != "reviewer" else "review_edit",
                    provenance={"project_id": project.id, "segment_id": seg.id, "revision_no": new_rev_no},
                )
                if entry is not None:
                    tm_updated = True

        if propagate_repetitions:
            for peer in same_hash_segs:
                if (
                    peer.id != seg.id
                    and peer.status == "untranslated"
                    and peer.tag_signature == seg.tag_signature
                ):
                    p_rev_no = peer.current_revision_no + 1
                    session.add(
                        SegmentRevision(
                            segment_id=peer.id,
                            revision_no=p_rev_no,
                            based_on_revision_no=peer.current_revision_no,
                            target_text=target_text,
                            target_plain=target_plain,
                            tag_snapshot_json=extract_tag_tokens_snapshot(target_text),
                            status="translated",
                            origin="tm",
                            author_id=actor.user_id,
                            idempotency_key=f"{idempotency_key}:prop:{peer.id}",
                            comment=f"Auto-propagated from segment #{seg.ordinal}",
                        )
                    )
                    peer.current_revision_no = p_rev_no
                    peer.current_target_text = target_text
                    peer.current_target_plain = target_plain
                    peer.status = "translated"
                    peer.updated_at = utcnow()
                    propagated_ids.append(peer.id)

    if is_confirming:
        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=project.id,
            actor_id=actor.user_id,
            action=f"segment.{effective_status}",
            entity_type="segment",
            entity_id=seg.id,
            summary=f"Segment #{seg.ordinal} {effective_status} at revision {new_rev_no}.",
            metadata={"revision_no": new_rev_no, "propagated_count": len(propagated_ids)},
        )

    if commit:
        session.commit()
    else:
        session.flush()
    session.refresh(seg)
    refreshed_tcs = session.scalars(
        select(SegmentTrackedChange)
        .where(SegmentTrackedChange.segment_id == seg.id)
        .order_by(
            SegmentTrackedChange.created_revision_no.asc(),
            SegmentTrackedChange.change_order.asc(),
        )
    ).all()
    tc_uids = {uid for tc in refreshed_tcs for uid in (tc.author_id, tc.resolved_by_id) if uid}
    tc_users = (
        {
            str(uid): str(disp)
            for uid, disp in session.execute(
                select(User.id, User.display_name).where(User.id.in_(tc_uids))
            ).all()
        }
        if tc_uids
        else {}
    )
    open_cmt_cnt = int(
        session.scalar(
            select(func.count(SegmentComment.id)).where(
                SegmentComment.segment_id == seg.id,
                SegmentComment.resolved.is_(False),
            )
        )
        or 0
    )
    return {
        "idempotent_replay": False,
        "tm_updated": tm_updated,
        "segment": serialize_segment_dto(
            seg,
            node.breadcrumb,
            node.story_kind,
            is_repetition=len(same_hash_segs) > 1,
            repetition_count=len(same_hash_segs),
            open_comments_count=open_cmt_cnt,
            last_origin=effective_origin,
            tracked_changes=[serialize_tracked_change_row(tc, tc_users) for tc in refreshed_tcs],
            locator_json=node.locator_json,
        ),
        "propagated_segment_ids": propagated_ids,
    }


def _serialize_ast_nodes(nodes: list[AstNode]) -> str:
    parts: list[str] = []
    for n in nodes:
        if isinstance(n, AstTextNode):
            parts.append(n.text)
        elif isinstance(n, AstStandaloneNode):
            parts.append(f"<{n.tag_code}/>")
        elif isinstance(n, AstPairNode):
            parts.append(f"<{n.tag_code}>{_serialize_ast_nodes(n.children)}</{n.tag_code}>")
    return "".join(parts)


def _replace_in_ast_text_nodes(
    nodes: list[AstNode],
    pattern: re.Pattern[str],
    replacement: str,
) -> tuple[list[AstNode], int]:
    out: list[AstNode] = []
    total_count = 0
    for n in nodes:
        if isinstance(n, AstTextNode):
            new_txt, cnt = pattern.subn(lambda _: replacement, n.text)
            total_count += cnt
            out.append(AstTextNode(text=new_txt))
        elif isinstance(n, AstStandaloneNode):
            out.append(n)
        elif isinstance(n, AstPairNode):
            new_children, cnt = _replace_in_ast_text_nodes(n.children, pattern, replacement)
            total_count += cnt
            out.append(AstPairNode(tag_code=n.tag_code, children=new_children))
    return out, total_count


def _build_search_regex(find_text: str, *, match_case: bool, whole_word: bool) -> re.Pattern[str]:
    escaped = re.escape(find_text)
    if whole_word:
        escaped = rf"(?<!{_WORD_BOUNDARY_CLASS}){escaped}(?!{_WORD_BOUNDARY_CLASS})"
    flags = re.UNICODE if match_case else (re.UNICODE | re.IGNORECASE)
    return re.compile(escaped, flags=flags)


def find_and_replace_in_document(
    session: Session,
    *,
    document_id: str,
    find_text: str,
    replace_text: str = "",
    search_in: str = "target",
    match_case: bool = False,
    whole_word: bool = False,
    segment_ids: list[str] | None = None,
    preview_only: bool = False,
    keep_confirmed: bool = False,
    actor: ActorContext,
    settings: Settings | None = None,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Search source/target or execute tag-safe AST text replacement across target segments."""
    if not preview_only:
        ensure_sqlite_immediate_write_tx(session)
    if settings is not None and not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    try:
        if not find_text:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "Search text (`find_text`) cannot be empty.",
                http_status=400,
            )
        side = search_in.strip().lower()
        if side not in {"source", "target"}:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "search_in must be 'source' or 'target'.",
                http_status=400,
            )
        if not preview_only and side != "target":
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "Replacements can only be applied to 'target' translations, never immutable source segments.",
                http_status=422,
            )
        if not preview_only and _TAG_LIKE_INJECTION_RE.search(replace_text):
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "Replacement text cannot contain inline CAT tag syntax (<gN>, <xN/>, <phN/>).",
                http_status=422,
            )

        is_pg = session.get_bind().dialect.name == "postgresql"
        doc, sfv = resolve_document_and_version(
            session,
            document_id,
            actor,
            refresh_existing=True,
            lock_sfv_for_update=not preview_only,
        )
        if not preview_only:
            assert_document_mutable_for_edit(
                session,
                sfv,
                document_id=doc.id,
                rollback_on_error=True,
            )
            if sfv.workflow_status == "approved":
                raise CatDomainError(
                    DiagnosticErrorCode.WORKFLOW_STATE_INVALID if hasattr(DiagnosticErrorCode, "WORKFLOW_STATE_INVALID") else DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
                    "Document is approved; reopen workflow before applying batch Find & Replace.",
                    http_status=409,
                )

        pattern = _build_search_regex(find_text, match_case=match_case, whole_word=whole_word)

        with session.no_autoflush:
            project = session.scalar(
                select(Project)
                .where(Project.id == sfv.project_id)
                .execution_options(populate_existing=True)
            )
            assert project is not None

            seg_stmt = (
                select(Segment)
                .where(Segment.document_id == doc.id)
                .options(selectinload(Segment.inline_tags), selectinload(Segment.qa_findings))
                .order_by(Segment.ordinal.asc())
                .execution_options(populate_existing=True)
            )
            if not preview_only and is_pg:
                seg_stmt = seg_stmt.with_for_update()
            segments = session.scalars(seg_stmt).all()

            tb_cascade = get_project_termbase_cascade(session, project)
            term_matcher = (
                build_termbase_matcher(
                    session,
                    termbase_ids=[b.termbase.id for b in tb_cascade],
                    source_locale=project.source_locale,
                    target_locale=project.target_locale,
                )
                if not preview_only
                else None
            )

        allowed_ids = set(segment_ids) if segment_ids else None
        matched_items: list[dict[str, Any]] = []
        total_matches = 0
        replacements_made = 0
        skipped_locked = 0

        batch_key = f"replace:{uuid.uuid4().hex[:16]}"
        modified_segments: list[Segment] = []

        for seg in segments:
            if allowed_ids is not None and seg.id not in allowed_ids:
                continue

            if side == "source":
                hits = list(pattern.finditer(seg.source_plain))
                if hits:
                    total_matches += len(hits)
                    matched_items.append(
                        {
                            "segment_id": seg.id,
                            "ordinal": seg.ordinal,
                            "match_count": len(hits),
                            "status": seg.status,
                            "preview_before": seg.source_plain,
                            "preview_after": seg.source_plain,
                        }
                    )
                continue

            # Target search / replace via AST so inline tags (<g1>, <x1/>, <ph1/>) are never touched
            if not seg.current_target_text:
                continue
            ast, ast_issues = parse_tagged_text_to_ast(seg.current_target_text)
            if ast is None or ast_issues:
                continue

            new_ast, count_in_seg = _replace_in_ast_text_nodes(ast, pattern, replace_text)
            if count_in_seg == 0:
                continue

            total_matches += count_in_seg
            is_locked_for_actor = seg.status == "locked" or (
                seg.status == "reviewed" and actor.role == "translator"
            )
            if is_locked_for_actor:
                skipped_locked += 1
                matched_items.append(
                    {
                        "segment_id": seg.id,
                        "ordinal": seg.ordinal,
                        "match_count": count_in_seg,
                        "status": seg.status,
                        "skipped_locked": True,
                        "preview_before": seg.current_target_plain,
                        "preview_after": seg.current_target_plain,
                    }
                )
                continue

            new_target_text = _serialize_ast_nodes(new_ast)
            tag_specs = _inline_tags_to_specs(seg.inline_tags)
            tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
            tag_validation = validate_target_tags(tag_specs, new_target_text)
            if any(ti.severity == "error" for ti in tag_validation):
                # Refuse any replacement that would invalidate inline tags
                skipped_locked += 1
                continue

            new_target_plain = render_plain_text(new_target_text, tag_lookup) if new_target_text.strip() else ""
            matched_items.append(
                {
                    "segment_id": seg.id,
                    "ordinal": seg.ordinal,
                    "match_count": count_in_seg,
                    "status": seg.status,
                    "skipped_locked": False,
                    "preview_before": seg.current_target_plain,
                    "preview_after": new_target_plain,
                    "preview_after_tagged": new_target_text,
                }
            )

            if preview_only:
                continue

            assert term_matcher is not None
            term_hits = term_matcher.recognize(seg.source_plain)
            wants_confirm = keep_confirmed and seg.status in {"confirmed", "reviewed"}
            qa_issues = evaluate_segment_qa(
                source_text=seg.source_text,
                source_plain=seg.source_plain,
                target_text=new_target_text,
                source_tags=tag_specs,
                source_locale=project.source_locale,
                target_locale=project.target_locale,
                recognized_terms=term_hits,
                require_non_empty=wants_confirm,
                qa_settings=project.qa_settings_json,
            )
            has_blocking = any(i.severity == "error" for i in qa_issues)
            warn_count = sum(1 for i in qa_issues if i.severity == "warning")

            if wants_confirm and not has_blocking and new_target_text.strip():
                new_status = seg.status
            else:
                new_status = "draft" if new_target_text.strip() else "untranslated"

            new_rev_no = seg.current_revision_no + 1
            eff_origin = "review_edit" if actor.role == "reviewer" else "human"
            session.add(
                SegmentRevision(
                    segment_id=seg.id,
                    revision_no=new_rev_no,
                    based_on_revision_no=seg.current_revision_no,
                    target_text=new_target_text,
                    target_plain=new_target_plain,
                    tag_snapshot_json=extract_tag_tokens_snapshot(new_target_text),
                    status=new_status,
                    origin=eff_origin,
                    author_id=actor.user_id,
                    idempotency_key=f"{batch_key}:{seg.id}",
                    comment=f"Find & Replace: '{find_text}' -> '{replace_text}' ({count_in_seg}x)",
                )
            )

            for old_f in list(seg.qa_findings):
                session.delete(old_f)
            session.flush()

            for iss in qa_issues:
                session.add(
                    QaFinding(
                        document_id=doc.id,
                        segment_id=seg.id,
                        revision_no=new_rev_no,
                        rule_id=iss.rule_id,
                        severity=iss.severity,
                        scope=iss.scope,
                        can_override=iss.can_override,
                        overridden=False,
                        message=iss.message,
                        details_json=iss.details,
                    )
                )

            seg.current_revision_no = new_rev_no
            seg.current_target_text = new_target_text
            seg.current_target_plain = new_target_plain
            seg.status = new_status
            seg.has_blocking_qa = has_blocking
            seg.qa_warning_count = warn_count
            seg.updated_at = utcnow()
            replacements_made += count_in_seg
            modified_segments.append(seg)

        if not preview_only and modified_segments:
            session.flush()
            # Re-evaluate document-level repetition consistency across all segments
            for s in segments:
                session.expire(s, ["qa_findings"])
            inc_map = evaluate_document_inconsistencies(
                [(s.id, s.ordinal, s.source_hash, s.current_target_plain.strip()) for s in segments],
                qa_settings=project.qa_settings_json,
            )
            for s in segments:
                for old_inc in [
                    f for f in list(s.qa_findings) if f.rule_id == "consistency.inconsistent_target"
                ]:
                    session.delete(old_inc)
                session.flush()
                if s.id in inc_map:
                    inc_iss = inc_map[s.id]
                    session.add(
                        QaFinding(
                            document_id=doc.id,
                            segment_id=s.id,
                            revision_no=s.current_revision_no,
                            rule_id=inc_iss.rule_id,
                            severity=inc_iss.severity,
                            scope=inc_iss.scope,
                            can_override=inc_iss.can_override,
                            overridden=False,
                            message=inc_iss.message,
                            details_json=inc_iss.details,
                        )
                    )
                session.flush()
                active_fs = session.scalars(
                    select(QaFinding).where(
                        QaFinding.segment_id == s.id,
                        QaFinding.revision_no == s.current_revision_no,
                    )
                ).all()
                s.has_blocking_qa = any(f.severity == "error" and not f.overridden for f in active_fs)
                s.qa_warning_count = sum(1 for f in active_fs if f.severity == "warning" and not f.overridden)

            project.updated_at = utcnow()
            sfv.updated_at = utcnow()
            record_audit_event(
                session,
                organisation_id=actor.organisation_id,
                project_id=project.id,
                actor_id=actor.user_id,
                action="document.find_replace",
                entity_type="document",
                entity_id=doc.id,
                summary=(
                    f"Replaced '{find_text}' -> '{replace_text}' ({replacements_made} replacement(s) "
                    f"across {len(modified_segments)} segment(s)) in '{sfv.logical_filename}'."
                ),
                metadata={
                    "find_text": find_text,
                    "replace_text": replace_text,
                    "replacements_made": replacements_made,
                    "affected_segments": len(modified_segments),
                    "skipped_locked": skipped_locked,
                    "actor_name": actor.display_name,
                    "actor_role": actor.role,
                },
            )
            session.commit()

        return {
            "document_id": doc.id,
            "preview_only": preview_only,
            "search_in": side,
            "matches_found": total_matches,
            "replacements_made": replacements_made,
            "affected_segments_count": len(modified_segments) if not preview_only else len(
                [m for m in matched_items if not m.get("skipped_locked")]
            ),
            "skipped_locked_count": skipped_locked,
            "items": matched_items[:200],
        }
    except Exception:
        session.rollback()
        raise
