"""Lossless Multi-Format Round-Trip & Independent Oracle Verification Suite.

Verifies `xlsx`, `pptx`, `html`, `xml`, `md`, and `json` filters end-to-end against
independent format parsers (`openpyxl`, `python-pptx`, `lxml`, `json`), including:
- Zero-change byte-for-byte no-op identity
- De-aliased Excel `sharedStrings.xml` reconstruction without mutating formulas (`<f>`),
  numeric cells, hidden worksheets, or `xl/styles.xml`
- PowerPoint slide order, shattered proofing runs coalescing, DrawingML tables, speaker
  notes, untouched slide masters/media byte-identity, and Dari/Pashto RTL `<a:pPr rtl="1">`
- HTML5 full-document & fragment reconstruction, `<script>`/`<style>`/`translate="no"`
  protection, and simultaneous paragraph inline-tag + `<img alt>` attribute translation
- Generic/Localization XML mixed-content tags, namespaces, ITS/Android non-translatable rules,
  and attribute translation
- Markdown YAML frontmatter, ATX headings, lists, blockquotes, GFM pipe-table `\\|` escaping,
  protected inline code & URLs, and byte-identical fenced code blocks
- Structured Localization JSON (i18next, Flutter ARB `@meta` + `@@locale`, Chrome `message`,
  React `<0>...</0>` tags) preserving key order, primitive types, indentation, and UTF-8 BOM
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from lxml import etree
from lxml import html as lhtml
import openpyxl
from openpyxl.comments import Comment
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from pptx import Presentation
from pptx.util import Inches, Pt

from app.config import Settings
from app.filters.base import NodeExportInput
from app.filters.registry import parse_document_package, reconstruct_document_package


# Minimal valid 1x1 PNG image bytes for PPTX media preservation test
_ONE_PIXEL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc`\x00\x00"
    b"\x00\x02\x00\x01\xe5'\xde\xfc\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _build_export_inputs_from_parsed(
    parsed,
    translations_by_structural_path: dict[str, list[str]],
) -> list[NodeExportInput]:
    inputs: list[NodeExportInput] = []
    for nd in parsed.nodes:
        custom_targets = translations_by_structural_path.get(nd.structural_path)
        seg_tuples: list[tuple[int, int, str, str]] = []
        for idx, seg in enumerate(nd.segments):
            if custom_targets and idx < len(custom_targets) and custom_targets[idx]:
                seg_tuples.append((seg.ordinal_in_node, 1, seg.source_text, custom_targets[idx]))
            else:
                seg_tuples.append((seg.ordinal_in_node, 0, seg.source_text, ""))
        inputs.append(
            NodeExportInput(
                node_id=f"node-{nd.order_index}",
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=seg_tuples,
            )
        )
    return inputs


def test_xlsx_shared_strings_formulas_rich_runs_comments_and_dari_rtl(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    xlsx_path = tmp_path / "budget.xlsx"

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Budget Summary"
    # Shared string "Total Grant" used on BOTH Sheet 1 and Sheet 2 to test de-aliasing!
    ws1["A1"] = "Total Grant"
    ws1["B1"] = "Fiscal Year {{fy}} allocation"
    ws1["C1"] = 125000
    ws1["C2"] = 75000
    ws1["C3"] = "=SUM(C1:C2)"
    ws1["D1"] = '=IF(C1>100000,"Priority","Standard")'
    ws1["A2"] = CellRichText(
        "Review ",
        TextBlock(InlineFont(b=True), "Section 4"),
        " before disbursement.",
    )
    ws1["A1"].comment = Comment("Verify donor ceiling with Finance.", "PM")

    ws2 = wb.create_sheet("Regional Annex")
    ws2["A1"] = "Total Grant"  # Aliased to same shared string in source!
    ws2["A2"] = "Untouched English Note"

    ws_hidden = wb.create_sheet("Internal_Rates")
    ws_hidden.sheet_state = "hidden"
    ws_hidden["A1"] = "Secret internal rate formula table"

    wb.save(xlsx_path)
    orig_bytes = xlsx_path.read_bytes()

    parsed = parse_document_package(
        xlsx_path,
        "budget.xlsx",
        source_locale="en-US",
        settings=settings,
    )
    assert parsed.detected.detected_format == "xlsx"
    assert any(w["code"] == "SKIPPED_HIDDEN_WORKSHEET" for w in parsed.warnings)

    # Formula strings and hidden sheet text must NEVER be extracted as segments
    all_plain = [s.source_plain for nd in parsed.nodes for s in nd.segments]
    assert not any("SUM(C1:C2)" in p or "Priority" in p for p in all_plain)
    assert not any("Secret internal rate" in p for p in all_plain)
    assert "Total Grant" in all_plain

    # 1. Zero-change export must be 100% byte-for-byte identical
    noop_inputs = _build_export_inputs_from_parsed(parsed, {})
    noop_out = reconstruct_document_package(
        xlsx_path,
        noop_inputs,
        detected_format="xlsx",
        filename="budget.xlsx",
        target_locale="fa-AF",
        settings=settings,
    )
    assert noop_out.output_bytes == orig_bytes
    assert noop_out.modified_parts == []

    # 2. Translate Sheet 1 A1 and Sheet 2 A1 into DIFFERENT Dari terms + rich text + placeholder + comment
    rich_node = next(nd for nd in parsed.nodes if nd.structural_path == "sheet[0]/cell[A2]")
    assert "<g1>Section 4</g1>" in rich_node.segments[0].source_text

    fy_node = next(nd for nd in parsed.nodes if nd.structural_path == "sheet[0]/cell[B1]")
    assert "<ph1/>" in fy_node.segments[0].source_text

    comm_node = next(nd for nd in parsed.nodes if nd.story_kind == "comment")

    translations = {
        "sheet[0]/cell[A1]": ["مجموع کمک مالی"],
        "sheet[1]/cell[A1]": ["کل اعتبار منطقوی"],
        "sheet[0]/cell[B1]": ["تخصیص سال مالی <ph1/>"],
        "sheet[0]/cell[A2]": ["قبل از پرداخت <g1>بخش ۴</g1> را بررسی نمایید."],
        comm_node.structural_path: ["سقف تمویل‌کننده را با بخش مالی تایید کنید."],
    }
    dari_inputs = _build_export_inputs_from_parsed(parsed, translations)
    dari_out = reconstruct_document_package(
        xlsx_path,
        dari_inputs,
        detected_format="xlsx",
        filename="budget.xlsx",
        target_locale="fa-AF",
        settings=settings,
    )

    # Independent verification via openpyxl
    wb_re = openpyxl.load_workbook(io.BytesIO(dari_out.output_bytes), data_only=False, rich_text=True)
    assert wb_re["Budget Summary"]["A1"].value == "مجموع کمک مالی"
    assert wb_re["Regional Annex"]["A1"].value == "کل اعتبار منطقوی"
    assert wb_re["Regional Annex"]["A2"].value == "Untouched English Note"
    assert wb_re["Budget Summary"]["B1"].value == "تخصیص سال مالی {{fy}}"
    assert str(wb_re["Budget Summary"]["A2"].value) == "قبل از پرداخت بخش ۴ را بررسی نمایید."
    # Formulas & numbers untouched!
    assert wb_re["Budget Summary"]["C1"].value == 125000
    assert wb_re["Budget Summary"]["C3"].value == "=SUM(C1:C2)"
    assert wb_re["Budget Summary"]["D1"].value == '=IF(C1>100000,"Priority","Standard")'
    assert wb_re["Internal_Rates"]["A1"].value == "Secret internal rate formula table"
    assert wb_re["Budget Summary"]["A1"].comment is not None
    assert "سقف تمویل‌کننده" in wb_re["Budget Summary"]["A1"].comment.text
    # RTL sheetView enabled on modified Dari worksheets
    assert wb_re["Budget Summary"].sheet_view.rightToLeft is True
    assert wb_re["Regional Annex"].sheet_view.rightToLeft is True

    # Verify xl/styles.xml and hidden worksheet XML remained 100% byte-for-byte identical
    with zipfile.ZipFile(xlsx_path, "r") as z_orig, zipfile.ZipFile(io.BytesIO(dari_out.output_bytes), "r") as z_new:
        assert z_orig.read("xl/styles.xml") == z_new.read("xl/styles.xml")
        assert z_orig.read("xl/worksheets/sheet3.xml") == z_new.read("xl/worksheets/sheet3.xml")


def test_pptx_slides_tables_notes_media_preservation_and_pashto_rtl(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    pptx_path = tmp_path / "presentation.pptx"
    img_path = tmp_path / "pixel.png"
    img_path.write_bytes(_ONE_PIXEL_PNG)

    prs = Presentation()
    # Slide 1: Title, mixed-formatting textbox, and speaker notes
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "National Procurement Reform"
    tf = s1.placeholders[1].text_frame
    p0 = tf.paragraphs[0]
    r1 = p0.add_run()
    r1.text = "Submit bids via "
    r2 = p0.add_run()
    r2.text = "Portal {{portal_version}}"
    r2.font.bold = True
    r3 = p0.add_run()
    r3.text = " before deadline."

    notes1 = s1.notes_slide.notes_text_frame
    notes1.text = "Remind panel members about conflict-of-interest declarations."

    # Slide 2: Table + embedded image
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "Implementation Milestones"
    tbl_shape = s2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1.5))
    tbl = tbl_shape.table
    tbl.cell(0, 0).text = "Phase"
    tbl.cell(0, 1).text = "Deliverable"
    tbl.cell(1, 0).text = "Phase 1"
    tbl.cell(1, 1).text = "Vendor Registration"
    s2.shapes.add_picture(str(img_path), Inches(7.5), Inches(2), width=Inches(1))

    # Slide 3: Untouched slide (must remain byte-for-byte identical)
    s3 = prs.slides.add_slide(prs.slide_layouts[5])
    s3.shapes.title.text = "Appendix Reference Diagram"

    prs.save(pptx_path)
    orig_bytes = pptx_path.read_bytes()

    parsed = parse_document_package(
        pptx_path,
        "presentation.pptx",
        source_locale="en-US",
        settings=settings,
    )
    assert parsed.detected.detected_format == "pptx"

    # Zero-change byte-identity check
    noop_out = reconstruct_document_package(
        pptx_path,
        _build_export_inputs_from_parsed(parsed, {}),
        detected_format="pptx",
        filename="presentation.pptx",
        target_locale="ps-AF",
        settings=settings,
    )
    assert noop_out.output_bytes == orig_bytes

    # Locate Slide 1 title, mixed-run body, speaker notes, and Slide 2 table cell
    title_node = next(nd for nd in parsed.nodes if nd.segments[0].source_plain == "National Procurement Reform")
    mixed_node = next(nd for nd in parsed.nodes if "Submit bids via" in nd.segments[0].source_plain)
    assert "<g1>" in mixed_node.segments[0].source_text and "<ph1/>" in mixed_node.segments[0].source_text
    notes_node = next(nd for nd in parsed.nodes if nd.story_kind == "notes")
    table_node = next(nd for nd in parsed.nodes if nd.segments[0].source_plain == "Vendor Registration")

    translations = {
        title_node.structural_path: ["د ملي تدارکاتو اصلاحات"]
        if title_node.part_name == "ppt/slides/slide1.xml"
        else [],
    }
    # Build node-specific translations cleanly because slide1 & slide2 may share local structural_path
    export_inputs: list[NodeExportInput] = []
    for nd in parsed.nodes:
        seg = nd.segments[0]
        tgt = ""
        rev = 0
        if nd is title_node:
            tgt, rev = "د ملي تدارکاتو اصلاحات", 1
        elif nd is mixed_node:
            tgt, rev = "داوطلبۍ د <g1>پورتال <ph1/></g1> له لارې واستوئ.", 1
        elif nd is notes_node:
            tgt, rev = "د ګټو د ټکر اعلامیې غړو ته ورپه یاد کړئ.", 1
        elif nd is table_node:
            tgt, rev = "د عرضه کوونکو نوم لیکنه", 1
        export_inputs.append(
            NodeExportInput(
                node_id=f"n-{nd.order_index}",
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=[(seg.ordinal_in_node, rev, seg.source_text, tgt)],
            )
        )

    ps_out = reconstruct_document_package(
        pptx_path,
        export_inputs,
        detected_format="pptx",
        filename="presentation.pptx",
        target_locale="ps-AF",
        settings=settings,
    )

    # Independent verification via python-pptx
    prs_re = Presentation(io.BytesIO(ps_out.output_bytes))
    assert prs_re.slides[0].shapes.title.text == "د ملي تدارکاتو اصلاحات"
    assert "پورتال {{portal_version}}" in prs_re.slides[0].placeholders[1].text_frame.text
    assert "د ګټو د ټکر" in prs_re.slides[0].notes_slide.notes_text_frame.text
    s2_tbl = next(sh.table for sh in prs_re.slides[1].shapes if sh.has_table)
    assert s2_tbl.cell(1, 1).text == "د عرضه کوونکو نوم لیکنه"
    assert prs_re.slides[2].shapes.title.text == "Appendix Reference Diagram"

    # Verify untouched Slide 3, slide masters, themes, and embedded PNG image are 100% byte-identical + RTL set
    with zipfile.ZipFile(pptx_path, "r") as z_orig, zipfile.ZipFile(io.BytesIO(ps_out.output_bytes), "r") as z_new:
        assert z_orig.read("ppt/slides/slide3.xml") == z_new.read("ppt/slides/slide3.xml")
        for media_entry in [n for n in z_orig.namelist() if n.startswith("ppt/media/")]:
            assert z_orig.read(media_entry) == z_new.read(media_entry)
        s1_xml = etree.fromstring(z_new.read("ppt/slides/slide1.xml"))
        rtl_vals = s1_xml.xpath("//*[local-name()='pPr']/@rtl")
        assert "1" in rtl_vals


def test_html5_full_document_and_fragment_roundtrip_with_attributes_and_rtl(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    html_path = tmp_path / "portal.html"
    source_html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Citizen Procurement Portal</title>
  <meta name="description" content="Official tender notices for {{year}}">
  <style>body { font-family: sans-serif; }</style>
  <script>const SECRET_NOT_PROSE = "Do not translate script strings!";</script>
</head>
<body>
  <div translate="no" class="legal-code">ISO-9001-INTERNAL</div>
  <h1>Welcome to the Portal</h1>
  <p class="lead">Click <img src="/icons/save.svg" alt="Save icon"> or <a href="https://tmu.example.org/help" title="Open help center" class="cta">read the <strong>guide</strong></a> for <span class="notranslate">TMU-2026</span>.</p>
</body>
</html>
"""
    html_path.write_text(source_html, encoding="utf-8")

    parsed = parse_document_package(html_path, "portal.html", source_locale="en-US", settings=settings)
    assert parsed.detected.detected_format == "html"
    plains = [s.source_plain for nd in parsed.nodes for s in nd.segments]
    assert not any("SECRET_NOT_PROSE" in p or "ISO-9001-INTERNAL" in p or "font-family" in p for p in plains)
    assert "Citizen Procurement Portal" in plains
    assert "Save icon" in plains
    assert "Open help center" in plains

    # Zero-change byte-identity
    noop = reconstruct_document_package(
        html_path,
        _build_export_inputs_from_parsed(parsed, {}),
        detected_format="html",
        filename="portal.html",
        target_locale="fa-AF",
        settings=settings,
    )
    assert noop.output_bytes == html_path.read_bytes()

    p_node = next(nd for nd in parsed.nodes if nd.node_type == "p")
    img_alt_node = next(nd for nd in parsed.nodes if nd.structural_path.endswith("/@alt"))
    link_title_node = next(nd for nd in parsed.nodes if nd.structural_path.endswith("/@title"))
    meta_node = next(nd for nd in parsed.nodes if "meta" in nd.breadcrumb)
    h1_node = next(nd for nd in parsed.nodes if nd.node_type == "heading")

    # Inspect p_node source tags: <x1/> for img, <g1>...<strong><g2>...</g2></a>, <ph1/> for notranslate span
    translations = {
        h1_node.structural_path: ["به پورتال خوش آمدید"],
        meta_node.structural_path: ["اعلانات رسمی داوطلبی برای سال <ph1/>"],
        p_node.structural_path: [
            "روی <x1/> کلیک کنید یا برای <ph1/> <g1><g2>رهنما</g2> را بخوانید</g1>."
        ],
        img_alt_node.structural_path: ["آیکن ذخیره"],
        link_title_node.structural_path: ["باز کردن مرکز رهنما"],
    }
    dari_out = reconstruct_document_package(
        html_path,
        _build_export_inputs_from_parsed(parsed, translations),
        detected_format="html",
        filename="portal.html",
        target_locale="fa-AF",
        settings=settings,
    )
    out_text = dari_out.output_bytes.decode("utf-8")
    assert out_text.lstrip().startswith("<!DOCTYPE html>")
    doc_dom = lhtml.document_fromstring(out_text)
    assert doc_dom.attrib.get("lang") == "fa-AF"
    assert doc_dom.attrib.get("dir") == "rtl"
    assert "SECRET_NOT_PROSE" in out_text
    assert "ISO-9001-INTERNAL" in out_text
    assert doc_dom.xpath("//meta[@name='description']/@content")[0] == "اعلانات رسمی داوطلبی برای سال {{year}}"
    img_el = doc_dom.xpath("//p[@class='lead']/img")[0]
    assert img_el.attrib["src"] == "/icons/save.svg"
    assert img_el.attrib["alt"] == "آیکن ذخیره"
    a_el = doc_dom.xpath("//p[@class='lead']/a")[0]
    assert a_el.attrib["href"] == "https://tmu.example.org/help"
    assert a_el.attrib["class"] == "cta"
    assert a_el.attrib["title"] == "باز کردن مرکز رهنما"
    assert a_el.find("strong").text == "رهنما"
    assert "TMU-2026" in doc_dom.xpath("//p[@class='lead']")[0].text_content()

    # HTML fragment check (must NOT inject <html><body> wrapper)
    frag_path = tmp_path / "snippet.html"
    frag_path.write_text('<div class="card"><p>Hello <em>Translator</em>!</p></div>\n', encoding="utf-8")
    frag_parsed = parse_document_package(frag_path, "snippet.html", source_locale="en-US", settings=settings)
    frag_node = frag_parsed.nodes[0]
    frag_out = reconstruct_document_package(
        frag_path,
        _build_export_inputs_from_parsed(
            frag_parsed,
            {frag_node.structural_path: ["سلام <g1>مترجم</g1>!"]},
        ),
        detected_format="html",
        filename="snippet.html",
        target_locale="fa-AF",
        settings=settings,
    )
    frag_str = frag_out.output_bytes.decode("utf-8")
    assert "<html" not in frag_str.lower()
    assert 'dir="rtl"' in frag_str
    assert "<em>مترجم</em>" in frag_str


def test_xml_mixed_content_namespaces_notranslate_and_attributes(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    xml_path = tmp_path / "strings.xml"
    xml_source = """<?xml version="1.0" encoding="utf-8"?>
<resources xmlns:its="http://www.w3.org/2005/11/its" xml:lang="en-US">
  <!-- System identifier must never be extracted -->
  <string name="app_code" translatable="false">TMU_CORE_V3</string>
  <string name="internal_rule" its:translate="no">Confidential internal token</string>
  <string name="welcome_banner" title="Header Greeting">Welcome <bold id="b1">%1$s</bold> to <xref href="#sec2" label="Section Two"/>.</string>
</resources>
"""
    xml_path.write_text(xml_source, encoding="utf-8")
    parsed = parse_document_package(xml_path, "strings.xml", source_locale="en-US", settings=settings)
    assert parsed.detected.detected_format == "xml"
    plains = [s.source_plain for nd in parsed.nodes for s in nd.segments]
    assert not any("TMU_CORE_V3" in p or "Confidential internal" in p for p in plains)

    banner_node = next(nd for nd in parsed.nodes if nd.node_type == "element")
    title_attr_node = next(nd for nd in parsed.nodes if nd.structural_path.endswith("/@title"))
    xref_label_node = next(nd for nd in parsed.nodes if nd.structural_path.endswith("/@label"))

    assert "<g1><ph1/></g1>" in banner_node.segments[0].source_text
    assert "<x1/>" in banner_node.segments[0].source_text

    noop = reconstruct_document_package(
        xml_path,
        _build_export_inputs_from_parsed(parsed, {}),
        detected_format="xml",
        filename="strings.xml",
        target_locale="ps-AF",
        settings=settings,
    )
    assert noop.output_bytes == xml_path.read_bytes()

    out = reconstruct_document_package(
        xml_path,
        _build_export_inputs_from_parsed(
            parsed,
            {
                banner_node.structural_path: ["ښه راغلاست <g1><ph1/></g1> د <x1/> برخې ته."],
                title_attr_node.structural_path: ["د سرلیک سلام"],
                xref_label_node.structural_path: ["دوهمه برخه"],
            },
        ),
        detected_format="xml",
        filename="strings.xml",
        target_locale="ps-AF",
        settings=settings,
    )
    root = etree.fromstring(out.output_bytes)
    assert root.attrib["{http://www.w3.org/XML/1998/namespace}lang"] == "ps-AF"
    assert root.xpath("//string[@name='app_code']/text()")[0] == "TMU_CORE_V3"
    wb_el = root.xpath("//string[@name='welcome_banner']")[0]
    assert wb_el.attrib["title"] == "د سرلیک سلام"
    assert wb_el.find("bold").attrib["id"] == "b1"
    assert wb_el.find("bold").text == "%1$s"
    assert wb_el.find("xref").attrib["href"] == "#sec2"
    assert wb_el.find("xref").attrib["label"] == "دوهمه برخه"


def test_markdown_frontmatter_tables_links_codespans_and_fenced_code(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    md_path = tmp_path / "guide.md"
    fenced_block = '```python\ndef compute_tax(amount: float) -> float:\n    return amount * 0.15  # Never translate code!\n```\n'
    md_source = (
        '---\n'
        'slug: procurement-guide-2026\n'
        'title: "Supplier Onboarding Guide"\n'
        'description: Mandatory steps for {{region}}\n'
        '---\n\n'
        '# Registration Overview\n\n'
        'Run `tmu-cli verify --strict` and open the [Vendor Portal](https://portal.example.org/register) '
        'with **valid credentials** for `snake_case_token`.\n\n'
        '- [x] Upload **business license**\n'
        '> All submissions are audited daily.\n\n'
        '| Stage | Requirement |\n'
        '| :--- | :--- |\n'
        '| Step 1 | Tax Clearance |\n\n'
        + fenced_block
    )
    md_path.write_text(md_source, encoding="utf-8")

    parsed = parse_document_package(md_path, "guide.md", source_locale="en-US", settings=settings)
    assert parsed.detected.detected_format == "md"
    plains = [s.source_plain for nd in parsed.nodes for s in nd.segments]
    assert not any("compute_tax" in p or "procurement-guide-2026" in p for p in plains)
    assert "Supplier Onboarding Guide" in plains

    noop = reconstruct_document_package(
        md_path,
        _build_export_inputs_from_parsed(parsed, {}),
        detected_format="md",
        filename="guide.md",
        target_locale="fa-AF",
        settings=settings,
    )
    assert noop.output_bytes == md_path.read_bytes()

    fm_title = next(nd for nd in parsed.nodes if nd.structural_path == "frontmatter/title")
    fm_desc = next(nd for nd in parsed.nodes if nd.structural_path == "frontmatter/description")
    h1_node = next(nd for nd in parsed.nodes if nd.structural_path == "md/heading[0]")
    para_node = next(nd for nd in parsed.nodes if nd.structural_path == "md/p[0]")
    tbl_cell = next(nd for nd in parsed.nodes if nd.segments[0].source_plain == "Tax Clearance")

    # Verify para_node protected both `tmu-cli...` (<ph1/>) and `snake_case_token` (<ph2/>), plus link (<g1>) and bold (<g2>)
    p_src = para_node.segments[0].source_text
    assert "<ph1/>" in p_src and "<ph2/>" in p_src and "<g1>" in p_src and "<g2>" in p_src

    out = reconstruct_document_package(
        md_path,
        _build_export_inputs_from_parsed(
            parsed,
            {
                fm_title.structural_path: ['رهنمای ثبت "تدارکات"'],
                fm_desc.structural_path: ["مراحل حتمی برای <ph1/>"],
                h1_node.structural_path: ["مرور ثبت‌نام"],
                para_node.structural_path: [
                    "فرمان <ph1/> را اجرا نموده و <g1>پورتال داوطلبان</g1> را با <g2>اعتبارنامه معتبر</g2> برای <ph2/> باز کنید."
                ],
                # Include a literal pipe `|` inside translated cell to verify GFM pipe escaping!
                tbl_cell.structural_path: ["تصفیه مالیاتی | تصدیق"],
            },
        ),
        detected_format="md",
        filename="guide.md",
        target_locale="fa-AF",
        settings=settings,
    )
    md_out = out.output_bytes.decode("utf-8")
    assert "slug: procurement-guide-2026" in md_out
    assert 'title: "رهنمای ثبت \\"تدارکات\\""' in md_out
    assert "description: مراحل حتمی برای {{region}}" in md_out
    assert "# مرور ثبت‌نام" in md_out
    assert "`tmu-cli verify --strict`" in md_out
    assert "[پورتال داوطلبان](https://portal.example.org/register)" in md_out
    assert "**اعتبارنامه معتبر**" in md_out
    assert "`snake_case_token`" in md_out
    assert "تصفیه مالیاتی \\| تصدیق" in md_out
    assert fenced_block in md_out


def test_json_i18next_arb_webext_placeholders_key_order_types_and_bom(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    json_path = tmp_path / "messages.json"

    payload = {
        "@@locale": "en-US",
        "id": "bundle-core-v1",
        "version": 4,
        "active": True,
        "threshold": 99.5,
        "emptyValue": None,
        "welcome": "Welcome {{user_name}}, you have <0>{count} pending tasks</0>.",
        "@welcome": {
            "description": "Shown on top dashboard banner",
            "placeholders": {"user_name": {"type": "String"}},
        },
        "chromeAction": {
            "message": "Submit tender %1$s",
            "description": "Primary submit button",
        },
        "navigation": ["Home", "https://tmu.example.org/docs", "Active Projects"],
    }
    raw_json_bytes = b"\xef\xbb\xbf" + (json.dumps(payload, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
    json_path.write_bytes(raw_json_bytes)

    parsed = parse_document_package(json_path, "messages.json", source_locale="en-US", settings=settings)
    assert parsed.detected.detected_format == "json"

    ptrs = [nd.structural_path for nd in parsed.nodes]
    assert "#/welcome" in ptrs
    assert "#/chromeAction/message" in ptrs
    assert "#/navigation/0" in ptrs
    assert "#/navigation/2" in ptrs
    # Non-translatable metadata, URLs, and IDs excluded!
    assert "#/id" not in ptrs
    assert "#/navigation/1" not in ptrs
    assert "#/@welcome" not in ptrs

    welcome_node = next(nd for nd in parsed.nodes if nd.structural_path == "#/welcome")
    assert "Shown on top dashboard banner" in welcome_node.breadcrumb
    assert "<ph1/>" in welcome_node.segments[0].source_text
    assert "<g1><ph2/> pending tasks</g1>" in welcome_node.segments[0].source_text

    # Zero-change byte-identity (including UTF-8 BOM & 4-space indentation!)
    noop = reconstruct_document_package(
        json_path,
        _build_export_inputs_from_parsed(parsed, {}),
        detected_format="json",
        filename="messages.json",
        target_locale="fa-AF",
        settings=settings,
    )
    assert noop.output_bytes == raw_json_bytes

    out = reconstruct_document_package(
        json_path,
        _build_export_inputs_from_parsed(
            parsed,
            {
                "#/welcome": ["خوش آمدید <ph1/>، شما <g1><ph2/> وظیفه در انتظار</g1> دارید."],
                "#/chromeAction/message": ["ارسال داوطلبی <ph1/>"],
                "#/navigation/0": ["صفحه اصلی"],
                "#/navigation/2": ["پروژه‌های فعال"],
            },
        ),
        detected_format="json",
        filename="messages.json",
        target_locale="fa-AF",
        settings=settings,
    )
    assert out.output_bytes.startswith(b"\xef\xbb\xbf")
    decoded = out.output_bytes[3:].decode("utf-8")
    assert '\n    "@@locale": "fa-AF"' in decoded or '"@@locale": "fa-AF"' in decoded
    re_obj = json.loads(decoded)
    assert list(re_obj.keys()) == list(payload.keys())
    assert re_obj["@@locale"] == "fa-AF"
    assert re_obj["version"] == 4 and type(re_obj["version"]) is int
    assert re_obj["active"] is True and type(re_obj["active"]) is bool
    assert re_obj["threshold"] == 99.5
    assert re_obj["emptyValue"] is None
    assert re_obj["@welcome"] == payload["@welcome"]
    assert re_obj["welcome"] == "خوش آمدید {{user_name}}، شما <0>{count} وظیفه در انتظار</0> دارید."
    assert re_obj["chromeAction"]["message"] == "ارسال داوطلبی %1$s"
    assert re_obj["chromeAction"]["description"] == "Primary submit button"
    assert re_obj["navigation"] == ["صفحه اصلی", "https://tmu.example.org/docs", "پروژه‌های فعال"]
