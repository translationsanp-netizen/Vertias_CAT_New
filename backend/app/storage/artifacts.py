"""Immutable content-verified artifact storage with Local and Cloudflare R2 (S3 SigV4) backends.

Implements Report §1.2, §8.3, §21.2, and Appendix A:
- Streams bytes to quarantine before promotion
- Enforces configurable max_upload_bytes
- Computes SHA-256 and verifies SHA-256 on every read (both local disk and Cloudflare R2)
- Sanitizes filenames and never uses user-supplied filenames as storage paths
- Pure-Python AWS Signature V4 client for Cloudflare R2 without storing secrets in code
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import TYPE_CHECKING, BinaryIO, Protocol

from sqlalchemy.orm import Session

from app.db.models import Artifact
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

if TYPE_CHECKING:
    from app.config import Settings

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_UNSIGNED_PAYLOAD = "UNSIGNED-PAYLOAD"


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


@dataclass(frozen=True)
class DiagnosticSampleResult:
    """Outcome of a read-only diagnostic check on a single registered artifact."""

    outcome: str  # "verified_sha256" | "verified_remote_head" | "skipped_uncached" | "issue"
    remote_head_attempted: bool = False
    error_code: str | None = None


class ArtifactStore(Protocol):
    backend_kind: str
    root_dir: Path
    quarantine_dir: Path
    max_upload_bytes: int

    def stage_bytes(
        self,
        data: bytes | BinaryIO,
        original_filename: str,
        *,
        max_bytes: int | None = None,
    ) -> StagedBlob: ...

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
    ) -> Artifact: ...

    def cleanup_staged(self, staged: StagedBlob | None) -> None: ...

    def resolve_verified_path(self, artifact: Artifact) -> Path: ...

    def acquire_verified_path(self, artifact: Artifact) -> Path: ...

    def release_verified_path(self, path: Path) -> None: ...

    def pinned_verified_path(self, artifact: Artifact) -> Iterator[Path]: ...

    def read_verified_bytes(self, artifact: Artifact) -> bytes: ...

    def is_artifact_present(self, artifact: Artifact) -> bool: ...

    def verify_diagnostic_sample(
        self,
        artifact: Artifact,
        *,
        allow_remote_head: bool = True,
    ) -> DiagnosticSampleResult: ...


def _stage_to_quarantine(
    quarantine_dir: Path,
    max_upload_bytes: int,
    data: bytes | BinaryIO,
    original_filename: str,
) -> StagedBlob:
    safe_name = sanitize_display_filename(original_filename)
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    temp_path = quarantine_dir / f"stage_{uuid.uuid4().hex}.tmp"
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
                if len(data) > max_upload_bytes:
                    raise CatDomainError(
                        DiagnosticErrorCode.UPLOAD_TOO_LARGE,
                        f"Uploaded file ({len(data)} bytes) exceeds configured limit ({max_upload_bytes} bytes).",
                        stage=ProcessingStage.UPLOAD_STREAM,
                        http_status=413,
                        recovery_hint="Reduce embedded media size or adjust TMU_CAT_MAX_UPLOAD_BYTES.",
                        diagnostics={"size_bytes": len(data), "max_upload_bytes": max_upload_bytes},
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
                    if total > max_upload_bytes:
                        raise CatDomainError(
                            DiagnosticErrorCode.UPLOAD_TOO_LARGE,
                            f"Uploaded stream exceeds configured limit ({max_upload_bytes} bytes).",
                            stage=ProcessingStage.UPLOAD_STREAM,
                            http_status=413,
                            recovery_hint="Reduce embedded media size or adjust TMU_CAT_MAX_UPLOAD_BYTES.",
                            diagnostics={"max_upload_bytes": max_upload_bytes},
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


def _verify_file_sha256(path: Path, artifact: Artifact) -> None:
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


class LocalImmutableArtifactStore:
    """Filesystem-backed immutable object store with clean S3-like key semantics."""

    backend_kind: str = "local"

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

    def stage_bytes(
        self,
        data: bytes | BinaryIO,
        original_filename: str,
        *,
        max_bytes: int | None = None,
    ) -> StagedBlob:
        limit = max_bytes if max_bytes is not None else self.max_upload_bytes
        return _stage_to_quarantine(self.quarantine_dir, limit, data, original_filename)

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

    def is_artifact_present(self, artifact: Artifact) -> bool:
        if (self.objects_dir / artifact.object_key).is_file():
            return True
        return bool(self.persist_blobs_in_db and artifact.inline_blob is not None)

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
        _verify_file_sha256(path, artifact)
        return path

    def acquire_verified_path(self, artifact: Artifact) -> Path:
        return self.resolve_verified_path(artifact)

    def release_verified_path(self, path: Path) -> None:
        _ = path

    @contextmanager
    def pinned_verified_path(self, artifact: Artifact) -> Iterator[Path]:
        path = self.acquire_verified_path(artifact)
        try:
            yield path
        finally:
            self.release_verified_path(path)

    def read_verified_bytes(self, artifact: Artifact) -> bytes:
        with self.pinned_verified_path(artifact) as path:
            return path.read_bytes()

    def verify_diagnostic_sample(
        self,
        artifact: Artifact,
        *,
        allow_remote_head: bool = True,
    ) -> DiagnosticSampleResult:
        _ = allow_remote_head
        path = self.objects_dir / artifact.object_key
        if path.is_file():
            try:
                _verify_file_sha256(path, artifact)
            except CatDomainError as exc:
                return DiagnosticSampleResult(
                    outcome="issue",
                    remote_head_attempted=False,
                    error_code=str(exc.code),
                )
            except OSError:
                return DiagnosticSampleResult(
                    outcome="issue",
                    remote_head_attempted=False,
                    error_code=str(DiagnosticErrorCode.ARTIFACT_MISSING),
                )
            return DiagnosticSampleResult(outcome="verified_sha256", remote_head_attempted=False)

        if self.persist_blobs_in_db and artifact.inline_blob is not None:
            actual_sha = hashlib.sha256(artifact.inline_blob).hexdigest()
            if actual_sha != artifact.sha256:
                return DiagnosticSampleResult(
                    outcome="issue",
                    remote_head_attempted=False,
                    error_code=str(DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH),
                )
            return DiagnosticSampleResult(outcome="verified_sha256", remote_head_attempted=False)

        return DiagnosticSampleResult(
            outcome="issue",
            remote_head_attempted=False,
            error_code=str(DiagnosticErrorCode.ARTIFACT_MISSING),
        )


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _derive_sigv4_signing_key(secret_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


_S3_CODE_RE = re.compile(r"<Code>([A-Za-z0-9._-]+)</Code>")


def _extract_s3_error_code(exc: urllib.error.HTTPError) -> str:
    try:
        snippet = exc.read(512).decode("utf-8", errors="ignore")
        match = _S3_CODE_RE.search(snippet)
        return match.group(1) if match else ""
    except Exception:
        return ""


class R2ImmutableArtifactStore:
    """Cloudflare R2 (S3-compatible AWS Signature V4) immutable artifact store with verified read-through cache."""

    backend_kind: str = "r2"

    def __init__(
        self,
        *,
        root_dir: Path,
        max_upload_bytes: int,
        endpoint_url: str,
        bucket_name: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "auto",
        key_prefix: str = "tmu-cat/",
        timeout_seconds: float = 30.0,
        cache_max_bytes: int = 128 * 1024 * 1024,
    ) -> None:
        self.root_dir = root_dir
        self.quarantine_dir = root_dir / "_quarantine"
        self.objects_dir = root_dir / "r2_cache"
        self.max_upload_bytes = max_upload_bytes
        self.endpoint_url = endpoint_url.strip().rstrip("/")
        self.bucket_name = bucket_name.strip().strip("/")
        self.access_key_id = access_key_id.strip()
        self.secret_access_key = secret_access_key.strip()
        self.region = (region.strip() or "auto")
        self.key_prefix = key_prefix.strip().lstrip("/")
        if self.key_prefix and not self.key_prefix.endswith("/"):
            self.key_prefix += "/"
        self.timeout_seconds = timeout_seconds
        self.cache_max_bytes = max(0, int(cache_max_bytes))
        self._cache_lock = threading.Lock()
        self._cache_lru: OrderedDict[Path, int] = OrderedDict()
        self._pinned_counts: dict[Path, int] = {}

        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        self.objects_dir.mkdir(parents=True, exist_ok=True)
        self._rebuild_cache_index()

    def _pin_unlocked(self, path: Path) -> None:
        self._pinned_counts[path] = self._pinned_counts.get(path, 0) + 1

    def _unpin_unlocked(self, path: Path) -> None:
        cnt = self._pinned_counts.get(path, 0)
        if cnt <= 1:
            self._pinned_counts.pop(path, None)
        else:
            self._pinned_counts[path] = cnt - 1

    def _evict_unlocked(self, *, protect_path: Path | None = None) -> None:
        stale = [
            p
            for p in self._cache_lru
            if p != protect_path and self._pinned_counts.get(p, 0) == 0 and not p.is_file()
        ]
        for p in stale:
            self._cache_lru.pop(p, None)

        total = sum(self._cache_lru.values())
        if total <= self.cache_max_bytes:
            return

        for cand_path in list(self._cache_lru.keys()):
            if total <= self.cache_max_bytes:
                break
            if cand_path == protect_path or self._pinned_counts.get(cand_path, 0) > 0:
                continue
            cand_sz = self._cache_lru.pop(cand_path, 0)
            total -= cand_sz
            try:
                if cand_path.exists():
                    cand_path.chmod(0o644)
                    cand_path.unlink(missing_ok=True)
            except OSError:
                cand_path.unlink(missing_ok=True)

    def _rebuild_cache_index(self) -> None:
        with self._cache_lock:
            self._cache_lru.clear()
            if not self.objects_dir.exists():
                return
            entries: list[tuple[int, str, Path, int]] = []
            for p in self.objects_dir.rglob("*"):
                if p.is_file():
                    try:
                        st = p.stat()
                        entries.append((st.st_mtime_ns, str(p), p, st.st_size))
                    except OSError:
                        continue
            entries.sort(key=lambda item: (item[0], item[1]))
            for _, _, p, sz in entries:
                self._cache_lru[p] = sz

    def cached_bytes(self) -> int:
        """Return total bytes currently stored in the local R2 read-through cache."""
        with self._cache_lock:
            stale = [p for p in self._cache_lru if self._pinned_counts.get(p, 0) == 0 and not p.is_file()]
            for p in stale:
                self._cache_lru.pop(p, None)
            return sum(self._cache_lru.values())

    def _touch_and_evict_cache(self, active_path: Path, size_bytes: int) -> None:
        with self._cache_lock:
            if active_path.is_file():
                self._cache_lru.pop(active_path, None)
                self._cache_lru[active_path] = max(0, int(size_bytes))
                try:
                    os.utime(active_path, None)
                except OSError:
                    pass
            self._evict_unlocked(protect_path=active_path)

    def _remote_key(self, object_key: str) -> str:
        clean = object_key.lstrip("/")
        if self.key_prefix and not clean.startswith(self.key_prefix):
            return f"{self.key_prefix}{clean}"
        return clean

    def _build_signed_request(
        self,
        method: str,
        object_key: str,
        *,
        payload: bytes | BinaryIO | None = None,
        content_length: int | None = None,
        payload_sha256: str | None = None,
        content_type: str | None = None,
    ) -> urllib.request.Request:
        parsed_ep = urllib.parse.urlsplit(self.endpoint_url)
        if not parsed_ep.scheme or not parsed_ep.netloc:
            raise CatDomainError(
                DiagnosticErrorCode.INTERNAL_UNEXPECTED,
                f"Invalid Cloudflare R2 endpoint URL: '{self.endpoint_url}'.",
                stage=ProcessingStage.QUARANTINE_HASH,
                http_status=500,
            )

        base_path = parsed_ep.path.rstrip("/")
        rkey = self._remote_key(object_key)
        encoded_bucket = urllib.parse.quote(self.bucket_name, safe="-_.~")
        encoded_key = "/".join(urllib.parse.quote(seg, safe="-_.~") for seg in rkey.split("/"))
        canonical_uri = f"{base_path}/{encoded_bucket}/{encoded_key}"
        if not canonical_uri.startswith("/"):
            canonical_uri = "/" + canonical_uri

        now = datetime.now(timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        if payload_sha256:
            content_hash = payload_sha256
        elif isinstance(payload, (bytes, bytearray)):
            content_hash = hashlib.sha256(payload).hexdigest()
        else:
            content_hash = _UNSIGNED_PAYLOAD

        headers_to_sign: dict[str, str] = {
            "host": parsed_ep.netloc,
            "x-amz-content-sha256": content_hash,
            "x-amz-date": amz_date,
        }
        if content_type:
            headers_to_sign["content-type"] = content_type

        sorted_header_keys = sorted(headers_to_sign.keys())
        canonical_headers = "".join(f"{k}:{headers_to_sign[k].strip()}\n" for k in sorted_header_keys)
        signed_headers = ";".join(sorted_header_keys)

        canonical_request = "\n".join(
            [
                method.upper(),
                canonical_uri,
                "",
                canonical_headers,
                signed_headers,
                content_hash,
            ]
        )
        credential_scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                credential_scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        signing_key = _derive_sigv4_signing_key(self.secret_access_key, date_stamp, self.region, "s3")
        signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        auth_header = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key_id}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )

        url = f"{parsed_ep.scheme}://{parsed_ep.netloc}{canonical_uri}"
        req_headers = {
            "Authorization": auth_header,
            "User-Agent": "tmu-cat-studio-r2/1.0",
            "x-amz-date": amz_date,
            "x-amz-content-sha256": content_hash,
        }
        if content_type:
            req_headers["Content-Type"] = content_type
        if content_length is not None:
            req_headers["Content-Length"] = str(content_length)
        elif isinstance(payload, (bytes, bytearray)):
            req_headers["Content-Length"] = str(len(payload))

        return urllib.request.Request(url=url, data=payload, headers=req_headers, method=method.upper())

    def stage_bytes(
        self,
        data: bytes | BinaryIO,
        original_filename: str,
        *,
        max_bytes: int | None = None,
    ) -> StagedBlob:
        limit = max_bytes if max_bytes is not None else self.max_upload_bytes
        return _stage_to_quarantine(self.quarantine_dir, limit, data, original_filename)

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

        try:
            with staged.temp_path.open("rb") as body_stream:
                req = self._build_signed_request(
                    "PUT",
                    object_key,
                    payload=body_stream,
                    content_length=staged.size_bytes,
                    payload_sha256=staged.sha256,
                    content_type=media_type,
                )
                with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                    if resp.status not in (200, 201, 204):
                        raise CatDomainError(
                            DiagnosticErrorCode.INTERNAL_UNEXPECTED,
                            f"Cloudflare R2 PUT returned unexpected status {resp.status}.",
                            stage=ProcessingStage.QUARANTINE_HASH,
                            http_status=502,
                        )
        except urllib.error.HTTPError as exc:
            s3_code = _extract_s3_error_code(exc)
            detail_suffix = f" ({s3_code})" if s3_code else ""
            raise CatDomainError(
                DiagnosticErrorCode.INTERNAL_UNEXPECTED,
                f"Failed uploading immutable artifact to Cloudflare R2 (HTTP {exc.code}{detail_suffix}).",
                stage=ProcessingStage.QUARANTINE_HASH,
                http_status=502,
                recovery_hint="Verify TMU_CAT_R2_* bucket permissions and endpoint connectivity.",
                diagnostics={"http_status": exc.code, "s3_error_code": s3_code, "object_key": object_key},
            ) from exc
        except urllib.error.URLError as exc:
            raise CatDomainError(
                DiagnosticErrorCode.INTERNAL_UNEXPECTED,
                f"Failed reaching Cloudflare R2 object storage: {exc.reason}",
                stage=ProcessingStage.QUARANTINE_HASH,
                http_status=502,
                recovery_hint="Verify TMU_CAT_R2_ENDPOINT_URL network reachability.",
            ) from exc

        if self.cache_max_bytes > 0 and staged.size_bytes <= self.cache_max_bytes:
            cache_path = self.objects_dir / object_key
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged.temp_path, cache_path)
            try:
                os.chmod(cache_path, 0o444)
            except OSError:
                pass
            self._touch_and_evict_cache(cache_path, staged.size_bytes)
        else:
            staged.temp_path.unlink(missing_ok=True)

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
            inline_blob=None,
        )
        session.add(artifact)
        session.flush()
        return artifact

    def cleanup_staged(self, staged: StagedBlob | None) -> None:
        if staged is not None:
            staged.temp_path.unlink(missing_ok=True)

    def is_artifact_present(self, artifact: Artifact) -> bool:
        cache_path = self.objects_dir / artifact.object_key
        if cache_path.is_file():
            return True
        empty_sha = hashlib.sha256(b"").hexdigest()
        req = self._build_signed_request("HEAD", artifact.object_key, payload_sha256=empty_sha)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                return 200 <= resp.status < 300
        except Exception:
            return False

    def verify_diagnostic_sample(
        self,
        artifact: Artifact,
        *,
        allow_remote_head: bool = True,
    ) -> DiagnosticSampleResult:
        """Verify locally cached copy by SHA-256 or spot-check remote R2 object via HEAD without GET downloads."""
        cache_path = self.objects_dir / artifact.object_key
        pinned_local = False
        with self._cache_lock:
            if cache_path.is_file():
                self._pin_unlocked(cache_path)
                pinned_local = True

        if pinned_local:
            try:
                _verify_file_sha256(cache_path, artifact)
                return DiagnosticSampleResult(
                    outcome="verified_sha256",
                    remote_head_attempted=False,
                )
            except CatDomainError as exc:
                return DiagnosticSampleResult(
                    outcome="issue",
                    remote_head_attempted=False,
                    error_code=str(exc.code),
                )
            except FileNotFoundError:
                # Cache file vanished externally before open; treat as uncached below
                pass
            finally:
                self.release_verified_path(cache_path)

        if not allow_remote_head:
            return DiagnosticSampleResult(
                outcome="skipped_uncached",
                remote_head_attempted=False,
            )

        empty_sha = hashlib.sha256(b"").hexdigest()
        req = self._build_signed_request("HEAD", artifact.object_key, payload_sha256=empty_sha)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                if not (200 <= resp.status < 300):
                    return DiagnosticSampleResult(
                        outcome="issue",
                        remote_head_attempted=True,
                        error_code=str(DiagnosticErrorCode.INTERNAL_UNEXPECTED),
                    )
                cl_raw = resp.headers.get("Content-Length")
                if cl_raw is not None:
                    try:
                        remote_size = int(cl_raw)
                    except ValueError:
                        remote_size = int(artifact.size_bytes)
                    if remote_size != int(artifact.size_bytes):
                        return DiagnosticSampleResult(
                            outcome="issue",
                            remote_head_attempted=True,
                            error_code=str(DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH),
                        )
                return DiagnosticSampleResult(
                    outcome="verified_remote_head",
                    remote_head_attempted=True,
                )
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return DiagnosticSampleResult(
                    outcome="issue",
                    remote_head_attempted=True,
                    error_code=str(DiagnosticErrorCode.ARTIFACT_MISSING),
                )
            return DiagnosticSampleResult(
                outcome="issue",
                remote_head_attempted=True,
                error_code=str(DiagnosticErrorCode.INTERNAL_UNEXPECTED),
            )
        except urllib.error.URLError:
            return DiagnosticSampleResult(
                outcome="issue",
                remote_head_attempted=True,
                error_code=str(DiagnosticErrorCode.INTERNAL_UNEXPECTED),
            )

    def release_verified_path(self, path: Path) -> None:
        with self._cache_lock:
            self._unpin_unlocked(path)
            self._evict_unlocked()

    @contextmanager
    def pinned_verified_path(self, artifact: Artifact) -> Iterator[Path]:
        path = self.acquire_verified_path(artifact)
        try:
            yield path
        finally:
            self.release_verified_path(path)

    def acquire_verified_path(self, artifact: Artifact) -> Path:
        """Return verified local cache path pinned against eviction until `release_verified_path` is called."""
        cache_path = self.objects_dir / artifact.object_key
        pinned_existing = False
        with self._cache_lock:
            if cache_path.is_file():
                self._pin_unlocked(cache_path)
                pinned_existing = True

        if pinned_existing:
            try:
                _verify_file_sha256(cache_path, artifact)
                try:
                    sz = cache_path.stat().st_size
                except OSError:
                    sz = int(artifact.size_bytes)
                self._touch_and_evict_cache(cache_path, sz)
                return cache_path
            except FileNotFoundError:
                self.release_verified_path(cache_path)
            except Exception:
                self.release_verified_path(cache_path)
                raise

        empty_sha = hashlib.sha256(b"").hexdigest()
        req = self._build_signed_request("GET", artifact.object_key, payload_sha256=empty_sha)
        fetch_tmp = self.quarantine_dir / f"r2_fetch_{uuid.uuid4().hex}.tmp"
        hasher = hashlib.sha256()
        fetched_size = 0

        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp, fetch_tmp.open("wb") as out:
                while True:
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    hasher.update(chunk)
                    fetched_size += len(chunk)
        except urllib.error.HTTPError as exc:
            fetch_tmp.unlink(missing_ok=True)
            if exc.code == 404:
                raise CatDomainError(
                    DiagnosticErrorCode.ARTIFACT_MISSING,
                    f"Registered artifact '{artifact.id}' ({artifact.kind}) is missing from Cloudflare R2 bucket '{self.bucket_name}'.",
                    stage=ProcessingStage.QUARANTINE_HASH,
                    http_status=500,
                    recovery_hint="Restore the missing object in R2 or re-upload the original document.",
                    diagnostics={"artifact_id": artifact.id, "kind": artifact.kind, "object_key": artifact.object_key},
                ) from exc
            s3_code = _extract_s3_error_code(exc)
            detail_suffix = f" ({s3_code})" if s3_code else ""
            raise CatDomainError(
                DiagnosticErrorCode.INTERNAL_UNEXPECTED,
                f"Cloudflare R2 GET failed with HTTP {exc.code}{detail_suffix} for artifact '{artifact.id}'.",
                stage=ProcessingStage.QUARANTINE_HASH,
                http_status=502,
                diagnostics={"http_status": exc.code, "s3_error_code": s3_code, "artifact_id": artifact.id},
            ) from exc
        except urllib.error.URLError as exc:
            fetch_tmp.unlink(missing_ok=True)
            raise CatDomainError(
                DiagnosticErrorCode.INTERNAL_UNEXPECTED,
                f"Failed reaching Cloudflare R2 while retrieving artifact '{artifact.id}': {exc.reason}",
                stage=ProcessingStage.QUARANTINE_HASH,
                http_status=502,
            ) from exc

        actual_sha = hasher.hexdigest()
        if actual_sha != artifact.sha256:
            fetch_tmp.unlink(missing_ok=True)
            raise CatDomainError(
                DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH,
                f"Cloudflare R2 object for artifact '{artifact.id}' failed SHA-256 verification.",
                stage=ProcessingStage.QUARANTINE_HASH,
                http_status=500,
                recovery_hint="Object integrity mismatch detected in R2; restore verified backup.",
                diagnostics={
                    "artifact_id": artifact.id,
                    "expected_sha256": artifact.sha256,
                    "actual_sha256": actual_sha,
                },
            )

        cache_path.parent.mkdir(parents=True, exist_ok=True)
        existed_before_replace = False
        try:
            with self._cache_lock:
                if cache_path.is_file():
                    existed_before_replace = True
                else:
                    os.replace(fetch_tmp, cache_path)
                    try:
                        os.chmod(cache_path, 0o444)
                    except OSError:
                        pass
                self._cache_lru.pop(cache_path, None)
                self._cache_lru[cache_path] = max(0, int(fetched_size))
                try:
                    os.utime(cache_path, None)
                except OSError:
                    pass
                self._pin_unlocked(cache_path)
                self._evict_unlocked(protect_path=cache_path)
        finally:
            fetch_tmp.unlink(missing_ok=True)

        if existed_before_replace:
            try:
                _verify_file_sha256(cache_path, artifact)
            except Exception:
                self.release_verified_path(cache_path)
                raise

        return cache_path

    def resolve_verified_path(self, artifact: Artifact) -> Path:
        """Return verified local cache path, fetching & SHA-256-verifying from Cloudflare R2 on cache miss."""
        path = self.acquire_verified_path(artifact)
        with self._cache_lock:
            self._unpin_unlocked(path)
            self._evict_unlocked(protect_path=path)
        return path

    def read_verified_bytes(self, artifact: Artifact) -> bytes:
        with self.pinned_verified_path(artifact) as path:
            return path.read_bytes()


def create_artifact_store(settings: Settings) -> LocalImmutableArtifactStore | R2ImmutableArtifactStore:
    """Instantiate the configured artifact storage backend ('local' or 'r2')."""
    backend = settings.storage_backend.strip().lower()
    if backend == "r2":
        return R2ImmutableArtifactStore(
            root_dir=settings.storage_root,
            max_upload_bytes=settings.max_upload_bytes,
            endpoint_url=settings.r2_endpoint_url,
            bucket_name=settings.r2_bucket_name,
            access_key_id=settings.r2_access_key_id,
            secret_access_key=settings.r2_secret_access_key,
            region=settings.r2_region,
            key_prefix=settings.r2_key_prefix,
            timeout_seconds=settings.r2_http_timeout_seconds,
            cache_max_bytes=settings.r2_cache_max_bytes,
        )
    return LocalImmutableArtifactStore(
        root_dir=settings.storage_root,
        max_upload_bytes=settings.max_upload_bytes,
        persist_blobs_in_db=settings.persist_artifacts_in_db,
    )
