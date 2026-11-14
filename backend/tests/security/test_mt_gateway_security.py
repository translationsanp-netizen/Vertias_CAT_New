"""Phase 5 security suite — MT/LLM gateway authorization, isolation, and boundaries.

Covers: endpoint authentication, cross-tenant isolation, provider-secret redaction,
payload/batch limits, prompt-injection containment, provider-output validation,
approved-human-translation overwrite protection, project-config authorization, and
usage-scope enforcement. No network I/O and no real credentials are used.
"""

from __future__ import annotations

import io
from pathlib import Path

from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Organisation, User
from app.main import create_app
from app.mt.base import (
    MtProviderAdapter,
    MtProviderCapabilities,
    MtProviderHealth,
    MtTranslateRequest,
    MtTranslateResult,
    MtUsageMetadata,
)
from app.security.auth import hash_password

SECRET_KEY = "sk-live-SENSITIVE-MT-KEY-9f2a1b"


def _make_settings(tmp_path: Path, name: str = "mt_sec.db", **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": f"sqlite:///{(tmp_path / name).as_posix()}",
        "storage_root": tmp_path / f"store_{name}",
        "environment": "test",
        "render_worker_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _upload_tagged_doc(client: TestClient, project_id: str) -> tuple[str, list[dict]]:
    doc = PythonDocx()
    doc.add_heading("Security Fixture", level=1)
    p = doc.add_paragraph()
    p.add_run("Segment with ")
    r = p.add_run("bold protected content")
    r.bold = True
    p.add_run(" and tail.")
    doc.add_paragraph("Second plain segment.")
    doc.add_paragraph("Third plain segment.")
    buf = io.BytesIO()
    doc.save(buf)
    up = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={
            "file": (
                "mt_security.docx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]
    segs = client.get(f"/api/v1/documents/{doc_id}/segments").json()["items"]
    return doc_id, segs


def _create_project(
    client: TestClient,
    name: str = "MT Security",
    *,
    default_translator_id: str | None = None,
) -> str:
    res = client.post(
        "/api/v1/projects",
        json={
            "name": name,
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": default_translator_id,
        },
    )
    assert res.status_code in (200, 201), res.text
    return res.json()["id"]


class _FakeAdapter(MtProviderAdapter):
    """Test double with configurable output / capabilities."""

    def __init__(
        self,
        provider_id: str = "fake",
        *,
        output: str | None = None,
        pairs=None,
        models: tuple[str, ...] = ("fake-v1",),
    ) -> None:
        self._id = provider_id
        self._output = output
        self._pairs = pairs
        self._models = models

    @property
    def provider_id(self) -> str:
        return self._id

    def capabilities(self) -> MtProviderCapabilities:
        return MtProviderCapabilities(
            provider_id=self._id,
            display_name="Fake",
            provider_kind="mock",
            models=self._models,
            supported_pairs=self._pairs,
            supports_batch=True,
            supports_usage_metadata=False,
            requires_network=False,
            enabled=True,
            configured=True,
        )

    def health(self) -> MtProviderHealth:
        return MtProviderHealth(
            provider_id=self._id,
            status="healthy",
            detail="fake",
            latency_ms=0,
            checked_at="2026-01-01T00:00:00+00:00",
        )

    def translate(self, request: MtTranslateRequest) -> MtTranslateResult:
        text = self._output if self._output is not None else request.source_text
        return MtTranslateResult(
            translated_text=text,
            provider_id=self._id,
            model_id=request.model_id or self._models[0],
            usage=MtUsageMetadata(),
            latency_ms=1,
        )


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


def test_mt_endpoints_require_authentication(tmp_path: Path) -> None:
    settings = _make_settings(
        tmp_path,
        "mt_auth.db",
        require_authenticated_session=True,
        allow_dev_actor_header=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = None  # unknown ids must still not leak past auth
        probes = [
            ("GET", "/api/v1/mt/providers"),
            ("POST", "/api/v1/mt/providers/mock/health"),
            ("GET", "/api/v1/mt/usage"),
            ("POST", "/api/v1/segments/seg-1/mt/translate", {}),
            ("POST", "/api/v1/documents/doc-1/mt/batch", {"mode": "suggest"}),
            ("GET", "/api/v1/projects/proj-1/mt-config"),
            ("PUT", "/api/v1/projects/proj-1/mt-config", {"enabled": False}),
        ]
        for probe in probes:
            method, path, *body = probe
            if method == "GET":
                res = client.get(path)
            elif method == "PUT":
                res = client.put(path, json=body[0])
            else:
                res = client.post(path, json=body[0] if body else {})
            assert res.status_code in (401, 403), (path, res.status_code, res.text)
            assert res.json().get("error_code") in {
                "AUTHORIZATION_DENIED",
                "AUTHENTICATION_REQUIRED",
            } or res.json().get("detail"), (path, res.text)
        _ = project_id


# ---------------------------------------------------------------------------
# Cross-tenant isolation
# ---------------------------------------------------------------------------


def test_cross_tenant_mt_requests_fail_closed(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_tenant.db")
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Tenant A Project")
        _doc_id, segs = _upload_tagged_doc(client, project_id)
        segment_id = segs[0]["id"]

        # Seed Tenant B translator directly in the database.
        with Session(app.state.db_manager.engine) as db:
            org_b = Organisation(name="Tenant B MT Org", slug="tenant-b-mt")
            db.add(org_b)
            db.flush()
            translator_b = User(
                organisation_id=org_b.id,
                email="tr@tenant-b-mt.local",
                display_name="Tenant B Translator",
                role="translator",
                password_hash=hash_password("TenantBmt!2026"),
                is_active=True,
            )
            db.add(translator_b)
            db.commit()
            translator_b_id = translator_b.id

        hdr = {"X-TMU-Actor-Id": translator_b_id}

        # Single-segment suggestion: 404, no oracle about segment existence.
        res = client.post(f"/api/v1/segments/{segment_id}/mt/translate", headers=hdr, json={})
        assert res.status_code == 404
        assert res.json()["error_code"] == "RESOURCE_NOT_FOUND"

        # Batch: document is invisible to Tenant B.
        res = client.post(
            f"/api/v1/documents/{_doc_id}/mt/batch", headers=hdr, json={"mode": "suggest"}
        )
        assert res.status_code == 404

        # Project MT config: invisible project.
        res = client.get(f"/api/v1/projects/{project_id}/mt-config", headers=hdr)
        assert res.status_code == 404
        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=hdr,
            json={"provider_id": "mock", "enabled": True},
        )
        assert res.status_code == 404

        # Usage scoped to Tenant A's project is invisible.
        res = client.get(f"/api/v1/mt/usage?project_id={project_id}", headers=hdr)
        assert res.status_code == 404

        # Tenant A can still use the gateway (control).
        ok = client.post(f"/api/v1/segments/{segment_id}/mt/translate", json={})
        assert ok.status_code == 200


# ---------------------------------------------------------------------------
# Provider secret hygiene
# ---------------------------------------------------------------------------


def test_provider_secrets_never_serialized(tmp_path: Path) -> None:
    settings = _make_settings(
        tmp_path,
        "mt_secret.db",
        mt_openai_base_url="https://llm.internal.test/v1",
        mt_openai_api_key=SECRET_KEY,
        mt_openai_model="test-model",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        project_id = _create_project(client, "Secret Hygiene")
        _doc_id, segs = _upload_tagged_doc(client, project_id)

        # 1. Provider catalog must not expose the key.
        res = client.get("/api/v1/mt/providers")
        assert res.status_code == 200
        body = res.text
        assert SECRET_KEY not in body
        openai_entry = next(
            p for p in res.json()["providers"] if p["provider_id"] == "openai-compatible"
        )
        assert openai_entry["configured"] is True
        assert openai_entry["health"]["status"] == "not_probed"

        # 2. Health probe failing with 401 must not echo the key.
        adapter = app.state.mt_gateway.registry.get("openai-compatible")

        def denied_get(url, headers, timeout, max_bytes):
            from app.mt.http_json import MtHttpError

            raise MtHttpError(kind="http", message="denied", status=401, body_snippet="{}")

        adapter._get_json = denied_get  # type: ignore[method-assign]
        res = client.post("/api/v1/mt/providers/openai-compatible/health")
        assert res.status_code == 200
        assert SECRET_KEY not in res.text
        assert res.json()["status"] in {"unavailable", "degraded"}

        # 3. A failing translate through the real adapter must not echo the key.
        def denied_post(url, payload, headers, timeout, max_bytes):
            from app.mt.http_json import MtHttpError

            assert headers.get("Authorization") == f"Bearer {SECRET_KEY}"  # sent outbound
            raise MtHttpError(kind="http", message="denied", status=401, body_snippet="{}")

        adapter._post_json = denied_post  # type: ignore[method-assign]
        res = client.post(
            f"/api/v1/segments/{segs[0]['id']}/mt/translate",
            json={"provider_id": "openai-compatible"},
        )
        assert res.status_code == 502
        assert res.json()["error_code"] == "MT_PROVIDER_AUTH_FAILED"
        assert SECRET_KEY not in res.text

        # 4. Usage rows record metadata only — never the key nor source text.
        with Session(app.state.db_manager.engine) as db:
            from app.db.models import MtUsageEvent

            rows = db.scalars(select(MtUsageEvent)).all()
            assert rows, "failed provider call must be recorded"
            for row in rows:
                dump = str(row.__dict__)
                assert SECRET_KEY not in dump
                assert segs[0]["source_text"] not in dump


# ---------------------------------------------------------------------------
# Payload & batch limits
# ---------------------------------------------------------------------------


def test_segment_payload_limit_returns_structured_413(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_payload.db", mt_max_text_chars=5)
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "Payload Limit")
        _doc_id, segs = _upload_tagged_doc(client, project_id)
        res = client.post(f"/api/v1/segments/{segs[0]['id']}/mt/translate", json={})
        assert res.status_code == 413
        assert res.json()["error_code"] == "MT_TEXT_TOO_LARGE"
        assert res.json()["diagnostics"]["max_text_chars"] == 5


def test_batch_segment_limit_returns_structured_413(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_batchcap.db", mt_max_batch_segments=2)
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "Batch Limit")
        _doc_id, segs = _upload_tagged_doc(client, project_id)
        assert len(segs) >= 3
        res = client.post(
            f"/api/v1/documents/{_doc_id}/mt/batch",
            json={"mode": "suggest", "segment_ids": [s["id"] for s in segs[:3]]},
        )
        assert res.status_code == 413
        assert res.json()["error_code"] == "MT_BATCH_LIMIT_EXCEEDED"


# ---------------------------------------------------------------------------
# Provider output validation (untrusted provider content)
# ---------------------------------------------------------------------------


def test_corrupted_provider_output_is_rejected_without_echoing_text(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_output.db")
    app = create_app(settings)
    poisoned = "POISONED-OUTPUT-CANNOT-LEAK-INTO-CAT"
    app.state.mt_gateway.registry.register(
        _FakeAdapter("poison", output=poisoned, models=("poison-v1",))
    )

    with TestClient(app) as client:
        project_id = _create_project(client, "Output Validation")
        _doc_id, segs = _upload_tagged_doc(client, project_id)
        tagged = next(s for s in segs if "<g1>" in s["source_text"])

        res = client.post(
            f"/api/v1/segments/{tagged['id']}/mt/translate",
            json={"provider_id": "poison"},
        )
        assert res.status_code == 422
        assert res.json()["error_code"] == "MT_VALIDATION_FAILED"
        # The fabricated translation must not appear anywhere in the response.
        assert poisoned not in res.text

        # A token-mangling provider (drops protection tokens) is also rejected.
        masked_source = tagged["source_text"]
        app.state.mt_gateway.registry.unregister("poison")
        app.state.mt_gateway.registry.register(
            _FakeAdapter("mangler", output="\u27e6T99\u27e7 broken", models=("m-v1",))
        )
        res = client.post(
            f"/api/v1/segments/{tagged['id']}/mt/translate",
            json={"provider_id": "mangler"},
        )
        assert res.status_code == 422
        assert res.json()["error_code"] == "MT_VALIDATION_FAILED"
        assert "\u27e6T99\u27e7" not in res.text
        _ = masked_source


# ---------------------------------------------------------------------------
# Approved human translations are never overwritten by MT
# ---------------------------------------------------------------------------


def test_mt_origin_cannot_overwrite_approved_human_translation(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_overwrite.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "Overwrite Guard")
        _doc_id, segs = _upload_tagged_doc(client, project_id)
        seg = segs[0]

        # Human confirms the segment.
        res = client.put(
            f"/api/v1/segments/{seg['id']}/target",
            json={
                "target_text": "انسانی ترجمه تایید شده",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "human-confirm-1",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text
        rev_no = res.json()["segment"]["current_revision_no"]

        # origin='mt' must never overwrite the approved translation.
        res = client.put(
            f"/api/v1/segments/{seg['id']}/target",
            json={
                "target_text": "MT SHOULD NOT WIN",
                "status": "draft",
                "based_on_revision_no": rev_no,
                "idempotency_key": "mt-overwrite-attempt",
                "origin": "mt",
            },
        )
        assert res.status_code == 409
        assert res.json()["error_code"] == "MT_OVERWRITE_PROTECTED"

        # Human origin remains allowed (guard is origin-scoped).
        res = client.put(
            f"/api/v1/segments/{seg['id']}/target",
            json={
                "target_text": "انسانی ویرایش جدید",
                "status": "confirmed",
                "based_on_revision_no": rev_no,
                "idempotency_key": "human-edit-2",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text
        assert "MT SHOULD NOT WIN" not in res.json()["segment"]["target_text"]


# ---------------------------------------------------------------------------
# Project configuration authorization
# ---------------------------------------------------------------------------


def test_project_mt_config_requires_project_management_role(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_cfgauth.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(
            client, "Config Auth", default_translator_id=settings.default_translator_id
        )
        translator_hdr = {"X-TMU-Actor-Id": settings.default_translator_id}
        pm_hdr = {"X-TMU-Actor-Id": settings.default_pm_id}

        # Translator: read allowed (project access), write denied.
        res = client.get(f"/api/v1/projects/{project_id}/mt-config", headers=translator_hdr)
        assert res.status_code == 200
        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=translator_hdr,
            json={"provider_id": "mock", "enabled": True},
        )
        assert res.status_code == 403

        # PM: allowed; unknown provider and unknown model rejected with 422.
        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=pm_hdr,
            json={"provider_id": "does-not-exist", "enabled": True},
        )
        assert res.status_code == 422
        assert res.json()["error_code"] == "MT_PROVIDER_NOT_CONFIGURED"

        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=pm_hdr,
            json={"provider_id": "mock", "model_id": "unknown-model", "enabled": True},
        )
        assert res.status_code == 422

        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=pm_hdr,
            json={"provider_id": "mock", "model_id": "mock-v1", "enabled": True},
        )
        assert res.status_code == 200
        assert res.json()["provider_id"] == "mock"


def test_project_mt_kill_switch_blocks_requests(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_killswitch.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(client, "Kill Switch")
        _doc_id, segs = _upload_tagged_doc(client, project_id)
        pm_hdr = {"X-TMU-Actor-Id": settings.default_pm_id}

        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=pm_hdr,
            json={"enabled": False},
        )
        assert res.status_code == 200

        res = client.post(f"/api/v1/segments/{segs[0]['id']}/mt/translate", json={})
        assert res.status_code == 409
        assert res.json()["error_code"] == "MT_PROVIDER_NOT_CONFIGURED"


# ---------------------------------------------------------------------------
# Usage visibility scoping
# ---------------------------------------------------------------------------


def test_usage_visibility_requires_project_scope_for_non_managers(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_usage_scope.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id = _create_project(
            client, "Usage Scope", default_translator_id=settings.default_translator_id
        )
        _doc_id, segs = _upload_tagged_doc(client, project_id)
        assert client.post(
            f"/api/v1/segments/{segs[0]['id']}/mt/translate", json={}
        ).status_code == 200

        translator_hdr = {"X-TMU-Actor-Id": settings.default_translator_id}
        # Unfiltered org-wide usage is management-only.
        res = client.get("/api/v1/mt/usage", headers=translator_hdr)
        assert res.status_code == 403
        # Project-scoped usage is visible to project members.
        res = client.get(f"/api/v1/mt/usage?project_id={project_id}", headers=translator_hdr)
        assert res.status_code == 200
        assert len(res.json()["items"]) >= 1
        # Admin (default actor) can read org-wide usage.
        res = client.get("/api/v1/mt/usage")
        assert res.status_code == 200


# ---------------------------------------------------------------------------
# Remediation — provider health-probe authorization (management roles only)
# ---------------------------------------------------------------------------


def test_provider_health_probe_requires_management_role(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_health_authz.db")
    app = create_app(settings)
    with TestClient(app) as client:
        translator_hdr = {"X-TMU-Actor-Id": settings.default_translator_id}
        reviewer_hdr = {"X-TMU-Actor-Id": settings.default_reviewer_id}
        pm_hdr = {"X-TMU-Actor-Id": settings.default_pm_id}

        # Non-management roles are denied (403) — authenticated but not authorized.
        for hdr in (translator_hdr, reviewer_hdr):
            res = client.post("/api/v1/mt/providers/mock/health", headers=hdr)
            assert res.status_code == 403, (hdr, res.status_code, res.text)
            assert res.json()["error_code"] == "AUTHORIZATION_DENIED"

        # PM and admin may probe.
        res = client.post("/api/v1/mt/providers/mock/health", headers=pm_hdr)
        assert res.status_code == 200, res.text
        assert res.json()["status"] == "healthy"

        res = client.post("/api/v1/mt/providers/mock/health")  # default admin actor
        assert res.status_code == 200, res.text
        assert res.json()["status"] == "healthy"

        # Unauthenticated (hardened settings) is still 401 before any role check.
        hardened = _make_settings(
            tmp_path,
            "mt_health_authz2.db",
            require_authenticated_session=True,
            allow_dev_actor_header=False,
        )
        hard_app = create_app(hardened)
        with TestClient(hard_app) as anonymous:
            res = anonymous.post("/api/v1/mt/providers/mock/health")
            assert res.status_code == 401

        # The authenticated catalog listing remains available to ordinary members.
        res = client.get("/api/v1/mt/providers", headers=translator_hdr)
        assert res.status_code == 200


# ---------------------------------------------------------------------------
# Remediation — project-pinned model authorization (P1)
# ---------------------------------------------------------------------------


def test_project_pinned_model_authorization_and_policy(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, "mt_model_authz.db")
    app = create_app(settings)
    app.state.mt_gateway.registry.register(
        _FakeAdapter("multi", models=("m-one", "m-two"))
    )
    with TestClient(app) as client:
        project_id = _create_project(
            client, "Model Authorization", default_translator_id=settings.default_translator_id
        )
        _doc_id, segs = _upload_tagged_doc(client, project_id)
        sid = segs[0]["id"]
        pm_hdr = {"X-TMU-Actor-Id": settings.default_pm_id}
        translator_hdr = {"X-TMU-Actor-Id": settings.default_translator_id}

        # PM pins provider + model.
        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=pm_hdr,
            json={"provider_id": "multi", "model_id": "m-one", "enabled": True},
        )
        assert res.status_code == 200, res.text

        # 1) Deterministic default: no request model -> the pinned model is used.
        res = client.post(f"/api/v1/segments/{sid}/mt/translate", json={})
        assert res.status_code == 200, res.text
        assert res.json()["suggestion"]["model_id"] == "m-one"
        assert res.json()["suggestion"]["provider_id"] == "multi"

        # 1) Translator cannot override the pinned model.
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers=translator_hdr,
            json={"model_id": "m-two"},
        )
        assert res.status_code == 403, res.text
        assert res.json()["error_code"] == "AUTHORIZATION_DENIED"
        assert res.json()["diagnostics"]["project_model_id"] == "m-one"

        # 1) Requesting the pinned model explicitly is allowed for translators.
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers=translator_hdr,
            json={"model_id": "m-one"},
        )
        assert res.status_code == 200, res.text
        assert res.json()["suggestion"]["model_id"] == "m-one"

        # 2) PM/admin may override the pinned model (still provider-validated).
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers=pm_hdr,
            json={"model_id": "m-two"},
        )
        assert res.status_code == 200, res.text
        assert res.json()["suggestion"]["model_id"] == "m-two"

        # 3) Unknown/disallowed model ids fail safely (422), even for admins.
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers=pm_hdr,
            json={"model_id": "ghost-model"},
        )
        assert res.status_code == 422, res.text
        assert res.json()["error_code"] == "MT_PROVIDER_NOT_CONFIGURED"
        assert res.json()["diagnostics"]["reason"] == "model_not_allowed"

        # 3) Config-time validation rejects disallowed models too.
        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=pm_hdr,
            json={"provider_id": "multi", "model_id": "ghost-model", "enabled": True},
        )
        assert res.status_code == 422

        # Batch requests follow the same pinned-model policy.
        res = client.post(
            f"/api/v1/documents/{_doc_id}/mt/batch",
            headers=translator_hdr,
            json={"mode": "suggest", "model_id": "m-two"},
        )
        assert res.status_code == 403, res.text
        res = client.post(
            f"/api/v1/documents/{_doc_id}/mt/batch",
            headers=translator_hdr,
            json={"mode": "suggest"},
        )
        assert res.status_code == 200, res.text
        assert res.json()["model_id"] == "m-one"
