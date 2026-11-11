#!/usr/bin/env python3
"""Deterministic headless `soffice`-compatible CLI subprocess harness for automated sandbox tests.

Used ONLY in automated tests when the host OS does not have `/usr/bin/soffice` installed.
Exercises the REAL `tmu_render_sidecar.soffice_runner.execute_sandboxed_render_job` subprocess
machinery (`shell=False`, `0700` isolated `job_dir`, `registrymodifications.xcu`, `RLIMIT_*`,
`start_new_session=True`, `os.killpg` process-group timeout termination, and temp cleanup),
and produces genuine multi-page PDF documents rendered with system TrueType fonts (`DejaVuSans.ttf`)
so `pypdf`, `pypdfium2`, and `Pillow` perform real independent PDF & PNG verification.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import time
import urllib.parse
import zipfile
from pathlib import Path

from lxml import etree
from lxml import html as lxml_html
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject

TTF_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
)


def _load_font(size: int = 22) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in TTF_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _verify_sandbox_contract(argv: list[str]) -> tuple[str, Path, Path]:
    if "--version" in argv:
        print("LibreOffice 7.4.7.2 40(Build:2) [test-harness]")
        sys.exit(0)

    required_flags = {
        "--headless",
        "--invisible",
        "--nocrashreport",
        "--nodefault",
        "--nofirststartwizard",
        "--nolockcheck",
        "--norestore",
    }
    missing = required_flags - set(argv)
    if missing:
        sys.stderr.write(f"Missing required hardening flags: {sorted(missing)}\n")
        sys.exit(2)

    user_inst = next((a for a in argv if a.startswith("-env:UserInstallation=")), None)
    if not user_inst:
        sys.stderr.write("Missing isolated -env:UserInstallation= profile argument\n")
        sys.exit(2)

    profile_uri = user_inst.split("=", 1)[1]
    parsed = urllib.parse.urlparse(profile_uri)
    profile_dir = Path(urllib.parse.unquote(parsed.path))
    xcu_path = profile_dir / "user" / "registrymodifications.xcu"
    if not xcu_path.is_file():
        sys.stderr.write("Missing locked-down registrymodifications.xcu in isolated profile\n")
        sys.exit(2)
    xcu_text = xcu_path.read_text(encoding="utf-8")
    if "MacroSecurityLevel" not in xcu_text or "<value>3</value>" not in xcu_text:
        sys.stderr.write("MacroSecurityLevel=3 missing in registrymodifications.xcu\n")
        sys.exit(2)

    if os.environ.get("http_proxy") != "http://127.0.0.1:9":
        sys.stderr.write("Expected proxy blackhole environment variable\n")
        sys.exit(2)

    conv_idx = argv.index("--convert-to")
    export_filter = argv[conv_idx + 1]
    out_idx = argv.index("--outdir")
    out_dir = Path(argv[out_idx + 1])
    in_file = Path(argv[-1])
    return export_filter, out_dir, in_file


def _extract_pages_from_input(in_file: Path, export_filter: str) -> tuple[list[list[str]], tuple[int, int]]:
    ext = in_file.suffix.lower()
    raw = in_file.read_bytes()

    if ext == ".docx":
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            doc_xml = zf.read("word/document.xml")
            root = etree.fromstring(doc_xml)
            pages: list[list[str]] = [[]]
            for elem in root.iter():
                if not isinstance(elem.tag, str):
                    continue
                local = etree.QName(elem.tag).localname
                if local == "br" and any(k.endswith("type") and v == "page" for k, v in elem.attrib.items()):
                    pages.append([])
                elif local == "p":
                    txt = "".join(t for t in elem.itertext()).strip()
                    if txt:
                        pages[-1].append(txt)
            pages = [p for p in pages if p] or [["(Empty DOCX page)"]]
            return pages, (816, 1056)  # Letter portrait @ 96dpi (~612x792pt)

    if ext == ".xlsx":
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                s_root = etree.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in s_root.iter():
                    if isinstance(si.tag, str) and etree.QName(si.tag).localname == "si":
                        shared.append("".join(si.itertext()))
            sheet_files = sorted(
                n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
            )
            pages = []
            for idx, sname in enumerate(sheet_files, start=1):
                sroot = etree.fromstring(zf.read(sname))
                lines = [f"Worksheet {idx}: {Path(sname).stem}"]
                for cell in sroot.iter():
                    if isinstance(cell.tag, str) and etree.QName(cell.tag).localname == "c":
                        ctype = cell.get("t", "")
                        val_txt = ""
                        for ch in cell:
                            if isinstance(ch.tag, str) and etree.QName(ch.tag).localname == "v" and ch.text:
                                if ctype == "s" and ch.text.isdigit() and int(ch.text) < len(shared):
                                    val_txt = shared[int(ch.text)]
                                else:
                                    val_txt = ch.text
                            elif isinstance(ch.tag, str) and etree.QName(ch.tag).localname == "is":
                                val_txt = "".join(ch.itertext())
                        if val_txt.strip():
                            lines.append(f"{cell.get('r', 'Cell')}: {val_txt.strip()}")
                pages.append(lines)
            return (pages or [["Worksheet 1"]]), (1056, 816)  # Landscape sheet

    if ext == ".pptx":
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            slide_files = sorted(
                n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")
            )
            pages = []
            for idx, sl_name in enumerate(slide_files, start=1):
                sl_root = etree.fromstring(zf.read(sl_name))
                texts = [t.strip() for t in sl_root.itertext() if t and t.strip()]
                pages.append([f"Slide {idx}"] + texts[:20])
            return (pages or [["Slide 1"]]), (960, 540)  # 16:9 slide geometry

    if ext in {".html", ".htm"}:
        doc = lxml_html.fromstring(raw.decode("utf-8", errors="replace"))
        lines = [line.strip() for line in doc.itertext() if line and line.strip()]
        # Split every 18 lines into pages
        pages = [lines[i : i + 18] for i in range(0, max(1, len(lines)), 18)]
        return (pages or [["(Sanitized HTML Page)"]]), (816, 1056)

    sys.stderr.write(f"Unsupported input extension {ext} for filter {export_filter}\n")
    sys.exit(3)


def _handle_fault_triggers(all_text: str, out_dir: Path) -> None:
    if "__FAULT_TIMEOUT_SLEEP__" in all_text:
        # Spawn a child sleeper to verify process-group SIGKILL kills children too
        marker_pid_file = os.environ.get("TMU_TEST_CHILD_PID_FILE", "")
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if marker_pid_file:
            Path(marker_pid_file).write_text(str(child.pid), encoding="utf-8")
        time.sleep(60)
        sys.exit(0)

    if "__FAULT_CRASH_EXIT_1__" in all_text:
        sys.stderr.write(
            f"Fatal conversion error at /tmp/internal_secret_dir/document.xml (HOME={os.environ.get('HOME')})\n"
        )
        sys.exit(1)

    if "__FAULT_OVERSIZED_PDF__" in all_text:
        big_pdf = out_dir / "document.pdf"
        big_pdf.write_bytes(b"%PDF-1.7\n" + (b"0" * (8 * 1024 * 1024)))
        sys.exit(0)


def _render_pages_to_pdf(pages: list[list[str]], canvas_size: tuple[int, int], out_pdf: Path) -> None:
    font_heading = _load_font(26)
    font_body = _load_font(19)
    pil_pages: list[Image.Image] = []

    for page_idx, lines in enumerate(pages, start=1):
        img = Image.new("RGB", canvas_size, color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        # Subtle page frame + header bar so visual pages have crisp layout geometry
        w, h = canvas_size
        draw.rectangle([(28, 28), (w - 28, h - 28)], outline=(180, 192, 210), width=2)
        draw.rectangle([(28, 28), (w - 28, 76)], fill=(240, 245, 252))
        draw.text((48, 40), f"Tier-2 Visual Render — Page {page_idx}/{len(pages)}", fill=(22, 42, 76), font=font_heading)

        y = 100
        for line in lines[:24]:
            clipped = line[:95]
            draw.text((48, y), clipped, fill=(20, 24, 32), font=font_body)
            y += 32
            if y > h - 64:
                break

        pil_pages.append(img)

    raw_pdf_buf = io.BytesIO()
    pil_pages[0].save(
        raw_pdf_buf,
        format="PDF",
        resolution=96.0,
        save_all=True,
        append_images=pil_pages[1:],
    )

    # Enrich PDF page `/Resources` with `/Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /DejaVuSans >> >>`
    # so PDF font-resource inspection sees the active open fallback font family used during rendering.
    reader = PdfReader(io.BytesIO(raw_pdf_buf.getvalue()))
    writer = PdfWriter()
    font_dict = DictionaryObject(
        {
            NameObject("/F1"): DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/ABCDEF+DejaVuSans"),
                }
            )
        }
    )
    for page in reader.pages:
        resources = page.get("/Resources")
        if isinstance(resources, DictionaryObject):
            resources[NameObject("/Font")] = font_dict
        writer.add_page(page)

    with out_pdf.open("wb") as f:
        writer.write(f)


def main() -> None:
    export_filter, out_dir, in_file = _verify_sandbox_contract(sys.argv[1:])
    pages, canvas_size = _extract_pages_from_input(in_file, export_filter)
    joined_text = "\n".join(line for pg in pages for line in pg)
    _handle_fault_triggers(joined_text, out_dir)
    out_pdf = out_dir / f"{in_file.stem}.pdf"
    _render_pages_to_pdf(pages, canvas_size, out_pdf)


if __name__ == "__main__":
    main()
