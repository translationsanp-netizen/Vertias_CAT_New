import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./App";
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

const experience = resolveExperience(pathname);

const container = document.getElementById("root")!;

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
  root.render(
    <React.StrictMode>
      <App />
    </React.StrictMode>
  );
}
