# Phase 26 — VeritasCAT Public Website & Product Launch Experience (design proposal)

**Status: PROPOSAL ONLY.** This proposes the next product phase after the Phase 25 merge. It does not implement, deploy, publish, or authorize a public launch. Phase 26 becomes an implementation phase only after this scope is reviewed and approved.

## 1. Objective

Create a polished, responsive, public-facing product website for **VeritasCAT** that explains the platform to prospective language-service providers, translation teams, enterprise buyers, and integration partners.

The public website is a product-marketing and information experience. It is **not** the authenticated CAT application and must not replace or visually collapse the translator, reviewer/QA, project-manager, administrator, or client workspaces.

## 2. Product and audience positioning

Position VeritasCAT as an enterprise translation-management and computer-assisted translation platform: a controlled workspace for multilingual production, linguistic quality, collaboration, delivery governance, reporting, identity, and integration.

Primary audiences:
- Language-service providers and translation agencies.
- In-house enterprise localization and language teams.
- Translation project managers and operations leaders.
- Translators, reviewers, and linguistic-quality teams.
- Technology and integration partners.

Communicate capabilities accurately. Do not imply an integration, certification, compliance attestation, service-level commitment, language coverage, customer, or production deployment exists unless independently verified and approved for publication.

## 3. Information architecture

| Route | Purpose |
| --- | --- |
| / | Product overview and primary value proposition |
| /platform | Platform capabilities and architecture at a buyer-friendly level |
| /solutions/lsp | Agency and language-service-provider workflows |
| /solutions/enterprise | In-house localization and enterprise workflows |
| /features/cat-editor | CAT editor, segments, inline tags, revisions and RTL workflows |
| /features/translation-memory | Translation memory, terminology and reuse |
| /features/quality | Linguistic quality, review, calibration and QA |
| /features/workflow | Assignments, approvals, SLAs and delivery governance |
| /integrations | API, webhooks, identity and supported interchange — only verified shipped capabilities |
| /security | Security architecture and responsible disclosure/contact route; no unsupported certification claims |
| /about | Product and organization overview with approved factual content |
| /contact | Contact and request-information path |
| /legal/privacy and /legal/terms | Approved legal documents or clearly marked pre-launch placeholders |

Keep navigation concise. Feature detail pages can be grouped under Platform rather than exposing every route in the top-level navigation.

## 4. Homepage content hierarchy

1. Clear headline describing VeritasCAT and the enterprise translation problem it addresses.
2. Concise supporting copy; primary call to action (request a demo / contact) and secondary sign-in link.
3. Product visual or carefully composed product-interface preview using approved, synthetic data only.
4. Core capability groups: CAT production, translation memory and terminology, linguistic quality, workflow and delivery, reporting, and integrations.
5. Audience-specific solution pathways.
6. Trust and security summary with links to detailed, substantiated information.
7. Final contact/demo call to action and complete footer navigation.

No fabricated customer logos, testimonials, usage statistics, performance figures, pricing, awards, or security badges. Avoid unsupported AI promises; describe AI/MT functionality only to the extent it is implemented and enabled.

## 5. Visual and interaction direction

- Institutional, precise, enterprise-grade language-services identity; avoid generic startup templates and exaggerated gradients.
- Use the established visual direction as a starting point: deep navy #183852, cyan #06BEEF, white, and accessible neutral surfaces. Confirm final product brand tokens before implementation.
- Strong typography, restrained motion, generous spacing, clear hierarchy, and meaningful product imagery.
- Responsive layouts for mobile, tablet, and desktop; keyboard-operable navigation, visible focus, semantic landmarks, accessible contrast, reduced-motion support, and descriptive image alternatives.
- Consistent design tokens and reusable components rather than page-by-page styling.

## 6. Application separation and navigation

- Public marketing pages must be separate from authenticated application routes and role-specific portals.
- The public site may link to the existing sign-in entry point, but must not expose protected workspace content or assume a public registration flow exists.
- Do not change authentication, SSO, SCIM, tenant authorization, or session semantics as part of the marketing-site work.
- Keep public assets and routes from importing privileged application state or API credentials.
- Any demo/contact form must use an explicitly approved backend path, validate and rate-limit submissions, protect against spam, and avoid collecting sensitive translation/customer data. If no approved submission backend exists, use a clearly identified contact channel rather than a nonfunctional form.

## 7. SEO, discoverability and sharing

- Unique page titles and descriptions, canonical URLs, Open Graph metadata, social preview image, favicon/app icons, sitemap, and robots policy.
- Semantic headings and crawlable page content; internal links between related capability and solution pages.
- Structured data only where facts are accurate and eligible; do not invent ratings, reviews, prices, or organization details.
- Noindex preview and non-public environments. Production indexing must remain disabled until the owner explicitly approves the public launch and domain.
- No analytics, advertising pixels, third-party tracking, or cookie banner claims without an approved privacy and consent decision.

## 8. Technical approach

- Reuse the existing frontend repository and established build/test toolchain where appropriate, but keep marketing routes and components isolated from authenticated CAT application modules.
- Prefer a lightweight, statically renderable or prerenderable public surface for fast delivery and SEO. Select the exact routing/rendering approach after inspecting the current frontend router and deployment constraints; do not introduce a second framework without a measured need.
- Avoid a new database or Redis dependency for static marketing content.
- External form delivery, CMS, analytics, CRM, paid services, and third-party embeds are out of scope unless separately approved.
- Keep preview deployments non-production and ensure they cannot be mistaken for the approved staging environment.

## 9. Acceptance criteria for the implementation phase

1. All approved public routes render directly on refresh and have working internal navigation.
2. Homepage and core platform/solution/feature pages have complete, reviewed content; no placeholder claims or fabricated proof points.
3. Public site is responsive at common mobile, tablet, and desktop widths.
4. Keyboard navigation, focus visibility, semantic structure, reduced-motion behaviour, and automated accessibility checks are covered.
5. Metadata, canonical URLs, sitemap and robots policy are correct for preview versus production.
6. Sign-in links point to the existing approved application entry point without changing auth flows.
7. Public routes do not leak authenticated data, tenant information, API secrets, or internal operational details.
8. Any contact/demo mechanism is functional, abuse-resistant, privacy-reviewed and backed by an explicitly approved delivery path; otherwise it is a clear contact link.
9. Unit/component tests cover navigation, page rendering, metadata and critical interactions; build, typecheck and relevant existing frontend tests pass.
10. A production-domain and launch checklist is documented, but no production domain, DNS, indexing, analytics, or deployment is changed by the PR.

## 10. Explicit exclusions and governance

- No deployment to production, DNS changes, domain purchase/configuration, or search-engine indexing activation.
- No staging deployment or migration as a side effect of this phase.
- No public self-service account registration, free trial, billing, subscriptions, or pricing commitments unless separately approved.
- No connection to live TMU/ANP systems, legacy VeritasCAT, customer systems, or external identity providers.
- No claims of SOC 2, ISO certification, GDPR certification, data residency, uptime SLA, or other compliance/contractual status without evidence and approval.
- No fabricated screenshots or customer data; all product visuals must use approved synthetic/demo data.

## 11. Delivery sequence

1. Approve this information architecture, positioning, brand tokens and content claims.
2. Inspect the current frontend route structure and choose the least disruptive public-route isolation strategy.
3. Implement the shared public shell, navigation, footer, responsive design tokens and homepage.
4. Implement platform, solution, feature, integration, security, about and contact content pages.
5. Add metadata, sitemap/robots handling, accessibility and regression tests.
6. Open an implementation PR with test evidence and a launch checklist.
7. Keep the implementation unmerged and undeployed until reviewed; public launch remains a separate explicit approval.

**Phase boundary:** Phase 25 is merged. This document proposes Phase 26 as the next phase; it does not mark Phase 26 implemented or authorize public launch.
