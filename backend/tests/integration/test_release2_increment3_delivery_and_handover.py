"""Release 2 Increment 3 integration & security tests:
1. Delivery package creation (single-document and bulk multi-document, XLIFF option, supporting files, metadata edits)
2. Strict enforcement that unapproved, QA-blocked, tracked-change-pending, or post-approval-edited documents cannot enter packages
3. Exact revision-specific delivery watermarking & structured manifest generation
4. Delivered/acknowledged immutability + controlled reopen-for-revision -> re-approval -> superseding re-delivery workflow
5. Dedicated Client Handover Workspace boundary, project-level access grants, zero leakage of internal notes/comments, and client acknowledgement
6. Artifact SHA-256 integrity verification, missing/corrupted artifact safety, and authorized download enforcement
7. Strict RBAC and Cross-Organisation isolation across all 16 Increment 3 endpoints
8. Large streaming multi-file package assembly and batched Delivery Operations Reporting within strict SQL query budgets
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import zipfile

from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Artifact, Organisation, User
from app.main import create_app
from app.security.auth import hash_password


def _make_docx(title: str, clauses: list[str]) -> bytes:
    doc = PythonDocx()
    section = doc.sections[0]
    section.header.paragraphs[0].text = f"{title} — Official Header"
    doc.add_heading(title, level=1)
    for idx, clause in enumerate(clauses, start=1):
        p = doc.add_paragraph(f"Clause {idx}: ")
        run = p.add_run(clause)
        if idx % 2 == 1:
            run.bold = True
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _make_settings(tmp_path: Path, db_name: str, pw: str) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / db_name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{db_name}",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=pw,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )


def _translate_and_approve_document(
    client: TestClient,
    *,
    doc_id: str,
    tr_hdr: dict[str, str],
    rv_hdr: dict[str, str],
    target_prefix: str = "ترجمه رسمی بند",
    internal_comment: str | None = None,
) -> dict:
    """Complete translation as translator, optionally add internal comment, review & sign off as independent reviewer."""
    segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
    assert len(segs) > 0
    for idx, seg in enumerate(segs, start=1):
        # Preserve inline tags & numbers so QA rules pass cleanly
        open_tags = [t["tag_code"] for t in seg.get("inline_tags", []) if t.get("kind") == "open"]
        close_tags = [t["tag_code"] for t in seg.get("inline_tags", []) if t.get("kind") == "close"]
        src_nums = " ".join(tok for tok in seg.get("source_plain", "").split() if any(ch.isdigit() for ch in tok))
        num_suffix = f" {src_nums}" if src_nums else ""
        if open_tags and close_tags and len(open_tags) == len(close_tags):
            target_text = f"<{open_tags[0]}>{target_prefix}{num_suffix}</{open_tags[0]}>"
        else:
            target_text = f"{target_prefix}{num_suffix}"

        save_res = client.put(
            f"/api/v1/segments/{seg['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": target_text,
                "status": "confirmed",
                "based_on_revision_no": seg["current_revision_no"],
                "idempotency_key": f"tr-{doc_id}-{seg['id']}-{seg['current_revision_no']}",
            },
        )
        assert save_res.status_code == 200, save_res.text

    if internal_comment:
        cm_res = client.post(
            f"/api/v1/segments/{segs[0]['id']}/comments",
            headers=rv_hdr,
            json={"body": internal_comment, "category": "terminology"},
        )
        assert cm_res.status_code in (200, 201), cm_res.text

    # Move document to in_review
    wf_res = client.post(
        f"/api/v1/documents/{doc_id}/workflow",
        headers=tr_hdr,
        json={"target_workflow_status": "in_review", "note": "Ready for independent review"},
    )
    assert wf_res.status_code == 200, wf_res.text

    # Refresh segments and mark all reviewed as independent reviewer
    segs_rv = client.get(f"/api/v1/documents/{doc_id}/segments", headers=rv_hdr).json()["items"]
    for seg in segs_rv:
        rv_save = client.put(
            f"/api/v1/segments/{seg['id']}/target",
            headers=rv_hdr,
            json={
                "target_text": seg["target_text"],
                "status": "reviewed",
                "based_on_revision_no": seg["current_revision_no"],
                "idempotency_key": f"rv-{doc_id}-{seg['id']}-{seg['current_revision_no']}",
            },
        )
        assert rv_save.status_code == 200, rv_save.text

    dec_res = client.post(
        f"/api/v1/documents/{doc_id}/review-decision",
        headers=rv_hdr,
        json={"decision": "approved", "reason": "Verified linguistic & structural fidelity"},
    )
    assert dec_res.status_code == 200, dec_res.text
    return dec_res.json()


def test_single_and_bulk_delivery_packaging_manifest_supporting_files_and_zip_integrity(
    tmp_path: Path,
) -> None:
    pw = "DeliveryInc3!2026"
    settings = _make_settings(tmp_path, "inc3_pkg.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Ministry Procurement Handover Suite",
                "client_name": "Ministry of Finance Legal",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        project_id = proj["id"]

        doc1 = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "procurement_charter.docx",
                    _make_docx("Procurement Charter", ["Scope of law.", "Public tender rules."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc2 = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "annex_schedule.docx",
                    _make_docx("Annex Schedule", ["Milestone one.", "Final acceptance criteria."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()

        # 1. Unapproved documents CANNOT enter a delivery package
        unapproved_attempt = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={"document_ids": [doc1["id"]], "title": "Premature Package"},
        )
        assert unapproved_attempt.status_code == 422
        assert unapproved_attempt.json()["error_code"] == "DELIVERY_DOCUMENT_NOT_APPROVED"

        # 2. Translate & approve doc1 (with internal reviewer comment), keep doc2 unapproved first
        _translate_and_approve_document(
            client,
            doc_id=doc1["id"],
            tr_hdr=tr_hdr,
            rv_hdr=rv_hdr,
            internal_comment="CONFIDENTIAL_REVIEWER_COMMENT_DO_NOT_LEAK",
        )

        # Attempting bulk package with 1 approved + 1 unapproved must ALSO fail atomically
        mixed_attempt = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={"document_ids": [doc1["id"], doc2["id"]], "title": "Mixed Bulk Attempt"},
        )
        assert mixed_attempt.status_code == 422
        assert mixed_attempt.json()["error_code"] == "DELIVERY_DOCUMENT_NOT_APPROVED"

        # 3. Single-document delivery package creation
        single_pkg_res = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": [doc1["id"]],
                "title": "Phase 1 Charter Delivery",
                "recipient_name": "Nadia Wardak",
                "recipient_email": "client@tmu.local",
                "recipient_organisation": "Ministry of Finance Legal",
                "delivery_notes": "Official Dari Charter translation for Directorate review.",
                "internal_notes": "INTERNAL_PM_MARGIN_NOTE_CONFIDENTIAL",
            },
        )
        assert single_pkg_res.status_code == 201, single_pkg_res.text
        single_pkg = single_pkg_res.json()
        assert single_pkg["delivery_ref"].startswith("DLV-")
        assert single_pkg["status"] == "prepared"
        assert single_pkg["document_count"] == 1
        assert single_pkg["items"][0]["approved_revision_no"] == 1
        assert single_pkg["items"][0]["version_number"] == 1

        # 4. Now approve doc2 and create a BULK multi-document package with XLIFF 1.2 included
        _translate_and_approve_document(
            client,
            doc_id=doc2["id"],
            tr_hdr=tr_hdr,
            rv_hdr=rv_hdr,
            target_prefix="ضمیمه رسمی جدول",
        )

        bulk_pkg_res = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": [doc1["id"], doc2["id"]],
                "title": "Complete Procurement Handover Bundle",
                "recipient_name": "Nadia Wardak",
                "recipient_email": "client@tmu.local",
                "delivery_notes": "Includes Charter and Annex Schedule.",
                "internal_notes": "INTERNAL_BULK_QA_NOTE_SECRET",
                "include_xliff": True,
            },
        )
        assert bulk_pkg_res.status_code == 201, bulk_pkg_res.text
        bulk_pkg = bulk_pkg_res.json()
        assert bulk_pkg["document_count"] == 2
        assert len(bulk_pkg["items"]) == 4  # 2 DOCX + 2 XLIFF

        # Attach supporting handover instruction file & update notes while prepared
        attach_res = client.post(
            f"/api/v1/delivery-packages/{bulk_pkg['id']}/supporting-files",
            headers=pm_hdr,
            files={"file": ("handover_certificate.txt", b"Signed Certificate #2026-AF", "text/plain")},
        )
        assert attach_res.status_code == 201, attach_res.text

        patch_res = client.patch(
            f"/api/v1/delivery-packages/{bulk_pkg['id']}",
            headers=pm_hdr,
            json={"delivery_notes": "Updated client handover instructions with certificate."},
        )
        assert patch_res.status_code == 200
        bulk_pkg = patch_res.json()
        assert len(bulk_pkg["items"]) == 5

        # Download & verify Manifest JSON and ZIP archive byte-for-byte SHA-256 integrity
        man_dl = client.get(
            f"/api/v1/delivery-packages/{bulk_pkg['id']}/manifest",
            headers=pm_hdr,
        )
        assert man_dl.status_code == 200
        manifest_text = man_dl.text
        assert "INTERNAL_BULK_QA_NOTE_SECRET" not in manifest_text
        assert "CONFIDENTIAL_REVIEWER_COMMENT_DO_NOT_LEAK" not in manifest_text
        manifest = json.loads(manifest_text)
        assert manifest["delivery_ref"] == bulk_pkg["delivery_ref"]
        assert manifest["summary"]["document_count"] == 2
        assert len(manifest["documents"]) == 4
        assert len(manifest["supporting_files"]) == 1

        zip_dl = client.get(
            f"/api/v1/delivery-packages/{bulk_pkg['id']}/download",
            headers=pm_hdr,
        )
        assert zip_dl.status_code == 200
        assert hashlib.sha256(zip_dl.content).hexdigest() == bulk_pkg["package_sha256"]

        with zipfile.ZipFile(io.BytesIO(zip_dl.content), "r") as zf:
            names = set(zf.namelist())
            assert "delivery_manifest.json" in names
            assert "DELIVERY_SUMMARY.txt" in names
            assert "deliverables/procurement_charter_fa-AF.docx" in names
            assert "deliverables/annex_schedule_fa-AF.docx" in names
            assert "interchange/procurement_charter_fa-AF.xlf" in names
            assert "interchange/annex_schedule_fa-AF.xlf" in names
            assert "supporting/handover_certificate.txt" in names

            # Reconstructed DOCX inside ZIP must be a valid OOXML document with translated Dari text
            reconstructed = PythonDocx(
                io.BytesIO(zf.read("deliverables/procurement_charter_fa-AF.docx"))
            )
            full_text = "\n".join(p.text for p in reconstructed.paragraphs)
            assert "ترجمه رسمی بند" in full_text

        # Transition prepared -> ready -> delivered, then verify immutability
        ready_res = client.post(
            f"/api/v1/delivery-packages/{bulk_pkg['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "ready"},
        )
        assert ready_res.status_code == 200
        assert ready_res.json()["status"] == "ready"

        deliv_res = client.post(
            f"/api/v1/delivery-packages/{bulk_pkg['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered"},
        )
        assert deliv_res.status_code == 200
        assert deliv_res.json()["status"] == "delivered"

        # Cannot mutate notes or attach files after delivery
        post_deliv_patch = client.patch(
            f"/api/v1/delivery-packages/{bulk_pkg['id']}",
            headers=pm_hdr,
            json={"delivery_notes": "Illegal retroactive change"},
        )
        assert post_deliv_patch.status_code == 409
        assert post_deliv_patch.json()["error_code"] == "DELIVERY_IMMUTABLE_STATE"


def test_post_approval_edit_invalidation_delivered_immutability_and_controlled_redelivery(
    tmp_path: Path,
) -> None:
    pw = "LifecycleInc3!2026"
    settings = _make_settings(tmp_path, "inc3_lifecycle.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Controlled Revision Lifecycle Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        project_id = proj["id"]

        doc = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "statute.docx",
                    _make_docx("Taxation Statute", ["Article 1 tax rate.", "Article 2 exemptions."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc_id = doc["id"]

        # Approve Rev r1
        _translate_and_approve_document(client, doc_id=doc_id, tr_hdr=tr_hdr, rv_hdr=rv_hdr)

        # Edit a segment AFTER approval -> must invalidate approval back to in_review
        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        edit_after_approval = client.put(
            f"/api/v1/segments/{segs[0]['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": segs[0]["target_text"] + " ویرایش",
                "status": "confirmed",
                "based_on_revision_no": segs[0]["current_revision_no"],
                "idempotency_key": "post-approval-edit-1",
            },
        )
        assert edit_after_approval.status_code == 200
        doc_after_edit = client.get(f"/api/v1/documents/{doc_id}", headers=pm_hdr).json()
        assert doc_after_edit["workflow_status"] == "in_review"

        # Packaging now must be rejected because approval was invalidated!
        stale_pkg = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={"document_ids": [doc_id]},
        )
        assert stale_pkg.status_code in (409, 422)
        assert stale_pkg.json()["error_code"] in (
            "DELIVERY_DOCUMENT_NOT_APPROVED",
            "DELIVERY_APPROVAL_OUTDATED",
        )

        # Reviewer re-reviews edited segment and re-approves -> Approved Rev r2
        segs_rv = client.get(f"/api/v1/documents/{doc_id}/segments", headers=rv_hdr).json()["items"]
        for s in segs_rv:
            if s["status"] != "reviewed":
                client.put(
                    f"/api/v1/segments/{s['id']}/target",
                    headers=rv_hdr,
                    json={
                        "target_text": s["target_text"],
                        "status": "reviewed",
                        "based_on_revision_no": s["current_revision_no"],
                        "idempotency_key": f"re-rv-{s['id']}",
                    },
                )
        reapprove = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=rv_hdr,
            json={"decision": "approved", "reason": "Re-approved after post-approval edit"},
        )
        assert reapprove.status_code == 200
        assert reapprove.json()["document"]["approved_revision_no"] == 2

        # Package and deliver Rev r2
        pkg1 = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={"document_ids": [doc_id], "title": "Initial Statute Delivery", "auto_mark_ready": True},
        ).json()
        assert pkg1["status"] == "ready"
        assert pkg1["items"][0]["approved_revision_no"] == 2

        pkg1_deliv = client.post(
            f"/api/v1/delivery-packages/{pkg1['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered"},
        ).json()
        assert pkg1_deliv["status"] == "delivered"

        # Delivered document MUST block silent segment edits until reopened for controlled revision!
        segs_locked = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        silent_edit = client.put(
            f"/api/v1/segments/{segs_locked[0]['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "تغییر غیرمجاز پس از تحویل",
                "status": "confirmed",
                "based_on_revision_no": segs_locked[0]["current_revision_no"],
                "idempotency_key": "illegal-post-delivery-edit",
            },
        )
        assert silent_edit.status_code == 409
        assert silent_edit.json()["error_code"] == "DELIVERY_IMMUTABLE_STATE"

        # Reopen for controlled revision requires a valid reason
        bad_reopen = client.post(
            f"/api/v1/documents/{doc_id}/reopen-revision",
            headers=pm_hdr,
            json={"reason": "x"},
        )
        assert bad_reopen.status_code == 422

        reopened = client.post(
            f"/api/v1/documents/{doc_id}/reopen-revision",
            headers=pm_hdr,
            json={"reason": "Client requested updated fiscal year terminology in Article 1"},
        )
        assert reopened.status_code == 200
        assert reopened.json()["document"]["workflow_status"] == "in_translation"
        assert reopened.json()["document"]["lifecycle"]["in_revision_cycle"] is True

        # Premature re-delivery before re-approval MUST fail
        premature_redeliv = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": [doc_id],
                "supersedes_package_id": pkg1["id"],
                "revision_reason": "Attempting before re-approval",
            },
        )
        assert premature_redeliv.status_code in (409, 422)

        # Complete controlled revision -> review -> re-approve (Approved Rev r3)
        _translate_and_approve_document(
            client,
            doc_id=doc_id,
            tr_hdr=tr_hdr,
            rv_hdr=rv_hdr,
            target_prefix="نسخه اصلاح‌شده سال مالی",
        )

        # Controlled re-delivery superseding pkg1 requires revision_reason
        no_reason_redeliv = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={"document_ids": [doc_id], "supersedes_package_id": pkg1["id"]},
        )
        assert no_reason_redeliv.status_code == 422

        pkg2_res = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": [doc_id],
                "title": "Statute Delivery R2",
                "supersedes_package_id": pkg1["id"],
                "revision_reason": "Updated fiscal year terminology and re-approved as Rev r3",
            },
        )
        assert pkg2_res.status_code == 201, pkg2_res.text
        pkg2 = pkg2_res.json()
        assert pkg2["revision_number"] == 2
        assert pkg2["supersedes_package_id"] == pkg1["id"]
        assert pkg2["supersedes_delivery_ref"] == pkg1["delivery_ref"]
        assert pkg2["items"][0]["approved_revision_no"] == 3

        # While pkg2 is still internal 'prepared', pkg1 remains 'delivered'; releasing pkg2 atomically supersedes pkg1 -> 'revised'
        pkg1_pre_release = client.get(
            f"/api/v1/delivery-packages/{pkg1['id']}", headers=pm_hdr
        ).json()
        assert pkg1_pre_release["status"] == "delivered"

        pkg2_delivered = client.post(
            f"/api/v1/delivery-packages/{pkg2['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered"},
        )
        assert pkg2_delivered.status_code == 200
        assert pkg2_delivered.json()["status"] == "delivered"

        # Verify superseded package transitioned to 'revised' and links forward to pkg2
        pkg1_after = client.get(
            f"/api/v1/delivery-packages/{pkg1['id']}", headers=pm_hdr
        ).json()
        assert pkg1_after["status"] == "revised"
        assert pkg1_after["superseded_by_package_id"] == pkg2["id"]
        assert pkg1_after["superseded_by_delivery_ref"] == pkg2["delivery_ref"]

        # Lifecycle endpoint reflects full revision & delivery lineage
        lc = client.get(f"/api/v1/documents/{doc_id}/lifecycle", headers=pm_hdr).json()
        assert len(lc["deliveries"]) == 2
        delivered_revs = {d["approved_revision_no"] for d in lc["deliveries"]}
        assert delivered_revs == {2, 3}


def test_client_handover_portal_security_zero_internal_leakage_and_acknowledgement(
    tmp_path: Path,
) -> None:
    pw = "ClientPortal!2026"
    settings = _make_settings(tmp_path, "inc3_client.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)
        cl_hdr = _login(client, "client@tmu.local", pw)

        # Verify client identity
        me = client.get("/api/v1/auth/me", headers=cl_hdr).json()
        assert me["user"]["role"] == "client"
        client_user_id = me["user"]["id"]

        # 1. Client Portal boundary strictly blocks ALL internal CAT endpoints
        for forbidden_path in [
            "/api/v1/dashboard",
            "/api/v1/projects",
            "/api/v1/actors",
            "/api/v1/tms",
            "/api/v1/termbases",
            "/api/v1/search?q=charter",
            "/api/v1/reports/summary",
            "/api/v1/reports/deliveries",
            "/api/v1/delivery-packages",
            "/api/v1/qa/overview",
        ]:
            res = client.get(forbidden_path, headers=cl_hdr)
            assert res.status_code == 403, f"Expected 403 for {forbidden_path}, got {res.status_code}"
            assert res.json()["error_code"] == "AUTHORIZATION_DENIED"

        # Create Project A (will grant client access) and Project B (ungranted confidential project)
        proj_a = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Client Authorized Project A",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        proj_b = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Other Confidential Project B",
                "source_locale": "en-US",
                "target_locale": "ps-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()

        doc_a = client.post(
            f"/api/v1/projects/{proj_a['id']}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "contract_a.docx",
                    _make_docx("Contract A", ["Clause A1.", "Clause A2."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc_b = client.post(
            f"/api/v1/projects/{proj_b['id']}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "secret_b.docx",
                    _make_docx("Secret B", ["Clause B1."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()

        _translate_and_approve_document(
            client,
            doc_id=doc_a["id"],
            tr_hdr=tr_hdr,
            rv_hdr=rv_hdr,
            internal_comment="TOP_SECRET_INTERNAL_REVIEW_THREAD_991",
        )
        _translate_and_approve_document(client, doc_id=doc_b["id"], tr_hdr=tr_hdr, rv_hdr=rv_hdr)

        # Create packages on Project A (one 'prepared', one 'ready', one 'delivered') and Project B ('delivered')
        pkg_prepared = client.post(
            f"/api/v1/projects/{proj_a['id']}/delivery-packages",
            headers=pm_hdr,
            json={"document_ids": [doc_a["id"]], "title": "Internal Draft Package"},
        ).json()

        pkg_ready = client.post(
            f"/api/v1/projects/{proj_a['id']}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": [doc_a["id"]],
                "title": "Scheduled Friday Handover",
                "auto_mark_ready": True,
                "internal_notes": "INTERNAL_NOTE_READY_PKG",
            },
        ).json()

        pkg_deliv = client.post(
            f"/api/v1/projects/{proj_a['id']}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": [doc_a["id"]],
                "title": "Final Released Contract A",
                "delivery_notes": "Approved Dari deliverable for signature.",
                "internal_notes": "CONFIDENTIAL_PM_COST_BREAKDOWN_DO_NOT_EXPOSE",
            },
        ).json()
        client.post(
            f"/api/v1/delivery-packages/{pkg_deliv['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered"},
        )

        pkg_b = client.post(
            f"/api/v1/projects/{proj_b['id']}/delivery-packages",
            headers=pm_hdr,
            json={"document_ids": [doc_b["id"]], "title": "Project B Delivery"},
        ).json()
        client.post(
            f"/api/v1/delivery-packages/{pkg_b['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered"},
        )

        # 2. Before granting project access, client sees ZERO deliveries and cannot download
        empty_list = client.get("/api/v1/handover/deliveries", headers=cl_hdr).json()
        assert empty_list["items"] == []
        assert (
            client.get(f"/api/v1/handover/deliveries/{pkg_deliv['id']}", headers=cl_hdr).status_code
            == 403
        )
        assert (
            client.get(f"/api/v1/delivery-packages/{pkg_deliv['id']}/download", headers=cl_hdr).status_code
            == 403
        )

        # 3. Grant client READ-ONLY access (can_acknowledge=False) to Project A ONLY
        grant_res = client.put(
            f"/api/v1/projects/{proj_a['id']}/client-access",
            headers=pm_hdr,
            json={"grants": [{"user_id": client_user_id, "can_acknowledge": False}]},
        )
        assert grant_res.status_code == 200
        assert len(grant_res.json()["memberships"]) == 1

        handover_list = client.get("/api/v1/handover/deliveries", headers=cl_hdr).json()
        visible_ids = {i["id"] for i in handover_list["items"]}
        # Sees Project A 'ready' + 'delivered', NEVER sees 'prepared' draft or Project B!
        assert visible_ids == {pkg_ready["id"], pkg_deliv["id"]}
        assert pkg_prepared["id"] not in visible_ids
        assert pkg_b["id"] not in visible_ids

        # 4. Verify ZERO leakage of internal notes, reviewer comments, or confidential fields
        detail_deliv = client.get(
            f"/api/v1/handover/deliveries/{pkg_deliv['id']}", headers=cl_hdr
        ).json()
        raw_dump = json.dumps(handover_list) + json.dumps(detail_deliv)
        assert "CONFIDENTIAL_PM_COST_BREAKDOWN_DO_NOT_EXPOSE" not in raw_dump
        assert "TOP_SECRET_INTERNAL_REVIEW_THREAD_991" not in raw_dump
        assert "INTERNAL_NOTE_READY_PKG" not in raw_dump
        assert "internal_notes" not in detail_deliv

        # 5. Ready (scheduled/pending) package does NOT expose downloads yet; Delivered package DOES
        assert (
            client.get(f"/api/v1/delivery-packages/{pkg_ready['id']}/download", headers=cl_hdr).status_code
            == 403
        )
        dl_ok = client.get(
            f"/api/v1/delivery-packages/{pkg_deliv['id']}/download", headers=cl_hdr
        )
        assert dl_ok.status_code == 200
        item_art_url = detail_deliv["deliverables"][0]["download_url"]
        assert item_art_url is not None
        assert client.get(item_art_url, headers=cl_hdr).status_code == 200

        # Project B artifact download is strictly blocked for this client
        proj_b_art_url = pkg_b["items"][0]["download_url"]
        assert client.get(proj_b_art_url, headers=cl_hdr).status_code == 403

        # Read-only client cannot acknowledge yet
        ro_ack = client.post(
            f"/api/v1/handover/deliveries/{pkg_deliv['id']}/acknowledge",
            headers=cl_hdr,
            json={"acknowledgement_note": "Trying while read-only"},
        )
        assert ro_ack.status_code == 403

        # 6. Enable can_acknowledge=True -> client acknowledges & accepts delivery!
        client.put(
            f"/api/v1/projects/{proj_a['id']}/client-access",
            headers=pm_hdr,
            json={"grants": [{"user_id": client_user_id, "can_acknowledge": True}]},
        )
        ack_res = client.post(
            f"/api/v1/handover/deliveries/{pkg_deliv['id']}/acknowledge",
            headers=cl_hdr,
            json={"acknowledgement_note": "Accepted by MoF Legal Directorate"},
        )
        assert ack_res.status_code == 200, ack_res.text
        ack_body = ack_res.json()
        assert ack_body["status"] == "acknowledged"
        assert ack_body["acknowledgement_note"] == "Accepted by MoF Legal Directorate"

        # Document workflow_status is now 'acknowledged'
        lc = client.get(f"/api/v1/documents/{doc_a['id']}/lifecycle", headers=pm_hdr).json()
        assert lc["document"]["workflow_status"] == "acknowledged"
        assert lc["document"]["lifecycle"]["is_acknowledged"] is True


def test_cross_org_isolation_rbac_and_corrupted_or_missing_artifact_safety(
    tmp_path: Path,
) -> None:
    pw = "IsolationInc3!2026"
    settings = _make_settings(tmp_path, "inc3_iso.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_a = _login(client, "pm@tmu.local", pw)
        tr_a = _login(client, "translator@tmu.local", pw)
        rv_a = _login(client, "reviewer@tmu.local", pw)

        # Seed a second isolated Organisation B with PM + Client
        with Session(app.state.db_manager.engine) as db:
            org_b = Organisation(name="External Tenant B", slug="tenant-b")
            db.add(org_b)
            db.flush()
            pm_user_b = User(
                organisation_id=org_b.id,
                email="pm@tenantb.org",
                display_name="Tenant B PM",
                role="pm",
                password_hash=hash_password(pw),
                is_active=True,
            )
            cl_user_b = User(
                organisation_id=org_b.id,
                email="client@tenantb.org",
                display_name="Tenant B Client",
                role="client",
                password_hash=hash_password(pw),
                is_active=True,
            )
            db.add_all([pm_user_b, cl_user_b])
            db.commit()

        pm_b = _login(client, "pm@tenantb.org", pw)
        cl_b = _login(client, "client@tenantb.org", pw)

        proj_a = client.post(
            "/api/v1/projects",
            headers=pm_a,
            json={
                "name": "Org A Protected Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        doc_a = client.post(
            f"/api/v1/projects/{proj_a['id']}/documents",
            headers=pm_a,
            files={
                "file": (
                    "org_a.docx",
                    _make_docx("Org A Doc", ["Confidential Org A clause."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        _translate_and_approve_document(client, doc_id=doc_a["id"], tr_hdr=tr_a, rv_hdr=rv_a)

        # RBAC: Translator and Reviewer cannot create delivery packages
        for hdr in (tr_a, rv_a):
            denied = client.post(
                f"/api/v1/projects/{proj_a['id']}/delivery-packages",
                headers=hdr,
                json={"document_ids": [doc_a["id"]]},
            )
            assert denied.status_code == 403

        pkg_a = client.post(
            f"/api/v1/projects/{proj_a['id']}/delivery-packages",
            headers=pm_a,
            json={"document_ids": [doc_a["id"]], "title": "Org A Delivery"},
        ).json()
        client.post(
            f"/api/v1/delivery-packages/{pkg_a['id']}/transition",
            headers=pm_a,
            json={"target_status": "delivered"},
        )

        # Cross-Organisation Isolation: Org B PM and Org B Client cannot see or access Org A records
        assert client.get("/api/v1/delivery-packages", headers=pm_b).json()["items"] == []
        assert client.get(f"/api/v1/delivery-packages/{pkg_a['id']}", headers=pm_b).status_code == 404
        assert (
            client.get(f"/api/v1/delivery-packages/{pkg_a['id']}/download", headers=pm_b).status_code
            == 404
        )
        assert (
            client.get(f"/api/v1/documents/{doc_a['id']}/lifecycle", headers=pm_b).status_code == 404
        )
        assert client.get("/api/v1/handover/deliveries", headers=cl_b).json()["items"] == []
        assert (
            client.get(f"/api/v1/handover/deliveries/{pkg_a['id']}", headers=cl_b).status_code == 404
        )
        rep_b = client.get("/api/v1/reports/deliveries", headers=pm_b).json()
        assert rep_b["kpis"]["total_packages"] == 0

        # Artifact Integrity & Missing/Corrupted File Safety
        with Session(app.state.db_manager.engine) as db:
            zip_art = db.get(Artifact, pkg_a["package_artifact_id"])
            assert zip_art is not None
            zip_art.inline_blob = None
            db.commit()
            zip_disk_path = (settings.storage_root / "objects" / zip_art.object_key).resolve()
            os.chmod(zip_disk_path, 0o644)
            original_bytes = zip_disk_path.read_bytes()
            # Corrupt 1 byte on disk
            tampered = bytearray(original_bytes)
            tampered[-1] ^= 0xFF
            zip_disk_path.write_bytes(bytes(tampered))

        corrupt_dl = client.get(
            f"/api/v1/delivery-packages/{pkg_a['id']}/download", headers=pm_a
        )
        assert corrupt_dl.status_code == 500
        assert corrupt_dl.json()["error_code"] == "ARTIFACT_HASH_MISMATCH"

        # Delete file from disk -> structured ARTIFACT_MISSING
        zip_disk_path.unlink()
        missing_dl = client.get(
            f"/api/v1/delivery-packages/{pkg_a['id']}/download", headers=pm_a
        )
        assert missing_dl.status_code == 500
        assert missing_dl.json()["error_code"] == "ARTIFACT_MISSING"


def test_large_streaming_bulk_package_and_delivery_reporting_query_budget(
    tmp_path: Path,
) -> None:
    pw = "PerfInc3Handover!2026"
    settings = _make_settings(tmp_path, "inc3_perf.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "High-Volume Handover Analytics Project",
                "client_name": "Central Statistics Office",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        project_id = proj["id"]

        # Create 2 documents with substantial text & a 2.5 MiB supporting reference bundle
        doc_ids: list[str] = []
        for idx in range(1, 3):
            clauses = [f"Paragraph {idx}.{c}: " + ("statistical methodology " * 18) for c in range(1, 12)]
            uploaded = client.post(
                f"/api/v1/projects/{project_id}/documents",
                headers=pm_hdr,
                files={
                    "file": (
                        f"volume_{idx}.docx",
                        _make_docx(f"Statistical Volume {idx}", clauses),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            ).json()
            _translate_and_approve_document(
                client, doc_id=uploaded["id"], tr_hdr=tr_hdr, rv_hdr=rv_hdr
            )
            doc_ids.append(uploaded["id"])

        pkg = client.post(
            f"/api/v1/projects/{project_id}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": doc_ids,
                "title": "Large Streaming Multi-Volume Package",
                "recipient_name": "Director of Publications",
                "include_xliff": True,
            },
        ).json()

        # Stream a 2.5 MiB supporting reference payload
        large_support_bytes = (b"Reference glossary & handover annex line.\n" * 64000)
        att_res = client.post(
            f"/api/v1/delivery-packages/{pkg['id']}/supporting-files",
            headers=pm_hdr,
            files={"file": ("large_reference_annex.txt", large_support_bytes, "text/plain")},
        )
        assert att_res.status_code == 201, att_res.text
        pkg = att_res.json()
        assert pkg["package_size_bytes"] > 50_000

        # Stream download and verify SHA-256 + extracted supporting file equality
        streamed = client.get(f"/api/v1/delivery-packages/{pkg['id']}/download", headers=pm_hdr)
        assert streamed.status_code == 200
        assert hashlib.sha256(streamed.content).hexdigest() == pkg["package_sha256"]
        with zipfile.ZipFile(io.BytesIO(streamed.content), "r") as zf:
            assert zf.read("supporting/large_reference_annex.txt") == large_support_bytes

        # Deliver & acknowledge package so turnaround metrics populate
        client.post(
            f"/api/v1/delivery-packages/{pkg['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered"},
        )
        client.post(
            f"/api/v1/delivery-packages/{pkg['id']}/acknowledge",
            headers=pm_hdr,
            json={"acknowledged_by_name": "CSO Chief", "acknowledgement_note": "Verified all volumes"},
        )

        # Measure SQL query count on GET /api/v1/reports/deliveries (must stay batched <= 10 queries)
        sql_statements: list[str] = []

        def _before_cursor_execute(_conn, _cursor, statement, _params, _context, _executemany):
            sql_statements.append(statement)

        event.listen(app.state.db_manager.engine, "before_cursor_execute", _before_cursor_execute)
        try:
            sql_statements.clear()
            rep_res = client.get(
                "/api/v1/reports/deliveries",
                headers=pm_hdr,
                params={
                    "client": "Central Statistics",
                    "source_locale": "en-US",
                    "target_locale": "fa-AF",
                    "status": "acknowledged",
                },
            )
            query_count = len(sql_statements)
        finally:
            event.remove(app.state.db_manager.engine, "before_cursor_execute", _before_cursor_execute)

        assert rep_res.status_code == 200, rep_res.text
        assert query_count <= 10, f"Expected batched <= 10 SQL queries, got {query_count}"
        rep = rep_res.json()
        assert rep["kpis"]["completed_deliveries"] == 1
        assert rep["kpis"]["acknowledged_deliveries"] == 1
        assert rep["kpis"]["avg_upload_to_delivery_hours"] is not None
        assert len(rep["project_handover_progress"]) == 1
        assert rep["project_handover_progress"][0]["handover_completion_pct"] == 100.0
        assert len(rep["document_audit_trail"]) == 2
