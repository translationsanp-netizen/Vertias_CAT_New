"""Signing, persistence and publication of delivery attestations (Phase 16).

This module is the *application* half of the feature. The cryptographic contract and the offline
verifier live in :mod:`app.domain.delivery_attestation`, which has no database or settings
knowledge so that a client-side verifier can reuse it.

Responsibilities kept here:

* turning the exact bytes of an assembled package into a signed attestation;
* persisting that attestation as an immutable artifact and linking it to the package;
* presenting a *sanitized* verification summary to authorized clients.

Deliberately **not** here: any second notion of "verified". Server-side status is computed by
running the same verification code the client runs, against the same signed bytes.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Artifact, DeliveryPackage
from app.domain.delivery_attestation import (
    ATTESTATION_ALGORITHM,
    ATTESTATION_ARCHIVE_PATH,
    ATTESTATION_SCHEMA_VERSION,
    MEMBER_ROLE_DELIVERABLE,
    MEMBER_ROLE_SUPPORTING,
    AttestationError,
    SignedMember,
    b64encode,
    build_attestation_document,
    build_attestation_payload,
    build_member_inventory,
    parse_attestation_document,
    verification_result_to_dict,
    verify_delivery_attestation,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.storage.artifacts import ArtifactStore

#: Artifact kind for a persisted attestation. Encoded in migration 0029's check constraint.
ATTESTATION_ARTIFACT_KIND = "delivery_attestation"

#: Media type served to clients for the detached attestation download.
ATTESTATION_MEDIA_TYPE = "application/json"

#: Machine-readable client states. The frontend maps these to its five labels; the API never
#: reports ``verified`` unless the signature actually verified against a trusted key.
SIGNATURE_VERIFIED = "verified"
SIGNATURE_FAILED = "failed"
SIGNATURE_UNTRUSTED_KEY = "untrusted_key"
SIGNATURE_UNAVAILABLE = "unavailable"

_PUBLIC_VERIFICATION_STEPS: tuple[str, ...] = (
    "Download the delivery ZIP, its attestation JSON and the trusted public key.",
    (
        "Run: python scripts/verify_delivery_attestation.py <delivery>.zip "
        "--attestation <attestation>.json --trusted-key <authority>.pub"
    ),
    "Confirm the tool prints 'verified' and exits with code 0.",
    "Pin the public key out of band: a key that arrives only inside the attestation proves nothing.",
    "Re-run the tool whenever the ZIP is copied or archived, to prove it is unchanged.",
)


@dataclass(frozen=True)
class SignedPackageAttestation:
    """An attestation produced during package assembly, ready to embed and persist."""

    document: Mapping[str, Any]
    serialized_bytes: bytes
    key_id: str
    issuer: str
    attested_at: str
    manifest_sha256: str
    member_count: int

    def serialized_for_embedding(self) -> bytes:
        return self.serialized_bytes


def _serialize_document(document: Mapping[str, Any]) -> bytes:
    """Pretty-printed, stable JSON for humans, machines and byte-identical re-downloads.

    Keys are sorted so the file is byte-stable for a given document; the *signed* bytes are the
    canonical form inside ``signed_payload_b64`` and are unaffected by this formatting choice.
    """
    return json.dumps(
        document, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False
    ).encode("utf-8")


def sign_package_contents(
    *,
    pkg: DeliveryPackage,
    manifest_bytes: bytes,
    summary_bytes: bytes,
    manifest_schema_version: str,
    document_count: int,
    members: Sequence[SignedMember],
    settings: Settings,
    now_iso: str,
) -> SignedPackageAttestation:
    """Build and sign the attestation for one assembled package.

    Raises ``CatDomainError(DELIVERY_SIGNING_FAILED)`` when the policy requires signing but no key
    is configured — the caller must never silently emit an unsigned package under a policy that
    promised a signature.
    """
    keyring = settings.delivery_attestation_keyring()
    seed = keyring.active_seed()
    if seed is None:
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_SIGNING_FAILED,
            "No delivery attestation signing key is configured, so the package cannot be signed.",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=500,
            diagnostics={
                "policy": keyring.policy,
                "required_env": "TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS,"
                "TMU_CAT_DELIVERY_ATTESTATION_ACTIVE_KEY_ID",
            },
        )

    inventory = build_member_inventory(
        manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
        manifest_size_bytes=len(manifest_bytes),
        summary_sha256=hashlib.sha256(summary_bytes).hexdigest(),
        summary_size_bytes=len(summary_bytes),
        deliverables=members,
    )
    try:
        payload = build_attestation_payload(
            delivery_ref=pkg.delivery_ref,
            revision_number=int(pkg.revision_number),
            package_id=pkg.id,
            source_locale=pkg.source_locale,
            target_locale=pkg.target_locale,
            document_count=document_count,
            manifest_schema_version=manifest_schema_version,
            manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
            members=inventory,
            issuer=keyring.issuer,
            key_id=keyring.active_key_id,
            attested_at=now_iso,
            supersedes_delivery_ref=None,
        )
        document = build_attestation_document(
            payload, seed=seed, key_id=keyring.active_key_id
        )
    except AttestationError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_SIGNING_FAILED,
            f"Delivery attestation could not be produced: {exc}",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=500,
        ) from exc

    return SignedPackageAttestation(
        document=document,
        serialized_bytes=_serialize_document(document),
        key_id=keyring.active_key_id,
        issuer=keyring.issuer,
        attested_at=str(payload["attested_at"]),
        manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
        member_count=len(inventory),
    )


def member_role_for_item_kind(item_kind: str) -> str:
    """Map a package item to the role recorded in the signed inventory."""
    return MEMBER_ROLE_SUPPORTING if item_kind == "support" else MEMBER_ROLE_DELIVERABLE


def self_verify_assembled_package(
    *,
    zip_path: Any,
    signed: SignedPackageAttestation,
    settings: Settings,
) -> None:
    """Fail closed if the bytes on disk do not match what was just signed.

    Runs the *client* verification code over the freshly written archive. Without this, a bug in
    the packaging path could ship a ZIP that no client could ever verify, while the database said
    the delivery was signed.
    """
    keyring = settings.delivery_attestation_keyring()
    result = verify_delivery_attestation(
        attestation=signed.document,
        trusted_keys=keyring.public_keys,
        package_zip=zip_path,
    )
    if not result.ok:
        raise CatDomainError(
            DiagnosticErrorCode.DELIVERY_SIGNING_FAILED,
            "The assembled delivery package does not match its own signed attestation "
            f"({result.status}): {'; '.join(result.messages)}",
            stage=ProcessingStage.DELIVERY_PACKAGE,
            http_status=500,
            diagnostics={"verification_status": result.status},
        )


def persist_attestation(
    session: Session,
    *,
    pkg: DeliveryPackage,
    signed: SignedPackageAttestation,
    store: ArtifactStore,
    project_id: str | None,
) -> Artifact:
    """Store the signed attestation as an immutable artifact and link it to the package."""
    filename = f"{pkg.delivery_ref}_attestation.json"
    staged = store.stage_bytes(signed.serialized_bytes, filename)
    artifact = store.promote_staged_blob(
        session,
        staged,
        organisation_id=pkg.organisation_id,
        project_id=project_id,
        kind=ATTESTATION_ARTIFACT_KIND,
        media_type=ATTESTATION_MEDIA_TYPE,
        lifecycle_state="stored",
    )
    pkg.attestation_artifact_id = artifact.id
    session.flush()
    return artifact


# ── Client-facing projection ───────────────────────────────────────────────


def _unavailable_block(reason_code: str, reason: str) -> dict[str, Any]:
    return {
        "available": False,
        "signature_status": SIGNATURE_UNAVAILABLE,
        "reason_code": reason_code,
        "reason": reason,
        "algorithm": ATTESTATION_ALGORITHM,
        "attestation_schema_version": ATTESTATION_SCHEMA_VERSION,
        "attestation_path": ATTESTATION_ARCHIVE_PATH,
        "download_url": None,
        "public_key_url": None,
        "verification_steps": list(_PUBLIC_VERIFICATION_STEPS),
    }


def load_attestation_bytes(
    session: Session,
    *,
    pkg: DeliveryPackage,
    store: ArtifactStore,
) -> tuple[Artifact, bytes] | None:
    """Read the persisted attestation bytes through the verified-artifact path."""
    if not pkg.attestation_artifact_id:
        return None
    artifact = session.get(Artifact, pkg.attestation_artifact_id)
    if artifact is None or artifact.lifecycle_state in {"rejected", "quarantined"}:
        return None
    return artifact, store.read_verified_bytes(artifact)


def describe_attestation_for_client(
    session: Session,
    *,
    pkg: DeliveryPackage,
    store: ArtifactStore,
    settings: Settings,
) -> dict[str, Any]:
    """Sanitized signature status for one package, safe to hand to a client.

    Never includes key material, internal paths, stack traces or raw ``validation_json``. The
    status is derived by verifying the persisted bytes, not by trusting the row.
    """
    loaded = load_attestation_bytes(session, pkg=pkg, store=store)
    if loaded is None:
        # Two different truths, and a client deserves to know which one applies: an installation
        # that has no signing authority at all never signs anything, whereas an installation that
        # signs today may hold packages issued before signing was switched on.
        if not settings.delivery_attestation_keyring().configured:
            return _unavailable_block(
                "no_signing_key_configured",
                "This workspace has no delivery signing authority configured, so this delivery "
                "was not signed. Treat the archive as unauthenticated and verify it through "
                "another channel.",
            )
        return _unavailable_block(
            "no_attestation",
            "This delivery has no signed attestation. It was either issued before signed "
            "attestations were enabled or under a policy that did not require signing; the "
            "platform does not fabricate a signature for it.",
        )
    artifact, raw_bytes = loaded

    try:
        parsed = parse_attestation_document(raw_bytes)
    except AttestationError:
        # An attestation is stored (so it stays downloadable for external diagnosis) but it cannot
        # be parsed, which is a failure of the evidence, not a "not applicable" state.
        return {
            "available": True,
            "signature_status": SIGNATURE_FAILED,
            "reason_code": "attestation_unreadable",
            "reason": "The stored attestation could not be parsed, so its signature cannot be accepted.",
            "algorithm": ATTESTATION_ALGORITHM,
            "attestation_schema_version": ATTESTATION_SCHEMA_VERSION,
            "attestation_path": ATTESTATION_ARCHIVE_PATH,
            "stored_attestation_sha256": artifact.sha256,
            "download_url": f"/api/v1/handover/deliveries/{pkg.id}/attestation",
            "public_key_url": f"/api/v1/handover/deliveries/{pkg.id}/attestation/public-key",
            "verification_steps": list(_PUBLIC_VERIFICATION_STEPS),
        }

    # Does the stored attestation actually describe *this* package? Cheap, and it blocks an
    # attestation being served against a different package reference.
    delivery = parsed.payload.get("delivery") or {}
    bound_ok = (
        delivery.get("package_id") == pkg.id
        and delivery.get("delivery_ref") == pkg.delivery_ref
        and delivery.get("revision_number") == pkg.revision_number
    )

    keyring = settings.delivery_attestation_keyring()
    if not keyring.public_keys:
        status = SIGNATURE_UNAVAILABLE
        reason_code = "no_signing_key_configured"
        reason = (
            "An attestation is stored for this delivery, but this installation has no trusted "
            "public key configured, so its signature cannot be verified here. Use the detached "
            "attestation and your pinned public key to verify it independently."
        )
    elif not bound_ok:
        status = SIGNATURE_FAILED
        reason_code = "attestation_package_mismatch"
        reason = (
            "The stored attestation does not describe this package reference or revision, so its "
            "signature is not accepted as evidence for this delivery."
        )
    else:
        result = verify_delivery_attestation(
            attestation=parsed.document,
            trusted_keys=keyring.public_keys,
            package_zip=None,
        )
        verification = verification_result_to_dict(result)
        if result.ok:
            status = SIGNATURE_VERIFIED
            reason_code = "signature_verified"
            reason = (
                f"The attestation is authentic for signing authority {parsed.issuer} "
                f"(key {parsed.key_id})."
            )
        elif result.status == "untrusted_key":
            status = SIGNATURE_UNTRUSTED_KEY
            reason_code = "untrusted_signing_key"
            reason = (
                "The attestation was signed by a key this installation does not trust "
                f"(key_id {parsed.key_id}), so its signature cannot be accepted."
            )
        else:
            status = SIGNATURE_FAILED
            reason_code = "signature_invalid"
            reason = "The attestation signature did not verify against the trusted public key."
        return {
            **_base_verified_block(parsed=parsed, pkg=pkg, artifact=artifact),
            "signature_status": status,
            "reason_code": reason_code,
            "reason": reason,
            "server_verification": verification,
        }

    return {
        **_base_verified_block(parsed=parsed, pkg=pkg, artifact=artifact),
        "signature_status": status,
        "reason_code": reason_code,
        "reason": reason,
    }


def _base_verified_block(
    *,
    parsed: Any,
    pkg: DeliveryPackage,
    artifact: Artifact,
) -> dict[str, Any]:
    payload = parsed.payload
    package_block = payload.get("package") or {}
    delivery = payload.get("delivery") or {}
    manifest = payload.get("manifest") or {}
    return {
        "available": True,
        "algorithm": parsed.algorithm,
        "attestation_schema_version": parsed.schema_version,
        "key_id": parsed.key_id,
        "issuer": parsed.issuer,
        "attested_at": parsed.attested_at,
        "bound_delivery_ref": delivery.get("delivery_ref"),
        "bound_revision_number": delivery.get("revision_number"),
        "bound_package_id": delivery.get("package_id"),
        "manifest_sha256": manifest.get("sha256"),
        "manifest_schema_version": manifest.get("schema_version"),
        "signed_member_count": package_block.get("member_count"),
        "signed_total_size_bytes": package_block.get("total_size_bytes"),
        "attestation_path": package_block.get("attestation_path"),
        "stored_attestation_sha256": artifact.sha256,
        "stored_attestation_size_bytes": artifact.size_bytes,
        "download_url": f"/api/v1/handover/deliveries/{pkg.id}/attestation",
        "public_key_url": f"/api/v1/handover/deliveries/{pkg.id}/attestation/public-key",
        "verification_steps": list(_PUBLIC_VERIFICATION_STEPS),
    }


def public_key_document_for_package(
    session: Session,
    *,
    pkg: DeliveryPackage,
    store: ArtifactStore,
    settings: Settings,
) -> dict[str, Any]:
    """Trusted public key material needed to verify this package's attestation.

    Returns **public** key bytes only. The response states plainly that a key obtained from this
    endpoint is convenient but not a root of trust on its own: a client must pin it out of band
    for the attestation to mean anything.
    """
    loaded = load_attestation_bytes(session, pkg=pkg, store=store)
    if loaded is None:
        return {
            "available": False,
            "reason_code": "no_attestation",
            "reason": "This delivery has no signed attestation to verify.",
            "keys": [],
        }
    artifact, raw_bytes = loaded
    try:
        parsed = parse_attestation_document(raw_bytes)
    except AttestationError:
        return {
            "available": False,
            "reason_code": "attestation_unreadable",
            "reason": "The stored attestation could not be parsed.",
            "keys": [],
        }

    keyring = settings.delivery_attestation_keyring()
    signer_key = keyring.public_keys.get(parsed.key_id)
    keys: list[dict[str, Any]] = []
    if signer_key is not None:
        keys.append(
            {
                "key_id": parsed.key_id,
                "algorithm": ATTESTATION_ALGORITHM,
                "public_key_b64": b64encode(signer_key),
                "status": "active" if parsed.key_id == keyring.active_key_id else "historical",
                "issuer": parsed.issuer,
                "attestation_sha256": artifact.sha256,
            }
        )
    return {
        "available": bool(keys),
        "reason_code": "ok" if keys else "signing_key_not_retained",
        "reason": (
            "Public key for the authority that signed this delivery."
            if keys
            else "The key that signed this delivery is not retained by this installation, so it "
            "cannot be republished here. Obtain it from the issuing authority directly."
        ),
        "delivery_ref": pkg.delivery_ref,
        "revision_number": pkg.revision_number,
        "keys": keys,
        # Machine-readable registry form the standalone verifier accepts directly via
        # ``--trusted-key``, so a client is never forced to hand-edit JSON.
        "registry": {"keys": [{k: v for k, v in key.items() if k in {"key_id", "algorithm", "public_key_b64"}} for key in keys]},
        "trust_notice": (
            "A public key served from this endpoint is not proof of the signer's identity. Pin the "
            "authority's public key through an independent channel and verify against that copy."
        ),
        "verification_steps": list(_PUBLIC_VERIFICATION_STEPS),
    }


__all__ = [
    "ATTESTATION_ARTIFACT_KIND",
    "ATTESTATION_MEDIA_TYPE",
    "SIGNATURE_FAILED",
    "SIGNATURE_UNAVAILABLE",
    "SIGNATURE_UNTRUSTED_KEY",
    "SIGNATURE_VERIFIED",
    "SignedPackageAttestation",
    "describe_attestation_for_client",
    "load_attestation_bytes",
    "member_role_for_item_kind",
    "persist_attestation",
    "public_key_document_for_package",
    "self_verify_assembled_package",
    "sign_package_contents",
]
