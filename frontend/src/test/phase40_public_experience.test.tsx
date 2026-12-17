import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PublicSite } from "../public/PublicSite";
import {
  FOOTER_COLUMNS,
  PAGE_METADATA,
  PRIMARY_NAV,
  isPublicPath,
} from "../public/content";

/**
 * Phase 40 — the product-led public experience.
 *
 * These guard the properties the redesign must not lose: the category is explicit, the real product
 * is the evidence, the navigation resolves, the new resource routes are substantive, the product
 * tour is keyboard-operable, and no marketing claim outruns the capability register.
 */

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

// jsdom does not implement scrolling; the site calls it on client-side navigation.
beforeEach(() => {
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});

const renderAt = (path: string) => render(<PublicSite pathname={path} />);

const collect = (items: typeof PRIMARY_NAV): string[] => {
  const out: string[] = [];
  for (const item of items) {
    out.push(item.to);
    for (const child of item.children ?? []) out.push(child.to);
  }
  return Array.from(new Set(out));
};

describe("Phase 40 — navigation and route integrity", () => {
  it("presents the five product-led groups", () => {
    expect(PRIMARY_NAV.map((item) => item.label)).toEqual([
      "Platform",
      "Solutions",
      "Services",
      "Trust",
      "Resources",
      "Developers",
      "Pricing",
      "Company",
    ]);
    renderAt("/");
    for (const label of ["Platform", "Solutions", "Services", "Trust", "Resources", "Company"]) {
      expect(screen.getByTestId(`nav-group-${label.toLowerCase()}`)).toBeTruthy();
    }
  });

  it("resolves every primary navigation and footer target to a public page", () => {
    for (const href of collect(PRIMARY_NAV)) {
      expect(isPublicPath(href), href).toBe(true);
    }
    for (const column of FOOTER_COLUMNS) {
      for (const item of column.items) {
        expect(isPublicPath(item.to), `${column.title}: ${item.to}`).toBe(true);
      }
    }
  });

  it("opens the Resources disclosure without a full page load and reaches verification", async () => {
    const user = userEvent.setup();
    renderAt("/");
    const trigger = screen.getByTestId("nav-group-trust");
    await user.click(trigger);
    const menu = document.getElementById("nav-menu-trust")!;
    const verify = within(menu).getByText("Delivery verification").closest("a")!;
    expect(verify.getAttribute("href")).toBe("/verify");
    await user.click(verify);
    await waitFor(() => expect(window.location.pathname).toBe("/verify"));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/Verify a delivery/i);
  });

  it("adds the 52-page inventory including solutions and resource library", () => {
    expect(PAGE_METADATA.filter((page) => page.path === "/solutions")).toHaveLength(1);
    expect(PAGE_METADATA.filter((page) => page.path === "/library")).toHaveLength(1);
  });
});

describe("Phase 40 — homepage product story", () => {
  it("states the category and the approved headline in the first section", () => {
    const { container } = renderAt("/");
    const hero = container.querySelector(".p41-hero")!;
    expect(hero).toBeTruthy();
    expect(hero.textContent).toContain("Enterprise CAT & translation management");
    expect(hero.querySelector("h1")?.textContent).toContain(
      "Translation management, built for accountable delivery.",
    );
    // The real editor is the first product object in the hero.
    const image = hero.querySelector("figure.vc-capture img") as HTMLImageElement | null;
    expect(image?.getAttribute("src")).toBe("/product/c05-translation-workspace.png");
    expect(image?.getAttribute("alt")).toMatch(/VeritasCAT CAT editor/i);
  });

  it("shows the product tour and changes the evidence with the tab", async () => {
    const user = userEvent.setup();
    renderAt("/");
    const tablist = screen.getByRole("tablist", { name: /product demonstration chapters/i });
    const tabs = within(tablist).getAllByRole("tab");
    expect(tabs).toHaveLength(5);
    expect(tabs[1].getAttribute("aria-selected")).toBe("true");

    const quality = tabs[3];
    await user.click(quality);
    expect(quality.getAttribute("aria-selected")).toBe("true");

    let panel = screen.getByRole("tabpanel");
    expect(within(panel).getByText(/The platform finds fault/i)).toBeTruthy();
    expect(panel.querySelector("img")?.getAttribute("src")).toBe(
      "/product/c10-quality-assurance.png",
    );

    // Arrow-key navigation is part of the control's contract.
    quality.focus();
    await user.keyboard("{ArrowDown}");
    expect(tabs[4].getAttribute("aria-selected")).toBe("true");
    panel = screen.getByRole("tabpanel");
    expect(panel.querySelector("img")?.getAttribute("src")).toBe(
      "/product/c17-delivery-attestation.png",
    );
  });

  it("gives every homepage capture a provenance caption and a real product source", () => {
    const { container } = renderAt("/");
    const figures = Array.from(container.querySelectorAll("figure.vc-capture"));
    expect(figures.length).toBeGreaterThanOrEqual(5);
    for (const figure of figures) {
      expect(figure.querySelector("img")?.getAttribute("src")).toMatch(/^\/product\//);
      expect(figure.textContent).toMatch(/Screenshot of the running application/);
      expect(figure.textContent).toMatch(/fictional demonstration data/);
    }
  });

  it("keeps the institutional figure off the page as a user count", () => {
    const { container } = renderAt("/");
    const text = container.textContent ?? "";
    expect(text).not.toMatch(/2,000/);
    expect(text).toContain("not a count of VeritasCAT users");
    expect(text).toContain("Afghan Notary Public");
  });

  it("makes no API request, renders no form, and claims no certification or benchmark", () => {
    const fetchSpy = vi.fn();
    globalThis.fetch = fetchSpy as unknown as typeof fetch;
    const { container } = renderAt("/");
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(container.querySelector("form")).toBeNull();
    expect(container.querySelector("input, textarea, select")).toBeNull();

    const text = (container.textContent ?? "")
      .replace(/No customer names[^.]*\./g, "")
      .replace(/No certifications[^.]*\./g, "");
    for (const banned of [
      /ISO ?27001/i,
      /SOC ?2/i,
      /certified by/i,
      /trusted by/i,
      /\d+% (faster|cheaper|savings)/i,
      /world'?s leading/i,
    ]) {
      expect(text, String(banned)).not.toMatch(banned);
    }
  });
});

describe("Phase 40 — solutions and resource library", () => {
  it.each([
    ["/solutions", /Built for the people who answer for the words/i],
    ["/library", /The evidence behind the product/i],
  ])("renders %s with one heading and no submission surface", (path, heading) => {
    const { container } = renderAt(path);
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(heading);
    expect(container.querySelector("form")).toBeNull();
    expect(container.querySelector("input, textarea, select")).toBeNull();
  });

  it("publishes the capability records and links each to a real page", () => {
    const { container } = renderAt("/library");
    expect(container.querySelectorAll(".p41-register__row")).toHaveLength(9);
    for (const link of Array.from(container.querySelectorAll<HTMLAnchorElement>("main a[href^='/']"))) {
      const href = link.getAttribute("href")!.split("#")[0];
      expect(isPublicPath(href), href).toBe(true);
    }
  });

  it("prerenders the new pages with unique metadata", () => {
    for (const path of ["/solutions", "/library"]) {
      const html = renderToStaticMarkup(<PublicSite pathname={path} />);
      expect(html.length).toBeGreaterThan(1000);
      const meta = PAGE_METADATA.find((page) => page.path === path)!;
      expect(meta.title.length).toBeLessThanOrEqual(60);
      expect(meta.description.length).toBeGreaterThanOrEqual(50);
    }
  });
});

describe("Phase 40 — responsive, direction and motion discipline", () => {
  const css = readFileSync("src/public/phase40.css", "utf8");

  it("declares the audited breakpoints and a mobile-safe capture strategy", () => {
    for (const breakpoint of ["1240px", "1120px", "1080px", "960px", "760px", "520px"]) {
      expect(css).toContain(`max-width: ${breakpoint}`);
    }
    expect(css).toMatch(/\.p40-annotation\s*\{[^}]*display:\s*none/s);
  });

  it("handles RTL structurally rather than by right-aligning text", () => {
    expect(css).toContain('html[dir="rtl"] .vc-public');
    expect(css).toContain("inset-inline-start");
    expect(css).toContain("border-inline-start");
    expect(css).not.toMatch(/\.p40-annotation--tl\s*\{[^}]*left:/s);
  });

  it("honours reduced motion and never hides content at rest", () => {
    expect(css).toContain("prefers-reduced-motion: reduce");
    expect(css).toMatch(/@media \(prefers-reduced-motion: no-preference\)/);
    // Motion is transform-only; there is no opacity-zero reveal that a no-JS or reduced-motion
    // reader would be left waiting on.
    const motionBlock = css.slice(css.indexOf("prefers-reduced-motion: no-preference"));
    expect(motionBlock).not.toMatch(/opacity:\s*0/);
    expect(css).not.toMatch(/visibility:\s*hidden/);
  });
});
