import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { INDUSTRIES, P33_METADATA, SERVICES } from "../public/phase33content";
import { isPublicPath, resolveExperience } from "../public/content";
import { headTagsFor } from "../public/seo";

const originalFetch = globalThis.fetch;
afterEach(() => { cleanup(); globalThis.fetch = originalFetch; vi.restoreAllMocks(); window.history.replaceState(null, "", "/"); });

describe("Phase 33 services and industry routes", () => {
  it.each(P33_METADATA)("renders, has metadata and prerenders $path", ({ path, title }) => {
    window.history.replaceState(null, "", path);
    const { container, unmount } = render(<PublicSite pathname={path} />);
    expect(container.querySelectorAll("h1")).toHaveLength(1);
    expect(isPublicPath(path)).toBe(true);
    expect(headTagsFor(path).find((tag) => tag.tag === "title")?.content).toBe(title);
    unmount();
    const html = renderToStaticMarkup(<PublicSite pathname={path} />);
    expect(html).toContain("<h1");
    expect(html).toContain("not yet available");
  });

  it("covers the six service types and eight sector perspectives", () => {
    expect(SERVICES).toHaveLength(6);
    expect(INDUSTRIES).toHaveLength(8);
    const { unmount } = render(<PublicSite pathname="/services" />);
    for (const item of SERVICES) expect(screen.getByRole("heading", { name: item.title })).toBeTruthy();
    unmount(); render(<PublicSite pathname="/industries" />);
    for (const item of INDUSTRIES) expect(screen.getByRole("heading", { name: item.title })).toBeTruthy();
  });

  it("uses only known internal routes and real fragments", () => {
    for (const { path } of P33_METADATA) {
      const { container, unmount } = render(<PublicSite pathname={path} />);
      for (const a of Array.from(container.querySelectorAll<HTMLAnchorElement>('a[href^="/"]'))) {
        const href = a.getAttribute("href")!;
        const [route] = href.split("#");
        expect(isPublicPath(route) || route === "/login", `${path}: ${href}`).toBe(true);
      }
      unmount();
    }
  });

  it("describes service capacity without publishing an unsupported network size", () => {
    const { container } = render(<PublicSite pathname="/services" />);
    expect(container.textContent).toMatch(/Roles, language pairs and availability are confirmed for each project/i);
    expect(container.textContent).toMatch(/no network size or standing capacity is claimed here/i);
    expect(container.textContent).toContain("Afghan Notary Public");
    expect(container.textContent).toContain("Translation Management Unit");
    expect(container.textContent).not.toMatch(/2,000|2,000\+/);
  });

  it("does not claim universal legal acceptance or confirmed capacity", () => {
    render(<PublicSite pathname="/services/certified-official" />);
    expect(screen.getByText(/Scope, authority and acceptance must be confirmed case by case/i)).toBeTruthy();
    expect(screen.getByText(/no accreditation or acceptance is claimed here/i)).toBeTruthy();
  });

  it("keeps inquiry explicitly disconnected without forms or submission", () => {
    const { container } = render(<PublicSite pathname="/services/inquiry" />);
    expect(container.textContent).toMatch(/does not accept files, contact details, messages or quote requests/i);
    expect(container.textContent).toMatch(/No form, submission, email, CRM or quotation system is active/i);
    expect(container.querySelector("form")).toBeNull();
    expect(container.querySelector('button[type="submit"]')).toBeNull();
  });

  it("describes all eight managed-project stages without presenting a universal process", () => {
    const { container } = render(<PublicSite pathname="/services/process" />);
    expect(container.querySelectorAll(".p33-journey li")).toHaveLength(8);
    expect(container.textContent).toMatch(/not a claim that each project follows an identical workflow/i);
    expect(container.textContent).toMatch(/revisions and follow-up are handled according to the agreed terms/i);
  });

  it("preserves app separation, public 404 and no public API calls", () => {
    const fetch = vi.fn(); globalThis.fetch = fetch as typeof globalThis.fetch;
    for (const { path } of P33_METADATA) { const { unmount } = render(<PublicSite pathname={path} />); unmount(); }
    render(<PublicSite pathname="/services/not-real" />);
    expect(screen.getByText(/That page does not exist/i)).toBeTruthy();
    expect(headTagsFor("/services/not-real").find((tag) => tag.attrs.name === "robots")?.content).toBe("noindex, nofollow");
    // Phase 36.5: `/` is the public homepage. Sign-in and the workspace remain the application's.
    expect(resolveExperience("/")).toBe("public");
    for (const path of ["/login", "/dashboard", "/projects"]) expect(resolveExperience(path)).toBe("app");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("provides operable keyboard mobile navigation to services", async () => {
    const user = userEvent.setup(); render(<PublicSite pathname="/home" />);
    const toggle = screen.getByTestId("mobile-menu-toggle"); toggle.focus(); await user.keyboard("{Enter}");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("mobile-nav-managed services")).toHaveAttribute("href", "/services");
    await user.keyboard("{Escape}"); expect(toggle).toHaveFocus();
  });

  it("provides responsive and reduced-motion rules without hiding content for animation", () => {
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
