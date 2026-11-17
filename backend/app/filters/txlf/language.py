"""TXLF export-side target-language integrity.

A Wordfast TXLF deliverable declares its language pair on every ``<file>`` element
(``source-language``/``target-language``), and Wordfast imports the delivered file under that
declared language. Writing translations into a document whose declaration says something else
would hand Wordfast a bilingual file labelled with the wrong language, so the export gate checks
it before anything is modified — on the no-op path as well as the rewritten one.

The BCP 47 *policy* is not re-implemented here: :mod:`app.filters.mxliff.language` is the
platform's single tag classifier (raw-structure check → canonicalisation → RFC 5646 walk →
usability classification), and reusing it is what keeps TXLF from drifting into a second
normalisation system. What is TXLF-specific is *which* values are read (the untrimmed
``target-language`` attributes of this dialect's ``<file>`` elements) and how a refusal is
reported.

Declared values are read **byte-for-byte**: trimming them would re-open exactly the bypass fixed
for MXLIFF, where ``" it-IT"`` was silently repaired into a valid tag before validation.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import canonicalize_bcp47
from app.filters.mxliff.language import (
    BCP47_INVALID_SYNTAX,
    BCP47_UNSUPPORTED_FORM,
    BCP47_UNUSABLE_TARGET,
    BCP47_VALID,
    classify_bcp47_tag,
)
from app.filters.txlf.dialect import file_key, iter_files

_SUFFIX = {
    BCP47_INVALID_SYNTAX: "malformed",
    BCP47_UNSUPPORTED_FORM: "unsupported",
    BCP47_UNUSABLE_TARGET: "unusable",
}

_CLASS_PHRASE = {
    BCP47_INVALID_SYNTAX: "malformed BCP 47 syntax",
    BCP47_UNSUPPORTED_FORM: "well-formed BCP 47 this filter does not support",
    BCP47_UNUSABLE_TARGET: "well-formed BCP 47 that cannot identify a target language",
}


def _error(
    *,
    message: str,
    filename: str,
    target_locale: str,
    recovery_hint: str,
    diagnostics: dict[str, Any],
) -> CatDomainError:
    return CatDomainError(
        DiagnosticErrorCode.TXLF_TARGET_LANGUAGE_MISMATCH,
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
    """``[{part, target_language, source_language}]`` with the **raw** attribute values.

    ``target_language`` is never trimmed, case-folded or repaired: the raw value is what the
    export gate validates and what the post-export comparison asserts.
    """
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, file_el in enumerate(iter_files(root)):
        raw_target = file_el.get("target-language")
        raw_source = file_el.get("source-language")
        out.append(
            {
                "part": file_key(file_el, index, seen),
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
    """Fail closed unless every ``<file>`` declares the authoritative export target locale."""
    if not (target_locale or "").strip():
        raise _error(
            message=(
                "Cannot export this Wordfast TXLF document: the project/source-file version "
                "declares no target locale, so the deliverable's language cannot be established."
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
    cls, violation, detail = classify_bcp47_tag(str(target_locale))
    if cls != BCP47_VALID:
        raise _error(
            message=(
                f"Cannot export this Wordfast TXLF document: the project/source-file version "
                f"target locale '{target_locale}' cannot serve as the deliverable's language "
                f"({_CLASS_PHRASE[cls]}: {violation})."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Set a canonical BCP 47 target locale on the project (for example 'it-IT', "
                "'zh-Hans-CN' or 'es-419'), then export again."
            ),
            diagnostics={
                "reason": f"export_target_locale_{_SUFFIX[cls]}",
                "bcp47_class": cls,
                "bcp47_violation": violation,
                "canonical_export_target_locale": authoritative,
                **detail,
                "files": [],
            },
        )

    languages = declared_file_languages(root)
    if not languages:
        raise _error(
            message=(
                f"Cannot export '{filename}': the document contains no <file> element, so no "
                "target language can be validated."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint="Re-export the job as TXLF from Wordfast Pro and import it again.",
            diagnostics={"reason": "no_file_elements", "files": []},
        )

    missing: list[str] = []
    rejected: list[dict[str, Any]] = []
    mismatched: list[str] = []
    distinct: set[str] = set()
    for entry in languages:
        declared = entry["target_language"]
        if not declared:
            missing.append(str(entry["part"]))
            continue
        declared_class, declared_violation, declared_detail = classify_bcp47_tag(declared)
        if declared_class != BCP47_VALID:
            rejected.append(
                {
                    "part": str(entry["part"]),
                    "target_language": declared,
                    "bcp47_class": declared_class,
                    "bcp47_violation": declared_violation,
                    "reason_suffix": _SUFFIX[declared_class],
                    **{k: v for k, v in declared_detail.items() if isinstance(v, str)},
                }
            )
            continue
        canonical = canonicalize_bcp47(declared)
        distinct.add(canonical)
        if canonical != authoritative:
            mismatched.append(str(entry["part"]))

    if missing:
        raise _error(
            message=(
                f"Cannot export '{filename}': {len(missing)} <file> element(s) declare no "
                "target-language, so the deliverable could not be proven to be "
                f"'{target_locale}'. Wordfast would import it under the wrong language."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Re-export the job from Wordfast Pro (it always writes target-language) and "
                "re-import it; language declarations are never invented."
            ),
            diagnostics={
                "reason": "target_language_missing",
                "canonical_export_target_locale": authoritative,
                "parts_missing_target_language": missing[:20],
                "files": languages,
            },
        )

    if rejected:
        first = rejected[0]
        classes = sorted({str(item["bcp47_class"]) for item in rejected})
        suffixes = {str(item["reason_suffix"]) for item in rejected}
        reason = (
            f"target_language_{first['reason_suffix']}"
            if len(suffixes) == 1
            else "target_language_unusable"
        )
        raise _error(
            message=(
                f"Cannot export '{filename}': {len(rejected)} <file> element(s) declare a "
                f"target-language this filter cannot use (e.g. '{first['target_language']}' — "
                f"{_CLASS_PHRASE[str(first['bcp47_class'])]}: {first['bcp47_violation']})."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Re-export the job from Wordfast Pro with a valid language pair, or fix the "
                "declaration in the source file, then re-import and export again. Declarations "
                "are never rewritten to make an export pass."
            ),
            diagnostics={
                "reason": reason,
                "bcp47_class": first["bcp47_class"],
                "bcp47_violation": first["bcp47_violation"],
                "bcp47_classes": classes,
                "canonical_export_target_locale": authoritative,
                "rejected_target_languages": rejected[:20],
                "files": languages,
            },
        )

    if len(distinct) > 1:
        raise _error(
            message=(
                f"Cannot export '{filename}': the document's <file> elements declare "
                f"{len(distinct)} different target languages ({', '.join(sorted(distinct))}), "
                "so it is a mixed-language package. A VeritasCAT source-file version holds "
                "exactly one target locale."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Split the Wordfast job per target language and import each file as its own "
                "document. Target language declarations are never rewritten."
            ),
            diagnostics={
                "reason": "mixed_target_languages",
                "canonical_export_target_locale": authoritative,
                "declared_target_languages": sorted(distinct),
                "files": languages,
            },
        )

    if mismatched:
        first_part = mismatched[0]
        first_declared = next(
            (
                str(entry["target_language"])
                for entry in languages
                if str(entry["part"]) == first_part
            ),
            "",
        )
        raise _error(
            message=(
                f"Cannot export '{filename}': the document declares target-language "
                f"'{first_declared}' for {first_part}, but the project targets "
                f"'{target_locale}'. Exporting these translations would produce a bilingual "
                "file whose declared language does not match its content."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Export from a project whose target locale matches the Wordfast job, or "
                "download the job for this target language and import that file instead. "
                "Language declarations in the source document are never rewritten."
            ),
            diagnostics={
                "reason": "target_language_mismatch",
                "canonical_export_target_locale": authoritative,
                "mismatched_parts": mismatched[:20],
                "files": languages,
            },
        )

    return {
        "export_target_locale": str(target_locale),
        "canonical_export_target_locale": authoritative,
        "files_total": len(languages),
        "languages": languages,
    }


def verify_languages_unchanged(
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    *,
    filename: str,
    target_locale: str,
) -> None:
    """Fail closed if reconstruction changed any language declaration (raw comparison)."""
    if before == after:
        return
    raise CatDomainError(
        DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
        (
            f"Exported TXLF document '{filename}' changed a source-language/target-language "
            "declaration. Language declarations are part of the Wordfast job contract and are "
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
    "declared_file_languages",
    "validate_export_target_languages",
    "verify_languages_unchanged",
]
