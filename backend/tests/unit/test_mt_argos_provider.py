"""Phase 5 unit suite — Argos Translate offline provider adapter.

Everything here is offline: the optional ``argostranslate`` package is **not**
installed in CI, and the engine surface is exercised through (a) an injected fake
runtime and (b) a synthetic module tree placed in ``sys.modules``. No model is
downloaded, no network call is made, and no real translation engine runs.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.domain.identifiers import canonicalize_bcp47
from app.mt.argos_provider import (
    MODEL_ID_PREFIX,
    ArgosPackageRecord,
    ArgosPythonRuntime,
    ArgosRuntimeUnavailable,
    ArgosTranslateProvider,
)
from app.mt.base import MtErrorKind, MtLanguagePair, MtProviderError, MtTranslateRequest
from app.services.mt_service import MtGatewayRuntime, build_default_registry

# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


class FakeArgosRuntime:
    """Injected engine double: installed models + a deterministic pseudo-translation."""

    def __init__(
        self,
        packages: list[ArgosPackageRecord] | None = None,
        *,
        available: bool = True,
        detail: str = "fake argos runtime",
        error: Exception | None = None,
        output: str | None = None,
    ) -> None:
        self.packages = list(packages or [])
        self._available = available
        self._detail = detail
        self._error = error
        self._output = output
        self.calls: list[tuple[str, str, str]] = []
        self.discovery_calls = 0

    def availability(self) -> tuple[bool, str]:
        return self._available, self._detail

    def installed_packages(self) -> list[ArgosPackageRecord]:
        self.discovery_calls += 1
        return list(self.packages)

    def translate(self, text: str, *, from_code: str, to_code: str) -> str:
        self.calls.append((text, from_code, to_code))
        if self._error is not None:
            raise self._error
        if self._output is not None:
            return self._output
        # Marker keeps protection tokens untouched so the gateway can restore them.
        return f"[{from_code}->{to_code}] {text}"


def _provider(runtime: FakeArgosRuntime, **overrides: object) -> ArgosTranslateProvider:
    kwargs: dict[str, object] = {
        "runtime": runtime,
        "enabled": True,
        "packages_dir": "",
        "pairs": "",
        "language_aliases": "",
        "allow_pivot": False,
        "max_text_chars": 5000,
    }
    kwargs.update(overrides)
    return ArgosTranslateProvider(**kwargs)  # type: ignore[arg-type]


def _request(
    text: str = "Hello world.", *, source: str = "en-US", target: str = "fa-AF"
) -> MtTranslateRequest:
    return MtTranslateRequest(
        request_id="req-1",
        source_text=text,
        source_locale=source,
        target_locale=target,
    )


EN_FA = ArgosPackageRecord(from_code="en", to_code="fa", package_version="1.9")
EN_PS = ArgosPackageRecord(from_code="en", to_code="ps", package_version="1.9")
FA_EN = ArgosPackageRecord(from_code="fa", to_code="en", package_version="1.9")
AR_EN = ArgosPackageRecord(from_code="ar", to_code="en", package_version="1.9")


def _settings(tmp_path, **overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": f"sqlite:///{(tmp_path / 'argos_unit.db').as_posix()}",
        "storage_root": tmp_path / "store_argos_unit",
        "environment": "test",
        "render_worker_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Contract & registry
# ---------------------------------------------------------------------------


def test_adapter_contract_shape_and_offline_declaration() -> None:
    provider = _provider(FakeArgosRuntime([EN_FA]))
    caps = provider.capabilities()
    assert provider.provider_id == "argos"
    assert caps.provider_id == "argos"
    assert caps.provider_kind == "argos"
    assert caps.requires_network is False  # local inference only
    assert caps.supports_batch is False
    assert caps.supports_usage_metadata is False
    assert caps.enabled is True and caps.configured is True
    assert caps.models == (f"{MODEL_ID_PREFIX}en->fa",)
    assert caps.supported_pairs == (MtLanguagePair(source="en", target="fa"),)


def test_registry_registers_argos_and_keeps_mock_as_default(tmp_path) -> None:
    fake = FakeArgosRuntime([EN_FA, EN_PS])
    registry = build_default_registry(_settings(tmp_path), argos_runtime=fake)
    by_id = {adapter.provider_id: adapter for adapter in registry.list_adapters()}
    assert set(by_id) == {"mock", "openai-compatible", "libretranslate", "argos"}
    assert registry.capabilities()  # catalog builds without raising

    # Deterministic routing is unchanged: default is still the mock provider.
    default = registry.resolve(
        explicit_provider_id=None,
        project_provider_id=None,
        default_provider_id="mock",
        source_locale="en-US",
        target_locale="fa-AF",
    )
    assert default.provider_id == "mock"

    # A project pin selects the offline engine for a supported pair only.
    pinned = registry.resolve(
        explicit_provider_id=None,
        project_provider_id="argos",
        default_provider_id="mock",
        source_locale="en-US",
        target_locale="fa-AF",
    )
    assert pinned.provider_id == "argos"

    with pytest.raises(MtProviderError) as exc:
        registry.resolve(
            explicit_provider_id=None,
            project_provider_id="argos",
            default_provider_id="mock",
            source_locale="en-US",
            target_locale="ar",
        )
    assert exc.value.kind == MtErrorKind.UNSUPPORTED_LANGUAGE
    assert exc.value.diagnostics["reason"] == "unsupported_language_pair"


def test_gateway_runtime_accepts_injected_argos_runtime(tmp_path) -> None:
    fake = FakeArgosRuntime([EN_FA])
    runtime = MtGatewayRuntime.build(_settings(tmp_path), argos_runtime=fake)
    caps = runtime.registry.get("argos").capabilities()
    assert caps.enabled is True
    assert caps.models == (f"{MODEL_ID_PREFIX}en->fa",)


def test_default_registry_disables_argos_when_dependency_is_absent(tmp_path) -> None:
    """In CI ``argostranslate`` is not installed: honest disabled catalog entry."""
    registry = build_default_registry(_settings(tmp_path))
    caps = registry.get("argos").capabilities()
    assert caps.enabled is False
    assert caps.configured is False
    assert caps.models == ()
    assert caps.supported_pairs == ()
    assert "not installed" in caps.detail
    health = registry.get("argos").health()
    assert health.status == "unavailable"
    # And it is not selected even if a project pins it.
    with pytest.raises(MtProviderError) as exc:
        registry.resolve(
            explicit_provider_id=None,
            project_provider_id="argos",
            default_provider_id="mock",
            source_locale="en-US",
            target_locale="fa-AF",
        )
    assert exc.value.diagnostics["reason"] == "provider_disabled"


def test_importing_the_adapter_does_not_import_the_engine() -> None:
    """The dependency stays optional — importing the module must not require it."""
    assert "argostranslate" not in sys.modules
    import app.mt.argos_provider as module  # noqa: F401  (already imported by the suite)

    assert "argostranslate" not in sys.modules


# ---------------------------------------------------------------------------
# Dependency missing / model missing / discovery
# ---------------------------------------------------------------------------


def test_dependency_missing_is_reported_and_classified() -> None:
    provider = ArgosTranslateProvider()  # real lazy runtime, engine not installed
    assert provider.health().status == "unavailable"
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.kind == MtErrorKind.PROVIDER_ERROR
    assert exc.value.retryable is False
    assert exc.value.diagnostics["reason"] == "dependency_unavailable"
    # No filesystem path or engine message leaks into the diagnostics.
    assert "argostranslate" not in str(exc.value.diagnostics).lower()


def test_model_missing_is_distinct_from_dependency_missing() -> None:
    provider = _provider(FakeArgosRuntime([], available=True))
    caps = provider.capabilities()
    assert caps.enabled is False and caps.configured is False
    assert "no translation models" in caps.detail
    assert provider.health().status == "degraded"
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "model_unavailable"
    assert exc.value.diagnostics["installed_models"] == 0


def test_discovery_failure_disables_the_adapter_without_raising() -> None:
    class BrokenRuntime(FakeArgosRuntime):
        def installed_packages(self) -> list[ArgosPackageRecord]:
            raise FileNotFoundError("packages dir missing")

    provider = _provider(BrokenRuntime())
    caps = provider.capabilities()
    assert caps.enabled is False
    assert "discovery failed" in caps.detail
    assert "packages dir missing" not in caps.detail  # message/path not echoed
    assert provider.health().status == "unavailable"


def test_installed_model_discovery_dedupes_and_ignores_invalid_records() -> None:
    runtime = FakeArgosRuntime(
        [
            ArgosPackageRecord(from_code="EN", to_code="FA", package_version="1.0"),
            ArgosPackageRecord(from_code="en", to_code="fa", package_version="2.0"),
            ArgosPackageRecord(from_code="en", to_code=""),  # ignored: no target
            ArgosPackageRecord(from_code="fa", to_code="fa"),  # ignored: same language
            ArgosPackageRecord(from_code="en", to_code="ar"),  # kept
        ]
    )
    provider = _provider(runtime)
    caps = provider.capabilities()
    assert caps.models == (
        f"{MODEL_ID_PREFIX}en->ar",
        f"{MODEL_ID_PREFIX}en->fa",
    )
    # Highest declared package version wins deterministically.
    assert {p.from_code: p.package_version for p in provider._snapshot().packages} == {
        "en": "2.0"
    }


def test_discovery_is_cached_and_can_be_refreshed() -> None:
    runtime = FakeArgosRuntime([EN_FA])
    provider = _provider(runtime)
    provider.capabilities()
    provider.capabilities()
    assert runtime.discovery_calls == 1
    provider.refresh()
    provider.capabilities()
    assert runtime.discovery_calls == 2


def test_operator_kill_switch_disables_even_when_installed() -> None:
    provider = _provider(FakeArgosRuntime([EN_FA]), enabled=False)
    caps = provider.capabilities()
    assert caps.enabled is False
    assert "Disabled by TMU_CAT_MT_ARGOS_ENABLED" in caps.detail
    assert provider.health().status == "disabled"
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "provider_disabled"


# ---------------------------------------------------------------------------
# Language pairs & normalization
# ---------------------------------------------------------------------------


def test_region_tagged_locales_match_primary_subtag_models() -> None:
    provider = _provider(FakeArgosRuntime([EN_FA]))
    assert provider.supports_pair("en-US", "fa-AF") is True
    assert provider.supports_pair("en-GB", "fa") is True
    # An installed en->fa model must never be claimed for other languages.
    assert provider.supports_pair("en-US", "ps-AF") is False
    assert provider.supports_pair("en-US", "ar") is False
    assert provider.supports_pair("prs", "en-US") is False


def test_pashto_and_arabic_are_only_reported_when_installed() -> None:
    without = _provider(FakeArgosRuntime([EN_FA]))
    assert without.supports_pair("en-US", "ps-AF") is False
    assert without.supports_pair("ar", "en-US") is False

    with_models = _provider(FakeArgosRuntime([EN_FA, EN_PS, AR_EN]))
    caps = with_models.capabilities()
    assert {
        (p.source, p.target) for p in caps.supported_pairs
    } == {("en", "fa"), ("en", "ps"), ("ar", "en")}
    assert with_models.supports_pair("en-US", "ps-AF") is True
    assert with_models.supports_pair("ar", "en-US") is True


def test_region_tagged_engine_models_still_match() -> None:
    provider = _provider(FakeArgosRuntime([ArgosPackageRecord(from_code="pt-BR", to_code="en")]))
    assert provider.supports_pair("pt-BR", "en-US") is True
    assert provider.supports_pair("pt-PT", "en-US") is False


def test_language_alias_mapping_is_explicit_and_opt_in() -> None:
    # ``prs`` (Dari) has no Argos model; a fa model is only used when the operator
    # says so explicitly. No implicit aliasing is performed by the adapter.
    assert _provider(FakeArgosRuntime([EN_FA])).supports_pair("en-US", "prs") is False
    aliased = _provider(
        FakeArgosRuntime([EN_FA]), language_aliases="prs:fa, ps-AF:ps"
    )
    assert aliased.supports_pair("en-US", "prs") is True
    result = aliased.translate(_request(target="prs"))
    assert result.model_id == f"{MODEL_ID_PREFIX}en->fa"


def test_pair_allowlist_restricts_and_never_advertises_absent_models() -> None:
    provider = _provider(
        FakeArgosRuntime([EN_FA, EN_PS]), pairs="en-US:fa-AF"
    )
    caps = provider.capabilities()
    assert caps.supported_pairs == (MtLanguagePair(source="en-US", target="fa-AF"),)
    assert provider.supports_pair("en-US", "fa-AF") is True
    assert provider.supports_pair("en-US", "ps-AF") is False
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request(target="ps-AF"))
    assert exc.value.kind == MtErrorKind.UNSUPPORTED_LANGUAGE

    # Allowed pair, but the model is not installed -> still refused (no fabrication),
    # and the allowlist entry is not advertised either.
    missing = _provider(FakeArgosRuntime([EN_FA]), pairs="en-US:ps-AF")
    assert missing.capabilities().supported_pairs == ()
    assert missing.supports_pair("en-US", "ps-AF") is False
    with pytest.raises(MtProviderError) as exc:
        missing.translate(_request(target="ps-AF"))
    assert exc.value.kind == MtErrorKind.UNSUPPORTED_LANGUAGE


def test_pivot_routing_is_explicit_opt_in() -> None:
    packages = [EN_FA, FA_EN, AR_EN]
    off = _provider(FakeArgosRuntime(packages))
    assert off.supports_pair("ar", "fa") is False

    on = _provider(FakeArgosRuntime(packages), allow_pivot=True)
    assert on.supports_pair("ar", "fa") is True  # ar->en->fa
    result = on.translate(_request("نص", source="ar", target="fa"))
    assert result.model_id == f"{MODEL_ID_PREFIX}ar->fa"
    assert [call[1:] for call in on._runtime.calls] == [("ar", "en"), ("en", "fa")]


# ---------------------------------------------------------------------------
# Translation behaviour
# ---------------------------------------------------------------------------


def test_successful_local_translation_returns_normalized_result() -> None:
    runtime = FakeArgosRuntime([EN_FA])
    provider = _provider(runtime)
    result = provider.translate(_request("⟦T0⟧Hello⟦/T0⟧"))
    assert result.provider_id == "argos"
    assert result.model_id == f"{MODEL_ID_PREFIX}en->fa"
    assert result.translated_text.startswith("[en->fa] ")
    assert result.fallback_from is None
    assert result.latency_ms >= 0
    assert result.usage.input_tokens is None and result.usage.output_tokens is None
    # The engine receives masked text and engine codes, never CAT locales.
    assert runtime.calls == [("⟦T0⟧Hello⟦/T0⟧", "en", "fa")]


def test_empty_and_whitespace_payloads_are_rejected_safely() -> None:
    provider = _provider(FakeArgosRuntime([EN_FA]))
    for text in ("", "   ", "\n\t"):
        with pytest.raises(MtProviderError) as exc:
            provider.translate(_request(text))
        assert exc.value.diagnostics["reason"] == "empty_payload"
        assert exc.value.retryable is False
    assert provider._runtime.calls == []  # engine never invoked


def test_oversized_payload_is_rejected_not_truncated() -> None:
    runtime = FakeArgosRuntime([EN_FA])
    provider = _provider(runtime, max_text_chars=10)
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request("x" * 11))
    assert exc.value.kind == MtErrorKind.PAYLOAD_TOO_LARGE
    assert exc.value.diagnostics == {
        "reason": "text_too_large",
        "char_count": 11,
        "max_text_chars": 10,
    }
    assert runtime.calls == []


def test_engine_exception_is_classified_without_leaking_text() -> None:
    secret = "CONFIDENTIAL SOURCE SEGMENT"
    runtime = FakeArgosRuntime(
        [EN_FA], error=RuntimeError(f"model exploded while translating: {secret}")
    )
    provider = _provider(runtime)
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request(secret))
    assert exc.value.kind == MtErrorKind.PROVIDER_ERROR
    assert exc.value.retryable is False
    assert exc.value.diagnostics["reason"] == "translation_failed"
    assert exc.value.diagnostics["error_type"] == "RuntimeError"
    assert secret not in exc.value.message
    assert secret not in str(exc.value.diagnostics)


def test_missing_engine_model_is_reported_as_model_unavailable() -> None:
    provider = _provider(FakeArgosRuntime([EN_FA], error=LookupError("no route")))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "model_unavailable"
    assert exc.value.diagnostics["source_code"] == "en"

    attribute_style = _provider(FakeArgosRuntime([EN_FA], error=AttributeError("none")))
    with pytest.raises(MtProviderError) as exc:
        attribute_style.translate(_request())
    assert exc.value.diagnostics["reason"] == "model_unavailable"


def test_empty_engine_output_fails_closed() -> None:
    provider = _provider(FakeArgosRuntime([EN_FA], output="   "))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.kind == MtErrorKind.INVALID_RESPONSE
    assert exc.value.diagnostics["reason"] == "empty_translation"


def test_model_policy_is_enforced_by_the_adapter() -> None:
    provider = _provider(FakeArgosRuntime([EN_FA, EN_PS]))
    request = MtTranslateRequest(
        request_id="req-2",
        source_text="Hello",
        source_locale="en-US",
        target_locale="fa-AF",
        model_id=f"{MODEL_ID_PREFIX}en->fa",
    )
    assert provider.translate(request).model_id == f"{MODEL_ID_PREFIX}en->fa"

    with pytest.raises(MtProviderError) as exc:
        provider.translate(
            MtTranslateRequest(
                request_id="req-3",
                source_text="Hello",
                source_locale="en-US",
                target_locale="fa-AF",
                model_id="ghost-model",
            )
        )
    assert exc.value.diagnostics["reason"] == "model_not_allowed"

    # A declared model that cannot serve the requested pair is refused.
    with pytest.raises(MtProviderError) as exc:
        provider.translate(
            MtTranslateRequest(
                request_id="req-4",
                source_text="Hello",
                source_locale="en-US",
                target_locale="ps-AF",
                model_id=f"{MODEL_ID_PREFIX}en->fa",
            )
        )
    assert exc.value.kind == MtErrorKind.UNSUPPORTED_LANGUAGE


def test_capabilities_supported_pairs_agree_with_call_time_matching() -> None:
    provider = _provider(FakeArgosRuntime([EN_FA, EN_PS, AR_EN]))
    caps = provider.capabilities()
    for pair in caps.supported_pairs:
        assert provider.supports_pair(pair.source, pair.target) is True
    # Full tags resolve through the documented equivalence, not through the catalog.
    assert provider.supports_pair("en-US", "fa-AF") is True
    assert canonicalize_bcp47("fa-af") == "fa-AF"


# ---------------------------------------------------------------------------
# Default (real) runtime against a synthetic engine module tree
# ---------------------------------------------------------------------------


class _FakeInstalledPackage:
    def __init__(self, from_code: str, to_code: str, package_version: str = "1.9") -> None:
        self.from_code = from_code
        self.to_code = to_code
        self.package_version = package_version
        self.from_name = from_code.upper()
        self.to_name = to_code.upper()
        self.type = "translate"


class _FakeTranslation:
    def __init__(self, from_code: str, to_code: str) -> None:
        self.from_code = from_code
        self.to_code = to_code

    def translate(self, text: str) -> str:
        return f"<{self.from_code}->{self.to_code}>{text}"


@pytest.fixture()
def fake_argos_modules(monkeypatch):
    """Install a synthetic ``argostranslate`` tree that records forbidden calls."""
    calls: dict[str, int] = {
        "get_installed_packages": 0,
        "network": 0,
        "install": 0,
        "index": 0,
        "translate": 0,
    }
    packages = [_FakeInstalledPackage("en", "fa"), _FakeInstalledPackage("en", "ps")]
    routes = {("en", "fa"): _FakeTranslation("en", "fa")}

    def get_installed_packages(path=None):
        calls["get_installed_packages"] += 1
        assert path is None or str(path) == "/nonexistent-ignored"
        return list(packages)

    def get_translation_from_codes(src: str, dst: str):
        calls["translate"] += 1
        route = routes.get((src, dst))
        if route is None:
            raise AttributeError("no such language")
        return route

    def _forbidden(*args, **kwargs):
        raise AssertionError("the Argos adapter must never call this")

    package_module = SimpleNamespace(
        get_installed_packages=get_installed_packages,
        update_package_index=_forbidden,
        get_available_packages=_forbidden,
        install_from_path=_forbidden,
        install_from_url=_forbidden,
    )
    translate_module = SimpleNamespace(get_translation_from_codes=get_translation_from_codes)
    monkeypatch.setitem(sys.modules, "argostranslate", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "argostranslate.package", package_module)
    monkeypatch.setitem(sys.modules, "argostranslate.translate", translate_module)
    return SimpleNamespace(calls=calls, packages=packages, routes=routes)


def test_default_runtime_discovers_and_translates_without_network(fake_argos_modules) -> None:
    import urllib.request

    def _no_network(*args, **kwargs):
        raise AssertionError("the Argos adapter must never perform network I/O")

    original = urllib.request.urlopen
    urllib.request.urlopen = _no_network  # type: ignore[assignment]
    try:
        runtime = ArgosPythonRuntime()
        available, detail = runtime.availability()
        assert available is True
        assert "offline" in detail

        provider = _provider(runtime)
        caps = provider.capabilities()
        assert caps.models == (f"{MODEL_ID_PREFIX}en->fa", f"{MODEL_ID_PREFIX}en->ps")
        result = provider.translate(_request("Hello"))
        assert result.translated_text == "<en->fa>Hello"
        assert result.model_id == f"{MODEL_ID_PREFIX}en->fa"

        # Discovery happened; nothing install/index/network related was touched,
        # and no model was installed as a side effect.
        assert fake_argos_modules.calls["get_installed_packages"] >= 1
        assert fake_argos_modules.calls["network"] == 0
        assert fake_argos_modules.calls["install"] == 0
        assert fake_argos_modules.calls["index"] == 0
        assert len(fake_argos_modules.packages) == 2  # unchanged
    finally:
        urllib.request.urlopen = original  # type: ignore[assignment]


def test_default_runtime_reports_missing_route_as_model_unavailable(
    fake_argos_modules,
) -> None:
    provider = _provider(ArgosPythonRuntime())
    # en->ps is installed but has no route object in the fake engine.
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request(target="ps-AF"))
    assert exc.value.diagnostics["reason"] == "model_unavailable"
    assert exc.value.diagnostics["target_code"] == "ps"


def test_default_runtime_passes_packages_dir_explicitly(monkeypatch, tmp_path) -> None:
    seen: dict[str, object] = {}

    def get_installed_packages(path=None):
        seen["path"] = path
        return [_FakeInstalledPackage("en", "fa")]

    monkeypatch.setitem(sys.modules, "argostranslate", SimpleNamespace())
    monkeypatch.setitem(
        sys.modules,
        "argostranslate.package",
        SimpleNamespace(get_installed_packages=get_installed_packages),
    )
    monkeypatch.setitem(
        sys.modules, "argostranslate.translate", SimpleNamespace()
    )
    runtime = ArgosPythonRuntime(packages_dir=str(tmp_path / "models"))
    records = runtime.installed_packages()
    assert [r.model_id for r in records] == [f"{MODEL_ID_PREFIX}en->fa"]
    assert str(seen["path"]).endswith("models")  # local directory scan only


def test_default_runtime_unavailable_when_engine_import_fails(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "argostranslate.package", None)
    runtime = ArgosPythonRuntime()
    available, detail = runtime.availability()
    assert available is False
    assert "not installed" in detail
    with pytest.raises(ArgosRuntimeUnavailable):
        runtime.installed_packages()
