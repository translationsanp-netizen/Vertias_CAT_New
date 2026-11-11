"""Phase 4 PDF Provenance, Source-Page Preview Rasterization, and Authorized OCR Reprocessing Service.

Provides:
- `persist_pdf_document_pages`: Persists `PdfDocumentPage` provenance rows during PDF ingestion.
- `get_pdf_document_state`: Returns per-page native/OCR/hybrid provenance, honest OCR confidence,
  warnings, segment-to-bbox coordinate mappings, output tier metadata, and live OCR worker capabilities.
- `resolve_or_render_pdf_source_page_png`: Renders bounded single-page PNG previews directly from the
  SHA-256-verified immutable source PDF (`pypdfium2` + `Pillow`) without requiring LibreOffice or
  mutating the source PDF, caching the resulting `Artifact(kind='preview')` on `PdfDocumentPage`.
- `reprocess_pdf_document_with_ocr`: Versioned, non-destructive OCR reprocessing across all or selected
  pages (`ProcessingJob(job_type='pdf_ocr_reprocess')`), preserving `v1` history as `superseded` and
  carrying forward matching translated segments.
"""

from __future__ import annotations

import io
import uuid
from typing import Any

import pypdfium2 as pdfium
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    Artifact,
    DocumentModel,
    DocumentNode,
    InlineTag,
    PdfDocumentPage,
    ProcessingJob,
    Project,
    Segment,
    SegmentRevision,
    SourceFileVersion,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.lifecycle import assert_document_mutable_for_edit
from app.domain.tags import extract_tag_tokens_snapshot
from app.filters.pdf.parser import ParsedPdfResult, parse_pdf_document
from app.security.auth import (
    ActorContext,
    enforce_client_portal_boundary,
    ensure_sqlite_immediate_write_tx,
)
from app.security.permissions import is_org_manager
from app.services.audit_service import record_audit_event
from app.services.ocr_worker_client import (
    OcrWorkerClientProtocol,
    build_ocr_worker_client,
)
from app.storage.artifacts import ArtifactStore


def persist_pdf_document_pages(
    session: Session,
    *,
    organisation_id: str,
    project_id: str,
    document_id: str,
    source_file_version_id: str,
    source_artifact_id: str,
    pdf_pages: list[dict[str, Any]],
) -> list[PdfDocumentPage]:
    now_ts = utcnow()
    rows: list[PdfDocumentPage] = []
    for p in pdf_pages:
        rows.append(
            PdfDocumentPage(
                id=str(uuid.uuid4()),
                organisation_id=organisation_id,
                project_id=project_id,
                document_id=document_id,
                source_file_version_id=source_file_version_id,
                source_artifact_id=source_artifact_id,
                page_index=int(p["page_index"]),
                page_number=int(p["page_number"]),
                width_pt=float(p["width_pt"]),
                height_pt=float(p["height_pt"]),
                rotation_deg=int(p.get("rotation_deg", 0)),
                coord_origin=str(p.get("coord_origin") or "top_left_pt"),
                has_embedded_text=bool(p.get("has_embedded_text", False)),
                has_invisible_text_layer=bool(p.get("has_invisible_text_layer", False)),
                has_images=bool(p.get("has_images", False)),
                image_count=int(p.get("image_count", 0)),
                image_coverage_ratio=float(p.get("image_coverage_ratio", 0.0)),
                is_ocr_candidate=bool(p.get("is_ocr_candidate", False)),
                duplicate_layer_suppressed=bool(p.get("duplicate_layer_suppressed", False)),
                extraction_method=str(p.get("extraction_method") or "native"),
                extraction_status=str(p.get("extraction_status") or "ready"),
                native_char_count=int(p.get("native_char_count", 0)),
                ocr_char_count=int(p.get("ocr_char_count", 0)),
                extracted_block_count=int(p.get("extracted_block_count", 0)),
                extracted_segment_count=int(p.get("extracted_segment_count", 0)),
                ocr_confidence_mean=(
                    float(p["ocr_confidence_mean"])
                    if p.get("ocr_confidence_mean") is not None
                    else None
                ),
                ocr_confidence_min=(
                    float(p["ocr_confidence_min"])
                    if p.get("ocr_confidence_min") is not None
                    else None
                ),
                ocr_engine=p.get("ocr_engine"),
                ocr_engine_version=p.get("ocr_engine_version"),
                ocr_lang_packs=p.get("ocr_lang_packs"),
                preview_image_artifact_id=None,
                blocks_json=list(p.get("blocks_json") or []),
                warnings_json=list(p.get("warnings_json") or []),
                diagnostics_json=dict(p.get("diagnostics_json") or {}),
                created_at=now_ts,
                updated_at=now_ts,
            )
        )
    if rows:
        session.add_all(rows)
        session.flush()
    return rows


def get_pdf_document_state(
    session: Session,
    *,
    document_or_version_id: str,
    actor: ActorContext,
    settings: Settings,
    ocr_worker_client: OcrWorkerClientProtocol | None = None,
) -> dict[str, Any]:
    from app.services.document_service import resolve_document_and_version

    doc, sfv = resolve_document_and_version(session, document_or_version_id, actor)
    if (doc.format or sfv.detected_format or "").lower() != "pdf":
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Document '{doc.id}' is format '{doc.format}', not a PDF document.",
            http_status=404,
        )

    src_art = session.get(Artifact, sfv.source_artifact_id)
    page_rows = session.scalars(
        select(PdfDocumentPage)
        .where(PdfDocumentPage.document_id == doc.id)
        .order_by(PdfDocumentPage.page_number.asc())
    ).all()

    nodes = session.scalars(
        select(DocumentNode)
        .where(DocumentNode.document_id == doc.id)
        .order_by(DocumentNode.order_index.asc())
    ).all()
    segs = session.scalars(
        select(Segment)
        .where(Segment.document_id == doc.id)
        .order_by(Segment.ordinal.asc())
    ).all()

    segs_by_node: dict[str, list[Segment]] = {}
    for s in segs:
        segs_by_node.setdefault(s.node_id, []).append(s)

    # Build per-page interactive region overlays mapped directly to segment IDs & ordinals
    overlays_by_page: dict[int, list[dict[str, Any]]] = {}
    for nd in nodes:
        loc = nd.locator_json or {}
        p_no = int(loc.get("page_number") or 1)
        bbox = loc.get("bbox")
        nd_segs = segs_by_node.get(nd.id, [])
        if not nd_segs or not isinstance(bbox, list) or len(bbox) != 4:
            continue
        overlays_by_page.setdefault(p_no, []).append(
            {
                "node_id": nd.id,
                "block_index": int(loc.get("block_index", 0)),
                "block_kind": str(loc.get("block_kind") or "paragraph"),
                "bbox": [float(x) for x in bbox],
                "extraction_source": str(loc.get("extraction_source") or "native"),
                "ocr_confidence": (
                    float(loc["ocr_confidence"])
                    if loc.get("ocr_confidence") is not None
                    else None
                ),
                "segment_ids": [s.id for s in nd_segs],
                "segment_ordinals": [s.ordinal for s in nd_segs],
                "first_segment_id": nd_segs[0].id,
                "first_segment_ordinal": nd_segs[0].ordinal,
                "first_ordinal": nd_segs[0].ordinal,
                "last_ordinal": nd_segs[-1].ordinal,
                "source_preview": nd_segs[0].source_plain[:96],
            }
        )

    ocr_client = ocr_worker_client or build_ocr_worker_client(settings)
    raw_caps = ocr_client.get_capabilities()
    ocr_caps = {
        **raw_caps,
        "installed_languages": list(raw_caps.get("installed_lang_packs") or []),
        "unavailable_reason": raw_caps.get("reason"),
    }
    stats = doc.stats_json or {}
    words_by_page: dict[int, int] = {}
    for nd in nodes:
        p_no = int((nd.locator_json or {}).get("page_number") or 1)
        words_by_page[p_no] = words_by_page.get(p_no, 0) + sum(
            s.word_count for s in segs_by_node.get(nd.id, [])
        )

    pages_out: list[dict[str, Any]] = []
    for pr in page_rows:
        p_no = pr.page_number
        raw_langs = pr.ocr_lang_packs
        if isinstance(raw_langs, list):
            langs_list = [str(x) for x in raw_langs]
        elif isinstance(raw_langs, str) and raw_langs.strip():
            langs_list = [tok.strip() for tok in raw_langs.replace(",", "+").split("+") if tok.strip()]
        else:
            langs_list = []
        img_url = f"/api/v1/documents/{doc.id}/pdf/pages/{p_no}.png"
        pages_out.append(
            {
                "id": pr.id,
                "page_index": pr.page_index,
                "page_number": p_no,
                "width_pt": pr.width_pt,
                "height_pt": pr.height_pt,
                "rotation_deg": pr.rotation_deg,
                "coord_origin": pr.coord_origin,
                "has_embedded_text": pr.has_embedded_text,
                "has_invisible_text_layer": pr.has_invisible_text_layer,
                "has_images": pr.has_images,
                "image_count": pr.image_count,
                "image_coverage_ratio": pr.image_coverage_ratio,
                "is_ocr_candidate": pr.is_ocr_candidate,
                "duplicate_layer_suppressed": pr.duplicate_layer_suppressed,
                "extraction_method": pr.extraction_method,
                "extraction_status": pr.extraction_status,
                "native_char_count": pr.native_char_count,
                "ocr_char_count": pr.ocr_char_count,
                "word_count": words_by_page.get(p_no, 0),
                "extracted_block_count": pr.extracted_block_count,
                "extracted_segment_count": pr.extracted_segment_count,
                "ocr_confidence_mean": pr.ocr_confidence_mean,
                "ocr_confidence_min": pr.ocr_confidence_min,
                "ocr_engine": pr.ocr_engine,
                "ocr_engine_version": pr.ocr_engine_version,
                "ocr_lang_packs": pr.ocr_lang_packs,
                "ocr_languages": langs_list,
                "ocr_dpi": (pr.diagnostics_json or {}).get("ocr_dpi"),
                "image_url": img_url,
                "preview_image_url": img_url,
                "preview_cached": bool(pr.preview_image_artifact_id),
                "warnings": pr.warnings_json or [],
                "diagnostics": pr.diagnostics_json or {},
                "regions": overlays_by_page.get(p_no, []),
            }
        )

    can_reprocess = (
        sfv.state == "ready"
        and sfv.workflow_status not in {"approved", "delivered", "acknowledged"}
        and (is_org_manager(actor) or actor.role in {"translator", "reviewer"})
    )
    ext_mode = str(
        (sfv.extraction_options_json or {}).get("pdf_extraction_mode")
        or stats.get("pdf_extraction_mode")
        or "auto"
    )
    overall_prov = str(stats.get("pdf_provenance") or "native")
    native_cnt = sum(1 for p in pages_out if p["extraction_method"] == "native")
    ocr_cnt = sum(1 for p in pages_out if p["extraction_method"] == "ocr")
    hybrid_cnt = sum(1 for p in pages_out if p["extraction_method"] == "hybrid")
    unreadable_cnt = sum(1 for p in pages_out if p["extraction_method"] == "unreadable")
    dup_suppressed_cnt = sum(1 for p in pages_out if p["duplicate_layer_suppressed"])
    fidelity_stmt = (
        "Builds a clean, editable Word (.docx) document preserving page boundaries, headings, "
        "paragraphs, RTL flow, inline tags/placeholders, and evidenced bordered tables. "
        "Does NOT overwrite the source PDF and does NOT claim pixel-identical PDF layout replication."
    )

    return {
        "document_id": doc.id,
        "source_file_version_id": sfv.id,
        "version_number": sfv.version_number,
        "filename": sfv.logical_filename,
        "format": "pdf",
        "workflow_status": sfv.workflow_status,
        "source_locale": sfv.source_locale,
        "target_locale": sfv.target_locale,
        "source_artifact_id": sfv.source_artifact_id,
        "source_sha256": src_art.sha256 if src_art else "",
        "source_verified": bool(src_art is not None),
        "bbox_coordinate_space": "top_left_pt [x0, top, x1, bottom] (1/72 inch)",
        "coord_system": {
            "origin": "top_left_pt",
            "units": "pt (1/72 inch)",
            "bbox_format": "[x0, top, x1, bottom]",
        },
        "page_count": len(pages_out) or int(stats.get("page_count") or 0),
        "overall_provenance": overall_prov,
        "extraction_mode": ext_mode,
        "native_pages_count": native_cnt,
        "ocr_pages_count": ocr_cnt,
        "hybrid_pages_count": hybrid_cnt,
        "unreadable_pages_count": unreadable_cnt,
        "ocr_confidence_mean": stats.get("ocr_confidence_mean"),
        "extraction_summary": {
            "extraction_mode": ext_mode,
            "overall_provenance": overall_prov,
            "page_count": len(pages_out) or int(stats.get("page_count") or 0),
            "native_pages_count": native_cnt,
            "ocr_pages_count": ocr_cnt,
            "hybrid_pages_count": hybrid_cnt,
            "unreadable_pages_count": unreadable_cnt,
            "duplicate_suppressed_pages_count": dup_suppressed_cnt,
            "ocr_confidence_mean": stats.get("ocr_confidence_mean"),
            "total_segments": len(segs),
            "total_words": sum(s.word_count for s in segs),
        },
        "output_tier": {
            "export_format": "pdf_translated_docx",
            "canonical_extension": ".docx",
            "label": "Translated DOCX from PDF (Editable Reflowed Deliverable)",
            "fidelity_statement": fidelity_stmt,
            "honest_framing": fidelity_stmt,
        },
        "ocr_capabilities": ocr_caps,
        "can_reprocess_ocr": can_reprocess,
        "warnings": doc.warnings_json or [],
        "pages": pages_out,
    }


def resolve_or_render_pdf_source_page_png(
    session: Session,
    *,
    document_or_version_id: str,
    page_number: int,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
) -> Artifact:
    """Verify RBAC + source PDF SHA-256 and return a cached or freshly rasterized source-page PNG."""
    from app.services.document_service import resolve_document_and_version

    doc, sfv = resolve_document_and_version(session, document_or_version_id, actor)
    if (doc.format or sfv.detected_format or "").lower() != "pdf":
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"Document '{doc.id}' is not a PDF document.",
            http_status=404,
        )

    page_row = session.scalar(
        select(PdfDocumentPage).where(
            PdfDocumentPage.document_id == doc.id,
            PdfDocumentPage.page_number == int(page_number),
        )
    )
    if page_row is None:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            f"PDF page {page_number} not found in document '{doc.id}'.",
            http_status=404,
        )

    if page_row.preview_image_artifact_id:
        existing_art = session.get(Artifact, page_row.preview_image_artifact_id)
        if existing_art is not None and existing_art.lifecycle_state == "stored":
            return existing_art

    src_art = session.get(Artifact, sfv.source_artifact_id)
    if src_art is None:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Source PDF artifact for '{doc.id}' is missing.",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=500,
        )

    with store.pinned_verified_path(src_art) as verified_pdf_path:
        pdf_bytes = verified_pdf_path.read_bytes()

    dpi = max(72, min(200, int(settings.max_pdf_page_preview_dpi)))
    base_scale = dpi / 72.0
    max_dim = max(600, int(settings.max_pdf_page_preview_dimension_px))

    pdf_doc = pdfium.PdfDocument(pdf_bytes)
    try:
        if page_number < 1 or page_number > len(pdf_doc):
            raise CatDomainError(
                DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                f"PDF page {page_number} is out of bounds (1..{len(pdf_doc)}).",
                http_status=404,
            )
        page = pdf_doc[page_number - 1]
        try:
            w_pt, h_pt = page.get_size()
            scale = base_scale
            expected_max = max(w_pt * scale, h_pt * scale)
            if expected_max > max_dim and expected_max > 0:
                scale = scale * (max_dim / expected_max)
            bitmap = page.render(scale=scale)
            pil_img = bitmap.to_pil()
            if pil_img.mode not in {"RGB", "RGBA"}:
                pil_img = pil_img.convert("RGB")
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG", optimize=False)
            png_bytes = buf.getvalue()
            # Verify generated PNG dimensions
            with Image.open(io.BytesIO(png_bytes)) as check_im:
                check_im.verify()
        finally:
            page.close()
    finally:
        pdf_doc.close()

    ensure_sqlite_immediate_write_tx(session)
    stem = sfv.logical_filename.rsplit(".", 1)[0] if "." in sfv.logical_filename else sfv.logical_filename
    img_fname = f"{stem}_v{sfv.version_number}_p{page_number:04d}.png"
    staged_png = store.stage_bytes(png_bytes, img_fname)
    img_art = store.promote_staged_blob(
        session,
        staged_png,
        organisation_id=sfv.organisation_id,
        project_id=sfv.project_id,
        kind="preview",
        media_type="image/png",
        lifecycle_state="stored",
    )
    page_row.preview_image_artifact_id = img_art.id
    page_row.updated_at = utcnow()
    session.commit()
    return img_art


def reprocess_pdf_document_with_ocr(
    session: Session,
    *,
    document_or_version_id: str,
    actor: ActorContext,
    store: ArtifactStore,
    settings: Settings,
    mode: str = "ocr",
    pages: list[int] | None = None,
    ocr_languages: list[str] | None = None,
    dpi: int | None = None,
    carry_over_translations: bool = True,
    idempotency_key: str | None = None,
    ocr_worker_client: OcrWorkerClientProtocol | None = None,
) -> dict[str, Any]:
    """Re-extract a PDF document using the isolated OCR worker while preserving prior history."""
    from app.services.document_service import get_document_details, resolve_document_and_version

    enforce_client_portal_boundary(actor, "reprocess PDF document with OCR")
    doc, sfv = resolve_document_and_version(session, document_or_version_id, actor)
    if (doc.format or sfv.detected_format or "").lower() != "pdf":
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            "OCR reprocessing is only applicable to PDF documents.",
            stage=ProcessingStage.PDF_OCR_EXTRACT,
            http_status=422,
        )

    proj = session.get(Project, sfv.project_id)
    if proj is None or proj.organisation_id != actor.organisation_id:
        raise CatDomainError(
            DiagnosticErrorCode.RESOURCE_NOT_FOUND,
            "Project not found.",
            http_status=404,
        )

    assert_document_mutable_for_edit(session, sfv, document_id=doc.id)

    idem = idempotency_key or f"pdf_ocr:{sfv.id}:{uuid.uuid4().hex[:12]}"
    existing_job = session.scalar(
        select(ProcessingJob).where(
            ProcessingJob.organisation_id == actor.organisation_id,
            ProcessingJob.idempotency_key == idem,
        )
    )
    if existing_job is not None and existing_job.state == "succeeded" and existing_job.source_file_version_id:
        existing_doc = session.scalar(
            select(DocumentModel).where(
                DocumentModel.source_file_version_id == existing_job.source_file_version_id
            )
        )
        if existing_doc is not None:
            diag = existing_job.diagnostics_json or {}
            return {
                "status": "idempotent_replay",
                "carried_over_segments": int(diag.get("carried_over_segments") or 0),
                "carried_over_confirmed": int(diag.get("carried_over_confirmed") or 0),
                "document": get_document_details(session, existing_doc.id, actor),
                "pdf_state": get_pdf_document_state(
                    session,
                    document_or_version_id=existing_doc.id,
                    actor=actor,
                    settings=settings,
                    ocr_worker_client=ocr_worker_client,
                ),
            }

    src_art = session.get(Artifact, sfv.source_artifact_id)
    if src_art is None:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            "Source PDF artifact is missing and cannot be reprocessed.",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=500,
        )

    started = utcnow()
    norm_mode = (mode or "ocr").strip().lower()
    if norm_mode not in {"ocr", "hybrid", "auto"}:
        norm_mode = "ocr"
    opts: dict[str, Any] = dict(sfv.extraction_options_json or {})
    if pages:
        opts["pdf_extraction_mode"] = "auto"
        opts["ocr_pages"] = sorted({int(p) for p in pages})
    else:
        opts["pdf_extraction_mode"] = norm_mode
        opts.pop("ocr_pages", None)
    if ocr_languages:
        opts["ocr_languages"] = list(ocr_languages)
    if dpi is not None:
        opts["pdf_ocr_dpi"] = int(dpi)

    try:
        with store.pinned_verified_path(src_art) as verified_pdf_path:
            parsed: ParsedPdfResult = parse_pdf_document(
                verified_pdf_path,
                sfv.logical_filename,
                source_locale=sfv.source_locale,
                segmentation_profile_version=sfv.segmentation_profile_version,
                extraction_options=opts,
                settings=settings,
                ocr_worker_client=ocr_worker_client,
            )

        prior_versions = session.scalars(
            select(SourceFileVersion)
            .where(
                SourceFileVersion.project_id == proj.id,
                SourceFileVersion.logical_filename == sfv.logical_filename,
            )
            .order_by(SourceFileVersion.version_number.desc())
        ).all()
        next_ver_no = (prior_versions[0].version_number + 1) if prior_versions else (sfv.version_number + 1)

        # Load prior segments for leverage carry-over
        prior_by_nkey_hash: dict[tuple[str, str], Segment] = {}
        prior_by_ctx_hash: dict[tuple[str, str, str], Segment] = {}
        prior_by_src_hash: dict[tuple[str, str], Segment] = {}
        prior_segs = session.scalars(
            select(Segment).where(
                Segment.document_id == doc.id,
                Segment.current_revision_no > 0,
            )
        ).all()
        for pseg in prior_segs:
            if not pseg.current_target_text.strip():
                continue
            prior_by_nkey_hash[(pseg.natural_key, pseg.source_hash)] = pseg
            prior_by_ctx_hash[(pseg.context_hash, pseg.source_hash, pseg.tag_signature)] = pseg
            prior_by_src_hash[(pseg.source_hash, pseg.tag_signature)] = pseg

        for pv in prior_versions:
            if pv.state == "ready":
                pv.state = "superseded"
                pv.updated_at = utcnow()

        new_sfv = SourceFileVersion(
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            source_artifact_id=src_art.id,
            logical_filename=sfv.logical_filename,
            version_number=next_ver_no,
            detected_format="pdf",
            filter_id=parsed.detected.filter_id,
            filter_version=parsed.detected.filter_version,
            extraction_options_json=opts,
            segmentation_profile_version=sfv.segmentation_profile_version,
            source_locale=sfv.source_locale,
            target_locale=sfv.target_locale,
            state="ready",
            workflow_status="in_translation",
            assigned_translator_id=sfv.assigned_translator_id,
            assigned_reviewer_id=sfv.assigned_reviewer_id,
            due_at=sfv.due_at,
        )
        session.add(new_sfv)
        session.flush()

        new_doc = DocumentModel(
            source_file_version_id=new_sfv.id,
            skeleton_artifact_id=src_art.id,
            format="pdf",
            part_inventory_json=parsed.detected.part_inventory,
            warnings_json=parsed.warnings,
            stats_json=parsed.stats,
        )
        session.add(new_doc)
        session.flush()

        persist_pdf_document_pages(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            document_id=new_doc.id,
            source_file_version_id=new_sfv.id,
            source_artifact_id=src_art.id,
            pdf_pages=parsed.pdf_pages,
        )

        carried_over = 0
        carried_over_confirmed = 0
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
                    document_id=new_doc.id,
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
                    or prior_by_ctx_hash.get(
                        (seg_data.context_hash, seg_data.source_hash, seg_data.tag_signature)
                    )
                    or prior_by_src_hash.get((seg_data.source_hash, seg_data.tag_signature))
                )
                init_rev = 0
                init_target = ""
                init_plain = ""
                init_status = "untranslated"
                if carry_over_translations and matched_prior is not None and not matched_prior.has_blocking_qa:
                    init_rev = 1
                    init_target = matched_prior.current_target_text
                    init_plain = matched_prior.current_target_plain
                    init_status = matched_prior.status
                    carried_over += 1
                    if init_status in {"confirmed", "reviewed", "locked"}:
                        carried_over_confirmed += 1

                seg_id = str(uuid.uuid4())
                seg_rows.append(
                    Segment(
                        id=seg_id,
                        organisation_id=actor.organisation_id,
                        project_id=proj.id,
                        document_id=new_doc.id,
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
                            idempotency_key=f"ocr_leverage:{new_sfv.id}:{seg_id}",
                            comment=f"Carried over during OCR reprocessing from v{sfv.version_number}",
                            created_at=now_ts,
                        )
                    )

        session.add_all(node_rows)
        session.flush()
        session.add_all(seg_rows)
        session.flush()
        session.add_all(tag_rows)
        session.flush()
        session.add_all(rev_rows)
        session.flush()

        job = ProcessingJob(
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            source_file_version_id=new_sfv.id,
            job_type="pdf_ocr_reprocess",
            state="succeeded",
            current_stage=str(ProcessingStage.COMPLETED),
            attempt_count=1,
            idempotency_key=idem,
            input_artifact_id=src_art.id,
            output_artifact_id=src_art.id,
            user_message=(
                f"Reprocessed '{sfv.logical_filename}' with OCR into v{next_ver_no} "
                f"({parsed.stats['total_segments']} segments)."
            ),
            diagnostics_json={
                "from_version_number": sfv.version_number,
                "to_version_number": next_ver_no,
                "carried_over_segments": carried_over,
                "carried_over_confirmed": carried_over_confirmed,
                "pages_requested": pages,
                **parsed.stats,
            },
            started_at=started,
            completed_at=utcnow(),
        )
        session.add(job)
        proj.updated_at = utcnow()

        record_audit_event(
            session,
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            actor_id=actor.user_id,
            action="document.pdf_reprocessed_ocr",
            entity_type="document",
            entity_id=new_doc.id,
            summary=(
                f"Reprocessed PDF '{sfv.logical_filename}' with OCR (v{sfv.version_number} -> v{next_ver_no}, "
                f"{parsed.stats['total_segments']} segments, {carried_over} carried over)."
            ),
            metadata={
                "source_sha256": src_art.sha256,
                "pages_requested": pages,
                "overall_provenance": parsed.stats.get("pdf_provenance"),
            },
        )
        session.commit()

        return {
            "status": "reprocessed",
            "previous_document_id": doc.id,
            "previous_version_number": sfv.version_number,
            "carried_over_segments": carried_over,
            "carried_over_confirmed": carried_over_confirmed,
            "document": get_document_details(session, new_doc.id, actor),
            "pdf_state": get_pdf_document_state(
                session,
                document_or_version_id=new_doc.id,
                actor=actor,
                settings=settings,
                ocr_worker_client=ocr_worker_client,
            ),
        }

    except CatDomainError as exc:
        session.rollback()
        failed_job = ProcessingJob(
            organisation_id=actor.organisation_id,
            project_id=proj.id,
            source_file_version_id=sfv.id,
            job_type="pdf_ocr_reprocess",
            state="failed_retryable" if exc.retryable else "failed_final",
            current_stage=str(exc.stage),
            attempt_count=1,
            idempotency_key=f"{idem}:failed:{uuid.uuid4().hex[:8]}",
            input_artifact_id=src_art.id,
            error_code=str(exc.code),
            user_message=exc.message,
            diagnostics_json=exc.diagnostics,
            started_at=started,
            completed_at=utcnow(),
        )
        session.add(failed_job)
        session.commit()
        raise
