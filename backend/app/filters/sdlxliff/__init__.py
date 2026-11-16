"""SDLXLIFF (SDL Trados Studio bilingual) specialist filter.

Deliberately separate from ``app.filters.xliff``: the generic XLIFF 1.2 filter treats one
``<trans-unit>`` as one segment and unwraps ``<mrk>``, which would destroy Studio's
per-segment identity and confirmation state. This package models Studio semantics explicitly
and never rewrites the generic filter's behaviour.
"""

from app.filters.sdlxliff.exporter import reconstruct_sdlxliff_document
from app.filters.sdlxliff.parser import parse_sdlxliff_document

__all__ = ["parse_sdlxliff_document", "reconstruct_sdlxliff_document"]
