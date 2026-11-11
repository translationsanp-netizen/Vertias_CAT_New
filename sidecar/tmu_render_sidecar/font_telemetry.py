"""Font Availability & Substitution Telemetry (`Assignment §3.E`, `Report §18.2`).

Determines and reports:
1. Installed font families & script coverage in the rendering environment (`fontTools` TTF/OTF/TTC inspection + `fc-list` metadata when present).
2. Document-requested font families extracted directly from `.docx`, `.xlsx`, `.pptx`, and `.html`.
3. Embedded/referenced font descriptors inside the rendered PDF (`pypdf` `/Font` dictionary inspection).
4. Missing-font and RTL Dari/Pashto (`fa-AF`, `ps-AF`, `ar`) glyph coverage warnings.
5. Explicit epistemic limitations: headless LibreOffice CLI does not emit a deterministic per-glyph substitution log, so substitution is reported as evidence-backed inference rather than a claim of exact glyph-by-glyph trace.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pypdf
from fontTools.ttLib import TTCollection, TTFont
from lxml import etree

_GENERIC_CSS_FONTS = frozenset(
    {
        "serif",
        "sans-serif",
        "monospace",
        "cursive",
        "fantasy",
        "system-ui",
        "ui-serif",
        "ui-sans-serif",
        "ui-monospace",
        "inherit",
        "initial",
        "unset",
    }
)

_THEME_PLACEHOLDER_PREFIXES = ("+mj-", "+mn-", "minor", "major")
_CSS_FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*([^;}{]+)", re.IGNORECASE)
_PDF_SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")

# Representative codepoints to verify script coverage in installed TrueType `cmap` tables
_LATIN_PROBE = (ord("A"), ord("a"), ord("é"))
_DARI_PASHTO_PROBE = (
    0x0627,  # Alef ا
    0x067E,  # Pe پ (Dari/Pashto)
    0x0686,  # Tcheh چ
    0x06AF,  # Gaf گ (Dari/Pashto)
    0x06CC,  # Farsi Yeh ی
    0x069A,  # Seen with dot below and above ښ (Pashto)
    0x0681,  # Hah with hamza above ځ (Pashto)
    0x0689,  # Dal with ring ډ (Pashto)
)

DETECTION_LIMITATIONS: tuple[str, ...] = (
    "LibreOffice headless CLI (`soffice --headless --convert-to pdf`) does not emit a machine-readable per-run or per-glyph font-substitution log.",
    "Unavailable document fonts are detected by comparing OOXML/HTML requested font families against installed TrueType/OpenType family tables (`name` records) and PDF `/Font` descriptors.",
    "Even when a font family name matches (or a metric-compatible open font such as Liberation Sans / Carlito is installed), kerning, hinting, and Arabic/Nastaliq shaping may still differ from Microsoft Office on Windows/macOS.",
)


def _normalize_font_key(name: str) -> str:
    cleaned = (name or "").strip().strip("\"'")
    cleaned = _PDF_SUBSET_PREFIX_RE.sub("", cleaned)
    return re.sub(r"[\s_\-]+", "", cleaned).lower()


@dataclass(frozen=True)
class InstalledFontEntry:
    family: str
    normalized_key: str
    path: str
    supports_latin: bool
    supports_arabic_dari_pashto: bool


def _inspect_ttfont(tt: TTFont, file_path: Path) -> list[InstalledFontEntry]:
    families: set[str] = set()
    if "name" in tt:
        for rec in tt["name"].names:
            if rec.nameID in (1, 16):
                try:
                    val = rec.toUnicode().strip()
                except Exception:
                    continue
                if val and not val.startswith("."):
                    families.add(val)
    if not families:
        families.add(file_path.stem)

    cmap: dict[int, str] = {}
    try:
        cmap = tt.getBestCmap() or {}
    except Exception:
        cmap = {}

    has_latin = all(cp in cmap for cp in _LATIN_PROBE[:2])
    has_rtl_af = all(cp in cmap for cp in _DARI_PASHTO_PROBE)

    return [
        InstalledFontEntry(
            family=fam,
            normalized_key=_normalize_font_key(fam),
            path=file_path.name,
            supports_latin=has_latin,
            supports_arabic_dari_pashto=has_rtl_af,
        )
        for fam in sorted(families)
        if _normalize_font_key(fam)
    ]


def scan_installed_fonts(font_dirs: list[Path]) -> dict[str, Any]:
    """Scan configured font directories for `.ttf`/`.otf`/`.ttc` files and script coverage."""
    by_norm: dict[str, InstalledFontEntry] = {}
    font_files_count = 0

    for root_dir in font_dirs:
        if not root_dir.exists() or not root_dir.is_dir():
            continue
        for fpath in sorted(root_dir.rglob("*")):
            if not fpath.is_file():
                continue
            ext = fpath.suffix.lower()
            if ext not in {".ttf", ".otf", ".ttc"}:
                continue
            font_files_count += 1
            try:
                if ext == ".ttc":
                    ttc = TTCollection(str(fpath))
                    for sub_tt in ttc.fonts:
                        for entry in _inspect_ttfont(sub_tt, fpath):
                            prev = by_norm.get(entry.normalized_key)
                            if prev is None or (entry.supports_arabic_dari_pashto and not prev.supports_arabic_dari_pashto):
                                by_norm[entry.normalized_key] = entry
                else:
                    with TTFont(str(fpath), lazy=True) as tt:
                        for entry in _inspect_ttfont(tt, fpath):
                            prev = by_norm.get(entry.normalized_key)
                            if prev is None or (entry.supports_arabic_dari_pashto and not prev.supports_arabic_dari_pashto):
                                by_norm[entry.normalized_key] = entry
            except Exception:
                continue

    # Optional augmentation from `fc-list` if installed and extra families exist outside scanned dirs
    fc_list_bin = shutil.which("fc-list")
    if fc_list_bin:
        try:
            proc = subprocess.run(
                [fc_list_bin, ":", "family"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    for fam in line.split(","):
                        clean = fam.strip()
                        nkey = _normalize_font_key(clean)
                        if clean and nkey and nkey not in by_norm:
                            by_norm[nkey] = InstalledFontEntry(
                                family=clean,
                                normalized_key=nkey,
                                path="fontconfig",
                                supports_latin=True,
                                supports_arabic_dari_pashto=False,
                            )
        except Exception:
            pass

    entries = sorted(by_norm.values(), key=lambda e: e.family.lower())
    rtl_families = [e.family for e in entries if e.supports_arabic_dari_pashto]
    return {
        "entries_by_key": by_norm,
        "installed_families": [e.family for e in entries],
        "installed_families_count": len(entries),
        "scanned_font_files_count": font_files_count,
        "dari_pashto_capable_families": rtl_families,
        "fc_list_available": fc_list_bin is not None,
    }


def _clean_requested_font(raw_name: str | None) -> str | None:
    if not raw_name:
        return None
    name = raw_name.strip().strip("\"'")
    if not name or name.startswith("@"):
        return None
    low = name.lower()
    if low in _GENERIC_CSS_FONTS or any(low.startswith(p) for p in _THEME_PLACEHOLDER_PREFIXES):
        return None
    return name


def extract_requested_document_fonts(raw_bytes: bytes, fmt: str) -> list[str]:
    """Extract explicit font family names referenced inside a DOCX, XLSX, PPTX, or HTML document."""
    found: dict[str, str] = {}

    def _add(candidate: str | None) -> None:
        cleaned = _clean_requested_font(candidate)
        if cleaned:
            key = _normalize_font_key(cleaned)
            if key and key not in found:
                found[key] = cleaned

    norm_fmt = (fmt or "").strip().lower().lstrip(".")
    if norm_fmt in {"docx", "xlsx", "pptx"}:
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                xml_parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
                for name in zf.namelist():
                    lname = name.lower()
                    if not lname.endswith(".xml"):
                        continue
                    if norm_fmt == "docx" and (
                        lname == "word/fonttable.xml"
                        or lname == "word/styles.xml"
                        or lname == "word/document.xml"
                        or lname.startswith(("word/header", "word/footer"))
                    ):
                        root = etree.fromstring(zf.read(name), parser=xml_parser)
                        for el in root.iter():
                            if not isinstance(el.tag, str):
                                continue
                            tag_local = el.tag.split("}", 1)[-1]
                            if tag_local == "font":
                                for ak, av in el.attrib.items():
                                    if ak.split("}", 1)[-1] == "name":
                                        _add(av)
                            elif tag_local == "rFonts":
                                for ak, av in el.attrib.items():
                                    if ak.split("}", 1)[-1] in {"ascii", "hAnsi", "cs", "eastAsia"}:
                                        _add(av)
                    elif norm_fmt == "xlsx" and (lname == "xl/styles.xml" or lname == "xl/sharedstrings.xml"):
                        root = etree.fromstring(zf.read(name), parser=xml_parser)
                        for el in root.iter():
                            if not isinstance(el.tag, str):
                                continue
                            tag_local = el.tag.split("}", 1)[-1]
                            if tag_local in {"name", "rFont"}:
                                _add(el.get("val"))
                    elif norm_fmt == "pptx" and lname.startswith(("ppt/slides/", "ppt/slidemasters/", "ppt/theme/")):
                        root = etree.fromstring(zf.read(name), parser=xml_parser)
                        for el in root.iter():
                            if not isinstance(el.tag, str):
                                continue
                            tag_local = el.tag.split("}", 1)[-1]
                            if tag_local in {"latin", "cs", "ea"}:
                                _add(el.get("typeface"))
        except Exception:
            pass

    elif norm_fmt in {"html", "htm"}:
        text = raw_bytes.decode("utf-8", errors="ignore")
        for match in _CSS_FONT_FAMILY_RE.finditer(text):
            for token in match.group(1).split(","):
                _add(token)

    return list(found.values())


def extract_pdf_embedded_fonts(pdf_bytes: bytes) -> list[str]:
    """Inspect `/Font` resource dictionaries across all pages of a rendered PDF."""
    seen: dict[str, str] = {}
    try:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        for page in reader.pages:
            resources = page.get("/Resources")
            if not resources:
                continue
            res_obj = resources.get_object() if hasattr(resources, "get_object") else resources
            fonts_dict = res_obj.get("/Font") if isinstance(res_obj, dict) else None
            if not fonts_dict:
                continue
            fonts_obj = fonts_dict.get_object() if hasattr(fonts_dict, "get_object") else fonts_dict
            if not isinstance(fonts_obj, dict):
                continue
            for _k, fref in fonts_obj.items():
                try:
                    fobj = fref.get_object() if hasattr(fref, "get_object") else fref
                    base_font = str(fobj.get("/BaseFont") or "").lstrip("/")
                    clean = _PDF_SUBSET_PREFIX_RE.sub("", base_font).strip()
                    if clean:
                        nkey = _normalize_font_key(clean)
                        if nkey and nkey not in seen:
                            seen[nkey] = clean
                except Exception:
                    continue
    except Exception:
        pass
    return list(seen.values())


def build_font_telemetry_report(
    *,
    raw_input_bytes: bytes,
    fmt: str,
    pdf_bytes: bytes,
    font_catalog: dict[str, Any],
    target_rtl: bool = False,
) -> dict[str, Any]:
    """Cross-reference requested document fonts, installed worker fonts, and PDF embedded fonts."""
    requested = extract_requested_document_fonts(raw_input_bytes, fmt)
    entries_by_key: dict[str, InstalledFontEntry] = font_catalog["entries_by_key"]
    pdf_fonts = extract_pdf_embedded_fonts(pdf_bytes)

    available_doc_fonts: list[str] = []
    missing_doc_fonts: list[str] = []

    for req_font in requested:
        nkey = _normalize_font_key(req_font)
        if nkey in entries_by_key:
            available_doc_fonts.append(req_font)
        else:
            missing_doc_fonts.append(req_font)

    req_keys = {_normalize_font_key(f) for f in requested}
    inferred_fallbacks = [
        pf for pf in pdf_fonts if _normalize_font_key(pf) not in req_keys
    ]

    rtl_families: list[str] = font_catalog.get("dari_pashto_capable_families") or []
    rtl_font_available = len(rtl_families) > 0

    warnings: list[str] = []
    if missing_doc_fonts:
        fallback_note = (
            f" PDF embedded fallback font(s): {', '.join(inferred_fallbacks)}."
            if inferred_fallbacks
            else ""
        )
        warnings.append(
            f"Document references {len(missing_doc_fonts)} unavailable font family/families "
            f"({', '.join(missing_doc_fonts)}); LibreOffice substituted installed fallback metrics.{fallback_note}"
        )
    if target_rtl and not rtl_font_available:
        warnings.append(
            "RTL target locale rendered without a verified Arabic/Dari/Pashto TrueType font in the worker font catalog; "
            "glyph shaping or tofu boxes may occur."
        )

    return {
        "requested_document_fonts": requested,
        "available_document_fonts": available_doc_fonts,
        "missing_document_fonts": missing_doc_fonts,
        "pdf_embedded_fonts": pdf_fonts,
        "inferred_fallback_fonts": inferred_fallbacks,
        "substitution_likely": len(missing_doc_fonts) > 0,
        "installed_families_count": int(font_catalog.get("installed_families_count", 0)),
        "installed_families_sample": list(font_catalog.get("installed_families", []))[:25],
        "rtl_dari_pashto_font_available": rtl_font_available,
        "rtl_dari_pashto_capable_families": rtl_families[:15],
        "warnings": warnings,
        "detection_limitations": list(DETECTION_LIMITATIONS),
    }
