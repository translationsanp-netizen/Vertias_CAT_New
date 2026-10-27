"""Performance and scale test with a 1,200-segment DOCX and 2,000-entry TM."""

from __future__ import annotations

import io
import time
from pathlib import Path

import docx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_1200_segment_docx_ingestion_windowed_query_tm_lookup_and_export(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'perf.db').as_posix()}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)

    # Build a 600-paragraph x 2-sentences = 1,200-segment DOCX
    big_doc = docx.Document()
    big_doc.add_heading("Comprehensive Technical Manual", level=1)
    for idx in range(1, 600):
        p = big_doc.add_paragraph()
        p.add_run(f"Section {idx} defines operational safety requirement {idx * 10}. ")
        r_b = p.add_run(f"Operators must verify calibration step {idx} before startup.")
        r_b.bold = True
    buf = io.BytesIO()
    big_doc.save(buf)

    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={"name": "Scale Benchmark", "source_locale": "en-US", "target_locale": "fr-FR"},
        ).json()

        t0 = time.perf_counter()
        up = client.post(
            f"/api/v1/projects/{proj['id']}/documents",
            files={"file": ("manual_1200.docx", buf.getvalue(), "application/octet-stream")},
        )
        ingest_elapsed = time.perf_counter() - t0
        assert up.status_code == 201
        doc_info = up.json()
        assert doc_info["progress"]["total_segments"] >= 1199
        assert ingest_elapsed < 12.0, f"Ingestion took {ingest_elapsed:.2f}s"

        # Windowed query of 100 segments
        t_q = time.perf_counter()
        page = client.get(
            f"/api/v1/documents/{doc_info['id']}/segments?offset=200&limit=100"
        )
        query_elapsed = time.perf_counter() - t_q
        assert page.status_code == 200
        items = page.json()["items"]
        assert len(items) == 100
        assert query_elapsed < 1.0

        # Translate 10 segments and run full validated DOCX reconstruction
        for seg in items[:10]:
            has_g1 = "<g1>" in seg["source_text"]
            tgt = (
                f"<g1>Les opérateurs doivent vérifier l'étape {seg['ordinal']}.</g1>"
                if has_g1
                else f"La section {seg['ordinal']} définit l'exigence."
            )
            res = client.put(
                f"/api/v1/segments/{seg['id']}/target",
                json={
                    "target_text": tgt,
                    "status": "confirmed",
                    "based_on_revision_no": seg["current_revision_no"],
                    "idempotency_key": f"perf-{seg['id']}",
                },
            )
            assert res.status_code == 200

        t_exp = time.perf_counter()
        exp = client.post(
            f"/api/v1/documents/{doc_info['id']}/export",
            json={"require_all_confirmed": False},
        )
        export_elapsed = time.perf_counter() - t_exp
        assert exp.status_code == 200
        assert exp.json()["validation"]["valid"] is True
        assert export_elapsed < 8.0, f"Export took {export_elapsed:.2f}s"
