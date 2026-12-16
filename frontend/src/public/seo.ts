/**
 * SEO for the public website.
 *
 * Three deliberate constraints:
 *
 * 1. The canonical origin is configuration, never a literal. A hardcoded production domain in a marketing build is
 *    how a preview deployment starts publishing canonical URLs pointing at a site that does not exist yet.
 * 2. Indexing is opt-in. The default is `noindex, nofollow`; a build only becomes indexable when the owner sets
 *    `VITE_PUBLIC_SITE_ALLOW_INDEXING=true` *and* a canonical origin. That is a launch decision, not a build
 *    accident, and it is enforced here rather than left to a deploy setting someone may copy between environments.
 * 3. No analytics, advertising pixels or third-party embeds are emitted. Adding them is a privacy decision this
 *    phase does not make.
 */

import { PAGE_METADATA, PUBLIC_ROUTE_PATHS, metadataFor } from "./content";

const RAW_SITE_ORIGIN = (import.meta.env.VITE_PUBLIC_SITE_ORIGIN ?? "").trim();
const RAW_ALLOW_INDEXING = (import.meta.env.VITE_PUBLIC_SITE_ALLOW_INDEXING ?? "").trim();

/** Absolute canonical origin with no trailing slash, or "" when unconfigured. */
export const SITE_ORIGIN = RAW_SITE_ORIGIN.replace(/\/+$/, "");

/**
 * Indexing requires both an approved origin and an explicit flag. A preview build that inherits the flag but not
 * the origin still cannot emit a canonical URL, so it stays out of the index — the two conditions fail closed
 * together rather than independently.
 */
export const INDEXING_ENABLED = RAW_ALLOW_INDEXING === "true" && SITE_ORIGIN.length > 0;

export const OG_IMAGE_PATH = "/og/veritascat-og.jpg";

/**
 * Icons for the public documents.
 *
 * Declared here rather than in `index.html` because the public pages are prerendered into their own documents; the
 * application shell keeps whatever head it already had. `favicon.png` is a 64px copy because browsers request
 * `/favicon.ico` by convention and a missing icon is a 404 on every page view.
 */
/**
 * Preloads for the two faces used above the fold.
 *
 * Fonts are emitted under stable names (see `assetFileNames` in vite.config.ts) precisely so this list can be static:
 * a hashed filename is not knowable when this module is prerendered. Newsreader and the Arabic face are deliberately
 * absent — they are only fetched when a page actually renders editorial or Arabic-script text, so preloading them
 * would cost every visitor bytes most pages never use.
 */
export const FONT_PRELOADS: HeadTag[] = [
  { tag: "link", attrs: { rel: "preload", href: "/assets/fonts/sora-latin-wght-normal.woff2", as: "font", type: "font/woff2", crossorigin: "" } },
  { tag: "link", attrs: { rel: "preload", href: "/assets/fonts/instrument-sans-latin-wght-normal.woff2", as: "font", type: "font/woff2", crossorigin: "" } },
];

export const FAVICON_TAGS: HeadTag[] = [
  { tag: "link", attrs: { rel: "icon", type: "image/png", href: "/favicon.png" } },
  { tag: "link", attrs: { rel: "apple-touch-icon", href: "/brand/icon-180.png" } },
];

export function canonicalUrl(pathname: string): string {
  if (!SITE_ORIGIN) return "";
  return pathname === "/" ? `${SITE_ORIGIN}/` : `${SITE_ORIGIN}${pathname}`;
}

export function robotsDirective(): string {
  return INDEXING_ENABLED ? "index, follow" : "noindex, nofollow";
}

export interface HeadTag {
  tag: "title" | "meta" | "link";
  /** Everything that belongs in the attribute list. `content` is deliberately not reachable from here. */
  attrs: Record<string, string>;
  /** The `content` attribute of a `<meta>`, or the text of a `<title>`. One field, read by both consumers. */
  content?: string;
}

/** The complete head for one public page, as data so a test can assert it without parsing the DOM. */
export function headTagsFor(pathname: string): HeadTag[] {
  const meta = metadataFor(pathname);
  const isUnknownPage = !PUBLIC_ROUTE_PATHS.has(meta.path);
  const canonical = canonicalUrl(meta.path);
  const image = SITE_ORIGIN ? `${SITE_ORIGIN}${OG_IMAGE_PATH}` : OG_IMAGE_PATH;

  const tags: HeadTag[] = [
    { tag: "title", attrs: {}, content: meta.title },
    ...FONT_PRELOADS,
    ...FAVICON_TAGS,
    { tag: "meta", attrs: { name: "description" }, content: meta.description },
    // A page that does not exist is not indexable even after launch has approved indexing. Canonicalising a 404 would
    // tell a crawler to treat it as the real thing.
    { tag: "meta", attrs: { name: "robots" }, content: isUnknownPage ? "noindex, nofollow" : robotsDirective() },
    // Social previews are useful even before launch: they are what a reviewer sees when a staging link is shared.
    { tag: "meta", attrs: { property: "og:type" }, content: "website" },
    { tag: "meta", attrs: { property: "og:site_name" }, content: "VeritasCAT" },
    { tag: "meta", attrs: { property: "og:title" }, content: meta.title },
    { tag: "meta", attrs: { property: "og:description" }, content: meta.description },
    { tag: "meta", attrs: { property: "og:image" }, content: image },
    { tag: "meta", attrs: { property: "og:image:width" }, content: "1200" },
    { tag: "meta", attrs: { property: "og:image:height" }, content: "630" },
    { tag: "meta", attrs: { name: "twitter:card" }, content: "summary_large_image" },
    { tag: "meta", attrs: { name: "twitter:title" }, content: meta.title },
    { tag: "meta", attrs: { name: "twitter:description" }, content: meta.description },
    { tag: "meta", attrs: { name: "twitter:image" }, content: image },
  ];

  if (canonical && !isUnknownPage) {
    tags.push({ tag: "link", attrs: { rel: "canonical", href: canonical } });
    tags.push({ tag: "meta", attrs: { property: "og:url" }, content: canonical });
  }

  if (meta.jsonLd) {
    tags.push({
      tag: "meta",
      attrs: { name: "veritascat:jsonld" },
      content: JSON.stringify(meta.jsonLd),
    });
  }

  return tags;
}

/** Serialise head tags to HTML, used by the prerender step and by the document-head writer. */
export function renderHeadTags(pathname: string): string {
  return headTagsFor(pathname)
    .map((tag) => {
      if (tag.tag === "title") return `<title>${escapeHtml(tag.content ?? "")}</title>`;
      const attrs = Object.entries(tag.attrs)
        .map(([key, value]) => `${key}="${escapeHtml(value)}"`)
        .join(" ");
      if (tag.tag === "link") return `<link ${attrs}>`;
      if (tag.content !== undefined) {
        return `<meta ${attrs} content="${escapeHtml(tag.content)}">`;
      }
      return `<meta ${attrs}>`;
    })
    .join("\n    ");
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Sitemap entries. Only real pages are listed, and every URL is absolute.
 *
 * Returns an empty list when no origin is configured, because a sitemap containing relative URLs is invalid and is
 * silently ignored by crawlers rather than reported as an error — emitting one would look correct in review and do
 * nothing. An unconfigured build is also an unindexable build (see `INDEXING_ENABLED`), so there is nothing to
 * advertise yet.
 */
export function sitemapEntries(): Array<{ loc: string; changefreq: string; priority: string }> {
  if (!SITE_ORIGIN) return [];
  return PAGE_METADATA.map((page) => ({
    loc: `${SITE_ORIGIN}${page.path === "/" ? "/" : page.path}`,
    changefreq: page.path === "/" ? "weekly" : "monthly",
    priority: page.path === "/" ? "1.0" : "0.7",
  }));
}

/** The sitemap document, or `null` when no canonical origin is configured. */
export function renderSitemap(): string | null {
  const entries = sitemapEntries();
  if (entries.length === 0) return null;
  const urls = entries
    .map(
      (entry) =>
        `  <url>\n    <loc>${escapeHtml(entry.loc)}</loc>\n    <changefreq>${entry.changefreq}</changefreq>\n    <priority>${entry.priority}</priority>\n  </url>`
    )
    .join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`;
}

export function renderRobots(): string {
  if (!INDEXING_ENABLED) {
    // A preview must not be crawled even if a URL leaks. This is the file-level counterpart of the meta directive.
    return "User-agent: *\nDisallow: /\n";
  }
  return `User-agent: *\nAllow: /\n\nSitemap: ${SITE_ORIGIN}/sitemap.xml\n`;
}
