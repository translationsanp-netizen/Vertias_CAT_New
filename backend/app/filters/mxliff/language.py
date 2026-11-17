"""MXLIFF export-time target-language integrity gate.

Phrase's ``<file target-language="…">`` is the declaration that tells Phrase which language the
``<target>`` content of that file is in. Exporting VeritasCAT translations into a file that
declares a *different* target language would produce a bilingual deliverable Phrase would accept
as, say, French while it actually contains Italian — the exact class of silent corruption the
whole filter is designed to refuse.

Import already declines to carry over shipped targets when the declared language does not match the
project (``parser.py``); this module applies the same rule to the **export** side, where the
authoritative language comes from the project/version locale, never from a filename or from the
document itself.

Rules (all verified against the MXLIFF/XLIFF 1.2 model — ``target-language`` is a required XLIFF
1.2 ``file`` attribute, and Phrase always writes it):

1. Every ``<file>`` must declare a usable ``target-language``; a missing, empty or syntactically
   invalid declaration cannot establish the intended language, so the export fails closed.
2. Every declared ``target-language`` must equal the authoritative export target locale (canonical
   BCP 47 comparison through the platform's single locale utility). A mixed-language package is
   refused: this filter models one project locale per document, and nothing in the platform
   validates per-file target locales.
3. Language declarations are **never rewritten** to make validation pass; they are re-verified
   unchanged after reconstruction.

Both the byte-identical no-op path and the rewritten path run the same gate, so a no-op export
cannot bypass it.
"""

from __future__ import annotations

import re
from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47
from app.filters.mxliff.dialect import file_key, iter_files

# ── BCP 47 (RFC 5646) validation: raw structure first, then syntax, then usability ───────────
#
# Three different questions are answered separately here, because conflating them produced a real
# defect in an earlier revision of this module:
#
#   1. **Raw structure** — is the *original* attribute value well-formed as a tag? The platform
#      canonicalizer (`app.domain.identifiers.canonicalize_bcp47`) normalises case and separators and
#      **drops empty subtags**, so `it-`, `-it` and `it--IT` canonicalise to `it` / `it-IT` and passed
#      a check made only on the canonical form. The raw value is therefore validated *before* any
#      normalisation; the canonicalizer stays the single normaliser and is unchanged.
#   2. **Syntax** — does the normalised tag match a BCP 47 production? RFC 5646 §2.1 defines three:
#      `langtag`, `privateuse` and `grandfathered`. All three are *syntactically valid*.
#   3. **Usability for this filter** — a syntactically valid tag can still be refused by policy:
#      registered **grandfathered** tags (`i-klingon`, `en-GB-oed`), **extlang** forms (`zh-cmn-Hans`)
#      whose registration cannot be verified without a subtag registry, **private-use-only** tags
#      (`x-private`) and `und` (undetermined) all cannot serve as a verified target-language
#      declaration here.
#
# The vocabulary the diagnostics use:
#
#   BCP47_VALID             usable target-language declaration.
#   BCP47_INVALID_SYNTAX    not well-formed BCP 47: bad separators, bad subtag shape, duplicates.
#   BCP47_UNSUPPORTED_FORM  well-formed BCP 47 this filter deliberately refuses (grandfathered,
#                           extlang). A policy refusal — **not** a malformed tag.
#   BCP47_UNUSABLE_TARGET   well-formed BCP 47 that cannot identify a specific target language
#                           (`und`, private-use-only).

BCP47_VALID = "valid"
BCP47_INVALID_SYNTAX = "invalid_syntax"
BCP47_UNSUPPORTED_FORM = "unsupported_form"
BCP47_UNUSABLE_TARGET = "unusable_target"

_SEPARATORS = "-_"
_ALNUM_RE = re.compile(r"^[A-Za-z0-9]+$")

# ISO 639-2 codes that are syntactically valid language subtags but do not identify one language.
_NON_IDENTIFYING_LANGUAGE_CODES = frozenset({"und", "mul", "zxx"})

# RFC 5646 §2.2.8 grandfathered registrations — valid BCP 47, refused by policy (see above).
_GRANDFATHERED = frozenset(
    {
        # irregular
        "en-gb-oed",
        "i-ami",
        "i-bnn",
        "i-default",
        "i-enochian",
        "i-hak",
        "i-klingon",
        "i-lux",
        "i-mingo",
        "i-navajo",
        "i-pwn",
        "i-tao",
        "i-tay",
        "i-tsu",
        "sgn-be-fr",
        "sgn-be-nl",
        "sgn-ch-de",
        # regular
        "art-lojban",
        "cel-gaulish",
        "no-bok",
        "no-nyn",
        "zh-guoyu",
        "zh-hakka",
        "zh-min",
        "zh-min-nan",
        "zh-xiang",
    }
)


def _alpha(subtag: str, low: int, high: int) -> bool:
    return subtag.isascii() and subtag.isalpha() and low <= len(subtag) <= high


def _digits(subtag: str, length: int) -> bool:
    return subtag.isascii() and subtag.isdigit() and len(subtag) == length


def _alnum(subtag: str, low: int, high: int) -> bool:
    return bool(_ALNUM_RE.match(subtag)) and low <= len(subtag) <= high


def _raw_structure_problem(value: str) -> tuple[str, dict[str, Any]] | None:
    """Check the **original** attribute value before canonicalisation.

    This is the check that makes `it-`, `-it`, `it--IT` and `it__IT` fail: the canonicalizer would
    silently drop the empty subtag they contain, so they must be rejected on the raw value.
    """
    if value == "":
        return "empty_tag", {}
    if value != value.strip():
        return "surrounding_whitespace", {"value": value}
    if any(ch.isspace() for ch in value):
        return "internal_whitespace", {"value": value}
    if value[0] in _SEPARATORS:
        return "leading_separator", {"value": value}
    if value[-1] in _SEPARATORS:
        return "trailing_separator", {"value": value}
    for index in range(len(value) - 1):
        if value[index] in _SEPARATORS and value[index + 1] in _SEPARATORS:
            return "consecutive_separators", {"value": value, "position": index}
    for ch in value:
        if not (ch.isascii() and (ch.isalnum() or ch in _SEPARATORS)):
            return "invalid_character", {"value": value, "character": ch}
    return None


def _walk_langtag(subtags: list[str]) -> tuple[str, dict[str, Any]] | None:
    """Walk the ``langtag`` production over already-split subtags.

    Returns ``None`` when the sequence is a well-formed langtag, else ``(violation, detail)``. An
    ``extlang`` sequence is *syntactically well formed* and reports the marker
    ``"__extlang__"`` so the caller can classify it as a policy refusal rather than a syntax error.
    """
    language = subtags[0]
    if not _alpha(language, 2, 8):
        return "invalid_language_subtag", {"subtag": language}

    index = 1
    extlangs: list[str] = []
    # extlang = 3ALPHA, only after a 2-3 letter primary language, at most three times.
    while (
        len(language) in (2, 3)
        and index < len(subtags)
        and len(extlangs) < 3
        and _alpha(subtags[index], 3, 3)
    ):
        # A 3-letter subtag here is always extlang-shaped: `region` accepts only 2 alpha or 3 digits
        # and `variant` needs at least 4 characters.
        extlangs.append(subtags[index])
        index += 1

    # script (4ALPHA)
    if index < len(subtags) and _alpha(subtags[index], 4, 4):
        index += 1
    # region (2ALPHA / 3DIGIT)
    if index < len(subtags) and (_alpha(subtags[index], 2, 2) or _digits(subtags[index], 3)):
        index += 1

    # variants (5*8alphanum / DIGIT 3alphanum), unique
    seen_variants: set[str] = set()
    while index < len(subtags):
        subtag = subtags[index]
        is_variant = _alnum(subtag, 5, 8) or (
            len(subtag) == 4 and subtag[0].isdigit() and _alnum(subtag, 4, 4)
        )
        if not is_variant:
            break
        if subtag.lower() in seen_variants:
            return "duplicate_variant", {"subtag": subtag}
        seen_variants.add(subtag.lower())
        index += 1

    # extensions (singleton 1*("-" (2*8alphanum))), unique singletons
    seen_singletons: set[str] = set()
    while index < len(subtags):
        singleton = subtags[index]
        if not (len(singleton) == 1 and singleton.isascii() and singleton.isalnum()):
            break
        if singleton.lower() == "x":
            break  # privateuse, handled below
        if singleton.lower() in seen_singletons:
            return "duplicate_singleton", {"subtag": singleton}
        seen_singletons.add(singleton.lower())
        index += 1
        used = 0
        while index < len(subtags) and _alnum(subtags[index], 2, 8):
            index += 1
            used += 1
        if used == 0:
            return "empty_extension", {"singleton": singleton}

    # privateuse ("x" 1*("-" (1*8alphanum)))
    if index < len(subtags) and subtags[index].lower() == "x":
        index += 1
        used = 0
        while index < len(subtags) and _alnum(subtags[index], 1, 8):
            index += 1
            used += 1
        if used == 0:
            return "empty_private_use", {}
    if index != len(subtags):
        return "unexpected_subtag", {"subtag": subtags[index]}

    if extlangs:
        return "__extlang__", {"extlangs": extlangs}
    return None


def classify_bcp47_tag(tag: str) -> tuple[str, str, dict[str, Any]]:
    """Classify a tag as ``(class, violation, detail)``.

    ``class`` is one of :data:`BCP47_VALID`, :data:`BCP47_INVALID_SYNTAX`,
    :data:`BCP47_UNSUPPORTED_FORM` or :data:`BCP47_UNUSABLE_TARGET`; ``violation`` names the
    violated production (or the policy rule) for diagnostics.
    """
    raw_problem = _raw_structure_problem(tag)
    if raw_problem is not None:
        violation, detail = raw_problem
        return BCP47_INVALID_SYNTAX, violation, detail

    canonical = canonicalize_bcp47(tag)
    primary = canonical.split("-")[0].lower()
    if not canonical or primary in _NON_IDENTIFYING_LANGUAGE_CODES:
        # `und`/`mul`/`zxx` are legal ISO 639-2 codes, but none of them identifies one target
        # language, so a deliverable cannot be labelled with them.
        return (
            BCP47_UNUSABLE_TARGET,
            "non_identifying_language",
            {
                "canonical": canonical,
                "language_subtag": primary,
                "note": (
                    "reserved/undetermined ISO 639-2 code: it does not identify a single target "
                    "language"
                ),
            },
        )

    lowered = canonical.lower()
    if lowered in _GRANDFATHERED:
        return (
            BCP47_UNSUPPORTED_FORM,
            "grandfathered_tag",
            {
                "canonical": canonical,
                "note": (
                    "registered grandfathered BCP 47 tag; this filter refuses it rather than "
                    "mapping it to a modern equivalent"
                ),
            },
        )
    if lowered.startswith("x-"):
        # `privateuse` alone is valid BCP 47 syntax, but it carries no language identity.
        subtags = canonical.split("-")[1:]
        if not subtags or not all(_alnum(s, 1, 8) for s in subtags):
            return BCP47_INVALID_SYNTAX, "empty_private_use", {"canonical": canonical}
        return (
            BCP47_UNUSABLE_TARGET,
            "private_use_only",
            {
                "canonical": canonical,
                "note": "private-use-only tag; it declares no language for a deliverable",
            },
        )

    subtags = canonical.split("-")
    if any(subtag == "" for subtag in subtags):
        # Unreachable after the raw check, kept as a defensive invariant.
        return BCP47_INVALID_SYNTAX, "empty_subtag", {"canonical": canonical}

    problem = _walk_langtag(subtags)
    if problem is None:
        return BCP47_VALID, "", {"canonical": canonical}
    violation, detail = problem
    if violation == "__extlang__":
        return (
            BCP47_UNSUPPORTED_FORM,
            "unverifiable_extlang",
            {
                "canonical": canonical,
                **detail,
                "note": (
                    "registered extlang form; VeritasCAT ships no BCP 47 subtag registry, so an "
                    "extlang cannot be verified as registered and is refused rather than guessed"
                ),
            },
        )
    return BCP47_INVALID_SYNTAX, violation, {"canonical": canonical, **detail}


def check_bcp47_tag(tag: str) -> tuple[bool, str, dict[str, Any]]:
    """Is ``tag`` **syntactically** well-formed BCP 47? ``(ok, violation, detail)``.

    Syntax only: ``i-klingon`` (grandfathered), ``zh-cmn-Hans`` (extlang) and ``x-private``
    (private-use-only) are all well-formed and return ``True``; whether this filter will *accept*
    them as a target-language declaration is a separate policy question — use
    :func:`classify_bcp47_tag` for that.
    """
    cls, violation, detail = classify_bcp47_tag(tag)
    return cls != BCP47_INVALID_SYNTAX, violation, detail


def is_valid_bcp47_tag(tag: str) -> bool:
    """``True`` when ``tag`` is syntactically well-formed BCP 47 (syntax only, see above)."""
    return check_bcp47_tag(tag)[0]


def is_usable_target_language_tag(tag: str) -> bool:
    """``True`` when this filter accepts ``tag`` as a target-language declaration."""
    return classify_bcp47_tag(tag)[0] == BCP47_VALID


def _tag_problem(value: str) -> tuple[str, str, dict[str, Any]] | None:
    """Schema for the gate: ``(reason_suffix, class, detail)`` or ``None`` when usable.

    ``reason_suffix`` is ``malformed`` / ``unsupported`` / ``unusable`` and is composed into the
    diagnostic reason (``target_language_malformed``, ``export_target_locale_unsupported``, …).
    """
    cls, violation, detail = classify_bcp47_tag(value)
    if cls == BCP47_VALID:
        return None
    suffix = {
        BCP47_INVALID_SYNTAX: "malformed",
        BCP47_UNSUPPORTED_FORM: "unsupported",
        BCP47_UNUSABLE_TARGET: "unusable",
    }[cls]
    return suffix, cls, {"bcp47_class": cls, "bcp47_violation": violation, **detail}


_CLASS_PHRASE = {
    BCP47_INVALID_SYNTAX: "malformed BCP 47 syntax",
    BCP47_UNSUPPORTED_FORM: "well-formed BCP 47 this filter does not support",
    BCP47_UNUSABLE_TARGET: "well-formed BCP 47 that cannot identify a target language",
}


def _language_error(
    *,
    code: DiagnosticErrorCode,
    message: str,
    filename: str,
    target_locale: str,
    recovery_hint: str,
    diagnostics: dict[str, Any],
) -> CatDomainError:
    return CatDomainError(
        code,
        message,
        stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
        http_status=422,
        recovery_hint=recovery_hint,
        diagnostics={
            "filename": filename,
            "export_target_locale": target_locale,
            **diagnostics,
        },
    )


def declared_file_languages(root: etree._Element) -> list[dict[str, Any]]:
    """``[{part, target_language, source_language}]`` in document order (values may be ``None``).

    ``target_language`` is the **exact original attribute value** — not trimmed, not normalised,
    not repaired. ``_raw_structure_problem`` is designed to reject malformed originals
    (``" it-IT"``, ``"it-IT "``, ``"it IT"``) *before* the canonicalizer can hide the defect, so
    any trimming here would re-open that bypass. Reconstruction writes the attribute back
    verbatim, and ``verify_languages_unchanged`` compares these exact values, so keeping them raw
    is also what makes "declarations are never rewritten" checkable byte-for-byte.

    ``source_language`` is informational only (it is not part of the export gate), so it stays
    trimmed for readable diagnostics.
    """
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for f_index, file_el in enumerate(iter_files(root)):
        part = file_key(file_el, f_index, seen)
        raw_target = file_el.get("target-language")
        raw_source = file_el.get("source-language")
        out.append(
            {
                "part": part,
                "target_language": str(raw_target) if raw_target is not None else None,
                "source_language": str(raw_source).strip() if raw_source is not None else None,
            }
        )
    return out


def validate_export_target_languages(
    root: etree._Element,
    *,
    filename: str,
    target_locale: str,
) -> dict[str, Any]:
    """Fail closed unless every ``<file>`` declares the authoritative export target locale.

    Returns a small report (``files``, ``target_locale``, canonical values, per-file languages) that
    the exporter records in ``validation_report`` so a reviewer can see the gate ran. Mutates
    nothing.
    """
    if not (target_locale or "").strip():
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                "Cannot export this Phrase/Memsource MXLIFF document: the project/source-file "
                "version declares no target locale, so the deliverable's language cannot be "
                "established."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Re-upload the document into a project with a target locale, or fix the "
                "project's target locale, then export again."
            ),
            diagnostics={"reason": "export_target_locale_missing", "files": []},
        )

    authoritative = canonicalize_bcp47(str(target_locale))
    target_problem = _tag_problem(str(target_locale))
    if target_problem is not None:
        suffix, _cls, detail = target_problem
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                f"Cannot export this Phrase/Memsource MXLIFF document: the project/source-file "
                f"version target locale '{target_locale}' cannot serve as the deliverable's "
                f"language ({_CLASS_PHRASE[detail['bcp47_class']]}: "
                f"{detail['bcp47_violation']})."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Set a canonical BCP 47 target locale on the project (for example 'it-IT', "
                "'zh-Hans-CN' or 'es-419'), then export again."
            ),
            diagnostics={
                "reason": f"export_target_locale_{suffix}",
                "canonical_export_target_locale": authoritative,
                **detail,
                "files": [],
            },
        )

    languages = declared_file_languages(root)
    if not languages:
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                f"Cannot export '{filename}': the document contains no <file> element, so no "
                "target language can be validated."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint="Re-export the job as Bilingual MXLIFF from Phrase and import it again.",
            diagnostics={"reason": "no_file_elements", "files": []},
        )

    missing: list[str] = []
    invalid: list[dict[str, str]] = []
    mismatched: list[dict[str, str]] = []
    distinct_canonical: set[str] = set()
    for entry in languages:
        declared = entry["target_language"]
        if not declared:
            missing.append(str(entry["part"]))
            continue
        problem = _tag_problem(declared)
        if problem is not None:
            suffix, cls, detail = problem
            invalid.append(
                {
                    "part": str(entry["part"]),
                    "target_language": declared,
                    "reason_suffix": suffix,
                    **{k: (v if isinstance(v, str) else str(v)) for k, v in detail.items()},
                    "bcp47_class": cls,
                }
            )
            continue
        canonical = canonicalize_bcp47(declared)
        distinct_canonical.add(canonical)
        if canonical != authoritative:
            mismatched.append(
                {
                    "part": str(entry["part"]),
                    "target_language": declared,
                    "canonical_target_language": canonical,
                }
            )

    if missing:
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                f"Cannot export '{filename}': {len(missing)} <file> element(s) declare no "
                f"target-language, so the deliverable could not be proven to be "
                f"'{target_locale}'. Writing a translation into a file whose language is "
                "undeclared would make Phrase import it under the wrong language."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Download the job again as Bilingual MXLIFF from Phrase (Phrase always writes "
                "target-language) and re-import it; language declarations are never invented."
            ),
            diagnostics={
                "reason": "target_language_missing",
                "canonical_export_target_locale": authoritative,
                "parts_missing_target_language": missing[:20],
                "files": languages,
            },
        )

    if invalid:
        first = invalid[0]
        # One reason per failure class, so a policy refusal is never described as malformed syntax.
        suffixes = {str(item["reason_suffix"]) for item in invalid}
        reason = (
            f"target_language_{first['reason_suffix']}"
            if len(suffixes) == 1
            else "target_language_unusable"
        )
        classes = sorted({str(item["bcp47_class"]) for item in invalid})
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                f"Cannot export '{filename}': {len(invalid)} <file> element(s) declare a "
                f"target-language this filter cannot use "
                f"(e.g. '{first['target_language']}' — "
                f"{_CLASS_PHRASE[str(first['bcp47_class'])]}: {first['bcp47_violation']}), so the "
                "deliverable's language cannot be established."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Re-download the bilingual MXLIFF from Phrase with a plain language[-REGION] "
                "target language, or fix the declaration in the source file, then re-import and "
                "export again. Declarations are never rewritten to make an export pass."
            ),
            diagnostics={
                "reason": reason,
                "bcp47_class": first["bcp47_class"],
                "bcp47_violation": first["bcp47_violation"],
                "bcp47_classes": classes,
                "canonical_export_target_locale": authoritative,
                "rejected_target_languages": invalid[:20],
                "files": languages,
            },
        )

    if len(distinct_canonical) > 1:
        declared_map = [
            {
                "part": str(entry["part"]),
                "target_language": entry["target_language"],
                "canonical_target_language": canonicalize_bcp47(str(entry["target_language"])),
            }
            for entry in languages
            if entry["target_language"]
        ]
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                f"Cannot export '{filename}': the document's <file> elements declare "
                f"{len(distinct_canonical)} different target languages "
                f"({', '.join(sorted(distinct_canonical))}), so it is a mixed-language package. "
                "A VeritasCAT source-file version holds exactly one target locale, and nothing "
                "in the platform validates per-file target locales — exporting would stamp one "
                "language's translations onto files declared in another."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Split the Phrase job per target language (or download a job that contains only "
                "this project's target language) and import it as a separate document. Target "
                "language declarations are never rewritten."
            ),
            diagnostics={
                "reason": "mixed_target_languages",
                "canonical_export_target_locale": authoritative,
                "declared_target_languages": sorted(distinct_canonical),
                "files_with_languages": declared_map[:20],
                "files": languages,
            },
        )

    if mismatched:
        parts = ", ".join(sorted({item["part"] for item in mismatched})[:10])
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                f"Cannot export '{filename}': the document declares target-language "
                f"'{mismatched[0]['target_language']}' for {parts or 'its files'}, but the "
                f"project targets '{target_locale}'. Exporting these translations would produce "
                "a bilingual deliverable whose declared language does not match its content, and "
                "mix language pairs inside one package."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Export from a project whose target locale matches the Phrase job, or download "
                "the job from Phrase for this target language and import that file instead. "
                "Language declarations in the source document are never rewritten."
            ),
            diagnostics={
                "reason": "target_language_mismatch",
                "canonical_export_target_locale": authoritative,
                "mismatched_files": mismatched[:20],
                "files": languages,
            },
        )

    return {
        "export_target_locale": str(target_locale),
        "canonical_export_target_locale": authoritative,
        "files_total": len(languages),
        "target_languages_validated": len(languages),
        "languages": languages,
    }


def verify_languages_unchanged(
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    *,
    filename: str,
    target_locale: str,
) -> None:
    """Fail closed if reconstruction changed any language declaration."""
    if before == after:
        return
    raise CatDomainError(
        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
        (
            f"Exported MXLIFF document '{filename}' changed a source-language/target-language "
            "declaration. Language declarations are part of the Phrase job contract and are "
            "never rewritten by an export."
        ),
        stage=ProcessingStage.PACKAGE_VALIDATE,
        diagnostics={
            "filename": filename,
            "export_target_locale": target_locale,
            "reason": "language_declaration_changed",
            "before": before,
            "after": after,
        },
    )


__all__ = [
    "BCP47_INVALID_SYNTAX",
    "BCP47_UNSUPPORTED_FORM",
    "BCP47_UNUSABLE_TARGET",
    "BCP47_VALID",
    "check_bcp47_tag",
    "classify_bcp47_tag",
    "declared_file_languages",
    "is_usable_target_language_tag",
    "is_valid_bcp47_tag",
    "validate_export_target_languages",
    "verify_languages_unchanged",
]
