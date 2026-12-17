import React, { useCallback, useEffect, useState } from "react";
import { isPublicNamespacePath, normalizePath } from "./content";
import { headTagsFor } from "./seo";
import { PublicFooter, PublicHeader } from "./PublicShell";
import { HomePage } from "./pages/HomePage";
import { PlatformPage } from "./pages/PlatformPage";
import { VerifyPage } from "./pages/VerifyPage";
import { CapabilityPage, capabilityPageFor } from "./pages/CapabilityPages";
import { EnterprisePage, InstitutionsPage, LspPage, TranslatorsPage } from "./pages/AudiencePages";
import { SolutionsOverview } from "./pages/SolutionsOverview";
import { LibraryPage } from "./pages/LibraryPage";
import { ProductTourPage } from "./pages/ProductTourPage";
import { DevelopersPage } from "./pages/DevelopersPage";
import { DocumentTranslationPage, OfficialDocumentsPage, QualityReviewPage, SoftwareLocalizationPage } from "./pages/UseCasePages";
import { FaqPage } from "./pages/FaqPage";
import { PrototypePage } from "./pages/PrototypePage";
import { CommercialOverview, PricingPage } from "./pages/CommercialPages";
import { EnterpriseSolutions, IndustriesOverview, IndustryPage, InquiryPage, ProcessPage, ServicePage, ServicesOverview } from "./pages/ServicesPages";
import { INDUSTRIES, SERVICES } from "./phase33content";
import {
  FeaturePage,
  SolutionPage,
  featureContentFor,
  solutionContentFor,
} from "./pages/ContentPages";
import {
  AboutPage,
  ContactPage,
  IntegrationsPage,
  LegalPage,
  NotFoundPage,
  SecurityPage,
} from "./pages/TrustPages";
import "./fonts.css";
import "./site.css";
import "./motion.css";
import "./product/product.css";
import "./product/homepage.css";
import "./phase40.css";
import "./phase41.css";
import { setupAmbientFocus, setupHeroSequence, setupMotion } from "./motion";

/**
 * The public site's router.
 *
 * It is intentionally a small hand-written switch rather than a router dependency: the existing application already
 * resolves paths itself (`src/router.tsx`), adding a second routing library to the bundle would be a new dependency
 * for eleven static pages, and every public page is a pure function of the pathname.
 *
 * Unknown paths *under a public namespace* render the 404. Paths outside the public namespaces never reach this
 * component at all — `main.tsx` gives them to the authenticated application.
 */

/** Minimal history typing: `window.history.state` is `any` and used as a fallback index holder. */
interface HistoryState {
  vcIndex?: number;
}

function currentIndex(): number {
  const state = window.history.state as HistoryState | null;
  return typeof state?.vcIndex === "number" ? state.vcIndex : 0;
}

export const PublicSite: React.FC<{ pathname: string }> = ({ pathname: initialPathname }) => {
  const [pathname, setPathname] = useState(() => normalizePath(initialPathname));

  /*
   * Scroll reveals.
   *
   * Re-armed on every route change because a client-side navigation replaces the page's contents: the
   * observer holds references to the previous route's nodes, and the new route's `data-reveal` elements
   * have never been observed. The teardown disconnects the old observer so a detached subtree is not kept
   * alive by a callback that can no longer fire.
   */
  useEffect(() => {
    /*
     * Three observers, attached once per route.
     *
     * `setupMotion`                     arms and reveals scroll-entrance targets.
     * `setupHeroSequence`               stages the homepage hero's six beats.
     * `setupAmbientFocus`               raises atmosphere on the section in view.
     *
     * They are separate functions rather than one because they have different
     * lifetimes in principle: the sequence must run even though the hero is
     * above the fold, while the reveal system must never touch anything that is
     * already being read. Keeping them apart makes that difference explicit
     * instead of hiding it behind a flag.
     */
    const teardownMotion = setupMotion(document);
    const teardownHero = setupHeroSequence(document);
    const teardownAmbient = setupAmbientFocus(document);
    return () => {
      teardownMotion();
      teardownHero();
      teardownAmbient();
    };
  }, [pathname]);

  const navigate = useCallback((to: string) => {
    const target = to.startsWith("/") ? to : `/${to}`;
    if (target === window.location.pathname) {
      window.scrollTo({ top: 0 });
      return;
    }
    const index = currentIndex() + 1;
    window.history.pushState({ vcIndex: index } satisfies HistoryState, "", target);
    setPathname(target);
    window.scrollTo({ top: 0 });
  }, []);

  useEffect(() => {
    // Seed an index so a later `popstate` can decide whether it is going back or forward.
    window.history.replaceState(
      { vcIndex: currentIndex() } satisfies HistoryState,
      "",
      window.location.href
    );

    const onPopState = () => {
      const next = normalizePath(window.location.pathname || "/");
      // If the browser navigated to a non-public path (for example the sign-in link, if it was opened as a
      // same-tab history entry), hand control back to the full application rather than rendering a public 404.
      if (!isPublicNamespacePath(next)) {
        // Give the document to the authenticated application rather than rendering a public 404 over a workspace URL.
        window.location.assign(next || "/");
        return;
      }
      setPathname(next);
      window.scrollTo({ top: 0 });
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    applyHead(pathname);
    // React mounts over the prerendered HTML, so restore a direct fragment landing after the mount.
    if (window.location.hash && normalizePath(window.location.pathname) === pathname) {
      try {
        const target = document.getElementById(decodeURIComponent(window.location.hash.slice(1)));
        target?.scrollIntoView?.();
      } catch {
        // A malformed fragment must not break the public page.
      }
    }
  }, [pathname]);

  const page = renderPage(pathname, navigate);

  return (
    <div className="vc-public" data-testid="public-site">
      <a className="vc-skip-link" href="#vc-main">
        Skip to main content
      </a>
      <PublicHeader pathname={pathname} onNavigate={navigate} />
      <main id="vc-main" tabIndex={-1} data-testid="public-main">
        {page}
      </main>
      <PublicFooter onNavigate={navigate} />
    </div>
  );
};

function renderPage(pathname: string, onNavigate: (to: string) => void): React.ReactNode {
  /*
   * The homepage answers on the canonical root and on `/home`, which is kept as a
   * working alias for existing links and bookmarks. Rendering the same component
   * for both is what makes the alias real rather than a redirect that depends on
   * the host; the head tags canonicalise to `/`.
   */
  if (pathname === "/" || pathname === "/home") return <HomePage onNavigate={onNavigate} />;
  // Phase 36.3.2 review artefact. Unlinked from site chrome by design.
  if (pathname === "/home/prototype") return <PrototypePage />;
  if (pathname === "/commercial") return <CommercialOverview onNavigate={onNavigate} />;
  if (pathname === "/pricing") return <PricingPage onNavigate={onNavigate} />;
  if (pathname === "/services") return <ServicesOverview onNavigate={onNavigate} />;
  if (pathname === "/services/process") return <ProcessPage onNavigate={onNavigate} />;
  if (pathname === "/services/inquiry") return <InquiryPage onNavigate={onNavigate} />;
  if (pathname === "/industries") return <IndustriesOverview onNavigate={onNavigate} />;
  if (pathname === "/enterprise-solutions") return <EnterpriseSolutions onNavigate={onNavigate} />;
  const service = SERVICES.find((item) => pathname === `/services/${item.slug}`);
  if (service) return <ServicePage item={service} onNavigate={onNavigate} />;
  const industry = INDUSTRIES.find((item) => pathname === `/industries/${item.slug}`);
  if (industry) return <IndustryPage item={industry} onNavigate={onNavigate} />;

  // Phase 39 — the product-first platform pages. Capability routes are resolved from the data set so
  // a page cannot exist without content, and a typo'd slug falls through to the 404 rather than
  // rendering an empty template.
  const capability = capabilityPageFor(pathname);
  if (capability) return <CapabilityPage content={capability} onNavigate={onNavigate} />;

  if (pathname === "/platform") return <PlatformPage onNavigate={onNavigate} />;
  if (pathname === "/solutions") return <SolutionsOverview onNavigate={onNavigate} />;
  if (pathname === "/library") return <LibraryPage onNavigate={onNavigate} />;
  if (pathname === "/product-tour") return <ProductTourPage onNavigate={onNavigate} />;
  if (pathname === "/developers") return <DevelopersPage onNavigate={onNavigate} />;
  if (pathname === "/library/faq") return <FaqPage onNavigate={onNavigate} />;
  if (pathname === "/verify") return <VerifyPage onNavigate={onNavigate} />;
  // Both of these are linked from the primary navigation, so they are real routes rather than
  // reserved paths; a nav item that resolves to the not-found page is a broken promise.
  if (pathname === "/roles/translators") return <TranslatorsPage onNavigate={onNavigate} />;
  if (pathname === "/solutions/document-translation") return <DocumentTranslationPage onNavigate={onNavigate} />;
  if (pathname === "/solutions/software-localization") return <SoftwareLocalizationPage onNavigate={onNavigate} />;
  if (pathname === "/solutions/official-documents") return <OfficialDocumentsPage onNavigate={onNavigate} />;
  if (pathname === "/solutions/quality-and-review") return <QualityReviewPage onNavigate={onNavigate} />;
  if (pathname === "/solutions/lsp") return <LspPage onNavigate={onNavigate} />;
  if (pathname === "/solutions/enterprise") return <EnterprisePage onNavigate={onNavigate} />;
  if (pathname === "/solutions/institutions") return <InstitutionsPage onNavigate={onNavigate} />;
  if (pathname === "/integrations") return <IntegrationsPage onNavigate={onNavigate} />;
  if (pathname === "/security") return <SecurityPage onNavigate={onNavigate} />;
  if (pathname === "/about") return <AboutPage onNavigate={onNavigate} />;
  if (pathname === "/contact") return <ContactPage onNavigate={onNavigate} />;
  if (pathname === "/legal/privacy") return <LegalPage kind="privacy" onNavigate={onNavigate} />;
  if (pathname === "/legal/terms") return <LegalPage kind="terms" onNavigate={onNavigate} />;

  const solution = solutionContentFor(pathname);
  if (solution) return <SolutionPage content={solution} onNavigate={onNavigate} />;

  const feature = featureContentFor(pathname);
  if (feature) return <FeaturePage content={feature} onNavigate={onNavigate} />;

  return <NotFoundPage onNavigate={onNavigate} />;
}

/**
 * Writes the page head.
 *
 * The prerender step (`scripts/prerender-public.mjs`) bakes the same tags into static HTML so a crawler and a social
 * scraper see them without running JavaScript. This client-side pass keeps the document correct after a
 * client-side navigation, which a prerendered file cannot anticipate.
 */
export function applyHead(pathname: string): void {
  const tags = headTagsFor(pathname);
  const titleTag = tags.find((tag) => tag.tag === "title");
  if (titleTag) document.title = titleTag.content ?? "";

  /*
   * This function owns the whole public head, so it clears the whole public head before writing it.
   *
   * The untagged tags matter as much as the tagged ones: a prerendered page arrives with a correct static head, and
   * that head is exactly what this function is about to write again. Removing only what was added at runtime left
   * every prerendered document with two descriptions, two robots directives and two favicons, which is worse than
   * either alone.
   */
  document
    .querySelectorAll(
      [
        "[data-vc-head]",
        'meta[name="description"]',
        'meta[name="robots"]',
        'meta[property^="og:"]',
        'meta[name^="twitter:"]',
        'meta[name="veritascat:jsonld"]',
        'link[rel="canonical"]',
        'link[rel="icon"]',
        'link[rel="apple-touch-icon"]',
      ].join(", ")
    )
    .forEach((node) => node.remove());

  const head = document.head;
  for (const tag of tags) {
    if (tag.tag === "title") continue;
    const element = document.createElement(tag.tag);
    element.setAttribute("data-vc-head", "");
    for (const [key, value] of Object.entries(tag.attrs)) element.setAttribute(key, value);
    if (tag.tag === "meta" && tag.content !== undefined) element.setAttribute("content", tag.content);
    head.appendChild(element);
  }
}

/** Rendered standalone by the prerender script. Kept here so the markup cannot drift from the client. */
export const PublicSiteForPath: React.FC<{ pathname: string }> = ({ pathname }) => (
  <PublicSite pathname={pathname} />
);
