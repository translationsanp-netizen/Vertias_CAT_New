"""Full end-to-end CAT workflow test including simulated server restart and QA gate recovery."""

from __future__ import annotations

import io
from pathlib import Path

import docx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.fixtures.corpus_builder import build_comprehensive_gold_docx


def test_end_to_end_cat_workflow_with_restart_qa_gates_and_verified_docx_export(tmp_path: Path) -> None:
    db_path = tmp_path / "persistent_e2e.db"
    store_dir = tmp_path / "persistent_store"
    settings = Settings(
        database_url=f"sqlite:///{db_path.as_posix()}",
        storage_root=store_dir,
    )

    gold_docx = build_comprehensive_gold_docx(tmp_path / "client_agreement.docx")

    # ── SESSION 1: Create project, add glossary, upload real DOCX, translate, hit QA gate ──
    app_instance_1 = create_app(settings)
    with TestClient(app_instance_1) as client1:
        health = client1.get("/api/v1/health").json()
        assert health["status"] == "healthy"

        # 1. Reject malformed upload cleanly and record failed job diagnostic without breaking project
        proj = client1.post(
            "/api/v1/projects",
            json={
                "name": "TMU Legal Agreement E2E",
                "description": "Standalone E2E verification",
                "source_locale": "en-US",
                "target_locale": "fr-FR",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        proj_id = proj["id"]
        tb_id = proj["primary_termbase_id"]

        bad_up = client1.post(
            f"/api/v1/projects/{proj_id}/documents",
            files={"file": ("corrupt.docx", b"not-a-zip-archive", "application/octet-stream")},
        )
        assert bad_up.status_code == 400
        assert bad_up.json()["error_code"] == "EXTENSION_SIGNATURE_MISMATCH"

        # Verify failed upload was recorded in project jobs diagnostics cleanly
        proj_after_bad = client1.get(f"/api/v1/projects/{proj_id}").json()
        assert proj_after_bad["recent_jobs"][0]["state"] == "failed_final"
        assert proj_after_bad["recent_jobs"][0]["error_code"] == "EXTENSION_SIGNATURE_MISMATCH"

        # 2. Add terminology rule with preferred + forbidden term
        client1.post(
            f"/api/v1/termbases/{tb_id}/concepts",
            json={
                "domain": "legal",
                "definition": "Governing statutory law",
                "terms": [
                    {"locale": "en-US", "term_text": "statutory law", "status": "preferred"},
                    {"locale": "fr-FR", "term_text": "droit statutaire", "status": "preferred"},
                    {"locale": "fr-FR", "term_text": "coutume informelle", "status": "forbidden"},
                ],
            },
        )

        # 3. Upload real gold DOCX
        up_ok = client1.post(
            f"/api/v1/projects/{proj_id}/documents",
            files={"file": ("client_agreement.docx", gold_docx.read_bytes(), "application/octet-stream")},
        )
        assert up_ok.status_code == 201
        doc_id = up_ok.json()["id"]

        segs = client1.get(f"/api/v1/documents/{doc_id}/segments").json()["items"]
        assert len(segs) >= 15

        # 4. Translate Heading 1 & confirm
        s_h1 = next(s for s in segs if "Service Level Agreement" in s["source_plain"])
        r_h1 = client1.put(
            f"/api/v1/segments/{s_h1['id']}/target",
            json={
                "target_text": "Accord sur les Niveaux de Service",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "e2e-h1",
            },
        )
        assert r_h1.status_code == 200

        # 5. Attempt to confirm rich tag segment with MISSING <ph1/> and <g3> -> MUST 422!
        s_rich = next(s for s in segs if "Dr. Smith confirmed payment" in s["source_plain"])
        r_bad_confirm = client1.put(
            f"/api/v1/segments/{s_rich['id']}/target",
            json={
                "target_text": "Dr. Smith a confirmé le paiement sans balises.",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "e2e-rich-bad-confirm",
            },
        )
        assert r_bad_confirm.status_code == 422
        assert r_bad_confirm.json()["error_code"] == "CONFIRM_BLOCKED_BY_QA"

        # Save broken draft -> allowed as draft, flags has_blocking_qa=True AND blocks export!
        r_broken_draft = client1.put(
            f"/api/v1/segments/{s_rich['id']}/target",
            json={
                "target_text": "Brouillon incomplet sans balises.",
                "status": "draft",
                "based_on_revision_no": 0,
                "idempotency_key": "e2e-rich-draft-1",
            },
        )
        assert r_broken_draft.status_code == 200
        assert r_broken_draft.json()["segment"]["has_blocking_qa"] is True

        exp_blocked = client1.post(
            f"/api/v1/documents/{doc_id}/export",
            json={"require_all_confirmed": False},
        )
        assert exp_blocked.status_code == 422
        assert exp_blocked.json()["error_code"] == "EXPORT_BLOCKED_BY_QA"

    # ── SIMULATED FULL APPLICATION RESTART (New App & DB Engine on Same Disk Files) ──
    app_instance_2 = create_app(settings)
    with TestClient(app_instance_2) as client2:
        # 6. Reopen project after restart and verify persisted translations & blocking QA state!
        reopened_segs = client2.get(f"/api/v1/documents/{doc_id}/segments").json()["items"]
        h1_after = next(s for s in reopened_segs if s["id"] == s_h1["id"])
        assert h1_after["status"] == "confirmed"
        assert h1_after["target_text"] == "Accord sur les Niveaux de Service"
        assert h1_after["current_revision_no"] == 1

        rich_after = next(s for s in reopened_segs if s["id"] == s_rich["id"])
        assert rich_after["has_blocking_qa"] is True
        assert rich_after["current_revision_no"] == 1

        # 7. Fix inline tags & placeholder on rich segment and confirm!
        r_fixed = client2.put(
            f"/api/v1/segments/{s_rich['id']}/target",
            json={
                "target_text": (
                    "Dr. Smith a confirmé que le paiement de <g1><ph1/></g1> (frais 3.14%) "
                    "est dû sous <g2>30 jours ouvrables</g2> via le <g3>portail en ligne</g3><g4>[1]</g4>."
                ),
                "status": "confirmed",
                "based_on_revision_no": 1,
                "idempotency_key": "e2e-rich-fixed-2",
            },
        )
        assert r_fixed.status_code == 200
        assert r_fixed.json()["segment"]["has_blocking_qa"] is False

        # 8. Test forbidden terminology policy error + audited override!
        s_law = next(s for s in reopened_segs if "statutory law" in s["source_plain"])
        r_forb_draft = client2.put(
            f"/api/v1/segments/{s_law['id']}/target",
            json={
                "target_text": "Tous les litiges relèvent de la coutume informelle<x1/>.",
                "status": "draft",
                "based_on_revision_no": 0,
                "idempotency_key": "e2e-law-forb-1",
            },
        )
        assert r_forb_draft.status_code == 200
        forb_finding = next(
            f for f in r_forb_draft.json()["segment"]["qa_findings"] if f["rule_id"] == "term.forbidden"
        )
        assert forb_finding["can_override"] is True

        # Override policy finding with explicit reason (audited!)
        ov_res = client2.post(
            f"/api/v1/qa-findings/{forb_finding['id']}/override",
            headers={"X-TMU-Actor-Id": settings.default_reviewer_id},
            json={"reason": "Historical legal quotation requires literal phrase"},
        )
        assert ov_res.status_code == 200

        # Now replace with proper preferred term and confirm
        r_law_ok = client2.put(
            f"/api/v1/segments/{s_law['id']}/target",
            json={
                "target_text": "Tous les litiges sont régis par le droit statutaire<x1/>.",
                "status": "confirmed",
                "based_on_revision_no": 1,
                "idempotency_key": "e2e-law-ok-2",
            },
        )
        assert r_law_ok.status_code == 200
        assert r_law_ok.json()["segment"]["has_blocking_qa"] is False

        # 9. Verify Tier-1 Structural Preview carries fidelity label and translated text
        preview = client2.get(f"/api/v1/documents/{doc_id}/preview").json()
        assert preview["fidelity_tier"] == 1
        assert "Tier 1" in preview["fidelity_label"]

        # 10. Export translated DOCX, download artifact, and open in independent python-docx!
        exp_ok = client2.post(
            f"/api/v1/documents/{doc_id}/export",
            json={"require_all_confirmed": False},
        )
        assert exp_ok.status_code == 200
        exp_meta = exp_ok.json()
        assert exp_meta["validation"]["valid"] is True

        dl = client2.get(exp_meta["download_url"])
        assert dl.status_code == 200
        opened_docx = docx.Document(io.BytesIO(dl.content))
        texts = [p.text for p in opened_docx.paragraphs]
        assert "Accord sur les Niveaux de Service" in texts
        assert any("{amount}" in t and "30 jours ouvrables" in t for t in texts)
        assert any("droit statutaire" in t for t in texts)
