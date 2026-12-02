"""Enterprise Delivery Management, Streaming Package Builder, Client Handover & Document Lifecycle Service.

Implements Release 2 Increment 3:
- Single-document and multi-document controlled delivery package assembly
- State machine: prepared -> ready -> delivered -> acknowledged -> revised
- Exact revision-to-delivery cryptographic watermarking (blocks unapproved, outdated, and superseded versions)
- Controlled re-delivery requiring a fresh approved revision or superseded approved file version
- Disk-streamed ZIP + JSON/text delivery manifest assembly over ArtifactStore (Local & Cloudflare R2)
- Strict client portal isolation (zero exposure of internal notes, reviewer comments, or internal discussions)
- Batched SQL operational delivery reporting preserving Release 1 query budgets
"""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import shutil
import tempfile
from typing import Any, BinaryIO
import uuid
import zipfile

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    Artifact,
    DeliveryLifecycleEvent,
    DeliveryPackage,
    DeliveryPackageItem,
    DocumentModel,
    DocumentReviewDecision,
    ExportDelivery,
    Notification,
    Organisation,
    PdfDocumentPage,
    ProcessingJob,
    Project,
    ProjectClientMembership,
    Segment,
    SegmentRevision,
    SegmentTrackedChange,
    SourceFileVersion,
    User,
    VisualPreviewPage,
    VisualPreviewRender,
    ensure_utc,
    utcnow,
)
from app.domain.delivery_attestation import (
    ATTESTATION_ARCHIVE_PATH,
    MEMBER_ROLE_DELIVERABLE,
    MEMBER_ROLE_SUPPORTING,
    SignedMember,
    utc_timestamp,
)
from app.domain.delivery_evidence import (
    EVIDENCE_NOTES,
    EVIDENCE_SCHEMA_VERSION,
    MANIFEST_SCHEMA_VERSION,
    build_assembly_check,
    build_document_evidence,
    build_package_check,
    summarize,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.lifecycle import (
    compute_document_content_sha256,
    derive_document_lifecycle_summary,
)
from app.api_platform.events import publish_delivery_published
from app.security.auth import ActorContext, require_roles
from app.security.permissions import (
    ELIGIBLE_DELIVERY_RECIPIENT_ROLES,
    emit_org_notification,
    is_org_manager,
    is_platform_operator,
    is_project_accessible_to_actor,
    is_sfv_accessible_to_actor,
    is_sfv_reviewer_assigned,
    require_project_management_permission,
    require_review_permission,
    validate_org_user_assignment,
)
from app.services.audit_service import record_audit_event
from app.services.delivery_attestation_service import (
    describe_attestation_for_client,
    load_attestation_bytes,
    persist_attestation,
    public_key_document_for_package,
    self_verify_assembled_package,
    sign_package_contents,
)
from app.services.document_service import (
    export_document_native,
    export_document_xliff_package,
    get_document_details,
    resolve_document_and_version,
)
from app.storage.artifacts import ArtifactStore, sanitize_display_filename

ALLOWED_SUPPORTING_EXTENSIONS = {
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".markdown": "text/markdown; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
DISALLOWED_MACRO_OR_EXEC_EXTENSIONS = {
    ".docm",
    ".xlsm",
    ".pptm",
    ".dotm",
    ".exe",
    ".dll",
    ".bat",
    ".cmd",
    ".sh",
    ".ps1",
    ".js",
    ".msi",
}


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return ensure_utc(dt).isoformat()


def _load_users_by_id(session: Session, user_ids: set[str]) -> dict[str, User]:
    clean_ids = {uid for uid in user_ids if uid}
    if not clean_ids:
        return {}
    return {
        u.id: u
        for u in session.scalars(select(User).where(User.id.in_(clean_ids))).all()
    }


def _load_export_deliveries_for_items(
    session: Session,
    *,
    organisation_id: str,
    items: list[DeliveryPackageItem],
) -> dict[str, ExportDelivery]:
    """Load the persisted export validation rows linked to a package's items (tenant-scoped)."""
    ids = {it.export_delivery_id for it in items if it.export_delivery_id}
    if not ids:
        return {}
    return {
        row.id: row
        for row in session.scalars(
            select(ExportDelivery).where(
                ExportDelivery.id.in_(ids),
                ExportDelivery.organisation_id == organisation_id,
            )
        ).all()
    }


def _document_evidence_block(
    item: DeliveryPackageItem,
    export_rows: dict[str, ExportDelivery],
) -> dict[str, Any]:
    """Evidence block for one packaged deliverable, derived only from the persisted row."""
    row = export_rows.get(item.export_delivery_id or "")
    return build_document_evidence(
        validation_report=row.validation_json if row is not None else None,
        quality_errors=row.qa_errors_count if row is not None else 0,
        quality_warnings=row.qa_warnings_count if row is not None else 0,
        recorded_at=row.created_at if row is not None else None,
        export_format=row.export_format if row is not None else item.file_format,
        file_format=item.file_format,
        has_linked_export=row is not None,
    )


def _next_delivery_reference(session: Session, organisation_id: str, now_ts: datetime) -> str:
    year = now_ts.year
    prefix = f"DLV-{year}-"
    existing_refs = session.scalars(
        select(DeliveryPackage.delivery_ref).where(
            DeliveryPackage.organisation_id == organisation_id,
            DeliveryPackage.delivery_ref.like(f"{prefix}%"),
        )
    ).all()
    max_seq = 0
    for ref in existing_refs:
        tail = ref.removeprefix(prefix).split("-R", 1)[0]
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    return f"{prefix}{max_seq + 1:04d}"


def _derive_revision_reference(
    session: Session,
    organisation_id: str,
    prior_pkg: DeliveryPackage,
) -> tuple[str, int]:
    base_ref = prior_pkg.delivery_ref.split("-R", 1)[0]
    next_rev = int(prior_pkg.revision_number or 1) + 1
    candidate = f"{base_ref}-R{next_rev}"
    while (
        session.scalar(
            select(DeliveryPackage.id).where(
                DeliveryPackage.organisation_id == organisation_id,
                DeliveryPackage.delivery_ref == candidate,
            )
        )
        is not None
    ):
        next_rev += 1
        candidate = f"{base_ref}-R{next_rev}"
    return candidate, next_rev


def _disambiguate_archive_filename(used_names: set[str], preferred_name: str) -> str:
    safe_base = sanitize_display_filename(preferred_name)
    if safe_base not in used_names:
        used_names.add(safe_base)
        return safe_base
    stem, dot, ext = safe_base.rpartition(".")
    if not dot:
        stem, ext = safe_base, ""
    idx = 2
    while True:
        cand = f"{stem}_{idx}.{ext}" if ext else f"{stem}_{idx}"
        if cand not in used_names:
            used_names.add(cand)
            return cand
        idx += 1


def _verify_document_ready_for_delivery_packaging(
    session: Session,
    *,
    doc: DocumentModel,
    sfv: SourceFileVersion,
) -> tuple[DocumentReviewDecision, str, dict[str, Any], int]:
    """Enforce strict approval, non-superseded version, QA gate, and live revision watermark."""
    if sfv.state == "superseded":
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_VERSION_SUPERSEDED,
            (
                f"Cannot package '{sfv.logical_filename}' v{sfv.version_number}: "
                "this file version has been superseded by a newer uploaded version."
            ),
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
            recovery_hint="Select the active ready version after it completes review and approval.",
            diagnostics={
                "document_id": doc.id,
                "source_file_version_id": sfv.id,
                "version_number": sfv.version_number,
                "state": sfv.state,
            },
        )

    if sfv.state != "ready":
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_DOCUMENT_NOT_APPROVED,
            (
                f"Cannot package '{sfv.logical_filename}': version state is '{sfv.state}' "
                "(expected 'ready' and 'approved')."
            ),
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
        )

    if sfv.workflow_status not in {"approved", "delivered", "acknowledged"}:
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_DOCUMENT_NOT_APPROVED,
            (
                f"Cannot include '{sfv.logical_filename}' v{sfv.version_number} in a final delivery package: "
                f"current workflow status is '{sfv.workflow_status}' (must be 'approved')."
            ),
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
            recovery_hint="Complete linguistic review and record formal approval before creating a delivery package.",
            diagnostics={
                "document_id": doc.id,
                "filename": sfv.logical_filename,
                "workflow_status": sfv.workflow_status,
            },
        )

    decision_row: DocumentReviewDecision | None = None
    if sfv.approved_decision_id:
        decision_row = session.get(DocumentReviewDecision, sfv.approved_decision_id)
    if decision_row is None:
        decision_row = session.scalar(
            select(DocumentReviewDecision)
            .where(
                DocumentReviewDecision.document_id == doc.id,
                DocumentReviewDecision.source_file_version_id == sfv.id,
                DocumentReviewDecision.decision == "approved",
            )
            .order_by(DocumentReviewDecision.created_at.desc())
        )
    if decision_row is None or decision_row.decision != "approved":
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_DOCUMENT_NOT_APPROVED,
            (
                f"Cannot package '{sfv.logical_filename}': no valid approval decision record exists "
                "for this document version."
            ),
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
            recovery_hint="Submit an audited reviewer approval decision before packaging.",
        )

    segments = list(
        session.scalars(
            select(Segment)
            .where(Segment.document_id == doc.id)
            .options(selectinload(Segment.qa_findings))
            .order_by(Segment.ordinal.asc())
        ).all()
    )
    if not segments:
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_DOCUMENT_NOT_APPROVED,
            f"Document '{sfv.logical_filename}' has zero segments.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
        )

    blocking_ordinals: list[int] = []
    total_words = 0
    for seg in segments:
        total_words += int(seg.word_count or 0)
        active_err = [
            f
            for f in seg.qa_findings
            if f.revision_no == seg.current_revision_no and f.severity == "error" and not f.overridden
        ]
        if seg.has_blocking_qa or active_err:
            blocking_ordinals.append(seg.ordinal)

    if blocking_ordinals:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_BLOCKED_BY_QA,
            (
                f"Cannot package '{sfv.logical_filename}': {len(blocking_ordinals)} segment(s) "
                "have unresolved blocking QA errors."
            ),
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            diagnostics={"blocking_ordinals": blocking_ordinals[:25]},
        )

    pending_tc_count = int(
        session.scalar(
            select(func.count(SegmentTrackedChange.id)).where(
                SegmentTrackedChange.document_id == doc.id,
                SegmentTrackedChange.status == "pending",
            )
        )
        or 0
    )
    if pending_tc_count > 0:
        raise CatDomainError(
            DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
            (
                f"Cannot package '{sfv.logical_filename}': {pending_tc_count} pending reviewer "
                "tracked change(s) have not been resolved."
            ),
            stage=ProcessingStage.QA_GATE,
            http_status=422,
        )

    live_digest, seg_snapshot = compute_document_content_sha256(session, doc.id)
    expected_digest = (sfv.approved_content_sha256 or decision_row.content_sha256 or "").strip()
    if expected_digest:
        if live_digest != expected_digest:
            raise CatDomainError(
                DiagnosticErrorCode.DELIVERY_APPROVAL_OUTDATED,
                (
                    f"Cannot package '{sfv.logical_filename}' v{sfv.version_number}: "
                    "segment translations were modified after approval. Re-approval is required."
                ),
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
                recovery_hint="Review the updated segments and record a new approval decision before packaging.",
                diagnostics={
                    "document_id": doc.id,
                    "approved_content_sha256": expected_digest,
                    "current_content_sha256": live_digest,
                },
            )
    else:
        # Legacy pre-0007 approval row fallback: verify no segment revision occurred after decision timestamp
        latest_seg_rev_ts = session.scalar(
            select(func.max(SegmentRevision.created_at))
            .join(Segment, Segment.id == SegmentRevision.segment_id)
            .where(Segment.document_id == doc.id)
        )
        if (
            latest_seg_rev_ts is not None
            and decision_row.created_at is not None
            and ensure_utc(latest_seg_rev_ts) > ensure_utc(decision_row.created_at)
        ):
            raise CatDomainError(
                DiagnosticErrorCode.DELIVERY_APPROVAL_OUTDATED,
                (
                    f"Cannot package '{sfv.logical_filename}' v{sfv.version_number}: "
                    "segments were edited after approval."
                ),
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
            )
        # Backfill watermark cleanly
        rev_num = max(1, int(sfv.approved_revision_no or decision_row.approved_revision_no or 1))
        decision_row.approved_revision_no = rev_num
        decision_row.content_sha256 = live_digest
        sfv.approved_decision_id = decision_row.id
        sfv.approved_revision_no = rev_num
        sfv.approved_content_sha256 = live_digest
        sfv.approved_by_id = decision_row.reviewer_id
        sfv.approved_at = decision_row.created_at

    return decision_row, live_digest, seg_snapshot, total_words


def _render_manifest_readme_text(manifest: dict[str, Any]) -> str:
    lines = [
        "========================================================================",
        f"TMU CAT STUDIO — VERIFIED DELIVERY PACKAGE ({manifest['delivery_ref']})",
        "========================================================================",
        f"Delivery Reference : {manifest['delivery_ref']}",
        f"Package Revision   : R{manifest['revision_number']}",
        f"Generated At (UTC) : {manifest['package_timestamp']}",
        f"Organisation       : {manifest['organisation_name']}",
        f"Project            : {manifest['project']['name']}",
        f"Client             : {manifest['project']['client_name'] or '—'}",
        f"Language Pair      : {manifest['project']['source_locale']} -> {manifest['project']['target_locale']}",
        f"Prepared By        : {manifest['prepared_by']['display_name']}",
    ]
    recip = manifest.get("recipient") or {}
    if recip.get("name") or recip.get("email"):
        lines.append(
            f"Recipient          : {recip.get('name') or '—'} <{recip.get('email') or '—'}>"
        )
    if manifest.get("supersedes_delivery_ref"):
        lines.append(f"Supersedes Package : {manifest['supersedes_delivery_ref']}")
    if manifest.get("delivery_notes"):
        lines.extend(["", "Handover Notes & Client Instructions:", manifest["delivery_notes"]])

    lines.extend(["", "Approved Deliverables Included:", "-------------------------------"])
    for idx, doc_entry in enumerate(manifest.get("documents", []), start=1):
        appr = doc_entry.get("approval") or {}
        lines.append(
            f"{idx}. {doc_entry['deliverable_filename']} "
            f"(Source: {doc_entry['original_filename']} v{doc_entry['document_version']}, "
            f"Approved Rev r{doc_entry['approved_revision_no']} by {appr.get('approved_by') or 'Reviewer'}, "
            f"{doc_entry['source_locale']} -> {doc_entry['target_locale']}, "
            f"SHA-256: {doc_entry['sha256']})"
        )
    supp = manifest.get("supporting_files") or []
    if supp:
        lines.extend(["", "Supporting Handover Files:", "--------------------------"])
        for idx, s_item in enumerate(supp, start=1):
            lines.append(
                f"{idx}. {s_item['filename']} ({s_item['size_bytes']} bytes, SHA-256: {s_item['sha256']})"
            )

    evidence = manifest.get("evidence_summary") or {}
    if evidence:
        lines.extend(["", "Verification Evidence:", "----------------------"])
        lines.append(
            f"Manifest schema    : {manifest.get('schema_version')} "
            f"(evidence schema {evidence.get('schema_version')})"
        )
        lines.append(
            f"Overall status     : {str(evidence.get('overall_status') or 'unavailable').upper()}"
        )
        lines.append(
            f"Documents validated: {evidence.get('documents_with_evidence', 0)} of "
            f"{evidence.get('documents_total', 0)}"
        )
        for idx, doc_entry in enumerate(manifest.get("documents", []), start=1):
            block = doc_entry.get("validation_evidence") or {}
            counts = block.get("counts") or {}
            if not block.get("available"):
                lines.append(
                    f"{idx}. {doc_entry['deliverable_filename']}: "
                    "no validation evidence recorded."
                )
                continue
            lines.append(
                f"{idx}. {doc_entry['deliverable_filename']}: "
                f"{str(block.get('status') or 'unavailable').upper()} "
                f"({counts.get('passed', 0)} verified, {counts.get('warning', 0)} warning, "
                f"{counts.get('failed', 0)} failed, {counts.get('skipped', 0)} not applicable, "
                f"{counts.get('unavailable', 0)} not recorded)"
            )
        lines.append("")
        lines.append(
            "Checks that are not applicable to a file type, and checks the exporter did not "
            "record, are listed separately in delivery_manifest.json -> documents[] -> "
            "validation_evidence. They are never reported as passed."
        )
    lines.append("")
    return "\n".join(lines)


def _assemble_streaming_delivery_zip_and_manifest(
    session: Session,
    *,
    pkg: DeliveryPackage,
    project: Project,
    org_name: str,
    prepared_by_name: str,
    supersedes_ref: str | None,
    items: list[DeliveryPackageItem],
    store: ArtifactStore,
    now_ts: datetime,
    settings: Settings,
) -> tuple[Artifact, Artifact, dict[str, Any]]:
    """Stream verified artifacts in 64 KiB chunks into a disk-backed ZIP package + JSON manifest.

    When a delivery-attestation signing key is configured, an Ed25519 attestation is produced for
    exactly these bytes, embedded in the archive and persisted as an immutable artifact before the
    ZIP is stored. The assembled archive is then re-verified against that attestation, so a package
    can never be recorded as signed while being unverifiable.
    """
    artifacts_by_id = {
        a.id: a
        for a in session.scalars(
            select(Artifact).where(Artifact.id.in_({it.artifact_id for it in items}))
        ).all()
    }

    export_rows = _load_export_deliveries_for_items(
        session, organisation_id=pkg.organisation_id, items=items
    )

    doc_entries: list[dict[str, Any]] = []
    supporting_entries: list[dict[str, Any]] = []
    for it in items:
        if it.item_kind in {"deliverable", "xliff"}:
            doc_entries.append(
                {
                    "item_id": it.id,
                    "item_kind": it.item_kind,
                    "document_id": it.document_id,
                    "source_file_version_id": it.source_file_version_id,
                    "original_filename": it.logical_filename,
                    "deliverable_filename": it.deliverable_filename,
                    "archive_path": it.archive_member_path,
                    "format": it.file_format,
                    "source_locale": it.source_locale,
                    "target_locale": it.target_locale,
                    "document_version": it.version_number,
                    "approved_revision_no": it.approved_revision_no,
                    "approved_content_sha256": it.approved_content_sha256,
                    "total_segments": it.total_segments,
                    "total_words": it.total_words,
                    "sha256": it.sha256,
                    "size_bytes": it.size_bytes,
                    "approval": {
                        "decision_id": it.approval_decision_id,
                        "approved_by": it.approved_by_name,
                        "approved_at": _iso(it.approved_at),
                    },
                    "validation_evidence": _document_evidence_block(it, export_rows),
                }
            )
        else:
            supporting_entries.append(
                {
                    "item_id": it.id,
                    "filename": it.deliverable_filename,
                    "archive_path": it.archive_member_path,
                    "format": it.file_format,
                    "sha256": it.sha256,
                    "size_bytes": it.size_bytes,
                }
            )

    package_checks = [
        build_assembly_check(
            deliverable_count=sum(1 for it in items if it.item_kind == "deliverable"),
            verified_artifacts=len(artifacts_by_id),
        )
    ]
    evidence_summary: dict[str, Any] = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        **summarize(documents=doc_entries, package_checks=package_checks),
        "checks": package_checks,
        "notes": list(EVIDENCE_NOTES),
    }

    manifest: dict[str, Any] = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "delivery_ref": pkg.delivery_ref,
        "revision_number": pkg.revision_number,
        "supersedes_delivery_ref": supersedes_ref,
        "package_timestamp": _iso(now_ts),
        "organisation_name": org_name,
        "project": {
            "id": project.id,
            "name": project.name,
            "client_name": pkg.client_name or project.client_name,
            "domain": project.domain,
            "source_locale": pkg.source_locale,
            "target_locale": pkg.target_locale,
        },
        "prepared_by": {
            "display_name": prepared_by_name,
        },
        "recipient": {
            "name": pkg.recipient_name,
            "email": pkg.recipient_email,
            "organisation": pkg.recipient_organisation,
        },
        "delivery_notes": pkg.delivery_notes,
        "summary": {
            "document_count": sum(1 for it in items if it.item_kind == "deliverable"),
            "deliverable_files_count": len(doc_entries),
            "supporting_files_count": len(supporting_entries),
            "total_words": sum(it.total_words for it in items if it.item_kind == "deliverable"),
        },
        "documents": doc_entries,
        "supporting_files": supporting_entries,
        # Additive since schema 1.1: schema-1.0 consumers ignore unknown members.
        "evidence_summary": evidence_summary,
    }

    manifest_bytes = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
    readme_bytes = _render_manifest_readme_text(manifest).encode("utf-8")

    manifest_filename = f"{pkg.delivery_ref}_manifest.json"
    staged_manifest = store.stage_bytes(manifest_bytes, manifest_filename)
    manifest_artifact = store.promote_staged_blob(
        session,
        staged_manifest,
        organisation_id=pkg.organisation_id,
        project_id=project.id,
        kind="delivery_manifest",
        media_type="application/json",
        lifecycle_state="stored",
    )

    # ── Phase 16: signed attestation for exactly these bytes ────────────────
    # Built before the archive is written because the attestation is embedded inside it. The
    # inventory is derived from the recorded per-item digests (already re-verified against the
    # artifact store), and the manifest/summary digests from the bytes about to be written.
    keyring = settings.delivery_attestation_keyring()
    signed_attestation = None
    if keyring.configured:
        signed_attestation = sign_package_contents(
            pkg=pkg,
            manifest_bytes=manifest_bytes,
            summary_bytes=readme_bytes,
            manifest_schema_version=str(manifest.get("schema_version") or MANIFEST_SCHEMA_VERSION),
            document_count=sum(1 for it in items if it.item_kind == "deliverable"),
            members=[
                SignedMember(
                    path=it.archive_member_path,
                    sha256=it.sha256,
                    size_bytes=int(it.size_bytes),
                    role=(
                        MEMBER_ROLE_SUPPORTING
                        if it.item_kind == "support"
                        else MEMBER_ROLE_DELIVERABLE
                    ),
                )
                for it in items
            ],
            settings=settings,
            now_iso=utc_timestamp(now_ts),
        )
    elif keyring.policy == "required":
        # Fail closed: a policy that promises a signature must never ship an unsigned package.
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_SIGNING_FAILED,
            "Delivery signing is required by policy but no signing key is configured, so the "
            "package was not created.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=500,
            diagnostics={"policy": keyring.policy},
        )

    store.quarantine_dir.mkdir(parents=True, exist_ok=True)
    tmp_fd = tempfile.NamedTemporaryFile(
        dir=store.quarantine_dir,
        prefix=f"dlv_pkg_{uuid.uuid4().hex}_",
        suffix=".zip",
        delete=False,
    )
    tmp_zip_path = Path(tmp_fd.name)
    tmp_fd.close()

    package_max_bytes = max(store.max_upload_bytes * 8, 200 * 1024 * 1024)
    staged_pkg = None
    try:
        with zipfile.ZipFile(
            tmp_zip_path,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            allowZip64=True,
        ) as zf:
            zf.writestr("delivery_manifest.json", manifest_bytes)
            zf.writestr("DELIVERY_SUMMARY.txt", readme_bytes)
            if signed_attestation is not None:
                # Written last among the metadata members but excluded from its own signed
                # inventory (see ``ATTESTATION_ARCHIVE_PATH`` handling in the verifier).
                zf.writestr(ATTESTATION_ARCHIVE_PATH, signed_attestation.serialized_for_embedding())

            for it in items:
                art = artifacts_by_id.get(it.artifact_id)
                if art is None or art.lifecycle_state in {"rejected", "quarantined", "archived"}:
                    raise CatDomainError(
                        DiagnosticErrorCode.ARTIFACT_MISSING,
                        f"Deliverable artifact '{it.artifact_id}' for '{it.deliverable_filename}' is unavailable.",
                        stage=ProcessingStage.DELIVERY_PACKAGE,
                        http_status=422,
                    )
                with store.pinned_verified_path(art) as verified_item_path:
                    zinfo = zipfile.ZipInfo(filename=it.archive_member_path)
                    zinfo.compress_type = zipfile.ZIP_DEFLATED
                    with verified_item_path.open("rb") as src_fp, zf.open(zinfo, "w") as dst_fp:
                        shutil.copyfileobj(src_fp, dst_fp, length=64 * 1024)

        if signed_attestation is not None:
            # The archive on disk must already satisfy the attestation we are about to publish.
            self_verify_assembled_package(
                zip_path=tmp_zip_path, signed=signed_attestation, settings=settings
            )
            persist_attestation(
                session,
                pkg=pkg,
                signed=signed_attestation,
                store=store,
                project_id=project.id,
            )

        safe_proj = sanitize_display_filename(project.name).rsplit(".", 1)[0][:48].strip("_") or "Project"
        pkg_filename = f"{pkg.delivery_ref}_{safe_proj}_{pkg.target_locale}.zip"
        with tmp_zip_path.open("rb") as zip_stream:
            staged_pkg = store.stage_bytes(zip_stream, pkg_filename, max_bytes=package_max_bytes)

        package_artifact = store.promote_staged_blob(
            session,
            staged_pkg,
            organisation_id=pkg.organisation_id,
            project_id=project.id,
            kind="delivery_package",
            media_type="application/zip",
            lifecycle_state="stored",
        )
    except Exception:
        store.cleanup_staged(staged_pkg)
        raise
    finally:
        tmp_zip_path.unlink(missing_ok=True)

    return package_artifact, manifest_artifact, manifest


def create_delivery_package(
    session: Session,
    *,
    project_id: str,
    document_ids: list[str],
    title: str = "",
    recipient_user_id: str | None = None,
    recipient_name: str = "",
    recipient_email: str = "",
    recipient_organisation: str = "",
    delivery_notes: str = "",
    internal_notes: str = "",
    include_xliff: bool = False,
    supersedes_package_id: str | None = None,
    revision_reason: str = "",
    auto_mark_ready: bool = False,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> dict[str, Any]:
    """Create an audited single-document or bulk multi-document delivery package."""
    require_roles(actor, {"admin", "pm"}, "create delivery package")

    proj = session.get(Project, project_id)
    if proj is None or proj.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Project '{project_id}' not found.",
            http_status=404,
        )

    clean_doc_ids: list[str] = []
    seen_ids: set[str] = set()
    for raw_id in document_ids:
        cid = (raw_id or "").strip()
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            clean_doc_ids.append(cid)

    if not clean_doc_ids:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "Select at least one approved project document to create a delivery package.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
        )

    recipient_user: User | None = None
    if recipient_user_id and recipient_user_id.strip():
        recipient_user = validate_org_user_assignment(
            session,
            recipient_user_id.strip(),
            organisation_id=actor.organisation_id,
            allowed_roles=ELIGIBLE_DELIVERY_RECIPIENT_ROLES,
            field_label="delivery recipient",
        )
        assert recipient_user is not None
        if not recipient_name.strip():
            recipient_name = recipient_user.display_name
        if not recipient_email.strip():
            recipient_email = recipient_user.email

    prior_pkg: DeliveryPackage | None = None
    if supersedes_package_id and supersedes_package_id.strip():
        prior_pkg = session.scalar(
            select(DeliveryPackage)
            .where(
                DeliveryPackage.id == supersedes_package_id.strip(),
                DeliveryPackage.organisation_id == actor.organisation_id,
            )
            .options(selectinload(DeliveryPackage.items))
        )
        if prior_pkg is None or prior_pkg.project_id != proj.id:
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                "Superseding target delivery package was not found on this project.",
                http_status=404,
            )
        if prior_pkg.status not in {"delivered", "acknowledged"}:
            raise CatDomainError(
                DiagnosticErrorCode.DELIVERY_INVALID_TRANSITION,
                (
                    f"Only a 'delivered' or 'acknowledged' package can be superseded by a controlled "
                    f"re-delivery (package '{prior_pkg.delivery_ref}' is '{prior_pkg.status}')."
                ),
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
            )
        if prior_pkg.superseded_by_package_id is not None:
            raise CatDomainError(
                DiagnosticErrorCode.DELIVERY_INVALID_TRANSITION,
                f"Package '{prior_pkg.delivery_ref}' has already been superseded.",
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=409,
            )
        if len(revision_reason.strip()) < 3:
            raise CatDomainError(
                DiagnosticErrorCode.TAG_SYNTAX_INVALID,
                "A revision reason (at least 3 characters) is required when creating a controlled re-delivery.",
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
            )

    resolved_docs: list[tuple[DocumentModel, SourceFileVersion, DocumentReviewDecision, str, dict[str, Any], int]] = []
    seen_doc_model_ids: set[str] = set()
    for did in clean_doc_ids:
        doc, sfv = resolve_document_and_version(session, did, actor)
        if sfv.project_id != proj.id:
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                f"Document '{sfv.logical_filename}' does not belong to project '{proj.name}'.",
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
            )
        if doc.id in seen_doc_model_ids:
            continue
        seen_doc_model_ids.add(doc.id)
        dec_row, live_digest, seg_snap, doc_words = _verify_document_ready_for_delivery_packaging(
            session, doc=doc, sfv=sfv
        )
        resolved_docs.append((doc, sfv, dec_row, live_digest, seg_snap, doc_words))

    # Controlled re-delivery check: ensure at least one packaged document has a new approved revision or file version
    if prior_pkg is not None:
        prior_by_filename: dict[str, DeliveryPackageItem] = {
            it.logical_filename: it
            for it in prior_pkg.items
            if it.item_kind == "deliverable"
        }
        has_approved_change = set(prior_by_filename.keys()) != {
            sfv.logical_filename for _, sfv, *_ in resolved_docs
        }
        for _doc, sfv, _dec, live_digest, _snap, _words in resolved_docs:
            prev_item = prior_by_filename.get(sfv.logical_filename)
            if prev_item is None:
                has_approved_change = True
                break
            if (
                int(sfv.version_number) > int(prev_item.version_number)
                or int(sfv.approved_revision_no) > int(prev_item.approved_revision_no)
                or live_digest != prev_item.approved_content_sha256
            ):
                has_approved_change = True
                break
        if not has_approved_change:
            raise CatDomainError(
                DiagnosticErrorCode.DELIVERY_REDELIVERY_REQUIRES_NEW_APPROVAL,
                (
                    f"Controlled re-delivery superseding '{prior_pkg.delivery_ref}' requires at least one "
                    "document to undergo revision and formal re-approval (all selected revisions are identical)."
                ),
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
                recovery_hint="Reopen the document for revision, apply updates, complete review, and approve the new revision first.",
            )

    now_ts = utcnow()
    if prior_pkg is not None:
        delivery_ref, rev_number = _derive_revision_reference(session, actor.organisation_id, prior_pkg)
    else:
        delivery_ref = _next_delivery_reference(session, actor.organisation_id, now_ts)
        rev_number = 1

    approver_ids = {dec.reviewer_id for _, _, dec, *_ in resolved_docs if dec.reviewer_id}
    users_map = _load_users_by_id(session, approver_ids)
    org_row = session.get(Organisation, actor.organisation_id)
    org_name = org_row.name if org_row is not None else "Translation Management Unit"

    initial_status = "ready" if auto_mark_ready else "prepared"
    clean_title = title.strip() or (
        f"{proj.name} — Handover {delivery_ref}"
        if len(resolved_docs) > 1
        else f"{resolved_docs[0][1].logical_filename} ({proj.target_locale})"
    )

    pkg = DeliveryPackage(
        organisation_id=actor.organisation_id,
        project_id=proj.id,
        delivery_ref=delivery_ref,
        revision_number=rev_number,
        title=clean_title,
        status=initial_status,
        source_locale=proj.source_locale,
        target_locale=proj.target_locale,
        client_name=proj.client_name,
        recipient_user_id=recipient_user.id if recipient_user is not None else None,
        recipient_name=recipient_name.strip() or proj.client_name,
        recipient_email=recipient_email.strip(),
        recipient_organisation=recipient_organisation.strip() or proj.client_name,
        delivery_notes=delivery_notes.strip(),
        internal_notes=internal_notes.strip(),
        include_xliff=bool(include_xliff),
        document_count=len(resolved_docs),
        total_words=sum(w for *_, w in resolved_docs),
        supersedes_package_id=prior_pkg.id if prior_pkg is not None else None,
        revision_reason=revision_reason.strip(),
        created_by_id=actor.user_id,
        prepared_at=now_ts,
        ready_at=now_ts if auto_mark_ready else None,
        ready_by_id=actor.user_id if auto_mark_ready else None,
        updated_at=now_ts,
    )
    session.add(pkg)
    session.flush()

    # Auto-grant project client membership when an org client user is designated as recipient
    if recipient_user is not None and recipient_user.role == "client":
        existing_grant = session.scalar(
            select(ProjectClientMembership).where(
                ProjectClientMembership.project_id == proj.id,
                ProjectClientMembership.user_id == recipient_user.id,
            )
        )
        if existing_grant is None:
            session.add(
                ProjectClientMembership(
                    organisation_id=actor.organisation_id,
                    project_id=proj.id,
                    user_id=recipient_user.id,
                    can_acknowledge=True,
                    granted_by_id=actor.user_id,
                    created_at=now_ts,
                )
            )

    used_archive_names: set[str] = set()
    pkg_items: list[DeliveryPackageItem] = []

    for doc, sfv, dec_row, live_digest, seg_snap, doc_words in resolved_docs:
        export_art, _native_bytes, export_meta = export_document_native(
            session,
            document_id=doc.id,
            actor=actor,
            store=store,
            settings=settings,
            require_all_confirmed=False,
            notes=f"Packaged for {delivery_ref} (approved rev r{sfv.approved_revision_no})",
        )
        member_fname = _disambiguate_archive_filename(used_archive_names, export_art.original_filename)
        approver_name = (
            users_map[dec_row.reviewer_id].display_name
            if dec_row.reviewer_id and dec_row.reviewer_id in users_map
            else "Approved Reviewer"
        )
        resolved_fmt = str(export_meta.get("export_format") or sfv.detected_format or doc.format or "docx")
        deliverable_item = DeliveryPackageItem(
            organisation_id=actor.organisation_id,
            package_id=pkg.id,
            project_id=proj.id,
            item_kind="deliverable",
            document_id=doc.id,
            source_file_version_id=sfv.id,
            approval_decision_id=dec_row.id,
            export_delivery_id=export_meta.get("delivery_id"),
            artifact_id=export_art.id,
            logical_filename=sfv.logical_filename,
            deliverable_filename=export_art.original_filename,
            archive_member_path=f"deliverables/{member_fname}",
            file_format=resolved_fmt,
            source_locale=sfv.source_locale,
            target_locale=sfv.target_locale,
            version_number=sfv.version_number,
            approved_revision_no=int(sfv.approved_revision_no or 1),
            approved_content_sha256=live_digest,
            segment_revisions_json=seg_snap,
            approved_by_id=dec_row.reviewer_id,
            approved_by_name=approver_name,
            approved_at=dec_row.created_at,
            total_segments=int(seg_snap.get("segment_count", 0)),
            total_words=doc_words,
            sha256=export_art.sha256,
            size_bytes=export_art.size_bytes,
            created_at=now_ts,
        )
        session.add(deliverable_item)
        pkg_items.append(deliverable_item)

        if include_xliff:
            xliff_art, _xlf_bytes = export_document_xliff_package(
                session,
                document_id=doc.id,
                actor=actor,
                store=store,
            )
            xlf_member = _disambiguate_archive_filename(used_archive_names, xliff_art.original_filename)
            # The interchange export records its own ExportDelivery row; link it so the client
            # evidence surface can report the sidecar's verification instead of "unavailable".
            xliff_delivery_row = session.scalar(
                select(ExportDelivery).where(
                    ExportDelivery.artifact_id == xliff_art.id,
                    ExportDelivery.organisation_id == actor.organisation_id,
                )
            )
            xliff_item = DeliveryPackageItem(
                organisation_id=actor.organisation_id,
                package_id=pkg.id,
                project_id=proj.id,
                item_kind="xliff",
                document_id=doc.id,
                source_file_version_id=sfv.id,
                approval_decision_id=dec_row.id,
                export_delivery_id=(
                    xliff_delivery_row.id if xliff_delivery_row is not None else None
                ),
                artifact_id=xliff_art.id,
                logical_filename=sfv.logical_filename,
                deliverable_filename=xliff_art.original_filename,
                archive_member_path=f"interchange/{xlf_member}",
                file_format="xliff12",
                source_locale=sfv.source_locale,
                target_locale=sfv.target_locale,
                version_number=sfv.version_number,
                approved_revision_no=int(sfv.approved_revision_no or 1),
                approved_content_sha256=live_digest,
                segment_revisions_json={"content_sha256": live_digest},
                approved_by_id=dec_row.reviewer_id,
                approved_by_name=approver_name,
                approved_at=dec_row.created_at,
                total_segments=int(seg_snap.get("segment_count", 0)),
                total_words=doc_words,
                sha256=xliff_art.sha256,
                size_bytes=xliff_art.size_bytes,
                created_at=now_ts,
            )
            session.add(xliff_item)
            pkg_items.append(xliff_item)

    session.flush()

    pkg_art, manifest_art, manifest_dict = _assemble_streaming_delivery_zip_and_manifest(
        session,
        pkg=pkg,
        project=proj,
        org_name=org_name,
        prepared_by_name=actor.display_name,
        supersedes_ref=prior_pkg.delivery_ref if prior_pkg is not None else None,
        items=pkg_items,
        store=store,
        now_ts=now_ts,
        settings=settings,
    )

    pkg.package_artifact_id = pkg_art.id
    pkg.manifest_artifact_id = manifest_art.id
    pkg.manifest_json = manifest_dict
    pkg.package_filename = pkg_art.original_filename
    pkg.package_sha256 = pkg_art.sha256
    pkg.package_size_bytes = pkg_art.size_bytes
    pkg.updated_at = now_ts

    session.add(
        DeliveryLifecycleEvent(
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            package_id=pkg.id,
            document_id=resolved_docs[0][0].id if len(resolved_docs) == 1 else None,
            source_file_version_id=resolved_docs[0][1].id if len(resolved_docs) == 1 else None,
            event_type="package.prepared",
            from_state="",
            to_state=initial_status,
            actor_id=actor.user_id,
            actor_name=actor.display_name,
            actor_role=actor.role,
            client_visible=bool(auto_mark_ready),
            summary=(
                f"Prepared delivery package {pkg.delivery_ref} with {len(resolved_docs)} approved document(s) "
                f"({pkg.total_words:,} words)."
            ),
            metadata_json={
                "delivery_ref": pkg.delivery_ref,
                "document_count": len(resolved_docs),
                "package_sha256": pkg.package_sha256,
                "supersedes_package_id": pkg.supersedes_package_id,
            },
            created_at=now_ts,
        )
    )

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=proj.id,
        actor_id=actor.user_id,
        action="delivery_package.created",
        entity_type="delivery_package",
        entity_id=pkg.id,
        summary=f"Created delivery package '{pkg.delivery_ref}' ({len(resolved_docs)} document(s), status={initial_status}).",
        metadata={
            "delivery_ref": pkg.delivery_ref,
            "status": initial_status,
            "package_sha256": pkg.package_sha256,
            "document_ids": [d.id for d, *_ in resolved_docs],
        },
    )
    session.commit()
    return get_delivery_package_detail(session, package_id=pkg.id, actor=actor)


def attach_supporting_file_to_package(
    session: Session,
    *,
    package_id: str,
    file_stream: bytes | BinaryIO,
    filename: str,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> dict[str, Any]:
    """Attach a client-safe supporting instruction/reference file before final release."""
    require_roles(actor, {"admin", "pm"}, "attach supporting file to delivery package")

    pkg = session.scalar(
        select(DeliveryPackage)
        .where(
            DeliveryPackage.id == package_id,
            DeliveryPackage.organisation_id == actor.organisation_id,
        )
        .options(selectinload(DeliveryPackage.items))
    )
    if pkg is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Delivery package '{package_id}' not found.",
            http_status=404,
        )
    if pkg.status not in {"prepared", "ready"}:
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_IMMUTABLE_STATE,
            (
                f"Delivery package '{pkg.delivery_ref}' is '{pkg.status}' and immutable. "
                "Create a controlled revision package instead."
            ),
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=409,
        )

    safe_name = sanitize_display_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext in DISALLOWED_MACRO_OR_EXEC_EXTENSIONS:
        raise CatDomainError(
            DiagnosticErrorCode.MACRO_FORMAT_DISALLOWED,
            f"Executable or macro-enabled attachment '{safe_name}' is not permitted in delivery packages.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
        )
    media_type = ALLOWED_SUPPORTING_EXTENSIONS.get(ext)
    if media_type is None:
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            f"Unsupported supporting attachment format '{ext or 'unknown'}'. Allowed: {', '.join(sorted(ALLOWED_SUPPORTING_EXTENSIONS))}.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
        )

    staged = store.stage_bytes(file_stream, safe_name)
    support_art = store.promote_staged_blob(
        session,
        staged,
        organisation_id=actor.organisation_id,
        project_id=pkg.project_id,
        kind="delivery_support",
        media_type=media_type,
        lifecycle_state="stored",
    )

    used_names = {
        it.archive_member_path.split("/", 1)[-1]
        for it in pkg.items
        if it.item_kind == "supporting"
    }
    member_name = _disambiguate_archive_filename(used_names, safe_name)
    now_ts = utcnow()
    supp_item = DeliveryPackageItem(
        organisation_id=actor.organisation_id,
        package_id=pkg.id,
        project_id=pkg.project_id,
        item_kind="supporting",
        document_id=None,
        source_file_version_id=None,
        approval_decision_id=None,
        export_delivery_id=None,
        artifact_id=support_art.id,
        logical_filename=safe_name,
        deliverable_filename=safe_name,
        archive_member_path=f"supporting/{member_name}",
        file_format=ext.lstrip("."),
        sha256=support_art.sha256,
        size_bytes=support_art.size_bytes,
        created_at=now_ts,
    )
    session.add(supp_item)
    session.flush()

    proj = session.get(Project, pkg.project_id)
    assert proj is not None
    org_row = session.get(Organisation, actor.organisation_id)
    org_name = org_row.name if org_row is not None else "Translation Management Unit"
    creator = session.get(User, pkg.created_by_id) if pkg.created_by_id else None
    prior_pkg = session.get(DeliveryPackage, pkg.supersedes_package_id) if pkg.supersedes_package_id else None

    all_items = list(
        session.scalars(
            select(DeliveryPackageItem)
            .where(DeliveryPackageItem.package_id == pkg.id)
            .order_by(DeliveryPackageItem.created_at.asc())
        ).all()
    )
    pkg_art, manifest_art, manifest_dict = _assemble_streaming_delivery_zip_and_manifest(
        session,
        pkg=pkg,
        project=proj,
        org_name=org_name,
        prepared_by_name=creator.display_name if creator is not None else actor.display_name,
        supersedes_ref=prior_pkg.delivery_ref if prior_pkg is not None else None,
        items=all_items,
        store=store,
        now_ts=now_ts,
        settings=settings,
    )
    pkg.package_artifact_id = pkg_art.id
    pkg.manifest_artifact_id = manifest_art.id
    pkg.manifest_json = manifest_dict
    pkg.package_filename = pkg_art.original_filename
    pkg.package_sha256 = pkg_art.sha256
    pkg.package_size_bytes = pkg_art.size_bytes
    pkg.updated_at = now_ts

    session.add(
        DeliveryLifecycleEvent(
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            package_id=pkg.id,
            event_type="package.supporting_file_attached",
            from_state=pkg.status,
            to_state=pkg.status,
            actor_id=actor.user_id,
            actor_name=actor.display_name,
            actor_role=actor.role,
            client_visible=True,
            summary=f"Attached supporting file '{safe_name}' to package {pkg.delivery_ref}.",
            metadata_json={"filename": safe_name, "sha256": support_art.sha256},
            created_at=now_ts,
        )
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=proj.id,
        actor_id=actor.user_id,
        action="delivery_package.supporting_attached",
        entity_type="delivery_package",
        entity_id=pkg.id,
        summary=f"Attached supporting file '{safe_name}' to {pkg.delivery_ref}.",
    )
    session.commit()
    session.expire(pkg, ["items", "events"])
    return get_delivery_package_detail(session, package_id=pkg.id, actor=actor)


def update_delivery_package_metadata(
    session: Session,
    *,
    package_id: str,
    title: str | None = None,
    recipient_user_id: str | None = None,
    recipient_name: str | None = None,
    recipient_email: str | None = None,
    recipient_organisation: str | None = None,
    delivery_notes: str | None = None,
    internal_notes: str | None = None,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> dict[str, Any]:
    """Update recipient or delivery notes prior to final release."""
    require_roles(actor, {"admin", "pm"}, "update delivery package details")
    pkg = session.scalar(
        select(DeliveryPackage)
        .where(
            DeliveryPackage.id == package_id,
            DeliveryPackage.organisation_id == actor.organisation_id,
        )
        .options(selectinload(DeliveryPackage.items))
    )
    if pkg is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Delivery package '{package_id}' not found.",
            http_status=404,
        )
    if pkg.status not in {"prepared", "ready"}:
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_IMMUTABLE_STATE,
            f"Package '{pkg.delivery_ref}' is '{pkg.status}' and can no longer be edited.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=409,
        )

    now_ts = utcnow()
    manifest_needs_rebuild = False
    if title is not None and title.strip():
        pkg.title = title.strip()
    if recipient_user_id is not None:
        if recipient_user_id == "":
            pkg.recipient_user_id = None
        else:
            r_user = validate_org_user_assignment(
                session,
                recipient_user_id.strip(),
                organisation_id=actor.organisation_id,
                allowed_roles=ELIGIBLE_DELIVERY_RECIPIENT_ROLES,
                field_label="delivery recipient",
            )
            assert r_user is not None
            pkg.recipient_user_id = r_user.id
            if not (recipient_name or pkg.recipient_name):
                pkg.recipient_name = r_user.display_name
            if not (recipient_email or pkg.recipient_email):
                pkg.recipient_email = r_user.email
            if r_user.role == "client":
                existing_grant = session.scalar(
                    select(ProjectClientMembership).where(
                        ProjectClientMembership.project_id == pkg.project_id,
                        ProjectClientMembership.user_id == r_user.id,
                    )
                )
                if existing_grant is None:
                    session.add(
                        ProjectClientMembership(
                            organisation_id=actor.organisation_id,
                            project_id=pkg.project_id,
                            user_id=r_user.id,
                            can_acknowledge=True,
                            granted_by_id=actor.user_id,
                            created_at=now_ts,
                        )
                    )
        manifest_needs_rebuild = True
    if recipient_name is not None:
        pkg.recipient_name = recipient_name.strip()
        manifest_needs_rebuild = True
    if recipient_email is not None:
        pkg.recipient_email = recipient_email.strip()
        manifest_needs_rebuild = True
    if recipient_organisation is not None:
        pkg.recipient_organisation = recipient_organisation.strip()
        manifest_needs_rebuild = True
    if delivery_notes is not None:
        pkg.delivery_notes = delivery_notes.strip()
        manifest_needs_rebuild = True
    if internal_notes is not None:
        pkg.internal_notes = internal_notes.strip()

    if manifest_needs_rebuild:
        proj = session.get(Project, pkg.project_id)
        assert proj is not None
        org_row = session.get(Organisation, actor.organisation_id)
        org_name = org_row.name if org_row is not None else "Translation Management Unit"
        creator = session.get(User, pkg.created_by_id) if pkg.created_by_id else None
        prior_pkg = session.get(DeliveryPackage, pkg.supersedes_package_id) if pkg.supersedes_package_id else None
        pkg_art, manifest_art, manifest_dict = _assemble_streaming_delivery_zip_and_manifest(
            session,
            pkg=pkg,
            project=proj,
            org_name=org_name,
            prepared_by_name=creator.display_name if creator is not None else actor.display_name,
            supersedes_ref=prior_pkg.delivery_ref if prior_pkg is not None else None,
            items=list(pkg.items),
            store=store,
            now_ts=now_ts,
            settings=settings,
        )
        pkg.package_artifact_id = pkg_art.id
        pkg.manifest_artifact_id = manifest_art.id
        pkg.manifest_json = manifest_dict
        pkg.package_filename = pkg_art.original_filename
        pkg.package_sha256 = pkg_art.sha256
        pkg.package_size_bytes = pkg_art.size_bytes

    pkg.updated_at = now_ts
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=pkg.project_id,
        actor_id=actor.user_id,
        action="delivery_package.updated",
        entity_type="delivery_package",
        entity_id=pkg.id,
        summary=f"Updated metadata/notes for delivery package {pkg.delivery_ref}.",
    )
    session.commit()
    return get_delivery_package_detail(session, package_id=pkg.id, actor=actor)


def _delivered_transition_count(session: Session, *, package_id: str) -> int:
    """How many times this package has become ``delivered``, counting the transition in progress.

    The count is read from the append-only lifecycle ledger, not from a mutable counter, so it is reproducible after
    a restart and cannot drift. It is used as the webhook event's version component: the first delivery is ``1``,
    a re-delivery after a revision is ``2``, and replaying the same transition cannot fabricate a third because the
    state machine refuses to transition out of ``delivered`` back into it.
    """
    existing = session.scalar(
        select(func.count())
        .select_from(DeliveryLifecycleEvent)
        .where(
            DeliveryLifecycleEvent.package_id == package_id,
            # The lifecycle ledger names the transition `package.<target>`, so the delivered transitions are exactly
            # these rows.
            DeliveryLifecycleEvent.event_type == "package.delivered",
        )
    )
    return int(existing or 0) + 1


def transition_delivery_package(
    session: Session,
    *,
    package_id: str,
    target_status: str,
    note: str = "",
    actor: ActorContext,
    store: ArtifactStore,
) -> dict[str, Any]:
    """Execute governed state transition: prepared -> ready -> delivered."""
    require_roles(actor, {"admin", "pm"}, f"transition delivery package to '{target_status}'")

    clean_target = target_status.strip().lower()
    if clean_target not in {"ready", "delivered"}:
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_INVALID_TRANSITION,
            f"Unsupported target delivery status '{target_status}'. Expected 'ready' or 'delivered'.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=400,
        )

    pkg = session.scalar(
        select(DeliveryPackage)
        .where(
            DeliveryPackage.id == package_id,
            DeliveryPackage.organisation_id == actor.organisation_id,
        )
        .options(selectinload(DeliveryPackage.items))
    )
    if pkg is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Delivery package '{package_id}' not found.",
            http_status=404,
        )

    prev_status = pkg.status
    valid_transitions = {
        "prepared": {"ready", "delivered"},
        "ready": {"delivered"},
    }
    if clean_target not in valid_transitions.get(prev_status, set()):
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_INVALID_TRANSITION,
            f"Cannot transition delivery package '{pkg.delivery_ref}' from '{prev_status}' to '{clean_target}'.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=409,
        )

    # Verify package ZIP artifact integrity before staging ready or releasing to client
    if not pkg.package_artifact_id:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Package '{pkg.delivery_ref}' has no assembled archive artifact.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=500,
        )
    pkg_art = session.get(Artifact, pkg.package_artifact_id)
    if pkg_art is None or pkg_art.lifecycle_state != "stored":
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Package archive for '{pkg.delivery_ref}' is missing or archived.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=422,
        )
    with store.pinned_verified_path(pkg_art):
        pass

    # Re-verify every packaged deliverable is still approved and not superseded before releasing
    sfv_ids = {it.source_file_version_id for it in pkg.items if it.source_file_version_id}
    sfvs_by_id = (
        {
            s.id: s
            for s in session.scalars(
                select(SourceFileVersion).where(SourceFileVersion.id.in_(sfv_ids))
            ).all()
        }
        if sfv_ids
        else {}
    )
    for it in pkg.items:
        if it.item_kind != "deliverable" or not it.source_file_version_id:
            continue
        sfv = sfvs_by_id.get(it.source_file_version_id)
        if sfv is None or sfv.state == "superseded":
            raise CatDomainError(
                DiagnosticErrorCode.DELIVERY_VERSION_SUPERSEDED,
                (
                    f"Cannot release '{pkg.delivery_ref}': packaged document '{it.logical_filename}' "
                    f"v{it.version_number} was superseded before release."
                ),
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
            )
        if sfv.workflow_status not in {"approved", "delivered", "acknowledged"}:
            raise CatDomainError(
                DiagnosticErrorCode.DELIVERY_APPROVAL_OUTDATED,
                (
                    f"Cannot release '{pkg.delivery_ref}': packaged document '{it.logical_filename}' "
                    f"returned to '{sfv.workflow_status}' after packaging."
                ),
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=422,
            )
        if it.document_id:
            live_digest, _ = compute_document_content_sha256(session, it.document_id)
            if live_digest != it.approved_content_sha256:
                raise CatDomainError(
                    DiagnosticErrorCode.DELIVERY_APPROVAL_OUTDATED,
                    (
                        f"Cannot release '{pkg.delivery_ref}': document '{it.logical_filename}' "
                        "was modified after this package was prepared."
                    ),
                    stage=ProcessingStage.DELIVERY_PACKAGE,
                    http_status=422,
                )

    now_ts = utcnow()
    pkg.status = clean_target
    pkg.updated_at = now_ts
    if clean_target == "ready":
        pkg.ready_at = now_ts
        pkg.ready_by_id = actor.user_id
    elif clean_target == "delivered":
        if pkg.ready_at is None:
            pkg.ready_at = now_ts
            pkg.ready_by_id = actor.user_id
        pkg.delivered_at = now_ts
        pkg.delivered_by_id = actor.user_id

        # Update packaged SourceFileVersions to 'delivered' with exact delivered_revision_no
        for it in pkg.items:
            if it.item_kind == "deliverable" and it.source_file_version_id:
                sfv = sfvs_by_id.get(it.source_file_version_id)
                if sfv is not None:
                    prev_wf = sfv.workflow_status
                    sfv.workflow_status = "delivered"
                    sfv.delivered_revision_no = int(it.approved_revision_no or 1)
                    sfv.delivered_at = now_ts
                    sfv.acknowledged_at = None
                    sfv.updated_at = now_ts
                    session.add(
                        DeliveryLifecycleEvent(
                            organisation_id=actor.organisation_id,
                            project_id=pkg.project_id,
                            package_id=pkg.id,
                            document_id=it.document_id,
                            source_file_version_id=sfv.id,
                            event_type="document.delivered",
                            from_state=prev_wf,
                            to_state="delivered",
                            actor_id=actor.user_id,
                            actor_name=actor.display_name,
                            actor_role=actor.role,
                            client_visible=True,
                            summary=(
                                f"Delivered '{sfv.logical_filename}' v{sfv.version_number} "
                                f"(approved rev r{it.approved_revision_no}) in {pkg.delivery_ref}."
                            ),
                            metadata_json={
                                "delivery_ref": pkg.delivery_ref,
                                "approved_revision_no": it.approved_revision_no,
                                "sha256": it.sha256,
                            },
                            created_at=now_ts,
                        )
                    )

        # Mark superseded package as 'revised' atomically when re-delivery is released
        if pkg.supersedes_package_id:
            prior_pkg = session.get(DeliveryPackage, pkg.supersedes_package_id)
            if prior_pkg is not None and prior_pkg.status in {"delivered", "acknowledged"}:
                prior_prev = prior_pkg.status
                prior_pkg.status = "revised"
                prior_pkg.superseded_by_package_id = pkg.id
                prior_pkg.revised_at = now_ts
                prior_pkg.updated_at = now_ts
                session.add(
                    DeliveryLifecycleEvent(
                        organisation_id=actor.organisation_id,
                        project_id=pkg.project_id,
                        package_id=prior_pkg.id,
                        event_type="package.revised",
                        from_state=prior_prev,
                        to_state="revised",
                        actor_id=actor.user_id,
                        actor_name=actor.display_name,
                        actor_role=actor.role,
                        client_visible=True,
                        summary=(
                            f"Package {prior_pkg.delivery_ref} superseded by controlled revision "
                            f"package {pkg.delivery_ref}."
                        ),
                        metadata_json={
                            "superseded_by_package_id": pkg.id,
                            "superseded_by_delivery_ref": pkg.delivery_ref,
                            "revision_reason": pkg.revision_reason,
                        },
                        created_at=now_ts,
                    )
                )

        # Notify client recipients
        client_user_ids = {
            uid
            for (uid,) in session.execute(
                select(ProjectClientMembership.user_id).where(
                    ProjectClientMembership.project_id == pkg.project_id
                )
            ).all()
        }
        if pkg.recipient_user_id:
            client_user_ids.add(pkg.recipient_user_id)
        for cuid in client_user_ids:
            if cuid != actor.user_id:
                emit_org_notification(
                    session,
                    organisation_id=actor.organisation_id,
                    recipient_user_id=cuid,
                    kind="delivery_released",
                    title=f"Delivery Ready: {pkg.delivery_ref}",
                    body=f"'{pkg.title}' ({pkg.document_count} file(s)) has been delivered for handover review and acknowledgement.",
                    link_path="/handover",
                    allow_client_recipient=True,
                )

    session.add(
        DeliveryLifecycleEvent(
            organisation_id=actor.organisation_id,
            project_id=pkg.project_id,
            package_id=pkg.id,
            event_type=f"package.{clean_target}",
            from_state=prev_status,
            to_state=clean_target,
            actor_id=actor.user_id,
            actor_name=actor.display_name,
            actor_role=actor.role,
            client_visible=True,
            summary=(
                f"Package {pkg.delivery_ref} marked '{clean_target}' by {actor.display_name}."
                + (f" Note: {note.strip()}" if note.strip() else "")
            ),
            metadata_json={"note": note.strip()},
            created_at=now_ts,
        )
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=pkg.project_id,
        actor_id=actor.user_id,
        action=f"delivery_package.{clean_target}",
        entity_type="delivery_package",
        entity_id=pkg.id,
        summary=f"Transitioned {pkg.delivery_ref} ({prev_status} → {clean_target}).",
        metadata={"delivery_ref": pkg.delivery_ref, "from": prev_status, "to": clean_target},
    )
    if clean_target == "delivered":
        # Phase 25 — `delivery.published`. Only the transition to `delivered` is a publication; `ready` is an
        # internal staging step the client portal does not see, and firing on it would tell receivers about a
        # package that may still be revised.
        #
        # The version is derived from the lifecycle history rather than invented: the number of `delivered`
        # transitions this package has had. Re-delivery of a revised package therefore produces a *new* event
        # (a genuinely new delivery) while re-running the same transition cannot, because the backend refuses the
        # transition and this line is never reached.
        publish_delivery_published(
            session,
            organisation_id=actor.organisation_id,
            package_id=pkg.id,
            project_id=pkg.project_id,
            version_number=_delivered_transition_count(session, package_id=pkg.id),
        )
    session.commit()
    session.expire(pkg, ["items", "events"])
    return get_delivery_package_detail(session, package_id=pkg.id, actor=actor)


def is_client_authorized_for_package(
    session: Session,
    *,
    actor: ActorContext,
    pkg: DeliveryPackage,
    require_acknowledge_permission: bool = False,
) -> bool:
    if pkg.organisation_id != actor.organisation_id:
        return False
    if is_org_manager(actor):
        return True
    if actor.role != "client":
        return False
    if pkg.recipient_user_id == actor.user_id:
        return True
    membership = session.scalar(
        select(ProjectClientMembership).where(
            ProjectClientMembership.project_id == pkg.project_id,
            ProjectClientMembership.user_id == actor.user_id,
        )
    )
    if membership is None:
        return False
    if require_acknowledge_permission and not membership.can_acknowledge:
        return False
    return True


def authorize_artifact_download(
    session: Session,
    *,
    actor: ActorContext,
    artifact: Artifact,
) -> None:
    """Enforce role, org, assignment, lifecycle, and project/package download authorization."""
    if artifact.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Artifact '{artifact.id}' not found.",
            http_status=404,
        )
    if artifact.lifecycle_state in {"rejected", "quarantined", "archived"}:
        if not is_org_manager(actor):
            # Avoid leaking lifecycle state of unassigned artifacts to linguists/clients
            proj_chk = session.get(Project, artifact.project_id) if artifact.project_id else None
            if actor.role in {"translator", "reviewer"} and (
                proj_chk is None or not is_project_accessible_to_actor(session, proj_chk, actor)
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                    f"Artifact '{artifact.id}' not found.",
                    http_status=404,
                )
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Artifact '{artifact.id}' is {artifact.lifecycle_state} and unavailable for download.",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=410,
            recovery_hint="Request an active delivery package from your Project Manager.",
        )

    if is_org_manager(actor):
        return

    if actor.role in {"translator", "reviewer"}:
        if artifact.kind in {"delivery_package", "delivery_manifest", "delivery_support", "supporting_file"}:
            proj_row = session.get(Project, artifact.project_id) if artifact.project_id else None
            if proj_row is None or not is_project_accessible_to_actor(session, proj_row, actor):
                raise CatDomainError(
                    DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                    f"Artifact '{artifact.id}' not found.",
                    http_status=404,
                )
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Delivery packages and client handover manifests are restricted to Project Managers and Administrators.",
                stage=ProcessingStage.ARTIFACT_VERIFY,
                http_status=403,
            )

        # Source / skeleton artifacts: allowed only when the SourceFileVersion is assigned to `actor`
        src_sfvs = list(
            session.scalars(
                select(SourceFileVersion).where(
                    SourceFileVersion.organisation_id == actor.organisation_id,
                    SourceFileVersion.source_artifact_id == artifact.id,
                )
            ).all()
        )
        for sfv in src_sfvs:
            proj = session.get(Project, sfv.project_id)
            if proj is not None and is_sfv_accessible_to_actor(sfv, proj, actor):
                return

        # Tier-2 visual preview artifacts (PDF or page PNG): allowed only when the parent
        # SourceFileVersion is accessible/assigned to this translator or reviewer
        if artifact.kind == "preview":
            vp_renders = list(
                session.scalars(
                    select(VisualPreviewRender).where(
                        VisualPreviewRender.organisation_id == actor.organisation_id,
                        or_(
                            VisualPreviewRender.pdf_artifact_id == artifact.id,
                            VisualPreviewRender.id.in_(
                                select(VisualPreviewPage.render_id).where(
                                    VisualPreviewPage.organisation_id == actor.organisation_id,
                                    VisualPreviewPage.image_artifact_id == artifact.id,
                                )
                            ),
                        ),
                    )
                ).all()
            )
            for vp in vp_renders:
                sfv = session.get(SourceFileVersion, vp.source_file_version_id)
                proj = session.get(Project, vp.project_id)
                if sfv is not None and proj is not None and is_sfv_accessible_to_actor(sfv, proj, actor):
                    return

            pdf_pages = list(
                session.scalars(
                    select(PdfDocumentPage).where(
                        PdfDocumentPage.organisation_id == actor.organisation_id,
                        PdfDocumentPage.preview_image_artifact_id == artifact.id,
                    )
                ).all()
            )
            for pp in pdf_pages:
                sfv = session.get(SourceFileVersion, pp.source_file_version_id)
                proj = session.get(Project, pp.project_id)
                if sfv is not None and proj is not None and is_sfv_accessible_to_actor(sfv, proj, actor):
                    return

        # Exported deliverable (.docx / .xliff): allowed only on assigned document AND
        # either exported by this linguist themselves OR inspected by the assigned reviewer
        exp_rows = list(
            session.scalars(
                select(ExportDelivery).where(
                    ExportDelivery.organisation_id == actor.organisation_id,
                    ExportDelivery.artifact_id == artifact.id,
                )
            ).all()
        )
        saw_assigned_doc_other_author = False
        for exp in exp_rows:
            sfv = session.get(SourceFileVersion, exp.source_file_version_id) if exp.source_file_version_id else None
            if sfv is None and exp.document_id:
                doc_m = session.get(DocumentModel, exp.document_id)
                sfv = session.get(SourceFileVersion, doc_m.source_file_version_id) if doc_m else None
            proj = session.get(Project, exp.project_id) if exp.project_id else None
            if sfv is not None and proj is not None and is_sfv_accessible_to_actor(sfv, proj, actor):
                if exp.exported_by == actor.user_id or (
                    actor.role == "reviewer" and is_sfv_reviewer_assigned(sfv, proj, actor.user_id)
                ):
                    return
                saw_assigned_doc_other_author = True

        if saw_assigned_doc_other_author:
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "You are not authorized to download an export artifact generated by another user.",
                stage=ProcessingStage.ARTIFACT_VERIFY,
                http_status=403,
                recovery_hint="Generate your own validated export from the CAT Editor or contact your Project Manager.",
            )

        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Artifact '{artifact.id}' not found.",
            http_status=404,
        )

    if actor.role != "client":
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "You are not authorized to download this artifact.",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=403,
        )

    # Client accounts may ONLY download artifacts explicitly bound to an authorized delivered/acknowledged/revised package
    pkg_rows = list(
        session.scalars(
            select(DeliveryPackage).where(
                DeliveryPackage.organisation_id == actor.organisation_id,
                DeliveryPackage.status.in_(("delivered", "acknowledged", "revised")),
                or_(
                    DeliveryPackage.package_artifact_id == artifact.id,
                    DeliveryPackage.manifest_artifact_id == artifact.id,
                    DeliveryPackage.id.in_(
                        select(DeliveryPackageItem.package_id).where(
                            DeliveryPackageItem.artifact_id == artifact.id
                        )
                    ),
                ),
            )
        ).all()
    )
    for pkg in pkg_rows:
        if is_client_authorized_for_package(session, actor=actor, pkg=pkg):
            return

    raise CatDomainError(
        DiagnosticErrorCode.AUTHORIZATION_DENIED,
        "You are not authorized to download this internal or unreleased artifact.",
        stage=ProcessingStage.ARTIFACT_VERIFY,
        http_status=403,
        recovery_hint="Download deliverables only from released packages in your Client Handover Workspace.",
    )


def acknowledge_delivery_package(
    session: Session,
    *,
    package_id: str,
    acknowledgement_note: str = "",
    acknowledged_by_name: str = "",
    actor: ActorContext,
) -> dict[str, Any]:
    """Record formal client receipt & acceptance on a delivered package."""
    pkg = session.scalar(
        select(DeliveryPackage)
        .where(DeliveryPackage.id == package_id)
        .options(selectinload(DeliveryPackage.items))
    )
    if pkg is None or pkg.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Delivery package '{package_id}' not found.",
            http_status=404,
        )

    if actor.role == "client":
        if not is_client_authorized_for_package(
            session,
            actor=actor,
            pkg=pkg,
            require_acknowledge_permission=True,
        ):
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "Your client account is not authorized to acknowledge this delivery package.",
                stage=ProcessingStage.DELIVERY_PACKAGE,
                http_status=403,
            )
    elif not is_org_manager(actor):
        require_roles(actor, {"client", "pm", "admin"}, "acknowledge delivery package")

    if pkg.status == "acknowledged":
        # Idempotent read-back if already acknowledged
        if actor.role == "client":
            return get_client_handover_delivery_detail(session, package_id=pkg.id, actor=actor)
        return get_delivery_package_detail(session, package_id=pkg.id, actor=actor)

    if pkg.status != "delivered":
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_INVALID_TRANSITION,
            (
                f"Only a 'delivered' package can be acknowledged "
                f"(package '{pkg.delivery_ref}' is currently '{pkg.status}')."
            ),
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=409,
        )

    now_ts = utcnow()
    signer_name = acknowledged_by_name.strip() or actor.display_name
    clean_note = acknowledgement_note.strip()

    pkg.status = "acknowledged"
    pkg.acknowledged_at = now_ts
    pkg.acknowledged_by_id = actor.user_id
    pkg.acknowledged_by_name = signer_name
    pkg.acknowledgement_note = clean_note
    pkg.updated_at = now_ts

    sfv_ids = {it.source_file_version_id for it in pkg.items if it.source_file_version_id}
    sfvs_by_id = (
        {
            s.id: s
            for s in session.scalars(
                select(SourceFileVersion).where(SourceFileVersion.id.in_(sfv_ids))
            ).all()
        }
        if sfv_ids
        else {}
    )
    for it in pkg.items:
        if it.item_kind == "deliverable" and it.source_file_version_id:
            sfv = sfvs_by_id.get(it.source_file_version_id)
            if sfv is not None and sfv.workflow_status == "delivered":
                sfv.workflow_status = "acknowledged"
                sfv.acknowledged_at = now_ts
                sfv.updated_at = now_ts
                session.add(
                    DeliveryLifecycleEvent(
                        organisation_id=actor.organisation_id,
                        project_id=pkg.project_id,
                        package_id=pkg.id,
                        document_id=it.document_id,
                        source_file_version_id=sfv.id,
                        event_type="document.acknowledged",
                        from_state="delivered",
                        to_state="acknowledged",
                        actor_id=actor.user_id,
                        actor_name=signer_name,
                        actor_role=actor.role,
                        client_visible=True,
                        summary=f"Client acknowledged '{sfv.logical_filename}' in {pkg.delivery_ref}.",
                        metadata_json={"delivery_ref": pkg.delivery_ref},
                        created_at=now_ts,
                    )
                )

    proj = session.get(Project, pkg.project_id)
    notify_internal_ids = {
        uid
        for uid in (
            pkg.created_by_id,
            pkg.delivered_by_id,
            proj.project_manager_id if proj else None,
        )
        if uid and uid != actor.user_id
    }
    for iuid in notify_internal_ids:
        emit_org_notification(
            session,
            organisation_id=actor.organisation_id,
            recipient_user_id=iuid,
            kind="delivery_acknowledged",
            title=f"Acknowledged: {pkg.delivery_ref}",
            body=f"{signer_name} acknowledged receipt & acceptance of {pkg.delivery_ref}.",
            link_path=f"/deliveries?package={pkg.id}",
        )

    session.add(
        DeliveryLifecycleEvent(
            organisation_id=actor.organisation_id,
            project_id=pkg.project_id,
            package_id=pkg.id,
            event_type="package.acknowledged",
            from_state="delivered",
            to_state="acknowledged",
            actor_id=actor.user_id,
            actor_name=signer_name,
            actor_role=actor.role,
            client_visible=True,
            summary=(
                f"Delivery {pkg.delivery_ref} acknowledged and accepted by {signer_name}."
                + (f" Note: {clean_note}" if clean_note else "")
            ),
            metadata_json={"acknowledgement_note": clean_note},
            created_at=now_ts,
        )
    )
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=pkg.project_id,
        actor_id=actor.user_id,
        action="delivery_package.acknowledged",
        entity_type="delivery_package",
        entity_id=pkg.id,
        summary=f"Delivery package {pkg.delivery_ref} acknowledged by '{signer_name}'.",
        metadata={"delivery_ref": pkg.delivery_ref, "note": clean_note},
    )
    session.commit()
    if actor.role == "client":
        return get_client_handover_delivery_detail(session, package_id=pkg.id, actor=actor)
    return get_delivery_package_detail(session, package_id=pkg.id, actor=actor)


def reopen_document_for_revision(
    session: Session,
    *,
    document_id: str,
    reason: str,
    actor: ActorContext,
) -> dict[str, Any]:
    """Open an approved, delivered, or acknowledged document for a controlled revision cycle."""
    require_review_permission(actor, "reopen document for revision")
    clean_reason = reason.strip()
    if len(clean_reason) < 3:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            "Provide a clear revision reason (at least 3 characters) when reopening a document.",
            http_status=422,
        )

    doc, sfv = resolve_document_and_version(session, document_id, actor)
    proj = session.get(Project, sfv.project_id)
    assert proj is not None

    if sfv.workflow_status in {"delivered", "acknowledged"}:
        require_project_management_permission(actor, "reopen delivered document for revision")
    elif not is_sfv_accessible_to_actor(sfv, proj, actor, require_reviewer_assignment=True):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "You are not assigned as the reviewer for this document.",
            http_status=403,
        )

    if sfv.state == "superseded":
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_VERSION_SUPERSEDED,
            f"Version v{sfv.version_number} of '{sfv.logical_filename}' is superseded; edit the active version instead.",
            http_status=422,
        )

    prev_wf = sfv.workflow_status
    now_ts = utcnow()
    sfv.workflow_status = "in_translation"
    sfv.approved_decision_id = None
    sfv.approved_content_sha256 = ""
    sfv.updated_at = now_ts
    proj.updated_at = now_ts

    total_segs = int(
        session.scalar(select(func.count(Segment.id)).where(Segment.document_id == doc.id)) or 0
    )
    session.add(
        DocumentReviewDecision(
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            document_id=doc.id,
            source_file_version_id=sfv.id,
            decision="returned_for_revision",
            from_workflow_status=prev_wf,
            to_workflow_status="in_translation",
            reviewer_id=actor.user_id,
            reason=clean_reason,
            total_segments=total_segs,
            approved_revision_no=0,
            content_sha256="",
            created_at=now_ts,
        )
    )
    session.add(
        DeliveryLifecycleEvent(
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            package_id=None,
            document_id=doc.id,
            source_file_version_id=sfv.id,
            event_type="document.reopened_for_revision",
            from_state=prev_wf,
            to_state="in_translation",
            actor_id=actor.user_id,
            actor_name=actor.display_name,
            actor_role=actor.role,
            client_visible=False,
            summary=(
                f"Reopened '{sfv.logical_filename}' v{sfv.version_number} from '{prev_wf}' "
                f"for controlled revision: {clean_reason}"
            ),
            metadata_json={"reason": clean_reason, "previous_workflow_status": prev_wf},
            created_at=now_ts,
        )
    )

    for recipient_uid in {sfv.assigned_translator_id, sfv.assigned_reviewer_id} - {None, actor.user_id}:
        emit_org_notification(
            session,
            organisation_id=actor.organisation_id,
            recipient_user_id=str(recipient_uid),
            kind="revision_opened",
            title=f"Revision Opened: {sfv.logical_filename}",
            body=clean_reason,
            link_path=f"/projects/{proj.id}/documents/{doc.id}/editor",
        )

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=proj.id,
        actor_id=actor.user_id,
        action="document.reopened_for_revision",
        entity_type="document",
        entity_id=doc.id,
        summary=f"Reopened '{sfv.logical_filename}' v{sfv.version_number} ({prev_wf} → in_translation): {clean_reason}",
    )
    session.commit()
    return get_document_lifecycle_details(session, document_id=doc.id, actor=actor)


def get_document_lifecycle_details(
    session: Session,
    *,
    document_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    """Return complete auditable lifecycle lineage for a document."""
    doc, sfv = resolve_document_and_version(session, document_id, actor)
    proj = session.get(Project, sfv.project_id)
    assert proj is not None
    doc_summary = get_document_details(session, doc.id, actor)
    live_digest, seg_snap = compute_document_content_sha256(session, doc.id)

    approval_is_current = bool(
        sfv.workflow_status in {"approved", "delivered", "acknowledged"}
        and (not sfv.approved_content_sha256 or sfv.approved_content_sha256 == live_digest)
    )

    raw_versions = list(
        session.scalars(
            select(SourceFileVersion)
            .where(
                SourceFileVersion.project_id == sfv.project_id,
                SourceFileVersion.logical_filename == sfv.logical_filename,
            )
            .order_by(SourceFileVersion.version_number.desc())
        ).all()
    )
    all_versions = (
        raw_versions
        if is_org_manager(actor)
        else [v for v in raw_versions if is_sfv_accessible_to_actor(v, proj, actor)]
    )
    version_models = {
        dm.source_file_version_id: dm.id
        for dm in session.scalars(
            select(DocumentModel).where(
                DocumentModel.source_file_version_id.in_([v.id for v in all_versions])
            )
        ).all()
    }

    decisions = list(
        session.scalars(
            select(DocumentReviewDecision)
            .where(DocumentReviewDecision.document_id.in_(list(version_models.values()) or [doc.id]))
            .order_by(DocumentReviewDecision.created_at.desc())
        ).all()
    )

    pkg_item_rows = session.execute(
        select(DeliveryPackageItem, DeliveryPackage)
        .join(DeliveryPackage, DeliveryPackage.id == DeliveryPackageItem.package_id)
        .where(
            or_(
                DeliveryPackageItem.document_id.in_(list(version_models.values()) or [doc.id]),
                DeliveryPackageItem.source_file_version_id.in_([v.id for v in all_versions]),
            ),
            DeliveryPackageItem.item_kind == "deliverable",
        )
        .order_by(DeliveryPackage.prepared_at.desc())
    ).all()

    events = list(
        session.scalars(
            select(DeliveryLifecycleEvent)
            .where(
                or_(
                    DeliveryLifecycleEvent.document_id.in_(list(version_models.values()) or [doc.id]),
                    DeliveryLifecycleEvent.source_file_version_id.in_([v.id for v in all_versions]),
                )
            )
            .order_by(DeliveryLifecycleEvent.created_at.desc())
            .limit(60)
        ).all()
    )

    users_map = _load_users_by_id(
        session,
        {d.reviewer_id for d in decisions if d.reviewer_id}
        | {v.approved_by_id for v in all_versions if v.approved_by_id},
    )

    return {
        "document": doc_summary,
        "current_content_sha256": live_digest,
        "segment_revision_summary": {
            "segment_count": seg_snap["segment_count"],
            "head_revision_sum": seg_snap["head_revision_sum"],
        },
        "approval_is_current": approval_is_current,
        "needs_reapproval": not approval_is_current,
        "versions": [
            {
                "source_file_version_id": v.id,
                "document_id": version_models.get(v.id),
                "version_number": v.version_number,
                "state": v.state,
                "workflow_status": v.workflow_status,
                "approved_revision_no": int(v.approved_revision_no or 0),
                "approved_by_name": users_map[v.approved_by_id].display_name
                if v.approved_by_id and v.approved_by_id in users_map
                else None,
                "approved_at": _iso(v.approved_at),
                "delivered_revision_no": int(v.delivered_revision_no or 0),
                "delivered_at": _iso(v.delivered_at),
                "acknowledged_at": _iso(v.acknowledged_at),
                "created_at": _iso(v.created_at),
            }
            for v in all_versions
        ],
        "approval_history": [
            {
                "id": d.id,
                "decision": d.decision,
                "from_workflow_status": d.from_workflow_status,
                "to_workflow_status": d.to_workflow_status,
                "approved_revision_no": int(d.approved_revision_no or 0),
                "content_sha256": d.content_sha256,
                "reviewer_name": users_map[d.reviewer_id].display_name
                if d.reviewer_id and d.reviewer_id in users_map
                else "System",
                "reason": d.reason,
                "reviewed_segments": d.reviewed_segments,
                "total_segments": d.total_segments,
                "created_at": _iso(d.created_at),
            }
            for d in decisions
        ],
        "deliveries": [
            {
                "package_id": pkg.id,
                "delivery_ref": pkg.delivery_ref,
                "revision_number": pkg.revision_number,
                "package_status": pkg.status,
                "version_number": it.version_number,
                "approved_revision_no": it.approved_revision_no,
                "approved_content_sha256": it.approved_content_sha256,
                "deliverable_filename": it.deliverable_filename,
                "sha256": it.sha256,
                "prepared_at": _iso(pkg.prepared_at),
                "delivered_at": _iso(pkg.delivered_at),
                "acknowledged_at": _iso(pkg.acknowledged_at),
                "acknowledged_by_name": pkg.acknowledged_by_name,
            }
            for it, pkg in pkg_item_rows
        ],
        "lifecycle_events": [
            {
                "id": ev.id,
                "event_type": ev.event_type,
                "from_state": ev.from_state,
                "to_state": ev.to_state,
                "actor_name": ev.actor_name,
                "actor_role": ev.actor_role,
                "summary": ev.summary,
                "created_at": _iso(ev.created_at),
            }
            for ev in events
        ],
    }


def _serialize_internal_package(
    pkg: DeliveryPackage,
    *,
    projects_by_id: dict[str, Project],
    users_by_id: dict[str, User],
    refs_by_id: dict[str, str],
    include_details: bool = False,
) -> dict[str, Any]:
    proj = projects_by_id.get(pkg.project_id)
    creator = users_by_id.get(pkg.created_by_id or "")
    ready_user = users_by_id.get(pkg.ready_by_id or "")
    delivered_user = users_by_id.get(pkg.delivered_by_id or "")

    payload: dict[str, Any] = {
        "id": pkg.id,
        "project_id": pkg.project_id,
        "project_name": proj.name if proj is not None else "Project",
        "delivery_ref": pkg.delivery_ref,
        "revision_number": pkg.revision_number,
        "title": pkg.title,
        "status": pkg.status,
        "source_locale": pkg.source_locale,
        "target_locale": pkg.target_locale,
        "client_name": pkg.client_name or (proj.client_name if proj is not None else ""),
        "recipient": {
            "user_id": pkg.recipient_user_id,
            "name": pkg.recipient_name,
            "email": pkg.recipient_email,
            "organisation": pkg.recipient_organisation,
        },
        "delivery_notes": pkg.delivery_notes,
        "internal_notes": pkg.internal_notes,
        "include_xliff": pkg.include_xliff,
        "document_count": pkg.document_count,
        "total_words": pkg.total_words,
        "package_artifact_id": pkg.package_artifact_id,
        "package_filename": pkg.package_filename,
        "package_sha256": pkg.package_sha256,
        "package_size_bytes": pkg.package_size_bytes,
        "download_url": f"/api/v1/delivery-packages/{pkg.id}/download" if pkg.package_artifact_id else None,
        "manifest_url": f"/api/v1/delivery-packages/{pkg.id}/manifest",
        "supersedes_package_id": pkg.supersedes_package_id,
        "supersedes_delivery_ref": refs_by_id.get(pkg.supersedes_package_id or ""),
        "superseded_by_package_id": pkg.superseded_by_package_id,
        "superseded_by_delivery_ref": refs_by_id.get(pkg.superseded_by_package_id or ""),
        "revision_reason": pkg.revision_reason,
        "created_by_id": pkg.created_by_id,
        "created_by_name": creator.display_name if creator is not None else "System",
        "prepared_at": _iso(pkg.prepared_at),
        "ready_at": _iso(pkg.ready_at),
        "ready_by_name": ready_user.display_name if ready_user is not None else None,
        "delivered_at": _iso(pkg.delivered_at),
        "delivered_by_name": delivered_user.display_name if delivered_user is not None else None,
        "acknowledged_at": _iso(pkg.acknowledged_at),
        "acknowledged_by_name": pkg.acknowledged_by_name or None,
        "acknowledgement_note": pkg.acknowledgement_note,
        "revised_at": _iso(pkg.revised_at),
        "updated_at": _iso(pkg.updated_at),
    }

    payload["items"] = [
        {
            "id": it.id,
            "item_kind": it.item_kind,
            "document_id": it.document_id,
            "source_file_version_id": it.source_file_version_id,
            "approval_decision_id": it.approval_decision_id,
            "artifact_id": it.artifact_id,
            "logical_filename": it.logical_filename,
            "deliverable_filename": it.deliverable_filename,
            "archive_member_path": it.archive_member_path,
            "file_format": it.file_format,
            "source_locale": it.source_locale,
            "target_locale": it.target_locale,
            "version_number": it.version_number,
            "approved_revision_no": it.approved_revision_no,
            "approved_content_sha256": it.approved_content_sha256,
            "approved_by_name": it.approved_by_name,
            "approved_at": _iso(it.approved_at),
            "total_segments": it.total_segments,
            "total_words": it.total_words,
            "sha256": it.sha256,
            "size_bytes": it.size_bytes,
            "download_url": f"/api/v1/artifacts/{it.artifact_id}/download",
        }
        for it in sorted(pkg.items, key=lambda x: (x.item_kind != "deliverable", x.logical_filename))
    ]

    if include_details:
        payload["manifest"] = pkg.manifest_json or {}
        payload["events"] = [
            {
                "id": ev.id,
                "event_type": ev.event_type,
                "from_state": ev.from_state,
                "to_state": ev.to_state,
                "actor_name": ev.actor_name,
                "actor_role": ev.actor_role,
                "client_visible": ev.client_visible,
                "summary": ev.summary,
                "metadata": ev.metadata_json or {},
                "created_at": _iso(ev.created_at),
            }
            for ev in sorted(pkg.events, key=lambda e: ensure_utc(e.created_at), reverse=True)
        ]
    return payload


def list_delivery_packages(
    session: Session,
    *,
    actor: ActorContext,
    project_id: str | None = None,
    client_query: str | None = None,
    source_locale: str | None = None,
    target_locale: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """List internal delivery packages with batched project/user lookups."""
    require_roles(actor, {"admin", "pm"}, "view delivery packages")

    stmt = (
        select(DeliveryPackage)
        .where(DeliveryPackage.organisation_id == actor.organisation_id)
        .options(selectinload(DeliveryPackage.items))
        .order_by(DeliveryPackage.prepared_at.desc())
    )
    if project_id and project_id.strip():
        stmt = stmt.where(DeliveryPackage.project_id == project_id.strip())
    if status_filter and status_filter.strip() and status_filter.strip() != "all":
        stmt = stmt.where(DeliveryPackage.status == status_filter.strip())
    if source_locale and source_locale.strip():
        stmt = stmt.where(DeliveryPackage.source_locale == source_locale.strip())
    if target_locale and target_locale.strip():
        stmt = stmt.where(DeliveryPackage.target_locale == target_locale.strip())
    if client_query and client_query.strip():
        cq = f"%{client_query.strip()}%"
        stmt = stmt.where(
            or_(
                DeliveryPackage.client_name.ilike(cq),
                DeliveryPackage.recipient_organisation.ilike(cq),
                DeliveryPackage.recipient_name.ilike(cq),
            )
        )
    if search and search.strip():
        sq = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                DeliveryPackage.delivery_ref.ilike(sq),
                DeliveryPackage.title.ilike(sq),
                DeliveryPackage.client_name.ilike(sq),
                DeliveryPackage.recipient_name.ilike(sq),
            )
        )

    rows = list(session.scalars(stmt).all())

    if date_from and date_from.strip():
        try:
            dt_from = ensure_utc(datetime.fromisoformat(date_from.strip().replace("Z", "+00:00")))
            rows = [r for r in rows if ensure_utc(r.prepared_at) >= dt_from]
        except ValueError:
            pass
    if date_to and date_to.strip():
        try:
            raw_to = date_to.strip()
            if len(raw_to) == 10:
                raw_to = f"{raw_to}T23:59:59+00:00"
            dt_to = ensure_utc(datetime.fromisoformat(raw_to.replace("Z", "+00:00")))
            rows = [r for r in rows if ensure_utc(r.prepared_at) <= dt_to]
        except ValueError:
            pass

    proj_ids = {r.project_id for r in rows}
    projects_by_id = (
        {p.id: p for p in session.scalars(select(Project).where(Project.id.in_(proj_ids))).all()}
        if proj_ids
        else {}
    )
    user_ids = {
        uid
        for r in rows
        for uid in (r.created_by_id, r.ready_by_id, r.delivered_by_id)
        if uid
    }
    users_by_id = _load_users_by_id(session, user_ids)
    related_pkg_ids = {
        pid
        for r in rows
        for pid in (r.supersedes_package_id, r.superseded_by_package_id)
        if pid
    }
    refs_by_id = (
        {
            pid: ref
            for pid, ref in session.execute(
                select(DeliveryPackage.id, DeliveryPackage.delivery_ref).where(
                    DeliveryPackage.id.in_(related_pkg_ids)
                )
            ).all()
        }
        if related_pkg_ids
        else {}
    )

    items_out = [
        _serialize_internal_package(
            r,
            projects_by_id=projects_by_id,
            users_by_id=users_by_id,
            refs_by_id=refs_by_id,
            include_details=False,
        )
        for r in rows
    ]
    return {"total": len(items_out), "items": items_out}


def get_delivery_package_detail(
    session: Session,
    *,
    package_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    require_roles(actor, {"admin", "pm"}, "inspect delivery package")
    pkg = session.scalar(
        select(DeliveryPackage)
        .where(
            DeliveryPackage.id == package_id,
            DeliveryPackage.organisation_id == actor.organisation_id,
        )
        .options(selectinload(DeliveryPackage.items), selectinload(DeliveryPackage.events))
        .execution_options(populate_existing=True)
    )
    if pkg is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Delivery package '{package_id}' not found.",
            http_status=404,
        )
    proj = session.get(Project, pkg.project_id)
    projects_by_id = {proj.id: proj} if proj is not None else {}
    users_by_id = _load_users_by_id(
        session,
        {uid for uid in (pkg.created_by_id, pkg.ready_by_id, pkg.delivered_by_id) if uid},
    )
    rel_ids = {pid for pid in (pkg.supersedes_package_id, pkg.superseded_by_package_id) if pid}
    refs_by_id = (
        {
            pid: ref
            for pid, ref in session.execute(
                select(DeliveryPackage.id, DeliveryPackage.delivery_ref).where(
                    DeliveryPackage.id.in_(rel_ids)
                )
            ).all()
        }
        if rel_ids
        else {}
    )
    return _serialize_internal_package(
        pkg,
        projects_by_id=projects_by_id,
        users_by_id=users_by_id,
        refs_by_id=refs_by_id,
        include_details=True,
    )


def _serialize_client_handover_package(
    pkg: DeliveryPackage,
    *,
    project_name: str,
    refs_by_id: dict[str, str],
    can_acknowledge: bool,
    include_timeline: bool = False,
) -> dict[str, Any]:
    """Strict client-safe serializer: zero internal_notes, comments, QA overrides, or internal IDs."""
    download_released = pkg.status in {"delivered", "acknowledged", "revised"}
    out: dict[str, Any] = {
        "id": pkg.id,
        "delivery_ref": pkg.delivery_ref,
        "revision_number": pkg.revision_number,
        "title": pkg.title,
        "status": pkg.status,
        "handover_category": "pending" if pkg.status == "ready" else "completed",
        "project_id": pkg.project_id,
        "project_name": project_name,
        "client_name": pkg.client_name,
        "source_locale": pkg.source_locale,
        "target_locale": pkg.target_locale,
        "recipient_name": pkg.recipient_name,
        "recipient_organisation": pkg.recipient_organisation,
        "delivery_notes": pkg.delivery_notes,
        "document_count": pkg.document_count,
        "total_words": pkg.total_words,
        "package_filename": pkg.package_filename if download_released else None,
        "package_sha256": pkg.package_sha256 if download_released else None,
        "package_size_bytes": pkg.package_size_bytes if download_released else 0,
        "download_url": (
            f"/api/v1/delivery-packages/{pkg.id}/download"
            if download_released and pkg.package_artifact_id
            else None
        ),
        "manifest_url": (
            f"/api/v1/delivery-packages/{pkg.id}/manifest"
            if download_released
            else None
        ),
        "supersedes_delivery_ref": refs_by_id.get(pkg.supersedes_package_id or ""),
        "superseded_by_delivery_ref": refs_by_id.get(pkg.superseded_by_package_id or ""),
        "revision_reason": pkg.revision_reason if pkg.supersedes_package_id else "",
        "ready_at": _iso(pkg.ready_at),
        "delivered_at": _iso(pkg.delivered_at),
        "acknowledged_at": _iso(pkg.acknowledged_at),
        "acknowledged_by_name": pkg.acknowledged_by_name or None,
        "acknowledgement_note": pkg.acknowledgement_note,
        "revised_at": _iso(pkg.revised_at),
        "can_acknowledge": bool(can_acknowledge and pkg.status == "delivered"),
        "manifest_schema_version": str((pkg.manifest_json or {}).get("schema_version") or "1.0"),
        "evidence_available": bool((pkg.manifest_json or {}).get("evidence_summary")),
        "evidence_url": (
            f"/api/v1/handover/deliveries/{pkg.id}/evidence" if download_released else None
        ),
        "deliverables": [
            {
                "id": it.id,
                "item_kind": it.item_kind,
                "original_filename": it.logical_filename,
                "deliverable_filename": it.deliverable_filename,
                "file_format": it.file_format,
                "source_locale": it.source_locale,
                "target_locale": it.target_locale,
                "version_number": it.version_number,
                "approved_revision_no": it.approved_revision_no,
                "total_words": it.total_words,
                "sha256": it.sha256,
                "size_bytes": it.size_bytes,
                "download_url": (
                    f"/api/v1/artifacts/{it.artifact_id}/download"
                    if download_released
                    else None
                ),
            }
            for it in sorted(pkg.items, key=lambda x: x.logical_filename)
            if it.item_kind in {"deliverable", "xliff"}
        ],
        "supporting_files": [
            {
                "id": it.id,
                "filename": it.deliverable_filename,
                "file_format": it.file_format,
                "sha256": it.sha256,
                "size_bytes": it.size_bytes,
                "download_url": (
                    f"/api/v1/artifacts/{it.artifact_id}/download"
                    if download_released
                    else None
                ),
            }
            for it in sorted(pkg.items, key=lambda x: x.deliverable_filename)
            if it.item_kind == "supporting"
        ],
    }

    if include_timeline:
        out["timeline"] = [
            {
                "id": ev.id,
                "event_type": ev.event_type,
                "to_state": ev.to_state,
                "summary": ev.summary,
                "created_at": _iso(ev.created_at),
            }
            for ev in sorted(pkg.events, key=lambda e: ensure_utc(e.created_at), reverse=True)
            if ev.client_visible
        ]
    return out


def list_client_handover_deliveries(
    session: Session,
    *,
    actor: ActorContext,
    project_id: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    """Return authorized pending & completed client deliveries with strict field sanitization."""
    require_roles(actor, {"client", "admin", "pm"}, "view Client Handover Workspace")

    ack_by_project: dict[str, bool] = {}
    stmt = (
        select(DeliveryPackage)
        .where(
            DeliveryPackage.organisation_id == actor.organisation_id,
            DeliveryPackage.status.in_(("ready", "delivered", "acknowledged", "revised")),
        )
        .options(selectinload(DeliveryPackage.items))
        .order_by(DeliveryPackage.prepared_at.desc())
    )

    if actor.role == "client":
        memberships = list(
            session.scalars(
                select(ProjectClientMembership).where(
                    ProjectClientMembership.organisation_id == actor.organisation_id,
                    ProjectClientMembership.user_id == actor.user_id,
                )
            ).all()
        )
        ack_by_project = {m.project_id: bool(m.can_acknowledge) for m in memberships}
        allowed_project_ids = set(ack_by_project.keys())
        if allowed_project_ids:
            stmt = stmt.where(
                or_(
                    DeliveryPackage.recipient_user_id == actor.user_id,
                    DeliveryPackage.project_id.in_(allowed_project_ids),
                )
            )
        else:
            stmt = stmt.where(DeliveryPackage.recipient_user_id == actor.user_id)

    if project_id and project_id.strip():
        stmt = stmt.where(DeliveryPackage.project_id == project_id.strip())
    if status_filter and status_filter.strip() and status_filter.strip() != "all":
        sf = status_filter.strip()
        if sf == "pending":
            stmt = stmt.where(DeliveryPackage.status == "ready")
        elif sf == "completed":
            stmt = stmt.where(DeliveryPackage.status.in_(("delivered", "acknowledged")))
        else:
            stmt = stmt.where(DeliveryPackage.status == sf)
    if search and search.strip():
        sq = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                DeliveryPackage.delivery_ref.ilike(sq),
                DeliveryPackage.title.ilike(sq),
                DeliveryPackage.client_name.ilike(sq),
            )
        )

    rows = list(session.scalars(stmt).all())
    proj_ids = {r.project_id for r in rows}
    proj_names = (
        {
            pid: pname
            for pid, pname in session.execute(
                select(Project.id, Project.name).where(Project.id.in_(proj_ids))
            ).all()
        }
        if proj_ids
        else {}
    )
    rel_ids = {
        pid
        for r in rows
        for pid in (r.supersedes_package_id, r.superseded_by_package_id)
        if pid
    }
    refs_by_id = (
        {
            pid: ref
            for pid, ref in session.execute(
                select(DeliveryPackage.id, DeliveryPackage.delivery_ref).where(
                    DeliveryPackage.id.in_(rel_ids)
                )
            ).all()
        }
        if rel_ids
        else {}
    )

    items_out = []
    for r in rows:
        can_ack = (
            True
            if is_org_manager(actor)
            else (r.recipient_user_id == actor.user_id or ack_by_project.get(r.project_id, False))
        )
        items_out.append(
            _serialize_client_handover_package(
                r,
                project_name=proj_names.get(r.project_id, "Project"),
                refs_by_id=refs_by_id,
                can_acknowledge=can_ack,
                include_timeline=False,
            )
        )

    pending_cnt = sum(1 for r in rows if r.status == "ready")
    awaiting_ack_cnt = sum(1 for r in rows if r.status == "delivered")
    acknowledged_cnt = sum(1 for r in rows if r.status == "acknowledged")
    return {
        "summary": {
            "total": len(items_out),
            "pending_handover": pending_cnt,
            "awaiting_acknowledgement": awaiting_ack_cnt,
            "acknowledged": acknowledged_cnt,
        },
        "items": items_out,
    }


def get_client_handover_delivery_detail(
    session: Session,
    *,
    package_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    require_roles(actor, {"client", "admin", "pm"}, "inspect client handover delivery")
    pkg = session.scalar(
        select(DeliveryPackage)
        .where(
            DeliveryPackage.id == package_id,
            DeliveryPackage.organisation_id == actor.organisation_id,
            DeliveryPackage.status.in_(("ready", "delivered", "acknowledged", "revised")),
        )
        .options(selectinload(DeliveryPackage.items), selectinload(DeliveryPackage.events))
    )
    if pkg is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Handover delivery package not found.",
            http_status=404,
        )
    if not is_client_authorized_for_package(session, actor=actor, pkg=pkg):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "You do not have access to this project's delivery packages.",
            http_status=403,
        )

    can_ack = is_client_authorized_for_package(
        session,
        actor=actor,
        pkg=pkg,
        require_acknowledge_permission=True,
    )
    proj = session.get(Project, pkg.project_id)
    rel_ids = {pid for pid in (pkg.supersedes_package_id, pkg.superseded_by_package_id) if pid}
    refs_by_id = (
        {
            pid: ref
            for pid, ref in session.execute(
                select(DeliveryPackage.id, DeliveryPackage.delivery_ref).where(
                    DeliveryPackage.id.in_(rel_ids)
                )
            ).all()
        }
        if rel_ids
        else {}
    )
    return _serialize_client_handover_package(
        pkg,
        project_name=proj.name if proj is not None else "Project",
        refs_by_id=refs_by_id,
        can_acknowledge=can_ack,
        include_timeline=True,
    )


def get_client_handover_delivery_evidence(
    session: Session,
    *,
    package_id: str,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> dict[str, Any]:
    """Read-only, client-authorized verification evidence for one delivered package.

    Evidence is projected from the persisted export validation rows at request time, so it works
    identically for schema-1.0 and schema-1.1 packages and always matches what was recorded (it
    is never recomputed from the current document state, and a client can never edit it).
    """
    require_roles(actor, {"client", "admin", "pm"}, "inspect delivery verification evidence")
    pkg = session.scalar(
        select(DeliveryPackage)
        .where(
            DeliveryPackage.id == package_id,
            DeliveryPackage.organisation_id == actor.organisation_id,
        )
        .options(selectinload(DeliveryPackage.items))
    )
    if pkg is None or pkg.status not in {"ready", "delivered", "acknowledged", "revised"}:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Handover delivery package not found.",
            http_status=404,
        )
    if not is_client_authorized_for_package(session, actor=actor, pkg=pkg):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "You do not have access to this project's delivery packages.",
            http_status=403,
        )

    proj = session.get(Project, pkg.project_id)
    items = sorted(
        (it for it in pkg.items if it.item_kind in {"deliverable", "xliff"}),
        key=lambda it: it.logical_filename,
    )
    export_rows = _load_export_deliveries_for_items(
        session, organisation_id=pkg.organisation_id, items=items
    )

    documents: list[dict[str, Any]] = []
    for it in items:
        documents.append(
            {
                "deliverable_id": it.id,
                "document_name": it.logical_filename,
                "deliverable_filename": it.deliverable_filename,
                "file_format": it.file_format,
                "source_locale": it.source_locale,
                "target_locale": it.target_locale,
                "sha256": it.sha256,
                "size_bytes": it.size_bytes,
                "approved_revision_no": it.approved_revision_no,
                "evidence": _document_evidence_block(it, export_rows),
            }
        )

    package_checks = [
        build_package_check(
            package_sha256=pkg.package_sha256,
            package_size_bytes=pkg.package_size_bytes,
            deliverable_count=sum(1 for it in items if it.item_kind == "deliverable"),
        )
    ]
    summary = summarize(documents=documents, package_checks=package_checks)

    return {
        "delivery_ref": pkg.delivery_ref,
        "revision_number": pkg.revision_number,
        "title": pkg.title,
        "status": pkg.status,
        "project_name": proj.name if proj is not None else "Project",
        "source_locale": pkg.source_locale,
        "target_locale": pkg.target_locale,
        "delivered_at": _iso(pkg.delivered_at),
        "acknowledged_at": _iso(pkg.acknowledged_at),
        "manifest_schema_version": str((pkg.manifest_json or {}).get("schema_version") or "1.0"),
        "evidence_schema_version": EVIDENCE_SCHEMA_VERSION,
        "overall_status": summary["overall_status"],
        "summary": summary,
        "package": {
            "filename": pkg.package_filename or None,
            "sha256": pkg.package_sha256 or None,
            "size_bytes": pkg.package_size_bytes,
            "checks": package_checks,
        },
        "documents": documents,
        "notes": list(EVIDENCE_NOTES),
        # Phase 16 — additive: the signed-attestation state for this exact package. Present even
        # when no attestation exists, so a client sees an honest "unsigned" state rather than a
        # missing key it might read as success.
        "attestation": describe_attestation_for_client(
            session, pkg=pkg, store=store, settings=settings
        ),
        "read_only": True,
    }


def _authorize_handover_package_access(
    session: Session,
    *,
    package_id: str,
    actor: ActorContext,
) -> DeliveryPackage:
    """Shared authorization for the signed-attestation handover endpoints.

    Mirrors ``get_client_handover_delivery_evidence`` exactly: role gate, organisation scope,
    package state, then project/recipient grant. A package in another organisation answers 404
    (no existence leak); an authorized-but-wrong client answers 403.
    """
    pkg = session.scalar(
        select(DeliveryPackage)
        .where(
            DeliveryPackage.id == package_id,
            DeliveryPackage.organisation_id == actor.organisation_id,
        )
    )
    if pkg is None or pkg.status not in {"ready", "delivered", "acknowledged", "revised"}:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Handover delivery package not found.",
            http_status=404,
        )
    if not is_client_authorized_for_package(session, actor=actor, pkg=pkg):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "You do not have access to this project's delivery packages.",
            http_status=403,
        )
    return pkg


def get_client_handover_attestation(
    session: Session,
    *,
    package_id: str,
    actor: ActorContext,
    store: ArtifactStore,
) -> tuple[str, bytes, str]:
    """Return ``(filename, payload, sha256)`` for the detached attestation download.

    Read-only and idempotent: the bytes come from the immutable stored artifact, so repeated
    downloads return the identical signed document (never a freshly minted signature).
    """
    require_roles(actor, {"client", "admin", "pm"}, "download delivery attestation")
    pkg = _authorize_handover_package_access(session, package_id=package_id, actor=actor)
    loaded = load_attestation_bytes(session, pkg=pkg, store=store)
    if loaded is None:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            "This delivery has no signed attestation to download.",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=404,
        )
    artifact, raw_bytes = loaded
    return f"{pkg.delivery_ref}_attestation.json", raw_bytes, artifact.sha256


def get_client_handover_attestation_public_key(
    session: Session,
    *,
    package_id: str,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> dict[str, Any]:
    """Return the trusted public key material needed to verify this package's attestation."""
    require_roles(actor, {"client", "admin", "pm"}, "download delivery attestation public key")
    pkg = _authorize_handover_package_access(session, package_id=package_id, actor=actor)
    return public_key_document_for_package(session, pkg=pkg, store=store, settings=settings)


def list_project_client_access(
    session: Session,
    *,
    project_id: str,
    actor: ActorContext,
) -> dict[str, Any]:
    require_roles(actor, {"admin", "pm"}, "manage project client access")
    proj = session.get(Project, project_id)
    if proj is None or proj.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Project '{project_id}' not found.",
            http_status=404,
        )
    memberships = list(
        session.scalars(
            select(ProjectClientMembership).where(
                ProjectClientMembership.project_id == proj.id
            )
        ).all()
    )
    client_users = list(
        session.scalars(
            select(User)
            .where(
                User.organisation_id == actor.organisation_id,
                User.role == "client",
                User.is_active.is_(True),
            )
            .order_by(User.display_name.asc())
        ).all()
    )
    users_by_id = {u.id: u for u in client_users}
    return {
        "project_id": proj.id,
        "memberships": [
            {
                "user_id": m.user_id,
                "display_name": users_by_id[m.user_id].display_name if m.user_id in users_by_id else "Client",
                "email": users_by_id[m.user_id].email if m.user_id in users_by_id else "",
                "can_acknowledge": m.can_acknowledge,
                "created_at": _iso(m.created_at),
            }
            for m in memberships
            if m.user_id in users_by_id
        ],
        "available_client_users": [
            {
                "id": u.id,
                "display_name": u.display_name,
                "email": u.email,
                "job_title": u.job_title,
            }
            for u in client_users
        ],
    }


def update_project_client_access(
    session: Session,
    *,
    project_id: str,
    grants: list[dict[str, Any]],
    actor: ActorContext,
) -> dict[str, Any]:
    require_roles(actor, {"admin", "pm"}, "update project client access")
    proj = session.get(Project, project_id)
    if proj is None or proj.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Project '{project_id}' not found.",
            http_status=404,
        )

    existing = {
        m.user_id: m
        for m in session.scalars(
            select(ProjectClientMembership).where(ProjectClientMembership.project_id == proj.id)
        ).all()
    }
    desired: dict[str, bool] = {}
    for g in grants:
        uid = str(g.get("user_id") or "").strip()
        if uid:
            desired[uid] = bool(g.get("can_acknowledge", True))

    valid_clients: set[str] = set()
    for uid in desired:
        validated_client = validate_org_user_assignment(
            session,
            uid,
            organisation_id=actor.organisation_id,
            allowed_roles={"client"},
            field_label="project client member",
        )
        assert validated_client is not None
        valid_clients.add(validated_client.id)

    for uid, row in list(existing.items()):
        if uid not in valid_clients:
            session.delete(row)

    now_ts = utcnow()
    for uid in valid_clients:
        can_ack = desired[uid]
        if uid in existing:
            existing[uid].can_acknowledge = can_ack
        else:
            session.add(
                ProjectClientMembership(
                    organisation_id=actor.organisation_id,
                    project_id=proj.id,
                    user_id=uid,
                    can_acknowledge=can_ack,
                    granted_by_id=actor.user_id,
                    created_at=now_ts,
                )
            )

    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=proj.id,
        actor_id=actor.user_id,
        action="project.client_access_updated",
        entity_type="project",
        entity_id=proj.id,
        summary=f"Updated client handover portal memberships ({len(valid_clients)} client account(s)) on '{proj.name}'.",
    )
    session.commit()
    return list_project_client_access(session, project_id=proj.id, actor=actor)


def build_delivery_operations_report(
    session: Session,
    *,
    actor: ActorContext,
    client_query: str | None = None,
    project_id: str | None = None,
    source_locale: str | None = None,
    target_locale: str | None = None,
    status_filter: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    """Batched operational delivery & handover reporting (strictly <= 7 SQL queries)."""
    require_project_management_permission(actor, "view delivery reporting")

    # Query 1: All non-archived projects in org
    projects = list(
        session.scalars(
            select(Project)
            .where(Project.organisation_id == actor.organisation_id)
            .order_by(Project.updated_at.desc())
        ).all()
    )
    projects_by_id = {p.id: p for p in projects}

    # Query 2: Grouped ready document lifecycle counts per project (1 SQL query!)
    doc_lifecycle_rows = session.execute(
        select(
            SourceFileVersion.project_id,
            func.count(SourceFileVersion.id),
            func.coalesce(
                func.sum(
                    case(
                        (
                            SourceFileVersion.workflow_status.in_(
                                ("approved", "delivered", "acknowledged")
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            SourceFileVersion.workflow_status.in_(("delivered", "acknowledged")),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case((SourceFileVersion.workflow_status == "acknowledged", 1), else_=0)
                ),
                0,
            ),
        )
        .where(
            SourceFileVersion.organisation_id == actor.organisation_id,
            SourceFileVersion.state == "ready",
        )
        .group_by(SourceFileVersion.project_id)
    ).all()
    doc_stats_by_proj = {
        pid: {
            "ready_docs": int(tot or 0),
            "approved_docs": int(appr or 0),
            "delivered_docs": int(deliv or 0),
            "acknowledged_docs": int(ack or 0),
        }
        for pid, tot, appr, deliv, ack in doc_lifecycle_rows
    }

    # Query 3: Filtered delivery packages
    pkg_stmt = (
        select(DeliveryPackage)
        .where(DeliveryPackage.organisation_id == actor.organisation_id)
        .order_by(DeliveryPackage.prepared_at.desc())
    )
    if project_id and project_id.strip():
        pkg_stmt = pkg_stmt.where(DeliveryPackage.project_id == project_id.strip())
    if source_locale and source_locale.strip():
        pkg_stmt = pkg_stmt.where(DeliveryPackage.source_locale == source_locale.strip())
    if target_locale and target_locale.strip():
        pkg_stmt = pkg_stmt.where(DeliveryPackage.target_locale == target_locale.strip())
    if status_filter and status_filter.strip() and status_filter.strip() != "all":
        pkg_stmt = pkg_stmt.where(DeliveryPackage.status == status_filter.strip())
    if client_query and client_query.strip():
        cq = f"%{client_query.strip()}%"
        pkg_stmt = pkg_stmt.where(
            or_(
                DeliveryPackage.client_name.ilike(cq),
                DeliveryPackage.recipient_organisation.ilike(cq),
                DeliveryPackage.recipient_name.ilike(cq),
            )
        )
    if search and search.strip():
        sq = f"%{search.strip()}%"
        pkg_stmt = pkg_stmt.where(
            or_(
                DeliveryPackage.delivery_ref.ilike(sq),
                DeliveryPackage.title.ilike(sq),
                DeliveryPackage.client_name.ilike(sq),
            )
        )
    packages = list(session.scalars(pkg_stmt).all())

    if date_from and date_from.strip():
        try:
            dt_from = ensure_utc(datetime.fromisoformat(date_from.strip().replace("Z", "+00:00")))
            packages = [p for p in packages if ensure_utc(p.prepared_at) >= dt_from]
        except ValueError:
            pass
    if date_to and date_to.strip():
        try:
            raw_to = date_to.strip()
            if len(raw_to) == 10:
                raw_to = f"{raw_to}T23:59:59+00:00"
            dt_to = ensure_utc(datetime.fromisoformat(raw_to.replace("Z", "+00:00")))
            packages = [p for p in packages if ensure_utc(p.prepared_at) <= dt_to]
        except ValueError:
            pass

    pkg_ids = [p.id for p in packages]
    pkgs_by_id = {p.id: p for p in packages}

    # Query 4: Deliverable items for matched packages + SFV upload timestamps for turnaround calculation
    item_rows = (
        session.execute(
            select(DeliveryPackageItem, SourceFileVersion.created_at)
            .outerjoin(
                SourceFileVersion,
                SourceFileVersion.id == DeliveryPackageItem.source_file_version_id,
            )
            .where(
                DeliveryPackageItem.package_id.in_(pkg_ids),
                DeliveryPackageItem.item_kind == "deliverable",
            )
            .order_by(DeliveryPackageItem.created_at.desc())
        ).all()
        if pkg_ids
        else []
    )

    # Query 5: Responsible users map
    user_ids = {
        uid
        for p in packages
        for uid in (p.created_by_id, p.delivered_by_id)
        if uid
    }
    users_by_id = _load_users_by_id(session, user_ids)

    pending_deliveries = sum(1 for p in packages if p.status in {"prepared", "ready"})
    completed_deliveries = sum(1 for p in packages if p.status in {"delivered", "acknowledged"})
    acknowledged_deliveries = sum(1 for p in packages if p.status == "acknowledged")
    awaiting_acknowledgement = sum(1 for p in packages if p.status == "delivered")
    revised_deliveries = sum(1 for p in packages if p.status == "revised")

    upload_to_delivery_hours: list[float] = []
    delivery_to_ack_hours: list[float] = []
    for p in packages:
        if p.delivered_at and p.acknowledged_at:
            delta_ack = (ensure_utc(p.acknowledged_at) - ensure_utc(p.delivered_at)).total_seconds() / 3600.0
            if delta_ack >= 0:
                delivery_to_ack_hours.append(delta_ack)

    document_audit_trail: list[dict[str, Any]] = []
    for it, sfv_created_at in item_rows:
        pkg = pkgs_by_id.get(it.package_id)
        if pkg is None:
            continue
        proj = projects_by_id.get(pkg.project_id)
        if pkg.delivered_at and sfv_created_at:
            delta_dlv = (ensure_utc(pkg.delivered_at) - ensure_utc(sfv_created_at)).total_seconds() / 3600.0
            if delta_dlv >= 0:
                upload_to_delivery_hours.append(delta_dlv)
        document_audit_trail.append(
            {
                "item_id": it.id,
                "package_id": pkg.id,
                "delivery_ref": pkg.delivery_ref,
                "package_status": pkg.status,
                "project_id": pkg.project_id,
                "project_name": proj.name if proj is not None else "Project",
                "client_name": pkg.client_name or (proj.client_name if proj is not None else ""),
                "document_id": it.document_id,
                "filename": it.logical_filename,
                "deliverable_filename": it.deliverable_filename,
                "source_locale": it.source_locale,
                "target_locale": it.target_locale,
                "version_number": it.version_number,
                "approved_revision_no": it.approved_revision_no,
                "approved_by_name": it.approved_by_name,
                "approved_at": _iso(it.approved_at),
                "sha256": it.sha256,
                "total_words": it.total_words,
                "delivered_at": _iso(pkg.delivered_at),
                "acknowledged_at": _iso(pkg.acknowledged_at),
                "acknowledged_by_name": pkg.acknowledged_by_name or None,
            }
        )

    avg_turnaround = (
        round(sum(upload_to_delivery_hours) / len(upload_to_delivery_hours), 2)
        if upload_to_delivery_hours
        else None
    )
    avg_ack_turnaround = (
        round(sum(delivery_to_ack_hours) / len(delivery_to_ack_hours), 2)
        if delivery_to_ack_hours
        else None
    )

    project_handover_progress: list[dict[str, Any]] = []
    approved_undelivered_total = 0
    for proj in projects:
        if proj.status == "archived":
            continue
        if project_id and project_id.strip() and proj.id != project_id.strip():
            continue
        if client_query and client_query.strip() and client_query.strip().lower() not in (proj.client_name or "").lower():
            continue
        if source_locale and source_locale.strip() and proj.source_locale != source_locale.strip():
            continue
        if target_locale and target_locale.strip() and proj.target_locale != target_locale.strip():
            continue
        st = doc_stats_by_proj.get(
            proj.id,
            {"ready_docs": 0, "approved_docs": 0, "delivered_docs": 0, "acknowledged_docs": 0},
        )
        ready_cnt = st["ready_docs"]
        deliv_cnt = st["delivered_docs"]
        appr_undeliv = max(0, st["approved_docs"] - deliv_cnt)
        approved_undelivered_total += appr_undeliv
        handover_pct = round((100.0 * deliv_cnt / ready_cnt), 1) if ready_cnt > 0 else 0.0
        project_handover_progress.append(
            {
                "project_id": proj.id,
                "project_name": proj.name,
                "client_name": proj.client_name,
                "source_locale": proj.source_locale,
                "target_locale": proj.target_locale,
                "ready_documents": ready_cnt,
                "approved_documents": st["approved_docs"],
                "delivered_documents": deliv_cnt,
                "acknowledged_documents": st["acknowledged_docs"],
                "approved_undelivered_documents": appr_undeliv,
                "handover_completion_pct": handover_pct,
            }
        )

    return {
        "kpis": {
            "total_packages": len(packages),
            "pending_deliveries": pending_deliveries,
            "completed_deliveries": completed_deliveries,
            "awaiting_acknowledgement": awaiting_acknowledgement,
            "acknowledged_deliveries": acknowledged_deliveries,
            "revised_deliveries": revised_deliveries,
            "approved_undelivered_documents": approved_undelivered_total,
            "avg_upload_to_delivery_hours": avg_turnaround,
            "avg_delivery_to_ack_hours": avg_ack_turnaround,
        },
        "project_handover_progress": project_handover_progress,
        "packages": [
            {
                "id": p.id,
                "delivery_ref": p.delivery_ref,
                "revision_number": p.revision_number,
                "title": p.title,
                "status": p.status,
                "project_id": p.project_id,
                "project_name": projects_by_id[p.project_id].name if p.project_id in projects_by_id else "Project",
                "client_name": p.client_name,
                "source_locale": p.source_locale,
                "target_locale": p.target_locale,
                "recipient_name": p.recipient_name,
                "recipient_email": p.recipient_email,
                "document_count": p.document_count,
                "total_words": p.total_words,
                "created_by_name": users_by_id[p.created_by_id].display_name
                if p.created_by_id and p.created_by_id in users_by_id
                else "System",
                "delivered_by_name": users_by_id[p.delivered_by_id].display_name
                if p.delivered_by_id and p.delivered_by_id in users_by_id
                else None,
                "prepared_at": _iso(p.prepared_at),
                "ready_at": _iso(p.ready_at),
                "delivered_at": _iso(p.delivered_at),
                "acknowledged_at": _iso(p.acknowledged_at),
                "acknowledged_by_name": p.acknowledged_by_name or None,
            }
            for p in packages
        ],
        "document_audit_trail": document_audit_trail[:150],
    }
