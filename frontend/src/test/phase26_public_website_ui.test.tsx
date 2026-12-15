import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PublicSite, applyHead } from "../public/PublicSite";
import {
  PAGE_METADATA,
  PUBLIC_PATHS,
  normalizePath,
  isPublicNamespacePath,
  isPublicPath,
  resolveExperience,
  canonicalPublicPath,
  SIGN_IN_PATH,
  metadataFor,
} from "../public/content";
import {
  INDEXING_ENABLED,
  SITE_ORIGIN,
  headTagsFor,
  renderRobots,
  renderSitemap,
  robotsDirective,
  sitemapEntries,
} from "../public/seo";

/**
 * Phase 26 — the public website.
 *
 * These tests are deliberately about properties a reviewer cannot check by looking at a screenshot:
 * route coverage, that a nested route is *not* a redirect to the application, that no protected request is made, that
 * metadata is unique per page, and that indexing stays off unless explicitly enabled.
 */

const renderAt = (path: string) => render(<PublicSite pathname={path} />);

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  vi.restoreAllMocks();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

describe("Phase 26 route inventory", () => {
  it("has metadata for every advertised public path and nothing else", () => {
    /*
     * 38, not 37: Phase 36.3.2 adds `/home/prototype`, the motion prototype the
     * owner reviews before authorising a rebuild. It is a real route so it can be
     * prerendered and reviewed on a feature preview, but it is deliberately not
     * linked from the site chrome and it is `noindex` like every other
     * non-production path. The count is asserted, not the membership, because a
     * forgotten addition is the failure this catches.
     */
    /*
     * 39, not 38: Phase 36.5 adds the root as the homepage. `/home` is not a new
     * page — it is the same page under its old address — but it is a real entry in
     * the inventory so that it renders instead of 404-ing, and the prerenderer
     * writing the same document twice is intentional. The count is asserted so a
     * forgotten addition is still caught.
     */
    expect(PUBLIC_PATHS.length).toBe(50);
    expect(PUBLIC_PATHS).toContain("/home/prototype");
    // Phase 36.5: the homepage is the root, and `/home` remains a working alias.
    expect(PUBLIC_PATHS).toContain("/");
    expect(PUBLIC_PATHS).toContain("/home");
    expect(new Set(PUBLIC_PATHS).size).toBe(PUBLIC_PATHS.length);
    for (const path of PUBLIC_PATHS) {
      const meta = PAGE_METADATA.find((page) => page.path === path);
      expect(meta, `missing metadata for ${path}`).toBeDefined();
    }
  });

  it("gives every page a unique title and description", () => {
    /*
     * `/home` is the homepage's alias, so it deliberately shares the homepage's
     * title and description. Uniqueness is asserted over canonical paths, which is
     * the property that actually matters: no two DIFFERENT pages may collide.
     */
    const canonical = PAGE_METADATA.filter((page) => page.path === canonicalPublicPath(page.path));
    const titles = canonical.map((page) => page.title);
    const descriptions = canonical.map((page) => page.description);
    expect(new Set(titles).size).toBe(titles.length);
    expect(new Set(descriptions).size).toBe(descriptions.length);
    for (const title of titles) {
      expect(title.length).toBeGreaterThan(10);
      // A title that overflows a search result is a title that gets truncated; 60 characters is the practical limit.
      expect(title.length).toBeLessThanOrEqual(60);
    }
    for (const description of descriptions) {
      expect(description.length).toBeGreaterThan(50);
      expect(description.length).toBeLessThanOrEqual(175);
    }
  });

  it("treats a trailing slash as the same page", () => {
    // A static build serves `<route>/index.html` for a directory URL, so this is the normal case, not an edge case.
    expect(normalizePath("/features/quality/")).toBe("/features/quality");
    expect(normalizePath("/platform//")).toBe("/platform");
    expect(normalizePath("/")).toBe("/");
    expect(normalizePath("")).toBe("/");
    expect(isPublicNamespacePath("/features/quality/")).toBe(true);
    expect(isPublicPath("/home")).toBe(true);
    // Phase 36.5: the homepage is the root of the public site.
    expect(isPublicPath("/")).toBe(true);
    expect(isPublicNamespacePath("/")).toBe(true);
  });

  it("keeps unknown paths under a public namespace inside the public site", () => {
    // Otherwise a mistyped marketing URL would fall through to the authenticated application and show a sign-in form.
    expect(isPublicNamespacePath("/features/no-such-feature")).toBe(true);
    expect(isPublicNamespacePath("/solutions/nope")).toBe(true);
    expect(isPublicNamespacePath("/legal/unknown")).toBe(true);
  });

  it("does not claim paths that belong to the authenticated application", () => {
    // Phase 36.5 moved `/` to the public site; sign-in and the workspace stay put.
    for (const appPath of ["/dashboard", "/projects", "/admin", "/login", "/handover", "/workflows/instances/x"]) {
      expect(isPublicNamespacePath(appPath), `${appPath} must stay with the application`).toBe(false);
    }
    expect(isPublicNamespacePath("/"), "/ is the public homepage").toBe(true);
    expect(isPublicNamespacePath("/login"), "/login stays with the application").toBe(false);
  });
});

describe("Phase 26 every public route renders", () => {
  const cases: Array<[string, RegExp]> = [
    // Phase 36.3.1 replaced the 36.3 headline with the owner's approved direction;
    // Phase 36.5 serves it at the root, and keeps /home working as an alias.
    ["/", /Translation management, built for accountable delivery\./],
    ["/home", /Translation management, built for accountable delivery\./],
    ["/platform", /one environment from the first segment/i],
    ["/solutions/lsp", /Run more projects without adding more coordination/i],
    ["/solutions/enterprise", /Centralized multilingual production/i],
    ["/features/cat-editor", /A CAT editor built for professional throughput/i],
    ["/features/translation-memory", /Reuse that is measured before you pay for the words/i],
    ["/features/quality", /Linguistic quality you can audit/i],
    ["/features/workflow", /Workflow, approvals and delivery evidence/i],
    ["/integrations", /A documented API, signed events/i],
    ["/security", /What the platform does, and what we are not claiming/i],
    ["/about", /Translation technology for organisations that have to prove/i],
    ["/contact", /Talk to us about an evaluation/i],
    ["/legal/privacy", /Privacy notice/i],
    ["/legal/terms", /Terms of use/i],
  ];

  it.each(cases)("renders %s with exactly one h1", (path, heading) => {
    const { container } = renderAt(path);
    const h1s = container.querySelectorAll("h1");
    expect(h1s).toHaveLength(1);
    expect(h1s[0].textContent).toMatch(heading);
  });

  it.each(cases)("sets the document title for %s", async (path) => {
    renderAt(path);
    // `/` and its `/home` alias render the same page, so the metadata lookup follows
    // the canonical path rather than an exact match on the requested one.
    const expected = PAGE_METADATA.find((page) => page.path === canonicalPublicPath(path))!.title;
    await waitFor(() => expect(document.title).toBe(expected));
  });

  it("renders the 404 for an unknown path inside the public namespace", () => {
    renderAt("/features/does-not-exist");
    expect(screen.getByText(/That page does not exist/i)).toBeTruthy();
    expect(screen.getByTestId("public-header")).toBeTruthy();
  });
});

describe("Phase 26 the public site is not the application", () => {
  it("makes no API request when rendering any public page", async () => {
    // The whole point of the separate root: `AuthProvider` calls /api/v1/auth/me on mount. If the public site ever
    // ends up inside that tree, this test fails and the reason is obvious.
    const fetchSpy = vi.fn();
    globalThis.fetch = fetchSpy as unknown as typeof fetch;

    renderAt("/home");
    await waitFor(() => expect(screen.getByTestId("public-site")).toBeTruthy());
    renderAt("/security");
    await waitFor(() => expect(screen.getAllByTestId("public-site").length).toBeGreaterThan(0));

    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("makes no API request on a 404 either", async () => {
    const fetchSpy = vi.fn();
    globalThis.fetch = fetchSpy as unknown as typeof fetch;
    renderAt("/nope");
    await waitFor(() => expect(screen.getByText(/That page does not exist/i)).toBeTruthy());
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("links to the existing sign-in entry point without changing it", () => {
    renderAt("/home");
    const signIn = screen.getByTestId("header-sign-in");
    expect(signIn.getAttribute("href")).toBe("/login");
  });

  it("never renders workspace navigation or tenant controls", () => {
    renderAt("/home");
    for (const forbidden of [/Dashboard/i, /My Work/i, /Sign out/i, /Administration/i]) {
      expect(screen.queryByRole("link", { name: forbidden })).toBeNull();
    }
  });
});

describe("Phase 26 navigation", () => {
  it("exposes every primary destination as a real href", () => {
    renderAt("/home");
    // Top-level dropdown triggers are <button> disclosures with no href, so they are filtered out;
    // what this test asserts is that every primary destination is a real link.
    const hrefs = Array.from(document.querySelectorAll(".vc-nav a")).map((a) =>
      a.getAttribute("href"),
    );
    /*
     * Phase 39 restructured the top level around what is sold: Product, Who it is for, Managed
     * services, Security, Verification, Pricing, About. The previous set mixed a product, a business
     * model, a service and an audience at one level, which is what the restructure fixed. The
     * assertion still checks that the primary destinations are real hrefs, which is the property
     * that matters, not the specific list.
     */
    for (const expected of ["/security", "/pricing", "/about"]) {
      expect(hrefs).toContain(expected);
    }

    /*
     * Product, Who it is for, Managed services and Verification are disclosure buttons rather than
     * links, so their destinations live inside their menus. Assert the disclosures exist and are
     * operable, which is what a keyboard user needs, and rely on the dropdown test below for the
     * link inventory.
     */
    const triggers = Array.from(document.querySelectorAll(".vc-nav button")).map((b) =>
      b.textContent?.trim(),
    );
    for (const label of ["Product", "Who it is for", "Managed services", "Verification"]) {
      expect(triggers).toContain(label);
    }
    for (const button of Array.from(document.querySelectorAll(".vc-nav button"))) {
      expect(button.getAttribute("aria-expanded")).toBeTruthy();
      expect(button.getAttribute("aria-controls")).toBeTruthy();
    }
  });

  it("navigates without a full page load and updates the head", async () => {
    const user = userEvent.setup();
    renderAt("/home");
    await user.click(screen.getByTestId("nav-pricing"));
    await waitFor(() => expect(window.location.pathname).toBe("/pricing"));
    await waitFor(() => expect(document.title).toMatch(/pricing approach/i));
    // The description must be replaced, not appended: two descriptions is a defect a crawler may act on.
    expect(document.querySelectorAll('meta[name="description"]').length).toBe(1);
    expect(document.querySelectorAll('meta[name="robots"]').length).toBe(1);
  });

  it("opens the Product disclosure on click, lists real capability routes, and closes on Escape", async () => {
    const user = userEvent.setup();
    renderAt("/home");
    const trigger = screen.getByTestId("nav-group-product");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");

    await user.click(trigger);
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    const menu = document.getElementById("nav-menu-product")!;
    const links = within(menu).getAllByRole("link").map((a) => a.getAttribute("href"));

    // Every product capability page is reachable from the disclosure, and every one of them is a
    // real prerendered route rather than an aspirational path.
    for (const expected of [
      "/platform",
      "/platform/translation-production",
      "/platform/review",
      "/platform/quality",
      "/platform/delivery",
      "/platform/reporting",
      "/platform/workflow",
    ]) {
      expect(links).toContain(expected);
    }
    for (const href of links) {
      expect(PUBLIC_PATHS).toContain(href);
    }

    await user.keyboard("{Escape}");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
  });

  it("operates the mobile menu by keyboard", async () => {
    const user = userEvent.setup();
    renderAt("/home");
    const toggle = screen.getByTestId("mobile-menu-toggle");
    const panel = screen.getByTestId("mobile-menu");

    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(panel.hidden).toBe(true);

    toggle.focus();
    await user.keyboard("{Enter}");
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(panel.hidden).toBe(false);

    await user.keyboard("{Escape}");
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(panel.hidden).toBe(true);
  });

  it("closes the mobile menu after navigating", async () => {
    const user = userEvent.setup();
    renderAt("/home");
    await user.click(screen.getByTestId("mobile-menu-toggle"));
    expect(screen.getByTestId("mobile-menu").hidden).toBe(false);
    await user.click(screen.getByTestId("mobile-nav-about"));
    await waitFor(() => expect(window.location.pathname).toBe("/about"));
    expect(screen.getByTestId("mobile-menu").hidden).toBe(true);
  });

  it("offers a skip link as the first focusable element", () => {
    renderAt("/home");
    const skip = document.querySelector(".vc-skip-link");
    expect(skip?.getAttribute("href")).toBe("#vc-main");
    expect(document.querySelector("main")?.id).toBe("vc-main");
  });
});

describe("Phase 26 SEO and indexing", () => {
  it("keeps indexing disabled unless an origin AND the explicit flag are configured", () => {
    // This environment has neither, which is the default. The assertion is on the *rule*, not on the environment's
    // configuration, so it cannot pass for the wrong reason.
    expect(robotsDirective()).toBe(INDEXING_ENABLED ? "index, follow" : "noindex, nofollow");
    if (!SITE_ORIGIN) {
      expect(INDEXING_ENABLED).toBe(false);
      expect(robotsDirective()).toBe("noindex, nofollow");
      expect(renderRobots()).toContain("Disallow: /");
      expect(renderSitemap()).toBeNull();
      expect(sitemapEntries()).toEqual([]);
    }
  });

  it("emits a canonical URL only when an origin is configured", () => {
    const tags = headTagsFor("/platform");
    const canonical = tags.find((tag) => tag.tag === "link" && tag.attrs.rel === "canonical");
    if (SITE_ORIGIN) {
      expect(canonical?.attrs.href).toBe(`${SITE_ORIGIN}/platform`);
    } else {
      // No origin must not produce a relative canonical: a canonical pointing at "/platform" is resolved against the
      // current host, which on a preview deployment canonicalises the preview into the index.
      expect(canonical).toBeUndefined();
    }
  });

  it("emits social preview metadata on every page", () => {
    for (const path of PUBLIC_PATHS) {
      const tags = headTagsFor(path);
      const properties = tags.map((tag) => tag.attrs.property ?? tag.attrs.name);
      for (const required of ["og:title", "og:description", "og:image", "twitter:card"]) {
        expect(properties, `${path} is missing ${required}`).toContain(required);
      }
    }
  });

  it("does not emit analytics, advertising or third-party trackers", () => {
    renderAt("/home");
    const scripts = Array.from(document.querySelectorAll("script")).map((s) => s.src);
    expect(scripts.every((src) => !src || !/google|analytics|gtag|facebook|hotjar|segment/i.test(src))).toBe(true);
    expect(document.querySelectorAll('meta[name="robots"]').length).toBe(1);
  });
});

describe("Phase 26 head management", () => {
  // A regression guard for a real bug: `headTagsFor` produced correct data but `applyHead` read the `content` field
  // from the wrong place, so every client-rendered page carried `<meta name="robots">` with no directive at all —
  // silently turning "do not index this preview" into "no instruction". Assert the emitted attribute, not the shape
  // of the data, because that is the only thing a crawler ever sees.
  it("writes directives into the content attribute, not just the tag name", () => {
    applyHead("/platform");
    const robots = document.querySelector('meta[name="robots"]');
    expect(robots?.getAttribute("content")).toBe(robotsDirective());
    expect(robots?.getAttribute("content")).toMatch(/noindex|index/);

    const description = document.querySelector('meta[name="description"]');
    expect(description?.getAttribute("content")).toBe(metadataFor("/platform").description);

    const ogImage = document.querySelector('meta[property="og:image"]');
    expect(ogImage?.getAttribute("content")).toContain("veritascat-og");
  });

  it("leaves exactly one of each tag after repeated navigation", () => {
    for (const path of ["/platform", "/integrations", "/about", "/contact", "/security"]) {
      applyHead(path);
    }
    for (const selector of [
      'meta[name="robots"]',
      'meta[name="description"]',
      'meta[property="og:image"]',
      'link[rel="icon"]',
      'link[rel="apple-touch-icon"]',
    ]) {
      expect(document.querySelectorAll(selector).length, selector).toBe(1);
    }
    expect(document.title).toBe(metadataFor("/security").title);
  });

  it("does not leave a prerendered page carrying the previous page's head", () => {
    // Simulate what a prerendered document looks like on arrival: a correct static head already in place.
    document.head.insertAdjacentHTML(
      "beforeend",
      '<meta name="description" content="stale prerendered description"><meta name="robots" content="index, follow">'
    );
    applyHead("/about");
    const descriptions = document.querySelectorAll('meta[name="description"]');
    expect(descriptions).toHaveLength(1);
    expect(descriptions[0].getAttribute("content")).toBe(metadataFor("/about").description);
    expect(document.querySelectorAll('meta[name="robots"]')).toHaveLength(1);
  });
});

describe("Phase 26 root ownership", () => {
  /*
   * `/` belongs to the application and this phase does not change that.
   *
   * An unauthenticated visitor to `/` is still redirected to `/login` by `RequireAuth`, and that URL is where the
   * Phase 24 SSO browser suite begins its real-browser sign-in journey. Serving marketing copy there would change the
   * authenticated platform's entry behaviour and invalidate that suite — neither is permitted here. The website's
   * home page is served at `/home`, and these cases pin that so a later edit cannot quietly move it back onto the
   * root and break the sign-in tests again.
   */
  /*
   * Phase 36.5 REVERSED the previous contract deliberately.
   *
   * The root used to belong to the application; the owner's requirement is that
   * `veritascat.com/` opens the public homepage. These cases pin the NEW contract
   * so a later edit cannot quietly put the login form back on the front door.
   */
  it("gives the bare root to the public site", () => {
    expect(resolveExperience("/")).toBe("public");
    expect(isPublicNamespacePath("/")).toBe(true);
  });

  it("keeps the homepage reachable at the legacy /home alias", () => {
    // Old links and bookmarks must not 404, and both spellings must be public.
    expect(resolveExperience("/home")).toBe("public");
    expect(isPublicPath("/home")).toBe(true);
    expect(canonicalPublicPath("/home")).toBe("/");
    expect(canonicalPublicPath("/")).toBe("/");
  });

  it("lists the root in the public route inventory", () => {
    expect(PUBLIC_PATHS).toContain("/");
    expect(PUBLIC_PATHS).toContain("/home");
  });

  it("keeps every application route in the application", () => {
    // The root is no longer an application route; sign-in and the workspace still are.
    for (const path of ["/login", "/dashboard", "/projects", "/admin", "/settings", "/resources/tm", "/qa"]) {
      expect(resolveExperience(path), path).toBe("app");
    }
  });

  it("treats every marketing route as public", () => {
    for (const path of PUBLIC_PATHS) {
      expect(resolveExperience(path), path).toBe("public");
    }
  });

  it("treats the prerendered homepage file name as the public home route", () => {
    expect(resolveExperience("/home.html")).toBe("public");
    expect(isPublicPath("/home.html"), "/home.html normalises to the homepage").toBe(true);
    expect(canonicalPublicPath("/home.html")).toBe("/");
  });

  it("signs in at the existing application entry point, not at a page this phase invented", () => {
    expect(SIGN_IN_PATH).toBe("/login");
    expect(resolveExperience(SIGN_IN_PATH)).toBe("app");
  });
});

describe("Phase 26 content honesty", () => {
  it("does not fabricate proof points anywhere on the site", async () => {
    // A crude but effective guard: the specific shapes of invented credibility. If one of these appears, either the
    // claim was verified and this test needs narrowing, or a fabricated proof point was introduced.
    const forbidden = [
      /trusted by \d/i,
      /\d+[,\d]*\+? (customers|clients|users|organisations|enterprises)/i,
      /\bSOC ?2 (certified|compliant|type)\b/i,
      /\bISO ?27001 (certified|compliant)\b/i,
      /\bGDPR certified\b/i,
      /\b99\.\d+% uptime\b/i,
      /\baward[- ]winning\b/i,
      /\bGartner\b/i,
      /\btrusted by [A-Z]/,
    ];
    for (const path of PUBLIC_PATHS) {
      const { container, unmount } = render(<PublicSite pathname={path} />);
      const text = container.textContent ?? "";
      for (const pattern of forbidden) {
        expect(pattern.test(text), `${path} contains a fabricated proof point: ${pattern}`).toBe(false);
      }
      unmount();
    }
  });

  it("does not name a certification even to disclaim it", async () => {
    // The security page says the platform holds no attestation. That sentence is honest, and avoiding the
    // certified/compliant words above keeps it that way — but a reader skimming for "SOC 2" should not find one, so
    // the wording is checked here rather than left to chance on the next edit.
    render(<PublicSite pathname="/security" />);
    const text = document.body.textContent ?? "";
    expect(text).toMatch(/no certification claim is made/i);
    expect(text).toMatch(/does not currently hold a published/i);
  });

  it("states plainly that legal text is not yet published", () => {
    renderAt("/legal/privacy");
    expect(screen.getByText(/Not yet published/i)).toBeTruthy();
    renderAt("/legal/terms");
    expect(screen.getAllByText(/Not yet published/i).length).toBeGreaterThan(0);
  });

  /*
   * Phase 39 replaced every synthetic preview on the homepage with a real screenshot of the running
   * application. The old rule — "label every preview as synthetic" — existed because those frames
   * were illustrations of software, and an unlabelled illustration presented as a product is a lie.
   * There are no illustrations left, so the rule becomes the stronger one: every image of the
   * product on this page is a real capture, captioned with what it is and where it came from, and
   * there is not a single synthetic preview frame claiming to be the product.
   */
  it("has no synthetic product previews, because every product image is a real capture", () => {
    renderAt("/home");
    expect(document.querySelectorAll(".vc-preview").length).toBe(0);
    const figures = document.querySelectorAll("figure.vc-capture");
    expect(figures.length).toBeGreaterThan(0);
    for (const figure of Array.from(figures)) {
      const img = figure.querySelector("img");
      expect(img?.getAttribute("src")).toMatch(/^\/product\/c\d{2}-/);
      expect(figure.textContent).toMatch(/Screenshot of the running application/i);
      expect(figure.textContent).toMatch(/fictional demonstration data/i);
    }
  });

  it("keeps the obsolete preview qualifier check for any surviving preview", () => {
    renderAt("/home");
    const previews = document.querySelectorAll(".vc-preview");
    expect(previews.length).toBe(0);
    // Every *preview frame* carries its own qualifier.
    for (const preview of Array.from(previews)) {
      expect(preview.textContent).toMatch(/synthetic|illustration|illustrative/i);
    }
    // Phase 36.3 added evidence panels that are not preview frames — a QA findings
    // card and a document excerpt — and each carries the same qualifier. The rule
    // this case exists for is "no synthetic surface is unlabelled", which holds for
    // both counts, so it is asserted over every note rather than by a fixed ratio.
    const notes = document.querySelectorAll(".vc-synthetic-note");
    expect(notes.length).toBeGreaterThanOrEqual(previews.length);
    for (const note of Array.from(notes)) {
      expect(note.textContent).toMatch(/synthetic|illustration|illustrative/i);
      // A qualifier must never read as a certification or a customer claim.
      expect(note.textContent).not.toMatch(/certif|accredit|verified by|trusted by/i);
    }
  });

  it("does not present the contact page as a working form", () => {
    renderAt("/contact");
    // A form that cannot submit is worse than no form. There must be no form element at all.
    expect(document.querySelector("form")).toBeNull();
    expect(screen.getByText(/enquiry form is not live/i)).toBeTruthy();
  });

  it("claims no third-party integration partnership", () => {
    renderAt("/integrations");
    const text = document.body.textContent ?? "";
    for (const vendor of ["Salesforce", "HubSpot", "Jira", "Slack", "Microsoft Teams", "Zendesk"]) {
      expect(text.includes(vendor), `unverified vendor claim: ${vendor}`).toBe(false);
    }
  });
});

describe("Phase 26 accessibility structure", () => {
  it("uses semantic landmarks with accessible names", () => {
    renderAt("/home");
    expect(screen.getByRole("banner")).toBeTruthy();
    expect(screen.getByRole("main")).toBeTruthy();
    expect(screen.getByRole("contentinfo")).toBeTruthy();
    expect(screen.getAllByRole("navigation").length).toBeGreaterThan(0);
    for (const nav of screen.getAllByRole("navigation")) {
      expect(nav.getAttribute("aria-label")).toBeTruthy();
    }
  });

  it("gives the brand image a descriptive alternative", () => {
    renderAt("/home");
    const logo = screen.getByTestId("public-brand").querySelector("img");
    expect(logo?.getAttribute("alt")).toMatch(/VeritasCAT/);
  });

  it("describes every product screenshot for assistive technology", () => {
    renderAt("/home");
    const images = Array.from(document.querySelectorAll("figure.vc-capture img"));
    expect(images.length).toBeGreaterThan(0);
    for (const img of images) {
      // A screenshot is content, not decoration: it needs a description of what is on the screen,
      // which is what makes it usable to someone who cannot see it.
      const alt = img.getAttribute("alt") ?? "";
      expect(alt.length).toBeGreaterThan(80);
      expect(alt).not.toMatch(/^(image|screenshot|picture)$/i);
    }
  });

  it("marks the footer's pre-launch state rather than implying a live publication", () => {
    renderAt("/home");
    expect(screen.getByTestId("footer-pre-launch-status").textContent).toMatch(/Pre-launch/i);
  });
});
