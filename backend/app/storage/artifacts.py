"""Immutable content-verified artifact storage with upload size guards.

Implements Report §1.2, §8.3, §21.2, and Appendix A:
- Streams bytes to quarantine before promotion
- Enforces configurable max_upload_bytes
- Computes SHA-256 and verifies SHA-256 on every read
- Sanitizes filenames and never uses user-supplied filenames as storage paths
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from sqlalchemy.orm import Session

from app.db.models import Artifact
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_display_filename(filename: str) -> str:
    base = Path(filename.replace("\\", "/")).name.strip()
    if not base or base in {".", ".."}:
        return "unnamed_upload.bin"
    return base[:255]


@dataclass(frozen=True)
class StagedBlob:
    temp_path: Path
    sha256: str
    size_bytes: int
    original_filename: str


class LocalImmutableArtifactStore:
    """Filesystem-backed immutable object store with clean S3-like key semantics."""

    def __init__(
        self,
        root_dir: Path,
        max_upload_bytes: int,
        *,
        persist_blobs_in_db: bool = False,
    ) -> None:
        self.root_dir = root_dir
        self.quarantine_dir = root_dir / "_quarantine"
        self.objects_dir = root_dir / "objects"
        self.max_upload_bytes = max_upload_bytes
        self.persist_blobs_in_db = persist_blobs_in_db
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        self.objects_dir.mkdir(parents=True, exist_ok=True)

    def stage_bytes(self, data: bytes | BinaryIO, original_filename: str) -> StagedBlob:
        safe_name = sanitize_display_filename(original_filename)
        temp_path = self.quarantine_dir / f"stage_{uuid.uuid4().hex}.tmp"
        hasher = hashlib.sha256()
        total = 0

        try:
            with temp_path.open("wb") as out:
                if isinstance(data, (bytes, bytearray)):
                    if len(data) == 0:
                        raise CatDomainError(
                            DiagnosticErrorCode.UPLOAD_EMPTY_FILE,
                            "Uploaded file is empty (0 bytes).",
                            stage=ProcessingStage.UPLOAD_STREAM,
                            recovery_hint="Select a non-empty supported document and upload again.",
                        )
                    if len(data) > self.max_upload_bytes:
                        raise CatDomainError(
                            DiagnosticErrorCode.UPLOAD_TOO_LARGE,
                            f"Uploaded file ({len(data)} bytes) exceeds configured limit ({self.max_upload_bytes} bytes).",
                            stage=ProcessingStage.UPLOAD_STREAM,
                            http_status=413,
                            recovery_hint="Reduce embedded media size or adjust TMU_CAT_MAX_UPLOAD_BYTES.",
                            diagnostics={"size_bytes": len(data), "max_upload_bytes": self.max_upload_bytes},
                        )
                    out.write(data)
                    hasher.update(data)
                    total = len(data)
                else:
                    while True:
                        chunk = data.read(64 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > self.max_upload_bytes:
                            raise CatDomainError(
                                DiagnosticErrorCode.UPLOAD_TOO_LARGE,
                                f"Uploaded stream exceeds configured limit ({self.max_upload_bytes} bytes).",
                                stage=ProcessingStage.UPLOAD_STREAM,
                                http_status=413,
                                recovery_hint="Reduce embedded media size or adjust TMU_CAT_MAX_UPLOAD_BYTES.",
                                diagnostics={"max_upload_bytes": self.max_upload_bytes},
                            )
                        out.write(chunk)
                        hasher.update(chunk)
                    if total == 0:
                        raise CatDomainError(
                            DiagnosticErrorCode.UPLOAD_EMPTY_FILE,
                            "Uploaded file is empty (0 bytes).",
                            stage=ProcessingStage.UPLOAD_STREAM,
                            recovery_hint="Select a non-empty supported document and upload again.",
                        )
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

        return StagedBlob(
            temp_path=temp_path,
            sha256=hasher.hexdigest(),
            size_bytes=total,
            original_filename=safe_name,
        )

    def promote_staged_blob(
        self,
        session: Session,
        staged: StagedBlob,
        *,
        organisation_id: str,
        project_id: str | None,
        kind: str,
        media_type: str,
        lifecycle_state: str = "stored",
    ) -> Artifact:
        ext = Path(_SAFE_NAME_RE.sub("_", staged.original_filename)).suffix.lower()[:16]
        artifact_id = str(uuid.uuid4())
        object_key = f"{organisation_id}/{kind}/{staged.sha256[:2]}/{artifact_id}_{staged.sha256[:16]}{ext}"
        final_path = self.objects_dir / object_key
        final_path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(staged.temp_path, final_path)
        try:
            os.chmod(final_path, 0o444)
        except OSError:
            pass

        inline_blob = final_path.read_bytes() if self.persist_blobs_in_db else None

        artifact = Artifact(
            id=artifact_id,
            organisation_id=organisation_id,
            project_id=project_id,
            kind=kind,
            object_key=object_key,
            original_filename=staged.original_filename,
            sha256=staged.sha256,
            size_bytes=staged.size_bytes,
            media_type=media_type,
            lifecycle_state=lifecycle_state,
            inline_blob=inline_blob,
        )
        session.add(artifact)
        session.flush()
        return artifact

    def cleanup_staged(self, staged: StagedBlob | None) -> None:
        if staged is not None:
            staged.temp_path.unlink(missing_ok=True)

    def resolve_verified_path(self, artifact: Artifact) -> Path:
        """Verify physical existence and SHA-256 checksum before returning path."""
        path = self.objects_dir / artifact.object_key
        if not path.is_file() and artifact.inline_blob is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            rehydrate_tmp = self.quarantine_dir / f"rehydrate_{uuid.uuid4().hex}.tmp"
            try:
                rehydrate_tmp.write_bytes(artifact.inline_blob)
                if not path.exists():
                    os.replace(rehydrate_tmp, path)
                    try:
                        os.chmod(path, 0o444)
                    except OSError:
                        pass
            finally:
                rehydrate_tmp.unlink(missing_ok=True)

        if not path.is_file():
            raise CatDomainError(
                DiagnosticErrorCode.ARTIFACT_MISSING,
                f"Registered artifact '{artifact.id}' ({artifact.kind}) is missing from storage.",
                stage=ProcessingStage.QUARANTINE_HASH,
                http_status=500,
                recovery_hint="Restore the missing object from backup or re-upload the original document.",
                diagnostics={"artifact_id": artifact.id, "kind": artifact.kind, "object_key": artifact.object_key},
            )
        hasher = hashlib.sha256()
        with path.open("rb") as f:
            while chunk := f.read(64 * 1024):
                hasher.update(chunk)
        actual_sha = hasher.hexdigest()
        if actual_sha != artifact.sha256:
            raise CatDomainError(
                DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH,
                f"Artifact '{artifact.id}' failed SHA-256 integrity verification.",
                stage=ProcessingStage.QUARANTINE_HASH,
                http_status=500,
                recovery_hint="Storage tampering or bitrot detected; restore verified backup.",
                diagnostics={
                    "artifact_id": artifact.id,
                    "expected_sha256": artifact.sha256,
                    "actual_sha256": actual_sha,
                },
            )
        return path

    def read_verified_bytes(self, artifact: Artifact) -> bytes:
        path = self.resolve_verified_path(artifact)
        return path.read_bytes()
