"""Builds genuine, spec-compliant Word OOXML (.docx) gold corpus files and adversarial fixtures.

Uses python-docx + direct OOXML story parts (footnotes, comments, complex fields,
hyperlinks, DrawingML + VML fallback textboxes, embedded chart warnings, RTL Dari/Pashto)
so every single feature in our Compatibility Matrix is deterministically exercised.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from lxml import etree

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
WPS_NS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"


def _add_hyperlink(paragraph: docx.text.paragraph.Paragraph, url: str, text: str, bold: bool = False) -> None:
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    new_run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    c = OxmlElement("w:color")
    c.set(qn("w:val"), "0563C1")
    rpr.append(c)
    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rpr.append(u)
    if bold:
        rpr.append(OxmlElement("w:b"))
    new_run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    new_run.append(t)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)


def _append_complex_field(paragraph: docx.text.paragraph.Paragraph, instr: str, cached_result: str) -> None:
    r_begin = OxmlElement("w:r")
    fc_begin = OxmlElement("w:fldChar")
    fc_begin.set(qn("w:fldCharType"), "begin")
    r_begin.append(fc_begin)

    r_instr = OxmlElement("w:r")
    it = OxmlElement("w:instrText")
    it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    it.text = f" {instr} "
    r_instr.append(it)

    r_sep = OxmlElement("w:r")
    fc_sep = OxmlElement("w:fldChar")
    fc_sep.set(qn("w:fldCharType"), "separate")
    r_sep.append(fc_sep)

    r_val = OxmlElement("w:r")
    t_val = OxmlElement("w:t")
    t_val.text = cached_result
    r_val.append(t_val)

    r_end = OxmlElement("w:r")
    fc_end = OxmlElement("w:fldChar")
    fc_end.set(qn("w:fldCharType"), "end")
    r_end.append(fc_end)

    for el in (r_begin, r_instr, r_sep, r_val, r_end):
        paragraph._p.append(el)


# Minimal valid 1x1 PNG image bytes
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc`\xf8\xff"
    b"\xff?\x00\x05\xfe\x02\xfe\xa75\x81\x84\x00\x00\x00\x00IEND\xaeB`\x82"
)


def build_comprehensive_gold_docx(path: Path) -> Path:
    """Create a rich, legally clean DOCX exercising headings, multi-run formatting,
    rsid-split runs, hyperlinks, tables + merged cells + nested table, lists,
    headers/footers with protected PAGE/NUMPAGES fields, footnotes, comments,
    bookmarks, inline PNG media, AlternateContent textbox, placeholders, and Unicode/RTL.
    """
    doc = docx.Document()

    # Header & Footer with protected dynamic fields
    section = doc.sections[0]
    hdr_p = section.header.paragraphs[0]
    hdr_p.text = "Official Translation Notice — Confidential"

    ftr_p = section.footer.paragraphs[0]
    ftr_p.text = "Page "
    _append_complex_field(ftr_p, "PAGE", "1")
    r_of = ftr_p.add_run(" of ")
    _ = r_of
    _append_complex_field(ftr_p, "NUMPAGES", "3")

    # 1. Heading + bookmark
    h1 = doc.add_heading("Service Level Agreement", level=1)
    bm_start = OxmlElement("w:bookmarkStart")
    bm_start.set(qn("w:id"), "10")
    bm_start.set(qn("w:name"), "_Toc_SLA_Main")
    bm_end = OxmlElement("w:bookmarkEnd")
    bm_end.set(qn("w:id"), "10")
    h1._p.insert(1, bm_start)
    h1._p.append(bm_end)

    # 2. Multi-sentence paragraph with abbreviations, decimals, bold, italic, color, superscript, placeholder & link
    p_rich = doc.add_paragraph()
    p_rich.add_run("Dr. Smith confirmed payment of ")
    r_bold = p_rich.add_run("{amount}")
    r_bold.bold = True
    p_rich.add_run(" (approx. 3.14% fee) is due within ")
    r_days = p_rich.add_run("30 business days")
    r_days.bold = True
    r_days.italic = True
    r_days.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
    p_rich.add_run(" via the ")
    _add_hyperlink(p_rich, "https://portal.example.org/pay", "online payment portal", bold=True)
    r_sup = p_rich.add_run("[1]")
    r_sup.font.superscript = True
    p_rich.add_run(". Please retain your receipt for audit.")

    # 3. Bullet & numbered lists
    doc.add_paragraph("Verify identity documents before submission.", style="List Bullet")
    doc.add_paragraph("Submit signed compliance declaration.", style="List Number")

    # 4. Table with merged header cell + nested sub-table
    tbl = doc.add_table(rows=3, cols=2)
    merged = tbl.cell(0, 0).merge(tbl.cell(0, 1))
    merged.text = "Schedule A — Deliverable Milestones"
    tbl.cell(1, 0).text = "Phase 1 Review"
    tbl.cell(1, 1).text = "Completed within 5 days."
    tbl.cell(2, 0).text = "Nested Check"
    nested_tbl = tbl.cell(2, 1).add_table(rows=1, cols=2)
    nested_tbl.cell(0, 0).text = "Sub-item Alpha"
    nested_tbl.cell(0, 1).text = "Approved by QA."

    # 5. Inline PNG image inside a paragraph with surrounding text
    p_img = doc.add_paragraph()
    p_img.add_run(" Authorized seal: ")
    p_img.add_run().add_picture(io.BytesIO(_TINY_PNG), width=Inches(0.25))
    p_img.add_run(" verified by registrar.")

    # 6. Multilingual / Unicode / Pashto / Dari / CJK paragraph
    p_multi = doc.add_paragraph()
    p_multi.add_run("قرارداد رسمی باید امضا شود۔ آیا شرایط تایید است؟ 東京支社も承認済み。")

    buf = io.BytesIO()
    doc.save(buf)

    # Inject genuine OOXML footnotes.xml, comments.xml, AlternateContent textbox, and relationships
    raw_bytes = buf.getvalue()
    out_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zin, zipfile.ZipFile(
        out_buf, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        doc_xml = etree.fromstring(zin.read("word/document.xml"))
        rels_xml = etree.fromstring(zin.read("word/_rels/document.xml.rels"))
        ct_xml = etree.fromstring(zin.read("[Content_Types].xml"))

        # Add footnote reference + comment range + AlternateContent textbox to document.xml body
        body = doc_xml.find(f"{{{W_NS}}}body")
        assert body is not None

        # Paragraph with footnoteReference id=2 and commentRange id=1
        fn_p = etree.fromstring(
            f"""
            <w:p xmlns:w="{W_NS}" xmlns:mc="{MC_NS}" xmlns:wps="{WPS_NS}">
              <w:commentRangeStart w:id="1"/>
              <w:r><w:t xml:space="preserve">All disputes are governed by statutory law</w:t></w:r>
              <w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteReference w:id="2"/></w:r>
              <w:r><w:t>.</w:t></w:r>
              <w:commentRangeEnd w:id="1"/>
              <w:r><w:commentReference w:id="1"/></w:r>
            </w:p>
            """
        )
        # Paragraph containing an AlternateContent textbox (Choice + VML Fallback)
        txbx_p = etree.fromstring(
            f"""
            <w:p xmlns:w="{W_NS}" xmlns:mc="{MC_NS}" xmlns:wps="{WPS_NS}" xmlns:v="urn:schemas-microsoft-com:vml">
              <w:r><w:t xml:space="preserve">Callout summary: </w:t></w:r>
              <w:r>
                <mc:AlternateContent>
                  <mc:Choice Requires="wps">
                    <w:drawing>
                      <wps:wsp>
                        <wps:txbx>
                          <w:txbxContent>
                            <w:p><w:r><w:t>Urgent deadline notice inside text box.</w:t></w:r></w:p>
                          </w:txbxContent>
                        </wps:txbx>
                      </wps:wsp>
                    </w:drawing>
                  </mc:Choice>
                  <mc:Fallback>
                    <w:pict>
                      <v:shape>
                        <v:textbox>
                          <w:txbxContent>
                            <w:p><w:r><w:t>Urgent deadline notice inside text box.</w:t></w:r></w:p>
                          </w:txbxContent>
                        </v:textbox>
                      </v:shape>
                    </w:pict>
                  </mc:Fallback>
                </mc:AlternateContent>
              </w:r>
            </w:p>
            """
        )

        # Insert before final sectPr
        sect_pr = body.find(f"{{{W_NS}}}sectPr")
        insert_pos = list(body).index(sect_pr) if sect_pr is not None else len(body)
        body.insert(insert_pos, fn_p)
        body.insert(insert_pos + 1, txbx_p)

        footnotes_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:footnotes xmlns:w="{W_NS}">
          <w:footnote w:type="separator" w:id="0"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
          <w:footnote w:type="continuationSeparator" w:id="1"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>
          <w:footnote w:id="2">
            <w:p><w:r><w:t>See Article 14 of the Commercial Code for jurisdiction details.</w:t></w:r></w:p>
          </w:footnote>
        </w:footnotes>
        """.strip().encode("utf-8")

        comments_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <w:comments xmlns:w="{W_NS}">
          <w:comment w:id="1" w:author="Legal Counsel">
            <w:p><w:r><w:t>Verify local terminology for statutory law with reviewer.</w:t></w:r></w:p>
          </w:comment>
        </w:comments>
        """.strip().encode("utf-8")

        # Register relationships & content types
        rel_fn = etree.SubElement(rels_xml, f"{{{PKG_REL_NS}}}Relationship")
        rel_fn.set("Id", "rIdFootnotes99")
        rel_fn.set(
            "Type",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes",
        )
        rel_fn.set("Target", "footnotes.xml")

        rel_cm = etree.SubElement(rels_xml, f"{{{PKG_REL_NS}}}Relationship")
        rel_cm.set("Id", "rIdComments99")
        rel_cm.set(
            "Type",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments",
        )
        rel_cm.set("Target", "comments.xml")

        ov_fn = etree.SubElement(ct_xml, f"{{{CT_NS}}}Override")
        ov_fn.set("PartName", "/word/footnotes.xml")
        ov_fn.set(
            "ContentType",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
        )
        ov_cm = etree.SubElement(ct_xml, f"{{{CT_NS}}}Override")
        ov_cm.set("PartName", "/word/comments.xml")
        ov_cm.set(
            "ContentType",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
        )

        for info in zin.infolist():
            if info.filename == "word/document.xml":
                zout.writestr(
                    info.filename,
                    etree.tostring(doc_xml, encoding="UTF-8", xml_declaration=True, standalone=True),
                )
            elif info.filename == "word/_rels/document.xml.rels":
                zout.writestr(
                    info.filename,
                    etree.tostring(rels_xml, encoding="UTF-8", xml_declaration=True, standalone=True),
                )
            elif info.filename == "[Content_Types].xml":
                zout.writestr(
                    info.filename,
                    etree.tostring(ct_xml, encoding="UTF-8", xml_declaration=True, standalone=True),
                )
            else:
                zout.writestr(info, zin.read(info.filename))

        zout.writestr("word/footnotes.xml", footnotes_xml)
        zout.writestr("word/comments.xml", comments_xml)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out_buf.getvalue())
    return path


def build_tracked_changes_and_chart_warning_docx(path: Path) -> Path:
    """Build a DOCX containing <w:del>, <w:ins>, OMML math, and an embedded chart part."""
    doc = docx.Document()
    doc.add_paragraph("Standard introductory clause.")
    buf = io.BytesIO()
    doc.save(buf)

    out_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue()), "r") as zin, zipfile.ZipFile(
        out_buf, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        doc_xml = etree.fromstring(zin.read("word/document.xml"))
        ct_xml = etree.fromstring(zin.read("[Content_Types].xml"))
        body = doc_xml.find(f"{{{W_NS}}}body")
        assert body is not None

        rev_p = etree.fromstring(
            f"""
            <w:p xmlns:w="{W_NS}" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">
              <w:r><w:t xml:space="preserve">The fee is </w:t></w:r>
              <w:del w:id="1" w:author="Editor"><w:r><w:delText>500 USD</w:delText></w:r></w:del>
              <w:ins w:id="2" w:author="Editor"><w:r><w:t xml:space="preserve">750 USD </w:t></w:r></w:ins>
              <m:oMath><m:r><m:t>E=mc^2</m:t></m:r></m:oMath>
              <w:r><w:t>.</w:t></w:r>
            </w:p>
            """
        )
        body.insert(1, rev_p)

        ov_chart = etree.SubElement(ct_xml, f"{{{CT_NS}}}Override")
        ov_chart.set("PartName", "/word/charts/chart1.xml")
        ov_chart.set(
            "ContentType",
            "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
        )

        for info in zin.infolist():
            if info.filename == "word/document.xml":
                zout.writestr(
                    info.filename,
                    etree.tostring(doc_xml, encoding="UTF-8", xml_declaration=True, standalone=True),
                )
            elif info.filename == "[Content_Types].xml":
                zout.writestr(
                    info.filename,
                    etree.tostring(ct_xml, encoding="UTF-8", xml_declaration=True, standalone=True),
                )
            else:
                zout.writestr(info, zin.read(info.filename))

        zout.writestr(
            "word/charts/chart1.xml",
            b'<?xml version="1.0" encoding="UTF-8"?><c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"/>',
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out_buf.getvalue())
    return path
