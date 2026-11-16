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
from app.mt.base import MtErrorKind, MtLanguagePair, MtProviderError, MtTranslateResult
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
        assert set(by_id) == {
            "mock",
            "openai-compatible",
            "libretranslate",
            "argos",  # optional offline engine, listed even when not installed
        }
        mock = by_id["mock"]
        assert mock["enabled"] and mock["configured"] and not mock["requires_network"]
        assert mock["supported_pairs"] == "any"
        assert mock["models"] == ["mock-v1"]
        assert mock["health"]["status"] == "healthy"
        # External providers are honestly reported as not configured by default.
        assert by_id["openai-compatible"]["configured"] is False
        assert by_id["libretranslate"]["configured"] is False
        assert by_id["openai-compatible"]["health"]["status"] == "not_probed"
        # Argos needs no network, is discovered locally, and claims nothing when the
        # optional dependency / models are absent (this test environment has neither).
        assert by_id["argos"]["requires_network"] is False
        assert by_id["argos"]["enabled"] is False
        assert by_id["argos"]["configured"] is False
        assert by_id["argos"]["models"] == []
        assert by_id["argos"]["supported_pairs"] == []
        assert by_id["argos"]["health"]["status"] == "unavailable"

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

        # Cache hits are recorded separately (provider_calls=0) and never charged;
        # real provider invocations carry provider_calls=1.
        rows = _usage_rows(app)
        assert len(rows) == 3  # miss, hit, miss
        assert sum(r.provider_calls for r in rows) == 2
        assert sum(1 for r in rows if r.provider_calls == 0) == 1
        usage = client.get(f"/api/v1/mt/usage?project_id={_pid}").json()
        assert usage["totals"]["provider_calls"] == 2
        assert usage["totals"]["cache_hits"] == 1
        assert usage["totals"]["requests"] == 3

        time.sleep(1.1)
        r4 = client.post(f"/api/v1/segments/{first}/mt/translate", json={}).json()
        assert r4["cached"] is False  # TTL expired
        rows = _usage_rows(app)
        assert len(rows) == 4
        assert sum(r.provider_calls for r in rows) == 3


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

        # Usage attribution: one row per provider/cache interaction. Suggest mode made
        # 6 real provider invocations (all segments); apply mode was served entirely
        # from the validated cache — cache hits carry provider_calls=0 and never inflate
        # the provider-call budget or misattribute providers.
        batch_rows = [r for r in _usage_rows(app) if r.request_kind == "batch"]
        assert len(batch_rows) == 10  # 6 suggest invocations + 4 apply cache hits
        assert sum(r.provider_calls for r in batch_rows) == 6
        assert sum(1 for r in batch_rows if r.provider_calls == 0) == 4
        assert all(r.status == "succeeded" for r in batch_rows)
        assert all(r.char_count > 0 for r in batch_rows)
        assert all(r.segment_count == 1 for r in batch_rows)
        assert {r.provider_id for r in batch_rows} == {"mock"}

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


# ---------------------------------------------------------------------------
# Remediation regressions — cache validation, rate budget, batch transactions,
# fallback attribution, deadline
# ---------------------------------------------------------------------------


def test_invalid_provider_output_is_rejected_and_never_cached(tmp_path: Path) -> None:
    """A structurally invalid response must not poison the cache (finding 4)."""
    settings = _settings(tmp_path, "wf_cache_poison.db")
    app = create_app(settings)
    invalid = MtTranslateResult(
        translated_text="POISON-OUTPUT-WITHOUT-REQUIRED-TAGS",
        provider_id="varying",
        model_id="varying-v1",
        latency_ms=1,
    )
    varying = ScriptedAdapter("varying", models=("varying-v1",), script=[invalid])
    app.state.mt_gateway.registry.register(varying)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)
        tagged = next(s for s in segments if "<g1>" in s["source_text"])

        # 1) Invalid output rejected.
        res = client.post(
            f"/api/v1/segments/{tagged['id']}/mt/translate",
            json={"provider_id": "varying"},
        )
        assert res.status_code == 422, res.text
        assert res.json()["error_code"] == "MT_VALIDATION_FAILED"

        # 2) Nothing was cached: the next request calls the provider AGAIN.
        res = client.post(
            f"/api/v1/segments/{tagged['id']}/mt/translate",
            json={"provider_id": "varying"},
        )
        assert res.status_code == 200, res.text
        assert res.json()["cached"] is False
        assert varying.calls == 2
        valid_text = res.json()["suggestion"]["text"]

        # 3) Only the VALIDATED result is cached now.
        res = client.post(
            f"/api/v1/segments/{tagged['id']}/mt/translate",
            json={"provider_id": "varying"},
        )
        assert res.status_code == 200
        assert res.json()["cached"] is True
        assert res.json()["suggestion"]["text"] == valid_text
        assert varying.calls == 2


def test_cached_fallback_result_keeps_actual_provider_attribution(tmp_path: Path) -> None:
    """Cache hits must preserve the fallback provider that produced the result (finding 4)."""
    settings = _settings(tmp_path, "wf_fb_cache.db", mt_fallback_provider_ids="secondary")
    app = create_app(settings)
    down = MtProviderError(
        MtErrorKind.UNAVAILABLE, "down", retryable=True, provider_id="primary"
    )
    primary = ScriptedAdapter("primary", script=[down])
    secondary = ScriptedAdapter("secondary", models=("sec-v1",))
    app.state.mt_gateway.registry.register(primary)
    app.state.mt_gateway.registry.register(secondary)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)
        sid = segments[0]["id"]

        r1 = client.post(
            f"/api/v1/segments/{sid}/mt/translate", json={"provider_id": "primary"}
        ).json()
        assert r1["suggestion"]["provider_id"] == "secondary"
        assert r1["suggestion"]["fallback_from"] == "primary"
        assert r1["cached"] is False
        assert primary.calls == 1 and secondary.calls == 1

        # Cache hit keeps the ACTUAL origin — never re-attributed to the primary.
        r2 = client.post(
            f"/api/v1/segments/{sid}/mt/translate", json={"provider_id": "primary"}
        ).json()
        assert r2["cached"] is True
        assert r2["suggestion"]["provider_id"] == "secondary"
        assert r2["suggestion"]["fallback_from"] == "primary"
        # No new provider invocations happened on the cache hit.
        assert primary.calls == 1 and secondary.calls == 1

        rows = _usage_rows(app)
        assert len(rows) == 2  # miss (charged) + hit (provider_calls=0)
        assert rows[0].provider_calls == 1
        assert rows[0].provider_id == "secondary"
        assert rows[0].fallback_from == "primary"
        assert rows[1].provider_calls == 0
        assert rows[1].provider_id == "secondary"


def test_batch_cannot_exceed_provider_call_budget(tmp_path: Path) -> None:
    """The org limit counts provider invocation groups; batching cannot bypass it (finding 5)."""
    settings = _settings(tmp_path, "wf_budget.db", mt_rate_limit_per_minute=3)
    app = create_app(settings)
    counted = ScriptedAdapter("counted")
    app.state.mt_gateway.registry.register(counted)
    with TestClient(app) as client:
        _pid, _doc, segments = _seed_document(app, client)  # 6 candidates

        res = client.post(
            f"/api/v1/documents/{_doc}/mt/batch",
            json={"mode": "suggest", "provider_id": "counted"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert counted.calls == 3  # budget = 3 provider calls, regardless of batch size
        assert body["counts"]["succeeded"] == 3
        assert body["counts"]["failed"] == 3  # 1 rate-limited + 2 aborted
        assert body["usage"]["provider_calls"] == 3
        assert body["items"][3]["error_code"] == "RATE_LIMIT_EXCEEDED"

        rows = _usage_rows(app)
        assert sum(r.provider_calls for r in rows) == 3  # charged exactly the budget

        # Budget exhausted: a fresh, uncached single request is refused with 429
        # (segments[0..2] are cached from the batch — cache hits stay free by design).
        res = client.post(
            f"/api/v1/segments/{segments[5]['id']}/mt/translate",
            json={"provider_id": "counted"},
        )
        assert res.status_code == 429
        assert res.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
        assert counted.calls == 3  # no further provider invocation


def test_batch_mixed_provider_and_fallback_attribution(tmp_path: Path) -> None:
    """Usage rows and providers_used reflect the ACTUAL provider per item (finding 8)."""
    settings = _settings(tmp_path, "wf_mixed.db", mt_fallback_provider_ids="secondary")
    app = create_app(settings)
    ok1 = MtTranslateResult(
        translated_text="primary-one", provider_id="primary", model_id="fake-v1", latency_ms=1
    )
    ok2 = MtTranslateResult(
        translated_text="primary-two", provider_id="primary", model_id="fake-v1", latency_ms=1
    )
    down = MtProviderError(
        MtErrorKind.UNAVAILABLE, "down", retryable=True, provider_id="primary"
    )
    primary = ScriptedAdapter("primary", script=[ok1, ok2, down])
    secondary = ScriptedAdapter("secondary", models=("sec-v1",))
    app.state.mt_gateway.registry.register(primary)
    app.state.mt_gateway.registry.register(secondary)
    with TestClient(app) as client:
        _pid, document_id, segments = _seed_document(app, client)
        plain = [s for s in segments if "<g1>" not in s["source_text"]][:3]

        res = client.post(
            f"/api/v1/documents/{document_id}/mt/batch",
            json={
                "mode": "suggest",
                "provider_id": "primary",
                "segment_ids": [s["id"] for s in plain],
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()

        # Per-item actual providers: primary, primary, then fallback secondary.
        assert [i["provider_id"] for i in body["items"]] == [
            "primary",
            "primary",
            "secondary",
        ]
        assert body["items"][2]["fallback_from"] == "primary"
        assert body["items"][0]["fallback_from"] is None
        # Response distinguishes the primary from the actual provider set.
        assert body["provider_id"] == "primary"
        assert body["providers_used"] == ["primary", "secondary"]
        assert body["usage"]["provider_calls"] == 3

        rows = [r for r in _usage_rows(app) if r.request_kind == "batch"]
        assert len(rows) == 3
        assert [r.provider_id for r in rows] == ["primary", "primary", "secondary"]
        assert rows[2].fallback_from == "primary"
        assert all(r.provider_calls == 1 for r in rows)
        assert all(r.model_id for r in rows)


def test_batch_deadline_stops_provider_calls(tmp_path: Path) -> None:
    """Synchronous batch execution is bounded by mt_batch_deadline_seconds (finding 6)."""
    settings = _settings(tmp_path, "wf_deadline.db", mt_batch_deadline_seconds=0.0)
    app = create_app(settings)
    counted = ScriptedAdapter("counted")
    app.state.mt_gateway.registry.register(counted)
    with TestClient(app) as client:
        _pid, document_id, segments = _seed_document(app, client)

        res = client.post(
            f"/api/v1/documents/{document_id}/mt/batch",
            json={"mode": "suggest", "provider_id": "counted"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["deadline_exceeded"] is True
        assert body["counts"]["failed"] == len(segments)
        assert body["counts"]["succeeded"] == 0
        assert counted.calls == 0  # no provider was ever invoked
        assert all(
            i["error_code"] == "MT_BATCH_DEADLINE_EXCEEDED" for i in body["items"]
        )
        # Nothing was charged: no usage rows exist for un-invoked work.
        assert _usage_rows(app) == []


def test_batch_preserves_human_work_saved_during_provider_phase(tmp_path: Path) -> None:
    """Plan -> provider I/O -> short write: concurrent human saves are never overwritten (finding 6)."""
    settings = _settings(tmp_path, "wf_race.db")
    app = create_app(settings)

    human_saved = {"done": False}

    def save_human_work(_request) -> None:
        if human_saved["done"]:
            return
        human_saved["done"] = True
        # Separate TestClient (own portal) to avoid nested-call deadlock.
        racer = TestClient(app)
        target = race_target["id"]
        res = racer.put(
            f"/api/v1/segments/{target}/target",
            json={
                "target_text": "کار انسانی در میان اجرا",
                "status": "translated",
                "based_on_revision_no": 0,
                "idempotency_key": "human-during-batch-1",
                "origin": "human",
            },
        )
        assert res.status_code == 200, res.text

    class _HookedAdapter(ScriptedAdapter):
        def translate(self, request):  # type: ignore[override]
            if self.calls == 0:
                save_human_work(request)
            return super().translate(request)

    hooked = _HookedAdapter("hooked")
    app.state.mt_gateway.registry.register(hooked)
    with TestClient(app) as client:
        _pid, document_id, segments = _seed_document(app, client)
        race_target = segments[2]  # a candidate the batch will try to apply

        res = client.post(
            f"/api/v1/documents/{document_id}/mt/batch",
            json={"mode": "apply_drafts", "provider_id": "hooked"},
        )
        assert res.status_code == 200, res.text
        body = res.json()

        race_item = next(i for i in body["items"] if i["segment_id"] == race_target["id"])
        assert race_item["status"] == "skipped"
        assert race_item["error_code"] == "CONCURRENCY_REVISION_CONFLICT"
        # The human revision written during provider I/O survives untouched.
        with Session(app.state.db_manager.engine) as db:
            seg = db.scalar(select(Segment).where(Segment.id == race_target["id"]))
            assert seg is not None
            assert seg.current_revision_no == 1
            assert seg.current_target_text == "کار انسانی در میان اجرا"
            assert seg.status == "translated"
            human_rev = db.scalar(
                select(SegmentRevision).where(SegmentRevision.segment_id == race_target["id"])
            )
            assert human_rev is not None
            assert human_rev.origin == "human"

        # Every other eligible segment still received its MT draft.
        assert body["counts"]["applied"] == len(segments) - 1
        assert body["counts"]["skipped"] >= 1  # the conflict skip is visible
