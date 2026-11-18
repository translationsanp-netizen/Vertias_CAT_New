"""The XLIFF 2.1 version profile (OASIS Standard, 13 February 2018).

The profile keeps 2.1-specific behaviour in one place and shares every structural primitive
with the 2.0 filter (:mod:`app.filters.xliff2.dialect`, ``inline``, ``signature``).

Support profile (also exported to ``stats`` and to the API/health metadata):

===================  ===========================================================
Area                 Handling in this profile
===================  ===========================================================
core structure       interpreted (identical content model to 2.0; §4.2)
state/subState       interpreted (closed vocabulary ``initial|translated|reviewed|final``)
inline codes         interpreted and reconstructed (cp/ph/pc/sc/ec/mrk/sm/em)
``target/@order``     validated + preserved, **never applied** (no reordering)
ITS Module           structurally validated + preserved, **not interpreted**
Change Tracking      preserved extension content, **not interpreted**
other 2.0 modules    preserved, **not interpreted**
vendor extensions    preserved, **not interpreted**
advanced validation  documented constraints implemented; Schematron/NVDL not executed
===================  ===========================================================
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47
from app.filters.xliff2.dialect import (
    MODULE_NAMESPACES,
    XLIFF2_NS,
    localname,
    namespace_of,
    qname,
)
from app.filters.xliff2.profile import Xliff2xProfile
from app.filters.xliff21 import dialect as dialect21

CHANGE_TRACKING_EXTENSION_LABEL = "changetracking (informative extension, §5.6)"


def _error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    recovery_hint: str = "",
    diagnostics: dict[str, Any] | None = None,
) -> CatDomainError:
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.INTERCHANGE_PARSE,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics=diagnostics or {},
    )


def _iter_protected(el: etree._Element, local: str):
    for child in el.iter():
        if (
            isinstance(child.tag, str)
            and namespace_of(child.tag) == XLIFF2_NS
            and localname(child.tag) == local
        ):
            yield child


def validate_document(
    root: etree._Element,
    *,
    filename: str,
    settings: Any,
    stats: dict[str, Any],
    warnings: list[dict[str, Any]],
    project_src: str,
    project_tgt: str | None,
) -> None:
    """Run the XLIFF 2.1-only document constraints (2.0 runs none).

    Raises a typed ``CatDomainError`` for a violated constraint; appends preservation
    warnings; fills the version-specific statistics.
    """
    _ = project_src, project_tgt  # project locales never redefine document constraints

    root_src = str(root.get("srcLang") or "").strip()
    root_trg = str(root.get("trgLang") or "").strip()

    # ── §4.2.2.1: trgLang is REQUIRED iff the document contains <target> children of
    # <segment>/<ignorable>. The converse (forbidding trgLang without targets) is not
    # enforced: the core XSD types trgLang as optional, so a target-less bilingual
    # template is schema-valid and must not be rejected.
    has_target = False
    for container_local in ("segment", "ignorable"):
        for container in _iter_protected(root, container_local):
            if container.find(qname("target")) is not None:
                has_target = True
                break
        if has_target:
            break
    if has_target and not root_trg:
        raise _error(
            DiagnosticErrorCode.XLIFF21_TARGET_LANGUAGE_REQUIRED,
            (
                f"XLIFF 2.1 document '{filename}' contains <target> elements but declares no "
                "trgLang; §4.2.2.1 requires trgLang if and only if the document carries "
                "targets."
            ),
            recovery_hint=(
                'Declare trgLang on the root element (for example trgLang="fa-AF") or remove '
                "the shipped targets."
            ),
            diagnostics={
                "filename": filename,
                "missing_attribute": "trgLang",
                "has_target_elements": True,
            },
        )

    # ── §4.2.2.12/§4.2.2.13: an explicit xml:lang on <source>/<target> must equal the
    # document's srcLang/trgLang. Values are compared after the platform's single BCP 47
    # canonicalisation (case/subtag spelling tolerance); the attribute itself is never
    # rewritten.
    for element_local, expected, expected_attr in (
        ("source", root_src, "srcLang"),
        ("target", root_trg, "trgLang"),
    ):
        for el in _iter_protected(root, element_local):
            raw = el.get(dialect21.XML_LANG_ATTR)
            if raw is None:
                continue
            value = str(raw).strip()
            if not value:
                continue
            dialect21.validate_language_tag(
                value, attribute=f"xml:lang on <{element_local}>", filename=filename
            )
            if not expected:
                # Only reachable for <target> when trgLang is absent, which the check above
                # already refuses; an unknown srcLang is refused by validate_root.
                continue
            if canonicalize_bcp47(value) != canonicalize_bcp47(expected):
                raise _error(
                    DiagnosticErrorCode.XLIFF21_LANGUAGE_DECLARATION_MISMATCH,
                    (
                        f"XLIFF 2.1 document '{filename}' declares xml:lang=\"{value}\" on a "
                        f"<{element_local}> element but {expected_attr}=\"{expected}\"; "
                        f"§4.2.2.{'12' if element_local == 'source' else '13'} requires the "
                        "explicit value to equal the document language."
                    ),
                    recovery_hint=(
                        f'Use xml:lang="{expected}" on that <{element_local}>, or omit the '
                        "attribute to inherit the document language."
                    ),
                    diagnostics={
                        "filename": filename,
                        "element": element_local,
                        "xml_lang": value,
                        "document_attribute": expected_attr,
                        "document_value": expected,
                    },
                )

    # ── ITS Module (§5.9): validated + preserved, never interpreted.
    its_inventory = dialect21.validate_its_tree(
        root,
        filename=filename,
        max_items=getattr(settings, "max_xliff21_its_items", None),
    )
    stats.update(its_inventory)

    # ── Change Tracking: informative extension content (§5.6), preserved only.
    dialect21.validate_change_tracking(root, filename=filename, stats=stats)

    stats["capability_profile"] = PROFILE_21.capability_profile()


def init_stats(stats: dict[str, Any]) -> None:
    stats.update(
        {
            "its_loc_quality_issues": 0,
            "its_loc_quality_issue_records": 0,
            "its_provenance_records": 0,
            "its_provenance_record_items": 0,
            "its_inline_attributes": 0,
            "its_structural_attributes": 0,
            "its_standoff_refs": 0,
            "its_namespaces": [],
            "xml_ids": [],
            "orphan_standoff_containers": 0,
            "change_tracking_elements": 0,
            "undefined_change_tracking_namespaces": [],
            # Buckets filled for non-core child elements, so ITS and Change Tracking content
            # is never lumped in with "unsupported modules" or vendor extensions. The
            # warnings for them come from ``extra_warnings`` below, which states exactly what
            # was validated versus merely preserved.
            "its_module_namespaces": [],
            "change_tracking_extension_namespaces": [],
        }
    )


def extra_warnings(stats: dict[str, Any], *, filename: str) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    if stats.get("its_namespaces"):
        warnings.append(
            {
                "code": "xliff21.its_preserved_not_interpreted",
                "part_name": filename,
                "message": (
                    "The document uses the XLIFF 2.1 ITS Module "
                    f"({', '.join(sorted(stats['its_namespaces']))}): "
                    f"{stats.get('its_loc_quality_issues', 0)} <its:locQualityIssues>, "
                    f"{stats.get('its_provenance_records', 0)} <its:provenanceRecords>, "
                    f"{stats.get('its_inline_attributes', 0)} inline and "
                    f"{stats.get('its_structural_attributes', 0)} structural ITS attribute(s). "
                    "The structures are validated and preserved verbatim; ITS data categories "
                    "are NOT interpreted (no inheritance, no annotatorsRef resolution, no "
                    "native-format mapping)."
                ),
            }
        )
    if stats.get("orphan_standoff_containers"):
        warnings.append(
            {
                "code": "xliff21.its_orphan_standoff_preserved",
                "part_name": filename,
                "message": (
                    f"{stats['orphan_standoff_containers']} ITS standoff container(s) are not "
                    "referenced by any its:…Ref attribute. §5.9.11 says such containers "
                    "*should* be referenced (and Modifiers may delete them); this filter "
                    "preserves them untouched instead of deleting content."
                ),
            }
        )
    if stats.get("undefined_change_tracking_namespaces"):
        warnings.append(
            {
                "code": "xliff21.undefined_change_tracking_namespace",
                "part_name": filename,
                "message": (
                    "The document uses the namespace "
                    "'urn:oasis:names:tc:xliff:changetracking:2.1'. XLIFF 2.1 §5.6.2 defines "
                    "the Change Tracking extension in "
                    "'urn:oasis:names:tc:xliff:changetracking:2.0' and §1.3 lists it as NOT "
                    "XLIFF-defined; the ':2.1' spelling appears only in a stray <sch:ns> "
                    "declaration of the published Schematron. Its content is preserved "
                    "verbatim as extension data and is never interpreted."
                ),
            }
        )
    if stats.get("change_tracking_elements"):
        warnings.append(
            {
                "code": "xliff21.change_tracking_preserved",
                "part_name": filename,
                "message": (
                    f"{stats['change_tracking_elements']} Change Tracking extension "
                    "element(s) are present. Change Tracking was demoted to an informative "
                    "extension in XLIFF 2.1 (§5.6): the structures are structurally validated "
                    "and preserved verbatim, but revision semantics are NOT interpreted."
                ),
            }
        )
    return warnings


def _relabel_warning_code(code: str) -> str:
    """Shared-engine warnings are re-namespaced so a 2.1 report never says ``xliff2.*``."""
    if code.startswith("xliff2."):
        return "xliff21." + code[len("xliff2.") :]
    return code


CAPABILITY_21 = {
    "version": "2.1",
    "specification": "OASIS XLIFF 2.1 (13 February 2018)",
    "core": "interpreted",
    "core_namespace": dialect21.XLIFF21_CORE_NS,
    "state_substate": "interpreted",
    "inline_codes": "interpreted_and_reconstructed",
    "target_order": "validated_preserved_not_applied",
    "its_module": "structurally_validated_preserved_not_interpreted",
    "change_tracking": "informative_extension_preserved_not_interpreted",
    "xliff_2_0_modules": "preserved_not_interpreted",
    "vendor_extensions": "preserved_not_interpreted",
    "advanced_validation": "documented_constraints_implemented_schematron_and_nvdl_not_executed",
    "zero_change_export": "byte_identical",
}


PROFILE_21 = Xliff2xProfile(
    version=dialect21.XLIFF21_VERSION,
    label=dialect21.LABEL,
    format_id="xliff21",
    filter_id="xliff21-core-v1",
    filter_version="1.0.0",
    # Every XLIFF 2.0 module keeps its `…:2.0` namespace in 2.1 (no module was re-versioned);
    # the ITS Module is the only new XLIFF-defined module namespace pair.
    module_namespaces={
        **MODULE_NAMESPACES,
        dialect21.ITS_NS: "its",
        dialect21.ITSM_NS: "itsm",
    },
    its_namespaces={
        dialect21.ITS_NS: "its",
        dialect21.ITSM_NS: "itsm",
    },
    change_tracking_namespaces={
        dialect21.CHANGE_TRACKING_NS: CHANGE_TRACKING_EXTENSION_LABEL,
        dialect21.CHANGE_TRACKING_UNDEFINED_NS: "changetracking (undefined 2.1 spelling)",
    },
    validate_root=dialect21.validate_root,
    validate_document=validate_document,
    requires_target_language_for_export=True,
    target_language_error_code=DiagnosticErrorCode.XLIFF21_TARGET_LANGUAGE_MISMATCH,
    stats_initializer=init_stats,
    warnings_provider=extra_warnings,
    capability=CAPABILITY_21,
    warning_code_relabeller=_relabel_warning_code,
)


__all__ = ["PROFILE_21", "extra_warnings", "init_stats", "validate_document"]
