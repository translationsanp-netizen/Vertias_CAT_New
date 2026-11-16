"""OASIS XLIFF 2.0 (2014) specialist filter.

A dedicated package — deliberately **not** an extension of :mod:`app.filters.xliff`
(XLIFF 1.2) or :mod:`app.filters.sdlxliff` (SDL Trados Studio bilingual files), because
XLIFF 2.0 has a different document model (``unit``/``segment``/``ignorable``), a different
inline vocabulary (``cp``/``ph``/``pc``/``sc``/``ec``/``mrk``/``sm``/``em``) and a different
state model (``<segment state="…">``).

Supported profile: the XLIFF 2.0 **core** specification. Optional modules and vendor
namespaces are preserved verbatim and reported as unsupported-but-preserved. See
``docs/xliff2-interchange-workflow.md``.
"""

from __future__ import annotations

from app.filters.xliff2.dialect import (
    MODULE_NAMESPACES,
    XLIFF2_NS,
    XLIFF2_VERSION,
)
from app.filters.xliff2.exporter import reconstruct_xliff2_document
from app.filters.xliff2.parser import parse_xliff2_document, read_xliff2_root

__all__ = [
    "MODULE_NAMESPACES",
    "XLIFF2_NS",
    "XLIFF2_VERSION",
    "parse_xliff2_document",
    "read_xliff2_root",
    "reconstruct_xliff2_document",
]
