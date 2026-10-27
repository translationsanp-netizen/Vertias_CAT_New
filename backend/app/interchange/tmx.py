"""TMX 1.4b import and export with duplicate and conflict governance reporting.

Implements Report §14.5, §16.1–16.2, and Appendix A:
- Hardened XML parsing (blocks XXE / DTD entity expansion)
- Handles xml:lang and legacy lang attributes on <tuv>
- Extracts plain text across <seg> including inline <bpt>/<ept>/<ph>/<hi> content
- Detects exact duplicates vs same-source-different-target conflicts and applies
  governed conflict policy ('keep_existing' | 'overwrite_with_imported' | 'keep_both_unapproved')
"""

from __future__ import annotations

from typing import Any

from lxml import etree
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import TmEntry, TranslationMemory, utcnow
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import (
    canonicalize_bcp47,
    compute_source_hash,
    locales_compatible,
    normalize_for_matching,
)
from app.security.archive_guard import safe_xml_fromstring
from app.services.tm_service import sync_fts_entry

XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _seg_text(seg_el: etree._Element) -> str:
    """Extract human text from a TMX <seg>, omitting <bpt>/<ept>/<ph> markup codes cleanly."""
    parts: list[str] = []
    if seg_el.text:
        parts.append(seg_el.text)
    for child in seg_el:
        local = etree.QName(child).localname.lower()
        if local in {"hi", "sub"}:
            parts.append("".join(child.itertext()))
        # Skip raw native markup inside <bpt>/<ept>/<ph>/<it>, keep tail text!
        if child.tail:
            parts.append(child.tail)
    return "".join(parts).strip()


def import_tmx_bytes(
    session: Session,
    *,
    tm: TranslationMemory,
    tmx_bytes: bytes,
    conflict_policy: str = "keep_existing",
    settings: Settings,
) -> dict[str, Any]:
    if conflict_policy not in {"keep_existing", "overwrite_with_imported", "keep_both_unapproved"}:
        raise CatDomainError(
            DiagnosticErrorCode.INTERCHANGE_INVALID_FORMAT,
            f"Unsupported TMX conflict_policy '{conflict_policy}'.",
            stage=ProcessingStage.INTERCHANGE_PARSE,
        )

    root = safe_xml_fromstring(
        tmx_bytes,
        "import.tmx",
        max_bytes=settings.max_single_xml_bytes,
        max_depth=settings.max_xml_depth,
    )
    if etree.QName(root).localname.lower() != "tmx":
        raise CatDomainError(
            DiagnosticErrorCode.INTERCHANGE_INVALID_FORMAT,
            "Uploaded XML root element is not <tmx>.",
            stage=ProcessingStage.INTERCHANGE_PARSE,
        )

    body = next((c for c in root if etree.QName(c).localname.lower() == "body"), None)
    if body is None:
        raise CatDomainError(
            DiagnosticErrorCode.INTERCHANGE_INVALID_FORMAT,
            "TMX file is missing a <body> element.",
            stage=ProcessingStage.INTERCHANGE_PARSE,
        )

    total_tus = 0
    inserted = 0
    updated = 0
    exact_duplicates_skipped = 0
    locale_skipped = 0
    conflicts: list[dict[str, str]] = []

    for tu in body:
        if etree.QName(tu).localname.lower() != "tu":
            continue
        total_tus += 1
        src_seg_val: str | None = None
        tgt_seg_val: str | None = None

        for tuv in tu:
            if etree.QName(tuv).localname.lower() != "tuv":
                continue
            lang = tuv.attrib.get(XML_LANG) or tuv.attrib.get("lang") or ""
            seg_el = next((c for c in tuv if etree.QName(c).localname.lower() == "seg"), None)
            if seg_el is None or not lang:
                continue
            val = _seg_text(seg_el)
            if not val:
                continue
            if locales_compatible(lang, tm.source_locale) and src_seg_val is None:
                src_seg_val = val
            elif locales_compatible(lang, tm.target_locale) and tgt_seg_val is None:
                tgt_seg_val = val

        if not src_seg_val or not tgt_seg_val:
            locale_skipped += 1
            continue

        s_norm = normalize_for_matching(src_seg_val, tm.source_locale)
        s_hash = compute_source_hash(s_norm)

        existing = session.scalars(
            select(TmEntry).where(TmEntry.tm_id == tm.id, TmEntry.source_hash == s_hash)
        ).all()

        if not existing:
            entry = TmEntry(
                tm_id=tm.id,
                organisation_id=tm.organisation_id,
                source_locale=canonicalize_bcp47(tm.source_locale),
                target_locale=canonicalize_bcp47(tm.target_locale),
                source_text=src_seg_val,
                target_text=tgt_seg_val,
                source_plain=src_seg_val,
                target_plain=tgt_seg_val,
                source_norm=s_norm,
                source_hash=s_hash,
                context_hash=None,
                tag_signature="",
                status="approved",
                origin="tmx_import",
                provenance_json={"imported": True},
                usage_count=1,
            )
            session.add(entry)
            session.flush()
            sync_fts_entry(session, entry)
            inserted += 1
            continue

        # Check exact duplicate vs conflicting target
        if any(e.target_plain.strip() == tgt_seg_val.strip() for e in existing):
            exact_duplicates_skipped += 1
            continue

        conflicts.append(
            {
                "source": src_seg_val[:160],
                "existing_target": existing[0].target_plain[:160],
                "imported_target": tgt_seg_val[:160],
            }
        )
        if conflict_policy == "keep_existing":
            continue
        elif conflict_policy == "overwrite_with_imported":
            primary = existing[0]
            primary.target_text = tgt_seg_val
            primary.target_plain = tgt_seg_val
            primary.origin = "tmx_import"
            primary.updated_at = utcnow()
            session.flush()
            sync_fts_entry(session, primary)
            updated += 1
        elif conflict_policy == "keep_both_unapproved":
            alt = TmEntry(
                tm_id=tm.id,
                organisation_id=tm.organisation_id,
                source_locale=canonicalize_bcp47(tm.source_locale),
                target_locale=canonicalize_bcp47(tm.target_locale),
                source_text=src_seg_val,
                target_text=tgt_seg_val,
                source_plain=src_seg_val,
                target_plain=tgt_seg_val,
                source_norm=s_norm,
                source_hash=s_hash,
                context_hash=None,
                tag_signature="",
                status="unapproved",
                origin="tmx_import",
                provenance_json={"conflict_quarantined": True},
                usage_count=1,
            )
            session.add(alt)
            session.flush()
            sync_fts_entry(session, alt)
            inserted += 1

    return {
        "total_tus_read": total_tus,
        "inserted": inserted,
        "updated": updated,
        "exact_duplicates_skipped": exact_duplicates_skipped,
        "locale_mismatches_skipped": locale_skipped,
        "conflicts_detected": len(conflicts),
        "conflict_policy_applied": conflict_policy,
        "conflicts_sample": conflicts[:20],
    }


def export_tmx_bytes(session: Session, *, tm: TranslationMemory) -> bytes:
    root = etree.Element("tmx", version="1.4")
    etree.SubElement(
        root,
        "header",
        creationtool="TMU-CAT-Platform",
        creationtoolversion="1.0.0",
        datatype="PlainText",
        segtype="sentence",
        adminlang="en-US",
        srclang=tm.source_locale,
    )
    body = etree.SubElement(root, "body")
    entries = session.scalars(
        select(TmEntry)
        .where(TmEntry.tm_id == tm.id, TmEntry.status != "deprecated")
        .order_by(TmEntry.created_at.asc())
    ).all()

    for e in entries:
        tu = etree.SubElement(body, "tu", tuid=e.id)
        tuv_s = etree.SubElement(tu, "tuv")
        tuv_s.set(XML_LANG, e.source_locale)
        seg_s = etree.SubElement(tuv_s, "seg")
        seg_s.text = e.source_plain

        tuv_t = etree.SubElement(tu, "tuv")
        tuv_t.set(XML_LANG, e.target_locale)
        seg_t = etree.SubElement(tuv_t, "seg")
        seg_t.text = e.target_plain

    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)
