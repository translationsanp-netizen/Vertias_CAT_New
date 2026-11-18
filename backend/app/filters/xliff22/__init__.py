"""OASIS XLIFF 2.2 specialist bilateral workflow (Committee Specification, 13 March 2025).

XLIFF 2.2 is published in two parts — *Part 1: Core* and *Part 2: Extended* — and, unlike 2.1,
it moves the core vocabulary to a **new namespace**:

* the core namespace is ``urn:oasis:names:tc:xliff:document:2.2`` (2.0 and 2.1 share
  ``urn:oasis:names:tc:xliff:document:2.0``), so the namespace *and* the declared ``@version``
  must agree before a document may enter this workflow;
* ``@version`` is an enumeration (``2.0|2.1|2.2``) but this profile accepts only the exact raw
  value ``"2.2"``;
* every 2.0 module keeps its ``…:2.0`` namespace; the new XLIFF-defined namespaces are
  ``itsm:2.0``, ITS and the Plural/Gender/Select module ``urn:oasis:names:tc:xliff:pgs:1.0``;
* the informative Change Tracking extension was **removed** from 2.2 and is preserved only as
  extension data.

This package adds the 2.2 *profile* (root/namespace/version dispatch, Core deltas, PGS module,
``<note>/@ref``, ITS structure, removed Change Tracking) on top of the shared 2.x engine, and
never re-implements it. See ``docs/xliff22-interchange-workflow.md`` for the module capability
matrix and the requirement→code→test evidence table.
"""

from app.filters.xliff22.dialect import (
    CHANGE_TRACKING_NS,
    ITS_NS,
    ITSM_NS,
    PGS_NS,
    XLIFF22_CORE_NS,
    XLIFF22_VERSION,
)
from app.filters.xliff22.profile import CAPABILITY_22, PROFILE_22

__all__ = [
    "CAPABILITY_22",
    "CHANGE_TRACKING_NS",
    "ITSM_NS",
    "ITS_NS",
    "PGS_NS",
    "PROFILE_22",
    "XLIFF22_CORE_NS",
    "XLIFF22_VERSION",
]
