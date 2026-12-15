import { cleanup, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PublicSite } from "../public/PublicSite";
import {
  PAGE_METADATA,
  PUBLIC_PATHS,
  SIGN_IN_PATH,
  canonicalPublicPath,
  isPublicPath,
  metadataFor,
  normalizePath,
  resolveExperience,
} from "../public/content";

/**
 * Phase 36.5 — the public domain launch.
 *
 * The phase's whole risk is concentrated in one sentence: `veritascat.com/` must open the marketing homepage, and
 * `/login` must still sign people in. Getting the root wrong in either direction is expensive — a prospect sees a
 * login form, or a signed-in user's deep link is served a storefront — and neither failure is visible in a unit test
 * that only renders a component. So these cases test the *decisions* the entry point and the host configuration make,
 * plus the two documents the build emits.
 *
 * The seven properties the phase owner asked for are covered here by name:
 *   1. `/` renders the public homepage without mounting `AuthProvider`      → "the root experience"
 *   2. `/` makes no `/api/v1/auth/me` request                               → "the root experience"
 *   3. `/login` displays the login experience                               → "the sign-in entry point"
 *   4. `/dashboard` remains protected                                       → "the sign-in entry point"
 *   5. authenticated deep links still work                                  → "deep links and the SSO handoff"
 *   6. SSO callbacks and handoffs are unchanged                             → "deep links and the SSO handoff"
 *   7. public routes never initialise authenticated application code        → "no application code on a public route"
 */

const FRONTEND = path.resolve(__dirname, "../..");
const read = (rel: string) => readFileSync(path.join(FRONTEND, rel), "utf8");

/** The homepage heading, asserted on the rendered markup rather than on a component name. */
const HOMEPAGE_HEADING = /Translation management, built for accountable delivery\./;

const renderAt = (pathname: string) => render(<PublicSite pathname={pathname} />);

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  vi.restoreAllMocks();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

// ══════════════════════════════════════════════════════════════════════════════
// 1 + 2. The root is the homepage, and nothing about authentication runs on it
// ══════════════════════════════════════════════════════════════════════════════

describe("Phase 36.5 the root experience", () => {
  it("routes the bare root to the public site, not to the application", () => {
    expect(resolveExperience("/")).toBe("public");
    expect(isPublicPath("/")).toBe(true);
    // `normalizePath` is what `main.tsx` calls before it decides which root to mount, so the decision is asserted
    // through the same function the browser uses.
    expect(resolveExperience(normalizePath("/"))).toBe("public");
  });

  it("renders the homepage heading at `/`", () => {
    renderAt("/");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(HOMEPAGE_HEADING);
  });

  it("does not mount an auth provider or request the session on the homepage", () => {
    /*
     * The homepage is rendered through `PublicSite`, which is the component `main.tsx` mounts for a public route.
     * `AuthProvider` calls `/api/v1/auth/me` in an effect as soon as it mounts, so "no protected request" and "no
     * provider" are the same assertion observed from two directions: nothing is fetched at all, and the provider
     * context is absent from the tree.
     */
    const fetchSpy = vi.fn();
    globalThis.fetch = fetchSpy as unknown as typeof fetch;

    const { container } = renderAt("/");

    expect(fetchSpy).not.toHaveBeenCalled();
    // `data-auth-experience` is the marker the public shell puts on every page it owns; the application never
    // renders the public shell, and the public shell never renders the application's auth screen.
    expect(container.querySelector(".auth-loading-screen")).toBeNull();
    expect(screen.queryByText(/Validating authenticated workspace session/i)).toBeNull();
  });

  it("keeps the entry point's routing decision outside the application bundle", () => {
    /*
     * `main.tsx` must decide BEFORE importing `App`, because importing it is what pulls in `AuthProvider`. A dynamic
     * import keeps the application in its own chunk; a static one would ship it to every marketing visitor and mount
     * it on the homepage, which is the defect this phase exists to prevent.
     */
    const main = read("src/main.tsx");
    expect(main).toMatch(/import \{[^}]*resolveExperience[^}]*\} from "\.\/public\/content"/);
    expect(main).toMatch(/void import\("\.\/App"\)/);
    // The application module is never imported statically.
    expect(main).not.toMatch(/^import \{[^}]*\bApp\b[^}]*\} from "\.\/App"/m);
    // And the branch that mounts the public site must come first, keyed on the resolved experience.
    expect(main).toMatch(/if \(experience === "public"\)/);
  });
});

// ══════════════════════════════════════════════════════════════════════════════
// 3 + 4. Sign-in still signs in; the workspace is still protected
// ══════════════════════════════════════════════════════════════════════════════

describe("Phase 36.5 the sign-in entry point", () => {
  it("keeps `/login` in the application experience", () => {
    expect(SIGN_IN_PATH).toBe("/login");
    expect(resolveExperience("/login")).toBe("app");
    expect(isPublicPath("/login")).toBe(false);
  });

  it("keeps every workspace route in the application experience", () => {
    const protectedPaths = [
      "/login",
      "/dashboard",
      "/my-work",
      "/projects",
      "/projects/proj-123",
      "/qa",
      "/reviews",
      "/reports",
      "/settings",
      "/admin",
      "/admin/members",
      // The SSO callback and the handoff exchange are application routes: they must never be treated as marketing
      // pages, or the federation flow would land on a prerendered document that has no application code in it.
      "/sso/callback",
      "/sso/default/callback",
      "/handover",
    ];
    for (const path of protectedPaths) {
      expect(resolveExperience(path), path).toBe("app");
    }
  });

  it("keeps the login page mounted only inside the application tree", () => {
    // The public site has no sign-in form of its own: `/login` renders `LoginPage` from `App.tsx`, behind nothing
    // but the route match. If the public bundle ever grew a login form, the entry point would have two.
    const app = read("src/App.tsx");
    expect(app).toMatch(/pathname === "\/login"[\s\S]{0,80}<LoginPage \/>/);
    const publicSite = read("src/public/PublicSite.tsx");
    expect(publicSite).not.toContain("LoginPage");
  });
});

// ══════════════════════════════════════════════════════════════════════════════
// 5 + 6. Deep links and the SSO handoff keep the application
// ══════════════════════════════════════════════════════════════════════════════

describe("Phase 36.5 deep links and the SSO handoff", () => {
  it("resolves an authenticated deep link to the application experience", () => {
    // A signed-in user reloading a workspace URL must get the application. The path decides, not the session.
    for (const path of [
      "/projects/proj-123/documents/doc-456/editor",
      "/resources/tm",
      "/resources/termbases",
      "/workflows/workflow-1",
      "/reports/quality",
      "/notifications",
    ]) {
      expect(resolveExperience(path), path).toBe("app");
    }
  });

  it("never sends a signed-in visitor back to the root after login", () => {
    /*
     * The root is the marketing site now. If any post-login path resolved to `/`, a successful sign-in would land the
     * user on a page that has no session UI at all, and they would look signed out.
     */
    const auth = read("src/auth/AuthContext.tsx");
    const body = auth.slice(auth.indexOf("export function getDefaultRouteForRole"));
    expect(body).toMatch(/return "\/dashboard"/);
    expect(body).not.toMatch(/return "\/"/);
    // The application's router maps a stray `/` to the workspace rather than the storefront.
    const router = read("src/router.tsx");
    expect(router).toMatch(/"\/"\s*[,:]\s*"\/dashboard"|pathname === "\/"[\s\S]{0,80}"\/dashboard"/);
  });

  it("keeps the SSO browser flow entering at `/login`", () => {
    // The backend suite drives the federation journey from the sign-in page. Phase 36.5 changed the root, not the
    // entry, so no SSO assertion needed weakening — and this pins that the entry stays where the flow expects it.
    const flow = read("../backend/tests/browser/test_phase24_sso_browser_flow.py");
    const entries = [...flow.matchAll(/frontend\s*\+\s*["'`]([^"'`]*)["'`]/g)].map((m) => m[1]);
    expect(entries.length).toBeGreaterThan(0);
    for (const entry of entries) {
      expect(["/login", "/login?returnTo=%2Fdashboard"], `unexpected SSO entry point ${entry}`).toContain(entry);
    }
    expect(flow).not.toMatch(/frontend\s*\+\s*["'`]\/["'`]/);
  });
});

// ══════════════════════════════════════════════════════════════════════════════
// 7. Public routes carry no application code — checked on the build scripts
// ══════════════════════════════════════════════════════════════════════════════

describe("Phase 36.5 no application code on a public route", () => {
  it("prerenders the homepage as the document a host serves for `/`", () => {
    /*
     * Vercel checks the filesystem before rewrites. `dist/index.html` is therefore what `/` serves, and a rewrite
     * from `/` to a separate homepage file can never fire. So `index.html` IS the homepage, and the application
     * shell is written to `app.html` and reached only through rewrites.
     *
     * This is the property the phase's central requirement reduces to on a real host, so it is asserted on the
     * script that produces it.
     */
    const prerender = read("scripts/prerender-public.mjs");
    expect(prerender).toMatch(/writeFile\(path\.join\(DIST, "index\.html"\), body/);
    expect(prerender).toMatch(/writeFile\(path\.join\(DIST, "app\.html"\), shell/);
    expect(prerender).toMatch(/writeFile\(path\.join\(DIST, "home\.html"\), body/);
    // The homepage is the page whose metadata path is `/`, not a hard-coded filename.
    expect(prerender).toMatch(/page\.path === "\/"/);
    // The alias document and the canonical document are the same bytes, so they cannot disagree.
    expect(prerender).toMatch(/const body = inject\(shell, page\.head, page\.html\);/);
    // The application preload is stripped from every public document.
    expect(prerender).toContain("data-application-preload");
  });

  it("sends application routes to the application shell, and the root to the homepage", () => {
    const vercel = JSON.parse(read("vercel.json"));
    expect(vercel.trailingSlash).toBe(false);

    // No rewrite may claim `/`: on Vercel the file wins, and on a rewrite-first host a rule here would break it.
    expect(vercel.rewrites.some((r: { source: string }) => r.source === "/")).toBe(false);

    const shell = vercel.rewrites.find((r: { destination: string }) => r.destination === "/app.html");
    expect(shell, "no rewrite sends application routes to app.html").toBeDefined();
    const re = new RegExp(`^${shell.source}$`);

    for (const p of ["/login", "/dashboard", "/projects/x", "/admin", "/sso/callback", "/handover"]) {
      expect(re.test(p), `application route not on the shell: ${p}`).toBe(true);
    }
    for (const p of ["/", "/index.html", "/app.html", "/home.html", "/favicon.ico", "/assets/index-abc.js"]) {
      expect(re.test(p), `document or build output rewritten onto the shell: ${p}`).toBe(false);
    }

    // The homepage alias serves the homepage document, not the application.
    const alias = vercel.rewrites.find((r: { source: string }) => r.source === "/home");
    expect(alias?.destination).toBe("/index.html");

    // No rewrite may target `index.html` for anything other than the alias: it is the homepage now.
    for (const rule of vercel.rewrites) {
      if (rule.destination === "/index.html") expect(rule.source).toBe("/home");
    }
  });

  it("ships a Cloudflare rule set that serves the homepage and the shell without a loop", () => {
    /*
     * Cloudflare Pages is NOT Vercel here, and the difference is the whole correction:
     *
     *   · Pages 301s an HTML file name to its extensionless form, so `/app.html` → `/app`.
     *   · Pages applies `_redirects` before it consults static assets, and does not
     *     re-apply it to a proxy's result.
     *
     * Together those turned the old catch-all (`/* /app.html 200`) into an unbreakable
     * loop: `/login` → `/app.html` → 301 → `/app` → matches `/*` → `/app.html` → …
     *
     * The full ruleset is examined in `_redirects.test.ts`. This case keeps the two
     * contracts that the routing phase owns: the loop's two ingredients must never
     * come back, and `/home` must still address the homepage.
     */
    const redirects = read("public/_redirects");
    const rules = redirects
      .split("\n")
      .map((line) => line.trim())
      .filter((line) => line && !line.startsWith("#"))
      .map((line) => line.split(/\s+/));

    // 1. No rule may proxy to `app.html`. That name is canonicalised away by Pages, so a
    //    proxy to it is a redirect to `/app`, which is the loop.
    for (const [source, destination] of rules) {
      expect(destination, `a rule still targets the canonicalised document name: ${source}`).not.toBe("/app.html");
    }

    // 2. No rule may catch `/app` itself. It is served by the `app.html` asset through
    //    Pages' own canonicalisation; any rule matching it re-enters the rewrite.
    for (const [source] of rules) {
      if (!source.includes("*")) continue;
      const re = new RegExp(`^${source.replace(/\*/g, ".*")}$`);
      expect(re.test("/app"), `a wildcard rule swallows /app: ${source}`).toBe(false);
    }

    // 3. No rule may target `index.html` either: it is the homepage, and Pages
    //    canonicalises it to `/`, so every application route would land on marketing.
    for (const [source, destination] of rules) {
      expect(destination, `a rule sends an application route to the homepage: ${source}`).not.toBe("/index.html");
    }

    // 4. `/` is served by the file on disk and must not be rewritten.
    expect(rules.some(([source]) => source === "/")).toBe(false);

    // 5. `/home` still works, and works in one hop: it is its own prerendered file, so it
    //    needs no rule at all. (Proxying it to `/index.html` would cost a second hop,
    //    because Pages canonicalises that document to `/`.)
    expect(rules.some(([source]) => source === "/home")).toBe(false);
    // It exists because the prerenderer writes every non-root page to `<path>/index.html`.
    const prerender = read("scripts/prerender-public.mjs");
    expect(prerender).toContain('page.path.replace(/^\\//, "")');
    expect(prerender).toContain("await mkdir(path.dirname(target), { recursive: true });");
  });

  it("canonicalises the alias and the raw document name to the root", () => {
    /*
     * `/home` is a real entry in `PAGE_METADATA` (it must render, not 404: removing it turned the alias into a
     * "Page not found" earlier in this phase), while `/home.html` is a file name that `normalizePath` folds into `/`
     * before any lookup happens. Both canonicalise to the root, which is what the SEO tag and the address bar use.
     */
    expect(metadataFor("/home")?.path).toBe("/home");
    expect(normalizePath("/home.html")).toBe("/");
    expect(canonicalPublicPath("/home")).toBe("/");
    expect(canonicalPublicPath("/home.html")).toBe("/");

    for (const alias of ["/home", "/home.html"]) {
      expect(resolveExperience(alias), alias).toBe("public");
      expect(isPublicPath(alias), alias).toBe(true);
      renderAt(alias);
      expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(HOMEPAGE_HEADING);
      cleanup();
    }
  });

  it("keeps the public inventory unique once aliases are canonicalised", () => {
    expect(PUBLIC_PATHS).toContain("/");
    expect(PUBLIC_PATHS).toContain("/home");
    // Every raw path is distinct (the alias is a separate route, not a duplicate entry) ...
    expect(new Set(PUBLIC_PATHS).size).toBe(PUBLIC_PATHS.length);
    // ... and the canonical root is claimed only by the homepage and its alias — the alias folds onto `/`, which is
    // why metadata uniqueness is asserted over canonical paths rather than over raw ones.
    const rootPages = PAGE_METADATA.filter((page) => canonicalPublicPath(page.path) === "/").map((p) => p.path);
    expect(rootPages.sort()).toEqual(["/", "/home"]);
    const canonical = PAGE_METADATA
      .filter((page) => page.path === canonicalPublicPath(page.path))
      .map((page) => page.title);
    expect(new Set(canonical).size).toBe(canonical.length);
  });
});
