"""Post-merge English -> Afghan Dari (fa-AF) acceptance suite & Cloudflare R2 multi-instance tests."""

from __future__ import annotations

import hashlib
import io
import threading
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import docx
import pytest
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fastapi.testclient import TestClient
from lxml import etree

from app.config import DEFAULT_DEV_DEMO_PASSWORD, DEFAULT_DEV_SESSION_SECRET, Settings
from app.filters.docx.constants import R_NS, W_NS
from app.main import create_app


def _add_external_hyperlink(paragraph: Any, url: str, text: str, *, bold: bool = False) -> None:
    part = paragraph.part
    r_id = part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    new_run = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    u_el = OxmlElement("w:u")
    u_el.set(qn("w:val"), "single")
    r_pr.append(u_el)
    if bold:
        r_pr.append(OxmlElement("w:b"))
    lang_el = OxmlElement("w:lang")
    lang_el.set(qn("w:val"), "en-US")
    r_pr.append(lang_el)
    new_run.append(r_pr)
    t_el = OxmlElement("w:t")
    t_el.text = text
    new_run.append(t_el)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)


def build_realistic_dari_acceptance_docx() -> bytes:
    """Build a realistic legal/financial DOCX with headings, tables, runs, hyperlinks, header, footer & fields."""
    document = docx.Document()

    section = document.sections[0]
    hdr_p = section.header.paragraphs[0]
    hdr_p.text = "Ministry of Finance — Official Grant Agreement 2026"

    ftr_p = section.footer.paragraphs[0]
    ftr_p.text = "Confidential Page "
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    fld_r = OxmlElement("w:r")
    fld_t = OxmlElement("w:t")
    fld_t.text = "1"
    fld_r.append(fld_t)
    fld.append(fld_r)
    ftr_p._p.append(fld)

    document.add_heading("Article 1: Grant Scope and Definitions", level=1)

    p1 = document.add_paragraph("Under reference ")
    p1.alignment = docx.enum.text.WD_ALIGN_PARAGRAPH.LEFT
    p1._p.get_or_add_pPr().append(OxmlElement("w:rPr"))
    r_code = p1.add_run("{grant_code}")
    r_code.bold = True
    r_code.font.size = docx.shared.Pt(11)
    p1.add_run(", the donor allocates ")
    r_amt = p1.add_run("$1,250.50")
    r_amt.italic = True
    p1.add_run(" for fiscal year 2026 via the ")
    _add_external_hyperlink(p1, "https://mof.gov.af/grants/2026", "Official Grant Portal", bold=True)
    p1.add_run(" under this grant agreement.")

    document.add_heading("Article 2: Disbursement Schedule", level=2)
    document.add_paragraph("All disbursements require certified quarterly financial reports.")
    document.add_paragraph("All disbursements require certified quarterly financial reports.")

    tbl = document.add_table(rows=3, cols=3)
    cell_a = tbl.cell(0, 0)
    cell_c = tbl.cell(0, 2)
    cell_a.merge(cell_c)
    cell_a.text = "Schedule A — Approved Budget Breakdown (USD)"

    tbl.cell(1, 0).text = "Category"
    tbl.cell(1, 1).text = "Allocation (%)"
    tbl.cell(1, 2).text = "Ceiling Amount"

    tbl.cell(2, 0).text = "Technical Assistance"
    tbl.cell(2, 1).text = "15%"
    tbl.cell(2, 2).text = "$1,250.50"

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def test_end_to_end_english_to_afghan_dari_acceptance_workflow(tmp_path: Path) -> None:
    """Covers all 12 steps of the post-merge English (en-US) -> Afghan Dari (fa-AF) acceptance test."""
    db_url = f"sqlite:///{(tmp_path / 'dari_acceptance.db').as_posix()}"
    storage_dir = tmp_path / "artifacts"
    strong_secret = "a9f8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d6c5b4a392"

    settings = Settings(
        environment="staging",
        database_url=db_url,
        storage_root=storage_dir,
        session_secret=strong_secret,
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password="StgBootstrap!92aB#4xQ",
        cors_origins="https://cat-staging.example.org",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Authenticate session & create en-US -> fa-AF Termbase, TM, and Project
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": settings.default_demo_password},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        tb = client.post(
            "/api/v1/termbases",
            headers=headers,
            json={
                "name": "MoF Dari Legal Glossary",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        concept_res = client.post(
            f"/api/v1/termbases/{tb['id']}/concepts",
            headers=headers,
            json={
                "domain": "legal",
                "definition": "Non-repayable grant agreement",
                "terms": [
                    {"locale": "en-US", "term_text": "grant agreement", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": "موافقت‌نامه کمک بلاعوض", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": "قرارداد قرضه", "status": "forbidden"},
                ],
            },
        )
        assert concept_res.status_code in (200, 201)

        tm = client.post(
            "/api/v1/tms",
            headers=headers,
            json={
                "name": "MoF Dari Master TM",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()

        proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={
                "name": "MoF Fiscal 2026 Grant Agreement (Dari)",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "domain": "legal",
                "client_name": "Ministry of Finance",
                "primary_tm_id": tm["id"],
                "primary_termbase_id": tb["id"],
            },
        ).json()
        assert proj["source_rtl"] is False
        assert proj["target_rtl"] is True

        # 2 & 3. Upload real multi-part DOCX & verify segment extraction across body, table, header, footer
        docx_bytes = build_realistic_dari_acceptance_docx()
        up_res = client.post(
            f"/api/v1/projects/{proj['id']}/documents",
            headers=headers,
            files={
                "file": (
                    "mof_grant_2026.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert up_res.status_code == 201
        doc_summary = up_res.json()
        doc_id = doc_summary["id"]
        assert doc_summary["total_segments"] == 14
        assert doc_summary["target_rtl"] is True

        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=headers).json()["items"]
        assert len(segs) == 14
        stories = {s["story_kind"] for s in segs}
        assert stories == {"body", "header", "footer"}

        # 4, 7 & 8. Inline tags, RTL editing, and QA verification (missing tags, forbidden term, Dari numbers, repetitions)
        seg_rich = next(s for s in segs if "allocates" in s["source_plain"])
        assert "<g1><ph1/></g1>" in seg_rich["source_text"]
        assert "<g3>Official Grant Portal</g3>" in seg_rich["source_text"]

        # 8a. Missing inline tags MUST block confirmation
        missing_tags_resp = client.put(
            f"/api/v1/segments/{seg_rich['id']}/target",
            headers=headers,
            json={
                "target_text": "تحت شماره مرجع، تمویل‌کننده مبلغ ۱٬۲۵۰٫۵۰ دالر را برای سال مالی ۲۰۲۶ اختصاص می‌دهد.",
                "status": "confirmed",
                "based_on_revision_no": seg_rich["current_revision_no"],
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        assert missing_tags_resp.status_code == 422
        assert missing_tags_resp.json()["error_code"] == "CONFIRM_BLOCKED_BY_QA"

        # 8b. Draft with forbidden Dari term ('قرارداد قرضه') -> triggers blocking term.forbidden error,
        # and export MUST be blocked while blocking QA error remains open!
        draft_forbidden = client.put(
            f"/api/v1/segments/{seg_rich['id']}/target",
            headers=headers,
            json={
                "target_text": (
                    "تحت شماره مرجع <g1><ph1/></g1>، تمویل‌کننده مبلغ <g2>۱٬۲۵۰٫۵۰ دالر</g2> "
                    "را برای سال مالی ۲۰۲۶ از طریق <g3>درگاه رسمی کمک‌ها</g3> تحت این قرارداد قرضه اختصاص می‌دهد."
                ),
                "status": "draft",
                "based_on_revision_no": seg_rich["current_revision_no"],
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        assert draft_forbidden.status_code == 200
        draft_seg = draft_forbidden.json()["segment"]
        rule_ids = {f["rule_id"] for f in draft_seg["qa_findings"]}
        assert "term.forbidden" in rule_ids
        assert "term.missing_preferred" in rule_ids
        # DEF-006 regression check: Dari '۱٬۲۵۰٫۵۰' + '۲۰۲۶' matches '$1,250.50' + '2026' with NO false number.mismatch!
        assert "number.mismatch" not in rule_ids

        blocked_export = client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=headers,
            json={"require_all_confirmed": False},
        )
        assert blocked_export.status_code == 422
        assert blocked_export.json()["error_code"] == "EXPORT_BLOCKED_BY_QA"

        # 8c. Fix forbidden term -> preferred Dari term ('موافقت‌نامه کمک بلاعوض') and confirm cleanly (0 QA issues!)
        clean_confirm = client.put(
            f"/api/v1/segments/{seg_rich['id']}/target",
            headers=headers,
            json={
                "target_text": (
                    "تحت شماره مرجع <g1><ph1/></g1>، تمویل‌کننده مبلغ <g2>۱٬۲۵۰٫۵۰ دالر</g2> "
                    "را برای سال مالی ۲۰۲۶ از طریق <g3>درگاه رسمی کمک‌ها</g3> تحت این موافقت‌نامه کمک بلاعوض اختصاص می‌دهد."
                ),
                "status": "confirmed",
                "based_on_revision_no": draft_seg["current_revision_no"],
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        assert clean_confirm.status_code == 200
        assert clean_confirm.json()["segment"]["qa_findings"] == []

        # 8d. Translate headings, repeated segments (test inconsistent translation warning then unify), table, header & footer
        rep_segs = [s for s in segs if "All disbursements require" in s["source_plain"]]
        assert len(rep_segs) == 2 and all(s["is_repetition"] is True for s in rep_segs)
        r0 = client.put(
            f"/api/v1/segments/{rep_segs[0]['id']}/target",
            headers=headers,
            json={
                "target_text": "تمامی پرداخت‌ها مستلزم گزارش‌های مالی ربع‌وار تصدیق‌شده می‌باشد.",
                "status": "confirmed",
                "based_on_revision_no": rep_segs[0]["current_revision_no"],
                "propagate_repetitions": False,
                "idempotency_key": str(uuid.uuid4()),
            },
        ).json()["segment"]
        r1 = client.put(
            f"/api/v1/segments/{rep_segs[1]['id']}/target",
            headers=headers,
            json={
                "target_text": "همه تادیات نیازمند راپورهای مالی سه‌ماهه تاییدشده است.",
                "status": "confirmed",
                "based_on_revision_no": rep_segs[1]["current_revision_no"],
                "propagate_repetitions": False,
                "idempotency_key": str(uuid.uuid4()),
            },
        ).json()["segment"]
        qa_run = client.post(f"/api/v1/documents/{doc_id}/qa/run", headers=headers).json()
        assert qa_run["warning_count"] == 2
        qa_doc = client.get(f"/api/v1/documents/{doc_id}/qa", headers=headers).json()
        assert any(f["rule_id"] == "consistency.inconsistent_target" for f in qa_doc["findings"])

        # Unify repetition #2 using the 100% Exact TM match created by repetition #1
        # (Note: assist returns BOTH 101% context match for seg #5 itself AND 100% exact match from seg #4!)
        assist = client.get(f"/api/v1/segments/{rep_segs[1]['id']}/assistance", headers=headers).json()
        scores = {m["match_band"]: m["score"] for m in assist["tm_matches"]}
        assert scores.get("context_101") == 101
        assert scores.get("exact_100") == 100
        seg4_tm_hit = next(m for m in assist["tm_matches"] if m["target_text"] == r0["target_text"])
        client.put(
            f"/api/v1/segments/{rep_segs[1]['id']}/target",
            headers=headers,
            json={
                "target_text": seg4_tm_hit["target_text"],
                "status": "confirmed",
                "based_on_revision_no": r1["current_revision_no"],
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        qa_after_unify = client.post(f"/api/v1/documents/{doc_id}/qa/run", headers=headers).json()
        assert qa_after_unify["warning_count"] == 0
        assert qa_after_unify["blocking_segments"] == 0

        # Translate remaining key structural segments (Heading 1, Table banner + cells, Header, Footer with <x1/> PAGE field)
        extra_translations = {
            "Article 1: Grant Scope and Definitions": "ماده اول: ساحه تطبیق کمک بلاعوض و تعاریف",
            "Article 2: Disbursement Schedule": "ماده دوم: جدول زمان‌بندی پرداخت‌ها",
            "Schedule A — Approved Budget Breakdown (USD)": "جدول الف — تفکیک بودجه منظور شده (دالر امریکایی)",
            "Technical Assistance": "همکاری تخنیکی",
            "15%": "۱۵٪",
            "$1,250.50": "۱٬۲۵۰٫۵۰ دالر",
            "Ministry of Finance — Official Grant Agreement 2026": "وزارت مالیه — موافقت‌نامه رسمی کمک بلاعوض ۲۰۲۶",
            "Confidential Page ": "محرم — صفحه <x1/>",
        }
        fresh_segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=headers).json()["items"]
        for s in fresh_segs:
            for src_key, dari_tgt in extra_translations.items():
                if s["source_plain"].startswith(src_key) and s["status"] == "untranslated":
                    resp = client.put(
                        f"/api/v1/segments/{s['id']}/target",
                        headers=headers,
                        json={
                            "target_text": dari_tgt,
                            "status": "confirmed",
                            "based_on_revision_no": s["current_revision_no"],
                            "idempotency_key": str(uuid.uuid4()),
                        },
                    )
                    assert resp.status_code == 200, resp.text
                    break

    # 5 & 6. Simulate full server restart / fresh browser session and verify persistence
    restarted_app = create_app(settings)
    with TestClient(restarted_app) as fresh_client:
        login2 = fresh_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@tmu.local", "password": settings.default_demo_password},
        )
        headers2 = {"Authorization": f"Bearer {login2.json()['access_token']}"}

        persisted_segs = fresh_client.get(
            f"/api/v1/documents/{doc_id}/segments", headers=headers2
        ).json()["items"]
        confirmed = [s for s in persisted_segs if s["status"] == "confirmed"]
        assert len(confirmed) == 11
        persisted_rich = next(s for s in persisted_segs if s["id"] == seg_rich["id"])
        assert "موافقت‌نامه کمک بلاعوض" in persisted_rich["target_plain"]
        assert persisted_rich["current_revision_no"] == 2

        # 9. Verify Document Preview (both by document_id and source_file_version_id)
        preview = fresh_client.get(f"/api/v1/documents/{doc_id}/preview", headers=headers2).json()
        assert preview["artifact_verification"]["verified"] is True
        assert preview["target_rtl"] is True
        assert len(preview["blocks"]) >= 8

        # 10 & 11. Export translated DOCX and validate OPC package, python-docx readability & ECMA-376 RTL XML order!
        exp_res = fresh_client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=headers2,
            json={"require_all_confirmed": False, "notes": "Dari Acceptance Export"},
        )
        assert exp_res.status_code == 200, exp_res.text
        exp_meta = exp_res.json()
        assert exp_meta["validation"]["valid"] is True
        assert set(exp_meta["modified_parts"]) == {"word/document.xml", "word/footer1.xml", "word/header1.xml"}

        dl = fresh_client.get(exp_meta["download_url"], headers=headers2)
        assert dl.status_code == 200
        exported_bytes = dl.content

        reopened = docx.Document(io.BytesIO(exported_bytes))
        body_texts = [p.text for p in reopened.paragraphs if p.text.strip()]
        assert "ماده اول: ساحه تطبیق کمک بلاعوض و تعاریف" in body_texts
        assert any("{grant_code}" in t and "موافقت‌نامه کمک بلاعوض" in t for t in body_texts)
        assert "وزارت مالیه — موافقت‌نامه رسمی کمک بلاعوض ۲۰۲۶" in reopened.sections[0].header.paragraphs[0].text
        assert "محرم — صفحه" in reopened.sections[0].footer.paragraphs[0].text
        assert "جدول الف — تفکیک بودجه منظور شده (دالر امریکایی)" in reopened.tables[0].cell(0, 0).text

        # DEF-007 regression check: verify ECMA-376 CT_PPr, CT_RPr (bCs/iCs/szCs/rtl), and CT_TblPr (bidiVisual) order!
        W = f"{{{W_NS}}}"
        R = f"{{{R_NS}}}"
        with zipfile.ZipFile(io.BytesIO(exported_bytes), "r") as zf:
            assert zf.testzip() is None
            doc_xml = etree.fromstring(zf.read("word/document.xml"))

            # Verify p1 (<w:p> containing hyperlink) has bidi BEFORE jc and rPr, and jc adapted from 'left' -> 'right'
            rich_p_el = next(p for p in doc_xml.iter(W + "p") if p.find(W + "hyperlink") is not None)
            ppr_el = rich_p_el.find(W + "pPr")
            assert ppr_el is not None
            ppr_local_names = [etree.QName(c).localname for c in ppr_el]
            assert ppr_local_names.index("bidi") < ppr_local_names.index("jc")
            assert ppr_local_names.index("jc") < ppr_local_names.index("rPr")
            assert ppr_el.find(W + "jc").attrib[W + "val"] == "right"

            # Verify Complex Script bold/italic/szCs & rtl precede <w:lang> inside hyperlink run <w:rPr>
            hl_el = rich_p_el.find(W + "hyperlink")
            assert hl_el is not None
            hl_rid = hl_el.attrib[R + "id"]
            assert reopened.part.rels[hl_rid].target_ref == "https://mof.gov.af/grants/2026"
            hl_rpr = hl_el.find(W + "r/" + W + "rPr")
            assert hl_rpr is not None
            rpr_names = [etree.QName(c).localname for c in hl_rpr]
            assert "b" in rpr_names and "bCs" in rpr_names and "rtl" in rpr_names and "lang" in rpr_names
            assert rpr_names.index("b") < rpr_names.index("bCs") < rpr_names.index("u") < rpr_names.index("rtl") < rpr_names.index("lang")

            # Verify translated table has <w:bidiVisual/> in <w:tblPr> before <w:tblW>/<w:tblLook>
            tbl_pr = doc_xml.find(".//" + W + "tbl/" + W + "tblPr")
            assert tbl_pr is not None
            tbl_pr_names = [etree.QName(c).localname for c in tbl_pr]
            assert "bidiVisual" in tbl_pr_names
            if "tblLook" in tbl_pr_names:
                assert tbl_pr_names.index("bidiVisual") < tbl_pr_names.index("tblLook")

            # Verify protected PAGE field survived in footer1.xml
            ftr_xml_str = zf.read("word/footer1.xml").decode("utf-8")
            assert "fldSimple" in ftr_xml_str and "PAGE" in ftr_xml_str

        # 12. Verify authoritative counts, revision history, and delivery ledger parity
        dash = fresh_client.get("/api/v1/dashboard", headers=headers2).json()
        proj_detail = fresh_client.get(f"/api/v1/projects/{proj['id']}", headers=headers2).json()
        revs = fresh_client.get(f"/api/v1/segments/{seg_rich['id']}/assistance", headers=headers2).json()["revisions"]
        deliveries = fresh_client.get(f"/api/v1/documents/{doc_id}/deliveries", headers=headers2).json()["items"]

        assert proj_detail["active_documents_count"] == 1
        assert len(proj_detail["documents"]) == 1
        assert dash["kpis"]["active_documents_count"] == 1
        assert dash["kpis"]["confirmed_segments"] == 11
        assert len(revs) == 2
        assert revs[0]["revision_no"] == 2 and revs[1]["revision_no"] == 1
        assert len(deliveries) == 1
        assert deliveries[0]["sha256"] == exp_meta["export_sha256"]


class _MockR2State:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.requests: list[tuple[str, str, dict[str, str]]] = []


def _start_mock_r2_server(state: _MockR2State) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *_args: Any) -> None:
            return

        def _check_sigv4(self) -> bool:
            auth = self.headers.get("Authorization", "")
            amz_date = self.headers.get("x-amz-date", "")
            content_sha = self.headers.get("x-amz-content-sha256", "")
            state.requests.append((self.command, self.path, dict(self.headers)))
            if not auth.startswith("AWS4-HMAC-SHA256 Credential=test-r2-key/") or not amz_date or not content_sha:
                self.send_response(403)
                self.end_headers()
                return False
            return True

        def do_PUT(self) -> None:
            if not self._check_sigv4():
                return
            length = int(self.headers.get("Content-Length", "0"))
            data = self.rfile.read(length)
            expected_sha = self.headers.get("x-amz-content-sha256", "")
            if hashlib.sha256(data).hexdigest() != expected_sha:
                self.send_response(400)
                self.end_headers()
                return
            state.objects[self.path] = data
            self.send_response(200)
            self.send_header("ETag", f'"{expected_sha[:32]}"')
            self.end_headers()

        def do_HEAD(self) -> None:
            if not self._check_sigv4():
                return
            if self.path not in state.objects:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(state.objects[self.path])))
            self.end_headers()

        def do_GET(self) -> None:
            if not self._check_sigv4():
                return
            if self.path not in state.objects:
                self.send_response(404)
                self.end_headers()
                return
            payload = state.objects[self.path]
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host, port = server.server_address
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://{host}:{port}"


def test_cloudflare_r2_multi_instance_persistence_and_tamper_detection(tmp_path: Path) -> None:
    """Proves two separate app instances with isolated local disks share artifacts safely via Cloudflare R2."""
    r2_state = _MockR2State()
    server, endpoint_url = _start_mock_r2_server(r2_state)
    try:
        shared_db = f"sqlite:///{(tmp_path / 'shared_cloud.db').as_posix()}"
        prod_secret = "f1e2d3c4b5a697887766554433221100ffeeddccbbaa9988"

        settings_instance_a = Settings(
            environment="staging",
            database_url=shared_db,
            storage_backend="r2",
            storage_root=tmp_path / "node_a_cache",
            r2_endpoint_url=endpoint_url,
            r2_bucket_name="tmu-cat-staging",
            r2_access_key_id="test-r2-key",
            r2_secret_access_key="test-r2-secret-access-key",
            r2_region="auto",
            session_secret=prod_secret,
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password="StgBootstrap!92aB#4xQ",
            cors_origins="https://cat-staging.example.org",
            origin_shared_token="edge-gateway-shared-lock-token-0123456789",
        )
        settings_instance_b = Settings(
            environment="staging",
            database_url=shared_db,
            storage_backend="r2",
            storage_root=tmp_path / "node_b_cache",
            r2_endpoint_url=endpoint_url,
            r2_bucket_name="tmu-cat-staging",
            r2_access_key_id="test-r2-key",
            r2_secret_access_key="test-r2-secret-access-key",
            r2_region="auto",
            session_secret=prod_secret,
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password="StgBootstrap!92aB#4xQ",
            cors_origins="https://cat-staging.example.org",
            origin_shared_token="edge-gateway-shared-lock-token-0123456789",
        )

        # Instance A ingests a DOCX into Cloudflare R2 (also verifies origin-token lock rejects direct bypass!)
        with TestClient(create_app(settings_instance_a)) as client_a:
            bypass_attempt = client_a.post(
                "/api/v1/auth/login",
                json={"email": "admin@tmu.local", "password": settings_instance_a.default_demo_password},
            )
            assert bypass_attempt.status_code == 403
            assert bypass_attempt.json()["error_code"] == "ORIGIN_TOKEN_REJECTED"

            edge_hdr = {"X-TMU-Origin-Token": "edge-gateway-shared-lock-token-0123456789"}
            tok = client_a.post(
                "/api/v1/auth/login",
                headers=edge_hdr,
                json={"email": "admin@tmu.local", "password": settings_instance_a.default_demo_password},
            ).json()["access_token"]
            hdrs = {"Authorization": f"Bearer {tok}", **edge_hdr}

            health_a = client_a.get("/api/v1/health").json()
            assert health_a["storage_backend"] == "r2"

            proj = client_a.post(
                "/api/v1/projects",
                headers=hdrs,
                json={"name": "Cloudflare R2 Staging Project", "source_locale": "en-US", "target_locale": "fa-AF"},
            ).json()
            up = client_a.post(
                f"/api/v1/projects/{proj['id']}/documents",
                headers=hdrs,
                files={
                    "file": (
                        "r2_doc.docx",
                        build_realistic_dari_acceptance_docx(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            assert up.status_code == 201
            doc_id = up.json()["id"]
            assert len(r2_state.objects) == 1
            assert r2_state.requests[-1][2].get("User-Agent") == "tmu-cat-studio-r2/1.0"

        # Instance B (empty local disk!) checks fast health probe (zero cold R2 HEADs), then previews & exports!
        reqs_before_health = len(r2_state.requests)
        with TestClient(create_app(settings_instance_b)) as client_b:
            health_b = client_b.get("/api/v1/health").json()
            assert health_b["status"] == "healthy"
            assert "project_count" not in health_b
            assert "artifact_count" not in health_b
            assert len(r2_state.requests) == reqs_before_health

            diag_b = client_b.get("/api/v1/admin/diagnostics", headers=hdrs)
            assert diag_b.status_code == 200
            assert diag_b.json()["artifact_count"] == 1
            assert diag_b.json()["artifact_integrity"]["total_registered"] == 1

            prev = client_b.get(f"/api/v1/documents/{doc_id}/preview", headers=hdrs)
            assert prev.status_code == 200
            assert prev.json()["artifact_verification"]["verified"] is True

            segs = client_b.get(f"/api/v1/documents/{doc_id}/segments", headers=hdrs).json()["items"]
            client_b.put(
                f"/api/v1/segments/{segs[0]['id']}/target",
                headers=hdrs,
                json={
                    "target_text": "ماده اول: ساحه تطبیق کمک بلاعوض و تعاریف",
                    "status": "confirmed",
                    "based_on_revision_no": segs[0]["current_revision_no"],
                    "idempotency_key": str(uuid.uuid4()),
                },
            )
            exp = client_b.post(
                f"/api/v1/documents/{doc_id}/export",
                headers=hdrs,
                json={"require_all_confirmed": False},
            )
            assert exp.status_code == 200
            assert len(r2_state.objects) == 2

            dl = client_b.get(exp.json()["download_url"], headers=hdrs)
            assert dl.status_code == 200
            assert docx.Document(io.BytesIO(dl.content)).paragraphs[0].text == "ماده اول: ساحه تطبیق کمک بلاعوض و تعاریف"

        # Instance C: corrupt the R2 object bytes in bucket and verify SHA-256 tamper rejection on cold read!
        for k in list(r2_state.objects.keys()):
            r2_state.objects[k] = b"corrupted-r2-bytes"
        settings_instance_c = settings_instance_b.model_copy(update={"storage_root": tmp_path / "node_c_cache"})
        with TestClient(create_app(settings_instance_c)) as client_c:
            tampered = client_c.get(f"/api/v1/documents/{doc_id}/preview", headers=hdrs)
            assert tampered.status_code == 500
            assert tampered.json()["error_code"] == "ARTIFACT_HASH_MISMATCH"
    finally:
        server.shutdown()


def test_staging_production_security_fail_fast_guards() -> None:
    """Verifies staging/production refuses default dev secrets, unauthenticated access, or missing R2 vars."""
    with pytest.raises(ValueError, match="TMU_CAT_SESSION_SECRET"):
        Settings(
            environment="production",
            session_secret=DEFAULT_DEV_SESSION_SECRET,
            require_authenticated_session=True,
            allow_dev_actor_header=False,
        ).validate_deployment_security()

    with pytest.raises(ValueError, match="TMU_CAT_REQUIRE_AUTHENTICATED_SESSION"):
        Settings(
            environment="staging",
            session_secret="0123456789abcdef0123456789abcdef01234567",
            require_authenticated_session=False,
            allow_dev_actor_header=False,
        ).validate_deployment_security()

    with pytest.raises(ValueError, match="TMU_CAT_DEFAULT_DEMO_PASSWORD"):
        Settings(
            environment="staging",
            session_secret="0123456789abcdef0123456789abcdef01234567",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password=DEFAULT_DEV_DEMO_PASSWORD,
            cors_origins="https://cat-staging.example.org",
        ).validate_deployment_security()

    with pytest.raises(ValueError, match="TMU_CAT_CORS_ORIGINS"):
        Settings(
            environment="production",
            session_secret="0123456789abcdef0123456789abcdef01234567",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
            default_demo_password="PrdBootstrap!92aB#4xQ",
            cors_origins="*",
        ).validate_deployment_security()

    with pytest.raises(ValueError, match="TMU_CAT_R2_BUCKET_NAME"):
        Settings(
            environment="standalone",
            storage_backend="r2",
            r2_endpoint_url="https://example.r2.cloudflarestorage.com",
        ).validate_deployment_security()
