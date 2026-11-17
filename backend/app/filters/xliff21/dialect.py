"""OASIS XLIFF 2.1 dialect rules — root/version dispatch, ITS Module, Change Tracking.

Evidence base (all normative statements below are quoted or paraphrased from the
**XLIFF Version 2.1 OASIS Standard, 13 February 2018**, and its normative validation
artifacts, which are the *same* artifacts as this implementation targets):

1. **Shared core namespace.** 2.1 declares ``urn:oasis:names:tc:xliff:document:2.0``
   (§"Declared XML Namespaces"; §1.3 "The XML namespace that corresponds to the core
   subset of XLIFF 2.1 is ``urn:oasis:names:tc:xliff:document:2.0``"). A namespace
   declaration therefore proves *nothing* about the version.
2. **Shared core schema.** The 2.1 OS package ships ``schemas/xliff_core_2.0.xsd`` and
   Appendix C states the changes "haven't affected the core namespace … or the XLIFF Core
   [XML Schema]". The core XSD declares ``<xs:attribute name="version" use="required"/>``
   with no type/enumeration, so **the XSD does not constrain ``@version`` either**.
   ``@version`` is fixed by prose (§4.3.1.42: "the Version number of the XLIFF
   specification that the XLIFF Document adheres to") and by the conformance section.
   Consequence: dispatch must be an explicit, exact, allow-listed version check on the
   validated root QName — never a namespace test and never a permissive prefix test.
3. **2.1 adds two features and demotes one** (Appendix C "Summary of Changes"):
   * *Advanced Validation methods* — a Schematron (``xliff_core_2.1.sch``) plus an NVDL
     driver. The Schematron does **not** assert anything about ``@version`` (verified
     against the published file), so version rules are not delegated to it here.
   * *Native Support for ITS 2.0* — a new ITS Module (``its.xsd``, ``itsm.xsd``,
     ``its.sch``) using the W3C ITS namespace ``http://www.w3.org/2005/11/its`` and the
     XLIFF ITS namespace ``urn:oasis:names:tc:xliff:itsm:2.1``.
   * *Change Tracking was demoted to an (informative) extension.* §5.6.2: "The namespace
     for the Change Tracking extension is: ``urn:oasis:names:tc:xliff:changetracking:2.0``";
     §1.3 explicitly lists that namespace as **NOT XLIFF-defined** for 2.1. The single
     ``urn:oasis:names:tc:xliff:changetracking:2.1`` occurrence in the package is a stray
     ``<sch:ns>`` declaration in the 2.1 Schematron, not a namespace the standard defines;
     this module therefore treats *both* spellings as extension content (preserved, never
     interpreted) and reports the unrecognised one instead of pretending to know it.
   * A core-XSD bug fix: ``srcLang``/``trgLang`` are now ``xs:language`` (they were
     untyped in 2.0), so invalid language tags are schema-invalid in 2.1.
   * The omitted ``xml:lang`` constraint on ``<source>`` was restored (§4.2.2.12).
4. **ITS Module structure** (§5.9.11 "Module Elements", §5.9.12 "Module Attributes"):
   ``<its:locQualityIssues>`` (parent: ``<unit>`` only, ``xml:id`` required, one or more
   ``<its:locQualityIssue>``, each with at least one of ``locQualityIssueType`` /
   ``locQualityIssueComment``) and ``<its:provenanceRecords>`` (parents: ``<file>``,
   ``<group>``, ``<unit>``; ``xml:id`` required; one or more ``<its:provenanceRecord>``,
   each with at least one of the twelve provenance attributes).
   Reference constraints: ``locQualityIssuesRef`` must reference a ``<locQualityIssues>``
   **within the same ``<unit>``**; ``provenanceRecordsRef`` on an inline marker must
   reference a ``<provenanceRecords>`` within the innermost enclosing ``<unit>``, and on
   ``<file>``/``<group>``/``<unit>`` within that element or an ancestor.
5. **Module namespaces are unchanged.** Every 2.0 module keeps its ``…:2.0`` namespace in
   2.1; the only new XLIFF-defined namespaces are ITS and ``itsm:2.1``. A namespace such as
   ``urn:oasis:names:tc:xliff:metadata:2.1`` is **not** defined by 2.1 and is therefore
   treated as foreign/extension content (preserved, reported), never silently accepted as
   the metadata module.
6. **2.2 is out of scope and must never be accepted.** 2.2 moves the core namespace to
   ``urn:oasis:names:tc:xliff:document:2.2`` and makes ``@version`` an enumeration
   ``2.0|2.1|2.2``; this filter neither implements it nor lets such a document reach the
   1.2/2.0/2.1 paths.

What is interpreted versus preserved is stated in :mod:`app.filters.xliff21.profile` and in
``docs/xliff21-interchange-workflow.md``: ITS structures are **validated and preserved**, not
interpreted (no data-category inheritance, no ``its:annotatorsRef`` resolution, no mapping to
native formats); the Change Tracking extension is preserved only.
"""

from __future__ import annotations

import re
from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.xliff2.dialect import (
    MODULE_NAMESPACES,
    XLIFF2_NS,
    XLIFF_1X_NAMESPACES,
    localname,
    namespace_of,
)

XLIFF21_VERSION = "2.1"
LABEL = "XLIFF 2.1"

#: 2.1 core namespace (the same URI as 2.0, by specification).
XLIFF21_CORE_NS = XLIFF2_NS

#: XLIFF 2.2 core namespace — recognised only so it can be refused with a precise message.
XLIFF22_CORE_NS = "urn:oasis:names:tc:xliff:document:2.2"

#: W3C ITS namespace (§5.9.2).
ITS_NS = "http://www.w3.org/2005/11/its"
#: XLIFF ITS Module namespace (§5.9.2).
ITSM_NS = "urn:oasis:names:tc:xliff:itsm:2.1"
#: Change Tracking extension namespace (§5.6.2; NOT XLIFF-defined in 2.1).
CHANGE_TRACKING_NS = "urn:oasis:names:tc:xliff:changetracking:2.0"
#: Spelling that appears in one stray Schematron ``<sch:ns>`` declaration only.
CHANGE_TRACKING_UNDEFINED_NS = "urn:oasis:names:tc:xliff:changetracking:2.1"

#: Value of ``its:version`` (§5.9.12: "restricted to the string 2.0").
ITS_VERSION_VALUE = "2.0"

XML_NS = "http://www.w3.org/XML/1998/namespace"
XML_ID_ATTR = f"{{{XML_NS}}}id"
XML_LANG_ATTR = f"{{{XML_NS}}}lang"

#: ITS module elements and their only admissible parents (§5.9.11).
ITS_ELEMENT_PARENTS: dict[str, frozenset[str]] = {
    "locQualityIssues": frozenset({"unit"}),
    "locQualityIssue": frozenset({"locQualityIssues"}),
    "provenanceRecords": frozenset({"file", "group", "unit"}),
    "provenanceRecord": frozenset({"provenanceRecords"}),
}
ITS_CONTAINER_ELEMENTS = ("locQualityIssues", "provenanceRecords")
ITS_RECORD_ELEMENTS = ("locQualityIssue", "provenanceRecord")

#: At least one of these must be set on ``<its:locQualityIssue>`` (§5.9.11).
LOC_QUALITY_ISSUE_REQUIRED_ANY = ("locQualityIssueType", "locQualityIssueComment")
#: At least one of these must be set on ``<its:provenanceRecord>`` (§5.9.11).
PROVENANCE_REQUIRED_ANY = (
    "org",
    "orgRef",
    "person",
    "personRef",
    "revOrg",
    "revOrgRef",
    "revPerson",
    "revPersonRef",
    "revTool",
    "revToolRef",
    "tool",
    "toolRef",
)

#: XML Schema ``xs:language`` lexical space (``[a-zA-Z]{1,8}(-[a-zA-Z0-9]{1,8})*``).
#: 2.1's core XSD enforces this datatype on ``srcLang``/``trgLang`` (2.0 did not).
XS_LANGUAGE_RE = re.compile(r"^[A-Za-z]{1,8}(-[A-Za-z0-9]{1,8})*$")

#: Change Tracking extension structure (§5.6.4; namespace is extension content).
CHANGE_TRACKING_STRUCTURE: dict[str, frozenset[str]] = {
    "changeTrack": frozenset({"revisions"}),
    "revisions": frozenset({"revision"}),
    "revision": frozenset({"item"}),
    "item": frozenset(),
}


def _error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    http_status: int = 400,
    recovery_hint: str = "",
    diagnostics: dict[str, Any] | None = None,
) -> CatDomainError:
    payload = dict(diagnostics or {})
    # Stamp the profile: these messages are authored for XLIFF 2.1 and must not be
    # re-labelled by ``relabel_error`` (which exists for the *shared* 2.x engine).
    payload.setdefault("xliff_profile", XLIFF21_VERSION)
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.INTERCHANGE_PARSE,
        http_status=http_status,
        recovery_hint=recovery_hint,
        diagnostics=payload,
    )


def is_its_namespace(ns: str) -> bool:
    return ns in (ITS_NS, ITSM_NS)


def is_change_tracking_namespace(ns: str) -> bool:
    return ns in (CHANGE_TRACKING_NS, CHANGE_TRACKING_UNDEFINED_NS)


def classify_namespace_21(ns: str) -> str:
    """Classify a namespace in the XLIFF 2.1 world (§1.3 "XLIFF-defined")."""
    if ns == XLIFF21_CORE_NS:
        return "core"
    if ns == XLIFF22_CORE_NS:
        return "core-2.2"
    if ns in MODULE_NAMESPACES:
        return "module"
    if is_its_namespace(ns):
        return "its"
    if is_change_tracking_namespace(ns):
        return "change-tracking-extension"
    if ns in XLIFF_1X_NAMESPACES:
        return "xliff-1x"
    if not ns:
        return "none"
    return "vendor"


def validate_language_tag(value: str, *, attribute: str, filename: str) -> str:
    """Validate one ``xs:language``-typed language tag (§4.3.1.29/§4.3.1.37).

    The 2.1 core XSD types ``srcLang``/``trgLang`` as ``xs:language``; that datatype's
    lexical space is ``[a-zA-Z]{1,8}(-[a-zA-Z0-9]{1,8})*``. The value is returned
    unchanged — this filter never rewrites a declared language of the document.
    """
    if not XS_LANGUAGE_RE.match(value):
        raise _error(
            DiagnosticErrorCode.XLIFF21_LANGUAGE_TAG_INVALID,
            (
                f"XLIFF 2.1 document '{filename}' declares {attribute}=\"{value}\", which is "
                "not in the lexical space of the XML Schema xs:language datatype that the "
                "XLIFF 2.1 core schema enforces on srcLang/trgLang."
            ),
            recovery_hint=(
                'Use a language code such as "en", "en-US" or "fa-AF" (subtags are '
                '"-"-separated and 1-8 alphanumeric characters long).'
            ),
            diagnostics={
                "filename": filename,
                "attribute": attribute,
                "value": value,
                "xs_language_pattern": XS_LANGUAGE_RE.pattern,
            },
        )
    return value


def validate_root(root: etree._Element, filename: str) -> str:
    """Validate the XLIFF 2.1 root element and return the declared version.

    Dispatch contract (documented in ``docs/xliff21-interchange-workflow.md``):

    * root QName must be ``{urn:oasis:names:tc:xliff:document:2.0}xliff``;
    * ``@version`` must be exactly ``"2.1"`` — an exact comparison against the **raw**
      attribute value, with no trimming and no normalisation, never a prefix, range or
      "≥ 2.0" test. ``2.2``, vendor versions and whitespace-padded spellings such as
      ``" 2.1 "`` / ``"2.1 "`` / ``" 2.1"`` are all refused, and the rejected document's
      raw value is preserved verbatim in the diagnostics;
    * a *2.2 core namespace* is refused with its own diagnostic (the 2.2 workflow is
      deferred, not silently downgraded to 2.1);
    * ``srcLang`` is required (§4.2.2.1) and ``srcLang``/``trgLang`` must satisfy the
      ``xs:language`` datatype the 2.1 core schema enforces;
    * ``its:version``, when present on the root, must be ``"2.0"`` (§5.9.12).
    """
    root_local = localname(root.tag)
    root_ns = namespace_of(root.tag)
    if root_local != "xliff":
        raise _error(
            DiagnosticErrorCode.XLIFF21_MALFORMED,
            (
                f"XLIFF 2.1 document '{filename}' has root element "
                f"'{root_local or '(none)'}' instead of 'xliff'."
            ),
            diagnostics={"filename": filename, "root_element": root_local or "(none)"},
        )
    if root_ns == XLIFF22_CORE_NS:
        raise _error(
            DiagnosticErrorCode.XLIFF21_CORE_NAMESPACE_UNSUPPORTED,
            (
                f"Document '{filename}' declares the XLIFF 2.2 core namespace "
                f"'{XLIFF22_CORE_NS}'. XLIFF 2.2 support is deferred; this filter implements "
                "OASIS XLIFF 2.1 only and refuses to downgrade a 2.2 document."
            ),
            recovery_hint=(
                "Export the document as XLIFF 2.1 (core namespace "
                f"'{XLIFF21_CORE_NS}', version=\"2.1\") or as XLIFF 2.0 "
                "(version=\"2.0\")."
            ),
            diagnostics={
                "filename": filename,
                "actual_namespace": root_ns,
                "supported_core_namespaces": [XLIFF21_CORE_NS],
                "supported_versions": ["2.0", XLIFF21_VERSION],
            },
        )
    if root_ns != XLIFF21_CORE_NS:
        kind = classify_namespace_21(root_ns)
        raise _error(
            DiagnosticErrorCode.XLIFF21_NAMESPACE_MISMATCH,
            (
                f"XLIFF 2.1 document '{filename}' must declare the shared OASIS XLIFF 2.x "
                f"core namespace '{XLIFF21_CORE_NS}'; found '{root_ns or '(none)'}' "
                f"({kind}). XLIFF 2.1 did not introduce a new core namespace."
            ),
            recovery_hint=(
                f'Declare xmlns="{XLIFF21_CORE_NS}" and version="2.1" on the root element. '
                "XLIFF 1.x documents use the XLIFF 1.2 filter."
            ),
            diagnostics={
                "filename": filename,
                "element": "xliff",
                "expected_namespace": XLIFF21_CORE_NS,
                "actual_namespace": root_ns or "(none)",
                "namespace_kind": kind,
            },
        )

    # The exact-version contract is applied to the *raw* attribute value: no ``strip()``, no
    # case folding, no normalisation. ``" 2.1 "`` is not the allow-listed value ``"2.1"`` and a
    # document carrying it is refused rather than silently corrected into acceptance.
    raw_version = root.get("version")
    version = "" if raw_version is None else str(raw_version)
    if version != XLIFF21_VERSION:
        trimmed = version.strip()
        if trimmed == "2.2":
            reason = "version_2_2_not_supported"
        elif trimmed == XLIFF21_VERSION:
            reason = "version_has_surrounding_whitespace"
        else:
            reason = "unsupported_version"
        diagnostics: dict[str, Any] = {
            "filename": filename,
            # The value exactly as declared in the file (never the trimmed form), so a
            # whitespace-only defect is diagnosable instead of invisible.
            "xliff_version": version or "(missing)",
            "declared_version_raw": version,
            "supported_versions": [XLIFF21_VERSION],
            "reason": reason,
        }
        detail = ""
        if reason == "version_has_surrounding_whitespace":
            diagnostics["declared_version_trimmed"] = trimmed
            diagnostics["whitespace_only_mismatch"] = True
            detail = (
                f" The declared value is '{version}', which differs from "
                f"'{XLIFF21_VERSION}' only by leading/trailing whitespace; the attribute is "
                "compared verbatim, so no trimming or normalisation is applied."
            )
        raise _error(
            DiagnosticErrorCode.XLIFF21_VERSION_UNSUPPORTED,
            (
                f"XLIFF version '{version if version else 'unknown'}' in '{filename}' is not "
                "supported by the XLIFF 2.1 profile; it requires version=\"2.1\" exactly "
                "(XLIFF 2.1 and 2.0 share the core namespace, so the declared version is the "
                "only discriminator; XLIFF 2.2 is deferred)." + detail
            ),
            recovery_hint=(
                'Re-export the document as XLIFF 2.1 (version="2.1", with no leading or '
                'trailing whitespace inside the attribute, in the OASIS 2.x core namespace) '
                'or as XLIFF 2.0 (version="2.0").'
            ),
            diagnostics=diagnostics,
        )

    src_lang = str(root.get("srcLang") or "").strip()
    if not src_lang:
        raise _error(
            DiagnosticErrorCode.XLIFF21_MALFORMED,
            (
                f"XLIFF 2.1 document '{filename}' has no srcLang attribute; §4.2.2.1 makes it "
                "required."
            ),
            recovery_hint='Declare the source language on the root element, e.g. srcLang="en-US".',
            diagnostics={"filename": filename, "missing_attribute": "srcLang"},
        )
    validate_language_tag(src_lang, attribute="srcLang", filename=filename)
    trg_lang = str(root.get("trgLang") or "").strip()
    if trg_lang:
        validate_language_tag(trg_lang, attribute="trgLang", filename=filename)

    its_version = root.get(f"{{{ITS_NS}}}version")
    if its_version is not None:
        value = str(its_version).strip()
        if value != ITS_VERSION_VALUE:
            raise _error(
                DiagnosticErrorCode.XLIFF21_ITS_INVALID,
                (
                    f"XLIFF 2.1 document '{filename}' declares its:version=\"{value}\"; §5.9.12 "
                    f"restricts the ITS version attribute to \"{ITS_VERSION_VALUE}\"."
                ),
                diagnostics={
                    "filename": filename,
                    "attribute": "its:version",
                    "value": value,
                    "allowed_values": [ITS_VERSION_VALUE],
                },
            )
    return version


def _require_its_container_id(el: etree._Element, *, context: str) -> str:
    raw = el.get(XML_ID_ATTR)
    value = str(raw).strip() if raw is not None else ""
    if not value:
        raise _error(
            DiagnosticErrorCode.XLIFF21_ITS_INVALID,
            (
                f"XLIFF 2.1 <its:{localname(el.tag)}> in {context} has no xml:id; the ITS "
                "Module requires one so that standoff references can resolve."
            ),
            recovery_hint=(
                f'Give the <its:{localname(el.tag)}> element a document-unique xml:id and '
                "reference it from its its:…Ref attribute."
            ),
            diagnostics={
                "context": context,
                "element": f"its:{localname(el.tag)}",
                "missing_attribute": "xml:id",
            },
        )
    return value


def _fail_its(
    message: str,
    *,
    context: str,
    element: str,
    reason: str,
    extra: dict[str, Any] | None = None,
    recovery_hint: str = "",
) -> None:
    diagnostics: dict[str, Any] = {
        "context": context,
        "element": element,
        "reason": reason,
    }
    diagnostics.update(extra or {})
    raise _error(
        DiagnosticErrorCode.XLIFF21_ITS_INVALID,
        message,
        recovery_hint=recovery_hint,
        diagnostics=diagnostics,
    )


def _validate_its_record(el: etree._Element, *, context: str, parent_local: str) -> None:
    """Validate one ``<its:locQualityIssue>`` / ``<its:provenanceRecord>`` (§5.9.11)."""
    name = localname(el.tag)
    if len(el) or (el.text or "").strip():
        _fail_its(
            (
                f"XLIFF 2.1 <its:{name}> in {context} must be empty but carries content; "
                "§5.9.11 defines both ITS record elements as always empty."
            ),
            context=context,
            element=f"its:{name}",
            reason="its_record_not_empty",
        )
    for child in el:
        if isinstance(child.tag, str):
            _fail_its(
                f"XLIFF 2.1 <its:{name}> in {context} must not contain child elements.",
                context=context,
                element=f"its:{name}",
                reason="its_record_has_child_element",
            )
    # Attributes: ``its.xsd`` declares them unqualified (``attributeFormDefault`` is
    # "unqualified"), and so does the standard's own example
    # (``<its:provenanceRecord revPerson="…" revOrg="…"/>``). ITS-namespace-qualified
    # spellings are tolerated because real tools emit them, but a *foreign*-namespace
    # attribute on an ITS record is a typed refusal.
    for attr in el.attrib:
        ns = namespace_of(attr)
        if ns not in ("", ITS_NS):
            _fail_its(
                (
                    f"XLIFF 2.1 <its:{name}> in {context} declares attribute "
                    f"'{{{ns}}}{attr.rsplit('}', 1)[-1]}'; the ITS Module defines only "
                    "unqualified (and ITS-namespace) attributes on ITS record elements."
                ),
                context=context,
                element=f"its:{name}",
                reason="its_record_foreign_attribute",
                extra={"attribute_namespace": ns},
            )
    present = {
        attr.rsplit("}", 1)[-1]
        for attr in el.attrib
        if namespace_of(attr) in ("", ITS_NS)
    }
    required_any = (
        LOC_QUALITY_ISSUE_REQUIRED_ANY
        if parent_local == "locQualityIssues"
        else PROVENANCE_REQUIRED_ANY
    )
    if not present.intersection(required_any):
        _fail_its(
            (
                f"XLIFF 2.1 <its:{name}> in {context} sets none of "
                f"{', '.join(required_any)}; §5.9.11 requires at least one of them."
            ),
            context=context,
            element=f"its:{name}",
            reason="its_record_missing_required_attribute",
            extra={"required_any": list(required_any)},
        )
    for attr, raw in el.attrib.items():
        if attr.rsplit("}", 1)[-1] == "version" and namespace_of(attr) in ("", ITS_NS):
            value = str(raw).strip()
            if value != ITS_VERSION_VALUE:
                _fail_its(
                    (
                        f"XLIFF 2.1 <its:{name}> in {context} declares its:version=\"{value}\"; "
                        f"§5.9.12 restricts it to \"{ITS_VERSION_VALUE}\"."
                    ),
                    context=context,
                    element=f"its:{name}",
                    reason="its_version_invalid",
                    extra={"value": value},
                )


def validate_its_tree(
    root: etree._Element,
    *,
    filename: str,
    max_items: int | None = None,
) -> dict[str, Any]:
    """Validate every ITS Module structure and return a preservation inventory.

    The ITS Module is *validated and preserved*, never interpreted: no ITS data category is
    computed, no ``its:annotatorsRef`` is resolved and no inheritance is materialised. The
    inventory only proves that the structures are well formed and counted, so import and
    export can report exactly what was kept.

    Implemented ITS constraints (all from §5.9.11/§5.9.12):

    * element placement (``locQualityIssues`` only under ``<unit>``; ``provenanceRecords``
      under ``<file>``/``<group>``/``<unit>``; records only inside their container),
    * container content model (one or more records, no other children) and required
      ``xml:id`` (document-unique),
    * record content model (empty element, ITS attributes only, at least one of the
      data-category attributes),
    * ``its:version`` value restricted to ``"2.0"``,
    * standoff reference resolution and scope (same unit for ``locQualityIssuesRef``;
      enclosing unit for inline ``provenanceRecordsRef``; same element or ancestor for
      structural ``provenanceRecordsRef``).

    Not implemented here (declared, not silently assumed): the ITS Schematron rules
    (``its.sch``) that constrain every ITS attribute's admissible elements, and any ITS data
    category processing. See ``docs/xliff21-interchange-workflow.md``.
    """
    inventory: dict[str, Any] = {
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
    }
    xml_ids: dict[str, str] = {}
    containers: list[tuple[str, str, etree._Element]] = []  # (kind, xml:id, element)
    standoff_refs: list[tuple[str, str, etree._Element]] = []
    inline_markers = {"mrk", "sm"}
    structural_ref_parents = {"file", "group", "unit"}
    total_containers = 0

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        ns = namespace_of(el.tag)
        name = localname(el.tag)
        if ns in (ITS_NS, ITSM_NS) and ns not in inventory["its_namespaces"]:
            inventory["its_namespaces"].append(ns)

        if ns == ITS_NS and name in ITS_ELEMENT_PARENTS:
            parent = el.getparent()
            parent_local = localname(parent.tag) if parent is not None else ""
            parent_ns = namespace_of(parent.tag) if parent is not None else ""
            context = (
                f"<{parent_local}> in '{filename}'"
                if parent is not None
                else f"document '{filename}'"
            )
            allowed_parents = ITS_ELEMENT_PARENTS[name]
            parent_ok = (
                (parent_ns == XLIFF21_CORE_NS and parent_local in allowed_parents)
                if name in ITS_CONTAINER_ELEMENTS
                else (parent_ns == ITS_NS and parent_local in allowed_parents)
            )
            if not parent_ok:
                _fail_its(
                    (
                        f"XLIFF 2.1 <its:{name}> in {context} is not allowed there; §5.9.11 "
                        "permits it only as a child of "
                        f"{', '.join('<' + p + '>' for p in sorted(allowed_parents))}."
                    ),
                    context=context,
                    element=f"its:{name}",
                    reason="its_element_not_allowed_here",
                    extra={
                        "parent_element": parent_local,
                        "parent_namespace": parent_ns or "(none)",
                        "allowed_parents": sorted(allowed_parents),
                    },
                    recovery_hint=(
                        "Move the ITS element to an admissible parent; ITS elements are not "
                        "allowed inside translatable content."
                    ),
                )

            if name in ITS_CONTAINER_ELEMENTS:
                total_containers += 1
                if max_items is not None and total_containers > max_items:
                    raise _error(
                        DiagnosticErrorCode.XLIFF21_LIMIT_EXCEEDED,
                        (
                            f"XLIFF 2.1 document '{filename}' declares more than {max_items} "
                            "ITS standoff containers, exceeding the configured limit."
                        ),
                        diagnostics={
                            "filename": filename,
                            "max_xliff21_its_items": max_items,
                        },
                    )
                xml_id = _require_its_container_id(el, context=context)
                if xml_id in xml_ids:
                    raise _error(
                        DiagnosticErrorCode.XLIFF21_DUPLICATE_XML_ID,
                        (
                            f"XLIFF 2.1 xml:id '{xml_id}' is declared more than once "
                            f"(<its:{name}> in {context}, already used by "
                            f"{xml_ids[xml_id]}); xml:id is document-unique."
                        ),
                        diagnostics={
                            "context": context,
                            "element": f"its:{name}",
                            "xml_id": xml_id,
                            "first_element": xml_ids[xml_id],
                        },
                    )
                xml_ids[xml_id] = f"<its:{name}> in {context}"
                inventory["xml_ids"].append(xml_id)
                containers.append((name, xml_id, el))
                if name == "locQualityIssues":
                    inventory["its_loc_quality_issues"] += 1
                else:
                    inventory["its_provenance_records"] += 1
                children = [c for c in el if isinstance(c.tag, str)]
                expected_child = (
                    "locQualityIssue" if name == "locQualityIssues" else "provenanceRecord"
                )
                if not children:
                    _fail_its(
                        (
                            f"XLIFF 2.1 <its:{name}> in {context} is empty; §5.9.11 requires "
                            f"one or more <its:{expected_child}> children."
                        ),
                        context=context,
                        element=f"its:{name}",
                        reason="its_container_without_records",
                        extra={"expected_child": f"its:{expected_child}"},
                    )
                for child in children:
                    if (
                        namespace_of(child.tag) != ITS_NS
                        or localname(child.tag) != expected_child
                    ):
                        _fail_its(
                            (
                                f"XLIFF 2.1 <its:{name}> in {context} contains "
                                f"<{localname(child.tag)}>; only <its:{expected_child}> is "
                                "allowed."
                            ),
                            context=context,
                            element=f"its:{name}",
                            reason="its_container_unexpected_child",
                            extra={
                                "child_element": localname(child.tag),
                                "child_namespace": namespace_of(child.tag) or "(none)",
                            },
                        )
            else:
                if name == "locQualityIssue":
                    inventory["its_loc_quality_issue_records"] += 1
                else:
                    inventory["its_provenance_record_items"] += 1
                _validate_its_record(el, context=context, parent_local=parent_local)
            inventory["its_structural_attributes"] += sum(
                1 for attr in el.attrib if namespace_of(attr) in (ITS_NS, ITSM_NS)
            )
            continue

        if ns in (ITS_NS, ITSM_NS) and name not in ITS_ELEMENT_PARENTS:
            _fail_its(
                (
                    f"XLIFF 2.1 document '{filename}' uses the ITS-namespace element "
                    f"<{{{ns}}}{name}>, which the XLIFF 2.1 ITS Module does not define "
                    "(§5.9.11 defines only locQualityIssues, locQualityIssue, "
                    "provenanceRecords and provenanceRecord)."
                ),
                context=f"document '{filename}'",
                element=f"{{{ns}}}{name}",
                reason="its_unknown_element",
                extra={"namespace": ns},
                recovery_hint=(
                    "Remove the element, or express the data category with the ITS "
                    "attributes/annotations the ITS Module defines."
                ),
            )

        for attr, raw in el.attrib.items():
            attr_ns = namespace_of(attr)
            if attr_ns not in (ITS_NS, ITSM_NS):
                continue
            attr_name = attr.rsplit("}", 1)[-1]
            if attr_ns == ITS_NS:
                if attr_name == "version" and str(raw).strip() != ITS_VERSION_VALUE:
                    _fail_its(
                        (
                            f"XLIFF 2.1 element <{name}> in '{filename}' declares "
                            f"its:version=\"{str(raw).strip()}\"; §5.9.12 restricts it to "
                            f"\"{ITS_VERSION_VALUE}\"."
                        ),
                        context=f"document '{filename}'",
                        element=f"<{name}>",
                        reason="its_version_invalid",
                        extra={"value": str(raw).strip()},
                    )
                if attr_name == "locQualityIssuesRef" and name not in inline_markers:
                    _fail_its(
                        (
                            f"XLIFF 2.1 element <{name}> in '{filename}' declares "
                            "its:locQualityIssuesRef; §5.9.12 defines that attribute on "
                            "<mrk> and <sm> only."
                        ),
                        context=f"document '{filename}'",
                        element=f"<{name}>",
                        reason="its_attribute_not_allowed_here",
                        extra={"attribute": "its:locQualityIssuesRef"},
                    )
                if attr_name == "provenanceRecordsRef" and (
                    name not in inline_markers and name not in structural_ref_parents
                ):
                    _fail_its(
                        (
                            f"XLIFF 2.1 element <{name}> in '{filename}' declares "
                            "its:provenanceRecordsRef; §5.9.12 defines that attribute on "
                            "<file>, <group>, <unit>, <mrk> and <sm> only."
                        ),
                        context=f"document '{filename}'",
                        element=f"<{name}>",
                        reason="its_attribute_not_allowed_here",
                        extra={"attribute": "its:provenanceRecordsRef"},
                    )
                if attr_name in ("locQualityIssuesRef", "provenanceRecordsRef"):
                    value = str(raw).strip()
                    if not value:
                        _fail_its(
                            (
                                f"XLIFF 2.1 element <{name}> in '{filename}' declares an empty "
                                f"its:{attr_name}."
                            ),
                            context=f"document '{filename}'",
                            element=f"<{name}>",
                            reason="its_reference_empty",
                        )
                    inventory["its_standoff_refs"] += 1
                    standoff_refs.append((attr_name, value, el))
            elif attr_name == "lang":
                value = str(raw).strip()
                if value:
                    validate_language_tag(value, attribute="itsm:lang", filename=filename)
            if name in inline_markers:
                inventory["its_inline_attributes"] += 1
            else:
                inventory["its_structural_attributes"] += 1

    for attr_name, value, el in standoff_refs:
        container_kind = (
            "locQualityIssues" if attr_name == "locQualityIssuesRef" else "provenanceRecords"
        )
        reference = value.removeprefix("#")
        container_el = next(
            (
                candidate
                for kind, xml_id, candidate in containers
                if kind == container_kind and xml_id == reference
            ),
            None,
        )
        if container_el is None:
            _fail_its(
                (
                    f"XLIFF 2.1 its:{attr_name}=\"{value}\" in '{filename}' does not resolve "
                    f"to a <its:{container_kind} xml:id> of this document."
                ),
                context=f"document '{filename}'",
                element=f"<{localname(el.tag)}>",
                reason="its_reference_not_found",
                extra={
                    "attribute": f"its:{attr_name}",
                    "value": value,
                    "available_xml_ids": sorted(
                        xml_id for kind, xml_id, _e in containers if kind == container_kind
                    ),
                },
                recovery_hint=(
                    f"Reference an existing <its:{container_kind} xml:id> (a bare id or a "
                    "'#id' fragment), or remove the reference."
                ),
            )
        if container_kind == "locQualityIssues" or localname(el.tag) in inline_markers:
            # Same <unit> scope (§5.9.12).
            if _nearest_ancestor(el, "unit") is not _nearest_ancestor(container_el, "unit"):
                _fail_its(
                    (
                        f"XLIFF 2.1 its:{attr_name}=\"{value}\" in '{filename}' resolves "
                        "outside its own <unit>; §5.9.12 requires the referenced "
                        f"<its:{container_kind}> to be within the enclosing <unit>."
                    ),
                    context=f"document '{filename}'",
                    element=f"<{localname(el.tag)}>",
                    reason="its_reference_out_of_scope",
                    extra={"attribute": f"its:{attr_name}", "value": value},
                )
        else:
            ancestor = el
            in_scope = False
            while ancestor is not None:
                if ancestor is container_el.getparent():
                    in_scope = True
                    break
                ancestor = ancestor.getparent()
            if not in_scope:
                _fail_its(
                    (
                        f"XLIFF 2.1 its:{attr_name}=\"{value}\" in '{filename}' resolves to a "
                        "standoff container that is neither inside the same element nor an "
                        "ancestor; §5.9.12 requires one of the two."
                    ),
                    context=f"document '{filename}'",
                    element=f"<{localname(el.tag)}>",
                    reason="its_reference_out_of_scope",
                    extra={"attribute": f"its:{attr_name}", "value": value},
                )

    inventory["orphan_standoff_containers"] = _count_orphan_containers(
        containers, standoff_refs
    )
    return inventory


def _nearest_ancestor(el: etree._Element, local: str) -> etree._Element | None:
    cur = el.getparent()
    while cur is not None:
        if namespace_of(cur.tag) == XLIFF21_CORE_NS and localname(cur.tag) == local:
            return cur
        cur = cur.getparent()
    return None


def _count_orphan_containers(
    containers: list[tuple[str, str, etree._Element]],
    refs: list[tuple[str, str, etree._Element]],
) -> int:
    referenced = {
        (
            "locQualityIssues" if attr == "locQualityIssuesRef" else "provenanceRecords",
            value.removeprefix("#"),
        )
        for attr, value, _el in refs
    }
    return sum(1 for kind, xml_id, _el in containers if (kind, xml_id) not in referenced)


def validate_change_tracking(
    root: etree._Element,
    *,
    filename: str,
    stats: dict[str, Any],
) -> None:
    """Validate the (informative) Change Tracking extension structures.

    §5.6 demoted Change Tracking to an **extension** and §1.3 lists its namespace as NOT
    XLIFF-defined, so its content is preserved verbatim and never interpreted. It is still
    validated structurally against the informative schema (``change_tracking.xsd``) so a
    malformed extension is a typed refusal rather than a silently preserved surprise.
    """
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        ns = namespace_of(el.tag)
        if ns != CHANGE_TRACKING_NS:
            if (
                ns == CHANGE_TRACKING_UNDEFINED_NS
                and "changetracking:2.1"
                not in stats.setdefault("undefined_change_tracking_namespaces", [])
            ):
                stats["undefined_change_tracking_namespaces"].append("changetracking:2.1")
            continue
        name = localname(el.tag)
        stats["change_tracking_elements"] = stats.get("change_tracking_elements", 0) + 1
        allowed = CHANGE_TRACKING_STRUCTURE.get(name)
        if allowed is None:
            raise _error(
                DiagnosticErrorCode.XLIFF21_CHANGE_TRACKING_INVALID,
                (
                    f"Change Tracking extension element <ctr:{name}> in '{filename}' is not "
                    "defined by the XLIFF 2.1 informative Change Tracking schema "
                    "(changeTrack/revisions/revision/item)."
                ),
                diagnostics={
                    "filename": filename,
                    "element": f"ctr:{name}",
                    "namespace": ns,
                    "allowed_elements": sorted(CHANGE_TRACKING_STRUCTURE),
                },
            )
        parent = el.getparent()
        parent_local = localname(parent.tag) if parent is not None else ""
        parent_ns = namespace_of(parent.tag) if parent is not None else ""
        if name != "changeTrack" and (
            parent_ns != CHANGE_TRACKING_NS
            or name not in CHANGE_TRACKING_STRUCTURE.get(parent_local, frozenset())
        ):
            raise _error(
                DiagnosticErrorCode.XLIFF21_CHANGE_TRACKING_INVALID,
                (
                    f"Change Tracking element <ctr:{name}> in '{filename}' is not in an "
                    f"admissible position (parent <{parent_local}>); the extension schema "
                    "nests changeTrack > revisions > revision > item."
                ),
                diagnostics={
                    "filename": filename,
                    "element": f"ctr:{name}",
                    "parent_element": parent_local or "(none)",
                },
            )
        for child in el:
            if not isinstance(child.tag, str):
                continue
            child_ns = namespace_of(child.tag)
            if child_ns != CHANGE_TRACKING_NS or localname(child.tag) not in allowed:
                raise _error(
                    DiagnosticErrorCode.XLIFF21_CHANGE_TRACKING_INVALID,
                    (
                        f"Change Tracking element <ctr:{name}> in '{filename}' contains "
                        f"<{localname(child.tag)}>; the informative schema allows only "
                        f"{sorted(allowed) or 'no child elements'}."
                    ),
                    diagnostics={
                        "filename": filename,
                        "element": f"ctr:{name}",
                        "child_element": localname(child.tag),
                        "allowed_children": sorted(allowed),
                    },
                )
        if name == "revisions" and not str(el.get("appliesTo") or "").strip():
            raise _error(
                DiagnosticErrorCode.XLIFF21_CHANGE_TRACKING_INVALID,
                (
                    f"Change Tracking <ctr:revisions> in '{filename}' has no appliesTo "
                    "attribute; the informative extension schema makes it required "
                    "(an NMTOKEN identifying the tracked element)."
                ),
                diagnostics={
                    "filename": filename,
                    "element": "ctr:revisions",
                    "missing_attribute": "appliesTo",
                },
            )
        if name == "item" and el.get("property") is None:
            raise _error(
                DiagnosticErrorCode.XLIFF21_CHANGE_TRACKING_INVALID,
                (
                    f"Change Tracking <ctr:item> in '{filename}' has no property attribute; "
                    "the informative extension schema makes it required."
                ),
                diagnostics={
                    "filename": filename,
                    "element": "ctr:item",
                    "missing_attribute": "property",
                },
            )

__all__ = [
    "CHANGE_TRACKING_NS",
    "CHANGE_TRACKING_UNDEFINED_NS",
    "ITSM_NS",
    "ITS_CONTAINER_ELEMENTS",
    "ITS_ELEMENT_PARENTS",
    "ITS_NS",
    "ITS_VERSION_VALUE",
    "LABEL",
    "XLIFF21_CORE_NS",
    "XLIFF21_VERSION",
    "XLIFF22_CORE_NS",
    "XS_LANGUAGE_RE",
    "classify_namespace_21",
    "is_change_tracking_namespace",
    "is_its_namespace",
    "validate_change_tracking",
    "validate_its_tree",
    "validate_language_tag",
    "validate_root",
]
