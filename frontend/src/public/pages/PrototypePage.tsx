/**
 * Phase 36.3.2 — the review page for the motion prototype.
 *
 * Deliberately a single, short page: the hero and the product showcase, at full
 * size, with nothing between the reader and the motion. The owner's judgement is
 * about the *experience*, so anything that pushed the prototype below a heading
 * and a paragraph of explanation would be working against the review.
 *
 * What is on the page:
 *   1. The hero prototype — masked type, the workspace booting.
 *   2. The showcase stage — one workspace, four labelled workflow states, with
 *      autoplay, hover/focus pause, and a permanent pause control.
 *   3. A short, factual note on what is being demonstrated and what is synthetic.
 *
 * What is deliberately NOT on the page: navigation to the rest of the site, a
 * footer, or any claim that this is the shipped homepage. It is a prototype, it
 * is labelled as one, and it is `noindex` like every other non-production route.
 */

import React from "react";
import { PrototypeHero, ShowcaseStage } from "../home/PrototypeHero";

export const PrototypePage: React.FC = () => (
  <>
    <PrototypeHero />

    <section className="hp-proto" aria-labelledby="hp-proto-title">
      <div className="vc-container">
        <div className="hp-proto__head">
          <p className="hp-proto__kicker">Prototype · product showcase</p>
          <h2 id="hp-proto-title" className="hp-proto__title">
            One workspace, <em>four states.</em>
          </h2>
          <p className="hp-proto__lede">
            The product is shown as a single interface that changes state — segment, review,
            QA, deliver — rather than as a row of unrelated screenshots. It advances on its
            own while it is on screen, stops the moment you point at it or focus it, and the
            control beside the steps switches it off for good.
          </p>
        </div>

        <ShowcaseStage />

        <div className="hp-proto__notes">
          <div>
            <h3>What this demonstrates</h3>
            <ul>
              <li>Coordinated entrance: type lines rise in order, then the panel arrives.</li>
              <li>A workspace that boots its rows rather than appearing finished.</li>
              <li>State transitions that carry meaning, not decoration.</li>
              <li>Spatial depth from one panel settle, not a 3D scene.</li>
            </ul>
          </div>
          <div>
            <h3>What it is not</h3>
            <ul>
              <li>Not a live product session. All project data is synthetic and labelled.</li>
              <li>Not the shipped homepage. This route exists for review only.</li>
              <li>
                Not scroll-linked yet. Scrolling, pinning and section choreography are the
                next step, and are specified in the storyboard.
              </li>
            </ul>
          </div>
        </div>
      </div>
    </section>
  </>
);
