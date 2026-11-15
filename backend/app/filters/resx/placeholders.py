"""`.NET` composite-format placeholder protection for RESX string resources.

RESX values are consumed by ``string.Format``/``StringBuilder.AppendFormat`` (WinForms,
WPF, ASP.NET resources), so the placeholder grammar is *composite formatting*, not the
ICU/printf grammar used by the JSON and YAML filters and not the HTML-only grammar used
by the XML filter:

    {index[,alignment][:formatString]}      e.g.  {0}   {1,-10}   {0,-10:N2}   {2:yyyy-MM-dd}
    {{  and  }}                             literal (unescaped) brace characters

Policies enforced here (Report §11.5 / §2594-2599; documented in
`docs/dotnet-resx-workflow.md`):

- Every composite item is protected as **one** placeholder token, so alignment and format
  specifiers can never be partially translated or reflowed (``{0,-10:N2}`` is atomic).
- A balanced escaped-brace run ``{{...}}`` is protected as ONE atomic token (the common
  ``{{customer.name}}`` / ``{{count}}`` template-placeholder shape, where translating the
  inner name would break the consuming template), and a stray ``{{`` or ``}}`` is protected
  on its own. A translator therefore can never turn an escaped brace into a single brace
  (which would make ``string.Format`` throw at runtime) and never rewrites a placeholder
  name. Documented limitation: text inside a ``{{...}}`` run is preserved verbatim.
- A lone/unbalanced brace, a non-numeric index, or a malformed alignment/format specifier
  fails closed with ``RESX_MALFORMED_PLACEHOLDER`` — literal braces are never guessed to be
  prose, and a corrupt format string is reported instead of being exported.
- Text between placeholders still goes through the shared inline-markup converter, so
  HTML fragments (``<b>``, ``<a href>``) and printf/``$t()`` tokens in the same resource are
  protected by the platform's existing machinery (no duplicated regex logic).
"""

from __future__ import annotations

import re
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import TagSpec
from app.filters.base import _tag_chunk_with_inline_markup

_COMPOSITE_INDEX_RE = re.compile(r"\d{1,6}")
_ALIGNMENT_RE = re.compile(r"-?\d{1,6}")
_LITERAL_BRACE = "{{"
_LITERAL_CLOSE_BRACE = "}}"
# A .NET composite format string is bounded in practice; this caps pathological input.
MAX_COMPOSITE_ITEM_CHARS = 128
# Longest escaped-brace run (`{{...}}`) treated as one atomic token.
MAX_LITERAL_BRACE_RUN_CHARS = 128


def _scan_literal_brace_run(text: str, start: int) -> str | None:
    """Return a whole `{{...}}` run starting at ``start``, or None when unmatched."""
    limit = min(len(text), start + MAX_LITERAL_BRACE_RUN_CHARS)
    i = start + 2
    while i < limit - 1:
        if text[i] == "}" and text[i + 1] == "}":
            return text[start : i + 2]
        if text[i] in "{}":
            return None
        i += 1
    return None


def _malformed(
    message: str,
    *,
    filename: str,
    resource_name: str,
    reason: str,
    offset: int,
    recovery_hint: str,
) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.RESX_MALFORMED_PLACEHOLDER,
        message,
        stage=ProcessingStage.SEGMENT_EXTRACT,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics={
            "filename": filename,
            "resource_name": resource_name,
            "reason": reason,
            "offset": offset,
        },
    )


def _register_placeholder(
    tag_registry: dict[str, TagSpec],
    counters: list[int],
    raw_token: str,
    kind: str,
) -> str:
    code = f"ph{counters[2]}"
    counters[2] += 1
    tag_registry[code] = TagSpec(
        tag_code=code,
        kind="placeholder",
        pair_code=None,
        display_label=raw_token[:32],
        native_ref={"kind": kind, "raw": raw_token},
        protected_text=raw_token,
    )
    return f"<{code}/>"


def _scan_composite_item(
    text: str,
    start: int,
    *,
    filename: str,
    resource_name: str,
) -> tuple[str, int]:
    """Return (raw composite token, end offset) or raise `RESX_MALFORMED_PLACEHOLDER`."""
    assert text[start] == "{"
    i = start + 1
    index = _COMPOSITE_INDEX_RE.match(text, i)
    if not index:
        raise _malformed(
            (
                f"RESX resource '{resource_name}' in '{filename}' contains an unescaped "
                "'{' that does not start a .NET composite placeholder such as {0} or "
                "{0,-10:N2}."
            ),
            filename=filename,
            resource_name=resource_name,
            reason="unescaped_open_brace",
            offset=start,
            recovery_hint=(
                "Double the brace ('{{') if it is literal text, or fix the placeholder "
                "index to a number."
            ),
        )
    i = index.end()
    if i < len(text) and text[i] == ",":
        i += 1
        while i < len(text) and text[i] == " ":
            i += 1
        alignment = _ALIGNMENT_RE.match(text, i)
        if not alignment:
            raise _malformed(
                (
                    f"RESX resource '{resource_name}' in '{filename}' has a malformed "
                    "alignment specifier (expected an integer such as ',5' or ',-10')."
                ),
                filename=filename,
                resource_name=resource_name,
                reason="malformed_alignment",
                offset=start,
                recovery_hint="Fix the alignment width or remove the alignment specifier.",
            )
        i = alignment.end()
        while i < len(text) and text[i] == " ":
            i += 1
    if i < len(text) and text[i] == ":":
        i += 1
        fmt_start = i
        while i < len(text) and text[i] not in "{}":
            i += 1
            if i - fmt_start > MAX_COMPOSITE_ITEM_CHARS:
                raise _malformed(
                    (
                        f"RESX resource '{resource_name}' in '{filename}' has an oversized "
                        "format specifier."
                    ),
                    filename=filename,
                    resource_name=resource_name,
                    reason="format_specifier_too_long",
                    offset=start,
                    recovery_hint="Shorten the .NET format specifier.",
                )
        if i >= len(text) or text[i] != "}":
            raise _malformed(
                (
                    f"RESX resource '{resource_name}' in '{filename}' has an unterminated "
                    "format specifier (missing '}')."
                ),
                filename=filename,
                resource_name=resource_name,
                reason="unterminated_format_specifier",
                offset=start,
                recovery_hint="Close the placeholder with '}' before uploading.",
            )
    if i >= len(text) or text[i] != "}":
        raise _malformed(
            (
                f"RESX resource '{resource_name}' in '{filename}' has an unterminated "
                "composite placeholder (missing '}')."
            ),
            filename=filename,
            resource_name=resource_name,
            reason="unterminated_placeholder",
            offset=start,
            recovery_hint="Close the placeholder with '}' or escape the brace as '{{'.",
        )
    return text[start : i + 1], i + 1


def tag_resx_string(
    raw_text: str,
    tag_registry: dict[str, TagSpec],
    counters: list[int],
    *,
    filename: str = "",
    resource_name: str = "",
) -> str:
    """Protect composite-format placeholders and escaped braces in one RESX value."""
    if not raw_text:
        return raw_text

    out: list[str] = []
    chunk: list[str] = []
    pos = 0
    length = len(raw_text)

    def _flush() -> None:
        if chunk:
            out.append(_tag_chunk_with_inline_markup("".join(chunk), tag_registry, counters))
            chunk.clear()

    while pos < length:
        ch = raw_text[pos]
        if ch == "{":
            if raw_text.startswith(_LITERAL_BRACE, pos):
                _flush()
                run = _scan_literal_brace_run(raw_text, pos)
                if run is not None:
                    out.append(
                        _register_placeholder(
                            tag_registry, counters, run, "composite_literal_brace"
                        )
                    )
                    pos += len(run)
                    continue
                out.append(
                    _register_placeholder(
                        tag_registry, counters, _LITERAL_BRACE, "composite_literal_brace"
                    )
                )
                pos += 2
                continue
            _flush()
            token, pos = _scan_composite_item(
                raw_text, pos, filename=filename, resource_name=resource_name
            )
            out.append(
                _register_placeholder(tag_registry, counters, token, "composite_format")
            )
            continue
        if ch == "}":
            if raw_text.startswith(_LITERAL_CLOSE_BRACE, pos):
                _flush()
                out.append(
                    _register_placeholder(
                        tag_registry, counters, _LITERAL_CLOSE_BRACE, "composite_literal_brace"
                    )
                )
                pos += 2
                continue
            raise _malformed(
                (
                    f"RESX resource '{resource_name}' in '{filename}' contains an "
                    "unescaped '}' that would break .NET string formatting."
                ),
                filename=filename,
                resource_name=resource_name,
                reason="unescaped_close_brace",
                offset=pos,
                recovery_hint="Escape the brace as '}}' if it is literal text.",
            )
        chunk.append(ch)
        pos += 1

    _flush()
    return "".join(out)


def count_composite_placeholders(tag_registry: dict[str, Any]) -> int:
    """Number of `.NET` composite-format placeholders (`{0}`, `{1,-10:N2}`, …)."""
    return sum(
        1
        for spec in tag_registry.values()
        if spec.kind == "placeholder"
        and str((spec.native_ref or {}).get("kind", "")) == "composite_format"
    )


__all__ = ["count_composite_placeholders", "tag_resx_string"]
