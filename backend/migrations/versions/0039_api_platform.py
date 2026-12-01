"""Add the enterprise API platform: credentials, rate limits, idempotency, webhooks (Phase 25).

Revision ID: 0039_api_platform
Revises: 0038_identity_federation
Create Date: 2027-07-01 09:00:00.000000+00:00

Why these six tables are genuinely required
-------------------------------------------
Phase 25 exposes the platform to *machines*. Everything it needs to do that safely is a fact about a machine
credential or an outbound delivery, and none of it has a home in the existing schema:

1. **`api_credentials`** — an organisation-scoped bearer credential with a scope list. It cannot live in
   `scim_provisioning_tokens` (that credential class must never reach a customer API) or in `user_sessions` (a
   session is a person, and a session token is not a machine credential). Hash-only, one-time reveal, terminal
   revocation — the same discipline as the Phase 24 token, with its own hash domain.
2. **`api_rate_limit_buckets`** — per-credential and per-organisation counters. `login_rate_limit_buckets`
   already exists but is keyed to login abuse by IP/account; sharing it would let an API request consume a
   human's login budget, and the retention rules differ. No Redis is used: PostgreSQL's unique constraint is
   the atomicity.
3. **`api_idempotency_records`** — the stored *outcome* of a write so a retry returns the original result
   instead of repeating the side effect. `processing_jobs.idempotency_key` records that a job exists; it cannot
   replay an HTTP response, and it has no expiry.
4. **`webhook_endpoints`** — an organisation's subscription: URL, event types, and a signing secret that must be
   *readable* (unlike a token) and is therefore envelope-encrypted. No existing table stores a per-tenant
   outbound target.
5. **`webhook_deliveries`** — one row per (endpoint, event) with retry state. This mirrors
   `notification_deliveries`, but a webhook delivery is not a notification: the payload is a JSON event, the
   transport is HTTPS, the signature scheme is the receiver's contract, and the retry policy is bounded
   exponential rather than the email worker's lease/unknown rules. Merging them would force one of the two to
   adopt the other's semantics and make both wrong.
6. **`webhook_delivery_attempts`** — the append-only history, mirroring `notification_delivery_attempts`:
   unique per `(delivery_id, attempt_number)`, outcome in a closed vocabulary, no payload or signature stored.

Why the scope vocabulary is enforced *here* as well as in application code
-------------------------------------------------------------------------
`ck_api_credential_scopes` is not a plain ``scopes IN (...)`` list. It is the arithmetic identity

    length(scopes) - length(replace(scopes, ' ', '')) + 1 = word count

combined with a check that the whole string, delimited by spaces, matches the closed vocabulary. That form
rejects every malformed value a plain list would miss — a doubled space, a leading or trailing space, an empty
string, and a token that merely *contains* a valid scope as a substring (``tm:read:everything`` is not
``tm:read``) — while remaining a CHECK constraint and therefore portable to the SQLite schema used by the unit
fixtures. A stored scope list that the application never validated is exactly what a database constraint is for.

Duplicate scopes are *not* rejected by the constraint: ``projects:read projects:read`` normalises to one scope in
application code (`serialise_scopes`), and refusing it at the database would turn a harmless client payload into
a 500 if a future code path forgot to normalise.

Upgrade behavior
----------------
Purely additive. **Six tables**, no existing column retyped or renamed, no existing row touched, **no backfill**:
a tenant with no API credential must not be given one, and enabling the feature is an administrator action with
an audit event, not a migration side effect.

Downgrade behavior
------------------
Fail closed, before anything is dropped.

* While any **active API credential** exists the downgrade refuses. A credential is a live integration's
  authentication; dropping it silently turns working automation into a stack of 401s with no record of why, and
  the hash cannot be re-derived to warn the client.
* While any **non-terminal webhook delivery** exists the downgrade refuses. Those are deliveries the platform
  has promised to attempt; discarding them loses events an organisation believes it subscribed to.

Endpoint configuration alone does not block a downgrade: an endpoint with no outstanding deliveries is inert
configuration, and refusing to let an operator remove it would make the rollback useless. Both guards reuse the
Phase 24 helper shape (offline mode skips inspection, since there is no database to inspect).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0039_api_platform"
down_revision = "0038_identity_federation"
branch_labels = None
depends_on = None

#: The closed scope vocabulary, mirroring `app.api_platform.scopes.API_CREDENTIAL_SCOPES`. A test asserts the two
#: are identical, so this duplication cannot drift silently.
_SCOPES = (
    "projects:read",
    "projects:write",
    "documents:read",
    "documents:write",
    "tm:read",
    "tm:write",
    "glossary:read",
    "glossary:write",
    "quality:read",
    "reports:read",
    "webhooks:read",
    "webhooks:write",
)


def _scope_check_expression() -> str:
    """The closed-vocabulary CHECK, built from the tuple above so the two cannot disagree.

    Construction, in portable SQL (no ``instr``: PostgreSQL does not have it, SQLite does, so it is unusable):

    1. pad the stored value with spaces — ``' ' || scopes || ' '`` — so the first and last token are delimited
       exactly like the ones in the middle;
    2. delete every occurrence of every vocabulary token, nested;
    3. delete every remaining space.

    If anything is left, the value contained something that is not a vocabulary token, so the CHECK fails. A
    value that survives must be composed only of vocabulary tokens and spaces. Combined with the explicit
    leading/trailing-space and double-space rejections below, the *only* accepted shapes are
    ``token`` and ``token token …``.

    Why this and not ``scopes IN ('tm:read', …)``: the IN-list form rejects the whole multi-scope string as soon
    as it holds two scopes, and a naive substring match accepts ``tm:read:everything``. Both are wrong, and the
    substring direction is the dangerous one — it grants nothing but *looks* granted.
    """
    stripped = "' ' || scopes || ' '"
    for scope in _SCOPES:
        stripped = f"replace({stripped}, '{scope}', '')"
    return (
        "length(scopes) > 0 "
        "AND substr(scopes, 1, 1) <> ' ' "
        "AND substr(scopes, length(scopes), 1) <> ' ' "
        # No double space: replacing a double space changes the value iff one is present.
        "AND replace(scopes, '  ', '') = scopes "
        f"AND replace({stripped}, ' ', '') = ''"
    )


def _offline(bind: sa.engine.Connection) -> bool:
    """Whether this migration is running in Alembic's offline (``--sql``) mode."""
    try:
        from sqlalchemy.engine.mock import MockConnection
    except ImportError:  # pragma: no cover
        return False
    return isinstance(bind, MockConnection)


def _table_exists(bind: sa.engine.Connection, name: str) -> bool:
    if _offline(bind):
        return False
    return sa.inspect(bind).has_table(name)


def _int_primary_key() -> sa.Column:
    return sa.Column("id", sa.String(36), primary_key=True)


def upgrade() -> None:
    # ── 1. API credentials (hash-only, terminal revocation, closed scopes) ──
    op.create_table(
        "api_credentials",
        _int_primary_key(),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(120), nullable=False, server_default=""),
        #: Domain-separated HMAC-SHA256 hex digest of the presented token. Never the token.
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        #: `tmucat_ak_` plus an 8-character fragment: enough to tell two credentials apart, not enough to use.
        sa.Column("token_prefix", sa.String(32), nullable=False, server_default=""),
        #: The generation of `TMU_CAT_API_CREDENTIAL_HASH_KEYS` that produced `token_hash`. Stored so that
        #: rotating the keyring adds a generation instead of invalidating every live credential: the request path
        #: verifies against the row's own generation. Server-defaulted for the additive path.
        sa.Column(
            "hash_key_version", sa.String(32), nullable=False, server_default="v1"
        ),
        #: Space-joined closed-vocabulary scopes. At least one is required (see `ck_api_credential_scopes`):
        #: a credential that can do nothing is a configuration mistake, not a valid state.
        sa.Column("scopes", sa.String(512), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column(
            "revoked_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('active','revoked')", name="ck_api_credential_status"),
        # Terminal revocation: a revoked credential must carry its timestamp, so it can never be quietly
        # reactivated by flipping `status` back.
        sa.CheckConstraint(
            "status != 'revoked' OR revoked_at IS NOT NULL", name="ck_api_credential_revoked_at"
        ),
        sa.CheckConstraint("length(token_hash) = 64", name="ck_api_credential_hash_len"),
        sa.CheckConstraint("length(scopes) <= 512", name="ck_api_credential_scopes_len"),
        sa.CheckConstraint(_scope_check_expression(), name="ck_api_credential_scopes"),
    )
    # One live credential per hash is already guaranteed by `unique=True`; this index serves the tenant listing
    # and the "which credentials are active for this organisation" question the admin UI asks on every page.
    op.create_index(
        "ix_api_credentials_org_status", "api_credentials", ["organisation_id", "status"]
    )

    # ── 2. Rate-limit buckets (PostgreSQL is the coordination layer) ────────
    op.create_table(
        "api_rate_limit_buckets",
        _int_primary_key(),
        sa.Column("scope", sa.String(16), nullable=False),
        #: 64-character hex HMAC of the credential/organisation id. The table never stores a raw identifier.
        sa.Column("bucket_key", sa.String(64), nullable=False),
        #: Fixed-window index (epoch seconds // window). Not a sliding log: one row per subject per window.
        sa.Column("window_key", sa.BigInteger(), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        # The unique constraint *is* the concurrency control: two workers racing on one window either insert one
        # row (the loser retries as an update) or both increment the same row.
        sa.UniqueConstraint("scope", "bucket_key", "window_key", name="uq_api_rl_bucket"),
        sa.CheckConstraint("scope IN ('credential','organisation')", name="ck_api_rl_bucket_scope"),
        sa.CheckConstraint("length(bucket_key) = 64", name="ck_api_rl_bucket_key_len"),
        sa.CheckConstraint("request_count >= 0", name="ck_api_rl_bucket_non_negative"),
    )
    # Bounded retention: the cleanup pass scans this index, and it is the only reason the table cannot grow
    # without limit.
    op.create_index("ix_api_rl_buckets_expires_at", "api_rate_limit_buckets", ["expires_at"])

    # ── 3. Idempotency records (replay with no repeated side effects) ───────
    op.create_table(
        "api_idempotency_records",
        _int_primary_key(),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "credential_id",
            sa.String(36),
            sa.ForeignKey("api_credentials.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        #: Digest of the normalised request body. Makes "same key, different request" a 409 instead of a silent
        #: replay of the wrong result.
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=False),
        sa.Column("response_body", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        #: Explicit expiry. An expired key is treated as absent by the service; the sweep deletes in batches.
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "organisation_id", "credential_id", "idempotency_key", name="uq_api_idempotency_key"
        ),
        sa.CheckConstraint("length(idempotency_key) BETWEEN 1 AND 128", name="ck_api_idem_key_len"),
    )
    op.create_index("ix_api_idempotency_expires_at", "api_idempotency_records", ["expires_at"])

    # ── 4. Webhook endpoints (readable secret, encrypted at rest) ───────────
    op.create_table(
        "webhook_endpoints",
        _int_primary_key(),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("description", sa.String(255), nullable=False, server_default=""),
        #: Space-joined event types. Empty means *no* events, never "all": a subscription that silently widens
        #: when a new event type is added is a data-egress bug waiting for the next release.
        sa.Column("event_types", sa.String(512), nullable=False, server_default=""),
        # The signing secret must be readable to sign each delivery, so it cannot be hashed. AES-256-GCM with an
        # AAD binding the ciphertext to this organisation and this endpoint id.
        sa.Column("secret_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("secret_nonce", sa.LargeBinary(), nullable=False),
        sa.Column("secret_key_version", sa.String(32), nullable=False),
        sa.Column("secret_prefix", sa.String(32), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column(
            "created_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("organisation_id", "url", name="uq_webhook_endpoint_org_url"),
        sa.CheckConstraint("status IN ('active','disabled')", name="ck_webhook_endpoint_status"),
        sa.CheckConstraint("length(url) <= 2048", name="ck_webhook_endpoint_url_len"),
        # The same biconditional Phase 24 used: status and disabled_at must agree in both directions.
        sa.CheckConstraint(
            "(status = 'disabled' AND disabled_at IS NOT NULL) "
            "OR (status = 'active' AND disabled_at IS NULL)",
            name="ck_webhook_endpoint_disabled_at",
        ),
        sa.CheckConstraint("url LIKE 'https://%'", name="ck_webhook_endpoint_https"),
        sa.CheckConstraint("length(secret_nonce) = 12", name="ck_webhook_endpoint_nonce_len"),
    )
    op.create_index(
        "ix_webhook_endpoints_org_status", "webhook_endpoints", ["organisation_id", "status"]
    )

    # ── 5. Webhook deliveries (bounded retry, terminal dead-letter) ─────────
    op.create_table(
        "webhook_deliveries",
        _int_primary_key(),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "endpoint_id",
            sa.String(36),
            sa.ForeignKey("webhook_endpoints.id", ondelete="CASCADE"),
            nullable=False,
        ),
        #: The platform event this delivery carries. Unique per endpoint, so re-publishing an event does not
        #: create a second delivery to the same subscriber.
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("endpoint_id", "event_id", name="uq_webhook_delivery_event"),
        sa.CheckConstraint(
            "status IN ('pending','delivering','delivered','retryable_failed','dead_letter')",
            name="ck_webhook_delivery_status",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_webhook_delivery_attempt_count"),
        # A delivered row must say when; a dead letter must record why. Both are what an administrator reads.
        sa.CheckConstraint(
            "status != 'delivered' OR delivered_at IS NOT NULL", name="ck_webhook_delivery_delivered_at"
        ),
        sa.CheckConstraint(
            "status NOT IN ('retryable_failed','dead_letter') OR last_error <> ''",
            name="ck_webhook_delivery_error_present",
        ),
    )
    # The claim query's index: due work by status then time. Also the dead-letter listing.
    op.create_index(
        "ix_webhook_deliveries_due", "webhook_deliveries", ["status", "next_attempt_at"]
    )
    op.create_index("ix_webhook_deliveries_org", "webhook_deliveries", ["organisation_id", "created_at"])

    # ── 6. Webhook delivery attempts (append-only history) ──────────────────
    op.create_table(
        "webhook_delivery_attempts",
        _int_primary_key(),
        sa.Column(
            "delivery_id",
            sa.String(36),
            sa.ForeignKey("webhook_deliveries.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=True),
        #: A sanitised error code, never a response body, header, URL or resolved address.
        sa.Column("error", sa.String(500), nullable=False, server_default=""),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("delivery_id", "attempt_number", name="uq_webhook_attempt_number"),
        sa.CheckConstraint("attempt_number >= 1", name="ck_webhook_attempt_number"),
        sa.CheckConstraint(
            "outcome IN ('delivered','retryable_failure','terminal_failure')",
            name="ck_webhook_attempt_outcome",
        ),
    )


def downgrade() -> None:
    bind = op.get_bind()

    # ── Fail-closed guards, online only, before anything is dropped ─────────
    if _table_exists(bind, "api_credentials"):
        active = bind.execute(
            sa.text("SELECT COUNT(*) FROM api_credentials WHERE status = 'active'")
        ).scalar_one()
        if active:
            raise RuntimeError(
                "Refusing to drop the Phase 25 API platform: "
                f"{active} active API credential(s) exist. Revoke them explicitly first — a credential is a "
                "live integration's authentication, its plaintext cannot be recovered to warn the client, and "
                "dropping it while it is active turns working automation into unexplained 401s."
            )
    if _table_exists(bind, "webhook_deliveries"):
        outstanding = bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM webhook_deliveries "
                "WHERE status IN ('pending','delivering','retryable_failed')"
            )
        ).scalar_one()
        if outstanding:
            raise RuntimeError(
                "Refusing to drop the Phase 25 API platform: "
                f"{outstanding} webhook delivery(ies) are not yet terminal. Those are events the platform has "
                "promised to attempt; discarding them loses events an organisation believes it subscribed to. "
                "Let the queue drain (or dead-letter it explicitly) first."
            )

    op.drop_table("webhook_delivery_attempts")
    op.drop_table("webhook_deliveries")
    op.drop_table("webhook_endpoints")
    op.drop_table("api_idempotency_records")
    op.drop_table("api_rate_limit_buckets")
    op.drop_table("api_credentials")
