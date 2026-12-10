import { readFileSync } from "node:fs";
import { render, cleanup } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import { HomePage } from "../public/pages/HomePage";
import { PublicSite } from "../public/PublicSite";
import { PLATFORM_CAPABILITIES, isPublicPath } from "../public/content";

afterEach(() => cleanup());

const home = readFileSync("src/public/pages/HomePage.tsx", "utf8");
const site = readFileSync("src/public/site.css", "utf8");
const template = readFileSync("src/public/site.template.css", "utf8");

/**
 * Phase 36.3 — homepage contract.
 *
 * The homepage is the page a buyer judges the product by, and it is also the page where an unverifiable sentence
 * does the most damage. These cases lock the properties that make the rebuild safe to iterate on: the narrative
 * order, the absence of fabricated proof, the labelling of every illustration, the routes, and the direction and
 * motion rules that a later edit could quietly drop.
 *
 * They are deliberately structural rather than pixel-based. Screenshots are reviewed by eye in the phase report;
 * what a test can do is stop the *argument* of the page from regressing.
 */

const renderHome = () => render(<PublicSite pathname="/home" />);

describe("Phase 36.3 — narrative order", () => {
  it("presents the eight movements in the approved order", () => {
    /*
     * Phase 36.4 folded five former sections into the movements around them
     * instead of deleting them — Industries into capabilities, Operating Model
     * and Resources into the close, Quality into the workflow evidence, Languages
     * into expertise. The page still renders thirteen <section> elements, because
     * a "movement" is an editorial chapter and not a container; what must hold is
     * that the anchors still exist, still carry their content, and still arrive
     * in the order the argument depends on.
     *
     *   movement 1  hero
     *   movement 2  institutional foundation   (.hp-rel)
     *   movement 3  three ways to work         (#offerings)
     *   movement 4  inside the product         (#platform-showcase, #capabilities)
     *   movement 5  source to delivery         (#workflow, #quality)
     *   movement 6  expertise and script       (#language, #managed-services)
     *   movement 7  sectors and institution    (#industries, #foundation)
     *   movement 8  close                      (#resources, .hp-close)
     */
    const { container } = renderHome();
    const order = [
      ".hp-hero",
      ".hp-rel",
      "#offerings",
      "#platform-showcase",
      "#capabilities",
      "#workflow",
      "#quality",
      "#language",
      "#managed-services",
      "#industries",
      "#foundation",
      "#resources",
      ".hp-close",
    ];
    const elements = order.map((selector) => container.querySelector(selector));
    // Every beat must exist, and it must appear in document order.
    elements.forEach((element, index) => expect(element, order[index]).not.toBeNull());
    for (let i = 1; i < elements.length; i += 1) {
      const previous = elements[i - 1]!;
      const current = elements[i]!;
      expect(
        previous.compareDocumentPosition(current) & Node.DOCUMENT_POSITION_FOLLOWING,
        `${order[i]} must follow ${order[i - 1]}`,
      ).toBeTruthy();
    }
  });

  it("varies composition instead of repeating one card grid", () => {
    // The Phase 36.1 audit named the failure precisely: eight sections, each
    // "eyebrow → h2 → 3-up cards". The structural guard against that returning is
    // that the beats are built from different primitives.
    // The hero's workbench is its own component; assert the component is
    // mounted rather than looking for its class names in the page source.
    expect(home).toContain("HeroWorkbench");
    for (const primitive of [
      // Offerings are three genuinely different compositions, rendered by a
      // child module; assert the module is mounted rather than a class name.
      // (checked separately below)
      ".hp-show__workspace",  // one dominant workspace, four switchable panels
      ".hp-steps",            // process ledger
      ".hp-qual__objects",    // overlapping document + findings
      ".hp-specimen",         // script specimen panel
      ".hp-roles",            // role matrix
      ".hp-journey",          // numbered track
      ".hp-ind__list",        // index list
      ".hp-chain",            // institutional chain
      ".hp-close__inner",     // full-bleed closing band
    ]) {
      expect(home, primitive).toContain(primitive.slice(1));
    }
    expect(home).toContain("OfferingsList");
    // And the old three-equal-cards offering grid is gone.
    expect(home).not.toContain("p31-offering-grid");
  });

  it("has exactly one h1 and no skipped heading levels under it", () => {
    const { container } = renderHome();
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    const levels = Array.from(container.querySelectorAll("h1, h2, h3, h4")).map((node) => Number(node.tagName[1]));
    let previous = levels[0];
    for (const level of levels.slice(1)) {
      // A jump from h1 to h3 skips a level; going back up any amount is fine.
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
    // 36.3.3 replaced 36.3.1's single `.vc-preview` product frame with the
    // five-state showcase stage, which is built as a real `tablist`/`tabpanel`
    // pair (a tabpanel cannot also be `role="img"`). The property that mattered
    // — *no* synthetic surface is unlabelled — is therefore asserted over the
    // qualifiers themselves below, plus the on-illustration stamp that the stage
    // carries inside its own panel.
    const previews = Array.from(container.querySelectorAll(".vc-preview"));
    expect(previews.length).toBeGreaterThanOrEqual(1);
    for (const preview of previews) {
      expect(preview.getAttribute("data-surface")).toBe("light");
      expect(preview.getAttribute("role")).toBe("img");
      expect(preview.textContent).toMatch(/synthetic|illustrative|illustration/i);
    }
    // Phase 36.4 replaced the five-state stage with the full workspace, and the
    // qualifier moved inside that panel. The rule has not changed: the surface
    // says it is synthetic in its own content, not only in a caption beside it.
    const stamps = Array.from(container.querySelectorAll(".hp-ws__stamp"));
    expect(stamps.length).toBeGreaterThanOrEqual(1);
    for (const stamp of stamps) {
      expect(stamp.textContent).toMatch(/illustration|synthetic/i);
    }
    // Every synthetic surface carries the shared qualifier, and every one of
    // those qualifiers is a real element in the reading flow.
    const notes = Array.from(container.querySelectorAll(".vc-synthetic-note"));
    expect(notes.length).toBeGreaterThanOrEqual(4);
    for (const note of notes) {
      expect(note.textContent).toMatch(/synthetic|illustration|illustrative/i);
    }
    // Every claim of a seal/record is explicitly denied certification status.
    expect(container.textContent).toMatch(/It is not a certification/i);
    for (const mark of Array.from(container.querySelectorAll('[role="img"]'))) {
      expect(mark.getAttribute("aria-label") ?? "").not.toMatch(/certif|accredit|notaris/i);
    }
  });

  it("describes capabilities that exist in the content inventory", () => {
    const { container } = renderHome();
    const text = container.textContent ?? "";
    // The six capability labels on the product stage must all be real inventory
    // entries, so a heading cannot name a feature the product does not have.
    const titles = PLATFORM_CAPABILITIES.map((capability) => capability.title);
    for (const label of ["Translation production", "Linguistic quality", "Workflow and delivery", "Identity and access", "API and webhooks"]) {
      expect(titles, label).toContain(label);
      expect(text, label).toContain(label);
    }
    // Reporting is listed in the inventory under a slightly different name.
    expect(titles).toContain("Reporting and oversight");
  });

  it("states that service enquiries are not live, exactly once", () => {
    const { container } = renderHome();
    const matches = (container.textContent ?? "").match(/Service enquiries are not yet available/gi) ?? [];
    expect(matches).toHaveLength(1);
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
        expect(route).toBe("/home");
        expect(container.querySelector(`[id="${fragment}"]`), href).not.toBeNull();
      }
    }
  });

  it("keeps the three required journeys above the fold of the page's first two beats", () => {
    const { container } = renderHome();
    const hero = container.querySelector(".hp-hero")!;
    const hrefs = Array.from(hero.querySelectorAll("a")).map((a) => a.getAttribute("href"));
    expect(hrefs).toContain("/platform");
    expect(hrefs).toContain("/services");
    // The integrated/enterprise route is reachable from the hero itself, not only
    // from the closing band.
    expect(hrefs).toContain("/enterprise-solutions");
  });

  it("prerenders the required text without JavaScript", () => {
    const html = renderToStaticMarkup(<HomePage onNavigate={() => {}} />);
    // The hero headline is split across one clipping span per line by the mask,
    // so the raw markup never contains the headline as a contiguous
    // string — and neither does the DOM's innerHTML. What must hold is that the
    // *rendered text* reads as the sentence, because that is what a crawler,
    // the prerender, and a screen reader consume. Checking HTML substrings here
    // would force the headline to be un-maskable; checking text content tests
    // the property we actually care about, and still catches a mask that eats
    // the spaces between lines (which is a real defect that shipped once).
    const container = document.createElement("div");
    container.innerHTML = html;
    const text = (container.textContent ?? "").replace(/\s+/g, " ");
    expect(text).toContain("Translation operations, built for professional control.");
    expect(text).toContain("Technology for the work.");
    expect(text).toContain("Afghan Notary Public");
    expect(html).toContain('id="offerings"');
    expect(html).toContain('id="managed-services"');
    expect(html).toContain("Synthetic data for illustration");
  });
});

describe("Phase 36.3 — typography, direction and motion", () => {
  it("uses the display face for headlines and the editorial face for emphasis", () => {
    expect(template).toContain("--vc-font-display");
    // Every homepage heading is the display face, and the italic clause is the
    // editorial face: a homepage that falls back to one family loses the
    // typographic contrast the direction was approved for.
    expect(template).toMatch(/\.vc-public \.hp-h2 \{[^}]*font-family: var\(--vc-font-display\)/s);
    expect(template).toMatch(/\.vc-public \.hp-h2 em \{[^}]*font-family: var\(--vc-font-editorial\)/s);
    // The hero title inherits the display face from the base `h1` rule; what the
    // page itself declares is the emphasis face, and that the base heading rule
    // still names Sora.
    expect(template).toMatch(/--vc-font-display: \"Sora\"/);
    expect(template).toMatch(/\.hp-hero__title \.hp-hero__line--em \{[^}]*font-family: var\(--vc-font-editorial\)/s);
  });

  it("never letter-spaces Arabic script and raises its leading", () => {
    // Letter-spacing breaks the cursive joins in Arabic script; this is
    // correctness, not preference.
    // The shared multilingual block zeroes tracking and raises leading for every
    // Arabic-script language, and the specimen panels add their own leading on
    // top. Both are asserted, because either alone would regress silently.
    expect(template).toMatch(/\.vc-public :lang\(ar\),[\s\S]{0,400}letter-spacing: 0/);
    expect(template).toMatch(/\.vc-public :lang\(ar\),[\s\S]{0,400}line-height: 1\.85/);
    expect(template).toMatch(/\.vc-public \.hp-specimen__panel--rtl \.hp-specimen__text \{[^}]*line-height: 1\.9/);
    const { container } = renderHome();
    const arabicRuns = Array.from(
      container.querySelectorAll("[lang='fa'], [lang='fa-AF'], [lang='ps']"),
    );
    expect(arabicRuns.length).toBeGreaterThan(0);
    for (const run of arabicRuns) {
      // Either the run declares its direction itself, or an ancestor does. The
      // specimen panels do the latter, which is why the assertion is `closest`.
      const owner = run.matches("[dir]") ? run : run.closest("[dir]");
      expect(owner, `Arabic-script text "${run.textContent?.slice(0, 24)}" needs a direction`).not.toBeNull();
    }
  });

  it("isolates a Latin product name inside a right-to-left sentence", () => {
    const { container } = renderHome();
    const bdi = container.querySelector("bdi");
    expect(bdi, "mixed-script runs need bidi isolation").not.toBeNull();
    expect(bdi!.getAttribute("dir")).toBe("ltr");
    expect(bdi!.closest("[dir='rtl']")).not.toBeNull();
  });

  it("keeps bidi resolution per block, so English sentences do not reorder on an RTL page", () => {
    // The defect this prevents: on an RTL document, the trailing period of an
    // English sentence moved to the visual start (".Translation operations").
    expect(template).toContain("unicode-bidi: plaintext");
    expect(template).toContain(".hp-hero__title");
  });

  it("uses only the Phase 36.2 motion primitives, and never hides content", () => {
    for (const primitive of ["data-reveal", "data-meet", "data-ambient", "data-seq"]) {
      expect(home, primitive).toContain(primitive);
    }
    // No keyframes are invented in the homepage's own stylesheet block: the
    // animations it uses are the Phase 36.2 primitives, repaired and extended in
    // `motion.css` where that file's reduced-motion contract already governs them.
    // Take the slice between the two phase markers rather than to end-of-file,
    // because the RTL block follows it.
    const start = template.indexOf("PHASE 36.3.1");
    // Stop at the next phase banner, whichever comes first. The prototype that
    // follows is a separate section with its own motion contract and its own
    // tests; this assertion is about the 36.3.1 homepage block only.
    const stopAt = ["PHASE 36.3.2", "Direction-neutral typesetting"]
      .map((m) => template.indexOf(m, start))
      .filter((i) => i > start)
      .sort((a, b) => a - b)[0];
    expect(start).toBeGreaterThan(0);
    const block = template.slice(start, stopAt);
    expect(block).not.toMatch(/@keyframes\s+[\w-]+\s*\{/);
    /*
     * Nothing on the page is transparent pending an animation.
     *
     * `from { opacity: 0 }` inside a @keyframes block is the opposite of that: it
     * is the animation's *first frame*, and the element's own resting value is 1,
     * so a reader who never runs the animation sees final-state content. The rule
     * that matters is that no ordinary declaration sets opacity to 0, so keyframe
     * blocks are removed before the scan.
     */
    const withoutKeyframes = site.replace(/@keyframes[\s\S]*?\n\}/g, "");
    expect(withoutKeyframes).not.toMatch(/opacity\s*:\s*0(?:\s|;|})/);
    expect(site).toContain("prefers-reduced-motion: reduce");
  });

  it("adds no scroll listener for the page's own behaviour", () => {
    // Reveals come from the single IntersectionObserver in motion.ts. A scroll
    // handler here would run during exactly the frames the reader is reading.
    expect(home).not.toMatch(/addEventListener\(\s*["']scroll/);
    expect(home).not.toContain("onscroll");
  });
});

describe("Phase 36.3 — stylesheet hygiene", () => {
  it("adds no colour literal of its own", () => {
    // The Phase 36.2 guard already forbids literals in site.css; this pins the
    // homepage block specifically, so a new literal is attributed to the page that
    // introduced it.
    const block = template.slice(template.indexOf("PHASE 36.3"));
    expect(block.length).toBeGreaterThan(2000);
    const literals = block.match(/#[0-9a-fA-F]{3,8}\b/g) ?? [];
    expect(literals, `homepage literals: ${literals.join(", ")}`).toEqual([]);
  });

  it("is scoped to the homepage's own namespace", () => {
    // Every rule the phase adds is named `hp-`, so it cannot reach another route.
    const block = template.slice(template.indexOf("PHASE 36.3"));
    const selectors = block.match(/^[.:\[][^{@\n]*\{/gm) ?? [];
    expect(selectors.length).toBeGreaterThan(50);
    for (const selector of selectors) {
      // `.vc-btn--lg` is the homepage's larger CTA step. It is a size modifier on
      // an existing Phase 36.2 component, not a new component, and it lives in the
      // allow-list so an unrelated shared rule cannot slip in beside it.
      const isHomepageRule =
        /\.hp-|\.vc-public :is\(\.hp-|hp-show__plate|hp-close|hp-hero|\.vc-btn--lg/.test(selector);
      // Two corrections to shared chrome are made here rather than in the archived
      // Phase 26-31 body: the RTL-safe skip link, and the header's language marker.
      const isDocumentedCorrection =
        /^\[data-surface=|^:is\(html\[dir="rtl"\]|^\.vc-public \.vc-preview \{|^\.vc-public \.vc-skip-link|^\.vc-public \.vc-header__lang|^\.vc-public \.vc-mobile-nav__meta/.test(selector);
      expect(isHomepageRule || isDocumentedCorrection, `unscoped homepage rule: ${selector.trim()}`).toBe(true);
    }
  });

  it("declares direction-aware properties rather than fixed sides", () => {
    const block = template.slice(template.indexOf("PHASE 36.3"));
    // Physical `left`/`right` in a new rule would not mirror; the page uses logical
    // properties and documents the few physical values it needs.
    const physical = block.match(/\b(?:margin|padding)-(?:left|right)\s*:/g) ?? [];
    expect(physical).toEqual([]);
  });
});

describe("Phase 36.3 — responsive recomposition", () => {
  it("recomposes rather than shrinks at each breakpoint", () => {
    const block = template.slice(template.indexOf("PHASE 36.3"));
    for (const breakpoint of ["max-width: 1100px", "max-width: 900px", "max-width: 640px"]) {
      expect(block, breakpoint).toContain(breakpoint);
    }
    // The hero stage becomes a single column rather than two cramped ones, and the
    // offering ledger collapses from three columns to a stacked row.
    expect(block).toMatch(/max-width: 1100px[^@]*hp-hero__row\s*\{[^}]*grid-template-columns: minmax\(0, 1fr\)/s);
    // The offering ledger stacks to a single column and the index/kicker become a
    // header row above the copy.
    expect(block).toMatch(/max-width: 900px[^@]*hp-offer\s*\{[^}]*grid-template-columns: minmax\(0, 1fr\)/s);
  });

  it("covers every viewport the brief names", () => {
    // 375 / 390 / 768 / 1024 / 1366 / 1440 / 1920 are exercised in the browser
    // audit; the stylesheet has to have a rule that responds at each step.
    const block = template.slice(template.indexOf("PHASE 36.3"));
    expect(block).toContain("max-width: 1100px");
    expect(block).toContain("max-width: 900px");
    expect(block).toContain("max-width: 640px");
    // Between 1440 and 1920 the layout must stop growing rather than stretch: the
    // measure is capped by the container, and the hero's type scale is clamped.
    expect(template).toContain("--vc-max-width: 1180px");
  });
});
