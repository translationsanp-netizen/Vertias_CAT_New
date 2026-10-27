"""Integration test for online SQLite + Artifact Store backup and disaster-recovery restore."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage.backup import create_backup_archive, restore_backup_archive


def test_online_backup_and_verified_disaster_recovery_restore(tmp_path: Path) -> None:
    orig_db = tmp_path / "orig" / "cat.db"
    orig_store = tmp_path / "orig" / "store"
    orig_db.parent.mkdir(parents=True, exist_ok=True)

    app1 = create_app(Settings(database_url=f"sqlite:///{orig_db.as_posix()}", storage_root=orig_store))
    with TestClient(app1) as c1:
        proj = c1.post(
            "/api/v1/projects",
            json={"name": "DR Test Project", "source_locale": "en-US", "target_locale": "fa-AF"},
        ).json()
        doc = c1.post(f"/api/v1/projects/{proj['id']}/sample-docx").json()
        seg0 = c1.get(f"/api/v1/documents/{doc['id']}/segments").json()["items"][0]
        c1.put(
            f"/api/v1/segments/{seg0['id']}/target",
            json={
                "target_text": "قرارداد خدمات ترجمه فرامرزی",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "dr-save-1",
            },
        )

    backup_tar = tmp_path / "backups" / "cat_snapshot.tar.gz"
    manifest = create_backup_archive(
        sqlite_db_path=orig_db,
        storage_root=orig_store,
        output_archive_path=backup_tar,
    )
    assert manifest["file_count"] >= 2

    # Restore into a completely fresh directory and verify full export still works!
    restored_db = tmp_path / "restored" / "cat.db"
    restored_store = tmp_path / "restored" / "store"
    restore_backup_archive(
        archive_path=backup_tar,
        target_sqlite_db_path=restored_db,
        target_storage_root=restored_store,
    )

    app2 = create_app(
        Settings(database_url=f"sqlite:///{restored_db.as_posix()}", storage_root=restored_store)
    )
    with TestClient(app2) as c2:
        segs2 = c2.get(f"/api/v1/documents/{doc['id']}/segments").json()["items"]
        assert segs2[0]["target_text"] == "قرارداد خدمات ترجمه فرامرزی"
        exp = c2.post(f"/api/v1/documents/{doc['id']}/export", json={"require_all_confirmed": False})
        assert exp.status_code == 200
        assert exp.json()["validation"]["valid"] is True
