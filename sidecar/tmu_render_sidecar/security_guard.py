"""Untrusted document security guard & offline sanitizer for the LibreOffice sidecar (`Mandatory §4`).

Enforces defense-in-depth BEFORE headless LibreOffice (`soffice`) ever opens input bytes:
1. Non-empty & `max_input_bytes` enforcement
2. Encrypted OOXML (`EncryptedPackage` / `EncryptionInfo`) and legacy OLE2 binary rejection
3. Macro / VBA / embedded script part rejection (`vbaProject.bin`, `macrosheets`, etc.)
4. ZIP bomb caps (entry count, uncompressed size, compression ratio), path traversal, symlink, and nested archive rejection
5. XML XXE / `<!ENTITY` / external `SYSTEM` & `PUBLIC` DTD rejection
6. Extension & OOXML content-signature verification (`.docx`, `.xlsx`, `.pptx`)
7. Zero-egress OOXML external relationship & field neutralization (`TargetMode="External"` non-hyperlink resources, `DDE`/`DDEAUTO`/`INCLUDEPICTURE`/`INCLUDETEXT`)
8. Offline HTML adapter sanitization (`html-offline-sanitized-v1`: strips `<script>`, `<iframe>`, `<object>`, `<base>`, `<link>`, `on*`, external `http(s)://`/`file://` URLs, and CSS `@import`/`url(...)`)
"""

from __future__ import annotations

import io
import posixpath
import re
import stat
import zipfile
from dataclasses import dataclass, field
from typing import Any

from lxml import etree
from lxml import html as lxml_html

from tmu_render_sidecar.capability_matrix import get_visual_format_capability
from tmu_render_sidecar.config import SidecarSettings

OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
PDF_MAGIC = b"%PDF-"

_ENTITY_DECL_RE = re.compile(rb"<!ENTITY\b", re.IGNORECASE)
_DOCTYPE_EXT_RE = re.compile(rb"<!DOCTYPE\b[^>]*\b(?:SYSTEM|PUBLIC)\b", re.IGNORECASE)
_DOCTYPE_SUBSET_RE = re.compile(rb"<!DOCTYPE\b[^>\[]*\[", re.IGNORECASE)

_DANGEROUS_WORD_FIELD_RE = re.compile(
    r"\b(?:DDEAUTO|DDE|INCLUDEPICTURE|INCLUDETEXT|IMPORT|LINK|DATABASE)\b",
    re.IGNORECASE,
)

_CSS_IMPORT_RE = re.compile(r"@import\b[^;{}]*;?", re.IGNORECASE)
_CSS_URL_RE = re.compile(r"url\s*\(\s*([^)]*?)\s*\)", re.IGNORECASE)

_FORBIDDEN_HTML_TAGS = frozenset(
    {
        "script",
        "iframe",
        "frame",
        "frameset",
        "object",
        "embed",
        "applet",
        "base",
        "form",
        "input",
        "button",
        "select",
        "textarea",
        "audio",
        "video",
        "source",
        "track",
        "portal",
        "noscript",
    }
)

_URL_HTML_ATTRS = frozenset(
    {
        "src",
        "href",
        "srcset",
        "poster",
        "background",
        "action",
        "formaction",
        "data",
        "cite",
        "manifest",
        "ping",
    }
)

_SAFE_INLINE_DATA_IMAGE_RE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=\s]{1,2097152}$",
    re.IGNORECASE,
)


class SidecarSecurityError(Exception):
    """Structured security or validation rejection inside the rendering sidecar."""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        http_status: int = 422,
        retryable: bool = False,
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.http_status = http_status
        self.retryable = retryable
        self.diagnostics = diagnostics or {}


@dataclass
class SanitizedInputResult:
    sanitized_bytes: bytes
    canonical_extension: str
    pdf_export_filter: str
    adapter_id: str | None
    warnings: list[str] = field(default_factory=list)
    sanitized_external_refs_count: int = 0
    neutralized_fields_count: int = 0


def _check_xml_bytes_safe(raw_xml: bytes, part_label: str, settings: SidecarSettings) -> etree._Element:
    if len(raw_xml) > settings.max_single_xml_bytes:
        raise SidecarSecurityError(
            "RENDER_XML_PART_TOO_LARGE",
            f"XML part '{part_label}' exceeds configured size limit.",
        )
    if _ENTITY_DECL_RE.search(raw_xml) or _DOCTYPE_EXT_RE.search(raw_xml) or _DOCTYPE_SUBSET_RE.search(raw_xml):
        raise SidecarSecurityError(
            "RENDER_XML_ENTITY_OR_DTD_DISALLOWED",
            f"XML DTD or entity declaration is prohibited in '{part_label}'.",
        )
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        remove_pis=False,
    )
    try:
        root = etree.fromstring(raw_xml, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise SidecarSecurityError(
            "RENDER_XML_MALFORMED",
            f"Malformed XML structure in '{part_label}'.",
            diagnostics={"part": part_label, "reason": str(exc)[:160]},
        ) from exc

    # Iterative max-depth check
    stack: list[tuple[etree._Element, int]] = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > settings.max_xml_depth:
            raise SidecarSecurityError(
                "RENDER_XML_DEPTH_EXCEEDED",
                f"XML nesting depth in '{part_label}' exceeds limit ({settings.max_xml_depth}).",
            )
        for ch in node:
            if isinstance(ch.tag, str):
                stack.append((ch, depth + 1))
    return root


def _sanitize_ooxml_package(
    raw_bytes: bytes,
    fmt: str,
    settings: SidecarSettings,
) -> tuple[bytes, list[str], int, int]:
    if raw_bytes.startswith(OLE2_MAGIC):
        # Inspect OLE2 directory sectors for OOXML Standard/Agile Encryption markers
        if b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k\x00a\x00g\x00e" in raw_bytes or (
            b"EncryptedPackage" in raw_bytes
        ):
            raise SidecarSecurityError(
                "RENDER_ENCRYPTED_DOCUMENT_UNSUPPORTED",
                "Password-encrypted Office documents cannot be rendered by the headless preview worker.",
            )
        raise SidecarSecurityError(
            "RENDER_LEGACY_BINARY_UNSUPPORTED",
            "Legacy binary OLE2 Office files (.doc/.xls/.ppt) are not supported; upload a valid OOXML package.",
        )

    if not raw_bytes.startswith(ZIP_MAGICS):
        raise SidecarSecurityError(
            "RENDER_SIGNATURE_MISMATCH",
            f"Input stream does not have a valid OOXML ZIP signature for format '{fmt}'.",
        )

    try:
        zin = zipfile.ZipFile(io.BytesIO(raw_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise SidecarSecurityError(
            "RENDER_ARCHIVE_CORRUPT",
            "Input OOXML archive is corrupt or truncated.",
        ) from exc

    warnings: list[str] = []
    removed_ext_rels = 0
    neutralized_fields = 0

    with zin:
        infos = zin.infolist()
        if len(infos) == 0 or len(infos) > settings.max_zip_entries:
            raise SidecarSecurityError(
                "RENDER_ARCHIVE_ENTRY_LIMIT",
                f"Archive entry count ({len(infos)}) violates allowed bounds (1..{settings.max_zip_entries}).",
            )

        total_uncompressed = 0
        names_set: set[str] = set()
        for info in infos:
            name = info.filename
            if (
                not name
                or name.startswith("/")
                or "\\" in name
                or ".." in name.split("/")
                or posixpath.normpath(name).startswith("..")
            ):
                raise SidecarSecurityError(
                    "RENDER_ARCHIVE_PATH_TRAVERSAL",
                    "Unsafe path entry detected in archive.",
                )
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise SidecarSecurityError(
                    "RENDER_ARCHIVE_SYMLINK_DISALLOWED",
                    "Symbolic links inside OOXML archives are prohibited.",
                )
            lower_name = name.lower()
            if lower_name.endswith("vbaproject.bin") or "/macrosheets/" in f"/{lower_name}" or lower_name.endswith(".xlam"):
                raise SidecarSecurityError(
                    "RENDER_MACRO_DISALLOWED",
                    "Macro-enabled or VBA-containing Office packages are prohibited in the rendering worker.",
                )
            if lower_name.endswith((".zip", ".jar", ".war", ".7z", ".rar", ".tar", ".gz")):
                raise SidecarSecurityError(
                    "RENDER_NESTED_ARCHIVE_DISALLOWED",
                    "Nested archives inside OOXML packages are prohibited.",
                )

            total_uncompressed += max(0, int(info.file_size))
            if total_uncompressed > settings.max_uncompressed_bytes:
                raise SidecarSecurityError(
                    "RENDER_ARCHIVE_EXPANDED_SIZE_EXCEEDED",
                    f"Total uncompressed OOXML size exceeds limit ({settings.max_uncompressed_bytes} bytes).",
                )
            comp_size = max(1, int(info.compress_size))
            if info.file_size > 65536 and (info.file_size / comp_size) > settings.max_compression_ratio:
                raise SidecarSecurityError(
                    "RENDER_ARCHIVE_RATIO_EXCEEDED",
                    "Archive entry compression ratio exceeds zip-bomb safety threshold.",
                )
            names_set.add(name)

        required_root_part = {
            "docx": "word/document.xml",
            "xlsx": "xl/workbook.xml",
            "pptx": "ppt/presentation.xml",
        }.get(fmt)
        if "[Content_Types].xml" not in names_set or (required_root_part and required_root_part not in names_set):
            raise SidecarSecurityError(
                "RENDER_PACKAGE_MISSING_REQUIRED_PART",
                f"OOXML package is missing required root part for format '{fmt}'.",
            )

        out_buf = io.BytesIO()
        with zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for info in infos:
                data = zin.read(info.filename)
                lower_name = info.filename.lower()

                if lower_name.endswith((".xml", ".rels")):
                    root = _check_xml_bytes_safe(data, info.filename, settings)
                    modified_xml = False

                    if lower_name.endswith(".rels"):
                        # Strip external non-hyperlink relationships (images, frames, templates, OLE, external workbooks)
                        to_remove: list[etree._Element] = []
                        for rel in list(root):
                            if not isinstance(rel.tag, str):
                                continue
                            tmode = (rel.get("TargetMode") or "").strip().lower()
                            rtype = (rel.get("Type") or "").strip().lower()
                            target = (rel.get("Target") or "").strip().lower()
                            is_external = tmode == "external" or target.startswith(
                                ("http://", "https://", "ftp://", "file://", "//", "\\\\")
                            )
                            if is_external and not rtype.endswith("/hyperlink"):
                                to_remove.append(rel)
                        if to_remove:
                            for rel in to_remove:
                                root.remove(rel)
                                removed_ext_rels += 1
                            modified_xml = True

                    if fmt == "docx" and lower_name.startswith("word/") and lower_name.endswith(".xml"):
                        # Neutralize DDE / INCLUDEPICTURE / INCLUDETEXT field instructions
                        for elem in root.iter():
                            if not isinstance(elem.tag, str):
                                continue
                            lname = elem.tag.split("}", 1)[-1]
                            if lname == "instrText" and elem.text and _DANGEROUS_WORD_FIELD_RE.search(elem.text):
                                elem.text = " [EXTERNAL-FIELD-BLOCKED] "
                                neutralized_fields += 1
                                modified_xml = True
                            elif lname == "fldSimple":
                                for akey, aval in list(elem.attrib.items()):
                                    if akey.split("}", 1)[-1] == "instr" and _DANGEROUS_WORD_FIELD_RE.search(aval):
                                        elem.attrib[akey] = " [EXTERNAL-FIELD-BLOCKED] "
                                        neutralized_fields += 1
                                        modified_xml = True

                    if modified_xml:
                        data = etree.tostring(root, encoding="utf-8", xml_declaration=True)

                clean_info = zipfile.ZipInfo(filename=info.filename, date_time=(2026, 1, 1, 0, 0, 0))
                clean_info.compress_type = zipfile.ZIP_DEFLATED
                zout.writestr(clean_info, data)

    if removed_ext_rels > 0:
        warnings.append(
            f"Stripped {removed_ext_rels} external linked resource relationship(s) to enforce offline rendering isolation."
        )
    if neutralized_fields > 0:
        warnings.append(
            f"Neutralized {neutralized_fields} external/DDE Word field instruction(s) prior to rendering."
        )
    return out_buf.getvalue(), warnings, removed_ext_rels, neutralized_fields


def _sanitize_css_text(css: str) -> tuple[str, int]:
    stripped = 0
    cleaned, n_imp = _CSS_IMPORT_RE.subn("", css)
    stripped += n_imp

    def _replace_url(match: re.Match[str]) -> str:
        nonlocal stripped
        inner = match.group(1).strip().strip("\"'")
        if _SAFE_INLINE_DATA_IMAGE_RE.match(inner):
            return match.group(0)
        stripped += 1
        return "none"

    cleaned = _CSS_URL_RE.sub(_replace_url, cleaned)
    return cleaned, stripped


def _sanitize_html_for_offline_adapter(
    raw_bytes: bytes,
    settings: SidecarSettings,
    *,
    target_rtl: bool = False,
) -> tuple[bytes, list[str], int]:
    if raw_bytes.startswith(OLE2_MAGIC) or raw_bytes.startswith(ZIP_MAGICS) or raw_bytes.startswith(PDF_MAGIC):
        raise SidecarSecurityError(
            "RENDER_SIGNATURE_MISMATCH",
            "Binary archive or PDF stream cannot be rendered through the HTML adapter.",
        )
    if b"\x00" in raw_bytes:
        raise SidecarSecurityError(
            "RENDER_TEXT_ENCODING_INVALID",
            "HTML stream contains NUL bytes or UTF-16 binary encoding; UTF-8 is required.",
        )
    if _ENTITY_DECL_RE.search(raw_bytes) or _DOCTYPE_SUBSET_RE.search(raw_bytes):
        raise SidecarSecurityError(
            "RENDER_XML_ENTITY_OR_DTD_DISALLOWED",
            "HTML internal DTD entity declarations are prohibited.",
        )
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SidecarSecurityError(
            "RENDER_TEXT_ENCODING_INVALID",
            "HTML input is not valid UTF-8.",
        ) from exc

    if not text.strip():
        raise SidecarSecurityError("RENDER_EMPTY_INPUT", "HTML input is empty.")

    try:
        doc = lxml_html.document_fromstring(text)
    except Exception as exc:
        raise SidecarSecurityError(
            "RENDER_HTML_MALFORMED",
            "HTML input could not be parsed into a valid document tree.",
            diagnostics={"reason": str(exc)[:160]},
        ) from exc

    # Check depth
    stack: list[tuple[etree._Element, int]] = [(doc, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > settings.max_xml_depth:
            raise SidecarSecurityError(
                "RENDER_XML_DEPTH_EXCEEDED",
                f"HTML DOM depth exceeds limit ({settings.max_xml_depth}).",
            )
        for ch in node:
            if isinstance(ch.tag, str):
                stack.append((ch, depth + 1))

    removed_count = 0
    warnings: list[str] = []

    # Remove comments / processing instructions and forbidden elements
    for el in list(doc.iter()):
        if not isinstance(el.tag, str):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
            continue
        lname = el.tag.split("}", 1)[-1].lower()
        if lname in _FORBIDDEN_HTML_TAGS:
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                removed_count += 1
            continue
        if lname == "link":
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                removed_count += 1
            continue
        if lname == "meta" and el.get("http-equiv"):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                removed_count += 1
            continue

        # Scrub event handlers and external URLs
        for attr_name, attr_val in list(el.attrib.items()):
            alower = attr_name.lower()
            vstrip = (attr_val or "").strip()
            if alower.startswith("on"):
                del el.attrib[attr_name]
                removed_count += 1
                continue
            if alower in _URL_HTML_ATTRS or alower.endswith(":href"):
                if lname == "a" and alower == "href":
                    # Neutralize clickable anchor hrefs in PDF preview if javascript/vbscript/file
                    if vstrip.lower().startswith(("javascript:", "vbscript:", "data:", "file:")):
                        del el.attrib[attr_name]
                        removed_count += 1
                else:
                    if vstrip.startswith("#") or _SAFE_INLINE_DATA_IMAGE_RE.match(vstrip):
                        continue
                    del el.attrib[attr_name]
                    removed_count += 1
            elif alower == "style":
                cleaned_style, n_css = _sanitize_css_text(vstrip)
                el.attrib[attr_name] = cleaned_style
                removed_count += n_css

        if lname == "style" and el.text:
            cleaned_css, n_css = _sanitize_css_text(el.text)
            el.text = cleaned_css
            removed_count += n_css

    if target_rtl:
        doc.set("dir", "rtl")
        for body in doc.findall(".//body"):
            if not body.get("dir"):
                body.set("dir", "rtl")

    head = doc.find("head")
    if head is None:
        head = etree.Element("head")
        doc.insert(0, head)
    has_charset = any(m.get("charset") for m in head.findall("meta"))
    if not has_charset:
        meta_el = etree.Element("meta", charset="utf-8")
        head.insert(0, meta_el)

    serialized = b"<!DOCTYPE html>\n" + lxml_html.tostring(doc, encoding="utf-8", method="html")
    warnings.append(
        "HTML rendered via offline-sanitized print adapter (html-offline-sanitized-v1); "
        "scripts, iframes, and external network assets/stylesheets were stripped."
    )
    return serialized, warnings, removed_count


def validate_and_sanitize_render_input(
    raw_bytes: bytes,
    declared_format: str,
    settings: SidecarSettings,
    *,
    target_rtl: bool = False,
) -> SanitizedInputResult:
    """Validate untrusted document bytes against format capability & security boundaries."""
    if not raw_bytes:
        raise SidecarSecurityError(
            "RENDER_EMPTY_INPUT",
            "Input artifact is empty (0 bytes).",
            http_status=400,
        )
    if len(raw_bytes) > settings.max_input_bytes:
        raise SidecarSecurityError(
            "RENDER_INPUT_TOO_LARGE",
            f"Input artifact ({len(raw_bytes)} bytes) exceeds sidecar limit ({settings.max_input_bytes} bytes).",
            http_status=413,
        )

    cap = get_visual_format_capability(declared_format)
    if not cap.supported or not cap.pdf_export_filter:
        raise SidecarSecurityError(
            "VISUAL_PREVIEW_FORMAT_UNSUPPORTED",
            cap.honest_explanation,
            http_status=422,
            diagnostics={"format": cap.format, "support_status": cap.support_status},
        )

    if cap.format in {"docx", "xlsx", "pptx"}:
        sanitized, warnings, ext_cnt, fld_cnt = _sanitize_ooxml_package(raw_bytes, cap.format, settings)
        return SanitizedInputResult(
            sanitized_bytes=sanitized,
            canonical_extension=cap.canonical_extension,
            pdf_export_filter=cap.pdf_export_filter,
            adapter_id=cap.adapter_id,
            warnings=warnings,
            sanitized_external_refs_count=ext_cnt,
            neutralized_fields_count=fld_cnt,
        )

    if cap.format == "html":
        sanitized_html, html_warnings, stripped_cnt = _sanitize_html_for_offline_adapter(
            raw_bytes,
            settings,
            target_rtl=target_rtl,
        )
        return SanitizedInputResult(
            sanitized_bytes=sanitized_html,
            canonical_extension=cap.canonical_extension,
            pdf_export_filter=cap.pdf_export_filter,
            adapter_id=cap.adapter_id,
            warnings=html_warnings,
            sanitized_external_refs_count=stripped_cnt,
            neutralized_fields_count=0,
        )

    raise SidecarSecurityError(
        "VISUAL_PREVIEW_FORMAT_UNSUPPORTED",
        cap.honest_explanation,
        http_status=422,
    )
