"""Deterministic synthetic Adobe InDesign Markup (IDML) fixture builder.

Generates strictly synthetic, spec-informed IDML packages in memory (ZIP +
`mimetype` + `designmap.xml` + `Stories/*.xml` + `Spreads/*.xml` + resources)
containing zero customer data. Used for round-trip, identity, RTL and adversarial
archive tests across the IDML specialist workflow.
"""

from __future__ import annotations

import io
import zipfile

IDML_MIMETYPE = b"application/vnd.adobe.indesign-idml-package"
IDML_NS = "http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging"

_XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def _esc(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _run_xml(run: tuple) -> str:
    """Render one run tuple inside a CharacterStyleRange."""
    kind = run[0]
    if kind == "text":
        return f"<Content>{_esc(run[1])}</Content>"
    if kind == "bold":
        return (
            '<CharacterStyleRange AppliedStyleSheet="CharacterStyle/$ID/Strong">'
            f"<Content>{_esc(run[1])}</Content>"
            "</CharacterStyleRange>"
        )
    if kind == "br":
        return "<Br/>"
    if kind == "field":
        # Protected (non-translatable) field content: must never be extracted.
        return (
            '<Field Self="uField">'
            '<CharacterStyleRange AppliedStyleSheet="CharacterStyle/$ID/[No character style]">'
            f"<Content>{_esc(run[1])}</Content>"
            "</CharacterStyleRange>"
            "</Field>"
        )
    if kind == "link":
        dest, text = run[1], run[2]
        return (
            f'<HyperlinkTextObject Self="uLink" DestinationUniqueKey="{_esc(dest)}">'
            '<CharacterStyleRange AppliedStyleSheet="CharacterStyle/$ID/Hyperlink">'
            f"<Content>{_esc(text)}</Content>"
            "</CharacterStyleRange>"
            "</HyperlinkTextObject>"
        )
    raise ValueError(f"unknown run kind {kind!r}")


def _paragraph_xml(block: dict) -> str:
    style = block.get("style", "ParagraphStyle/$ID/[No paragraph style]")
    runs = "".join(_run_xml(r) for r in block.get("runs", []))
    return (
        f'<ParagraphStyleRange AppliedStyleSheet="{_esc(style)}" PointSize="11">'
        f"{runs}</ParagraphStyleRange>"
    )


def _table_xml(rows: list[list[str]]) -> str:
    cells_xml = []
    for r_idx, row in enumerate(rows):
        row_cells = []
        for c_idx, text in enumerate(row):
            row_cells.append(
                f'<Cell Self="uCell{r_idx}_{c_idx}">'
                '<ParagraphStyleRange AppliedStyleSheet="ParagraphStyle/$ID/TableBody">'
                '<CharacterStyleRange AppliedStyleSheet="CharacterStyle/$ID/[No character style]">'
                f"<Content>{_esc(text)}</Content>"
                "</CharacterStyleRange></ParagraphStyleRange></Cell>"
            )
        cells_xml.append(f'<Row Self="uRow{r_idx}">{"".join(row_cells)}</Row>')
    return f'<Table Self="uTable">{"".join(cells_xml)}</Table>'


def build_story_xml(*, self_id: str, blocks: list[dict]) -> bytes:
    """Build one `Stories/*.xml` file.

    Block forms:
      {"type": "p", "style": str|None, "runs": [run, ...]}
      {"type": "table", "rows": [[cell_text, ...], ...]}
    Run forms (tuples): ("text", s) | ("bold", s) | ("br",) | ("field", s) | ("link", dest, s)
    """
    parts: list[str] = []
    for block in blocks:
        if block.get("type") == "table":
            parts.append(_table_xml(block["rows"]))
        else:
            parts.append(_paragraph_xml(block))
    body = "".join(parts)
    return (
        f'{_XML_DECL}<idPkg:Story xmlns:idPkg="{IDML_NS}" Self="{self_id}">{body}</idPkg:Story>'
    ).encode("utf-8")


def build_designmap_xml(story_entries: list[str], spread_entries: list[str]) -> bytes:
    story_refs = "".join(f'<idml:Story href="{name}"/>' for name in story_entries)
    spread_refs = "".join(f'<idml:Spread href="{name}"/>' for name in spread_entries)
    return (
        f'{_XML_DECL}<Document xmlns:idml="{IDML_NS}">'
        f'<idml:Metadata><idml:Title>Synthetic IDML Fixture</idml:Title></idml:Metadata>'
        f'<idml:Stories>{story_refs}</idml:Stories>'
        f'<idml:Spreads>{spread_refs}</idml:Spreads>'
        f"</Document>"
    ).encode("utf-8")


def build_container_xml() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
        '<rootfiles><rootfile full-path="designmap.xml" '
        'media-type="application/vnd.adobe.indesign-idml-package"/></rootfiles></container>'
    ).encode("utf-8")


def build_spread_xml(self_id: str, text_frame_count: int = 2) -> bytes:
    frames = "".join(
        f'<TextFrame Self="{self_id}_TF{i}"><Properties>'
        f"<PathGeometry><GeometryPathType><PathPointArray>"
        f'<PathPointType Anchor="0 0"/><PathPointType Anchor="100 0"/>'
        f"</PathPointArray></GeometryPathType></PathGeometry></Properties></TextFrame>"
        for i in range(text_frame_count)
    )
    return (
        f'{_XML_DECL}<idPkg:Spread xmlns:idPkg="{IDML_NS}" Self="{self_id}">{frames}</idPkg:Spread>'
    ).encode("utf-8")


def default_stories() -> list[tuple[str, list[dict]]]:
    """Representative corpus: multi-story, styles, breaks, hyperlink, field, table, RTL."""
    english_story = [
        {
            "type": "p",
            "style": "ParagraphStyle/$ID/Heading1",
            "runs": [("text", "Procurement Framework Agreement 2026")],
        },
        {
            "type": "p",
            "style": "ParagraphStyle/$ID/Body Text",
            "runs": [
                ("text", "The supplier shall deliver all services by the agreed deadline. "),
                ("bold", "Payment terms are non-negotiable"),
                ("text", " with {var} retained verbatim."),
            ],
        },
        {"type": "p", "style": "ParagraphStyle/$ID/Body Text", "runs": [("br",)]},
        {
            "type": "p",
            "style": "ParagraphStyle/$ID/Body Text",
            "runs": [
                ("text", "Refer to the "),
                ("link", "dest-portal-2026", "supplier portal"),
                ("text", " for milestone details."),
            ],
        },
        {
            "type": "p",
            "style": "ParagraphStyle/$ID/Body Text",
            "runs": [("text", "Page "), ("field", "%%PAGE%%"), ("text", " of this dossier.")],
        },
        {
            "type": "table",
            "rows": [
                ["Milestone", "Owner", "Due"],
                ["Terminology prep", "Lead linguist", "3 days"],
                ["Bilingual review", "Senior reviewer", "5 days"],
            ],
        },
    ]
    rtl_story = [
        {
            "type": "p",
            "style": "ParagraphStyle/$ID/Body Text",
            "runs": [
                ("text", "قرارداد خدمات تدارکاتی کابل ۲۰۲۶ مطابق معیارهای ترجمه تنظیم شده است."),
            ],
        },
        {
            "type": "p",
            "style": "ParagraphStyle/$ID/Body Text",
            "runs": [
                ("text", "د د کابل تدارکاتو او ژباړې پروژه په دې بهڼه ژباړه بشپړېږي."),
            ],
        },
        {
            "type": "p",
            "style": "ParagraphStyle/$ID/Body Text",
            "runs": [
                ("text", "اتفاقية خدمات الترجمة المعتمدة في المكتب المركزي لعام 2026."),
            ],
        },
    ]
    second_story = [
        {
            "type": "p",
            "style": "ParagraphStyle/$ID/Caption",
            "runs": [("text", "Appendix B: customs clearance certificate reference 4491.")],
        }
    ]
    return [
        ("Story_uEnglish1", english_story),
        ("Story_uRTL2", rtl_story),
        ("Story_uAppendix3", second_story),
    ]


def build_idml_package(
    *,
    stories: list[tuple[str, list[dict]]] | None = None,
    spread_count: int = 2,
    story_order: list[str] | None = None,
    omit_designmap: bool = False,
    mimetype_value: bytes = IDML_MIMETYPE,
    corrupt_story: str | None = None,
    extra_entries: list[tuple[str, bytes]] | None = None,
    include_container: bool = True,
) -> bytes:
    """Assemble a complete synthetic IDML package."""
    story_specs = stories if stories is not None else default_stories()
    story_entries = [f"Stories/{name}.xml" for name, _ in story_specs]
    spread_entries = [f"Spreads/Spread_{i + 1}.xml" for i in range(spread_count)]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:

        def add(name: str, data: bytes, *, stored: bool = False) -> None:
            compression = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            zf.writestr(name, data, compress_type=compression)

        add("mimetype", mimetype_value, stored=True)
        if include_container:
            add("META-INF/container.xml", build_container_xml())
        if not omit_designmap:
            order = story_order if story_order is not None else story_entries
            add("designmap.xml", build_designmap_xml(order, spread_entries))
        add("Resources/Styles.xml", (
            f'{_XML_DECL}<idPkg:Styles xmlns:idPkg="{IDML_NS}"/>'
        ).encode("utf-8"))
        for (name, blocks), entry in zip(story_specs, story_entries):
            if corrupt_story == name:
                add(entry, b'<?xml version="1.0"?><idPkg:Story xmlns:idPkg="' + IDML_NS.encode() + b'"><broken>')
            else:
                add(entry, build_story_xml(self_id=name, blocks=blocks))
        for idx, entry in enumerate(spread_entries):
            add(entry, build_spread_xml(f"uSpread{idx + 1}"))
        for name, data in (extra_entries or []):
            add(name, data)
    return buf.getvalue()


def build_idml_zip_bomb(extra_zeros: int = 400_000) -> bytes:
    """Valid IDML plus a highly compressible oversized entry (ratio guard)."""
    return build_idml_package(
        extra_entries=[("Resources/HugeCache.bin", b"\x00" * extra_zeros)]
    )


def build_idml_traversal_package() -> bytes:
    """Valid IDML plus a path-traversal entry name."""
    return build_idml_package(extra_entries=[("../escape.txt", b"pwned")])


def build_idml_symlink_package() -> bytes:
    """Valid IDML plus a symlink entry (unix mode bits)."""
    base = build_idml_package()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        with zipfile.ZipFile(io.BytesIO(base), "r") as src:
            for info in src.infolist():
                out.writestr(info, src.read(info.filename))
            link_info = zipfile.ZipInfo("Links/evil-link")
            link_info.external_attr = (0o120777 << 16)  # S_IFLNK | 0777
            out.writestr(link_info, "/etc/passwd")
    return buf.getvalue()


def build_ooxml_disguised_as_idml() -> bytes:
    """OPC/OOXML package renamed with an .idml extension (cross-format disguise)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("_rels/.rels", b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
        zf.writestr("word/document.xml", b"<w:document xmlns:w='x'/>")
    return buf.getvalue()
