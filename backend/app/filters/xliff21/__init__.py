"""OASIS XLIFF 2.1 specialist bilateral workflow (OASIS Standard, 13 February 2018).

XLIFF 2.1 is a *version* of the XLIFF 2.x core vocabulary, not a new document model:

* the core namespace is unchanged (``urn:oasis:names:tc:xliff:document:2.0``) and so is the
  core XML Schema, therefore **the namespace proves nothing** and the declared ``@version``
  is the only discriminator;
* every XLIFF 2.0 module keeps its ``…:2.0`` namespace;
* the new XLIFF-defined namespaces are the W3C ITS namespace and ``urn:…:xliff:itsm:2.1``;
* Change Tracking was demoted to an informative extension;
* 2.2 moved the core namespace to ``…:document:2.2`` and is explicitly out of scope here.

This package adds the 2.1 *profile* (root/version dispatch, ITS Module validation, Change
Tracking validation) on top of the shared 2.x engine, and never re-implements it.
"""

from app.filters.xliff21.dialect import (
    CHANGE_TRACKING_NS,
    ITS_NS,
    ITSM_NS,
    XLIFF21_CORE_NS,
    XLIFF21_VERSION,
    XLIFF22_CORE_NS,
)
from app.filters.xliff21.profile import PROFILE_21

__all__ = [
    "CHANGE_TRACKING_NS",
    "ITSM_NS",
    "ITS_NS",
    "PROFILE_21",
    "XLIFF21_CORE_NS",
    "XLIFF21_VERSION",
    "XLIFF22_CORE_NS",
]
