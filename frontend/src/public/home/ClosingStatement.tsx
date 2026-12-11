import React from "react";
import { PublicLink } from "../PublicShell";

/**
 * The closing band's supporting statement.
 *
 * Phase 36.4 ended with four small sections — sectors, operating model, resources
 * and a closing CTA — each of which repeated the same card rhythm. Phase 36.5
 * folds what is still load-bearing into one editorial band under the closing call
 * to action: the routes in (already stated by the movements above), and the three
 * documents a reader actually wants before contacting an institution.
 *
 * It is deliberately a list of links and NOT a proof panel: no logos, no
 * testimonials, no certifications, no counts. The institution's argument for
 * talking to it is the page above, not a badge.
 */

const ROUTES = [
  {
    to: "/platform",
    label: "Platform",
    note: "Software your team operates",
  },
  {
    to: "/services",
    label: "Language services",
    note: "A project TMU runs for you",
  },
  {
    to: "/enterprise-solutions",
    label: "Enterprise solutions",
    note: "Both, contracted together",
  },
];

const READ = [
  {
    to: "/services/process",
    title: "How a project runs",
    note: "Intake, staffing, review, quality and handover, stage by stage.",
  },
  {
    to: "/security",
    title: "Security and access control",
    note: "How the platform isolates organisations, roles and sessions.",
  },
  {
    to: "/about",
    title: "About the institution",
    note: "ANP, TMU and VeritasCAT, and what each is accountable for.",
  },
];

export const ClosingStatement: React.FC<{ onNavigate: (to: string) => void }> = ({ onNavigate }) => (
  <div className="hp2-closing">
    <nav className="hp2-closing__routes" aria-label="Ways to work with VeritasCAT">
      <ul>
        {ROUTES.map((route) => (
          <li key={route.to}>
            <PublicLink to={route.to} onNavigate={onNavigate} className="hp2-closing__route">
              <span className="hp2-closing__route-label">{route.label}</span>
              <span className="hp2-closing__route-note">{route.note}</span>
            </PublicLink>
          </li>
        ))}
      </ul>
    </nav>

    <div className="hp2-closing__read">
      <h3 className="hp2-closing__read-title">Before you write to us</h3>
      <ul>
        {READ.map((item) => (
          <li key={item.to}>
            <PublicLink to={item.to} onNavigate={onNavigate} className="hp2-closing__doc">
              <span className="hp2-closing__doc-title">{item.title}</span>
              <span className="hp2-closing__doc-note">{item.note}</span>
            </PublicLink>
          </li>
        ))}
      </ul>
    </div>
  </div>
);
