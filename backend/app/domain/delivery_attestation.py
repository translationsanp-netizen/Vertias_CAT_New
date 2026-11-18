"""Portable delivery attestation: canonical payload, Ed25519 envelope, and offline verification.

This module is deliberately **dependency-light**: it imports the standard library and
``cryptography`` only. It must never import the application's settings, database, ORM models or
FastAPI surface, because the same code is used by:

* ``delivery_service`` when a package is assembled (signing side), and
* ``scripts/verify_delivery_attestation.py``, which runs on a third party's machine with no
  database, no API server and no access to the issuing workspace (verification side).

Keeping one implementation for both sides is what stops the shipped verifier from drifting away
from the signer: there is no second opinion about what "verified" means.

Design summary (see ``docs/phase16-signed-delivery-attestations.md`` for the full contract):

* **Signature scheme.** Ed25519 over the exact UTF-8 bytes stored in ``signed_payload_b64``.
  The envelope carries those bytes rather than re-deriving them, so a verifier in any language
  never has to reproduce a canonicalization algorithm to check authenticity.
* **Canonical form.** The signed bytes are produced by :func:`canonical_json_bytes`
  (UTF-8, sorted keys, no insignificant whitespace, integers only). This is documented so an
  independent implementation *can* rebuild them and check equality with ``signed_payload_b64``,
  which the verifier does as an integrity cross-check.
* **No self-reference.** The attestation is embedded in the ZIP it describes, so the ZIP's own
  digest is not signed; the manifest digest plus the complete expected member inventory are
  signed instead.
* **Trust is external.** An embedded public key proves nothing on its own. Verification requires
  a caller-supplied trusted key, and rejects a key whose identity is not in that set.
"""

from __future__ import annotations

import base64
import binascii
import datetime as _dt
import hashlib
import io
import json
import re
import unicodedata
import zipfile
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

# ── Public contract constants ───────────────────────────────────────────────

#: Version of the attestation *document* contract. Bump only for an incompatible change.
ATTESTATION_SCHEMA_VERSION = "1.0"

#: The only signature algorithm this implementation accepts. Written into the signed payload, so
#: a verifier that does not implement it must refuse rather than guess.
ATTESTATION_ALGORITHM = "Ed25519"

#: Encoding used for every binary field in the envelope.
ATTESTATION_BINARY_ENCODING = "base64"

#: Stable archive path of the embedded attestation inside the delivery ZIP.
ATTESTATION_ARCHIVE_PATH = "delivery_attestation.json"

#: Archive path of the manifest inside the delivery ZIP (pre-existing, unchanged).
MANIFEST_ARCHIVE_PATH = "delivery_manifest.json"

#: Archive path of the human-readable summary inside the delivery ZIP (pre-existing, unchanged).
SUMMARY_ARCHIVE_PATH = "DELIVERY_SUMMARY.txt"

#: Roles a signed member can carry.
MEMBER_ROLE_MANIFEST = "manifest"
MEMBER_ROLE_SUMMARY = "summary"
MEMBER_ROLE_DELIVERABLE = "deliverable"
MEMBER_ROLE_SUPPORTING = "supporting"
_VALID_MEMBER_ROLES = frozenset(
    {MEMBER_ROLE_MANIFEST, MEMBER_ROLE_SUMMARY, MEMBER_ROLE_DELIVERABLE, MEMBER_ROLE_SUPPORTING}
)

_KEY_ID_RE = re.compile(r"^[A-Za-z0-9_\-.]{1,64}$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

# ── Exit codes (stable, documented, meaningful to a shell caller) ───────────

EXIT_OK = 0
EXIT_USAGE = 1
EXIT_SIGNATURE_INVALID = 2
EXIT_UNTRUSTED_KEY = 3
EXIT_MANIFEST_MISMATCH = 4
EXIT_MEMBER_MISMATCH = 5
EXIT_MISSING_MEMBER = 6
EXIT_UNEXPECTED_MEMBER = 7
EXIT_UNSUPPORTED_ATTESTATION = 8
EXIT_MALFORMED_PACKAGE = 9

#: Machine-readable status → exit code. The single source of truth for the CLI and for tests.
STATUS_EXIT_CODES: dict[str, int] = {
    "verified": EXIT_OK,
    "usage_error": EXIT_USAGE,
    "signature_invalid": EXIT_SIGNATURE_INVALID,
    "key_mismatch": EXIT_SIGNATURE_INVALID,
    "payload_tampered": EXIT_SIGNATURE_INVALID,
    "untrusted_key": EXIT_UNTRUSTED_KEY,
    "manifest_mismatch": EXIT_MANIFEST_MISMATCH,
    "member_mismatch": EXIT_MEMBER_MISMATCH,
    "missing_member": EXIT_MISSING_MEMBER,
    # A package that lost its embedded attestation is not a verifiable signed delivery, even
    # when a valid detached copy is supplied: the archive must carry its own evidence.
    "attestation_member_missing": EXIT_MISSING_MEMBER,
    "unexpected_member": EXIT_UNEXPECTED_MEMBER,
    "unsupported_attestation": EXIT_UNSUPPORTED_ATTESTATION,
    "malformed_attestation": EXIT_UNSUPPORTED_ATTESTATION,
    "malformed_package": EXIT_MALFORMED_PACKAGE,
}

# ── Archive safety limits for verification ─────────────────────────────────

#: A delivery package is a handful of office documents; these bounds exist so a hostile ZIP
#: cannot turn a verification run into a decompression bomb or a memory exhaustion.
DEFAULT_MAX_MEMBERS = 512
DEFAULT_MAX_MEMBER_BYTES = 512 * 1024 * 1024  # 512 MiB per member
DEFAULT_MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB uncompressed in total
#: Chunk size for streaming members. Every member is hashed in chunks of this size, so a
#: verification run holds at most one chunk per member in memory regardless of archive size.
READ_CHUNK_BYTES = 1024 * 1024
#: Hard cap for the attestation member itself. It is not part of the signed inventory, so it has
#: no signed size to compare against; a cap keeps a hostile archive from using it as a bomb.
MAX_ATTESTATION_MEMBER_BYTES = 8 * 1024 * 1024
#: Offsets/fragments are rejected so a member cannot be shipped with a second hidden payload.
_FORBIDDEN_SCHEME_CHARS = ("\\", ":", "\x00")


class AttestationError(Exception):
    """Raised when an attestation cannot be produced from the given inputs (signing side)."""


class BoundedReadError(Exception):
    """A stream delivered more bytes than its configured limit allows.

    Raised while the bytes are arriving, which is what makes the limits meaningful: an archive
    whose central directory understates a member's real decompressed size is stopped mid-stream
    rather than after the whole member has been inflated into memory.
    """


class AttestationTamperedError(AttestationError):
    """The document is internally inconsistent: the readable payload, the signed bytes and the
    envelope disagree, so at least one of them was altered after signing.

    Kept distinct from a plain :class:`AttestationError` because the two need different language in
    a verification report: "I cannot read this format" is not the same finding as "this document
    was edited", and only the second is evidence of a modified delivery.
    """


# ── Canonical serialization ────────────────────────────────────────────────


def _reject_unsupported_json(value: Any, path: str = "$") -> None:
    """Reject anything whose canonical encoding is not unambiguous across implementations.

    Floats are refused on purpose: IEEE-754 formatting differs between languages and would make
    the signed bytes impossible to reproduce. Sizes are integers, timestamps are ISO-8601 strings,
    so nothing in this contract needs a float.
    """
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise AttestationError(f"Non-string object key at {path}: {key!r}")
            _reject_unsupported_json(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _reject_unsupported_json(item, f"{path}[{index}]")
        return
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, str):
        # Lone surrogates cannot be encoded as UTF-8; refuse them rather than emit invalid bytes.
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:  # pragma: no cover - defensive
            raise AttestationError(f"String at {path} is not valid UTF-8: {exc}") from exc
        return
    raise AttestationError(f"Unsupported JSON value type at {path}: {type(value).__name__}")


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize ``value`` deterministically.

    * UTF-8, no BOM, no trailing newline.
    * Object keys sorted by Unicode code point (``sort_keys=True``).
    * No insignificant whitespace (`,` and `:` separators only).
    * Strings not ASCII-escaped (``ensure_ascii=False``), so the bytes are the actual UTF-8 text.
    * Integers, booleans, ``null``, strings, arrays and objects only (see
      :func:`_reject_unsupported_json`).
    """
    _reject_unsupported_json(value)
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


# ── Encoding helpers ───────────────────────────────────────────────────────


def b64encode(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def b64decode_strict(value: str, *, field_name: str) -> bytes:
    """Decode standard Base64, rejecting non-canonical input instead of guessing."""
    if not isinstance(value, str) or not value:
        raise AttestationError(f"Field '{field_name}' must be a non-empty Base64 string.")
    if not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", value):
        raise AttestationError(f"Field '{field_name}' is not valid standard Base64.")
    try:
        return base64.b64decode(value.encode("ascii"), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AttestationError(f"Field '{field_name}' is not valid standard Base64: {exc}") from exc


def decode_ed25519_seed(raw: str, *, field_name: str = "ed25519 seed") -> bytes:
    """Decode a 32-byte Ed25519 private-key seed from 64-char hex or Base64.

    Ed25519 private keys *are* 32-byte seeds, so this is the whole of the private material: no
    PEM parsing, no DER, no password-protected container that could end up on disk.
    """
    token = (raw or "").strip()
    if not token:
        raise AttestationError(f"{field_name} is empty.")
    if len(token) == 64 and re.fullmatch(r"[0-9a-fA-F]{64}", token):
        seed = bytes.fromhex(token)
    else:
        seed = b64decode_strict(token, field_name=field_name)
    if len(seed) != 32:
        raise AttestationError(f"{field_name} must decode to exactly 32 bytes (got {len(seed)}).")
    return seed


def decode_ed25519_public_key(raw: str, *, field_name: str = "ed25519 public key") -> bytes:
    """Decode a 32-byte raw Ed25519 public key from Base64."""
    key = b64decode_strict((raw or "").strip(), field_name=field_name)
    if len(key) != 32:
        raise AttestationError(f"{field_name} must decode to exactly 32 bytes (got {len(key)}).")
    return key


def public_key_b64_from_seed(seed: bytes) -> str:
    """Derive the Base64 raw public key for a private seed (used for config validation)."""
    private = Ed25519PrivateKey.from_private_bytes(seed)
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return b64encode(public)


def public_key_b64_from_pem(pem: str) -> str:
    """Accept an operator-supplied PEM public key and return the raw Base64 form."""
    key = serialization.load_pem_public_key((pem or "").strip().encode("utf-8"))
    if not isinstance(key, Ed25519PublicKey):
        raise AttestationError("Supplied PEM public key is not an Ed25519 key.")
    return b64encode(
        key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
    )


def utc_timestamp(moment: _dt.datetime | None = None) -> str:
    """Unambiguous UTC ISO-8601 with an explicit ``Z`` and no microseconds.

    Microseconds are dropped so the value is stable, human-readable and never depends on clock
    precision; the timestamp identifies *when* the authority signed, not a precise instant.
    """
    current = moment or _dt.datetime.now(_dt.UTC)
    if current.tzinfo is None:
        raise AttestationError("Attestation timestamps must be timezone-aware UTC.")
    return current.astimezone(_dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_utc_timestamp(value: Any) -> _dt.datetime:
    if not isinstance(value, str) or not value:
        raise AttestationError("attested_at must be a non-empty ISO-8601 string.")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = _dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise AttestationError(f"attested_at is not a valid ISO-8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        raise AttestationError("attested_at must carry an explicit UTC offset.")
    if parsed.utcoffset() != _dt.timedelta(0):
        # A non-UTC offset is still an unambiguous instant, but accepting it would mean the
        # contract permits two spellings of the same signature timestamp. Reject it and keep the
        # documented form ("...Z") the only accepted one.
        raise AttestationError(
            f"attested_at must be expressed in UTC ('Z'), not a local offset: {value!r}"
        )
    return parsed.astimezone(_dt.UTC)


# ── Archive path hygiene ───────────────────────────────────────────────────


def is_safe_archive_path(path: str) -> bool:
    """Reject absolute paths, traversal, drive letters, backslashes and control characters.

    The verifier never extracts, but a delivery ZIP that *could* escape a destination directory is
    still not a package a client should be told is trustworthy.
    """
    if not isinstance(path, str) or not path or len(path) > 512:
        return False
    if path.startswith(("/", "~")):
        return False
    if any(char in path for char in _FORBIDDEN_SCHEME_CHARS):
        return False
    if any(unicodedata.category(char) == "Cc" for char in path):
        return False
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return False
    return not path.endswith("/")


def _is_symlink_member(info: zipfile.ZipInfo) -> bool:
    return (info.external_attr >> 16) & 0o170000 == 0o120000


# ── Payload construction ───────────────────────────────────────────────────


@dataclass(frozen=True)
class SignedMember:
    """One expected archive member, as it will be signed."""

    path: str
    sha256: str
    size_bytes: int
    role: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "role": self.role,
        }


def build_member_inventory(
    *,
    manifest_sha256: str,
    manifest_size_bytes: int,
    summary_sha256: str,
    summary_size_bytes: int,
    deliverables: Sequence[SignedMember],
) -> list[SignedMember]:
    """Assemble the signed member inventory in a deterministic (path-sorted) order."""
    members = [
        SignedMember(
            path=MANIFEST_ARCHIVE_PATH,
            sha256=manifest_sha256,
            size_bytes=manifest_size_bytes,
            role=MEMBER_ROLE_MANIFEST,
        ),
        SignedMember(
            path=SUMMARY_ARCHIVE_PATH,
            sha256=summary_sha256,
            size_bytes=summary_size_bytes,
            role=MEMBER_ROLE_SUMMARY,
        ),
        *deliverables,
    ]
    seen: set[str] = set()
    for member in members:
        if not is_safe_archive_path(member.path):
            raise AttestationError(f"Unsafe archive path in inventory: {member.path!r}")
        if not _SHA256_HEX_RE.fullmatch(member.sha256 or ""):
            raise AttestationError(f"Invalid SHA-256 for member {member.path!r}.")
        if not isinstance(member.size_bytes, int) or member.size_bytes < 0:
            raise AttestationError(f"Invalid size for member {member.path!r}.")
        if member.role not in _VALID_MEMBER_ROLES:
            raise AttestationError(f"Invalid role for member {member.path!r}: {member.role!r}")
        if member.path == ATTESTATION_ARCHIVE_PATH:
            raise AttestationError(
                f"The attestation member '{ATTESTATION_ARCHIVE_PATH}' cannot sign itself."
            )
        if member.path in seen:
            raise AttestationError(f"Duplicate archive path in inventory: {member.path!r}")
        seen.add(member.path)
    return sorted(members, key=lambda member: member.path)


def build_attestation_payload(
    *,
    delivery_ref: str,
    revision_number: int,
    package_id: str,
    source_locale: str,
    target_locale: str,
    document_count: int,
    manifest_schema_version: str,
    manifest_sha256: str,
    members: Sequence[SignedMember],
    issuer: str,
    key_id: str,
    attested_at: str,
    supersedes_delivery_ref: str | None = None,
) -> dict[str, Any]:
    """Build the exact object that will be signed.

    Everything here is delivery-identity or integrity metadata. Deliberately absent: internal
    notes, reviewer comments, recipient contact details, source/target text, credentials, private
    keys, and the ZIP's own digest (which would be circular — the attestation is inside it).
    """
    for label, value in (
        ("delivery_ref", delivery_ref),
        ("package_id", package_id),
        ("issuer", issuer),
        ("key_id", key_id),
        ("manifest_schema_version", manifest_schema_version),
        ("source_locale", source_locale),
        ("target_locale", target_locale),
    ):
        if not isinstance(value, str) or not value.strip():
            raise AttestationError(f"'{label}' must be a non-empty string.")
    if not _KEY_ID_RE.fullmatch(key_id):
        raise AttestationError(f"Invalid key_id {key_id!r}: expected 1..64 [A-Za-z0-9_.-] chars.")
    if not _SHA256_HEX_RE.fullmatch(manifest_sha256 or ""):
        raise AttestationError("manifest_sha256 must be a lowercase 64-character hex digest.")
    if not isinstance(revision_number, int) or revision_number < 1:
        raise AttestationError("revision_number must be a positive integer.")
    if not isinstance(document_count, int) or document_count < 0:
        raise AttestationError("document_count must be a non-negative integer.")

    return {
        "attestation_schema_version": ATTESTATION_SCHEMA_VERSION,
        "algorithm": ATTESTATION_ALGORITHM,
        "attested_at": attested_at,
        "issuer": issuer.strip(),
        "key_id": key_id,
        "delivery": {
            "delivery_ref": delivery_ref,
            "revision_number": revision_number,
            "package_id": package_id,
            "supersedes_delivery_ref": supersedes_delivery_ref or None,
            "source_locale": source_locale,
            "target_locale": target_locale,
            "document_count": document_count,
        },
        "manifest": {
            "archive_path": MANIFEST_ARCHIVE_PATH,
            "schema_version": manifest_schema_version,
            "sha256": manifest_sha256,
        },
        "package": {
            "attestation_path": ATTESTATION_ARCHIVE_PATH,
            "member_count": len(members),
            "total_size_bytes": sum(member.size_bytes for member in members),
            "members": [member.as_dict() for member in members],
        },
    }


def build_attestation_document(
    payload: Mapping[str, Any],
    *,
    seed: bytes,
    key_id: str,
) -> dict[str, Any]:
    """Sign ``payload`` and return the portable envelope.

    The envelope repeats ``attestation_schema_version``/``algorithm``/``key_id`` so a consumer can
    reject an unsupported document before touching the signature; the verifier additionally
    requires those copies to agree with the signed copies (any disagreement is tampering).
    """
    if len(seed) != 32:
        raise AttestationError("Ed25519 signing seed must be exactly 32 bytes.")
    if payload.get("key_id") != key_id:
        raise AttestationError("Payload key_id does not match the signing key_id.")
    if payload.get("algorithm") != ATTESTATION_ALGORITHM:
        raise AttestationError("Payload algorithm does not match this implementation.")

    signed_payload = canonical_json_bytes(dict(payload))
    private_key = Ed25519PrivateKey.from_private_bytes(seed)
    signature = private_key.sign(signed_payload)
    public_b64 = public_key_b64_from_seed(seed)

    document = {
        "attestation_schema_version": payload["attestation_schema_version"],
        "algorithm": ATTESTATION_ALGORITHM,
        "signature_encoding": ATTESTATION_BINARY_ENCODING,
        "key_id": key_id,
        # Convenience only — never trusted on its own. The verifier requires an independently
        # supplied key and rejects a document whose embedded key disagrees with it.
        "public_key_b64": public_b64,
        "signed_payload_b64": b64encode(signed_payload),
        "signature": b64encode(signature),
        "payload": dict(payload),
    }
    # Self-check before handing the document back: never emit something we cannot verify.
    reparsed = parse_attestation_document(document)
    _verify_signature(reparsed, {key_id: b64decode_strict(public_b64, field_name="public_key_b64")})
    return document


# ── Parsed document ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ParsedAttestation:
    """A structurally validated attestation document with its exact signed bytes."""

    document: Mapping[str, Any]
    payload: Mapping[str, Any]
    signed_bytes: bytes
    signature: bytes
    key_id: str
    issuer: str
    attested_at: str
    algorithm: str
    schema_version: str
    embedded_public_key: bytes | None


def parse_attestation_document(raw: Mapping[str, Any] | bytes | str) -> ParsedAttestation:
    """Validate structure and return the parsed document, or raise :class:`AttestationError`."""
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = json.loads(bytes(raw).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AttestationError(f"Attestation is not valid UTF-8 JSON: {exc}") from exc
    elif isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AttestationError(f"Attestation is not valid JSON: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise AttestationError("Attestation document must be a JSON object.")

    schema_version = raw.get("attestation_schema_version")
    if schema_version != ATTESTATION_SCHEMA_VERSION:
        raise AttestationError(
            f"Unsupported attestation schema version {schema_version!r}; "
            f"this verifier implements {ATTESTATION_SCHEMA_VERSION!r}."
        )
    algorithm = raw.get("algorithm")
    if algorithm != ATTESTATION_ALGORITHM:
        raise AttestationError(
            f"Unsupported signature algorithm {algorithm!r}; only {ATTESTATION_ALGORITHM!r} is accepted."
        )
    encoding = raw.get("signature_encoding")
    if encoding != ATTESTATION_BINARY_ENCODING:
        raise AttestationError(
            f"Unsupported signature_encoding {encoding!r}; only {ATTESTATION_BINARY_ENCODING!r} is accepted."
        )
    key_id = raw.get("key_id")
    if not isinstance(key_id, str) or not _KEY_ID_RE.fullmatch(key_id):
        raise AttestationError("Attestation key_id is missing or malformed.")

    signed_bytes = b64decode_strict(raw.get("signed_payload_b64"), field_name="signed_payload_b64")
    signature = b64decode_strict(raw.get("signature"), field_name="signature")
    if len(signature) != 64:
        raise AttestationError(f"Ed25519 signature must be 64 bytes (got {len(signature)}).")

    payload = raw.get("payload")
    if not isinstance(payload, Mapping):
        raise AttestationError("Attestation payload must be a JSON object.")
    # The readable payload must be exactly the signed bytes; otherwise the readable copy could
    # claim one thing while the signature covers another.
    if canonical_json_bytes(dict(payload)) != signed_bytes:
        raise AttestationTamperedError(
            "Attestation payload does not match the signed payload bytes (tampered document)."
        )
    if payload.get("attestation_schema_version") != schema_version:
        raise AttestationTamperedError(
            "Envelope and signed payload disagree on attestation_schema_version."
        )
    if payload.get("algorithm") != algorithm:
        raise AttestationTamperedError("Envelope and signed payload disagree on algorithm.")
    if payload.get("key_id") != key_id:
        raise AttestationTamperedError("Envelope and signed payload disagree on key_id.")

    issuer = payload.get("issuer")
    if not isinstance(issuer, str) or not issuer.strip():
        raise AttestationError("Signed payload issuer is missing.")
    attested_at = payload.get("attested_at")
    parse_utc_timestamp(attested_at)

    embedded_raw = raw.get("public_key_b64")
    embedded = (
        b64decode_strict(embedded_raw, field_name="public_key_b64")
        if isinstance(embedded_raw, str) and embedded_raw
        else None
    )
    if embedded is not None and len(embedded) != 32:
        raise AttestationError("Embedded public key must be 32 raw Ed25519 bytes.")

    return ParsedAttestation(
        document=raw,
        payload=payload,
        signed_bytes=signed_bytes,
        signature=signature,
        key_id=key_id,
        issuer=issuer,
        attested_at=attested_at,
        algorithm=algorithm,
        schema_version=schema_version,
        embedded_public_key=embedded,
    )


def _verify_signature(parsed: ParsedAttestation, public_keys: Mapping[str, bytes]) -> None:
    key = public_keys.get(parsed.key_id)
    if key is None:
        raise AttestationError(f"UNTRUSTED_KEY: key_id {parsed.key_id!r} is not in the trusted key set.")
    if len(key) != 32:
        raise AttestationError("Trusted public key must be 32 raw Ed25519 bytes.")
    if parsed.embedded_public_key is not None and parsed.embedded_public_key != key:
        raise AttestationError(
            "KEY_MISMATCH: the attestation's embedded public key does not match the trusted key "
            f"for key_id {parsed.key_id!r}."
        )
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(parsed.signature, parsed.signed_bytes)
    except InvalidSignature as exc:
        raise AttestationError("SIGNATURE_INVALID: Ed25519 signature does not verify.") from exc


# ── Verification result ────────────────────────────────────────────────────


@dataclass
class VerificationResult:
    """Outcome of an attestation + package verification.

    ``status`` is a stable machine-readable token; ``exit_code`` is derived from it so the CLI and
    any embedding caller agree. ``ok`` is true only for ``status == "verified"``.
    """

    status: str
    messages: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "verified"

    @property
    def exit_code(self) -> int:
        return STATUS_EXIT_CODES.get(self.status, EXIT_USAGE)

    def summary(self) -> str:
        return f"[{self.status}] " + "; ".join(self.messages) if self.messages else f"[{self.status}]"


def _fail(status: str, message: str, **details: Any) -> VerificationResult:
    return VerificationResult(status=status, messages=[message], details=details)


# ── Package verification ───────────────────────────────────────────────────

_TRUSTED_KEY_ALGORITHMS = frozenset({ATTESTATION_ALGORITHM})


def load_trusted_keys(payload: Mapping[str, Any] | str | bytes) -> dict[str, bytes]:
    """Parse a trusted-key registry (or a bare Base64 key) into ``{key_id: raw_public_bytes}``.

    Accepted forms:

    * ``{"keys": [{"key_id": "...", "algorithm": "Ed25519", "public_key_b64": "..."}]}``
    * a bare Base64 string containing one 32-byte public key (treated as trusted for whatever
      ``key_id`` the attestation declares — the caller has pinned exactly one authority key).

    A registry entry with an unknown algorithm is rejected rather than skipped, so a registry
    cannot silently lose the key that is actually needed.
    """
    if isinstance(payload, (bytes, bytearray)):
        payload = bytes(payload).decode("utf-8", errors="strict")
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            raise AttestationError("Trusted key material is empty.")
        if text.startswith("{"):
            parsed = json.loads(text)
            return load_trusted_keys(parsed)
        return {"": decode_ed25519_public_key(text, field_name="trusted public key")}
    if not isinstance(payload, Mapping):
        raise AttestationError("Trusted key registry must be a JSON object.")

    entries = payload.get("keys")
    if not isinstance(entries, list) or not entries:
        raise AttestationError("Trusted key registry must contain a non-empty 'keys' array.")
    keys: dict[str, bytes] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise AttestationError(f"Trusted key entry {index} is not an object.")
        algorithm = entry.get("algorithm", ATTESTATION_ALGORITHM)
        if algorithm not in _TRUSTED_KEY_ALGORITHMS:
            raise AttestationError(f"Trusted key entry {index} uses unsupported algorithm {algorithm!r}.")
        key_id = entry.get("key_id")
        if not isinstance(key_id, str) or not _KEY_ID_RE.fullmatch(key_id):
            raise AttestationError(f"Trusted key entry {index} has a malformed key_id.")
        if key_id in keys:
            raise AttestationError(f"Trusted key registry declares key_id {key_id!r} twice.")
        keys[key_id] = decode_ed25519_public_key(
            entry.get("public_key_b64"), field_name=f"trusted key {key_id!r}"
        )
    return keys


def _normalize_trusted_keys(
    trusted_keys: Mapping[str, Any] | str | bytes,
) -> dict[str, bytes]:
    """Accept either ``{key_id: raw_public_bytes}`` or a registry document ``{"keys": [...]}``.

    Both spellings are documented inputs, so a caller passing the parsed registry object rather
    than its JSON text must not accidentally end up with an empty trust set (which would make an
    authentic delivery report ``untrusted_key``).
    """
    if isinstance(trusted_keys, Mapping):
        entries = trusted_keys.get("keys")
        if isinstance(entries, list):
            return load_trusted_keys(trusted_keys)
        return {
            str(key_id): bytes(value)
            for key_id, value in trusted_keys.items()
            if isinstance(value, (bytes, bytearray))
        }
    return load_trusted_keys(trusted_keys)


def _select_trusted_key(keys: Mapping[str, bytes], key_id: str) -> tuple[str, bytes]:
    """Resolve the trusted key for ``key_id``; a single bare key is trusted for any key_id."""
    if key_id in keys:
        return key_id, keys[key_id]
    if "" in keys:
        # Caller pinned exactly one public key and did not care which key_id it belongs to.
        return key_id, keys[""]
    raise AttestationError(f"UNTRUSTED_KEY: key_id {key_id!r} is not present in the trusted key set.")


def verify_delivery_attestation(
    *,
    attestation: Mapping[str, Any] | bytes | str,
    trusted_keys: Mapping[str, bytes] | str | bytes | None,
    package_zip: bytes | str | Path | IO[bytes] | None = None,
    max_members: int = DEFAULT_MAX_MEMBERS,
    max_member_bytes: int = DEFAULT_MAX_MEMBER_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> VerificationResult:
    """Verify an attestation's signature, then (optionally) the package it describes.

    Order matters and is part of the contract:

    1. structure and supported schema/algorithm (reject → ``unsupported_attestation``)
    2. trusted key identity (reject → ``untrusted_key``)
    3. signature authenticity over the exact signed bytes (reject → ``signature_invalid``)
    4. archive safety: corruption, duplicates, unsafe paths, limits (reject → ``malformed_package``)
    5. the archive must carry its own attestation member (reject → ``attestation_member_missing``)
    6. member inventory: missing / unexpected / digest / size (each with its own status)
    7. the embedded attestation must be the verified attestation, field for field
       (reject → ``payload_tampered``)

    A package is never reported as verified on the strength of the signature alone: the signature
    only proves the inventory is authentic, and the inventory is what must match the bytes.

    ``package_zip`` accepts a filesystem path, a seekable binary file object or raw bytes. Passing
    a path or a stream is strongly preferred: the archive is then read in bounded chunks instead of
    being loaded into memory. ``None`` means *signature-only* verification — a mode that is
    reported as ``package_verified: False`` and never described as package verification.
    """
    try:
        parsed = parse_attestation_document(attestation)
    except AttestationTamperedError as exc:
        return _fail("payload_tampered", str(exc))
    except AttestationError as exc:
        return _fail("unsupported_attestation", str(exc))

    if trusted_keys is None:
        return _fail(
            "untrusted_key",
            "No trusted public key was supplied. An attestation is never trusted on the strength "
            "of the public key it carries.",
        )
    try:
        registry = _normalize_trusted_keys(trusted_keys)
        resolved_key_id, key = _select_trusted_key(registry, parsed.key_id)
    except (AttestationError, json.JSONDecodeError) as exc:
        return _fail("untrusted_key", f"Trusted key material is unusable: {exc}")

    # Re-check the embedded-key agreement explicitly so ``key_mismatch`` is distinguishable from
    # a plain bad signature (different remediation for an operator).
    if parsed.embedded_public_key is not None and parsed.embedded_public_key != key:
        return _fail(
            "key_mismatch",
            f"The attestation's embedded public key does not match the trusted key for "
            f"key_id {resolved_key_id!r}.",
        )
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(parsed.signature, parsed.signed_bytes)
    except InvalidSignature:
        return _fail(
            "signature_invalid",
            f"Ed25519 signature does not verify against trusted key {parsed.key_id!r}.",
        )

    details: dict[str, Any] = {
        "key_id": parsed.key_id,
        "issuer": parsed.issuer,
        "attested_at": parsed.attested_at,
        "attestation_schema_version": parsed.schema_version,
        "algorithm": parsed.algorithm,
    }

    expected_members = _extract_expected_members(parsed.payload)
    if isinstance(expected_members, VerificationResult):
        return expected_members
    member_list, manifest_sha256, attestation_path = expected_members

    details["delivery_ref"] = (parsed.payload.get("delivery") or {}).get("delivery_ref")
    details["revision_number"] = (parsed.payload.get("delivery") or {}).get("revision_number")
    details["manifest_sha256"] = manifest_sha256
    details["expected_member_count"] = len(member_list)

    if package_zip is None:
        # Signature-only verification. Explicitly *not* a package verification: no archive was
        # supplied, so no member, digest, size or embedded attestation was checked.
        return VerificationResult(
            status="verified",
            messages=[
                "Attestation signature is authentic for the supplied trusted key.",
                (
                    "SIGNATURE ONLY: no package archive was supplied, so archive contents "
                    "(members, digests, sizes and the embedded attestation) were NOT verified."
                ),
            ],
            details={
                **details,
                "package_verified": False,
                "signature_only": True,
                "attestation_member_present": None,
            },
        )

    return _verify_package_members(
        package_zip=package_zip,
        parsed=parsed,
        member_list=member_list,
        manifest_sha256=manifest_sha256,
        attestation_path=attestation_path,
        details=details,
        max_members=max_members,
        max_member_bytes=max_member_bytes,
        max_total_bytes=max_total_bytes,
    )


def _extract_expected_members(
    payload: Mapping[str, Any],
) -> tuple[list[SignedMember], str, str] | VerificationResult:
    """Validate the signed inventory shape and return it, or a failure result."""
    package = payload.get("package")
    manifest = payload.get("manifest")
    if not isinstance(package, Mapping) or not isinstance(manifest, Mapping):
        return _fail("unsupported_attestation", "Signed payload is missing 'package'/'manifest'.")

    attestation_path = package.get("attestation_path")
    if attestation_path != ATTESTATION_ARCHIVE_PATH:
        return _fail(
            "unsupported_attestation",
            f"Unexpected attestation_path {attestation_path!r} in signed payload.",
        )
    manifest_sha256 = manifest.get("sha256")
    if not isinstance(manifest_sha256, str) or not _SHA256_HEX_RE.fullmatch(manifest_sha256):
        return _fail("unsupported_attestation", "Signed manifest digest is missing or malformed.")
    if manifest.get("archive_path") != MANIFEST_ARCHIVE_PATH:
        return _fail(
            "unsupported_attestation",
            f"Unexpected manifest archive_path {manifest.get('archive_path')!r}.",
        )

    raw_members = package.get("members")
    if not isinstance(raw_members, list) or not raw_members:
        return _fail("unsupported_attestation", "Signed payload carries no member inventory.")
    if package.get("member_count") != len(raw_members):
        return _fail(
            "unsupported_attestation",
            "Signed member_count does not match the number of signed members.",
        )

    members: list[SignedMember] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_members):
        if not isinstance(raw, Mapping):
            return _fail("unsupported_attestation", f"Member {index} is not an object.")
        path = raw.get("path")
        digest = raw.get("sha256")
        size = raw.get("size_bytes")
        role = raw.get("role")
        if not isinstance(path, str) or not is_safe_archive_path(path):
            return _fail("unsupported_attestation", f"Member {index} has an unsafe path {path!r}.")
        if path in seen:
            return _fail("unsupported_attestation", f"Member {index} repeats path {path!r}.")
        seen.add(path)
        if path == attestation_path:
            return _fail("unsupported_attestation", "Attestation member is signed into its own inventory.")
        if not isinstance(digest, str) or not _SHA256_HEX_RE.fullmatch(digest):
            return _fail("unsupported_attestation", f"Member {path!r} has a malformed digest.")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return _fail("unsupported_attestation", f"Member {path!r} has a malformed size.")
        if role not in _VALID_MEMBER_ROLES:
            return _fail("unsupported_attestation", f"Member {path!r} has an unknown role {role!r}.")
        members.append(SignedMember(path=path, sha256=digest, size_bytes=size, role=role))
    return members, manifest_sha256, attestation_path


def _stream_member_digest(
    stream: IO[bytes],
    *,
    label: str,
    max_member_bytes: int,
    max_total_bytes: int,
    already_read: int = 0,
) -> tuple[str, int, int]:
    """Hash one member in bounded chunks, enforcing limits as the bytes arrive.

    Returns ``(sha256_hex, bytes_read, crc32)``. Reading stops with :class:`BoundedReadError` the
    moment either limit is exceeded, so a member that decompresses far beyond its declared size
    cannot be inflated into memory: the guard is on the bytes actually produced, not on the
    numbers the archive claims. The CRC-32 accumulated here is what replaces
    ``ZipFile.testzip()``, which would have decompressed the whole archive a second time.
    """
    digest = hashlib.sha256()
    crc = 0
    total = 0
    while True:
        chunk = stream.read(READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_member_bytes:
            raise BoundedReadError(
                f"Member {label!r} streamed more than the per-member limit of "
                f"{max_member_bytes} bytes."
            )
        if already_read + total > max_total_bytes:
            raise BoundedReadError(
                f"Archive streamed more than the total uncompressed limit of "
                f"{max_total_bytes} bytes at member {label!r}."
            )
        digest.update(chunk)
        crc = zlib.crc32(chunk, crc)
    return digest.hexdigest(), total, crc & 0xFFFFFFFF


def _read_member_bytes_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    max_bytes: int,
) -> bytes:
    """Read one (small) member with a hard byte cap, in the same bounded chunks."""
    chunks: list[bytes] = []
    total = 0
    with zf.open(info) as stream:
        while True:
            chunk = stream.read(READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise BoundedReadError(
                    f"Member {info.filename!r} is larger than the {max_bytes}-byte limit for "
                    "that member."
                )
            chunks.append(chunk)
    return b"".join(chunks)


def _document_field_differences(
    left: Mapping[str, Any], right: Mapping[str, Any]
) -> list[str]:
    """Top-level fields whose values differ between two attestation documents.

    Comparison is on the canonical serialization of each value, so it is insensitive to key order
    and whitespace but sensitive to every value — including fields nobody currently reads, such as
    an attacker-added ``note``. Used only to explain a failure; the decision itself is made by
    comparing the complete canonical documents.
    """
    differing: list[str] = []
    for key in sorted(set(left) | set(right)):
        if key not in left or key not in right:
            differing.append(key)
            continue
        try:
            if canonical_json_bytes(left[key]) != canonical_json_bytes(right[key]):
                differing.append(key)
        except AttestationError:
            differing.append(key)
    return differing


def _verify_package_members(
    *,
    package_zip: bytes | str | Path | IO[bytes],
    parsed: ParsedAttestation,
    member_list: Sequence[SignedMember],
    manifest_sha256: str,
    attestation_path: str,
    details: dict[str, Any],
    max_members: int,
    max_member_bytes: int,
    max_total_bytes: int,
) -> VerificationResult:
    """Verify the archive against the signed inventory, streaming it in bounded chunks.

    Memory behaviour is part of the contract:

    * the archive is never read into memory as a whole — a path or a seekable stream is handed
      straight to ``zipfile``;
    * every member is hashed in :data:`READ_CHUNK_BYTES` chunks, so peak extra memory is one
      chunk no matter how large the package is;
    * decompressed-byte limits are enforced while the bytes arrive, not just from the sizes the
      central directory declares;
    * there is exactly **one** decompression per signed member — the CRC-32 recorded in the archive
      is checked against the CRC computed during hashing, replacing ``ZipFile.testzip()`` (which
      would have inflated the entire archive first and then every member again). The embedded
      attestation is the one extra, separately bounded read (:data:`MAX_ATTESTATION_MEMBER_BYTES`),
      and a caller that bootstrapped the document *from* the archive will therefore have read that
      member twice: once to obtain it, once here to prove the archive's copy is the verified one.
    """
    source: Any = (
        io.BytesIO(bytes(package_zip))
        if isinstance(package_zip, (bytes, bytearray))
        else package_zip
    )
    try:
        zf = zipfile.ZipFile(source)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        return _fail("malformed_package", f"Delivery archive cannot be opened: {exc}", **details)

    with zf:
        infos = zf.infolist()
        if len(infos) > max_members:
            return _fail(
                "malformed_package",
                f"Archive declares {len(infos)} entries, above the safety limit of {max_members}.",
                **details,
            )
        names: list[str] = []
        by_name: dict[str, zipfile.ZipInfo] = {}
        total_declared = 0
        for info in infos:
            if info.is_dir():
                return _fail(
                    "malformed_package",
                    f"Archive contains a directory entry {info.filename!r}; deliveries are flat.",
                    **details,
                )
            if not is_safe_archive_path(info.filename):
                return _fail(
                    "malformed_package",
                    f"Archive contains an unsafe entry path {info.filename!r}.",
                    **details,
                )
            if _is_symlink_member(info):
                return _fail(
                    "malformed_package",
                    f"Archive contains a symbolic link entry {info.filename!r}.",
                    **details,
                )
            if info.flag_bits & 0x1:
                return _fail(
                    "malformed_package",
                    f"Archive contains an encrypted entry {info.filename!r}.",
                    **details,
                )
            if info.file_size > max_member_bytes:
                return _fail(
                    "malformed_package",
                    f"Entry {info.filename!r} declares {info.file_size} bytes, above the "
                    f"per-member limit of {max_member_bytes}.",
                    **details,
                )
            total_declared += info.file_size
            if total_declared > max_total_bytes:
                return _fail(
                    "malformed_package",
                    f"Archive declares more than the total uncompressed limit of {max_total_bytes} bytes.",
                    **details,
                )
            names.append(info.filename)
            by_name[info.filename] = info

        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            return _fail(
                "malformed_package",
                f"Archive contains duplicate entry names: {', '.join(duplicates)}.",
                **details,
            )

        present = set(names)
        # A signed package must carry its own evidence. A valid *detached* attestation does not
        # make an archive without the embedded member a verified package: the client would be
        # holding an archive that cannot be checked on its own, and a stripped member is exactly
        # what an attacker removes first.
        if attestation_path not in present:
            return _fail(
                "attestation_member_missing",
                f"The archive does not contain its own attestation member {attestation_path!r}. "
                "A detached attestation cannot substitute for it, so the package is not verified.",
                **details,
            )

        expected = {member.path: member for member in member_list}
        missing = sorted(path for path in expected if path not in present)
        if missing:
            return _fail(
                "missing_member",
                f"Signed inventory lists {len(missing)} member(s) that are absent from the archive: "
                + ", ".join(missing[:5])
                + ("…" if len(missing) > 5 else ""),
                missing=missing,
                **details,
            )

        unexpected = sorted(present - set(expected) - {attestation_path})
        if unexpected:
            return _fail(
                "unexpected_member",
                f"Archive contains {len(unexpected)} member(s) that are not in the signed inventory: "
                + ", ".join(unexpected[:5])
                + ("…" if len(unexpected) > 5 else ""),
                unexpected=unexpected,
                **details,
            )

        # Every member is hashed from the bytes actually delivered, streamed and bounded, not from
        # any declared value.
        verified_total = 0
        for member in member_list:
            info = by_name[member.path]
            try:
                with zf.open(info) as stream:
                    actual, size, crc = _stream_member_digest(
                        stream,
                        label=member.path,
                        max_member_bytes=max_member_bytes,
                        max_total_bytes=max_total_bytes,
                        already_read=verified_total,
                    )
            except BoundedReadError as exc:
                return _fail("malformed_package", str(exc), **details)
            except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, ValueError) as exc:
                return _fail(
                    "malformed_package",
                    f"Archive member {member.path!r} could not be read: {exc}",
                    **details,
                )
            if crc != (info.CRC & 0xFFFFFFFF):
                return _fail(
                    "malformed_package",
                    f"Archive member {member.path!r} failed its CRC-32 integrity check.",
                    **details,
                )
            verified_total += size
            if size != member.size_bytes:
                return _fail(
                    "member_mismatch",
                    f"Member {member.path!r} is {size} bytes; the signed size is {member.size_bytes}.",
                    member=member.path,
                    **details,
                )
            if actual != member.sha256:
                status = "manifest_mismatch" if member.role == MEMBER_ROLE_MANIFEST else "member_mismatch"
                return _fail(
                    status,
                    f"Member {member.path!r} hashes to {actual[:16]}… but the signed digest is "
                    f"{member.sha256[:16]}….",
                    member=member.path,
                    expected_sha256=member.sha256,
                    actual_sha256=actual,
                    **details,
                )
            if member.role == MEMBER_ROLE_MANIFEST and actual != manifest_sha256:
                return _fail(
                    "manifest_mismatch",
                    "Delivered manifest does not match the manifest digest bound in the signed payload.",
                    **details,
                )

        try:
            embedded_raw = _read_member_bytes_bounded(
                zf, by_name[attestation_path], max_bytes=MAX_ATTESTATION_MEMBER_BYTES
            )
        except BoundedReadError as exc:
            return _fail("malformed_package", str(exc), **details)
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, ValueError) as exc:
            return _fail(
                "malformed_package",
                f"The embedded attestation member could not be read: {exc}",
                **details,
            )

    # Deliberately *without* ``package_verified``: these details are attached to failures below,
    # and a failed result must never carry a field that reads as "the archive was verified".
    result_details = {
        **details,
        "verified_member_count": len(member_list),
        "attestation_member_present": True,
        "package_members": sorted(present),
    }

    try:
        embedded_document = json.loads(embedded_raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return _fail(
            "unsupported_attestation",
            f"The attestation embedded in the archive is unusable: {exc}",
            **result_details,
        )
    if not isinstance(embedded_document, Mapping):
        return _fail(
            "unsupported_attestation",
            "The attestation embedded in the archive is not a JSON object.",
            **result_details,
        )

    # The whole document must match, not just the signed payload bytes: the signature, key id,
    # embedded public key, schema/algorithm/encoding and any other serialized field are all part
    # of the document a client is asked to trust. Comparing the canonical form rejects every one
    # of those alterations while tolerating whitespace-only reformatting, which carries no
    # information.
    try:
        embedded_canonical = canonical_json_bytes(dict(embedded_document))
        detached_canonical = canonical_json_bytes(dict(parsed.document))
    except AttestationError as exc:
        return _fail(
            "unsupported_attestation",
            f"The attestation embedded in the archive is unusable: {exc}",
            **result_details,
        )
    if embedded_canonical != detached_canonical:
        differing = _document_field_differences(embedded_document, parsed.document)
        return _fail(
            "payload_tampered",
            "The attestation embedded in the archive is not the attestation that was verified"
            + (
                f"; differing field(s): {', '.join(sorted(differing)[:5])}."
                if differing
                else " (the documents differ in serialized form)."
            ),
            differing_fields=sorted(differing),
            **result_details,
        )

    return VerificationResult(
        status="verified",
        messages=[
            f"Signature is authentic (Ed25519, key_id {parsed.key_id!r}, issuer {parsed.issuer!r}).",
            f"All {len(member_list)} signed members are present with matching SHA-256 and size.",
            "No unexpected, duplicate, unsafe or corrupt archive members.",
            (
                "The attestation embedded in the archive is identical, field for field, to the "
                "verified attestation."
            ),
        ],
        details={
            **result_details,
            "package_verified": True,
            "signature_only": False,
            "embedded_attestation_matches": True,
        },
    )


def verification_result_to_dict(result: VerificationResult) -> dict[str, Any]:
    """Stable JSON projection used by the API and by ``--json`` CLI output."""
    return {
        "status": result.status,
        "verified": result.ok,
        "exit_code": result.exit_code,
        "messages": list(result.messages),
        "details": result.details,
    }


__all__ = [
    "ATTESTATION_ALGORITHM",
    "ATTESTATION_ARCHIVE_PATH",
    "ATTESTATION_SCHEMA_VERSION",
    "DEFAULT_MAX_MEMBERS",
    "DEFAULT_MAX_MEMBER_BYTES",
    "DEFAULT_MAX_TOTAL_BYTES",
    "EXIT_MALFORMED_PACKAGE",
    "EXIT_MEMBER_MISMATCH",
    "EXIT_MISSING_MEMBER",
    "EXIT_OK",
    "EXIT_SIGNATURE_INVALID",
    "EXIT_UNEXPECTED_MEMBER",
    "EXIT_UNSUPPORTED_ATTESTATION",
    "EXIT_UNTRUSTED_KEY",
    "EXIT_USAGE",
    "MANIFEST_ARCHIVE_PATH",
    "MAX_ATTESTATION_MEMBER_BYTES",
    "MEMBER_ROLE_DELIVERABLE",
    "MEMBER_ROLE_MANIFEST",
    "MEMBER_ROLE_SUMMARY",
    "MEMBER_ROLE_SUPPORTING",
    "READ_CHUNK_BYTES",
    "STATUS_EXIT_CODES",
    "SUMMARY_ARCHIVE_PATH",
    "AttestationError",
    "AttestationTamperedError",
    "BoundedReadError",
    "ParsedAttestation",
    "SignedMember",
    "VerificationResult",
    "b64decode_strict",
    "b64encode",
    "build_attestation_document",
    "build_attestation_payload",
    "build_member_inventory",
    "canonical_json_bytes",
    "decode_ed25519_public_key",
    "decode_ed25519_seed",
    "is_safe_archive_path",
    "load_trusted_keys",
    "parse_attestation_document",
    "parse_utc_timestamp",
    "public_key_b64_from_pem",
    "public_key_b64_from_seed",
    "utc_timestamp",
    "verification_result_to_dict",
    "verify_delivery_attestation",
]
