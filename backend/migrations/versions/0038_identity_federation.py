"""Add enterprise identity federation: OIDC providers, identity links, SCIM tokens (Phase 24).

Revision ID: 0038_identity_federation
Revises: 0037_report_subscriptions
Create Date: 2027-06-14 09:00:00.000000+00:00

Why these tables are genuinely required
---------------------------------------
Phase 24 adds *federated identity* and *automated provisioning* to an authentication stack that already has
users, sessions, MFA, organisation RBAC and two audit ledgers. It deliberately adds **no new notion of an
identity**: a federated login still ends in an ordinary `user_sessions` row, still passes
`resolve_actor`, still obeys `ORG_MANAGEMENT_ROLES` and still writes `auth_security_events`. Seven things
genuinely had no home:

1. **A provider configuration** — issuer, client id, client *secret* (encrypted), scopes, claim mappings and
   the account-linking policy, all per tenant. No existing table can own this: `organisations` is the tenant
   itself and must not grow a dozen nullable identity columns that are meaningless to tenants not using SSO.
2. **An identity link** — "this external `(issuer, subject)` is this platform user". This is the join that
   makes account linking auditable and *revocable*, and it is the row that prevents the two failure modes the
   phase exists to stop: an unverified email silently binding to an existing account, and one external
   identity resolving to two platform users.
3. **A one-time authorization state** — the PKCE `code_verifier`, `nonce` and `state` for an in-flight
   authorization. It must be stored, single-use and expiring, because a stateless implementation cannot
   detect a replayed callback.
4. **A SCIM provisioning token** — a bearer credential for an external identity provider. It is stored as a
   **hash only**, exactly like a session token, with rotation and revocation.
5. **A directory's id for a user** (`scim_external_ids`) — unique per tenant and per user, so a repeated
   `POST /Users` from a retrying directory is idempotent rather than a duplicate account.
6. **A provisioned group** (`scim_groups`) — the one role a directory group may grant, if an administrator
   mapped one. A group grants nothing on its own.
7. **Group membership** (`scim_group_members`) — unique per `(group, user)`, so a re-pushed membership does
   not multiply rows or grants.

Why the vocabularies are closed
-------------------------------
Every enumerated column below (`status`, `mode`, `link_policy`, `mfa_requirement`, `role`) is a CHECK
constraint rather than free text. A provider status typo would be a provider that is silently always-on or
always-off; a link policy typo would be an authentication bypass. The database is the last line of defence
for both.

Upgrade behavior
----------------
Purely additive. **Seven tables**, no existing column retyped or renamed, no existing index or row modified,
and **no backfill**: a tenant
nobody configured must not be given an invented provider, and an existing user must not be given an invented
identity link — "no link" truthfully means "this person signs in locally".

Downgrade behavior
------------------
Fail closed, in two stages, *before* dropping anything.

* While any **identity link** exists the downgrade refuses. A link is the record of which real person an
  external identity authenticates as; dropping it would silently orphan every federated account and leave the
  audit trail unable to answer "who was that". An operator who wants the feature gone unlinks identities
  explicitly first, which is the auditable path.
* While any **active provider** exists the downgrade refuses. A provider that is enabled is a tenant's live
  sign-in path; dropping it while it is on would lock that tenant out with no record of why.

A tenant that never enabled SSO downgrades cleanly, which is the case the rollback exists for.

Note on `scim_provisioning_tokens`: rows are deleted by the downgrade without a guard. A token is a
credential, not evidence — and once the tables that consume it are gone the token authenticates nothing. The
refusal above exists to make the *decision* deliberate, not to preserve bearer secrets.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0038_identity_federation"
down_revision = "0037_report_subscriptions"
branch_labels = None
depends_on = None

#: The claim-mapping and policy vocabularies, defined once and reused by the CHECK constraints.
_PROVIDER_STATUSES = "'active','disabled'"
_LINK_POLICIES = "'disabled','existing_only','verified_email','auto_provision'"
_MFA_REQUIREMENTS = "'inherit','require','off'"
_SCIM_STATUSES = "'active','revoked'"
#: Roles SCIM group mapping may ever assign. `platform_admin` is deliberately excluded (SCIM is a tenant
#: integration, never a route to platform privilege) and so is `client` (the portal boundary is a
#: commercial decision an administrator must make, not something a directory group can confer).
_ASSIGNABLE_GROUP_ROLES = "'admin','pm','reviewer','translator'"


def _offline(bind: sa.engine.Connection) -> bool:
    """Whether this migration is running in Alembic's offline (``--sql``) mode.

    Offline mode has no database to inspect, so the guards below must not call ``sa.inspect``: they are
    evaluated online only. Offline mode emits the DDL for a fresh database, where there is nothing to guard
    against and every statement is idempotent by construction.
    """
    try:
        from sqlalchemy.engine.mock import MockConnection
    except ImportError:  # pragma: no cover - the module exists in every supported version
        return False
    return isinstance(bind, MockConnection)


def _table_exists(bind: sa.engine.Connection, name: str) -> bool:
    if _offline(bind):
        return False
    return sa.inspect(bind).has_table(name)


def upgrade() -> None:
    # ── 1. OIDC provider configuration (one active provider per tenant) ─────
    op.create_table(
        "identity_providers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider_key", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("issuer", sa.String(512), nullable=False),
        sa.Column("client_id", sa.String(256), nullable=False),
        # The client secret is AES-256-GCM envelope-encrypted (AAD binds org + provider id + key version),
        # exactly like a TOTP secret. Plaintext is never stored and is never returned by any endpoint.
        sa.Column("client_secret_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("client_secret_nonce", sa.LargeBinary(), nullable=True),
        sa.Column("client_secret_key_version", sa.String(32), nullable=False, server_default=""),
        sa.Column("scopes", sa.String(512), nullable=False, server_default="openid email profile"),
        sa.Column("status", sa.String(16), nullable=False, server_default="disabled"),
        #: Account-linking policy. `verified_email` still requires `email_verified: true` **and** a unique
        #: match; `auto_provision` creates a brand-new least-privilege user instead of linking.
        sa.Column("link_policy", sa.String(24), nullable=False, server_default="disabled"),
        sa.Column("email_claim", sa.String(64), nullable=False, server_default="email"),
        sa.Column("name_claim", sa.String(64), nullable=False, server_default="name"),
        sa.Column("subject_claim", sa.String(64), nullable=False, server_default="sub"),
        sa.Column(
            "require_verified_email",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        #: How a federated sign-in interacts with the organisation MFA policy: `inherit` (default) applies
        #: the existing policy unchanged, `require` tightens it, `off` is only honoured when the tenant
        #: policy itself does not mandate MFA for the role.
        sa.Column("mfa_requirement", sa.String(16), nullable=False, server_default="inherit"),
        #: Break-glass: allow the tenant's local password login to continue while SSO is enabled. Off by
        #: default, because "SSO is required" is the point of enabling it; on, it is a documented,
        #: auditable recovery path rather than a hidden backdoor.
        sa.Column(
            "allow_local_fallback",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(f"status IN ({_PROVIDER_STATUSES})", name="ck_identity_provider_status"),
        sa.CheckConstraint(f"link_policy IN ({_LINK_POLICIES})", name="ck_identity_provider_link_policy"),
        sa.CheckConstraint(
            f"mfa_requirement IN ({_MFA_REQUIREMENTS})", name="ck_identity_provider_mfa"
        ),
        sa.CheckConstraint("version >= 1", name="ck_identity_provider_version"),
        # A biconditional, not an implication: `status` and `disabled_at` must agree. The weaker
        # ``status != 'disabled' OR disabled_at IS NOT NULL`` would also admit an *active* provider carrying a
        # disabled timestamp, which is contradictory state that no operator could act on.
        sa.CheckConstraint(
            "(status = 'disabled' AND disabled_at IS NOT NULL) "
            "OR (status = 'active' AND disabled_at IS NULL)",
            name="ck_identity_provider_disabled_at",
        ),
        sa.CheckConstraint(
            "issuer LIKE 'https://%'", name="ck_identity_provider_issuer_https"
        ),
        sa.CheckConstraint("length(issuer) <= 512", name="ck_identity_provider_issuer_len"),
        sa.CheckConstraint("length(client_id) >= 1", name="ck_identity_provider_client_id"),
        sa.UniqueConstraint(
            "organisation_id", "provider_key", name="uq_identity_provider_org_key"
        ),
        sa.Index("ix_identity_provider_org_status", "organisation_id", "status"),
        # Issuer uniqueness per tenant: two providers claiming the same issuer would make an id_token
        # ambiguous about *which* configuration authorised it.
        sa.UniqueConstraint("organisation_id", "issuer", name="uq_identity_provider_org_issuer"),
    )

    # ── 2. Identity links: the binding that makes federation auditable ──────
    op.create_table(
        "identity_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "provider_id",
            sa.String(36),
            sa.ForeignKey("identity_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # The (issuer, subject) pair, copied onto the link rather than joined at read time so that a
        # provider's issuer can never be changed underneath an existing binding.
        sa.Column("issuer", sa.String(512), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("email_at_link", sa.String(255), nullable=False, server_default=""),
        sa.Column("linked_by_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "revoked_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revoked_reason", sa.String(255), nullable=False, server_default=""),
        # One external identity maps to at most one platform user, per tenant. This is the constraint that
        # makes "two accounts for one person" impossible rather than discouraged.
        sa.UniqueConstraint(
            "organisation_id", "issuer", "subject", name="uq_identity_link_org_issuer_subject"
        ),
        sa.Index("ix_identity_link_org_user", "organisation_id", "user_id"),
        sa.Index("ix_identity_link_provider", "provider_id"),
    )

    # ── 3. One-time authorization state (PKCE + nonce + state) ──────────────
    op.create_table(
        "identity_auth_states",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "provider_id",
            sa.String(36),
            sa.ForeignKey("identity_providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # SHA-256 of the opaque `state` value. The raw value exists only in the browser redirect; storing a
        # hash means a database read cannot forge a callback.
        sa.Column("state_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("nonce", sa.String(128), nullable=False),
        sa.Column("code_verifier", sa.String(128), nullable=False),
        sa.Column("redirect_uri", sa.String(512), nullable=False),
        sa.Column("return_path", sa.String(512), nullable=False, server_default="/"),
        # SHA-256 of the *browser transaction secret*, which lives only in a short-lived HttpOnly cookie set
        # when the authorization started. A `state` on its own proves "this state was issued"; it cannot prove
        # "the browser presenting it is the browser that asked for it". This column is what makes the
        # authorization bound to one browser, so a callback captured in one browser cannot be completed in
        # another (login CSRF / session confusion).
        sa.Column("browser_binding_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "length(code_verifier) >= 43", name="ck_identity_auth_state_pkce_len"
        ),
        sa.Index("ix_identity_auth_state_expiry", "expires_at"),
    )

    # ── 4. SCIM provisioning tokens (hash only, rotatable, revocable) ───────
    op.create_table(
        "scim_provisioning_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(120), nullable=False, server_default=""),
        # The hash is domain-separated from session tokens (see `_hash_scim_token`), so a leaked session
        # table cannot be replayed as a provisioning credential and vice versa.
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        # 20 characters in practice (``tmucat_scim_`` + an 8-character display fragment). Sized with headroom
        # so widening the displayed fragment later cannot silently truncate — PostgreSQL enforces VARCHAR
        # length, and a truncated prefix would make two tokens indistinguishable in the admin UI.
        sa.Column("token_prefix", sa.String(32), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "revoked_by_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_reason", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(f"status IN ({_SCIM_STATUSES})", name="ck_scim_token_status"),
        sa.CheckConstraint(
            "status != 'revoked' OR revoked_at IS NOT NULL", name="ck_scim_token_revoked_at"
        ),
        sa.Index("ix_scim_token_org_status", "organisation_id", "status"),
    )

    # ── 5. SCIM external ids + group-to-role mapping ─────────────────────────
    # The external id lives on its own table rather than as a column on `users`, because a user may be
    # provisioned by one provider and *also* have a local identity, and because a stale external id on a
    # shared column would be indistinguishable from a deliberate one.
    op.create_table(
        "scim_external_ids",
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
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        # Tenant-scoped: two tenants may legitimately use the same external id string.
        sa.UniqueConstraint("organisation_id", "external_id", name="uq_scim_external_id_org"),
        sa.UniqueConstraint("user_id", name="uq_scim_external_id_user"),
    )

    op.create_table(
        "scim_groups",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=False, server_default=""),
        # Group membership NEVER grants a role by itself: a group is a container, and the mapping below is
        # the only thing that can turn membership into privilege — explicitly, constrained and audited.
        sa.Column("role_mapping", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            f"role_mapping IS NULL OR role_mapping IN ({_ASSIGNABLE_GROUP_ROLES})",
            name="ck_scim_group_role_mapping",
        ),
        sa.UniqueConstraint(
            "organisation_id", "display_name", name="uq_scim_group_org_name"
        ),
    )

    op.create_table(
        "scim_group_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "organisation_id",
            sa.String(36),
            sa.ForeignKey("organisations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "group_id",
            sa.String(36),
            sa.ForeignKey("scim_groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("group_id", "user_id", name="uq_scim_group_member"),
        sa.Index("ix_scim_group_member_org", "organisation_id", "user_id"),
    )
    # Note: `uq_scim_external_id_user` above is declared inside `create_table` for `scim_external_ids`;
    # no separate index is created here because SQLite and PostgreSQL both inline it as a table constraint.


def downgrade() -> None:
    bind = op.get_bind()

    # ── Fail-closed guards, online only, before anything is dropped ─────────
    if _table_exists(bind, "identity_links"):
        linked = bind.execute(
            sa.text("SELECT COUNT(*) FROM identity_links WHERE revoked_at IS NULL")
        ).scalar_one()
        if linked:
            raise RuntimeError(
                "Refusing to drop Phase 24 identity federation: "
                f"{linked} active identity link(s) exist. Unlink federated identities explicitly first — a "
                "link records which real person an external identity authenticates as, and dropping it "
                "without that decision would orphan every federated account and leave the audit trail "
                "unable to say who they were."
            )
    if _table_exists(bind, "identity_providers"):
        enabled = bind.execute(
            sa.text("SELECT COUNT(*) FROM identity_providers WHERE status = 'active'")
        ).scalar_one()
        if enabled:
            raise RuntimeError(
                "Refusing to drop Phase 24 identity federation: "
                f"{enabled} identity provider(s) are active. Disable every provider first — an enabled "
                "provider is a tenant's live sign-in path, and removing it while it is on would lock that "
                "tenant out with no record of why."
            )

    op.drop_table("scim_group_members")
    op.drop_table("scim_groups")
    op.drop_table("scim_external_ids")
    op.drop_table("scim_provisioning_tokens")
    op.drop_table("identity_auth_states")
    op.drop_table("identity_links")
    op.drop_table("identity_providers")
