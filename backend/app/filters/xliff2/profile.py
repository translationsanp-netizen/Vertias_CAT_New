"""Version profiles for the OASIS XLIFF 2.x core filter.

XLIFF **2.0** (OASIS Standard, 05 August 2014) and XLIFF **2.1** (OASIS Standard,
13 February 2018) share one core namespace — ``urn:oasis:names:tc:xliff:document:2.0`` —
and one core XML Schema (``xliff_core_2.0.xsd``, shipped unchanged in the 2.1 OS package).
The 2.1 TC summary of changes states that "the practical workings of the XLIFF Core hasn't
been affected and none of the changes (except the bugfixes under 3 and 4) have affected the
core namespace … or the XLIFF Core [XML Schema]" (XLIFF 2.1 OS, Appendix C).

That is why the namespace alone can never decide the version:

* the version is carried by the **root ``@version`` attribute**, and
* the 2.1 OS core XSD declares ``<xs:attribute name="version" use="required"/>`` with **no
  type and no enumeration**, so the XSD does not constrain the value either — a 2.1 file
  with ``version="2.2"`` is still XSD-valid. Only the prose definition of ``@version``
  ("the Version number of the XLIFF specification that the XLIFF Document adheres to",
  §4.3.1.42) and the conformance statement fix the value.

A *profile* therefore holds the small amount of behaviour that differs between 2.0 and 2.1
while the traversal, inline engine, exporter and structural inventory stay shared:

* which root validation applies (exact version, language tags, ITS root rules),
* which namespaces count as XLIFF-defined modules/extensions,
* which extra document-level constraints run (2.1: ITS Module, ``trgLang``-iff-targets,
  ``xml:lang`` agreement, language-tag lexical space),
* the format identity used by detection/delivery/export.

Nothing here weakens the 2.0 profile: ``PROFILE_20`` is a no-op document validator and the
default of every shared entry point, so the merged 2.0 behaviour and fixtures are unchanged.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.domain.diagnostics import DiagnosticErrorCode
from app.filters.xliff2.dialect import (
    MODULE_NAMESPACES,
    XLIFF2_NS,
    XLIFF2_VERSION,
    validate_root,
)

# A document-level validation hook. It receives the parsed root plus the settings/stats and
# warning sink of the running import, and may raise a typed ``CatDomainError`` or append
# warnings. 2.0 has no extra constraints, so ``PROFILE_20`` uses a no-op.
DocumentValidator = Callable[..., None]
RootValidator = Callable[[etree._Element, str], str]


@dataclass(frozen=True)
class Xliff2xProfile:
    """Version-scoped behaviour of one XLIFF 2.x minor version."""

    version: str
    """Exact ``@version`` value this profile accepts (``"2.0"`` / ``"2.1"``)."""

    label: str
    """Human label used in diagnostics (``"XLIFF 2.0"`` / ``"XLIFF 2.1"``)."""

    format_id: str
    """Detected/export format key (``xliff2`` / ``xliff21``)."""

    filter_id: str
    filter_version: str

    module_namespaces: Mapping[str, str] = field(default_factory=dict)
    """Namespace URI → module name for the modules defined by this version."""

    validate_root: RootValidator = validate_root
    validate_document: DocumentValidator | None = None

    requires_target_language_for_export: bool = False
    """True when the version makes ``trgLang`` mandatory as soon as a target exists."""

    target_language_error_code: DiagnosticErrorCode = (
        DiagnosticErrorCode.XLIFF2_TARGET_LANGUAGE_MISMATCH
    )
    """Typed refusal raised when the skeleton's ``trgLang`` contradicts the project target.

    Each supported minor version keeps its own taxonomy (``XLIFF2_*`` / ``XLIFF21_*`` /
    ``XLIFF22_*``), so a 2.2 refusal is never reported as a 2.0 one.
    """

    # Namespace buckets reported in ``stats``. The 2.0 buckets are unchanged; 2.1 adds the
    # ITS and change-tracking buckets so those structures are never lumped in with vendor
    # extensions.
    its_namespaces: Mapping[str, str] = field(default_factory=dict)
    change_tracking_namespaces: Mapping[str, str] = field(default_factory=dict)

    def classify_foreign(self, ns: str) -> tuple[str, str]:
        """Return ``(stats_bucket, label)`` for a non-core child element namespace."""
        if ns in self.its_namespaces:
            return "its_module_namespaces", self.its_namespaces[ns]
        if ns in self.change_tracking_namespaces:
            return "change_tracking_extension_namespaces", self.change_tracking_namespaces[ns]
        if ns in self.module_namespaces:
            return "unsupported_modules", self.module_namespaces[ns]
        return "vendor_namespaces", ns

    stats_initializer: Callable[[dict[str, Any]], None] | None = None
    warnings_provider: Callable[..., list[dict[str, Any]]] | None = None
    capability: Mapping[str, Any] | None = None
    warning_code_relabeller: Callable[[str], str] | None = None

    def init_stats(self, stats: dict[str, Any]) -> None:
        """Add the version-specific statistics keys (2.0 adds nothing)."""
        if self.stats_initializer is not None:
            self.stats_initializer(stats)

    def extra_warnings(
        self, stats: dict[str, Any], *, filename: str
    ) -> list[dict[str, Any]]:
        """Version-specific preserved-content warnings (2.0 adds none)."""
        if self.warnings_provider is None:
            return []
        return self.warnings_provider(stats, filename=filename)

    def relabel_warning_code(self, code: str) -> str:
        """Map a shared-engine warning code onto this profile's namespace (2.0: identity)."""
        if self.warning_code_relabeller is None:
            return code
        return self.warning_code_relabeller(code)

    def capability_profile(self) -> dict[str, Any]:
        """Machine-readable support profile exported in ``stats``/API metadata."""
        if self.capability is not None:
            return dict(self.capability)
        return {
            "version": self.version,
            "core": "interpreted",
            "state_substate": "interpreted",
            "inline_codes": "interpreted_and_reconstructed",
            "target_order": "validated_preserved_not_applied",
            "modules": "preserved_not_interpreted",
            "vendor_extensions": "preserved_not_interpreted",
            "advanced_validation": "constraints_implemented_schematron_not_executed",
        }

    def __post_init__(self) -> None:
        if not self.version or not self.format_id:
            raise ValueError("an XLIFF 2.x profile needs a version and a format id")


PROFILE_20 = Xliff2xProfile(
    version=XLIFF2_VERSION,
    label="XLIFF 2.0",
    format_id="xliff2",
    filter_id="xliff2-core-v1",
    filter_version="1.0.0",
    # The single source of truth for the eight namespaces defined by XLIFF 2.0; the 2.1
    # profile extends the same mapping instead of re-declaring it.
    module_namespaces=MODULE_NAMESPACES,
    validate_root=validate_root,
    validate_document=None,
)

CORE_NAMESPACE = XLIFF2_NS

__all__ = ["CORE_NAMESPACE", "PROFILE_20", "Xliff2xProfile"]
