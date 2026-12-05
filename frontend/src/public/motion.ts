/**
 * Phase 36.2 — scroll-reveal primitives.
 *
 * Design constraints, from the approved motion storyboard:
 *
 *   * No scroll listeners. Reveals fire from a single IntersectionObserver.
 *     A `scroll` handler runs on the main thread during exactly the frames the
 *     user is trying to read; an observer does not.
 *   * Content is never gated behind motion. Nothing is hidden by CSS by default;
 *     the entrance animation draws from a transform, so if this module never runs
 *     — JS disabled, script error, reduced motion — every element is already in
 *     its final state and fully readable.
 *   * Reveal once. The observer unobserves after firing, so scrolling up and back
 *     does not re-animate. Replaying an entrance is the single most common way a
 *     site starts to feel like a slideshow.
 *   * Reduced motion opts out entirely: we do not even attach the observer.
 */

const REVEAL_ATTR = "data-reveal";
const REVEAL_GROUP_ATTR = "data-reveal-group";
const SWEEP_ATTR = "data-sweep";
const MEET_ATTR = "data-meet";
const SETTLE_ATTR = "data-settle";
const REVEALED = "vc-revealed";
const SWEPT = "vc-swept";

/** Attributes whose elements animate on first view rather than on load. */
const REVEAL_SELECTOR = [
  `[${REVEAL_ATTR}]`,
  `[${REVEAL_GROUP_ATTR}] > [${REVEAL_ATTR}]`,
  `[${SWEEP_ATTR}]`,
  `[${MEET_ATTR}] > *`,
  `[${SETTLE_ATTR}]`,
].join(",");

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return true;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Observe every reveal target inside `root` and mark each one when it first
 * enters the viewport. Returns a teardown function.
 *
 * The return value matters: this runs on the client during a React effect, and
 * an observer that outlives its component keeps a detached subtree alive.
 */
export function setupMotion(root: ParentNode = document): () => void {
  if (prefersReducedMotion()) return () => {};
  if (typeof IntersectionObserver !== "function") return () => {};

  const targets = Array.from(root.querySelectorAll(REVEAL_SELECTOR));
  if (targets.length === 0) return () => {};

  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const el = entry.target as HTMLElement;
        el.classList.add(el.hasAttribute(SWEEP_ATTR) ? SWEPT : REVEALED);
        el.classList.add(REVEALED);
        // One-shot: re-entering the viewport must not replay the entrance.
        observer.unobserve(el);
      }
    },
    {
      // Fire slightly before the element is fully on screen so the motion has
      // finished by the time the reader's eye arrives.
      rootMargin: "0px 0px -8% 0px",
      threshold: 0.15,
    },
  );

  for (const el of targets) observer.observe(el);

  return () => observer.disconnect();
}
