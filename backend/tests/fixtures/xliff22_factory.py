"""Deterministic synthetic OASIS XLIFF 2.2 fixture builder.

Every fixture is generated in memory and is **entirely synthetic** — no customer, project,
vendor or production data is used anywhere.

Shapes follow the published OASIS XLIFF 2.2 documents (Part 1: Core and Part 2: Extended,
both Committee Specifications dated 13 March 2025):

* root ``<xliff xmlns="urn:oasis:names:tc:xliff:document:2.2" version="2.2" srcLang trgLang>``
  — 2.2 has its **own** core namespace, so both the namespace *and* the raw version decide
  dispatch (unlike 2.1, which reuses the 2.0 namespace);
* the ordered root content model ``<notes>?``, ``<mda:metadata>?``, ``<file>+`` (§3.2.2.1);
* the core grammar shared with 2.0/2.1: ``<file>``/``<group>``/``<unit>``/``<segment>``/
  ``<ignorable>``, ``state``/``subState``, ``target/@order``, the inline vocabulary;
* the **Plural, Gender and Select module** (§4.9:
  ``urn:oasis:names:tc:xliff:pgs:1.0``) — ``pgs:switch`` on ``<unit>``, ``pgs:case`` on
  ``<segment>``;
* the **ITS Module** (§4.8: ``http://www.w3.org/2005/11/its`` +
  ``urn:oasis:names:tc:xliff:itsm:2.0``);
* the 2.0 module namespaces that 2.2 keeps unchanged (metadata, matches, glossary, fs,
  resourcedata, sizerestriction, validation);
* Change Tracking — **removed** from 2.2 by Appendix D item 09 — as preserved extension data;
* every document the profile must refuse: wrong core namespace, 2.0/2.1/missing/padded
  ``@version``, wrong root ordering/cardinality, conditional ``trgLang`` violations,
  ``xml:lang`` disagreement, malformed Plural/Gender/Select, unresolved/out-of-unit
  ``note/@ref``, mixed core namespaces, misplaced ITS content, DTD/XXE and malformed XML.

The factory reuses the 2.0 builders (:mod:`tests.fixtures.xliff2_factory`) instead of
duplicating the document shapes, so a 2.2 fixture is a genuine 2.2 document rather than a copy
of a 2.0 one with a different header.
"""

from __future__ import annotations

from tests.fixtures.xliff2_factory import (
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

XLIFF22_VERSION = "2.2"
XLIFF22_NS = "urn:oasis:names:tc:xliff:document:2.2"
XLIFF21_VERSION = "2.1"

PGS_NS = "urn:oasis:names:tc:xliff:pgs:1.0"
ITS_NS = "http://www.w3.org/2005/11/its"
ITSM_NS = "urn:oasis:names:tc:xliff:itsm:2.0"
ITSM_LEGACY_NS = "urn:oasis:names:tc:xliff:itsm:2.1"
METADATA_NS = "urn:oasis:names:tc:xliff:metadata:2.0"
METADATA_22_NS = "urn:oasis:names:tc:xliff:metadata:2.2"
CHANGE_TRACKING_NS = "urn:oasis:names:tc:xliff:changetracking:2.0"
MATCHES_NS = "urn:oasis:names:tc:xliff:matches:2.0"

PGS_DECL = f' xmlns:pgs="{PGS_NS}"'
ITS_DECL = f' xmlns:its="{ITS_NS}" its:version="2.0" xmlns:itsm="{ITSM_NS}"'
CT_DECL = f' xmlns:ctr="{CHANGE_TRACKING_NS}"'
MDA_DECL = f' xmlns:mda="{METADATA_NS}"'


def build_xliff22(
    body: str,
    *,
    ns: str = XLIFF22_NS,
    version: str | None = XLIFF22_VERSION,
    src_lang: str | None = "en-US",
    trg_lang: str | None = "fa-AF",
    prefix: str = "",
    extra_ns: str = "",
    root_attrs: str = "",
) -> bytes:
    """Assemble a complete XLIFF 2.2 document around ``body`` (the root children markup)."""
    src = f' srcLang="{src_lang}"' if src_lang is not None else ""
    trg = f' trgLang="{trg_lang}"' if trg_lang else ""
    tag = f"{prefix}:xliff" if prefix else "xliff"
    xmlns = f' xmlns:{prefix}="{ns}"' if prefix else f' xmlns="{ns}"'
    ver = f' version="{version}"' if version is not None else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f"<{tag}{xmlns}{extra_ns}{ver}{src}{trg}{root_attrs}>{body}</{tag}>"
    ).encode()


def notes_xml(body: str, *, nid: str | None = None, ref: str | None = None, attrs: str = "") -> str:
    """One ``<note>`` wrapper (id/ref/attributes are optional and independent)."""
    id_attr = f' id="{nid}"' if nid else ""
    ref_attr = f' ref="{ref}"' if ref is not None else ""
    return f'<notes><note{id_attr}{ref_attr}{attrs}>{body}</note></notes>'


def pgs_unit(
    variants: list[tuple[str, str, str | None]],
    *,
    uid: str = "tu1",
    switch: str = "plural:file_count",
    extra_attrs: str = "",
) -> str:
    """A ``<unit>`` with ``pgs:switch`` and one ``<segment pgs:case=…>`` per variant.

    ``variants`` is ``[(case, source, target_or_None)]``.
    """
    segments = "".join(
        segment_xml(
            source,
            target=target,
            sid=f"seg{index}",
            state="translated" if target is not None else None,
            attrs=f' pgs:case="{case}"',
        )
        for index, (case, source, target) in enumerate(variants, start=1)
    )
    return (
        f'<unit id="{uid}" pgs:switch="{switch}"{extra_attrs}>{segments}</unit>'
    )


# ── valid documents ──────────────────────────────────────────────────────────────────────


def minimal_xliff22() -> bytes:
    """Smallest valid document: one file, one unit, one id-less segment, no target."""
    return build_xliff22(
        file_xml(unit_xml('<segment><source>Hello</source></segment>')),
        trg_lang=None,
    )


def basic_xliff22() -> bytes:
    """Two segments with a shipped translation; the canonical import/export fixture."""
    return build_xliff22(
        file_xml(
            unit_xml(
                segment_xml("Hello world", target="سلام دنیا", sid="s1", state="translated")
                + segment_xml(
                    "Translate me", target="ترجمه کن", sid="s2", state="translated"
                )
            )
        )
    )


def bom_xliff22() -> bytes:
    """UTF-8 BOM + XML declaration, for the byte-identical no-op export guarantee."""
    return BOM + basic_xliff22()


def prefixed_xliff22() -> bytes:
    """Correct 2.2 namespace behind a prefix (prefix-agnostic dispatch).

    Every core element carries the prefix; only the URI matters to dispatch.
    """
    body = (
        '<x:file id="f1"><x:unit id="u1">'
        '<x:segment id="s1" state="translated"><x:source>Hello</x:source>'
        "<x:target>سلام</x:target></x:segment></x:unit></x:file>"
    )
    return build_xliff22(body, prefix="x")


def full_core_xliff22() -> bytes:
    """Every core structure the filter must preserve: skeleton/notes/originalData/ignorable.

    The root carries the ordered ``<notes>`` then ``<mda:metadata>`` before the ``<file>``.
    """
    body = (
        notes_xml("Document-level note.", nid="rn1")
        + '<mda:metadata><mda:metaGroup><mda:meta type="project">synthetic</mda:meta>'
        "</mda:metaGroup></mda:metadata>"
        + file_xml(
            unit_xml(
                segment_xml(
                    "Inline <pc id=\"1\">codes</pc> and <ph id=\"2\" disp=\"var\"/> here",
                    target="کدهای <pc id=\"1\">درون‌خطی</pc> و <ph id=\"2\" disp=\"var\"/> اینجا",
                    sid="s1",
                    state="translated",
                )
                + ignorable_xml("  ", iid="i1")
                + segment_xml("Second <mrk id=\"m1\" type=\"term\">term</mrk>", sid="s2"),
                uid="u1",
                notes=notes_xml("Unit note.", nid="un1"),
                original_data='<originalData><data id="d1">&lt;b&gt;</data></originalData>',
            ),
            fid="f1",
            notes=notes_xml("File note.", nid="fn1"),
            skeleton='<skeleton href="synthetic.docx"/>',
        )
    )
    return build_xliff22(body, extra_ns=MDA_DECL)


def protected_content_xliff22() -> bytes:
    """A ``translate="no"`` unit: its shipped target must never be overwritten."""
    return build_xliff22(
        file_xml(
            unit_xml(
                segment_xml("Brand name", target="نام تجاری", sid="s1", state="final"),
                uid="u_keep",
                attrs=' translate="no"',
            )
            + unit_xml(
                segment_xml("Translatable", target="قابل ترجمه", sid="s2", state="translated"),
                uid="u_edit",
            )
        )
    )


def pgs_plural_xliff22() -> bytes:
    """Part 2 §4.9.6.1 plural example: ``plural:file_count`` with 0/1/other."""
    return build_xliff22(
        file_xml(
            pgs_unit(
                [
                    ("0", "You deleted no file.", "هیچ فایلی حذف نکردید."),
                    ("1", "You deleted one file.", "یک فایل حذف کردید."),
                    (
                        "other",
                        'You deleted <ph id="1" disp="file_count"/> files.',
                        'شما <ph id="1" disp="file_count"/> فایل حذف کردید.',
                    ),
                ]
            )
        ),
        extra_ns=PGS_DECL,
    )


def pgs_ordinal_xliff22() -> bytes:
    """Part 2 §4.9.6.2 ordinal example (CLDR plural keywords on an ordinal selector).

    NOTE: the published example reuses ``<ph id="1">`` in all four sibling segments of one
    unit, while Part 1 §3.2.3 makes inline ids unique *within the enclosing ``<unit>`` except
    for the source/target counterparts. This filter enforces the core id rule, so the fixture
    uses one id per variant segment instead of copying the illustrative ids.
    """
    return build_xliff22(
        file_xml(
            pgs_unit(
                [
                    ("one", 'You won <ph id="1" disp="place"/>st place', None),
                    ("two", 'You won <ph id="2" disp="place"/>nd place', None),
                    ("few", 'You won <ph id="3" disp="place"/>rd place', None),
                    ("other", 'You won <ph id="4" disp="place"/>th place', None),
                ],
                switch="ordinal:place",
            )
        ),
        extra_ns=PGS_DECL,
    )


def pgs_gender_xliff22() -> bytes:
    """Part 2 §4.9.6.3 gender example, including a free-form fourth gender."""
    return build_xliff22(
        file_xml(
            pgs_unit(
                [
                    ("feminine", "You are invited to her party", "به مهمانی او دعوت شده‌اید"),
                    ("masculine", "You are invited to his party", "به مهمانی او دعوت شده‌اید"),
                    ("other", "You are invited to their party", "به مهمانی‌شان دعوت شده‌اید"),
                    ("inanimate", "It is invited", "دعوت شده است"),
                ],
                switch="gender:host_gender",
            )
        ),
        extra_ns=PGS_DECL,
    )


def pgs_combined_xliff22() -> bytes:
    """Part 2 §4.9.6.4: two selectors (gender + plural), so every case is a 2-tuple."""
    return build_xliff22(
        file_xml(
            pgs_unit(
                [
                    ("feminine 0", "She invited nobody", None),
                    ("feminine 1", "She invited one guest", None),
                    ("feminine other", "She invited guests", None),
                    ("masculine 0", "He invited nobody", None),
                    ("masculine 1", "He invited one guest", None),
                    ("masculine other", "He invited guests", None),
                ],
                switch="gender:host_gender plural:guest_count",
            )
        ),
        extra_ns=PGS_DECL,
    )


def pgs_select_xliff22() -> bytes:
    """Part 2 §4.9.5.1 ``select`` selector: arbitrary values are allowed."""
    return build_xliff22(
        file_xml(
            pgs_unit(
                [
                    ("chrome", "Open in Chrome", None),
                    ("firefox", "Open in Firefox", None),
                    ("other", "Open in your browser", None),
                ],
                switch="select:browser",
            )
        ),
        extra_ns=PGS_DECL,
    )


def pgs_nested_in_group_xliff22() -> bytes:
    """A PGS unit nested in a group, to prove unit scoping is not tied to ``<file>``."""
    return build_xliff22(
        notes_xml("root note")
        + file_xml(
            '<group id="g1">'
            + pgs_unit(
                [("1", "One item", None), ("other", "Many items", None)],
                uid="tu9",
                switch="plural:count",
            )
            + "</group>"
        ),
        extra_ns=PGS_DECL,
    )


def metadata_20_module_xliff22() -> bytes:
    """A 2.2 document with the *unchanged* 2.0 metadata module namespace."""
    return build_xliff22(
        '<mda:metadata><mda:metaGroup><mda:meta type="x">y</mda:meta></mda:metaGroup>'
        "</mda:metadata>" + file_xml(unit_xml(segment_xml("Hi", sid="s1"))),
        extra_ns=MDA_DECL,
        trg_lang=None,
    )


def its_xliff22() -> bytes:
    """ITS Module structures that must be validated and preserved (never interpreted)."""
    body = file_xml(
        unit_xml(
            '<itsm:locQualityIssues xml:id="lqi1">'
            '<itsm:locQualityIssue locQualityIssueType="typography" '
            'locQualityIssueComment="synthetic issue"/>'
            "</itsm:locQualityIssues>"
            + segment_xml(
                'A <mrk id="m1" type="term">term</mrk> and a '
                '<mrk id="m2" type="comment">commented</mrk> span',
                target="یک <mrk id=\"m1\" type=\"term\">اصطلاح</mrk>",
                sid="s1",
                state="translated",
            ),
            uid="u1",
        )
    )
    return build_xliff22(body, extra_ns=ITS_DECL)


def its_legacy_namespace_xliff22() -> bytes:
    """The ``itsm:2.1`` spelling that one Part 1 ``<mrk>`` wildcard sentence still uses."""
    body = file_xml(
        unit_xml(
            segment_xml(
                '<pc id="1"><mrk id="m1" itsm:lang="fr" type="its:generic">bonjour</mrk></pc>',
                sid="s1",
            )
        )
    )
    return build_xliff22(
        body, extra_ns=f' xmlns:its="{ITS_NS}" xmlns:itsm="{ITSM_LEGACY_NS}"', trg_lang=None
    )


def change_tracking_xliff22() -> bytes:
    """Change Tracking content: **removed** from 2.2, so preserved extension data only."""
    body = file_xml(
        unit_xml(
            '<ctr:changeTrack><ctr:revisions appliesTo="s1">'
            '<ctr:revision><ctr:item property="x">y</ctr:item></ctr:revision>'
            "</ctr:revisions></ctr:changeTrack>"
            + segment_xml("Hello", sid="s1"),
            uid="u1",
        )
    )
    return build_xliff22(body, extra_ns=CT_DECL, trg_lang=None)


def vendor_extension_xliff22() -> bytes:
    """A vendor extension element/attribute that must survive round-trips untouched."""
    body = file_xml(
        unit_xml(
            f'<v:custom xmlns:v="{VENDOR_NS}" v:flag="1">payload</v:custom>'
            + segment_xml("Hello", sid="s1", attrs=f' xmlns:v="{VENDOR_NS}" v:note="keep"'),
            uid="u1",
        )
    )
    return build_xliff22(body)


def note_ref_xliff22() -> bytes:
    """A valid ``<note>/@ref`` pointing at a segment of the same unit (relative + absolute)."""
    unit = unit_xml(
        notes_xml("annotates segment 2", nid="un1", ref="#f=f1/u=u1/s2")
        + segment_xml("First", sid="s1")
        + segment_xml("Second", sid="s2"),
        uid="u1",
    )
    return build_xliff22(file_xml(unit), trg_lang=None)


def note_ref_bare_id_xliff22() -> bytes:
    """The relative form ``#s2`` of the same reference (Part 2 §2.3)."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                notes_xml("relative", nid="un1", ref="#s2")
                + segment_xml("First", sid="s1")
                + segment_xml("Second", sid="s2"),
                uid="u1",
            )
        ),
        trg_lang=None,
    )


def note_ref_to_target_inline_xliff22() -> bytes:
    """A reference to a ``<target>`` inline element through the ``t=`` selector."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                notes_xml("target span", nid="un1", ref="#t=1")
                + segment_xml(
                    'A <ph id="1" disp="v"/> here',
                    target='A <ph id="1" disp="v"/> here',
                    sid="s1",
                    state="translated",
                ),
                uid="u1",
            )
        )
    )


def group_xml(body: str, *, gid: str = "g1", notes: str = "") -> str:
    """One ``<group>`` wrapper (Part 1 §3.2.2.4: ``notes?`` then ``unit|group*``)."""
    return f'<group id="{gid}">{notes}{body}</group>'


# ── fragment identification (Part 2 §2.1–§2.3): note/@ref expressions ────────────────────
#
# Every fixture below exercises the *whole* reference expression, not just its last selector.
# The refusals are grouped by the clause they violate:
#   §2     grammar, no duplicate prefixes, f→g→u order, exactly one terminal selector and last;
#   §2.1   ``f``/``g``/``u`` name real file/group/unit ids of the enclosing ancestry;
#   §2.3   a reference without a leading ``/`` is relative and inherits omitted selectors.


def _grouped_note_ref(ref: str, *, gid: str = "g1", uid: str = "u1") -> bytes:
    """A note (with ``ref``) inside a unit that sits inside a group inside the file."""
    return build_xliff22(
        file_xliff(
            group_xml(
                unit_xml(
                    notes_xml("grouped annotation", nid="un1", ref=ref)
                    + segment_xml("First", sid="s1")
                    + segment_xml("Second", sid="s2"),
                    uid=uid,
                ),
                gid=gid,
            )
        ),
        trg_lang=None,
    )


def note_ref_combining_mark_id_xliff22() -> bytes:
    """A segment id containing a combining mark (``U+064B``) — a legal XML ``NMTOKEN``.

    Part 2 §2 types ``<id>`` as ``NMTOKEN``, and XML 1.0 (Fifth Edition) §2.3 ``NameChar``
    includes ``#x0300-#x036F``, so harakat/nukta/diacritics are valid identifier characters.
    """
    return _unit_note_ref("#\u0641\u0642\u0631\u0629\u064b", uid="u1").replace(
        b'<segment id="s1">', b'<segment id="\xd9\x81\xd9\x82\xd8\xb1\xd8\xa9\xd9\x8b">'
    )


def note_ref_nmtoken_punctuation_id_xliff22() -> bytes:
    """An id built from ``NMTOKEN``-only characters that are not letters: ``.``, ``-``, digits."""
    return _unit_note_ref("#f=f1/.s-1", uid="u1").replace(
        b'<segment id="s1">', b'<segment id=".s-1">'
    )


def note_ref_invalid_nmtoken_char_xliff22() -> bytes:
    """A selector containing ``U+00AA``: accepted by Python's ``\\w``, **not** an XML NameChar."""
    return _unit_note_ref("#\u00aa1")


def _unit_note_ref(ref: str, *, uid: str = "u1") -> bytes:
    """A note (with ``ref``) inside a unit that sits directly inside the file."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                notes_xml("flat annotation", nid="un1", ref=ref)
                + segment_xml("First", sid="s1")
                + segment_xml("Second", sid="s2"),
                uid=uid,
            )
        ),
        trg_lang=None,
    )


# valid expressions ───────────────────────────────────────────────────────────────────────


def note_ref_relative_inherits_unit_xliff22() -> bytes:
    """``#u=u1/s2`` — file and group omitted, so both are inherited (§2.3)."""
    return _grouped_note_ref("#u=u1/s2")


def note_ref_relative_inherits_file_xliff22() -> bytes:
    """``#f=f1/s2`` — group and unit omitted, inherited from the enclosing group/unit."""
    return _grouped_note_ref("#f=f1/s2")


def note_ref_relative_inherits_all_xliff22() -> bytes:
    """``#s2`` inside a group — file, group and unit all inherited."""
    return _grouped_note_ref("#s2")


def note_ref_absolute_full_path_xliff22() -> bytes:
    """``#/f=f1/g=g1/u=u1/s2`` — absolute, every ancestor selector declared in order."""
    return _grouped_note_ref("#/f=f1/g=g1/u=u1/s2")


def note_ref_nested_group_outer_selector_xliff22() -> bytes:
    """``g`` naming an outer ancestor group of the unit is a valid ancestor selector."""
    body = file_xliff(
        group_xml(
            group_xml(
                unit_xml(
                    notes_xml("nested", nid="un1", ref="#f=f1/g=g1/u=u1/s1")
                    + segment_xml("Nested", sid="s1"),
                    uid="u1",
                ),
                gid="g2",
            ),
            gid="g1",
        )
    )
    return build_xliff22(body, trg_lang=None)


def note_ref_source_inline_xliff22() -> bytes:
    """``#m1`` — a bare id addressing an inline element in ``<source>`` (§2.1)."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                notes_xml("source span", nid="un1", ref="#m1")
                + segment_xml('A <mrk id="m1" type="term">term</mrk> here', sid="s1"),
                uid="u1",
            )
        ),
        trg_lang=None,
    )


# refusals: §2.1 ancestor selectors that disagree with the real ancestry ──────────────────


def note_ref_wrong_file_xliff22() -> bytes:
    return _unit_note_ref("#f=f_other/u=u1/s1")


def note_ref_wrong_group_xliff22() -> bytes:
    return _grouped_note_ref("#f=f1/g=g_other/u=u1/s1")


def note_ref_group_selector_outside_group_xliff22() -> bytes:
    """The unit is not inside any group, so ``g=`` cannot name its enclosing group."""
    return _unit_note_ref("#f=f1/g=g1/u=u1/s1")


def note_ref_wrong_unit_xliff22() -> bytes:
    return _unit_note_ref("#f=f1/u=u_other/s1")


# refusals: §2 duplicate prefixes and f→g→u ordering ─────────────────────────────────────


def note_ref_duplicate_file_prefix_xliff22() -> bytes:
    return _grouped_note_ref("#f=f1/f=f1/u=u1/s2")


def note_ref_duplicate_unit_prefix_xliff22() -> bytes:
    return _grouped_note_ref("#u=u1/u=u1/s2")


def note_ref_out_of_order_unit_before_file_xliff22() -> bytes:
    return _grouped_note_ref("#u=u1/f=f1/s2")


def note_ref_out_of_order_group_before_file_xliff22() -> bytes:
    return _grouped_note_ref("#g=g1/f=f1/u=u1/s2")


# refusals: §2 terminal-selector rules and §2.2 module prefixes ──────────────────────────


def note_ref_duplicate_terminal_xliff22() -> bytes:
    """Two terminal selectors (both bare ids)."""
    return _unit_note_ref("#s1/s2")


def note_ref_terminal_not_last_xliff22() -> bytes:
    """A bare segment id followed by an ancestor selector."""
    return _unit_note_ref("#s1/u=u1")


def note_ref_missing_terminal_xliff22() -> bytes:
    """``#f=f1/u=u1`` names the unit itself, never a segment/source/target."""
    return _unit_note_ref("#f=f1/u=u1")


def note_ref_absolute_missing_unit_xliff22() -> bytes:
    """An absolute reference inherits nothing (§2.3), so it must name the unit."""
    return _unit_note_ref("#/f=f1/s1")


def note_ref_module_prefix_xliff22() -> bytes:
    """A registered module selector (``mda=``) is not a note reference target."""
    return _unit_note_ref("#mda=meta1")


def note_ref_unregistered_prefix_xliff22() -> bytes:
    return _unit_note_ref("#zz=x1")


def note_ref_malformed_selector_xliff22() -> bytes:
    """An empty selector between two separators."""
    return _unit_note_ref("#f=f1//u=u1/s1")


def note_ref_not_a_fragment_xliff22() -> bytes:
    """A non-fragment IRI cannot name an element of the enclosing unit."""
    return _unit_note_ref("https://example.test/notes/1")


def file_xliff(body: str, **kwargs: object) -> str:
    """Alias kept for readability in the fixtures above (delegates to ``file_xml``)."""
    return file_xml(body, **kwargs)


# ── refusals: namespace / version dispatch ──────────────────────────────────────────────


def xliff20_document() -> bytes:
    """A genuine 2.0 document (2.0 namespace, ``version="2.0"``) for cross-version tests."""
    return build_xliff2(
        file_xml(unit_xml(segment_xml("Hello", sid="s1"))),
        version="2.0",
        trg_lang=None,
    )


def xliff21_document() -> bytes:
    """A genuine 2.1 document (2.0 namespace, ``version="2.1"``) for cross-version tests."""
    return build_xliff2(
        file_xml(unit_xml(segment_xml("Hello", sid="s1"))),
        version="2.1",
        trg_lang=None,
    )


def xliff21_namespace_xliff22_version() -> bytes:
    """2.0/2.1 core namespace carrying ``version="2.2"`` (namespace/version mismatch)."""
    return build_xliff2(
        file_xml(unit_xml(segment_xml("Hello", sid="s1"))),
        ns=XLIFF2_NS,
        version="2.2",
        trg_lang=None,
    )


def wrong_namespace_xliff22() -> bytes:
    """The 2.0 core namespace with the 2.2 version — the classic 2.1-era confusion."""
    return build_xliff22(
        file_xml(unit_xml(segment_xml("Hello", sid="s1"))),
        ns=XLIFF2_NS,
        trg_lang=None,
    )


def weird_namespace_xliff22() -> bytes:
    """A foreign namespace advertising ``version="2.2"``."""
    return build_xliff22(
        file_xml(unit_xml(segment_xml("Hello", sid="s1"))),
        ns="urn:example:not-an-xliff-namespace",
        trg_lang=None,
    )


def wrong_version_xliff22(version: str = "2.0") -> bytes:
    """The 2.2 namespace declaring a 2.0/2.1/unknown version (schema-valid, contradictory)."""
    return build_xliff22(file_xml(unit_xml(segment_xml("Hello", sid="s1"))), version=version, trg_lang=None)


def padded_version_xliff22(version: str) -> bytes:
    """The 2.2 namespace with a whitespace-padded version (raw comparison must refuse it)."""
    return build_xliff22(file_xml(unit_xml(segment_xml("Hello", sid="s1"))), version=version, trg_lang=None)


def missing_version_xliff22() -> bytes:
    """No ``@version`` at all."""
    return build_xliff22(file_xliff(unit_xml(segment_xml("Hello", sid="s1"))), version=None, trg_lang=None)


def mixed_core_namespace_xliff22() -> bytes:
    """A 2.2 root with a ``<file>`` in the 2.0 namespace (namespace confusion)."""
    body = f'<file xmlns="{XLIFF2_NS}" id="f1"><unit id="u1">{segment_xml("Hello", sid="s1")}</unit></file>'
    return build_xliff22(body, trg_lang=None)


# ── refusals: root structure / language ──────────────────────────────────────────────────


def missing_src_lang_xliff22() -> bytes:
    return build_xliff22(file_xliff(unit_xml(segment_xml("Hello", sid="s1"))), src_lang=None, trg_lang=None)


def invalid_src_lang_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(unit_xml(segment_xml("Hello", sid="s1"))),
        src_lang="en_US!",
        trg_lang=None,
    )


def padded_src_lang_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(unit_xml(segment_xml("Hello", sid="s1"))),
        src_lang=" en ",
        trg_lang=None,
    )


def targets_without_trg_lang_xliff22() -> bytes:
    """``<target>`` present but no ``trgLang``: §3.2.2.1 requires trgLang iff targets exist."""
    return build_xliff22(
        file_xliff(
            unit_xml(segment_xml("Hello", target="سلام", sid="s1", state="translated"))
        ),
        trg_lang=None,
    )


def source_xml_lang_mismatch_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(
            unit_xml(
                segment_xml(
                    "Hello",
                    sid="s1",
                    attrs='',
                ).replace("<source>", '<source xml:lang="de-DE">')
            )
        )
    )


def root_notes_after_file_xliff22() -> bytes:
    """``<notes>`` after ``<file>`` violates the ordered root content model."""
    return build_xliff22(
        file_xliff(unit_xml(segment_xml("Hello", sid="s1"))) + notes_xml("late note"),
        trg_lang=None,
    )


def root_notes_duplicate_xliff22() -> bytes:
    return build_xliff22(
        notes_xml("one") + notes_xml("two") + file_xliff(unit_xml(segment_xml("Hello", sid="s1"))),
        trg_lang=None,
    )


def root_metadata_duplicate_xliff22() -> bytes:
    meta = (
        '<mda:metadata><mda:metaGroup><mda:meta type="x">y</mda:meta></mda:metaGroup>'
        "</mda:metadata>"
    )
    return build_xliff22(
        meta + meta + file_xliff(unit_xml(segment_xml("Hello", sid="s1"))),
        extra_ns=MDA_DECL,
        trg_lang=None,
    )


def root_metadata_before_notes_xliff22() -> bytes:
    meta = (
        '<mda:metadata><mda:metaGroup><mda:meta type="x">y</mda:meta></mda:metaGroup>'
        "</mda:metadata>"
    )
    return build_xliff22(
        meta + notes_xml("late") + file_xliff(unit_xml(segment_xml("Hello", sid="s1"))),
        extra_ns=MDA_DECL,
        trg_lang=None,
    )


def root_unknown_child_xliff22() -> bytes:
    """A vendor element at the root has no place in the 2.2 content model."""
    return build_xliff22(
        f'<v:root xmlns:v="{VENDOR_NS}"/>' + file_xliff(unit_xml(segment_xml("Hello", sid="s1"))),
        trg_lang=None,
    )


def no_file_xliff22() -> bytes:
    return build_xliff22("", trg_lang=None)


def metadata_22_namespace_xliff22() -> bytes:
    """``metadata:2.2`` is *not* a namespace 2.2 defines (modules keep ``:2.0``)."""
    return build_xliff22(
        f'<mda:metadata xmlns:mda="{METADATA_22_NS}"><mda:metaGroup>'
        f'<mda:meta type="x">y</mda:meta></mda:metaGroup></mda:metadata>'
        + file_xliff(unit_xml(segment_xml("Hello", sid="s1"))),
        trg_lang=None,
    )


# ── refusals: Plural / Gender / Select ──────────────────────────────────────────────────


def pgs_unknown_keyword_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(pgs_unit([("1", "One", None)], switch="pluralish:count")),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_missing_colon_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(pgs_unit([("1", "One", None)], switch="plural")),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_empty_switch_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(pgs_unit([("1", "One", None)], switch="")),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_arity_mismatch_xliff22() -> bytes:
    """Two selectors in ``switch`` but a single value in ``case`` (§4.9.5.2 MUST match)."""
    return build_xliff22(
        file_xliff(
            pgs_unit(
                [("feminine", "She invited", None)],
                switch="gender:host_gender plural:guest_count",
            )
        ),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_bad_numeric_xliff22() -> bytes:
    """``plural`` selector with a value that is neither numeric nor a plural keyword."""
    return build_xliff22(
        file_xliff(pgs_unit([("lots", "Many", None)])),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_icu_equals_spelling_xliff22() -> bytes:
    """The ICU ``=0`` spelling is not part of the published value space (fail closed)."""
    return build_xliff22(
        file_xliff(pgs_unit([("=0", "None", None)])),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_case_without_switch_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(
            unit_xml(segment_xml("One", sid="s1", attrs=' pgs:case="1"'), uid="tu1")
        ),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_module_element_xliff22() -> bytes:
    """The module defines *no* elements (§4.9.4), so ``<pgs:switch>`` is invalid."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                '<pgs:switch value="plural:count"/>' + segment_xml("One", sid="s1"),
                uid="tu1",
            )
        ),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_attribute_wrong_element_xliff22() -> bytes:
    """``pgs:case`` belongs on ``<segment>``; on ``<unit>`` it is refused."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                segment_xml("One", sid="s1"),
                uid="tu1",
                attrs=' pgs:switch="plural:count" pgs:case="1"',
            )
        ),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


def pgs_many_variants_xliff22(count: int) -> bytes:
    """``count`` variants on one unit, for the per-unit ceiling."""
    variants = [(str(i), f"Item {i}", None) for i in range(count)]
    return build_xliff22(
        file_xliff(pgs_unit(variants, switch="plural:count")),
        extra_ns=PGS_DECL,
        trg_lang=None,
    )


# ── refusals: note/@ref ─────────────────────────────────────────────────────────────────


def note_ref_unresolved_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(
            unit_xml(
                notes_xml("dangling", nid="un1", ref="#nope")
                + segment_xml("Hello", sid="s1"),
                uid="u1",
            )
        ),
        trg_lang=None,
    )


def note_ref_out_of_unit_xliff22() -> bytes:
    """A reference to a segment of *another* unit breaks the §3.2.2.9 unit scope."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                notes_xml("cross-unit", nid="un1", ref="#s9")
                + segment_xml("Hello", sid="s1"),
                uid="u1",
            )
            + unit_xml(segment_xml("Other", sid="s9"), uid="u2"),
            fid="f1",
        ),
        trg_lang=None,
    )


def note_ref_to_note_xliff22() -> bytes:
    """A reference that resolves to a ``<note>`` is not a segment/source/target."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                notes_xml("points at a note", nid="un1", ref="#n=n1")
                + segment_xml("Hello", sid="s1"),
                uid="u1",
            )
        ),
        trg_lang=None,
    )


def note_ref_without_unit_xliff22() -> bytes:
    """A file-level note carrying ``@ref`` has no enclosing unit to scope it."""
    return build_xliff22(
        file_xliff(
            notes_xml("file level", nid="fn1", ref="#s1")
            + unit_xml(segment_xml("Hello", sid="s1")),
            fid="f1",
        ),
        trg_lang=None,
    )


# ── refusals: ITS / inline / identity / security ────────────────────────────────────────


def its_misplaced_xliff22() -> bytes:
    """``<its:locQualityIssues>`` is allowed in ``<unit>`` only."""
    return build_xliff22(
        file_xliff(
            '<itsm:locQualityIssues xml:id="lqi1">'
            '<itsm:locQualityIssue locQualityIssueType="typography"/>'
            "</itsm:locQualityIssues>" + unit_xml(segment_xml("Hello", sid="s1")),
            fid="f1",
        ),
        extra_ns=ITS_DECL,
        trg_lang=None,
    )


def its_ref_unresolved_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(
            unit_xml(
                '<itsm:locQualityIssues xml:id="lqi1">'
                '<itsm:locQualityIssue locQualityIssueType="typography"/>'
                "</itsm:locQualityIssues>"
                + segment_xml(
                    'A <mrk id="m1" type="generic" its:locQualityIssuesRef="#lqiX">span</mrk>',
                    sid="s1",
                ),
                uid="u1",
            )
        ),
        extra_ns=ITS_DECL,
        trg_lang=None,
    )


def its_version_invalid_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(unit_xml(segment_xml("Hello", sid="s1"))),
        extra_ns=f' xmlns:its="{ITS_NS}" its:version="2.1"',
        trg_lang=None,
    )


def duplicate_unit_id_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(
            unit_xml(segment_xml("A", sid="s1"), uid="dup")
            + unit_xml(segment_xml("B", sid="s2"), uid="dup")
        ),
        trg_lang=None,
    )


def duplicate_segment_id_xliff22() -> bytes:
    return build_xliff22(
        file_xliff(
            unit_xml(
                segment_xml("A", sid="dup") + segment_xml("B", sid="dup"),
                uid="u1",
            )
        ),
        trg_lang=None,
    )


def dangling_start_ref_xliff22() -> bytes:
    """``<sc startRef="9">`` names a pairing that does not exist in the unit."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                segment_xml(
                    'A <sc id="1" startRef="9"/> paired <ec id="2" startRef="1"/> span',
                    sid="s1",
                ),
                uid="u1",
            )
        ),
        trg_lang=None,
    )


def vendor_inline_xliff22() -> bytes:
    """Vendor markup inside ``<source>`` is refused (inline content is closed)."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                segment_xml(f'<v:x xmlns:v="{VENDOR_NS}">t</v:x>', sid="s1"),
                uid="u1",
            )
        ),
        trg_lang=None,
    )


def doctype_xliff22() -> bytes:
    """A DTD must be refused before expansion (XXE / entity-expansion control)."""
    payload = build_xliff22(
        file_xliff(unit_xml(segment_xml("&xxe;", sid="s1"))),
        trg_lang=None,
    )
    text = payload.decode()
    head, rest = text.split("?>", 1)
    return (
        head
        + '?>\n<!DOCTYPE xliff [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        + rest
    ).encode()


def malformed_xliff22() -> bytes:
    return b'<?xml version="1.0" encoding="utf-8"?><xliff version="2.2" srcLang="en"><file id="f1">'


def deep_groups_xliff22(depth: int = 40) -> bytes:
    body = unit_xml(segment_xml("Deep", sid="s1"))
    for level in reversed(range(depth)):
        body = f'<group id="g{level}">{body}</group>'
    return build_xliff22(file_xliff(body), trg_lang=None)


def many_units_xliff22(count: int = 3) -> bytes:
    return build_xliff22(
        file_xliff(
            "".join(
                unit_xml(segment_xml(f"Text {i}", sid=f"s{i}"), uid=f"u{i}")
                for i in range(1, count + 1)
            )
        ),
        trg_lang=None,
    )


def as_xliff22(payload: bytes, *, trg_lang: str | None = None) -> bytes:
    """Re-declare a 2.0-shaped synthetic fixture as XLIFF 2.2.

    Sound because 2.2 kept the core grammar (Part 2 §1.1: "All valid XLIFF 2.0 and 2.1 files
    are valid XLIFF 2.2 files"); only the core namespace and the declared version change.
    Used to exercise 2.2 refusals that the shared core engine raises (inline pairing,
    duplicate ids, structural vocabulary) without duplicating each 2.0 fixture.
    """
    text = payload.decode("utf-8").replace(XLIFF2_NS, XLIFF22_NS)
    text = text.replace('version="2.0"', f'version="{XLIFF22_VERSION}"')
    text = text.replace('version="2.1"', f'version="{XLIFF22_VERSION}"')
    if trg_lang is not None:
        text = text.replace(f'trgLang="{trg_lang}"', "")
    return text.encode("utf-8")


def dangling_start_ref_end_only_xliff22() -> bytes:
    """``<ec startRef="99"/>`` with no matching start marker (shared inline engine refusal)."""
    from tests.fixtures.xliff2_factory import dangling_start_ref_xliff2

    return as_xliff22(dangling_start_ref_xliff2())


def unsupported_language_override_xliff22() -> bytes:
    """``<target xml:lang>`` disagreeing with the root ``trgLang``."""
    return build_xliff22(
        file_xliff(
            unit_xml(
                segment_xml(
                    "Hello",
                    target="سلام",
                    sid="s1",
                    state="translated",
                    target_attrs=' xml:lang="ar-EG"',
                )
            )
        )
    )


__all__ = [
    "BOM",
    "CHANGE_TRACKING_NS",
    "ITSM_LEGACY_NS",
    "ITSM_NS",
    "ITS_NS",
    "MATCHES_NS",
    "METADATA_22_NS",
    "METADATA_NS",
    "PGS_NS",
    "VENDOR_NS",
    "XLIFF2_NS",
    "XLIFF21_VERSION",
    "XLIFF22_NS",
    "XLIFF22_VERSION",
    "as_xliff22",
    "basic_xliff22",
    "bom_xliff22",
    "build_xliff22",
    "change_tracking_xliff22",
    "dangling_start_ref_end_only_xliff22",
    "dangling_start_ref_xliff22",
    "deep_groups_xliff22",
    "doctype_xliff22",
    "duplicate_segment_id_xliff22",
    "duplicate_unit_id_xliff22",
    "esc",
    "file_xliff",
    "file_xml",
    "full_core_xliff22",
    "group_xml",
    "ignorable_xml",
    "invalid_src_lang_xliff22",
    "its_legacy_namespace_xliff22",
    "its_misplaced_xliff22",
    "its_ref_unresolved_xliff22",
    "its_version_invalid_xliff22",
    "its_xliff22",
    "malformed_xliff22",
    "many_units_xliff22",
    "metadata_20_module_xliff22",
    "metadata_22_namespace_xliff22",
    "minimal_xliff22",
    "missing_src_lang_xliff22",
    "missing_version_xliff22",
    "mixed_core_namespace_xliff22",
    "no_file_xliff22",
    "note_ref_absolute_full_path_xliff22",
    "note_ref_absolute_missing_unit_xliff22",
    "note_ref_bare_id_xliff22",
    "note_ref_combining_mark_id_xliff22",
    "note_ref_duplicate_file_prefix_xliff22",
    "note_ref_duplicate_terminal_xliff22",
    "note_ref_duplicate_unit_prefix_xliff22",
    "note_ref_group_selector_outside_group_xliff22",
    "note_ref_invalid_nmtoken_char_xliff22",
    "note_ref_malformed_selector_xliff22",
    "note_ref_missing_terminal_xliff22",
    "note_ref_module_prefix_xliff22",
    "note_ref_nested_group_outer_selector_xliff22",
    "note_ref_nmtoken_punctuation_id_xliff22",
    "note_ref_not_a_fragment_xliff22",
    "note_ref_out_of_order_group_before_file_xliff22",
    "note_ref_out_of_order_unit_before_file_xliff22",
    "note_ref_out_of_unit_xliff22",
    "note_ref_relative_inherits_all_xliff22",
    "note_ref_relative_inherits_file_xliff22",
    "note_ref_relative_inherits_unit_xliff22",
    "note_ref_source_inline_xliff22",
    "note_ref_terminal_not_last_xliff22",
    "note_ref_to_note_xliff22",
    "note_ref_to_target_inline_xliff22",
    "note_ref_unregistered_prefix_xliff22",
    "note_ref_unresolved_xliff22",
    "note_ref_without_unit_xliff22",
    "note_ref_wrong_file_xliff22",
    "note_ref_wrong_group_xliff22",
    "note_ref_wrong_unit_xliff22",
    "note_ref_xliff22",
    "notes_xml",
    "padded_src_lang_xliff22",
    "padded_version_xliff22",
    "pgs_attribute_wrong_element_xliff22",
    "pgs_bad_numeric_xliff22",
    "pgs_case_without_switch_xliff22",
    "pgs_combined_xliff22",
    "pgs_empty_switch_xliff22",
    "pgs_gender_xliff22",
    "pgs_icu_equals_spelling_xliff22",
    "pgs_many_variants_xliff22",
    "pgs_missing_colon_xliff22",
    "pgs_module_element_xliff22",
    "pgs_nested_in_group_xliff22",
    "pgs_ordinal_xliff22",
    "pgs_plural_xliff22",
    "pgs_select_xliff22",
    "pgs_unit",
    "pgs_unknown_keyword_xliff22",
    "prefixed_xliff22",
    "protected_content_xliff22",
    "root_metadata_before_notes_xliff22",
    "root_metadata_duplicate_xliff22",
    "root_notes_after_file_xliff22",
    "root_notes_duplicate_xliff22",
    "root_unknown_child_xliff22",
    "segment_xml",
    "source_xml_lang_mismatch_xliff22",
    "targets_without_trg_lang_xliff22",
    "unit_xml",
    "unsupported_language_override_xliff22",
    "vendor_extension_xliff22",
    "vendor_inline_xliff22",
    "weird_namespace_xliff22",
    "wrong_namespace_xliff22",
    "wrong_version_xliff22",
    "xliff20_document",
    "xliff21_document",
    "xliff21_namespace_xliff22_version",
]
