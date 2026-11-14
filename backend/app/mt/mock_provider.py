"""Deterministic mock MT provider for development, CI and staging (Phase 5).

Zero credentials, zero network. The mock performs **no linguistic translation**: it
returns the (masked) input unchanged so the full gateway pipeline — tag masking,
validation, routing, caching, usage accounting, authorization, and the CAT suggestion
UI — can be exercised deterministically. Its output is metadata-marked
(``provider_id="mock"``) and is never presented as a real translation.
"""

from __future__ import annotations

from datetime import UTC, datetime
import time

from app.mt.base import (
    MtErrorKind,
    MtProviderAdapter,
    MtProviderCapabilities,
    MtProviderError,
    MtProviderHealth,
    MtTranslateRequest,
    MtTranslateResult,
    MtUsageMetadata,
)


class MockMtProvider(MtProviderAdapter):
    """Offline identity provider — deterministic, thread-safe, credential-free."""

    PROVIDER_ID = "mock"
    MODEL_ID = "mock-v1"

    @property
    def provider_id(self) -> str:
        return self.PROVIDER_ID

    def capabilities(self) -> MtProviderCapabilities:
        return MtProviderCapabilities(
            provider_id=self.PROVIDER_ID,
            display_name="Deterministic Mock (offline)",
            provider_kind="mock",
            models=(self.MODEL_ID,),
            supported_pairs=None,  # any pair — identity behaviour is locale-agnostic
            supports_batch=True,
            supports_usage_metadata=False,
            requires_network=False,
            enabled=True,
            configured=True,
            detail="Offline identity provider for development, CI and staging.",
        )

    def health(self) -> MtProviderHealth:
        return MtProviderHealth(
            provider_id=self.PROVIDER_ID,
            status="healthy",
            detail="Offline mock provider is always available.",
            latency_ms=0,
            checked_at=datetime.now(UTC).isoformat(),
        )

    def translate(self, request: MtTranslateRequest) -> MtTranslateResult:
        if not request.source_text:
            raise MtProviderError(
                MtErrorKind.INVALID_RESPONSE,
                "Mock provider received an empty request.",
                retryable=False,
                provider_id=self.PROVIDER_ID,
            )
        model_id = request.model_id or self.MODEL_ID
        if request.model_id and request.model_id != self.MODEL_ID:
            raise MtProviderError(
                MtErrorKind.INVALID_RESPONSE,
                f"Mock provider does not offer model '{request.model_id}'.",
                retryable=False,
                provider_id=self.PROVIDER_ID,
                diagnostics={"reason": "unknown_model", "model_id": request.model_id},
            )
        started = time.monotonic()
        latency = max(1, int((time.monotonic() - started) * 1000))
        return MtTranslateResult(
            translated_text=request.source_text,  # identity — tokens restored later
            provider_id=self.PROVIDER_ID,
            model_id=model_id,
            usage=MtUsageMetadata(input_tokens=None, output_tokens=None),
            latency_ms=latency,
        )
