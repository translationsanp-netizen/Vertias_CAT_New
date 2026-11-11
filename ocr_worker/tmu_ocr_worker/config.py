"""Configuration and resource bounds for the isolated TMU OCR Worker."""

from __future__ import annotations

import tempfile
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class OcrWorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TMU_OCR_",
        extra="ignore",
    )

    shared_token: str = ""
    require_auth: bool = True

    tesseract_bin: str = "tesseract"
    tessdata_dir: str = ""  # Optional explicit TESSDATA_PREFIX override
    allowed_langs: str = "eng,fas,pus,ara"

    work_root: Path = Field(
        default_factory=lambda: Path(tempfile.gettempdir()) / "tmu_ocr_jobs"
    )
    max_input_bytes: int = 25 * 1024 * 1024  # 25 MiB PDF ceiling
    max_pages_per_request: int = 25
    default_dpi: int = 200
    min_dpi: int = 72
    max_dpi: int = 300
    max_page_dimension_px: int = 3_000
    max_page_pixels: int = 9_000_000
    per_page_timeout_seconds: float = 25.0
    max_cpu_seconds_per_page: int = 25

    def configured_allowed_langs(self) -> tuple[str, ...]:
        items = [tok.strip().lower() for tok in self.allowed_langs.split(",") if tok.strip()]
        return tuple(dict.fromkeys(items))
