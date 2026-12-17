import { P34_METADATA } from "./phase34content";
import { P33_METADATA } from "./phase33content";

/**
 * Public website content and route inventory.
 *
 * This module is the single source of truth for what the public site says and where it links. Two rules hold
 * throughout, and they are the reason this file exists rather than copy being inlined in JSX:
 *
 * 1. Every capability claim must correspond to code that is merged in this repository. The mapping is recorded in
 *    `docs/phase26-public-website-implementation.md` (content-to-evidence matrix). If a claim cannot be pointed at
 *    an implementation, it is not written here.
 * 2. Nothing that requires an owner decision — pricing, certifications, customer counts, service levels,
 *    production domains, legal text — appears as a statement of fact. Where such a thing is required, the copy
 *    says plainly that it is not yet published.
 */

export interface NavItem {
  label: string;
  to: string;
  description?: string;
  /** Optional mega-menu column grouping. Labels without a group render in one column. */
  group?: string;
  children?: NavItem[];
}

export const SITE_NAME = "VeritasCAT";
export const SITE_TAGLINE = "Translate · Preserve · Deliver";

/** The existing authenticated application entry point. Unchanged by this phase. */
export const SIGN_IN_PATH = "/login";
export const SIGN_IN_LABEL = "Sign in";

export const PRIMARY_NAV: NavItem[] = [
  {
    label: "Platform", to: "/platform", children: [
      { label: "Platform overview", to: "/platform", group: "Overview", description: "Four layers on one shared project record." },
      { label: "Translation production", to: "/platform/translation-production", group: "Produce", description: "Segment editing with document structure and revision state." },
      { label: "Translation memory", to: "/platform/translation-memory", group: "Produce", description: "Explainable leverage across project history." },
      { label: "Terminology", to: "/platform/terminology", group: "Produce", description: "Approved terms, with status by language." },
      { label: "File formats", to: "/platform/file-formats", group: "Produce", description: "24 formats, with structure-aware boundaries." },
      { label: "Review and approval", to: "/platform/review", group: "Control", description: "Recorded decisions that gate delivery." },
      { label: "Quality assurance", to: "/platform/quality", group: "Control", description: "Findings named by rule and located to a segment." },
      { label: "Workflow and lifecycle", to: "/platform/workflow", group: "Control", description: "Validated transitions and business calendars." },
      { label: "Reporting", to: "/platform/reporting", group: "Deliver", description: "Figures derived from records, with definitions." },
      { label: "Delivery integrity", to: "/platform/delivery", group: "Deliver", description: "Hashed packages and conditional attestation." },
    ],
  },
  {
    label: "Solutions", to: "/solutions", children: [
      { label: "Solutions overview", to: "/solutions", group: "By team", description: "Match the platform to the way the team works." },
      { label: "Language service providers", to: "/solutions/lsp", group: "By team", description: "Run client work across projects and linguists." },
      { label: "Enterprise translation teams", to: "/solutions/enterprise", group: "By team", description: "Governed production for your own content." },
      { label: "Institutions and public bodies", to: "/solutions/institutions", group: "By team", description: "Verifiable delivery for accountable documents." },
      { label: "Individual translators", to: "/roles/translators", group: "By team", description: "Granted access, scoped to assignments." },
      { label: "Document translation", to: "/solutions/document-translation", group: "By content", description: "Structure-aware document workflows." },
      { label: "Software resources", to: "/solutions/software-localization", group: "By content", description: "Keys, placeholders and resource formats." },
      { label: "Official documents", to: "/solutions/official-documents", group: "By content", description: "Approval, handover and verification records." },
      { label: "Quality and review", to: "/solutions/quality-and-review", group: "By content", description: "Computed findings and recorded decisions." },
      { label: "Industries", to: "/industries", group: "By industry", description: "Legal, public, technical and regulated contexts." },
    ],
  },
  {
    label: "Services", to: "/services", children: [
      { label: "TMU translation services", to: "/services", group: "Managed services", description: "Human language work coordinated by TMU." },
      { label: "How a managed project runs", to: "/services/process", group: "Managed services", description: "Scope, assignment, review and handover." },
      { label: "Prepare an inquiry", to: "/services/inquiry", group: "Managed services", description: "What to prepare; no online submission is connected." },
      { label: "Translation", to: "/services/translation", group: "Service lines", description: "General and specialist document translation." },
      { label: "Certified and official", to: "/services/certified-official", group: "Service lines", description: "Requirements considered for the receiving body." },
      { label: "Interpretation", to: "/services/interpretation", group: "Service lines", description: "Professional language support, subject to availability." },
      { label: "Editing and proofreading", to: "/services/editing-proofreading", group: "Service lines", description: "Bilingual revision and quality review." },
      { label: "Localization", to: "/services/localization", group: "Service lines", description: "Language, terminology and presentation together." },
      { label: "Integrated enterprise solutions", to: "/enterprise-solutions", group: "Integrated", description: "The platform and the managed service together." },
    ],
  },
  {
    label: "Trust", to: "/security", children: [
      { label: "Security and access", to: "/security", description: "Controls, boundaries and what is not claimed." },
      { label: "Delivery verification", to: "/verify", description: "What a recipient checks, and what it proves." },
      { label: "Capability register", to: "/library", description: "What is verified, limited or not claimed." },
    ],
  },
  {
    label: "Resources", to: "/library", children: [
      { label: "Resource library", to: "/library", group: "Evidence", description: "The small set of artefacts published for review." },
      { label: "Product tour", to: "/product-tour", group: "Evidence", description: "Five chapters from the running application." },
      { label: "Capability register", to: "/library", group: "Trust", description: "What is verified, limited or not claimed." },
      { label: "FAQ", to: "/library/faq", group: "Trust", description: "Procurement questions and honest boundaries." },
    ],
  },
  { label: "Developers", to: "/developers" },
  { label: "Pricing", to: "/pricing" },
  {
    label: "Company", to: "/about", children: [
      { label: "About ANP and TMU", to: "/about", description: "The institution behind the platform." },
      { label: "Contact", to: "/contact", description: "Evaluation, technical and security enquiries." },
      { label: "Commercial overview", to: "/commercial", description: "Software, managed services and integrated engagements." },
      { label: "Privacy notice", to: "/legal/privacy", description: "Publication status of the privacy notice." },
      { label: "Terms of use", to: "/legal/terms", description: "Publication status of the terms of use." },
    ],
  },
];

export const FOOTER_COLUMNS: Array<{ title: string; items: NavItem[] }> = [
  {
    title: "Platform",
    items: [
      { label: "Overview", to: "/platform" },
      { label: "Translation production", to: "/platform/translation-production" },
      { label: "Translation memory", to: "/platform/translation-memory" },
      { label: "Terminology", to: "/platform/terminology" },
      { label: "Review and approval", to: "/platform/review" },
      { label: "Quality assurance", to: "/platform/quality" },
      { label: "Delivery integrity", to: "/platform/delivery" },
      { label: "Reporting", to: "/platform/reporting" },
    ],
  },
  {
    title: "Solutions",
    items: [
      { label: "Solutions overview", to: "/solutions" },
      { label: "Language service providers", to: "/solutions/lsp" },
      { label: "Enterprise teams", to: "/solutions/enterprise" },
      { label: "Individual translators", to: "/roles/translators" },
      { label: "Institutions", to: "/solutions/institutions" },
      { label: "Industries", to: "/industries" },
    ],
  },
  {
    title: "Services & trust",
    items: [
      { label: "TMU managed translation", to: "/services" },
      { label: "How a project runs", to: "/services/process" },
      { label: "Integrated solutions", to: "/enterprise-solutions" },
      { label: "Security", to: "/security" },
      { label: "Delivery verification", to: "/verify" },
      { label: "Resource library", to: "/library" },
    ],
  },
  {
    title: "Company",
    items: [
      { label: "About", to: "/about" },
      { label: "Contact", to: "/contact" },
      { label: "Pricing approach", to: "/pricing" },
      { label: "Commercial overview", to: "/commercial" },
      { label: "Developers and API", to: "/developers" },
      { label: "Legal", to: "/legal/privacy" },
    ],
  },
];

/* ── Capability content ─────────────────────────────────────────────────────── */

export interface Capability {
  id: string;
  title: string;
  summary: string;
  /** Concrete behaviours, each traceable to merged code. */
  points: string[];
  to: string;
}

export const PLATFORM_CAPABILITIES: Capability[] = [
  {
    id: "production",
    title: "Translation production",
    summary:
      "Documents and strings move through a single controlled pipeline: ingestion, segmentation, translation, review, quality evaluation, export and delivery.",
    points: [
      "Ingestion for DOCX, PPTX, XLSX, PDF, IDML, XLIFF and XLIFF 2.x, MQXLIFF, SDLXLIFF, TMX-adjacent XML, PO/gettext, RESX, Android and Apple resource formats, JSON, YAML, Markdown and HTML.",
      "Segmentation, inline tag preservation and per-segment revision history, with source and target side by side.",
      "Round-trip reconstruction of the original package rather than a flattened word-processor file.",
    ],
    to: "/features/cat-editor",
  },
  {
    id: "cat",
    title: "CAT editing",
    summary:
      "A browser-based editing workspace built for professional translation work: segment grid, inline tags, confirmed status and revision-aware updates.",
    points: [
      "Segment statuses from untranslated through confirmed, with revision numbers that reject a stale write.",
      "Inline tag handling that keeps placeholders, formatting and RTL source text intact.",
      "Find and replace across a document, plus export of the translated target.",
    ],
    to: "/features/cat-editor",
  },
  {
    id: "tm",
    title: "Translation memory and terminology",
    summary:
      "Reuse is measured before work starts, not guessed afterwards. Translation memory and a managed termbase are available to the project being worked on.",
    points: [
      "Document leverage analysis reports how much of a document is already covered before translation begins.",
      "Translation memory entries are scoped to an organisation and matched against incoming segments.",
      "Termbase concepts carry per-locale terms, so terminology can be enforced rather than suggested in prose.",
    ],
    to: "/features/translation-memory",
  },
  {
    id: "quality",
    title: "Linguistic quality",
    summary:
      "Quality is a governed process here, not a comment box: versioned MQM-style frameworks, scoring profiles, evaluations, review decisions and adjudication.",
    points: [
      "MQM-style category and severity frameworks with versioned scoring profiles.",
      "Document-level quality evaluation with a persisted record of what was scored and by which profile.",
      "Review decisions and two-sided adjudication that records the merged outcome rather than overwriting a reviewer.",
    ],
    to: "/features/quality",
  },
  {
    id: "workflow",
    title: "Workflow and delivery",
    summary:
      "Work moves through defined stages with assignments, approvals and an auditable transition history.",
    points: [
      "Workflow templates and instances, with stage transitions recorded against the instance.",
      "Assignments for translator, reviewer and project-manager roles, plus delivery handover for client roles.",
      "Service-level tracking with escalation records for windows that are missed.",
    ],
    to: "/features/workflow",
  },
  {
    id: "reporting",
    title: "Reporting and oversight",
    summary:
      "Operational reporting is reproducible: report definitions resolve a date window and produce a stored snapshot rather than a number that changes on refresh.",
    points: [
      "Report snapshots with a resolved period, so the same report can be re-read later and still mean the same thing.",
      "Scheduled report subscriptions with an execution ledger that distinguishes succeeded, failed and missed windows.",
      "Quality analytics across evaluations, adjudications and review outcomes.",
    ],
    to: "/platform",
  },
  {
    id: "identity",
    title: "Identity and access",
    summary:
      "Access is role-scoped and tenant-scoped in the application and in the database, and enterprise identity can be federated into the same model.",
    points: [
      "Roles for platform administration, organisation administration, project management, translation, review and client handover.",
      "OIDC single sign-on with per-organisation identity providers, and SCIM provisioning for directory-driven membership.",
      "TOTP multi-factor authentication with recovery codes and organisation-level MFA policy.",
    ],
    to: "/security",
  },
  {
    id: "api",
    title: "API and webhooks",
    summary:
      "The platform exposes a credential-authenticated API with scoped access, idempotent writes, rate limiting and signed webhook delivery.",
    points: [
      "Bearer credentials with a closed scope vocabulary, one-time secret reveal and terminal revocation.",
      "Idempotency keys that return the original outcome on replay and refuse a conflicting body.",
      "Signed webhook deliveries with bounded retry, append-only attempt history and terminal dead-lettering.",
    ],
    to: "/integrations",
  },
];

export interface FeaturePageContent {
  path: string;
  eyebrow: string;
  title: string;
  lede: string;
  /** Why the capability matters commercially, not a restatement of the feature list. */
  sections: Array<{ heading: string; body: string[]; points?: string[] }>;
  related: NavItem[];
}

export const FEATURE_PAGES: FeaturePageContent[] = [
  {
    path: "/features/terminology",
    eyebrow: "Terminology management",
    title: "Terminology that stays connected to the work",
    lede: "Manage multilingual terminology as concepts, bring recognised terms into the editor and use quality checks to identify terminology issues for review.",
    sections: [
      { heading: "Build a shared terminology resource", body: ["Termbases organise concepts and their terms by locale. Teams can create and curate resources, and exchange terminology using TBX and CSV."], points: ["Concept-oriented termbases", "Terms associated with individual locales", "TBX and CSV import and export"] },
      { heading: "Put terminology in context", body: ["The editor surfaces recognised terminology alongside the segment, so translators can consult relevant terms while working. Preferred, admitted and forbidden terms can be used in terminology QA."], points: ["Recognised terms in the editor", "Preferred, admitted and forbidden term designations", "Terminology checks for reviewer attention"] },
      { heading: "A reviewable process", body: ["Terminology checks support consistency; they do not replace a linguist's judgement. Access and available actions depend on role and project assignments."] },
    ],
    related: [{ label: "Translation memory", to: "/features/translation-memory" }, { label: "Linguistic quality", to: "/features/quality" }, { label: "Platform overview", to: "/platform" }],
  },
  {
    path: "/features/delivery-reporting",
    eyebrow: "Delivery and reporting",
    title: "Delivery evidence and operational visibility",
    lede: "Bring deliverables, verification evidence and reporting together so project teams and authorised clients can follow the work through handover.",
    sections: [
      { heading: "A recorded handover", body: ["Delivery packages record their contents and associated evidence. The client handover view exposes authorised deliverables and verification information without opening production workspaces."], points: ["Recorded package contents and delivery history", "Client-scoped handover and acknowledgement", "Export validation evidence, with unavailable or skipped checks identified"] },
      { heading: "Verification with context", body: ["Eligible packages can carry signed attestations that support independent verification using the public key. A signature is not a certification or a promise that every possible quality check was performed."], points: ["Signed package attestations where configured", "Independent verification of signed package evidence"] },
      { heading: "See operational state", body: ["Reporting supports stored snapshots and quality analytics. Scheduled report execution requires an externally configured scheduler; the platform does not run one automatically."], points: ["Report definitions and stored snapshots", "Quality and review reporting", "Scheduled execution requires external configuration"] },
    ],
    related: [{ label: "Workflow and delivery", to: "/features/workflow" }, { label: "Linguistic quality", to: "/features/quality" }, { label: "Platform overview", to: "/platform" }],
  },
  {
    path: "/features/cat-editor",
    eyebrow: "Capability",
    title: "A CAT editor built for professional throughput",
    lede:
      "Translation work happens in a segment grid that keeps source, target, context and history in one view — so a linguist can move quickly without losing the detail that makes a translation defensible.",
    sections: [
      {
        heading: "Segment-level work, not a word-processor document",
        body: [
          "Each segment is a unit with its own state: source text, current target, translation status and a revision number. Updating a segment writes a new revision instead of overwriting the old one, and a write that was based on a stale revision is rejected rather than silently applied.",
          "That matters in practice. Two reviewers working the same document is a normal event, and the failure mode of a last-write-wins editor is that one reviewer's work disappears without a trace. Here the conflict is visible and the history survives.",
        ],
      },
      {
        heading: "Inline tags and real document structure",
        body: [
          "Formatting, placeholders and protected content are carried as inline tags rather than flattened into the text. Translators see the tag structure they must preserve, and the export reconstructs the original package rather than emitting a plain document.",
        ],
        points: [
          "Inline tag rendering with source/target alignment in the editor",
          "Per-segment revision history and revision-aware updates",
          "Find and replace across a document",
          "Right-to-left source and target handling",
        ],
      },
      {
        heading: "Context that survives the handoff",
        body: [
          "A translator moving into a document can open the preview and the segment view together, see which segments are confirmed, and read the reviewer's decisions without leaving the work. Project managers get the same state as an operational view rather than as a request to a translator for a status update.",
        ],
      },
    ],
    related: [
      { label: "Translation memory and terminology", to: "/features/translation-memory" },
      { label: "Linguistic quality", to: "/features/quality" },
      { label: "Workflow and delivery", to: "/features/workflow" },
    ],
  },
  {
    path: "/features/translation-memory",
    eyebrow: "Capability",
    title: "Reuse that is measured before you pay for the words",
    lede:
      "Translation memory and terminology turn a new document into a smaller job. The platform reports the overlap up front, so a quote, a schedule and a linguist's first hour are based on the same number.",
    sections: [
      {
        heading: "Leverage before the work, not after",
        body: [
          "Before translation begins, the platform analyses a document against existing translation memory and reports how much is already covered. Project managers can see the shape of the work — new text, repeated text, segments that will need attention — without asking a translator to estimate it.",
          "The same analysis explains why a document that looks large is sometimes small, which is the difference between a competitive quote and a defensive one.",
        ],
      },
      {
        heading: "Terminology as a controlled resource",
        body: [
          "Termbase concepts carry a term per locale. Because terminology is modelled as concepts with per-locale terms rather than a flat word list, a project can hold a consistent term in several target languages at once and keep it consistent across translators.",
        ],
        points: [
          "Organisation-scoped translation memory used during editing",
          "Document leverage analysis before translation starts",
          "Termbase concepts with per-locale terms",
          "Term consistency across the documents of a project",
        ],
      },
      {
        heading: "Powered by the work you already did",
        body: [
          "Memory is a by-product of production rather than a separate data-entry task. Confirmed work becomes reusable, which means the platform's value compounds with each delivered project instead of resetting on the next one.",
        ],
      },
    ],
    related: [
      { label: "CAT editor", to: "/features/cat-editor" },
      { label: "Linguistic quality", to: "/features/quality" },
      { label: "Platform overview", to: "/platform" },
    ],
  },
  {
    path: "/features/quality",
    eyebrow: "Capability",
    title: "Linguistic quality you can audit",
    lede:
      "Quality scoring in VeritasCAT is a governed process with a versioned framework, a persisted evaluation and a recorded decision. The result is evidence, not an opinion in an email thread.",
    sections: [
      {
        heading: "A framework, not an improvised rubric",
        body: [
          "Evaluations are scored against MQM-style frameworks: categories and severities defined once and applied consistently. Scoring profiles are versioned, so an evaluation performed last quarter can be read in the context of the profile that produced it.",
          "That versioning is the difference between a quality programme and a number that drifts whenever someone edits the rubric.",
        ],
      },
      {
        heading: "Review, decisions and adjudication",
        body: [
          "Reviewers record decisions against documents and segments. Where two reviewers disagree, adjudication records both sides and a merged outcome rather than letting the last person to save the record win. The adjudication pair is canonical and order-independent, which means the same disagreement is identifiable however it was reported.",
        ],
        points: [
          "MQM-style category and severity frameworks",
          "Versioned scoring profiles applied to persisted evaluations",
          "Review decisions with a recorded outcome",
          "Two-sided adjudication with an explicit merged result",
          "Quality analytics across evaluations and review outcomes",
        ],
      },
      {
        heading: "Automated checks alongside human judgement",
        body: [
          "Segment-level QA checks run against the document — placeholders, tag integrity, terminology and consistency rules — and surface as a summary a reviewer can work through. Automated checks narrow the review; they do not replace the reviewer, and the platform does not present them as though they did.",
        ],
      },
    ],
    related: [
      { label: "Workflow and delivery", to: "/features/workflow" },
      { label: "CAT editor", to: "/features/cat-editor" },
      { label: "Platform overview", to: "/platform" },
    ],
  },
  {
    path: "/features/workflow",
    eyebrow: "Capability",
    title: "Workflow, approvals and delivery evidence",
    lede:
      "Translation is a sequence of handoffs, and most operational risk sits between them. VeritasCAT models the sequence explicitly: stages, assignments, approvals, deadlines and the record of what actually moved.",
    sections: [
      {
        heading: "Stages with a history",
        body: [
          "Projects run against workflow templates and instances. Each transition is recorded against the instance with the stage it left and the stage it entered, so the operational history is a sequence of facts rather than a status field that has been overwritten.",
        ],
      },
      {
        heading: "Assignments and roles",
        body: [
          "Work is assigned to named roles — translator, reviewer, project manager — and the application enforces the role boundary in the same place the navigation reflects it. A client sees handover and deliverables; a translator sees the work assigned to them.",
        ],
        points: [
          "Workflow templates and instances with recorded stage transitions",
          "Role-scoped assignment of translation and review work",
          "Client handover view separated from production views",
          "Service-level tracking with escalation records",
        ],
      },
      {
        heading: "Delivery you can stand behind",
        body: [
          "Delivery assembles a package, records what it contains and verifies the assembled result before it is handed over. Package evidence can be signed and independently verified, so a deliverable can be tied to the content it was built from rather than trusted on the strength of an email.",
        ],
        points: [
          "Delivery packages with recorded contents and verification",
          "Signed package evidence with a public verification key",
          "Export validation before a deliverable is released",
        ],
      },
    ],
    related: [
      { label: "Linguistic quality", to: "/features/quality" },
      { label: "Integrations", to: "/integrations" },
      { label: "Platform overview", to: "/platform" },
    ],
  },
];

export interface SolutionContent {
  path: string;
  eyebrow: string;
  title: string;
  lede: string;
  problems: Array<{ title: string; body: string }>;
  outcomes: string[];
  related: NavItem[];
}

export const SOLUTION_PAGES: SolutionContent[] = [
  {
    path: "/solutions/lsp",
    eyebrow: "Solutions · Language service providers",
    title: "Run more projects without adding more coordination",
    lede:
      "Language service providers are paid for throughput and judged on consistency. VeritasCAT concentrates the coordination work — assignment, terminology, quality, delivery — into the same system that holds the work itself.",
    problems: [
      {
        title: "Project state scattered across inboxes",
        body: "When the authoritative status of a job lives in a project manager's mailbox, every status question costs time and every handover risks a gap. Workflow stages, assignments and transitions are recorded once and read by everyone who is entitled to see them.",
      },
      {
        title: "Terminology drift across a large team",
        body: "Freelance and in-house linguists working the same account will diverge unless terminology is a controlled resource. Termbase concepts with per-locale terms keep a term consistent across languages and across the people translating them.",
      },
      {
        title: "Quality that is hard to evidence to a client",
        body: "A client asking how quality is assured needs more than a promise. Versioned scoring frameworks, persisted evaluations and recorded review decisions produce a trail that can be shown rather than described.",
      },
      {
        title: "Delivery disputes after the fact",
        body: "Disagreements about what was delivered are expensive precisely because they are unanswerable later. Recorded package contents and signed delivery evidence make the question answerable.",
      },
    ],
    outcomes: [
      "One operational view of every project, its stage and its owner",
      "Terminology and translation memory shared across the whole delivery team",
      "Quality recorded as evidence rather than reconstructed from memory",
      "Delivery that can be verified against what was assembled",
    ],
    related: [
      { label: "Enterprise localization", to: "/solutions/enterprise" },
      { label: "Workflow and delivery", to: "/features/workflow" },
      { label: "Linguistic quality", to: "/features/quality" },
    ],
  },
  {
    path: "/solutions/enterprise",
    eyebrow: "Solutions · Enterprise localization",
    title: "Centralized multilingual production with governed access",
    lede:
      "Enterprise localization teams are asked to move faster while explaining exactly who can see what. VeritasCAT treats access, workflow and reporting as one governed system rather than three integrations.",
    problems: [
      {
        title: "Who can see which content",
        body: "Translation content is often commercially sensitive. Access is scoped by organisation and by role, and the restriction is enforced in the application and in the database rather than hidden in the interface.",
      },
      {
        title: "Identity that already exists",
        body: "Enterprise teams rarely want another set of credentials. OIDC single sign-on attaches the platform to an organisation's identity provider, and SCIM provisioning lets directory membership drive access. Multi-factor authentication can be required at the organisation level.",
      },
      {
        title: "Reporting that survives a board meeting",
        body: "A number that changes when you refresh it cannot be quoted. Report definitions resolve a window and store a snapshot with the period it represents, so the report you discussed is the report you can read again.",
      },
      {
        title: "Integrating with systems you already run",
        body: "A credential-authenticated API with a closed scope vocabulary and signed webhook events lets internal systems read and react without a bespoke integration per tool.",
      },
    ],
    outcomes: [
      "Role and tenant separation enforced below the interface",
      "Federated sign-in and directory-driven provisioning",
      "Reproducible reporting with stored snapshots",
      "Scoped API access and signed event delivery",
    ],
    related: [
      { label: "Language service providers", to: "/solutions/lsp" },
      { label: "Security", to: "/security" },
      { label: "Integrations", to: "/integrations" },
    ],
  },
];

/* ── Route inventory ────────────────────────────────────────────────────────── */

export interface PageMeta {
  path: string;
  title: string;
  description: string;
  /** Structured data emitted alongside the document head, when accurate. */
  jsonLd?: Record<string, unknown>;
}

export const PAGE_METADATA: PageMeta[] = [
  ...P34_METADATA,
  ...P33_METADATA,
  {
    /**
     * Phase 36.3.2 prototype. Deliberately NOT linked from the site chrome: it is
     * a review artefact for the owner, reached by URL, and it must not become part
     * of the public information architecture by accident. It is a real route so it
     * can be prerendered, indexed closed, and reviewed on a feature preview
     * exactly as the homepage would be.
     */
    path: "/home/prototype",
    title: "Motion prototype — VeritasCAT",
    description:
      "Interactive motion prototype of the VeritasCAT hero and translation workspace demonstration.",
  },
  {
    /*
     * The homepage is the ROOT of the public site.
     *
     * This reverses an earlier decision that gave `/` to the authenticated
     * application. The owner's requirement is that `veritascat.com` opens the
     * public homepage, so `/` is now a public route and `/home` becomes a
     * compatibility alias that canonicalises to `/`.
     */
    path: "/",
    title: "VeritasCAT — Enterprise CAT & translation management",
    description:
      "VeritasCAT is an enterprise CAT and translation management platform for LSPs and translation teams: translation memory, terminology, review, quality and verifiable delivery.",
  },
  {
    /*
     * The compatibility alias.
     *
     * `/home` has been the homepage's public URL since Phase 26 and is linked from
     * elsewhere in the estate. It must keep rendering the homepage rather than
     * becoming a 404, so it stays a real route in the inventory; its canonical URL
     * points at `/`, which is what tells a crawler (and `canonicalPublicPath`)
     * which of the two addresses counts.
     */
    path: "/home",
    title: "VeritasCAT — Enterprise CAT & translation management",
    description:
      "VeritasCAT is an enterprise CAT and translation management platform for LSPs and translation teams: translation memory, terminology, review, quality and verifiable delivery.",
  },
  {
    path: "/platform",
    title: "Platform overview — VeritasCAT",
    description:
      "VeritasCAT is a CAT and translation management platform: translation, review, terminology, quality and delivery share one set of records.",
  },
  {
    path: "/solutions",
    title: "Solutions — VeritasCAT",
    description:
      "VeritasCAT for language service providers, enterprise translation teams, individual translators and institutions: one platform, scoped to the way each team works.",
  },
  {
    path: "/library",
    title: "Resource library — VeritasCAT",
    description:
      "Product demonstrations, the published capability register, delivery verification and security documentation for the VeritasCAT platform.",
  },
  /*
   * Phase 39 capability pages.
   *
   * Each one is a real route with its own title and description, so it prerenders as a crawlable
   * document rather than relying on client-side rendering. The list here is the routing inventory;
   * the page content lives in `pages/CapabilityPages.tsx` and a path is only routable if both agree.
   */
  {
    path: "/platform/translation-production",
    title: "Translation production — VeritasCAT",
    description:
      "Segment-level translation with document structure preserved, per-segment revision history, translation memory leverage and terminology checking.",
  },
  {
    path: "/platform/review",
    title: "Review and approval — VeritasCAT",
    description:
      "A reviewer queue with attributed, dated decisions that gate delivery. Review is a recorded decision, not a comment thread.",
  },
  {
    path: "/platform/quality",
    title: "Quality assurance — VeritasCAT",
    description:
      "Deterministic quality findings computed against the source file and the approved termbase, each naming its rule and the segment it applies to.",
  },
  {
    path: "/platform/translation-memory",
    title: "Translation memory — VeritasCAT",
    description:
      "Organisation-scoped translation memories with explainable match scoring and concordance search across project history.",
  },
  {
    path: "/platform/terminology",
    title: "Terminology — VeritasCAT",
    description:
      "Approved concepts with preferred, admitted and forbidden terms per language. The termbase is what quality checking measures against.",
  },
  {
    path: "/platform/delivery",
    title: "Delivery integrity — VeritasCAT",
    description:
      "Hashed delivery packages with immutable state history and, where signing is configured, an Ed25519 attestation the recipient verifies independently.",
  },
  {
    path: "/platform/reporting",
    title: "Reporting — VeritasCAT",
    description:
      "Five report families computed by query over a stated period and scope, with the metric definitions attached to the figures.",
  },
  {
    path: "/platform/workflow",
    title: "Workflow and lifecycle — VeritasCAT",
    description:
      "Per-document lifecycle state with validated transitions, versioned process templates and due dates resolved against business calendars.",
  },
  {
    path: "/platform/file-formats",
    title: "File formats — VeritasCAT",
    description:
      "The 24 document and resource formats reported by the running VeritasCAT system, their structure-aware workflows and their explicit boundaries.",
  },
  {
    path: "/solutions/document-translation",
    title: "Document translation — VeritasCAT",
    description:
      "Structure-aware document translation with source identity, segment context and round-trip formats, including explicit fidelity boundaries.",
  },
  {
    path: "/solutions/software-localization",
    title: "Software localization — VeritasCAT",
    description:
      "Software resource localization for Android, Apple, XLIFF, PO, RESX, JSON and YAML, with keys, placeholders and inline markup preserved.",
  },
  {
    path: "/solutions/official-documents",
    title: "Official documents — VeritasCAT",
    description:
      "Review, approved revision, package integrity and conditional delivery attestation for accountable official documents.",
  },
  {
    path: "/solutions/quality-and-review",
    title: "Quality and review — VeritasCAT",
    description:
      "Deterministic quality findings, recorded reviewer decisions and reporting over the same document revision.",
  },
  {
    path: "/developers",
    title: "Developers and API — VeritasCAT",
    description:
      "The VeritasCAT API surface: scoped credentials, idempotent writes, signed webhooks and configuration-gated OIDC and SCIM identity.",
  },
  {
    path: "/product-tour",
    title: "Product tour — VeritasCAT",
    description:
      "Five chapters from the running VeritasCAT application: project control, translation, review, quality and delivery, with captions and boundaries.",
  },
  {
    path: "/library/faq",
    title: "FAQ — VeritasCAT",
    description:
      "Procurement questions about the VeritasCAT platform, its formats, conditional signing, security boundaries and relationship to TMU managed services.",
  },
  {
    path: "/verify",
    title: "Verify a delivery — VeritasCAT",
    description:
      "How a recipient independently verifies a VeritasCAT delivery: what is signed, how to check it, what signing requires, and what verification does not prove.",
  },
  {
    path: "/solutions/institutions",
    title: "Verifiable delivery for accountable documents — VeritasCAT",
    description:
      "How institutions establish what was delivered: hashed packages, recorded approvals, conditional attestation and a documented verification process.",
  },
  {
    path: "/roles/translators",
    title: "Individual translators: a scoped workspace — VeritasCAT",
    description:
      "How a translator works inside VeritasCAT: a queue scoped to their own assignments, revision history and explainable memory matches. Access is granted by an organisation.",
  },
  {
    path: "/solutions/lsp",
    title: "For language service providers — VeritasCAT",
    description:
      "Project operations, linguist collaboration, terminology control, linguistic quality and verifiable delivery for translation agencies and language service providers.",
  },
  {
    path: "/solutions/enterprise",
    title: "For enterprise localization teams — VeritasCAT",
    description:
      "Centralized multilingual production with role and tenant separation, federated identity, directory provisioning, reproducible reporting and scoped API access.",
  },
  {
    path: "/features/cat-editor",
    title: "CAT editor — VeritasCAT",
    description:
      "A professional CAT editing workspace: segment grid, inline tag preservation, revision-aware updates, per-segment history and round-trip document export.",
  },
  {
    path: "/features/translation-memory",
    title: "Translation memory and terminology — VeritasCAT",
    description:
      "Measure leverage before translation begins, reuse organisation-scoped translation memory during editing, and hold terminology consistent with per-locale termbase concepts.",
  },
  {
    path: "/features/terminology",
    title: "Terminology management — VeritasCAT",
    description: "Manage multilingual terminology concepts, recognise terms in the editor and support terminology quality review.",
  },
  {
    path: "/features/delivery-reporting",
    title: "Delivery evidence and reporting — VeritasCAT",
    description: "Explore client handover, delivery verification evidence, signed attestations and operational reporting.",
  },
  {
    path: "/features/quality",
    title: "Linguistic quality management — VeritasCAT",
    description:
      "Versioned MQM-style frameworks, persisted evaluations, recorded review decisions and two-sided adjudication — linguistic quality recorded as auditable evidence.",
  },
  {
    path: "/features/workflow",
    title: "Workflow, approvals and delivery — VeritasCAT",
    description:
      "Workflow templates and instances, role-scoped assignments, service-level tracking, delivery packaging and signed package evidence with an auditable transition history.",
  },
  {
    path: "/integrations",
    title: "Integrations and API — VeritasCAT",
    description:
      "Credential-authenticated API access with a closed scope vocabulary, idempotent writes, rate limiting, signed webhook events, OIDC single sign-on and SCIM provisioning.",
  },
  {
    path: "/security",
    title: "Security and access control — VeritasCAT",
    description:
      "How VeritasCAT approaches security: tenant-scoped access enforced in the database, role-based authorization, multi-factor authentication and hashed credential storage.",
  },
  {
    path: "/about",
    title: "About VeritasCAT",
    description:
      "VeritasCAT is an enterprise translation management and computer-assisted translation platform for language service providers and in-house localization teams.",
  },
  {
    path: "/contact",
    title: "Contact VeritasCAT",
    description:
      "How to reach the VeritasCAT team about an evaluation, a technical question or a security disclosure.",
  },
  {
    path: "/legal/privacy",
    title: "Privacy notice — VeritasCAT",
    description:
      "Privacy notice status for the VeritasCAT public website. This notice has not yet been approved for publication.",
  },
  {
    path: "/legal/terms",
    title: "Terms of use — VeritasCAT",
    description:
      "Terms of use status for the VeritasCAT public website. These terms have not yet been approved for publication.",
  },
];

/**
 * Namespaces the public site owns. A path under one of these that matches no known page is a public 404 — it must
 * not silently fall through to the authenticated workspace, which would answer a mistyped marketing URL with a
 * sign-in prompt.
 */
export const PUBLIC_NAMESPACES = [
  "/platform",
  "/commercial",
  "/pricing",
  "/services",
  "/industries",
  "/enterprise-solutions",
  "/solutions",
  "/roles",
  "/library",
  "/product-tour",
  "/developers",
  "/features",
  "/integrations",
  "/security",
  "/verify",
  "/about",
  "/contact",
  "/legal",
];

export const PUBLIC_PATHS: string[] = PAGE_METADATA.map((page) => page.path);

/**
 * The same inventory as a set, for callers that ask "is this a real page?". A path is routable only if it is in
 * `PAGE_METADATA`; anything else is the site's 404 and must never be indexed or canonicalised, whatever the launch
 * switch says.
 */
export const PUBLIC_ROUTE_PATHS: ReadonlySet<string> = new Set(PUBLIC_PATHS);

/**
 * Normalise a pathname to the form this module compares against.
 *
 * `/features/quality/` and `/features/quality` are the same page. Serving a static build puts an `index.html` inside
 * a directory, so a trailing-slash request is not an edge case — it is what the web server hands back for a
 * directory URL, and what a user produces by following a link with a trailing slash. Collapsing them here is the
 * difference between a page and a 404.
 */
export function normalizePath(pathname: string): string {
  if (!pathname) return "/";
  let out = pathname.split("?")[0].split("#")[0];
  if (!out.startsWith("/")) out = `/${out}`;
  out = out.replace(/\/{2,}/g, "/");
  if (out.length > 1) out = out.replace(/\/+$/, "");
  out = out === "" ? "/" : out;
  /*
   * The homepage document's file name.
   *
   * The prerenderer writes the homepage to `index.html` (the file a host serves for `/`) and to `home.html` (the
   * alias document, kept for existing links). `index.html` is the homepage rather than the application shell because
   * Vercel resolves the filesystem before rewrites; the shell lives in `app.html` instead. Both spellings address
   * the same page, and the address bar is normalised to the canonical `/`.
   */
  if (out === "/home.html") return "/";
  return out;
}

export function isPublicPath(pathname: string): boolean {
  return PUBLIC_PATHS.includes(normalizePath(pathname));
}

/**
 * Which of the two experiences owns this path.
 *
 * Phase 36.5 moved the root to the public site: `veritascat.com/` must open the marketing homepage, not the login
 * form. The public namespaces and the page inventory own their paths, `/` is the homepage, and everything else stays
 * with the authenticated application.
 *
 * This is safe for the sign-in journey because of a property that was already in the code: a successful login
 * navigates to `resolvePostLoginDestination`, which returns a role's default route (`/dashboard`, or `/handover` for
 * a client) and never `/`. The application's own router also maps a bare `/` to `/dashboard` internally
 * (`router.tsx`), so an application document served at the root still lands on the dashboard rather than a dead end.
 *
 * `/login` remains the application's sign-in entry and is NOT a public path: it must mount the application, because
 * the login page lives in the authenticated tree.
 */
export function resolveExperience(pathname: string): "public" | "app" {
  return isPublicNamespacePath(pathname) ? "public" : "app";
}

export function isPublicNamespacePath(pathname: string): boolean {
  const path = normalizePath(pathname);
  // The root is the marketing homepage.
  if (path === "/") return true;
  if (isPublicPath(path)) return true;
  return PUBLIC_NAMESPACES.some((prefix) => path === prefix || path.startsWith(`${prefix}/`));
}

/**
 * The canonical public URL for a path.
 *
 * `/home` is kept working for every existing link, bookmark and prerendered reference, but it is an alias: the
 * homepage has one address, and two URLs serving identical content would split inbound links and (once indexing is
 * switched on) create a duplicate. Canonicalisation is expressed as data so the head tags, the prerenderer and the
 * client redirect all agree without each one hard-coding the rule.
 */
export function canonicalPublicPath(pathname: string): string {
  const path = normalizePath(pathname);
  if (path === "/home" || path === "/") return "/";
  return path;
}

export function metadataFor(pathname: string): PageMeta {
  const path = normalizePath(pathname);
  return (
    PAGE_METADATA.find((page) => page.path === path) ?? {
      path,
      title: "Page not found — VeritasCAT",
      description: "The requested page could not be found.",
    }
  );
}
