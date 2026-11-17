"""Phrase/Memsource MXLIFF dialect constants, evidence collection and traversal helpers.

MXLIFF is **not** plain OASIS XLIFF 1.2 with a different file extension. The verified dialect
facts (see ``docs/mxliff-phrase-workflow.md`` §0 for the evidence record) are:

* the root is ``<xliff version="1.2">`` in the OASIS 1.2 namespace, with the Phrase namespace
  ``http://www.memsource.com/mxlf/2.0`` bound to the prefix ``m`` and the converter/job level
  carried in ``m:version`` / ``m:level``;
* a ``<file>`` keeps ``original``/``source-language``/``target-language`` and adds
  ``m:task-id``, ``m:project-uid``, ``m:job-uid``, ``m:file-format``, ``m:begin-group-id`` /
  ``m:end-group-id``;
* the body nests ``<group>`` elements (``m:para-id``) down to ``<trans-unit>`` elements; Phrase
  already segmented the text, so there is no ``<seg-source>`` and no ``<mrk mtype="seg">``;
* per-segment state lives on the ``<trans-unit>`` itself (``m:confirmed``, ``m:locked``,
  ``m:score``, ``m:trans-origin``, ``m:created-at`` …);
* **inline marks are plain-text tokens inside ``<source>``/``<target>``** (``{1}``,
  ``{2>translatable<2}``, ``{i>…<i}``) whose content lives in ``m:tunit-metadata`` /
  ``m:tunit-target-metadata`` — Phrase does not write ``<g>``/``<x>``/``<bpt>``/``<ept>``;
* the public ``trans-unit/@id`` is ``<task-uid>:<segment-index>`` and its **prefix changes on every
  export of the same document** (verified against two public exports of one file), so it is not
  used as identity — identity is the file key plus document order;
* ``m:version`` increments with each converter release, so unknown ``m:*`` elements and attributes
  must be tolerated and preserved rather than rejected.

Parsing rules live in ``parser.py`` / ``segments.py`` / ``inline.py``; reconstruction rules live in
``exporter.py``. This module only holds dialect-level primitives.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.interchange.xliff import XLIFF_NS

# Phrase/Memsource extension namespace (verified against the Phrase reference and genuine files).
MX_NS = "http://www.memsource.com/mxlf/2.0"

# Structural children of a trans-unit that must live in the OASIS XLIFF 1.2 namespace.
XLIFF_STRUCTURAL_CHILDREN = {"source", "target", "alt-trans", "note", "context-group"}

# memoQ's extension namespace, used only to explain a renamed memoQ file.
MQ_NS = "MQXliff"

# `m:*` elements that on their own prove Phrase namespace *usage* (never a bare declaration).
_MX_EVIDENCE_ELEMENTS = {
    "mark",
    "tunit-metadata",
    "tunit-target-metadata",
    "latest-trans-props",
    "trans-prop",
    "editing-stats",
    "editing-time",
    "thinking-time",
    "in-ctx-preview-skel",
    "in-ctx-preview-metadata",
    "open-mark-content",
    "close-mark-content",
    "prop",
    "target-order",
    "annotations",
    "annotation",
    "comment",
    "metadata",
    "metadata-schema",
    "fields",
    "field",
    "users",
    "user",
    "extra",
    "trans-attributes",
    "value",
    "name",
}

# `m:*` attributes that on their own prove Phrase namespace usage.
_MX_EVIDENCE_ATTRIBUTES = {
    "version",
    "level",
    "task-id",
    "project-uid",
    "job-uid",
    "file-format",
    "para-id",
    "begin-group-id",
    "end-group-id",
    "transmem-ignore-tag-metadata",
    "confirmed",
    "locked",
    "locked-by",
    "locked-by-detail",
    "score",
    "gross-score",
    "trans-origin",
    "trans-origin-detail",
    "created-at",
    "created-by",
    "modified-at",
    "modified-by",
    "level-edited",
    "repetition-exception",
    "mt-id",
    "tm-id",
    "id",
    "category",
    "origin",
    "type",
    "content",
    "trans-attributes",
    "rid",
}

# Document elements of a trans-unit that this filter models (everything else is preserved).
KNOWN_UNIT_MX_CHILDREN = (
    "tunit-metadata",
    "tunit-target-metadata",
    "latest-trans-props",
    "editing-stats",
    "annotations",
    "comment",
    "metadata",
)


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


def mx_attr(local: str) -> str:
    """Clark-notation QName of an attribute in the Phrase namespace."""
    return qname(MX_NS, local)


def is_mx_element(el: etree._Element) -> bool:
    return namespace_of(el.tag) == MX_NS


def mx_evidence(root: etree._Element) -> list[str]:
    """Collect proof that a document really is a Phrase MXLIFF file.

    Evidence is Phrase **namespace usage** (the ``m:*`` attributes/elements Phrase writes), never
    the file extension and never a bare ``xmlns:m`` declaration: a generic XLIFF 1.2 file may carry
    an unused prefix by accident, and recognising it as MXLIFF would invent confirmation/lock
    semantics that the document does not have.
    """
    evidence: list[str] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if namespace_of(el.tag) == MX_NS:
            name = localname(el.tag)
            if name in _MX_EVIDENCE_ELEMENTS:
                evidence.append(f"element:{name}")
        for key in el.attrib:
            if namespace_of(key) != MX_NS:
                continue
            name = localname(key)
            if name in _MX_EVIDENCE_ATTRIBUTES:
                evidence.append(f"attribute:{localname(el.tag)}/@{name}")
        if len(evidence) >= 24:
            break
    seen: set[str] = set()
    unique: list[str] = []
    for item in evidence:
        if item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def mx_namespace_declared(root: etree._Element) -> bool:
    """True when the Phrase namespace URI is declared anywhere (weak signal only)."""
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if MX_NS in {value for value in (el.nsmap or {}).values() if value}:
            return True
    return False


def mq_evidence_present(root: etree._Element) -> bool:
    """True when the document carries memoQ ``MQXliff`` namespace usage (renamed memoQ file)."""
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if namespace_of(el.tag) == MQ_NS:
            return True
        if any(namespace_of(key) == MQ_NS for key in el.attrib):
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
                f"MXLIFF element '{local}' in {context} must use the OASIS XLIFF 1.2 "
                f"namespace '{XLIFF_NS}'; found namespace '{actual_ns or '(none)'}'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Structural elements (file/body/group/trans-unit/source/target) must stay in "
                'xmlns="urn:oasis:names:tc:xliff:document:1.2"; Phrase extensions belong in '
                f'the Phrase namespace (xmlns:m="{MX_NS}") and are preserved verbatim.'
            ),
            diagnostics={
                "context": context,
                "element": local,
                "expected_namespace": XLIFF_NS,
                "actual_namespace": actual_ns or "(none)",
            },
        )


def validate_dialect_root(
    root: etree._Element, filename: str, *, require_mx_evidence: bool = True
) -> str:
    """Validate the MXLIFF root and return the declared XLIFF version."""
    if localname(root.tag) != "xliff":
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            (
                f"Uploaded '{filename}' has an MXLIFF extension but its root element is "
                f"'{localname(root.tag) or '(none)'}', not 'xliff'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            recovery_hint="Export a genuine Phrase/Memsource MXLIFF bilingual file and retry.",
            diagnostics={"filename": filename, "root_element": localname(root.tag)},
        )
    root_ns = namespace_of(root.tag)
    if root_ns != XLIFF_NS:
        raise CatDomainError(
            DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH,
            (
                f"Uploaded '{filename}': the MXLIFF root element must use the OASIS XLIFF 1.2 "
                f"namespace '{XLIFF_NS}'; found '{root_ns or '(none)'}'."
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
            DiagnosticErrorCode.MXLIFF_UNSUPPORTED_VERSION,
            (
                f"MXLIFF document '{filename}' declares XLIFF version "
                f"'{version or '(none)'}'. Phrase/Memsource MXLIFF is an XLIFF 1.2 dialect; "
                "XLIFF 2.0 has its own filter and namespace."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Export the job as bilingual MXLIFF from Phrase TMS (XLIFF 1.2 based) rather "
                "than as an XLIFF 2.0 document."
            ),
            diagnostics={"filename": filename, "xliff_version": version},
        )

    if require_mx_evidence and not mx_evidence(root):
        declared = mx_namespace_declared(root)
        if mq_evidence_present(root):
            raise CatDomainError(
                DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED,
                (
                    f"Uploaded '{filename}' is a memoQ MQXLIFF document ('{MQ_NS}' namespace "
                    "usage), not a Phrase/Memsource MXLIFF file. It was not imported as MXLIFF "
                    "because memoQ segment state and tag semantics differ."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                recovery_hint=(
                    "Rename the file to '.mqxliff' to import it with the memoQ MQXLIFF filter."
                ),
                diagnostics={
                    "filename": filename,
                    "reason": "memoq_dialect_detected",
                    "memoq_namespace": MQ_NS,
                },
            )
        raise CatDomainError(
            DiagnosticErrorCode.MXLIFF_DIALECT_UNRECOGNIZED,
            (
                f"Uploaded '{filename}' is OASIS XLIFF 1.2 but carries no Phrase "
                f"('{MX_NS}') namespace usage, so it is not a Phrase/Memsource MXLIFF "
                "document. It was not imported as MXLIFF because confirmation, lock and "
                "tag semantics cannot be assumed from generic XLIFF."
                + (
                    " The file only declares an unused Phrase namespace prefix."
                    if declared
                    else ""
                )
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Rename the file to .xlf/.xliff to import it with the generic XLIFF 1.2 "
                "filter, or download a genuine bilingual MXLIFF from the Phrase job."
            ),
            diagnostics={
                "filename": filename,
                "expected_mx_namespace": MX_NS,
                "mx_namespace_declared_without_usage": declared,
                "reason": "no_mx_namespace_evidence",
            },
        )
    return version


def container_text(
    el: etree._Element, *, unit_id: str, part: str, role: str
) -> str:
    """Plain text of a ``<source>``/``<target>`` container, rejecting nested inline elements.

    Phrase never writes XLIFF inline elements in MXLIFF (marks are text tokens). A container with
    element children is therefore not a Phrase construct; taking ``itertext()`` would silently
    flatten real markup, so it fails closed instead.
    """
    children = [child for child in el if isinstance(child.tag, str)]
    if children:
        raise CatDomainError(
            DiagnosticErrorCode.MXLIFF_UNSUPPORTED_INLINE,
            (
                f"MXLIFF <{role}> of trans-unit '{unit_id}' in '{part}' contains XML child "
                f"element(s) ({', '.join(sorted({localname(c.tag) for c in children})[:5])}). "
                "Phrase encodes inline marks as text tokens ({n} / {n>…<n}) and does not write "
                "XLIFF inline elements; importing this structure would silently flatten vendor "
                "markup."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Re-download the bilingual MXLIFF from the Phrase job; if the file was produced "
                "by another tool, import it as XLIFF 1.2 instead."
            ),
            diagnostics={
                "part_name": part,
                "unit_id": unit_id,
                "role": role,
                "child_elements": sorted({localname(c.tag) for c in children})[:10],
            },
        )
    return el.text or ""


def iter_files(root: etree._Element) -> list[etree._Element]:
    """All ``<file>`` children of the root, in document order (``<m:extra>`` excluded)."""
    out: list[etree._Element] = []
    for child in root:
        if not isinstance(child.tag, str):
            continue
        if localname(child.tag) == "file":
            require_xliff_ns(child, "file", "document root")
            out.append(child)
    return out


def iter_trans_units(file_el: etree._Element, *, max_group_depth: int = 32) -> list[etree._Element]:
    """All real ``<trans-unit>`` elements of a ``<file>``, in document order.

    Traversal descends through ``<group>`` only and stops at a ``trans-unit``: a nested unit would
    make segment identity and reconstruction ambiguous, so it is rejected instead of being
    swallowed as unknown children.
    """
    out: list[etree._Element] = []

    def walk(container: etree._Element, depth: int) -> None:
        for child in container:
            if not isinstance(child.tag, str):
                continue
            name = localname(child.tag)
            if name == "group":
                require_xliff_ns(child, "group", "trans-unit traversal")
                if depth + 1 > max_group_depth:
                    raise CatDomainError(
                        DiagnosticErrorCode.MXLIFF_LIMIT_EXCEEDED,
                        (
                            f"MXLIFF <group> nesting exceeds the configured limit of "
                            f"{max_group_depth} levels."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={
                            "max_mxliff_group_depth": max_group_depth,
                            "depth": depth + 1,
                        },
                    )
                walk(child, depth + 1)
            elif name == "trans-unit":
                require_xliff_ns(child, "trans-unit", "trans-unit traversal")
                if any(
                    isinstance(desc.tag, str) and localname(desc.tag) == "trans-unit"
                    for desc in child.iterdescendants()
                ):
                    raise CatDomainError(
                        DiagnosticErrorCode.MXLIFF_UNSUPPORTED_STRUCTURE,
                        (
                            "MXLIFF file contains a <trans-unit> nested inside another "
                            "<trans-unit>. Phrase writes flat units; a nested unit makes "
                            "segment identity and reconstruction ambiguous."
                        ),
                        stage=ProcessingStage.INTERCHANGE_PARSE,
                        http_status=400,
                        diagnostics={"unit_id": str(child.get("id") or "")},
                    )
                out.append(child)
            elif namespace_of(child.tag) == MX_NS:
                # Phrase body-level payload (group preview metadata, props) is preserved.
                continue
            else:
                require_xliff_ns(child, name, "body of a Phrase file")

    for child in file_el:
        if not isinstance(child.tag, str):
            continue
        if localname(child.tag) != "body":
            continue
        require_xliff_ns(child, "body", "file")
        walk(child, 0)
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
        or str(file_el.get(mx_attr("task-id")) or "").strip()
        or f"file-{index}"
    )
    key = base
    suffix = 2
    while key in seen:
        key = f"{base}#{suffix}"
        suffix += 1
    seen.add(key)
    return key


def unit_key(part: str, index: int) -> str:
    """Stable trans-unit key: file + document-order index.

    The vendor ``@id`` is deliberately *not* part of the key: its prefix is the per-download task
    uid, which is verified to change between two exports of the same document (see
    ``docs/mxliff-phrase-workflow.md`` §0.2 item 10).
    """
    return f"{part}#tu-{index}"


def segment_key(unit_key_value: str, ordinal: int) -> str:
    """Stable segment key for the (single) segment of a Phrase trans-unit."""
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


# `m:locked` values that explicitly mean "not locked". Anything else fails towards *protected*.
_LOCK_FALSE_VALUES = {"false", "0", "no", ""}
_LOCK_TRUE_VALUES = {"true", "1", "yes"}


def mx_locked(el: etree._Element) -> bool:
    """True when ``m:locked`` marks the unit locked.

    The verified domain is ``true``/``false``; an unknown value must fail towards *protected*
    rather than towards silently rewriting a locked segment.
    """
    value = el.get(mx_attr("locked"))
    if value is None:
        return False
    return str(value).strip().lower() not in _LOCK_FALSE_VALUES


def mx_locked_value_known(el: etree._Element) -> bool:
    """True when ``m:locked`` is absent or one of the verified values."""
    value = el.get(mx_attr("locked"))
    if value is None:
        return True
    cleaned = str(value).strip().lower()
    return cleaned in _LOCK_FALSE_VALUES or cleaned in _LOCK_TRUE_VALUES


def file_workflow_level(file_el: etree._Element, root: etree._Element) -> int | None:
    """Workflow level declared by the file or the document root (``m:level``)."""
    for el in (file_el, root):
        raw = el.get(mx_attr("level"))
        if raw is None:
            continue
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            continue
        if value >= 1:
            return value
    return None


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


def local_children(parent: etree._Element, local: str) -> list[etree._Element]:
    """Children whose *local* name matches, regardless of namespace.

    Phrase writes ``<in-ctx-preview-skel>`` both prefixed (``m:``) and unprefixed, so a
    prefix-only lookup would miss half the real exports.
    """
    return [
        child
        for child in parent
        if isinstance(child.tag, str) and localname(child.tag) == local
    ]


def attribute_snapshot(el: etree._Element) -> dict[str, str]:
    """All attributes as ``{qname: value}`` (Clark notation for namespaced attributes)."""
    return {str(k): str(v) for k, v in el.attrib.items()}


def mx_inventory(root: etree._Element) -> dict[str, int]:
    """Counts of Phrase-namespaced elements and attributes (must never decrease on export)."""
    counts = {"elements": 0, "attributes": 0, "files": 0, "trans_units": 0}
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if namespace_of(el.tag) == MX_NS:
            counts["elements"] += 1
        counts["attributes"] += sum(1 for key in el.attrib if namespace_of(key) == MX_NS)
    for file_el in iter_files(root):
        counts["files"] += 1
        counts["trans_units"] += len(iter_trans_units(file_el))
    return counts


__all__ = [
    "KNOWN_UNIT_MX_CHILDREN",
    "MQ_NS",
    "MX_NS",
    "XLIFF_STRUCTURAL_CHILDREN",
    "attribute_snapshot",
    "container_text",
    "effective_translate",
    "file_key",
    "file_workflow_level",
    "find_child",
    "find_children",
    "is_mx_element",
    "iter_files",
    "iter_trans_units",
    "local_children",
    "localname",
    "mq_evidence_present",
    "mx_attr",
    "mx_evidence",
    "mx_inventory",
    "mx_locked",
    "mx_locked_value_known",
    "mx_namespace_declared",
    "namespace_of",
    "nested_trans_unit_parent",
    "qname",
    "require_xliff_ns",
    "segment_key",
    "unit_key",
    "validate_dialect_root",
]
