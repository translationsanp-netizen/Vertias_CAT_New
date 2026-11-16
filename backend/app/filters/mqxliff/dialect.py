"""memoQ MQXLIFF dialect constants and structural helpers.

MQXLIFF is **not** plain OASIS XLIFF 1.2 with a different extension. The verified dialect
facts (see ``docs/mqxliff-memoq-workflow.md`` §0/§1, and the sources recorded there) are:

* the root is ``<xliff version="1.2">`` in the OASIS 1.2 namespace, with the memoQ namespace
  bound to the **literal URI ``MQXliff``** (conventionally ``xmlns:mq="MQXliff"``);
* each ``<file>`` carries ``mq:id``/``mq:projectid`` and memoQ's own tag spelling for the
  language pair (``en-us``/``it-it``);
* a ``<header>`` carries ``<tool tool-id="MQ">`` plus the memoQ payload
  (``mq:export-path``, ``mq:docinformation``, CDATA-embedded ``mq:details`` inside
  ``mq:versioninfos``, ``mq:tagdefinition``, ``mq:externalpreviewinfo``);
* the body contains **one ``<trans-unit>`` per segment** — there is no ``<seg-source>`` and
  no ``<mrk mtype="seg">`` — and the per-segment state lives on the ``<trans-unit>`` itself
  (``mq:status``, ``mq:percent``, ``mq:segmentguid``, ``mq:minorversionstart/end``, …);
* locking is ``translate="no"`` **plus** the presence-as-value ``mq:locked="locked"``;
* ``<trans-unit>`` children also carry memoQ bookkeeping whose nested ``<source>``/``<target>``
  copies are history (``mq:minorversions``/``mq:historical-unit``, ``mq:insertedmatch``).
  Traversal must therefore never descend into a trans-unit to find "the" source or target.

Because those semantics are load-bearing, MQXLIFF is handled by a dedicated filter
(``app.filters.mqxliff``). The generic XLIFF 1.2 filter and the SDLXLIFF filter are untouched:
the generic one treats a whole unit as one segment but understands no memoQ state at all, and
SDLXLIFF's segment identity is Studio's ``mid`` inside ``<mrk mtype="seg">``, which memoQ
never writes.

This module only holds dialect-level primitives (namespace checks, key formulas, traversal,
lock/state attribute accessors). Parsing rules live in ``parser.py``/``segments.py``/
``inline.py``; reconstruction rules live in ``exporter.py``.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.interchange.xliff import XLIFF_NS

# memoQ's extension namespace: a literal, non-URL URI (verified against real exports).
MQ_NS = "MQXliff"

# Structural children of a trans-unit that must live in the OASIS XLIFF 1.2 namespace.
XLIFF_STRUCTURAL_CHILDREN = {"source", "target", "note", "alt-trans", "context-group"}

# Verified ``mq:status`` domain (7 values). ``Rejected`` is reported by third-party tooling
# only, so it is deliberately *not* listed: unknown values are preserved, reported and never
# interpreted (see ``segments.py``).
#   NotStarted / PartiallyEdited / MachineTranslated / PreTranslated /
#   ManuallyConfirmed / Reviewer1Confirmed / Proofread
KNOWN_STATUS_VALUES = (
    "NotStarted",
    "PartiallyEdited",
    "MachineTranslated",
    "PreTranslated",
    "ManuallyConfirmed",
    "Reviewer1Confirmed",
    "Proofread",
)

# Presence-as-value flags observed on trans-units (``mq:locked="locked"``,
# ``mq:segmentproofread="segmentproofread"``). Preserved, never invented.
PRESENCE_FLAG_ATTRIBUTES = ("locked", "segmentproofread")

# ``mq:locked`` values that mean "not locked" if a tool ever writes them explicitly.
_LOCK_FALSE_VALUES = {"", "false", "0", "no", "nolock", "unlocked"}


def localname(tag: Any) -> str:
    """Local part of an lxml tag/attribute QName (``""`` for comments/PIs)."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def namespace_of(tag: Any) -> str:
    """Namespace URI of an lxml QName, or ``""`` when it has none."""
    if isinstance(tag, str) and tag.startswith("{"):
        return tag.split("}", 1)[0][1:]
    return ""


def qname(ns: str, local: str) -> str:
    """Build a Clark-notation QName."""
    return f"{{{ns}}}{local}" if ns else local


def mq_attr(local: str) -> str:
    """Clark-notation QName of an attribute in the memoQ namespace."""
    return qname(MQ_NS, local)


def is_mq_element(el: etree._Element) -> bool:
    return namespace_of(el.tag) == MQ_NS


# memoQ attributes that are *usage* evidence of the dialect on their own (a bare
# ``xmlns:mq`` declaration is not evidence: a generic XLIFF file may carry one).
_MQ_EVIDENCE_ATTRIBUTES = {
    "id",
    "projectid",
    "status",
    "percent",
    "locked",
    "segmentguid",
    "segmentproofread",
    "minorversionstart",
    "minorversionend",
    "docinformation",
    "tagdefinition",
    "export-path",
    "maxlengthchars",
    "firstlabel",
    "lastlabel",
}

# memoQ elements that are *usage* evidence on their own.
_MQ_EVIDENCE_ELEMENTS = {
    "docinformation",
    "versioninfos",
    "minorversioninfo",
    "tagdefinition",
    "tagdefelement",
    "export-path",
    "minorversions",
    "historical-unit",
    "insertedmatch",
    "startingws",
    "endingws",
    "commitinfos",
    "nosplitjoins",
    "originalsource",
    "warnings",
    "errorwarning",
    "externalpreviewinfo",
    "rxt",
}

# Versioned memoQ element names (``mq:warnings40`` etc.): a documented dialect trait, so the
# numeric suffix is accepted as evidence of the same family.
_VERSIONED_MQ_ELEMENTS = ("warnings", "errorwarning")


def mq_evidence(root: etree._Element) -> list[str]:
    """Collect proof that a document really is a memoQ MQXLIFF file.

    Evidence is memoQ **namespace usage** (elements/attributes), never the file extension and
    never a bare ``xmlns:mq`` declaration: memoQ's own "plain XLIFF for other tools" export
    keeps the ``.mqxliff`` extension without writing a single memoQ construct, and a generic
    XLIFF file could declare an unused prefix by accident.
    """
    evidence: list[str] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if namespace_of(el.tag) == MQ_NS:
            name = localname(el.tag)
            if name in _MQ_EVIDENCE_ELEMENTS or name.startswith(_VERSIONED_MQ_ELEMENTS):
                evidence.append(f"element:{name}")
        for key in el.attrib:
            if namespace_of(key) != MQ_NS:
                continue
            name = localname(key)
            if name in _MQ_EVIDENCE_ATTRIBUTES or name.startswith("docinformation"):
                evidence.append(f"attribute:{localname(el.tag)}/@{name}")
        if len(evidence) >= 24:
            break
    # Stable, duplicate-free order for deterministic diagnostics.
    seen: set[str] = set()
    unique: list[str] = []
    for item in evidence:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def mq_namespace_declared(root: etree._Element) -> bool:
    """True when the ``MQXliff`` namespace URI is declared anywhere (weak signal only)."""
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if MQ_NS in {value for value in (el.nsmap or {}).values() if value}:
            return True
    return False


def require_xliff_ns(el: etree._Element, local: str, context: str) -> None:
    """Fail closed unless an element is in the exact OASIS XLIFF 1.2 namespace."""
    expected = qname(XLIFF_NS, local)
    if el.tag != expected:
        actual_ns = namespace_of(el.tag)
        raise CatDomainError(
            DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH,
            (
                f"MQXLIFF element '{local}' in {context} must use the OASIS XLIFF 1.2 "
                f"namespace '{XLIFF_NS}'; found namespace '{actual_ns or '(none)'}'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Structural elements (file/body/group/trans-unit/source/target) must stay in "
                'xmlns="urn:oasis:names:tc:xliff:document:1.2"; memoQ extensions belong in '
                'the memoQ namespace (xmlns:mq="MQXliff") and are preserved verbatim.'
            ),
            diagnostics={
                "context": context,
                "element": local,
                "expected_namespace": XLIFF_NS,
                "actual_namespace": actual_ns or "(none)",
            },
        )


def validate_dialect_root(
    root: etree._Element, filename: str, *, require_mq_evidence: bool = True
) -> str:
    """Validate the MQXLIFF root and return the declared XLIFF version."""
    if localname(root.tag) != "xliff":
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            (
                f"Uploaded '{filename}' has a memoQ bilingual extension but its root element "
                f"is '{localname(root.tag) or '(none)'}', not 'xliff'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            recovery_hint="Export a genuine memoQ MQXLIFF bilingual document and retry.",
            diagnostics={"filename": filename, "root_element": localname(root.tag)},
        )
    root_ns = namespace_of(root.tag)
    if root_ns != XLIFF_NS:
        raise CatDomainError(
            DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH,
            (
                f"Uploaded '{filename}': the MQXLIFF root element must use the OASIS XLIFF "
                f"1.2 namespace '{XLIFF_NS}'; found '{root_ns or '(none)'}'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                'Declare xmlns="urn:oasis:names:tc:xliff:document:1.2" on the root element '
                "(any prefix is accepted)."
            ),
            diagnostics={
                "filename": filename,
                "element": "xliff",
                "expected_namespace": XLIFF_NS,
                "actual_namespace": root_ns or "(none)",
            },
        )

    version = str(root.get("version") or "").strip()
    if version != "1.2":
        raise CatDomainError(
            DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_VERSION,
            (
                f"memoQ MQXLIFF document '{filename}' declares XLIFF version "
                f"'{version or 'unknown'}'; every verified MQXLIFF document is XLIFF 1.2."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint="Re-export the bilingual document from memoQ (XLIFF 1.2 based MQXLIFF).",
            diagnostics={"filename": filename, "xliff_version": version},
        )

    if require_mq_evidence and not mq_evidence(root):
        declared = mq_namespace_declared(root)
        raise CatDomainError(
            DiagnosticErrorCode.MQXLIFF_DIALECT_UNRECOGNIZED,
            (
                f"Uploaded '{filename}' is OASIS XLIFF 1.2 but carries no memoQ "
                f"('{MQ_NS}') namespace usage, so it is not a memoQ MQXLIFF document. It was "
                "not imported as MQXLIFF because memoQ segment state, locking and tag "
                "semantics cannot be assumed from generic XLIFF."
                + (
                    " The file only declares an unused memoQ namespace prefix."
                    if declared
                    else ""
                )
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "This is what memoQ's 'Plain XLIFF for other tools' export looks like: rename "
                "the file to .xlf/.xliff to import it with the generic XLIFF 1.2 filter, or "
                "re-export it from memoQ as a memoQ bilingual (MQXLIFF) document."
            ),
            diagnostics={
                "filename": filename,
                "expected_mq_namespace": MQ_NS,
                "mq_namespace_declared_without_usage": declared,
                "reason": "no_mq_namespace_evidence",
            },
        )
    return version


def iter_files(root: etree._Element) -> list[etree._Element]:
    """All ``<file>`` children of the root, in document order."""
    out: list[etree._Element] = []
    for child in root:
        if not isinstance(child.tag, str):
            continue
        if localname(child.tag) == "file":
            require_xliff_ns(child, "file", "document root")
            out.append(child)
    return out


def _body_containers(file_el: etree._Element) -> list[etree._Element]:
    """``<body>`` elements of a file (direct children; XLIFF allows one, some tools two)."""
    return [
        child
        for child in file_el
        if isinstance(child.tag, str) and localname(child.tag) == "body"
    ]


def iter_trans_units(file_el: etree._Element) -> list[etree._Element]:
    """All real ``<trans-unit>`` elements of a ``<file>``, in document order.

    Traversal deliberately stops at a ``trans-unit`` instead of using ``file.iter()``: memoQ
    writes nested ``<source>``/``<target>`` copies inside ``mq:historical-unit`` and
    ``mq:insertedmatch``, and a nested ``trans-unit`` (if a broken file had one) must not be
    mistaken for a second segment. Only ``group`` children are descended through.
    """
    out: list[etree._Element] = []

    def walk(container: etree._Element) -> None:
        for child in container:
            if not isinstance(child.tag, str):
                continue
            name = localname(child.tag)
            if name == "group":
                require_xliff_ns(child, "group", "trans-unit traversal")
                walk(child)
            elif name == "trans-unit":
                require_xliff_ns(child, "trans-unit", "trans-unit traversal")
                # Traversal stops here, so a *nested* unit would otherwise be silently
                # swallowed as unknown children of its parent. memoQ writes flat units, and a
                # nested unit makes unit identity and reconstruction ambiguous — fail closed.
                if any(
                    isinstance(desc.tag, str) and localname(desc.tag) == "trans-unit"
                    for desc in child.iterdescendants()
                ):
                    raise CatDomainError(
                        DiagnosticErrorCode.MQXLIFF_UNSUPPORTED_STRUCTURE,
                        (
                            "memoQ file contains a <trans-unit> nested inside another "
                            "<trans-unit>. memoQ writes flat units; a nested unit makes segment "
                            "identity and reconstruction ambiguous."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={"unit_id": str(child.get("id") or "")},
                    )
                out.append(child)
            elif namespace_of(child.tag) == MQ_NS:
                # memoQ body-level payload is preserved, never interpreted as a unit.
                continue
            else:
                require_xliff_ns(child, name, "body of a memoQ file")

    for body in _body_containers(file_el):
        walk(body)
    return out


def nested_trans_unit_parent(tu: etree._Element) -> etree._Element | None:
    """Return the nearest ``trans-unit`` ancestor (``None`` when the unit is top level)."""
    cur = tu.getparent()
    while cur is not None:
        if localname(cur.tag) == "trans-unit":
            return cur
        cur = cur.getparent()
    return None


def file_key(file_el: etree._Element, index: int, seen: set[str]) -> str:
    """Deterministic per-file key shared by import and export (duplicates suffixed)."""
    base = (
        str(file_el.get("original") or file_el.get("id") or "").strip()
        or str(file_el.get(mq_attr("id")) or "").strip()
        or f"file-{index}"
    )
    key = base
    suffix = 2
    while key in seen:
        key = f"{base}#{suffix}"
        suffix += 1
    seen.add(key)
    return key


def unit_key(part: str, tu: etree._Element, index: int) -> str:
    """Stable trans-unit key: file + document-order index + memoQ unit id.

    ``mq:segmentguid`` is deliberately *not* part of the key: it is verified not to be
    stable across re-exports of the same document.
    """
    uid = str(tu.get("id") or "").strip()
    return f"{part}#tu-{index}:{uid}" if uid else f"{part}#tu-{index}"


def segment_key(unit_key_value: str, ordinal: int) -> str:
    """Stable segment key for the (single) segment of a memoQ trans-unit."""
    return f"{unit_key_value}#seg-{ordinal}"


def effective_translate(el: etree._Element) -> bool:
    """Honour ``translate="no"`` on the element, ancestor groups, or the file."""
    cur: etree._Element | None = el
    while cur is not None:
        attr = cur.get("translate")
        if attr is not None and str(attr).strip().lower() == "no":
            return False
        cur = cur.getparent()
    return True


def mq_locked(el: etree._Element) -> bool:
    """True when ``mq:locked`` marks the unit locked (presence-as-value ``"locked"``).

    memoQ writes ``mq:locked="locked"`` together with ``translate="no"``. Any value that is
    not an explicit "not locked" value counts as locked: an unknown value must fail towards
    *protected*, never towards silently rewriting a locked segment.
    """
    value = el.get(mq_attr("locked"))
    if value is None:
        return False
    return str(value).strip().lower() not in _LOCK_FALSE_VALUES


def segment_proofread(el: etree._Element) -> bool:
    """True when ``mq:segmentproofread="segmentproofread"`` is present on the unit."""
    value = el.get(mq_attr("segmentproofread"))
    if value is None:
        return False
    return str(value).strip().lower() not in _LOCK_FALSE_VALUES


def find_child(parent: etree._Element, local: str) -> etree._Element | None:
    """First XLIFF-namespaced child with the given local name."""
    for child in parent:
        if isinstance(child.tag, str) and child.tag == qname(XLIFF_NS, local):
            return child
    return None


def find_children(parent: etree._Element, local: str) -> list[etree._Element]:
    return [
        child
        for child in parent
        if isinstance(child.tag, str) and child.tag == qname(XLIFF_NS, local)
    ]


def find_mq_child(parent: etree._Element, local: str) -> etree._Element | None:
    """First memoQ-namespaced child with the given local name."""
    for child in parent:
        if isinstance(child.tag, str) and child.tag == qname(MQ_NS, local):
            return child
    return None


def local_children(parent: etree._Element, local: str) -> list[etree._Element]:
    """Children whose *local* name matches, regardless of namespace (memoQ redeclarations).

    memoQ redundantly re-declares ``xmlns="MQXliff"`` on some containers, which is why
    prefix- and namespace-based lookups alone are not enough for extension payload.
    """
    return [
        child
        for child in parent
        if isinstance(child.tag, str) and localname(child.tag) == local
    ]


def attribute_snapshot(el: etree._Element) -> dict[str, str]:
    """All attributes as ``{qname: value}`` (Clark notation for namespaced attributes)."""
    return {str(k): str(v) for k, v in el.attrib.items()}


def mq_inventory(root: etree._Element) -> dict[str, int]:
    """Counts of memoQ-namespaced elements and attributes (must never decrease on export)."""
    counts = {"elements": 0, "attributes": 0, "files": 0, "trans_units": 0}
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if namespace_of(el.tag) == MQ_NS:
            counts["elements"] += 1
        counts["attributes"] += sum(
            1 for key in el.attrib if namespace_of(key) == MQ_NS
        )
    for file_el in iter_files(root):
        counts["files"] += 1
        counts["trans_units"] += len(iter_trans_units(file_el))
    return counts


__all__ = [
    "KNOWN_STATUS_VALUES",
    "MQ_NS",
    "PRESENCE_FLAG_ATTRIBUTES",
    "XLIFF_STRUCTURAL_CHILDREN",
    "attribute_snapshot",
    "effective_translate",
    "file_key",
    "find_child",
    "find_children",
    "find_mq_child",
    "iter_files",
    "iter_trans_units",
    "local_children",
    "localname",
    "mq_attr",
    "mq_evidence",
    "mq_inventory",
    "mq_locked",
    "mq_namespace_declared",
    "namespace_of",
    "nested_trans_unit_parent",
    "qname",
    "require_xliff_ns",
    "segment_key",
    "segment_proofread",
    "unit_key",
    "validate_dialect_root",
]
