# Phase 30.1 — reconstructed implementation addendum

This is a concise reconstruction of known implementation requirements supplied by the owner and retained audit findings. It is **not** the original 19-file Phase 30.1 correction patch, which was not committed and is no longer accessible. The historical Phase 30 documents remain unchanged; use this addendum where they conflict.

## Business and identity

- Afghan Notary Public (ANP) is the institutional foundation; its Translation Management Unit (TMU) is the operating language-services unit; VeritasCAT is the technology platform. TMU's professional network is managed-services delivery capacity, not a count of platform users.
- Keep the three offerings distinct: subscription-based VeritasCAT software, TMU-managed human translation services, and integrated enterprise solutions combining technology with managed services. Do not present them as one agreed contract or assume a particular provider or commercial structure.
- Phase 29.2 business decisions D1 (revenue priority), D2 (LSP channel conflict), and D3 (contracting entity/structure) remain unresolved. These are distinct from the Phase 30 technical decisions with the same labels. Do not invent their resolution.
- The owner-supplied 2,000+ network figure is unverified and may not be published unless supported by evidence and explicitly approved. Qualitative descriptions can be used without the count, subject to copy approval.
- SaaS pricing and managed-services quotations are separate; no invented prices, response times, contact details, intake capability or commercial commitments. No quotation link until an approved monitored channel exists.

## Design and product constraints

- Recalculate colour contrast from actual foreground/background pairs rather than copying historical ratios; normal text must meet WCAG 2.2 AA. For example, #06BEEF on white is approximately 2.18:1, not 3:1. Focus and other applicable non-text indicators must meet their own criteria.
- Target WCAG 2.2 AA; 3.2.6 Consistent Help and 3.3.7 Redundant Entry are Level A, while 2.4.13 Focus Appearance and 2.3.3 Animation from Interactions are AAA. AAA items may be pursued as additional targets, not misrepresented as AA requirements.
- Honour reduced motion; content must remain visible and usable with JavaScript or animation disabled. Do not hide content while waiting for animation. Mobile compositions must remain readable and consistent with the motion rules; avoid unnecessary parallax and excessive movement.
- Distinguish actual product capabilities from illustrative screens. Label mock interfaces and synthetic data. Verify review and reporting claims against implementation; the applicable separation control requires a different user, not evidence of professional qualification.
- Check actual route inventory, CTA destinations, image paths and behaviour against code. Preserve `/` application/login behaviour, `/login` SSO, public-route isolation from AuthProvider and `/auth/me`, existing public routes, prerendering, metadata, canonical and public 404 behaviour.

## Discrepancies in historical documents

- `00` and `04`/`12` give cyan on white as 3:1; its calculated ratio is about 2.18:1. `12` misidentifies Consistent Help as 2.4.13 and conflates focus appearance levels.
- `06` and `08` specify opacity-zero reveals; `08` requires JS or a fallback to restore visibility. Implement visible-by-default content instead. Mobile and reduced-motion layouts must not depend on hidden animated states.
- `06` proposes `/request-quote`, says "you contract TMU", and describes a "different qualified person". The route/intake and contracting decision are not approved; separation does not establish qualifications. Use safe existing destinations and qualified, non-contractual copy.
- `05` and `14` contain proposed routes and numbered Phase 30 decisions, not a statement that those pages or Phase 29.2 business decisions are implemented or approved. Use the current route and component inventory in source, not historical counts.
- `03`/`18` contain competitor observations based on text-only research; no independent visual, responsive, accessibility, or performance examination is established. Do not treat them as browser-verified design evidence.

## Open dependencies

Owner-approved monitored services intake, commercial terms, pricing, the business decisions above and evidence for the optional network figure remain unresolved. Delivery safeguards for the connected Cloudflare Pages project, its production branch and preview behavior remain a separate dependency; this addendum does not authorize deployment or configuration changes.
