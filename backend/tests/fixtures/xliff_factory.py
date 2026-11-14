"""Deterministic synthetic OASIS XLIFF 1.2 fixture builder.

Generates strictly synthetic bilingual interchange documents in memory (zero
customer data) covering: plain and inline-markup units, multi-file packages,
pre-translated targets (matching and mismatched target-language), protected
(`translate="no"`) content, metadata (notes/alt-trans), RTL Dari/Pashto/Arabic,
and adversarial/malformed variants for security tests.
"""

from __future__ import annotations

XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"

_XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _unit_xml(unit: dict, p: str = "") -> str:
    open_tag = f"<{p}trans-unit" if p else "<trans-unit"
    close_tag = f"</{p}trans-unit>" if p else "</trans-unit>"
    parts: list[str] = [f'{open_tag} id="{unit["id"]}"' if unit.get("id") else open_tag]
    if unit.get("translate"):
        parts[0] += f' translate="{unit["translate"]}"'
    if unit.get("resname"):
        parts[0] += f' resname="{esc(unit["resname"])}"'
    parts[0] += ">"
    src_t = f"<{p}source>" if p else "<source>"
    src_c = f"</{p}source>" if p else "</source>"
    parts.append(f"{src_t}{unit['source']}{src_c}")
    if unit.get("target") is not None:
        attrs = ""
        if unit.get("state"):
            attrs += f' state="{unit["state"]}"'
        if unit.get("approved"):
            attrs += f' approved="{unit["approved"]}"'
        tgt_t = f"<{p}target{attrs}>" if p else f"<target{attrs}>"
        tgt_c = f"</{p}target>" if p else "</target>"
        parts.append(f"{tgt_t}{unit['target']}{tgt_c}")
    note_t = f"<{p}note>" if p else "<note>"
    note_c = f"</{p}note>" if p else "</note>"
    for note in unit.get("notes", []):
        parts.append(f"{note_t}{esc(note)}{note_c}")
    for extra in unit.get("extra", []):
        parts.append(extra)
    parts.append(close_tag)
    return "".join(parts)


def _file_xml(file_spec: dict, p: str = "") -> str:
    attrs = ['datatype="plaintext"']
    if file_spec.get("original"):
        attrs.append(f'original="{esc(file_spec["original"])}"')
    if file_spec.get("source_language"):
        attrs.append(f'source-language="{file_spec["source_language"]}"')
    if file_spec.get("target_language"):
        attrs.append(f'target-language="{file_spec["target_language"]}"')
    if file_spec.get("translate"):
        attrs.append(f'translate="{file_spec["translate"]}"')
    inner: list[str] = []
    group_t = f"<{p}group" if p else "<group"
    group_c = f"</{p}group>" if p else "</group>"
    for group in file_spec.get("groups", []):
        g_attrs = ""
        if group.get("translate"):
            g_attrs = f' translate="{group["translate"]}"'
        body = "".join(_unit_xml(u, p) for u in group["units"])
        inner.append(f"{group_t}{g_attrs}>{body}{group_c}")
    inner.extend(_unit_xml(u, p) for u in file_spec.get("units", []))
    inner.extend(file_spec.get("extra", []))
    body_t = f"<{p}body>" if p else "<body>"
    body_c = f"</{p}body>" if p else "</body>"
    file_t = f"<{p}file {' '.join(attrs)}>" if p else f"<file {' '.join(attrs)}>"
    file_c = f"</{p}file>" if p else "</file>"
    return f"{file_t}{body_t}{''.join(inner)}{body_c}{file_c}"


def build_xliff(
    *,
    files: list[dict],
    version: str = "1.2",
    root_tag: str = "xliff",
    doctype: bool = False,
    xmlns: str | None = XLIFF_NS,
    encoding: str = "UTF-8",
    prefix: str = "",
) -> bytes:
    """Build an XLIFF document. `prefix="x"` emits an xmlns:x prefix variant."""
    if prefix:
        ns_attr = f' xmlns:{prefix}="{xmlns}"' if xmlns else ""
    else:
        ns_attr = f' xmlns="{xmlns}"' if xmlns else ""
    decl = _XML_DECL.replace("UTF-8", encoding)
    doctype_decl = (
        '<!DOCTYPE xliff PUBLIC "-//OASIS//DTD XLIFF 1.2//EN" "http://www.oasis-open.org/committees/xliff/documents/xliff-core-1.2.dtd">\n'
        if doctype
        else ""
    )
    pfx = f"{prefix}:" if prefix else ""
    body = "".join(_file_xml(f, pfx) for f in files)
    open_tag = f"{pfx}{root_tag}"
    xml = f"{decl}{doctype_decl}<{open_tag}{ns_attr} version=\"{version}\">{body}</{open_tag}>"
    return xml.encode("utf-8")


# ── Representative corpus ─────────────────────────────────────────────────────


def prefixed_xliff() -> bytes:
    """Valid XLIFF using an `x:` namespace prefix (correct URI) — must be accepted."""
    return build_xliff(
        files=[
            {
                "original": "prefixed.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [
                    {
                        "id": "p1",
                        "source": esc("Prefixed namespace variant parses correctly."),
                        "target": esc("نوع پیشونددار به‌درستی تجزیه می‌شود."),
                        "state": "translated",
                    },
                    {"id": "p2", "source": esc("Second prefixed unit.")},
                ],
            }
        ],
        prefix="x",
    )


def basic_xliff(
    *,
    target_language: str = "fa-AF",
    pretranslated: bool = False,
    original: str = "dossier.docx",
) -> bytes:
    """Single-file, plain-text units; optionally pre-translated into target_language."""
    units = [
        {"id": "u1", "source": esc("Procurement framework agreement signed in 2026.")},
        {"id": "u2", "source": esc("The supplier shall submit monthly reports.")},
        {"id": "u3", "source": esc("Payment terms are non-negotiable.")},
    ]
    if pretranslated:
        units[0]["target"] = esc("قرارداد چارچوب تدارکاتی در ۲۰۲۶ امضا شد.")
        units[0]["state"] = "translated"
        units[1]["target"] = esc("تأمین‌کننده باید گزارش‌های ماهانه ارائه دهد.")
        units[1]["state"] = "needs-translation"
    return build_xliff(
        files=[
            {
                "original": original,
                "source_language": "en-US",
                "target_language": target_language,
                "units": units,
            }
        ]
    )


def inline_markup_xliff() -> bytes:
    """Units exercising the supported inline code set + mrk unwrapping + notes."""
    units = [
        {
            "id": "m1",
            "source": (
                '<bpt id="1">&lt;b&gt;</bpt>bold phrase<ept id="1">&lt;/b&gt;</ept> and '
                '<ph id="2">{0}</ph> placeholder plus <x id="3"/> marker.'
            ),
            "target": (
                '<bpt id="1">&lt;b&gt;</bpt>عبارت بولد<ept id="1">&lt;/b&gt;</ept> با '
                '<ph id="2">{0}</ph> و <x id="3"/> نشانه.'
            ),
            "state": "translated",
            "notes": ["inline markup round-trip"],
        },
        {
            "id": "m2",
            "source": '<g id="4">grouped content</g> after grouping.',
            "target": '<g id="4">محتوای گروه‌بندی</g> پس از گروه.',
            "state": "translated",
        },
        {
            "id": "m3",
            "source": '<mrk mtype="seg">Segmented by an external tool</mrk> continues here.',
        },
        {
            "id": "m4",
            "source": "Plain unit carrying sibling metadata next to its source.",
            "extra": ["<alt-trans><target>alternative translation</target></alt-trans>"],
        },
    ]
    return build_xliff(
        files=[
            {
                "original": "inline.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": units,
            }
        ]
    )


def multifile_xliff() -> bytes:
    return build_xliff(
        files=[
            {
                "original": "chapter-one.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [{"id": "c1u1", "source": esc("Chapter one opens the dossier.")}],
            },
            {
                "original": "chapter-two.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [{"id": "c2u1", "source": esc("Chapter two closes the dossier.")}],
            },
        ]
    )


def protected_xliff() -> bytes:
    """File-level and unit-level translate='no' content must survive untouched."""
    return build_xliff(
        files=[
            {
                "original": "protected.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [
                    {"id": "p1", "source": esc("Visible translatable sentence.")},
                    {
                        "id": "p2",
                        "source": esc("Locked legal boilerplate clause."),
                        "translate": "no",
                    },
                ],
            },
            {
                "original": "whole-file-locked.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "translate": "no",
                "units": [{"id": "p3", "source": esc("Never extract me.")}],
            },
        ]
    )


def rtl_xliff() -> bytes:
    """Dari, Pashto and Arabic units (RTL) with matching pre-translated targets."""
    return build_xliff(
        files=[
            {
                "original": "rtl.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [
                    {
                        "id": "r1",
                        "source": esc("The Kabul procurement contract is ready."),
                        "target": esc("قرارداد تدارکات کابل آماده است."),
                        "state": "translated",
                    },
                    {
                        "id": "r2",
                        "source": esc("Review the Pashto terminology list today."),
                        "target": esc("نوم لیست ژباړې ناوې امروز وکتل شي."),
                        "state": "translated",
                    },
                    {
                        "id": "r3",
                        "source": esc("Arabic summary follows below."),
                        "target": esc("الملخص العربي يلي أدناه."),
                        "state": "translated",
                    },
                    {"id": "r4", "source": esc("Untranslated fourth sentence.")},
                ],
            }
        ]
    )


def mismatched_target_lang_xliff() -> bytes:
    """Targets exist but file target-language does not match the project (fr-FR)."""
    return basic_xliff(target_language="fr-FR", pretranslated=True, original="french.docx")


def rejected_structural_target_xliff() -> bytes:
    """Target drops a required inline tag -> structural rejection of carry-over."""
    return build_xliff(
        files=[
            {
                "original": "bad-target.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [
                    {
                        "id": "b1",
                        "source": 'Keep <bpt id="1">&lt;b&gt;</bpt>both<ept id="1">&lt;/b&gt;</ept> sides.',
                        "target": esc("فقط یک طرف"),  # missing the paired tag
                        "state": "translated",
                    }
                ],
            }
        ]
    )


def placeholder_mismatch_target_xliff() -> bytes:
    """Target alters a protected placeholder -> structurally rejected at import."""
    return build_xliff(
        files=[
            {
                "original": "ph-mismatch.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [
                    {
                        "id": "ph1",
                        "source": "Send the code to {var} today.",
                        "target": esc("کد را به {wrongVar} بفرستید."),
                        "state": "translated",
                    }
                ],
            }
        ]
    )


def numbers_mismatch_target_xliff() -> bytes:
    """Target changes a literal number -> imported, then flagged by ingest QA (warning)."""
    return build_xliff(
        files=[
            {
                "original": "numbers.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [
                    {
                        "id": "n1",
                        "source": esc("Transfer 100 coins to the vendor today."),
                        "target": esc("امروز 200 سکه به فروشنده منتقل شود."),
                        "state": "translated",
                    }
                ],
            }
        ]
    )


def metadata_warning_xliff() -> bytes:
    """alt-trans / unknown unit metadata produces an explicit capability warning."""
    return inline_markup_xliff()


# ── Adversarial / malformed variants ─────────────────────────────────────────


def doctype_xliff() -> bytes:
    return build_xliff(
        files=[
            {
                "original": "dossier.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [{"id": "u1", "source": esc("Procurement framework agreement signed in 2026.")}],
            }
        ],
        doctype=True,
    )


def version2_xliff() -> bytes:
    return build_xliff(
        files=[
            {
                "original": "dossier.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [{"id": "u1", "source": esc("Procurement framework agreement signed in 2026.")}],
            }
        ],
        version="2.0",
    )


def wrong_root_xliff() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b"<html><body>Not an XLIFF document</body></html>"
    )


def malformed_xliff() -> bytes:
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<xliff version="1.2"><file><body>'


def unknown_inline_xliff() -> bytes:
    return build_xliff(
        files=[
            {
                "original": "vendor.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [
                    {
                        "id": "v1",
                        "source": 'Vendor markup <slc lang="de">superior</slc> inside source.',
                    }
                ],
            }
        ]
    )


def unbalanced_inline_xliff() -> bytes:
    return build_xliff(
        files=[
            {
                "original": "unbalanced.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [
                    {
                        "id": "u1",
                        "source": '<bpt id="1">&lt;b&gt;</bpt>never closed by ept.',
                    }
                ],
            }
        ]
    )


def missing_source_xliff() -> bytes:
    return build_xliff(
        files=[
            {
                "original": "no-source.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "units": [{"id": "s1", "source": ""}],
            }
        ]
    ).replace(b"<source></source>", b"")


def deep_nesting_xliff(depth: int = 300) -> bytes:
    groups = "<group>" * depth + '<trans-unit id="d1"><source>deep</source></trans-unit>' + "</group>" * depth
    return build_xliff(
        files=[
            {
                "original": "deep.docx",
                "source_language": "en-US",
                "target_language": "fa-AF",
                "extra": [groups],
            }
        ]
    )
