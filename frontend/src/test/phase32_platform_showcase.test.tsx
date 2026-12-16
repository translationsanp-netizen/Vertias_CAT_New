import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { PAGE_METADATA, isPublicPath, resolveExperience } from "../public/content";
import { headTagsFor } from "../public/seo";

const originalFetch = globalThis.fetch;
afterEach(() => { cleanup(); globalThis.fetch = originalFetch; vi.restoreAllMocks(); window.history.replaceState(null, "", "/"); });

const routes = [
  ["/platform", /One environment from the first segment to the signed delivery/i],
  ["/platform/terminology", /The standard that quality is measured against/i],
  ["/platform/delivery", /A package the recipient can verify/i],
] as const;

describe("Phase 39 platform showcase", () => {
  it.each(routes)("renders and prerenders %s with metadata and one heading", (path, heading) => {
    window.history.replaceState(null, "", path);
    const { container, unmount } = render(<PublicSite pathname={path} />);
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(heading);
    expect(PAGE_METADATA.some((page) => page.path === path)).toBe(true);
    expect(headTagsFor(path).find((tag) => tag.tag === "title")?.content).toBeTruthy();
    unmount();
    const staticHtml = renderToStaticMarkup(<PublicSite pathname={path} />);
    const staticText = staticHtml.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
    expect(staticText).toMatch(heading);
    expect(staticHtml).toContain("Screenshot of the running application");
    expect(staticHtml).toContain("fictional demonstration data");
  });

  it("indexes eight real capability routes and links only to known pages", () => {
    const { container } = render(<PublicSite pathname="/platform" />);
    const rows = container.querySelectorAll(".vc-caps-index__row");
    expect(rows).toHaveLength(8);
    for (const link of Array.from(container.querySelectorAll<HTMLAnchorElement>('main a[href]'))) {
      const href = link.getAttribute("href")!;
      if (href.startsWith("#")) expect(container.querySelector(href), href).not.toBeNull();
      else expect(isPublicPath(href) || href === "/login", href).toBe(true);
    }
    for (const path of ["/platform/translation-production", "/platform/review", "/platform/quality", "/platform/translation-memory", "/platform/terminology", "/platform/delivery", "/platform/reporting", "/platform/workflow"]) {
      expect(isPublicPath(path), path).toBe(true);
    }
  });

  it("does not make API calls for public product pages or unknown public routes", () => {
    const fetch = vi.fn(); globalThis.fetch = fetch as typeof globalThis.fetch;
    for (const path of ["/platform", "/platform/terminology", "/platform/delivery", "/platform/not-a-real-capability"]) {
      const { unmount } = render(<PublicSite pathname={path} />); unmount();
    }
    expect(fetch).not.toHaveBeenCalled();
    expect(resolveExperience("/")).toBe("public");
    for (const path of ["/login", "/dashboard", "/projects"]) expect(resolveExperience(path)).toBe("app");
    expect(resolveExperience("/platform/not-a-real-capability")).toBe("public");
    expect(headTagsFor("/platform/not-a-real-capability").find((t) => t.attrs.name === "robots")?.content).toBe("noindex, nofollow");
  });

  it("states limits plainly and does not turn unpopulated surfaces into proof", () => {
    const { container } = render(<PublicSite pathname="/platform" />);
    const text = container.textContent ?? "";
    expect(text).toMatch(/No comparison against other platforms/i);
    expect(text).toMatch(/demonstration data set/i);
    expect(text).toMatch(/does not populate them/i);
    expect(container.querySelector("form")).toBeNull();
  });

  it("exposes capability links in the Product menu and keeps the RTL example accessible", async () => {
    const user = userEvent.setup();
    render(<PublicSite pathname="/" />);
    const productTrigger = screen.getByTestId("nav-group-platform");
    productTrigger.focus();
    await user.keyboard("{Enter}");
    const menu = document.getElementById("nav-menu-platform")!;
    expect(within(menu).getByText("Terminology").closest("a")?.getAttribute("href")).toBe("/platform/terminology");
    expect(within(menu).getByText("Delivery integrity").closest("a")?.getAttribute("href")).toBe("/platform/delivery");
    const rtl = document.querySelector('.hp2-lang__line--rtl[dir="rtl"][lang="fa-AF"]');
    expect(rtl).not.toBeNull();
    expect(rtl?.querySelector('bdi[dir="ltr"]')?.textContent).toContain("VeritasCAT");
  });

  it("keeps responsive and reduced-motion behaviour explicit without hidden reveal states", () => {
    const css = readFileSync("src/public/site.css", "utf8");
    const homepageCss = readFileSync("src/public/product/homepage.css", "utf8");
    expect(css).toContain("prefers-reduced-motion: reduce");
    expect(homepageCss).toContain("max-width: 640px");
    expect(homepageCss).toContain("max-width: 900px");
    expect(homepageCss).toContain("max-width: 960px");
    expect(homepageCss).not.toContain("@keyframes");
    expect(homepageCss).not.toMatch(/visibility:\s*hidden/);
  });
});
