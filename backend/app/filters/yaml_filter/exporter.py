"""Lossless YAML localization reconstructor (round-trip ruamel skeleton).

Guarantees:
1. Zero-change export returns the original `.yml`/`.yaml` bytes byte-for-byte
   (UTF-8 BOM included, because the original bytes are returned verbatim).
2. Translated export mutates ONLY the targeted leaf strings in the round-trip tree —
   comments, key order, scalar styles of untouched nodes, arrays, non-string values
   and locale roots are preserved by ruamel's round-trip emitter. Changed scalars
   are re-quoted as needed so their value round-trips exactly (verified after
   re-parse); YAML line folding is disabled (width=4096).
3. A source UTF-8 BOM is re-emitted as the real three bytes `EF BB BF` on translated
   export, never as escaped text.
4. **Alias safety (copy-on-write).** YAML aliases and merge keys resolve to *shared*
   mapping objects, so writing a translation through one alias path would silently
   rewrite every other path that shares the node. Each translated key path therefore
   first gets a private copy of its shallowest shared ancestor (copy-on-write path
   detachment); alias locations that are not translated keep their original values.
   Detaching a shared ancestor *materializes* the alias in the output (the shifted
   location is listed in `materialized_alias_paths`); alias/anchor preservation is
   only claimed for untouched locations, never for detached ones.
5. Post-export validation re-loads the output with the same hardened loader, proves
   recursive structural skeleton identity (types, key order, untouched primitives)
   against the source, and independently reads back **every translated key path** to
   confirm it carries its own requested translation.
6. Missing/inconsistent key paths fail closed with `EXPORT_RECONSTRUCTION_FAILED`;
   untranslated leaves are never written (they keep their original values).
"""

from __future__ import annotations

import copy
from io import StringIO
from pathlib import Path
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import DocumentExportSummary, NodeExportInput, has_any_translated_segment
from app.filters.detector import FORMAT_MEDIA_TYPES
from app.filters.json_filter.exporter import (
    _render_json_value_from_ast,
    _verify_json_skeleton_identical,
)
from app.filters.yaml_filter.loader import load_yaml_document
from app.security.archive_guard import (
    UTF8_BOM,
    validate_utf8_text_document_safety,
)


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


def _count_container_references(root: Any) -> dict[int, int]:
    """Count incoming edges for every mapping/sequence reachable from `root`.

    Aliases (and merge keys) resolve to shared references, so a container with more
    than one incoming edge is reachable through several key paths; assigning a leaf
    through one path would otherwise change the value observed at the others.
    """
    refs: dict[int, int] = {}
    seen: set[int] = set()
    stack: list[Any] = [root]
    while stack:
        cur = stack.pop()
        if not isinstance(cur, (CommentedMap, CommentedSeq)) or id(cur) in seen:
            continue
        seen.add(id(cur))
        children = (
            (v for _, v in cur.items())
            if isinstance(cur, CommentedMap)
            else iter(cur)
        )
        for child in children:
            if isinstance(child, (CommentedMap, CommentedSeq)):
                refs[id(child)] = refs.get(id(child), 0) + 1
                stack.append(child)
    return refs


def _detach_shared_prefix(
    root: Any,
    key_path: list[str],
    shared_refs: dict[int, int],
    materialized_paths: list[str],
) -> Any:
    """Copy-on-write: give this key path a private copy of its shallowest shared ancestor.

    Writing a translated leaf through an alias-shared mapping would rewrite every
    other location that shares it. Detaching exactly one location (the first shared
    ancestor on *this* path) keeps all other alias locations at their original
    values. The detached location is thereby materialized in the output and is
    reported, so alias preservation is never claimed for it.
    """
    cur = root
    for depth, step in enumerate(key_path[:-1]):
        if not isinstance(cur, CommentedMap) or step not in cur:
            return root  # unresolved paths surface later as structured diagnostics
        child = cur[step]
        if not isinstance(child, CommentedMap):
            return root
        if shared_refs.get(id(child), 0) > 1:
            cur[step] = copy.deepcopy(child)
            materialized_paths.append("/".join(key_path[: depth + 1]))
            child = cur[step]
        cur = child
    return root


def _resolve_yaml_path(root: Any, key_path: tuple[str, ...]) -> Any:
    cur = root
    for step in key_path:
        if isinstance(cur, CommentedMap) and step in cur:
            cur = cur[step]
        else:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    "YAML export validation could not resolve translated key path "
                    f"'/{'/'.join(key_path)}'."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={
                    "key_path": "/".join(key_path),
                    "reason": "translated_path_missing",
                },
            )
    return cur


def _verify_yaml_translated_values(
    reconstructed: Any,
    expected: dict[tuple[str, ...], str],
) -> None:
    """Prove every translated key path carries its own requested translation.

    Skeleton identity deliberately skips `modified_paths`, so on its own it would not
    catch a shared alias node overwriting a sibling path. Each translated path is
    therefore read back from the re-parsed output and compared with the exact value
    that was written there.
    """
    for key_path, expected_value in expected.items():
        actual = _resolve_yaml_path(reconstructed, key_path)
        if actual != expected_value:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                (
                    "YAML export validation failed: the reconstructed value at "
                    f"'/{'/'.join(key_path)}' does not match the requested translation."
                ),
                stage=ProcessingStage.PACKAGE_VALIDATE,
                diagnostics={
                    "key_path": "/".join(key_path),
                    "reason": "translated_value_mismatch",
                },
            )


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
    text, had_bom, raw_bytes = validate_utf8_text_document_safety(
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

    # Aliases/merge keys resolve to shared mapping objects: a translated leaf must
    # never be written through a shared node (that would silently overwrite every
    # sibling alias path), so each path detaches its shallowest shared ancestor first.
    shared_refs = _count_container_references(out_data)
    materialized_alias_paths: list[str] = []
    modified_paths: set[tuple[str, ...]] = set()
    expected_values: dict[tuple[str, ...], str] = {}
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
        out_data = _detach_shared_prefix(
            out_data, key_path, shared_refs, materialized_alias_paths
        )
        out_data = _set_yaml_leaf_by_key_path(out_data, key_path, rendered_val)
        modified_paths.add(tuple(key_path))
        expected_values[tuple(key_path)] = rendered_val

    serialized = _dump_yaml(out_data, crlf=loaded.had_crlf)

    # Re-parse with the hardened loader, prove skeleton identity, then prove that
    # every translated path actually carries its own translation.
    reloaded = load_yaml_document(serialized, filename, settings)
    _verify_json_skeleton_identical(orig_data, reloaded.data, modified_paths)
    _verify_yaml_translated_values(reloaded.data, expected_values)

    out_bytes = (UTF8_BOM if had_bom else b"") + serialized.encode("utf-8")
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
            "translated_values_verified": len(expected_values),
            "utf8_bom_preserved": had_bom,
            # Locations whose shared ancestor was copied so translations stay
            # independent; these aliases are materialized in the output (honest
            # reporting — alias preservation is not claimed for them).
            "materialized_alias_paths": materialized_alias_paths,
        },
    )
