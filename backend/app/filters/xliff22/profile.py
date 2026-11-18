"""The XLIFF 2.2 version profile (OASIS Committee Specification, 13 March 2025).

Unlike 2.1, 2.2 is a *new core namespace* (``urn:oasis:names:tc:xliff:document:2.2``), which
is why this profile owns an explicit root/namespace/version gate and scopes the shared engine
to that namespace for the duration of an import or export
(:func:`app.filters.xliff2.dialect.core_namespace`). The core *grammar* is unchanged
(Part 2 §1.1: "All valid XLIFF 2.0 and 2.1 files are valid XLIFF 2.2 files"), so the traversal,
inline engine, identity/signature layer and exporter are reused rather than re-implemented.

Support profile (also exported to ``stats`` and to the API/health metadata). Every module is
classified explicitly — nothing here claims interpretation that does not exist:

=================================  ==================================================
Area / module                      Handling in this profile
=================================  ==================================================
core structure                     interpreted (§3.2 of Part 1)
root content model + ordering      validated (§3.2.2.1: notes?, mda:metadata?, file+)
``trgLang``                        validated: REQUIRED iff targets exist
state/subState                     interpreted (closed vocabulary)
inline codes                       interpreted and reconstructed
``target/@order``                  validated + preserved, **never applied**
``<note>/@ref``                    validated against the enclosing ``<unit>``
Plural/Gender/Select (``pgs``)     **interpreted per variant** (each variant is its own
                                   segment); selector metadata preserved + re-validated;
                                   variant-set remodelling **unsupported**
Metadata module                    validated in position + preserved, not interpreted
Matches / Glossary / FS /          preserved, not interpreted
ResourceData / SizeRestriction /
Validation
ITS Module (``its``/``itsm:2.0``)  structurally validated + preserved, not interpreted
Change Tracking                    **removed from 2.2**; preserved as extension data,
                                   never validated or interpreted
vendor extensions                  preserved, not interpreted
=================================  ==================================================
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.xliff2.dialect import (
    MODULE_NAMESPACES,
    localname,
    namespace_of,
    qname,
)
from app.filters.xliff2.profile import Xliff2xProfile
from app.filters.xliff22 import dialect as dialect22
from app.filters.xliff22.dialect import (
    CHANGE_TRACKING_LEGACY_NS,
    CHANGE_TRACKING_NS,
    ITS_NS,
    ITSM_LEGACY_NS,
    ITSM_NS,
    PGS_NS,
    XLIFF22_CORE_NS,
    XLIFF22_VERSION,
    XML_LANG_ATTR,
)

CHANGE_TRACKING_LABEL = "changetracking (removed from XLIFF 2.2, preserved as extension)"


def _error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    http_status: int = 400,
    recovery_hint: str = "",
    diagnostics: dict[str, Any] | None = None,
) -> CatDomainError:
    payload = dict(diagnostics or {})
    payload.setdefault("xliff_profile", XLIFF22_VERSION)
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.INTERCHANGE_PARSE,
        http_status=http_status,
        recovery_hint=recovery_hint,
        diagnostics=payload,
    )


def _iter_core(root: etree._Element, local: str):
    for el in root.iter():
        if namespace_of(el.tag) == XLIFF22_CORE_NS and localname(el.tag) == local:
            yield el


def init_stats(stats: dict[str, Any]) -> None:
    """Add the 2.2-specific statistics buckets (never overwriting shared keys)."""
    stats.update(
        {
            "pgs_switch_units": 0,
            "pgs_case_segments": 0,
            "pgs_variants": 0,
            "note_refs": 0,
            "root_notes": 0,
            "root_metadata": 0,
            "its_elements": 0,
            "its_attributes": 0,
            "its_standoff_refs": 0,
            "its_legacy_namespaces": 0,
            "change_tracking_elements": 0,
            "change_tracking_legacy_elements": 0,
            # Buckets so ITS / PGS / removed-extension content is never lumped in with
            # "unsupported modules" or plain vendor extensions.
            "its_module_namespaces": [],
            "pgs_module_namespaces": [],
            "change_tracking_extension_namespaces": [],
        }
    )


def _check_target_language(root: etree._Element, *, filename: str) -> None:
    """Part 1 §3.2.2.1: ``trgLang`` is REQUIRED iff ``<target>`` children exist."""
    has_target = False
    for container_local in ("segment", "ignorable"):
        for container in _iter_core(root, container_local):
            if container.find(qname("target", XLIFF22_CORE_NS)) is not None:
                has_target = True
                break
        if has_target:
            break
    trg_lang = root.get("trgLang")
    if has_target and (trg_lang is None or str(trg_lang) == ""):
        raise _error(
            DiagnosticErrorCode.XLIFF22_TARGET_LANGUAGE_REQUIRED,
            (
                f"XLIFF 2.2 document '{filename}' contains <target> elements but declares no "
                "trgLang; Part 1 §3.2.2.1 requires trgLang if and only if the document "
                "carries targets."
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


def _check_language_declarations(root: etree._Element, *, filename: str) -> None:
    """``<source>/@xml:lang`` must equal ``srcLang``; ``<target>/@xml:lang`` must equal ``trgLang``."""
    src_lang = root.get("srcLang")
    trg_lang = root.get("trgLang")
    for local, expected in (("source", src_lang), ("target", trg_lang)):
        for el in _iter_core(root, local):
            declared = el.get(XML_LANG_ATTR)
            if declared is None:
                continue
            if expected is None:
                raise _error(
                    DiagnosticErrorCode.XLIFF22_LANGUAGE_DECLARATION_MISMATCH,
                    (
                        f"<{local} xml:lang=\"{declared}\"> in '{filename}' declares a "
                        f"language but the root element declares no "
                        f"{'srcLang' if local == 'source' else 'trgLang'}."
                    ),
                    diagnostics={
                        "filename": filename,
                        "element": local,
                        "attribute": "xml:lang",
                        "declared_value": str(declared),
                        "root_attribute": "srcLang" if local == "source" else "trgLang",
                    },
                )
            if str(declared) != str(expected):
                raise _error(
                    DiagnosticErrorCode.XLIFF22_LANGUAGE_DECLARATION_MISMATCH,
                    (
                        f"<{local} xml:lang=\"{declared}\"> in '{filename}' disagrees with "
                        f"the root "
                        f"{'srcLang' if local == 'source' else 'trgLang'}=\"{expected}\"; "
                        f"Part 1 §3.2.2.{'12' if local == 'source' else '13'} requires the "
                        "same language."
                    ),
                    recovery_hint=(
                        f"Set xml:lang=\"{expected}\" on the <{local}> element, or remove it "
                        "and let it default from the root attribute."
                    ),
                    diagnostics={
                        "filename": filename,
                        "element": local,
                        "attribute": "xml:lang",
                        "declared_value": str(declared),
                        "expected_value": str(expected),
                    },
                )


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
    """Run every XLIFF 2.2 document constraint on an already root-validated document.

    Called by the shared engine immediately after the root gate on **import** and again on the
    export skeleton and on the exported output, so the 2.2 constraints are enforced at both
    boundaries rather than only by the detector.
    """
    _ = project_src, project_tgt  # project locales never redefine document constraints

    # 1. Namespace confusion: a core element of the *other* XLIFF 2.x version.
    dialect22.validate_core_namespace_uniformity(root, filename=filename)
    # 2. Root content model and ordering (§3.2.2.1).
    root_counts = dialect22.validate_root_children(root, filename=filename)
    stats["root_notes"] = root_counts["root_notes"]
    stats["root_metadata"] = root_counts["root_metadata"]
    # 3. Conditional trgLang, then xml:lang agreement.
    _check_target_language(root, filename=filename)
    _check_language_declarations(root, filename=filename)
    # 4. Plural/Gender/Select module (§4.9) — attribute placement, arity, selector typing.
    dialect22.validate_pgs(
        root,
        filename=filename,
        stats=stats,
        max_variants=int(getattr(settings, "max_xliff22_pgs_variants", 500)),
    )
    # 5. <note>/@ref scoped to the enclosing <unit> (§3.2.2.9).
    dialect22.validate_note_refs(root, filename=filename, stats=stats)
    # 6. ITS Module structure (§4.8) — validated and preserved, not interpreted.
    dialect22.validate_its(root, filename=filename, stats=stats)
    # 7. Change Tracking was removed from 2.2; account for it as extension data.
    dialect22.validate_change_tracking_is_extension(root, filename=filename, stats=stats)


def extra_warnings(stats: dict[str, Any], *, filename: str) -> list[dict[str, Any]]:
    """Report exactly what was validated, preserved or not interpreted."""
    warnings: list[dict[str, Any]] = []
    if stats.get("pgs_case_segments"):
        warnings.append(
            {
                "code": "xliff22.pgs_variants_preserved",
                "part_name": filename,
                "message": (
                    f"{stats.get('pgs_variants', 0)} Plural/Gender/Select variant segment(s) "
                    f"in {stats.get('pgs_switch_units', 0)} unit(s) were imported as "
                    "independent segments: each variant is edited and exported on its own, "
                    "and the pgs:switch/pgs:case selectors are preserved and re-validated. "
                    "The set of variants itself is not remodelled (no CLDR plural-rule "
                    "evaluation, no n-to-m variant generation)."
                ),
            }
        )
    if stats.get("its_elements") or stats.get("its_standoff_refs"):
        warnings.append(
            {
                "code": "xliff22.its_preserved",
                "part_name": filename,
                "message": (
                    f"{stats.get('its_elements', 0)} ITS Module element(s) and "
                    f"{stats.get('its_attributes', 0)} ITS attribute(s) are present. They are "
                    "structurally validated and preserved verbatim, but the ITS data "
                    "categories are NOT interpreted (no inheritance, no annotatorsRef "
                    "resolution, no mapping to native formats)."
                ),
            }
        )
    if stats.get("its_legacy_namespaces"):
        warnings.append(
            {
                "code": "xliff22.its_legacy_namespace",
                "part_name": filename,
                "message": (
                    f"{stats['its_legacy_namespaces']} element(s) use "
                    f"'{ITSM_LEGACY_NS}'. XLIFF 2.2 declares "
                    f"'{ITSM_NS}' (Part 1/Part 2 declared namespaces) while one <mrk> wildcard "
                    "sentence of Part 1 still names itsm:2.1; the content is preserved "
                    "verbatim and the spelling is reported, never rewritten."
                ),
            }
        )
    if stats.get("change_tracking_elements") or stats.get("change_tracking_legacy_elements"):
        total = stats.get("change_tracking_elements", 0) + stats.get(
            "change_tracking_legacy_elements", 0
        )
        warnings.append(
            {
                "code": "xliff22.change_tracking_removed",
                "part_name": filename,
                "message": (
                    f"{total} Change Tracking element(s)/attribute(s) are present. XLIFF 2.2 "
                    "REMOVED the informative Change Tracking extension (Part 2 Appendix D, "
                    "item 09): no 2.2 schema defines it, so it is treated as extension data, "
                    "preserved verbatim and never validated or interpreted. Revision "
                    "semantics are not applied."
                ),
            }
        )
    for key, label in (
        ("unsupported_modules", "module"),
        ("vendor_namespaces", "vendor/extension namespace"),
    ):
        names = stats.get(key) or []
        if isinstance(names, list) and names:
            warnings.append(
                {
                    "code": f"xliff22.{key}_preserved",
                    "part_name": filename,
                    "message": (
                        f"{len(names)} {label}(s) are present ({', '.join(map(str, names))}). "
                        "Their content is preserved verbatim and is not interpreted: no "
                        "2.2 module semantics are applied to it."
                    ),
                }
            )
    return warnings


def _relabel_warning_code(code: str) -> str:
    """Shared-engine warnings are re-namespaced so a 2.2 report never says ``xliff2.*``."""
    if code.startswith("xliff2."):
        return "xliff22." + code[len("xliff2.") :]
    return code


#: Machine-readable support profile. Every entry is an explicit classification; ``NOT``
#: claimed anywhere is semantic interpretation of a module that is only preserved.
CAPABILITY_22 = {
    "version": "2.2",
    "specification": "OASIS XLIFF 2.2 (Committee Specification, 13 March 2025)",
    "specification_status": "committee_specification",
    "specification_date": "2025-03-13",
    "specification_stage": "cs01 (latest stage)",
    "is_oasis_standard": False,
    "core_namespace": XLIFF22_CORE_NS,
    "core": "interpreted",
    "root_content_model": "validated_ordered_notes_metadata_files",
    "state_substate": "interpreted",
    "inline_codes": "interpreted_and_reconstructed",
    "target_order": "validated_preserved_not_applied",
    "note_ref": "validated_against_enclosing_unit",
    "trg_lang": "required_iff_targets_exist",
    "modules": {
        "plural_gender_select": "interpreted_per_variant_metadata_preserved",
        "plural_gender_select_variant_remodelling": "unsupported_not_offered",
        "metadata": "validated_in_position_preserved_not_interpreted",
        "matches": "preserved_not_interpreted",
        "glossary": "preserved_not_interpreted",
        "fs": "preserved_not_interpreted",
        "resourcedata": "preserved_not_interpreted",
        "sizerestriction": "preserved_not_interpreted",
        "validation": "preserved_not_interpreted",
        "its": "structurally_validated_preserved_not_interpreted",
        "change_tracking": "removed_from_2_2_preserved_as_extension_not_interpreted",
    },
    "xliff_2_0_module_namespaces": "unchanged_preserved_not_interpreted",
    "vendor_extensions": "preserved_not_interpreted",
    "namespace_confusion": "refused_mixed_core_namespaces",
    "zero_change_export": "byte_identical",
}


PROFILE_22 = Xliff2xProfile(
    version=XLIFF22_VERSION,
    label=dialect22.LABEL,
    format_id="xliff22",
    filter_id="xliff22-core-v1",
    filter_version="1.0.0",
    # Every 2.0 module keeps its `…:2.0` URI in 2.2; the additions are ITS, ITSM and the new
    # Plural/Gender/Select module.
    module_namespaces={
        **MODULE_NAMESPACES,
        ITS_NS: "its",
        ITSM_NS: "itsm",
        PGS_NS: "pgs",
    },
    its_namespaces={ITS_NS: "its", ITSM_NS: "itsm", ITSM_LEGACY_NS: "itsm (2.1 spelling)"},
    change_tracking_namespaces={
        CHANGE_TRACKING_NS: CHANGE_TRACKING_LABEL,
        CHANGE_TRACKING_LEGACY_NS: "changetracking (2.1 spelling, removed in 2.2)",
    },
    validate_root=dialect22.validate_root,
    validate_document=validate_document,
    requires_target_language_for_export=True,
    target_language_error_code=DiagnosticErrorCode.XLIFF22_TARGET_LANGUAGE_MISMATCH,
    stats_initializer=init_stats,
    warnings_provider=extra_warnings,
    capability=CAPABILITY_22,
    warning_code_relabeller=_relabel_warning_code,
)


__all__ = [
    "CAPABILITY_22",
    "PROFILE_22",
    "extra_warnings",
    "init_stats",
    "validate_document",
]
