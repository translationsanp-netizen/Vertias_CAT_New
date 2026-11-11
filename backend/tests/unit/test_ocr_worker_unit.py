"""Unit & ASGI tests for the isolated `tmu_ocr_worker` service (`ocr_worker/`).

Verifies:
1. `_parse_tesseract_tsv_to_blocks` word/line/block PDF-point bbox & confidence calculation.
2. Honest language-pack availability reporting (`--list-langs` + `.traineddata` disk verification).
3. Zero silent language substitution: requesting an uninstalled language (`pus` when only `eng+fas`
   are installed) raises `OCR_LANGUAGE_PACK_MISSING` instead of falling back to another language.
4. `X-TMU-OCR-Token` shared-secret enforcement, upload byte limits, and `HttpOcrWorkerClient` path redaction.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode
from app.services.ocr_worker_client import map_worker_error_payload_to_domain_error
from tests.fixtures.pdf_fixture_factory import build_scanned_image_only_pdf_bytes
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
    TesseractCliEngineAdapter,
    _parse_tesseract_tsv_to_blocks,
)


def test_tesseract_tsv_parser_preserves_pdf_point_bboxes_confidences_and_rtl_unicode() -> None:
    sample_tsv = "\n".join(
        [
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
            "1\t1\t0\t0\t0\t0\t0\t0\t1190\t1684\t-1\t",
            "2\t1\t1\t0\t0\t0\t80\t120\t420\t60\t-1\t",
            "4\t1\t1\t1\t1\t0\t80\t120\t420\t28\t-1\t",
            "5\t1\t1\t1\t1\t1\t380\t120\t120\t28\t91.4\tقرارداد",
            "5\t1\t1\t1\t1\t2\t250\t120\t110\t28\t88.6\tخدمات",
            "5\t1\t1\t1\t1\t3\t170\t120\t65\t28\t95.0\t2026",
            "5\t1\t1\t1\t1\t4\t80\t120\t75\t28\t85.0\tکابل",
        ]
    )

    blocks, conf_mean, conf_min, total_chars, word_count = _parse_tesseract_tsv_to_blocks(
        sample_tsv,
        scale_x=2.0,
        scale_y=2.0,
        width_pt=595.0,
        height_pt=842.0,
    )
    assert word_count == 4
    assert total_chars > 10
    assert len(blocks) == 1
    assert len(blocks[0].lines) == 1
    assert blocks[0].lines[0].text == "قرارداد خدمات 2026 کابل"
    assert blocks[0].bbox_pt == (40.0, 60.0, 250.0, 74.0)
    assert conf_mean == pytest.approx(90.0, abs=0.2)
    assert conf_min == pytest.approx(85.0, abs=0.1)


def test_honest_traineddata_capabilities_and_zero_silent_language_substitution(
    tmp_path: Path,
) -> None:
    tessdata_dir = tmp_path / "tessdata"
    tessdata_dir.mkdir()
    (tessdata_dir / "eng.traineddata").write_bytes(b"TESS" * 256)
    (tessdata_dir / "fas.traineddata").write_bytes(b"TESS" * 512)
    # `pus.traineddata` intentionally absent on disk even if `--list-langs` were noisy!

    settings = OcrWorkerSettings(
        tesseract_bin="/usr/bin/tesseract",
        tessdata_dir=str(tessdata_dir),
        allowed_langs="eng,fas,pus,ara",
    )
    adapter = TesseractCliEngineAdapter(settings)

    def _fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="tesseract 5.3.0\n leptonica-1.82.0\n", stderr="")
        if "--list-langs" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout='List of available languages in "/tmp/tessdata" (3):\neng\nfas\npus\n',
                stderr="",
            )
        raise AssertionError(f"Unexpected subprocess invocation: {cmd}")

    with patch("shutil.which", return_value="/usr/bin/tesseract"), patch(
        "subprocess.run", side_effect=_fake_run
    ):
        caps = adapter.discover_capabilities()
        assert caps.available is True
        assert caps.engine_name == "tesseract"
        assert caps.engine_version == "5.3.0"
        # `pus` MUST NOT be reported installed because `pus.traineddata` is missing on disk!
        assert caps.installed_lang_packs == ("eng", "fas")

        by_code = {lp["lang_pack"]: lp for lp in caps.language_details}
        assert by_code["eng"]["installed"] is True
        assert by_code["fas"]["installed"] is True
        assert by_code["pus"]["installed"] is False
        assert by_code["ara"]["installed"] is False

        # Requesting uninstalled `pus` (`ps-AF`) MUST fail closed with `OCR_LANGUAGE_PACK_MISSING`
        # and NEVER silently substitute `fas` or `ara`!
        scanned_pdf = build_scanned_image_only_pdf_bytes()
        with pytest.raises(OcrWorkerError) as exc_info:
            adapter.extract_pdf_pages(
                scanned_pdf,
                page_numbers=[1],
                source_locale="ps-AF",
            )
        assert exc_info.value.error_code == "OCR_LANGUAGE_PACK_MISSING"
        assert "pus" in exc_info.value.diagnostics["missing_lang_packs"]


class _FakeOcrEngineAdapter:
    def discover_capabilities(self) -> OcrCapabilities:
        installed = ("ara", "eng", "fas")
        details = [
            {**meta, "installed": code in installed}
            for code, meta in LANGUAGE_PACK_CATALOG.items()
        ]
        return OcrCapabilities(
            available=True,
            engine_name="tesseract",
            engine_version="5.3.0-synthetic",
            tessdata_dir=None,
            installed_lang_packs=installed,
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
        langs = explicit_lang_packs or (["pus"] if source_locale.startswith("ps") else ["eng"])
        if "pus" in langs:
            raise OcrWorkerError(
                "OCR_LANGUAGE_PACK_MISSING",
                "Missing traineddata in /tmp/secret/tessdata for pus.",
                http_status=422,
                diagnostics={"missing_lang_packs": ["pus"]},
            )
        w = OcrWordBox(text="Synthetic", bbox_pt=(40.0, 50.0, 140.0, 72.0), confidence=89.5, word_index=1)
        ln = OcrLineBox(text="Synthetic", bbox_pt=(40.0, 50.0, 140.0, 72.0), confidence_mean=89.5, confidence_min=89.5, words=[w])
        blk = OcrBlockBox(
            block_index=0,
            raw_text="Synthetic",
            normalized_text="Synthetic",
            bbox_pt=(40.0, 50.0, 140.0, 72.0),
            confidence_mean=89.5,
            confidence_min=89.5,
            lines=[ln],
        )
        return [
            OcrPageResult(
                page_number=pno,
                width_pt=595.0,
                height_pt=842.0,
                dpi=dpi or 200,
                lang_packs_used=tuple(langs),
                locale_mapping_note=None,
                engine_name="tesseract",
                engine_version="5.3.0-synthetic",
                duration_ms=11,
                confidence_mean=89.5,
                confidence_min=89.5,
                char_count=9,
                word_count=1,
                blocks=[blk],
            )
            for pno in page_numbers
        ]


def test_ocr_worker_http_token_auth_size_guard_and_domain_error_redaction() -> None:
    settings = OcrWorkerSettings(
        shared_token="unit-test-shared-ocr-secret-token-2026",
        max_input_bytes=120_000,
    )
    app = create_ocr_worker_app(settings=settings, engine_adapter=_FakeOcrEngineAdapter())
    scanned_pdf = build_scanned_image_only_pdf_bytes()

    with TestClient(app) as client:
        # Unauthenticated `/health` works, while `/v1/capabilities` & `/v1/ocr/pdf-pages` enforce `X-TMU-OCR-Token`
        assert client.get("/health").status_code == 200
        assert client.get("/v1/capabilities").status_code == 401

        unauth = client.post(
            "/v1/ocr/pdf-pages",
            files={"file": ("scan.pdf", scanned_pdf, "application/pdf")},
            data={"page_numbers_json": "[1]", "source_locale": "en-US"},
        )
        assert unauth.status_code == 401
        assert unauth.json()["error_code"] == "AUTHORIZATION_DENIED"

        headers = {"X-TMU-OCR-Token": "unit-test-shared-ocr-secret-token-2026"}
        caps = client.get("/v1/capabilities", headers=headers)
        assert caps.status_code == 200
        assert caps.json()["installed_lang_packs"] == ["ara", "eng", "fas"]

        ok = client.post(
            "/v1/ocr/pdf-pages",
            headers=headers,
            files={"file": ("scan.pdf", scanned_pdf, "application/pdf")},
            data={
                "page_numbers_json": "[1]",
                "source_locale": "en-US",
                "explicit_lang_packs_json": '["eng","fas"]',
                "dpi": "180",
            },
        )
        assert ok.status_code == 200
        assert ok.json()["pages"][0]["confidence_mean"] == 89.5
        assert ok.json()["pages"][0]["lang_packs_used"] == ["eng", "fas"]

        # Missing language returns 422 AND `map_worker_error_payload_to_domain_error` redacts filesystem paths
        missing_lang = client.post(
            "/v1/ocr/pdf-pages",
            headers=headers,
            files={"file": ("scan.pdf", scanned_pdf, "application/pdf")},
            data={"page_numbers_json": "[1]", "source_locale": "ps-AF"},
        )
        assert missing_lang.status_code == 422
        dom_err: CatDomainError = map_worker_error_payload_to_domain_error(
            missing_lang.status_code, missing_lang.json()
        )
        assert dom_err.code == DiagnosticErrorCode.OCR_LANGUAGE_PACK_MISSING
        assert "/tmp/secret" not in dom_err.message

        # Oversized upload rejected with 413
        too_big = client.post(
            "/v1/ocr/pdf-pages",
            headers=headers,
            files={"file": ("huge.pdf", b"%PDF-1.7\n" + b"0" * 130_000, "application/pdf")},
            data={"page_numbers_json": "[1]", "source_locale": "en-US"},
        )
        assert too_big.status_code == 413
        assert too_big.json()["error_code"] == "UPLOAD_TOO_LARGE"
