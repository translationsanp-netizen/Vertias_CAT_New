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
  ["/platform", /integrated translation-production environment/i],
  ["/features/terminology", /Terminology that stays connected/i],
  ["/features/delivery-reporting", /Delivery evidence and operational visibility/i],
] as const;

describe("Phase 32 platform showcase", () => {
  it.each(routes)("renders and prerenders %s with metadata and one heading", (path, heading) => {
    window.history.replaceState(null, "", path);
    const { container, unmount } = render(<PublicSite pathname={path} />);
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(heading);
    expect(PAGE_METADATA.some((page) => page.path === path)).toBe(true);
    expect(headTagsFor(path).find((tag) => tag.tag === "title")?.content).toBeTruthy();
    unmount();
    const staticHtml = renderToStaticMarkup(<PublicSite pathname={path} />);
    expect(staticHtml).toMatch(heading);
    expect(staticHtml).toContain("Illustration");
  });

  it("covers eight areas and links to known routes and real page fragments", () => {
    const { container } = render(<PublicSite pathname="/platform" />);
    for (const id of ["workspace", "memory", "terminology", "workflow", "quality", "delivery", "security", "integrations"]) {
      expect(container.querySelector(`#${id}`), id).not.toBeNull();
    }
    for (const link of Array.from(container.querySelectorAll<HTMLAnchorElement>('main a[href]'))) {
      const href = link.getAttribute("href")!;
      if (href.startsWith("#")) expect(container.querySelector(href), href).not.toBeNull();
      else expect(isPublicPath(href) || href === "/login", href).toBe(true);
    }
  });

  it("does not make API calls for the overview, new pages, or public 404", () => {
    const fetch = vi.fn(); globalThis.fetch = fetch as typeof globalThis.fetch;
    for (const path of ["/platform", "/features/terminology", "/features/delivery-reporting", "/features/not-a-real-feature"]) {
      const { unmount } = render(<PublicSite pathname={path} />); unmount();
    }
    expect(fetch).not.toHaveBeenCalled();
    // Phase 36.5: `/` is the public homepage. Sign-in and the workspace remain the application's.
    expect(resolveExperience("/")).toBe("public");
    for (const path of ["/login", "/dashboard", "/projects"]) expect(resolveExperience(path)).toBe("app");
    expect(resolveExperience("/features/not-a-real-feature")).toBe("public");
    expect(headTagsFor("/features/not-a-real-feature").find((t) => t.attrs.name === "robots")?.content).toBe("noindex, nofollow");
  });

  it("supports keyboard access to the native explanation and preserves safe capability limits", async () => {
    const user = userEvent.setup();
    render(<PublicSite pathname="/platform" />);
    const summary = screen.getByText(/What is not implied by this overview/i);
    summary.focus(); expect(summary).toHaveFocus(); await user.click(summary);
    expect(summary.closest("details")).toHaveAttribute("open");
    expect(screen.getByText(/No certification, external connector/i)).toBeVisible();
    expect(screen.getByText(/not a catalogue of prebuilt connectors/i)).toBeVisible();
  });

  it("exposes the new pages in the public navigation and includes a labelled language-direction example", async () => {
    const user = userEvent.setup();
    render(<PublicSite pathname="/platform" />);
    expect(screen.getAllByRole("link", { name: "Terminology" }).some((link) => link.getAttribute("href") === "/features/terminology")).toBe(true);
    expect(screen.getAllByRole("link", { name: "Delivery & reporting" }).some((link) => link.getAttribute("href") === "/features/delivery-reporting")).toBe(true);
    const summary = screen.getByText("See a language-direction example");
    summary.focus(); expect(summary).toHaveFocus(); await user.click(summary);
    expect(summary.closest("details")).toHaveAttribute("open");
    expect(screen.getByText("سند منبع را بررسی کنید.")).toHaveAttribute("dir", "rtl");
    expect(screen.getByText(/Illustrative text only; not a live translation/i)).toBeVisible();
  });

  it("states configuration and scheduling limitations on the delivery page", () => {
    const { container } = render(<PublicSite pathname="/features/delivery-reporting" />);
    expect(within(container).getByText(/requires an externally configured scheduler/i)).toBeTruthy();
    expect(container.textContent).toMatch(/not a certification/i);
    expect(container.querySelector("form")).toBeNull();
  });

  it("keeps responsive layouts and reduced-motion rules explicit without hidden reveal states", () => {
    const css = readFileSync("src/public/site.css", "utf8");
    expect(css).toContain("max-width: 640px");
    expect(css).toContain("max-width: 900px");
    expect(css).toContain("prefers-reduced-motion: reduce");
    // `from { opacity: 0 }` inside a keyframe is the animation's first frame, not
    // a resting state; strip keyframe blocks and assert on real declarations.
    const declarations = css.replace(/@keyframes[\s\S]*?\n\}/g, "");
    expect(declarations).not.toMatch(/opacity\s*:\s*0(?:\s|;|})/);
  });
});
