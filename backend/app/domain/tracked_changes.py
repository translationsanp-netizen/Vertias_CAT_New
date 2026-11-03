"""Canonical AST-preserving tracked changes and revision diff engine.

Implements Release 2 Increment 2 (Report §17.1, §20.2):
- Operates exclusively on canonical inline tag AST streams (<gN>...</gN>, <xN/>, <phN/>),
  NEVER converting structured document content into lossy plain text.
- Preserves paired tag balance and tag-code uniqueness across every individual diff hunk so
  accepting or rejecting ANY subset of tracked changes always yields a valid canonical AST.
- Preserves Unicode RTL scripts (Dari/Pashto/Arabic), ZWNJ (\u200c), numbers, and whitespace
  losslessly.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.tags import (
    AstNode,
    AstPairNode,
    AstStandaloneNode,
    AstTextNode,
    TagSpec,
    parse_tagged_text_to_ast,
    render_plain_text,
)

# Keeps whitespace runs, word runs (including Arabic/Persian/Dari/Pashto + ZWNJ/ZWJ), and
# individual punctuation/symbols lossless so "".join(tokens) == original text identically.
_TEXT_RUN_RE = re.compile(
    r"\s+|[\w\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\u200c\u200d]+|[^\s\w\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\u200c\u200d]",
    re.UNICODE,
)


@dataclass(frozen=True, slots=True)
class CanonicalDiffToken:
    """Indivisible token in a canonical segment's tagged AST stream."""

    kind: str  # 'text' | 'tag_open' | 'tag_close' | 'tag_standalone'
    raw: str
    tag_code: str | None = None

    @property
    def is_tag(self) -> bool:
        return self.kind != "text"


@dataclass(frozen=True, slots=True)
class ComputedTrackedChange:
    """A single AST-balanced change hunk between two canonical segment states."""

    change_order: int
    change_type: str  # 'insert' | 'delete' | 'replace'
    before_text: str
    after_text: str
    before_plain: str
    after_plain: str
    context_before: str
    context_after: str
    base_token_start: int
    base_token_end: int
    current_token_start: int
    current_token_end: int
    contains_tags: bool


@dataclass(frozen=True, slots=True)
class RevisionDiffSpan:
    """Structured span for comparing any two segment revisions."""

    op: str  # 'equal' | 'insert' | 'delete' | 'replace'
    before_text: str
    after_text: str
    before_plain: str
    after_plain: str
    contains_tags: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "op": self.op,
            "before_text": self.before_text,
            "after_text": self.after_text,
            "before_plain": self.before_plain,
            "after_plain": self.after_plain,
            "contains_tags": self.contains_tags,
        }


def _emit_ast_tokens(nodes: list[AstNode], out: list[CanonicalDiffToken]) -> None:
    for node in nodes:
        if isinstance(node, AstTextNode):
            for match in _TEXT_RUN_RE.finditer(node.text):
                out.append(CanonicalDiffToken(kind="text", raw=match.group(0), tag_code=None))
        elif isinstance(node, AstStandaloneNode):
            out.append(
                CanonicalDiffToken(
                    kind="tag_standalone",
                    raw=f"<{node.tag_code}/>",
                    tag_code=node.tag_code,
                )
            )
        elif isinstance(node, AstPairNode):
            out.append(
                CanonicalDiffToken(
                    kind="tag_open",
                    raw=f"<{node.tag_code}>",
                    tag_code=node.tag_code,
                )
            )
            _emit_ast_tokens(node.children, out)
            out.append(
                CanonicalDiffToken(
                    kind="tag_close",
                    raw=f"</{node.tag_code}>",
                    tag_code=node.tag_code,
                )
            )


def _parse_ast_or_raise(tagged_text: str) -> list[AstNode]:
    if not tagged_text:
        return []
    ast, issues = parse_tagged_text_to_ast(tagged_text)
    if ast is None or issues:
        msg = "; ".join(iss.message for iss in issues) or "Malformed inline tag syntax."
        raise CatDomainError(
            DiagnosticErrorCode.TAG_SYNTAX_INVALID,
            msg,
            stage=ProcessingStage.QA_GATE,
            http_status=422,
        )
    return ast


def tokenize_canonical_tagged_text(tagged_text: str) -> list[CanonicalDiffToken]:
    """Parse canonical tagged text via the tag AST and emit lossless atomic tokens."""
    if not tagged_text:
        return []
    ast = _parse_ast_or_raise(tagged_text)
    tokens: list[CanonicalDiffToken] = []
    _emit_ast_tokens(ast, tokens)
    return tokens


def render_fragment_plain(
    tagged_fragment: str,
    tag_lookup: dict[str, TagSpec] | None = None,
) -> str:
    """Render plain text from a balanced canonical tagged fragment."""
    if not tagged_fragment:
        return ""
    _parse_ast_or_raise(tagged_fragment)
    return render_plain_text(tagged_fragment, tag_lookup)


def _is_balanced_ast_slice(tokens: list[CanonicalDiffToken], start: int, end: int) -> bool:
    if start >= end:
        return True
    raw = "".join(t.raw for t in tokens[start:end])
    ast, issues = parse_tagged_text_to_ast(raw)
    return ast is not None and len(issues) == 0


def _slice_tag_codes(tokens: list[CanonicalDiffToken], start: int, end: int) -> set[str]:
    return {t.tag_code for t in tokens[start:end] if t.tag_code is not None}


def _build_balanced_opcodes(
    a_tokens: list[CanonicalDiffToken],
    b_tokens: list[CanonicalDiffToken],
) -> list[tuple[str, int, int, int, int]]:
    """Compute SequenceMatcher opcodes and merge spans as needed to preserve AST tag invariants.

    Guarantees:
    1. Every non-equal hunk has balanced AST slices in both `a_tokens` and `b_tokens`.
    2. No tag_code appears across multiple separate non-equal hunks (preventing duplicate-tag
       violations when accepting/rejecting relocated tags independently).
    """
    a_raw = [t.raw for t in a_tokens]
    b_raw = [t.raw for t in b_tokens]
    raw_ops = list(SequenceMatcher(a=a_raw, b=b_raw, autojunk=False).get_opcodes())
    if not raw_ops:
        return []

    ops: list[list[Any]] = [[tag, i1, i2, j1, j2] for tag, i1, i2, j1, j2 in raw_ops]

    def _merge_range(idx_start: int, idx_end: int) -> None:
        i1 = ops[idx_start][1]
        i2 = ops[idx_end][2]
        j1 = ops[idx_start][3]
        j2 = ops[idx_end][4]
        if i1 == i2 and j1 == j2:
            tag = "equal"
        elif i1 == i2:
            tag = "insert"
        elif j1 == j2:
            tag = "delete"
        elif a_raw[i1:i2] == b_raw[j1:j2]:
            tag = "equal"
        else:
            tag = "replace"
        ops[idx_start : idx_end + 1] = [[tag, i1, i2, j1, j2]]

    changed = True
    while changed:
        changed = False

        # Step 1: Ensure every non-equal hunk is AST-balanced in both `a` and `b`.
        for idx, (tag, i1, i2, j1, j2) in enumerate(ops):
            if tag == "equal":
                continue
            a_ok = _is_balanced_ast_slice(a_tokens, i1, i2)
            b_ok = _is_balanced_ast_slice(b_tokens, j1, j2)
            if a_ok and b_ok:
                continue

            # Expand outward until balanced (bounded by [0, len(ops)-1] which is the whole AST).
            left = idx
            right = idx
            while not (
                _is_balanced_ast_slice(a_tokens, ops[left][1], ops[right][2])
                and _is_balanced_ast_slice(b_tokens, ops[left][3], ops[right][4])
            ):
                # Prefer expanding toward the side that holds the matching open/close tag
                unbalanced_codes = _slice_tag_codes(
                    a_tokens, ops[left][1], ops[right][2]
                ) | _slice_tag_codes(b_tokens, ops[left][3], ops[right][4])
                expanded_side = False
                if left > 0:
                    prev_codes = _slice_tag_codes(
                        a_tokens, ops[left - 1][1], ops[left - 1][2]
                    ) | _slice_tag_codes(b_tokens, ops[left - 1][3], ops[left - 1][4])
                    if prev_codes & unbalanced_codes:
                        left -= 1
                        expanded_side = True
                if right + 1 < len(ops):
                    next_codes = _slice_tag_codes(
                        a_tokens, ops[right + 1][1], ops[right + 1][2]
                    ) | _slice_tag_codes(b_tokens, ops[right + 1][3], ops[right + 1][4])
                    if next_codes & unbalanced_codes:
                        right += 1
                        expanded_side = True
                if not expanded_side:
                    if left > 0:
                        left -= 1
                    elif right + 1 < len(ops):
                        right += 1
                    else:
                        break

            _merge_range(left, right)
            changed = True
            break

        if changed:
            continue

        # Step 2: Merge relocated tags that span multiple non-equal hunks so independent
        # accept/reject never duplicates an inline tag_code.
        first_hunk_by_code: dict[str, int] = {}
        last_hunk_by_code: dict[str, int] = {}
        for idx, (tag, i1, i2, j1, j2) in enumerate(ops):
            if tag == "equal":
                continue
            codes = _slice_tag_codes(a_tokens, i1, i2) | _slice_tag_codes(b_tokens, j1, j2)
            for code in codes:
                first_hunk_by_code.setdefault(code, idx)
                last_hunk_by_code[code] = idx

        for code, first_idx in first_hunk_by_code.items():
            last_idx = last_hunk_by_code[code]
            if last_idx > first_idx:
                _merge_range(first_idx, last_idx)
                changed = True
                break

        if changed:
            continue

        # Step 3: Coalesce adjacent non-equal phrase edits separated solely by whitespace
        # so multi-word replacements appear as one clean linguistic hunk rather than
        # splitting on accidental spaces.
        for idx in range(len(ops) - 2):
            if ops[idx][0] != "equal" and ops[idx + 1][0] == "equal" and ops[idx + 2][0] != "equal":
                eq_i1, eq_i2 = ops[idx + 1][1], ops[idx + 1][2]
                if eq_i1 < eq_i2 and all(
                    (not tok.is_tag) and tok.raw.isspace() for tok in a_tokens[eq_i1:eq_i2]
                ):
                    _merge_range(idx, idx + 2)
                    changed = True
                    break

    return [(str(t), int(i1), int(i2), int(j1), int(j2)) for t, i1, i2, j1, j2 in ops]


def compute_ast_tracked_changes(
    before_text: str,
    after_text: str,
    *,
    tag_lookup: dict[str, TagSpec] | None = None,
    context_chars: int = 32,
) -> list[ComputedTrackedChange]:
    """Compute granular AST-safe tracked change hunks from `before_text` to `after_text`."""
    if before_text == after_text:
        return []

    a_tokens = tokenize_canonical_tagged_text(before_text)
    b_tokens = tokenize_canonical_tagged_text(after_text)
    opcodes = _build_balanced_opcodes(a_tokens, b_tokens)

    changes: list[ComputedTrackedChange] = []
    order = 0
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            continue
        before_frag = "".join(t.raw for t in a_tokens[i1:i2])
        after_frag = "".join(t.raw for t in b_tokens[j1:j2])
        ctx_before_raw = "".join(t.raw for t in b_tokens[max(0, j1 - 8) : j1])
        ctx_after_raw = "".join(t.raw for t in b_tokens[j2 : min(len(b_tokens), j2 + 8)])
        contains_tags = any(t.is_tag for t in a_tokens[i1:i2]) or any(
            t.is_tag for t in b_tokens[j1:j2]
        )

        changes.append(
            ComputedTrackedChange(
                change_order=order,
                change_type=tag,
                before_text=before_frag,
                after_text=after_frag,
                before_plain=render_fragment_plain(before_frag, tag_lookup),
                after_plain=render_fragment_plain(after_frag, tag_lookup),
                context_before=ctx_before_raw[-context_chars:],
                context_after=ctx_after_raw[:context_chars],
                base_token_start=i1,
                base_token_end=i2,
                current_token_start=j1,
                current_token_end=j2,
                contains_tags=contains_tags,
            )
        )
        order += 1

    return changes


def compute_ast_revision_diff(
    before_text: str,
    after_text: str,
    *,
    tag_lookup: dict[str, TagSpec] | None = None,
) -> dict[str, Any]:
    """Compare any two canonical segment revisions and return structured AST-safe diff spans."""
    a_tokens = tokenize_canonical_tagged_text(before_text)
    b_tokens = tokenize_canonical_tagged_text(after_text)
    opcodes = _build_balanced_opcodes(a_tokens, b_tokens)

    spans: list[RevisionDiffSpan] = []
    insertions = 0
    deletions = 0
    replacements = 0
    tags_changed = False

    for tag, i1, i2, j1, j2 in opcodes:
        before_frag = "".join(t.raw for t in a_tokens[i1:i2])
        after_frag = "".join(t.raw for t in b_tokens[j1:j2])
        has_tags = any(t.is_tag for t in a_tokens[i1:i2]) or any(
            t.is_tag for t in b_tokens[j1:j2]
        )
        if tag != "equal":
            if tag == "insert":
                insertions += 1
            elif tag == "delete":
                deletions += 1
            elif tag == "replace":
                replacements += 1
            if has_tags:
                tags_changed = True

        spans.append(
            RevisionDiffSpan(
                op=tag,
                before_text=before_frag,
                after_text=after_frag,
                before_plain=(
                    render_plain_text(before_frag, tag_lookup)
                    if tag == "equal"
                    else render_fragment_plain(before_frag, tag_lookup)
                ),
                after_plain=(
                    render_plain_text(after_frag, tag_lookup)
                    if tag == "equal"
                    else render_fragment_plain(after_frag, tag_lookup)
                ),
                contains_tags=has_tags,
            )
        )

    return {
        "identical": before_text == after_text,
        "spans": [s.to_dict() for s in spans],
        "summary": {
            "insertions": insertions,
            "deletions": deletions,
            "replacements": replacements,
            "total_changes": insertions + deletions + replacements,
            "tags_changed": tags_changed,
        },
    }


def apply_reject_on_pending_span(
    current_target_text: str,
    *,
    current_token_start: int,
    current_token_end: int,
    before_text: str,
    after_text: str,
) -> tuple[str, int]:
    """Revert a single pending tracked change in `current_target_text` back to `before_text`.

    Returns `(reconstructed_canonical_target, token_delta)` where `token_delta` is the shift
    to apply to any subsequent pending changes (`current_token_start >= current_token_end`).
    """
    cur_tokens = tokenize_canonical_tagged_text(current_target_text)
    before_tokens = tokenize_canonical_tagged_text(before_text)

    if current_token_start < 0 or current_token_end > len(cur_tokens) or current_token_start > current_token_end:
        raise ValueError(
            f"Pending change token span [{current_token_start}, {current_token_end}) "
            f"out of bounds for segment token length {len(cur_tokens)}."
        )

    actual_after = "".join(t.raw for t in cur_tokens[current_token_start:current_token_end])
    if actual_after != after_text:
        raise ValueError(
            f"Pending change token span mismatch: expected {after_text!r}, found {actual_after!r}."
        )

    new_tokens = (
        cur_tokens[:current_token_start]
        + before_tokens
        + cur_tokens[current_token_end:]
    )
    reconstructed = "".join(t.raw for t in new_tokens)
    _parse_ast_or_raise(reconstructed)
    delta = len(before_tokens) - (current_token_end - current_token_start)
    return reconstructed, delta


def remap_pending_changes_across_edit(
    old_target_text: str,
    new_target_text: str,
    pending_spans: list[tuple[str, int, int]],
) -> tuple[dict[str, tuple[int, int]], set[str]]:
    """Map existing pending change `(id, start, end)` spans across a subsequent edit.

    - Pending changes inside untouched `equal` token blocks have their `(start, end)` indices
      shifted deterministically to match `new_target_text`.
    - Pending changes whose tokens were directly overwritten by the new edit are returned in
      `superseded_ids` so their historical record is closed cleanly without corrupting offsets.
    """
    if not pending_spans:
        return {}, set()
    if old_target_text == new_target_text:
        return {cid: (s, e) for cid, s, e in pending_spans}, set()

    a_tokens = tokenize_canonical_tagged_text(old_target_text)
    b_tokens = tokenize_canonical_tagged_text(new_target_text)
    opcodes = _build_balanced_opcodes(a_tokens, b_tokens)

    remapped: dict[str, tuple[int, int]] = {}
    superseded: set[str] = set()

    for cid, start, end in pending_spans:
        matched_equal = False
        for tag, i1, i2, j1, _j2 in opcodes:
            if tag != "equal":
                continue
            # Strictly inside (or at non-boundary interior of) an equal span:
            # For non-empty spans [start, end), require i1 <= start and end <= i2.
            # For zero-width delete markers [start, start), require i1 < start < i2
            # (or start == 0 == i1 == j1, or start == len(a_tokens) == i2 and j2 == len(b_tokens)).
            if start < end:
                if i1 <= start and end <= i2:
                    offset = j1 - i1
                    remapped[cid] = (start + offset, end + offset)
                    matched_equal = True
                    break
            else:
                at_very_start = start == 0 and i1 == 0 and j1 == 0 and i2 > 0
                at_very_end = (
                    start == len(a_tokens)
                    and i2 == len(a_tokens)
                    and _j2 == len(b_tokens)
                    and i1 < i2
                )
                if (i1 < start < i2) or at_very_start or at_very_end:
                    offset = j1 - i1
                    remapped[cid] = (start + offset, start + offset)
                    matched_equal = True
                    break
        if not matched_equal:
            superseded.add(cid)

    return remapped, superseded
