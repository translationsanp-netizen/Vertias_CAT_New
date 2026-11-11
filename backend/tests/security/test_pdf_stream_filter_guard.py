"""Targeted security regression suite for bounded PDF stream filter & filter-chain accounting.

Verifies `backend/app/security/pdf_guard.py` across:
1. `/LZWDecode` and `/LZW` single-stream expansion-limit violations (including `/EarlyChange 0`)
2. `/FlateDecode` and `/Fl` single-stream & compression-ratio violations
3. Chained `[/ASCII85Decode, /FlateDecode]` and `[/A85, /Fl]` streams (both bombs and legitimate text)
4. Multi-stage chained filters (`[/ASCIIHexDecode, /ASCII85Decode, /FlateDecode]`,
   `[/ASCIIHexDecode, /ASCII85Decode, /LZWDecode]`, `[/FlateDecode, /FlateDecode]`, chain-depth ceiling,
   and unsupported/unsafe filter combinations)
5. Cumulative decoded-byte ceiling (`max_pdf_decompressed_bytes`) across multiple streams that
   individually stay below `max_pdf_single_stream_bytes`
6. Legitimate compressed PDFs (LZW content streams, chained Hex+ASCII85+Flate streams, PNG Predictor 12
   Flate streams, RunLength streams, JPEG `/DCTDecode` images, and standard ReportLab PDFs) passing
   without false positives and extracting cleanly end-to-end.
"""

from __future__ import annotations

import io
from pathlib import Path

from fastapi.testclient import TestClient
import pypdf
from pypdf.generic import ArrayObject, DictionaryObject, EncodedStreamObject, NameObject, NumberObject
import pytest
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import DocumentModel, PdfDocumentPage, ProcessingJob
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.pdf.parser import parse_pdf_document
from app.main import create_app
from app.security.pdf_guard import validate_pdf_document_safety
from tests.fixtures.pdf_fixture_factory import (
    build_ascii85_flate_chained_pdf_bytes,
    build_cumulative_streams_pdf_bytes,
    build_digital_english_pdf_bytes,
    build_flate_bomb_pdf_bytes,
    build_hybrid_pdf_bytes,
    build_invisible_ocr_layer_pdf_bytes,
    build_legitimate_compressed_variants_pdf_bytes,
    build_lzw_bomb_pdf_bytes,
    build_multi_chained_filters_pdf_bytes,
    build_scanned_image_only_pdf_bytes,
    build_unsafe_filter_pdf_bytes,
    encode_pdf_lzw_bytes,
)


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": f"sqlite:///{(tmp_path / 'pdf_guard_sec.db').as_posix()}",
        "storage_root": tmp_path / "artifacts",
        "environment": "test",
        "render_worker_enabled": False,
        "max_pdf_single_stream_bytes": 2 * 1024 * 1024,  # 2 MiB per-stream cap for fast tests
        "max_pdf_decompressed_bytes": 4 * 1024 * 1024,   # 4 MiB cumulative cap for fast tests
        "max_pdf_stream_compression_ratio": 150.0,
        "max_pdf_filter_chain_depth": 8,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _write_pdf(tmp_path: Path, name: str, payload: bytes) -> Path:
    p = tmp_path / name
    p.write_bytes(payload)
    return p


@pytest.mark.parametrize(
    ("filter_name", "early_change"),
    [
        ("/LZWDecode", 1),
        ("/LZW", 1),
        ("/LZWDecode", 0),
    ],
)
def test_lzw_stream_expansion_limit_violations(
    tmp_path: Path,
    filter_name: str,
    early_change: int,
) -> None:
    settings = _settings(tmp_path, max_pdf_single_stream_bytes=1 * 1024 * 1024)
    pdf_bytes = build_lzw_bomb_pdf_bytes(
        2 * 1024 * 1024 + 65_536,
        filter_name=filter_name,
        early_change=early_change,
    )
    pdf_path = _write_pdf(tmp_path, f"lzw_bomb_{filter_name.strip('/')}_{early_change}.pdf", pdf_bytes)

    with pytest.raises(CatDomainError) as exc_info:
        validate_pdf_document_safety(pdf_path, pdf_path.name, settings)

    err = exc_info.value
    assert err.code == DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED
    assert err.stage == ProcessingStage.PDF_SAFETY_CHECK
    assert err.http_status == 422
    assert err.diagnostics.get("filter") == filter_name
    assert err.diagnostics.get("limit_kind") == "single_stream"


@pytest.mark.parametrize("filter_name", ["/FlateDecode", "/Fl"])
def test_flate_stream_expansion_and_ratio_violations(
    tmp_path: Path,
    filter_name: str,
) -> None:
    # 1. Per-stream expansion limit violation
    settings_single = _settings(tmp_path, max_pdf_single_stream_bytes=1 * 1024 * 1024)
    pdf_bytes = build_flate_bomb_pdf_bytes(3 * 1024 * 1024, filter_name=filter_name)
    pdf_path = _write_pdf(tmp_path, f"flate_bomb_{filter_name.strip('/')}.pdf", pdf_bytes)

    with pytest.raises(CatDomainError) as exc_info:
        validate_pdf_document_safety(pdf_path, pdf_path.name, settings_single)

    err = exc_info.value
    assert err.code == DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED
    assert err.diagnostics.get("filter") == filter_name
    assert err.diagnostics.get("limit_kind") == "single_stream"

    # 2. Compression ratio violation even when single-stream cap is larger (e.g. 16 MiB)
    settings_ratio = _settings(
        tmp_path,
        max_pdf_single_stream_bytes=16 * 1024 * 1024,
        max_pdf_decompressed_bytes=32 * 1024 * 1024,
        max_pdf_stream_compression_ratio=120.0,
    )
    with pytest.raises(CatDomainError) as ratio_exc:
        validate_pdf_document_safety(pdf_path, pdf_path.name, settings_ratio)
    assert ratio_exc.value.code == DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED
    assert ratio_exc.value.diagnostics.get("ratio", 0) > 120.0


@pytest.mark.parametrize("use_abbreviations", [False, True])
def test_ascii85_plus_flate_chained_bomb_and_legitimate_extraction(
    tmp_path: Path,
    use_abbreviations: bool,
) -> None:
    settings = _settings(tmp_path, max_pdf_single_stream_bytes=1 * 1024 * 1024)

    # Bomb wrapped in ASCII85 + Flate MUST NOT fall back to compressed length
    bomb_bytes = build_ascii85_flate_chained_pdf_bytes(
        uncompressed_bytes=3 * 1024 * 1024,
        use_abbreviations=use_abbreviations,
    )
    bomb_path = _write_pdf(tmp_path, f"a85_flate_bomb_{use_abbreviations}.pdf", bomb_bytes)
    with pytest.raises(CatDomainError) as exc_info:
        validate_pdf_document_safety(bomb_path, bomb_path.name, settings)

    err = exc_info.value
    assert err.code == DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED
    expected_chain = ["/A85", "/Fl"] if use_abbreviations else ["/ASCII85Decode", "/FlateDecode"]
    assert err.diagnostics.get("filter_chain") == expected_chain
    assert err.diagnostics.get("stage_index") == 1

    # Pure ASCII85 'z' 4x zero-expansion bomb without Flate
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=595, height=842)
    z_payload = (b"z" * 350_000) + b"~>"  # 350 KB -> 1.4 MB (> 1 MiB single-stream cap)
    z_stm = EncodedStreamObject()
    z_stm._data = z_payload
    z_stm.update(
        {
            NameObject("/Filter"): NameObject("/ASCII85Decode"),
            NameObject("/Length"): NumberObject(len(z_payload)),
        }
    )
    writer._root_object[NameObject("/ZRunBomb")] = ArrayObject([writer._add_object(z_stm)])
    z_buf = io.BytesIO()
    writer.write(z_buf)
    z_path = _write_pdf(tmp_path, "ascii85_z_bomb.pdf", z_buf.getvalue())
    with pytest.raises(CatDomainError) as z_exc:
        validate_pdf_document_safety(z_path, z_path.name, settings)
    assert z_exc.value.code == DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED
    assert z_exc.value.diagnostics.get("filter") == "/ASCII85Decode"

    # Legitimate ASCII85 + Flate stream passes safety check AND extracts exact text
    expected_text = "Verified chained ASCII85 and Flate clause 7741."
    legit_bytes = build_ascii85_flate_chained_pdf_bytes(
        uncompressed_bytes=None,
        text_line=expected_text,
        use_abbreviations=use_abbreviations,
    )
    legit_path = _write_pdf(tmp_path, f"a85_flate_legit_{use_abbreviations}.pdf", legit_bytes)
    summary = validate_pdf_document_safety(legit_path, legit_path.name, settings)
    assert summary.page_count == 1
    assert summary.total_decompressed_stream_bytes > len(expected_text)

    parsed = parse_pdf_document(
        legit_path,
        filename=legit_path.name,
        source_locale="en-US",
        settings=settings,
    )
    extracted_all = " ".join(s.source_text for n in parsed.nodes for s in n.segments)
    assert "Verified chained ASCII85 and Flate clause 7741." in extracted_all


@pytest.mark.parametrize(
    "chain",
    [
        ["/ASCIIHexDecode", "/ASCII85Decode", "/FlateDecode"],
        ["/ASCIIHexDecode", "/ASCII85Decode", "/LZWDecode"],
        ["/FlateDecode", "/FlateDecode"],
        ["/AHx", "/A85", "/LZW"],
    ],
)
def test_multiple_chained_filters_bombs_and_legitimate_streams(
    tmp_path: Path,
    chain: list[str],
) -> None:
    settings = _settings(tmp_path, max_pdf_single_stream_bytes=1 * 1024 * 1024)

    # 1. Multi-stage chained bomb rejected before downstream extraction
    bomb_bytes = build_multi_chained_filters_pdf_bytes(
        filter_chain=chain,
        uncompressed_bomb_bytes=2 * 1024 * 1024,
    )
    bomb_path = _write_pdf(tmp_path, f"multi_bomb_{len(chain)}.pdf", bomb_bytes)
    with pytest.raises(CatDomainError) as exc_info:
        validate_pdf_document_safety(bomb_path, bomb_path.name, settings)
    assert exc_info.value.code == DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED
    assert exc_info.value.diagnostics.get("filter_chain") == chain

    # 2. Multi-stage legitimate content stream passes AND extracts cleanly
    clause = f"Multi-stage filter pipeline {' -> '.join(chain)} extracted cleanly."
    legit_bytes = build_multi_chained_filters_pdf_bytes(
        filter_chain=chain,
        uncompressed_bomb_bytes=None,
        text_line=clause,
    )
    legit_path = _write_pdf(tmp_path, f"multi_legit_{len(chain)}.pdf", legit_bytes)
    summary = validate_pdf_document_safety(legit_path, legit_path.name, settings)
    assert summary.page_count == 1

    parsed = parse_pdf_document(
        legit_path,
        filename=legit_path.name,
        source_locale="en-US",
        settings=settings,
    )
    assert any(
        "Multi-stage filter pipeline" in s.source_text
        for n in parsed.nodes
        for s in n.segments
    )


def test_excessive_filter_chain_depth_and_unsafe_filter_combinations_rejected(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, max_pdf_filter_chain_depth=6)

    # Chain depth 7 > max_pdf_filter_chain_depth=6
    deep_bytes = build_multi_chained_filters_pdf_bytes(
        filter_chain=["/FlateDecode"] * 7,
        uncompressed_bomb_bytes=None,
        text_line="Too many nested filters.",
    )
    deep_path = _write_pdf(tmp_path, "too_deep_chain.pdf", deep_bytes)
    with pytest.raises(CatDomainError) as deep_exc:
        validate_pdf_document_safety(deep_path, deep_path.name, settings)
    assert deep_exc.value.code == DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER
    assert deep_exc.value.diagnostics.get("reason") == "filter_chain_depth_exceeded"

    # Unsupported / external / mismatched / non-terminal filter cases
    for unsafe_kind, expected_code in [
        ("unknown_filter", DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER),
        ("crypt_filter", DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER),
        ("dct_on_non_image", DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER),
        ("non_terminal_dct", DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER),
        ("external_file_stream", DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER),
        ("decode_parms_mismatch", DiagnosticErrorCode.PDF_UNSUPPORTED_STREAM_FILTER),
        ("corrupt_flate", DiagnosticErrorCode.PDF_MALFORMED),
        ("corrupt_lzw", DiagnosticErrorCode.PDF_MALFORMED),
    ]:
        bad_bytes = build_unsafe_filter_pdf_bytes(unsafe_kind)
        bad_path = _write_pdf(tmp_path, f"unsafe_{unsafe_kind}.pdf", bad_bytes)
        with pytest.raises(CatDomainError) as bad_exc:
            validate_pdf_document_safety(bad_path, bad_path.name, settings)
        assert bad_exc.value.code == expected_code, (unsafe_kind, bad_exc.value.to_dict())


def test_cumulative_decoded_byte_limit_enforced_across_multiple_streams(
    tmp_path: Path,
) -> None:
    # 4 streams x 1.35 MiB = 5.4 MiB total; each stream is well below 2.0 MiB single-stream cap
    pdf_bytes = build_cumulative_streams_pdf_bytes(
        stream_count=4,
        per_stream_decoded_bytes=1_350_000,
    )
    pdf_path = _write_pdf(tmp_path, "cumulative_streams.pdf", pdf_bytes)

    # With 4.0 MiB cumulative ceiling -> MUST reject on cumulative limit
    tight_settings = _settings(
        tmp_path,
        max_pdf_single_stream_bytes=2 * 1024 * 1024,
        max_pdf_decompressed_bytes=4 * 1024 * 1024,
    )
    with pytest.raises(CatDomainError) as exc_info:
        validate_pdf_document_safety(pdf_path, pdf_path.name, tight_settings)
    err = exc_info.value
    assert err.code == DiagnosticErrorCode.PDF_STREAM_EXPANSION_EXCEEDED
    assert err.diagnostics.get("limit_kind") == "cumulative_streams"

    # With 8.0 MiB cumulative ceiling -> exact same PDF passes and reports accurate total bytes
    generous_settings = _settings(
        tmp_path,
        max_pdf_single_stream_bytes=2 * 1024 * 1024,
        max_pdf_decompressed_bytes=8 * 1024 * 1024,
    )
    ok_summary = validate_pdf_document_safety(pdf_path, pdf_path.name, generous_settings)
    assert ok_summary.page_count == 1
    assert ok_summary.total_decompressed_stream_bytes >= 4 * 1_350_000


def test_legitimate_compressed_pdfs_pass_and_ingest_end_to_end(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        max_pdf_single_stream_bytes=8 * 1024 * 1024,
        max_pdf_decompressed_bytes=32 * 1024 * 1024,
    )

    # 1. Verify all legitimate fixture variants pass guard without false positives
    legit_cases = [
        ("variants.pdf", build_legitimate_compressed_variants_pdf_bytes()),
        ("digital_reportlab.pdf", build_digital_english_pdf_bytes()),
        ("scanned_inline.pdf", build_scanned_image_only_pdf_bytes()),
        ("hybrid_reportlab.pdf", build_hybrid_pdf_bytes()),
        ("invisible_tr3.pdf", build_invisible_ocr_layer_pdf_bytes()),
    ]
    for fname, raw_bytes in legit_cases:
        fpath = _write_pdf(tmp_path, fname, raw_bytes)
        summary = validate_pdf_document_safety(fpath, fname, settings)
        assert summary.page_count >= 1
        assert summary.total_decompressed_stream_bytes > 0

    # Also verify LZW with /EarlyChange 0 legitimate content stream extracts cleanly
    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    font_ref = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    ec0_ops = (b"BT /F1 12 Tf 56 760 Td (EarlyChange Zero LZW Document Clause) Tj ET\n" * 25)
    ec0_comp = encode_pdf_lzw_bytes(ec0_ops, early_change=0)
    ec0_stm = EncodedStreamObject()
    ec0_stm._data = ec0_comp
    ec0_stm.update(
        {
            NameObject("/Filter"): NameObject("/LZWDecode"),
            NameObject("/DecodeParms"): DictionaryObject(
                {NameObject("/EarlyChange"): NumberObject(0)}
            ),
            NameObject("/Length"): NumberObject(len(ec0_comp)),
        }
    )
    page[NameObject("/Contents")] = writer._add_object(ec0_stm)
    ec0_buf = io.BytesIO()
    writer.write(ec0_buf)
    ec0_path = _write_pdf(tmp_path, "lzw_ec0_legit.pdf", ec0_buf.getvalue())
    ec0_summary = validate_pdf_document_safety(ec0_path, ec0_path.name, settings)
    assert ec0_summary.total_decompressed_stream_bytes == len(ec0_ops)

    # 2. Verify full FastAPI upload pipeline accepts legitimate compressed variants & rejects stream bombs cleanly
    api_settings = _settings(
        tmp_path,
        max_pdf_single_stream_bytes=2 * 1024 * 1024,
        max_pdf_decompressed_bytes=4 * 1024 * 1024,
    )
    app = create_app(api_settings)
    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "pm@tmu.local", "password": api_settings.default_demo_password},
        )
        assert login.status_code == 200
        hdr = {"Authorization": f"Bearer {login.json()['access_token']}"}

        proj = client.post(
            "/api/v1/projects",
            headers=hdr,
            json={"name": "Stream Guard E2E", "source_locale": "en-US", "target_locale": "fa-AF"},
        )
        assert proj.status_code == 201
        proj_id = proj.json()["id"]

        # Legitimate LZW + Hex/ASCII85/Flate + PNG-Predictor + RunLength + JPEG PDF uploads & extracts cleanly
        ok_up = client.post(
            f"/api/v1/projects/{proj_id}/documents",
            headers=hdr,
            files={
                "file": (
                    "legit_variants.pdf",
                    build_legitimate_compressed_variants_pdf_bytes(),
                    "application/pdf",
                )
            },
        )
        assert ok_up.status_code == 201, ok_up.text
        doc_id = ok_up.json()["id"]
        segs = client.get(f"/api/v1/documents/{doc_id}/segments", headers=hdr).json()["items"]
        combined_text = " ".join(s["source_text"] for s in segs)
        assert "Page One Legitimate LZW Compressed Clause 2026" in combined_text
        assert "Page Two Chained Hex ASCII85 Flate Stream" in combined_text

        # Adversarial stream-filter uploads are blocked before extraction with zero leaked DocumentModel rows
        blocked_uploads = [
            ("lzw_bomb.pdf", build_lzw_bomb_pdf_bytes(3 * 1024 * 1024), 422, "PDF_STREAM_EXPANSION_EXCEEDED"),
            (
                "a85_flate_bomb.pdf",
                build_ascii85_flate_chained_pdf_bytes(uncompressed_bytes=3 * 1024 * 1024),
                422,
                "PDF_STREAM_EXPANSION_EXCEEDED",
            ),
            (
                "cumulative_bomb.pdf",
                build_cumulative_streams_pdf_bytes(stream_count=4, per_stream_decoded_bytes=1_350_000),
                422,
                "PDF_STREAM_EXPANSION_EXCEEDED",
            ),
            (
                "unsupported_filter.pdf",
                build_unsafe_filter_pdf_bytes("unknown_filter"),
                422,
                "PDF_UNSUPPORTED_STREAM_FILTER",
            ),
        ]
        for fname, payload, exp_status, exp_code in blocked_uploads:
            res = client.post(
                f"/api/v1/projects/{proj_id}/documents",
                headers=hdr,
                files={"file": (fname, payload, "application/pdf")},
            )
            assert res.status_code == exp_status, (fname, res.status_code, res.text)
            assert res.json()["error_code"] == exp_code, (fname, res.json())

        with Session(app.state.db_manager.engine) as db:
            # Only the 1 legitimate 2-page PDF produced DocumentModel / PdfDocumentPage rows
            assert db.query(DocumentModel).count() == 1
            assert db.query(PdfDocumentPage).count() == 2
            failed_jobs = db.query(ProcessingJob).filter(ProcessingJob.state == "failed_final").all()
            assert len(failed_jobs) == len(blocked_uploads)
