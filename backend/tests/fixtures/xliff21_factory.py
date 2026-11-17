"""Deterministic synthetic OASIS XLIFF 2.1 fixture builder.

Every fixture is generated in memory and is **entirely synthetic** (no customer, project or
vendor data). Shapes mirror the OASIS XLIFF 2.1 Standard (13 February 2018):

* root ``<xliff xmlns="urn:oasis:names:tc:xliff:document:2.0" version="2.1" srcLang trgLang>``
  — 2.1 keeps the 2.0 core namespace, so the *declared version* is the discriminator;
* the 2.0 core grammar unchanged: ``<file>``/``<group>``/``<unit>``/``<segment>``/
  ``<ignorable>``, ``state``/``subState`` on the container, the 2.0 inline vocabulary;
* the ITS Module (W3C namespace ``http://www.w3.org/2005/11/its`` + XLIFF namespace
  ``urn:oasis:names:tc:xliff:itsm:2.1``): ``<its:locQualityIssues>`` under ``<unit>``,
  ``<its:provenanceRecords>`` under ``<file>``/``<group>``/``<unit>``, ``its:version="2.0"``,
  inline ITS attributes on ``<mrk>``, standoff references;
* the informative Change Tracking extension
  (``urn:oasis:names:tc:xliff:changetracking:2.0``, §5.6);
* the 2.1-only documents the profile must refuse: wrong/missing version, ``version="2.2"``,
  the 2.2 core namespace, ``xs:language`` violations, ITS/Change-Tracking structure errors,
  namespace confusion (``…:metadata:2.1``, ``…:changetracking:2.1``).

XLIFF 2.2 has its own dedicated filter package (``app.filters.xliff22``) and its own factory
(:mod:`tests.fixtures.xliff22_factory`); a 2.2-namespace document is therefore *detected* as
``xliff22`` and only refused when it is handed to the 2.1 parser directly.

The factory reuses the 2.0 builders (:mod:`tests.fixtures.xliff2_factory`) instead of
duplicating the document shapes, so a 2.1 fixture is a genuine 2.1 document and not a copy.
"""

from __future__ import annotations

from tests.fixtures.xliff2_factory import (  # noqa: F401  (re-exported for fixtures)
    BOM,
    VENDOR_NS,
    XLIFF2_NS,
    build_xliff2,
    esc,
    file_xml,
    ignorable_xml,
    segment_xml,
    unit_xml,
)

XLIFF21_VERSION = "2.1"
XLIFF22_NS = "urn:oasis:names:tc:xliff:document:2.2"
ITS_NS = "http://www.w3.org/2005/11/its"
ITSM_NS = "urn:oasis:names:tc:xliff:itsm:2.1"
CHANGE_TRACKING_NS = "urn:oasis:names:tc:xliff:changetracking:2.0"
CHANGE_TRACKING_UNDEFINED_NS = "urn:oasis:names:tc:xliff:changetracking:2.1"
METADATA_21_NS = "urn:oasis:names:tc:xliff:metadata:2.1"
METADATA_NS = "urn:oasis:names:tc:xliff:metadata:2.0"
XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'

#: ITS namespaces declared on every ITS-bearing fixture.
ITS_DECL = f' xmlns:its="{ITS_NS}" its:version="2.0" xmlns:itsm="{ITSM_NS}"'
ITS_DECL_NO_VERSION = f' xmlns:its="{ITS_NS}" xmlns:itsm="{ITSM_NS}"'
CT_DECL = f' xmlns:ctr="{CHANGE_TRACKING_NS}"'


def build_xliff21(
    body: str,
    *,
    ns: str = XLIFF2_NS,
    version: str | None = XLIFF21_VERSION,
    src_lang: str | None = "en-US",
    trg_lang: str | None = "fa-AF",
    prefix: str = "",
    extra_ns: str = "",
    root_attrs: str = "",
) -> bytes:
    """Assemble a complete (synthetic) XLIFF 2.1 document around ``body``."""
    return build_xliff2(
        body,
        ns=ns,
        version=version if version is not None else "2.1",
        src_lang=src_lang,
        trg_lang=trg_lang,
        prefix=prefix,
        extra_ns=extra_ns,
        root_attrs=root_attrs,
    )


def _drop_version(payload: bytes) -> bytes:
    """Remove ``version="…"`` from a built document (a synthetic malformed variant)."""
    text = payload.decode("utf-8")
    for candidate in (' version="2.1"', ' version="2.0"'):
        if candidate in text:
            return text.replace(candidate, "", 1).encode("utf-8")
    raise AssertionError("fixture builder produced no version attribute")


def as_xliff21(payload: bytes) -> bytes:
    """Re-declare an existing 2.0-shaped synthetic fixture as a 2.1 document.

    The 2.1 core grammar is the 2.0 core grammar, so this is the honest way to reuse the 2.0
    shapes (state variants, protected content, inline codes, RTL, …) without copying them.
    """
    text = payload.decode("utf-8")
    assert 'version="2.0"' in text, "source fixture is not a 2.0 document"
    return text.replace('version="2.0"', 'version="2.1"', 1).encode("utf-8")


# ── valid 2.1 documents ─────────────────────────────────────────────────────


def minimal_xliff21() -> bytes:
    """Smallest valid 2.1 document: one file, one unit, one id-less segment, no target."""
    return build_xliff21(
        file_xml(
            unit_xml(
                segment_xml("Procurement framework agreement signed in 2026.", sid=None)
            )
        ),
        trg_lang=None,
    )


def basic_xliff21() -> bytes:
    body = file_xml(
        unit_xml(
            segment_xml(
                "The agreement enters into force today.",
                target="موافقتنامه از امروز نافذ می‌گردد.",
                sid="s1",
                state="translated",
            )
        )
        + unit_xml(
            segment_xml(
                "Payment is due within 30 days.",
                target="پرداخت باید ظرف ۳۰ روز انجام شود.",
                sid="s1",
                state="final",
            ),
            uid="u2",
        )
    )
    return build_xliff21(body)


def its_rich_xliff21() -> bytes:
    """ITS Module: standoff containers, inline annotations and a resolved reference."""
    unit = (
        "<unit id=\"u1\">"
        '<its:locQualityIssues xml:id="lqi1">'
        '<its:locQualityIssue locQualityIssueType="misspelling"'
        ' locQualityIssueComment="unknown word" locQualityIssueSeverity="50"/>'
        '<its:locQualityIssue locQualityIssueType="grammar"'
        ' locQualityIssueComment="sentence is not capitalised" locQualityIssueSeverity="30"/>'
        "</its:locQualityIssues>"
        '<its:provenanceRecords xml:id="prov1">'
        '<its:provenanceRecord revPerson="Synthetic Reviewer"'
        ' revOrg="Synthetic Bureau" tool="SyntheticCAT"/>'
        '<its:provenanceRecord person="Synthetic Translator"'
        ' org="Synthetic Bureau"/>'
        "</its:provenanceRecords>"
        '<segment id="s1" state="translated">'
        '<source>Text with an <mrk id="m1" type="its:generic"'
        ' its:termConfidence="0.9">annotated span</mrk>.</source>'
        "<target><mrk id=\"m1\" type=\"its:generic\" its:locQualityIssuesRef=\"lqi1\""
        ' its:provenanceRecordsRef="prov1" its:annotatorsRef="localization-quality-issue|qa">'
        "متن با گسترهٔ حاشیه‌نویسی‌شده.</mrk></target>"
        "</segment>"
        "</unit>"
    )
    body = file_xml(
        '<its:provenanceRecords xml:id="prov-file"><its:provenanceRecord'
        ' tool="SyntheticExtractor"/></its:provenanceRecords>' + unit,
        original="its.docx",
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_no_version_xliff21() -> bytes:
    """ITS in use without ``its:version`` — optional per §5.9.12, must be accepted."""
    body = file_xml(
        "<unit id=\"u1\">"
        '<its:locQualityIssues xml:id="lqi1">'
        '<its:locQualityIssue locQualityIssueType="terminology"/>'
        "</its:locQualityIssues>"
        '<segment id="s1" state="translated"><source>Term.</source>'
        '<target><mrk id="m1" type="its:generic" its:locQualityIssuesRef="#lqi1">'
        "اصطلاح.</mrk></target></segment>"
        "</unit>"
    )
    return build_xliff21(body, extra_ns=ITS_DECL_NO_VERSION)


def its_group_provenance_xliff21() -> bytes:
    body = file_xml(
        '<group id="g1" its:annotatorsRef="terminology|synthetic-tool">'
        '<its:provenanceRecords xml:id="prov-g">'
        '<its:provenanceRecord tool="SyntheticGroupTool"/>'
        "</its:provenanceRecords>"
        + unit_xml(
            segment_xml(
                "Grouped content.",
                target="محتوای گروه‌بندی‌شده.",
                sid="s1",
                state="translated",
            )
        )
        + "</group>"
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def change_tracking_xliff21() -> bytes:
    """Change Tracking as an informative extension (§5.6), preserved but not interpreted."""
    unit = (
        "<unit id=\"u1\">"
        '<ctr:changeTrack><ctr:revisions appliesTo="u1" currentVersion="2">'
        '<ctr:revision author="Synthetic Translator" datetime="2026-01-01T00:00:00Z"'
        ' version="2"><ctr:item property="target">متن پیشین.</ctr:item></ctr:revision>'
        '<ctr:revision author="Synthetic Reviewer" datetime="2026-01-02T00:00:00Z"'
        ' version="3"><ctr:item property="target">متن بازبینی‌شده.</ctr:item></ctr:revision>'
        "</ctr:revisions></ctr:changeTrack>"
        + segment_xml(
            "Content under change tracking.",
            target="محتوای تحت پیگیری تغییر.",
            sid="s1",
            state="reviewed",
        )
        + "</unit>"
    )
    return build_xliff21(file_xml(unit, original="ct.docx"), extra_ns=CT_DECL)


def its_and_change_tracking_xliff21() -> bytes:
    """Both 2.1-specific structures in one document (import/export fidelity fixture)."""
    unit = (
        "<unit id=\"u1\">"
        '<its:locQualityIssues xml:id="lqi1">'
        '<its:locQualityIssue locQualityIssueType="grammar"'
        ' locQualityIssueComment="synthetic note"/>'
        "</its:locQualityIssues>"
        '<ctr:changeTrack><ctr:revisions appliesTo="u1">'
        '<ctr:revision version="1"><ctr:item property="notes">first revision</ctr:item>'
        "</ctr:revision></ctr:revisions></ctr:changeTrack>"
        '<segment id="s1" state="translated">'
        '<source>Inline <mrk id="m1" type="its:generic" its:termConfidence="0.9">'
        "annotated code</mrk> with ITS.</source>"
        "<target>درون‌خطی <mrk id=\"m1\" type=\"its:generic\""
        ' its:locQualityIssuesRef="lqi1">کد حاشیه‌نویسی‌شده</mrk> با ITS.</target>'
        "</segment>"
        "</unit>"
    )
    return build_xliff21(
        file_xml(unit, original="both.docx", notes='<notes><note id="n1">qa</note></notes>'),
        extra_ns=ITS_DECL + CT_DECL,
    )


def its_inline_attributes_only_xliff21() -> bytes:
    """Inline-only ITS annotations (no standoff containers, no ITS elements)."""
    body = file_xml(
        "<unit id=\"u1\">"
        '<segment id="s1" state="translated">'
        '<source><mrk id="m1" type="its:generic" its:termConfidence="0.8">Economy</mrk> '
        "has been growing in 2016.</source>"
        "<target><mrk id=\"m1\" type=\"its:generic\" its:tool=\"Synthetic Hub\""
        ' its:person="Synthetic Translator" its:revPerson="Synthetic Reviewer">'
        "اقتصاد</mrk> در سال ۲۰۱۶ رشد کرد.</target>"
        "</segment>"
        "</unit>"
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def change_tracking_undefined_namespace_xliff21() -> bytes:
    """The stray ``…:changetracking:2.1`` spelling: extension data, reported, never assumed."""
    body = file_xml(
        '<ctr:changeTrack><ctr:revisions appliesTo="u1">'
        '<ctr:revision version="1"><ctr:item property="target">prior</ctr:item></ctr:revision>'
        "</ctr:revisions></ctr:changeTrack>"
        + unit_xml(
            segment_xml(
                "Undefined-namespace change tracking.",
                target="پیگیری تغییر با فضای‌نام تعریف‌نشده.",
                sid="s1",
                state="translated",
            )
        )
    )
    return build_xliff21(
        body, extra_ns=f' xmlns:ctr="{CHANGE_TRACKING_UNDEFINED_NS}"'
    )


def metadata_21_namespace_xliff21() -> bytes:
    """``…:metadata:2.1`` is not defined by 2.1: foreign content, preserved and reported."""
    body = file_xml(
        unit_xml(
            '<mda:metadata><mda:metaGroup category="doc">'
            '<mda:meta type="project">synthetic</mda:meta></mda:metaGroup></mda:metadata>'
            + segment_xml(
                "Metadata in an undefined namespace.",
                target="فراداده در فضای‌نام تعریف‌نشده.",
                sid="s1",
                state="translated",
            )
        )
    )
    return build_xliff21(body, extra_ns=f' xmlns:mda="{METADATA_21_NS}"')


def metadata_20_module_xliff21() -> bytes:
    """The real (unchanged) 2.0 metadata module inside a 2.1 document."""
    body = file_xml(
        unit_xml(
            '<mda:metadata><mda:metaGroup category="doc">'
            '<mda:meta type="project">synthetic</mda:meta></mda:metaGroup></mda:metadata>'
            + segment_xml(
                "Metadata in the 2.0 module namespace.",
                target="فراداده در فضای‌نام ماژول ۲.۰.",
                sid="s1",
                state="translated",
            )
        )
    )
    return build_xliff21(body, extra_ns=f' xmlns:mda="{METADATA_NS}"')


def bom_xliff21() -> bytes:
    """UTF-8 BOM + XML declaration: a zero-change export must return these exact bytes."""
    return BOM + basic_xliff21()


def prefixed_xliff21() -> bytes:
    body = (
        f'<x:file xmlns:x="{XLIFF2_NS}" id="f1" original="prefixed.docx">'
        f'<x:unit id="u1"><x:segment id="s1" state="translated">'
        "<x:source>Prefixed XLIFF 2.1 document.</x:source>"
        "<x:target>سند ۲.۱ با پیشوند.</x:target>"
        "</x:segment></x:unit></x:file>"
    )
    return build_xliff21(body, ns=XLIFF2_NS, prefix="x")


def protected_content_xliff21() -> bytes:
    body = file_xml(
        unit_xml(
            '<segment id="s1" state="translated">'
            "<source>Keep <mrk id=\"p1\" translate=\"no\">this exact</mrk> text.</source>"
            '<target>نگه دار <mrk id="p1" translate="no">this exact</mrk> متن.</target>'
            "</segment>"
        )
        + unit_xml(
            segment_xml("Protected unit content.", sid="s1"),
            uid="u-protected",
            attrs=' translate="no"',
        )
    )
    return build_xliff21(body)


def state_variants_xliff21() -> bytes:
    """The 2.1 ``state``/``subState`` vocabulary on the container (not on ``<target>``)."""
    body = file_xml(
        unit_xml(
            segment_xml("Initial segment.", target="قطعهٔ اولیه.", sid="s1", state="initial")
            + segment_xml(
                "Translated segment.",
                target="قطعهٔ ترجمه‌شده.",
                sid="s2",
                state="translated",
            )
            + segment_xml(
                "Reviewed segment.",
                target="قطعهٔ بازبینی‌شده.",
                sid="s3",
                state="reviewed",
            )
            + segment_xml(
                "Final segment.", target="قطعهٔ نهایی.", sid="s4", state="final"
            )
            + segment_xml(
                "Draft segment.",
                target="قطعهٔ پیش‌نویس.",
                sid="s5",
                state="translated",
                substate="x-draft:draft",
            )
        )
    )
    return build_xliff21(body)


# ── 2.1-only refusals ───────────────────────────────────────────────────────


#: Whitespace spellings of a 2.1 version that must never be accepted as ``"2.1"``.
PADDED_VERSION_VALUES = (" 2.1 ", "2.1 ", " 2.1")


def padded_version_xliff21(value: str = " 2.1 ") -> bytes:
    """A valid 2.1 document whose root ``@version`` carries surrounding whitespace.

    The declared value is *not* ``"2.1"``; the exact-version contract requires the attribute to
    be compared verbatim, so every one of :data:`PADDED_VERSION_VALUES` must be refused. (Only
    space padding is used deliberately: XML attribute-value normalisation would rewrite literal
    tabs/newlines to spaces, which would make the raw-value assertion ambiguous.)
    """
    if value.strip() != "2.1" or value == "2.1":
        raise AssertionError(f"not a whitespace-padded 2.1 value: {value!r}")
    text = basic_xliff21().decode("utf-8")
    assert 'version="2.1"' in text
    return text.replace('version="2.1"', f'version="{value}"', 1).encode("utf-8")


def version_22_xliff21() -> bytes:
    """Core 2.0 namespace but ``version="2.2"``: must never be accepted."""
    return build_xliff21(
        file_xml(unit_xml(segment_xml("Version 2.2 declaration.", sid="s1"))),
        version="2.2",
    )


def core_namespace_22_xliff21() -> bytes:
    """A genuine 2.2-shaped document: routed to the 2.2 profile, refused by the 2.1 one."""
    return build_xliff21(
        file_xml(unit_xml(segment_xml("XLIFF 2.2 core namespace.", sid="s1"))),
        ns=XLIFF22_NS,
        version="2.2",
    )


def version_20_xliff21() -> bytes:
    """A 2.0 document (must dispatch to the 2.0 profile, never the 2.1 one)."""
    return build_xliff21(
        file_xml(unit_xml(segment_xml("Declared as XLIFF 2.0.", sid="s1"))),
        version="2.0",
    )


def missing_version_xliff21() -> bytes:
    return _drop_version(
        build_xliff21(file_xml(unit_xml(segment_xml("No version.", sid="s1"))))
    )


def wrong_namespace_xliff21() -> bytes:
    return build_xliff21(
        file_xml(unit_xml(segment_xml("Wrong namespace.", sid="s1"))),
        ns="urn:oasis:names:tc:xliff:document:1.2",
    )


def missing_src_lang_xliff21() -> bytes:
    return build_xliff21(
        file_xml(unit_xml(segment_xml("No source language.", sid="s1"))),
        src_lang=None,
    )


def invalid_language_tag_xliff21() -> bytes:
    """``en_US`` violates the ``xs:language`` type the 2.1 core schema enforces."""
    return build_xliff21(
        file_xml(unit_xml(segment_xml("Invalid language tag.", sid="s1"))),
        src_lang="en_US",
    )


def invalid_target_language_tag_xliff21() -> bytes:
    return build_xliff21(
        file_xml(unit_xml(segment_xml("Invalid target tag.", sid="s1"))),
        trg_lang="fa AF",
    )


def trg_lang_missing_with_target_xliff21() -> bytes:
    """§4.2.2.1: trgLang is required as soon as the document carries a ``<target>``."""
    return build_xliff21(
        file_xml(
            unit_xml(
                segment_xml(
                    "Target without trgLang.",
                    target="هدف بدون زبان مقصد.",
                    sid="s1",
                    state="translated",
                )
            )
        ),
        trg_lang=None,
    )


def xml_lang_mismatch_source_xliff21() -> bytes:
    return build_xliff21(
        file_xml(
            unit_xml(
                '<segment id="s1"><source xml:lang="de-DE">Falsche Sprache.</source>'
                "<target>زبان اشتباه.</target></segment>"
            )
        )
    )


def xml_lang_mismatch_target_xliff21() -> bytes:
    return build_xliff21(
        file_xml(
            unit_xml(
                '<segment id="s1" state="translated"><source>Right language.</source>'
                '<target xml:lang="de-DE">Falsche Zielsprache.</target></segment>'
            )
        )
    )


def xml_lang_matching_xliff21() -> bytes:
    """Explicit ``xml:lang`` values that agree with ``srcLang``/``trgLang`` (valid)."""
    return build_xliff21(
        file_xml(
            unit_xml(
                '<segment id="s1" state="translated">'
                '<source xml:lang="en-US">Matching source language.</source>'
                '<target xml:lang="fa-AF">زبان مبدأ منطبق.</target></segment>'
            )
        )
    )


def its_container_under_file_xliff21() -> bytes:
    """``<its:locQualityIssues>`` is only allowed under ``<unit>`` (§5.9.11)."""
    body = file_xml(
        '<its:locQualityIssues xml:id="lqi1">'
        '<its:locQualityIssue locQualityIssueType="grammar"/></its:locQualityIssues>'
        + unit_xml(segment_xml("Wrongly placed ITS container.", sid="s1"))
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_inside_segment_xliff21() -> bytes:
    """ITS elements inside translatable content are not allowed at all."""
    body = file_xml(
        unit_xml(
            '<segment id="s1"><source>Text.</source>'
            '<its:locQualityIssues xml:id="lqi1">'
            '<its:locQualityIssue locQualityIssueType="grammar"/></its:locQualityIssues>'
            "</segment>"
        )
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_missing_xml_id_xliff21() -> bytes:
    body = file_xml(
        unit_xml(
            '<its:provenanceRecords><its:provenanceRecord tool="SyntheticTool"/>'
            "</its:provenanceRecords>"
            + segment_xml("Missing ITS xml:id.", sid="s1")
        )
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_empty_container_xliff21() -> bytes:
    body = file_xml(
        unit_xml(
            '<its:locQualityIssues xml:id="lqi1"></its:locQualityIssues>'
            + segment_xml("Empty ITS container.", sid="s1")
        )
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_record_without_data_xliff21() -> bytes:
    body = file_xml(
        unit_xml(
            '<its:locQualityIssues xml:id="lqi1"><its:locQualityIssue/></its:locQualityIssues>'
            + segment_xml("ITS record without data attributes.", sid="s1")
        )
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_unknown_element_xliff21() -> bytes:
    body = file_xml(
        unit_xml(
            '<its:notAnItsElement xml:id="x1"/>'
            + segment_xml("Unknown ITS element.", sid="s1")
        )
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_dangling_ref_xliff21() -> bytes:
    body = file_xml(
        unit_xml(
            '<segment id="s1"><source>Text.</source>'
            '<target><mrk id="m1" type="its:generic" its:locQualityIssuesRef="missing">'
            "متن.</mrk></target></segment>"
        )
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_cross_unit_ref_xliff21() -> bytes:
    """A standoff container referenced from a different unit (§5.9.12 violation)."""
    unit_one = (
        "<unit id=\"u1\">"
        '<its:locQualityIssues xml:id="lqi1">'
        '<its:locQualityIssue locQualityIssueType="grammar"/></its:locQualityIssues>'
        '<segment id="s1"><source>First unit.</source>'
        '<target>واحد نخست.</target></segment>'
        "</unit>"
    )
    unit_two = (
        "<unit id=\"u2\">"
        '<segment id="s1"><source>Second unit.</source>'
        '<target><mrk id="m1" type="its:generic" its:locQualityIssuesRef="lqi1">'
        "واحد دوم.</mrk></target></segment>"
        "</unit>"
    )
    return build_xliff21(file_xml(unit_one + unit_two), extra_ns=ITS_DECL)


def its_duplicate_xml_id_xliff21() -> bytes:
    body = file_xml(
        unit_xml(
            '<its:locQualityIssues xml:id="dup">'
            '<its:locQualityIssue locQualityIssueType="grammar"/></its:locQualityIssues>',
            uid="u1",
        )
        + unit_xml(
            '<its:locQualityIssues xml:id="dup">'
            '<its:locQualityIssue locQualityIssueType="grammar"/></its:locQualityIssues>',
            uid="u2",
        )
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def its_bad_version_xliff21() -> bytes:
    body = file_xml(
        unit_xml(segment_xml("ITS version 2.1 is not defined.", sid="s1"))
    )
    return build_xliff21(
        body, extra_ns=f' xmlns:its="{ITS_NS}" its:version="2.1"'
    )


def itsm_bad_lang_xliff21() -> bytes:
    body = file_xml(
        '<group id="g1" itsm:lang="fa_AF">'
        + unit_xml(segment_xml("itsm:lang must be an xs:language.", sid="s1"))
        + "</group>"
    )
    return build_xliff21(body, extra_ns=ITS_DECL)


def change_tracking_bad_child_xliff21() -> bytes:
    body = file_xml(
        '<ctr:changeTrack><ctr:notRevisions appliesTo="u1"/>'
        '<ctr:revisions appliesTo="u1"><ctr:revision version="1">'
        '<ctr:item property="target">x</ctr:item></ctr:revision></ctr:revisions>'
        "</ctr:changeTrack>"
        + unit_xml(segment_xml("Bad change tracking child.", sid="s1"))
    )
    return build_xliff21(body, extra_ns=CT_DECL)


def change_tracking_missing_applies_to_xliff21() -> bytes:
    body = file_xml(
        "<ctr:changeTrack><ctr:revisions><ctr:revision version=\"1\">"
        '<ctr:item property="target">x</ctr:item></ctr:revision></ctr:revisions>'
        "</ctr:changeTrack>"
        + unit_xml(segment_xml("Missing appliesTo.", sid="s1"))
    )
    return build_xliff21(body, extra_ns=CT_DECL)


def change_tracking_missing_property_xliff21() -> bytes:
    body = file_xml(
        '<ctr:changeTrack><ctr:revisions appliesTo="u1">'
        "<ctr:revision version=\"1\"><ctr:item>no property</ctr:item></ctr:revision>"
        "</ctr:revisions></ctr:changeTrack>"
        + unit_xml(segment_xml("Missing property.", sid="s1"))
    )
    return build_xliff21(body, extra_ns=CT_DECL)


def change_tracking_bad_position_xliff21() -> bytes:
    """A ``<ctr:revision>`` outside ``<ctr:revisions>`` is not the extension's structure."""
    body = file_xml(
        '<ctr:revision version="1"><ctr:item property="target">x</ctr:item></ctr:revision>'
        + unit_xml(segment_xml("Misplaced revision.", sid="s1"))
    )
    return build_xliff21(body, extra_ns=CT_DECL)


def many_its_containers_xliff21(count: int = 3) -> bytes:
    units = "".join(
        f"<unit id=\"u{index}\">"
        f"<its:locQualityIssues xml:id=\"lqi{index}\">"
        "<its:locQualityIssue locQualityIssueType=\"grammar\"/></its:locQualityIssues>"
        f"<segment id=\"s1\"><source>Unit {index}.</source></segment></unit>"
        for index in range(1, count + 1)
    )
    return build_xliff21(file_xml(units), extra_ns=ITS_DECL)
