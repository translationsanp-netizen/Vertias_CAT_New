"""OASIS XLIFF 2.1 export — skeleton-preserving, profile-dispatched reconstruction.

Export guarantees (identical in scope to the 2.0 exporter, which owns the implementation):

1. **Zero-change export is byte-identical** — the uploaded bytes (BOM and XML declaration
   included) are returned unchanged and ``no_op_byte_identical`` is ``True``.
2. **A changed export preserves the skeleton** — only ``<target>`` content of translated
   segments and the owning ``<segment>`` ``state``/``subState`` change; ``<skeleton>``,
   ``<notes>``, ``<originalData>``, ``<ignorable>``, protected (``translate="no"``) units,
   module/ITS/extension/vendor content and every attribute outside that scope survive. A
   changed export is proved structurally by re-parsing and comparing inventories, never
   claimed to be byte-identical.
3. **Fail closed** — the output is re-parsed and re-validated against the **2.1** root and
   document constraints (ITS structure included) before it is returned; an unrepresentable
   tag, a mismatched placeholder or any inventory divergence aborts with a typed
   ``EXPORT_*`` diagnostic.
4. **Deterministic** — the same input exports to the same bytes.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.domain.diagnostics import CatDomainError
from app.filters.base import DocumentExportSummary, NodeExportInput
from app.filters.xliff2.exporter import reconstruct_xliff2_document
from app.filters.xliff21.parser import relabel_error
from app.filters.xliff21.profile import PROFILE_21


def reconstruct_xliff21_document(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Rewrite only the changed ``<target>`` elements of the uploaded XLIFF 2.1 document."""
    try:
        return reconstruct_xliff2_document(
            source_path,
            export_nodes,
            filename=filename,
            target_locale=target_locale,
            settings=settings,
            profile=PROFILE_21,
        )
    except CatDomainError as exc:
        raise relabel_error(exc) from None


__all__ = ["reconstruct_xliff21_document"]
