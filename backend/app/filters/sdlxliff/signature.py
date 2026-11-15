"""Structural signatures for SDLXLIFF segments.

A segment's *content signature* is ``(plain text, ordered inline-code descriptors)``. It is
used for three things:

* **change detection** — an untouched Studio target must compare equal to the desired
  translation so a no-op export really is a no-op;
* **structural validation of shipped targets** — a target may only be imported when its
  inline-code multiset (including protected placeholder content) matches its own source
  segment;
* **post-export verification** — the re-parsed output must carry exactly the expected text
  and codes.

Studio comment anchors (``<mrk mtype="x-sdl-comment" sdl:cid="…">``) are *transparent*: they
mark a comment anchor, they are not content-bearing codes, so they contribute their text but
not a code. Terminology and other non-``seg`` ``mrk`` elements are content-bearing and are
treated as ordinary paired codes.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import (
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    parse_tagged_text_to_ast,
)
from app.filters.sdlxliff.dialect import SDL_NS, localname, qname

SegmentSignature = tuple[str, tuple[str, ...]]


def _spec_field(spec: Any, name: str, default: Any = None) -> Any:
    """Read a tag spec field from either a ``TagSpec`` or its serialized dict form."""
    if spec is None:
        return default
    if isinstance(spec, dict):
        return spec.get(name, default)
    return getattr(spec, name, default)


def is_comment_native(native: dict[str, Any]) -> bool:
    """True when a tag spec describes a Studio comment anchor (``mrk`` + ``sdl:cid``)."""
    if str(native.get("xliff_element")) != "mrk":
        return False
    attributes = native.get("attributes") or {}
    mtype = str(attributes.get("mtype") or "").strip().lower()
    return mtype.startswith("x-sdl-comment") or any(
        str(key).startswith(f"{{{SDL_NS}}}") and localname(key) == "cid"
        for key in attributes
    )


def is_comment_mark(el: etree._Element) -> bool:
    """True for Studio comment anchors (``mrk`` with an ``sdl:cid`` or a comment mtype)."""
    if localname(el.tag) != "mrk":
        return False
    mtype = str(el.get("mtype") or "").strip().lower()
    if mtype.startswith("x-sdl-comment"):
        return True
    return el.get(qname(SDL_NS, "cid")) is not None


_CLOSE_TO_OPEN = {"ept": "bpt", "ex": "bx", "et": "it"}


def container_signature(container: etree._Element) -> SegmentSignature:
    """Signature of a live ``<mrk mtype="seg">``/``<target>`` element.

    Delimiter codes are paired exactly like the platform models them: ``bpt``/``ept``,
    ``bx``/``ex`` and ``it``/``et`` collapse into one paired descriptor. A close code without
    a matching opener is recorded as ``unpaired:`` so it can never compare equal to its source.
    """
    text_parts: list[str] = []
    codes: list[str] = []
    stack: list[tuple[str, str]] = []  # (element name, descriptor emitted at open)

    def walk(el: etree._Element) -> None:
        if el.text:
            text_parts.append(el.text)
        for child in el:
            if not isinstance(child.tag, str):
                continue
            name = localname(child.tag)
            if is_comment_mark(child):
                walk(child)  # transparent anchor: keep the text, drop the code
            else:
                attrs = ";".join(
                    f"{localname(k)}={v}" for k, v in sorted(child.attrib.items())
                )
                if name in _CLOSE_TO_OPEN:
                    if stack and stack[-1][0] == _CLOSE_TO_OPEN[name]:
                        stack.pop()
                    else:
                        codes.append(f"unpaired:{name}[{attrs}]")
                elif name == "ph":
                    codes.append(f"ph[{attrs}]text={''.join(child.itertext())}")
                elif name == "x":
                    codes.append(f"x[{attrs}]")
                else:
                    descriptor = f"pair:{name}[{attrs}]"
                    codes.append(descriptor)
                    if name in {"g", "mrk"}:
                        stack.append((name, descriptor))
                        walk(child)
                        stack.pop()
                    else:
                        stack.append((name, descriptor))
            if child.tail:
                text_parts.append(child.tail)

    walk(container)
    return "".join(text_parts), tuple(codes)


def tagged_signature(tagged: str, registry: dict[str, Any]) -> SegmentSignature:
    """Signature of platform tagged text plus its import-time tag registry."""
    ast, issues = parse_tagged_text_to_ast(tagged)
    if ast is None or issues:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_RECONSTRUCTION_FAILED,
            "Invalid inline tag syntax while reading an SDLXLIFF segment.",
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            diagnostics={"tagged_text": tagged[:200]},
        )
    text_parts: list[str] = []
    codes: list[str] = []

    def walk(nodes: list[Any]) -> None:
        for node in nodes:
            if isinstance(node, AstTextNode):
                text_parts.append(node.text)
                continue
            spec = registry.get(node.tag_code)
            native = _spec_field(spec, "native_ref", {}) or {}
            kind = str(native.get("kind") or "")
            if isinstance(node, AstStandaloneNode) and kind in {
                "placeholder",
                "literal_tag_like",
            }:
                text_parts.append(str(_spec_field(spec, "protected_text", "") or ""))
                continue
            attrs = ";".join(
                f"{localname(k)}={v}"
                for k, v in sorted((native.get("attributes") or {}).items())
                if v is not None
            )
            is_comment = is_comment_native(native)
            if isinstance(node, AstPairNode) and is_comment:
                walk(node.children)
                continue
            if isinstance(node, AstStandaloneNode):
                element_name = str(
                    native.get("xliff_element")
                    or ("ph" if getattr(node, "kind", "") == "placeholder" else "x")
                )
                if element_name == "ph":
                    codes.append(
                        f"ph[{attrs}]text={_spec_field(spec, 'protected_text', '') or ''}"
                    )
                else:
                    codes.append(f"x[{attrs}]")
            else:
                element_name = str(native.get("xliff_element") or "g")
                codes.append(f"pair:{element_name}[{attrs}]")
                walk(node.children)

    walk(ast)
    return "".join(text_parts), tuple(codes)


def _code_identity(native: dict[str, Any]) -> tuple[str, str]:
    element = str(native.get("xliff_element") or "")
    xliff_id = native.get("xliff_id")
    return element, str(xliff_id) if xliff_id is not None else ""


def remap_tagged_codes(
    tagged: str,
    *,
    source_registry: dict[str, Any],
    target_registry: dict[str, Any],
    scope_codes: Iterable[str] | None = None,
) -> str | None:
    """Re-express target tagged text using the source segment's tag codes.

    Studio pairs inline codes by ``id``, so the target's code for ``<g id="1">`` is the same
    code as the source's. Platform tag codes are generated per extractor pass, so a carried-over
    target must be remapped onto the source registry before it can be edited and re-exported.

    ``scope_codes`` restricts the lookup to the codes minted while walking **this** segment.
    The registry is unit-scoped (platform tag codes must be unique per node), but Studio code
    ids are only unique per segment, so two segments of one unit may both contain
    ``<g id="1">`` with different attributes. Without a scope, an identity lookup would match
    whichever segment was parsed first and silently attribute another segment's code —
    therefore callers must always pass the segment's own codes, and the function refuses
    (returns ``None``) rather than guessing when the scoped identity is ambiguous.

    Returns ``None`` when a target code has no (unique) source counterpart in scope.
    """
    ast, issues = parse_tagged_text_to_ast(tagged)
    if ast is None or issues:
        return None

    scope = set(scope_codes) if scope_codes is not None else set(source_registry)
    by_identity: dict[tuple[str, str], str] = {}
    ambiguous: set[tuple[str, str]] = set()
    for code in scope:
        spec = source_registry.get(code)
        if spec is None:
            continue
        identity = _code_identity(_spec_field(spec, "native_ref", {}) or {})
        if identity in by_identity:
            # Two codes with the same (element, id) inside one segment: the pairing is
            # ambiguous, so carry-over must fail closed instead of picking one.
            ambiguous.add(identity)
            continue
        by_identity[identity] = code
    for identity in ambiguous:
        by_identity.pop(identity, None)

    mapping: dict[str, str] = {}

    def collect(nodes: list[Any]) -> bool:
        for node in nodes:
            if isinstance(node, AstTextNode):
                continue
            spec = target_registry.get(node.tag_code)
            if spec is None:
                return False
            native = _spec_field(spec, "native_ref", {}) or {}
            if str(native.get("kind") or "") in {"placeholder", "literal_tag_like"}:
                continue  # text-level placeholder: no XML code to remap
            if is_comment_native(native):
                continue  # comment anchor: transparent, preserved by the exporter
            identity = _code_identity(native)
            if identity in ambiguous:
                return False
            source_code = by_identity.get(identity)
            if source_code is None:
                return False
            mapping[node.tag_code] = source_code
            if isinstance(node, AstPairNode) and not collect(node.children):
                return False
        return True

    if not collect(ast):
        return None

    out: list[str] = []

    def render(nodes: list[Any]) -> None:
        for node in nodes:
            if isinstance(node, AstTextNode):
                out.append(node.text)
                continue
            spec = target_registry.get(node.tag_code)
            if spec is not None and is_comment_native(
                _spec_field(spec, "native_ref", {}) or {}
            ):
                # Unwrap the anchor: its text belongs to the segment, its element does not
                # appear in platform tagged text.
                if isinstance(node, AstPairNode):
                    render(node.children)
                continue
            code = mapping.get(node.tag_code, node.tag_code)
            if isinstance(node, AstStandaloneNode):
                out.append(f"<{code}/>")
            else:
                out.append(f"<{code}>")
                render(node.children)
                out.append(f"</{code}>")

    render(ast)
    return "".join(out)


def structural_profile(
    sig: SegmentSignature,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Order-independent structural fingerprint (codes + protected placeholder contents)."""
    _text, codes = sig
    placeholders = tuple(sorted(code for code in codes if code.startswith("ph[")))
    return tuple(sorted(codes)), placeholders


def profiles_match(source_sig: SegmentSignature, target_sig: SegmentSignature) -> bool:
    return structural_profile(source_sig) == structural_profile(target_sig)
