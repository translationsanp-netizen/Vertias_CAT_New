"""ISO 30042 TBX and formula-safe CSV terminology import and export.

Implements Report §11.5, §16.1–16.2, §19.2, and §24.1 (CSV formula injection guard).
"""

from __future__ import annotations

import csv
import io
from typing import Any

from lxml import etree
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import Termbase
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.security.archive_guard import safe_xml_fromstring
from app.services.term_service import add_concept_with_terms, list_termbase_concepts

XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _map_tbx_status(raw_status: str) -> str:
    low = raw_status.strip().lower()
    if "deprecated" in low or "forbidden" in low or "notrecommended" in low or "superseded" in low:
        return "forbidden"
    if "admitted" in low:
        return "admitted"
    return "preferred"


def import_tbx_bytes(
    session: Session,
    *,
    termbase: Termbase,
    tbx_bytes: bytes,
    settings: Settings,
) -> dict[str, Any]:
    root = safe_xml_fromstring(
        tbx_bytes,
        "import.tbx",
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    root_local = etree.QName(root).localname.lower()
    if root_local not in {"martif", "tbx"}:
        raise CatDomainError(
            DiagnosticErrorCode.INTERCHANGE_INVALID_FORMAT,
            "Uploaded XML root is not <tbx> or <martif>.",
            stage=ProcessingStage.INTERCHANGE_PARSE,
        )

    concepts_created = 0
    terms_created = 0

    for entry in root.iter():
        if etree.QName(entry).localname.lower() not in {"termentry", "conceptentry"}:
            continue
        domain = ""
        definition = ""
        terms_input: list[dict[str, str]] = []

        for child in entry:
            cname = etree.QName(child).localname.lower()
            if cname == "descrip":
                dtype = (child.attrib.get("type") or "").lower()
                if "subject" in dtype or "domain" in dtype:
                    domain = (child.text or "").strip()
                elif "definition" in dtype:
                    definition = (child.text or "").strip()
            elif cname in {"langset", "langsec"}:
                locale = child.attrib.get(XML_LANG) or child.attrib.get("lang") or ""
                if not locale:
                    continue
                for tig in child:
                    tname = etree.QName(tig).localname.lower()
                    if tname not in {"tig", "ntig", "termsec"}:
                        continue
                    term_el = next(
                        (x for x in tig.iter() if etree.QName(x).localname.lower() == "term"),
                        None,
                    )
                    if term_el is None or not (term_el.text or "").strip():
                        continue
                    status = "preferred"
                    pos = ""
                    for note_el in tig.iter():
                        nlocal = etree.QName(note_el).localname.lower()
                        if nlocal == "termnote":
                            ntype = (note_el.attrib.get("type") or "").lower()
                            nval = (note_el.text or "").strip()
                            if "status" in ntype:
                                status = _map_tbx_status(nval)
                            elif "partofspeech" in ntype:
                                pos = nval
                    terms_input.append(
                        {
                            "locale": locale,
                            "term_text": (term_el.text or "").strip(),
                            "status": status,
                            "part_of_speech": pos,
                        }
                    )

        if terms_input:
            add_concept_with_terms(
                session,
                termbase=termbase,
                domain=domain,
                definition=definition,
                terms_input=terms_input,
            )
            concepts_created += 1
            terms_created += len(terms_input)

    return {"concepts_imported": concepts_created, "terms_imported": terms_created}


def export_tbx_bytes(session: Session, *, termbase: Termbase) -> bytes:
    root = etree.Element("tbx", type="TBX-Basic", style="dca")
    header = etree.SubElement(root, "tbxHeader")
    fdesc = etree.SubElement(header, "fileDesc")
    title = etree.SubElement(etree.SubElement(fdesc, "titleStmt"), "title")
    title.text = termbase.name

    text_el = etree.SubElement(root, "text")
    body = etree.SubElement(text_el, "body")

    for c in list_termbase_concepts(session, termbase.id):
        ce = etree.SubElement(body, "conceptEntry", id=f"c_{c['id']}")
        if c["domain"]:
            d = etree.SubElement(ce, "descrip", type="subjectField")
            d.text = c["domain"]
        if c["definition"]:
            df = etree.SubElement(ce, "descrip", type="definition")
            df.text = c["definition"]

        by_loc: dict[str, list[dict[str, Any]]] = {}
        for t in c["terms"]:
            by_loc.setdefault(t["locale"], []).append(t)

        for loc, tlist in by_loc.items():
            ls = etree.SubElement(ce, "langSec")
            ls.set(XML_LANG, loc)
            for t in tlist:
                ts = etree.SubElement(ls, "termSec")
                te = etree.SubElement(ts, "term")
                te.text = t["term_text"]
                tn = etree.SubElement(ts, "termNote", type="administrativeStatus")
                tn.text = (
                    "deprecatedTerm-admn-sts"
                    if t["status"] == "forbidden"
                    else ("admittedTerm-admn-sts" if t["status"] == "admitted" else "preferredTerm-admn-sts")
                )

    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def import_csv_glossary(
    session: Session,
    *,
    termbase: Termbase,
    csv_text: str,
    default_source_locale: str,
    default_target_locale: str,
) -> dict[str, Any]:
    """Import CSV glossary columns: source_term, target_term, [target_status], [forbidden_term], [domain]."""
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    concepts_created = 0
    terms_created = 0

    for row in reader:
        norm_row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        src = norm_row.get("source_term") or norm_row.get("source") or ""
        tgt = norm_row.get("target_term") or norm_row.get("target") or ""
        forb = norm_row.get("forbidden_term") or norm_row.get("forbidden") or ""
        s_loc = norm_row.get("source_locale") or default_source_locale
        t_loc = norm_row.get("target_locale") or default_target_locale
        t_status = norm_row.get("target_status") or norm_row.get("status") or "preferred"
        domain = norm_row.get("domain") or ""

        if not src or (not tgt and not forb):
            continue
        terms_in: list[dict[str, str]] = [
            {"locale": s_loc, "term_text": src, "status": "preferred"}
        ]
        if tgt:
            terms_in.append({"locale": t_loc, "term_text": tgt, "status": t_status})
        if forb:
            terms_in.append({"locale": t_loc, "term_text": forb, "status": "forbidden"})

        add_concept_with_terms(
            session,
            termbase=termbase,
            domain=domain,
            definition=norm_row.get("definition", ""),
            terms_input=terms_in,
        )
        concepts_created += 1
        terms_created += len(terms_in)

    return {"concepts_imported": concepts_created, "terms_imported": terms_created}


def sanitize_csv_cell(val: str) -> str:
    """Prevent spreadsheet formula injection on CSV export (Report §11.5, §24.1)."""
    if val.startswith(_FORMULA_PREFIXES):
        return "'" + val
    return val


def export_csv_glossary(session: Session, *, termbase: Termbase) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["concept_id", "domain", "locale", "term_text", "status", "part_of_speech"])
    for c in list_termbase_concepts(session, termbase.id):
        for t in c["terms"]:
            writer.writerow(
                [
                    c["id"],
                    sanitize_csv_cell(c["domain"]),
                    t["locale"],
                    sanitize_csv_cell(t["term_text"]),
                    t["status"],
                    sanitize_csv_cell(t["part_of_speech"]),
                ]
            )
    return buf.getvalue()
