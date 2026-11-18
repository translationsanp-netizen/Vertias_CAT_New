"""Lossless PresentationML (.pptx) reconstructor preserving slide masters, layouts, media & RTL.

Guarantees:
1. Zero-change export returns original `.pptx` bytes 100% byte-for-byte identical.
2. Untouched slides, slide masters, slide layouts, themes, embedded media/charts, animations,
   and shape geometry (`<a:xfrm>`) remain 100% byte-for-byte identical.
3. Reconstructs only `<a:p>` paragraphs containing translated segments, preserving `<a:pPr>`
   and `<a:endParaRPr>` alongside `<a:rPr>` formatting, `<a:hlinkClick>` links, `<a:br/>`,
   and protected `<a:fld>` fields.
4. Sets `rtl="1"` (and right alignment when previously left/unset) on `<a:pPr>` plus
   `lang="{target_locale}"` on `<a:rPr>` when target locale is RTL (`fa-AF`, `ps-AF`, `ar`).
5. Validates reconstructed package via the 7-layer OPC validator.
"""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import Path

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import is_rtl_locale
from app.domain.tags import (
    AstNode,
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    parse_tagged_text_to_ast,
)
from app.filters.base import DocumentExportSummary, NodeExportInput, has_any_translated_segment
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.office_evidence import (
    assert_source_unchanged,
    capture_source_fingerprint,
    collect_placeholder_texts,
    merge_placeholder_counts,
)
from app.filters.opc_validator import validate_reconstructed_opc_package
from app.filters.pptx.parser import A
from app.security.archive_guard import safe_xml_fromstring


def _resolve_by_index_path(root: etree._Element, index_path: list[int]) -> etree._Element:
    cur = root
    for idx in index_path:
        if idx < 0 or idx >= len(cur):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"PresentationML DOM locator index {idx} out of range.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            )
        cur = cur[idx]
    return cur


def _reconstruct_ap_element(
    ap_el: etree._Element,
    node: NodeExportInput,
    *,
    target_locale: str,
    target_is_rtl: bool,
) -> str:
    loc = node.locator_json or {}
    leading_ws = str(loc.get("leading_ws") or "")
    trailing_ws = str(loc.get("trailing_ws") or "")
    glue_map = {
        int(item["ordinal_in_node"]): str(item.get("following_glue") or "")
        for item in (loc.get("glue_plan") or [])
    }
    tag_registry_raw = loc.get("tag_registry") or {}
    base_rpr_xml = loc.get("base_rpr_xml")

    pieces: list[str] = [leading_ws]
    for ord_in_node, rev_no, src_tagged, tgt_tagged in sorted(node.segments, key=lambda x: x[0]):
        chosen = tgt_tagged if (rev_no > 0 and bool(tgt_tagged.strip())) else src_tagged
        pieces.append(chosen)
        pieces.append(glue_map.get(ord_in_node, ""))
    pieces.append(trailing_ws)

    full_tagged = "".join(pieces)
    ast_nodes, issues = parse_tagged_text_to_ast(full_tagged)
    if issues or ast_nodes is None:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            f"Invalid inline tag syntax while reconstructing PowerPoint paragraph: {issues[0].message if issues else 'AST error'}",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        )

    ppr_saved = copy.deepcopy(ap_el.find(A + "pPr")) if ap_el.find(A + "pPr") is not None else None
    end_rpr_saved = (
        copy.deepcopy(ap_el.find(A + "endParaRPr"))
        if ap_el.find(A + "endParaRPr") is not None
        else None
    )

    new_children: list[etree._Element] = []
    plain_chunks: list[str] = []

    def _make_run(text_val: str, rpr_xml_str: str | None) -> etree._Element:
        r_el = etree.Element(A + "r")
        if rpr_xml_str:
            rpr_node = etree.fromstring(rpr_xml_str.encode("utf-8"))
        else:
            rpr_node = etree.Element(A + "rPr")
        rpr_node.set("lang", target_locale)
        r_el.append(rpr_node)
        t_el = etree.SubElement(r_el, A + "t")
        # ECMA-376 DrawingML CT_RegularTextRun (<a:t>) preserves whitespace natively without xml:space
        t_el.text = text_val
        return r_el

    def _walk(items: list[AstNode], active_rpr_xml: str | None) -> None:
        for item in items:
            if isinstance(item, AstTextNode):
                if item.text:
                    new_children.append(_make_run(item.text, active_rpr_xml))
                    plain_chunks.append(item.text)
            elif isinstance(item, AstStandaloneNode):
                meta = tag_registry_raw.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                pkind = nref.get("pptx_kind")
                if pkind == "a_br" and nref.get("br_xml"):
                    new_children.append(etree.fromstring(str(nref["br_xml"]).encode("utf-8")))
                elif pkind == "a_fld" and nref.get("fld_xml"):
                    fld_node = etree.fromstring(str(nref["fld_xml"]).encode("utf-8"))
                    new_children.append(fld_node)
                    ft = fld_node.find(A + "t")
                    if ft is not None and ft.text:
                        plain_chunks.append(ft.text)
                else:
                    prot = str(meta.get("protected_text") or "")
                    if prot:
                        new_children.append(_make_run(prot, active_rpr_xml))
                        plain_chunks.append(prot)
            elif isinstance(item, AstPairNode):
                meta = tag_registry_raw.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                child_rpr = nref.get("rpr_xml") or active_rpr_xml
                _walk(item.children, child_rpr)

    _walk(ast_nodes, base_rpr_xml)

    # Rebuild <a:p> children in valid ECMA-376 order: <a:pPr>?, (<a:r>|<a:br>|<a:fld>)*, <a:endParaRPr>?
    for child in list(ap_el):
        ap_el.remove(child)

    if target_is_rtl:
        if ppr_saved is None:
            ppr_saved = etree.Element(A + "pPr")
        ppr_saved.set("rtl", "1")
        cur_algn = ppr_saved.attrib.get("algn") or ""
        if cur_algn in {"", "l"}:
            ppr_saved.set("algn", "r")

    if ppr_saved is not None:
        ap_el.append(ppr_saved)

    for nc in new_children:
        ap_el.append(nc)

    if end_rpr_saved is not None:
        end_rpr_saved.set("lang", target_locale)
        ap_el.append(end_rpr_saved)

    return "".join(plain_chunks)


def reconstruct_pptx_package(
    archive_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated `.pptx` presentation deterministically and validate its OPC package."""
    # Fingerprint the pinned source so the export can attest it was never modified in place.
    source_fingerprint = capture_source_fingerprint(archive_path)
    with zipfile.ZipFile(archive_path, "r") as zin:
        orig_infos = zin.infolist()
        original_parts: dict[str, bytes] = {
            info.filename: zin.read(info.filename)
            for info in orig_infos
            if not info.is_dir()
        }

    translated_nodes = [nd for nd in export_nodes if has_any_translated_segment(nd)]
    if not translated_nodes:
        raw_bytes = archive_path.read_bytes()
        validation = validate_reconstructed_opc_package(
            package_bytes=raw_bytes,
            format_label=".pptx",
            original_parts=original_parts,
            allowed_modified_parts=set(),
            expected_snippets_by_part={},
            # Zero-change export: nothing is re-inserted, so the check trivially holds. Recorded
            # as a verified zero rather than left out, so the delivery does not report
            # "not recorded" merely because the file needed no changes.
            placeholders_by_part={},
            text_element_tags=(A + "t",),
            settings=settings,
        )
        assert_source_unchanged(source_fingerprint, archive_path, format_label=".pptx")
        validation["source_sha256_unchanged"] = True
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format="pptx",
            media_type=FORMAT_MEDIA_TYPES["pptx"],
            canonical_extension=".pptx",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=len(original_parts),
            validation_report=validation,
        )

    parsed_parts: dict[str, etree._Element] = {}
    modified_parts: set[str] = set()
    expected_snippets: dict[str, list[str]] = {}
    # {part: {placeholder text: expected occurrences}} re-inserted, so the validator can prove
    # every occurrence survived (counts, not membership).
    placeholders_by_part: dict[str, dict[str, int]] = {}
    reconstructed_count = 0
    target_is_rtl = is_rtl_locale(target_locale)

    for nd in translated_nodes:
        if nd.part_name not in parsed_parts:
            if nd.part_name not in original_parts:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"Missing presentation XML part '{nd.part_name}' during reconstruction.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                )
            parsed_parts[nd.part_name] = safe_xml_fromstring(
                original_parts[nd.part_name],
                nd.part_name,
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )

        part_root = parsed_parts[nd.part_name]
        merge_placeholder_counts(
            placeholders_by_part.setdefault(nd.part_name, {}),
            collect_placeholder_texts((nd.locator_json or {}).get("tag_registry") or {}),
        )
        ap_el = _resolve_by_index_path(part_root, list((nd.locator_json or {}).get("index_path") or []))
        plain_out = _reconstruct_ap_element(
            ap_el,
            nd,
            target_locale=target_locale,
            target_is_rtl=target_is_rtl,
        )
        modified_parts.add(nd.part_name)
        if plain_out.strip():
            expected_snippets.setdefault(nd.part_name, []).append(plain_out.strip()[:32])
        reconstructed_count += 1

    serialized_modified: dict[str, bytes] = {
        pname: etree.tostring(
            parsed_parts[pname],
            encoding="utf-8",
            xml_declaration=True,
            standalone=True,
        )
        for pname in modified_parts
    }

    out_buf = io.BytesIO()
    with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for info in orig_infos:
            if info.is_dir():
                continue
            zi = copy.copy(info)
            if info.filename in serialized_modified:
                zi.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(zi, serialized_modified[info.filename])
            else:
                zout.writestr(zi, original_parts[info.filename])

    out_bytes = out_buf.getvalue()
    validation = validate_reconstructed_opc_package(
        package_bytes=out_bytes,
        format_label=".pptx",
        original_parts=original_parts,
        allowed_modified_parts=modified_parts,
        expected_snippets_by_part=expected_snippets,
        text_element_tags=(A + "t",),
        settings=settings,
        placeholders_by_part=placeholders_by_part,
    )

    assert_source_unchanged(source_fingerprint, archive_path, format_label=".pptx")
    validation["source_sha256_unchanged"] = True

    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="pptx",
        media_type=FORMAT_MEDIA_TYPES["pptx"],
        canonical_extension=".pptx",
        modified_parts=sorted(modified_parts),
        reconstructed_nodes=reconstructed_count,
        untouched_parts_count=len(original_parts) - len(modified_parts),
        validation_report=validation,
    )
