"""Deterministic synthetic memoQ MQXLIFF fixture builder.

Every fixture is generated in memory and is entirely synthetic (no customer, project or
vendor data). The shapes mirror the publicly documented/observed memoQ MQXLIFF structure (see
``docs/mqxliff-memoq-workflow.md`` §0 for the evidence record):

* UTF-8 **BOM** + ``<?xml version="1.0" encoding="utf-8"?>``;
* root ``<xliff version="1.2" xmlns="urn:oasis:names:tc:xliff:document:1.2"
  xmlns:mq="MQXliff" xmlns:xsi="…" xsi:schemaLocation="… xliff-core-1.2-transitional.xsd">``;
* ``<file original=… mq:id=… mq:projectid=… source-language="en-us" target-language="it-it"
  datatype="x-docx">``;
* ``<header>`` with ``<tool tool-id="MQ" tool-name="MemoQ">``, ``mq:export-path``,
  ``mq:docinformation`` with ``mq:versioninfos``/``mq:minorversioninfo`` and **CDATA-wrapped**
  ``mq:details``, plus ``mq:tagdefinition``/``mq:tagdefelement``;
* ``<body>`` with **one ``<trans-unit>`` per segment** (no ``seg-source``, no ``mrk``),
  per-unit ``mq:status``/``mq:percent``/``mq:segmentguid`` state, memoQ history payload
  (``mq:minorversions``/``mq:historical-unit``, ``mq:insertedmatch``, ``mq:commitinfos``,
  ``mq:startingws``/``mq:endingws``), ``context-group``/``context`` and inline codes.

Adversarial variants (duplicate/missing unit ids, multiple sources, ``seg-source``, nested
``mrk``, unsupported/crossed inline codes, foreign namespaces, unknown states, XXE, wrong
namespace/version, missing memoQ evidence) are provided for the security and rejection tests.
"""

from __future__ import annotations

XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"
MQ_NS = "MQXliff"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

BOM = "\ufeff"


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _root(
    *,
    xliff_ns: str = XLIFF_NS,
    version: str = "1.2",
    declare_mq: bool = True,
    mq_ns: str = MQ_NS,
    extra_root_attrs: str = "",
    include_xsi: bool = True,
    doctype: str = "",
) -> str:
    mq_attr = f' xmlns:mq="{mq_ns}"' if declare_mq else ""
    xsi = (
        f' xmlns:xsi="{XSI_NS}" xsi:schemaLocation="'
        f'{XLIFF_NS} xliff-core-1.2-transitional.xsd"'
        if include_xsi
        else ""
    )
    head = (
        f"{doctype}"
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<xliff version="{version}" xmlns="{xliff_ns}"{mq_attr}{xsi}{extra_root_attrs}>'
    )
    return head


def _docinformation(*, docname: str = "SYNTHETIC_01.docx", words: int = 42) -> str:
    return (
        '<mq:docinformation mq:isabstract="isabstract" mq:hashistory="true" '
        f'mq:docname="{esc(docname)}" mq:majorversion="1" mq:minorversion="2" '
        'mq:nosplitjoin="false" '
        'mq:langindepgroupid="00000000-0000-4000-8000-000000000001" '
        'mq:multidocgroupid="00000000-0000-4000-8000-000000000002" '
        f'mq:origfile="C:\\synthetic\\{esc(docname)}" mq:numberofwords="{words}" '
        'mq:filterconfigname="SYNTHETIC" mq:filterconfigserverurl="" '
        'mq:changetrackingenabledstates="Off,Off,Off,Off">'
        '<mq:versioninfos mq:majorversion="1">'
        '<mq:minorversioninfo mq:minorversion="0" mq:comment="" '
        'mq:createdthroughview="false" mq:createreason="Import" '
        'mq:creationtime="480890632" mq:creatoruser="synthetic" mq:tag="">'
        '<mq:details mq:type="MinorVersionDetailsImport">'
        "<![CDATA[<?xml version=\"1.0\"?>\n"
        '<MinorVersionDetailsImport xmlns:xsd="http://www.w3.org/2001/XMLSchema">'
        f"<FilePath>C:\\synthetic\\{esc(docname)}</FilePath>"
        "</MinorVersionDetailsImport>]]>"
        "</mq:details></mq:minorversioninfo>"
        '<mq:minorversioninfo mq:minorversion="1" mq:comment="" '
        'mq:createdthroughview="false" mq:createreason="BilingualExport" '
        'mq:creationtime="480890647" mq:creatoruser="synthetic" mq:tag="">'
        '<mq:details mq:type="MinorVersionDetailsBilingExport">'
        "<![CDATA[<?xml version=\"1.0\"?>\n"
        '<MinorVersionDetailsBilingExport xmlns:xsd="http://www.w3.org/2001/XMLSchema">'
        "<BilingualType>Xliff</BilingualType></MinorVersionDetailsBilingExport>]]>"
        "</mq:details></mq:minorversioninfo>"
        "</mq:versioninfos>"
        '<mq:tagdefinition alignhighlight="true" caseinsensitive="false" oeid="1200" '
        'oename="utf-16" rawhtml="false" showitags="true" basicformat="true" '
        'supersubscript="true" xmlcommands="true">'
        '<mq:tagdefelement name="b" placeholder="false" tagrequired="Normal"></mq:tagdefelement>'
        '<mq:tagdefelement name="pict" placeholder="true" tagrequired="Required">'
        '<mq:tagdefattribute name="id" filtered="false" required="false" '
        'translatable="false" /></mq:tagdefelement>'
        "</mq:tagdefinition>"
        "</mq:docinformation>"
    )


def _header(*, tool_version: str = "10.0.6", docinformation: bool = True) -> str:
    payload = _docinformation() if docinformation else ""
    return (
        "<header>"
        '<tool tool-id="MQ" tool-name="MemoQ" '
        f'tool-version="{esc(tool_version)}" tool-company="Kilgray" />'
        "<mq:export-path>C:\\synthetic\\export\\SYNTHETIC_01.docx</mq:export-path>"
        f"{payload}"
        "</header>"
    )


def _history(
    *,
    status: str = "ManuallyConfirmed",
    percent: str = "101",
    source: str = "synthetic source",
    target: str = "synthetic target",
    include_history: bool = True,
) -> str:
    if not include_history:
        return ""
    return (
        "<mq:minorversions>"
        f'<mq:historical-unit mq:minorversionstart="0" mq:minorversionend="1" '
        f'mq:status="{status}" mq:percent="{percent}" '
        'mq:segmentguid="00000000-0000-4000-8000-00000000aaaa" '
        'mq:lastchangedtimestamp="2026-01-05T09:00:00Z" mq:maxlengthchars="-1">'
        f'<source xml:space="preserve" mq:segpart="1">{source}</source>'
        f'<target xml:space="preserve">{target}</target>'
        "<context-group><context context-type=\"x-mmq-structural-context\">"
        "trans-units / trans-unit#1</context></context-group>"
        '<mq:startingws xml:space="preserve" /><mq:endingws xml:space="preserve" />'
        '<mq:commitinfos xmlns="MQXliff"><commitinfo matchrate="101" role="2000" '
        'timestamp="2026-01-05T09:00:00Z" username="synthetic" editingtime="0" />'
        "</mq:commitinfos><mq:nosplitjoins />"
        '<mq:originalsource edited="false" />'
        "</mq:historical-unit></mq:minorversions>"
        '<mq:startingws xml:space="preserve" /><mq:endingws xml:space="preserve" />'
        '<mq:commitinfos xmlns="MQXliff"><commitinfo matchrate="101" role="2000" '
        'timestamp="2026-01-05T09:00:00Z" username="synthetic" editingtime="0" />'
        "</mq:commitinfos><mq:nosplitjoins />"
        '<mq:originalsource edited="false" />'
    )


def unit(
    *,
    uid: str = "1",
    source: str = "Synthetic source segment.",
    target: str | None = "Synthetic target segment.",
    status: str = "ManuallyConfirmed",
    percent: str = "101",
    locked: bool = False,
    translate: str | None = None,
    proofread: bool = False,
    segpart: int = 1,
    extra_attrs: str = "",
    extra_children: str = "",
    include_history: bool = True,
    include_context: bool = True,
    notes: list[str] | None = None,
    warnings_block: str = "",
    target_attrs: str = 'xml:space="preserve"',
    source_attrs: str = "",
    omit_target: bool = False,
    segmentguid: str = "00000000-0000-4000-8000-00000000bbbb",
) -> str:
    """One memoQ trans-unit (one segment)."""
    attrs = f'id="{esc(uid)}"'
    if translate is not None:
        attrs += f' translate="{translate}"'
    if locked:
        attrs += ' mq:locked="locked"'
        if translate is None:
            attrs += ' translate="no"'
    if proofread:
        attrs += ' mq:segmentproofread="segmentproofread"'
    attrs += (
        f' mq:minorversionend="2" mq:minorversionstart="0" mq:status="{esc(status)}"'
        f' mq:percent="{esc(percent)}" mq:segmentguid="{esc(segmentguid)}"'
        ' mq:reviewer1commitusername="" '
        'mq:reviewer1committimestamp="2026-01-05T09:00:00Z"'
        ' mq:lastchangedtimestamp="2026-01-05T09:30:00Z" mq:lastchanginguser="synthetic"'
        ' mq:maxlengthchars="-1" mq:nosplitjoin="false"'
        f' mq:firstlabel="{segpart}" mq:lastlabel="{segpart}" mq:autosplitjoinstate="0"'
        ' mq:lastmodifrole="0" mq:multipleexactmatch="false"'
    )
    attrs += extra_attrs

    body = (
        f'<source xml:space="preserve" mq:segpart="{segpart}"{source_attrs}>{source}</source>'
    )
    if not omit_target:
        body += f"<target {target_attrs}>{target if target is not None else ''}</target>"
    if include_context:
        body += (
            "<context-group>"
            '<context context-type="x-mmq-structural-context">'
            f"trans-units / trans-unit#{segpart}</context></context-group>"
        )
    for note in notes or []:
        body += (
            f'<note from="synthetic">{esc(note)}</note>'
        )
    body += _history(
        status=status,
        percent=percent,
        source=source,
        target=target if target is not None else "",
        include_history=include_history,
    )
    body += warnings_block
    body += extra_children
    return f"<trans-unit {attrs}>{body}</trans-unit>"


def warnings_block(*, rows: int = 1, version: str = "40") -> str:
    """memoQ versioned QA warnings element (``mq:warnings40``)."""
    items = "".join(
        '<mq:errorwarning mq:errorwarning-ignored="false" '
        f'mq:errorwarning-source="synthetic" mq:errorwarning-ruleid="{i}" />'
        for i in range(rows)
    )
    return f"<mq:warnings{version}>{items}</mq:warnings{version}>"


def file_element(
    *,
    original: str = "SYNTHETIC_01.docx",
    units: str = "",
    source_lang: str = "en-us",
    target_lang: str | None = "it-it",
    mq_id: str | None = "00000000-0000-4000-8000-00000000cccc",
    project_id: str | None = "00000000-0000-4000-8000-00000000dddd",
    datatype: str = "x-docx",
    header: str | None = None,
) -> str:
    attrs = f'original="{esc(original)}"'
    if mq_id:
        attrs += f' mq:id="{mq_id}"'
    if project_id:
        attrs += f' mq:projectid="{project_id}"'
    attrs += f' source-language="{esc(source_lang)}"'
    if target_lang:
        attrs += f' target-language="{esc(target_lang)}"'
    attrs += f' datatype="{esc(datatype)}"'
    return (
        f"<file {attrs}>{_header() if header is None else header}"
        f"<body>{units}</body></file>"
    )


def document(*, units: str = "", files: str = "", root: str | None = None) -> str:
    body = files or file_element(units=units)
    return f"{BOM}{root or _root()}{body}</xliff>"


# ── named fixtures ───────────────────────────────────────────────────────


def basic_mqxliff() -> str:
    """Two confirmed/translated units with inline-free text and full memoQ payload."""
    return document(
        units=(
            unit(uid="1", source="Hello world.", target="Ciao mondo.", status="ManuallyConfirmed")
            + unit(uid="2", source="Second segment.", target="Secondo segmento.", status="PartiallyEdited", segpart=2)
        )
    )


def multifile_mqxliff() -> str:
    return document(
        files=(
            file_element(
                original="doc_a.docx",
                units=unit(uid="1", source="Alpha one.", target="Alfa uno."),
                mq_id="00000000-0000-4000-8000-0000000000a1",
            )
            + file_element(
                original="doc_b.docx",
                units=unit(uid="1", source="Beta one.", target="Beta uno."),
                mq_id="00000000-0000-4000-8000-0000000000b1",
            )
        )
    )


def inline_codes_mqxliff() -> str:
    """memoQ inline vocabulary: bpt/ept, g, ph with memoQ payload, x, it/et, mrk."""
    source = (
        'A <bpt id="1" ctype="bold">{}</bpt>bold<ept id="1">{}</ept> word, '
        '<g id="2" ctype="italic">italic <x id="3" /></g>, '
        '<ph id="4" ctype="image"><mq:rxt mq:ref="synthetic" /></ph> and '
        '<it id="5" ctype="superscript" />sup<et id="5" /> plus '
        '<mrk mtype="term" mid="1">term</mrk>'
    )
    target = (
        'Un <bpt id="1" ctype="bold">{}</bpt>grassetto<ept id="1">{}</ept> termine, '
        '<g id="2" ctype="italic">corsivo <x id="3" /></g>, '
        '<ph id="4" ctype="image"><mq:rxt mq:ref="synthetic" /></ph> e '
        '<it id="5" ctype="superscript" />sup<et id="5" /> più '
        '<mrk mtype="term" mid="1">termine</mrk>'
    )
    return document(
        units=unit(uid="1", source=source, target=target, status="Proofread", proofread=True)
    )


def renumbered_target_ids_mqxliff() -> str:
    """A shipped target whose inline-code ids were renumbered per container.

    memoQ has been observed restarting the id sequence inside one container (a real
    ``mq:insertedmatch`` restarted at 7 while its source used 1..6), so a target may carry the
    same inline *shape* with different ids. Pairing must then be positional, never by id.
    """
    source = (
        '<g id="1" ctype="bold">bold <ph id="2" ctype="image">'
        '<mq:rxt mq:ref="synthetic" /></ph></g> and <x id="3" />'
    )
    target = (
        '<g id="7" ctype="bold">grassetto <ph id="8" ctype="image">'
        '<mq:rxt mq:ref="synthetic" /></ph></g> e <x id="9" />'
    )
    return document(units=unit(uid="1", source=source, target=target))


def target_inline_shape_mismatch_mqxliff() -> str:
    """A shipped target whose inline shape genuinely differs from its source."""
    source = 'A <g id="1" ctype="bold">bold</g> word.'
    target = (
        'Una parola <g id="1" ctype="bold">grassetto</g> in piu <x id="2" />.'
    )
    return document(units=unit(uid="1", source=source, target=target))


def placeholder_mqxliff() -> str:
    """Text-level placeholders that must be protected and round-trip unchanged."""
    return document(
        units=unit(
            uid="1",
            source="Total: {0} items for {{user}} at 100% (%s).",
            target="Totale: {0} elementi per {{user}} al 100% (%s).",
        )
    )


def protected_and_locked_mqxliff() -> str:
    return document(
        units=(
            unit(uid="1", source="Locked in memoQ.", target="Bloccato in memoQ.", locked=True)
            + unit(uid="2", source="Translate=no only.", target="Solo translate=no.", translate="no")
            + unit(uid="3", source="Editable.", target="Modificabile.")
        )
    )


def state_variants_mqxliff() -> str:
    """All seven verified memoQ states plus an explicit NotStarted copy of the source."""
    rows = [
        ("1", "NotStarted", "Not started.", "Not started."),
        ("2", "PartiallyEdited", "Partially edited.", "Parzialmente modificato."),
        ("3", "MachineTranslated", "Machine translated.", "Tradotto a macchina."),
        ("4", "PreTranslated", "Pre translated.", "Pretradotto."),
        ("5", "ManuallyConfirmed", "Manually confirmed.", "Confermato."),
        ("6", "Reviewer1Confirmed", "Reviewer one.", "Revisore uno."),
        ("7", "Proofread", "Proofread segment.", "Segmento riletto."),
    ]
    units = "".join(
        unit(uid=uid, source=src, target=tgt, status=status, segpart=int(uid))
        for uid, status, src, tgt in rows
    )
    return document(units=units)


def unknown_status_mqxliff(status: str = "Rejected") -> str:
    return document(
        units=unit(uid="1", source="Unknown state.", target="Stato sconosciuto.", status=status)
    )


def metadata_mqxliff() -> str:
    """Notes, structural context, versioned warnings and memoQ history payload."""
    return document(
        units=unit(
            uid="1",
            source="Metadata segment.",
            target="Segmento con metadati.",
            notes=["PM note: keep the product name.", "Second note"],
            warnings_block=warnings_block(rows=2),
        )
    )


def rtl_mqxliff() -> str:
    return document(
        units=unit(
            uid="1",
            source="Synthetic RTL source.",
            target="ترجمة اصطناعية للاختبار.",
            status="ManuallyConfirmed",
        )
    )


def empty_unit_mqxliff() -> str:
    return document(
        units=unit(uid="1", source="", target="", status="NotStarted")
        + unit(uid="2", source="Real text.", target="Testo reale.")
    )


def no_mq_id_mqxliff() -> str:
    return document(
        files=file_element(
            units=unit(uid="1", source="Hello.", target="Ciao."), mq_id=None, project_id=None
        )
    )


def plain_xliff_renamed_mqxliff() -> str:
    """memoQ "plain XLIFF for other tools": generic XLIFF without any memoQ construct."""
    root = (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}">'
    )
    file_el = (
        '<file original="plain.xlf" source-language="en-US" target-language="it-IT" '
        'datatype="plaintext"><body>'
        '<trans-unit id="1"><source>Plain source.</source>'
        "<target>Testo semplice.</target></trans-unit>"
        "</body></file>"
    )
    return f"{BOM}{root}{file_el}</xliff>"


def unused_mq_namespace_mqxliff() -> str:
    """Generic XLIFF that only declares an unused ``xmlns:mq`` prefix (weak, not evidence)."""
    root = (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:mq="{MQ_NS}">'
    )
    file_el = (
        '<file original="plain.xlf" source-language="en-US" target-language="it-IT" '
        'datatype="plaintext"><body>'
        '<trans-unit id="1"><source>Plain source.</source>'
        "<target>Testo semplice.</target></trans-unit>"
        "</body></file>"
    )
    return f"{BOM}{root}{file_el}</xliff>"


def generic_xliff_without_mq_markers() -> str:
    """A generic XLIFF 1.2 document (used to prove no false positives / no regression)."""
    return plain_xliff_renamed_mqxliff()


def duplicate_unit_id_mqxliff() -> str:
    return document(
        units=unit(uid="1", source="First.", target="Primo.")
        + unit(uid="1", source="Second.", target="Secondo.", segpart=2)
    )


def missing_unit_id_mqxliff() -> str:
    return document(
        units=unit(uid="", source="No id.", target="Senza id.")
    )


def missing_source_mqxliff() -> str:
    return document(
        units=(
            '<trans-unit id="1" mq:status="ManuallyConfirmed" mq:percent="101">'
            '<target xml:space="preserve">Senza fonte.</target></trans-unit>'
        )
    )


def multiple_source_mqxliff() -> str:
    return document(
        units=(
            '<trans-unit id="1" mq:status="ManuallyConfirmed">'
            '<source xml:space="preserve">One.</source>'
            '<source xml:space="preserve">Two.</source>'
            '<target xml:space="preserve">Uno.</target></trans-unit>'
        )
    )


def multiple_target_mqxliff() -> str:
    return document(
        units=(
            '<trans-unit id="1" mq:status="ManuallyConfirmed">'
            '<source xml:space="preserve">One.</source>'
            '<target xml:space="preserve">Uno.</target>'
            '<target xml:space="preserve">Due.</target></trans-unit>'
        )
    )


def seg_source_mqxliff() -> str:
    """SDLXLIFF-shaped structure (seg-source + mrk) must be rejected by the memoQ filter."""
    return document(
        units=(
            '<trans-unit id="1" mq:status="ManuallyConfirmed">'
            '<source xml:space="preserve">Hello there.</source>'
            '<seg-source xml:space="preserve"><mrk mtype="seg" mid="1">Hello there.</mrk>'
            "</seg-source>"
            '<target xml:space="preserve"><mrk mtype="seg" mid="1">Ciao.</mrk></target>'
            "</trans-unit>"
        )
    )


def nested_seg_mark_mqxliff() -> str:
    return document(
        units=unit(
            uid="1",
            source='Text <mrk mtype="seg" mid="9">nested</mrk> tail.',
            target='Testo <mrk mtype="seg" mid="9">annidato</mrk> coda.',
        )
    )


def unsupported_inline_mqxliff(element: str = "sub") -> str:
    return document(
        units=unit(
            uid="1",
            source=f'Text <{element} id="1">flow</{element}> tail.',
            target=f'Testo <{element} id="1">flusso</{element}> coda.',
        )
    )


def unbalanced_inline_mqxliff() -> str:
    return document(
        units=unit(
            uid="1",
            source='Text <bpt id="1" ctype="bold">{}</bpt>unclosed.',
            target='Testo <bpt id="1" ctype="bold">{}</bpt>non chiuso.',
        )
    )


def crossed_pair_mqxliff() -> str:
    return document(
        units=unit(
            uid="1",
            source='<g id="1"><bpt id="2">{}</bpt>text</g><ept id="2">{}</ept>',
            target='<g id="1"><bpt id="2">{}</bpt>testo</g><ept id="2">{}</ept>',
        )
    )


def mismatched_pair_ids_mqxliff() -> str:
    return document(
        units=unit(
            uid="1",
            source='<bpt id="1">{}</bpt>text<ept id="2">{}</ept>',
            target='<bpt id="1">{}</bpt>testo<ept id="2">{}</ept>',
        )
    )


def mq_payload_inside_segment_mqxliff() -> str:
    """memoQ element directly inside translatable content: no representable inline code."""
    return document(
        units=unit(
            uid="1",
            source='Text <mq:rxt mq:ref="synthetic" /> tail.',
            target='Testo <mq:rxt mq:ref="synthetic" /> coda.',
        )
    )


def nested_trans_unit_mqxliff() -> str:
    return document(
        units=(
            '<trans-unit id="1" mq:status="ManuallyConfirmed">'
            '<source xml:space="preserve">Outer.</source>'
            '<target xml:space="preserve">Esterno.</target>'
            '<trans-unit id="2" mq:status="ManuallyConfirmed">'
            '<source xml:space="preserve">Inner.</source>'
            '<target xml:space="preserve">Interno.</target>'
            "</trans-unit></trans-unit>"
        )
    )


def foreign_namespace_element_mqxliff() -> str:
    return document(
        units=(
            '<trans-unit id="1" mq:status="ManuallyConfirmed" '
            'xmlns:ext="urn:synthetic:ext">'
            '<source xml:space="preserve">Text.</source>'
            '<target xml:space="preserve">Testo.</target>'
            "<ext:extension>payload</ext:extension></trans-unit>"
        )
    )


def target_language_mismatch_mqxliff() -> str:
    return document(
        files=file_element(
            units=unit(uid="1", source="Hello world.", target="Bonjour le monde."),
            target_lang="fr-fr",
        )
    )


def missing_target_language_mqxliff() -> str:
    return document(
        files=file_element(
            units=unit(uid="1", source="Hello world.", target="Ciao mondo."),
            target_lang=None,
        )
    )


def placeholder_mismatch_target_mqxliff() -> str:
    """Target lost a protected placeholder and an inline code: must not be imported."""
    return document(
        units=unit(
            uid="1",
            source='Value <ph id="1">{}</ph> and {token}.',
            target='Valore e.',
        )
    )


def unsupported_version_mqxliff() -> str:
    return document(
        units=unit(uid="1", source="Hello.", target="Ciao."),
        root=_root(version="2.0"),
    )


def wrong_namespace_mqxliff() -> str:
    return document(
        units=unit(uid="1", source="Hello.", target="Ciao."),
        root=_root(xliff_ns="urn:oasis:names:tc:xliff:document:2.0"),
    )


def xxe_mqxliff() -> str:
    return (
        f"{BOM}"
        '<?xml version="1.0" encoding="utf-8"?>'
        '<!DOCTYPE xliff [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:mq="{MQ_NS}">'
        '<file original="xxe.docx" mq:id="00000000-0000-4000-8000-0000000000ee" '
        'source-language="en-us" target-language="it-it" datatype="x-docx"><body>'
        '<trans-unit id="1" mq:status="ManuallyConfirmed">'
        '<source xml:space="preserve">&xxe;</source>'
        '<target xml:space="preserve">Ciao.</target></trans-unit></body></file></xliff>'
    )


def deep_xml_mqxliff(depth: int = 64) -> str:
    """Deeply nested inline codes.

    The default depth stays below libxml2's hard-coded 256-element nesting limit (where a
    ``huge_tree`` parse would be required and is deliberately never enabled) but comfortably
    above the platform's configurable ``max_xml_depth``, so the depth guard is the code that
    fires rather than the XML parser itself.
    """
    nested = "<g id=\"1\">" * depth + "deep" + "</g>" * depth
    return document(
        units=unit(uid="1", source=nested, target=nested)
    )


def not_xliff_root_mqxliff() -> str:
    return (
        f"{BOM}"
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<root xmlns="{XLIFF_NS}" xmlns:mq="{MQ_NS}" version="1.2"><body /></root>'
    )
