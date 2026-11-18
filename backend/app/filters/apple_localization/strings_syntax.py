"""``.strings`` (Apple OpenStep "old-style" string table) syntax, spans and escaping.

A ``.strings`` file is an ordered table of ``"key" = "value";`` entries with optional
``/* … */`` (and ``// …``) comments. Apple documents two on-disk spellings — the OpenStep
text form implemented here and an XML property-list form; the property-list spelling is
refused with a typed, actionable diagnostic instead of being fed through a generic XML
filter (which would lose the key/value identity).

Parsing rules implemented (all fail closed):

* quoted and unquoted scalars (``"Key" = "Value";`` / ``Key = Value;``), Apple allows both;
* escapes ``\\n \\t \\r \\" \\' \\\\ \\a \\b \\f \\v``, ``\\Uxxxx`` (Apple's old-style Unicode
  escape), ``\\uxxxx`` (accepted, because real Xcode-adjacent tooling emits it) and octal
  ``\\ooo`` in the ASCII range. Octal escapes in the NeXTSTEP high range (``\\200``-``\\377``)
  are **refused**, not decoded through Latin-1: guessing that mapping would silently corrupt
  Arabic/Dari/Pashto text;
* every entry keeps the exact character span of its key and value, so export can rewrite
  only the value content of the entries it is authorised to change;
* a duplicated key is a hard error (``APPLE_STRINGS_DUPLICATE_KEY``): Apple's runtime picks
  one of the two definitions non-deterministically, so silently overwriting either one would
  lose a translation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

_SIMPLE_ESCAPES: dict[str, str] = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    '"': '"',
    "'": "'",
    "\\": "\\",
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "v": "\v",
}

#: Characters escaped on write so the emitted value re-parses to the same string.
_WRITE_ESCAPES: dict[str, str] = {
    "\\": "\\\\",
    '"': '\\"',
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}

_UNQUOTED_STOP = set(' \t\r\n=;"/')


@dataclass(frozen=True)
class StringsEntry:
    key: str
    value: str
    key_span: tuple[int, int]
    value_span: tuple[int, int]
    value_quoted: bool
    key_quoted: bool
    comment: str | None
    line_number: int

    @property
    def structural_path(self) -> str:
        return self.key


@dataclass
class StringsDocument:
    entries: list[StringsEntry]
    comments_count: int = 0
    warnings: list[dict[str, Any]] = field(default_factory=list)
    had_crlf: bool = False

    def by_key(self) -> dict[str, StringsEntry]:
        return {entry.key: entry for entry in self.entries}


def _error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    filename: str,
    reason: str,
    recovery_hint: str,
    offset: int | None = None,
    **diagnostics: Any,
) -> CatDomainError:
    payload: dict[str, Any] = {"filename": filename, "reason": reason}
    if offset is not None:
        payload["offset"] = offset
    payload.update(diagnostics)
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.SEGMENT_EXTRACT
        if code is DiagnosticErrorCode.APPLE_STRINGS_MALFORMED_ESCAPE
        else ProcessingStage.FORMAT_DETECT,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics=payload,
    )


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def looks_like_strings_text(text: str) -> bool:
    """Cheap structural probe: is this plausibly an OpenStep ``.strings`` table?"""
    stripped = text.lstrip("\ufeff \t\r\n")
    if not stripped:
        return False
    if stripped.startswith(("<?xml", "<!DOCTYPE", "bplist00", "{", "[")):
        return False
    return "=" in stripped and ";" in stripped


def is_xml_plist_strings(text: str) -> bool:
    """Apple also allows a property-list spelling of ``.strings`` (out of scope here)."""
    stripped = text.lstrip("\ufeff \t\r\n")
    return stripped.startswith(("<?xml", "<!DOCTYPE"))


def is_binary_plist(raw: bytes) -> bool:
    return raw.startswith(b"bplist00")


def decode_apple_escape(
    text: str,
    start: int,
    *,
    filename: str,
) -> tuple[str, int]:
    """Decode the escape sequence beginning at ``text[start] == '\\\\'``."""
    offset = start + 1
    if offset >= len(text):
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED_ESCAPE,
            f"Strings file '{filename}' ends with a dangling backslash escape.",
            filename=filename,
            reason="dangling_backslash",
            offset=start,
            recovery_hint='Escape a literal backslash as "\\\\" or remove the trailing backslash.',
        )
    char = text[offset]
    if char in _SIMPLE_ESCAPES:
        return _SIMPLE_ESCAPES[char], offset + 1
    if char in ("U", "u"):
        digits = text[offset + 1 : offset + 5]
        if len(digits) != 4 or any(c not in "0123456789abcdefABCDEF" for c in digits):
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGS_MALFORMED_ESCAPE,
                f"Strings file '{filename}' has a malformed \\{char} Unicode escape.",
                filename=filename,
                reason="invalid_unicode_escape",
                offset=start,
                recovery_hint=(
                    "Apple's old-style syntax spells Unicode escapes as \\U followed by "
                    "exactly four hexadecimal digits (for example \\U0645)."
                ),
            )
        return chr(int(digits, 16)), offset + 5
    if char.isdigit() and char in "01234567":
        digits = char
        cursor = offset + 1
        while cursor < len(text) and len(digits) < 3 and text[cursor] in "01234567":
            digits += text[cursor]
            cursor += 1
        value = int(digits, 8)
        if value > 0x7F:
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGS_MALFORMED_ESCAPE,
                (
                    f"Strings file '{filename}' uses the octal escape '\\{digits}', which "
                    "encodes a byte above 0x7F."
                ),
                filename=filename,
                reason="nextstep_high_octal_unsupported",
                offset=start,
                recovery_hint=(
                    "Replace the octal escape with the character itself (UTF-8 file) or with "
                    "a \\Uxxxx escape. High octal escapes use the NeXTSTEP character set, "
                    "which this workflow deliberately refuses to guess."
                ),
            )
        return chr(value), cursor
    raise _error(
        DiagnosticErrorCode.APPLE_STRINGS_MALFORMED_ESCAPE,
        f"Strings file '{filename}' contains an unsupported backslash escape.",
        filename=filename,
        reason="unknown_escape",
        offset=start,
        recovery_hint=(
            "Supported escapes: \\n \\t \\r \\\" \\' \\\\ \\a \\b \\f \\v \\Uxxxx and octal "
            "\\ooo (ASCII range)."
        ),
    )


def encode_strings_value(value: str) -> str:
    """Escape a decoded value for emission into a quoted ``.strings`` value span."""
    out: list[str] = []
    for ch in value:
        if ch in _WRITE_ESCAPES:
            out.append(_WRITE_ESCAPES[ch])
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\U{ord(ch):04x}")
        else:
            out.append(ch)
    return "".join(out)


def _read_scalar(
    text: str,
    start: int,
    *,
    filename: str,
    what: str,
) -> tuple[str, int, int, bool]:
    """Read a quoted or unquoted scalar. Returns ``(decoded, content_start, end, quoted)``."""
    length = len(text)
    if start >= length:
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
            f"Strings file '{filename}' ends where a {what} was expected.",
            filename=filename,
            reason="unexpected_end_of_file",
            offset=start,
            recovery_hint=f'Add the missing {what} ("key" = "value";).',
        )
    if text[start] == '"':
        cursor = start + 1
        content_start = cursor
        buffer: list[str] = []
        while cursor < length:
            ch = text[cursor]
            if ch == '"':
                return "".join(buffer), content_start, cursor, True
            if ch == "\\":
                decoded, cursor = decode_apple_escape(text, cursor, filename=filename)
                buffer.append(decoded)
                continue
            if ch == "\n":
                raise _error(
                    DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
                    f"Strings file '{filename}' has an unterminated quoted string.",
                    filename=filename,
                    reason="unterminated_string",
                    offset=start,
                    recovery_hint=(
                        "Close the quote on the same line; Apple's old-style syntax has no "
                        "multi-line literals (use \\n for a line break)."
                    ),
                )
            buffer.append(ch)
            cursor += 1
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
            f"Strings file '{filename}' ends inside a quoted string.",
            filename=filename,
            reason="unterminated_string",
            offset=start,
            recovery_hint="Close the quoted string before the end of the file.",
        )

    cursor = start
    while cursor < length and text[cursor] not in _UNQUOTED_STOP:
        cursor += 1
    if cursor == start:
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
            f"Strings file '{filename}' has an unexpected character where a {what} was expected.",
            filename=filename,
            reason="unexpected_character",
            offset=start,
            recovery_hint=(
                "Expected the shape \"key\" = \"value\"; — check for a stray '=' , ';' or quote."
            ),
        )
    return text[start:cursor], start, cursor, False


def parse_strings_document(
    text: str,
    filename: str,
    *,
    max_units: int,
) -> StringsDocument:
    """Parse a ``.strings`` table into ordered, span-annotated entries."""
    if is_xml_plist_strings(text):
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGS_UNSUPPORTED_STRUCTURE,
            (
                f"Strings file '{filename}' uses Apple's XML property-list spelling, which "
                "this workflow does not import."
            ),
            filename=filename,
            reason="xml_plist_strings",
            recovery_hint=(
                "Convert it to the standard OpenStep .strings syntax first "
                "(`plutil -convert strings -o Localizable.strings Localizable.plist`) and "
                "upload again. Guessing key/value identity from an arbitrary plist would "
                "risk mistranslating the wrong string."
            ),
        )

    entries: list[StringsEntry] = []
    comments = 0
    warnings: list[dict[str, Any]] = []
    pending_comment: str | None = None
    length = len(text)
    i = 0
    seen_keys: dict[str, int] = {}
    duplicate_examples: list[dict[str, Any]] = []

    while i < length:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end == -1:
                raise _error(
                    DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
                    f"Strings file '{filename}' has an unterminated /* comment.",
                    filename=filename,
                    reason="unterminated_comment",
                    offset=i,
                    recovery_hint="Close the comment with '*/'.",
                )
            comments += 1
            pending_comment = text[i + 2 : end].strip()
            i = end + 2
            continue
        if text.startswith("//", i):
            end = text.find("\n", i + 2)
            comments += 1
            pending_comment = text[i + 2 : (end if end != -1 else length)].strip()
            i = length if end == -1 else end + 1
            continue

        entry_start = i
        key, key_start, key_end, key_quoted = _read_scalar(
            text, i, filename=filename, what="key"
        )
        i = key_end + 1 if key_quoted else key_end
        while i < length and text[i] in " \t\r\n":
            i += 1
        if i >= length or text[i] != "=":
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
                f"Strings file '{filename}' is missing '=' after a key.",
                filename=filename,
                reason="missing_equals",
                offset=min(length, i),
                recovery_hint='Every entry has the shape "key" = "value"; — add the missing "=".',
            )
        i += 1
        while i < length and text[i] in " \t\r\n":
            i += 1
        value, value_start, value_end, value_quoted = _read_scalar(
            text, i, filename=filename, what="value"
        )
        i = value_end + 1 if value_quoted else value_end
        while i < length and text[i] in " \t\r\n":
            i += 1
        if i >= length or text[i] != ";":
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGS_MALFORMED,
                f"Strings file '{filename}' is missing ';' after a key/value pair.",
                filename=filename,
                reason="missing_semicolon",
                offset=min(length, i),
                recovery_hint='Terminate the entry with ";" (for example "Key" = "Value";).',
            )
        i += 1

        if key in seen_keys:
            duplicate_examples.append(
                {
                    "first_line": seen_keys[key],
                    "duplicate_line": _line_of(text, entry_start),
                }
            )
            continue
        seen_keys[key] = _line_of(text, entry_start)
        entries.append(
            StringsEntry(
                key=key,
                value=value,
                key_span=(key_start, key_end),
                value_span=(value_start, value_end),
                value_quoted=value_quoted,
                key_quoted=key_quoted,
                comment=pending_comment,
                line_number=_line_of(text, entry_start),
            )
        )
        pending_comment = None

        if len(entries) > max_units:
            raise _error(
                DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED,
                (
                    f"Strings file '{filename}' declares more than {max_units} entries, "
                    "which exceeds the configured limit."
                ),
                filename=filename,
                reason="unit_limit_exceeded",
                recovery_hint="Split the .strings table into smaller table files and upload them separately.",
            )

    if duplicate_examples:
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGS_DUPLICATE_KEY,
            (
                f"Strings file '{filename}' defines {len(duplicate_examples)} key(s) more "
                "than once."
            ),
            filename=filename,
            reason="duplicate_key",
            recovery_hint=(
                "Remove the duplicate entries so each key is defined exactly once. Apple's "
                "runtime may load either definition, so neither can be translated safely."
            ),
            duplicates=duplicate_examples[:20],
            duplicate_count=len(duplicate_examples),
        )

    if not entries:
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGS_UNSUPPORTED_STRUCTURE,
            f"Strings file '{filename}' contains no key/value entries.",
            filename=filename,
            reason="no_entries",
            recovery_hint='A .strings table needs at least one entry: "Key" = "Value";',
        )

    if any(not entry.value_quoted for entry in entries):
        warnings.append(
            {
                "code": "apple.strings_unquoted_values",
                "part_name": filename,
                "message": (
                    f"{sum(1 for entry in entries if not entry.value_quoted)} entry(ies) use "
                    "unquoted values. They are read correctly; translations are always "
                    "written back quoted, which is semantically identical in Apple's "
                    "old-style syntax."
                ),
            }
        )

    return StringsDocument(
        entries=entries,
        comments_count=comments,
        warnings=warnings,
        had_crlf="\r\n" in text,
    )


def strings_evidence(text: str) -> dict[str, Any]:
    """Structural evidence used by the detector: entry count and dialect facts."""
    evidence: dict[str, Any] = {
        "dialect": "strings",
        "is_xml_plist": is_xml_plist_strings(text),
        "looks_like_table": looks_like_strings_text(text),
        "json_probe": None,
    }
    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith(("{", "[")):
        try:
            probe = json.loads(stripped)
        except ValueError:
            probe = None
        if isinstance(probe, dict):
            evidence["json_probe"] = sorted(probe.keys())[:8]
    return evidence


__all__ = [
    "StringsDocument",
    "StringsEntry",
    "decode_apple_escape",
    "encode_strings_value",
    "is_binary_plist",
    "is_xml_plist_strings",
    "looks_like_strings_text",
    "parse_strings_document",
    "strings_evidence",
]
