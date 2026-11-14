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

# Literal placeholders: {var}, {{key}}, %s, %d, %1$s — bounded, no spaces/braces inside.
_PLACEHOLDER_RE = re.compile(r"\{[^{}\s]{1,64}\}|%[0-9]+[sd]|%[sd]")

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


def protection_summary(masked: MaskedText) -> dict[str, int]:
    """Safe (content-free) accounting of what was protected — for logs/usage rows."""
    return {
        "protected_tags": len(masked.tag_tokens),
        "protected_placeholders": len(masked.placeholder_tokens),
    }
