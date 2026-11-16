"""Phase 5 integration suite — Argos Translate offline provider through the gateway.

Proves the additive nature of the Argos integration: routing precedence, project
pinning, authorization, tag/placeholder protection, usage attribution, fallback
policy, batching and human-work protection are all the *existing* gateway code
paths. The offline engine is replaced by an injected fake runtime, so no model,
no network and no ``argostranslate`` installation is required.
"""

from __future__ import annotations

import io
from pathlib import Path

from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import MtUsageEvent, Segment
from app.main import create_app
from app.mt.argos_provider import (
    MODEL_ID_PREFIX,
    ArgosPackageRecord,
    ArgosTranslateProvider,
)
from tests.unit.test_mt_argos_provider import FakeArgosRuntime


def _settings(tmp_path: Path, name: str = "argos_wf.db", **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": f"sqlite:///{(tmp_path / name).as_posix()}",
        "storage_root": tmp_path / f"store_{name}",
        "environment": "test",
        "render_worker_enabled": False,
        "mt_max_retries": 0,
        "mt_retry_backoff_seconds": 0.0,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _install_fake_argos(app, runtime: FakeArgosRuntime, **provider_overrides: object) -> None:
    """Swap the (self-disabled) real adapter for a fake-engine-backed one."""
    registry = app.state.mt_gateway.registry
    registry.unregister("argos")
    registry.register(
        ArgosTranslateProvider(runtime=runtime, **provider_overrides)  # type: ignore[arg-type]
    )


def _seed_document(app, client: TestClient) -> tuple[str, str, list[dict]]:
    res = client.post(
        "/api/v1/projects",
        json={
            "name": "Argos Offline Workflow",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": app.state.settings.default_translator_id,
        },
    )
    assert res.status_code in (200, 201), res.text
    project_id = res.json()["id"]

    doc = PythonDocx()
    doc.add_heading("Argos Offline Fixture", level=1)
    p = doc.add_paragraph()
    p.add_run("Tagged segment with ")
    p.add_run("bold term")
    p.runs[-1].bold = True
    p.add_run(" inside.")
    doc.add_paragraph("Second plain segment.")
    doc.add_paragraph("Third plain segment.")
    buf = io.BytesIO()
    doc.save(buf)
    up = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={
            "file": (
                "argos_offline.docx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201, up.text
    document_id = up.json()["id"]
    segments = client.get(f"/api/v1/documents/{document_id}/segments").json()["items"]
    assert len(segments) >= 3
    return project_id, document_id, segments


def _usage_rows(app) -> list[MtUsageEvent]:
    with Session(app.state.db_manager.engine) as db:
        return list(db.scalars(select(MtUsageEvent)).all())


def _pin(client: TestClient, project_id: str, settings: Settings, **payload: object) -> None:
    res = client.put(
        f"/api/v1/projects/{project_id}/mt-config",
        headers={"X-TMU-Actor-Id": settings.default_pm_id},
        json={"provider_id": "argos", "enabled": True, **payload},
    )
    assert res.status_code == 200, res.text


# ---------------------------------------------------------------------------
# Catalog honesty (dependency absent)
# ---------------------------------------------------------------------------


def test_catalog_reports_argos_honestly_without_the_optional_dependency(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, "argos_catalog.db")
    app = create_app(settings)
    with TestClient(app) as client:
        catalog = client.get("/api/v1/mt/providers").json()
        assert catalog["default_provider"] == "mock"  # unchanged default
        by_id = {p["provider_id"]: p for p in catalog["providers"]}
        argos = by_id["argos"]
        assert argos["requires_network"] is False
        assert argos["enabled"] is False and argos["configured"] is False
        assert argos["models"] == []
        assert argos["supported_pairs"] == []  # no fabricated language coverage
        assert "not installed" in argos["detail"]
        # Local providers are health-checked inline (no network probe needed).
        assert argos["health"]["status"] == "unavailable"

        probe = client.post("/api/v1/mt/providers/argos/health").json()
        assert probe["status"] == "unavailable"

        # Existing providers are untouched.
        assert by_id["mock"]["enabled"] is True
        assert by_id["mock"]["supported_pairs"] == "any"
        assert by_id["openai-compatible"]["configured"] is False
        assert by_id["libretranslate"]["configured"] is False


def test_base_class_default_pair_check_is_unchanged() -> None:
    """The new ``supports_pair`` hook keeps declared-capability semantics for all
    pre-existing adapters (only adapters that override it change anything)."""
    from app.mt.mock_provider import MockMtProvider

    mock = MockMtProvider()
    assert mock.supports_pair("en-US", "fa-AF") is True  # supported_pairs=None => any
    assert mock.supports_pair("ps", "ar") is True


def test_pinning_argos_when_unavailable_is_rejected_at_config_time(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "argos_pin_unavailable.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id, _document_id, segments = _seed_document(app, client)
        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers={"X-TMU-Actor-Id": settings.default_pm_id},
            json={"provider_id": "argos", "enabled": True},
        )
        assert res.status_code == 422, res.text
        assert res.json()["error_code"] == "MT_PROVIDER_NOT_CONFIGURED"

        # The project keeps working through the default provider.
        res = client.post(f"/api/v1/segments/{segments[0]['id']}/mt/translate", json={})
        assert res.status_code == 200
        assert res.json()["suggestion"]["provider_id"] == "mock"


# ---------------------------------------------------------------------------
# Successful offline translation through the existing orchestration
# ---------------------------------------------------------------------------


def test_argos_suggestion_preserves_tags_and_records_usage(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "argos_ok.db")
    app = create_app(settings)
    runtime = FakeArgosRuntime([ArgosPackageRecord(from_code="en", to_code="fa")])
    _install_fake_argos(app, runtime)
    with TestClient(app) as client:
        project_id, document_id, segments = _seed_document(app, client)
        _pin(client, project_id, settings)
        tagged = next(s for s in segments if "<g1>" in s["source_text"])

        res = client.post(f"/api/v1/segments/{tagged['id']}/mt/translate", json={})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["suggestion"]["provider_id"] == "argos"
        assert body["suggestion"]["model_id"] == f"{MODEL_ID_PREFIX}en->fa"
        assert body["suggestion"]["origin"] == "mt"
        assert body["suggestion"]["fallback_from"] is None
        # Masking/restoration is the gateway's: inline tags survive the engine.
        assert "<g1>" in body["suggestion"]["text"]
        assert "</g1>" in body["suggestion"]["text"]
        assert body["usage"]["protected_tags"] == 2

        # The engine received masked text only (no literal tags).
        assert all("<g1>" not in call[0] for call in runtime.calls)
        assert runtime.calls[0][1:] == ("en", "fa")

        rows = _usage_rows(app)
        assert len(rows) == 1
        assert rows[0].provider_id == "argos"
        assert rows[0].model_id == f"{MODEL_ID_PREFIX}en->fa"
        assert rows[0].project_id == project_id and rows[0].document_id == document_id
        assert rows[0].status == "succeeded" and rows[0].provider_calls == 1

        # Cached repeat keeps the offline provider attribution and costs nothing.
        again = client.post(f"/api/v1/segments/{tagged['id']}/mt/translate", json={})
        assert again.status_code == 200
        assert again.json()["cached"] is True
        assert again.json()["suggestion"]["provider_id"] == "argos"
        rows = _usage_rows(app)
        assert rows[-1].provider_calls == 0

        usage = client.get(f"/api/v1/mt/usage?project_id={project_id}").json()
        assert usage["totals"]["requests"] == 2
        assert usage["totals"]["provider_calls"] == 1
        assert usage["items"][0]["provider_id"] == "argos"


def test_argos_engine_failure_is_typed_and_does_not_leak_content(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "argos_fail.db")
    app = create_app(settings)
    runtime = FakeArgosRuntime(
        [ArgosPackageRecord(from_code="en", to_code="fa")],
        error=RuntimeError("engine blew up"),
    )
    _install_fake_argos(app, runtime)
    with TestClient(app) as client:
        project_id, _document_id, segments = _seed_document(app, client)
        _pin(client, project_id, settings)
        source_text = segments[0]["source_text"]

        res = client.post(f"/api/v1/segments/{segments[0]['id']}/mt/translate", json={})
        assert res.status_code == 502, res.text
        payload = res.json()
        assert payload["error_code"] == "MT_PROVIDER_ERROR"
        assert payload["diagnostics"]["reason"] == "translation_failed"
        assert payload["diagnostics"]["error_type"] == "RuntimeError"
        assert source_text not in res.text
        assert "engine blew up" not in res.text

        rows = _usage_rows(app)
        assert len(rows) == 1 and rows[0].status == "failed"
        assert rows[0].provider_id == "argos"


def test_argos_invalid_protected_token_fails_closed_without_echo(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "argos_tokens.db")
    app = create_app(settings)
    # The engine "invents" a protection token: restoration must reject, never repair.
    runtime = FakeArgosRuntime(
        [ArgosPackageRecord(from_code="en", to_code="fa")],
        output="\u27e6T9\u27e7 fabricated",
    )
    _install_fake_argos(app, runtime)
    with TestClient(app) as client:
        project_id, _document_id, segments = _seed_document(app, client)
        _pin(client, project_id, settings)
        tagged = next(s for s in segments if "<g1>" in s["source_text"])

        res = client.post(f"/api/v1/segments/{tagged['id']}/mt/translate", json={})
        assert res.status_code == 422, res.text
        assert res.json()["error_code"] == "MT_VALIDATION_FAILED"
        assert "fabricated" not in res.text


def test_argos_missing_pair_is_reported_as_unsupported(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "argos_pair.db")
    app = create_app(settings)
    # Installed models cover en->ps only; the project is en-US -> fa-AF.
    runtime = FakeArgosRuntime([ArgosPackageRecord(from_code="en", to_code="ps")])
    _install_fake_argos(app, runtime)
    with TestClient(app) as client:
        project_id, _document_id, segments = _seed_document(app, client)
        _pin(client, project_id, settings)

        res = client.post(f"/api/v1/segments/{segments[0]['id']}/mt/translate", json={})
        assert res.status_code == 422, res.text
        assert res.json()["error_code"] == "MT_UNSUPPORTED_LANGUAGE_PAIR"
        assert res.json()["diagnostics"]["reason"] == "unsupported_language_pair"
        assert runtime.calls == []  # engine never invoked for an unsupported pair


# ---------------------------------------------------------------------------
# Governance: pinning, authorization, batching, fallback
# ---------------------------------------------------------------------------


def test_translator_cannot_bypass_a_project_argos_pin(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "argos_pin_authz.db")
    app = create_app(settings)
    _install_fake_argos(
        app, FakeArgosRuntime([ArgosPackageRecord(from_code="en", to_code="fa")])
    )
    with TestClient(app) as client:
        project_id, _document_id, segments = _seed_document(app, client)
        _pin(client, project_id, settings)
        sid = segments[0]["id"]
        translator_hdr = {"X-TMU-Actor-Id": settings.default_translator_id}

        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers=translator_hdr,
            json={"provider_id": "mock"},
        )
        assert res.status_code == 403, res.text
        assert res.json()["error_code"] == "AUTHORIZATION_DENIED"

        # PM may override the pin (routing precedence unchanged).
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers={"X-TMU-Actor-Id": settings.default_pm_id},
            json={"provider_id": "mock"},
        )
        assert res.status_code == 200, res.text
        assert res.json()["suggestion"]["provider_id"] == "mock"

        # Translators may still use the pinned provider.
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate", headers=translator_hdr, json={}
        )
        assert res.status_code == 200, res.text
        assert res.json()["suggestion"]["provider_id"] == "argos"


def test_argos_model_pinning_and_policy(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "argos_model.db")
    app = create_app(settings)
    _install_fake_argos(
        app,
        FakeArgosRuntime(
            [
                ArgosPackageRecord(from_code="en", to_code="fa"),
                ArgosPackageRecord(from_code="en", to_code="ps"),
            ]
        ),
    )
    with TestClient(app) as client:
        project_id, _document_id, segments = _seed_document(app, client)
        pm_hdr = {"X-TMU-Actor-Id": settings.default_pm_id}

        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=pm_hdr,
            json={"provider_id": "argos", "model_id": "ghost-model", "enabled": True},
        )
        assert res.status_code == 422
        assert res.json()["diagnostics"].get("reason") is None  # config-time validation

        _pin(client, project_id, settings, model_id=f"{MODEL_ID_PREFIX}en->fa")
        res = client.post(f"/api/v1/segments/{segments[0]['id']}/mt/translate", json={})
        assert res.status_code == 200, res.text
        assert res.json()["suggestion"]["model_id"] == f"{MODEL_ID_PREFIX}en->fa"


def test_argos_batch_apply_never_overwrites_human_work(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "argos_batch.db")
    app = create_app(settings)
    _install_fake_argos(
        app, FakeArgosRuntime([ArgosPackageRecord(from_code="en", to_code="fa")])
    )
    with TestClient(app) as client:
        project_id, document_id, segments = _seed_document(app, client)
        _pin(client, project_id, settings)
        # A plain (untagged) segment, so the human confirmation is not QA-blocked.
        confirmed = next(s for s in segments if "<g1>" not in s["source_text"])

        res = client.put(
            f"/api/v1/segments/{confirmed['id']}/target",
            json={
                "target_text": "انسانی ترجمه تایید شده",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "argos-human-confirm",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text

        res = client.post(
            f"/api/v1/documents/{document_id}/mt/batch", json={"mode": "apply_drafts"}
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["provider_id"] == "argos"
        assert body["counts"]["skipped"] == 1
        assert body["counts"]["applied"] >= 2

        with Session(app.state.db_manager.engine) as db:
            protected = db.scalar(select(Segment).where(Segment.id == confirmed["id"]))
            assert protected is not None
            assert protected.status == "confirmed"
            assert protected.current_target_text == "انسانی ترجمه تایید شده"

        assert {row.provider_id for row in _usage_rows(app)} == {"argos"}


def test_argos_fallback_policy_attributes_the_actual_provider(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path, "argos_fallback.db", mt_fallback_provider_ids="mock"
    )
    app = create_app(settings)
    _install_fake_argos(
        app,
        FakeArgosRuntime(
            [ArgosPackageRecord(from_code="en", to_code="fa")],
            error=RuntimeError("offline engine crashed"),
        ),
    )
    with TestClient(app) as client:
        project_id, _document_id, segments = _seed_document(app, client)
        _pin(client, project_id, settings)

        res = client.post(f"/api/v1/segments/{segments[0]['id']}/mt/translate", json={})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["suggestion"]["provider_id"] == "mock"
        assert body["suggestion"]["fallback_from"] == "argos"

        rows = _usage_rows(app)
        assert rows[-1].provider_id == "mock"
        assert rows[-1].fallback_from == "argos"
