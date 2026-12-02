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
    DocumentReviewDecision,
    ExportDelivery,
    InlineTag,
    Notification,
    ProcessingJob,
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
from app.domain.delivery_evidence import QA_GATE_KEY, QA_GATE_SOURCE
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import is_rtl_locale
from app.domain.lifecycle import (
    assert_document_mutable_for_edit,
    derive_document_lifecycle_summary,
)
from app.domain.tags import (
    TagSpec,
    extract_tag_tokens_snapshot,
    parse_tagged_text_to_ast,
    render_plain_text,
    validate_target_tags,
)
from app.filters.detector import FORMAT_CANONICAL_EXTENSIONS, FORMAT_MEDIA_TYPES
from app.filters.docx.exporter import NodeExportInput, reconstruct_docx_package
from app.filters.docx.parser import parse_docx_package
from app.filters.registry import parse_document_package, reconstruct_document_package
from app.interchange.xliff import export_document_xliff12
from app.qa.engine import evaluate_document_inconsistencies, evaluate_segment_qa, normalize_qa_profile
from app.api_platform.events import publish_document_created, publish_document_exported
from app.security.auth import (
    ActorContext,
    ensure_sqlite_immediate_write_tx,
    revalidate_live_actor,
)
from app.security.permissions import (
    assert_segment_access,
    is_org_manager,
    is_sfv_accessible_to_actor,
    require_project_management_permission,
    sfv_assignment_predicate,
)
from app.services.audit_service import record_audit_event
from app.services.project_resources import get_project_termbase_cascade, get_project_tm_cascade
from app.services.term_service import build_termbase_matcher
from app.services.tm_service import lookup_tm_matches_cascade
from app.storage.artifacts import ArtifactStore, sanitize_display_filename

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def resolve_document_and_version(
    session: Session,
    document_or_version_id: str,
    actor: ActorContext,
    *,
    refresh_existing: bool = False,
    lock_sfv_for_update: bool = False,
) -> tuple[DocumentModel, SourceFileVersion]:
    is_pg = session.get_bind().dialect.name == "postgresql"
    exec_opts = {"populate_existing": True} if refresh_existing else {}

    with session.no_autoflush:
        doc_stmt = select(DocumentModel).where(DocumentModel.id == document_or_version_id)
        if exec_opts:
            doc_stmt = doc_stmt.execution_options(**exec_opts)
        doc = session.scalar(doc_stmt)
        if doc is None:
            alt_stmt = select(DocumentModel).where(
                DocumentModel.source_file_version_id == document_or_version_id
            )
            if exec_opts:
                alt_stmt = alt_stmt.execution_options(**exec_opts)
            doc = session.scalar(alt_stmt)
        if doc is None:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Document '{document_or_version_id}' not found.",
                http_status=404,
            )

        sfv_stmt = select(SourceFileVersion).where(
            SourceFileVersion.id == doc.source_file_version_id
        )
        if exec_opts or lock_sfv_for_update:
            sfv_stmt = sfv_stmt.execution_options(populate_existing=True)
        if lock_sfv_for_update and is_pg:
            sfv_stmt = sfv_stmt.with_for_update()
        sfv = session.scalar(sfv_stmt)
        if sfv is None or sfv.organisation_id != actor.organisation_id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Document '{document_or_version_id}' not found.",
                http_status=404,
            )

        proj_stmt = select(Project).where(Project.id == sfv.project_id)
        if exec_opts:
            proj_stmt = proj_stmt.execution_options(**exec_opts)
        proj = session.scalar(proj_stmt)
        if proj is None or not is_sfv_accessible_to_actor(sfv, proj, actor):
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"Document '{document_or_version_id}' not found.",
                http_status=404,
            )
    return doc, sfv


def ingest_document_into_project(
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
    ocr_worker_client: Any = None,
) -> dict[str, Any]:
    """Validate, parse, segment, and persist a supported CAT document transactionally.

    Supports `.docx`, `.xlsx`, `.pptx`, `.html`/`.htm`, `.xml`, `.md`/`.markdown`, `.json`, and `.pdf`.
    If parsing or validation fails at any stage, partial document/segment state is rolled
    back and a structured failed ProcessingJob record is persisted with stage + error_code.
    """
    require_project_management_permission(actor, "upload or supersede project source document")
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
        parsed = parse_document_package(
            staged.temp_path,
            safe_filename,
            source_locale=project.source_locale,
            target_locale=project.target_locale,
            segmentation_profile_version=project.segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
            ocr_worker_client=ocr_worker_client,
        )

        source_media_type = FORMAT_MEDIA_TYPES.get(parsed.detected.detected_format, DOCX_MEDIA_TYPE)

        # Promote immutable source artifact
        source_artifact = store.promote_staged_blob(
            session,
            staged,
            organisation_id=actor.organisation_id,
            project_id=project.id,
            kind="source",
            media_type=source_media_type,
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
            skeleton_artifact_id=source_artifact.id,  # Original immutable source artifact IS the lossless skeleton
            format=parsed.detected.detected_format,
            part_inventory_json=parsed.detected.part_inventory,
            warnings_json=parsed.warnings,
            stats_json=parsed.stats,
        )
        session.add(doc_model)
        session.flush()

        pdf_pages_meta = getattr(parsed, "pdf_pages", None)
        if pdf_pages_meta:
            from app.services.pdf_service import persist_pdf_document_pages

            persist_pdf_document_pages(
                session,
                organisation_id=actor.organisation_id,
                project_id=project.id,
                document_id=doc_model.id,
                source_file_version_id=sfv.id,
                source_artifact_id=source_artifact.id,
                pdf_pages=pdf_pages_meta,
            )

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
        qa_rows: list[QaFinding] = []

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
                init_origin = "leverage"
                init_comment = f"Carried over from v{next_version_no - 1}"
                if matched_prior is not None and not matched_prior.has_blocking_qa:
                    init_rev = 1
                    init_target = matched_prior.current_target_text
                    init_plain = matched_prior.current_target_plain
                    init_status = matched_prior.status
                    carried_over_count += 1
                elif getattr(seg_data, "initial_target", ""):
                    # Target shipped inside the source file (XLIFF <target>): stored as
                    # revision 1 with the parser-provided origin ('import'), gated by the
                    # same structural/terminology QA used for human saves.
                    init_rev = 1
                    init_target = seg_data.initial_target
                    init_status = seg_data.initial_status or "translated"
                    init_origin = seg_data.initial_origin or "import"
                    init_comment = f"Imported from source file ({sfv.logical_filename})"
                    init_plain = render_plain_text(
                        init_target,
                        {t.tag_code: t for t in seg_data.tags if t.kind != "close"},
                    )
                    term_hits_for_qa = _recognize_terms_for_segment_data(
                        session, project, seg_data, sfv
                    )
                    qa_issues_for_import = evaluate_segment_qa(
                        source_text=seg_data.source_text,
                        source_plain=seg_data.source_plain,
                        target_text=init_target,
                        source_tags=list(seg_data.tags),
                        source_locale=sfv.source_locale,
                        target_locale=sfv.target_locale,
                        recognized_terms=term_hits_for_qa,
                        require_non_empty=False,
                        qa_settings=project.qa_settings_json,
                    )
                    imported_blocking = any(
                        i.severity == "error" for i in qa_issues_for_import
                    )
                    imported_warn = sum(
                        1 for i in qa_issues_for_import if i.severity == "warning"
                    )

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
                        has_blocking_qa=(
                            imported_blocking
                            if (init_rev == 1 and init_origin == "import")
                            else False
                        ),
                        qa_warning_count=(
                            imported_warn if (init_rev == 1 and init_origin == "import") else 0
                        ),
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
                    is_import = init_origin == "import"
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
                            origin=init_origin,
                            author_id=actor.user_id,
                            idempotency_key=(
                                f"import:{sfv.id}:{seg_id}"
                                if is_import
                                else f"leverage:{sfv.id}:{seg_id}"
                            ),
                            comment=init_comment,
                            created_at=now_ts,
                        )
                    )
                    if is_import:
                        for iss in qa_issues_for_import:
                            qa_rows.append(
                                QaFinding(
                                    id=str(uuid.uuid4()),
                                    document_id=doc_model.id,
                                    segment_id=seg_id,
                                    revision_no=1,
                                    rule_id=iss.rule_id,
                                    severity=iss.severity,
                                    scope=iss.scope,
                                    can_override=iss.can_override,
                                    overridden=False,
                                    message=iss.message,
                                    details_json=iss.details,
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

        for start_i in range(0, len(qa_rows), 250):
            session.add_all(qa_rows[start_i : start_i + 250])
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
        # Phase 25 — the webhook event is queued in *this* transaction, before the commit that makes the document
        # real. A committed document therefore always has its deliveries, and a rollback takes them with it.
        publish_document_created(
            session,
            organisation_id=actor.organisation_id,
            document_id=doc_model.id,
            project_id=project.id,
            filename=safe_filename,
            version_number=next_version_no,
            segment_count=int(parsed.stats["total_segments"]),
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


# Backward-compatible alias for callers importing `ingest_docx_into_project`
ingest_docx_into_project = ingest_document_into_project


def serialize_project_summaries_batch(
    session: Session,
    projects: Sequence[Project],
    *,
    actor: ActorContext | None = None,
) -> list[dict[str, Any]]:
    """Serialize project summaries in O(1) batched SQL queries without N+1 per-project joins."""
    if not projects:
        return []

    project_ids = [p.id for p in projects]
    filter_by_assignment = actor is not None and not is_org_manager(actor)

    sfv_counts_stmt = (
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
    )
    if filter_by_assignment and actor is not None:
        sfv_counts_stmt = sfv_counts_stmt.join(
            Project, Project.id == SourceFileVersion.project_id
        ).where(sfv_assignment_predicate(actor))
    sfv_counts_rows = session.execute(sfv_counts_stmt).all()
    ready_docs_by_proj: dict[str, int] = {}
    superseded_by_proj: dict[str, int] = {}
    for pid, st, cnt in sfv_counts_rows:
        if st == "ready":
            ready_docs_by_proj[pid] = int(cnt)
        elif st == "superseded":
            superseded_by_proj[pid] = int(cnt)

    failed_jobs_stmt = (
        select(ProcessingJob.project_id, func.count(ProcessingJob.id))
        .where(
            ProcessingJob.project_id.in_(project_ids),
            ProcessingJob.state.in_(["failed_retryable", "failed_final"]),
        )
        .group_by(ProcessingJob.project_id)
    )
    if filter_by_assignment and actor is not None:
        failed_jobs_stmt = (
            failed_jobs_stmt.join(
                SourceFileVersion, SourceFileVersion.id == ProcessingJob.source_file_version_id
            )
            .join(Project, Project.id == SourceFileVersion.project_id)
            .where(sfv_assignment_predicate(actor))
        )
    failed_jobs_by_proj = {
        pid: int(cnt)
        for pid, cnt in session.execute(failed_jobs_stmt).all()
        if pid is not None
    }

    seg_agg_stmt = (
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
    )
    if filter_by_assignment and actor is not None:
        seg_agg_stmt = seg_agg_stmt.join(
            Project, Project.id == SourceFileVersion.project_id
        ).where(sfv_assignment_predicate(actor))
    seg_agg_rows = session.execute(seg_agg_stmt).all()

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

    qa_agg_stmt = (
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
    )
    if filter_by_assignment and actor is not None:
        qa_agg_stmt = qa_agg_stmt.join(
            Project, Project.id == SourceFileVersion.project_id
        ).where(sfv_assignment_predicate(actor))
    qa_agg_rows = session.execute(qa_agg_stmt).all()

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
                "qa_settings": normalize_qa_profile(p.qa_settings_json),
                "completion_pct": round(100.0 * conf_segs / tot_segs, 1) if tot_segs else 0.0,
                "created_at": p.created_at.isoformat() if p.created_at else None,
                "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            }
        )
    return out


def serialize_project_summary(
    session: Session,
    project: Project,
    *,
    actor: ActorContext | None = None,
) -> dict[str, Any]:
    return serialize_project_summaries_batch(session, [project], actor=actor)[0]


def _recognize_terms_for_segment_data(
    session: Session,
    project: Project,
    seg_data: Any,
    sfv: SourceFileVersion,
) -> list[Any]:
    """Terminology recognition for parser-provided initial targets (XLIFF import)."""
    cascade = get_project_termbase_cascade(session, project)
    if not cascade:
        return []
    return build_termbase_matcher(
        session,
        termbase_ids=[b.termbase.id for b in cascade],
        source_locale=sfv.source_locale,
        target_locale=sfv.target_locale,
    ).recognize(seg_data.source_plain)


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

    tc_counts_by_doc = {
        did: (int(pending_cnt or 0), int(total_cnt or 0))
        for did, pending_cnt, total_cnt in session.execute(
            select(
                SegmentTrackedChange.document_id,
                func.coalesce(
                    func.sum(case((SegmentTrackedChange.status == "pending", 1), else_=0)),
                    0,
                ),
                func.count(SegmentTrackedChange.id),
            )
            .where(SegmentTrackedChange.document_id.in_(doc_ids))
            .group_by(SegmentTrackedChange.document_id)
        ).all()
    }

    latest_decision_rows = session.scalars(
        select(DocumentReviewDecision)
        .where(DocumentReviewDecision.document_id.in_(doc_ids))
        .order_by(DocumentReviewDecision.created_at.desc())
    ).all()
    latest_decision_by_doc: dict[str, DocumentReviewDecision] = {}
    for dec_row in latest_decision_rows:
        latest_decision_by_doc.setdefault(dec_row.document_id, dec_row)

    user_ids = {
        uid
        for sfv in valid_sfvs
        for uid in (sfv.assigned_translator_id, sfv.assigned_reviewer_id, sfv.approved_by_id)
        if uid
    } | {dec.reviewer_id for dec in latest_decision_by_doc.values() if dec.reviewer_id}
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
        pending_tcs, total_tcs = tc_counts_by_doc.get(doc.id, (0, 0))
        latest_dec = latest_decision_by_doc.get(doc.id)
        src_sha, src_size = arts_by_id.get(sfv.source_artifact_id, ("", 0))
        completion_pct = round((100.0 * completed_segs / total_segs), 1) if total_segs else 0.0
        review_progress_pct = round((100.0 * reviewed_segs / total_segs), 1) if total_segs else 0.0
        lifecycle_summary = derive_document_lifecycle_summary(
            sfv,
            total_segments=total_segs,
            confirmed_segments=completed_segs,
            reviewed_segments=reviewed_segs,
            blocking_qa_count=blocking_count,
            pending_tracked_changes=pending_tcs,
        )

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
            "lifecycle": lifecycle_summary,
            "approved_revision_no": int(sfv.approved_revision_no or 0),
            "approved_decision_id": sfv.approved_decision_id,
            "approved_by_id": sfv.approved_by_id,
            "approved_by_name": users_by_id.get(sfv.approved_by_id or ""),
            "approved_at": sfv.approved_at.isoformat() if sfv.approved_at else None,
            "delivered_revision_no": int(sfv.delivered_revision_no or 0),
            "delivered_at": sfv.delivered_at.isoformat() if sfv.delivered_at else None,
            "acknowledged_at": sfv.acknowledged_at.isoformat() if sfv.acknowledged_at else None,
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
            "review_progress_pct": review_progress_pct,
            "pending_tracked_changes_count": pending_tcs,
            "tracked_changes_count": total_tcs,
            "latest_review_decision": (
                {
                    "id": latest_dec.id,
                    "decision": latest_dec.decision,
                    "reviewer_id": latest_dec.reviewer_id,
                    "reviewer_name": users_by_id.get(latest_dec.reviewer_id or "", "System"),
                    "reason": latest_dec.reason,
                    "overridden_qa_count": latest_dec.overridden_qa_count,
                    "approved_revision_no": int(latest_dec.approved_revision_no or 0),
                    "content_sha256": latest_dec.content_sha256,
                    "created_at": latest_dec.created_at.isoformat() if latest_dec.created_at else None,
                }
                if latest_dec is not None
                else None
            ),
            "part_inventory": doc.part_inventory_json or [],
            "warnings": doc.warnings_json or [],
            "stats": doc.stats_json or {},
            "pdf_meta": (
                {
                    "page_count": int((doc.stats_json or {}).get("page_count") or len(doc.part_inventory_json or [])),
                    "overall_provenance": str((doc.stats_json or {}).get("pdf_provenance") or "native"),
                    "extraction_mode": str((doc.stats_json or {}).get("pdf_extraction_mode") or "auto"),
                    "native_pages_count": int((doc.stats_json or {}).get("native_pages_count") or 0),
                    "ocr_pages_count": int((doc.stats_json or {}).get("ocr_pages_count") or 0),
                    "hybrid_pages_count": int((doc.stats_json or {}).get("hybrid_pages_count") or 0),
                    "unreadable_pages_count": int((doc.stats_json or {}).get("unreadable_pages_count") or 0),
                    "ocr_confidence_mean": (doc.stats_json or {}).get("ocr_confidence_mean"),
                    "output_tier": "pdf_translated_docx",
                }
                if (doc.format or "").lower() == "pdf"
                else None
            ),
            "open_comments_count": open_comments,
            "deliveries_count": deliveries_count,
            "progress": {
                "total_segments": total_segs,
                "total_words": total_words,
                "confirmed_segments": completed_segs,
                "confirmed_words": completed_words,
                "reviewed_segments": reviewed_segs,
                "review_progress_pct": review_progress_pct,
                "translated_or_confirmed_segments": translated_or_better,
                "completion_pct": completion_pct,
                "by_status": by_status,
                "segments_with_blocking_qa": blocking_count,
                "segments_with_warnings": warning_segs,
                "pending_tracked_changes": pending_tcs,
            },
            "created_at": doc.created_at.isoformat() if doc.created_at else None,
            "updated_at": sfv.updated_at.isoformat()
            if sfv.updated_at
            else (doc.created_at.isoformat() if doc.created_at else None),
        }
    return details_by_sfv_id


def get_document_details(session: Session, document_id: str, actor: ActorContext) -> dict[str, Any]:
    doc, sfv = resolve_document_and_version(session, document_id, actor)
    batch = get_documents_details_batch(
        session,
        [sfv],
        actor,
        docs_by_sfv_id={sfv.id: doc},
    )
    if sfv.id not in batch:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Document '{document_id}' not found.",
            http_status=404,
        )
    return batch[sfv.id]


def override_qa_finding(
    session: Session,
    *,
    finding_id: str,
    reason: str,
    actor: ActorContext,
    settings: Settings | None = None,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Allow explicit, audited override of overridable QA warnings/policy findings."""
    ensure_sqlite_immediate_write_tx(session)
    if settings is not None and not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    try:
        clean_reason = reason.strip()
        if len(clean_reason) < 3:
            raise CatDomainError(
                DiagnosticErrorCode.QA_GATE if hasattr(DiagnosticErrorCode, "QA_GATE") else DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "A clear override reason (at least 3 characters) is required for auditability.",
                stage=ProcessingStage.QA_GATE,
            )

        finding_stmt = (
            select(QaFinding)
            .where(QaFinding.id == finding_id)
            .execution_options(populate_existing=True)
        )
        if session.get_bind().dialect.name == "postgresql":
            finding_stmt = finding_stmt.with_for_update()
        with session.no_autoflush:
            finding = session.scalar(finding_stmt)
        if finding is None:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"QA finding '{finding_id}' not found.",
                http_status=404,
            )

        seg: Segment | None = None
        if finding.segment_id:
            seg_stmt = (
                select(Segment)
                .where(Segment.id == finding.segment_id)
                .execution_options(populate_existing=True)
            )
            if session.get_bind().dialect.name == "postgresql":
                seg_stmt = seg_stmt.with_for_update()
            with session.no_autoflush:
                seg = session.scalar(seg_stmt)

        if seg is not None:
            doc_row, sfv_row, _proj_row = assert_segment_access(
                session, seg, actor, rollback_on_error=True
            )
            assert_document_mutable_for_edit(
                session, sfv_row, document_id=doc_row.id, rollback_on_error=True
            )
        else:
            doc_row, sfv_row = resolve_document_and_version(session, finding.document_id, actor)
            assert_document_mutable_for_edit(
                session, sfv_row, document_id=doc_row.id, rollback_on_error=True
            )

        if not finding.can_override:
            raise CatDomainError(
                DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
                f"QA rule '{finding.rule_id}' protects structural/XML integrity and cannot be overridden.",
                stage=ProcessingStage.QA_GATE,
                http_status=422,
                recovery_hint="Fix the broken inline tag, placeholder, or illegal character in the segment.",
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
    except Exception:
        session.rollback()
        raise

    return {
        "finding_id": finding.id,
        "rule_id": finding.rule_id,
        "overridden": True,
        "override_reason": finding.override_reason,
    }


def export_document_native(
    session: Session,
    *,
    document_id: str,
    require_all_confirmed: bool = False,
    notes: str = "",
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> tuple[Artifact, bytes, dict[str, Any]]:
    """Gate QA, verify source hash, reconstruct native format deliverable, validate, and persist artifact."""
    doc, sfv = resolve_document_and_version(session, document_id, actor)

    source_artifact = session.get(Artifact, sfv.source_artifact_id)
    assert source_artifact is not None

    started = utcnow()
    detected_fmt = (sfv.detected_format or doc.format or "docx").strip().lower()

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
            statuses=[s.status for s in segs_by_node.get(nd.id, [])],
        )
        for nd in nodes
    ]

    # Verify and pin immutable source artifact SHA-256 on disk across full package reconstruction
    with store.pinned_verified_path(source_artifact) as verified_src_path:
        summary = reconstruct_document_package(
            verified_src_path,
            export_inputs,
            detected_format=detected_fmt,
            filename=sfv.logical_filename,
            target_locale=sfv.target_locale,
            settings=settings,
        )

    stem = sfv.logical_filename.rsplit(".", 1)[0] if "." in sfv.logical_filename else sfv.logical_filename
    out_ext = summary.canonical_extension or FORMAT_CANONICAL_EXTENSIONS.get(detected_fmt, ".docx")
    export_filename = f"{stem}_{sfv.target_locale}{out_ext}"
    staged_out = store.stage_bytes(summary.output_bytes, export_filename)
    export_artifact = store.promote_staged_blob(
        session,
        staged_out,
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        kind="export",
        media_type=summary.media_type,
        lifecycle_state="stored",
    )

    # Quality counters are *findings counts*, derived from the persisted QA state of exactly the
    # segments this export wrote (`blocking_segments` is empty — the gate above is what empties
    # it). They are recorded together with an explicit gate record, because a count of zero on
    # its own cannot distinguish "evaluated, nothing found" from "never evaluated", and a client
    # reading only the counters would be entitled to assume the stronger claim.
    open_warnings_total = sum(s.qa_warning_count for s in segments)
    blocking_errors_total = len(blocking_segments)
    export_validation_report = dict(summary.validation_report)
    export_validation_report[QA_GATE_KEY] = {
        "executed": True,
        "source": QA_GATE_SOURCE,
        "evaluated_segments": len(segments),
        "blocking_errors": blocking_errors_total,
        "advisory_warnings": open_warnings_total,
    }
    delivery = ExportDelivery(
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        document_id=doc.id,
        source_file_version_id=sfv.id,
        artifact_id=export_artifact.id,
        export_format=summary.export_format,
        filename=export_filename,
        sha256=export_artifact.sha256,
        size_bytes=len(summary.output_bytes),
        exported_by=actor.user_id,
        qa_errors_count=blocking_errors_total,
        qa_warnings_count=open_warnings_total,
        validation_json=export_validation_report,
        notes=notes.strip(),
    )
    session.add(delivery)
    session.flush()

    report_meta = {
        "delivery_id": delivery.id,
        "export_format": summary.export_format,
        "export_artifact_id": export_artifact.id,
        "export_filename": export_filename,
        "export_sha256": export_artifact.sha256,
        "source_sha256_verified": source_artifact.sha256,
        "modified_parts": summary.modified_parts,
        "reconstructed_paragraphs": summary.reconstructed_paragraphs,
        "untouched_parts_count": summary.untouched_parts_count,
        "validation": summary.validation_report,
    }

    # XLIFF deliverables use export_format='xliff12' (delivery constraint) while the
    # job taxonomy uses the long-standing 'export_xliff' job type.
    # Reuse existing job taxonomy entries: XLIFF deliverables use 'export_xliff'
    # (delivery format 'xliff12'); YAML / gettext PO / .NET RESX / SDLXLIFF / XLIFF 2.0
    # deliverables use the generic 'export_document' (avoids an extra check-constraint
    # migration for job types).
    job_type_name = {
        "xliff12": "export_xliff",
        "yaml": "export_document",
        "po": "export_document",
        "pot": "export_document",
        "resx": "export_document",
        "android_resources": "export_document",
        "apple_strings": "export_document",
        "apple_stringsdict": "export_document",
        "xcstrings": "export_document",
        "sdlxliff": "export_document",
        "mqxliff": "export_document",
        "mxliff": "export_document",
        "txlf": "export_document",
        "xliff2": "export_document",
        "xliff21": "export_document",
        "xliff22": "export_document",
    }.get(summary.export_format, f"export_{summary.export_format}")
    audit_action_name = (
        "document.exported_docx"
        if summary.export_format == "docx"
        else f"document.exported_{summary.export_format}"
    )

    job = ProcessingJob(
        organisation_id=actor.organisation_id,
        project_id=sfv.project_id,
        source_file_version_id=sfv.id,
        job_type=job_type_name,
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
        action=audit_action_name,
        entity_type="artifact",
        entity_id=export_artifact.id,
        summary=f"Exported validated deliverable '{export_filename}'.",
        metadata=report_meta,
    )
    # Phase 25 — queued in the same transaction as the artefact, so a receiver is never told about an export that
    # did not commit.
    publish_document_exported(
        session,
        organisation_id=actor.organisation_id,
        document_id=document_id,
        project_id=sfv.project_id,
        artifact_id=export_artifact.id,
        filename=export_filename,
        sha256=export_artifact.sha256,
    )
    session.commit()
    return export_artifact, summary.output_bytes, report_meta


# Backward-compatible alias for callers importing `export_document_docx`
export_document_docx = export_document_native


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
    blocking_errors_total = sum(1 for s in segments if s.has_blocking_qa)
    warning_total = sum(s.qa_warning_count for s in segments)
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
        qa_errors_count=blocking_errors_total,
        qa_warnings_count=warning_total,
        validation_json={
            "valid": True,
            "format": "OASIS XLIFF 1.2",
            QA_GATE_KEY: {
                "executed": True,
                "source": QA_GATE_SOURCE,
                "evaluated_segments": len(segments),
                "blocking_errors": blocking_errors_total,
                "advisory_warnings": warning_total,
            },
        },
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
    assert_document_mutable_for_edit(session, sfv, document_id=doc.id)
    project = session.get(Project, sfv.project_id)
    assert project is not None

    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .options(selectinload(Segment.inline_tags))
        .order_by(Segment.ordinal.asc())
    ).all()
    segments_by_id = {s.id: s for s in segments}

    tb_cascade = get_project_termbase_cascade(session, project)
    term_matcher = build_termbase_matcher(
        session,
        termbase_ids=[b.termbase.id for b in tb_cascade],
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
            qa_settings=project.qa_settings_json,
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
    inconsistencies = evaluate_document_inconsistencies(
        pairs,
        qa_settings=project.qa_settings_json,
    )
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
                if iss.severity == "error":
                    seg_obj.has_blocking_qa = True
                else:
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


_ANALYSIS_BAND_SPECS: tuple[tuple[str, str, float], ...] = (
    ("context_101", "101% Context Match", 0.0),
    ("exact_100", "100% Exact Match", 0.10),
    ("repetitions", "Internal Repetitions", 0.15),
    ("fuzzy_95_99", "95% – 99% High Fuzzy", 0.25),
    ("fuzzy_85_94", "85% – 94% Medium Fuzzy", 0.50),
    ("fuzzy_75_84", "75% – 84% Low Fuzzy", 0.75),
    ("no_match", "No Match (< 75%)", 1.00),
)


def analyze_document_tm_leverage(
    session: Session,
    *,
    document_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    """Compute enterprise CAT match-band word/segment scoping analysis across the Project TM cascade."""
    doc, sfv = resolve_document_and_version(session, document_id, actor)
    project = session.get(Project, sfv.project_id)
    assert project is not None

    segments = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .order_by(Segment.ordinal.asc())
    ).all()

    tm_cascade = get_project_tm_cascade(session, project)
    band_seg_counts: dict[str, int] = {b: 0 for b, _, _ in _ANALYSIS_BAND_SPECS}
    band_word_counts: dict[str, int] = {b: 0 for b, _, _ in _ANALYSIS_BAND_SPECS}

    # Cache fuzzy lookup per unique (source_hash, tag_signature) to avoid repeated work on repetitions
    best_non_context_cache: dict[tuple[str, str], tuple[int, str]] = {}
    seen_in_doc: set[tuple[str, str]] = set()

    total_words = 0
    confirmed_segments = 0
    confirmed_words = 0

    for seg in segments:
        words = int(seg.word_count or 0)
        total_words += words
        if seg.status in {"confirmed", "reviewed", "locked"}:
            confirmed_segments += 1
            confirmed_words += words

        rep_key = (seg.source_hash, seg.tag_signature)
        is_subsequent_occ = rep_key in seen_in_doc
        seen_in_doc.add(rep_key)

        top_score = 0
        top_band = "none"
        if tm_cascade:
            # Context 101% depends on context_hash, so check cascade when needed; cache fuzzy <100%
            cached = best_non_context_cache.get(rep_key)
            hits = lookup_tm_matches_cascade(
                session,
                bindings=tm_cascade,
                source_locale=sfv.source_locale,
                target_locale=sfv.target_locale,
                source_text=seg.source_text,
                source_plain=seg.source_plain,
                context_hash=seg.context_hash,
                min_score=75,
                max_results=1,
            ) if (cached is None or cached[0] >= 99) else []

            if hits:
                top_score = hits[0].score
                top_band = hits[0].match_band
                if top_score < 101:
                    best_non_context_cache[rep_key] = (top_score, top_band)
            elif cached is not None:
                top_score, top_band = cached
            else:
                best_non_context_cache[rep_key] = (0, "none")

        if top_score >= 101 and top_band == "context_101":
            bucket = "context_101"
        elif top_score >= 100 and top_band == "exact_100":
            bucket = "exact_100"
        elif is_subsequent_occ:
            bucket = "repetitions"
        elif top_score >= 95:
            bucket = "fuzzy_95_99"
        elif top_score >= 85:
            bucket = "fuzzy_85_94"
        elif top_score >= 75:
            bucket = "fuzzy_75_84"
        else:
            bucket = "no_match"

        band_seg_counts[bucket] += 1
        band_word_counts[bucket] += words

    weighted_words = 0.0
    bands_payload: list[dict[str, Any]] = []
    leveraged_words = 0
    for band_key, label, weight in _ANALYSIS_BAND_SPECS:
        w_cnt = band_word_counts[band_key]
        s_cnt = band_seg_counts[band_key]
        weighted_words += w_cnt * weight
        if band_key != "no_match":
            leveraged_words += w_cnt
        pct = round((w_cnt / total_words) * 100.0, 1) if total_words > 0 else 0.0
        bands_payload.append(
            {
                "band": band_key,
                "label": label,
                "weight": weight,
                "segments": s_cnt,
                "words": w_cnt,
                "pct_words": pct,
            }
        )

    leverage_pct = round((leveraged_words / total_words) * 100.0, 1) if total_words > 0 else 0.0

    return {
        "document_id": doc.id,
        "source_file_version_id": sfv.id,
        "filename": sfv.logical_filename,
        "source_locale": sfv.source_locale,
        "target_locale": sfv.target_locale,
        "total_segments": len(segments),
        "total_words": total_words,
        "confirmed_segments": confirmed_segments,
        "confirmed_words": confirmed_words,
        "leveraged_words": leveraged_words,
        "tm_leverage_pct": leverage_pct,
        "weighted_effort_words": round(weighted_words, 1),
        "tm_bindings_used": [
            {
                "tm_id": b.tm.id,
                "name": b.tm.name,
                "priority": b.priority,
                "penalty": b.penalty,
                "is_writable": b.is_writable,
            }
            for b in tm_cascade
        ],
        "bands": bands_payload,
    }


def pretranslate_document_from_tm(
    session: Session,
    *,
    document_id: str,
    min_score: int = 100,
    confirm_exact: bool = False,
    overwrite_drafts: bool = False,
    propagate_repetitions: bool = True,
    actor: ActorContext,
    settings: Settings | None = None,
    _actor_revalidated: bool = False,
) -> dict[str, Any]:
    """Batch pre-translate eligible segments from the Project TM cascade with inline-tag & QA safety."""
    ensure_sqlite_immediate_write_tx(session)
    if settings is not None and not _actor_revalidated:
        actor = revalidate_live_actor(session, actor, settings)

    try:
        is_pg = session.get_bind().dialect.name == "postgresql"
        doc, sfv = resolve_document_and_version(
            session,
            document_id,
            actor,
            refresh_existing=True,
            lock_sfv_for_update=True,
        )
        assert_document_mutable_for_edit(
            session,
            sfv,
            document_id=doc.id,
            rollback_on_error=True,
        )
        if sfv.workflow_status == "approved":
            raise CatDomainError(
                DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
                "Cannot pre-translate an approved document. Reopen workflow to translation first.",
                http_status=409,
            )

        with session.no_autoflush:
            project = session.scalar(
                select(Project)
                .where(Project.id == sfv.project_id)
                .execution_options(populate_existing=True)
            )
            assert project is not None

            eff_min_score = max(50, min(101, int(min_score)))
            tm_cascade = get_project_tm_cascade(session, project)
            if not tm_cascade:
                return {
                    "document_id": doc.id,
                    "min_score": eff_min_score,
                    "segments_examined": 0,
                    "segments_pretranslated": 0,
                    "confirmed_count": 0,
                    "draft_count": 0,
                    "skipped_locked_or_confirmed": 0,
                }

            seg_stmt = (
                select(Segment)
                .where(Segment.document_id == doc.id)
                .options(selectinload(Segment.inline_tags), selectinload(Segment.qa_findings))
                .order_by(Segment.ordinal.asc())
                .execution_options(populate_existing=True)
            )
            if is_pg:
                seg_stmt = seg_stmt.with_for_update()
            segments = session.scalars(seg_stmt).all()

            tb_cascade = get_project_termbase_cascade(session, project)
            term_matcher = build_termbase_matcher(
                session,
                termbase_ids=[b.termbase.id for b in tb_cascade],
                source_locale=sfv.source_locale,
                target_locale=sfv.target_locale,
            )

        eligible_statuses = {"untranslated", "draft"} if overwrite_drafts else {"untranslated"}
        batch_idem = f"pretrans:{uuid.uuid4().hex[:16]}"
        now_ts = utcnow()

        examined = 0
        pretranslated = 0
        confirmed_cnt = 0
        draft_cnt = 0
        skipped = 0

        rep_propagation_cache: dict[tuple[str, str], tuple[str, int, str]] = {}

        for seg in segments:
            if seg.status not in eligible_statuses:
                skipped += 1
                continue
            examined += 1

            with session.no_autoflush:
                hits = lookup_tm_matches_cascade(
                    session,
                    bindings=tm_cascade,
                    source_locale=sfv.source_locale,
                    target_locale=sfv.target_locale,
                    source_text=seg.source_text,
                    source_plain=seg.source_plain,
                    context_hash=seg.context_hash,
                    min_score=eff_min_score,
                    max_results=1,
                )

            chosen_target: str | None = None
            chosen_score = 0
            chosen_band = "fuzzy"
            chosen_tm_name = ""

            if hits:
                best = hits[0]
                chosen_target = best.target_text
                chosen_score = best.score
                chosen_band = best.match_band
                chosen_tm_name = best.tm_name
                if propagate_repetitions:
                    rep_propagation_cache[(seg.source_hash, seg.tag_signature)] = (
                        chosen_target,
                        chosen_score,
                        chosen_tm_name,
                    )
            elif propagate_repetitions and (seg.source_hash, seg.tag_signature) in rep_propagation_cache:
                chosen_target, chosen_score, chosen_tm_name = rep_propagation_cache[
                    (seg.source_hash, seg.tag_signature)
                ]
                chosen_band = "exact_100" if chosen_score >= 100 else "fuzzy"

            if not chosen_target or not chosen_target.strip():
                continue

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
            tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}

            # If fuzzy match omits required inline tags from source, never corrupt syntax; keep valid text
            ast, ast_issues = parse_tagged_text_to_ast(chosen_target)
            if ast is None or ast_issues:
                # Strip to plain text if imported TM text had non-matching raw brackets
                chosen_target = render_plain_text(chosen_target, {})

            tag_issues = validate_target_tags(tag_specs, chosen_target)
            has_tag_errors = any(ti.severity == "error" for ti in tag_issues)

            can_confirm_candidate = (
                confirm_exact
                and chosen_score >= 100
                and chosen_band in {"context_101", "exact_100"}
                and not has_tag_errors
            )

            term_hits = term_matcher.recognize(seg.source_plain)
            qa_issues = evaluate_segment_qa(
                source_text=seg.source_text,
                source_plain=seg.source_plain,
                target_text=chosen_target,
                source_tags=tag_specs,
                source_locale=sfv.source_locale,
                target_locale=sfv.target_locale,
                recognized_terms=term_hits,
                require_non_empty=can_confirm_candidate,
                qa_settings=project.qa_settings_json,
            )
            has_blocking = any(i.severity == "error" for i in qa_issues)
            warn_count = sum(1 for i in qa_issues if i.severity == "warning")

            eff_status = "confirmed" if (can_confirm_candidate and not has_blocking) else "draft"
            if eff_status == "confirmed":
                confirmed_cnt += 1
            else:
                draft_cnt += 1

            target_plain = render_plain_text(chosen_target, tag_lookup)
            new_rev = seg.current_revision_no + 1
            session.add(
                SegmentRevision(
                    segment_id=seg.id,
                    revision_no=new_rev,
                    based_on_revision_no=seg.current_revision_no,
                    target_text=chosen_target,
                    target_plain=target_plain,
                    tag_snapshot_json=extract_tag_tokens_snapshot(chosen_target),
                    status=eff_status,
                    origin="tm",
                    author_id=actor.user_id,
                    idempotency_key=f"{batch_idem}:{seg.id}",
                    comment=f"Pre-translated ({chosen_score}%) from TM '{chosen_tm_name or 'Project TM'}'",
                    created_at=now_ts,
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
                        revision_no=new_rev,
                        rule_id=iss.rule_id,
                        severity=iss.severity,
                        scope=iss.scope,
                        can_override=iss.can_override,
                        overridden=False,
                        message=iss.message,
                        details_json=iss.details,
                        created_at=now_ts,
                    )
                )

            seg.current_revision_no = new_rev
            seg.current_target_text = chosen_target
            seg.current_target_plain = target_plain
            seg.status = eff_status
            seg.has_blocking_qa = has_blocking
            seg.qa_warning_count = warn_count
            seg.updated_at = now_ts
            pretranslated += 1

        if pretranslated > 0:
            session.flush()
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
                            created_at=now_ts,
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

            sfv.updated_at = now_ts
            project.updated_at = now_ts
            record_audit_event(
                session,
                organisation_id=actor.organisation_id,
                project_id=project.id,
                actor_id=actor.user_id,
                action="document.pretranslated",
                entity_type="document",
                entity_id=doc.id,
                summary=(
                    f"Pre-translated {pretranslated} segment(s) ({confirmed_cnt} confirmed, {draft_cnt} draft, "
                    f"threshold >= {eff_min_score}%) in '{sfv.logical_filename}'."
                ),
                metadata={
                    "min_score": eff_min_score,
                    "confirm_exact": confirm_exact,
                    "overwrite_drafts": overwrite_drafts,
                    "segments_pretranslated": pretranslated,
                    "confirmed_count": confirmed_cnt,
                    "draft_count": draft_cnt,
                    "actor_name": actor.display_name,
                    "actor_role": actor.role,
                },
            )
            session.commit()

        return {
            "document_id": doc.id,
            "min_score": eff_min_score,
            "segments_examined": examined,
            "segments_pretranslated": pretranslated,
            "confirmed_count": confirmed_cnt,
            "draft_count": draft_cnt,
            "skipped_locked_or_confirmed": skipped,
        }
    except Exception:
        session.rollback()
        raise
