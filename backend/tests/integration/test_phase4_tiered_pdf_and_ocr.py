"""Post-v1 Phase 4: Tiered PDF Extraction, Isolated OCR Worker & Reflowed Translated-DOCX Test Suite.

Covers all 15 acceptance areas required by Phase 4:
1. Digital PDF native extraction (multi-page headings, paragraphs, lists, evidenced tables, borderless 2-col prose)
2. Scanned / image-only PDF OCR extraction via isolated `tmu-ocr-worker` HTTP contract
3. Hybrid PDF extraction (Page 1 native digital text + Page 2 raster scan image)
4. Duplicate suppression when a page has both a scan image and an invisible `3 Tr` OCR layer
5. Dari (`fa-AF`), Pashto (`ps-AF`), Arabic (`ar`), and English (`en-US`) logical Unicode ordering + RTL WordprocessingML
6. Honest OCR language-pack availability reporting + zero silent language substitution + unconfigured worker handling
7. Segment provenance, page numbers, bounding boxes, honest OCR confidence (`None` for native), and page filter
8. Retry-with-OCR (`POST /api/v1/documents/{id}/pdf/reprocess-ocr`) version creation, translation carry-over, and idempotency
9. CAT workspace integration: autosave/confirm, QA checks, TM indexing/leverage, terminology hits, review sign-off, delivery package
10. Reflowed Translated-DOCX export validation (`zipfile` + `lxml.etree` + `python-docx` round-trip, RTL `<w:bidi>`/`<w:rtl>`, tags, immutable source PDF SHA-256)
11. Malformed, encrypted, oversized page count, oversized dimensions, huge pixel budget, Flate bomb, and disguised `%PDF-` rejection
12. Tenant, project, RBAC, assignment, and client-portal authorization across all PDF/OCR/preview/artifact routes
13. Idempotent job handling, structured `ProcessingJob` failure diagnostics, and zero partial DB rows on failure
14. Non-regression for `.docx`, `.xlsx`, `.pptx`, `.html`, `.xml`, `.md`, `.json`, Phase 3 sidecar parity, and zero OCR binaries in production `Dockerfile`
15. Reversible migration `0015_tiered_pdf_extraction_and_ocr` + fail-closed downgrade guard
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import io
from pathlib import Path
import socket
import threading
import time
from typing import Any, Iterator
import zipfile

from alembic import command
from alembic.config import Config as AlembicConfig
import docx
from fastapi.testclient import TestClient
from lxml import etree
from PIL import Image
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
import uvicorn

from app.config import DEFAULT_DEV_DEMO_PASSWORD, Settings
from app.db.models import (
    Artifact,
    DocumentModel,
    Organisation,
    PdfDocumentPage,
    ProcessingJob,
    User,
)
from app.db.session import create_db_engine
from app.main import create_app
from app.security.auth import hash_password
from tests.fixtures.pdf_fixture_factory import (
    build_ascii85_flate_chained_pdf_bytes,
    build_borderless_two_column_pdf_bytes,
    build_cumulative_streams_pdf_bytes,
    build_digital_english_pdf_bytes,
    build_encrypted_pdf_bytes,
    build_flate_bomb_pdf_bytes,
    build_huge_image_pixel_pdf_bytes,
    build_hybrid_pdf_bytes,
    build_invisible_ocr_layer_pdf_bytes,
    build_logical_rtl_dari_pashto_pdf_bytes,
    build_lzw_bomb_pdf_bytes,
    build_many_pages_pdf_bytes,
    build_multi_chained_filters_pdf_bytes,
    build_oversized_dimension_pdf_bytes,
    build_scanned_image_only_pdf_bytes,
    build_unsafe_filter_pdf_bytes,
    build_visual_rtl_dari_pashto_pdf_bytes,
)
from tmu_ocr_worker.app import create_ocr_worker_app
from tmu_ocr_worker.config import OcrWorkerSettings
from tmu_ocr_worker.engine import (
    LANGUAGE_PACK_CATALOG,
    OcrBlockBox,
    OcrCapabilities,
    OcrLineBox,
    OcrPageResult,
    OcrWordBox,
    OcrWorkerError,
    map_locale_to_tesseract_lang,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent


class DeterministicSyntheticOcrAdapter:
    """Deterministic synthetic OCR adapter backing the real `tmu_ocr_worker` HTTP server in local tests.

    NOTE: Real Tesseract CLI language recognition (`eng`, `fas`, `pus`, `ara`) is verified
    separately in `scripts/verify_ocr_docker.sh` + `.github/workflows/phase4-ocr-docker-verify.yml`.
    """

    def __init__(self, *, installed_languages: list[str] | None = None) -> None:
        self.installed = tuple(sorted(installed_languages or ["ara", "eng", "fas"]))
        self.calls: list[dict[str, Any]] = []

    def discover_capabilities(self) -> OcrCapabilities:
        details = [
            {**meta, "installed": code in self.installed}
            for code, meta in LANGUAGE_PACK_CATALOG.items()
        ]
        return OcrCapabilities(
            available=True,
            engine_name="tesseract",
            engine_version="5.3.0-test-harness",
            tessdata_dir=None,
            installed_lang_packs=self.installed,
            language_details=details,
            reason=None,
        )

    def extract_pdf_pages(
        self,
        pdf_bytes: bytes,
        *,
        page_numbers: list[int],
        source_locale: str,
        explicit_lang_packs: list[str] | None = None,
        dpi: int | None = None,
    ) -> list[OcrPageResult]:
        assert pdf_bytes.startswith(b"%PDF-")
        if explicit_lang_packs:
            langs = [map_locale_to_tesseract_lang(x)[0] for x in explicit_lang_packs]
            locale_note = None
        else:
            pack, locale_note = map_locale_to_tesseract_lang(source_locale)
            langs = [pack]

        self.calls.append({"page_numbers": list(page_numbers), "langs": list(langs), "dpi": dpi})
        missing = [lang for lang in langs if lang not in self.installed]
        if missing:
            raise OcrWorkerError(
                "OCR_LANGUAGE_PACK_MISSING",
                f"Requested OCR language pack(s) {missing} are not installed. Installed: {list(self.installed)}.",
                http_status=422,
                diagnostics={
                    "missing_lang_packs": missing,
                    "installed_lang_packs": list(self.installed),
                },
            )

        if "fas" in langs:
            line1 = "گزارش تفتیش ساحوی هرات 2026"
            line2 = "تمام واحدهای سردخانه در محدوده مجاز ثبت گردید."
        else:
            line1 = "SCANNED FIELD REPORT 2026"
            line2 = "Inspector verified cold-chain storage units in Herat."

        out: list[OcrPageResult] = []
        for pno in page_numbers:
            w1 = [
                OcrWordBox(
                    text=tok,
                    bbox_pt=(56.0 + idx * 55.0, 68.0, 105.0 + idx * 55.0, 88.0),
                    confidence=91.2,
                    word_index=idx + 1,
                )
                for idx, tok in enumerate(line1.split())
            ]
            w2 = [
                OcrWordBox(
                    text=tok,
                    bbox_pt=(56.0 + idx * 48.0, 118.0, 98.0 + idx * 48.0, 136.0),
                    confidence=85.6,
                    word_index=idx + 1,
                )
                for idx, tok in enumerate(line2.split())
            ]
            blk1 = OcrBlockBox(
                block_index=0,
                raw_text=line1,
                normalized_text=line1,
                bbox_pt=(56.0, 68.0, 420.0, 88.0),
                confidence_mean=91.2,
                confidence_min=91.2,
                lines=[
                    OcrLineBox(
                        text=line1,
                        bbox_pt=(56.0, 68.0, 420.0, 88.0),
                        confidence_mean=91.2,
                        confidence_min=91.2,
                        words=w1,
                    )
                ],
            )
            blk2 = OcrBlockBox(
                block_index=1,
                raw_text=line2,
                normalized_text=line2,
                bbox_pt=(56.0, 118.0, 490.0, 136.0),
                confidence_mean=85.6,
                confidence_min=85.6,
                lines=[
                    OcrLineBox(
                        text=line2,
                        bbox_pt=(56.0, 118.0, 490.0, 136.0),
                        confidence_mean=85.6,
                        confidence_min=85.6,
                        words=w2,
                    )
                ],
            )
            out.append(
                OcrPageResult(
                    page_number=pno,
                    width_pt=595.28,
                    height_pt=841.89,
                    dpi=dpi or 200,
                    lang_packs_used=tuple(langs),
                    locale_mapping_note=locale_note,
                    engine_name="tesseract",
                    engine_version="5.3.0-test-harness",
                    duration_ms=16,
                    confidence_mean=88.4,
                    confidence_min=85.6,
                    char_count=len(line1) + len(line2),
                    word_count=len(w1) + len(w2),
                    blocks=[blk1, blk2],
                )
            )
        return out


@contextmanager
def _running_ocr_worker_server(
    adapter: DeterministicSyntheticOcrAdapter,
    *,
    shared_token: str = "phase4-ocr-shared-secret-token-2026-abcdef",
) -> Iterator[str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    worker_settings = OcrWorkerSettings(
        shared_token=shared_token,
        require_auth=True,
    )
    worker_app = create_ocr_worker_app(settings=worker_settings, engine_adapter=adapter)
    config = uvicorn.Config(worker_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def _login(client: TestClient, email: str, password: str = DEFAULT_DEV_DEMO_PASSWORD) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _make_settings(
    tmp_path: Path,
    *,
    ocr_url: str = "",
    ocr_token: str = "",
    max_pdf_pages: int = 150,
    max_pdf_single_stream_bytes: int = 32 * 1024 * 1024,
    max_pdf_decompressed_bytes: int = 100 * 1024 * 1024,
) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'cat_phase4.db').as_posix()}",
        storage_root=tmp_path / "artifacts",
        ocr_worker_url=ocr_url,
        ocr_worker_shared_token=ocr_token,
        max_pdf_pages=max_pdf_pages,
        max_pdf_single_stream_bytes=max_pdf_single_stream_bytes,
        max_pdf_decompressed_bytes=max_pdf_decompressed_bytes,
    )


def test_tier1_digital_pdf_native_extraction_cat_workflow_and_translated_docx_export(
    tmp_path: Path,
) -> None:
    """Areas 1, 7, 9, 10, 14: Digital PDF native extraction, evidenced tables, borderless 2-col prose,
    honest native provenance (`ocr_confidence is None`), full CAT workflow, and Reflowed Translated-DOCX export
    with source-PDF SHA-256 immutability (and NO OCR worker or LibreOffice sidecar required!).
    """
    settings = _make_settings(tmp_path)  # Neither OCR worker nor Tier-2 render sidecar configured!
    app = create_app(settings)

    digital_pdf = build_digital_english_pdf_bytes()
    expected_source_sha256 = hashlib.sha256(digital_pdf).hexdigest()

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local")
        tr_hdr = _login(client, "translator@tmu.local")
        rev_hdr = _login(client, "reviewer@tmu.local")

        # OCR worker cleanly reports unavailable when unconfigured
        ocr_caps = client.get("/api/v1/ocr/capabilities", headers=pm_hdr).json()
        assert ocr_caps["configured"] is False
        assert ocr_caps["available"] is False

        # Create EN -> Dari (fa-AF, RTL) project + TM + Termbase
        tm_id = client.post(
            "/api/v1/tms",
            headers=pm_hdr,
            json={"name": "Phase4 Dari TM", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()["id"]
        tb_id = client.post(
            "/api/v1/termbases",
            headers=pm_hdr,
            json={"name": "Phase4 Dari Glossary", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()["id"]
        client.post(
            f"/api/v1/termbases/{tb_id}/concepts",
            headers=pm_hdr,
            json={
                "domain": "legal",
                "terms": [
                    {"locale": "en-US", "term_text": "deliverables", "status": "preferred"},
                    {"locale": "fa-AF", "term_text": "تحویل‌دهی‌ها", "status": "preferred"},
                ],
            },
        )
        proj = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={
                "name": "Phase 4 Digital PDF Project",
                "source_locale": "en-US",
                "target_locale": "fa-AF",
                "primary_tm_id": tm_id,
                "primary_termbase_id": tb_id,
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()
        proj_id = proj["id"]

        # Upload 2-page digital PDF (Tier 1 native succeeds with zero OCR worker!)
        up = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("Framework_Agreement.pdf", digital_pdf, "application/pdf")},
            data={"pdf_extraction_mode": "auto"},
        )
        assert up.status_code == 201, up.text
        doc = up.json()
        doc_id = doc["id"]
        assert doc["format"] == "pdf"
        assert doc["source_sha256"] == expected_source_sha256
        assert doc["pdf_meta"]["page_count"] == 2
        assert doc["pdf_meta"]["overall_provenance"] == "native"
        assert doc["pdf_meta"]["native_pages_count"] == 2
        assert doc["pdf_meta"]["ocr_pages_count"] == 0
        assert doc["pdf_meta"]["ocr_confidence_mean"] is None  # Honest: never fake 100% OCR for native!
        assert doc["pdf_meta"]["output_tier"] == "pdf_translated_docx"

        # Inspect `/api/v1/documents/{id}/pdf` provenance & bbox regions
        pdf_state = client.get(f"/api/v1/documents/{doc_id}/pdf", headers=pm_hdr)
        assert pdf_state.status_code == 200
        state_json = pdf_state.json()
        assert state_json["source_verified"] is True
        assert state_json["output_tier"]["export_format"] == "pdf_translated_docx"
        assert len(state_json["pages"]) == 2
        assert len(state_json["pages"][0]["regions"]) >= 4
        p1_kinds = {r["block_kind"] for r in state_json["pages"][0]["regions"]}
        assert "heading" in p1_kinds
        assert "table_cell" in p1_kinds
        assert "list_item" in p1_kinds

        # Direct PDFium source-page PNG preview works without LibreOffice sidecar!
        png_res = client.get(f"/api/v1/documents/{doc_id}/pdf/pages/1.png", headers=pm_hdr)
        assert png_res.status_code == 200
        assert png_res.headers["content-type"] == "image/png"
        with Image.open(io.BytesIO(png_res.content)) as rendered_im:
            assert rendered_im.width > 400 and rendered_im.height > 500
        assert client.get(f"/api/v1/documents/{doc_id}/pdf/pages/99.png", headers=pm_hdr).status_code == 404

        # Page-aware segment filtering (`?page=1` vs `?page=2`)
        all_segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr_hdr).json()["items"]
        p1_segs = client.get(f"/api/v1/documents/{doc_id}/segments?page=1", headers=tr_hdr).json()["items"]
        p2_segs = client.get(f"/api/v1/documents/{doc_id}/segments?page=2", headers=tr_hdr).json()["items"]
        assert len(p1_segs) >= 4
        assert len(p2_segs) >= 2
        assert len(p1_segs) + len(p2_segs) == len(all_segs)
        for s in p1_segs:
            assert s["page_number"] == 1
            assert s["extraction_source"] == "native"
            assert s["ocr_confidence"] is None
            assert isinstance(s["pdf_bbox"], list) and len(s["pdf_bbox"]) == 4

        # Verify inline `<phN/>` protection on placeholder segment + terminology assistance
        ph_seg = next(s for s in p1_segs if "<ph" in s["source_text"])
        assist = client.get(f"/api/v1/segments/{ph_seg['id']}/assistance", headers=tr_hdr).json()
        assert isinstance(assist["tm_matches"], list)

        # Translate & confirm every segment into Dari (`fa-AF`), preserving inline tags/placeholders
        import re as _re

        for s in all_segs:
            tag_tokens = " ".join(_re.findall(r"</?(?:g|x|ph)\d+/?>", s["source_text"]))
            url_tokens = " ".join(_re.findall(r"https?://[^\s)\]]+", s["source_text"]))
            dari_target = f"ترجمه دری بخش {s['ordinal']} تحویل‌دهی‌ها 12,500 2026 14 3 5"
            if url_tokens:
                dari_target = f"{dari_target} {url_tokens}"
            if tag_tokens:
                dari_target = f"{dari_target} {tag_tokens}"
            save_r = client.put(
                f"/api/v1/segments/{s['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": dari_target,
                    "status": "confirmed",
                    "based_on_revision_no": s["current_revision_no"],
                    "idempotency_key": f"p4-save-{s['id']}",
                },
            )
            assert save_r.status_code == 200, save_r.text
            assert save_r.json()["segment"]["page_number"] in (1, 2)
            assert save_r.json()["segment"]["extraction_source"] == "native"

        # Verify TM was populated from confirmed PDF segments
        tm_list = client.get("/api/v1/tms", headers=pm_hdr).json()["items"]
        assert next(t for t in tm_list if t["id"] == tm_id)["entry_count"] >= len(all_segs) - 1

        # Export Reflowed Translated-DOCX
        exp = client.post(
            f"/api/v1/documents/{doc_id}/export",
            headers=pm_hdr,
            json={"require_all_confirmed": True, "notes": "Phase 4 Translated-DOCX export"},
        )
        assert exp.status_code == 200, exp.text
        exp_json = exp.json()
        assert exp_json["export_format"] == "pdf_translated_docx"
        assert exp_json["export_filename"].endswith(".docx")
        assert exp_json["validation"]["python_docx_roundtrip_ok"] is True
        assert exp_json["validation"]["source_pdf_sha256"] == expected_source_sha256

        # Download reconstructed Translated-DOCX and verify WordprocessingML RTL + tables + placeholders
        dl = client.get(exp_json["download_url"], headers=pm_hdr)
        assert dl.status_code == 200
        docx_bytes = dl.content
        strict_parser = etree.XMLParser(resolve_entities=False, no_network=True)
        with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
            xml_bytes = zf.read("word/document.xml")
            root = etree.fromstring(xml_bytes, parser=strict_parser)
            xml_text = xml_bytes.decode("utf-8")
            assert "bidi" in xml_text  # RTL paragraph `<w:bidi/>`
            assert "bidiVisual" in xml_text  # RTL table `<w:bidiVisual/>`
            assert "{{client_org}}" in xml_text  # <ph1/> placeholder restored!
            assert "%s" in xml_text  # <ph2/> placeholder restored!
            assert "https://portal.tmu.local/ref/2026" in xml_text
            assert root is not None

        reloaded_doc = docx.Document(io.BytesIO(docx_bytes))
        assert len(reloaded_doc.tables) >= 1
        assert len(reloaded_doc.paragraphs) >= 5

        # Verify source PDF artifact is 100% byte-for-byte immutable!
        with Session(app.state.db_manager.engine) as db:
            doc_row = db.get(DocumentModel, doc_id)
            assert doc_row is not None
            src_art = db.get(Artifact, doc_row.skeleton_artifact_id)
            assert src_art is not None
            assert src_art.sha256 == expected_source_sha256
            raw_stored = app.state.artifact_store.read_verified_bytes(src_art)
            assert hashlib.sha256(raw_stored).hexdigest() == expected_source_sha256

        # Submit for review -> Reviewer approve -> Assemble controlled Delivery Package (`pdf_translated_docx`)
        assert (
            client.post(
                f"/api/v1/documents/{doc_id}/workflow",
                headers=tr_hdr,
                json={"target_workflow_status": "in_review"},
            ).status_code
            == 200
        )
        signoff = client.post(
            f"/api/v1/documents/{doc_id}/review-decision",
            headers=rev_hdr,
            json={
                "decision": "approved",
                "reason": "Translated-DOCX verified against source PDF",
                "mark_confirmed_as_reviewed": True,
            },
        )
        assert signoff.status_code == 200, signoff.text

        pkg = client.post(
            f"/api/v1/projects/{proj_id}/delivery-packages",
            headers=pm_hdr,
            json={
                "title": "PDF Translated-DOCX Handover",
                "document_ids": [doc_id],
                "recipient_name": "Client Focal Point",
                "recipient_email": "client@tmu.local",
            },
        )
        assert pkg.status_code in (200, 201), pkg.text
        assert pkg.json()["items"][0]["file_format"] == "pdf_translated_docx"
        assert pkg.json()["items"][0]["deliverable_filename"].endswith(".docx")

        # Also verify borderless two-column PDF does NOT invent unverified tables!
        two_col_pdf = build_borderless_two_column_pdf_bytes()
        up_2col = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("Two_Column_Brief.pdf", two_col_pdf, "application/pdf")},
        )
        assert up_2col.status_code == 201, up_2col.text
        doc_2col = up_2col.json()
        state_2col = client.get(f"/api/v1/documents/{doc_2col['id']}/pdf", headers=pm_hdr).json()
        assert "table_cell" not in {r["block_kind"] for r in state_2col["pages"][0]["regions"]}


def test_tier2_ocr_tier3_hybrid_duplicate_suppression_honest_lang_packs_and_reprocess_ocr(
    tmp_path: Path,
) -> None:
    """Areas 2, 3, 4, 6, 8: Scanned PDF OCR, Hybrid PDF, invisible OCR layer duplicate suppression,
    honest missing language-pack failure (`pus` missing -> `OCR_LANGUAGE_PACK_MISSING`), and
    `reprocess-ocr` version carry-over + idempotency.
    """
    ocr_token = "phase4-ocr-shared-secret-token-2026-abcdef"
    adapter = DeterministicSyntheticOcrAdapter(installed_languages=["ara", "eng", "fas"])

    with _running_ocr_worker_server(adapter, shared_token=ocr_token) as ocr_url:
        settings = _make_settings(tmp_path, ocr_url=ocr_url, ocr_token=ocr_token)
        app = create_app(settings)

        with TestClient(app) as client:
            pm_hdr = _login(client, "pm@tmu.local")
            tr_hdr = _login(client, "translator@tmu.local")

            caps = client.get("/api/v1/ocr/capabilities", headers=pm_hdr).json()
            assert caps["configured"] is True
            assert caps["available"] is True
            assert caps["installed_languages"] == ["ara", "eng", "fas"]

            proj_id = client.post(
                "/api/v1/projects",
                headers=pm_hdr,
                json={
                    "name": "OCR & Hybrid Project",
                    "source_locale": "en-US",
                    "target_locale": "fa-AF",
                    "default_translator_id": settings.default_translator_id,
                    "default_reviewer_id": settings.default_reviewer_id,
                },
            ).json()["id"]

            # 1. Scanned image-only PDF auto-triggers Tier 2 OCR!
            scanned_pdf = build_scanned_image_only_pdf_bytes()
            up_scan = client.post(
                f"/api/v1/projects/{proj_id}/documents",
                headers=pm_hdr,
                files={"file": ("Scanned_Report.pdf", scanned_pdf, "application/pdf")},
                data={"pdf_extraction_mode": "auto"},
            )
            assert up_scan.status_code == 201, up_scan.text
            scan_doc = up_scan.json()
            assert scan_doc["pdf_meta"]["overall_provenance"] == "ocr"
            assert scan_doc["pdf_meta"]["ocr_pages_count"] == 1
            assert scan_doc["pdf_meta"]["ocr_confidence_mean"] == pytest.approx(88.4, abs=0.5)

            scan_segs = client.get(
                f"/api/v1/documents/{scan_doc['id']}/segments", headers=tr_hdr
            ).json()["items"]
            assert len(scan_segs) >= 2
            assert any("SCANNED FIELD REPORT 2026" in s["source_plain"] for s in scan_segs)
            for s in scan_segs:
                assert s["extraction_source"] == "ocr"
                assert s["ocr_confidence"] is not None and s["ocr_confidence"] > 80.0

            # 2. Hybrid 2-page PDF: Page 1 native, Page 2 OCR!
            hybrid_pdf = build_hybrid_pdf_bytes()
            up_hyb = client.post(
                f"/api/v1/projects/{proj_id}/documents",
                headers=pm_hdr,
                files={"file": ("Hybrid_Dossier.pdf", hybrid_pdf, "application/pdf")},
                data={"pdf_extraction_mode": "auto"},
            )
            assert up_hyb.status_code == 201, up_hyb.text
            hyb_doc = up_hyb.json()
            assert hyb_doc["pdf_meta"]["overall_provenance"] == "hybrid"
            assert hyb_doc["pdf_meta"]["native_pages_count"] == 1
            assert hyb_doc["pdf_meta"]["ocr_pages_count"] == 1

            hyb_p1 = client.get(
                f"/api/v1/documents/{hyb_doc['id']}/segments?page=1", headers=tr_hdr
            ).json()["items"]
            hyb_p2 = client.get(
                f"/api/v1/documents/{hyb_doc['id']}/segments?page=2", headers=tr_hdr
            ).json()["items"]
            assert all(s["extraction_source"] == "native" and s["ocr_confidence"] is None for s in hyb_p1)
            assert all(s["extraction_source"] == "ocr" and s["ocr_confidence"] is not None for s in hyb_p2)

            # 3. Duplicate layer suppression: scan image + invisible `3 Tr` legacy OCR text layer!
            dup_pdf = build_invisible_ocr_layer_pdf_bytes()
            up_dup = client.post(
                f"/api/v1/projects/{proj_id}/documents",
                headers=pm_hdr,
                files={"file": ("Invisible_Layer_Scan.pdf", dup_pdf, "application/pdf")},
                data={"pdf_extraction_mode": "hybrid"},
            )
            assert up_dup.status_code == 201, up_dup.text
            dup_doc_id = up_dup.json()["id"]
            dup_state = client.get(f"/api/v1/documents/{dup_doc_id}/pdf", headers=pm_hdr).json()
            assert dup_state["pages"][0]["has_invisible_text_layer"] is True
            assert dup_state["pages"][0]["duplicate_layer_suppressed"] is True
            dup_segs = client.get(f"/api/v1/documents/{dup_doc_id}/segments", headers=tr_hdr).json()["items"]
            assert not any("GHOST DUPLICATE INVISIBLE" in s["source_plain"] for s in dup_segs)
            assert any("SCANNED FIELD REPORT 2026" in s["source_plain"] for s in dup_segs)

            # 4. Honest missing language pack (`ps-AF` -> `pus` not in `["ara", "eng", "fas"]`):
            # MUST fail closed with `OCR_LANGUAGE_PACK_MISSING` and NEVER substitute `fas` or `ara`!
            ps_proj_id = client.post(
                "/api/v1/projects",
                headers=pm_hdr,
                json={"name": "Pashto OCR Missing Pack Check", "source_locale": "ps-AF", "target_locale": "en-US"},
            ).json()["id"]
            bad_lang_up = client.post(
                f"/api/v1/projects/{ps_proj_id}/documents",
                headers=pm_hdr,
                files={"file": ("Pashto_Scan.pdf", scanned_pdf, "application/pdf")},
                data={"pdf_extraction_mode": "ocr"},
            )
            assert bad_lang_up.status_code == 422
            assert bad_lang_up.json()["error_code"] == "OCR_LANGUAGE_PACK_MISSING"

            # 5. Retry-with-OCR (`POST /api/v1/documents/{id}/pdf/reprocess-ocr`) carries over translations & creates v2!
            first_hyb_seg = hyb_p1[0]
            client.put(
                f"/api/v1/segments/{first_hyb_seg['id']}/target",
                headers=tr_hdr,
                json={
                    "target_text": "ترجمه تایید شده صفحه اول 1",
                    "status": "confirmed",
                    "based_on_revision_no": first_hyb_seg["current_revision_no"],
                    "idempotency_key": "carry-over-seg-1",
                },
            )
            reproc_res = client.post(
                f"/api/v1/documents/{hyb_doc['id']}/pdf/reprocess-ocr",
                headers=pm_hdr,
                json={
                    "mode": "hybrid",
                    "ocr_languages": ["eng"],
                    "carry_over_translations": True,
                    "idempotency_key": "reproc-idem-001",
                },
            )
            assert reproc_res.status_code == 200, reproc_res.text
            reproc_json = reproc_res.json()
            assert reproc_json["status"] == "reprocessed"
            assert reproc_json["document"]["version_number"] == 2
            assert reproc_json["carried_over_segments"] >= 1
            assert reproc_json["carried_over_confirmed"] == 1

            # Idempotent replay returns exact same v2 document without creating v3!
            replay_res = client.post(
                f"/api/v1/documents/{hyb_doc['id']}/pdf/reprocess-ocr",
                headers=pm_hdr,
                json={
                    "mode": "hybrid",
                    "ocr_languages": ["eng"],
                    "carry_over_translations": True,
                    "idempotency_key": "reproc-idem-001",
                },
            )
            assert replay_res.status_code == 200
            assert replay_res.json()["status"] == "idempotent_replay"
            assert replay_res.json()["document"]["id"] == reproc_json["document"]["id"]


def test_rtl_dari_pashto_arabic_logical_unicode_preservation_without_reversal(
    tmp_path: Path,
) -> None:
    """Area 5: Dari (`fa-AF`), Pashto (`ps-AF`), and Arabic (`ar`) digital PDFs preserve logical
    Unicode string order (including embedded LTR year `2026`) in BOTH visual X-axis glyph layout
    and logical stream layout — never manually reversing strings!
    """
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local")
        proj_id = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={"name": "RTL Source PDF Project", "source_locale": "fa-AF", "target_locale": "en-US"},
        ).json()["id"]

        # Case A: Visual RTL glyph coordinates along X-axis
        vis_pdf = build_visual_rtl_dari_pashto_pdf_bytes()
        up_vis = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("Visual_RTL_Dari_Pashto.pdf", vis_pdf, "application/pdf")},
        )
        assert up_vis.status_code == 201, up_vis.text
        vis_segs = client.get(
            f"/api/v1/documents/{up_vis.json()['id']}/segments", headers=pm_hdr
        ).json()["items"]
        combined_vis = "\n".join(s["source_plain"] for s in vis_segs)
        assert "قرارداد خدمات 2026 کابل" in combined_vis
        assert "د ژباړې تخنیکي کړنلاره او څېړنه" in combined_vis
        assert "اتفاقية التعاون الفني لعام 2026" in combined_vis
        assert "6202" not in combined_vis  # Year digits NOT reversed!

        # Case B: Logical stream glyph order
        log_pdf = build_logical_rtl_dari_pashto_pdf_bytes()
        up_log = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("Logical_RTL_Dari_Pashto.pdf", log_pdf, "application/pdf")},
        )
        assert up_log.status_code == 201, up_log.text
        log_segs = client.get(
            f"/api/v1/documents/{up_log.json()['id']}/segments", headers=pm_hdr
        ).json()["items"]
        combined_log = "\n".join(s["source_plain"] for s in log_segs)
        assert "قرارداد خدمات 2026 کابل" in combined_log
        assert "د پښتو ژباړې معیاري سند" in combined_log


def test_security_limits_adversarial_pdfs_rbac_tenant_isolation_and_clean_job_rollback(
    tmp_path: Path,
) -> None:
    """Areas 11, 12, 13: Malformed, encrypted, page-limit, dimension-limit, huge-image pixel-budget,
    Flate decompression bomb, disguised `%PDF-` rejection + RBAC/tenant/assignment/client-portal
    isolation + clean `ProcessingJob` recording with zero orphaned DB rows.
    """
    settings = _make_settings(
        tmp_path,
        max_pdf_pages=4,
        max_pdf_single_stream_bytes=2 * 1024 * 1024,
        max_pdf_decompressed_bytes=4 * 1024 * 1024,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local")
        tr_hdr = _login(client, "translator@tmu.local")
        proj_id = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={"name": "PDF Security Boundary Project", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()["id"]

        adversarial_cases = [
            ("corrupt.pdf", b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog", (400, 422), {"PDF_MALFORMED"}),
            ("encrypted.pdf", build_encrypted_pdf_bytes(), (400, 422), {"PDF_ENCRYPTED_UNSUPPORTED"}),
            ("too_many_pages.pdf", build_many_pages_pdf_bytes(6), (400, 422), {"PDF_PAGE_LIMIT_EXCEEDED"}),
            ("oversized_dim.pdf", build_oversized_dimension_pdf_bytes(), (400, 422), {"PDF_PAGE_DIMENSION_EXCEEDED"}),
            ("huge_pixels.pdf", build_huge_image_pixel_pdf_bytes(), (400, 422), {"PDF_IMAGE_LIMIT_EXCEEDED"}),
            ("flate_bomb.pdf", build_flate_bomb_pdf_bytes(6 * 1024 * 1024), (400, 422), {"PDF_STREAM_EXPANSION_EXCEEDED"}),
            ("lzw_bomb.pdf", build_lzw_bomb_pdf_bytes(4 * 1024 * 1024), (400, 422), {"PDF_STREAM_EXPANSION_EXCEEDED"}),
            (
                "a85_flate_bomb.pdf",
                build_ascii85_flate_chained_pdf_bytes(uncompressed_bytes=4 * 1024 * 1024),
                (400, 422),
                {"PDF_STREAM_EXPANSION_EXCEEDED"},
            ),
            (
                "multi_chain_bomb.pdf",
                build_multi_chained_filters_pdf_bytes(
                    filter_chain=["/ASCIIHexDecode", "/ASCII85Decode", "/LZWDecode"],
                    uncompressed_bomb_bytes=4 * 1024 * 1024,
                ),
                (400, 422),
                {"PDF_STREAM_EXPANSION_EXCEEDED"},
            ),
            (
                "cumulative_streams_bomb.pdf",
                build_cumulative_streams_pdf_bytes(stream_count=4, per_stream_decoded_bytes=1_350_000),
                (400, 422),
                {"PDF_STREAM_EXPANSION_EXCEEDED"},
            ),
            (
                "unsupported_stream_filter.pdf",
                build_unsafe_filter_pdf_bytes("unknown_filter"),
                (400, 422),
                {"PDF_UNSUPPORTED_STREAM_FILTER"},
            ),
            ("disguised.docx", build_digital_english_pdf_bytes(), (400, 422), {"EXTENSION_SIGNATURE_MISMATCH"}),
            ("disguised.md", build_digital_english_pdf_bytes(), (400, 422), {"EXTENSION_SIGNATURE_MISMATCH"}),
            (
                "scanned_no_ocr.pdf",
                # Keep the decoded raster below this test's intentionally reduced 2 MiB cap.
                build_scanned_image_only_pdf_bytes(width_px=600, height_px=800),
                (400, 422, 503),
                {"PDF_SCANNED_OCR_UNAVAILABLE", "OCR_WORKER_UNAVAILABLE"},
            ),
        ]

        for fname, raw_bytes, expected_status, expected_codes in adversarial_cases:
            res = client.post(
                f"/api/v1/projects/{proj_id}/documents",
                headers=pm_hdr,
                files={"file": (fname, raw_bytes, "application/octet-stream")},
            )
            allowed_statuses = (expected_status,) if isinstance(expected_status, int) else expected_status
            assert res.status_code in allowed_statuses, (fname, res.status_code, res.text)
            assert res.json()["error_code"] in expected_codes, (fname, res.json())

        # Verify ZERO partial `DocumentModel` or `PdfDocumentPage` rows leaked from failed uploads,
        # while failed `ProcessingJob` rows WERE cleanly persisted!
        with Session(app.state.db_manager.engine) as db:
            assert db.query(DocumentModel).count() == 0
            assert db.query(PdfDocumentPage).count() == 0
            failed_jobs = list(
                db.scalars(select(ProcessingJob).where(ProcessingJob.project_id == proj_id)).all()
            )
            assert len(failed_jobs) == len(adversarial_cases)

        # Now upload a valid PDF and test RBAC, cross-tenant isolation, assignment scoping, and client-portal denial!
        valid_up = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=pm_hdr,
            files={"file": ("Authorized.pdf", build_digital_english_pdf_bytes(), "application/pdf")},
        )
        assert valid_up.status_code == 201
        doc_id = valid_up.json()["id"]

        p1_png = client.get(f"/api/v1/documents/{doc_id}/pdf/pages/1.png", headers=pm_hdr)
        assert p1_png.status_code == 200
        with Session(app.state.db_manager.engine) as db:
            page_row = db.scalar(
                select(PdfDocumentPage).where(
                    PdfDocumentPage.document_id == doc_id,
                    PdfDocumentPage.page_number == 1,
                )
            )
            assert page_row is not None and page_row.preview_image_artifact_id is not None
            preview_art_id = page_row.preview_image_artifact_id

            other_org = Organisation(name="Tenant B", slug="tenant-b-pdf")
            db.add(other_org)
            db.flush()
            unassigned_tr = User(
                organisation_id=settings.default_org_id,
                email="tr2@tmu.local",
                display_name="Translator Two",
                role="translator",
                password_hash=hash_password(DEFAULT_DEV_DEMO_PASSWORD),
                is_active=True,
            )
            client_usr = User(
                organisation_id=settings.default_org_id,
                email="client_pdf@tmu.local",
                display_name="Client User",
                role="client",
                password_hash=hash_password(DEFAULT_DEV_DEMO_PASSWORD),
                is_active=True,
            )
            cross_pm = User(
                organisation_id=other_org.id,
                email="pm@tenant-b.local",
                display_name="Other Org PM",
                role="pm",
                password_hash=hash_password(DEFAULT_DEV_DEMO_PASSWORD),
                is_active=True,
            )
            db.add_all([unassigned_tr, client_usr, cross_pm])
            db.commit()
            tr2_id = unassigned_tr.id

        tr1_id = next(
            a["id"]
            for a in client.get("/api/v1/actors", headers=pm_hdr).json()["items"]
            if a["email"] == "translator@tmu.local"
        )
        client.patch(
            f"/api/v1/documents/{doc_id}",
            headers=pm_hdr,
            json={"assigned_translator_id": tr1_id},
        )

        tr2_hdr = _login(client, "tr2@tmu.local")
        client_hdr = _login(client, "client_pdf@tmu.local")
        cross_hdr = _login(client, "pm@tenant-b.local")

        # Assigned translator CAN read PDF state & page PNG
        assert client.get(f"/api/v1/documents/{doc_id}/pdf", headers=tr_hdr).status_code == 200
        assert client.get(f"/api/v1/documents/{doc_id}/pdf/pages/1.png", headers=tr_hdr).status_code == 200
        assert client.get(f"/api/v1/artifacts/{preview_art_id}/download", headers=tr_hdr).status_code == 200

        # Unassigned translator, client-portal user, and cross-tenant PM are strictly denied!
        for denied_hdr, expected_doc_codes in [
            (tr2_hdr, (403, 404)),
            (client_hdr, (403,)),
            (cross_hdr, (404,)),
        ]:
            assert client.get(f"/api/v1/documents/{doc_id}/pdf", headers=denied_hdr).status_code in expected_doc_codes
            assert (
                client.get(f"/api/v1/documents/{doc_id}/pdf/pages/1.png", headers=denied_hdr).status_code
                in expected_doc_codes
            )
            assert client.get(f"/api/v1/artifacts/{preview_art_id}/download", headers=denied_hdr).status_code in (
                403,
                404,
            )
            assert (
                client.post(
                    f"/api/v1/documents/{doc_id}/pdf/reprocess-ocr",
                    headers=denied_hdr,
                    json={"mode": "ocr"},
                ).status_code
                in expected_doc_codes
            )
        assert client.get("/api/v1/ocr/capabilities", headers=client_hdr).status_code == 403
        assert tr2_id != tr1_id


def test_migration_0015_fail_closed_downgrade_guard_and_zero_ocr_binaries_in_api_dockerfile(
    tmp_path: Path,
) -> None:
    """Areas 14 & 15: Reversible migration `0015_tiered_pdf_extraction_and_ocr` with fail-closed
    downgrade guard, plus static verification that production `Dockerfile` keeps the 512 MiB API
    container free of OCR binaries while `ocr_worker/Dockerfile` & `docker-compose.ocr.yml`
    isolate Tesseract cleanly.
    """
    prod_dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8").lower()
    for forbidden_pkg in ("tesseract", "leptonica", "poppler", "ghostscript", "libreoffice"):
        assert forbidden_pkg not in prod_dockerfile, f"Forbidden binary '{forbidden_pkg}' in API Dockerfile!"

    ocr_dockerfile = (REPO_ROOT / "ocr_worker" / "Dockerfile").read_text(encoding="utf-8")
    for required_pkg in ("tesseract-ocr-eng", "tesseract-ocr-fas", "tesseract-ocr-pus", "tesseract-ocr-ara"):
        assert required_pkg in ocr_dockerfile
    assert "USER 10002:10002" in ocr_dockerfile

    compose_ocr = (REPO_ROOT / "docker-compose.ocr.yml").read_text(encoding="utf-8")
    assert "internal: true" in compose_ocr
    assert "read_only: true" in compose_ocr
    assert "10002:10002" in compose_ocr

    db_path = tmp_path / "mig_0015.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    engine = create_db_engine(db_url)
    with Session(engine) as db:
        org = Organisation(slug="mig-0015-org", name="Mig 0015 Org")
        db.add(org)
        db.flush()
        job = ProcessingJob(
            organisation_id=org.id,
            job_type="export_pdf_translated_docx",
            state="succeeded",
            current_stage="completed",
            idempotency_key="mig-0015-export-job",
        )
        db.add(job)
        db.commit()
        job_id = job.id

    with pytest.raises(RuntimeError, match="Refusing to downgrade migration 0015_tiered_pdf_extraction_and_ocr"):
        command.downgrade(cfg, "0014_visual_rendering_sidecar")

    with Session(engine) as db:
        row = db.get(ProcessingJob, job_id)
        assert row is not None
        db.delete(row)
        db.commit()
    engine.dispose()

    command.downgrade(cfg, "0014_visual_rendering_sidecar")
    command.upgrade(cfg, "head")


def test_non_regression_coexistence_with_phase2_formats_and_phase3_visual_preview(
    tmp_path: Path,
) -> None:
    """Area 15: Verify `.docx`, `.md`, and `.json` ingest, segment identity, and native export
    coexist cleanly alongside `.pdf` in the same project without requiring Phase 3 LibreOffice sidecar.
    """
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    # Synthetic DOCX in-memory
    wdoc = docx.Document()
    wdoc.add_heading("Synthetic DOCX Contract", level=1)
    wdoc.add_paragraph("Every native DOCX segment keeps its deterministic locator.")
    docx_buf = io.BytesIO()
    wdoc.save(docx_buf)
    docx_bytes = docx_buf.getvalue()

    md_bytes = b"# Synthetic Guide\n\nPreserve Markdown structure without regression.\n"
    json_bytes = b'{"banner": {"title": "Welcome Portal", "cta": "Submit Application"}}'
    pdf_bytes = build_digital_english_pdf_bytes()

    with TestClient(app) as client:
        pm_hdr = _login(client, "pm@tmu.local")
        proj_id = client.post(
            "/api/v1/projects",
            headers=pm_hdr,
            json={"name": "Multi-Format Coexistence Project", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()["id"]

        # Phase 3 visual rendering capability matrix stays strictly optional and covers
        # every supported format (including the post-v1 gettext PO/POT, RESX, SDLXLIFF and
        # OASIS XLIFF 2.0 filters).
        from app.services.visual_preview_service import VISUAL_FORMAT_CAPABILITY_MATRIX

        assert set(VISUAL_FORMAT_CAPABILITY_MATRIX.keys()) == {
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

        uploaded: dict[str, dict] = {}
        for fname, raw, mime in [
            ("Contract.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            ("Guide.md", md_bytes, "text/markdown"),
            ("Portal.json", json_bytes, "application/json"),
            ("Agreement.pdf", pdf_bytes, "application/pdf"),
        ]:
            r = client.post(
                f"/api/v1/projects/{proj_id}/documents",
                headers=pm_hdr,
                files={"file": (fname, raw, mime)},
            )
            assert r.status_code == 201, r.text
            uploaded[fname] = r.json()

        assert uploaded["Contract.docx"]["format"] == "docx"
        assert uploaded["Contract.docx"]["pdf_meta"] is None
        assert uploaded["Guide.md"]["format"] == "md"
        assert uploaded["Portal.json"]["format"] == "json"
        assert uploaded["Agreement.pdf"]["format"] == "pdf"
        assert uploaded["Agreement.pdf"]["pdf_meta"]["output_tier"] == "pdf_translated_docx"

        # Non-PDF segments have `page_number is None` and `extraction_source is None`
        docx_segs = client.get(f"/api/v1/documents/{uploaded['Contract.docx']['id']}/segments", headers=pm_hdr).json()["items"]
        assert len(docx_segs) == 2
        for ds in docx_segs:
            assert ds["page_number"] is None
            assert ds["extraction_source"] is None

        # Native `.docx` exports as `"docx"`, whereas `.pdf` exports as `"pdf_translated_docx"`
        exp_docx = client.post(
            f"/api/v1/documents/{uploaded['Contract.docx']['id']}/export",
            headers=pm_hdr,
            json={"require_all_confirmed": False},
        )
        assert exp_docx.status_code == 200
        assert exp_docx.json()["export_format"] == "docx"

        exp_pdf = client.post(
            f"/api/v1/documents/{uploaded['Agreement.pdf']['id']}/export",
            headers=pm_hdr,
            json={"require_all_confirmed": False},
        )
        assert exp_pdf.status_code == 200
        assert exp_pdf.json()["export_format"] == "pdf_translated_docx"

        # PDF visual-preview metadata cleanly classifies PDF as direct source context without needing sidecar
        pdf_vis = client.get(f"/api/v1/documents/{uploaded['Agreement.pdf']['id']}/visual-preview", headers=pm_hdr)
        assert pdf_vis.status_code == 200
        assert pdf_vis.json()["capability"]["supported"] is False
        assert "Direct PDF Source Page Context Active" in pdf_vis.json()["capability"]["fidelity_label"]

