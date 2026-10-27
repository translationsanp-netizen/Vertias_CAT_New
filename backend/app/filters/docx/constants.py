"""OOXML namespaces, placeholder regexes, and run-property helpers."""

from __future__ import annotations

import copy
import re
from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_NS = "http://www.w3.org/XML/1998/namespace"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
WPS_NS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"

W = f"{{{W_NS}}}"
R = f"{{{R_NS}}}"
XML = f"{{{XML_NS}}}"
MC = f"{{{MC_NS}}}"
WPS = f"{{{WPS_NS}}}"
M = f"{{{M_NS}}}"
W14 = f"{{{W14_NS}}}"

# Protected variable placeholders inside text runs: {{key}}, {amount}, %s, %1$s, %d
PLACEHOLDER_RE = re.compile(
    r"\{\{[A-Za-z0-9_.-]+\}\}"
    r"|\{[A-Za-z_][A-Za-z0-9_.-]*\}"
    r"|%(?:\d+\$)?[sdif]"
)


def strip_transient_run_attrs(elem: etree._Element) -> etree._Element:
    """Clone an element and strip authoring-session rsid attributes for deterministic comparison."""
    cloned = copy.deepcopy(elem)
    for node in cloned.iter():
        to_remove = [
            attr for attr in node.attrib if attr.endswith(("rsidR", "rsidRPr", "rsidDel", "rsidP", "rsidSect"))
        ]
        for attr in to_remove:
            del node.attrib[attr]
    return cloned


def canonical_rpr_xml(rpr: etree._Element | None) -> str:
    """Return canonical UTF-8 XML string for <w:rPr> (empty string if None or empty)."""
    if rpr is None or len(rpr) == 0:
        return ""
    cleaned = strip_transient_run_attrs(rpr)
    return etree.tostring(cleaned, encoding="unicode")


def describe_rpr_label(rpr: etree._Element | None) -> str:
    """Produce a concise translator-friendly label for a <w:rPr> formatting element."""
    if rpr is None:
        return "format"
    parts: list[str] = []

    def _is_enabled(tag_local: str) -> bool:
        el = rpr.find(W + tag_local)
        if el is None:
            return False
        val = (el.attrib.get(W + "val") or el.attrib.get("val") or "true").lower()
        return val not in {"0", "false", "none", "off"}

    if _is_enabled("b"):
        parts.append("bold")
    if _is_enabled("i"):
        parts.append("italic")
    if _is_enabled("u"):
        parts.append("underline")
    if _is_enabled("strike") or _is_enabled("dstrike"):
        parts.append("strike")

    va = rpr.find(W + "vertAlign")
    if va is not None:
        vval = va.attrib.get(W + "val") or va.attrib.get("val") or ""
        if vval:
            parts.append(vval)

    rstyle = rpr.find(W + "rStyle")
    if rstyle is not None:
        sval = rstyle.attrib.get(W + "val") or rstyle.attrib.get("val") or ""
        if sval:
            parts.append(f"style:{sval}")

    color = rpr.find(W + "color")
    if color is not None:
        cval = color.attrib.get(W + "val") or color.attrib.get("val") or ""
        if cval and cval.upper() != "AUTO":
            parts.append(f"color:#{cval}")

    highlight = rpr.find(W + "highlight")
    if highlight is not None:
        hval = highlight.attrib.get(W + "val") or highlight.attrib.get("val") or ""
        if hval and hval.lower() != "none":
            parts.append(f"highlight:{hval}")

    sz = rpr.find(W + "sz")
    if sz is not None and not parts:
        szval = sz.attrib.get(W + "val") or sz.attrib.get("val") or ""
        if szval:
            parts.append(f"size:{szval}")

    rfonts = rpr.find(W + "rFonts")
    if rfonts is not None and not parts:
        fname = rfonts.attrib.get(W + "ascii") or rfonts.attrib.get(W + "cs") or ""
        if fname:
            parts.append(f"font:{fname}")

    return "+".join(parts) if parts else "span"
