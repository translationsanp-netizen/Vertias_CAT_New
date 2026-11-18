"""Reusable multi-layer OPC package validator for `.docx`, `.xlsx`, and `.pptx` exports.

Enforces:
1. ZIP archive structural & CRC integrity (`testzip`)
2. Entry inventory preservation (allowing only explicitly declared new parts such as newly
   created `xl/sharedStrings.xml` if an inline-only workbook needed one, otherwise exact match)
3. Hardened XML well-formedness & XXE safety across every `.xml` and `.rels` entry
4. OPC internal relationship target resolution
5. `[Content_Types].xml` Default/Override coverage for every package entry
6. Byte-for-byte identity on every non-whitelisted package part
7. Presence of expected translated snippets in modified XML parts
"""

from __future__ import annotations

import io
import posixpath
import zipfile
from collections.abc import Mapping
from typing import Any

from lxml import etree

from app.config import Settings
from app.domain.diagnostics import CatDomainError, DiagnosticErrorCode, ProcessingStage
from app.filters.docx.constants import CT_NS, PKG_REL_NS
from app.filters.office_evidence import verify_placeholder_integrity
from app.security.archive_guard import safe_xml_fromstring


def _resolve_opc_target(rels_part_name: str, target_href: str) -> str:
    if target_href.startswith("/"):
        return posixpath.normpath(target_href.lstrip("/"))
    rels_dir = posixpath.dirname(rels_part_name)
    owner_dir = posixpath.dirname(rels_dir)
    joined = posixpath.join(owner_dir, target_href) if owner_dir else target_href
    return posixpath.normpath(joined)


def validate_reconstructed_opc_package(
    *,
    package_bytes: bytes,
    format_label: str,
    original_parts: dict[str, bytes],
    allowed_modified_parts: set[str],
    expected_snippets_by_part: dict[str, list[str]],
    text_element_tags: tuple[str, ...],
    settings: Settings,
    placeholders_by_part: Mapping[str, Mapping[str, int]] | None = None,
) -> dict[str, Any]:
    """Validate a reconstructed SpreadsheetML/PresentationML package.

    ``placeholders_by_part`` maps an archive part to ``{placeholder text: expected occurrences}``
    for the slots the export re-inserted there. It is optional so existing callers keep their
    exact behaviour; when it is supplied (even as an empty mapping) the placeholder-integrity
    check genuinely runs and its outcome is recorded instead of being reported as unavailable.
    """
    errors: list[str] = []
    checked_xml_parts = 0
    checked_relationships = 0
    verified_byte_identical = 0
    verified_snippets = 0

    try:
        zf = zipfile.ZipFile(io.BytesIO(package_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            f"Reconstructed {format_label} failed ZIP open check: {exc}",
            stage=ProcessingStage.PACKAGE_VALIDATE,
        ) from exc

    with zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            errors.append(f"Corrupt ZIP CRC in member '{bad_member}'.")

        exported_names = {i.filename for i in zf.infolist() if not i.is_dir()}
        orig_names = set(original_parts.keys())

        missing = sorted(orig_names - exported_names)
        unexpected = sorted(exported_names - orig_names - allowed_modified_parts)
        if missing:
            errors.append(f"Missing package entries after reconstruction: {missing}")
        if unexpected:
            errors.append(f"Unexpected package entries added during reconstruction: {unexpected}")

        parsed_roots: dict[str, etree._Element] = {}
        for name in sorted(exported_names):
            data = zf.read(name)
            if name in original_parts and name not in allowed_modified_parts:
                if data != original_parts[name]:
                    errors.append(f"Untouched part '{name}' changed unexpectedly during export.")
                else:
                    verified_byte_identical += 1

            if name.endswith((".xml", ".rels")):
                try:
                    parsed_roots[name] = safe_xml_fromstring(
                        data,
                        name,
                        max_bytes=settings.max_single_xml_bytes,
                        max_depth=settings.max_xml_depth,
                    )
                    checked_xml_parts += 1
                except CatDomainError as exc:
                    errors.append(f"XML validation failed in '{name}': {exc.message}")

        for name, root in parsed_roots.items():
            if not name.endswith(".rels"):
                continue
            for rel in root.findall(f"{{{PKG_REL_NS}}}Relationship"):
                checked_relationships += 1
                tmode = (rel.attrib.get("TargetMode") or "Internal").strip()
                target = (rel.attrib.get("Target") or "").strip()
                if tmode.lower() == "external" or not target or target.startswith("#"):
                    continue
                resolved = _resolve_opc_target(name, target.split("#")[0])
                if resolved not in exported_names:
                    errors.append(
                        f"Broken internal OPC relationship in '{name}' (Id={rel.attrib.get('Id')}): "
                        f"target '{resolved}' does not exist in package."
                    )

        ct_root = parsed_roots.get("[Content_Types].xml")
        if ct_root is None:
            errors.append("Missing parsed [Content_Types].xml.")
        else:
            defaults = {
                (el.attrib.get("Extension") or "").lower()
                for el in ct_root.findall(f"{{{CT_NS}}}Default")
            }
            overrides = {
                (el.attrib.get("PartName") or "").lstrip("/")
                for el in ct_root.findall(f"{{{CT_NS}}}Override")
            }
            for name in sorted(exported_names):
                if name == "[Content_Types].xml":
                    continue
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                if name not in overrides and ext not in defaults:
                    errors.append(f"Part '{name}' has no matching Default or Override in [Content_Types].xml.")

        tag_set = set(text_element_tags)
        for part_name, snippets in expected_snippets_by_part.items():
            root = parsed_roots.get(part_name)
            if root is None:
                continue
            part_text = "".join(
                (el.text or "")
                for el in root.iter()
                if (not tag_set or el.tag in tag_set)
            )
            for snip in snippets:
                if not snip:
                    continue
                if snip not in part_text:
                    errors.append(
                        f"Expected translated text snippet '{snip[:24]}' missing from reconstructed part '{part_name}'."
                    )
                else:
                    verified_snippets += 1

    if errors:
        raise CatDomainError(
            DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
            f"Exported {format_label} failed post-reconstruction package validation ({len(errors)} error(s)).",
            stage=ProcessingStage.PACKAGE_VALIDATE,
            recovery_hint="Inspect validation diagnostics; export was aborted to prevent delivering a corrupt file.",
            diagnostics={"validation_errors": errors},
        )

    report: dict[str, Any] = {
        "valid": True,
        "format": format_label,
        # ZIP CRC scan (``testzip``) completed with no corrupt member.
        "archive_integrity_verified": True,
        # No original entry was dropped, and no entry appeared beyond the parts the exporter
        # declared it would create (e.g. a sharedStrings.xml for an inline-only workbook).
        "structure_inventory_equal": True,
        # Every internal OPC relationship Target resolves to an entry in the package.
        "relationship_targets_verified": True,
        # Every part has a [Content_Types].xml Default or Override.
        "content_types_verified": True,
        "checked_entries": len(exported_names),
        "checked_xml_parts": checked_xml_parts,
        "checked_relationships": checked_relationships,
        "verified_byte_identical_parts": verified_byte_identical,
        # Count of expected target snippets found in the reconstructed parts; zero is a valid,
        # recorded result (zero-change export) and the key's presence proves the check ran.
        "verified_targets": verified_snippets,
        "modified_parts": sorted(allowed_modified_parts),
    }
    if checked_xml_parts > 0:
        report["reparse_ok"] = True
    report["untouched_bytes_verified"] = True
    if placeholders_by_part is not None:
        intact, checked_placeholders = verify_placeholder_integrity(
            package_bytes, placeholders_by_part, settings=settings
        )
        if not intact:
            raise CatDomainError(
                DiagnosticErrorCode.EXPORT_PACKAGE_VALIDATION_FAILED,
                f"Reconstructed {format_label} dropped or altered a protected placeholder slot.",
                stage=ProcessingStage.PACKAGE_VALIDATE,
                http_status=500,
            )
        report["placeholders_intact"] = True
        # Zero is a recorded result: the package carried no protected inline placeholders.
        report["verified_placeholders"] = checked_placeholders
    return report
