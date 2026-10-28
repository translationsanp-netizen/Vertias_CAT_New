"""Application configuration with configurable security and operational limits."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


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
        # Support Vercel Marketplace Postgres integrations (Neon, Supabase, Vercel Postgres)
        # automatically when TMU_CAT_DATABASE_URL is not explicitly set.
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
    storage_root: Path = Field(default_factory=_default_storage_root)
    persist_artifacts_in_db: bool = Field(default_factory=is_serverless_environment)

    # Configurable archive & parser security limits (Report §24.1, Directive §11)
    max_upload_bytes: int = 25 * 1024 * 1024  # 25 MiB upload cap (configurable)
    max_zip_entries: int = 2_500
    max_uncompressed_bytes: int = 100 * 1024 * 1024  # 100 MiB total expanded cap
    max_compression_ratio: float = 100.0  # Reject >100:1 compression ratio bombs
    max_single_xml_bytes: int = 25 * 1024 * 1024  # 25 MiB single XML part cap
    max_xml_depth: int = 256

    # Concurrency & soft lease settings (Report §20.2)
    segment_lease_seconds: int = 120

    # Authentication & security mode (Directive Area N)
    session_secret: str = "tmu-cat-standalone-dev-hmac-secret-change-in-prod"
    session_ttl_hours: int = 24 * 7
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
    default_demo_password: str = "TmuCat!2026"


def get_settings() -> Settings:
    return Settings()
