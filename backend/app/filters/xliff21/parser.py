"""OASIS XLIFF 2.1 import — a version-dispatched profile over the shared 2.x engine.

The 2.1 core grammar is the 2.0 core grammar (Appendix C of the 2.1 OS: the changes did not
affect the core namespace or the core schema), so this module deliberately does **not**
duplicate the traversal, the inline engine, the identity keys or the exporter. It:

* enforces the 2.1 root contract (shared core namespace + ``@version="2.1"`` exactly),
* runs the 2.1-only document constraints (ITS Module, ``trgLang``-iff-targets, ``xml:lang``
  agreement, ``xs:language`` lexical space, Change Tracking structure),
* keeps the 2.0 rules for everything else: strict target carry-over, ``state``/``subState``
  gating, ``translate="no"`` protection, ``<target order>`` validation-without-application,
  notes/originalData/skeleton/module/vendor preservation, deterministic identities.

Diagnostics raised by the shared engine say "XLIFF 2.0" because they describe the shared
2.x core grammar. For a 2.1 document those messages are re-labelled to "XLIFF 2.1" (the code,
stage, HTTP status and every structured diagnostic field are preserved), so a 2.1 refusal
never mislabels the document version it is talking about.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError
from app.filters.docx.parser import ParsedDocxResult
from app.filters.xliff2.parser import parse_xliff2_document
from app.filters.xliff21.profile import PROFILE_21
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

_SHARED_LABEL = "XLIFF 2.0"
_TARGET_LABEL = "XLIFF 2.1"


def relabel_error(exc: CatDomainError) -> CatDomainError:
    """Re-label a shared-engine diagnostic for a 2.1 document.

    Only the version wording changes; the error code, stage, HTTP status, recovery hint and
    structured ``diagnostics`` stay intact (plus an explicit ``xliff_profile`` stamp so callers
    can always tell which profile refused the document).
    """
    message = str(exc.message).replace(_SHARED_LABEL, _TARGET_LABEL)
    diagnostics = dict(exc.diagnostics or {})
    if diagnostics.get("xliff_profile") == PROFILE_21.version:
        # Already authored for 2.1 by this profile's own validators: leave the wording alone
        # (it may legitimately mention 2.0 as a *different* version) and only normalise the
        # profile stamp.
        return CatDomainError(
            exc.code,
            str(exc.message),
            stage=exc.stage,
            http_status=exc.http_status,
            recovery_hint=str(exc.recovery_hint or ""),
            diagnostics=diagnostics,
        )
    diagnostics.setdefault("xliff_profile", PROFILE_21.version)
    hint = str(exc.recovery_hint or "")
    if hint:
        hint = hint.replace(_SHARED_LABEL, _TARGET_LABEL)
    return CatDomainError(
        exc.code,
        message,
        stage=exc.stage,
        http_status=exc.http_status,
        recovery_hint=hint,
        diagnostics=diagnostics,
    )


def parse_xliff21_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse an OASIS XLIFF 2.1 document into canonical CAT nodes/segments."""
    try:
        return parse_xliff2_document(
            file_path,
            filename,
            source_locale=source_locale,
            target_locale=target_locale,
            segmentation_profile_version=segmentation_profile_version,
            extraction_options=extraction_options,
            settings=settings,
            profile=PROFILE_21,
        )
    except CatDomainError as exc:
        raise relabel_error(exc) from None


__all__ = ["parse_xliff21_document", "relabel_error"]
