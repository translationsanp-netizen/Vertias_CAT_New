import { render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { PublicSite } from "../public/PublicSite";
import { PAGE_METADATA, PUBLIC_PATHS } from "../public/content";
import { headTagsFor, robotsDirective } from "../public/seo";

const FRONTEND = path.resolve(__dirname, "../..");
const read = (rel: string) => readFileSync(path.join(FRONTEND, rel), "utf8");

/**
 * Phase 27 — launch readiness.
 *
 * Each case here locks a defect that was found by auditing the built site in a real browser, so the same defect
 * cannot return silently. The contrast case is deliberately a property of the stylesheet rather than a pixel check:
 * jsdom does not compute cascade or colour, so the meaningful assertion is that the tokens meet the ratio and that
 * the rules keying text colour exist at all.
 */

// ── WCAG relative luminance / contrast, so the numbers are checked rather than assumed ────────────────
const srgb = (v: number) => {
  const c = v / 255;
  return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
};
const luminance = (hex: string) => {
  const h = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  return 0.2126 * srgb(r) + 0.7152 * srgb(g) + 0.0722 * srgb(b);
};
const contrast = (a: string, b: string) => {
  const [l1, l2] = [luminance(a), luminance(b)];
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
};

const tokenValue = (css: string, token: string): string => {
  const match = css.match(new RegExp(`--${token}:\\s*(#[0-9a-fA-F]{6})`));
  if (!match) throw new Error(`token --${token} not found in site.css`);
  return match[1];
};

describe("Phase 27 colour contrast", () => {
  const css = read("src/public/site.css");
  const WHITE = "#ffffff";
  const SUBTLE = "#f1f5f9";
  const NAVY = "#183852";

  // These four were measured failing in a browser before the phase: muted text was 4.08:1 on white and 3.72:1 on the
  // subtle surface, and the cyan used for eyebrows was 3.41:1 on white. Body-size text needs 4.5:1.
  it("keeps muted text legible on both light surfaces", () => {
    const muted = tokenValue(css, "vc-text-muted");
    expect(contrast(muted, WHITE)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(muted, SUBTLE)).toBeGreaterThanOrEqual(4.5);
  });

  it("keeps the accent used for small labels legible on white", () => {
    const accent = tokenValue(css, "vc-cyan-deep");
    expect(contrast(accent, WHITE)).toBeGreaterThanOrEqual(4.5);
  });

  it("keeps secondary text legible on the navy surface", () => {
    const onDark = tokenValue(css, "vc-text-on-dark-secondary");
    expect(contrast(onDark, NAVY)).toBeGreaterThanOrEqual(4.5);
    const eyebrow = tokenValue(css, "vc-cyan");
    expect(contrast(eyebrow, NAVY)).toBeGreaterThanOrEqual(4.5);
  });

  it("keeps the focus ring visible on light and dark surfaces", () => {
    const outer = tokenValue(css, "vc-focus-ring-outer");
    const inner = tokenValue(css, "vc-focus-ring-inner");
    // A keyboard user has to be able to see where focus is: the ring is drawn as two colours so at least one
    // contrasts with whatever is behind it.
    expect(Math.max(contrast(outer, WHITE), contrast(inner, WHITE))).toBeGreaterThanOrEqual(3);
    expect(Math.max(contrast(outer, NAVY), contrast(inner, NAVY))).toBeGreaterThanOrEqual(3);
  });
});

describe("Phase 27 dark-surface text cascade", () => {
  const css = read("src/public/site.css");

  // Only `.vc-section--navy` used to carry light-on-dark rules, so the hero, the dark pathway card and the closing CTA
  // rendered dark body text and dark eyebrows on navy (1.9:1 and 2.2:1). The rules now key off `data-surface`.
  it("keys light-on-dark text off a surface attribute rather than one class name", () => {
    expect(css).toContain('[data-surface="dark"]');
    expect(css).toContain('[data-surface="dark"] .vc-eyebrow');
  });

  it("stops the dark-surface rules at a nested light panel", () => {
    // The synthetic previews paint their own light background inside navy sections; without the boundary they
    // inherited #b7cbd9 text on white at 1.5:1.
    expect(css).toContain('[data-surface="light"] *');
  });

  it("declares the attribute on every navy surface that exists, and on nothing else", () => {
    // The homepage is where the navy surfaces are (hero, dark pathway card, closing CTA). Every one of them must
    // carry the attribute, or it silently renders dark-on-dark again.
    const { container, unmount } = render(<PublicSite pathname="/home" />);
    const dark = Array.from(container.querySelectorAll('[data-surface="dark"]'));
    // Hero, dark pathway card, one navy section, closing CTA. Asserted by role rather than by count so adding a
    // navy block is allowed as long as it declares itself.
    // Phase 36.3.1 rebuilt the homepage, so the navy surfaces are the homepage's
    // own blocks rather than the Phase 31 modules. What this case is protecting has
    // not changed: every navy surface declares itself, so the dark-surface text
    // rules apply, and nothing that is *not* navy claims to be.
    // Phase 36.4 added a second navy surface on purpose: the Platform offering is a
    // deep-navy panel, so it must declare itself like every other navy block or its
    // text falls back to the light-ground cascade.
    /*
     * Phase 36.5 rebuilt the homepage as seven movements, so the navy surfaces are
     * its own blocks. What this case protects has not changed: every navy surface
     * declares itself so the dark-surface text rules apply, and nothing that is not
     * navy claims to be. The workflow band is included because it carries its
     * artwork and must therefore own a dark text surface too.
     */
    const NAVY = ["hp2-hero", "hp2-plat", "hp2-flow", "hp2-close", "hp2-offer--platform", "hp2-offer--integrated"];
    const roles = dark.map((n) => {
      const c = n.className || "";
      const match = NAVY.find((name) => c.split(/\s+/).includes(name));
      return match ?? `unknown:${c}`;
    });
    expect(roles.sort()).toEqual([...NAVY].sort());
    for (const node of dark) {
      const cls = node.className || "";
      const isNavy = NAVY.some((name) => cls.split(/\s+/).includes(name));
      expect(isNavy, `unexpected dark surface "${cls}"`).toBe(true);
      // Every navy surface on this page is a `<section>`: a `<div>` here would
      // mean a decorative wrapper was given a text surface it does not own.
      expect(node.tagName).toBe("SECTION");
    }
    unmount();
  });

  it("does not mark light pages as dark surfaces", () => {
    // A page whose header is the light `.vc-page-head` must not claim a dark surface: the rule would flip its text
    // to near-white on a near-white background.
    for (const route of ["/platform", "/security", "/contact", "/about", "/integrations"]) {
      const { container, unmount } = render(<PublicSite pathname={route} />);
      expect(container.querySelectorAll('[data-surface="dark"]').length, route).toBe(0);
      unmount();
    }
  });

  it("marks every synthetic preview as a light panel", () => {
    // The previews sit inside navy sections; the boundary is what keeps their text dark-on-light.
    const { container, unmount } = render(<PublicSite pathname="/home" />);
    const frames = Array.from(container.querySelectorAll(".vc-preview"));
    expect(frames.length).toBeGreaterThan(0);
    for (const frame of frames) {
      expect(frame.getAttribute("data-surface")).toBe("light");
      expect(frame.getAttribute("role")).toBe("img");
      expect(frame.getAttribute("aria-label")).toBeTruthy();
      expect(frame.textContent).toMatch(/Synthetic|Illustrative/);
    }
    unmount();
  });
});

describe("Phase 27 not-found document", () => {
  // A static host that has no matching file serves `404.html`. Without it, an unknown path fell through to the
  // application shell, which redirects an unauthenticated visitor to a sign-in form unrelated to the link they
  // followed — so a broken marketing link ended at a login page.
  it("renders the site's own 404 page, not the application, for an arbitrary path", () => {
    const { container, unmount } = render(<PublicSite pathname="/404" />);
    expect(container.querySelector("h1")?.textContent).toMatch(/does not exist/i);
    expect(container.querySelector('[data-testid="public-header"]')).not.toBeNull();
    unmount();
  });

  it("generates 404.html during the build and marks it as such", () => {
    const script = read("scripts/prerender-public.mjs");
    expect(script).toContain('path.join(DIST, "404.html")');
    // The marker is what stops the bundle from handing this document to the application.
    expect(script).toContain("data-not-found");
  });

  it("keeps the not-found marker out of every real route document", () => {
    const script = read("scripts/prerender-public.mjs");
    // The marker is injected only into the 404 output, by a replace on that one string.
    const markerUses = script.split("data-not-found").length - 1;
    expect(markerUses).toBe(1);
  });
});

describe("Phase 27 bundle split", () => {
  // The public site and the authenticated application share one build. Before this phase a static `import { App }`
  // meant every marketing page downloaded the whole product: ~999 kB of JavaScript for pages that need ~232 kB.
  const main = read("src/main.tsx");

  it("imports the application dynamically so public pages never fetch it", () => {
    expect(main).not.toMatch(/^import\s+\{\s*App\s*\}\s+from/m);
    expect(main).toMatch(/import\(\s*"\.\/App"\s*\)/);
  });

  it("still routes the application and the public site from one decision", () => {
    expect(main).toContain("resolveExperience(pathname)");
    expect(main).toContain('experience === "public"');
  });

  it("splits React into a stable vendor chunk", () => {
    const config = read("vite.config.ts");
    expect(config).toContain("manualChunks");
    expect(config).toContain("react-vendor");
  });

  it("preloads the application chunk from the application document only", () => {
    // Lazy-loading `App` means the application chunk is discovered only after the entry module parses, so a
    // signed-in visitor pays a second round trip. A build plugin declares it in `index.html` — the application's own
    // document — which restores the parallel fetch. It must not reach a public page, where it would re-download
    // ~785 kB that page will never execute, silently undoing the split while passing a naive `<script>` byte count,
    // because a preload is not a `<script>`.
    const config = read("vite.config.ts");
    const prerender = read("scripts/prerender-public.mjs");

    // Declared in the build, not in a post-build script: the Phase 24 suite builds with a bare `vite build`, and a
    // mechanism that only ran under `npm run build` left that build without the link.
    expect(config).toContain("modulepreload");
    expect(config).toContain("isDynamicEntry");
    expect(config).toMatch(/enforce:\s*"post"/);

    // Removed from every public document, by a marker rather than by matching a hashed filename.
    expect(config).toContain("data-application-preload");
    expect(prerender).toContain("data-application-preload");
  });

  it("does not lazy-load the public site behind a chunk that a crawler cannot see", () => {
    // The public pages are prerendered, but hydrating them must not need a second round trip: PublicSite stays a
    // static import so the markup and the client agree immediately.
    expect(main).toMatch(/^import \{ PublicSite \} from/m);
  });
});

describe("Phase 27 static-host contract", () => {
  const vercel = JSON.parse(read("vercel.json"));

  it("keeps the bare root out of the rewrite rules", () => {
    /*
     * Phase 36.5 moved the root to the public homepage. Vercel checks the filesystem before rewrites, so `/` is
     * served by `dist/index.html` - which the prerenderer writes as the homepage - and not by any rule. A rule
     * claiming `/` would be dead at best and wrong at worst, so its absence is the assertion.
     */
    expect(vercel.rewrites.some((r: { source: string }) => r.source === "/")).toBe(false);
  });

  it("keeps every application route on the shell and every document out of it", () => {
    // The application shell is `app.html` (Phase 36.5). Rewriting to `index.html` would serve marketing markup.
    const rule = vercel.rewrites.find((r: { destination: string }) => r.destination === "/app.html");
    expect(rule).toBeDefined();
    const re = new RegExp(`^${rule.source}$`);
    /*
     * `/` is excluded deliberately. Since Phase 36.5 the root is the homepage document on disk, so it must NOT be on
     * the fallback; every other public page (prerendered to its own directory) and every application route is.
     */
    for (const p of [...PUBLIC_PATHS.filter((path) => path !== "/"), "/login", "/dashboard", "/projects/x", "/admin"]) {
      expect(re.test(p), `not covered by the fallback: ${p}`).toBe(true);
    }
    expect(re.test("/"), "the homepage document must not be rewritten onto the app shell").toBe(false);
    // Build output and both root documents must never be rewritten onto the shell.
    for (const p of ["/assets/index-abc.js", "/favicon.ico", "/app.html", "/home.html", "/index.html"]) {
      expect(re.test(p), `incorrectly rewritten: ${p}`).toBe(false);
    }
  });

  it("keeps trailing slashes normalised so a directory URL cannot diverge", () => {
    expect(vercel.trailingSlash).toBe(false);
  });
});

describe("Phase 27 preview, staging and production are distinguishable", () => {
  it("keeps indexing fail-closed unless both the origin and the approval flag are set", () => {
    const seo = read("src/public/seo.ts");
    expect(seo).toMatch(/ALLOW_INDEXING\s*===\s*"true"\s*&&\s*SITE_ORIGIN\.length\s*>\s*0/);
  });

  it("documents the three environments", () => {
    const doc = read("docs/phase27/environments.md");
    for (const word of ["Preview", "Staging", "Production"]) {
      expect(doc, `environments.md does not describe ${word}`).toContain(word);
    }
  });
});

describe("Phase 27 a 404 is never indexable", () => {
  // Found while verifying the indexing-enabled build: `404.html` inherited `index, follow` and a canonical URL once
  // launch approval was switched on, which invites a crawler to treat a non-existent page as real.
  it("keeps the not-found document noindex regardless of the launch switch", () => {
    const tags = headTagsFor("/404");
    const robots = tags.find((t) => t.attrs.name === "robots");
    expect(robots?.content).toBe("noindex, nofollow");
  });

  it("gives the not-found document no canonical URL", () => {
    const tags = headTagsFor("/404");
    expect(tags.some((t) => t.attrs.rel === "canonical")).toBe(false);
  });

  it("still lets real pages index when the switch is enabled", () => {
    // In this build the switch is off, so the assertion is that a real route uses the same decision function as the
    // 404 and is not hard-coded to noindex.
    const tags = headTagsFor("/platform");
    const robots = tags.find((t) => t.attrs.name === "robots");
    expect(robots?.content).toBe(robotsDirective());
    expect(robotsDirective()).toMatch(/^(index, follow|noindex, nofollow)$/);
  });
});

describe("Phase 27 every advertised route is still prerenderable", () => {
  it("renders every route without throwing and with exactly one h1", () => {
    for (const page of PAGE_METADATA) {
      const { container, unmount } = render(<PublicSite pathname={page.path} />);
      expect(container.querySelectorAll("h1").length, page.path).toBe(1);
      unmount();
    }
  });
});
