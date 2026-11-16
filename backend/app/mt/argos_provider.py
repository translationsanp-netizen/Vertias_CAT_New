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
- **No network.** The adapter never imports ``argostranslate.apis`` (the HTTP
  client), never calls ``update_package_index``/``get_available_packages`` and
  never calls ``install_from_path``/``install_from_url``. Model discovery reads the
  local package directory only; provisioning models is an explicit operator action.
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


class ArgosRuntimeUnavailable(RuntimeError):
    """The optional ``argostranslate`` dependency cannot be imported."""


class ArgosPythonRuntime:
    """Default runtime: the real ``argostranslate`` package, imported lazily.

    Only two engine entry points are used: ``package.get_installed_packages`` (a
    local directory scan) and ``translate.get_translation_from_codes`` +
    ``ITranslation.translate`` (in-process inference). Everything that could touch
    the network — ``update_package_index``, ``get_available_packages``,
    ``install_from_path``, ``install_from_url``, ``argostranslate.apis`` — is
    deliberately never referenced.
    """

    def __init__(self, packages_dir: str = "") -> None:
        self._packages_dir = packages_dir.strip()

    def _modules(self) -> tuple[Any, Any]:
        try:
            package_module = importlib.import_module("argostranslate.package")
            translate_module = importlib.import_module("argostranslate.translate")
        except Exception as exc:  # noqa: BLE001 - any engine import failure disables the adapter
            raise ArgosRuntimeUnavailable(type(exc).__name__) from None
        return package_module, translate_module

    def availability(self) -> tuple[bool, str]:
        try:
            self._modules()
        except ArgosRuntimeUnavailable as exc:
            return False, f"argostranslate is not installed ({exc})."
        version = _resolved_version()
        return True, (
            f"argostranslate {version} is installed (offline, local models only)."
            if version
            else "argostranslate is installed (offline, local models only)."
        )

    def installed_packages(self) -> list[ArgosPackageRecord]:
        package_module, _translate_module = self._modules()
        resolver = getattr(package_module, "get_installed_packages", None)
        if not callable(resolver):  # pragma: no cover - defensive
            raise ArgosRuntimeUnavailable("get_installed_packages is missing")
        # Local directory scan only. An explicit directory is used when configured,
        # otherwise the engine's own default (a local data directory).
        raw = resolver(Path(self._packages_dir)) if self._packages_dir else resolver()
        records: list[ArgosPackageRecord] = []
        for item in raw or ():
            if str(getattr(item, "type", "translate")) != "translate":
                continue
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

    def translate(self, text: str, *, from_code: str, to_code: str) -> str:
        _package_module, translate_module = self._modules()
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
        """Drop the cached discovery result (used after operator re-provisioning)."""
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
            detail = (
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
