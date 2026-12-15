"""Phase 38 — build spec-valid .docx fixtures from the demo scenario.

Deliberately mirrors ``app.filters.docx.sample_generator`` (stdlib ``zipfile`` +
literal OOXML, no test-library dependency) so the demo seeder can run in the same
environments as the application, and so the fixtures exercise the *real* DOCX
parser rather than a simplified path.

The documents are intentionally richer than a bare paragraph list: each carries a
header, a footer with a protected PAGE field, and headings using built-in styles,
because the importer's handling of headers/footers and heading detection is part
of what the demonstrations need to show working.
"""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

from app.demo.scenario import DemoDocument, DemoParagraph
from app.filters.docx.constants import CT_NS, PKG_REL_NS, R_NS, W_NS

_STYLE_MAP = {
    "title": "Title",
    "heading1": "Heading1",
    "heading2": "Heading2",
    "body": "Normal",
    "numbered": "Normal",
}


def _paragraph_xml(para: DemoParagraph) -> str:
    style_id = _STYLE_MAP.get(para.style, "Normal")
    text = escape(para.text)
    return (
        "<w:p>"
        f'<w:pPr><w:pStyle w:val="{style_id}"/></w:pPr>'
        f"<w:r><w:t xml:space=\"preserve\">{text}</w:t></w:r>"
        "</w:p>"
    )


def _styles_xml() -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="{W_NS}">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr><w:sz w:val="22"/><w:lang w:val="en-GB"/></w:rPr>
    </w:rPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Title">
    <w:name w:val="Title"/>
    <w:basedOn w:val="Normal"/>
    <w:rPr><w:b/><w:sz w:val="48"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:rPr><w:b/><w:sz w:val="32"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading2">
    <w:name w:val="heading 2"/>
    <w:basedOn w:val="Normal"/>
    <w:rPr><w:b/><w:sz w:val="26"/></w:rPr>
  </w:style>
</w:styles>"""


def _header_xml(title: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="{W_NS}" xmlns:r="{R_NS}">
  <w:p><w:r><w:t xml:space="preserve">{escape(title)}</w:t></w:r></w:p>
</w:hdr>"""


def _footer_xml() -> str:
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:ftr xmlns:w="{W_NS}" xmlns:r="{R_NS}">
  <w:p>
    <w:r><w:t xml:space="preserve">Meridian Language Partners — Page </w:t></w:r>
    <w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>
  </w:p>
</w:ftr>"""


def build_demo_docx(doc: DemoDocument) -> bytes:
    """Return spec-valid .docx bytes for one demo document."""
    body = "".join(_paragraph_xml(p) for p in doc.paragraphs)
    document_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}">
  <w:body>
    {body}
    <w:sectPr>
      <w:headerReference w:type="default" r:id="rIdHeader1"/>
      <w:footerReference w:type="default" r:id="rIdFooter1"/>
    </w:sectPr>
  </w:body>
</w:document>"""

    content_types = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="{CT_NS}">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
  <Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
</Types>"""

    root_rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{PKG_REL_NS}">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

    doc_rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="{PKG_REL_NS}">
  <Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
  <Relationship Id="rIdHeader1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
  <Relationship Id="rIdFooter1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>
</Relationships>"""

    title = doc.paragraphs[0].text if doc.paragraphs else doc.filename

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", doc_rels.encode("utf-8"))
        zf.writestr("word/styles.xml", _styles_xml().encode("utf-8"))
        zf.writestr("word/header1.xml", _header_xml(title).encode("utf-8"))
        zf.writestr("word/footer1.xml", _footer_xml().encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()
