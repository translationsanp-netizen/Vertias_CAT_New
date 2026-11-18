"""Synthetic Apple localization fixtures (``.strings`` / ``.stringsdict`` / ``.xcstrings``).

Every payload here is fictional test data. The fixtures cover the constructs the Apple
localization workflows must handle:

* ``.strings``: comments (``/* */`` and ``//``), escaped quotes/newlines/tabs, ``\\Uxxxx``
  escapes, positional (``%1$@``/``%2$d``) and non-positional Foundation specifiers, ``%%``,
  a literal single ``%``, unquoted values, CRLF, UTF-16LE-with-BOM, Arabic/Dari/Pashto text,
  duplicate keys and Apple's XML-property-list spelling;
* ``.stringsdict``: ``NSStringLocalizedFormatKey`` with ``%#@variable@`` references, a
  plural-rule variable with all six categories, a second plural variable, a **non-plural**
  variable dictionary (must be preserved, never interpreted), unknown metadata, RTL text,
  and adversarial variants (missing ``other``, unknown variable reference, misspelled
  category, DTD/entity payload);
* ``.xcstrings``: ``sourceLanguage``/``version``, comments, ``extractionState``,
  ``shouldTranslate=false``, states (``new``/``translated``/``needs_review``/``stale``),
  plural variations, device variations nested inside plural variations, ``substitutions``,
  unknown entry fields, an Xcode-26/version-1.1 catalog with `generatedSymbol` and `aiContext`
  additions, a source-only catalog (target language declared nowhere), duplicate JSON keys,
  unsupported version, malformed JSON;
* generic JSON/XML documents that must **never** be classified as Apple formats.
"""

from __future__ import annotations

import json
from typing import Any

APPLE_PLIST_DOCTYPE = (
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
)

RTL_TEXT = "إتمام الطلب"
PASHTO_TEXT = "د غرفو شمېر"


def utf16le_bom(text: str) -> bytes:
    return b"\xff\xfe" + text.encode("utf-16-le")


def utf8_bom(text: str) -> bytes:
    return b"\xef\xbb\xbf" + text.encode("utf-8")


# ---------------------------------------------------------------------------------------
# .strings
# ---------------------------------------------------------------------------------------


def strings_basic() -> bytes:
    return (
        "/* Section: cart */\n"
        '"Checkout %@" = "Checkout %@";\n'
        '"%d items" = "%d items";\n'
        '"%1$@ sent %2$d files" = "%1$@ sent %2$d files";\n'
        '"Progress" = "%d%% complete";\n'
        '"Discount" = "50% off";\n'
        '"Multi-line" = "Line one\\nLine two\\ttabbed";\n'
        '"Quote" = "She said \\"hi\\"";\n'
        '"Unicode escape" = "\\U0645\\U0631\\U062D\\U0628\\U0627";\n'
        "// RTL sample\n"
        f'"Greeting" = "{RTL_TEXT}";\n'
        '"No translation yet" = "No translation yet";\n'
    ).encode()


def strings_crlf() -> bytes:
    return strings_basic().replace(b"\n", b"\r\n")


def strings_utf16() -> bytes:
    return utf16le_bom(strings_basic().decode("utf-8").replace("\n", "\r\n"))


def strings_bom_utf8() -> bytes:
    return utf8_bom(strings_basic().decode("utf-8"))


def strings_unquoted() -> bytes:
    return b'/* no quotes */\nKeyOne = ValueOne;\nKeyTwo = "Value Two";\n'


def strings_duplicate_key() -> bytes:
    return b'"Greeting" = "Hello";\n"Greeting" = "Hello again";\n'


def strings_empty_value() -> bytes:
    return b'"Blank" = "";\n"Body" = "Body text";\n'


def strings_xml_plist() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        + APPLE_PLIST_DOCTYPE
        + '\n<plist version="1.0">\n<dict>\n  <key>Greeting</key>\n  <string>Hello</string>\n</dict>\n</plist>\n'
    ).encode("utf-8")


def strings_malformed_escape() -> bytes:
    """A value whose last character is a lone backslash (file ends inside the escape)."""
    return b'"Bad" = "trailing \\'


def strings_bad_unicode_escape() -> bytes:
    return b'"Bad" = "\\U12";\n'


def strings_high_octal_escape() -> bytes:
    return b'"Bad" = "\\351";\n'


def strings_missing_semicolon() -> bytes:
    return b'"Key" = "Value"\n'


def strings_no_entries() -> bytes:
    return b"/* nothing here */\n"


def strings_invalid_placeholder() -> bytes:
    return b'"Bad" = "value %l@";\n'


def strings_signature(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------
# .stringsdict
# ---------------------------------------------------------------------------------------


def stringsdict_basic() -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        + APPLE_PLIST_DOCTYPE
        + """
<plist version="1.0">
<dict>
  <key>rooms</key>
  <dict>
    <key>NSStringLocalizedFormatKey</key>
    <string>%#@rooms@ booked</string>
    <key>rooms</key>
    <dict>
      <key>NSStringFormatSpecTypeKey</key>
      <string>NSStringPluralRuleType</string>
      <key>NSStringFormatValueTypeKey</key>
      <string>d</string>
      <key>zero</key>
      <string>No rooms booked</string>
      <key>one</key>
      <string>%d room booked</string>
      <key>two</key>
      <string>%d rooms booked (dual)</string>
      <key>few</key>
      <string>%d rooms booked (few)</string>
      <key>many</key>
      <string>%d rooms booked (many)</string>
      <key>other</key>
      <string>%d rooms booked</string>
    </dict>
  </dict>
  <key>guests</key>
  <dict>
    <key>NSStringLocalizedFormatKey</key>
    <string>%#@guests@ and %#@rooms@</string>
    <key>guests</key>
    <dict>
      <key>NSStringFormatSpecTypeKey</key>
      <string>NSStringPluralRuleType</string>
      <key>NSStringFormatValueTypeKey</key>
      <string>lld</string>
      <key>one</key>
      <string>%lld guest</string>
      <key>other</key>
      <string>%lld guests</string>
    </dict>
    <key>rooms</key>
    <dict>
      <key>NSStringFormatSpecTypeKey</key>
      <string>NSStringPluralRuleType</string>
      <key>NSStringFormatValueTypeKey</key>
      <string>d</string>
      <key>other</key>
      <string>%d rooms</string>
    </dict>
  </dict>
  <key>summary</key>
  <dict>
    <key>NSStringLocalizedFormatKey</key>
    <string>%#@tally@</string>
    <key>tally</key>
    <dict>
      <key>NSStringFormatValueTypeKey</key>
      <string>@</string>
      <key>other</key>
      <string>%(tally)</string>
      <key>custom_metadata</key>
      <string>kept</string>
    </dict>
  </dict>
  <key>rtl_note</key>
  <dict>
    <key>NSStringLocalizedFormatKey</key>
    <string>%#@count@</string>
    <key>count</key>
    <dict>
      <key>NSStringFormatSpecTypeKey</key>
      <string>NSStringPluralRuleType</string>
      <key>NSStringFormatValueTypeKey</key>
      <string>d</string>
      <key>other</key>
      <string>%d</string>
    </dict>
  </dict>
</dict>
</plist>
"""
    ).encode("utf-8")


def stringsdict_missing_other() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0">\n<dict>\n'
        b"  <key>rooms</key>\n  <dict>\n"
        b"    <key>NSStringLocalizedFormatKey</key>\n    <string>%#@rooms@</string>\n"
        b"    <key>rooms</key>\n    <dict>\n"
        b"      <key>NSStringFormatSpecTypeKey</key>\n      <string>NSStringPluralRuleType</string>\n"
        b"      <key>NSStringFormatValueTypeKey</key>\n      <string>d</string>\n"
        b"      <key>one</key>\n      <string>%d room</string>\n"
        b"    </dict>\n  </dict>\n</dict>\n</plist>\n"
    )


def stringsdict_unknown_variable_ref() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0">\n<dict>\n'
        b"  <key>rooms</key>\n  <dict>\n"
        b"    <key>NSStringLocalizedFormatKey</key>\n    <string>%#@missing@</string>\n"
        b"    <key>rooms</key>\n    <dict>\n"
        b"      <key>NSStringFormatSpecTypeKey</key>\n      <string>NSStringPluralRuleType</string>\n"
        b"      <key>NSStringFormatValueTypeKey</key>\n      <string>d</string>\n"
        b"      <key>other</key>\n      <string>%d rooms</string>\n"
        b"    </dict>\n  </dict>\n</dict>\n</plist>\n"
    )


def stringsdict_invalid_category() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0">\n<dict>\n'
        b"  <key>rooms</key>\n  <dict>\n"
        b"    <key>NSStringLocalizedFormatKey</key>\n    <string>%#@rooms@</string>\n"
        b"    <key>rooms</key>\n    <dict>\n"
        b"      <key>NSStringFormatSpecTypeKey</key>\n      <string>NSStringPluralRuleType</string>\n"
        b"      <key>NSStringFormatValueTypeKey</key>\n      <string>d</string>\n"
        b"      <key>onee</key>\n      <string>%d room</string>\n"
        b"      <key>other</key>\n      <string>%d rooms</string>\n"
        b"    </dict>\n  </dict>\n</dict>\n</plist>\n"
    )


def stringsdict_duplicate_category() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0">\n<dict>\n'
        b"  <key>rooms</key>\n  <dict>\n"
        b"    <key>NSStringLocalizedFormatKey</key>\n    <string>%#@rooms@</string>\n"
        b"    <key>rooms</key>\n    <dict>\n"
        b"      <key>NSStringFormatSpecTypeKey</key>\n      <string>NSStringPluralRuleType</string>\n"
        b"      <key>NSStringFormatValueTypeKey</key>\n      <string>d</string>\n"
        b"      <key>other</key>\n      <string>%d rooms</string>\n"
        b"      <key>other</key>\n      <string>%d rooms again</string>\n"
        b"    </dict>\n  </dict>\n</dict>\n</plist>\n"
    )


def stringsdict_xxe() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<!DOCTYPE plist [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>\n'
        b'<plist version="1.0">\n<dict>\n  <key>rooms</key>\n  <dict>\n'
        b"    <key>NSStringLocalizedFormatKey</key>\n    <string>&xxe;</string>\n"
        b"  </dict>\n</dict>\n</plist>\n"
    )


def stringsdict_billion_laughs() -> bytes:
    entities = "".join(
        f'<!ENTITY lol{i} "{("&lol" + str(i - 1) + ";") * 8 if i else "lol"}">'
        for i in range(9)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<!DOCTYPE plist [{entities}]>\n"
        '<plist version="1.0"><dict><key>k</key><dict>'
        "<key>NSStringLocalizedFormatKey</key><string>&lol8;</string>"
        "</dict></dict></plist>\n"
    ).encode()


def stringsdict_custom_doctype() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<!DOCTYPE plist PUBLIC "-//Example//DTD CUSTOM 1.0//EN" "https://example.invalid/x.dtd">\n'
        b'<plist version="1.0"><dict><key>k</key><dict>'
        b"<key>NSStringLocalizedFormatKey</key><string>%#@k@</string>"
        b"<key>k</key><dict><key>NSStringFormatSpecTypeKey</key>"
        b"<string>NSStringPluralRuleType</string>"
        b"<key>NSStringFormatValueTypeKey</key><string>d</string>"
        b"<key>other</key><string>%d</string></dict>"
        b"</dict></dict></plist>\n"
    )


def stringsdict_not_a_plist() -> bytes:
    return b"<html><body><p>not a property list</p></body></html>\n"


def stringsdict_rtl() -> bytes:
    return stringsdict_basic().replace(
        b"%d rooms booked (few)", PASHTO_TEXT.encode("utf-8")
    )


# ---------------------------------------------------------------------------------------
# .xcstrings
# ---------------------------------------------------------------------------------------


def catalog_basic() -> dict[str, Any]:
    return {
        "sourceLanguage": "en",
        "strings": {
            "Checkout": {
                "comment": "Cart button",
                "extractionState": "manual",
                "localizations": {
                    "en": {"stringUnit": {"state": "translated", "value": "Checkout"}},
                    "ar": {"stringUnit": {"state": "new", "value": ""}},
                },
            },
            "%lld rooms": {
                "localizations": {
                    "en": {
                        "variations": {
                            "plural": {
                                "one": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "%lld room",
                                    }
                                },
                                "other": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "%lld rooms",
                                    }
                                },
                            }
                        }
                    },
                    "ar": {
                        "variations": {
                            "plural": {
                                "zero": {"stringUnit": {"state": "new", "value": ""}},
                                "one": {"stringUnit": {"state": "new", "value": ""}},
                                "two": {"stringUnit": {"state": "new", "value": ""}},
                                "few": {"stringUnit": {"state": "new", "value": ""}},
                                "many": {"stringUnit": {"state": "new", "value": ""}},
                                "other": {"stringUnit": {"state": "new", "value": ""}},
                            }
                        }
                    },
                }
            },
            "Welcome %@": {
                "comment": "Greeting",
                "localizations": {
                    "en": {
                        "stringUnit": {"state": "needs_review", "value": "Welcome %1$@"}
                    },
                    "ar": {"stringUnit": {"state": "needs_review", "value": ""}},
                },
            },
            "Device note": {
                "localizations": {
                    "en": {
                        "variations": {
                            "device": {
                                "iphone": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "Compact",
                                    }
                                },
                                "ipad": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "Wide",
                                    }
                                },
                            }
                        }
                    },
                    "ar": {
                        "variations": {
                            "device": {
                                "iphone": {
                                    "stringUnit": {"state": "stale", "value": ""}
                                },
                                "ipad": {"stringUnit": {"state": "stale", "value": ""}},
                            }
                        }
                    },
                }
            },
            "Stale old key": {
                "extractionState": "stale",
                "localizations": {
                    "en": {"stringUnit": {"state": "translated", "value": "Old"}},
                    "ar": {"stringUnit": {"state": "stale", "value": "قديم"}},
                },
            },
            "Brand name": {
                "shouldTranslate": False,
                "localizations": {
                    "en": {"stringUnit": {"state": "translated", "value": "Vertias"}},
                },
            },
            "%#@count@ done": {
                "localizations": {
                    "en": {
                        "stringUnit": {"state": "translated", "value": "%#@count@ done"}
                    },
                    "ar": {"stringUnit": {"state": "new", "value": ""}},
                },
                "substitutions": {
                    "count": {
                        "argNum": 1,
                        "formatSpecifier": "lld",
                        "variations": {
                            "plural": {
                                "one": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "%lld item",
                                    }
                                },
                                "other": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "%lld items",
                                    }
                                },
                            }
                        },
                    }
                },
            },
        },
        "version": "1.0",
    }


def catalog_device_inside_plural() -> dict[str, Any]:
    return {
        "sourceLanguage": "en",
        "strings": {
            "%lld rooms": {
                "localizations": {
                    "en": {
                        "variations": {
                            "plural": {
                                "one": {
                                    "variations": {
                                        "device": {
                                            "iphone": {
                                                "stringUnit": {
                                                    "state": "translated",
                                                    "value": "%lld room",
                                                }
                                            },
                                            "ipad": {
                                                "stringUnit": {
                                                    "state": "translated",
                                                    "value": "%lld room (pad)",
                                                }
                                            },
                                        }
                                    }
                                },
                                "other": {
                                    "stringUnit": {
                                        "state": "translated",
                                        "value": "%lld rooms",
                                    }
                                },
                            }
                        }
                    },
                    "ar": {
                        "variations": {
                            "plural": {
                                "one": {
                                    "variations": {
                                        "device": {
                                            "iphone": {
                                                "stringUnit": {
                                                    "state": "new",
                                                    "value": "",
                                                }
                                            },
                                            "ipad": {
                                                "stringUnit": {
                                                    "state": "new",
                                                    "value": "",
                                                }
                                            },
                                        }
                                    }
                                },
                                "other": {"stringUnit": {"state": "new", "value": ""}},
                            }
                        }
                    },
                }
            }
        },
        "version": "1.1",
    }


def catalog_source_only() -> dict[str, Any]:
    """Catalog that declares only the source language: export must create the target."""
    return {
        "sourceLanguage": "en",
        "strings": {
            "Checkout": {"stringUnit": {"state": "translated", "value": "Checkout"}},
            "Plain key": {},
        },
        "version": "1.0",
    }


def catalog_unknown_fields() -> dict[str, Any]:
    catalog = catalog_basic()
    catalog["futureTopLevelField"] = {"keep": [1, 2, 3]}
    catalog["strings"]["Checkout"]["futureEntryField"] = "kept"
    return catalog


def catalog_version_11_xcode_26() -> dict[str, Any]:
    """A version-``1.1`` catalog with the fields Xcode 26 adds.

    Apple publishes no schema for these (secondary evidence), so the workflow must treat them
    as opaque: they are preserved byte-for-byte and never interpreted as translatable text.
    """
    return {
        "sourceLanguage": "en",
        "strings": {
            "App.HomeScreen.Title": {
                "comment": "Screen title",
                "extractionState": "manual",
                "localizations": {
                    "en": {"stringUnit": {"state": "translated", "value": "Home"}},
                    "ar": {"stringUnit": {"state": "new", "value": ""}},
                },
                "generatedSymbol": {"name": "appHomeScreenTitle"},
                "shouldTranslate": True,
            },
            "Cart.Checkout": {
                "comment": "Primary action",
                "localizations": {
                    "en": {"stringUnit": {"state": "translated", "value": "Checkout"}},
                    "ar": {"stringUnit": {"state": "new", "value": ""}},
                },
                "aiContext": "The button that finishes the purchase.",
                "extractionState": "manual",
            },
        },
        "version": "1.1",
    }


def catalog_unsupported_version() -> dict[str, Any]:
    catalog = catalog_basic()
    catalog["version"] = "2.0"
    return catalog


def catalog_not_a_catalog() -> dict[str, Any]:
    return {"strings": {"a": "b"}}


def catalog_missing_target_variations() -> dict[str, Any]:
    """Arabic declares no plural variations at all: the plural entry is not translatable."""
    catalog = catalog_basic()
    catalog["strings"]["%lld rooms"]["localizations"]["ar"] = {
        "stringUnit": {"state": "new", "value": ""}
    }
    return catalog


def catalog_invalid_localization_shape() -> dict[str, Any]:
    catalog = catalog_basic()
    catalog["strings"]["Checkout"]["localizations"]["ar"] = {
        "stringUnit": {"state": "new", "value": ""},
        "variations": {
            "plural": {"other": {"stringUnit": {"state": "new", "value": ""}}}
        },
    }
    return catalog


def catalog_without_localization_value() -> dict[str, Any]:
    catalog = catalog_basic()
    catalog["strings"]["Checkout"]["localizations"]["ar"] = {"comment": "no value"}
    return catalog


def catalog_duplicate_json_keys() -> bytes:
    raw = json.dumps(catalog_basic(), ensure_ascii=False, indent=2)
    marker = '"Checkout": {'
    assert marker in raw
    raw = raw.replace(marker, '"Checkout": {"comment": "first"}, "Checkout": {', 1)
    return raw.encode("utf-8")


def catalog_malformed_json() -> bytes:
    return b'{"sourceLanguage": "en", "strings": {, "version": "1.0"}'


def catalog_deep_nesting() -> bytes:
    body = "1"
    for _ in range(200):
        body = "[" + body + "]"
    return (
        '{"sourceLanguage":"en","version":"1.0","strings":{},"deep":' + body + "}"
    ).encode()


def catalog_rtl_values() -> dict[str, Any]:
    catalog = catalog_basic()
    catalog["strings"]["Checkout"]["localizations"]["ar"] = {
        "stringUnit": {"state": "new", "value": RTL_TEXT}
    }
    return catalog


def catalog_bytes(catalog: dict[str, Any]) -> bytes:
    return (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


# ---------------------------------------------------------------------------------------
# Negative-detection fixtures
# ---------------------------------------------------------------------------------------


def generic_json_resource() -> bytes:
    return b'{"menu": {"id": "file", "value": "File", "popup": {"menuitem": ["New", "Open"]}}}\n'


def generic_json_with_version() -> bytes:
    return b'{"version": "1.0", "name": "config", "items": [1, 2, 3]}\n'


def generic_xml_document() -> bytes:
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<catalog><book id="1">Text</book></catalog>\n'


def generic_json_looks_like_catalog_keys_only() -> bytes:
    """Has `version` and `strings` but no `sourceLanguage` — must not become a catalog."""
    return b'{"version": "1.0", "strings": {"a": "b"}}\n'
