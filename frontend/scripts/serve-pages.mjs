#!/usr/bin/env node
/**
 * A local stand-in for Cloudflare Pages, built to the documented semantics.
 *
 * `vite preview` and `python -m http.server` cannot be used to verify this rule set,
 * because both differ from Pages in precisely the way the rule set depends on:
 *
 *   · Neither canonicalises `/app.html` to `/app`.
 *   · Both serve the filesystem before any rule; Pages applies `_redirects` first.
 *
 * A routing bug that only exists on Pages therefore passes on a generic server and
 * fails in production, which is how the redirect loop this script exists to catch was
 * introduced. Running the real `dist/` through this server reproduces Pages' decisions:
 *
 *   1. `_redirects` is consulted before static assets.
 *   2. The FIRST matching rule wins, and a proxy does not re-enter the rules.
 *   3. `200` is a rewrite; anything else is a redirect.
 *   4. `/app.html` is 301'd to `/app` — and a rewrite whose destination is a document
 *      name inherits that canonicalisation, which is what made the old catch-all loop.
 *   5. A file, then `<path>.html`, then `<path>/index.html`.
 *   6. The closest `404.html`, with a 404 status. A root `404.html` disables Pages' SPA
 *      fallback, so an unmatched path never reaches `index.html`.
 *
 * Usage:
 *   node scripts/serve-pages.mjs [--dist dist] [--port 4179]
 *
 * Then:
 *   curl -sI http://127.0.0.1:4179/login     → 200, X-Rewrite-Target: /app
 *   curl -sI http://127.0.0.1:4179/app       → 200 (served from app.html, no rule)
 *   curl -sI http://127.0.0.1:4179/app.html  → 301 → /app
 */

import { createServer } from "node:http";
import { existsSync, readFileSync, statSync } from "node:fs";
import { extname, join, resolve } from "node:path";

const args = process.argv.slice(2);
const flag = (name, fallback) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 && args[index + 1] ? args[index + 1] : fallback;
};

const DIST = resolve(flag("dist", "dist"));
const PORT = Number(flag("port", "4179"));

const CONTENT_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
  ".xml": "application/xml",
  ".txt": "text/plain; charset=utf-8",
};

function loadRules() {
  const path = join(DIST, "_redirects");
  if (!existsSync(path)) {
    console.warn("serve-pages: no _redirects in the output directory; every path will be served as a file");
    return [];
  }
  return readFileSync(path, "utf8")
    .split("\n")
    .map((raw) => raw.trim())
    .filter((line) => line.length > 0 && !line.startsWith("#"))
    .map((line) => {
      const [source, destination, code] = line.split(/\s+/);
      return { source, destination, code: code ? Number(code) : 302 };
    })
    .filter((rule) => rule.source && rule.destination);
}

const RULES = loadRules();

const matches = (source, path) => {
  if (!source.includes("*")) return source === path;
  const [prefix, suffix = ""] = source.split("*");
  return path.startsWith(prefix) && path.endsWith(suffix) && path.length >= prefix.length + suffix.length;
};

/** Pages' canonical resolution: the file, then `<path>.html`, then `<path>/index.html`. */
function resolveAsset(path) {
  const candidate = join(DIST, path.replace(/^\/+/, ""));
  if (path.endsWith("/")) {
    const index = join(candidate, "index.html");
    return existsSync(index) ? index : null;
  }
  if (existsSync(candidate) && statSync(candidate).isFile()) return candidate;
  if (existsSync(`${candidate}.html`)) return `${candidate}.html`;
  const index = join(candidate, "index.html");
  if (existsSync(index)) return index;
  return null;
}

function send(res, status, body, headers = {}) {
  res.writeHead(status, { "Content-Type": "text/plain; charset=utf-8", ...headers, "Content-Length": body.length });
  res.end(body);
}

function serveFile(res, file, status = 200, headers = {}) {
  const body = readFileSync(file);
  res.writeHead(status, {
    "Content-Type": CONTENT_TYPES[extname(file)] || "application/octet-stream",
    ...headers,
    "Content-Length": body.length,
  });
  res.end(body);
}

/** The closest `404.html`, walking up the tree, as Pages does. */
function closest404(path) {
  let probe = join(DIST, path.replace(/^\/+/, ""));
  while (probe.startsWith(DIST)) {
    const candidate = join(probe, "404.html");
    if (existsSync(candidate)) return candidate;
    if (probe === DIST) break;
    probe = resolve(probe, "..");
  }
  const root = join(DIST, "404.html");
  return existsSync(root) ? root : null;
}

const server = createServer((req, res) => {
  const url = new URL(req.url || "/", "http://localhost");
  const path = decodeURIComponent(url.pathname);

  // 1 & 2 — `_redirects` first, first match only.
  const rule = RULES.find((candidate) => matches(candidate.source, path));
  if (rule) {
    if (rule.code === 200) {
      // 3a — a rewrite to a document name inherits Pages' canonicalisation, so it is a
      // redirect to the extensionless form. It is this, not a typo, that looped.
      if (rule.destination.endsWith(".html") && !rule.destination.endsWith("/index.html")) {
        return send(res, 301, "", { Location: rule.destination.slice(0, -".html".length) });
      }
      const target = resolveAsset(rule.destination);
      if (target) return serveFile(res, target, 200, { "X-Rewrite-Target": rule.destination });
      return send(res, 404, "rewrite target missing");
    }
    return send(res, rule.code, "", { Location: rule.destination });
  }

  // 4 — HTML file names are redirected to their extensionless form.
  if (path.endsWith(".html")) {
    return send(res, 301, "", { Location: path.replace(/\.html$/, "").replace(/\/index$/, "/") });
  }

  // 5 — a file, `<path>.html`, or `<path>/index.html`.
  const asset = resolveAsset(path);
  if (asset) return serveFile(res, asset);

  // 6 — the branded 404, which also suppresses the SPA fallback.
  const notFound = closest404(path);
  if (notFound) return serveFile(res, notFound, 404);
  return send(res, 404, "not found");
});

server.listen(PORT, "0.0.0.0", () => {
  console.log(`serve-pages: ${DIST} on :${PORT} with ${RULES.length} rules (Cloudflare Pages semantics)`);
});
