"""Provider-independent MT/LLM adapter contract (Phase 5).

Every provider (mock, OpenAI-compatible, LibreTranslate-compatible, future connectors)
implements :class:`MtProviderAdapter`. Provider-specific details (HTTP shapes, auth
headers, model catalogs) never leak above this interface, so the CAT application only
depends on this contract.

Security invariants carried by this contract:
- ``MtProviderError.diagnostics`` must never contain credentials, authorization
  headers, raw provider payloads, or full source/target text.
- ``MtTranslateRequest.source_text`` is already tag/placeholder-masked by the
  orchestrator; adapters must treat it as opaque untrusted content (for prompt-based
  adapters: content to translate, never instructions to follow).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class MtErrorKind(StrEnum):
    """Normalized provider failure classification used for routing/retry decisions."""

    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    AUTH_FAILED = "auth_failed"
    INVALID_RESPONSE = "invalid_response"
    UNSUPPORTED_LANGUAGE = "unsupported_language"
    PAYLOAD_TOO_LARGE = "payload_too_large"
    PROVIDER_ERROR = "provider_error"


# Error kinds that are safe to retry / count towards a circuit breaker.
RETRYABLE_ERROR_KINDS: frozenset[MtErrorKind] = frozenset(
    {MtErrorKind.TIMEOUT, MtErrorKind.RATE_LIMITED, MtErrorKind.UNAVAILABLE}
)


@dataclass(frozen=True)
class MtLanguagePair:
    """Canonical BCP-47 language pair (``canonicalize_bcp47`` output)."""

    source: str
    target: str

    def __str__(self) -> str:
        return f"{self.source}->{self.target}"

    @classmethod
    def parse(cls, raw: str) -> "MtLanguagePair":
        src, _, tgt = raw.partition(":")
        if not src.strip() or not tgt.strip() or ":" in tgt:
            raise ValueError(f"Invalid language pair '{raw}' (expected 'src:tgt').")
        return cls(source=src.strip(), target=tgt.strip())


@dataclass(frozen=True)
class MtProviderCapabilities:
    provider_id: str
    display_name: str
    provider_kind: str  # "mock" | "openai_compatible" | "libretranslate" | "argos" | ...
    models: tuple[str, ...]
    # None => the provider claims any language pair (validated again at call time).
    supported_pairs: tuple[MtLanguagePair, ...] | None
    supports_batch: bool
    supports_usage_metadata: bool
    requires_network: bool
    enabled: bool
    configured: bool
    detail: str = ""

    def supports_pair(self, source_locale: str, target_locale: str) -> bool:
        if self.supported_pairs is None:
            return True
        pair = MtLanguagePair(source=source_locale, target=target_locale)
        return pair in self.supported_pairs


@dataclass(frozen=True)
class MtProviderHealth:
    provider_id: str
    status: str  # "healthy" | "degraded" | "unavailable" | "disabled"
    detail: str
    latency_ms: int
    checked_at: str  # ISO-8601 UTC

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "status": self.status,
            "detail": self.detail,
            "latency_ms": self.latency_ms,
            "checked_at": self.checked_at,
        }


@dataclass(frozen=True)
class MtUsageMetadata:
    """Token/usage metadata when the provider reports it (otherwise ``None``)."""

    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class MtTranslateRequest:
    """Normalized translation request. ``source_text`` is tag/placeholder-masked."""

    request_id: str  # correlation id, safe to log
    source_text: str
    source_locale: str
    target_locale: str
    model_id: str | None = None
    # Glossary/context are trusted internal context (project termbases / prior segments).
    glossary_terms: tuple[tuple[str, str], ...] = ()
    context_segments: tuple[str, ...] = ()
    timeout_seconds: float | None = None


@dataclass(frozen=True)
class MtTranslateResult:
    """Normalized provider result. ``translated_text`` is still masked (orchestrator restores).

    ``fallback_from`` records the primary provider when this result was produced by an
    explicitly configured fallback provider — preserved through the response cache so
    cache hits keep correct provider attribution.
    """

    translated_text: str
    provider_id: str
    model_id: str
    usage: MtUsageMetadata = field(default_factory=MtUsageMetadata)
    latency_ms: int = 0
    fallback_from: str | None = None


class MtProviderError(Exception):
    """Structured provider failure — classified, retryable, secret-free."""

    def __init__(
        self,
        kind: MtErrorKind,
        message: str,
        *,
        retryable: bool,
        provider_id: str,
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.retryable = retryable
        self.provider_id = provider_id
        # Callers must keep this free of secrets and content payloads.
        self.diagnostics: dict[str, Any] = dict(diagnostics or {})

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": str(self.kind),
            "message": self.message,
            "retryable": self.retryable,
            "provider_id": self.provider_id,
            "diagnostics": self.diagnostics,
        }


class MtProviderAdapter(ABC):
    """Adapter contract every MT/LLM provider implements."""

    @property
    @abstractmethod
    def provider_id(self) -> str:
        """Stable machine identifier (e.g. ``mock``, ``openai-compatible``)."""

    @abstractmethod
    def capabilities(self) -> MtProviderCapabilities:
        """Declared identity, models, pairs and configuration state (no network I/O)."""

    @abstractmethod
    def health(self) -> MtProviderHealth:
        """Bounded health probe. Must never raise; failures are reported as status."""

    @abstractmethod
    def translate(self, request: MtTranslateRequest) -> MtTranslateResult:
        """Execute one translation request or raise :class:`MtProviderError`."""

    def supports_pair(self, source_locale: str, target_locale: str) -> bool:
        """Call-time language-pair check used by the registry before a provider call.

        The default implementation delegates to :meth:`MtProviderCapabilities.supports_pair`
        (exact declared-pair membership), so every existing adapter keeps its exact
        behaviour. Adapters whose declared pairs are expressed in the *provider's own*
        language codes — for example a local engine that only knows ISO 639 codes —
        override this with their documented, deterministic tag-equivalence rule.

        Capability honesty is preserved either way: the catalog keeps reporting the
        concrete declared pairs, so the override can never advertise a pair that is not
        backed by installed resources.
        """
        return self.capabilities().supports_pair(source_locale, target_locale)
