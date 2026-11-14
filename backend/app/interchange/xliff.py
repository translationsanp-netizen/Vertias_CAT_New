"""OASIS XLIFF 1.2 bilingual export for audit and external tool interoperability.

Implements Report §16.1–16.2:
- Preserves segment IDs, natural keys, structural context notes, confirmation states,
  and inline <g>, <x/>, and <ph> elements cleanly as valid XML.
"""

from __future__ import annotations

from lxml import etree

from app.db.models import Segment
from app.domain.tags import (
    AstNode,
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    parse_tagged_text_to_ast,
)

XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"

_STATUS_TO_XLIFF_STATE = {
    "untranslated": "new",
    "draft": "needs-translation",
    "translated": "translated",
    "confirmed": "signed-off",
    "reviewed": "final",
    "locked": "final",
}


def populate_xliff_inline(
    container: etree._Element,
    tagged_text: str,
    protected_lookup: dict[str, str],
) -> None:
    ast, issues = parse_tagged_text_to_ast(tagged_text)
    if ast is None or issues:
        container.text = tagged_text
        return

    def _emit_into(parent: etree._Element, nodes: list[AstNode]) -> None:
        last_child: etree._Element | None = None
        for node in nodes:
            if isinstance(node, AstTextNode):
                if last_child is None:
                    parent.text = (parent.text or "") + node.text
                else:
                    last_child.tail = (last_child.tail or "") + node.text
            elif isinstance(node, AstStandaloneNode):
                if node.kind == "placeholder":
                    el = etree.SubElement(
                        parent, f"{{{XLIFF_NS}}}ph", id=node.tag_code
                    )
                    el.text = protected_lookup.get(node.tag_code, "")
                else:
                    el = etree.SubElement(
                        parent, f"{{{XLIFF_NS}}}x", id=node.tag_code
                    )
                last_child = el
            elif isinstance(node, AstPairNode):
                el = etree.SubElement(parent, f"{{{XLIFF_NS}}}g", id=node.tag_code)
                _emit_into(el, node.children)
                last_child = el

    _emit_into(container, ast)


def export_document_xliff12(
    *,
    original_filename: str,
    source_locale: str,
    target_locale: str,
    segments: list[Segment],
    breadcrumbs_by_node_id: dict[str, str],
) -> bytes:
    xliff = etree.Element(
        f"{{{XLIFF_NS}}}xliff", nsmap={None: XLIFF_NS}, version="1.2"
    )
    file_el = etree.SubElement(
        xliff,
        f"{{{XLIFF_NS}}}file",
        original=original_filename,
        datatype="x-docx",
        **{"source-language": source_locale, "target-language": target_locale},
    )
    body = etree.SubElement(file_el, f"{{{XLIFF_NS}}}body")

    for seg in sorted(segments, key=lambda s: s.ordinal):
        tu = etree.SubElement(
            body,
            f"{{{XLIFF_NS}}}trans-unit",
            id=str(seg.ordinal),
            resname=seg.natural_key[:24],
            approved="yes" if seg.status in {"confirmed", "reviewed", "locked"} else "no",
        )
        protected_lookup = {
            t.tag_code: (t.protected_text or "")
            for t in seg.inline_tags
            if t.protected_text
        }
        src_el = etree.SubElement(tu, f"{{{XLIFF_NS}}}source")
        populate_xliff_inline(src_el, seg.source_text, protected_lookup)

        tgt_el = etree.SubElement(
            tu,
            f"{{{XLIFF_NS}}}target",
            state=_STATUS_TO_XLIFF_STATE.get(seg.status, "needs-translation"),
        )
        if seg.current_revision_no > 0 and seg.current_target_text:
            populate_xliff_inline(tgt_el, seg.current_target_text, protected_lookup)

        crumb = breadcrumbs_by_node_id.get(seg.node_id, "")
        if crumb:
            note = etree.SubElement(
                tu, f"{{{XLIFF_NS}}}note", **{"from": "structure"}
            )
            note.text = crumb

    return etree.tostring(xliff, encoding="UTF-8", xml_declaration=True)
