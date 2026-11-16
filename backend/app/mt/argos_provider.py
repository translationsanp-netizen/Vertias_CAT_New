"""Argos Translate offline MT adapter (Phase 5 — optional local provider).

Argos Translate (``argostranslate``, MIT) is an offline neural MT engine that runs
entirely in-process against models the operator installed as ``.argosmodel``
packages. This adapter exposes it through the existing :class:`MtProviderAdapter`
contract so the CAT gateway keeps identical routing, project pinning,
authorization, tag protection, validation, usage attribution, caching, rate
limiting and circuit-breaking behaviour.

Hard boundaries (deliberate, documented in ``docs/phase5-mt-llm-gateway.md``):

- **Optional dependency.** ``argostranslate`` is never a requirement of the API
  installation. It is imported lazily on first use; when it is missing the adapter
  reports itself as unavailable/disabled instead of failing application startup.
  Install it only where you want local MT: ``pip install -e 'backend[argos]'``.
- **One model directory for discovery *and* inference.** A configured
  ``TMU_CAT_MT_ARGOS_PACKAGES_DIR`` is applied to the engine's own settings
  (``package_data_dir``/``package_dirs``) before the engine is imported, so the
  catalog scan and ``get_installed_languages()`` read the same directory. The
  engine's language cache is cleared whenever the discovered package set changes or
  ``refresh()`` is called. With no custom directory the engine's default behavior
  (``ARGOS_PACKAGES_DIR`` or the XDG data directory) is preserved untouched.
- **No network.** The adapter never imports ``argostranslate.apis`` (the HTTP
  client), never calls ``update_package_index``/``get_available_packages`` and
  never calls ``install_from_path``/``install_from_url``. Model discovery reads the
  local package directory only; provisioning models is an explicit operator action.
  Because the engine itself is not offline-safe by default, the adapter additionally
  refuses (a) engine configurations whose own code paths use the network
  (``model_provider`` != OPENNMT; ``chunk_type=SPACY``, which downloads a spaCy model
  at import; ``chunk_type=STANZA`` and the stanza default of 1.9.x/1.10.x, where
  ``stanza.Pipeline`` always refetches its ``resources.json`` over HTTP) and (b)
  installed models that do not bundle a usable MiniSBD sentence-boundary model —
  Argos would otherwise download one on first use. Those cases fail closed with a
  typed ``engine_configuration_unsupported`` /
  ``sentence_splitting_resource_missing`` non-retryable error and are never served by
  a network fetch. On the legacy line an installed ``sbd`` package only covers the
  languages listed in its ``from_codes`` metadata, matching the engine's own
  resolvability filter, so a model the engine cannot resolve is never advertised.
- **No fabricated language coverage.** Supported pairs are derived from the models
  that are actually installed. An installed ``en->fa`` model does not imply
  ``en->prs``, ``en->ps`` or any other pair, and nothing is advertised for
  languages whose model is absent. Optional operator-declared aliases
  (``TMU_CAT_MT_ARGOS_LANGUAGE_ALIASES``) are the only way a BCP 47 tag is mapped
  onto another engine code (for example ``prs:fa`` for Dari), and they are explicit
  configuration rather than an assumption made by this module.
- **Bounded payloads.** A per-request character cap bounds local CPU/memory use;
  oversized text is rejected with ``MT_TEXT_TOO_LARGE`` semantics, never truncated.
- **Failure classification is distinct and honest:** dependency unavailable, model
  unavailable, unsupported pair, oversize/empty payload and engine failure each get
  their own ``MtProviderError`` kind/reason. Provider text never appears in errors.

Privacy: translation happens in-process on the same host, so masked segment text
does not leave the deployment. Nothing is logged here; the adapter's diagnostics
contain language codes, counts and exception *types* only.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import logging
import sys
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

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

logger = logging.getLogger("mt.gateway")

PROVIDER_ID = "argos"
PROVIDER_KIND = "argos"
DISPLAY_NAME = "Argos Translate (offline, local models)"
MODEL_ID_PREFIX = "argos:"
DEFAULT_MAX_TEXT_CHARS = 5_000
# Installed-package discovery is a directory scan; cache it briefly so a catalog
# render does not stat the model directory for every segment/request.
_DISCOVERY_CACHE_TTL_SECONDS = 30.0


def _norm_code(raw: object) -> str:
    """Normalize an engine language code (lowercase, trimmed)."""
    return str(raw or "").strip().lower()


def _parse_model_id(model_id: str) -> tuple[str, str] | None:
    """Parse ``argos:<src>-><tgt>`` into normalized engine codes (``None`` if malformed)."""
    body = str(model_id).removeprefix(MODEL_ID_PREFIX)
    src, sep, tgt = body.partition("->")
    if not sep or not src.strip() or not tgt.strip():
        return None
    return _norm_code(src), _norm_code(tgt)


def _legacy_sbd_source_codes(packages: Any) -> set[str]:
    """Union of ``from_codes`` declared by installed ``sbd`` packages.

    This mirrors the legacy (1.9.x/1.10.x) sentence-splitting gate exactly:
    ``translate.get_installed_languages()`` keeps a package only when its
    ``from_code`` is in ``union(sbd_package.from_codes for installed sbd packages)``
    while stanza is disabled. An ``sbd`` package therefore only makes the languages
    it declares resolvable — its mere presence is not coverage.

    ``from_codes`` comes from the package ``metadata.json`` (``[]`` when absent), and
    the engine unions it verbatim, so a non-sequence value would be iterated as-is;
    this helper does the same rather than inventing a fallback to ``from_code``.
    """
    codes: set[str] = set()
    for item in packages or ():
        if str(getattr(item, "type", "translate")) != "sbd":
            continue
        for code in getattr(item, "from_codes", None) or ():
            normalized = _norm_code(code)
            if normalized:
                codes.add(normalized)
    return codes


def _resolved_version() -> str:
    try:
        return importlib.metadata.version("argostranslate")
    except Exception:  # noqa: BLE001  # pragma: no cover - metadata is optional
        return ""


# ---------------------------------------------------------------------------
# Runtime seam (injectable for tests; the default implementation is local-only)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ArgosPackageRecord:
    """One installed translation model as reported by the engine."""

    from_code: str
    to_code: str
    package_version: str = ""
    from_name: str = ""
    to_name: str = ""
    package_type: str = "translate"

    @property
    def model_id(self) -> str:
        return f"{MODEL_ID_PREFIX}{self.from_code}->{self.to_code}"

    def describe(self) -> dict[str, str]:
        """Metadata-only description (safe for catalog output; no paths, no content)."""
        return {
            "model_id": self.model_id,
            "source": self.from_code,
            "target": self.to_code,
            "package_version": self.package_version,
        }


@runtime_checkable
class ArgosRuntime(Protocol):
    """Minimal engine seam. Implementations must be local and side-effect free.

    ``installed_packages`` is the ONLY discovery call the adapter makes. It must
    never trigger a download/install/index refresh.
    """

    def availability(self) -> tuple[bool, str]:
        """Return ``(available, detail)``; ``detail`` must not contain content or paths."""

    def installed_packages(self) -> list[ArgosPackageRecord]:
        """Return the locally installed translation models."""

    def translate(self, text: str, *, from_code: str, to_code: str) -> str:
        """Translate ``text`` with one locally installed model (never via the network)."""

    def invalidate_caches(self) -> None:
        """Drop any engine-side language/route cache (called after re-provisioning)."""

    def unresolvable_note(self) -> str:
        """Optional operator-facing note when installed models are not resolvable.

        Optional member of the seam: the adapter probes it defensively, so injected
        test runtimes do not have to implement it.
        """


class ArgosRuntimeUnavailable(RuntimeError):
    """The optional ``argostranslate`` dependency cannot be imported."""


class ArgosOfflineGuardError(RuntimeError):
    """The engine would have to leave the machine (or is configured to). Fail closed.

    ``reason`` is a stable machine token used in typed provider diagnostics:
    ``engine_configuration_unsupported`` (the engine is configured for a network model
    provider, or for a sentence splitter that always touches the network / cannot serve
    a translation) or ``sentence_splitting_resource_missing`` (no locally installed
    sentence-boundary resource, so the engine would download one on first use).
    """

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


# The engine keeps its package directory in process-global settings. This snapshot
# records the *original* (environment/XDG default) value so a runtime without a
# configured directory keeps Argos's default behavior even if another runtime in the
# same process applied a custom directory earlier (production runs one adapter per
# process; this matters for correctness and for tests).
_ENGINE_DEFAULTS: dict[str, Any] | None = None
_ENGINE_LOCK = threading.Lock()


class ArgosPythonRuntime:
    """Default runtime: the real ``argostranslate`` package, imported lazily.

    Verified engine contract (argostranslate 1.9.6 – 1.11.0):

    * ``package.get_installed_packages(path: Path = None)`` — with ``path=None`` it
      scans ``settings.package_dirs``; an explicit ``path`` is treated as an
      *iterable of directories* in every pinned version (1.9.6 and 1.11.0 alike), so a
      bare ``Path`` raises ``TypeError``. The adapter therefore **never passes a
      path** and configures the engine's package directory itself, which keeps
      discovery and inference on the *same* directory.
    * ``translate.get_installed_languages()`` resolves models from
      ``settings.package_dirs`` only, and caches the result: ``functools.lru_cache``
      in 1.10+/1.11 plus a module-global ``installed_translates`` list that is reused
      per ``"<from>-<to>"`` key in every version. The adapter applies the configured
      directory to those settings and clears *both* caches whenever the discovered
      package set changes (provisioning/removal) or ``refresh()`` is called, so
      inference can never resolve a model from a different directory or from a stale
      language/translation list.
    * Sentence-boundary resources are acquired lazily and are **not** offline-safe:
      ``stanza.Pipeline`` is built without a ``download_method`` (so stanza's default
      refetches ``resources.json`` over HTTP even when the data is on disk), and
      1.11.x's ``MiniSBDSentencizer`` downloads a language model through
      ``minisbd.models.get_model_file()`` when the package bundles no
      ``minisbd/*.onnx``. Only a packaged MiniSBD model (1.11.x) or a locally
      installed ``sbd`` model (1.9.x/1.10.x with stanza disabled) is served; anything
      else is refused before a sentencizer is built.
    * On the legacy line a local ``sbd`` package only covers the languages in its
      ``from_codes`` metadata: with stanza disabled, ``get_installed_languages()``
      drops every package whose ``from_code`` is not in that union. Discovery and
      inference therefore both filter on the same coverage set, so a model that the
      legacy engine cannot resolve is never advertised.
    * ``settings.model_provider`` may be switched to a network backend
      (``libretranslate``/``openai``), in which case ``get_installed_languages()``
      itself performs HTTP calls. ``chunk_type=SPACY`` downloads a spaCy model at
      *import* of ``argostranslate.sbd``; ``chunk_type=STANZA`` always refetches
      stanza resources; ``chunk_type=NONE`` leaves the engine unable to serve any
      package. All of these are rejected before their code paths can run.

    Nothing here calls ``update_package_index``/``get_available_packages``/
    ``install_from_*``/``argostranslate.apis``/``argostranslate.networking``.
    """

    def __init__(self, packages_dir: str = "") -> None:
        self._packages_dir = packages_dir.strip()
        self._applied_dir = ""
        self._package_signature: tuple[tuple[str, str, str], ...] = ()

    # -- module access & configuration ---------------------------------------

    def _settings(self) -> Any:
        try:
            settings = importlib.import_module("argostranslate.settings")
        except Exception as exc:  # noqa: BLE001 - any engine import failure disables the adapter
            raise ArgosRuntimeUnavailable(type(exc).__name__) from None
        self._apply_packages_dir(settings)
        self._guard_configuration(settings)
        return settings

    @staticmethod
    def _engine_defaults(settings: Any) -> dict[str, Any]:
        """Snapshot the engine's environment-derived defaults exactly once."""
        global _ENGINE_DEFAULTS
        with _ENGINE_LOCK:
            if _ENGINE_DEFAULTS is None:
                _ENGINE_DEFAULTS = {
                    "package_data_dir": getattr(settings, "package_data_dir", None),
                    "package_dirs": list(getattr(settings, "package_dirs", []) or []),
                }
            return _ENGINE_DEFAULTS

    def _apply_packages_dir(self, settings: Any) -> None:
        """Point the *engine* at the configured directory (discovery **and** inference).

        ``get_installed_packages(path=None)`` and ``get_installed_languages()`` both
        read ``settings.package_dirs``, which is why the directory is applied there
        instead of being passed to the discovery call (an explicit ``path`` is treated
        as an iterable of directories in every pinned version, so a bare ``Path`` is
        not portable). With no configured directory the snapshot of the engine's
        original defaults is restored.
        """
        defaults = self._engine_defaults(settings)
        if self._packages_dir:
            target_dir: Any = Path(self._packages_dir)
            desired_dirs: list[Any] = [target_dir]
        else:
            target_dir = defaults["package_data_dir"]
            desired_dirs = list(defaults["package_dirs"])
        if (
            self._applied_dir == self._packages_dir
            and getattr(settings, "package_data_dir", None) == target_dir
            and list(getattr(settings, "package_dirs", []) or []) == desired_dirs
        ):
            return
        # These are exactly the attributes the engine reads in
        # ``get_installed_packages(path=None)`` and ``get_installed_languages()``.
        settings.package_data_dir = target_dir
        settings.package_dirs = desired_dirs
        self._applied_dir = self._packages_dir
        self._package_signature = ()
        self.invalidate_caches()

    def _guard_configuration(self, settings: Any) -> None:
        """Refuse engine configurations whose *own* code paths use the network.

        Verified against the pinned engine sources:

        * ``model_provider`` other than ``OPENNMT`` makes
          ``translate.get_installed_languages()`` build LIBRETRANSLATE/OPENAI
          translations that perform HTTP calls.
        * 1.11.x: ``chunk_type == SPACY`` imports ``argostranslate.sbd`` which calls
          ``argostranslate.networking.cache_spacy()`` (``spacy.cli.download``) at
          import; ``chunk_type == STANZA`` builds ``stanza.Pipeline`` whose default
          ``download_method`` refetches ``resources.json`` over HTTP even when the
          data is on disk; ``chunk_type == NONE`` leaves ``Sentencizer`` unset so the
          engine raises ``NotImplementedError`` and serves no package at all.
        * 1.9.x/1.10.x have no ``ChunkType``: ``translate.apply_packaged_translation``
          builds ``stanza.Pipeline`` whenever ``settings.stanza_available`` is truthy,
          which is the engine default (``ARGOS_STANZA_AVAILABLE`` unset) — the same
          unconditional network fetch.
        """
        model_provider = getattr(settings, "model_provider", None)
        opennmt = getattr(getattr(settings, "ModelProvider", None), "OPENNMT", None)
        if (
            opennmt is not None
            and model_provider is not None
            and model_provider != opennmt
        ):
            raise ArgosOfflineGuardError(
                "engine_configuration_unsupported",
                "The installed Argos engine is configured for a network model "
                "provider; only the local OPENNMT provider is supported offline.",
            )
        chunk_type_cls = getattr(settings, "ChunkType", None)
        if chunk_type_cls is None:
            # 1.9.x / 1.10.x: only ``stanza_available`` selects a splitter.
            if bool(getattr(settings, "stanza_available", False)):
                raise ArgosOfflineGuardError(
                    "engine_configuration_unsupported",
                    "This Argos engine version always refreshes stanza's "
                    "sentence-splitting resources over the network when "
                    "ARGOS_STANZA_AVAILABLE is not disabled; only offline sentence "
                    "splitting is supported.",
                )
            return
        chunk_name = getattr(getattr(settings, "chunk_type", None), "name", "")
        if chunk_name == "SPACY":
            raise ArgosOfflineGuardError(
                "engine_configuration_unsupported",
                "The installed Argos engine is configured with the spaCy sentence "
                "splitter, which downloads a spaCy model at import time.",
            )
        if chunk_name == "STANZA":
            raise ArgosOfflineGuardError(
                "engine_configuration_unsupported",
                "The installed Argos engine is configured with the stanza sentence "
                "splitter, which always refreshes stanza's resources over the network.",
            )
        if chunk_name == "NONE":
            raise ArgosOfflineGuardError(
                "engine_configuration_unsupported",
                "The installed Argos engine cannot serve translations with sentence "
                "splitting disabled (chunk_type=NONE).",
            )

    def _package_module(self) -> Any:
        self._settings()  # configuration guard must run before any engine I/O path
        try:
            return importlib.import_module("argostranslate.package")
        except Exception as exc:  # noqa: BLE001 - any engine import failure disables the adapter
            raise ArgosRuntimeUnavailable(type(exc).__name__) from None

    def _translate_module(self) -> Any:
        self._settings()  # guard before importing sbd (SPACY downloads at import)
        try:
            return importlib.import_module("argostranslate.translate")
        except Exception as exc:  # noqa: BLE001 - any engine import failure disables the adapter
            raise ArgosRuntimeUnavailable(type(exc).__name__) from None

    # -- cache handling -------------------------------------------------------

    def invalidate_caches(self) -> None:
        """Drop the engine's cached language/translation resolution state.

        Two different caches exist in the pinned range and both must be dropped, or a
        provisioned/replaced/removed model can still be resolved from the previous
        state:

        * ``translate.get_installed_languages`` — ``functools.lru_cache``-wrapped in
          1.10+/1.11 (cleared through ``cache_clear``); plain function in 1.9.6.
        * ``translate.installed_translates`` — a module-global list present in *all*
          versions. ``get_installed_languages`` reuses an entry by
          ``"<from>-<to>"`` key instead of rebuilding it, so a replaced package keeps
          serving the old ``PackageTranslation`` (and, after a removal, a path that no
          longer exists) unless this list is emptied too.
        """
        translate_module = sys.modules.get("argostranslate.translate")
        clear = getattr(
            getattr(translate_module, "get_installed_languages", None),
            "cache_clear",
            None,
        )
        if callable(clear):
            clear()
        installed = getattr(translate_module, "installed_translates", None)
        if isinstance(installed, list) and installed:
            installed.clear()
        self._package_signature = ()

    def _packages(self) -> list[Any]:
        """Installed ``Package`` objects from the configured directory (no path arg)."""
        package_module = self._package_module()
        resolver = getattr(package_module, "get_installed_packages", None)
        if not callable(resolver):  # pragma: no cover - defensive
            raise ArgosRuntimeUnavailable("get_installed_packages is missing")
        # ``path=None`` => the engine's own ``settings.package_dirs``, which
        # ``_settings()`` has pointed at the configured directory. Passing an explicit
        # path is NOT portable: it is treated as an iterable of directories in every
        # pinned version, so a bare ``Path`` raises ``TypeError``.
        raw = list(resolver() or [])
        signature = tuple(
            sorted(
                (
                    str(getattr(p, "from_code", "")),
                    str(getattr(p, "to_code", "")),
                    str(getattr(p, "package_path", "")),
                )
                for p in raw
            )
        )
        if signature != self._package_signature:
            # Models were provisioned/removed since the last call: the engine's
            # cached language list would otherwise be stale.
            self.invalidate_caches()
            self._package_signature = signature
        return raw

    def unresolvable_note(self) -> str:
        """Explain why locally installed translation models are not usable here.

        Only the legacy line can hold translation models that the engine cannot resolve
        at all (they are then filtered out of discovery); every other refusal keeps the
        model visible and fails at translation time instead.
        """
        try:
            packages = self._packages()
            translate = [
                p
                for p in packages
                if str(getattr(p, "type", "translate")) == "translate"
            ]
            if not translate or self._resolvable_translate_packages(packages):
                return ""
            return (
                f"{len(translate)} local Argos translation model(s) are installed but "
                "not resolvable offline with this engine: no locally installed "
                "sentence-boundary (sbd) model declares their source language. "
                "Nothing is downloaded automatically."
            )
        except (ArgosRuntimeUnavailable, ArgosOfflineGuardError, OSError):
            return ""

    @staticmethod
    def _uses_legacy_package_shape(pkg: Any) -> bool:
        """True for the 1.9.x/1.10.x ``Package`` shape (no ``packaged_sbd_path``)."""
        return not hasattr(pkg, "packaged_sbd_path")

    def _resolvable_translate_packages(self, packages: list[Any]) -> list[Any]:
        """Translation models the engine can actually resolve for inference.

        Legacy line (1.9.x/1.10.x, stanza disabled — the only supported legacy
        configuration): ``get_installed_languages()`` filters every package by
        ``from_code in union(sbd.from_codes)``, so a translation model whose source
        language no installed ``sbd`` package declares is unreachable no matter what
        it contains. Reporting it would advertise a pair the engine cannot serve, so
        it is excluded here and inferred-inference agrees by construction.

        1.11.x keeps every installed translation package (its per-model sentence
        splitter is validated before inference instead); that behavior is unchanged.
        """
        translate = [
            p for p in packages if str(getattr(p, "type", "translate")) == "translate"
        ]
        if not any(self._uses_legacy_package_shape(p) for p in translate):
            return translate
        covered = _legacy_sbd_source_codes(packages)
        return [
            p
            for p in translate
            if not self._uses_legacy_package_shape(p)
            or _norm_code(getattr(p, "from_code", "")) in covered
        ]

    # -- contract -------------------------------------------------------------

    def availability(self) -> tuple[bool, str]:
        try:
            self._packages()
        except ArgosRuntimeUnavailable as exc:
            return False, f"argostranslate is not installed ({exc})."
        except ArgosOfflineGuardError as exc:
            return (
                False,
                f"Argos engine configuration is not offline-safe ({exc.reason}).",
            )
        except OSError as exc:
            # A configured directory that is missing/unreadable must not break the
            # catalog; report it as unavailable without leaking the path.
            return (
                False,
                f"Argos model directory is not readable ({type(exc).__name__}).",
            )
        version = _resolved_version()
        return True, (
            f"argostranslate {version} is installed (offline, local models only)."
            if version
            else "argostranslate is installed (offline, local models only)."
        )

    def installed_packages(self) -> list[ArgosPackageRecord]:
        records: list[ArgosPackageRecord] = []
        for item in self._resolvable_translate_packages(self._packages()):
            records.append(
                ArgosPackageRecord(
                    from_code=_norm_code(getattr(item, "from_code", "")),
                    to_code=_norm_code(getattr(item, "to_code", "")),
                    package_version=str(getattr(item, "package_version", "") or ""),
                    from_name=str(getattr(item, "from_name", "") or ""),
                    to_name=str(getattr(item, "to_name", "") or ""),
                )
            )
        return records

    @staticmethod
    def _local_sbd_model(pkg: Any) -> Path | None:
        """Return the packaged MiniSBD ``.onnx`` the engine would load, if any.

        1.11.x ``MiniSBDSentencizer`` only uses a packaged model when
        ``<package>/minisbd`` contains a ``.onnx`` file. Otherwise it resolves a
        language model through ``minisbd.models.get_model_file()``, which downloads
        it into the MiniSBD cache on first use (``urllib.request.urlretrieve``).
        """
        sbd_dir = Path(str(getattr(pkg, "package_path", "") or "")) / "minisbd"
        try:
            for candidate in sorted(sbd_dir.iterdir()):
                if candidate.suffix == ".onnx" and candidate.is_file():
                    return candidate
        except OSError:
            return None
        return None

    def _assert_local_sentence_splitting(
        self, pkg: Any, settings: Any, packages: list[Any]
    ) -> None:
        """Refuse a model whose sentence splitter would have to be downloaded.

        Verified against the pinned engine sources:

        * 1.11.x picks the sentencizer in ``PackageTranslation.__init__``. Only a
          packaged MiniSBD model is local: a ``stanza``/``spacy``-only package or a
          package with no ``minisbd/*.onnx`` falls through to a MiniSBD model
          download, and ``StanzaSentencizer`` always refetches stanza's
          ``resources.json`` over HTTP.
        * 1.9.x/1.10.x (no ``packaged_sbd_path``) build ``stanza.Pipeline`` when
          ``stanza_available`` is truthy (rejected in ``_guard_configuration``) and
          otherwise translate through the installed ``sbd`` model package. That path
          is only offline-safe for a source language the installed ``sbd`` packages
          declare in ``from_codes`` — which is also exactly the set the legacy
          ``get_installed_languages()`` keeps — so coverage is required, not mere
          presence of an ``sbd`` package.
        """
        if hasattr(pkg, "packaged_sbd_path"):  # 1.11.x ``Package`` shape
            packaged = getattr(pkg, "packaged_sbd_path", None)
            if (
                packaged is None
                or Path(str(packaged)).name != "minisbd"
                or self._local_sbd_model(pkg) is None
            ):
                raise ArgosOfflineGuardError(
                    "sentence_splitting_resource_missing",
                    "The installed Argos model does not bundle a usable MiniSBD "
                    "sentence-boundary model; the engine would download one, so "
                    "translation is refused.",
                )
            return
        # 1.9.x/1.10.x ``Package`` shape: ``stanza_available`` is already rejected, so
        # the engine needs a locally installed ``sbd`` model package *that declares
        # this source language*. Without coverage the legacy engine filters the model
        # out of the language list entirely, so it can never be served offline.
        covered = _legacy_sbd_source_codes(packages)
        source_code = _norm_code(getattr(pkg, "from_code", ""))
        if source_code not in covered:
            raise ArgosOfflineGuardError(
                "sentence_splitting_resource_missing",
                "No locally installed Argos sentence-boundary (sbd) model covers this "
                "source language; the legacy engine cannot resolve the model without "
                "downloading one, so translation is refused.",
            )

    def translate(self, text: str, *, from_code: str, to_code: str) -> str:
        all_packages = self._packages()
        packages = [
            p
            for p in all_packages
            if str(getattr(p, "type", "translate")) == "translate"
            and _norm_code(getattr(p, "from_code", "")) == from_code
            and _norm_code(getattr(p, "to_code", "")) == to_code
        ]
        if not packages:
            raise LookupError("no installed route")
        # Fail closed BEFORE the engine builds a translator/sentencizer.
        self._assert_local_sentence_splitting(
            packages[0], self._settings(), all_packages
        )
        translate_module = self._translate_module()
        resolver = getattr(translate_module, "get_translation_from_codes", None)
        if not callable(resolver):  # pragma: no cover - defensive
            raise ArgosRuntimeUnavailable("get_translation_from_codes is missing")
        try:
            translation = resolver(from_code, to_code)
        except AttributeError:
            # Argos raises AttributeError when the source/target language has no
            # installed model (``get_language_from_code`` returned None).
            raise LookupError("no installed route") from None
        if translation is None:
            raise LookupError("no installed route")
        return translation.translate(text)


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Snapshot:
    """Cached local discovery result."""

    available: bool
    packages: tuple[ArgosPackageRecord, ...]
    detail: str
    version: str


@dataclass(frozen=True)
class ArgosRoute:
    """A concrete engine route: one hop, or two hops through an installed pivot."""

    source_code: str
    target_code: str
    pivot_code: str | None = None

    @property
    def model_id(self) -> str:
        return f"{MODEL_ID_PREFIX}{self.source_code}->{self.target_code}"

    @property
    def is_pivot(self) -> bool:
        return self.pivot_code is not None


class ArgosTranslateProvider(MtProviderAdapter):
    """Offline Argos Translate adapter (optional, disabled when unusable)."""

    provider_id = PROVIDER_ID

    def __init__(
        self,
        *,
        runtime: ArgosRuntime | None = None,
        packages_dir: str = "",
        enabled: bool = True,
        pairs: str = "",
        language_aliases: str = "",
        allow_pivot: bool = False,
        max_text_chars: int = DEFAULT_MAX_TEXT_CHARS,
    ) -> None:
        self._runtime: ArgosRuntime = runtime or ArgosPythonRuntime(packages_dir)
        self._operator_enabled = bool(enabled)
        self._allow_pivot = bool(allow_pivot)
        self._max_text_chars = max(1, int(max_text_chars))
        self._aliases = self._parse_aliases(language_aliases)
        self._pair_allowlist = self._parse_pairs(pairs)
        self._lock = threading.Lock()
        self._snapshot_cache: _Snapshot | None = None
        self._snapshot_at = 0.0

    # -- configuration parsing -------------------------------------------------

    @staticmethod
    def _parse_aliases(raw: str) -> dict[str, str]:
        """Parse ``locale:engine_code`` mappings (BCP 47 tag or primary subtag)."""
        aliases: dict[str, str] = {}
        for chunk in str(raw or "").split(","):
            entry = chunk.strip()
            if not entry:
                continue
            tag, sep, code = entry.partition(":")
            tag = tag.strip()
            code = _norm_code(code)
            if not sep or not tag or not code:
                # Malformed configuration is ignored (and logged) rather than
                # silently applied or crashing startup; no default is invented.
                logger.warning("Ignoring malformed argos language alias entry")
                continue
            aliases[canonicalize_bcp47(tag).lower()] = code
        return aliases

    @staticmethod
    def _parse_pairs(raw: str) -> tuple[MtLanguagePair, ...] | None:
        chunks = [c.strip() for c in str(raw or "").split(",") if c.strip()]
        if not chunks:
            return None
        parsed: list[MtLanguagePair] = []
        for chunk in chunks:
            pair = MtLanguagePair.parse(chunk)
            canonical = MtLanguagePair(
                source=canonicalize_bcp47(pair.source),
                target=canonicalize_bcp47(pair.target),
            )
            if canonical not in parsed:
                parsed.append(canonical)
        return tuple(parsed)

    # -- local discovery -------------------------------------------------------

    def refresh(self) -> None:
        """Drop cached discovery *and* engine-side language/translation state.

        Operators re-provision models out-of-band; after that this adapter's snapshot
        and both engine caches (``get_installed_languages``'s ``lru_cache`` and the
        module-global ``installed_translates`` list) must be dropped, otherwise
        inference could keep resolving a stale language list or a replaced package.
        """
        invalidate = getattr(self._runtime, "invalidate_caches", None)
        if callable(invalidate):
            try:
                invalidate()
            except Exception:  # noqa: BLE001 - cache clearing must never break the catalog
                logger.warning("Argos runtime cache invalidation failed")
        with self._lock:
            self._snapshot_cache = None
            self._snapshot_at = 0.0

    def _snapshot(self) -> _Snapshot:
        now = time.monotonic()
        with self._lock:
            cached = self._snapshot_cache
            if (
                cached is not None
                and (now - self._snapshot_at) < _DISCOVERY_CACHE_TTL_SECONDS
            ):
                return cached

        snapshot = self._scan()
        with self._lock:
            self._snapshot_cache = snapshot
            self._snapshot_at = time.monotonic()
        return snapshot

    def _scan(self) -> _Snapshot:
        if not self._operator_enabled:
            return _Snapshot(
                available=False,
                packages=(),
                detail="Disabled by TMU_CAT_MT_ARGOS_ENABLED=false.",
                version="",
            )
        try:
            available, detail = self._runtime.availability()
        except ArgosOfflineGuardError as exc:
            # The installed engine is configured in a way that would use the network.
            return _Snapshot(
                available=False,
                packages=(),
                detail=f"Argos engine configuration is not offline-safe ({exc.reason}).",
                version="",
            )
        except Exception as exc:  # noqa: BLE001 - never crash the catalog / request path
            return _Snapshot(
                available=False,
                packages=(),
                detail=f"Argos runtime probe failed ({type(exc).__name__}).",
                version="",
            )
        if not available:
            return _Snapshot(available=False, packages=(), detail=detail, version="")
        try:
            raw = self._runtime.installed_packages()
        except Exception as exc:  # noqa: BLE001 - discovery failure disables the adapter
            return _Snapshot(
                available=False,
                packages=(),
                detail=(
                    "Argos package discovery failed "
                    f"({type(exc).__name__}); the model directory may be missing."
                ),
                version="",
            )

        unique: dict[tuple[str, str], ArgosPackageRecord] = {}
        for record in raw or ():
            if str(getattr(record, "package_type", "translate")) != "translate":
                continue
            src = _norm_code(getattr(record, "from_code", ""))
            tgt = _norm_code(getattr(record, "to_code", ""))
            if not src or not tgt or src == tgt:
                continue
            normalized = ArgosPackageRecord(
                from_code=src,
                to_code=tgt,
                package_version=str(getattr(record, "package_version", "") or ""),
                from_name=str(getattr(record, "from_name", "") or ""),
                to_name=str(getattr(record, "to_name", "") or ""),
            )
            key = (src, tgt)
            if key in unique:
                # Deterministic: keep the highest declared package version.
                if normalized.package_version > unique[key].package_version:
                    unique[key] = normalized
                continue
            unique[key] = normalized
        packages = tuple(unique[key] for key in sorted(unique))

        if not packages:
            note = ""
            probe = getattr(self._runtime, "unresolvable_note", None)
            if callable(probe):
                try:
                    note = str(probe() or "")
                except Exception:  # noqa: BLE001 - a diagnostic note must never fail
                    note = ""
            detail = note or (
                "Argos Translate is installed but no translation models are "
                "installed; install .argosmodel packages explicitly (nothing is "
                "downloaded automatically)."
            )
        else:
            detail = (
                f"{len(packages)} local Argos translation model(s) discovered "
                "(offline; no model is downloaded or installed by this platform)."
            )
        return _Snapshot(
            available=True,
            packages=packages,
            detail=detail,
            version=_resolved_version(),
        )

    # -- language matching -----------------------------------------------------

    def _candidate_codes(self, locale: str) -> tuple[str, ...]:
        """Deterministic engine-code candidates for one BCP 47 locale.

        Order: operator alias for the full tag, alias for the primary subtag, the
        full canonical tag (lowercased) and finally the primary subtag. The full
        tag is included so region-tagged engine models (``pt-br``) still match,
        and the primary subtag so ``fa-AF`` matches an ``fa`` model.
        """
        canonical = canonicalize_bcp47(locale).lower()
        primary = canonical.split("-")[0]
        codes: list[str] = []
        for key in (canonical, primary):
            mapped = self._aliases.get(key)
            if mapped and mapped not in codes:
                codes.append(mapped)
        for code in (canonical, primary):
            if code and code not in codes:
                codes.append(code)
        return tuple(codes)

    def _installed(self, snapshot: _Snapshot) -> set[tuple[str, str]]:
        return {(p.from_code, p.to_code) for p in snapshot.packages}

    def _resolve_route(
        self, source_locale: str, target_locale: str, snapshot: _Snapshot
    ) -> ArgosRoute | None:
        installed = self._installed(snapshot)
        if not installed:
            return None
        sources = self._candidate_codes(source_locale)
        targets = self._candidate_codes(target_locale)
        for src in sources:
            for tgt in targets:
                if src != tgt and (src, tgt) in installed:
                    return ArgosRoute(src, tgt)
        if not self._allow_pivot:
            return None
        # Single pivot hop, enumerated deterministically. Two-hop composition is an
        # explicit opt-in because it compounds model error and is not "one model".
        hubs = sorted({src for src, _ in installed} & {tgt for _, tgt in installed})
        for src in sources:
            for hub in hubs:
                if hub == src or (src, hub) not in installed:
                    continue
                for tgt in targets:
                    if tgt == hub or (hub, tgt) not in installed:
                        continue
                    if tgt == src:
                        continue
                    return ArgosRoute(src, tgt, pivot_code=hub)
        return None

    def _pair_permitted(self, source_locale: str, target_locale: str) -> bool:
        if self._pair_allowlist is None:
            return True
        pair = MtLanguagePair(
            source=canonicalize_bcp47(source_locale),
            target=canonicalize_bcp47(target_locale),
        )
        return pair in self._pair_allowlist

    # -- contract --------------------------------------------------------------

    @property
    def operator_enabled(self) -> bool:
        return self._operator_enabled

    def capabilities(self) -> MtProviderCapabilities:
        snapshot = self._snapshot()
        configured = snapshot.available and bool(snapshot.packages)
        enabled = configured and self._operator_enabled

        if self._pair_allowlist is not None:
            # Operators may narrow the contract explicitly, but an allowlist entry is
            # only advertised when an installed model can actually serve it: the catalog
            # never claims a pair this deployment cannot translate.
            pairs = tuple(
                pair
                for pair in self._pair_allowlist
                if self._resolve_route(pair.source, pair.target, snapshot) is not None
            )
        else:
            pairs = self._declared_pairs(snapshot)

        return MtProviderCapabilities(
            provider_id=self.provider_id,
            display_name=DISPLAY_NAME,
            provider_kind=PROVIDER_KIND,
            models=tuple(p.model_id for p in snapshot.packages),
            supported_pairs=pairs,
            supports_batch=False,
            supports_usage_metadata=False,
            requires_network=False,  # local inference: nothing leaves the host
            enabled=enabled,
            configured=configured,
            detail=snapshot.detail,
        )

    def _declared_pairs(self, snapshot: _Snapshot) -> tuple[MtLanguagePair, ...]:
        """Concrete engine-code pairs actually backed by an installed model.

        Reported in the engine's own codes (for example ``en``->``fa``) because that
        is the verified capability. ``supports_pair`` below performs the documented
        BCP 47 equivalence so region-tagged CAT locales (``en-US``, ``fa-AF``) still
        route to those models.
        """
        pairs: list[MtLanguagePair] = []
        installed = sorted(self._installed(snapshot))
        for src, tgt in installed:
            pair = MtLanguagePair(source=src, target=tgt)
            if pair not in pairs:
                pairs.append(pair)
        if self._allow_pivot:
            hubs = sorted({s for s, _ in installed} & {t for _, t in installed})
            for src in sorted({s for s, _ in installed}):
                for hub in hubs:
                    if hub == src or (src, hub) not in installed:
                        continue
                    for tgt in sorted({t for _, t in installed}):
                        if tgt in {src, hub} or (hub, tgt) not in installed:
                            continue
                        derived = MtLanguagePair(source=src, target=tgt)
                        if derived not in pairs:
                            pairs.append(derived)
        return tuple(pairs)

    def supports_pair(self, source_locale: str, target_locale: str) -> bool:
        """Call-time pair check for the registry (BCP 47 tag → engine code)."""
        if not self._operator_enabled:
            return False
        if not self._pair_permitted(source_locale, target_locale):
            return False
        snapshot = self._snapshot()
        if not (snapshot.available and snapshot.packages):
            return False
        return self._resolve_route(source_locale, target_locale, snapshot) is not None

    def health(self) -> MtProviderHealth:
        started = time.monotonic()
        checked = datetime.now(UTC).isoformat()
        snapshot = self._snapshot()
        if not self._operator_enabled:
            status, detail = "disabled", snapshot.detail
        elif not snapshot.available:
            status, detail = "unavailable", snapshot.detail
        elif not snapshot.packages:
            status, detail = "degraded", snapshot.detail
        else:
            status = "healthy"
            detail = f"{len(snapshot.packages)} local model(s), offline inference" + (
                f", argostranslate {snapshot.version}" if snapshot.version else ""
            )
        return MtProviderHealth(
            provider_id=self.provider_id,
            status=status,
            detail=detail,
            latency_ms=int((time.monotonic() - started) * 1000),
            checked_at=checked,
        )

    # -- translation -----------------------------------------------------------

    def _error(
        self,
        kind: MtErrorKind,
        message: str,
        *,
        reason: str,
        retryable: bool = False,
        **diagnostics: Any,
    ) -> MtProviderError:
        payload: dict[str, Any] = {"reason": reason}
        payload.update({k: v for k, v in diagnostics.items() if v is not None})
        return MtProviderError(
            kind,
            message,
            retryable=retryable,
            provider_id=self.provider_id,
            diagnostics=payload,
        )

    def translate(self, request: MtTranslateRequest) -> MtTranslateResult:
        snapshot = self._snapshot()
        if not self._operator_enabled:
            raise self._error(
                MtErrorKind.PROVIDER_ERROR,
                "Argos Translate is disabled by configuration.",
                reason="provider_disabled",
            )
        if not snapshot.available:
            # Distinguish "dependency missing/broken" from "no models installed".
            raise self._error(
                MtErrorKind.PROVIDER_ERROR,
                "Argos Translate is not available in this deployment.",
                reason="dependency_unavailable",
            )
        if not snapshot.packages:
            raise self._error(
                MtErrorKind.PROVIDER_ERROR,
                "Argos Translate has no installed language models.",
                reason="model_unavailable",
                installed_models=0,
            )

        if not self._pair_permitted(request.source_locale, request.target_locale):
            raise self._error(
                MtErrorKind.UNSUPPORTED_LANGUAGE,
                "The requested language pair is not allowed by the Argos configuration.",
                reason="unsupported_language_pair",
                source_language=canonicalize_bcp47(request.source_locale),
                target_language=canonicalize_bcp47(request.target_locale),
            )

        route = self._resolve_route(
            request.source_locale, request.target_locale, snapshot
        )
        if route is None:
            # Never claim a pair the installed models cannot serve.
            raise self._error(
                MtErrorKind.UNSUPPORTED_LANGUAGE,
                (
                    "Argos Translate has no installed model for "
                    f"{canonicalize_bcp47(request.source_locale)}->"
                    f"{canonicalize_bcp47(request.target_locale)}."
                ),
                reason="unsupported_language_pair",
                source_language=canonicalize_bcp47(request.source_locale),
                target_language=canonicalize_bcp47(request.target_locale),
                installed_models=[p.model_id for p in snapshot.packages],
            )

        if request.model_id is not None:
            allowed = {p.model_id for p in snapshot.packages}
            if request.model_id not in allowed:
                raise self._error(
                    MtErrorKind.PROVIDER_ERROR,
                    f"Model '{request.model_id}' is not permitted by the configured provider policy.",
                    reason="model_not_allowed",
                    model_id=request.model_id,
                )
            expected = _parse_model_id(request.model_id)
            served = None if route.is_pivot else (route.source_code, route.target_code)
            if expected is None or served != expected:
                raise self._error(
                    MtErrorKind.UNSUPPORTED_LANGUAGE,
                    (
                        f"Model '{request.model_id}' cannot serve "
                        f"{canonicalize_bcp47(request.source_locale)}->"
                        f"{canonicalize_bcp47(request.target_locale)}."
                    ),
                    reason="unsupported_language_pair",
                    model_id=request.model_id,
                )

        text = request.source_text
        if not text.strip():
            raise self._error(
                MtErrorKind.PROVIDER_ERROR,
                "Argos Translate received an empty source payload.",
                reason="empty_payload",
                char_count=0,
            )
        if len(text) > self._max_text_chars:
            raise self._error(
                MtErrorKind.PAYLOAD_TOO_LARGE,
                (
                    "The source payload exceeds the configured Argos character "
                    f"limit ({self._max_text_chars})."
                ),
                reason="text_too_large",
                char_count=len(text),
                max_text_chars=self._max_text_chars,
            )

        started = time.monotonic()
        try:
            with self._lock:  # one in-process engine instance: serialize inference
                if route.is_pivot:
                    intermediate = self._runtime.translate(
                        text,
                        from_code=route.source_code,
                        to_code=str(route.pivot_code),
                    )
                    translated = self._runtime.translate(
                        intermediate,
                        from_code=str(route.pivot_code),
                        to_code=route.target_code,
                    )
                else:
                    translated = self._runtime.translate(
                        text,
                        from_code=route.source_code,
                        to_code=route.target_code,
                    )
        except MtProviderError:
            raise
        except ArgosOfflineGuardError as exc:
            # The engine would have to download something (sentence splitter) or is
            # configured for a network backend: refuse, never fetch.
            raise self._error(
                MtErrorKind.PROVIDER_ERROR,
                (
                    "Argos Translate cannot translate offline with the installed "
                    "model/configuration; nothing was downloaded."
                ),
                reason=exc.reason,
                source_code=route.source_code,
                target_code=route.target_code,
            ) from None
        except (LookupError, AttributeError):
            # ``LookupError`` is raised by the default runtime when no route exists;
            # ``AttributeError`` is what the engine raises for a missing language.
            raise self._error(
                MtErrorKind.PROVIDER_ERROR,
                "Argos Translate could not load the model for this language pair.",
                reason="model_unavailable",
                source_code=route.source_code,
                target_code=route.target_code,
            ) from None
        except Exception as exc:  # noqa: BLE001 - engine failures are classified, never leaked
            # Exception *type* only: engine messages may embed source text.
            raise self._error(
                MtErrorKind.PROVIDER_ERROR,
                "Argos Translate failed to translate the payload.",
                reason="translation_failed",
                error_type=type(exc).__name__,
                pivot=bool(route.is_pivot),
            ) from None

        latency = int((time.monotonic() - started) * 1000)
        if not isinstance(translated, str) or not translated.strip():
            raise self._error(
                MtErrorKind.INVALID_RESPONSE,
                "Argos Translate returned an empty translation.",
                reason="empty_translation",
                latency_ms=latency,
            )
        return MtTranslateResult(
            translated_text=translated,
            provider_id=self.provider_id,
            model_id=route.model_id,
            usage=MtUsageMetadata(),  # the engine reports no token accounting
            latency_ms=latency,
        )


__all__ = [
    "DEFAULT_MAX_TEXT_CHARS",
    "DISPLAY_NAME",
    "MODEL_ID_PREFIX",
    "PROVIDER_ID",
    "ArgosPackageRecord",
    "ArgosPythonRuntime",
    "ArgosRoute",
    "ArgosRuntime",
    "ArgosRuntimeUnavailable",
    "ArgosTranslateProvider",
]
