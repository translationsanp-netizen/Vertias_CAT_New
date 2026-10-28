# Microsoft Word Desktop Visual Fidelity Review Protocol (Phase 11 — Task 5)

Automated OPC/ZIP integrity, `python-docx` parsing, and `ECMA-376` (`CT_PPr`, `CT_RPr`, `CT_TblPr`) XML sequence assertions verify structural correctness, **but do not substitute for visual inspection inside Microsoft Word desktop (Windows / macOS)**.

Before approving TMU production use, a human linguistic/DTP reviewer must open representative exported **Afghan Dari (`fa-AF`)** and **Afghan Pashto (`ps-AF`)** `.docx` files directly in Microsoft Word desktop and complete the checklist below.

---

## 1. Generating Representative Dari & Pashto Review Packages

Run from the repository root:

```bash
./backend/.venv/bin/python scripts/generate_word_fidelity_samples.py
```

This runs the real ingestion, segment confirmation, QA gate, and OOXML reconstruction pipeline to produce three files in `data/runtime/word_review_samples/` (excluded from Git):

1. `00_Source_Grant_Agreement_en-US.docx` — English source (`Heading 1`, `Heading 2`, bold 11pt `{grant_code}` placeholder, italic `$1,250.50`, underlined+bold external hyperlink, merged 3×3 table, header, and footer with live `PAGE` field).
2. `01_Exported_Grant_Agreement_Dari_fa-AF.docx` — Reconstructed Afghan Dari (`fa-AF`) package.
3. `01_Exported_Grant_Agreement_Pashto_ps-AF.docx` — Reconstructed Afghan Pashto (`ps-AF`) package.

After staging deployment, repeat the same visual check using a real legal/technical TMU `.docx` exported from the live staging environment.

---

## 2. Human Reviewer Inspection Checklist (Microsoft Word Desktop)

| # | Inspection Item | Expected Behavior in Microsoft Word Desktop | Dari (`fa-AF`) Status | Pashto (`ps-AF`) Status | Reviewer Notes |
|---|---|---|---|---|---|
| 1 | **Clean Open (Zero Repair Dialog)** | Opens directly in Microsoft Word without any *"Word found unreadable content"* warning. | Pending Human Review | Pending Human Review | |
| 2 | **RTL Paragraph Direction & Alignment** | Headings and body paragraphs flow Right-to-Left (`¶` pilcrow on left, text right-aligned to right margin; `<w:bidi/>` active in Paragraph dialog). | Pending Human Review | Pending Human Review | |
| 3 | **Complex Script Bold & Italic (`bCs` / `iCs`)** | `{grant_code}` renders visibly **Bold (11pt)**, `۱٬۲۵۰٫۵۰ دالر / ډالرو` renders visibly *Italic*, and portal link renders **Bold + Underlined**. | Pending Human Review | Pending Human Review | |
| 4 | **Pashto & Dari Character Shaping** | Dari `ک`, `ی`, ZWNJ (`موافقت‌نامه`, `می‌دهد`) and Pashto `ښ`, `ځ`, `څ`, `ړ`, `ډ`, `ڼ`, `ۍ`, `ې` connect cleanly without detached glyphs or fallback box characters. | Pending Human Review | Pending Human Review | |
| 5 | **Numerals & Bidirectional Runs** | `۲۰۲۶`, `۱۵٪`, and `۱٬۲۵۰٫۵۰` appear in the intended reading order alongside RTL words and LTR `{grant_code}` placeholder without reversed brackets or misplaced punctuation. | Pending Human Review | Pending Human Review | |
| 6 | **External Hyperlink Clickability** | Ctrl+Click on the translated hyperlink opens `https://mof.gov.af/grants/2026`. | Pending Human Review | Pending Human Review | |
| 7 | **Table Visual Column Order (`bidiVisual`)** | Merged Row 1 banner spans all 3 columns; Columns 1–3 flow Right-to-Left (`کتگوری بودجه` / `د بودیجې کټګوري` on the right, `سقف مبلغ` / `تر ټولو لوړه اندازه` on the left). | Pending Human Review | Pending Human Review | |
| 8 | **Header & Footer + `PAGE` Field** | Translated header and footer render on the page, and right-clicking the page number shows an active Word `PAGE` field (`Update Field` works). | Pending Human Review | Pending Human Review | |
