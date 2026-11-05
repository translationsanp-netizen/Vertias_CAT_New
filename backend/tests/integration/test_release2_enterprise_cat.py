"""Release 2 Increment 1 integration, security, multi-resource cascade, QA profile, and CAT workflow tests."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Organisation, ProjectTmBinding, User
from app.db.session import create_db_engine
from app.main import create_app
from app.security.auth import hash_password


def _make_release2_docx() -> bytes:
    """Build a structured DOCX exercising repetitions, inline tags, numbers, URLs, and brackets."""
    doc = PythonDocx()
    doc.add_heading("Cross-Border Procurement Agreement", level=1)

    # Segment with inline formatting tag <1>1</1> to prove AST tag-safe Find & Replace
    p_tag = doc.add_paragraph("Clause 1 governs ")
    run_bold = p_tag.add_run("Section 1 obligations")
    run_bold.bold = True
    p_tag.add_run(" under https://portal.tmu.gov.af.")

    # Repeated segment x2 (in Primary TM -> exact_100 x2)
    doc.add_paragraph("Payment shall be settled within 30 calendar days.")
    doc.add_paragraph("Payment shall be settled within 30 calendar days.")

    # Segment for fuzzy TM match (85-99% band)
    doc.add_paragraph("The contractor must deliver monthly financial statements.")

    # Internal untranslated repetition x2 (1st -> no_match, 2nd -> repetitions)
    doc.add_paragraph("Disputes shall be referred to Kabul commercial arbitration.")
    doc.add_paragraph("Disputes shall be referred to Kabul commercial arbitration.")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_release2_authz_org_isolation_and_db_constraints(tmp_path: Path) -> None:
    """Verify unauthenticated 401s, cross-org 404 isolation, RBAC, and DB check constraints on Release 2 features."""
    pw = "Release2Hardened!2026"
    settings = Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / 'r2_authz.db').as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / "artifacts",
        session_secret="00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=pw,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        pm_headers = _login_headers(client, "pm@tmu.local", pw)
        tr_headers = _login_headers(client, "translator@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_headers,
            json={
                "name": "Org A Confidential Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        project_id = proj["id"]

        upload = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_headers,
            files={
                "file": (
                    "agreement.docx",
                    _make_release2_docx(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert upload.status_code == 201, upload.text
        doc_id = upload.json()["id"]

        # 1. Unauthenticated requests to all new Release 2 endpoints MUST return 401
        assert client.get(f"/api/v1/projects/{project_id}/resources").status_code == 401
        assert client.put(f"/api/v1/projects/{project_id}/resources", json={}).status_code == 401
        assert client.get(f"/api/v1/projects/{project_id}/concordance?q=Payment").status_code == 401
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/quick-term",
                json={"source_term": "Clause", "target_term": "ماده"},
            ).status_code
            == 401
        )
        assert client.get(f"/api/v1/documents/{doc_id}/analysis").status_code == 401
        assert client.post(f"/api/v1/documents/{doc_id}/pretranslate", json={}).status_code == 401
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/replace",
                json={"find_text": "Clause", "replace_text": "Article"},
            ).status_code
            == 401
        )

        # 2. Translator cannot mutate project resource cascade (403 RBAC)
        tr_put = client.put(
            f"/api/v1/projects/{project_id}/resources",
            headers=tr_headers,
            json={"tm_bindings": []},
        )
        assert tr_put.status_code == 403

        # 3. Provision a second organisation & PM user; verify strict cross-organisation isolation
        engine = create_db_engine(settings.database_url)
        with Session(engine) as db:
            org_b = Organisation(id="org-external-b", slug="org-b", name="External Org B")
            user_b = User(
                id="usr-pm-org-b",
                organisation_id=org_b.id,
                email="pm@orgb.local",
                display_name="External PM",
                role="pm",
                password_hash=hash_password(pw),
                is_active=True,
            )
            db.add_all([org_b, user_b])
            db.commit()

        org_b_headers = _login_headers(client, "pm@orgb.local", pw)
        org_b_tm = client.post(
            "/api/v1/tms",
            headers=org_b_headers,
            json={"name": "Org B Private TM", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert org_b_tm.status_code == 201
        org_b_tm_id = org_b_tm.json()["id"]

        # Org B user cannot read or mutate Org A's project or document endpoints
        assert (
            client.get(f"/api/v1/projects/{project_id}/resources", headers=org_b_headers).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/projects/{project_id}/concordance?q=Clause", headers=org_b_headers
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/projects/{project_id}/quick-term",
                headers=org_b_headers,
                json={"source_term": "Clause", "target_term": "ماده"},
            ).status_code
            == 404
        )
        assert (
            client.get(f"/api/v1/documents/{doc_id}/analysis", headers=org_b_headers).status_code
            in (403, 404)
        )
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/pretranslate", headers=org_b_headers, json={}
            ).status_code
            in (403, 404)
        )
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/replace",
                headers=org_b_headers,
                json={"find_text": "1", "replace_text": "2"},
            ).status_code
            in (403, 404)
        )

        # Org A PM cannot bind Org B's TM onto Org A's project
        cross_bind = client.put(
            f"/api/v1/projects/{project_id}/resources",
            headers=pm_headers,
            json={
                "tm_bindings": [
                    {"tm_id": org_b_tm_id, "priority": 1, "is_writable": False, "penalty": 0}
                ]
            },
        )
        assert cross_bind.status_code == 404

        # 4. DB-level CheckConstraint on project_tm_bindings.penalty (0 <= penalty <= 30)
        with Session(engine) as db:
            with pytest.raises(IntegrityError):
                db.add(
                    ProjectTmBinding(
                        project_id=project_id,
                        tm_id=org_b_tm_id,
                        priority=99,
                        is_writable=False,
                        penalty=45,
                    )
                )
                db.flush()
            db.rollback()
        engine.dispose()


def test_release2_multi_tm_tb_cascade_leverage_pretranslate_replace_qa_and_conflict(
    tmp_path: Path,
) -> None:
    """End-to-end verification of all 4 Release 2 Increment 1 pillars and DOCX roundtrip fidelity."""
    pw = "Release2Enterprise!2026"
    settings = Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / 'r2_workflow.db').as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / "artifacts",
        session_secret="abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=pw,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        pm_headers = _login_headers(client, "pm@tmu.local", pw)
        tr_headers = _login_headers(client, "translator@tmu.local", pw)
        rev_headers = _login_headers(client, "reviewer@tmu.local", pw)

        # 1. Create Project (auto-creates primary TM + primary Termbase)
        proj = client.post(
            "/api/v1/projects",
            headers=pm_headers,
            json={
                "name": "Enterprise Release 2 Dari Localization",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "domain": "legal",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        project_id = proj["id"]
        primary_tm_id = proj["primary_tm_id"]
        primary_tb_id = proj["primary_termbase_id"]
        assert len(proj["resource_bindings"]["tm_bindings"]) == 1
        assert len(proj["resource_bindings"]["termbase_bindings"]) == 1

        # 2. Create a Reference Secondary TM (read-only, 4% penalty) + Secondary Termbase
        ref_tm = client.post(
            "/api/v1/tms",
            headers=pm_headers,
            json={
                "name": "Ministry Legacy Reference TM",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "domain": "legal",
            },
        ).json()
        ref_tm_id = ref_tm["id"]

        # Seed Reference TM via TMX import:
        # - Exact text for "Payment shall be settled within 30 calendar days." (with 4% penalty -> 96% score!)
        # - Fuzzy text for "The contractor must deliver annual financial statements."
        # - Tag-incomplete text for "Clause 1 governs Section 1 obligations under https://portal.tmu.gov.af."
        tmx_payload = """<?xml version="1.0" encoding="UTF-8"?>
<tmx version="1.4">
  <header creationtool="VeritasCAT" srclang="en-US" adminlang="en" datatype="PlainText" segtype="sentence"/>
  <body>
    <tu>
      <tuv xml:lang="en-US"><seg>Cross-Border Procurement Agreement</seg></tuv>
      <tuv xml:lang="fa-AF"><seg>موافقتنامه تدارکات فرامرزی</seg></tuv>
    </tu>
    <tu>
      <tuv xml:lang="en-US"><seg>The contractor must deliver annual financial statements.</seg></tuv>
      <tuv xml:lang="fa-AF"><seg>قراردادی باید صورت‌های مالی سالانه را تسلیم نماید.</seg></tuv>
    </tu>
  </body>
</tmx>"""
        imp = client.post(
            f"/api/v1/tms/{ref_tm_id}/import-tmx",
            headers=pm_headers,
            files={"file": ("legacy.tmx", tmx_payload.encode("utf-8"), "application/x-tmx+xml")},
        )
        assert imp.status_code == 200, imp.text

        # Seed Primary TM with 100% exact match for repeated segment
        primary_tmx = """<?xml version="1.0" encoding="UTF-8"?>
<tmx version="1.4">
  <header creationtool="VeritasCAT" srclang="en-US" adminlang="en" datatype="PlainText" segtype="sentence"/>
  <body>
    <tu>
      <tuv xml:lang="en-US"><seg>Payment shall be settled within 30 calendar days.</seg></tuv>
      <tuv xml:lang="fa-AF"><seg>پرداخت باید در ظرف ۳۰ روز تقویمی تصفیه گردد.</seg></tuv>
    </tu>
  </body>
</tmx>"""
        assert (
            client.post(
                f"/api/v1/tms/{primary_tm_id}/import-tmx",
                headers=pm_headers,
                files={"file": ("primary.tmx", primary_tmx.encode("utf-8"), "application/x-tmx+xml")},
            ).status_code
            == 200
        )

        # Create Secondary Termbase and add a forbidden term
        sec_tb = client.post(
            "/api/v1/termbases",
            headers=pm_headers,
            json={"name": "Regulatory Do-Not-Use Glossary"},
        ).json()
        sec_tb_id = sec_tb["id"]
        assert (
            client.post(
                f"/api/v1/termbases/{sec_tb_id}/concepts",
                headers=pm_headers,
                json={
                    "domain": "legal",
                    "definition": "Prohibited informal loanword",
                    "terms": [
                        {"locale": "en-US", "term_text": "Procurement", "status": "preferred"},
                        {"locale": "fa-AF", "term_text": "خریداری غیررسمی", "status": "forbidden"},
                    ],
                },
            ).status_code
            == 201
        )

        # Attach both TMs and both Termbases to the Project Cascade
        cascade_res = client.put(
            f"/api/v1/projects/{project_id}/resources",
            headers=pm_headers,
            json={
                "tm_bindings": [
                    {"tm_id": primary_tm_id, "priority": 1, "is_writable": True, "penalty": 0},
                    {"tm_id": ref_tm_id, "priority": 2, "is_writable": False, "penalty": 4},
                ],
                "termbase_bindings": [
                    {"termbase_id": primary_tb_id, "priority": 1},
                    {"termbase_id": sec_tb_id, "priority": 2},
                ],
            },
        )
        assert cascade_res.status_code == 200, cascade_res.text
        bindings_body = cascade_res.json()
        assert len(bindings_body["tm_bindings"]) == 2
        assert bindings_body["tm_bindings"][1]["penalty"] == 4
        assert bindings_body["tm_bindings"][1]["is_writable"] is False
        assert len(bindings_body["termbase_bindings"]) == 2

        # 3. Translator adds Quick Term directly from CAT workflow
        quick_res = client.post(
            f"/api/v1/projects/{project_id}/quick-term",
            headers=tr_headers,
            json={
                "source_term": "Procurement",
                "target_term": "تدارکات",
                "status": "preferred",
                "domain": "legal",
                "definition": "Official public procurement term",
                "note": "Mandatory in government contracts",
            },
        )
        assert quick_res.status_code == 201, quick_res.text

        # 4. Upload DOCX and verify TM Leverage Analysis
        doc_res = client.post(
            f"/api/v1/projects/{project_id}/documents",
            headers=pm_headers,
            files={
                "file": (
                    "procurement_v1.docx",
                    _make_release2_docx(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert doc_res.status_code == 201, doc_res.text
        doc_id = doc_res.json()["id"]

        analysis = client.get(f"/api/v1/documents/{doc_id}/analysis", headers=tr_headers)
        assert analysis.status_code == 200, analysis.text
        ab = analysis.json()
        assert ab["total_segments"] == 7
        band_map = {b["band"]: b for b in ab["bands"]}
        # Seg 1 ("Cross-Border Procurement Agreement") hits ref_tm (100 - 4 penalty = 96% -> fuzzy_95_99 band)
        assert band_map["fuzzy_95_99"]["segments"] >= 1
        # Seg 3 & 4 ("Payment shall be settled...") hit primary_tm (100% exact x2), Seg 6 & 7 have 1 internal repetition!
        assert band_map["exact_100"]["segments"] == 2
        assert band_map["repetitions"]["segments"] == 1
        assert ab["tm_leverage_pct"] > 0

        # 5. Verify Segment Assistance: Multi-TB span recognition + Multi-TM penalized score + word diff tokens
        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_headers).json()["items"]
        assert len(segs) == 7
        seg1, seg2, seg3, seg4, seg5, seg6, seg7 = segs
        assert seg3["repetition_count"] == 2
        assert seg4["repetition_count"] == 2
        assert seg6["repetition_count"] == 2
        assert seg7["repetition_count"] == 2

        assist_seg1 = client.get(
            f"/api/v1/segments/{seg1['id']}/assistance", headers=tr_headers
        ).json()
        # Both termbases should surface hits for "Procurement" with exact character spans!
        assert len(assist_seg1["term_hits"]) == 2
        for th in assist_seg1["term_hits"]:
            assert len(th["spans"]) >= 1
            start_idx, end_idx = th["spans"][0]
            assert seg1["source_plain"][start_idx:end_idx] == "Procurement"
        # Reference TM match has 4% penalty applied (100 - 4 = 96)
        assert assist_seg1["tm_matches"][0]["score"] == 96
        assert assist_seg1["tm_matches"][0]["penalty_applied"] == 4
        assert assist_seg1["tm_matches"][0]["tm_name"] == "Ministry Legacy Reference TM"

        # Seg 5 ("The contractor must deliver monthly financial statements.") fuzzy matches "...annual..." with word diff tokens!
        assist_seg5 = client.get(
            f"/api/v1/segments/{seg5['id']}/assistance", headers=tr_headers
        ).json()
        assert len(assist_seg5["tm_matches"]) >= 1
        diff_ops = {tok["op"]: tok["text"] for tok in assist_seg5["tm_matches"][0]["diff_tokens"]}
        assert "delete" in diff_ops and "annual" in diff_ops["delete"]
        assert "insert" in diff_ops and "monthly" in diff_ops["insert"]

        # 6. Multi-TM Bidirectional Concordance (Source & Dari RTL Target)
        conc_src = client.get(
            f"/api/v1/projects/{project_id}/concordance",
            headers=tr_headers,
            params={"q": "Procurement", "side": "source"},
        )
        assert conc_src.status_code == 200
        assert conc_src.json()["count"] >= 1
        assert conc_src.json()["items"][0]["tm_name"] == "Ministry Legacy Reference TM"

        conc_tgt = client.get(
            f"/api/v1/projects/{project_id}/concordance",
            headers=tr_headers,
            params={"q": "تصفیه", "side": "target"},
        )
        assert conc_tgt.status_code == 200
        assert conc_tgt.json()["count"] >= 1
        assert "تصفیه" in conc_tgt.json()["items"][0]["target_text"]

        # 7. Batch Pre-Translation (95%+ threshold): confirms 100% exact + propagates repetition, saves 96% penalized as draft
        pre_res = client.post(
            f"/api/v1/documents/{doc_id}/pretranslate",
            headers=tr_headers,
            json={"min_score": 95, "confirm_exact": True, "propagate_repetitions": True},
        )
        assert pre_res.status_code == 200, pre_res.text
        pb = pre_res.json()
        assert pb["segments_pretranslated"] == 3  # seg1 (96% draft) + seg3 & seg4 (100% confirmed)
        assert pb["confirmed_count"] == 2
        assert pb["draft_count"] == 1

        # Verify Segment Filters: origin=tm & repetitions_only=true
        tm_filtered = client.get(
            f"/api/v1/documents/{doc_id}/segments",
            headers=tr_headers,
            params={"origin": "tm"},
        ).json()
        assert tm_filtered["matched_count"] == 3
        assert tm_filtered["total_in_document"] == 7

        rep_filtered = client.get(
            f"/api/v1/documents/{doc_id}/segments",
            headers=tr_headers,
            params={"repetitions_only": True},
        ).json()
        assert rep_filtered["matched_count"] == 4

        # 8. Save Seg 2 with inline tags (<g1>...</g1>) and test AST Tag-Safe Find & Replace!
        seg2_fresh = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_headers).json()[
            "items"
        ][1]
        assert "<g1>" in seg2_fresh["source_text"] and "</g1>" in seg2_fresh["source_text"]
        save_seg2 = client.put(
            f"/api/v1/segments/{seg2_fresh['id']}/target",
            headers=tr_headers,
            json={
                "target_text": "ماده 1 مکلفیت‌های <g1>بخش 1</g1> را تحت https://portal.tmu.gov.af تنظیم می‌کند.",
                "status": "confirmed",
                "based_on_revision_no": seg2_fresh["current_revision_no"],
                "idempotency_key": "seg2-init-1",
            },
        )
        assert save_seg2.status_code == 200, save_seg2.text

        # Reference TM (is_writable=False) MUST NOT have been written to when seg2 was confirmed!
        ref_entries = client.get(f"/api/v1/tms/{ref_tm_id}/entries", headers=pm_headers).json()
        assert ref_entries["total"] == 2

        # Replace "1" -> "اول" in target: AST tag-safe replace MUST replace plain-text "1"s while keeping <g1> and </g1> intact!
        rep_preview = client.post(
            f"/api/v1/documents/{doc_id}/replace",
            headers=tr_headers,
            json={
                "find_text": "1",
                "replace_text": "اول",
                "search_in": "target",
                "segment_ids": [seg2_fresh["id"]],
                "preview_only": True,
                "keep_confirmed": True,
            },
        ).json()
        assert rep_preview["matches_found"] == 2
        assert "<g1>بخش اول</g1>" in rep_preview["items"][0]["preview_after_tagged"]

        rep_exec = client.post(
            f"/api/v1/documents/{doc_id}/replace",
            headers=tr_headers,
            json={
                "find_text": "1",
                "replace_text": "اول",
                "search_in": "target",
                "segment_ids": [seg2_fresh["id"]],
                "preview_only": False,
                "keep_confirmed": False,
            },
        )
        assert rep_exec.status_code == 200, rep_exec.text
        assert rep_exec.json()["replacements_made"] == 2
        seg2_after_replace = client.get(
            f"/api/v1/documents/{doc_id}/segments", headers=tr_headers
        ).json()["items"][1]
        assert (
            seg2_after_replace["target_text"]
            == "ماده اول مکلفیت‌های <g1>بخش اول</g1> را تحت https://portal.tmu.gov.af تنظیم می‌کند."
        )

        # 9. Verify Rich 3-Way 409 REVISION_CONFLICT Details Payload
        stale_conflict = client.put(
            f"/api/v1/segments/{seg2_fresh['id']}/target",
            headers=tr_headers,
            json={
                "target_text": "نسخه موازی ترجمه‌شده",
                "status": "draft",
                "based_on_revision_no": seg2_fresh["current_revision_no"],  # stale!
                "idempotency_key": "seg2-stale-attempt",
            },
        )
        assert stale_conflict.status_code == 409
        cdet = stale_conflict.json()["diagnostics"]
        assert cdet["based_on_revision_no"] == seg2_fresh["current_revision_no"]
        assert cdet["current_revision_no"] == seg2_after_replace["current_revision_no"]
        assert "<g1>بخش اول</g1>" in cdet["current_target_text"]
        assert cdet["attempted_target_text"] == "نسخه موازی ترجمه‌شده"

        # 10. Configurable Project QA Profile: switch project to "strict" (URLs & Numbers become blocking errors!)
        patch_qa = client.patch(
            f"/api/v1/projects/{project_id}",
            headers=pm_headers,
            json={
                "qa_settings": {
                    "preset": "strict",
                    "urls_emails_severity": "error",
                    "numbers_severity": "error",
                    "repeated_words_severity": "warning",
                    "brackets_severity": "error",
                }
            },
        )
        assert patch_qa.status_code == 200
        assert patch_qa.json()["qa_settings"]["preset"] == "strict"

        # Attempt to confirm Seg 2 with corrupted URL and unbalanced bracket -> MUST be blocked (422 QA_BLOCKED)!
        blocked_strict = client.put(
            f"/api/v1/segments/{seg2_fresh['id']}/target",
            headers=tr_headers,
            json={
                "target_text": "ماده 1 مکلفیت‌های <g1>(بخش 1</g1> را تحت https://wrong.example.org تنظیم می‌کند.",
                "status": "confirmed",
                "based_on_revision_no": seg2_after_replace["current_revision_no"],
                "idempotency_key": "seg2-strict-qa-check",
            },
        )
        assert blocked_strict.status_code == 422
        finding_codes = {
            f["rule_id"] for f in blocked_strict.json()["diagnostics"]["blocking_issues"]
        }
        assert "url_email.mismatch" in finding_codes
        assert "punctuation.unbalanced_brackets" in finding_codes

        # Restore valid URL, balanced brackets, and matching numbers on Seg 2 & confirm all remaining segments
        seg2_latest = client.get(
            f"/api/v1/documents/{doc_id}/segments", headers=tr_headers
        ).json()["items"][1]
        ok_strict = client.put(
            f"/api/v1/segments/{seg2_fresh['id']}/target",
            headers=tr_headers,
            json={
                "target_text": "ماده ۱ مکلفیت‌های <g1>(بخش ۱)</g1> را تحت https://portal.tmu.gov.af تنظیم می‌کند.",
                "status": "confirmed",
                "based_on_revision_no": seg2_latest["current_revision_no"],
                "idempotency_key": "seg2-strict-valid",
            },
        )
        assert ok_strict.status_code == 200, ok_strict.text

        # Confirm Seg 1 (with preferred term تدارکات) and Seg 5, add comment on Seg 5 to test has_comments filter
        all_now = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_headers).json()[
            "items"
        ]
        assert (
            client.put(
                f"/api/v1/segments/{all_now[0]['id']}/target",
                headers=tr_headers,
                json={
                    "target_text": "موافقتنامه تدارکات فرامرزی",
                    "status": "confirmed",
                    "based_on_revision_no": all_now[0]["current_revision_no"],
                    "idempotency_key": "seg1-confirm",
                },
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"/api/v1/segments/{all_now[4]['id']}/target",
                headers=tr_headers,
                json={
                    "target_text": "قراردادی باید صورت‌های مالی ماهانه را تسلیم نماید.",
                    "status": "confirmed",
                    "based_on_revision_no": all_now[4]["current_revision_no"],
                    "idempotency_key": "seg5-confirm",
                },
            ).status_code
            == 200
        )
        # Confirm Seg 6 with propagate_repetitions=True -> auto-confirms Seg 7!
        seg6_save = client.put(
            f"/api/v1/segments/{all_now[5]['id']}/target",
            headers=tr_headers,
            json={
                "target_text": "منازعات باید به حکمیت تجارتی کابل ارجاع گردد.",
                "status": "confirmed",
                "based_on_revision_no": all_now[5]["current_revision_no"],
                "idempotency_key": "seg6-confirm-prop",
                "propagate_repetitions": True,
            },
        )
        assert seg6_save.status_code == 200
        assert all_now[6]["id"] in seg6_save.json()["propagated_segment_ids"]
        # Confirm Seg 7 explicitly if propagate saved as translated, or verify status
        seg7_latest = client.get(
            f"/api/v1/documents/{doc_id}/segments", headers=tr_headers
        ).json()["items"][6]
        if seg7_latest["status"] != "confirmed":
            assert (
                client.put(
                    f"/api/v1/segments/{seg7_latest['id']}/target",
                    headers=tr_headers,
                    json={
                        "target_text": seg7_latest["target_text"],
                        "status": "confirmed",
                        "based_on_revision_no": seg7_latest["current_revision_no"],
                        "idempotency_key": "seg7-confirm",
                    },
                ).status_code
                == 200
            )
        assert (
            client.post(
                f"/api/v1/segments/{all_now[4]['id']}/comments",
                headers=rev_headers,
                json={"body": "Verified monthly financial statement terminology."},
            ).status_code
            == 201
        )

        commented = client.get(
            f"/api/v1/documents/{doc_id}/segments",
            headers=tr_headers,
            params={"has_comments": True},
        ).json()
        assert commented["matched_count"] == 1
        assert commented["items"][0]["id"] == all_now[4]["id"]

        # 11. Export Final DOCX and verify intact OOXML roundtrip
        exp_res = client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=pm_headers,
            json={"allow_unconfirmed": False},
        )
        assert exp_res.status_code == 200, exp_res.text
        dl_url = exp_res.json()["download_url"]
        dl_bytes = client.get(dl_url, headers=pm_headers)
        assert dl_bytes.status_code == 200
        exported_doc = PythonDocx(io.BytesIO(dl_bytes.content))
        exported_text = "\n".join(p.text for p in exported_doc.paragraphs)
        assert "موافقتنامه تدارکات فرامرزی" in exported_text
        assert "https://portal.tmu.gov.af" in exported_text
        assert "پرداخت باید در ظرف ۳۰ روز تقویمی تصفیه گردد." in exported_text
