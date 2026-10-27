"""Gold corpus DOCX round-trip fidelity tests verified with OPC validator + independent python-docx."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import docx
from lxml import etree

from app.config import Settings
from app.filters.docx.constants import MC_NS, W_NS, WPS_NS
from app.filters.docx.exporter import NodeExportInput, reconstruct_docx_package
from app.filters.docx.parser import parse_docx_package
from tests.fixtures.corpus_builder import (
    build_comprehensive_gold_docx,
    build_tracked_changes_and_chart_warning_docx,
)


def test_noop_roundtrip_preserves_every_part_byte_for_byte(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    src_path = build_comprehensive_gold_docx(tmp_path / "gold.docx")

    parsed = parse_docx_package(
        src_path,
        "gold.docx",
        source_locale="en-US",
        settings=settings,
    )
    assert set(parsed.stats["stories_extracted"]) == {"body", "comment", "footer", "footnote", "header"}

    # Export with revision_no = 0 on all segments (no-op round trip)
    export_inputs = [
        NodeExportInput(
            node_id=f"nd-{nd.order_index}",
            part_name=nd.part_name,
            structural_path=nd.structural_path,
            locator_json=nd.locator_json,
            segments=[(s.ordinal_in_node, 0, s.source_text, "") for s in nd.segments],
        )
        for nd in parsed.nodes
    ]
    summary = reconstruct_docx_package(
        src_path,
        export_inputs,
        target_locale="fr-FR",
        settings=settings,
    )
    assert summary.modified_parts == []
    assert summary.validation_report["valid"] is True

    # Every single part in the ZIP must be 100% byte-identical on no-op round trip (Report Appendix A)
    with zipfile.ZipFile(src_path, "r") as z_orig, zipfile.ZipFile(
        io.BytesIO(summary.docx_bytes), "r"
    ) as z_exp:
        assert set(z_orig.namelist()) == set(z_exp.namelist())
        for name in z_orig.namelist():
            assert z_orig.read(name) == z_exp.read(name), f"Byte mismatch in {name}"


def test_translated_and_tag_reordered_docx_roundtrip_opened_in_independent_reader(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    src_path = build_comprehensive_gold_docx(tmp_path / "gold_translate.docx")

    parsed = parse_docx_package(
        src_path,
        "gold_translate.docx",
        source_locale="en-US",
        settings=settings,
    )

    # Translate body, header, footer (moving <x1/> & <x2/> PAGE/NUMPAGES fields!),
    # footnote, comment, table cells, textbox, and REORDER inline <g> tags & <ph> placeholder!
    translations_by_plain_prefix: dict[str, str] = {
        "Service Level Agreement": "Accord de Niveau de Service",
        "Dr. Smith confirmed payment": (
            # Deliberately reorder bold+italic <g2>, hyperlink <g3>, superscript <g4>, and <g1><ph1/></g1>!
            "Le portail <g3>portail de paiement en ligne</g3><g4>[1]</g4> exige le paiement de "
            "<g1><ph1/></g1> sous <g2>30 jours ouvrables</g2> (Dr. Smith, 3.14%)."
        ),
        "Please retain your receipt": "Veuillez conserver votre reçu pour vérification.",
        "Verify identity documents": "Vérifier les pièces d'identité avant soumission.",
        "Submit signed compliance": "Soumettre la déclaration de conformité signée.",
        "Schedule A": "Annexe A — Jalons des livrables",
        "Phase 1 Review": "Revue de la Phase 1",
        "Sub-item Alpha": "Sous-élément Alpha",
        "Authorized seal:": " Sceau autorisé : <x1/> vérifié par le greffier.",
        "All disputes are governed": "Tous les litiges sont régis par la loi statutaire<x1/>.",
        "Urgent deadline notice": "Avis d'échéance urgente dans la zone de texte.",
        "Official Translation Notice": "Avis de Traduction Officielle — Confidentiel",
        "Page ": "Page <x1/> sur <x2/>",
        "See Article 14": "Voir l'article 14 du Code de commerce.",
        "Verify local terminology": "Vérifier la terminologie locale avec le réviseur.",
    }

    export_inputs: list[NodeExportInput] = []
    translated_count = 0
    for nd in parsed.nodes:
        seg_tuples: list[tuple[int, int, str, str]] = []
        for s in nd.segments:
            matched_target = ""
            for prefix, tgt in translations_by_plain_prefix.items():
                if s.source_plain.strip().startswith(prefix.strip()):
                    matched_target = tgt
                    break
            if matched_target:
                seg_tuples.append((s.ordinal_in_node, 1, s.source_text, matched_target))
                translated_count += 1
            else:
                seg_tuples.append((s.ordinal_in_node, 0, s.source_text, ""))
        export_inputs.append(
            NodeExportInput(
                node_id=f"nd-{nd.order_index}",
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=seg_tuples,
            )
        )

    assert translated_count >= 14

    summary = reconstruct_docx_package(
        src_path,
        export_inputs,
        target_locale="fr-FR",
        settings=settings,
    )
    assert summary.validation_report["valid"] is True

    # Verify untouched binary & style parts are 100% byte-identical
    with zipfile.ZipFile(src_path, "r") as z_orig, zipfile.ZipFile(
        io.BytesIO(summary.docx_bytes), "r"
    ) as z_exp:
        for untouched in ["word/styles.xml", "word/media/image1.png", "_rels/.rels", "[Content_Types].xml"]:
            if untouched in z_orig.namelist():
                assert z_orig.read(untouched) == z_exp.read(untouched)

        # Verify protected PAGE and NUMPAGES field instructions survived untouched in footer!
        ftr_xml = z_exp.read("word/footer1.xml").decode("utf-8")
        assert "PAGE" in ftr_xml and "NUMPAGES" in ftr_xml and "sur" in ftr_xml

        # Verify bookmark _Toc_SLA_Main, commentRangeStart/End, footnoteReference id="2", and textbox survived!
        doc_root = etree.fromstring(z_exp.read("word/document.xml"))
        bookmarks = [
            el.attrib.get(f"{{{W_NS}}}name")
            for el in doc_root.iter(f"{{{W_NS}}}bookmarkStart")
        ]
        assert "_Toc_SLA_Main" in bookmarks
        assert list(doc_root.iter(f"{{{W_NS}}}commentRangeStart")) != []
        assert list(doc_root.iter(f"{{{W_NS}}}commentRangeEnd")) != []
        fn_refs = [
            el.attrib.get(f"{{{W_NS}}}id")
            for el in doc_root.iter(f"{{{W_NS}}}footnoteReference")
        ]
        assert "2" in fn_refs

        # Verify BOTH DrawingML Choice AND VML Fallback textboxes received the translated text!
        txbx_texts = [
            "".join(t.text or "" for t in txbx.iter(f"{{{W_NS}}}t"))
            for txbx in doc_root.iter(f"{{{W_NS}}}txbxContent")
        ]
        assert len(txbx_texts) == 2
        assert all("Avis d'échéance urgente" in txt for txt in txbx_texts)

        # Verify footnotes.xml and comments.xml contain translated text while preserving separator footnotes
        fn_xml = z_exp.read("word/footnotes.xml").decode("utf-8")
        assert "Voir l'article 14" in fn_xml
        assert 'type="separator"' in fn_xml

        cm_xml = z_exp.read("word/comments.xml").decode("utf-8")
        assert "Vérifier la terminologie locale" in cm_xml

    # Open the reconstructed .docx in an INDEPENDENT OOXML reader (python-docx) and inspect formatting!
    reopened = docx.Document(io.BytesIO(summary.docx_bytes))
    para_texts = [p.text for p in reopened.paragraphs]
    assert "Accord de Niveau de Service" in para_texts
    assert any("{amount}" in t and "30 jours ouvrables" in t for t in para_texts)
    assert any("Sceau autorisé" in t for t in para_texts)

    # Verify bold+italic+color survived on reordered "30 jours ouvrables" run!
    rich_p = next(p for p in reopened.paragraphs if "30 jours ouvrables" in p.text)
    days_run = next(r for r in rich_p.runs if "30 jours ouvrables" in r.text)
    assert days_run.bold is True
    assert days_run.italic is True
    assert str(days_run.font.color.rgb) == "C00000"

    # Verify hyperlink relationship URL survived on reordered <g3>!
    hyperlinks = rich_p._p.findall(f".//{{{W_NS}}}hyperlink")
    assert len(hyperlinks) == 1
    hl_rid = hyperlinks[0].attrib[f"{{http://schemas.openxmlformats.org/officeDocument/2006/relationships}}id"]
    assert reopened.part.rels[hl_rid].target_ref == "https://portal.example.org/pay"

    # Verify table merged cell & nested table cell translations via python-docx
    tbl = reopened.tables[0]
    assert "Annexe A" in tbl.cell(0, 0).text
    assert "Revue de la Phase 1" in tbl.cell(1, 0).text
    assert "Sous-élément Alpha" in tbl.cell(2, 1).tables[0].cell(0, 0).text

    # Verify header via python-docx
    assert "Avis de Traduction Officielle" in reopened.sections[0].header.paragraphs[0].text


def test_rtl_pashto_dari_export_sets_bidi_and_preserves_warnings(tmp_path: Path) -> None:
    settings = Settings(storage_root=tmp_path / "store")
    src_path = build_tracked_changes_and_chart_warning_docx(tmp_path / "warn_rtl.docx")

    parsed = parse_docx_package(
        src_path,
        "warn_rtl.docx",
        source_locale="en-US",
        settings=settings,
    )
    warn_codes = {w["code"] for w in parsed.warnings}
    assert "UNTRANSLATED_EMBEDDED_CHART" in warn_codes
    assert "TRACKED_CHANGES_PRESENT" in warn_codes
    assert "OMML_EQUATION_PROTECTED" in warn_codes

    # Verify deleted <w:delText> ("500 USD") was NOT extracted into source segments, while <w:ins> ("750 USD") WAS!
    all_plain = " ".join(s.source_plain for nd in parsed.nodes for s in nd.segments)
    assert "500 USD" not in all_plain
    assert "750 USD" in all_plain

    # Translate into Dari (fa-AF, RTL) keeping <x1/> math equation intact
    export_inputs: list[NodeExportInput] = []
    for nd in parsed.nodes:
        seg_tuples = []
        for s in nd.segments:
            if "750 USD" in s.source_plain:
                seg_tuples.append((s.ordinal_in_node, 1, s.source_text, "فیس معیاری ۷۵۰ دالر <x1/> می‌باشد."))
            else:
                seg_tuples.append((s.ordinal_in_node, 1, s.source_text, "ماده اول قرارداد رسمی."))
        export_inputs.append(
            NodeExportInput(
                node_id=f"nd-{nd.order_index}",
                part_name=nd.part_name,
                structural_path=nd.structural_path,
                locator_json=nd.locator_json,
                segments=seg_tuples,
            )
        )

    summary = reconstruct_docx_package(
        src_path,
        export_inputs,
        target_locale="fa-AF",
        settings=settings,
    )
    assert summary.validation_report["valid"] is True
    with zipfile.ZipFile(io.BytesIO(summary.docx_bytes), "r") as z_exp:
        doc_root = etree.fromstring(z_exp.read("word/document.xml"))
        # RTL <w:bidi/> set on translated paragraphs and OMML equation preserved!
        assert list(doc_root.iter(f"{{{W_NS}}}bidi")) != []
        assert "E=mc^2" in etree.tostring(doc_root, encoding="unicode")
