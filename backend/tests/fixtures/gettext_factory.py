"""Synthetic GNU gettext PO/POT fixtures (no real catalog data).

Every fixture is generated here — none of it comes from a production translation
memory, TMU/ANP workspace, or any external catalog. They intentionally exercise:

- header metadata (language, charset, plural forms, translator),
- ``msgctxt`` disambiguation and duplicate-``msgid``-with-different-context,
- singular and plural entries (``msgid_plural`` + indexed ``msgstr[n]``),
- translator / extracted comments, ``#:`` references, ``#,`` flags, ``#|`` previous
  values and ``#~`` obsolete blocks,
- multiline literals, escapes and Unicode (Persian/Dari/Pashto + CJK),
- printf (``%s``, ``%d``, ``%1$s``, ``%.2f``, ``%(name)s``), ICU/MessageFormat,
- fuzzy and untranslated entries,
- CRLF and UTF-8 BOM variants,
- malformed / adversarial shapes used by the security suite.
"""

from __future__ import annotations

UTF8_BOM = b"\xef\xbb\xbf"

_PO_HEADER = """# Persian translation catalog
# Copyright (C) 2026 Veritas CAT
#
msgid ""
msgstr ""
"Project-Id-Version: vertias-demo 1.0\\n"
"Report-Msgid-Bugs-To: \\n"
"POT-Creation-Date: 2026-01-01 00:00+0000\\n"
"PO-Revision-Date: 2026-01-02 00:00+0000\\n"
"Last-Translator: Test Translator <t@example.com>\\n"
"Language-Team: Persian\\n"
"Language: fa\\n"
"MIME-Version: 1.0\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Content-Transfer-Encoding: 8bit\\n"
"Plural-Forms: nplurals=2; plural=(n > 1);\\n"

"""


def po_basic() -> bytes:
    """Full-featured `.po` catalog: contexts, plurals, comments, fuzzy, obsolete."""
    return (
        _PO_HEADER
        + """#: src/main.c:41 src/ui.c:88
#, c-format
msgid "Hello, %s! You have %d new messages."
msgstr "سلام، %s! شما %d پیام تازه دارید."

#: src/orders.c:12
msgctxt "menu"
msgid "Open"
msgstr "باز کردن"

#: src/menu.c:5
msgctxt "button"
msgid "Open"
msgstr "گشودن"

#: src/orders.c:31
msgid "Open"
msgstr "باز"

#. Translators: cart line item count
#: src/cart.c:77
#, c-format
msgid "%d item in cart"
msgid_plural "%d items in cart"
msgstr[0] "%d کالا در سبد"
msgstr[1] "%d کالا در سبدها"

#: src/report.c:9
#, fuzzy, python-format
msgid "Report: {count, plural, one {# file} other {# files}}"
msgstr "قدیمی: {count, plural, one {# file} other {# files}}"

#: src/format.c:18
#, c-format
msgid "Total: %1$s (%2$.2f) for %(user)s"
msgstr ""

#| msgid "Submit form"
#: src/form.c:44
msgid "Submit the form"
msgstr "ارسال فرم"

#~ msgid "Old removed string"
#~ msgstr "رشته حذف‌شده"
"""
    ).encode("utf-8")


def po_three_plural_forms() -> bytes:
    """Catalog declaring `nplurals=3` (plural slot count must follow the file)."""
    header = (
        'msgid ""\n'
        'msgstr ""\n'
        '"Project-Id-Version: vertias-demo 2.0\\n"\n'
        '"Language: fa\\n"\n'
        '"MIME-Version: 1.0\\n"\n'
        '"Content-Type: text/plain; charset=UTF-8\\n"\n'
        '"Content-Transfer-Encoding: 8bit\\n"\n'
        '"Plural-Forms: nplurals=3; plural=(n==0 ? 0 : n==1 ? 1 : 2);\\n"\n'
        "\n"
    )
    return (
        header
        + 'msgid "file"\nmsgid_plural "files"\n'
        + 'msgstr[0] "فایل"\nmsgstr[1] "دو فایل"\nmsgstr[2] "چند فایل"\n'
    ).encode("utf-8")


def po_language_mismatch() -> bytes:
    """Catalog whose header language does not match the project target locale."""
    return po_basic().replace(b'"Language: fa\\n"', b'"Language: de\\n"')


def po_without_header() -> bytes:
    return b'msgid "Only entry"\nmsgstr "\xd9\x81\xd9\x82\xd8\xb7"\n'


def po_multiline_and_unicode() -> bytes:
    return (
        _PO_HEADER
        + """#: src/long.c:7
msgid ""
"This is a long multiline "
"source string with\\ttab and\\nnewline escapes."
msgstr ""

#: src/cjk.c:1
msgid "保存してください"
msgstr ""

#: src/pashto.c:1
msgid "Save changes"
msgstr "بدلونونه خوندي کړئ"
"""
    ).encode("utf-8")


def pot_template() -> bytes:
    """`.pot` source template: no `Language:` header and empty msgstr slots."""
    return b"""# SOME DESCRIPTIVE TITLE.
# Copyright (C) YEAR THE PACKAGE'S COPYRIGHT HOLDER
#
msgid ""
msgstr ""
"Project-Id-Version: PACKAGE VERSION\\n"
"Report-Msgid-Bugs-To: \\n"
"POT-Creation-Date: 2026-01-01 00:00+0000\\n"
"PO-Revision-Date: YEAR-MO-DA HO:MI+ZONE\\n"
"Last-Translator: FULL NAME <EMAIL@ADDRESS>\\n"
"Language-Team: LANGUAGE <LL@li.org>\\n"
"MIME-Version: 1.0\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Content-Transfer-Encoding: 8bit\\n"

#: src/app.c:12
msgid "Welcome to Veritas CAT"
msgstr ""

#: src/app.c:20
#, c-format
msgid "%d documents processed"
msgid_plural "%d document processed"
msgstr[0] ""
msgstr[1] ""
"""


def pot_template_with_language() -> bytes:
    """A `.pot` that already declares a language (must not be rewritten on export)."""
    return pot_template().replace(
        b'"Language-Team: LANGUAGE <LL@li.org>\\n"\n',
        b'"Language-Team: LANGUAGE <LL@li.org>\\n"\n"Language: fa\\n"\n',
    )


def po_crlf() -> bytes:
    return po_basic().replace(b"\n", b"\r\n")


def po_with_bom() -> bytes:
    return UTF8_BOM + po_basic()


def po_duplicate_identity() -> bytes:
    return (
        _PO_HEADER
        + 'msgid "Duplicate"\nmsgstr "یک"\n\nmsgid "Duplicate"\nmsgstr "دو"\n'
    ).encode("utf-8")


def po_duplicate_identity_different_context() -> bytes:
    return (
        _PO_HEADER
        + 'msgctxt "a"\nmsgid "Duplicate"\nmsgstr "یک"\n\n'
        + 'msgctxt "b"\nmsgid "Duplicate"\nmsgstr "دو"\n'
    ).encode("utf-8")


def po_invalid_plural_index_gap() -> bytes:
    return (
        _PO_HEADER
        + 'msgid "file"\nmsgid_plural "files"\nmsgstr[0] "فایل"\nmsgstr[2] "فایل‌ها"\n'
    ).encode("utf-8")


def po_indexed_only_without_plural() -> bytes:
    return (_PO_HEADER + 'msgid "file"\nmsgstr[0] "فایل"\n').encode("utf-8")


def po_missing_msgstr() -> bytes:
    return (_PO_HEADER + 'msgid "No translation field"\n').encode("utf-8")


def po_bare_msgid() -> bytes:
    return (_PO_HEADER + "msgid\n").encode("utf-8")


def po_bad_escape() -> bytes:
    return (_PO_HEADER + 'msgid "Bad \\q escape"\nmsgstr ""\n').encode("utf-8")


def po_garbage_line() -> bytes:
    return (_PO_HEADER + 'msgid "ok"\nmsgstr "ok"\nthis is not po syntax\n').encode(
        "utf-8"
    )


def po_orphan_string() -> bytes:
    return (_PO_HEADER + '"orphan continuation line"\n').encode("utf-8")


def po_oversized_placeholder_translation() -> bytes:
    """Target drops the `%s` printf token (must never be imported or exported)."""
    return (_PO_HEADER + 'msgid "Hello, %s!"\nmsgstr "سلام!"\n').encode("utf-8")


def po_many_entries(count: int) -> bytes:
    body = "".join(f'msgid "Entry {i}"\nmsgstr "ورودی {i}"\n\n' for i in range(count))
    return (_PO_HEADER + body).encode("utf-8")


def po_icu_and_inline_html() -> bytes:
    return (
        _PO_HEADER
        + 'msgid "Read <b>more</b> in <a href=\\"https://example.test\\">docs</a>"\n'
        + 'msgstr ""\n\n'
        + 'msgid "You have {count, plural, one {# message} other {# messages}}"\n'
        + 'msgstr ""\n'
    ).encode("utf-8")


def _plural_catalog(
    nplurals: int, slots: int, *, values: list[str] | None = None
) -> bytes:
    """Catalog declaring `nplurals=N` with one plural entry carrying `slots` msgstr[n]."""
    values = values or [f"form-{i}" for i in range(slots)]
    header = (
        'msgid ""\n'
        'msgstr ""\n'
        '"Language: fa\\n"\n'
        '"MIME-Version: 1.0\\n"\n'
        '"Content-Type: text/plain; charset=UTF-8\\n"\n'
        '"Content-Transfer-Encoding: 8bit\\n"\n'
        f'"Plural-Forms: nplurals={nplurals}; plural=(n != 1);\\n"\n'
        "\n"
    )
    slots_text = "".join(
        f'msgstr[{i}] "{_escape(values[i])}"\n' for i in range(len(values))
    )
    return (
        header + 'msgctxt "cart"\nmsgid "item"\nmsgid_plural "items"\n' + slots_text
    ).encode("utf-8")


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def po_plural_two_forms() -> bytes:
    """`nplurals=2` catalog with both declared slots filled."""
    return _plural_catalog(2, 2, values=["یک کالا", "چند کالا"])


def po_plural_three_forms() -> bytes:
    """`nplurals=3` catalog with all three declared slots filled."""
    return _plural_catalog(3, 3, values=["صفر کالا", "یک کالا", "چند کالا"])


def po_plural_six_forms() -> bytes:
    """`nplurals=6` catalog (Arabic-style plural rule) with six declared slots."""
    return _plural_catalog(
        6,
        6,
        values=["صفر", "واحد", "اثنان", "قلیل", "کثیر", "جمع"],
    )


def po_plural_explicitly_empty_slots() -> bytes:
    """All three declared slots present but explicitly empty (legal, not missing)."""
    return _plural_catalog(3, 3, values=["", "", ""])


def po_plural_missing_middle_slot() -> bytes:
    """Declares `nplurals=3` but omits `msgstr[1]` (must be rejected)."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=3; plural=(n != 1);\\n"\n\n'
    )
    return (
        header
        + 'msgid "item"\nmsgid_plural "items"\n'
        + 'msgstr[0] "یک"\nmsgstr[2] "چند"\n'
    ).encode("utf-8")


def po_plural_missing_final_slot() -> bytes:
    """Declares `nplurals=3` but stops at `msgstr[1]` (must be rejected)."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=3; plural=(n != 1);\\n"\n\n'
    )
    return (
        header
        + 'msgid "item"\nmsgid_plural "items"\n'
        + 'msgstr[0] "یک"\nmsgstr[1] "دو"\n'
    ).encode("utf-8")


def po_plural_out_of_range_slot() -> bytes:
    """Declares `nplurals=2` but indexes `msgstr[3]` (must be rejected)."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
    )
    return (
        header
        + 'msgid "item"\nmsgid_plural "items"\n'
        + 'msgstr[0] "یک"\nmsgstr[1] "دو"\nmsgstr[2] "سه"\nmsgstr[3] "چهار"\n'
    ).encode("utf-8")


def po_plural_duplicate_index() -> bytes:
    """Two `msgstr[1]` fields in one entry (must be rejected, never merged)."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
    )
    return (
        header
        + 'msgid "item"\nmsgid_plural "items"\n'
        + 'msgstr[0] "یک"\nmsgstr[1] "دو"\nmsgstr[1] "دوباره"\n'
    ).encode("utf-8")


def po_plural_malformed_index() -> bytes:
    """`msgstr[ 1 ]` — whitespace inside the index is not valid gettext and must fail."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
    )
    return (
        header
        + 'msgid "item"\nmsgid_plural "items"\n'
        + 'msgstr[0] "یک"\nmsgstr[ 1 ] "دو"\n'
    ).encode("utf-8")


def po_plural_forms_count_exceeded() -> bytes:
    """A header claiming an absurd number of plural forms (64) must be rejected."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=64; plural=(n != 1);\\n"\n\n'
    )
    return (header + 'msgid "item"\nmsgid_plural "items"\nmsgstr[0] "یک"\n').encode()


def po_plural_undeclared_count() -> bytes:
    """A plural entry in a catalog whose header carries no numeric `nplurals`."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=INTEGER; plural=EXPRESSION;\\n"\n\n'
    )
    return (
        header
        + 'msgid "item"\nmsgid_plural "items"\n'
        + 'msgstr[0] "یک"\nmsgstr[1] "چند"\n'
    ).encode()


def po_plural_zero_forms() -> bytes:
    """Header declaring `nplurals=0` — an invalid declaration, not an absent one."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=0; plural=(n != 1);\\n"\n\n'
    )
    return (header + 'msgid "item"\nmsgid_plural "items"\nmsgstr[0] "یک"\n').encode()


def po_plural_negative_forms() -> bytes:
    """Header declaring a negative plural count — same invalid-declaration class."""
    header = (
        'msgid ""\nmsgstr ""\n"Language: fa\\n"\n'
        '"Plural-Forms: nplurals=-1; plural=(n != 1);\\n"\n\n'
    )
    return (header + 'msgid "item"\nmsgid_plural "items"\nmsgstr[0] "یک"\n').encode()
