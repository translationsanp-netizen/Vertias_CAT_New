"""Phase 5 — MT/LLM gateway orchestration service.

Flow (documented architecture):

    CAT frontend -> translation orchestration (this module)
                 -> provider registry (deterministic routing)
                 -> provider adapter (mock | openai-compatible | libretranslate | ...)
                 -> normalization + structural validation
                 -> CAT suggestion / draft pipeline (origin='mt')

Enterprise controls implemented here:
- per-request correlation ids (safe to log, stored on usage rows);
- per-organisation request rate limiting counted from `mt_usage_events` (no new infra);
- bounded retries with backoff for retryable provider errors only;
- per-process circuit breaker (consecutive retryable failures -> open);
- optional EXPLICIT fallback policy (`TMU_CAT_MT_FALLBACK_PROVIDER_IDS`, empty = no
  silent provider switching);
- response caching (bounded LRU + TTL, per process, content-keyed, never crosses
  provider/model/locale/glossary boundaries);
- usage accounting with provider/model attribution and no content/secret fields.

Privacy: neither source text, translations, prompts, API keys, nor authorization
headers are ever written to logs or usage rows.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import timedelta
import hashlib
import json
import logging
import re
import threading
import time
from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db.models import (
    MtUsageEvent,
    Project,
    QaFinding,
    Segment,
    SegmentRevision,
    utcnow,
)
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47
from app.domain.lifecycle import assert_document_mutable_for_edit
from app.domain.tags import (
    TagSpec,
    extract_tag_tokens_snapshot,
    render_plain_text,
    validate_target_tags,
)
from app.mt.base import (
    RETRYABLE_ERROR_KINDS,
    MtErrorKind,
    MtProviderAdapter,
    MtProviderError,
    MtTranslateRequest,
    MtTranslateResult,
)
from app.mt.mock_provider import MockMtProvider
from app.mt.openai_compat_provider import OpenAiCompatProvider
from app.mt.libretranslate_provider import LibreTranslateProvider
from app.mt.registry import MtProviderRegistry
from app.mt.tag_protection import (
    TagMaskingError,
    mask_for_provider,
    protection_summary,
    restore_from_provider,
)
from app.qa.engine import evaluate_segment_qa
from app.security.auth import ActorContext, ensure_sqlite_immediate_write_tx
from app.security.permissions import (
    assert_segment_access,
    is_org_manager,
    require_project_access,
    require_project_management_permission,
)
from app.services.audit_service import record_audit_event
from app.services.document_service import resolve_document_and_version
from app.services.project_resources import get_project_termbase_cascade
from app.services.term_service import build_termbase_matcher

logger = logging.getLogger("mt.gateway")

# Same literal-placeholder grammar as the QA engine (single source: qa/engine.py).
_BRACE_PLACEHOLDER_RE = re.compile(r"\{\{[A-Za-z0-9_.-]+\}\}|\{[A-Za-z_][A-Za-z0-9_.-]*\}")

_MT_ERROR_CODE_MAP: dict[MtErrorKind, tuple[DiagnosticErrorCode, int]] = {
    MtErrorKind.TIMEOUT: (DiagnosticErrorCode.MT_PROVIDER_TIMEOUT, 504),
    MtErrorKind.RATE_LIMITED: (DiagnosticErrorCode.MT_RATE_LIMITED, 429),
    MtErrorKind.UNAVAILABLE: (DiagnosticErrorCode.MT_PROVIDER_UNAVAILABLE, 503),
    MtErrorKind.AUTH_FAILED: (DiagnosticErrorCode.MT_PROVIDER_AUTH_FAILED, 502),
    MtErrorKind.INVALID_RESPONSE: (DiagnosticErrorCode.MT_INVALID_PROVIDER_RESPONSE, 502),
    MtErrorKind.UNSUPPORTED_LANGUAGE: (DiagnosticErrorCode.MT_UNSUPPORTED_LANGUAGE_PAIR, 422),
    MtErrorKind.PAYLOAD_TOO_LARGE: (DiagnosticErrorCode.MT_TEXT_TOO_LARGE, 413),
    MtErrorKind.PROVIDER_ERROR: (DiagnosticErrorCode.MT_PROVIDER_ERROR, 502),
}


# ---------------------------------------------------------------------------
# Runtime: registry + cache + breaker (one instance per application)
# ---------------------------------------------------------------------------


class _MtResponseCache:
    """Bounded LRU + TTL cache of masked provider results (per process)."""

    def __init__(self, max_entries: int, ttl_seconds: float) -> None:
        self._max_entries = max(1, max_entries)
        self._ttl = max(1.0, ttl_seconds)
        self._data: OrderedDict[str, tuple[float, MtTranslateResult]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> MtTranslateResult | None:
        now = time.monotonic()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if now >= expires_at:
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: str, value: MtTranslateResult) -> None:
        now = time.monotonic()
        with self._lock:
            self._data[key] = (now + self._ttl, value)
            self._data.move_to_end(key)
            while len(self._data) > self._max_entries:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


class _MtBreakerBank:
    """Per-provider consecutive-failure circuit breaker (per process)."""

    def __init__(self, failure_threshold: int, cooldown_seconds: float) -> None:
        self._threshold = max(1, failure_threshold)
        self._cooldown = max(1.0, cooldown_seconds)
        self._lock = threading.Lock()
        self._failures: dict[str, int] = {}
        self._opened_until: dict[str, float] = {}

    def allow(self, provider_id: str) -> bool:
        with self._lock:
            until = self._opened_until.get(provider_id, 0.0)
            return time.monotonic() >= until

    def record_success(self, provider_id: str) -> None:
        with self._lock:
            self._failures.pop(provider_id, None)
            self._opened_until.pop(provider_id, None)

    def record_failure(self, provider_id: str) -> bool:
        """Record a retryable failure; returns True when the breaker just opened."""
        with self._lock:
            count = self._failures.get(provider_id, 0) + 1
            self._failures[provider_id] = count
            if count >= self._threshold:
                self._opened_until[provider_id] = time.monotonic() + self._cooldown
                self._failures[provider_id] = 0
                return True
            return False

    def is_open(self, provider_id: str) -> bool:
        return not self.allow(provider_id)


def build_default_registry(settings: Settings) -> MtProviderRegistry:
    """Built-in adapters. External providers exist but stay disabled unless configured."""
    registry = MtProviderRegistry()
    registry.register(MockMtProvider())
    registry.register(
        OpenAiCompatProvider(
            base_url=settings.mt_openai_base_url.strip(),
            api_key=settings.mt_openai_api_key,
            model=settings.mt_openai_model.strip(),
            pairs=settings.mt_openai_pairs,
            timeout_seconds=settings.mt_openai_timeout_seconds,
            max_response_bytes=settings.mt_max_response_bytes,
        )
    )
    registry.register(
        LibreTranslateProvider(
            base_url=settings.mt_libretranslate_base_url.strip(),
            api_key=settings.mt_libretranslate_api_key,
            pairs=settings.mt_libretranslate_pairs,
            timeout_seconds=settings.mt_libretranslate_timeout_seconds,
            max_response_bytes=settings.mt_max_response_bytes,
        )
    )
    return registry


@dataclass
class MtGatewayRuntime:
    """Per-application gateway state (registry, cache, breaker)."""

    settings: Settings
    registry: MtProviderRegistry
    cache: _MtResponseCache
    breakers: _MtBreakerBank

    @classmethod
    def build(cls, settings: Settings) -> "MtGatewayRuntime":
        return cls(
            settings=settings,
            registry=build_default_registry(settings),
            cache=_MtResponseCache(settings.mt_cache_max_entries, settings.mt_cache_ttl_seconds),
            breakers=_MtBreakerBank(
                settings.mt_breaker_failure_threshold, settings.mt_breaker_cooldown_seconds
            ),
        )


# ---------------------------------------------------------------------------
# Error normalization
# ---------------------------------------------------------------------------


def _provider_error_to_cat(exc: MtProviderError, *, correlation_id: str) -> CatDomainError:
    reason = str(exc.diagnostics.get("reason", ""))
    if reason in {
        "provider_not_configured",
        "provider_disabled",
        "no_provider_configured",
        "not_configured",
        "unknown_provider",
    }:
        code, status = DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED, 409
    else:
        code, status = _MT_ERROR_CODE_MAP.get(
            exc.kind, (DiagnosticErrorCode.MT_PROVIDER_ERROR, 502)
        )
    return CatDomainError(
        code,
        exc.message,
        stage=ProcessingStage.MT_PROVIDER_CALL,
        http_status=status,
        recovery_hint=(
            "Retry later or select another configured MT provider."
            if exc.retryable
            else "Verify provider configuration or choose a different MT provider."
        ),
        diagnostics={
            "correlation_id": correlation_id,
            "provider_id": exc.provider_id,
            "error_kind": str(exc.kind),
            "retryable": exc.retryable,
            **exc.diagnostics,
        },
    )


def _circuit_open_error(open_ids: list[str], correlation_id: str) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.MT_CIRCUIT_OPEN,
        f"MT provider circuit is open after repeated failures ({', '.join(open_ids)}).",
        stage=ProcessingStage.MT_PROVIDER_CALL,
        http_status=503,
        recovery_hint="Wait for the provider cooldown or select another configured provider.",
        diagnostics={"correlation_id": correlation_id, "provider_ids": open_ids},
    )


# ---------------------------------------------------------------------------
# Routing / invocation
# ---------------------------------------------------------------------------


def _resolve_project_provider(project: Project) -> tuple[str | None, str | None, bool]:
    """Return (provider_id, model_id, enabled) from project MT settings."""
    cfg = project.mt_settings_json or {}
    provider_id = cfg.get("provider_id") or None
    model_id = cfg.get("model_id") or None
    enabled = bool(cfg.get("enabled", True))
    return (str(provider_id) if provider_id else None, str(model_id) if model_id else None, enabled)


def _select_adapter(
    gateway: MtGatewayRuntime,
    *,
    explicit_provider_id: str | None,
    project: Project,
    actor: ActorContext,
    source_locale: str,
    target_locale: str,
    correlation_id: str,
) -> MtProviderAdapter:
    project_provider, _project_model, project_enabled = _resolve_project_provider(project)
    if not project_enabled:
        raise CatDomainError(
            DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED,
            "Machine translation is disabled for this project.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=409,
            diagnostics={"correlation_id": correlation_id, "project_id": project.id},
        )
    if (
        explicit_provider_id
        and project_provider
        and explicit_provider_id != project_provider
        and not _actor_can_override_project_provider(actor)
    ):
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "This project pins a specific MT provider; only a PM/admin may override it.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=403,
            diagnostics={
                "correlation_id": correlation_id,
                "project_provider_id": project_provider,
                "requested_provider_id": explicit_provider_id,
            },
        )
    try:
        return gateway.registry.resolve(
            explicit_provider_id=explicit_provider_id,
            project_provider_id=project_provider,
            default_provider_id=gateway.settings.mt_default_provider,
            source_locale=source_locale,
            target_locale=target_locale,
        )
    except MtProviderError as exc:
        raise _provider_error_to_cat(exc, correlation_id=correlation_id) from None


def _actor_can_override_project_provider(actor: ActorContext) -> bool:
    return actor.role in {"admin", "pm"}


def _fallback_chain(gateway: MtGatewayRuntime, primary: MtProviderAdapter) -> list[MtProviderAdapter]:
    """Explicit fallback policy only — empty setting means a single provider."""
    chain = [primary]
    raw = gateway.settings.mt_fallback_provider_ids
    for token in [t.strip() for t in raw.split(",") if t.strip()]:
        if token == primary.provider_id:
            continue
        try:
            candidate = gateway.registry.get(token)
        except MtProviderError:
            continue
        caps = candidate.capabilities()
        if caps.enabled and caps.configured and candidate not in chain:
            chain.append(candidate)
    return chain


def _invoke_provider(
    gateway: MtGatewayRuntime,
    chain: list[MtProviderAdapter],
    request: MtTranslateRequest,
    *,
    correlation_id: str,
) -> tuple[MtTranslateResult, str, str | None]:
    """Run one provider call with bounded retries, breaker gates and explicit fallback.

    Returns (result, used_provider_id, fallback_from_provider_id).
    """
    settings = gateway.settings
    attempts = 1 + max(0, int(settings.mt_max_retries))
    last_error: MtProviderError | None = None
    open_ids: list[str] = []

    for adapter in chain:
        if not gateway.breakers.allow(adapter.provider_id):
            open_ids.append(adapter.provider_id)
            continue
        attempt = 0
        while attempt < attempts:
            attempt += 1
            try:
                result = adapter.translate(request)
            except MtProviderError as exc:
                if exc.retryable and exc.kind in RETRYABLE_ERROR_KINDS:
                    gateway.breakers.record_failure(adapter.provider_id)
                    if attempt < attempts:
                        backoff = settings.mt_retry_backoff_seconds * attempt
                        if backoff > 0:
                            time.sleep(backoff)
                        continue
                last_error = exc
                break
            gateway.breakers.record_success(adapter.provider_id)
            fallback_from = (
                chain[0].provider_id if adapter.provider_id != chain[0].provider_id else None
            )
            return result, adapter.provider_id, fallback_from

    if last_error is None:
        # Every candidate was skipped because its breaker is open.
        raise _circuit_open_error(open_ids or [a.provider_id for a in chain], correlation_id)
    raise _provider_error_to_cat(last_error, correlation_id=correlation_id)


def _cache_key(
    *,
    adapter: MtProviderAdapter,
    model_id: str | None,
    source_locale: str,
    target_locale: str,
    masked_text: str,
    glossary_terms: tuple[tuple[str, str], ...],
) -> str:
    material = json.dumps(
        {
            "p": adapter.provider_id,
            "m": model_id or "",
            "s": source_locale,
            "t": target_locale,
            "x": masked_text,
            "g": list(glossary_terms),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Limits & usage accounting
# ---------------------------------------------------------------------------


def _enforce_rate_limit(session: Session, actor: ActorContext, settings: Settings) -> None:
    window_start = utcnow() - timedelta(seconds=60)
    count = session.scalar(
        select(func.count())
        .select_from(MtUsageEvent)
        .where(
            MtUsageEvent.organisation_id == actor.organisation_id,
            MtUsageEvent.created_at >= window_start,
        )
    )
    if (count or 0) >= settings.mt_rate_limit_per_minute:
        raise CatDomainError(
            DiagnosticErrorCode.RATE_LIMIT_EXCEEDED,
            "MT gateway request rate limit reached for this organisation.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=429,
            recovery_hint="Wait for the rate-limit window to roll over and retry.",
            diagnostics={
                "limit": settings.mt_rate_limit_per_minute,
                "window_seconds": 60,
            },
        )


def _record_usage(
    session: Session,
    *,
    actor: ActorContext,
    project_id: str | None,
    document_id: str | None,
    correlation_id: str,
    provider_id: str,
    model_id: str,
    source_locale: str,
    target_locale: str,
    request_kind: str,
    status: str,
    error_code: str | None,
    segment_count: int,
    char_count: int,
    input_tokens: int | None,
    output_tokens: int | None,
    latency_ms: int,
    fallback_from: str | None,
) -> MtUsageEvent:
    row = MtUsageEvent(
        organisation_id=actor.organisation_id,
        project_id=project_id,
        document_id=document_id,
        actor_id=actor.user_id,
        correlation_id=correlation_id,
        provider_id=provider_id,
        model_id=model_id,
        source_locale=source_locale,
        target_locale=target_locale,
        request_kind=request_kind,
        status=status,
        error_code=error_code,
        segment_count=segment_count,
        char_count=char_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        fallback_from=fallback_from,
    )
    session.add(row)
    return row


# ---------------------------------------------------------------------------
# Structural validation of provider output
# ---------------------------------------------------------------------------


def _tag_specs_for_segment(seg: Segment) -> list[TagSpec]:
    return [
        TagSpec(
            tag_code=t.tag_code,
            kind=t.kind,
            pair_code=t.pair_code,
            display_label=t.display_label,
            native_ref=t.native_ref_json or {},
            protected_text=t.protected_text,
        )
        for t in sorted(seg.inline_tags, key=lambda x: x.sequence_no)
    ]


def _validate_suggestion_structure(
    seg: Segment,
    restored_text: str,
    *,
    correlation_id: str,
    provider_id: str,
) -> None:
    """Fail closed when provider output corrupts tags or placeholders (no repair)."""
    if not restored_text.strip():
        raise CatDomainError(
            DiagnosticErrorCode.MT_VALIDATION_FAILED,
            "MT provider returned an empty translation after token restoration.",
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            diagnostics={"correlation_id": correlation_id, "provider_id": provider_id},
        )

    tag_specs = _tag_specs_for_segment(seg)
    issues = [i for i in validate_target_tags(tag_specs, restored_text) if i.severity == "error"]
    if issues:
        raise CatDomainError(
            DiagnosticErrorCode.MT_VALIDATION_FAILED,
            "MT provider output failed inline-tag validation and was rejected.",
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            diagnostics={
                "correlation_id": correlation_id,
                "provider_id": provider_id,
                "reason": "tag_validation",
                "issues": [
                    {"rule_id": i.rule_id, "message": i.message, "tag_code": i.tag_code}
                    for i in issues[:10]
                ],
            },
        )

    tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
    src_plain = seg.source_plain
    tgt_plain = render_plain_text(restored_text, tag_lookup)
    src_ph = sorted(_BRACE_PLACEHOLDER_RE.findall(src_plain))
    tgt_ph = sorted(_BRACE_PLACEHOLDER_RE.findall(tgt_plain))
    if src_ph != tgt_ph:
        raise CatDomainError(
            DiagnosticErrorCode.MT_VALIDATION_FAILED,
            "MT provider output altered protected placeholders and was rejected.",
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            diagnostics={
                "correlation_id": correlation_id,
                "provider_id": provider_id,
                "reason": "placeholder_mismatch",
                "source_placeholder_count": len(src_ph),
                "target_placeholder_count": len(tgt_ph),
            },
        )


# ---------------------------------------------------------------------------
# Glossary extraction (trusted internal context)
# ---------------------------------------------------------------------------


def _segment_glossary(
    session: Session,
    project: Project,
    *,
    source_plain: str,
    source_locale: str,
    target_locale: str,
) -> tuple[tuple[str, str], ...]:
    cascade = get_project_termbase_cascade(session, project)
    if not cascade or not source_plain.strip():
        return ()
    hits = build_termbase_matcher(
        session,
        termbase_ids=[b.termbase.id for b in cascade],
        source_locale=source_locale,
        target_locale=target_locale,
    ).recognize(source_plain)
    terms: list[tuple[str, str]] = []
    seen: set[str] = set()
    for hit in hits:
        if hit.source_term in seen or not hit.preferred_targets:
            continue
        seen.add(hit.source_term)
        terms.append((hit.source_term, hit.preferred_targets[0]))
        if len(terms) >= 50:
            break
    return tuple(terms)


# ---------------------------------------------------------------------------
# Public API — provider catalog & health
# ---------------------------------------------------------------------------


def list_mt_providers(gateway: MtGatewayRuntime) -> dict[str, Any]:
    """Provider catalog. Network providers are listed but not probed here."""
    settings = gateway.settings
    providers: list[dict[str, Any]] = []
    for adapter in gateway.registry.list_adapters():
        caps = adapter.capabilities()
        pairs: str | list[dict[str, str]] = "any"
        if caps.supported_pairs is not None:
            pairs = [{"source": p.source, "target": p.target} for p in caps.supported_pairs]
        health: dict[str, Any]
        if not caps.requires_network:
            health = adapter.health().to_dict()
        else:
            health = {
                "provider_id": caps.provider_id,
                "status": "not_probed",
                "detail": "Live probe available via POST /api/v1/mt/providers/{id}/health.",
                "latency_ms": 0,
                "checked_at": None,
            }
        providers.append(
            {
                "provider_id": caps.provider_id,
                "display_name": caps.display_name,
                "kind": caps.provider_kind,
                "models": list(caps.models),
                "supported_pairs": pairs,
                "supports_batch": caps.supports_batch,
                "supports_usage_metadata": caps.supports_usage_metadata,
                "requires_network": caps.requires_network,
                "enabled": caps.enabled,
                "configured": caps.configured,
                "detail": caps.detail,
                "health": health,
            }
        )
    fallbacks = [
        t.strip() for t in settings.mt_fallback_provider_ids.split(",") if t.strip()
    ]
    return {
        "default_provider": settings.mt_default_provider,
        "fallback_providers": fallbacks,
        "rate_limit_per_minute": settings.mt_rate_limit_per_minute,
        "max_batch_segments": settings.mt_max_batch_segments,
        "max_text_chars": settings.mt_max_text_chars,
        "providers": providers,
    }


def probe_provider_health(gateway: MtGatewayRuntime, provider_id: str) -> dict[str, Any]:
    try:
        adapter = gateway.registry.get(provider_id)
    except MtProviderError as exc:
        raise _provider_error_to_cat(exc, correlation_id="health-probe") from None
    return adapter.health().to_dict()


# ---------------------------------------------------------------------------
# Public API — single-segment suggestion
# ---------------------------------------------------------------------------


def translate_segment_suggestion(
    session: Session,
    *,
    segment_id: str,
    provider_id: str | None,
    model_id: str | None,
    actor: ActorContext,
    settings: Settings,
    gateway: MtGatewayRuntime,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Return a machine-translation SUGGESTION for one segment (never persists it)."""
    correlation_id = correlation_id or _new_correlation_id()
    seg = session.scalar(
        select(Segment)
        .where(Segment.id == segment_id, Segment.organisation_id == actor.organisation_id)
        .options(selectinload(Segment.inline_tags))
    )
    doc, _sfv, project = assert_segment_access(session, seg, actor)
    assert seg is not None

    source_locale = canonicalize_bcp47(project.source_locale)
    target_locale = canonicalize_bcp47(project.target_locale)

    if len(seg.source_text) > settings.mt_max_text_chars:
        raise CatDomainError(
            DiagnosticErrorCode.MT_TEXT_TOO_LARGE,
            f"Segment source text exceeds the MT payload limit ({settings.mt_max_text_chars} chars).",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=413,
            diagnostics={
                "correlation_id": correlation_id,
                "char_count": len(seg.source_text),
                "max_text_chars": settings.mt_max_text_chars,
            },
        )

    adapter = _select_adapter(
        gateway,
        explicit_provider_id=provider_id,
        project=project,
        actor=actor,
        source_locale=source_locale,
        target_locale=target_locale,
        correlation_id=correlation_id,
    )
    project_provider, project_model, _enabled = _resolve_project_provider(project)
    # The project's model only applies when the project-pinned provider is the one
    # actually selected — never leak a pinned provider's model to another provider.
    effective_model = model_id or (
        project_model if (project_provider and adapter.provider_id == project_provider) else None
    )

    try:
        masked = mask_for_provider(seg.source_text)
    except TagMaskingError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.MT_VALIDATION_FAILED,
            str(exc),
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            diagnostics={"correlation_id": correlation_id, "reason": "masking_refused"},
        ) from None

    glossary = _segment_glossary(
        session,
        project,
        source_plain=seg.source_plain,
        source_locale=source_locale,
        target_locale=target_locale,
    )

    _enforce_rate_limit(session, actor, settings)

    cache_key = _cache_key(
        adapter=adapter,
        model_id=effective_model,
        source_locale=source_locale,
        target_locale=target_locale,
        masked_text=masked.masked,
        glossary_terms=glossary,
    )
    cached = gateway.cache.get(cache_key)
    used_provider = adapter.provider_id
    fallback_from: str | None = None

    if cached is not None:
        result = cached
        was_cached = True
        latency_ms = result.latency_ms
    else:
        was_cached = False
        request = MtTranslateRequest(
            request_id=correlation_id,
            source_text=masked.masked,
            source_locale=source_locale,
            target_locale=target_locale,
            model_id=effective_model,
            glossary_terms=glossary,
            timeout_seconds=settings.mt_request_timeout_seconds,
        )
        try:
            result, used_provider, fallback_from = _invoke_provider(
                gateway,
                _fallback_chain(gateway, adapter),
                request,
                correlation_id=correlation_id,
            )
        except CatDomainError as exc:
            _record_usage(
                session,
                actor=actor,
                project_id=project.id,
                document_id=doc.id,
                correlation_id=correlation_id,
                provider_id=adapter.provider_id,
                model_id=effective_model or "",
                source_locale=source_locale,
                target_locale=target_locale,
                request_kind="single",
                status="failed",
                error_code=str(exc.code.value),
                segment_count=1,
                char_count=len(seg.source_text),
                input_tokens=None,
                output_tokens=None,
                latency_ms=0,
                fallback_from=None,
            )
            session.commit()
            raise
        gateway.cache.set(cache_key, result)
        latency_ms = result.latency_ms

    try:
        restored = restore_from_provider(result.translated_text, masked)
    except TagMaskingError:
        _record_usage(
            session,
            actor=actor,
            project_id=project.id,
            document_id=doc.id,
            correlation_id=correlation_id,
            provider_id=used_provider,
            model_id=result.model_id,
            source_locale=source_locale,
            target_locale=target_locale,
            request_kind="single",
            status="failed",
            error_code=str(DiagnosticErrorCode.MT_VALIDATION_FAILED.value),
            segment_count=1,
            char_count=len(seg.source_text),
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            latency_ms=latency_ms,
            fallback_from=fallback_from,
        )
        session.commit()
        raise CatDomainError(
            DiagnosticErrorCode.MT_VALIDATION_FAILED,
            "MT provider output failed token restoration and was rejected.",
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            diagnostics={
                "correlation_id": correlation_id,
                "provider_id": used_provider,
                "reason": "invented_or_unresolved_tokens",
            },
        ) from None

    try:
        _validate_suggestion_structure(
            seg, restored, correlation_id=correlation_id, provider_id=used_provider
        )
    except CatDomainError:
        _record_usage(
            session,
            actor=actor,
            project_id=project.id,
            document_id=doc.id,
            correlation_id=correlation_id,
            provider_id=used_provider,
            model_id=result.model_id,
            source_locale=source_locale,
            target_locale=target_locale,
            request_kind="single",
            status="failed",
            error_code=str(DiagnosticErrorCode.MT_VALIDATION_FAILED.value),
            segment_count=1,
            char_count=len(seg.source_text),
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            latency_ms=latency_ms,
            fallback_from=fallback_from,
        )
        session.commit()
        raise

    # Cache hits bypass the provider and are therefore not charged as usage rows
    # (the org rate limit counts real provider requests only).
    if not was_cached:
        _record_usage(
            session,
            actor=actor,
            project_id=project.id,
            document_id=doc.id,
            correlation_id=correlation_id,
            provider_id=used_provider,
            model_id=result.model_id,
            source_locale=source_locale,
            target_locale=target_locale,
            request_kind="single",
            status="succeeded",
            error_code=None,
            segment_count=1,
            char_count=len(seg.source_text),
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            latency_ms=latency_ms,
            fallback_from=fallback_from,
        )
        session.commit()

    logger.info(
        "mt.translate segment=%s provider=%s model=%s cached=%s latency_ms=%s correlation_id=%s",
        seg.id,
        used_provider,
        result.model_id,
        was_cached,
        latency_ms,
        correlation_id,
    )

    return {
        "segment_id": seg.id,
        "correlation_id": correlation_id,
        "cached": was_cached,
        "suggestion": {
            "text": restored,
            "origin": "mt",
            "provider_id": used_provider,
            "model_id": result.model_id,
            "fallback_from": fallback_from,
            "source_locale": source_locale,
            "target_locale": target_locale,
        },
        "usage": {
            "latency_ms": latency_ms,
            "input_tokens": result.usage.input_tokens,
            "output_tokens": result.usage.output_tokens,
            "char_count": len(seg.source_text),
            **protection_summary(masked),
        },
    }


# ---------------------------------------------------------------------------
# Public API — batch translation (suggest or apply drafts)
# ---------------------------------------------------------------------------


def translate_document_batch(
    session: Session,
    *,
    document_id: str,
    segment_ids: list[str] | None,
    provider_id: str | None,
    model_id: str | None,
    mode: str,
    overwrite_drafts: bool,
    limit: int | None,
    actor: ActorContext,
    settings: Settings,
    gateway: MtGatewayRuntime,
    correlation_id: str | None = None,
) -> dict[str, Any]:
    """Batch MT for one document.

    mode="suggest"       -> returns suggestions, writes nothing but usage rows.
    mode="apply_drafts"  -> writes origin='mt' DRAFT revisions for eligible segments
                            (never confirmed; never touches translated/confirmed/
                            reviewed/locked segments — human work is never silently
                            overwritten).
    """
    if mode not in {"suggest", "apply_drafts"}:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            f"Unsupported MT batch mode '{mode}'.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=422,
        )
    correlation_id = correlation_id or _new_correlation_id()
    ensure_sqlite_immediate_write_tx(session)
    try:

        doc, sfv = resolve_document_and_version(
            session,
            document_id,
            actor,
            refresh_existing=True,
            lock_sfv_for_update=(mode == "apply_drafts"),
        )
        if mode == "apply_drafts":
            assert_document_mutable_for_edit(session, sfv, document_id=doc.id, rollback_on_error=True)
            if sfv.workflow_status == "approved":
                raise CatDomainError(
                    DiagnosticErrorCode.CONFIRM_BLOCKED_BY_QA,
                    "Cannot apply MT drafts to an approved document. Reopen workflow first.",
                    http_status=409,
                )

        with session.no_autoflush:
            project = session.scalar(
                select(Project)
                .where(Project.id == sfv.project_id)
                .execution_options(populate_existing=True)
            )
            assert project is not None
            source_locale = canonicalize_bcp47(project.source_locale)
            target_locale = canonicalize_bcp47(project.target_locale)

            # -- segment selection ------------------------------------------------
            max_batch = settings.mt_max_batch_segments
            effective_limit = min(max(1, int(limit or max_batch)), max_batch)
            stmt = (
                select(Segment)
                .where(Segment.document_id == doc.id)
                .options(selectinload(Segment.inline_tags), selectinload(Segment.qa_findings))
                .order_by(Segment.ordinal.asc())
                .execution_options(populate_existing=True)
            )
            if segment_ids:
                requested = list(dict.fromkeys(segment_ids))
                if len(requested) > max_batch:
                    raise CatDomainError(
                        DiagnosticErrorCode.MT_BATCH_LIMIT_EXCEEDED,
                        f"Batch request exceeds mt_max_batch_segments ({max_batch}).",
                        stage=ProcessingStage.PERSIST_MODEL,
                        http_status=413,
                        diagnostics={
                            "correlation_id": correlation_id,
                            "requested": len(requested),
                            "max_batch_segments": max_batch,
                        },
                    )
                rows = session.scalars(stmt).all()
                by_id = {s.id: s for s in rows}
                missing = [sid for sid in requested if sid not in by_id]
                if missing:
                    raise CatDomainError(
                        DiagnosticErrorCode.RESOURCE_NOT_FOUND,
                        "One or more requested segments do not belong to this document.",
                        stage=ProcessingStage.PERSIST_MODEL,
                        http_status=404,
                        diagnostics={"correlation_id": correlation_id, "missing_count": len(missing)},
                    )
                segments = [by_id[sid] for sid in requested]
            else:
                segments = list(session.scalars(stmt.limit(effective_limit)).all())

            if len(segments) > effective_limit:
                segments = segments[:effective_limit]

            # -- provider resolution (once for the whole batch) --------------------
            adapter = _select_adapter(
                gateway,
                explicit_provider_id=provider_id,
                project=project,
                actor=actor,
                source_locale=source_locale,
                target_locale=target_locale,
                correlation_id=correlation_id,
            )
            project_provider, project_model, _enabled = _resolve_project_provider(project)
            effective_model = model_id or (
                project_model
                if (project_provider and adapter.provider_id == project_provider)
                else None
            )

            # -- eligibility -------------------------------------------------------
            eligible_statuses = {"untranslated", "draft"} if overwrite_drafts else {"untranslated"}
            candidates: list[Segment] = []
            skipped = 0
            for seg in segments:
                if mode == "apply_drafts" and seg.status not in eligible_statuses:
                    skipped += 1
                    continue
                if not seg.source_text.strip():
                    skipped += 1
                    continue
                candidates.append(seg)

            items: list[dict[str, Any]] = []
            if not candidates:
                return {
                    "correlation_id": correlation_id,
                    "document_id": doc.id,
                    "mode": mode,
                    "provider_id": adapter.provider_id,
                    "model_id": effective_model,
                    "counts": {
                        "selected": len(segments),
                        "examined": 0,
                        "succeeded": 0,
                        "applied": 0,
                        "suggested": 0,
                        "skipped": skipped,
                        "failed": 0,
                    },
                    "items": [],
                    "usage": {
                        "segments": 0,
                        "char_count": 0,
                        "latency_ms_total": 0,
                        "input_tokens": None,
                        "output_tokens": None,
                    },
                }

            oversized = [s for s in candidates if len(s.source_text) > settings.mt_max_text_chars]
            if oversized:
                raise CatDomainError(
                    DiagnosticErrorCode.MT_TEXT_TOO_LARGE,
                    f"{len(oversized)} segment(s) exceed the MT payload limit "
                    f"({settings.mt_max_text_chars} chars).",
                    stage=ProcessingStage.PERSIST_MODEL,
                    http_status=413,
                    diagnostics={
                        "correlation_id": correlation_id,
                        "count": len(oversized),
                        "max_text_chars": settings.mt_max_text_chars,
                    },
                )

            _enforce_rate_limit(session, actor, settings)

            term_matcher = None
            tb_cascade = get_project_termbase_cascade(session, project)
            if tb_cascade:
                term_matcher = build_termbase_matcher(
                    session,
                    termbase_ids=[b.termbase.id for b in tb_cascade],
                    source_locale=source_locale,
                    target_locale=target_locale,
                )

            chain = _fallback_chain(gateway, adapter)
            abort_error: CatDomainError | None = None
            applied = 0
            suggested = 0
            failed = 0
            total_chars = 0
            total_latency = 0
            sum_in_tokens: int | None = None
            sum_out_tokens: int | None = None
            now_ts = utcnow()
            batch_idem = f"mt:{correlation_id}"

            for seg in candidates:
                if abort_error is not None:
                    items.append(
                        {
                            "segment_id": seg.id,
                            "ordinal": seg.ordinal,
                            "status": "failed",
                            "error_code": str(abort_error.code.value),
                            "error_message": abort_error.message,
                        }
                    )
                    failed += 1
                    continue

                try:
                    masked = mask_for_provider(seg.source_text)
                except TagMaskingError as exc:
                    items.append(
                        {
                            "segment_id": seg.id,
                            "ordinal": seg.ordinal,
                            "status": "failed",
                            "error_code": str(DiagnosticErrorCode.MT_VALIDATION_FAILED.value),
                            "error_message": str(exc),
                        }
                    )
                    failed += 1
                    continue

                glossary: tuple[tuple[str, str], ...] = ()
                if term_matcher is not None:
                    hits = term_matcher.recognize(seg.source_plain)
                    seen: set[str] = set()
                    collected: list[tuple[str, str]] = []
                    for hit in hits:
                        if hit.source_term in seen or not hit.preferred_targets:
                            continue
                        seen.add(hit.source_term)
                        collected.append((hit.source_term, hit.preferred_targets[0]))
                        if len(collected) >= 50:
                            break
                    glossary = tuple(collected)

                cache_key = _cache_key(
                    adapter=chain[0],
                    model_id=effective_model,
                    source_locale=source_locale,
                    target_locale=target_locale,
                    masked_text=masked.masked,
                    glossary_terms=glossary,
                )
                cached = gateway.cache.get(cache_key)
                used_provider = chain[0].provider_id
                fallback_from: str | None = None

                try:
                    if cached is not None:
                        result = cached
                    else:
                        request = MtTranslateRequest(
                            request_id=correlation_id,
                            source_text=masked.masked,
                            source_locale=source_locale,
                            target_locale=target_locale,
                            model_id=effective_model,
                            glossary_terms=glossary,
                            timeout_seconds=settings.mt_request_timeout_seconds,
                        )
                        result, used_provider, fallback_from = _invoke_provider(
                            gateway, chain, request, correlation_id=correlation_id
                        )
                        gateway.cache.set(cache_key, result)
                    restored = restore_from_provider(result.translated_text, masked)
                    _validate_suggestion_structure(
                        seg, restored, correlation_id=correlation_id, provider_id=used_provider
                    )
                except CatDomainError as exc:
                    code_val = str(exc.code.value)
                    items.append(
                        {
                            "segment_id": seg.id,
                            "ordinal": seg.ordinal,
                            "status": "failed",
                            "error_code": code_val,
                            "error_message": exc.message,
                        }
                    )
                    failed += 1
                    if code_val in {
                        str(DiagnosticErrorCode.MT_CIRCUIT_OPEN.value),
                        str(DiagnosticErrorCode.MT_PROVIDER_AUTH_FAILED.value),
                        str(DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED.value),
                        str(DiagnosticErrorCode.RATE_LIMIT_EXCEEDED.value),
                        str(DiagnosticErrorCode.MT_PROVIDER_UNAVAILABLE.value),
                    }:
                        abort_error = exc
                    continue

                total_chars += len(seg.source_text)
                total_latency += result.latency_ms
                if result.usage.input_tokens is not None:
                    sum_in_tokens = (sum_in_tokens or 0) + result.usage.input_tokens
                if result.usage.output_tokens is not None:
                    sum_out_tokens = (sum_out_tokens or 0) + result.usage.output_tokens

                item: dict[str, Any] = {
                    "segment_id": seg.id,
                    "ordinal": seg.ordinal,
                    "status": "suggested",
                    "provider_id": used_provider,
                    "model_id": result.model_id,
                    "fallback_from": fallback_from,
                    "target_text": restored,
                }

                if mode == "apply_drafts":
                    # Write an origin='mt' DRAFT revision — never confirmed status.
                    tag_specs = _tag_specs_for_segment(seg)
                    tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
                    target_plain = render_plain_text(restored, tag_lookup)
                    qa_issues = evaluate_segment_qa(
                        source_text=seg.source_text,
                        source_plain=seg.source_plain,
                        target_text=restored,
                        source_tags=tag_specs,
                        source_locale=source_locale,
                        target_locale=target_locale,
                        recognized_terms=term_matcher.recognize(seg.source_plain)
                        if term_matcher is not None
                        else [],
                        require_non_empty=False,
                        qa_settings=project.qa_settings_json,
                    )
                    has_blocking = any(i.severity == "error" for i in qa_issues)
                    warn_count = sum(1 for i in qa_issues if i.severity == "warning")

                    new_rev = seg.current_revision_no + 1
                    session.add(
                        SegmentRevision(
                            segment_id=seg.id,
                            revision_no=new_rev,
                            based_on_revision_no=seg.current_revision_no,
                            target_text=restored,
                            target_plain=target_plain,
                            tag_snapshot_json=extract_tag_tokens_snapshot(restored),
                            status="draft",
                            origin="mt",
                            author_id=actor.user_id,
                            idempotency_key=f"{batch_idem}:{seg.id}",
                            comment=f"Machine translation ({used_provider}/{result.model_id})",
                            created_at=now_ts,
                        )
                    )
                    for old_f in list(seg.qa_findings):
                        session.delete(old_f)
                    session.flush()
                    for iss in qa_issues:
                        session.add(
                            QaFinding(
                                document_id=doc.id,
                                segment_id=seg.id,
                                revision_no=new_rev,
                                rule_id=iss.rule_id,
                                severity=iss.severity,
                                scope=iss.scope,
                                can_override=iss.can_override,
                                overridden=False,
                                message=iss.message,
                                details_json=iss.details,
                                created_at=now_ts,
                            )
                        )
                    seg.current_revision_no = new_rev
                    seg.current_target_text = restored
                    seg.current_target_plain = target_plain
                    seg.status = "draft"
                    seg.has_blocking_qa = has_blocking
                    seg.qa_warning_count = warn_count
                    seg.updated_at = now_ts
                    item["status"] = "applied"
                    item["based_on_revision_no"] = new_rev - 1
                    applied += 1
                else:
                    suggested += 1

                items.append(item)

            succeeded = applied + suggested

            # -- usage row (one per batch request) --------------------------------
            if succeeded or failed:
                _record_usage(
                    session,
                    actor=actor,
                    project_id=project.id,
                    document_id=doc.id,
                    correlation_id=correlation_id,
                    provider_id=chain[0].provider_id,
                    model_id=effective_model or (chain[0].capabilities().models[0] if chain[0].capabilities().models else ""),
                    source_locale=source_locale,
                    target_locale=target_locale,
                    request_kind="batch",
                    status="succeeded" if succeeded else "failed",
                    error_code=(
                        str(abort_error.code.value)
                        if abort_error is not None and not succeeded
                        else None
                    ),
                    segment_count=succeeded + failed,
                    char_count=total_chars,
                    input_tokens=sum_in_tokens,
                    output_tokens=sum_out_tokens,
                    latency_ms=total_latency,
                    fallback_from=None,
                )

            if applied > 0:
                sfv.updated_at = now_ts
                project.updated_at = now_ts
                record_audit_event(
                    session,
                    organisation_id=actor.organisation_id,
                    project_id=project.id,
                    actor_id=actor.user_id,
                    action="mt.batch_applied",
                    entity_type="document",
                    entity_id=doc.id,
                    summary=(
                        f"Applied {applied} machine-translation draft(s) "
                        f"({skipped} skipped, {failed} failed) via {chain[0].provider_id}."
                    ),
                    metadata={
                        "correlation_id": correlation_id,
                        "provider_id": chain[0].provider_id,
                        "mode": mode,
                        "overwrite_drafts": overwrite_drafts,
                        "segments_applied": applied,
                        "segments_suggested": suggested,
                        "segments_skipped": skipped,
                        "segments_failed": failed,
                        "actor_name": actor.display_name,
                        "actor_role": actor.role,
                    },
                )

            session.commit()

            logger.info(
                "mt.batch document=%s mode=%s provider=%s applied=%s suggested=%s skipped=%s "
                "failed=%s correlation_id=%s",
                doc.id,
                mode,
                chain[0].provider_id,
                applied,
                suggested,
                skipped,
                failed,
                correlation_id,
            )

            return {
                "correlation_id": correlation_id,
                "document_id": doc.id,
                "mode": mode,
                "provider_id": chain[0].provider_id,
                "model_id": effective_model,
                "counts": {
                    "selected": len(segments),
                    "examined": len(candidates),
                    "succeeded": succeeded,
                    "applied": applied,
                    "suggested": suggested,
                    "skipped": skipped,
                    "failed": failed,
                },
                "items": items,
                "usage": {
                    "segments": succeeded + failed,
                    "char_count": total_chars,
                    "latency_ms_total": total_latency,
                    "input_tokens": sum_in_tokens,
                    "output_tokens": sum_out_tokens,
                },
            }
    except CatDomainError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise


def _new_correlation_id() -> str:
    return uuid.uuid4().hex


# ---------------------------------------------------------------------------
# Public API — usage retrieval
# ---------------------------------------------------------------------------


def get_mt_usage(
    session: Session,
    *,
    actor: ActorContext,
    project_id: str | None,
    provider_id: str | None,
    limit: int,
) -> dict[str, Any]:
    """Usage/attribution lookup (org-scoped; project-filtered requires access)."""
    stmt = select(MtUsageEvent).where(MtUsageEvent.organisation_id == actor.organisation_id)
    if project_id:
        project = require_project_access(session, project_id, actor)
        stmt = stmt.where(MtUsageEvent.project_id == project.id)
    elif not is_org_manager(actor):
        # Unfiltered organisation-wide usage is a management view.
        raise CatDomainError(
            DiagnosticErrorCode.AUTHORIZATION_DENIED,
            "Organisation-wide MT usage requires a management role; filter by project.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=403,
        )
    if provider_id:
        stmt = stmt.where(MtUsageEvent.provider_id == provider_id)
    rows = session.scalars(
        stmt.order_by(MtUsageEvent.created_at.desc()).limit(max(1, min(limit, 500)))
    ).all()

    total_stmt = select(
        func.count(),
        func.coalesce(func.sum(MtUsageEvent.char_count), 0),
        func.coalesce(func.sum(MtUsageEvent.input_tokens), 0),
        func.coalesce(func.sum(MtUsageEvent.output_tokens), 0),
    ).where(MtUsageEvent.organisation_id == actor.organisation_id)
    if project_id:
        total_stmt = total_stmt.where(MtUsageEvent.project_id == project_id)
    if provider_id:
        total_stmt = total_stmt.where(MtUsageEvent.provider_id == provider_id)
    totals = session.execute(total_stmt).first()

    return {
        "items": [
            {
                "id": r.id,
                "correlation_id": r.correlation_id,
                "project_id": r.project_id,
                "document_id": r.document_id,
                "provider_id": r.provider_id,
                "model_id": r.model_id,
                "source_locale": r.source_locale,
                "target_locale": r.target_locale,
                "request_kind": r.request_kind,
                "status": r.status,
                "error_code": r.error_code,
                "segment_count": r.segment_count,
                "char_count": r.char_count,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "latency_ms": r.latency_ms,
                "fallback_from": r.fallback_from,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "totals": {
            "requests": int(totals[0] or 0) if totals else 0,
            "char_count": int(totals[1] or 0) if totals else 0,
            "input_tokens": int(totals[2] or 0) if totals else 0,
            "output_tokens": int(totals[3] or 0) if totals else 0,
        },
    }


# ---------------------------------------------------------------------------
# Public API — project MT configuration
# ---------------------------------------------------------------------------


def get_project_mt_config(
    session: Session,
    *,
    project_id: str,
    actor: ActorContext,
    gateway: MtGatewayRuntime,
) -> dict[str, Any]:
    project = require_project_access(session, project_id, actor)
    provider_id, model_id, enabled = _resolve_project_provider(project)
    available = [
        a.provider_id
        for a in gateway.registry.list_adapters()
        if a.capabilities().enabled and a.capabilities().configured
    ]
    return {
        "project_id": project.id,
        "provider_id": provider_id,
        "model_id": model_id,
        "enabled": enabled,
        "default_provider": gateway.settings.mt_default_provider,
        "available_providers": available,
    }


def update_project_mt_config(
    session: Session,
    *,
    project_id: str,
    provider_id: str | None,
    model_id: str | None,
    enabled: bool,
    actor: ActorContext,
    gateway: MtGatewayRuntime,
    settings: Settings,
) -> dict[str, Any]:
    # Resolve the project first (404 without oracle leakage), then authorize the
    # management action — cross-tenant callers must not learn role/endpoint policy.
    project = require_project_access(session, project_id, actor)
    require_project_management_permission(actor, "Configure project MT provider")

    if provider_id:
        try:
            adapter = gateway.registry.get(provider_id)
        except MtProviderError:
            # Config writes validate values: unknown provider is a request validation
            # error (422), not an upstream/provider availability condition (409).
            raise CatDomainError(
                DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED,
                f"Unknown MT provider '{provider_id}'.",
                stage=ProcessingStage.PERSIST_MODEL,
                http_status=422,
                diagnostics={"provider_id": provider_id},
            ) from None
        caps = adapter.capabilities()
        if enabled and not (caps.enabled and caps.configured):
            raise CatDomainError(
                DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED,
                f"MT provider '{provider_id}' is not enabled/configured on this deployment.",
                stage=ProcessingStage.PERSIST_MODEL,
                http_status=422,
                diagnostics={"provider_id": provider_id},
            )
        if model_id and caps.models and model_id not in caps.models:
            raise CatDomainError(
                DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED,
                f"Model '{model_id}' is not offered by provider '{provider_id}'.",
                stage=ProcessingStage.PERSIST_MODEL,
                http_status=422,
                diagnostics={"provider_id": provider_id, "model_id": model_id},
            )
    elif model_id:
        raise CatDomainError(
            DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED,
            "A provider_id is required when a model_id is set.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=422,
        )

    project.mt_settings_json = {
        "provider_id": provider_id or None,
        "model_id": model_id or None,
        "enabled": bool(enabled),
    }
    project.updated_at = utcnow()
    record_audit_event(
        session,
        organisation_id=actor.organisation_id,
        project_id=project.id,
        actor_id=actor.user_id,
        action="mt.project_config_updated",
        entity_type="project",
        entity_id=project.id,
        summary=(
            f"Updated project MT configuration (provider={provider_id or 'default'}, "
            f"enabled={enabled})."
        ),
        metadata={
            "provider_id": provider_id,
            "model_id": model_id,
            "enabled": enabled,
            "actor_name": actor.display_name,
            "actor_role": actor.role,
        },
    )
    session.commit()
    return get_project_mt_config(
        session, project_id=project.id, actor=actor, gateway=gateway
    )
