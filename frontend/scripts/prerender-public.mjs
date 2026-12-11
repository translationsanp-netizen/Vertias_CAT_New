#!/usr/bin/env node
/**
 * Prerender the public website into static HTML, and give the two experiences their own documents.
 *
 * Why this exists: the public site is the top of the funnel, and a client-rendered marketing page is a poor
 * top-of-funnel. A link preview sees nothing, and a crawler sees an empty `<div id="root">`. Prerendering solves
 * both without introducing a second framework: the same React components are rendered once at build time by the
 * script that already has React available, and the output is static HTML that the existing client bundle mounts
 * over (see the note on `#root` below).
 *
 * THE DOCUMENT SWAP
 *
 * Vercel resolves the filesystem before it applies `rewrites`, so `dist/index.html` is always what `/` serves: a
 * rewrite from `/` to a homepage file can never win while `index.html` exists. The only reliable way to make the
 * domain open the homepage is therefore to make `index.html` itself the homepage, and give the application shell
 * its own file:
 *
 *   dist/index.html          ← `/`  the public homepage (prerendered, crawlable, no application code)
 *   dist/app.html            ← the authenticated application shell; `/login`, `/dashboard`, SSO handoffs and every
 *                                 other application path are rewritten to it (see vercel.json)
 *   dist/<route>/index.html  ← every other public page, served directly by the host
 *   dist/404.html            ← the branded not-found document
 *
 * `home.html` is still written as an alias document, because Phase 26/27 host configurations and any link that was
 * shared as `/home.html` must keep resolving; the same bytes are served for `/home`.
 *
 * What it does NOT do:
 *   - It does not enable indexing. `/robots.txt` and the `robots` meta tag both remain closed unless
 *     `VITE_PUBLIC_SITE_ALLOW_INDEXING=true` *and* an origin are configured.
 *   - It does not put application markup in a public document: the application's own preload and the application
 *     chunk are stripped from every public page, and the homepage document contains neither.
 *
 * Usage: node scripts/prerender-public.mjs
 */

import { build } from "esbuild";
import { mkdir, readFile, writeFile, rm } from "node:fs/promises";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const SRC = path.join(ROOT, "src");
const DIST = path.join(ROOT, "dist");
const ENTRY = path.join(HERE, ".prerender-entry.js");
const BUNDLE = path.join(HERE, ".prerender-bundle.cjs");

const ORIGIN = (process.env.VITE_PUBLIC_SITE_ORIGIN ?? "").replace(/\/+$/, "");
const ALLOW_INDEXING = process.env.VITE_PUBLIC_SITE_ALLOW_INDEXING ?? "";

if (!existsSync(DIST)) {
  console.error("prerender-public: dist/ does not exist. Run `npm run build` first.");
  process.exit(1);
}

/**
 * The entry is generated rather than committed so the route list cannot drift from `content.ts`: the module under
 * test is the same one the browser imports.
 */
const ENTRY_SOURCE = `
import { renderToStaticMarkup } from "react-dom/server";
import React from "react";
import { PublicSite } from ${JSON.stringify(path.join(SRC, "public/PublicSite.tsx"))};
import { PAGE_METADATA } from ${JSON.stringify(path.join(SRC, "public/content.ts"))};
import { renderHeadTags, renderSitemap, renderRobots } from ${JSON.stringify(path.join(SRC, "public/seo.ts"))};

export function renderAll() {
  return PAGE_METADATA.map((page) => ({
    path: page.path,
    html: renderToStaticMarkup(React.createElement(PublicSite, { pathname: page.path })),
    head: renderHeadTags(page.path),
  }));
}

/**
 * The site's own "not found" document. Rendered from the same component the client uses, so the static file and the
 * live route cannot disagree, and given a pathname that is deliberately not in the route inventory.
 */
export function renderNotFound(pathname) {
  return {
    html: renderToStaticMarkup(React.createElement(PublicSite, { pathname })),
    head: renderHeadTags(pathname),
  };
}

export function sitemap() { return renderSitemap(); }
export function robots() { return renderRobots(); }
`;

await writeFile(ENTRY, ENTRY_SOURCE, "utf8");

try {
  await build({
    entryPoints: [ENTRY],
    bundle: true,
    platform: "node",
    format: "cjs",
    outfile: BUNDLE,
    /*
     * The public site imports its stylesheet and webfonts. This Node build only needs the JavaScript, so both are
     * stubbed: CSS to an empty module, and .woff2 is never reached because the stub stylesheet has no url() in it.
     * (Vite remains the authority on how those assets are actually emitted for the browser.)
     */
    loader: { ".tsx": "tsx", ".ts": "ts", ".css": "empty" },
    external: ["react", "react-dom", "react-dom/server"],
    jsx: "automatic",
    logLevel: "error",
    define: {
      "import.meta.env": JSON.stringify({
        VITE_PUBLIC_SITE_ORIGIN: ORIGIN,
        VITE_PUBLIC_SITE_ALLOW_INDEXING: ALLOW_INDEXING,
      }),
      "process.env.NODE_ENV": '"production"',
    },
  });

  const require = createRequire(import.meta.url);
  const mod = require(BUNDLE);
  const pages = mod.renderAll();

  const shell = await readFile(path.join(DIST, "index.html"), "utf8");

  /**
   * Replace the document head and the root's contents. The application's `<script type="module">` tag is kept, so
   * the same bundle mounts over the static markup. On the public routes it mounts `PublicSite`; on the others it
   * mounts the application, and the prerendered public markup in those files is irrelevant because `main.tsx`
   * routes by pathname.
   */
  const inject = (html, head, body) => {
    let out = html
      /*
       * Drop the application's `modulepreload`.
       *
       * `index.html` preloads the application chunk so a signed-in visitor does not pay an extra round trip for it
       * (see the `tmu-preload-application-chunk` plugin). Every public document is built from that shell, so without
       * this line each marketing page would preload ~785 kB it will never execute - silently undoing the phase's main
       * result while still passing a naive byte-count check, because a preload is not a `<script>`.
       *
       * The attribute is a marker the build adds for exactly this purpose, so this removes one known tag rather than
       * pattern-matching a hashed filename.
       */
      .replace(/\s*<link rel="modulepreload"[^>]*data-application-preload=""><\/link>\n?/g, "")
      .replace(/\s*<link rel="modulepreload"[^>]*data-application-preload="">\n?/g, "")
      .replace(/<title>[\s\S]*?<\/title>/i, "")
      .replace(/<meta\s+name="description"[^>]*>/i, "")
      // Drop the application shell's icon before adding the public site's own, so a prerendered page carries exactly
      // one icon declaration rather than two competing ones.
      .replace(/<link\s+rel="icon"[^>]*>/i, "")
      .replace("</head>", `    ${head}\n  </head>`);
    if (body) {
      // The marker tells the entry point that this document already contains public markup, so it can be cleared
      // before the application mounts and a signed-in user never sees a marketing page flash past.
      out = out.replace(
        /<div id="root">\s*<\/div>/,
        `<div id="root" data-prerendered="public">${body}</div>`
      );
    }
    return out;
  };

  /**
   * The application shell, to be written as its own document.
   *
   * `index.html` is the homepage now, so the shell has to survive somewhere or every authenticated deep link would
   * 404 at the edge (or, worse, mount the marketing site behind a signed-in user's workspace URL). The shell is the
   * document Vite emitted, minus the two things that belong only to the homepage document: the prerendered public
   * markup is never in it, and the application preload stays (this is the document application visitors get, and the
   * preload is exactly what makes their second round trip disappear).
   */
  await writeFile(path.join(DIST, "app.html"), shell, "utf8");

  let written = 0;
  for (const page of pages) {
    const body = inject(shell, page.head, page.html);
    if (page.path === "/") {
      /*
       * The homepage is written twice: as `index.html`, because that is the file a host serves for `/` and Vercel
       * will not let a rewrite override an existing file, and as `home.html`, which is the name Phase 26/27 host
       * configurations and existing shared links use. Same bytes, so the two can never disagree.
       */
      await writeFile(path.join(DIST, "index.html"), body, "utf8");
      await writeFile(path.join(DIST, "home.html"), body, "utf8");
    } else {
      const target = path.join(DIST, page.path.replace(/^\//, ""), "index.html");
      await mkdir(path.dirname(target), { recursive: true });
      await writeFile(target, body, "utf8");
    }
    written += 1;
  }

  /*
   * `404.html` is the document a static host serves when nothing matches. Without it, a host either returns its own
   * unbranded error page or - worse - a rewrite rule sends the visitor to the application shell, which redirects an
   * unauthenticated visitor to a sign-in form that has nothing to do with the link they followed. Netlify,
   * Cloudflare Pages and GitHub Pages all pick up `404.html` automatically, which is what makes a real 404 status
   * possible on a static host.
   */
  const notFound = mod.renderNotFound("/404");
  const notFoundShell = inject(shell, notFound.head, notFound.html).replace(
    '<div id="root" data-prerendered="public">',
    '<div id="root" data-prerendered="public" data-not-found="">'
  );
  await writeFile(path.join(DIST, "404.html"), notFoundShell, "utf8");

  // Sitemap and robots are generated from the same route inventory, so a new page cannot be forgotten in one and
  // remembered in the other.
  const sitemap = mod.sitemap();
  if (sitemap) {
    await writeFile(path.join(DIST, "sitemap.xml"), sitemap, "utf8");
  } else {
    // No canonical origin: a sitemap would contain relative URLs and be ignored. Saying so is more useful than
    // writing a file that looks right and does nothing.
    await rm(path.join(DIST, "sitemap.xml"), { force: true });
  }
  await writeFile(path.join(DIST, "robots.txt"), mod.robots(), "utf8");

  const indexing = mod.robots().includes("Disallow: /") ? "DISABLED" : "enabled";
  console.log(
    `prerender-public: ${written} pages, robots.txt written, ` +
      `${sitemap ? "sitemap.xml written" : "sitemap.xml skipped (no VITE_PUBLIC_SITE_ORIGIN)"}, ` +
      `indexing ${indexing}.`
  );
} finally {
  await rm(ENTRY, { force: true });
  await rm(BUNDLE, { force: true });
}
