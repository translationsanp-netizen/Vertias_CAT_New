"""OASIS XLIFF 2.2 import — a namespace+version-dispatched profile over the shared 2.x engine.

The 2.2 core grammar is backwards compatible with the 2.0/2.1 grammar (Part 2 §1.1: "All
valid XLIFF 2.0 and 2.1 files are valid XLIFF 2.2 files"), so this module does **not**
duplicate the traversal, the inline engine, the identity keys or the exporter. What it owns:

* the 2.2 root gate — ``{urn:oasis:names:tc:xliff:document:2.2}xliff`` **and** the exact raw
  ``@version="2.2"`` (no trim, no case-fold, no normalisation), refusing 2.0/2.1 and foreign
  documents with their own typed codes *before* any shared-engine work happens;
* the scoping of the shared engine to the 2.2 core namespace
  (:func:`app.filters.xliff2.dialect.core_namespace`), so the traversal, inline engine and
  exporter look up the right element QNames;
* the 2.2 document constraints (root content model, conditional ``trgLang``, ``xml:lang``
  agreement, Plural/Gender/Select, ``<note>/@ref``, ITS structure, removed Change Tracking).

Diagnostics raised by the shared engine say "XLIFF 2.0" because they describe the shared
2.x core grammar; for a 2.2 document those messages are re-labelled to "XLIFF 2.2" while the
code, stage, HTTP status and every structured diagnostic field are preserved.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings
from app.domain.diagnostics import CatDomainError
from app.filters.docx.parser import ParsedDocxResult
from app.filters.xliff2.dialect import core_namespace
from app.filters.xliff2.parser import parse_xliff2_document, read_xliff2_root
from app.filters.xliff22.dialect import (
    XLIFF22_CORE_NS,
    validate_core_namespace_uniformity,
    validate_root_children,
)
from app.filters.xliff22.profile import PROFILE_22
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT

_SHARED_LABEL = "XLIFF 2.0"
_TARGET_LABEL = "XLIFF 2.2"


def relabel_error(exc: CatDomainError) -> CatDomainError:
    """Re-label a shared-engine diagnostic for a 2.2 document.

    Only the version wording changes; the error code, stage, HTTP status, recovery hint and
    structured ``diagnostics`` stay intact (plus an explicit ``xliff_profile`` stamp so callers
    can always tell which profile refused the document).
    """
    diagnostics = dict(exc.diagnostics or {})
    if diagnostics.get("xliff_profile") == PROFILE_22.version:
        # Already authored for 2.2 by this profile's own validators: leave the wording alone
        # (it may legitimately mention 2.0/2.1 as *different* versions) and only normalise the
        # profile stamp.
        return CatDomainError(
            exc.code,
            str(exc.message),
            stage=exc.stage,
            http_status=exc.http_status,
            recovery_hint=str(exc.recovery_hint or ""),
            diagnostics=diagnostics,
        )
    diagnostics.setdefault("xliff_profile", PROFILE_22.version)
    hint = str(exc.recovery_hint or "").replace(_SHARED_LABEL, _TARGET_LABEL)
    return CatDomainError(
        exc.code,
        str(exc.message).replace(_SHARED_LABEL, _TARGET_LABEL),
        stage=exc.stage,
        http_status=exc.http_status,
        recovery_hint=hint,
        diagnostics=diagnostics,
    )


def parse_xliff22_document(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    target_locale: str | None = None,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse an OASIS XLIFF 2.2 document into canonical CAT nodes/segments.

    Fail-closed ordering: the 2.2 root gate (QName + core namespace + exact raw version) and
    the ordered root content model run **before** the shared engine is entered, so a 2.0 or
    2.1 document handed to this function is refused with a 2.2 diagnostic instead of being
    silently imported through the shared 2.x path.
    """
    with core_namespace(XLIFF22_CORE_NS):
        _original, root = read_xliff2_root(file_path, filename, settings, profile=PROFILE_22)
        validate_core_namespace_uniformity(root, filename=filename)
        validate_root_children(root, filename=filename)
        try:
            return parse_xliff2_document(
                file_path,
                filename,
                source_locale=source_locale,
                target_locale=target_locale,
                segmentation_profile_version=segmentation_profile_version,
                extraction_options=extraction_options,
                settings=settings,
                profile=PROFILE_22,
            )
        except CatDomainError as exc:
            raise relabel_error(exc) from None


__all__ = ["parse_xliff22_document", "relabel_error"]
