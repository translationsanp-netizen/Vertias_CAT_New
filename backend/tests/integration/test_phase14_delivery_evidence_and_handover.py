"""Phase 14 — delivery evidence & client handover transparency (integration).

Drives the real application through the complete lifecycle
``translate -> review -> approve -> package -> deliver -> client retrieval`` and asserts, across
the three client-facing surfaces (manifest artifact, handover detail, evidence endpoint), that:

* the manifest is schema 1.1 with a sanitized evidence block per deliverable, and still carries
  every schema-1.0 member unchanged;
* a package that predates 1.1 (its stored manifest is a 1.0 document) stays fully readable and
  gains live evidence, i.e. the upgrade is additive in both directions;
* what the API reports is exactly what was persisted in ``export_deliveries.validation_json`` —
  nothing is recomputed from current document state, and nothing unrecorded is claimed as passed;
* tenant isolation, project isolation and role checks hold; the endpoint is read-only;
* no confidential content (segment text, internal notes, comments, file paths, raw report
  members) can reach a client.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from app.config import Settings
from app.db.models import DeliveryPackage, ExportDelivery, User
from app.main import create_app
from app.security.auth import hash_password
from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

PASSWORD = "DeliveryPhase14!2026"
EVIDENCE_CATEGORY_IDS = {
    "structure",
    "source_integrity",
    "target_language",
    "protected_content",
    "placeholders",
    "translation_applied",
    "determinism",
    "quality",
}
STATUS_VALUES = {"passed", "failed", "warning", "skipped", "unavailable"}
#: Sentinel strings that must never appear in a client-visible evidence payload.
CONFIDENTIAL_SEGMENT = "CONFIDENTIAL_SOURCE_SENTENCE_DO_NOT_LEAK"
CONFIDENTIAL_TARGET = "CONFIDENTIAL_TARGET_TRANSLATION_DO_NOT_LEAK"
CONFIDENTIAL_INTERNAL_NOTE = "INTERNAL_PM_MARGIN_NOTE_CONFIDENTIAL"
CONFIDENTIAL_COMMENT = "INTERNAL_REVIEWER_COMMENT_CONFIDENTIAL"


def _docx_bytes(title: str, clauses: list[str]) -> bytes:
    doc = PythonDocx()
    doc.add_heading(title, level=1)
    for clause in clauses:
        doc.add_paragraph(clause)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _settings(tmp_path: Path, db_name: str) -> Settings:
    return Settings(
        environment="staging",
        database_url=f"sqlite:///{(tmp_path / db_name).as_posix()}",
        storage_backend="local",
        storage_root=tmp_path / f"store_{db_name}",
        session_secret="11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
        default_demo_password=PASSWORD,
        cors_origins="https://tmu-cat-staging-frontend.pages.dev",
    )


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


def _deliver_package(client: TestClient, pm: dict[str, str], project_id: str, payload: dict[str, Any]) -> str:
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


def _build_delivered_package(tmp_path: Path, db_name: str = "phase14.db") -> tuple[Any, dict[str, Any]]:
    """Create one delivered package containing a deliverable and an XLIFF sidecar."""
    settings = _settings(tmp_path, db_name)
    app = create_app(settings)
    client = TestClient(app)
    client.__enter__()
    pm = _login(client, "pm@tmu.local")
    tr = _login(client, "translator@tmu.local")
    rv = _login(client, "reviewer@tmu.local")
    project_id = _project(client, settings, pm, "Phase 14 Handover")
    doc_id = _upload(
        client,
        pm,
        project_id,
        "evidence_charter.docx",
        _docx_bytes("Phase 14 Charter", [CONFIDENTIAL_SEGMENT, "Second clause of the charter."]),
    )
    _translate_and_approve(client, doc_id=doc_id, tr=tr, rv=rv, internal_comment=CONFIDENTIAL_COMMENT)
    package_id = _deliver_package(
        client,
        pm,
        project_id,
        {
            "document_ids": [doc_id],
            "title": "Phase 14 Evidence Handover",
            "include_xliff": True,
            "recipient_email": "client@tmu.local",
            "recipient_name": "Nadia Wardak",
            "delivery_notes": "Evidence transparency handover.",
            "internal_notes": CONFIDENTIAL_INTERNAL_NOTE,
        },
    )
    context = {
        "app": app,
        "client": client,
        "pm": pm,
        "tr": tr,
        "rv": rv,
        "project_id": project_id,
        "doc_id": doc_id,
        "package_id": package_id,
    }
    return client, context


def _iteration_one_evidence(evidence: dict[str, Any]) -> dict[str, Any]:
    """The single deliverable's evidence block from an evidence payload."""
    blocks = [doc for doc in evidence["documents"] if doc["file_format"] == "docx"]
    assert len(blocks) == 1
    return blocks[0]["evidence"]


# ── manifest schema 1.1 ────────────────────────────────────────────────────
def test_manifest_1_1_carries_sanitized_evidence_and_keeps_1_0_members(tmp_path: Path) -> None:
    client, ctx = _build_delivered_package(tmp_path)
    try:
        res = client.get(f"/api/v1/delivery-packages/{ctx['package_id']}/manifest", headers=ctx["pm"])
        assert res.status_code == 200, res.text
        manifest = res.json()

        assert manifest["schema_version"] == "1.1"
        # Every schema-1.0 member is still present and unchanged in shape.
        for member in (
            "delivery_ref",
            "revision_number",
            "supersedes_delivery_ref",
            "package_timestamp",
            "organisation_name",
            "project",
            "prepared_by",
            "recipient",
            "delivery_notes",
            "summary",
            "documents",
            "supporting_files",
        ):
            assert member in manifest, member
        assert set(manifest["project"]) >= {"id", "name", "client_name", "source_locale", "target_locale"}
        assert set(manifest["summary"]) == {
            "document_count",
            "deliverable_files_count",
            "supporting_files_count",
            "total_words",
        }

        # Structured evidence summary.
        summary = manifest["evidence_summary"]
        assert summary["schema_version"] == "1.1"
        assert summary["overall_status"] in STATUS_VALUES
        assert summary["documents_total"] == 2  # deliverable + XLIFF sidecar
        assert summary["documents_with_evidence"] == 2  # both link a persisted export row
        assert summary["documents_without_evidence"] == 0
        # Counts aggregate every document check plus the package-level checks.
        assert summary["counts"]["total"] == (
            sum(len(doc["validation_evidence"]["checks"]) for doc in manifest["documents"])
            + len(summary["checks"])
        )
        assert summary["checks"] and summary["checks"][0]["id"] == "package_artifacts_verified"
        assert summary["checks"][0]["status"] == "passed"
        assert summary["notes"]

        # Per-deliverable evidence: real categories, real statuses, provenance, no raw members.
        for document in manifest["documents"]:
            block = document["validation_evidence"]
            assert block["evidence_schema_version"] == "1.1"
            assert block["available"] is True
            assert block["status"] in STATUS_VALUES
            assert block["provenance"]["source"] == "export_deliveries.validation_json"
            assert block["provenance"]["recorded_at"]
            category_ids = {category["id"] for category in block["categories"]}
            assert category_ids <= EVIDENCE_CATEGORY_IDS
            assert category_ids  # at least one category was derived
            for check in block["checks"]:
                assert check["status"] in STATUS_VALUES
                assert check["label"]
                assert check["summary"]
            # Raw report members and internal filenames are never embedded. (The provenance
            # field names the *store* the evidence came from; it never contains the raw report.)
            serialized = json.dumps(block)
            # Allowlisted counters (e.g. checked_xml_parts) are surfaced *as sanitized counts*
            # under observations[]; what must never appear is the raw report member itself.
            for forbidden in (
                "modified_parts",
                "rewritten_stories",
                "word/document.xml",
                "no_op_byte_identical",
                "Stories/",
            ):
                assert forbidden not in serialized, forbidden
    finally:
        client.__exit__(None, None, None)


def test_manifest_artifact_readme_and_zip_agree_with_the_manifest(tmp_path: Path) -> None:
    import zipfile

    client, ctx = _build_delivered_package(tmp_path, "phase14_zip.db")
    try:
        manifest = client.get(
            f"/api/v1/delivery-packages/{ctx['package_id']}/manifest", headers=ctx["pm"]
        ).json()
        archive = client.get(
            f"/api/v1/delivery-packages/{ctx['package_id']}/download", headers=ctx["pm"]
        )
        assert archive.status_code == 200
        with zipfile.ZipFile(io.BytesIO(archive.content)) as bundle:
            names = set(bundle.namelist())
            assert "delivery_manifest.json" in names
            assert "DELIVERY_SUMMARY.txt" in names
            embedded = json.loads(bundle.read("delivery_manifest.json"))
            readme = bundle.read("DELIVERY_SUMMARY.txt").decode("utf-8")

        assert embedded["schema_version"] == "1.1"
        assert embedded["evidence_summary"] == manifest["evidence_summary"]
        assert (
            embedded["documents"][0]["validation_evidence"]
            == manifest["documents"][0]["validation_evidence"]
        )
        assert "Verification Evidence:" in readme
        assert "Manifest schema    : 1.1" in readme
        assert "not recorded" in readme
        # Human-readable summary must not contradict the machine-readable one.
        for document in manifest["documents"]:
            block = document["validation_evidence"]
            assert str(block["status"]).upper() in readme
    finally:
        client.__exit__(None, None, None)


def test_stored_schema_1_0_manifest_stays_readable_and_gains_live_evidence(tmp_path: Path) -> None:
    """A package created before this change keeps its 1.0 manifest and still exposes evidence."""
    client, ctx = _build_delivered_package(tmp_path, "phase14_legacy.db")
    try:
        with Session(ctx["app"].state.db_manager.engine) as session:
            pkg = session.get(DeliveryPackage, ctx["package_id"])
            assert pkg is not None
            legacy = dict(pkg.manifest_json)
            legacy["schema_version"] = "1.0"
            legacy.pop("evidence_summary", None)
            for document in legacy["documents"]:
                document.pop("validation_evidence", None)
            pkg.manifest_json = legacy
            session.commit()

        # The 1.0 document is served verbatim: no members were rewritten or renamed.
        res = client.get(f"/api/v1/delivery-packages/{ctx['package_id']}/manifest", headers=ctx["pm"])
        assert res.status_code == 200
        served = res.json()
        assert served["schema_version"] == "1.0"
        assert "evidence_summary" not in served
        assert "validation_evidence" not in served["documents"][0]

        # The handover detail advertises the stored version instead of inventing 1.1.
        detail = client.get(f"/api/v1/handover/deliveries/{ctx['package_id']}", headers=ctx["pm"]).json()
        assert detail["manifest_schema_version"] == "1.0"
        assert detail["evidence_available"] is False
        assert detail["evidence_url"].endswith("/evidence")

        # …and evidence remains available because it is derived from persisted export rows.
        evidence = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=ctx["pm"]
        )
        assert evidence.status_code == 200
        body = evidence.json()
        assert body["manifest_schema_version"] == "1.0"
        assert body["overall_status"] in STATUS_VALUES
        assert _iteration_one_evidence(body)["available"] is True
    finally:
        client.__exit__(None, None, None)


# ── evidence endpoint: contract ────────────────────────────────────────────
def test_evidence_endpoint_returns_a_stable_documented_contract(tmp_path: Path) -> None:
    client, ctx = _build_delivered_package(tmp_path, "phase14_contract.db")
    try:
        res = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=ctx["pm"]
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert set(body) == {
            "delivery_ref",
            "revision_number",
            "title",
            "status",
            "project_name",
            "source_locale",
            "target_locale",
            "delivered_at",
            "acknowledged_at",
            "manifest_schema_version",
            "evidence_schema_version",
            "overall_status",
            "summary",
            "package",
            "documents",
            "notes",
            # Phase 16 adds exactly one top-level block; nothing above it changed.
            "attestation",
            "read_only",
        }
        assert body["read_only"] is True
        assert body["evidence_schema_version"] == "1.1"
        assert body["manifest_schema_version"] == "1.1"
        assert body["delivery_ref"].startswith("DLV-")
        assert body["status"] == "delivered"
        assert body["summary"]["documents_total"] == len(body["documents"])
        assert set(body["summary"]) == {
            "evidence_schema_version",
            "overall_status",
            "documents_total",
            "documents_with_evidence",
            "documents_without_evidence",
            "counts",
        }
        assert set(body["package"]) == {"filename", "sha256", "size_bytes", "checks"}
        assert body["package"]["checks"][0]["status"] == "passed"
        assert len(body["package"]["sha256"]) == 64
        for document in body["documents"]:
            assert set(document) == {
                "deliverable_id",
                "document_name",
                "deliverable_filename",
                "file_format",
                "source_locale",
                "target_locale",
                "sha256",
                "size_bytes",
                "approved_revision_no",
                "evidence",
            }
        assert body["notes"]
    finally:
        client.__exit__(None, None, None)


def test_displayed_evidence_matches_persisted_export_validation(tmp_path: Path) -> None:
    """Cross-surface consistency: manifest block == API block, and both match the DB row."""
    client, ctx = _build_delivered_package(tmp_path, "phase14_consistency.db")
    try:
        manifest = client.get(
            f"/api/v1/delivery-packages/{ctx['package_id']}/manifest", headers=ctx["pm"]
        ).json()
        evidence = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=ctx["pm"]
        ).json()

        for manifest_doc, api_doc in zip(
            sorted(manifest["documents"], key=lambda d: d["deliverable_filename"]),
            sorted(evidence["documents"], key=lambda d: d["deliverable_filename"]),
            strict=True,
        ):
            assert manifest_doc["deliverable_filename"] == api_doc["deliverable_filename"]
            assert manifest_doc["validation_evidence"] == api_doc["evidence"]

            block = api_doc["evidence"]
            # Resolve the persisted row through the package item, exactly like the service does.
            with Session(ctx["app"].state.db_manager.engine) as session:
                package = session.get(DeliveryPackage, ctx["package_id"])
                assert package is not None
                item = next(
                    current
                    for current in package.items
                    if current.deliverable_filename == api_doc["deliverable_filename"]
                )
                persisted = session.get(ExportDelivery, item.export_delivery_id or "")
            assert persisted is not None
            from app.db.models import ensure_utc

            assert block["provenance"]["recorded_at"] == ensure_utc(persisted.created_at).isoformat()
            assert block["provenance"]["export_format"] == persisted.export_format

            # Every check that claims a recorded field names a field that really is in the row.
            recorded_keys: set[str] = set()
            for check in block["checks"]:
                for key in check.get("recorded_in", []):
                    recorded_keys.add(key)
                    if key in {"qa_errors_count", "qa_warnings_count"}:
                        continue
                    assert key in persisted.validation_json, f"{key} not persisted"
            assert recorded_keys

            # No check may be `passed` while the persisted evidence for it is absent.
            for check in block["checks"]:
                if check["status"] == "passed" and check.get("recorded_in"):
                    keys = [k for k in check["recorded_in"] if k in persisted.validation_json]
                    assert keys or check["id"] == "quality_gate"
    finally:
        client.__exit__(None, None, None)


def test_unrecorded_checks_are_never_reported_as_passed(tmp_path: Path) -> None:
    """Only checks the DOCX exporter really recorded may be passed; the rest must stay open.

    Phase 15 extended what the DOCX exporter records (source immutability, translated-target
    counts, re-inserted placeholders), so those three checks now legitimately report ``passed``
    for a translated deliverable. Anything the exporter still does not record must remain
    ``unavailable`` with no claimed field — that is the invariant this test protects.
    """
    client, ctx = _build_delivered_package(tmp_path, "phase14_unrecorded.db")
    try:
        evidence = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=ctx["pm"]
        ).json()
        block = _iteration_one_evidence(evidence)
        by_id = {check["id"]: check for check in block["checks"]}
        assert by_id["structure_validated"]["status"] == "passed"
        assert by_id["structure_components"]["status"] == "passed"
        for check_id in (
            "source_unchanged",
            "translation_applied",
            "placeholders_verified",
        ):
            assert by_id[check_id]["status"] == "passed", check_id
            assert by_id[check_id]["recorded_in"], check_id
        for check_id in ("deterministic_output",):
            assert by_id[check_id]["status"] == "unavailable", check_id
            assert "recorded_in" not in by_id[check_id]
        for check_id in (
            "target_language_declared",
            "protected_units",
            "protected_metadata",
            "protected_ignorables",
            "structure_package_layout",
            "structure_catalog",
        ):
            assert by_id[check_id]["status"] == "skipped", check_id
        assert block["counts"]["failed"] == 0
    finally:
        client.__exit__(None, None, None)


def test_missing_validation_evidence_is_reported_as_unavailable(tmp_path: Path) -> None:
    """A legacy package item that predates the export link must not imply success."""
    client, ctx = _build_delivered_package(tmp_path, "phase14_missing.db")
    try:
        with Session(ctx["app"].state.db_manager.engine) as session:
            package = session.get(DeliveryPackage, ctx["package_id"])
            assert package is not None
            for item in package.items:
                item.export_delivery_id = None
            session.commit()

        evidence = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=ctx["pm"]
        ).json()
        for document in evidence["documents"]:
            block = document["evidence"]
            assert block["available"] is False
            assert block["status"] == "unavailable"
            assert block["reason_code"] == "no_export_record"
            assert block["checks"] == []
            assert block["counts"]["passed"] == 0
        assert evidence["summary"]["documents_with_evidence"] == 0
        assert evidence["summary"]["documents_without_evidence"] == len(evidence["documents"])
        assert evidence["overall_status"] == "passed"  # archive check only
    finally:
        client.__exit__(None, None, None)


# ── authorization & isolation ──────────────────────────────────────────────
def test_evidence_requires_an_authorized_client_and_respects_tenant_isolation(
    tmp_path: Path,
) -> None:
    client, ctx = _build_delivered_package(tmp_path, "phase14_authz.db")
    try:
        project_id = ctx["project_id"]
        package_id = ctx["package_id"]
        client_hdr = _login(client, "client@tmu.local")

        granted = client.put(
            f"/api/v1/projects/{project_id}/client-access",
            headers=ctx["pm"],
            json={"grants": [{"user_id": _user_id(ctx["app"], "client@tmu.local"), "can_acknowledge": True}]},
        )
        assert granted.status_code == 200, granted.text

        # 1. Authorized client: full read access.
        ok = client.get(f"/api/v1/handover/deliveries/{package_id}/evidence", headers=client_hdr)
        assert ok.status_code == 200, ok.text

        # 2. Same org, but a client with no grant on this project: denied.
        with Session(ctx["app"].state.db_manager.engine) as session:
            outsider = User(
                organisation_id=_org_id(ctx["app"]),
                email="outsider@tmu.local",
                display_name="Unrelated Client",
                role="client",
                password_hash=hash_password(PASSWORD),
                is_active=True,
            )
            session.add(outsider)
            session.commit()
        outsider_hdr = _login(client, "outsider@tmu.local")
        denied = client.get(f"/api/v1/handover/deliveries/{package_id}/evidence", headers=outsider_hdr)
        assert denied.status_code == 403
        assert denied.json()["error_code"] == "AUTHORIZATION_DENIED"

        # 3. Cross-tenant client: the package is invisible (404, not 403 — no existence leak).
        with Session(ctx["app"].state.db_manager.engine) as session:
            from app.db.models import Organisation

            other_org = Organisation(name="Other Tenant Phase 14", slug="other-tenant-phase14")
            session.add(other_org)
            session.flush()
            cross = User(
                organisation_id=other_org.id,
                email="client@other-tenant-phase14.test",
                display_name="Cross Tenant Client",
                role="client",
                password_hash=hash_password(PASSWORD),
                is_active=True,
            )
            session.add(cross)
            session.commit()
        cross_hdr = _login(client, "client@other-tenant-phase14.test")
        hidden = client.get(f"/api/v1/handover/deliveries/{package_id}/evidence", headers=cross_hdr)
        assert hidden.status_code == 404
        assert hidden.json()["error_code"] == "RESOURCE_NOT_FOUND"

        # 4. Linguists are not part of the delivery handover surface.
        for header in (ctx["tr"], ctx["rv"]):
            forbidden = client.get(
                f"/api/v1/handover/deliveries/{package_id}/evidence", headers=header
            )
            assert forbidden.status_code in {403, 404}

        # 5. Unauthenticated.
        anonymous = client.get(f"/api/v1/handover/deliveries/{package_id}/evidence")
        assert anonymous.status_code in {401, 403}

        # 6. Unknown package.
        missing = client.get("/api/v1/handover/deliveries/does-not-exist/evidence", headers=client_hdr)
        assert missing.status_code == 404

        # 7. A second project's package is invisible to a client granted only the first.
        second_project = _project(client, _settings(tmp_path, "phase14_authz_b.db"), ctx["pm"], "Second")
        doc = _upload(client, ctx["pm"], second_project, "second.docx", _docx_bytes("Second", ["Clause A."]))
        _translate_and_approve(
            client, doc_id=doc, tr=_login(client, "translator@tmu.local"), rv=_login(client, "reviewer@tmu.local")
        )
        second_pkg = _deliver_package(
            client, ctx["pm"], second_project, {"document_ids": [doc], "title": "Second package"}
        )
        cross_project = client.get(
            f"/api/v1/handover/deliveries/{second_pkg}/evidence", headers=client_hdr
        )
        assert cross_project.status_code == 403
        assert "second" not in cross_project.text.lower()
    finally:
        client.__exit__(None, None, None)


def test_evidence_endpoint_is_read_only(tmp_path: Path) -> None:
    client, ctx = _build_delivered_package(tmp_path, "phase14_readonly.db")
    try:
        path = f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence"
        for method in ("post", "put", "patch"):
            res = getattr(client, method)(path, headers=ctx["pm"], json={"status": "passed"})
            assert res.status_code == 405, (method, res.status_code)
        assert client.delete(path, headers=ctx["pm"]).status_code == 405

        # Repeated reads are byte-identical (no hidden mutation / no server-side caching drift).
        first = client.get(path, headers=ctx["pm"]).json()
        second = client.get(path, headers=ctx["pm"]).json()
        assert first == second
    finally:
        client.__exit__(None, None, None)


# ── confidentiality ────────────────────────────────────────────────────────
def test_client_evidence_contains_no_confidential_or_internal_content(tmp_path: Path) -> None:
    client, ctx = _build_delivered_package(tmp_path, "phase14_confidential.db")
    try:
        client_hdr = _login(client, "client@tmu.local")
        client.put(
            f"/api/v1/projects/{ctx['project_id']}/client-access",
            headers=ctx["pm"],
            json={"grants": [{"user_id": _user_id(ctx["app"], "client@tmu.local"), "can_acknowledge": True}]},
        )
        evidence = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=client_hdr
        )
        assert evidence.status_code == 200
        payload = evidence.text
        for secret in (
            CONFIDENTIAL_SEGMENT,
            CONFIDENTIAL_TARGET,
            CONFIDENTIAL_INTERNAL_NOTE,
            CONFIDENTIAL_COMMENT,
            "internal_notes",
            "stack_trace",
            "Traceback",
        ):
            assert secret not in payload, secret

        # The same payload surfaces no internal artifact/object keys or DB identifiers beyond
        # the deliverable id already exposed by the handover detail endpoint.
        detail = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}", headers=client_hdr
        ).json()
        assert {doc["deliverable_id"] for doc in evidence.json()["documents"]} == {
            item["id"] for item in detail["deliverables"]
        }
        for forbidden in ("object_key", "organisation_id", "export_delivery_id", "/var/", "inline_blob"):
            assert forbidden not in payload, forbidden
    finally:
        client.__exit__(None, None, None)


def test_handover_detail_exposes_evidence_metadata_without_the_payload(tmp_path: Path) -> None:
    client, ctx = _build_delivered_package(tmp_path, "phase14_detail.db")
    try:
        detail = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}", headers=ctx["pm"]
        ).json()
        assert detail["manifest_schema_version"] == "1.1"
        assert detail["evidence_available"] is True
        assert detail["evidence_url"] == f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence"
        # The detail stays lean: no evidence blocks are inlined into the list/detail payload.
        assert "validation_evidence" not in json.dumps(detail)
        assert "evidence_summary" not in json.dumps(detail)

        listing = client.get("/api/v1/handover/deliveries", headers=ctx["pm"]).json()
        item = next(entry for entry in listing["items"] if entry["id"] == ctx["package_id"])
        assert item["manifest_schema_version"] == "1.1"
        assert item["evidence_available"] is True
    finally:
        client.__exit__(None, None, None)


def _org_id(app: Any) -> str:
    from app.db.models import Organisation

    with Session(app.state.db_manager.engine) as session:
        org = session.scalar(select(Organisation).order_by(Organisation.name.asc()))
        assert org is not None
        return org.id


# ── quality evidence provenance (Phase 14 correction) ─────────────────────
def test_quality_gate_evidence_is_recorded_by_the_export_and_matches_the_row(
    tmp_path: Path,
) -> None:
    """The lifecycle must persist *and* surface the same quality evidence.

    `qa_errors_count` used to be written as a literal ``0``, which reads as "a quality check ran
    and found nothing" but proves nothing of the kind. The exporter now records the gate's own
    evaluation next to the counters, and the client-facing check is derived from that record.
    """
    client, ctx = _build_delivered_package(tmp_path)
    try:
        with Session(ctx["app"].state.db_manager.engine) as session:
            rows = session.scalars(
                select(ExportDelivery).where(ExportDelivery.project_id == ctx["project_id"])
            ).all()
            assert rows
            for row in rows:
                gate = row.validation_json.get("qa_gate")
                assert isinstance(gate, dict), row.export_format
                assert gate["executed"] is True
                assert gate["source"] == "export_qa_gate"
                assert isinstance(gate["evaluated_segments"], int) and gate["evaluated_segments"] >= 0
                # The persisted counters are exactly what the gate evaluated — no literal.
                assert row.qa_errors_count == gate["blocking_errors"]
                assert row.qa_warnings_count == gate["advisory_warnings"]

        evidence = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=ctx["pm"]
        ).json()
        docx_block = _iteration_one_evidence(evidence)
        quality = next(check for check in docx_block["checks"] if check["id"] == "quality_gate")
        # Provenance is named, and the outcome follows the persisted counts.
        assert quality["recorded_in"][0] == "qa_gate"
        assert set(quality["recorded_in"]) <= {"qa_gate", "qa_errors_count", "qa_warnings_count"}
        assert quality["observations"]["segments_evaluated"] > 0
        if quality["status"] == "passed":
            assert quality["observations"]["blocking_issues"] == 0
            assert quality["observations"]["advisory_findings"] == 0
        else:
            assert quality["status"] in {"warning", "failed"}
            assert quality["observations"]["blocking_issues"] > 0 or (
                quality["observations"]["advisory_findings"] > 0
            )
        assert quality["status"] != "unavailable"

        # The manifest carries the identical verdict for the same deliverable.
        manifest = client.get(
            f"/api/v1/delivery-packages/{ctx['package_id']}/manifest", headers=ctx["pm"]
        ).json()
        manifest_quality = next(
            check
            for check in manifest["documents"][0]["validation_evidence"]["checks"]
            if check["id"] == "quality_gate"
        )
        assert manifest_quality == quality
    finally:
        client.__exit__(None, None, None)


def test_quality_check_is_unavailable_when_the_gate_record_is_absent(tmp_path: Path) -> None:
    """Rows written before the correction carry counters but no gate record.

    Zero counters must not be upgraded to a passed quality check: the delivery has no record that
    a quality evaluation happened, so the honest answer is "not recorded".
    """
    client, ctx = _build_delivered_package(tmp_path, db_name="phase14_legacy_quality.db")
    try:
        with Session(ctx["app"].state.db_manager.engine) as session:
            rows = session.scalars(
                select(ExportDelivery).where(ExportDelivery.project_id == ctx["project_id"])
            ).all()
            assert rows
            for row in rows:
                report = dict(row.validation_json)
                report.pop("qa_gate", None)
                row.validation_json = report
                row.qa_errors_count = 0
                row.qa_warnings_count = 0
            session.commit()

        evidence = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=ctx["pm"]
        ).json()
        for document in evidence["documents"]:
            block = document["evidence"]
            quality = next(
                check for check in block["checks"] if check["id"] == "quality_gate"
            )
            assert quality["status"] == "unavailable"
            assert "recorded_in" not in quality
            # No other check is affected: the correction is scoped to the quality claim.
            assert quality["id"] not in {
                check["id"] for check in block["checks"] if check["status"] == "passed"
            }
        # Nothing about the missing quality evidence can turn the package green on its own.
        assert evidence["overall_status"] in {"unavailable", "skipped"} or (
            evidence["summary"]["counts"]["failed"] == 0
        )
    finally:
        client.__exit__(None, None, None)


def test_a_recorded_quality_warning_survives_without_gate_provenance(tmp_path: Path) -> None:
    """A genuinely recorded advisory finding is positive evidence and is never dropped."""
    client, ctx = _build_delivered_package(tmp_path, db_name="phase14_quality_warning.db")
    try:
        with Session(ctx["app"].state.db_manager.engine) as session:
            row = session.scalar(
                select(ExportDelivery).where(
                    ExportDelivery.project_id == ctx["project_id"],
                    ExportDelivery.export_format != "xliff12",
                )
            )
            assert row is not None
            report = dict(row.validation_json)
            report.pop("qa_gate", None)
            row.validation_json = report
            row.qa_errors_count = 0
            row.qa_warnings_count = 2
            session.commit()

        evidence = client.get(
            f"/api/v1/handover/deliveries/{ctx['package_id']}/evidence", headers=ctx["pm"]
        ).json()
        quality = next(
            check
            for check in _iteration_one_evidence(evidence)["checks"]
            if check["id"] == "quality_gate"
        )
        assert quality["status"] == "warning"
        assert quality["observations"]["advisory_findings"] == 2
        assert quality["recorded_in"] == ["qa_errors_count", "qa_warnings_count"]
    finally:
        client.__exit__(None, None, None)


def _user_id(app: Any, email: str) -> str:
    with Session(app.state.db_manager.engine) as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None, email
        return user.id
