# Preview, staging and production

The same build is deployed to three different kinds of environment, and the difference between them is a
**configuration** difference, not a code difference. Getting that wrong is how a preview deployment ends up in a
search index, or how a "staging" host ends up talking to production.

## The one switch that matters

| Environment | `VITE_PUBLIC_SITE_ORIGIN` | `VITE_PUBLIC_SITE_ALLOW_INDEXING` | Resulting SEO posture |
|---|---|---|---|
| **Preview** (per-PR) | unset | unset | `noindex, nofollow` on every page, `robots.txt` = `Disallow: /`, no canonical, no `og:url`, no `sitemap.xml` |
| **Staging** | the staging origin | unset *(or `false`)* | Same as preview — a staging host is not a publication surface |
| **Production** | the final public origin | `true` **only after owner approval** | `index, follow`, absolute canonical per page, `sitemap.xml`, `Sitemap:` line in `robots.txt` |

Indexing requires **both** variables. Setting only the origin leaves the site closed; setting only the flag leaves it
closed. This is enforced in `src/public/seo.ts` (`INDEXING_ENABLED = RAW_ALLOW_INDEXING === "true" && SITE_ORIGIN.length > 0`)
and asserted by a test, so it cannot be relaxed by editing a dashboard field.

Without an origin there is no canonical URL and no sitemap, because both would contain relative URLs and be ignored.
The prerenderer deletes a stale `sitemap.xml` rather than writing one that looks correct and does nothing.

## What is identical in all three

- The same code, the same 14 routes, the same prerendered HTML, the same `404.html`.
- The same fail-closed defaults: no analytics, no tracking, no cookies set by the site itself.
- The same application shell at `dist/index.html`, so `/` redirects an unauthenticated visitor to `/login`.

## Preview

Every pull request may get a preview deployment. Treat it as **public but unlisted**: the URL is guessable only with
the deployment hash, but it is reachable by anyone who has the link.

- Indexing is off by default and must stay off. A preview that gets indexed pollutes search results with stale copy.
- `VITE_PUBLIC_SITE_ORIGIN` must **not** be set, because a canonical pointing at a production origin from a preview
  host is actively misleading to a crawler.
- The contact page has no form and no submission endpoint in any environment, so a preview cannot accept a message
  that nobody will read.

## Staging

A staging host exists to check the site against the real application without publishing it.

- Indexing stays off. If the staging origin is configured at all, it is configured *without* the approval flag.
- It must not be pointed at production data. This phase makes no staging writes and runs no staging migrations.
- The distinction that matters operationally: **staging is where the hosting contract is proved** — the rewrites,
  `404.html` handling, asset caching and the `/home` document. If a static host is being evaluated, that work happens
  here.

## Production

Not configured by this phase. No DNS, no domain, no deployment, no indexing enablement.

Before production, every item in [`launch-checklist.md`](./launch-checklist.md) must be signed off. The site is
currently **not launch-ready**: the legal pages are unpublished placeholders, the contact channel is not live, and
indexing is disabled.

## Verifying which environment you are looking at

```bash
# What will the site tell a crawler?
curl -s https://<host>/robots.txt

# What does a page claim about itself?
curl -s https://<host>/platform | grep -E 'canonical|name="robots"|og:url'
```

- **Preview / staging:** `Disallow: /`, `noindex, nofollow`, no canonical, no `og:url`.
- **Production, indexing approved:** `Allow: /` plus a `Sitemap:` line, `index, follow`, an absolute canonical.

If a host shows `index, follow` before launch was approved, that is a defect: check which variables were set in that
environment's build.
