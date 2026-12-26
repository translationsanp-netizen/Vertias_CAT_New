"""Application configuration with configurable security, storage, and operational limits."""

from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import os
import re
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import site_scope
from app.domain.delivery_attestation import (
    ATTESTATION_ALGORITHM,
    b64encode,
    decode_ed25519_public_key,
    decode_ed25519_seed,
    public_key_b64_from_seed,
)


def _resolve_repo_root() -> Path:
    explicit = os.getenv("TMU_CAT_APP_ROOT", "").strip()
    if explicit:
        return Path(explicit).resolve()
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "backend" / "alembic.ini").is_file():
        return candidate
    docker_app = Path("/app")
    if (docker_app / "backend" / "alembic.ini").is_file():
        return docker_app
    return candidate


REPO_ROOT = _resolve_repo_root()
DEFAULT_DEV_SESSION_SECRET = "tmu-cat-standalone-dev-hmac-secret-change-in-prod"
LEGACY_DEV_DEMO_PASSWORD = "TmuCat!2026"
DEFAULT_DEV_DEMO_PASSWORD = "TmuCatDevBootstrap!2026"
# WP2-F06: Enforceable upper bound on global cross-IP `account` restrictions (2 minutes max)
# so targeted distributed floods can never impose prolonged legitimate-user account DoS.
MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS = 120

# WP-4 non-production static 256-bit AES-GCM development key (distinct from session/HMAC secrets;
# strictly forbidden in staging/production where explicit TMU_CAT_MFA_ENCRYPTION_KEYS is required).
DEFAULT_DEV_MFA_KEY_VERSION = "dev-v1"
DEFAULT_DEV_MFA_AES256_KEY_HEX = (
    "9f4d7b2c8e1a6f3059b4c7d2e8f1036a4b7c9d2e5f80134679acbd0e2f51847a"
)
MFA_LOGIN_CHALLENGE_TTL_SECONDS = 300  # Fixed 5-minute security policy for login MFA challenges
_MFA_KEY_VERSION_RE = re.compile(r"^[A-Za-z0-9_\-]{1,32}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
#: A configured public origin must be a bare ``scheme://host[:port]``: no path, no query, no fragment, no
#: credentials and no wildcard. Anything else cannot be used to compose a redirect or a callback URL without
#: inventing a meaning for the extra parts.
_PUBLIC_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?(?::[0-9]{1,5})?$")
#: The same-site rule used by `sso_is_single_origin()` / `sso_cookie_samesite()` lives in `app.site_scope`: it
#: reads the real Public Suffix List rather than a hand-maintained subset. Review round 4 found the subset wrong
#: (`uk` listed, `co.uk` not, so `app.alpha.co.uk` and `api.beta.co.uk` were attributed to one site), and a
#: curated list cannot be "browser-equivalent" by construction. `_host_of` / `_registrable_site` remain here as
#: thin aliases so existing imports keep working and so there is exactly one implementation, not two.
_host_of = site_scope.host_of
_registrable_site = site_scope.registrable_site

# Phase 16: delivery attestation signing key identifiers and policy values.
_ATTESTATION_KEY_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_ATTESTATION_POLICIES = frozenset({"optional", "required"})


@dataclass(frozen=True)
class DeliveryAttestationKeyring:
    """Validated Ed25519 material for signing (private seeds) and verifying (public keys).

    ``public_keys`` always includes the public half of every configured signing key, so a
    rotated-in key verifies immediately and a retired private key can be dropped from
    ``signing_keys`` while its public key stays in the registry.
    """

    configured: bool
    active_key_id: str
    signing_keys: dict[str, bytes]
    public_keys: dict[str, bytes]
    issuer: str
    policy: str

    def active_seed(self) -> bytes | None:
        return self.signing_keys.get(self.active_key_id) if self.configured else None

    def seed_for(self, key_id: str) -> bytes | None:
        """Private seed for ``key_id``, if this installation still holds it.

        A retired key is deliberately absent here while remaining present in ``public_keys``:
        it can no longer sign, but historical deliveries signed with it stay verifiable.
        """
        return self.signing_keys.get(key_id)

    def public_registry(self) -> list[dict[str, str]]:
        """Public-only registry document entries, in stable key_id order.

        Contains no private material by construction: ``public_keys`` is the only mapping read
        here, and it holds derived or explicitly retained public halves.
        """
        return [
            {
                "key_id": key_id,
                "algorithm": ATTESTATION_ALGORITHM,
                "public_key_b64": b64encode(public_key),
            }
            for key_id, public_key in sorted(self.public_keys.items())
        ]


def decode_mfa_aes256_key_bytes(raw_encoded: str) -> bytes:
    """Decode a 256-bit (32-byte) MFA AES-GCM key from 64-char hex or Base64/Base64URL."""
    token = raw_encoded.strip()
    if not token or any(ch.isspace() for ch in token):
        raise ValueError("MFA encryption key entry is empty or contains whitespace.")
    if (token.startswith("<") and token.endswith(">")) or "replace_with" in token.lower() or "changeme" in token.lower():
        raise ValueError("MFA encryption key cannot be a placeholder value.")

    decoded: bytes | None = None
    if _HEX64_RE.fullmatch(token):
        decoded = bytes.fromhex(token)
    else:
        padded = token + ("=" * ((4 - (len(token) % 4)) % 4))
        if re.fullmatch(r"[A-Za-z0-9_\-]+={0,2}", padded):
            try:
                decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
            except (binascii.Error, ValueError):
                decoded = None
        if decoded is None and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", padded):
            try:
                decoded = base64.b64decode(padded.encode("ascii"), validate=True)
            except (binascii.Error, ValueError):
                decoded = None

    if decoded is None or len(decoded) != 32:
        raise ValueError(
            "MFA encryption key must decode to exactly 32 bytes (256 bits) via 64-char hex or Base64/Base64URL."
        )
    if len(set(decoded)) < 8:
        raise ValueError(
            "MFA encryption key has insufficient byte diversity (refusing trivial/all-zero key)."
        )
    return decoded


def is_serverless_environment() -> bool:
    """Detect ephemeral read-only serverless runtimes such as Vercel Python Functions."""
    return bool(
        os.getenv("VERCEL")
        or os.getenv("VERCEL_ENV")
        or os.getenv("AWS_LAMBDA_FUNCTION_NAME")
    )


def _default_runtime_dir() -> Path:
    if is_serverless_environment():
        return Path(tempfile.gettempdir()) / "tmu_cat_runtime"
    return REPO_ROOT / "data" / "runtime"


def _default_database_url() -> str:
    if is_serverless_environment():
        for env_key in ("POSTGRES_URL_NON_POOLING", "POSTGRES_URL", "DATABASE_URL"):
            candidate = os.getenv(env_key, "").strip()
            if candidate:
                return candidate
    return f"sqlite:///{(_default_runtime_dir() / 'tmu_cat.db').as_posix()}"


def _default_storage_root() -> Path:
    return _default_runtime_dir() / "artifacts"


def _default_environment_name() -> str:
    vercel_env = os.getenv("VERCEL_ENV", "").strip()
    if vercel_env:
        return f"vercel-{vercel_env}"
    return "standalone"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TMU_CAT_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "TMU CAT Platform"
    app_version: str = "1.0.0"
    environment: str = Field(default_factory=_default_environment_name)

    # Explicit, short-lived, staging-only MFA suspension for one known administrator. All four fields
    # must be supplied together; defaults are unset so the exception is off unless deliberately configured.
    staging_admin_mfa_suspension_user_id: str | None = None
    staging_admin_mfa_suspension_organisation_id: str | None = None
    staging_admin_mfa_suspension_starts_at: datetime | None = None
    staging_admin_mfa_suspension_expires_at: datetime | None = None

    @field_validator(
        "staging_admin_mfa_suspension_starts_at",
        "staging_admin_mfa_suspension_expires_at",
        mode="before",
    )
    @classmethod
    def _parse_canonical_staging_suspension_utc(cls, value: object) -> datetime | None:
        """Require UTC `YYYY-MM-DDTHH:MM:SSZ` text for environment-supplied timestamps."""
        if value is None:
            return None
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() != timedelta(0):
                raise ValueError("Staging MFA suspension datetime values must be timezone-aware UTC.")
            return value
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value
        ):
            raise ValueError(
                "Staging MFA suspension timestamps must use canonical UTC ISO 8601 "
                "YYYY-MM-DDTHH:MM:SSZ format."
            )
        try:
            return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise ValueError("Staging MFA suspension timestamp is not a valid UTC calendar time.") from exc

    # Persistence & artifact storage (isolated from any legacy VeritasCAT system)
    database_url: str = Field(default_factory=_default_database_url)
    storage_backend: str = "local"  # "local" | "r2" (Cloudflare R2 S3-compatible object store)
    storage_root: Path = Field(default_factory=_default_storage_root)
    persist_artifacts_in_db: bool = Field(default_factory=is_serverless_environment)

    # Cloudflare R2 / S3-compatible object storage settings (populated strictly via env vars in staging/prod)
    r2_endpoint_url: str = ""
    r2_bucket_name: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_region: str = "auto"
    r2_key_prefix: str = "tmu-cat/"
    r2_http_timeout_seconds: float = 30.0
    r2_cache_max_bytes: int = 128 * 1024 * 1024  # 128 MiB bounded local read-through cache

    # PostgreSQL / Hyperdrive connection pool settings
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_recycle_seconds: int = 1800

    # CORS configuration ("*" for standalone local dev, comma-separated origins in staging/production)
    cors_origins: str = "*"

    # Optional shared origin lock between Cloudflare Edge Worker and Python container host
    origin_shared_token: str = ""

    # Configurable archive & parser security limits (Report §24.1, Directive §11)
    max_upload_bytes: int = 25 * 1024 * 1024  # 25 MiB upload cap (configurable)
    max_zip_entries: int = 2_500
    max_uncompressed_bytes: int = 100 * 1024 * 1024  # 100 MiB total expanded cap
    max_compression_ratio: float = 100.0  # Reject >100:1 compression ratio bombs
    max_single_xml_bytes: int = 25 * 1024 * 1024  # 25 MiB single XML part cap
    max_xml_depth: int = 256

    # Concurrency & soft lease settings (Report §20.2)
    segment_lease_seconds: int = 120

    # Authentication & security mode (Directive Area N & P0-B WP-1 / WP-2)
    session_secret: str = DEFAULT_DEV_SESSION_SECRET
    session_ttl_hours: int = 24 * 7
    session_idle_timeout_seconds: int = 12 * 3600  # 12 hours server-enforced idle expiry
    session_activity_touch_interval_seconds: int = 300  # 5-minute write throttle for last_active_at
    security_audit_hmac_secret: str = ""  # Optional dedicated root key; otherwise domain-derived from session_secret
    login_rate_limit_hmac_secret: str = ""  # Optional dedicated root key for WP-2 login abuse HMAC buckets
    trust_proxy_headers: bool = False  # Only trust X-Forwarded-For / CF-Connecting-IP when behind verified proxy
    trusted_proxy_cidrs: str = ""  # Optional comma-separated proxy CIDRs allowed to supply forwarded client IPs
    require_authenticated_session: bool = False
    allow_dev_actor_header: bool = True

    # Enterprise login abuse protection (P0-B WP-2)
    login_account_ip_max_attempts: int = 5
    login_account_ip_elevated_max_attempts: int = 2
    login_account_ip_window_seconds: int = 900
    login_account_ip_lockout_base_seconds: int = 60
    login_account_ip_lockout_max_seconds: int = 900

    login_ip_max_attempts: int = 20
    login_ip_window_seconds: int = 900
    login_ip_lockout_base_seconds: int = 60
    login_ip_lockout_max_seconds: int = 900

    login_account_elevated_threshold: int = 10
    login_account_max_attempts: int = 25
    login_account_window_seconds: int = 300
    login_account_lockout_base_seconds: int = 30
    login_account_lockout_max_seconds: int = 120

    login_escalation_window_seconds: int = 3600
    login_rate_limit_retention_seconds: int = 86400
    login_rate_limit_cleanup_interval_seconds: int = 60
    login_rate_limit_cleanup_batch_size: int = 200
    login_blocked_audit_interval_seconds: int = 60
    login_in_flight_ttl_seconds: int = 30

    # Phase 25 — enterprise API platform
    # These are deliberately *not* optional-with-a-fallback. An operator who configures an API platform gets an
    # explicit limit; if the value is unusable (<= 0, or out of range) startup fails rather than running with no
    # protection while the UI claims otherwise.
    #: The public API surface and its administration are registered only when this is on. Off by default: a
    #: deployment that has not decided to run an API platform should not expose one, and a tenant administrator
    #: should not find an "API credentials" page for a feature the operator has not enabled.
    api_platform_enabled: bool = False
    api_rate_limit_enabled: bool = False  # Off until an operator turns the platform on
    api_rate_limit_per_credential: int = 600  # requests per window, per credential
    api_rate_limit_per_organisation: int = 3000  # requests per window, summed across the tenant's credentials
    api_rate_limit_window_seconds: int = 60
    api_rate_limit_retention_seconds: int = 3600
    api_idempotency_retention_seconds: int = 86400  # how long a replay key stays replayable (documented)
    api_credential_max_lifetime_days: int = 365  # 0 disables the cap

    #: Dedicated key material for API credential hashing, as a *versioned keyring* so the key can be rotated
    #: without invalidating live credentials:
    #:
    #:     TMU_CAT_API_CREDENTIAL_HASH_KEYS="v1:<32+ char secret>"       # one generation
    #:     TMU_CAT_API_CREDENTIAL_HASH_KEYS="v1:<old>,v2:<new>"           # rotation in progress
    #:
    #: Rotating means adding a generation and pointing ``api_credential_hash_active_key_version`` at it. Rows
    #: written under an older generation keep verifying against that generation, because each credential stores
    #: the generation that hashed it (``api_credentials.hash_key_version``). A credential is only rewritten when it
    #: is rotated by its owner, so a key rotation never silently locks out an integrator.
    #:
    #: This must be **independent of ``session_secret``**: a machine credential's validity is a durable
    #: integration contract, and rotating a session secret (which operators do for unrelated reasons) must not
    #: invalidate every API client at once. Required whenever the platform is enabled — see
    #: ``validate_deployment_security``.
    api_credential_hash_keys: str = ""
    api_credential_hash_active_key_version: str = "v1"

    #: Dedicated key material for rate-limit bucket keys. Independent of both ``session_secret`` and the
    #: credential-hash keyring: buckets are ephemeral (they expire within
    #: ``api_rate_limit_retention_seconds``), so rotating this key merely resets counters — a property an operator
    #: can use deliberately, and one that must never be entangled with credential validity.
    api_rate_limit_hmac_secret: str = ""
    webhook_delivery_max_attempts: int = 6
    webhook_delivery_timeout_seconds: int = 10
    webhook_retry_base_seconds: int = 30
    webhook_retry_max_seconds: int = 3600
    webhook_delivery_retention_days: int = 30

    # Enterprise password policy & secure password reset (P0-B WP-3)
    password_reset_hmac_secret: str = ""  # Optional dedicated >=32-char secret; otherwise domain-derived from session_secret
    password_reset_token_ttl_seconds: int = 1800  # 30-minute default single-use reset token TTL
    password_reset_max_active_tokens_per_user: int = 1  # Supersede prior active tokens by default
    password_reset_request_window_seconds: int = 900  # 15-minute reset request rate-limit window
    password_reset_max_requests_per_email: int = 3  # Max reset emails issued per account per window
    password_reset_max_requests_per_ip: int = 10  # Max reset requests per client IP per window
    password_reset_max_requests_per_email_ip: int = 3  # Max reset requests per (email, IP) pair per window
    password_reset_cooldown_seconds: int = 900  # Cooldown duration once reset request rate limit triggers
    password_reset_confirm_max_attempts_per_ip: int = 15  # Max reset confirmation attempts per IP per window
    password_reset_retention_seconds: int = 86400  # Retention window for expired/consumed/revoked reset metadata
    password_reset_cleanup_interval_seconds: int = 60
    password_reset_cleanup_batch_size: int = 200
    password_reset_blocked_audit_interval_seconds: int = 60

    # Phase 18 SLA evaluation worker (run-once CLI; the database is the queue — no broker, no loop)
    sla_worker_batch_size: int = 100
    sla_worker_max_attempts: int = 5
    sla_worker_lease_seconds: int = 300
    sla_worker_retry_base_seconds: int = 60
    sla_worker_retry_max_seconds: int = 3600
    sla_worker_next_interval_seconds: int = 300

    # Phase 19 — enterprise notification delivery (durable outbox + run-once worker).
    # "auto" -> "disabled" in hardening envs (fail closed) and "dev_log" elsewhere: a queueing system
    # must never pretend it delivered mail just because a developer machine has no provider.
    email_backend: str = "auto"  # "auto" | "disabled" | "dev_log" | "memory_test" | "smtp"
    email_smtp_host: str = ""
    email_smtp_port: int = 587
    email_smtp_username: str = ""
    email_smtp_password: str = ""  # secret: environment-only, never persisted or logged
    email_smtp_from_address: str = ""
    email_smtp_from_name: str = "TMU VeritasCAT"
    email_smtp_use_tls: bool = False  # implicit TLS (SMTP_SSL, usually port 465)
    email_smtp_use_starttls: bool = True  # explicit STARTTLS (usually port 587)
    email_smtp_timeout_seconds: int = 10
    # Public origin used to build the authenticated deep link inside an email. A relative path would
    # be unusable outside the browser session, so an email with no base URL is refused rather than sent
    # with a dead link.
    public_app_base_url: str = ""
    # ── Phase 24 — the two public origins of a split deployment ─────────────
    #: The origin the **browser application** is served from (Cloudflare Pages in the approved deployment).
    #: It is where an SSO callback sends the browser afterwards, and the origin a frontend `fetch` to the
    #: API comes from — so it must also be an allowed CORS origin. Empty means "same origin as the API",
    #: which is what a single-service deployment (Vercel rewrites) really is.
    public_frontend_origin: str = ""
    #: The origin the **API** is served from (Render in the approved deployment). The OIDC callback URL the
    #: identity provider is registered with is built from *this* origin and never from the frontend's: the
    #: provider redirects to the service that holds the state, the PKCE verifier and the client secret.
    public_backend_origin: str = ""
    #: Set only when a same-site custom domain is genuinely impossible and third-party cookies are an accepted,
    #: documented trade. Without it, a frontend/API pair on *different sites* (e.g. `*.pages.dev` +
    #: `*.onrender.com`) is refused at startup, because the transaction cookies cannot work there: Chromium does
    #: not even store a `SameSite=Lax` cookie set by a cross-site `fetch`. See ADR-24 §2.13 / §2.14.
    allow_cross_site_sso_cookies: bool = False
    notification_delivery_batch_size: int = 100
    notification_delivery_max_attempts: int = 5
    notification_delivery_lease_seconds: int = 120
    #: A lease is only trusted to outlive a *completed* transport operation, so a second runner never
    #: steals a row while the first is inside SMTP. Must exceed the SMTP timeout plus the SMTP
    #: handshake budget; validated below rather than assumed.
    notification_delivery_lease_margin_seconds: int = 60
    notification_delivery_retry_base_seconds: int = 60
    notification_delivery_retry_max_seconds: int = 3600
    notification_delivery_jitter_ratio: float = 0.25
    notification_digest_window_seconds: int = 86400
    operational_cycle_lock_seconds: int = 900

    # ── Phase 20 — managed operations scheduling ────────────────────────────
    #: Which *declared* provider invokes the scheduler tick. This selects reporting and documentation
    #: only: choosing a value never installs, enables or purchases anything. ``none`` is the honest
    #: default — the platform does not schedule itself.
    operations_scheduling_provider: str = "none"
    #: Lease on the per-scope tick lock. A crashed tick releases the scope after this long.
    operations_scheduler_lock_seconds: int = 900
    #: Least time an execution lease is trusted to cover a whole cycle.
    operations_scheduler_lease_seconds: int = 900
    #: How old the newest heartbeat may be before the health payload calls it stale.
    operations_scheduler_heartbeat_stale_seconds: int = 900
    #: Upper bound on windows claimed per tick, so one tick can never become an unbounded run.
    operations_scheduler_max_windows_per_tick: int = 25
    operations_scheduler_default_max_attempts: int = 3
    operations_scheduler_retry_base_seconds: int = 300
    operations_scheduler_retry_max_seconds: int = 3600
    operations_scheduler_batch_size: int = 100

    # ── Phase 23 — scheduled reporting tick ─────────────────────────────────
    #: Upper bound on windows claimed per reporting tick, so one invocation can never become an unbounded
    #: run. There is no scheduler setting here on purpose: the tick is a command, not a daemon, and whether
    #: anything invokes it is the operator's declared provider (``operations_scheduling_provider``).
    reporting_tick_max_windows: int = 25
    #: Lease on one claimed report window. A crashed worker's window becomes recoverable after this long.
    reporting_tick_lease_seconds: int = 900

    # Reset email delivery abstraction & durable outbox ("auto" -> "dev_safe_log" in dev, "disabled" fail-closed in hardened envs)
    password_reset_delivery_backend: str = "auto"  # "auto" | "disabled" | "dev_safe_log" | "memory_test" | "smtp"
    password_reset_url_template: str = "http://localhost:5173/reset-password?token={token}"
    password_reset_outbox_secret: str = ""  # Optional dedicated >=32-char secret for AES-256-GCM outbox envelope key derivation
    password_reset_outbox_worker_enabled: bool = True
    password_reset_outbox_poll_interval_seconds: float = 1.0
    password_reset_outbox_batch_size: int = 20
    password_reset_outbox_max_attempts: int = 3
    password_reset_outbox_retry_base_seconds: int = 5
    password_reset_outbox_lease_seconds: int = 60
    password_reset_smtp_host: str = ""
    password_reset_smtp_port: int = 587
    password_reset_smtp_username: str = ""
    password_reset_smtp_password: str = ""
    password_reset_smtp_from_address: str = ""
    password_reset_smtp_use_tls: bool = False
    password_reset_smtp_use_starttls: bool = True
    password_reset_smtp_timeout_seconds: int = 10

    # Enterprise Multi-Factor Authentication (P0-B WP-4)
    mfa_issuer_name: str = "TMU CAT Studio"
    mfa_encryption_keys: str = ""  # Comma-separated "<version>:<32-byte-key-b64-or-hex>"
    mfa_encryption_active_key_version: str = "v1"
    mfa_require_encryption_key: bool = False  # Force startup fail-closed check even before first enrollment
    mfa_hmac_secret: str = ""  # Optional dedicated >=32-char secret for one-way MFA HMAC digests
    mfa_challenge_ttl_seconds: int = MFA_LOGIN_CHALLENGE_TTL_SECONDS  # Fixed 5-minute (300s) login MFA challenge TTL
    mfa_challenge_max_attempts: int = 5  # Max verification attempts per issued login MFA challenge
    mfa_max_active_challenges_per_user: int = 2
    mfa_step_up_ttl_seconds: int = 300  # 5-minute session-bound step-up grant TTL
    mfa_pending_enrollment_ttl_seconds: int = 900  # 15-minute window to confirm QR enrollment
    mfa_rate_limit_window_seconds: int = 900  # 15-minute MFA rate-limit window
    mfa_max_verify_attempts_per_ip: int = 20
    mfa_max_verify_attempts_per_user_ip: int = 8
    mfa_max_step_up_attempts_per_user: int = 8
    mfa_max_step_up_attempts_per_ip: int = 20
    mfa_cooldown_seconds: int = 300
    mfa_retention_seconds: int = 86400
    mfa_cleanup_interval_seconds: int = 60
    mfa_cleanup_batch_size: int = 200
    mfa_blocked_audit_interval_seconds: int = 60

    # Phase 16 — Cryptographically signed delivery attestations (Ed25519).
    # Signing keys are environment-only. Format: "<key_id>:<32-byte-seed-base64-or-hex>", comma
    # separated. Private seeds never enter the database, the ZIP, an API response, a log line or
    # version control.
    delivery_attestation_signing_keys: str = ""
    delivery_attestation_active_key_id: str = ""
    # Public keys kept after a private key is retired, so historical attestations stay verifiable.
    # Format: "<key_id>:<32-byte-raw-public-key-base64>", comma separated.
    delivery_attestation_public_keys: str = ""
    delivery_attestation_issuer: str = "TMU VeritasCAT Delivery Authority"
    # "optional" => deliver unsigned with an honest unavailable signature state when no key is
    # configured. "required" => refuse to build a package that cannot be signed (fail closed).
    delivery_attestation_policy: str = "optional"

    # Phase 3 Tier-2 Visual Rendering Sidecar configuration (Report §5.6 & §18.2)
    render_sidecar_url: str = ""
    render_sidecar_shared_token: str = ""
    render_sidecar_timeout_seconds: float = 45.0
    render_sidecar_default_dpi: int = 144
    render_worker_enabled: bool = Field(default_factory=lambda: not is_serverless_environment())
    render_worker_poll_seconds: float = 0.75
    render_worker_stale_running_seconds: int = 120

    # Phase 4 Tiered PDF Extraction & Isolated OCR Worker configuration (Report §10.1–10.4)
    max_pdf_pages: int = 150
    max_pdf_page_dimension_pt: float = 14400.0  # 200 inches PDF 1.7 ceiling
    max_pdf_objects: int = 50_000
    max_pdf_decompressed_bytes: int = 100 * 1024 * 1024  # 100 MiB total PDF stream expansion cap
    max_pdf_single_stream_bytes: int = 32 * 1024 * 1024  # 32 MiB single PDF stream expansion cap
    max_pdf_stream_compression_ratio: float = 150.0
    max_pdf_filter_chain_depth: int = 8  # Maximum chained filters permitted on a single PDF stream
    max_pdf_images_total: int = 1_000
    max_pdf_image_pixels: int = 36_000_000  # e.g. 6000x6000 px max single embedded image
    max_pdf_page_preview_dpi: int = 132
    max_pdf_page_preview_dimension_px: int = 2_200
    pdf_low_text_char_threshold: int = 32  # Pages below this char count with large image coverage -> OCR candidate
    pdf_scan_image_coverage_threshold: float = 0.35
    pdf_ocr_low_confidence_threshold: float = 70.0  # Warn translators below 70% mean OCR confidence

    ocr_worker_url: str = ""
    ocr_worker_shared_token: str = ""
    ocr_worker_timeout_seconds: float = 45.0
    ocr_worker_default_dpi: int = 200
    ocr_worker_max_pages_per_request: int = 25

    # Post-v1 YAML localization security limits (Report §11.5 / §24.1)
    max_yaml_depth: int = 64
    max_yaml_nodes: int = 100_000
    max_yaml_aliases: int = 1_000
    # Post-v1 gettext / .NET RESX resource filters
    max_gettext_entries: int = 100_000
    max_resx_resources: int = 100_000
    # Android `res/values` specialist filter: ceiling on the number of resource units
    # (`<string>` + array/plurals `<item>`) in one values file, fail-closed with
    # ANDROID_LIMIT_EXCEEDED.
    max_android_resources: int = 100_000
    # Apple localization specialist filter (`.strings`, `.stringsdict`, `.xcstrings`):
    # translatable-unit ceiling per file, JSON/plist structural depth ceiling and total node
    # ceiling for the string catalog. All fail closed with APPLE_LIMIT_EXCEEDED.
    max_apple_units: int = 100_000
    max_apple_structure_depth: int = 64
    max_apple_structure_nodes: int = 200_000
    # Post-v1 SDLXLIFF specialist filter: total segment ("mrk mtype=seg") ceiling and the
    # per-file trans-unit ceiling, both fail-closed with SDLXLIFF_LIMIT_EXCEEDED.
    max_sdlxliff_segments: int = 200_000
    max_sdlxliff_trans_units: int = 100_000
    # Post-v1 OASIS XLIFF 2.0 specialist filter: per-file unit ceiling, total
    # segment/ignorable ceiling and <group> nesting ceiling; all fail closed with
    # XLIFF2_LIMIT_EXCEEDED.
    max_xliff2_units: int = 100_000
    max_xliff2_segments: int = 200_000
    max_xliff2_group_depth: int = 32
    # Post-v1 OASIS XLIFF 2.1 specialist filter. XLIFF 2.1 reuses the 2.0 core grammar, so the
    # unit/segment/group ceilings are the shared ``max_xliff2_*`` knobs above (one limit
    # system, not two). 2.1 adds exactly one new structure worth bounding: the ITS Module's
    # standoff containers (<its:locQualityIssues>/<its:provenanceRecords>), which are validated
    # per document and fail closed with XLIFF21_LIMIT_EXCEEDED.
    max_xliff21_its_items: int = 5_000
    # XLIFF 2.2 Plural/Gender/Select: ceiling on the number of `pgs:case` variants a
    # single <unit> may declare. Variants are independent segments (never flattened), so
    # this bounds the per-unit fan-out of one pgs:switch declaration.
    max_xliff22_pgs_variants: int = 500
    # Post-v1 memoQ MQXLIFF specialist filter: per-file trans-unit ceiling and total segment
    # ceiling (one trans-unit = one segment in memoQ), both fail closed with
    # MQXLIFF_LIMIT_EXCEEDED.
    max_mqxliff_trans_units: int = 100_000
    max_mqxliff_segments: int = 200_000
    # Post-v1 Phrase/Memsource MXLIFF specialist filter: per-file trans-unit ceiling, total
    # segment ceiling and <group> nesting ceiling (Phrase nests groups for paragraphs/tables);
    # all fail closed with MXLIFF_LIMIT_EXCEEDED.
    max_mxliff_trans_units: int = 100_000
    max_mxliff_segments: int = 200_000
    max_mxliff_group_depth: int = 32
    # Post-v1 Wordfast TXLF specialist filter: per-file trans-unit ceiling, total segment
    # ceiling and <group> nesting ceiling (TXLF nests groups for pages/paragraphs); all fail
    # closed with TXLF_LIMIT_EXCEEDED.
    max_txlf_trans_units: int = 100_000
    max_txlf_segments: int = 200_000
    max_txlf_group_depth: int = 32

    # Phase 5 Enterprise MT/LLM Gateway (Report §23.1–23.2)
    # The mock provider is always available (offline, credential-free). External
    # providers are optional and disabled unless their base URL is explicitly set.
    mt_enabled: bool = True
    mt_default_provider: str = "mock"
    # Explicit fallback policy (comma-separated provider ids, tried in order only when
    # the primary provider fails with a retryable error). Empty = no silent fallback.
    mt_fallback_provider_ids: str = ""
    mt_request_timeout_seconds: float = 20.0
    mt_max_retries: int = 1
    mt_retry_backoff_seconds: float = 0.05
    mt_rate_limit_per_minute: int = 120  # provider requests per organisation per minute
    mt_max_batch_segments: int = 100
    # Synchronous batch wall-clock budget: once exceeded, no further provider calls
    # are made in the request; completed items are persisted, the rest fail structured.
    mt_batch_deadline_seconds: float = 60.0
    mt_max_text_chars: int = 10_000  # per-segment source text payload cap
    mt_cache_max_entries: int = 512
    mt_cache_ttl_seconds: int = 900
    mt_breaker_failure_threshold: int = 5
    mt_breaker_cooldown_seconds: int = 30
    mt_max_response_bytes: int = 1_048_576  # 1 MiB external provider response cap

    # Optional OpenAI-compatible endpoint (chat-completions). Empty = disabled.
    mt_openai_base_url: str = ""
    mt_openai_api_key: str = ""  # secret: environment-only, never persisted or logged
    mt_openai_model: str = ""
    mt_openai_pairs: str = ""  # optional "src:tgt,..." allowlist; empty = any pair
    mt_openai_timeout_seconds: float = 20.0

    # Optional LibreTranslate-compatible endpoint. Empty = disabled.
    mt_libretranslate_base_url: str = ""
    mt_libretranslate_api_key: str = ""  # secret: environment-only
    mt_libretranslate_pairs: str = ""  # optional allowlist; empty = discover via /languages
    mt_libretranslate_timeout_seconds: float = 20.0

    # Optional Argos Translate offline provider. The optional `argostranslate` package is
    # imported lazily; models are provisioned by an operator (never downloaded here).
    # An absent dependency or absent models => the provider reports itself disabled.
    mt_argos_enabled: bool = True  # operator kill switch (the install is the real gate)
    mt_argos_packages_dir: str = ""  # empty = the engine's own local package directory
    mt_argos_pairs: str = ""  # optional "src:tgt,..." allowlist of CAT locales
    mt_argos_language_aliases: str = ""  # optional "locale:engine_code,..." (e.g. "prs:fa")
    mt_argos_allow_pivot: bool = False  # compose two installed models through one pivot
    mt_argos_max_text_chars: int = 5_000  # local inference guard (rejects, never truncates)

    # Default standalone tenant/user bootstrap
    default_org_id: str = "00000000-0000-4000-8000-000000000001"
    default_org_slug: str = "tmu-standalone"
    default_org_name: str = "Translation Management Unit"
    default_admin_id: str = "00000000-0000-4000-8000-000000000010"
    default_translator_id: str = "00000000-0000-4000-8000-000000000011"
    default_reviewer_id: str = "00000000-0000-4000-8000-000000000012"
    default_pm_id: str = "00000000-0000-4000-8000-000000000013"
    default_client_id: str = "00000000-0000-4000-8000-000000000014"
    default_demo_password: str = DEFAULT_DEV_DEMO_PASSWORD

    def parsed_api_credential_hash_keys(self) -> dict[str, str]:
        """Parse ``api_credential_hash_keys`` into ``{version: secret}``.

        Format: ``v1:<secret>,v2:<secret>``. Parsing is strict — a malformed keyring is a configuration error the
        operator must see, not something to skip over, because silently dropping a generation would invalidate
        every credential written under it.
        """
        parsed: dict[str, str] = {}
        for entry in self.api_credential_hash_keys.split(","):
            chunk = entry.strip()
            if not chunk:
                continue
            version, separator, secret = chunk.partition(":")
            version = version.strip()
            secret = secret.strip()
            if not separator or not version or not secret:
                raise ValueError(
                    "TMU_CAT_API_CREDENTIAL_HASH_KEYS must be a comma-separated list of '<version>:<secret>' "
                    "entries, for example 'v1:<32+ char secret>'."
                )
            if version in parsed:
                raise ValueError(
                    f"TMU_CAT_API_CREDENTIAL_HASH_KEYS declares the key version '{version}' more than once."
                )
            parsed[version] = secret
        return parsed

    def _validate_api_credential_hash_keys(self) -> None:
        keys = self.parsed_api_credential_hash_keys()
        if not keys:
            raise ValueError(
                "Enabling the API platform requires TMU_CAT_API_CREDENTIAL_HASH_KEYS: API credential hashes must "
                "use dedicated, rotatable key material rather than the session secret, so that rotating the "
                "session secret cannot invalidate live credentials."
            )
        active = self.api_credential_hash_active_key_version.strip()
        if active not in keys:
            raise ValueError(
                f"TMU_CAT_API_CREDENTIAL_HASH_ACTIVE_KEY_VERSION '{active}' is not present in "
                f"TMU_CAT_API_CREDENTIAL_HASH_KEYS (which declares {sorted(keys)})."
            )
        shortest = len(keys[active])
        if self.is_hardened_environment() and shortest < 32:
            raise ValueError(
                "Every TMU_CAT_API_CREDENTIAL_HASH_KEYS secret must be at least 32 characters in a hardened "
                "environment."
            )

    def is_hardened_environment(self) -> bool:
        env_norm = self.environment.strip().lower()
        return env_norm in {"staging", "production"} or env_norm.startswith(
            ("prod", "vercel-production")
        )

    def parsed_cors_origins(self) -> list[str]:
        raw = self.cors_origins.strip()
        if not raw or raw == "*":
            return ["*"]
        return [item.strip().rstrip("/") for item in raw.split(",") if item.strip().rstrip("/")]

    def parsed_trusted_proxy_networks(
        self,
    ) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
        """Parse and validate `TMU_CAT_TRUSTED_PROXY_CIDRS` without silently skipping invalid entries."""
        raw = self.trusted_proxy_cidrs.strip()
        if not raw:
            return ()
        networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for token in raw.split(","):
            entry = token.strip()
            if not entry:
                raise ValueError(
                    "Invalid TMU_CAT_TRUSTED_PROXY_CIDRS: empty CIDR entry in comma-separated list."
                )
            if "%" in entry or any(ch.isspace() for ch in entry):
                raise ValueError(
                    f"Invalid trusted proxy CIDR '{entry}' in TMU_CAT_TRUSTED_PROXY_CIDRS."
                )
            try:
                net = ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid trusted proxy CIDR '{entry}' in TMU_CAT_TRUSTED_PROXY_CIDRS: {exc}"
                ) from exc
            networks.append(net)
        return tuple(networks)

    @staticmethod
    def _is_placeholder_or_weak_secret(raw_secret: str) -> bool:
        trimmed = raw_secret.strip()
        lowered = trimmed.lower()
        return (
            len(trimmed) < 32
            or trimmed == DEFAULT_DEV_SESSION_SECRET
            or (trimmed.startswith("<") and trimmed.endswith(">"))
            or "replace_with" in lowered
            or "changeme" in lowered
        )

    def validate_login_abuse_configuration(self) -> None:
        """Eagerly reject unsafe, negative, zero, inverted, or weak WP-2 rate-limit settings."""
        positive_bounds: tuple[tuple[str, int, int, int], ...] = (
            ("TMU_CAT_LOGIN_ACCOUNT_IP_MAX_ATTEMPTS", self.login_account_ip_max_attempts, 1, 10_000),
            (
                "TMU_CAT_LOGIN_ACCOUNT_IP_ELEVATED_MAX_ATTEMPTS",
                self.login_account_ip_elevated_max_attempts,
                1,
                10_000,
            ),
            ("TMU_CAT_LOGIN_ACCOUNT_IP_WINDOW_SECONDS", self.login_account_ip_window_seconds, 5, 86_400),
            (
                "TMU_CAT_LOGIN_ACCOUNT_IP_LOCKOUT_BASE_SECONDS",
                self.login_account_ip_lockout_base_seconds,
                1,
                86_400,
            ),
            (
                "TMU_CAT_LOGIN_ACCOUNT_IP_LOCKOUT_MAX_SECONDS",
                self.login_account_ip_lockout_max_seconds,
                1,
                86_400,
            ),
            ("TMU_CAT_LOGIN_IP_MAX_ATTEMPTS", self.login_ip_max_attempts, 1, 100_000),
            ("TMU_CAT_LOGIN_IP_WINDOW_SECONDS", self.login_ip_window_seconds, 5, 86_400),
            ("TMU_CAT_LOGIN_IP_LOCKOUT_BASE_SECONDS", self.login_ip_lockout_base_seconds, 1, 86_400),
            ("TMU_CAT_LOGIN_IP_LOCKOUT_MAX_SECONDS", self.login_ip_lockout_max_seconds, 1, 86_400),
            (
                "TMU_CAT_LOGIN_ACCOUNT_ELEVATED_THRESHOLD",
                self.login_account_elevated_threshold,
                1,
                100_000,
            ),
            ("TMU_CAT_LOGIN_ACCOUNT_MAX_ATTEMPTS", self.login_account_max_attempts, 1, 100_000),
            ("TMU_CAT_LOGIN_ACCOUNT_WINDOW_SECONDS", self.login_account_window_seconds, 5, 86_400),
            (
                "TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_BASE_SECONDS",
                self.login_account_lockout_base_seconds,
                1,
                MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS,
            ),
            (
                "TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_MAX_SECONDS",
                self.login_account_lockout_max_seconds,
                1,
                MAX_GLOBAL_ACCOUNT_LOCKOUT_SECONDS,
            ),
            ("TMU_CAT_LOGIN_ESCALATION_WINDOW_SECONDS", self.login_escalation_window_seconds, 10, 604_800),
            (
                "TMU_CAT_LOGIN_RATE_LIMIT_RETENTION_SECONDS",
                self.login_rate_limit_retention_seconds,
                60,
                2_592_000,
            ),
            (
                "TMU_CAT_LOGIN_RATE_LIMIT_CLEANUP_INTERVAL_SECONDS",
                self.login_rate_limit_cleanup_interval_seconds,
                1,
                86_400,
            ),
            (
                "TMU_CAT_LOGIN_RATE_LIMIT_CLEANUP_BATCH_SIZE",
                self.login_rate_limit_cleanup_batch_size,
                1,
                10_000,
            ),
            (
                "TMU_CAT_LOGIN_BLOCKED_AUDIT_INTERVAL_SECONDS",
                self.login_blocked_audit_interval_seconds,
                1,
                3_600,
            ),
            ("TMU_CAT_LOGIN_IN_FLIGHT_TTL_SECONDS", self.login_in_flight_ttl_seconds, 5, 300),
            (
                "TMU_CAT_API_RATE_LIMIT_PER_CREDENTIAL",
                self.api_rate_limit_per_credential,
                1,
                1_000_000,
            ),
            (
                "TMU_CAT_API_RATE_LIMIT_PER_ORGANISATION",
                self.api_rate_limit_per_organisation,
                1,
                10_000_000,
            ),
            ("TMU_CAT_API_RATE_LIMIT_WINDOW_SECONDS", self.api_rate_limit_window_seconds, 1, 86_400),
            (
                "TMU_CAT_API_RATE_LIMIT_RETENTION_SECONDS",
                self.api_rate_limit_retention_seconds,
                60,
                2_592_000,
            ),
            (
                "TMU_CAT_API_IDEMPOTENCY_RETENTION_SECONDS",
                self.api_idempotency_retention_seconds,
                60,
                2_592_000,
            ),
            (
                "TMU_CAT_API_CREDENTIAL_MAX_LIFETIME_DAYS",
                self.api_credential_max_lifetime_days,
                0,
                3_650,
            ),
            ("TMU_CAT_WEBHOOK_DELIVERY_MAX_ATTEMPTS", self.webhook_delivery_max_attempts, 1, 20),
            ("TMU_CAT_WEBHOOK_DELIVERY_TIMEOUT_SECONDS", self.webhook_delivery_timeout_seconds, 1, 120),
            ("TMU_CAT_WEBHOOK_RETRY_BASE_SECONDS", self.webhook_retry_base_seconds, 1, 86_400),
            ("TMU_CAT_WEBHOOK_RETRY_MAX_SECONDS", self.webhook_retry_max_seconds, 1, 604_800),
            ("TMU_CAT_WEBHOOK_DELIVERY_RETENTION_DAYS", self.webhook_delivery_retention_days, 1, 3_650),
        )
        for env_name, val, min_val, max_val in positive_bounds:
            if isinstance(val, bool) or val < min_val or val > max_val:
                raise ValueError(
                    f"Invalid {env_name}={val!r}: expected integer in [{min_val}, {max_val}]."
                )

        # Phase 25 — the platform must not run in a self-contradictory state. Each of these is a configuration
        # that would otherwise be discovered by a customer rather than by the operator.
        if self.api_rate_limit_per_credential > self.api_rate_limit_per_organisation:
            raise ValueError(
                "TMU_CAT_API_RATE_LIMIT_PER_CREDENTIAL cannot exceed "
                "TMU_CAT_API_RATE_LIMIT_PER_ORGANISATION: a single credential would be unable to reach its own "
                "documented limit."
            )
        if self.api_rate_limit_retention_seconds < self.api_rate_limit_window_seconds:
            raise ValueError(
                "TMU_CAT_API_RATE_LIMIT_RETENTION_SECONDS cannot be shorter than "
                "TMU_CAT_API_RATE_LIMIT_WINDOW_SECONDS: a bucket would expire before its window closed, "
                "resetting a client's counter mid-window."
            )
        if self.webhook_retry_base_seconds > self.webhook_retry_max_seconds:
            raise ValueError(
                "TMU_CAT_WEBHOOK_RETRY_BASE_SECONDS cannot exceed TMU_CAT_WEBHOOK_RETRY_MAX_SECONDS."
            )
        if self.api_platform_enabled and not self.api_rate_limit_enabled:
            raise ValueError(
                "TMU_CAT_API_PLATFORM_ENABLED requires TMU_CAT_API_RATE_LIMIT_ENABLED: exposing the public API "
                "without per-credential and per-organisation rate limits is a denial-of-service surface that "
                "would otherwise look protected. Enable both, or neither."
            )
        if self.api_platform_enabled or self.api_rate_limit_enabled:
            # Fail closed on key material. Both were previously derived from `session_secret`, which meant an
            # operator rotating that secret to recover from an unrelated incident silently invalidated every API
            # credential in the deployment. Credential validity is a durable integration contract, so the key that
            # protects it must be its own, documented, rotatable generation — and startup refuses rather than
            # quietly falling back.
            self._validate_api_credential_hash_keys()
        if self.api_rate_limit_enabled:
            if not self.api_rate_limit_hmac_secret.strip():
                raise ValueError(
                    "TMU_CAT_API_RATE_LIMIT_ENABLED requires TMU_CAT_API_RATE_LIMIT_HMAC_SECRET: API rate-limit "
                    "bucket keys must come from their own dedicated key, not from the session secret. Rotating "
                    "this key resets live counters (which is safe); rotating the session secret must not."
                )
            if self.is_hardened_environment() and len(self.api_rate_limit_hmac_secret.strip()) < 32:
                raise ValueError(
                    "TMU_CAT_API_RATE_LIMIT_HMAC_SECRET must be at least 32 characters in a hardened environment."
                )
        if self.login_account_ip_elevated_max_attempts > self.login_account_ip_max_attempts:
            raise ValueError(
                "TMU_CAT_LOGIN_ACCOUNT_IP_ELEVATED_MAX_ATTEMPTS cannot exceed "
                "TMU_CAT_LOGIN_ACCOUNT_IP_MAX_ATTEMPTS."
            )
        if self.login_account_elevated_threshold > self.login_account_max_attempts:
            raise ValueError(
                "TMU_CAT_LOGIN_ACCOUNT_ELEVATED_THRESHOLD cannot exceed "
                "TMU_CAT_LOGIN_ACCOUNT_MAX_ATTEMPTS."
            )
        if self.login_account_ip_lockout_base_seconds > self.login_account_ip_lockout_max_seconds:
            raise ValueError(
                "TMU_CAT_LOGIN_ACCOUNT_IP_LOCKOUT_BASE_SECONDS cannot exceed "
                "TMU_CAT_LOGIN_ACCOUNT_IP_LOCKOUT_MAX_SECONDS."
            )
        if self.login_ip_lockout_base_seconds > self.login_ip_lockout_max_seconds:
            raise ValueError(
                "TMU_CAT_LOGIN_IP_LOCKOUT_BASE_SECONDS cannot exceed "
                "TMU_CAT_LOGIN_IP_LOCKOUT_MAX_SECONDS."
            )
        if self.login_account_lockout_base_seconds > self.login_account_lockout_max_seconds:
            raise ValueError(
                "TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_BASE_SECONDS cannot exceed "
                "TMU_CAT_LOGIN_ACCOUNT_LOCKOUT_MAX_SECONDS."
            )

        max_window = max(
            self.login_account_ip_window_seconds,
            self.login_ip_window_seconds,
            self.login_account_window_seconds,
        )
        if self.login_escalation_window_seconds < max_window:
            raise ValueError(
                "TMU_CAT_LOGIN_ESCALATION_WINDOW_SECONDS must be >= the largest login rate-limit window."
            )
        max_lockout = max(
            self.login_account_ip_lockout_max_seconds,
            self.login_ip_lockout_max_seconds,
            self.login_account_lockout_max_seconds,
        )
        if self.login_rate_limit_retention_seconds < max(self.login_escalation_window_seconds, max_lockout):
            raise ValueError(
                "TMU_CAT_LOGIN_RATE_LIMIT_RETENTION_SECONDS must be >= escalation window and max lockout duration."
            )

        if self.login_rate_limit_hmac_secret and self._is_placeholder_or_weak_secret(
            self.login_rate_limit_hmac_secret
        ):
            raise ValueError(
                "Invalid TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET: must be at least 32 random, "
                "non-placeholder, non-default characters when set."
            )

    def effective_password_reset_delivery_backend(self) -> str:
        raw = self.password_reset_delivery_backend.strip().lower()
        if raw == "auto":
            return "disabled" if self.is_hardened_environment() else "dev_safe_log"
        return raw

    def effective_email_backend(self) -> str:
        """Resolve ``auto`` honestly: fail closed in hardened environments, dev sink otherwise."""
        raw = self.email_backend.strip().lower()
        if raw == "auto":
            return "disabled" if self.is_hardened_environment() else "dev_log"
        return raw

    def effective_delivery_lease_seconds(self) -> int:
        """Lease granted for one attempt.

        The lease is renewed immediately before each send and must outlive the transport's own bound,
        otherwise a slow-but-successful SMTP operation could be re-claimed by another runner and the
        message sent twice. The floor is therefore ``smtp timeout + margin``, never a bare default.
        """
        transport_bound = int(self.email_smtp_timeout_seconds) * 2 + int(
            self.notification_delivery_lease_margin_seconds
        )
        return max(int(self.notification_delivery_lease_seconds), transport_bound, 30)

    def email_link_base(self) -> str:
        """Trimmed public origin used to build authenticated links (``""`` when unset).

        Phase 24: an email lands in a *person's* browser, so a deep link must point at the frontend origin of a
        split deployment. ``TMU_CAT_PUBLIC_APP_BASE_URL`` stays the single-origin setting and the fallback, so
        every pre-Phase-24 deployment keeps working unchanged.
        """
        return self.frontend_origin() or self.public_app_base_url.strip().rstrip("/")

    # ── Phase 24 — the two public origins of a split deployment ──────────────
    def _normalized_origin(self, raw: str) -> str:
        """A configured origin with trailing slashes removed; rejected unless it is a bare origin."""
        value = (raw or "").strip().rstrip("/")
        if not value:
            return ""
        if not _PUBLIC_ORIGIN_RE.match(value):
            raise ValueError(
                "A public origin must be a bare 'scheme://host[:port]' with no path, query, fragment or "
                f"credentials; got {value!r}."
            )
        host_port = value.split("://", 1)[1]
        if ":" in host_port:
            port = int(host_port.rsplit(":", 1)[1])
            if not 1 <= port <= 65_535:
                raise ValueError(f"A public origin must carry a valid TCP port; got {value!r}.")
        return value

    def frontend_origin(self) -> str:
        """The browser application's public origin, or ``""`` when it is not configured separately."""
        return self._normalized_origin(self.public_frontend_origin)

    def api_origin(self) -> str:
        """The API's public origin — what an OIDC callback URL is built from.

        Resolution order is deliberate:

        1. ``TMU_CAT_PUBLIC_BACKEND_ORIGIN`` — a split deployment, stated explicitly;
        2. ``TMU_CAT_PUBLIC_APP_BASE_URL`` — a single-origin deployment, unchanged from before Phase 24.

        There is deliberately no fallback to the frontend origin. A callback URL composed from the frontend
        host would name a service that holds no state row, no PKCE verifier and no client secret: the user
        would authenticate successfully and then land on a 404, with nothing in the ledger to explain why.
        """
        return self._normalized_origin(self.public_backend_origin) or self.public_app_base_url.strip().rstrip(
            "/"
        )

    def sso_outcome_origin(self) -> str:
        """Where a callback sends the browser afterwards: the frontend, or same-origin when not split."""
        return self.frontend_origin() or self.api_origin()

    # ── Phase 24, review round 3 — is this deployment actually two sites? ────
    def sso_is_single_origin(self) -> bool:
        """Whether the application and the API are the same origin, so the flow needs no cross-site cookie."""
        frontend = self.frontend_origin()
        return not frontend or frontend == self.api_origin()

    def sso_cross_site_cookies_required(self) -> bool:
        """Whether the browser must send a *third-party* cookie for a split-origin sign-in to work.

        This is a different question from "different origin", and conflating the two is the defect review round
        3 found: `cat.pages.dev` and `cat-api.onrender.com` are different origins **and different sites**, so a
        `SameSite=Lax` cookie is never sent on the redemption `fetch`, and Chromium does not even *store* the
        binding cookie set by the cross-site `start` response.

        Review round 5 added the scheme to the question. The registrable domain is necessary and not sufficient:
        every cookie in this flow is `Secure`, so a pair that mixes `https` with `http` cannot complete the
        journey in any browser. Such a pair is *not* same-site (see `site_scope.is_same_site`), which makes it
        fall through to this method's refusal path instead of being quietly granted `SameSite=Lax` because the
        hostnames happened to match.
        """
        frontend = self.frontend_origin()
        if not frontend:
            return False
        return not site_scope.is_same_site(frontend, self.api_origin())

    def sso_secure_transport_required_but_missing(self) -> bool:
        """True when a split deployment mixes schemes, so no cookie policy can rescue it.

        Reported separately from the site question because the remedy is different: the fix is a certificate and
        an `https` origin, not a custom domain. `https` in a hardened environment already refuses `http`; this
        makes the same answer true everywhere, and keeps the two refusals legible to an operator.
        """
        frontend = self.frontend_origin()
        if not frontend:
            return False
        backend = self.api_origin()
        if not backend:
            return False
        return not (site_scope.is_secure_origin(frontend) and site_scope.is_secure_origin(backend))

    def sso_cookie_samesite(self) -> str:
        """The `SameSite` value the transaction cookies must carry, derived from the site relationship.

        * same origin or same site → ``"lax"``: first-party cookies, no third-party-cookie dependency at all,
          and a cross-site `POST` still cannot carry them.
        * different site → ``"none"``: the only value a browser will send on the cross-site redemption
          `fetch`. It is a real dependency on third-party cookies, which is why the deployment is *required*
          to be same-site (see `validate_public_origin_configuration`) and why this branch exists only for a
          deployment that has taken that conscious trade — it is refused by default.
        """
        return "none" if self.sso_cross_site_cookies_required() else "lax"

    def validate_public_origin_configuration(self) -> None:
        """Parse and cross-check the public origins at startup, in every environment.

        Three properties are enforced here rather than discovered at first use:

        * each origin is a bare ``scheme://host[:port]`` — a value with a path cannot compose a callback URL
          without inventing a meaning for the extra segments;
        * in a hardened environment every configured origin is **https**: an authorization code, a client
          secret and a session token all travel across these origins;
        * a configured frontend origin is also an allowed CORS origin, because the approved deployment serves
          the application from a different site. Without that entry every `fetch` from the application is
          blocked by the browser, and the symptom looks like an outage rather than a configuration mistake.
        """
        frontend = self.frontend_origin()
        configured_backend = self._normalized_origin(self.public_backend_origin)
        legacy = self.public_app_base_url.strip().rstrip("/")
        if legacy and not _PUBLIC_ORIGIN_RE.match(legacy):
            raise ValueError(
                "TMU_CAT_PUBLIC_APP_BASE_URL must be an absolute http(s) origin, for example "
                "https://cat.example.org."
            )
        if self.is_hardened_environment():
            for env_name, origin in (
                ("TMU_CAT_PUBLIC_BACKEND_ORIGIN", configured_backend),
                ("TMU_CAT_PUBLIC_APP_BASE_URL", legacy),
                ("TMU_CAT_PUBLIC_FRONTEND_ORIGIN", frontend),
            ):
                if origin and not origin.lower().startswith("https://"):
                    raise ValueError(
                        f"{env_name} must be an https origin in '{self.environment}': an SSO callback, the "
                        "authorization code it carries and the session it produces must never travel over "
                        "plaintext."
                    )
        if frontend:
            allowed = {origin.rstrip("/").lower() for origin in self.parsed_cors_origins()}
            if "*" not in allowed and frontend.lower() not in allowed:
                raise ValueError(
                    "TMU_CAT_PUBLIC_FRONTEND_ORIGIN is not listed in TMU_CAT_CORS_ORIGINS. A frontend served "
                    "from a different origin must be allowed to call this API, or every request from the "
                    "application is refused by the browser."
                )
        # ── The site relationship, which decides whether the cookies can work at all ──
        # The scheme is checked first, because it has a different remedy: a certificate and an https origin, not
        # a custom domain. Every cookie in this flow is `Secure`, so a plaintext end of a split deployment cannot
        # store or send them, and no `SameSite` value changes that. Hardened environments already refuse http;
        # this makes the answer the same in every environment, from the rule rather than from the environment's
        # name — a browser does not know what an environment is called.
        if self.sso_secure_transport_required_but_missing():
            insecure = [
                entry
                for entry in (
                    ("TMU_CAT_PUBLIC_FRONTEND_ORIGIN", frontend),
                    ("TMU_CAT_PUBLIC_BACKEND_ORIGIN", self.api_origin()),
                )
                if entry[1] and not site_scope.is_secure_origin(entry[1])
            ]
            raise ValueError(
                "A split single-sign-on deployment requires https on both origins: "
                + ", ".join(f"{name}={origin!r} is {site_scope.scheme_of(origin) or 'scheme-less'}" for name, origin in insecure)
                + ". Every cookie in the sign-in transaction is `Secure`, so a browser will neither store nor "
                "send it from a plaintext origin, and no SameSite value changes that. Serve both hosts over "
                "https (the custom domains in docs/phase24-identity-federation.md §7.1 have certificates), or "
                "use a single https origin via TMU_CAT_PUBLIC_APP_BASE_URL."
            )
        if self.sso_cross_site_cookies_required() and not self.allow_cross_site_sso_cookies:
            frontend_site = site_scope.describe_site(frontend)
            backend_site = site_scope.describe_site(self.api_origin())
            # By the time this runs, both origins are secure (the scheme is checked first), so "not same-site"
            # here always means "different registrable domains" — the message must not say "different sites"
            # when the sites are in fact equal, which is exactly the confusion review round 5 found.
            assert frontend_site["site"] != backend_site["site"], (frontend_site, backend_site)
            raise ValueError(
                "TMU_CAT_PUBLIC_FRONTEND_ORIGIN and TMU_CAT_PUBLIC_BACKEND_ORIGIN are on different *sites* "
                f"('{frontend_site['site']}' vs '{backend_site['site']}'). The single sign-on transaction cookies "
                "would be third-party cookies on the redemption request: browsers do not send them (and "
                "Chromium does not even store the binding cookie set by a cross-site 'start'), so the browser "
                "journey would fail after the user had already authenticated. Deploy the two hosts under one "
                f"registrable domain — for example app.example.com (Cloudflare Pages) and api.example.com "
                f"(Render) — which needs no third-party cookies at all. This decision uses the Public Suffix "
                f"List (data revision {site_scope.public_suffix_list_version()}): "
                + " and ".join(
                    f"{entry['host']} is under the {entry['section']} suffix '{entry['suffix']}', so its site "
                    f"is '{entry['site']}'"
                    for entry in (frontend_site, backend_site)
                    if entry["host"]
                )
                + ". If a same-site custom domain is genuinely impossible, set "
                "TMU_CAT_ALLOW_CROSS_SITE_SSO_COOKIES=true to accept the third-party-cookie dependency "
                "explicitly."
            )

    def validate_notification_delivery_configuration(self) -> None:
        """Reject unsafe, inverted or nonsensical Phase 19 delivery settings at startup."""
        backend = self.email_backend.strip().lower()
        if backend not in {"auto", "disabled", "dev_log", "memory_test", "smtp"}:
            raise ValueError(
                "Unsupported TMU_CAT_EMAIL_BACKEND="
                f"{self.email_backend!r}: expected auto, disabled, dev_log, memory_test or smtp."
            )
        bounds: tuple[tuple[str, int, int, int], ...] = (
            ("TMU_CAT_EMAIL_SMTP_PORT", self.email_smtp_port, 1, 65_535),
            ("TMU_CAT_EMAIL_SMTP_TIMEOUT_SECONDS", self.email_smtp_timeout_seconds, 1, 120),
            ("TMU_CAT_NOTIFICATION_DELIVERY_BATCH_SIZE", self.notification_delivery_batch_size, 1, 1_000),
            ("TMU_CAT_NOTIFICATION_DELIVERY_MAX_ATTEMPTS", self.notification_delivery_max_attempts, 1, 20),
            ("TMU_CAT_NOTIFICATION_DELIVERY_LEASE_SECONDS", self.notification_delivery_lease_seconds, 10, 86_400),
            (
                "TMU_CAT_NOTIFICATION_DELIVERY_LEASE_MARGIN_SECONDS",
                self.notification_delivery_lease_margin_seconds,
                0,
                3_600,
            ),
            (
                "TMU_CAT_NOTIFICATION_DELIVERY_RETRY_BASE_SECONDS",
                self.notification_delivery_retry_base_seconds,
                1,
                3_600,
            ),
            (
                "TMU_CAT_NOTIFICATION_DELIVERY_RETRY_MAX_SECONDS",
                self.notification_delivery_retry_max_seconds,
                1,
                86_400,
            ),
            ("TMU_CAT_NOTIFICATION_DIGEST_WINDOW_SECONDS", self.notification_digest_window_seconds, 900, 604_800),
            ("TMU_CAT_OPERATIONAL_CYCLE_LOCK_SECONDS", self.operational_cycle_lock_seconds, 30, 86_400),
        )
        for env_name, val, min_val, max_val in bounds:
            if type(val) is bool or not isinstance(val, int) or val < min_val or val > max_val:
                raise ValueError(
                    f"Invalid {env_name}={val!r}: must be an integer between {min_val} and {max_val}."
                )
        if self.notification_delivery_retry_max_seconds < self.notification_delivery_retry_base_seconds:
            raise ValueError(
                "TMU_CAT_NOTIFICATION_DELIVERY_RETRY_MAX_SECONDS cannot be lower than "
                "TMU_CAT_NOTIFICATION_DELIVERY_RETRY_BASE_SECONDS."
            )
        if not 0.0 <= float(self.notification_delivery_jitter_ratio) <= 1.0:
            raise ValueError(
                "TMU_CAT_NOTIFICATION_DELIVERY_JITTER_RATIO must be between 0.0 and 1.0."
            )
        if self.email_smtp_use_tls and self.email_smtp_use_starttls:
            raise ValueError(
                "TMU_CAT_EMAIL_SMTP_USE_TLS (implicit TLS) and TMU_CAT_EMAIL_SMTP_USE_STARTTLS "
                "(explicit STARTTLS) are mutually exclusive; choose one."
            )
        # The origins themselves are validated (and cross-checked against CORS) by
        # `validate_public_origin_configuration`, which runs eagerly for every environment.
        self.validate_public_origin_configuration()

    def validate_password_reset_configuration(self) -> None:
        """Eagerly reject unsafe, negative, inverted, or weak WP-3 password-reset settings."""
        bounds: tuple[tuple[str, int, int, int], ...] = (
            ("TMU_CAT_PASSWORD_RESET_TOKEN_TTL_SECONDS", self.password_reset_token_ttl_seconds, 60, 7_200),
            (
                "TMU_CAT_PASSWORD_RESET_MAX_ACTIVE_TOKENS_PER_USER",
                self.password_reset_max_active_tokens_per_user,
                1,
                5,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_REQUEST_WINDOW_SECONDS",
                self.password_reset_request_window_seconds,
                5,
                86_400,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_MAX_REQUESTS_PER_EMAIL",
                self.password_reset_max_requests_per_email,
                1,
                1_000,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_MAX_REQUESTS_PER_IP",
                self.password_reset_max_requests_per_ip,
                1,
                10_000,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_MAX_REQUESTS_PER_EMAIL_IP",
                self.password_reset_max_requests_per_email_ip,
                1,
                1_000,
            ),
            ("TMU_CAT_PASSWORD_RESET_COOLDOWN_SECONDS", self.password_reset_cooldown_seconds, 1, 86_400),
            (
                "TMU_CAT_PASSWORD_RESET_CONFIRM_MAX_ATTEMPTS_PER_IP",
                self.password_reset_confirm_max_attempts_per_ip,
                1,
                10_000,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_RETENTION_SECONDS",
                self.password_reset_retention_seconds,
                60,
                30 * 86_400,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_CLEANUP_INTERVAL_SECONDS",
                self.password_reset_cleanup_interval_seconds,
                1,
                86_400,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_CLEANUP_BATCH_SIZE",
                self.password_reset_cleanup_batch_size,
                1,
                10_000,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_BLOCKED_AUDIT_INTERVAL_SECONDS",
                self.password_reset_blocked_audit_interval_seconds,
                1,
                86_400,
            ),
            ("TMU_CAT_PASSWORD_RESET_SMTP_PORT", self.password_reset_smtp_port, 1, 65_535),
            (
                "TMU_CAT_PASSWORD_RESET_SMTP_TIMEOUT_SECONDS",
                self.password_reset_smtp_timeout_seconds,
                1,
                120,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_OUTBOX_BATCH_SIZE",
                self.password_reset_outbox_batch_size,
                1,
                500,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS",
                self.password_reset_outbox_max_attempts,
                1,
                10,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_OUTBOX_RETRY_BASE_SECONDS",
                self.password_reset_outbox_retry_base_seconds,
                1,
                3_600,
            ),
            (
                "TMU_CAT_PASSWORD_RESET_OUTBOX_LEASE_SECONDS",
                self.password_reset_outbox_lease_seconds,
                5,
                3_600,
            ),
            ("TMU_CAT_SLA_WORKER_BATCH_SIZE", self.sla_worker_batch_size, 1, 1_000),
            ("TMU_CAT_SLA_WORKER_MAX_ATTEMPTS", self.sla_worker_max_attempts, 1, 10),
            ("TMU_CAT_SLA_WORKER_LEASE_SECONDS", self.sla_worker_lease_seconds, 30, 86_400),
            ("TMU_CAT_SLA_WORKER_NEXT_INTERVAL_SECONDS", self.sla_worker_next_interval_seconds, 30, 86_400),
        )
        for env_name, val, min_val, max_val in bounds:
            if type(val) is bool or not isinstance(val, int) or val < min_val or val > max_val:
                raise ValueError(
                    f"Invalid {env_name}={val!r}: must be an integer between {min_val} and {max_val}."
                )

        if (
            type(self.password_reset_outbox_poll_interval_seconds) is bool
            or not isinstance(self.password_reset_outbox_poll_interval_seconds, (int, float))
            or self.password_reset_outbox_poll_interval_seconds < 0.05
            or self.password_reset_outbox_poll_interval_seconds > 300.0
        ):
            raise ValueError(
                "Invalid TMU_CAT_PASSWORD_RESET_OUTBOX_POLL_INTERVAL_SECONDS="
                f"{self.password_reset_outbox_poll_interval_seconds!r}: must be between 0.05 and 300.0."
            )

        if self.password_reset_max_requests_per_email_ip > self.password_reset_max_requests_per_ip:
            raise ValueError(
                "TMU_CAT_PASSWORD_RESET_MAX_REQUESTS_PER_EMAIL_IP cannot exceed "
                "TMU_CAT_PASSWORD_RESET_MAX_REQUESTS_PER_IP."
            )
        min_retention = max(
            self.password_reset_token_ttl_seconds,
            self.password_reset_request_window_seconds,
            self.password_reset_cooldown_seconds,
        )
        if self.password_reset_retention_seconds < min_retention:
            raise ValueError(
                "TMU_CAT_PASSWORD_RESET_RETENTION_SECONDS must be >= token TTL, request window, and cooldown."
            )
        if self.password_reset_hmac_secret and self._is_placeholder_or_weak_secret(
            self.password_reset_hmac_secret
        ):
            raise ValueError(
                "Invalid TMU_CAT_PASSWORD_RESET_HMAC_SECRET: must be at least 32 random, "
                "non-placeholder, non-default characters when set."
            )
        if self.password_reset_outbox_secret and self._is_placeholder_or_weak_secret(
            self.password_reset_outbox_secret
        ):
            raise ValueError(
                "Invalid TMU_CAT_PASSWORD_RESET_OUTBOX_SECRET: must be at least 32 random, "
                "non-placeholder, non-default characters when set."
            )
        backend_raw = self.password_reset_delivery_backend.strip().lower()
        if backend_raw not in {"auto", "disabled", "dev_safe_log", "memory_test", "smtp"}:
            raise ValueError(
                f"Unsupported TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND={self.password_reset_delivery_backend!r}."
            )
        url_tmpl = self.password_reset_url_template.strip()
        if "{token}" not in url_tmpl or any(ch.isspace() for ch in url_tmpl):
            raise ValueError(
                "TMU_CAT_PASSWORD_RESET_URL_TEMPLATE must contain '{token}' and contain no whitespace."
            )
        if self.password_reset_smtp_use_tls and self.password_reset_smtp_use_starttls:
            raise ValueError(
                "Configure either TMU_CAT_PASSWORD_RESET_SMTP_USE_TLS=true or "
                "TMU_CAT_PASSWORD_RESET_SMTP_USE_STARTTLS=true, not both simultaneously."
            )

    def _forbidden_mfa_key_fingerprints(self) -> tuple[set[str], set[bytes]]:
        """Collect raw strings and 32-byte representations of non-MFA secrets that MUST NEVER be reused."""
        raw_strings: set[str] = {DEFAULT_DEV_SESSION_SECRET}
        forbidden_bytes: set[bytes] = set()
        for candidate in (
            self.session_secret,
            self.security_audit_hmac_secret,
            self.login_rate_limit_hmac_secret,
            self.password_reset_hmac_secret,
            self.password_reset_outbox_secret,
            self.mfa_hmac_secret,
            DEFAULT_DEV_SESSION_SECRET,
        ):
            trimmed = candidate.strip()
            if not trimmed:
                continue
            raw_strings.add(trimmed)
            utf8 = trimmed.encode("utf-8")
            if len(utf8) == 32:
                forbidden_bytes.add(utf8)
            forbidden_bytes.add(hashlib.sha256(utf8).digest())
            try:
                dec = decode_mfa_aes256_key_bytes(trimmed)
                forbidden_bytes.add(dec)
            except ValueError:
                pass
        return raw_strings, forbidden_bytes

    def parsed_mfa_encryption_keyring(self) -> tuple[str, dict[str, bytes]] | None:
        """Parse and validate `TMU_CAT_MFA_ENCRYPTION_KEYS` into `(active_version, {version: 32B_key})`.

        Returns `None` only when `mfa_encryption_keys` is unconfigured (`""`). Any non-empty
        configuration is strictly validated for syntax, 256-bit key length, key-version presence,
        and complete cryptographic isolation from session, audit, login-RL, password-reset, and
        MFA-HMAC secrets.
        """
        active_ver = self.mfa_encryption_active_key_version.strip()
        if not _MFA_KEY_VERSION_RE.fullmatch(active_ver):
            raise ValueError(
                "Invalid TMU_CAT_MFA_ENCRYPTION_ACTIVE_KEY_VERSION="
                f"{self.mfa_encryption_active_key_version!r}: expected 1..32 [A-Za-z0-9_-] chars."
            )

        raw_keyring = self.mfa_encryption_keys.strip()
        if not raw_keyring:
            return None

        forbidden_raw, forbidden_bytes = self._forbidden_mfa_key_fingerprints()
        dev_key_bytes = bytes.fromhex(DEFAULT_DEV_MFA_AES256_KEY_HEX)
        is_hardened = self.is_hardened_environment()

        parsed: dict[str, bytes] = {}
        seen_key_material: dict[bytes, str] = {}
        for item in raw_keyring.split(","):
            entry = item.strip()
            if not entry or ":" not in entry:
                raise ValueError(
                    "Invalid TMU_CAT_MFA_ENCRYPTION_KEYS: each entry must have format '<version>:<key>'."
                )
            ver_part, key_part = entry.split(":", 1)
            ver = ver_part.strip()
            encoded_key = key_part.strip()
            if not _MFA_KEY_VERSION_RE.fullmatch(ver):
                raise ValueError(
                    f"Invalid MFA key version '{ver}' in TMU_CAT_MFA_ENCRYPTION_KEYS."
                )
            if ver in parsed:
                raise ValueError(
                    f"Duplicate MFA key version '{ver}' in TMU_CAT_MFA_ENCRYPTION_KEYS."
                )
            if encoded_key in forbidden_raw:
                raise ValueError(
                    "Refusing to reuse session, password-reset, rate-limit, or audit HMAC secret "
                    "as an MFA encryption key in TMU_CAT_MFA_ENCRYPTION_KEYS."
                )
            key_bytes = decode_mfa_aes256_key_bytes(encoded_key)
            if key_bytes in forbidden_bytes:
                raise ValueError(
                    "Refusing to reuse session, password-reset, rate-limit, or audit HMAC key material "
                    "as an MFA encryption key in TMU_CAT_MFA_ENCRYPTION_KEYS."
                )
            if is_hardened and key_bytes == dev_key_bytes:
                raise ValueError(
                    f"Refusing to use development static MFA encryption key in '{self.environment}'."
                )
            if key_bytes in seen_key_material:
                raise ValueError(
                    f"Duplicate MFA key material across versions '{seen_key_material[key_bytes]}' and '{ver}'."
                )
            seen_key_material[key_bytes] = ver
            parsed[ver] = key_bytes

        if active_ver not in parsed:
            raise ValueError(
                f"TMU_CAT_MFA_ENCRYPTION_ACTIVE_KEY_VERSION='{active_ver}' is not present in "
                f"TMU_CAT_MFA_ENCRYPTION_KEYS versions ({sorted(parsed.keys())})."
            )
        return active_ver, parsed

    def validate_mfa_configuration(self) -> None:
        """Eagerly validate WP-4 MFA bounds, issuer syntax, HMAC secret strength, and AEAD keyring."""
        if (
            type(self.mfa_challenge_ttl_seconds) is bool
            or not isinstance(self.mfa_challenge_ttl_seconds, int)
            or self.mfa_challenge_ttl_seconds != MFA_LOGIN_CHALLENGE_TTL_SECONDS
        ):
            raise ValueError(
                f"Invalid TMU_CAT_MFA_CHALLENGE_TTL_SECONDS={self.mfa_challenge_ttl_seconds!r}: "
                f"login MFA challenge lifetime is fixed by security policy to exactly "
                f"{MFA_LOGIN_CHALLENGE_TTL_SECONDS} seconds (5 minutes)."
            )

        bounds: tuple[tuple[str, int, int, int], ...] = (
            ("TMU_CAT_MFA_CHALLENGE_MAX_ATTEMPTS", self.mfa_challenge_max_attempts, 1, 20),
            (
                "TMU_CAT_MFA_MAX_ACTIVE_CHALLENGES_PER_USER",
                self.mfa_max_active_challenges_per_user,
                1,
                10,
            ),
            ("TMU_CAT_MFA_STEP_UP_TTL_SECONDS", self.mfa_step_up_ttl_seconds, 30, 1_800),
            (
                "TMU_CAT_MFA_PENDING_ENROLLMENT_TTL_SECONDS",
                self.mfa_pending_enrollment_ttl_seconds,
                60,
                3_600,
            ),
            (
                "TMU_CAT_MFA_RATE_LIMIT_WINDOW_SECONDS",
                self.mfa_rate_limit_window_seconds,
                5,
                86_400,
            ),
            (
                "TMU_CAT_MFA_MAX_VERIFY_ATTEMPTS_PER_IP",
                self.mfa_max_verify_attempts_per_ip,
                1,
                10_000,
            ),
            (
                "TMU_CAT_MFA_MAX_VERIFY_ATTEMPTS_PER_USER_IP",
                self.mfa_max_verify_attempts_per_user_ip,
                1,
                1_000,
            ),
            (
                "TMU_CAT_MFA_MAX_STEP_UP_ATTEMPTS_PER_USER",
                self.mfa_max_step_up_attempts_per_user,
                1,
                1_000,
            ),
            (
                "TMU_CAT_MFA_MAX_STEP_UP_ATTEMPTS_PER_IP",
                self.mfa_max_step_up_attempts_per_ip,
                1,
                10_000,
            ),
            ("TMU_CAT_MFA_COOLDOWN_SECONDS", self.mfa_cooldown_seconds, 1, 86_400),
            ("TMU_CAT_MFA_RETENTION_SECONDS", self.mfa_retention_seconds, 60, 30 * 86_400),
            ("TMU_CAT_MFA_CLEANUP_INTERVAL_SECONDS", self.mfa_cleanup_interval_seconds, 1, 86_400),
            ("TMU_CAT_MFA_CLEANUP_BATCH_SIZE", self.mfa_cleanup_batch_size, 1, 10_000),
            (
                "TMU_CAT_MFA_BLOCKED_AUDIT_INTERVAL_SECONDS",
                self.mfa_blocked_audit_interval_seconds,
                1,
                86_400,
            ),
        )
        for env_name, val, min_val, max_val in bounds:
            if type(val) is bool or not isinstance(val, int) or val < min_val or val > max_val:
                raise ValueError(
                    f"Invalid {env_name}={val!r}: must be an integer between {min_val} and {max_val}."
                )

        if self.mfa_max_verify_attempts_per_user_ip > self.mfa_max_verify_attempts_per_ip:
            raise ValueError(
                "TMU_CAT_MFA_MAX_VERIFY_ATTEMPTS_PER_USER_IP cannot exceed "
                "TMU_CAT_MFA_MAX_VERIFY_ATTEMPTS_PER_IP."
            )
        min_mfa_retention = max(
            self.mfa_challenge_ttl_seconds,
            self.mfa_step_up_ttl_seconds,
            self.mfa_pending_enrollment_ttl_seconds,
            self.mfa_rate_limit_window_seconds,
            self.mfa_cooldown_seconds,
        )
        if self.mfa_retention_seconds < min_mfa_retention:
            raise ValueError(
                "TMU_CAT_MFA_RETENTION_SECONDS must be >= MFA challenge, step-up, enrollment, "
                "rate-limit window, and cooldown durations."
            )

        issuer = self.mfa_issuer_name.strip()
        if not issuer or len(issuer) > 64 or ":" in issuer or any(ord(c) < 32 for c in issuer):
            raise ValueError(
                "Invalid TMU_CAT_MFA_ISSUER_NAME: must be 1..64 printable characters without ':'."
            )

        if self.mfa_hmac_secret and self._is_placeholder_or_weak_secret(self.mfa_hmac_secret):
            raise ValueError(
                "Invalid TMU_CAT_MFA_HMAC_SECRET: must be at least 32 random, "
                "non-placeholder, non-default characters when set."
            )

        keyring = self.parsed_mfa_encryption_keyring()
        if self.mfa_require_encryption_key and keyring is None:
            raise ValueError(
                "TMU_CAT_MFA_REQUIRE_ENCRYPTION_KEY=true requires TMU_CAT_MFA_ENCRYPTION_KEYS "
                "to be configured with at least one valid '<version>:<32-byte-key>' entry."
            )

    def validate_staging_admin_mfa_suspension(self) -> None:
        """Validate the explicit one-principal staging-only MFA suspension window."""
        values = (
            self.staging_admin_mfa_suspension_user_id,
            self.staging_admin_mfa_suspension_organisation_id,
            self.staging_admin_mfa_suspension_starts_at,
            self.staging_admin_mfa_suspension_expires_at,
        )
        if not any(value is not None for value in values):
            return
        if not all(value is not None for value in values):
            raise ValueError(
                "Staging administrator MFA suspension requires user ID, organisation ID, "
                "UTC start, and UTC expiry together."
            )
        if self.environment.strip().lower() != "staging":
            raise ValueError("Staging administrator MFA suspension is permitted only in 'staging'.")
        for label, raw_id in (
            ("user ID", self.staging_admin_mfa_suspension_user_id),
            ("organisation ID", self.staging_admin_mfa_suspension_organisation_id),
        ):
            try:
                parsed = uuid.UUID(str(raw_id))
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError(f"Staging administrator MFA suspension {label} must be a UUID.") from exc
            if str(parsed) != str(raw_id):
                raise ValueError(f"Staging administrator MFA suspension {label} must be lowercase canonical UUID form.")
        starts_at = self.staging_admin_mfa_suspension_starts_at
        expires_at = self.staging_admin_mfa_suspension_expires_at
        assert starts_at is not None and expires_at is not None
        for label, value in (("start", starts_at), ("expiry", expires_at)):
            if value.tzinfo is None or value.utcoffset() != timedelta(0):
                raise ValueError(f"Staging administrator MFA suspension {label} must be an explicit UTC timestamp.")
        duration = expires_at - starts_at
        if duration <= timedelta(0) or duration > timedelta(hours=2):
            raise ValueError("Staging administrator MFA suspension duration must be >0 and at most 2 hours.")

    def staging_admin_mfa_suspension_targets_principal(
        self,
        *,
        user_id: str,
        organisation_id: str,
    ) -> bool:
        """Match the configured staging principal, independent of later role changes."""
        return bool(
            self.environment.strip().lower() == "staging"
            and self.staging_admin_mfa_suspension_user_id == user_id
            and self.staging_admin_mfa_suspension_organisation_id == organisation_id
            and self.staging_admin_mfa_suspension_starts_at is not None
            and self.staging_admin_mfa_suspension_expires_at is not None
        )

    def staging_admin_mfa_suspension_active(
        self,
        *,
        user_id: str,
        organisation_id: str,
        role: str,
        now: datetime | None = None,
    ) -> bool:
        """Return true only for the exact configured admin principal during its UTC window."""
        if role.strip().lower() not in {"admin", "platform_admin"}:
            return False
        if not self.staging_admin_mfa_suspension_targets_principal(
            user_id=user_id,
            organisation_id=organisation_id,
        ):
            return False
        moment = now or datetime.now(timezone.utc)
        if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
            return False
        return self.staging_admin_mfa_suspension_starts_at <= moment < self.staging_admin_mfa_suspension_expires_at

    @model_validator(mode="after")
    def _validate_eager_invariants(self) -> Settings:
        self.validate_public_origin_configuration()
        self.validate_login_abuse_configuration()
        self.validate_password_reset_configuration()
        self.validate_mfa_configuration()
        self.validate_staging_admin_mfa_suspension()
        self.validate_delivery_attestation_configuration()
        self.validate_notification_delivery_configuration()
        return self

    def validate_deployment_security(self) -> None:
        """Fail fast if staging/production boots with insecure dev defaults or invalid proxy/R2 config."""
        from app.services.password_policy_service import (
            PASSWORD_MIN_LENGTH,
            PasswordPolicyViolationError,
            validate_password_policy,
        )

        if self.session_ttl_hours < 1:
            raise ValueError("TMU_CAT_SESSION_TTL_HOURS must be at least 1 hour.")
        if self.session_idle_timeout_seconds < 1:
            raise ValueError("TMU_CAT_SESSION_IDLE_TIMEOUT_SECONDS must be positive.")
        if self.session_activity_touch_interval_seconds < 1:
            raise ValueError("TMU_CAT_SESSION_ACTIVITY_TOUCH_INTERVAL_SECONDS must be positive.")

        self.validate_public_origin_configuration()
        self.validate_login_abuse_configuration()
        self.validate_password_reset_configuration()
        self.validate_mfa_configuration()
        self.validate_staging_admin_mfa_suspension()
        self.validate_delivery_attestation_configuration()
        self.validate_notification_delivery_configuration()

        # Validate all configured trusted proxy CIDRs eagerly at startup in every environment.
        trusted_networks = self.parsed_trusted_proxy_networks()

        backend_norm = self.storage_backend.strip().lower()
        if backend_norm not in {"local", "r2"}:
            raise ValueError(
                f"Unsupported TMU_CAT_STORAGE_BACKEND='{self.storage_backend}'. Expected 'local' or 'r2'."
            )
        if backend_norm == "r2":
            missing = [
                name
                for name, val in (
                    ("TMU_CAT_R2_ENDPOINT_URL", self.r2_endpoint_url),
                    ("TMU_CAT_R2_BUCKET_NAME", self.r2_bucket_name),
                    ("TMU_CAT_R2_ACCESS_KEY_ID", self.r2_access_key_id),
                    ("TMU_CAT_R2_SECRET_ACCESS_KEY", self.r2_secret_access_key),
                )
                if not val.strip()
            ]
            if missing:
                raise ValueError(
                    f"Cloudflare R2 storage backend requires environment variables: {', '.join(missing)}"
                )

        is_hardened = self.is_hardened_environment()
        if not is_hardened:
            try:
                validate_password_policy(
                    self.default_demo_password,
                    allow_dev_bootstrap_default=True,
                    dev_bootstrap_default_value=DEFAULT_DEV_DEMO_PASSWORD,
                )
            except PasswordPolicyViolationError as exc:
                raise ValueError(
                    f"Invalid TMU_CAT_DEFAULT_DEMO_PASSWORD: {exc.safe_message}"
                ) from None

        if is_hardened:
            if (
                self.session_secret == DEFAULT_DEV_SESSION_SECRET
                or len(self.session_secret.strip()) < 32
            ):
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with default or short TMU_CAT_SESSION_SECRET "
                    "(minimum 32 random characters required)."
                )
            if not self.require_authenticated_session:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with TMU_CAT_REQUIRE_AUTHENTICATED_SESSION=false."
                )
            if self.allow_dev_actor_header:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with TMU_CAT_ALLOW_DEV_ACTOR_HEADER=true."
                )
            if self.default_demo_password in {
                DEFAULT_DEV_DEMO_PASSWORD,
                LEGACY_DEV_DEMO_PASSWORD,
            }:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with public default "
                    f"TMU_CAT_DEFAULT_DEMO_PASSWORD (minimum {PASSWORD_MIN_LENGTH} random characters required)."
                )
            try:
                validate_password_policy(self.default_demo_password)
            except PasswordPolicyViolationError as exc:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with weak or policy-noncompliant "
                    f"TMU_CAT_DEFAULT_DEMO_PASSWORD ({exc.safe_message})."
                ) from None
            origins = self.parsed_cors_origins()
            if not origins or "*" in origins:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with wildcard or empty TMU_CAT_CORS_ORIGINS."
                )
            if self.security_audit_hmac_secret and self._is_placeholder_or_weak_secret(
                self.security_audit_hmac_secret
            ):
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with weak or placeholder "
                    "TMU_CAT_SECURITY_AUDIT_HMAC_SECRET (minimum 32 random characters required when set)."
                )
            if self.login_rate_limit_hmac_secret and self._is_placeholder_or_weak_secret(
                self.login_rate_limit_hmac_secret
            ):
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with weak or placeholder "
                    "TMU_CAT_LOGIN_RATE_LIMIT_HMAC_SECRET (minimum 32 random characters required when set)."
                )
            if self.password_reset_hmac_secret and self._is_placeholder_or_weak_secret(
                self.password_reset_hmac_secret
            ):
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with weak or placeholder "
                    "TMU_CAT_PASSWORD_RESET_HMAC_SECRET (minimum 32 random characters required when set)."
                )
            if self._is_placeholder_or_weak_secret(self.session_secret):
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with placeholder or weak TMU_CAT_SESSION_SECRET."
                )
            if self.trust_proxy_headers and not trusted_networks:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with TMU_CAT_TRUST_PROXY_HEADERS=true "
                    "and empty TMU_CAT_TRUSTED_PROXY_CIDRS. Configure explicit proxy CIDR ranges or keep "
                    "TMU_CAT_TRUST_PROXY_HEADERS=false."
                )
            eff_reset_backend = self.effective_password_reset_delivery_backend()
            if eff_reset_backend in {"dev_safe_log", "memory_test"}:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with development/test password reset "
                    f"delivery backend '{eff_reset_backend}'. Use 'disabled' or 'smtp'."
                )
            if eff_reset_backend == "smtp":
                if not self.password_reset_smtp_host.strip() or not self.password_reset_smtp_from_address.strip():
                    raise ValueError(
                        f"Refusing to start in '{self.environment}' with TMU_CAT_PASSWORD_RESET_DELIVERY_BACKEND='smtp' "
                        "without TMU_CAT_PASSWORD_RESET_SMTP_HOST and TMU_CAT_PASSWORD_RESET_SMTP_FROM_ADDRESS."
                    )
                if not (self.password_reset_smtp_use_tls or self.password_reset_smtp_use_starttls):
                    raise ValueError(
                        f"Refusing to start in '{self.environment}' with unencrypted SMTP password reset delivery. "
                        "Enable TMU_CAT_PASSWORD_RESET_SMTP_USE_TLS or TMU_CAT_PASSWORD_RESET_SMTP_USE_STARTTLS."
                    )
                if not self.password_reset_url_template.strip().lower().startswith("https://"):
                    raise ValueError(
                        f"Refusing to start in '{self.environment}' with non-HTTPS "
                        "TMU_CAT_PASSWORD_RESET_URL_TEMPLATE."
                    )
            if self.render_sidecar_url.strip():
                if self._is_placeholder_or_weak_secret(self.render_sidecar_shared_token):
                    raise ValueError(
                        f"Refusing to start in '{self.environment}' with configured TMU_CAT_RENDER_SIDECAR_URL "
                        "and missing, placeholder, or short TMU_CAT_RENDER_SIDECAR_SHARED_TOKEN "
                        "(minimum 32 random characters required)."
                    )
            if self.ocr_worker_url.strip():
                if self._is_placeholder_or_weak_secret(self.ocr_worker_shared_token):
                    raise ValueError(
                        f"Refusing to start in '{self.environment}' with configured TMU_CAT_OCR_WORKER_URL "
                        "and missing, placeholder, or short TMU_CAT_OCR_WORKER_SHARED_TOKEN "
                        "(minimum 32 random characters required)."
                    )


    # ── Phase 16 delivery attestation key management ────────────────────────

    def delivery_attestation_keyring(self) -> DeliveryAttestationKeyring:
        """Parse and validate the Ed25519 signing keyring.

        Returns an empty keyring (``configured == False``) when no signing keys are set. Any
        *non-empty* configuration is validated strictly: malformed input raises at construction
        time rather than degrading into "package created but silently unsigned".
        """
        issuer = self.delivery_attestation_issuer.strip() or "TMU VeritasCAT Delivery Authority"
        policy = self.delivery_attestation_policy.strip().lower() or "optional"

        signing_keys: dict[str, bytes] = {}
        raw_signing = self.delivery_attestation_signing_keys.strip()
        if raw_signing:
            for item in raw_signing.split(","):
                entry = item.strip()
                if not entry or ":" not in entry:
                    raise ValueError(
                        "Invalid TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS: each entry must have "
                        "format '<key_id>:<32-byte-seed-base64-or-hex>'."
                    )
                key_id_part, seed_part = entry.split(":", 1)
                key_id = key_id_part.strip()
                if not _ATTESTATION_KEY_ID_RE.fullmatch(key_id):
                    raise ValueError(
                        f"Invalid delivery attestation key_id {key_id!r}: expected 1..64 "
                        "[A-Za-z0-9_.-] characters."
                    )
                if key_id in signing_keys:
                    raise ValueError(
                        f"Duplicate delivery attestation key_id {key_id!r} in "
                        "TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS."
                    )
                seed_text = seed_part.strip()
                if self._is_placeholder_or_weak_secret(seed_text) or "replace_with" in seed_text.lower():
                    raise ValueError(
                        f"Refusing to use a placeholder or weak secret as delivery attestation "
                        f"signing key {key_id!r}."
                    )
                if seed_text in self._forbidden_attestation_key_material():
                    raise ValueError(
                        "Refusing to reuse a session, MFA, audit, rate-limit or password-reset "
                        f"secret as delivery attestation signing key {key_id!r}."
                    )
                seed = decode_ed25519_seed(seed_text, field_name=f"signing key {key_id!r}")
                if len(set(seed)) < 8:
                    # An all-zero (or near-constant) 32-byte value is the canonical "I left the
                    # placeholder in" seed. It is structurally a valid Ed25519 seed, so only an
                    # entropy check can catch it -- and shipping it would mean every delivery is
                    # signed by a key an attacker can reproduce from public documentation.
                    raise ValueError(
                        f"Refusing to use a low-entropy delivery attestation signing key "
                        f"{key_id!r}; generate 32 random bytes (e.g. `openssl rand -base64 32`)."
                    )
                signing_keys[key_id] = seed

        public_keys: dict[str, bytes] = {}
        raw_public = self.delivery_attestation_public_keys.strip()
        if raw_public:
            for item in raw_public.split(","):
                entry = item.strip()
                if not entry or ":" not in entry:
                    raise ValueError(
                        "Invalid TMU_CAT_DELIVERY_ATTESTATION_PUBLIC_KEYS: each entry must have "
                        "format '<key_id>:<32-byte-raw-public-key-base64>'."
                    )
                key_id_part, key_part = entry.split(":", 1)
                key_id = key_id_part.strip()
                if not _ATTESTATION_KEY_ID_RE.fullmatch(key_id):
                    raise ValueError(
                        f"Invalid delivery attestation public key_id {key_id!r}."
                    )
                if key_id in public_keys:
                    raise ValueError(
                        f"Duplicate delivery attestation public key_id {key_id!r} in "
                        "TMU_CAT_DELIVERY_ATTESTATION_PUBLIC_KEYS."
                    )
                public_keys[key_id] = decode_ed25519_public_key(
                    key_part.strip(), field_name=f"public key {key_id!r}"
                )
                # A declared public key must agree with its private seed when both are present;
                # a mismatch means one of the two was rotated or mistyped, and either would make
                # every produced attestation unverifiable.
                if key_id in signing_keys:
                    derived = public_key_b64_from_seed(signing_keys[key_id])
                    if derived != key_part.strip():
                        raise ValueError(
                            f"Delivery attestation key {key_id!r} public key does not match its "
                            "configured private seed."
                        )

        active = self.delivery_attestation_active_key_id.strip()
        if signing_keys:
            if not active:
                raise ValueError(
                    "TMU_CAT_DELIVERY_ATTESTATION_ACTIVE_KEY_ID is required when "
                    "TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS is configured."
                )
            if active not in signing_keys:
                raise ValueError(
                    f"TMU_CAT_DELIVERY_ATTESTATION_ACTIVE_KEY_ID={active!r} is not present in "
                    "TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS."
                )
        elif active:
            raise ValueError(
                f"TMU_CAT_DELIVERY_ATTESTATION_ACTIVE_KEY_ID={active!r} is set but no signing key "
                "is configured in TMU_CAT_DELIVERY_ATTESTATION_SIGNING_KEYS."
            )

        if policy not in _ATTESTATION_POLICIES:
            raise ValueError(
                f"Unsupported TMU_CAT_DELIVERY_ATTESTATION_POLICY={self.delivery_attestation_policy!r}; "
                f"expected one of {', '.join(sorted(_ATTESTATION_POLICIES))}."
            )
        if policy == "required" and not signing_keys:
            raise ValueError(
                "TMU_CAT_DELIVERY_ATTESTATION_POLICY='required' needs a configured signing key; "
                "refusing to start in a state where every delivery would fail closed."
            )

        # Public registry = every private key's derived public key + explicitly retained keys.
        registry: dict[str, bytes] = {
            key_id: base64.b64decode(public_key_b64_from_seed(seed))
            for key_id, seed in signing_keys.items()
        }
        for key_id, key in public_keys.items():
            registry.setdefault(key_id, key)

        return DeliveryAttestationKeyring(
            configured=bool(signing_keys),
            active_key_id=active,
            signing_keys=signing_keys,
            public_keys=registry,
            issuer=issuer,
            policy=policy,
        )

    def validate_delivery_attestation_configuration(self) -> None:
        """Eagerly validate the attestation keyring so misconfiguration fails at startup."""
        self.delivery_attestation_keyring()

    def _forbidden_attestation_key_material(self) -> set[str]:
        """Secrets that must never double as delivery attestation signing material.

        Ed25519 seeds are 32 bytes, so an unrelated 32-byte application secret *could* be pasted
        in by mistake; reusing one would put the delivery authority's root of trust in the same
        place as session or MFA material. Comparison is on the configured text form.
        """
        values = {
            self.session_secret,
            self.security_audit_hmac_secret,
            self.mfa_hmac_secret,
            self.password_reset_hmac_secret,
            self.render_sidecar_shared_token,
            self.ocr_worker_shared_token,
            DEFAULT_DEV_SESSION_SECRET,
        }
        return {value.strip() for value in values if value and value.strip()}


def get_settings() -> Settings:
    return Settings()
