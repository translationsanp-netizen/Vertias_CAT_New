import React from "react";

/**
 * The VeritasCAT network field.
 *
 * An original graphic, drawn as SVG, for the hero and the closing band. It is
 * the page's one "atmosphere" object, and it has to do a specific job: say
 * *global communication* without saying *generic stock globe* and without
 * implying a customer base, a user count or coverage we cannot evidence.
 *
 * Three deliberate choices:
 *
 *  1. **No map, no landmasses, no pins.** A world map with pins is a coverage
 *     claim — it invites "which countries?" and we do not publish a coverage
 *     list. A lattice suggests a network without asserting its extent.
 *  2. **Deterministic geometry.** Every node and link is a literal in this file,
 *     not `Math.random()`. The motif is identical on every render, so it cannot
 *     flicker between hydration passes and a screenshot comparison is stable.
 *  3. **Decorative only.** The SVG is `aria-hidden` and carries no text, so it
 *     adds nothing to the accessibility tree and cannot be mistaken for data.
 *
 * Motion is applied by CSS against the classes below (see `motion.css`); this
 * component only marks structure. Under `prefers-reduced-motion` every one of
 * those animations is disabled and the field renders in its settled state.
 */

/** A node on the lattice. `r` is the drawn radius in user units. */
const NODES: Array<{ x: number; y: number; r: number }> = [
  { x: 118, y: 196, r: 3 },
  { x: 168, y: 96, r: 2.2 },
  { x: 214, y: 268, r: 4.4 },
  { x: 262, y: 168, r: 2.6 },
  { x: 300, y: 62, r: 2 },
  { x: 338, y: 214, r: 3.4 },
  { x: 376, y: 128, r: 2.2 },
  { x: 404, y: 300, r: 5.2 },
  { x: 442, y: 44, r: 2.4 },
  { x: 462, y: 206, r: 3 },
  { x: 502, y: 116, r: 4 },
  { x: 528, y: 284, r: 2.4 },
  { x: 556, y: 172, r: 2.8 },
  { x: 586, y: 74, r: 2.2 },
  { x: 604, y: 250, r: 4.6 },
  { x: 640, y: 148, r: 2.4 },
  { x: 664, y: 320, r: 3 },
  { x: 690, y: 96, r: 2.6 },
  { x: 716, y: 214, r: 4 },
  { x: 746, y: 286, r: 2.2 },
  { x: 764, y: 62, r: 2.4 },
  { x: 790, y: 168, r: 3.2 },
];

/** Node index pairs joined by a drawn arc. */
const LINKS: Array<[number, number]> = [
  [0, 2], [2, 3], [3, 5], [5, 6], [6, 9], [9, 10], [10, 12], [12, 14],
  [14, 16], [16, 18], [18, 19], [19, 21], [21, 18], [1, 3], [4, 6],
  [7, 9], [8, 10], [11, 13], [13, 15], [15, 17], [17, 19], [5, 7],
  [12, 15], [2, 5], [9, 12], [16, 19], [3, 7], [6, 11], [10, 14],
];

/** A signal travelling between two nodes. Kept to four so the eye is not racing. */
const PACKETS: Array<{ from: [number, number]; to: [number, number]; delay: number }> = [
  { from: [214, 268], to: [404, 300], delay: 0 },
  { from: [502, 116], to: [604, 250], delay: 2.6 },
  { from: [404, 300], to: [604, 250], delay: 5.1 },
  { from: [262, 168], to: [338, 214], delay: 7.4 },
];

/**
 * The globe lattice: three families of ellipses rotated about a common centre,
 * which is enough to read as a sphere without drawing a coastline. Opacity is
 * kept low so the shape is felt rather than studied.
 */
const GLOBE = { cx: 430, cy: 200, rx: 300, ry: 300 };

export const NetworkField: React.FC<{ className?: string }> = ({ className }) => (
  <svg
    className={className ? `hp-net ${className}` : "hp-net"}
    viewBox="0 0 900 420"
    preserveAspectRatio="xMidYMid slice"
    aria-hidden="true"
    focusable="false"
  >
    <defs>
      {/* The field fades at its edges so it never terminates in a hard line
          against the navy. */}
      <radialGradient id="hp-net-fade" cx="50%" cy="48%" r="62%">
        <stop offset="0%" stopColor="var(--vc-cyan)" stopOpacity="0.9" />
        <stop offset="100%" stopColor="var(--vc-cyan)" stopOpacity="0" />
      </radialGradient>
      <linearGradient id="hp-net-link" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stopColor="var(--vc-cyan-soft)" stopOpacity="0.55" />
        <stop offset="100%" stopColor="var(--vc-cyan-soft)" stopOpacity="0.08" />
      </linearGradient>
    </defs>

    {/* Globe lattice — the "global" cue, held at low contrast. */}
    <g className="hp-net__globe">
      {[0.32, 0.62, 1].map((scale, i) => (
        <ellipse
          key={`ring-${i}`}
          cx={GLOBE.cx}
          cy={GLOBE.cy}
          rx={GLOBE.rx * scale}
          ry={GLOBE.ry}
          className="hp-net__ring"
        />
      ))}
      {[0.34, 0.66, 1].map((scale, i) => (
        <ellipse
          key={`lat-${i}`}
          cx={GLOBE.cx}
          cy={GLOBE.cy}
          rx={GLOBE.rx * scale}
          ry={GLOBE.ry * 0.26}
          className="hp-net__ring hp-net__ring--lat"
        />
      ))}
      {[24, 58, 24].map((degrees, i) => (
        <ellipse
          key={`tilt-${i}`}
          cx={GLOBE.cx}
          cy={GLOBE.cy}
          rx={GLOBE.rx * 0.78}
          ry={GLOBE.ry * 0.94}
          className="hp-net__ring"
          transform={`rotate(${i === 1 ? -degrees : degrees} ${GLOBE.cx} ${GLOBE.cy})`}
          style={{ opacity: 0.5 }}
        />
      ))}
    </g>

    {/* Connections. Each arc is drawn with a stroke-dash animation on reveal, so
        the network assembles rather than appearing finished. */}
    <g className="hp-net__links">
      {LINKS.map(([a, b], i) => {
        const from = NODES[a];
        const to = NODES[b];
        // Bow each arc away from the straight line by a fixed fraction of its
        // length; curvature is what makes a lattice look designed rather than wired.
        const mx = (from.x + to.x) / 2;
        const my = (from.y + to.y) / 2;
        const dx = to.x - from.x;
        const dy = to.y - from.y;
        const bow = 0.16;
        const cx = mx - dy * bow;
        const cy = my + dx * bow;
        return (
          <path
            key={`link-${i}`}
            d={`M ${from.x} ${from.y} Q ${cx} ${cy} ${to.x} ${to.y}`}
            className="hp-net__link"
            style={{ animationDelay: `${380 + i * 46}ms` }}
          />
        );
      })}
    </g>

    {/* Nodes. The larger ones carry a halo so the lattice has depth. */}
    <g className="hp-net__nodes">
      {NODES.map((n, i) => (
        <g key={`node-${i}`} className="hp-net__node" style={{ animationDelay: `${900 + i * 42}ms` }}>
          {n.r >= 3.4 && <circle cx={n.x} cy={n.y} r={n.r * 3.4} className="hp-net__halo" />}
          <circle cx={n.x} cy={n.y} r={n.r} className="hp-net__dot" />
        </g>
      ))}
    </g>

    {/* Travelling signals. Straight interpolation between two nodes; the eye
        reads it as a message crossing the network, which is the whole point of
        the motif. */}
    <g className="hp-net__packets">
      {PACKETS.map((p, i) => {
        const dx = p.to[0] - p.from[0];
        const dy = p.to[1] - p.from[1];
        return (
          <circle
            key={`packet-${i}`}
            cx={p.from[0]}
            cy={p.from[1]}
            r={2.4}
            className="hp-net__packet"
            style={
              {
                "--hp-packet-x": `${dx}px`,
                "--hp-packet-y": `${dy}px`,
                animationDelay: `${p.delay}s`,
              } as React.CSSProperties
            }
          />
        );
      })}
    </g>

    <circle cx={GLOBE.cx} cy={GLOBE.cy} r={260} fill="url(#hp-net-fade)" className="hp-net__wash" />
  </svg>
);
