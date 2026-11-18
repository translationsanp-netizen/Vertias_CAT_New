"""Android ``String.format`` placeholder protection for string resources.

Android string resources are consumed by ``Resources.getString(id, args)`` /
``getQuantityString(...)``, which delegate to ``String.format`` — i.e. the placeholders
follow the **Java ``Formatter``** grammar, not the .NET composite grammar used by RESX,
not ICU MessageFormat and not a generic regex:

    %[argument_index$][flags][width][.precision]conversion        %1$s   %2$d   %-5.2f
    %[argument_index$][flags][width]t<date-time-conversion>       %1$tY
    %%    %n                                                       literal percent / newline

Policies enforced here (documented in ``docs/android-resource-workflow.md``):

- Every conversion is protected as **one** token (``%1$s``, ``%2$d``, ``%,.2f``, ``%1$tY``)
  so width/precision/flags can never be partially translated. A translator may **reorder**
  positional placeholders (``%1$s … %2$d`` → ``%2$d … %1$s``), which is exactly what RTL
  and other word-order changes require.
- ``%%`` (literal percent) and ``%n`` (line separator) are protected as their own tokens so
  a translator cannot turn them into argument-consuming conversions.
- A ``%`` that does not open a valid conversion fails closed with
  ``ANDROID_MALFORMED_PLACEHOLDER`` and a typed ``reason``. Android's documented escape
  hatch for literal percent text is ``formatted="false"`` (or ``%%``); guessing is never an
  option because a damaged format string throws ``IllegalFormatException`` at runtime.
- ``formatted="false"`` resources are plain text: ``%`` is *not* a placeholder there and is
  passed through untouched (AAPT2 does not format-validate such strings).
- Text outside placeholders is never run through another format's converter: the only
  additional protection is for literal ``<ph0/>``/``<g1>`` look-alike text that would
  otherwise collide with the CAT inline-tag syntax.
"""

from __future__ import annotations

import re
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import TagSpec

# ``java.util.Formatter`` conversions that consume an argument. ``f`` is the Java decimal-float
# conversion (``%1$.2f``); ``F`` is the uppercase C spelling, which Java does not define but which
# appears in strings inherited from C toolchains — it is accepted and protected verbatim (see
# ``UPPERCASE_FLOAT_CONVERSION``) instead of refusing the whole file.
PRINTF_CONVERSIONS: frozenset[str] = frozenset("bBhHsScCdoxXeEgGaAfF")
# Conversion whose protection is deliberate but whose Java validity is *not* claimed.
UPPERCASE_FLOAT_CONVERSION = "F"
# Date/time suffixes used after ``%t`` / ``%T``.
DATE_TIME_CONVERSIONS: frozenset[str] = frozenset("HIklMSLNpzZsQBbhAaCYyjmdeRTrDFc")
# java.util.Formatter flags (``<`` reuses the previous argument).
PRINTF_FLAGS = "-#+ 0,(<"
MAX_PLACEHOLDER_CHARS = 64
MAX_INDEX_DIGITS = 3
MAX_WIDTH_DIGITS = 6
MAX_PRECISION_DIGITS = 6

# Literal text that would collide with the canonical CAT tag syntax.
_LITERAL_CAT_TAG_RE = re.compile(
    r"</?(?:g|x|ph)\d*[^>]*>|<(?:/?(?:g|x|ph)\b)[^>]*", re.IGNORECASE
)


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
        DiagnosticErrorCode.ANDROID_MALFORMED_PLACEHOLDER,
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
        native_ref={"kind": kind, "raw": raw_token, "token_key": raw_token},
        protected_text=raw_token,
    )
    return f"<{code}/>"


def _scan_printf_token(
    text: str,
    start: int,
    *,
    filename: str,
    resource_name: str,
) -> tuple[str, int, str]:
    length = len(text)
    i = start + 1

    def _fail(reason: str, hint: str, message: str, offset: int | None = None) -> None:
        raise _malformed(
            message,
            filename=filename,
            resource_name=resource_name,
            reason=reason,
            offset=start if offset is None else offset,
            recovery_hint=hint,
        )

    if i >= length:
        _fail(
            "dangling_percent",
            (
                'Escape a literal percent as "%%", or add formatted="false" when the whole '
                "value is unformatted text."
            ),
            (
                f"Android resource '{resource_name}' in '{filename}' ends with a dangling "
                "'%' that would make String.format throw at runtime."
            ),
        )
    if text[i] == "%":
        return "%%", i + 1, "printf_literal_percent"
    if text[i] == "n":
        return "%n", i + 1, "printf_line_separator"

    # ── argument index (``%1$s``) ────────────────────────────────────────────────
    digits_start = i
    while i < length and text[i].isdigit():
        i += 1
    argument_index: int | None = None
    if i > digits_start and i < length and text[i] == "$":
        digits = text[digits_start:i]
        if len(digits) > MAX_INDEX_DIGITS or digits.startswith("0"):
            _fail(
                "malformed_argument_index",
                "Use a 1-based decimal argument index such as %1$s (no leading zero).",
                (
                    f"Android resource '{resource_name}' in '{filename}' has a malformed "
                    f"argument index '%{digits}$'."
                ),
            )
        argument_index = int(digits)
        if argument_index == 0:  # pragma: no cover - excluded by the leading-zero check
            _fail(
                "zero_argument_index",
                "Java format argument indexes are 1-based: use %1$s for the first argument.",
                (
                    f"Android resource '{resource_name}' in '{filename}' uses argument index "
                    "0, which String.format rejects."
                ),
            )
        i += 1
    else:
        i = digits_start

    # ── flags / width / precision ────────────────────────────────────────────────
    while i < length and text[i] in PRINTF_FLAGS:
        i += 1
    width_start = i
    while i < length and text[i].isdigit():
        i += 1
    if i - width_start > MAX_WIDTH_DIGITS:
        _fail(
            "malformed_width",
            "Use a width of at most 6 digits, or remove it.",
            (
                f"Android resource '{resource_name}' in '{filename}' has an oversized format "
                "width."
            ),
        )
    if i < length and text[i] == ".":
        i += 1
        precision_start = i
        while i < length and text[i].isdigit():
            i += 1
        if i == precision_start:
            _fail(
                "malformed_precision",
                "Write the precision digits (e.g. %.2f) or remove the '.'.",
                (
                    f"Android resource '{resource_name}' in '{filename}' has a '.' without "
                    "precision digits in a format token."
                ),
            )
        if i - precision_start > MAX_PRECISION_DIGITS:
            _fail(
                "malformed_precision",
                "Use a precision of at most 6 digits.",
                (
                    f"Android resource '{resource_name}' in '{filename}' has an oversized "
                    "format precision."
                ),
            )

    if i >= length:
        _fail(
            "dangling_percent",
            'Escape a literal percent as "%%", or add formatted="false".',
            (
                f"Android resource '{resource_name}' in '{filename}' has a '%' conversion "
                "without a conversion character."
            ),
        )

    conversion = text[i]
    if conversion in {"t", "T"}:
        if i + 1 >= length:
            _fail(
                "missing_date_time_conversion",
                "A date/time conversion needs a suffix, e.g. %1$tY for a 4-digit year.",
                (
                    f"Android resource '{resource_name}' in '{filename}' uses a date/time "
                    "conversion flag without its required suffix."
                ),
            )
        suffix = text[i + 1]
        if suffix not in DATE_TIME_CONVERSIONS:
            _fail(
                "invalid_date_time_conversion",
                "Use a valid java.util.Formatter date/time suffix (e.g. tY, tm, td, tH, tM).",
                (
                    f"Android resource '{resource_name}' in '{filename}' has an unknown "
                    f"date/time conversion '%t{suffix}'."
                ),
            )
        end = i + 2
    elif conversion in PRINTF_CONVERSIONS:
        end = i + 1
    elif conversion in {"%", "n"}:
        _fail(
            "literal_conversion_with_modifiers",
            (
                'Write a literal percent as "%%" with no index/width/flags, or add '
                'formatted="false".'
            ),
            (
                f"Android resource '{resource_name}' in '{filename}' applies format "
                f"modifiers to '%{conversion}', which String.format rejects."
            ),
        )
    else:
        _fail(
            "invalid_conversion",
            (
                "Use a java.util.Formatter conversion (s, d, f, x, o, e, g, c, b, h, a, t…) "
                'or escape a literal percent as "%%".'
            ),
            (
                f"Android resource '{resource_name}' in '{filename}' has an unknown format "
                f"conversion '%{conversion}'."
            ),
        )

    token = text[start:end]
    if len(token) > MAX_PLACEHOLDER_CHARS:
        _fail(
            "placeholder_too_long",
            "Shorten the format token (the maximum is 64 characters).",
            (
                f"Android resource '{resource_name}' in '{filename}' has a format token "
                f"longer than {MAX_PLACEHOLDER_CHARS} characters."
            ),
        )
    kind = (
        "printf_positional" if argument_index is not None else "printf_non_positional"
    )
    return token, end, kind


def _protect_literal_tags(
    chunk: str, tag_registry: dict[str, TagSpec], counters: list[int]
) -> str:
    """Protect literal ``<ph0/>``-lookalike text so it cannot become CAT tag syntax."""
    if "<" not in chunk:
        return chunk
    parts: list[str] = []
    pos = 0
    for match in _LITERAL_CAT_TAG_RE.finditer(chunk):
        start, end = match.span()
        if start > pos:
            parts.append(chunk[pos:start])
        raw = match.group(0)
        code = f"ph{counters[2]}"
        counters[2] += 1
        tag_registry[code] = TagSpec(
            tag_code=code,
            kind="placeholder",
            pair_code=None,
            display_label=raw[:32],
            native_ref={"kind": "literal_tag_like", "raw": raw, "token_key": raw},
            protected_text=raw,
        )
        parts.append(f"<{code}/>")
        pos = end
    if pos == 0:
        return chunk
    if pos < len(chunk):
        parts.append(chunk[pos:])
    return "".join(parts)


def tag_android_text(
    raw_text: str,
    tag_registry: dict[str, TagSpec],
    counters: list[int],
    *,
    filename: str = "",
    resource_name: str = "",
    formatted: bool = True,
) -> str:
    """Protect Android format placeholders inside one text run of a string resource."""
    if not raw_text:
        return raw_text
    if not formatted:
        # ``formatted="false"`` is plain text: '%' has no special meaning there.
        return _protect_literal_tags(raw_text, tag_registry, counters)

    out: list[str] = []
    chunk: list[str] = []
    pos = 0
    length = len(raw_text)
    while pos < length:
        if raw_text[pos] != "%":
            chunk.append(raw_text[pos])
            pos += 1
            continue
        if chunk:
            out.append(_protect_literal_tags("".join(chunk), tag_registry, counters))
            chunk.clear()
        token, end, kind = _scan_printf_token(
            raw_text, pos, filename=filename, resource_name=resource_name
        )
        out.append(_register_placeholder(tag_registry, counters, token, kind))
        pos = end
    if chunk:
        out.append(_protect_literal_tags("".join(chunk), tag_registry, counters))
    return "".join(out)


def count_printf_placeholders(tag_registry: dict[str, Any]) -> int:
    """Number of argument-consuming Android format placeholders in a registry."""
    return sum(
        1
        for spec in tag_registry.values()
        if str((spec.native_ref or {}).get("kind", "")).startswith("printf_")
        and (spec.native_ref or {}).get("kind")
        in {"printf_positional", "printf_non_positional"}
    )


def count_uppercase_float_placeholders(tag_registry: dict[str, Any]) -> int:
    """Number of protected ``%F`` tokens (accepted, but not claimed to be valid Java).

    ``java.util.Formatter`` has no ``F`` conversion; a string inherited from a C toolchain may
    still contain one. Such tokens are protected and re-emitted verbatim — they are never
    rewritten — and the count is reported so the limitation is visible instead of silent.
    """
    return sum(
        1
        for spec in tag_registry.values()
        if str((spec.native_ref or {}).get("kind", "")).startswith("printf_")
        and str((spec.native_ref or {}).get("raw", "")).endswith(
            UPPERCASE_FLOAT_CONVERSION
        )
    )


def assert_translation_percent_safe(
    text: str,
    *,
    filename: str,
    resource_name: str,
) -> None:
    """Refuse a translation that introduces argument-consuming ``%`` conversions.

    The translated value may only carry the placeholders the source had (enforced by the
    protected-token comparison). Any *new* ``%`` typed by a translator would be interpreted
    by ``String.format`` at runtime, so ``%s``/``%d``/``%,.2f`` in target text is refused
    (``%%`` and ``%n`` stay legal) together with malformed ``%`` sequences.
    """
    pos = 0
    while pos < len(text):
        if text[pos] != "%":
            pos += 1
            continue
        token, end, kind = _scan_printf_token(
            text, pos, filename=filename, resource_name=resource_name
        )
        if kind in {"printf_positional", "printf_non_positional"}:
            raise CatDomainError(
                DiagnosticErrorCode.ANDROID_MALFORMED_PLACEHOLDER,
                (
                    f"Translation of Android resource '{resource_name}' in '{filename}' "
                    f"introduces a new format placeholder '{token}' that the source string "
                    "does not have; String.format would fail or bind the wrong argument."
                ),
                stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
                http_status=400,
                recovery_hint=(
                    "Keep exactly the source placeholders (reordering positional ones is "
                    'allowed) and write a literal percent as "%%".'
                ),
                diagnostics={
                    "filename": filename,
                    "resource_name": resource_name,
                    "reason": "introduced_format_placeholder",
                    "token": token,
                },
            )
        pos = end


def scan_printf_token(
    text: str, start: int, *, filename: str = "", resource_name: str = ""
) -> tuple[str, int, str]:
    """Public wrapper: scan one Android/Java format token at ``start``.

    Returns ``(raw_token, end_offset, kind)`` where ``kind`` is one of
    ``printf_positional``, ``printf_non_positional``, ``printf_literal_percent`` or
    ``printf_line_separator``.

    Raises:
        CatDomainError: ``ANDROID_MALFORMED_PLACEHOLDER`` with a typed ``reason`` — a
            malformed conversion is refused, never guessed.
    """
    return _scan_printf_token(
        text, start, filename=filename, resource_name=resource_name
    )


__all__ = [
    "DATE_TIME_CONVERSIONS",
    "PRINTF_CONVERSIONS",
    "UPPERCASE_FLOAT_CONVERSION",
    "assert_translation_percent_safe",
    "count_printf_placeholders",
    "count_uppercase_float_placeholders",
    "scan_printf_token",
    "tag_android_text",
]
