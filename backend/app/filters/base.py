"""Shared Intermediate Document Representation (IDR) filter types and helpers.

Used across all native format filters (`docx`, `xlsx`, `pptx`, `html`, `xml`, `md`, `json`)
to guarantee identical segment identity (`natural_key`), 101% context hashing, inline tag
blueprints (`TagSpec`), placeholder protection (`<phN/>`), and reconstruction contracts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.domain.identifiers import (
    canonicalize_bcp47,
    compute_context_hash,
    compute_natural_key,
    compute_source_hash,
    count_words_and_chars,
    normalize_for_matching,
)
from app.domain.tags import TagSpec, compute_tag_signature, render_plain_text
from app.filters.detector import DetectedDocumentPackage
from app.filters.docx.exporter import NodeExportInput
from app.segmentation.srx_segmenter import SegmentedPiece, segment_paragraph_tagged

# Matches common localization & template placeholders across Office, HTML, XML, Markdown, and JSON:
# - {{mustache_var}}, {{{triple_var}}}
# - {icu_or_python_token} / {0}
# - %s, %d, %1$s, %.2f, %(named)s, %{name} (Rails interpolation)
# - $t(nested.key) (i18next)
# - ${template_var}
UNIVERSAL_PLACEHOLDER_RE = re.compile(
    r"\{\{\{[A-Za-z0-9_.\-\s]+\}\}\}"
    r"|\{\{[A-Za-z0-9_.\-\s]+\}\}"
    r"|\$\{[A-Za-z_][A-Za-z0-9_.\-]*\}"
    r"|\$t\([A-Za-z0-9_.\-:]+\)"
    r"|%\{[^{}\s]{1,64}\}"  # Rails-style interpolation %{name}
    r"|\{(?:[0-9]+|[A-Za-z_][A-Za-z0-9_.\-]*)\}"
    r"|%\([A-Za-z0-9_]+\)[sdif]"
    r"|%(?:\d+\$)?(?:\.\d+)?[sdif]"
)

_CANONICAL_TAG_TOKEN_RE = re.compile(r"<(/?)(g\d+|x\d+|ph\d+)(\s*/?)>")

# ICU / MessageFormat compound messages: `{count, plural, one {…} other {…}}`.
# Detected by the leading `{name, keyword` shape; the whole balanced-brace span is
# protected as ONE unit so nested arms can never be partially translated.
ICU_MESSAGE_OPEN_RE = re.compile(
    r"\{([A-Za-z_][A-Za-z0-9_.$]*),\s*"
    r"(?:plural|select|selectordinal|number|date|time|spellout|ordinal|duration)\b"
)
_LITERAL_CAT_TAG_COLLISION_RE = re.compile(
    r"</?(?:g|x|ph)\d*[^>]*>|<(?:/?(?:g|x|ph)\b)[^>]*",
    re.IGNORECASE,
)


@dataclass
class DocumentExportSummary:
    output_bytes: bytes
    export_format: str
    media_type: str
    canonical_extension: str
    modified_parts: list[str]
    reconstructed_nodes: int
    untouched_parts_count: int
    validation_report: dict[str, Any]

    @property
    def docx_bytes(self) -> bytes:
        """Backward-compatible property alias for legacy callers expecting `.docx_bytes`."""
        return self.output_bytes

    @property
    def reconstructed_paragraphs(self) -> int:
        """Backward-compatible property alias for legacy callers expecting `.reconstructed_paragraphs`."""
        return self.reconstructed_nodes


def protect_placeholders_in_text(
    raw_text: str,
    tag_registry: dict[str, TagSpec],
    next_ph_index: int,
    *,
    escape_literal_angles: bool = False,
) -> tuple[str, int]:
    """Replace interpolation placeholders (and literal CAT-tag collisions) with `<phN/>` tokens."""
    if not raw_text:
        return "", next_ph_index

    parts: list[str] = []
    pos = 0
    cur_idx = next_ph_index

    def _sanitize_chunk(chunk: str) -> str:
        nonlocal cur_idx
        if not chunk:
            return ""
        _ = escape_literal_angles
        if "<" not in chunk:
            return chunk
        sub_parts: list[str] = []
        sub_pos = 0
        for cm in _LITERAL_CAT_TAG_COLLISION_RE.finditer(chunk):
            cs, ce = cm.span()
            if cs > sub_pos:
                sub_parts.append(chunk[sub_pos:cs])
            raw_lit = cm.group(0)
            code = f"ph{cur_idx}"
            cur_idx += 1
            tag_registry[code] = TagSpec(
                tag_code=code,
                kind="placeholder",
                pair_code=None,
                display_label=raw_lit[:32],
                native_ref={"kind": "literal_tag_like", "raw": raw_lit},
                protected_text=raw_lit,
            )
            sub_parts.append(f"<{code}/>")
            sub_pos = ce
        if sub_pos == 0:
            return chunk
        if sub_pos < len(chunk):
            sub_parts.append(chunk[sub_pos:])
        return "".join(sub_parts)

    for match in UNIVERSAL_PLACEHOLDER_RE.finditer(raw_text):
        start, end = match.span()
        if start > pos:
            parts.append(_sanitize_chunk(raw_text[pos:start]))
        token_str = match.group(0)
        code = f"ph{cur_idx}"
        cur_idx += 1
        tag_registry[code] = TagSpec(
            tag_code=code,
            kind="placeholder",
            pair_code=None,
            display_label=token_str[:32],
            native_ref={"kind": "placeholder", "raw": token_str},
            protected_text=token_str,
        )
        parts.append(f"<{code}/>")
        pos = end

    if pos < len(raw_text):
        parts.append(_sanitize_chunk(raw_text[pos:]))

    return "".join(parts), cur_idx


def tag_text_with_icu_protection(
    raw_text: str,
    tag_registry: dict[str, TagSpec],
    counters: list[int],  # [g_seq, x_seq, ph_seq] — mutated in place
    *,
    error_code: DiagnosticErrorCode = DiagnosticErrorCode.YAML_UNSUPPORTED_STRUCTURE,
) -> str:
    """Protect ICU messages as whole units, then inline markup + placeholders.

    ICU (`{count, plural, one {...} other {...}}`) contains nested braces and spaces,
    so a single regex cannot capture it safely: a balanced-brace scanner protects the
    entire construct as one `<phN/>` placeholder (never partially translated), while
    non-ICU regions go through the JSON filter's proven inline-tag + placeholder
    converter. ICU spans are processed in document order so placeholder numbering is
    deterministic. Malformed (unbalanced) ICU openers fail closed.

    Shared by the YAML localization filter (Vue i18n / Rails) and the gettext PO
    filter, both of which carry ICU/MessageFormat strings inside plain values.
    """
    if not raw_text:
        return raw_text

    out: list[str] = []
    pos = 0
    for match in ICU_MESSAGE_OPEN_RE.finditer(raw_text):
        start = match.start()
        if start < pos:
            continue
        depth = 0
        end = None
        for i in range(start, len(raw_text)):
            ch = raw_text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end is None:
            raise CatDomainError(
                error_code,
                f"Malformed ICU message: unbalanced braces in '{raw_text[start : start + 60]}'.",
                stage=ProcessingStage.SEGMENT_EXTRACT,
                http_status=400,
                recovery_hint="Fix the ICU message syntax before uploading.",
                diagnostics={"reason": "invalid_icu_message"},
            )
        if start > pos:
            out.append(
                _tag_chunk_with_inline_markup(raw_text[pos:start], tag_registry, counters)
            )
        raw_icu = raw_text[start:end]
        code = f"ph{counters[2]}"
        counters[2] += 1
        tag_registry[code] = TagSpec(
            tag_code=code,
            kind="placeholder",
            pair_code=None,
            display_label=raw_icu[:32],
            native_ref={"kind": "icu_message", "raw": raw_icu},
            protected_text=raw_icu,
        )
        out.append(f"<{code}/>")
        pos = end

    if pos < len(raw_text):
        out.append(_tag_chunk_with_inline_markup(raw_text[pos:], tag_registry, counters))
    return "".join(out)


def _tag_chunk_with_inline_markup(
    chunk: str,
    tag_registry: dict[str, TagSpec],
    counters: list[int],
) -> str:
    """Inline HTML/React-style markup protection; falls back to plain placeholders."""
    if not chunk:
        return ""
    from app.filters.json_filter.parser import convert_json_string_to_tagged

    return convert_json_string_to_tagged(chunk, tag_registry, counters)


def build_segment_tag_specs(seg_tagged: str, node_registry: dict[str, TagSpec]) -> list[TagSpec]:
    """Extract ordered `TagSpec` items present in a single segment from a node's tag registry."""
    specs: list[TagSpec] = []
    for match in _CANONICAL_TAG_TOKEN_RE.finditer(seg_tagged):
        slash_prefix, code = match.group(1), match.group(2)
        base = node_registry[code]
        if code.startswith("g"):
            kind = "close" if slash_prefix == "/" else "open"
            specs.append(
                TagSpec(
                    tag_code=code,
                    kind=kind,
                    pair_code=code,
                    display_label=base.display_label,
                    native_ref=base.native_ref,
                    protected_text=None,
                )
            )
        else:
            specs.append(base)
    return specs


def serialize_tag_registry(tag_registry: dict[str, TagSpec]) -> dict[str, dict[str, Any]]:
    """Serialize a node's TagSpec blueprints into JSON-safe `locator_json['tag_registry']`."""
    return {
        code: {
            "tag_code": spec.tag_code,
            "kind": spec.kind,
            "pair_code": spec.pair_code,
            "display_label": spec.display_label,
            "native_ref": spec.native_ref,
            "protected_text": spec.protected_text,
        }
        for code, spec in tag_registry.items()
    }


def build_segments_for_tagged_block(
    *,
    tagged_block_text: str,
    tag_registry: dict[str, TagSpec],
    part_name: str,
    structural_path: str,
    source_locale: str,
    segmentation_profile_version: str,
    starting_global_ordinal: int,
    segment_sentences: bool = True,
    ordinal_in_node_override: int | None = None,
) -> tuple[list[Any], list[dict[str, Any]], int]:
    """Segment a canonical tagged block string via SRX (or single-unit mode) into `ExtractedSegmentData`."""
    from app.filters.docx.parser import ExtractedSegmentData

    if not tagged_block_text or not tagged_block_text.strip():
        return [], [], starting_global_ordinal

    plain_probe = render_plain_text(tagged_block_text, tag_registry).strip()
    if not plain_probe:
        return [], [], starting_global_ordinal

    if segment_sentences:
        seg_slices = segment_paragraph_tagged(
            tagged_block_text,
            locale=source_locale,
            profile_version=segmentation_profile_version,
        )
    else:
        seg_slices = [
            SegmentedPiece(
                tagged_text=tagged_block_text,
                following_glue="",
            )
        ]

    segments_out: list[ExtractedSegmentData] = []
    glue_plan: list[dict[str, Any]] = []
    cur_global = starting_global_ordinal

    def _emit_piece(piece: SegmentedPiece) -> None:
        nonlocal cur_global
        s_plain = render_plain_text(piece.tagged_text, tag_registry)
        if not s_plain.strip():
            return
        # Plural slots (gettext `msgstr[n]`) are independent values of the same node,
        # so the caller can pin their position explicitly instead of 0..n.
        ord_in_node = (
            ordinal_in_node_override
            if ordinal_in_node_override is not None
            else len(segments_out)
        )
        s_norm = normalize_for_matching(s_plain, source_locale)
        t_sig = compute_tag_signature(piece.tagged_text)
        s_hash = compute_source_hash(s_norm)
        n_key = compute_natural_key(
            part_name,
            structural_path,
            ord_in_node,
            segmentation_profile_version,
        )
        wc, cc = count_words_and_chars(s_plain)
        seg_tags = build_segment_tag_specs(piece.tagged_text, tag_registry)

        cur_global += 1
        segments_out.append(
            ExtractedSegmentData(
                ordinal=cur_global,
                ordinal_in_node=ord_in_node,
                following_glue=piece.following_glue,
                natural_key=n_key,
                source_text=piece.tagged_text,
                source_plain=s_plain,
                source_norm=s_norm,
                source_hash=s_hash,
                context_hash="",
                tag_signature=t_sig,
                word_count=wc,
                char_count=cc,
                tags=seg_tags,
            )
        )
        glue_plan.append(
            {
                "ordinal_in_node": ord_in_node,
                "following_glue": piece.following_glue,
            }
        )

    for sl in seg_slices:
        _emit_piece(sl)

    if not segments_out and plain_probe:
        # Sentence segmentation can yield no slices for tag-only or punctuation-free
        # content (e.g. a fully protected placeholder). Never silently drop text whose
        # plain rendering is non-empty: fall back to a single unit.
        _emit_piece(SegmentedPiece(tagged_text=tagged_block_text, following_glue=""))

    return segments_out, glue_plan, cur_global


def finalize_parsed_document(
    *,
    detected: DetectedDocumentPackage,
    nodes: list[Any],
    warnings: list[dict[str, Any]],
) -> Any:
    """Compute 101% context hashes, deduplicate warnings, validate non-empty content, and build stats."""
    from app.filters.docx.parser import ParsedDocxResult

    dedup_warnings: list[dict[str, Any]] = []
    seen_warn_keys: set[tuple[str, str]] = set()
    for w_item in warnings:
        wkey = (str(w_item.get("code")), str(w_item.get("part_name")))
        if wkey not in seen_warn_keys:
            seen_warn_keys.add(wkey)
            dedup_warnings.append(w_item)

    segment_with_node = [(nd, seg) for nd in nodes for seg in nd.segments]
    all_segments = [seg for _, seg in segment_with_node]
    if not all_segments:
        err_code = (
            DiagnosticErrorCode.DOCX_NO_TRANSLATABLE_CONTENT
            if detected.detected_format == "docx"
            else DiagnosticErrorCode.DOCUMENT_NO_TRANSLATABLE_CONTENT
        )
        raise CatDomainError(
            err_code,
            f"The uploaded .{detected.detected_format} document contains no translatable text segments.",
            stage=ProcessingStage.SEGMENT_EXTRACT,
            recovery_hint="Verify that the document contains editable translatable text rather than empty containers, formulas-only cells, or images only.",
            diagnostics={"format": detected.detected_format},
        )

    for idx, (parent_node, seg) in enumerate(segment_with_node):
        prev_norm = all_segments[idx - 1].source_norm if idx > 0 else None
        next_norm = all_segments[idx + 1].source_norm if idx + 1 < len(all_segments) else None
        structural_context = f"{parent_node.part_name}:{parent_node.story_kind}"
        # Optional node-provided discriminator for 101% context. Used by gettext plural
        # entries, whose slot segments share the plural source form but must stay distinct
        # from entries with a different singular form.
        context_key = (getattr(parent_node, "locator_json", None) or {}).get("context_key")
        if context_key:
            structural_context = f"{structural_context}:{context_key}"
        seg.context_hash = compute_context_hash(
            seg.source_norm,
            prev_norm,
            next_norm,
            structural_context=structural_context,
        )

    total_words = sum(s.word_count for s in all_segments)
    total_chars = sum(s.char_count for s in all_segments)
    stories_present = sorted({nd.story_kind for nd in nodes})

    return ParsedDocxResult(
        detected=detected,
        nodes=nodes,
        warnings=dedup_warnings,
        stats={
            "total_nodes": len(nodes),
            "total_segments": len(all_segments),
            "total_words": total_words,
            "total_chars": total_chars,
            "stories_extracted": stories_present,
        },
    )


def has_any_translated_segment(node_input: NodeExportInput) -> bool:
    """Return True if at least one segment in `node_input` has an active non-empty translation."""
    return any(rev_no > 0 and bool(tgt.strip()) for _, rev_no, _, tgt in node_input.segments)


#: Formats whose uploaded skeleton declares a target language dispatch the gate through this
#: shared helper, so every bilingual deliverable is validated by exactly one implementation.
EXPORT_TARGET_LANGUAGE_GATE_KEY = "target_language_gate"


def assert_export_target_language_matches(
    declared: list[tuple[str, str | None]],
    *,
    target_locale: str,
    filename: str,
    format_label: str,
    error_code: DiagnosticErrorCode,
    attribute_label: str = "target-language",
) -> dict[str, Any] | None:
    """Fail closed when a bilingual skeleton declares a *different* target language.

    A bilingual deliverable (XLIFF 1.2, OASIS XLIFF 2.x, SDLXLIFF, MQXLIFF, gettext PO) carries
    its language pair *inside the file*, and every downstream tool (Trados Studio, memoQ, Phrase,
    Wordfast, gettext) trusts that declaration instead of sniffing the text. Writing
    project-target translations into a file that still declares another language therefore ships
    a deliverable the receiver imports under the wrong language: the translations look valid and
    are silently unusable. This gate refuses that write instead of rewriting the declaration —
    our exporters never edit language attributes, so a contradiction can only be resolved by the
    operator (re-create the bilingual file for this project's target locale, or correct the
    project target locale).

    ``declared`` is ``[(part_label, raw_declared_value_or_None)]`` read from the untouched
    skeleton. Values are compared **canonically** against the authoritative export target locale,
    which is exactly the comparison the corresponding importers use to decide whether shipped
    targets may be carried over, so the file that imported with
    ``*.target_language_mismatch_ignored`` is precisely the file this gate refuses to export.

    A missing declaration is **not** a contradiction and is left alone (XLIFF 1.2, SDLXLIFF and
    gettext all permit an absent declaration, and inventing one would be a false claim); the
    stricter MXLIFF/TXLF filters keep their own mandatory-declaration gates unchanged.

    Returns a compact report for ``validation_report`` (or ``None`` when the document declares no
    target language at all, in which case nothing can be contradicted).
    """
    if not (target_locale or "").strip():
        # No authoritative target locale: nothing to compare against, never invent one.
        return None

    authoritative = canonicalize_bcp47(str(target_locale))
    seen: list[dict[str, str]] = []
    mismatched: list[dict[str, str]] = []
    for part, raw_value in declared:
        if raw_value is None or not str(raw_value).strip():
            continue
        canonical = canonicalize_bcp47(str(raw_value))
        entry = {"part": str(part), "declared": str(raw_value), "canonical": canonical}
        seen.append(entry)
        if canonical != authoritative:
            mismatched.append(entry)

    if not seen:
        return None

    if mismatched:
        first = mismatched[0]
        extra = (
            f" ({len(mismatched)} of {len(seen)} declaration(s) disagree)"
            if len(mismatched) > 1
            else ""
        )
        raise CatDomainError(
            error_code,
            (
                f"Cannot export '{filename}': {attribute_label} '{first['declared']}' on "
                f"'{first['part']}' does not match the project/version target locale "
                f"'{authoritative}'{extra}. Writing translations into this deliverable would "
                f"ship a {format_label} file that the receiving tool imports under the wrong "
                "language; the export was refused."
            ),
            stage=ProcessingStage.RECONSTRUCT_DOCUMENT,
            http_status=422,
            recovery_hint=(
                "Re-create the bilingual file for this project's target locale "
                f"'{authoritative}', or correct the project target locale, then export again. "
                "Language declarations are never rewritten by the exporter."
            ),
            diagnostics={
                "format": format_label,
                "filename": filename,
                "reason": "declared_target_language_mismatch",
                "export_target_locale": authoritative,
                "attribute": attribute_label,
                "declared_target_languages": seen,
                "mismatched_parts": [entry["part"] for entry in mismatched],
            },
        )

    return {
        "result": "match",
        "export_target_locale": authoritative,
        "declarations_checked": len(seen),
        "declared_target_languages": seen,
    }


__all__ = [
    "EXPORT_TARGET_LANGUAGE_GATE_KEY",
    "DocumentExportSummary",
    "NodeExportInput",
    "UNIVERSAL_PLACEHOLDER_RE",
    "assert_export_target_language_matches",
    "build_segment_tag_specs",
    "build_segments_for_tagged_block",
    "finalize_parsed_document",
    "has_any_translated_segment",
    "protect_placeholders_in_text",
    "serialize_tag_registry",
    "tag_text_with_icu_protection",
]
