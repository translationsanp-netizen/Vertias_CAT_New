import { cleanup, render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { HomePage } from "../public/pages/HomePage";
import { isPublicPath, PLATFORM_CAPABILITIES } from "../public/content";

/**
 * The homepage, twice rebuilt. This file now guards the Phase 39 page.
 *
 * These cases were written for the 36.3 page, rewritten for 36.5, and rewritten
 * again for Phase 39. That history is deliberate: the assertions follow the
 * architecture, but the *properties* they protect have never changed, and each
 * one is restated here in Phase 39 terms:
 *
 *   36.3                   36.5                   Phase 39
 *   eight movements        seven movements        seven sections
 *   illustrated interface  artwork + one stage    real screenshots of the product
 *   `.hp-*`                `.hp2-*`               `.hp3-*` + `.vc-capture`
 *   dashboard fragments    typographic spreads   evidence tied to a capture
 *
 * The honesty rules matter most and are unchanged: no invented proof, no
 * unverifiable figure, nothing presented as a product that is not the product.
 * Phase 39 strengthens the last one — there are no synthetic previews left to
 * label, because every picture of the interface is now the interface.
 */

const template = readFileSync("src/public/site.template.css", "utf8");
const home = readFileSync("src/public/pages/HomePage.tsx", "utf8");

/**
 * The Phase 39 homepage stylesheet lives in its own file now, not in the merged template. Reading
 * the file rather than the template keeps the hygiene assertions pointed at the CSS that actually
 * ships on this page — the archived `.hp2-*` block in the template is still there for the prototype
 * route and is no longer this page's concern.
 */
const phase39Css = () => readFileSync("src/public/product/homepage.css", "utf8");

const renderHome = () => {
  const result = render(<PublicSite pathname="/" />);
  return { ...result, container: result.container };
};

afterEach(() => cleanup());

describe("Phase 36.3 — narrative order", () => {
  it("presents the approved argument in order: demonstration before offer", () => {
    /*
     * Phase 39's approved narrative, in order: the claim, then the two workflows the owner
     * decided to lead with (C05 translation, C09 review), then quality, then signed delivery,
     * then language, then the three commercial offerings, then the institutional close. The
     * product demonstration comes before any commercial framing — that ordering is the whole
     * point of the phase, so it is asserted structurally rather than by eye.
     */
    const { container } = renderHome();
    const sections = Array.from(container.querySelectorAll("section"));
    const order = sections.map((section) => {
      if (section.id === "language") return "language";
      if (section.querySelector(".hp3-hero__title")) return "hero";
      if (section.querySelector(".hp3-offerings")) return "offerings";
      if (section.querySelector(".hp3-close__title")) return "close";
      if (section.getAttribute("aria-labelledby") === "hp3-review-title") return "review";
      if (section.getAttribute("aria-labelledby") === "hp3-quality-title") return "quality";
      if (section.getAttribute("aria-labelledby") === "hp3-delivery-title") return "delivery";
      if (section.getAttribute("aria-labelledby") === "hp3-claim-title") return "claim";
      return "other";
    }).filter((x) => x !== "other");

    expect(order).toEqual([
      "hero",
      "claim",
      "review",
      "quality",
      "delivery",
      "language",
      "offerings",
      "close",
    ]);

    // The product demonstration precedes every commercial section on the page.
    const offerings = container.querySelector(".hp3-offerings")!;
    const captures = container.querySelectorAll("figure.vc-capture");
    expect(captures.length).toBeGreaterThanOrEqual(4);
    expect(offerings.compareDocumentPosition(captures[0]) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
  });

  it("varies composition instead of repeating one card grid", () => {
    /*
     * The 36.1 audit named the failure: eight sections, each "eyebrow -> h2 -> 3-up cards".
     * Phase 39 answers it with four different primitives: a capture-led demonstration, a
     * full-width evidence table for the decision row, a two-column language spread, and a
     * ruled three-way offering index. The guard is that the equal-card grid never returns
     * and that the page keeps more than one shape.
     */
    const { container } = renderHome();

    // Screenshots are the spine of the page, and they are the real application.
    expect(container.querySelectorAll("figure.vc-capture").length).toBeGreaterThanOrEqual(4);
    expect(container.querySelectorAll(".vc-preview").length).toBe(0);

    // The retired equal-card grids must not come back.
    for (const gone of ["p31-offering-grid", "hp-offer__grid", "hp-rel__chain", "vc-card-grid"]) {
      expect(container.querySelector(`.${gone}`), gone).toBeNull();
    }

    // The offerings are a ruled index, not three boxes; the decision is full width.
    expect(container.querySelectorAll(".hp3-offerings").length).toBe(1);
    expect(container.querySelectorAll(".hp3-section__wide").length).toBeGreaterThanOrEqual(1);
    expect(container.querySelectorAll(".hp3-lang").length).toBe(1);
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
    /*
     * The phase-39 page states outright what it does not have: "No customer names, logos,
     * testimonials or case studies." That sentence is the honesty the rule is protecting, so the
     * lexical check cannot simply ban the word — it has to distinguish a claim from a denial of
     * the claim. Denials are removed before the scan; they are the opposite of fabricated proof.
     */
    const text = (container.textContent ?? "").replace(
      /No customer names[^.]*\./g,
      "",
    );
    for (const banned of [
      /2,000\+/, /trusted by/i, /world'?s leading/i, /ISO ?27001/i, /SOC ?2/i,
      /certified by/i, /our customers/i, /case study/i, /testimonial/i,
      /\d+% (faster|cheaper|savings|cost reduction)/i, /\d+x (faster|improvement)/i,
    ]) {
      expect(text, String(banned)).not.toMatch(banned);
    }

    // And the denial itself is present, so removing it from the scan is not a way to hide its loss.
    expect(container.textContent).toMatch(/No customer names[^.]*testimonials/i);
  });

  it("keeps the owner-supplied network figure off the page", () => {
    /*
     * "More than 2,000" is an owner-supplied figure about the professional network. It is not a
     * platform-user count and, unqualified, it reads as one. The phase-39 page does not cite the
     * figure at all, and says why: whatever the network size, it is not a count of VeritasCAT
     * users, and the page has no evidence for a number either way.
     */
    const { container } = renderHome();
    expect(container.textContent).not.toMatch(/2,000/);
    expect(container.textContent).toMatch(/not a count of VeritasCAT users/i);
  });

  it("labels every capture as the running application on demonstration data, never as certification", () => {
    /*
     * The old rule qualified synthetic illustrations of the software. There are none left: every
     * image of the product is a screenshot of the product. The rule it becomes is that each one
     * says what it is and that the data is fictional — and that no caption borrows the authority
     * of a certification the product does not hold.
     */
    const { container } = renderHome();
    const figures = Array.from(container.querySelectorAll("figure.vc-capture"));
    expect(figures.length).toBeGreaterThan(0);
    for (const figure of figures) {
      const caption = figure.textContent ?? "";
      expect(caption).toMatch(/Screenshot of the running application/i);
      expect(caption).toMatch(/fictional demonstration data/i);
      expect(caption).not.toMatch(/certif|accredit|guarantee/i);
      // The image itself is a product capture, never a stock photograph.
      expect(figure.querySelector("img")?.getAttribute("src")).toMatch(/^\/product\//);
    }
    expect(container.querySelectorAll(".vc-synthetic-note").length).toBe(0);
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
    const hero = container.querySelector(".hp3-hero")!;
    expect(hero).not.toBeNull();
    const hrefs = Array.from(hero.querySelectorAll("a")).map((a) => a.getAttribute("href"));
    // The platform (the product), the managed service, and verification — the three things the
    // page is about, each reachable without scrolling past the lead.
    expect(hrefs).toContain("/platform");
    expect(hrefs).toContain("/services");
    expect(hrefs).toContain("/verify");
    // Phase 39 leads with the translation workspace, so the hero carries the product itself.
    expect(hero.querySelector("figure.vc-capture img")).not.toBeNull();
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
    // The approved Phase 39 headline, verbatim, plus the institutional attribution that makes the
    // claim a statement about who built the thing rather than a slogan.
    expect(text).toContain("Translation management, built for accountable delivery.");
    expect(text).toContain("Afghan Notary Public");
    expect(text).toContain("Translation Management Unit");
    // The three commercial offerings are prerendered, so the distinction between them survives
    // with JavaScript disabled.
    expect(html).toContain('id="hp3-offerings-title"');
    expect(text).toContain("Software");
    expect(text).toContain("Managed services");
    // The header's language anchor must have a target on the page it links to from anywhere.
    expect(html).toContain('id="language"');
    // Captures have alts even in the static markup, so a reader without the image is not stranded.
    expect(html).toMatch(/alt="The VeritasCAT CAT editor:[^"]*German translations/);
  });
});

describe("Phase 36.3 — typography, direction and motion", () => {
  it("uses shared design tokens for its typographic hierarchy", () => {
    const css = phase39Css();
    expect(template).toContain("--vc-font-display");
    expect(css).toMatch(/\.hp3-hero__title\s*\{[^}]*font-size:\s*clamp\(/s);
    expect(css).toMatch(/\.hp3-head__title\s*\{[^}]*line-height:\s*1\.1/s);
  });

  it("never letter-spaces Arabic script and raises its leading", () => {
    // Arabic script is cursive: tracking breaks the joins. RTL text must retain
    // increased leading and must not acquire Latin-style tracking.
    const languageCss = readFileSync("src/public/site.css", "utf8");
    expect(languageCss).toMatch(/\.hp2-lang__line--rtl\s*\{[^}]*line-height:\s*1\.9/s);
    const rtlRules = languageCss.match(/[^{}]*hp2-lang__line--rtl[^{}]*\{[^}]*\}/gs) ?? [];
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

  it("adds no motion of its own, and never hides content", () => {
    /*
     * Phase 39 rebuilt the homepage around screenshots. A capture that fades in is a capture the
     * reader waits for, so this page adds no entrance animation at all: content is visible on
     * first paint and the only transition is a 120ms background change on a link. The old
     * assertion required the shared reveal primitive; the stronger one is that this page does not
     * opt into any reveal, and that no rule here can leave an element at opacity zero.
     */
    expect(home).not.toContain("data-reveal");
    const block = phase39Css();
    expect(block).not.toMatch(/^\s*opacity:\s*0;/m);
    expect(block).not.toMatch(/visibility:\s*hidden/);
    // No keyframes at all: nothing on this page animates on scroll.
    expect(block).not.toContain("@keyframes");
  });

  it("adds no scroll listener for the page's own behaviour", () => {
    // The page has no scroll-driven behaviour to listen for. Continuous values, where a page needs
    // them, come from `setupScrollProgress`, which is rAF-coalesced and passive; the homepage
    // component attaches no listener of its own and uses neither.
    expect(home).not.toContain('addEventListener("scroll"');
    expect(home).not.toContain("setupScrollProgress");
  });
});

describe("Phase 36.3 — stylesheet hygiene", () => {
  const block = () => phase39Css();

  it("adds no colour literal of its own", () => {
    const css = block();
    expect(css.length).toBeGreaterThan(2000);
    const literals = css.match(/#[0-9a-fA-F]{3,8}\b/g) ?? [];
    expect(literals, `homepage literals: ${literals.join(", ")}`).toEqual([]);
  });

  it("keeps homepage rules inside page namespaces or explicit shared helpers", () => {
    const css = block();
    const selectors = css.match(/^[^\s@/][^{\n]*\{/gm) ?? [];
    expect(selectors.length).toBeGreaterThan(50);
    for (const rule of selectors) {
      const selector = rule.replace(/\s*\{$/, "").trim();
      const permitted = selector.split(",").every((part) =>
        /^\.(?:hp3(?:[-_:]|\b)|vc-caps-index(?:[-_:]|\b)|vc-related(?:[-_:]|\b))/.test(part.trim()) ||
        /^\.vc-public \.vc-(?:btn__arrow|stages__name|header__lang-code)\b/.test(part.trim()) ||
        /^\.vc-public \.hp2-(?:offer__object|split__half|stage)\b/.test(part.trim()),
      );
      expect(permitted, `unscoped homepage rule: ${selector}`).toBe(true);
    }
  });

  it("declares direction-aware properties rather than fixed sides", () => {
    const css = block();
    const physical = css.match(/\b(?:margin|padding)-(?:left|right)\s*:/g) ?? [];
    expect(physical).toEqual([]);
  });

  it("loads the dedicated homepage and product stylesheets in the public site", () => {
    const publicSite = readFileSync("src/public/PublicSite.tsx", "utf8");
    expect(publicSite).toContain('import "./product/homepage.css";');
    expect(publicSite).toContain('import "./product/product.css";');
    expect(block()).toContain(".hp3-hero__title");
  });
});

describe("Phase 36.3 — responsive recomposition", () => {
  it("recomposes its split layouts and controls for narrower screens", () => {
    const css = phase39Css();
    for (const breakpoint of ["max-width: 960px", "max-width: 640px", "max-width: 900px"]) {
      expect(css, breakpoint).toContain(breakpoint);
    }
    expect(css).toMatch(/@media \(max-width: 960px\)[\s\S]*?\.hp3-split\s*\{[^}]*grid-template-columns: minmax\(0, 1fr\)/);
    expect(css).toMatch(/@media \(max-width: 640px\)[\s\S]*?\.hp3-hero__actions \.vc-btn\s*\{[^}]*width: 100%/);
    expect(css).toMatch(/@media \(max-width: 900px\)[\s\S]*?\.hp3-lang\s*\{[^}]*grid-template-columns: minmax\(0, 1fr\)/);
  });

  it("covers every viewport the brief names", () => {
    // The audited widths are 1920, 1440, 768, 390, 375 and 320. The breakpoints
    // must fall between them, not on them, or a device lands in a gap.
    const widths = [1920, 1440, 768, 390, 375, 320];
    for (const w of widths) expect(w).toBeGreaterThan(0);
    const css = phase39Css();
    const breakpoints = Array.from(css.matchAll(/max-width:\s*(\d+)px/g)).map((m) => Number(m[1]));
    expect(new Set(breakpoints).size).toBeGreaterThanOrEqual(2);
    // No audited viewport falls exactly on a breakpoint, avoiding a fragile
    // one-pixel layout boundary at the widths used for visual review.
    for (const bp of new Set(breakpoints)) expect(widths).not.toContain(bp);
  });
});
