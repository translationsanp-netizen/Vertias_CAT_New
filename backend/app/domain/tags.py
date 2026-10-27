"""Canonical inline tag model, AST parser, plain-text stripper, and tag validator.

Implements Report §12.3, §13.2–13.4, §29.4–29.5, and §29.10:
- Paired formatting/link tags: <g1>...</g1>
- Standalone non-text tags:    <x1/>
- Protected placeholders:      <ph1/>
- Validates balanced pairs, legal nesting (rejects <g1><g2></g1></g2>),
  allowed tag IDs, standalone/placeholder counts, and malformed angle-bracket syntax.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Matches valid canonical CAT tags OR stray angle-bracket sequences looking like broken tags
_VALID_TAG_RE = re.compile(r"<(/?)(g\d+|x\d+|ph\d+)(\s*/?)>")
_BROKEN_TAG_LIKE_RE = re.compile(r"</?(?:g|x|ph)\d*[^>]*>|<(?:/?(?:g|x|ph)\b)[^>]*", re.IGNORECASE)


@dataclass(frozen=True)
class TagSpec:
    tag_code: str          # e.g. "g1", "x2", "ph3"
    kind: str              # "open" | "close" | "standalone" | "placeholder" | "structure"
    pair_code: str | None  # "g1" for open/close pairs
    display_label: str     # e.g. "bold", "link", "br", "{amount}"
    native_ref: dict[str, Any]
    protected_text: str | None = None


@dataclass(frozen=True)
class AstTextNode:
    text: str


@dataclass(frozen=True)
class AstStandaloneNode:
    tag_code: str
    kind: str  # "standalone" | "placeholder"


@dataclass(frozen=True)
class AstPairNode:
    tag_code: str
    children: list["AstNode"]


AstNode = AstTextNode | AstStandaloneNode | AstPairNode


@dataclass(frozen=True)
class TagValidationIssue:
    rule_id: str
    severity: str  # "error" | "warning"
    message: str
    tag_code: str | None = None


def parse_tagged_text_to_ast(text: str) -> tuple[list[AstNode] | None, list[TagValidationIssue]]:
    """Parse canonical tagged string into a properly nested AST or return syntax/nesting issues."""
    issues: list[TagValidationIssue] = []
    root_children: list[AstNode] = []
    stack: list[tuple[str, list[AstNode]]] = []

    pos = 0
    for match in _VALID_TAG_RE.finditer(text):
        start, end = match.span()
        if start > pos:
            between = text[pos:start]
            if _BROKEN_TAG_LIKE_RE.search(between):
                issues.append(
                    TagValidationIssue(
                        rule_id="tag.malformed_syntax",
                        severity="error",
                        message=f"Malformed inline tag syntax near '{between[:32]}'.",
                    )
                )
            target_list = stack[-1][1] if stack else root_children
            target_list.append(AstTextNode(text=between))

        slash_prefix, code, slash_suffix = match.group(1), match.group(2), match.group(3).strip()
        prefix_alpha = re.match(r"[a-z]+", code).group(0)  # type: ignore[union-attr]

        if prefix_alpha == "g":
            if slash_prefix == "/" and slash_suffix == "/":
                issues.append(
                    TagValidationIssue(
                        rule_id="tag.malformed_syntax",
                        severity="error",
                        message=f"Invalid self-closing closing tag '</{code}/>'.",
                        tag_code=code,
                    )
                )
            elif slash_prefix == "":
                if slash_suffix == "/":
                    issues.append(
                        TagValidationIssue(
                            rule_id="tag.malformed_syntax",
                            severity="error",
                            message=f"Paired formatting tag '<{code}>' cannot be self-closing.",
                            tag_code=code,
                        )
                    )
                else:
                    stack.append((code, []))
            else:
                # Closing </gN>
                if not stack:
                    issues.append(
                        TagValidationIssue(
                            rule_id="tag.unopened_close",
                            severity="error",
                            message=f"Closing tag '</{code}>' has no matching opening tag '<{code}>'.",
                            tag_code=code,
                        )
                    )
                elif stack[-1][0] != code:
                    open_codes = [c for c, _ in stack]
                    if code in open_codes:
                        issues.append(
                            TagValidationIssue(
                                rule_id="tag.crossed_nesting",
                                severity="error",
                                message=(
                                    f"Crossed inline tag nesting: encountered '</{code}>' "
                                    f"before closing '<{stack[-1][0]}>'."
                                ),
                                tag_code=code,
                            )
                        )
                    else:
                        issues.append(
                            TagValidationIssue(
                                rule_id="tag.unopened_close",
                                severity="error",
                                message=f"Closing tag '</{code}>' has no matching opening tag '<{code}>'.",
                                tag_code=code,
                            )
                        )
                else:
                    closed_code, children = stack.pop()
                    node = AstPairNode(tag_code=closed_code, children=children)
                    (stack[-1][1] if stack else root_children).append(node)
        else:
            # Standalone xN or placeholder phN must be <x1/> or <ph1/>
            if slash_prefix == "/" or slash_suffix != "/":
                issues.append(
                    TagValidationIssue(
                        rule_id="tag.malformed_syntax",
                        severity="error",
                        message=f"Standalone tag '{code}' must use self-closing syntax '<{code}/>'.",
                        tag_code=code,
                    )
                )
            else:
                kind = "placeholder" if prefix_alpha == "ph" else "standalone"
                node_sa = AstStandaloneNode(tag_code=code, kind=kind)
                (stack[-1][1] if stack else root_children).append(node_sa)

        pos = end

    if pos < len(text):
        tail = text[pos:]
        if _BROKEN_TAG_LIKE_RE.search(tail):
            issues.append(
                TagValidationIssue(
                    rule_id="tag.malformed_syntax",
                    severity="error",
                    message=f"Malformed inline tag syntax near '{tail[:32]}'.",
                )
            )
        (stack[-1][1] if stack else root_children).append(AstTextNode(text=tail))

    while stack:
        unclosed_code, _ = stack.pop()
        issues.append(
            TagValidationIssue(
                rule_id="tag.unclosed_open",
                severity="error",
                message=f"Opening tag '<{unclosed_code}>' is missing its closing tag '</{unclosed_code}>'.",
                tag_code=unclosed_code,
            )
        )

    if issues:
        return None, issues
    return root_children, []


def render_plain_text(tagged_text: str, tag_lookup: dict[str, TagSpec] | None = None) -> str:
    """Convert tagged string to human plain text (expanding protected placeholder text when known)."""

    def _replace(match: re.Match[str]) -> str:
        slash_prefix, code, _ = match.group(1), match.group(2), match.group(3)
        if slash_prefix == "/" or not code.startswith("ph"):
            if code.startswith("x") and tag_lookup and code in tag_lookup:
                lbl = tag_lookup[code].display_label
                if lbl == "tab":
                    return "\t"
                if lbl == "br":
                    return "\n"
            return ""
        if tag_lookup and code in tag_lookup and tag_lookup[code].protected_text:
            return tag_lookup[code].protected_text or ""
        return f"<{code}/>"

    return _VALID_TAG_RE.sub(_replace, tagged_text)


def compute_tag_signature(tagged_text: str) -> str:
    """Canonical structural signature of inline tags in order, e.g. 'g1:open|ph2:self|g1:close'."""
    tokens: list[str] = []
    for match in _VALID_TAG_RE.finditer(tagged_text):
        slash_prefix, code, slash_suffix = match.group(1), match.group(2), match.group(3).strip()
        if slash_prefix == "/":
            tokens.append(f"{code}:close")
        elif slash_suffix == "/":
            tokens.append(f"{code}:self")
        else:
            tokens.append(f"{code}:open")
    return "|".join(tokens)


def extract_tag_tokens_snapshot(tagged_text: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for match in _VALID_TAG_RE.finditer(tagged_text):
        slash_prefix, code, slash_suffix = match.group(1), match.group(2), match.group(3).strip()
        kind = "close" if slash_prefix == "/" else ("self" if slash_suffix == "/" else "open")
        out.append({"code": code, "token_kind": kind, "raw": match.group(0)})
    return out


def validate_target_tags(source_tags: list[TagSpec], target_text: str) -> list[TagValidationIssue]:
    """Validate target inline tags against source TagSpecs (counts, IDs, pairing, nesting)."""
    if not target_text.strip():
        return []

    ast, syntax_issues = parse_tagged_text_to_ast(target_text)
    issues = list(syntax_issues)
    if ast is None:
        return issues

    # Build expected unique tag codes from source
    expected_pairs: dict[str, str] = {}
    expected_standalones: dict[str, tuple[str, str]] = {}
    for spec in source_tags:
        if spec.kind == "open":
            expected_pairs[spec.tag_code] = spec.display_label
        elif spec.kind in {"standalone", "placeholder"}:
            expected_standalones[spec.tag_code] = (spec.kind, spec.display_label)

    observed_pairs: dict[str, int] = {}
    observed_standalones: dict[str, int] = {}

    def _walk(nodes: list[AstNode]) -> None:
        for n in nodes:
            if isinstance(n, AstPairNode):
                observed_pairs[n.tag_code] = observed_pairs.get(n.tag_code, 0) + 1
                _walk(n.children)
            elif isinstance(n, AstStandaloneNode):
                observed_standalones[n.tag_code] = observed_standalones.get(n.tag_code, 0) + 1

    _walk(ast)

    for code, label in expected_pairs.items():
        cnt = observed_pairs.get(code, 0)
        if cnt == 0:
            issues.append(
                TagValidationIssue(
                    rule_id="tag.missing",
                    severity="error",
                    message=f"Missing required formatting/link tag pair '<{code}>...</{code}>' ({label}).",
                    tag_code=code,
                )
            )
        elif cnt > 1:
            issues.append(
                TagValidationIssue(
                    rule_id="tag.duplicate",
                    severity="error",
                    message=f"Tag pair '<{code}>' appears {cnt} times in target (expected once).",
                    tag_code=code,
                )
            )

    for code, cnt in observed_pairs.items():
        if code not in expected_pairs:
            issues.append(
                TagValidationIssue(
                    rule_id="tag.extra",
                    severity="error",
                    message=f"Unexpected tag pair '<{code}>' in target does not exist in source segment.",
                    tag_code=code,
                )
            )

    for code, (kind, label) in expected_standalones.items():
        cnt = observed_standalones.get(code, 0)
        rule_missing = "placeholder.mismatch" if kind == "placeholder" else "tag.missing"
        if cnt == 0:
            issues.append(
                TagValidationIssue(
                    rule_id=rule_missing,
                    severity="error",
                    message=f"Missing required {kind} tag '<{code}/>' ({label}).",
                    tag_code=code,
                )
            )
        elif cnt > 1:
            issues.append(
                TagValidationIssue(
                    rule_id="tag.duplicate",
                    severity="error",
                    message=f"Tag '<{code}/>' ({label}) appears {cnt} times in target (expected once).",
                    tag_code=code,
                )
            )

    for code in observed_standalones:
        if code not in expected_standalones:
            issues.append(
                TagValidationIssue(
                    rule_id="tag.extra",
                    severity="error",
                    message=f"Unexpected standalone tag '<{code}/>' does not exist in source segment.",
                    tag_code=code,
                )
            )

    return issues
