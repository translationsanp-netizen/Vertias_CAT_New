#!/usr/bin/env node
/**
 * Prerender the public website into static HTML.
 *
 * Why this exists: the public site is the top of the funnel, and a client-rendered marketing page is a poor
 * top-of-funnel. A link preview sees nothing, and a crawler sees an empty `<div id="root">`. Prerendering solves
 * both without introducing a second framework: the same React components are rendered once at build time by the
 * script that already has React available, and the output is static HTML that the existing client bundle hydrates
 * (actually: mounts, since the markup is a static snapshot — see the note on `#root` below).
 *
 * What it does NOT do:
 *   - It does not touch `index.html` for the authenticated application. Only `/index.html` and the emitted
 *     `<route>/index.html` files are affected, and the application's own entry is preserved.
 *   - It does not enable indexing. `/robots.txt` and the `robots` meta tag both remain closed unless
 *     `VITE_PUBLIC_SITE_ALLOW_INDEXING=true` *and* an origin are configured.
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
    loader: { ".tsx": "tsx", ".ts": "ts" },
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

  let written = 0;
  for (const page of pages) {
    /*
     * The home page is prerendered to `home.html`; every other page goes to `<route>/index.html`.
     *
     * `dist/index.html` stays exactly what it was: the shell that every authenticated deep link falls back to
     * (`vercel.json` rewrites `/dashboard`, `/projects/...` and so on to it) and that an unauthenticated visitor to
     * `/` boots before being redirected to `/login`. Marketing markup must not enter that document, or a signed-in
     * user opening a workspace URL would see a storefront first. `home.html` is reached at `/home`.
     */
    const target =
      page.path === "/home"
        ? path.join(DIST, "home.html")
        : path.join(DIST, page.path.replace(/^\//, ""), "index.html");
    await mkdir(path.dirname(target), { recursive: true });
    await writeFile(target, inject(shell, page.head, page.html), "utf8");
    written += 1;
  }

  /*
   * `dist/index.html` is the application's own document, and it must stay that way: nothing above is written into it.
   *
   * The application now loads lazily (`main.tsx` imports `./App` dynamically), which is what keeps ~785 kB off every
   * public page. The cost is that the application's chunk is only discovered after the entry module parses, so a
   * signed-in user pays a second round trip. Declaring it here restores the parallel fetch without putting it back on
   * the public pages, which is the whole point: this is the *only* document that preloads it.
   *
   * The filenames come from Vite's manifest, not from a glob. A glob could pick up a stale chunk from an earlier
   * build and preload a file that is no longer referenced by anything.
   */
  const manifestPath = path.join(DIST, ".vite/manifest.json");
  if (existsSync(manifestPath)) {
    const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
    // Vite keys the HTML entry by its source file (`index.html`), not by the module it imports.
    const entry = manifest["index.html"] ?? Object.values(manifest).find((chunk) => chunk.isEntry);
    const appChunk = entry?.dynamicImports
      ?.map((key) => manifest[key])
      .find((chunk) => chunk && chunk.isDynamicEntry);
    if (appChunk?.file) {
      const appDocument = await readFile(path.join(DIST, "index.html"), "utf8");
      if (!appDocument.includes(appChunk.file)) {
        await writeFile(
          path.join(DIST, "index.html"),
          appDocument.replace(
            "</head>",
            `    <link rel="modulepreload" crossorigin href="/${appChunk.file}">\n  </head>`
          ),
          "utf8"
        );
      }
      console.log(`prerender-public: index.html preloads the application chunk (${path.basename(appChunk.file)}).`);
    } else {
      console.error(
        "prerender-public: the manifest names no dynamic entry for the application. If the application stopped being " +
          "imported dynamically, the bundle split has been undone and the public pages are carrying it again."
      );
    }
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
