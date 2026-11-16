"""Phrase/Memsource MXLIFF inline marks: tokenisation to platform tags and faithful re-emission.

MXLIFF has an unusual — and decisive — inline model. Phrase does **not** write the XLIFF inline
elements (``<g>``, ``<x>``, ``<bpt>``, ``<ept>``): the marks live as plain-text tokens inside
``<source>``/``<target>`` and their real content (embedded markup, variables, processing
instructions of the authoring format) is stored separately, one ``<m:mark>`` per numeric id in
``<m:tunit-metadata>`` (source side) or ``<m:tunit-target-metadata>`` (target side):

* ``{1}`` — a standalone mark, id ``1``;
* ``{2>translatable<2}`` — a paired mark whose content **is** translatable text;
* ``{i>…<i}`` — a paired mark with a *letter* id (intrinsic formatting such as ``b``/``i``/``u``/
  ``j``); letter ids have no ``m:mark`` entry at all;
* ``{var}``, ``{{var}}``, ``%s``, ICU messages … are ordinary format placeholders and are protected
  as ``<phN/>``.

Two properties matter for a lossless round trip:

1. token identity is the vendor id, never the position — a translator may reorder marks legally, and
   the id is what ``m:tunit-metadata`` describes;
2. marks are *flat, independent* markers (``{2>`` and ``<2}`` are separate tokens), so the notation
   can express sequences that do not nest. Nested marks are supported; crossed/unpaired/duplicated
   markers are ambiguous and fail closed instead of being flattened.

Platform tag codes derive from the token order in the source (``g1``, ``x1``, ``g2`` …) and the
registry keeps the vendor id in ``native_ref``, so export re-emits the original ``{n}`` / ``{n>…<n}``
spelling exactly.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from app.domain.tags import (
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    TagSpec,
    parse_tagged_text_to_ast,
)
from app.filters.base import UNIVERSAL_PLACEHOLDER_RE

# Literal CAT-tag lookalikes inside document text (mirrors ``base._LITERAL_CAT_TAG_COLLISION_RE``).
_LITERAL_TAG_RE = re.compile(r"</?(?:g|x|ph)\d*[^>]*>|</?(?:g|x|ph)\b[^>]*", re.IGNORECASE)

# MXLIFF mark tokens. Group 1 = paired opener id, 2 = paired closer id, 3 = standalone id.
# Standalone letter ids are restricted to the intrinsic-formatting ids Phrase documents
# (`b`/`B`/`i`/`I`/`u`/`U`/`j`), so ordinary prose like `{a}` in a segment is not swallowed.
_MARKER_RE = re.compile(
    r"\{(\d{1,9}|[A-Za-z])>"
    r"|<(\d{1,9}|[A-Za-z])\}"
    r"|\{(\d{1,9}|[bBiIuUjJ])\}",
)

SUPPORTED_INLINE_SUMMARY = (
    "text marks {n} (standalone) and {n>…<n} (paired, numeric or single-letter ids)"
)


class MxInlineError(Exception):
    """Typed inline failure; callers map it onto their own diagnostic.

    ``kind`` is ``"unsupported"`` (a construct this filter refuses to model) or ``"malformed"``
    (an unbalanced/crossed/duplicated token sequence).
    """

    def __init__(self, kind: str, reason: str, detail: dict[str, Any] | None = None) -> None:
        self.kind = kind
        self.reason = reason
        self.detail = detail or {}
        super().__init__(f"{kind}:{reason}")


@dataclass
class MxInlineExtraction:
    """Result of tokenising one ``<source>``/``<target>`` text node."""

    tagged: str
    registry: dict[str, TagSpec] = field(default_factory=dict)
    token_ids: list[str] = field(default_factory=list)
    placeholder_raws: list[str] = field(default_factory=list)
    pair_count: int = 0
    standalone_count: int = 0

    @property
    def token_multiset(self) -> tuple[str, ...]:
        """Order-independent token fingerprint used for source/target compatibility."""
        return tuple(sorted(self.token_ids))

    @property
    def placeholder_multiset(self) -> tuple[str, ...]:
        return tuple(sorted(self.placeholder_raws))


def _spec_native(spec: Any) -> dict[str, Any]:
    if isinstance(spec, dict):
        native = spec.get("native_ref") or {}
        return native if isinstance(native, dict) else {}
    native = getattr(spec, "native_ref", None) or {}
    return native if isinstance(native, dict) else {}


def _spec_protected(spec: Any) -> str:
    if isinstance(spec, dict):
        return str(spec.get("protected_text") or "")
    return str(getattr(spec, "protected_text", None) or "")


class _Minter:
    """Assigns platform tag codes to MXLIFF mark ids, optionally reusing a source registry."""

    def __init__(self, reuse_registry: dict[str, Any] | None) -> None:
        self.registry: dict[str, TagSpec] = {}
        self.pair_code_by_id: dict[str, str] = {}
        self.standalone_code_by_id: dict[str, str] = {}
        self._ph_pool: dict[str, deque[str]] = {}
        self._next_g = 1
        self._next_x = 1
        self._next_ph = 1
        if not reuse_registry:
            return
        for code, spec in reuse_registry.items():
            native = _spec_native(spec)
            kind = str(native.get("kind") or "")
            mx_id = str(native.get("mx_id") or "")
            number = int("".join(ch for ch in str(code) if ch.isdigit()) or 0)
            if kind == "mx_pair" and mx_id:
                self.pair_code_by_id[mx_id] = str(code)
                self._next_g = max(self._next_g, number + 1)
            elif kind == "mx_standalone" and mx_id:
                self.standalone_code_by_id[mx_id] = str(code)
                self._next_x = max(self._next_x, number + 1)
            elif kind in {"placeholder", "literal_tag_like"}:
                raw = _spec_protected(spec) or str(native.get("raw") or "")
                if raw:
                    self._ph_pool.setdefault(raw, deque()).append(str(code))
                self._next_ph = max(self._next_ph, number + 1)

    def pair_code(self, mx_id: str) -> str:
        existing = self.pair_code_by_id.get(mx_id)
        if existing:
            return existing
        code = f"g{self._next_g}"
        self._next_g += 1
        self.pair_code_by_id[mx_id] = code
        return code

    def standalone_code(self, mx_id: str) -> str:
        existing = self.standalone_code_by_id.get(mx_id)
        if existing:
            return existing
        code = f"x{self._next_x}"
        self._next_x += 1
        self.standalone_code_by_id[mx_id] = code
        return code

    def placeholder_code(self, raw: str) -> str:
        pool = self._ph_pool.get(raw)
        if pool:
            return pool.popleft()
        code = f"ph{self._next_ph}"
        self._next_ph += 1
        return code


def _placeholder_matches(chunk: str) -> list[tuple[int, int, str]]:
    """Non-overlapping placeholder spans, earliest/longest first (deterministic)."""
    candidates = sorted(
        [(m.start(), m.end(), m.group(0)) for m in UNIVERSAL_PLACEHOLDER_RE.finditer(chunk)]
        + [(m.start(), m.end(), m.group(0)) for m in _LITERAL_TAG_RE.finditer(chunk)]
    )
    out: list[tuple[int, int, str]] = []
    pos = 0
    for start, end, raw in candidates:
        if start < pos:
            continue
        out.append((start, end, raw))
        pos = end
    return out


def tokenize_segment_text(
    raw_text: str,
    *,
    reuse_registry: dict[str, Any] | None = None,
    unit_id: str = "",
) -> MxInlineExtraction:
    """Tokenise one ``<source>``/``<target>`` text node into canonical platform tagged text.

    ``reuse_registry`` reuses an already-built (source) registry so a carried-over target is
    expressed on the *same* platform codes as its source segment.
    """
    minter = _Minter(reuse_registry)
    parts: list[str] = []
    result = MxInlineExtraction(tagged="")
    open_stack: list[str] = []

    def add_chunk(chunk: str) -> None:
        if not chunk:
            return
        pos = 0
        for start, end, raw in _placeholder_matches(chunk):
            if start > pos:
                parts.append(chunk[pos:start])
            code = minter.placeholder_code(raw)
            minter.registry[code] = TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label=raw[:32],
                native_ref={"kind": "placeholder", "raw": raw},
                protected_text=raw,
            )
            parts.append(f"<{code}/>")
            result.placeholder_raws.append(raw)
            pos = end
        if pos < len(chunk):
            parts.append(chunk[pos:])

    pos = 0
    for match in _MARKER_RE.finditer(raw_text):
        add_chunk(raw_text[pos : match.start()])
        pos = match.end()
        opener, closer, standalone = match.group(1), match.group(2), match.group(3)
        if opener is not None:
            if opener in open_stack:
                raise MxInlineError(
                    "malformed",
                    "repeated_open_mark",
                    {"mark_id": opener, "unit_id": unit_id, "open_marks": list(open_stack)},
                )
            if reuse_registry is not None and opener not in minter.pair_code_by_id:
                raise MxInlineError(
                    "unsupported",
                    "unknown_mark_id",
                    {"mark_id": opener, "unit_id": unit_id},
                )
            code = minter.pair_code(opener)
            minter.registry[code] = TagSpec(
                tag_code=code,
                kind="open",
                pair_code=code,
                display_label=f"{{{opener}>",
                native_ref={
                    "kind": "mx_pair",
                    "mx_id": opener,
                    "intrinsic": opener.isalpha(),
                },
            )
            parts.append(f"<{code}>")
            open_stack.append(opener)
            result.pair_count += 1
            result.token_ids.append(f"p:{opener}")
            continue
        if closer is not None:
            if not open_stack or open_stack[-1] != closer:
                raise MxInlineError(
                    "malformed",
                    "crossed_or_unpaired_close",
                    {
                        "mark_id": closer,
                        "open_marks": list(open_stack),
                        "unit_id": unit_id,
                    },
                )
            open_stack.pop()
            parts.append(f"</{minter.pair_code(closer)}>")
            continue
        assert standalone is not None
        if standalone in open_stack:
            raise MxInlineError(
                "malformed",
                "standalone_use_of_open_mark",
                {"mark_id": standalone, "unit_id": unit_id},
            )
        if reuse_registry is not None and standalone not in minter.standalone_code_by_id:
            raise MxInlineError(
                "unsupported",
                "unknown_mark_id",
                {"mark_id": standalone, "unit_id": unit_id},
            )
        code = minter.standalone_code(standalone)
        minter.registry[code] = TagSpec(
            tag_code=code,
            kind="standalone",
            pair_code=None,
            display_label=f"{{{standalone}}}",
            native_ref={
                "kind": "mx_standalone",
                "mx_id": standalone,
                "intrinsic": standalone.isalpha(),
            },
        )
        parts.append(f"<{code}/>")
        result.standalone_count += 1
        result.token_ids.append(f"x:{standalone}")
    add_chunk(raw_text[pos:])

    if open_stack:
        raise MxInlineError(
            "malformed",
            "unclosed_pair",
            {"open_marks": list(open_stack), "unit_id": unit_id},
        )

    result.tagged = "".join(parts)
    result.registry = minter.registry
    return result


def _render_nodes(nodes: list[Any], registry: dict[str, Any], unit_id: str) -> str:
    parts: list[str] = []
    for node in nodes:
        if isinstance(node, AstTextNode):
            parts.append(node.text)
            continue
        code = str(getattr(node, "tag_code", ""))
        spec = registry.get(code)
        if spec is None:
            raise MxInlineError(
                "unsupported",
                "unknown_tag_code",
                {"tag_code": code, "unit_id": unit_id},
            )
        native = _spec_native(spec)
        kind = str(native.get("kind") or "")
        if isinstance(node, AstPairNode):
            if kind != "mx_pair":
                raise MxInlineError(
                    "unsupported",
                    "pair_expected",
                    {"tag_code": code, "unit_id": unit_id, "native_kind": kind},
                )
            mx_id = str(native.get("mx_id") or "")
            parts.append(f"{{{mx_id}>")
            parts.append(_render_nodes(node.children, registry, unit_id))
            parts.append(f"<{mx_id}}}")
            continue
        assert isinstance(node, AstStandaloneNode)
        if kind == "mx_standalone":
            parts.append(f"{{{native.get('mx_id')}}}")
        elif kind in {"placeholder", "literal_tag_like"}:
            raw = _spec_protected(spec) or str(native.get("raw") or "")
            if not raw:
                raise MxInlineError(
                    "unsupported",
                    "placeholder_without_text",
                    {"tag_code": code, "unit_id": unit_id},
                )
            parts.append(raw)
        else:
            raise MxInlineError(
                "unsupported",
                "unsupported_tag_kind",
                {"tag_code": code, "unit_id": unit_id, "native_kind": kind},
            )
    return "".join(parts)


def render_segment_text(
    tagged_text: str, registry: dict[str, Any], *, unit_id: str = ""
) -> str:
    """Render platform tagged text back to the MXLIFF ``<source>``/``<target>`` text form."""
    ast, issues = parse_tagged_text_to_ast(tagged_text)
    if ast is None or issues:
        raise MxInlineError(
            "malformed",
            "invalid_tag_syntax",
            {
                "unit_id": unit_id,
                "issues": [issue.rule_id for issue in issues][:10],
                "tagged_text": tagged_text[:200],
            },
        )
    return _render_nodes(ast, registry, unit_id)


__all__ = [
    "SUPPORTED_INLINE_SUMMARY",
    "MxInlineError",
    "MxInlineExtraction",
    "render_segment_text",
    "tokenize_segment_text",
]
