"""OASIS XLIFF 2.0 dialect constants, namespace rules, and structural primitives.

XLIFF **2.0** (OASIS Standard, 05 August 2014) is a different standard from XLIFF 1.2,
not a version bump of the same document model:

* the core namespace is ``urn:oasis:names:tc:xliff:document:2.0``; the 1.0/1.1/1.2
  namespaces are explicitly *not* XLIFF-defined in a 2.0 document;
* the translation units are ``<unit>`` → ``<segment>`` (plus ``<ignorable>``), not
  ``<trans-unit>``; ``<group>`` may nest arbitrarily deep;
* inline content is expressed with ``<cp>``, ``<ph>``, ``<pc>``, ``<sc>``/``<ec>``,
  ``<mrk>`` and ``<sm>``/``<em>`` — there is no ``bpt``/``ept``/``bx``/``ex``/``it``/``x``;
* per-segment translation state lives on the ``<segment>`` (or ``<ignorable>``) element
  itself — ``<segment state="…" subState="…">`` (§4.2.2.6, §4.3.1.22–23) — *not* on its
  ``<target>`` child, with the closed vocabulary ``initial|translated|reviewed|final``;
* ``<target>`` may carry the optional ``order`` attribute (§4.3.1.24, §4.8.2) describing
  the order in which target content parts are composed, independently of the sibling
  ``<segment>``/``<ignorable>`` order. It is validated here and preserved verbatim; this
  platform does not reorder content by it (reported, never silently reinterpreted);
* optional *modules* (``metadata``, ``glossary``, ``matches``, ``fs``, ``resourcedata``,
  ``changetracking``, ``sizerestriction``, ``validation``) each own a namespace and may
  appear anywhere in the document.

This milestone implements the **core** specification only. Module content is preserved
byte-for-byte and reported as unsupported-but-preserved; it is never interpreted. See
``docs/xliff2-interchange-workflow.md`` for the exact supported profile.

This module holds dialect-level primitives only; the import rules live in ``parser.py`` /
``inline.py``, the reconstruction rules in ``exporter.py`` and the structural inventory
comparison in ``signature.py``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage

XLIFF2_NS = "urn:oasis:names:tc:xliff:document:2.0"
XLIFF2_VERSION = "2.0"

#: XLIFF 2.2 moved the core vocabulary to its own namespace (Part 1 §"Declared XML
#: Namespaces"). The *shape* of the core grammar is backwards compatible — §1.1 of Part 2:
#: "All valid XLIFF 2.0 and 2.1 files are valid XLIFF 2.2 files" — so the shared traversal,
#: inline engine, identity/signature layer and exporter are reused; only the namespace URI
#: of the core elements changes. That URI is therefore a *scoped* property of the running
#: import/export (see :func:`core_namespace`), not a hardcoded constant of the engine.
#:
#: This is deliberately **not** a permission widening: both the 2.0 and 2.1 profiles still
#: gate the root namespace inside ``validate_root`` before any traversal happens, so a 2.2
#: document can never enter the 2.0/2.1 paths. What changes here is only the *structural*
#: predicate "is this element part of the XLIFF 2.x core vocabulary".
XLIFF22_CORE_NS = "urn:oasis:names:tc:xliff:document:2.2"
CORE_NAMESPACES = (XLIFF2_NS, XLIFF22_CORE_NS)

#: The core namespace of the import/export in flight. Defaults to 2.0, which is the merged
#: behaviour of every pre-existing caller (2.0 and 2.1 share ``XLIFF2_NS``).
_ACTIVE_CORE_NS: ContextVar[str] = ContextVar("xliff_active_core_ns", default=XLIFF2_NS)


def active_core_ns() -> str:
    """Core namespace URI of the XLIFF 2.x document being traversed (default 2.0)."""
    return _ACTIVE_CORE_NS.get()


@contextmanager
def core_namespace(ns: str) -> Iterator[None]:
    """Scope the core namespace used by :func:`qname` and the structural predicates."""
    token = _ACTIVE_CORE_NS.set(ns)
    try:
        yield
    finally:
        _ACTIVE_CORE_NS.reset(token)


def is_core_namespace(ns: str) -> bool:
    """True for any XLIFF 2.x core namespace (2.0 shared with 2.1, or 2.2)."""
    return ns in CORE_NAMESPACES
XLIFF2_NS_PREFIX = "urn:oasis:names:tc:xliff:"
XML_NS = "http://www.w3.org/XML/1998/namespace"
XML_SPACE_ATTR = f"{{{XML_NS}}}space"

# OASIS XLIFF 1.x namespaces. They are *not* XLIFF-defined inside a 2.0 document: a root
# in one of these namespaces is a 1.x document (handled by the 1.2 filter or rejected),
# never a 2.0 document.
XLIFF_1X_NAMESPACES = {
    "urn:oasis:names:tc:xliff:document:1.0",
    "urn:oasis:names:tc:xliff:document:1.1",
    "urn:oasis:names:tc:xliff:document:1.2",
}

# The eight optional modules defined by XLIFF 2.0 (each ``urn:oasis:names:tc:xliff:<name>:2.0``).
MODULE_NAMES = (
    "matches",
    "glossary",
    "fs",
    "metadata",
    "resourcedata",
    "changetracking",
    "sizerestriction",
    "validation",
)
MODULE_NAMESPACES: dict[str, str] = {
    f"{XLIFF2_NS_PREFIX}{name}:2.0": name for name in MODULE_NAMES
}

CORE_ELEMENTS = {
    "xliff",
    "file",
    "skeleton",
    "notes",
    "note",
    "group",
    "unit",
    "originalData",
    "data",
    "segment",
    "ignorable",
    "source",
    "target",
}
INLINE_ELEMENTS = ("cp", "ph", "pc", "sc", "ec", "mrk", "sm", "em")
PAIRED_INLINE_ELEMENTS = ("pc", "mrk")
MARKER_PAIR_ELEMENTS = ("sc", "ec", "sm", "em")

# `<file>` / `<group>` / `<unit>` attributes that carry processing semantics we honour.
TRANSLATE_VALUES = {"yes", "no"}
CAN_RESEGMENT_VALUES = {"yes", "no"}
XML_SPACE_VALUES = {"default", "preserve"}

# `<segment state="…">` closed vocabulary (default when absent: ``initial``). The attribute
# lives on `<segment>`/`<ignorable>` — never on `<target>`.
XLIFF2_STATES = ("initial", "translated", "reviewed", "final")
# Only these states may be carried into the CAT model as revision-1 translations.
IMPORTABLE_STATES = {"translated", "reviewed", "final"}
STATE_TO_SEGMENT_STATUS = {
    "translated": "translated",
    "reviewed": "reviewed",
    "final": "confirmed",
}
# `subState` values that mean "not an approved translation" no matter what `state` says.
NON_APPROVED_SUBSTATE_VALUES = {
    "draft",
    "rejected",
    "rejected-translation",
    "rejectedtranslation",
    "needs-translation",
    "needstranslation",
    "new",
    "untranslated",
    "initial",
}

_HEX_RE = re.compile(r"^[0-9A-Fa-f]{4,6}$")
# `<target order="…">` is a positive integer (§4.3.1.24). The `xs:int` lexical space allows
# surrounding whitespace and an optional sign, so `order=" +4"` is a valid declaration of 4;
# "0", "-1", "1.0", "1e3" and "" are not positive integers and are rejected, never coerced.
_POSITIVE_INTEGER_RE = re.compile(r"^\+?[1-9][0-9]*$")

# The only `<target>` attribute this filter interprets. Every other target attribute
# (`xml:lang`, `xml:space`, foreign/vendor attributes …) is preserved verbatim and is
# compared structurally after a changed export.
TARGET_ORDER_ATTRIBUTE = "order"
_SUBSTATE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*:[^\s:]+$")


def localname(tag: Any) -> str:
    """Local part of a Clark-notation tag (``''`` for comments/PIs)."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def namespace_of(tag: Any) -> str:
    """Namespace URI of a Clark-notation tag (``''`` when unqualified)."""
    if isinstance(tag, str) and tag.startswith("{"):
        return tag.split("}", 1)[0][1:]
    return ""


def qname(local: str, ns: str | None = None) -> str:
    """Clark-notation QName for a core (or other) namespace element.

    Without an explicit ``ns`` this uses the core namespace of the import/export in flight
    (:func:`active_core_ns`), which defaults to the 2.0 namespace for every pre-existing
    caller.
    """
    return f"{{{ns or active_core_ns()}}}{local}"


def classify_namespace(ns: str) -> str:
    """Classify a namespace URI as ``core``, ``module``, ``xliff-1x``, ``vendor`` or ``none``."""
    if is_core_namespace(ns):
        return "core"
    if ns in MODULE_NAMESPACES:
        return "module"
    if ns in XLIFF_1X_NAMESPACES:
        return "xliff-1x"
    if not ns:
        return "none"
    return "vendor"


def module_name_for(ns: str) -> str:
    return MODULE_NAMESPACES.get(ns, "")


def _error(
    code: DiagnosticErrorCode,
    message: str,
    *,
    stage: ProcessingStage = ProcessingStage.INTERCHANGE_PARSE,
    http_status: int = 400,
    recovery_hint: str = "",
    diagnostics: dict[str, Any] | None = None,
) -> CatDomainError:
    return CatDomainError(
        code,
        message,
        stage=stage,
        http_status=http_status,
        recovery_hint=recovery_hint,
        diagnostics=diagnostics or {},
    )


def require_core_ns(el: etree._Element, local: str, context: str) -> None:
    """Fail closed unless ``el`` is the named element in the *active* core namespace.

    Prefix-agnostic: lxml expands ``x:unit`` to ``{urn:…}unit``, so only the URI is compared.
    A namespace reset (``xmlns=""``) is a hard error, never a silent fallback. The expected URI
    is the core namespace of the import/export in flight (2.0 for every pre-existing caller,
    2.2 while the ``xliff22`` profile runs), so a 2.2 document is never accepted as 2.0
    content and vice versa.
    """
    expected_ns = active_core_ns()
    expected = qname(local)
    if el.tag == expected:
        return
    actual_ns = namespace_of(el.tag)
    kind = classify_namespace(actual_ns)
    raise _error(
        DiagnosticErrorCode.XLIFF2_NAMESPACE_MISMATCH,
        (
            f"XLIFF 2.0 element '{local}' in {context} must use the OASIS XLIFF core "
            f"namespace '{expected_ns}'; found namespace '{actual_ns or '(none)'}'"
            f" ({kind})."
        ),
        recovery_hint=(
            f'Declare xmlns="{expected_ns}" on the root element (any prefix is accepted; '
            'resetting it with xmlns="" is not).'
        ),
        diagnostics={
            "context": context,
            "element": local,
            "expected_namespace": expected_ns,
            "actual_namespace": actual_ns or "(none)",
            "namespace_kind": kind,
        },
    )


def validate_root(root: etree._Element, filename: str) -> str:
    """Validate the XLIFF 2.0 root element and return the declared version.

    Fails closed with typed diagnostics for a foreign/missing namespace, an XLIFF 1.x
    namespace, or an unsupported (non-2.0) version. Note that this is deliberately *not*
    extension-driven: a file is XLIFF 2.0 because of its validated root QName + version.
    """
    root_local = localname(root.tag)
    root_ns = namespace_of(root.tag)
    if root_local != "xliff":
        raise _error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            (
                f"XLIFF 2.0 document '{filename}' has root element '{root_local or '(none)'}' "
                "instead of 'xliff'."
            ),
            diagnostics={"filename": filename, "root_element": root_local or "(none)"},
        )
    kind = classify_namespace(root_ns)
    if root_ns != XLIFF2_NS:
        raise _error(
            DiagnosticErrorCode.XLIFF2_NAMESPACE_MISMATCH,
            (
                f"XLIFF 2.0 document '{filename}' must declare the OASIS XLIFF 2.0 core "
                f"namespace '{XLIFF2_NS}'; found '{root_ns or '(none)'}' ({kind})."
            ),
            recovery_hint=(
                f'Declare xmlns="{XLIFF2_NS}" and version="2.0" on the root element. '
                "XLIFF 1.x documents use the XLIFF 1.2 filter."
            ),
            diagnostics={
                "filename": filename,
                "element": "xliff",
                "expected_namespace": XLIFF2_NS,
                "actual_namespace": root_ns or "(none)",
                "namespace_kind": kind,
            },
        )

    version = str(root.get("version") or "").strip()
    if version != XLIFF2_VERSION:
        # The 2.0 profile accepts "2.0" *exactly*. XLIFF 2.1 is supported by its own
        # version-dispatched profile (same core namespace, different declared version), so the
        # message names both supported versions without ever treating 2.1 as 2.0 content.
        raise _error(
            DiagnosticErrorCode.XLIFF2_VERSION_UNSUPPORTED,
            (
                f"XLIFF version '{version or 'unknown'}' in '{filename}' is not supported by "
                'the XLIFF 2.0 profile, which requires version="2.0" exactly. XLIFF 2.1 '
                "(version=\"2.1\") has its own profile; XLIFF 2.2 and other versions are "
                "rejected rather than partially interpreted."
            ),
            recovery_hint=(
                'Re-export the document as XLIFF 2.0 (version="2.0"), as XLIFF 2.1 '
                '(version="2.1") or as XLIFF 1.2.'
            ),
            diagnostics={
                "filename": filename,
                "xliff_version": version,
                "supported_versions": [XLIFF2_VERSION, "2.1"],
            },
        )

    src_lang = str(root.get("srcLang") or "").strip()
    if not src_lang:
        raise _error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            (
                f"XLIFF 2.0 document '{filename}' has no srcLang attribute; it is required "
                "by the specification."
            ),
            recovery_hint='Declare the source language on the root element, e.g. srcLang="en-US".',
            diagnostics={"filename": filename, "missing_attribute": "srcLang"},
        )
    return version


def validate_flag_attribute(
    el: etree._Element, attribute: str, allowed: set[str], context: str
) -> str | None:
    """Validate a ``yes``/``no``-style attribute; return the normalized value (or None)."""
    raw = el.get(attribute)
    if raw is None:
        return None
    value = str(raw).strip().lower()
    if value not in allowed:
        raise _error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            (
                f"XLIFF 2.0 element <{localname(el.tag)}> in {context} declares invalid "
                f'{attribute}="{raw}"; allowed values are {sorted(allowed)}.'
            ),
            diagnostics={
                "context": context,
                "element": localname(el.tag),
                "attribute": attribute,
                "value": str(raw),
                "allowed_values": sorted(allowed),
            },
        )
    return value


def validate_xml_space(el: etree._Element, context: str) -> None:
    raw = el.get(XML_SPACE_ATTR)
    if raw is None:
        return
    value = str(raw).strip()
    if value not in XML_SPACE_VALUES:
        raise _error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            (
                f"XLIFF 2.0 element <{localname(el.tag)}> in {context} declares invalid "
                f'xml:space="{value}"; allowed values are {sorted(XML_SPACE_VALUES)}.'
            ),
            diagnostics={
                "context": context,
                "element": localname(el.tag),
                "attribute": "xml:space",
                "value": value,
            },
        )


def validate_state(el: etree._Element | None, context: str) -> tuple[str, str]:
    """Validate ``state``/``subState`` of a ``<segment>``/``<ignorable>`` container.

    Both attributes belong to the container element itself (XLIFF 2.0 §4.2.2.6 segment,
    §4.3.1.22 ``state``, §4.3.1.23 ``subState``); they are **not** attributes of the
    container's ``<target>`` child. Returns ``(state, subState)``.

    An absent ``state`` means ``initial`` (spec default). ``subState`` requires an explicit
    ``state`` and must use the ``prefix:sub-value`` form.
    """
    if el is None:
        return "initial", ""
    raw_state = el.get("state")
    raw_sub = el.get("subState")
    state = str(raw_state).strip() if raw_state is not None else "initial"
    sub_state = str(raw_sub).strip() if raw_sub is not None else ""
    if raw_state is not None and state not in XLIFF2_STATES:
        raise _error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            (
                f"XLIFF 2.0 <{localname(el.tag)}> in {context} declares "
                f'state="{raw_state}"; the specification allows only {list(XLIFF2_STATES)}.'
            ),
            diagnostics={
                "context": context,
                "element": localname(el.tag),
                "state": str(raw_state),
                "allowed_states": list(XLIFF2_STATES),
            },
        )
    if raw_sub is not None:
        if raw_state is None:
            raise _error(
                DiagnosticErrorCode.XLIFF2_MALFORMED,
                (
                    f"XLIFF 2.0 <{localname(el.tag)}> in {context} declares subState without "
                    "an explicit state attribute; the specification requires state to be set."
                ),
                diagnostics={
                    "context": context,
                    "element": localname(el.tag),
                    "subState": sub_state,
                },
            )
        if not _SUBSTATE_RE.match(sub_state):
            raise _error(
                DiagnosticErrorCode.XLIFF2_MALFORMED,
                (
                    f"XLIFF 2.0 <{localname(el.tag)}> in {context} declares "
                    f'subState="{sub_state}"; it must use the "prefix:sub-value" form.'
                ),
                diagnostics={
                    "context": context,
                    "element": localname(el.tag),
                    "subState": sub_state,
                },
            )
    return state, sub_state


def sub_state_is_approved(sub_state: str) -> bool:
    """Return False when a ``subState`` marks the target as not an approved translation.

    ``subState`` is ``prefix:sub-value`` where the prefix names the authority that defined
    the sub-state. Both halves are inspected: a tool-specific prefix such as
    ``x-draft:`` is just as telling as a ``…:rejected`` sub-value, and an unknown
    draft/rejected marker is never upgraded to a completed revision.
    """
    if not sub_state:
        return True
    normalized = sub_state.strip().lower().replace("_", "-").replace(" ", "-")
    sub_value = normalized.split(":", 1)[1].strip() if ":" in normalized else normalized
    if sub_value in NON_APPROVED_SUBSTATE_VALUES:
        return False
    return not any(
        marker in normalized
        for marker in ("draft", "reject", "untranslat", "needs-translat", "in-progress")
    )


def validate_target_order(
    target_el: etree._Element, *, container_count: int, context: str
) -> int:
    """Validate one explicit ``<target order="…">`` value (§4.3.1.24, §4.8.2).

    The attribute is OPTIONAL and, per the specification, is a **positive integer** whose
    value lies between ``1`` and ``N`` — where ``N`` is the sum of the ``<segment>`` and
    ``<ignorable>`` children of the enclosing ``<unit>`` (§4.8.2 "Segments Order").
    Resolved-value uniqueness inside the unit (including a collision with the *implicit*
    order of a target that omits the attribute) is enforced by
    :func:`resolve_unit_target_orders`.

    Returns the declared integer value. The *lexical* form is never rewritten or renumbered:
    validation is read-only, and export re-emits the original attribute byte for byte (so
    ``order="+4"`` stays ``order="+4"`` even though it resolves to 4).
    """
    raw = target_el.get(TARGET_ORDER_ATTRIBUTE)
    value = str(raw).strip() if raw is not None else ""
    if not _POSITIVE_INTEGER_RE.match(value):
        raise _error(
            DiagnosticErrorCode.XLIFF2_INVALID_TARGET_ORDER,
            (
                f'XLIFF 2.0 <target> in {context} declares order="{raw}"; the specification '
                "defines target/@order as a positive integer (§4.3.1.24), so it must be an "
                'integer of 1 or greater (for example order="3").'
            ),
            recovery_hint=(
                "Emit target/@order as a positive integer, or remove the attribute to keep the "
                "implicit sibling order."
            ),
            diagnostics={
                "context": context,
                "element": "target",
                "attribute": TARGET_ORDER_ATTRIBUTE,
                "value": "" if raw is None else str(raw),
                "reason": "not_a_positive_integer",
            },
        )
    order = int(value)
    if order > container_count:
        raise _error(
            DiagnosticErrorCode.XLIFF2_INVALID_TARGET_ORDER,
            (
                f'XLIFF 2.0 <target> in {context} declares order="{order}", but the enclosing '
                f"<unit> contains {container_count} <segment>/<ignorable> element(s); §4.8.2 "
                "defines the value as an integer from 1 to N, where N is that count."
            ),
            recovery_hint=(
                "Use an order value within 1..N for the enclosing <unit>, or remove the "
                "attribute to keep the implicit sibling order."
            ),
            diagnostics={
                "context": context,
                "element": "target",
                "attribute": TARGET_ORDER_ATTRIBUTE,
                "order": order,
                "container_count": container_count,
                "reason": "order_exceeds_unit_container_count",
            },
        )
    return order


def resolve_unit_target_orders(
    containers: list[tuple[str, etree._Element]], *, context: str
) -> tuple[dict[int, int], dict[int, int], bool]:
    """Resolve every ``<target order>`` of one ``<unit>``.

    Returns ``(explicit, resolved, reordered)`` keyed by the container index:

    * ``explicit`` — only the targets that declare the attribute;
    * ``resolved`` — the effective order of every target: the declared value, or the
      *implicit* sibling position (1-based) when the attribute is absent (§4.3.1.24);
    * ``reordered`` — whether any resolved value differs from the sibling position, i.e.
      the document really describes a target composition order different from the source.

    Resolved values are resolved exactly as the specification requires (declared value or
    sibling position) and are never renumbered. A duplicate resolved value is rejected:
    the declared values MUST be unique within the unit, and an explicit value that collides
    with another target's implicit position leaves the composition order ambiguous, which
    this filter refuses to interpret rather than silently reorder or renumber.
    """
    container_count = len(containers)
    explicit: dict[int, int] = {}
    resolved: dict[int, int] = {}
    seen: dict[int, tuple[int, str]] = {}
    for index, (_kind, container_el) in enumerate(containers):
        target_el = child_element(container_el, "target")
        if target_el is None:
            continue
        if target_el.get(TARGET_ORDER_ATTRIBUTE) is None:
            order = index + 1  # implicit: the sibling position within the <unit>
            origin = "implicit"
        else:
            order = validate_target_order(
                target_el, container_count=container_count, context=context
            )
            explicit[index] = order
            origin = "explicit"
        if order in seen:
            first_index, first_origin = seen[order]
            raise _error(
                DiagnosticErrorCode.XLIFF2_INVALID_TARGET_ORDER,
                (
                    f"XLIFF 2.0 {context} resolves two <target> elements to order {order} "
                    f"(container #{first_index + 1} {first_origin}, container #{index + 1} "
                    f"{origin}). Declared target order values MUST be unique within the "
                    "enclosing <unit> (§4.3.1.24), and a target without the attribute "
                    "implicitly takes its sibling position, so the composition order would "
                    "be ambiguous."
                ),
                recovery_hint=(
                    "Declare a unique target/@order for every target in the <unit>, or remove "
                    "the attribute from all of them to fall back to sibling order."
                ),
                diagnostics={
                    "context": context,
                    "element": "target",
                    "attribute": TARGET_ORDER_ATTRIBUTE,
                    "order": order,
                    "reason": "duplicate_resolved_order",
                    "conflicting_containers": [first_index + 1, index + 1],
                    "conflicting_origins": [first_origin, origin],
                },
            )
        seen[order] = (index, origin)
        resolved[index] = order
    reordered = any(order != index + 1 for index, order in resolved.items())
    return explicit, resolved, reordered


def validate_unit_target_orders(
    containers: list[tuple[str, etree._Element]], *, context: str
) -> None:
    """Validate the resolved ``<target order>`` values of one ``<unit>`` (no return value)."""
    resolve_unit_target_orders(containers, context=context)


def validate_hex(value: str, context: str) -> str:
    """Validate a ``<cp hex="…">`` Unicode code point."""
    if not _HEX_RE.match(value):
        raise _error(
            DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED,
            (
                f'XLIFF 2.0 <cp> in {context} declares hex="{value}"; it must be a 4-6 '
                "digit hexadecimal Unicode code point."
            ),
            diagnostics={"context": context, "element": "cp", "hex": value},
        )
    try:
        code_point = int(value, 16)
    except ValueError as exc:  # pragma: no cover — guarded by the regex
        raise _error(
            DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED,
            f"XLIFF 2.0 <cp> in {context} declares an unreadable hex value.",
            diagnostics={"context": context, "element": "cp", "hex": value},
        ) from exc
    if code_point > 0x10FFFF or 0xD800 <= code_point <= 0xDFFF:
        raise _error(
            DiagnosticErrorCode.XLIFF2_INLINE_MALFORMED,
            (
                f'XLIFF 2.0 <cp hex="{value}"> in {context} is not a valid Unicode scalar '
                "value."
            ),
            diagnostics={"context": context, "element": "cp", "hex": value},
        )
    return value


def effective_flag(el: etree._Element, attribute: str) -> bool:
    """Honour a ``yes``/``no`` attribute on the element or any ancestor (default yes)."""
    cur: etree._Element | None = el
    while cur is not None:
        raw = cur.get(attribute)
        if raw is not None and str(raw).strip().lower() == "no":
            return False
        cur = cur.getparent()
    return True


def require_identifier(el: etree._Element, context: str) -> str:
    """Return a required, non-empty ``id`` attribute or fail closed."""
    raw = el.get("id")
    value = str(raw).strip() if raw is not None else ""
    if not value:
        raise _error(
            DiagnosticErrorCode.XLIFF2_MALFORMED,
            (
                f"XLIFF 2.0 element <{localname(el.tag)}> in {context} has no id attribute; "
                "the specification requires it and reconstruction keys on it."
            ),
            diagnostics={"context": context, "element": localname(el.tag)},
        )
    return value


def register_identifier(
    seen: dict[str, str], value: str, *, context: str, scope: str, element: str
) -> None:
    """Fail closed on a duplicate id inside one id scope (unit/file/xliff)."""
    if value in seen:
        raise _error(
            DiagnosticErrorCode.XLIFF2_DUPLICATE_ID,
            (
                f"XLIFF 2.0 id '{value}' is declared more than once inside {scope} "
                f"(<{element}> in {context}); the specification requires unique ids in that "
                "scope."
            ),
            diagnostics={
                "context": context,
                "element": element,
                "id": value,
                "scope": scope,
                "first_element": seen[value],
            },
        )
    seen[value] = element


__all__ = [
    "CAN_RESEGMENT_VALUES",
    "CORE_ELEMENTS",
    "CORE_NAMESPACES",
    "IMPORTABLE_STATES",
    "INLINE_ELEMENTS",
    "MODULE_NAMES",
    "MODULE_NAMESPACES",
    "STATE_TO_SEGMENT_STATUS",
    "TARGET_ORDER_ATTRIBUTE",
    "TRANSLATE_VALUES",
    "XLIFF2_NS",
    "XLIFF2_STATES",
    "XLIFF2_VERSION",
    "XLIFF22_CORE_NS",
    "XLIFF_1X_NAMESPACES",
    "XML_SPACE_ATTR",
    "active_core_ns",
    "classify_namespace",
    "core_namespace",
    "effective_flag",
    "is_core_namespace",
    "localname",
    "module_name_for",
    "namespace_of",
    "qname",
    "register_identifier",
    "require_core_ns",
    "require_identifier",
    "resolve_unit_target_orders",
    "sub_state_is_approved",
    "validate_flag_attribute",
    "validate_hex",
    "validate_root",
    "validate_state",
    "validate_target_order",
    "validate_unit_target_orders",
    "validate_xml_space",
]


# ── Traversal & stable identity keys ─────────────────────────────────────────
# Import and export must derive *identical* keys from the same tree so that an
# export → re-import cycle keeps segment identity stable.


def iter_files(root: etree._Element) -> list[etree._Element]:
    """Return the core ``<file>`` children of ``<xliff>`` in document order."""
    return [child for child in root if child.tag == qname("file")]


def iter_units(file_el: etree._Element) -> list[tuple[etree._Element, tuple[str, ...]]]:
    """Return ``(unit, group_id_path)`` for every ``<unit>`` under a ``<file>``.

    Group nesting is preserved as a tuple of group ids so the structural path of a unit
    stays stable across repeated imports of the same document.
    """
    found: list[tuple[etree._Element, tuple[str, ...]]] = []

    def walk(parent: etree._Element, path: tuple[str, ...]) -> None:
        for child in parent:
            if child.tag == qname("group"):
                group_id = str(child.get("id") or "")
                walk(child, (*path, group_id))
            elif child.tag == qname("unit"):
                found.append((child, path))

    walk(file_el, ())
    return found


def iter_containers(unit_el: etree._Element) -> list[tuple[str, etree._Element]]:
    """Return ``(kind, element)`` for the ``<segment>``/``<ignorable>`` children of a unit.

    ``kind`` is ``"segment"`` or ``"ignorable"``. Both are ordered in document order; only
    ``segment`` elements become translatable CAT segments.
    """
    out: list[tuple[str, etree._Element]] = []
    for child in unit_el:
        if child.tag == qname("segment"):
            out.append(("segment", child))
        elif child.tag == qname("ignorable"):
            out.append(("ignorable", child))
    return out


def container_kind(el: etree._Element) -> str:
    return "ignorable" if el.tag == qname("ignorable") else "segment"


def child_element(parent: etree._Element, local: str) -> etree._Element | None:
    """First core-namespace child with the given local name (``None`` when absent)."""
    for child in parent:
        if child.tag == qname(local):
            return child
    return None


def child_elements(parent: etree._Element, local: str) -> list[etree._Element]:
    return [child for child in parent if child.tag == qname(local)]


def file_key_for(file_el: etree._Element) -> str:
    """Stable per-file key: the mandatory ``file/@id``."""
    return str(file_el.get("id") or "").strip()


def unit_key_for(file_key: str, unit_el: etree._Element) -> str:
    """Stable per-unit key: file id + mandatory ``unit/@id``."""
    return f"{file_key}#u:{str(unit_el.get('id') or '').strip()}"


def segment_key_for(
    unit_key: str, kind: str, container_el: etree._Element, index: int
) -> str:
    """Stable container key: unit key + ``segment``/``ignorable`` id (or its ordinal).

    ``segment/@id`` is *optional* in XLIFF 2.0, so an id-less container is keyed by its
    document-order ordinal inside the unit — stable for an unchanged skeleton, which is the
    only thing export ever operates on.
    """
    raw_id = str(container_el.get("id") or "").strip()
    tag = "seg" if kind == "segment" else "ign"
    return f"{unit_key}/{tag}:{raw_id or f'@{index}'}"


def attribute_snapshot(
    el: etree._Element, *, exclude: frozenset[str] = frozenset()
) -> dict[str, str]:
    """JSON-safe snapshot of every attribute, preserving document order and Clark names."""
    return {
        str(key): str(value) for key, value in el.attrib.items() if key not in exclude
    }


def foreign_children(parent: etree._Element) -> list[etree._Element]:
    """Non-core-namespace children (module or vendor extensions), in document order."""
    return [
        child
        for child in parent
        if isinstance(child.tag, str) and not is_core_namespace(namespace_of(child.tag))
    ]
