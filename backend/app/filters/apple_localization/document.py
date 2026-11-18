"""Format dispatch, structural evidence and hardened loading for Apple localization files.

Three formats, three grammars, one entry point. The detection rule everywhere is
**structure first, extension second**: an extension only proposes a candidate dialect, and
the dialect's own parser decides whether the file really is that dialect. That is why a
``.strings`` file that is really an XML plist, a ``.stringsdict`` that is not a property
list, or a ``.json`` file that happens to be a String Catalog each get a specific, honest
outcome instead of being routed through a generic JSON/XML filter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.apple_localization.loading import AppleTextFile, decode_apple_text
from app.filters.apple_localization.strings_syntax import (
    StringsDocument,
    parse_strings_document,
    strings_evidence,
)
from app.filters.apple_localization.stringsdict_syntax import (
    StringsDictDocument,
    parse_stringsdict_document,
)
from app.filters.apple_localization.xcstrings_syntax import (
    SUPPORTED_CATALOG_VERSIONS,
    CatalogDocument,
    catalog_evidence,
    parse_catalog_document,
    scan_json,
)

APPLE_STRINGS = "apple_strings"
APPLE_STRINGSDICT = "apple_stringsdict"
APPLE_XCSTRINGS = "xcstrings"
APPLE_FORMATS: tuple[str, ...] = (APPLE_STRINGS, APPLE_STRINGSDICT, APPLE_XCSTRINGS)

APPLE_MEDIA_TYPES: dict[str, str] = {
    APPLE_STRINGS: "text/x-apple-strings; charset=utf-8",
    APPLE_STRINGSDICT: "application/x-apple-plist+xml; charset=utf-8",
    APPLE_XCSTRINGS: "application/x-xcode-string-catalog+json; charset=utf-8",
}

APPLE_CANONICAL_EXTENSIONS: dict[str, str] = {
    APPLE_STRINGS: ".strings",
    APPLE_STRINGSDICT: ".stringsdict",
    APPLE_XCSTRINGS: ".xcstrings",
}

APPLE_FILTER_IDS: dict[str, str] = {
    APPLE_STRINGS: "apple-strings-v1",
    APPLE_STRINGSDICT: "apple-stringsdict-v1",
    APPLE_XCSTRINGS: "apple-xcstrings-v1",
}

APPLE_TABLE_NAMES: dict[str, str] = {
    APPLE_STRINGS: "Apple .strings string table",
    APPLE_STRINGSDICT: "Apple .stringsdict plural-rule property list",
    APPLE_XCSTRINGS: "Xcode String Catalog (.xcstrings)",
}


@dataclass
class AppleDocument:
    fmt: str
    text_file: AppleTextFile
    strings: StringsDocument | None = None
    stringsdict: StringsDictDocument | None = None
    catalog: CatalogDocument | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)

    @property
    def media_type(self) -> str:
        return APPLE_MEDIA_TYPES[self.fmt]

    @property
    def canonical_extension(self) -> str:
        return APPLE_CANONICAL_EXTENSIONS[self.fmt]


_BINARY_PLIST_MAGIC = b"bplist00"


def _refuse_binary_plist(raw: bytes, filename: str, fmt: str) -> None:
    """Refuse a binary property list before decoding: its bytes are not localization text.

    A binary plist would decode to NUL-interleaved garbage (or fail the UTF-8 gate with a
    misleading diagnostic), and this workflow's byte-preserving export cannot promise to
    preserve a format it does not read.
    """
    if not raw.startswith(_BINARY_PLIST_MAGIC):
        return
    code = (
        DiagnosticErrorCode.APPLE_STRINGSDICT_UNSUPPORTED_STRUCTURE
        if fmt == APPLE_STRINGSDICT
        else DiagnosticErrorCode.APPLE_STRINGS_UNSUPPORTED_STRUCTURE
    )
    raise CatDomainError(
        code,
        f"Apple resource '{filename}' is a binary property list, which this workflow does not read.",
        stage=ProcessingStage.FORMAT_DETECT,
        http_status=400,
        recovery_hint=(
            "Convert it to the XML/text form first (`plutil -convert xml1` for a .stringsdict, "
            "`plutil -convert strings` for a .strings file) and upload the converted file."
        ),
        diagnostics={"filename": filename, "reason": "binary_plist_strings"},
    )


def _max_bytes(settings: Settings) -> int:
    return int(getattr(settings, "max_single_xml_bytes", 25 * 1024 * 1024))


def load_apple_document(
    raw: bytes,
    filename: str,
    *,
    fmt: str,
    settings: Settings,
    source_locale: str | None = None,
    target_locale: str | None = None,
    text_file: AppleTextFile | None = None,
) -> AppleDocument:
    """Decode and validate an Apple resource into its dialect document."""
    if fmt not in APPLE_FORMATS:
        raise CatDomainError(
            DiagnosticErrorCode.UNSUPPORTED_FORMAT_V1,
            f"'{fmt}' is not an Apple localization format.",
            stage=ProcessingStage.FORMAT_DETECT,
            diagnostics={"filename": filename, "format": fmt},
        )

    if fmt == APPLE_XCSTRINGS:
        text_file = text_file or decode_apple_text(
            raw, filename, max_bytes=_max_bytes(settings), allowed=("utf-8",)
        )
        catalog = parse_catalog_document(
            text_file.text,
            filename,
            source_locale=source_locale or "",
            target_locale=target_locale,
            max_units=settings.max_apple_units,
            max_depth=settings.max_apple_structure_depth,
            max_nodes=settings.max_apple_structure_nodes,
        )
        return AppleDocument(
            fmt=fmt,
            text_file=text_file,
            catalog=catalog,
            warnings=list(catalog.warnings),
            counts=dict(catalog.counts),
        )

    _refuse_binary_plist(raw, filename, fmt)
    text_file = text_file or decode_apple_text(
        raw, filename, max_bytes=_max_bytes(settings)
    )
    if fmt == APPLE_STRINGS:
        strings = parse_strings_document(
            text_file.text, filename, max_units=settings.max_apple_units
        )
        return AppleDocument(
            fmt=fmt,
            text_file=text_file,
            strings=strings,
            warnings=list(strings.warnings),
            counts={
                "entries": len(strings.entries),
                "comments": strings.comments_count,
            },
        )

    stringsdict = parse_stringsdict_document(
        text_file.text,
        filename,
        max_units=settings.max_apple_units,
        max_depth=settings.max_apple_structure_depth,
        max_bytes=_max_bytes(settings),
    )
    return AppleDocument(
        fmt=fmt,
        text_file=text_file,
        stringsdict=stringsdict,
        warnings=list(stringsdict.warnings),
        counts=dict(stringsdict.counts),
    )


def validate_apple_document(
    raw: bytes,
    filename: str,
    *,
    fmt: str,
    settings: Settings,
) -> dict[str, Any]:
    """Structural gate used by the detector, before any CAT work is attempted."""
    _refuse_binary_plist(raw, filename, fmt)
    if fmt == APPLE_STRINGS:
        text_file = decode_apple_text(raw, filename, max_bytes=_max_bytes(settings))
        # Parsing immediately means an XML-plist `.strings` file gets the actionable
        # "convert with plutil" diagnostic instead of a generic dialect mismatch.
        doc = parse_strings_document(
            text_file.text, filename, max_units=settings.max_apple_units
        )
        return {
            "dialect": APPLE_STRINGS,
            "entries": len(doc.entries),
            "comments": doc.comments_count,
            "codec": text_file.codec,
            "had_bom": text_file.had_bom,
        }

    if fmt == APPLE_STRINGSDICT:
        text_file = decode_apple_text(raw, filename, max_bytes=_max_bytes(settings))
        doc = parse_stringsdict_document(
            text_file.text,
            filename,
            max_units=settings.max_apple_units,
            max_depth=settings.max_apple_structure_depth,
            max_bytes=_max_bytes(settings),
        )
        return {
            "dialect": APPLE_STRINGSDICT,
            "entries": len(doc.entries),
            "units": len(doc.units),
            "codec": text_file.codec,
            "had_bom": text_file.had_bom,
        }

    text_file = decode_apple_text(
        raw, filename, max_bytes=_max_bytes(settings), allowed=("utf-8",)
    )
    scan = scan_json(
        text_file.text,
        filename,
        max_depth=settings.max_apple_structure_depth,
        max_nodes=settings.max_apple_structure_nodes,
    )
    evidence = catalog_evidence(scan.root)
    if not evidence["is_catalog"]:
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_STRUCTURE,
            (
                f"File '{filename}' has the .xcstrings extension but is not a String "
                "Catalog: 'sourceLanguage', 'strings' and 'version' are required at the "
                "top level."
            ),
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=400,
            recovery_hint=(
                "Upload the .xcstrings file exported by Xcode, or rename the file if it is "
                "really a generic JSON resource."
            ),
            diagnostics={
                "filename": filename,
                "reason": "not_a_catalog",
                "has_version": evidence["has_version"],
                "has_source_language": evidence["has_source_language"],
                "has_strings": evidence["has_strings"],
            },
        )
    version = str(evidence["version"])
    if version not in SUPPORTED_CATALOG_VERSIONS:
        raise CatDomainError(
            DiagnosticErrorCode.APPLE_XCSTRINGS_UNSUPPORTED_VERSION,
            (
                f"String catalog '{filename}' declares format version '{version}', which "
                f"this workflow does not support (supported: {', '.join(SUPPORTED_CATALOG_VERSIONS)})."
            ),
            stage=ProcessingStage.FORMAT_DETECT,
            http_status=400,
            recovery_hint=(
                "Re-export the catalog from a supported Xcode version. Unknown catalog "
                "versions are refused rather than guessed."
            ),
            diagnostics={
                "filename": filename,
                "reason": "unsupported_catalog_version",
                "catalog_version": version,
                "supported_versions": list(SUPPORTED_CATALOG_VERSIONS),
            },
        )
    return {
        "dialect": APPLE_XCSTRINGS,
        "catalog_version": version,
        "source_language": scan.root["sourceLanguage"],
        "entries": evidence["strings_count"],
        "codec": text_file.codec,
        "had_bom": text_file.had_bom,
    }


def apple_json_catalog_evidence(raw: bytes) -> dict[str, Any]:
    """Structural sniff for a String Catalog uploaded with a generic ``.json`` extension."""
    # The probe must cover the whole document: Xcode writes the top-level keys in
    # `strings, sourceLanguage, version` order, so `version` routinely sits far past any
    # fixed-size prefix in a real catalog. The three markers are only a *candidate* signal;
    # `validate_apple_document` then parses the document structurally before claiming it.
    if (
        b'"sourceLanguage"' not in raw
        or b'"strings"' not in raw
        or b'"version"' not in raw
    ):
        return {"is_catalog": False}
    return {"is_catalog": True, "reason": "catalog_top_level_keys"}


def apple_stringsdict_evidence(raw: bytes) -> bool:
    """Structural sniff for a stringsdict uploaded with a generic ``.xml`` extension."""
    return b"NSStringLocalizedFormatKey" in raw and (
        raw.lstrip().startswith((b"<?xml", b"<!--", b"<plist")) or b"<plist" in raw
    )


def apple_strings_structural_probe(text: str) -> dict[str, Any]:
    """Evidence record for a ``.strings`` file (used by the detector's error typing)."""
    return strings_evidence(text)


__all__ = [
    "APPLE_CANONICAL_EXTENSIONS",
    "APPLE_FILTER_IDS",
    "APPLE_FORMATS",
    "APPLE_MEDIA_TYPES",
    "APPLE_STRINGS",
    "APPLE_STRINGSDICT",
    "APPLE_TABLE_NAMES",
    "APPLE_XCSTRINGS",
    "AppleDocument",
    "apple_json_catalog_evidence",
    "apple_strings_structural_probe",
    "apple_stringsdict_evidence",
    "load_apple_document",
    "validate_apple_document",
]
