"""Phase 5 — MT/LLM gateway orchestration service.

Flow (documented architecture):

    CAT frontend -> translation orchestration (this module)
                 -> provider registry (deterministic routing)
                 -> provider adapter (mock | openai-compatible | libretranslate | argos | ...)
                 -> normalization + structural validation
                 -> CAT suggestion / draft pipeline (origin='mt')

Enterprise controls implemented here:
- per-request correlation ids (safe to log, stored on usage rows);
- per-organisation rate limiting measured in PROVIDER INVOCATION GROUPS (one per
  uncached translation including its bounded retries) summed from
  `mt_usage_events.provider_calls`; cache hits are charged 0 (no new infra);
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
from dataclasses import dataclass, replace
from datetime import timedelta
import hashlib
import json
import logging
import threading
import time
from typing import Any
import uuid

from sqlalchemy import case, func, select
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
from app.mt.argos_provider import ArgosRuntime, ArgosTranslateProvider
from app.mt.mock_provider import MockMtProvider
from app.mt.openai_compat_provider import OpenAiCompatProvider
from app.mt.libretranslate_provider import LibreTranslateProvider
from app.mt.registry import MtProviderRegistry
from app.mt.tag_protection import (
    TagMaskingError,
    find_placeholder_mismatch,
    mask_for_provider,
    protection_summary,
    restore_from_provider,
)
from app.qa.engine import evaluate_segment_qa
from app.security.auth import (
    ActorContext,
    ensure_sqlite_immediate_write_tx,
    revalidate_live_actor,
)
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


def build_default_registry(
    settings: Settings, *, argos_runtime: ArgosRuntime | None = None
) -> MtProviderRegistry:
    """Built-in adapters. Optional providers exist but stay disabled unless usable.

    ``argos_runtime`` is a test seam for the optional offline Argos Translate engine;
    production code always uses the lazy ``argostranslate`` runtime, which reports
    itself unavailable when the dependency or the installed models are absent.
    """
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
    # Optional offline engine: registered unconditionally so the catalog reports it
    # honestly, and self-disabled when the dependency or the models are absent.
    registry.register(
        ArgosTranslateProvider(
            runtime=argos_runtime,
            packages_dir=settings.mt_argos_packages_dir.strip(),
            enabled=settings.mt_argos_enabled,
            pairs=settings.mt_argos_pairs,
            language_aliases=settings.mt_argos_language_aliases,
            allow_pivot=settings.mt_argos_allow_pivot,
            max_text_chars=settings.mt_argos_max_text_chars,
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
    def build(
        cls, settings: Settings, *, argos_runtime: ArgosRuntime | None = None
    ) -> "MtGatewayRuntime":
        return cls(
            settings=settings,
            registry=build_default_registry(settings, argos_runtime=argos_runtime),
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


def _resolve_effective_model(
    *,
    adapter: MtProviderAdapter,
    project: Project,
    requested_model: str | None,
    actor: ActorContext,
    correlation_id: str,
) -> str | None:
    """Resolve the model for one request under the project model policy.

    Precedence:
    1. Explicit ``model_id`` — must equal the project-pinned model for ordinary
       users; only PM/admin may override a pinned model (provider selection and
       fallback rules are handled separately and unchanged).
    2. Otherwise the project-pinned model, but only when the project-pinned
       *provider* is the selected provider (models never leak across providers).
    3. Otherwise ``None`` (provider default model).

    Every resolved model is then validated against the provider's allowed model
    policy — a request-level id can never bypass provider configuration.
    """
    project_provider, project_model, _enabled = _resolve_project_provider(project)
    caps = adapter.capabilities()

    if requested_model:
        if (
            project_model
            and requested_model != project_model
            and not _actor_can_override_project_provider(actor)
        ):
            raise CatDomainError(
                DiagnosticErrorCode.AUTHORIZATION_DENIED,
                "This project pins a specific MT model; only a PM/admin may override it.",
                stage=ProcessingStage.PERSIST_MODEL,
                http_status=403,
                diagnostics={
                    "correlation_id": correlation_id,
                    "provider_id": adapter.provider_id,
                    "project_model_id": project_model,
                    "requested_model_id": requested_model,
                },
            )
        effective = requested_model
    else:
        effective = (
            project_model
            if (project_provider and adapter.provider_id == project_provider)
            else None
        )

    if effective and caps.models and effective not in caps.models:
        raise CatDomainError(
            DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED,
            f"Model '{effective}' is not offered by MT provider '{adapter.provider_id}'.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=422,
            diagnostics={
                "correlation_id": correlation_id,
                "reason": "model_not_allowed",
                "provider_id": adapter.provider_id,
                "model_id": effective,
            },
        )
    return effective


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


def _enforce_rate_limit(
    session: Session,
    actor: ActorContext,
    settings: Settings,
    *,
    pending_calls: int = 0,
) -> None:
    """Rolling per-organisation limit measured in provider INVOCATION GROUPS.

    One uncached translation (single request or batch item) that reaches the
    provider path — including its bounded retries — counts as one group. Cache hits
    are recorded with ``provider_calls = 0`` and never consume budget. ``pending_calls``
    covers groups already planned but not yet committed in the current request, so a
    batch cannot bypass the configured budget by grouping many calls into one request.
    """
    window_start = utcnow() - timedelta(seconds=60)
    used = session.scalar(
        select(func.coalesce(func.sum(MtUsageEvent.provider_calls), 0))
        .select_from(MtUsageEvent)
        .where(
            MtUsageEvent.organisation_id == actor.organisation_id,
            MtUsageEvent.created_at >= window_start,
        )
    )
    total = int(used or 0) + max(0, pending_calls)
    if total >= settings.mt_rate_limit_per_minute:
        raise CatDomainError(
            DiagnosticErrorCode.RATE_LIMIT_EXCEEDED,
            "MT provider invocation budget reached for this organisation.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=429,
            recovery_hint="Wait for the rate-limit window to roll over and retry.",
            diagnostics={
                "limit": settings.mt_rate_limit_per_minute,
                "window_seconds": 60,
                "provider_calls_used": int(used or 0),
                "provider_calls_pending": max(0, pending_calls),
                "measurement": "provider_invocation_groups",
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
    provider_calls: int = 1,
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
        provider_calls=provider_calls,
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
    tag_specs: list[TagSpec],
    source_plain: str,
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
    tgt_plain = render_plain_text(restored_text, tag_lookup)
    # Shared grammar with tag_protection.mask_for_provider: addressed placeholders
    # (positional %1$s/%2$d) are index-addressed, implicit %s/%d are ordered, braces
    # follow the platform's order-insensitive multiset rule.
    mismatch = find_placeholder_mismatch(source_plain, tgt_plain)
    if mismatch is not None:
        raise CatDomainError(
            DiagnosticErrorCode.MT_VALIDATION_FAILED,
            "MT provider output altered protected placeholders and was rejected.",
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            diagnostics={
                "correlation_id": correlation_id,
                "provider_id": provider_id,
                "reason": mismatch,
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
    """Return a machine-translation SUGGESTION for one segment (never persists it).

    Transaction model (short persistence): read-only planning -> release the read
    transaction -> provider I/O with NO database transaction held -> a short write
    transaction for the usage/audit row only. Nothing about the segment is written.
    """
    correlation_id = correlation_id or _new_correlation_id()

    # ── Phase A: read-only planning ───────────────────────────────────────────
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
    effective_model = _resolve_effective_model(
        adapter=adapter,
        project=project,
        requested_model=model_id,
        actor=actor,
        correlation_id=correlation_id,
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

    cache_key = _cache_key(
        adapter=adapter,
        model_id=effective_model,
        source_locale=source_locale,
        target_locale=target_locale,
        masked_text=masked.masked,
        glossary_terms=glossary,
    )
    cached = gateway.cache.get(cache_key)
    if cached is None:
        # Cache hits consume no budget; only real provider calls are rate-limited.
        _enforce_rate_limit(session, actor, settings)

    # Capture plain state, then RELEASE the read transaction before any provider I/O.
    src_text = seg.source_text
    src_plain = seg.source_plain
    tag_specs = _tag_specs_for_segment(seg)
    doc_id = doc.id
    project_id = project.id
    session.commit()

    # ── Phase B: provider I/O (no database transaction held) ──────────────────
    used_provider = adapter.provider_id
    fallback_from: str | None = None
    was_cached = cached is not None

    def _record_single(
        *,
        status: str,
        error_code: str | None,
        provider_calls: int,
        latency: int,
        tokens_in: int | None,
        tokens_out: int | None,
        provider_id_value: str,
        model_id_value: str,
        fb: str | None,
    ) -> None:
        ensure_sqlite_immediate_write_tx(session)
        _record_usage(
            session,
            actor=actor,
            project_id=project_id,
            document_id=doc_id,
            correlation_id=correlation_id,
            provider_id=provider_id_value,
            model_id=model_id_value,
            source_locale=source_locale,
            target_locale=target_locale,
            request_kind="single",
            status=status,
            error_code=error_code,
            segment_count=1,
            char_count=len(src_text),
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            latency_ms=latency,
            fallback_from=fb,
            provider_calls=provider_calls,
        )
        session.commit()

    if was_cached:
        assert cached is not None
        result = cached
        # Preserve the ACTUAL origin: a cached result may have been produced by an
        # explicitly configured fallback provider, never re-attribute it to the
        # resolved primary.
        used_provider = result.provider_id
        fallback_from = result.fallback_from
        latency_ms = result.latency_ms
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
        try:
            result, used_provider, fallback_from = _invoke_provider(
                gateway,
                _fallback_chain(gateway, adapter),
                request,
                correlation_id=correlation_id,
            )
        except CatDomainError as exc:
            _record_single(
                status="failed",
                error_code=str(exc.code.value),
                provider_calls=1,
                latency=0,
                tokens_in=None,
                tokens_out=None,
                provider_id_value=str(exc.diagnostics.get("provider_id") or adapter.provider_id),
                model_id_value=effective_model or "",
                fb=None,
            )
            raise
        # Stamp provenance so later cache hits keep the real provider identity.
        result = replace(result, fallback_from=fallback_from)
        latency_ms = result.latency_ms

    # ── Restore + structural validation BEFORE anything is cached (finding 4) ──
    def _fail_validation(reason: str) -> CatDomainError:
        _record_single(
            status="failed",
            error_code=str(DiagnosticErrorCode.MT_VALIDATION_FAILED.value),
            provider_calls=0 if was_cached else 1,
            latency=latency_ms,
            tokens_in=result.usage.input_tokens,
            tokens_out=result.usage.output_tokens,
            provider_id_value=used_provider,
            model_id_value=result.model_id,
            fb=fallback_from,
        )
        return CatDomainError(
            DiagnosticErrorCode.MT_VALIDATION_FAILED,
            reason,
            stage=ProcessingStage.QA_GATE,
            http_status=422,
            diagnostics={
                "correlation_id": correlation_id,
                "provider_id": used_provider,
                "reason": "invalid_provider_output",
            },
        )

    try:
        restored = restore_from_provider(result.translated_text, masked)
    except TagMaskingError:
        raise _fail_validation(
            "MT provider output failed token restoration and was rejected."
        ) from None

    try:
        _validate_suggestion_structure(
            tag_specs, src_plain, restored, correlation_id=correlation_id, provider_id=used_provider
        )
    except CatDomainError as exc:
        _record_single(
            status="failed",
            error_code=str(exc.code.value),
            provider_calls=0 if was_cached else 1,
            latency=latency_ms,
            tokens_in=result.usage.input_tokens,
            tokens_out=result.usage.output_tokens,
            provider_id_value=used_provider,
            model_id_value=result.model_id,
            fb=fallback_from,
        )
        raise

    # Only validated results ever enter the cache.
    if not was_cached:
        gateway.cache.set(cache_key, result)

    # ── Phase C: short write transaction for the usage/audit row ─────────────
    _record_single(
        status="succeeded",
        error_code=None,
        provider_calls=0 if was_cached else 1,
        latency=latency_ms,
        tokens_in=result.usage.input_tokens,
        tokens_out=result.usage.output_tokens,
        provider_id_value=used_provider,
        model_id_value=result.model_id,
        fb=fallback_from,
    )

    logger.info(
        "mt.translate segment=%s provider=%s model=%s cached=%s fallback_from=%s "
        "latency_ms=%s correlation_id=%s",
        segment_id,
        used_provider,
        result.model_id,
        was_cached,
        fallback_from,
        latency_ms,
        correlation_id,
    )

    return {
        "segment_id": segment_id,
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
            "char_count": len(src_text),
            **protection_summary(masked),
        },
    }


# ---------------------------------------------------------------------------
# Public API — batch translation (suggest or apply drafts)
# ---------------------------------------------------------------------------


@dataclass
class _BatchPlanItem:
    """Plain-data snapshot of one candidate segment captured during the read phase."""

    segment_id: str
    ordinal: int
    planned_revision_no: int
    planned_status: str
    source_text: str
    source_plain: str
    glossary: tuple[tuple[str, str], ...]
    term_hits: list[Any]
    tag_specs: list[TagSpec]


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
    """Batch MT for one document in three bounded phases:

    Phase A (read): resolve document/project, select segments, resolve provider and
    model policy, build the per-item plan (glossary/tags/expected revision), then
    COMMIT to release all read transactions — no SQLite write lock and no SFV row
    lock is held while waiting on external providers.

    Phase B (provider I/O, no DB transaction): mask -> cache lookup -> rate-limit
    charge (provider invocation groups, pending included) -> invoke -> restore ->
    structural validation -> cache only validated results. Bounded by
    ``mt_max_batch_segments`` and the ``mt_batch_deadline_seconds`` wall-clock
    budget. Optimistic concurrency data (planned revision/status) was captured in
    Phase A.

    Phase C (short write): revalidate the actor, re-resolve the document, re-check
    mutability, then — per item — reload the segment and skip any segment whose
    revision/status changed while providers ran (human work is never overwritten).
    Usage rows, audit event and origin='mt' drafts commit atomically in one short
    transaction.

    mode="suggest"       -> returns suggestions; persists usage rows only.
    mode="apply_drafts"  -> writes origin='mt' DRAFT revisions for eligible segments
                            (never confirmed; never touches translated/confirmed/
                            reviewed/locked segments).
    """
    if mode not in {"suggest", "apply_drafts"}:
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            f"Unsupported MT batch mode '{mode}'.",
            stage=ProcessingStage.PERSIST_MODEL,
            http_status=422,
        )
    correlation_id = correlation_id or _new_correlation_id()

    # ══ Phase A — read-only planning (locks released before provider I/O) ═════
    try:
        doc, sfv = resolve_document_and_version(
            session,
            document_id,
            actor,
            refresh_existing=True,
            lock_sfv_for_update=False,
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

            # -- provider + model policy resolution --------------------------------
            adapter = _select_adapter(
                gateway,
                explicit_provider_id=provider_id,
                project=project,
                actor=actor,
                source_locale=source_locale,
                target_locale=target_locale,
                correlation_id=correlation_id,
            )
            effective_model = _resolve_effective_model(
                adapter=adapter,
                project=project,
                requested_model=model_id,
                actor=actor,
                correlation_id=correlation_id,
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
                    "providers_used": [],
                    "deadline_exceeded": False,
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
                        "provider_calls": 0,
                        "cache_hits": 0,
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

            # Plain-data plan snapshot (ORM objects expire at the Phase-A commit).
            plan: list[_BatchPlanItem] = []
            for seg in candidates:
                glossary: tuple[tuple[str, str], ...] = ()
                term_hits: list[Any] = []
                if term_matcher is not None:
                    hits = term_matcher.recognize(seg.source_plain)
                    term_hits = list(hits)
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
                plan.append(
                    _BatchPlanItem(
                        segment_id=seg.id,
                        ordinal=seg.ordinal,
                        planned_revision_no=seg.current_revision_no,
                        planned_status=seg.status,
                        source_text=seg.source_text,
                        source_plain=seg.source_plain,
                        glossary=glossary,
                        term_hits=term_hits,
                        tag_specs=_tag_specs_for_segment(seg),
                    )
                )

            doc_id = doc.id
            project_id = project.id
            qa_settings = dict(project.qa_settings_json or {})

        # Release ALL read transactions before any external provider call.
        session.commit()
    except CatDomainError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise

    # ══ Phase B — provider I/O with NO database transaction held ══════════════
    phase_b_started = time.monotonic()
    results: list[dict[str, Any] | None] = [None] * len(plan)
    usage_records: list[dict[str, Any]] = []
    pending_calls = 0
    abort: tuple[str, str] | None = None  # (error_code, message): stop provider calls
    deadline_hit = False
    applied_queue: list[tuple[int, _BatchPlanItem, str, str, str, str | None]] = []
    suggested = 0
    failed = 0
    total_chars = 0
    total_latency = 0
    sum_in_tokens: int | None = None
    sum_out_tokens: int | None = None
    provider_calls_planned = 0
    cache_hits = 0
    ABORT_CODES = {
        str(DiagnosticErrorCode.MT_CIRCUIT_OPEN.value),
        str(DiagnosticErrorCode.MT_PROVIDER_AUTH_FAILED.value),
        str(DiagnosticErrorCode.MT_PROVIDER_NOT_CONFIGURED.value),
        str(DiagnosticErrorCode.RATE_LIMIT_EXCEEDED.value),
        str(DiagnosticErrorCode.MT_PROVIDER_UNAVAILABLE.value),
    }

    def _failed_slot(idx: int, code: str, message: str) -> None:
        nonlocal failed
        results[idx] = {
            "segment_id": plan[idx].segment_id,
            "ordinal": plan[idx].ordinal,
            "status": "failed",
            "error_code": code,
            "error_message": message,
        }
        failed += 1

    for idx, plan_item in enumerate(plan):
        if abort is not None:
            _failed_slot(idx, abort[0], abort[1])
            continue
        if (time.monotonic() - phase_b_started) > settings.mt_batch_deadline_seconds:
            deadline_hit = True
            abort = (
                str(DiagnosticErrorCode.MT_BATCH_DEADLINE_EXCEEDED.value),
                (
                    f"Synchronous MT batch exceeded mt_batch_deadline_seconds "
                    f"({settings.mt_batch_deadline_seconds}s); remaining segments were "
                    "not sent to any provider."
                ),
            )
            _failed_slot(idx, abort[0], abort[1])
            continue

        try:
            masked = mask_for_provider(plan_item.source_text)
        except TagMaskingError as exc:
            _failed_slot(idx, str(DiagnosticErrorCode.MT_VALIDATION_FAILED.value), str(exc))
            continue

        cache_key = _cache_key(
            adapter=chain[0],
            model_id=effective_model,
            source_locale=source_locale,
            target_locale=target_locale,
            masked_text=masked.masked,
            glossary_terms=plan_item.glossary,
        )
        cached = gateway.cache.get(cache_key)

        if cached is None:
            try:
                _enforce_rate_limit(session, actor, settings, pending_calls=pending_calls)
            except CatDomainError as exc:
                abort = (str(exc.code.value), exc.message)
                _failed_slot(idx, abort[0], abort[1])
                continue
            pending_calls += 1
            request = MtTranslateRequest(
                request_id=correlation_id,
                source_text=masked.masked,
                source_locale=source_locale,
                target_locale=target_locale,
                model_id=effective_model,
                glossary_terms=plan_item.glossary,
                timeout_seconds=settings.mt_request_timeout_seconds,
            )
            try:
                result, used_provider, fallback_from = _invoke_provider(
                    gateway, chain, request, correlation_id=correlation_id
                )
            except CatDomainError as exc:
                usage_records.append(
                    {
                        "provider_id": str(exc.diagnostics.get("provider_id") or chain[0].provider_id),
                        "model_id": effective_model or "",
                        "status": "failed",
                        "error_code": str(exc.code.value),
                        "segment_count": 1,
                        "char_count": len(plan_item.source_text),
                        "input_tokens": None,
                        "output_tokens": None,
                        "latency_ms": 0,
                        "fallback_from": None,
                        "provider_calls": 1,
                    }
                )
                _failed_slot(idx, str(exc.code.value), exc.message)
                if str(exc.code.value) in ABORT_CODES:
                    abort = (str(exc.code.value), exc.message)
                continue
            result = replace(result, fallback_from=fallback_from)
            is_cache_hit = False
        else:
            result = cached
            used_provider = result.provider_id
            fallback_from = result.fallback_from
            is_cache_hit = True

        # Restore + validate BEFORE caching (never cache invalid output).
        try:
            restored = restore_from_provider(result.translated_text, masked)
            _validate_suggestion_structure(
                plan_item.tag_specs,
                plan_item.source_plain,
                restored,
                correlation_id=correlation_id,
                provider_id=used_provider,
            )
        except CatDomainError as exc:
            usage_records.append(
                {
                    "provider_id": used_provider,
                    "model_id": result.model_id,
                    "status": "failed",
                    "error_code": str(exc.code.value),
                    "segment_count": 1,
                    "char_count": len(plan_item.source_text),
                    "input_tokens": result.usage.input_tokens,
                    "output_tokens": result.usage.output_tokens,
                    "latency_ms": result.latency_ms,
                    "fallback_from": fallback_from,
                    "provider_calls": 0 if is_cache_hit else 1,
                }
            )
            _failed_slot(idx, str(exc.code.value), exc.message)
            continue

        if is_cache_hit:
            cache_hits += 1
        else:
            provider_calls_planned += 1
            gateway.cache.set(cache_key, result)

        usage_records.append(
            {
                "provider_id": used_provider,
                "model_id": result.model_id,
                "status": "succeeded",
                "error_code": None,
                "segment_count": 1,
                "char_count": len(plan_item.source_text),
                "input_tokens": result.usage.input_tokens,
                "output_tokens": result.usage.output_tokens,
                "latency_ms": result.latency_ms,
                "fallback_from": fallback_from,
                "provider_calls": 0 if is_cache_hit else 1,
            }
        )

        total_chars += len(plan_item.source_text)
        total_latency += result.latency_ms
        if result.usage.input_tokens is not None:
            sum_in_tokens = (sum_in_tokens or 0) + result.usage.input_tokens
        if result.usage.output_tokens is not None:
            sum_out_tokens = (sum_out_tokens or 0) + result.usage.output_tokens

        if mode == "suggest":
            results[idx] = {
                "segment_id": plan_item.segment_id,
                "ordinal": plan_item.ordinal,
                "status": "suggested",
                "provider_id": used_provider,
                "model_id": result.model_id,
                "fallback_from": fallback_from,
                "target_text": restored,
            }
            suggested += 1
        else:
            applied_queue.append(
                (idx, plan_item, restored, used_provider, result.model_id, fallback_from)
            )

    # ══ Phase C — short persistence transaction ═══════════════════════════════
    applied = 0
    conflict_skips = 0
    if usage_records or applied_queue:
        ensure_sqlite_immediate_write_tx(session)
        if applied_queue:
            # Segment writes: revalidate the live actor inside the write transaction.
            actor = revalidate_live_actor(session, actor, settings)
        try:
            if applied_queue:
                # Re-resolve the document fresh (objects expired at the Phase-A
                # commit) and re-check mutability at write time.
                doc_w, sfv_w = resolve_document_and_version(
                    session, document_id, actor, refresh_existing=True, lock_sfv_for_update=False
                )
                writable = True
                try:
                    assert_document_mutable_for_edit(
                        session, sfv_w, document_id=doc_w.id, rollback_on_error=True
                    )
                    if sfv_w.workflow_status == "approved":
                        writable = False
                except CatDomainError:
                    writable = False

                now_ts = utcnow()
                batch_idem = f"mt:{correlation_id}"
                for (
                    idx,
                    plan_item,
                    restored,
                    used_provider,
                    model_id_value,
                    fallback_from_value,
                ) in applied_queue:
                    if not writable:
                        results[idx] = {
                            "segment_id": plan_item.segment_id,
                            "ordinal": plan_item.ordinal,
                            "status": "skipped",
                            "error_code": str(DiagnosticErrorCode.MT_OVERWRITE_PROTECTED.value),
                            "error_message": (
                                "Document became non-mutable while providers were running; "
                                "no MT draft was written."
                            ),
                        }
                        conflict_skips += 1
                        continue

                    live_seg = session.scalar(
                        select(Segment)
                        .where(
                            Segment.id == plan_item.segment_id,
                            Segment.organisation_id == actor.organisation_id,
                        )
                        .options(
                            selectinload(Segment.inline_tags), selectinload(Segment.qa_findings)
                        )
                        .execution_options(populate_existing=True)
                    )
                    if live_seg is None:
                        results[idx] = {
                            "segment_id": plan_item.segment_id,
                            "ordinal": plan_item.ordinal,
                            "status": "skipped",
                            "error_code": str(DiagnosticErrorCode.RESOURCE_NOT_FOUND.value),
                            "error_message": "Segment disappeared before the MT draft was written.",
                        }
                        conflict_skips += 1
                        continue
                    if live_seg.current_revision_no != plan_item.planned_revision_no:
                        # Optimistic concurrency: the segment moved on while providers
                        # ran — never overwrite the newer (possibly human) revision.
                        results[idx] = {
                            "segment_id": plan_item.segment_id,
                            "ordinal": plan_item.ordinal,
                            "status": "skipped",
                            "error_code": str(
                                DiagnosticErrorCode.CONCURRENCY_REVISION_CONFLICT.value
                            ),
                            "error_message": (
                                f"Segment advanced from r{plan_item.planned_revision_no} to "
                                f"r{live_seg.current_revision_no} during the MT batch; the "
                                "newer revision was preserved."
                            ),
                        }
                        conflict_skips += 1
                        continue
                    if live_seg.status not in eligible_statuses:
                        # Human work appeared during provider I/O — protect it.
                        results[idx] = {
                            "segment_id": plan_item.segment_id,
                            "ordinal": plan_item.ordinal,
                            "status": "skipped",
                            "error_code": str(DiagnosticErrorCode.MT_OVERWRITE_PROTECTED.value),
                            "error_message": (
                                f"Segment status became '{live_seg.status}' during the MT "
                                "batch; approved/human work was preserved."
                            ),
                        }
                        conflict_skips += 1
                        continue

                    tag_specs = _tag_specs_for_segment(live_seg)
                    tag_lookup = {t.tag_code: t for t in tag_specs if t.kind != "close"}
                    target_plain = render_plain_text(restored, tag_lookup)
                    qa_issues = evaluate_segment_qa(
                        source_text=live_seg.source_text,
                        source_plain=live_seg.source_plain,
                        target_text=restored,
                        source_tags=tag_specs,
                        source_locale=source_locale,
                        target_locale=target_locale,
                        recognized_terms=plan_item.term_hits,
                        require_non_empty=False,
                        qa_settings=qa_settings,
                    )
                    has_blocking = any(i.severity == "error" for i in qa_issues)
                    warn_count = sum(1 for i in qa_issues if i.severity == "warning")

                    new_rev = live_seg.current_revision_no + 1
                    session.add(
                        SegmentRevision(
                            segment_id=live_seg.id,
                            revision_no=new_rev,
                            based_on_revision_no=live_seg.current_revision_no,
                            target_text=restored,
                            target_plain=target_plain,
                            tag_snapshot_json=extract_tag_tokens_snapshot(restored),
                            status="draft",
                            origin="mt",
                            author_id=actor.user_id,
                            idempotency_key=f"{batch_idem}:{live_seg.id}",
                            comment=f"Machine translation ({used_provider}/{model_id_value})",
                            created_at=now_ts,
                        )
                    )
                    for old_f in list(live_seg.qa_findings):
                        session.delete(old_f)
                    session.flush()
                    for iss in qa_issues:
                        session.add(
                            QaFinding(
                                document_id=doc_w.id,
                                segment_id=live_seg.id,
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
                    live_seg.current_revision_no = new_rev
                    live_seg.current_target_text = restored
                    live_seg.current_target_plain = target_plain
                    live_seg.status = "draft"
                    live_seg.has_blocking_qa = has_blocking
                    live_seg.qa_warning_count = warn_count
                    live_seg.updated_at = now_ts
                    results[idx] = {
                        "segment_id": plan_item.segment_id,
                        "ordinal": plan_item.ordinal,
                        "status": "applied",
                        "provider_id": used_provider,
                        "model_id": model_id_value,
                        "fallback_from": fallback_from_value,
                        "target_text": restored,
                        "based_on_revision_no": new_rev - 1,
                    }
                    applied += 1

                if applied > 0:
                    sfv_w.updated_at = now_ts
                    project_w = session.get(Project, project_id)
                    if project_w is not None:
                        project_w.updated_at = now_ts

            # Usage rows: one per provider/cache interaction (accurate attribution,
            # cache hits charged 0, fallback providers recorded per item).
            for rec in usage_records:
                _record_usage(
                    session,
                    actor=actor,
                    project_id=project_id,
                    document_id=doc_id,
                    correlation_id=correlation_id,
                    source_locale=source_locale,
                    target_locale=target_locale,
                    request_kind="batch",
                    **rec,
                )

            if applied > 0:
                succeeded_item_providers = [
                    r.get("provider_id")
                    for r in results
                    if r and r.get("status") in {"suggested", "applied"} and r.get("provider_id")
                ]
                providers_used = sorted(set(succeeded_item_providers))
                fallback_items = sum(
                    1
                    for r in results
                    if r and r.get("status") in {"suggested", "applied"} and r.get("fallback_from")
                )
                record_audit_event(
                    session,
                    organisation_id=actor.organisation_id,
                    project_id=project_id,
                    actor_id=actor.user_id,
                    action="mt.batch_applied",
                    entity_type="document",
                    entity_id=doc_id,
                    summary=(
                        f"Applied {applied} machine-translation draft(s) "
                        f"({skipped + conflict_skips} skipped, {failed} failed) via "
                        f"{', '.join(providers_used) or chain[0].provider_id}."
                    ),
                    metadata={
                        "correlation_id": correlation_id,
                        "provider_id": chain[0].provider_id,
                        "providers_used": providers_used,
                        "fallback_items": fallback_items,
                        "provider_calls": provider_calls_planned,
                        "cache_hits": cache_hits,
                        "mode": mode,
                        "overwrite_drafts": overwrite_drafts,
                        "segments_applied": applied,
                        "segments_suggested": suggested,
                        "segments_skipped": skipped + conflict_skips,
                        "segments_failed": failed,
                        "deadline_exceeded": deadline_hit,
                        "actor_name": actor.display_name,
                        "actor_role": actor.role,
                    },
                )

            session.commit()
        except CatDomainError:
            session.rollback()
            raise
        except Exception:
            session.rollback()
            raise

    # Defensive: every planned item must have produced exactly one result slot.
    for idx, slot in enumerate(results):
        if slot is None:
            _failed_slot(idx, "INTERNAL_UNEXPECTED", "MT batch item produced no result.")

    items = [r for r in results if r is not None]
    succeeded = applied + suggested
    succeeded_item_providers = [
        r.get("provider_id")
        for r in items
        if r.get("status") in {"suggested", "applied"} and r.get("provider_id")
    ]
    providers_used = list(dict.fromkeys(succeeded_item_providers))

    logger.info(
        "mt.batch document=%s mode=%s primary_provider=%s providers_used=%s applied=%s "
        "suggested=%s skipped=%s failed=%s provider_calls=%s cache_hits=%s deadline=%s "
        "correlation_id=%s",
        doc_id,
        mode,
        chain[0].provider_id,
        providers_used,
        applied,
        suggested,
        skipped + conflict_skips,
        failed,
        provider_calls_planned,
        cache_hits,
        deadline_hit,
        correlation_id,
    )

    return {
        "correlation_id": correlation_id,
        "document_id": doc_id,
        "mode": mode,
        "provider_id": chain[0].provider_id,
        "model_id": effective_model,
        "providers_used": providers_used,
        "deadline_exceeded": deadline_hit,
        "counts": {
            "selected": len(segments),
            "examined": len(plan),
            "succeeded": succeeded,
            "applied": applied,
            "suggested": suggested,
            "skipped": skipped + conflict_skips,
            "failed": failed,
        },
        "items": items,
        "usage": {
            "segments": len(usage_records),
            "provider_calls": provider_calls_planned,
            "cache_hits": cache_hits,
            "char_count": total_chars,
            "latency_ms_total": total_latency,
            "input_tokens": sum_in_tokens,
            "output_tokens": sum_out_tokens,
        },
    }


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
        func.coalesce(func.sum(MtUsageEvent.provider_calls), 0),
        func.coalesce(
            func.sum(
                case(
                    (
                        (MtUsageEvent.provider_calls == 0)
                        & (MtUsageEvent.status == "succeeded"),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ),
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
                "provider_calls": r.provider_calls,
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
            "provider_calls": int(totals[4] or 0) if totals else 0,
            "cache_hits": int(totals[5] or 0) if totals else 0,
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
