import React from "react";
import ReactDOM from "react-dom/client";
import { PublicSite } from "./public/PublicSite";
import { normalizePath, resolveExperience } from "./public/content";
import "./styles/app.css";

/**
 * Entry point for both experiences.
 *
 * The public marketing site and the authenticated CAT application are two different React roots against the same
 * Vite build. The split happens here, before anything mounts, for one specific reason: `AuthProvider` calls
 * `/api/v1/auth/me` as soon as it mounts and `RequireAuth` redirects to `/login` when that call fails. A public page
 * rendered inside that tree would therefore either make an unauthenticated API request on every marketing page view
 * or bounce a prospective customer to a sign-in form — and in a hardened deployment (where
 * `TMU_CAT_REQUIRE_AUTHENTICATED_SESSION` is true) the redirect is the certain outcome.
 *
 * Deciding here means the public site never mounts an auth provider, never issues a protected request and never
 * reads a session at all. The authenticated application
 * keeps its existing tree, its existing routes and its existing behaviour.
 *
 * Phase 36.5 gives the bare root to the public site: `veritascat.com/` must open the marketing homepage, and
 * `/login` is the application's sign-in entry. That is a behaviour change with a real risk, and it is contained by
 * three properties rather than by hope:
 *
 *   1. A successful login navigates to the role's default route (`/dashboard`, `/handover`), never to `/`.
 *   2. The application's router maps a bare `/` to `/dashboard`, so an application document served at the root still
 *      lands somewhere real.
 *   3. The host serves `/` from `index.html`, which the prerenderer writes as the homepage document, so the root
 *      never reaches the application at all. (The application's shell is `app.html`; see `vercel.json`.)
 */
const pathname = normalizePath(window.location.pathname || "/");

/*
 * The homepage document is `index.html` (see the prerenderer), with `home.html` kept as an identical alias. The
 * address bar should show the canonical public URL, not a file name and not an alias, so both are rewritten to `/`
 * before anything mounts.
 *
 * `replaceState` rather than a redirect: this must not add a history entry, and it must not cost a round trip on a
 * host whose rewrites already resolved the right document.
 */
if (window.location.pathname === "/home.html" || window.location.pathname === "/home") {
  const search = window.location.search;
  const hash = window.location.hash;
  window.history.replaceState(null, "", `/${search}${hash}`);
}

const container = document.getElementById("root")!;

/*
 * `404.html` is the document a static host serves for a path it cannot match, and it is rendered here rather than by
 * the application. Without this case the bundle would treat the requested path as an application route, clear the
 * 404 markup and redirect an unauthenticated visitor to `/login` - so a broken link on the marketing site would end
 * at a sign-in form. The marker is only present in that one file; `/` and every application route are unaffected.
 */
const isNotFoundDocument = container.hasAttribute("data-not-found");
const experience: "public" | "app" = isNotFoundDocument ? "public" : resolveExperience(pathname);

// A prerendered public document is static HTML until this bundle runs. If this document is being used for the
// application, drop that markup before mounting so no marketing content is painted behind the workspace. Without
// JavaScript the prerendered page remains, which is the point of it.
if (experience === "app" && container.dataset.prerendered === "public") {
  container.removeAttribute("data-prerendered");
  container.textContent = "";
}

const root = ReactDOM.createRoot(container);

if (experience === "public") {
  root.render(
    <React.StrictMode>
      <PublicSite pathname={pathname} />
    </React.StrictMode>
  );
} else {
  /*
   * The application is imported dynamically, and this is the whole point of the split.
   *
   * `App` pulls in the entire authenticated product; the public site does not. Importing it statically meant a
   * visitor reading a marketing page downloaded that code and never ran it. With a dynamic import the bundler emits
   * it as a separate chunk, so `/home`, `/platform`, `/security` and the rest fetch only React, the public
   * components and the stylesheet.
   *
   * The application's routing, its auth provider and its behaviour are byte-for-byte what they were: this only
   * changes *when* the module is fetched. The SSO entry and every application route are untouched.
   */
  void import("./App").then(({ App }) => {
    root.render(
      <React.StrictMode>
        <App />
      </React.StrictMode>
    );
  });
}
