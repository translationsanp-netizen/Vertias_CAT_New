"""Integration tests for TMX 1.4b, TBX/CSV glossaries, XLIFF 1.2 export, and v2 re-upload leverage."""

from __future__ import annotations

import io
from pathlib import Path

import docx
from fastapi.testclient import TestClient
from lxml import etree

from app.config import Settings
from app.main import create_app


def test_tmx_import_conflict_governance_tbx_csv_and_xliff_export(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'interchange.db').as_posix()}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)

    tmx_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <tmx version="1.4">
      <header creationtool="Test" srclang="en-US" adminlang="en-US" datatype="PlainText" segtype="sentence"/>
      <body>
        <tu>
          <tuv xml:lang="en-US"><seg>All deliverables must pass automated quality assurance before final sign-off.</seg></tuv>
          <tuv xml:lang="fa-AF"><seg>تمام تحویلی‌ها باید قبل از تایید نهایی از کنترول کیفیت خودکار بگذرند.</seg></tuv>
        </tu>
        <tu>
          <tuv xml:lang="en-US"><seg>All deliverables must pass automated quality assurance before final sign-off.</seg></tuv>
          <tuv xml:lang="fa-AF"><seg>تمام تحویلی‌ها باید قبل از تایید نهایی از کنترول کیفیت خودکار بگذرند.</seg></tuv>
        </tu>
        <tu>
          <tuv xml:lang="en-US"><seg>All deliverables must pass automated quality assurance before final sign-off.</seg></tuv>
          <tuv xml:lang="fa-AF"><seg>همه نتایج پروژه باید بررسی کیفیت شوند.</seg></tuv>
        </tu>
      </body>
    </tmx>
    """.encode("utf-8")

    tbx_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <tbx type="TBX-Basic">
      <text>
        <body>
          <conceptEntry id="c1">
            <descrip type="subjectField">compliance</descrip>
            <langSec xml:lang="en-US">
              <termSec><term>quality assurance</term><termNote type="administrativeStatus">preferredTerm-admn-sts</termNote></termSec>
            </langSec>
            <langSec xml:lang="fa-AF">
              <termSec><term>تضمین کیفیت</term><termNote type="administrativeStatus">preferredTerm-admn-sts</termNote></termSec>
              <termSec><term>کیفیت آزمایشی</term><termNote type="administrativeStatus">deprecatedTerm-admn-sts</termNote></termSec>
            </langSec>
          </conceptEntry>
        </body>
      </text>
    </tbx>
    """.encode("utf-8")

    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={
                "name": "TMU Dari Localization",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
            },
        ).json()
        tm_id = proj["primary_tm_id"]
        tb_id = proj["primary_termbase_id"]

        # 1. Import TMX with 1 unique + 1 exact duplicate + 1 conflict -> report verifies all 3!
        imp_res = client.post(
            f"/api/v1/tms/{tm_id}/import-tmx",
            data={"conflict_policy": "keep_existing"},
            files={"file": ("memory.tmx", tmx_xml, "application/x-tmx+xml")},
        )
        assert imp_res.status_code == 200
        rep = imp_res.json()
        assert rep["total_tus_read"] == 3
        assert rep["inserted"] == 1
        assert rep["exact_duplicates_skipped"] == 1
        assert rep["conflicts_detected"] == 1

        # Export TMX and verify valid XML
        exp_tmx = client.get(f"/api/v1/tms/{tm_id}/export-tmx")
        assert exp_tmx.status_code == 200
        assert "کنترول کیفیت خودکار" in exp_tmx.content.decode("utf-8")

        # 2. Import TBX into Termbase and verify TBX + CSV exports
        tb_imp = client.post(
            f"/api/v1/termbases/{tb_id}/import",
            files={"file": ("terms.tbx", tbx_xml, "application/xml")},
        )
        assert tb_imp.status_code == 200
        assert tb_imp.json()["concepts_imported"] == 1

        exp_tbx = client.get(f"/api/v1/termbases/{tb_id}/export-tbx")
        assert exp_tbx.status_code == 200
        assert "تضمین کیفیت" in exp_tbx.content.decode("utf-8")

        exp_csv = client.get(f"/api/v1/termbases/{tb_id}/export-csv")
        assert exp_csv.status_code == 200
        assert "forbidden" in exp_csv.content.decode("utf-8")

        # 3. Ingest sample DOCX, verify segment assistance returns 100% TM hit AND recognized term!
        doc = client.post(f"/api/v1/projects/{proj['id']}/sample-docx").json()
        segs = client.get(f"/api/v1/documents/{doc['id']}/segments").json()["items"]
        qa_seg = next(s for s in segs if "quality assurance" in s["source_plain"])

        assist = client.get(f"/api/v1/segments/{qa_seg['id']}/assistance").json()
        assert assist["tm_matches"][0]["score"] == 100
        assert assist["recognized_terms"][0]["source_term"] == "quality assurance"
        assert "تضمین کیفیت" in assist["recognized_terms"][0]["preferred_targets"]
        assert "کیفیت آزمایشی" in assist["recognized_terms"][0]["forbidden_targets"]

        # 4. Export XLIFF 1.2 bilingual package and verify valid XML structure
        xlf_meta = client.post(f"/api/v1/documents/{doc['id']}/export-xliff").json()
        xlf_dl = client.get(xlf_meta["download_url"])
        assert xlf_dl.status_code == 200
        xlf_root = etree.fromstring(xlf_dl.content)
        assert xlf_root.attrib["version"] == "1.2"


def test_document_reupload_creates_v2_and_carries_over_unchanged_translations(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'reupload.db').as_posix()}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)

    # Create v1.docx
    d1 = docx.Document()
    d1.add_paragraph("Clause 1: Confidentiality remains binding.")
    d1.add_paragraph("Clause 2: Payment due in 30 days.")
    b1 = io.BytesIO()
    d1.save(b1)

    # Create v2.docx with a new paragraph inserted at the top + Clause 1 unchanged + Clause 2 modified!
    d2 = docx.Document()
    d2.add_paragraph("Preamble: Updated October 2026.")
    d2.add_paragraph("Clause 1: Confidentiality remains binding.")
    d2.add_paragraph("Clause 2: Payment due in 45 days.")
    b2 = io.BytesIO()
    d2.save(b2)

    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={"name": "Contract Evolution", "source_locale": "en-US", "target_locale": "ps-AF"},
        ).json()

        doc_v1 = client.post(
            f"/api/v1/projects/{proj['id']}/documents",
            files={"file": ("contract.docx", b1.getvalue(), "application/octet-stream")},
        ).json()
        assert doc_v1["version_number"] == 1

        segs_v1 = client.get(f"/api/v1/documents/{doc_v1['id']}/segments").json()["items"]
        client.put(
            f"/api/v1/segments/{segs_v1[0]['id']}/target",
            json={
                "target_text": "لومړۍ ماده: محرمیت الزامي پاتې کیږي.",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "v1-s0",
            },
        )

        # Upload modified contract.docx -> creates v2, carries over Clause 1 despite shifted index!
        doc_v2 = client.post(
            f"/api/v1/projects/{proj['id']}/documents",
            files={"file": ("contract.docx", b2.getvalue(), "application/octet-stream")},
        ).json()
        assert doc_v2["version_number"] == 2

        segs_v2 = client.get(f"/api/v1/documents/{doc_v2['id']}/segments").json()["items"]
        assert len(segs_v2) == 3
        assert segs_v2[0]["status"] == "untranslated"  # New Preamble
        assert segs_v2[1]["status"] == "confirmed"     # Carried over Clause 1!
        assert segs_v2[1]["target_text"] == "لومړۍ ماده: محرمیت الزامي پاتې کیږي."
        assert segs_v2[2]["status"] == "untranslated"  # Modified Clause 2 (30 -> 45) NOT falsely overwritten!
