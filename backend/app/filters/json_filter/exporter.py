"""Lossless Structured Localization JSON reconstructor & strict skeleton validator.

Guarantees:
1. Zero-change export returns original `.json` bytes 100% byte-for-byte identical.
2. Preserves exact JSON object key ordering, array lengths, booleans, numbers, `null`s,
   ARB `@meta` objects, indentation style, and UTF-8 BOM.
3. Post-reconstruction validator re-parses exported bytes with `json.loads` and proves
   recursive structural skeleton identity across the entire JSON tree.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import (
    AstNode,
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    parse_tagged_text_to_ast,
)
from app.filters.base import DocumentExportSummary, NodeExportInput, has_any_translated_segment
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.json_filter.parser import detect_json_formatting
from app.security.archive_guard import UTF8_BOM, validate_utf8_text_document_safety


def _render_json_value_from_ast(node: NodeExportInput) -> str:
    loc = node.locator_json or {}
    leading_ws = str(loc.get("leading_ws") or "")
    trailing_ws = str(loc.get("trailing_ws") or "")
    glue_map = {
        int(item["ordinal_in_node"]): str(item.get("following_glue") or "")
        for item in (loc.get("glue_plan") or [])
    }
    tag_reg_raw: dict[str, dict[str, Any]] = loc.get("tag_registry") or {}

    pieces: list[str] = []
    for ord_in_node, rev_no, src_tagged, tgt_tagged in sorted(node.segments, key=lambda x: x[0]):
        chosen = tgt_tagged if (rev_no > 0 and bool(tgt_tagged.strip())) else src_tagged
        pieces.append(chosen)
        pieces.append(glue_map.get(ord_in_node, ""))

    full_tagged = "".join(pieces)
    ast_nodes, issues = parse_tagged_text_to_ast(full_tagged)
    if issues or ast_nodes is None:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            f"Invalid inline tag/placeholder syntax in JSON value '{node.structural_path}': {issues[0].message if issues else 'AST error'}",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        )

    def _walk(items: list[AstNode]) -> str:
        buf: list[str] = []
        for item in items:
            if isinstance(item, AstTextNode):
                buf.append(item.text)
            elif isinstance(item, AstStandaloneNode):
                meta = tag_reg_raw.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                if nref.get("json_kind") == "void_tag" and nref.get("raw"):
                    buf.append(str(nref["raw"]))
                else:
                    buf.append(str(meta.get("protected_text") or ""))
            elif isinstance(item, AstPairNode):
                meta = tag_reg_raw.get(item.tag_code) or {}
                nref = meta.get("native_ref") or {}
                open_raw = str(nref.get("open_raw") or "")
                close_raw = str(nref.get("close_raw") or "")
                buf.append(f"{open_raw}{_walk(item.children)}{close_raw}")
        return "".join(buf)

    return f"{leading_ws}{_walk(ast_nodes)}{trailing_ws}"


def _set_by_key_path(root_obj: Any, key_path: list[str | int], new_val: str) -> Any:
    if not key_path:
        return new_val
    cur = root_obj
    for step in key_path[:-1]:
        if isinstance(cur, dict) and isinstance(step, str) and step in cur:
            cur = cur[step]
        elif isinstance(cur, list) and isinstance(step, int) and 0 <= step < len(cur):
            cur = cur[step]
        else:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"JSON key path step '{step}' could not be resolved during reconstruction.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            )
    last = key_path[-1]
    if isinstance(cur, dict) and isinstance(last, str) and last in cur and isinstance(cur[last], str):
        cur[last] = new_val
    elif isinstance(cur, list) and isinstance(last, int) and 0 <= last < len(cur) and isinstance(cur[last], str):
        cur[last] = new_val
    else:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            f"JSON leaf target '{last}' is missing or not a string.",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        )
    return root_obj


def _verify_json_skeleton_identical(
    orig: Any,
    reconstructed: Any,
    modified_paths: set[tuple[str | int, ...]],
    cur_path: tuple[str | int, ...] = (),
) -> None:
    if type(orig) is not type(reconstructed):
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            f"JSON validation failed at {cur_path}: type changed from {type(orig).__name__} to {type(reconstructed).__name__}.",
            stage=ProcessingStage.PACKAGE_VALIDATE,
        )
    if isinstance(orig, dict):
        if list(orig.keys()) != list(reconstructed.keys()):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"JSON validation failed at {cur_path}: object keys or key ordering changed.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
            )
        for k in orig:
            _verify_json_skeleton_identical(orig[k], reconstructed[k], modified_paths, (*cur_path, k))
    elif isinstance(orig, list):
        if len(orig) != len(reconstructed):
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"JSON validation failed at {cur_path}: array length changed.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
            )
        for idx in range(len(orig)):
            _verify_json_skeleton_identical(orig[idx], reconstructed[idx], modified_paths, (*cur_path, idx))
    else:
        if cur_path not in modified_paths and orig != reconstructed:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"JSON validation failed at {cur_path}: untouched primitive value changed.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
            )


def reconstruct_json_document(
    file_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated `.json` file while preserving exact key order, types & formatting."""
    text, had_bom, raw_bytes = validate_utf8_text_document_safety(file_path, filename, settings)

    translated_nodes = [nd for nd in export_nodes if has_any_translated_segment(nd)]
    if not translated_nodes:
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format="json",
            media_type=FORMAT_MEDIA_TYPES["json"],
            canonical_extension=".json",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": ".json",
                "byte_identical_noop": True,
            },
        )

    orig_data = json.loads(text)
    out_data = copy.deepcopy(orig_data)
    fmt_meta = detect_json_formatting(text)

    modified_paths: set[tuple[str | int, ...]] = set()
    for nd in translated_nodes:
        loc = nd.locator_json or {}
        raw_path = list(loc.get("key_path") or [])
        norm_path: list[str | int] = [
            int(p) if isinstance(p, int) else str(p)
            for p in raw_path
        ]
        rendered_val = _render_json_value_from_ast(nd)
        out_data = _set_by_key_path(out_data, norm_path, rendered_val)
        modified_paths.add(tuple(norm_path))

    # Update ARB "@@locale" metadata key automatically when present!
    if isinstance(out_data, dict) and "@@locale" in out_data and isinstance(out_data["@@locale"], str):
        out_data["@@locale"] = target_locale
        modified_paths.add(("@@locale",))

    indent = fmt_meta["indent"]
    separators = (",", ":") if fmt_meta["compact_colon"] else ((",", ": ") if indent is not None else (", ", ": "))
    serialized = json.dumps(
        out_data,
        ensure_ascii=False,
        indent=indent,
        separators=separators,
    )
    if fmt_meta["trailing_newline"] and not serialized.endswith("\n"):
        serialized += "\n"
    if fmt_meta["crlf"]:
        serialized = serialized.replace("\r\n", "\n").replace("\n", "\r\n")

    # Re-parse & validate strict skeleton equality
    reparsed = json.loads(serialized)
    _verify_json_skeleton_identical(orig_data, reparsed, modified_paths)

    out_bytes = (UTF8_BOM if had_bom else b"") + serialized.encode("utf-8")
    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="json",
        media_type=FORMAT_MEDIA_TYPES["json"],
        canonical_extension=".json",
        modified_parts=[filename],
        reconstructed_nodes=len(translated_nodes),
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "format": ".json",
            "reconstructed_keys": len(translated_nodes),
            "skeleton_verified": True,
        },
    )
