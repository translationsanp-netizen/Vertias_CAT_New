"""Application configuration with configurable security, storage, and operational limits."""

from __future__ import annotations

import ipaddress
import os
import tempfile
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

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
DEFAULT_DEV_DEMO_PASSWORD = "TmuCat!2026"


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

    # Authentication & security mode (Directive Area N & P0-B WP-1)
    session_secret: str = DEFAULT_DEV_SESSION_SECRET
    session_ttl_hours: int = 24 * 7
    session_idle_timeout_seconds: int = 12 * 3600  # 12 hours server-enforced idle expiry
    session_activity_touch_interval_seconds: int = 300  # 5-minute write throttle for last_active_at
    security_audit_hmac_secret: str = ""  # Optional dedicated root key; otherwise domain-derived from session_secret
    trust_proxy_headers: bool = False  # Only trust X-Forwarded-For / CF-Connecting-IP when behind verified proxy
    trusted_proxy_cidrs: str = ""  # Optional comma-separated proxy CIDRs allowed to supply forwarded client IPs
    require_authenticated_session: bool = False
    allow_dev_actor_header: bool = True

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

    def validate_deployment_security(self) -> None:
        """Fail fast if staging/production boots with insecure dev defaults or invalid proxy/R2 config."""
        if self.session_ttl_hours < 1:
            raise ValueError("TMU_CAT_SESSION_TTL_HOURS must be at least 1 hour.")
        if self.session_idle_timeout_seconds < 1:
            raise ValueError("TMU_CAT_SESSION_IDLE_TIMEOUT_SECONDS must be positive.")
        if self.session_activity_touch_interval_seconds < 1:
            raise ValueError("TMU_CAT_SESSION_ACTIVITY_TOUCH_INTERVAL_SECONDS must be positive.")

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
        if self.is_hardened_environment():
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
            if (
                self.default_demo_password == DEFAULT_DEV_DEMO_PASSWORD
                or len(self.default_demo_password.strip()) < 12
            ):
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with public default or short "
                    "TMU_CAT_DEFAULT_DEMO_PASSWORD (minimum 12 random characters required)."
                )
            origins = self.parsed_cors_origins()
            if not origins or "*" in origins:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with wildcard or empty TMU_CAT_CORS_ORIGINS."
                )
            if self.security_audit_hmac_secret and len(self.security_audit_hmac_secret.strip()) < 32:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with short "
                    "TMU_CAT_SECURITY_AUDIT_HMAC_SECRET (minimum 32 random characters required when set)."
                )
            if self.trust_proxy_headers and not trusted_networks:
                raise ValueError(
                    f"Refusing to start in '{self.environment}' with TMU_CAT_TRUST_PROXY_HEADERS=true "
                    "and empty TMU_CAT_TRUSTED_PROXY_CIDRS. Configure explicit proxy CIDR ranges or keep "
                    "TMU_CAT_TRUST_PROXY_HEADERS=false."
                )


def get_settings() -> Settings:
    return Settings()
