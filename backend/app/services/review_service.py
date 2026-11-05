"""Enterprise review workflow, AST-safe tracked changes, revision comparison/restoration,
threaded collaboration, and approval governance service (Release 2 Increment 2).
"""

from __future__ import annotations

from datetime import timedelta
import re
import uuid
from typing import Any

from sqlalchemy import and_, case, func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    DeliveryLifecycleEvent,
    DocumentModel,
    DocumentNode,
    DocumentReviewDecision,
    InlineTag,
    Notification,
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
    compute_document_content_sha256,
    invalidate_document_approval_if_needed,
)
from app.domain.tags import (
    TagSpec,
    extract_tag_tokens_snapshot,
    render_plain_text,
)
from app.domain.tracked_changes import (
    apply_reject_on_pending_span,
    compute_ast_revision_diff,
)
from app.qa.engine import evaluate_document_inconsistencies, evaluate_segment_qa
from app.security.auth import (
    ActorContext,
    ensure_sqlite_immediate_write_tx,
    revalidate_live_actor,
)
from app.security.permissions import (
    REVIEW_CAPABLE_ROLES,
    assert_segment_access,
    emit_org_notification,
    is_sfv_accessible_to_actor,
)
from app.services.audit_service import record_audit_event
from app.services.document_service import (
    get_document_details,
    get_documents_details_batch,
    resolve_document_and_version,
)
from app.services.project_resources import get_project_termbase_cascade, get_project_tm_cascade
from app.services.segment_service import (
    _inline_tags_to_specs,
    save_segment_target,
    serialize_segment_dto,
    serialize_tracked_change_row,
)
from app.services.term_service import recognize_terms_for_segment
from app.services.tm_service import upsert_tm_entry_from_confirmed_segment


def _require_review_role(actor: ActorContext, operation: str) -> None:
    if actor.role not in REVIEW_CAPABLE_ROLES:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' is not authorized to {operation}. Reviewer, PM, or Admin role required.",
            http_status=403,
        )


def _load_users_map(session: Session, user_ids: set[str]) -> dict[str, User]:
    clean_ids = {uid for uid in user_ids if uid}
    if not clean_ids:
        return {}
    rows = session.scalars(select(User).where(User.id.in_(clean_ids))).all()
    return {u.id: u for u in rows}


def _recompute_segment_and_peer_qa(
    session: Session,
    *,
    seg: Segment,
    project: Project,
    new_rev_no: int,
    new_target_text: str,
    same_target: bool,
) -> tuple[bool, int, list[Segment]]:
    """Re-evaluate segment QA + document repetition consistency and persist findings at `new_rev_no`."""
    tag_specs = _inline_tags_to_specs(seg.inline_tags)
    tb_cascade = get_project_termbase_cascade(session, project)
    term_hits = recognize_terms_for_segment(
        session,
        termbase_ids=[b.termbase.id for b in tb_cascade],
        source_plain=seg.source_plain,
        source_locale=project.source_locale,
        target_locale=project.target_locale,
    )
    qa_issues = evaluate_segment_qa(
        source_text=seg.source_text,
        source_plain=seg.source_plain,
        target_text=new_target_text,
        source_tags=tag_specs,
        source_locale=project.source_locale,
        target_locale=project.target_locale,
        recognized_terms=term_hits,
        require_non_empty=seg.status in {"confirmed", "reviewed", "locked"},
        qa_settings=project.qa_settings_json,
    )

    prior_overridden_rules = {
        f.rule_id: (f.override_reason, f.overridden_by, f.overridden_at)
        for f in seg.qa_findings
        if f.revision_no == seg.current_revision_no and f.overridden and f.can_override
    }

    for old_f in list(seg.qa_findings):
        session.delete(old_f)
    session.flush()

    new_findings: list[QaFinding] = []
    for iss in qa_issues:
        was_ov = iss.can_override and iss.rule_id in prior_overridden_rules and same_target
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

    tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
    new_plain = render_plain_text(new_target_text, tag_lookup) if new_target_text.strip() else ""
    seg.current_revision_no = new_rev_no
    seg.current_target_text = new_target_text
    seg.current_target_plain = new_plain
    seg.has_blocking_qa = has_blocking
    seg.qa_warning_count = warn_count
    seg.updated_at = utcnow()
    project.updated_at = utcnow()
    session.flush()
    session.expire(seg, ["qa_findings"])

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
        peer_refreshed = session.scalars(
            select(QaFinding).where(
                QaFinding.segment_id == peer.id,
                QaFinding.revision_no == peer.current_revision_no,
            )
        ).all()
        peer.has_blocking_qa = any(f.severity == "error" and not f.overridden for f in peer_refreshed)
        peer.qa_warning_count = sum(
            1 for f in peer_refreshed if f.severity == "warning" and not f.overridden
        )
        if peer.id == seg.id:
            has_blocking = peer.has_blocking_qa
            warn_count = peer.qa_warning_count

    return has_blocking, warn_count, list(same_hash_segs)


# ─────────────────────────────────────────────────────────────────────────────
# A. Persistent AST-Safe Tracked Changes
# ─────────────────────────────────────────────────────────────────────────────


def list_segment_tracked_changes(
    session: Session,
    *,
    segment_id: str,
    status_filter: str | None = None,
    actor: ActorContext,
) -> dict[str, Any]:
    seg = session.get(Segment, segment_id)
    assert_segment_access(session, seg, actor)
    assert seg is not None

    stmt = (
        select(SegmentTrackedChange)
        .where(SegmentTrackedChange.segment_id == seg.id)
        .order_by(
            SegmentTrackedChange.created_revision_no.asc(),
            SegmentTrackedChange.change_order.asc(),
        )
    )
    if status_filter and status_filter != "all":
        stmt = stmt.where(SegmentTrackedChange.status == status_filter)

    rows = session.scalars(stmt).all()
    all_rows = (
        rows
        if not status_filter or status_filter == "all"
        else session.scalars(
            select(SegmentTrackedChange).where(SegmentTrackedChange.segment_id == seg.id)
        ).all()
    )
    users_map = _load_users_map(
        session,
        {uid for tc in all_rows for uid in (tc.author_id, tc.resolved_by_id) if uid},
    )
    names_by_id = {uid: u.display_name for uid, u in users_map.items()}

    return {
        "segment_id": seg.id,
        "ordinal": seg.ordinal,
        "current_revision_no": seg.current_revision_no,
        "pending_count": sum(1 for tc in all_rows if tc.status == "pending"),
        "accepted_count": sum(1 for tc in all_rows if tc.status == "accepted"),
        "rejected_count": sum(1 for tc in all_rows if tc.status == "rejected"),
        "items": [serialize_tracked_change_row(tc, names_by_id) for tc in rows],
    }


def list_document_tracked_changes(
    session: Session,
    *,
    document_id: str,
    status_filter: str | None = None,
    actor: ActorContext,
) -> dict[str, Any]:
    doc, _sfv = resolve_document_and_version(session, document_id, actor)
    all_rows = session.execute(
        select(SegmentTrackedChange, Segment.ordinal)
        .join(Segment, Segment.id == SegmentTrackedChange.segment_id)
        .where(SegmentTrackedChange.document_id == doc.id)
        .order_by(
            Segment.ordinal.asc(),
            SegmentTrackedChange.created_revision_no.asc(),
            SegmentTrackedChange.change_order.asc(),
        )
    ).all()

    users_map = _load_users_map(
        session,
        {uid for tc, _ in all_rows for uid in (tc.author_id, tc.resolved_by_id) if uid},
    )
    names_by_id = {uid: u.display_name for uid, u in users_map.items()}

    filtered = [
        (tc, ord_no)
        for tc, ord_no in all_rows
        if not status_filter or status_filter == "all" or tc.status == status_filter
    ]
    items = []
    for tc, ord_no in filtered:
        serialized = serialize_tracked_change_row(tc, names_by_id)
        serialized["segment_ordinal"] = int(ord_no)
        items.append(serialized)

    pending_segs = {tc.segment_id for tc, _ in all_rows if tc.status == "pending"}
    return {
        "document_id": doc.id,
        "pending_count": sum(1 for tc, _ in all_rows if tc.status == "pending"),
        "accepted_count": sum(1 for tc, _ in all_rows if tc.status == "accepted"),
        "rejected_count": sum(1 for tc, _ in all_rows if tc.status == "rejected"),
        "segments_with_pending_count": len(pending_segs),
        "items": items,
    }


def propose_segment_tracked_changes(
    session: Session,
    *,
    segment_id: str,
    target_text: str,
    based_on_revision_no: int,
    idempotency_key: str,
    comment: str = "",
    actor: ActorContext,
    settings: Settings,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Create persistent AST-safe tracked changes from a reviewer edit."""
    ensure_sqlite_immediate_write_tx(session)
    if not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)
    try:
        _require_review_role(actor, "propose tracked changes")
        with session.no_autoflush:
            seg = session.scalar(
                select(Segment)
                .where(Segment.id == segment_id)
                .execution_options(populate_existing=True)
            )
        assert_segment_access(
            session,
            seg,
            actor,
            require_reviewer_assignment=True,
            rollback_on_error=True,
        )
        assert seg is not None
        req_status = (
            "confirmed"
            if seg.status in {"confirmed", "reviewed"}
            else ("translated" if target_text.strip() else "draft")
        )
    except Exception:
        session.rollback()
        raise
    return save_segment_target(
        session,
        segment_id=seg.id,
        target_text=target_text,
        requested_status=req_status,
        based_on_revision_no=based_on_revision_no,
        idempotency_key=idempotency_key,
        origin="review_edit",
        comment=comment or "Proposed review edit (tracked changes)",
        propagate_repetitions=False,
        track_changes=True,
        actor=actor,
        settings=settings,
    )


def decide_tracked_change(
    session: Session,
    *,
    change_id: str,
    decision: str,
    based_on_revision_no: int,
    note: str = "",
    actor: ActorContext,
    settings: Settings,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Accept or reject an individual pending tracked change atomically."""
    ensure_sqlite_immediate_write_tx(session)
    if not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    try:
        _require_review_role(actor, f"{decision} tracked change")
        clean_decision = decision.strip().lower()
        if clean_decision not in {"accept", "reject"}:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                f"Invalid tracked-change decision '{decision}'. Expected 'accept' or 'reject'.",
                http_status=400,
            )
    except Exception:
        session.rollback()
        raise

    with session.no_autoflush:
        tc = session.scalar(
            select(SegmentTrackedChange)
            .where(SegmentTrackedChange.id == change_id)
            .execution_options(populate_existing=True)
        )
    if tc is None or tc.organisation_id != actor.organisation_id:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Tracked change '{change_id}' not found.",
            http_status=404,
        )

    stmt = (
        select(Segment)
        .where(Segment.id == tc.segment_id, Segment.organisation_id == actor.organisation_id)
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
        require_reviewer_assignment=True,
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

    if based_on_revision_no != seg.current_revision_no:
        base_rev = next((r for r in seg.revisions if r.revision_no == based_on_revision_no), None)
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
            attempted_target_text=cur_txt,
        )

    target_tc = next((item for item in seg.tracked_changes if item.id == change_id), None)
    assert target_tc is not None
    if target_tc.status != "pending":
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
            f"Tracked change '{change_id}' has already been {target_tc.status}.",
            http_status=422,
        )

    now_ts = utcnow()
    new_rev_no = seg.current_revision_no + 1

    if clean_decision == "reject":
        try:
            new_target_text, delta = apply_reject_on_pending_span(
                seg.current_target_text,
                current_token_start=target_tc.current_token_start,
                current_token_end=target_tc.current_token_end,
                before_text=target_tc.before_text,
                after_text=target_tc.after_text,
            )
        except (ValueError, CatDomainError) as exc:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                f"Cannot reject tracked change safely: {exc}",
                http_status=422,
            ) from exc

        old_start = target_tc.current_token_start
        old_end = target_tc.current_token_end
        old_order = target_tc.change_order

        for other in seg.tracked_changes:
            if other.id == target_tc.id or other.status != "pending":
                continue
            is_after = other.current_token_start > old_end or (
                other.current_token_start == old_end
                and (old_start < old_end or other.change_order > old_order)
            )
            if is_after:
                other.current_token_start += delta
                other.current_token_end += delta

        target_tc.status = "rejected"
        target_tc.resolved_revision_no = new_rev_no
        target_tc.resolved_by_id = actor.user_id
        target_tc.resolved_at = now_ts
        target_tc.resolution_note = note.strip()

        same_target = new_target_text == seg.current_target_text
        has_blocking, _warn, same_hash_segs = _recompute_segment_and_peer_qa(
            session,
            seg=seg,
            project=project,
            new_rev_no=new_rev_no,
            new_target_text=new_target_text,
            same_target=same_target,
        )
        if has_blocking and seg.status in {"confirmed", "reviewed"}:
            seg.status = "translated" if new_target_text.strip() else "draft"
    else:
        new_target_text = seg.current_target_text
        target_tc.status = "accepted"
        target_tc.resolved_revision_no = new_rev_no
        target_tc.resolved_by_id = actor.user_id
        target_tc.resolved_at = now_ts
        target_tc.resolution_note = note.strip()
        has_blocking, _warn, same_hash_segs = _recompute_segment_and_peer_qa(
            session,
            seg=seg,
            project=project,
            new_rev_no=new_rev_no,
            new_target_text=new_target_text,
            same_target=True,
        )

    rev_comment = note.strip() or (
        f"{'Accepted' if clean_decision == 'accept' else 'Rejected'} tracked {target_tc.change_type} "
        f"(#{target_tc.change_order + 1})"
    )
    session.add(
        SegmentRevision(
            segment_id=seg.id,
            revision_no=new_rev_no,
            based_on_revision_no=based_on_revision_no,
            target_text=seg.current_target_text,
            target_plain=seg.current_target_plain,
            tag_snapshot_json=extract_tag_tokens_snapshot(seg.current_target_text),
            status=seg.status,
            origin="review_edit",
            author_id=actor.user_id,
            idempotency_key=f"tc:{clean_decision}:{target_tc.id}:r{new_rev_no}",
            comment=rev_comment,
        )
    )
    seg.lease_user_id = actor.user_id
    seg.lease_expires_at = now_ts + timedelta(seconds=settings.segment_lease_seconds)
    invalidate_document_approval_if_needed(
        session,
        sfv=sfv_row,
        document_id=doc_model.id,
        segment_ordinal=seg.ordinal,
        new_revision_no=new_rev_no,
        actor=actor,
        action_description=f"tracked change {target_tc.status}",
    )

    remaining_pending = sum(1 for item in seg.tracked_changes if item.status == "pending")
    tm_updated = False
    if remaining_pending == 0 and seg.status in {"confirmed", "reviewed"} and not has_blocking:
        tm_cascade = get_project_tm_cascade(session, project)
        for binding in tm_cascade:
            if binding.is_writable:
                entry = upsert_tm_entry_from_confirmed_segment(
                    session,
                    tm=binding.tm,
                    source_locale=project.source_locale,
                    target_locale=project.target_locale,
                    source_text=seg.source_text,
                    target_text=seg.current_target_text,
                    source_plain=seg.source_plain,
                    target_plain=seg.current_target_plain,
                    context_hash=seg.context_hash,
                    origin="review_edit",
                    provenance={"project_id": project.id, "segment_id": seg.id, "revision_no": new_rev_no},
                )
                if entry is not None:
                    tm_updated = True

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=project.id,
        actor_id=actor.user_id,
        action=f"tracked_change.{target_tc.status}",
        entity_type="tracked_change",
        entity_id=target_tc.id,
        summary=(
            f"Reviewer '{actor.display_name}' {target_tc.status} tracked {target_tc.change_type} "
            f"on segment #{seg.ordinal} (→ r{new_rev_no})."
        ),
        metadata={
            "segment_id": seg.id,
            "ordinal": seg.ordinal,
            "decision": clean_decision,
            "revision_no": new_rev_no,
            "remaining_pending": remaining_pending,
        },
    )

    session.commit()
    session.refresh(seg)
    return _build_segment_tracked_change_mutation_response(
        session,
        seg=seg,
        node=node,
        same_hash_segs=same_hash_segs,
        tm_updated=tm_updated,
    )


def decide_all_segment_tracked_changes(
    session: Session,
    *,
    segment_id: str,
    decision: str,
    based_on_revision_no: int,
    note: str = "",
    actor: ActorContext,
    settings: Settings,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Accept or reject all pending tracked changes in a segment in one atomic revision."""
    ensure_sqlite_immediate_write_tx(session)
    if not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    try:
        _require_review_role(actor, f"{decision} all tracked changes in segment")
        clean_decision = decision.strip().lower()
        if clean_decision not in {"accept", "reject"}:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                f"Invalid tracked-change decision '{decision}'. Expected 'accept' or 'reject'.",
                http_status=400,
            )
    except Exception:
        session.rollback()
        raise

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
        require_reviewer_assignment=True,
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

    if based_on_revision_no != seg.current_revision_no:
        base_rev = next((r for r in seg.revisions if r.revision_no == based_on_revision_no), None)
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
            attempted_target_text=cur_txt,
        )

    pending_tcs = [tc for tc in seg.tracked_changes if tc.status == "pending"]
    if not pending_tcs:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
            f"Segment #{seg.ordinal} has no pending tracked changes to {clean_decision}.",
            http_status=422,
        )

    now_ts = utcnow()
    new_rev_no = seg.current_revision_no + 1

    if clean_decision == "reject":
        working_text = seg.current_target_text
        # Apply rejections from right-to-left so earlier token offsets remain unaffected
        ordered_reverse = sorted(
            pending_tcs,
            key=lambda x: (x.current_token_start, x.current_token_end, x.change_order),
            reverse=True,
        )
        try:
            for tc in ordered_reverse:
                working_text, _delta = apply_reject_on_pending_span(
                    working_text,
                    current_token_start=tc.current_token_start,
                    current_token_end=tc.current_token_end,
                    before_text=tc.before_text,
                    after_text=tc.after_text,
                )
        except (ValueError, CatDomainError) as exc:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                f"Cannot reject tracked changes safely: {exc}",
                http_status=422,
            ) from exc

        for tc in pending_tcs:
            tc.status = "rejected"
            tc.resolved_revision_no = new_rev_no
            tc.resolved_by_id = actor.user_id
            tc.resolved_at = now_ts
            tc.resolution_note = note.strip()

        same_target = working_text == seg.current_target_text
        has_blocking, _warn, same_hash_segs = _recompute_segment_and_peer_qa(
            session,
            seg=seg,
            project=project,
            new_rev_no=new_rev_no,
            new_target_text=working_text,
            same_target=same_target,
        )
        if has_blocking and seg.status in {"confirmed", "reviewed"}:
            seg.status = "translated" if working_text.strip() else "draft"
    else:
        for tc in pending_tcs:
            tc.status = "accepted"
            tc.resolved_revision_no = new_rev_no
            tc.resolved_by_id = actor.user_id
            tc.resolved_at = now_ts
            tc.resolution_note = note.strip()

        has_blocking, _warn, same_hash_segs = _recompute_segment_and_peer_qa(
            session,
            seg=seg,
            project=project,
            new_rev_no=new_rev_no,
            new_target_text=seg.current_target_text,
            same_target=True,
        )

    rev_comment = note.strip() or (
        f"{'Accepted' if clean_decision == 'accept' else 'Rejected'} all {len(pending_tcs)} "
        f"tracked change(s)"
    )
    session.add(
        SegmentRevision(
            segment_id=seg.id,
            revision_no=new_rev_no,
            based_on_revision_no=based_on_revision_no,
            target_text=seg.current_target_text,
            target_plain=seg.current_target_plain,
            tag_snapshot_json=extract_tag_tokens_snapshot(seg.current_target_text),
            status=seg.status,
            origin="review_edit",
            author_id=actor.user_id,
            idempotency_key=f"tc-all:{clean_decision}:{seg.id}:r{new_rev_no}",
            comment=rev_comment,
        )
    )
    seg.lease_user_id = actor.user_id
    seg.lease_expires_at = now_ts + timedelta(seconds=settings.segment_lease_seconds)
    invalidate_document_approval_if_needed(
        session,
        sfv=sfv_row,
        document_id=doc_model.id,
        segment_ordinal=seg.ordinal,
        new_revision_no=new_rev_no,
        actor=actor,
        action_description=f"tracked changes {clean_decision}ed",
    )

    tm_updated = False
    if seg.status in {"confirmed", "reviewed"} and not has_blocking:
        tm_cascade = get_project_tm_cascade(session, project)
        for binding in tm_cascade:
            if binding.is_writable:
                entry = upsert_tm_entry_from_confirmed_segment(
                    session,
                    tm=binding.tm,
                    source_locale=project.source_locale,
                    target_locale=project.target_locale,
                    source_text=seg.source_text,
                    target_text=seg.current_target_text,
                    source_plain=seg.source_plain,
                    target_plain=seg.current_target_plain,
                    context_hash=seg.context_hash,
                    origin="review_edit",
                    provenance={"project_id": project.id, "segment_id": seg.id, "revision_no": new_rev_no},
                )
                if entry is not None:
                    tm_updated = True

    action_suffix = "accepted_all" if clean_decision == "accept" else "rejected_all"
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=project.id,
        actor_id=actor.user_id,
        action=f"tracked_change.{action_suffix}",
        entity_type="segment",
        entity_id=seg.id,
        summary=(
            f"Reviewer '{actor.display_name}' {'accepted' if clean_decision == 'accept' else 'rejected'} "
            f"all {len(pending_tcs)} tracked change(s) on segment #{seg.ordinal} (→ r{new_rev_no})."
        ),
        metadata={
            "ordinal": seg.ordinal,
            "decision": clean_decision,
            "resolved_count": len(pending_tcs),
            "revision_no": new_rev_no,
        },
    )

    session.commit()
    session.refresh(seg)
    return _build_segment_tracked_change_mutation_response(
        session,
        seg=seg,
        node=node,
        same_hash_segs=same_hash_segs,
        tm_updated=tm_updated,
    )


def _build_segment_tracked_change_mutation_response(
    session: Session,
    *,
    seg: Segment,
    node: DocumentNode,
    same_hash_segs: list[Segment],
    tm_updated: bool,
) -> dict[str, Any]:
    refreshed_tcs = session.scalars(
        select(SegmentTrackedChange)
        .where(SegmentTrackedChange.segment_id == seg.id)
        .order_by(
            SegmentTrackedChange.created_revision_no.asc(),
            SegmentTrackedChange.change_order.asc(),
        )
    ).all()
    users_map = _load_users_map(
        session,
        {uid for tc in refreshed_tcs for uid in (tc.author_id, tc.resolved_by_id) if uid},
    )
    names_by_id = {uid: u.display_name for uid, u in users_map.items()}
    serialized_tcs = [serialize_tracked_change_row(tc, names_by_id) for tc in refreshed_tcs]

    open_cmt_cnt = int(
        session.scalar(
            select(func.count(SegmentComment.id)).where(
                SegmentComment.segment_id == seg.id,
                SegmentComment.resolved.is_(False),
            )
        )
        or 0
    )
    seg_dto = serialize_segment_dto(
        seg,
        node.breadcrumb,
        node.story_kind,
        is_repetition=len(same_hash_segs) > 1,
        repetition_count=len(same_hash_segs),
        open_comments_count=open_cmt_cnt,
        last_origin="review_edit",
        tracked_changes=serialized_tcs,
    )
    return {
        "tm_updated": tm_updated,
        "segment": seg_dto,
        "tracked_changes": serialized_tcs,
        "pending_count": sum(1 for tc in refreshed_tcs if tc.status == "pending"),
    }


# ─────────────────────────────────────────────────────────────────────────────
# B. Segment & Document Revision History, AST Comparison & Non-Destructive Restore
# ─────────────────────────────────────────────────────────────────────────────


def list_segment_revisions(
    session: Session,
    *,
    segment_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    seg = session.scalar(
        select(Segment)
        .where(Segment.id == segment_id, Segment.organisation_id == actor.organisation_id)
        .options(
            selectinload(Segment.revisions),
            selectinload(Segment.tracked_changes),
        )
    )
    assert_segment_access(session, seg, actor)
    assert seg is not None

    users_map = _load_users_map(session, {r.author_id for r in seg.revisions if r.author_id})
    created_tc_by_rev: dict[int, int] = {}
    resolved_tc_by_rev: dict[int, int] = {}
    for tc in seg.tracked_changes:
        created_tc_by_rev[tc.created_revision_no] = created_tc_by_rev.get(tc.created_revision_no, 0) + 1
        if tc.resolved_revision_no is not None:
            resolved_tc_by_rev[tc.resolved_revision_no] = (
                resolved_tc_by_rev.get(tc.resolved_revision_no, 0) + 1
            )

    items = []
    for r in sorted(seg.revisions, key=lambda x: x.revision_no, reverse=True):
        author = users_map.get(r.author_id or "")
        items.append(
            {
                "id": r.id,
                "segment_id": seg.id,
                "segment_ordinal": seg.ordinal,
                "revision_no": r.revision_no,
                "based_on_revision_no": r.based_on_revision_no,
                "target_text": r.target_text,
                "target_plain": r.target_plain,
                "tag_snapshot": r.tag_snapshot_json or [],
                "status": r.status,
                "origin": r.origin,
                "author_id": r.author_id,
                "author_name": author.display_name if author else "System",
                "author_role": author.role if author else "system",
                "comment": r.comment or "",
                "created_tracked_changes_count": created_tc_by_rev.get(r.revision_no, 0),
                "resolved_tracked_changes_count": resolved_tc_by_rev.get(r.revision_no, 0),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )

    return {
        "segment_id": seg.id,
        "ordinal": seg.ordinal,
        "current_revision_no": seg.current_revision_no,
        "items": items,
    }


def compare_segment_revisions(
    session: Session,
    *,
    segment_id: str,
    from_revision_no: int,
    to_revision_no: int,
    actor: ActorContext,
) -> dict[str, Any]:
    seg = session.scalar(
        select(Segment)
        .where(Segment.id == segment_id, Segment.organisation_id == actor.organisation_id)
        .options(selectinload(Segment.revisions), selectinload(Segment.inline_tags))
    )
    assert_segment_access(session, seg, actor)
    assert seg is not None

    revs_by_no = {r.revision_no: r for r in seg.revisions}
    users_map = _load_users_map(session, {r.author_id for r in seg.revisions if r.author_id})

    def _resolve_rev_meta(rev_no: int) -> dict[str, Any]:
        if rev_no == 0:
            return {
                "revision_no": 0,
                "based_on_revision_no": None,
                "target_text": "",
                "target_plain": "",
                "status": "untranslated",
                "origin": "initial",
                "author_id": None,
                "author_name": "Source Baseline",
                "comment": "Initial untranslated state",
                "created_at": None,
            }
        rev = revs_by_no.get(rev_no)
        if rev is None:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Revision r{rev_no} not found on segment #{seg.ordinal}.",
                http_status=404,
            )
        author = users_map.get(rev.author_id or "")
        return {
            "revision_no": rev.revision_no,
            "based_on_revision_no": rev.based_on_revision_no,
            "target_text": rev.target_text,
            "target_plain": rev.target_plain,
            "status": rev.status,
            "origin": rev.origin,
            "author_id": rev.author_id,
            "author_name": author.display_name if author else "System",
            "comment": rev.comment or "",
            "created_at": rev.created_at.isoformat() if rev.created_at else None,
        }

    from_meta = _resolve_rev_meta(from_revision_no)
    to_meta = _resolve_rev_meta(to_revision_no)

    tag_specs = _inline_tags_to_specs(seg.inline_tags)
    tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
    diff_result = compute_ast_revision_diff(
        from_meta["target_text"],
        to_meta["target_text"],
        tag_lookup=tag_lookup,
    )

    return {
        "segment_id": seg.id,
        "ordinal": seg.ordinal,
        "source_text": seg.source_text,
        "source_plain": seg.source_plain,
        "from_revision": from_meta,
        "to_revision": to_meta,
        "identical": diff_result["identical"],
        "spans": diff_result["spans"],
        "summary": diff_result["summary"],
    }


def restore_segment_revision(
    session: Session,
    *,
    segment_id: str,
    target_revision_no: int,
    based_on_revision_no: int,
    reason: str = "",
    idempotency_key: str | None = None,
    actor: ActorContext,
    settings: Settings,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Restore an earlier segment revision strictly by creating a new audited revision."""
    ensure_sqlite_immediate_write_tx(session)
    if not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    stmt = (
        select(Segment)
        .where(Segment.id == segment_id, Segment.organisation_id == actor.organisation_id)
        .execution_options(populate_existing=True)
        .options(selectinload(Segment.revisions))
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    with session.no_autoflush:
        seg = session.scalar(stmt)
    assert_segment_access(session, seg, actor, rollback_on_error=True)
    assert seg is not None

    if target_revision_no == 0:
        restored_target_text = ""
        restored_status = "untranslated"
    else:
        target_rev = next((r for r in seg.revisions if r.revision_no == target_revision_no), None)
        if target_rev is None:
            session.rollback()
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Revision r{target_revision_no} not found on segment #{seg.ordinal}.",
                http_status=404,
            )
        restored_target_text = target_rev.target_text
        restored_status = target_rev.status

    if not restored_target_text.strip():
        requested_status = "untranslated" if restored_status == "untranslated" else "draft"
    elif restored_status in {"reviewed", "locked"} and actor.role not in REVIEW_CAPABLE_ROLES:
        requested_status = "confirmed"
    else:
        requested_status = restored_status if restored_status != "locked" else "reviewed"

    clean_reason = reason.strip()
    audit_comment = f"Restored from revision r{target_revision_no}" + (
        f": {clean_reason}" if clean_reason else ""
    )
    idem = (idempotency_key or "").strip() or f"restore:{seg.id}:from-r{target_revision_no}:{uuid.uuid4().hex[:12]}"

    try:
        result = save_segment_target(
            session,
            segment_id=seg.id,
            target_text=restored_target_text,
            requested_status=requested_status,
            based_on_revision_no=based_on_revision_no,
            idempotency_key=idem,
            origin="review_edit" if actor.role in REVIEW_CAPABLE_ROLES else "human",
            comment=audit_comment,
            propagate_repetitions=False,
            track_changes=False,
            actor=actor,
            settings=settings,
            commit=False,
        )

        if not result.get("idempotent_replay"):
            new_rev_no = int(result["segment"]["current_revision_no"])
            record_audit_event(
                session,
                organisation_id=actor.organisation_id,
                project_id=seg.project_id,
                actor_id=actor.user_id,
                action="segment.revision_restored",
                entity_type="segment",
                entity_id=seg.id,
                summary=(
                    f"'{actor.display_name}' restored segment #{seg.ordinal} from r{target_revision_no} "
                    f"as new audited revision r{new_rev_no}."
                ),
                metadata={
                    "ordinal": seg.ordinal,
                    "restored_from_revision_no": target_revision_no,
                    "new_revision_no": new_rev_no,
                    "reason": clean_reason,
                },
            )
        session.commit()
    except Exception:
        session.rollback()
        raise

    result["restored_from_revision_no"] = target_revision_no
    return result


def list_document_revisions(
    session: Session,
    *,
    document_id: str,
    segment_ordinal: int | None = None,
    origin_filter: str | None = None,
    limit: int = 100,
    offset: int = 0,
    actor: ActorContext,
) -> dict[str, Any]:
    doc, sfv = resolve_document_and_version(session, document_id, actor)

    stmt = (
        select(SegmentRevision, Segment.ordinal, Segment.source_plain)
        .join(Segment, Segment.id == SegmentRevision.segment_id)
        .where(Segment.document_id == doc.id)
    )
    if segment_ordinal is not None:
        stmt = stmt.where(Segment.ordinal == segment_ordinal)
    if origin_filter and origin_filter != "all":
        stmt = stmt.where(SegmentRevision.origin == origin_filter)

    total_count = int(
        session.scalar(stmt.with_only_columns(func.count(SegmentRevision.id)).order_by(None)) or 0
    )

    rows = session.execute(
        stmt.order_by(SegmentRevision.created_at.desc(), SegmentRevision.revision_no.desc())
        .offset(max(0, offset))
        .limit(min(max(1, limit), 500))
    ).all()

    decisions = session.scalars(
        select(DocumentReviewDecision)
        .where(DocumentReviewDecision.document_id == doc.id)
        .order_by(DocumentReviewDecision.created_at.desc())
        .limit(25)
    ).all()

    users_map = _load_users_map(
        session,
        {r.author_id for r, _, _ in rows if r.author_id}
        | {d.reviewer_id for d in decisions if d.reviewer_id},
    )

    items = []
    for rev, ord_no, src_plain in rows:
        author = users_map.get(rev.author_id or "")
        items.append(
            {
                "id": rev.id,
                "segment_id": rev.segment_id,
                "segment_ordinal": int(ord_no),
                "source_plain": src_plain,
                "revision_no": rev.revision_no,
                "based_on_revision_no": rev.based_on_revision_no,
                "target_text": rev.target_text,
                "target_plain": rev.target_plain,
                "status": rev.status,
                "origin": rev.origin,
                "author_id": rev.author_id,
                "author_name": author.display_name if author else "System",
                "author_role": author.role if author else "system",
                "comment": rev.comment or "",
                "created_at": rev.created_at.isoformat() if rev.created_at else None,
            }
        )

    decision_items = []
    for dec in decisions:
        rv = users_map.get(dec.reviewer_id or "")
        decision_items.append(
            {
                "id": dec.id,
                "decision": dec.decision,
                "from_workflow_status": dec.from_workflow_status,
                "to_workflow_status": dec.to_workflow_status,
                "reviewer_id": dec.reviewer_id,
                "reviewer_name": rv.display_name if rv else "System",
                "reason": dec.reason,
                "blocking_qa_count": dec.blocking_qa_count,
                "overridden_qa_count": dec.overridden_qa_count,
                "pending_tracked_changes_count": dec.pending_tracked_changes_count,
                "reviewed_segments": dec.reviewed_segments,
                "total_segments": dec.total_segments,
                "created_at": dec.created_at.isoformat() if dec.created_at else None,
            }
        )

    return {
        "document_id": doc.id,
        "filename": sfv.logical_filename,
        "version_number": sfv.version_number,
        "workflow_status": sfv.workflow_status,
        "total_revisions": total_count,
        "offset": offset,
        "limit": limit,
        "items": items,
        "review_decisions": decision_items,
    }


def compare_document_translation_vs_review(
    session: Session,
    *,
    document_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    """Compare pre-review translator baseline against current reviewed state across all segments."""
    doc, sfv = resolve_document_and_version(session, document_id, actor)
    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .options(selectinload(Segment.revisions), selectinload(Segment.inline_tags))
        .order_by(Segment.ordinal.asc())
    ).all()

    users_map = _load_users_map(
        session,
        {r.author_id for s in segments for r in s.revisions if r.author_id},
    )

    changed_segments: list[dict[str, Any]] = []
    for seg in segments:
        if not seg.revisions:
            continue
        sorted_revs = sorted(seg.revisions, key=lambda x: x.revision_no)
        pre_review_revs = [r for r in sorted_revs if r.origin != "review_edit"]
        baseline_rev = pre_review_revs[-1] if pre_review_revs else None
        latest_rev = sorted_revs[-1]

        before_text = baseline_rev.target_text if baseline_rev else ""
        after_text = latest_rev.target_text
        if before_text == after_text:
            continue

        tag_specs = _inline_tags_to_specs(seg.inline_tags)
        tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
        diff_res = compute_ast_revision_diff(before_text, after_text, tag_lookup=tag_lookup)
        base_author = users_map.get(baseline_rev.author_id or "") if baseline_rev else None
        cur_author = users_map.get(latest_rev.author_id or "")

        changed_segments.append(
            {
                "segment_id": seg.id,
                "ordinal": seg.ordinal,
                "source_plain": seg.source_plain,
                "from_revision_no": baseline_rev.revision_no if baseline_rev else 0,
                "from_author_name": base_author.display_name if base_author else "Baseline",
                "to_revision_no": latest_rev.revision_no,
                "to_author_name": cur_author.display_name if cur_author else "System",
                "spans": diff_res["spans"],
                "summary": diff_res["summary"],
            }
        )

    return {
        "document_id": doc.id,
        "filename": sfv.logical_filename,
        "changed_segments_count": len(changed_segments),
        "total_segments": len(segments),
        "items": changed_segments,
    }


# ─────────────────────────────────────────────────────────────────────────────
# D. Threaded Segment Comments, Resolution/Reopening & Internal @Mentions
# ─────────────────────────────────────────────────────────────────────────────

_EMAIL_OR_HANDLE_MENTION_RE = re.compile(r"@([A-Za-z0-9._%+\-]+(?:@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})?)")


def resolve_mentioned_org_users(
    session: Session,
    *,
    organisation_id: str,
    body: str,
    explicit_user_ids: list[str] | None = None,
) -> list[User]:
    """Resolve @mentions in `body` + `explicit_user_ids` strictly within `organisation_id`."""
    org_users = session.scalars(
        select(User).where(
            User.organisation_id == organisation_id,
            User.is_active.is_(True),
        )
    ).all()
    if not org_users:
        return []

    matched_by_id: dict[str, User] = {}
    if explicit_user_ids:
        valid_explicit = set(explicit_user_ids)
        for u in org_users:
            if u.id in valid_explicit:
                matched_by_id[u.id] = u

    lower_body = body.lower()
    tokens = {m.group(1).lower() for m in _EMAIL_OR_HANDLE_MENTION_RE.finditer(body)}

    for u in org_users:
        email_lower = u.email.lower()
        local_part = email_lower.split("@", 1)[0]
        disp_lower = u.display_name.strip().lower()
        disp_slug = re.sub(r"\s+", ".", disp_lower)
        disp_underscore = re.sub(r"\s+", "_", disp_lower)

        if (
            email_lower in tokens
            or local_part in tokens
            or disp_slug in tokens
            or disp_underscore in tokens
            or (disp_lower and f"@{disp_lower}" in lower_body)
        ):
            matched_by_id[u.id] = u

    return list(matched_by_id.values())


def serialize_comment_row(
    c: SegmentComment,
    users_map: dict[str, User],
    *,
    segment_ordinal: int | None = None,
) -> dict[str, Any]:
    author = users_map.get(c.author_id or "")
    resolver = users_map.get(c.resolved_by or "")
    reopener = users_map.get(c.reopened_by or "")
    mentioned_ids = list(c.mentioned_user_ids_json or [])
    mentions = [
        {
            "user_id": uid,
            "display_name": users_map[uid].display_name,
            "role": users_map[uid].role,
        }
        for uid in mentioned_ids
        if uid in users_map
    ]
    payload: dict[str, Any] = {
        "id": c.id,
        "segment_id": c.segment_id,
        "parent_comment_id": c.parent_comment_id,
        "comment_kind": c.comment_kind,
        "body": c.body,
        "author_id": c.author_id,
        "author_name": author.display_name if author else "System",
        "author_role": author.role if author else "system",
        "mentions": mentions,
        "resolved": c.resolved,
        "resolved_by": c.resolved_by,
        "resolved_by_name": resolver.display_name if resolver else None,
        "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
        "reopened_by": c.reopened_by,
        "reopened_by_name": reopener.display_name if reopener else None,
        "reopened_at": c.reopened_at.isoformat() if c.reopened_at else None,
        "reopened_count": 1 if c.reopened_at else 0,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }
    if segment_ordinal is not None:
        payload["segment_ordinal"] = segment_ordinal
    return payload


def list_threaded_segment_comments(
    session: Session,
    *,
    segment_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    seg = session.get(Segment, segment_id)
    assert_segment_access(session, seg, actor)
    assert seg is not None
    rows = session.scalars(
        select(SegmentComment)
        .where(SegmentComment.segment_id == seg.id)
        .order_by(SegmentComment.created_at.asc())
    ).all()
    uids: set[str] = set()
    for c in rows:
        for uid in (c.author_id, c.resolved_by, c.reopened_by):
            if uid:
                uids.add(uid)
        for m_uid in c.mentioned_user_ids_json or []:
            uids.add(str(m_uid))
    users_map = _load_users_map(session, uids)

    flat_items = [serialize_comment_row(c, users_map, segment_ordinal=seg.ordinal) for c in rows]
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    for item in flat_items:
        by_parent.setdefault(item["parent_comment_id"], []).append(item)

    threads = []
    for root in by_parent.get(None, []):
        threads.append(
            {
                **root,
                "replies": by_parent.get(root["id"], []),
            }
        )

    return {
        "segment_id": seg.id,
        "ordinal": seg.ordinal,
        "open_count": sum(1 for c in rows if not c.resolved),
        "items": flat_items,
        "threads": threads,
    }


def list_document_comments(
    session: Session,
    *,
    document_id: str,
    unresolved_only: bool = False,
    actor: ActorContext,
) -> dict[str, Any]:
    doc, _sfv = resolve_document_and_version(session, document_id, actor)
    stmt = (
        select(SegmentComment, Segment.ordinal)
        .join(Segment, Segment.id == SegmentComment.segment_id)
        .where(SegmentComment.document_id == doc.id)
        .order_by(Segment.ordinal.asc(), SegmentComment.created_at.asc())
    )
    if unresolved_only:
        stmt = stmt.where(SegmentComment.resolved.is_(False))

    rows = session.execute(stmt).all()
    uids: set[str] = set()
    for c, _ in rows:
        for uid in (c.author_id, c.resolved_by, c.reopened_by):
            if uid:
                uids.add(uid)
        for m_uid in c.mentioned_user_ids_json or []:
            uids.add(str(m_uid))
    users_map = _load_users_map(session, uids)

    items = [serialize_comment_row(c, users_map, segment_ordinal=int(ord_no)) for c, ord_no in rows]
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    items_by_id = {item["id"]: item for item in items}
    for item in items:
        pid = item["parent_comment_id"]
        if pid and pid in items_by_id:
            by_parent.setdefault(pid, []).append(item)
        else:
            by_parent.setdefault(None, []).append(item)
    threads = [
        {**root, "replies": by_parent.get(root["id"], [])}
        for root in by_parent.get(None, [])
    ]
    return {
        "document_id": doc.id,
        "open_count": sum(1 for c, _ in rows if not c.resolved),
        "items": items,
        "threads": threads,
    }


def create_threaded_segment_comment(
    session: Session,
    *,
    segment_id: str,
    body: str,
    comment_kind: str = "comment",
    parent_comment_id: str | None = None,
    mentioned_user_ids: list[str] | None = None,
    actor: ActorContext,
    settings: Settings | None = None,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    kind = comment_kind.strip()
    is_return_governance = kind == "return_for_correction"
    if is_return_governance:
        ensure_sqlite_immediate_write_tx(session)
        if settings is not None and not _actor_revalidated:
            actor = revalidate_live_actor(session, actor, settings)

    try:
        valid_kinds = {"comment", "issue", "review_feedback", "return_for_correction"}
        if kind not in valid_kinds:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                f"Unsupported comment kind '{kind}'.",
            )
        clean_body = body.strip()
        if not clean_body:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "Comment body cannot be empty.",
                http_status=422,
            )

        seg_stmt = select(Segment).where(Segment.id == segment_id)
        if is_return_governance:
            seg_stmt = seg_stmt.execution_options(populate_existing=True)
            if session.get_bind().dialect.name == "postgresql":
                seg_stmt = seg_stmt.with_for_update()
        with session.no_autoflush:
            seg = session.scalar(seg_stmt)

        doc, sfv, proj = assert_segment_access(
            session,
            seg,
            actor,
            rollback_on_error=is_return_governance,
        )
        assert seg is not None

        if is_return_governance:
            _require_review_role(actor, "return segment for correction")
            assert_segment_access(
                session,
                seg,
                actor,
                require_reviewer_assignment=True,
                rollback_on_error=True,
            )
            assert_document_mutable_for_edit(
                session,
                sfv,
                document_id=doc.id,
                rollback_on_error=True,
            )
    except Exception:
        if is_return_governance:
            session.rollback()
        raise

    parent_row: SegmentComment | None = None
    if parent_comment_id:
        parent_row = session.get(SegmentComment, parent_comment_id)
        if (
            parent_row is None
            or parent_row.organisation_id != actor.organisation_id
            or parent_row.segment_id != seg.id
        ):
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "Parent comment not found on this segment.",
                http_status=404,
            )

    raw_mentioned_users = resolve_mentioned_org_users(
        session,
        organisation_id=actor.organisation_id,
        body=clean_body,
        explicit_user_ids=mentioned_user_ids,
    )
    mentioned_users = [
        mu
        for mu in raw_mentioned_users
        if is_sfv_accessible_to_actor(
            sfv,
            proj,
            ActorContext(
                user_id=mu.id,
                organisation_id=mu.organisation_id,
                email=mu.email,
                display_name=mu.display_name,
                role=mu.role,
                auth_method="internal",
            ),
        )
    ]
    resolved_mention_ids = [u.id for u in mentioned_users]

    row = SegmentComment(
        organisation_id=actor.organisation_id,
        project_id=seg.project_id,
        document_id=seg.document_id,
        segment_id=seg.id,
        parent_comment_id=parent_row.id if parent_row else None,
        author_id=actor.user_id,
        comment_kind=kind,
        body=clean_body,
        mentioned_user_ids_json=resolved_mention_ids,
        resolved=False,
    )
    session.add(row)

    notified_user_ids: set[str] = {actor.user_id}

    if kind == "return_for_correction":
        next_rev = seg.current_revision_no + 1
        seg.current_revision_no = next_rev
        seg.status = "draft"
        seg.updated_at = utcnow()
        session.add(
            SegmentRevision(
                segment_id=seg.id,
                revision_no=next_rev,
                based_on_revision_no=next_rev - 1,
                target_text=seg.current_target_text,
                target_plain=seg.current_target_plain,
                tag_snapshot_json=extract_tag_tokens_snapshot(seg.current_target_text),
                status="draft",
                origin="review_edit",
                author_id=actor.user_id,
                idempotency_key=f"return:{row.id}",
                comment=f"Returned for correction: {clean_body[:140]}",
            )
        )
        invalidate_document_approval_if_needed(
            session,
            sfv=sfv,
            document_id=doc.id,
            segment_ordinal=seg.ordinal,
            new_revision_no=next_rev,
            actor=actor,
            action_description="returned for correction",
        )
        if sfv and sfv.assigned_translator_id and sfv.assigned_translator_id not in notified_user_ids:
            emit_org_notification(
                session,
                organisation_id=actor.organisation_id,
                recipient_user_id=sfv.assigned_translator_id,
                kind="segment_returned",
                title=f"Segment #{seg.ordinal} returned in {sfv.logical_filename}",
                body=clean_body[:240],
                link_path=f"/projects/{seg.project_id}/documents/{seg.document_id}/editor?seg={seg.ordinal}",
            )
            notified_user_ids.add(sfv.assigned_translator_id)

    # Notify mentioned organisation colleagues who hold document access
    doc_label = sfv.logical_filename if sfv else "document"
    for mu in mentioned_users:
        if mu.id in notified_user_ids:
            continue
        emit_org_notification(
            session,
            organisation_id=actor.organisation_id,
            recipient_user_id=mu.id,
            kind="mention",
            title=f"{actor.display_name} mentioned you on Seg #{seg.ordinal} ({doc_label})",
            body=clean_body[:240],
            link_path=f"/projects/{seg.project_id}/documents/{seg.document_id}/editor?seg={seg.ordinal}",
        )
        notified_user_ids.add(mu.id)

    # Notify parent comment author on threaded replies
    if (
        parent_row is not None
        and parent_row.author_id
        and parent_row.author_id not in notified_user_ids
    ):
        emit_org_notification(
            session,
            organisation_id=actor.organisation_id,
            recipient_user_id=parent_row.author_id,
            kind="comment_reply",
            title=f"{actor.display_name} replied on Seg #{seg.ordinal} ({doc_label})",
            body=clean_body[:240],
            link_path=f"/projects/{seg.project_id}/documents/{seg.document_id}/editor?seg={seg.ordinal}",
        )
        notified_user_ids.add(parent_row.author_id)

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=seg.project_id,
        actor_id=actor.user_id,
        action="segment.comment_replied" if parent_row else "segment.comment_added",
        entity_type="segment",
        entity_id=seg.id,
        summary=f"Comment ({kind}) added on segment #{seg.ordinal}.",
        metadata={
            "comment_id": row.id,
            "parent_comment_id": parent_row.id if parent_row else None,
            "mentions_count": len(resolved_mention_ids),
        },
    )
    session.commit()
    session.refresh(row)

    users_map = _load_users_map(
        session,
        {actor.user_id, *resolved_mention_ids},
    )
    serialized = serialize_comment_row(row, users_map, segment_ordinal=seg.ordinal)
    serialized["segment_status"] = seg.status
    serialized["current_revision_no"] = seg.current_revision_no
    return serialized


def toggle_segment_comment_resolution(
    session: Session,
    *,
    comment_id: str,
    resolved: bool,
    cascade_replies: bool = True,
    actor: ActorContext,
) -> dict[str, Any]:
    row = session.get(SegmentComment, comment_id)
    if row is None or row.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Comment not found.",
            http_status=404,
        )
    seg = session.get(Segment, row.segment_id)
    assert_segment_access(session, seg, actor)

    now_ts = utcnow()
    if resolved:
        row.resolved = True
        row.resolved_by = actor.user_id
        row.resolved_at = now_ts
    else:
        row.resolved = False
        row.resolved_by = None
        row.resolved_at = None
        row.reopened_by = actor.user_id
        row.reopened_at = now_ts

    if cascade_replies and row.parent_comment_id is None:
        replies = session.scalars(
            select(SegmentComment).where(SegmentComment.parent_comment_id == row.id)
        ).all()
        for rep in replies:
            rep.resolved = resolved
            if resolved:
                rep.resolved_by = actor.user_id
                rep.resolved_at = now_ts
            else:
                rep.resolved_by = None
                rep.resolved_at = None
                rep.reopened_by = actor.user_id
                rep.reopened_at = now_ts

    if not resolved and row.author_id and row.author_id != actor.user_id and seg is not None:
        emit_org_notification(
            session,
            organisation_id=actor.organisation_id,
            recipient_user_id=row.author_id,
            kind="comment_reopened",
            title=f"Discussion reopened on Seg #{seg.ordinal}",
            body=row.body[:200],
            link_path=f"/projects/{row.project_id}/documents/{row.document_id}/editor?seg={seg.ordinal}",
        )

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=row.project_id,
        actor_id=actor.user_id,
        action="segment.comment_resolved" if resolved else "segment.comment_reopened",
        entity_type="segment_comment",
        entity_id=row.id,
        summary=(
            f"{'Resolved' if resolved else 'Reopened'} comment thread on segment "
            f"#{seg.ordinal if seg else ''}."
        ),
    )
    session.commit()
    session.refresh(row)

    uids = {uid for uid in (row.author_id, row.resolved_by, row.reopened_by) if uid}
    users_map = _load_users_map(session, uids)
    return serialize_comment_row(row, users_map, segment_ordinal=seg.ordinal if seg else None)


# ─────────────────────────────────────────────────────────────────────────────
# E. Approval & Revision Governance + Separation of Duties + Reviewer Queue
# ─────────────────────────────────────────────────────────────────────────────


def enforce_separation_of_duties(
    session: Session,
    *,
    doc: DocumentModel,
    sfv: SourceFileVersion,
    actor: ActorContext,
    segment: Segment | None = None,
) -> None:
    """Enforce ISO 17100 role separation: prevent users from approving their own translation work."""
    _require_review_role(actor, "approve translation work")

    if sfv.assigned_translator_id and sfv.assigned_translator_id == actor.user_id:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Separation of duties violation: the assigned translator cannot approve their own assigned document.",
            http_status=403,
            recovery_hint="Assign an independent reviewer or project manager to review and approve this document.",
        )

    if actor.role in {"reviewer", "pm"}:
        if segment is not None:
            human_revs = session.scalars(
                select(SegmentRevision)
                .where(
                    SegmentRevision.segment_id == segment.id,
                    SegmentRevision.origin == "human",
                    SegmentRevision.author_id.is_not(None),
                )
                .order_by(SegmentRevision.revision_no.desc())
            ).all()
            if human_revs and human_revs[0].author_id == actor.user_id:
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    f"Separation of duties violation: you cannot approve segment #{segment.ordinal} because you authored its translation.",
                    http_status=403,
                    recovery_hint="Request an independent reviewer to verify and approve this segment.",
                )
        else:
            human_authors = {
                str(aid)
                for aid in session.scalars(
                    select(SegmentRevision.author_id)
                    .join(Segment, Segment.id == SegmentRevision.segment_id)
                    .where(
                        Segment.document_id == doc.id,
                        SegmentRevision.origin == "human",
                        SegmentRevision.author_id.is_not(None),
                    )
                    .distinct()
                ).all()
                if aid
            }
            if human_authors and human_authors == {actor.user_id}:
                raise CatDomainError(
                    DiagnosticErrorCode.AUTHORIZATION_DENIED,
                    "Separation of duties violation: you cannot approve a document whose primary translation you authored yourself.",
                    http_status=403,
                    recovery_hint="Have another reviewer, PM, or administrator review and approve this document.",
                )


def validate_document_approval_gates(
    session: Session,
    *,
    doc: DocumentModel,
    sfv: SourceFileVersion,
    actor: ActorContext,
) -> dict[str, int]:
    """Verify separation of duties, blocking QA (honoring audited overrides), and pending tracked changes."""
    enforce_separation_of_duties(session, doc=doc, sfv=sfv, actor=actor, segment=None)

    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .options(selectinload(Segment.qa_findings))
        .order_by(Segment.ordinal.asc())
    ).all()

    total_segments = len(segments)
    translated_or_confirmed = sum(
        1 for s in segments if s.current_target_plain.strip() or s.status in {"confirmed", "reviewed", "locked"}
    )
    if total_segments > 0 and translated_or_confirmed == 0:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
            "Cannot approve an untranslated document with zero translated segments.",
            http_status=422,
            recovery_hint="Complete translation and QA verification before approving.",
        )

    blocking_segs: list[Segment] = []
    overridden_errors_count = 0
    for s in segments:
        active_findings = [f for f in s.qa_findings if f.revision_no == s.current_revision_no]
        unoverridden_err = [f for f in active_findings if f.severity == "error" and not f.overridden]
        overridden_err = [f for f in active_findings if f.severity == "error" and f.overridden]
        overridden_errors_count += len(overridden_err)
        if s.has_blocking_qa or unoverridden_err:
            blocking_segs.append(s)

    if blocking_segs:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
            f"Cannot mark document 'approved' while {len(blocking_segs)} segment(s) have unresolved blocking QA errors.",
            http_status=422,
            recovery_hint="Resolve blocking QA errors (or apply audited overrides on policy rules) before approving.",
            diagnostics={
                "blocking_count": len(blocking_segs),
                "blocking_ordinals": [s.ordinal for s in blocking_segs[:25]],
            },
        )

    pending_tcs = session.execute(
        select(SegmentTrackedChange.id, Segment.ordinal)
        .join(Segment, Segment.id == SegmentTrackedChange.segment_id)
        .where(
            SegmentTrackedChange.document_id == doc.id,
            SegmentTrackedChange.status == "pending",
        )
        .order_by(Segment.ordinal.asc())
    ).all()
    if pending_tcs:
        pending_ordinals = sorted({int(ord_no) for _, ord_no in pending_tcs})
        raise CatDomainError(
            DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
            (
                f"Cannot approve document while {len(pending_tcs)} proposed tracked change(s) "
                f"across {len(pending_ordinals)} segment(s) remain pending."
            ),
            http_status=422,
            recovery_hint="Accept or reject all pending tracked changes before approving the document.",
            diagnostics={
                "pending_tracked_changes_count": len(pending_tcs),
                "pending_segment_ordinals": pending_ordinals[:25],
            },
        )

    reviewed_segs = sum(1 for s in segments if s.status in {"reviewed", "locked"})
    return {
        "total_segments": total_segments,
        "reviewed_segments": reviewed_segs,
        "blocking_qa_count": 0,
        "overridden_qa_count": overridden_errors_count,
        "pending_tracked_changes_count": 0,
    }


def submit_document_review_decision(
    session: Session,
    *,
    document_id: str,
    decision: str,
    reason: str = "",
    mark_confirmed_as_reviewed: bool = False,
    actor: ActorContext,
) -> dict[str, Any]:
    """Record an audited document-level approval, rejection, or return-for-revision decision."""
    doc, sfv = resolve_document_and_version(session, document_id, actor)
    proj = session.get(Project, sfv.project_id)
    assert proj is not None

    clean_decision = decision.strip().lower()
    if clean_decision == "changes_requested":
        clean_decision = "returned_for_revision"
    if clean_decision not in {"approved", "rejected", "returned_for_revision"}:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            f"Unsupported review decision '{decision}'. Expected 'approved', 'rejected', or 'returned_for_revision'.",
            http_status=400,
        )

    _require_review_role(actor, f"record review decision '{clean_decision}'")
    assert_document_mutable_for_edit(session, sfv, document_id=doc.id)
    clean_reason = reason.strip()

    if clean_decision in {"rejected", "returned_for_revision"} and len(clean_reason) < 3:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "A clear revision reason (at least 3 characters) is required when returning or rejecting a document.",
            http_status=422,
        )

    prev_wf = sfv.workflow_status
    now_ts = utcnow()

    if clean_decision == "approved":
        gate_stats = validate_document_approval_gates(session, doc=doc, sfv=sfv, actor=actor)
        if not is_sfv_accessible_to_actor(sfv, proj, actor, require_reviewer_assignment=True):
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "You are not assigned as the reviewer for this document.",
                http_status=403,
            )
        target_wf = "approved"
        if mark_confirmed_as_reviewed:
            confirmed_segs = session.scalars(
                select(Segment).where(
                    Segment.document_id == doc.id,
                    Segment.status == "confirmed",
                    Segment.has_blocking_qa.is_(False),
                )
            ).all()
            for cseg in confirmed_segs:
                nrev = cseg.current_revision_no + 1
                cseg.current_revision_no = nrev
                cseg.status = "reviewed"
                cseg.updated_at = now_ts
                session.add(
                    SegmentRevision(
                        segment_id=cseg.id,
                        revision_no=nrev,
                        based_on_revision_no=nrev - 1,
                        target_text=cseg.current_target_text,
                        target_plain=cseg.current_target_plain,
                        tag_snapshot_json=extract_tag_tokens_snapshot(cseg.current_target_text),
                        status="reviewed",
                        origin="review_edit",
                        author_id=actor.user_id,
                        idempotency_key=f"doc-approve:{doc.id}:{cseg.id}:r{nrev}",
                        comment=clean_reason or "Approved during document sign-off",
                    )
                )
            gate_stats["reviewed_segments"] += len(confirmed_segs)
    else:
        if not is_sfv_accessible_to_actor(sfv, proj, actor, require_reviewer_assignment=True):
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "You are not assigned as the reviewer for this document.",
                http_status=403,
            )
        target_wf = "in_translation"
        total_segs = int(
            session.scalar(select(func.count(Segment.id)).where(Segment.document_id == doc.id)) or 0
        )
        reviewed_segs = int(
            session.scalar(
                select(func.count(Segment.id)).where(
                    Segment.document_id == doc.id,
                    Segment.status.in_(("reviewed", "locked")),
                )
            )
            or 0
        )
        blocking_cnt = int(
            session.scalar(
                select(func.count(Segment.id)).where(
                    Segment.document_id == doc.id,
                    Segment.has_blocking_qa.is_(True),
                )
            )
            or 0
        )
        pending_tc_cnt = int(
            session.scalar(
                select(func.count(SegmentTrackedChange.id)).where(
                    SegmentTrackedChange.document_id == doc.id,
                    SegmentTrackedChange.status == "pending",
                )
            )
            or 0
        )
        gate_stats = {
            "total_segments": total_segs,
            "reviewed_segments": reviewed_segs,
            "blocking_qa_count": blocking_cnt,
            "overridden_qa_count": 0,
            "pending_tracked_changes_count": pending_tc_cnt,
        }

    sfv.workflow_status = target_wf
    sfv.updated_at = now_ts
    proj.updated_at = now_ts

    approved_rev_no = 0
    approved_digest = ""
    if clean_decision == "approved":
        session.flush()
        approved_digest, _snap = compute_document_content_sha256(session, doc.id)
        approved_rev_no = int(sfv.approved_revision_no or 0) + 1

    dec_row = DocumentReviewDecision(
        organisation_id=actor.organisation_id,
        project_id=proj.id,
        document_id=doc.id,
        source_file_version_id=sfv.id,
        decision=clean_decision,
        from_workflow_status=prev_wf,
        to_workflow_status=target_wf,
        reviewer_id=actor.user_id,
        reason=clean_reason,
        blocking_qa_count=gate_stats["blocking_qa_count"],
        overridden_qa_count=gate_stats["overridden_qa_count"],
        pending_tracked_changes_count=gate_stats["pending_tracked_changes_count"],
        total_segments=gate_stats["total_segments"],
        reviewed_segments=gate_stats["reviewed_segments"],
        approved_revision_no=approved_rev_no,
        content_sha256=approved_digest,
        created_at=now_ts,
    )
    session.add(dec_row)
    session.flush()

    if clean_decision == "approved":
        sfv.approved_decision_id = dec_row.id
        sfv.approved_revision_no = approved_rev_no
        sfv.approved_content_sha256 = approved_digest
        sfv.approved_by_id = actor.user_id
        sfv.approved_at = now_ts
    else:
        sfv.approved_decision_id = None
        sfv.approved_content_sha256 = ""

    session.add(
        DeliveryLifecycleEvent(
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            package_id=None,
            document_id=doc.id,
            source_file_version_id=sfv.id,
            event_type=(
                "document.approved_revision"
                if clean_decision == "approved"
                else f"document.review_{clean_decision}"
            ),
            from_state=prev_wf,
            to_state=target_wf,
            actor_id=actor.user_id,
            actor_name=actor.display_name,
            actor_role=actor.role,
            client_visible=False,
            summary=(
                f"Approved revision r{approved_rev_no} of '{sfv.logical_filename}' v{sfv.version_number}."
                if clean_decision == "approved"
                else f"Review decision '{clean_decision}' on '{sfv.logical_filename}' v{sfv.version_number}."
            ),
            metadata_json={
                "decision_id": dec_row.id,
                "approved_revision_no": approved_rev_no,
                "content_sha256": approved_digest,
            },
            created_at=now_ts,
        )
    )

    if sfv.assigned_translator_id and sfv.assigned_translator_id != actor.user_id:
        if clean_decision == "approved":
            emit_org_notification(
                session,
                organisation_id=actor.organisation_id,
                recipient_user_id=sfv.assigned_translator_id,
                kind="approved",
                title=f"Approved: {sfv.logical_filename}",
                body=clean_reason or f"Reviewer {actor.display_name} approved '{sfv.logical_filename}'.",
                link_path=f"/projects/{proj.id}/documents/{doc.id}/editor",
            )
        else:
            label = "Rejected" if clean_decision == "rejected" else "Returned for Revision"
            emit_org_notification(
                session,
                organisation_id=actor.organisation_id,
                recipient_user_id=sfv.assigned_translator_id,
                kind="returned",
                title=f"{label}: {sfv.logical_filename}",
                body=clean_reason,
                link_path=f"/projects/{proj.id}/documents/{doc.id}/editor",
            )

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=proj.id,
        actor_id=actor.user_id,
        action=f"document.review_{clean_decision}",
        entity_type="document",
        entity_id=doc.id,
        summary=(
            f"Reviewer '{actor.display_name}' recorded '{clean_decision}' on '{sfv.logical_filename}' "
            f"v{sfv.version_number} ({prev_wf} → {target_wf})."
        ),
        metadata={
            "decision_id": dec_row.id,
            "decision": clean_decision,
            "from": prev_wf,
            "to": target_wf,
            "reason": clean_reason,
            **gate_stats,
        },
    )
    session.commit()
    session.refresh(dec_row)

    doc_details = get_document_details(session, doc.id, actor)
    return {
        "decision": {
            "id": dec_row.id,
            "decision": dec_row.decision,
            "from_workflow_status": dec_row.from_workflow_status,
            "to_workflow_status": dec_row.to_workflow_status,
            "reviewer_id": actor.user_id,
            "reviewer_name": actor.display_name,
            "reason": dec_row.reason,
            "overridden_qa_count": dec_row.overridden_qa_count,
            "reviewed_segments": dec_row.reviewed_segments,
            "total_segments": dec_row.total_segments,
            "approved_revision_no": dec_row.approved_revision_no,
            "content_sha256": dec_row.content_sha256,
            "created_at": dec_row.created_at.isoformat(),
        },
        "document": doc_details,
    }


def list_document_review_decisions(
    session: Session,
    *,
    document_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    doc, _sfv = resolve_document_and_version(session, document_id, actor)
    rows = session.scalars(
        select(DocumentReviewDecision)
        .where(DocumentReviewDecision.document_id == doc.id)
        .order_by(DocumentReviewDecision.created_at.desc())
    ).all()
    users_map = _load_users_map(session, {r.reviewer_id for r in rows if r.reviewer_id})
    return {
        "document_id": doc.id,
        "items": [
            {
                "id": r.id,
                "decision": r.decision,
                "from_workflow_status": r.from_workflow_status,
                "to_workflow_status": r.to_workflow_status,
                "reviewer_id": r.reviewer_id,
                "reviewer_name": users_map[r.reviewer_id].display_name
                if r.reviewer_id and r.reviewer_id in users_map
                else "System",
                "reason": r.reason,
                "blocking_qa_count": r.blocking_qa_count,
                "overridden_qa_count": r.overridden_qa_count,
                "pending_tracked_changes_count": r.pending_tracked_changes_count,
                "reviewed_segments": r.reviewed_segments,
                "total_segments": r.total_segments,
                "approved_revision_no": r.approved_revision_no,
                "content_sha256": r.content_sha256,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


def get_reviewer_workspace_overview(
    session: Session,
    *,
    scope: str = "awaiting_review",
    search: str | None = None,
    actor: ActorContext,
) -> dict[str, Any]:
    """Return dedicated Reviewer Workspace KPIs and document review queue for the organisation."""
    _require_review_role(actor, "access reviewer workspace queue")
    stmt = (
        select(SourceFileVersion, Project, DocumentModel)
        .join(Project, Project.id == SourceFileVersion.project_id)
        .join(DocumentModel, DocumentModel.source_file_version_id == SourceFileVersion.id)
        .where(
            SourceFileVersion.organisation_id == actor.organisation_id,
            SourceFileVersion.state == "ready",
            Project.archived_at.is_(None),
        )
        .order_by(SourceFileVersion.updated_at.desc())
    )
    all_rows = [
        (sfv, proj, doc)
        for sfv, proj, doc in session.execute(stmt).all()
        if is_sfv_accessible_to_actor(sfv, proj, actor)
    ]
    all_sfvs = [sfv for sfv, _, _ in all_rows]
    docs_map = {sfv.id: doc for sfv, _, doc in all_rows}
    projs_map = {sfv.id: proj for sfv, proj, _ in all_rows}
    details_by_sfv = get_documents_details_batch(
        session,
        all_sfvs,
        actor,
        docs_by_sfv_id=docs_map,
    )

    now = utcnow()
    all_items: list[dict[str, Any]] = []
    for sfv in all_sfvs:
        det = details_by_sfv.get(sfv.id)
        if det is None:
            continue
        proj = projs_map[sfv.id]
        due = ensure_utc(sfv.due_at)
        is_overdue = bool(
            due and due < now and sfv.workflow_status not in {"approved", "delivered"}
        )
        can_self_approve = sfv.assigned_translator_id != actor.user_id and actor.role in REVIEW_CAPABLE_ROLES
        all_items.append(
            {
                **det,
                "project_name": proj.name,
                "client_name": proj.client_name,
                "is_assigned_reviewer": sfv.assigned_reviewer_id == actor.user_id,
                "is_assigned_translator": sfv.assigned_translator_id == actor.user_id,
                "can_approve": can_self_approve
                and det.get("blocking_qa_segments", 0) == 0
                and det.get("pending_tracked_changes_count", 0) == 0,
                "separation_of_duties_blocked": sfv.assigned_translator_id == actor.user_id,
                "is_overdue": is_overdue,
            }
        )

    assigned_awaiting = sum(
        1
        for item in all_items
        if item["is_assigned_reviewer"] and item["workflow_status"] in {"in_review", "qa_check"}
    )
    open_review_stage = sum(
        1 for item in all_items if item["workflow_status"] in {"in_review", "qa_check"}
    )
    pending_tc_total = sum(int(item.get("pending_tracked_changes_count", 0)) for item in all_items)
    open_qa_or_comments = sum(
        1
        for item in all_items
        if int(item.get("blocking_qa_segments", 0)) > 0 or int(item.get("open_comments_count", 0)) > 0
    )
    approved_count = sum(
        1 for item in all_items if item["workflow_status"] in {"approved", "delivered"}
    )

    q = (search or "").strip().lower()
    filtered: list[dict[str, Any]] = []
    for item in all_items:
        if scope == "assigned_to_me":
            if not item["is_assigned_reviewer"]:
                continue
        elif scope == "awaiting_review":
            if item["workflow_status"] not in {"in_review", "qa_check"} and not (
                item["is_assigned_reviewer"] and item["workflow_status"] != "delivered"
            ):
                continue
        elif scope in {"has_tracked_changes", "has_pending_changes"}:
            if (
                scope == "has_pending_changes"
                and int(item.get("pending_tracked_changes_count", 0)) == 0
            ):
                continue
            if (
                scope == "has_tracked_changes"
                and int(item.get("tracked_changes_count", 0)) == 0
                and int(item.get("pending_tracked_changes_count", 0)) == 0
            ):
                continue
        elif scope == "needs_attention":
            if (
                int(item.get("blocking_qa_segments", 0)) == 0
                and int(item.get("open_qa_warnings", 0)) == 0
                and int(item.get("open_comments_count", 0)) == 0
            ):
                continue
        elif scope in {"approved", "recently_reviewed"}:
            if item["workflow_status"] not in {"approved", "delivered"} and not item.get(
                "latest_review_decision"
            ):
                continue

        if q and q not in item["filename"].lower() and q not in item["project_name"].lower():
            continue
        filtered.append(item)

    return {
        "kpis": {
            "assigned_awaiting_review": assigned_awaiting,
            "in_review_queue": open_review_stage,
            "pending_tracked_changes": pending_tc_total,
            "documents_with_issues_or_comments": open_qa_or_comments,
            "approved_documents": approved_count,
        },
        "items": filtered,
    }
