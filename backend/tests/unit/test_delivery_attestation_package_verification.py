"""Phase 16 — package-level attestation verification (embedded member, envelope, bounded I/O).

The signature primitives are covered by ``test_delivery_attestation_crypto.py``. This module covers
what happens once a real ZIP is involved, and it exists because a security review found three gaps:

1. a valid *detached* attestation used to make an archive that had lost its embedded
   ``delivery_attestation.json`` report as a verified package;
2. only ``signed_payload_b64`` was compared between the embedded and detached copies, so a
   modified embedded *signature*, ``key_id``, ``public_key_b64`` or other envelope field survived
   verification;
3. the CLI read the whole archive into memory, hashed members with one unbounded ``read()``, relied
   on declared sizes for its limits, and decompressed the archive twice (``testzip()`` plus per-member
   reads).

Every case here uses real Ed25519 keys generated at runtime and real ZIP files built on disk.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from app.domain import delivery_attestation as att
from app.domain.delivery_attestation import (
    ATTESTATION_ARCHIVE_PATH,
    MAX_ATTESTATION_MEMBER_BYTES,
    READ_CHUNK_BYTES,
    BoundedReadError,
    SignedMember,
    build_attestation_document,
    build_attestation_payload,
    build_member_inventory,
    verify_delivery_attestation,
)
from tests.fixtures.attestation_keys import EphemeralSigningKey, generate_signing_key

MANIFEST_BYTES = b'{"schema_version":"1.1","delivery_ref":"DLV-2026-0042","documents":[]}'
SUMMARY_BYTES = b"TMU VeritasCAT delivery summary\n"
DELIVERABLE_PATH = "deliverables/charter_fa-AF.docx"
DELIVERABLE_BYTES = b"PK\x03\x04" + b"deliverable-payload" * 64
SUPPORTING_PATH = "supporting/notes.txt"
SUPPORTING_BYTES = b"supporting instructions\n"


def _member(path: str, payload: bytes, role: str = "deliverable") -> SignedMember:
    return SignedMember(
        path=path,
        sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload),
        role=role,
    )


def _document(key: EphemeralSigningKey, deliverables: list[tuple[str, bytes]]) -> dict[str, Any]:
    inventory = build_member_inventory(
        manifest_sha256=hashlib.sha256(MANIFEST_BYTES).hexdigest(),
        manifest_size_bytes=len(MANIFEST_BYTES),
        summary_sha256=hashlib.sha256(SUMMARY_BYTES).hexdigest(),
        summary_size_bytes=len(SUMMARY_BYTES),
        deliverables=[
            _member(path, payload, "supporting" if path.startswith("supporting/") else "deliverable")
            for path, payload in deliverables
        ],
    )
    payload = build_attestation_payload(
        delivery_ref="DLV-2026-0042",
        revision_number=2,
        package_id="6f2c1f9e-0000-4000-8000-000000000042",
        source_locale="en-US",
        target_locale="fa-AF",
        document_count=sum(1 for path, _ in deliverables if path.startswith("deliverables/")),
        manifest_schema_version="1.1",
        manifest_sha256=hashlib.sha256(MANIFEST_BYTES).hexdigest(),
        members=inventory,
        issuer="TMU VeritasCAT Delivery Authority",
        key_id=key.key_id,
        attested_at="2026-02-03T04:05:06Z",
    )
    return build_attestation_document(payload, seed=key.seed, key_id=key.key_id)


def _serialize(document: dict[str, Any], *, indent: int = 2) -> bytes:
    return json.dumps(document, indent=indent, sort_keys=True, ensure_ascii=False).encode("utf-8")


def _write_package(
    path: Path,
    *,
    document: dict[str, Any] | None,
    embedded_document: dict[str, Any] | None = None,
    deliverables: list[tuple[str, bytes]] | None = None,
    compression: int = zipfile.ZIP_DEFLATED,
    extra_member: tuple[str, bytes] | None = None,
) -> Path:
    """Write a real delivery-shaped ZIP.

    ``document`` is the detached attestation (what the client downloaded); ``embedded_document`` is
    what goes inside the archive — normally the same object, and deliberately different in the
    tampering tests. ``None`` for ``embedded_document`` omits the member entirely.
    """
    members = deliverables or [
        (DELIVERABLE_PATH, DELIVERABLE_BYTES),
        (SUPPORTING_PATH, SUPPORTING_BYTES),
    ]
    with zipfile.ZipFile(path, "w", compression) as archive:
        archive.writestr("delivery_manifest.json", MANIFEST_BYTES)
        archive.writestr("DELIVERY_SUMMARY.txt", SUMMARY_BYTES)
        for name, payload in members:
            archive.writestr(name, payload)
        if extra_member is not None:
            archive.writestr(*extra_member)
        if embedded_document is not None:
            archive.writestr(ATTESTATION_ARCHIVE_PATH, _serialize(embedded_document))
    return path


def _package(tmp_path: Path, key: EphemeralSigningKey, name: str = "package.zip") -> tuple[Path, dict[str, Any]]:
    document = _document(key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)])
    path = _write_package(tmp_path / name, document=document, embedded_document=document)
    return path, document


def _verify(package: Any, document: dict[str, Any], key: EphemeralSigningKey, **kwargs: Any):
    return verify_delivery_attestation(
        attestation=_serialize(document),
        trusted_keys=key.registry(),
        package_zip=package,
        **kwargs,
    )


# ── The happy path, from every supported input form ────────────────────────


def test_valid_package_verifies_from_a_filesystem_path(tmp_path: Path) -> None:
    key = generate_signing_key("package-authority")
    path, document = _package(tmp_path, key)

    result = _verify(path, document, key)

    assert result.ok, result.messages
    assert result.details["package_verified"] is True
    assert result.details["signature_only"] is False
    assert result.details["attestation_member_present"] is True
    assert result.details["embedded_attestation_matches"] is True
    assert result.details["verified_member_count"] == result.details["expected_member_count"] == 4
    assert any("identical, field for field" in message for message in result.messages)


def test_valid_package_verifies_from_a_read_only_stream(tmp_path: Path) -> None:
    """A caller may hand over an open file instead of a path; the verifier must not close it."""
    key = generate_signing_key("stream-authority")
    path, document = _package(tmp_path, key)
    with path.open("rb") as stream:
        result = verify_delivery_attestation(
            attestation=_serialize(document), trusted_keys=key.registry(), package_zip=stream
        )
        assert result.ok, result.messages
        assert not stream.closed, "the verifier must not close a caller-owned stream"


def test_valid_package_still_accepts_raw_bytes(tmp_path: Path) -> None:
    key = generate_signing_key("bytes-authority")
    path, document = _package(tmp_path, key)
    result = _verify(path.read_bytes(), document, key)
    assert result.ok, result.messages


# ── Finding 1: the archive must carry its own attestation ──────────────────


def test_archive_without_embedded_attestation_is_not_verified(tmp_path: Path) -> None:
    """A valid detached copy must never substitute for a stripped embedded member."""
    key = generate_signing_key("strip-authority")
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    stripped = _write_package(tmp_path / "stripped.zip", document=document, embedded_document=None)

    result = _verify(stripped, document, key)

    assert not result.ok
    assert result.status == "attestation_member_missing"
    assert result.exit_code == 6
    assert result.details.get("package_verified") is not True
    assert "detached attestation cannot substitute" in result.messages[0]
    assert ATTESTATION_ARCHIVE_PATH in result.messages[0]


def test_signature_only_mode_is_explicitly_not_package_verification(tmp_path: Path) -> None:
    """``package_zip=None`` stays supported, and stays honest about what it did not check."""
    key = generate_signing_key("sigonly-authority")
    _, document = _package(tmp_path, key)

    result = verify_delivery_attestation(
        attestation=_serialize(document), trusted_keys=key.registry(), package_zip=None
    )

    assert result.ok
    assert result.details["package_verified"] is False
    assert result.details["signature_only"] is True
    assert result.details["attestation_member_present"] is None
    assert any("SIGNATURE ONLY" in message and "NOT verified" in message for message in result.messages)


# ── Finding 2: the complete document must match, not just signed bytes ─────


def _flip_signature(document: dict[str, Any]) -> dict[str, Any]:
    altered = json.loads(json.dumps(document))
    raw = bytearray(base64.b64decode(altered["signature"]))
    raw[5] ^= 0xFF
    altered["signature"] = base64.b64encode(bytes(raw)).decode("ascii")
    return altered


def _replace_public_key(document: dict[str, Any]) -> dict[str, Any]:
    altered = json.loads(json.dumps(document))
    altered["public_key_b64"] = generate_signing_key("impostor").public_key_b64
    return altered


#: case name -> (document mutation, the field name the verifier should report as differing)
ENVELOPE_ALTERATIONS: dict[str, tuple[Any, str]] = {
    # The signature itself: an attacker swapping the evidence of *who* signed.
    "signature": (_flip_signature, "signature"),
    # Envelope metadata that the signature does not cover.
    "key_id": (lambda d: {**json.loads(json.dumps(d)), "key_id": "some-other-authority"}, "key_id"),
    "public_key_b64": (_replace_public_key, "public_key_b64"),
    "algorithm": (lambda d: {**json.loads(json.dumps(d)), "algorithm": "EdDSA"}, "algorithm"),
    "signature_encoding": (
        lambda d: {**json.loads(json.dumps(d)), "signature_encoding": "base64url"},
        "signature_encoding",
    ),
    "attestation_schema_version": (
        lambda d: {**json.loads(json.dumps(d)), "attestation_schema_version": "1.1"},
        "attestation_schema_version",
    ),
    # An extra field nobody reads yet: "any other serialized field" must still be caught.
    "extra_field": (
        lambda d: {**json.loads(json.dumps(d)), "operator_note": "injected"},
        "operator_note",
    ),
    # A field removed from the envelope.
    "removed_field": (
        lambda d: {
            key: value
            for key, value in json.loads(json.dumps(d)).items()
            if key != "public_key_b64"
        },
        "public_key_b64",
    ),
    # The readable payload, changed in the archive copy only.
    "payload": (
        lambda d: {
            **json.loads(json.dumps(d)),
            "payload": {
                **d["payload"],
                "delivery": {**d["payload"]["delivery"], "revision_number": 99},
            },
        },
        "payload",
    ),
}


@pytest.mark.parametrize("case", sorted(ENVELOPE_ALTERATIONS))
def test_modified_embedded_envelope_field_is_rejected(tmp_path: Path, case: str) -> None:
    """Every field of the embedded document is part of the contract, not only the signed bytes."""
    mutate, expected_field = ENVELOPE_ALTERATIONS[case]
    key = generate_signing_key("envelope-authority")
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    altered = mutate(document)
    path = _write_package(
        tmp_path / f"altered-{case}.zip",
        document=document,
        embedded_document=altered,
    )

    result = _verify(path, document, key)

    assert not result.ok, f"a modified embedded {case!r} was accepted"
    assert result.status == "payload_tampered"
    assert result.exit_code == 2
    # A failed result must not carry a field that reads as "the package was verified".
    assert result.details.get("package_verified") is not True
    reported = result.details.get("differing_fields") or []
    assert expected_field in reported, f"expected {expected_field!r} in {reported}"


def test_embedded_attestation_from_another_package_is_rejected(tmp_path: Path) -> None:
    """A different, perfectly valid attestation is still the wrong one for this archive."""
    key = generate_signing_key("swap-authority")
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    other = _document(key, [("deliverables/other_fa-AF.docx", b"other payload")])
    path = _write_package(tmp_path / "swapped.zip", document=document, embedded_document=other)

    result = _verify(path, document, key)

    assert not result.ok
    assert result.status == "payload_tampered"
    assert "payload" in (result.details.get("differing_fields") or [])


def test_embedded_attestation_that_is_not_json_is_rejected(tmp_path: Path) -> None:
    key = generate_signing_key("notjson-authority")
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    path = tmp_path / "not-json.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("delivery_manifest.json", MANIFEST_BYTES)
        archive.writestr("DELIVERY_SUMMARY.txt", SUMMARY_BYTES)
        archive.writestr(DELIVERABLE_PATH, DELIVERABLE_BYTES)
        archive.writestr(SUPPORTING_PATH, SUPPORTING_BYTES)
        archive.writestr(ATTESTATION_ARCHIVE_PATH, b"{not json")

    result = _verify(path, document, key)

    assert result.status == "unsupported_attestation"
    assert result.exit_code == 8


def test_whitespace_only_reformatting_of_the_embedded_copy_is_tolerated(tmp_path: Path) -> None:
    """The contract is about the document's content, not its indentation.

    The comparison is made on the complete canonical document, so a re-serialized copy that carries
    exactly the same fields is accepted, while every value change is rejected (tests above).
    """
    key = generate_signing_key("reformat-authority")
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    path = tmp_path / "reformatted.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("delivery_manifest.json", MANIFEST_BYTES)
        archive.writestr("DELIVERY_SUMMARY.txt", SUMMARY_BYTES)
        archive.writestr(DELIVERABLE_PATH, DELIVERABLE_BYTES)
        archive.writestr(SUPPORTING_PATH, SUPPORTING_BYTES)
        # Compact instead of indented, and with the keys in insertion order.
        archive.writestr(
            ATTESTATION_ARCHIVE_PATH,
            json.dumps(document, separators=(",", ":"), sort_keys=False).encode("utf-8"),
        )

    result = _verify(path, document, key)
    assert result.ok, result.messages


# ── Finding 3: bounded, single-pass verification ───────────────────────────


def test_streamed_member_larger_than_the_limit_aborts_mid_read() -> None:
    """The limit is enforced on the bytes produced, not on a declared size."""
    oversized = io.BytesIO(b"x" * 64_000)
    with pytest.raises(BoundedReadError, match="per-member limit"):
        att._stream_member_digest(
            oversized,
            label="deliverables/huge.docx",
            max_member_bytes=1024,
            max_total_bytes=10_000_000,
        )


def test_streamed_total_limit_aborts_mid_read() -> None:
    stream = io.BytesIO(b"y" * 64_000)
    with pytest.raises(BoundedReadError, match="total uncompressed limit"):
        att._stream_member_digest(
            stream,
            label="deliverables/a.docx",
            max_member_bytes=10_000_000,
            max_total_bytes=2048,
        )


def test_multi_chunk_member_is_hashed_correctly() -> None:
    """A member spanning several read chunks must produce the same digest as a single read."""
    payload = bytes(range(256)) * ((2 * READ_CHUNK_BYTES) // 256 + 3)
    digest, size, crc = att._stream_member_digest(
        io.BytesIO(payload),
        label="deliverables/large.docx",
        max_member_bytes=10 * READ_CHUNK_BYTES,
        max_total_bytes=100 * READ_CHUNK_BYTES,
    )
    assert digest == hashlib.sha256(payload).hexdigest()
    assert size == len(payload)
    import zlib

    assert crc == zlib.crc32(payload) & 0xFFFFFFFF


def test_member_declared_above_the_per_member_limit_is_rejected(tmp_path: Path) -> None:
    key = generate_signing_key("big-member-authority")
    path, document = _package(tmp_path, key)
    result = _verify(path, document, key, max_member_bytes=1024)
    assert result.status == "malformed_package"
    assert "per-member limit" in result.messages[0]


def test_archive_declared_above_the_total_limit_is_rejected(tmp_path: Path) -> None:
    key = generate_signing_key("big-archive-authority")
    path, document = _package(tmp_path, key)
    result = _verify(path, document, key, max_total_bytes=1024)
    assert result.status == "malformed_package"
    assert "total uncompressed limit" in result.messages[0]


def test_oversized_embedded_attestation_is_rejected(tmp_path: Path) -> None:
    """The embedded member is not in the signed inventory, so it has its own hard cap."""
    key = generate_signing_key("big-attestation-authority")
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    path = tmp_path / "fat-attestation.zip"
    padding = " " * (MAX_ATTESTATION_MEMBER_BYTES + 1024)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("delivery_manifest.json", MANIFEST_BYTES)
        archive.writestr("DELIVERY_SUMMARY.txt", SUMMARY_BYTES)
        archive.writestr(DELIVERABLE_PATH, DELIVERABLE_BYTES)
        archive.writestr(SUPPORTING_PATH, SUPPORTING_BYTES)
        archive.writestr(ATTESTATION_ARCHIVE_PATH, _serialize(document) + padding.encode())

    result = _verify(path, document, key)

    assert result.status == "malformed_package"
    assert "limit" in result.messages[0]


def test_corrupted_member_bytes_are_caught_by_crc_in_the_single_pass(tmp_path: Path) -> None:
    """CRC-32 is now checked during the hashing read, replacing a second `testzip()` pass."""
    key = generate_signing_key("crc-authority")
    path = tmp_path / "crc.zip"
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    _write_package(
        path,
        document=document,
        embedded_document=document,
        compression=zipfile.ZIP_STORED,
    )

    raw = bytearray(path.read_bytes())
    offset = raw.index(DELIVERABLE_BYTES)
    raw[offset + 10] ^= 0xFF  # same length, different bytes: CRC and digest both change
    path.write_bytes(bytes(raw))

    result = _verify(path, document, key)

    assert not result.ok
    assert result.status == "malformed_package"
    assert "CRC-32" in result.messages[0]


def test_archive_is_opened_in_a_single_decompression_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard against reintroducing `ZipFile.testzip()` or any other extra pass."""
    key = generate_signing_key("onepass-authority")
    path, document = _package(tmp_path, key)

    calls = {"testzip": 0, "open": 0}
    real_testzip = zipfile.ZipFile.testzip

    def counting_testzip(self: zipfile.ZipFile):
        calls["testzip"] += 1
        return real_testzip(self)

    real_open = zipfile.ZipFile.open

    def counting_open(self: zipfile.ZipFile, name, *args, **kwargs):
        calls["open"] += 1
        return real_open(self, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "testzip", counting_testzip)
    monkeypatch.setattr(zipfile.ZipFile, "open", counting_open)

    result = _verify(path, document, key)

    assert result.ok, result.messages
    assert calls["testzip"] == 0, "verification must not run a separate CRC pass"
    # Four signed members (manifest, summary, deliverable, supporting file) plus the embedded
    # attestation, each opened exactly once.
    assert calls["open"] == 5


def test_empty_and_missing_archives_report_malformed_package(tmp_path: Path) -> None:
    key = generate_signing_key("bad-archive-authority")
    _, document = _package(tmp_path, key)

    empty = _verify(b"", document, key)
    assert empty.status == "malformed_package"

    missing = _verify(tmp_path / "does-not-exist.zip", document, key)
    assert missing.status == "malformed_package"


# ── Ordering guarantees that the new check must not disturb ────────────────


def test_missing_signed_member_still_reports_missing_member(tmp_path: Path) -> None:
    key = generate_signing_key("missing-authority")
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    path = _write_package(
        tmp_path / "missing.zip",
        document=document,
        embedded_document=document,
        deliverables=[(DELIVERABLE_PATH, DELIVERABLE_BYTES)],
    )
    result = _verify(path, document, key)
    assert result.status == "missing_member"
    assert result.exit_code == 6


def test_unexpected_member_still_reports_unexpected_member(tmp_path: Path) -> None:
    key = generate_signing_key("unexpected-authority")
    document = _document(
        key, [(DELIVERABLE_PATH, DELIVERABLE_BYTES), (SUPPORTING_PATH, SUPPORTING_BYTES)]
    )
    path = _write_package(
        tmp_path / "unexpected.zip",
        document=document,
        embedded_document=document,
        extra_member=("deliverables/extra.docx", b"surprise"),
    )
    result = _verify(path, document, key)
    assert result.status == "unexpected_member"
    assert result.exit_code == 7
