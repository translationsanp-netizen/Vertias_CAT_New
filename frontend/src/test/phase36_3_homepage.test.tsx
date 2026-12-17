import { cleanup, render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { isPublicPath } from "../public/content";

/**
 * Phase 41 homepage contract.
 *
 * The page has been rebuilt twice since this file was introduced. The properties have not changed:
 * one argument, real product evidence, no unverifiable claims, no hidden content, and a route that
 * works without JavaScript. The selectors now follow the Phase 41 "Institutional Signal" system.
 */

const css = () => readFileSync("src/public/phase41.css", "utf8");
const home = () => readFileSync("src/public/pages/HomePage.tsx", "utf8");

const renderHome = () => render(<PublicSite pathname="/" />);
afterEach(() => cleanup());

describe("Phase 41 — homepage narrative", () => {
  it("moves from the product to the record, then to the institution and the offer", () => {
    const { container } = renderHome();
    const order = Array.from(container.querySelectorAll("section"))
      .map((section) => {
        if (section.id === "language") return "language";
        if (section.classList.contains("p41-hero")) return "hero";
        if (section.id === "product-tour") return "tour";
        if (section.classList.contains("p41-control")) return "control";
        if (section.classList.contains("p41-delivery")) return "delivery";
        if (section.classList.contains("p41-audiences")) return "audiences";
        if (section.classList.contains("p41-beyond")) return "beyond";
        if (section.classList.contains("p41-evidence-band")) return "evidence";
        if (section.classList.contains("p41-offerings")) return "offerings";
        if (section.classList.contains("p41-resources-rail")) return "resources";
        if (section.classList.contains("p41-home__cta")) return "close";
        return "other";
      })
      .filter((value) => value !== "other");

    expect(order).toEqual([
      "hero", "tour", "control", "delivery", "audiences", "beyond", "evidence",
      "language", "offerings", "resources", "close",
    ]);
    expect(container.querySelectorAll("figure.vc-capture").length).toBeGreaterThanOrEqual(4);
  });

  it("uses several composition types rather than one card grid", () => {
    const { container } = renderHome();
    for (const selector of [
      ".p41-hero__stage",
      ".p41-mechanism",
      ".p41-tour",
      ".p41-control__grid",
      ".p41-delivery__chain",
      ".p41-audiences__grid",
      ".p41-beyond__grid",
      ".p41-evidence-band",
      ".p41-rtl-card",
      ".p41-offerings__grid",
      ".p41-resources-rail__grid",
    ]) {
      expect(container.querySelector(selector), selector).not.toBeNull();
    }
    // The retired equal-card homepage grids must not return.
    for (const gone of ["hp-offer__grid", "hp-rel__chain", "vc-card-grid"]) {
      expect(container.querySelector(`.${gone}`), gone).toBeNull();
    }
  });

  it("has one h1 and no skipped heading levels", () => {
    const { container } = renderHome();
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    const levels = Array.from(container.querySelectorAll("h1, h2, h3, h4")).map((node) =>
      Number(node.tagName[1]),
    );
    let previous = levels[0];
    for (const level of levels.slice(1)) {
      expect(level - previous, `heading jump ${previous}->${level}`).toBeLessThanOrEqual(1);
      previous = level;
    }
  });
});

describe("Phase 41 — honesty and evidence", () => {
  it("does not fabricate proof", () => {
    const { container } = renderHome();
    const text = (container.textContent ?? "")
      .replace(/No customer names[^.]*\./g, "")
      .replace(/No certifications[^.]*\./g, "");
    for (const banned of [
      /2,000\+/, /trusted by/i, /world'?s leading/i, /ISO ?27001/i, /SOC ?2/i,
      /certified by/i, /our customers/i, /case study/i, /testimonial/i,
      /\d+% (faster|cheaper|savings|cost reduction)/i, /\d+x (faster|improvement)/i,
    ]) {
      expect(text, String(banned)).not.toMatch(banned);
    }
    expect(container.textContent).toMatch(/No customer names[^.]*testimonials/i);
    expect(container.textContent).toMatch(/not a count of VeritasCAT users/i);
    expect(container.textContent).not.toMatch(/2,000/);
  });

  it("labels every capture as the running application on fictional data", () => {
    const { container } = renderHome();
    const figures = Array.from(container.querySelectorAll("figure.vc-capture"));
    expect(figures.length).toBeGreaterThan(0);
    for (const figure of figures) {
      const caption = figure.textContent ?? "";
      expect(caption).toMatch(/Screenshot of the running application/i);
      expect(caption).toMatch(/fictional demonstration data/i);
      expect(figure.querySelector("img")?.getAttribute("src")).toMatch(/^\/product\//);
    }
    expect(container.querySelectorAll(".vc-synthetic-note").length).toBe(0);
  });

  it("names capabilities that exist in the platform inventory", () => {
    const { container } = renderHome();
    const text = container.textContent ?? "";
    for (const label of ["Translation production", "Quality assurance", "Delivery integrity"]) {
      expect(text).toContain(label);
    }
  });

  it("contains no form or input, so nothing can fail silently", () => {
    const { container } = renderHome();
    expect(container.querySelector("form")).toBeNull();
    expect(container.querySelector("input, textarea, select")).toBeNull();
  });
});

describe("Phase 41 — routes and interaction", () => {
  it("links to public routes or real on-page anchors", () => {
    const { container } = renderHome();
    for (const link of Array.from(container.querySelectorAll<HTMLAnchorElement>("a[href]"))) {
      const href = link.getAttribute("href")!;
      if (href.startsWith("#")) {
        expect(container.querySelector(`[id="${href.slice(1)}"]`), href).not.toBeNull();
        continue;
      }
      const [route, fragment] = href.split("#");
      expect(isPublicPath(route) || route === "/login", href).toBe(true);
      if (fragment) expect(container.querySelector(`[id="${fragment}"]`), href).not.toBeNull();
    }
  });

  it("keeps the three routes a homepage must expose", () => {
    const { container } = renderHome();
    const hero = container.querySelector(".p41-hero")!;
    const hrefs = Array.from(hero.querySelectorAll("a")).map((a) => a.getAttribute("href"));
    expect(hrefs).toContain("/platform");
    expect(hrefs).toContain("/services");
    expect(hrefs).toContain("/verify");
    expect(hero.querySelector("figure.vc-capture img")).not.toBeNull();
  });

  it("prerenders the approved headline and the three offerings without JavaScript", () => {
    const html = renderToStaticMarkup(<PublicSite pathname="/" />);
    const container = document.createElement("div");
    container.innerHTML = html;
    const text = (container.textContent ?? "").replace(/\s+/g, " ");
    expect(text).toContain("Translation management, built for accountable delivery.");
    expect(text).toContain("Afghan Notary Public");
    expect(text).toContain("Translation Management Unit");
    expect(html).toContain('id="hp3-offerings-title"');
    expect(text).toContain("Software");
    expect(text).toContain("Managed services");
    expect(text).toContain("Enterprise engagement");
    expect(html).toContain('id="language"');
    expect(html).toContain("Primary navigation without JavaScript");
    expect(html).toMatch(/alt="The VeritasCAT CAT editor:[^"]*German translations/);
  });
});

describe("Phase 41 — typography, direction and motion", () => {
  it("uses the shared display scale and a wide measure", () => {
    const styles = css();
    expect(styles).toMatch(/--p41-max:\s*1360px/);
    expect(styles).toMatch(/--p41-reading:\s*760px/);
    expect(styles).toMatch(/\.p41-hero__title\s*\{[^}]*font-size:\s*clamp\(54px,\s*6.7vw,\s*92px\)/s);
    expect(styles).toMatch(/\.p41-h2\s*\{[^}]*font-size:\s*clamp\(35px,\s*4vw,\s*54px\)/s);
  });

  it("supports RTL and isolates a Latin identifier", () => {
    const { container } = renderHome();
    const rtl = container.querySelector(".hp2-lang__line--rtl")!;
    expect(rtl.getAttribute("dir")).toBe("rtl");
    expect(rtl.getAttribute("lang")).toBe("fa-AF");
    expect(rtl.querySelector("bdi[dir='ltr']")?.textContent).toContain("VeritasCAT");
    expect(css()).toContain("unicode-bidi: isolate");
  });

  it("never hides content behind motion and supports reduced motion", () => {
    const source = home();
    expect(source).not.toContain("data-reveal");
    const styles = css();
    expect(styles).toContain("prefers-reduced-motion: reduce");
    const motion = styles.slice(styles.indexOf("prefers-reduced-motion: no-preference"));
    expect(motion).not.toMatch(/opacity:\s*0/);
    expect(styles).not.toMatch(/visibility:\s*hidden/);
  });

  it("declares responsive breakpoints between the audited widths", () => {
    const widths = [1920, 1440, 768, 390, 375, 320];
    const breakpoints = Array.from(css().matchAll(/max-width:\s*(\d+)px/g)).map((m) => Number(m[1]));
    expect(new Set(breakpoints).size).toBeGreaterThanOrEqual(3);
    for (const bp of new Set(breakpoints)) expect(widths).not.toContain(bp);
  });
});
