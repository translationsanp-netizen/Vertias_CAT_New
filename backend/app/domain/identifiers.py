"""Deterministic identifiers, locale utilities, and text normalization rules.

Implements Report §12.2, §14.2, §16.1, §19.2, and §28.1.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

# RTL primary language subtags per BCP 47 (including Pashto, Dari/Persian, Arabic, Urdu, Hebrew)
_RTL_PRIMARY_SUBTAGS = {"ar", "fa", "prs", "ps", "ur", "he", "yi", "ckb", "sd", "ug", "dv"}

_WHITESPACE_RE = re.compile(r"\s+")
_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_WORD_TOKEN_RE = re.compile(r"[\w\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]+", re.UNICODE)

# Arabic / Persian / Pashto character equivalence map for search & terminology matching ONLY.
# Stored display text is NEVER mutated by this map (Report §14.2, §19.2).
_ARABIC_PERSIAN_VARIANT_MAP = str.maketrans(
    {
        "\u0643": "\u06a9",  # Arabic Kaf ك -> Persian/Dari/Pashto Keheh ک
        "\u064a": "\u06cc",  # Arabic Yeh ي -> Farsi Yeh ی
        "\u0649": "\u06cc",  # Alef Maksura ى -> Farsi Yeh ی
        "\u06c0": "\u0647",  # Heh with Yeh above -> Heh
        "\u0629": "\u0647",  # Teh Marbuta ة -> Heh ه (for cross-variant lookup)
        "\u0660": "0",
        "\u0661": "1",
        "\u0662": "2",
        "\u0663": "3",
        "\u0664": "4",
        "\u0665": "5",
        "\u0666": "6",
        "\u0667": "7",
        "\u0668": "8",
        "\u0669": "9",
        "\u06f0": "0",
        "\u06f1": "1",
        "\u06f2": "2",
        "\u06f3": "3",
        "\u06f4": "4",
        "\u06f5": "5",
        "\u06f6": "6",
        "\u06f7": "7",
        "\u06f8": "8",
        "\u06f9": "9",
    }
)

# Arabic tatweel & optional harakat diacritics stripped ONLY in normalized comparison copy
_ARABIC_DIACRITICS_RE = re.compile(r"[\u0640\u064b-\u065f\u0670]")


def canonicalize_bcp47(locale: str) -> str:
    """Normalize BCP 47 tag formatting while preserving distinct subtags (e.g. ps-AF, fa-AF, prs)."""
    cleaned = locale.strip().replace("_", "-")
    parts = [p for p in cleaned.split("-") if p]
    if not parts:
        return "und"
    out = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 2 and part.isalpha():
            out.append(part.upper())
        elif len(part) == 4 and part.isalpha():
            out.append(part.title())
        else:
            out.append(part.lower())
    return "-".join(out)


def primary_language_subtag(locale: str) -> str:
    return canonicalize_bcp47(locale).split("-")[0].lower()


def locales_compatible(locale_a: str, locale_b: str) -> bool:
    """Check exact BCP 47 match or shared primary subtag (with fa/prs Dari compatibility)."""
    ca = canonicalize_bcp47(locale_a).lower()
    cb = canonicalize_bcp47(locale_b).lower()
    if ca == cb:
        return True
    pa = ca.split("-")[0]
    pb = cb.split("-")[0]
    if pa == pb:
        return True
    # Dari may be tagged fa-AF or prs / prs-AF in TMX/TBX files (Report §16.1)
    if {pa, pb} == {"fa", "prs"} and ("af" in ca.split("-") or "af" in cb.split("-") or "prs" in {pa, pb}):
        return True
    return False


def is_rtl_locale(locale: str) -> bool:
    return primary_language_subtag(locale) in _RTL_PRIMARY_SUBTAGS


def normalize_for_matching(plain_text: str, locale: str = "und") -> str:
    """Conservative normalization for TM/segment comparison copy (Report §14.2).

    Preserves numbers, words, and punctuation meaning while normalizing Unicode NFC,
    non-breaking spaces, whitespace runs, case, and Arabic/Persian/Pashto script variants.
    """
    txt = unicodedata.normalize("NFC", plain_text)
    txt = txt.replace("\u00a0", " ")
    # Normalize ZWNJ runs to single space in comparison copy so ZWNJ vs space variants match
    txt = txt.replace("\u200c", " ")
    lang = primary_language_subtag(locale)
    if lang in {"ar", "fa", "prs", "ps", "ur", "ckb"}:
        txt = _ARABIC_DIACRITICS_RE.sub("", txt)
        txt = txt.translate(_ARABIC_PERSIAN_VARIANT_MAP)
    else:
        txt = txt.translate(_ARABIC_PERSIAN_VARIANT_MAP)
    txt = _WHITESPACE_RE.sub(" ", txt).strip().casefold()
    return txt


def compute_source_hash(source_norm: str) -> str:
    return hashlib.sha256(source_norm.encode("utf-8")).hexdigest()


def compute_context_hash(
    source_norm: str,
    prev_source_norm: str | None,
    next_source_norm: str | None,
    structural_context: str = "",
) -> str:
    payload = "\x1f".join(
        [
            prev_source_norm or "^START^",
            source_norm,
            next_source_norm or "$END$",
            structural_context,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_natural_key(
    part_name: str,
    structural_path: str,
    ordinal_in_node: int,
    segmentation_profile_version: str,
) -> str:
    """Stable segment identity independent of mutable array indices (Report §28.1)."""
    raw = f"{part_name}|{structural_path}|{ordinal_in_node}|{segmentation_profile_version}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def count_words_and_chars(plain_text: str) -> tuple[int, int]:
    stripped = plain_text.strip()
    if not stripped:
        return 0, 0
    cjk_chars = len(_CJK_CHAR_RE.findall(stripped))
    non_cjk = _CJK_CHAR_RE.sub(" ", stripped)
    words = len(_WORD_TOKEN_RE.findall(non_cjk)) + cjk_chars
    return words, len(stripped)
