# Phase 33 — professional services acceptance report

## Scope and identity

Phase 33 is based on merged Phase 32 commit `0d53a8a25483b170468c24991c5537f364f66b49` and uses the separate Arena feature branch. It adds a services overview, an illustrative managed-project journey, an inquiry-preparation checklist, industry perspectives and an integrated-solutions page while retaining the Phase 31/32 public design language and existing platform pages.

ANP is presented as the institutional foundation, TMU as the operating language-services unit, and VeritasCAT as the technology platform developed by TMU. Software subscriptions, managed human services, and integrated solutions are distinct offerings. Commercial structures and service availability are subject to agreement.

The owner has expressly approved the professional-network positioning of more than 2,000 people. It is identified on the services overview as an **owner-supplied, independently unverified** figure; it is not described as a count of active, registered, available or VeritasCAT-onboarded users. It is not a marketplace claim.

## Routes

- `/services`, `/services/process`, `/services/inquiry`
- `/services/translation`, `/services/certified-official`, `/services/interpretation`, `/services/localization`, `/services/editing-proofreading`, `/services/transcription`
- `/industries` and `/industries/{legal-justice,government-institutions,international-organizations,healthcare-medical,engineering-infrastructure,finance-business,education-research,technology-digital}`
- `/enterprise-solutions`

All 19 routes enter the existing public metadata/prerender inventory; the public inventory now has 35 pages. Existing `/home`, `/platform`, product pages, `/`, `/login`, SSO, authenticated routes and public-namespace 404 behavior remain in place. No authenticated application, backend or dependency files were changed.

## Claims and outstanding decisions

- The owner-supplied institutional positioning and network figure are not independent verification of service capacity, individual qualifications or a particular contract structure. No named customers, logos, endorsements, prices, SLA promises or certifications are presented.
- Specific interpretation modes, remote/on-site arrangements, transcription, language pairs, specialist review and project capacity remain **subject to confirmation**. Sector pages describe potential language challenges and approaches, not evidence of existing clients or completed engagements. Phase 30's conditional service-capacity and legal launch decisions (D5/D10) are not represented as resolved.
- Certified and official translation is described as available only where legally authorised and applicable. Requirements, individual status, authority and receiving-body acceptance are jurisdiction-specific and must be confirmed case by case. No accreditation, government authorization, notarization power, or universal acceptance is claimed.
- The eight-step project journey is illustrative, not a statement that each client or project follows the same process. Review and confidentiality requirements, contractual parties and follow-up terms require project-specific agreement. Phase 29.2 business decisions D1/D2/D3 remain open.
- `/services/inquiry` is an informational checklist only: no form, file upload, email, backend request, CRM, quote, contract or payment submission exists. Online service inquiry is explicitly unavailable until an approved channel and later conversion phase are in place. No customer registration or external service integration was activated.
- Phase 31's reconstructed addendum and Phase 32's evidence review were consulted alongside the Phase 30 service specifications; historical documents and the unavailable original correction patch were not modified or recreated. The owner explicitly approved publication of the otherwise unverified network figure for this phase.

## Verification

- Full frontend suite: **402 passed, 3 skipped**, 31 passed files and 1 skipped (32 total). The skipped tests require a live backend. Existing jsdom `window.scrollTo` warnings remain. Phase 33 adds 28 route, navigation, claim, inquiry, keyboard and responsive/motion regression cases.
- `npm run typecheck`: passed. `npm run build`: passed, prerendering 35 public pages and `404.html`. The default `robots.txt` still disallows `/`; no sitemap was produced without a configured origin. No dependency or lockfile changes.
- Build output: CSS 74.82 kB (14.51 kB gzip), public entry JS 131.85 kB (33.76 kB gzip), React vendor 141.83 kB (45.44 kB gzip), app chunk 785.73 kB (181.81 kB gzip). Phase 32 reference: CSS 66.89 kB and public JS 99.71 kB, uncompressed. These are build sizes, not real-world performance measurements.
- Local Chromium reviewed the production build through intercepted local files, without starting a server or deploying. At 375, 390, 768, 1024, 1440 and 1920 px, `/services` had no document-level horizontal overflow, public API calls or console errors. All 19 new routes were checked at 390 px for a successful render, one H1, no document-level overflow and no forms. Mobile menu keyboard opening, Escape closure and focus restoration passed. No-JavaScript navigation/content and reduced-motion visibility passed.
- Automated desktop axe checks reported no violations on `/services`, `/services/inquiry`, `/services/process`, `/services/certified-official`, `/industries`, `/industries/legal-justice` and `/enterprise-solutions`. This is not a complete WCAG 2.2 AA or assistive-technology audit, nor a test of a live backend, hosting rewrites, legal validity or actual service capacity.
- `git diff --check` passed. No production deployment, DNS, live TMU integration, payment processing, CRM, SMTP, registration or inquiry backend is part of this change. Owner-approved public feature-branch previews are non-production.
