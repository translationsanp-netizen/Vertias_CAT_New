"""``.xcstrings`` (Xcode String Catalog) JSON syntax, span scanning and catalog semantics.

A String Catalog is a JSON document. Apple publishes **no schema document** for it; the
structure below is the one Xcode 15+ produces and the one the community has reverse
engineered (see ``docs/apple-localization-workflow.md`` for the evidence table):

    {
      "sourceLanguage" : "en",
      "strings" : {
        "<key>" : {
          "comment" : "…",                  # developer comment (preserved)
          "extractionState" : "manual" | "stale",
          "shouldTranslate" : false,
          "localizations" : {
            "<lang>" : {
              "stringUnit" : { "state" : "translated", "value" : "…" }
              # or
              "variations" : {
                "plural" : { "one" : { "stringUnit" : … }, "other" : … },
                "device" : { "iphone" : …, "ipad" : …, "mac" : …, "applewatch" : … }
              }
            }
          },
          "substitutions" : { "<argName>" : { "argNum" : 1, "formatSpecifier" : "lld",
                                              "variations" : { … } } }
        }
      },
      "version" : "1.0"
    }

What this module guarantees:

* **Not generic JSON.** A catalog is recognised by structure (``sourceLanguage`` +
  ``strings`` + ``version``), never by the ``.json`` extension or by a filename.
* **Duplicate keys are refused** (``APPLE_XCSTRINGS_DUPLICATE_KEY``). ``json.loads`` would
  silently keep the last duplicate; Apple's tools have no documented precedence, so
  overwriting either entry would lose a translation.
* **Every string token keeps its exact span**, so export can rewrite only the values it is
  authorised to change and leave comments, states, unknown fields, ordering and whitespace
  untouched.
* **Variations are never flattened.** Each plural category and each device variant is its
  own translation unit with a stable identity: ``key|plural:few|device:iphone``.
* **States are preserved verbatim.** The importer never changes ``state`` and never invents
  a transition (``new`` → ``translated``); export only fills in a *missing* target-language
  localization with the state Xcode itself writes for imported translations.
* **Unknown fields survive.** Unknown entry fields, unknown variation kinds, unknown
  device keys and future top-level fields are kept byte-for-byte and reported once.
* The catalog ``version`` is accepted only for the versions whose structure is observed
  (``1.0`` and ``1.1``); anything else is refused instead of guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

SUPPORTED_CATALOG_VERSIONS: tuple[str, ...] = ("1.0", "1.1")
PLURAL_CATEGORIES: tuple[str, ...] = ("zero", "one", "two", "few", "many", "other")
DEVICE_VARIANTS: tuple[str, ...] = (
    "iphone",
    "ipad",
    "mac",
    "applewatch",
    "applevision",
    "other",
)
VARIATION_KINDS: tuple[str, ...] = ("plural", "device")
DOCUMENTED_STATES: tuple[str, ...] = ("new", "translated", "needs_review", "stale")
EXTRACTION_STATES: tuple[str, ...] = ("manual", "stale")

_LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*$")
_SAFE_LABEL_KEYS = frozenset(
    {
        "version",
        "sourceLanguage",
        "strings",
        "comment",
        "extractionState",
        "shouldTranslate",
        "localizations",
        "stringUnit",
        "state",
        "value",
        "variations",
        "plural",
        "device",
        "substitutions",
        "argNum",
        "formatSpecifier",
        *PLURAL_CATEGORIES,
        *DEVICE_VARIANTS,
    }
)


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
        stage=ProcessingStage.FORMAT_DETECT,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics={"filename": filename, "reason": reason, **diagnostics},
    )


def _label(path: tuple[Any, ...]) -> str:
    """Sanitised structural label: schema words plus indices, never catalog text."""
    parts = ["$"]
    for segment in path:
        if isinstance(segment, int):
            parts.append(f"[{segment}]")
        elif segment in _SAFE_LABEL_KEYS:
            parts.append(f".{segment}")
        else:
            parts.append(".[#]")
    return "".join(parts)


@dataclass(frozen=True)
class JsonStringSpan:
    path: tuple[Any, ...]
    open_quote: int
    content_start: int
    content_end: int
    token_end: int
    value: str


@dataclass(frozen=True)
class JsonObjectSpan:
    path: tuple[Any, ...]
    open_index: int
    close_index: int
    member_count: int
    indent: str
    key_separator: str
    newline: str


@dataclass
class JsonScan:
    root: Any
    strings: dict[tuple[Any, ...], JsonStringSpan]
    keys: dict[tuple[Any, ...], JsonStringSpan]
    objects: dict[tuple[Any, ...], JsonObjectSpan]
    ordered_strings: list[JsonStringSpan]
    node_count: int
    newline: str


class _JsonReader:
    """Bounded recursive-descent JSON reader that records token spans."""

    def __init__(
        self, text: str, filename: str, *, max_depth: int, max_nodes: int
    ) -> None:
        self.text = text
        self.filename = filename
        self.pos = 0
        self.max_depth = max_depth
        self.max_nodes = max_nodes
        self.node_count = 0
        self.strings: dict[tuple[Any, ...], JsonStringSpan] = {}
        self.keys: dict[tuple[Any, ...], JsonStringSpan] = {}
        self.objects: dict[tuple[Any, ...], JsonObjectSpan] = {}
        self.ordered_strings: list[JsonStringSpan] = []
        self.newline = "\r\n" if "\r\n" in text else "\n"

    # -- low level -----------------------------------------------------------------
    def _fail(
        self, reason: str, message: str, *, hint: str, position: int | None = None
    ) -> None:
        raise _error(
            DiagnosticErrorCode.APPLE_XCSTRINGS_MALFORMED,
            message,
            filename=self.filename,
            reason=reason,
            offset=self.pos if position is None else position,
            recovery_hint=hint,
        )

    def _skip_ws(self) -> None:
        text = self.text
        while self.pos < len(text) and text[self.pos] in " \t\r\n":
            self.pos += 1

    def _read_string(self, path: tuple[Any, ...]) -> tuple[str, JsonStringSpan]:
        if self.pos >= len(self.text) or self.text[self.pos] != '"':
            self._fail(
                "expected_string",
                f"String catalog '{self.filename}' has a non-string token where a string was expected.",
                hint="The catalog is not valid JSON. Re-export it from Xcode.",
            )
        open_quote = self.pos
        self.pos += 1
        content_start = self.pos
        out: list[str] = []
        text = self.text
        while True:
            if self.pos >= len(text):
                self._fail(
                    "unterminated_string",
                    f"String catalog '{self.filename}' ends inside a JSON string.",
                    hint="The file is truncated. Re-export the catalog from Xcode.",
                )
            ch = text[self.pos]
            if ch == '"':
                content_end = self.pos
                self.pos += 1
                value = "".join(out)
                span = JsonStringSpan(
                    path=path,
                    open_quote=open_quote,
                    content_start=content_start,
                    content_end=content_end,
                    token_end=self.pos,
                    value=value,
                )
                self.strings[path] = span
                self.ordered_strings.append(span)
                return value, span
            if ch == "\\":
                decoded, self.pos = self._read_escape()
                out.append(decoded)
                continue
            if ord(ch) < 0x20:
                self._fail(
                    "raw_control_character",
                    f"String catalog '{self.filename}' contains an unescaped control character in a string.",
                    hint="Control characters must be escaped (\\n, \\t, \\u0000…). Re-export from Xcode.",
                )
            out.append(ch)
            self.pos += 1

    def _read_escape(self) -> tuple[str, int]:
        text = self.text
        cursor = self.pos + 1
        if cursor >= len(text):
            self._fail(
                "dangling_escape",
                f"String catalog '{self.filename}' ends with a dangling escape sequence.",
                hint="The file is truncated. Re-export the catalog from Xcode.",
            )
        simple = {
            '"': '"',
            "\\": "\\",
            "/": "/",
            "b": "\b",
            "f": "\f",
            "n": "\n",
            "r": "\r",
            "t": "\t",
        }
        char = text[cursor]
        if char in simple:
            return simple[char], cursor + 1
        if char != "u":
            self._fail(
                "invalid_escape",
                f"String catalog '{self.filename}' contains an invalid JSON escape sequence.",
                hint='Only \\" \\\\ \\/ \\b \\f \\n \\r \\t and \\uXXXX are valid JSON escapes.',
                position=self.pos,
            )
        digits = text[cursor + 1 : cursor + 5]
        if len(digits) != 4 or any(c not in "0123456789abcdefABCDEF" for c in digits):
            self._fail(
                "invalid_unicode_escape",
                f"String catalog '{self.filename}' contains a malformed \\u escape.",
                hint="A JSON \\u escape needs exactly four hexadecimal digits.",
                position=self.pos,
            )
        code_unit = int(digits, 16)
        cursor += 5
        if 0xD800 <= code_unit <= 0xDBFF:
            if text[cursor : cursor + 2] == "\\u":
                low_digits = text[cursor + 2 : cursor + 6]
                if len(low_digits) == 4 and all(
                    c in "0123456789abcdefABCDEF" for c in low_digits
                ):
                    low = int(low_digits, 16)
                    if 0xDC00 <= low <= 0xDFFF:
                        combined = (
                            0x10000 + ((code_unit - 0xD800) << 10) + (low - 0xDC00)
                        )
                        return chr(combined), cursor + 6
            self._fail(
                "unpaired_surrogate",
                f"String catalog '{self.filename}' contains an unpaired UTF-16 surrogate escape.",
                hint="Repair the affected string in Xcode; JSON requires surrogate pairs.",
                position=self.pos,
            )
        if 0xDC00 <= code_unit <= 0xDFFF:
            self._fail(
                "unpaired_surrogate",
                f"String catalog '{self.filename}' contains an unpaired UTF-16 surrogate escape.",
                hint="Repair the affected string in Xcode; JSON requires surrogate pairs.",
                position=self.pos,
            )
        return chr(code_unit), cursor

    def _count_node(self) -> None:
        self.node_count += 1
        if self.node_count > self.max_nodes:
            raise _error(
                DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED,
                (
                    f"String catalog '{self.filename}' exceeds the configured structural node "
                    f"limit ({self.max_nodes})."
                ),
                filename=self.filename,
                reason="node_limit_exceeded",
                recovery_hint="Split the catalog into several smaller catalogs and upload them separately.",
            )

    # -- grammar -------------------------------------------------------------------
    def parse_document(self) -> Any:
        text = self.text
        if text.startswith("\ufeff"):
            self.pos = 1
        self._skip_ws()
        value = self._parse_value((), depth=0)
        self._skip_ws()
        if self.pos != len(text):
            self._fail(
                "trailing_content",
                f"String catalog '{self.filename}' has trailing content after the root object.",
                hint="A catalog is exactly one JSON object. Remove the extra content.",
            )
        return value

    def _parse_value(self, path: tuple[Any, ...], *, depth: int) -> Any:
        if depth > self.max_depth:
            raise _error(
                DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED,
                (
                    f"String catalog '{self.filename}' nests deeper than the configured limit "
                    f"({self.max_depth})."
                ),
                filename=self.filename,
                reason="depth_limit_exceeded",
                recovery_hint="A catalog nests only a few levels (entry → localizations → variations). Check for a corrupted file.",
            )
        self._count_node()
        self._skip_ws()
        if self.pos >= len(self.text):
            self._fail(
                "unexpected_end",
                f"String catalog '{self.filename}' ends where a value was expected.",
                hint="The file is truncated. Re-export from Xcode.",
            )
        ch = self.text[self.pos]
        if ch == "{":
            return self._parse_object(path, depth=depth)
        if ch == "[":
            return self._parse_array(path, depth=depth)
        if ch == '"':
            value, _span = self._read_string(path)
            return value
        if self.text.startswith("true", self.pos):
            self.pos += 4
            return True
        if self.text.startswith("false", self.pos):
            self.pos += 5
            return False
        if self.text.startswith("null", self.pos):
            self.pos += 4
            return None
        return self._parse_number()

    def _parse_number(self) -> Any:
        start = self.pos
        text = self.text
        if self.pos < len(text) and text[self.pos] == "-":
            self.pos += 1
        digits_start = self.pos
        while self.pos < len(text) and text[self.pos].isdigit():
            self.pos += 1
        if self.pos == digits_start:
            self._fail(
                "invalid_value",
                f"String catalog '{self.filename}' contains an invalid JSON value.",
                hint="Re-export the catalog from Xcode; the file is not valid JSON.",
            )
        is_float = False
        if self.pos < len(text) and text[self.pos] == ".":
            is_float = True
            self.pos += 1
            while self.pos < len(text) and text[self.pos].isdigit():
                self.pos += 1
        if self.pos < len(text) and text[self.pos] in "eE":
            is_float = True
            self.pos += 1
            if self.pos < len(text) and text[self.pos] in "+-":
                self.pos += 1
            while self.pos < len(text) and text[self.pos].isdigit():
                self.pos += 1
        raw = text[start : self.pos]
        return float(raw) if is_float else int(raw)

    def _parse_array(self, path: tuple[Any, ...], *, depth: int) -> list[Any]:
        self.pos += 1
        items: list[Any] = []
        self._skip_ws()
        if self.pos < len(self.text) and self.text[self.pos] == "]":
            self.pos += 1
            return items
        index = 0
        while True:
            items.append(self._parse_value((*path, index), depth=depth + 1))
            index += 1
            self._skip_ws()
            if self.pos >= len(self.text):
                self._fail(
                    "unterminated_array",
                    f"String catalog '{self.filename}' has an unterminated JSON array.",
                    hint="Re-export the catalog from Xcode.",
                )
            ch = self.text[self.pos]
            self.pos += 1
            if ch == "]":
                return items
            if ch != ",":
                self._fail(
                    "expected_comma",
                    f"String catalog '{self.filename}' is missing a ',' between array items.",
                    hint="Re-export the catalog from Xcode.",
                    position=self.pos - 1,
                )

    def _parse_object(self, path: tuple[Any, ...], *, depth: int) -> dict[str, Any]:
        open_index = self.pos
        self.pos += 1
        members: dict[str, Any] = {}
        seen: set[str] = set()
        duplicates: list[dict[str, Any]] = []
        member_index = 0
        first_key_start: int | None = None
        indent = ""
        key_separator = ": "
        self._skip_ws()
        if self.pos < len(self.text) and self.text[self.pos] == "}":
            close_index = self.pos
            self.pos += 1
            self.objects[path] = JsonObjectSpan(
                path=path,
                open_index=open_index,
                close_index=close_index,
                member_count=0,
                indent="",
                key_separator=key_separator,
                newline=self.newline,
            )
            return members
        while True:
            self._skip_ws()
            if member_index == 0:
                first_key_start = self.pos
                indent = self._detect_indent(first_key_start)
            key, key_span = self._read_string((*path, f"key{member_index}"))
            self.keys[(*path, key)] = key_span
            self._skip_ws()
            if self.pos >= len(self.text) or self.text[self.pos] != ":":
                self._fail(
                    "expected_colon",
                    f"String catalog '{self.filename}' is missing a ':' after an object key.",
                    hint="Re-export the catalog from Xcode.",
                    position=self.pos,
                )
            separator_start = self.pos
            self.pos += 1
            separator_end = self.pos
            while separator_end < len(self.text) and self.text[separator_end] == " ":
                separator_end += 1
            if member_index == 0:
                key_separator = self.text[separator_start:separator_end]
            self.pos = separator_end
            member_path = (*path, key)
            if key in seen:
                duplicates.append(
                    {
                        "path": _label(path),
                        "member_index": member_index,
                        "first_member_index": member_index - 1,
                    }
                )
            seen.add(key)
            value = self._parse_value(member_path, depth=depth + 1)
            members[key] = value
            member_index += 1
            self._skip_ws()
            if self.pos >= len(self.text):
                self._fail(
                    "unterminated_object",
                    f"String catalog '{self.filename}' has an unterminated JSON object.",
                    hint="Re-export the catalog from Xcode.",
                )
            ch = self.text[self.pos]
            self.pos += 1
            if ch == "}":
                close_index = self.pos - 1
                self.objects[path] = JsonObjectSpan(
                    path=path,
                    open_index=open_index,
                    close_index=close_index,
                    member_count=member_index,
                    indent=indent,
                    key_separator=key_separator,
                    newline=self.newline,
                )
                if duplicates:
                    raise _error(
                        DiagnosticErrorCode.APPLE_XCSTRINGS_DUPLICATE_KEY,
                        (
                            f"String catalog '{self.filename}' contains {len(duplicates)} "
                            f"duplicate JSON key(s) inside one object."
                        ),
                        filename=self.filename,
                        reason="duplicate_json_key",
                        recovery_hint=(
                            "Remove the duplicated catalog entries. JSON parsers disagree on "
                            "which duplicate wins, so translating either one could silently "
                            "discard the other."
                        ),
                        duplicates=duplicates[:20],
                        duplicate_count=len(duplicates),
                    )
                return members
            if ch != ",":
                self._fail(
                    "expected_comma",
                    f"String catalog '{self.filename}' is missing a ',' between object members.",
                    hint="Re-export the catalog from Xcode.",
                    position=self.pos - 1,
                )

    def _detect_indent(self, position: int) -> str:
        line_start = self.text.rfind("\n", 0, position)
        if line_start == -1:
            return ""
        prefix = self.text[line_start + 1 : position]
        return prefix if prefix.strip() == "" else ""


def scan_json(
    text: str,
    filename: str,
    *,
    max_depth: int,
    max_nodes: int,
) -> JsonScan:
    reader = _JsonReader(text, filename, max_depth=max_depth, max_nodes=max_nodes)
    root = reader.parse_document()
    return JsonScan(
        root=root,
        strings=reader.strings,
        keys=reader.keys,
        objects=reader.objects,
        ordered_strings=reader.ordered_strings,
        node_count=reader.node_count,
        newline=reader.newline,
    )


# ---------------------------------------------------------------------------------------
# Catalog semantics
# ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class VariationPath:
    """One ``(kind, value)`` step, e.g. ``("plural", "few")``."""

    kind: str
    value: str

    def label(self) -> str:
        return f"{self.kind}:{self.value}"


@dataclass(frozen=True)
class CatalogLeaf:
    """A localized value (or a variation leaf) with the exact span of its ``value`` token."""

    path: tuple[Any, ...]
    variation_path: tuple[VariationPath, ...]
    text: str
    state: str | None
    state_path: tuple[Any, ...] | None
    value_path: tuple[Any, ...]
    line_number: int


@dataclass
class CatalogUnit:
    key: str
    language: str | None
    variation_path: tuple[VariationPath, ...]
    text: str
    structural_path: str
    value_path: tuple[Any, ...] | None
    state: str | None
    target_language: str | None
    target_variation_path: tuple[VariationPath, ...] | None
    creatable: bool
    is_source: bool
    key_path: tuple[Any, ...]


@dataclass
class CatalogDocument:
    version: str
    source_language: str
    catalog_languages: tuple[str, ...]
    units: list[CatalogUnit]
    entries_count: int
    non_translatable_count: int
    unknown_field_counts: dict[str, int]
    states: dict[str, int]
    warnings: list[dict[str, Any]]
    scan: JsonScan
    counts: dict[str, Any] = field(default_factory=dict)

    def by_path(self) -> dict[str, CatalogUnit]:
        return {unit.structural_path: unit for unit in self.units}


def structural_path_for(key: str, variation_path: tuple[VariationPath, ...]) -> str:
    suffix = "".join(f"|{step.label()}" for step in variation_path)
    return f"{key}{suffix}"


def catalog_evidence(root: Any) -> dict[str, Any]:
    """Structural evidence that a JSON document is a String Catalog (not generic JSON)."""
    evidence: dict[str, Any] = {
        "is_catalog": False,
        "has_version": False,
        "has_source_language": False,
        "has_strings": False,
        "version": None,
        "strings_count": 0,
    }
    if not isinstance(root, dict):
        return evidence
    version = root.get("version")
    source_language = root.get("sourceLanguage")
    strings = root.get("strings")
    evidence["has_version"] = isinstance(version, str)
    evidence["has_source_language"] = isinstance(source_language, str) and bool(
        source_language.strip()
    )
    evidence["has_strings"] = isinstance(strings, dict)
    evidence["version"] = version if isinstance(version, str) else None
    evidence["strings_count"] = len(strings) if isinstance(strings, dict) else 0
    evidence["is_catalog"] = (
        evidence["has_version"]
        and evidence["has_source_language"]
        and evidence["has_strings"]
    )
    return evidence


def _flatten_localization(
    node: Any,
    path: tuple[Any, ...],
    *,
    filename: str,
    out: list[CatalogLeaf],
    variations: tuple[VariationPath, ...] = (),
    unknown: dict[str, int],
    line_of: Any,
    depth: int = 0,
) -> None:
    if depth > 8:
        raise _error(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
            f"String catalog '{filename}' nests variations deeper than supported.",
            filename=filename,
            reason="variation_depth_exceeded",
            path_label=_label(path),
            recovery_hint="A catalog varies by plural and/or device only; deeper nesting is not part of the format.",
        )
    if not isinstance(node, dict):
        raise _error(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
            (
                f"String catalog '{filename}' has a localization that is not a JSON object "
                f"({_label(path)})."
            ),
            filename=filename,
            reason="localization_not_object",
            path_label=_label(path),
            recovery_hint="Re-export the catalog from Xcode so every localization is an object.",
        )

    has_unit = "stringUnit" in node
    has_variations = "variations" in node
    if has_unit and has_variations:
        raise _error(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
            (
                f"String catalog '{filename}' declares both 'stringUnit' and 'variations' "
                f"in one localization ({_label(path)})."
            ),
            filename=filename,
            reason="string_unit_and_variations",
            path_label=_label(path),
            recovery_hint=(
                "A localization is either a single stringUnit or a variations object. Fix "
                "the catalog in Xcode; the filter refuses to guess which one wins."
            ),
        )

    if has_unit:
        unit = node["stringUnit"]
        if not isinstance(unit, dict):
            raise _error(
                DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                f"String catalog '{filename}' has a non-object 'stringUnit' ({_label(path)}).",
                filename=filename,
                reason="string_unit_not_object",
                path_label=_label(path),
                recovery_hint="Re-export the catalog from Xcode.",
            )
        value = unit.get("value")
        if not isinstance(value, str):
            raise _error(
                DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                (
                    f"String catalog '{filename}' has a 'stringUnit' without a string "
                    f"'value' ({_label(path)})."
                ),
                filename=filename,
                reason="string_unit_missing_value",
                path_label=_label(path),
                recovery_hint="Every stringUnit needs a string value. Fix the entry in Xcode.",
            )
        state = unit.get("state")
        if state is not None and not isinstance(state, str):
            raise _error(
                DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                f"String catalog '{filename}' has a non-string 'state' ({_label(path)}).",
                filename=filename,
                reason="state_not_string",
                path_label=_label(path),
                recovery_hint="Localization states are strings (new, translated, needs_review, stale).",
            )
        value_path = (*path, "stringUnit", "value")
        state_path = (*path, "stringUnit", "state") if "state" in unit else None
        out.append(
            CatalogLeaf(
                path=path,
                variation_path=variations,
                text=value,
                state=state if isinstance(state, str) else None,
                state_path=state_path,
                value_path=value_path,
                line_number=line_of(value_path),
            )
        )
        for extra in unit:
            if extra not in {"state", "value"}:
                unknown["string_unit_extra_field"] = (
                    unknown.get("string_unit_extra_field", 0) + 1
                )
        return

    if has_variations:
        variations_node = node["variations"]
        if not isinstance(variations_node, dict):
            raise _error(
                DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                f"String catalog '{filename}' has non-object 'variations' ({_label(path)}).",
                filename=filename,
                reason="variations_not_object",
                path_label=_label(path),
                recovery_hint="Re-export the catalog from Xcode.",
            )
        for kind, kind_node in variations_node.items():
            if kind not in VARIATION_KINDS:
                unknown["unknown_variation_kind"] = (
                    unknown.get("unknown_variation_kind", 0) + 1
                )
                continue
            if not isinstance(kind_node, dict):
                raise _error(
                    DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                    f"String catalog '{filename}' has non-object variation '{_label(path)}'.",
                    filename=filename,
                    reason="variation_not_object",
                    path_label=_label(path),
                    recovery_hint="Re-export the catalog from Xcode.",
                )
            allowed = PLURAL_CATEGORIES if kind == "plural" else DEVICE_VARIANTS
            for value_key, value_node in kind_node.items():
                if value_key not in allowed:
                    unknown[f"unknown_{kind}_variant"] = (
                        unknown.get(f"unknown_{kind}_variant", 0) + 1
                    )
                    continue
                _flatten_localization(
                    value_node,
                    (*path, "variations", kind, value_key),
                    filename=filename,
                    out=out,
                    variations=(*variations, VariationPath(kind=kind, value=value_key)),
                    unknown=unknown,
                    line_of=line_of,
                    depth=depth + 1,
                )
        return

    # A localization node with neither key is malformed for the observed schema.
    if not node:
        return
    raise _error(
        DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
        (
            f"String catalog '{filename}' has a localization with neither 'stringUnit' nor "
            f"'variations' ({_label(path)})."
        ),
        filename=filename,
        reason="localization_without_value",
        path_label=_label(path),
        recovery_hint=(
            "Re-export the catalog from Xcode. Unknown localization shapes are refused "
            "instead of being treated as an empty translation."
        ),
    )


def _normalize_language(tag: str) -> str:
    return tag.strip().replace("_", "-").lower()


def _match_language(declared: tuple[str, ...], requested: str | None) -> str | None:
    if not declared or requested is None:
        return None
    normalized = _normalize_language(requested)
    for tag in declared:
        if _normalize_language(tag) == normalized:
            return tag
    primary = normalized.split("-")[0]
    candidates = [
        tag for tag in declared if _normalize_language(tag).split("-")[0] == primary
    ]
    if len(candidates) == 1:
        return candidates[0]
    return None


def parse_catalog_document(
    text: str,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None,
    max_units: int,
    max_depth: int,
    max_nodes: int,
) -> CatalogDocument:
    """Parse and validate a ``.xcstrings`` catalog into span-annotated translation units."""
    scan = scan_json(text, filename, max_depth=max_depth, max_nodes=max_nodes)
    root = scan.root
    if not isinstance(root, dict):
        raise _error(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
            f"String catalog '{filename}' does not have a JSON object at the top level.",
            filename=filename,
            reason="root_not_object",
            recovery_hint="Upload a .xcstrings catalog produced by Xcode 15 or later.",
        )
    evidence = catalog_evidence(root)
    if not evidence["is_catalog"]:
        raise _error(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
            (
                f"File '{filename}' is JSON but not a string catalog: it needs "
                "'sourceLanguage', 'strings' and 'version' at the top level."
            ),
            filename=filename,
            reason="not_a_catalog",
            has_version=evidence["has_version"],
            has_source_language=evidence["has_source_language"],
            has_strings=evidence["has_strings"],
            recovery_hint=(
                "Upload the .xcstrings exported by Xcode. A generic JSON resource is "
                "imported by the JSON filter instead."
            ),
        )

    version = str(root.get("version"))
    if version not in SUPPORTED_CATALOG_VERSIONS:
        raise _error(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_VERSION,
            (
                f"String catalog '{filename}' declares format version '{version}', which "
                f"this workflow does not support (supported: {', '.join(SUPPORTED_CATALOG_VERSIONS)})."
            ),
            filename=filename,
            reason="unsupported_catalog_version",
            catalog_version=version,
            supported_versions=list(SUPPORTED_CATALOG_VERSIONS),
            recovery_hint=(
                "Re-export the catalog from a supported Xcode version, or open an issue "
                "with the catalog's declared version so support can be added with evidence."
            ),
        )

    source_language = str(root["sourceLanguage"])
    if not _LANGUAGE_TAG_RE.match(source_language):
        raise _error(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
            f"String catalog '{filename}' declares an invalid 'sourceLanguage' tag.",
            filename=filename,
            reason="invalid_source_language",
            recovery_hint="sourceLanguage is a BCP-47-style tag such as 'en' or 'pt-BR'.",
        )

    strings = root["strings"]
    assert isinstance(strings, dict)

    # Every declared language across the catalog (source language always included).
    declared: list[str] = [source_language]
    for entry in strings.values():
        if isinstance(entry, dict):
            localizations = entry.get("localizations")
            if isinstance(localizations, dict):
                for language in localizations:
                    if language not in declared:
                        declared.append(language)
    for language in declared:
        if not _LANGUAGE_TAG_RE.match(language):
            raise _error(
                DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                f"String catalog '{filename}' declares an invalid localization language tag.",
                filename=filename,
                reason="invalid_language_tag",
                language_index=declared.index(language),
                recovery_hint="Localization keys are BCP-47-style tags such as 'en', 'ar', 'fa-AF', 'ps'.",
            )

    declared_tuple = tuple(declared)
    matched_target = _match_language(declared_tuple, target_locale)
    requested_target: str | None = None
    ambiguous_target = False
    if target_locale and str(target_locale).strip():
        candidate = str(target_locale).strip().replace("_", "-")
        if matched_target is not None:
            requested_target = matched_target
        else:
            primary = _normalize_language(candidate).split("-")[0]
            near = [
                tag
                for tag in declared_tuple
                if _normalize_language(tag).split("-")[0] == primary
            ]
            if near:
                # Several declared variants share the primary subtag and none matches
                # exactly: refuse to guess which declaration the job means.
                ambiguous_target = True
            else:
                requested_target = candidate
    target_language = matched_target
    creation_target = requested_target
    source_language_declared = _match_language(
        tuple(declared), source_locale
    ) or _match_language(tuple(declared), source_language)
    # The catalog's own sourceLanguage wins: it defines which values are the source text.
    source_language = (
        _match_language(tuple(declared), source_language) or source_language
    )
    _ = source_language_declared

    def line_of(path: tuple[Any, ...]) -> int:
        span = scan.strings.get(path) or scan.keys.get(path)
        if span is None:
            return 0
        return text.count("\n", 0, span.open_quote) + 1

    units: list[CatalogUnit] = []
    warnings: list[dict[str, Any]] = []
    unknown: dict[str, int] = {}
    states: dict[str, int] = {}
    non_translatable = 0
    missing_target_keys: list[int] = []
    missing_target_paths: list[int] = []
    # Non-empty values that already exist in the *target* language. They are the catalog's own
    # shipped translations: the filter preserves them byte-for-byte and rewrites only their
    # ``value`` on export, but it never imports them as CAT translations (the import path is
    # source-locale driven for every format). The count is reported so an import never looks
    # like "the vendor sent nothing" when the catalog already carries target text.
    existing_target_values = 0

    for entry_index, (key, entry) in enumerate(strings.items()):
        key_path = ("strings", key)
        if not isinstance(entry, dict):
            raise _error(
                DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                (
                    f"String catalog '{filename}' has a non-object entry for one of its "
                    "strings."
                ),
                filename=filename,
                reason="entry_not_object",
                path_label=_label(key_path),
                recovery_hint="Every catalog key maps to an object with optional localizations.",
            )
        for field_name, field_value in entry.items():
            if field_name not in {
                "comment",
                "extractionState",
                "shouldTranslate",
                "localizations",
                "substitutions",
            }:
                unknown["entry_extra_field"] = unknown.get("entry_extra_field", 0) + 1
            if field_name == "comment" and not isinstance(field_value, str):
                raise _error(
                    DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                    f"String catalog '{filename}' has a non-string entry comment.",
                    filename=filename,
                    reason="comment_not_string",
                    path_label=_label(key_path),
                    recovery_hint="Catalog comments are strings. Fix the entry in Xcode.",
                )
            if field_name == "shouldTranslate" and not isinstance(field_value, bool):
                raise _error(
                    DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                    f"String catalog '{filename}' has a non-boolean 'shouldTranslate'.",
                    filename=filename,
                    reason="should_translate_not_boolean",
                    path_label=_label(key_path),
                    recovery_hint="shouldTranslate is true or false. Fix the entry in Xcode.",
                )
            if field_name == "extractionState":
                if not isinstance(field_value, str):
                    raise _error(
                        DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                        f"String catalog '{filename}' has a non-string 'extractionState'.",
                        filename=filename,
                        reason="extraction_state_not_string",
                        path_label=_label(key_path),
                        recovery_hint="extractionState is 'manual' or 'stale'.",
                    )
                if field_value not in EXTRACTION_STATES:
                    unknown["unknown_extraction_state"] = (
                        unknown.get("unknown_extraction_state", 0) + 1
                    )

        if entry.get("shouldTranslate") is False:
            non_translatable += 1
            continue

        localizations = entry.get("localizations", {})
        if localizations and not isinstance(localizations, dict):
            raise _error(
                DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
                f"String catalog '{filename}' has non-object 'localizations'.",
                filename=filename,
                reason="localizations_not_object",
                path_label=_label(key_path),
                recovery_hint="Re-export the catalog from Xcode.",
            )

        source_node = (
            localizations.get(source_language)
            if isinstance(localizations, dict)
            else None
        )
        target_node = (
            localizations.get(target_language)
            if isinstance(localizations, dict) and target_language
            else None
        )

        source_leaves: list[CatalogLeaf] = []
        if source_node is not None:
            _flatten_localization(
                source_node,
                (*key_path, "localizations", source_language),
                filename=filename,
                out=source_leaves,
                unknown=unknown,
                line_of=line_of,
            )
        if not source_leaves:
            # Xcode's "key is the source text" spelling: no source-language localization.
            source_leaves = [
                CatalogLeaf(
                    path=key_path,
                    variation_path=(),
                    text=key,
                    state=None,
                    state_path=None,
                    value_path=key_path,
                    line_number=line_of(key_path),
                )
            ]

        target_leaves: list[CatalogLeaf] = []
        if target_node is not None:
            _flatten_localization(
                target_node,
                (*key_path, "localizations", target_language or ""),
                filename=filename,
                out=target_leaves,
                unknown=unknown,
                line_of=line_of,
            )

        for leaf in source_leaves + target_leaves:
            if leaf.state:
                states[leaf.state] = states.get(leaf.state, 0) + 1

        if target_leaves:
            source_by_path = {leaf.variation_path: leaf for leaf in source_leaves}
            source_other = next(
                (
                    leaf
                    for leaf in source_leaves
                    if leaf.variation_path
                    and leaf.variation_path[-1].kind == "plural"
                    and leaf.variation_path[-1].value == "other"
                ),
                None,
            )
            for target_leaf in target_leaves:
                if target_leaf.text.strip():
                    existing_target_values += 1
                source_leaf = (
                    source_by_path.get(target_leaf.variation_path)
                    or source_other
                    or (source_leaves[0] if len(source_leaves) == 1 else None)
                )
                if source_leaf is None:
                    missing_target_paths.append(entry_index)
                    continue
                units.append(
                    CatalogUnit(
                        key=key,
                        language=source_language,
                        variation_path=source_leaf.variation_path,
                        text=source_leaf.text,
                        structural_path=structural_path_for(
                            key, target_leaf.variation_path
                        ),
                        value_path=target_leaf.value_path,
                        state=target_leaf.state,
                        target_language=target_language,
                        target_variation_path=target_leaf.variation_path,
                        creatable=False,
                        is_source=False,
                        key_path=key_path,
                    )
                )
        elif creation_target is None:
            for source_leaf in source_leaves:
                units.append(
                    CatalogUnit(
                        key=key,
                        language=source_language,
                        variation_path=source_leaf.variation_path,
                        text=source_leaf.text,
                        structural_path=structural_path_for(
                            key, source_leaf.variation_path
                        ),
                        value_path=source_leaf.value_path,
                        state=source_leaf.state,
                        target_language=None,
                        target_variation_path=None,
                        creatable=False,
                        is_source=True,
                        key_path=key_path,
                    )
                )
        else:
            # The catalog declares no localization for the target language on this key.
            if len(source_leaves) == 1 and not source_leaves[0].variation_path:
                units.append(
                    CatalogUnit(
                        key=key,
                        language=source_language,
                        variation_path=(),
                        text=source_leaves[0].text,
                        structural_path=structural_path_for(key, ()),
                        value_path=None,
                        state=None,
                        target_language=creation_target,
                        target_variation_path=(),
                        creatable=True,
                        is_source=False,
                        key_path=key_path,
                    )
                )
            else:
                missing_target_keys.append(entry_index)

        if len(units) > max_units:
            raise _error(
                DiagnosticErrorCode.APPLE_LIMIT_EXCEEDED,
                (
                    f"String catalog '{filename}' declares more than {max_units} "
                    "translatable units, which exceeds the configured limit."
                ),
                filename=filename,
                reason="unit_limit_exceeded",
                recovery_hint="Split the catalog into smaller catalogs and upload them separately.",
            )

    if not units and (missing_target_keys or missing_target_paths):
        # Every translatable entry varies by plural/device and the catalog declares no
        # matching localization for the target language, so there is no unit that could be
        # translated without mirroring variation structure this filter refuses to invent.
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_XCSTRINGS_TARGET_LANGUAGE_MISSING,
            (
                f"String catalog '{filename}' declares no localization for the requested "
                "target language on any translatable entry, and every remaining entry varies "
                "by plural or device, so no unit can be imported without inventing variation "
                "structure."
            ),
            stage=ProcessingStage.SEGMENT_EXTRACT,
            http_status=422,
            recovery_hint=(
                "Add the target language in Xcode (with the same plural/device variations as "
                "the source language), re-export the catalog and upload it again. The filter "
                "never fabricates a language declaration, a variation category or a state."
            ),
            diagnostics={
                "filename": filename,
                "reason": "target_language_not_declared",
                "declared_languages": list(declared),
                "entries_without_target": len(missing_target_keys)
                + len(missing_target_paths),
                "catalog_version": version,
            },
        )
    if ambiguous_target:
        warnings.append(
            {
                "code": "apple.xcstrings_target_language_ambiguous",
                "part_name": filename,
                "message": (
                    "The requested target language matches more than one declared catalog "
                    "language. No localization is created or rewritten; declare the exact "
                    "language tag in the catalog and in the project and export again."
                ),
            }
        )
    if missing_target_keys:
        warnings.append(
            {
                "code": "apple.xcstrings_target_language_not_declared",
                "part_name": filename,
                "message": (
                    f"{len(missing_target_keys)} catalog entr(ies) declare plural/device "
                    f"variations but no '{target_language}' localization. Those entries are "
                    "NOT translatable until the target language is added in Xcode with the "
                    "same variations; the filter never fabricates variation structure."
                ),
            }
        )
    if not units and missing_target_keys:
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_XCSTRINGS_TARGET_LANGUAGE_MISSING,
            (
                f"String catalog '{filename}' declares no localization for "
                f"'{creation_target or target_locale}' on any translatable entry, and every "
                "remaining entry varies by plural/device, so no unit can be imported without "
                "inventing variation structure."
            ),
            stage=ProcessingStage.SEGMENT_EXTRACT,
            http_status=422,
            recovery_hint=(
                "Add the target language in Xcode (with the same plural/device variations as "
                "the source language) and upload the catalog again. The filter never "
                "fabricates a language declaration, a variation category or a state."
            ),
            diagnostics={
                "filename": filename,
                "reason": "target_language_not_declared",
                "declared_languages": list(declared),
                "entries_without_target": len(missing_target_keys),
                "catalog_version": version,
            },
        )
    if missing_target_paths:
        warnings.append(
            {
                "code": "apple.xcstrings_variation_without_source",
                "part_name": filename,
                "message": (
                    f"{len(missing_target_paths)} target variation(s) have no corresponding "
                    "source form. They are skipped instead of being translated from a "
                    "guessed source string."
                ),
            }
        )
    if unknown:
        warnings.append(
            {
                "code": "apple.xcstrings_unknown_fields_preserved",
                "part_name": filename,
                "message": (
                    "The catalog declares fields this workflow does not interpret "
                    f"({', '.join(f'{name}×{count}' for name, count in sorted(unknown.items()))}). "
                    "They are preserved byte-for-byte and never rewritten."
                ),
            }
        )
    unknown_states = sorted(state for state in states if state not in DOCUMENTED_STATES)
    if unknown_states:
        warnings.append(
            {
                "code": "apple.xcstrings_unknown_state_preserved",
                "part_name": filename,
                "message": (
                    f"{len(unknown_states)} localization state(s) are outside the documented "
                    "set (new, translated, needs_review, stale). They are preserved verbatim; "
                    "the workflow never changes an existing state."
                ),
            }
        )
    if non_translatable:
        warnings.append(
            {
                "code": "apple.xcstrings_should_translate_false",
                "part_name": filename,
                "message": (
                    f"{non_translatable} entr(ies) declare shouldTranslate=false; their "
                    "values are preserved untouched and are not translatable."
                ),
            }
        )

    return CatalogDocument(
        version=version,
        source_language=source_language,
        catalog_languages=tuple(declared),
        units=units,
        entries_count=len(strings),
        non_translatable_count=non_translatable,
        unknown_field_counts=unknown,
        states=states,
        warnings=warnings,
        scan=scan,
        counts={
            "entries": len(strings),
            "units": len(units),
            "languages": len(declared),
            "non_translatable_entries": non_translatable,
            "existing_target_values": existing_target_values,
            "nodes": scan.node_count,
        },
    )


__all__ = [
    "DEVICE_VARIANTS",
    "DOCUMENTED_STATES",
    "EXTRACTION_STATES",
    "PLURAL_CATEGORIES",
    "SUPPORTED_CATALOG_VERSIONS",
    "VARIATION_KINDS",
    "CatalogDocument",
    "CatalogLeaf",
    "CatalogUnit",
    "JsonObjectSpan",
    "JsonScan",
    "JsonStringSpan",
    "VariationPath",
    "catalog_evidence",
    "parse_catalog_document",
    "scan_json",
    "structural_path_for",
]
