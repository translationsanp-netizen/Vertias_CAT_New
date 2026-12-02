# Phase 26 — Launch readiness checklist

Nothing below is done. This site is **not launch-ready**, and this checklist is the list of things that must be true
before it is. Each item names who has to decide it.

## Blocking — must be resolved before the site is publicly reachable

- [ ] **Indexing decision.** Production indexing is currently disabled and fail-closed: it needs both
      `VITE_PUBLIC_SITE_ORIGIN` and `VITE_PUBLIC_SITE_ALLOW_INDEXING=true`. Enabling it is an owner decision, not a
      build step. Until then every page carries `noindex, nofollow` and `robots.txt` disallows everything.
- [ ] **Canonical origin.** `VITE_PUBLIC_SITE_ORIGIN` must be set to the final origin *before* indexing is enabled.
      Without it there is no canonical URL, no absolute `og:image` and no sitemap.
- [ ] **Privacy notice.** `/legal/privacy` states that no approved notice exists. A reviewed notice, with an effective
      date and a named contact basis, must replace it. **Owner + legal.**
- [ ] **Terms of use.** Same position on `/legal/terms`. **Owner + legal.**
- [ ] **Contact channel.** There is no approved submission endpoint, so `/contact` renders no form — deliberately,
      because a form that silently discards a message is worse than none. Either a backend is approved and built, or a
      monitored mailbox is published. **Owner.**
- [ ] **Where the website lives.** The front page is `/home`, not `/`. The bare `/` still redirects an unauthenticated
      visitor to `/login`, because that is the authenticated platform's entry point and the Phase 24 SSO browser suite
      signs in from there. Moving the website onto `/` is a legitimate choice but requires changing the application's
      entry behaviour and the browser suite's entry contract together, then re-verifying the SSO journey at its new
      URL. **Owner decision; not done in this phase.**
- [ ] **Website root discoverability.** Until `/` is decided, confirm the intended path: a visitor landing on the bare
      domain reaches a sign-in form, and reaches the site only via `/home` or a direct link.

## Required before launch — content and claims

- [ ] Walk `content-to-evidence-matrix.md` and confirm every published claim still matches the code.
- [ ] Confirm no certification, uptime, accuracy, customer-count or language-coverage claim has been added. The
      automated guard (`Phase 26 content honesty`) is a keyword net, not a substitute for review.
- [ ] Decide whether `/about` gains verified company facts. If not, it stays product-intent only.
- [ ] Review the synthetic product previews and keep the visible "synthetic data" labels.

## Required before launch — infrastructure

- [ ] **SPA fallback.** `vercel.json` carries the rewrites, but any other static host needs the same two rules. A plain
      file server returns its own 404 for unknown paths instead of the site's 404 page.
- [ ] **`home.html` rewrite.** Verify on the real host that `/` resolves to the prerendered homepage and not to the
      application shell. This is the single most likely deployment mistake.
- [ ] Confirm `robots.txt` and `sitemap.xml` are generated in the deployed build (both are skipped without an origin).
- [ ] Confirm assets are served with long-lived caching and that `index.html`/`home.html` are not cached.

## Deliberately out of scope for this phase

- Analytics, ad pixels, third-party tracking, cookie consent.
- Pricing, plans, or a commercial contact funnel.
- Customer logos, testimonials, case studies.
- Any change to the authenticated application, its security model, or its deployment.
- DNS, domains, indexing activation, or production/staging infrastructure changes.

## Post-launch verification (once the above are done)

- [ ] Re-run the 14-route × 4-width audit against the deployed origin.
- [ ] Re-check `<title>`, description, robots and canonical on every route over HTTPS.
- [ ] Submit `sitemap.xml` only after indexing is approved and the canonical origin is set.
- [ ] Verify the sign-in link from the header and footer reaches the real application entry point.
