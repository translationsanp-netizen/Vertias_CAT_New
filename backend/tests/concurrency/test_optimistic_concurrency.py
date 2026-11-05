"""Optimistic concurrency, stale-edit conflict (409), idempotency, and lease tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_stale_revision_rejected_with_409_and_idempotency_key_deduplicates(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'concurrency.db').as_posix()}",
        storage_root=tmp_path / "store",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        proj = client.post(
            "/api/v1/projects",
            json={
                "name": "Concurrency Test Project",
                "source_locale": "en-US",
                "target_locale": "fr-FR",
                "default_translator_id": settings.default_translator_id,
                "default_reviewer_id": settings.default_reviewer_id,
            },
        ).json()

        doc = client.post(f"/api/v1/projects/{proj['id']}/sample-docx").json()
        segs = client.get(f"/api/v1/documents/{doc['id']}/segments").json()["items"]
        seg0 = segs[0]
        assert seg0["current_revision_no"] == 0

        # 1. Acquire soft lease
        lease_res = client.post(f"/api/v1/segments/{seg0['id']}/lease")
        assert lease_res.status_code == 200
        assert lease_res.json()["current_revision_no"] == 0

        # 2. Translator saves revision 1 (based_on_revision_no = 0)
        r1 = client.put(
            f"/api/v1/segments/{seg0['id']}/target",
            json={
                "target_text": "Accord de services de traduction transfrontaliers",
                "status": "translated",
                "based_on_revision_no": 0,
                "idempotency_key": "idem-save-001",
            },
        )
        assert r1.status_code == 200
        assert r1.json()["idempotent_replay"] is False
        assert r1.json()["segment"]["current_revision_no"] == 1

        # 3. Network retry re-sending the EXACT same idempotency_key returns 200 without creating revision 2!
        r1_retry = client.put(
            f"/api/v1/segments/{seg0['id']}/target",
            json={
                "target_text": "Accord de services de traduction transfrontaliers",
                "status": "translated",
                "based_on_revision_no": 0,
                "idempotency_key": "idem-save-001",
            },
        )
        assert r1_retry.status_code == 200
        assert r1_retry.json()["idempotent_replay"] is True
        assert r1_retry.json()["segment"]["current_revision_no"] == 1

        # 4. Stale second client (still at based_on_revision_no = 0) attempts to save with new key -> MUST 409!
        r_stale = client.put(
            f"/api/v1/segments/{seg0['id']}/target",
            headers={"X-TMU-Actor-Id": settings.default_reviewer_id},
            json={
                "target_text": "Contrat obsolète d'un onglet périmé",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "idem-stale-002",
            },
        )
        assert r_stale.status_code == 409
        conflict = r_stale.json()
        assert conflict["error_code"] == "CONCURRENCY_REVISION_CONFLICT"
        diag = conflict["diagnostics"]
        assert diag["based_on_revision_no"] == 0
        assert diag["current_revision_no"] == 1
        assert diag["current_target_text"] == "Accord de services de traduction transfrontaliers"
        assert diag["attempted_target_text"] == "Contrat obsolète d'un onglet périmé"

        # 5. Reviewer resolves conflict explicitly using based_on_revision_no = 1 -> succeeds as revision 2!
        r2 = client.put(
            f"/api/v1/segments/{seg0['id']}/target",
            headers={"X-TMU-Actor-Id": settings.default_reviewer_id},
            json={
                "target_text": "Accord officiel de services de traduction transfrontaliers",
                "status": "reviewed",
                "based_on_revision_no": 1,
                "idempotency_key": "idem-resolve-003",
            },
        )
        assert r2.status_code == 200
        assert r2.json()["segment"]["current_revision_no"] == 2
        assert r2.json()["segment"]["status"] == "reviewed"
