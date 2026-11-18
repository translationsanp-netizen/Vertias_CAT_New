"""OASIS XLIFF 2.2 dialect rules — root/namespace/version dispatch, Core deltas, PGS module.

Evidence base. Every normative statement below is quoted or paraphrased from the published
**XLIFF Version 2.2, Part 1: Core** and **Part 2: Extended**, both OASIS *Committee
Specifications* dated **13 March 2025** (stage ``cs01``; latest stage, not an OASIS
Standard — 2.1 was the last OASIS Standard, 13 February 2018), plus their normative XML
Schemas under ``https://docs.oasis-open.org/xliff/xliff-core/v2.2/schemas/``.

1. **The core namespace changed.** Part 1 §"Declared XML Namespaces" lists
   ``urn:oasis:names:tc:xliff:document:2.2``. This is the single most important difference
   from 2.1: 2.1 shares the 2.0 namespace (``…:document:2.0``) and therefore *cannot* be
   identified by its namespace, whereas a 2.2 document can — and must — be. Both facts are
   enforced by :func:`validate_root`, which requires the 2.2 namespace *and* the exact
   raw ``@version="2.2"``.
2. **``@version`` is an enumeration, not a free string.** Part 1 §3.3.1.42: "Value
   description: 2.0, 2.1 or 2.2 … For this specification, the version is *2.2*." A document
   in the 2.2 namespace may therefore schema-validly declare ``version="2.0"``. Such a
   document contradicts itself (2.0 does not define the 2.2 namespace), so this profile
   **refuses it instead of guessing** which workflow the user wanted: only the exact pair
   ``{urn:…:document:2.2}xliff`` + raw ``version="2.2"`` is accepted. The comparison is on the
   **raw attribute value** — no ``strip()``, no case-folding, no normalisation — so
   ``" 2.2 "``, ``"2.2 "`` and ``" 2.2"`` are refused with the raw value preserved in the
   diagnostics.
3. **Part 2 §1.1 / Appendix D:** "All valid XLIFF 2.0 and 2.1 files are valid XLIFF 2.2
   files … the practical workings of the previous versions of the XLIFF Core have not been
   affected." That is why this filter reuses the shared 2.x engine (traversal, inline engine,
   identity/signature layer, exporter) and only scopes the *core namespace* per import
   (:func:`app.filters.xliff2.dialect.core_namespace`).
4. **Root content model (Part 1 §3.2.2.1).** ``<xliff>`` contains, **in this order**,
   zero-or-one ``<notes>``, zero-or-one ``<mda:metadata>`` and one-or-more ``<file>``. The
   published content model defines no wildcard at the root, so any other child — including a
   XLIFF-defined module element that has no root-level position — is refused with
   ``XLIFF22_ROOT_STRUCTURE_INVALID`` rather than silently round-tripped.
5. **``trgLang`` is REQUIRED iff targets exist (Part 1 §3.2.2.1, unchanged from 2.1).** The
   converse is *not* enforced: a target-less bilingual template may omit ``trgLang``.
6. **``<note>/@ref`` is scoped to the enclosing ``<unit>`` (Part 1 §3.2.2.9):** "``ref``
   points to a ``<segment>``, ``<source>`` or ``<target>`` within the enclosing ``<unit>``".
   The value is a *fragment identifier* in the Part 2 §2.1/§2.3 syntax (relative when it does
   not start with ``/``), e.g. ``#f=f1/u=u1/s1`` or a bare ``#s1``.
7. **Plural, Gender and Select Module (Part 2 §4.9) — the one genuinely new module.**
   Namespace ``urn:oasis:names:tc:xliff:pgs:1.0``, fragment prefix ``pgs``, **no module
   elements** (§4.9.4: "None") and exactly two attributes:
   * ``pgs:switch`` on ``<unit>`` (§4.9.5.1): a space-separated list of ``keyword:variable``
     items. Allowed keywords: ``plural``, ``ordinal``, ``gender``, ``select`` — "No other
     selector keywords are allowed." (§4.9.5.2)
   * ``pgs:case`` on ``<segment>`` (§4.9.5.2): a space-separated tuple of values.
   * Constraint: "the number of space-separated items (variables) in the ``switch`` attribute
     of the unit MUST match the number of space-separated values in the ``case`` attribute";
     and "each value in case should also match the type of selector in the ``switch``
     attribute" — ``plural``/``ordinal`` take a numeric value (integer or decimal) or one of
     ``zero|one|two|few|many|other``; ``gender`` takes ``feminine|masculine|neuter|other``
     *or any other free-form token* (languages with more than three genders); ``select``
     takes anything.
8. **ITS Module (Part 2 §4.8)** declares ``http://www.w3.org/2005/11/its`` and
   ``urn:oasis:names:tc:xliff:itsm:2.0``. Part 1's ``<mrk>`` wildcard prose still mentions
   ``itsm:2.1`` in one place; that spelling is reported as a documented inconsistency and its
   content is preserved, never silently rewritten to ``2.0``.
9. **Change Tracking was *removed* from 2.2** (Part 2 Appendix D item 09: "Removed the
   informative Change Tracking Extension … a decision was taken to remove it completely from
   the current specification"). 2.1 still documented it as an informative extension. In 2.2
   it is therefore plain extension content: preserved verbatim, never validated against a
   schema the specification no longer publishes, and never interpreted.
10. **Every 2.0 module keeps its ``…:2.0`` namespace** (Part 1/Part 2 declared-namespace
    lists): metadata, matches, glossary, fs, resourcedata, sizerestriction, validation. A
    namespace such as ``urn:oasis:names:tc:xliff:metadata:2.2`` is **not** defined by 2.2 and
    is treated as foreign/extension content.
11. **Core namespace uniformity is enforced.** Because the 2.2 core vocabulary lives in its
    own URI, an element can be "XLIFF 2.x core" yet carry the *other* version's namespace.
    :func:`validate_core_namespace_uniformity` refuses such a document instead of letting a
    mixed-namespace tree reach the traversal (namespace-confusion control).
"""

from __future__ import annotations

import re
from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.xliff2.dialect import (
    MODULE_NAMESPACES,
    XLIFF2_NS,
    XLIFF22_CORE_NS,
    XLIFF_1X_NAMESPACES,
    localname,
    namespace_of,
    qname,
)

XLIFF22_VERSION = "2.2"
LABEL = "XLIFF 2.2"

#: Part 1 §"Declared XML Namespaces" — re-exported so callers never reach across modules.
XLIFF22_NS = XLIFF22_CORE_NS

#: Comma-free constant list of every core namespace that is *not* the 2.2 one, used to build a
#: precise refusal when a 2.0/2.1 (or 1.x) document is submitted to this profile.
OTHER_XLIFF_NAMESPACES = (XLIFF2_NS, *sorted(XLIFF_1X_NAMESPACES))

#: Plural, Gender and Select module (Part 2 §4.9.2).
PGS_NS = "urn:oasis:names:tc:xliff:pgs:1.0"
PGS_PREFIX = "pgs"

#: W3C ITS namespace and the XLIFF ITS Module namespace declared by 2.2 (Part 2 §4.8.2).
ITS_NS = "http://www.w3.org/2005/11/its"
ITSM_NS = "urn:oasis:names:tc:xliff:itsm:2.0"
#: Spelling that survives in one ``<mrk>`` wildcard sentence of Part 1 (§3.2.3.6). Reported,
#: preserved, never normalised to ``ITSM_NS``.
ITSM_LEGACY_NS = "urn:oasis:names:tc:xliff:itsm:2.1"

#: Change Tracking extension — **removed** from 2.2 (Part 2 Appendix D item 09).
CHANGE_TRACKING_NS = "urn:oasis:names:tc:xliff:changetracking:2.0"
CHANGE_TRACKING_LEGACY_NS = "urn:oasis:names:tc:xliff:changetracking:2.1"

#: Metadata module namespace (needed for the root-level ``<mda:metadata>`` position).
METADATA_NS = "urn:oasis:names:tc:xliff:metadata:2.0"

#: Every XLIFF-defined namespace of 2.2: the 2.0 modules keep their ``…:2.0`` URIs and the
#: only additions are ITS, ITSM and the new Plural/Gender/Select module.
MODULE_NAMESPACES_22: dict[str, str] = {
    **MODULE_NAMESPACES,
    ITS_NS: "its",
    ITSM_NS: "itsm",
    PGS_NS: "pgs",
}

#: Part 2 §4.9.5.1: the only allowed selector keywords.
SELECTOR_KEYWORDS = ("plural", "ordinal", "gender", "select")
#: Part 2 §4.9.5.2: the CLDR plural keywords accepted for ``plural``/``ordinal``.
PLURAL_KEYWORDS = ("zero", "one", "two", "few", "many", "other")
#: Part 2 §4.9.5.2: the predefined ``gender`` values (any other token is also valid).
GENDER_KEYWORDS = ("feminine", "masculine", "neuter", "other")

#: A ``numeric_value`` for ``plural``/``ordinal``: integer (``0``, ``7``, ``365``) or decimal
#: (``3.14``). Signed values and the ICU ``=N`` spelling are **not** part of the published
#: value space and are refused rather than coerced.
NUMERIC_SELECTOR_RE = re.compile(r"^\d+(?:\.\d+)?$")

#: XML Schema ``xs:language`` lexical space (``[a-zA-Z]{1,8}(-[a-zA-Z0-9]{1,8})*``). 2.2's
#: core XSD keeps the 2.1 typing of ``srcLang``/``trgLang`` as ``xs:language``. This is the
#: same lexical check the 2.1 profile performs; it is deliberately local so the two profiles
#: never import each other's internals. It never *rewrites* a declared language.
XS_LANGUAGE_RE = re.compile(r"^[A-Za-z]{1,8}(-[a-zA-Z0-9]{1,8})*$")

XML_NS = "http://www.w3.org/XML/1998/namespace"
XML_LANG_ATTR = f"{{{XML_NS}}}lang"
XML_SPACE_ATTR = f"{{{XML_NS}}}space"
XML_SPACE_VALUES = ("default", "preserve")

#: ITS Module element → the only admissible parents (Part 2 §4.8.11).
ITS_ELEMENT_PARENTS: dict[str, frozenset[str]] = {
    "locQualityIssues": frozenset({"unit"}),
    "locQualityIssue": frozenset({"locQualityIssues"}),
    "provenanceRecords": frozenset({"file", "group", "unit"}),
    "provenanceRecord": frozenset({"provenanceRecords"}),
}
ITS_CONTAINER_ELEMENTS = ("locQualityIssues", "provenanceRecords")

#: Core inline elements (Part 1 §3.2.3), used by the fragment-identifier resolver.
INLINE_LOCALS = ("cp", "ph", "pc", "sc", "ec", "mrk", "sm", "em")


def _error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    http_status: int = 400,
    recovery_hint: str = "",
    diagnostics: dict[str, Any] | None = None,
) -> CatDomainError:
    payload = dict(diagnostics or {})
    # Stamp the profile: these messages are authored for XLIFF 2.2 and must never be
    # re-labelled by ``relabel_error`` (which exists for the *shared* 2.x engine).
    payload.setdefault("xliff_profile", XLIFF22_VERSION)
    payload.setdefault("specification_status", "OASIS Committee Specification, 13 March 2025")
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.INTERCHANGE_PARSE,
        http_status=http_status,
        recovery_hint=recovery_hint,
        diagnostics=payload,
    )


def is_pgs_namespace(ns: str) -> bool:
    return ns == PGS_NS


def is_its_namespace(ns: str) -> bool:
    return ns in (ITS_NS, ITSM_NS, ITSM_LEGACY_NS)


def is_change_tracking_namespace(ns: str) -> bool:
    return ns in (CHANGE_TRACKING_NS, CHANGE_TRACKING_LEGACY_NS)


def classify_namespace_22(ns: str) -> str:
    """Classify a namespace in the XLIFF 2.2 world (Part 2 §1.3-style "XLIFF-defined")."""
    if ns == XLIFF22_CORE_NS:
        return "core"
    if ns in (XLIFF2_NS, *XLIFF_1X_NAMESPACES):
        return "other-xliff-version"
    if ns in MODULE_NAMESPACES_22:
        return "module"
    if is_change_tracking_namespace(ns):
        return "removed-extension"
    if not ns:
        return "none"
    return "vendor"


def iter_core(root: etree._Element, local: str):
    """Iterate elements with ``local`` name in the **2.2** core namespace, in document order."""
    for el in root.iter():
        if isinstance(el.tag, str) and el.tag == qname(local, XLIFF22_CORE_NS):
            yield el


def child_core(el: etree._Element, local: str) -> etree._Element | None:
    return el.find(qname(local, XLIFF22_CORE_NS))


def children_core(el: etree._Element, local: str) -> list[etree._Element]:
    return el.findall(qname(local, XLIFF22_CORE_NS))


def _nearest_core_ancestor(el: etree._Element, local: str) -> etree._Element | None:
    cur = el.getparent()
    while cur is not None:
        if namespace_of(cur.tag) == XLIFF22_CORE_NS and localname(cur.tag) == local:
            return cur
        cur = cur.getparent()
    return None


# ─────────────────────────────────────────────────────────────────────────────────────────
# Root contract: QName + core namespace + exact raw version
# ─────────────────────────────────────────────────────────────────────────────────────────


def validate_language_tag(
    value: str, *, attribute: str, filename: str, raw: str | None = None
) -> str:
    """Validate one ``xs:language``-typed language declaration (Part 1 §3.3.1.29/§3.3.1.37).

    The value is checked **as declared** and returned unchanged: this filter never rewrites a
    language of the document. A padded value such as ``" en "`` is not in the lexical space of
    ``xs:language`` and is refused with the raw value preserved.
    """
    if not XS_LANGUAGE_RE.match(value):
        raise _error(
            DiagnosticErrorCode.XLIFF22_LANGUAGE_TAG_INVALID,
            (
                f"XLIFF 2.2 document '{filename}' declares {attribute}={raw or value!r}, "
                "which is not a valid BCP 47 language tag in the lexical space of the "
                "xs:language datatype used by the 2.2 core schema."
            ),
            recovery_hint=(
                f'Declare {attribute} as a language tag such as "en", "en-GB" or "fa-AF" '
                "(no surrounding whitespace)."
            ),
            diagnostics={
                "filename": filename,
                "attribute": attribute,
                "declared_value_raw": raw if raw is not None else value,
                "declared_value": value,
                "expected": "xs:language",
            },
        )
    return value


def validate_root(root: etree._Element, filename: str) -> str:
    """Validate the XLIFF 2.2 root element; return the **raw** declared ``@version``.

    Fail-closed contract:

    * root local name must be ``xliff``;
    * root namespace must be exactly ``urn:oasis:names:tc:xliff:document:2.2`` — a 2.0/2.1
      core namespace, an XLIFF 1.x namespace or a foreign/missing namespace is refused with
      its own typed code, so a 2.0/2.1 document submitted to the 2.2 parser can never be
      silently treated as 2.2 content;
    * ``@version`` must equal ``"2.2"`` **exactly**, compared on the raw attribute value with
      no strip/case-fold/normalisation; the raw value is preserved in the diagnostics for
      every rejected spelling (including whitespace-only padding);
    * ``@srcLang`` is REQUIRED and ``@trgLang``/``@xml:space`` are validated when present.
    """
    root_local = localname(root.tag)
    root_ns = namespace_of(root.tag)

    if root_local != "xliff":
        raise _error(
            DiagnosticErrorCode.XLIFF22_MALFORMED,
            (
                f"XLIFF 2.2 document '{filename}' has root element "
                f"'{root_local or '(none)'}' instead of 'xliff'."
            ),
            diagnostics={
                "filename": filename,
                "root_element": root_local or "(none)",
                "root_namespace": root_ns or "(none)",
            },
        )

    if root_ns != XLIFF22_CORE_NS:
        kind = classify_namespace_22(root_ns)
        if root_ns in OTHER_XLIFF_NAMESPACES:
            raise _error(
                DiagnosticErrorCode.XLIFF22_CORE_NAMESPACE_UNSUPPORTED,
                (
                    f"Uploaded '{filename}' declares the XLIFF core namespace "
                    f"'{root_ns}', which is not the XLIFF 2.2 core namespace "
                    f"'{XLIFF22_CORE_NS}'. XLIFF 2.0 and 2.1 keep the "
                    "'urn:oasis:names:tc:xliff:document:2.0' namespace and XLIFF 1.2 keeps "
                    "its own; they are dispatched to their own workflows and are never "
                    "imported as XLIFF 2.2 content."
                ),
                recovery_hint=(
                    "Upload the file to its own workflow (XLIFF 2.0, XLIFF 2.1, XLIFF 1.2, "
                    '…), or re-export it as XLIFF 2.2 (xmlns="urn:oasis:names:tc:xliff:'
                    'document:2.2" version="2.2").'
                ),
                diagnostics={
                    "filename": filename,
                    "actual_namespace": root_ns,
                    "actual_namespace_kind": kind,
                    "expected_namespace": XLIFF22_CORE_NS,
                    "supported_versions": [XLIFF22_VERSION],
                },
            )
        raise _error(
            DiagnosticErrorCode.XLIFF22_NAMESPACE_MISMATCH,
            (
                f"XLIFF 2.2 document '{filename}' must declare the OASIS XLIFF 2.2 core "
                f"namespace '{XLIFF22_CORE_NS}'; found '{root_ns or '(none)'}' ({kind})."
            ),
            recovery_hint=(
                f'Declare xmlns="{XLIFF22_CORE_NS}" and version="2.2" on the root element. '
                "XLIFF 1.x documents use the XLIFF 1.2 filter."
            ),
            diagnostics={
                "filename": filename,
                "element": "xliff",
                "expected_namespace": XLIFF22_CORE_NS,
                "actual_namespace": root_ns or "(none)",
                "namespace_kind": kind,
            },
        )

    # ── Exact, raw ``@version`` gate (no strip, no case-fold, no normalisation). ──────────
    raw_version = root.get("version")
    declared_raw = "" if raw_version is None else str(raw_version)
    if declared_raw != XLIFF22_VERSION:
        trimmed = declared_raw.strip()
        raise _error(
            DiagnosticErrorCode.XLIFF22_VERSION_UNSUPPORTED,
            (
                f"XLIFF 2.2 document '{filename}' declares version={declared_raw!r}; the "
                "XLIFF 2.2 profile accepts @version='2.2' exactly, compared on the raw "
                "attribute value with no trimming or normalisation. "
                + (
                    "The declared value differs from '2.2' only by surrounding whitespace."
                    if trimmed == XLIFF22_VERSION
                    else "XLIFF 2.0 and 2.1 documents are handled by their own profiles."
                )
            ),
            recovery_hint=(
                'Write version="2.2" exactly (no leading/trailing whitespace). A 2.0 or 2.1 '
                "document must use its own workflow in the 2.0 core namespace."
            ),
            diagnostics={
                "filename": filename,
                "declared_version_raw": declared_raw,
                "declared_version_trimmed": trimmed,
                "declared_version_repr": repr(declared_raw),
                "expected_version": XLIFF22_VERSION,
                "whitespace_only_mismatch": trimmed == XLIFF22_VERSION,
                "normalisation_applied": False,
                "expected_namespace": XLIFF22_CORE_NS,
            },
        )

    # ── Mandatory / conditional root attributes. ─────────────────────────────────────────
    src_raw = root.get("srcLang")
    if src_raw is None or str(src_raw) == "":
        raise _error(
            DiagnosticErrorCode.XLIFF22_LANGUAGE_DECLARATION_MISMATCH,
            (
                f"XLIFF 2.2 document '{filename}' declares no srcLang; Part 1 §3.2.2.1 makes "
                "srcLang REQUIRED on the root element."
            ),
            recovery_hint='Declare srcLang on the root element (for example srcLang="en").',
            diagnostics={"filename": filename, "missing_attribute": "srcLang"},
        )
    validate_language_tag(str(src_raw), attribute="srcLang", filename=filename)

    trg_raw = root.get("trgLang")
    if trg_raw is not None:
        validate_language_tag(str(trg_raw), attribute="trgLang", filename=filename)

    space_raw = root.get(XML_SPACE_ATTR)
    if space_raw is not None and str(space_raw) not in XML_SPACE_VALUES:
        raise _error(
            DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
            (
                f"XLIFF 2.2 document '{filename}' declares xml:space={str(space_raw)!r}; "
                "Part 1 §3.3.2.2 allows only 'default' or 'preserve'."
            ),
            diagnostics={
                "filename": filename,
                "attribute": "xml:space",
                "declared_value_raw": str(space_raw),
                "allowed_values": list(XML_SPACE_VALUES),
            },
        )

    its_version = root.get(f"{{{ITS_NS}}}version")
    if its_version is not None and str(its_version) != "2.0":
        raise _error(
            DiagnosticErrorCode.XLIFF22_ITS_INVALID,
            (
                f"XLIFF 2.2 document '{filename}' declares its:version="
                f"{str(its_version)!r}; the ITS Module is restricted to ITS 2.0."
            ),
            diagnostics={
                "filename": filename,
                "attribute": "its:version",
                "declared_value_raw": str(its_version),
                "expected_value": "2.0",
            },
        )

    return declared_raw


def validate_core_namespace_uniformity(root: etree._Element, *, filename: str) -> None:
    """Refuse a document that mixes the 2.2 core namespace with another XLIFF core namespace.

    The shared 2.x engine treats every XLIFF 2.x core element uniformly, so without this
    check a ``<file>`` in the 2.0 namespace inside a 2.2 root would be traversed as if it were
    2.2 content (namespace confusion). An XLIFF 2.x element in the *other* version's namespace
    is a hard error, never a silent reinterpretation.
    """
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        ns = namespace_of(el.tag)
        if ns == XLIFF22_CORE_NS or ns not in (XLIFF2_NS, *XLIFF_1X_NAMESPACES):
            continue
        raise _error(
            DiagnosticErrorCode.XLIFF22_NAMESPACE_MISMATCH,
            (
                f"XLIFF 2.2 document '{filename}' mixes core namespaces: the element "
                f"<{localname(el.tag)}> uses '{ns}' while the root uses '{XLIFF22_CORE_NS}'. "
                "Every XLIFF core element of a 2.2 document must use the 2.2 core namespace."
            ),
            recovery_hint=(
                f'Re-write the whole document in "{XLIFF22_CORE_NS}" (a 2.0/2.1 fragment '
                "cannot be embedded in a 2.2 document as core content)."
            ),
            diagnostics={
                "filename": filename,
                "element": localname(el.tag),
                "actual_namespace": ns,
                "expected_namespace": XLIFF22_CORE_NS,
                "root_namespace": XLIFF22_CORE_NS,
            },
        )


def validate_root_children(root: etree._Element, *, filename: str) -> dict[str, int]:
    """Enforce the ordered root content model of Part 1 §3.2.2.1.

    ``<notes>?``, ``<mda:metadata>?``, ``<file>+`` — in that order, with no other child. The
    published content model defines no root-level wildcard, so a module/vendor element at the
    root is refused instead of being silently preserved out of position.
    """
    stage_of_child: list[tuple[str, str, str]] = []
    for child in root:
        if not isinstance(child.tag, str):
            continue
        ns = namespace_of(child.tag)
        name = localname(child.tag)
        if ns == XLIFF22_CORE_NS:
            stage_of_child.append((name, ns, "core"))
        elif ns == METADATA_NS and name == "metadata":
            stage_of_child.append((name, ns, "metadata"))
        else:
            stage_of_child.append((name, ns, classify_namespace_22(ns)))

    ranks = {"notes": 0, "metadata": 1, "file": 2}
    seen: list[str] = []
    files = 0
    metadata_count = 0
    notes_count = 0
    for order, (name, ns, kind) in enumerate(stage_of_child):
        if kind == "core" and name in ("notes", "file"):
            rank = ranks[name]
        elif kind == "metadata":
            rank = ranks["metadata"]
        else:
            raise _error(
                DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
                (
                    f"XLIFF 2.2 document '{filename}' has an element <{name}> (namespace "
                    f"'{ns or '(none)'}', {kind}) as a direct child of <xliff>. Part 1 "
                    "§3.2.2.1 allows only, in this order: an optional <notes>, an optional "
                    "<mda:metadata> and one or more <file> elements."
                ),
                recovery_hint=(
                    "Move module/extension data to <file>/<group>/<unit>, where the content "
                    "models define wildcards, or remove it from the root."
                ),
                diagnostics={
                    "filename": filename,
                    "element": name,
                    "namespace": ns or "(none)",
                    "namespace_kind": kind,
                    "child_index": order,
                    "allowed_root_children": ["notes?", "mda:metadata?", "file+"],
                },
            )
        if seen and rank < ranks[seen[-1]]:
            raise _error(
                DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
                (
                    f"XLIFF 2.2 document '{filename}' has <{name}> after <{seen[-1]}>; Part 1 "
                    "§3.2.2.1 fixes the order as <notes>?, <mda:metadata>?, <file>+."
                ),
                diagnostics={
                    "filename": filename,
                    "element": name,
                    "preceding_element": seen[-1],
                    "child_index": order,
                    "allowed_root_children": ["notes?", "mda:metadata?", "file+"],
                },
            )
        seen.append(name)
        if name == "file":
            files += 1
        elif name == "metadata":
            metadata_count += 1
            if metadata_count > 1:
                raise _error(
                    DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
                    (
                        f"XLIFF 2.2 document '{filename}' has more than one <mda:metadata> at "
                        "the root; Part 1 §3.2.2.1 allows at most one."
                    ),
                    diagnostics={
                        "filename": filename,
                        "element": "metadata",
                        "max_occurs": 1,
                    },
                )
        else:
            notes_count += 1
            if notes_count > 1:
                raise _error(
                    DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
                    (
                        f"XLIFF 2.2 document '{filename}' has more than one <notes> at the "
                        "root; Part 1 §3.2.2.1 allows at most one."
                    ),
                    diagnostics={"filename": filename, "element": "notes", "max_occurs": 1},
                )

    if files == 0:
        raise _error(
            DiagnosticErrorCode.XLIFF22_ROOT_STRUCTURE_INVALID,
            (
                f"XLIFF 2.2 document '{filename}' contains no <file> element; Part 1 §3.2.2.1 "
                "requires one or more."
            ),
            diagnostics={"filename": filename, "file_elements": 0, "min_occurs": 1},
        )
    return {"files": files, "root_notes": notes_count, "root_metadata": metadata_count}


# ─────────────────────────────────────────────────────────────────────────────────────────
# Plural, Gender and Select module (Part 2 §4.9)
# ─────────────────────────────────────────────────────────────────────────────────────────


def parse_switch(value: str, *, filename: str, unit_id: str) -> list[tuple[str, str]]:
    """Parse ``pgs:switch`` into ``[(keyword, variable)]`` (Part 2 §4.9.5.1)."""
    text = value.strip()
    if not text:
        raise _pgs_error(
            filename=filename,
            unit_id=unit_id,
            element="unit",
            attribute="pgs:switch",
            reason="switch_empty",
            message=(
                "the pgs:switch attribute is empty; §4.9.5.1 requires a space-separated "
                "list of 'keyword:variable' items."
            ),
            extra={"declared_value": value},
        )
    items: list[tuple[str, str]] = []
    for item in text.split():
        if ":" not in item:
            raise _pgs_error(
                filename=filename,
                unit_id=unit_id,
                element="unit",
                attribute="pgs:switch",
                reason="switch_item_not_keyword_colon_variable",
                message=(
                    f"the pgs:switch item {item!r} is not of the form 'keyword:variable'; "
                    "§4.9.5.1 requires a selector keyword, a colon, and the variable name."
                ),
                extra={"declared_value": value, "item": item},
            )
        keyword, _, variable = item.partition(":")
        if keyword not in SELECTOR_KEYWORDS:
            raise _pgs_error(
                filename=filename,
                unit_id=unit_id,
                element="unit",
                attribute="pgs:switch",
                reason="switch_keyword_unknown",
                message=(
                    f"the pgs:switch selector keyword {keyword!r} is not allowed; §4.9.5.1 "
                    f"permits only {', '.join(SELECTOR_KEYWORDS)}."
                ),
                extra={
                    "declared_value": value,
                    "keyword": keyword,
                    "allowed_keywords": list(SELECTOR_KEYWORDS),
                },
            )
        if not variable or ":" in variable:
            raise _pgs_error(
                filename=filename,
                unit_id=unit_id,
                element="unit",
                attribute="pgs:switch",
                reason="switch_variable_invalid",
                message=(
                    f"the pgs:switch item {item!r} has an invalid variable name; §4.9.5.1 "
                    "requires exactly one non-empty variable after the colon."
                ),
                extra={"declared_value": value, "item": item},
            )
        items.append((keyword, variable))
    return items


def _selector_value_valid(keyword: str, value: str) -> bool:
    """Does one ``pgs:case`` tuple item match the selector type (Part 2 §4.9.5.2)?"""
    if keyword in ("plural", "ordinal"):
        return bool(NUMERIC_SELECTOR_RE.match(value)) or value in PLURAL_KEYWORDS
    if keyword == "gender":
        # §4.9.5.2: feminine|masculine|neuter|other *or anything else* ("More than three
        # grammatical genders"). Only the lexical shape is constrained: one non-space token.
        return bool(value) and not any(ch.isspace() for ch in value)
    if keyword == "select":
        return bool(value)
    return False


def _pgs_error(
    *,
    filename: str,
    unit_id: str,
    element: str,
    attribute: str,
    reason: str,
    message: str,
    extra: dict[str, Any] | None = None,
) -> CatDomainError:
    diagnostics = {
        "filename": filename,
        "module": "plural_gender_select",
        "module_namespace": PGS_NS,
        "unit_id": unit_id,
        "element": element,
        "attribute": attribute,
        "reason": reason,
    }
    diagnostics.update(extra or {})
    return _error(
        DiagnosticErrorCode.XLIFF22_PGS_INVALID,
        (
            f"Plural/Gender/Select module error in unit '{unit_id}' of '{filename}': "
            f"{message}"
        ),
        recovery_hint=(
            "Fix the pgs:switch/pgs:case attributes so each <segment> carries a "
            "'pgs:case' tuple whose arity and selector types match the <unit> "
            "'pgs:switch' declaration (Part 2 §4.9.5)."
        ),
        diagnostics=diagnostics,
    )


def validate_pgs(
    root: etree._Element,
    *,
    filename: str,
    stats: dict[str, Any],
    max_variants: int,
) -> None:
    """Validate the Plural/Gender/Select module, or confirm its complete absence.

    Handled: attribute placement, selector keywords, ``keyword:variable`` shape, tuple arity,
    per-selector value typing, dangling ``pgs:case`` (a case with no ``switch``), a module
    *element* (the module defines none), and the per-unit variant ceiling.

    Not handled — and reported as such: no CLDR plural-rule evaluation, no variant generation
    and no n-to-m variant remodelling. Each variant is imported as its own translatable
    segment (``pgs:switch``/``pgs:case`` are preserved verbatim and re-validated on export).
    """
    switch_units = 0
    case_segments = 0
    variant_total = 0

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        ns = namespace_of(el.tag)
        if ns != PGS_NS:
            continue
        # §4.9.4 "Module Elements: None" — any element in the module namespace is invalid.
        raise _error(
            DiagnosticErrorCode.XLIFF22_PGS_INVALID,
            (
                f"The Plural/Gender/Select module defines no elements, but '{filename}' "
                f"contains <pgs:{localname(el.tag)}>. Part 2 §4.9.4: \"Module Elements: "
                'None"; the module contributes only the pgs:switch and pgs:case attributes.'
            ),
            recovery_hint=(
                "Remove the element and express the variants with pgs:switch on <unit> and "
                "pgs:case on each <segment>."
            ),
            diagnostics={
                "filename": filename,
                "module": "plural_gender_select",
                "module_namespace": PGS_NS,
                "element": f"pgs:{localname(el.tag)}",
                "reason": "module_element_not_defined",
            },
        )

    # Every element that carries a pgs:* attribute must be the element the module defines it on.
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in el.attrib:
            if not isinstance(attr, str) or not attr.startswith(f"{{{PGS_NS}}}"):
                continue
            attr_local = localname(attr)
            el_local = localname(el.tag)
            if el_local == "unit" and attr_local == "switch":
                continue
            if el_local == "segment" and attr_local == "case":
                continue
            raise _error(
                DiagnosticErrorCode.XLIFF22_PGS_INVALID,
                (
                    f"The attribute pgs:{attr_local} is not allowed on <{el_local}> in "
                    f"'{filename}'; Part 2 §4.9.5 defines pgs:switch on <unit> and pgs:case "
                    "on <segment> only."
                ),
                recovery_hint=(
                    "Move pgs:switch to the enclosing <unit> and pgs:case to each <segment>."
                ),
                diagnostics={
                    "filename": filename,
                    "module": "plural_gender_select",
                    "module_namespace": PGS_NS,
                    "element": el_local,
                    "attribute": f"pgs:{attr_local}",
                    "allowed_placement": {"pgs:switch": "unit", "pgs:case": "segment"},
                    "reason": "attribute_wrong_element",
                },
            )

    for unit in iter_core(root, "unit"):
        unit_id = str(unit.get("id") or "")
        raw_switch = unit.get(f"{{{PGS_NS}}}switch")
        selectors = (
            parse_switch(str(raw_switch), filename=filename, unit_id=unit_id)
            if raw_switch is not None
            else []
        )
        if selectors:
            switch_units += 1
        variants_here = 0
        for segment in unit.iter(qname("segment", XLIFF22_CORE_NS)):
            if namespace_of(segment.tag) != XLIFF22_CORE_NS:
                continue
            raw_case = segment.get(f"{{{PGS_NS}}}case")
            if raw_case is None:
                continue
            case_segments += 1
            variants_here += 1
            segment_id = str(segment.get("id") or "")
            if not selectors:
                raise _pgs_error(
                    filename=filename,
                    unit_id=unit_id,
                    element="segment",
                    attribute="pgs:case",
                    reason="case_without_switch",
                    message=(
                        f"segment '{segment_id}' declares pgs:case but the enclosing <unit> "
                        "declares no pgs:switch, so the tuple has no selector to bind to "
                        "(§4.9.5.2)."
                    ),
                    extra={
                        "segment_id": segment_id,
                        "declared_value": str(raw_case),
                    },
                )
            values = str(raw_case).split()
            if len(values) != len(selectors):
                raise _pgs_error(
                    filename=filename,
                    unit_id=unit_id,
                    element="segment",
                    attribute="pgs:case",
                    reason="case_arity_mismatch",
                    message=(
                        f"segment '{segment_id}' declares {len(values)} pgs:case value(s) "
                        f"but the <unit> pgs:switch has {len(selectors)} selector(s); "
                        "§4.9.5.2 requires the counts to match."
                    ),
                    extra={
                        "segment_id": segment_id,
                        "declared_value": str(raw_case),
                        "case_values": values,
                        "switch_selectors": [
                            f"{kw}:{var}" for kw, var in selectors
                        ],
                        "expected_arity": len(selectors),
                        "actual_arity": len(values),
                    },
                )
            for (keyword, variable), value in zip(selectors, values, strict=True):
                if not _selector_value_valid(keyword, value):
                    raise _pgs_error(
                        filename=filename,
                        unit_id=unit_id,
                        element="segment",
                        attribute="pgs:case",
                        reason="case_value_incompatible_with_selector",
                        message=(
                            f"segment '{segment_id}' has pgs:case value {value!r} for the "
                            f"'{keyword}' selector '{variable}'; §4.9.5.2 requires a numeric "
                            "value or a CLDR plural keyword for plural/ordinal, a "
                            "gender keyword or free-form other-gender token for gender, "
                            "and any value for select."
                        ),
                        extra={
                            "segment_id": segment_id,
                            "declared_value": str(raw_case),
                            "selector_keyword": keyword,
                            "selector_variable": variable,
                            "case_value": value,
                            "allowed_values": (
                                {
                                    "numeric_value": "0, 7, 365, 3.14",
                                    "plural_keywords": list(PLURAL_KEYWORDS),
                                }
                                if keyword in ("plural", "ordinal")
                                else (
                                    {
                                        "gender_keywords": list(GENDER_KEYWORDS),
                                        "other": "any single free-form token",
                                    }
                                    if keyword == "gender"
                                    else {"select": "any value"}
                                )
                            ),
                        },
                    )
        if variants_here:
            variant_total += variants_here
            if variants_here > max_variants:
                raise _error(
                    DiagnosticErrorCode.XLIFF22_LIMIT_EXCEEDED,
                    (
                        f"Unit '{unit_id}' in '{filename}' declares {variants_here} "
                        f"Plural/Gender/Select variants; this deployment accepts at most "
                        f"{max_variants} variants per unit."
                    ),
                    http_status=413,
                    diagnostics={
                        "filename": filename,
                        "unit_id": unit_id,
                        "variants": variants_here,
                        "limit": max_variants,
                        "limit_name": "max_xliff22_pgs_variants",
                    },
                )

    stats["pgs_switch_units"] = switch_units
    stats["pgs_case_segments"] = case_segments
    stats["pgs_variants"] = variant_total


# ─────────────────────────────────────────────────────────────────────────────────────────
# <note>/@ref — fragment identification scoped to the enclosing <unit> (Part 1 §3.2.2.9)
# ─────────────────────────────────────────────────────────────────────────────────────────


#: Part 2 §2.1 ancestor selectors, with the order §2 requires them to appear in ("When used,
#: the following selectors MUST be declared in this order: file selector, group selector and
#: unit selector").
ANCESTOR_SELECTOR_ORDER = {"f": 0, "g": 1, "u": 2}

#: Registered fragment-identification prefixes of the Part 2 modules (§4.1 ``mtc``, §4.2 ``gls``,
#: §4.3 ``fs``, §4.4 ``mda``, §4.5 ``res``, §4.6 ``slr``, §4.7 ``val``, §4.8 ``its``,
#: §4.9 ``pgs``), i.e. the prefixes §2.2 allows in a selector.
MODULE_FRAGMENT_PREFIXES = ("mtc", "gls", "fs", "mda", "res", "slr", "val", "its", "pgs")

#: Part 2 §2 grammar (``<prefix>`` and ``<id>``) is expressed in ``NMTOKEN``, i.e. the XML Schema
#: simple type, which is production **[7]** of XML 1.0 (Fifth Edition) §2.3:
#:
#:     NMTOKEN        ::= (NameChar)+
#:     NameChar       ::= NameStartChar | "-" | "." | [0-9] | #xB7
#:                        | [#x0300-#x036F] | [#x203F-#x2040]
#:     NameStartChar  ::= ":" | [A-Z] | "_" | [a-z] | [#xC0-#xD6] | [#xD8-#xF6] | [#xF8-#x2FF]
#:                        | [#x370-#x37D] | [#x37F-#x1FFF] | [#x200C-#x200D] | [#x2070-#x218F]
#:                        | [#x2C00-#x2FEF] | [#x3001-#xD7FF] | [#xF900-#xFDCF] | [#xFDF0-#xFFFD]
#:                        | [#x10000-#xEFFFF]
#:
#: The set is written out **exactly** instead of being approximated with a language-specific
#: character class: Python's ``\w`` is not the XML ``NameChar`` set — it rejects combining marks
#: (``#x0300-#x036F``), which are legal in an ``NMTOKEN`` and occur in the Persian/Arabic,
#: Devanagari and Vietnamese identifiers this workflow has to accept, while it *accepts* characters
#: XML excludes (e.g. ``U+00AA``, ``U+00B2``). An approximation in either direction is wrong: it
#: would either refuse a conformant document or accept a non-conformant expression.
#:
#: Every code point outside these productions — including whitespace, ``/``, ``=``, ``#``, control
#: characters, ``U+037E`` and ``U+FFFE``/``U+FFFF`` — is not an ``NMTOKEN`` character, so a selector
#: containing one is lexically malformed (Part 2 §2) and is refused.
_XML_NAME_START_CHAR_RANGES: tuple[tuple[int, int], ...] = (
    (0x3A, 0x3A),  # ":"
    (0x41, 0x5A),  # "A"-"Z"
    (0x5F, 0x5F),  # "_"
    (0x61, 0x7A),  # "a"-"z"
    (0xC0, 0xD6),
    (0xD8, 0xF6),
    (0xF8, 0x2FF),
    (0x370, 0x37D),
    (0x37F, 0x1FFF),
    (0x200C, 0x200D),
    (0x2070, 0x218F),
    (0x2C00, 0x2FEF),
    (0x3001, 0xD7FF),
    (0xF900, 0xFDCF),
    (0xFDF0, 0xFFFD),
    (0x10000, 0xEFFFF),
)

#: ``NameChar`` — ``NameStartChar`` plus the six additional productions.
_XML_NAME_CHAR_EXTRA_RANGES: tuple[tuple[int, int], ...] = (
    (0x2D, 0x2D),  # "-"
    (0x2E, 0x2E),  # "."
    (0x30, 0x39),  # "0"-"9"
    (0xB7, 0xB7),  # middle dot
    (0x300, 0x36F),  # combining marks
    (0x203F, 0x2040),  # undertie, character tie
)

_XML_NAME_CHAR_RANGES: tuple[tuple[int, int], ...] = tuple(
    sorted(_XML_NAME_START_CHAR_RANGES + _XML_NAME_CHAR_EXTRA_RANGES)
)


def _ranges_to_class_body(ranges: tuple[tuple[int, int], ...]) -> str:
    """Render sorted code-point ranges as the body of a regular-expression character class."""
    parts: list[str] = []
    for low, high in ranges:
        if low == high:
            parts.append(re.escape(chr(low)))
        else:
            parts.append(f"{re.escape(chr(low))}-{re.escape(chr(high))}")
    return "".join(parts)


_FRAGMENT_NMTOKEN_RE = re.compile(rf"^[{_ranges_to_class_body(_XML_NAME_CHAR_RANGES)}]+$")


def is_xml_nmtoken(value: str) -> bool:
    """True when ``value`` is an XML 1.0 (Fifth Edition) ``NMTOKEN`` — one or more ``NameChar``.

    Exposed so the fragment resolver and its tests share **one** definition of the production
    instead of two approximations.
    """
    return bool(value) and _FRAGMENT_NMTOKEN_RE.match(value) is not None


def _parse_fragment_expression(
    ref: str,
) -> tuple[bool, list[tuple[str | None, str]], str | None, dict[str, Any]]:
    """Split a fragment identifier into its selectors (Part 2 §2 grammar).

    Returns ``(absolute, selectors, error_reason, detail)`` where each selector is
    ``(prefix, id)`` with ``prefix`` ``None`` for the bare form. ``error_reason`` is set when the
    *lexical* form is already invalid, so a malformed expression is never partially interpreted.
    """
    detail: dict[str, Any] = {}
    if not ref.startswith("#"):
        # §3.3.1.27 scopes note/@ref to an element of the *same* unit, so a non-fragment IRI
        # (an external resource, a bare path) cannot be a conformant note reference.
        return False, [], "not_a_fragment_identifier", detail

    body = ref[1:]
    absolute = body.startswith("/")
    if absolute:
        body = body[1:]
    if not body:
        return absolute, [], "empty_fragment", detail

    tokens = body.split("/")
    if any(token == "" for token in tokens):
        return absolute, [], "empty_selector", {"selectors": body}

    selectors: list[tuple[str | None, str]] = []
    for token in tokens:
        prefix, sep, value = token.partition("=")
        if not sep:
            if not is_xml_nmtoken(token):
                return absolute, [], "malformed_selector", {"selector": token}
            selectors.append((None, token))
            continue
        if (
            not prefix
            or not is_xml_nmtoken(prefix)
            or not value
            or not is_xml_nmtoken(value)
        ):
            return absolute, [], "malformed_selector", {"selector": token}
        selectors.append((prefix, value))
    return absolute, selectors, None, detail


def _selector_structure_error(
    selectors: list[tuple[str | None, str]],
) -> tuple[str | None, dict[str, Any]]:
    """Enforce the *whole-expression* constraints of Part 2 §2 (not just the last selector)."""
    # "There MUST NOT be two identical prefixes in the expression."
    prefixes = [prefix for prefix, _ in selectors if prefix is not None]
    duplicates = sorted({prefix for prefix in prefixes if prefixes.count(prefix) > 1})
    if duplicates:
        return "duplicate_prefix", {
            "duplicate_prefix": duplicates[0],
            "selector_prefixes": prefixes,
        }

    # Module/extension, note, segment/ignorable/source-inline, target-inline and data selectors
    # are terminal: "Only one of them MAY be used" and "The one used MUST be the last selector".
    terminal_positions = [
        index
        for index, (prefix, _) in enumerate(selectors)
        if prefix is None or prefix not in ANCESTOR_SELECTOR_ORDER
    ]
    if len(terminal_positions) > 1:
        return "multiple_terminal_selectors", {
            "terminal_selectors": [selectors[index][0] or "" for index in terminal_positions]
        }
    if terminal_positions and terminal_positions[0] != len(selectors) - 1:
        terminal = selectors[terminal_positions[0]]
        return "terminal_selector_not_last", {
            "terminal_selector": terminal[0] or "",
            "terminal_id": terminal[1],
            "position": terminal_positions[0],
            "selector_count": len(selectors),
        }

    # "file selector, group selector and unit selector" — in that order, each at most once.
    ancestor_order = [
        ANCESTOR_SELECTOR_ORDER[prefix]
        for prefix, _ in selectors
        if prefix in ANCESTOR_SELECTOR_ORDER
    ]
    if ancestor_order != sorted(ancestor_order):
        return "selectors_out_of_order", {
            "ancestor_selectors": [
                prefix for prefix, _ in selectors if prefix in ANCESTOR_SELECTOR_ORDER
            ],
            "required_order": ["f", "g", "u"],
        }

    if not terminal_positions:
        # ``#f=f1/u=u1`` names an ancestor, never a segment/source/target: §3.3.1.27 requires a
        # segment, source or target, so the expression is incomplete.
        return "missing_terminal_selector", {
            "ancestor_selectors": [
                prefix for prefix, _ in selectors if prefix in ANCESTOR_SELECTOR_ORDER
            ],
        }
    return None, {}


def _resolve_fragment(
    root: etree._Element, unit: etree._Element, ref: str
) -> tuple[etree._Element | None, str, dict[str, Any]]:
    """Resolve a fragment identifier to the element it names.

    Implements **the whole expression**, not just its last selector:

    * Part 2 §2 grammar — ``#``, optional ``/``, selectors separated by ``/``, each selector a
      bare ``<id>`` or ``<prefix>=<id>`` with NMTOKEN prefix and id;
    * §2 "Constraints" — no two identical prefixes; the file, group and unit selectors declared
      in that order; exactly one terminal selector (module/extension, note, data, segment,
      ignorable, source-inline, target-inline) and it MUST be last;
    * §2.1 — ``f``/``g``/``u`` name a ``file``/``group``/``unit`` id, so a *declared* ancestor
      selector has to agree with the real ancestry of the enclosing unit; a wrong file, group or
      unit id does not resolve;
    * §2.3 — a reference that does not start with ``/`` is relative, so any omitted ``f``/``g``/
      ``u`` selector is inherited from the enclosing file/group/unit (that inheritance is exactly
      why the terminal id is looked up *inside* the enclosing unit). An **absolute** reference
      inherits nothing, so it must name the enclosing file and unit explicitly.

    Returns ``(element, reason, detail)``; ``element`` is ``None`` when the reference does not
    resolve, with ``reason`` and ``detail`` describing precisely which part failed.
    """
    detail: dict[str, Any] = {}
    absolute, selectors, reason, parse_detail = _parse_fragment_expression(ref)
    if reason is not None:
        return None, reason, {**detail, **parse_detail}
    detail["absolute"] = absolute
    detail["selectors"] = [f"{prefix}={value}" if prefix else value for prefix, value in selectors]

    reason, structure_detail = _selector_structure_error(selectors)
    if reason is not None:
        return None, reason, {**detail, **structure_detail}

    declared = {prefix: value for prefix, value in selectors if prefix is not None}

    # ── §2.1 + §2.3: every declared ancestor selector must agree with the real ancestry ──────
    file_el = _nearest_core_ancestor(unit, "file")
    group_ancestors: list[etree._Element] = []
    cursor = unit.getparent()
    while cursor is not None:
        if namespace_of(cursor.tag) == XLIFF22_CORE_NS and localname(cursor.tag) == "group":
            group_ancestors.append(cursor)
        cursor = cursor.getparent()

    if "f" in declared:
        expected_file_id = str(file_el.get("id") or "") if file_el is not None else None
        if expected_file_id is None:
            return None, "file_selector_outside_enclosing_file", {
                **detail,
                "declared_file": declared["f"],
            }
        if declared["f"] != expected_file_id:
            return None, "file_selector_mismatch", {
                **detail,
                "declared_file": declared["f"],
                "enclosing_file": expected_file_id,
            }

    if "g" in declared:
        group_ids = [str(group.get("id") or "") for group in group_ancestors]
        if not group_ids:
            return None, "group_selector_outside_enclosing_group", {
                **detail,
                "declared_group": declared["g"],
            }
        if declared["g"] not in group_ids:
            return None, "group_selector_mismatch", {
                **detail,
                "declared_group": declared["g"],
                "enclosing_groups": group_ids,
            }

    if "u" in declared:
        expected_unit_id = str(unit.get("id") or "")
        if declared["u"] != expected_unit_id:
            return None, "unit_selector_mismatch", {
                **detail,
                "declared_unit": declared["u"],
                "enclosing_unit": expected_unit_id,
            }

    if absolute:
        # §2.3: only relative references inherit omitted selectors.
        missing = [prefix for prefix in ("f", "u") if prefix not in declared]
        if missing:
            return None, "absolute_reference_missing_ancestor_selector", {
                **detail,
                "missing_selectors": missing,
            }

    # ── The terminal selector decides which element inside the unit is addressed ─────────────
    prefix, value = selectors[-1]

    def _lookup(
        local: str, ident: str, *, want_target: bool | None = None
    ) -> etree._Element | None:
        """Find ``local`` with ``id == ident`` inside the unit.

        A source and a target inline element legitimately share one id (Part 1 §3.2.2.12/13),
        so the side must be selected explicitly instead of taking the first match.
        """
        for candidate in unit.iter(qname(local, XLIFF22_CORE_NS)):
            if str(candidate.get("id") or "") != ident:
                continue
            if want_target is None or _in_target(candidate, unit) is want_target:
                return candidate
        return None

    if prefix is None:
        # §2.1: an id for a <segment>, an <ignorable> or a source inline element, unique within
        # the enclosing <unit> (the matching target inline element is addressed with ``t=``).
        matches: list[etree._Element] = []
        for local in ("segment", "ignorable"):
            found = _lookup(local, value)
            if found is not None:
                matches.append(found)
        for inline in INLINE_LOCALS:
            found = _lookup(inline, value, want_target=False)
            if found is not None:
                matches.append(found)
        if not matches:
            return None, "unresolved", {**detail, "terminal_id": value}
        if len(matches) > 1:
            # Defensive: part 1 §3.3.1.21 makes these ids unique within the unit. If a document
            # nevertheless carries a collision, refuse instead of silently picking one.
            return None, "ambiguous_reference", {
                **detail,
                "terminal_id": value,
                "matched_elements": [localname(match.tag) for match in matches],
            }
        found = matches[0]
        local = localname(found.tag)
        # Report which kind of core element the id addressed: ``segment``, ``ignorable`` or
        # ``source-inline`` (the target side is only reachable through the ``t=`` selector).
        resolved_kind = local if local in ("segment", "ignorable") else "source-inline"
        return found, resolved_kind, detail

    if prefix == "t":
        # §2.1: an id for an inline element in the <target> of the enclosing <unit>.
        for inline in INLINE_LOCALS:
            found = _lookup(inline, value, want_target=True)
            if found is not None:
                return found, "target-inline", detail
        return None, "unresolved_target_inline", {**detail, "terminal_id": value}

    if prefix in ("n", "d"):
        # §2.1 note/data selectors are terminal, but a note/@ref may only point at a <segment>,
        # <source> or <target> (Part 1 §3.3.1.27).
        return None, "references_note_or_data", {**detail, "selector_prefix": prefix}
    if prefix == "xlf":
        return None, "references_builtin_code", {**detail, "selector_prefix": prefix}
    if prefix in MODULE_FRAGMENT_PREFIXES:
        # §2.2 allows module selectors in a fragment, but §3.3.1.27 does not allow a note to
        # reference module content.
        return None, "references_module_element", {**detail, "selector_prefix": prefix}
    return None, "unregistered_selector_prefix", {**detail, "selector_prefix": prefix}


def _in_target(el: etree._Element, unit: etree._Element) -> bool:
    cur = el.getparent()
    while cur is not None and cur is not unit:
        if namespace_of(cur.tag) == XLIFF22_CORE_NS and localname(cur.tag) == "target":
            return True
        cur = cur.getparent()
    return False


def validate_note_refs(
    root: etree._Element, *, filename: str, stats: dict[str, Any]
) -> None:
    """Validate every ``<note>/@ref`` against its enclosing ``<unit>`` (Part 1 §3.2.2.9)."""
    refs = 0
    for note in iter_core(root, "note"):
        raw_ref = note.get("ref")
        if raw_ref is None:
            continue
        refs += 1
        value = str(raw_ref)
        unit = _nearest_core_ancestor(note, "unit")
        if unit is None:
            note_id = str(note.get("id") or "")
            raise _error(
                DiagnosticErrorCode.XLIFF22_NOTE_REF_INVALID,
                (
                    f"<note{(' id=' + repr(note_id)) if note_id else ''}> in '{filename}' "
                    f"declares ref={value!r} but sits outside any <unit>. Part 1 §3.2.2.9 "
                    "scopes note/@ref to the enclosing <unit>, so a file- or group-level "
                    "note cannot carry a reference."
                ),
                recovery_hint=(
                    "Move the note into the <unit> whose segment/source/target it "
                    "annotates, or remove the ref attribute."
                ),
                diagnostics={
                    "filename": filename,
                    "note_id": note_id,
                    "declared_ref": value,
                    "reason": "no_enclosing_unit",
                    "scope": "enclosing <unit>",
                },
            )
        note_id = str(note.get("id") or "")
        unit_id = str(unit.get("id") or "")
        target, reason, resolution = _resolve_fragment(root, unit, value)
        if target is None:
            raise _error(
                DiagnosticErrorCode.XLIFF22_NOTE_REF_INVALID,
                (
                    f"<note{(' id=' + repr(note_id)) if note_id else ''}> in unit "
                    f"'{unit_id}' of '{filename}' declares ref={value!r}, which does "
                    "not resolve to a <segment>, <source> or <target> within the "
                    "enclosing <unit> (reason: "
                    f"{reason}); Part 1 §3.2.2.9 scopes note/@ref to the unit."
                ),
                recovery_hint=(
                    "Point ref at a segment id of the same unit (for example "
                    "'#s1' or '#f=f1/u=u1/s1'), or remove the reference."
                ),
                diagnostics={
                    "filename": filename,
                    "unit_id": unit_id,
                    "note_id": note_id,
                    "declared_ref": value,
                    "reason": reason,
                    "scope": "enclosing <unit>",
                    # Which expression part failed: the selectors as declared, the offending
                    # prefix/id, the expected ancestry. Never a filesystem path.
                    **{key: item for key, item in resolution.items() if key != "declared_ref"},
                },
            )
    stats["note_refs"] = refs


# ─────────────────────────────────────────────────────────────────────────────────────────
# ITS Module (Part 2 §4.8) — validated + preserved, never interpreted
# ─────────────────────────────────────────────────────────────────────────────────────────


def validate_its(root: etree._Element, *, filename: str, stats: dict[str, Any]) -> None:
    """Structurally validate the ITS/ITS-Module content of a 2.2 document.

    "Validated" means: element placement per §4.8.11 (and the container shapes those elements
    imply), and standoff references that resolve — collected from **every** element, not only
    from ITSM ones, because the references live on core ``<mrk>``/``<pc>`` and on
    ``<file>``/``<group>``/``<unit>``. Data categories are **not** interpreted: no inheritance,
    no ``its:annotatorsRef`` resolution, no mapping to native formats.
    """
    containers: dict[str, list[str]] = {name: [] for name in ITS_CONTAINER_ELEMENTS}
    refs: list[tuple[str, str, str]] = []

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        el_ns = namespace_of(el.tag)
        el_local = localname(el.tag)

        # ITS attributes may appear on any element the module allows them on; record every
        # standoff reference regardless of which namespace owns the element.
        for attr in el.attrib:
            if not isinstance(attr, str):
                continue
            attr_ns = namespace_of(attr)
            if attr_ns == ITSM_LEGACY_NS:
                # Documented 2.2 inconsistency (Part 1 <mrk> wildcard names itsm:2.1).
                stats["its_legacy_namespaces"] = (
                    stats.get("its_legacy_namespaces", 0) + 1
                )
                continue
            if attr_ns != ITS_NS:
                continue
            stats["its_attributes"] = stats.get("its_attributes", 0) + 1
            attr_local = localname(attr)
            if attr_local in ("locQualityIssuesRef", "provenanceRecordsRef"):
                refs.append((attr_local, str(el.get(attr) or ""), el_local))

        if el_ns == ITSM_LEGACY_NS:
            # Documented 2.2 inconsistency: one <mrk> wildcard sentence still names itsm:2.1.
            # The content is preserved verbatim and the spelling reported, never rewritten.
            stats["its_legacy_namespaces"] = stats.get("its_legacy_namespaces", 0) + 1
            continue
        if el_ns != ITSM_NS:
            # W3C ITS namespace elements and core/module elements: attributes already counted.
            continue

        stats["its_elements"] = stats.get("its_elements", 0) + 1
        allowed_parents = ITS_ELEMENT_PARENTS.get(el_local)
        parent = el.getparent()
        parent_local = localname(parent.tag) if parent is not None else ""
        if allowed_parents is None or parent_local not in allowed_parents:
            raise _error(
                DiagnosticErrorCode.XLIFF22_ITS_INVALID,
                (
                    f"ITS Module element <its:{el_local}> in '{filename}' is not allowed here "
                    f"(parent <{parent_local or '(none)'}>); Part 2 §4.8.11 defines only "
                    "<its:locQualityIssues> (in <unit>), <its:locQualityIssue>, "
                    "<its:provenanceRecords> (in <file>/<group>/<unit>) and "
                    "<its:provenanceRecord>."
                ),
                diagnostics={
                    "filename": filename,
                    "module": "its",
                    "element": f"its:{el_local}",
                    "parent_element": parent_local or "(none)",
                    "allowed_parents": sorted(allowed_parents or ()),
                    "reason": "its_element_misplaced",
                },
            )
        if el_local not in ITS_CONTAINER_ELEMENTS:
            continue
        xml_id = str(el.get(f"{{{XML_NS}}}id") or "")
        if not xml_id:
            raise _error(
                DiagnosticErrorCode.XLIFF22_ITS_INVALID,
                (
                    f"ITS Module container <its:{el_local}> in '{filename}' has no xml:id; "
                    "Part 2 §4.8.11 makes xml:id REQUIRED on standoff containers."
                ),
                diagnostics={
                    "filename": filename,
                    "module": "its",
                    "element": f"its:{el_local}",
                    "missing_attribute": "xml:id",
                    "reason": "its_container_without_xml_id",
                },
            )
        record_local = (
            "locQualityIssue" if el_local == "locQualityIssues" else "provenanceRecord"
        )
        if not any(
            isinstance(child.tag, str)
            and namespace_of(child.tag) == ITSM_NS
            and localname(child.tag) == record_local
            for child in el
        ):
            raise _error(
                DiagnosticErrorCode.XLIFF22_ITS_INVALID,
                (
                    f"ITS Module container <its:{el_local} xml:id='{xml_id}'> in '{filename}' "
                    f"contains no <its:{record_local}>; Part 2 §4.8.11 requires at least one."
                ),
                diagnostics={
                    "filename": filename,
                    "module": "its",
                    "element": f"its:{el_local}",
                    "xml_id": xml_id,
                    "expected_child": f"its:{record_local}",
                    "reason": "its_container_empty",
                },
            )
        containers[el_local].append(xml_id)

    for attr_local, value, holder in refs:
        kind = (
            "locQualityIssues" if attr_local == "locQualityIssuesRef" else "provenanceRecords"
        )
        reference = value.removeprefix("#")
        if not reference or reference not in containers[kind]:
            raise _error(
                DiagnosticErrorCode.XLIFF22_ITS_INVALID,
                (
                    f"its:{attr_local}={value!r} on <{holder}> in '{filename}' does not "
                    f"resolve to an <its:{kind} xml:id> of this document."
                ),
                recovery_hint=(
                    f"Reference an existing <its:{kind} xml:id> (bare id or '#id'), or "
                    "remove the reference."
                ),
                diagnostics={
                    "filename": filename,
                    "module": "its",
                    "attribute": f"its:{attr_local}",
                    "holder_element": holder,
                    "declared_value": value,
                    "available_xml_ids": sorted(containers[kind]),
                    "reason": "its_reference_not_found",
                },
            )
    stats["its_standoff_refs"] = len(refs)


def validate_change_tracking_is_extension(
    root: etree._Element, *, filename: str, stats: dict[str, Any]
) -> None:
    """Account for Change Tracking content, which XLIFF 2.2 **removed** from the spec.

    No schema is consulted: 2.2 publishes none for it (Part 2 Appendix D item 09). The content
    is preserved verbatim as extension data and reported, never interpreted.
    """
    count = 0
    legacy = 0
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        ns = namespace_of(el.tag)
        if ns == CHANGE_TRACKING_NS:
            count += 1
        elif ns == CHANGE_TRACKING_LEGACY_NS:
            legacy += 1
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in el.attrib:
            if isinstance(attr, str) and namespace_of(attr) == CHANGE_TRACKING_NS:
                count += 1
    stats["change_tracking_elements"] = count
    stats["change_tracking_legacy_elements"] = legacy
    _ = filename


__all__ = [
    "CHANGE_TRACKING_LEGACY_NS",
    "CHANGE_TRACKING_NS",
    "GENDER_KEYWORDS",
    "INLINE_LOCALS",
    "ITSM_LEGACY_NS",
    "ITSM_NS",
    "ITS_ELEMENT_PARENTS",
    "ITS_NS",
    "LABEL",
    "METADATA_NS",
    "MODULE_NAMESPACES_22",
    "NUMERIC_SELECTOR_RE",
    "OTHER_XLIFF_NAMESPACES",
    "PGS_NS",
    "PGS_PREFIX",
    "PLURAL_KEYWORDS",
    "SELECTOR_KEYWORDS",
    "XLIFF22_CORE_NS",
    "XLIFF22_NS",
    "XLIFF22_VERSION",
    "XML_SPACE_ATTR",
    "XS_LANGUAGE_RE",
    "child_core",
    "children_core",
    "classify_namespace_22",
    "is_change_tracking_namespace",
    "is_its_namespace",
    "is_pgs_namespace",
    "is_xml_nmtoken",
    "iter_core",
    "parse_switch",
    "validate_change_tracking_is_extension",
    "validate_core_namespace_uniformity",
    "validate_its",
    "validate_language_tag",
    "validate_note_refs",
    "validate_pgs",
    "validate_root",
    "validate_root_children",
]
