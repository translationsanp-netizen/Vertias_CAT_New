"""Wordfast TXLF dialect constants, evidence detection and traversal helpers.

TXLF is **not** plain OASIS XLIFF 1.2 with a different file extension. The verified dialect
facts (see ``docs/txlf-wordfast-workflow.md`` §0 for the evidence record) are:

* the root is ``<xliff version="1.2">`` in the OASIS XLIFF 1.2 namespace plus the **gs4tr
  extension namespace** ``http://www.gs4tr.org/schema/xliff-ext`` (Wordfast's TXLF is XLIFF 1.2
  with the gs4tr extension; the namespace is inherited from GlobalSight, which Wordfast acquired);
* a ``<file>`` keeps ``original``/``source-language``/``target-language``/``datatype`` and adds
  ``gs4tr:uuid``, ``gs4tr:wordcount``, ``gs4tr:total-segment-count``,
  ``gs4tr:translated-segment-count``, ``gs4tr:target-eol``, ``gs4tr:target-encoding``,
  ``gs4tr:md5checksum``, ``gs4tr:simplifier``, ``gs4tr:system-attributes``,
  ``gs4tr:xliff-module-version`` and (Wordfast Pro) ``gs4tr:filter-configuration``/
  ``gs4tr:editor-options``;
* ``<header>`` carries the original skeleton as CDATA/escaped XML in ``<skl><internal-file>``
  plus optional ``<phase-group>`` and ``<tool>`` blocks;
* ``<body>`` nests ``<group>`` elements (``restype="x-page"`` / ``"x-paragraph"``,
  ``gs4tr:segmented="true"``) down to ``<trans-unit id="…">``; Wordfast Pro has already
  segmented the text, so a ``<seg-source>`` with ``<mrk mtype="seg" mid="…">`` appears only in
  files produced by converters that keep sentence segments;
* per-unit state lives in the OASIS attributes ``state`` / ``state-qualifier`` plus the gs4tr
  attributes ``gs4tr:locked``, ``gs4tr:editStatus``, ``gs4tr:score``/``gs4tr:repscore`` and the
  provenance payload ``gs4tr:seginfo``;
* units that must not be touched are marked either ``translate="no"`` (OASIS) or
  ``gs4tr:locked="true"``;
* a ``<ws xmlns="http://www.gs4tr.org/schema/xliff-ext" pos="after"/>`` element may follow a
  ``<target>`` to record whitespace that belongs to the segment but is not part of its text.

Detection is **evidence based**: a bare ``xmlns:gs4tr`` declaration is never enough (an XLIFF
authoring tool may declare the namespace without using it), so :func:`txlf_evidence` requires
actual gs4tr *usage*.

Parsing rules live in ``parser.py`` / ``segments.py`` / ``inline.py`` / ``signature.py``;
reconstruction rules live in ``exporter.py``. This module only holds dialect-level primitives.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.interchange.xliff import XLIFF_NS

# gs4tr extension namespace carried by every TXLF document (verified in genuine files and in
# Wordfast/GlobalSight documentation of the XLIFF extension).
TXLF_NS = "http://www.gs4tr.org/schema/xliff-ext"

# Namespaces of sibling XLIFF dialects, used only to explain a cross-dialect mix-up precisely.
MQ_NS = "MQXliff"
MX_NS = "http://www.memsource.com/mxlf/2.0"

# Structural children of a trans-unit that live in the OASIS XLIFF 1.2 namespace.
XLIFF_UNIT_CHILDREN = {"source", "seg-source", "target", "note", "alt-trans", "context-group"}

# gs4tr-namespace children of a trans-unit that are preserved verbatim (never interpreted).
GS4TR_UNIT_CHILDREN = {"ws"}

# gs4tr attributes on a trans-unit that carry state/provenance. Read for the inventory and the
# import decision, preserved verbatim, never invented.
UNIT_STATE_ATTRIBUTES = (
    "locked",
    "editStatus",
    "wordcount",
    "seginfo",
    "engine",
    "score",
    "repscore",
    "level",
)

# gs4tr attributes on a <file> element: the project/job metadata Wordfast writes.
FILE_STATE_ATTRIBUTES = (
    "uuid",
    "wordcount",
    "total-segment-count",
    "translated-segment-count",
    "target-eol",
    "target-encoding",
    "md5checksum",
    "simplifier",
    "system-attributes",
    "xliff-module-version",
    "filter-configuration",
    "editor-options",
    "locked",
)

# gs4tr *attributes* whose presence on an element proves the extension is actually used.
_EVIDENCE_ATTRIBUTES = frozenset(
    {
        "uuid",
        "wordcount",
        "total-segment-count",
        "translated-segment-count",
        "target-eol",
        "target-encoding",
        "md5checksum",
        "simplifier",
        "system-attributes",
        "xliff-module-version",
        "filter-configuration",
        "editor-options",
        "segmented",
        "locked",
        "editStatus",
        "seginfo",
        "score",
        "repscore",
        "engine",
    }
)


def localname(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def namespace_of(tag: Any) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def qname(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}"


def gs_attr(local: str) -> str:
    """Qualified attribute name for a gs4tr attribute (lxml form)."""
    return f"{{{TXLF_NS}}}{local}"


def is_gs_element(el: etree._Element) -> bool:
    return namespace_of(el.tag) == TXLF_NS


def attribute_snapshot(el: etree._Element) -> dict[str, str]:
    """Attributes of an element exactly as parsed, keyed by their source-resolved name."""
    out: dict[str, str] = {}
    for key, value in el.attrib.items():
        if isinstance(key, str) and key.startswith("{"):
            ns, local = key[1:].split("}", 1)
            out[f"{ns}:{local}"] = value
        else:
            out[str(key)] = value
    return out


def txlf_evidence(root: etree._Element) -> list[str]:
    """Evidence that this XLIFF 1.2 document is a TXLF (gs4tr) document.

    A namespace *declaration* alone is not evidence: the namespace may be declared by an
    authoring tool that never uses it. Each returned string is a concrete usage site.
    """
    evidence: list[str] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if is_gs_element(el):
            evidence.append(f"element {{{TXLF_NS}}}{localname(el.tag)}")
        for key in el.attrib:
            if not isinstance(key, str) or not key.startswith("{"):
                continue
            ns, local = key[1:].split("}", 1)
            if ns == TXLF_NS and local in _EVIDENCE_ATTRIBUTES:
                evidence.append(f"attribute {local} on <{localname(el.tag)}>")
        if len(evidence) >= 12:
            break
    return evidence


def txlf_namespace_declared(root: etree._Element) -> bool:
    declared = root.nsmap.get("gs4tr")
    if declared == TXLF_NS:
        return True
    return TXLF_NS in root.nsmap.values()


def require_xliff_ns(el: etree._Element, local: str, context: str) -> None:
    """Fail closed when a structural element is not in the OASIS XLIFF 1.2 namespace."""
    if namespace_of(el.tag) != XLIFF_NS or localname(el.tag) != local:
        raise CatDomainError(
            DiagnosticErrorCode.TXLF_UNSUPPORTED_STRUCTURE,
            (
                f"TXLF {context} element <{localname(el.tag) or '(none)'}> is not the required "
                f"OASIS XLIFF 1.2 <{local}> element."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            diagnostics={
                "expected_local_name": local,
                "expected_namespace": XLIFF_NS,
                "actual_local_name": localname(el.tag),
                "actual_namespace": namespace_of(el.tag) or "(none)",
            },
        )


def validate_dialect_root(root: etree._Element, filename: str) -> list[str]:
    """Validate the TXLF root and return the gs4tr usage evidence.

    Fails closed on: a non-``xliff`` root, a root outside the OASIS XLIFF 1.2 namespace, an
    XLIFF version other than 1.2, and an XLIFF 1.2 document that carries **no** gs4tr usage
    (a plain XLIFF renamed ``.txlf`` — never silently imported with the TXLF filter).
    """
    if localname(root.tag) != "xliff":
        raise CatDomainError(
            DiagnosticErrorCode.TXLF_MALFORMED,
            (
                f"Uploaded '{filename}' has a TXLF extension but its root element is "
                f"'{localname(root.tag) or '(none)'}', not 'xliff'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint="Export a genuine Wordfast TXLF file and upload it again.",
            diagnostics={"filename": filename, "root_element": localname(root.tag)},
        )
    root_ns = namespace_of(root.tag)
    if root_ns != XLIFF_NS:
        raise CatDomainError(
            DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED,
            (
                f"Uploaded '{filename}': a Wordfast TXLF document is an OASIS XLIFF 1.2 "
                f"document (namespace '{XLIFF_NS}'); found '{root_ns or '(none)'}'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                'Declare xmlns="urn:oasis:names:tc:xliff:document:1.2" on the root element of '
                "a genuine TXLF export."
            ),
            diagnostics={
                "filename": filename,
                "expected_namespace": XLIFF_NS,
                "actual_namespace": root_ns or "(none)",
                "reason": "root_namespace_missing_or_wrong",
            },
        )
    version = str(root.get("version") or "").strip()
    if version != "1.2":
        raise CatDomainError(
            DiagnosticErrorCode.TXLF_UNSUPPORTED_VERSION,
            (
                f"Wordfast TXLF documents are XLIFF version 1.2; this document declares "
                f"version '{version or 'unknown'}'. XLIFF 2.x is a different document model "
                "and is never read by the TXLF filter."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint="Re-export the job as TXLF from Wordfast Pro and upload that file.",
            diagnostics={"filename": filename, "xliff_version": version},
        )
    evidence = txlf_evidence(root)
    if not evidence:
        # Distinguish the three realistic mix-ups instead of a generic "not TXLF".
        for ns, code, hint in (
            (MQ_NS, "memoQ MQXLIFF", "Rename the file to '.mqxliff' and import it again."),
            (
                MX_NS,
                "Phrase/Memsource MXLIFF",
                "Rename the file to '.mxliff' and import it again.",
            ),
        ):
            if ns in root.nsmap.values() or any(
                namespace_of(el.tag) == ns for el in root.iter() if isinstance(el.tag, str)
            ):
                raise CatDomainError(
                    DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED,
                    (
                        f"Uploaded '{filename}' is {code}, not Wordfast TXLF: it carries the "
                        f"'{ns}' namespace and no gs4tr ('{TXLF_NS}') usage. It was not "
                        "imported with the TXLF filter because the dialects have different "
                        "segment state and inline-tag models."
                    ),
                    stage=ProcessingStage.INTERCHANGE_PARSE,
                    http_status=400,
                    recovery_hint=hint,
                    diagnostics={
                        "filename": filename,
                        "expected_format": "txlf",
                        "reason": "sibling_vendor_dialect_detected",
                    },
                )
        raise CatDomainError(
            DiagnosticErrorCode.TXLF_DIALECT_UNRECOGNIZED,
            (
                f"Uploaded '{filename}' is a plain OASIS XLIFF 1.2 document, not a Wordfast "
                f"TXLF file: it uses no gs4tr ('{TXLF_NS}') elements or attributes. A TXLF "
                "filter that accepted it would silently drop Wordfast's segment state, so the "
                "document is refused rather than guessed at."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Import a plain XLIFF 1.2 file with the generic XLIFF filter (rename it to "
                "'.xlf' or '.xliff'), and upload a genuine Wordfast TXLF export as '.txlf'."
            ),
            diagnostics={
                "filename": filename,
                "expected_format": "txlf",
                "reason": "no_gs4tr_usage",
                "gs4tr_namespace_declared": txlf_namespace_declared(root),
            },
        )
    return evidence


def iter_files(root: etree._Element) -> list[etree._Element]:
    return [
        el
        for el in root
        if isinstance(el.tag, str) and localname(el.tag) == "file" and namespace_of(el.tag) == XLIFF_NS
    ]


def file_body(file_el: etree._Element) -> etree._Element | None:
    for child in file_el:
        if (
            isinstance(child.tag, str)
            and localname(child.tag) == "body"
            and namespace_of(child.tag) == XLIFF_NS
        ):
            return child
    return None


def iter_trans_units(file_el: etree._Element) -> list[etree._Element]:
    """Every ``<trans-unit>`` in document order, descending through ``<group>`` elements."""
    out: list[etree._Element] = []

    def _walk(node: etree._Element) -> None:
        for child in node:
            if not isinstance(child.tag, str) or namespace_of(child.tag) != XLIFF_NS:
                continue
            name = localname(child.tag)
            if name == "trans-unit":
                out.append(child)
            elif name == "group":
                _walk(child)

    body = file_body(file_el)
    if body is not None:
        _walk(body)
    return out


def group_depth(file_el: etree._Element) -> int:
    """Deepest ``<group>`` nesting below a ``<file>`` element."""
    def _depth(node: etree._Element) -> int:
        deepest = 0
        for child in node:
            if (
                isinstance(child.tag, str)
                and namespace_of(child.tag) == XLIFF_NS
                and localname(child.tag) == "group"
            ):
                deepest = max(deepest, 1 + _depth(child))
        return deepest

    body = file_body(file_el)
    return _depth(body) if body is not None else 0


def nested_trans_unit_parent(tu: etree._Element) -> etree._Element | None:
    """Return the nearest ``<trans-unit>`` ancestor (a nested unit is invalid XLIFF)."""
    parent = tu.getparent()
    while parent is not None:
        if namespace_of(parent.tag) == XLIFF_NS and localname(parent.tag) == "trans-unit":
            return parent
        parent = parent.getparent()
    return None


def file_key(file_el: etree._Element, index: int, seen: set[str]) -> str:
    """Stable per-file key: ``original`` (Wordfast always writes it), else ``id``, else index."""
    raw = file_el.get("original") or file_el.get("id") or ""
    base = raw.strip() or f"file[{index}]"
    key = base
    suffix = 2
    while key in seen:
        key = f"{base}#{suffix}"
        suffix += 1
    seen.add(key)
    return key


def unit_key(part: str, tu: etree._Element, index: int) -> str:
    """Deterministic unit identity: file key plus the document's own ``trans-unit/@id``.

    Wordfast numbers unit ids per file (``1-1-1`` = page 1 / paragraph 1 / unit 1), and the
    parser rejects duplicate ids inside one file, so ``part::id`` is stable across exports.
    A unit without an id gets a positional key so the document is still addressable.
    """
    unit_id = (tu.get("id") or "").strip()
    return f"{part}::{unit_id}" if unit_id else f"{part}::#{index}"


def segment_key(unit_key_value: str, ordinal: int, mid: str | None = None) -> str:
    if mid:
        return f"{unit_key_value}::mid:{mid}"
    return f"{unit_key_value}::#{ordinal}"


def find_child(parent: etree._Element, local: str) -> etree._Element | None:
    for child in parent:
        if (
            isinstance(child.tag, str)
            and namespace_of(child.tag) == XLIFF_NS
            and localname(child.tag) == local
        ):
            return child
    return None


def find_children(parent: etree._Element, local: str) -> list[etree._Element]:
    return [
        child
        for child in parent
        if isinstance(child.tag, str)
        and namespace_of(child.tag) == XLIFF_NS
        and localname(child.tag) == local
    ]


def find_gs_child(parent: etree._Element, local: str) -> etree._Element | None:
    for child in parent:
        if isinstance(child.tag, str) and namespace_of(child.tag) == TXLF_NS and localname(child.tag) == local:
            return child
    return None


def effective_translate(el: etree._Element) -> bool:
    """Resolve OASIS ``translate`` through the ancestor chain (``no`` disables translation)."""
    node: etree._Element | None = el
    while node is not None:
        value = node.get("translate")
        if value is not None:
            return value.strip().lower() != "no"
        node = node.getparent()
    return True


def gs_locked(el: etree._Element) -> bool:
    """``gs4tr:locked="true"`` on the unit or on an ancestor (Wordfast's lock flag)."""
    node: etree._Element | None = el
    while node is not None:
        value = node.get(gs_attr("locked"))
        if value is not None:
            return value.strip().lower() == "true"
        node = node.getparent()
    return False


def txlf_inventory(root: etree._Element) -> dict[str, int]:
    """Counts of the gs4tr/vendor payload that must survive a round trip."""
    inv: dict[str, int] = {
        "files": 0,
        "groups": 0,
        "trans_units": 0,
        "skeletons": 0,
        "internal_files": 0,
        "phases": 0,
        "tools": 0,
        "notes": 0,
        "alt_trans": 0,
        "context_groups": 0,
        "ws_elements": 0,
        "gs_attributes": 0,
        "seg_sources": 0,
        "seg_marks": 0,
    }
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        ns = namespace_of(el.tag)
        name = localname(el.tag)
        if ns == TXLF_NS and name == "ws":
            inv["ws_elements"] += 1
        if ns != XLIFF_NS:
            continue
        if name == "file":
            inv["files"] += 1
        elif name == "group":
            inv["groups"] += 1
        elif name == "trans-unit":
            inv["trans_units"] += 1
        elif name == "skl":
            inv["skeletons"] += 1
        elif name == "internal-file":
            inv["internal_files"] += 1
        elif name == "phase":
            inv["phases"] += 1
        elif name == "tool":
            inv["tools"] += 1
        elif name == "note":
            inv["notes"] += 1
        elif name == "alt-trans":
            inv["alt_trans"] += 1
        elif name == "context-group":
            inv["context_groups"] += 1
        elif name == "seg-source":
            inv["seg_sources"] += 1
        elif name == "mrk" and str(el.get("mtype") or "") == "seg":
            inv["seg_marks"] += 1
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for key in el.attrib:
            if isinstance(key, str) and namespace_of(key) == TXLF_NS:
                inv["gs_attributes"] += 1
    return inv
