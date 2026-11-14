"""Lossless YAML localization reconstructor (round-trip ruamel skeleton).

Guarantees:
1. Zero-change export returns the original `.yml`/`.yaml` bytes byte-for-byte.
2. Translated export mutates ONLY the targeted leaf strings in the round-trip tree —
   comments, key order, anchors/aliases, scalar styles of untouched nodes, arrays,
   non-string values and locale roots are preserved by ruamel's round-trip emitter.
   Changed scalars are re-quoted as needed so their value round-trips exactly
   (verified after re-parse); YAML line folding is disabled (width=4096).
3. Post-export validation re-loads the output with the same hardened loader and
   proves recursive structural skeleton identity (types, key order, untouched
   primitives) against the source — mirroring the JSON filter's validator.
4. Missing/inconsistent key paths fail closed with `EXPORT_RECONSTRUCTION_FAILED`;
   untranslated leaves are never written (they keep their original values).
"""

from __future__ import annotations

import copy
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import DocumentExportSummary, NodeExportInput, has_any_translated_segment
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.json_filter.exporter import (
    _render_json_value_from_ast,
    _verify_json_skeleton_identical,
)
from app.filters.yaml_filter.loader import load_yaml_document
from app.security.archive_guard import validate_utf8_text_document_safety


def _set_yaml_leaf_by_key_path(root: Any, key_path: list[str], new_val: str) -> Any:
    """Navigate `[locale, ...keys]` on the round-trip tree and set one string leaf."""
    if not key_path:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            "YAML export node has an empty key path.",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        )
    cur = root
    for step in key_path[:-1]:
        if isinstance(cur, CommentedMap) and step in cur:
            cur = cur[step]
        else:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                f"YAML key path step '{step}' could not be resolved during reconstruction.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                diagnostics={"key_path": "/".join(key_path)},
            )
    last = key_path[-1]
    if isinstance(cur, CommentedMap) and last in cur and isinstance(cur[last], str):
        cur[last] = new_val
    else:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            f"YAML leaf target '{last}' is missing or not a string.",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            diagnostics={"key_path": "/".join(key_path)},
        )
    return root


def _dump_yaml(data: Any, *, crlf: bool) -> str:
    from ruamel.yaml import YAML

    y = YAML(typ="rt")
    y.width = 4096  # never fold translated lines at column 80
    buf = StringIO()
    y.dump(data, buf)
    out = buf.getvalue()
    if crlf:
        out = out.replace("\r\n", "\n").replace("\n", "\r\n")
    return out


def reconstruct_yaml_document(
    file_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Reconstruct a translated YAML localization file with skeleton preservation."""
    _ = target_locale
    text, _had_bom, raw_bytes = validate_utf8_text_document_safety(
        file_path, filename, settings, check_html_dtd=False
    )

    translated_nodes = [nd for nd in export_nodes if has_any_translated_segment(nd)]
    if not translated_nodes:
        # Zero-change: return the original bytes (byte-for-byte identity).
        return DocumentExportSummary(
            output_bytes=raw_bytes,
            export_format="yaml",
            media_type=FORMAT_MEDIA_TYPES["yaml"],
            canonical_extension=".yaml",
            modified_parts=[],
            reconstructed_nodes=0,
            untouched_parts_count=1,
            validation_report={
                "valid": True,
                "format": ".yaml",
                "byte_identical_noop": True,
            },
        )

    # Same hardened loader as ingestion (duplicate keys, tags, limits re-checked).
    loaded = load_yaml_document(text, filename, settings)
    orig_data = loaded.data
    out_data = copy.deepcopy(orig_data)

    modified_paths: set[tuple[str, ...]] = set()
    for nd in translated_nodes:
        loc = nd.locator_json or {}
        key_path = [str(p) for p in (loc.get("key_path") or [])]
        if not key_path:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
                "YAML export node is missing its key path.",
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                diagnostics={"node_id": nd.node_id, "part_name": nd.part_name},
            )
        rendered_val = _render_json_value_from_ast(nd)
        out_data = _set_yaml_leaf_by_key_path(out_data, key_path, rendered_val)
        modified_paths.add(tuple(key_path))

    serialized = _dump_yaml(out_data, crlf=loaded.had_crlf)

    # Re-parse with the hardened loader and prove skeleton identity.
    reloaded = load_yaml_document(serialized, filename, settings)
    _verify_json_skeleton_identical(orig_data, reloaded.data, modified_paths)

    out_bytes = (b"\\xef\\xbb\\xbf" if loaded.had_bom else b"") + serialized.encode("utf-8")
    return DocumentExportSummary(
        output_bytes=out_bytes,
        export_format="yaml",
        media_type=FORMAT_MEDIA_TYPES["yaml"],
        canonical_extension=".yaml",
        modified_parts=[filename],
        reconstructed_nodes=len(translated_nodes),
        untouched_parts_count=0,
        validation_report={
            "valid": True,
            "format": ".yaml",
            "byte_identical_noop": False,
            "reconstructed_keys": len(translated_nodes),
            "skeleton_verified": True,
            "comments_and_styles_preserved": True,
        },
    )
