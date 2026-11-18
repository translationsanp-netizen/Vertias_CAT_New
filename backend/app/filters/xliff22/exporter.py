"""OASIS XLIFF 2.2 export — skeleton-preserving, namespace-scoped reconstruction.

Export guarantees (the implementation is the shared 2.0 exporter, driven through the 2.2
profile and scoped to the 2.2 core namespace):

1. **Zero-change export is byte-identical** — the uploaded bytes (BOM and XML declaration
   included) are returned unchanged and ``no_op_byte_identical`` is ``True``.
2. **A changed export preserves the skeleton** — only the ``<target>`` content of translated
   segments and the owning ``<segment>`` ``state``/``subState`` change; ``<skeleton>``,
   ``<notes>``, ``<originalData>``, ``<ignorable>``, protected (``translate="no"``) units,
   Plural/Gender/Select selectors, module/ITS/extension/vendor content and every attribute
   outside that scope survive. A changed export is proved structurally by re-parsing and
   comparing inventories, never claimed to be byte-identical.
3. **Fail closed** — the *skeleton* is re-validated before it is rewritten and the *output* is
   re-parsed and re-validated against the 2.2 root gate and every 2.2 document constraint
   (root content model, conditional ``trgLang``, ``xml:lang`` agreement, PGS arity/typing,
   ``note/@ref`` scope, ITS structure) before it is returned. An unrepresentable tag, a
   mismatched placeholder or any inventory divergence aborts with a typed ``EXPORT_*``
   diagnostic.
4. **Deterministic** — the same input exports to the same bytes.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.domain.diagnostics import CatDomainError
from app.filters.base import DocumentExportSummary, NodeExportInput
from app.filters.xliff2.dialect import core_namespace
from app.filters.xliff2.exporter import reconstruct_xliff2_document
from app.filters.xliff22.dialect import XLIFF22_CORE_NS
from app.filters.xliff22.parser import relabel_error
from app.filters.xliff22.profile import PROFILE_22


def reconstruct_xliff22_document(
    source_path: Path,
    export_nodes: list[NodeExportInput],
    *,
    filename: str,
    target_locale: str,
    settings: Settings,
) -> DocumentExportSummary:
    """Rewrite only the changed ``<target>`` elements of the uploaded XLIFF 2.2 document."""
    try:
        with core_namespace(XLIFF22_CORE_NS):
            return reconstruct_xliff2_document(
                source_path,
                export_nodes,
                filename=filename,
                target_locale=target_locale,
                settings=settings,
                profile=PROFILE_22,
            )
    except CatDomainError as exc:
        raise relabel_error(exc) from None


__all__ = ["reconstruct_xliff22_document"]
