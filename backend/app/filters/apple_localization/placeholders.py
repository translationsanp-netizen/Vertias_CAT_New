"""Foundation/``NSString`` format-specifier protection for Apple localization resources.

Apple's formatting grammar is **not** a generic ``%s``-regex, not Java ``Formatter``, not
.NET composite formatting and not ICU MessageFormat. It is IEEE ``printf`` as implemented
by ``CFStringCreateWithFormat`` with Apple's additions (see the archived *String Format
Specifiers* chapter, "String Programming Guide"):

    %[argument_index$][flags][width][.precision][length]conversion       %1$@  %-5.2f  %lld
    %%                                                                  literal percent
    %[argument_index$]#@variable@                                        plural variable

Conversions Apple documents: ``@ d D i u U o O x X f F e E g G a A c C s S p``.
Length modifiers: ``hh h l ll q L z t j``. Flags: ``- + space # 0 '`` (``'`` = thousands
grouping of the current locale). Width/precision are ignored by Foundation for ``%@``.

Differences from the other format families this product supports are deliberate and are
documented in ``docs/apple-localization-workflow.md``:

* **no ``%n``** (Java) and **no ``%b``** (Java) — both are refused instead of being
  protected, because ``CFString`` would not consume them as conversions;
* **``%F`` is valid** for Apple (unlike Java, where only ``%f`` is defined) and ``%a``/``%A``
  (hex float) only exist in C/Apple formatting;
* **``%D``/``%U``/``%O``** are Apple's long-integer aliases and are *not* ISO C conversions;
* ``%@``/``%c``/``%C``/``%s``/``%S`` take no length modifier — a modifier there is refused
  rather than silently kept.

Protection policy (identical in spirit to the Android filter, different grammar):

* every conversion is **atomic**; width/precision/flags can never be partially translated;
* a translator may **reorder** positional conversions (``%1$@ … %2$d`` → ``%2$d … %1$@``);
* deletion, duplication, mutation or invention of a conversion is refused at export;
* a lone ``%`` that cannot open a conversion is treated as *literal text* (Apple's own
  escape hatch is ``%%``), protected as its own token, and reported once as a warning so the
  source can be fixed without blocking the whole file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import TagSpec

#: Conversions Apple documents for ``NSString`` formatting. ``%n``/``%b`` are absent on
#: purpose: they are Java-only and are refused here.
FOUNDATION_CONVERSIONS: frozenset[str] = frozenset("@dDiuUoOxXfFeEgGaAcCsSp")
FOUNDATION_FLAGS: str = "-+ #0'"
LENGTH_MODIFIERS: tuple[str, ...] = ("hh", "h", "ll", "l", "q", "L", "z", "t", "j")
#: Conversions that take no length modifier; ``%ld`` is fine, ``%l@`` is not.
NO_LENGTH_MODIFIER_CONVERSIONS: frozenset[str] = frozenset("@cCsSp")

MAX_PLACEHOLDER_CHARS = 64
MAX_ARGUMENT_INDEX_DIGITS = 3
MAX_WIDTH_DIGITS = 6
MAX_PRECISION_DIGITS = 6
MAX_VARIABLE_NAME_CHARS = 100

PLURAL_VARIABLE_REF_RE = re.compile(r"%(?:\d{1,3}\$)?#@([A-Za-z_][A-Za-z0-9_.]*)@")

#: Literal look-alike of the canonical CAT inline-tag syntax, which must not be confused
#: with a real protected token when rendering.
CAT_TAG_SENTINEL_RE = re.compile(r"</?(?:g|x|ph)\d+\s*/?>")


@dataclass(frozen=True)
class AppleToken:
    """One protected formatting token: the raw bytes and what it means."""

    raw: str
    kind: str  # format | literal_percent | plural_variable


@dataclass
class TokenScan:
    tokens: list[AppleToken] = field(default_factory=list)
    tagged_text: str = ""
    registry: dict[str, TagSpec] = field(default_factory=dict)
    literal_percent_count: int = 0

    def token_keys(self) -> list[str]:
        return [f"{tok.kind}:{tok.raw}" for tok in self.tokens]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for tok in self.tokens:
            key = f"{tok.kind}:{tok.raw}"
            out[key] = out.get(key, 0) + 1
        return out


def _placeholder_error(
    message: str,
    *,
    filename: str,
    location: str,
    reason: str,
    offset: int,
    recovery_hint: str,
) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.APPLE_MALFORMED_PLACEHOLDER,
        message,
        stage=ProcessingStage.SEGMENT_EXTRACT,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics={
            "filename": filename,
            "location": location,
            "reason": reason,
            "offset": offset,
        },
    )


def _register(
    registry: dict[str, TagSpec],
    counter: list[int],
    raw: str,
    kind: str,
) -> str:
    code = f"ph{counter[0]}"
    counter[0] += 1
    registry[code] = TagSpec(
        tag_code=code,
        kind="placeholder",
        pair_code=None,
        display_label=raw[:32],
        native_ref={"kind": kind, "raw": raw, "token_key": raw},
        protected_text=raw,
    )
    return f"<{code}/>"


def scan_foundation_tokens(
    text: str,
    *,
    filename: str,
    location: str,
    allow_plural_variables: bool = False,
    known_variables: set[str] | None = None,
) -> TokenScan:
    """Tokenise Foundation format specifiers and build the tagged CAT representation."""
    scan = TokenScan()
    counter = [0]
    out: list[str] = []
    i = 0
    length = len(text)

    while i < length:
        ch = text[i]
        if ch != "%":
            out.append(ch)
            i += 1
            continue

        parsed = _scan_one(
            text,
            i,
            filename=filename,
            location=location,
            allow_plural_variables=allow_plural_variables,
            known_variables=known_variables,
        )
        if parsed is None:
            # A lone '%' that cannot open a conversion: literal text (Apple's documented
            # escape hatch is '%%'), protected as its own token so it cannot disappear.
            scan.literal_percent_count += 1
            raw = "%"
            scan.tokens.append(AppleToken(raw=raw, kind="literal_percent"))
            out.append(_register(scan.registry, counter, raw, "literal_percent"))
            i += 1
            continue

        raw, kind, next_index = parsed
        scan.tokens.append(AppleToken(raw=raw, kind=kind))
        out.append(_register(scan.registry, counter, raw, kind))
        i = next_index

    scan.tagged_text = "".join(out)
    return scan


def _scan_star_argument(text: str, start: int) -> int | None:
    """Consume an optional positional reference after a ``*`` width/precision (``*2$``)."""
    length = len(text)
    cursor = start
    digits_start = cursor
    while cursor < length and text[cursor].isdigit():
        cursor += 1
    if cursor == digits_start:
        return cursor
    if cursor - digits_start > MAX_ARGUMENT_INDEX_DIGITS:
        return None
    if cursor >= length or text[cursor] != "$":
        return None
    return cursor + 1


def _scan_one(
    text: str,
    start: int,
    *,
    filename: str,
    location: str,
    allow_plural_variables: bool,
    known_variables: set[str] | None,
) -> tuple[str, str, int] | None:
    """Parse one conversion at ``start``; ``None`` means "not a conversion"."""
    length = len(text)
    i = start + 1
    if i >= length:
        return None
    if text[i] == "%":
        return "%%", "format", i + 1

    # Optional positional argument index: %1$ , %12$. Digits that are not followed by '$'
    # are a *field width* (`%02.1f`, `%10d`), not an index, so the scan rewinds instead of
    # giving up on the conversion.
    index_start = i
    while i < length and text[i].isdigit():
        i += 1
    digits = i - index_start
    if digits and i < length and text[i] == "$":
        if digits > MAX_ARGUMENT_INDEX_DIGITS:
            raise _placeholder_error(
                (
                    f"Apple format placeholder in '{filename}' ({location}) has a positional "
                    f"argument index longer than {MAX_ARGUMENT_INDEX_DIGITS} digits."
                ),
                filename=filename,
                location=location,
                reason="argument_index_too_long",
                offset=start,
                recovery_hint="Use a positional index such as %1$@ / %2$d (Apple allows 1-3 digits).",
            )
        i += 1
    else:
        i = start + 1

    # Plural variable reference: %#@name@ (optionally %1$#@name@).
    if allow_plural_variables and text.startswith("#@", i):
        name_start = i + 2
        name_end = text.find("@", name_start)
        if name_end == -1:
            raise _placeholder_error(
                (
                    f"Stringsdict format string in '{filename}' ({location}) has an "
                    "unterminated '%#@variable@' reference."
                ),
                filename=filename,
                location=location,
                reason="unterminated_plural_variable",
                offset=start,
                recovery_hint="Close the variable reference with '@' (for example %#@count@).",
            )
        name = text[name_start:name_end]
        if (
            not name
            or len(name) > MAX_VARIABLE_NAME_CHARS
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", name)
        ):
            raise _placeholder_error(
                (
                    f"Stringsdict format string in '{filename}' ({location}) has an invalid "
                    "plural variable name."
                ),
                filename=filename,
                location=location,
                reason="invalid_plural_variable_name",
                offset=start,
                recovery_hint=(
                    "Name plural variables with letters, digits, '_' or '.' starting with a "
                    "letter, e.g. %#@roomCount@."
                ),
            )
        if known_variables is not None and name not in known_variables:
            raise CatDomainError(
                DiagnosticErrorCode.APPLE_STRINGSDICT_UNKNOWN_VARIABLE_REF,
                (
                    f"Stringsdict format string in '{filename}' ({location}) references "
                    f"'%#@{name}@', but no such variable dictionary is declared."
                ),
                stage=ProcessingStage.SEGMENT_EXTRACT,
                http_status=400,
                recovery_hint=(
                    "Declare the variable dictionary next to NSStringLocalizedFormatKey, or "
                    "fix the reference so it matches an existing variable name."
                ),
                diagnostics={
                    "filename": filename,
                    "location": location,
                    "variable": name,
                    "reason": "unknown_plural_variable",
                },
            )
        return text[start : name_end + 1], "plural_variable", name_end + 1

    # A space directly after '%' is the common "50% off" spelling, not a printf space flag:
    # treating it as a flag would silently protect "% o" as an octal conversion. Apple's
    # escape hatch for a literal percent is '%%', and this policy is documented.
    if i < length and text[i] == " ":
        return None

    flags_start = i
    while i < length and text[i] in FOUNDATION_FLAGS:
        i += 1
    if i - flags_start > 8:
        return None

    width_start = i
    if i < length and text[i] == "*":
        star_end = _scan_star_argument(text, i + 1)
        if star_end is None:
            return None
        i = star_end
    else:
        while i < length and text[i].isdigit():
            i += 1
    if i - width_start > MAX_WIDTH_DIGITS:
        raise _placeholder_error(
            f"Apple format placeholder in '{filename}' ({location}) has an over-long width.",
            filename=filename,
            location=location,
            reason="width_too_long",
            offset=start,
            recovery_hint="Shorten the field width, or split the value into separate strings.",
        )

    if i < length and text[i] == ".":
        i += 1
        precision_start = i
        if i < length and text[i] == "*":
            star_end = _scan_star_argument(text, i + 1)
            if star_end is None:
                return None
            i = star_end
        else:
            while i < length and text[i].isdigit():
                i += 1
        if i - precision_start > MAX_PRECISION_DIGITS:
            raise _placeholder_error(
                f"Apple format placeholder in '{filename}' ({location}) has an over-long precision.",
                filename=filename,
                location=location,
                reason="precision_too_long",
                offset=start,
                recovery_hint="Shorten the precision, e.g. %.2f, or split the value.",
            )

    length_mod = ""
    for candidate in LENGTH_MODIFIERS:
        if text.startswith(candidate, i):
            length_mod = candidate
            i += len(candidate)
            break

    if i >= length:
        if length_mod:
            # A specifier that stops after its length modifier (`%q`, `%1$l`) is a broken
            # conversion, not prose: refuse it instead of protecting a dangling '%'.
            raise _placeholder_error(
                (
                    f"Apple format placeholder '{text[start:]}{length_mod}' in '{filename}' "
                    f"({location}) has no conversion character."
                ),
                filename=filename,
                location=location,
                reason="unknown_conversion",
                offset=start,
                recovery_hint=(
                    "Complete the conversion (for example %ld, %lu) or remove the '%'."
                ),
            )
        return None
    conversion = text[i]
    if conversion not in FOUNDATION_CONVERSIONS:
        if conversion.isascii() and conversion.isalpha():
            # A letter that is not an Apple conversion is a broken specifier (`%q`, `%b`,
            # `%n`, `%Y`), not prose: CFString would format it unpredictably, so the source
            # is refused instead of being "protected" as a literal percent. A non-letter
            # (`%`, space, punctuation) stays literal text — see the policy above.
            raise _placeholder_error(
                (
                    f"Apple format placeholder '{text[start : i + 1]}' in '{filename}' "
                    f"({location}) is not a conversion Apple documents."
                ),
                filename=filename,
                location=location,
                reason="unknown_conversion",
                offset=start,
                recovery_hint=(
                    "Use an Apple conversion (%@ %d %u %x %o %f %e %g %a %c %s %p) or write a "
                    "literal percent as '%%'. '%n' and '%b' are Java-only and are not "
                    "supported by NSString formatting."
                ),
            )
        return None
    if length_mod and conversion in NO_LENGTH_MODIFIER_CONVERSIONS:
        raise _placeholder_error(
            (
                f"Apple format placeholder '{text[start : i + 1]}' in '{filename}' "
                f"({location}) combines a length modifier with '%{conversion}', which does "
                "not take one."
            ),
            filename=filename,
            location=location,
            reason="length_modifier_not_allowed",
            offset=start,
            recovery_hint=(
                "Use a length modifier only with d/i/u/o/x/X (for example %ld, %lu). "
                "'%@' and '%s' take no modifier."
            ),
        )

    raw = text[start : i + 1]
    if len(raw) > MAX_PLACEHOLDER_CHARS:
        raise _placeholder_error(
            f"Apple format placeholder in '{filename}' ({location}) is unreasonably long.",
            filename=filename,
            location=location,
            reason="placeholder_too_long",
            offset=start,
            recovery_hint="Simplify the format specifier (Apple does not document such a long one).",
        )
    return raw, "format", i + 1


def verify_translation_tokens(
    *,
    source_scan: TokenScan,
    translated_plain: str,
    filename: str,
    location: str,
    allow_plural_variables: bool = False,
    known_variables: set[str] | None = None,
) -> TokenScan:
    """Re-scan a rendered translation and prove it carries exactly the source tokens."""
    translated_scan = scan_foundation_tokens(
        translated_plain,
        filename=filename,
        location=location,
        allow_plural_variables=allow_plural_variables,
        known_variables=known_variables,
    )
    expected = source_scan.counts()
    actual = translated_scan.counts()
    if expected != actual:
        missing = sorted(k for k in expected if actual.get(k, 0) < expected[k])
        extra = sorted(k for k in actual if actual.get(k, 0) > expected.get(k, 0))
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH,
            (
                f"Translated value in '{filename}' ({location}) does not carry exactly the "
                "source formatting tokens."
            ),
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            http_status=422,
            recovery_hint=(
                "Keep every placeholder from the source segment. Positional placeholders "
                "(%1$@, %2$d) may be reordered; they may not be deleted, duplicated, "
                "modified, or invented."
            ),
            diagnostics={
                "filename": filename,
                "location": location,
                "missing_tokens": missing,
                "unexpected_tokens": extra,
                "source_token_count": len(source_scan.tokens),
                "translated_token_count": len(translated_scan.tokens),
            },
        )
    return translated_scan


def assert_no_raw_percent(*, text: str, filename: str, location: str) -> None:
    """Refuse literal ``%`` inside translated prose that is not a protected token.

    Applied to the non-token text portions of a translated value *before* rendering tags,
    so a translator cannot smuggle in a conversion that the token comparison would then
    see as "source tokens unchanged".
    """
    if "%" in text:
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_PLACEHOLDER_MISMATCH,
            (
                f"Translated value in '{filename}' ({location}) contains a literal '%' in "
                "translated text."
            ),
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            http_status=422,
            recovery_hint=(
                "Placeholders can only be carried over from the source segment (as "
                "protected tokens). Remove the typed '%', or keep the source placeholder."
            ),
            diagnostics={
                "filename": filename,
                "location": location,
                "reason": "raw_percent_in_translation",
            },
        )


__all__ = [
    "FOUNDATION_CONVERSIONS",
    "FOUNDATION_FLAGS",
    "LENGTH_MODIFIERS",
    "PLURAL_VARIABLE_REF_RE",
    "AppleToken",
    "TokenScan",
    "assert_no_raw_percent",
    "scan_foundation_tokens",
    "verify_translation_tokens",
]
