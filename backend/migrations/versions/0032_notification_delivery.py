"""Add the durable notification delivery outbox, preferences and delivery operations (Phase 19).

Revision ID: 0032_notification_delivery
Revises: 0031_sla_automation
Create Date: 2027-01-08 09:00:00.000000+00:00

Why a migration is genuinely required
-------------------------------------
Phase 18 already writes in-app notifications inside the transaction that produced the escalation.
Phase 19 adds a *second delivery channel* (email) that cannot be written synchronously with that
transaction — an SMTP call inside a request or inside the SLA worker's per-stage transaction would
either block the workflow mutation on a remote server or lose the intent to deliver when the process
dies. The database therefore has to hold the intent, the claim state, the attempt history and the
user's preferences:

* `notification_deliveries` — one durable row per `(notification, channel)`. The intent to deliver is
  committed **with** the notification and can never be silently lost; a rollback leaves neither row.
* `notification_delivery_attempts` — immutable, append-only attempt history (accepted / retryable /
  terminal / suppressed), so a disputed send can be reconstructed from evidence.
* `notification_preferences` — organisation-scoped per-user channel/category preferences, applied at
  delivery time rather than baked into the notification.
* `notification_delivery_runs` — one truthful row per run-once delivery invocation (health).
* `operational_job_locks` — a single compare-and-set lock row that prevents two operational cycles
  (SLA evaluation + notification delivery) from overlapping.

Plus one **nullable** column, `notifications.category`. `NULL` means "derive the category from the
existing `kind`", which is exactly the pre-Phase-19 semantics: no backfill is performed and no
existing notification is rewritten.

Upgrade behavior
----------------
1. `notification_deliveries` — unique `(notification_id, channel)` (one delivery per channel per
   notification) and unique `(organisation_id, idempotency_key)` (a replayed event cannot enqueue a
   second delivery); `status IN ('pending','processing','delivered','retryable_failed','failed',
   'suppressed')`; `attempt_count >= 0`; `max_attempts >= 0` where `0` means "deployment policy".
2. `notification_delivery_attempts` — unique `(delivery_id, attempt_number)`.
3. `notification_preferences` — unique `(organisation_id, user_id)`.
4. `notification_delivery_runs` — counters for one invocation.
5. `operational_job_locks` — primary key `lock_key`.

No SMTP credential, password, token or recipient address is stored in any of these tables: the email
address is resolved from `users` at delivery time, and the transport configuration lives only in the
process environment.

Downgrade behavior
------------------
Fail closed. If any delivery, attempt, preference or run row exists, the downgrade refuses with a
`RuntimeError` *before* dropping anything: the delivery ledgers are the evidence of what was sent,
when, and with which attempt outcome, and silently destroying them would make a disputed notification
unreconstructable. An operator who really wants to remove the feature must first archive or delete
those records explicitly.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0032_notification_delivery"
down_revision = "0031_sla_automation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. Durable outbox: one row per (notification, channel) ────────────────
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "notification_id",
            sa.String(36),
            sa.ForeignKey("notifications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "recipient_user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("category", sa.String(48), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("template_key", sa.String(64), nullable=False, server_default=""),
        sa.Column("template_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_owner", sa.String(64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_class", sa.String(120), nullable=False, server_default=""),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provider_message_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suppressed_reason", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "notification_id", "channel", name="uq_notification_delivery_channel"
        ),
        sa.UniqueConstraint(
            "organisation_id", "idempotency_key", name="uq_notification_delivery_idempotency"
        ),
        sa.CheckConstraint(
            "channel IN ('in_app','email')", name="ck_notification_delivery_channel"
        ),
        sa.CheckConstraint(
            "status IN ('pending','processing','delivered','retryable_failed','failed',"
            "'suppressed','unknown')",
            name="ck_notification_delivery_status",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_notification_delivery_attempts_nonneg"),
        sa.CheckConstraint("max_attempts >= 0", name="ck_notification_delivery_max_attempts"),
        sa.CheckConstraint(
            "template_version >= 1", name="ck_notification_delivery_template_version"
        ),
    )
    op.create_index(
        "ix_notification_delivery_due", "notification_deliveries", ["status", "next_attempt_at"]
    )
    op.create_index(
        "ix_notification_delivery_org_due",
        "notification_deliveries",
        ["organisation_id", "status", "next_attempt_at"],
    )
    op.create_index(
        "ix_notification_delivery_expiry", "notification_deliveries", ["status", "lease_expires_at"]
    )
    op.create_index(
        "ix_notification_delivery_recipient",
        "notification_deliveries",
        ["organisation_id", "recipient_user_id", "channel"],
    )
    op.create_index(
        "ix_notification_delivery_notification", "notification_deliveries", ["notification_id"]
    )

    # ── 2. Immutable attempt history ──────────────────────────────────────────
    op.create_table(
        "notification_delivery_attempts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "delivery_id",
            sa.String(36),
            sa.ForeignKey("notification_deliveries.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("error_class", sa.String(120), nullable=False, server_default=""),
        sa.Column("provider_name", sa.String(32), nullable=False, server_default=""),
        sa.Column("provider_message_id", sa.String(255), nullable=False, server_default=""),
        sa.Column("retry_delay_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "delivery_id", "attempt_number", name="uq_notification_attempt_number"
        ),
        sa.CheckConstraint("attempt_number >= 1", name="ck_notification_attempt_number"),
        sa.CheckConstraint(
            # ``started`` is a write-ahead marker persisted before an external send; ``unknown``
            # records an attempt whose acceptance could not be established (never auto-retried).
            "outcome IN ('accepted','retryable_failure','terminal_failure','suppressed',"
            "'started','unknown')",
            name="ck_notification_attempt_outcome",
        ),
    )
    op.create_index(
        "ix_notification_attempt_delivery", "notification_delivery_attempts", ["delivery_id"]
    )
    op.create_index(
        "ix_notification_attempt_org_created",
        "notification_delivery_attempts",
        ["organisation_id", "created_at"],
    )

    # ── 3. Per-user delivery preferences ──────────────────────────────────────
    op.create_table(
        "notification_preferences",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("in_app_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("category_overrides_json", sa.JSON(), nullable=False),
        sa.Column(
            "email_frequency", sa.String(16), nullable=False, server_default="immediate"
        ),
        sa.Column("digest_window_seconds", sa.Integer(), nullable=False, server_default="86400"),
        sa.Column("updated_by_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "organisation_id", "user_id", name="uq_notification_preference_user"
        ),
        sa.CheckConstraint(
            "email_frequency IN ('immediate','daily_digest')",
            name="ck_notification_preference_frequency",
        ),
        sa.CheckConstraint(
            "digest_window_seconds BETWEEN 900 AND 604800",
            name="ck_notification_preference_digest_window",
        ),
    )
    op.create_index(
        "ix_notification_preference_user", "notification_preferences", ["user_id"]
    )

    # ── 4. Run records (worker health) ────────────────────────────────────────
    op.create_table(
        "notification_delivery_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("organisation_id", sa.String(36), nullable=True),
        sa.Column("worker_id", sa.String(64), nullable=False),
        sa.Column("mode", sa.String(32), nullable=False, server_default="once"),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("transport_backend", sa.String(32), nullable=False, server_default=""),
        sa.Column("email_configured", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("batch_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("claimed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("delivered", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("suppressed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("deferred", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("retried", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped", sa.Integer(), nullable=False, server_default="0"),
        # Deliveries whose acceptance reply was lost during the run: neither delivered nor failed, and
        # never retried automatically. Counted explicitly so a run summary stays complete.
        sa.Column("unconfirmed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_class", sa.String(120), nullable=False, server_default=""),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint(
            "status IN ('running','succeeded','failed')", name="ck_notification_run_status"
        ),
    )
    op.create_index(
        "ix_notification_run_started", "notification_delivery_runs", ["started_at"]
    )
    op.create_index(
        "ix_notification_run_org_started",
        "notification_delivery_runs",
        ["organisation_id", "started_at"],
    )

    # ── 5. Overlap guard for the operational cycle ────────────────────────────
    op.create_table(
        "operational_job_locks",
        sa.Column("lock_key", sa.String(64), primary_key=True),
        sa.Column("owner", sa.String(64), nullable=False),
        sa.Column("note", sa.String(255), nullable=False, server_default=""),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "expires_at >= acquired_at", name="ck_operational_job_lock_window"
        ),
    )

    # ── 6. Additive category column on the existing notification record ───────
    # NULL means "derive the category from the Phase 17/18 `kind`", so every existing notification
    # keeps exactly the meaning it had. No backfill: a guessed category would be fabricated data.
    op.add_column(
        "notifications", sa.Column("category", sa.String(48), nullable=True)
    )


def downgrade() -> None:
    bind = op.get_bind()
    deliveries = bind.execute(sa.text("SELECT COUNT(*) FROM notification_deliveries")).scalar() or 0
    attempts = (
        bind.execute(sa.text("SELECT COUNT(*) FROM notification_delivery_attempts")).scalar() or 0
    )
    preferences = (
        bind.execute(sa.text("SELECT COUNT(*) FROM notification_preferences")).scalar() or 0
    )
    runs = bind.execute(sa.text("SELECT COUNT(*) FROM notification_delivery_runs")).scalar() or 0
    locks = bind.execute(sa.text("SELECT COUNT(*) FROM operational_job_locks")).scalar() or 0
    if deliveries or attempts or preferences or runs or locks:
        raise RuntimeError(
            "Refusing to downgrade migration 0032_notification_delivery: "
            f"{deliveries} delivery record(s), {attempts} delivery attempt(s), "
            f"{preferences} preference row(s), {runs} delivery run(s) and {locks} operational "
            "lock row(s) exist. Dropping these tables would destroy the evidence of which "
            "notification was delivered on which channel, when, with which attempt outcome and "
            "error class. Archive or remove those records first."
        )

    op.drop_column("notifications", "category")
    op.drop_table("operational_job_locks")
    op.drop_index("ix_notification_run_org_started", table_name="notification_delivery_runs")
    op.drop_index("ix_notification_run_started", table_name="notification_delivery_runs")
    op.drop_table("notification_delivery_runs")
    op.drop_index("ix_notification_preference_user", table_name="notification_preferences")
    op.drop_table("notification_preferences")
    op.drop_index(
        "ix_notification_attempt_org_created", table_name="notification_delivery_attempts"
    )
    op.drop_index("ix_notification_attempt_delivery", table_name="notification_delivery_attempts")
    op.drop_table("notification_delivery_attempts")
    op.drop_index("ix_notification_delivery_notification", table_name="notification_deliveries")
    op.drop_index("ix_notification_delivery_recipient", table_name="notification_deliveries")
    op.drop_index("ix_notification_delivery_expiry", table_name="notification_deliveries")
    op.drop_index("ix_notification_delivery_org_due", table_name="notification_deliveries")
    op.drop_index("ix_notification_delivery_due", table_name="notification_deliveries")
    op.drop_table("notification_deliveries")
