"""Synthetic Wordfast TXLF fixtures.

These fixtures reproduce the structure of **genuine** Wordfast/GlobalSight-generated TXLF files
used as the evidence base for ``docs/txlf-wordfast-workflow.md`` (public sources:
``AlissaSabre/disfr`` — Wordfast Anywhere 5.14.20 output; ``bb-io/OpenAI`` — ProjectDirector /
gs4tr xliff-module 6.16.0 output). They are hand-written, not vendor-produced, and are labelled
as synthetic everywhere they are used.

The shapes they pin down, all observed in those genuine files:

* root ``<xliff version="1.2">`` in the OASIS 1.2 namespace plus
  ``xmlns:gs4tr="http://www.gs4tr.org/schema/xliff-ext"``;
* ``<file>`` with ``original``/``datatype``/``source-language``/``target-language`` and the gs4tr
  counters (``gs4tr:uuid``, ``gs4tr:wordcount``, ``gs4tr:total-segment-count``,
  ``gs4tr:translated-segment-count``, ``gs4tr:target-eol``, ``gs4tr:target-encoding``,
  ``gs4tr:md5checksum``, ``gs4tr:simplifier``, ``gs4tr:system-attributes``,
  ``gs4tr:xliff-module-version``);
* ``<header>`` with ``<skl><internal-file>`` (escaped skeleton), ``<phase-group>`` and ``<tool>``;
* ``<body>`` → ``<group restype="x-page">`` → ``<group restype="x-paragraph">`` →
  ``<trans-unit id="1-1-1" gs4tr:wordcount gs4tr:editStatus>`` → ``<source xml:lang>`` +
  ``<target state state-qualifier gs4tr:score gs4tr:repscore gs4tr:seginfo xml:lang>``;
* ``gs4tr:locked="true"`` units, ``translate="no"`` units, ``<ws pos="after"/>`` padding
  elements, ``<note>`` and ``<alt-trans>`` payloads, and ``<seg-source>`` marks in files written
  by converters that keep sentence segments.
"""

from __future__ import annotations

XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"
GS4TR_NS = "http://www.gs4tr.org/schema/xliff-ext"

_SEGINFO = (
    "&lt;root username=&quot;translator&quot; timestamp=&quot;20250324T135422Z&quot; "
    "tool-name=&quot;wfp&quot; tool-version=&quot;6.16.0&quot; set=&quot;0&quot;/&gt;"
)


def _header(tool_name: str = "ProjectDirector", tool_version: str = "10.0.0") -> str:
    return f"""
    <header>
      <skl><internal-file>&lt;html&gt;&lt;body&gt;&lt;p&gt;\uFFFC{{paragraph-1-1}}\uFFFC&lt;/p&gt;&lt;/body&gt;&lt;/html&gt;</internal-file></skl>
      <phase-group>
        <phase phase-name="Translation-1" process-name="No Review" contact-name="translator" tool-id="PD" date="2025-03-24T14:32:35Z"/>
      </phase-group>
      <tool tool-id="PD" tool-name="{tool_name}" tool-version="{tool_version}"/>
    </header>"""


def _file_open(
    *,
    target: str = "it-IT",
    source: str = "en-US",
    original: str = "guide.html",
    datatype: str = "x-regexp",
    extra: str = "",
) -> str:
    return (
        f'<file gs4tr:xliff-module-version="6.16.0" original="{original}" '
        f'gs4tr:system-attributes="&lt;attrs pd.xliff.id=&quot;88605&quot;/&gt;" '
        f'gs4tr:uuid="fd6fb203-25de-4857-834d-b7e1f7b7947e" gs4tr:target-encoding="UTF-8" '
        f'gs4tr:total-segment-count="4" gs4tr:target-eol="unix" '
        f'gs4tr:md5checksum="12ee9418d8b4df1f1ddfb7b82f5986dc" gs4tr:wordcount="42" '
        f'datatype="{datatype}" source-language="{source}" target-language="{target}" '
        f'gs4tr:translated-segment-count="1" gs4tr:simplifier="fontformat"{extra}>'
    )


def _unit(
    unit_id: str,
    source_xml: str,
    *,
    target_xml: str = "",
    wordcount: int = 3,
    edit_status: str = "modified",
    locked: bool = False,
    translate_no: bool = False,
    ws: str = "",
    notes: str = "",
    alt: str = "",
) -> str:
    attrs = f'id="{unit_id}" gs4tr:wordcount="{wordcount}" gs4tr:editStatus="{edit_status}"'
    if locked:
        attrs += ' gs4tr:locked="true"'
    if translate_no:
        attrs += ' translate="no"'
    body = f"<source xml:lang=\"en-US\">{source_xml}</source>"
    if target_xml:
        body += target_xml
    body += notes + alt
    return f'<trans-unit {attrs}>{body}{ws}</trans-unit>'


def _target(
    text: str = "",
    *,
    state: str | None = "translated",
    qualifier: str | None = None,
    score: str | None = None,
    rep_score: str | None = "0",
    seginfo: bool = True,
    lang: str = "it-IT",
    empty: bool = False,
) -> str:
    attrs = ""
    if seginfo:
        attrs += f' gs4tr:seginfo="{_SEGINFO}"'
    if score is not None:
        attrs += f' gs4tr:score="{score}"'
    if rep_score is not None:
        attrs += f' gs4tr:repscore="{rep_score}"'
    if state is not None:
        attrs += f' state="{state}"'
    if qualifier is not None:
        attrs += f' state-qualifier="{qualifier}"'
    attrs += f' xml:lang="{lang}"'
    if empty:
        return f"<target{attrs}/>"
    return f"<target{attrs}>{text}</target>"


def basic_txlf(*, target: str = "it-IT", tool_name: str = "ProjectDirector") -> str:
    """A genuine-shape TXLF document: header/skeleton, nested groups, four unit states."""
    units = (
        _unit(
            "1-1-1",
            "Open the settings menu.",
            target_xml=_target(
                "Apri il menu delle impostazioni.",
                state="translated",
                score="-1",
                qualifier="x-no-match",
            ),
        )
        + _unit(
            "1-1-2",
            "Save and close the file.",
            target_xml=_target(
                "Salva e chiudi il file.", state="signed-off", score="100", qualifier="exact-match"
            ),
            notes='<note from="reviewer">Reused from the approved TM.</note>',
        )
        + _unit(
            "1-1-3",
            "Locked legal notice.",
            target_xml=_target("Avviso legale bloccato.", state="final", score="100"),
            locked=True,
        )
        + _unit(
            "1-1-4",
            "VeritasCAT",
            translate_no=True,
            ws=f'<ws xmlns="{GS4TR_NS}" pos="after"></ws>',
            alt='<alt-trans origin="tm" match-quality="100"><target>VeritasCAT</target></alt-trans>',
        )
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:gs4tr="{GS4TR_NS}">'
        + _file_open(target=target)
        + _header(tool_name)
        + f'''
    <body>
      <group id="page-1" restype="x-page">
        <group id="paragraph-1-1" restype="x-paragraph" datatype="html" gs4tr:segmented="true">
          {units}
        </group>
      </group>
    </body>
  </file>
</xliff>
'''
    )


def inline_codes_txlf() -> str:
    """Inline vocabulary: g, bpt/ept, ph and x codes plus a protected placeholder payload."""
    units = (
        _unit(
            "1-1-1",
            'Open the <g id="1" ctype="bold">Settings</g> menu.',
            target_xml=_target(
                'Apri il menu <g id="9" ctype="bold">Impostazioni</g>.',
                state="translated",
                score="99",
            ),
        )
        + _unit(
            "1-1-2",
            'Press <bpt id="1" ctype="x-bold">&lt;b&gt;</bpt>Save<ept id="1">&lt;/b&gt;</ept> now.',
            target_xml=_target(
                'Premi <bpt id="4" ctype="x-bold">&lt;b&gt;</bpt>Salva<ept id="4">&lt;/b&gt;</ept> ora.',
                state="translated",
            ),
        )
        + _unit(
            "1-1-3",
            'Total <ph id="1">{0}</ph> items <x id="2" ctype="image"/> here.',
            target_xml=_target(
                'Totale <ph id="7">{0}</ph> elementi <x id="8" ctype="image"/> qui.',
                state="needs-review-translation",
                qualifier="fuzzy-match",
                score="82",
            ),
        )
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:gs4tr="{GS4TR_NS}">'
        + _file_open()
        + _header()
        + f'''
    <body>
      <group id="page-1" restype="x-page">
        <group id="paragraph-1-1" restype="x-paragraph" gs4tr:segmented="true">
          {units}
        </group>
      </group>
    </body>
  </file>
</xliff>
'''
    )


def seg_source_txlf(*, target: str = "it-IT") -> str:
    """A ``<seg-source>`` document: one segment per ``<mrk mtype="seg" mid>`` mark."""
    units = f'''<trans-unit id="1-1-1" gs4tr:wordcount="5" gs4tr:editStatus="modified">
  <source>One. Two three.</source>
  <seg-source><mrk mtype="seg" mid="1">One.</mrk> <mrk mtype="seg" mid="2">Two three.</mrk></seg-source>
  <target state="translated" gs4tr:score="95" xml:lang="{target}"><mrk mtype="seg" mid="1">Uno.</mrk> <mrk mtype="seg" mid="2">Due tre.</mrk></target>
</trans-unit>
<trans-unit id="1-1-2" gs4tr:wordcount="2" gs4tr:editStatus="modified">
  <source>Alpha. Beta.</source>
  <seg-source><mrk mtype="seg" mid="1">Alpha.</mrk> <mrk mtype="seg" mid="2">Beta.</mrk></seg-source>
</trans-unit>'''
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:gs4tr="{GS4TR_NS}">'
        + _file_open(target=target)
        + _header()
        + f'''
    <body>
      <group id="page-1" restype="x-page">
        <group id="paragraph-1-1" restype="x-paragraph" gs4tr:segmented="true">
          {units}
        </group>
      </group>
    </body>
  </file>
</xliff>
'''
    )


def invalid_target_language_txlf(value: str) -> str:
    """A document whose ``<file target-language>`` is exactly ``value`` (never repaired)."""
    return basic_txlf(target=value.replace('"', "&quot;") if False else value)


def missing_target_language_txlf() -> str:
    payload = basic_txlf()
    return payload.replace(' target-language="it-IT"', "", 1)


def mixed_language_files_txlf(*, second_target: str = "fr-FR") -> str:
    first = basic_txlf()
    second_file = (
        _file_open(target=second_target, original="second.html")
        + _header()
        + """
    <body>
      <group id="page-1" restype="x-page">
        <trans-unit id="1-1-1" gs4tr:wordcount="2"><source>Hello.</source></trans-unit>
      </group>
    </body>
  </file>
</xliff>
"""
    )
    return first.replace("</xliff>", second_file)


def state_variant_txlf(state: str) -> str:
    """``basic_txlf`` with the first translatable unit's target ``state`` set to ``state``.

    Only unit ``1-1-1`` changes (its target text stays the same), so the whole OASIS XLIFF 1.2
    ``state`` domain can be exercised against one otherwise-identical document.
    """
    return basic_txlf().replace('state="translated"', f'state="{state}"', 1)


def unknown_state_txlf() -> str:
    return state_variant_txlf("translated-by-robot")


def duplicate_unit_id_txlf() -> str:
    return basic_txlf().replace('id="1-1-2"', 'id="1-1-1"', 1)


def missing_unit_id_txlf() -> str:
    return basic_txlf().replace('id="1-1-2" ', "", 1).replace(
        '<trans-unit  gs4tr', "<trans-unit gs4tr", 1
    )


def unbalanced_inline_txlf() -> str:
    return basic_txlf().replace(
        '<source xml:lang="en-US">Save and close the file.</source>',
        '<source xml:lang="en-US">Save <bpt id="1" ctype="x-bold">&lt;b&gt;</bpt>the file.</source>',
        1,
    )


def foreign_inline_txlf() -> str:
    return basic_txlf().replace(
        '<source xml:lang="en-US">Save and close the file.</source>',
        '<source xml:lang="en-US">Save <mrk mtype="protected">the</mrk> file.</source>',
        1,
    )


def plain_xliff_txlf() -> str:
    """A plain OASIS XLIFF 1.2 document renamed ``.txlf`` (no gs4tr usage)."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:gs4tr="{GS4TR_NS}">'
        '<file original="plain.html" source-language="en-US" target-language="it-IT" datatype="html">'
        "<body><trans-unit id=\"1\"><source>Hello.</source>"
        '<target state="translated">Ciao.</target></trans-unit></body></file></xliff>'
    )


def xliff2_named_txlf() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<xliff xmlns="urn:oasis:names:tc:xliff:document:2.0" version="2.0" srcLang="en-US" trgLang="it-IT">'
        '<file id="f1"><unit id="u1"><segment><source>Hello.</source></segment></unit></file></xliff>'
    )


def memoq_named_txlf() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:mq="MQXliff">'
        '<file original="a.docx" source-language="en-US" target-language="it-IT">'
        '<body><trans-unit id="1" mq:status="ManuallyConfirmed"><source>Hello.</source>'
        "<target>Ciao.</target></trans-unit></body></file></xliff>"
    )


def xxe_txlf() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE xliff [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>\n'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:gs4tr="{GS4TR_NS}">'
        '<file original="a.html" source-language="en-US" target-language="it-IT" gs4tr:wordcount="1">'
        '<body><trans-unit id="1"><source>&xxe;</source></trans-unit></body></file></xliff>'
    )


def deep_group_txlf(depth: int = 40) -> str:
    opening = "".join(
        f'<group id="g{n}" restype="x-paragraph">' for n in range(depth)
    )
    closing = "</group>" * depth
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:gs4tr="{GS4TR_NS}">'
        + _file_open()
        + _header()
        + f'''
    <body>{opening}
      <trans-unit id="1-1-1" gs4tr:wordcount="2"><source>Hello.</source></trans-unit>
    {closing}</body>
  </file>
</xliff>
'''
    )


def many_units_txlf(count: int) -> str:
    units = "".join(
        f'<trans-unit id="1-1-{index}" gs4tr:wordcount="1"><source>Line {index}.</source></trans-unit>'
        for index in range(1, count + 1)
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<xliff version="1.2" xmlns="{XLIFF_NS}" xmlns:gs4tr="{GS4TR_NS}">'
        + _file_open()
        + _header()
        + f'''
    <body><group id="page-1" restype="x-page">{units}</group></body>
  </file>
</xliff>
'''
    )
