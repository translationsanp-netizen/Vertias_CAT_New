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
4. **Alias safety (path-level copy-on-write).** YAML aliases and merge keys resolve to
   *shared* mapping objects, so writing a translation through one alias path would
   silently rewrite every other path that shares the node. Every mapping along a
   translated key path — not just its first shared ancestor — is therefore given a
   private copy whenever it has more than one incoming reference, with reference
   counts recalculated after each detachment (a detached copy keeps the *internal*
   alias relations of its source, so nested shared mappings must be detached as well).
   Alias locations that are not translated keep their original values. Detaching
   *materializes* the alias in the output (each detached location is listed in
   `materialized_alias_paths`, and inherited anchor names are replaced with fresh
   unique ones); alias/anchor preservation is only claimed for untouched locations,
   never for detached ones.
5. Validation fails closed at three points: before serialization every translated
   path must be isolated (no shared mapping left on it), then the output is re-loaded
   with the same hardened loader to prove recursive structural skeleton identity
   (types, key order, untouched primitives), and finally **every translated key path**
   is read back and compared with its own requested translation.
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


def _clear_aggregate_anchors(node: Any) -> None:
    """Drop inherited anchor names on a freshly materialized copy.

    ruamel re-decides at dump time which nodes actually need an anchor, but it keeps
    the anchor *name* carried by the object. A deep-copied alias therefore reuses the
    source's anchor name (e.g. `&shared`), and once both the original and the copy need
    an anchor the file contains the same name twice — legal YAML, but shadowing-prone
    and noisy on re-parse (`ReusedAnchorWarning`). Clearing the name lets the emitter
    assign a fresh unique one (`&id001`) while the copy's own internal sharing is
    still emitted as an alias.
    """
    seen: set[int] = set()
    stack: list[Any] = [node]
    while stack:
        cur = stack.pop()
        if not isinstance(cur, (CommentedMap, CommentedSeq)) or id(cur) in seen:
            continue
        seen.add(id(cur))
        anchor = getattr(cur, "anchor", None)
        if anchor is not None:
            anchor.value = None
        stack.extend(cur.values() if isinstance(cur, CommentedMap) else cur)


def _decrement_reference(refs: dict[int, int], marker: int) -> None:
    """Remove one incoming edge; drop the entry once nothing references the node."""
    remaining = refs.get(marker, 0) - 1
    if remaining > 0:
        refs[marker] = remaining
    else:
        refs.pop(marker, None)


def _register_detached_subtree(
    refs: dict[int, int],
    copy_root: Any,
) -> None:
    """Recalculate reference counts for a freshly copied subtree.

    `copy.deepcopy` produces brand-new objects but **preserves the internal sharing**
    of the source, so the copy's nested mappings can still be referenced from several
    places *inside the copy*. Their in-degrees are recomputed here exactly; the only
    edge into the copy from outside is the one now held by its parent (count 1).
    """
    refs[id(copy_root)] = 1
    for marker, count in _count_container_references(copy_root).items():
        refs[marker] = count


def _detach_shared_ancestors(
    root: Any,
    key_path: list[str],
    shared_refs: dict[int, int],
    materialized_paths: list[str],
    detached_originals: dict[int, str] | None = None,
) -> Any:
    """Copy-on-write: isolate **every** shared mapping along this key path.

    Writing a translated leaf through an alias-shared mapping would rewrite every
    other location that shares that node. Detaching only the first shared ancestor is
    not sufficient, because `copy.deepcopy` preserves the *internal* alias relations of
    the copied subtree: an outer shared mapping can still contain a nested shared
    mapping (or a merge-key target) further down the path, and the write would leak
    through that one instead. Every mapping on the path (including the leaf's parent)
    is therefore checked, and detached whenever it has more than one incoming edge.

    Reference counts are maintained dynamically: detaching replaces one edge
    (`parent -> original`) with (`parent -> copy`), so the original loses one receiver
    and the copy's whole subtree is re-measured — including nodes that are still shared
    inside the copy and will be detached on a later step of this same walk.

    Detached locations are materialized in the output and recorded in
    `materialized_paths`, so alias preservation is never claimed for them.
    """
    cur = root
    for depth, step in enumerate(key_path[:-1]):
        if not isinstance(cur, CommentedMap) or step not in cur:
            return root  # unresolved paths surface later as structured diagnostics
        child = cur[step]
        if not isinstance(child, CommentedMap):
            return root
        if shared_refs.get(id(child), 0) > 1:
            detached = copy.deepcopy(child)
            _clear_aggregate_anchors(detached)
            _decrement_reference(shared_refs, id(child))
            _register_detached_subtree(shared_refs, detached)
            cur[step] = detached
            materialized_alias = "/".join(key_path[: depth + 1])
            materialized_paths.append(materialized_alias)
            if detached_originals is not None:
                detached_originals.setdefault(id(child), materialized_alias)
            child = detached
        cur = child
    return root


def _collect_reference_paths(
    root: Any,
    targets: set[int],
) -> dict[int, list[str]]:
    """Key paths of every location in the tree that references one of `targets`."""
    found: dict[int, list[str]] = {marker: [] for marker in targets}
    seen: set[int] = set()
    stack: list[tuple[Any, tuple[str, ...]]] = [(root, ())]
    while stack:
        node, path = stack.pop()
        if not isinstance(node, (CommentedMap, CommentedSeq)) or id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, CommentedMap):
            children: list[tuple[str, Any]] = [(str(k), v) for k, v in node.items()]
        else:
            children = [(str(i), v) for i, v in enumerate(node)]
        for key, value in children:
            child_path = (*path, key)
            if not isinstance(value, (CommentedMap, CommentedSeq)):
                continue
            if id(value) in found:
                found[id(value)].append("/".join(child_path))
            stack.append((value, child_path))
    return found


def _severed_alias_paths(
    root: Any,
    detached_originals: dict[int, str],
) -> list[str]:
    """Locations whose alias to a detached (materialized) node was severed.

    Detaching gives the translated path a private copy, so every *other* location that
    referenced the original node no longer shares it. Those locations keep their values
    (they still alias one another, if several remain), but the alias relationship with
    the translated path is gone — they are reported so alias preservation is never
    claimed for them.
    """
    if not detached_originals:
        return []
    references = _collect_reference_paths(root, set(detached_originals))
    severed: set[str] = set()
    for marker, detach_path in detached_originals.items():
        for ref_path in references.get(marker, []):
            if ref_path != detach_path:
                severed.add(ref_path)
    return sorted(severed)


def _assert_translated_paths_isolated(
    root: Any,
    translated_paths: list[list[str]],
) -> None:
    """Fail closed unless every ancestor of every translated leaf has a single receiver.

    Defense in depth for the copy-on-write walk: if any shared mapping survived on a
    translated path, writing through it could overwrite a sibling alias path. This is
    checked on the composed tree before serialization, so a future regression in
    detachment cannot silently ship cross-written translations.
    """
    refs = _count_container_references(root)
    for key_path in translated_paths:
        cur = root
        for depth, step in enumerate(key_path[:-1]):
            if not isinstance(cur, CommentedMap) or step not in cur:
                break  # unresolved paths are reported by the leaf writer
            cur = cur[step]
            if refs.get(id(cur), 0) > 1:
                raise CatDomainError(
                    DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                    (
                        "YAML export validation failed: the translated key path "
                        f"'/{'/'.join(key_path)}' still passes through the aliased "
                        f"mapping '/{'/'.join(key_path[: depth + 1])}', which is shared "
                        "by multiple key paths; translating it would overwrite a "
                        "sibling alias translation."
                    ),
                    stage=ProcessingStage.PACKAGE_VALIDATE,
                    diagnostics={
                        "key_path": "/".join(key_path),
                        "shared_key_path": "/".join(key_path[: depth + 1]),
                        "reason": "translated_path_not_isolated",
                    },
                )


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
    # sibling alias path), so every shared mapping along each path is detached first.
    shared_refs = _count_container_references(out_data)
    materialized_alias_paths: list[str] = []
    detached_originals: dict[int, str] = {}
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
        out_data = _detach_shared_ancestors(
            out_data,
            key_path,
            shared_refs,
            materialized_alias_paths,
            detached_originals,
        )
        out_data = _set_yaml_leaf_by_key_path(out_data, key_path, rendered_val)
        modified_paths.add(tuple(key_path))
        expected_values[tuple(key_path)] = rendered_val

    # Fail closed before serializing if any shared mapping survived on a path.
    _assert_translated_paths_isolated(
        out_data, [list(path) for path in sorted(modified_paths)]
    )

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
            # Every location whose shared mapping was copied so translations stay
            # independent; these aliases are materialized in the output (honest
            # reporting — alias preservation is not claimed for them).
            "materialized_alias_paths": materialized_alias_paths,
            "severed_alias_paths": _severed_alias_paths(out_data, detached_originals),
            "translated_paths_isolated": True,
        },
    )
