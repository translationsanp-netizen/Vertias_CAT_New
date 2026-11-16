"""Phase 5 — Enterprise MT/LLM gateway (provider-independent internal interface).

Layout:
- ``base``       — provider adapter contract, capabilities, request/result/error types.
- ``registry``   — deterministic provider registry and routing resolution.
- ``tag_protection`` — mask/restore inline tags and brace placeholders around providers.
- ``http_json``  — minimal stdlib JSON-over-HTTP transport (injectable for tests).
- ``mock_provider`` / ``openai_compat_provider`` / ``libretranslate_provider`` /
  ``argos_provider`` — adapters. ``argos`` is an optional offline engine: it imports
  ``argostranslate`` lazily and reports itself unavailable when it is not installed.
"""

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
from app.mt.registry import MtProviderRegistry

__all__ = [
    "MtErrorKind",
    "MtLanguagePair",
    "MtProviderAdapter",
    "MtProviderCapabilities",
    "MtProviderError",
    "MtProviderHealth",
    "MtProviderRegistry",
    "MtTranslateRequest",
    "MtTranslateResult",
    "MtUsageMetadata",
]
