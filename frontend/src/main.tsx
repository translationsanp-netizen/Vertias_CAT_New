import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./App";
import { PublicSite } from "./public/PublicSite";
import { normalizePath, resolveExperience } from "./public/content";
import { getStoredSessionToken } from "./api/client";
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
 * reads a session beyond the presence of a stored token (see `resolveExperience`). The authenticated application
 * keeps its existing tree, its existing routes and its existing behaviour.
 *
 * The one deliberate change of behaviour is the bare root: `/` now shows the website to a visitor with no session
 * instead of redirecting them to a sign-in form they have no credentials for, and returns a signed-in user to the
 * workspace. `/login` is unchanged and is what every sign-in link points at.
 */
const pathname = normalizePath(window.location.pathname || "/");

// `/home.html` is the prerendered homepage document. On a host without a rewrite it reaches the browser under that
// name; the address bar should read `/` in both branches, so a public visitor's links resolve from the root and a
// signed-in visitor is not left looking at a file name.
if (window.location.pathname === "/home.html") {
  window.history.replaceState(null, "", "/");
}

// Read once, before mounting: a stored token is the only signal used to decide whether `/` means "the website" or
// "back to my workspace". See `resolveExperience` — this selects a shell, it does not authorise anything.
const experience = resolveExperience(pathname, getStoredSessionToken() !== null);

const container = document.getElementById("root")!;

// A prerendered public document (the homepage) is static HTML until this bundle runs. If this visitor resolves to
// the application — they have a session and opened `/` — drop that markup before mounting so no marketing content
// is painted behind the workspace. Without JavaScript the prerendered page remains, which is the point of it.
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
