"""Editable Reflowed Translated-DOCX Output Tier for PDF Sources (`Report §10.4`).

Builds a brand-new, clean, editable WordprocessingML (`.docx`) deliverable from canonical
PDF `DocumentNode` + `Segment` translations while keeping the uploaded source PDF immutable:
- Explicitly tagged as `export_format = 'pdf_translated_docx'` (never disguised as a native PDF
  or lossless OOXML skeleton round-trip).
- Preserves source PDF page transitions (`<w:br w:type="page"/>` + unobtrusive source page markers),
  heading hierarchy (`Heading 1`..`Heading 3`), paragraphs, list items, inline bold/italic runs
  (`<gN>...</gN>`), protected placeholders (`<phN/>`), and structurally evidenced bordered tables
  (reporting limitations honestly rather than inventing unverified tables).
- Applies full WordprocessingML RTL properties (`<w:bidi/>`, `<w:rtl/>`, `<w:bidiVisual/>`,
  complex-script `w:cs` fonts, and `w:lang w:bidi`) for Dari (`fa-AF`), Pashto (`ps-AF`), and Arabic (`ar`).
- Validates every generated `.docx` through strict OPC/XML/relationship/`[Content_Types].xml`
  checks AND a `python-docx` round-trip open check.
"""

from __future__ import annotations

import hashlib
import io
import posixpath
import unicodedata
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import is_rtl_locale
from app.domain.tags import (
    AstNode,
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    TagSpec,
    parse_tagged_text_to_ast,
    render_plain_text,
    validate_target_tags,
)
from app.filters.base import DocumentExportSummary, NodeExportInput
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.docx.constants import CT_NS, PKG_REL_NS, W
from app.security.archive_guard import safe_xml_fromstring
from app.security.pdf_guard import validate_pdf_document_safety


def _deserialize_tag_registry(raw_reg: dict[str, Any]) -> dict[str, TagSpec]:
    out: dict[str, TagSpec] = {}
    for code, spec_d in (raw_reg or {}).items():
        out[code] = TagSpec(
            tag_code=str(spec_d.get("tag_code") or code),
            kind=str(spec_d.get("kind") or "placeholder"),
            pair_code=spec_d.get("pair_code"),
            display_label=str(spec_d.get("display_label") or code),
            native_ref=dict(spec_d.get("native_ref") or {}),
            protected_text=spec_d.get("protected_text"),
        )
    return out


def _contains_rtl_script(text: str) -> bool:
    return any(unicodedata.bidirectional(ch) in {"R", "AL"} for ch in text)


def _apply_rtl_paragraph_xml(paragraph: Any, target_locale: str) -> None:
    """Mark a WordprocessingML paragraph as logical BiDi RTL (`<w:bidi/>`)."""
    p_pr = paragraph._p.get_or_add_pPr()
    if p_pr.find(qn("w:bidi")) is None:
        p_pr.append(OxmlElement("w:bidi"))


def _apply_run_font_and_rtl(
    run: Any,
    *,
    font_family: str,
    font_size_pt: float | None,
    bold: bool,
    italic: bool,
    is_rtl: bool,
    target_locale: str,
    muted_gray: bool = False,
) -> None:
    run.font.name = font_family
    if font_size_pt is not None:
        run.font.size = Pt(font_size_pt)
    if bold:
        run.bold = True
    if italic:
        run.italic = True
    if muted_gray:
        run.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.append(r_fonts)
    r_fonts.set(qn("w:ascii"), font_family)
    r_fonts.set(qn("w:hAnsi"), font_family)
    r_fonts.set(qn("w:cs"), font_family)

    if is_rtl:
        if r_pr.find(qn("w:rtl")) is None:
            r_pr.append(OxmlElement("w:rtl"))
        lang_el = r_pr.find(qn("w:lang"))
        if lang_el is None:
            lang_el = OxmlElement("w:lang")
            r_pr.append(lang_el)
        lang_el.set(qn("w:bidi"), target_locale or "fa-AF")


def _apply_rtl_table_xml(table: Any) -> None:
    tbl_pr = table._tbl.tblPr
    if tbl_pr is not None and tbl_pr.find(qn("w:bidiVisual")) is None:
        tbl_pr.append(OxmlElement("w:bidiVisual"))


def _emit_ast_runs_into_paragraph(
    paragraph: Any,
    nodes: list[AstNode],
    tag_registry: dict[str, TagSpec],
    *,
    font_family: str,
    font_size_pt: float | None,
    inh_bold: bool,
    inh_italic: bool,
    is_rtl: bool,
    target_locale: str,
) -> None:
    for ast_node in nodes:
        if isinstance(ast_node, AstTextNode):
            if not ast_node.text:
                continue
            r = paragraph.add_run(ast_node.text)
            _apply_run_font_and_rtl(
                r,
                font_family=font_family,
                font_size_pt=font_size_pt,
                bold=inh_bold,
                italic=inh_italic,
                is_rtl=is_rtl or _contains_rtl_script(ast_node.text),
                target_locale=target_locale,
            )
        elif isinstance(ast_node, AstStandaloneNode):
            spec = tag_registry.get(ast_node.tag_code)
            lit = (spec.protected_text if spec and spec.protected_text is not None else "")
            if lit:
                r = paragraph.add_run(lit)
                _apply_run_font_and_rtl(
                    r,
                    font_family=font_family,
                    font_size_pt=font_size_pt,
                    bold=inh_bold,
                    italic=inh_italic,
                    is_rtl=is_rtl or _contains_rtl_script(lit),
                    target_locale=target_locale,
                )
        elif isinstance(ast_node, AstPairNode):
            spec = tag_registry.get(ast_node.tag_code)
            nref = spec.native_ref if spec else {}
            child_bold = inh_bold or bool(nref.get("bold"))
            child_italic = inh_italic or bool(nref.get("italic"))
            _emit_ast_runs_into_paragraph(
                paragraph,
                ast_node.children,
                tag_registry,
                font_family=font_family,
                font_size_pt=font_size_pt,
                inh_bold=child_bold,
                inh_italic=child_italic,
                is_rtl=is_rtl,
                target_locale=target_locale,
            )


def _reassemble_node_tagged_and_plain(
    nd: NodeExportInput,
    tag_registry: dict[str, TagSpec],
) -> tuple[list[AstNode], str, bool]:
    """Validate and assemble all segments of a PDF `DocumentNode` into AST runs + plain text."""
    glue_by_ord: dict[int, str] = {}
    for g in nd.locator_json.get("glue_plan") or []:
        glue_by_ord[int(g.get("ordinal_in_node", 0))] = str(g.get("following_glue", ""))

    combined_tagged_parts: list[str] = []
    any_translated = False

    ordered_segs = sorted(nd.segments, key=lambda item: item[0])
    for idx, (ord_in_node, rev_no, src_tagged, tgt_tagged) in enumerate(ordered_segs):
        use_tgt = rev_no > 0 and bool(tgt_tagged.strip())
        chosen_tagged = tgt_tagged if use_tgt else src_tagged
        if use_tgt:
            any_translated = True
            src_specs = [
                spec
                for code, spec in tag_registry.items()
                if f"<{code}>" in src_tagged or f"<{code}/>" in src_tagged
            ]
            # Validate paired/standalone tag integrity against source segment
            expanded_specs: list[TagSpec] = []
            for sp in src_specs:
                if sp.kind == "open" or sp.tag_code.startswith("g"):
                    expanded_specs.append(
                        TagSpec(
                            tag_code=sp.tag_code,
                            kind="open",
                            pair_code=sp.tag_code,
                            display_label=sp.display_label,
                            native_ref=sp.native_ref,
                        )
                    )
                    expanded_specs.append(
                        TagSpec(
                            tag_code=sp.tag_code,
                            kind="close",
                            pair_code=sp.tag_code,
                            display_label=sp.display_label,
                            native_ref=sp.native_ref,
                        )
                    )
                else:
                    expanded_specs.append(sp)
            tag_errors = validate_target_tags(expanded_specs, chosen_tagged)
            if tag_errors:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"Cannot export PDF node '{nd.structural_path}': invalid inline tags ({tag_errors[0]}).",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    http_status=422,
                )

        combined_tagged_parts.append(chosen_tagged)
        glue = glue_by_ord.get(ord_in_node, " " if idx + 1 < len(ordered_segs) else "")
        if idx + 1 < len(ordered_segs):
            combined_tagged_parts.append(glue if glue else " ")

    full_tagged = "".join(combined_tagged_parts).strip()
    ast_nodes, ast_issues = parse_tagged_text_to_ast(full_tagged)
    if ast_nodes is None or any(i.severity == "error" for i in ast_issues):
        err_msg = ast_issues[0].message if ast_issues else "Malformed inline tag AST."
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            f"Cannot export PDF node '{nd.structural_path}': {err_msg}",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            http_status=422,
        )
    plain = render_plain_text(full_tagged, tag_registry).strip()
    return ast_nodes, plain, any_translated


def _resolve_opc_target(rels_part_name: str, target_href: str) -> str:
    if target_href.startswith("/"):
        return posixpath.normpath(target_href.lstrip("/"))
    rels_dir = posixpath.dirname(rels_part_name)
    owner_dir = posixpath.dirname(rels_dir)
    joined = posixpath.join(owner_dir, target_href) if owner_dir else target_href
    return posixpath.normpath(joined)


def validate_generated_translated_docx(
    *,
    docx_bytes: bytes,
    expected_snippets: list[str],
    settings: Settings,
) -> dict[str, Any]:
    """Validate OPC/ZIP/XML/relationship/`[Content_Types].xml` AND `python-docx` open integrity."""
    errors: list[str] = []
    xml_parts_checked = 0
    rels_checked = 0

    try:
        zf = zipfile.ZipFile(io.BytesIO(docx_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            f"Generated Translated-DOCX failed ZIP archive check: {exc}",
            stage=ProcessingStage.PACKAGE_VALIDATE,
        ) from exc

    with zf:
        bad_crc = zf.testzip()
        if bad_crc is not None:
            errors.append(f"Corrupt ZIP CRC in '{bad_crc}'.")

        names = {i.filename for i in zf.infolist() if not i.is_dir()}
        for req in ("[Content_Types].xml", "_rels/.rels", "word/document.xml"):
            if req not in names:
                errors.append(f"Missing required OOXML part '{req}'.")

        parsed_roots: dict[str, etree._Element] = {}
        for name in sorted(names):
            raw = zf.read(name)
            if name.endswith((".xml", ".rels")):
                try:
                    parsed_roots[name] = safe_xml_fromstring(
                        raw,
                        name,
                        max_bytes=settings.max_single_xml_bytes,
                        max_depth=settings.max_xml_depth,
                    )
                    xml_parts_checked += 1
                except CatDomainError as exc:
                    errors.append(f"XML validation error in '{name}': {exc.message}")

        for name, root in parsed_roots.items():
            if not name.endswith(".rels"):
                continue
            for rel in root.findall(f"{{{PKG_REL_NS}}}Relationship"):
                rels_checked += 1
                tmode = (rel.attrib.get("TargetMode") or "Internal").strip()
                target = (rel.attrib.get("Target") or "").strip()
                if tmode.lower() == "external" or not target or target.startswith("#"):
                    continue
                resolved = _resolve_opc_target(name, target.split("#")[0])
                if resolved not in names:
                    errors.append(
                        f"Broken OPC relationship in '{name}': target '{resolved}' missing."
                    )

        ct_root = parsed_roots.get("[Content_Types].xml")
        if ct_root is not None:
            defaults = {
                (el.attrib.get("Extension") or "").lower()
                for el in ct_root.findall(f"{{{CT_NS}}}Default")
            }
            overrides = {
                (el.attrib.get("PartName") or "").lstrip("/")
                for el in ct_root.findall(f"{{{CT_NS}}}Override")
            }
            for name in sorted(names):
                if name == "[Content_Types].xml":
                    continue
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                if name not in overrides and ext not in defaults:
                    errors.append(f"Entry '{name}' lacks [Content_Types].xml declaration.")

        doc_root = parsed_roots.get("word/document.xml")
        full_doc_text = (
            "".join(t.text or "" for t in doc_root.iter(W + "t"))
            if doc_root is not None
            else ""
        )
        for snip in expected_snippets[:25]:
            if snip and snip not in full_doc_text:
                errors.append(f"Expected text snippet '{snip[:28]}' missing from word/document.xml.")

    # Secondary structural validation via python-docx open
    try:
        reopened = docx.Document(io.BytesIO(docx_bytes))
        para_count = len(reopened.paragraphs)
        table_count = len(reopened.tables)
    except Exception as exc:
        errors.append(f"python-docx failed to reopen generated Translated-DOCX: {exc}")
        para_count = 0
        table_count = 0

    if errors:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            "Generated Translated-DOCX failed post-export OOXML validation: " + "; ".join(errors[:5]),
            stage=ProcessingStage.PACKAGE_VALIDATE,
            diagnostics={"errors": errors},
        )

    return {
        "valid": True,
        "validator": "translated-docx-opc-and-python-docx-v1",
        "python_docx_roundtrip_ok": True,
        "xml_parts_checked": xml_parts_checked,
        "checked_xml_parts": xml_parts_checked,
        "relationships_checked": rels_checked,
        "paragraphs_emitted": para_count,
        "tables_emitted": table_count,
    }


def build_translated_docx_from_pdf(
    source_pdf_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Build and validate an editable reflowed Translated-DOCX deliverable from PDF nodes."""
    # Verify source PDF remains intact & uncorrupted without modifying it
    pdf_summary = validate_pdf_document_safety(source_pdf_path, filename, settings)
    source_sha256 = hashlib.sha256(source_pdf_path.read_bytes()).hexdigest()

    target_is_rtl = is_rtl_locale(target_locale)
    base_font = "DejaVu Sans"

    doc = docx.Document()
    doc.core_properties.title = f"{filename} ({target_locale} — Translated DOCX from PDF)"
    doc.core_properties.comments = (
        "Editable reflowed Word (.docx) deliverable generated from PDF source by TMU CAT Studio. "
        "Not a pixel-identical replica of original PDF page geometry."
    )

    # Configure default Normal style font + page orientation from Page 1
    normal_style = doc.styles["Normal"]
    normal_style.font.name = base_font
    normal_style.font.size = Pt(11)

    if pdf_summary.pages:
        p1 = pdf_summary.pages[0]
        sec0 = doc.sections[0]
        if p1.width_pt > p1.height_pt * 1.08:
            sec0.page_width = Inches(11.69)
            sec0.page_height = Inches(8.27)
        else:
            sec0.page_width = Inches(8.27)
            sec0.page_height = Inches(11.69)
        sec0.top_margin = Inches(0.8)
        sec0.bottom_margin = Inches(0.8)
        sec0.left_margin = Inches(0.85)
        sec0.right_margin = Inches(0.85)

        # Unobtrusive provenance header
        hdr_p = sec0.header.paragraphs[0]
        hdr_text = f"TMU CAT Studio · Editable Translated-DOCX from '{filename}' ({pdf_summary.page_count} PDF page(s))"
        hdr_run = hdr_p.add_run(hdr_text)
        _apply_run_font_and_rtl(
            hdr_run,
            font_family=base_font,
            font_size_pt=8.0,
            bold=False,
            italic=False,
            is_rtl=False,
            target_locale=target_locale,
            muted_gray=True,
        )

    # Group nodes by 1-based PDF page_number preserving order
    nodes_by_page: dict[int, list[NodeExportInput]] = defaultdict(list)
    for nd in export_nodes:
        p_no = int(nd.locator_json.get("page_number") or 1)
        nodes_by_page[p_no].append(nd)

    limitations: list[str] = [
        "Deliverable is an editable reflowed Word (.docx) document, not a fixed-coordinate replica of the source PDF.",
    ]
    saw_ocr_blocks = False
    reconstructed_count = 0
    tables_built = 0
    expected_snippets: list[str] = []

    sorted_page_numbers = sorted(nodes_by_page.keys())
    for p_idx_pos, page_no in enumerate(sorted_page_numbers):
        if p_idx_pos > 0:
            doc.add_page_break()

        page_nodes = nodes_by_page[page_no]
        page_methods = {
            str(n.locator_json.get("page_extraction_method") or n.locator_json.get("extraction_source") or "native")
            for n in page_nodes
        }
        method_label = "Hybrid" if "hybrid" in page_methods else ("OCR" if "ocr" in page_methods else "Native")
        if "ocr" in page_methods or "hybrid" in page_methods:
            saw_ocr_blocks = True

        # Unobtrusive source PDF page reference banner
        marker_p = doc.add_paragraph()
        marker_p.paragraph_format.space_before = Pt(0)
        marker_p.paragraph_format.space_after = Pt(4)
        m_run = marker_p.add_run(f"[Source PDF — Page {page_no} of {pdf_summary.page_count} · {method_label}]")
        _apply_run_font_and_rtl(
            m_run,
            font_family=base_font,
            font_size_pt=8.0,
            bold=False,
            italic=True,
            is_rtl=False,
            target_locale=target_locale,
            muted_gray=True,
        )

        # Render nodes in exact page order, grouping contiguous cells belonging to the same table_index
        cursor = 0
        while cursor < len(page_nodes):
            nd = page_nodes[cursor]
            loc = nd.locator_json or {}
            if loc.get("in_table"):
                t_idx = int(loc.get("table_index", 0))
                tbl_group: list[NodeExportInput] = []
                while cursor < len(page_nodes):
                    cand = page_nodes[cursor]
                    cloc = cand.locator_json or {}
                    if cloc.get("in_table") and int(cloc.get("table_index", -1)) == t_idx:
                        tbl_group.append(cand)
                        cursor += 1
                    else:
                        break

                max_r = max(int(x.locator_json.get("row_index", 0)) for x in tbl_group) + 1
                max_c = max(int(x.locator_json.get("cell_index", 0)) for x in tbl_group) + 1
                num_rows = max(max_r, int(tbl_group[0].locator_json.get("num_rows") or max_r))
                num_cols = max(max_c, int(tbl_group[0].locator_json.get("num_cols") or max_c))

                w_tbl = doc.add_table(rows=num_rows, cols=num_cols)
                w_tbl.style = "Table Grid"
                if target_is_rtl:
                    _apply_rtl_table_xml(w_tbl)

                for cell_nd in tbl_group:
                    cloc = cell_nd.locator_json or {}
                    r_i = min(num_rows - 1, max(0, int(cloc.get("row_index", 0))))
                    c_i = min(num_cols - 1, max(0, int(cloc.get("cell_index", 0))))
                    tag_reg = _deserialize_tag_registry(cloc.get("tag_registry") or {})
                    ast_runs, plain_txt, any_tr = _reassemble_node_tagged_and_plain(cell_nd, tag_reg)
                    cell_obj = w_tbl.cell(r_i, c_i)
                    cell_p = cell_obj.paragraphs[0]
                    is_node_rtl = target_is_rtl or _contains_rtl_script(plain_txt)
                    if is_node_rtl:
                        _apply_rtl_paragraph_xml(cell_p, target_locale)
                    _emit_ast_runs_into_paragraph(
                        cell_p,
                        ast_runs,
                        tag_reg,
                        font_family=base_font,
                        font_size_pt=10.0,
                        inh_bold=(r_i == 0 or bool(cloc.get("bold"))),
                        inh_italic=bool(cloc.get("italic")),
                        is_rtl=is_node_rtl,
                        target_locale=target_locale,
                    )
                    if any_tr:
                        reconstructed_count += 1
                    if plain_txt:
                        expected_snippets.append(plain_txt[:32])

                tables_built += 1
                spacer = doc.add_paragraph()
                spacer.paragraph_format.space_after = Pt(3)
                continue

            # Non-table block: heading, list_item, or body paragraph
            tag_reg = _deserialize_tag_registry(loc.get("tag_registry") or {})
            ast_runs, plain_txt, any_tr = _reassemble_node_tagged_and_plain(nd, tag_reg)
            b_kind = str(loc.get("block_kind") or "paragraph")
            is_node_rtl = target_is_rtl or _contains_rtl_script(plain_txt)

            if b_kind == "heading":
                hlvl = min(3, max(1, int(loc.get("heading_level") or 1)))
                p = doc.add_heading(level=hlvl)
                f_sz = 16.0 if hlvl == 1 else (13.5 if hlvl == 2 else 12.0)
                inh_b = True
            elif b_kind == "list_item":
                p = doc.add_paragraph(style="List Bullet")
                f_sz = 11.0
                inh_b = bool(loc.get("bold"))
            else:
                p = doc.add_paragraph()
                f_sz = 11.0
                inh_b = bool(loc.get("bold"))

            p.paragraph_format.space_after = Pt(6)
            if is_node_rtl:
                _apply_rtl_paragraph_xml(p, target_locale)

            _emit_ast_runs_into_paragraph(
                p,
                ast_runs,
                tag_reg,
                font_family=base_font,
                font_size_pt=f_sz,
                inh_bold=inh_b,
                inh_italic=bool(loc.get("italic")),
                is_rtl=is_node_rtl,
                target_locale=target_locale,
            )
            if any_tr:
                reconstructed_count += 1
            if plain_txt:
                expected_snippets.append(plain_txt[:32])
            cursor += 1

    if saw_ocr_blocks:
        limitations.append(
            "One or more pages were extracted via Tesseract OCR; font styling and borderless column/table structure on scanned pages are reflowed linearly."
        )
    if tables_built == 0:
        limitations.append(
            "Only tables with explicit PDF cell border lines are emitted as Word tables; borderless aligned text is reflowed as ordered paragraphs."
        )

    out_buf = io.BytesIO()
    doc.save(out_buf)
    docx_bytes = out_buf.getvalue()

    # Verify source PDF on disk remained byte-identical across export
    post_source_sha256 = hashlib.sha256(source_pdf_path.read_bytes()).hexdigest()
    if post_source_sha256 != source_sha256:
        raise CatDomainError(
            DiagnosticErrorCode.ARTIFACT_HASH_MISMATCH,
            "Source PDF checksum changed unexpectedly during Translated-DOCX export.",
            stage=ProcessingStage.PACKAGE_VALIDATE,
            http_status=500,
        )

    val_report = validate_generated_translated_docx(
        docx_bytes=docx_bytes,
        expected_snippets=expected_snippets,
        settings=settings,
    )
    val_report.update(
        {
            "output_tier": "pdf_translated_docx",
            "output_tier_label": "Translated DOCX from PDF (Editable Reflowed Deliverable)",
            "source_pdf_immutable_verified": True,
            "source_pdf_sha256": source_sha256,
            "source_pdf_pages": pdf_summary.page_count,
            "rtl_target": target_is_rtl,
            "limitations": limitations,
        }
    )

    return DocumentExportSummary(
        output_bytes=docx_bytes,
        export_format="pdf_translated_docx",
        media_type=FORMAT_MEDIA_TYPES["docx"],
        canonical_extension=".docx",
        modified_parts=["word/document.xml"],
        reconstructed_nodes=reconstructed_count,
        untouched_parts_count=0,
        validation_report=val_report,
    )
