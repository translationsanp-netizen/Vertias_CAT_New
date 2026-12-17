import React from "react";
import { PublicLink } from "../PublicShell";
import { CAPTURES } from "../product/Evidence";
import { INDUSTRIES } from "../phase33content";
import { P41Arrow, P41Button, P41Capture, P41CtaBand, P41Eyebrow } from "../phase41/UI";

const TEAMS = [
  { label: "Language service providers", to: "/solutions/lsp", copy: "Run client work across projects, linguists, terminology, review and delivery.", evidence: "C01 · C09 · C17" },
  { label: "Enterprise translation teams", to: "/solutions/enterprise", copy: "Govern production, access, reporting and the content your teams own.", evidence: "C01 · C12 · C03" },
  { label: "Institutions and public bodies", to: "/solutions/institutions", copy: "Establish what was delivered with a package a recipient can check.", evidence: "C17 · C09 · E02" },
  { label: "Individual translators", to: "/roles/translators", copy: "Work in a queue scoped to your assignments, with revisions and memory.", evidence: "C06 · C05" },
];

const CONTENT = [
  { label: "Document translation", to: "/solutions/document-translation", copy: "Structure-aware documents, source identity and round-trip formats.", field: "C03" },
  { label: "Software resources", to: "/solutions/software-localization", copy: "Keys, placeholders and resource formats for software content.", field: "C05" },
  { label: "Official documents", to: "/solutions/official-documents", copy: "Approval, package integrity and a handover that can be checked.", field: "C17" },
  { label: "Quality and review", to: "/solutions/quality-and-review", copy: "Computed findings and recorded human decisions on the same revision.", field: "C09" },
];

const Hero: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <section className="p41-page-hero p41-solutions-hero">
    <div className="p41-inner">
      <nav className="p41-crumbs" aria-label="Breadcrumb">
        <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink><span aria-hidden="true">/</span>
        <span aria-current="page">Solutions</span>
      </nav>
      <div className="p41-solutions-hero__grid">
        <div>
          <P41Eyebrow dark>Solutions</P41Eyebrow>
          <h1 className="p41-page-hero__title">Built for the people who <em>answer for the words.</em></h1>
          <p className="p41-page-hero__lede">
            The platform is the same. The boundary around it changes with the organisation: a
            language service provider runs client work, an enterprise team governs its own content,
            an individual translator works a scoped queue, and an institution needs a handover it can
            verify.
          </p>
          <div className="p41-solutions-hero__actions">
            <P41Button to="/contact" onNavigate={onNavigate} variant="accent">Talk to TMU</P41Button>
            <P41Button to="/platform" onNavigate={onNavigate} variant="ghost">Explore the platform</P41Button>
          </div>
        </div>
        <div>
          <P41Capture
            capture={CAPTURES.C01}
            crop="wide"
            loading="eager"
            note="The same operational view is scoped by role. A project manager sees the portfolio; a translator sees assigned work; a client sees handover."
          />
        </div>
      </div>
    </div>
  </section>
);

export const SolutionsOverview: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p41-solutions-page">
    <Hero onNavigate={onNavigate} />
    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <div className="p41-solutions-head">
          <div>
            <P41Eyebrow index="01">By team</P41Eyebrow>
            <h2 className="p41-h2">One record. <em>Four boundaries.</em></h2>
          </div>
          <p>Every team sees the same work under a different permission boundary. None of them sees a copy of the truth.</p>
        </div>
        <div className="p41-audiences__grid p41-solutions-teams">
          {TEAMS.map((team, index) => (
            <PublicLink key={team.to} to={team.to} onNavigate={onNavigate} className="p41-audience-card">
              <span className="p41-audience-card__index">0{index + 1} / {team.evidence}</span>
              <h3>{team.label}</h3>
              <p>{team.copy}</p>
              <span>Explore <P41Arrow size={12} /></span>
            </PublicLink>
          ))}
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--paper">
      <div className="p41-inner">
        <div className="p41-solutions-head">
          <div>
            <P41Eyebrow index="02">By content</P41Eyebrow>
            <h2 className="p41-h2">The content decides <em>the workflow.</em></h2>
          </div>
          <p>A contract, a software resource and a signed handover are not the same content. Each use case starts with the structure and evidence the material requires.</p>
        </div>
        <div className="p41-content-index">
          {CONTENT.map((item, index) => (
            <PublicLink key={item.to} to={item.to} onNavigate={onNavigate}>
              <span>0{index + 1} / {item.field}</span>
              <strong>{item.label}</strong>
              <p>{item.copy}</p>
              <P41Arrow />
            </PublicLink>
          ))}
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <div className="p41-solutions-head">
          <div>
            <P41Eyebrow index="03">By industry</P41Eyebrow>
            <h2 className="p41-h2">The context changes <em>the conversation.</em></h2>
          </div>
          <p>Industry pages describe the document, terminology and accountability questions that shape a language operation. They do not claim client work or sector deployments.</p>
        </div>
        <div className="p41-industry-index">
          {INDUSTRIES.map((industry, index) => (
            <PublicLink key={industry.slug} to={`/industries/${industry.slug}`} onNavigate={onNavigate}>
              <span>0{index + 1}</span>
              <strong>{industry.title}</strong>
              <p>{industry.short}</p>
              <P41Arrow />
            </PublicLink>
          ))}
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--blue">
      <div className="p41-inner p41-solutions-record">
        <div>
          <P41Eyebrow index="04">The shared record</P41Eyebrow>
          <h2 className="p41-h2">Different boundaries. <em>One accountable record.</em></h2>
          <p>An approval made by a reviewer is the record a delivery gate checks. A quality finding is the line in the report. A client handover is a controlled view of the same package.</p>
          <P41Button to="/platform" onNavigate={onNavigate} variant="navy">See the platform architecture</P41Button>
        </div>
        <P41Capture
          capture={CAPTURES.C09}
          note="The review queue is a role-scoped view of the same document record. The decision shown is recorded with a named reviewer and a written basis."
        />
      </div>
    </section>

    <div className="p41-page__cta">
      <P41CtaBand
        title={<>Start with <em>the work.</em></>}
        copy="Tell TMU what the organisation needs to translate, review and deliver. The platform, managed service and integrated engagement are separate conversations."
        primary={{ label: "Talk to TMU", to: "/contact" }}
        secondary={{ label: "Read the capability register", to: "/library" }}
        onNavigate={onNavigate}
      />
    </div>
  </div>
);
