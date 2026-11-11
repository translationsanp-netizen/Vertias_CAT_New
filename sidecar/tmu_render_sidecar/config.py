"""Configuration and resource-limit settings for the isolated LibreOffice sidecar."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class SidecarSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TMU_RENDER_",
        env_file=".env",
        extra="ignore",
    )

    service_name: str = "TMU LibreOffice Visual Rendering Sidecar"
    service_version: str = "1.0.0"

    # Authentication between CAT Backend and Sidecar
    require_auth: bool = True
    shared_token: str = ""

    # Headless LibreOffice binary discovery
    soffice_bin: str = "soffice"

    # Isolated per-job scratch root (never shared across concurrent/sequential jobs)
    work_root: Path = Path("/tmp/tmu_render_jobs")

    # Font directories inspected for font-availability telemetry
    font_dirs: str = "/usr/share/fonts,/usr/local/share/fonts"

    # Strict execution, CPU, memory, process, and byte caps (Mandatory §4)
    conversion_timeout_seconds: float = 45.0
    cpu_time_limit_seconds: int = 40
    max_virtual_memory_mb: int = 8192  # 64-bit soffice VIRT ceiling; set 0 when container cgroups enforce RSS RAM
    max_fsize_bytes: int = 64 * 1024 * 1024  # 64 MiB single file write cap inside job dir
    max_open_files: int = 512
    max_child_processes: int = 64
    max_concurrent_renders: int = 1  # Serialized by default to bound peak LibreOffice RSS

    # Input & archive safety limits
    max_input_bytes: int = 25 * 1024 * 1024  # 25 MiB
    max_zip_entries: int = 2500
    max_uncompressed_bytes: int = 100 * 1024 * 1024  # 100 MiB
    max_compression_ratio: float = 100.0
    max_single_xml_bytes: int = 25 * 1024 * 1024
    max_xml_depth: int = 256

    # Output PDF & rasterized PNG caps
    max_pdf_bytes: int = 50 * 1024 * 1024  # 50 MiB
    max_total_output_bytes: int = 100 * 1024 * 1024  # 100 MiB combined PDF + PNGs
    max_pages: int = 50
    default_dpi: int = 144
    min_dpi: int = 72
    max_dpi: int = 200
    max_page_dimension_px: int = 2400

    def parsed_font_dirs(self) -> list[Path]:
        out: list[Path] = []
        for raw in self.font_dirs.split(","):
            cleaned = raw.strip()
            if cleaned:
                out.append(Path(cleaned))
        return out
