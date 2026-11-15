"""Round-trip GNU gettext PO/POT catalog model (Report §11.5, §1043, §2599).

This module is the format layer only: it tokenizes a PO/POT catalog into ordered
entries that keep their **exact original physical lines**, so an untouched entry can be
re-emitted byte-for-byte while a translated one is re-rendered with the same quoting
style. Everything CAT-specific (identity, segmentation, placeholders, node/segment
records) lives in `parser.py` / `exporter.py`.

Supported structure:
- Entries (`msgctxt`, `msgid`, `msgid_plural`, `msgstr`, `msgstr[n]`) with arbitrary
  multiline literals and C-style escapes (``\\n``, ``\\t``, ``\\"``, ``\\\\``, octal,
  ``\\xHH``, …).
- All comment families preserved verbatim and in order: translator ``#``, extracted
  ``#.``, reference ``#:``, flags ``#,`` and previous-value ``#|``.
- Obsolete entries (``#~``) preserved verbatim and never treated as translatable.
- The header entry (``msgid ""``) parsed into metadata (``Language``, ``Plural-Forms``,
  ``Content-Type``); its raw text is still preserved.
- LF/CRLF line endings, trailing-newline presence, and undecodable structures rejected
  with actionable diagnostics.

Fail-closed rules (all raise structured `CatDomainError`):
- Unparsable line, invalid string escape, unterminated literal → ``PO_MALFORMED``.
- Unknown/duplicate keyword, missing ``msgid`` → ``PO_MALFORMED``.
- Plural inconsistency (bare ``msgstr`` with ``msgid_plural``, duplicated or
  non-contiguous ``msgstr[n]`` indices) → ``PO_INVALID_PLURAL``.
- Duplicate catalog identity (same ``msgctxt`` + ``msgid``) → ``PO_DUPLICATE_MESSAGE``.
- Entry-count / line-length limits → ``PO_LIMIT_EXCEEDED``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

# Physical line shapes (PO is a line-oriented format; every field is
# `keyword "literal"` followed by zero or more continuation literals).
_CATALOG_STAGE = ProcessingStage.INTERCHANGE_PARSE

_KEYWORD_RE = re.compile(
    r"^(?P<keyword>msgctxt|msgid_plural|msgid|msgstr)(?:\[(?P<index>\d+)\])?"
    r"(?P<rest>[ \t].*)?$"
)
_LITERAL_RE = re.compile(r'^"(?P<body>(?:[^"\\]|\\.)*)"[ \t]*$')
_HEADER_LINE_RE = re.compile(r"^(?P<key>[A-Za-z][A-Za-z0-9_-]*):[ \t]?(?P<value>.*)$")
_NPLURALS_RE = re.compile(r"nplurals\s*=\s*(?P<n>\d+)")

# Max length of a single physical source line we are willing to process. gettext
# tooling normally wraps at ~79 columns; a multi-megabyte single line is abusive.
_MAX_RAW_LINE_CHARS = 200_000

_ESCAPE_MAP: dict[str, str] = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "\\": "\\",
    '"': '"',
    "'": "'",
    "?": "?",
}


def _po_error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    filename: str,
    reason: str,
    line: int | None = None,
    recovery_hint: str | None = None,
    extra: dict[str, Any] | None = None,
) -> CatDomainError:
    diagnostics: dict[str, Any] = {"filename": filename, "reason": reason}
    if line is not None:
        diagnostics["line"] = line
    if extra:
        diagnostics.update(extra)
    return CatDomainError(
        code,
        message,
        stage=_CATALOG_STAGE,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics=diagnostics,
    )


def _decode_literal(body: str, *, filename: str, line_no: int) -> str:
    """Decode a PO string literal body (the text between the quotes)."""
    out: list[str] = []
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= n:
            raise _po_error(
                DiagnosticErrorCode.PO_MALFORMED,
                f"Invalid PO string escape at end of literal on line {line_no} of '{filename}'.",
                filename=filename,
                reason="invalid_escape",
                line=line_no,
                recovery_hint="Fix the dangling backslash in the string literal.",
            )
        esc = body[i]
        if esc in _ESCAPE_MAP:
            out.append(_ESCAPE_MAP[esc])
            i += 1
        elif esc == "x":
            i += 1
            digits = ""
            while i < n and len(digits) < 2 and body[i] in "0123456789abcdefABCDEF":
                digits += body[i]
                i += 1
            if not digits:
                raise _po_error(
                    DiagnosticErrorCode.PO_MALFORMED,
                    f"Invalid \\x escape (no hexadecimal digits) on line {line_no} of '{filename}'.",
                    filename=filename,
                    reason="invalid_escape",
                    line=line_no,
                )
            out.append(chr(int(digits, 16)))
        elif esc in "01234567":
            digits = esc
            i += 1
            while i < n and len(digits) < 3 and body[i] in "01234567":
                digits += body[i]
                i += 1
            out.append(chr(int(digits, 8)))
        else:
            raise _po_error(
                DiagnosticErrorCode.PO_MALFORMED,
                (
                    f"Invalid PO string escape '\\{esc}' on line {line_no} of "
                    f"'{filename}'."
                ),
                filename=filename,
                reason="invalid_escape",
                line=line_no,
                recovery_hint="Only gettext/C escapes (\\n, \\t, \\\", \\\\, octal, \\xHH) are valid.",
            )
    return "".join(out)


def escape_literal(value: str) -> str:
    """Encode a value as the body of a PO string literal (deterministic)."""
    out: list[str] = []
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\a":
            out.append("\\a")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "\v":
            out.append("\\v")
        else:
            out.append(ch)
    return "".join(out)


@dataclass
class PoField:
    """One `keyword "literal"` field with its original physical lines."""

    keyword: str
    index: int | None
    value: str
    lines: list[str]
    # Replacement value produced by the exporter; None means "keep the raw lines".
    new_value: str | None = None

    @property
    def is_dirty(self) -> bool:
        return self.new_value is not None and self.new_value != self.value


@dataclass
class CatalogEntry:
    """One catalog entry (header, message, plural message, or obsolete block)."""

    position: int
    comments: list[str] = field(default_factory=list)
    fields: list[PoField] = field(default_factory=list)
    separator: list[str] = field(default_factory=list)
    obsolete: bool = False
    obsolete_lines: list[str] = field(default_factory=list)

    def field(self, keyword: str, index: int | None = None) -> PoField | None:
        for f in self.fields:
            if f.keyword == keyword and f.index == index:
                return f
        return None

    @property
    def msgctxt(self) -> str | None:
        f = self.field("msgctxt")
        return f.value if f is not None else None

    @property
    def msgid(self) -> str:
        f = self.field("msgid")
        return f.value if f is not None else ""

    @property
    def msgid_plural(self) -> str | None:
        f = self.field("msgid_plural")
        return f.value if f is not None else None

    @property
    def is_header(self) -> bool:
        return self.msgid == "" and self.msgctxt is None and self.field("msgstr") is not None

    def msgstr_slots(self) -> list[PoField]:
        """`msgstr` fields in slot order (bare `msgstr` first if present)."""
        slots = [f for f in self.fields if f.keyword == "msgstr"]
        return sorted(slots, key=lambda f: -1 if f.index is None else f.index)

    def flags(self) -> set[str]:
        flags: set[str] = set()
        for line in self.comments:
            if line.startswith("#,"):
                for part in line[2:].split(","):
                    cleaned = part.strip().lower()
                    if cleaned:
                        flags.add(cleaned)
        return flags


@dataclass
class GettextCatalog:
    entries: list[CatalogEntry]
    prefix_lines: list[str]
    had_crlf: bool
    trailing_newline: bool
    header: dict[str, str]
    template: bool = True

    @property
    def header_entry(self) -> CatalogEntry | None:
        for entry in self.entries:
            if entry.is_header and not entry.obsolete:
                return entry
        return None

    @property
    def language(self) -> str:
        return (self.header.get("language") or "").strip()

    @property
    def charset(self) -> str:
        content_type = self.header.get("content-type") or ""
        for part in content_type.split(";"):
            key, _, val = part.partition("=")
            if key.strip().lower() == "charset":
                return val.strip().strip('"')
        return ""

    @property
    def plural_slots(self) -> int:
        plural_forms = self.header.get("plural-forms") or ""
        match = _NPLURALS_RE.search(plural_forms)
        if match:
            try:
                return max(1, int(match.group("n")))
            except ValueError:  # pragma: no cover — regex guarantees digits
                return 2
        return 2


def _parse_header_value(value: str) -> dict[str, str]:
    header: dict[str, str] = {}
    for line in value.split("\n"):
        if not line.strip():
            continue
        match = _HEADER_LINE_RE.match(line.strip())
        if match:
            header[match.group("key").lower()] = match.group("value").strip()
    return header


def _split_lines(text: str, *, filename: str) -> tuple[list[str], bool, bool]:
    """Split into logical lines; return (lines, had_crlf, trailing_newline)."""
    had_crlf = "\r\n" in text
    trailing_newline = text.endswith("\n")
    raw_lines = text.split("\n")
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()
    lines: list[str] = []
    for idx, line in enumerate(raw_lines, start=1):
        line = line.removesuffix("\r")
        if len(line) > _MAX_RAW_LINE_CHARS:
            raise _po_error(
                DiagnosticErrorCode.PO_LIMIT_EXCEEDED,
                (
                    f"Line {idx} of '{filename}' is {len(line)} characters, exceeding the "
                    f"maximum of {_MAX_RAW_LINE_CHARS} characters per PO line."
                ),
                filename=filename,
                reason="line_too_long",
                line=idx,
                extra={"max_line_chars": _MAX_RAW_LINE_CHARS},
            )
        lines.append(line)
    return lines, had_crlf, trailing_newline


def load_catalog(
    text: str,
    filename: str,
    *,
    max_entries: int = 100_000,
) -> GettextCatalog:
    """Tokenize and validate a PO/POT catalog (fail closed, no translatable semantics)."""
    lines, had_crlf, trailing_newline = _split_lines(text, filename=filename)

    prefix: list[str] = []
    entries: list[CatalogEntry] = []
    cur_comments: list[str] = []
    cur_fields: list[PoField] = []
    cur_obsolete: list[str] = []
    cur_field: PoField | None = None

    def _flush(separator: list[str]) -> None:
        nonlocal cur_comments, cur_fields, cur_obsolete, cur_field
        if cur_obsolete:
            entries.append(
                CatalogEntry(
                    position=len(entries),
                    obsolete=True,
                    obsolete_lines=cur_obsolete,
                    comments=list(cur_comments),
                    separator=separator,
                )
            )
        elif cur_fields:
            entries.append(
                CatalogEntry(
                    position=len(entries),
                    comments=list(cur_comments),
                    fields=cur_fields,
                    separator=separator,
                )
            )
        elif cur_comments:
            # Trailing comment block with no fields: keep it attached to the previous
            # entry's separator so it still round-trips verbatim.
            if entries:
                entries[-1].separator.extend(cur_comments)
            else:
                prefix.extend(cur_comments)
        cur_comments = []
        cur_fields = []
        cur_obsolete = []
        cur_field = None

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()

        if not stripped:
            _flush([line])
            continue

        if line.startswith("#~"):
            if cur_fields:
                _flush([])
            cur_obsolete.append(line)
            continue

        if line.startswith("#"):
            if cur_fields or cur_obsolete:
                _flush([])
            cur_comments.append(line)
            continue

        keyword_match = _KEYWORD_RE.match(stripped)
        if keyword_match:
            keyword = keyword_match.group("keyword")
            index_raw = keyword_match.group("index")
            if keyword != "msgstr" and index_raw is not None:
                raise _po_error(
                    DiagnosticErrorCode.PO_MALFORMED,
                    (
                        f"Indexed keyword '{keyword}[{index_raw}]' on line {idx} of "
                        f"'{filename}' is not valid gettext syntax."
                    ),
                    filename=filename,
                    reason="invalid_keyword",
                    line=idx,
                )
            if cur_field is not None and not cur_field.lines:
                # A keyword line must be followed by a literal.
                raise _po_error(
                    DiagnosticErrorCode.PO_MALFORMED,
                    f"Keyword '{cur_field.keyword}' on line {idx - 1} of '{filename}' has no string value.",
                    filename=filename,
                    reason="missing_string",
                    line=idx - 1,
                )
            field_value_lines: list[str] = []
            rest = (keyword_match.group("rest") or "").strip()
            value = ""
            if rest:
                literal_match = _LITERAL_RE.match(rest)
                if literal_match is None:
                    raise _po_error(
                        DiagnosticErrorCode.PO_MALFORMED,
                        (
                            f"Invalid string literal after '{keyword}' on line {idx} of "
                            f"'{filename}'."
                        ),
                        filename=filename,
                        reason="invalid_literal",
                        line=idx,
                        recovery_hint=(
                            "String literals must be double-quoted on a single line; "
                            "use continuation lines for multi-line values."
                        ),
                    )
                value = _decode_literal(
                    literal_match.group("body"), filename=filename, line_no=idx
                )
                field_value_lines = [line]
            cur_field = PoField(
                keyword=keyword,
                index=int(index_raw) if index_raw is not None else None,
                value=value,
                lines=field_value_lines,
            )
            cur_fields.append(cur_field)
            continue

        if line.startswith('"'):
            if cur_field is None:
                raise _po_error(
                    DiagnosticErrorCode.PO_MALFORMED,
                    (
                        f"Continuation string on line {idx} of '{filename}' does not "
                        "follow any msgid/msgstr keyword."
                    ),
                    filename=filename,
                    reason="orphan_continuation",
                    line=idx,
                )
            literal_match = _LITERAL_RE.match(stripped)
            if literal_match is None:
                raise _po_error(
                    DiagnosticErrorCode.PO_MALFORMED,
                    f"Malformed continuation string on line {idx} of '{filename}'.",
                    filename=filename,
                    reason="invalid_literal",
                    line=idx,
                )
            cur_field.value += _decode_literal(
                literal_match.group("body"), filename=filename, line_no=idx
            )
            cur_field.lines.append(line)
            continue

        raise _po_error(
            DiagnosticErrorCode.PO_MALFORMED,
            (
                f"Unrecognized PO syntax on line {idx} of '{filename}': "
                f"'{stripped[:60]}'."
            ),
            filename=filename,
            reason="unknown_line",
            line=idx,
            recovery_hint=(
                "Only comments (#), obsolete blocks (#~), msgctxt/msgid/msgid_plural/"
                "msgstr keywords and quoted continuation lines are valid."
            ),
        )

    if cur_field is not None and not cur_field.lines:
        raise _po_error(
            DiagnosticErrorCode.PO_MALFORMED,
            f"Final keyword '{cur_field.keyword}' in '{filename}' has no string value.",
            filename=filename,
            reason="missing_string",
        )
    _flush([])

    if len(entries) > max_entries:
        raise _po_error(
            DiagnosticErrorCode.PO_LIMIT_EXCEEDED,
            (
                f"PO catalog '{filename}' declares {len(entries)} entries, exceeding the "
                f"maximum of {max_entries}."
            ),
            filename=filename,
            reason="too_many_entries",
            extra={"max_gettext_entries": max_entries, "entry_count": len(entries)},
        )

    _validate_entries(entries, filename)

    header_entry = next((e for e in entries if not e.obsolete and e.is_header), None)
    header: dict[str, str] = {}
    if header_entry is not None:
        header_field = header_entry.field("msgstr")
        if header_field is not None:
            header = _parse_header_value(header_field.value)

    return GettextCatalog(
        entries=entries,
        prefix_lines=prefix,
        had_crlf=had_crlf,
        trailing_newline=trailing_newline,
        header=header,
    )


def _validate_entries(entries: list[CatalogEntry], filename: str) -> None:
    seen_identity: dict[tuple[str | None, str], int] = {}
    for entry in entries:
        if entry.obsolete:
            continue
        keyword_counts: dict[str, int] = {}
        for f in entry.fields:
            key = f.keyword if f.index is None else f"{f.keyword}[{f.index}]"
            keyword_counts[key] = keyword_counts.get(key, 0) + 1
            if keyword_counts[key] > 1:
                raise _po_error(
                    DiagnosticErrorCode.PO_MALFORMED,
                    f"Duplicate '{key}' field in an entry of '{filename}'.",
                    filename=filename,
                    reason="duplicate_field",
                    extra={"field": key},
                )
        if entry.field("msgid") is None:
            raise _po_error(
                DiagnosticErrorCode.PO_MALFORMED,
                f"Catalog entry #{entry.position + 1} in '{filename}' has no 'msgid'.",
                filename=filename,
                reason="missing_msgid",
            )

        plural_field = entry.field("msgid_plural")
        bare_msgstr = entry.field("msgstr")
        indexed = [f.index for f in entry.fields if f.keyword == "msgstr" and f.index is not None]

        if plural_field is not None:
            if bare_msgstr is not None:
                raise _po_error(
                    DiagnosticErrorCode.PO_INVALID_PLURAL,
                    (
                        f"Plural entry (msgid '{entry.msgid[:40]}') in '{filename}' uses a bare "
                        "'msgstr'; plural entries require indexed 'msgstr[n]' slots."
                    ),
                    filename=filename,
                    reason="plural_bare_msgstr",
                    extra={"msgid": entry.msgid[:120]},
                )
            if not indexed:
                raise _po_error(
                    DiagnosticErrorCode.PO_INVALID_PLURAL,
                    (
                        f"Plural entry (msgid '{entry.msgid[:40]}') in '{filename}' declares "
                        "msgid_plural but has no 'msgstr[n]' slots."
                    ),
                    filename=filename,
                    reason="plural_missing_slots",
                    extra={"msgid": entry.msgid[:120]},
                )
            if sorted(indexed) != list(range(len(indexed))):
                raise _po_error(
                    DiagnosticErrorCode.PO_INVALID_PLURAL,
                    (
                        f"Plural entry (msgid '{entry.msgid[:40]}') in '{filename}' has "
                        f"non-contiguous msgstr indices {sorted(indexed)}; slots must start "
                        "at 0 and have no gaps."
                    ),
                    filename=filename,
                    reason="plural_index_gap",
                    extra={"indices": sorted(indexed), "msgid": entry.msgid[:120]},
                )
        else:
            if indexed:
                raise _po_error(
                    DiagnosticErrorCode.PO_INVALID_PLURAL,
                    (
                        f"Entry (msgid '{entry.msgid[:40]}') in '{filename}' uses indexed "
                        "'msgstr[n]' without a 'msgid_plural'."
                    ),
                    filename=filename,
                    reason="indexed_msgstr_without_plural",
                    extra={"msgid": entry.msgid[:120]},
                )
            if bare_msgstr is None and not entry.is_header:
                raise _po_error(
                    DiagnosticErrorCode.PO_MALFORMED,
                    (
                        f"Entry (msgid '{entry.msgid[:40]}') in '{filename}' has no 'msgstr' "
                        "field."
                    ),
                    filename=filename,
                    reason="missing_msgstr",
                    extra={"msgid": entry.msgid[:120]},
                )

        identity = (entry.msgctxt, entry.msgid)
        if entry.is_header:
            continue
        if identity in seen_identity:
            raise _po_error(
                DiagnosticErrorCode.PO_DUPLICATE_MESSAGE,
                (
                    f"Duplicate catalog identity in '{filename}': msgid "
                    f"'{entry.msgid[:60]}'"
                    + (f" with msgctxt '{entry.msgctxt}'" if entry.msgctxt is not None else "")
                    + f" (entries #{seen_identity[identity] + 1} and #{entry.position + 1}). "
                    "Duplicate message identities risk silently losing translations."
                ),
                filename=filename,
                reason="duplicate_message_identity",
                extra={
                    "msgid": entry.msgid[:200],
                    "msgctxt": entry.msgctxt,
                    "first_entry": seen_identity[identity] + 1,
                    "second_entry": entry.position + 1,
                },
            )
        seen_identity[identity] = entry.position


def is_plural_entry(entry: CatalogEntry) -> bool:
    return entry.field("msgid_plural") is not None


def entry_slot_count(entry: CatalogEntry) -> int:
    """Number of translation slots the entry physically declares."""
    if is_plural_entry(entry):
        return len([f for f in entry.fields if f.keyword == "msgstr"])
    return 1 if entry.field("msgstr") is not None else 0


def render_field(field: PoField) -> list[str]:
    """Render a field, reusing the original physical lines unless it changed."""
    if not field.is_dirty:
        if field.lines:
            return list(field.lines)
        # Field had no literal on the keyword line (lenient parse); render it now.
        return _render_value(
            field.keyword, field.value, multiline=False, index=field.index
        )

    original_multiline = len(field.lines) > 1
    return _render_value(
        field.keyword,
        str(field.new_value),
        multiline=original_multiline,
        index=field.index,
    )


def _render_value(
    keyword: str, value: str, *, multiline: bool, index: int | None = None
) -> list[str]:
    """Render `keyword "..."` using single-line or canonical multi-line style."""
    physical = keyword if index is None else f"{keyword}[{index}]"
    needs_multiline = multiline or "\n" in value
    if not needs_multiline:
        return [f'{physical} "{escape_literal(value)}"']
    pieces = value.split("\n")
    out = [f'{physical} ""']
    last = len(pieces) - 1
    for idx, piece in enumerate(pieces):
        if idx == last:
            if piece:
                out.append(f'"{escape_literal(piece)}"')
        else:
            out.append(f'"{escape_literal(piece)}\\n"')
    return out


def serialize_catalog(catalog: GettextCatalog) -> str:
    """Serialize the catalog back to text (deterministic, order preserving)."""
    newline = "\r\n" if catalog.had_crlf else "\n"
    lines: list[str] = list(catalog.prefix_lines)
    for entry in catalog.entries:
        if entry.obsolete:
            lines.extend(entry.obsolete_lines)
            lines.extend(entry.separator)
            continue
        lines.extend(entry.comments)
        for f in entry.fields:
            lines.extend(render_field(f))
        lines.extend(entry.separator)
    text = newline.join(lines)
    if catalog.trailing_newline:
        text += newline
    return text
