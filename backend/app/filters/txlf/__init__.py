"""Wordfast TXLF specialist filter (post-v1, Phase 8).

TXLF is Wordfast's bilingual working format: **OASIS XLIFF 1.2 plus the gs4tr extension
namespace** (``http://www.gs4tr.org/schema/xliff-ext``), one ``<trans-unit>`` per Wordfast
segment, per-unit state in the XLIFF ``state``/``state-qualifier`` attributes and the gs4tr
``gs4tr:locked``/``gs4tr:editStatus``/``gs4tr:score``/``gs4tr:seginfo`` attributes, and a
preserved ``<header>`` carrying the original document skeleton.

Use this filter for Wordfast ``.txlf`` documents (and for ``.xlf``/``.xliff`` files that carry
gs4tr usage). It is deliberately separate from:

* :mod:`app.filters.xliff` — generic OASIS XLIFF 1.2, which knows nothing about Wordfast state;
* :mod:`app.filters.sdlxliff` — SDL Trados Studio bilingual files (Studio ``mid`` marks);
* :mod:`app.filters.mqxliff` — memoQ MQXLIFF (``mq:`` namespace);
* :mod:`app.filters.mxliff` — Phrase/Memsource MXLIFF (``m:`` namespace, text-token marks);
* :mod:`app.filters.xliff2` — OASIS XLIFF 2.0.

See ``docs/txlf-wordfast-workflow.md`` for the evidence record, the state mapping tables, the
preservation guarantees and the honest limitations.
"""

from __future__ import annotations

from app.filters.txlf.exporter import reconstruct_txlf_document
from app.filters.txlf.parser import parse_txlf_document

__all__ = ["parse_txlf_document", "reconstruct_txlf_document"]
