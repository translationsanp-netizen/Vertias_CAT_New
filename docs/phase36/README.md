# Phase 36.1 — Visual Research & Creative Direction

**Branch:** `arena/8e97f853-vertias-cat-new` · **Base:** `cff12e8` (Phase 35 merged)
**Status:** creative direction for owner approval. No site code has been changed.

---

## 1. What was actually audited

This is not a desk exercise. Each finding below was measured against the Phase 35 baseline build
(`frontend/dist`, 37 routes) on this branch.

| Finding | Measurement | Why it matters |
|---|---|---|
| **No webfont is loaded** | Zero `@font-face` rules anywhere in `frontend/src` or `frontend/public`. `--vc-font-display: "Inter", …` resolves to system fallbacks. | The single largest gap between VeritasCAT and RWS/Smartcat/Phrase. Their quality is *mostly typography*. Ours is currently Arial/Helvetica by accident. |
| **No motion system** | 1 `@keyframes` (mobile menu), 11 `transition` declarations across 5 stylesheets, no scroll observation. | The brief's five motion layers do not exist yet — so we are designing them, not repairing them. |
| **CSS has 62 hard-coded colours** | 29 tokens defined and all used, but 62 distinct hex values; `#02719a` appears 41 times raw. | Tokens exist but are bypassed. A new layer would inherit drift. |
| **Layered accretion** | 5 stylesheets, 636 selectors, **103 defined in more than one file** (`.vc-grid--3` three times). | Adding `phase36.css` would make it six layers. 36.2 must *consolidate*, not append. |
| **One repeating rhythm** | 8 sections, each "eyebrow → h2 → 3-up cards". `p31-offering*` matches 8 times. | This is the "card-heavy template feel" the owner named. It is a *structural* problem, not a skin. |
| **Proof gap** | No logo wall, no customer metrics, no testimonials. | Copying the leaders' proof-heavy layout is impossible without fabricating claims. Differentiation must come from **product visualisation + typography + editorial composition**. |
| **No Arabic coverage** | Sandbox ships only DejaVu; no Arabic face in the project. | For a Kabul-based translation institution, a Latin-only type system is an identity error. Added a script-defined Arabic fallback (see §4). |

**Conclusion:** the site's problem is not colour. It is that *nothing is authored at the level of
type, rhythm or evidence*. A palette swap would not fix it.

---

## 2. Competitive analysis (what to learn, what not to copy)

### RWS — `rws.com`
- **Hero:** "Enterprise AI that performs everywhere you grow." — one line, italic emphasis on the verb phrase, restrained. Proof line immediately beneath: *250,000 specialists, 45+ patents*.
- **Structure:** logo marquee → three pillars (Generate / Transform / Protect) → case-study cards.
- **Take:** the *discipline* of one sentence plus one number. Editorial confidence, no decoration.
- **Do not copy:** the logo wall and specialist counts are their asset, not ours.

### Smartcat — `smartcat.com`
- **Hero:** "One AI translation platform for content in any language." Trust badges (GDPR, ISO 27001, SOC II) sit above the fold. Dual CTA with microcopy under each.
- **Structure:** audience tabs → product tabs → content-type switcher → stat cards (70% cost, 85%, 400%) → 16-tool integration grid → testimonial carousel.
- **Take:** *segmented clarity* — the visitor self-selects before reading. Also the best product-screenshot discipline in the category.
- **Do not copy:** stat cards claiming percentage savings, certification badges. We hold neither.

### Phrase — `phrase.com`
- **Hero:** "The world's leading Language Intelligence Platform" — mixes black and bold weights within one sentence. Logo marquee with embedded Case Study CTAs.
- **Structure:** platform pillars as tabs, each full-bleed imagery with long-form copy; CTAs repeated at every scroll depth.
- **Take:** *weight contrast inside a headline* is a cheap, high-value typographic device. Also: commit to imagery at scale.
- **Do not copy:** "world's leading" — a superlative we cannot substantiate.

### Pattern to avoid across all three
Every leader converts through **third-party proof** (logos, badges, customer metrics). VeritasCAT's
legitimate proof is different in kind: **TMU as an operating institution, Afghan Notary Public
status, and a qualified owner-supplied network figure.** Our design must make *evidence of process*
the visual hero instead of borrowed credibility. That is a genuine strategic opening, and it is why
all three directions below are built around the **delivery record**, not around a logo wall.

---

## 3. Three creative directions

Open in a browser (self-contained, fonts embedded locally):
`docs/phase36/direction-a.html` · `direction-b.html` · `direction-c.html`
Rendered evidence: `docs/phase36/screens/` (1440 px desktop + 390 px mobile per direction).

### A — "Institutional Ledger"
**Idea:** the site looks like an institution that keeps records, not a startup that makes promises.
Navy field, faint architectural grid, **Sora** display with **Newsreader italic** carrying the
emotional phrase, glass "delivery record" panel stacked in depth with a verification seal.
- **Type:** Sora (display) + Newsreader italic (accent) + Instrument Sans (body).
- **Layout:** asymmetric 1.02/0.98 split, headline occupies the left column edge-to-edge.
- **Feels like:** a central bank's digital service, a notarial registry, a standards body.
- **Strength:** most *distinctive* and most defensible — nobody in this category looks like this,
  and it makes the notary/attestation story a visual asset rather than a footnote.
- **Risk:** could read as cold/official if the services pages aren't warm; serif accent must be used
  sparingly or it tips into "law firm".

### B — "Evidence at Work"
**Idea:** invert to a warm paper ground; the hero document *is* the product argument. Serif headline,
a real segment-by-segment translation record with a highlighted QA finding, and a rotated REVIEWED
stamp. Motion is a "review sweep" rather than a float.
- **Type:** Newsreader (display, roman + italic) + Instrument Sans (body). No Sora.
- **Layout:** editorial two-column, document overhangs its ground plane slightly.
- **Feels like:** a quality-assured professional publisher; closer to Phrase's editorial confidence
  but warmer and more process-literate.
- **Strength:** best *storytelling* — it explains what the company actually does in one glance, and
  its light tone differentiates instantly from three navy competitors.
- **Risk:** light-ground heroes are harder to make feel "enterprise"; needs a very disciplined
  section rhythm to avoid looking like a blog.

### C — "Operations Console"
**Idea:** lead with the running system. Darkest field, cyan as a live signal, dashboard panels as
the hero asset. Product-led, closest to Smartcat's clarity but far more restrained.
- **Type:** Sora (tight tracking, heavy) + Instrument Sans.
- **Layout:** compact console cluster (progress, workflow, delivery evidence) on the right.
- **Feels like:** developer infrastructure / observability tooling.
- **Strength:** most *credible* for enterprise buyers evaluating capability; easiest to extend into
  36.4 platform pages.
- **Risk:** least differentiated — this is the most crowded visual space in the category, and it
  undersells the human/TMU half of the proposition.

---

## 4. Shared foundations (applies to whichever direction is chosen)

- **Colour.** Navy `#183852` retained as the institutional anchor; cyan `#06BEEF` **never as small
  text on white** (≈2.2:1). It is a fill, a rule, a glow and a dark-ground accent (≈5.5:1 on navy).
  Accent text uses `#02719a`. This is colour math, not taste — it constrains 36.2's token set.
- **Type loading.** Self-hosted variable woff2, `font-display: swap`, subset per script, Arabic
  served through a `unicode-range`-scoped face so Latin pages never download it. Total added weight
  if Sora + Instrument + Newsreader + Arabic ≈ **360 KB** (see `docs/phase36/fonts/`), deferrable and
  subsettable further at 36.2.
- **Arabic.** Verified in-browser that an Arabic face renders correctly alongside Latin in one
  family stack (screenshot: `docs/phase36/screens/script-coverage.png`). Direction B's and A's
  stacks both accept it without change.

---

## 5. Recommendation

**Adopt Direction A as the primary identity, importing Direction B's evidence document as the
product-visualisation language.**

Reasoning:
1. **Uncopyable.** RWS/Smartcat/Phrase all occupy navy-and-dashboard or navy-and-editorial. The
   ledger/registry frame is empty territory in this category *and* it is truthful — TMU and the
   Afghan Notary Public are exactly what a ledger represents.
2. **It converts our weakness into the thesis.** We cannot out-proof them with logos. We can
   out-*record* them: process evidence is something a notarial institution legitimately owns.
3. **It satisfies the brief's own visual language** — navy/cyan, editorial serif, asymmetry,
   layered elements, alternating light/dark — without resorting to card grids.
4. **B's document panel solves the illustration problem.** Real product capability, labelled
   illustrative, and it makes the abstract "platform" concrete. A's coldness is cured by B's warmth
   at the section level (light bands between navy bands).
5. **C is the fallback** if the owner wants maximum enterprise familiarity over distinctiveness.

**Rejected as primary:** pure C (crowded, undersells the human half), pure B (light-ground hero
fights the navy brand equity the owner already approved).

---

## 6. What is still unverified

- **No WCAG 2.2 AA conformance claim.** What was actually run: axe-core (`wcag2a/2aa/21a/21aa/22aa`)
  on all 3 directions × desktop 1440 and mobile 390 → **0 violations, 6/6 viewports**. That is a
  screening result on static concept pages, not conformance. Manual keyboard, screen-reader and
  zoom/reflow testing happens at 36.2/36.7 on the real routes.
- Concept pages use **synthetic** project data. No customer, certification, statistic or accuracy
  claim is made in any direction.
- The "2,000+" figure appears only with the existing owner-supplied, independently-unverified
  qualifier, and never as a platform-user count.
- Fonts are self-hosted from Fontsource; licensing (OFL) to be confirmed in 36.2's dependency note.
- These are static concept pages. They have not been built into the application, and no route on
  the public site has been modified.
