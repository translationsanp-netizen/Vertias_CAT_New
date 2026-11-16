"""Phase 5 unit suite — the Argos adapter against the **real** pinned engine.

``test_mt_argos_runtime.py`` proves the adapter's contract against a faithful stub
of ``argostranslate`` (no dependency, runs everywhere). This module repeats the
offline/custom-directory guarantees against the genuine library, because the stub
cannot prove that the *real* engine never reaches the network.

The suite is **skipped** unless ``argostranslate`` is importable; the optional extra
is deliberately not part of the API/CI installation (``pip install -e
'backend[argos]'`` installs ~1 GB of inference dependencies, which has no place in
the default test job). Run it explicitly in a dedicated environment::

    python -m venv /tmp/argos_venv
    /tmp/argos_venv/bin/pip install "argostranslate>=1.9.6,<2.0.0" "pytest>=8"
    cd backend && PYTHONPATH=. /tmp/argos_venv/bin/python -m pytest \
        tests/unit/test_mt_argos_real_engine.py -v

Every test runs with **outbound network blocked at the socket layer** plus the
``urllib`` download helpers patched to raise, so any attempted download, package
index refresh or remote model call fails the test instead of silently reaching the
internet. Synthetic model directories are used: no real ``.argosmodel`` and no
weights are shipped with, or downloaded by, this repository.

Known engine limitation (documented in ``docs/phase5-mt-llm-gateway.md`` §2.1): the
sentence splitter Argos builds itself is not offline-safe for the ``stanza`` or
``spacy`` configurations, so those are refused rather than exercised.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import socket
import urllib.request
from types import SimpleNamespace

import pytest

from app.mt import argos_provider
from app.mt.argos_provider import (
    ArgosOfflineGuardError,
    ArgosPythonRuntime,
    ArgosTranslateProvider,
)
from app.mt.base import MtErrorKind, MtProviderError, MtTranslateRequest

pytest.importorskip(
    "argostranslate",
    reason="optional dependency: install backend[argos] to run the real-engine suite",
)


# ---------------------------------------------------------------------------
# Isolation: fake "engine default" directory, blocked network, engine cache reset
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def blocked_network(monkeypatch):
    """Fail any outbound connection attempt and record it."""
    attempts: list[str] = []

    def _blocked(*_args: object, **_kwargs: object):
        attempts.append("network")
        raise OSError("outbound network is blocked in this test")

    monkeypatch.setattr(socket.socket, "connect", _blocked, raising=False)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked, raising=False)
    monkeypatch.setattr(socket, "create_connection", _blocked, raising=False)
    monkeypatch.setattr(urllib.request, "urlopen", _blocked, raising=False)
    monkeypatch.setattr(urllib.request, "urlretrieve", _blocked, raising=False)
    return attempts


@pytest.fixture()
def engine(monkeypatch, tmp_path):
    """Point the engine's *default* directory at a temp dir and reset its caches."""
    settings = importlib.import_module("argostranslate.settings")
    translate = importlib.import_module("argostranslate.translate")
    default_dir = tmp_path / "engine-default"
    default_dir.mkdir()

    monkeypatch.setattr(settings, "package_data_dir", default_dir)
    monkeypatch.setattr(settings, "package_dirs", [default_dir])
    monkeypatch.setattr(settings, "stanza_available", False, raising=False)
    monkeypatch.setattr(argos_provider, "_ENGINE_DEFAULTS", None)
    cached_lookup = translate.get_installed_languages
    if hasattr(cached_lookup, "cache_clear"):  # 1.9.6 is not lru_cached
        cached_lookup.cache_clear()
    try:
        yield SimpleNamespace(
            settings=settings,
            translate=translate,
            default_dir=default_dir,
            tmp_path=tmp_path,
        )
    finally:
        # Tests may monkeypatch the module attribute; clear the real cached function.
        if hasattr(cached_lookup, "cache_clear"):
            cached_lookup.cache_clear()


def _write_package(
    root, src: str, tgt: str, *, bundled_sbd: str | None = None, onnx: bool = True
):
    """Create a minimal installed-package directory (metadata + optional SBD model)."""
    directory = root / f"translate-{src}_{tgt}"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "metadata.json").write_text(
        json.dumps(
            {
                "package_version": "1.9",
                "argos_version": "1.9",
                "from_code": src,
                "to_code": tgt,
                "from_name": src.upper(),
                "to_name": tgt.upper(),
                "type": "translate",
            }
        )
    )
    if bundled_sbd:
        (directory / bundled_sbd).mkdir(exist_ok=True)
        if onnx:
            (directory / bundled_sbd / f"{src}.onnx").write_bytes(b"not-a-real-model")
    return directory


def _provider(packages_dir: str) -> ArgosTranslateProvider:
    return ArgosTranslateProvider(
        runtime=ArgosPythonRuntime(packages_dir=packages_dir),
        packages_dir=packages_dir,
    )


def _request(
    text: str = "Hello world.", *, source: str = "en-US", target: str = "fa-AF"
):
    return MtTranslateRequest(
        request_id="req-real-1",
        source_text=text,
        source_locale=source,
        target_locale=target,
    )


def _package_module():
    return importlib.import_module("argostranslate.package")


def _engine_language_codes(engine) -> list[str]:
    return sorted(lang.code for lang in engine.translate.get_installed_languages())


@pytest.fixture(scope="session")
def engine_shape(tmp_path_factory) -> str:
    """``modern`` when ``Package`` exposes ``packaged_sbd_path`` (1.11.x), else ``legacy``.

    The 1.9.x/1.10.x line chooses its sentence splitter at translation time
    (``stanza_available`` / installed ``sbd`` package); 1.11.x chooses a packaged
    sentencizer per model in ``PackageTranslation.__init__``.
    """
    root = tmp_path_factory.mktemp("engine-shape")
    package_dir = _write_package(root, "en", "fa", bundled_sbd="minisbd")
    package = _package_module().Package(package_dir)
    return "modern" if hasattr(package, "packaged_sbd_path") else "legacy"


# ---------------------------------------------------------------------------
# 1. Pinned-version assumptions
# ---------------------------------------------------------------------------


def test_engine_version_is_inside_the_supported_range() -> None:
    version = importlib.metadata.version("argostranslate")
    major, minor = (int(part) for part in version.split(".")[:2])
    assert major == 1 and minor >= 9, f"unsupported argostranslate {version}"


def test_get_installed_packages_reads_settings_package_dirs(engine, tmp_path) -> None:
    """The verified contract: no path argument, ``settings.package_dirs`` is the source.

    Passing a bare ``Path`` is not portable across the pinned range (1.9.6 iterates
    it and raises ``TypeError``), which is why the adapter never passes one.
    """
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    runtime.installed_packages()

    assert list(engine.settings.package_dirs) == [custom]
    from_engine = _package_module().get_installed_packages()
    assert [(p.from_code, p.to_code) for p in from_engine] == [("en", "fa")]
    assert from_engine[0].package_path.parent == custom


def test_bare_path_argument_is_not_portable(engine, tmp_path) -> None:
    """Why the adapter configures ``settings`` instead of passing a path.

    ``get_installed_packages(path)`` treats ``path`` as an *iterable of
    directories*: a bare ``Path`` is not iterable, so the call raises ``TypeError``
    on 1.9.6 and on 1.11.0 alike.
    """
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")
    with pytest.raises(TypeError):
        _package_module().get_installed_packages(custom)


# ---------------------------------------------------------------------------
# 2. Custom directory: discovery and inference agree
# ---------------------------------------------------------------------------


def test_custom_directory_discovery_and_inference_agree(
    engine, tmp_path, blocked_network, engine_shape
):
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    provider = _provider(str(custom))
    caps = provider.capabilities()
    assert caps.models == ("argos:en->fa",)
    assert provider.health().status == "healthy"
    assert provider.supports_pair("en-US", "fa-AF") is True

    # The engine's own resolution (used for inference) points at the same directory.
    if engine_shape == "modern":
        assert _engine_language_codes(engine) == ["en", "fa"]
        translation = engine.translate.get_translation_from_codes("en", "fa")
        assert translation.underlying.pkg.package_path.parent == custom
    else:
        # 1.9.x/1.10.x drop every package from the language list when stanza is
        # disabled and no local ``sbd`` model is installed (verified below), so the
        # engine cannot resolve anything from another directory either.
        assert _engine_language_codes(engine) == []

    # First request never touches the network. On the 1.11.x shape the packaged
    # MiniSBD model is loaded for real and the synthetic .onnx fails locally; on the
    # legacy shape the engine has no local sentence-boundary model to use, so the
    # adapter refuses before inference (stanza is disabled for the test).
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request("Hello world."))
    assert exc.value.kind == MtErrorKind.PROVIDER_ERROR
    assert exc.value.retryable is False
    expected = (
        "translation_failed"
        if engine_shape == "modern"
        else "sentence_splitting_resource_missing"
    )
    assert exc.value.diagnostics["reason"] == expected
    assert blocked_network == []


def test_default_directory_models_are_not_advertised(
    engine, tmp_path, engine_shape
) -> None:
    _write_package(engine.default_dir, "en", "ps", bundled_sbd="minisbd")
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    provider = _provider(str(custom))
    assert provider.capabilities().models == ("argos:en->fa",)
    assert provider.supports_pair("en-US", "ps-AF") is False
    # The engine never sees the default directory's model (legacy line: none at all).
    assert "ps" not in _engine_language_codes(engine)
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request(target="ps-AF"))
    assert exc.value.kind == MtErrorKind.UNSUPPORTED_LANGUAGE

    # A provider without a custom directory keeps the engine default behavior.
    default_provider = ArgosTranslateProvider(runtime=ArgosPythonRuntime())
    assert default_provider.capabilities().models == ("argos:en->ps",)


def test_reprovisioning_refreshes_engine_language_state(
    engine, tmp_path, engine_shape
) -> None:
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    provider = _provider(str(custom))
    assert provider.capabilities().models == ("argos:en->fa",)
    if engine_shape == "modern":
        assert _engine_language_codes(engine) == ["en", "fa"]

    # Operator provisions another model out-of-band, then calls refresh().
    _write_package(custom, "en", "ps", bundled_sbd="minisbd")
    provider.refresh()
    assert provider.capabilities().models == ("argos:en->fa", "argos:en->ps")
    if engine_shape == "modern":
        assert _engine_language_codes(engine) == ["en", "fa", "ps"]

    # Removal is reflected too: no ghost language/route survives the refresh.
    (custom / "translate-en_ps").rename(tmp_path / "removed")
    provider.refresh()
    assert provider.capabilities().models == ("argos:en->fa",)
    if engine_shape == "modern":
        assert _engine_language_codes(engine) == ["en", "fa"]


def test_runtime_never_passes_a_path_argument(engine, tmp_path, monkeypatch) -> None:
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    calls: list[object] = []
    original = _package_module().get_installed_packages

    def spy(path=None):
        calls.append(path)
        return original(path)

    monkeypatch.setattr(_package_module(), "get_installed_packages", spy)

    provider = _provider(str(custom))
    provider.capabilities()
    with pytest.raises(MtProviderError):
        provider.translate(_request())
    assert calls, "the runtime must discover packages through the engine"
    assert all(call is None for call in calls)


def test_missing_model_directory_is_reported_not_crashed(engine, tmp_path) -> None:
    missing = tmp_path / "does-not-exist"
    runtime = ArgosPythonRuntime(packages_dir=str(missing))
    available, detail = runtime.availability()
    assert available is False
    assert "not readable" in detail

    provider = _provider(str(missing))
    caps = provider.capabilities()
    assert caps.enabled is False and caps.configured is False
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "dependency_unavailable"


# ---------------------------------------------------------------------------
# 3. Offline guarantee: missing sentence-splitting resources fail closed
# ---------------------------------------------------------------------------


def test_package_without_bundled_sbd_fails_closed_before_engine_lookup(
    engine, tmp_path, monkeypatch, blocked_network
) -> None:
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")  # no minisbd model bundled

    lookups: list[str] = []
    original = engine.translate.get_installed_languages

    def counting_lookup():
        lookups.append("get_installed_languages")
        return original()

    monkeypatch.setattr(engine.translate, "get_installed_languages", counting_lookup)

    provider = _provider(str(custom))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.kind == MtErrorKind.PROVIDER_ERROR
    assert exc.value.retryable is False
    assert exc.value.diagnostics["reason"] == "sentence_splitting_resource_missing"
    # The engine never built a PackageTranslation/Sentencizer: the refusal happens
    # before any code path that could lazily download a MiniSBD/stanza/spaCy model.
    assert lookups == []
    assert blocked_network == []


def test_stanza_bundle_is_refused_because_stanza_always_refetches(
    engine, tmp_path
) -> None:
    """``stanza.Pipeline`` (Argos passes no ``download_method``) refetches its index."""
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="stanza")

    provider = _provider(str(custom))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "sentence_splitting_resource_missing"


def test_empty_minisbd_directory_is_refused(engine, tmp_path) -> None:
    custom = tmp_path / "operator-models"
    custom.mkdir()
    package = _write_package(custom, "en", "fa", bundled_sbd="minisbd", onnx=False)
    assert (package / "minisbd").is_dir()

    provider = _provider(str(custom))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "sentence_splitting_resource_missing"


@pytest.mark.parametrize("provider_name", ["LIBRETRANSLATE", "OPENAI"])
def test_remote_model_provider_is_rejected(
    engine, tmp_path, monkeypatch, provider_name: str
) -> None:
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")
    monkeypatch.setattr(
        engine.settings,
        "model_provider",
        engine.settings.ModelProvider[provider_name],
    )

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    with pytest.raises(ArgosOfflineGuardError) as exc:
        runtime.installed_packages()
    assert exc.value.reason == "engine_configuration_unsupported"

    caps = _provider(str(custom)).capabilities()
    assert caps.enabled is False and caps.configured is False
    assert "not offline-safe" in caps.detail


@pytest.mark.parametrize("chunk_name", ["STANZA", "SPACY", "NONE"])
def test_network_or_unusable_chunk_type_is_rejected(
    engine, tmp_path, monkeypatch, chunk_name: str, engine_shape: str
) -> None:
    if engine_shape != "modern":
        pytest.skip("settings.ChunkType does not exist on the legacy engine line")
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")
    monkeypatch.setattr(
        engine.settings, "chunk_type", engine.settings.ChunkType[chunk_name]
    )

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    with pytest.raises(ArgosOfflineGuardError) as exc:
        runtime.installed_packages()
    assert exc.value.reason == "engine_configuration_unsupported"


def test_legacy_stanza_default_is_rejected(
    engine, tmp_path, monkeypatch, engine_shape
) -> None:
    """1.9.x/1.10.x build ``stanza.Pipeline`` by default: an unconditional HTTP fetch."""
    if engine_shape != "legacy":
        pytest.skip("covered by the chunk_type=STANZA case on the modern engine")
    custom = tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="stanza")
    assert hasattr(engine.settings, "stanza_available")
    monkeypatch.setattr(engine.settings, "stanza_available", True)

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    with pytest.raises(ArgosOfflineGuardError) as exc:
        runtime.installed_packages()
    assert exc.value.reason == "engine_configuration_unsupported"


def test_adapter_code_never_references_engine_network_helpers() -> None:
    """AST-level guard: the adapter must never name an engine network/install API.

    ``argostranslate.translate`` imports ``argostranslate.apis`` itself, so a
    ``sys.modules`` check proves nothing. Parsing (instead of grepping) keeps the
    module docstring — which *names* these APIs in order to document that they are
    never used — out of the comparison.
    """
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(argos_provider))
    referenced: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            referenced.add(node.attr)
        elif isinstance(node, ast.Name):
            referenced.add(node.id)
        elif isinstance(node, ast.Import):
            referenced.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            referenced.add(node.module or "")
            referenced.update(alias.name for alias in node.names)

    for forbidden in (
        "apis",
        "networking",
        "update_package_index",
        "get_available_packages",
        "install_from_path",
        "install_from_url",
        "urlopen",
        "urlretrieve",
        "requests",
    ):
        assert forbidden not in referenced, (
            f"the adapter must not reference {forbidden}"
        )
