"""Deterministic synthetic SDLXLIFF (SDL Trados Studio) fixture builder.

Every fixture is generated in memory and is entirely synthetic (no customer, project or
vendor data). The shapes mirror the publicly documented SDLXLIFF structure:

* UTF-8 **BOM** + ``<?xml version="1.0" encoding="utf-8"?>``;
* root ``<xliff xmlns="urn:oasis:names:tc:xliff:document:1.2"
  xmlns:sdl="http://sdl.com/FileTypes/SdlXliff/1.0" version="1.2" sdl:version="1.0">``;
* ``<doc-info>`` / ``<sdl:file-info>`` / ``<sdl:filetype-info>`` / ``<sdl:tag-defs>`` header
  metadata;
* per unit: unsegmented ``<source>``, ``<seg-source>`` with ``<mrk mtype="seg" mid="N">``,
  ``<target>`` with the mirrored marks, then ``<sdl:seg-defs><sdl:seg id="N" …/></sdl:seg-defs>``;
* ``<sdl:cmt-defs>`` comments, ``<sdl:cxts>``/``<sdl:cxt>`` context, ``translate="no"`` units,
  unknown vendor metadata, inline ``g``/``bpt``/``ept``/``x``/``ph`` codes, RTL targets.

Adversarial variants (duplicate ids, nested segmentation, unsupported inline elements,
unsegmented translatable units, target/source mark mismatches, XXE, wrong namespace/version)
are provided for the security and rejection tests.
"""

from __future__ import annotations

XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"
SDL_NS = "http://sdl.com/FileTypes/SdlXliff/1.0"

BOM = "\ufeff"


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _root(
    *,
    xliff_ns: str = XLIFF_NS,
    version: str = "1.2",
    sdl_version: str = "1.0",
    declare_sdl: bool = True,
    doc_info: bool = True,
    extra_root_attrs: str = "",
) -> str:
    sdl_attr = f' xmlns:sdl="{SDL_NS}"' if declare_sdl else ""
    sdl_ver = f' sdl:version="{sdl_version}"' if declare_sdl and sdl_version else ""
    head = (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<xliff{sdl_attr} version="{version}"{sdl_ver} xmlns="{xliff_ns}"{extra_root_attrs}>'
    )
    if doc_info:
        head += (
            f'<doc-info xmlns="{SDL_NS}"><rep-defs><rep-def id="0">'
            '<entry tu="0" seg="0"/></rep-def></rep-defs></doc-info>'
        )
    return head


def _header(*, filetype_id: str = "Any XML v 1.0.0.0", extra: str = "") -> str:
    return (
        "<header>"
        f'<sdl:file-info><sdl:value key="SDL:FileId">synthetic-file-1</sdl:value>'
        '<sdl:value key="SDL:CreationDate">2026-01-05T09:00:00Z</sdl:value>'
        '<sdl:value key="SDL:OriginalFilePath">C:\\synthetic\\sample.xml</sdl:value>'
        '<sdl:value key="SDL:OriginalEncoding">UTF-8</sdl:value></sdl:file-info>'
        '<sdl:sniff-info><sdl:detected-encoding value="UTF-8"/>'
        '<sdl:detected-source-lang value="en-US"/></sdl:sniff-info>'
        f"<sdl:filetype-info><sdl:filetype-id>{esc(filetype_id)}</sdl:filetype-id>"
        "</sdl:filetype-info>"
        "<tag-defs><tag><st>bold</st></tag></tag-defs>"
        f"{extra}</header>"
    )


def _seg_defs(defs: list[dict]) -> str:
    items: list[str] = []
    for spec in defs:
        attrs = [f'id="{spec["mid"]}"']
        if spec.get("conf"):
            attrs.append(f'conf="{spec["conf"]}"')
        if spec.get("origin"):
            attrs.append(f'origin="{spec["origin"]}"')
        if spec.get("percent") is not None:
            attrs.append(f'percent="{spec["percent"]}"')
        if spec.get("locked"):
            attrs.append('locked="true"')
        if spec.get("text_match"):
            attrs.append(f'text-match="{spec["text_match"]}"')
        attrs.extend(spec.get("extra_attrs", []))
        children = ""
        if spec.get("prev_origin"):
            children += f'<sdl:prev-origin origin="{spec["prev_origin"]}"/>'
        children += (
            '<sdl:value key="SDL:SegmentIdentityHash">deadbeef</sdl:value>'
            '<sdl:value key="modified_on">2026-01-06 10:00:00</sdl:value>'
        )
        if spec.get("extra_children"):
            children += spec["extra_children"]
        items.append(f"<sdl:seg {' '.join(attrs)}>{children}</sdl:seg>")
    return f"<sdl:seg-defs>{''.join(items)}</sdl:seg-defs>"


def _unit(
    *,
    uid: str,
    segments: list[dict],
    translate: str | None = None,
    source_override: str | None = None,
    extra_attrs: str = "",
    extra_children: str = "",
    include_seg_defs: bool = True,
    notes: list[str] | None = None,
    source_lang: str | None = None,
) -> str:
    """One trans-unit. ``segments`` items: {mid, source, target?, conf?, locked?, origin?}."""
    attrs = f'id="{uid}"'
    if translate:
        attrs += f' translate="{translate}"'
    if source_lang:
        attrs += f' xml:lang="{source_lang}"'
    attrs += extra_attrs
    plain_source = (
        source_override
        if source_override is not None
        else "".join(seg.get("source", "") for seg in segments)
    )
    seg_source = "".join(
        f'<mrk mtype="seg" mid="{seg["mid"]}">{seg["source"]}</mrk>' for seg in segments
    )
    target_inner = "".join(
        f'<mrk mtype="seg" mid="{seg["mid"]}">{seg.get("target", "")}</mrk>'
        for seg in segments
    )
    parts = [f"<trans-unit {attrs}>", f"<source>{plain_source}</source>"]
    parts.append(f"<seg-source>{seg_source}</seg-source>")
    parts.append(f"<target>{target_inner}</target>")
    if include_seg_defs:
        parts.append(
            _seg_defs(
                [
                    {
                        "mid": seg["mid"],
                        "conf": seg.get("conf"),
                        "origin": seg.get("origin"),
                        "percent": seg.get("percent", 100 if seg.get("conf") else None),
                        "locked": seg.get("locked"),
                        "text_match": seg.get("text_match"),
                        "prev_origin": seg.get("prev_origin"),
                    }
                    for seg in segments
                ]
            )
        )
    for note in notes or []:
        parts.append(f"<note>{esc(note)}</note>")
    parts.append(extra_children)
    parts.append("</trans-unit>")
    return "".join(parts)


def _file(
    *,
    original: str = "sample.xml",
    source_lang: str = "en-US",
    target_lang: str | None = "fa-AF",
    datatype: str = "x-sdlfilterframework2",
    header: str | None = None,
    body_inner: str = "",
    extra_file_children: str = "",
    extra_attrs: str = "",
) -> str:
    attrs = [f'original="{esc(original)}"', f'source-language="{source_lang}"']
    if target_lang:
        attrs.append(f'target-language="{target_lang}"')
    if datatype:
        attrs.append(f'datatype="{datatype}"')
    attrs.append(extra_attrs)
    header = _header() if header is None else header
    return (
        f"<file {' '.join(a for a in attrs if a)}>{header}<body>{body_inner}</body>"
        f"{extra_file_children}</file>"
    )


def build_sdlxliff(
    body: str, *, bom: bool = True, root_kwargs: dict | None = None
) -> bytes:
    root_kwargs = root_kwargs or {}
    xml = _root(**root_kwargs) + body + "</xliff>"
    return ((BOM + xml) if bom else xml).encode("utf-8")


# ── Baseline documents ────────────────────────────────────────────────────


def basic_sdlxliff(*, pretranslated: bool = True, bom: bool = True) -> bytes:
    """Two units, three segments, Studio segment ids, one unit already signed off."""
    units = [
        _unit(
            uid="6b1f2c9e-0b1a-4d31-9d38-2a8a10f0a001",
            segments=[
                {
                    "mid": "1",
                    "source": "Framework agreement signed in 2026.",
                    "target": "قرارداد چارچوب در سال ۲۰۲۶ امضا شد."
                    if pretranslated
                    else "",
                    "conf": "Translated" if pretranslated else None,
                    "origin": "tm" if pretranslated else None,
                },
                {
                    "mid": "2",
                    "source": "Second sentence of the same paragraph.",
                    "target": "جمله دوم همان پاراگراف." if pretranslated else "",
                    "conf": "Draft" if pretranslated else None,
                    "origin": "interactive" if pretranslated else None,
                },
            ],
        ),
        _unit(
            uid="6b1f2c9e-0b1a-4d31-9d38-2a8a10f0a002",
            segments=[
                {
                    "mid": "3",
                    "source": "Independent unit with no translation.",
                    "target": "",
                    "conf": None,
                }
            ],
        ),
    ]
    return build_sdlxliff(_file(body_inner="".join(units)), bom=bom)


def multifile_sdlxliff() -> bytes:
    """Two Studio files (one nested in a group) with repeated segment ids per file."""
    f1 = _file(
        original="chapter1.xml",
        body_inner=_unit(
            uid="unit-a1",
            segments=[
                {
                    "mid": "1",
                    "source": "Chapter one paragraph.",
                    "target": "پاراگراف یک.",
                },
                {"mid": "2", "source": "Chapter one second segment.", "target": ""},
            ],
        ),
    )
    f2 = _file(
        original="chapter2.xml",
        body_inner='<group><sdl:cxts><sdl:cxt id="ctx-1"/>'
        '<sdl:node id="7"/></sdl:cxts>'
        + _unit(
            uid="unit-b1",
            segments=[
                {
                    "mid": "1",
                    "source": "Chapter two paragraph.",
                    "target": "پاراگراف دو.",
                },
                {"mid": "2", "source": "Chapter two second segment.", "target": ""},
            ],
        )
        + "</group>",
    )
    return build_sdlxliff(f1 + f2)


def state_variants_sdlxliff() -> bytes:
    """Every documented Studio ``conf`` value plus a locked and an unknown one."""
    segments = [
        {
            "mid": "1",
            "source": "Draft segment here.",
            "target": "قطعه پیش‌نویس.",
            "conf": "Draft",
            "origin": "interactive",
        },
        {
            "mid": "2",
            "source": "Translated segment here.",
            "target": "قطعه ترجمه‌شده.",
            "conf": "Translated",
            "origin": "tm",
        },
        {
            "mid": "3",
            "source": "Approved translation segment.",
            "target": "ترجمه تأیید شده.",
            "conf": "ApprovedTranslation",
            "origin": "interactive",
        },
        {
            "mid": "4",
            "source": "Approved sign-off segment.",
            "target": "تأیید نهایی.",
            "conf": "ApprovedSignOff",
            "origin": "interactive",
        },
        {
            "mid": "5",
            "source": "Rejected translation segment.",
            "target": "ترجمه ردشده.",
            "conf": "RejectedTranslation",
            "origin": "mt",
        },
        {
            "mid": "6",
            "source": "Rejected sign-off segment.",
            "target": "تأیید ردشده.",
            "conf": "RejectedSignOff",
            "origin": "interactive",
        },
        {
            "mid": "7",
            "source": "Locked segment text.",
            "target": "قطعه قفل‌شده.",
            "conf": "ApprovedTranslation",
            "origin": "interactive",
            "locked": True,
        },
        {
            "mid": "8",
            "source": "Unknown vendor state segment.",
            "target": "وضعیت ناشناخته.",
            "conf": "VendorMagicState",
            "origin": "interactive",
        },
    ]
    return build_sdlxliff(_file(body_inner=_unit(uid="state-unit", segments=segments)))


def inline_codes_sdlxliff() -> bytes:
    """Paired (``g``, ``bpt``/``ept``), standalone (``x``) and placeholder (``ph``) codes."""
    segments = [
        {
            "mid": "1",
            "source": (
                'Press <g id="1" ctype="bold">Start</g> then '
                '<ph id="ph2">{0}</ph> to continue.'
            ),
            "target": (
                'دکمه <g id="1" ctype="bold">شروع</g> را بزنید سپس '
                '<ph id="ph2">{0}</ph> ادامه دهید.'
            ),
            "conf": "Translated",
        },
        {
            "mid": "2",
            "source": 'See <bpt id="3" ctype="link">&lt;a href="x"&gt;</bpt>the portal'
            '<ept id="3">&lt;/a&gt;</ept> and <x id="4"/><x id="5"/> end.',
            "target": 'مشاهده <bpt id="3" ctype="link">&lt;a href="x"&gt;</bpt>پورتال'
            '<ept id="3">&lt;/a&gt;</ept> و <x id="4"/><x id="5"/> پایان.',
            "conf": "Translated",
        },
        {
            "mid": "3",
            "source": 'Total amount: <ph id="ph6">%s</ph> items.',
            "target": "",
            "conf": None,
        },
    ]
    # The <source> element carries the unsegmented text (codes stripped), as Studio writes it.
    return build_sdlxliff(
        _file(
            body_inner=_unit(
                uid="inline-unit",
                segments=segments,
                source_override="Press Start then {0} to continue.See the portal and   end."
                "Total amount: %s items.",
            )
        )
    )


def comments_and_context_sdlxliff() -> bytes:
    """``<sdl:cmt-defs>`` comments, ``sdl:cid`` anchors, ``sdl:cxts`` and unit notes."""
    cmt_defs = (
        '<sdl:cmt-defs><sdl:cmt id="3"><sdl:user name="Reviewer"/>'
        "<sdl:date>2026-01-07</sdl:date>"
        "<sdl:severity>High</sdl:severity>"
        "<sdl:text>Please verify the legal term.</sdl:text></sdl:cmt></sdl:cmt-defs>"
    )
    unit = _unit(
        uid="comment-unit",
        segments=[
            {
                "mid": "1",
                "source": "The supplier shall indemnify the buyer.",
                "target": (
                    '<mrk mtype="x-sdl-comment" sdl:cid="3">تأمین‌کننده باید خریدار را '
                    "غرامت دهد.</mrk>"
                ),
                "conf": "Translated",
            }
        ],
        source_override="The supplier shall indemnify the buyer.",
        notes=["Legal clause — reviewed by counsel."],
    )
    # The comment anchor must live INSIDE the target segment mark.
    unit = unit.replace(
        '<mrk mtype="seg" mid="1"><mrk mtype="x-sdl-comment" sdl:cid="3">',
        '<mrk mtype="seg" mid="1"><mrk mtype="x-sdl-comment" sdl:cid="3">',
    )
    return build_sdlxliff(
        _file(
            body_inner=unit,
            header=_header(extra=cmt_defs),
        )
    )


def no_seg_defs_sdlxliff() -> bytes:
    """Studio tolerates a unit without ``<sdl:seg-defs>``: it must import without crashing."""
    return build_sdlxliff(
        _file(
            body_inner=_unit(
                uid="no-seg-defs-unit",
                segments=[
                    {
                        "mid": "1",
                        "source": "Unit without Studio state records.",
                        "target": "",
                    },
                    {
                        "mid": "2",
                        "source": "Second segment of the same unit.",
                        "target": "",
                    },
                ],
                include_seg_defs=False,
            )
        )
    )


def partial_comment_anchor_sdlxliff() -> bytes:
    """A comment anchor covering only part of the target text (cannot be repositioned)."""
    return build_sdlxliff(
        _file(
            body_inner=_unit(
                uid="partial-comment-unit",
                segments=[
                    {
                        "mid": "1",
                        "source": "Alpha beta gamma.",
                        "target": (
                            'پیشوند <mrk mtype="x-sdl-comment" sdl:cid="9">آلفا</mrk> '
                            "بتا گاما."
                        ),
                        "conf": "Translated",
                    }
                ],
                source_override="Alpha beta gamma.",
            ),
            header=_header(
                extra='<sdl:cmt-defs><sdl:cmt id="9"><sdl:text>Partial anchor.</sdl:text>'
                "</sdl:cmt></sdl:cmt-defs>"
            ),
        )
    )


def protected_and_metadata_sdlxliff() -> bytes:
    """``translate="no"`` unit, unknown SDL metadata, ``alt-trans`` and ``note``."""
    protected = _unit(
        uid="protected-unit",
        segments=[{"mid": "1", "source": "DO NOT TRANSLATE", "target": ""}],
        translate="no",
    )
    translatable = _unit(
        uid="vendor-unit",
        segments=[
            {
                "mid": "1",
                "source": "Vendor annotated segment.",
                "target": "قطعه حاشیه‌نویسی‌شده.",
                "conf": "Translated",
            }
        ],
        extra_attrs=' sdl:vendor-attribute="keep-me"',
        extra_children=(
            '<sdl:vendor-metadata sdl:kind="opaque"><sdl:value key="x">y</sdl:value>'
            "</sdl:vendor-metadata>"
            '<alt-trans origin="tm"><source>Vendor annotated segment.</source>'
            "<target>قطعه حاشیه‌نویسی‌شده.</target></alt-trans>"
        ),
    )
    return build_sdlxliff(_file(body_inner=protected + translatable))


def rtl_sdlxliff(target_lang: str = "fa-AF") -> bytes:
    """RTL target (Dari/Pashto/Arabic) with an RTL translation."""
    samples = {
        "fa-AF": "قرارداد دولتی در کابل امضا شد.",
        "ps-AF": "دولتي تړون په کابل کې لاسلیک شو.",
        "ar": "تم توقيع العقد الحكومي في العاصمة.",
    }
    units = _unit(
        uid="rtl-unit",
        segments=[
            {
                "mid": "1",
                "source": "The public contract was signed in the capital.",
                "target": samples.get(target_lang, samples["fa-AF"]),
                "conf": "Translated",
            },
            {
                "mid": "2",
                "source": "Payment is due within 30 days.",
                "target": "",
                "conf": None,
            },
        ],
    )
    return build_sdlxliff(_file(target_lang=target_lang, body_inner=units))


def target_language_mismatch_sdlxliff() -> bytes:
    """File declares ps-AF while carrying Dari content (must not be imported)."""
    return build_sdlxliff(
        _file(
            target_lang="ps-AF",
            body_inner=_unit(
                uid="mismatch-unit",
                segments=[
                    {
                        "mid": "1",
                        "source": "Signed in 2026.",
                        "target": "در سال ۲۰۲۶ امضا شد.",
                        "conf": "Translated",
                    }
                ],
            ),
        )
    )


def placeholder_mismatch_target_sdlxliff() -> bytes:
    """Target drops a placeholder the source requires."""
    return build_sdlxliff(
        _file(
            body_inner=_unit(
                uid="ph-mismatch-unit",
                segments=[
                    {
                        "mid": "1",
                        "source": 'Value <ph id="ph1">{0}</ph> required.',
                        "target": "مقدار لازم است.",
                        "conf": "Translated",
                    },
                    {
                        "mid": "2",
                        "source": "Plain segment.",
                        "target": "قطعه ساده.",
                        "conf": "Translated",
                    },
                ],
                source_override="Value {0} required.Plain segment.",
            )
        )
    )


# ── Adversarial / rejection fixtures ──────────────────────────────────────


def plain_xliff_renamed_sdlxliff() -> bytes:
    """OASIS XLIFF 1.2 with no SDL namespace at all (extension must not be trusted)."""
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}">'
        '<file original="plain.xml" source-language="en-US" target-language="fa-AF" '
        'datatype="plaintext"><body>'
        '<trans-unit id="1"><source>Plain XLIFF unit.</source>'
        "<target>قطعه ساده.</target></trans-unit>"
        "</body></file></xliff>"
    )
    return xml.encode("utf-8")


def duplicate_mid_sdlxliff() -> bytes:
    body = _file(
        body_inner=_unit(
            uid="dup-unit",
            segments=[
                {"mid": "1", "source": "First.", "target": ""},
                {"mid": "1", "source": "Second.", "target": ""},
            ],
        )
    )
    return build_sdlxliff(body)


def missing_mid_sdlxliff() -> bytes:
    body = _file(
        body_inner=(
            '<trans-unit id="no-mid"><source>Text.</source><seg-source>'
            '<mrk mtype="seg">Text.</mrk></seg-source><target/></trans-unit>'
        )
    )
    return build_sdlxliff(body)


def duplicate_unit_id_sdlxliff() -> bytes:
    unit = _unit(uid="same-id", segments=[{"mid": "1", "source": "One.", "target": ""}])
    return build_sdlxliff(_file(body_inner=unit + unit.replace('mid="1"', 'mid="2"')))


def nested_seg_mark_sdlxliff() -> bytes:
    body = _file(
        body_inner=(
            '<trans-unit id="nested"><source>Outer inner.</source><seg-source>'
            '<mrk mtype="seg" mid="1">Outer <mrk mtype="seg" mid="2">inner</mrk></mrk>'
            "</seg-source><target/>"
            + _seg_defs([{"mid": "1", "conf": "Draft"}, {"mid": "2", "conf": "Draft"}])
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def unsupported_inline_sdlxliff() -> bytes:
    body = _file(
        body_inner=(
            '<trans-unit id="bad-inline"><source>Text.</source><seg-source>'
            '<mrk mtype="seg" mid="1">Text <sub id="1">subscript</sub>.</mrk>'
            "</seg-source><target/>"
            + _seg_defs([{"mid": "1", "conf": "Draft"}])
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def sdl_inline_namespaced_sdlxliff() -> bytes:
    """Vendor-namespaced inline markup: must be rejected, never silently unwrapped."""
    body = _file(
        body_inner=(
            '<trans-unit id="vendor-inline"><source>Text.</source><seg-source>'
            '<mrk mtype="seg" mid="1">Text <sdl:ph id="1"/> here.</mrk>'
            "</seg-source><target/>"
            + _seg_defs([{"mid": "1", "conf": "Draft"}])
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def unsegmented_sdlxliff() -> bytes:
    body = _file(
        body_inner=(
            '<trans-unit id="unsegmented"><source>Unsegmented unit text.</source>'
            "<target/></trans-unit>"
        )
    )
    return build_sdlxliff(body)


def target_marks_mismatch_sdlxliff() -> bytes:
    body = _file(
        body_inner=(
            '<trans-unit id="mark-mismatch"><source>One two.</source><seg-source>'
            '<mrk mtype="seg" mid="1">One</mrk><mrk mtype="seg" mid="2">two.</mrk>'
            "</seg-source><target>"
            '<mrk mtype="seg" mid="1">یک</mrk><mrk mtype="seg" mid="3">دو.</mrk>'
            "</target>"
            + _seg_defs([{"mid": "1", "conf": "Draft"}, {"mid": "2", "conf": "Draft"}])
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def duplicate_target_mid_sdlxliff(*, duplicate_completes_set: bool = False) -> bytes:
    """Two ``<target>`` marks with the same ``mid``.

    ``duplicate_completes_set=True`` builds the nastiest shape: the target carries the
    duplicated mark *plus* every source id, so the target's id **set** still equals the source
    set and a naive set comparison would accept the file while silently dropping a mark.
    """
    if duplicate_completes_set:
        target = (
            '<mrk mtype="seg" mid="1">یک</mrk>'
            '<mrk mtype="seg" mid="1">یک (تکراری)</mrk>'
            '<mrk mtype="seg" mid="2">دو.</mrk>'
        )
    else:
        target = '<mrk mtype="seg" mid="1">یک</mrk><mrk mtype="seg" mid="1">یک</mrk>'
    body = _file(
        body_inner=(
            '<trans-unit id="dup-target"><source>One two.</source><seg-source>'
            '<mrk mtype="seg" mid="1">One</mrk><mrk mtype="seg" mid="2">two.</mrk>'
            f"</seg-source><target>{target}</target>"
            + _seg_defs(
                [
                    {"mid": "1", "conf": "Translated"},
                    {"mid": "2", "conf": "Translated"},
                ]
            )
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def target_mark_without_mid_sdlxliff() -> bytes:
    """A ``<target>`` segmentation mark with no ``mid``: it cannot be paired."""
    body = _file(
        body_inner=(
            '<trans-unit id="no-mid-target"><source>One.</source><seg-source>'
            '<mrk mtype="seg" mid="1">One.</mrk></seg-source>'
            '<target><mrk mtype="seg">یک.</mrk></target>'
            + _seg_defs([{"mid": "1", "conf": "Translated"}])
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def unsegmented_target_text_sdlxliff() -> bytes:
    """``<target>`` text that lives outside any segment mark (cannot be paired)."""
    body = _file(
        body_inner=(
            '<trans-unit id="unsegmented-target"><source>One.</source><seg-source>'
            '<mrk mtype="seg" mid="1">One.</mrk></seg-source>'
            "<target>یک.</target>"
            + _seg_defs([{"mid": "1", "conf": "Translated"}])
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def _raw_pair_unit(unit_id: str, source_inner: str, target_inner: str) -> bytes:
    """Build a unit whose inline markup is written verbatim (for malformed-pair fixtures)."""
    return build_sdlxliff(
        _file(
            body_inner=(
                f'<trans-unit id="{unit_id}"><source>raw text</source>'
                f'<seg-source><mrk mtype="seg" mid="1">{source_inner}</mrk></seg-source>'
                f'<target><mrk mtype="seg" mid="1">{target_inner}</mrk></target>'
                + _seg_defs([{"mid": "1", "conf": "Draft"}])
                + "</trans-unit>"
            )
        )
    )


def bpt_closed_by_et_sdlxliff() -> bytes:
    """``<bpt id="1">`` closed by ``<et>`` — a different delimiter pair."""
    return _raw_pair_unit(
        "bad-pair-bpt-et",
        '<bpt id="1" ctype="bold">&lt;b&gt;</bpt>bold<et id="1">&lt;/b&gt;</et> end',
        "",
    )


def bx_closed_by_ept_sdlxliff() -> bytes:
    """``<bx id="2"/>`` closed by ``<ept>``."""
    return _raw_pair_unit(
        "bad-pair-bx-ept",
        '<bx id="2" ctype="link"/>link<ept id="2" ctype="link">&lt;/a&gt;</ept> end',
        "",
    )


def delimiter_id_mismatch_sdlxliff() -> bytes:
    """``<bpt id="1">`` closed by ``<ept id="9">``."""
    return _raw_pair_unit(
        "bad-id-pair",
        '<bpt id="1" ctype="bold">&lt;b&gt;</bpt>bold<ept id="9">&lt;/b&gt;</ept> end',
        "",
    )


def delimiter_partial_id_sdlxliff() -> bytes:
    """Only one half of the pair carries an ``id``: the pairing cannot be verified."""
    return _raw_pair_unit(
        "partial-id-pair",
        '<bpt id="1" ctype="bold">&lt;b&gt;</bpt>bold<ept>&lt;/b&gt;</ept> end',
        "",
    )


def missing_closer_sdlxliff() -> bytes:
    """``<bpt>`` with no closing element at all."""
    return _raw_pair_unit(
        "missing-closer",
        '<bpt id="1" ctype="bold">&lt;b&gt;</bpt>bold text end',
        "",
    )


def missing_opener_sdlxliff() -> bytes:
    """``<ept>`` with no opening element at all."""
    return _raw_pair_unit(
        "missing-opener",
        'plain text end<ept id="1">&lt;/b&gt;</ept>',
        "",
    )


def lone_isolated_it_sdlxliff() -> bytes:
    """A standalone isolated ``<it/>`` code (valid XLIFF 1.2, unsupported here)."""
    return _raw_pair_unit(
        "lone-it",
        'before <it id="1" ctype="x-term"/> after',
        "",
    )


def lone_isolated_et_sdlxliff() -> bytes:
    """A standalone isolated ``<et/>`` code with no counterpart."""
    return _raw_pair_unit(
        "lone-et",
        'before <et id="1" ctype="x-term"/> after',
        "",
    )


def paired_it_et_sdlxliff() -> bytes:
    """A valid, matched ``it``/``et`` pair (supported)."""
    return build_sdlxliff(
        _file(
            body_inner=(
                '<trans-unit id="paired-it-et"><source>before marked after</source>'
                '<seg-source><mrk mtype="seg" mid="1">before '
                '<it id="7" ctype="x-term">&lt;term&gt;</it>marked'
                '<et id="7" ctype="x-term">&lt;/term&gt;</et> after</mrk></seg-source>'
                '<target><mrk mtype="seg" mid="1"></mrk></target>'
                + _seg_defs([{"mid": "1", "conf": "Draft"}])
                + "</trans-unit>"
            )
        )
    )


def reused_inline_id_sdlxliff() -> bytes:
    """Two segments of one unit reuse inline code id ``1`` with different semantics.

    Segment ``mid="1"`` uses ``<g id="1" ctype="bold">``; segment ``mid="2"`` uses
    ``<g id="1" ctype="italic">``. Studio scopes code ids per segment, so each segment must
    keep its own code identity (a unit-wide lookup would bind segment 2 to segment 1's tag).
    Both segments ship an approved translation that keeps the code.
    """
    body = _file(
        body_inner=(
            '<trans-unit id="reused-inline-id">'
            "<source>Bold phrase.Italic phrase.</source>"
            "<seg-source>"
            '<mrk mtype="seg" mid="1"><g id="1" ctype="bold">Bold phrase.</g></mrk>'
            '<mrk mtype="seg" mid="2"><g id="1" ctype="italic">Italic phrase.</g></mrk>'
            "</seg-source>"
            "<target>"
            '<mrk mtype="seg" mid="1"><g id="1" ctype="bold">عبارت پررنگ.</g></mrk>'
            '<mrk mtype="seg" mid="2"><g id="1" ctype="italic">عبارت مورب.</g></mrk>'
            "</target>"
            + _seg_defs(
                [
                    {"mid": "1", "conf": "Translated"},
                    {"mid": "2", "conf": "Translated"},
                ]
            )
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def reused_inline_id_same_shape_sdlxliff() -> bytes:
    """Two segments reuse code id ``1`` with *identical* markup shape but different content.

    The shapes are indistinguishable by ``(element, id)`` alone (that is exactly the ambiguity
    a unit-wide identity lookup cannot resolve), so only segment-scoped resolution can pair
    each segment with its own code. Both targets are approved translations.
    """
    body = _file(
        body_inner=(
            '<trans-unit id="reused-same-shape">'
            "<source>Bold one.Bold two.</source>"
            "<seg-source>"
            '<mrk mtype="seg" mid="1"><g id="1" ctype="bold">Bold one.</g></mrk>'
            '<mrk mtype="seg" mid="2"><g id="1" ctype="bold">Bold two.</g></mrk>'
            "</seg-source>"
            "<target>"
            '<mrk mtype="seg" mid="1"><g id="1" ctype="bold">یکی پررنگ.</g></mrk>'
            '<mrk mtype="seg" mid="2"><g id="1" ctype="bold">دو پررنگ.</g></mrk>'
            "</target>"
            + _seg_defs(
                [
                    {"mid": "1", "conf": "Translated"},
                    {"mid": "2", "conf": "Translated"},
                ]
            )
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def _container_unit(unit_id: str, source_inner: str, target_inner: str) -> bytes:
    """Build a unit with a mirrored source/target segment (conf=Draft, no carry-over).

    Used for the container/delimiter interaction fixtures: what matters is the *structure*
    the inline walker sees, so the segment is left as a draft with an empty target.
    """
    return build_sdlxliff(
        _file(
            body_inner=(
                f'<trans-unit id="{unit_id}"><source>container text</source>'
                f'<seg-source><mrk mtype="seg" mid="1">{source_inner}</mrk></seg-source>'
                f'<target><mrk mtype="seg" mid="1">{target_inner}</mrk></target>'
                + _seg_defs([{"mid": "1", "conf": "Draft"}])
                + "</trans-unit>"
            )
        )
    )


def ept_inside_g_without_bpt_sdlxliff() -> bytes:
    """A ``g`` container holding an ``ept`` with no preceding ``bpt``.

    Regression shape: the closer used to pop the ``g`` container entry off the shared stack,
    mis-attribute the pair to ``<g>``/``<ept>`` and then raise an unhandled ``IndexError``
    when the ``g`` itself tried to pop.
    """
    return _container_unit(
        "ept-in-g",
        '<g id="9" ctype="bold">before<ept id="1">&lt;/b&gt;</ept>after</g>',
        "",
    )


def ex_inside_mrk_without_bx_sdlxliff() -> bytes:
    """A non-segmentation ``mrk`` container holding an ``ex`` with no preceding ``bx``."""
    return _container_unit(
        "ex-in-mrk",
        '<mrk mtype="x-term" id="5">term<ex id="2" ctype="link"/></mrk>',
        "",
    )


def g_with_valid_bpt_ept_sdlxliff() -> bytes:
    """Positive control: a ``g`` container with a correctly matched ``bpt``/``ept`` inside."""
    return _container_unit(
        "g-with-bpt-ept",
        '<g id="9" ctype="link">see <bpt id="1" ctype="bold">&lt;b&gt;</bpt>bold'
        '<ept id="1">&lt;/b&gt;</ept> here</g>',
        "",
    )


def nested_mrk_with_valid_it_et_sdlxliff() -> bytes:
    """Positive control: a nested non-seg ``mrk`` with a matched ``it``/``et`` pair inside."""
    return _container_unit(
        "mrk-with-it-et",
        '<mrk mtype="x-term" id="5">the <it id="3" ctype="italic">&lt;i&gt;</it>term'
        '<et id="3">&lt;/i&gt;</et> here</mrk>',
        "",
    )


def delimiter_crossing_container_sdlxliff() -> bytes:
    """A ``bpt`` opened outside a ``g`` and closed inside it (crossed pair)."""
    return _container_unit(
        "crossed-pair",
        '<bpt id="1" ctype="bold">&lt;b&gt;</bpt><g id="2">inner'
        '<ept id="1">&lt;/b&gt;</ept></g>',
        "",
    )


def bpt_in_g_closed_outside_sdlxliff() -> bytes:
    """``bpt`` opened inside a ``g`` and closed *after* the ``g`` (reverse crossing).

    Regression shape: the opener records container depth 1, the closer sees depth 0, and the
    crossing diagnostic then indexed an empty container stack — an unhandled ``IndexError``.
    """
    return _container_unit(
        "bpt-in-g-closed-outside",
        '<g id="9" ctype="bold"><bpt id="1" ctype="bold">&lt;b&gt;</bpt>Text</g>'
        '<ept id="1" ctype="bold">&lt;/b&gt;</ept>',
        "",
    )


def bx_in_mrk_closed_outside_sdlxliff() -> bytes:
    """``bx`` opened inside a non-segmentation ``mrk`` and closed after it."""
    return _container_unit(
        "bx-in-mrk-closed-outside",
        '<mrk mtype="x-term" id="5"><bx id="2" ctype="link"/>link</mrk>'
        '<ex id="2" ctype="link"/>',
        "",
    )


def delimiter_in_sibling_container_sdlxliff() -> bytes:
    """``bpt`` opened in one ``g`` and closed inside a *sibling* ``g`` (same depth)."""
    return _container_unit(
        "pair-across-siblings",
        '<g id="1" ctype="bold"><bpt id="3" ctype="bold">&lt;b&gt;</bpt>a</g>'
        '<g id="2" ctype="bold">b<ept id="3" ctype="bold">&lt;/b&gt;</ept></g>',
        "",
    )


def bpt_ept_outside_containers_sdlxliff() -> bytes:
    """Positive control: a matched ``bpt``/``ept`` pair entirely outside any container."""
    return _container_unit(
        "pair-outside-containers",
        'see <bpt id="1" ctype="bold">&lt;b&gt;</bpt>bold<ept id="1" ctype="bold">'
        "&lt;/b&gt;</ept> here",
        "",
    )


def delimiters_in_nested_containers_sdlxliff() -> bytes:
    """Positive control: matched pairs inside a ``g`` and inside a nested ``mrk``."""
    return _container_unit(
        "pairs-in-nested-containers",
        '<g id="1" ctype="link">a<bpt id="2" ctype="bold">&lt;b&gt;</bpt>b'
        '<ept id="2" ctype="bold">&lt;/b&gt;</ept>'
        '<mrk mtype="x-term" id="3">c<it id="4" ctype="italic">&lt;i&gt;</it>d'
        '<et id="4" ctype="italic">&lt;/i&gt;</et></mrk></g>',
        "",
    )


def duplicated_inline_id_in_one_segment_sdlxliff() -> bytes:
    """One segment repeats the same code identity (``<g id="1">`` twice, different types)."""
    body = _file(
        body_inner=(
            '<trans-unit id="ambiguous-inline-id"><source>a b</source>'
            '<seg-source><mrk mtype="seg" mid="1">'
            '<g id="1" ctype="bold">a</g><g id="1" ctype="italic">b</g>'
            "</mrk></seg-source>"
            '<target><mrk mtype="seg" mid="1">'
            '<g id="1" ctype="bold">الف</g><g id="1" ctype="italic">ب</g>'
            "</mrk></target>"
            + _seg_defs([{"mid": "1", "conf": "Translated"}])
            + "</trans-unit>"
        )
    )
    return build_sdlxliff(body)


def wrong_namespace_sdlxliff() -> bytes:
    body = _file(
        body_inner=_unit(
            uid="ns-unit", segments=[{"mid": "1", "source": "Text.", "target": ""}]
        )
    )
    return build_sdlxliff(
        body, root_kwargs={"xliff_ns": "urn:oasis:names:tc:xliff:document:2.0"}
    )


def wrong_version_sdlxliff() -> bytes:
    body = _file(
        body_inner=_unit(
            uid="ver-unit", segments=[{"mid": "1", "source": "Text.", "target": ""}]
        )
    )
    return build_sdlxliff(body, root_kwargs={"version": "2.0"})


def xxе_sdlxliff() -> bytes:
    """External entity / DTD declaration: must be rejected by the XML guard."""
    payload = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<!DOCTYPE xliff [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        f'<xliff xmlns:sdl="{SDL_NS}" version="1.2" sdl:version="1.0" xmlns="{XLIFF_NS}">'
        '<file original="xxe.xml" source-language="en-US" target-language="fa-AF" '
        'datatype="x-sdlfilterframework2"><body>'
        '<trans-unit id="xxe"><source>&xxe;</source><seg-source>'
        '<mrk mtype="seg" mid="1">&xxe;</mrk></seg-source><target/></trans-unit>'
        "</body></file></xliff>"
    )
    return payload.encode("utf-8")


def deep_nesting_sdlxliff(depth: int = 400) -> bytes:
    nested = "<group>" * depth + "</group>" * depth
    body = _file(
        body_inner=nested
        + _unit(
            uid="deep-unit", segments=[{"mid": "1", "source": "Text.", "target": ""}]
        )
    )
    return build_sdlxliff(body)


def empty_sdlxliff() -> bytes:
    return build_sdlxliff(_file(body_inner=""))
