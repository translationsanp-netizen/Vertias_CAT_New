import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { PAGE_METADATA, PRIMARY_NAV, PUBLIC_PATHS, isPublicPath } from "../public/content";

/**
 * Phase 39 — every navigable path must be a real page.
 *
 * This file exists because of a defect that shipped past a manual check. The rebuilt navigation
 * pointed at `/roles/translators` and `/solutions/institutions`; those pages were never written, so
 * the host returned the single-page-app fallback with status 200. `curl` reported 200 for every
 * route and the navigation looked complete, while two of its links led to the not-found page.
 *
 * Status codes cannot detect this class of fault — the fallback answers 200 for anything. The only
 * reliable test is against `PAGE_METADATA`, which is the same list the prerenderer walks, so a nav
 * entry with no page behind it fails here rather than in front of a reader.
 */

const collectNavTargets = (): string[] => {
  const targets: string[] = [];
  for (const item of PRIMARY_NAV) {
    targets.push(item.to);
    for (const child of item.children ?? []) targets.push(child.to);
  }
  return Array.from(new Set(targets));
};

describe("Phase 39 — navigation resolves to real pages", () => {
  it("has a page for every primary navigation target", () => {
    const missing = collectNavTargets().filter((path) => !isPublicPath(path));
    expect(missing, `navigation links with no page: ${missing.join(", ")}`).toEqual([]);
  });

  it("has metadata for every page, and no duplicate paths", () => {
    const paths = PAGE_METADATA.map((page) => page.path);
    expect(new Set(paths).size).toBe(paths.length);
    for (const page of PAGE_METADATA) {
      expect(page.title.length, page.path).toBeGreaterThan(10);
      expect(page.description.length, page.path).toBeGreaterThan(40);
    }
  });

  it("serves the approved Phase 39 routes, including verification", () => {
    for (const path of [
      "/",
      "/verify",
      "/platform",
      "/platform/translation-production",
      "/platform/review",
      "/platform/quality",
      "/platform/translation-memory",
      "/platform/terminology",
      "/platform/delivery",
      "/platform/reporting",
      "/platform/workflow",
      "/roles/translators",
      "/solutions/institutions",
    ]) {
      expect(isPublicPath(path), path).toBe(true);
    }
  });

  it("keeps the deployed site and the metadata list in step", () => {
    /*
     * The prerenderer writes one directory per metadata path. If the built site is present, check
     * that each claimed page actually produced a file: this is what catches the case where a route
     * exists in `PAGE_METADATA` but `renderPage` returns the not-found branch for it.
     */
    let built = true;
    try {
      readFileSync("dist/index.html");
    } catch {
      built = false;
    }
    if (!built) return;

    const missing: string[] = [];
    for (const path of PUBLIC_PATHS) {
      const file = path === "/" ? "dist/index.html" : `dist${path}/index.html`;
      try {
        const html = readFileSync(file, "utf8");
        /*
         * A soft 404 is the not-found page served under a normal status. The prerenderer gives it
         * the title "Page not found", so that title under a declared path means the path has no
         * page behind it — the failure this file exists to catch.
         */
        const title = html.match(/<title>([^<]*)<\/title>/)?.[1] ?? "";
        if (/page not found/i.test(title)) missing.push(`${path} (soft 404)`);
      } catch {
        missing.push(path);
      }
    }
    expect(missing, `declared but not prerendered: ${missing.join(", ")}`).toEqual([]);
  });
});
