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
    2  signature invalid, or key mismatch between the document and the trusted key
    3  untrusted key (key id not in the trusted set, or no trusted key supplied)
    4  manifest fingerprint mismatch
    5  member digest or size mismatch
    6  a signed member is missing from the archive
    7  the archive contains a member the attestation does not list
    8  malformed / unsupported attestation
    9  malformed or unsafe package archive

A non-zero exit code is never downgraded to a warning: the tool prints why it failed and stops.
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
    "unexpected_member": "UNEXPECTED MEMBER",
    "unsupported_attestation": "UNSUPPORTED ATTESTATION",
    "malformed_attestation": "MALFORMED ATTESTATION",
    "malformed_package": "MALFORMED PACKAGE",
}


def _read_bytes(path: Path, what: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise SystemExit(_usage_error(f"Cannot read {what} at '{path}': {exc}"))


def _usage_error(message: str) -> int:
    print(f"ERROR: {message}", file=sys.stderr)
    return EXIT_USAGE


def _extract_embedded_attestation(zip_path: Path) -> bytes:
    """Read the attestation member out of the ZIP without trusting anything else in it."""
    import zipfile

    try:
        with zipfile.ZipFile(zip_path) as archive:
            return archive.read(ATTESTATION_ARCHIVE_PATH)
    except KeyError:
        raise SystemExit(
            _usage_error(
                f"The archive contains no '{ATTESTATION_ARCHIVE_PATH}'. This package predates "
                "signed delivery, or the attestation file was stripped. Re-supply it with "
                "--attestation."
            )
        ) from None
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
        "4 manifest mismatch, 5 member mismatch, 6 missing member, 7 unexpected member, "
        "8 unsupported attestation, 9 malformed package.",
    )
    parser.add_argument(
        "package",
        nargs="?",
        type=Path,
        help="delivery ZIP to inspect (omit to check the signature only)",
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

    package_bytes: bytes | None = None
    if args.package is not None:
        package_bytes = _read_bytes(args.package, "the package archive")

    if args.attestation is not None:
        attestation_bytes = _read_bytes(args.attestation, "the attestation")
    elif args.package is not None:
        attestation_bytes = _extract_embedded_attestation(args.package)
    else:  # pragma: no cover - guarded above
        return _usage_error("No attestation available.")

    trusted_payload = _read_bytes(args.trusted_key, "the trusted key")

    try:
        result = verify_delivery_attestation(
            attestation=attestation_bytes,
            trusted_keys=trusted_payload,
            package_zip=package_bytes,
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
        payload["package_supplied"] = package_bytes is not None
        payload["package_verified"] = bool(result.ok and package_bytes is not None)
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        _print_human(result, package_supplied=package_bytes is not None)

    return EXIT_OK if result.ok else result.exit_code


if __name__ == "__main__":
    sys.exit(main())
