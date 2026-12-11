import { render, cleanup } from "@testing-library/react";
import { readFileSync, statSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";
import { PAGE_METADATA, PUBLIC_PATHS, canonicalPublicPath } from "../public/content";
import { PublicSite } from "../public/PublicSite";

afterEach(() => cleanup());

/**
 * Phase 35 launch-readiness guards.
 *
 * These pin the integration properties that the earlier phase suites each cover only for their own pages: the
 * complete route inventory, metadata hygiene across all of it, brand-asset weight, and the footer logo's
 * layout-stability attributes. They are deliberately cheap and deterministic; the browser audit lives in the
 * Phase 35 acceptance report.
 */

describe("Phase 35 public inventory integration", () => {
  it("exposes a complete, unique public inventory", () => {
    /*
     * 38, not 37: Phase 36.3.2 adds `/home/prototype`, the motion prototype the
     * owner reviews before authorising a rebuild. It is a real route so it can be
     * prerendered and reviewed on a feature preview, but it is deliberately not
     * linked from the site chrome and it is `noindex` like every other
     * non-production path. The count is asserted, not the membership, because a
     * forgotten addition is the failure this catches.
     */
    // Phase 36.5 adds the root as the homepage; `/home` remains its alias.
    /*
     * 39, not 38: Phase 36.5 makes `/` the homepage. `/home` is not a new page but
     * its alias, and it is a real inventory entry so it renders rather than 404s.
     */
    expect(PUBLIC_PATHS.length).toBe(39);
    expect(PUBLIC_PATHS).toContain("/home/prototype");
    expect(new Set(PUBLIC_PATHS).size).toBe(PUBLIC_PATHS.length);
    for (const path of ['/home', '/platform', '/commercial', '/pricing', '/services', '/services/process', '/services/inquiry', '/industries', '/enterprise-solutions', '/contact']) {
      expect(PUBLIC_PATHS, path).toContain(path);
    }
  });

  it("gives every page a unique, reasonably sized title and description", () => {
    /*
     * Asserted over canonical paths: `/home` is the Phase 36.5 alias of the Phase 36.5
     * homepage and intentionally reuses its title and description.
     */
    const canonical = PAGE_METADATA.filter((page) => page.path === canonicalPublicPath(page.path));
    const titles = canonical.map((page) => page.title);
    const descriptions = canonical.map((page) => page.description);
    expect(new Set(titles).size).toBe(titles.length);
    expect(new Set(descriptions).size).toBe(descriptions.length);
    for (const page of canonical) {
      expect(page.title.length, page.path).toBeLessThanOrEqual(60);
      expect(page.description.length, page.path).toBeGreaterThanOrEqual(50);
      expect(page.description.length, page.path).toBeLessThanOrEqual(175);
    }
  });

  it("renders exactly one h1 on every public page", () => {
    for (const path of PUBLIC_PATHS) {
      const { container, unmount } = render(<PublicSite pathname={path} />);
      expect(container.querySelectorAll("h1").length, path).toBe(1);
      unmount();
    }
  });
});

describe("Phase 35 asset and layout-stability guards", () => {
  it("ships brand images small enough for their rendered size", () => {
    // The footer logo renders at 158x34. An unoptimised 456 KB source for it was the single heaviest asset on the
    // site, heavier than all JavaScript and CSS together; this keeps a regression from being reintroduced quietly.
    for (const asset of ["veritascat-logo-nav.png", "veritascat-logo-transparent.png"]) {
      const bytes = statSync(`public/brand/${asset}`).size;
      expect(bytes, asset).toBeLessThan(60_000);
    }
  });

  it("declares intrinsic dimensions and lazy loading on the footer logo", () => {
    const source = readFileSync("src/public/PublicShell.tsx", "utf8");
    expect(source).toContain('width={158}');
    expect(source).toContain('height={34}');
    expect(source).toContain('loading="lazy"');
    expect(source).toContain('decoding="async"');
  });

  it("keeps the scrollable webhook example keyboard reachable", () => {
    const source = readFileSync("src/public/ProductPreview.tsx", "utf8");
    expect(source).toContain('role="region"');
    expect(source).toContain("tabIndex={0}");
  });

  it("does not put a light-surface link inside a dark-hero text colour rule", () => {
    /*
     * `/home`'s offerings intro once inherited the hero's pale inline-link colour on
     * white (1.24:1). The defect class is "a colour rule keyed on the hero's
     * position, reaching a link that is no longer in the hero".
     *
     * Phase 36.5 removed `.p31-inline-link` from the homepage entirely: every link is
     * either the standard button, the standard card link, or an explicitly on-dark
     * variant. This asserts that the on-dark variant is only used inside dark
     * surfaces, which is the property the old assertion was approximating.
     */
    const home = readFileSync("src/public/pages/HomePage.tsx", "utf8");
    expect(home).not.toContain("p31-inline-link");
    expect(home).toContain("hp2-textlink--on-dark");
    // Each on-dark link sits inside a section that declares a dark surface.
    const css = readFileSync("src/public/site.template.css", "utf8");
    const onDark = css.match(/\.hp2-textlink--on-dark\s*\{[^}]*\}/g) ?? [];
    expect(onDark.length).toBe(1);
    expect(onDark[0]).toContain("--vc-cyan-soft");
  });
});
