import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { PUBLIC_PATHS } from "../public/content";

/**
 * Phase 36.6 — the Cloudflare Pages rule set.
 *
 * `public/_redirects` is the file Cloudflare Pages reads. It is not a Vercel
 * configuration and must not be validated as one: Pages differs from Vercel in two
 * ways that decide the whole design.
 *
 *   1. Pages REDIRECTS a document name to its extensionless form — `/app.html` is
 *      301'd to `/app`.
 *   2. Pages applies `_redirects` BEFORE it matches static assets, and the result of a
 *      proxy is served as-is (rules are not re-applied, and proxies do not chain).
 *
 * Read together, those make the old catch-all a loop with no exit:
 *
 *     /*  /app.html  200        ← the rule this phase removed
 *     /login  → proxy to /app.html
 *             → Pages 301s to /app
 *     /app    → the catch-all matches again → proxy to /app.html → 301 → …
 *
 * The loop lives in the destination's CANONICAL FORM, not in the destination string,
 * which is why the fix is `/app` and why "no rule may target app.html" is asserted
 * rather than merely "no loop was observed once".
 *
 * The other half of the design is that public pages need no rules: every prerendered
 * public route is a real file on disk and Pages serves files before anything else.
 * That is what stops the explicit list from being a maintenance burden — it only ever
 * has to name the application's own routes.
 */

const redirects = readFileSync("public/_redirects", "utf8");
const appSource = readFileSync("src/App.tsx", "utf8");

interface Rule {
  source: string;
  destination: string;
  code: string;
  line: number;
}

const rules: Rule[] = redirects
  .split("\n")
  .map((raw, index) => ({ raw: raw.trim(), line: index + 1 }))
  .filter(({ raw }) => raw.length > 0 && !raw.startsWith("#"))
  .map(({ raw, line }) => {
    const [source, destination, code] = raw.split(/\s+/);
    return { source, destination, code, line };
  });

/** Does a `_redirects` source pattern match this path? Only exact paths and one splat are used. */
function matches(source: string, path: string): boolean {
  if (!source.includes("*")) return source === path;
  const re = new RegExp(`^${source.split("*").map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("[^]*")}$`);
  return re.test(path);
}

/** The first rule that would match, in file order — which is the rule Pages applies. */
function firstMatch(path: string): Rule | undefined {
  return rules.find((rule) => matches(rule.source, path));
}

/** The application namespaces, read out of `App.tsx` rather than restated from memory. */
function appNamespaces(): string[] {
  const literal = [...appSource.matchAll(/pathname === "(\/[a-z-]+)"/g)].map((m) => m[1]);
  const prefixed = [...appSource.matchAll(/pathname\.startsWith\("(\/[a-z-]+)\/"/g)].map((m) => m[1]);
  return [...new Set([...literal, ...prefixed])].filter((p) => p !== "/").sort();
}

describe("Phase 36.6 — the Cloudflare rule set cannot loop", () => {
  it("never targets the canonicalised document name", () => {
    for (const rule of rules) {
      expect(
        rule.destination,
        `line ${rule.line}: /app.html is 301'd to /app by Pages, so a proxy to it is a redirect into the loop`
      ).not.toBe("/app.html");
    }
  });

  it("never targets the homepage document", () => {
    // `/*` → `/index.html` is the seductive wrong fix: it removes the loop by serving
    // the homepage to every application route, which breaks the workspace entirely.
    for (const rule of rules) {
      expect(rule.destination, `line ${rule.line}: index.html is the homepage`).not.toBe("/index.html");
    }
  });

  it("never rewrites the root or the canonical application target", () => {
    expect(rules.some((rule) => rule.source === "/"), "a rule claims `/`, which is the file on disk").toBe(false);
    expect(
      rules.some((rule) => matches(rule.source, "/app")),
      "a rule matches `/app`; Pages serves that from the app.html asset, and matching it here re-enters the rewrite"
    ).toBe(false);
  });

  it("carries no catch-all at all", () => {
    // A catch-all is the only construct that could match `/app`, so its absence is
    // implied by the case above — asserted directly as well, because it is the change
    // this phase exists to make and a future edit will be tempted to restore it.
    expect(rules.some((rule) => rule.source === "/*")).toBe(false);
  });

  it("proxies only, so no visitor is ever redirected", () => {
    // Status 200 is a rewrite. Anything else is a redirect, which would show up in the
    // address bar and (on `/app`) would re-enter the rule set.
    for (const rule of rules) {
      expect(rule.code, `line ${rule.line} is a redirect, not a rewrite`).toBe("200");
    }
  });
});

describe("Phase 36.6 — the application's routes are all covered", () => {
  it("has a rule for every application namespace in App.tsx", () => {
    const namespaces = appNamespaces();
    // Guard against the extraction silently finding nothing: a passing test that reads
    // no routes is worse than a failing one.
    expect(namespaces.length).toBeGreaterThanOrEqual(12);
    expect(namespaces).toEqual(expect.arrayContaining(["/dashboard", "/projects", "/admin", "/handover", "/login"]));

    for (const namespace of namespaces) {
      const rule = firstMatch(namespace);
      expect(rule, `${namespace} has no rule and would 404 on Cloudflare Pages`).toBeDefined();
      expect(rule!.destination, `${namespace} does not reach the application shell`).toBe("/app");
    }
  });

  it("covers nested paths, so a signed-in reload does not 404", () => {
    const deep = [
      "/projects/PRJ-0417",
      "/projects/PRJ-0417/workflow",
      "/projects/PRJ-0417/documents/doc-3/editor",
      "/projects/PRJ-0417/documents/doc-3/preview",
      "/admin/api-platform",
      "/admin/identity",
      "/admin/notification-delivery",
      "/admin/operations-scheduling",
      "/workflows/templates",
      "/workflows/calendars",
      "/workflows/escalations",
      "/workflows/instances/inst-3",
      "/reports/summary",
      "/reports/subscriptions",
      "/resources/tm",
      "/resources/termbases",
      "/settings/notifications",
      "/login/anything",
      "/deliveries/anything",
      "/handover/anything",
    ];
    for (const path of deep) {
      const rule = firstMatch(path);
      expect(rule, `${path} has no rule`).toBeDefined();
      expect(rule!.destination, `${path} does not reach the shell`).toBe("/app");
    }
  });

  it("covers both SSO entry points and the handoff marker", () => {
    /*
     * Two different things are called "the SSO path". The OIDC redirect URI is
     * `/api/v1/auth/sso/<provider>/callback` on the API origin — this file never sees
     * it. What lands here is the browser handoff, `/login?sso=complete`, which the
     * `/login` rule already serves because query strings are not part of matching.
     *
     * `/sso/*` is kept as the defensive case: a provider configured with a frontend
     * return path must still reach the shell, which redeems the one-shot HttpOnly
     * handoff cookie. A 404 here breaks federation.
     */
    for (const path of ["/sso/callback", "/sso/default/callback", "/sso/anything/else"]) {
      expect(firstMatch(path)?.destination, `${path} does not reach the shell`).toBe("/app");
    }
  });
});

describe("Phase 36.6 — public namespaces are never intercepted", () => {
  it("routes every prerendered public page to its own file, not the shell", () => {
    // The authoritative inventory, imported rather than scraped: `PAGE_METADATA` is
    // assembled from two spread arrays plus inline entries, and a regex over the source
    // file sees only the inline ones.
    const paths = PUBLIC_PATHS.filter((p) => p !== "/home" && p !== "/home/prototype");
    expect(paths.length).toBeGreaterThanOrEqual(35);

    for (const path of paths) {
      const rule = firstMatch(path);
      // No rule matches ⇒ Pages serves `dist/<path>/index.html` directly, which is the
      // whole point of prerendering. A rule here would replace the document.
      expect(rule, `a rule intercepts the public page ${path}`).toBeUndefined();
    }
  });

  it("does not shadow the namespaces the brief names", () => {
    for (const namespace of [
      "/platform",
      "/services",
      "/features",
      "/about",
      "/industries",
      "/commercial",
      "/pricing",
      "/integrations",
      "/security",
      "/legal",
      "/solutions",
      "/enterprise-solutions",
      "/contact",
    ]) {
      expect(firstMatch(namespace), `${namespace} is intercepted`).toBeUndefined();
      expect(firstMatch(`${namespace}/deeper/page`), `${namespace}/… is intercepted`).toBeUndefined();
    }
  });
});

describe("Phase 36.6 — the ruleset stays in step with the build", () => {
  it("gives the shell exactly one target", () => {
    const targets = new Set(rules.map((rule) => rule.destination));
    expect([...targets]).toEqual(["/app"]);
  });

  it("lists exact paths before the nested ones", () => {
    // Cloudflare documents that static rules should precede dynamic ones. The first
    // matching rule wins, so ordering is load-bearing, not cosmetic.
    const firstWildcard = rules.findIndex((rule) => rule.source.includes("*"));
    const lastExact = rules.reduce((last, rule, index) => (rule.source.includes("*") ? last : index), -1);
    expect(firstWildcard).toBeGreaterThan(lastExact);
  });

  it("declares each source at most once", () => {
    // Cloudflare applies the top-most of duplicate sources and ignores the rest, so a
    // duplicate is a rule that silently does nothing.
    const seen = new Map<string, number>();
    for (const rule of rules) {
      expect(seen.has(rule.source), `${rule.source} is declared twice (lines ${seen.get(rule.source)} and ${rule.line})`).toBe(false);
      seen.set(rule.source, rule.line);
    }
  });

  it("needs no rule for `/` or `/home`", () => {
    // Both are real documents: `dist/index.html` and `dist/home/index.html`. `/home`
    // previously proxied to `/index.html`, which on Pages costs a second hop because
    // that document is itself canonicalised to `/`.
    expect(rules.some((rule) => rule.source === "/home")).toBe(false);
    expect(rules.some((rule) => rule.source === "/home.html")).toBe(false);
  });

  it("ships the ruleset into the build output", () => {
    // Vite copies `public/` verbatim; a `_redirects` left outside it would never be
    // deployed, and Pages would silently fall back to serving `index.html` for
    // unmatched paths — the homepage on every application route.
    expect(readFileSync("public/_redirects", "utf8")).toContain("/app   200");
  });
});
