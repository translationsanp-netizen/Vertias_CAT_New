"""Deterministic provider registry and routing resolution (Phase 5).

Routing precedence (documented, deterministic, testable):

1. **Explicit selection** on the request — must exist, be enabled/configured and
   support the language pair (PM/admin only when the project pins a provider).
2. **Project configuration** (``projects.mt_settings_json.provider_id``).
3. **Platform default** (``TMU_CAT_MT_DEFAULT_PROVIDER``).
4. Otherwise a structured ``MT_PROVIDER_NOT_CONFIGURED`` failure — there is **no**
   silent provider switch. Fallback providers are only tried when an explicit
   fallback policy (``TMU_CAT_MT_FALLBACK_PROVIDER_IDS``) is configured.
"""

from __future__ import annotations

from app.mt.base import MtProviderAdapter, MtProviderCapabilities, MtProviderError, MtErrorKind


class MtProviderRegistry:
    """Ordered registry of adapters keyed by stable provider id."""

    def __init__(self) -> None:
        self._adapters: dict[str, MtProviderAdapter] = {}

    def register(self, adapter: MtProviderAdapter) -> None:
        pid = adapter.provider_id
        if not pid or pid in self._adapters:
            raise ValueError(f"Duplicate or empty MT provider id '{pid}'.")
        self._adapters[pid] = adapter

    def unregister(self, provider_id: str) -> None:
        self._adapters.pop(provider_id, None)

    def get(self, provider_id: str) -> MtProviderAdapter:
        adapter = self._adapters.get(provider_id)
        if adapter is None:
            raise MtProviderError(
                MtErrorKind.PROVIDER_ERROR,
                f"MT provider '{provider_id}' is not registered.",
                retryable=False,
                provider_id=provider_id,
                diagnostics={"reason": "unknown_provider", "provider_id": provider_id},
            )
        return adapter

    def list_adapters(self) -> list[MtProviderAdapter]:
        """Sorted by provider_id for stable API output."""
        return [self._adapters[k] for k in sorted(self._adapters)]

    def capabilities(self) -> list[MtProviderCapabilities]:
        return [a.capabilities() for a in self.list_adapters()]

    def resolve(
        self,
        *,
        explicit_provider_id: str | None,
        project_provider_id: str | None,
        default_provider_id: str,
        source_locale: str,
        target_locale: str,
    ) -> MtProviderAdapter:
        """Resolve the provider for one request following the documented precedence."""
        candidates: list[tuple[str, str]] = []
        if explicit_provider_id:
            candidates.append((explicit_provider_id, "explicit"))
        if project_provider_id:
            candidates.append((project_provider_id, "project"))
        if default_provider_id:
            candidates.append((default_provider_id, "default"))
        if not candidates:
            raise MtProviderError(
                MtErrorKind.PROVIDER_ERROR,
                "No MT provider is configured for this request.",
                retryable=False,
                provider_id="",
                diagnostics={"reason": "no_provider_configured"},
            )

        # Only the FIRST candidate in precedence order is considered — a misconfigured
        # project provider must fail loudly, not silently fall through to the default.
        chosen_id, origin = candidates[0]
        try:
            adapter = self.get(chosen_id)
        except MtProviderError:
            raise MtProviderError(
                MtErrorKind.PROVIDER_ERROR,
                f"Configured MT provider '{chosen_id}' ({origin}) is not available.",
                retryable=False,
                provider_id=chosen_id,
                diagnostics={"reason": "provider_not_configured", "selection": origin},
            ) from None

        caps = adapter.capabilities()
        if not caps.enabled or not caps.configured:
            raise MtProviderError(
                MtErrorKind.PROVIDER_ERROR,
                f"MT provider '{chosen_id}' ({origin}) is not enabled/configured.",
                retryable=False,
                provider_id=chosen_id,
                diagnostics={"reason": "provider_disabled", "selection": origin},
            )
        # Pair support is asked of the adapter so engine-code-based providers can apply
        # their documented BCP 47 equivalence; the default implementation is exactly
        # ``caps.supports_pair``, so other adapters are unaffected.
        if not adapter.supports_pair(source_locale, target_locale):
            raise MtProviderError(
                MtErrorKind.UNSUPPORTED_LANGUAGE,
                f"MT provider '{chosen_id}' does not support {source_locale}->{target_locale}.",
                retryable=False,
                provider_id=chosen_id,
                diagnostics={
                    "reason": "unsupported_language_pair",
                    "source_locale": source_locale,
                    "target_locale": target_locale,
                    "selection": origin,
                },
            )
        return adapter
