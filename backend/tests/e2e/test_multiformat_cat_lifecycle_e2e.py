"""End-to-End Multi-Format CAT, TM Leverage, QA Gate, Review Governance, & Delivery Handover Suite.

Exercises the complete FastAPI application (`create_app`) across ALL newly added native
formats (`.xlsx`, `.pptx`, `.html`, `.xml`, `.md`, `.json`) through:
1. `/api/v1/health` supported formats contract
2. Project creation (`en-US` -> `fa-AF`), TM & Termbase binding, and multi-format ingestion
3. Cross-format TM propagation & batch pre-translation (`xlsx` -> `pptx`/`html`/`md`/`json`)
4. Inline-tag / placeholder QA gate enforcement + re-upload `natural_key` translation carry-over
5. Native deliverable reconstruction & authenticated download verification for every format
6. Separation-of-Duties Reviewer approval, watermarked multi-format Delivery Package ZIP
   assembly (`DLV-YYYY-NNNN` + XLIFF 1.2 sidecars), and Client Handover Portal acknowledgment
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
import openpyxl
from pptx import Presentation

from app.config import Settings
from app.main import create_app


def _build_xlsx_bytes(rows: list[tuple[str, str | int]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule"
    for idx, (label, val) in enumerate(rows, 1):
        ws[f"A{idx}"] = label
        ws[f"B{idx}"] = val
    ws["B10"] = "=SUM(B1:B5)"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_pptx_bytes(title: str, body_text: str) -> bytes:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = title
    slide.placeholders[1].text_frame.text = body_text
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_full_multiformat_cat_review_delivery_and_client_handover_lifecycle(tmp_path: Path) -> None:
    db_path = tmp_path / "multiformat_e2e.db"
    settings = Settings(
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_root=tmp_path / "artifacts",
        allow_dev_actor_header=True,
        require_authenticated_session=False,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Verify /api/v1/health advertises every supported document format
        health = client.get("/api/v1/health").json()
        assert health["status"] == "healthy"
        assert set(health["supported_formats_v1"]["documents"]) == {
            "docx",
            "xlsx",
            "pptx",
            "html",
            "xml",
            "md",
            "json",
            "idml",
            "xliff",
            "yaml",
            "po",
            "pot",
            "resx",
            "android_resources",
            "apple_strings",
            "apple_stringsdict",
            "xcstrings",
            "sdlxliff",
            "mqxliff",
            "mxliff",
            "txlf",
            "xliff2",
            "xliff21",
            "xliff22",
        }

        actors = client.get("/api/v1/actors").json()["items"]
        pm_id = next(a["id"] for a in actors if a["role"] == "pm")
        tr_id = next(a["id"] for a in actors if a["role"] == "translator")
        rev_id = next(a["id"] for a in actors if a["role"] == "reviewer")
        client_user_id = next(a["id"] for a in actors if a["role"] == "client")

        pm_hdr = {"X-TMU-Actor-Id": pm_id}
        tr_hdr = {"X-TMU-Actor-Id": tr_id}
        rev_hdr = {"X-TMU-Actor-Id": rev_id}
        cli_hdr = {"X-TMU-Actor-Id": client_user_id}

        # 2. Create project with bound writable TM + Termbase
        tm_res = client.post(
            "/api/v1/tms",
            headers=pm_hdr,
            json={
                "name": "Multi-Format Dari Master TM",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        tb_res = client.post(
            "/api/v1/termbases",
            headers=pm_hdr,
            json={"name": "Procurement Glossary"},
        ).json()
        client.post(
            f"/api/v1/termbases/{tb_res['id']}/concepts",
            headers=pm_hdr,
            json={
                "domain": "Procurement",
                "definition": "Official public tender",
                "terms": [
                    {"locale": "en-US", "term_text": "Grant Agreement", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": "موافقت‌نامه کمک مالی", "status": "preferred"},
                ],
            },
        )

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Multi-Format Ministry Localization",
                "client_name": "Ministry of Finance",
                "domain": "Public Finance",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "primary_tm_id": tm_res["id"],
                "primary_termbase_id": tb_res["id"],
                "default_translator_id": tr_id,
                "default_reviewer_id": rev_id,
            },
        ).json()
        proj_id = proj["id"]

        # 3. Upload all 6 new formats into the project
        shared_sentence = "Approve the Grant Agreement."
        uploads = [
            (
                "budget.xlsx",
                _build_xlsx_bytes([(shared_sentence, 50000), (" Budget {{fy}} ceiling", 25000)]),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "xlsx",
            ),
            (
                "briefing.pptx",
                _build_pptx_bytes(shared_sentence, "Presentation summary for donors."),
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                "pptx",
            ),
            (
                "notice.html",
                f'<!DOCTYPE html><html lang="en"><body><h1>{shared_sentence}</h1><p>Visit <a href="https://tmu.af">portal</a>.</p></body></html>'.encode(
                    "utf-8"
                ),
                "text/html",
                "html",
            ),
            (
                "feed.xml",
                f'<?xml version="1.0" encoding="utf-8"?><notice><title>{shared_sentence}</title><item id="1"> Fiscal code {{code}}</item></notice>'.encode(
                    "utf-8"
                ),
                "application/xml",
                "xml",
            ),
            (
                "readme.md",
                f"# {shared_sentence}\n\nRun `tmu sync` before **publishing**.\n".encode("utf-8"),
                "text/markdown",
                "md",
            ),
            (
                "ui.json",
                json.dumps(
                    {
                        "@@locale": "en-US",
                        "headline": shared_sentence,
                        "welcome": "Hello {{name}}",
                        "maxItems": 25,
                    },
                    indent=2,
                ).encode("utf-8"),
                "application/json",
                "json",
            ),
        ]

        doc_ids_by_fmt: dict[str, str] = {}
        for fname, fbytes, mime, expected_fmt in uploads:
            resp = client.post(
                f"/api/v1/projects/{proj_id}/documents",
                headers=pm_hdr,
                files={"file": (fname, fbytes, mime)},
            )
            assert resp.status_code in {200, 201}, resp.text
            body = resp.json()
            assert body["format"] == expected_fmt
            doc_ids_by_fmt[expected_fmt] = body["id"]

        # 4. Translate & confirm `budget.xlsx` (including QA block check on missing <ph1/>!)
        xlsx_doc_id = doc_ids_by_fmt["xlsx"]
        xlsx_segs = client.get(f"/api/v1/documents/{xlsx_doc_id}/segments", headers=tr_hdr).json()["items"]
        assert len(xlsx_segs) == 2

        # Missing <ph1/> placeholder must block confirmation
        seg_ph = next(s for s in xlsx_segs if "<ph1/>" in s["source_text"])
        bad_confirm = client.put(
            f"/api/v1/segments/{seg_ph['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "سقف بودجه بدون تگ",
                "status": "confirmed",
                "based_on_revision_no": seg_ph["current_revision_no"],
                "idempotency_key": "xlsx-bad-ph",
            },
        )
        assert bad_confirm.status_code == 422
        assert bad_confirm.json()["error_code"] == "CONFIRM_BLOCKED_BY_QA"

        # Confirm shared sentence in xlsx -> populates Master TM!
        seg_shared = next(s for s in xlsx_segs if s["source_plain"] == shared_sentence)
        r_ok1 = client.put(
            f"/api/v1/segments/{seg_shared['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "موافقت‌نامه کمک مالی را تصویب نمایید.",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "xlsx-ok-1",
            },
        )
        assert r_ok1.status_code == 200
        assert r_ok1.json()["tm_updated"] is True

        r_ok2 = client.put(
            f"/api/v1/segments/{seg_ph['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "سقف بودجه سال <ph1/>",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "xlsx-ok-2",
            },
        )
        assert r_ok2.status_code == 200

        # 5. Cross-format TM batch pre-translation into pptx, html, xml, md, and json!
        for fmt in ("pptx", "html", "xml", "md", "json"):
            did = doc_ids_by_fmt[fmt]
            pre_res = client.post(
                f"/api/v1/documents/{did}/pretranslate",
                headers=pm_hdr,
                json={"min_score": 100, "confirm_exact": True},
            )
            assert pre_res.status_code == 200
            assert pre_res.json()["segments_pretranslated"] >= 1

        # Complete remaining segments across all formats
        remaining_translations = {
            "pptx": "خلاصه ارائه برای تمویل‌کنندگان.",
            "html": "از <g1>پورتال</g1> دیدن نمایید.",
            "xml": "کود مالی <ph1/>",
            "md": "قبل از <g1>نشر</g1> فرمان <ph1/> را اجرا کنید.",
            "json": "سلام <ph1/>",
        }
        for fmt, tgt_text in remaining_translations.items():
            did = doc_ids_by_fmt[fmt]
            segs = client.get(f"/api/v1/documents/{did}/segments", headers=tr_hdr).json()["items"]
            for s in segs:
                if s["status"] != "confirmed":
                    sv = client.put(
                        f"/api/v1/segments/{s['id']}/target",
                        headers=tr_hdr,
                        json={
                            "target_text": tgt_text,
                            "status": "confirmed",
                            "based_on_revision_no": s["current_revision_no"],
                            "idempotency_key": f"fill-{fmt}-{s['id']}",
                        },
                    )
                    assert sv.status_code == 200, sv.text

        # 6. Re-upload v2 of `ui.json` with an added key -> verify deterministic natural_key carry-over!
        v2_json = json.dumps(
            {
                "@@locale": "en-US",
                "newBanner": "Updated Ministry Notice",
                "headline": shared_sentence,
                "welcome": "Hello {{name}}",
                "maxItems": 25,
            },
            indent=2,
        ).encode("utf-8")
        up_v2 = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("ui.json", v2_json, "application/json")},
        )
        assert up_v2.status_code in {200, 201}, up_v2.text
        v2_doc = up_v2.json()
        assert v2_doc["version_number"] == 2
        doc_ids_by_fmt["json"] = v2_doc["id"]

        v2_segs = client.get(f"/api/v1/documents/{v2_doc['id']}/segments", headers=tr_hdr).json()["items"]
        carried = [s for s in v2_segs if s["status"] == "confirmed"]
        assert len(carried) == 2
        untranslated_v2 = next(s for s in v2_segs if s["status"] == "untranslated")
        client.put(
            f"/api/v1/segments/{untranslated_v2['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "اطلاعیه جدید وزارت",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "json-v2-banner",
            },
        )

        # 7. Verify structural preview + native export + reviewer approval for ALL 6 formats
        expected_exts = {
            "xlsx": ".xlsx",
            "pptx": ".pptx",
            "html": ".html",
            "xml": ".xml",
            "md": ".md",
            "json": ".json",
        }
        for fmt, ext in expected_exts.items():
            did = doc_ids_by_fmt[fmt]
            prev = client.get(f"/api/v1/documents/{did}/preview", headers=tr_hdr)
            assert prev.status_code == 200
            assert prev.json()["format"] == fmt
            assert prev.json()["artifact_verification"]["verified"] is True

            exp = client.post(
                f"/api/v1/documents/{did}/export",
                headers=tr_hdr,
                json={"require_all_confirmed": True, "notes": f"Verified {fmt} export"},
            )
            assert exp.status_code == 200, exp.text
            exp_body = exp.json()
            assert exp_body["export_format"] == fmt
            assert exp_body["export_filename"].endswith(f"_fa-AF{ext}")

            dl = client.get(exp_body["download_url"], headers=tr_hdr)
            assert dl.status_code == 200
            assert len(dl.content) > 20

            # Transition to in_review and approve as Reviewer (Separation of Duties)
            tr_wf = client.post(
                f"/api/v1/documents/{did}/workflow",
                headers=pm_hdr,
                json={"target_workflow_status": "in_review"},
            )
            assert tr_wf.status_code == 200, tr_wf.text
            app_dec = client.post(
                f"/api/v1/documents/{did}/review-decision",
                headers=rev_hdr,
                json={
                    "decision": "approved",
                    "reason": f"Approved {fmt} Dari deliverable after QA & tag verification.",
                },
            )
            assert app_dec.status_code == 200, app_dec.text

        # Grant Client Handover Portal access on project
        grant_res = client.put(
            f"/api/v1/projects/{proj_id}/client-access",
            headers=pm_hdr,
            json={"grants": [{"user_id": client_user_id, "can_acknowledge": True}]},
        )
        assert grant_res.status_code == 200, grant_res.text

        # 8. Assemble a multi-format controlled Delivery Package + XLIFF 1.2 sidecars & deliver to Client!
        pkg_res = client.post(
            f"/api/v1/projects/{proj_id}/delivery-packages",
            headers=pm_hdr,
            json={
                "title": "Ministry Multi-Format Release Pack",
                "document_ids": list(doc_ids_by_fmt.values()),
                "include_xliff": True,
                "recipient_user_id": client_user_id,
                "delivery_notes": "Complete Dari multi-format release.",
                "auto_mark_ready": True,
            },
        )
        assert pkg_res.status_code in {200, 201}, pkg_res.text
        pkg = pkg_res.json()
        pkg_id = pkg["id"]
        assert pkg["document_count"] == 6

        deliver_res = client.post(
            f"/api/v1/delivery-packages/{pkg_id}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered", "note": "Released to Ministry client portal."},
        )
        assert deliver_res.status_code == 200, deliver_res.text

        # Client user downloads streaming ZIP & inspects deliverables
        zip_dl = client.get(f"/api/v1/delivery-packages/{pkg_id}/download", headers=cli_hdr)
        assert zip_dl.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zip_dl.content), "r") as zf:
            names = set(zf.namelist())
            assert "delivery_manifest.json" in names
            assert "DELIVERY_SUMMARY.txt" in names
            assert "deliverables/budget_fa-AF.xlsx" in names
            assert "deliverables/briefing_fa-AF.pptx" in names
            assert "deliverables/notice_fa-AF.html" in names
            assert "deliverables/feed_fa-AF.xml" in names
            assert "deliverables/readme_fa-AF.md" in names
            assert "deliverables/ui_fa-AF.json" in names
            manifest = json.loads(zf.read("delivery_manifest.json").decode("utf-8"))
            manifest_formats = {d["format"] for d in manifest["documents"]}
            assert manifest_formats == {"xlsx", "pptx", "html", "xml", "md", "json", "xliff12"}

        ack_res = client.post(
            f"/api/v1/handover/deliveries/{pkg_id}/acknowledge",
            headers=cli_hdr,
            json={"acknowledgement_note": "All 6 Dari formats verified and accepted."},
        )
        assert ack_res.status_code == 200, ack_res.text
        assert ack_res.json()["status"] == "acknowledged"
