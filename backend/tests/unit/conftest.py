"""Shared pytest configuration for the unit suite.

Only fixture *registration* lives here. The Phase 25 application fixture is defined next to its environment
helpers in ``tests/integration/phase25_support.py`` (the same arrangement Phase 24 uses); importing it here makes
it available to every unit module without each one re-importing the name, which also avoids the name being
shadowed by a test parameter of the same name.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integration"))

from phase25_support import phase25_env

__all__ = ["phase25_env"]
