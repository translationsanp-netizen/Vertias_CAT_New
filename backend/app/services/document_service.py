"""Document ingestion, version leverage, QA override governance, and export service."""

from __future__ import annotations

from collections.abc import Sequence
import uuid
from typing import Any, BinaryIO

from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    Artifact,
    DocumentModel,
    DocumentNode,
    ExportDelivery,
    InlineTag,
    Notification,
    ProcessingJob,
    Project,
    QaFinding,
    Segment,
    SegmentComment,
    SegmentRevision,
    SourceFileVersion,
    User,
    ensure_utc,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import is_rtl_locale
from app.domain.tags import TagSpec, extract_tag_tokens_snapshot
from app.filters.docx.exporter import NodeExportInput, reconstruct_docx_package
from app.filters.docx.parser import parse_docx_package
from app.interchange.xliff import export_document_xliff12
from app.qa.engine import evaluate_document_inconsistencies, evaluate_segment_qa
from app.security.auth import ActorContext
from app.services.audit_service import record_audit_event
from app.services.term_service import build_termbase_matcher
from app.storage.artifacts import ArtifactStore, sanitize_display_filename

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def resolve_document_and_version(
    session: Session,
    document_or_version_id: str,
    actor: ActorContext,
) -> tuple[DocumentModel, SourceFileVersion]:
    doc = session.get(DocumentModel, document_or_version_id)
    if doc is None:
        doc = session.scalar(
            select(DocumentModel).where(DocumentModel.source_file_version_id == document_or_version_id)
        )
    if doc is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Document '{document_or_version_id}' not found.",
            http_status=404,
        )
    sfv = session.get(SourceFileVersion, doc.source_file_version_id)
    if sfv is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Source version for document '{doc.id}' not found.",
            http_status=404,
        )
    if sfv.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Access denied to document.",
            http_status=403,
        )
    return doc, sfv


def ingest_docx_into_project(
    session: Session,
    *,
    project_id: str,
    file_bytes: bytes | BinaryIO,
    filename: str,
    extraction_options: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> dict[str, Any]:
    """Validate, parse, segment, and persist a .docx document transactionally.

    If parsing or validation fails at any stage, partial document/segment state is rolled
    back and a structured failed ProcessingJob record is persisted with stage + error_code.
    """
    project = session.get(Project, project_id)
    if project is None or project.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Project '{project_id}' not found.",
            http_status=404,
        )
    project_id_val = project.id

    idem = idempotency_key or f"ingest:{uuid.uuid4().hex}"
    existing_job = session.scalar(
        select(ProcessingJob).where(
            ProcessingJob.organisation_id == actor.organisation_id,
            ProcessingJob.idempotency_key == idem,
        )
    )
    if existing_job is not None and existing_job.state == "succeeded" and existing_job.source_file_version_id:
        doc = session.scalar(
            select(DocumentModel).where(
                DocumentModel.source_file_version_id == existing_job.source_file_version_id
            )
        )
        assert doc is not None
        return get_document_details(session, doc.id, actor)

    safe_filename = sanitize_display_filename(filename)
    staged = None
    started = utcnow()

    try:
        staged = store.stage_bytes(file_bytes, safe_filename)
        parsed = parse_docx_package(
            staged.temp_path,
            safe_filename,
            source_locale=project.source_locale,
            segmentation_profile_version=project.segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
        )

        # Promote immutable source artifact
        source_artifact = store.promote_staged_blob(
            session,
            staged,
            organisation_id=actor.organisation_id,
            project_id=project.id,
            kind="source",
            media_type=DOCX_MEDIA_TYPE,
            lifecycle_state="stored",
        )
        staged = None  # Promoted into permanent immutable store

        # Check prior versions of the same logical_filename in this project for leverage carry-over
        prior_versions = session.scalars(
            select(SourceFileVersion)
            .where(
                SourceFileVersion.project_id == project.id,
                SourceFileVersion.logical_filename == safe_filename,
            )
            .order_by(SourceFileVersion.version_number.desc())
        ).all()
        next_version_no = (prior_versions[0].version_number + 1) if prior_versions else 1
        latest_ready_prior = next((pv for pv in prior_versions if pv.state == "ready"), None)

        sfv = SourceFileVersion(
            organisation_id=actor.organisation_id,
            project_id=project.id,
            source_artifact_id=source_artifact.id,
            logical_filename=safe_filename,
            version_number=next_version_no,
            detected_format=parsed.detected.detected_format,
            filter_id=parsed.detected.filter_id,
            filter_version=parsed.detected.filter_version,
            extraction_options_json=extraction_options or {},
            segmentation_profile_version=project.segmentation_profile_version,
            source_locale=project.source_locale,
            target_locale=project.target_locale,
            state="ready",
            workflow_status="in_translation",
            assigned_translator_id=project.default_translator_id,
            assigned_reviewer_id=project.default_reviewer_id,
            due_at=project.due_at,
        )
        session.add(sfv)
        session.flush()

        doc_model = DocumentModel(
            source_file_version_id=sfv.id,
            skeleton_artifact_id=source_artifact.id,  # Original immutable OPC package IS the lossless skeleton
            format="docx",
            part_inventory_json=parsed.detected.part_inventory,
            warnings_json=parsed.warnings,
            stats_json=parsed.stats,
        )
        session.add(doc_model)
        session.flush()

        # Load prior segments if re-uploading an updated version of the same file
        prior_by_nkey_hash: dict[tuple[str, str], Segment] = {}
        prior_by_ctx_hash: dict[tuple[str, str, str], Segment] = {}
        prior_by_src_hash: dict[tuple[str, str], Segment] = {}

        if latest_ready_prior is not None:
            prior_doc = session.scalar(
                select(DocumentModel).where(DocumentModel.source_file_version_id == latest_ready_prior.id)
            )
            if prior_doc is not None:
                prior_segs = session.scalars(
                    select(Segment).where(
                        Segment.document_id == prior_doc.id,
                        Segment.current_revision_no > 0,
                    )
                ).all()
                for pseg in prior_segs:
                    if not pseg.current_target_text.strip():
                        continue
                    prior_by_nkey_hash[(pseg.natural_key, pseg.source_hash)] = pseg
                    prior_by_ctx_hash[(pseg.context_hash, pseg.source_hash, pseg.tag_signature)] = pseg
                    prior_by_src_hash[(pseg.source_hash, pseg.tag_signature)] = pseg
            latest_ready_prior.state = "superseded"

        carried_over_count = 0
        now_ts = utcnow()
        node_rows: list[DocumentNode] = []
        seg_rows: list[Segment] = []
        tag_rows: list[InlineTag] = []
        rev_rows: list[SegmentRevision] = []

        for nd_data in parsed.nodes:
            node_id = str(uuid.uuid4())
            node_rows.append(
                DocumentNode(
                    id=node_id,
                    document_id=doc_model.id,
                    parent_id=None,
                    node_type=nd_data.node_type,
                    story_kind=nd_data.story_kind,
                    part_name=nd_data.part_name,
                    structural_path=nd_data.structural_path,
                    breadcrumb=nd_data.breadcrumb,
                    locator_json=nd_data.locator_json,
                    order_index=nd_data.order_index,
                    translatable=nd_data.translatable,
                )
            )

            for seg_data in nd_data.segments:
                matched_prior = (
                    prior_by_nkey_hash.get((seg_data.natural_key, seg_data.source_hash))
                    or prior_by_ctx_hash.get((seg_data.context_hash, seg_data.source_hash, seg_data.tag_signature))
                    or prior_by_src_hash.get((seg_data.source_hash, seg_data.tag_signature))
                )

                init_rev = 0
                init_target = ""
                init_plain = ""
                init_status = "untranslated"
                if matched_prior is not None and not matched_prior.has_blocking_qa:
                    init_rev = 1
                    init_target = matched_prior.current_target_text
                    init_plain = matched_prior.current_target_plain
                    init_status = matched_prior.status
                    carried_over_count += 1

                seg_id = str(uuid.uuid4())
                seg_rows.append(
                    Segment(
                        id=seg_id,
                        organisation_id=actor.organisation_id,
                        project_id=project.id,
                        document_id=doc_model.id,
                        node_id=node_id,
                        natural_key=seg_data.natural_key,
                        ordinal=seg_data.ordinal,
                        ordinal_in_node=seg_data.ordinal_in_node,
                        source_text=seg_data.source_text,
                        source_plain=seg_data.source_plain,
                        source_norm=seg_data.source_norm,
                        source_hash=seg_data.source_hash,
                        context_hash=seg_data.context_hash,
                        tag_signature=seg_data.tag_signature,
                        word_count=seg_data.word_count,
                        char_count=seg_data.char_count,
                        status=init_status,
                        current_revision_no=init_rev,
                        current_target_text=init_target,
                        current_target_plain=init_plain,
                        has_blocking_qa=False,
                        qa_warning_count=0,
                        updated_at=now_ts,
                    )
                )

                for seq_no, tspec in enumerate(seg_data.tags, 1):
                    tag_rows.append(
                        InlineTag(
                            id=str(uuid.uuid4()),
                            segment_id=seg_id,
                            sequence_no=seq_no,
                            tag_code=tspec.tag_code,
                            kind=tspec.kind,
                            pair_code=tspec.pair_code,
                            display_label=tspec.display_label,
                            native_ref_json=tspec.native_ref,
                            protected_text=tspec.protected_text,
                        )
                    )

                if init_rev == 1:
                    rev_rows.append(
                        SegmentRevision(
                            id=str(uuid.uuid4()),
                            segment_id=seg_id,
                            revision_no=1,
                            based_on_revision_no=0,
                            target_text=init_target,
                            target_plain=init_plain,
                            tag_snapshot_json=extract_tag_tokens_snapshot(init_target),
                            status=init_status,
                            origin="leverage",
                            author_id=actor.user_id,
                            idempotency_key=f"leverage:{sfv.id}:{seg_id}",
                            comment=f"Carried over from v{next_version_no - 1}",
                            created_at=now_ts,
                        )
                    )

        for start_i in range(0, len(node_rows), 250):
            session.add_all(node_rows[start_i : start_i + 250])
            session.flush()
        for start_i in range(0, len(seg_rows), 250):
            session.add_all(seg_rows[start_i : start_i + 250])
            session.flush()
        for start_i in range(0, len(tag_rows), 500):
            session.add_all(tag_rows[start_i : start_i + 500])
            session.flush()
        for start_i in range(0, len(rev_rows), 250):
            session.add_all(rev_rows[start_i : start_i + 250])
            session.flush()

        job = ProcessingJob(
            organisation_id=actor.organisation_id,
            project_id=project.id,
            source_file_version_id=sfv.id,
            job_type="ingest",
            state="succeeded",
            current_stage=str(ProcessingStage.COMPLETED),
            attempt_count=1,
            idempotency_key=idem,
            input_artifact_id=source_artifact.id,
            output_artifact_id=source_artifact.id,
            user_message=f"Ingested '{safe_filename}' (v{next_version_no}) with {parsed.stats['total_segments']} segments.",
            diagnostics_json={
                "version_number": next_version_no,
                "carried_over_segments": carried_over_count,
                "warnings_count": len(parsed.warnings),
                **parsed.stats,
            },
            started_at=started,
            completed_at=utcnow(),
        )
        session.add(job)
        project.updated_at = utcnow()

        if project.default_translator_id and project.default_translator_id != actor.user_id:
            session.add(
                Notification(
                    organisation_id=actor.organisation_id,
                    recipient_user_id=project.default_translator_id,
                    kind="assignment",
                    title=f"New document assigned: {safe_filename}",
                    body=f"Project '{project.name}' ({project.source_locale} → {project.target_locale}) has a new document ready for translation.",
                    link_path=f"/projects/{project.id}/documents/{doc_model.id}/editor",
                )
            )

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=project.id,
            actor_id=actor.user_id,
            action="document.ingested",
            entity_type="document",
            entity_id=doc_model.id,
            summary=f"Ingested '{safe_filename}' v{next_version_no} ({parsed.stats['total_segments']} segments).",
            metadata={
                "source_sha256": source_artifact.sha256,
                "version_number": next_version_no,
                "carried_over_segments": carried_over_count,
            },
        )
        session.commit()
        return get_document_details(session, doc_model.id, actor)

    except CatDomainError as exc:
        store.cleanup_staged(staged)
        session.rollback()
        # Record clean failed diagnostic job so failures are observable and never corrupt project state
        failed_job = ProcessingJob(
            organisation_id=actor.organisation_id,
            project_id=project_id_val,
            source_file_version_id=None,
            job_type="ingest",
            state="failed_retryable" if exc.retryable else "failed_final",
            current_stage=str(exc.stage),
            attempt_count=1,
            idempotency_key=f"{idem}:failed:{uuid.uuid4().hex[:8]}",
            error_code=str(exc.code),
            user_message=exc.message,
            diagnostics_json={
                "filename": safe_filename,
                "recovery_hint": exc.recovery_hint,
                **exc.diagnostics,
            },
            started_at=started,
            completed_at=utcnow(),
        )
        session.add(failed_job)
        session.commit()
        raise
    except Exception:
        store.cleanup_staged(staged)
        session.rollback()
        raise


def serialize_project_summaries_batch(
    session: Session,
    projects: Sequence[Project],
) -> list[dict[str, Any]]:
    """Serialize project summaries in O(1) batched SQL queries without N+1 per-project joins."""
    if not projects:
        return []

    project_ids = [p.id for p in projects]

    sfv_counts_rows = session.execute(
        select(
            SourceFileVersion.project_id,
            SourceFileVersion.state,
            func.count(SourceFileVersion.id),
        )
        .where(
            SourceFileVersion.project_id.in_(project_ids),
            SourceFileVersion.state.in_(["ready", "superseded"]),
        )
        .group_by(SourceFileVersion.project_id, SourceFileVersion.state)
    ).all()
    ready_docs_by_proj: dict[str, int] = {}
    superseded_by_proj: dict[str, int] = {}
    for pid, st, cnt in sfv_counts_rows:
        if st == "ready":
            ready_docs_by_proj[pid] = int(cnt)
        elif st == "superseded":
            superseded_by_proj[pid] = int(cnt)

    failed_jobs_by_proj = {
        pid: int(cnt)
        for pid, cnt in session.execute(
            select(ProcessingJob.project_id, func.count(ProcessingJob.id))
            .where(
                ProcessingJob.project_id.in_(project_ids),
                ProcessingJob.state.in_(["failed_retryable", "failed_final"]),
            )
            .group_by(ProcessingJob.project_id)
        ).all()
        if pid is not None
    }

    seg_agg_rows = session.execute(
        select(
            SourceFileVersion.project_id,
            Segment.status,
            func.count(Segment.id),
            func.coalesce(func.sum(Segment.word_count), 0),
        )
        .join(DocumentModel, DocumentModel.id == Segment.document_id)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .where(
            SourceFileVersion.project_id.in_(project_ids),
            SourceFileVersion.state == "ready",
        )
        .group_by(SourceFileVersion.project_id, Segment.status)
    ).all()

    total_segs_by_proj: dict[str, int] = {}
    confirmed_segs_by_proj: dict[str, int] = {}
    reviewed_segs_by_proj: dict[str, int] = {}
    total_words_by_proj: dict[str, int] = {}
    confirmed_words_by_proj: dict[str, int] = {}

    for pid, st, cnt, words in seg_agg_rows:
        c = int(cnt)
        w = int(words)
        total_segs_by_proj[pid] = total_segs_by_proj.get(pid, 0) + c
        total_words_by_proj[pid] = total_words_by_proj.get(pid, 0) + w
        if st in {"confirmed", "reviewed", "locked"}:
            confirmed_segs_by_proj[pid] = confirmed_segs_by_proj.get(pid, 0) + c
            confirmed_words_by_proj[pid] = confirmed_words_by_proj.get(pid, 0) + w
        if st in {"reviewed", "locked"}:
            reviewed_segs_by_proj[pid] = reviewed_segs_by_proj.get(pid, 0) + c

    qa_agg_rows = session.execute(
        select(
            SourceFileVersion.project_id,
            QaFinding.severity,
            func.count(QaFinding.id),
        )
        .join(Segment, Segment.id == QaFinding.segment_id)
        .join(DocumentModel, DocumentModel.id == Segment.document_id)
        .join(SourceFileVersion, SourceFileVersion.id == DocumentModel.source_file_version_id)
        .where(
            SourceFileVersion.project_id.in_(project_ids),
            SourceFileVersion.state == "ready",
            QaFinding.revision_no == Segment.current_revision_no,
            QaFinding.overridden.is_(False),
            QaFinding.severity.in_(["error", "warning"]),
        )
        .group_by(SourceFileVersion.project_id, QaFinding.severity)
    ).all()

    qa_errors_by_proj: dict[str, int] = {}
    qa_warnings_by_proj: dict[str, int] = {}
    for pid, sev, cnt in qa_agg_rows:
        if sev == "error":
            qa_errors_by_proj[pid] = int(cnt)
        elif sev == "warning":
            qa_warnings_by_proj[pid] = int(cnt)

    user_ids = {
        uid
        for p in projects
        for uid in (p.project_manager_id, p.default_translator_id, p.default_reviewer_id)
        if uid
    }
    users_by_id = (
        {
            uid: disp
            for uid, disp in session.execute(
                select(User.id, User.display_name).where(User.id.in_(user_ids))
            ).all()
        }
        if user_ids
        else {}
    )

    now = utcnow()
    out: list[dict[str, Any]] = []
    for p in projects:
        active_cnt = ready_docs_by_proj.get(p.id, 0)
        sup_cnt = superseded_by_proj.get(p.id, 0)
        tot_segs = total_segs_by_proj.get(p.id, 0)
        conf_segs = confirmed_segs_by_proj.get(p.id, 0)
        rev_segs = reviewed_segs_by_proj.get(p.id, 0)
        tot_words = total_words_by_proj.get(p.id, 0)
        conf_words = confirmed_words_by_proj.get(p.id, 0)
        due_dt = ensure_utc(p.due_at)
        is_overdue = bool(due_dt and due_dt < now and p.status not in {"completed", "archived"})

        out.append(
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "client_name": p.client_name,
                "domain": p.domain,
                "source_locale": p.source_locale,
                "target_locale": p.target_locale,
                "source_rtl": is_rtl_locale(p.source_locale),
                "target_rtl": is_rtl_locale(p.target_locale),
                "status": p.status,
                "segmentation_profile_version": p.segmentation_profile_version,
                "primary_tm_id": p.primary_tm_id,
                "primary_termbase_id": p.primary_termbase_id,
                "project_manager_id": p.project_manager_id,
                "project_manager_name": users_by_id.get(p.project_manager_id or ""),
                "default_translator_id": p.default_translator_id,
                "default_translator_name": users_by_id.get(p.default_translator_id or ""),
                "default_reviewer_id": p.default_reviewer_id,
                "default_reviewer_name": users_by_id.get(p.default_reviewer_id or ""),
                "due_at": p.due_at.isoformat() if p.due_at else None,
                "archived_at": p.archived_at.isoformat() if p.archived_at else None,
                "is_overdue": is_overdue,
                "active_documents_count": active_cnt,
                "superseded_versions_count": sup_cnt,
                "total_versions_count": active_cnt + sup_cnt,
                "failed_jobs_count": failed_jobs_by_proj.get(p.id, 0),
                "total_segments": tot_segs,
                "confirmed_segments": conf_segs,
                "reviewed_segments": rev_segs,
                "total_words": tot_words,
                "confirmed_words": conf_words,
                "qa_open_errors": qa_errors_by_proj.get(p.id, 0),
                "qa_open_warnings": qa_warnings_by_proj.get(p.id, 0),
                "completion_pct": round(100.0 * conf_segs / tot_segs, 1) if tot_segs else 0.0,
                "created_at": p.created_at.isoformat() if p.created_at else None,
                "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            }
        )
    return out


def serialize_project_summary(session: Session, project: Project) -> dict[str, Any]:
    return serialize_project_summaries_batch(session, [project])[0]


def get_documents_details_batch(
    session: Session,
    sfvs: Sequence[SourceFileVersion],
    actor: ActorContext,
    *,
    docs_by_sfv_id: dict[str, DocumentModel] | None = None,
) -> dict[str, dict[str, Any]]:
    """Serialize document details for multiple SourceFileVersions in O(1) batched SQL queries."""
    valid_sfvs = [sfv for sfv in sfvs if sfv.organisation_id == actor.organisation_id]
    if not valid_sfvs:
        return {}

    sfv_ids = [sfv.id for sfv in valid_sfvs]
    if docs_by_sfv_id is None:
        docs = session.scalars(
            select(DocumentModel).where(DocumentModel.source_file_version_id.in_(sfv_ids))
        ).all()
        resolved_docs_by_sfv = {d.source_file_version_id: d for d in docs}
    else:
        resolved_docs_by_sfv = docs_by_sfv_id

    if not resolved_docs_by_sfv:
        return {}

    doc_ids = [d.id for d in resolved_docs_by_sfv.values()]
    art_ids = {sfv.source_artifact_id for sfv in valid_sfvs if sfv.id in resolved_docs_by_sfv}
    arts_by_id = (
        {
            aid: (sha, int(sz))
            for aid, sha, sz in session.execute(
                select(Artifact.id, Artifact.sha256, Artifact.size_bytes).where(Artifact.id.in_(art_ids))
            ).all()
        }
        if art_ids
        else {}
    )

    by_status_per_doc: dict[str, dict[str, dict[str, int]]] = {}
    for did, st, cnt, words in session.execute(
        select(
            Segment.document_id,
            Segment.status,
            func.count(Segment.id),
            func.coalesce(func.sum(Segment.word_count), 0),
        )
        .where(Segment.document_id.in_(doc_ids))
        .group_by(Segment.document_id, Segment.status)
    ).all():
        by_status_per_doc.setdefault(did, {})[st] = {"segments": int(cnt), "words": int(words)}

    qa_flags_by_doc = {
        did: (int(blocking or 0), int(warnings or 0))
        for did, blocking, warnings in session.execute(
            select(
                Segment.document_id,
                func.coalesce(func.sum(case((Segment.has_blocking_qa.is_(True), 1), else_=0)), 0),
                func.coalesce(func.sum(case((Segment.qa_warning_count > 0, 1), else_=0)), 0),
            )
            .where(Segment.document_id.in_(doc_ids))
            .group_by(Segment.document_id)
        ).all()
    }

    open_comments_by_doc = {
        did: int(cnt)
        for did, cnt in session.execute(
            select(SegmentComment.document_id, func.count(SegmentComment.id))
            .where(
                SegmentComment.document_id.in_(doc_ids),
                SegmentComment.resolved.is_(False),
            )
            .group_by(SegmentComment.document_id)
        ).all()
    }

    deliveries_by_doc = {
        did: int(cnt)
        for did, cnt in session.execute(
            select(ExportDelivery.document_id, func.count(ExportDelivery.id))
            .where(ExportDelivery.document_id.in_(doc_ids))
            .group_by(ExportDelivery.document_id)
        ).all()
    }

    user_ids = {
        uid
        for sfv in valid_sfvs
        for uid in (sfv.assigned_translator_id, sfv.assigned_reviewer_id)
        if uid
    }
    users_by_id = (
        {
            uid: disp
            for uid, disp in session.execute(
                select(User.id, User.display_name).where(User.id.in_(user_ids))
            ).all()
        }
        if user_ids
        else {}
    )

    details_by_sfv_id: dict[str, dict[str, Any]] = {}
    for sfv in valid_sfvs:
        doc = resolved_docs_by_sfv.get(sfv.id)
        if doc is None:
            continue

        by_status = by_status_per_doc.get(doc.id, {})
        total_segs = sum(v["segments"] for v in by_status.values())
        total_words = sum(v["words"] for v in by_status.values())
        completed_segs = sum(
            by_status.get(s, {"segments": 0})["segments"]
            for s in ("confirmed", "reviewed", "locked")
        )
        completed_words = sum(
            by_status.get(s, {"words": 0})["words"]
            for s in ("confirmed", "reviewed", "locked")
        )
        reviewed_segs = sum(
            by_status.get(s, {"segments": 0})["segments"]
            for s in ("reviewed", "locked")
        )
        translated_or_better = sum(
            by_status.get(s, {"segments": 0})["segments"]
            for s in ("translated", "confirmed", "reviewed", "locked")
        )

        blocking_count, warning_segs = qa_flags_by_doc.get(doc.id, (0, 0))
        open_comments = open_comments_by_doc.get(doc.id, 0)
        deliveries_count = deliveries_by_doc.get(doc.id, 0)
        src_sha, src_size = arts_by_id.get(sfv.source_artifact_id, ("", 0))
        completion_pct = round((100.0 * completed_segs / total_segs), 1) if total_segs else 0.0

        details_by_sfv_id[sfv.id] = {
            "id": doc.id,
            "project_id": sfv.project_id,
            "source_file_version_id": sfv.id,
            "source_artifact_id": sfv.source_artifact_id,
            "source_sha256": src_sha,
            "size_bytes": src_size,
            "filename": sfv.logical_filename,
            "version_number": sfv.version_number,
            "state": sfv.state,
            "version_state": sfv.state,
            "workflow_status": sfv.workflow_status,
            "assigned_translator_id": sfv.assigned_translator_id,
            "assigned_translator_name": users_by_id.get(sfv.assigned_translator_id or ""),
            "assigned_reviewer_id": sfv.assigned_reviewer_id,
            "assigned_reviewer_name": users_by_id.get(sfv.assigned_reviewer_id or ""),
            "due_at": sfv.due_at.isoformat() if sfv.due_at else None,
            "format": doc.format,
            "filter_id": sfv.filter_id,
            "filter_version": sfv.filter_version,
            "parser_version": sfv.filter_version,
            "segmentation_profile_version": sfv.segmentation_profile_version,
            "segmentation_version": sfv.segmentation_profile_version,
            "source_locale": sfv.source_locale,
            "target_locale": sfv.target_locale,
            "source_rtl": is_rtl_locale(sfv.source_locale),
            "target_rtl": is_rtl_locale(sfv.target_locale),
            "total_segments": total_segs,
            "total_words": total_words,
            "confirmed_words": completed_words,
            "status_counts": by_status,
            "blocking_qa_segments": blocking_count,
            "open_qa_errors": blocking_count,
            "open_qa_warnings": warning_segs,
            "completion_pct": completion_pct,
            "part_inventory": doc.part_inventory_json or [],
            "warnings": doc.warnings_json or [],
            "open_comments_count": open_comments,
            "deliveries_count": deliveries_count,
            "progress": {
                "total_segments": total_segs,
                "total_words": total_words,
                "confirmed_segments": completed_segs,
                "confirmed_words": completed_words,
                "reviewed_segments": reviewed_segs,
                "translated_or_confirmed_segments": translated_or_better,
                "completion_pct": completion_pct,
                "by_status": by_status,
                "segments_with_blocking_qa": blocking_count,
                "segments_with_warnings": warning_segs,
            },
            "created_at": doc.created_at.isoformat() if doc.created_at else None,
            "updated_at": sfv.updated_at.isoformat()
            if sfv.updated_at
            else (doc.created_at.isoformat() if doc.created_at else None),
        }
    return details_by_sfv_id


def get_document_details(session: Session, document_id: str, actor: ActorContext) -> dict[str, Any]:
    doc, sfv = resolve_document_and_version(session, document_id, actor)
    return get_documents_details_batch(
        session,
        [sfv],
        actor,
        docs_by_sfv_id={sfv.id: doc},
    )[sfv.id]


def override_qa_finding(
    session: Session,
    *,
    finding_id: str,
    reason: str,
    actor: ActorContext,
) -> dict[str, Any]:
    """Allow explicit, audited override of overridable QA warnings/policy findings."""
    clean_reason = reason.strip()
    if len(clean_reason) < 3:
        raise CatDomainError(
            DiagnosticErrorCode.QA_GATE if hasattr(DiagnosticErrorCode, "QA_GATE") else DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "A clear override reason (at least 3 characters) is required for auditability.",
            stage=ProcessingStage.QA_GATE,
        )

    finding = session.get(QaFinding, finding_id)
    if finding is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"QA finding '{finding_id}' not found.",
            http_status=404,
        )
    if not finding.can_override:
        raise CatDomainError(
            DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
            f"QA rule '{finding.rule_id}' protects structural/XML integrity and cannot be overridden.",
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            recovery_hint="Fix the broken inline tag, placeholder, or illegal character in the segment.",
        )

    seg = session.get(Segment, finding.segment_id) if finding.segment_id else None
    if seg is not None and seg.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Access denied.",
            http_status=403,
        )

    finding.overridden = True
    finding.override_reason = clean_reason
    finding.overridden_by = actor.user_id
    finding.overridden_at = utcnow()
    session.flush()

    if seg is not None:
        active_findings = session.scalars(
            select(QaFinding).where(
                QaFinding.segment_id == seg.id,
                QaFinding.revision_no == seg.current_revision_no,
            )
        ).all()
        seg.has_blocking_qa = any(f.severity == "error" and not f.overridden for f in active_findings)
        seg.qa_warning_count = sum(1 for f in active_findings if f.severity == "warning" and not f.overridden)

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=seg.project_id,
            actor_id=actor.user_id,
            action="qa.finding_overridden",
            entity_type="qa_finding",
            entity_id=finding.id,
            summary=f"Overrode QA rule '{finding.rule_id}' on segment #{seg.ordinal}: {clean_reason}",
            metadata={"rule_id": finding.rule_id, "segment_id": seg.id, "reason": clean_reason},
        )

    session.commit()
    return {
        "finding_id": finding.id,
        "rule_id": finding.rule_id,
        "overridden": True,
        "override_reason": finding.override_reason,
    }


def export_document_docx(
    session: Session,
    *,
    document_id: str,
    require_all_confirmed: bool = False,
    notes: str = "",
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> tuple[Artifact, bytes, dict[str, Any]]:
    """Gate QA, verify source hash, reconstruct .docx, validate OPC package, and persist artifact."""
    doc, sfv = resolve_document_and_version(session, document_id, actor)

    source_artifact = session.get(Artifact, sfv.source_artifact_id)
    assert source_artifact is not None

    started = utcnow()

    # Load consistent snapshot of nodes & segments
    nodes = session.scalars(
        select(DocumentNode)
        .where(DocumentNode.document_id == doc.id)
        .order_by(DocumentNode.order_index.asc())
    ).all()
    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .options(selectinload(Segment.qa_findings))
        .order_by(Segment.ordinal.asc())
    ).all()

    # Export QA Gate: NEVER export with un-overridden blocking errors (corrupt tags/XML/forbidden terms)
    blocking_segments = [s for s in segments if s.has_blocking_qa]
    if blocking_segments:
        sample = [
            {
                "segment_id": s.id,
                "ordinal": s.ordinal,
                "errors": [
                    f.message
                    for f in s.qa_findings
                    if f.revision_no == s.current_revision_no and f.severity == "error" and not f.overridden
                ],
            }
            for s in blocking_segments[:15]
        ]
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
            f"Export blocked: {len(blocking_segments)} segment(s) have unresolved blocking QA errors.",
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            recovery_hint="Resolve inline tag/placeholder errors (or override policy findings with a reason) in the flagged segments before exporting.",
            diagnostics={"blocking_count": len(blocking_segments), "blocking_segments": sample},
        )

    if require_all_confirmed:
        unconfirmed = [s.ordinal for s in segments if s.status not in {"confirmed", "reviewed", "locked"}]
        if unconfirmed:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
                f"Strict export requires all segments to be confirmed ({len(unconfirmed)} remaining).",
                stage=ProcessingStage.QA_GATE,
                http_status=422,
                recovery_hint="Confirm remaining segments or export with allow_unconfirmed draft mode.",
                diagnostics={"unconfirmed_ordinals": unconfirmed[:30]},
            )

    segs_by_node: dict[str, list[Segment]] = {}
    for s in segments:
        segs_by_node.setdefault(s.node_id, []).append(s)

    export_inputs = [
        NodeExportInput(
            node_id=nd.id,
            part_name=nd.part_name,
            structural_path=nd.structural_path,
            locator_json=nd.locator_json or {},
            segments=[
                (s.ordinal_in_node, s.current_revision_no, s.source_text, s.current_target_text)
                for s in segs_by_node.get(nd.id, [])
            ],
        )
        for nd in nodes
    ]

    # Verify and pin immutable source artifact SHA-256 on disk across full package reconstruction
    with store.pinned_verified_path(source_artifact) as verified_src_path:
        summary = reconstruct_docx_package(
            verified_src_path,
            export_inputs,
            target_locale=sfv.target_locale,
            settings=settings,
        )

    stem = sfv.logical_filename.rsplit(".", 1)[0]
    export_filename = f"{stem}_{sfv.target_locale}.docx"
    staged_out = store.stage_bytes(summary.docx_bytes, export_filename)
    export_artifact = store.promote_staged_blob(
        session,
        staged_out,
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        kind="export",
        media_type=DOCX_MEDIA_TYPE,
        lifecycle_state="stored",
    )

    open_warnings_total = sum(s.qa_warning_count for s in segments)
    delivery = ExportDelivery(
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        document_id=doc.id,
        source_file_version_id=sfv.id,
        artifact_id=export_artifact.id,
        export_format="docx",
        filename=export_filename,
        sha256=export_artifact.sha256,
        size_bytes=len(summary.docx_bytes),
        exported_by=actor.user_id,
        qa_errors_count=0,
        qa_warnings_count=open_warnings_total,
        validation_json=summary.validation_report,
        notes=notes.strip(),
    )
    session.add(delivery)
    session.flush()

    report_meta = {
        "delivery_id": delivery.id,
        "export_artifact_id": export_artifact.id,
        "export_filename": export_filename,
        "export_sha256": export_artifact.sha256,
        "source_sha256_verified": source_artifact.sha256,
        "modified_parts": summary.modified_parts,
        "reconstructed_paragraphs": summary.reconstructed_paragraphs,
        "untouched_parts_count": summary.untouched_parts_count,
        "validation": summary.validation_report,
    }

    job = ProcessingJob(
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        source_file_version_id=sfv.id,
        job_type="export_docx",
        state="succeeded",
        current_stage=str(ProcessingStage.COMPLETED),
        attempt_count=1,
        idempotency_key=f"export:{export_artifact.id}",
        input_artifact_id=source_artifact.id,
        output_artifact_id=export_artifact.id,
        user_message=f"Exported and validated '{export_filename}'.",
        diagnostics_json=report_meta,
        started_at=started,
        completed_at=utcnow(),
    )
    session.add(job)

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        actor_id=actor.user_id,
        action="document.exported_docx",
        entity_type="artifact",
        entity_id=export_artifact.id,
        summary=f"Exported validated deliverable '{export_filename}'.",
        metadata=report_meta,
    )
    session.commit()
    return export_artifact, summary.docx_bytes, report_meta


def export_document_xliff_package(
    session: Session,
    *,
    document_id: str,
    actor: ActorContext,
    store: ArtifactStore,
) -> tuple[Artifact, bytes]:
    doc, sfv = resolve_document_and_version(session, document_id, actor)

    nodes = session.scalars(select(DocumentNode).where(DocumentNode.document_id == doc.id)).all()
    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .options(selectinload(Segment.inline_tags))
        .order_by(Segment.ordinal.asc())
    ).all()

    xliff_bytes = export_document_xliff12(
        original_filename=sfv.logical_filename,
        source_locale=sfv.source_locale,
        target_locale=sfv.target_locale,
        segments=list(segments),
        breadcrumbs_by_node_id={n.id: n.breadcrumb for n in nodes},
    )
    stem = sfv.logical_filename.rsplit(".", 1)[0]
    xliff_name = f"{stem}_{sfv.target_locale}.xlf"
    staged = store.stage_bytes(xliff_bytes, xliff_name)
    art = store.promote_staged_blob(
        session,
        staged,
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        kind="xliff_export",
        media_type="application/xliff+xml",
        lifecycle_state="stored",
    )
    delivery = ExportDelivery(
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        document_id=doc.id,
        source_file_version_id=sfv.id,
        artifact_id=art.id,
        export_format="xliff12",
        filename=xliff_name,
        sha256=art.sha256,
        size_bytes=len(xliff_bytes),
        exported_by=actor.user_id,
        qa_errors_count=sum(1 for s in segments if s.has_blocking_qa),
        qa_warnings_count=sum(s.qa_warning_count for s in segments),
        validation_json={"valid": True, "format": "OASIS XLIFF 1.2"},
    )
    session.add(delivery)
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        actor_id=actor.user_id,
        action="document.exported_xliff",
        entity_type="artifact",
        entity_id=art.id,
        summary=f"Exported XLIFF 1.2 bilingual package '{xliff_name}'.",
    )
    session.commit()
    return art, xliff_bytes


def rerun_document_qa(
    session: Session,
    *,
    document_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    """Re-evaluate segment, terminology, and document-level inconsistency QA across all segments."""
    doc, sfv = resolve_document_and_version(session, document_id, actor)
    project = session.get(Project, sfv.project_id)
    assert project is not None

    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .options(selectinload(Segment.inline_tags))
        .order_by(Segment.ordinal.asc())
    ).all()
    segments_by_id = {s.id: s for s in segments}

    term_matcher = build_termbase_matcher(
        session,
        termbase_id=project.primary_termbase_id,
        source_locale=sfv.source_locale,
        target_locale=sfv.target_locale,
    )

    existing_doc_findings = session.scalars(
        select(QaFinding).where(QaFinding.document_id == doc.id)
    ).all()

    evaluated_segments = [
        seg
        for seg in segments
        if not (seg.current_revision_no == 0 and not seg.current_target_text.strip())
    ]
    evaluated_seg_ids = {s.id for s in evaluated_segments}

    overrides_by_seg_id: dict[str, dict[str, tuple[bool, str | None, str | None, Any]]] = {}
    delete_finding_ids: list[str] = []

    for f in existing_doc_findings:
        if f.scope == "document":
            if f.segment_id in segments_by_id:
                seg_ref = segments_by_id[f.segment_id]
                if f.revision_no == seg_ref.current_revision_no and f.overridden:
                    overrides_by_seg_id.setdefault(f.segment_id, {})[f.rule_id] = (
                        f.overridden,
                        f.override_reason,
                        f.overridden_by,
                        f.overridden_at,
                    )
            delete_finding_ids.append(f.id)
        elif f.scope == "segment" and f.segment_id in evaluated_seg_ids:
            seg_ref = segments_by_id[f.segment_id]
            if f.revision_no == seg_ref.current_revision_no:
                if f.overridden:
                    overrides_by_seg_id.setdefault(f.segment_id, {})[f.rule_id] = (
                        f.overridden,
                        f.override_reason,
                        f.overridden_by,
                        f.overridden_at,
                    )
                delete_finding_ids.append(f.id)

    for idx in range(0, len(delete_finding_ids), 500):
        chunk = delete_finding_ids[idx : idx + 500]
        session.execute(
            delete(QaFinding).where(QaFinding.id.in_(chunk)),
            execution_options={"synchronize_session": False},
        )

    for seg in segments:
        if seg.id not in evaluated_seg_ids:
            seg.has_blocking_qa = False
            seg.qa_warning_count = 0

    now_ts = utcnow()
    new_qa_rows: list[QaFinding] = []

    for seg in evaluated_segments:
        existing_overrides = overrides_by_seg_id.get(seg.id, {})
        tag_specs = [
            TagSpec(
                tag_code=t.tag_code,
                kind=t.kind,
                pair_code=t.pair_code,
                display_label=t.display_label,
                native_ref=t.native_ref_json or {},
                protected_text=t.protected_text,
            )
            for t in sorted(seg.inline_tags, key=lambda x: x.sequence_no)
        ]
        terms = term_matcher.recognize(seg.source_plain)
        issues = evaluate_segment_qa(
            source_text=seg.source_text,
            source_plain=seg.source_plain,
            target_text=seg.current_target_text,
            source_tags=tag_specs,
            source_locale=sfv.source_locale,
            target_locale=sfv.target_locale,
            recognized_terms=terms,
            require_non_empty=seg.status in {"confirmed", "reviewed", "locked"},
        )
        seg_new_rows: list[QaFinding] = []
        for iss in issues:
            ovr = existing_overrides.get(iss.rule_id)
            row = QaFinding(
                id=str(uuid.uuid4()),
                document_id=doc.id,
                segment_id=seg.id,
                revision_no=seg.current_revision_no,
                rule_id=iss.rule_id,
                severity=iss.severity,
                scope=iss.scope,
                can_override=iss.can_override,
                overridden=bool(ovr and iss.can_override and ovr[0]),
                override_reason=ovr[1] if (ovr and iss.can_override) else None,
                overridden_by=ovr[2] if (ovr and iss.can_override) else None,
                overridden_at=ovr[3] if (ovr and iss.can_override) else None,
                message=iss.message,
                details_json=iss.details,
                created_at=now_ts,
            )
            seg_new_rows.append(row)
        new_qa_rows.extend(seg_new_rows)
        seg.has_blocking_qa = any(r.severity == "error" and not r.overridden for r in seg_new_rows)
        seg.qa_warning_count = sum(1 for r in seg_new_rows if r.severity == "warning" and not r.overridden)

    # Also evaluate document-wide translation consistency in O(N)
    pairs = [
        (s.id, s.ordinal, s.source_hash, s.current_target_plain.strip())
        for s in segments
    ]
    inconsistencies = evaluate_document_inconsistencies(pairs)
    for seg_id, iss in inconsistencies.items():
        seg_obj = segments_by_id.get(seg_id)
        if seg_obj is not None:
            doc_ovr = overrides_by_seg_id.get(seg_obj.id, {}).get(iss.rule_id)
            is_ovr = bool(doc_ovr and iss.can_override and doc_ovr[0])
            new_qa_rows.append(
                QaFinding(
                    id=str(uuid.uuid4()),
                    document_id=doc.id,
                    segment_id=seg_obj.id,
                    revision_no=seg_obj.current_revision_no,
                    rule_id=iss.rule_id,
                    severity=iss.severity,
                    scope=iss.scope,
                    can_override=iss.can_override,
                    overridden=is_ovr,
                    override_reason=doc_ovr[1] if (doc_ovr and iss.can_override) else None,
                    overridden_by=doc_ovr[2] if (doc_ovr and iss.can_override) else None,
                    overridden_at=doc_ovr[3] if (doc_ovr and iss.can_override) else None,
                    message=iss.message,
                    details_json=iss.details,
                    created_at=now_ts,
                )
            )
            if not is_ovr:
                seg_obj.qa_warning_count += 1

    for start_i in range(0, len(new_qa_rows), 500):
        session.add_all(new_qa_rows[start_i : start_i + 500])
        session.flush()

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        actor_id=actor.user_id,
        action="qa.batch_executed",
        entity_type="document",
        entity_id=doc.id,
        summary=f"Executed batch QA verification on '{sfv.logical_filename}' v{sfv.version_number}.",
    )
    blocking_segs = sum(1 for s in segments if s.has_blocking_qa)
    total_warnings = sum(s.qa_warning_count for s in segments)
    session.commit()
    session.expire_all()
    return {
        "status": "completed",
        "document_id": doc.id,
        "segments_checked": len(segments),
        "blocking_segments": blocking_segs,
        "warning_count": total_warnings,
    }
