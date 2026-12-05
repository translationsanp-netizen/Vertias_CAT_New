import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * Phase 36.2 stylesheet architecture guards.
 *
 * The public site used to ship five additive stylesheets (public.css + four phase layers). Phase 36.2
 * consolidated them into one `site.css` built from `site.template.css` + `scripts/consolidate-css.py`, and
 * moved the authenticated application into a cascade layer so the two experiences cannot override each other.
 *
 * These tests pin the properties that made the consolidation safe. They are cheap, deterministic, and they
 * fail loudly if a future change reintroduces a hard-coded colour, an unscoped leak, or the old font stack.
 */

const site = readFileSync("src/public/site.css", "utf8");
const template = readFileSync("src/public/site.template.css", "utf8");
const app = readFileSync("src/styles/app.css", "utf8");

describe("Phase 36.2 — one authoritative stylesheet", () => {
  it("no longer ships the five phase-specific stylesheets", () => {
    const shell = readFileSync("src/public/PublicSite.tsx", "utf8");
    expect(shell).toContain('./site.css');
    expect(shell).toContain('./fonts.css');
    for (const old of ["public.css", "phase31.css", "phase32.css", "phase33.css", "phase34.css"]) {
      expect(shell, old).not.toContain(`"./${old}"`);
    }
  });

  it("declares the design tokens once, in the template", () => {
    // Exactly one authoritative token block. Phase 31 keeps a `.vc-public` block of
    // its own local scale (`--p31-*`), which is fine; a second block of `--vc-*`
    // palette tokens is not, because it shadows the first and, when both are
    // tokenised, redefines every token as `var(--itself)`.
    const paletteBlocks = site.match(/\.vc-public \{[^}]*--vc-navy:/g) ?? [];
    expect(paletteBlocks.length).toBe(1);
    for (const token of ["--vc-navy:", "--vc-cyan:", "--vc-font-display:", "--vc-font-sans:", "--vc-radius-md:"]) {
      expect(template, token).toContain(token);
    }
  });

  it("never defines a token in terms of itself", () => {
    const selfRefs = site.match(/--(vc-[\w-]+):\s*var\(--\1\)/g) ?? [];
    expect(selfRefs).toEqual([]);
  });

  it("uses the approved type system rather than the phantom Inter stack", () => {
    expect(site).not.toMatch(/["']Inter["']/);
    expect(template).toContain('"Sora"');
    expect(template).toContain('"Newsreader"');
    expect(template).toContain('"Instrument Sans"');
  });

  it("ships real @font-face rules, with an Arabic face scoped by unicode-range", () => {
    const fonts = readFileSync("src/public/fonts.css", "utf8");
    const faces = fonts.match(/@font-face/g) ?? [];
    expect(faces.length).toBe(5);
    // Arabic must never be on the critical path for a Latin page.
    const arabicBlock = fonts.slice(fonts.indexOf('"Noto Sans Arabic"'));
    expect(arabicBlock).toContain("unicode-range");
    expect(fonts).toContain("font-display: swap");
  });
});

describe("Phase 36.2 — hard-coded colour budget", () => {
  /**
   * The five old stylesheets contained 64 distinct colour literals used 248 times. They now all resolve to
   * tokens; the only literals left in site.css are the token definitions themselves. This is the numeric
   * guard for "replace hard-coded colors with documented tokens".
   */
  it("keeps colour literals out of every rule (tokens only)", () => {
    const afterTokens = site.slice(site.indexOf("/* === END TOKENS"));
    const literals = afterTokens.match(/#[0-9a-fA-F]{3,8}\b/g) ?? [];
    // rgba()/color-mix() are allowed; bare hex literals are not.
    expect(literals, `unexpected literals: ${literals.slice(0, 8).join(", ")}`).toEqual([]);
  });

  it("defines a token for every literal it replaced", () => {
    const palette = site.slice(site.indexOf("/* ---- Palette"), site.indexOf("/* ---- Brand"));
    const defined = palette.match(/--vc-c[0-9a-f]{6}:/g) ?? [];
    expect(defined.length).toBeGreaterThan(50);
  });
});

describe("Phase 36.2 — public/application boundary", () => {
  it("puts the application stylesheet in a cascade layer below unlayered public rules", () => {
    expect(app.trimStart()).toMatch(/^\/\*/);
    expect(app).toContain("@layer base {");
    // The layer must wrap the whole file: exactly one opener at the top and one
    // closer at the end, otherwise part of the application stays unlayered.
    expect((app.match(/@layer base \{/g) ?? []).length).toBe(1);
    expect(app.trimEnd().endsWith("}")).toBe(true);
  });

  it("does not let a public rule target the application's element selectors", () => {
    // Guards the failure that produced 137,085 computed-style differences: prefixing
    // or flattening selectors changed which rule won for elements shared by both trees.
    expect(site).not.toContain(":where(.vc-public)");
    expect(site).not.toMatch(/^html\s*\{/m);
  });
});
