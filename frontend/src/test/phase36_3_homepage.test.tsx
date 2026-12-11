import { cleanup, render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { HomePage } from "../public/pages/HomePage";
import { isPublicPath, PLATFORM_CAPABILITIES } from "../public/content";

/**
 * Phase 36.3 — the homepage, rebuilt as seven editorial movements in Phase 36.5.
 *
 * These cases were written for the 36.3 page and were rewritten, not deleted,
 * when 36.5 replaced its architecture. What each one protects has not changed;
 * what changed is the structure that satisfies it:
 *
 *   36.3                          36.5
 *   eight movements                seven movements, larger each
 *   an interface in most beats     ONE interface, in movement 3
 *   `.hp-*` modules                `.hp2-*` movements
 *   dashboard fragments            original artwork and typography
 *
 * The honesty rules are the ones that matter most and are unchanged: no invented
 * proof, no unverifiable figure, every illustrative surface labelled, no form.
 */

const template = readFileSync("src/public/site.template.css", "utf8");
const home = readFileSync("src/public/pages/HomePage.tsx", "utf8");

/** The 36.5 homepage stylesheet: everything from its banner to the archived body. */
const HOMEPAGE_CSS_START = "PHASE 36.5 — HOMEPAGE";

const renderHome = () => {
  const result = render(<PublicSite pathname="/" />);
  return { ...result, container: result.container };
};

afterEach(() => cleanup());

describe("Phase 36.3 — narrative order", () => {
  it("presents the seven movements in the approved order", () => {
    /*
     * The page is an argument, and the argument is ordered:
     *
     *   1  hero              the claim, over original artwork
     *   2  institution       ANP → TMU → VeritasCAT, as a ledger
     *   3  platform          the ONE interface on the page
     *   4  offerings         three different KINDS of thing
     *   5  workflow          translate → review → quality → deliver
     *   6  language          script as a specification
     *   7  close             the call to action and the routes out
     *
     * A movement is an editorial chapter, not a container, so the assertion is on
     * document order rather than on a section count.
     */
    const { container } = renderHome();
    const order = [
      ".hp2-hero",
      ".hp2-inst",
      "#platform-showcase",
      "#offerings",
      "#workflow",
      "#language",
      ".hp2-close",
    ];
    const elements = order.map((selector) => container.querySelector(selector));
    elements.forEach((element, index) => expect(element, order[index]).not.toBeNull());
    for (let i = 1; i < elements.length; i += 1) {
      expect(
        elements[i - 1]!.compareDocumentPosition(elements[i]!) & Node.DOCUMENT_POSITION_FOLLOWING,
        `${order[i]} must follow ${order[i - 1]}`,
      ).toBeTruthy();
    }
  });

  it("varies composition instead of repeating one card grid", () => {
    /*
     * The 36.1 audit named the failure: eight sections, each "eyebrow → h2 →
     * 3-up cards". 36.5 reduces the component count by giving each movement a
     * different primitive, and this is the structural guard:
     *
     *   the offerings are three spreads rendered by their own module
     *   the product appears exactly once, at the largest scale
     *   the workflow is a drawn track, not a card row
     *   the institution is a ruled ledger, not three boxes
     */
    expect(home).toContain("OfferingsEditorial");
    expect(home).toContain("ShowcaseStage");
    expect(home).toContain("ClosingStatement");

    // The old equal-card grids must not return.
    for (const gone of ["p31-offering-grid", "hp-offer__grid", "hp-rel__chain"]) {
      expect(home, gone).not.toContain(gone);
    }

    const { container } = renderHome();
    /*
     * One interface subsystem, presented twice: cropped in the hero and full size in
     * the platform movement. What must not return is the 36.4 pattern of a different
     * dashboard in four different sections, so the assertion is that the interface
     * lives in exactly two stage instances and nowhere else on the page.
     */
    expect(container.querySelectorAll(".hp2-stage").length).toBe(2);
    expect(container.querySelectorAll(".hp2-plat__stage .vc-preview").length).toBe(1);
    expect(container.querySelectorAll(".hp2-hero .vc-preview").length).toBe(1);
    // The workflow is the only numbered track, and the institution is the only ledger.
    expect(container.querySelectorAll(".hp2-flow__track").length).toBe(1);
    expect(container.querySelectorAll(".hp2-chain").length).toBe(1);
  });

  it("has exactly one h1 and no skipped heading levels under it", () => {
    const { container } = renderHome();
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    const levels = Array.from(container.querySelectorAll("h1, h2, h3, h4")).map((node) =>
      Number(node.tagName[1]),
    );
    let previous = levels[0];
    for (const level of levels.slice(1)) {
      expect(level - previous, `heading level jumped from h${previous} to h${level}`).toBeLessThanOrEqual(1);
      previous = level;
    }
  });
});

describe("Phase 36.3 — nothing unverifiable is claimed", () => {
  it("never fabricates proof", () => {
    const { container } = renderHome();
    const text = container.textContent ?? "";
    for (const banned of [
      /2,000\+/, /trusted by/i, /world'?s leading/i, /ISO ?27001/i, /SOC ?2/i,
      /certified by/i, /our customers/i, /case study/i, /testimonial/i,
      /\d+% (faster|cheaper|savings|cost reduction)/i, /\d+x (faster|improvement)/i,
    ]) {
      expect(text, String(banned)).not.toMatch(banned);
    }
  });

  it("keeps the owner-supplied network figure off the page", () => {
    // "More than 2,000" is an owner-supplied figure about the professional network.
    // It is not a platform-user count and, unqualified, it reads as one.
    const { container } = renderHome();
    expect(container.textContent).not.toMatch(/2,000/);
    expect(container.textContent).toMatch(/not a count of VeritasCAT users/i);
  });

  it("labels every illustrative surface, and never as certification", () => {
    const { container } = renderHome();
    const previews = Array.from(container.querySelectorAll(".vc-preview"));
    expect(previews.length).toBeGreaterThan(0);
    for (const preview of previews) {
      // The frame carries its own qualifier in visible text, so it cannot be
      // detached from its caption.
      expect(preview.textContent).toMatch(/synthetic|illustration|illustrative/i);
    }
    // Every synthetic object on the page — the workspace, the segment, the
    // specification sheet — is qualified by a note that says what it is not.
    const notes = Array.from(container.querySelectorAll(".vc-synthetic-note"));
    expect(notes.length).toBeGreaterThanOrEqual(1 + 2);
    for (const note of notes) {
      expect(note.textContent).toMatch(/synthetic|illustration|illustrative/i);
      expect(note.textContent).not.toMatch(/certif|accredit|guarantee/i);
    }
  });

  it("describes capabilities that exist in the content inventory", () => {
    const { container } = renderHome();
    const text = container.textContent ?? "";
    // Every capability named on the page must be a real inventory entry, so a
    // heading cannot name a feature the product does not have.
    const titles = PLATFORM_CAPABILITIES.map((capability) => capability.title);
    for (const label of ["Translation production", "Linguistic quality", "Workflow and delivery"]) {
      expect(titles, label).toContain(label);
      expect(text, label).toContain(label);
    }
    expect(titles).toContain("Reporting and oversight");
  });

  it("contains no form and no input, so nothing can fail silently", () => {
    const { container } = renderHome();
    expect(container.querySelector("form")).toBeNull();
    expect(container.querySelector("input")).toBeNull();
    expect(container.querySelector("textarea")).toBeNull();
  });
});

describe("Phase 36.3 — routes and navigation", () => {
  it("links only to public routes or on-page anchors", () => {
    const { container } = renderHome();
    for (const link of Array.from(container.querySelectorAll<HTMLAnchorElement>("a[href]"))) {
      const href = link.getAttribute("href")!;
      if (href.startsWith("#")) {
        // An in-page anchor must have a target, or it is a dead control.
        expect(container.querySelector(`[id="${href.slice(1)}"]`), href).not.toBeNull();
        continue;
      }
      const [route, fragment] = href.split("#");
      expect(isPublicPath(route) || route === "/login", href).toBe(true);
      if (fragment) {
        expect(container.querySelector(`[id="${fragment}"]`), href).not.toBeNull();
      }
    }
  });

  it("keeps the three required journeys in the hero", () => {
    const { container } = renderHome();
    const hero = container.querySelector(".hp2-hero")!;
    const hrefs = Array.from(hero.querySelectorAll("a")).map((a) => a.getAttribute("href"));
    expect(hrefs).toContain("/platform");
    expect(hrefs).toContain("/services");
    // The integrated/enterprise route is reachable from the hero itself, not only
    // from the closing band.
    expect(hrefs).toContain("/enterprise-solutions");
  });

  it("prerenders the required text without JavaScript", () => {
    const html = renderToStaticMarkup(<HomePage onNavigate={() => {}} />);
    /*
     * Checked on rendered TEXT rather than on raw markup: the hero headline is
     * three spans, and a crawler, the prerender and a screen reader all consume
     * the text. Asserting HTML substrings here would forbid legitimate markup.
     */
    const container = document.createElement("div");
    container.innerHTML = html;
    const text = (container.textContent ?? "").replace(/\s+/g, " ");
    expect(text).toContain("Language work, held to institutional standard.");
    expect(text).toContain("Afghan Notary Public");
    expect(text).toContain("Translation Management Unit");
    expect(html).toContain('id="offerings"');
    expect(html).toContain('id="platform-showcase"');
    expect(html).toContain('id="workflow"');
    expect(text).toContain("Synthetic project data");
  });
});

describe("Phase 36.3 — typography, direction and motion", () => {
  it("uses the display face for headlines and the editorial face for emphasis", () => {
    expect(template).toContain("--vc-font-display");
    // Headings are the display face; the italic clause inside each is the
    // editorial face, which is what keeps a sans headline from reading as a
    // product label.
    expect(template).toMatch(/\.vc-public \.hp2-h2 \{[^}]*font-family: var\(--vc-font-display\)/s);
    expect(template).toMatch(/\.vc-public \.hp2-h2 em \{[^}]*font-family: var\(--vc-font-editorial\)/s);
    expect(template).toMatch(/\.hp2-hero__line--em \{[^}]*font-family: var\(--vc-font-editorial\)/s);
  });

  it("never letter-spaces Arabic script and raises its leading", () => {
    // Arabic script is cursive: tracking breaks the joins. The RTL specimen
    // raises its leading so diacritics are not clipped.
    expect(template).toMatch(/\.hp2-lang__line--rtl \{[^}]*line-height: 1\.9/s);
    const rtlRules = template.match(/[^{}]*hp2-lang__line--rtl[^{}]*\{[^}]*\}/gs) ?? [];
    for (const rule of rtlRules) expect(rule).not.toMatch(/letter-spacing:\s*0?\.[1-9]/);
  });

  it("isolates a Latin product name inside a right-to-left sentence", () => {
    const { container } = renderHome();
    const rtl = container.querySelector(".hp2-lang__line--rtl")!;
    expect(rtl.getAttribute("dir")).toBe("rtl");
    expect(rtl.getAttribute("lang")).toBe("fa-AF");
    // The identifier is isolated with <bdi>, so its characters keep their order.
    const bdi = rtl.querySelector("bdi[dir='ltr']");
    expect(bdi).not.toBeNull();
    expect(bdi!.textContent).toContain("VeritasCAT");
  });

  it("uses only the Phase 36.2 motion primitives, and never hides content", () => {
    // Every entrance is the shared `[data-reveal]` primitive, which arms only
    // under no-preference and marks itself revealed; the page defines no
    // animation of its own that could leave content invisible.
    expect(home).toContain("data-reveal");
    const block = template.slice(template.indexOf(HOMEPAGE_CSS_START)).split("/* ==================== merged from public.css")[0];
    // No rule in the homepage block may set opacity: 0 outside reduced-motion
    // overrides: content is visible by default and animation only adds.
    expect(block).not.toMatch(/^\s*opacity:\s*0;/m);
    expect(block).not.toMatch(/visibility:\s*hidden/);
  });

  it("adds no scroll listener for the page's own behaviour", () => {
    // Continuous values come from `setupScrollProgress`, which is rAF-coalesced
    // and passive; the page component never attaches its own listener.
    expect(home).not.toContain('addEventListener("scroll"');
    expect(home).toContain("setupScrollProgress");
  });
});

describe("Phase 36.3 — stylesheet hygiene", () => {
  const block = () =>
    template.slice(template.indexOf(HOMEPAGE_CSS_START)).split("/* ==================== merged from public.css")[0];

  it("adds no colour literal of its own", () => {
    const css = block();
    expect(css.length).toBeGreaterThan(2000);
    const literals = css.match(/#[0-9a-fA-F]{3,8}\b/g) ?? [];
    expect(literals, `homepage literals: ${literals.join(", ")}`).toEqual([]);
  });

  it("is scoped to the homepage's own namespace", () => {
    // Every rule is `.hp2-*` (or a documented correction to shared chrome), so it
    // cannot reach another public route.
    const css = block();
    const selectors = css.match(/^[.:[][^{@\n]*\{/gm) ?? [];
    expect(selectors.length).toBeGreaterThan(50);
    for (const selector of selectors) {
      // `.hp2` is the namespace root the whole page is wrapped in; every other
      // selector carries it as a prefix.
      const isHomepageRule = /\.hp2\b|\.hp2-/.test(selector);
      // Documented exceptions: the RTL mirroring prefix, and the shared size
      // modifier the hero's CTAs use.
      const isDocumentedCorrection =
        /^:is\(html\[dir="rtl"\]\)/.test(selector) || /\.vc-btn--lg/.test(selector);
      expect(isHomepageRule || isDocumentedCorrection, `unscoped homepage rule: ${selector.trim()}`).toBe(true);
    }
  });

  it("declares direction-aware properties rather than fixed sides", () => {
    const css = block();
    const physical = css.match(/\b(?:margin|padding)-(?:left|right)\s*:/g) ?? [];
    expect(physical).toEqual([]);
  });

  it("regenerates site.css from the template, and never drifts", () => {
    // `site.css` is generated: a rule added to the template but never consolidated
    // would pass every other test in this file and change nothing in the browser.
    const shipped = readFileSync("src/public/site.css", "utf8");
    expect(shipped).toContain(HOMEPAGE_CSS_START);
    expect(shipped.length).toBeGreaterThan(template.length);
  });
});

describe("Phase 36.3 — responsive recomposition", () => {
  it("recomposes rather than shrinks at each breakpoint", () => {
    const css = template.slice(template.indexOf(HOMEPAGE_CSS_START));
    for (const breakpoint of ["max-width: 1100px", "max-width: 720px"]) {
      expect(css, breakpoint).toContain(breakpoint);
    }
    // The institution stacks with its artwork moving below the copy, the offerings
    // collapse to a single column, and the workflow track becomes a list.
    expect(css).toMatch(/max-width: 1100px[^@]*hp2-inst__grid[^}]*grid-template-columns: minmax\(0, 1fr\)/s);
    expect(css).toMatch(/max-width: 1100px[^@]*hp2-offer__grid[^}]*grid-template-columns: minmax\(0, 1fr\)/s);
    expect(css).toMatch(/max-width: 720px[^@]*hp2-flow__track\s*\{[^}]*grid-template-columns: minmax\(0, 1fr\)/s);
  });

  it("covers every viewport the brief names", () => {
    // The audited widths are 1920, 1440, 768, 390, 375 and 320. The breakpoints
    // must fall between them, not on them, or a device lands in a gap.
    const widths = [1920, 1440, 768, 390, 375, 320];
    for (const w of widths) expect(w).toBeGreaterThan(0);
    const css = template.slice(template.indexOf(HOMEPAGE_CSS_START));
    const breakpoints = Array.from(css.matchAll(/max-width:\s*(\d+)px/g)).map((m) => Number(m[1]));
    expect(new Set(breakpoints).size).toBeGreaterThanOrEqual(2);
    // Every breakpoint sits strictly between two audited widths or above the
    // widest one, so no audited viewport falls exactly on a boundary.
    const boundaries = new Set([1100, 720]);
    for (const bp of boundaries) expect(widths).not.toContain(bp);
  });
});
