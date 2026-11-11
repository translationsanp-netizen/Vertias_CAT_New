"""Structured Localization JSON parser, RFC 6901 JSON Pointer mapper, and placeholder protector.

Implements Report §11.5, §12, §13, and §24.1:
- Enforces valid UTF-8, strict JSON syntax (`JSON_MALFORMED`), and max nesting depth
- Never mutates object keys, array lengths, booleans, numbers, or `null` values
- Supports nested i18next JSON, Flutter/ARB `@key` metadata (attaching `@key.description`
  to the segment breadcrumb), and Chrome/WebExtension `{"message": "...", "description": "..."}`
- Protects `{{var}}`, `{0}`, `{name}`, `%1$s`, `%s`, `$t(key)` as `<phN/>` placeholders and
  paired inline HTML / React-i18next tags (`<0>...</0>`, `<strong>...</strong>`) as `<gN>`
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import TagSpec
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    protect_placeholders_in_text,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.security.archive_guard import validate_utf8_text_document_safety
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

NON_TRANSLATABLE_JSON_KEYS = {
    "id",
    "uuid",
    "guid",
    "slug",
    "url",
    "uri",
    "href",
    "src",
    "icon",
    "locale",
    "lang",
    "language",
    "type",
    "mimetype",
    "mime_type",
    "sha256",
    "checksum",
    "version",
    "route",
    "path",
    "color",
    "code",
    "key",
}

_URL_OR_TECH_VALUE_RE = re.compile(
    r"^(?:https?://\S+|mailto:\S+|/[A-Za-z0-9_./\-]+|#[0-9A-Fa-f]{3,8}|[0-9a-fA-F]{8}-[0-9a-fA-F\-]{27}|\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+\-]\d{2}:?\d{2})?)?)$"
)

# Inline paired tags common in i18next / React localization strings: <0>...</0>, <b>...</b>, <a href="...">...</a>
_JSON_INLINE_PAIRED_RE = re.compile(
    r"<(?P<tag>\d+|[A-Za-z][A-Za-z0-9]*)(?P<attrs>(?:\s+[^<>]*?)?)>(?P<inner>.*?)</(?P=tag)>",
    re.DOTALL,
)
_JSON_INLINE_VOID_RE = re.compile(r"<(?P<vtag>br|hr|wbr)(?P<vattrs>\s*/?)>", re.IGNORECASE)
_INDENT_DETECT_RE = re.compile(r"\n([ \t]+)\S")


def _load_json_rejecting_duplicate_keys(text: str, filename: str) -> Any:
    """Parse JSON while failing closed if any object contains duplicate keys."""

    def _no_duplicates_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise CatDomainError(
                    DiagnosticErrorCode.JSON_MALFORMED,
                    f"Duplicate JSON object key '{k}' detected in '{filename}'; duplicate keys risk silent localization data loss.",
                    stage=ProcessingStage.XML_PARSE,
                    recovery_hint="Deduplicate keys in the JSON object before uploading.",
                    diagnostics={"filename": filename, "duplicate_key": k},
                )
            out[k] = v
        return out

    return json.loads(text, object_pairs_hook=_no_duplicates_hook)


def detect_json_formatting(text: str) -> dict[str, Any]:
    """Detect indentation and trailing-newline conventions of the source JSON text."""
    m = _INDENT_DETECT_RE.search(text)
    indent: int | str | None = None
    if m:
        ws = m.group(1)
        if ws.startswith("\t"):
            indent = "\t"
        else:
            indent = len(ws)
    elif "\n" in text.strip():
        indent = 2

    compact_colon = indent is None and '": "' not in text and '":' in text
    return {
        "indent": indent,
        "compact_colon": compact_colon,
        "trailing_newline": text.endswith("\n"),
        "crlf": "\r\n" in text,
    }


def _check_json_depth(value: Any, filename: str, max_depth: int) -> None:
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        cur, depth = stack.pop()
        if depth > max_depth:
            raise CatDomainError(
                DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
                f"JSON document '{filename}' exceeds maximum nesting depth ({max_depth}).",
                stage=ProcessingStage.XML_PARSE,
                diagnostics={"filename": filename, "max_depth": max_depth},
            )
        if isinstance(cur, dict):
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))


def _escape_json_pointer_token(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def convert_json_string_to_tagged(
    raw_val: str,
    tag_registry: dict[str, TagSpec],
    counters: list[int],  # [g_seq, x_seq, ph_seq]
) -> str:
    """Convert inline React-i18next/HTML tags and interpolation tokens in a JSON string into CAT tags."""
    out: list[str] = []
    pos = 0
    for match in _JSON_INLINE_PAIRED_RE.finditer(raw_val):
        start, end = match.span()
        if start > pos:
            chunk = _convert_void_and_placeholders(raw_val[pos:start], tag_registry, counters)
            out.append(chunk)
        tname = match.group("tag")
        tattrs = match.group("attrs") or ""
        inner_raw = match.group("inner")
        inner_tagged = convert_json_string_to_tagged(inner_raw, tag_registry, counters)
        code = f"g{counters[0]}"
        counters[0] += 1
        tag_registry[code] = TagSpec(
            tag_code=code,
            kind="open",
            pair_code=code,
            display_label=f"<{tname}>" if tname.isdigit() else tname,
            native_ref={"json_kind": "paired_tag", "open_raw": f"<{tname}{tattrs}>", "close_raw": f"</{tname}>"},
        )
        out.append(f"<{code}>{inner_tagged}</{code}>")
        pos = end

    if pos < len(raw_val):
        out.append(_convert_void_and_placeholders(raw_val[pos:], tag_registry, counters))
    return "".join(out)


def _convert_void_and_placeholders(
    chunk: str,
    tag_registry: dict[str, TagSpec],
    counters: list[int],
) -> str:
    parts: list[str] = []
    pos = 0
    for m in _JSON_INLINE_VOID_RE.finditer(chunk):
        s, e = m.span()
        if s > pos:
            protected, counters[2] = protect_placeholders_in_text(chunk[pos:s], tag_registry, counters[2])
            parts.append(protected)
        raw_v = m.group(0)
        code = f"x{counters[1]}"
        counters[1] += 1
        tag_registry[code] = TagSpec(
            tag_code=code,
            kind="standalone",
            pair_code=None,
            display_label=m.group("vtag").lower(),
            native_ref={"json_kind": "void_tag", "raw": raw_v},
        )
        parts.append(f"<{code}/>")
        pos = e
    if pos < len(chunk):
        protected, counters[2] = protect_placeholders_in_text(chunk[pos:], tag_registry, counters[2])
        parts.append(protected)
    return "".join(parts)


def _is_translatable_json_string(val: str) -> bool:
    stripped = val.strip()
    if not stripped:
        return False
    if _URL_OR_TECH_VALUE_RE.match(stripped):
        return False
    # Must contain at least one alphabetic letter (any script: Latin, Arabic/Dari/Pashto, Cyrillic, CJK, etc.)
    return any(ch.isalpha() for ch in stripped)


def parse_json_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse a structured localization `.json` file into deterministic JSON Pointer nodes & segments."""
    opts = extraction_options or {}
    include_keys = {str(k).lower() for k in (opts.get("include_keys") or [])}
    exclude_keys = (set(NON_TRANSLATABLE_JSON_KEYS) - include_keys) | {
        str(k).lower() for k in (opts.get("exclude_keys") or [])
    }
    segment_sentences = bool(opts.get("segment_sentences", True))

    detected = detect_and_validate_document(file_path, filename, settings)
    text, had_bom, _raw = validate_utf8_text_document_safety(file_path, filename, settings)

    try:
        data = _load_json_rejecting_duplicate_keys(text, filename)
    except json.JSONDecodeError as exc:
        raise CatDomainError(
            DiagnosticErrorCode.JSON_MALFORMED,
            f"Malformed JSON syntax in '{filename}' at line {exc.lineno}, column {exc.colno}: {exc.msg}.",
            stage=ProcessingStage.XML_PARSE,
            recovery_hint="Fix the JSON syntax error (trailing commas, unquoted keys, or unescaped quotes) before uploading.",
            diagnostics={"filename": filename, "lineno": exc.lineno, "colno": exc.colno},
        ) from exc

    _check_json_depth(data, filename, settings.max_xml_depth)
    fmt_meta = detect_json_formatting(text)
    fmt_meta["had_bom"] = had_bom

    nodes: list[ExtractedNodeData] = []
    warnings: list[dict[str, Any]] = []
    node_order = 0
    global_seg_ordinal = 0

    def _emit_json_leaf(
        raw_val: str,
        key_path: list[str | int],
        pointer: str,
        crumb: str,
        dev_note: str | None = None,
    ) -> None:
        nonlocal node_order, global_seg_ordinal
        if not _is_translatable_json_string(raw_val):
            return
        tag_reg: dict[str, TagSpec] = {}
        tagged_str = convert_json_string_to_tagged(raw_val, tag_reg, [1, 1, 1])
        if not tagged_str.strip():
            return

        leading_ws = tagged_str[: len(tagged_str) - len(tagged_str.lstrip())]
        trailing_ws = tagged_str[len(tagged_str.rstrip()) :]
        core_tagged = tagged_str.strip()

        segs, glue_plan, global_seg_ordinal = build_segments_for_tagged_block(
            tagged_block_text=core_tagged,
            tag_registry=tag_reg,
            part_name=filename,
            structural_path=pointer,
            source_locale=source_locale,
            segmentation_profile_version=segmentation_profile_version,
            starting_global_ordinal=global_seg_ordinal,
            segment_sentences=segment_sentences,
        )
        if not segs:
            return

        full_crumb = f"{crumb} ({dev_note})" if dev_note else crumb
        node_order += 1
        nodes.append(
            ExtractedNodeData(
                order_index=node_order,
                node_type="json_value",
                story_kind="json",
                part_name=filename,
                structural_path=pointer,
                breadcrumb=full_crumb,
                locator_json={
                    "kind": "json_string",
                    "key_path": key_path,
                    "json_pointer": pointer,
                    "developer_note": dev_note,
                    "leading_ws": leading_ws,
                    "trailing_ws": trailing_ws,
                    "glue_plan": glue_plan,
                    "tag_registry": serialize_tag_registry(tag_reg),
                    **fmt_meta,
                },
                translatable=True,
                segments=segs,
            )
        )

    def _walk(cur: Any, key_path: list[str | int], pointer: str, crumb: str) -> None:
        if isinstance(cur, dict):
            # Detect Chrome / WebExtension / FormatJS message object: {"message": "...", "description": "..."}
            if (
                "message" in cur
                and isinstance(cur["message"], str)
                and set(cur.keys()) <= {"message", "description", "placeholders", "meaning"}
            ):
                desc = str(cur.get("description") or "").strip() or None
                msg_ptr = f"{pointer}/message"
                _emit_json_leaf(
                    cur["message"],
                    [*key_path, "message"],
                    msg_ptr,
                    f"{crumb}.message" if crumb else "message",
                    dev_note=desc,
                )
                return

            for k, v in cur.items():
                k_str = str(k)
                # Skip ARB / Flutter metadata keys ("@@locale", "@welcomeMessage")
                if k_str.startswith("@"):
                    continue
                if k_str.lower() in exclude_keys and isinstance(v, str):
                    continue

                arb_meta = cur.get(f"@{k_str}")
                dev_note: str | None = None
                if isinstance(arb_meta, dict) and isinstance(arb_meta.get("description"), str):
                    dev_note = arb_meta["description"].strip() or None

                next_ptr = f"{pointer}/{_escape_json_pointer_token(k_str)}"
                next_crumb = f"{crumb}.{k_str}" if crumb else k_str
                if isinstance(v, str):
                    _emit_json_leaf(v, [*key_path, k_str], next_ptr, next_crumb, dev_note=dev_note)
                elif isinstance(v, (dict, list)):
                    _walk(v, [*key_path, k_str], next_ptr, next_crumb)

        elif isinstance(cur, list):
            for i, item in enumerate(cur):
                next_ptr = f"{pointer}/{i}"
                next_crumb = f"{crumb}[{i}]" if crumb else f"[{i}]"
                if isinstance(item, str):
                    _emit_json_leaf(item, [*key_path, i], next_ptr, next_crumb)
                elif isinstance(item, (dict, list)):
                    _walk(item, [*key_path, i], next_ptr, next_crumb)

        elif isinstance(cur, str) and not key_path:
            _emit_json_leaf(cur, [], "#", "root")

    _walk(data, [], "#", "")

    return finalize_parsed_document(
        detected=detected,
        nodes=nodes,
        warnings=warnings,
    )
