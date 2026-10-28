#!/usr/bin/env python3
"""Generate representative Afghan Dari (fa-AF) and Afghan Pashto (ps-AF) DOCX review pairs.

Outputs source and reconstructed target `.docx` files into `data/runtime/word_review_samples/`
(git-ignored) so a human reviewer can open them directly in Microsoft Word desktop
(Windows/macOS) to inspect visual RTL layout, tables, Complex Script bold/italic,
hyperlinks, headers, footers, placeholders, and numerals prior to production sign-off.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

import docx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def _add_hyperlink(paragraph: Any, url: str, text: str) -> None:
    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    hl = OxmlElement("w:hyperlink")
    hl.set(qn("r:id"), r_id)
    r_el = OxmlElement("w:r")
    r_pr = OxmlElement("w:rPr")
    r_pr.append(OxmlElement("w:b"))
    u_el = OxmlElement("w:u")
    u_el.set(qn("w:val"), "single")
    r_pr.append(u_el)
    lang_el = OxmlElement("w:lang")
    lang_el.set(qn("w:val"), "en-US")
    r_pr.append(lang_el)
    r_el.append(r_pr)
    t_el = OxmlElement("w:t")
    t_el.text = text
    r_el.append(t_el)
    hl.append(r_el)
    paragraph._p.append(hl)


def _build_representative_source_docx() -> bytes:
    d = docx.Document()
    sec = d.sections[0]
    sec.header.paragraphs[0].text = "Translation Management Unit — Official Grant & Procurement Template (2026)"

    ftr_p = sec.footer.paragraphs[0]
    ftr_p.text = "Official Review Copy — Page "
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    r_el = OxmlElement("w:r")
    t_el = OxmlElement("w:t")
    t_el.text = "1"
    r_el.append(t_el)
    fld.append(r_el)
    ftr_p._p.append(fld)

    d.add_heading("Article 1: Grant Scope and Institutional Obligations", level=1)

    p1 = d.add_paragraph("Under reference ")
    p1.alignment = docx.enum.text.WD_ALIGN_PARAGRAPH.LEFT
    p1._p.get_or_add_pPr().append(OxmlElement("w:rPr"))
    r_code = p1.add_run("{grant_code}")
    r_code.bold = True
    r_code.font.size = docx.shared.Pt(11)
    p1.add_run(", the Ministry allocates ")
    r_amt = p1.add_run("$1,250.50")
    r_amt.italic = True
    p1.add_run(" for fiscal year 2026 through the ")
    _add_hyperlink(p1, "https://mof.gov.af/grants/2026", "Official Grant Portal")
    p1.add_run(" under this grant agreement.")

    d.add_heading("Article 2: Approved Budget Schedule", level=2)
    tbl = d.add_table(rows=3, cols=3)
    tbl.cell(0, 0).merge(tbl.cell(0, 2)).text = "Schedule A — Approved Budget Breakdown (USD)"
    tbl.cell(1, 0).text = "Budget Category"
    tbl.cell(1, 1).text = "Share (%)"
    tbl.cell(1, 2).text = "Ceiling Amount"
    tbl.cell(2, 0).text = "Technical Assistance & Legal Review"
    tbl.cell(2, 1).text = "15%"
    tbl.cell(2, 2).text = "$1,250.50"

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


DARI_TRANSLATIONS = {
    "Translation Management Unit": "واحد مدیریت ترجمه — نمونه رسمی موافقت‌نامه کمک بلاعوض و تدارکات (۲۰۲۶)",
    "Official Review Copy": "نسخه بررسی رسمی — صفحه <x1/>",
    "Article 1:": "ماده اول: ساحه تطبیق کمک بلاعوض و مکلفیت‌های نهادی",
    "Under reference ": (
        "تحت شماره مرجع <g1><ph1/></g1>، وزارت مبلغ <g2>۱٬۲۵۰٫۵۰ دالر</g2> را برای سال مالی ۲۰۲۶ از طریق "
        "<g3>درگاه رسمی کمک‌ها</g3> تحت این موافقت‌نامه کمک بلاعوض اختصاص می‌دهد."
    ),
    "Article 2:": "ماده دوم: جدول بودجه منظور شده",
    "Schedule A": "جدول الف — تفکیک بودجه منظور شده (دالر امریکایی)",
    "Budget Category": "کتگوری بودجه",
    "Share (%)": "سهم (٪)",
    "Ceiling Amount": "سقف مبلغ",
    "Technical Assistance": "همکاری تخنیکی و بررسی حقوقی",
    "15%": "۱۵٪",
    "$1,250.50": "۱٬۲۵۰٫۵۰ دالر",
}

PASHTO_TRANSLATIONS = {
    "Translation Management Unit": "د ژباړې مدیریت واحد — د وړیا مرستې او تدارکاتو رسمي بېلګه (۲۰۲۶)",
    "Official Review Copy": "د رسمي کتنې نسخه — پاڼه <x1/>",
    "Article 1:": "لومړۍ ماده: د وړیا مرستې ساحه او بنسټیز مکلفیتونه",
    "Under reference ": (
        "د <g1><ph1/></g1> مرجع شمېرې لاندې، وزارت د ۲۰۲۶ مالي کال لپاره د <g2>۱٬۲۵۰٫۵۰ ډالرو</g2> مبلغ د "
        "<g3>وړیا مرستو رسمي پورټل</g3> له لارې د دې هوکړه‌لیک پر بنسټ ځانګړی کوي."
    ),
    "Article 2:": "دویمه ماده: د منظور شوې بودیجې مهالوېش",
    "Schedule A": "الف جدول — د منظور شوې بودیجې تفکیک (امریکایي ډالر)",
    "Budget Category": "د بودیجې کټګوري",
    "Share (%)": "برخه (٪)",
    "Ceiling Amount": "تر ټولو لوړه اندازه",
    "Technical Assistance": "تخنیکي مرسته او حقوقي ارزونه",
    "15%": "۱۵٪",
    "$1,250.50": "۱٬۲۵۰٫۵۰ ډالر",
}


def main() -> int:
    out_dir = REPO_ROOT / "data" / "runtime" / "word_review_samples"
    out_dir.mkdir(parents=True, exist_ok=True)
    src_bytes = _build_representative_source_docx()
    src_path = out_dir / "00_Source_Grant_Agreement_en-US.docx"
    src_path.write_bytes(src_bytes)

    manifest: list[dict[str, Any]] = [
        {
            "role": "source",
            "locale": "en-US",
            "path": str(src_path),
            "sha256": hashlib.sha256(src_bytes).hexdigest(),
            "size_bytes": len(src_bytes),
        }
    ]

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        settings = Settings(
            database_url=f"sqlite:///{(tmp_path / 'samples.db').as_posix()}",
            storage_root=tmp_path / "artifacts",
        )
        with TestClient(create_app(settings)) as client:
            for locale_code, label, mapping in (
                ("fa-AF", "Dari", DARI_TRANSLATIONS),
                ("ps-AF", "Pashto", PASHTO_TRANSLATIONS),
            ):
                proj = client.post(
                    "/api/v1/projects",
                    json={"name": f"Word Review Sample ({label})", "source_locale": "en-US", "target_locale": locale_code},
                ).json()
                doc = client.post(
                    f"/api/v1/projects/{proj['id']}/documents",
                    files={
                        "file": (
                            f"Sample_{label}.docx",
                            src_bytes,
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                ).json()
                segs = client.get(f"/api/v1/documents/{doc['id']}/segments").json()["items"]
                for s in segs:
                    for prefix, target_str in mapping.items():
                        if s["source_plain"].startswith(prefix):
                            res = client.put(
                                f"/api/v1/segments/{s['id']}/target",
                                json={
                                    "target_text": target_str,
                                    "status": "confirmed",
                                    "based_on_revision_no": s["current_revision_no"],
                                    "idempotency_key": str(uuid.uuid4()),
                                },
                            )
                            assert res.status_code == 200, res.text
                            break
                exp = client.post(
                    f"/api/v1/documents/{doc['id']}/export",
                    json={"require_all_confirmed": True, "notes": f"Word desktop review ({locale_code})"},
                )
                assert exp.status_code == 200, exp.text
                dl = client.get(exp.json()["download_url"])
                out_file = out_dir / f"01_Exported_Grant_Agreement_{label}_{locale_code}.docx"
                out_file.write_bytes(dl.content)
                manifest.append(
                    {
                        "role": "exported_target",
                        "locale": locale_code,
                        "path": str(out_file),
                        "sha256": hashlib.sha256(dl.content).hexdigest(),
                        "size_bytes": len(dl.content),
                        "validation": exp.json()["validation"],
                    }
                )

    print(json.dumps({"generated_samples": manifest}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
