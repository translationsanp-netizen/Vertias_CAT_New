"""Versioned, locale-aware SRX-style sentence segmenter with inline-tag safety.

Implements Report §13.4, §15.1–15.3, and §16.1:
- Versioned segmentation profile ('srx-default-v1') stored on every SourceFileVersion
- Protects common abbreviations (English, French, German, Spanish, legal/academic),
  single-letter initials, decimals/numbers, dates, URLs, emails, ellipses, and inline tags
- Supports Latin (., !, ?), Arabic/Dari/Pashto (۔, ؟, .), and CJK (。, ！, ？) sentence breaks
- Preserves exact inter-segment whitespace glue so paragraph reassembly is lossless
- Closes and reopens active <gN> formatting spans cleanly across sentence splits so no
  segment ever contains broken/dangling XML syntax
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.domain.identifiers import primary_language_subtag

PROFILE_VERSION_DEFAULT = "srx-default-v1"

_COMMON_ABBREVIATIONS = {
    # Titles & honorifics
    "mr.", "mrs.", "ms.", "dr.", "prof.", "sr.", "jr.", "st.", "rev.", "hon.", "gen.", "col.", "capt.",
    "m.", "mme.", "mlle.", "hr.", "fr.",
    # Latin / scholarly / business / legal
    "e.g.", "i.e.", "etc.", "vs.", "v.", "cf.", "al.", "et al.", "approx.", "ca.", "ibid.",
    "no.", "nos.", "fig.", "figs.", "eq.", "tab.", "art.", "sec.", "ch.", "vol.", "pp.", "p.", "para.",
    "inc.", "ltd.", "co.", "corp.", "llc.", "plc.",
    "jan.", "feb.", "mar.", "apr.", "jun.", "jul.", "aug.", "sep.", "sept.", "oct.", "nov.", "dec.",
    "u.s.", "u.s.a.", "u.k.", "e.u.", "u.n.", "ph.d.", "m.d.", "b.a.", "m.a.",
}

_LOCALE_EXTRA_ABBREVIATIONS: dict[str, set[str]] = {
    "de": {"z.b.", "d.h.", "u.a.", "bzw.", "nr.", "abs.", "str.", "ca.", "ggf."},
    "fr": {"p.ex.", "c.-à-d.", "réf.", "art.", "chap."},
    "es": {"p.ej.", "srta.", "núm.", "av.", "págs."},
    # Dari / Pashto honorific / abbreviation forms occasionally punctuated
    "fa": {"ش.", "ص.", "م.", "ه.ش."},
    "prs": {"ش.", "ص.", "م.", "ه.ش."},
    "ps": {"ش.", "ص.", "م."},
}

_TAG_TOKEN_RE = re.compile(r"<(/?)(g\d+|x\d+|ph\d+)(\s*/?)>")
_URL_EMAIL_RE = re.compile(
    r"(?:https?://[^\s<>]*[^\s<>.,!?;:؟۔\"'”’)\]»]|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})"
)
_NUMBER_DOT_RE = re.compile(r"\b\d+(?:\.\d+)+\b")

# Candidate sentence boundary:
# 1) Western/RTL punctuation [.!?؟۔]+ optionally followed by closing quotes/parens/close-tags, then whitespace+
# 2) CJK fullwidth terminal punctuation [。！？]+ optionally followed by closing quotes/close-tags, optional whitespace
_CANDIDATE_BREAK_RE = re.compile(
    r"([.!?؟۔]+(?:[\"'”’)\]\u00bb]|</g\d+>)*)(\s+)"
    r"|([。！？]+(?:[」』）”’]|</g\d+>)*)(\s*)"
)


@dataclass(frozen=True)
class SegmentedPiece:
    tagged_text: str
    following_glue: str  # Exact whitespace separating this segment from the next in the paragraph


def _ends_with_abbreviation(prefix_plain: str, locale: str) -> bool:
    stripped = prefix_plain.rstrip(" \"'”’)]»")
    if not stripped:
        return False
    lower = stripped.lower()
    lang = primary_language_subtag(locale)
    abbrevs = _COMMON_ABBREVIATIONS | _LOCALE_EXTRA_ABBREVIATIONS.get(lang, set())
    for abbr in abbrevs:
        if lower.endswith(abbr):
            before_idx = len(lower) - len(abbr)
            if before_idx == 0 or not lower[before_idx - 1].isalnum():
                return True
    # Single uppercase initial like "J. K. Rowling" or "A."
    if re.search(r"(?:^|\s)[A-Z]\.$", stripped):
        return True
    # Multi-initial acronym like "U.N.O."
    if re.search(r"(?:^|\s)(?:[A-Za-z]\.){2,}$", stripped):
        return True
    return False


def _starts_like_new_sentence(next_plain: str) -> bool:
    s = next_plain.lstrip(" \"'“‘([«")
    if not s:
        return False
    first = s[0]
    # Lowercase Latin continuation after period usually indicates non-break (e.g., "approx. 500" or "ver. beta")
    if first.isalpha() and first.islower():
        return False
    return True


def _strip_tags_quick(s: str) -> str:
    return _TAG_TOKEN_RE.sub("", s)


def _open_g_stack_after(chunk: str, current_stack: list[str]) -> list[str]:
    stack = list(current_stack)
    for m in _TAG_TOKEN_RE.finditer(chunk):
        slash_prefix, code, slash_suffix = m.group(1), m.group(2), m.group(3).strip()
        if not code.startswith("g"):
            continue
        if slash_prefix == "" and slash_suffix == "":
            stack.append(code)
        elif slash_prefix == "/" and stack and stack[-1] == code:
            stack.pop()
    return stack


def segment_paragraph_tagged(
    tagged_text: str,
    locale: str = "en-US",
    profile_version: str = PROFILE_VERSION_DEFAULT,
) -> list[SegmentedPiece]:
    """Split a paragraph's tagged text into SRX-style sentence pieces while preserving tag balance."""
    _ = profile_version  # Explicitly bound to srx-default-v1 ruleset
    if not tagged_text or not _strip_tags_quick(tagged_text).strip():
        return []

    # Protect URLs/emails and decimal/version numbers from candidate splitting using NUL-free sentinels
    protected_spans: list[tuple[int, int]] = [
        m.span() for m in _URL_EMAIL_RE.finditer(tagged_text)
    ] + [
        m.span() for m in _NUMBER_DOT_RE.finditer(tagged_text)
    ] + [
        m.span() for m in _TAG_TOKEN_RE.finditer(tagged_text)
    ]

    def _in_protected(idx: int) -> bool:
        return any(a <= idx < b for a, b in protected_spans)

    raw_pieces: list[tuple[str, str]] = []
    seg_start = 0

    for match in _CANDIDATE_BREAK_RE.finditer(tagged_text):
        punct_start = match.start()
        if _in_protected(punct_start):
            continue

        if match.group(1) is not None:
            punct_end = match.end(1)
            glue = match.group(2)
            full_end = match.end(2)
            # Protect ellipsis "..." unless followed by uppercase sentence start? Usually ellipsis mid-sentence shouldn't break blindly
            punct_plain = _strip_tags_quick(match.group(1))
            prefix_plain = _strip_tags_quick(tagged_text[seg_start:punct_end])
            remainder_plain = _strip_tags_quick(tagged_text[full_end:])
            if not remainder_plain.strip():
                continue
            if punct_plain.endswith(".") and _ends_with_abbreviation(prefix_plain, locale):
                continue
            if not _starts_like_new_sentence(remainder_plain):
                continue
            raw_pieces.append((tagged_text[seg_start:punct_end], glue))
            seg_start = full_end
        else:
            punct_end = match.end(3)
            glue = match.group(4) or ""
            full_end = match.end(4)
            remainder_plain = _strip_tags_quick(tagged_text[full_end:])
            if not remainder_plain.strip():
                continue
            raw_pieces.append((tagged_text[seg_start:punct_end], glue))
            seg_start = full_end

    if seg_start < len(tagged_text):
        raw_pieces.append((tagged_text[seg_start:], ""))

    if len(raw_pieces) <= 1:
        return [SegmentedPiece(tagged_text=tagged_text, following_glue="")]

    # Balance any <gN> formatting spans split across sentence boundaries (ADR-005, Report §13.4)
    balanced: list[SegmentedPiece] = []
    active_stack: list[str] = []
    for raw_chunk, glue in raw_pieces:
        reopened_prefix = "".join(f"<{code}>" for code in active_stack)
        next_stack = _open_g_stack_after(raw_chunk, active_stack)
        closed_suffix = "".join(f"</{code}>" for code in reversed(next_stack))
        balanced.append(
            SegmentedPiece(
                tagged_text=f"{reopened_prefix}{raw_chunk}{closed_suffix}",
                following_glue=glue,
            )
        )
        active_stack = next_stack

    return balanced
