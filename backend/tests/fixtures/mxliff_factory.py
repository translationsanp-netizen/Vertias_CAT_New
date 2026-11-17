"""Deterministic synthetic Phrase/Memsource MXLIFF fixture builder.

Every fixture is generated in memory and is entirely synthetic (no customer, project or vendor
data). The shapes mirror the publicly documented and publicly observed MXLIFF structure (see
``docs/mxliff-phrase-workflow.md`` §0 for the evidence record):

* plain UTF-8 XML, ``<?xml version="1.0" encoding="UTF-8"?>``;
* root ``<xliff xmlns="urn:oasis:names:tc:xliff:document:1.2"
  xmlns:m="http://www.memsource.com/mxlf/2.0" version="1.2" m:version="2.9" m:level="1">``;
* ``<file original=… source-language=… target-language=… datatype="x-undefined"
  m:task-id=… m:file-format="DOC">`` with a ``<header>`` carrying ``<note>``,
  ``<m:metadata-schema>`` and the CDATA ``in-ctx-preview-skel`` skeleton;
* ``<body>`` → ``<group id m:para-id>`` → ``<trans-unit id="<task>#<n>" m:confirmed=…
  m:locked=… m:score=… m:trans-origin=…>`` → ``<source>``/``<target>`` with **text-token inline
  marks** (``{1}``, ``{2>…<2}``, ``{i>…<i}``), ``<alt-trans>`` suggestions,
  ``<m:tunit-metadata>``/``<m:tunit-target-metadata>``, ``<m:latest-trans-props>``,
  ``<m:editing-stats>``, ``<m:annotations>``, ``<m:comment>`` and ``<m:metadata>``;
* trailing ``<m:extra><m:users>`` block.

Adversarial variants (duplicate/missing unit ids, multiple sources/targets, ``seg-source``,
``mrk``, XLIFF inline elements in a segment, non-Phrase namespaces, unknown states, unbalanced
mark tokens, XXE, wrong namespace/version) exist for the security and rejection tests.
"""

from __future__ import annotations

XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"
MX_NS = "http://www.memsource.com/mxlf/2.0"
MQ_NS = "MQXliff"

BOM = "\ufeff"


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def root(
    *,
    level: str = "1",
    mx_version: str = "2.9",
    version: str = "1.2",
    xliff_ns: str = XLIFF_NS,
    declare_mx: bool = True,
    mx_ns: str = MX_NS,
    extra_root_attrs: str = "",
    doctype: str = "",
    include_level: bool = True,
) -> str:
    mx = f' xmlns:m="{mx_ns}"' if declare_mx else ""
    level_attr = f' m:level="{level}"' if include_level else ""
    return (
        f"{doctype}"
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<xliff xmlns="{xliff_ns}"{mx} version="{version}" m:version="{mx_version}"'
        f"{level_attr}{extra_root_attrs}>\n"
    )


def _marks(marks: dict[str, str], *, target: bool) -> str:
    if not marks:
        return ""
    wrapper = "m:tunit-target-metadata" if target else "m:tunit-metadata"
    body = "".join(
        f'<m:mark id="{esc(mid)}"><m:content>{esc(content)}</m:content></m:mark>'
        for mid, content in marks.items()
    )
    return f"<{wrapper}>{body}</{wrapper}>"


def unit(
    *,
    uid: str,
    source: str,
    target: str | None = "Synthetic target segment.",
    confirmed: str | None = "1",
    level_edited: str = "false",
    locked: bool = False,
    locked_value: str | None = None,
    translate: str | None = None,
    score: str = "0",
    gross_score: str = "0",
    trans_origin: str = "null",
    trans_origin_detail: str | None = None,
    para_id: str = "0",
    extra_attrs: str = "",
    source_marks: dict[str, str] | None = None,
    target_marks: dict[str, str] | None = None,
    alt_trans: str | None = None,
    extras: str = "",
    include_editing_stats: bool = True,
    include_context: bool = True,
    notes: list[str] | None = None,
    source_attrs: str = 'xml:space="preserve"',
    target_attrs: str = 'xml:space="preserve"',
    omit_target: bool = False,
    raw_source_xml: str | None = None,
    raw_target_xml: str | None = None,
) -> str:
    """One Phrase trans-unit (one segment)."""
    attrs = f'id="{esc(uid)}"'
    if translate is not None:
        attrs += f' translate="{translate}"'
    if confirmed is not None:
        attrs += f' m:confirmed="{esc(confirmed)}"'
    if locked_value is not None:
        attrs += f' m:locked="{esc(locked_value)}"'
    elif locked:
        attrs += ' m:locked="true"'
        if translate is None:
            attrs += ' translate="no"'
    else:
        attrs += ' m:locked="false"'
    attrs += f' m:score="{esc(score)}" m:gross-score="{esc(gross_score)}"'
    attrs += f' m:trans-origin="{esc(trans_origin)}"'
    if trans_origin_detail is not None:
        attrs += f' m:trans-origin-detail="{esc(trans_origin_detail)}"'
    attrs += (
        f' m:level-edited="{esc(level_edited)}" m:para-id="{esc(para_id)}"'
        ' m:created-at="1775268971135" m:created-by="42"'
        ' m:modified-at="1775269133659" m:modified-by="42"'
    )
    attrs += extra_attrs

    body = ""
    if include_context:
        body += (
            "<context-group>"
            '<context context-type="x-file-part">word/document.xml::body</context>'
            "</context-group>"
        )
    if raw_source_xml is not None:
        body += raw_source_xml
    else:
        body += f"<source {source_attrs}>{esc(source)}</source>"
    if raw_target_xml is not None:
        body += raw_target_xml
    elif not omit_target:
        body += f"<target {target_attrs}>{esc(target or '')}</target>"
    if alt_trans is not None:
        body += alt_trans
    elif target is not None and not omit_target:
        body += (
            '<alt-trans origin="memsource-tm" match-quality="0.99">'
            f"<target>{esc(str(target))}</target></alt-trans>"
        )
    for note in notes or []:
        body += f"<note from=\"synthetic\">{esc(note)}</note>"
    body += _marks(source_marks or {}, target=False)
    body += _marks(target_marks or {}, target=True)
    if include_editing_stats:
        body += (
            "<m:editing-stats><m:thinking-time>923</m:thinking-time>"
            "<m:editing-time>1258</m:editing-time></m:editing-stats>"
        )
    body += extras
    return f"<trans-unit {attrs}>{body}</trans-unit>\n"


def group(
    *,
    gid: str = "0",
    para_id: str = "0",
    units: str = "",
    context: str | None = None,
    preview_metadata: str = "",
    props: str = "",
) -> str:
    body = ""
    if context is not None:
        body += context
    body += preview_metadata
    body += props
    body += units
    return f'<group id="{esc(gid)}" m:para-id="{esc(para_id)}">{body}</group>\n'


def header(
    *,
    skeleton: bool = True,
    skeleton_prefixed: bool = True,
    metadata_schema: bool = False,
    notes: list[str] | None = None,
) -> str:
    body = "".join(
        f'<note m:id="n{i}" m:category="reference">{esc(note)}</note>'
        for i, note in enumerate(notes or [])
    )
    if metadata_schema:
        body += (
            "<m:metadata-schema><m:fields>"
            '<m:field id="3" type="text"><m:name>Domain</m:name></m:field>'
            "</m:fields></m:metadata-schema>"
        )
    if skeleton:
        tag = "m:in-ctx-preview-skel" if skeleton_prefixed else "in-ctx-preview-skel"
        body += (
            f'<{tag} bilingual="false" size="123">'
            "<![CDATA[<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
            '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
            '<p><span id="m-tgroup_0" class="m-tgroup"></span></p>'
            "</body></html>]]>"
            f"</{tag}>"
        )
    return f"<header>{body}</header>"


def file_element(
    *,
    original: str = "SYNTHETIC_01.docx",
    units: str = "",
    source_lang: str | None = "en-us",
    target_lang: str | None = "it-it",
    task_id: str = "SYNTH_TASK_1",
    file_format: str = "DOC",
    body: str | None = None,
    header_xml: str | None = None,
    extra_attrs: str = "",
) -> str:
    attrs = f'original="{esc(original)}" datatype="x-undefined"'
    if source_lang:
        attrs += f' source-language="{esc(source_lang)}"'
    if target_lang:
        attrs += f' target-language="{esc(target_lang)}"'
    attrs += (
        f' m:task-id="{esc(task_id)}" m:file-format="{esc(file_format)}"'
        ' m:project-uid="SYNTH_PROJECT" m:job-uid="SYNTH_JOB"'
        ' m:begin-group-id="0" m:end-group-id="9" m:transmem-ignore-tag-metadata="yes"'
    )
    attrs += extra_attrs
    body_inner = body if body is not None else group(units=units)
    return (
        f"<file {attrs}>\n{header_xml if header_xml is not None else header()}\n"
        f"<body>\n{body_inner}</body>\n</file>\n"
    )


def extra_users(users: list[tuple[str, str]] | None = None) -> str:
    entries = "".join(
        f'<m:user id="{esc(uid)}" uid="{esc(uid)}u" username="{esc(name)}" '
        f'fullname="{esc(name.title())}"/>'
        for uid, name in (users or [("42", "synthetic.user")])
    )
    return f"<m:extra><m:users>{entries}</m:users></m:extra>\n"


def document(
    *,
    files: str = "",
    root_xml: str | None = None,
    extra: str | None = None,
    bom: bool = False,
) -> str:
    head = root_xml if root_xml is not None else root()
    tail = extra if extra is not None else extra_users()
    return f"{BOM if bom else ''}{head}{files}{tail}</xliff>\n"


# ── well-formed fixtures ─────────────────────────────────────────────────


def basic_mxliff() -> str:
    units = unit(
        uid="SYNTH_TASK_1:0",
        source="Synthetic source segment.",
        target="Segmento sintetico.",
        confirmed="1",
        source_marks={"1": "&lt;w:bookmarkStart w:id=&quot;0&quot;/&gt;"},
        target_marks={"1": "&lt;w:bookmarkStart w:id=&quot;0&quot;/&gt;"},
    ) + unit(
        uid="SYNTH_TASK_1:1",
        source="Second synthetic segment.",
        target="Secondo segmento sintetico.",
        confirmed="0",
        trans_origin="mt",
        score="0.85",
        gross_score="0.8",
    )
    return document(files=file_element(units=units))


def workflow_levels_mxliff(*, level: str = "3") -> str:
    """One unit per verified confirmation state, on a review-level file."""
    rows = [
        ("0", "Not confirmed at all.", ""),
        ("1", "Confirmed at the translation step.", "translated"),
        ("2", "Confirmed at the first review step.", "reviewed"),
        ("3", "Confirmed at the final review step.", "reviewed"),
    ]
    units = ""
    for index, (confirmed, source, _status) in enumerate(rows):
        units += unit(
            uid=f"SYNTH_TASK_1:{index}",
            source=source,
            target=f"Tradotto: {source}",
            confirmed=confirmed,
            para_id=str(index),
        )
    return document(files=file_element(units=units), root_xml=root(level=level))


def inline_marks_mxliff() -> str:
    """Numeric standalone/paired marks, a letter-id intrinsic pair and a placeholder."""
    source = "{1}{2>grassetto tradotto<2} e {i>Page <i}{3} con {{user}}."
    target = "{1}{2>grassetto<2} e {i>Pagina <i}{3} con {{user}}."
    units = unit(
        uid="SYNTH_TASK_1:0",
        source=source,
        target=target,
        confirmed="1",
        source_marks={
            "1": "&lt;w:bookmarkStart w:id=&quot;0&quot;/&gt;",
            "2": "&lt;w:rPr&gt;&lt;w:b/&gt;&lt;/w:rPr&gt;",
            "3": "&lt;w:br/&gt;",
        },
        target_marks={
            "1": "&lt;w:bookmarkStart w:id=&quot;0&quot;/&gt;",
            "2": "&lt;w:rPr&gt;&lt;w:b/&gt;&lt;/w:rPr&gt;",
            "3": "&lt;w:br/&gt;",
        },
    )
    return document(files=file_element(units=units))


def noncanonical_mark_ids_mxliff() -> str:
    """Vendor mark ids that do not start at 1 — platform codes are allocated independently.

    Documents the distinction the filter relies on: the platform tag code (`x1`, `g1`, `g2`) is a
    positional counter, while the Phrase vendor id (5, 6, 7) lives in `native_ref` and is what the
    deliverable must keep.
    """
    units = unit(
        uid="SYNTH:0",
        source="{5} ciao {6>mondo<6} e {7>pagina<7}.",
        target="{5} ciao {6>mondo<6}.",
        confirmed="1",
        source_marks={
            "5": "&lt;w:tab/&gt;",
            "6": "&lt;w:b/&gt;",
            "7": "&lt;w:i/&gt;",
        },
        target_marks={"5": "&lt;w:tab/&gt;", "6": "&lt;w:b/&gt;"},
    )
    return document(files=file_element(units=units))


def nested_marks_mxliff() -> str:
    units = unit(
        uid="SYNTH_TASK_1:0",
        source="{1>prima {2>dentro<2} dopo<1}",
        target="{1>prima {2>dentro<2} dopo<1}",
        confirmed="1",
    )
    return document(files=file_element(units=units))


def placeholder_mxliff() -> str:
    units = unit(
        uid="SYNTH_TASK_1:0",
        source="Hello {{user}}, you have %s new ${message} items.",
        target="Ciao {{user}}, hai %s nuovi ${message} elementi.",
        confirmed="1",
    )
    return document(files=file_element(units=units))


def metadata_mxliff() -> str:
    """Note, metadata schema, annotations, deprecated comment, custom metadata, users."""
    unit_xml = unit(
        uid="SYNTH_TASK_1:0",
        source="Segment with Phrase metadata.",
        target="Segmento con metadati Phrase.",
        confirmed="1",
        notes=["Phrase note for the translator."],
        extras=(
            "<m:latest-trans-props>"
            '<m:trans-prop name="score">0.99</m:trans-prop>'
            '<m:trans-prop name="origin">tm</m:trans-prop>'
            "</m:latest-trans-props>"
            '<m:annotations><m:annotation category="SYNTH" type="translate" '
            'offset="0" position="0"><m:text>Annotation text</m:text>'
            "</m:annotation></m:annotations>"
            '<m:comment created-at="1775268971135" created-by="42" resolved="false">'
            "Deprecated comment payload</m:comment>"
            '<m:metadata><m:fields><m:field rid="3">Legal</m:field></m:fields></m:metadata>'
        ),
    )
    header_xml = header(metadata_schema=True, notes=["File-level Phrase note."])
    return document(
        files=file_element(units=unit_xml, header_xml=header_xml),
        extra=extra_users([("42", "synthetic.user"), ("43", "reviewer.user")]),
    )


def metadata_with_unprefixed_skeleton_mxliff() -> str:
    """Phrase writes `in-ctx-preview-skel` both prefixed and unprefixed."""
    return document(
        files=file_element(
            units=unit(uid="SYNTH_TASK_1:0", source="One.", target="Uno.", confirmed="1"),
            header_xml=header(skeleton_prefixed=False),
        )
    )


def protected_and_locked_mxliff() -> str:
    units = (
        unit(
            uid="SYNTH_TASK_1:0",
            source="Locked segment.",
            target="Segmento bloccato.",
            confirmed="3",
            locked=True,
        )
        + unit(
            uid="SYNTH_TASK_1:1",
            source="Translate-no segment.",
            target="Segmento protetto.",
            confirmed="1",
            translate="no",
        )
        + unit(
            uid="SYNTH_TASK_1:2",
            source="Editable segment.",
            target="Segmento modificabile.",
            confirmed="1",
        )
    )
    return document(files=file_element(units=units), root_xml=root(level="3"))


def multifile_mxliff() -> str:
    files = file_element(
        original="doc_a.docx",
        task_id="SYNTH_A",
        units=unit(uid="SYNTH_A:0", source="Alpha.", target="Alfa.", confirmed="1"),
    ) + file_element(
        original="doc_b.docx",
        task_id="SYNTH_B",
        units=unit(uid="SYNTH_B:0", source="Beta.", target="Beta it.", confirmed="1"),
    )
    return document(files=files)


def unstable_id_mxliff(*, task_id: str = "SYNTH_TASK_1") -> str:
    """The same document exported twice: only the per-download task uid changes."""
    units = unit(
        uid=f"{task_id}:0", source="Stable identity.", target="Identita stabile.", confirmed="1"
    ) + unit(uid=f"{task_id}:1", source="Second unit.", target="Seconda unita.", confirmed="1")
    return document(files=file_element(units=units, task_id=task_id))


def empty_unit_mxliff() -> str:
    units = unit(
        uid="SYNTH_TASK_1:0", source="", target="", confirmed="0"
    ) + unit(uid="SYNTH_TASK_1:1", source="Real text.", target="Testo.", confirmed="1")
    return document(files=file_element(units=units))


def rtl_mxliff() -> str:
    units = unit(
        uid="SYNTH_TASK_1:0",
        source="Synthetic RTL source.",
        target="ترجمة اصطناعية للاختبار.",
        confirmed="1",
    )
    return document(files=file_element(units=units))


def unknown_confirmed_mxliff(value: str = "banana") -> str:
    return document(
        files=file_element(
            units=unit(
                uid="SYNTH_TASK_1:0",
                source="Unknown state.",
                target="Stato sconosciuto.",
                confirmed=value,
            )
        )
    )


def inconsistent_confirmed_mxliff() -> str:
    """`m:confirmed` above the file's own `m:level` is internally inconsistent."""
    return document(
        files=file_element(
            units=unit(
                uid="SYNTH_TASK_1:0",
                source="Inconsistent state.",
                target="Stato incoerente.",
                confirmed="3",
            )
        ),
        root_xml=root(level="1"),
    )


def unknown_lock_value_mxliff() -> str:
    units = unit(
        uid="SYNTH_TASK_1:0",
        source="Unknown lock.",
        target="Blocco sconosciuto.",
        confirmed="1",
        locked_value="maybe",
    ) + unit(
        uid="SYNTH_TASK_1:1",
        source="Editable neighbour.",
        target="Vicino modificabile.",
        confirmed="1",
    )
    return document(files=file_element(units=units))


def no_units_mxliff() -> str:
    return document(files=file_element(units=""))


# ── dialect-confusion fixtures ───────────────────────────────────────────


def generic_xliff_without_mx_markers() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<xliff xmlns="{XLIFF_NS}" version="1.2">'
        '<file original="plain.xlf" source-language="en-US" target-language="it-IT" '
        'datatype="plaintext"><body><trans-unit id="1"><source>Plain.</source>'
        "<target>Piano.</target></trans-unit></body></file></xliff>\n"
    )


def plain_xliff_renamed_mxliff() -> str:
    return generic_xliff_without_mx_markers()


def unused_mx_namespace_mxliff() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<xliff xmlns="{XLIFF_NS}" xmlns:m="{MX_NS}" version="1.2">'
        '<file original="plain.xlf" source-language="en-US" target-language="it-IT" '
        'datatype="plaintext"><body><trans-unit id="1"><source>Plain.</source>'
        "<target>Piano.</target></trans-unit></body></file></xliff>\n"
    )


def memoq_renamed_mxliff() -> str:
    """A memoQ MQXLIFF document saved with the Phrase extension."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:mq="{MQ_NS}">'
        '<file original="memo.docx" source-language="en-us" target-language="it-it" '
        'datatype="x-docx" mq:id="memo-1">'
        '<header><tool tool-id="MQ" tool-name="MemoQ"/></header>'
        '<body><trans-unit id="1" mq:status="ManuallyConfirmed" mq:locked="locked">'
        "<source>MemoQ source.</source><target>MemoQ target.</target>"
        "</trans-unit></body></file></xliff>\n"
    )


def phrase_renamed_mqxliff() -> str:
    """A Phrase MXLIFF document saved with the memoQ extension."""
    return basic_mxliff()


def wrong_namespace_mxliff() -> str:
    return document(
        files=file_element(
            units=unit(uid="SYNTH_TASK_1:0", source="Wrong ns.", target="NS errato.")
        ),
        root_xml=root(xliff_ns="urn:oasis:names:tc:xliff:document:9.9"),
    )


def unsupported_version_mxliff() -> str:
    return document(
        files=file_element(
            units=unit(uid="SYNTH_TASK_1:0", source="Bad version.", target="Versione.")
        ),
        root_xml=root(version="2.0"),
    )


def not_xliff_root_mxliff() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<document xmlns:m="{MX_NS}" m:version="2.9"><body/></document>\n'
    )


def xxe_mxliff() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE xliff [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>\n'
        f'<xliff xmlns="{XLIFF_NS}" xmlns:m="{MX_NS}" version="1.2" m:version="2.9" '
        'm:level="1"><file original="x" source-language="en" target-language="it">'
        "<body><trans-unit id=\"1\" m:confirmed=\"1\"><source>&xxe;</source>"
        "</trans-unit></body></file></xliff>\n"
    )


def deep_xml_mxliff(depth: int = 64) -> str:
    nested = "<m:extra>" * depth + "</m:extra>" * depth
    return document(
        files=file_element(
            units=unit(uid="SYNTH_TASK_1:0", source="Deep.", target="Profondo.")
        ),
        extra=nested,
    )


# ── structural rejection fixtures ────────────────────────────────────────


def duplicate_unit_id_mxliff() -> str:
    units = unit(uid="SYNTH:0", source="One.", target="Uno.") + unit(
        uid="SYNTH:0", source="Two.", target="Due."
    )
    return document(files=file_element(units=units))


def missing_unit_id_mxliff() -> str:
    units = unit(uid="", source="No id.", target="Senza id.")
    return document(files=file_element(units=units))


def missing_source_mxliff() -> str:
    units = unit(uid="SYNTH:0", source="", target="Target only.").replace(
        '<source xml:space="preserve"></source>', ""
    )
    return document(files=file_element(units=units))


def multiple_source_mxliff() -> str:
    units = unit(
        uid="SYNTH:0",
        source="ignored",
        target="Uno.",
        raw_source_xml='<source xml:space="preserve">One.</source>'
        '<source xml:space="preserve">Two.</source>',
    )
    return document(files=file_element(units=units))


def multiple_target_mxliff() -> str:
    units = unit(
        uid="SYNTH:0",
        source="One.",
        raw_target_xml='<target xml:space="preserve">Uno.</target>'
        '<target xml:space="preserve">Due.</target>',
    )
    return document(files=file_element(units=units))


def seg_source_mxliff() -> str:
    units = unit(
        uid="SYNTH:0",
        source="One.",
        target="Uno.",
        extras='<seg-source><mrk mtype="seg" mid="1">One.</mrk></seg-source>',
    )
    return document(files=file_element(units=units))


def mrk_unit_mxliff() -> str:
    units = unit(
        uid="SYNTH:0",
        source="One.",
        target="Uno.",
        extras='<mrk mtype="seg" mid="1"><source>One.</source></mrk>',
    )
    return document(files=file_element(units=units))


def inline_element_in_source_mxliff() -> str:
    units = unit(
        uid="SYNTH:0",
        source="ignored",
        target="Uno.",
        raw_source_xml='<source xml:space="preserve">One <g id="1">bold</g>.</source>',
    )
    return document(files=file_element(units=units))


def nested_trans_unit_mxliff() -> str:
    inner = unit(uid="SYNTH:1", source="Inner.", target="Interno.")
    outer = unit(
        uid="SYNTH:0",
        source="Outer.",
        target="Esterno.",
        extras=inner,
    )
    return document(files=file_element(units=outer))


def foreign_namespace_element_mxliff() -> str:
    units = unit(
        uid="SYNTH:0",
        source="One.",
        target="Uno.",
        extras='<vendor:thing xmlns:vendor="urn:synthetic:vendor">x</vendor:thing>',
    )
    return document(files=file_element(units=units))


def crossed_marks_mxliff() -> str:
    units = unit(
        uid="SYNTH:0",
        source="{1>prima {2>dentro<1} dopo<2}",
        target="x",
        confirmed="1",
    )
    return document(files=file_element(units=units))


def stray_close_mark_mxliff() -> str:
    units = unit(uid="SYNTH:0", source="Testo <1} senza apertura.", target="x")
    return document(files=file_element(units=units))


def unclosed_pair_mxliff() -> str:
    units = unit(uid="SYNTH:0", source="{1>prima senza chiusura", target="x")
    return document(files=file_element(units=units))


def repeated_open_mark_mxliff() -> str:
    units = unit(uid="SYNTH:0", source="{1>a{1>b<1}", target="x")
    return document(files=file_element(units=units))


def mark_set_mismatch_target_mxliff() -> str:
    """The target drops the source's standalone mark."""
    units = unit(
        uid="SYNTH:0",
        source="{1}Testo con marcatura.",
        target="Testo senza marcatura.",
        confirmed="1",
        source_marks={"1": "&lt;w:tab/&gt;"},
        target_marks={"1": "&lt;w:tab/&gt;"},
    )
    return document(files=file_element(units=units))


def unknown_target_mark_mxliff() -> str:
    """The target introduces a mark id its source does not declare."""
    units = unit(
        uid="SYNTH:0",
        source="Testo semplice.",
        target="{9}Testo con marcatura estranea.",
        confirmed="1",
    )
    return document(files=file_element(units=units))


def placeholder_mismatch_target_mxliff() -> str:
    units = unit(
        uid="SYNTH:0",
        source="Hello {{user}}.",
        target="Ciao.",
        confirmed="1",
    )
    return document(files=file_element(units=units))


def missing_target_language_mxliff() -> str:
    return document(
        files=file_element(
            target_lang=None,
            units=unit(uid="SYNTH:0", source="One.", target="Uno.", confirmed="1"),
        )
    )


def target_language_mismatch_mxliff() -> str:
    return document(
        files=file_element(
            target_lang="fr-fr",
            units=unit(uid="SYNTH:0", source="One.", target="Un.", confirmed="1"),
        )
    )


def mixed_language_files_mxliff(*, second_target: str = "fr-fr") -> str:
    """Two `<file>` elements in one package that declare different target languages.

    A bilingual package may legitimately contain several files, but VeritasCAT models exactly one
    target locale per source-file version; a package whose files disagree about their language
    cannot be exported faithfully and must be refused.
    """
    files = file_element(
        original="doc_a.docx",
        task_id="SYNTH_A",
        target_lang="it-it",
        units=unit(uid="SYNTH_A:0", source="Alpha.", target="Alfa.", confirmed="1"),
    ) + file_element(
        original="doc_b.docx",
        task_id="SYNTH_B",
        target_lang=second_target,
        units=unit(uid="SYNTH_B:0", source="Beta.", target="Beta fr.", confirmed="1"),
    )
    return document(files=files)


def invalid_target_language_mxliff(value: str = "it IT!!") -> str:
    """A `target-language` that is not a BCP 47 tag at all."""
    return document(
        files=file_element(
            target_lang=value,
            units=unit(uid="SYNTH:0", source="One.", target="Uno.", confirmed="1"),
        )
    )


def it_a_target_language_mxliff() -> str:
    """`target-language="it-a"`: a singleton subtag with no extension content (not BCP 47).

    A permissive "language then dash-separated chunks" pattern accepts this; the grammar must not.
    """
    return invalid_target_language_mxliff("it-a")


def it_abc_target_language_mxliff() -> str:
    """`target-language="it-abc"`: a three-letter subtag in extlang position — unverifiable."""
    return invalid_target_language_mxliff("it-abc")


def over_limit_units_mxliff(count: int = 3) -> str:
    units = "".join(
        unit(uid=f"SYNTH:{i}", source=f"Unit {i}.", target=f"Unita {i}.", confirmed="1")
        for i in range(count)
    )
    return document(files=file_element(units=units))


def deep_groups_mxliff(depth: int = 40) -> str:
    inner = unit(uid="SYNTH:0", source="Deep group.", target="Gruppo.", confirmed="1")
    for index in range(depth):
        inner = f'<group id="{index}">{inner}</group>'
    return document(files=file_element(body=inner))
