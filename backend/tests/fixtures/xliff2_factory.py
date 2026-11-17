"""Deterministic synthetic OASIS XLIFF 2.0 fixture builder.

Every fixture is generated in memory and is entirely synthetic (no customer, project or
vendor data). The shapes mirror the OASIS XLIFF 2.0 (2014) core specification:

* root ``<xliff xmlns="urn:oasis:names:tc:xliff:document:2.0" version="2.0" srcLang trgLang>``;
* ``<file>`` → ``<skeleton>``/``<notes>``/``<group>``*/``<unit>``;
* ``<unit>`` → ``<notes>``/``<originalData>``/``<segment>``/``<ignorable>``;
* segment ``state``/``subState`` on ``<segment>`` (not on ``<target>``);
* the 2.0 inline vocabulary only: ``cp``, ``ph``, ``pc``, ``sc``/``ec``, ``mrk``, ``sm``/``em``;
* optional module namespaces (``metadata``…) and unknown vendor namespaces;
* RTL targets for ``ps-AF``/``fa-AF``/``ar``.

Adversarial variants (wrong namespace/version, duplicate/missing ids, dangling/crossing
references, unrepresentable inline content, DTD/XXE, malformed XML, structural violations)
back the security suite: every one of them must produce a typed domain error.
"""

from __future__ import annotations

XLIFF2_NS = "urn:oasis:names:tc:xliff:document:2.0"
XLIFF12_NS = "urn:oasis:names:tc:xliff:document:1.2"
METADATA_NS = "urn:oasis:names:tc:xliff:metadata:2.0"
VENDOR_NS = "https://example.test/vendor/xliff2/1.0"

BOM = b"\xef\xbb\xbf"


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_xliff2(
    body: str,
    *,
    ns: str = XLIFF2_NS,
    version: str = "2.0",
    src_lang: str | None = "en-US",
    trg_lang: str | None = "fa-AF",
    prefix: str = "",
    extra_ns: str = "",
    root_attrs: str = "",
) -> bytes:
    """Assemble a complete XLIFF 2.0 document around ``body`` (the ``<file>`` markup)."""
    src = f' srcLang="{src_lang}"' if src_lang is not None else ""
    trg = f' trgLang="{trg_lang}"' if trg_lang else ""
    tag = f"{prefix}:xliff" if prefix else "xliff"
    xmlns = f' xmlns:{prefix}="{ns}"' if prefix else f' xmlns="{ns}"'
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<{tag}{xmlns}{extra_ns} version="{version}"'
        f"{src}{trg}{root_attrs}>{body}</{tag}>"
    ).encode()


def file_xml(
    body: str,
    *,
    fid: str = "f1",
    original: str = "report.docx",
    attrs: str = "",
    notes: str = "",
    skeleton: str = "",
) -> str:
    return (
        f'<file id="{fid}" original="{original}"{attrs}>{skeleton}{notes}{body}</file>'
    )


def unit_xml(
    body: str,
    *,
    uid: str = "u1",
    attrs: str = "",
    notes: str = "",
    original_data: str = "",
) -> str:
    return f'<unit id="{uid}"{attrs}>{notes}{original_data}{body}</unit>'


def segment_xml(
    source: str,
    *,
    target: str | None = None,
    sid: str | None = "s1",
    state: str | None = None,
    substate: str | None = None,
    attrs: str = "",
    target_attrs: str = "",
) -> str:
    id_attr = f' id="{sid}"' if sid else ""
    state_attr = f' state="{state}"' if state else ""
    substate_attr = f' subState="{substate}"' if substate else ""
    target_xml = (
        f"<target{target_attrs}>{target if target is not None else ''}</target>"
        if (target is not None or target_attrs)
        else ""
    )
    return (
        f"<segment{id_attr}{state_attr}{substate_attr}{attrs}>"
        f"<source>{source}</source>{target_xml}</segment>"
    )


def ignorable_xml(
    source: str, *, iid: str = "i1", target: str | None = None, target_attrs: str = ""
) -> str:
    target_xml = (
        f"<target{target_attrs}>{target if target is not None else ''}</target>"
        if (target is not None or target_attrs)
        else ""
    )
    return f'<ignorable id="{iid}"><source>{source}</source>{target_xml}</ignorable>'


# ── valid documents ─────────────────────────────────────────────────────────


def minimal_xliff2() -> bytes:
    """Smallest valid document: one file, one unit, one id-less segment, no target."""
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml("Procurement framework agreement signed in 2026.", sid=None)
            )
        )
    )


def basic_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml("Framework agreement signed in 2026.", sid="s1")
                + segment_xml("Second sentence of the same unit.", sid="s2"),
                notes='<notes><note id="n1" category="context">Title</note></notes>',
            )
            + '<group id="g1" name="Chapter one">'
            + unit_xml(segment_xml("Grouped unit text.", sid="s3"), uid="u2")
            + "</group>"
        )
    )


def multifile_nested_groups_xliff2() -> bytes:
    second = file_xml(
        '<group id="g1" name="Part A">'
        '<group id="g2" name="Part A.1">'
        + unit_xml(
            segment_xml("Nested group first segment.", sid="s1")
            + ignorable_xml(" ", iid="i1")
            + segment_xml("Nested group second segment.", sid="s2"),
            uid="u1",
        )
        + "</group></group>",
        fid="f2",
        original="annex.md",
    )
    return build_xliff2(
        file_xml(
            unit_xml(segment_xml("First file unit.", sid="s1"), uid="u1")
            + unit_xml(segment_xml("First file second unit.", sid="u1"), uid="u2")
        )
        + second
    )


def inline_codes_xliff2() -> bytes:
    """Every core inline form in a source, mirrored (with reused ids) in a translation."""
    source = (
        'Text <pc id="1" dataRefStart="d1" dataRefEnd="d2" dispStart="[" dispEnd="]">pc</pc> '
        '<ph id="2" dataRef="d1" disp="[tag]"/> '
        '<sc id="3" dataRef="d2"/>sc content<ec startRef="3" id="4"/> '
        '<mrk id="5" type="term" ref="#t-1" value="term">marked</mrk> '
        '<sm id="6" type="comment" value="note"/>sm content<em startRef="6"/> '
        '<cp hex="200F"/>end'
    )
    target = (
        'متن <pc id="1">رایانه</pc> '
        '<ph id="2"/> '
        '<sc id="3"/>محتوای sc<ec startRef="3" id="4"/> '
        '<mrk id="5">نشان‌گذاری</mrk> '
        '<sm id="6"/>محتوای sm<em startRef="6"/> '
        '<cp hex="200F"/>پایان'
    )
    return build_xliff2(
        file_xml(
            unit_xml(
                '<originalData><data id="d1">&lt;b&gt;</data>'
                '<data id="d2">&lt;/b&gt;</data></originalData>'
                + segment_xml(source, target=target, sid="s1", state="translated"),
                uid="u1",
            )
        )
    )


def protected_content_xliff2() -> bytes:
    body = file_xml(
        '<group id="g1" translate="no">'
        + unit_xml(segment_xml("Protected by the group.", sid="s1"), uid="u-locked")
        + "</group>"
        + unit_xml(
            segment_xml(
                'Read <mrk id="m1" translate="no">© ACME 2026</mrk> before use.',
                sid="s1",
            ),
            uid="u-mrk",
        )
        + unit_xml(
            segment_xml("Translatable unit.", sid="s1"),
            uid="u-open",
        ),
        attrs=' translate="yes"',
    )
    return build_xliff2(body)


def target_order_xliff2() -> bytes:
    """Non-monotonic ``<target order>`` across segments **and** an ignorable.

    One unit with six containers (five ``<segment>`` + one ``<ignorable>``, so N = 6 in the
    §4.8.2 sense) whose target composition order is the permutation ``5, 1, 3, 2, 6, 4`` —
    the first three values are the non-monotonic ``5, 1, 3`` case. Every target also carries
    ``xml:lang``/``xml:space`` and one carries a vendor-namespaced attribute, so target
    attribute preservation can be asserted alongside ``order``.
    """
    body = file_xml(
        unit_xml(
            segment_xml(
                "Segment one.",
                target="قطعه یک.",
                sid="s1",
                state="translated",
                target_attrs=' order="5" xml:lang="fa-AF" xml:space="preserve"',
            )
            + segment_xml(
                "Segment two.",
                target="قطعه دو.",
                sid="s2",
                state="translated",
                target_attrs=' order="1" acme:origin="mt"',
            )
            + segment_xml(
                "Segment three.",
                target="قطعه سه.",
                sid="s3",
                state="translated",
                target_attrs=' order="3"',
            )
            + ignorable_xml(" ", iid="i1", target=" ", target_attrs=' order="2"')
            + segment_xml(
                "Segment four.",
                target="قطعه چهار.",
                sid="s4",
                state="translated",
                target_attrs=' order="6"',
            )
            + segment_xml(
                "Segment five.",
                target="قطعه پنج.",
                sid="s5",
                state="reviewed",
                target_attrs=' order="4" xml:space="preserve"',
            ),
            uid="u-order",
        )
    )
    return build_xliff2(body, extra_ns=f' xmlns:acme="{VENDOR_NS}"')


def target_order_implicit_xliff2() -> bytes:
    """Valid mixed form: the first target relies on its implicit order, the second moves.

    Container #1 carries no ``order`` (implicit value 1), container #2 declares ``order="3"``
    and container #3 has no target at all — unique resolved values within 1..3, so the
    document is valid even though the sequence is not a complete permutation.
    """
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml("First.", target="اول.", sid="s1", state="translated")
                + segment_xml(
                    "Second.",
                    target="دوم.",
                    sid="s2",
                    state="translated",
                    target_attrs=' order="3"',
                )
                + segment_xml("Third.", sid="s3"),
                uid="u-mixed",
            )
        )
    )


def duplicate_target_order_xliff2(order: str = "2") -> bytes:
    """Two targets declare the same explicit ``order`` (violates §4.3.1.24 uniqueness)."""
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml(
                    "First.",
                    target="اول.",
                    sid="s1",
                    state="translated",
                    target_attrs=f' order="{order}"',
                )
                + segment_xml(
                    "Second.",
                    target="دوم.",
                    sid="s2",
                    state="translated",
                    target_attrs=f' order="{order}"',
                ),
                uid="u-dup-order",
            )
        )
    )


def target_order_conflicts_implicit_xliff2() -> bytes:
    """An explicit ``order`` collides with another target's *implicit* sibling position."""
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml("First.", target="اول.", sid="s1", state="translated")
                + segment_xml(
                    "Second.",
                    target="دوم.",
                    sid="s2",
                    state="translated",
                    target_attrs=' order="1"',
                ),
                uid="u-implicit-conflict",
            )
        )
    )


def target_order_out_of_range_xliff2(order: str = "9") -> bytes:
    """``order`` above N (the unit has two containers, so only 1..2 are valid)."""
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml(
                    "First.",
                    target="اول.",
                    sid="s1",
                    state="translated",
                    target_attrs=f' order="{order}"',
                )
                + segment_xml("Second.", sid="s2"),
                uid="u-range",
            )
        )
    )


def target_order_invalid_value_xliff2(value: str = "0") -> bytes:
    """``order`` is not a positive integer (§4.3.1.24 "Value description")."""
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml(
                    "First.",
                    target="اول.",
                    sid="s1",
                    state="translated",
                    target_attrs=f' order="{value}"',
                ),
                uid="u-bad-order",
            )
        )
    )


def metadata_and_modules_xliff2() -> bytes:
    file_notes = '<notes><note id="n1" category="file">File level note</note></notes>'
    # Module elements live in the module namespace (never the core namespace).
    metadata_module = (
        f'<md:metadata xmlns:md="{METADATA_NS}">'
        '<md:meta type="project">synthetic</md:meta></md:metadata>'
    )
    vendor_module = (
        f'<v:ext xmlns:v="{VENDOR_NS}" v:flag="1"><v:payload>opaque</v:payload></v:ext>'
    )
    body = file_xml(
        metadata_module
        + unit_xml(
            vendor_module
            + '<originalData><data id="d1">&lt;i&gt;</data></originalData>'
            + segment_xml(
                'Metadata unit <ph id="1" dataRef="d1"/> text.',
                target='Metadane <ph id="1"/> tekst.',
                sid="s1",
                state="final",
            ),
            uid="u1",
            notes='<notes><note id="n2">Unit note</note></notes>',
        ),
        notes=file_notes,
        skeleton='<skeleton href="original/report.docx"/>',
    )
    return build_xliff2(body)


def state_variants_xliff2() -> bytes:
    """One unit per state so the carry-over policy can be asserted per state."""
    units = [
        unit_xml(
            segment_xml(
                "Translated state text.",
                target="متن ترجمه‌شده.",
                sid="s1",
                state="translated",
            ),
            uid="u-translated",
        ),
        unit_xml(
            segment_xml(
                "Reviewed state text.",
                target="متن بازبینی‌شده.",
                sid="s1",
                state="reviewed",
            ),
            uid="u-reviewed",
        ),
        unit_xml(
            segment_xml(
                "Final state text.", target="متن نهایی.", sid="s1", state="final"
            ),
            uid="u-final",
        ),
        unit_xml(
            segment_xml(
                "Initial state text.", target="متن اولیه.", sid="s1", state="initial"
            ),
            uid="u-initial",
        ),
        unit_xml(
            segment_xml(
                "Draft substate text.",
                target="متن پیش‌نویس.",
                sid="s1",
                state="translated",
                substate="x-draft:work-in-progress",
            ),
            uid="u-draft",
        ),
        unit_xml(
            segment_xml(
                "Rejected substate text.",
                target="متن رد‌شده.",
                sid="s1",
                state="final",
                substate="vendor:rejected",
            ),
            uid="u-rejected",
        ),
        unit_xml(
            segment_xml("Approved state without a target.", sid="s1", state="final"),
            uid="u-ghost",
        ),
        unit_xml(segment_xml("Plain untranslated text.", sid="s1"), uid="u-plain"),
    ]
    return build_xliff2(file_xml("".join(units)))


def rtl_targets_xliff2() -> bytes:
    body = file_xml(
        unit_xml(
            segment_xml(
                "The agreement enters into force today.",
                target="موافقتنامه از امروز نافذ می‌گردد.",
                sid="s1",
                state="translated",
            ),
            uid="u-ps",
        )
        + unit_xml(
            segment_xml(
                "Payment is due within 30 days.",
                target="پرداخت باید ظرف ۳۰ روز انجام شود.",
                sid="s1",
                state="translated",
            ),
            uid="u-fa",
        )
        + unit_xml(
            segment_xml(
                "The contractor shall report monthly.",
                target="يجب على المقاول تقديم تقرير شهري.",
                sid="s1",
                state="reviewed",
            ),
            uid="u-ar",
        )
    )
    return build_xliff2(body, trg_lang="ps-AF")


def target_language_mismatch_xliff2() -> bytes:
    body = file_xml(
        unit_xml(
            segment_xml(
                "Mismatched target language.",
                target="Falscher Zielsprachentext.",
                sid="s1",
                state="translated",
            )
        )
    )
    return build_xliff2(body, trg_lang="de-DE")


def structurally_invalid_target_xliff2() -> bytes:
    """Target reuses an id the source does not declare; must never be imported."""
    source = 'Bold <pc id="1">text</pc> here.'
    target = 'درشت <pc id="99">متن</pc> اینجا.'
    return build_xliff2(
        file_xml(
            unit_xml(segment_xml(source, target=target, sid="s1", state="translated"))
        )
    )


def placeholder_mismatch_target_xliff2() -> bytes:
    """Target omits the source's standalone code entirely."""
    source = 'Tag <ph id="1"/> text.'
    target = "متن بدون کد."
    return build_xliff2(
        file_xml(
            unit_xml(segment_xml(source, target=target, sid="s1", state="translated"))
        )
    )


def bom_xliff2() -> bytes:
    return BOM + minimal_xliff2()


def prefixed_xliff2() -> bytes:
    body = (
        f'<x:file xmlns:x="{XLIFF2_NS}" id="f1" original="prefixed.docx">'
        '<x:unit id="u1"><x:segment id="s1"><x:source>Prefixed namespace text.</x:source>'
        "</x:segment></x:unit></x:file>"
    )
    return build_xliff2(body, prefix="x")


# ── adversarial documents (every one must be a typed domain error) ───────────


def wrong_namespace_xliff2() -> bytes:
    """2.0-shaped content declared in the XLIFF 1.2 namespace."""
    return build_xliff2(
        file_xml(unit_xml(segment_xml("Wrong namespace text.", sid="s1"))),
        ns=XLIFF12_NS,
    )


def wrong_version_xliff2() -> bytes:
    """A 2.1 document reaching the 2.0 fixture module (dispatch/refusal tests)."""
    return build_xliff2(
        file_xml(unit_xml(segment_xml("Wrong version text.", sid="s1"))), version="2.1"
    )


def unsupported_version_22_xliff2() -> bytes:
    """``version="2.2"`` in the 2.0 core namespace: out of scope for both 2.x profiles."""
    return build_xliff2(
        file_xml(unit_xml(segment_xml("Version 2.2 text.", sid="s1"))), version="2.2"
    )


def missing_src_lang_xliff2() -> bytes:
    return build_xliff2(
        file_xml(unit_xml(segment_xml("No source language.", sid="s1"))), src_lang=None
    )


def doctype_xliff2() -> bytes:
    payload = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<!DOCTYPE xliff [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        f'<xliff xmlns="{XLIFF2_NS}" version="2.0" srcLang="en-US" trgLang="fa-AF">'
        f'<file id="f1" original="xxe.docx"><unit id="u1"><segment id="s1">'
        f"<source>&xxe;</source></segment></unit></file></xliff>"
    )
    return payload.encode("utf-8")


def malformed_xliff2() -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<xliff xmlns="{XLIFF2_NS}" version="2.0" srcLang="en-US">'
        '<file id="f1"><unit id="u1"><segment id="s1"><source>unclosed'
    ).encode()


def duplicate_file_id_xliff2() -> bytes:
    return build_xliff2(
        file_xml(unit_xml(segment_xml("First file.", sid="s1")), fid="f1")
        + file_xml(unit_xml(segment_xml("Second file.", sid="s1")), fid="f1")
    )


def duplicate_unit_id_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(segment_xml("First unit.", sid="s1"), uid="u1")
            + unit_xml(segment_xml("Second unit.", sid="s1"), uid="u1")
        )
    )


def duplicate_segment_id_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml("First segment.", sid="s1")
                + segment_xml("Second segment.", sid="s1")
            )
        )
    )


def duplicate_inline_id_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml(
                    'Two codes <ph id="1"/> and <ph id="1"/> with the same id.',
                    sid="s1",
                )
            )
        )
    )


def missing_unit_id_xliff2() -> bytes:
    return build_xliff2(
        file_xml('<unit><segment id="s1"><source>No unit id.</source></segment></unit>')
    )


def missing_file_id_xliff2() -> bytes:
    return build_xliff2(
        '<file original="no-id.docx"><unit id="u1"><segment id="s1">'
        "<source>No file id.</source></segment></unit></file>"
    )


def missing_placeholder_id_xliff2() -> bytes:
    return build_xliff2(
        file_xml(unit_xml(segment_xml("Missing id <ph/> here.", sid="s1")))
    )


def dangling_start_ref_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml('End marker <ec startRef="99"/> without a start.', sid="s1")
            )
        )
    )


def crossing_inline_xliff2() -> bytes:
    """Two ``sc``/``ec`` pairs that cross instead of nesting."""
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml(
                    '<sc id="1"/>outer <sc id="2"/>inner<ec startRef="1"/>crossing<ec startRef="2"/>',
                    sid="s1",
                )
            )
        )
    )


def unclosed_inline_xliff2() -> bytes:
    return build_xliff2(
        file_xml(unit_xml(segment_xml('<sc id="1"/>never closed', sid="s1")))
    )


def invalid_data_ref_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                '<originalData><data id="d1">&lt;b&gt;</data></originalData>'
                + segment_xml('Dangling reference <ph id="1" dataRef="d9"/>.', sid="s1")
            )
        )
    )


def vendor_inline_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml(
                    f'Vendor markup <v:tag xmlns:v="{VENDOR_NS}">x</v:tag> in text.',
                    sid="s1",
                )
            )
        )
    )


def unknown_inline_element_xliff2() -> bytes:
    """XLIFF 1.2 inline vocabulary in a 2.0 document must be rejected."""
    return build_xliff2(
        file_xml(unit_xml(segment_xml('One point two <g id="1">code</g>.', sid="s1")))
    )


def placeholder_with_content_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(segment_xml('Placeholder <ph id="1">content</ph>.', sid="s1"))
        )
    )


def unsupported_core_element_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(segment_xml("Normal text.", sid="s1"))
            + unit_xml(
                '<trans-unit id="x"><source>Legacy</source></trans-unit>', uid="u2"
            )
        )
    )


def unit_without_segment_xliff2() -> bytes:
    return build_xliff2(file_xml(unit_xml(ignorable_xml(" ", iid="i1"), uid="u1")))


def target_before_source_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                '<segment id="s1"><target>پیش</target><source>After target.</source></segment>'
            )
        )
    )


def two_targets_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                '<segment id="s1"><source>Two targets.</source>'
                "<target>یک</target><target>دو</target></segment>"
            )
        )
    )


def invalid_state_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml("Bad state.", target="بد", sid="s1", state="approved-ish")
            )
        )
    )


def substate_without_state_xliff2() -> bytes:
    return build_xliff2(
        file_xml(
            unit_xml(
                segment_xml(
                    "Substate only.",
                    target="زیرحالت",
                    sid="s1",
                    substate="x-draft:work",
                )
            )
        )
    )


def deep_groups_xliff2(depth: int = 40) -> bytes:
    opening = "".join(f'<group id="g{i}">' for i in range(depth))
    closing = "</group>" * depth
    return build_xliff2(
        file_xml(
            opening + unit_xml(segment_xml("Deeply nested text.", sid="s1")) + closing
        )
    )


def many_units_xliff2(count: int = 3) -> bytes:
    units = "".join(
        unit_xml(segment_xml(f"Unit number {index}.", sid="s1"), uid=f"u{index}")
        for index in range(count)
    )
    return build_xliff2(file_xml(units))
