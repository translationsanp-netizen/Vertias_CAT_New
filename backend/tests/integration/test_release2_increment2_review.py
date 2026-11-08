"""Release 2 Increment 2 integration & E2E tests:
- Persistent AST-safe Tracked Changes (create, individual accept/reject, accept/reject all, inline tag & RTL preservation)
- Concurrent translator/reviewer edit conflict protection (409 3-way conflict context)
- Segment & Document Revision History, 2-revision AST comparison, and non-destructive audited restoration
- Threaded comments, resolution/reopening metadata, and internal @mention / reply notifications
- Approval & Revision Governance: Separation of Duties (self-approval prevention), mandatory QA blocking vs audited QA overrides, pending tracked-change gate, required return/reject reasons
- Strict RBAC and Cross-Organisation access denial across all Increment 2 endpoints
- Full OOXML .docx reconstruction after tracked-change review & approval (preserving bold/italic inline tags, tables with merged cells, headers/footers, and Dari RTL bidi)
"""

from __future__ import annotations

import io
from pathlib import Path
import zipfile

from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Notification, Organisation, SegmentTrackedChange, User
from app.db.session import create_db_engine
from app.main import create_app
from app.security.auth import hash_password


def _make_rich_review_docx() -> bytes:
    """Create a structured .docx with inline bold/italic runs, header/footer, and merged-cell table."""
    doc = PythonDocx()

    section = doc.sections[0]
    section.header.paragraphs[0].text = "Ministry Procurement Review Header"
    section.footer.paragraphs[0].text = "Confidential Legal Footer 2026"

    doc.add_heading("Public Procurement Review Charter", level=1)

    p = doc.add_paragraph("The ")
    r_bold = p.add_run("contracting authority")
    r_bold.bold = True
    p.add_run(" shall publish ")
    r_ital = p.add_run("annual procurement notices")
    r_ital.italic = True
    p.add_run(" within 15 days.")

    table = doc.add_table(rows=2, cols=2)
    c00 = table.cell(0, 0)
    c01 = table.cell(0, 1)
    c00.merge(c01)
    c00.text = "Merged Schedule Header"
    table.cell(1, 0).text = "Deliverable Milestone"
    table.cell(1, 1).text = "Quality Sign-Off Required"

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
        session_secret="00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=pw,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )


def test_tracked_changes_lifecycle_individual_and_bulk_decisions_rtl_and_docx_export(
    tmp_path: Path,
) -> None:
    """Verify persistent tracked changes, individual accept/reject, bulk accept/reject, revision compare/restore, and DOCX export."""
    pw = "ReviewInc2!2026"
    settings = _make_settings(tmp_path, "r2_inc2_full.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)

        actors = client.get("/api/v1/actors", headers=pm_hdr).json()["items"]
        tr_actor = next(a for a in actors if a["role"] == "translator")
        rv_actor = next(a for a in actors if a["role"] == "reviewer")

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Dari Legal Review Increment 2",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": tr_actor["id"],
                "default_reviewer_id": rv_actor["id"],
            },
        ).json()
        project_id = proj["id"]

        doc = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "procurement_charter.docx",
                    _make_rich_review_docx(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc_id = doc["id"]

        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        assert len(segs) >= 5

        # Find the segment containing inline tags <g1> and <g2>
        tagged_seg = next(s for s in segs if "<g1>" in s["source_text"] and "<g2>" in s["source_text"])

        # 1. Translator translates and confirms all segments into Dari RTL (preserving <g1>, <g2>, numbers, ZWNJ)
        dari_translations: dict[str, str] = {}
        for s in segs:
            if s["id"] == tagged_seg["id"]:
                tgt = "این <g1>اداره قراردادکننده</g1> باید <g2>اعلانات تدارکاتی سالانه</g2> را ظرف 15 روز نشر کند."
            elif "15" in s["source_plain"] or "2026" in s["source_plain"]:
                tgt = "حاشیه محرم حقوقی 2026"
            else:
                tgt = f"ترجمه دری بند {s['ordinal']} می‌\u200cباشد"
            dari_translations[s["id"]] = tgt
            res = client.put(
                f"/api/v1/segments/{s['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": tgt,
                    "status": "confirmed",
                    "based_on_revision_no": s["current_revision_no"],
                    "idempotency_key": f"tr-init-{s['id']}",
                },
            )
            assert res.status_code == 200, res.text

        # Translator CANNOT create reviewer tracked changes (403)
        tr_tc_denied = client.post(
            f"/api/v1/segments/{tagged_seg['id']}/tracked-changes",
            headers=tr_hdr,
            json={
                "target_text": dari_translations[tagged_seg["id"]],
                "based_on_revision_no": 1,
                "idempotency_key": "tr-forbidden-tc",
            },
        )
        assert tr_tc_denied.status_code == 403

        # Submit document to review
        wf_rev = client.post(
            f"/api/v1/documents/{doc_id}/workflow",
            headers=tr_hdr,
            json={"target_workflow_status": "in_review", "note": "Submitted for Dari legal review"},
        )
        assert wf_rev.status_code == 200

        # Reviewer Workspace queue shows the document awaiting review
        rv_queue = client.get("/api/v1/reviews/queue?scope=assigned_to_me", headers=rv_hdr)
        assert rv_queue.status_code == 200
        assert any(item["id"] == doc_id for item in rv_queue.json()["items"])

        # 2. Reviewer proposes TWO tracked edits inside <g1>...</g1> and <g2>...</g2> on `tagged_seg`
        proposed_tagged = (
            "این <g1>نهاد تدارکاتی دولتی</g1> باید <g2>اطلاعیه‌های تدارکات ملی</g2> را ظرف 15 روز نشر کند."
        )
        tc_create = client.post(
            f"/api/v1/segments/{tagged_seg['id']}/tracked-changes",
            headers=rv_hdr,
            json={
                "target_text": proposed_tagged,
                "based_on_revision_no": 1,
                "idempotency_key": "rv-tc-tagged-1",
                "comment": "Refined official Dari procurement terminology",
            },
        )
        assert tc_create.status_code == 200, tc_create.text
        created_seg = tc_create.json()["segment"]
        assert created_seg["current_revision_no"] == 2
        assert created_seg["pending_tracked_changes_count"] == 2

        # Verify tracked changes are genuinely persisted in SQLite/PostgreSQL backend table
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db_sess:
                db_tcs = db_sess.scalars(
                    select(SegmentTrackedChange).where(
                        SegmentTrackedChange.segment_id == tagged_seg["id"]
                    )
                ).all()
                assert len(db_tcs) == 2
                assert all(r.status == "pending" for r in db_tcs)
                assert all(r.author_id == rv_actor["id"] for r in db_tcs)
        finally:
            engine.dispose()

        # Filter segments by `has_tracked_changes=true`
        filtered_segs = client.get(
            f"/api/v1/documents/{doc_id}/segments?has_tracked_changes=true",
            headers=rv_hdr,
        ).json()
        assert filtered_segs["matched_count"] == 1
        assert filtered_segs["items"][0]["id"] == tagged_seg["id"]

        # Document approval MUST be blocked while pending tracked changes remain (422)
        blocked_pending_appr = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=rv_hdr,
            json={"decision": "approved", "reason": "Premature sign-off"},
        )
        assert blocked_pending_appr.status_code == 422
        assert "pending" in blocked_pending_appr.json()["message"].lower()

        # 3. Concurrent edit conflict test: stale `based_on_revision_no=1` must return 409 Conflict
        stale_decision = client.post(
            f"/api/v1/tracked-changes/{created_seg['tracked_changes'][0]['id']}/decision",
            headers=rv_hdr,
            json={"decision": "accept", "based_on_revision_no": 1},
        )
        assert stale_decision.status_code == 409

        # 4. Individual accept on Change #0 (<g1>نهاد تدارکاتی دولتی</g1>) and individual reject on Change #1 (<g2>... -> revert to اعلانات تدارکاتی سالانه)
        tc0_id = created_seg["tracked_changes"][0]["id"]
        tc1_id = created_seg["tracked_changes"][1]["id"]

        acc_res = client.post(
            f"/api/v1/tracked-changes/{tc0_id}/decision",
            headers=rv_hdr,
            json={
                "decision": "accept",
                "based_on_revision_no": 2,
                "note": "Keep official contracting entity term",
            },
        )
        assert acc_res.status_code == 200, acc_res.text
        assert acc_res.json()["pending_count"] == 1
        rev_after_acc = acc_res.json()["segment"]["current_revision_no"]
        assert rev_after_acc == 3

        rej_res = client.post(
            f"/api/v1/tracked-changes/{tc1_id}/decision",
            headers=rv_hdr,
            json={
                "decision": "reject",
                "based_on_revision_no": rev_after_acc,
                "note": "Keep annual procurement notices per source",
            },
        )
        assert rej_res.status_code == 200, rej_res.text
        assert rej_res.json()["pending_count"] == 0
        final_tagged_seg = rej_res.json()["segment"]
        assert (
            final_tagged_seg["target_text"]
            == "این <g1>نهاد تدارکاتی دولتی</g1> باید <g2>اعلانات تدارکاتی سالانه</g2> را ظرف 15 روز نشر کند."
        )
        assert {tc["status"] for tc in final_tagged_seg["tracked_changes"]} == {"accepted", "rejected"}

        # 5. Bulk accept-all and bulk reject-all on another segment
        other_seg = next(s for s in segs if s["id"] != tagged_seg["id"] and "2026" not in s["source_plain"])
        other_orig = dari_translations[other_seg["id"]]
        tc_other = client.post(
            f"/api/v1/segments/{other_seg['id']}/tracked-changes",
            headers=rv_hdr,
            json={
                "target_text": other_orig + " (بازنگری شده)",
                "based_on_revision_no": 1,
                "idempotency_key": "rv-other-bulk-1",
            },
        )
        assert tc_other.status_code == 200
        assert tc_other.json()["segment"]["pending_tracked_changes_count"] >= 1

        rej_all = client.post(
            f"/api/v1/segments/{other_seg['id']}/tracked-changes/decision-all",
            headers=rv_hdr,
            json={
                "decision": "reject",
                "based_on_revision_no": tc_other.json()["segment"]["current_revision_no"],
                "note": "Revert suffix across segment",
            },
        )
        assert rej_all.status_code == 200
        assert rej_all.json()["segment"]["target_text"] == other_orig
        assert rej_all.json()["pending_count"] == 0

        # Propose again and accept-all
        tc_other_2 = client.post(
            f"/api/v1/segments/{other_seg['id']}/tracked-changes",
            headers=rv_hdr,
            json={
                "target_text": other_orig + " — تایید حقوقی",
                "based_on_revision_no": rej_all.json()["segment"]["current_revision_no"],
                "idempotency_key": "rv-other-bulk-2",
            },
        )
        assert tc_other_2.status_code == 200
        acc_all = client.post(
            f"/api/v1/segments/{other_seg['id']}/tracked-changes/decision-all",
            headers=rv_hdr,
            json={
                "decision": "accept",
                "based_on_revision_no": tc_other_2.json()["segment"]["current_revision_no"],
                "note": "Accept legal confirmation note",
            },
        )
        assert acc_all.status_code == 200
        assert acc_all.json()["pending_count"] == 0
        assert "تایید حقوقی" in acc_all.json()["segment"]["target_text"]

        # 6. Revision Comparison & Non-Destructive Audited Restoration
        cmp_res = client.get(
            f"/api/v1/segments/{tagged_seg['id']}/revisions/compare?from_rev=1&to_rev={final_tagged_seg['current_revision_no']}",
            headers=rv_hdr,
        )
        assert cmp_res.status_code == 200
        cmp_json = cmp_res.json()
        assert cmp_json["identical"] is False
        assert cmp_json["summary"]["replacements"] == 1
        assert any(sp["op"] == "replace" and "نهاد" in sp["after_plain"] for sp in cmp_json["spans"])

        # Restore `other_seg` back to r1 via non-destructive audited revision!
        pre_restore_revs = client.get(
            f"/api/v1/segments/{other_seg['id']}/revisions",
            headers=rv_hdr,
        ).json()["items"]
        prev_max_rev = pre_restore_revs[0]["revision_no"]

        restore_res = client.post(
            f"/api/v1/segments/{other_seg['id']}/revisions/1/restore",
            headers=rv_hdr,
            json={
                "based_on_revision_no": prev_max_rev,
                "reason": "Restore concise translator phrasing for final publication",
            },
        )
        assert restore_res.status_code == 200, restore_res.text
        assert restore_res.json()["restored_from_revision_no"] == 1
        assert restore_res.json()["segment"]["current_revision_no"] == prev_max_rev + 1
        assert restore_res.json()["segment"]["target_text"] == other_orig

        post_restore_revs = client.get(
            f"/api/v1/segments/{other_seg['id']}/revisions",
            headers=rv_hdr,
        ).json()["items"]
        # Non-destructive: revision count strictly grew by +1, all prior revisions preserved!
        assert len(post_restore_revs) == len(pre_restore_revs) + 1
        assert {r["revision_no"] for r in pre_restore_revs}.issubset(
            {r["revision_no"] for r in post_restore_revs}
        )

        # Document-level revision history & translation-vs-review diff
        doc_revs = client.get(f"/api/v1/documents/{doc_id}/revisions", headers=rv_hdr)
        assert doc_revs.status_code == 200
        assert doc_revs.json()["total_revisions"] >= len(segs) + 5

        doc_cmp = client.get(f"/api/v1/documents/{doc_id}/revisions/compare", headers=rv_hdr)
        assert doc_cmp.status_code == 200
        assert doc_cmp.json()["changed_segments_count"] == 1
        assert doc_cmp.json()["items"][0]["segment_id"] == tagged_seg["id"]

        # 7. Reviewer approves document with recorded review decision & exports valid RTL .docx
        approve_dec = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=rv_hdr,
            json={
                "decision": "approved",
                "reason": "All Dari legal clauses, inline tags, and RTL checks verified.",
                "mark_confirmed_as_reviewed": True,
            },
        )
        assert approve_dec.status_code == 200, approve_dec.text
        assert approve_dec.json()["document"]["workflow_status"] == "approved"
        assert approve_dec.json()["decision"]["reviewer_name"] == rv_actor["display_name"]

        export_res = client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=rv_hdr,
            json={"require_all_confirmed": True, "notes": "Final reviewed Dari charter"},
        )
        assert export_res.status_code == 200, export_res.text
        dl_res = client.get(export_res.json()["download_url"], headers=rv_hdr)
        assert dl_res.status_code == 200

        # Inspect reconstructed OOXML package: body, bold/italic runs, RTL w:bidi, merged table, header & footer!
        with zipfile.ZipFile(io.BytesIO(dl_res.content), "r") as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8")
            header_xmls = [
                zf.read(n).decode("utf-8")
                for n in zf.namelist()
                if n.startswith("word/header") and n.endswith(".xml")
            ]
            footer_xmls = [
                zf.read(n).decode("utf-8")
                for n in zf.namelist()
                if n.startswith("word/footer") and n.endswith(".xml")
            ]
            assert "نهاد تدارکاتی دولتی" in doc_xml
            assert "اعلانات تدارکاتی سالانه" in doc_xml
            assert "w:bidi" in doc_xml
            assert "gridSpan" in doc_xml
            assert header_xmls and any("ترجمه دری" in hx for hx in header_xmls)
            assert footer_xmls and any("حاشیه محرم حقوقی 2026" in fx for fx in footer_xmls)


def test_threaded_comments_mentions_governance_separation_of_duties_qa_overrides_and_org_isolation(
    tmp_path: Path,
) -> None:
    """Verify threaded comments/reopen/@mentions, separation-of-duties self-approval prevention,
    QA blocking vs audited QA overrides, return-for-revision reasons, and cross-org isolation.
    """
    pw = "GovInc2Review!2026"
    settings = _make_settings(tmp_path, "r2_inc2_gov.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        admin_hdr = _login(client, "admin@tmu.local", pw)
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)

        # Provision an isolated Organisation B user to prove cross-tenant denial
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db_sess:
                org_b = Organisation(name="External Org B", slug="external-org-b")
                db_sess.add(org_b)
                db_sess.flush()
                user_b = User(
                    organisation_id=org_b.id,
                    email="reviewer@org-b.example",
                    display_name="Org B Reviewer",
                    role="reviewer",
                    password_hash=hash_password(pw),
                    is_active=True,
                )
                db_sess.add(user_b)
                db_sess.commit()
        finally:
            engine.dispose()

        org_b_hdr = _login(client, "reviewer@org-b.example", pw)

        actors = client.get("/api/v1/actors", headers=pm_hdr).json()["items"]
        tr_actor = next(a for a in actors if a["role"] == "translator")
        rv_actor = next(a for a in actors if a["role"] == "reviewer")
        pm_actor = next(a for a in actors if a["role"] == "pm")

        # Create project with forbidden terminology rule to test overridable QA vs blocking QA
        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Governance & Separation Project",
                "source_locale": "en-US",
                "target_locale": "ps-AF",
                "default_translator_id": rv_actor["id"],  # Assign reviewer as translator on Doc 1 to test Separation of Duties!
                "default_reviewer_id": pm_actor["id"],
            },
        ).json()
        project_id = proj["id"]

        # Add a forbidden target term to the project's primary termbase (creates overridable error!)
        tb_id = proj["primary_termbase_id"]
        add_concept = client.post(
            f"/api/v1/termbases/{tb_id}/concepts",
            headers=pm_hdr,
            json={
                "domain": "legal",
                "definition": "Contracting authority",
                "terms": [
                    {"locale": "en-US", "term_text": "contracting authority", "status": "preferred"},
                    {"locale": "ps-AF", "term_text": "قراردادي اداره", "status": "preferred"},
                    {"locale": "ps-AF", "term_text": "منع شوی اصطلاح", "status": "forbidden"},
                ],
            },
        )
        assert add_concept.status_code in {200, 201}, add_concept.text

        doc = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "pashto_charter.docx",
                    _make_rich_review_docx(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc_id = doc["id"]

        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=rv_hdr).json()["items"]
        tagged_seg = next(s for s in segs if "<g1>" in s["source_text"])

        # 1. `rv_hdr` (who is assigned as translator on this doc!) translates all segments into Pashto RTL
        for s in segs:
            if s["id"] == tagged_seg["id"]:
                # Include forbidden term as draft first to trigger blocking QA error!
                tgt = "دا <g1>منع شوی اصطلاح</g1> به <g2>کلني خبرتیاوې</g2> په 15 ورځو کې خپروي."
                st = "draft"
            elif "2026" in s["source_plain"]:
                tgt = "د حقوقي محرمیت یادښت 2026"
                st = "confirmed"
            else:
                tgt = f"د پښتو ژباړې برخه {s['ordinal']}"
                st = "confirmed"
            r = client.put(
                f"/api/v1/segments/{s['id']}/target",
                headers=rv_hdr,
                json={
                    "target_text": tgt,
                    "status": st,
                    "based_on_revision_no": s["current_revision_no"],
                    "idempotency_key": f"ps-init-{s['id']}",
                },
            )
            assert r.status_code == 200, r.text

        # 2. Threaded comments, @mentions (strictly org-scoped + document-assignment-scoped), resolve & reopen
        root_cmt = client.post(
            f"/api/v1/segments/{tagged_seg['id']}/comments",
            headers=pm_hdr,
            json={
                "comment_kind": "review_feedback",
                "body": "Please check terminology @reviewer@tmu.local @translator@tmu.local and @reviewer@org-b.example",
            },
        )
        assert root_cmt.status_code == 201, root_cmt.text
        root_id = root_cmt.json()["id"]
        # Only assigned Org A collaborator (`rv_actor`) is resolved in mentions; unassigned `tr_actor` and Org B email are NEVER leaked or notified!
        mention_ids = [m["user_id"] for m in root_cmt.json()["mentions"]]
        assert rv_actor["id"] in mention_ids
        assert tr_actor["id"] not in mention_ids
        assert len(mention_ids) == 1

        # Reply in thread as assigned collaborator
        reply_cmt = client.post(
            f"/api/v1/segments/{tagged_seg['id']}/comments",
            headers=rv_hdr,
            json={
                "comment_kind": "comment",
                "parent_comment_id": root_id,
                "body": "Verified Pashto clause context; legacy citation requires literal quote.",
            },
        )
        assert reply_cmt.status_code == 201
        assert reply_cmt.json()["parent_comment_id"] == root_id

        # Check threaded structure
        thread_res = client.get(f"/api/v1/segments/{tagged_seg['id']}/comments", headers=pm_hdr).json()
        assert len(thread_res["threads"]) == 1
        assert len(thread_res["threads"][0]["replies"]) == 1

        # Resolve thread (cascades to reply) -> then reopen and verify `reopened_by_name` & `reopened_at`
        res_patch = client.patch(
            f"/api/v1/comments/{root_id}",
            headers=pm_hdr,
            json={"resolved": True, "cascade_replies": True},
        )
        assert res_patch.status_code == 200
        assert res_patch.json()["resolved"] is True
        assert res_patch.json()["resolved_by_name"] == pm_actor["display_name"]

        reopen_patch = client.patch(
            f"/api/v1/comments/{root_id}",
            headers=rv_hdr,
            json={"resolved": False},
        )
        assert reopen_patch.status_code == 200
        assert reopen_patch.json()["resolved"] is False
        assert reopen_patch.json()["reopened_by_name"] == rv_actor["display_name"]
        assert reopen_patch.json()["reopened_at"] is not None

        # Verify internal Notification table received mention + reply + reopen notifications (and 0 for unassigned tr_actor & Org B!)
        engine = create_db_engine(settings.database_url)
        try:
            with Session(engine) as db_sess:
                rv_notifs = db_sess.scalars(
                    select(Notification).where(Notification.recipient_user_id == rv_actor["id"])
                ).all()
                assert any(n.kind == "mention" for n in rv_notifs)
                tr_notifs = db_sess.scalars(
                    select(Notification).where(Notification.recipient_user_id == tr_actor["id"])
                ).all()
                assert len(tr_notifs) == 0
                org_b_notifs = db_sess.scalars(
                    select(Notification).join(User, User.id == Notification.recipient_user_id).where(
                        User.email == "reviewer@org-b.example"
                    )
                ).all()
                assert len(org_b_notifs) == 0
        finally:
            engine.dispose()

        # 3. Return-for-revision requires a clear reason (>= 3 chars)
        client.post(
            f"/api/v1/documents/{doc_id}/workflow",
            headers=rv_hdr,
            json={"target_workflow_status": "in_review"},
        )
        blank_return = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=pm_hdr,
            json={"decision": "returned_for_revision", "reason": "  "},
        )
        assert blank_return.status_code == 422

        valid_return = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=pm_hdr,
            json={
                "decision": "returned_for_revision",
                "reason": "Resolve forbidden Pashto term or document legal citation override.",
            },
        )
        assert valid_return.status_code == 200
        assert valid_return.json()["document"]["workflow_status"] == "in_translation"

        # 4. Blocking QA prevents approval (422), structural tag error cannot be overridden,
        #    audited policy/terminology override IS honored on approval!
        qa_summary = client.get(f"/api/v1/documents/{doc_id}/qa", headers=pm_hdr).json()
        assert qa_summary["total_open_errors"] >= 1

        blocked_qa_appr = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=pm_hdr,
            json={"decision": "approved", "reason": "Try approve with open QA error"},
        )
        assert blocked_qa_appr.status_code == 422

        # Override the overridable terminology finding with an audited reason
        for f in qa_summary["findings"]:
            if f["severity"] == "error" and f["status"] == "open":
                assert f["can_override"] is True
                ov = client.post(
                    f"/api/v1/qa-findings/{f['id']}/override",
                    headers=pm_hdr,
                    json={"reason": "Exact statutory quote from 2019 Pashto decree"},
                )
                assert ov.status_code == 200

        # 5. Separation of Duties: `rv_hdr` has role `reviewer` BUT is `assigned_translator_id` (and translated the doc) -> MUST get 403!
        self_seg_appr = client.post(
            f"/api/v1/segments/{segs[0]['id']}/review-action",
            headers=rv_hdr,
            json={"action": "approve"},
        )
        assert self_seg_appr.status_code == 403
        assert "separation of duties" in self_seg_appr.json()["message"].lower()

        self_doc_appr = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=rv_hdr,
            json={"decision": "approved", "reason": "Attempting self-approval"},
        )
        assert self_doc_appr.status_code == 403
        assert "separation of duties" in self_doc_appr.json()["message"].lower()

        # Also cannot bypass via /workflow or PATCH /documents/{id}!
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/workflow",
                headers=rv_hdr,
                json={"target_workflow_status": "approved"},
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/documents/{doc_id}",
                headers=rv_hdr,
                json={"workflow_status": "approved"},
            ).status_code
            == 403
        )

        # Independent reviewer (`pm_hdr`) CAN approve now that QA finding has an audited override!
        indep_appr = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=pm_hdr,
            json={
                "decision": "approved",
                "reason": "Independent sign-off honoring statutory quote QA override.",
            },
        )
        assert indep_appr.status_code == 200, indep_appr.text
        assert indep_appr.json()["decision"]["overridden_qa_count"] >= 1
        assert indep_appr.json()["document"]["workflow_status"] == "approved"

        decisions_ledger = client.get(
            f"/api/v1/documents/{doc_id}/review-decisions",
            headers=pm_hdr,
        ).json()["items"]
        assert len(decisions_ledger) == 2
        assert decisions_ledger[0]["decision"] == "approved"
        assert decisions_ledger[1]["decision"] == "returned_for_revision"

        # 6. Cross-Organisation access denial across EVERY Increment 2 endpoint (returns 404 without leaking existence)
        assert client.get(f"/api/v1/documents/{doc_id}/tracked-changes", headers=org_b_hdr).status_code == 404
        assert client.get(f"/api/v1/documents/{doc_id}/revisions", headers=org_b_hdr).status_code == 404
        assert client.get(f"/api/v1/documents/{doc_id}/revisions/compare", headers=org_b_hdr).status_code == 404
        assert client.get(f"/api/v1/documents/{doc_id}/comments", headers=org_b_hdr).status_code == 404
        assert client.get(f"/api/v1/documents/{doc_id}/review-decisions", headers=org_b_hdr).status_code == 404
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/review-decision",
                headers=org_b_hdr,
                json={"decision": "approved", "reason": "Cross-org"},
            ).status_code
            == 404
        )
        assert client.get(f"/api/v1/segments/{tagged_seg['id']}/tracked-changes", headers=org_b_hdr).status_code == 404
        assert client.get(f"/api/v1/segments/{tagged_seg['id']}/revisions", headers=org_b_hdr).status_code == 404
        assert (
            client.get(
                f"/api/v1/segments/{tagged_seg['id']}/revisions/compare?from_rev=0&to_rev=1",
                headers=org_b_hdr,
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/segments/{tagged_seg['id']}/revisions/1/restore",
                headers=org_b_hdr,
                json={"based_on_revision_no": 1},
            ).status_code
            == 404
        )
        assert client.patch(f"/api/v1/comments/{root_id}", headers=org_b_hdr, json={"resolved": True}).status_code == 404


def test_hyperlinks_placeholders_images_and_non_overridable_tag_qa_during_review(
    tmp_path: Path,
) -> None:
    """Verify OOXML hyperlinks, placeholders, embedded media images, and non-overridable tag QA."""
    import base64

    pw = "MediaInc2Review!2026"
    settings = _make_settings(tmp_path, "r2_inc2_media.db", pw)
    app = create_app(settings)

    # 1x1 valid PNG image bytes
    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    img_doc = PythonDocx()
    img_doc.add_paragraph("Official seal below:")
    img_doc.add_picture(io.BytesIO(png_bytes))
    img_buf = io.BytesIO()
    img_doc.save(img_buf)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Hyperlink & Media Fidelity",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        project_id = proj["id"]

        # 1. Sample DOCX has w:hyperlink + {invoice_total} placeholder + footnote + header/footer
        sample_doc = client.post(f"/api/v1/projects/{project_id}/sample-docx", headers=pm_hdr).json()
        s_doc_id = sample_doc["id"]
        s_segs = client.get(f"/api/v1/documents/{s_doc_id}/segments", headers=tr_hdr).json()["items"]

        # Find segment with inline tag/placeholder and save draft MISSING the tag -> non-overridable QA error
        tag_seg = next(s for s in s_segs if s["inline_tags"])
        for s in s_segs:
            tgt = "ترجمه ناقص بدون تگ" if s["id"] == tag_seg["id"] else s["source_text"]
            st = "draft" if s["id"] == tag_seg["id"] else "confirmed"
            assert (
                client.put(
                    f"/api/v1/segments/{s['id']}/target",
                    headers=tr_hdr,
                    json={
                        "target_text": tgt,
                        "status": st,
                        "based_on_revision_no": 0,
                        "idempotency_key": f"s-init-{s['id']}",
                    },
                ).status_code
                == 200
            )

        qa_list = client.get(f"/api/v1/documents/{s_doc_id}/qa", headers=rv_hdr).json()["findings"]
        non_ov_err = next(f for f in qa_list if f["segment_id"] == tag_seg["id"] and f["severity"] == "error")
        assert non_ov_err["can_override"] is False

        # Attempting to override structural tag error MUST fail with 422
        assert (
            client.post(
                f"/api/v1/qa-findings/{non_ov_err['id']}/override",
                headers=rv_hdr,
                json={"reason": "Attempt illegal structural override"},
            ).status_code
            == 422
        )

        # Reviewer fixes missing tags via tracked change, accepts all, approves, and exports .docx preserving hyperlink!
        tc_fix = client.post(
            f"/api/v1/segments/{tag_seg['id']}/tracked-changes",
            headers=rv_hdr,
            json={
                "target_text": tag_seg["source_text"],
                "based_on_revision_no": 1,
                "idempotency_key": "rv-fix-tags",
            },
        )
        assert tc_fix.status_code == 200
        assert (
            client.post(
                f"/api/v1/segments/{tag_seg['id']}/tracked-changes/decision-all",
                headers=rv_hdr,
                json={"decision": "accept", "based_on_revision_no": 2},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/documents/{s_doc_id}/review-decision",
                headers=rv_hdr,
                json={"decision": "approved", "reason": "Tags & hyperlinks verified", "mark_confirmed_as_reviewed": True},
            ).status_code
            == 200
        )
        exp_sample = client.post(
            f"/api/v1/documents/{s_doc_id}/export",
            headers=rv_hdr,
            json={"require_all_confirmed": False},
        )
        assert exp_sample.status_code == 200, exp_sample.text
        dl_sample = client.get(exp_sample.json()["download_url"], headers=rv_hdr)
        with zipfile.ZipFile(io.BytesIO(dl_sample.content), "r") as zf:
            d_xml = zf.read("word/document.xml").decode("utf-8")
            rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")
            assert "hyperlink" in d_xml
            assert "https://tmu-portal.example.org/compliance" in rels_xml

        # 2. Upload image-bearing DOCX, review with tracked change, approve, and verify PNG media preserved byte-for-byte
        media_doc = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "seal_media.docx",
                    img_buf.getvalue(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        m_segs = client.get(f"/api/v1/documents/{media_doc['id']}/segments", headers=tr_hdr).json()["items"]
        for s in m_segs:
            client.put(
                f"/api/v1/segments/{s['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": "مهر رسمی در ذیل:" if not s["inline_tags"] else s["source_text"],
                    "status": "confirmed",
                    "based_on_revision_no": 0,
                    "idempotency_key": f"m-{s['id']}",
                },
            )
        tc_m = client.post(
            f"/api/v1/segments/{m_segs[0]['id']}/tracked-changes",
            headers=rv_hdr,
            json={
                "target_text": "مهر رسمی وزارت در ذیل:" if not m_segs[0]["inline_tags"] else m_segs[0]["source_text"],
                "based_on_revision_no": 1,
                "idempotency_key": "m-rv-tc",
            },
        )
        assert tc_m.status_code == 200
        client.post(
            f"/api/v1/segments/{m_segs[0]['id']}/tracked-changes/decision-all",
            headers=rv_hdr,
            json={"decision": "accept", "based_on_revision_no": 2},
        )
        assert (
            client.post(
                f"/api/v1/documents/{media_doc['id']}/review-decision",
                headers=rv_hdr,
                json={"decision": "approved", "reason": "Media intact"},
            ).status_code
            == 200
        )
        exp_media = client.post(
            f"/api/v1/documents/{media_doc['id']}/export",
            headers=rv_hdr,
            json={"require_all_confirmed": True},
        )
        assert exp_media.status_code == 200
        dl_media = client.get(exp_media.json()["download_url"], headers=rv_hdr)
        with zipfile.ZipFile(io.BytesIO(dl_media.content), "r") as zf:
            media_entries = [n for n in zf.namelist() if n.startswith("word/media/")]
            assert len(media_entries) == 1
            assert zf.read(media_entries[0]) == png_bytes

