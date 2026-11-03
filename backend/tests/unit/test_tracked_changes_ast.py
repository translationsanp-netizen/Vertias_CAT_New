"""Unit tests for canonical AST-preserving tracked changes and revision diff engine."""

from __future__ import annotations

import pytest

from app.domain.diagnostics import CatDomainError
from app.domain.tags import parse_tagged_text_to_ast
from app.domain.tracked_changes import (
    apply_reject_on_pending_span,
    compute_ast_revision_diff,
    compute_ast_tracked_changes,
    remap_pending_changes_across_edit,
    tokenize_canonical_tagged_text,
)


def test_tokenize_canonical_tagged_text_preserves_dari_rtl_zwnj_and_tags() -> None:
    src = "قرارداد <g1>تدارکات دولتی</g1> <x2/> برای سال ۲۰۲۶ می‌\u200cشود."
    tokens = tokenize_canonical_tagged_text(src)
    assert "".join(t.raw for t in tokens) == src
    tag_tokens = [t for t in tokens if t.is_tag]
    assert [(t.kind, t.tag_code) for t in tag_tokens] == [
        ("tag_open", "g1"),
        ("tag_close", "g1"),
        ("tag_standalone", "x2"),
    ]


def test_compute_tracked_changes_inside_paired_tags_keeps_tags_untouched() -> None:
    before = "The <g1>quick</g1> brown <x2/> fox."
    after = "The <g1>swift</g1> red <x2/> fox."
    changes = compute_ast_tracked_changes(before, after)
    assert len(changes) == 2
    assert changes[0].change_type == "replace"
    assert changes[0].before_text == "quick"
    assert changes[0].after_text == "swift"
    assert changes[0].contains_tags is False

    assert changes[1].change_type == "replace"
    assert changes[1].before_text == "brown"
    assert changes[1].after_text == "red"
    assert changes[1].contains_tags is False

    # Rejecting change 0 alone keeps change 1 intact and preserves valid AST!
    reverted_first, delta = apply_reject_on_pending_span(
        after,
        current_token_start=changes[0].current_token_start,
        current_token_end=changes[0].current_token_end,
        before_text=changes[0].before_text,
        after_text=changes[0].after_text,
    )
    assert reverted_first == "The <g1>quick</g1> red <x2/> fox."
    ast, issues = parse_tagged_text_to_ast(reverted_first)
    assert ast is not None and not issues

    # Rejecting shifted change 1 restores exact original canonical string!
    reverted_both, _ = apply_reject_on_pending_span(
        reverted_first,
        current_token_start=changes[1].current_token_start + delta,
        current_token_end=changes[1].current_token_end + delta,
        before_text=changes[1].before_text,
        after_text=changes[1].after_text,
    )
    assert reverted_both == before


def test_relocated_or_rebounded_paired_tag_merges_into_balanced_hunk() -> None:
    # Moving <g1> boundary across words would break AST if split into two independent hunks
    before = "<g1>alpha beta</g1> gamma"
    after = "alpha <g1>beta</g1> gamma"
    changes = compute_ast_tracked_changes(before, after)
    assert len(changes) == 1
    assert changes[0].contains_tags is True

    # Relocating <g1>...</g1> across a longer unchanged sentence must merge so rejecting one side
    # never creates duplicate <g1> tags!
    before_reloc = "<g1>x</g1> unchanged middle words here"
    after_reloc = "unchanged middle words here <g1>x</g1>"
    changes_reloc = compute_ast_tracked_changes(before_reloc, after_reloc)
    assert len(changes_reloc) == 1
    assert changes_reloc[0].contains_tags is True
    reverted, _ = apply_reject_on_pending_span(
        after_reloc,
        current_token_start=changes_reloc[0].current_token_start,
        current_token_end=changes_reloc[0].current_token_end,
        before_text=changes_reloc[0].before_text,
        after_text=changes_reloc[0].after_text,
    )
    assert reverted == before_reloc


def test_tracked_deletion_zero_width_span_restores_cleanly() -> None:
    before = "گزارش <g1>سالانه</g1> فوری <x2/> ارسال شد."
    after = "گزارش <g1>سالانه</g1> <x2/> ارسال شد."
    changes = compute_ast_tracked_changes(before, after)
    assert len(changes) == 1
    assert changes[0].change_type == "delete"
    assert changes[0].current_token_start == changes[0].current_token_end

    reverted, delta = apply_reject_on_pending_span(
        after,
        current_token_start=changes[0].current_token_start,
        current_token_end=changes[0].current_token_end,
        before_text=changes[0].before_text,
        after_text=changes[0].after_text,
    )
    assert delta > 0
    assert reverted == before


def test_remap_pending_changes_across_subsequent_edit() -> None:
    r1 = "The <g1>quick</g1> brown fox."
    r2 = "The <g1>very swift</g1> brown fox."
    c_r2 = compute_ast_tracked_changes(r1, r2)
    assert len(c_r2) == 1

    # Second edit modifies "fox" -> "wolf" without touching "very swift"
    r3 = "The <g1>very swift</g1> brown wolf."
    remapped, superseded = remap_pending_changes_across_edit(
        r2,
        r3,
        [("c1", c_r2[0].current_token_start, c_r2[0].current_token_end)],
    )
    assert not superseded
    assert "c1" in remapped
    s, e = remapped["c1"]
    reverted, _ = apply_reject_on_pending_span(
        r3,
        current_token_start=s,
        current_token_end=e,
        before_text=c_r2[0].before_text,
        after_text=c_r2[0].after_text,
    )
    assert reverted == "The <g1>quick</g1> brown wolf."


def test_malformed_inline_tag_syntax_rejected_by_diff_engine() -> None:
    with pytest.raises(CatDomainError):
        compute_ast_revision_diff("Valid <g1>tag</g1>", "Broken <g1>unclosed")
