"""Adobe InDesign Markup (IDML) package parser — stories to canonical CAT nodes.

Extraction model (fixture-anchored and specification-informed):

- One :class:`ExtractedNodeData` per ``Content`` element of every story
  (``Stories/*.xml``), in deterministic order: design-map reference order first,
  then natural-sorted remaining stories; within a story, strict XML document order.
- Segment identity via the shared ``compute_natural_key`` contract
  (``part_name | structural_path | ordinal_in_node | segmentation profile``), so
  re-ingesting an unchanged package yields identical natural keys.
- Inline formatting is preserved structurally: we never flatten story XML — only
  ``Content`` text is extracted, and only ``Content`` text is rewritten on export.
  Paragraph/character style ranges, ``Br`` breaks, hyperlink objects, tables and
  field/geometry configuration stay byte-untouched unless their text changes.
- Protected content: ``Content`` nested under field/geometry/metadata ancestors is
  never extracted (and never rewritten), preserving page-number fields and friends.
- Placeholders (``{var}``, ``%s``...) are protected with the shared ``<phN/>``
  machinery so QA tag gates and reconstruction restore them byte-exactly.
- RTL (Dari ``fa-AF``, Pashto ``ps-AF``, Arabic ``ar``) passes through the shared
  Unicode-safe SRX segmenter without any string reversal.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.base import (
    build_segments_for_tagged_block,
    finalize_parsed_document,
    protect_placeholders_in_text,
    serialize_tag_registry,
)
from app.filters.detector import detect_and_validate_document
from app.filters.docx.parser import ExtractedNodeData, ParsedDocxResult
from app.filters.idml.package import (
    DESIGNMAP_ENTRY,
    content_is_protected,
    designmap_spread_hrefs,
    iter_content_elements,
    localname,
    natural_key,
    nearest_applied_style,
    order_story_entries,
    story_display_name,
    style_display_name,
)
from app.security.archive_guard import safe_xml_fromstring
from app.segmentation.srx_segmenter import PROFILE_VERSION_DEFAULT


def _count_elements(root: etree._Element, name: str) -> int:
    return sum(1 for el in root.iter() if localname(el.tag) == name)


def parse_idml_package(
    file_path: Path,
    filename: str,
    *,
    source_locale: str,
    segmentation_profile_version: str = PROFILE_VERSION_DEFAULT,
    extraction_options: dict[str, Any] | None = None,
    settings: Settings,
) -> ParsedDocxResult:
    """Parse an IDML package into ordered CAT nodes/segments with capability warnings."""
    _ = extraction_options  # IDML extraction has no optional toggles in v1
    detected = detect_and_validate_document(file_path, filename, settings)

    warnings: list[dict[str, Any]] = []
    nodes: list[ExtractedNodeData] = []
    global_segment_ordinal = 0
    node_order = 0

    stats_extra: dict[str, Any] = {}
    try:
        zf = zipfile.ZipFile(file_path, "r")
    except zipfile.BadZipFile as exc:  # pragma: no cover — detector already validated
        raise CatDomainError(
            DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART,
            f"IDML package '{filename}' is not a readable ZIP container.",
            stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
            http_status=400,
        ) from exc

    with zf:
        package_entries = zf.namelist()
        if DESIGNMAP_ENTRY not in package_entries:  # pragma: no cover — detector enforces
            raise CatDomainError(
                DiagnosticErrorCode.PACKAGE_MISSING_REQUIRED_PART,
                f"IDML package '{filename}' is missing 'designmap.xml'.",
                stage=ProcessingStage.OPC_PACKAGE_INVENTORY,
                http_status=400,
            )

        designmap_root = safe_xml_fromstring(
            zf.read(DESIGNMAP_ENTRY),
            DESIGNMAP_ENTRY,
            max_bytes=settings.max_single_xml_bytes,
            max_depth=settings.max_xml_depth,
        )
        story_entries, order_warnings = order_story_entries(designmap_root, package_entries)
        warnings.extend(order_warnings)

        spread_entries = sorted(
            {n for n in package_entries if n.startswith("Spreads/") and n.endswith(".xml")},
            key=natural_key,
        )
        referenced_spreads = designmap_spread_hrefs(designmap_root)
        for entry in referenced_spreads:
            if entry not in set(spread_entries):
                warnings.append(
                    {
                        "code": "idml.designmap_missing_spread",
                        "part_name": entry,
                        "message": (
                            f"Design map references spread '{entry}' which is missing from "
                            "the package; layout inventory is incomplete."
                        ),
                    }
                )

        story_count = 0
        content_total = 0
        protected_contents = 0
        empty_contents = 0
        hyperlink_objects = 0
        table_count = 0
        field_count = 0
        text_frame_count = 0
        content_with_children = 0

        for story_entry in story_entries:
            raw_story = zf.read(story_entry)
            root = safe_xml_fromstring(
                raw_story,
                story_entry,
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )
            story_count += 1
            if localname(root.tag) != "Story":
                warnings.append(
                    {
                        "code": "idml.unexpected_story_root",
                        "part_name": story_entry,
                        "message": (
                            f"Story '{story_entry}' has root element "
                            f"'{localname(root.tag)}' instead of 'Story'; content was still "
                            "extracted from its Content elements."
                        ),
                    }
                )

            story_self = str(root.get("Self") or root.get("id") or story_display_name(story_entry))
            story_label = story_display_name(story_entry)

            hyperlink_objects += _count_elements(root, "HyperlinkTextObject")
            table_count += _count_elements(root, "Table")
            field_count += _count_elements(root, "Field")

            paragraph_index = 0
            for content_index, content_el in iter_content_elements(root):
                content_total += 1
                # Track paragraph position for breadcrumb context.
                parent = content_el.getparent()
                while parent is not None and localname(parent.tag) not in {
                    "ParagraphStyleRange",
                    "Story",
                }:
                    parent = parent.getparent()
                if parent is not None and localname(parent.tag) == "ParagraphStyleRange":
                    # Count paragraphs as we meet their FIRST content element.
                    marker = parent.get("data-idml-para-seen")
                    if marker is None:
                        paragraph_index += 1
                        parent.set("data-idml-para-seen", str(paragraph_index))

                if len(content_el):
                    content_with_children += 1
                if content_is_protected(content_el):
                    protected_contents += 1
                    continue

                text = content_el.text or ""
                if not text.strip():
                    empty_contents += 1
                    continue

                tag_registry: dict[str, Any] = {}
                tagged, _ = protect_placeholders_in_text(text, tag_registry, 1)
                structural_path = f"{story_entry}#content-{content_index}"
                segments, glue_plan, global_segment_ordinal = build_segments_for_tagged_block(
                    tagged_block_text=tagged,
                    tag_registry=tag_registry,
                    part_name=story_entry,
                    structural_path=structural_path,
                    source_locale=source_locale,
                    segmentation_profile_version=segmentation_profile_version,
                    starting_global_ordinal=global_segment_ordinal,
                    segment_sentences=True,
                )
                if not segments:
                    empty_contents += 1
                    continue

                para_style = style_display_name(
                    nearest_applied_style(content_el, "ParagraphStyleRange")
                )
                char_style = style_display_name(
                    nearest_applied_style(content_el, "CharacterStyleRange")
                )
                crumb_bits = [f"Story {story_label}"]
                if paragraph_index:
                    crumb_bits.append(f"¶{paragraph_index}")
                if para_style:
                    crumb_bits.append(para_style)
                if char_style and char_style != para_style:
                    crumb_bits.append(char_style)
                crumb_bits.append(f"Content {content_index}")

                node_order += 1
                nodes.append(
                    ExtractedNodeData(
                        order_index=node_order,
                        node_type="idml_content",
                        story_kind="idml_story",
                        part_name=story_entry,
                        structural_path=structural_path,
                        breadcrumb=" / ".join(crumb_bits),
                        locator_json={
                            "kind": "idml_content",
                            "story": story_entry,
                            "story_self": story_self,
                            "content_index": content_index,
                            "paragraph_index": paragraph_index,
                            "applied_paragraph_style": para_style,
                            "applied_character_style": char_style,
                            "glue_plan": glue_plan,
                            "tag_registry": serialize_tag_registry(tag_registry),
                        },
                        translatable=True,
                        segments=segments,
                    )
                )

        # Text frames live in spreads (layout inventory, never translated).
        for spread_entry in spread_entries:
            spread_root = safe_xml_fromstring(
                zf.read(spread_entry),
                spread_entry,
                max_bytes=settings.max_single_xml_bytes,
                max_depth=settings.max_xml_depth,
            )
            text_frame_count += _count_elements(spread_root, "TextFrame")

        if content_with_children:
            warnings.append(
                {
                    "code": "idml.content_with_child_elements",
                    "part_name": "Stories/",
                    "message": (
                        f"{content_with_children} Content element(s) contain nested child "
                        "elements; only their own direct text is translatable here (nested "
                        "Content elements are extracted independently)."
                    ),
                }
            )

        stats_extra = {
            "idml": {
                "stories": story_count,
                "spreads": len(spread_entries),
                "spread_references": len(referenced_spreads),
                "content_elements": content_total,
                "protected_contents": protected_contents,
                "empty_contents": empty_contents,
                "hyperlink_objects": hyperlink_objects,
                "tables": table_count,
                "fields": field_count,
                "text_frames_inventory": text_frame_count,
                "filter_id": detected.filter_id,
                "reconstruction": "content-text-in-place (unchanged parts keep byte-identical payloads + ZIP metadata; raw streams may re-deflate)",
            }
        }

    result = finalize_parsed_document(detected=detected, nodes=nodes, warnings=warnings)
    result.stats["idml"] = stats_extra["idml"]
    return result
