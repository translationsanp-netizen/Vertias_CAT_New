"""Sandboxed Headless LibreOffice (`soffice`) execution engine (`Assignment §3.A & §4`).

Security & isolation invariants:
- Never executes via a shell (`shell=False` argv list only; controlled `document.<ext>` filename).
- Per-job `0700` isolated scratch tree (`in/`, `out/`, `profile/`, `home/`) wiped unconditionally in `finally:`.
- Pre-populates `profile/user/registrymodifications.xcu` enforcing `MacroSecurityLevel=3` (macros disabled)
  and `UpdateLinkMode=0` (external link updates disabled).
- Isolated POSIX process group (`start_new_session=True`) + `resource.setrlimit` (`RLIMIT_CPU`,
  `RLIMIT_FSIZE`, `RLIMIT_NOFILE`, `RLIMIT_CORE=0`, optional `RLIMIT_AS`); kills the entire process
  group (`os.killpg(pgid, SIGKILL)`) on wall-clock timeout so child `soffice.bin` processes never leak.
- Sanitizes stderr/error strings so internal filesystem paths, environment variables, and stack traces
  are never exposed.
"""

from __future__ import annotations

import importlib.metadata
import os
import platform
import re
import resource
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tmu_render_sidecar.capability_matrix import get_visual_format_capability
from tmu_render_sidecar.config import SidecarSettings
from tmu_render_sidecar.font_telemetry import build_font_telemetry_report, scan_installed_fonts
from tmu_render_sidecar.rasterizer import RasterizedPdfBundle, validate_and_rasterize_pdf
from tmu_render_sidecar.security_guard import (
    SidecarSecurityError,
    validate_and_sanitize_render_input,
)

_LOCKED_DOWN_REGISTRY_XCU = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry"
           xmlns:xs="http://www.w3.org/2001/XMLSchema"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
    <prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
    <prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
    <prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Writer/Content/Update">
    <prop oor:name="Link" oor:op="fuse"><value>0</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Calc/Content/Update">
    <prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
  </item>
</oor:items>
"""

_ABS_PATH_REDACT_RE = re.compile(r"/(?:tmp|var|home|usr|opt|etc|app|proc|root)[/A-Za-z0-9._\-]+")


def sanitize_diagnostic_text(raw: str, *, max_len: int = 240) -> str:
    """Strip internal filesystem paths and collapse whitespace before exposing any diagnostic note."""
    if not raw:
        return ""
    redacted = _ABS_PATH_REDACT_RE.sub("[redacted-path]", raw)
    collapsed = " ".join(redacted.split())
    return collapsed[:max_len]


def resolve_soffice_binary(configured_bin: str) -> str | None:
    cand = (configured_bin or "soffice").strip()
    if os.path.sep in cand:
        p = Path(cand)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        return None
    found = shutil.which(cand)
    if found:
        return found
    if cand == "soffice":
        return shutil.which("libreoffice")
    return None


def probe_libreoffice_version(soffice_path: str | None) -> str | None:
    if not soffice_path:
        return None
    try:
        proc = subprocess.run(
            [soffice_path, "--headless", "--version"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
            env={
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "HOME": tempfile.gettempdir(),
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "SAL_USE_VCLPLUGIN": "svp",
            },
        )
        line = (proc.stdout or proc.stderr or "").strip().splitlines()
        if line:
            return sanitize_diagnostic_text(line[0], max_len=120)
    except Exception:
        return None
    return "LibreOffice (headless)"


def build_environment_metadata(
    settings: SidecarSettings,
    *,
    soffice_path: str | None,
    soffice_version: str | None,
) -> dict[str, Any]:
    try:
        pdfium_ver = importlib.metadata.version("pypdfium2")
    except Exception:
        pdfium_ver = "unknown"
    try:
        pypdf_ver = importlib.metadata.version("pypdf")
    except Exception:
        pypdf_ver = "unknown"

    return {
        "sidecar_service": settings.service_name,
        "sidecar_version": settings.service_version,
        "libreoffice_available": soffice_path is not None,
        "libreoffice_version": soffice_version or "unavailable",
        "pdf_rasterizer": f"pypdfium2/{pdfium_ver}",
        "pdf_inspector": f"pypdf/{pypdf_ver}",
        "python_version": platform.python_version(),
        "platform": f"{platform.system()}-{platform.machine()}",
        "running_as_non_root": os.geteuid() != 0 if hasattr(os, "geteuid") else True,
        "limits": {
            "conversion_timeout_seconds": settings.conversion_timeout_seconds,
            "cpu_time_limit_seconds": settings.cpu_time_limit_seconds,
            "max_input_bytes": settings.max_input_bytes,
            "max_pdf_bytes": settings.max_pdf_bytes,
            "max_total_output_bytes": settings.max_total_output_bytes,
            "max_pages": settings.max_pages,
            "default_dpi": settings.default_dpi,
        },
    }


def _apply_safe_rlimit(res_kind: int, desired_soft: int) -> None:
    if desired_soft <= 0:
        return
    try:
        _cur_soft, cur_hard = resource.getrlimit(res_kind)
        if cur_hard == resource.RLIM_INFINITY:
            new_soft = desired_soft
            new_hard = desired_soft
        else:
            new_soft = min(desired_soft, cur_hard)
            new_hard = cur_hard
        resource.setrlimit(res_kind, (new_soft, new_hard))
    except (ValueError, OSError):
        pass


def _make_child_preexec(settings: SidecarSettings):
    cpu_sec = max(1, int(settings.cpu_time_limit_seconds))
    fsize_bytes = max(1024 * 1024, int(settings.max_fsize_bytes))
    nofile = max(64, int(settings.max_open_files))
    vmem_bytes = max(0, int(settings.max_virtual_memory_mb)) * 1024 * 1024

    def _preexec() -> None:
        os.umask(0o077)
        try:
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except (ValueError, OSError):
            pass
        _apply_safe_rlimit(resource.RLIMIT_CPU, cpu_sec)
        _apply_safe_rlimit(resource.RLIMIT_FSIZE, fsize_bytes)
        _apply_safe_rlimit(resource.RLIMIT_NOFILE, nofile)
        if vmem_bytes > 0:
            _apply_safe_rlimit(resource.RLIMIT_AS, vmem_bytes)

    return _preexec


@dataclass(frozen=True)
class SidecarRenderJobResult:
    format: str
    support_status: str
    adapter_id: str | None
    fidelity_label: str
    duration_ms: int
    raster_bundle: RasterizedPdfBundle
    font_telemetry: dict[str, Any]
    environment: dict[str, Any]
    warnings: list[str]


def execute_sandboxed_render_job(
    *,
    raw_bytes: bytes,
    declared_format: str,
    settings: SidecarSettings,
    target_rtl: bool = False,
    requested_dpi: int | None = None,
    cached_font_catalog: dict[str, Any] | None = None,
    cached_soffice_version: str | None = None,
) -> SidecarRenderJobResult:
    """Validate, sanitize, convert via headless `soffice`, inspect fonts, rasterize pages, and clean up."""
    started = time.monotonic()
    cap = get_visual_format_capability(declared_format)
    sanitized = validate_and_sanitize_render_input(
        raw_bytes,
        declared_format,
        settings,
        target_rtl=target_rtl,
    )

    soffice_path = resolve_soffice_binary(settings.soffice_bin)
    if soffice_path is None:
        raise SidecarSecurityError(
            "RENDER_WORKER_UNAVAILABLE",
            "Headless LibreOffice (`soffice`) binary is not installed in this runtime environment.",
            http_status=503,
            retryable=True,
        )

    settings.work_root.mkdir(parents=True, exist_ok=True)
    job_dir = Path(tempfile.mkdtemp(prefix="tmu_job_", dir=str(settings.work_root)))
    os.chmod(job_dir, 0o700)

    try:
        in_dir = job_dir / "in"
        out_dir = job_dir / "out"
        profile_dir = job_dir / "profile"
        home_dir = job_dir / "home"
        tmp_dir = job_dir / "tmp"
        for sub in (in_dir, out_dir, profile_dir, home_dir, tmp_dir):
            sub.mkdir(parents=True, exist_ok=True)
            os.chmod(sub, 0o700)

        # Write locked-down LibreOffice user profile disabling macros and external link updates
        user_cfg_dir = profile_dir / "user"
        user_cfg_dir.mkdir(parents=True, exist_ok=True)
        (user_cfg_dir / "registrymodifications.xcu").write_text(
            _LOCKED_DOWN_REGISTRY_XCU,
            encoding="utf-8",
        )

        # Fixed controlled input name — never interpolate user-supplied filenames!
        in_file = in_dir / f"document{sanitized.canonical_extension}"
        in_file.write_bytes(sanitized.sanitized_bytes)
        os.chmod(in_file, 0o400)

        profile_uri = profile_dir.resolve().as_uri()
        cmd = [
            soffice_path,
            "--headless",
            "--invisible",
            "--nocrashreport",
            "--nodefault",
            "--nofirststartwizard",
            "--nolockcheck",
            "--norestore",
            f"-env:UserInstallation={profile_uri}",
            "--convert-to",
            sanitized.pdf_export_filter,
            "--outdir",
            str(out_dir),
            str(in_file),
        ]

        clean_env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(home_dir),
            "TMPDIR": str(tmp_dir),
            "TEMP": str(tmp_dir),
            "TMP": str(tmp_dir),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "SAL_USE_VCLPLUGIN": "svp",
            "MALLOC_ARENA_MAX": "2",
            # Belt-and-suspenders proxy blackhole alongside container `--network internal`
            "http_proxy": "http://127.0.0.1:9",
            "https_proxy": "http://127.0.0.1:9",
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ftp_proxy": "http://127.0.0.1:9",
            "no_proxy": "",
            "NO_PROXY": "",
        }
        # Preserve custom fontconfig path if configured on the container
        if os.environ.get("FONTCONFIG_FILE"):
            clean_env["FONTCONFIG_FILE"] = os.environ["FONTCONFIG_FILE"]
        if os.environ.get("FONTCONFIG_PATH"):
            clean_env["FONTCONFIG_PATH"] = os.environ["FONTCONFIG_PATH"]

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(out_dir),
            env=clean_env,
            shell=False,
            start_new_session=True,
            preexec_fn=_make_child_preexec(settings),
        )

        try:
            stdout_b, stderr_b = proc.communicate(timeout=float(settings.conversion_timeout_seconds))
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=5)
            raise SidecarSecurityError(
                "RENDER_TIMEOUT_EXCEEDED",
                f"Document visual rendering exceeded the {settings.conversion_timeout_seconds:.1f}s execution timeout and was terminated.",
                http_status=504,
                retryable=True,
            ) from exc

        if proc.returncode != 0:
            diag_reason = sanitize_diagnostic_text(
                (stderr_b or stdout_b or b"").decode("utf-8", errors="ignore")
            )
            is_signal_kill = proc.returncode < 0
            raise SidecarSecurityError(
                "RENDER_RESOURCE_LIMIT_OR_CRASH" if is_signal_kill else "RENDER_CONVERSION_FAILED",
                (
                    "Rendering process terminated due to CPU/memory resource limit enforcement."
                    if is_signal_kill
                    else "LibreOffice headless conversion failed to produce a PDF for this document."
                ),
                http_status=422 if not is_signal_kill else 503,
                retryable=is_signal_kill,
                diagnostics={
                    "exit_code": int(proc.returncode),
                    "converter_note": diag_reason,
                },
            )

        out_pdf = out_dir / "document.pdf"
        if not out_pdf.is_file():
            # Check if soffice emitted any `.pdf` in out_dir
            candidates = sorted(out_dir.glob("*.pdf"))
            if not candidates:
                diag_reason = sanitize_diagnostic_text(
                    (stderr_b or stdout_b or b"").decode("utf-8", errors="ignore")
                )
                raise SidecarSecurityError(
                    "RENDER_CONVERSION_FAILED",
                    "LibreOffice exited without generating a PDF output file.",
                    http_status=422,
                    retryable=False,
                    diagnostics={"converter_note": diag_reason},
                )
            out_pdf = candidates[0]

        if out_pdf.stat().st_size > settings.max_pdf_bytes:
            raise SidecarSecurityError(
                "RENDER_OUTPUT_LIMIT_EXCEEDED",
                f"Generated PDF exceeds maximum allowed size ({settings.max_pdf_bytes} bytes).",
                http_status=413,
            )

        pdf_bytes = out_pdf.read_bytes()
        raster_bundle = validate_and_rasterize_pdf(
            pdf_bytes,
            settings,
            requested_dpi=requested_dpi,
        )

        font_catalog = cached_font_catalog or scan_installed_fonts(settings.parsed_font_dirs())
        soffice_ver = cached_soffice_version or probe_libreoffice_version(soffice_path)
        font_telemetry = build_font_telemetry_report(
            raw_input_bytes=raw_bytes,
            fmt=cap.format,
            pdf_bytes=pdf_bytes,
            font_catalog=font_catalog,
            target_rtl=target_rtl,
        )
        env_meta = build_environment_metadata(
            settings,
            soffice_path=soffice_path,
            soffice_version=soffice_ver,
        )

        combined_warnings = list(sanitized.warnings) + list(font_telemetry.get("warnings") or [])
        duration_ms = max(1, int((time.monotonic() - started) * 1000))

        return SidecarRenderJobResult(
            format=cap.format,
            support_status=cap.support_status,
            adapter_id=cap.adapter_id,
            fidelity_label=cap.fidelity_label,
            duration_ms=duration_ms,
            raster_bundle=raster_bundle,
            font_telemetry=font_telemetry,
            environment=env_meta,
            warnings=combined_warnings,
        )
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
