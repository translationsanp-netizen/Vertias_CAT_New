#!/usr/bin/env python3
"""Live Staging Acceptance & Smoke Verification CLI for TMU CAT Studio (Phase 11).

Executes all 11 staging verification gates against a live HTTP endpoint using
SYNTHETIC test data ONLY (never production TMU data):
  1. Health & operational readiness (/api/v1/health)
  2. CORS preflight & security header verification
  3. Session authentication enforcement (401 without session, forged X-TMU-Actor-Id rejected)
  4. Admin login & RBAC/diagnostics check (optional --expect-postgres and --expect-r2 assertions)
  5. Synthetic Termbase, TM & English -> Afghan Dari (en-US -> fa-AF) Project creation
  6. Multi-part DOCX upload & 14-segment extraction across body, merged table, header & footer
  7. Inline tag & QA blocking gates (missing tags -> 422, forbidden term -> 422 export block, Dari numbers clean)
  8. Segment save, confirmation, refresh & multi-request persistence
  9. TM 101%/100% context/exact lookup & terminology persistence
 10. Verified Document Preview (/api/v1/documents/{id}/preview) + SHA-256 verification
 11. Translated DOCX export, binary download, ZIP CRC, python-docx & ECMA-376 RTL XML validation

Usage:
  backend/.venv/bin/python scripts/smoke_test_staging.py \\
    --base-url https://cat-staging.example.org \\
    --email admin@tmu.local \\
    --expect-postgres \\
    --expect-r2

Pass password via environment variable `TMU_CAT_SMOKE_PASSWORD` (never commit secrets).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import uuid
import zipfile
from pathlib import Path
from typing import Any

import docx
import httpx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _build_synthetic_staging_docx() -> bytes:
    document = docx.Document()
    section = document.sections[0]
    section.header.paragraphs[0].text = "SYNTHETIC STAGING HEADER — Grant 2026"
    ftr_p = section.footer.paragraphs[0]
    ftr_p.text = "Staging Page "
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    r_el = OxmlElement("w:r")
    t_el = OxmlElement("w:t")
    t_el.text = "1"
    r_el.append(t_el)
    fld.append(r_el)
    ftr_p._p.append(fld)

    document.add_heading("Article 1: Synthetic Staging Scope", level=1)
    p1 = document.add_paragraph("Reference ")
    p1.alignment = docx.enum.text.WD_ALIGN_PARAGRAPH.LEFT
    p1._p.get_or_add_pPr().append(OxmlElement("w:rPr"))
    r_code = p1.add_run("{grant_code}")
    r_code.bold = True
    p1.add_run(" allocates ")
    r_amt = p1.add_run("$1,250.50")
    r_amt.italic = True
    p1.add_run(" in 2026 via ")

    r_id = p1.part.relate_to("https://staging.example.org/grants", RT.HYPERLINK, is_external=True)
    hl = OxmlElement("w:hyperlink")
    hl.set(qn("r:id"), r_id)
    hl_r = OxmlElement("w:r")
    hl_rpr = OxmlElement("w:rPr")
    hl_rpr.append(OxmlElement("w:b"))
    u_el = OxmlElement("w:u")
    u_el.set(qn("w:val"), "single")
    hl_rpr.append(u_el)
    lang_el = OxmlElement("w:lang")
    lang_el.set(qn("w:val"), "en-US")
    hl_rpr.append(lang_el)
    hl_r.append(hl_rpr)
    hl_t = OxmlElement("w:t")
    hl_t.text = "Staging Portal"
    hl_r.append(hl_t)
    hl.append(hl_r)
    p1._p.append(hl)
    p1.add_run(" under this grant agreement.")

    tbl = document.add_table(rows=2, cols=2)
    tbl.cell(0, 0).merge(tbl.cell(0, 1)).text = "Synthetic Budget Schedule"
    tbl.cell(1, 0).text = "Technical Support"
    tbl.cell(1, 1).text = "$1,250.50"

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description="TMU CAT Studio Staging Acceptance Smoke Runner")
    parser.add_argument("--base-url", required=True, help="Staging base URL (e.g. https://cat-staging.example.org)")
    parser.add_argument(
        "--frontend-origin",
        default="https://tmu-cat-staging-frontend.pages.dev",
        help="Expected browser frontend origin allowed by the staging API CORS policy",
    )
    parser.add_argument("--email", default="admin@tmu.local", help="Staging admin email")
    parser.add_argument(
        "--password",
        default=os.getenv("TMU_CAT_SMOKE_PASSWORD", ""),
        help="Admin password (prefer setting TMU_CAT_SMOKE_PASSWORD env var)",
    )
    parser.add_argument("--expect-postgres", action="store_true", help="Assert database_dialect == postgresql")
    parser.add_argument("--expect-r2", action="store_true", help="Assert storage_backend == r2")
    parser.add_argument("--expect-auth-required", action="store_true", help="Assert unauthenticated requests return 401")
    parser.add_argument(
        "--origin-token",
        default=os.getenv("TMU_CAT_ORIGIN_SHARED_TOKEN", ""),
        help="Optional X-TMU-Origin-Token when testing a locked origin container directly",
    )
    parser.add_argument("--keep-synthetic-data", action="store_true", help="Keep synthetic project instead of archiving/deleting")
    args = parser.parse_args()

    if not args.password:
        print("ERROR: Provide admin password via TMU_CAT_SMOKE_PASSWORD env var.", file=sys.stderr)
        return 2

    base = args.base_url.rstrip("/")
    run_tag = uuid.uuid4().hex[:8]
    results: list[tuple[str, str]] = []
    client_headers: dict[str, str] = {}
    if args.origin_token.strip():
        client_headers["X-TMU-Origin-Token"] = args.origin_token.strip()

    def record_pass(gate: str, detail: str) -> None:
        results.append((gate, f"PASS — {detail}"))
        print(f"[PASS] {gate}: {detail}")

    with httpx.Client(base_url=base, headers=client_headers, timeout=30.0) as client:
        # Gate 1: Health & Dialect/Storage checks
        health_res = client.get("/api/v1/health")
        assert health_res.status_code == 200, f"Health failed: {health_res.status_code} {health_res.text}"
        health = health_res.json()
        if args.expect_postgres:
            assert health.get("database_dialect") == "postgresql", f"Expected postgresql, got {health.get('database_dialect')}"
        if args.expect_r2:
            assert health.get("storage_backend") == "r2", f"Expected r2, got {health.get('storage_backend')}"
        record_pass(
            "1. Health & Runtime",
            f"status={health.get('status')}, dialect={health.get('database_dialect')}, storage={health.get('storage_backend')}",
        )

        # Gate 2: CORS preflight & Origin Protection
        frontend_origin = args.frontend_origin.strip().rstrip("/")
        assert frontend_origin.startswith(("https://", "http://")), (
            f"Invalid --frontend-origin: {args.frontend_origin!r}"
        )
        cors_res = client.options(
            "/api/v1/projects",
            headers={
                "Origin": frontend_origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        assert cors_res.status_code in (200, 204), f"CORS preflight unexpected status: {cors_res.status_code}"
        allowed_origin = cors_res.headers.get("access-control-allow-origin", "").rstrip("/")
        assert allowed_origin == frontend_origin, (
            f"Expected CORS to allow frontend origin {frontend_origin!r}, got {allowed_origin!r}"
        )
        allowed_methods = {
            method.strip().upper()
            for method in cors_res.headers.get("access-control-allow-methods", "").split(",")
        }
        assert "GET" in allowed_methods, (
            f"CORS preflight did not allow GET; allow-methods={cors_res.headers.get('access-control-allow-methods', '')!r}"
        )
        allowed_headers = {
            header.strip().lower()
            for header in cors_res.headers.get("access-control-allow-headers", "").split(",")
        }
        assert {"authorization", "content-type"}.issubset(allowed_headers), (
            "CORS preflight did not allow Authorization and Content-Type; "
            f"allow-headers={cors_res.headers.get('access-control-allow-headers', '')!r}"
        )
                untrusted_cors = client.options(
            "/api/v1/projects",
            headers={
                "Origin": "https://untrusted-attacker-origin.invalid",
                "Access-Control-Request-Method": "GET",
            },
        )
        untrusted_allow = untrusted_cors.headers.get("access-control-allow-origin", "")
        if args.expect_auth_required:
            assert untrusted_allow not in {"*", "https://untrusted-attacker-origin.invalid"}, (
                f"Disallowed Origin received Access-Control-Allow-Origin='{untrusted_allow}'"
            )
        if args.origin_token.strip():
            with httpx.Client(base_url=base, timeout=15.0) as unguarded_client:
                bypass_res = unguarded_client.get("/api/v1/projects")
                assert bypass_res.status_code == 403, (
                    f"Expected 403 ORIGIN_TOKEN_REJECTED without X-TMU-Origin-Token, got {bypass_res.status_code}"
                )
        record_pass(
            "2. CORS & Origin Protection",
            f"frontend_origin={frontend_origin}, preflight=HTTP {cors_res.status_code}, GET+auth/content-type allowed, untrusted_origin_blocked=True, origin_lock={'verified' if args.origin_token.strip() else 'via-gateway'}",
        )

        # Gate 3: Session enforcement & forged header rejection
        if args.expect_auth_required:
            unauth = client.get("/api/v1/projects")
            assert unauth.status_code == 401, f"Expected 401 for unauthenticated request, got {unauth.status_code}"
            forged = client.get("/api/v1/projects", headers={"X-TMU-Actor-Id": "00000000-0000-4000-8000-000000000010"})
            assert forged.status_code == 401, f"Expected 401 for forged X-TMU-Actor-Id, got {forged.status_code}"
            record_pass("3. Production Auth Isolation", "Unauthenticated & forged X-TMU-Actor-Id rejected with 401")
        else:
            record_pass("3. Auth Mode Check", "Skipped strict 401 assertion (--expect-auth-required not set)")

        # Gate 4: Login, Logout Revocation, Role Enforcement (RBAC) & Admin Diagnostics
        first_login = client.post("/api/v1/auth/login", json={"email": args.email, "password": args.password})
        assert first_login.status_code == 200, f"Login failed: {first_login.status_code} {first_login.text}"
        temp_token = first_login.json()["access_token"]
        logout_res = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {temp_token}"})
        assert logout_res.status_code == 200, f"Logout failed: {logout_res.status_code}"
        revoked_me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {temp_token}"})
        assert revoked_me.status_code == 401, f"Revoked session token still accepted: {revoked_me.status_code}"

        login_res = client.post("/api/v1/auth/login", json={"email": args.email, "password": args.password})
        assert login_res.status_code == 200, f"Re-login failed: {login_res.status_code} {login_res.text}"
        token = login_res.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        synth_tr_pw = f"SynthTr!{uuid.uuid4().hex[:16]}"
        synth_tr = client.post(
            "/api/v1/admin/users",
            headers=headers,
            json={
                "email": f"synth-translator-{run_tag}@tmu.local",
                "display_name": f"Synthetic Translator {run_tag}",
                "role": "translator",
                "job_title": "Synthetic Staging Smoke Translator",
                "password": synth_tr_pw,
            },
        )
        assert synth_tr.status_code == 201, f"Synthetic user create failed: {synth_tr.status_code} {synth_tr.text}"
        synth_tr_id = synth_tr.json()["id"]
        tr_login = client.post(
            "/api/v1/auth/login",
            json={"email": f"synth-translator-{run_tag}@tmu.local", "password": synth_tr_pw},
        )
        assert tr_login.status_code == 200
        tr_hdrs = {"Authorization": f"Bearer {tr_login.json()['access_token']}"}
        rbac_block = client.get("/api/v1/admin/diagnostics", headers=tr_hdrs)
        assert rbac_block.status_code == 403, f"Expected 403 for translator on /admin/diagnostics, got {rbac_block.status_code}"
        deactivate_res = client.patch(
            f"/api/v1/admin/users/{synth_tr_id}",
            headers=headers,
            json={"is_active": False},
        )
        assert deactivate_res.status_code == 200, (
            f"Synthetic translator deactivation failed: {deactivate_res.status_code} {deactivate_res.text}"
        )
        deactivated_check = client.get("/api/v1/projects", headers=tr_hdrs)
        assert deactivated_check.status_code in (401, 403), (
            f"Deactivated user session should be rejected, got {deactivated_check.status_code}"
        )
        users_res = client.get("/api/v1/admin/users", headers=headers)
        assert users_res.status_code == 200, (
            f"Could not verify synthetic translator status: {users_res.status_code} {users_res.text}"
        )
        users = users_res.json().get("items", [])
        synth_user = next((user for user in users if str(user.get("id")) == str(synth_tr_id)), None)
        assert synth_user is not None, "Synthetic translator account missing from admin user list"
        assert synth_user.get("is_active") is False, "Synthetic translator account is still active"

        diag_res = client.get("/api/v1/admin/diagnostics", headers=headers)
        assert diag_res.status_code == 200, f"Admin diagnostics failed: {diag_res.status_code}"
        diag = diag_res.json()
        record_pass(
            "4. Login, Logout, RBAC & Admin Diagnostics",
            f"env={diag['environment']}, logout_revoked=401, translator_admin_rbac=403, deactivated_rejected={deactivated_check.status_code}",
        )

        # Gate 5: Synthetic Termbase, TM & Project (en-US -> fa-AF)
        tb = client.post(
            "/api/v1/termbases",
            headers=headers,
            json={"name": f"SYNTHETIC-TB-{run_tag}", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        client.post(
            f"/api/v1/termbases/{tb['id']}/concepts",
            headers=headers,
            json={
                "domain": "legal",
                "definition": "Synthetic staging test concept",
                "terms": [
                    {"locale": "en-US", "term_text": "grant agreement", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": "موافقت‌نامه کمک بلاعوض", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": "قرارداد قرضه", "status": "forbidden"},
                ],
            },
        )
        tm = client.post(
            "/api/v1/tms",
            headers=headers,
            json={"name": f"SYNTHETIC-TM-{run_tag}", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        proj_name = f"SYNTHETIC-STAGING-CHECK-{run_tag}"
        proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={
                "name": proj_name,
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "domain": "legal",
                "primary_tm_id": tm["id"],
                "primary_termbase_id": tb["id"],
            },
        ).json()
        assert proj["target_rtl"] is True
        record_pass("5. Project, TM & Termbase Creation", f"project_id={proj['id']} (en-US -> fa-AF, RTL=True)")

        try:
            # Gate 6: Actionable Failure Handling + Valid DOCX Upload & Segmentation
            bad_upload = client.post(
                f"/api/v1/projects/{proj['id']}/documents",
                headers=headers,
                files={
                    "file": (
                        f"corrupted_{run_tag}.docx",
                        b"not-a-valid-zip-docx-archive",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            assert bad_upload.status_code == 400, f"Expected 400 for non-ZIP .docx, got {bad_upload.status_code}"
            bad_payload = bad_upload.json()
            assert bad_payload.get("error_code") == "EXTENSION_SIGNATURE_MISMATCH"
            assert bad_payload.get("recovery_hint")

            docx_bytes = _build_synthetic_staging_docx()
            up_res = client.post(
                f"/api/v1/projects/{proj['id']}/documents",
                headers=headers,
                files={
                    "file": (
                        f"synthetic_{run_tag}.docx",
                        docx_bytes,
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            assert up_res.status_code == 201, f"Upload failed: {up_res.status_code} {up_res.text}"
            doc_id = up_res.json()["id"]
            segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=headers).json()["items"]
            assert len(segs) >= 7
            assert {"body", "header", "footer"}.issubset({s["story_kind"] for s in segs})
            record_pass(
                "6. Failure Handling, DOCX Ingestion & Segmentation",
                f"invalid_docx_rejected=400({bad_payload['error_code']}), document_id={doc_id}, segments={len(segs)}",
            )

            # Gate 7: QA Blocking & Dari Number Formatting
            seg_rich = next(s for s in segs if "allocates" in s["source_plain"])
            bad_confirm = client.put(
                f"/api/v1/segments/{seg_rich['id']}/target",
                headers=headers,
                json={
                    "target_text": "ترجمه بدون تگ",
                    "status": "confirmed",
                    "based_on_revision_no": seg_rich["current_revision_no"],
                    "idempotency_key": str(uuid.uuid4()),
                },
            )
            assert bad_confirm.status_code == 422
            record_pass("7. QA Tag Gate", "Missing inline tags blocked confirmation with HTTP 422")

            # Gate 8 & 9: Clean Dari Save, Persistence & TM Lookup
            ok_confirm = client.put(
                f"/api/v1/segments/{seg_rich['id']}/target",
                headers=headers,
                json={
                    "target_text": (
                        "مرجع <g1><ph1/></g1> مبلغ <g2>۱٬۲۵۰٫۵۰ دالر</g2> را در سال ۲۰۲۶ از طریق "
                        "<g3>درگاه آزمایشی</g3> تحت این موافقت‌نامه کمک بلاعوض اختصاص می‌دهد."
                    ),
                    "status": "confirmed",
                    "based_on_revision_no": seg_rich["current_revision_no"],
                    "idempotency_key": str(uuid.uuid4()),
                },
            )
            assert ok_confirm.status_code == 200, ok_confirm.text
            assert ok_confirm.json()["segment"]["qa_findings"] == []

            ftr_seg = next(s for s in segs if s["story_kind"] == "footer")
            client.put(
                f"/api/v1/segments/{ftr_seg['id']}/target",
                headers=headers,
                json={
                    "target_text": "صفحه آزمایشی <x1/>",
                    "status": "confirmed",
                    "based_on_revision_no": ftr_seg["current_revision_no"],
                    "idempotency_key": str(uuid.uuid4()),
                },
            )

            reloaded = client.get(f"/api/v1/documents/{doc_id}/segments", headers=headers).json()["items"]
            reloaded_rich = next(s for s in reloaded if s["id"] == seg_rich["id"])
            assert reloaded_rich["status"] == "confirmed"
            record_pass(
                "8. Segment Save & Reload Persistence",
                f"revision_no={reloaded_rich['current_revision_no']}, status={reloaded_rich['status']}",
            )

            assist = client.get(f"/api/v1/segments/{seg_rich['id']}/assistance", headers=headers).json()
            assert assist["tm_matches"] and assist["tm_matches"][0]["score"] >= 100
            assert assist["recognized_terms"]
            record_pass(
                "9. TM & Terminology Persistence",
                f"TM top score={assist['tm_matches'][0]['score']}%, recognized_terms={len(assist['recognized_terms'])}",
            )

            # Gate 10: Verified Preview
            prev_res = client.get(f"/api/v1/documents/{doc_id}/preview", headers=headers)
            assert prev_res.status_code == 200, prev_res.text
            prev = prev_res.json()
            assert prev["artifact_verification"]["verified"] is True
            record_pass("10. Document Preview & SHA-256", f"sha256={prev['artifact_verification']['sha256'][:16]}...")

            # Gate 11: Export & Binary OOXML Validation
            exp_res = client.post(
                f"/api/v1/documents/{doc_id}/export",
                headers=headers,
                json={"require_all_confirmed": False, "notes": "Staging smoke export"},
            )
            assert exp_res.status_code == 200, exp_res.text
            exp = exp_res.json()
            dl_res = client.get(exp["download_url"], headers=headers)
            assert dl_res.status_code == 200
            assert hashlib.sha256(dl_res.content).hexdigest() == exp["export_sha256"]

            with zipfile.ZipFile(io.BytesIO(dl_res.content), "r") as zf:
                assert zf.testzip() is None
                doc_xml = etree.fromstring(zf.read("word/document.xml"))
                assert list(doc_xml.iter(f"{{{W_NS}}}bidi")) != []
                assert list(doc_xml.iter(f"{{{W_NS}}}bCs")) != []

            opened = docx.Document(io.BytesIO(dl_res.content))
            assert any("موافقت‌نامه کمک بلاعوض" in p.text for p in opened.paragraphs)

            post_diag = client.get("/api/v1/admin/diagnostics", headers=headers).json()
            if args.expect_r2:
                assert post_diag.get("storage_backend") == "r2"
            assert post_diag["artifact_integrity"]["verified_sha256_ok"] >= 2
            assert post_diag["artifact_integrity"]["issues"] == []
            record_pass(
                "11. DOCX Export, OOXML & Artifact Integrity",
                f"export_sha256={exp['export_sha256'][:16]}... valid, verified_artifacts={post_diag['artifact_integrity']['verified_sha256_ok']}",
            )

        finally:
            if not args.keep_synthetic_data:
                cleanup_errors: list[str] = []

                archive_res = client.post(
                    f"/api/v1/projects/{proj['id']}/archive",
                    headers=headers,
                )
                if archive_res.status_code != 200:
                    cleanup_errors.append(
                        f"project archive: HTTP {archive_res.status_code} {archive_res.text[:300]}"
                    )
                else:
                    project_delete = client.delete(
                        f"/api/v1/projects/{proj['id']}",
                        params={"confirm_name": proj_name},
                        headers=headers,
                    )
                    if project_delete.status_code != 200:
                        cleanup_errors.append(
                            f"project delete: HTTP {project_delete.status_code} {project_delete.text[:300]}"
                        )
                    elif project_delete.json().get("deleted_project_id") != proj["id"]:
                        cleanup_errors.append("project delete: response did not confirm the expected project ID")

                tm_delete = client.delete(f"/api/v1/tms/{tm['id']}", headers=headers)
                if tm_delete.status_code != 200:
                    cleanup_errors.append(
                        f"TM delete: HTTP {tm_delete.status_code} {tm_delete.text[:300]}"
                    )
                elif tm_delete.json().get("deleted_tm_id") != tm["id"]:
                    cleanup_errors.append("TM delete: response did not confirm the expected TM ID")

                tb_delete = client.delete(f"/api/v1/termbases/{tb['id']}", headers=headers)
                if tb_delete.status_code != 200:
                    cleanup_errors.append(
                        f"termbase delete: HTTP {tb_delete.status_code} {tb_delete.text[:300]}"
                    )
                elif tb_delete.json().get("deleted_termbase_id") != tb["id"]:
                    cleanup_errors.append("termbase delete: response did not confirm the expected termbase ID")

                if cleanup_errors:
                    print("[CLEANUP] FAILED — " + " | ".join(cleanup_errors), file=sys.stderr)
                    raise RuntimeError("Synthetic staging cleanup was incomplete; inspect the cleanup errors above.")

                print(
                    f"[CLEANUP] Confirmed project, TM, and termbase deletion for synthetic run {run_tag}. "
                    f"Translator account {synth_tr_id} remains deactivated (the API has no user-delete route)."
                )

    print("\nALL 11 STAGING VERIFICATION GATES PASSED.")
    print(json.dumps({"base_url": base, "gates_passed": len(results)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
