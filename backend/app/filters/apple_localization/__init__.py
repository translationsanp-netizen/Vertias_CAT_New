"""Apple localization specialist filter (``.strings``, ``.stringsdict``, ``.xcstrings``).

Three Apple platforms formats, three genuinely different grammars — **not** the generic
JSON/XML filters with a new label:

* ``.strings`` — Apple's OpenStep string table (``"key" = "value";`` with comments and
  backslash/``\\U`` escapes);
* ``.stringsdict`` — the XML property list for ``NSStringPluralRuleType`` variables, where
  every plural category is an independent translation unit;
* ``.xcstrings`` — the Xcode 15+ String Catalog JSON, where every localization, plural
  category and device variation keeps its identity, state and unknown fields.

Public surface:

- :func:`apple_structural_evidence` / :func:`validate_apple_document` — the structural gates
  used by the detector (never extension-only);
- :func:`parse_apple_localization_document` — import into canonical CAT nodes/segments;
- :func:`reconstruct_apple_localization_document` — span-surgical export with post-export
  verification.

See ``docs/apple-localization-workflow.md`` for the grammar, the placeholder divergence
table (Foundation vs Java ``Formatter`` vs .NET vs ICU) and the honest limitation list.
"""

from app.filters.apple_localization.document import (
    APPLE_CANONICAL_EXTENSIONS,
    APPLE_FILTER_IDS,
    APPLE_FORMATS,
    APPLE_MEDIA_TYPES,
    APPLE_STRINGS,
    APPLE_STRINGSDICT,
    APPLE_XCSTRINGS,
    AppleDocument,
    apple_json_catalog_evidence,
    apple_stringsdict_evidence,
    load_apple_document,
    validate_apple_document,
)
from app.filters.apple_localization.exporter import (
    reconstruct_apple_localization_document,
)
from app.filters.apple_localization.parser import parse_apple_localization_document
from app.filters.apple_localization.placeholders import (
    FOUNDATION_CONVERSIONS,
    LENGTH_MODIFIERS,
    AppleToken,
    TokenScan,
    scan_foundation_tokens,
    verify_translation_tokens,
)
from app.filters.apple_localization.strings_syntax import (
    encode_strings_value,
    parse_strings_document,
)
from app.filters.apple_localization.stringsdict_syntax import (
    PLURAL_CATEGORIES,
    PLURAL_RULE_SPEC_TYPE,
    parse_stringsdict_document,
)
from app.filters.apple_localization.xcstrings_syntax import (
    DEVICE_VARIANTS,
    DOCUMENTED_STATES,
    SUPPORTED_CATALOG_VERSIONS,
    catalog_evidence,
    parse_catalog_document,
)


def apple_structural_evidence(raw: bytes, filename: str) -> dict[str, object]:
    """Cheap, allocation-light structural probe used before the full validation gate."""
    head = raw[:4096]
    is_json = head.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"{")
    return {
        "filename_suffix_dialect_hint": filename.rsplit(".", 1)[-1].lower(),
        "looks_json": is_json,
        "looks_catalog": apple_json_catalog_evidence(raw).get("is_catalog", False),
        "looks_stringsdict": apple_stringsdict_evidence(raw),
    }


__all__ = [
    "APPLE_CANONICAL_EXTENSIONS",
    "APPLE_FILTER_IDS",
    "APPLE_FORMATS",
    "APPLE_MEDIA_TYPES",
    "APPLE_STRINGS",
    "APPLE_STRINGSDICT",
    "APPLE_XCSTRINGS",
    "DEVICE_VARIANTS",
    "DOCUMENTED_STATES",
    "FOUNDATION_CONVERSIONS",
    "LENGTH_MODIFIERS",
    "PLURAL_CATEGORIES",
    "PLURAL_RULE_SPEC_TYPE",
    "SUPPORTED_CATALOG_VERSIONS",
    "AppleDocument",
    "AppleToken",
    "TokenScan",
    "apple_json_catalog_evidence",
    "apple_stringsdict_evidence",
    "apple_structural_evidence",
    "catalog_evidence",
    "encode_strings_value",
    "load_apple_document",
    "parse_apple_localization_document",
    "parse_catalog_document",
    "parse_strings_document",
    "parse_stringsdict_document",
    "reconstruct_apple_localization_document",
    "scan_foundation_tokens",
    "validate_apple_document",
    "verify_translation_tokens",
]
