"""Segment persistence, optimistic concurrency control, soft leases, and live QA.

Implements Directive §8, §9 and Report §20.2, §28.3–28.4:
- Enforces based_on_revision_no (409 Conflict with 3-way payload on stale write)
- Enforces idempotency_key deduplication (safe retries without duplicate revisions)
- Acquires BEGIN IMMEDIATE write lock on SQLite / FOR UPDATE on Postgres
- Evaluates segment + terminology + document consistency QA rules on every save
- Blocks confirmation when un-overridden QA error findings exist (422)
- Updates writable Project TM automatically when a segment is confirmed/reviewed
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    DocumentModel,
    DocumentNode,
    InlineTag,
    Project,
    QaFinding,
    Segment,
    SegmentComment,
    SegmentRevision,
    SourceFileVersion,
    TranslationMemory,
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
from app.domain.tags import TagSpec, extract_tag_tokens_snapshot, render_plain_text
from app.qa.engine import evaluate_document_inconsistencies, evaluate_segment_qa
from app.security.auth import ActorContext
from app.services.audit_service import record_audit_event
from app.services.term_service import recognize_terms_for_segment
from app.services.tm_service import lookup_tm_matches, upsert_tm_entry_from_confirmed_segment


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


def serialize_segment_dto(
    seg: Segment,
    breadcrumb: str = "",
    story_kind: str = "body",
    *,
    is_repetition: bool = False,
    open_comments_count: int = 0,
) -> dict[str, Any]:
    now = utcnow()
    lease_exp = ensure_utc(seg.lease_expires_at)
    lease_active = bool(lease_exp and lease_exp > now)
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
    return {
        "id": seg.id,
        "document_id": seg.document_id,
        "node_id": seg.node_id,
        "natural_key": seg.natural_key,
        "ordinal": seg.ordinal,
        "ordinal_in_node": seg.ordinal_in_node,
        "story_kind": story_kind,
        "breadcrumb": breadcrumb,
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
        "open_comments_count": open_comments_count,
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
    qa_filter: str | None = None,
    offset: int = 0,
    limit: int = 500,
) -> dict[str, Any]:
    stmt = (
        select(Segment, DocumentNode.breadcrumb, DocumentNode.story_kind)
        .join(DocumentNode, DocumentNode.id == Segment.node_id)
        .where(Segment.document_id == document_id)
        .options(selectinload(Segment.inline_tags), selectinload(Segment.qa_findings))
    )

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

    count_sub = stmt.with_only_columns(func.count(Segment.id)).order_by(None)
    total_matching = session.scalar(count_sub) or 0

    rows = session.execute(
        stmt.order_by(Segment.ordinal.asc()).offset(max(0, offset)).limit(min(max(1, limit), 2000))
    ).all()

    rep_hashes = set(
        session.scalars(
            select(Segment.source_hash)
            .where(Segment.document_id == document_id)
            .group_by(Segment.source_hash)
            .having(func.count(Segment.id) > 1)
        ).all()
    )
    comment_counts = dict(
        session.execute(
            select(SegmentComment.segment_id, func.count(SegmentComment.id))
            .where(SegmentComment.document_id == document_id, SegmentComment.resolved.is_(False))
            .group_by(SegmentComment.segment_id)
        ).all()
    )

    items = [
        serialize_segment_dto(
            seg,
            crumb,
            skind,
            is_repetition=seg.source_hash in rep_hashes,
            open_comments_count=int(comment_counts.get(seg.id, 0)),
        )
        for seg, crumb, skind in rows
    ]
    return {
        "document_id": document_id,
        "total_matching": total_matching,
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
    if seg is None or seg.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Segment '{segment_id}' not found.",
            http_status=404,
        )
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
    """Return TM matches, recognized terminology concepts, and revision history for one segment."""
    seg = session.scalar(
        select(Segment)
        .where(Segment.id == segment_id, Segment.organisation_id == actor.organisation_id)
        .options(selectinload(Segment.revisions))
    )
    if seg is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Segment '{segment_id}' not found.",
            http_status=404,
        )
    project = session.get(Project, seg.project_id)
    assert project is not None

    tm_hits = []
    if project.primary_tm_id:
        raw_hits = lookup_tm_matches(
            session,
            tm_id=project.primary_tm_id,
            source_locale=project.source_locale,
            target_locale=project.target_locale,
            source_text=seg.source_text,
            source_plain=seg.source_plain,
            context_hash=seg.context_hash,
        )
        tm_hits = [
            {
                "entry_id": h.entry_id,
                "score": h.score,
                "match_band": h.match_band,
                "source_text": h.source_text,
                "target_text": h.target_text,
                "source_plain": h.source_plain,
                "target_plain": h.target_plain,
                "origin": h.origin,
                "status": h.status,
                "explanations": h.explanations,
            }
            for h in raw_hits
        ]

    term_hits = recognize_terms_for_segment(
        session,
        termbase_id=project.primary_termbase_id,
        source_plain=seg.source_plain,
        source_locale=project.source_locale,
        target_locale=project.target_locale,
    )

    author_ids = {r.author_id for r in seg.revisions if r.author_id}
    authors_by_id = (
        {u.id: u.display_name for u in session.scalars(select(User).where(User.id.in_(author_ids))).all()}
        if author_ids
        else {}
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
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in sorted(seg.revisions, key=lambda x: x.revision_no, reverse=True)
    ]

    return {
        "segment_id": seg.id,
        "tm_matches": tm_hits,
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
    actor: ActorContext,
    settings: Settings,
) -> dict[str, Any]:
    """Persist a segment revision atomically with optimistic concurrency and QA enforcement."""
    if requested_status not in {"untranslated", "draft", "translated", "confirmed", "reviewed", "locked"}:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            f"Unsupported segment status '{requested_status}'.",
            stage=ProcessingStage.PERSIST_MODEL,
        )
    if requested_status in {"reviewed", "locked"} and actor.role not in {"reviewer", "pm", "admin"}:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Role '{actor.role}' cannot mark segments as '{requested_status}'. Reviewer, PM, or Admin role required.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=403,
            recovery_hint="Confirm segment as 'confirmed' and submit document for review.",
        )
    if not idempotency_key.strip():
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "idempotency_key is required for segment persistence.",
            stage=ProcessingStage.PERSIST_MODEL,
        )

    # Acquire serialized write transaction on SQLite so concurrent requests never race
    if session.get_bind().dialect.name == "sqlite":
        if session.in_transaction():
            session.commit()
        session.execute(text("BEGIN IMMEDIATE"))

    stmt = (
        select(Segment)
        .where(Segment.id == segment_id, Segment.organisation_id == actor.organisation_id)
        .options(
            selectinload(Segment.inline_tags),
            selectinload(Segment.qa_findings),
            selectinload(Segment.revisions),
        )
    )
    if session.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    seg = session.scalar(stmt)
    if seg is None:
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Segment '{segment_id}' not found.",
            http_status=404,
        )

    node = session.get(DocumentNode, seg.node_id)
    project = session.get(Project, seg.project_id)
    assert node is not None and project is not None

    if seg.status == "locked" and actor.role == "translator":
        session.rollback()
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            f"Segment #{seg.ordinal} is locked by a reviewer or project manager and cannot be modified by a translator.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=403,
            recovery_hint="Add a segment comment requesting a reviewer or PM to unlock this segment.",
        )

    # 1. Idempotency check: if this exact idempotency_key already committed, return current state cleanly
    existing_idem = next(
        (r for r in seg.revisions if r.idempotency_key == idempotency_key),
        None,
    )
    if existing_idem is not None:
        session.commit()
        return {
            "idempotent_replay": True,
            "segment": serialize_segment_dto(seg, node.breadcrumb, node.story_kind),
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

    # 3. Evaluate segment QA rules (tags, placeholders, XML chars, terms, numbers, whitespace, punctuation)
    tag_specs = _inline_tags_to_specs(seg.inline_tags)
    tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
    term_hits = recognize_terms_for_segment(
        session,
        termbase_id=project.primary_termbase_id,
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
    )

    # Carry forward active overrides ONLY if target_text did not change and rule_id matches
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
            recovery_hint="Fix missing/mismatched inline tags or forbidden terms (or override policy errors with a reason) before confirming.",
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

    new_rev_no = seg.current_revision_no + 1
    target_plain = render_plain_text(target_text, tag_lookup) if target_text.strip() else ""
    effective_status = (
        "untranslated"
        if not target_text.strip() and requested_status == "untranslated"
        else (requested_status if target_text.strip() else "draft")
    )

    rev = SegmentRevision(
        segment_id=seg.id,
        revision_no=new_rev_no,
        based_on_revision_no=based_on_revision_no,
        target_text=target_text,
        target_plain=target_plain,
        tag_snapshot_json=extract_tag_tokens_snapshot(target_text),
        status=effective_status,
        origin=origin if actor.role != "reviewer" or origin != "human" else "review_edit",
        author_id=actor.user_id,
        idempotency_key=idempotency_key,
        comment=comment,
    )
    session.add(rev)

    # Replace findings for the new head revision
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
    session.flush()
    session.expire(seg, ["qa_findings"])

    # Check document-level repetition consistency for segments sharing this source_hash
    same_hash_segs = session.scalars(
        select(Segment)
        .where(Segment.document_id == seg.document_id, Segment.source_hash == seg.source_hash)
        .options(selectinload(Segment.qa_findings))
    ).all()
    inconsistency_map = evaluate_document_inconsistencies(
        [(s.id, s.ordinal, s.source_hash, s.current_target_plain) for s in same_hash_segs]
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
                    can_override=True,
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
        peer.qa_warning_count = sum(
            1 for f in peer_refreshed_findings if f.severity == "warning" and not f.overridden
        )

    # Auto-write to Project writable TM upon confirmation with zero blocking errors
    propagated_ids: list[str] = []
    if is_confirming and not has_blocking and project.primary_tm_id:
        tm = session.get(TranslationMemory, project.primary_tm_id)
        if tm is not None:
            upsert_tm_entry_from_confirmed_segment(
                session,
                tm=tm,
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

        # Optional repetition propagation to untranslated exact-tag repetitions in the same document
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

    session.commit()
    session.refresh(seg)
    return {
        "idempotent_replay": False,
        "segment": serialize_segment_dto(seg, node.breadcrumb, node.story_kind),
        "propagated_segment_ids": propagated_ids,
    }
