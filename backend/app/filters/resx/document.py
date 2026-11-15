"""Hardened .NET RESX document model helpers (Report §11.5, §1044, §2599).

RESX is XML (``.resx`` resource files produced by ``resgen``/MSBuild). This module owns
everything that is XML-shaped and *not* CAT-specific:

- hardened parsing through the platform's existing `safe_xml_fromstring` boundary
  (DTD/entity/XXE rejection, no network, size and depth caps, no arbitrary type
  deserialization — resource payloads are **never** interpreted, deserialized or executed);
- root-shape validation (``<root>`` with the resx header block);
- the resource inventory: which ``<data>`` elements are plain translatable strings and
  which are typed/serialized/binary/file-reference payloads that must be preserved
  untouched;
- byte-exact preservation of the XML declaration and body serialization.

Identity is the resource ``name`` attribute (the .NET resource key). It is required to be
present, unique, and bounded in length; the CAT layer turns it into a stable
``structural_path``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.archive_guard import UTF16_BOMS, safe_xml_fromstring

RESX_STAGE = ProcessingStage.INTERCHANGE_PARSE

# Longest accepted resource name. .NET resource names are identifiers/paths in practice;
# an unbounded name would make `document_nodes.structural_path` (VARCHAR 512) unsafe.
MAX_RESOURCE_NAME_CHARS = 400

XML_DECLARATION_RE = re.compile(rb"^\s*<\?xml[^>]*\?>[ \t]*\r?\n?")
_DECLARED_ENCODING_RE = re.compile(rb"""encoding\s*=\s*["']([A-Za-z0-9._\-]+)["']""")
_ACCEPTED_ENCODINGS = {"utf-8", "utf8", "us-ascii", "ascii"}

# .NET type names that are still plain text and therefore translatable. `System.String` is
# frequently written explicitly by resource generators; an assembly-qualified form
# (`System.String, mscorlib, Version=4.0.0.0, Culture=neutral, PublicKeyToken=…`) is equally
# a plain string. Arrays/generics (`System.String[]`, `List<System.String>`) are deliberately
# NOT accepted: their serialized payload is not a single translatable string.
_TEXTUAL_STRING_TYPE_NAMES = {"system.string", "string"}


def _normalize_type_name(raw_type: str) -> str:
    """Reduce a .NET type declaration to its assembly-qualified *type* part.

    Splits off the assembly name/Version/Culture/PublicKeyToken qualifiers, which are
    comma-separated. Assembly names never contain brackets, so the split honors nested
    generic/array brackets (e.g. ``List`1[[System.String, mscorlib]], mscorlib``).
    """
    out: list[str] = []
    depth = 0
    for ch in raw_type:
        if ch in "[(":
            depth += 1
        elif ch in "])":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            break
        out.append(ch)
    return "".join(out).strip()


def _is_textual_string_type(raw_type: str) -> bool:
    """True when a `type=` declaration denotes a plain (text) .NET string resource."""
    stripped = raw_type.strip()
    if not stripped:
        return False
    # Serialized arrays / generic collections of strings are not single translatable values.
    if "[" in stripped or "<" in stripped or stripped.endswith("&") or "*" in stripped:
        return False
    return _normalize_type_name(stripped).lower() in _TEXTUAL_STRING_TYPE_NAMES


def localname(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def resx_error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    filename: str,
    reason: str,
    recovery_hint: str | None = None,
    **diagnostics: Any,
) -> CatDomainError:
    return CatDomainError(
        code,
        message,
        stage=RESX_STAGE,
        http_status=400,
        recovery_hint=recovery_hint,
        diagnostics={"filename": filename, "reason": reason, **diagnostics},
    )


@dataclass
class ResxResource:
    """One ``<data>`` element of a RESX document."""

    index: int
    element: etree._Element
    name: str
    value_element: etree._Element | None
    comment_element: etree._Element | None
    typed: bool
    typed_reason: str
    translatable: bool
    xml_space: str | None

    @property
    def value_text(self) -> str:
        return "" if self.value_element is None or self.value_element.text is None else str(
            self.value_element.text
        )

    @property
    def comment_text(self) -> str:
        return "" if self.comment_element is None else "".join(
            self.comment_element.itertext()
        )


@dataclass
class ResxDocument:
    root: etree._Element
    resources: list[ResxResource]
    declaration: bytes
    had_crlf: bool
    trailing_newline: bool
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def translatable(self) -> list[ResxResource]:
        return [r for r in self.resources if r.translatable]


def split_declaration(raw: bytes) -> tuple[bytes, bool, bool]:
    """Return (xml declaration bytes, had_crlf, trailing_newline) for a RESX payload."""
    had_crlf = b"\r\n" in raw
    trailing_newline = raw.endswith(b"\n")
    match = XML_DECLARATION_RE.match(raw)
    return (match.group(0) if match else b""), had_crlf, trailing_newline


def _resource_is_typed(
    data_el: etree._Element, value_el: etree._Element | None
) -> tuple[bool, str]:
    """Classify a `<data>` element as a translatable string vs. an opaque typed resource.

    A `type=` attribute alone does not make a resource non-textual: `type="System.String"`
    (including assembly-qualified declarations) is still a plain string value and must be
    translatable. Everything else with an explicit type/mimetype (numbers, dates, `Point`,
    `ResXFileRef`, `byte[]`, serialized objects, …) stays a preserved, non-translatable
    resource.
    """
    if value_el is None:
        return True, "no_value_element"
    if len(value_el):
        return True, "serialized_child_elements"

    mimetype = data_el.get("mimetype")
    if mimetype is not None and str(mimetype).strip():
        return True, "data_mimetype_attribute"

    raw_type = data_el.get("type")
    if raw_type is not None and str(raw_type).strip():
        if _is_textual_string_type(str(raw_type)):
            return False, "String"
        return True, "data_type_attribute"
    return False, ""


def check_resx_encoding(raw: bytes, filename: str) -> str:
    """Reject non-UTF-8 RESX payloads explicitly (`RESX_UNSUPPORTED_ENCODING`).

    .NET tooling writes UTF-8 `.resx` files; UTF-16 variants and code-page declarations
    are rejected up front (fail closed) instead of being silently re-encoded, because a
    lossy transcode could corrupt resource text.
    """
    if raw.startswith(UTF16_BOMS):
        raise resx_error(
            DiagnosticErrorCode.RESX_UNSUPPORTED_ENCODING,
            (
                f"RESX file '{filename}' is UTF-16 encoded. Only UTF-8 .resx files are "
                "supported, and the file is not transcoded automatically."
            ),
            filename=filename,
            reason="utf16_encoding",
            recovery_hint="Re-save the .resx as UTF-8 (Visual Studio: File > Advanced Save Options).",
        )
    match = _DECLARED_ENCODING_RE.search(raw[:200])
    if match is not None:
        declared = match.group(1).decode("ascii", errors="replace").lower()
        if declared not in _ACCEPTED_ENCODINGS:
            raise resx_error(
                DiagnosticErrorCode.RESX_UNSUPPORTED_ENCODING,
                (
                    f"RESX file '{filename}' declares XML encoding '{declared}'. Only UTF-8 "
                    ".resx files are supported."
                ),
                filename=filename,
                reason="non_utf8_declared_encoding",
                declared_encoding=declared,
                recovery_hint="Re-save the .resx with UTF-8 encoding before uploading.",
            )
        return declared
    return "utf-8"


def load_resx_document(
    raw: bytes,
    filename: str,
    *,
    max_bytes: int,
    max_depth: int,
    max_resources: int,
) -> ResxDocument:
    """Parse and inventory a RESX document (fail closed on unsafe/ambiguous structure)."""
    check_resx_encoding(raw, filename)
    declaration, had_crlf, trailing_newline = split_declaration(raw)
    try:
        root = safe_xml_fromstring(raw, filename, max_bytes=max_bytes, max_depth=max_depth)
    except CatDomainError as exc:
        # Keep the platform security codes (DTD/entity/depth/size) intact; only generic
        # XML syntax failures become the RESX-specific diagnostic.
        if "excessive depth" in str(exc.message).lower():
            # libxml2 enforces its own nesting ceiling before the depth walk can run;
            # report the security limit accurately instead of a syntax error.
            raise CatDomainError(
                DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
                f"RESX file '{filename}' exceeds the maximum XML element nesting depth.",
                stage=RESX_STAGE,
                diagnostics={"filename": filename, "reason": "xml_depth_exceeded"},
            ) from exc
        declared_dtd = b"<!ENTITY" in raw.upper() or b"<!DOCTYPE" in raw.upper()
        is_syntax_only = exc.code == DiagnosticErrorCode.XML_MALFORMED or (
            exc.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED and not declared_dtd
        )
        if is_syntax_only:
            raise resx_error(
                DiagnosticErrorCode.RESX_MALFORMED,
                f"RESX file '{filename}' is not well-formed XML: {exc.message}",
                filename=filename,
                reason="malformed_xml",
                recovery_hint="Repair the XML (unclosed tag, stray '&', or mismatched quotes).",
            ) from exc
        raise

    if localname(root.tag) != "root":
        raise resx_error(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            (
                f"Uploaded '{filename}' has a RESX extension but its root element is "
                f"'{localname(root.tag) or '(none)'}', not 'root'."
            ),
            filename=filename,
            reason="root_not_resx",
            root_element=localname(root.tag),
            recovery_hint="Export a genuine .NET RESX resource file (root element <root>).",
        )

    resources: list[ResxResource] = []
    seen_names: dict[str, int] = {}
    counts = {
        "data_elements": 0,
        "string_resources": 0,
        "typed_resources": 0,
        "explicit_string_typed_resources": 0,
        "resources_with_comments": 0,
        "resheaders": 0,
        "other_elements": 0,
    }

    for child in root:
        name = localname(child.tag)
        if name == "resheader":
            counts["resheaders"] += 1
            continue
        if name != "data":
            counts["other_elements"] += 1
            continue

        counts["data_elements"] += 1
        index = len(resources)
        resource_name = child.get("name")
        if resource_name is None or str(resource_name).strip() == "":
            raise resx_error(
                DiagnosticErrorCode.RESX_UNSUPPORTED_STRUCTURE,
                (
                    f"RESX resource #{index + 1} in '{filename}' has no 'name' attribute; "
                    "resource identity would be ambiguous."
                ),
                filename=filename,
                reason="missing_resource_name",
                resource_index=index + 1,
            )
        resource_name = str(resource_name)
        if len(resource_name) > MAX_RESOURCE_NAME_CHARS:
            raise resx_error(
                DiagnosticErrorCode.RESX_LIMIT_EXCEEDED,
                (
                    f"RESX resource name in '{filename}' is {len(resource_name)} characters, "
                    f"exceeding the maximum of {MAX_RESOURCE_NAME_CHARS}."
                ),
                filename=filename,
                reason="resource_name_too_long",
                max_resource_name_chars=MAX_RESOURCE_NAME_CHARS,
            )
        if resource_name in seen_names:
            raise resx_error(
                DiagnosticErrorCode.RESX_DUPLICATE_KEY,
                (
                    f"Duplicate RESX resource name '{resource_name}' in '{filename}' "
                    f"(resources #{seen_names[resource_name] + 1} and #{index + 1}); "
                    "duplicate keys risk silently losing translations."
                ),
                filename=filename,
                reason="duplicate_resource_name",
                resource_name=resource_name,
                first_resource=seen_names[resource_name] + 1,
                second_resource=index + 1,
            )
        seen_names[resource_name] = index

        value_el: etree._Element | None = None
        comment_el: etree._Element | None = None
        for sub in child:
            sub_name = localname(sub.tag)
            if sub_name == "value" and value_el is None:
                value_el = sub
            elif sub_name == "comment" and comment_el is None:
                comment_el = sub

        typed, typed_reason = _resource_is_typed(child, value_el)
        translatable = not typed and value_el is not None
        if typed:
            counts["typed_resources"] += 1
        else:
            counts["string_resources"] += 1
            if typed_reason == "String":
                # Explicitly typed plain-text resource (`type="System.String"`, possibly
                # assembly-qualified): translatable, and the declaration is preserved.
                counts["explicit_string_typed_resources"] += 1
        if comment_el is not None:
            counts["resources_with_comments"] += 1

        resources.append(
            ResxResource(
                index=index,
                element=child,
                name=resource_name,
                value_element=value_el,
                comment_element=comment_el,
                typed=typed,
                typed_reason=typed_reason,
                translatable=translatable,
                xml_space=child.get("{http://www.w3.org/XML/1998/namespace}space"),
            )
        )

    if len(resources) > max_resources:
        raise resx_error(
            DiagnosticErrorCode.RESX_LIMIT_EXCEEDED,
            (
                f"RESX document '{filename}' declares {len(resources)} resources, exceeding "
                f"the maximum of {max_resources}."
            ),
            filename=filename,
            reason="too_many_resources",
            max_resx_resources=max_resources,
            resource_count=len(resources),
        )

    return ResxDocument(
        root=root,
        resources=resources,
        declaration=declaration,
        had_crlf=had_crlf,
        trailing_newline=trailing_newline,
        counts=counts,
    )


def serialize_resx_document(doc: ResxDocument) -> bytes:
    """Serialize the (possibly modified) tree back to bytes, keeping the declaration."""
    body = etree.tostring(doc.root, encoding="utf-8", xml_declaration=False)
    return doc.declaration + body


def build_data_lookup(doc: ResxDocument) -> dict[str, ResxResource]:
    return {resource.name: resource for resource in doc.resources}
