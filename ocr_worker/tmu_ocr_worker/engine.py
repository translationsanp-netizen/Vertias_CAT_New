"""Extensible OCR Engine Adapter interface and bounded Tesseract 5 CLI implementation.

Enforces strict Phase 4 invariants:
1. Never claims a language pack (`eng`, `fas`, `pus`, `ara`) is supported unless
   BOTH `tesseract --list-langs` reports it AND `<lang>.traineddata` exists on disk.
2. Never silently substitutes another language model when a requested traineddata
   pack is missing (fails closed with `OCR_LANGUAGE_PACK_MISSING`).
3. Preserves logical Unicode reading order for RTL scripts (`fas`, `pus`, `ara`)
   without ever manually reversing strings.
4. Maps word and line pixel bounding boxes back to upright PDF top-left points
   `[x0, top, x1, bottom]` alongside honest confidence scores (`0..100`).
"""

from __future__ import annotations

import csv
import io
import os
import re
import resource
import shutil
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import pypdf
import pypdfium2 as pdfium
from PIL import Image, ImageOps

from tmu_ocr_worker.config import OcrWorkerSettings

PDF_MAGIC = b"%PDF-"
_LANG_CODE_RE = re.compile(r"^[a-z]{3}(?:_[a-z0-9]+)?$")

LANGUAGE_PACK_CATALOG: dict[str, dict[str, Any]] = {
    "eng": {
        "lang_pack": "eng",
        "label": "English",
        "script": "Latin",
        "rtl": False,
        "bcp47_locales": ["en", "en-US", "en-GB"],
        "notes": "Standard Tesseract LSTM English traineddata (`eng.traineddata`).",
    },
    "fas": {
        "lang_pack": "fas",
        "label": "Persian / Dari",
        "script": "Arabic-Persian",
        "rtl": True,
        "bcp47_locales": ["fa", "fa-AF", "fa-IR", "prs"],
        "notes": (
            "ISO 639-3 Persian traineddata (`fas.traineddata`) used for Dari (`fa-AF`) and Persian (`fa-IR`). "
            "Upstream Tesseract does not ship a separate `prs.traineddata`; verify Afghan Dari proper nouns "
            "and Yeh/Kaf forms during human CAT review."
        ),
    },
    "pus": {
        "lang_pack": "pus",
        "label": "Pashto",
        "script": "Pashto-Arabic",
        "rtl": True,
        "bcp47_locales": ["ps", "ps-AF"],
        "notes": (
            "ISO 639-3 Pashto traineddata (`pus.traineddata`) supporting Pashto-specific letters "
            "(ښ, ځ, څ, ډ, ړ, ڼ, ۀ, ۍ). Requires human review on low-contrast scans."
        ),
    },
    "ara": {
        "lang_pack": "ara",
        "label": "Arabic",
        "script": "Arabic",
        "rtl": True,
        "bcp47_locales": ["ar", "ar-SA", "ar-AE", "ar-EG"],
        "notes": "Standard Tesseract LSTM Arabic traineddata (`ara.traineddata`).",
    },
}

LOCALE_TO_TESSERACT_LANG: dict[str, str] = {
    "en": "eng",
    "eng": "eng",
    "fa": "fas",
    "fa-af": "fas",
    "fa-ir": "fas",
    "prs": "fas",
    "fas": "fas",
    "ps": "pus",
    "ps-af": "pus",
    "pus": "pus",
    "ar": "ara",
    "ar-sa": "ara",
    "ar-ae": "ara",
    "ar-eg": "ara",
    "ara": "ara",
}

_COMMON_TESSDATA_DIRS: tuple[Path, ...] = (
    Path("/usr/share/tesseract-ocr/5/tessdata"),
    Path("/usr/share/tesseract-ocr/4.00/tessdata"),
    Path("/usr/local/share/tessdata"),
    Path("/usr/share/tessdata"),
)


class OcrWorkerError(Exception):
    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        http_status: int = 422,
        retryable: bool = False,
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.http_status = http_status
        self.retryable = retryable
        self.diagnostics = diagnostics or {}

    def to_payload(self) -> dict[str, Any]:
        return {
            "error_code": self.error_code,
            "message": self.message,
            "retryable": self.retryable,
            "diagnostics": self.diagnostics,
        }


@dataclass(frozen=True)
class OcrCapabilities:
    available: bool
    engine_name: str
    engine_version: str | None
    tessdata_dir: str | None
    installed_lang_packs: tuple[str, ...]
    language_details: list[dict[str, Any]]
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["installed_lang_packs"] = list(self.installed_lang_packs)
        return d


@dataclass(frozen=True)
class OcrWordBox:
    text: str
    bbox_pt: tuple[float, float, float, float]
    confidence: float
    word_index: int


@dataclass(frozen=True)
class OcrLineBox:
    text: str
    bbox_pt: tuple[float, float, float, float]
    confidence_mean: float
    confidence_min: float
    words: list[OcrWordBox]


@dataclass(frozen=True)
class OcrBlockBox:
    block_index: int
    raw_text: str
    normalized_text: str
    bbox_pt: tuple[float, float, float, float]
    confidence_mean: float
    confidence_min: float
    lines: list[OcrLineBox]


@dataclass(frozen=True)
class OcrPageResult:
    page_number: int
    width_pt: float
    height_pt: float
    dpi: int
    lang_packs_used: tuple[str, ...]
    locale_mapping_note: str | None
    engine_name: str
    engine_version: str
    duration_ms: int
    confidence_mean: float | None
    confidence_min: float | None
    char_count: int
    word_count: int
    blocks: list[OcrBlockBox]

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "width_pt": self.width_pt,
            "height_pt": self.height_pt,
            "dpi": self.dpi,
            "lang_packs_used": list(self.lang_packs_used),
            "locale_mapping_note": self.locale_mapping_note,
            "engine_name": self.engine_name,
            "engine_version": self.engine_version,
            "duration_ms": self.duration_ms,
            "confidence_mean": self.confidence_mean,
            "confidence_min": self.confidence_min,
            "char_count": self.char_count,
            "word_count": self.word_count,
            "blocks": [
                {
                    "block_index": b.block_index,
                    "raw_text": b.raw_text,
                    "normalized_text": b.normalized_text,
                    "bbox": list(b.bbox_pt),
                    "confidence_mean": b.confidence_mean,
                    "confidence_min": b.confidence_min,
                    "lines": [
                        {
                            "text": ln.text,
                            "bbox": list(ln.bbox_pt),
                            "confidence_mean": ln.confidence_mean,
                            "confidence_min": ln.confidence_min,
                            "words": [
                                {
                                    "text": w.text,
                                    "bbox": list(w.bbox_pt),
                                    "confidence": w.confidence,
                                    "word_index": w.word_index,
                                }
                                for w in ln.words
                            ],
                        }
                        for ln in b.lines
                    ],
                }
                for b in self.blocks
            ],
        }


class OcrEngineAdapter(Protocol):
    """Extensible engine boundary allowing future OCR adapters without coupling CAT services."""

    def discover_capabilities(self) -> OcrCapabilities: ...

    def extract_pdf_pages(
        self,
        pdf_bytes: bytes,
        *,
        page_numbers: list[int],
        source_locale: str,
        explicit_lang_packs: list[str] | None = None,
        dpi: int | None = None,
    ) -> list[OcrPageResult]: ...


def map_locale_to_tesseract_lang(locale_or_pack: str) -> tuple[str, str | None]:
    """Map a BCP-47 locale or ISO 639-3 code to a canonical Tesseract pack without guessing."""
    cleaned = (locale_or_pack or "").strip().lower().replace("_", "-")
    if not cleaned:
        raise OcrWorkerError(
            "OCR_LANGUAGE_PACK_MISSING",
            "No source locale or OCR language pack was specified.",
            http_status=422,
        )
    if cleaned in LOCALE_TO_TESSERACT_LANG:
        pack = LOCALE_TO_TESSERACT_LANG[cleaned]
        note = LANGUAGE_PACK_CATALOG.get(pack, {}).get("notes") if pack == "fas" else None
        return pack, note

    primary = cleaned.split("-", 1)[0]
    if primary in LOCALE_TO_TESSERACT_LANG:
        pack = LOCALE_TO_TESSERACT_LANG[primary]
        note = LANGUAGE_PACK_CATALOG.get(pack, {}).get("notes") if pack == "fas" else None
        return pack, note

    if _LANG_CODE_RE.fullmatch(cleaned):
        return cleaned, None

    raise OcrWorkerError(
        "OCR_LANGUAGE_PACK_MISSING",
        f"Source locale '{locale_or_pack}' has no configured Tesseract traineddata mapping.",
        http_status=422,
        diagnostics={"requested_locale": locale_or_pack},
    )


def normalize_ocr_unicode_text(raw: str) -> str:
    """Normalize ligatures/presentation forms while preserving logical RTL character order."""
    if not raw:
        return ""
    out_chars: list[str] = []
    for ch in raw:
        cp = ord(ch)
        if (0xFB50 <= cp <= 0xFDFF) or (0xFE70 <= cp <= 0xFEFF):
            out_chars.append(unicodedata.normalize("NFKC", ch))
        else:
            out_chars.append(ch)
    joined = "".join(out_chars)
    joined = re.sub(r"[ \t]+", " ", joined)
    return unicodedata.normalize("NFC", joined).strip()


class TesseractCliEngineAdapter:
    """Subprocess-isolated, resource-bounded Tesseract CLI OCR adapter."""

    def __init__(self, settings: OcrWorkerSettings) -> None:
        self.settings = settings

    def _resolve_tessdata_dir(self) -> Path | None:
        if self.settings.tessdata_dir.strip():
            cand = Path(self.settings.tessdata_dir.strip())
            return cand if cand.is_dir() else None
        env_prefix = os.getenv("TESSDATA_PREFIX", "").strip()
        if env_prefix:
            cand = Path(env_prefix)
            if (cand / "tessdata").is_dir():
                return cand / "tessdata"
            if cand.is_dir():
                return cand
        for d in _COMMON_TESSDATA_DIRS:
            if d.is_dir():
                return d
        return None

    def _subprocess_env(self, tessdata_dir: Path | None) -> dict[str, str]:
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "OMP_THREAD_LIMIT": "1",
            "MALLOC_ARENA_MAX": "2",
        }
        # Allow custom binary directory on PATH when tesseract_bin is an explicit path
        bin_parent = str(Path(self.settings.tesseract_bin).parent)
        if bin_parent and bin_parent not in {".", ""}:
            env["PATH"] = f"{bin_parent}:{env['PATH']}"
        if tessdata_dir is not None:
            env["TESSDATA_PREFIX"] = str(tessdata_dir)
        return env

    def discover_capabilities(self) -> OcrCapabilities:
        bin_path = shutil.which(self.settings.tesseract_bin)
        if not bin_path and Path(self.settings.tesseract_bin).is_file():
            bin_path = str(Path(self.settings.tesseract_bin).resolve())
        if not bin_path:
            return OcrCapabilities(
                available=False,
                engine_name="tesseract",
                engine_version=None,
                tessdata_dir=None,
                installed_lang_packs=(),
                language_details=self._build_language_details(set()),
                reason="Tesseract binary is not installed in this runtime.",
            )

        tessdata_dir = self._resolve_tessdata_dir()
        env = self._subprocess_env(tessdata_dir)
        try:
            ver_proc = subprocess.run(
                [bin_path, "--version"],
                capture_output=True,
                text=True,
                timeout=5.0,
                env=env,
                check=False,
            )
            ver_output = (ver_proc.stdout or ver_proc.stderr or "").splitlines()
            first_line = ver_output[0].strip() if ver_output else "tesseract"
            engine_version = first_line.replace("tesseract", "").strip() or "unknown"

            langs_proc = subprocess.run(
                [bin_path, "--list-langs"],
                capture_output=True,
                text=True,
                timeout=5.0,
                env=env,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return OcrCapabilities(
                available=False,
                engine_name="tesseract",
                engine_version=None,
                tessdata_dir=str(tessdata_dir) if tessdata_dir else None,
                installed_lang_packs=(),
                language_details=self._build_language_details(set()),
                reason=f"Tesseract probe failed: {str(exc)[:120]}",
            )

        listed_langs: set[str] = set()
        raw_langs_out = (langs_proc.stdout or "") + "\n" + (langs_proc.stderr or "")
        for line in raw_langs_out.splitlines():
            tok = line.strip().lower()
            if not tok or tok.startswith("list of available languages") or tok == "osd":
                continue
            if _LANG_CODE_RE.fullmatch(tok):
                listed_langs.add(tok)

        # Verify actual .traineddata presence on disk whenever tessdata_dir is known
        verified_langs: set[str] = set()
        allowed = set(self.settings.configured_allowed_langs())
        for code in sorted(listed_langs):
            if allowed and code not in allowed:
                continue
            if tessdata_dir is not None:
                td_file = tessdata_dir / f"{code}.traineddata"
                if not td_file.is_file() or td_file.stat().st_size <= 0:
                    continue
            verified_langs.add(code)

        installed_tuple = tuple(sorted(verified_langs))
        return OcrCapabilities(
            available=True,
            engine_name="tesseract",
            engine_version=engine_version,
            tessdata_dir=str(tessdata_dir) if tessdata_dir else None,
            installed_lang_packs=installed_tuple,
            language_details=self._build_language_details(verified_langs, tessdata_dir=tessdata_dir),
            reason=None if installed_tuple else "Tesseract binary found, but 0 allowed .traineddata language packs are installed.",
        )

    def _build_language_details(
        self,
        verified_langs: set[str],
        *,
        tessdata_dir: Path | None = None,
    ) -> list[dict[str, Any]]:
        details: list[dict[str, Any]] = []
        for code in ("eng", "fas", "pus", "ara"):
            meta = dict(LANGUAGE_PACK_CATALOG[code])
            meta["code"] = code
            meta["installed"] = code in verified_langs
            td_bytes: int | None = None
            if tessdata_dir is not None:
                td_file = tessdata_dir / f"{code}.traineddata"
                if td_file.is_file():
                    td_bytes = td_file.stat().st_size
            meta["traineddata_bytes"] = td_bytes
            details.append(meta)
        return details

    def resolve_verified_lang_packs(
        self,
        *,
        source_locale: str,
        explicit_lang_packs: list[str] | None,
        capabilities: OcrCapabilities,
    ) -> tuple[tuple[str, ...], str | None]:
        if not capabilities.available:
            raise OcrWorkerError(
                "OCR_WORKER_UNAVAILABLE",
                capabilities.reason or "Tesseract OCR engine is not available.",
                http_status=503,
                retryable=True,
            )

        installed = set(capabilities.installed_lang_packs)
        requested_tokens = (
            [t for t in explicit_lang_packs if t and t.strip()]
            if explicit_lang_packs
            else [source_locale]
        )

        resolved: list[str] = []
        mapping_notes: list[str] = []
        for tok in requested_tokens:
            for part in tok.split("+"):
                pack, note = map_locale_to_tesseract_lang(part)
                if pack not in resolved:
                    resolved.append(pack)
                if note and note not in mapping_notes:
                    mapping_notes.append(note)

        missing = [p for p in resolved if p not in installed]
        if missing:
            raise OcrWorkerError(
                "OCR_LANGUAGE_PACK_MISSING",
                (
                    f"Required Tesseract traineddata language pack(s) {missing} for source locale "
                    f"'{source_locale}' are not installed in the OCR worker "
                    f"(installed: {sorted(installed) or 'none'}). Refusing to substitute another language model."
                ),
                http_status=422,
                retryable=False,
                diagnostics={
                    "requested_locale": source_locale,
                    "required_lang_packs": resolved,
                    "missing_lang_packs": missing,
                    "installed_lang_packs": sorted(installed),
                },
            )
        return tuple(resolved), (" ".join(mapping_notes) if mapping_notes else None)

    def extract_pdf_pages(
        self,
        pdf_bytes: bytes,
        *,
        page_numbers: list[int],
        source_locale: str,
        explicit_lang_packs: list[str] | None = None,
        dpi: int | None = None,
    ) -> list[OcrPageResult]:
        if not pdf_bytes or not pdf_bytes.startswith(PDF_MAGIC):
            raise OcrWorkerError(
                "PDF_MALFORMED",
                "OCR worker input does not begin with a valid '%PDF-' signature.",
                http_status=400,
            )
        if len(pdf_bytes) > self.settings.max_input_bytes:
            raise OcrWorkerError(
                "UPLOAD_TOO_LARGE",
                f"PDF payload ({len(pdf_bytes)} bytes) exceeds max_input_bytes ({self.settings.max_input_bytes}).",
                http_status=413,
            )

        caps = self.discover_capabilities()
        lang_packs, locale_note = self.resolve_verified_lang_packs(
            source_locale=source_locale,
            explicit_lang_packs=explicit_lang_packs,
            capabilities=caps,
        )

        try:
            reader = pypdf.PdfReader(io.BytesIO(pdf_bytes), strict=False)
            if reader.is_encrypted:
                raise OcrWorkerError(
                    "PDF_ENCRYPTED_UNSUPPORTED",
                    "Encrypted PDFs cannot be processed by the OCR worker.",
                    http_status=422,
                )
            total_pages = len(reader.pages)
        except OcrWorkerError:
            raise
        except Exception as exc:
            raise OcrWorkerError(
                "PDF_MALFORMED",
                f"Unreadable PDF structure in OCR worker: {str(exc)[:140]}",
                http_status=400,
            ) from exc

        unique_pages = sorted({int(p) for p in page_numbers if 1 <= int(p) <= total_pages})
        if not unique_pages:
            raise OcrWorkerError(
                "OCR_EXTRACTION_FAILED",
                "No valid 1-based page numbers were requested for OCR.",
                http_status=400,
                diagnostics={"total_pages": total_pages, "requested_pages": page_numbers},
            )
        if len(unique_pages) > self.settings.max_pages_per_request:
            raise OcrWorkerError(
                "PDF_PAGE_LIMIT_EXCEEDED",
                (
                    f"Requested {len(unique_pages)} OCR pages in one batch, exceeding "
                    f"max_pages_per_request ({self.settings.max_pages_per_request})."
                ),
                http_status=422,
            )

        eff_dpi = max(
            self.settings.min_dpi,
            min(self.settings.max_dpi, int(dpi or self.settings.default_dpi)),
        )
        base_scale = eff_dpi / 72.0

        self.settings.work_root.mkdir(parents=True, exist_ok=True)
        tessdata_dir = self._resolve_tessdata_dir()
        env = self._subprocess_env(tessdata_dir)
        bin_path = shutil.which(self.settings.tesseract_bin) or self.settings.tesseract_bin
        lang_arg = "+".join(lang_packs)

        results: list[OcrPageResult] = []
        pdf_doc = pdfium.PdfDocument(pdf_bytes)
        try:
            for page_no in unique_pages:
                t0 = time.monotonic()
                page = pdf_doc[page_no - 1]
                try:
                    w_pt, h_pt = page.get_size()
                    scale = base_scale
                    max_dim = max(w_pt * scale, h_pt * scale)
                    if max_dim > self.settings.max_page_dimension_px and max_dim > 0:
                        scale = scale * (self.settings.max_page_dimension_px / max_dim)
                    est_pixels = (w_pt * scale) * (h_pt * scale)
                    if est_pixels > self.settings.max_page_pixels and est_pixels > 0:
                        scale = scale * ((self.settings.max_page_pixels / est_pixels) ** 0.5)

                    bitmap = page.render(scale=scale)
                    pil_img = bitmap.to_pil()
                    # Convert to high-contrast grayscale for cleaner OCR without altering geometry
                    gray_img = ImageOps.grayscale(pil_img)
                    actual_w_px, actual_h_px = gray_img.size
                    scale_x = actual_w_px / float(w_pt) if w_pt > 0 else scale
                    scale_y = actual_h_px / float(h_pt) if h_pt > 0 else scale

                    with tempfile.TemporaryDirectory(dir=self.settings.work_root, prefix=f"p{page_no}_") as job_dir:
                        img_path = Path(job_dir) / "page.png"
                        gray_img.save(img_path, format="PNG", optimize=False)
                        tsv_text = self._run_tesseract_tsv(
                            bin_path=bin_path,
                            img_path=img_path,
                            lang_arg=lang_arg,
                            env=env,
                        )
                finally:
                    page.close()

                blocks, conf_mean, conf_min, char_cnt, word_cnt = _parse_tesseract_tsv_to_blocks(
                    tsv_text,
                    scale_x=scale_x,
                    scale_y=scale_y,
                    width_pt=float(w_pt),
                    height_pt=float(h_pt),
                )
                elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
                results.append(
                    OcrPageResult(
                        page_number=page_no,
                        width_pt=round(float(w_pt), 2),
                        height_pt=round(float(h_pt), 2),
                        dpi=eff_dpi,
                        lang_packs_used=lang_packs,
                        locale_mapping_note=locale_note,
                        engine_name="tesseract",
                        engine_version=caps.engine_version or "unknown",
                        duration_ms=elapsed_ms,
                        confidence_mean=conf_mean,
                        confidence_min=conf_min,
                        char_count=char_cnt,
                        word_count=word_cnt,
                        blocks=blocks,
                    )
                )
        finally:
            pdf_doc.close()

        return results

    def _run_tesseract_tsv(
        self,
        *,
        bin_path: str,
        img_path: Path,
        lang_arg: str,
        env: dict[str, str],
    ) -> str:
        cpu_limit = max(5, int(self.settings.max_cpu_seconds_per_page))

        def _preexec_limits() -> None:
            try:
                resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit + 2))
            except (ValueError, OSError):
                pass

        cmd = [
            bin_path,
            str(img_path),
            "stdout",
            "-l",
            lang_arg,
            "--psm",
            "3",
            "-c",
            "preserve_interword_spaces=1",
            "tsv",
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.settings.per_page_timeout_seconds,
                env=env,
                cwd=str(img_path.parent),
                start_new_session=True,
                preexec_fn=_preexec_limits if os.name == "posix" else None,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise OcrWorkerError(
                "OCR_EXTRACTION_FAILED",
                f"Tesseract OCR timed out after {self.settings.per_page_timeout_seconds}s.",
                http_status=504,
                retryable=True,
            ) from exc
        except OSError as exc:
            raise OcrWorkerError(
                "OCR_WORKER_UNAVAILABLE",
                f"Failed to execute Tesseract binary: {str(exc)[:120]}",
                http_status=503,
                retryable=True,
            ) from exc

        if proc.returncode != 0:
            stderr_clean = re.sub(r"/[/A-Za-z0-9._\-]+", "<path>", (proc.stderr or "").strip())[:200]
            raise OcrWorkerError(
                "OCR_EXTRACTION_FAILED",
                f"Tesseract OCR exited with code {proc.returncode}: {stderr_clean}",
                http_status=422,
                retryable=False,
            )
        return proc.stdout or ""


def _clamp_pt(val: float, hi: float) -> float:
    return round(max(0.0, min(hi, val)), 2)


def _parse_tesseract_tsv_to_blocks(
    tsv_text: str,
    *,
    scale_x: float,
    scale_y: float,
    width_pt: float,
    height_pt: float,
) -> tuple[list[OcrBlockBox], float | None, float | None, int, int]:
    """Parse `tesseract ... tsv` output into canonical PDF top-left point bounding boxes."""
    if not tsv_text.strip():
        return [], None, None, 0, 0

    reader = csv.DictReader(io.StringIO(tsv_text), delimiter="\t", quoting=csv.QUOTE_NONE)
    # Group words by (block_num, par_num) -> line_num -> ordered words
    grouped_blocks: dict[tuple[int, int], dict[int, list[OcrWordBox]]] = {}
    all_confidences: list[float] = []
    total_words = 0

    for row in reader:
        try:
            level = int(row.get("level") or 0)
        except ValueError:
            continue
        if level != 5:
            continue
        raw_word = (row.get("text") or "").strip()
        if not raw_word:
            continue
        try:
            conf = float(row.get("conf") or -1.0)
            left_px = float(row.get("left") or 0.0)
            top_px = float(row.get("top") or 0.0)
            w_px = float(row.get("width") or 0.0)
            h_px = float(row.get("height") or 0.0)
            block_num = int(row.get("block_num") or 1)
            par_num = int(row.get("par_num") or 1)
            line_num = int(row.get("line_num") or 1)
            word_num = int(row.get("word_num") or 1)
        except ValueError:
            continue

        conf_clamped = round(max(0.0, min(100.0, conf if conf >= 0.0 else 0.0)), 2)
        if conf >= 0.0:
            all_confidences.append(conf_clamped)

        x0_pt = _clamp_pt(left_px / scale_x, width_pt)
        top_pt = _clamp_pt(top_px / scale_y, height_pt)
        x1_pt = _clamp_pt((left_px + max(1.0, w_px)) / scale_x, width_pt)
        bot_pt = _clamp_pt((top_px + max(1.0, h_px)) / scale_y, height_pt)

        wbox = OcrWordBox(
            text=raw_word,
            bbox_pt=(min(x0_pt, x1_pt), min(top_pt, bot_pt), max(x0_pt, x1_pt), max(top_pt, bot_pt)),
            confidence=conf_clamped,
            word_index=word_num,
        )
        grouped_blocks.setdefault((block_num, par_num), {}).setdefault(line_num, []).append(wbox)
        total_words += 1

    out_blocks: list[OcrBlockBox] = []
    total_chars = 0
    for b_idx, (_bkey, lines_map) in enumerate(grouped_blocks.items()):
        line_objs: list[OcrLineBox] = []
        for _lnum in sorted(lines_map.keys()):
            words = sorted(lines_map[_lnum], key=lambda w: w.word_index)
            if not words:
                continue
            # Words from Tesseract TSV are already in logical reading order (including RTL `fas`/`pus`/`ara`)
            line_text = " ".join(w.text for w in words)
            lx0 = min(w.bbox_pt[0] for w in words)
            ltop = min(w.bbox_pt[1] for w in words)
            lx1 = max(w.bbox_pt[2] for w in words)
            lbot = max(w.bbox_pt[3] for w in words)
            lconfs = [w.confidence for w in words]
            line_objs.append(
                OcrLineBox(
                    text=line_text,
                    bbox_pt=(lx0, ltop, lx1, lbot),
                    confidence_mean=round(sum(lconfs) / len(lconfs), 2),
                    confidence_min=round(min(lconfs), 2),
                    words=words,
                )
            )
        if not line_objs:
            continue
        raw_block = "\n".join(ln.text for ln in line_objs)
        norm_block = normalize_ocr_unicode_text(" ".join(ln.text for ln in line_objs))
        if not norm_block:
            continue
        bx0 = min(ln.bbox_pt[0] for ln in line_objs)
        btop = min(ln.bbox_pt[1] for ln in line_objs)
        bx1 = max(ln.bbox_pt[2] for ln in line_objs)
        bbot = max(ln.bbox_pt[3] for ln in line_objs)
        b_word_confs = [w.confidence for ln in line_objs for w in ln.words]
        out_blocks.append(
            OcrBlockBox(
                block_index=b_idx,
                raw_text=raw_block,
                normalized_text=norm_block,
                bbox_pt=(bx0, btop, bx1, bbot),
                confidence_mean=round(sum(b_word_confs) / len(b_word_confs), 2),
                confidence_min=round(min(b_word_confs), 2),
                lines=line_objs,
            )
        )
        total_chars += len(norm_block)

    # Sort blocks top-to-bottom on page
    out_blocks.sort(key=lambda b: (round(b.bbox_pt[1] / 6.0), b.bbox_pt[0]))
    conf_mean_all = round(sum(all_confidences) / len(all_confidences), 2) if all_confidences else None
    conf_min_all = round(min(all_confidences), 2) if all_confidences else None
    return out_blocks, conf_mean_all, conf_min_all, total_chars, total_words
