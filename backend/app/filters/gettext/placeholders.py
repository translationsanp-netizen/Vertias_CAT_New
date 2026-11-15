"""Placeholder identity mapping for gettext catalog values.

A gettext ``msgid`` and its ``msgstr`` are plain strings, so protected tokens are textual
(``%s``, ``%1$d``, ``{0}``, ``{name}``, ``<b>`` …). Translators legitimately **reorder**
them ("``%d of %s``" -> "``%s از %d``"), which means a naively re-tagged target would
carry codes in a different order than the node's tag registry and render the wrong
placeholder on export.

`remap_slot_target` therefore maps each target token back onto the *source* registry codes
by matching protected token identity, consuming source codes in document order:

- every source token of the slot must be preserved exactly once (no drops, no duplicates),
- every target token must correspond to one of them (no invented placeholders),
- paired inline tags keep open/close pairing,
- identical duplicate tokens (two ``%s``) map in order, which is unambiguous because their
  rendering is identical.

Any mismatch returns a reason string; the caller then leaves the file's ``msgstr``
untouched instead of importing a translation that would corrupt placeholders.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from app.domain.tags import TagSpec, parse_tagged_text_to_ast, validate_target_tags
from app.filters.base import build_segment_tag_specs

_TAG_TOKEN_RE = re.compile(r"<(?P<slash>/?)(?P<code>g\d+|x\d+|ph\d+)(?P<tail>\s*/?)>")


def _spec_identity(spec: TagSpec) -> tuple[str, str]:
    """Stable identity of a protected token, independent of its allocated code."""
    native = spec.native_ref or {}
    if spec.kind == "placeholder":
        return ("ph", str(spec.protected_text or native.get("raw") or ""))
    if spec.kind == "standalone":
        return ("x", str(native.get("raw") or spec.display_label or ""))
    # paired inline tag: identity is its literal open/close markup
    return (
        "g",
        f"{native.get('open_raw') or spec.display_label}|{native.get('close_raw') or ''}",
    )


def _slot_tokens(tagged: str, registry: dict[str, Any]) -> list[tuple[str, tuple[str, str]]]:
    """Ordered (code, identity) list for the tokens of one tagged string."""
    out: list[tuple[str, tuple[str, str]]] = []
    for match in _TAG_TOKEN_RE.finditer(tagged):
        if match.group("slash"):
            continue  # closing tag shares the pair's identity/code
        code = match.group("code")
        spec = registry.get(code)
        if spec is None:
            out.append((code, ("unknown", code)))
            continue
        out.append((code, _spec_identity(spec)))
    return out


def remap_slot_target(
    source_tagged: str,
    target_tagged: str,
    source_registry: dict[str, Any],
    target_registry: dict[str, Any],
) -> tuple[str | None, str]:
    """Map a re-tagged target onto the slot's source codes.

    Returns ``(remapped_tagged, "")`` on success or ``(None, reason)`` when the target does
    not preserve the slot's protected tokens.
    """
    if parse_tagged_text_to_ast(target_tagged)[0] is None or parse_tagged_text_to_ast(
        target_tagged
    )[1]:
        return None, "invalid_inline_markup"

    source_tokens = _slot_tokens(source_tagged, source_registry)
    if any(identity[0] == "unknown" for _code, identity in source_tokens):
        return None, "unknown_source_token"
    available: dict[tuple[str, str], list[str]] = defaultdict(list)
    for code, identity in source_tokens:
        available[identity].append(code)

    target_tokens = _slot_tokens(target_tagged, target_registry)
    mapping: dict[str, str] = {}
    for code, identity in target_tokens:
        if identity[0] == "unknown":
            return None, "unknown_target_token"
        queue = available.get(identity)
        if not queue:
            return None, "invented_or_duplicated_token"
        mapping[code] = queue.pop(0)

    leftovers = [codes for codes in available.values() if codes]
    if leftovers:
        return None, "missing_token"

    def _rewrite(match: re.Match[str]) -> str:
        code = match.group("code")
        mapped = mapping.get(code)
        if mapped is None:
            return match.group(0)
        return f"<{match.group('slash')}{mapped}{match.group('tail')}>"

    remapped = _TAG_TOKEN_RE.sub(_rewrite, target_tagged)

    ast, issues = parse_tagged_text_to_ast(remapped)
    if ast is None or issues:
        return None, "invalid_inline_markup"
    problems = [
        issue
        for issue in validate_target_tags(
            build_segment_tag_specs(source_tagged, source_registry), remapped
        )
        if issue.severity == "error"
    ]
    if problems:
        return None, "inline_tag_mismatch"
    return remapped, ""


__all__ = ["remap_slot_target"]
