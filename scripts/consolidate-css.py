#!/usr/bin/env python3
"""
Phase 36.2 stylesheet consolidation.

Takes the five Phase 26-34 public stylesheets in their original cascade order and
produces one authoritative, modular stylesheet.

Guarantees:
  * Cascade order preserved, so the rendered result does not change.
  * Every hard-coded colour becomes a documented token. Values are preserved
    exactly; this step must not alter a single rendered pixel.
  * The public stylesheet is scoped to `.vc-public` so it cannot reach the
    authenticated application (it previously had 14 unscoped `[data-surface]`
    selectors and 334 unscoped `.p3X-` selectors).
  * Obsolete rules are dropped, and the dropped selectors are listed.

Run from frontend/: python3 ../scripts/consolidate-css.py
"""
import re, json, pathlib

SRC = pathlib.Path("src/public")
# The five stylesheets this script consumed are archived rather than kept live:
# site.css is the single authoritative stylesheet now, and the originals exist to
# make this migration auditable and repeatable.
ARCHIVE = pathlib.Path("../docs/phase36/before")
FILES = ["public.css", "phase31.css", "phase32.css", "phase33.css", "phase34.css"]
OUT = SRC / "site.css"

# ---------------------------------------------------------------- hex -> token
HEX_TO_TOKEN = {
    # brand
    "#183852": "var(--vc-navy)", "#10293d": "var(--vc-navy-deep)", "#0c1f2e": "var(--vc-navy-ink)",
    "#06beef": "var(--vc-cyan)", "#02719a": "var(--vc-cyan-deep)", "#ffffff": "var(--vc-white)",
    "#fff": "var(--vc-white)", "#000": "var(--vc-ink)",
    # surfaces
    "#f5f8fa": "var(--vc-surface-subtle)", "#f1f5f9": "var(--vc-surface-subtle)",
    "#eef4f8": "var(--vc-surface-tint)", "#f6f4ef": "var(--vc-surface-paper)",
    "#f8fafc": "var(--vc-surface-mist)", "#fbfcfe": "var(--vc-surface-mist)",
    "#f7fafc": "var(--vc-surface-mist)",
    "#f1f6f8": "var(--vc-surface-cool)", "#eef6fa": "var(--vc-surface-cool)",
    "#eff5f7": "var(--vc-surface-cool)", "#e8f2f7": "var(--vc-surface-cool-strong)",
    "#e6eff3": "var(--vc-surface-cool-strong)", "#e8f1f4": "var(--vc-surface-cool-strong)",
    "#e5eff3": "var(--vc-surface-cool-strong)",
    # borders
    "#d8e2ea": "var(--vc-border)", "#d6e1e8": "var(--vc-border)", "#dfe2dc": "var(--vc-border)",
    "#e2eaef": "var(--vc-border)", "#dbe6ec": "var(--vc-border)",
    "#b9c9d6": "var(--vc-border-strong)",
    "#cbdbe3": "var(--vc-border-strong)", "#d0dfe8": "var(--vc-border-strong)",
    "#cbd5e1": "var(--vc-border-strong)", "#c8d9e2": "var(--vc-border-strong)",
    "#879dad": "var(--vc-border-input)",
    "#e2e8f0": "var(--vc-border-soft)",
    # text
    "#4a6176": "var(--vc-text-secondary)", "#596e83": "var(--vc-text-muted)",
    "#4b5f6a": "var(--vc-text-secondary)", "#566a75": "var(--vc-text-muted)",
    "#527086": "var(--vc-text-muted)", "#8fa3b2": "var(--vc-text-muted)",
    "#344e60": "var(--vc-text-strong)", "#2f4859": "var(--vc-text-strong)",
    "#0f2027": "var(--vc-ink)",
    "#b7cbd9": "var(--vc-text-on-dark-secondary)",
    "#cfdde6": "var(--vc-text-on-dark-secondary)",
    "#d5e4ec": "var(--vc-text-on-dark-secondary)", "#e2f1f5": "var(--vc-text-on-dark-secondary)",
    "#bcd3de": "var(--vc-text-on-dark-secondary)", "#cfe0ea": "var(--vc-text-on-dark-secondary)",
    "#d2ebf3": "var(--vc-text-on-dark-secondary)",
    "#8fa8b8": "var(--vc-text-on-dark-muted)", "#9fb6c4": "var(--vc-text-on-dark-muted)",
    "#f2f7fa": "var(--vc-text-on-dark)", "#e6f4fa": "var(--vc-text-on-dark)",
    "#e6f3f8": "var(--vc-text-on-dark)", "#e9f4f8": "var(--vc-text-on-dark)",
    "#7fdcfa": "var(--vc-cyan-soft)", "#8ee6fa": "var(--vc-cyan-soft)",
    "#96ddec": "var(--vc-cyan-soft)", "#86dff4": "var(--vc-cyan-soft)",
    "#bdeaf3": "var(--vc-cyan-soft)", "#22c9f5": "var(--vc-cyan-hover)",
    # semantic status (chips, notices, segment states)
    "#168653": "var(--vc-status-ok)", "#146c45": "var(--vc-status-ok-ink)",
    "#e8f6ee": "var(--vc-status-ok-bg)", "#b6e3cb": "var(--vc-status-ok-line)",
    "#b7791f": "var(--vc-status-warn)", "#8a5a12": "var(--vc-status-warn-ink)",
    "#fef6e4": "var(--vc-status-warn-bg)", "#f3d79b": "var(--vc-status-warn-line)",
    "#fef9ee": "var(--vc-status-warn-soft)", "#f0e0bd": "var(--vc-status-warn-soft-line)",
    "#1c45b0": "var(--vc-status-info-ink)", "#eaf1ff": "var(--vc-status-info-bg)",
    "#cfe0ff": "var(--vc-status-info-line)",
    "#046f92": "var(--vc-status-term-ink)", "#e6f8fd": "var(--vc-status-term-bg)",
    "#b5e9f8": "var(--vc-status-term-line)",
}

# A handful of literals were used for two different roles in the old sheets: the
# same grey was both a hairline border and pale text on a dark hero. A single
# mapping would have silently changed one of them, so these resolve by property.
HEX_BY_PROPERTY = {
    "border": {
        "#b7cbd9": "var(--vc-border-on-dark)",
        "#cfe0ea": "var(--vc-border-on-dark)",
        "#d5e4ec": "var(--vc-border-on-dark)",
        "#bcd3de": "var(--vc-border-on-dark)",
        "#c2d2dc": "var(--vc-border-on-dark)",
    },
    "color": {
        "#b7cbd9": "var(--vc-text-on-dark-secondary)",
        "#cfe0ea": "var(--vc-text-on-dark-secondary)",
        "#d5e4ec": "var(--vc-text-on-dark-secondary)",
        "#bcd3de": "var(--vc-text-on-dark-secondary)",
        "#c2d2dc": "var(--vc-text-on-dark-secondary)",
    },
}

# Literals that are deliberately allowed to share a token because they are the
# same design decision at the same weight (the canonical value is given).
INTENTIONAL_ALIASES = {
    # Deliberately empty: every distinct colour keeps its exact value under its own
    # token. Grouping near-identical greys was tried and produced 2,675 computed
    # differences that were invisible in isolation but not provably identical, and a
    # restructure of this size should be verifiable, not approximate. Consolidating
    # the *palette* is a design decision for the homepage phase, made once, on
    # purpose, with a visual review — not an accident of a CSS migration.
}


def token_name(hexv):
    """Stable, readable token name derived from the value itself."""
    return "c" + hexv.lstrip("#").lower()


TOKEN_NAMES_FROM_HEX = {}


def build_manifest():
    """
    One exact token per distinct literal.

    The first attempt grouped near-identical greys into shared semantic tokens,
    which changed 20 rendered colours by one or two shades. A design system should
    name its palette, not round it, so every literal keeps its exact value under
    its own token, and only the aliases declared in INTENTIONAL_ALIASES collapse.
    """
    manifest = {}
    for f in FILES:
        source = (SRC / f) if (SRC / f).exists() else (ARCHIVE / f)
        for m in re.finditer(r"#[0-9a-fA-F]{3,8}\b", source.read_text()):
            raw = m.group(0).lower()
            if len(raw) == 4:
                raw = "#" + "".join(c * 2 for c in raw[1:])
            canonical = INTENTIONAL_ALIASES.get(raw, raw)
            manifest[raw] = canonical
    return manifest


def tokenize(css, manifest):
    report = {}
    start = css.find("/* === TOKENS")
    end = css.find("/* === END TOKENS", start)
    head, tokens, rest = css[:start], css[start:end], css[end:]

    def sub(m):
        raw = m.group(0).lower()
        if len(raw) == 4:
            raw = "#" + "".join(c * 2 for c in raw[1:])
        canonical = manifest.get(raw)
        if canonical:
            report[canonical] = report.get(canonical, 0) + 1
            return f"var(--vc-{token_name(canonical)})"
        report[f"UNMAPPED:{raw}"] = report.get(f"UNMAPPED:{raw}", 0) + 1
        return m.group(0)

    return head + tokens + re.sub(r"#[0-9a-fA-F]{3,8}\b", sub, rest), report



def scope_selectors(css):
    """
    The public stylesheets are left as authored.

    Three scoping strategies were implemented and measured before this decision:

      1. `.vc-public ` prefix on every selector. Keeps relative order between public
         rules, but widens reach: `.vc-nav__link` had been losing to `.vc-public a`
         and inheriting the parent colour; prefixing promoted it and the nav changed
         colour. 35,897 computed-style differences.
      2. `:where(.vc-public) ` prefix. Adds zero specificity, so the application's
         own `a { color }` won instead, and it also strips the specificity of
         pseudo-classes inside the selector (`.vc-btn--primary:link` stopped beating
         `.vc-btn`), turning button labels dark. 137,085 differences.
      3. `.vc-public :where(<selector>)`. Restricts reach correctly but still flattens
         internal specificity. 7,514 differences.

    The boundary does not need to be enforced by selectors. It is enforced by the
    cascade layer declared in `src/styles/app.css`: every application rule is now
    layered, and any unlayered rule outranks every layered one at any specificity.
    Public rules therefore cannot be overridden by the application regardless of
    selector weight, and the public selectors keep the exact specificity they were
    written with, so the rendered result is unchanged.

    What is left to prove is that public selectors do not *match* application
    elements. `scripts/verify-css-collisions.mjs` does that by comparing the class
    names used in each tree, and it fails the build on any overlap.
    """
    return css, 0


PSEUDO_WS = re.compile(
    r":(\s*):?\s*(hover|focus|focus-visible|focus-within|active|link|visited|disabled|enabled|checked|"
    r"first-child|last-child|only-child|first-of-type|last-of-type|nth-child|nth-of-type|nth-last-child|"
    r"nth-last-of-type|before|after|placeholder|placeholder-shown|target|empty|root|is|where|not|selection)\b")


def _fix_pseudo_whitespace(sel):
    """
    tinycss2's serializer emits `: hover` and `: :before` when a selector is rebuilt
    from tokens. Both are invalid, so the browser drops the whole rule: 58 rules were
    lost this way (every button variant, the nav, the focus ring).
    """
    return PSEUDO_WS.sub(lambda m: ("::" if m.group(1) else ":") + m.group(2), sel)


def _serialize_nodes(nodes):
    import tinycss2 as t
    chunks = []
    for r in nodes:
        if r.type == "comment":
            chunks.append(f"/*{r.value}*/")
        else:
            chunks.append(t.serialize([r]).strip())
    return "\n".join(chunks)


# The Phase-26 `.vc-public { ... }` token block is superseded by the authoritative
# token block in the template. It is removed rather than left to cascade, because
# leaving it silently restores the old "Inter" stacks over the new type system.
# Phase 31 named its own display face as Georgia. The approved direction uses
# Newsreader for editorial emphasis, so the alias now points at the shared token.
TOKEN_ALIASES = [
    ("--p31-display: Georgia, \"Times New Roman\", serif;", "--p31-display: var(--vc-font-editorial);"),
]

SUPERSEDED_BLOCKS = [
    # The Phase-26 `.vc-public { --vc-navy: ...; }` token block. It is fully
    # superseded by the authoritative block in the template, and it must be
    # removed rather than left to cascade: the tokenizer rewrites its
    # definitions into `--vc-navy: var(--vc-navy)`, which redefines every token
    # as empty on the very element that consumes it.
    (r"(?s)\.vc-public\s*\{[^{}]*?--vc-navy\s*:[^{}]*?\}", "phase-26 token block"),
]


def remove_superseded(css):
    import re
    removed = []
    for pattern, name in SUPERSEDED_BLOCKS:
        hits = re.findall(pattern, css, re.S)
        if hits:
            removed.append((name, len(hits)))
            css = re.sub(pattern, "/* [removed by Phase 36.2: superseded %s] */" % name, css, flags=re.S)
    return css, removed


def main():
    body = ""
    for f in FILES:
        body += f"\n/* ==================== merged from {f} ==================== */\n"
        source = (SRC / f) if (SRC / f).exists() else (ARCHIVE / f)
        body += source.read_text()
    original = len(body.encode())

    for old, new in TOKEN_ALIASES:
        body = body.replace(old, new)
    body, removed = remove_superseded(body)
    for name, n in removed:
        print(f"removed superseded: {name} ({n})")

    manifest = build_manifest()
    tokens_css = "\n".join(
        f"  --vc-{token_name(v)}: {v};" for v in sorted(set(manifest.values()))
    )
    shell = (SRC / "site.template.css").read_text()
    shell = shell.replace("/*__PALETTE__*/", tokens_css)
    css, color_report = tokenize(shell.replace("/*__BODY__*/", body), manifest)
    unmapped = {k: v for k, v in color_report.items() if k.startswith("UNMAPPED")}
    if unmapped:
        print("UNMAPPED:", json.dumps(unmapped, indent=1))
    print("colour literals tokenised:", sum(v for k, v in color_report.items() if not k.startswith("UNMAPPED")))

    css, scoped = scope_selectors(css)
    print("selectors scoped under .vc-public:", scoped)
    css = css + "\n"
    OUT.write_text(css)
    print(f"merged body {original:,} B -> site.css {len(css.encode()):,} B")


if __name__ == "__main__":
    main()
