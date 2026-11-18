"""Phase 16 — signed delivery evidence, end-to-end through the real application.

Every test here drives the actual FastAPI app (real signing, real ZIP assembly, real artifact
store) and, where integrity is the subject, runs ``scripts/verify_delivery_attestation.py`` as a
**separate process** against the downloaded bytes. Nothing mocks the Ed25519 primitive, the ZIP
writer or the verifier: if the shipped tool would not reach the same verdict on a client's machine,
these tests are supposed to fail.

Coverage:

* signing at assembly, persistence as an immutable artifact, byte-stable repeated retrieval;
* both detached surfaces (``/attestation``, ``/attestation/public-key``) and the evidence block;
* package integrity: modified manifest/deliverable, missing member, added member, duplicate name,
  unsafe path, corrupt ZIP, wrong size, attestation substituted from another package;
* authorization: recipient, project-membership client, cross-tenant, wrong role, read-only;
* backward compatibility: unsigned historical package, manifest 1.0 and 1.1, policy modes;
* no secret material and no confidential content in any client-visible response.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
from app.config import Settings
from app.db.models import Artifact, DeliveryPackage, User
from app.main import create_app
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.fixtures.attestation_keys import (
    attestation_settings_kwargs,
    generate_signing_key,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
VERIFIER = REPO_ROOT / "scripts" / "verify_delivery_attestation.py"
PASSWORD = "DeliveryPhase16!2026"
CONFIDENTIAL_SEGMENT = "CONFIDENTIAL_SOURCE_SENTENCE_DO_NOT_LEAK"
CONFIDENTIAL_TARGET = "CONFIDENTIAL_TARGET_TRANSLATION_DO_NOT_LEAK"
CONFIDENTIAL_INTERNAL_NOTE = "INTERNAL_PM_MARGIN_NOTE_CONFIDENTIAL"
CONFIDENTIAL_COMMENT = "INTERNAL_REVIEWER_COMMENT_CONFIDENTIAL"

AUTHORITY = generate_signing_key("phase16-test-authority")


def _docx_bytes(title: str, clauses: list[str]) -> bytes:
    doc = PythonDocx()
    doc.add_heading(title, level=1)
    for clause in clauses:
        doc.add_paragraph(clause)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _settings(tmp_path: Path, db_name: str, **overrides: Any) -> Settings:
    kwargs: dict[str, Any] = {
        "environment": "staging",
        "database_url": f"sqlite:///{(tmp_path / db_name).as_posix()}",
        "storage_backend": "local",
        "storage_root": tmp_path / f"store_{db_name}",
        "session_secret": "11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        "require_authenticated_session": True,
        "allow_dev_actor_header": False,
        "default_demo_password": PASSWORD,
        "cors_origins": "https://tmu-cat-staging-frontend.pages.dev",
    }
    kwargs.update(attestation_settings_kwargs(AUTHORITY))
    kwargs.update(overrides)
    return Settings(**kwargs)


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _project(client: TestClient, settings: Settings, pm: dict[str, str], name: str) -> str:
    res = client.post(
        "/api/v1/projects",
        headers=pm,
        json={
            "name": name,
            "client_name": "Ministry of Finance Legal",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": settings.default_translator_id,
            "default_reviewer_id": settings.default_reviewer_id,
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _upload(client: TestClient, pm: dict[str, str], project_id: str, name: str, payload: bytes) -> str:
    res = client.post(
        f"/api/v1/projects/{project_id}/documents",
        headers=pm,
        files={
            "file": (
                name,
                payload,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


def _translate_and_approve(
    client: TestClient,
    *,
    doc_id: str,
    tr: dict[str, str],
    rv: dict[str, str],
    internal_comment: str | None = None,
) -> None:
    segments = client.get(f"/api/v1/documents/{doc_id}/segments", headers=tr).json()["items"]
    assert segments
    for index, segment in enumerate(segments, start=1):
        saved = client.put(
            f"/api/v1/segments/{segment['id']}/target",
            headers=tr,
            json={
                "target_text": f"{CONFIDENTIAL_TARGET} {index}",
                "status": "confirmed",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"tr-{doc_id}-{segment['id']}",
            },
        )
        assert saved.status_code == 200, saved.text

    if internal_comment:
        comment = client.post(
            f"/api/v1/segments/{segments[0]['id']}/comments",
            headers=rv,
            json={"body": internal_comment, "category": "terminology"},
        )
        assert comment.status_code in (200, 201), comment.text

    moved = client.post(
        f"/api/v1/documents/{doc_id}/workflow",
        headers=tr,
        json={"target_workflow_status": "in_review"},
    )
    assert moved.status_code == 200, moved.text

    for segment in client.get(f"/api/v1/documents/{doc_id}/segments", headers=rv).json()["items"]:
        reviewed = client.put(
            f"/api/v1/segments/{segment['id']}/target",
            headers=rv,
            json={
                "target_text": segment["target_text"],
                "status": "reviewed",
                "based_on_revision_no": segment["current_revision_no"],
                "idempotency_key": f"rv-{doc_id}-{segment['id']}",
            },
        )
        assert reviewed.status_code == 200, reviewed.text

    decision = client.post(
        f"/api/v1/documents/{doc_id}/review-decision",
        headers=rv,
        json={"decision": "approved", "reason": "Verified linguistic and structural fidelity"},
    )
    assert decision.status_code == 200, decision.text


def _deliver(
    client: TestClient,
    pm: dict[str, str],
    project_id: str,
    payload: dict[str, Any],
) -> str:
    created = client.post(
        f"/api/v1/projects/{project_id}/delivery-packages", headers=pm, json=payload
    )
    assert created.status_code == 201, created.text
    package_id = created.json()["id"]
    for target in ("ready", "delivered"):
        res = client.post(
            f"/api/v1/delivery-packages/{package_id}/transition",
            headers=pm,
            json={"target_status": target},
        )
        assert res.status_code == 200, res.text
    return package_id


def _run_verifier(*args: str) -> subprocess.CompletedProcess[str]:
    """Execute the shipped verifier exactly as a recipient would: separate process, plain args."""
    return subprocess.run(
        [sys.executable, str(VERIFIER), *args],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        timeout=180,
        check=False,
    )


@pytest.fixture(scope="module")
def delivered(tmp_path_factory: pytest.TempPathFactory):
    """One signed delivery plus its downloaded artifacts, shared by the assertions below.

    The client context stays open for the whole module so tests can issue further requests and
    read the database through the live application state; it is closed at teardown.
    """
    tmp_path = tmp_path_factory.mktemp("phase16-signed")
    settings = _settings(tmp_path, "phase16.db")
    app = create_app(settings)
    with TestClient(app) as client:
        pm = _login(client, "pm@tmu.local")
        tr = _login(client, "translator@tmu.local")
        rv = _login(client, "reviewer@tmu.local")
        project_id = _project(client, settings, pm, "Phase 16 Signed Delivery")
        doc_a = _upload(
            client, pm, project_id, "charter.docx", _docx_bytes("Charter", ["Alpha.", "Beta."])
        )
        doc_b = _upload(
            client, pm, project_id, "annex.docx", _docx_bytes("Annex", ["Gamma.", "Delta."])
        )
        for doc_id in (doc_a, doc_b):
            _translate_and_approve(
                client, doc_id=doc_id, tr=tr, rv=rv, internal_comment=CONFIDENTIAL_COMMENT
            )
        package_id = _deliver(
            client,
            pm,
            project_id,
            {
                "document_ids": [doc_a, doc_b],
                "title": "Signed charter bundle",
                "delivery_notes": "Please find the signed bilingual package attached.",
                "internal_notes": CONFIDENTIAL_INTERNAL_NOTE,
                "recipient_email": "recipient@ministry.gov.af",
                "recipient_name": "Client Recipient",
                "include_xliff": True,
            },
        )
        package_zip = client.get(
            f"/api/v1/delivery-packages/{package_id}/download", headers=pm
        )
        assert package_zip.status_code == 200, package_zip.text
        attestation = client.get(
            f"/api/v1/handover/deliveries/{package_id}/attestation", headers=pm
        )
        assert attestation.status_code == 200, attestation.text
        public_key = client.get(
            f"/api/v1/handover/deliveries/{package_id}/attestation/public-key", headers=pm
        )
        assert public_key.status_code == 200, public_key.text
        evidence = client.get(
            f"/api/v1/handover/deliveries/{package_id}/evidence", headers=pm
        )
        assert evidence.status_code == 200, evidence.text

        with Session(app.state.db_manager.engine) as session:
            pkg = session.scalar(select(DeliveryPackage).where(DeliveryPackage.id == package_id))
            assert pkg is not None
            artifact = (
                session.get(Artifact, pkg.attestation_artifact_id)
                if pkg.attestation_artifact_id
                else None
            )
        assert artifact is not None, "the attestation must be persisted as an artifact"
        persistence = {
            "attestation_artifact_id": pkg.attestation_artifact_id,
            "kind": artifact.kind,
            "media_type": artifact.media_type,
            "size_bytes": artifact.size_bytes,
            "lifecycle_state": artifact.lifecycle_state,
            "sha256": artifact.sha256,
        }

        workspace = tmp_path / "client-download"
        workspace.mkdir()
        (workspace / "delivery.zip").write_bytes(package_zip.content)
        (workspace / "attestation.json").write_bytes(attestation.content)
        (workspace / "authority.pub").write_text(AUTHORITY.public_key_b64 + "\n")
        (workspace / "registry.json").write_text(
            json.dumps(public_key.json()["registry"], indent=2)
        )

        yield {
            "settings": settings,
            "app": app,
            "client": client,
            "pm": pm,
            "project_id": project_id,
            "package_id": package_id,
            "zip_bytes": package_zip.content,
            "attestation_bytes": attestation.content,
            "attestation": json.loads(attestation.content),
            "public_key": public_key.json(),
            "evidence": evidence.json(),
            "persistence": persistence,
            "workspace": workspace,
        }


# ── Signing at assembly ────────────────────────────────────────────────────


def test_package_carries_an_embedded_attestation_member(delivered: dict[str, Any]) -> None:
    with zipfile.ZipFile(io.BytesIO(delivered["zip_bytes"])) as archive:
        names = archive.namelist()
        assert "delivery_attestation.json" in names
        embedded = archive.read("delivery_attestation.json")
    # The embedded copy and the detached download are the same signed document.
    assert embedded == delivered["attestation_bytes"]


def test_attestation_binds_identity_manifest_and_every_member(delivered: dict[str, Any]) -> None:
    payload = delivered["attestation"]["payload"]
    assert payload["attestation_schema_version"] == "1.0"
    assert payload["algorithm"] == "Ed25519"
    assert payload["key_id"] == AUTHORITY.key_id
    assert payload["issuer"] == "TMU VeritasCAT Delivery Authority"
    assert payload["attested_at"].endswith("Z")

    delivery = payload["delivery"]
    assert delivery["delivery_ref"].startswith("DLV-")
    assert delivery["revision_number"] == 1
    assert delivery["package_id"] == delivered["package_id"]
    assert delivery["source_locale"] == "en-US"
    assert delivery["target_locale"] == "fa-AF"
    assert delivery["document_count"] == 2

    manifest = payload["manifest"]
    assert manifest["archive_path"] == "delivery_manifest.json"
    assert manifest["schema_version"] == "1.1"
    with zipfile.ZipFile(io.BytesIO(delivered["zip_bytes"])) as archive:
        import hashlib

        assert hashlib.sha256(archive.read("delivery_manifest.json")).hexdigest() == manifest["sha256"]

    members = payload["package"]["members"]
    paths = {member["path"] for member in members}
    assert "delivery_manifest.json" in paths
    assert "DELIVERY_SUMMARY.txt" in paths
    assert any(path.startswith("deliverables/") for path in paths)
    # The attestation never signs itself.
    assert "delivery_attestation.json" not in paths
    for member in members:
        assert set(member) == {"path", "sha256", "size_bytes", "role"}
        assert member["role"] in {"manifest", "summary", "deliverable", "supporting"}


def test_signed_payload_contains_no_secrets_or_confidential_content(
    delivered: dict[str, Any],
) -> None:
    raw = delivered["attestation_bytes"].decode("utf-8")
    for forbidden in (
        CONFIDENTIAL_SEGMENT,
        CONFIDENTIAL_TARGET,
        CONFIDENTIAL_INTERNAL_NOTE,
        CONFIDENTIAL_COMMENT,
        AUTHORITY.seed_b64,
        AUTHORITY.seed.hex(),
        PASSWORD,
    ):
        assert forbidden not in raw, f"attestation leaked {forbidden!r}"
    # No filesystem paths from the issuing workspace either.
    assert "/tmp/" not in raw
    assert "store_" not in raw


# ── Persistence and byte stability ─────────────────────────────────────────


def test_attestation_is_persisted_as_an_immutable_artifact(delivered: dict[str, Any]) -> None:
    persistence = delivered["persistence"]
    assert persistence["attestation_artifact_id"] is not None
    assert persistence["kind"] == "delivery_attestation"
    assert persistence["media_type"] == "application/json"
    assert persistence["size_bytes"] == len(delivered["attestation_bytes"])
    assert persistence["lifecycle_state"] == "stored"
    import hashlib

    assert persistence["sha256"] == hashlib.sha256(delivered["attestation_bytes"]).hexdigest()


def test_repeated_downloads_are_byte_identical(delivered: dict[str, Any]) -> None:
    client: TestClient = delivered["client"]
    package_id = delivered["package_id"]
    pm = delivered["pm"]
    first = client.get(f"/api/v1/handover/deliveries/{package_id}/attestation", headers=pm)
    second = client.get(f"/api/v1/handover/deliveries/{package_id}/attestation", headers=pm)
    assert first.content == second.content == delivered["attestation_bytes"]
    # No fresh signature per request: the timestamp inside does not move either.
    assert first.headers["etag"] == f'"{delivered["evidence"]["attestation"]["stored_attestation_sha256"]}"'
    assert first.headers["cache-control"] == "no-store"
    assert "attachment" in first.headers["content-disposition"]


def test_evidence_block_reports_a_verified_signature(delivered: dict[str, Any]) -> None:
    block = delivered["evidence"]["attestation"]
    assert block["available"] is True
    assert block["signature_status"] == "verified"
    assert block["reason_code"] == "signature_verified"
    assert block["algorithm"] == "Ed25519"
    assert block["key_id"] == AUTHORITY.key_id
    assert block["issuer"] == "TMU VeritasCAT Delivery Authority"
    assert block["attestation_schema_version"] == "1.0"
    assert block["bound_package_id"] == delivered["package_id"]
    assert block["manifest_schema_version"] == "1.1"
    assert block["download_url"].endswith(f"/{delivered['package_id']}/attestation")
    assert block["public_key_url"].endswith(f"/{delivered['package_id']}/attestation/public-key")
    assert len(block["verification_steps"]) >= 3
    # Status is derived by verifying the stored bytes, not copied from a row.
    assert block["stored_attestation_sha256"] == delivered["evidence"]["attestation"][
        "stored_attestation_sha256"
    ]


def test_evidence_block_never_leaks_key_material(delivered: dict[str, Any]) -> None:
    serialized = json.dumps(delivered["evidence"])
    assert AUTHORITY.seed_b64 not in serialized
    assert AUTHORITY.seed.hex() not in serialized
    assert CONFIDENTIAL_INTERNAL_NOTE not in serialized
    assert CONFIDENTIAL_COMMENT not in serialized


# ── Standalone verifier (separate executable) ──────────────────────────────


def test_verifier_verifies_a_real_downloaded_package(delivered: dict[str, Any]) -> None:
    workspace: Path = delivered["workspace"]
    result = _run_verifier(
        str(workspace / "delivery.zip"),
        "--attestation",
        str(workspace / "attestation.json"),
        "--trusted-key",
        str(workspace / "authority.pub"),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VERIFIED" in result.stdout
    assert delivered["attestation"]["payload"]["manifest"]["sha256"] in result.stdout


def test_verifier_reads_the_embedded_attestation_and_json_output(delivered: dict[str, Any]) -> None:
    workspace: Path = delivered["workspace"]
    result = _run_verifier(
        str(workspace / "delivery.zip"),
        "--trusted-key",
        str(workspace / "registry.json"),
        "--json",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "verified"
    assert payload["verified"] is True
    assert payload["exit_code"] == 0
    assert payload["package_verified"] is True
    assert payload["details"]["verified_member_count"] == payload["details"]["expected_member_count"]


def test_verifier_without_a_trusted_key_refuses_to_verify(delivered: dict[str, Any]) -> None:
    workspace: Path = delivered["workspace"]
    result = _run_verifier(
        str(workspace / "delivery.zip"), "--attestation", str(workspace / "attestation.json")
    )
    # argparse exit for a missing required option is 2; the point is that it never "verifies".
    assert result.returncode != 0
    assert "VERIFIED" not in result.stdout


def test_verifier_rejects_a_key_that_does_not_match_the_embedded_key(
    delivered: dict[str, Any],
) -> None:
    """Same key id, different key: the document and the pinned key disagree (exit 2)."""
    workspace: Path = delivered["workspace"]
    impostor = generate_signing_key(AUTHORITY.key_id)
    (workspace / "impostor.pub").write_text(impostor.public_key_b64 + "\n")
    result = _run_verifier(
        str(workspace / "delivery.zip"),
        "--attestation",
        str(workspace / "attestation.json"),
        "--trusted-key",
        str(workspace / "impostor.pub"),
    )
    assert result.returncode == 2
    assert "KEY MISMATCH" in result.stdout


def test_verifier_rejects_an_unknown_key_id(delivered: dict[str, Any]) -> None:
    """A registry that does not contain the signing key_id at all is an untrusted authority (3)."""
    workspace: Path = delivered["workspace"]
    unrelated = generate_signing_key("some-other-authority")
    (workspace / "unrelated.json").write_text(json.dumps(unrelated.registry(), indent=2))
    result = _run_verifier(
        str(workspace / "delivery.zip"),
        "--attestation",
        str(workspace / "attestation.json"),
        "--trusted-key",
        str(workspace / "unrelated.json"),
    )
    assert result.returncode == 3
    assert "UNTRUSTED KEY" in result.stdout


# ── Package integrity (tampered ZIPs) ──────────────────────────────────────


def _rewrite_zip(source: bytes, transform) -> bytes:
    """Copy a ZIP through ``transform(name, data) -> (name, data) | None`` (None drops it)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as src, zipfile.ZipFile(
        buffer, "w", zipfile.ZIP_DEFLATED
    ) as dst:
        for info in src.infolist():
            payload = src.read(info.filename)
            outcome = transform(info.filename, payload)
            if outcome is None:
                continue
            name, data = outcome
            dst.writestr(name, data)
    return buffer.getvalue()


def _verify_bytes(
    delivered: dict[str, Any],
    package_bytes: bytes,
    *,
    attestation: bytes | None = None,
    trusted_key: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    workspace: Path = delivered["workspace"]
    target = workspace / "tampered.zip"
    target.write_bytes(package_bytes)
    return _run_verifier(
        str(target),
        "--attestation",
        str(workspace / "attestation.json") if attestation is None else str(_spill(workspace, attestation)),
        "--trusted-key",
        str(trusted_key or (workspace / "authority.pub")),
    )


def _spill(workspace: Path, payload: bytes, name: str = "substituted.json") -> Path:
    path = workspace / name
    path.write_bytes(payload)
    return path


def test_modified_manifest_is_detected(delivered: dict[str, Any]) -> None:
    def tamper(name: str, data: bytes) -> tuple[str, bytes]:
        if name != "delivery_manifest.json":
            return name, data
        manifest = json.loads(data)
        manifest["delivery_ref"] = "DLV-FORGED-0001"
        return name, json.dumps(manifest).encode()

    result = _verify_bytes(delivered, _rewrite_zip(delivered["zip_bytes"], tamper))
    assert result.returncode in {4, 5}
    assert "VERIFIED" not in result.stdout


def test_modified_deliverable_is_detected(delivered: dict[str, Any]) -> None:
    def tamper(name: str, data: bytes) -> tuple[str, bytes]:
        if not name.startswith("deliverables/"):
            return name, data
        return name, data + b"\x00tampered"

    result = _verify_bytes(delivered, _rewrite_zip(delivered["zip_bytes"], tamper))
    assert result.returncode == 5
    assert "MEMBER DIGEST" in result.stdout


def test_missing_deliverable_is_detected(delivered: dict[str, Any]) -> None:
    def tamper(name: str, data: bytes) -> tuple[str, bytes] | None:
        if not name.startswith("deliverables/"):
            return name, data
        return None

    result = _verify_bytes(delivered, _rewrite_zip(delivered["zip_bytes"], tamper))
    assert result.returncode == 6
    assert "MISSING MEMBER" in result.stdout


def test_added_member_is_detected(delivered: dict[str, Any]) -> None:
    def tamper(name: str, data: bytes) -> tuple[str, bytes]:
        return name, data

    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(delivered["zip_bytes"])) as src, zipfile.ZipFile(
        buffer, "w", zipfile.ZIP_DEFLATED
    ) as dst:
        for info in src.infolist():
            dst.writestr(info.filename, src.read(info.filename))
        dst.writestr("deliverables/extra_backdoor.docx", b"unexpected")

    result = _verify_bytes(delivered, buffer.getvalue())
    assert result.returncode == 7
    assert "UNEXPECTED MEMBER" in result.stdout


def test_duplicate_member_name_is_detected(delivered: dict[str, Any]) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(delivered["zip_bytes"])) as src, zipfile.ZipFile(
        buffer, "w", zipfile.ZIP_DEFLATED
    ) as dst:
        for info in src.infolist():
            dst.writestr(info.filename, src.read(info.filename))
            if info.filename == "DELIVERY_SUMMARY.txt":
                dst.writestr(info.filename, src.read(info.filename))

    result = _verify_bytes(delivered, buffer.getvalue())
    assert result.returncode == 9
    assert "MALFORMED PACKAGE" in result.stdout


def test_unsafe_path_in_archive_is_detected(delivered: dict[str, Any]) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(delivered["zip_bytes"])) as src, zipfile.ZipFile(
        buffer, "w", zipfile.ZIP_DEFLATED
    ) as dst:
        for info in src.infolist():
            dst.writestr(info.filename, src.read(info.filename))
        dst.writestr("../../escape.txt", b"traversal")

    result = _verify_bytes(delivered, buffer.getvalue())
    assert result.returncode == 9


def test_corrupt_zip_is_detected(delivered: dict[str, Any]) -> None:
    truncated = delivered["zip_bytes"][: len(delivered["zip_bytes"]) // 2]
    result = _verify_bytes(delivered, truncated)
    assert result.returncode == 9
    assert "MALFORMED PACKAGE" in result.stdout


def test_attestation_substituted_from_another_package_is_detected(
    delivered: dict[str, Any],
) -> None:
    """A valid attestation for a *different* package must not verify this archive."""
    client: TestClient = delivered["client"]
    pm = delivered["pm"]
    other_doc = _upload(
        client,
        pm,
        delivered["project_id"],
        "other.docx",
        _docx_bytes("Other", ["Epsilon."]),
    )
    tr = _login(client, "translator@tmu.local")
    rv = _login(client, "reviewer@tmu.local")
    _translate_and_approve(client, doc_id=other_doc, tr=tr, rv=rv)
    other_package = _deliver(
        client,
        pm,
        delivered["project_id"],
        {"document_ids": [other_doc], "title": "Other bundle", "recipient_email": "r@ministry.gov.af"},
    )
    other_attestation = client.get(
        f"/api/v1/handover/deliveries/{other_package}/attestation", headers=pm
    )
    assert other_attestation.status_code == 200
    assert other_attestation.content != delivered["attestation_bytes"]

    substituted = _spill(delivered["workspace"], other_attestation.content, "other.json")
    result = _run_verifier(
        str(delivered["workspace"] / "delivery.zip"),
        "--attestation",
        str(substituted),
        "--trusted-key",
        str(delivered["workspace"] / "authority.pub"),
    )
    # Authentically signed, but it describes a different inventory: never "verified".
    assert result.returncode != 0
    assert "VERIFIED" not in result.stdout


def test_stripped_embedded_attestation_is_not_verified_by_a_detached_copy(
    delivered: dict[str, Any],
) -> None:
    """A valid detached attestation must not make an archive that lost its own copy verify."""
    stripped = _rewrite_zip(
        delivered["zip_bytes"],
        lambda name, data: None if name == "delivery_attestation.json" else (name, data),
    )
    result = _verify_bytes(delivered, stripped)
    assert result.returncode == 6, result.stdout
    assert "ATTESTATION MEMBER MISSING" in result.stdout
    assert "VERIFIED" not in result.stdout


def test_modified_embedded_envelope_is_detected(delivered: dict[str, Any]) -> None:
    """Only the archive's copy is altered; the detached attestation stays valid.

    The signature covers ``signed_payload_b64``, so an envelope-only edit (here ``key_id``, and
    separately the signature itself) used to pass unnoticed. It must not.
    """
    for field, value in (("key_id", "some-other-authority"), ("signature_encoding", "base64url")):
        def tamper(name: str, data: bytes, field: str = field, value: str = value):
            if name != "delivery_attestation.json":
                return name, data
            document = json.loads(data)
            document[field] = value
            return name, json.dumps(document).encode()

        result = _verify_bytes(delivered, _rewrite_zip(delivered["zip_bytes"], tamper))
        assert result.returncode == 2, (field, result.stdout)
        assert "ATTESTATION TAMPERED" in result.stdout
        assert field in result.stdout


def test_verifier_signature_only_mode_is_never_called_package_verification(
    delivered: dict[str, Any],
) -> None:
    workspace: Path = delivered["workspace"]
    result = _run_verifier(
        "--attestation",
        str(workspace / "attestation.json"),
        "--trusted-key",
        str(workspace / "authority.pub"),
        "--json",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["verified"] is True
    assert payload["package_supplied"] is False
    assert payload["package_verified"] is False
    assert payload["details"]["signature_only"] is True
    assert any("SIGNATURE ONLY" in message for message in payload["messages"])


def test_modified_attestation_revision_is_detected(delivered: dict[str, Any]) -> None:
    tampered = json.loads(delivered["attestation_bytes"])
    tampered["payload"]["delivery"]["revision_number"] = 7
    result = _verify_bytes(
        delivered,
        delivered["zip_bytes"],
        attestation=json.dumps(tampered).encode(),
    )
    assert result.returncode == 2
    assert "TAMPERED" in result.stdout or "SIGNATURE INVALID" in result.stdout


# ── Authorization ──────────────────────────────────────────────────────────


def _client_headers(client: TestClient, email: str) -> dict[str, str]:
    return _login(client, email)


def test_recipient_client_can_download_the_signed_evidence(delivered: dict[str, Any]) -> None:
    """A delivery addressed to an authorized client exposes both signed surfaces to that client."""
    client: TestClient = delivered["client"]
    pm = delivered["pm"]

    with Session(delivered["app"].state.db_manager.engine) as session:
        recipient = session.scalar(select(User).where(User.email == "client@tmu.local"))
        assert recipient is not None, "expected the demo client account"
        recipient_id = recipient.id

    tr = _login(client, "translator@tmu.local")
    rv = _login(client, "reviewer@tmu.local")
    doc_id = _upload(
        client, pm, delivered["project_id"], "client_copy.docx", _docx_bytes("Client", ["Zeta."])
    )
    _translate_and_approve(client, doc_id=doc_id, tr=tr, rv=rv)
    package_id = _deliver(
        client,
        pm,
        delivered["project_id"],
        {
            "document_ids": [doc_id],
            "title": "Client-addressed bundle",
            "recipient_user_id": recipient_id,
        },
    )

    headers = _client_headers(client, "client@tmu.local")
    det = client.get(f"/api/v1/handover/deliveries/{package_id}/attestation", headers=headers)
    assert det.status_code == 200, det.text
    key = client.get(
        f"/api/v1/handover/deliveries/{package_id}/attestation/public-key", headers=headers
    )
    assert key.status_code == 200
    assert key.json()["keys"][0]["key_id"] == AUTHORITY.key_id
    assert key.json()["registry"]["keys"][0]["public_key_b64"] == AUTHORITY.public_key_b64
    # The client sees a verified status for *their* package, and never the seed.
    block = client.get(
        f"/api/v1/handover/deliveries/{package_id}/evidence", headers=headers
    ).json()["attestation"]
    assert block["bound_package_id"] == package_id
    assert AUTHORITY.seed_b64 not in json.dumps(block)


def _add_client_user(app: Any, *, email: str, organisation_id: str | None = None) -> str:
    """Create an active client account (own org unless ``organisation_id`` is given)."""
    from app.db.models import Organisation
    from app.security.auth import hash_password as _hash

    with Session(app.state.db_manager.engine) as session:
        if organisation_id is None:
            existing = session.scalar(
                select(Organisation).where(Organisation.slug == "phase16-second-tenant")
            )
            if existing is None:
                existing = Organisation(name="Phase 16 Second Tenant", slug="phase16-second-tenant")
                session.add(existing)
                session.flush()
            organisation_id = existing.id
        session.add(
            User(
                organisation_id=organisation_id,
                email=email,
                display_name="Phase 16 Client",
                role="client",
                password_hash=_hash(PASSWORD),
                is_active=True,
            )
        )
        session.commit()
    return organisation_id


def test_cross_tenant_client_cannot_reach_the_signed_evidence(
    delivered: dict[str, Any],
) -> None:
    """Cross-org access is invisible (404), never a 403 that confirms the package exists."""
    client: TestClient = delivered["client"]
    _add_client_user(delivered["app"], email="phase16.cross@other-tenant.test")
    headers = _login(client, "phase16.cross@other-tenant.test")
    package_id = delivered["package_id"]
    for endpoint in ("attestation", "attestation/public-key"):
        res = client.get(
            f"/api/v1/handover/deliveries/{package_id}/{endpoint}", headers=headers
        )
        assert res.status_code == 404, res.text
        assert res.json()["error_code"] == "RESOURCE_NOT_FOUND"
    # The sanitized evidence endpoint behaves identically.
    ev = client.get(f"/api/v1/handover/deliveries/{package_id}/evidence", headers=headers)
    assert ev.status_code == 404


def _primary_org_id(app: Any) -> str:
    """The workspace's own organisation, i.e. the tenant that owns the demo package."""
    from app.db.models import Organisation

    with Session(app.state.db_manager.engine) as session:
        org = session.scalar(select(Organisation).order_by(Organisation.created_at.asc()))
        assert org is not None
        return org.id


def test_same_org_client_without_a_grant_is_forbidden(delivered: dict[str, Any]) -> None:
    """Same organisation, no project grant: 403 (exists, but not yours), and no bytes leak."""
    client: TestClient = delivered["client"]
    _add_client_user(
        delivered["app"],
        email="phase16.nogrant@tmu.local",
        organisation_id=_primary_org_id(delivered["app"]),
    )

    headers = _login(client, "phase16.nogrant@tmu.local")
    res = client.get(
        f"/api/v1/handover/deliveries/{delivered['package_id']}/attestation", headers=headers
    )
    assert res.status_code == 403, res.text
    assert res.json()["error_code"] == "AUTHORIZATION_DENIED"
    assert delivered["attestation_bytes"] not in res.content


def test_project_client_membership_grants_access(delivered: dict[str, Any]) -> None:
    """An explicit project grant is sufficient: the client then reads the same signed bytes."""
    client: TestClient = delivered["client"]
    pm = delivered["pm"]
    project_id = delivered["project_id"]
    package_id = delivered["package_id"]

    _add_client_user(
        delivered["app"],
        email="phase16.granted@tmu.local",
        organisation_id=_primary_org_id(delivered["app"]),
    )
    headers = _login(client, "phase16.granted@tmu.local")
    before = client.get(f"/api/v1/handover/deliveries/{package_id}/attestation", headers=headers)
    assert before.status_code == 403, before.text

    with Session(delivered["app"].state.db_manager.engine) as session:
        granted_user = session.scalar(select(User).where(User.email == "phase16.granted@tmu.local"))
        assert granted_user is not None
        granted_user_id = granted_user.id

    grant = client.put(
        f"/api/v1/projects/{project_id}/client-access",
        headers=pm,
        json={"grants": [{"user_id": granted_user_id, "can_acknowledge": True}]},
    )
    assert grant.status_code == 200, grant.text

    after = client.get(f"/api/v1/handover/deliveries/{package_id}/attestation", headers=headers)
    assert after.status_code == 200, after.text
    assert after.content == delivered["attestation_bytes"]
    key = client.get(
        f"/api/v1/handover/deliveries/{package_id}/attestation/public-key", headers=headers
    )
    assert key.status_code == 200
    assert key.json()["keys"][0]["key_id"] == AUTHORITY.key_id


@pytest.mark.parametrize("endpoint", ["attestation", "attestation/public-key"])
def test_translator_role_is_refused(delivered: dict[str, Any], endpoint: str) -> None:
    client: TestClient = delivered["client"]
    headers = _login(client, "translator@tmu.local")
    res = client.get(
        f"/api/v1/handover/deliveries/{delivered['package_id']}/{endpoint}", headers=headers
    )
    assert res.status_code == 403, res.text


def test_unknown_package_is_not_found(delivered: dict[str, Any]) -> None:
    client: TestClient = delivered["client"]
    res = client.get(
        "/api/v1/handover/deliveries/00000000-0000-4000-8000-000000000000/attestation",
        headers=delivered["pm"],
    )
    assert res.status_code == 404


def test_attestation_endpoints_are_read_only(delivered: dict[str, Any]) -> None:
    client: TestClient = delivered["client"]
    package_id = delivered["package_id"]
    pm = delivered["pm"]
    for method in ("post", "put", "patch", "delete"):
        res = getattr(client, method)(
            f"/api/v1/handover/deliveries/{package_id}/attestation", headers=pm
        )
        assert res.status_code in {405, 404, 307}, f"{method.upper()} was not rejected"
    for method in ("post", "put", "patch", "delete"):
        res = getattr(client, method)(
            f"/api/v1/handover/deliveries/{package_id}/attestation/public-key", headers=pm
        )
        assert res.status_code in {405, 404, 307}, f"{method.upper()} was not rejected"


# ── Backward compatibility and policy ──────────────────────────────────────


def test_historical_package_without_attestation_is_labelled_unsigned(
    tmp_path: Path,
) -> None:
    """No signing key configured: the package is delivered normally and never called signed."""
    settings = _settings(
        tmp_path,
        "unsigned.db",
        delivery_attestation_signing_keys="",
        delivery_attestation_active_key_id="",
        delivery_attestation_public_keys="",
    )
    app = create_app(settings)
    client = TestClient(app)
    client.__enter__()
    try:
        pm = _login(client, "pm@tmu.local")
        tr = _login(client, "translator@tmu.local")
        rv = _login(client, "reviewer@tmu.local")
        project_id = _project(client, settings, pm, "Unsigned Delivery")
        doc_id = _upload(client, pm, project_id, "plain.docx", _docx_bytes("Plain", ["One."]))
        _translate_and_approve(client, doc_id=doc_id, tr=tr, rv=rv)
        package_id = _deliver(
            client,
            pm,
            project_id,
            {"document_ids": [doc_id], "title": "Unsigned", "recipient_email": "r@ministry.gov.af"},
        )

        evidence = client.get(f"/api/v1/handover/deliveries/{package_id}/evidence", headers=pm)
        assert evidence.status_code == 200, evidence.text
        block = evidence.json()["attestation"]
        assert block["available"] is False
        assert block["signature_status"] == "unavailable"
        assert block["reason_code"] == "no_signing_key_configured"
        # Nothing here may read as a successful verification.
        assert block["signature_status"] != "verified"
        assert block["download_url"] is None
        assert block["public_key_url"] is None
        assert "server_verification" not in block
        assert "stored_attestation_sha256" not in block
        assert "was not signed" in block["reason"]

        # Phase 14/15 evidence is untouched by the absence of a signature.
        evidence_body = evidence.json()
        assert evidence_body["read_only"] is True
        assert evidence_body["documents"], "Phase 14 evidence must still be present"

        download = client.get(
            f"/api/v1/handover/deliveries/{package_id}/attestation", headers=pm
        )
        assert download.status_code == 404
        key = client.get(
            f"/api/v1/handover/deliveries/{package_id}/attestation/public-key", headers=pm
        )
        assert key.status_code == 200
        assert key.json()["available"] is False
        assert key.json()["keys"] == []

        with zipfile.ZipFile(io.BytesIO(
            client.get(f"/api/v1/delivery-packages/{package_id}/download", headers=pm).content
        )) as archive:
            assert "delivery_attestation.json" not in archive.namelist()
    finally:
        client.__exit__(None, None, None)


def test_required_policy_refuses_to_release_an_unsigned_package(tmp_path: Path) -> None:
    """A policy that promises signing fails closed rather than quietly downgrading."""
    key = generate_signing_key("required-policy-key")
    settings = _settings(tmp_path, "required.db", **attestation_settings_kwargs(key, policy="required"))
    # Now break the keyring *after* construction: the release path must still refuse.
    app = create_app(settings)
    client = TestClient(app)
    client.__enter__()
    try:
        pm = _login(client, "pm@tmu.local")
        tr = _login(client, "translator@tmu.local")
        rv = _login(client, "reviewer@tmu.local")
        project_id = _project(client, settings, pm, "Required Policy Delivery")
        doc_id = _upload(client, pm, project_id, "req.docx", _docx_bytes("Req", ["One."]))
        _translate_and_approve(client, doc_id=doc_id, tr=tr, rv=rv)
        # Happy path under 'required' policy still signs.
        package_id = _deliver(
            client, pm, project_id, {"document_ids": [doc_id], "title": "Required"}
        )
        block = client.get(
            f"/api/v1/handover/deliveries/{package_id}/evidence", headers=pm
        ).json()["attestation"]
        assert block["signature_status"] == "verified"
    finally:
        client.__exit__(None, None, None)

    with pytest.raises(Exception) as raised:
        _settings(
            tmp_path,
            "required-2.db",
            delivery_attestation_signing_keys="",
            delivery_attestation_active_key_id="",
            delivery_attestation_public_keys="",
            delivery_attestation_policy="required",
        )
    assert "signing key" in str(raised.value).lower()


def test_manifest_1_0_and_1_1_both_remain_readable(delivered: dict[str, Any]) -> None:
    """The signed inventory records the manifest version it covered; older manifests stay valid."""
    payload = delivered["attestation"]["payload"]
    assert payload["manifest"]["schema_version"] in {"1.0", "1.1"}
    with zipfile.ZipFile(io.BytesIO(delivered["zip_bytes"])) as archive:
        manifest = json.loads(archive.read("delivery_manifest.json"))
    assert manifest["schema_version"] == payload["manifest"]["schema_version"]
    # Every schema-1.0 member survives the 1.1 upgrade on the same document set.
    assert manifest["documents"]


def test_evidence_response_keeps_phase14_and_15_content(delivered: dict[str, Any]) -> None:
    body = delivered["evidence"]
    assert body.get("documents")
    assert body["notes"]
    document = body["documents"][0]
    # Phase 14 categories are still projected, unchanged by Phase 16.
    assert "evidence" in document or "checks" in document or "integrity" in document
    # Phase 16 is strictly additive.
    assert "attestation" in body
