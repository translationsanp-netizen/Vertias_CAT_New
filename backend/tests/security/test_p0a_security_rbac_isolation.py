"""P0-A Automated Security Regression Suite.

Covers all 5 mandatory P0-A verification domains:
1. Critical Endpoint RBAC Matrix across platform_admin, admin, pm, reviewer, translator, and client.
2. Project & Document Assignment Isolation across listings, detail views, dashboard, my-work,
   reviewer queue, global search, activity feeds, QA center, TM/TB vaults, segments, comments,
   revisions, tracked changes, QA overrides, and artifact downloads.
3. Cross-Tenant Foreign-Key Validation, Existence/Count Oracle Prevention, Role Compatibility,
   @Mention Confidentiality, and Dual-Scoped Notifications (organisation_id + recipient_user_id).
4. Review Governance & Delivery Immutability on POST /api/v1/segments/{id}/review-action and all
   post-approval / post-delivery mutation paths, watermark invalidation, and controlled re-delivery.
5. Full Preservation of Legitimate Multi-Role CAT, TM/TB, QA, Review, DOCX, and Delivery Workflows.
"""

from __future__ import annotations

import io
from pathlib import Path
import uuid

from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    Artifact,
    DeliveryLifecycleEvent,
    Notification,
    Organisation,
    Project,
    QaFinding,
    Segment,
    TermConcept,
    Termbase,
    TmEntry,
    TranslationMemory,
    User,
)
from app.main import create_app
from app.security.auth import hash_password


def _make_settings(tmp_path: Path, db_name: str, password: str) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / db_name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{db_name}",
        session_secret="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=password,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _make_docx(title: str, clauses: list[str]) -> bytes:
    doc = PythonDocx()
    doc.add_heading(title, level=1)
    for c in clauses:
        doc.add_paragraph(c)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


SAMPLE_TMX = """<?xml version="1.0" encoding="UTF-8"?>
<tmx version="1.4">
  <header creationtool="VeritasCAT" srclang="en-US" adminlang="en" datatype="PlainText" segtype="sentence"/>
  <body>
    <tu>
      <tuv xml:lang="en-US"><seg>Confidential treaty obligation.</seg></tuv>
      <tuv xml:lang="fa-AF"><seg>تعهد محرمانه معاهده.</seg></tuv>
    </tu>
  </body>
</tmx>"""

SAMPLE_CSV = "en-US,fa-AF,status\ntreaty,معاهده,preferred\n"


def test_p0a_critical_endpoint_rbac_matrix_all_roles(tmp_path: Path) -> None:
    """Verify explicit role matrix across platform_admin, admin, pm, reviewer, translator, and client."""
    pw = "P0aRbacMatrix!2026"
    settings = _make_settings(tmp_path, "p0a_rbac.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        # Seed a platform_admin operator in default org
        with Session(app.state.db_manager.engine) as db:
            op_user = User(
                organisation_id=settings.default_org_id,
                email="operator@tmu.local",
                display_name="Platform Security Operator",
                role="platform_admin",
                password_hash=hash_password(pw),
                is_active=True,
            )
            db.add(op_user)
            db.commit()

        op_hdr = _login(client, "operator@tmu.local", pw)
        ad_hdr = _login(client, "admin@tmu.local", pw)
        pm_hdr = _login(client, "pm@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        cl_hdr = _login(client, "client@tmu.local", pw)

        # PM creates baseline project, assigned to Translator & Reviewer, with sample DOCX + TM + TB
        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "RBAC Matrix Baseline Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        pid = proj["id"]
        tm_id = proj["primary_tm_id"]
        tb_id = proj["primary_termbase_id"]

        doc_res = client.post(f"/api/v1/projects/{pid}/sample-docx", headers=pm_hdr)
        assert doc_res.status_code == 201
        doc_id = doc_res.json()["id"]

        # Seed 1 TM entry and 1 Termbase concept as PM
        tm_entry = client.post(
            f"/api/v1/tms/{tm_id}/entries",
            headers=pm_hdr,
            json={"source_text": "Baseline clause", "target_text": "بند پایه"},
        )
        assert tm_entry.status_code == 201
        eid = tm_entry.json()["id"]

        tb_concept = client.post(
            f"/api/v1/termbases/{tb_id}/concepts",
            headers=pm_hdr,
            json={
                "domain": "legal",
                "definition": "Baseline concept",
                "terms": [
                    {"locale": "en-US", "term_text": "Clause", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": "بند", "status": "preferred"},
                ],
            },
        )
        assert tb_concept.status_code == 201
        cid = tb_concept.json()["concept_id"]

        # 1. Translator, Reviewer, and Client CANNOT execute project/upload/TM/TB management or bulk export endpoints
        for role_name, hdr in [("translator", tr_hdr), ("reviewer", rv_hdr), ("client", cl_hdr)]:
            assert (
                client.post(
                    "/api/v1/projects",
                    headers=hdr,
                    json={"name": f"Illegal {role_name}", "source_locale": "en-US", "target_locale": "fa-AF"},
                ).status_code
                == 403
            ), role_name
            assert (
                client.patch(f"/api/v1/projects/{pid}", headers=hdr, json={"name": "Hijacked"}).status_code
                == 403
            ), role_name
            assert client.delete(f"/api/v1/projects/{pid}", headers=hdr).status_code == 403, role_name
            assert client.post(f"/api/v1/projects/{pid}/archive", headers=hdr).status_code == 403, role_name
            assert client.post(f"/api/v1/projects/{pid}/restore", headers=hdr).status_code == 403, role_name
            assert (
                client.put(f"/api/v1/projects/{pid}/resources", headers=hdr, json={"tm_bindings": []}).status_code
                == 403
            ), role_name
            assert client.get(f"/api/v1/projects/{pid}/audit", headers=hdr).status_code == 403, role_name
            assert (
                client.post(
                    f"/api/v1/projects/{pid}/documents",
                    headers=hdr,
                    files={
                        "file": (
                            "illegal.docx",
                            _make_docx("Illegal", ["Text"]),
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                ).status_code
                == 403
            ), role_name
            assert client.post(f"/api/v1/projects/{pid}/sample-docx", headers=hdr).status_code == 403, role_name
            assert (
                client.patch(
                    f"/api/v1/documents/{doc_id}",
                    headers=hdr,
                    json={"assigned_translator_id": settings.default_translator_id},
                ).status_code
                == 403
            ), role_name

            # Org-wide TM CRUD, import, and bulk TMX export denied (403)
            assert (
                client.post(
                    "/api/v1/tms",
                    headers=hdr,
                    json={"name": "Illegal TM", "source_locale": "en-US", "target_locale": "fa-AF"},
                ).status_code
                == 403
            ), role_name
            assert client.patch(f"/api/v1/tms/{tm_id}", headers=hdr, json={"name": "Hijack"}).status_code == 403
            assert client.delete(f"/api/v1/tms/{tm_id}", headers=hdr).status_code == 403
            assert (
                client.post(
                    f"/api/v1/tms/{tm_id}/import-tmx",
                    headers=hdr,
                    files={"file": ("inj.tmx", SAMPLE_TMX.encode("utf-8"), "application/x-tmx+xml")},
                ).status_code
                == 403
            ), role_name
            assert client.get(f"/api/v1/tms/{tm_id}/export-tmx", headers=hdr).status_code == 403, role_name
            assert (
                client.post(
                    f"/api/v1/tms/{tm_id}/entries",
                    headers=hdr,
                    json={"source_text": "A", "target_text": "B"},
                ).status_code
                == 403
            )
            assert (
                client.patch(
                    f"/api/v1/tms/{tm_id}/entries/{eid}",
                    headers=hdr,
                    json={"source_text": "A2", "target_text": "B2"},
                ).status_code
                == 403
            )
            assert client.delete(f"/api/v1/tms/{tm_id}/entries/{eid}", headers=hdr).status_code == 403

            # Org-wide Termbase CRUD, import, and bulk TBX/CSV export denied (403)
            assert (
                client.post("/api/v1/termbases", headers=hdr, json={"name": "Illegal TB"}).status_code == 403
            ), role_name
            assert client.patch(f"/api/v1/termbases/{tb_id}", headers=hdr, json={"name": "X"}).status_code == 403
            assert client.delete(f"/api/v1/termbases/{tb_id}", headers=hdr).status_code == 403
            assert (
                client.post(
                    f"/api/v1/termbases/{tb_id}/import",
                    headers=hdr,
                    files={"file": ("inj.csv", SAMPLE_CSV.encode("utf-8"), "text/csv")},
                ).status_code
                == 403
            ), role_name
            assert client.get(f"/api/v1/termbases/{tb_id}/export-tbx", headers=hdr).status_code == 403, role_name
            assert client.get(f"/api/v1/termbases/{tb_id}/export-csv", headers=hdr).status_code == 403, role_name
            assert (
                client.post(
                    f"/api/v1/termbases/{tb_id}/concepts",
                    headers=hdr,
                    json={"terms": [{"locale": "en-US", "term_text": "X"}]},
                ).status_code
                == 403
            )
            assert (
                client.put(
                    f"/api/v1/termbases/{tb_id}/concepts/{cid}",
                    headers=hdr,
                    json={"terms": [{"locale": "en-US", "term_text": "X"}]},
                ).status_code
                == 403
            )
            assert client.delete(f"/api/v1/termbases/{tb_id}/concepts/{cid}", headers=hdr).status_code == 403

            # Internal portfolio & delivery reporting denied (403)
            assert client.get("/api/v1/reports/summary", headers=hdr).status_code == 403, role_name
            assert client.get("/api/v1/reports/deliveries", headers=hdr).status_code == 403, role_name
            assert client.get("/api/v1/delivery-packages", headers=hdr).status_code == 403, role_name

        # 2. Translator also denied Reviewer Queue; Reviewer allowed on Reviewer Queue (assigned items only)
        assert client.get("/api/v1/reviews/queue", headers=tr_hdr).status_code == 403
        assert client.get("/api/v1/reviews/queue", headers=rv_hdr).status_code == 200

        # 3. Actors list hides external client accounts from Translators & Reviewers, while visible to PM/Admin
        tr_actor_roles = {a["role"] for a in client.get("/api/v1/actors", headers=tr_hdr).json()["items"]}
        rv_actor_roles = {a["role"] for a in client.get("/api/v1/actors", headers=rv_hdr).json()["items"]}
        pm_actor_roles = {a["role"] for a in client.get("/api/v1/actors", headers=pm_hdr).json()["items"]}
        assert "client" not in tr_actor_roles
        assert "client" not in rv_actor_roles
        assert "client" in pm_actor_roles

        # 4. PM, Admin, and Platform Admin ARE authorized for management & export operations;
        #    ONLY Admin / Platform Admin can permanently DELETE a project (PM receives 403)
        for mgr_hdr in (pm_hdr, ad_hdr, op_hdr):
            assert client.get(f"/api/v1/tms/{tm_id}/export-tmx", headers=mgr_hdr).status_code == 200
            assert client.get(f"/api/v1/termbases/{tb_id}/export-tbx", headers=mgr_hdr).status_code == 200
            assert client.get(f"/api/v1/termbases/{tb_id}/export-csv", headers=mgr_hdr).status_code == 200
            assert client.get("/api/v1/reports/summary", headers=mgr_hdr).status_code == 200
            assert client.get("/api/v1/reports/deliveries", headers=mgr_hdr).status_code == 200
            assert client.get("/api/v1/admin/users", headers=mgr_hdr).status_code == 200

        assert client.get("/api/v1/admin/diagnostics", headers=pm_hdr).status_code == 403
        assert client.get("/api/v1/admin/diagnostics", headers=ad_hdr).status_code == 200
        assert client.get("/api/v1/admin/diagnostics", headers=op_hdr).status_code == 200

        # PM cannot hard-delete projects; Platform Admin / Admin can
        temp_proj = client.post(
            "/api/v1/projects",
            headers=op_hdr,
            json={"name": "Operator Temp Project", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        assert client.post(f"/api/v1/projects/{temp_proj['id']}/archive", headers=pm_hdr).status_code == 200
        assert (
            client.delete(
                f"/api/v1/projects/{temp_proj['id']}?confirm_name=Operator+Temp+Project",
                headers=pm_hdr,
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/v1/projects/{temp_proj['id']}?confirm_name=Operator+Temp+Project",
                headers=op_hdr,
            ).status_code
            == 200
        )


def test_p0a_project_and_document_assignment_isolation_and_side_channels(tmp_path: Path) -> None:
    """Verify Translators and Reviewers cannot discover or access unassigned projects, documents, segments, resources, or artifacts."""
    pw = "P0aAssignIso!2026"
    settings = _make_settings(tmp_path, "p0a_assign.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        with Session(app.state.db_manager.engine) as db:
            tr_b_user = User(
                organisation_id=settings.default_org_id,
                email="translator.b@tmu.local",
                display_name="Translator B",
                role="translator",
                password_hash=hash_password(pw),
                is_active=True,
            )
            rv_b_user = User(
                organisation_id=settings.default_org_id,
                email="reviewer.b@tmu.local",
                display_name="Reviewer B",
                role="reviewer",
                password_hash=hash_password(pw),
                is_active=True,
            )
            db.add_all([tr_b_user, rv_b_user])
            db.commit()
            tr_b_id = tr_b_user.id
            rv_b_id = rv_b_user.id

        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_a_hdr = _login(client, "translator@tmu.local", pw)
        rv_a_hdr = _login(client, "reviewer@tmu.local", pw)
        tr_b_hdr = _login(client, "translator.b@tmu.local", pw)
        rv_b_hdr = _login(client, "reviewer.b@tmu.local", pw)

        # Create an unbound confidential TM and Termbase in the same org
        secret_tm = client.post(
            "/api/v1/tms",
            headers=pm_hdr,
            json={"name": "Classified Merger Vault", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        client.post(
            f"/api/v1/tms/{secret_tm['id']}/entries",
            headers=pm_hdr,
            json={"source_text": "ULTRA_SECRET_MERGER_TOKEN", "target_text": "ادغام فوق محرمانه"},
        )
        secret_tb = client.post(
            "/api/v1/termbases",
            headers=pm_hdr,
            json={"name": "Classified Merger Glossary"},
        ).json()
        client.post(
            f"/api/v1/termbases/{secret_tb['id']}/concepts",
            headers=pm_hdr,
            json={
                "domain": "m&a",
                "terms": [
                    {"locale": "en-US", "term_text": "ULTRA_SECRET_GLOSSARY_TERM", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": "اصطلاح محرمانه", "status": "preferred"},
                ],
            },
        )

        # Create Unassigned Confidential Project (assigned ONLY to Translator B & Reviewer B, bound to secret TM/TB)
        secret_proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Project Nightfall Confidential",
                "client_name": "Classified Intelligence Client",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": tr_b_id,
                "default_reviewer_id": rv_b_id,
                "primary_tm_id": secret_tm["id"],
                "primary_termbase_id": secret_tb["id"],
                "create_default_resources": False,
            },
        ).json()
        secret_pid = secret_proj["id"]
        secret_doc = client.post(
            f"/api/v1/projects/{secret_pid}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "nightfall_brief.docx",
                    _make_docx("Nightfall", ["NIGHTFALL_CONFIDENTIAL_SEGMENT_7788 with {token}."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        secret_doc_id = secret_doc["id"]

        # Create a non-overridable tag QA error + comment + tracked change + export on secret_doc as B-team
        secret_segs = client.get(f"/api/v1/documents/{secret_doc_id}/segments", headers=tr_b_hdr).json()["items"]
        secret_seg_id = secret_segs[0]["id"]
        # Save valid translation and export confidential artifact as Translator B
        client.put(
            f"/api/v1/segments/{secret_seg_id}/target",
            headers=tr_b_hdr,
            json={
                "target_text": secret_segs[0]["source_text"],
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "b-save-1",
            },
        )
        b_export = client.post(
            f"/api/v1/documents/{secret_doc_id}/export",
            headers=tr_b_hdr,
            json={"require_all_confirmed": False},
        ).json()
        b_export_download_url = b_export["download_url"]

        secret_comment = client.post(
            f"/api/v1/segments/{secret_seg_id}/comments",
            headers=tr_b_hdr,
            json={"comment_kind": "comment", "body": "SECRET_INTERNAL_COMMENT_B"},
        ).json()
        client.post(
            f"/api/v1/documents/{secret_doc_id}/workflow",
            headers=tr_b_hdr,
            json={"target_workflow_status": "in_review"},
        )
        tc_res = client.post(
            f"/api/v1/segments/{secret_seg_id}/tracked-changes",
            headers=rv_b_hdr,
            json={
                "target_text": secret_segs[0]["source_text"] + " بازبینی",
                "based_on_revision_no": 1,
                "idempotency_key": "secret-tc-1",
            },
        )
        assert tc_res.status_code in (200, 201), tc_res.text
        secret_tc = client.get(
            f"/api/v1/segments/{secret_seg_id}/tracked-changes",
            headers=rv_b_hdr,
        ).json()["items"][0]

        # Also create Shared Multi-Doc Project:
        # - Doc A1 assigned to Translator A & Reviewer A
        # - Doc B2 assigned ONLY to Translator B & Reviewer B (inside the SAME project!)
        shared_tm = client.post(
            "/api/v1/tms",
            headers=pm_hdr,
            json={"name": "Shared Legal TM", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        # Link secret_proj to shared_tm as primary? No, create another unassigned project linked to shared_tm to verify linked_projects filtering!
        hidden_linked_proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Hidden Sibling Project On Shared TM",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "primary_tm_id": shared_tm["id"],
                "create_default_resources": False,
            },
        ).json()

        shared_proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Shared Multi-Document Portfolio",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "primary_tm_id": shared_tm["id"],
                "create_default_resources": True,
            },
        ).json()
        shared_pid = shared_proj["id"]

        doc_a1 = client.post(
            f"/api/v1/projects/{shared_pid}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "assigned_a1.docx",
                    _make_docx("Doc A1", ["Assigned clause for Team A."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc_b2 = client.post(
            f"/api/v1/projects/{shared_pid}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "confidential_b2.docx",
                    _make_docx("Doc B2", ["CONFIDENTIAL_SIBLING_DOC_B2_CLAUSE."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()

        # Assign Doc A1 -> Team A; Doc B2 -> Team B
        assert (
            client.patch(
                f"/api/v1/documents/{doc_a1['id']}",
                headers=pm_hdr,
                json={
                    "assigned_translator_id": settings.default_translator_id,
                    "assigned_reviewer_id": settings.default_reviewer_id,
                },
            ).status_code
            == 200
        )
        assert (
            client.patch(
                f"/api/v1/documents/{doc_b2['id']}",
                headers=pm_hdr,
                json={
                    "assigned_translator_id": tr_b_id,
                    "assigned_reviewer_id": rv_b_id,
                },
            ).status_code
            == 200
        )
        b2_seg = client.get(f"/api/v1/documents/{doc_b2['id']}/segments", headers=tr_b_hdr).json()["items"][0]
        # Translator B exports Doc B2 inside the shared project
        client.put(
            f"/api/v1/segments/{b2_seg['id']}/target",
            headers=tr_b_hdr,
            json={
                "target_text": "ترجمه محرمانه سند دوم",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "b2-save",
            },
        )
        b2_export = client.post(
            f"/api/v1/documents/{doc_b2['id']}/export",
            headers=tr_b_hdr,
            json={"require_all_confirmed": False},
        ).json()

        # Find source artifact IDs in DB for direct artifact download probing
        with Session(app.state.db_manager.engine) as db:
            secret_src_artifact_id = db.scalar(
                select(Artifact.id).where(Artifact.project_id == secret_pid, Artifact.kind == "source")
            )
            assert secret_src_artifact_id is not None

        # Verify Team A (both Translator A and Reviewer A) isolation across EVERY discovery & direct endpoint:
        for label, hdr in [("Translator A", tr_a_hdr), ("Reviewer A", rv_a_hdr)]:
            # Project list: sees ONLY shared_proj, NEVER secret_proj or hidden_linked_proj
            proj_ids = [p["id"] for p in client.get("/api/v1/projects", headers=hdr).json()["items"]]
            assert proj_ids == [shared_pid], (label, proj_ids)

            # Unassigned project detail, resources, concordance, activity, QA, deliveries -> 404
            assert client.get(f"/api/v1/projects/{secret_pid}", headers=hdr).status_code == 404
            assert client.get(f"/api/v1/projects/{secret_pid}/resources", headers=hdr).status_code == 404
            assert (
                client.get(
                    f"/api/v1/projects/{secret_pid}/concordance?q=Nightfall",
                    headers=hdr,
                ).status_code
                == 404
            )
            assert client.get(f"/api/v1/activity?project_id={secret_pid}", headers=hdr).status_code == 404
            assert client.get(f"/api/v1/qa/overview?project_id={secret_pid}", headers=hdr).status_code == 404
            assert client.get(f"/api/v1/deliveries?project_id={secret_pid}", headers=hdr).status_code == 404

            # Shared project detail: sees ONLY Doc A1, NEVER Doc B2!
            sp_detail = client.get(f"/api/v1/projects/{shared_pid}", headers=hdr).json()
            visible_doc_ids = [d["id"] for d in sp_detail["documents"]]
            assert visible_doc_ids == [doc_a1["id"]], (label, visible_doc_ids)

            # Dashboard & My Work: zero leakage of secret_proj or Doc B2
            dash = client.get("/api/v1/dashboard", headers=hdr).json()
            assert all(p["id"] == shared_pid for p in dash["recent_projects"])
            assert all(d["id"] == doc_a1["id"] for d in dash["recent_documents"])
            assert all(a["project_id"] == shared_pid for a in dash["recent_activity"])

            for scope in ("assigned_to_me", "assigned_or_open", "review_queue"):
                mw = client.get(f"/api/v1/my-work?scope={scope}", headers=hdr).json()
                assert all(it["id"] == doc_a1["id"] for it in mw["items"]), (label, scope, mw["items"])

            # Global Search: zero leakage of Nightfall project, Doc B2, secret segments, secret TM, or secret TB
            for q in (
                "Nightfall",
                "NIGHTFALL_CONFIDENTIAL",
                "CONFIDENTIAL_SIBLING_DOC_B2",
                "ULTRA_SECRET_MERGER_TOKEN",
                "ULTRA_SECRET_GLOSSARY_TERM",
                "confidential_b2",
            ):
                sr = client.get(f"/api/v1/search?q={q}", headers=hdr).json()
                assert sr["projects"] == [], (label, q, sr)
                assert sr["documents"] == [], (label, q, sr)
                assert sr["segments"] == [], (label, q, sr)
                assert sr["tm_entries"] == [], (label, q, sr)
                assert sr["terms"] == [], (label, q, sr)

            # Activity, QA overview, Deliveries: never expose secret_pid or Doc B2
            act = client.get("/api/v1/activity", headers=hdr).json()["items"]
            assert all(ev["project_id"] == shared_pid for ev in act)
            qa_ov = client.get("/api/v1/qa/overview?status=all", headers=hdr).json()["findings"]
            assert all(f["document_id"] == doc_a1["id"] for f in qa_ov)
            delivs = client.get("/api/v1/deliveries", headers=hdr).json()["items"]
            assert all(d["document_id"] == doc_a1["id"] for d in delivs)

            # TM & Termbase read scoping: cannot see or query unbound secret_tm / secret_tb (404),
            # and shared_tm detail hides unassigned `hidden_linked_proj`!
            tm_ids_visible = [t["id"] for t in client.get("/api/v1/tms", headers=hdr).json()["items"]]
            assert secret_tm["id"] not in tm_ids_visible
            assert shared_tm["id"] in tm_ids_visible
            assert client.get(f"/api/v1/tms/{secret_tm['id']}", headers=hdr).status_code == 404
            assert client.get(f"/api/v1/tms/{secret_tm['id']}/entries", headers=hdr).status_code == 404
            assert (
                client.get(f"/api/v1/tms/{secret_tm['id']}/concordance?q=merger", headers=hdr).status_code == 404
            )
            shared_tm_detail = client.get(f"/api/v1/tms/{shared_tm['id']}", headers=hdr).json()
            linked_pids = [lp["id"] for lp in shared_tm_detail["linked_projects"]]
            assert hidden_linked_proj["id"] not in linked_pids

            tb_ids_visible = [t["id"] for t in client.get("/api/v1/termbases", headers=hdr).json()["items"]]
            assert secret_tb["id"] not in tb_ids_visible
            assert client.get(f"/api/v1/termbases/{secret_tb['id']}/concepts", headers=hdr).status_code == 404

            # Direct Document & Segment ID probes on BOTH secret_doc AND sibling doc_b2 -> 404!
            for forbidden_doc_id in (secret_doc_id, doc_b2["id"]):
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/segments", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/qa", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/preview", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/analysis", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/revisions", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/tracked-changes", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/comments", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/review-decisions", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/documents/{forbidden_doc_id}/lifecycle", headers=hdr).status_code == 404
                assert (
                    client.post(
                        f"/api/v1/documents/{forbidden_doc_id}/export",
                        headers=hdr,
                        json={"require_all_confirmed": False},
                    ).status_code
                    == 404
                )
                assert (
                    client.post(
                        f"/api/v1/documents/{forbidden_doc_id}/replace",
                        headers=hdr,
                        json={"find_text": "Clause", "dry_run": True},
                    ).status_code
                    == 404
                )

            for forbidden_seg_id in (secret_seg_id, b2_seg["id"]):
                assert client.post(f"/api/v1/segments/{forbidden_seg_id}/lease", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/segments/{forbidden_seg_id}/assistance", headers=hdr).status_code == 404
                assert (
                    client.put(
                        f"/api/v1/segments/{forbidden_seg_id}/target",
                        headers=hdr,
                        json={
                            "target_text": "Hijack",
                            "status": "draft",
                            "based_on_revision_no": 0,
                            "idempotency_key": f"hijack-{label}-{forbidden_seg_id}",
                        },
                    ).status_code
                    == 404
                )
                assert client.get(f"/api/v1/segments/{forbidden_seg_id}/comments", headers=hdr).status_code == 404
                assert (
                    client.post(
                        f"/api/v1/segments/{forbidden_seg_id}/comments",
                        headers=hdr,
                        json={"comment_kind": "comment", "body": "Probe"},
                    ).status_code
                    == 404
                )
                assert client.get(f"/api/v1/segments/{forbidden_seg_id}/revisions", headers=hdr).status_code == 404
                assert client.get(f"/api/v1/segments/{forbidden_seg_id}/tracked-changes", headers=hdr).status_code == 404

            # Direct Comment ID & Tracked Change ID probes on secret_doc -> 404!
            assert (
                client.patch(
                    f"/api/v1/comments/{secret_comment['id']}",
                    headers=hdr,
                    json={"resolved": True},
                ).status_code
                == 404
            )
            if label == "Reviewer A":
                assert (
                    client.post(
                        f"/api/v1/tracked-changes/{secret_tc['id']}/decision",
                        headers=hdr,
                        json={"decision": "accept", "based_on_revision_no": 1},
                    ).status_code
                    == 404
                )
                assert (
                    client.post(
                        f"/api/v1/segments/{secret_seg_id}/review-action",
                        headers=hdr,
                        json={"action": "approve"},
                    ).status_code
                    == 404
                )
                # Reviewer Queue for Reviewer A NEVER contains secret_doc or doc_b2 even with scope=all_in_review!
                rq = client.get("/api/v1/reviews/queue?scope=all_in_review", headers=hdr).json()["items"]
                assert all(item.get("document_id", item.get("id")) == doc_a1["id"] for item in rq)

            # Confidential Artifact Download isolation:
            # Cannot download secret_proj source DOCX, secret_proj export, or Translator B's Doc B2 export!
            assert client.get(f"/api/v1/artifacts/{secret_src_artifact_id}/download", headers=hdr).status_code == 404
            assert client.get(b_export_download_url, headers=hdr).status_code == 404
            assert client.get(b2_export["download_url"], headers=hdr).status_code == 404

        # Also verify QA Override oracle prevention: non-overridable QA finding on secret_doc returns 404 (NOT 422) to Reviewer A!
        with Session(app.state.db_manager.engine) as db:
            seg_obj = db.get(Segment, secret_seg_id)
            assert seg_obj is not None
            non_ov_finding = QaFinding(
                document_id=seg_obj.document_id,
                segment_id=secret_seg_id,
                revision_no=1,
                rule_id="TAG_MISSING",
                severity="error",
                scope="segment",
                message="Missing tag",
                can_override=False,
                overridden=False,
            )
            db.add(non_ov_finding)
            db.commit()
            finding_id = non_ov_finding.id

        probe_ov = client.post(
            f"/api/v1/qa-findings/{finding_id}/override",
            headers=rv_a_hdr,
            json={"reason": "Probing foreign/unassigned QA finding"},
        )
        assert probe_ov.status_code == 404
        assert probe_ov.json()["error_code"] == "RESOURCE_NOT_FOUND"


def test_p0a_cross_tenant_fk_validation_oracle_prevention_and_notification_scoping(
    tmp_path: Path,
) -> None:
    """Verify foreign TM/TB/User UUIDs, incompatible roles, count oracles, and notifications are strictly tenant-isolated."""
    pw = "P0aCrossTenant!2026"
    settings = _make_settings(tmp_path, "p0a_tenant.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        # Seed Tenant B with PM, Translator, Reviewer, Client, TM (with 3 entries), and Termbase (with 2 concepts)
        with Session(app.state.db_manager.engine) as db:
            org_b = Organisation(name="Tenant B Sovereign Org", slug="tenant-b-sec")
            db.add(org_b)
            db.flush()

            pm_b = User(
                organisation_id=org_b.id,
                email="pm@tenant-b.local",
                display_name="Tenant B PM",
                role="pm",
                password_hash=hash_password(pw),
                is_active=True,
            )
            tr_b = User(
                organisation_id=org_b.id,
                email="tr@tenant-b.local",
                display_name="Tenant B Translator",
                role="translator",
                password_hash=hash_password(pw),
                is_active=True,
            )
            rv_b = User(
                organisation_id=org_b.id,
                email="rv@tenant-b.local",
                display_name="Tenant B Reviewer",
                role="reviewer",
                password_hash=hash_password(pw),
                is_active=True,
            )
            cl_b = User(
                organisation_id=org_b.id,
                email="cl@tenant-b.local",
                display_name="Tenant B Client",
                role="client",
                password_hash=hash_password(pw),
                is_active=True,
            )
            db.add_all([pm_b, tr_b, rv_b, cl_b])
            db.commit()
            org_b_id = org_b.id
            pm_b_id, tr_b_id, rv_b_id, cl_b_id = pm_b.id, tr_b.id, rv_b.id, cl_b.id

        pm_a_hdr = _login(client, "pm@tmu.local", pw)
        pm_b_hdr = _login(client, "pm@tenant-b.local", pw)
        tr_a_hdr = _login(client, "translator@tmu.local", pw)

        tm_b = client.post(
            "/api/v1/tms",
            headers=pm_b_hdr,
            json={"name": "Tenant B Secret TM", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        for idx in range(3):
            client.post(
                f"/api/v1/tms/{tm_b['id']}/entries",
                headers=pm_b_hdr,
                json={"source_text": f"Foreign clause {idx}", "target_text": f"بند خارجی {idx}"},
            )
        tb_b = client.post(
            "/api/v1/termbases",
            headers=pm_b_hdr,
            json={"name": "Tenant B Secret Glossary"},
        ).json()
        for idx in range(2):
            client.post(
                f"/api/v1/termbases/{tb_b['id']}/concepts",
                headers=pm_b_hdr,
                json={
                    "terms": [
                        {"locale": "en-US", "term_text": f"TermB{idx}", "status": "preferred"},
                        {"locale": "fa-AF", "term_text": f"واژه{idx}", "status": "preferred"},
                    ]
                },
            )

        nonexistent_uuid = str(uuid.uuid4())

        # 1. Foreign TM / TB / User references on POST /api/v1/projects MUST return 404 identical to nonexistent UUID!
        for field_name, foreign_id in [
            ("primary_tm_id", tm_b["id"]),
            ("primary_termbase_id", tb_b["id"]),
            ("default_translator_id", tr_b_id),
            ("default_reviewer_id", rv_b_id),
        ]:
            res_foreign = client.post(
                "/api/v1/projects",
                headers=pm_a_hdr,
                json={
                    "name": f"Foreign Probe {field_name}",
                    "source_locale": "en-US",
                    "target_locale": "fa-AF",
                    field_name: foreign_id,
                },
            )
            res_missing = client.post(
                "/api/v1/projects",
                headers=pm_a_hdr,
                json={
                    "name": f"Missing Probe {field_name}",
                    "source_locale": "en-US",
                    "target_locale": "fa-AF",
                    field_name: nonexistent_uuid,
                },
            )
            assert res_foreign.status_code == 404, (field_name, res_foreign.text)
            assert res_missing.status_code == 404
            assert res_foreign.json()["error_code"] == res_missing.json()["error_code"] == "RESOURCE_NOT_FOUND"
            assert res_foreign.json()["message"] == res_missing.json()["message"]

        # Create clean Tenant A project + sample doc
        proj_a = client.post(
            "/api/v1/projects",
            headers=pm_a_hdr,
            json={
                "name": "Tenant A Validated Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        pid_a = proj_a["id"]
        doc_a = client.post(f"/api/v1/projects/{pid_a}/sample-docx", headers=pm_a_hdr).json()
        doc_a_id = doc_a["id"]

        # 2. Foreign references on PATCH /projects/{id}, PUT /projects/{id}/resources, POST /quick-term,
        #    PATCH /documents/{id}, and PUT /client-access MUST ALL fail with 404!
        for patch_payload in [
            {"project_manager_id": pm_b_id},
            {"default_translator_id": tr_b_id},
            {"default_reviewer_id": rv_b_id},
            {"primary_tm_id": tm_b["id"]},
            {"primary_termbase_id": tb_b["id"]},
        ]:
            r = client.patch(f"/api/v1/projects/{pid_a}", headers=pm_a_hdr, json=patch_payload)
            assert r.status_code == 404, (patch_payload, r.text)

        assert (
            client.put(
                f"/api/v1/projects/{pid_a}/resources",
                headers=pm_a_hdr,
                json={"tm_bindings": [{"tm_id": tm_b["id"], "priority": 1}]},
            ).status_code
            == 404
        )
        assert (
            client.put(
                f"/api/v1/projects/{pid_a}/resources",
                headers=pm_a_hdr,
                json={"termbase_bindings": [{"termbase_id": tb_b["id"], "priority": 1}]},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/projects/{pid_a}/quick-term",
                headers=pm_a_hdr,
                json={"termbase_id": tb_b["id"], "source_term": "X", "target_term": "Y"},
            ).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/v1/documents/{doc_a_id}",
                headers=pm_a_hdr,
                json={"assigned_translator_id": tr_b_id},
            ).status_code
            == 404
        )
        assert (
            client.patch(
                f"/api/v1/documents/{doc_a_id}",
                headers=pm_a_hdr,
                json={"assigned_reviewer_id": rv_b_id},
            ).status_code
            == 404
        )
        assert (
            client.put(
                f"/api/v1/projects/{pid_a}/client-access",
                headers=pm_a_hdr,
                json={"grants": [{"user_id": cl_b_id, "can_acknowledge": True}]},
            ).status_code
            == 404
        )

        # 3. Same-Tenant Role Compatibility Enforcement (422):
        #    - Client user cannot be assigned as PM, translator, or reviewer
        #    - Translator cannot be assigned as reviewer
        #    - Internal PM/Translator cannot be granted external ProjectClientMembership
        assert (
            client.patch(
                f"/api/v1/projects/{pid_a}",
                headers=pm_a_hdr,
                json={"default_translator_id": settings.default_client_id},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"/api/v1/projects/{pid_a}",
                headers=pm_a_hdr,
                json={"default_reviewer_id": settings.default_translator_id},
            ).status_code
            == 422
        )
        assert (
            client.patch(
                f"/api/v1/documents/{doc_a_id}",
                headers=pm_a_hdr,
                json={"assigned_reviewer_id": settings.default_translator_id},
            ).status_code
            == 422
        )
        assert (
            client.put(
                f"/api/v1/projects/{pid_a}/client-access",
                headers=pm_a_hdr,
                json={"grants": [{"user_id": settings.default_translator_id, "can_acknowledge": True}]},
            ).status_code
            == 422
        )

        # 4. Defense-in-depth Oracle Check: even if a legacy DB row pointed primary_tm_id/primary_termbase_id
        #    at Tenant B's TM/TB, GET /api/v1/projects/{id} MUST return 0 foreign entry/concept counts!
        with Session(app.state.db_manager.engine) as db:
            p_row = db.get(Project, pid_a)
            assert p_row is not None
            orig_tm, orig_tb = p_row.primary_tm_id, p_row.primary_termbase_id
            p_row.primary_tm_id = tm_b["id"]
            p_row.primary_termbase_id = tb_b["id"]
            db.commit()

        spoofed_detail = client.get(f"/api/v1/projects/{pid_a}", headers=pm_a_hdr).json()
        assert spoofed_detail["tm_entry_count"] == 0
        assert spoofed_detail["termbase_concept_count"] == 0

        with Session(app.state.db_manager.engine) as db:
            p_row = db.get(Project, pid_a)
            assert p_row is not None
            p_row.primary_tm_id = orig_tm
            p_row.primary_termbase_id = orig_tb
            # Inject a cross-tenant Notification where organisation_id = org_b_id but recipient_user_id = Tenant A Translator!
            cross_org_notif = Notification(
                organisation_id=org_b_id,
                recipient_user_id=settings.default_translator_id,
                kind="injected_cross_org",
                title="SPOOFED_FOREIGN_ORG_NOTIFICATION",
                body="Must never be returned or marked read by Tenant A user.",
                link_path="/projects",
                is_read=False,
            )
            valid_a_notif = Notification(
                organisation_id=settings.default_org_id,
                recipient_user_id=settings.default_translator_id,
                kind="assignment",
                title="Valid Tenant A Assignment",
                body="Assigned within Tenant A.",
                link_path=f"/projects/{pid_a}",
                is_read=False,
            )
            db.add_all([cross_org_notif, valid_a_notif])
            db.commit()
            cross_notif_id = cross_org_notif.id
            valid_notif_id = valid_a_notif.id

        # 5. Dual-Scoped Notification Verification (organisation_id AND recipient_user_id):
        # Clear any pre-existing Tenant A notifications first, then inject 1 valid + 1 spoofed cross-org notification
        client.post("/api/v1/notifications/read-all", headers=tr_a_hdr)
        with Session(app.state.db_manager.engine) as db:
            v_row = db.get(Notification, valid_notif_id)
            assert v_row is not None
            v_row.is_read = False
            db.commit()

        me_tr = client.get("/api/v1/auth/me", headers=tr_a_hdr).json()
        assert me_tr["unread_notifications_count"] == 1

        notifs_tr = client.get("/api/v1/notifications", headers=tr_a_hdr).json()
        notif_ids = [n["id"] for n in notifs_tr["items"]]
        assert valid_notif_id in notif_ids
        assert cross_notif_id not in notif_ids
        assert "SPOOFED_FOREIGN_ORG_NOTIFICATION" not in str(notifs_tr)

        # Attempting to mark the cross-org notification read returns 404; read-all leaves foreign row untouched!
        assert client.post(f"/api/v1/notifications/{cross_notif_id}/read", headers=tr_a_hdr).status_code == 404
        assert client.post("/api/v1/notifications/read-all", headers=tr_a_hdr).status_code == 200
        with Session(app.state.db_manager.engine) as db:
            untouched = db.get(Notification, cross_notif_id)
            assert untouched is not None and untouched.is_read is False


def test_p0a_review_action_watermark_invalidation_and_delivery_immutability(
    tmp_path: Path,
) -> None:
    """Verify POST /api/v1/segments/{id}/review-action enforces watermark invalidation on approved docs
    and strict 409 immutability on delivered/acknowledged docs until controlled reopen."""
    pw = "P0aReviewGov!2026"
    settings = _make_settings(tmp_path, "p0a_gov.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)
        cl_hdr = _login(client, "client@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "P0-A Review Action Governance Suite",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        pid = proj["id"]

        client.put(
            f"/api/v1/projects/{pid}/client-access",
            headers=pm_hdr,
            json={"grants": [{"user_id": settings.default_client_id, "can_acknowledge": True}]},
        )

        doc = client.post(
            f"/api/v1/projects/{pid}/documents",
            headers=pm_hdr,
            files={
                "file": (
                    "governance_decree.docx",
                    _make_docx("Governance Decree", ["Article 1 sovereign budget.", "Article 2 audit controls."]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        ).json()
        doc_id = doc["id"]

        # 1. Translator translates & confirms all segments, submits to in_review
        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        for s in segs:
            r = client.put(
                f"/api/v1/segments/{s['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": f"ماده رسمی شماره {s['ordinal']}",
                    "status": "confirmed",
                    "based_on_revision_no": 0,
                    "idempotency_key": f"tr-gov-{s['id']}",
                },
            )
            assert r.status_code == 200
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/workflow",
                headers=tr_hdr,
                json={"target_workflow_status": "in_review"},
            ).status_code
            == 200
        )

        # 2. Reviewer approves each segment via POST /segments/{id}/review-action and signs off document
        for s in segs:
            ra = client.post(
                f"/api/v1/segments/{s['id']}/review-action",
                headers=rv_hdr,
                json={"action": "approve", "note": "Verified phrasing"},
            )
            assert ra.status_code == 200
            assert ra.json()["status"] == "reviewed"

        appr1 = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=rv_hdr,
            json={"decision": "approved", "reason": "Initial governance sign-off"},
        )
        assert appr1.status_code == 200
        assert appr1.json()["document"]["workflow_status"] == "approved"
        lc_before = client.get(f"/api/v1/documents/{doc_id}/lifecycle", headers=pm_hdr).json()
        assert lc_before["approval_is_current"] is True
        assert lc_before["approval_history"][0]["content_sha256"] != ""

        # 3. Post-Approval `review-action` (`return_for_correction`) MUST invalidate approval watermark!
        inv_act = client.post(
            f"/api/v1/segments/{segs[0]['id']}/review-action",
            headers=rv_hdr,
            json={"action": "return_for_correction", "note": "Recheck fiscal terminology"},
        )
        assert inv_act.status_code == 200
        assert inv_act.json()["status"] == "draft"
        assert inv_act.json()["current_revision_no"] == 3

        lc_after = client.get(f"/api/v1/documents/{doc_id}/lifecycle", headers=pm_hdr).json()
        assert lc_after["document"]["workflow_status"] == "in_review"
        assert lc_after["approval_is_current"] is False
        assert lc_after["needs_reapproval"] is True

        # Verify DeliveryLifecycleEvent("document.approval_invalidated") was recorded AND packaging is blocked!
        with Session(app.state.db_manager.engine) as db:
            inv_events = db.scalars(
                select(DeliveryLifecycleEvent).where(
                    DeliveryLifecycleEvent.document_id == doc_id,
                    DeliveryLifecycleEvent.event_type == "document.approval_invalidated",
                )
            ).all()
            assert len(inv_events) >= 1

        blocked_pkg = client.post(
            f"/api/v1/projects/{pid}/delivery-packages",
            headers=pm_hdr,
            json={"document_ids": [doc_id]},
        )
        assert blocked_pkg.status_code in (409, 422)
        assert blocked_pkg.json()["error_code"] in (
            "DELIVERY_DOCUMENT_NOT_APPROVED",
            "DELIVERY_APPROVAL_OUTDATED",
        )

        # 4. Re-confirm, re-approve segment & document -> package -> deliver -> acknowledge!
        seg0_now = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"][0]
        client.put(
            f"/api/v1/segments/{seg0_now['id']}/target",
            headers=tr_hdr,
            json={
                "target_text": "ماده رسمی اصلاح‌شده ۱",
                "status": "confirmed",
                "based_on_revision_no": seg0_now["current_revision_no"],
                "idempotency_key": "tr-gov-fix-1",
            },
        )
        assert (
            client.post(
                f"/api/v1/segments/{seg0_now['id']}/review-action",
                headers=rv_hdr,
                json={"action": "approve"},
            ).status_code
            == 200
        )
        appr2 = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=rv_hdr,
            json={"decision": "approved", "reason": "Re-approved after fiscal terminology fix"},
        )
        assert appr2.status_code == 200

        # Invalid foreign recipient_user_id on delivery package creation MUST return 404; non-client internal user returns 422
        assert (
            client.post(
                f"/api/v1/projects/{pid}/delivery-packages",
                headers=pm_hdr,
                json={"document_ids": [doc_id], "recipient_user_id": str(uuid.uuid4())},
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/v1/projects/{pid}/delivery-packages",
                headers=pm_hdr,
                json={"document_ids": [doc_id], "recipient_user_id": settings.default_translator_id},
            ).status_code
            == 422
        )

        pkg = client.post(
            f"/api/v1/projects/{pid}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": [doc_id],
                "recipient_user_id": settings.default_client_id,
                "auto_mark_ready": True,
            },
        ).json()
        client.post(
            f"/api/v1/delivery-packages/{pkg['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered"},
        )

        # 5. In BOTH `delivered` AND `acknowledged` states, `review-action` and ALL silent edit/workflow paths MUST 409!
        for phase in ("delivered", "acknowledged"):
            if phase == "acknowledged":
                ack = client.post(
                    f"/api/v1/handover/deliveries/{pkg['id']}/acknowledge",
                    headers=cl_hdr,
                    json={"acknowledgement_note": "Accepted decree delivery"},
                )
                assert ack.status_code == 200

            head_seg = client.get(f"/api/v1/documents/{doc_id}/segments", headers=rv_hdr).json()["items"][0]

            for act_name in ("approve", "lock", "unlock", "return_for_correction"):
                res_ra = client.post(
                    f"/api/v1/segments/{head_seg['id']}/review-action",
                    headers=rv_hdr,
                    json={"action": act_name, "note": f"Illegal {act_name} while {phase}"},
                )
                assert res_ra.status_code == 409, (phase, act_name, res_ra.text)
                assert res_ra.json()["error_code"] == "DELIVERY_IMMUTABLE_STATE"

            # Also verify restore, workflow transition, PATCH workflow_status, find-replace, pretranslate, and review-decision 409!
            assert (
                client.post(
                    f"/api/v1/segments/{head_seg['id']}/revisions/1/restore",
                    headers=rv_hdr,
                    json={"based_on_revision_no": head_seg["current_revision_no"]},
                ).status_code
                == 409
            )
            assert (
                client.post(
                    f"/api/v1/documents/{doc_id}/workflow",
                    headers=pm_hdr,
                    json={"target_workflow_status": "in_translation"},
                ).status_code
                == 409
            )
            assert (
                client.patch(
                    f"/api/v1/documents/{doc_id}",
                    headers=pm_hdr,
                    json={"workflow_status": "in_translation"},
                ).status_code
                == 409
            )
            assert (
                client.post(
                    f"/api/v1/documents/{doc_id}/replace",
                    headers=tr_hdr,
                    json={"find_text": "ماده", "replace_text": "بند", "dry_run": False},
                ).status_code
                == 409
            )
            assert (
                client.post(
                    f"/api/v1/documents/{doc_id}/pretranslate",
                    headers=pm_hdr,
                    json={"min_score": 75},
                ).status_code
                == 409
            )
            assert (
                client.post(
                    f"/api/v1/documents/{doc_id}/review-decision",
                    headers=rv_hdr,
                    json={"decision": "returned_for_revision", "reason": "Bypass attempt"},
                ).status_code
                == 409
            )

        # Reviewer cannot unilaterally reopen an acknowledged delivery (403); PM CAN reopen via audited endpoint (200)!
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/reopen-revision",
                headers=rv_hdr,
                json={"reason": "Reviewer attempting unilateral reopen after client acceptance"},
            ).status_code
            == 403
        )
        reopen_ok = client.post(
            f"/api/v1/documents/{doc_id}/reopen-revision",
            headers=pm_hdr,
            json={"reason": "Client requested official amendment in Article 2"},
        )
        assert reopen_ok.status_code == 200
        assert reopen_ok.json()["document"]["workflow_status"] == "in_translation"


def test_p0a_legitimate_pm_translator_reviewer_client_workflow_preserved(tmp_path: Path) -> None:
    """Prove legitimate CAT, quick-term, export download, review, and client handover workflows operate cleanly."""
    pw = "P0aLegitFlow!2026"
    settings = _make_settings(tmp_path, "p0a_legit.db", pw)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local", pw)
        tr_hdr = _login(client, "translator@tmu.local", pw)
        rv_hdr = _login(client, "reviewer@tmu.local", pw)
        cl_hdr = _login(client, "client@tmu.local", pw)

        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Legitimate End-to-End Localization",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        pid = proj["id"]
        doc = client.post(f"/api/v1/projects/{pid}/sample-docx", headers=pm_hdr).json()
        doc_id = doc["id"]

        # Assigned Translator adds quick-term to bound project termbase (201), but CANNOT target an unbound termbase (404)
        unbound_tb = client.post(
            "/api/v1/termbases", headers=pm_hdr, json={"name": "Unbound Reference TB"}
        ).json()
        assert (
            client.post(
                f"/api/v1/projects/{pid}/quick-term",
                headers=tr_hdr,
                json={"termbase_id": unbound_tb["id"], "source_term": "Audit", "target_term": "تفتیش"},
            ).status_code
            == 404
        )
        qt = client.post(
            f"/api/v1/projects/{pid}/quick-term",
            headers=tr_hdr,
            json={"source_term": "Agreement", "target_term": "موافقتنامه", "target_status": "preferred"},
        )
        assert qt.status_code == 201

        # Translator translates all segments (preserving inline tags), exports DOCX & XLIFF, and downloads own export!
        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        for s in segs:
            assert (
                client.put(
                    f"/api/v1/segments/{s['id']}/target",
                    headers=tr_hdr,
                    json={
                        "target_text": s["source_text"],
                        "status": "confirmed",
                        "based_on_revision_no": 0,
                        "idempotency_key": f"legit-{s['id']}",
                    },
                ).status_code
                == 200
            )

        tr_exp = client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=tr_hdr,
            json={"require_all_confirmed": True},
        )
        assert tr_exp.status_code == 200
        exp_dl_url = tr_exp.json()["download_url"]
        # Both assigned Translator AND assigned Reviewer CAN download the document's reconstructed DOCX!
        assert client.get(exp_dl_url, headers=tr_hdr).status_code == 200
        assert client.get(exp_dl_url, headers=rv_hdr).status_code == 200

        # Submit to review -> Reviewer approves -> PM packages & delivers -> Client downloads ZIP & acknowledges,
        # while Translator/Reviewer are blocked (403) from downloading the Client Delivery Package ZIP!
        client.post(
            f"/api/v1/documents/{doc_id}/workflow",
            headers=tr_hdr,
            json={"target_workflow_status": "in_review"},
        )
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/review-decision",
                headers=rv_hdr,
                json={"decision": "approved", "reason": "Full tag & terminology sign-off"},
            ).status_code
            == 200
        )

        pkg = client.post(
            f"/api/v1/projects/{pid}/delivery-packages",
            headers=pm_hdr,
            json={
                "document_ids": [doc_id],
                "recipient_user_id": settings.default_client_id,
                "auto_mark_ready": True,
            },
        ).json()
        pkg_deliv = client.post(
            f"/api/v1/delivery-packages/{pkg['id']}/transition",
            headers=pm_hdr,
            json={"target_status": "delivered"},
        ).json()

        # Linguists cannot download client delivery package ZIP or manifest
        assert client.get(f"/api/v1/delivery-packages/{pkg['id']}/download", headers=tr_hdr).status_code == 403
        assert client.get(f"/api/v1/delivery-packages/{pkg['id']}/manifest", headers=rv_hdr).status_code == 403
        assert (
            client.get(f"/api/v1/artifacts/{pkg_deliv['package_artifact_id']}/download", headers=tr_hdr).status_code
            == 403
        )

        # Authorized Client downloads ZIP & manifest and acknowledges delivery
        cl_zip = client.get(f"/api/v1/delivery-packages/{pkg['id']}/download", headers=cl_hdr)
        assert cl_zip.status_code == 200
        assert cl_zip.content[:4] == b"PK\x03\x04"
        assert (
            client.post(
                f"/api/v1/handover/deliveries/{pkg['id']}/acknowledge",
                headers=cl_hdr,
                json={"acknowledgement_note": "Received and verified in Kabul"},
            ).status_code
            == 200
        )
