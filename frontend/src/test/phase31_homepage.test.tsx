import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { PublicLink } from "../public/PublicShell";
import { isPublicPath, resolveExperience } from "../public/content";

afterEach(() => { cleanup(); window.history.replaceState(null, "", "/"); });

describe("Phase 39 homepage contract", () => {
  it("separates SaaS, managed human translation, and the integrated engagement", () => {
    const { container } = render(<PublicSite pathname="/" />);
    const offerings = container.querySelector(".hp3-offerings")!;
    expect(offerings).not.toBeNull();
    expect(offerings.querySelectorAll(".hp3-offering")).toHaveLength(3);
    expect(offerings.textContent).toContain("VeritasCAT");
    expect(offerings.textContent).toContain("TMU translation services");
    expect(offerings.textContent).toContain("Enterprise engagement");
    expect(container.textContent).toContain("Afghan Notary Public");
    expect(container.textContent).toContain("not a count of VeritasCAT users");
    expect(container.textContent).not.toMatch(/2,000\+?/);
    expect(container.querySelector("form")).toBeNull();
  });

  it("uses existing public routes and live fragment targets", () => {
    const { container } = render(<PublicSite pathname="/" />);
    for (const link of Array.from(container.querySelectorAll<HTMLAnchorElement>('a[href^="/"]'))) {
      const href = link.getAttribute("href")!;
      const [route, fragment] = href.split("#");
      expect(isPublicPath(route) || route === "/login", href).toBe(true);
      if (fragment) expect(container.querySelector(`[id="${fragment}"]`), href).not.toBeNull();
    }
    expect(resolveExperience("/")).toBe("public");
    expect(resolveExperience("/login")).toBe("app");
  });

  it("does not intercept native navigation to application routes or fragments", () => {
    const navigate = vi.fn();
    const { container } = render(<><PublicLink to="/login" onNavigate={navigate}>Sign in</PublicLink><PublicLink to="/#language" onNavigate={navigate}>Languages</PublicLink></>);
    for (const link of Array.from(container.querySelectorAll("a"))) {
      document.addEventListener("click", (event) => { expect(event.defaultPrevented).toBe(false); event.preventDefault(); }, { once: true });
      link.click();
    }
    expect(navigate).not.toHaveBeenCalled();
  });

  it("keeps managed services reachable from the mobile navigation", async () => {
    const user = userEvent.setup();
    render(<PublicSite pathname="/" />);
    await user.click(screen.getByTestId("mobile-menu-toggle"));
    const link = screen.getByTestId("mobile-nav-managed services");
    expect(link.getAttribute("href")).toBe("/services");
  });

  it("prerenders the approved headline, real product capture and distinct offerings", () => {
    const html = renderToStaticMarkup(<PublicSite pathname="/" />);
    const container = document.createElement("div");
    container.innerHTML = html;
    const text = (container.textContent ?? "").replace(/\s+/g, " ");
    expect(text).toContain("Translation management, built for accountable delivery.");
    expect(html).toContain('id="hp3-offerings-title"');
    expect(text).toContain("Software");
    expect(text).toContain("Managed services");
    expect(text).toContain("Enterprise engagement");
    expect(html).toContain('src="/product/c05-translation-workspace.png"');
    expect(html).toContain("Screenshot of the running application");
    expect(html).toContain("fictional demonstration data");
    expect(html).toContain('id="language"');
    expect(html).toContain("Primary navigation without JavaScript");
  });

  it("includes reduced-motion rules without opacity-zero content reveals", () => {
    const css = readFileSync("src/public/site.css", "utf8");
    expect(css).toContain("prefers-reduced-motion: reduce");
    const declarations = css.replace(/@keyframes[\s\S]*?\n\}/g, "");
    expect(declarations).not.toMatch(/opacity\s*:\s*0(?:\s|;|})/);
  });
});
