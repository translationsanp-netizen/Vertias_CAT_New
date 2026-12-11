import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderToStaticMarkup } from "react-dom/server";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { PublicLink } from "../public/PublicShell";
import { isPublicPath, resolveExperience } from "../public/content";

afterEach(() => { cleanup(); window.history.replaceState(null, "", "/"); });

describe("Phase 31 homepage contract", () => {
  it("presents three distinct offerings and the institutional relationship without the unverified figure", () => {
    const { container } = render(<PublicSite pathname="/home" />);
    const offerings = container.querySelector("#offerings")!;
    expect(within(offerings as HTMLElement).getByRole("heading", { name: /VeritasCAT.*Platform/i })).toBeTruthy();
    expect(within(offerings as HTMLElement).getByRole("heading", { name: /Professional.*Services/i })).toBeTruthy();
    expect(within(offerings as HTMLElement).getByRole("heading", { name: /Integrated.*Solutions/i })).toBeTruthy();
    expect(container.textContent).toContain("Afghan Notary Public");
    expect(container.textContent).toContain("not a count of VeritasCAT users");
    expect(container.textContent).not.toMatch(/2,000\+/);
    expect(screen.getByText(/Service enquiries are not yet available/i)).toBeTruthy();
    expect(container.querySelector("form")).toBeNull();
  });

  it("uses existing routes and real homepage fragment targets for navigation", () => {
    const { container } = render(<PublicSite pathname="/home" />);
    for (const link of Array.from(container.querySelectorAll<HTMLAnchorElement>('a[href^="/"]'))) {
      const href = link.getAttribute("href")!;
      const [route, fragment] = href.split("#");
      expect(isPublicPath(route) || route === "/login", href).toBe(true);
      if (fragment) {
        expect(route).toBe("/home");
        expect(container.querySelector(`[id="${fragment}"]`), href).not.toBeNull();
      }
    }
    // Phase 36.5: the root is the public homepage; sign-in stays with the application.
    expect(resolveExperience("/")).toBe("public");
    expect(resolveExperience("/login")).toBe("app");
  });

  it("does not intercept native navigation to application routes or fragments", () => {
    const navigate = vi.fn();
    const { container } = render(<><PublicLink to="/login" onNavigate={navigate}>Sign in</PublicLink><PublicLink to="/home#managed-services" onNavigate={navigate}>Services</PublicLink></>);
    for (const link of Array.from(container.querySelectorAll("a"))) {
      // Suppress jsdom's default navigation after checking that the React handler has not cancelled it.
      document.addEventListener("click", (event) => { expect(event.defaultPrevented).toBe(false); event.preventDefault(); }, { once: true });
      link.click();
    }
    expect(navigate).not.toHaveBeenCalled();
  });

  it("keeps the service link operable in the mobile menu", async () => {
    const user = userEvent.setup();
    render(<PublicSite pathname="/home" />);
    await user.click(screen.getByTestId("mobile-menu-toggle"));
    const link = screen.getByTestId("mobile-nav-professional services");
    expect(link.getAttribute("href")).toBe("/services");
  });

  it("prerenders meaningful text and labelled illustrative interface without JavaScript", () => {
    const html = renderToStaticMarkup(<PublicSite pathname="/home" />);
    // The masked hero splits its headline into one clipped span per line, so the
    // prerendered markup carries the sentence in its *text*, not as a contiguous
    // HTML string. Assert the text, which is what survives into the static file
    // and what a crawler or screen reader reads.
    const container = document.createElement("div");
    container.innerHTML = html;
    expect((container.textContent ?? "").replace(/\s+/g, " ")).toContain("Language work, held to institutional standard.");
    /*
     * The 36.5 rebuild renamed the movements' anchors: the managed-services argument
     * is carried by the offerings and language movements rather than by a
     * `#managed-services` block of its own, so the assertion follows the anchors that
     * now exist instead of the ones that used to.
     */
    expect(html).toContain('id="offerings"');
    expect(html).toContain('id="platform-showcase"');
    expect(html).toContain('id="workflow"');
    // The interface must carry its own qualifier in the static markup.
    expect(html).toContain("Synthetic data · illustration");
    expect(html).toContain('role="img"');
    expect(html).toContain("Primary navigation without JavaScript");
  });

  it("includes reduced-motion rules without opacity-zero content reveals", () => {
    const css = readFileSync("src/public/site.css", "utf8");
    expect(css).toContain("prefers-reduced-motion: reduce");
    // `from { opacity: 0 }` inside a keyframe is the animation's first frame, not
    // a resting state; strip keyframe blocks and assert on real declarations.
    const declarations = css.replace(/@keyframes[\s\S]*?\n\}/g, "");
    expect(declarations).not.toMatch(/opacity\s*:\s*0(?:\s|;|})/);
  });
});
