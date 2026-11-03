"""Add Release 1 composite and foreign-key indexes for QA, segments, versions, and audit queries.

Revision ID: 0004_release1_performance_indexes
Revises: 0003_enterprise_workflow_and_collaboration
Create Date: 2026-11-03 08:00:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0004_release1_performance_indexes"
down_revision: Union[str, None] = "0003_enterprise_workflow_and_collaboration"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEX_DDL: tuple[tuple[str, str], ...] = (
    (
        "ix_qa_findings_segment_rev",
        "CREATE INDEX IF NOT EXISTS ix_qa_findings_segment_rev ON qa_findings (segment_id, revision_no)",
    ),
    (
        "ix_segments_doc_source_hash",
        "CREATE INDEX IF NOT EXISTS ix_segments_doc_source_hash ON segments (document_id, source_hash)",
    ),
    (
        "ix_segments_node_id",
        "CREATE INDEX IF NOT EXISTS ix_segments_node_id ON segments (node_id)",
    ),
    (
        "ix_sfv_org_state_updated",
        "CREATE INDEX IF NOT EXISTS ix_sfv_org_state_updated ON source_file_versions (organisation_id, state, updated_at)",
    ),
    (
        "ix_audit_org_created",
        "CREATE INDEX IF NOT EXISTS ix_audit_org_created ON audit_events (organisation_id, created_at)",
    ),
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")
    for _, create_sql in _INDEX_DDL:
        op.execute(create_sql)


def downgrade() -> None:
    for idx_name, _ in reversed(_INDEX_DDL):
        op.execute(f"DROP INDEX IF EXISTS {idx_name}")
