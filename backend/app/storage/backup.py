"""Consistent online backup and verified restore utility for standalone SQLite + Artifact Store."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def create_backup_archive(
    *,
    sqlite_db_path: Path,
    storage_root: Path,
    output_archive_path: Path,
) -> dict[str, Any]:
    """Create an online consistent SQLite + Artifact Store backup bundle (.tar.gz)."""
    if not sqlite_db_path.exists():
        raise CatDomainError(
            DiagnosticErrorCode.INTERNAL_UNEXPECTED,
            f"Database file not found at {sqlite_db_path}",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=404,
        )

    output_archive_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tmu-cat-backup-") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        snap_db_path = tmp_dir / "tmu_cat.sqlite3"

        # Online atomic SQLite backup API (safe under WAL mode)
        src_conn = sqlite3.connect(str(sqlite_db_path))
        dst_conn = sqlite3.connect(str(snap_db_path))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        files_manifest: dict[str, dict[str, Any]] = {
            "database/tmu_cat.sqlite3": {
                "sha256": _sha256_file(snap_db_path),
                "size_bytes": snap_db_path.stat().st_size,
            }
        }

        objects_dir = storage_root / "objects"
        artifact_files: list[tuple[Path, str]] = []
        if objects_dir.exists():
            for file_path in sorted(objects_dir.rglob("*")):
                if file_path.is_file():
                    rel = "objects/" + file_path.relative_to(objects_dir).as_posix()
                    files_manifest[rel] = {
                        "sha256": _sha256_file(file_path),
                        "size_bytes": file_path.stat().st_size,
                    }
                    artifact_files.append((file_path, rel))

        manifest = {
            "format_version": "tmu-cat-backup-v1",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "file_count": len(files_manifest),
            "files": files_manifest,
        }
        manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")

        with tarfile.open(output_archive_path, "w:gz") as tar:
            m_info = tarfile.TarInfo(name="manifest.json")
            m_info.size = len(manifest_bytes)
            tar.addfile(m_info, io.BytesIO(manifest_bytes))

            tar.add(snap_db_path, arcname="database/tmu_cat.sqlite3")
            for src_file, arcname in artifact_files:
                tar.add(src_file, arcname=arcname)

    return manifest


def restore_backup_archive(
    *,
    archive_path: Path,
    target_sqlite_db_path: Path,
    target_storage_root: Path,
) -> dict[str, Any]:
    """Verify every SHA-256 hash in a backup bundle before restoring DB + artifacts."""
    if not archive_path.exists():
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_NOT_FOUND,
            f"Backup archive not found at {archive_path}",
            stage=ProcessingStage.ARTIFACT_VERIFY,
            http_status=404,
        )

    with tempfile.TemporaryDirectory(prefix="tmu-cat-restore-") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        with tarfile.open(archive_path, "r:gz") as tar:
            for member in tar.getmembers():
                if (
                    member.name.startswith("/")
                    or ".." in member.name.split("/")
                    or not (member.isreg() or member.isdir())
                ):
                    raise CatDomainError(
                        DiagnosticErrorCode.ARCHIVE_PATH_TRAVERSAL,
                        f"Unsafe or non-regular entry in backup archive: {member.name}",
                        stage=ProcessingStage.ARTIFACT_VERIFY,
                        http_status=400,
                    )
            tar.extractall(tmp_dir)

        manifest_path = tmp_dir / "manifest.json"
        if not manifest_path.exists():
            raise CatDomainError(
                DiagnosticErrorCode.ARTIFACT_NOT_FOUND,
                "Backup archive is missing manifest.json.",
                stage=ProcessingStage.ARTIFACT_VERIFY,
                http_status=422,
            )

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files_spec: dict[str, dict[str, Any]] = manifest.get("files", {})
        for rel_path, meta in files_spec.items():
            extracted = tmp_dir / rel_path
            if not extracted.exists():
                raise CatDomainError(
                    DiagnosticErrorCode.ARTIFACT_NOT_FOUND,
                    f"Expected file '{rel_path}' missing from backup archive.",
                    stage=ProcessingStage.ARTIFACT_VERIFY,
                    http_status=422,
                )
            actual_hash = _sha256_file(extracted)
            if actual_hash != meta["sha256"]:
                raise CatDomainError(
                    DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH,
                    f"Checksum mismatch for '{rel_path}' in backup archive.",
                    stage=ProcessingStage.ARTIFACT_VERIFY,
                    http_status=422,
                    diagnostics={"expected": meta["sha256"], "actual": actual_hash},
                )

        # Promote verified database and artifacts
        target_sqlite_db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tmp_dir / "database/tmu_cat.sqlite3", target_sqlite_db_path)

        target_objects = target_storage_root / "objects"
        target_objects.mkdir(parents=True, exist_ok=True)
        extracted_objects = tmp_dir / "objects"
        if extracted_objects.exists():
            for src_f in extracted_objects.rglob("*"):
                if src_f.is_file():
                    dest_f = target_objects / src_f.relative_to(extracted_objects)
                    dest_f.parent.mkdir(parents=True, exist_ok=True)
                    if dest_f.exists():
                        dest_f.chmod(0o644)
                    shutil.copy2(src_f, dest_f)
                    dest_f.chmod(0o444)

        return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="TMU CAT Studio Backup & Restore CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_bak = sub.add_parser("backup", help="Create consistent online backup archive")
    p_bak.add_argument("--db", type=Path, required=True, help="Path to SQLite database file")
    p_bak.add_argument("--storage", type=Path, required=True, help="Path to storage root")
    p_bak.add_argument("--out", type=Path, required=True, help="Output .tar.gz path")

    p_res = sub.add_parser("restore", help="Verify and restore backup archive")
    p_res.add_argument("--archive", type=Path, required=True, help="Input .tar.gz path")
    p_res.add_argument("--db", type=Path, required=True, help="Target SQLite database file")
    p_res.add_argument("--storage", type=Path, required=True, help="Target storage root")

    args = parser.parse_args()
    if args.cmd == "backup":
        manifest = create_backup_archive(
            sqlite_db_path=args.db,
            storage_root=args.storage,
            output_archive_path=args.out,
        )
        print(json.dumps({"status": "ok", "files_backed_up": manifest["file_count"]}))
    elif args.cmd == "restore":
        manifest = restore_backup_archive(
            archive_path=args.archive,
            target_sqlite_db_path=args.db,
            target_storage_root=args.storage,
        )
        print(json.dumps({"status": "restored", "files_restored": manifest["file_count"]}))


if __name__ == "__main__":
    main()
