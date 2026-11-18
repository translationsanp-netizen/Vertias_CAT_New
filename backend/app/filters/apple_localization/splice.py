"""Span-surgical editing primitives shared by the three Apple localization exporters.

Every Apple resource is exported by building a list of :class:`TextEdit` records against
the *original decoded text* and applying them right-to-left, so character offsets never
shift while the plan is being built. The plan is the export contract:

* edits never overlap (an overlapping plan is a bug and fails closed);
* only value content spans — the inside of a ``.strings`` value, the text of a
  ``<string>`` element, or the inside of a JSON string token — are ever replaced;
* catalog exports may additionally *insert* a target-language localization, which is
  emitted with the surrounding file's own indentation and key-separator style so the diff
  stays minimal and reviewable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage


@dataclass(frozen=True)
class TextEdit:
    start: int
    end: int
    replacement: str
    reason: str = "value_rewrite"


def _plan_error(message: str, **diagnostics: Any) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
        message,
        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        diagnostics=diagnostics,
    )


def validate_edit_plan(text: str, edits: list[TextEdit]) -> None:
    ordered = sorted(edits, key=lambda edit: (edit.start, edit.end))
    previous_end = -1
    for edit in ordered:
        if edit.start < 0 or edit.end < edit.start or edit.end > len(text):
            raise _plan_error(
                "Apple export plan contains an out-of-range edit.",
                reason="edit_out_of_range",
                edit_start=edit.start,
                edit_end=edit.end,
                text_length=len(text),
            )
        if edit.start < previous_end:
            raise _plan_error(
                "Apple export plan contains overlapping edits.",
                reason="overlapping_edits",
                edit_start=edit.start,
                previous_end=previous_end,
            )
        previous_end = edit.end


def apply_edits(text: str, edits: list[TextEdit]) -> tuple[str, list[tuple[int, int]]]:
    """Apply edits right-to-left; return the new text and each edit's span in the new text."""
    validate_edit_plan(text, edits)
    ordered = sorted(
        enumerate(edits), key=lambda item: (item[1].start, item[1].end), reverse=True
    )
    out = text
    for _index, edit in ordered:
        out = out[: edit.start] + edit.replacement + out[edit.end :]

    # Final span of each replacement: its own start shifted by every edit to its left.
    new_spans: list[tuple[int, int]] = [(0, 0)] * len(edits)
    cumulative = 0
    for index, edit in sorted(
        enumerate(edits), key=lambda item: (item[1].start, item[1].end)
    ):
        start = edit.start + cumulative
        new_spans[index] = (start, start + len(edit.replacement))
        cumulative += len(edit.replacement) - (edit.end - edit.start)
    return out, new_spans


def mask_spans(
    text: str, spans: list[tuple[int, int]], *, marker: str = "\u0000"
) -> str:
    """Blank the given spans so two documents can be compared for equality elsewhere."""
    pieces: list[str] = []
    cursor = 0
    for start, end in sorted(spans):
        pieces.append(text[cursor:start])
        pieces.append(marker)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _line_indent(text: str, position: int) -> str:
    line_start = text.rfind("\n", 0, position)
    if line_start == -1:
        return ""
    prefix = text[line_start + 1 : position]
    return prefix if not prefix.strip() else ""


def json_dump_pretty(
    value: Any,
    *,
    indent_unit: str,
    base_indent: str,
    newline: str,
    key_separator: str = " : ",
) -> str:
    """Serialise a JSON value with the surrounding file's indentation conventions."""
    import json

    if isinstance(value, dict):
        if not value:
            return "{}"
        inner = base_indent + indent_unit
        members = []
        for key, member in value.items():
            rendered = json_dump_pretty(
                member,
                indent_unit=indent_unit,
                base_indent=inner,
                newline=newline,
                key_separator=key_separator,
            )
            members.append(
                f"{inner}{json.dumps(key, ensure_ascii=False)}{key_separator}{rendered}"
            )
        return (
            "{" + newline + ("," + newline).join(members) + newline + base_indent + "}"
        )
    if isinstance(value, list):
        if not value:
            return "[]"
        inner = base_indent + indent_unit
        items = [
            f"{inner}"
            + json_dump_pretty(
                item,
                indent_unit=indent_unit,
                base_indent=inner,
                newline=newline,
                key_separator=key_separator,
            )
            for item in value
        ]
        return "[" + newline + ("," + newline).join(items) + newline + base_indent + "]"
    return json.dumps(value, ensure_ascii=False)


def json_member_insertion_edit(
    text: str,
    *,
    object_span: Any,
    member_key: str,
    member_value: Any,
    indent_unit_hint: str = "  ",
) -> TextEdit:
    """Build the edit that appends one member to an existing JSON object.

    The inserted text copies the indentation and ``" : "`` key separator already used by the
    object, so an Xcode-produced catalog keeps its formatting and the diff contains only the
    new localization.
    """
    open_index = object_span.open_index
    close_index = object_span.close_index
    member_count = object_span.member_count
    newline = object_span.newline or "\n"
    key_separator = object_span.key_separator or " : "

    object_text = text[open_index : close_index + 1]
    if newline not in object_text:
        # Single-line object: keep it on one line.
        import json

        prefix = "," if member_count else ""
        body = (
            f"{_json_key(member_key)}{key_separator}"
            f"{json.dumps(member_value, ensure_ascii=False)}"
        )
        return TextEdit(
            start=close_index,
            end=close_index,
            replacement=f"{prefix} {body}" if prefix else body,
            reason="create_target_localization",
        )

    close_line_start = text.rfind("\n", 0, close_index)
    close_indent = (
        text[close_line_start + 1 : close_index] if close_line_start != -1 else ""
    )
    indent_unit = indent_unit_hint
    if member_count and object_span.indent.startswith(close_indent):
        tail = object_span.indent[len(close_indent) :]
        if tail:
            indent_unit = tail
    if member_count:
        member_indent = object_span.indent or (close_indent + indent_unit)
        rendered = json_dump_pretty(
            member_value,
            indent_unit=indent_unit_hint,
            base_indent=member_indent,
            newline=newline,
            key_separator=key_separator,
        )
        payload = (
            f",{newline}{member_indent}{_json_key(member_key)}{key_separator}{rendered}"
        )
        return TextEdit(
            start=close_line_start,
            end=close_line_start,
            replacement=payload,
            reason="create_target_localization",
        )

    member_indent = close_indent + indent_unit
    rendered = json_dump_pretty(
        member_value,
        indent_unit=indent_unit_hint,
        base_indent=member_indent,
        newline=newline,
        key_separator=key_separator,
    )
    payload = (
        f"{newline}{member_indent}{_json_key(member_key)}{key_separator}{rendered}"
    )
    return TextEdit(
        start=close_line_start,
        end=close_line_start,
        replacement=payload,
        reason="create_target_localization",
    )


def _json_key(key: str) -> str:
    import json

    return json.dumps(key, ensure_ascii=False)


__all__ = [
    "TextEdit",
    "apply_edits",
    "json_dump_pretty",
    "json_member_insertion_edit",
    "mask_spans",
    "validate_edit_plan",
]
