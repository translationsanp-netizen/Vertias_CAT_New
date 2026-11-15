"""Hardened round-trip YAML loader for localization documents (Report §11.5, §24.1).

Safety model (YAML is untrusted input):
- Round-trip ruamel loader (`typ='rt'`) — never constructs arbitrary Python objects;
  `!!python/...`-style custom tags survive only as tagged nodes and are rejected by
  the tag whitelist with `YAML_UNSUPPORTED_TAG` (key path included).
- Duplicate mapping keys rejected deterministically (`allow_duplicate_keys=False`)
  with `YAML_DUPLICATE_KEY` — ambiguous localization keys must never silently win.
- Alias/anchor expansion: ruamel resolves aliases into shared references (verified
  against a nested-doubling alias bomb — no exponential materialization), and an
  event-level pre-scan additionally caps total alias tokens (`max_yaml_aliases`,
  `YAML_LIMIT_EXCEEDED`).
- Cyclic anchor/alias graphs (`en: &messages {greeting: Hello, self: *messages}`) are
  rejected **before** composition (event stream) and therefore before any extraction
  or export walk, with `YAML_UNSUPPORTED_STRUCTURE` / reason
  `cyclic_alias_reference`, reporting the offending key path, the ancestor it points
  back to, the anchor name and the line/column. No reliance on `RecursionError` or the
  interpreter recursion limit; legitimate shared (acyclic) aliases and merge keys keep
  working. (Without this guard ruamel would silently substitute `None` for a recursive
  alias — an infinite graph flattened into null would be silent data loss on export.)
- Depth, unique-node and non-string-key limits enforced on the composed tree
  (`YAML_LIMIT_EXCEEDED` / `YAML_UNSUPPORTED_STRUCTURE`), each with the offending
  key path for actionable diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from io import StringIO
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import YAMLError
from ruamel.yaml.events import (
    AliasEvent,
    MappingEndEvent,
    MappingStartEvent,
    ScalarEvent,
    SequenceEndEvent,
    SequenceStartEvent,
)
from ruamel.yaml.tag import Tag as RuamelTag

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

# Core YAML schema tags we accept (string-form tags on constructed nodes).
# Anything else (notably `!!python/...`) is rejected.
_ALLOWED_TAGS: frozenset[str] = frozenset(
    {
        "",
        "tag:yaml.org,2002:str",
        "tag:yaml.org,2002:int",
        "tag:yaml.org,2002:float",
        "tag:yaml.org,2002:bool",
        "tag:yaml.org,2002:null",
        "tag:yaml.org,2002:seq",
        "tag:yaml.org,2002:map",
        "tag:yaml.org,2002:merge",
        "tag:yaml.org,2002:timestamp",
        "tag:yaml.org,2002:undefined",
    }
)

# Core schema local suffixes accepted when ruamel stores round-trip `Tag` info
# (handle/suffix) on containers, e.g. implicit `!!map` vs explicit `!!python/...`.
_ALLOWED_TAG_SUFFIXES: frozenset[str] = frozenset(
    {"map", "seq", "str", "int", "float", "bool", "null", "timestamp", "undefined", "merge"}
)


@dataclass
class LoadedYaml:
    data: Any
    had_bom: bool
    had_crlf: bool
    alias_count: int = 0
    node_count: int = 0
    warnings: list[dict[str, Any]] = field(default_factory=list)


def _make_yaml() -> YAML:
    y = YAML(typ="rt")
    y.allow_duplicate_keys = False
    y.width = 4096  # never fold translation lines at column 80
    return y


def _raise_malformed(filename: str, exc: Exception) -> None:
    mark = getattr(exc, "problem_mark", None)
    line = int(getattr(mark, "line", -1)) + 1 if mark is not None else None
    col = int(getattr(mark, "column", -1)) + 1 if mark is not None else None
    problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
    raise CatDomainError(
        DiagnosticErrorCode.YAML_MALFORMED,
        (
            f"Malformed YAML in '{filename}'"
            + (f" at line {line}, column {col}" if line else "")
            + f": {problem}."
        ),
        stage=ProcessingStage.XML_PARSE,
        http_status=400,
        recovery_hint=(
            "Fix the YAML syntax error (indentation, colons, quotes, or tabs) "
            "before uploading."
        ),
        diagnostics={
            "filename": filename,
            "line": line,
            "col": col,
            "problem": str(problem)[:200],
        },
    )


def _reject_unsupported_tag(node: Any, filename: str, path: tuple[str, ...]) -> None:
    """Reject explicit/custom tags; tolerate implicit core-schema tag info."""
    tag = getattr(node, "tag", None)
    if tag is None:
        return
    if isinstance(tag, RuamelTag):
        # Round-trip tag info on containers: implicit (no handle) is fine; explicit
        # `!!suffix` must be a core-schema suffix (rejects !!python/... etc.).
        handle = getattr(tag, "handle", None)
        if not handle:
            return
        suffix = str(getattr(tag, "suffix", "") or "")
        if suffix in _ALLOWED_TAG_SUFFIXES:
            return
        display = f"!!{suffix}"
    elif isinstance(tag, str):
        if tag in _ALLOWED_TAGS:
            return
        display = tag
    else:  # pragma: no cover — unknown tag carrier
        display = str(tag)
    raise CatDomainError(
        DiagnosticErrorCode.YAML_UNSUPPORTED_TAG,
        (
            f"YAML document '{filename}' uses unsupported tag '{display}' at "
            f"key path '{'/'.join(path) or '/'}'. Only core-schema types are "
            "accepted; executable/custom tags (e.g. !!python/...) are rejected."
        ),
        stage=ProcessingStage.XML_PARSE,
        http_status=400,
        recovery_hint=(
            "Remove custom YAML tags (especially !!python/... constructors) "
            "and re-save the localization file."
        ),
        diagnostics={
            "filename": filename,
            "tag": display,
            "key_path": "/".join(path) or "/",
        },
    )


def _walk_validate(
    root: Any,
    filename: str,
    settings: Settings,
) -> int:
    """Depth / unique-node / tag / non-string-key validation (memoized walk)."""
    max_depth = settings.max_yaml_depth
    max_nodes = settings.max_yaml_nodes
    visited: set[int] = set()
    node_count = 0

    stack: list[tuple[Any, int, tuple[str, ...]]] = [(root, 1, ())]
    while stack:
        cur, depth, path = stack.pop()
        if depth > max_depth:
            raise CatDomainError(
                DiagnosticErrorCode.YAML_LIMIT_EXCEEDED,
                (
                    f"YAML document '{filename}' exceeds maximum nesting depth "
                    f"({max_depth})."
                ),
                stage=ProcessingStage.XML_PARSE,
                http_status=400,
                diagnostics={
                    "filename": filename,
                    "reason": "max_depth",
                    "max_yaml_depth": max_depth,
                    "key_path": "/".join(path) or "/",
                },
            )
        marker = id(cur)
        if marker in visited:
            continue  # shared alias target or cyclic reference: walk once
        visited.add(marker)
        node_count += 1
        if node_count > max_nodes:
            raise CatDomainError(
                DiagnosticErrorCode.YAML_LIMIT_EXCEEDED,
                f"YAML document '{filename}' exceeds maximum node count ({max_nodes}).",
                stage=ProcessingStage.XML_PARSE,
                http_status=400,
                diagnostics={
                    "filename": filename,
                    "reason": "max_nodes",
                    "max_yaml_nodes": max_nodes,
                    "key_path": "/".join(path) or "/",
                },
            )

        _reject_unsupported_tag(cur, filename, path)

        if isinstance(cur, CommentedMap):
            for k, v in cur.items():
                if not isinstance(k, str):
                    raise CatDomainError(
                        DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE,
                        (
                            f"YAML document '{filename}' uses a non-string key "
                            f"({k!r}) at '{'/'.join(path) or '/'}'; localization keys "
                            "must be strings."
                        ),
                        stage=ProcessingStage.XML_PARSE,
                        http_status=400,
                        diagnostics={
                            "filename": filename,
                            "reason": "non_string_key",
                            "key": str(k)[:80],
                            "key_path": "/".join(path) or "/",
                        },
                    )
                stack.append((v, depth + 1, (*path, k)))
        elif isinstance(cur, CommentedSeq):
            for i, v in enumerate(cur):
                stack.append((v, depth + 1, (*path, str(i))))
        # scalars are leaves
    return node_count


def _format_yaml_path(path: tuple[str, ...] | list[str]) -> str:
    return "/".join(str(p) for p in path) or "/"


def _raise_cyclic_alias(
    filename: str,
    *,
    path: tuple[str, ...],
    ancestor_path: tuple[str, ...],
    anchor: str,
    line: int,
    column: int,
) -> None:
    """Raise the canonical fail-closed diagnostic for a cyclic YAML alias."""
    raise CatDomainError(
        DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE,
        (
            f"YAML document '{filename}' contains a cyclic alias reference: "
            f"'{_format_yaml_path(path)}' (line {line}) refers back to its own "
            f"ancestor '{_format_yaml_path(ancestor_path)}' via anchor "
            f"'&{anchor}'. Self-referencing anchors make the value graph infinite "
            "and cannot be translated or exported safely."
        ),
        stage=ProcessingStage.XML_PARSE,
        http_status=400,
        recovery_hint=(
            "Remove the recursive anchor/alias (replace the alias with an explicit "
            "copy of the mapping) and re-upload the file."
        ),
        diagnostics={
            "filename": filename,
            "reason": "cyclic_alias_reference",
            "key_path": _format_yaml_path(path),
            "ancestor_key_path": _format_yaml_path(ancestor_path),
            "anchor": anchor,
            "line": line,
            "column": column,
        },
    )


def _prescan_events(text: str, filename: str, settings: Settings) -> int:
    """Event-level pre-composition guard: alias budget + cyclic alias rejection.

    Runs on the YAML event stream *before* any node is composed, so no consumer
    (extraction or export walk) can ever see a self-referential graph. It also
    counts alias tokens and enforces `max_yaml_aliases` (decompression-bomb guard).

    Cycle test: an alias that resolves to an anchor whose node is still **open**
    (i.e. an ancestor currently on the traversal stack) is a cycle. Aliases to
    anchors whose nodes have already closed are ordinary shared references and stay
    supported. This check matters even though ruamel never composes a cyclic graph:
    instead it silently substitutes `None` for the recursive node, which would
    quietly turn a cyclic alias into a null value (data loss) on export.

    Key paths are tracked from the event stream so diagnostics can name the exact
    location of the offending alias.
    """
    y = YAML(typ="rt")
    count = 0
    # Traversal stack: [kind, path, pending_key, awaiting_value, seq_index, anchor]
    stack: list[dict[str, Any]] = []
    open_anchors: dict[str, tuple[str, ...]] = {}

    def _value_path() -> tuple[str, ...]:
        """Path for the next VALUE node at the current position, updating counters."""
        if not stack:
            return ()
        frame = stack[-1]
        if frame["kind"] == "map":
            key = frame["pending_key"] if frame["awaiting_value"] else "<key>"
            frame["awaiting_value"] = False
            return (*frame["path"], str(key))
        idx = frame["index"]
        frame["index"] = idx + 1
        return (*frame["path"], str(idx))

    try:
        for event in y.parse(StringIO(text)):
            if isinstance(event, AliasEvent):
                count += 1
                if count > settings.max_yaml_aliases:
                    raise CatDomainError(
                        DiagnosticErrorCode.YAML_LIMIT_EXCEEDED,
                        (
                            f"YAML document '{filename}' uses more than "
                            f"{settings.max_yaml_aliases} aliases/anchors; alias-heavy "
                            "documents are rejected as a decompression-bomb guard."
                        ),
                        stage=ProcessingStage.XML_PARSE,
                        http_status=400,
                        recovery_hint=(
                            "Flatten anchored/aliased values into explicit content "
                            "before uploading."
                        ),
                        diagnostics={
                            "filename": filename,
                            "reason": "too_many_aliases",
                            "max_yaml_aliases": settings.max_yaml_aliases,
                        },
                    )
                alias_path = _value_path()
                ancestor_path = open_anchors.get(str(event.anchor)) if event.anchor else None
                if ancestor_path is not None:
                    mark = event.start_mark
                    _raise_cyclic_alias(
                        filename,
                        path=alias_path,
                        ancestor_path=ancestor_path,
                        anchor=str(event.anchor),
                        line=int(getattr(mark, "line", 0)) + 1,
                        column=int(getattr(mark, "column", 0)) + 1,
                    )
            elif isinstance(event, ScalarEvent):
                if stack and stack[-1]["kind"] == "map" and not stack[-1]["awaiting_value"]:
                    stack[-1]["pending_key"] = str(event.value)
                    stack[-1]["awaiting_value"] = True
                elif stack:
                    _value_path()  # consume a sequence slot / map value slot
            elif isinstance(event, (MappingStartEvent, SequenceStartEvent)):
                is_key_position = (
                    bool(stack)
                    and stack[-1]["kind"] == "map"
                    and not stack[-1]["awaiting_value"]
                )
                if is_key_position:
                    node_path = (*stack[-1]["path"], "<complex-key>")
                    stack[-1]["awaiting_value"] = True
                else:
                    node_path = _value_path()
                kind = "map" if isinstance(event, MappingStartEvent) else "seq"
                anchor = str(event.anchor) if event.anchor else None
                stack.append(
                    {
                        "kind": kind,
                        "path": node_path,
                        "pending_key": None,
                        "awaiting_value": False,
                        "index": 0,
                        "anchor": anchor,
                    }
                )
                if anchor:
                    open_anchors[anchor] = node_path
            elif isinstance(event, (MappingEndEvent, SequenceEndEvent)):
                if stack:
                    frame = stack.pop()
                    if frame["anchor"]:
                        open_anchors.pop(frame["anchor"], None)
    except CatDomainError:
        raise
    except YAMLError as exc:
        _raise_malformed(filename, exc)
    return count


def load_yaml_document(text: str, filename: str, settings: Settings) -> LoadedYaml:
    """Safely load YAML text with all security limits enforced (fail closed)."""
    had_bom = text.startswith("\ufeff")
    if had_bom:
        text = text[1:]
    had_crlf = "\r\n" in text

    alias_count = _prescan_events(text, filename, settings)

    y = _make_yaml()
    try:
        data = y.load(text)
    except DuplicateKeyError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = int(getattr(mark, "line", -1)) + 1 if mark is not None else None
        raise CatDomainError(
            DiagnosticErrorCode.YAML_DUPLICATE_KEY,
            (
                f"Duplicate YAML key in '{filename}'"
                + (f" at line {line}" if line else "")
                + "; duplicate keys risk silent localization data loss."
            ),
            stage=ProcessingStage.XML_PARSE,
            http_status=400,
            recovery_hint="Deduplicate the repeated mapping keys before uploading.",
            diagnostics={"filename": filename, "line": line},
        ) from None
    except CatDomainError:
        raise
    except YAMLError as exc:
        _raise_malformed(filename, exc)

    if data is None:
        raise CatDomainError(
            DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE,
            f"YAML document '{filename}' is empty.",
            stage=ProcessingStage.XML_PARSE,
            http_status=400,
            diagnostics={"filename": filename, "reason": "empty_document"},
        )
    if not isinstance(data, CommentedMap):
        raise CatDomainError(
            DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE,
            (
                f"YAML document '{filename}' must be a mapping at the root, "
                f"not {type(data).__name__}."
            ),
            stage=ProcessingStage.XML_PARSE,
            http_status=400,
            recovery_hint=(
                "Upload a localization dictionary (mapping of keys to strings), "
                "not a list or scalar document."
            ),
            diagnostics={"filename": filename, "reason": "root_not_mapping"},
        )

    node_count = _walk_validate(data, filename, settings)
    return LoadedYaml(
        data=data,
        had_bom=had_bom,
        had_crlf=had_crlf,
        alias_count=alias_count,
        node_count=node_count,
    )
