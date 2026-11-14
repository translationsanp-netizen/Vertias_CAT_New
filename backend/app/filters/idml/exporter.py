"""Deterministic IDML reconstruction — in-place ``Content`` rewriting, verbatim package copy.

Guarantees:
1. Zero-change export returns the source package **byte-for-byte identical** (every
   ZIP entry, including ``mimetype`` order/compression, is copied verbatim).
2. Only stories whose ``Content`` text actually changed are re-serialized; every
   other package entry (design map, spreads, resources, links, fonts, META-INF)
   is copied byte-for-byte.
3. Translated text is written back into the exact ``Content`` element addressed by
   the segment locator (``story`` + ``content_index``); locator drift fails closed
   with ``EXPORT_RECONSTRUCTION_FAILED`` instead of dropping or misplacing text.
4. Protected placeholders (``<phN/>``) are restored to their literal source forms;
   any non-placeholder inline tag in a target fails closed (IDML sources contain
   no formatting tags — style structure lives in the surrounding XML, untouched).
5. Output validation re-opens the package: entry inventory identical, mimetype
   intact, design-map story/spread hrefs resolve, rewritten stories re-parse and
   every written ``Content`` matches the expected target text.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import parse_tagged_text_to_ast, render_plain_text
from app.filters.base import (
    DocumentExportSummary,
    NodeExportInput,
    has_any_translated_segment,
)
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.idml.package import (
    DESIGNMAP_ENTRY,
    IDML_MIMETYPE,
    content_is_protected,
    iter_content_elements,
)
from app.security.archive_guard import safe_xml_fromstring


def _tag_lookup_from_registry(registry_raw: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Rebuild a minimal tag lookup for `render_plain_text` from serialized metadata."""
    from app.domain.tags import TagSpec

    lookup: dict[str, TagSpec] = {}
    for code, meta in registry_raw.items():
        lookup[code] = TagSpec(
            tag_code=code,
            kind=str(meta.get("kind") or "placeholder"),
            pair_code=meta.get("pair_code"),
            display_label=str(meta.get("display_label") or ""),
            native_ref=meta.get("native_ref") or {},
            protected_text=meta.get("protected_text"),
        )
    return lookup


def _node_target_text(node: NodeExportInput) -> str:
    """Glue-join segment choices, validate tag AST, restore literal placeholders."""
    loc = node.locator_json or {}
    glue_map = {
        int(item["ordinal_in_node"]): str(item.get("following_glue") or "")
        for item in (loc.get("glue_plan") or [])
    }
    pieces: list[str] = []
    for ord_in_node, rev_no, src_tagged, tgt_tagged in sorted(node.segments, key=lambda x: x[0]):
        chosen = tgt_tagged if (rev_no > 0 and bool(tgt_tagged.strip())) else src_tagged
        pieces.append(chosen)
        pieces.append(glue_map.get(ord_in_node, ""))
    joined = "".join(pieces)

    ast_nodes, issues = parse_tagged_text_to_ast(joined)
    if issues or ast_nodes is None:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            (
                "Invalid inline tag syntax while reconstructing IDML content: "
                f"{issues[0].message if issues else 'AST parse error'}"
            ),
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            diagnostics={"node_id": node.node_id, "part_name": node.part_name},
        )

    # IDML sources only ever carry protected placeholders (<phN/>). Formatting tags
    # live in the surrounding style-range XML — a g/x tag here would mean corruption.
    def _assert_only_placeholders(items: list[Any]) -> None:
        for item in items:
            from app.domain.tags import AstPairNode, AstStandaloneNode

            if isinstance(item, AstPairNode):
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    "Unexpected formatting tag in IDML target text; IDML keeps formatting "
                    "in style ranges, not inline tags.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    diagnostics={"node_id": node.node_id, "tag_code": item.tag_code},
                )
            if isinstance(item, AstStandaloneNode) and not item.tag_code.startswith("ph"):
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"Unexpected inline tag '{item.tag_code}' in IDML target text.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    diagnostics={"node_id": node.node_id, "tag_code": item.tag_code},
                )

    _assert_only_placeholders(list(ast_nodes))
    registry_raw = dict(loc.get("tag_registry") or {})
    return render_plain_text(joined, _tag_lookup_from_registry(registry_raw))


def _parse_story(raw: bytes, part_name: str, settings: Settings) -> etree._Element:
    return safe_xml_fromstring(
        raw, part_name, max_bytes=settings.max_single_xml_bytes, max_depth=settings.max_xml_depth
    )


def _content_index_map(root: etree._Element) -> dict[int, etree._Element]:
    return {idx: el for idx, el in iter_content_elements(root)}


def _validate_output_package(
    output_bytes: bytes,
    *,
    original_entries: list[str],
    rewritten: dict[str, dict[int, str]],
    filename: str,
    settings: Settings,
) -> dict[str, Any]:
    try:
        vf = zipfile.ZipFile(io.BytesIO(output_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            f"Reconstructed IDML package '{filename}' is not a readable ZIP.",
            stage=ProcessingStage.PACKAGE_VALIDATE,
        ) from exc
    with vf:
        out_names = vf.namelist()
        if out_names != original_entries:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                "Reconstructed IDML package entry inventory/order differs from the source.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={
                    "source_entries": len(original_entries),
                    "output_entries": len(out_names),
                },
            )
        mimetype = vf.read("mimetype").decode("utf-8", errors="replace").strip()
        if mimetype != IDML_MIMETYPE:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                "Reconstructed IDML package has an invalid 'mimetype' entry.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
            )
        designmap_raw = vf.read(DESIGNMAP_ENTRY)
        dm_root = safe_xml_fromstring(
            designmap_raw,
            DESIGNMAP_ENTRY,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        hrefs = [
            str(el.get("href")).replace("\\", "/")
            for el in dm_root.iter()
            if el.get("href")
        ]
        missing_hrefs = sorted(
            h
            for h in hrefs
            if (h.startswith("Stories/") or h.startswith("Spreads/")) and h not in set(out_names)
        )
        if missing_hrefs:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                "Design map references package entries missing from the export.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={"missing_hrefs": missing_hrefs[:10]},
            )
        for part_name, expected in rewritten.items():
            root = _parse_story(vf.read(part_name), part_name, settings)
            idx_map = _content_index_map(root)
            for cidx, expected_text in expected.items():
                el = idx_map.get(cidx)
                actual = (el.text or "") if el is not None else None
                if actual != expected_text:
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                        f"Rewritten IDML content '{part_name}#content-{cidx}' does not match "
                        "the expected target text after round-trip.",
                        stage=ProcessingStage.PACKAGE_VALIDATE,
                        diagnostics={"part_name": part_name, "content_index": cidx},
                    )
        return {
            "entry_count": len(out_names),
            "mimetype": mimetype,
            "designmap_href_count": len(hrefs),
            "rewritten_stories": sorted(rewritten.keys()),
            "rewritten_contents": sum(len(v) for v in rewritten.values()),
            "all_designmap_hrefs_resolve": True,
            "stories_reparse_ok": True,
        }


def reconstruct_idml_package(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Rewrite translated ``Content`` elements in place; copy every other entry verbatim."""
    _ = target_locale  # IDML keeps locale-neutral package metadata untouched

    with zipfile.ZipFile(source_path, "r") as zin:
        original_infos = zin.infolist()
        original_entries = [i.filename for i in original_infos]

        # 1) Build per-story content replacements from nodes with active translations.
        wanted: dict[str, dict[int, str]] = {}
        for node in export_nodes:
            if not has_any_translated_segment(node):
                continue
            loc = node.locator_json or {}
            story = str(loc.get("story") or node.part_name)
            if "content_index" not in loc:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    "IDML export node is missing its content locator.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    diagnostics={"node_id": node.node_id, "part_name": node.part_name},
                )
            wanted.setdefault(story, {})[int(loc["content_index"])] = _node_target_text(node)

        # 2) Determine which Contents actually CHANGE (targets equal to source are no-ops).
        rewritten: dict[str, dict[int, str]] = {}
        for story, mapping in wanted.items():
            if story not in set(original_entries):
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                    f"IDML export references story '{story}' which is not in the package.",
                    stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                    diagnostics={"part_name": story},
                )
            root = _parse_story(zin.read(story), story, settings)
            idx_map = _content_index_map(root)
            for cidx, new_text in mapping.items():
                el = idx_map.get(cidx)
                if el is None or content_is_protected(el):
                    raise CatDomainError(
                        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                        f"IDML locator drift: content #{cidx} of '{story}' not found or protected.",
                        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                        diagnostics={"part_name": story, "content_index": cidx},
                    )
                if (el.text or "") != new_text:
                    rewritten.setdefault(story, {})[cidx] = new_text

        if not rewritten:
            # Byte-for-byte no-op: no target differs from its source text.
            output_bytes = source_path.read_bytes()
            return DocumentExportSummary(
                output_bytes=output_bytes,
                export_format="idml",
                media_type=FORMAT_MEDIA_TYPES["idml"],
                canonical_extension=".idml",
                modified_parts=[],
                reconstructed_nodes=0,
                untouched_parts_count=len(original_entries),
                validation_report={
                    "no_op_byte_identical": True,
                    "entry_count": len(original_entries),
                    "source_sha256_unchanged": True,
                },
            )

        # 3) Rewrite only changed stories; copy every other entry with its original
        #    ZipInfo (name order, compression, timestamps preserved).
        rewritten_cache: dict[str, bytes] = {}
        for story, mapping in rewritten.items():
            root = _parse_story(zin.read(story), story, settings)
            idx_map = _content_index_map(root)
            for cidx, new_text in mapping.items():
                el = idx_map[cidx]
                # Content is a leaf text element in IDML; children (if any) were
                # extracted as their own nodes and are written by their own locators.
                el.text = new_text
            rewritten_cache[story] = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8"
            )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zout:
            for info in original_infos:
                if info.filename in rewritten_cache:
                    zout.writestr(info, rewritten_cache[info.filename])
                else:
                    zout.writestr(info, zin.read(info.filename))
        output_bytes = buf.getvalue()

    validation = _validate_output_package(
        output_bytes,
        original_entries=original_entries,
        rewritten=rewritten,
        filename=filename,
        settings=settings,
    )
    validation["no_op_byte_identical"] = False
    validation["source_sha256_unchanged"] = True  # source file is never written

    return DocumentExportSummary(
        output_bytes=output_bytes,
        export_format="idml",
        media_type=FORMAT_MEDIA_TYPES["idml"],
        canonical_extension=".idml",
        modified_parts=sorted(rewritten.keys()),
        reconstructed_nodes=sum(len(v) for v in rewritten.values()),
        untouched_parts_count=len(original_entries) - len(rewritten),
        validation_report=validation,
    )
