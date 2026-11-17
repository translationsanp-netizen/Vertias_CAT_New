"""Structural inventory of an XLIFF 2.0 document, for post-export verification.

The exporter never rebuilds an XLIFF 2.0 file from the CAT model: it opens the uploaded
document as the *skeleton* and rewrites only the ``<target>`` content of segments that carry
an active translation. This module produces a deterministic inventory of everything the
export must not disturb — namespace declarations, file/group/unit/segment/ignorable keys,
structural attributes, ``<notes>``/``<originalData>``/``<skeleton>`` presence, source text
(by hash) and the source inline-code inventory — so the exporter can re-parse its own output
and prove the skeleton survived.

Target **text/inline content** and per-segment ``state``/``subState`` are deliberately
excluded: those are exactly what a changed export is allowed to modify. Target *attributes*
are **not** excluded — every ``<target>`` attribute (``order``, ``xml:lang``, ``xml:space``,
foreign/vendor attributes …) is recorded and compared, so a changed export can never drop or
renumber ``target/@order`` without failing validation. Only the attribute map is compared,
never the target text itself.
"""

from __future__ import annotations

import hashlib
from typing import Any

from lxml import etree

from app.filters.xliff2.dialect import (
    CORE_ELEMENTS,
    attribute_snapshot,
    child_element,
    child_elements,
    core_namespace,
    is_core_namespace,
    iter_containers,
    iter_files,
    iter_units,
    localname,
    namespace_of,
    qname,
    segment_key_for,
    unit_key_for,
)

# `state`/`subState` live on `<segment>` in XLIFF 2.0 and are rewritten by an export that
# changes a translation, so they never take part in the "untouched skeleton" comparison.
VOLATILE_CONTAINER_ATTRIBUTES = frozenset({"state", "subState"})
# Target presence/content changes on a changed export; compared separately, per segment.
VOLATILE_INVENTORY_KEYS = frozenset({"target_present", "target_inline"})


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _serialize(el: etree._Element | None) -> str:
    if el is None:
        return ""
    return etree.tostring(el, encoding="unicode", with_tail=False)


def inline_inventory(el: etree._Element | None) -> list[str]:
    """Sorted ``element:id`` descriptors of every inline code inside a container.

    The core namespace is taken from the element itself, so the signature of a 2.2 container
    is built with the 2.2 QNames without the caller having to scope the engine first.
    """
    if el is None:
        return []
    core = namespace_of(el.tag)
    if is_core_namespace(core):
        with core_namespace(core):
            return _inline_inventory(el)
    return _inline_inventory(el)


def _inline_inventory(el: etree._Element | None) -> list[str]:
    if el is None:
        return []
    found: set[str] = set()
    for inner in el.iter():
        if inner is el or not isinstance(inner.tag, str):
            continue
        name = localname(inner.tag)
        if not is_core_namespace(namespace_of(inner.tag)) or name not in {
            "cp",
            "ph",
            "pc",
            "sc",
            "ec",
            "mrk",
            "sm",
            "em",
        }:
            continue
        identifier = str(
            inner.get("id") or inner.get("hex") or inner.get("startRef") or ""
        )
        found.add(f"{name}:{identifier}")
    return sorted(found)


def _notes_inventory(parent: etree._Element) -> dict[str, Any] | None:
    notes = child_element(parent, "notes")
    if notes is None:
        return None
    return {
        "attributes": attribute_snapshot(notes),
        "note_ids": [
            str(note.get("id") or "") for note in child_elements(notes, "note")
        ],
    }


def _original_data_inventory(unit_el: etree._Element) -> dict[str, Any] | None:
    original = child_element(unit_el, "originalData")
    if original is None:
        return None
    return {
        "attributes": attribute_snapshot(original),
        "data_ids": [
            str(data.get("id") or "") for data in child_elements(original, "data")
        ],
        "data_hashes": [
            _sha256(_serialize(data)) for data in child_elements(original, "data")
        ],
    }


def _foreign_inventory(parent: etree._Element) -> list[str]:
    """Sorted descriptors of module/vendor extension children that must survive untouched."""
    out: list[str] = []
    for child in parent:
        if not isinstance(child.tag, str):
            continue
        ns = namespace_of(child.tag)
        if is_core_namespace(ns):
            continue
        out.append(f"{ns}|{localname(child.tag)}|{_sha256(_serialize(child))}")
    return sorted(out)


def document_inventory(root: etree._Element) -> dict[str, Any]:
    """Build the deterministic structural inventory of a parsed XLIFF 2.x document.

    The core namespace is inferred from the root element (2.0 including 2.1, or 2.2), so a
    2.2 document is inventoried with 2.2 QNames instead of silently yielding an empty
    inventory — which would make a structural equality check vacuously true.
    """
    core = namespace_of(root.tag)
    if is_core_namespace(core):
        with core_namespace(core):
            return _document_inventory(root)
    return _document_inventory(root)


def _document_inventory(root: etree._Element) -> dict[str, Any]:
    namespaces = sorted(
        {
            (prefix or "", uri)
            for el in root.iter()
            if isinstance(el.tag, str)
            for prefix, uri in (el.nsmap or {}).items()
        }
    )
    file_entries: list[dict[str, Any]] = []
    for file_el in iter_files(root):
        file_key = str(file_el.get("id") or "")
        unit_entries: list[dict[str, Any]] = []
        for unit_el, group_path in iter_units(file_el):
            unit_key = unit_key_for(file_key, unit_el)
            containers: list[dict[str, Any]] = []
            for index, (kind, container_el) in enumerate(iter_containers(unit_el)):
                source_el = child_element(container_el, "source")
                target_el = child_element(container_el, "target")
                containers.append(
                    {
                        "kind": kind,
                        "key": segment_key_for(unit_key, kind, container_el, index),
                        "id": str(container_el.get("id") or ""),
                        "attributes": attribute_snapshot(
                            container_el, exclude=VOLATILE_CONTAINER_ATTRIBUTES
                        ),
                        "source_sha256": _sha256(_serialize(source_el)),
                        "source_inline": inline_inventory(source_el),
                        # Attribute-only snapshot of the target (never its text/inline
                        # payload): `order` and every other target attribute must survive a
                        # changed export byte-for-byte in value. An absent target records an
                        # empty mapping, which is also what a target created by the exporter
                        # carries.
                        "target_attributes": (
                            attribute_snapshot(target_el)
                            if target_el is not None
                            else {}
                        ),
                        "target_present": target_el is not None,
                        "target_inline": inline_inventory(target_el),
                    }
                )
            unit_entries.append(
                {
                    "key": unit_key,
                    "id": str(unit_el.get("id") or ""),
                    "group_path": list(group_path),
                    "attributes": attribute_snapshot(unit_el),
                    "notes": _notes_inventory(unit_el),
                    "original_data": _original_data_inventory(unit_el),
                    "foreign": _foreign_inventory(unit_el),
                    "containers": containers,
                }
            )
        file_entries.append(
            {
                "id": file_key,
                "attributes": attribute_snapshot(file_el),
                "skeleton_present": child_element(file_el, "skeleton") is not None,
                "notes": _notes_inventory(file_el),
                "foreign": _foreign_inventory(file_el),
                "units": unit_entries,
            }
        )
    return {
        "root": {
            "namespace": namespace_of(root.tag),
            "version": str(root.get("version") or ""),
            "attributes": attribute_snapshot(root, exclude=frozenset({"version"})),
            "foreign": _foreign_inventory(root),
        },
        "namespaces": [list(item) for item in namespaces],
        "files": file_entries,
        "counts": {
            "files": len(file_entries),
            "units": sum(len(f["units"]) for f in file_entries),
            "containers": sum(
                len(u["containers"]) for f in file_entries for u in f["units"]
            ),
            "segment_containers": sum(
                1
                for f in file_entries
                for u in f["units"]
                for c in u["containers"]
                if c["kind"] == "segment"
            ),
            "ignorable_containers": sum(
                1
                for f in file_entries
                for u in f["units"]
                for c in u["containers"]
                if c["kind"] == "ignorable"
            ),
        },
        "core_elements_seen": sorted(
            {
                localname(el.tag)
                for el in root.iter()
                if isinstance(el.tag, str)
                and is_core_namespace(namespace_of(el.tag))
                and localname(el.tag) in CORE_ELEMENTS
            }
        ),
        "qname_probe": qname("xliff"),
    }


def _is_volatile(path: tuple[str, ...]) -> bool:
    return any(part in VOLATILE_INVENTORY_KEYS for part in path)


def diff_structures(
    expected: Any, actual: Any, *, path: tuple[str, ...] = ()
) -> list[str]:
    """Recursively compare two inventories, ignoring the fields an export may change."""
    if _is_volatile(path):
        return []
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            missing = sorted(set(expected) - set(actual))
            unexpected = sorted(set(actual) - set(expected))
            return [
                (
                    f"{_path(path)}: key set differs "
                    f"(missing={missing}, unexpected={unexpected})"
                )
            ]
        diffs: list[str] = []
        for key in expected:
            diffs.extend(
                diff_structures(expected[key], actual[key], path=(*path, str(key)))
            )
            if len(diffs) >= 12:
                return diffs
        return diffs
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{_path(path)}: length differs ({len(expected)} != {len(actual)})"]
        diffs = []
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            diffs.extend(diff_structures(left, right, path=(*path, str(index))))
            if len(diffs) >= 12:
                return diffs
        return diffs
    if expected != actual:
        return [f"{_path(path)}: {expected!r} != {actual!r}"]
    return []


def _path(path: tuple[str, ...]) -> str:
    return ".".join(path) if path else "(root)"


__all__ = [
    "VOLATILE_CONTAINER_ATTRIBUTES",
    "diff_structures",
    "document_inventory",
    "inline_inventory",
]
