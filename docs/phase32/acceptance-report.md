# Phase 32 — platform showcase acceptance report

## Scope and routing

Based on Phase 31 merge `844a6d700fad9be64f3390775ccbff2c6ab50410`. The current Arena branch is the separate Phase 32 branch. `/platform` now presents eight connected capability areas, a simplified workflow, labelled synthetic product illustrations, a keyboard-operable language-direction example, and links to existing product, security and integration pages. Added `/features/terminology` and `/features/delivery-reporting`; both participate in the existing metadata, sitemap and prerender inventory. The existing editor, memory, quality, workflow, security and integration URLs remain available. Unknown public namespace paths still use the public 404; `/`, `/login` and application routes remain outside the public root.

The Phase 31 design system and identity remain in place. No managed-services pages, inquiry processing, payments, registration, new external integrations, backend changes or indexing activation are part of this phase. The new pages contain no live demo or customer data. The capability illustrations are explicitly labelled synthetic and illustrative.

## Evidence and limitations

This is a source-and-test review of implemented functionality, not a claim that each feature is configured on a particular deployment. The evidence references below describe what the repository implements, with operational dependencies and gaps called out:

| Area | Source evidence | Boundaries |
| --- | --- | --- |
| Workspace and direction | `frontend/src/components/CatEditorView.tsx`, `SegmentGrid.tsx`, `RightDock.tsx`; `frontend/src/test/multiformat_workspace_ui.test.tsx` | Source/target direction is handled separately. Format-specific fidelity and PDF extraction limits apply; no universal pixel-identical claim. |
| Memory and terminology | `frontend/src/components/LinguisticResourcesViews.tsx`, `RightDock.tsx`; `backend/app/services/term_service.py`; `backend/tests/integration/test_tm_tmx_tbx_workflow.py` | Preferred/admitted/forbidden terminology supports review and QA; it does not replace human judgement. |
| Workflow and projects | `frontend/src/components/ProjectsAndWorkspace.tsx`, `WorkflowOrchestrationViews.tsx`; `backend/tests/integration/test_phase17_workflow_orchestration.py` | Stage configurations and permissions vary by deployment. |
| Quality | `frontend/src/components/LinguisticQualityViews.tsx`; `backend/tests/integration/test_phase21_linguistic_quality.py`; `docs/phase21-linguistic-quality-mqm.md` | MQM-style profiles, evaluations and adjudication are implemented; automated checks do not replace reviewers. |
| Delivery and reporting | `frontend/src/components/DeliveryAndHandoverViews.tsx`, `ReportingWorkspaceView.tsx`; `backend/tests/integration/test_phase14_delivery_evidence_and_handover.py`, `test_phase16_signed_delivery_attestations.py`, `test_phase22_enterprise_reporting.py` | Unavailable and skipped evidence must not be presented as passed. Eligible attestations and keys require appropriate configuration. Scheduled reporting requires an external scheduler; it is not autonomously started. |
| Identity, administration, API | `frontend/src/components/IdentityFederationView.tsx`, `ApiPlatformView.tsx`; `backend/tests/integration/test_phase24_sso_scim.py`; `docs/phase25-api-platform-implementation.md` | OIDC/SCIM and webhook destinations require configuration. There is no claim of specific third-party connectors or certifications. |

Phase 29 research and Phase 30's original documents were read as planning material alongside the Phase 31 addendum, which corrects known discrepancies. Phase 29.2 business decisions D1/D2/D3, approved service intake and evidence for the optional network figure remain unresolved; they are not invented here. Existing research's unavailable Phase 30.1 correction patch was not reconstructed.

## Verification

- Full frontend suite: **374 passed, 3 skipped** across 31 files (30 passed, 1 skipped). Skips are live-backend dependent. jsdom emits existing `window.scrollTo` warnings.
- `npm run typecheck`: passed. `npm run build`: passed, prerendering 16 public pages plus `404.html`.
- `robots.txt` continues to disallow `/`; no sitemap is emitted without a configured public origin. No dependency or lockfile changes.
- Production bundle: CSS 66.89 kB (13.27 kB gzip), public entry JS 99.71 kB (26.72 kB gzip), React vendor 141.83 kB (45.44 kB gzip), app chunk 786.97 kB (182.03 kB gzip). Phase 31 reference was CSS 60.50 kB and public entry 92.04 kB, uncompressed. Bundle measurements are build output, not real-world performance measurements.
- Local Chromium browser review used production build files fulfilled by request interception, **not a local or remote deployment**. At 375, 390, 768, 1024, 1440 and 1920 px the overview had no document-level horizontal overflow, public API requests, or console/page errors. The mobile menu opened via keyboard and Escape closed it with focus restored; the language-direction example opened with Enter and used an RTL target. Reduced-motion content and no-JS prerendered overview/navigation remained visible.
- Automated axe checks at desktop for `/platform`, `/features/terminology` and `/features/delivery-reporting` reported no violations after correcting contrast in the shared workflow illustration. These automated and spot checks are **not** a complete WCAG 2.2 AA conformance or assistive-technology audit. No live backend, production hosting, deployment rewrite or real customer environment was tested.
- No new dependencies, calls to a public API, marketing integrations, or new image assets were added. `git diff --check` passed before delivery.

## Delivery status

A feature-branch PR is requested for review only; do not merge it as part of this phase. Cloudflare feature previews, if created automatically by a branch push, are not production. Preview availability and CI results should be reported from the actual PR, not inferred here.
