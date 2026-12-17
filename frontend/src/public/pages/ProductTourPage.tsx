import React from "react";
import { PublicLink } from "../PublicShell";
import { ProductTour } from "../home/ProductTour";
import { P41Arrow, P41CtaBand, P41Eyebrow, P41Faq } from "../phase41/UI";

const FAQ = [
  { question: "Is this a live product or a recording?", answer: <p>The tour uses still screenshots of the running application on a seeded demonstration tenant. The state transitions described are the product’s own; the page does not claim that the browser session is connected to a live backend.</p> },
  { question: "Why is the data German and English?", answer: <p>The demonstration tenant is an English-to-German project. That is the evidence set captured for the product; Arabic-script support is described separately and is not claimed from these screens.</p> },
  { question: "What do the annotations mean?", answer: <p>They point at content already visible in the screen — a match score, a revision badge, a finding rule, a signing key. They do not add behaviour that is not in the capture.</p> },
];

export const ProductTourPage: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="p41-page p41-tour-page">
    <section className="p41-page-hero">
      <div className="p41-inner">
        <nav className="p41-crumbs" aria-label="Breadcrumb">
          <PublicLink to="/" onNavigate={onNavigate}>Home</PublicLink><span aria-hidden="true">/</span>
          <PublicLink to="/library" onNavigate={onNavigate}>Resources</PublicLink><span aria-hidden="true">/</span>
          <span aria-current="page">Product tour</span>
        </nav>
        <P41Eyebrow dark index="01">Product demonstration</P41Eyebrow>
        <h1 className="p41-page-hero__title">Follow one record from intake to <em>attestation.</em></h1>
        <p className="p41-page-hero__lede">
          Five chapters from the running application: project control, translation, review, quality
          and delivery. The data is a fictional demonstration tenant; the decisions, findings and
          package state are the product’s own.
        </p>
        <div className="p41-page-hero__meta">
          <span>5 chapters</span><span>Real captures</span><span>Keyboard-operable</span>
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--blue">
      <div className="p41-inner p41-tour">
        <ProductTour onNavigate={onNavigate} />
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner p41-tour-page__notes">
        <div>
          <P41Eyebrow index="02">How to read it</P41Eyebrow>
          <h2 className="p41-h2">A screen is a record, <em>not a promise.</em></h2>
        </div>
        <div>
          <p>Each chapter names the route, the role and what the screen does. The caption under every capture states that the data is fictional.</p>
          <p>The tour does not show functions the product does not have. A clean quality run is not a claim that the translation is good; a signed package is not a claim that the translation is accurate or legally certified.</p>
          <PublicLink to="/verify" onNavigate={onNavigate}>Read the verification process <P41Arrow /></PublicLink>
        </div>
      </div>
    </section>

    <section className="p41-section p41-section--white">
      <div className="p41-inner">
        <P41Faq items={FAQ} title="Questions about the demonstration" />
      </div>
    </section>

    <div className="p41-page__cta">
      <P41CtaBand
        title={<>See the record <em>in context.</em></>}
        copy="The platform overview explains the four layers behind these screens; the capability register states what each one does not claim."
        primary={{ label: "Platform overview", to: "/platform" }}
        secondary={{ label: "Capability register", to: "/library" }}
        onNavigate={onNavigate}
      />
    </div>
  </div>
);
