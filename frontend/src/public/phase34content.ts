/* Phase 34 — commercial information. No prices, entitlements, guarantees or active channels are defined here. */

export interface CommercialLine {
  id: "software" | "managed" | "integrated";
  index: string;
  label: string;
  title: string;
  lede: string;
  explanation: string;
  customer: string[];
  receives: string[];
  sequence: Array<{ title: string; text: string }>;
  primaryTo: string;
  primaryLabel: string;
  note: string;
}

export const COMMERCIAL_LINES: CommercialLine[] = [
  {
    id: "software",
    index: "01",
    label: "Software subscription",
    title: "Subscribe to the VeritasCAT platform.",
    lede: "For organisations that run their own translation operations and need the technology to do it.",
    explanation:
      "VeritasCAT is CAT and translation-management software, used internally by TMU and offered commercially as a subscription. The subscribing organisation plans and carries out its own translation work inside the platform, with its own users, projects and data.",
    customer: [
      "Independent professional translators",
      "Translation companies, language service providers and agencies",
      "Corporate localization teams",
      "Institutional translation departments",
    ],
    receives: [
      "Subscription access to the platform for the agreed user scope",
      "Tenant-scoped projects, translation memory, terminology, review and quality workflows",
      "Identity, reporting and API capabilities as documented in the platform pages",
      "The subscribing organisation operates the work on its own data",
    ],
    sequence: [
      { title: "Operating needs", text: "The organisation describes its translation work, formats, users and systems." },
      { title: "Platform scope", text: "Relevant capabilities, roles and access requirements are considered together." },
      { title: "Commercial proposal", text: "A scoped proposal is prepared on the basis of the confirmed requirement." },
      { title: "Agreement", text: "Scope and commercial terms are agreed before subscription access is arranged." },
    ],
    primaryTo: "/pricing",
    primaryLabel: "Read the pricing approach",
    note: "Subscription terms are separate from managed-service projects. Plan names, prices and entitlements are not yet published.",
  },
  {
    id: "managed",
    index: "02",
    label: "TMU managed services",
    title: "Commission a managed translation project.",
    lede: "For organisations that need the completed work, delivered by professional people.",
    explanation:
      "TMU coordinates human language projects through its professional network of linguists, subject-matter specialists, proofreaders and quality professionals. Each project is scoped, quoted and agreed before work begins; the deliverable is the completed language work, not software access.",
    customer: [
      "Institutions and public bodies",
      "Legal, healthcare, engineering and financial organisations",
      "International organisations and NGOs",
      "Companies without an in-house translation function",
    ],
    receives: [
      "A defined translation or language-services project, coordinated by TMU",
      "Language professionals selected for the subject matter and confirmed availability",
      "Review and quality steps included in the agreed project scope",
      "Deliverables and follow-up as set out in the project terms",
    ],
    sequence: [
      { title: "Requirements", text: "Material, languages, purpose and deadline are described." },
      { title: "Scope assessment", text: "Subject matter, volume, specialists and feasibility are considered." },
      { title: "Quotation", text: "A project quotation is prepared for the defined scope." },
      { title: "Agreement", text: "Scope and commercial terms are approved before work begins." },
      { title: "Execution", text: "Translation, review and quality steps are carried out as agreed." },
      { title: "QA and delivery", text: "Final checks and handover are completed against the agreed scope." },
    ],
    primaryTo: "/services/process",
    primaryLabel: "Read the managed project journey",
    note: "Project quotations depend on the material and requirements. Rates, minimum charges and turnaround commitments are not published.",
  },
  {
    id: "integrated",
    index: "03",
    label: "Integrated enterprise",
    title: "Combine platform and professional capacity.",
    lede: "For organisations that need both translation technology and managed delivery under a coordinated engagement.",
    explanation:
      "An integrated engagement brings VeritasCAT software together with TMU-managed projects: platform configuration for the organisation's own workflows, and contracted professional capacity for the work itself. The operating model, responsibilities and commercial structure are defined for each organisation.",
    customer: [
      "Institutions with ongoing multilingual obligations",
      "Organisations that must evidence quality and delivery internally",
      "Teams that want a platform and external professional capacity together",
      "Programmes where translation is operationally critical, not incidental",
    ],
    receives: [
      "Platform scope for the organisation's users, workflows and reporting needs",
      "Managed project capacity for defined translation and review work",
      "Coordinated delivery between the platform and TMU's professional network",
      "A written scope of responsibilities for each part of the engagement",
    ],
    sequence: [
      { title: "Operating model", text: "The organisation's obligations, users and translation flow are mapped." },
      { title: "Platform scope", text: "The software scope, access and configuration needs are defined." },
      { title: "Service scope", text: "The managed work, review steps and delivery expectations are defined." },
      { title: "Commercial structure", text: "Subscription and project terms are set out separately, or as agreed." },
      { title: "Onboarding", text: "Users, workflows and the first projects are prepared within the agreed scope." },
      { title: "Delivery and review", text: "Projects run, with responsibilities and reporting as agreed." },
    ],
    primaryTo: "/enterprise-solutions",
    primaryLabel: "Explore integrated solutions",
    note: "The contracting structure for a combined engagement is not yet published. Every integrated scope requires its own written agreement.",
  },
];

/** Side-by-side comparison. Wording states commercial instruments, never approved prices or commitments. */
export const COMPARISON_ROWS: Array<{ label: string; software: string; managed: string; integrated: string }> = [
  {
    label: "What is provided",
    software: "Subscription access to the VeritasCAT platform.",
    managed: "A completed translation or language-services project.",
    integrated: "Platform access together with managed project capacity.",
  },
  {
    label: "Who does the translation work",
    software: "The subscribing organisation's own team.",
    managed: "TMU, through its professional network.",
    integrated: "Both, divided according to the agreed scope.",
  },
  {
    label: "Commercial instrument",
    software: "Software subscription.",
    managed: "Project quotation for defined work.",
    integrated: "Separate subscription and project terms, or a combined agreement.",
  },
  {
    label: "What shapes the proposal",
    software: "Users, roles, platform scope and operating requirements.",
    managed: "Language pair, subject matter, volume, schedule, service type and review needs.",
    integrated: "The operating model, platform scope and the managed work together.",
  },
  {
    label: "What the customer operates",
    software: "Its own translation projects and data.",
    managed: "The review and acceptance of delivered work.",
    integrated: "Platform workflow, with managed delivery for agreed work.",
  },
  {
    label: "Published commercial terms",
    software: "Not yet published.",
    managed: "Not yet published.",
    integrated: "Not yet published.",
  },
];

export const NOT_PUBLISHED: string[] = [
  "Subscription prices, plan names and entitlements",
  "Project rates, minimum charges and quotation validity periods",
  "Discounts, trials and promotional terms",
  "The balance between software and managed-services revenue",
  "The contracting entity or entities for each offering",
  "TMU's channel position where an LSP customer also bids for institutional work",
  "Service-level commitments and response times",
  "An approved public inquiry or sales channel",
];

export interface PricingConsideration {
  title: string;
  text: string;
}

export const PRICING_CONSIDERATIONS: PricingConsideration[] = [
  { title: "Users and roles", text: "How many people need access, in which roles, and whether external reviewers or clients participate." },
  { title: "Operating model", text: "Whether the organisation translates for itself, for clients, or for several departments with separate oversight." },
  { title: "Identity and access", text: "Whether federated sign-in, directory provisioning or particular access controls are part of the requirement." },
  { title: "Integration and API", text: "Whether the platform must exchange work with existing systems through the documented API and event model." },
  { title: "Quality and reporting", text: "The review, evaluation and reporting practice the organisation needs to run and evidence." },
  { title: "Onboarding and support", text: "The preparation, guidance and support arrangements expected for the agreed scope." },
];

export const CUSTOMER_LEVELS: Array<{ label: string; audience: string; consideration: string; unchanged: string }> = [
  {
    label: "Individual practice",
    audience: "Independent professional translators",
    consideration: "A single practitioner's working needs, formats and review practice.",
    unchanged: "Tenant isolation and role boundaries apply at every level.",
  },
  {
    label: "Team or agency",
    audience: "Translation companies, LSPs and agencies",
    consideration: "Shared memory and terminology, multiple roles, project oversight and client reporting.",
    unchanged: "Tenant isolation and role boundaries apply at every level.",
  },
  {
    label: "Organisation",
    audience: "Corporate and institutional translation departments",
    consideration: "Multiple teams, governance, identity, reporting and integration requirements.",
    unchanged: "Tenant isolation and role boundaries apply at every level.",
  },
];

/** The commercial sequence for managed work, distinct from the detailed delivery journey. */
export const QUOTATION_SEQUENCE: Array<{ step: string; title: string; text: string }> = [
  { step: "01", title: "Project requirements", text: "Material, languages, purpose and deadline are described." },
  { step: "02", title: "Scope assessment", text: "Subject matter, workload, specialists and feasibility are reviewed." },
  { step: "03", title: "Quotation", text: "A proposal is prepared for the defined scope and delivery expectation." },
  { step: "04", title: "Agreement", text: "Scope, commercial terms and responsibilities are approved before work begins." },
  { step: "05", title: "Project execution", text: "Translation and review are carried out by the assigned professionals." },
  { step: "06", title: "QA and delivery", text: "Final checks and handover follow the agreed scope and terms." },
];

export interface QuotationFactor {
  factor: string;
  why: string;
  detail: string;
}

export const QUOTATION_FACTORS: QuotationFactor[] = [
  {
    factor: "Language pair",
    why: "Availability of qualified professionals differs by direction.",
    detail: "Some pairs and specialised variants are more widely resourced than others; the pair is confirmed for each project.",
  },
  {
    factor: "Subject matter and complexity",
    why: "Specialist content needs specialist understanding.",
    detail: "Legal, medical, technical and institutional material may require subject-matter review beyond translation.",
  },
  {
    factor: "Volume and workload",
    why: "The amount of text and its structure affect the work.",
    detail: "Volume may be counted in words, pages or another basis agreed for the project, depending on the material.",
  },
  {
    factor: "Service type",
    why: "Different services involve different work.",
    detail: "Translation, interpretation, localization, editing, transcription and certification preparation are not interchangeable.",
  },
  {
    factor: "Review and specialist requirements",
    why: "Review is work in its own right.",
    detail: "Independent revision, specialist review or quality evaluation may be proposed as separate scope elements.",
  },
  {
    factor: "Delivery schedule",
    why: "Timing affects how work can be planned.",
    detail: "The required deadline is assessed against the scope and confirmed availability; no turnaround is promised before agreement.",
  },
  {
    factor: "File formats and project requirements",
    why: "Technical handling changes effort and risk.",
    detail: "Layout, embedded tags, software strings, scans and reference material can all affect preparation and delivery.",
  },
];

export const INTEGRATED_COMPONENTS: Array<{ title: string; text: string; qualifier?: string }> = [
  { title: "VeritasCAT software", text: "A tenant-scoped platform for translation production, memory, terminology, review, workflow, reporting and access control." },
  { title: "Project management", text: "Coordination of requirements, scope, delivery and communication for the managed work." },
  { title: "Human translation capacity", text: "Language professionals drawn from TMU's professional network, assigned for the work and availability confirmed." },
  { title: "Specialist review and QA", text: "Review and quality evaluation steps included in the agreed project scope." },
  { title: "Workflow and delivery coordination", text: "Agreed handover points between platform activity and managed delivery." },
  { title: "Platform configuration", text: "Setup of the users, roles and workflow appropriate to the agreed operating model.", qualifier: "Configuration scope and deployment arrangements are confirmed per engagement; not every deployment or integration model is currently offered." },
];

export const INTEGRATED_SEQUENCE: Array<{ step: string; title: string; text: string }> = [
  { step: "01", title: "Operating requirements", text: "Obligations, content types, users and reporting needs are mapped." },
  { step: "02", title: "Platform scope", text: "The software scope, access model and configuration needs are defined." },
  { step: "03", title: "Service scope", text: "The managed work, review steps and delivery expectations are defined." },
  { step: "04", title: "Commercial structure", text: "Subscription and project terms are set out in writing before commitment." },
  { step: "05", title: "Preparation", text: "Users, workflows and the first projects are prepared within the agreed scope." },
  { step: "06", title: "Delivery and review", text: "Work runs with the agreed division of responsibility and reporting." },
];

export const P34_METADATA = [
  {
    path: "/commercial",
    title: "Commercial overview — VeritasCAT",
    description:
      "Compare VeritasCAT software subscriptions, TMU-managed translation projects and integrated enterprise engagements, and see what remains subject to agreement.",
  },
  {
    path: "/pricing",
    title: "Software pricing approach — VeritasCAT",
    description:
      "How VeritasCAT subscription scope is assessed for individuals, teams and organisations, what shapes a proposal, and which commercial details are not yet published.",
  },
];
