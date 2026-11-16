"""SDLXLIFF dialect constants and structural helpers (SDL Trados Studio bilingual files).

SDLXLIFF is **not** plain OASIS XLIFF 1.2 with a different extension. It is an XLIFF 1.2
document that Studio extends in specific, load-bearing ways:

* the root declares the SDL namespace ``http://sdl.com/FileTypes/SdlXliff/1.0`` (usually as
  ``xmlns:sdl``) next to the OASIS 1.2 default namespace;
* ``<file>`` carries ``datatype="x-sdlfilterframework2"`` and a ``<header>`` with
  ``<sdl:file-info>`` / ``<sdl:filetype-info>`` / ``<sdl:tag-defs>``;
* a translatable ``<trans-unit>`` holds ``<source>`` plus a ``<seg-source>`` whose
  ``<mrk mtype="seg" mid="N">`` children are the real translation units, a ``<target>``
  whose ``<mrk mtype="seg" mid="N">`` children carry the translations, and a
  ``<sdl:seg-defs>`` block whose ``<sdl:seg id="N" conf="…" locked="…">`` children carry
  the per-segment confirmation/lock state;
* Studio-only commentary (``<sdl:cmt-defs>``, ``<sdl:cxts>``/``<sdl:cxt>``/``<sdl:node>``,
  ``<doc-info>``, ``<tag-defs>``) is metadata that must survive a round trip untouched.

Because those semantics are load-bearing, SDLXLIFF is handled by a dedicated filter
(``app.filters.sdlxliff``). The generic XLIFF 1.2 filter is intentionally left unchanged:
it treats a whole ``<trans-unit>`` as one segment and unwraps ``<mrk>``, which would
collapse Studio's per-segment structure.

This module only contains dialect-level primitives (namespace checks, keys, traversal).
Vendor parsing rules live in ``parser.py`` / ``inline.py`` / ``segments.py`` and
reconstruction rules in ``exporter.py``.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.interchange.xliff import XLIFF_NS

# SDL extension namespace used by SDL Trados Studio (SDLXLIFF 1.0).
SDL_NS = "http://sdl.com/FileTypes/SdlXliff/1.0"

# Elements that are structural (i.e. must be in the OASIS XLIFF 1.2 namespace).
XLIFF_STRUCTURAL_CHILDREN = {"source", "seg-source", "target", "note", "alt-trans"}

# `<sdl:seg @conf>` values documented for Studio files. Anything else is treated as an
# unknown vendor state (reported, never upgraded to "approved").
KNOWN_CONF_VALUES = {
    "Draft",
    "Translated",
    "RejectedTranslation",
    "ApprovedTranslation",
    "RejectedSignOff",
    "ApprovedSignOff",
}

# Studio also writes these on `<sdl:seg>`; they are preserved, not interpreted.
SEG_DEF_ATTRIBUTES = (
    "id",
    "conf",
    "origin",
    "percent",
    "locked",
    "text-match",
    "text-edit-time",
    "fmt-worth",
    "was-nested",
    "next-origin",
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


def is_sdl_element(el: etree._Element) -> bool:
    return namespace_of(el.tag) == SDL_NS


def sdl_evidence(root: etree._Element) -> list[str]:
    """Collect proof that a document really is SDLXLIFF (namespace *usage*, not a filename).

    The extension alone is never accepted as evidence: a plain OASIS XLIFF 1.2 file renamed
    to ``.sdlxliff`` must not be treated as a Studio file, and a Studio file that lost its
    SDL metadata must not silently take the generic path either.
    """
    evidence: list[str] = []
    if SDL_NS in {v for v in (root.nsmap or {}).values() if v}:
        evidence.append("root_namespace_declaration")
    root_prefix = (root.prefix or "") if root.prefix else ""
    if root_prefix and (root.nsmap or {}).get(root_prefix) == SDL_NS:
        evidence.append("root_prefix_namespace")
    if f"{{{SDL_NS}}}version" in (root.attrib or {}):
        evidence.append("sdl_version_attribute")
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue  # comments / processing instructions
        if namespace_of(el.tag) == SDL_NS:
            evidence.append(f"element:{localname(el.tag)}")
            break
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if any(namespace_of(k) == SDL_NS for k in el.attrib):
            evidence.append(f"attribute:{localname(el.tag)}")
            break
    return evidence


def require_xliff_ns(el: etree._Element, local: str, context: str) -> None:
    """Fail closed unless an element is in the exact OASIS XLIFF 1.2 namespace."""
    expected = qname(XLIFF_NS, local)
    if el.tag != expected:
        actual_ns = namespace_of(el.tag)
        raise CatDomainError(
            DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH,
            (
                f"SDLXLIFF element '{local}' in {context} must use the OASIS XLIFF 1.2 "
                f"namespace '{XLIFF_NS}'; found namespace '{actual_ns or '(none)'}'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint=(
                "Structural elements (file/body/group/trans-unit/source/seg-source/target) "
                'must be in xmlns="urn:oasis:names:tc:xliff:document:1.2". SDL extensions '
                "belong in the SDL namespace and are preserved verbatim."
            ),
            diagnostics={
                "context": context,
                "element": local,
                "expected_namespace": XLIFF_NS,
                "actual_namespace": actual_ns or "(none)",
            },
        )


def validate_dialect_root(
    root: etree._Element, filename: str, *, require_sdl_evidence: bool = True
) -> str:
    """Validate the SDLXLIFF root and return the declared XLIFF version.

    Requires: ``<xliff>`` in the OASIS 1.2 namespace, ``version="1.2"``, and (unless
    ``require_sdl_evidence`` is disabled) actual SDL namespace evidence.
    """
    if localname(root.tag) != "xliff":
        raise CatDomainError(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            (
                f"Uploaded '{filename}' has a .sdlxliff extension but its root element is "
                f"'{localname(root.tag) or '(none)'}', not 'xliff'."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            recovery_hint="Export a genuine SDLXLIFF file from SDL Trados Studio and retry.",
            diagnostics={"filename": filename, "root_element": localname(root.tag)},
        )
    root_ns = namespace_of(root.tag)
    if root_ns != XLIFF_NS:
        raise CatDomainError(
            DiagnosticErrorCode.XLIFF_NAMESPACE_MISMATCH,
            (
                f"Uploaded '{filename}': the SDLXLIFF root element must use the OASIS XLIFF "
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
            DiagnosticErrorCode.SDLXLIFF_UNSUPPORTED_VERSION,
            (
                f"SDLXLIFF document '{filename}' declares XLIFF version "
                f"'{version or 'unknown'}'; VeritasCAT supports SDLXLIFF built on XLIFF 1.2."
            ),
            stage=ProcessingStage.INTERCHANGE_PARSE,
            http_status=400,
            recovery_hint="Re-save the file from SDL Trados Studio (XLIFF 1.2 based SDLXLIFF).",
            diagnostics={"filename": filename, "xliff_version": version},
        )

    if require_sdl_evidence:
        evidence = sdl_evidence(root)
        if not evidence:
            raise CatDomainError(
                DiagnosticErrorCode.SDLXLIFF_DIALECT_UNRECOGNIZED,
                (
                    f"Uploaded '{filename}' is OASIS XLIFF 1.2 but carries no SDL Trados "
                    f"namespace ('{SDL_NS}') evidence, so it is not an SDLXLIFF file. "
                    "It was not imported as SDLXLIFF because Studio segment/status "
                    "semantics cannot be assumed."
                ),
                stage=ProcessingStage.INTERCHANGE_PARSE,
                http_status=400,
                recovery_hint=(
                    "Upload the file as .xlf/.xliff to use the generic XLIFF 1.2 filter, or "
                    "re-export it from SDL Trados Studio as SDLXLIFF."
                ),
                diagnostics={
                    "filename": filename,
                    "expected_sdl_namespace": SDL_NS,
                    "reason": "no_sdl_namespace_evidence",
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


def iter_trans_units(file_el: etree._Element) -> list[etree._Element]:
    """All ``<trans-unit>`` descendants of a ``<file>`` (inside ``<group>`` too)."""
    return [
        el
        for el in file_el.iter()
        if isinstance(el.tag, str) and localname(el.tag) == "trans-unit"
    ]


def file_key(file_el: etree._Element, index: int, seen: set[str]) -> str:
    """Deterministic per-file key shared by import and export (duplicates suffixed)."""
    base = (
        str(file_el.get("original") or file_el.get("id") or "").strip()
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
    """Stable trans-unit key: file + document-order index + Studio unit id."""
    uid = str(tu.get("id") or "").strip()
    return f"{part}#tu-{index}:{uid}" if uid else f"{part}#tu-{index}"


def segment_key(unit_key_value: str, mid: str) -> str:
    """Stable segment key: the trans-unit key plus Studio's segment id (``mid``).

    ``mid`` is Studio's own globally-unique segment identifier and the only attribute that
    pairs ``<seg-source>`` marks with ``<target>`` marks, so it — not a positional index — is
    the segment identity.
    """
    return f"{unit_key_value}#seg-{mid}"


def effective_translate(el: etree._Element) -> bool:
    """Honour ``translate="no"`` on the element, ancestor groups, or the file."""
    cur: etree._Element | None = el
    while cur is not None:
        attr = cur.get("translate")
        if attr is not None and str(attr).strip().lower() == "no":
            return False
        cur = cur.getparent()
    return True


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


def find_sdl_child(parent: etree._Element, local: str) -> etree._Element | None:
    """First SDL-namespaced child with the given local name."""
    for child in parent:
        if isinstance(child.tag, str) and child.tag == qname(SDL_NS, local):
            return child
    return None


def seg_marks(container: etree._Element) -> list[etree._Element]:
    """``<mrk mtype="seg">`` children of a ``seg-source``/``target`` element."""
    marks: list[etree._Element] = []
    for child in container:
        if not isinstance(child.tag, str):
            continue
        if child.tag != qname(XLIFF_NS, "mrk"):
            continue
        if str(child.get("mtype") or "").strip().lower() != "seg":
            continue
        marks.append(child)
    return marks


def attribute_snapshot(el: etree._Element) -> dict[str, str]:
    """All attributes as ``{qname: value}`` (Clark notation for namespaced attributes)."""
    return {str(k): str(v) for k, v in el.attrib.items()}
