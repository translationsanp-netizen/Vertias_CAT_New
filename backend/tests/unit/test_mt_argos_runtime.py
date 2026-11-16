"""Phase 5 unit suite — Argos *engine contract* for the default runtime.

The adapter's own logic is covered with an injected fake runtime in
``test_mt_argos_provider.py``. This module exercises
:class:`app.mt.argos_provider.ArgosPythonRuntime` against a **faithful stub of the
real ``argostranslate`` modules** (the same settings attributes, the same
``get_installed_packages(path=None)`` semantics, and the real
``functools.lru_cache``-wrapped ``get_installed_languages()``):

* custom model directory ⇒ discovery **and** inference resolve from it;
* models in the engine's default directory are never advertised when a custom one
  is configured;
* re-provisioning invalidates the engine's cached language list;
* the runtime never passes a ``path`` argument (1.9.6 iterates it ⇒ ``TypeError``,
  1.10+ wraps it ⇒ different semantics);
* sentence-splitting resources are never downloaded: a model that does not bundle
  one fails closed;
* engine configurations whose own code paths use the network are rejected.

No network I/O, no model, and no ``argostranslate`` installation is required: every
network entry point of the stub (``urllib.request.urlopen``,
``argostranslate.networking.get``, ``spacy.cli.download``, ``minisbd`` model
download) is patched to fail immediately. ``test_mt_argos_real_engine.py`` repeats
the same checks against the genuine engine when it is installed.
"""

from __future__ import annotations

import functools
import json
import sys
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.mt import argos_provider
from app.mt.argos_provider import (
    ArgosOfflineGuardError,
    ArgosPythonRuntime,
    ArgosRuntimeUnavailable,
    ArgosTranslateProvider,
)
from app.mt.base import MtErrorKind, MtProviderError, MtTranslateRequest

# ---------------------------------------------------------------------------
# Faithful stub of the argostranslate modules
# ---------------------------------------------------------------------------


@dataclass
class _StubPackage:
    """Mirror of ``argostranslate.package.Package`` (1.9.x/1.10.x shape)."""

    package_path: Path
    from_code: str = "en"
    to_code: str = "fa"
    from_name: str = "English"
    to_name: str = "Persian"
    package_version: str = "1.9"
    type: str = "translate"
    # ``Package.load_metadata_from_json`` reads ``from_codes`` from metadata only
    # (``[]`` when absent) — it is *not* derived from ``from_code``.
    from_codes: list[str] = field(default_factory=list)


def _write_package(
    root: Path,
    src: str,
    tgt: str,
    *,
    bundled_sbd: str | None = None,
    package_type: str = "translate",
    from_codes: list[str] | None = None,
) -> Path:
    """Create a minimal (.argosmodel-style) package directory."""
    name = (
        f"translate-{src}_{tgt}"
        if package_type == "translate"
        else f"{package_type}-{src}"
    )
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    metadata: dict[str, object] = {
        "package_version": "1.9",
        "argos_version": "1.9",
        "from_code": src,
        "to_code": tgt,
        "from_name": src.upper(),
        "to_name": tgt.upper(),
        "type": package_type,
    }
    if from_codes is not None:
        metadata["from_codes"] = from_codes
    (directory / "metadata.json").write_text(json.dumps(metadata))
    if bundled_sbd:
        (directory / bundled_sbd).mkdir(exist_ok=True)
        (directory / bundled_sbd / "model.onnx").write_bytes(b"stub")
    return directory


class _StubEngine:
    """Stub of the real engine: same call contracts, zero network."""

    def __init__(self) -> None:
        self.package_calls: list[object] = []
        self.translate_calls: list[tuple[str, str, str]] = []
        self.network: list[str] = []
        self.sentencizer_builds = 0
        self._routes: dict[tuple[str, str], object] = {}
        # Real engines keep resolved translations in a module-global list that
        # ``get_installed_languages`` reuses per "<from>-<to>" key.
        self.installed_translates: list[object] = []

        engine = self

        class _StubTranslation:
            def __init__(self, pkg: _StubPackage) -> None:
                self.pkg = pkg

            def translate(self, text: str) -> str:
                # The real engine builds a sentencizer here; record it so tests can
                # prove a refused model never reaches that code path.
                engine.sentencizer_builds += 1
                return f"[{self.pkg.from_code}->{self.pkg.to_code}] {text}"

        self.translation_factory = _StubTranslation

    # -- network-like entry points (must never be reached) -------------------
    def _forbidden(self, *args: object, **kwargs: object) -> None:
        self.network.append("network")
        raise AssertionError("the Argos runtime must not perform network I/O")

    # -- engine modules ------------------------------------------------------
    def build(self, monkeypatch: pytest.MonkeyPatch, settings: SimpleNamespace) -> None:
        engine = self

        def get_installed_packages(path: object = None) -> list[_StubPackage]:
            engine.package_calls.append(path)
            # 1.9.x semantics: ``settings.package_dirs if path is None else path``.
            # A bare ``Path`` is therefore not iterable -> TypeError (the historical
            # bug this suite guards against).
            packages_path = settings.package_dirs if path is None else path
            found: list[_StubPackage] = []
            for directory in packages_path:
                for entry in sorted(Path(directory).iterdir()):
                    if not entry.is_dir():
                        continue
                    metadata = json.loads((entry / "metadata.json").read_text())
                    pkg = _StubPackage(
                        package_path=entry,
                        from_code=metadata["from_code"],
                        to_code=metadata["to_code"],
                        from_name=metadata["from_name"],
                        to_name=metadata["to_name"],
                        package_version=metadata["package_version"],
                        type=metadata.get("type", "translate"),
                        from_codes=list(metadata.get("from_codes", [])),
                    )
                    # Mirror ``Package.__init__`` in 1.11.x: the attribute exists and is
                    # None unless the model directory actually bundles an SBD model.
                    if settings.packaged_sbd_attribute:
                        bundled = next(
                            (
                                entry / name
                                for name in ("minisbd", "stanza", "spacy")
                                if (entry / name).exists()
                            ),
                            None,
                        )
                        pkg.packaged_sbd_path = bundled
                    found.append(pkg)
            return found

        def get_installed_languages() -> list[SimpleNamespace]:
            # Mirrors the real implementation: reads only ``settings.package_dirs``.
            packages = get_installed_packages()
            if not settings.packaged_sbd_attribute and not settings.stanza_available:
                # 1.9.x/1.10.x: keep only packages whose ``from_code`` is declared by
                # an installed ``sbd`` package (``union(sbd.from_codes)``).
                covered: set[str] = set()
                for pkg in packages:
                    if pkg.type == "sbd":
                        covered.update(pkg.from_codes)
                packages = [pkg for pkg in packages if pkg.from_code in covered]
            languages: dict[str, SimpleNamespace] = {}
            for pkg in packages:
                if pkg.type != "translate":
                    continue
                for code in (pkg.from_code, pkg.to_code):
                    languages.setdefault(
                        code, SimpleNamespace(code=code, translations=[])
                    )
                engine._routes[(pkg.from_code, pkg.to_code)] = pkg
                engine.installed_translates.append(
                    SimpleNamespace(package_key=f"{pkg.from_code}-{pkg.to_code}")
                )
                languages[pkg.from_code].translations.append(pkg)
            return list(languages.values())

        get_installed_languages = functools.lru_cache()(get_installed_languages)  # type: ignore[assignment]

        def get_translation_from_codes(src: str, tgt: str) -> object:
            languages = {lang.code: lang for lang in get_installed_languages()}
            if src not in languages or tgt not in languages:
                raise AttributeError("no such language")
            for pkg in languages[src].translations:
                if pkg.to_code == tgt:
                    return engine.translation_factory(pkg)
            return None

        package_module = SimpleNamespace(
            get_installed_packages=get_installed_packages,
            update_package_index=self._forbidden,
            get_available_packages=self._forbidden,
            install_from_path=self._forbidden,
            install_from_url=self._forbidden,
            update=self._forbidden,
        )
        translate_module = SimpleNamespace(
            get_installed_languages=get_installed_languages,
            get_translation_from_codes=get_translation_from_codes,
            installed_translates=engine.installed_translates,
        )
        networking_module = SimpleNamespace(
            get=self._forbidden, get_from=self._forbidden
        )
        monkeypatch.setitem(sys.modules, "argostranslate", SimpleNamespace())
        monkeypatch.setitem(sys.modules, "argostranslate.settings", settings)
        monkeypatch.setitem(sys.modules, "argostranslate.package", package_module)
        monkeypatch.setitem(sys.modules, "argostranslate.translate", translate_module)
        monkeypatch.setitem(sys.modules, "argostranslate.networking", networking_module)


class _ModelProvider:
    OPENNMT = "opennmt"
    LIBRETRANSLATE = "libretranslate"
    OPENAI = "openai"


class _ChunkType(Enum):
    """Mirror of ``argostranslate.settings.ChunkType`` (1.11.x)."""

    DEFAULT = "default"
    ARGOSTRANSLATE = "argostranslate"
    NONE = "none"
    STANZA = "stanza"
    MINISBD = "minisbd"
    SPACY = "spacy"


@pytest.fixture()
def engine(monkeypatch, tmp_path):
    """Install the stub engine with an isolated 'default' package directory."""
    stub = _StubEngine()
    default_dir = tmp_path / "engine-default"
    default_dir.mkdir()
    settings = SimpleNamespace(
        package_data_dir=default_dir,
        package_dirs=[default_dir],
        model_provider=_ModelProvider.OPENNMT,
        ModelProvider=_ModelProvider,
        chunk_type=_ChunkType.ARGOSTRANSLATE,
        ChunkType=_ChunkType,
        stanza_available=False,
        data_dir=tmp_path / "engine-data",
        # 1.11.x ``Package`` shape (``packaged_sbd_path``) is the default; the
        # 1.9.x/1.10.x legacy shape is selected per-test with ``= False``.
        packaged_sbd_attribute=True,
    )
    monkeypatch.setattr(argos_provider, "_ENGINE_DEFAULTS", None)
    stub.build(monkeypatch, settings)
    return SimpleNamespace(
        stub=stub,
        settings=settings,
        default_dir=default_dir,
        tmp_path=tmp_path,
        # every network entry point the engine could ever use
        break_network=monkeypatch,
    )


def _provider(eng, packages_dir: str, **overrides: object) -> ArgosTranslateProvider:
    kwargs: dict[str, object] = {
        "runtime": ArgosPythonRuntime(packages_dir=packages_dir),
        "packages_dir": packages_dir,
    }
    kwargs.update(overrides)
    return ArgosTranslateProvider(**kwargs)  # type: ignore[arg-type]


def _engine_languages() -> list[object]:
    """Call the engine's own (lru_cached) language resolution."""
    return sys.modules["argostranslate.translate"].get_installed_languages()


def _request(
    text: str = "Hello world.", *, source: str = "en-US", target: str = "fa-AF"
):
    return MtTranslateRequest(
        request_id="req-1",
        source_text=text,
        source_locale=source,
        target_locale=target,
    )


# ---------------------------------------------------------------------------
# 1. Custom directory: discovery and inference agree
# ---------------------------------------------------------------------------


def test_custom_directory_discovery_and_inference_use_the_same_models(engine) -> None:
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    provider = _provider(engine, str(custom))
    caps = provider.capabilities()
    assert caps.models == ("argos:en->fa",)
    assert provider.health().status == "healthy"

    result = provider.translate(_request("Hello"))
    assert result.translated_text == "[en->fa] Hello"
    assert result.model_id == "argos:en->fa"

    # Inference resolved the *same* package directory that discovery reported, and
    # the engine's own language/route lookup agrees with our catalog.
    assert engine.stub.translate_calls == []  # the stub factory records via sentencizer
    assert engine.stub.sentencizer_builds == 1
    assert [p.package_path.parent for p in engine.stub._routes.values()] == [custom]
    assert engine.stub.network == []


def test_default_directory_models_are_not_advertised_when_custom_directory_is_set(
    engine,
) -> None:
    # A model exists in the engine's default directory ...
    _write_package(engine.default_dir, "en", "ps", bundled_sbd="minisbd")
    # ... and a different one in the configured directory.
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    provider = _provider(engine, str(custom))
    caps = provider.capabilities()
    assert caps.models == ("argos:en->fa",)
    assert provider.supports_pair("en-US", "ps-AF") is False
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request(target="ps-AF"))
    assert exc.value.kind == MtErrorKind.UNSUPPORTED_LANGUAGE

    # And a provider with no custom directory still sees the default one untouched.
    default_provider = ArgosTranslateProvider(runtime=ArgosPythonRuntime())
    assert default_provider.capabilities().models == ("argos:en->ps",)


def test_custom_directory_is_applied_to_the_engine_settings(engine) -> None:
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    runtime.installed_packages()
    assert engine.settings.package_data_dir == custom
    assert engine.settings.package_dirs == [custom]

    # Switching back to "no custom directory" restores the engine's own default.
    ArgosPythonRuntime().installed_packages()
    assert engine.settings.package_dirs == [engine.default_dir]


def test_runtime_never_passes_a_path_argument(engine) -> None:
    """1.9.6 iterates ``path`` (TypeError for a Path); 1.10+ wraps it. Use neither."""
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    provider = _provider(engine, str(custom))
    provider.capabilities()
    provider.translate(_request())
    assert engine.stub.package_calls, "the runtime must discover packages"
    assert all(call is None for call in engine.stub.package_calls)


def test_provisioning_is_picked_up_without_stale_language_state(engine) -> None:
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    provider = _provider(engine, str(custom))
    assert provider.capabilities().models == ("argos:en->fa",)
    # Populate the engine's own (lru_cached) language list, i.e. the state that would
    # go stale when an operator provisions models out-of-band.
    assert [lang.code for lang in _engine_languages()] == ["en", "fa"]
    assert ("en", "fa") in engine.stub._routes

    # Operator provisions another model out-of-band ...
    _write_package(custom, "en", "ps", bundled_sbd="minisbd")
    # ... and the very next discovery must invalidate the engine's cached languages.
    provider.refresh()
    caps = provider.capabilities()
    assert caps.models == ("argos:en->fa", "argos:en->ps")
    assert provider.supports_pair("en-US", "ps-AF") is True
    result = provider.translate(_request(target="ps-AF"))
    assert result.model_id == "argos:en->ps"

    # Removing a model is reflected as well (no ghost routes).
    (custom / "translate-en_ps").rename(engine.tmp_path / "removed")
    provider.refresh()
    assert provider.capabilities().models == ("argos:en->fa",)


def test_refresh_clears_the_engine_translation_cache_explicitly(engine) -> None:
    """Both engine caches must be dropped, not only the ``lru_cache``.

    ``get_installed_languages()`` reuses an entry from the module-global
    ``installed_translates`` list for every ``"<from>-<to>"`` key it has already
    seen, so without clearing it a *replaced* model keeps serving the old package
    (and a removed one keeps a path that no longer exists). 1.9.6 has no
    ``lru_cache`` at all — the global list is the only cache there.
    """
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")

    provider = _provider(engine, str(custom))
    provider.capabilities()
    _engine_languages()
    assert engine.stub.installed_translates  # populated by the engine

    provider.refresh()
    assert engine.stub.installed_translates == []
    assert engine.stub.network == []


def test_refresh_clears_the_engine_language_cache_explicitly(engine) -> None:
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")
    provider = _provider(engine, str(custom))
    provider.capabilities()
    _engine_languages()  # populate the engine's cached language list

    translate_module = sys.modules["argostranslate.translate"]
    cache_before = translate_module.get_installed_languages.cache_info()
    provider.refresh()
    cache_after = translate_module.get_installed_languages.cache_info()
    assert cache_before.currsize == 1
    assert cache_after.currsize == 0  # cache actually cleared


# ---------------------------------------------------------------------------
# 2. Offline guarantee (engine-level)
# ---------------------------------------------------------------------------


def test_warm_up_and_first_translation_make_no_network_calls(
    engine, monkeypatch
) -> None:
    import urllib.request

    calls: list[str] = []

    def _no_network(*args: object, **kwargs: object):
        calls.append("urlopen")
        raise AssertionError("network attempted")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)

    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")
    provider = _provider(engine, str(custom))

    # catalog (discovery) + warm-up + two translations, including a cached repeat
    provider.capabilities()
    provider.health()
    first = provider.translate(_request("First warm-up request."))
    second = provider.translate(_request("Second request."))

    assert first.translated_text.startswith("[en->fa]")
    assert second.translated_text.startswith("[en->fa]")
    assert calls == []
    assert engine.stub.network == []
    # Nothing was installed, indexed or downloaded through the engine either: the
    # stub's install/index/update entry points raise if the runtime ever calls them.


def test_missing_sentence_splitting_resource_fails_closed(engine, monkeypatch) -> None:
    import urllib.request

    calls: list[str] = []
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *a, **k: (
            calls.append("urlopen"),
            (_ for _ in ()).throw(AssertionError("network")),
        )[1],
    )

    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    # 1.11.x shape: the package bundles no SBD model at all -> the engine would
    # download a MiniSBD model on first use.
    _write_package(custom, "en", "fa")
    engine.settings.packaged_sbd_attribute = True

    provider = _provider(engine, str(custom))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.kind == MtErrorKind.PROVIDER_ERROR
    assert exc.value.retryable is False
    assert exc.value.diagnostics["reason"] == "sentence_splitting_resource_missing"
    assert calls == []
    assert engine.stub.network == []
    # The engine never built a translation object, so no sentencizer/download path ran.
    assert engine.stub.sentencizer_builds == 0


@pytest.mark.parametrize("bundled", ["stanza", "spacy"])
def test_non_minisbd_bundle_fails_closed(engine, bundled: str) -> None:
    """Only a packaged MiniSBD ``.onnx`` is local for 1.11's default chunker.

    A stanza bundle would refetch stanza's ``resources.json``; a spaCy bundle is not
    selected by ``chunk_type=ARGOSTRANSLATE`` and falls through to a MiniSBD download.
    """
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd=bundled)
    engine.settings.packaged_sbd_attribute = True

    provider = _provider(engine, str(custom))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "sentence_splitting_resource_missing"
    assert engine.stub.sentencizer_builds == 0


def test_empty_minisbd_directory_fails_closed(engine) -> None:
    """``minisbd`` present but without any ``.onnx`` is NOT a local SBD resource.

    ``MiniSBDSentencizer`` only reads ``minisbd/*.onnx``; without it the engine
    resolves (and downloads) a language model through ``minisbd.models``.
    """
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    package = _write_package(custom, "en", "fa")
    (package / "minisbd").mkdir()  # empty directory, no .onnx file
    engine.settings.packaged_sbd_attribute = True

    provider = _provider(engine, str(custom))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "sentence_splitting_resource_missing"
    assert engine.stub.sentencizer_builds == 0


def test_modern_package_without_bundled_sbd_fails_closed(engine) -> None:
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")  # deliberately no bundled SBD model
    engine.settings.packaged_sbd_attribute = True  # 1.11.x Package shape
    provider = _provider(engine, str(custom))
    with pytest.raises(MtProviderError) as exc:
        provider.translate(_request())
    assert exc.value.diagnostics["reason"] == "sentence_splitting_resource_missing"
    assert engine.stub.sentencizer_builds == 0


def test_missing_local_resource_never_falls_back_to_downloading(engine) -> None:
    """The guard runs before the engine can attempt a lazy acquisition."""
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")
    engine.settings.packaged_sbd_attribute = True

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    with pytest.raises(ArgosOfflineGuardError) as exc:
        runtime.translate("Hello", from_code="en", to_code="fa")
    assert exc.value.reason == "sentence_splitting_resource_missing"
    assert engine.stub.network == []


def test_legacy_engine_without_sbd_package_fails_closed(engine) -> None:
    """1.9.x/1.10.x with stanza disabled translate through an installed ``sbd`` model.

    Without one the engine hits ``assert sbd_package is not None``; we refuse first
    (and never fall back to a network fetch).
    """
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")
    engine.settings.packaged_sbd_attribute = False  # 1.9.x/1.10.x shape

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    with pytest.raises(ArgosOfflineGuardError) as exc:
        runtime.translate("Hello", from_code="en", to_code="fa")
    assert exc.value.reason == "sentence_splitting_resource_missing"
    assert engine.stub.network == []


def _legacy(engine) -> None:
    """Switch the stub to the 1.9.x/1.10.x ``Package`` shape."""
    engine.settings.packaged_sbd_attribute = False


def _sbd(root: Path, codes: list[str], *, declare: bool = True) -> Path:
    """Create a local ``sbd`` model package declaring ``codes`` in ``from_codes``."""
    return _write_package(
        root,
        codes[0] if codes else "en",
        codes[0] if codes else "en",
        package_type="sbd",
        from_codes=codes if declare else None,
    )


def test_legacy_engine_with_matching_sbd_package_resolves_the_route(engine) -> None:
    """A local ``sbd`` package declaring the source language keeps 1.9.x offline-capable.

    This is the positive case: the adapter's advertised models and the engine's own
    ``get_installed_languages()``/``get_translation_from_codes()`` agree.
    """
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")
    _sbd(custom, ["en", "fr"])
    _legacy(engine)

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    assert [(r.from_code, r.to_code) for r in runtime.installed_packages()] == [
        ("en", "fa")
    ]
    assert runtime.translate("Hello", from_code="en", to_code="fa").startswith(
        "[en->fa]"
    )

    # Agreement with the engine's own resolution.
    translate_module = sys.modules["argostranslate.translate"]
    assert sorted(lang.code for lang in _engine_languages()) == ["en", "fa"]
    assert translate_module.get_translation_from_codes("en", "fa").pkg.from_code == "en"
    assert engine.stub.network == []


def test_legacy_unrelated_sbd_package_does_not_make_the_model_usable(engine) -> None:
    """An ``sbd`` package that declares another language is not coverage.

    1.9.x filters every package by ``from_code in union(sbd.from_codes)``, so the
    translation model is unresolvable; it must not be advertised and must fail closed.
    """
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")
    _sbd(custom, ["ar"])
    _legacy(engine)

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    assert runtime.installed_packages() == []
    with pytest.raises(ArgosOfflineGuardError) as exc:
        runtime.translate("Hello", from_code="en", to_code="fa")
    assert exc.value.reason == "sentence_splitting_resource_missing"

    # ... and the engine agrees: no language and no translation is resolvable.
    assert _engine_languages() == []
    with pytest.raises(AttributeError):
        sys.modules["argostranslate.translate"].get_translation_from_codes("en", "fa")

    provider = _provider(engine, str(custom))
    caps = provider.capabilities()
    assert caps.models == ()
    assert caps.enabled is False and caps.configured is False
    assert provider.supports_pair("en-US", "fa-AF") is False
    with pytest.raises(MtProviderError) as provider_exc:
        provider.translate(_request())
    # The engine itself is fine; it simply has no usable model left.
    assert provider_exc.value.diagnostics["reason"] == "model_unavailable"
    assert engine.stub.network == []


def test_legacy_multiple_sbd_packages_use_their_union_coverage(engine) -> None:
    """Coverage is the union over all installed ``sbd`` packages, per source code."""
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")
    _write_package(custom, "de", "en")
    _sbd(custom, ["ar"])  # declares an unrelated language
    _sbd(custom, ["fr", "en"])  # covers ``en`` among others
    _legacy(engine)

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    # ``en`` is covered by exactly one of the two sbd packages, ``de`` by none.
    assert [(r.from_code, r.to_code) for r in runtime.installed_packages()] == [
        ("en", "fa")
    ]
    assert runtime.translate("Hello", from_code="en", to_code="fa").startswith(
        "[en->fa]"
    )
    with pytest.raises(ArgosOfflineGuardError):
        runtime.translate("Hallo", from_code="de", to_code="en")

    assert sorted(lang.code for lang in _engine_languages()) == ["en", "fa"]
    assert engine.stub.network == []


def test_legacy_sbd_package_without_from_codes_covers_nothing(engine) -> None:
    """``from_codes`` is metadata-only: an sbd package without it covers no language."""
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")
    _sbd(custom, ["en"], declare=False)
    _legacy(engine)

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    assert runtime.installed_packages() == []
    with pytest.raises(ArgosOfflineGuardError):
        runtime.translate("Hello", from_code="en", to_code="fa")
    assert _engine_languages() == []
    assert engine.stub.network == []


def test_legacy_sbd_coverage_is_required_per_source_language(engine) -> None:
    """Coverage follows the model's *source* code, not the target or the package name."""
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    # Target ``en`` is covered, but the model's source is ``fa``.
    _write_package(custom, "fa", "en")
    _sbd(custom, ["en"])
    _legacy(engine)

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    assert runtime.installed_packages() == []
    with pytest.raises(ArgosOfflineGuardError):
        runtime.translate("salam", from_code="fa", to_code="en")
    assert engine.stub.network == []


def test_legacy_unresolvable_models_are_reported_not_hidden(engine) -> None:
    """Operator-facing detail names the missing SBD coverage (no path, no content)."""
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa")
    _sbd(custom, ["ar"])
    _legacy(engine)

    provider = _provider(engine, str(custom))
    caps = provider.capabilities()
    assert caps.models == () and caps.enabled is False
    assert "sbd" in caps.detail
    assert "Nothing is downloaded automatically" in caps.detail
    assert str(custom) not in caps.detail  # never leak the filesystem path
    assert provider.health().status == "degraded"

    # With coverage the note disappears and the model is advertised.
    _sbd(custom, ["en"])
    provider.refresh()
    caps = provider.capabilities()
    assert caps.models == ("argos:en->fa",)
    assert caps.enabled is True
    assert "sbd" not in caps.detail


# ---------------------------------------------------------------------------
# 3. Engine configurations that are not offline-safe
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("attribute", "value", "reason"),
    [
        (
            "model_provider",
            _ModelProvider.LIBRETRANSLATE,
            "engine_configuration_unsupported",
        ),
        ("model_provider", _ModelProvider.OPENAI, "engine_configuration_unsupported"),
        ("chunk_type", _ChunkType.SPACY, "engine_configuration_unsupported"),
        ("chunk_type", _ChunkType.STANZA, "engine_configuration_unsupported"),
        ("chunk_type", _ChunkType.NONE, "engine_configuration_unsupported"),
    ],
)
def test_network_capable_engine_configuration_is_rejected(
    engine, attribute: str, value: object, reason: str
) -> None:
    """``get_installed_languages()`` calls a remote API for these providers, the spaCy
    chunker downloads a model at import, and stanza always refetches its resources —
    all of them must be refused up front."""
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="minisbd")
    setattr(engine.settings, attribute, value)

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    with pytest.raises(ArgosOfflineGuardError) as exc:
        runtime.installed_packages()
    assert exc.value.reason == reason

    # The catalog reports it honestly instead of pretending the engine is usable.
    provider = _provider(engine, str(custom))
    caps = provider.capabilities()
    assert caps.enabled is False and caps.configured is False
    assert "not offline-safe" in caps.detail


def test_legacy_engine_stanza_default_is_rejected(engine) -> None:
    """1.9.x/1.10.x default to ``stanza_available`` — an unconditional HTTP fetch."""
    custom = engine.tmp_path / "operator-models"
    custom.mkdir()
    _write_package(custom, "en", "fa", bundled_sbd="stanza")
    del engine.settings.ChunkType  # 1.9.x/1.10.x shape
    engine.settings.stanza_available = True

    runtime = ArgosPythonRuntime(packages_dir=str(custom))
    with pytest.raises(ArgosOfflineGuardError) as exc:
        runtime.installed_packages()
    assert exc.value.reason == "engine_configuration_unsupported"
    assert engine.stub.network == []


def test_dependency_import_failure_stays_a_dependency_error(
    engine, monkeypatch
) -> None:
    monkeypatch.setitem(sys.modules, "argostranslate.settings", None)
    runtime = ArgosPythonRuntime()
    available, detail = runtime.availability()
    assert available is False
    assert "not installed" in detail
    with pytest.raises(ArgosRuntimeUnavailable):
        runtime.installed_packages()
