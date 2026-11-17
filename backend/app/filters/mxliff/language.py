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

# A BCP 47 tag as it may legitimately appear in an XLIFF 1.2 `target-language` attribute:
# language[-script][-region][-variants…], optionally with `-x-` private-use subtags. Phrase writes
# lower-cased language/region tags (`it-it`, `ja-jp`) plus the occasional script (`zh-hans`).
_LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$")


def _valid_tag(value: str) -> bool:
    return bool(_LANGUAGE_TAG_RE.match(value.replace("_", "-").strip()))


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
    """``[{part, target_language, source_language}]`` in document order (values may be ``None``)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for f_index, file_el in enumerate(iter_files(root)):
        part = file_key(file_el, f_index, seen)
        out.append(
            {
                "part": part,
                "target_language": (
                    str(file_el.get("target-language")).strip()
                    if file_el.get("target-language") is not None
                    else None
                ),
                "source_language": (
                    str(file_el.get("source-language")).strip()
                    if file_el.get("source-language") is not None
                    else None
                ),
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
    if not _valid_tag(str(target_locale)) or authoritative == "und":
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                f"Cannot export this Phrase/Memsource MXLIFF document: the project/source-file "
                f"version target locale '{target_locale}' is not a usable BCP 47 language tag, "
                "so the deliverable's language cannot be established."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Set a canonical BCP 47 target locale on the project (for example 'it-IT'), then "
                "export again."
            ),
            diagnostics={
                "reason": "export_target_locale_invalid",
                "canonical_export_target_locale": authoritative,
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
        if not _valid_tag(declared):
            invalid.append({"part": str(entry["part"]), "target_language": declared})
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
        raise _language_error(
            code=DiagnosticErrorCode.MXLIFF_TARGET_LANGUAGE_MISMATCH,
            message=(
                f"Cannot export '{filename}': {len(invalid)} <file> element(s) declare a "
                "target-language that is not a valid BCP 47 tag, so the deliverable's language "
                "cannot be established."
            ),
            filename=filename,
            target_locale=target_locale,
            recovery_hint=(
                "Re-download the bilingual MXLIFF from Phrase, or fix the language declaration "
                "in the source file, then re-import and export again."
            ),
            diagnostics={
                "reason": "target_language_invalid",
                "canonical_export_target_locale": authoritative,
                "invalid_target_languages": invalid[:20],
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
    "declared_file_languages",
    "validate_export_target_languages",
    "verify_languages_unchanged",
]
