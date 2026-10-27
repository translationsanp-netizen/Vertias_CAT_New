"""Application configuration with configurable security and operational limits."""

from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNTIME_DIR = REPO_ROOT / "data" / "runtime"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TMU_CAT_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "TMU CAT Platform"
    app_version: str = "1.0.0"
    environment: str = "standalone"

    # Persistence & artifact storage (isolated from any legacy VeritasCAT system)
    database_url: str = f"sqlite:///{(DEFAULT_RUNTIME_DIR / 'tmu_cat.db').as_posix()}"
    storage_root: Path = DEFAULT_RUNTIME_DIR / "artifacts"

    # Configurable archive & parser security limits (Report §24.1, Directive §11)
    max_upload_bytes: int = 25 * 1024 * 1024  # 25 MiB upload cap (configurable)
    max_zip_entries: int = 2_500
    max_uncompressed_bytes: int = 100 * 1024 * 1024  # 100 MiB total expanded cap
    max_compression_ratio: float = 100.0  # Reject >100:1 compression ratio bombs
    max_single_xml_bytes: int = 25 * 1024 * 1024  # 25 MiB single XML part cap
    max_xml_depth: int = 256

    # Concurrency & soft lease settings (Report §20.2)
    segment_lease_seconds: int = 120

    # Default standalone tenant/user bootstrap
    default_org_id: str = "00000000-0000-4000-8000-000000000001"
    default_org_slug: str = "tmu-standalone"
    default_org_name: str = "Translation Management Unit (Standalone)"
    default_translator_id: str = "00000000-0000-4000-8000-000000000011"
    default_reviewer_id: str = "00000000-0000-4000-8000-000000000012"


def get_settings() -> Settings:
    return Settings()
