"""Synthetic Android ``res/values`` resource fixtures (no real product resources).

Covers the constructs the Android localization workflow must handle:

- ``<string>`` with positional (``%1$s``/``%2$d``), non-positional (``%d``) and literal
  (``%%``) ``String.format`` placeholders, ``<xliff:g>`` payloads, inline styling markup
  (``<b>``/``<i>``/``<annotation>``), ``translatable="false"``, ``formatted="false"``,
  ``product`` variants, empty strings and whitespace-sensitive values;
- ``<string-array>`` with ordered ``<item>`` values;
- ``<plurals>`` with all six Android/CLDR quantities (``zero``/``one``/``two``/``few``/
  ``many``/``other``);
- unrelated resource types (``<dimen>``, ``<color>``, ``<style>``, ``<item type=…>``) that
  must be preserved and reported, never translated;
- CRLF/BOM variants, CDATA values, self-closing values, Arabic-script/RTL content;
- generic XML documents that *look* a little like Android resources and must **not** be
  classified as Android;
- adversarial payloads (DTD/XXE, duplicates, invalid quantities, malformed placeholders,
  deep nesting, UTF-16, excessive resource counts) for the security suite.

All payloads are fictional test data.
"""

from __future__ import annotations

UTF8_BOM = b"\xef\xbb\xbf"
XLIFF_NS = "urn:oasis:names:tc:xliff:document:1.2"
TOOLS_NS = "http://schemas.android.com/tools"
ANDROID_NS = "http://schemas.android.com/apk/res/android"

_DECLARATION = '<?xml version="1.0" encoding="utf-8"?>\n'

_DEFAULT_ROOT = (
    f'<resources xmlns:xliff="{XLIFF_NS}" xmlns:tools="{TOOLS_NS}" '
    f'xmlns:android="{ANDROID_NS}" tools:locale="en">'
)


def build_values(
    body: str,
    *,
    root: str = _DEFAULT_ROOT,
    declaration: str = _DECLARATION,
) -> bytes:
    """Assemble a synthetic values file from a body fragment."""
    return f"{declaration}{root}\n{body}\n</resources>\n".encode()


def android_values_full() -> bytes:
    """Comprehensive source values file: strings, markup, arrays, plurals, unknown types."""
    return build_values(
        """    <!-- Shown on the dashboard header -->
    <string name="greeting">Hello, <xliff:g id="user" example="Amina">%1$s</xliff:g>! You have %2$d new messages.</string>
    <string name="progress">%1$d%% complete</string>
    <string name="song_count">%d songs found</string>
    <string name="styled">Read <b>all</b> about <i>it</i></string>
    <string name="annotated"><annotation key="font">Title</annotation> section</string>
    <string name="brand">Vertias</string>
    <string name="brand" product="tablet">Vertias Tablet</string>
    <string name="api_key" translatable="false">sk-live-SYNTHETIC-NOT-A-REAL-KEY</string>
    <string name="terms_url" translatable="false">https://example.invalid/terms</string>
    <string name="discount" formatted="false">Save 50% today</string>
    <string name="empty"></string>
    <string name="padded">  padded value  </string>
    <string name="entities">Fish &amp; chips &lt;3</string>
    <string name="dari">سلام، %1$s! خوش آمدید</string>
    <string-array name="planets">
        <item>Mercury</item>
        <item>Venus &amp; Earth</item>
        <item>Mars</item>
    </string-array>
    <plurals name="songs">
        <item quantity="zero">No songs</item>
        <item quantity="one">%d song found</item>
        <item quantity="two">%d songs found (dual)</item>
        <item quantity="few">%d songs found (few)</item>
        <item quantity="many">%d songs found (many)</item>
        <item quantity="other">%d songs found</item>
    </plurals>
    <dimen name="margin">16dp</dimen>
    <color name="brand_ink">#1B1B1B</color>
    <style name="AppTheme" parent="android:Theme.Material">
        <item name="android:colorAccent">#FF6600</item>
    </style>
    <item type="string" name="legacy_key">Legacy value</item>
    <!-- Trailing comment must survive export -->
"""
    )


def android_values_minimal() -> bytes:
    """Smallest decisive Android values file (two strings)."""
    return build_values(
        """    <string name="hello">Hello!</string>
    <string name="goodbye">Goodbye!</string>
""",
        root=f'<resources xmlns:tools="{TOOLS_NS}" tools:locale="en">',
    )


def android_values_plural_all_quantities() -> bytes:
    """Plurals-only file exercising every Android quantity keyword."""
    return build_values(
        """    <plurals name="items_selected">
        <item quantity="zero">No item selected</item>
        <item quantity="one">%d item selected</item>
        <item quantity="two">%d items selected (two)</item>
        <item quantity="few">%d items selected (few)</item>
        <item quantity="many">%d items selected (many)</item>
        <item quantity="other">%d items selected</item>
    </plurals>
"""
    )


def android_values_product_variants() -> bytes:
    """Two product variants of the same string name plus a default value."""
    return build_values(
        """    <string name="app_name">Veritas</string>
    <string name="app_name" product="tablet">Veritas Tablet</string>
    <string name="app_name" product="tv">Veritas TV</string>
"""
    )


def android_values_float_placeholders() -> bytes:
    """Java float conversions: ``%f`` is valid, ``%F`` is accepted-but-reported.

    ``java.util.Formatter`` defines ``%f`` (decimal float) and does **not** define ``%F``; the
    uppercase spelling appears in values inherited from C toolchains. Both must be protected so
    the translator can neither edit nor drop them.
    """
    return build_values(
        """    <string name="price">Total: %1$.2f</string>
    <string name="ratio">Ratio %f of %d</string>
    <string name="legacy_float">Legacy %F value</string>
    <string name="scientific">%1$e and %1$g</string>
    <string name="percent_literal">%d%% of %f</string>
"""
    )


def android_values_container_translatable_false() -> bytes:
    """Protection declared on the *resource element*, not on the nested ``<item>``.

    AAPT2 reads ``translatable``/``formatted`` from ``<string-array>``/``<plurals>``, so a
    naive item-level read would publish every item of a protected container to translators.
    """
    return build_values(
        """    <string-array name="secrets" translatable="false">
        <item>sk-live-SYNTHETIC-ONE</item>
        <item>sk-live-SYNTHETIC-TWO</item>
    </string-array>
    <plurals name="locked_counts" translatable="false">
        <item quantity="one">%d secret</item>
        <item quantity="other">%d secrets</item>
    </plurals>
    <string-array name="raw_percents" formatted="false">
        <item>Save 50% today</item>
        <item>Save 75% today</item>
    </string-array>
    <string-array name="planets">
        <item>Mercury</item>
        <item>Venus</item>
    </string-array>
"""
    )


def android_values_conflicting_item_translatable() -> bytes:
    """An ``<item>`` that contradicts its container: unresolvable, so it must fail closed."""
    return build_values(
        """    <string-array name="secrets" translatable="false">
        <item translatable="true">sk-live-SYNTHETIC-ONE</item>
    </string-array>
"""
    )


def android_values_unknown_types() -> bytes:
    """Only non-string resources: no translatable content, everything preserved."""
    return build_values(
        """    <dimen name="margin">16dp</dimen>
    <color name="ink">#101010</color>
    <bool name="is_tablet">false</bool>
    <integer name="max_items">42</integer>
"""
    )


def android_values_cdata() -> bytes:
    """CDATA and mixed CDATA/escaped values."""
    return build_values(
        """    <string name="cdata_value"><![CDATA[Fish & chips <today>]]></string>
    <string name="mixed_cdata">Start <![CDATA[<raw>]]> end</string>
"""
    )


def android_values_self_closing() -> bytes:
    """Self-closing values (expanded only when a translation is supplied)."""
    return build_values(
        """    <string name="blank"/>
    <string name="filled">Filled</string>
"""
    )


def android_values_crlf() -> bytes:
    """CRLF line endings must survive export untouched."""
    return android_values_full().replace(b"\n", b"\r\n")


def android_values_bom() -> bytes:
    """UTF-8 BOM payload."""
    return UTF8_BOM + android_values_minimal()


def android_values_rtl() -> bytes:
    """Arabic-script source content (Pashto/Farsi/Arabic) with placeholders and markup."""
    return build_values(
        """    <string name="welcome_back">سلام، <xliff:g id="user">%1$s</xliff:g>! ښه راغلاست.</string>
    <string name="invoice_total">ټولټال %1$s د %2$d توکو لپاره</string>
    <string name="tap_here">دلته <b>کلیک</b> وکړئ</string>
    <plurals name="files">
        <item quantity="one">%d فایل</item>
        <item quantity="other">%d فایلونه</item>
    </plurals>
"""
    )


def android_values_many(count: int) -> bytes:
    """``count`` synthetic string resources (resource-limit testing)."""
    body = "\n".join(
        f'    <string name="key_{index}">Synthetic value {index}</string>'
        for index in range(count)
    )
    return build_values(body + "\n")


# ── Generic XML documents that must NOT be classified as Android ─────────────────────


def generic_xml_resources_child() -> bytes:
    """A plain XML document that merely *contains* a ``<resources>`` element."""
    return (
        _DECLARATION
        + "<configuration>\n"
        + "  <resources>\n"
        + '    <string name="title">Configuration title</string>\n'
        + "  </resources>\n"
        + "</configuration>\n"
    ).encode("utf-8")


def generic_xml_resources_root_items() -> bytes:
    """``<resources>`` root with unnamed-shape ``<item>`` children (not AAPT2 shape)."""
    return (
        _DECLARATION
        + "<resources>\n"
        + '  <item name="alpha">First plain XML item</item>\n'
        + '  <item name="beta">Second plain XML item</item>\n'
        + "</resources>\n"
    ).encode("utf-8")


def rdf_resources_document() -> bytes:
    """A foreign-namespace ``<resources>`` vocabulary (RDF/XML shape), not Android."""
    return (
        _DECLARATION
        + '<resources xmlns="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        + '  <string name="subject">RDF subject literal</string>\n'
        + "</resources>\n"
    ).encode("utf-8")


def its_localization_xml_resources_root() -> bytes:
    """A W3C ITS localization document that also has a ``<resources>`` root.

    Structurally it *looks* like an Android values file, but ITS (`its:translate`) is the
    W3C localization mechanism and Android expresses the same intent with
    ``translatable="false"``. It must therefore keep the generic XML workflow.
    """
    return (
        _DECLARATION
        + '<resources xmlns:its="http://www.w3.org/2005/11/its" xml:lang="en-US">\n'
        + '  <string name="app_code" translatable="false">SYNTHETIC_CORE_V3</string>\n'
        + '  <string name="internal_rule" its:translate="no">Synthetic internal token</string>\n'
        + '  <string name="welcome_banner" title="Greeting">Welcome <bold>%1$s</bold>.</string>\n'
        + "</resources>\n"
    ).encode("utf-8")


def android_like_xml_without_evidence() -> bytes:
    """Android namespace declared, but no Android resource-shaped evidence at all."""
    return (
        _DECLARATION
        + f'<resources xmlns:android="{ANDROID_NS}">\n'
        + "  <note>The quick brown fox jumps over the lazy dog.</note>\n"
        + "  <note>Second prose paragraph.</note>\n"
        + "</resources>\n"
    ).encode("utf-8")


# ── Adversarial payloads ─────────────────────────────────────────────────────────────


def android_values_doctype_xxe() -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<!DOCTYPE resources [\n"
        '  <!ENTITY xxe SYSTEM "file:///etc/passwd">\n'
        "]>\n"
        '<resources xmlns:tools="' + TOOLS_NS + '" tools:locale="en">\n'
        '  <string name="leak">&xxe;</string>\n'
        "</resources>\n"
    ).encode("utf-8")


def android_values_billion_laughs() -> bytes:
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b"<!DOCTYPE resources [\n"
        b'  <!ENTITY a "aaaaaaaaaa">\n'
        b'  <!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">\n'
        b"]>\n"
        b"<resources>\n"
        b'  <string name="boom">&b;</string>\n'
        b"</resources>\n"
    )


def android_values_malformed_xml() -> bytes:
    return (
        _DECLARATION + '<resources xmlns:tools="' + TOOLS_NS + '" tools:locale="en">\n'
        '  <string name="broken">Unclosed value\n'
        "</resources>\n"
    ).encode("utf-8")


def android_values_duplicate_name() -> bytes:
    return build_values(
        """    <string name="duplicate">First</string>
    <string name="duplicate">Second</string>
"""
    )


def android_values_duplicate_product_variant() -> bytes:
    return build_values(
        """    <string name="brand" product="tablet">One</string>
    <string name="brand" product="tablet">Two</string>
"""
    )


def android_values_duplicate_plural_quantity() -> bytes:
    return build_values(
        """    <plurals name="songs">
        <item quantity="one">%d song</item>
        <item quantity="one">%d song again</item>
        <item quantity="other">%d songs</item>
    </plurals>
"""
    )


def android_values_invalid_quantity() -> bytes:
    return build_values(
        """    <plurals name="songs">
        <item quantity="some">%d songs</item>
    </plurals>
"""
    )


def android_values_missing_quantity() -> bytes:
    return build_values(
        """    <plurals name="songs">
        <item>%d songs</item>
    </plurals>
"""
    )


def android_values_missing_name() -> bytes:
    return build_values(
        """    <string>No name attribute here</string>
"""
    )


def android_values_malformed_placeholder(kind: str = "dangling") -> bytes:
    """Malformed ``String.format`` payloads, one per typed diagnostic reason."""
    values = {
        "dangling": "100%",
        "invalid_conversion": "%q things",
        "malformed_precision": "%.f percent",
        "zero_index": "%0$s value",
        "invalid_date_time": "%1$tJ",
    }
    raw = values.get(kind, values["dangling"])
    return build_values(f'    <string name="broken_placeholder">{raw}</string>\n')


def android_values_deep_nesting(depth: int = 400) -> bytes:
    """Pathologically nested inline markup (depth guard)."""
    open_tags = "".join("<b>" for _ in range(depth))
    close_tags = "".join("</b>" for _ in range(depth))
    return build_values(
        f'    <string name="deep">{open_tags}text{close_tags}</string>\n'
    )


def android_values_utf16() -> bytes:
    payload = (
        _DECLARATION
        + f'<resources xmlns:tools="{TOOLS_NS}" tools:locale="en">\n'
        + '  <string name="hello">Hello!</string>\n'
        + "</resources>\n"
    )
    return b"\xff\xfe" + payload.encode("utf-16-le")


def android_values_non_utf8_declared() -> bytes:
    return (
        '<?xml version="1.0" encoding="windows-1252"?>\n'
        f'<resources xmlns:tools="{TOOLS_NS}" tools:locale="en">\n'
        '  <string name="hello">Hello!</string>\n'
        "</resources>\n"
    ).encode("cp1252")


def android_values_empty_file() -> bytes:
    return b""


def android_values_no_translatable_content() -> bytes:
    return build_values(
        """    <string name="api_key" translatable="false">sk-live-SYNTHETIC</string>
    <string name="reference">@string/api_key</string>
    <string name="empty"></string>
"""
    )


__all__ = [
    "ANDROID_NS",
    "TOOLS_NS",
    "UTF8_BOM",
    "XLIFF_NS",
    "android_like_xml_without_evidence",
    "android_values_billion_laughs",
    "android_values_bom",
    "android_values_cdata",
    "android_values_conflicting_item_translatable",
    "android_values_container_translatable_false",
    "android_values_crlf",
    "android_values_deep_nesting",
    "android_values_doctype_xxe",
    "android_values_duplicate_name",
    "android_values_duplicate_plural_quantity",
    "android_values_duplicate_product_variant",
    "android_values_empty_file",
    "android_values_float_placeholders",
    "android_values_full",
    "android_values_invalid_quantity",
    "android_values_malformed_placeholder",
    "android_values_malformed_xml",
    "android_values_many",
    "android_values_minimal",
    "android_values_missing_name",
    "android_values_missing_quantity",
    "android_values_no_translatable_content",
    "android_values_non_utf8_declared",
    "android_values_plural_all_quantities",
    "android_values_product_variants",
    "android_values_rtl",
    "android_values_self_closing",
    "android_values_unknown_types",
    "android_values_utf16",
    "build_values",
    "generic_xml_resources_child",
    "generic_xml_resources_root_items",
    "its_localization_xml_resources_root",
    "rdf_resources_document",
]
