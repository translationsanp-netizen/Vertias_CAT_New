# Launch readiness checklist

**Status: not launch-ready.** Nothing here is done. Every item below has an explicit acceptance criterion and a named
decider, so "done" is a decision someone can make rather than a feeling.

Legend: **Owner** = product owner · **Legal** = legal review · **Eng** = engineering.

---

## A. Blocking — the site must not be publicly reachable until these are closed

### A1. Indexing approval

**Decider:** Owner
**Current state:** disabled and fail-closed. Every page emits `noindex, nofollow`; `robots.txt` is `Disallow: /`.

**Accept:** owner records written approval for public indexing, *and* the production build sets both
`VITE_PUBLIC_SITE_ORIGIN` and `VITE_PUBLIC_SITE_ALLOW_INDEXING=true`. Verify by:

```bash
curl -s https://<host>/robots.txt          # must print "Allow: /" and a Sitemap: line
curl -s https://<host>/platform | grep -E 'canonical|name="robots"'
#   must print <meta name="robots" content="index, follow"> and an absolute canonical
```

Setting only one of the two variables leaves the site closed on purpose. If a host shows `index, follow` without
approval, that is a defect, not a success.

### A2. Canonical origin

**Decider:** Owner + Eng
**Current state:** `VITE_PUBLIC_SITE_ORIGIN` is unset, so there is no canonical URL, no absolute `og:image` and no
`sitemap.xml`.

**Accept:** the final public origin is decided and set in the production build, and
`dist/sitemap.xml` exists containing **absolute** `<loc>` entries for all 14 routes. Until A1 is approved this can be
set with indexing still disabled.

### A3. Privacy notice

**Decider:** Legal
**Current state:** `/legal/privacy` states plainly that no approved notice exists. No drafted text is presented as
binding.

**Accept:** a reviewed privacy notice is published on `/legal/privacy` stating, at minimum: what the site collects
(and it collects nothing beyond server logs today — no analytics, no cookies set by the site), the lawful basis, the
retention period, the controller identity, and a working contact route for data requests. The notice carries an
effective date. The pre-launch notice block is removed.

### A4. Terms of use

**Decider:** Legal
**Current state:** `/legal/terms` is in the same pre-launch position.

**Accept:** reviewed terms are published with an effective date, and every statement in them is true of the site as
built. The pre-launch notice block is removed.

### A5. Contact channel

**Decider:** Owner
**Current state:** `/contact` renders **no form**. There is no approved submission endpoint.

**Accept:** either

- (a) an approved, monitored submission backend exists and `/contact` posts to it, with spam protection and a stated
  privacy basis, **or**
- (b) a monitored mailbox address is published on `/contact` and the site states an expected response time.

A form that silently discards messages does not satisfy this. Publishing an address nobody reads does not either.

### A6. Where the website lives (the root decision)

**Decider:** Owner
**Current state:** the site's front page is **`/home`**. The bare `/` still redirects an unauthenticated visitor to
`/login`, which is the authenticated platform's entry point and the Phase 24 browser suite's sign-in entry.

**Accept if `/` should become the website:** a decision is recorded, the application's unauthenticated root behaviour
and the Phase 24 browser suite's entry contract are changed **together**, the SSO journey is re-verified end to end at
its new URL, and the whole browser suite passes. Until all of that happens, `/home` is the front page.

**Accept if `/home` stays:** a link to the website is published somewhere a visitor arriving at the bare domain can
reasonably find it (for example on the sign-in page), so the site is not unreachable by construction.

---

## B. Required before launch — claims and content

### B1. Evidence matrix re-walk

**Decider:** Eng + Owner
**Accept:** every row of `docs/phase26/content-to-evidence-matrix.md` is re-checked against the code at the release
commit; every claim still resolves to a file path; no row has moved from "Verified" to "aspirational". Anything that
cannot be re-verified is removed from the site, not reworded into vagueness.

### B2. No fabricated credibility

**Decider:** Owner
**Accept:** the site still contains no customer name or logo, no testimonial, no user or volume count, no accuracy or
benchmark figure, no pricing, no uptime commitment, and no certification badge. The automated guard
(`Phase 26 content honesty`) passes, and a human has read the pages — the guard is a keyword net, not proof.

### B3. Certification wording

**Decider:** Owner
**Accept:** if a SOC 2 / ISO 27001 / equivalent report is ever obtained, it is only published after the report is
approved for public distribution. Until then `/security` keeps its "no certification claim is made" statement.

### B4. Company facts on `/about`

**Decider:** Owner
**Accept:** either verified company facts (legal entity, founding, locations, leadership) are supplied and added, or
`/about` stays deliberately product-intent only. No invented history, headcount, offices or bios at any point.

### B5. Synthetic previews

**Decider:** Eng
**Accept:** every product illustration still carries `role="img"`, an `aria-label`, and a visible "synthetic" note,
and contains no data from a real tenant. Locked by a Phase 27 test.

---

## C. Required before launch — infrastructure

### C1. Static-host contract

**Decider:** Eng
**Accept:** the chosen host implements all five rules in [`hosting.md`](./hosting.md) — prerendered-directory serving,
SPA fallback for the remaining routes, a real 404 through `404.html`, no rewrite for `/`, and `home.html` reachable.
Verified by requesting all 14 routes, three unknown paths and two asset paths against the real host.

### C2. Cache headers

**Decider:** Eng
**Accept:** `index.html`, `home.html`, `404.html` and the prerendered `<route>/index.html` documents are served
`no-cache` (or a very short TTL); `/assets/*` (content-hashed) is served `immutable, max-age=31536000`. A stale
`home.html` is the most likely way a launch is followed by a bug report about "old copy".

### C3. HTTPS and headers

**Decider:** Eng
**Accept:** HTTPS only, and the deployment sets `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`,
`Referrer-Policy: strict-origin-when-cross-origin`, and a `Content-Security-Policy`. The CSP must allow the site's own
scripts and styles and nothing else — the site loads no third-party anything, so the policy can be tight.

### C4. No surprise network traffic

**Decider:** Eng
**Accept:** a network capture of each of the 14 routes shows requests to the site's own origin only — zero `/api/`
calls, zero third-party hosts, zero analytics beacons. Locked partly by a Phase 26 test.

### C5. Preview and staging stay closed

**Decider:** Eng
**Accept:** preview and staging deployments resolve to `noindex, nofollow` and `Disallow: /`. See
[`environments.md`](./environments.md).

---

## D. Post-launch verification

Run after the site is live, in this order:

1. All 14 routes return 200 over HTTPS; an unknown path returns a real 404 and the site's own page.
2. `/` still redirects to `/login`; `/home` still serves the site; `/dashboard` still reaches the application.
3. `<title>`, description, robots and canonical are correct on every route (absolute canonical only if A1 is approved).
4. `sitemap.xml` is fetched successfully by the search console, **only after** indexing approval.
5. The sign-in link in the header and footer reaches the real application entry point.
6. Re-run the responsive and accessibility audit against the deployed origin (14 routes × 3 breakpoints).

---

## What is already done and verified

Recorded so the checklist is not mistaken for "nothing works":

- 14 routes built and prerendered; 42 route×breakpoint combinations audited with zero layout, landmark, heading or
  metadata findings.
- Colour contrast verified programmatically: 155 text/background pairs, 0 below WCAG AA (was 27).
- Keyboard operation of the mobile menu and the navigation dropdowns verified in a real browser; focus rings verified
  visible on light and dark surfaces.
- Indexing is fail-closed and covered by tests.
- `404.html` is generated and verified to return a real 404 with the site's own page.
- The public bundle no longer ships the authenticated application: 999 kB → 232 kB of JavaScript per public page.
