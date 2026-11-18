"""Hardened Android localization resource document model (``res/values/*.xml``).

Android string resources are **not** generic XML. A ``res/values/strings.xml`` file is a
typed resource table (``<string>``, ``<string-array>``/``<item>``, ``<plurals>``/
``<item quantity>``) whose values are consumed by ``Resources.getString``,
``getStringArray`` and ``getQuantityString``. Treating the file as generic prose XML would

- lose the ``type + name`` (and ``product``) identity Android compiles into ``R.*``;
- flatten plural variants (``zero``/``one``/``two``/``few``/``many``/``other``) into one
  unrelated string, which changes runtime behaviour for Arabic/Farsi/Russian users;
- translate ``translatable="false"`` values (API keys, URLs, brand names);
- translate ``<xliff:g>`` placeholder payloads and printf conversions that must stay
  byte-identical.

This module owns everything that is XML-shaped and *not* CAT-specific:

- hardened parsing through the platform ``safe_xml_fromstring`` boundary (no DTD, no
  external entities, no network, size/depth caps);
- the **structural evidence gate** used by the detector to decide whether a ``.xml`` file
  is an Android resource document at all (see :func:`is_android_resource_document`);
- the resource inventory: which elements are translatable (``<string>``,
  ``<string-array><item>``, ``<plurals><item quantity>``), which are protected
  (``translatable="false"``, ``@string/...`` references) and which are *unknown resource
  types* that are preserved untouched and reported explicitly;
- deterministic, bounded CAT identities that survive re-import/re-export.

Identity policy (documented in ``docs/android-resource-workflow.md``):

- ``<string name="foo">``              → ``android:string#foo``
- ``<string name="foo" product="bar">`` → ``android:string#foo|product=bar``
- ``<plurals name="foo"><item quantity="one">`` → ``android:plurals#foo|quantity=one``
- ``<string-array name="foo">`` item #n → ``android:string-array#foo|item=n``

Array item position *is* the Android identity (``R.array.foo[n]``); plural variants use the
CLDR/Android quantity keyword, never the XML position, so reordering ``<item>`` elements
inside ``<plurals>`` can never swap two translations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.archive_guard import UTF16_BOMS, safe_xml_fromstring

ANDROID_STAGE = ProcessingStage.INTERCHANGE_PARSE

# Framework namespaces that may legitimately appear in a values file. ``tools`` carries
# authoring metadata (``tools:locale``, ``tools:ignore``), ``xliff:g`` protects placeholder
# payloads and ``res-auto`` appears on library-provided resources.
ANDROID_APK_NS = "http://schemas.android.com/apk/res/android"
ANDROID_TOOLS_NS = "http://schemas.android.com/tools"
ANDROID_AUTO_NS = "http://schemas.android.com/apk/res-auto"
XLIFF_12_NS = "urn:oasis:names:tc:xliff:document:1.2"
# W3C Internationalization Tag Set. Android resource tables use `translatable`/`tools:locale`
# instead, so ITS usage means "a localization XML document", not an Android values file.
ITS_NS = "http://www.w3.org/2005/11/its"
XML_NS = "http://www.w3.org/XML/1998/namespace"

ALLOWED_ELEMENT_NAMESPACES: tuple[str | None, ...] = (
    None,
    ANDROID_APK_NS,
    ANDROID_TOOLS_NS,
    ANDROID_AUTO_NS,
    XLIFF_12_NS,
)

# The three resource types this workflow translates. Everything else is preserved and
# reported; nothing is ever silently flattened into prose.
TRANSLATABLE_RESOURCE_TAGS: tuple[str, ...] = ("string", "string-array", "plurals")

# Broad AAPT2 ``res/values`` vocabulary, used **only** as supporting detection evidence
# (and for the "unknown resource types preserved" inventory) — never to decide that a
# value is translatable.
KNOWN_RESOURCE_TAGS: frozenset[str] = frozenset(
    {
        "string",
        "string-array",
        "plurals",
        "integer-array",
        "array",
        "item",
        "dimen",
        "color",
        "bool",
        "integer",
        "fraction",
        "drawable",
        "style",
        "attr",
        "declare-styleable",
        "public",
        "public-group",
        "staging-public-group",
        "java-symbol",
        "add-resource",
        "overlayable",
        "skip",
        "eat-comment",
    }
)

# Inline styling markup Android documents for string resources. These elements are
# translatable *containers* (a translator may move ``<b>`` around a word), so they become
# paired ``g`` tags with the exact source bytes as blueprints.
INLINE_MARKUP_TAGS: frozenset[str] = frozenset(
    {
        "b",
        "i",
        "u",
        "big",
        "small",
        "font",
        "tt",
        "s",
        "strike",
        "del",
        "sup",
        "sub",
        "ul",
        "li",
        "br",
        "div",
        "span",
        "p",
        "cite",
        "dfn",
        "em",
        "annotation",
    }
)

# Android/AAPT2 plural quantity keywords (``getQuantityString`` categories).
PLURAL_QUANTITIES: tuple[str, ...] = ("zero", "one", "two", "few", "many", "other")

# Longest accepted resource name / product variant. `document_nodes.structural_path` is
# VARCHAR(512); a bounded identity digest is not needed because Android names are already
# identifiers, but the ceiling keeps an adversarial file from producing an unbounded path.
MAX_RESOURCE_NAME_CHARS = 200
MAX_PRODUCT_CHARS = 64
MAX_STRUCTURAL_PATH_CHARS = 480

RESOURCE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
PRODUCT_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*$")

XML_DECLARATION_RE = re.compile(rb"^\s*<\?xml[^>]*\?>[ \t]*\r?\n?")
_DECLARED_ENCODING_RE = re.compile(rb"""encoding\s*=\s*["']([A-Za-z0-9._\-]+)["']""")
_ACCEPTED_ENCODINGS = {"utf-8", "utf8", "us-ascii", "ascii"}

_TRUE_VALUES = {"true", "1", "yes"}
_FALSE_VALUES = {"false", "0", "no"}


def localname(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def namespace_of(tag: Any) -> str | None:
    if not isinstance(tag, str) or not tag.startswith("{"):
        return None
    return tag.split("}", 1)[0][1:]


def android_error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    filename: str,
    reason: str,
    recovery_hint: str | None = None,
    http_status: int = 400,
    **diagnostics: Any,
) -> CatDomainError:
    return CatDomainError(
        code,
        message,
        stage=ANDROID_STAGE,
        http_status=http_status,
        recovery_hint=recovery_hint,
        diagnostics={"filename": filename, "reason": reason, **diagnostics},
    )


# ── Structural evidence gate (detector) ────────────────────────────────────────────────


def _valid_resource_name(element: etree._Element) -> bool:
    raw = element.get("name")
    if raw is None:
        return False
    value = str(raw)
    return bool(RESOURCE_NAME_RE.match(value)) and len(value) <= MAX_RESOURCE_NAME_CHARS


def _its_usage_sites(root: etree._Element) -> list[str]:
    """Names of W3C ITS attributes/elements present anywhere in the document."""
    sites: list[str] = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if namespace_of(element.tag) == ITS_NS:
            sites.append(localname(element.tag))
        for name in element.attrib:
            if isinstance(name, str) and namespace_of(name) == ITS_NS:
                sites.append(localname(name))
        if len(sites) >= 8:
            break
    return sorted(set(sites))


def android_resource_evidence(root: etree._Element) -> dict[str, Any]:
    """Structural evidence that ``root`` is an Android ``res/values`` resource file.

    The decision is deliberately **structural, not extension-based**, and it never relies on
    a namespace declaration alone (a plain XML document may declare ``xmlns:android`` for its
    own reasons). Evidence, in precedence order:

    1. ``<string>`` / ``<string-array>`` / ``<plurals>`` children with a valid Android
       resource ``name`` — decisive, this is what the workflow translates;
    2. ``tools:locale`` on ``<resources>`` plus at least one named resource child — the
       marker Android Studio's translation editor writes on a values file;
    3. three or more named, AAPT2-shaped children (``<dimen name>``, ``<color name>``, or
       ``<item type= name=>``) — a values file that carries no strings at all.

    Counter-evidence rejects the Android interpretation outright: a different root element,
    a foreign root namespace, or **any** child element in a namespace Android does not use
    (an RDF/XML ``<resources>`` vocabulary, an XLIFF ``<resources>`` grouping element, …).
    Such files keep their existing generic-XML behaviour.
    """
    evidence: dict[str, Any] = {
        "root": localname(root.tag),
        "root_namespace": namespace_of(root.tag) or "",
        "is_android": False,
        "reason": "no_android_evidence",
    }
    its_sites = _its_usage_sites(root)
    if localname(root.tag) != "resources":
        evidence["reason"] = "root_not_resources"
        return evidence
    if its_sites:
        # Decisive counter-evidence *before* any resource-shaped evidence is considered: an
        # `<resources>` root that uses W3C ITS (`its:translate`, `its:locNote`, …) is a
        # generic/localization XML document. Android expresses the same intent with
        # `translatable="false"` / `tools:locale`, so the document keeps the generic XML
        # workflow it had before this filter existed.
        evidence["reason"] = "its_localization_markup"
        evidence["its_attributes"] = its_sites
        return evidence
    if namespace_of(root.tag) not in (None, ANDROID_APK_NS):
        evidence["reason"] = "root_namespace_not_android"
        return evidence

    children = [child for child in root if isinstance(child.tag, str)]
    for child in children:
        if namespace_of(child.tag) not in ALLOWED_ELEMENT_NAMESPACES:
            evidence["reason"] = "foreign_namespace_child"
            evidence["foreign_namespace"] = namespace_of(child.tag) or ""
            evidence["foreign_element"] = localname(child.tag)
            return evidence

    named = [child for child in children if child.get("name") is not None]
    string_resources = [
        child
        for child in children
        if localname(child.tag) in TRANSLATABLE_RESOURCE_TAGS
    ]
    evidence["string_resources"] = len(string_resources)
    evidence["named_children"] = len(named)

    decisive = [child for child in string_resources if _valid_resource_name(child)]
    if decisive:
        evidence["is_android"] = True
        evidence["reason"] = "string_resource_name"
        evidence["first_resource"] = localname(decisive[0].tag)
        return evidence

    tools_locale = root.get(f"{{{ANDROID_TOOLS_NS}}}locale")
    if tools_locale is not None and named:
        evidence["is_android"] = True
        evidence["reason"] = "tools_locale_marker"
        return evidence
    if tools_locale is not None and string_resources:
        # `tools:locale` is written by Android Studio's translation editor and nothing else,
        # so a values file carrying it but no usable resource *names* is a broken Android
        # file, not a generic XML document. It is refused with a typed diagnostic instead of
        # being silently demoted to the generic XML workflow.
        evidence["android_intent"] = "tools_locale_without_valid_resource_names"
        evidence["reason"] = "tools_locale_without_named_resources"
        return evidence

    aapt_shaped = [
        child
        for child in named
        if localname(child.tag) in KNOWN_RESOURCE_TAGS
        and (
            child.get("type") is not None
            or localname(child.tag) not in {"item", "public", "add-resource", "skip"}
        )
    ]
    if len(aapt_shaped) >= 3:
        evidence["is_android"] = True
        evidence["reason"] = "aapt_values_shape"
        evidence["aapt_shaped_children"] = len(aapt_shaped)
        return evidence

    evidence["reason"] = "insufficient_evidence"
    return evidence


def is_android_resource_document(root: etree._Element) -> bool:
    """True when a parsed XML root carries decisive Android resource evidence."""
    return bool(android_resource_evidence(root)["is_android"])


# ── Document model ────────────────────────────────────────────────────────────────────


@dataclass
class AndroidResourceItem:
    """One translatable/protected unit of an Android values file."""

    index: int
    element: etree._Element
    container: etree._Element
    resource_type: str  # "string" | "string-array" | "plurals"
    item_index: int | None  # position inside string-array/plurals; None for <string>
    name: str
    product: str | None
    quantity: str | None
    translatable: bool
    reason: str  # why not translatable ("" when translatable)
    formatted: bool
    structural_path: str

    @property
    def value_text(self) -> str:
        return "".join(self.element.itertext())

    @property
    def element_namespaces(self) -> dict[str, str]:
        return {str(k): str(v) for k, v in (self.element.nsmap or {}).items() if k}


@dataclass
class AndroidDocument:
    root: etree._Element
    items: list[AndroidResourceItem]
    unsupported: list[dict[str, Any]]
    declaration: bytes
    had_crlf: bool
    trailing_newline: bool
    counts: dict[str, int] = field(default_factory=dict)
    namespaces: dict[str, str] = field(default_factory=dict)

    @property
    def translatable(self) -> list[AndroidResourceItem]:
        return [item for item in self.items if item.translatable]


def android_structural_path(
    resource_type: str,
    name: str,
    *,
    product: str | None = None,
    quantity: str | None = None,
    item_index: int | None = None,
) -> str:
    """Deterministic, bounded CAT identity for one Android resource unit."""
    path = f"android:{resource_type}#{name}"
    if product:
        path += f"|product={product}"
    if quantity:
        path += f"|quantity={quantity}"
    if item_index is not None:
        path += f"|item={item_index}"
    return path


def _split_declaration(raw: bytes) -> tuple[bytes, bool, bool]:
    had_crlf = b"\r\n" in raw
    trailing_newline = raw.endswith(b"\n")
    match = XML_DECLARATION_RE.match(raw)
    return (match.group(0) if match else b""), had_crlf, trailing_newline


def check_android_encoding(raw: bytes, filename: str) -> str:
    """Reject non-UTF-8 Android values files explicitly (fail closed, no transcode)."""
    if raw.startswith(UTF16_BOMS):
        raise android_error(
            DiagnosticErrorCode.ANDROID_UNSUPPORTED_ENCODING,
            (
                f"Android resource file '{filename}' is UTF-16 encoded. AAPT2 requires UTF-8 "
                "values files, and the file is not transcoded automatically."
            ),
            filename=filename,
            reason="utf16_encoding",
            recovery_hint="Re-save the values XML as UTF-8 before uploading.",
        )
    match = _DECLARED_ENCODING_RE.search(raw[:200])
    if match is not None:
        declared = match.group(1).decode("ascii", errors="replace").lower()
        if declared not in _ACCEPTED_ENCODINGS:
            raise android_error(
                DiagnosticErrorCode.ANDROID_UNSUPPORTED_ENCODING,
                (
                    f"Android resource file '{filename}' declares XML encoding '{declared}'. "
                    "Only UTF-8 values files are supported."
                ),
                filename=filename,
                reason="non_utf8_declared_encoding",
                declared_encoding=declared,
                recovery_hint="Re-save the values XML with UTF-8 encoding before uploading.",
            )
        return declared
    return "utf-8"


def _parse_boolean_value(
    raw: Any,
    attribute: str,
    *,
    filename: str,
    label: str,
    element: str,
) -> bool:
    value = str(raw).strip().lower()
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False
    raise android_error(
        DiagnosticErrorCode.ANDROID_UNSUPPORTED_STRUCTURE,
        (
            f"{label} in '{filename}' has an invalid {attribute}=\"{raw}\" value; AAPT2 "
            "accepts only a boolean (true/false)."
        ),
        filename=filename,
        reason="invalid_boolean_attribute",
        attribute=attribute,
        raw_value=str(raw),
        element=element,
    )


def _parse_boolean_attribute(
    element: etree._Element,
    attribute: str,
    *,
    filename: str,
    label: str,
    default: bool = True,
) -> bool:
    raw = element.get(attribute)
    if raw is None:
        return default
    return _parse_boolean_value(
        raw,
        attribute,
        filename=filename,
        label=label,
        element=localname(element.tag),
    )


def _resource_container(container: etree._Element) -> etree._Element | None:
    """The typed resource element whose attributes an ``<item>`` inherits from.

    AAPT2 declares ``translatable``/``formatted``/``product`` on the *resource* element —
    ``<string>``, ``<string-array>`` or ``<plurals>``. For a nested ``<item>`` the container is
    therefore authoritative; ``<resources>`` is not (it is not a resource and AAPT2 does not
    accept those attributes on it).
    """
    if localname(container.tag) in {"string-array", "plurals"}:
        return container
    return None


def _resolve_resource_boolean(
    element: etree._Element,
    container: etree._Element,
    attribute: str,
    *,
    filename: str,
    label: str,
) -> bool:
    """Resolve ``translatable``/``formatted`` for one resource unit, container first.

    Reading only the ``<item>`` (the naive implementation) would offer every item of a
    ``<string-array translatable="false">`` / ``<plurals translatable="false">`` to translators,
    because the protection lives on the parent. Both are honoured: the container value wins, and
    an item-level attribute is accepted only when it agrees — a contradicting pair cannot be
    resolved without guessing whether protected content is being published, so it fails closed.
    """
    parent = _resource_container(container)
    inherited_raw = parent.get(attribute) if parent is not None else None
    own_raw = element.get(attribute)
    if inherited_raw is None and own_raw is None:
        return True
    if inherited_raw is not None and own_raw is not None:
        inherited = _parse_boolean_value(
            inherited_raw,
            attribute,
            filename=filename,
            label=f"<{localname(parent.tag)}> of {label}",
            element=localname(parent.tag),
        )
        own = _parse_boolean_value(
            own_raw,
            attribute,
            filename=filename,
            label=label,
            element=localname(element.tag),
        )
        if inherited != own:
            raise android_error(
                DiagnosticErrorCode.ANDROID_UNSUPPORTED_STRUCTURE,
                (
                    f"{label} in '{filename}' declares {attribute}=\"{own_raw}\" but its "
                    f'<{localname(parent.tag)}> declares {attribute}="{inherited_raw}". '
                    "AAPT2 reads the attribute from the resource element, so the two "
                    "contradict each other and the value cannot be classified safely."
                ),
                filename=filename,
                reason="conflicting_resource_attribute",
                attribute=attribute,
                item_value=str(own_raw),
                container_value=str(inherited_raw),
                container_element=localname(parent.tag),
                element=localname(element.tag),
                recovery_hint=(
                    f"Remove {attribute} from the <item>, or make it agree with the "
                    f"<{localname(parent.tag)}>."
                ),
            )
        return inherited
    if inherited_raw is not None:
        return _parse_boolean_value(
            inherited_raw,
            attribute,
            filename=filename,
            label=f"<{localname(parent.tag)}> of {label}",
            element=localname(parent.tag),
        )
    assert own_raw is not None
    return _parse_boolean_value(
        own_raw,
        attribute,
        filename=filename,
        label=label,
        element=localname(element.tag),
    )


def _require_name(
    element: etree._Element, *, filename: str, label: str, index: int
) -> str:
    raw = element.get("name")
    if raw is None or str(raw).strip() == "":
        raise android_error(
            DiagnosticErrorCode.ANDROID_INVALID_RESOURCE_NAME,
            (
                f"{label} #{index + 1} in '{filename}' has no 'name' attribute; the Android "
                "resource identity (R.*) would be unknown, so it cannot be translated safely."
            ),
            filename=filename,
            reason="missing_resource_name",
            element=localname(element.tag),
            resource_index=index + 1,
        )
    name = str(raw)
    if len(name) > MAX_RESOURCE_NAME_CHARS:
        raise android_error(
            DiagnosticErrorCode.ANDROID_LIMIT_EXCEEDED,
            (
                f"Android resource name in '{filename}' is {len(name)} characters, exceeding "
                f"the maximum of {MAX_RESOURCE_NAME_CHARS}."
            ),
            filename=filename,
            reason="resource_name_too_long",
            max_resource_name_chars=MAX_RESOURCE_NAME_CHARS,
        )
    if not RESOURCE_NAME_RE.match(name):
        raise android_error(
            DiagnosticErrorCode.ANDROID_INVALID_RESOURCE_NAME,
            (
                f"Android resource name '{name}' in '{filename}' is not a valid AAPT2 "
                "resource identifier ([A-Za-z_][A-Za-z0-9_.]*)."
            ),
            filename=filename,
            reason="invalid_resource_name",
            resource_name=name,
        )
    return name


def _optional_product(
    element: etree._Element, *, filename: str, name: str
) -> str | None:
    raw = element.get("product")
    if raw is None:
        return None
    product = str(raw)
    if (
        len(product) > MAX_PRODUCT_CHARS
        or not PRODUCT_RE.match(product)
        or "|" in product
    ):
        raise android_error(
            DiagnosticErrorCode.ANDROID_INVALID_RESOURCE_NAME,
            (
                f"Android resource '{name}' in '{filename}' has an unsupported product "
                f"variant '{product}'. Product names must be 1-{MAX_PRODUCT_CHARS} "
                "identifier characters ([A-Za-z0-9_.-], not starting with '-' or '.')."
            ),
            filename=filename,
            reason="invalid_product_variant",
            resource_name=name,
            product=product,
        )
    return product


def _value_is_resource_reference(element: etree._Element) -> bool:
    """True when the value is an Android resource reference (``@string/x`` / ``?attr/x``).

    A leading ``@`` or ``?`` makes AAPT treat the value as a reference, not text. ``\\@``
    and ``\\?`` are the documented escapes for a literal character and are therefore prose.
    """
    if len(element):
        return False
    text = (element.text or "").lstrip()
    if not text:
        return False
    return bool(text.startswith(("@", "?")))


def _has_any_content(element: etree._Element) -> bool:
    if (element.text or "").strip():
        return True
    for child in element:
        if "".join(child.itertext()).strip():
            return True
    return False


def load_android_document(
    raw: bytes,
    filename: str,
    *,
    max_bytes: int,
    max_depth: int,
    max_resources: int,
) -> AndroidDocument:
    """Parse and inventory an Android values document (fail closed on ambiguity)."""
    check_android_encoding(raw, filename)
    declaration, had_crlf, trailing_newline = _split_declaration(raw)
    payload = raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw
    try:
        root = safe_xml_fromstring(
            payload, filename, max_bytes=max_bytes, max_depth=max_depth
        )
    except CatDomainError as exc:
        if "excessive depth" in str(exc.message).lower():
            raise CatDomainError(
                DiagnosticErrorCode.XML_DEPTH_EXCEEDED,
                f"Android resource file '{filename}' exceeds the maximum XML nesting depth.",
                stage=ANDROID_STAGE,
                diagnostics={"filename": filename, "reason": "xml_depth_exceeded"},
            ) from exc
        declared_dtd = b"<!ENTITY" in raw.upper() or b"<!DOCTYPE" in raw.upper()
        is_syntax_only = exc.code == DiagnosticErrorCode.XML_MALFORMED or (
            exc.code == DiagnosticErrorCode.XML_ENTITY_OR_DTD_DISALLOWED
            and not declared_dtd
        )
        if is_syntax_only:
            raise android_error(
                DiagnosticErrorCode.ANDROID_MALFORMED,
                f"Android resource file '{filename}' is not well-formed XML: {exc.message}",
                filename=filename,
                reason="malformed_xml",
                recovery_hint="Repair the XML (unclosed tag, stray '&', or mismatched quotes).",
            ) from exc
        raise

    evidence = android_resource_evidence(root)
    if not evidence["is_android"]:
        if evidence.get("android_intent"):
            raise android_error(
                DiagnosticErrorCode.ANDROID_MALFORMED,
                (
                    f"Android resource file '{filename}' declares tools:locale but has no "
                    "resource with a valid Android resource name."
                ),
                filename=filename,
                reason=str(evidence["android_intent"]),
                recovery_hint=(
                    "Give every <string>, <string-array> and <plurals> element a valid "
                    "aapt2 resource name (lowercase a-z, 0-9 and underscore)."
                ),
            )
        raise android_error(
            DiagnosticErrorCode.EXTENSION_SIGNATURE_MISMATCH,
            (
                f"Uploaded '{filename}' is not an Android resource file: "
                f"{evidence['reason']}."
            ),
            filename=filename,
            reason="not_android_resources",
            root_element=evidence["root"],
            root_namespace=evidence["root_namespace"],
            recovery_hint=(
                "Upload a res/values resource file whose root element is <resources> with "
                "<string>, <string-array> or <plurals> entries carrying Android resource names."
            ),
        )

    items: list[AndroidResourceItem] = []
    unsupported: list[dict[str, Any]] = []
    counts: dict[str, int] = {
        "resource_elements": 0,
        "string_resources": 0,
        "string_arrays": 0,
        "plurals_resources": 0,
        "plural_items": 0,
        "array_items": 0,
        "translatable_items": 0,
        "protected_items": 0,
        "resource_reference_items": 0,
        "empty_values": 0,
        "unknown_resource_elements": 0,
        "formatted_false_items": 0,
        "product_variants": 0,
        "string_resources_without_other_plural": 0,
    }
    seen_containers: dict[tuple[str, str, str | None], int] = {}
    item_index = 0

    def _append_item(
        element: etree._Element,
        container: etree._Element,
        resource_type: str,
        position: int | None,
        name: str,
        product: str | None,
        quantity: str | None,
    ) -> None:
        nonlocal item_index
        label = f"<{localname(element.tag)}> '{name}'"
        # `<string-array translatable="false">` / `<plurals translatable="false">` protect every
        # nested item: the attribute is declared on the resource element, not on the item.
        translatable = _resolve_resource_boolean(
            element, container, "translatable", filename=filename, label=label
        )
        formatted = _resolve_resource_boolean(
            element, container, "formatted", filename=filename, label=label
        )
        reason = ""
        if not translatable:
            reason = "translatable_false"
            counts["protected_items"] += 1
        elif _value_is_resource_reference(element):
            reason = "resource_reference"
            counts["resource_reference_items"] += 1
            counts["protected_items"] += 1
        elif not _has_any_content(element):
            reason = "empty_value"
            counts["empty_values"] += 1
        else:
            counts["translatable_items"] += 1
        if not formatted:
            counts["formatted_false_items"] += 1

        structural_path = android_structural_path(
            resource_type,
            name,
            product=product,
            quantity=quantity,
            item_index=position if resource_type == "string-array" else None,
        )
        if (
            len(structural_path) > MAX_STRUCTURAL_PATH_CHARS
        ):  # pragma: no cover - bounded above
            raise android_error(
                DiagnosticErrorCode.ANDROID_LIMIT_EXCEEDED,
                f"Android resource identity in '{filename}' is too long for the CAT model.",
                filename=filename,
                reason="structural_path_too_long",
                max_structural_path_chars=MAX_STRUCTURAL_PATH_CHARS,
            )
        items.append(
            AndroidResourceItem(
                index=item_index,
                element=element,
                container=container,
                resource_type=resource_type,
                item_index=position,
                name=name,
                product=product,
                quantity=quantity,
                translatable=(reason == ""),
                reason=reason,
                formatted=formatted,
                structural_path=structural_path,
            )
        )
        item_index += 1

    for child in root:
        if not isinstance(child.tag, str):
            continue  # comments / processing instructions are preserved verbatim
        tag = localname(child.tag)
        ns = namespace_of(child.tag)
        counts["resource_elements"] += 1

        if ns not in ALLOWED_ELEMENT_NAMESPACES:
            counts["unknown_resource_elements"] += 1
            unsupported.append(
                {
                    "element": tag,
                    "namespace": ns or "",
                    "name": child.get("name"),
                    "reason": "foreign_namespace",
                }
            )
            continue

        if tag in {"string", "string-array", "plurals"}:
            if tag == "string":
                counts["string_resources"] += 1
            else:
                counts[
                    "string_arrays" if tag == "string-array" else "plurals_resources"
                ] += 1
            name = _require_name(
                child, filename=filename, label=f"<{tag}>", index=item_index
            )
            product = _optional_product(child, filename=filename, name=name)
            if product:
                counts["product_variants"] += 1
            key = (tag, name, product)
            if key in seen_containers:
                raise android_error(
                    DiagnosticErrorCode.ANDROID_DUPLICATE_RESOURCE,
                    (
                        f'Duplicate <{tag} name="{name}"'
                        + (f' product="{product}"' if product else "")
                        + f"> in '{filename}' (resource #{seen_containers[key] + 1} and "
                        f"#{item_index + 1}); duplicate R.* identities would silently lose "
                        "translations."
                    ),
                    filename=filename,
                    reason="duplicate_resource",
                    resource_type=tag,
                    resource_name=name,
                    product=product,
                )
            seen_containers[key] = item_index

            if tag == "string":
                _append_item(child, root, "string", None, name, product, None)
                continue

            position = 0
            seen_quantities: dict[str, int] = {}
            for sub in child:
                if not isinstance(sub.tag, str):
                    continue
                sub_tag = localname(sub.tag)
                if sub_tag != "item" or namespace_of(sub.tag) is not None:
                    counts["unknown_resource_elements"] += 1
                    unsupported.append(
                        {
                            "element": sub_tag,
                            "parent": tag,
                            "parent_name": name,
                            "namespace": namespace_of(sub.tag) or "",
                            "reason": "unsupported_child_element",
                        }
                    )
                    continue
                if tag == "plurals":
                    raw_quantity = sub.get("quantity")
                    if raw_quantity is None or str(raw_quantity).strip() == "":
                        raise android_error(
                            DiagnosticErrorCode.ANDROID_INVALID_PLURAL_QUANTITY,
                            (
                                f"<plurals name=\"{name}\"> in '{filename}' has an <item> "
                                "without a 'quantity' attribute; Android plural variants are "
                                "selected by quantity and cannot be identified positionally."
                            ),
                            filename=filename,
                            reason="missing_plural_quantity",
                            resource_name=name,
                            item_position=position + 1,
                        )
                    quantity = str(raw_quantity)
                    if quantity not in PLURAL_QUANTITIES:
                        raise android_error(
                            DiagnosticErrorCode.ANDROID_INVALID_PLURAL_QUANTITY,
                            (
                                f"<plurals name=\"{name}\"> in '{filename}' declares quantity "
                                f"'{quantity}', which is not one of "
                                f"{'/'.join(PLURAL_QUANTITIES)}."
                            ),
                            filename=filename,
                            reason="invalid_plural_quantity",
                            resource_name=name,
                            raw_quantity=quantity,
                        )
                    if quantity in seen_quantities:
                        raise android_error(
                            DiagnosticErrorCode.ANDROID_DUPLICATE_PLURAL_QUANTITY,
                            (
                                f"<plurals name=\"{name}\"> in '{filename}' declares quantity "
                                f"'{quantity}' twice (items #{seen_quantities[quantity] + 1} "
                                f"and #{position + 1}); the second variant would overwrite the "
                                "first at compile time."
                            ),
                            filename=filename,
                            reason="duplicate_plural_quantity",
                            resource_name=name,
                            quantity=quantity,
                        )
                    seen_quantities[quantity] = position
                    counts["plural_items"] += 1
                    _append_item(
                        sub, child, "plurals", position, name, product, quantity
                    )
                else:
                    if sub.get("quantity") is not None:
                        unsupported.append(
                            {
                                "element": "item",
                                "parent": tag,
                                "parent_name": name,
                                "reason": "quantity_on_array_item",
                            }
                        )
                    counts["array_items"] += 1
                    _append_item(
                        sub, child, "string-array", position, name, product, None
                    )
                position += 1

            if tag == "plurals" and "other" not in seen_quantities:
                counts["string_resources_without_other_plural"] += 1
            continue

        counts["unknown_resource_elements"] += 1
        unsupported.append(
            {
                "element": tag,
                "namespace": ns or "",
                "name": child.get("name"),
                "type": child.get("type"),
                "reason": "unknown_resource_type",
            }
        )

    if len(items) > max_resources:
        raise android_error(
            DiagnosticErrorCode.ANDROID_LIMIT_EXCEEDED,
            (
                f"Android resource file '{filename}' declares {len(items)} resource items, "
                f"exceeding the maximum of {max_resources}."
            ),
            filename=filename,
            reason="too_many_resources",
            max_android_resources=max_resources,
            resource_count=len(items),
        )

    return AndroidDocument(
        root=root,
        items=items,
        unsupported=unsupported,
        declaration=declaration,
        had_crlf=had_crlf,
        trailing_newline=trailing_newline,
        counts=counts,
        namespaces={str(k): str(v) for k, v in (root.nsmap or {}).items() if k},
    )


__all__ = [
    "ALLOWED_ELEMENT_NAMESPACES",
    "ANDROID_APK_NS",
    "ANDROID_AUTO_NS",
    "ANDROID_TOOLS_NS",
    "INLINE_MARKUP_TAGS",
    "ITS_NS",
    "KNOWN_RESOURCE_TAGS",
    "MAX_RESOURCE_NAME_CHARS",
    "PLURAL_QUANTITIES",
    "TRANSLATABLE_RESOURCE_TAGS",
    "XLIFF_12_NS",
    "AndroidDocument",
    "AndroidResourceItem",
    "android_error",
    "android_resource_evidence",
    "android_structural_path",
    "check_android_encoding",
    "is_android_resource_document",
    "load_android_document",
    "localname",
    "namespace_of",
]
