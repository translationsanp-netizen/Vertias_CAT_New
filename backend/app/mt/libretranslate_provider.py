"""LibreTranslate-compatible self-hosted/open-source MT adapter (Phase 5).

Implements the standard LibreTranslate HTTP contract (``POST {base}/translate`` and
``GET {base}/languages``) so any LibreTranslate-compatible service — a locally
deployed instance, a community mirror, or a compatible open-source engine — can be
wired in without changing the CAT application.

Zero-cost notes:
- Nothing is deployed or purchased by this repository; the adapter is disabled unless
  ``TMU_CAT_MT_LIBRETRANSLATE_BASE_URL`` is explicitly configured.
- Capability discovery: optional ``TMU_CAT_MT_LIBRETRANSLATE_PAIRS`` (``src:tgt,...``)
  declares supported pairs up front; when empty, the adapter claims any pair and
  revalidates against the service's ``/languages`` catalog at call time (cached),
  failing closed with ``MT_UNSUPPORTED_LANGUAGE_PAIR`` when the pair is missing.

Privacy: the masked source text is sent to the configured endpoint only. The optional
API key travels as a form field and is never echoed back, logged, or stored.
"""

from __future__ import annotations

from datetime import UTC, datetime
import time
from typing import Any

from app.domain.identifiers import canonicalize_bcp47
from app.mt.base import (
    MtErrorKind,
    MtLanguagePair,
    MtProviderAdapter,
    MtProviderCapabilities,
    MtProviderError,
    MtProviderHealth,
    MtTranslateRequest,
    MtTranslateResult,
    MtUsageMetadata,
)
from app.mt.http_json import (
    GetJsonFn,
    MtHttpError,
    PostJsonFn,
    default_get_json,
    default_post_json,
)

_LANGUAGE_CACHE_TTL_SECONDS = 300.0


def _primary_subtag(locale: str) -> str:
    return canonicalize_bcp47(locale).split("-")[0]


def _classify(exc: MtHttpError, provider_id: str) -> MtProviderError:
    status = exc.status
    if exc.kind == "timeout":
        return MtProviderError(
            MtErrorKind.TIMEOUT,
            "LibreTranslate-compatible service timed out.",
            retryable=True,
            provider_id=provider_id,
        )
    if status in (401, 403):
        return MtProviderError(
            MtErrorKind.AUTH_FAILED,
            "LibreTranslate-compatible service rejected the credentials.",
            retryable=False,
            provider_id=provider_id,
            diagnostics={"http_status": status},
        )
    if status == 429:
        return MtProviderError(
            MtErrorKind.RATE_LIMITED,
            "LibreTranslate-compatible service rate limit reached.",
            retryable=True,
            provider_id=provider_id,
            diagnostics={"http_status": 429},
        )
    if exc.kind == "network":
        return MtProviderError(
            MtErrorKind.UNAVAILABLE,
            "LibreTranslate-compatible service unreachable.",
            retryable=True,
            provider_id=provider_id,
        )
    if exc.kind == "invalid_response":
        return MtProviderError(
            MtErrorKind.INVALID_RESPONSE,
            "LibreTranslate-compatible service response exceeded the size cap.",
            retryable=False,
            provider_id=provider_id,
        )
    if status is not None and status >= 500:
        return MtProviderError(
            MtErrorKind.UNAVAILABLE,
            "LibreTranslate-compatible service is unavailable.",
            retryable=True,
            provider_id=provider_id,
            diagnostics={"http_status": status},
        )
    return MtProviderError(
        MtErrorKind.PROVIDER_ERROR,
        f"LibreTranslate-compatible service rejected the request (HTTP {status or 'error'}).",
        retryable=False,
        provider_id=provider_id,
        diagnostics={"http_status": status} if status else {},
    )


class LibreTranslateProvider(MtProviderAdapter):
    provider_id = "libretranslate"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        pairs: str = "",
        timeout_seconds: float = 20.0,
        max_response_bytes: int = 1_048_576,
        post_json: PostJsonFn | None = None,
        get_json: GetJsonFn | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._max_response_bytes = max_response_bytes
        self._post_json = post_json or default_post_json
        self._get_json = get_json or default_get_json
        self._pairs: tuple[MtLanguagePair, ...] | None = None
        if pairs.strip():
            parsed: list[MtLanguagePair] = []
            for chunk in pairs.split(","):
                if chunk.strip():
                    parsed.append(MtLanguagePair.parse(chunk.strip()))
            self._pairs = tuple(parsed)
        self._language_cache: set[str] | None = None
        self._language_cache_at: float = 0.0

    @property
    def configured(self) -> bool:
        return bool(self._base_url)

    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/json"}

    def capabilities(self) -> MtProviderCapabilities:
        configured = self.configured
        return MtProviderCapabilities(
            provider_id=self.provider_id,
            display_name="LibreTranslate-compatible (self-hosted / open source)",
            provider_kind="libretranslate",
            models=("libretranslate-default",),
            supported_pairs=self._pairs,
            supports_batch=False,
            supports_usage_metadata=False,
            requires_network=True,
            enabled=configured,
            configured=configured,
            detail=(
                "Configured via TMU_CAT_MT_LIBRETRANSLATE_BASE_URL."
                if configured
                else "Not configured (TMU_CAT_MT_LIBRETRANSLATE_BASE_URL is empty)."
            ),
        )

    def _fetch_languages(self) -> set[str]:
        """Fetch/cache the service language catalog (primary subtags)."""
        now = time.monotonic()
        if self._language_cache is not None and (now - self._language_cache_at) < _LANGUAGE_CACHE_TTL_SECONDS:
            return self._language_cache
        resp = self._get_json(
            f"{self._base_url}/languages",
            self._headers(),
            self._timeout_seconds,
            self._max_response_bytes,
        )
        if not (200 <= resp.status < 300) or not isinstance(resp.body, list):
            raise MtHttpError(kind="http", message="languages probe failed", status=resp.status)
        codes: set[str] = set()
        for item in resp.body:
            if isinstance(item, dict) and isinstance(item.get("code"), str):
                codes.add(item["code"].lower())
        self._language_cache = codes
        self._language_cache_at = now
        return codes

    def health(self) -> MtProviderHealth:
        started = time.monotonic()
        checked = datetime.now(UTC).isoformat()
        if not self.configured:
            return MtProviderHealth(
                provider_id=self.provider_id,
                status="disabled",
                detail="TMU_CAT_MT_LIBRETRANSLATE_BASE_URL is empty.",
                latency_ms=0,
                checked_at=checked,
            )
        try:
            codes = self._fetch_languages()
        except MtHttpError as exc:
            return MtProviderHealth(
                provider_id=self.provider_id,
                status="unavailable",
                detail=f"Language catalog probe failed ({exc.kind}).",
                latency_ms=int((time.monotonic() - started) * 1000),
                checked_at=checked,
            )
        if not codes:
            return MtProviderHealth(
                provider_id=self.provider_id,
                status="degraded",
                detail="Language catalog is empty.",
                latency_ms=int((time.monotonic() - started) * 1000),
                checked_at=checked,
            )
        return MtProviderHealth(
            provider_id=self.provider_id,
            status="healthy",
            detail=f"Service reachable with {len(codes)} language(s).",
            latency_ms=int((time.monotonic() - started) * 1000),
            checked_at=checked,
        )

    def translate(self, request: MtTranslateRequest) -> MtTranslateResult:
        if not self.configured:
            raise MtProviderError(
                MtErrorKind.PROVIDER_ERROR,
                "LibreTranslate-compatible service is not configured.",
                retryable=False,
                provider_id=self.provider_id,
                diagnostics={"reason": "not_configured"},
            )
        if request.model_id and request.model_id != "libretranslate-default":
            raise MtProviderError(
                MtErrorKind.PROVIDER_ERROR,
                f"Model '{request.model_id}' is not permitted by the configured provider policy.",
                retryable=False,
                provider_id=self.provider_id,
                diagnostics={"reason": "model_not_allowed", "model_id": request.model_id},
            )
        src = _primary_subtag(request.source_locale)
        tgt = _primary_subtag(request.target_locale)
        if self._pairs is not None:
            pair = MtLanguagePair(source=request.source_locale, target=request.target_locale)
            if pair not in self._pairs:
                raise MtProviderError(
                    MtErrorKind.UNSUPPORTED_LANGUAGE,
                    f"Language pair {pair} is not allowed for this provider.",
                    retryable=False,
                    provider_id=self.provider_id,
                    diagnostics={"reason": "unsupported_language_pair", "pair": str(pair)},
                )
        else:
            # Dynamic capability discovery — fail closed on unknown languages.
            try:
                codes = self._fetch_languages()
            except MtHttpError as exc:
                raise _classify(exc, self.provider_id) from None
            if src not in codes or tgt not in codes:
                raise MtProviderError(
                    MtErrorKind.UNSUPPORTED_LANGUAGE,
                    f"Service does not support {src}->{tgt}.",
                    retryable=False,
                    provider_id=self.provider_id,
                    diagnostics={
                        "reason": "unsupported_language_pair",
                        "source_language": src,
                        "target_language": tgt,
                    },
                )

        payload: dict[str, Any] = {
            "q": request.source_text,
            "source": src,
            "target": tgt,
            "format": "text",
        }
        if self._api_key:
            payload["api_key"] = self._api_key  # form field; never echoed back

        started = time.monotonic()
        try:
            resp = self._post_json(
                f"{self._base_url}/translate",
                payload,
                self._headers(),
                request.timeout_seconds or self._timeout_seconds,
                self._max_response_bytes,
            )
        except MtHttpError as exc:
            raise _classify(exc, self.provider_id) from None

        latency = int((time.monotonic() - started) * 1000)
        if not (200 <= resp.status < 300):
            raise _classify(
                MtHttpError(kind="http", message="http", status=resp.status),
                self.provider_id,
            )
        body = resp.body
        translated = body.get("translatedText") if isinstance(body, dict) else None
        if not isinstance(translated, str) or not translated.strip():
            raise MtProviderError(
                MtErrorKind.INVALID_RESPONSE,
                "LibreTranslate-compatible service returned an empty translation.",
                retryable=False,
                provider_id=self.provider_id,
            )
        return MtTranslateResult(
            translated_text=translated,
            provider_id=self.provider_id,
            model_id="libretranslate-default",
            usage=MtUsageMetadata(),  # service does not report token usage
            latency_ms=latency,
        )
