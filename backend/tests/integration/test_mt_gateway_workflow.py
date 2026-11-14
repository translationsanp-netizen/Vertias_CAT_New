"""Phase 5 integration suite — MT/LLM gateway end-to-end CAT workflow.

Covers: provider catalog, single-segment suggestions, batch suggest/apply with human
work preservation, project provider pinning, explicit selection, usage attribution,
caching, retries/timeouts, explicit fallback policy, rate limiting, circuit breaker,
and concurrent gateway access. All providers are in-process fakes/mock — no network.
"""

from __future__ import annotations

import io
import threading
import time
from pathlib import Path

from docx import Document as PythonDocx
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import MtUsageEvent, Segment, SegmentRevision
from app.main import create_app
from app.mt.base import MtErrorKind, MtLanguagePair, MtProviderError
from tests.unit.test_mt_provider_registry import ScriptedAdapter


def _settings(tmp_path: Path, name: str = "mt_wf.db", **overrides: object) -> Settings:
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


def _seed_document(
    app, client: TestClient, *, default_translator_id: str | None = None
) -> tuple[str, str, list[dict]]:
    res = client.post(
        "/api/v1/projects",
        json={
            "name": "MT Workflow",
            "source_locale": "en-US",
            "target_locale": "fa-AF",
            "default_translator_id": default_translator_id,
        },
    )
    assert res.status_code in (200, 201), res.text
    project_id = res.json()["id"]

    doc = PythonDocx()
    doc.add_heading("MT Workflow Fixture", level=1)
    p = doc.add_paragraph()
    p.add_run("Tagged segment with ")
    r = p.add_run("bold term")
    r.bold = True
    p.add_run(" inside.")
    for i in range(2, 6):
        doc.add_paragraph(f"Plain workflow segment number {i}.")
    buf = io.BytesIO()
    doc.save(buf)
    up = client.post(
        f"/api/v1/projects/{project_id}/documents",
        files={
            "file": (
                "mt_workflow.docx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201, up.text
    document_id = up.json()["id"]
    segments = client.get(f"/api/v1/documents/{document_id}/segments").json()["items"]
    assert len(segments) >= 5
    _ = app
    return project_id, document_id, segments


def _usage_rows(app) -> list[MtUsageEvent]:
    with Session(app.state.db_manager.engine) as db:
        return list(db.scalars(select(MtUsageEvent)).all())


# ---------------------------------------------------------------------------
# Catalog & single-segment suggestions
# ---------------------------------------------------------------------------


def test_provider_catalog_and_mock_single_translate(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_catalog.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id, document_id, segments = _seed_document(app, client)

        catalog = client.get("/api/v1/mt/providers").json()
        assert catalog["default_provider"] == "mock"
        assert catalog["fallback_providers"] == []
        assert catalog["rate_limit_per_minute"] == settings.mt_rate_limit_per_minute
        by_id = {p["provider_id"]: p for p in catalog["providers"]}
        assert set(by_id) == {"mock", "openai-compatible", "libretranslate"}
        mock = by_id["mock"]
        assert mock["enabled"] and mock["configured"] and not mock["requires_network"]
        assert mock["supported_pairs"] == "any"
        assert mock["models"] == ["mock-v1"]
        assert mock["health"]["status"] == "healthy"
        # External providers are honestly reported as not configured by default.
        assert by_id["openai-compatible"]["configured"] is False
        assert by_id["libretranslate"]["configured"] is False
        assert by_id["openai-compatible"]["health"]["status"] == "not_probed"

        health = client.post("/api/v1/mt/providers/mock/health").json()
        assert health["status"] == "healthy"
        health = client.post("/api/v1/mt/providers/openai-compatible/health").json()
        assert health["status"] == "disabled"

        tagged = next(s for s in segments if "<g1>" in s["source_text"])
        res = client.post(f"/api/v1/segments/{tagged['id']}/mt/translate", json={})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["cached"] is False
        assert body["suggestion"]["origin"] == "mt"
        assert body["suggestion"]["provider_id"] == "mock"
        assert body["suggestion"]["model_id"] == "mock-v1"
        assert body["suggestion"]["fallback_from"] is None
        # Identity mock: masked text round-trips to the exact source (tags intact).
        assert body["suggestion"]["text"] == tagged["source_text"]
        assert body["usage"]["protected_tags"] == 2
        correlation_id = body["correlation_id"]
        assert len(correlation_id) == 32

        # Usage attribution row (metadata only).
        rows = _usage_rows(app)
        assert len(rows) == 1
        row = rows[0]
        assert row.correlation_id == correlation_id
        assert row.provider_id == "mock" and row.model_id == "mock-v1"
        assert row.source_locale == "en-US" and row.target_locale == "fa-AF"
        assert row.request_kind == "single" and row.status == "succeeded"
        assert row.segment_count == 1 and row.char_count == len(tagged["source_text"])
        assert row.project_id == project_id and row.document_id == document_id
        assert row.input_tokens is None and row.output_tokens is None  # mock reports none

        usage = client.get(f"/api/v1/mt/usage?project_id={project_id}").json()
        assert usage["totals"]["requests"] == 1
        assert usage["items"][0]["correlation_id"] == correlation_id


def test_cache_hit_miss_and_ttl_expiry(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_cache.db", mt_cache_ttl_seconds=1)
    app = create_app(settings)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)
        first = segments[0]["id"]
        second = segments[1]["id"]

        r1 = client.post(f"/api/v1/segments/{first}/mt/translate", json={}).json()
        assert r1["cached"] is False
        r2 = client.post(f"/api/v1/segments/{first}/mt/translate", json={}).json()
        assert r2["cached"] is True
        assert r2["suggestion"]["text"] == r1["suggestion"]["text"]
        # Different segment text -> cache miss (key includes masked content).
        r3 = client.post(f"/api/v1/segments/{second}/mt/translate", json={}).json()
        assert r3["cached"] is False

        # Only non-cached provider calls create usage rows.
        assert len(_usage_rows(app)) == 2

        time.sleep(1.1)
        r4 = client.post(f"/api/v1/segments/{first}/mt/translate", json={}).json()
        assert r4["cached"] is False  # TTL expired


# ---------------------------------------------------------------------------
# Batch suggest & apply with human-work preservation
# ---------------------------------------------------------------------------


def test_batch_suggest_and_apply_preserve_human_translations(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_batch.db")
    app = create_app(settings)
    with TestClient(app) as client:
        project_id, document_id, segments = _seed_document(app, client)
        tagged = next(s for s in segments if "<g1>" in s["source_text"])
        confirmed = segments[2]
        translated = segments[3]

        # Human work: confirm one segment, mark another 'translated'.
        res = client.put(
            f"/api/v1/segments/{confirmed['id']}/target",
            json={
                "target_text": "انسانی ترجمه تایید شده",
                "status": "confirmed",
                "based_on_revision_no": 0,
                "idempotency_key": "human-confirm-batch",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text
        res = client.put(
            f"/api/v1/segments/{translated['id']}/target",
            json={
                "target_text": "ترجمه انسانی",
                "status": "translated",
                "based_on_revision_no": 0,
                "idempotency_key": "human-translated-batch",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text

        # 1) Suggest mode: returns suggestions, persists nothing but usage.
        res = client.post(f"/api/v1/documents/{document_id}/mt/batch", json={"mode": "suggest"})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["mode"] == "suggest"
        assert body["provider_id"] == "mock"
        assert body["counts"]["suggested"] >= 5
        assert body["counts"]["applied"] == 0
        assert all(i["status"] == "suggested" for i in body["items"])
        with Session(app.state.db_manager.engine) as db:
            untouched = db.scalar(
                select(Segment).where(Segment.id == segments[0]["id"])
            )
            assert untouched is not None
            assert untouched.current_revision_no == 0
            assert untouched.current_target_text == ""
            assert untouched.status == "untranslated"

        # 2) Apply mode: drafts only for eligible segments; human work untouched.
        res = client.post(
            f"/api/v1/documents/{document_id}/mt/batch", json={"mode": "apply_drafts"}
        )
        assert res.status_code == 200, res.text
        body = res.json()
        counts = body["counts"]
        assert counts["applied"] >= 3
        assert counts["skipped"] == 2  # confirmed + translated
        assert counts["failed"] == 0

        with Session(app.state.db_manager.engine) as db:
            # Applied: origin='mt' draft revision, identity text preserved with tags.
            applied_seg = db.scalar(select(Segment).where(Segment.id == tagged["id"]))
            assert applied_seg is not None
            assert applied_seg.status == "draft"
            assert applied_seg.current_revision_no == 1
            assert applied_seg.current_target_text == tagged["source_text"]
            rev = db.scalar(
                select(SegmentRevision).where(SegmentRevision.segment_id == tagged["id"])
            )
            assert rev is not None
            assert rev.origin == "mt"
            assert rev.status == "draft"
            assert "mock" in rev.comment

            # Human confirmed segment is byte-for-byte preserved.
            confirmed_seg = db.scalar(select(Segment).where(Segment.id == confirmed["id"]))
            assert confirmed_seg is not None
            assert confirmed_seg.status == "confirmed"
            assert confirmed_seg.current_target_text == "انسانی ترجمه تایید شده"
            assert confirmed_seg.current_revision_no == 1  # only the human revision

            translated_seg = db.scalar(select(Segment).where(Segment.id == translated["id"]))
            assert translated_seg is not None
            assert translated_seg.status == "translated"
            assert translated_seg.current_target_text == "ترجمه انسانی"
            assert translated_seg.current_revision_no == 1

        # API view reflects machine provenance for the applied segment.
        segs_after = client.get(f"/api/v1/documents/{document_id}/segments").json()["items"]
        applied_view = next(s for s in segs_after if s["id"] == tagged["id"])
        assert applied_view["last_origin"] == "mt"
        confirmed_view = next(s for s in segs_after if s["id"] == confirmed["id"])
        assert confirmed_view["last_origin"] == "human"

        # Suggestion acceptance flow: single MT suggestion saved with origin='mt'.
        res = client.post(f"/api/v1/segments/{segments[4]['id']}/mt/translate", json={})
        assert res.status_code == 200
        suggestion = res.json()["suggestion"]["text"]
        current = next(s for s in segs_after if s["id"] == segments[4]["id"])
        res = client.put(
            f"/api/v1/segments/{segments[4]['id']}/target",
            json={
                "target_text": suggestion,
                "status": "draft",
                "based_on_revision_no": current["current_revision_no"],
                "idempotency_key": "mt-accept-1",
                "origin": "mt",
            },
        )
        assert res.status_code == 200, res.text
        assistance = client.get(
            f"/api/v1/segments/{segments[4]['id']}/assistance"
        ).json()
        assert assistance["revisions"][0]["origin"] == "mt"

        # Audit trail contains the batch apply event.
        audit = client.get(f"/api/v1/projects/{project_id}/audit").json()
        actions = [a["action"] for a in audit["items"]]
        assert "mt.batch_applied" in actions

        # Usage rows: one 'suggest' batch row + one 'apply' batch row so far.
        batch_rows = [r for r in _usage_rows(app) if r.request_kind == "batch"]
        assert len(batch_rows) == 2
        assert all(r.status == "succeeded" for r in batch_rows)
        assert all(r.char_count > 0 for r in batch_rows)
        assert any(r.segment_count == counts["applied"] for r in batch_rows)

        # Idempotent batch re-run: previously applied segments are now 'draft' and
        # therefore skipped unless overwrite_drafts=True.
        res = client.post(
            f"/api/v1/documents/{document_id}/mt/batch", json={"mode": "apply_drafts"}
        )
        assert res.status_code == 200
        assert res.json()["counts"]["applied"] == 0
        res = client.post(
            f"/api/v1/documents/{document_id}/mt/batch",
            json={"mode": "apply_drafts", "overwrite_drafts": True},
        )
        assert res.status_code == 200
        assert res.json()["counts"]["applied"] >= 3
        # Still never overwriting confirmed/translated segments.
        assert res.json()["counts"]["skipped"] == 2


# ---------------------------------------------------------------------------
# Routing: pin, explicit selection, unsupported pairs
# ---------------------------------------------------------------------------


def test_project_pin_and_explicit_provider_selection(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_pin.db")
    app = create_app(settings)
    app.state.mt_gateway.registry.register(ScriptedAdapter("alt", models=("alt-v1",)))
    with TestClient(app) as client:
        project_id, _document_id, segments = _seed_document(
            app, client, default_translator_id=settings.default_translator_id
        )
        pm_hdr = {"X-TMU-Actor-Id": settings.default_pm_id}
        translator_hdr = {"X-TMU-Actor-Id": settings.default_translator_id}
        sid = segments[0]["id"]

        # PM pins the project to the 'alt' provider.
        res = client.put(
            f"/api/v1/projects/{project_id}/mt-config",
            headers=pm_hdr,
            json={"provider_id": "alt", "model_id": "alt-v1", "enabled": True},
        )
        assert res.status_code == 200, res.text
        cfg = client.get(
            f"/api/v1/projects/{project_id}/mt-config", headers=pm_hdr
        ).json()
        assert cfg["provider_id"] == "alt"
        assert "alt" in cfg["available_providers"]

        # No explicit choice -> the project pin is used.
        res = client.post(f"/api/v1/segments/{sid}/mt/translate", json={})
        assert res.status_code == 200
        assert res.json()["suggestion"]["provider_id"] == "alt"

        # Translator cannot override the pin.
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers=translator_hdr,
            json={"provider_id": "mock"},
        )
        assert res.status_code == 403
        assert res.json()["error_code"] == "AUTHORIZATION_DENIED"

        # PM may override explicitly.
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers=pm_hdr,
            json={"provider_id": "mock"},
        )
        assert res.status_code == 200
        assert res.json()["suggestion"]["provider_id"] == "mock"

        # Translator explicitly selecting the pinned provider is allowed.
        res = client.post(
            f"/api/v1/segments/{sid}/mt/translate",
            headers=translator_hdr,
            json={"provider_id": "alt"},
        )
        assert res.status_code == 200
        assert res.json()["suggestion"]["provider_id"] == "alt"


def test_unsupported_language_pair_is_structured_422(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_pair.db")
    app = create_app(settings)
    app.state.mt_gateway.registry.register(
        ScriptedAdapter(
            "fr-only",
            pairs=(MtLanguagePair(source="en-US", target="fr-FR"),),
            models=("fr-v1",),
        )
    )
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)
        res = client.post(
            f"/api/v1/segments/{segments[0]['id']}/mt/translate",
            json={"provider_id": "fr-only"},
        )
        assert res.status_code == 422
        body = res.json()
        assert body["error_code"] == "MT_UNSUPPORTED_LANGUAGE_PAIR"
        assert body["diagnostics"]["source_locale"] == "en-US"
        assert body["diagnostics"]["target_locale"] == "fa-AF"


# ---------------------------------------------------------------------------
# Reliability: retries, timeouts, auth, fallback, rate limit, breaker
# ---------------------------------------------------------------------------


def test_retry_then_success_and_timeout_exhaustion(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_retry.db", mt_max_retries=1)
    app = create_app(settings)
    timeout_err = MtProviderError(
        MtErrorKind.TIMEOUT, "slow", retryable=True, provider_id="flaky"
    )
    flaky = ScriptedAdapter("flaky", script=[timeout_err])
    app.state.mt_gateway.registry.register(flaky)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)

        res = client.post(
            f"/api/v1/segments/{segments[0]['id']}/mt/translate",
            json={"provider_id": "flaky"},
        )
        assert res.status_code == 200, res.text
        assert flaky.calls == 2  # failed once, retried once

        # Persistent timeout: retries exhausted -> structured 504.
        always_slow = ScriptedAdapter(
            "always-slow",
            script=[timeout_err, timeout_err, timeout_err, timeout_err],
        )
        app.state.mt_gateway.registry.register(always_slow)
        res = client.post(
            f"/api/v1/segments/{segments[1]['id']}/mt/translate",
            json={"provider_id": "always-slow"},
        )
        assert res.status_code == 504
        assert res.json()["error_code"] == "MT_PROVIDER_TIMEOUT"
        assert always_slow.calls == 2  # 1 + 1 retry, never unbounded


def test_non_retryable_auth_failure_single_attempt(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_auth.db", mt_max_retries=5)
    app = create_app(settings)
    auth_err = MtProviderError(
        MtErrorKind.AUTH_FAILED, "denied", retryable=False, provider_id="secured"
    )
    secured = ScriptedAdapter("secured", script=[auth_err, auth_err])
    app.state.mt_gateway.registry.register(secured)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)
        res = client.post(
            f"/api/v1/segments/{segments[0]['id']}/mt/translate",
            json={"provider_id": "secured"},
        )
        assert res.status_code == 502
        assert res.json()["error_code"] == "MT_PROVIDER_AUTH_FAILED"
        assert secured.calls == 1  # no retry for non-retryable errors

        # Failed attempt is still recorded for auditability.
        failed_rows = [r for r in _usage_rows(app) if r.status == "failed"]
        assert len(failed_rows) == 1
        assert failed_rows[0].error_code == "MT_PROVIDER_AUTH_FAILED"


def test_explicit_fallback_policy_only(tmp_path: Path) -> None:
    # Without a fallback policy: primary failure is surfaced (no silent switching).
    settings = _settings(tmp_path, "wf_fb_off.db")
    app = create_app(settings)
    down = MtProviderError(
        MtErrorKind.UNAVAILABLE, "down", retryable=True, provider_id="primary"
    )
    primary = ScriptedAdapter("primary", script=[down, down])
    app.state.mt_gateway.registry.register(primary)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)
        res = client.post(
            f"/api/v1/segments/{segments[0]['id']}/mt/translate",
            json={"provider_id": "primary"},
        )
        assert res.status_code == 503
        assert res.json()["error_code"] == "MT_PROVIDER_UNAVAILABLE"

    # With an explicit fallback policy: the configured fallback is used & reported.
    settings2 = _settings(tmp_path, "wf_fb_on.db", mt_fallback_provider_ids="secondary")
    app2 = create_app(settings2)
    down2 = MtProviderError(
        MtErrorKind.UNAVAILABLE, "down", retryable=True, provider_id="primary"
    )
    primary2 = ScriptedAdapter("primary", script=[down2])
    secondary2 = ScriptedAdapter("secondary", models=("sec-v1",))
    app2.state.mt_gateway.registry.register(primary2)
    app2.state.mt_gateway.registry.register(secondary2)
    with TestClient(app2) as client2:
        _pid, _doc, segments = _seed_document(app2, client2)
        res = client2.post(
            f"/api/v1/segments/{segments[0]['id']}/mt/translate",
            json={"provider_id": "primary"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["suggestion"]["provider_id"] == "secondary"
        assert body["suggestion"]["fallback_from"] == "primary"


def test_org_rate_limit_returns_429(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_rate.db", mt_rate_limit_per_minute=2)
    app = create_app(settings)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)
        for i in range(2):
            res = client.post(
                f"/api/v1/segments/{segments[i]['id']}/mt/translate", json={}
            )
            assert res.status_code == 200, res.text
        res = client.post(f"/api/v1/segments/{segments[2]['id']}/mt/translate", json={})
        assert res.status_code == 429
        assert res.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
        assert res.json()["diagnostics"]["limit"] == 2


def test_circuit_breaker_stops_calling_open_provider(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        "wf_breaker.db",
        mt_breaker_failure_threshold=2,
        mt_breaker_cooldown_seconds=120,
    )
    app = create_app(settings)
    down = MtProviderError(
        MtErrorKind.UNAVAILABLE, "down", retryable=True, provider_id="wobbly"
    )
    wobbly = ScriptedAdapter("wobbly", script=[down, down, down, down])
    app.state.mt_gateway.registry.register(wobbly)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)

        res = client.post(
            f"/api/v1/segments/{segments[0]['id']}/mt/translate",
            json={"provider_id": "wobbly"},
        )
        assert res.status_code == 503
        assert res.json()["error_code"] == "MT_PROVIDER_UNAVAILABLE"

        res = client.post(
            f"/api/v1/segments/{segments[1]['id']}/mt/translate",
            json={"provider_id": "wobbly"},
        )
        assert res.status_code == 503

        # Breaker open: third request fails fast without touching the provider.
        res = client.post(
            f"/api/v1/segments/{segments[2]['id']}/mt/translate",
            json={"provider_id": "wobbly"},
        )
        assert res.status_code == 503
        assert res.json()["error_code"] == "MT_CIRCUIT_OPEN"
        assert wobbly.calls == 2


def test_concurrent_single_translates_are_consistent(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "wf_concurrent.db", mt_rate_limit_per_minute=10_000)
    app = create_app(settings)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)
        segment_ids = [s["id"] for s in segments[:4]]
        results: list[int] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(sid: str) -> None:
            try:
                local = TestClient(app)
                res = local.post(f"/api/v1/segments/{sid}/mt/translate", json={})
                with lock:
                    results.append(res.status_code)
            except BaseException as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(segment_ids[i % len(segment_ids)],))
            for i in range(8)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, errors[:3]
        assert results == [200] * 8
        # Every request recorded a usage row (cache key differs per segment text or
        # identical texts may cache — rows are only created for provider calls, so
        # assert at least one row exists and all recorded rows succeeded).
        rows = _usage_rows(app)
        assert rows
        assert all(r.status == "succeeded" for r in rows)
