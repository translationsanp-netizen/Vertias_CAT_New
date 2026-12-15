import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { COMMERCIAL_LINES, P34_METADATA, QUOTATION_FACTORS, QUOTATION_SEQUENCE } from "../public/phase34content";
import { PAGE_METADATA, canonicalPublicPath, isPublicPath, resolveExperience } from "../public/content";
import { headTagsFor } from "../public/seo";

const originalFetch = globalThis.fetch;
afterEach(() => {
  cleanup();
  globalThis.fetch = originalFetch;
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

const renderAt = (path: string) => {
  const result = render(<PublicSite pathname={path} />);
  return result;
};

describe("Phase 34 commercial routes", () => {
  it.each(P34_METADATA)("renders and prerenders $path with metadata", ({ path, title }) => {
    window.history.replaceState(null, "", path);
    const { container, unmount } = renderAt(path);
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    expect(isPublicPath(path)).toBe(true);
    expect(headTagsFor(path).find((tag) => tag.tag === "title")?.content).toBe(title);
    unmount();
    const html = renderToStaticMarkup(<PublicSite pathname={path} />);
    expect(html).toContain("<h1");
    expect(html).toContain("Commercial status");
  });

  it("keeps the commercial inventory inside the existing public metadata registry", () => {
    for (const { path } of P34_METADATA) {
      expect(PAGE_METADATA.some((page) => page.path === path)).toBe(true);
    }
    /*
     * `/home` is the homepage alias from Phase 36.5 and deliberately repeats the
     * homepage's title and description, so uniqueness is asserted over canonical
     * paths: no two DIFFERENT pages may collide.
     */
    const canonical = PAGE_METADATA.filter((page) => page.path === canonicalPublicPath(page.path));
    const titles = canonical.map((page) => page.title);
    expect(new Set(titles).size).toBe(titles.length);
    const descriptions = canonical.map((page) => page.description);
    expect(new Set(descriptions).size).toBe(descriptions.length);
    for (const title of titles) expect(title.length).toBeLessThanOrEqual(60);
    for (const description of descriptions) expect(description.length).toBeLessThanOrEqual(175);
  });

  it("links only to known routes from every commercial page", () => {
    for (const path of ["/commercial", "/pricing", "/services", "/services/process", "/enterprise-solutions", "/services/inquiry"]) {
      const { container, unmount } = renderAt(path);
      for (const a of Array.from(container.querySelectorAll<HTMLAnchorElement>('a[href^="/"]'))) {
        const href = a.getAttribute("href")!;
        expect(isPublicPath(href.split("#")[0]) || href === "/login", `${path}: ${href}`).toBe(true);
      }
      unmount();
    }
  });
});

describe("Phase 34 commercial content", () => {
  it("describes three distinct offerings with a customer, a deliverable and a sequence", () => {
    expect(COMMERCIAL_LINES).toHaveLength(3);
    renderAt("/commercial");
    for (const line of COMMERCIAL_LINES) {
      expect(screen.getAllByText(line.title).length).toBeGreaterThan(0);
      expect(line.customer.length).toBeGreaterThan(1);
      expect(line.receives.length).toBeGreaterThan(1);
      expect(line.sequence.length).toBeGreaterThan(3);
    }
    for (const heading of [/Who it is for/i, /What the customer receives/i, /An outline engagement sequence/i]) {
      expect(screen.getAllByText(heading).length).toBeGreaterThan(0);
    }
  });

  it("states the institutional relationship without merging the offerings", () => {
    const { container } = renderAt("/commercial");
    const text = container.textContent ?? "";
    expect(text).toMatch(/Afghan Notary Public \(ANP\)[\s\S]*institutional foundation/i);
    expect(text).toMatch(/Translation Management Unit \(TMU\)/);
    expect(text).toMatch(/A software subscription is not a service contract/i);
    expect(text).toContain("Comparison of the three VeritasCAT commercial offerings");
  });

  it("publishes no price, currency, trial or discount claim", () => {
    for (const path of ["/commercial", "/pricing", "/services/process", "/enterprise-solutions", "/services"]) {
      const { container, unmount } = renderAt(path);
      const text = container.textContent ?? "";
      expect(text, path).not.toMatch(/[$€£¥]\s?\d/);
      expect(text, path).not.toMatch(/\bper (word|page|seat|user|month|hour)\b/i);
      // Disclaimers may name a trial or discount in order to deny it; what must not appear is an offer of one.
      expect(text, path).not.toMatch(/(start|begin|claim|get)\s+(a\s+)?(free\s+)?trial/i);
      expect(text, path).not.toMatch(/\d+\s?%\s?off|save\s+\d|money[- ]back/i);
      expect(text, path).not.toMatch(/\b(start|subscribe|buy|purchase) now\b/i);
      unmount();
    }
  });

  it("keeps pricing transparent about what is not published", () => {
    const { container } = renderAt("/pricing");
    const text = container.textContent ?? "";
    expect(text).toMatch(/there is no online purchase, payment, trial or subscription activation/i);
    expect(text).toMatch(/Expressed through a combination of user scope and operating requirements|combination of user scope/i);
    for (const item of [
      "Subscription prices, plan names and entitlements",
      "The contracting entity or entities for each offering",
      "TMU's channel position",
    ]) {
      expect(text).toContain(item);
    }
    // Plan levels are described as considerations, never as approved plan names or tiers with prices.
    expect(container.querySelectorAll(".p34-level")).toHaveLength(3);
    expect(text).toMatch(/not approved plan names/i);
  });

  it("explains the managed commercial journey and its quotation factors", () => {
    const { container } = renderAt("/services/process");
    expect(container.querySelectorAll(".p34-flow li")).toHaveLength(QUOTATION_SEQUENCE.length);
    expect(container.querySelectorAll(".p34-factor")).toHaveLength(QUOTATION_FACTORS.length);
    const text = container.textContent ?? "";
    for (const factor of ["Language pair", "Subject matter and complexity", "Delivery schedule", "File formats and project requirements"]) {
      expect(text).toContain(factor);
    }
    expect(text).toMatch(/jurisdiction-specific/i);
    expect(text).toMatch(/no rate, minimum or turnaround is published in advance/i);
  });

  it("distinguishes software subscription from managed project cost in integrated engagements", () => {
    const { container } = renderAt("/enterprise-solutions");
    const text = container.textContent ?? "";
    expect(text).toMatch(/Separate economics, one relationship/i);
    expect(text).toMatch(/not every deployment or integration model is currently offered/i);
    expect(text).toMatch(/contracting entity[\s\S]*remain owner decisions/i);
    expect(container.querySelectorAll(".p34-component")).toHaveLength(6);
  });

  it("keeps every conversion action informational and non-submitting", () => {
    const fetchSpy = vi.fn();
    globalThis.fetch = fetchSpy as unknown as typeof fetch;
    for (const path of ["/commercial", "/pricing", "/services", "/services/process", "/services/inquiry", "/enterprise-solutions", "/contact"]) {
      const { container, unmount } = renderAt(path);
      expect(container.querySelector("form"), path).toBeNull();
      expect(container.querySelector('input, textarea, select, button[type="submit"]'), path).toBeNull();
      unmount();
    }
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("exposes Product and Managed services as distinct navigation groups", async () => {
    const user = userEvent.setup();
    renderAt("/commercial");
    const product = screen.getByTestId("nav-group-product");
    product.focus();
    await user.keyboard("{Enter}");
    const productMenu = document.getElementById("nav-menu-product")!;
    expect(within(productMenu).getByText("Platform overview").closest("a")?.getAttribute("href")).toBe("/platform");

    const services = screen.getByTestId("nav-group-managed services");
    services.focus();
    await user.keyboard("{Enter}");
    const servicesMenu = document.getElementById("nav-menu-managed services")!;
    expect(within(servicesMenu).getByText("TMU translation services").closest("a")?.getAttribute("href")).toBe("/services");
    expect(screen.getByTestId("mobile-nav-managed services").getAttribute("href")).toBe("/services");
  });

  it("reaches integrated enterprise solutions from navigation by keyboard", async () => {
    const user = userEvent.setup();
    renderAt("/home");
    const trigger = screen.getByTestId("nav-group-managed services");
    trigger.focus();
    await user.keyboard("{Enter}");
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    const menu = document.getElementById("nav-menu-managed services")!;
    const integrated = within(menu).getByText("Integrated enterprise solutions").closest("a")!;
    expect(integrated.getAttribute("href")).toBe("/enterprise-solutions");
    await user.click(integrated);
    expect(window.location.pathname).toBe("/enterprise-solutions");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toMatch(/Technology and human expertise/i);
  });

  it("preserves the application boundary and public 404 for unknown commercial paths", () => {
    renderAt("/pricing/does-not-exist");
    expect(screen.getByText(/That page does not exist/i)).toBeTruthy();
    // Phase 36.5: `/` is the public homepage; the rest stay with the application.
    expect(resolveExperience("/")).toBe("public");
    for (const path of ["/login", "/dashboard", "/projects", "/home/anything"]) {
      expect(resolveExperience(path), path).toBe("app");
    }
    expect(resolveExperience("/commercial")).toBe("public");
    expect(resolveExperience("/pricing")).toBe("public");
  });

  it("renders the comparison as a real table with a caption and header cells", () => {
    const { container } = renderAt("/commercial");
    const table = container.querySelector("table.p34-table")!;
    expect(within(table as HTMLElement).getByText(/Comparison of the three VeritasCAT commercial offerings/i)).toBeTruthy();
    expect(table.querySelectorAll("thead th")).toHaveLength(4);
    expect(table.querySelectorAll("tbody th[scope='row']").length).toBeGreaterThan(4);
    expect(table.querySelectorAll("caption")).toHaveLength(1);
  });

  it("keeps commercial styling responsive and motion-safe", () => {
    const css = readFileSync("src/public/site.css", "utf8");
    // The 1000px breakpoint belonged to the Phase 34 commercial modules and left
    // with them. The properties being protected are: the stylesheet responds at
    // the viewports the site is reviewed at, respects reduced motion, never hides
    // content behind an opacity gate, and loads no background image.
    expect(css).toContain("max-width: 1100px");
    expect(css).toContain("max-width: 900px");
    expect(css).toContain("max-width: 640px");
    expect(css).toContain("prefers-reduced-motion: reduce");
    // `from { opacity: 0 }` inside a keyframe is the animation's first frame, not
    // a resting state; strip keyframe blocks and assert on real declarations.
    const declarations = css.replace(/@keyframes[\s\S]*?\n\}/g, "");
    expect(declarations).not.toMatch(/opacity\s*:\s*0(?:\s|;|})/);
    // `url()` is still legitimate for the SVG gradient references the homepage's
    // network field uses; what must never appear is an external asset request.
    expect(css).not.toMatch(/url\(\s*["']?(?:https?:)?\/\//);
  });
});
