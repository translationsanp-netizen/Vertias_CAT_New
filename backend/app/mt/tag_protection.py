"""Tag-token protection for MT provider connectors (Phase 5, Report §23.1–23.2).

Providers receive masked text only: canonical inline tags (``<g1>``, ``</g1>``,
``<x1/>``, ``<ph1/>``) and literal placeholders (``{var}``, ``%s``) are replaced with
protected tokens before the request and restored afterwards. This:

- prevents providers from stripping or corrupting inline structure;
- keeps protected placeholder text byte-identical end to end;
- lets the orchestrator fail closed (``MT_VALIDATION_FAILED``) when a provider
  mangles, drops, duplicates or invents tokens — output is never "repaired" heuristically.

Token collision policy: if the source text already contains a token-shaped sequence,
masking refuses the request (fail closed) rather than risking ambiguity.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

# Canonical tag grammar — mirrors app.domain.tags._VALID_TAG_RE (documented here so
# masking cannot silently drift from validation).
_TAG_RE = re.compile(r"<(/?)(g\d+|x\d+|ph\d+)(\s*/?)>")

# Literal placeholders — SINGLE source of truth shared by masking and post-provider
# validation: {var}, {{key}}, %s, %d, and positional/addressed forms %1$s, %2$d, %1d.
# Bounded, no spaces/braces inside.
PLACEHOLDER_RE = re.compile(
    r"%\{[^{}\s]{1,64}\}|\{[^{}\s]{1,64}\}|%[0-9]+\$[sd]|%[0-9]+[sd]|%[sd]"
)
_PLACEHOLDER_RE = PLACEHOLDER_RE  # internal alias

# Addressed placeholders carry an explicit index/width number (positional %1$s/%2$d
# and legacy %1d); plain %s/%d are implicitly ordered (printf semantics).
_ADDRESSED_PLACEHOLDER_RE = re.compile(r"%[0-9]+\$?[sd]")
_IMPLICIT_PLACEHOLDER_RE = re.compile(r"%[sd]")

_TOKEN_RE = re.compile(r"\u27e6[TP]\d+\u27e7")


class TagMaskingError(ValueError):
    """Raised when text cannot be masked/unmasked unambiguously (fail closed)."""


@dataclass(frozen=True)
class MaskedText:
    masked: str
    tag_tokens: tuple[str, ...]  # raw tag strings; index == n in ⟦Tn⟧
    placeholder_tokens: tuple[str, ...]  # raw placeholders; index == n in ⟦Pn⟧


def _mask_token(kind: str, index: int) -> str:
    return f"\u27e6{kind}{index}\u27e7"


def mask_for_provider(text: str) -> MaskedText:
    """Replace inline tags and literal placeholders with protected tokens."""
    if _TOKEN_RE.search(text):
        raise TagMaskingError(
            "Source text contains protected-token-shaped sequences and cannot be "
            "masked unambiguously."
        )

    tag_tokens: list[str] = []

    def _tag_sub(match: re.Match[str]) -> str:
        token = _mask_token("T", len(tag_tokens))
        tag_tokens.append(match.group(0))
        return token

    without_tags = _TAG_RE.sub(_tag_sub, text)

    placeholder_tokens: list[str] = []

    def _ph_sub(match: re.Match[str]) -> str:
        token = _mask_token("P", len(placeholder_tokens))
        placeholder_tokens.append(match.group(0))
        return token

    masked = _PLACEHOLDER_RE.sub(_ph_sub, without_tags)
    return MaskedText(
        masked=masked,
        tag_tokens=tuple(tag_tokens),
        placeholder_tokens=tuple(placeholder_tokens),
    )


def restore_from_provider(masked_output: str, original: MaskedText) -> str:
    """Restore protected tokens in provider output.

    - Duplicated in-range tokens all restore, so downstream structural validation
      (``validate_target_tags`` / placeholder QA) observes the count mismatch and
      rejects the suggestion.
    - Dropped in-range tokens restore to nothing; structural validation rejects.
    - Out-of-range / invented tokens (e.g. ``⟦T99⟧``) survive restoration and raise
      here — provider output is never "repaired" heuristically.
    """
    out = masked_output
    for idx, raw in enumerate(original.tag_tokens):
        out = out.replace(_mask_token("T", idx), raw)
    for idx, raw in enumerate(original.placeholder_tokens):
        out = out.replace(_mask_token("P", idx), raw)
    if _TOKEN_RE.search(out):
        raise TagMaskingError("Provider output contains invented protection tokens.")
    return out


def placeholder_tokens(text: str) -> list[str]:
    """All literal placeholder tokens in ``text`` using the shared grammar."""
    return PLACEHOLDER_RE.findall(text)


def find_placeholder_mismatch(source_plain: str, target_plain: str) -> str | None:
    """Structural placeholder comparison after provider round-trip.

    Rules (kept consistent with the masking grammar):
    - Addressed/positional placeholders (``%1$s``, ``%2$d``, ``%1d``): index-addressed,
      so text ORDER is not significant — compared as a multiset (missing, duplicated,
      altered or invented indices are rejected).
    - Implicit ``%s``/``%d``: printf order IS significant — compared as an ordered
      sequence (missing/reordered/altered rejected).
    - Brace placeholders (``{var}``, ``{{key}}``): platform semantics are
      order-insensitive — compared as a sorted multiset (existing CAT behaviour).

    Returns a mismatch-reason string, or ``None`` when the placeholders match.
    """
    src = placeholder_tokens(source_plain)
    tgt = placeholder_tokens(target_plain)

    src_addr = [t for t in src if _ADDRESSED_PLACEHOLDER_RE.fullmatch(t)]
    tgt_addr = [t for t in tgt if _ADDRESSED_PLACEHOLDER_RE.fullmatch(t)]
    if sorted(src_addr) != sorted(tgt_addr):
        return "addressed_placeholder_mismatch"

    src_impl = [t for t in src if _IMPLICIT_PLACEHOLDER_RE.fullmatch(t)]
    tgt_impl = [t for t in tgt if _IMPLICIT_PLACEHOLDER_RE.fullmatch(t)]
    if src_impl != tgt_impl:
        return "implicit_placeholder_order_mismatch"

    src_braces = sorted(t for t in src if t.startswith("{"))
    tgt_braces = sorted(t for t in tgt if t.startswith("{"))
    if src_braces != tgt_braces:
        return "brace_placeholder_mismatch"
    return None


def protection_summary(masked: MaskedText) -> dict[str, int]:
    """Safe (content-free) accounting of what was protected — for logs/usage rows."""
    return {
        "protected_tags": len(masked.tag_tokens),
        "protected_placeholders": len(masked.placeholder_tokens),
    }
