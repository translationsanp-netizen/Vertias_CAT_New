"""Source-artifact integrity evidence shared by the native Office exporters (Phase 15).

The DOCX, XLSX and PPTX reconstructors only ever *read* the pinned source artifact. Until now
that was a property of the code rather than something the export could attest to, so a delivery
had no persisted answer to "was the source still intact when this file was produced?" — a
question Phase 14 could therefore only report as ``unavailable``.

The PDF exporter already re-hashes its source before and after reconstruction and raises
``ARTIFACT_HASH_MISMATCH`` if it moved. This module gives the three Office families the same
check with the same failure mode, without touching how any of them reads or writes.

What this proves, exactly:

* the file the exporter read is byte-identical at the end of the export to what it was at the
  start, so the deliverable was produced from the artifact whose SHA-256 the platform verified
  when it pinned the path;
* it does **not** claim the hash equals the value recorded on the ``Artifact`` row — that
  comparison is made by ``ArtifactStore.pinned_verified_path`` when the path is acquired, and
  re-asserting it here would duplicate a check that has already failed closed if it were wrong.

The digest itself never leaves the process: only the boolean outcome is persisted, because a
source-hash value is internal provenance (Phase 14 deliberately does not surface
``source_pdf_sha256`` for the same reason).
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

#: Streaming chunk size. Office packages are small enough to read whole, but a 200 MB scan of
#: embedded media is exactly the case where a chunked hash keeps memory flat.
_HASH_CHUNK_BYTES = 64 * 1024


@dataclass(frozen=True)
class SourceFingerprint:
    """Digest of the source artifact captured before reconstruction starts."""

    sha256: str
    size_bytes: int


def _digest(path: Path) -> tuple[str, int]:
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_HASH_CHUNK_BYTES)
            if not chunk:
                break
            hasher.update(chunk)
            total += len(chunk)
    return hasher.hexdigest(), total


def capture_source_fingerprint(path: Path) -> SourceFingerprint:
    """Hash the source artifact before the exporter reads it."""
    try:
        digest, size = _digest(path)
    except OSError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Unable to read the source artifact for export verification: {exc}",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        ) from exc
    return SourceFingerprint(sha256=digest, size_bytes=size)


def assert_source_unchanged(
    fingerprint: SourceFingerprint,
    path: Path,
    *,
    format_label: str,
) -> None:
    """Raise unless the source artifact is still byte-identical to ``fingerprint``.

    Called after reconstruction, so the window it covers is the whole export. A mismatch means
    the deliverable's provenance claim would be false, which is a delivery-blocking condition
    rather than something to record and ship.
    """
    try:
        digest, size = _digest(path)
    except OSError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_MISSING,
            f"Unable to re-read the source artifact after {format_label} export: {exc}",
            stage=ProcessingStage.PACKAGE_VALIDATE,
            http_status=500,
        ) from exc
    if digest != fingerprint.sha256 or size != fingerprint.size_bytes:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH,
            f"The source artifact changed while the {format_label} deliverable was produced.",
            stage=ProcessingStage.PACKAGE_VALIDATE,
            http_status=500,
            diagnostics={
                "expected_size_bytes": fingerprint.size_bytes,
                "observed_size_bytes": size,
            },
        )


def collect_placeholder_texts(tag_registry_raw: dict[str, Any] | None) -> set[str]:
    """Return the literal placeholder text a paragraph blueprint protects as a slot.

    Two registry dialects exist. The DOCX parser tags a placeholder as
    ``native_ref.slot_kind == "placeholder"``; the shared filter helper used by XLSX and PPTX tags
    it as ``native_ref.kind == "placeholder"``. Both re-emit the placeholder as literal text, so
    both can be verified by searching the reconstructed part. Structural slots (``<imgN/>``,
    whose protected text is internal markup) are deliberately excluded: they cannot be checked
    this way, and reporting them as failures would be false evidence.
    """
    texts: set[str] = set()
    for meta in (tag_registry_raw or {}).values():
        if not isinstance(meta, dict):
            continue
        native_ref = meta.get("native_ref") or {}
        tagged_as_placeholder = (
            native_ref.get("slot_kind") == "placeholder" or native_ref.get("kind") == "placeholder"
        )
        if not tagged_as_placeholder:
            continue
        text = str(meta.get("protected_text") or native_ref.get("protected_text") or native_ref.get("raw") or "")
        if text:
            texts.add(text)
    return texts


def verify_placeholder_integrity(
    package_bytes: bytes,
    texts_by_part: dict[str, set[str]],
) -> tuple[bool, int]:
    """Verify every protected placeholder still appears in the part that carried it.

    Returns ``(intact, checked_count)``. The count is the number of distinct placeholder texts
    looked for, which may legitimately be zero for a document without placeholders: the caller
    records the count alongside the boolean, so "nothing to check" is distinguishable from
    "the check never ran" (which is recorded by the keys being absent entirely).
    """
    checked = 0
    try:
        with zipfile.ZipFile(io.BytesIO(package_bytes), "r") as zf:
            names = {n for n in zf.namelist() if not n.endswith("/")}
            for part, texts in texts_by_part.items():
                if not texts:
                    continue
                if part not in names:
                    return False, len(texts)
                root = etree.fromstring(zf.read(part))
                part_text = "".join(root.itertext())
                for text in texts:
                    checked += 1
                    if text not in part_text:
                        return False, checked
    except (zipfile.BadZipFile, etree.XMLSyntaxError, KeyError):
        return False, checked
    return True, checked
