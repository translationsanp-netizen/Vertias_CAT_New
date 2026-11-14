"""Shared Adobe InDesign Markup (IDML) package inspection helpers (Phase: IDML specialist workflow).

IDML is a ZIP package (Adobe InDesign Markup 1.0 packaging): a `mimetype` entry, a
`designmap.xml`, `Stories/*.xml` (all translatable text lives in `Content` elements
inside `ParagraphStyleRange` / `CharacterStyleRange` runs), `Spreads/*.xml`,
`Resources/*`, and `META-INF/*`.

Structural facts are anchored to the Adobe IDML packaging namespace
(``http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging``) and to the translatable-unit
vocabulary documented by independent tooling (``idPkg:Story`` roots, unnamespaced
``Content`` / ``CharacterStyleRange`` elements). All element matching is
local-name based so both namespaced and unnamespaced packages parse identically.
"""

from __future__ import annotations

import re
from typing import Any

from lxml import etree

IDML_MIMETYPE = "application/vnd.adobe.indesign-idml-package"
IDML_PACKAGING_NS = "http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging"
DESIGNMAP_ENTRY = "designmap.xml"
CONTAINER_ENTRY = "META-INF/container.xml"

# Ancestors whose nested text is configuration/metadata rather than translatable
# document prose (vocabulary aligned with the widely used no-translate element set
# for IDML: fields, style preferences, geometry, tab lists, CDATA containers...).
PROTECTED_CONTENT_ANCESTORS: frozenset[str] = frozenset(
    {
        "Field",
        "Contents",
        "StoryPreference",
        "InCopyExportOption",
        "MetadataPacketPreference",
        "Properties",
        "Leading",
        "AppliedFont",
        "TextFrame",
        "PathGeometry",
        "GeometryPathType",
        "PathPointArray",
        "PathPointType",
        "AnchoredObjectSetting",
        "TextFramePreference",
        "TextWrapPreference",
        "TextWrapOffset",
        "ContourOption",
        "EPS",
        "GraphicBounds",
        "Link",
        "ClippingPathSettings",
        "FrameFittingOption",
        "ObjectExportOption",
        "AltMetadataProperty",
        "ActualMetadataProperty",
        "TabList",
        "ListItem",
        "Alignment",
        "AlignmentCharacter",
        "Leader",
        "Position",
        "Rectangle",
        "StoryPreference",
    }
)

_NATURAL_SPLIT_RE = re.compile(r"(\d+)")


def localname(tag: Any) -> str:
    """Return the local part of an element/attribute tag (namespace-agnostic)."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def natural_key(name: str) -> list[int | str]:
    """Deterministic natural sort (`Story_2.xml` before `Story_10.xml`)."""
    return [int(tok) if tok.isdigit() else tok for tok in _NATURAL_SPLIT_RE.split(name)]


def iter_content_elements(root: etree._Element) -> list[tuple[int, etree._Element]]:
    """All ``Content`` elements in document order, indexed across the WHOLE story.

    The index counts every ``Content`` (including protected ones) so extraction and
    reconstruction address the identical element regardless of which ones were
    skipped as non-translatable.
    """
    out: list[tuple[int, etree._Element]] = []
    idx = 0
    for el in root.iter():
        if localname(el.tag) == "Content":
            out.append((idx, el))
            idx += 1
    return out


def content_is_protected(el: etree._Element) -> bool:
    """True when a ``Content`` sits under a non-translatable ancestor (Field, geometry...)."""
    parent = el.getparent()
    while parent is not None:
        if localname(parent.tag) in PROTECTED_CONTENT_ANCESTORS:
            return True
        parent = parent.getparent()
    return False


def nearest_applied_style(el: etree._Element, style_localname: str) -> str:
    """Nearest ancestor's ``AppliedStyleSheet`` value (e.g. `ParagraphStyle/$ID/Body`)."""
    parent = el.getparent()
    while parent is not None:
        if localname(parent.tag) == style_localname:
            applied = parent.get("AppliedStyleSheet")
            if applied:
                return str(applied)
        parent = parent.getparent()
    return ""


def style_display_name(applied: str) -> str:
    """`ParagraphStyle/$ID/Body Text` -> `Body Text` for breadcrumbs."""
    if not applied:
        return ""
    return applied.rsplit("/", 1)[-1]


def story_display_name(story_entry: str) -> str:
    """`Stories/Story_u1a2.xml` -> `Story_u1a2`."""
    stem = story_entry.rsplit("/", 1)[-1]
    return stem[:-4] if stem.endswith(".xml") else stem


def designmap_story_hrefs(designmap_root: etree._Element) -> list[str]:
    """Story hrefs referenced by the design map, in document order (name-agnostic).

    Scans every element's ``href`` attribute for ``Stories/*.xml`` targets so the
    parser does not depend on exact container element names. Duplicates removed,
    order preserved.
    """
    seen: set[str] = set()
    ordered: list[str] = []
    for el in designmap_root.iter():
        href = el.get("href")
        if not href:
            continue
        href = str(href).replace("\\", "/")
        if href.startswith("Stories/") and href.endswith(".xml") and href not in seen:
            seen.add(href)
            ordered.append(href)
    return ordered


def designmap_spread_hrefs(designmap_root: etree._Element) -> list[str]:
    """Spread hrefs referenced by the design map, in document order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for el in designmap_root.iter():
        href = el.get("href")
        if not href:
            continue
        href = str(href).replace("\\", "/")
        if href.startswith("Spreads/") and href.endswith(".xml") and href not in seen:
            seen.add(href)
            ordered.append(href)
    return ordered


def order_story_entries(
    designmap_root: etree._Element, package_entries: list[str]
) -> tuple[list[str], list[str]]:
    """Return ``(ordered_story_entries, warnings)``.

    Order = design-map reference order first, then any additional ``Stories/*.xml``
    package entries in natural order (packages without design-map story references
    still extract deterministically).
    """
    warnings: list[dict[str, Any]] = []
    packaged = sorted(
        {n for n in package_entries if n.startswith("Stories/") and n.endswith(".xml")},
        key=natural_key,
    )
    packaged_set = set(packaged)
    referenced = designmap_story_hrefs(designmap_root)

    missing = [r for r in referenced if r not in packaged_set]
    for entry in missing:
        warnings.append(
            {
                "code": "idml.designmap_missing_story",
                "part_name": entry,
                "message": (
                    f"Design map references story '{entry}' which is not present in the "
                    "package; the entry was ignored."
                ),
            }
        )

    ordered = [r for r in referenced if r in packaged_set]
    ordered_set = set(ordered)
    ordered.extend(n for n in packaged if n not in ordered_set)

    if referenced:
        unreferenced = [n for n in packaged if n not in set(referenced)]
        for entry in unreferenced:
            warnings.append(
                {
                    "code": "idml.story_not_in_designmap",
                    "part_name": entry,
                    "message": (
                        f"Story '{entry}' exists in the package but is not referenced by "
                        "the design map; it was still extracted (document order preserved)."
                    ),
                }
            )
    return ordered, warnings
