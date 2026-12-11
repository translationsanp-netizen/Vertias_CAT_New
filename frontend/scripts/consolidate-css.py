#!/usr/bin/env python3
"""Regenerate `site.css` from `site.template.css`.

Why this exists: `site.css` is the file the browser loads, but the token palette
inside it is machine-generated — one `--vc-c......` token per distinct colour
literal in the historical stylesheets, so that no rule has to carry a literal.
Editing 60 generated lines by hand in a 10,000-line file is how a token block
silently loses an entry.

So the template holds everything a person authors, with two placeholders:

    /*__PALETTE__*/   the generated colour-token block
    /*__BODY__*/      the archived pre-36.3 rule body

The archived body is the tail of the shipped `site.css`, carried forward
verbatim. This script regenerates the two ends and never invents rules; new
rules belong in the template, above the `__BODY__` marker.

Usage: python3 scripts/consolidate-css.py [--check]

`--check` fails when the committed `site.css` no longer matches the template, so
a forgotten regeneration cannot ship a stale stylesheet.
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "src/public/site.template.css"
TARGET = ROOT / "src/public/site.css"
#: The archived body is carried forward from the last generated file. Keeping it in
#: its own file means regenerating twice is idempotent: the body is an input, not an
#: output that gets re-appended on the next run.
ARCHIVE = ROOT / "src/public/site.archive.css"

#: Where the archived rule body starts in the shipped stylesheet.
BODY_ANCHOR = "/* ==================== merged from public.css"


def palette(css: str) -> str:
    start = css.index("  --vc-c000000: #000000;")
    end = start
    for line in css[start:].splitlines(keepends=True):
        if not re.match(r"  --vc-c[0-9a-f]{6}: ", line):
            break
        end += len(line)
    return css[start:end].rstrip("\n")


def body() -> str:
    return ARCHIVE.read_text(encoding="utf-8")


def build() -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    shipped = TARGET.read_text(encoding="utf-8")
    for placeholder in ("/*__PALETTE__*/", "/*__BODY__*/"):
        if placeholder not in template:
            sys.exit(f"consolidate-css: the template lost {placeholder}")
    out = template.replace("/*__PALETTE__*/", palette(shipped))
    # `body()` carries the blank lines that precede the archived section.
    return out.replace("/*__BODY__*/", body())


def main() -> int:
    generated = build()
    if "--check" in sys.argv:
        if generated != TARGET.read_text(encoding="utf-8"):
            sys.exit(
                "consolidate-css: src/public/site.css is STALE. "
                "Run `python3 scripts/consolidate-css.py` and commit the result."
            )
        print("consolidate-css: site.css matches the template.")
        return 0
    TARGET.write_text(generated, encoding="utf-8")
    print(f"consolidate-css: wrote src/public/site.css ({generated.count(chr(10)) + 1} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
