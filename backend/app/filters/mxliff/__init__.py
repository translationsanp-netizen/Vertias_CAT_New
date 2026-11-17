"""Phrase/Memsource MXLIFF bilingual specialist filter.

A dedicated dialect filter for ``.mxliff`` files (Phrase TMS): XLIFF 1.2 plus the Phrase
``http://www.memsource.com/mxlf/2.0`` namespace, ``m:confirmed``/``m:level`` confirmation semantics,
``m:locked`` protection and — decisively — inline marks encoded as **text tokens** (``{1}``,
``{2>translatable<2}``) whose content lives in ``m:tunit-metadata``.

Never routed through — and never an extension alias of — the memoQ MQXLIFF, SDL Trados SDLXLIFF or
generic XLIFF 1.2 filters. See ``docs/mxliff-phrase-workflow.md`` for the verified specification.
"""

from __future__ import annotations

from app.filters.mxliff.exporter import reconstruct_mxliff_document
from app.filters.mxliff.parser import parse_mxliff_document

__all__ = ["parse_mxliff_document", "reconstruct_mxliff_document"]
