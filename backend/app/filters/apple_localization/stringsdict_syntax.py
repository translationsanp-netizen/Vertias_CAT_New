"""``.stringsdict`` (Apple plural-rule property list) syntax, spans and validation.

The format is an XML property list whose top-level dictionary maps a *lookup key* to a
dictionary holding:

    NSStringLocalizedFormatKey   the localized format string, e.g. "%#@rooms@ booked"
    <variable name>              a nested dictionary describing one variable:
        NSStringFormatSpecTypeKey    "NSStringPluralRuleType" (the only type Apple defines)
        NSStringFormatValueTypeKey   the C/Foundation specifier, e.g. "d", "lu", "f", "@"
        zero | one | two | few | many | other   category → string

Semantics enforced here (see ``docs/apple-localization-workflow.md``):

* ``other`` is **required** for every plural-rule variable dictionary; the remaining
  categories are optional and language-dependent. A missing ``other`` is refused instead of
  being invented, and a category is **never** synthesised from English rules.
* every category is an **independent translation unit** — plural forms are never flattened
  into one string, because the target language may need categories the source does not use
  (Arabic has six; Pashto/Dari differ from English).
* ``%#@name@`` references in the format string must resolve to a declared variable
  dictionary; an unknown reference is refused.
* variable dictionaries whose ``NSStringFormatSpecTypeKey`` is not
  ``NSStringPluralRuleType`` (or is absent) are **preserved untouched** and excluded from
  translation: their semantics are not documented by Apple, so inventing behaviour would be
  worse than leaving them alone. Unknown metadata inside a variable dictionary is preserved
  the same way and reported once.
* files with a DOCTYPE/entity declaration are refused before parsing (XXE/entity expansion).
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.apple_localization.placeholders import PLURAL_VARIABLE_REF_RE

PLURAL_CATEGORIES: tuple[str, ...] = ("zero", "one", "two", "few", "many", "other")
PLURAL_RULE_SPEC_TYPE = "NSStringPluralRuleType"
FORMAT_KEY = "NSStringLocalizedFormatKey"
FORMAT_SPEC_TYPE_KEY = "NSStringFormatSpecTypeKey"
FORMAT_VALUE_TYPE_KEY = "NSStringFormatValueTypeKey"
_RESERVED_VARIABLE_KEYS = frozenset({FORMAT_SPEC_TYPE_KEY, FORMAT_VALUE_TYPE_KEY})

_STRING_ELEMENT_RE = re.compile(
    r"<string(?:\s[^>]*)?>(.*?)</string>|<string(?:\s[^>]*)?/>", re.DOTALL
)
# Any XML entity reference; names outside the five predefined ones are refused below.
_XML_ENTITY_RE = re.compile(r"&(#[0-9]+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9._-]*);")
_NAMED_ENTITIES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}


def xml_unescape(raw: str, *, filename: str, offset: int = 0) -> str:
    def _replace(match: re.Match[str]) -> str:
        body = match.group(1)
        if body.startswith("#x"):
            return chr(int(body.removeprefix("#x"), 16))
        if body.startswith("#"):
            return chr(int(body[1:]))
        if body in _NAMED_ENTITIES:
            return _NAMED_ENTITIES[body]
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_STRINGSDICT_MALFORMED,
            f"Stringsdict file '{filename}' uses an unsupported XML entity.",
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=400,
            recovery_hint=(
                "Only the five predefined XML entities (&amp; &lt; &gt; &quot; &apos;) and "
                "numeric character references are valid in a property list."
            ),
            diagnostics={
                "filename": filename,
                "reason": "unknown_entity",
                "offset": offset,
            },
        )

    return _XML_ENTITY_RE.sub(_replace, raw)


def xml_escape_text(value: str) -> str:
    out = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # Apple's property lists escape CR so that XML line-ending normalisation cannot eat it.
    return out.replace("\r", "&#13;")


@dataclass(frozen=True)
class StringsDictUnit:
    structural_path: str
    key: str
    kind: str  # format | plural_category
    variable: str | None
    category: str | None
    text: str
    span: tuple[int, int]
    line_number: int
    value_type: str | None


@dataclass
class StringsDictVariable:
    name: str
    spec_type: str | None
    value_type: str | None
    categories: tuple[str, ...]
    is_plural: bool
    referenced: bool
    unknown_keys: tuple[str, ...]
    unknown_category_like_keys: tuple[str, ...]


@dataclass
class StringsDictEntry:
    key: str
    format_text: str | None
    variables: list[StringsDictVariable]
    line_number: int


@dataclass
class StringsDictDocument:
    entries: list[StringsDictEntry]
    units: list[StringsDictUnit]
    xml_declaration: str | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def by_path(self) -> dict[str, StringsDictUnit]:
        return {unit.structural_path: unit for unit in self.units}


def _error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    filename: str,
    reason: str,
    recovery_hint: str,
    **diagnostics: Any,
) -> CatDomainError:
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.SEGMENT_EXTRACT,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics={"filename": filename, "reason": reason, **diagnostics},
    )


def _is_category_like(name: str) -> bool:
    """True when a variable-dictionary member name looks like a misspelled plural category.

    Apple defines exactly six categories plus the two format-metadata keys; anything else is
    metadata that must be preserved. A name that differs from a real category only by case,
    whitespace or a typo is far more likely a broken category than metadata, and the runtime
    would silently ignore it — so it is refused instead of preserved-with-a-shrug.
    """
    normalized = name.strip().lower()
    if normalized in PLURAL_CATEGORIES:
        return True
    if not normalized or any(char in normalized for char in "_-. "):
        return False
    for category in PLURAL_CATEGORIES:
        # A truncation of a real category ("oth", "man") is a broken category, not metadata:
        # the runtime would silently ignore it and the language would lose that form.
        if len(normalized) >= 3 and category.startswith(normalized):
            return True
        if difflib.SequenceMatcher(None, normalized, category).ratio() >= 0.8:
            return True
    return False


def _localname(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _mask_comments(text: str) -> str:
    """Blank out XML comments while keeping offsets and line structure intact."""
    out = list(text)
    cursor = 0
    while True:
        start = text.find("<!--", cursor)
        if start == -1:
            break
        end = text.find("-->", start + 4)
        if end == -1:
            break
        for index in range(start, min(end + 3, len(text))):
            if out[index] not in "\r\n":
                out[index] = " "
        cursor = end + 3
    return "".join(out)


def _scan_string_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    masked = _mask_comments(text)
    for match in _STRING_ELEMENT_RE.finditer(masked):
        if match.group(1) is None:
            spans.append((match.start(), match.start()))
        else:
            spans.append((match.start(1), match.end(1)))
    return spans


def _plist_dict_children(element: Any, *, filename: str, context: str) -> list[Any]:
    return [child for child in element if _localname(child.tag)]


def _require_string_value(element: Any, *, filename: str, key: str) -> str:
    if _localname(element.tag) != "string":
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
            (
                f"Stringsdict file '{filename}' declares a non-string value for '{key}'. "
                "Every stringsdict value is a string."
            ),
            filename=filename,
            reason="non_string_value",
            key_path=context_key(key),
            recovery_hint="Re-save the .stringsdict from Xcode so every plural category holds a string.",
        )
    return element.text or ""


def context_key(key: str) -> str:
    """Structural identity fragment; sorted-safe and free of user-visible text."""
    return "|".join(part.strip().replace("|", "_") for part in str(key).split("\u0001"))


def parse_stringsdict_document(
    text: str,
    filename: str,
    *,
    max_units: int,
    max_depth: int,
    max_bytes: int,
) -> StringsDictDocument:
    """Parse and validate a ``.stringsdict`` document with exact value spans."""
    from app.filters.apple_localization.loading import load_xml_plist

    root = load_xml_plist(text, filename, max_bytes=max_bytes, max_depth=max_depth)
    if _localname(root.tag) != "plist":
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
            f"Stringsdict file '{filename}' has no <plist> root element.",
            filename=filename,
            reason="missing_plist_root",
            recovery_hint="Upload a genuine .stringsdict produced by Xcode or genstrings.",
        )
    top_level = _plist_dict_children(root, filename=filename, context="plist")
    if len(top_level) != 1 or _localname(top_level[0].tag) != "dict":
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
            (
                f"Stringsdict file '{filename}' must contain exactly one top-level "
                "<dict> of key → dictionary entries."
            ),
            filename=filename,
            reason="top_level_not_single_dict",
            recovery_hint="Re-save the .stringsdict from Xcode; a stringsdict is a dictionary of dictionaries.",
        )
    root_dict = top_level[0]

    spans = _scan_string_spans(text)
    string_elements = [
        element for element in root.iter() if _localname(element.tag) == "string"
    ]
    if len(spans) != len(string_elements):
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGSDICT_MALFORMED,
            (
                f"Stringsdict file '{filename}' could not be mapped to byte spans "
                f"({len(string_elements)} <string> elements vs {len(spans)} spans)."
            ),
            filename=filename,
            reason="span_alignment_failed",
            recovery_hint=(
                "Remove CDATA sections or hand-edited markup from the .stringsdict and "
                "re-save it from Xcode. Exact span mapping is required so export can prove "
                "it only rewrote authorised values."
            ),
        )
    span_by_element = {
        id(element): span for element, span in zip(string_elements, spans)
    }

    # Verify every located span unescapes to exactly the value the hardened XML parse read.
    for element in string_elements:
        start, end = span_by_element[id(element)]
        raw_slice = text[start:end]
        decoded = xml_unescape(raw_slice, filename=filename, offset=start)
        if decoded != (element.text or ""):
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGSDICT_MALFORMED,
                (
                    f"Stringsdict file '{filename}' has a <string> whose raw bytes do not "
                    "decode to the parsed value."
                ),
                filename=filename,
                reason="span_value_mismatch",
                offset=start,
                recovery_hint="Re-save the file from Xcode; mixed escaping cannot be exported safely.",
            )

    entries: list[StringsDictEntry] = []
    units: list[StringsDictUnit] = []
    warnings: list[dict[str, Any]] = []
    counts = {
        "entries": 0,
        "plural_variables": 0,
        "non_plural_variables": 0,
        "plural_categories": 0,
        "format_strings": 0,
        "unknown_metadata_keys": 0,
        "units": 0,
    }
    seen_keys: set[str] = set()
    duplicate_keys: list[int] = []
    entries_without_format = 0

    children = list(root_dict)
    index = 0
    while index < len(children):
        key_element = children[index]
        if _localname(key_element.tag) != "key":
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                f"Stringsdict file '{filename}' has a value without a preceding <key>.",
                filename=filename,
                reason="orphan_value",
                recovery_hint="Every dictionary value needs a <key> element before it.",
            )
        key = key_element.text or ""
        if index + 1 >= len(children):
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                f"Stringsdict file '{filename}' ends with a <key> that has no value.",
                filename=filename,
                reason="key_without_value",
                recovery_hint="Add the dictionary for the trailing key or remove it.",
            )
        value_element = children[index + 1]
        index += 2

        if key in seen_keys:
            duplicate_keys.append(key_element.sourceline or 0)
            continue
        seen_keys.add(key)
        counts["entries"] += 1

        if _localname(value_element.tag) != "dict":
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                (
                    f"Stringsdict file '{filename}' maps a key to a non-dictionary value. "
                    "Every stringsdict key maps to a dictionary."
                ),
                filename=filename,
                reason="entry_not_dict",
                recovery_hint="Re-save the .stringsdict from Xcode so each key maps to a dictionary.",
            )

        entry_children = list(value_element)
        if len(entry_children) % 2 != 0:
            raise _error(
                DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                f"Stringsdict file '{filename}' has an unbalanced dictionary entry.",
                filename=filename,
                reason="unbalanced_dict",
                recovery_hint="Re-save the .stringsdict from Xcode.",
            )

        format_text: str | None = None
        variables: list[StringsDictVariable] = []
        variable_names: list[str] = []
        entry_seen: set[str] = set()
        cursor = 0
        variable_payloads: list[tuple[str, Any, list[tuple[str, Any]]]] = []
        while cursor < len(entry_children):
            sub_key_element = entry_children[cursor]
            if _localname(sub_key_element.tag) != "key":
                raise _error(
                    DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                    f"Stringsdict file '{filename}' has a dictionary value without a <key>.",
                    filename=filename,
                    reason="orphan_value",
                    recovery_hint="Re-save the .stringsdict from Xcode.",
                )
            sub_key = sub_key_element.text or ""
            if cursor + 1 >= len(entry_children):
                raise _error(
                    DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                    f"Stringsdict file '{filename}' ends with a trailing key.",
                    filename=filename,
                    reason="key_without_value",
                    recovery_hint="Re-save the .stringsdict from Xcode.",
                )
            sub_value = entry_children[cursor + 1]
            cursor += 2
            if sub_key in entry_seen:
                raise _error(
                    DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                    (
                        f"Stringsdict file '{filename}' declares '{sub_key}' twice inside one "
                        "entry."
                    ),
                    filename=filename,
                    reason="duplicate_entry_member",
                    duplicate_member=sub_key,
                    recovery_hint=(
                        "Each entry declares NSStringLocalizedFormatKey and each variable "
                        "dictionary exactly once."
                    ),
                )
            entry_seen.add(sub_key)
            if sub_key == FORMAT_KEY:
                format_text = _require_string_value(
                    sub_value, filename=filename, key=FORMAT_KEY
                )
                counts["format_strings"] += 1
            else:
                variable_names.append(sub_key)
                variable_payloads.append((sub_key, sub_value, list(sub_value)))

        referenced_names: set[str] = set()
        if format_text is not None:
            referenced_names = {
                match.group(1) for match in PLURAL_VARIABLE_REF_RE.finditer(format_text)
            }
            undeclared = sorted(referenced_names - set(variable_names))
            if undeclared:
                raise CatDomainError(
                    DiagnosticErrorCode.APPLE_STRINGSDICT_UNKNOWN_VARIABLE_REF,
                    (
                        f"Stringsdict file '{filename}' has an NSStringLocalizedFormatKey "
                        f"that references {len(undeclared)} undeclared variable(s)."
                    ),
                    stage=ProcessingStage.SEGMENT_EXTRACT,
                    http_status=400,
                    recovery_hint=(
                        "Declare a dictionary for every %#@variable@ reference in the same "
                        "entry (next to NSStringLocalizedFormatKey), or fix the reference so "
                        "its name matches an existing variable dictionary."
                    ),
                    diagnostics={
                        "filename": filename,
                        "reason": "unknown_plural_variable",
                        "undeclared_variables": undeclared,
                    },
                )

        if format_text is not None:
            start, end = span_by_element[
                id(_find_string_element(value_element, FORMAT_KEY))
            ]
            units.append(
                StringsDictUnit(
                    structural_path=f"{key}\u0001{FORMAT_KEY}",
                    key=key,
                    kind="format",
                    variable=None,
                    category=None,
                    text=format_text,
                    span=(start, end),
                    line_number=_find_string_element(
                        value_element, FORMAT_KEY
                    ).sourceline
                    or 0,
                    value_type=None,
                )
            )

        for variable_name, variable_element, variable_children in variable_payloads:
            if _localname(variable_element.tag) != "dict":
                raise _error(
                    DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                    (
                        f"Stringsdict file '{filename}' declares variable '{variable_name}' as "
                        "a non-dictionary value."
                    ),
                    filename=filename,
                    reason="variable_not_dict",
                    variable=variable_name,
                    recovery_hint="Every NSStringLocalizedFormatKey variable is a dictionary of format metadata and categories.",
                )
            if len(variable_children) % 2 != 0:
                raise _error(
                    DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                    f"Stringsdict file '{filename}' has an unbalanced variable dictionary.",
                    filename=filename,
                    reason="unbalanced_dict",
                    variable=variable_name,
                    recovery_hint="Re-save the .stringsdict from Xcode.",
                )
            spec_type: str | None = None
            value_type: str | None = None
            category_map: dict[str, Any] = {}
            unknown_keys: list[str] = []
            category_like_unknown: list[str] = []
            seen_members: set[str] = set()
            cursor = 0
            while cursor < len(variable_children):
                member_key_element = variable_children[cursor]
                if _localname(member_key_element.tag) != "key":
                    raise _error(
                        DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                        f"Stringsdict file '{filename}' has a variable value without a <key>.",
                        filename=filename,
                        reason="orphan_value",
                        variable=variable_name,
                        recovery_hint="Re-save the .stringsdict from Xcode.",
                    )
                member_key = member_key_element.text or ""
                if cursor + 1 >= len(variable_children):
                    raise _error(
                        DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                        f"Stringsdict file '{filename}' ends with a trailing variable key.",
                        filename=filename,
                        reason="key_without_value",
                        variable=variable_name,
                        recovery_hint="Re-save the .stringsdict from Xcode.",
                    )
                member_value = variable_children[cursor + 1]
                cursor += 2
                if member_key in seen_members:
                    raise _error(
                        DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
                        (
                            f"Stringsdict file '{filename}' declares '{member_key}' twice in "
                            f"variable dictionary '{variable_name}'."
                        ),
                        filename=filename,
                        reason="duplicate_variable_member",
                        variable=variable_name,
                        duplicate_member=member_key,
                        recovery_hint="Declare each plural category once per variable dictionary.",
                    )
                seen_members.add(member_key)
                if member_key == FORMAT_SPEC_TYPE_KEY:
                    spec_type = _require_string_value(
                        member_value, filename=filename, key=member_key
                    )
                elif member_key == FORMAT_VALUE_TYPE_KEY:
                    value_type = _require_string_value(
                        member_value, filename=filename, key=member_key
                    )
                elif member_key in PLURAL_CATEGORIES:
                    category_map[member_key] = member_value
                elif _is_category_like(member_key):
                    raise _error(
                        DiagnosticErrorCode.APPLE_STRINGSDICT_INVALID_CATEGORY,
                        (
                            f"Stringsdict file '{filename}' variable '{variable_name}' uses an "
                            "unknown plural category."
                        ),
                        filename=filename,
                        reason="invalid_plural_category",
                        variable=variable_name,
                        category=member_key,
                        recovery_hint=(
                            "Apple plural categories are exactly zero, one, two, few, many "
                            "and other. A misspelled category is ignored by the runtime, so "
                            "it is refused rather than guessed."
                        ),
                    )
                else:
                    unknown_keys.append(member_key)

            is_plural = spec_type == PLURAL_RULE_SPEC_TYPE
            if is_plural:
                counts["plural_variables"] += 1
                if "other" not in category_map:
                    raise CatDomainError(
                        DiagnosticErrorCode.APPLE_STRINGSDICT_MISSING_OTHER,
                        (
                            f"Stringsdict file '{filename}' variable dictionary "
                            f"'{variable_name}' (entry on line "
                            f"{variable_element.sourceline or 0}) has no 'other' category."
                        ),
                        stage=ProcessingStage.SEGMENT_EXTRACT,
                        http_status=400,
                        recovery_hint=(
                            "Apple requires 'other' in every NSStringPluralRuleType "
                            "dictionary; it is the fallback the runtime uses for every "
                            "category the language needs. The filter will not invent it — "
                            "add it in Xcode (or in the source file) with the correct text."
                        ),
                        diagnostics={
                            "filename": filename,
                            "reason": "missing_other_category",
                            "variable": variable_name,
                            "declared_categories": sorted(category_map),
                        },
                    )
            else:
                counts["non_plural_variables"] += 1

            categories = tuple(
                category for category in PLURAL_CATEGORIES if category in category_map
            )
            variables.append(
                StringsDictVariable(
                    name=variable_name,
                    spec_type=spec_type,
                    value_type=value_type,
                    categories=categories,
                    is_plural=is_plural,
                    referenced=variable_name in referenced_names,
                    unknown_keys=tuple(unknown_keys),
                    unknown_category_like_keys=tuple(category_like_unknown),
                )
            )
            counts["unknown_metadata_keys"] += len(unknown_keys)

            if not is_plural:
                continue

            for category in categories:
                element = category_map[category]
                text_value = _require_string_value(
                    element, filename=filename, key=f"{variable_name}/{category}"
                )
                start, end = span_by_element[id(element)]
                counts["plural_categories"] += 1
                units.append(
                    StringsDictUnit(
                        structural_path=f"{key}\u0001{variable_name}\u0001{category}",
                        key=key,
                        kind="plural_category",
                        variable=variable_name,
                        category=category,
                        text=text_value,
                        span=(start, end),
                        line_number=element.sourceline or 0,
                        value_type=value_type,
                    )
                )

        entries.append(
            StringsDictEntry(
                key=key,
                format_text=format_text,
                variables=variables,
                line_number=key_element.sourceline or 0,
            )
        )

        if format_text is None:
            entries_without_format += 1

        if len(units) > max_units:
            raise _error(
                DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED,
                (
                    f"Stringsdict file '{filename}' declares more than {max_units} "
                    "translatable units, which exceeds the configured limit."
                ),
                filename=filename,
                reason="unit_limit_exceeded",
                recovery_hint="Split the .stringsdict into smaller files and upload them separately.",
            )

    if duplicate_keys:
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
            (
                f"Stringsdict file '{filename}' declares {len(duplicate_keys)} key(s) more "
                "than once."
            ),
            filename=filename,
            reason="duplicate_key",
            recovery_hint=(
                "Remove the duplicate entries. A property list with duplicate keys has "
                "platform-dependent resolution, so neither definition can be translated safely."
            ),
            duplicates=duplicate_keys[:20],
            duplicate_count=len(duplicate_keys),
        )

    if not entries:
        raise _error(
            DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
            f"Stringsdict file '{filename}' contains no string dictionaries.",
            filename=filename,
            reason="no_entries",
            recovery_hint="A .stringsdict maps at least one key to a dictionary containing NSStringLocalizedFormatKey.",
        )

    unreferenced = sorted(
        variable.name
        for entry in entries
        for variable in entry.variables
        if variable.is_plural and not variable.referenced
    )
    if entries_without_format:
        warnings.append(
            {
                "code": "apple.stringsdict_missing_format_key",
                "part_name": filename,
                "message": (
                    f"{entries_without_format} entr(ies) declare no {FORMAT_KEY}. They are "
                    "preserved untouched and are not translatable."
                ),
            }
        )
    if unreferenced:
        warnings.append(
            {
                "code": "apple.stringsdict_unreferenced_variable",
                "part_name": filename,
                "message": (
                    f"{len(unreferenced)} plural variable dictionary(ies) are not referenced "
                    "by their NSStringLocalizedFormatKey. Their categories are still exposed "
                    "as translation units and preserved on export."
                ),
            }
        )
    non_plural = sum(
        1 for entry in entries for variable in entry.variables if not variable.is_plural
    )
    if non_plural:
        warnings.append(
            {
                "code": "apple.stringsdict_non_plural_variable_preserved",
                "part_name": filename,
                "message": (
                    f"{non_plural} variable dictionary(ies) do not declare "
                    f"{FORMAT_SPEC_TYPE_KEY}={PLURAL_RULE_SPEC_TYPE} "
                    "(or declare another spec type). Apple documents only the plural-rule "
                    "type, so these dictionaries are preserved untouched and are NOT "
                    "translatable instead of being guessed."
                ),
            }
        )
    unknown_metadata = sum(
        1 for entry in entries for variable in entry.variables if variable.unknown_keys
    )
    if unknown_metadata:
        warnings.append(
            {
                "code": "apple.stringsdict_unknown_metadata_preserved",
                "part_name": filename,
                "message": (
                    f"{unknown_metadata} variable dictionary(ies) declare metadata keys this "
                    "workflow does not interpret. They are preserved byte-for-byte."
                ),
            }
        )

    counts["units"] = len(units)
    xml_declaration = (
        text[: text.find("?>") + 2] if text.lstrip().startswith("<?xml") else None
    )
    return StringsDictDocument(
        entries=entries,
        units=units,
        xml_declaration=xml_declaration,
        warnings=warnings,
        counts=counts,
    )


def _find_string_element(entry_element: Any, member_key: str) -> Any:
    children = list(entry_element)
    for index, child in enumerate(children):
        if (
            _localname(child.tag) == "key"
            and (child.text or "") == member_key
            and index + 1 < len(children)
        ):
            return children[index + 1]
    raise CatDomainError(
        DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE,
        "Stringsdict entry structure could not be resolved while mapping value spans.",
        stage=ProcessingStage.FORMAT_DETECT,
        http_status=400,
        diagnostics={"reason": "entry_member_not_found"},
    )


__all__ = [
    "FORMAT_KEY",
    "FORMAT_SPEC_TYPE_KEY",
    "FORMAT_VALUE_TYPE_KEY",
    "PLURAL_CATEGORIES",
    "PLURAL_RULE_SPEC_TYPE",
    "StringsDictDocument",
    "StringsDictEntry",
    "StringsDictUnit",
    "StringsDictVariable",
    "context_key",
    "parse_stringsdict_document",
    "xml_escape_text",
    "xml_unescape",
]
