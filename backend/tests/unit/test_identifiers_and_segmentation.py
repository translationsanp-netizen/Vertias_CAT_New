"""Unit tests for deterministic segment identity, BCP 47 locales, and SRX segmentation."""

from __future__ import annotations

from app.domain.identifiers import (
    canonicalize_bcp47,
    compute_natural_key,
    count_words_and_chars,
    is_rtl_locale,
    locales_compatible,
    normalize_for_matching,
)
from app.domain.tags import parse_tagged_text_to_ast
from app.segmentation.srx_segmenter import segment_paragraph_tagged


def test_bcp47_rtl_and_dari_pashto_handling() -> None:
    assert canonicalize_bcp47("ps_af") == "ps-AF"
    assert canonicalize_bcp47("fa-af") == "fa-AF"
    assert canonicalize_bcp47("prs") == "prs"
    assert is_rtl_locale("ps-AF") is True
    assert is_rtl_locale("fa-AF") is True
    assert is_rtl_locale("prs-AF") is True
    assert is_rtl_locale("ar-SA") is True
    assert is_rtl_locale("en-US") is False
    assert locales_compatible("fa-AF", "prs") is True
    assert locales_compatible("ps-AF", "ps") is True
    assert locales_compatible("ps-AF", "fa-AF") is False


def test_arabic_persian_pashto_normalization_preserves_meaning() -> None:
    arabic_variant = "كتاب\u200cهاي رسمي ۱۲۳"
    persian_variant = "کتاب های رسمی 123"
    assert normalize_for_matching(arabic_variant, "fa-AF") == normalize_for_matching(persian_variant, "fa-AF")
    # Different numbers must NEVER produce identical normalized string
    assert normalize_for_matching("کتاب 123", "fa-AF") != normalize_for_matching("کتاب 456", "fa-AF")


def test_natural_key_is_deterministic_and_version_sensitive() -> None:
    k1 = compute_natural_key("word/document.xml", "body/tbl[0]/tr[1]/tc[0]/p[0]", 0, "srx-default-v1")
    k2 = compute_natural_key("word/document.xml", "body/tbl[0]/tr[1]/tc[0]/p[0]", 0, "srx-default-v1")
    k_diff_ord = compute_natural_key("word/document.xml", "body/tbl[0]/tr[1]/tc[0]/p[0]", 1, "srx-default-v1")
    k_diff_ver = compute_natural_key("word/document.xml", "body/tbl[0]/tr[1]/tc[0]/p[0]", 0, "srx-default-v2")
    assert k1 == k2
    assert k1 != k_diff_ord
    assert k1 != k_diff_ver


def test_srx_segmentation_protects_abbreviations_decimals_urls_and_splits_sentences() -> None:
    para = (
        "Dr. Smith paid <g1><ph1/></g1> (approx. 3.14% fee) via https://portal.example.org/pay. "
        "Please retain your receipt!"
    )
    pieces = segment_paragraph_tagged(para, locale="en-US")
    assert len(pieces) == 2
    assert pieces[0].tagged_text == (
        "Dr. Smith paid <g1><ph1/></g1> (approx. 3.14% fee) via https://portal.example.org/pay."
    )
    assert pieces[0].following_glue == " "
    assert pieces[1].tagged_text == "Please retain your receipt!"

    # Regression check: URLs with internal dots/versions + trailing period
    url_para = "See https://docs.example.org/v1.2/spec.html. Next step begins."
    url_pieces = segment_paragraph_tagged(url_para, locale="en-US")
    assert [p.tagged_text for p in url_pieces] == [
        "See https://docs.example.org/v1.2/spec.html.",
        "Next step begins.",
    ]


def test_srx_segmentation_handles_pashto_dari_and_cjk_punctuation() -> None:
    multi = "قرارداد رسمی باید امضا شود۔ آیا شرایط تایید است؟ 東京支社も承認済み。次のステップに進みます。"
    pieces = segment_paragraph_tagged(multi, locale="fa-AF")
    assert [p.tagged_text for p in pieces] == [
        "قرارداد رسمی باید امضا شود۔",
        "آیا شرایط تایید است؟",
        "東京支社も承認済み。",
        "次のステップに進みます。",
    ]


def test_srx_segmentation_balances_formatting_span_across_sentence_boundary() -> None:
    spanned = "<g1>First bold sentence. Second bold sentence.</g1>"
    pieces = segment_paragraph_tagged(spanned, locale="en-US")
    assert len(pieces) == 2
    assert pieces[0].tagged_text == "<g1>First bold sentence.</g1>"
    assert pieces[1].tagged_text == "<g1>Second bold sentence.</g1>"
    for piece in pieces:
        ast, issues = parse_tagged_text_to_ast(piece.tagged_text)
        assert ast is not None and issues == []


def test_word_and_char_counts_across_scripts() -> None:
    w_en, c_en = count_words_and_chars("Payment is due in 30 days.")
    assert w_en == 6 and c_en == 26
    w_cjk, _ = count_words_and_chars("東京支社")
    assert w_cjk == 4
