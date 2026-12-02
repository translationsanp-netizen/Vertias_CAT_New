"""Resolve the current Alembic head from the scripts, instead of a literal in each test module.

Why this exists
---------------
Every phase's PostgreSQL suite has a test of the shape "upgrade from my base, then `alembic upgrade head`, then
assert the chain arrived at ... the head". Written with a literal (`HEAD = "0038_identity_federation"`) that
assertion is true only until the next phase adds a migration: at that moment a *correct* migration makes six
unrelated test modules fail, and the tempting fix is to edit eight literals, which resets the same trap for the
next phase. This is the same defect class the Phase 24 review found in `scripts/verify_migrations.sh` (a stale
`0037_report_subscriptions` pinned in CI).

The fix here keeps the assertion's teeth. Each module still names the revision *its own* phase introduced
(`BASE_OF_PHASE` / `PHASE_REVISION`), and asserts:

* the chain from that base reaches **the** current head, and
* exactly one head exists (a branched chain is a real failure, not a revision mismatch), and
* the phase's own tables exist at head and did not exist at its base — the "additive" claim, tested directly
  rather than inferred from a table count that later phases own.

So a later phase adding tables is fine (the count is no longer pinned to a global total), while a broken or
branched chain still fails.
"""

from __future__ import annotations

from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]

_cached: str | None = None


def resolved_head() -> str:
    """The single head revision of the migration graph, read from the scripts."""
    global _cached
    if _cached is not None:
        return _cached
    from alembic.config import Config as AlembicConfig
    from alembic.script import ScriptDirectory

    cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    heads = ScriptDirectory.from_config(cfg).get_heads()
    if len(heads) != 1:
        raise AssertionError(f"The migration chain must have exactly one head, found {heads}.")
    _cached = heads[0]
    return _cached


def table_names(inspector_conn) -> set[str]:
    """Every application table, excluding Alembic's bookkeeping."""
    from sqlalchemy import inspect

    return set(inspect(inspector_conn).get_table_names()) - {"alembic_version"}


def assert_schema_matches_metadata(conn, *, phase_tables: set[str] | None = None) -> set[str]:
    """Assert the migrated schema and the ORM metadata describe the same tables.

    This replaces the old per-phase `len(tables) == 95` assertion. A count has to be edited by every later phase
    (and a correct migration therefore breaks earlier suites), while this comparison is both self-maintaining and
    a stronger statement: a migration that creates a table the ORM does not know about fails, and so does a model
    whose table no migration creates.
    """
    from app.db.models import Base

    tables = table_names(conn)
    expected = set(Base.metadata.tables)
    missing = expected - tables
    extra = tables - expected
    assert not missing, f"ORM metadata declares tables the migration did not create: {sorted(missing)}"
    assert not extra, f"the migration created tables the ORM does not declare: {sorted(extra)}"
    if phase_tables is not None:
        assert phase_tables.issubset(tables), sorted(phase_tables - tables)
    return tables
