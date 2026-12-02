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
 * The bare root stays with the application: an unauthenticated visitor to `/` is still redirected to `/login`, which
 * is also where the Phase 24 SSO browser suite enters. The website's home page is served at `/home`.
 */
const pathname = normalizePath(window.location.pathname || "/");

// `/home.html` is the prerendered homepage document. On a host without a rewrite it reaches the browser under that
// name; the address bar should read the public route instead of a file name.
if (window.location.pathname === "/home.html") {
  window.history.replaceState(null, "", "/home");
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
   * changes *when* the module is fetched. `/` and the SSO entry are untouched and still reach the application.
   */
  void import("./App").then(({ App }) => {
    root.render(
      <React.StrictMode>
        <App />
      </React.StrictMode>
    );
  });
}
