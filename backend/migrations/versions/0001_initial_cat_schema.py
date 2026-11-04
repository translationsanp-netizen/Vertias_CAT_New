"""Initial TMU CAT Platform relational schema and trigram search index.

Revision ID: 0001_initial_cat_schema
Revises: None
Create Date: 2026-10-27 06:00:00
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial_cat_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")
        op.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm') THEN
                    CREATE EXTENSION IF NOT EXISTS pg_trgm;
                END IF;
            END $$;
            """
        )

    op.create_table(
        "organisations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("slug", sa.String(120), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('admin','pm','translator','reviewer')", name="ck_users_role"),
    )

    op.create_table(
        "translation_memories",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("source_locale", sa.String(32), nullable=False),
        sa.Column("target_locale", sa.String(32), nullable=False),
        sa.Column("is_writable", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "termbases",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "projects",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("source_locale", sa.String(32), nullable=False),
        sa.Column("target_locale", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("segmentation_profile_version", sa.String(64), nullable=False),
        sa.Column("primary_tm_id", sa.String(36), sa.ForeignKey("translation_memories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("primary_termbase_id", sa.String(36), sa.ForeignKey("termbases.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('draft','active','in_review','qa','completed','archived')", name="ck_projects_status"),
        sa.CheckConstraint("source_locale <> '' AND target_locale <> ''", name="ck_projects_locales_nonempty"),
    )
    op.create_index("ix_projects_org_status", "projects", ["organisation_id", "status"])

    size_col_type = sa.Integer() if dialect == "sqlite" else sa.BigInteger()
    op.create_table(
        "artifacts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("object_key", sa.String(512), nullable=False),
        sa.Column("original_filename", sa.String(512), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", size_col_type, nullable=False),
        sa.Column("media_type", sa.String(160), nullable=False),
        sa.Column("lifecycle_state", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('source','skeleton','preview','export','xliff_export','report','tm_import','term_import')", name="ck_artifacts_kind"),
        sa.CheckConstraint("lifecycle_state IN ('quarantined','stored','rejected','archived')", name="ck_artifacts_lifecycle"),
        sa.CheckConstraint("size_bytes >= 0", name="ck_artifacts_size_nonneg"),
        sa.UniqueConstraint("organisation_id", "object_key", name="uq_artifacts_org_object_key"),
    )
    op.create_index("ix_artifacts_org_sha256", "artifacts", ["organisation_id", "sha256"])

    op.create_table(
        "source_file_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_artifact_id", sa.String(36), sa.ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("logical_filename", sa.String(512), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("detected_format", sa.String(64), nullable=False),
        sa.Column("filter_id", sa.String(64), nullable=False),
        sa.Column("filter_version", sa.String(32), nullable=False),
        sa.Column("extraction_options_json", sa.JSON(), nullable=False),
        sa.Column("segmentation_profile_version", sa.String(64), nullable=False),
        sa.Column("source_locale", sa.String(32), nullable=False),
        sa.Column("target_locale", sa.String(32), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("state IN ('uploaded','parsing','ready','failed','superseded')", name="ck_sfv_state"),
        sa.UniqueConstraint("project_id", "version_number", "logical_filename", name="uq_sfv_project_file_version"),
    )
    op.create_index("ix_sfv_project_state", "source_file_versions", ["project_id", "state"])

    op.create_table(
        "document_models",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_file_version_id", sa.String(36), sa.ForeignKey("source_file_versions.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("skeleton_artifact_id", sa.String(36), sa.ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("format", sa.String(64), nullable=False),
        sa.Column("part_inventory_json", sa.JSON(), nullable=False),
        sa.Column("warnings_json", sa.JSON(), nullable=False),
        sa.Column("stats_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "document_nodes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("parent_id", sa.String(36), sa.ForeignKey("document_nodes.id", ondelete="CASCADE"), nullable=True),
        sa.Column("node_type", sa.String(64), nullable=False),
        sa.Column("story_kind", sa.String(64), nullable=False),
        sa.Column("part_name", sa.String(255), nullable=False),
        sa.Column("structural_path", sa.String(512), nullable=False),
        sa.Column("breadcrumb", sa.String(512), nullable=False),
        sa.Column("locator_json", sa.JSON(), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False),
        sa.Column("translatable", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("document_id", "order_index", name="uq_doc_nodes_order"),
    )
    op.create_index("ix_doc_nodes_doc_part", "document_nodes", ["document_id", "part_name"])

    op.create_table(
        "segments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("node_id", sa.String(36), sa.ForeignKey("document_nodes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("natural_key", sa.String(64), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("ordinal_in_node", sa.Integer(), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("source_plain", sa.Text(), nullable=False),
        sa.Column("source_norm", sa.Text(), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("context_hash", sa.String(64), nullable=False),
        sa.Column("tag_signature", sa.String(512), nullable=False),
        sa.Column("word_count", sa.Integer(), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("current_revision_no", sa.Integer(), nullable=False),
        sa.Column("current_target_text", sa.Text(), nullable=False),
        sa.Column("current_target_plain", sa.Text(), nullable=False),
        sa.Column("has_blocking_qa", sa.Boolean(), nullable=False),
        sa.Column("qa_warning_count", sa.Integer(), nullable=False),
        sa.Column("lease_user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('untranslated','draft','translated','confirmed','reviewed','locked')", name="ck_segments_status"),
        sa.CheckConstraint("ordinal >= 1", name="ck_segments_ordinal_pos"),
        sa.CheckConstraint("current_revision_no >= 0", name="ck_segments_rev_nonneg"),
        sa.UniqueConstraint("document_id", "natural_key", name="uq_segments_doc_natural_key"),
        sa.UniqueConstraint("document_id", "ordinal", name="uq_segments_doc_ordinal"),
    )
    op.create_index("ix_segments_doc_status", "segments", ["document_id", "status"])
    op.create_index("ix_segments_project_hash", "segments", ["project_id", "source_hash"])

    op.create_table(
        "inline_tags",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("segment_id", sa.String(36), sa.ForeignKey("segments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("tag_code", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("pair_code", sa.String(32), nullable=True),
        sa.Column("display_label", sa.String(128), nullable=False),
        sa.Column("native_ref_json", sa.JSON(), nullable=False),
        sa.Column("protected_text", sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('open','close','standalone','placeholder','structure')", name="ck_inline_tags_kind"),
        sa.UniqueConstraint("segment_id", "sequence_no", name="uq_inline_tags_seg_seq"),
        sa.UniqueConstraint("segment_id", "tag_code", "kind", name="uq_inline_tags_code_kind"),
    )

    op.create_table(
        "segment_revisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("segment_id", sa.String(36), sa.ForeignKey("segments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("based_on_revision_no", sa.Integer(), nullable=False),
        sa.Column("target_text", sa.Text(), nullable=False),
        sa.Column("target_plain", sa.Text(), nullable=False),
        sa.Column("tag_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("author_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("origin IN ('human','tm','mt','import','leverage','review_edit')", name="ck_seg_rev_origin"),
        sa.CheckConstraint("revision_no >= 1", name="ck_seg_rev_pos"),
        sa.UniqueConstraint("segment_id", "revision_no", name="uq_seg_rev_no"),
        sa.UniqueConstraint("segment_id", "idempotency_key", name="uq_seg_rev_idempotency"),
    )

    op.create_table(
        "qa_findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("document_models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("segment_id", sa.String(36), sa.ForeignKey("segments.id", ondelete="CASCADE"), nullable=True),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("can_override", sa.Boolean(), nullable=False),
        sa.Column("overridden", sa.Boolean(), nullable=False),
        sa.Column("override_reason", sa.Text(), nullable=True),
        sa.Column("overridden_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("overridden_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("severity IN ('error','warning','info')", name="ck_qa_severity"),
        sa.CheckConstraint("scope IN ('segment','document','export')", name="ck_qa_scope"),
    )
    op.create_index("ix_qa_doc_severity", "qa_findings", ["document_id", "severity", "overridden"])

    op.create_table(
        "tm_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tm_id", sa.String(36), sa.ForeignKey("translation_memories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source_locale", sa.String(32), nullable=False),
        sa.Column("target_locale", sa.String(32), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("target_text", sa.Text(), nullable=False),
        sa.Column("source_plain", sa.Text(), nullable=False),
        sa.Column("target_plain", sa.Text(), nullable=False),
        sa.Column("source_norm", sa.Text(), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("context_hash", sa.String(64), nullable=True),
        sa.Column("tag_signature", sa.String(512), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("provenance_json", sa.JSON(), nullable=False),
        sa.Column("usage_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('approved','unapproved','deprecated')", name="ck_tm_entries_status"),
    )
    op.create_index("ix_tm_exact", "tm_entries", ["tm_id", "source_locale", "target_locale", "source_hash"])
    op.create_index("ix_tm_context", "tm_entries", ["tm_id", "source_locale", "target_locale", "context_hash"])

    if dialect == "sqlite":
        op.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS tm_entries_fts USING fts5(
                entry_id UNINDEXED,
                tm_id UNINDEXED,
                source_locale UNINDEXED,
                target_locale UNINDEXED,
                source_norm,
                target_plain,
                tokenize='trigram'
            )
            """
        )
    elif dialect == "postgresql":
        op.execute(
            """
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm') THEN
                    CREATE INDEX IF NOT EXISTS ix_tm_source_trgm ON tm_entries USING gin (source_norm gin_trgm_ops);
                END IF;
            END $$;
            """
        )

    op.create_table(
        "term_concepts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("termbase_id", sa.String(36), sa.ForeignKey("termbases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("domain", sa.String(128), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "terms",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("concept_id", sa.String(36), sa.ForeignKey("term_concepts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("termbase_id", sa.String(36), sa.ForeignKey("termbases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("locale", sa.String(32), nullable=False),
        sa.Column("term_text", sa.String(512), nullable=False),
        sa.Column("term_norm", sa.String(512), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("part_of_speech", sa.String(64), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('preferred','admitted','forbidden')", name="ck_terms_status"),
    )
    op.create_index("ix_terms_tb_locale_norm", "terms", ["termbase_id", "locale", "term_norm"])

    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=True),
        sa.Column("source_file_version_id", sa.String(36), sa.ForeignKey("source_file_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("job_type", sa.String(32), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("current_stage", sa.String(64), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("input_artifact_id", sa.String(36), sa.ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("output_artifact_id", sa.String(36), sa.ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("user_message", sa.Text(), nullable=False),
        sa.Column("diagnostics_json", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("job_type IN ('ingest','export_docx','export_xliff','tm_import','term_import')", name="ck_jobs_type"),
        sa.CheckConstraint("state IN ('queued','running','succeeded','failed_retryable','failed_final')", name="ck_jobs_state"),
        sa.UniqueConstraint("organisation_id", "idempotency_key", name="uq_jobs_org_idempotency"),
    )
    op.create_index("ix_jobs_project_created", "processing_jobs", ["project_id", "created_at"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_project_created", "audit_events", ["project_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TABLE IF EXISTS tm_entries_fts")

    op.drop_table("audit_events")
    op.drop_table("processing_jobs")
    op.drop_table("terms")
    op.drop_table("term_concepts")
    op.drop_table("tm_entries")
    op.drop_table("qa_findings")
    op.drop_table("segment_revisions")
    op.drop_table("inline_tags")
    op.drop_table("segments")
    op.drop_table("document_nodes")
    op.drop_table("document_models")
    op.drop_table("source_file_versions")
    op.drop_table("artifacts")
    op.drop_table("projects")
    op.drop_table("termbases")
    op.drop_table("translation_memories")
    op.drop_table("users")
    op.drop_table("organisations")
