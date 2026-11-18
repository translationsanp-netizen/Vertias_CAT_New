"""Android localization resource filter (``res/values/strings.xml`` and friends).

A dedicated specialist workflow — **not** the generic XML filter. It understands the
Android resource grammar (``<string>``, ``<string-array>``/``<item>``, ``<plurals>``/
``<item quantity>``), keeps every plural variant a distinct CAT segment, protects Android
``String.format`` placeholders and ``<xliff:g>`` payloads, and reconstructs the original
file byte-for-byte outside the values it is explicitly allowed to rewrite.

Public surface:

- :func:`is_android_resource_document` — structural evidence gate used by the detector;
- :func:`parse_android_resources_document` — import into canonical CAT nodes/segments;
- :func:`reconstruct_android_resources_document` — byte-surgical export.
"""

from app.filters.android_resources.document import (
    PLURAL_QUANTITIES,
    AndroidDocument,
    AndroidResourceItem,
    android_resource_evidence,
    is_android_resource_document,
    load_android_document,
)
from app.filters.android_resources.exporter import (
    reconstruct_android_resources_document,
)
from app.filters.android_resources.parser import parse_android_resources_document

__all__ = [
    "PLURAL_QUANTITIES",
    "AndroidDocument",
    "AndroidResourceItem",
    "android_resource_evidence",
    "is_android_resource_document",
    "load_android_document",
    "parse_android_resources_document",
    "reconstruct_android_resources_document",
]
