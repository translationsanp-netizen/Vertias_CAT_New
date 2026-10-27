"""Document ingestion, version leverage, QA override governance, and export service."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    Artifact,
    DocumentModel,
    DocumentNode,
    InlineTag,
    ProcessingJob,
    Project,
    QaFinding,
    Segment,
    SegmentRevision,
    SourceFileVersion,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import extract_tag_tokens_snapshot
from app.filters.docx.exporter import NodeExportInput, reconstruct_docx_package
from app.filters.docx.parser import parse_docx_package
from app.interchange.xliff import export_document_xliff12
from app.security.auth import ActorContext
from app.services.audit_service import record_audit_event
from app.storage.artifacts import LocalImmutableArtifactStore, sanitize_display_filename

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def ingest_docx_into_project(
    session: Session,
    *,
    project_id: str,
    file_bytes: bytes,
    filename: str,
    extraction_options: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    actor: ActorContext,
    store: LocalImmutableArtifactStore,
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
        for nd_data in parsed.nodes:
            node_row = DocumentNode(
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
            session.add(node_row)
            session.flush()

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

                seg_row = Segment(
                    organisation_id=actor.organisation_id,
                    project_id=project.id,
                    document_id=doc_model.id,
                    node_id=node_row.id,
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
                )
                session.add(seg_row)
                session.flush()

                for seq_no, tspec in enumerate(seg_data.tags, 1):
                    session.add(
                        InlineTag(
                            segment_id=seg_row.id,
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
                    session.add(
                        SegmentRevision(
                            segment_id=seg_row.id,
                            revision_no=1,
                            based_on_revision_no=0,
                            target_text=init_target,
                            target_plain=init_plain,
                            tag_snapshot_json=extract_tag_tokens_snapshot(init_target),
                            status=init_status,
                            origin="leverage",
                            author_id=actor.user_id,
                            idempotency_key=f"leverage:{sfv.id}:{seg_row.id}",
                            comment=f"Carried over from v{next_version_no - 1}",
                        )
                    )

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
            project_id=project.id,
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


def get_document_details(session: Session, document_id: str, actor: ActorContext) -> dict[str, Any]:
    doc = session.get(DocumentModel, document_id)
    if doc is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Document '{document_id}' not found.",
            http_status=404,
        )
    sfv = session.get(SourceFileVersion, doc.source_file_version_id)
    assert sfv is not None
    if sfv.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Access denied to document.",
            http_status=403,
        )

    status_rows = session.execute(
        select(Segment.status, func.count(Segment.id), func.coalesce(func.sum(Segment.word_count), 0))
        .where(Segment.document_id == doc.id)
        .group_by(Segment.status)
    ).all()
    by_status = {st: {"segments": int(cnt), "words": int(words)} for st, cnt, words in status_rows}
    total_segs = sum(v["segments"] for v in by_status.values())
    total_words = sum(v["words"] for v in by_status.values())
    completed_segs = sum(
        by_status.get(s, {"segments": 0})["segments"]
        for s in ("confirmed", "reviewed", "locked")
    )
    translated_or_better = sum(
        by_status.get(s, {"segments": 0})["segments"]
        for s in ("translated", "confirmed", "reviewed", "locked")
    )

    blocking_count = session.scalar(
        select(func.count(Segment.id)).where(
            Segment.document_id == doc.id,
            Segment.has_blocking_qa.is_(True),
        )
    ) or 0
    warning_segs = session.scalar(
        select(func.count(Segment.id)).where(
            Segment.document_id == doc.id,
            Segment.qa_warning_count > 0,
        )
    ) or 0

    return {
        "id": doc.id,
        "project_id": sfv.project_id,
        "source_file_version_id": sfv.id,
        "filename": sfv.logical_filename,
        "version_number": sfv.version_number,
        "state": sfv.state,
        "format": doc.format,
        "filter_id": sfv.filter_id,
        "filter_version": sfv.filter_version,
        "segmentation_profile_version": sfv.segmentation_profile_version,
        "source_locale": sfv.source_locale,
        "target_locale": sfv.target_locale,
        "warnings": doc.warnings_json or [],
        "progress": {
            "total_segments": total_segs,
            "total_words": total_words,
            "confirmed_segments": completed_segs,
            "translated_or_confirmed_segments": translated_or_better,
            "completion_pct": round((100.0 * completed_segs / total_segs), 1) if total_segs else 0.0,
            "by_status": by_status,
            "segments_with_blocking_qa": int(blocking_count),
            "segments_with_warnings": int(warning_segs),
        },
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
    }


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
    actor: ActorContext,
    store: LocalImmutableArtifactStore,
    settings: Settings,
) -> tuple[Artifact, bytes, dict[str, Any]]:
    """Gate QA, verify source hash, reconstruct .docx, validate OPC package, and persist artifact."""
    doc = session.get(DocumentModel, document_id)
    if doc is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Document '{document_id}' not found.",
            http_status=404,
        )
    sfv = session.get(SourceFileVersion, doc.source_file_version_id)
    assert sfv is not None
    if sfv.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Access denied.",
            http_status=403,
        )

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

    # Verify immutable source artifact SHA-256 on disk before reading
    verified_src_path = store.resolve_verified_path(source_artifact)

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

    report_meta = {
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
    store: LocalImmutableArtifactStore,
) -> tuple[Artifact, bytes]:
    doc = session.get(DocumentModel, document_id)
    if doc is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Document '{document_id}' not found.",
            http_status=404,
        )
    sfv = session.get(SourceFileVersion, doc.source_file_version_id)
    assert sfv is not None
    if sfv.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Access denied.",
            http_status=403,
        )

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
