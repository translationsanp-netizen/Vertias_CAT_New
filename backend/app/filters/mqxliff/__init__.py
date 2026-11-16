"""memoQ MQXLIFF specialist filter (post-v1, Phase 8).

MQXLIFF is memoQ's bilingual working format: OASIS XLIFF 1.2 document structure with the
memoQ extension namespace (``MQXliff``), **one trans-unit per segment**, per-unit
``mq:status``/``mq:percent``/``mq:locked`` state, and a large preserved metadata payload.

Use this filter for memoQ ``.mqxliff`` documents (and for ``.xlf``/``.xliff`` files that
carry memoQ namespace usage). It is deliberately separate from:

* :mod:`app.filters.xliff` — generic OASIS XLIFF 1.2, which knows nothing about memoQ state;
* :mod:`app.filters.sdlxliff` — SDL Trados Studio bilingual files, whose segment identity is
  Studio's ``mid`` inside ``<mrk mtype="seg">`` (memoQ never writes that);
* :mod:`app.filters.xliff2` — OASIS XLIFF 2.0.

See ``docs/mqxliff-memoq-workflow.md`` for the verified evidence record, the compatibility
matrix, the state mapping tables and the honest limitations.
"""

from __future__ import annotations

from app.filters.mqxliff.exporter import reconstruct_mqxliff_document
from app.filters.mqxliff.parser import parse_mqxliff_document

__all__ = ["parse_mqxliff_document", "reconstruct_mqxliff_document"]
