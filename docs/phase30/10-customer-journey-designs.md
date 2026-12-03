# 10 — Customer Journey Designs

**Date:** 2026-12-03. No registration, payment, quotation submission, or third-party service is activated by
this phase.

## 1. Why three journeys, and the rule that keeps them separate

Phase 29.2 established that SaaS subscriptions and managed-service contracts are different products with
different buyers (`phase29-2/06` §1). The website must therefore not run one funnel.

> **Separating rule:** a visitor must never be able to reach a quotation form while believing they are
> requesting software, or a demo form while believing they are requesting translation work. The two
> destinations are cross-linked, never merged.

## 2. Journey A — SaaS customer

| Stage | Visitor | Site | System readiness |
|---|---|---|---|
| **1. Need** | Cannot govern TM, terminology, workflow across projects; or is replacing desktop tooling | — | — |
| **2. Discover** | Lands on `/home`, `/platform`, or a feature page from search | Two-CTA hero; primary CTA = platform | Ready |
| **3. Evaluate** | Reads pillars, opens the four-tab showcase, reads limits | `/platform` → `/platform/{editor,quality,…}` | Ready |
| **4. Compare** | Wants price | `/pricing` — architecture, no figures, "discussed directly" | Ready (honest) |
| **5. Decide to talk** | Requests a demo | `/request-demo` (staged) or `/contact` | **Staged** — form needs a monitored channel |
| **6. Qualify** | Sales conversation: scope, seats, deployment | Offline | Manual |
| **7. Contract** | Licence agreement | Offline | **Does not exist** (`phase29-2/10` item 4) |
| **8. Provision** | Account created, users invited | — | **Does not exist** (no self-service provisioning) |
| **9. Use / renew** | Runs projects; adds seats | In-app | **Entitlements do not exist** |

**The honest boundary, stated on the site:** the journey terminates at *"talk to us."* There is no "Buy
now", no "Start free trial", and no signup. `phase29-2/03` §5 established that publishing a signup flow
without provisioning is a broken promise, and that decision is carried forward unchanged.

**Design consequence:** `/pricing` must be **satisfying without being transactional.** It shows what varies
between plans, what every plan includes, and why enterprise is negotiated — which is genuinely useful even
with no figures.

## 3. Journey B — Managed translation customer

| Stage | Visitor | Site | System readiness |
|---|---|---|---|
| **1. Need** | Documents to translate; no internal capacity or expertise | — | — |
| **2. Discover** | Lands on `/services` or an industry page from search | **Service CTA in hero and header** | Ready |
| **3. Orient** | Checks service type, language pair, subject matter | `/services` catalogue → service page | Ready |
| **4. Assess credibility** | "Who will do this? Can they handle legal/technical?" | `/services/process`, `/professional-network`, `/about` | Ready (qualitative only) |
| **5. Request** | Submits scope | `/request-quote` | **Staged** — needs monitored intake |
| **6. Scope review** | TMU assesses pair, domain, volume, deadline | Offline | **No system** |
| **7. Quotation** | Receives scope, price basis, stages, validity | Offline | **No system** |
| **8. Agreement** | Approves proposal and terms | Offline | **No system** |
| **9. Delivery** | Receives deliverables | — | Partially supported in platform |
| **10. Acceptance** | Reviews, requests corrections, accepts | — | Partial |
| **11. Repeat** | Reorders | Relationship | Manual |

**Where this journey dies today:** stage 5. There is no intake system, so the site can describe services but
cannot yet receive a structured request (`phase29-2/04` §4).

**Design consequence for launch:** until a monitored channel exists, `/request-quote` is a **contact
page with expectations**, not a form. The service pages must still be complete, because a services buyer
reading three service pages and finding no way to make contact is a worse outcome than reading one page and
finding a telephone number.

## 4. Journey C — Integrated enterprise customer

| Stage | Visitor | Site | System readiness |
|---|---|---|---|
| **1. Need** | Needs both controlled operations and delivery capacity | — | — |
| **2. Discover** | Arrives via `/enterprise`, or via an existing TMU service relationship | Secondary CTA / nav item | Ready |
| **3. Understand** | What "both" means: platform scope + service scope | `/enterprise` | Ready |
| **4. Enquire** | "Discuss an arrangement" | `/contact` | Ready (no form needed) |
| **5. Discovery** | Requirements conversation | Offline | Manual |
| **6. Proposal** | Platform configuration + service scope | Offline | **Not productised** |
| **7. Contract** | One master agreement, two schedules | Offline | **Does not exist** |
| **8. Operate** | Customer runs platform; TMU delivers service scope | — | Both exist separately |

**Positioning posture:** Line C is **relationship-led, not website-led** (`phase29-2/05` §6). The page
explains the possibility and routes to a conversation. It must not present a packaged offering, because
none exists.

**Why this is still the strongest long-term journey:** the Phase 29.1 evidence shows institutional buyers
demand named qualified people, independent revision and their own quality evaluation. A platform-plus-
capacity proposal answers that requirement set more completely than either line alone. The journey is
therefore worth designing properly even though it cannot yet be automated.

## 5. The "which one am I?" problem — and its design solution

A visitor may not know whether they want software or services. Three devices address this without adding a
quiz or a wizard:

**Device 1 — the two-offering section** (`06` §3) states both in parallel, with the decision criterion in
the micro-copy: *"Evaluation and licensing discussed directly"* vs *"Every request is scoped and quoted
individually."*

**Device 2 — a routing block on `/contact`:**

| If you… | Then |
|---|---|
| Want to run translation operations yourself | Evaluate the platform → |
| Have documents to translate now | Request a quotation → |
| Need both, for an institution | Discuss an enterprise arrangement → |

**Device 3 — cross-links at the foot of every page** (`07`, cross-page patterns). A visitor who reads the
whole services page and realises they wanted software must have an obvious exit.

**Explicitly rejected:** an interactive "solution finder" quiz. It adds a step, implies the site knows the
answer, and would need content that does not exist.

## 6. Conversion instrumentation — not now

**No analytics, tracking, or CRM may be introduced without owner approval** (governance §11). This means:

- No conversion rate can be measured in Stage 1–6.
- The site cannot attribute enquiries to pages.
- Any claim about conversion performance would be invented.

**Recommendation:** design the CTAs with **consistent, semantic `data-` attributes** (`data-cta="platform"`,
`data-cta="services"`, `data-location="hero|offering|closing"`) so that *if* an approved analytics solution
is added later, the events are already in place and require no markup change. This costs nothing now and
preserves the option — which is the correct trade-off when the instrumentation decision is the owner's.

## 7. Response expectations — the honesty constraint

Every journey ends in a human response, and the site may state a response expectation **only if it is
operationally true**.

| Statement | Permitted? |
|---|---|
| "We will respond within one working day" | Only if that is committed and staffed |
| "Requests are reviewed individually" | **Yes** — true by design |
| "Not every request is accepted" | **Yes** — and required by `phase29-2/04` §5 |
| "Typical turnaround is 48 hours" | **No** — no measured basis |
| "Instant quote" | **No** — no quoting system exists |

Owner decision **D13** (`14` §8) records the response-commitment question.

## 8. Acceptance criteria

1. Three distinct journeys, each reachable in ≤2 clicks from `/home`.
2. No shared funnel: the demo path and the quote path never converge on one form.
3. Every journey's terminus is labelled with what actually happens next.
4. No journey implies a capability that does not exist (registration, payment, instant quote, scheduling).
5. Cross-links present in both directions on every page.
6. CTA `data-` attributes present and consistent, with no analytics service loaded.
