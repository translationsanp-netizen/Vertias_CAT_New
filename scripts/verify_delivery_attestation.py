#!/usr/bin/env python3
"""Phase 16 — verify a signed TMU VeritasCAT delivery package offline.

This tool is meant to be run by the **recipient**, on their own machine, with no access to the
issuing workspace: no database, no API server, no session, no tenant credentials. It needs the
Python standard library, the ``cryptography`` package, and three files:

    <delivery>.zip            the package exactly as it was received
    <attestation>.json        the detached attestation (or the copy embedded in the ZIP)
    <authority>.pub | .json   the trusted public key, obtained out of band

Usage
-----
    python scripts/verify_delivery_attestation.py delivery.zip \\
        --attestation delivery_attestation.json \\
        --trusted-key tmu-delivery-authority-1.pub

    # signature only (no archive inspection)
    python scripts/verify_delivery_attestation.py --attestation att.json \\
        --trusted-key registry.json --json

    # use the copy embedded in the ZIP at delivery_attestation.json
    python scripts/verify_delivery_attestation.py delivery.zip \\
        --trusted-key tmu-delivery-authority-1.pub

Trust model
-----------
The attestation carries a public key. **That key is not evidence.** Anyone who can rewrite the ZIP
can also mint a fresh key pair and sign a fresh document with it. The only thing that establishes
*who* signed is the ``--trusted-key`` file you supply from a channel you already trust (a published
fingerprint, a signed email, a contract annex, a printed handover receipt). Supplying a bare Base64
key pins one authority key regardless of the ``key_id`` it claims; supplying a JSON registry
(``{"keys": [{"key_id": ..., "algorithm": "Ed25519", "public_key_b64": ...}]}``) pins a specific
set of key ids, which is what you want to keep working across a key rotation.

Exit codes
----------
    0  verified
    1  usage / I/O error (bad arguments, unreadable file)
    2  signature invalid, key mismatch, or the embedded attestation is not the verified one
    3  untrusted key (key id not in the trusted set, or no trusted key supplied)
    4  manifest fingerprint mismatch
    5  member digest or size mismatch
    6  a signed member is missing from the archive, or the archive carries no embedded attestation
    7  the archive contains a member the attestation does not list
    8  malformed / unsupported attestation
    9  malformed, unsafe or oversized package archive

A non-zero exit code is never downgraded to a warning: the tool prints why it failed and stops.

Memory
------
The archive is never loaded into memory. It is opened by ``zipfile`` from its path, and every
member is hashed in 1 MiB chunks while the decompressed-byte limits are enforced on the bytes
actually produced. A 2 GiB delivery verifies in a few MiB of working memory, and a hostile
archive is stopped mid-stream instead of after the fact.

"Single pass" means **one decompression per member**: no member is inflated twice to hash it, and
the CRC-32 check rides along with the hashing instead of a separate ``testzip()`` sweep. It does
not mean the archive is opened once. Concretely, on a four-member delivery:

  * ``--attestation <file>`` (the recommended workflow): the ZIP is opened **once**; each signed
    member is decompressed once, and the embedded attestation is decompressed once — to compare it
    against the detached copy you supplied (five member reads in total).
  * ``--attestation`` omitted (bootstrap from the embedded copy): the ZIP is opened **twice** —
    once to read ``delivery_attestation.json`` as the document to verify, and once for the member
    pass — so the attestation member is decompressed twice while each signed member is still
    decompressed once (six member reads in total). The bootstrap read is bounded by the same 8 MiB
    cap and 1 MiB chunks; it cannot be dropped without also dropping the independent read that
    checks the archive's copy against the verified document, which is the comparison that catches a
    rewritten embedded envelope.

The archive must carry its own attestation member: supplying a valid detached attestation does
not turn an archive that lost ``delivery_attestation.json`` into a verified package. Signature-only
mode (``--attestation`` with no archive) remains available, and reports ``package_verified: false``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# The verifier reuses the *same* domain module the signer uses, so the two can never disagree
# about what "verified" means. That module imports only the standard library and ``cryptography``;
# nothing from FastAPI, SQLAlchemy, the settings object or the artifact store is reachable here.
_REPO_ROOT = Path(__file__).resolve().parents[1]
_BACKEND = _REPO_ROOT / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from app.domain.delivery_attestation import (
    ATTESTATION_ARCHIVE_PATH,
    DEFAULT_MAX_MEMBER_BYTES,
    DEFAULT_MAX_MEMBERS,
    DEFAULT_MAX_TOTAL_BYTES,
    EXIT_OK,
    EXIT_USAGE,
    READ_CHUNK_BYTES,
    AttestationError,
    VerificationResult,
    verification_result_to_dict,
    verify_delivery_attestation,
)

_LABELS = {
    "verified": "VERIFIED",
    "signature_invalid": "SIGNATURE INVALID",
    "payload_tampered": "ATTESTATION TAMPERED",
    "key_mismatch": "KEY MISMATCH",
    "untrusted_key": "UNTRUSTED KEY",
    "manifest_mismatch": "MANIFEST FINGERPRINT MISMATCH",
    "member_mismatch": "MEMBER DIGEST/SIZE MISMATCH",
    "missing_member": "MISSING MEMBER",
    "attestation_member_missing": "ATTESTATION MEMBER MISSING",
    "unexpected_member": "UNEXPECTED MEMBER",
    "unsupported_attestation": "UNSUPPORTED ATTESTATION",
    "malformed_attestation": "MALFORMED ATTESTATION",
    "malformed_package": "MALFORMED PACKAGE",
}


#: Attestation documents, registries and pinned keys are kilobytes. A cap keeps a mistyped path
#: (a database dump, a video) from being pulled into memory, and bounds hostile input.
_MAX_METADATA_BYTES = 8 * 1024 * 1024


def _read_small_file(path: Path, what: str, *, max_bytes: int = _MAX_METADATA_BYTES) -> bytes:
    """Read a small metadata file (attestation, registry, pinned key), with a hard size cap.

    Deliberately **not** used for the package archive: that is streamed by the verifier, never
    loaded whole.
    """
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise SystemExit(_usage_error(f"Cannot read {what} at '{path}': {exc}")) from exc
    if size > max_bytes:
        raise SystemExit(
            _usage_error(
                f"{what.capitalize()} at '{path}' is {size} bytes, above the {max_bytes}-byte "
                "limit for that file."
            )
        )
    try:
        return path.read_bytes()
    except OSError as exc:
        raise SystemExit(_usage_error(f"Cannot read {what} at '{path}': {exc}")) from exc


def _check_archive_readable(path: Path) -> None:
    """Confirm the archive can be opened, without reading its contents into memory."""
    if not path.is_file():
        raise SystemExit(_usage_error(f"The package archive at '{path}' is not a readable file."))
    try:
        with path.open("rb") as probe:
            probe.read(4)  # the local-file-header signature is enough to prove readability
    except OSError as exc:
        raise SystemExit(_usage_error(f"Cannot open the package archive at '{path}': {exc}"))


def _usage_error(message: str) -> int:
    print(f"ERROR: {message}", file=sys.stderr)
    return EXIT_USAGE


def _extract_embedded_attestation(zip_path: Path) -> bytes:
    """Read the attestation member out of the ZIP without trusting anything else in it.

    This is the *bootstrap* read used when ``--attestation`` is omitted: without a detached copy
    there is nothing to verify a signature over until the member has been read. The verifier later
    re-reads the same member from the archive so the copy inside the archive is checked against the
    document that was verified — that second, independent read is the whole point of the
    whole-document comparison, so this one is not "the same read twice" (see the module's Memory
    section for the exact per-mode read counts).

    The read is bounded: the declared size is capped up front and the produced bytes are capped
    while they arrive, so a hostile archive cannot inflate this "small" member into memory.
    """
    import zipfile

    try:
        with zipfile.ZipFile(zip_path) as archive:
            try:
                info = archive.getinfo(ATTESTATION_ARCHIVE_PATH)
            except KeyError:
                raise SystemExit(
                    _usage_error(
                        f"The archive contains no '{ATTESTATION_ARCHIVE_PATH}'. This package "
                        "predates signed delivery, or the attestation file was stripped. Re-supply "
                        "it with --attestation."
                    )
                ) from None
            if info.file_size > _MAX_METADATA_BYTES:
                raise SystemExit(
                    _usage_error(
                        f"The embedded attestation is {info.file_size} bytes, above the "
                        f"{_MAX_METADATA_BYTES}-byte limit."
                    )
                )
            payload = bytearray()
            with archive.open(info) as stream:
                while chunk := stream.read(READ_CHUNK_BYTES):
                    payload.extend(chunk)
                    if len(payload) > _MAX_METADATA_BYTES:
                        raise SystemExit(
                            _usage_error(
                                "The embedded attestation member is larger than the "
                                f"{_MAX_METADATA_BYTES}-byte limit."
                            )
                        )
            return bytes(payload)
    except (OSError, zipfile.BadZipFile) as exc:
        raise SystemExit(_usage_error(f"Cannot read the archive at '{zip_path}': {exc}")) from exc


def _print_human(result: VerificationResult, *, package_supplied: bool) -> None:
    label = _LABELS.get(result.status, result.status.upper())
    print(f"Result: {label}")
    for message in result.messages:
        print(f"  - {message}")

    details = result.details or {}
    interesting = (
        "issuer",
        "key_id",
        "attested_at",
        "attestation_schema_version",
        "algorithm",
        "delivery_ref",
        "revision_number",
        "manifest_sha256",
        "expected_member_count",
        "verified_member_count",
    )
    printed: list[str] = []
    for name in interesting:
        if details.get(name) is not None:
            printed.append(f"  {name}: {details[name]}")
    if printed:
        print("Details:")
        print("\n".join(printed))

    if result.ok and not package_supplied:
        print(
            "NOTE: only the signature was checked. No archive was supplied, so the delivery "
            "contents were NOT verified."
        )
    if result.ok:
        print(
            "Reminder: this result is trustworthy only because you supplied the trusted key "
            "yourself. A key that arrived with the package proves nothing."
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="verify_delivery_attestation.py",
        description=(
            "Verify a signed TMU VeritasCAT delivery package without the issuing workspace: "
            "Ed25519 signature, trusted key identity, manifest fingerprint and every archive "
            "member's SHA-256 and size."
        ),
        epilog="Exit codes: 0 verified, 1 usage, 2 signature invalid, 3 untrusted key, "
        "4 manifest mismatch, 5 member mismatch, 6 missing member / missing embedded attestation, "
        "7 unexpected member, 8 unsupported attestation, 9 malformed package.",
    )
    parser.add_argument(
        "package",
        nargs="?",
        type=Path,
        help=(
            "delivery ZIP to inspect; streamed from disk, never loaded whole "
            "(omit to check the signature only)"
        ),
    )
    parser.add_argument(
        "--attestation",
        type=Path,
        help=f"attestation JSON; defaults to '{ATTESTATION_ARCHIVE_PATH}' inside the package",
    )
    parser.add_argument(
        "--trusted-key",
        type=Path,
        required=True,
        help="pinned public key: bare Base64 key file, or a JSON registry with a 'keys' array",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="emit a machine-readable result object instead of prose",
    )
    parser.add_argument(
        "--max-members",
        type=int,
        default=DEFAULT_MAX_MEMBERS,
        help=f"archive safety limit on member count (default {DEFAULT_MAX_MEMBERS})",
    )
    parser.add_argument(
        "--max-member-bytes",
        type=int,
        default=DEFAULT_MAX_MEMBER_BYTES,
        help=f"archive safety limit per member (default {DEFAULT_MAX_MEMBER_BYTES})",
    )
    parser.add_argument(
        "--max-total-bytes",
        type=int,
        default=DEFAULT_MAX_TOTAL_BYTES,
        help=f"archive safety limit in total (default {DEFAULT_MAX_TOTAL_BYTES})",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.package is None and args.attestation is None:
        parser.print_usage(sys.stderr)
        return _usage_error(
            "Supply a package ZIP, an --attestation file, or both. Without a package only the "
            "signature can be checked."
        )
    for name in ("max_members", "max_member_bytes", "max_total_bytes"):
        if getattr(args, name) <= 0:
            return _usage_error(f"--{name.replace('_', '-')} must be a positive integer.")

    # The archive is handed to the verifier as a *path*: it is opened and streamed member by
    # member, never read into memory as a whole, so verification memory does not scale with
    # package size.
    if args.package is not None:
        _check_archive_readable(args.package)

    if args.attestation is not None:
        attestation_bytes = _read_small_file(args.attestation, "the attestation")
    elif args.package is not None:
        attestation_bytes = _extract_embedded_attestation(args.package)
    else:  # pragma: no cover - guarded above
        return _usage_error("No attestation available.")

    trusted_payload = _read_small_file(args.trusted_key, "the trusted key")

    try:
        result = verify_delivery_attestation(
            attestation=attestation_bytes,
            trusted_keys=trusted_payload,
            package_zip=args.package,
            max_members=args.max_members,
            max_member_bytes=args.max_member_bytes,
            max_total_bytes=args.max_total_bytes,
        )
    except AttestationError as exc:
        # A hard parse failure is an unsupported attestation, not a crash.
        result = VerificationResult(status="unsupported_attestation", messages=[str(exc)])
    except Exception as exc:  # noqa: BLE001 - never leak a traceback as the verdict
        print(f"ERROR: verification could not run: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if args.as_json:
        payload: dict[str, Any] = verification_result_to_dict(result)
        payload["package_supplied"] = args.package is not None
        payload["package_verified"] = bool(result.ok and args.package is not None)
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        _print_human(result, package_supplied=args.package is not None)

    return EXIT_OK if result.ok else result.exit_code


if __name__ == "__main__":
    sys.exit(main())
