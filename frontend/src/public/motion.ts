/**
 * Phase 36.2 — scroll-reveal primitives, repaired in 36.3.1.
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
 *
 * ── What 36.3.1 changed, and why ────────────────────────────────────────────
 *
 * 36.2's stylesheet animated `[data-reveal]:not(.vc-revealed)`. Because a CSS
 * animation starts as soon as an element matches its selector, that animated
 * every target on the page at load; the observer's only job became removing the
 * animation afterwards, which it did invisibly because the animation had already
 * finished. The scroll-reveal layer did not work at all in the shipped 36.3
 * build — not "worked subtly", not "fired early", but never fired on approach.
 *
 * The fix has two halves:
 *
 *   1. The stylesheet keys on `[data-vc-armed]`, so nothing animates until this
 *      module says so.
 *   2. This module runs *two* observers. One watches a generous margin around
 *      the viewport and only *arms* targets (adds the attribute, so the CSS
 *      animation begins from its undrawn first frame). A second watches the
 *      viewport proper and marks them revealed, which unobserves them for good.
 *
 *      Arming a beat ahead of the reveal is what makes the entrance legible: a
 *      panel that only starts animating when 15% of it is already visible is
 *      seen mid-motion, which reads as a glitch. Armed at a 25% lead, it is
 *      already settling as it arrives.
 *
 * Arming is skipped entirely above the fold. The hero has its own choreography
 * (see `setupHeroSequence`), and an element that is on screen at load must not
 * also be queued for a generic rise.
 */

const REVEAL_ATTR = "data-reveal";
const SWEEP_ATTR = "data-sweep";
const MEET_ATTR = "data-meet";
const SETTLE_ATTR = "data-settle";
const AMBIENT_ATTR = "data-ambient";
const SEQUENCE_ATTR = "data-seq";
const ARMED = "data-vc-armed";
const REVEALED = "vc-revealed";
const SWEPT = "vc-swept";

/** Attributes whose elements animate on first view rather than on load. */
const REVEAL_SELECTOR = [
  `[${REVEAL_ATTR}]`,
  `[${SWEEP_ATTR}]`,
  `[${SETTLE_ATTR}]`,
  `[${MEET_ATTR}] > *`,
].join(",");

export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return true;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Arm and reveal every target inside `root`. Returns a teardown function.
 *
 * The return value matters: this runs on the client during a React effect, and
 * an observer that outlives its component keeps a detached subtree alive.
 */
export function setupMotion(root: ParentNode = document): () => void {
  if (prefersReducedMotion()) return () => {};
  if (typeof IntersectionObserver !== "function") return () => {};

  const targets = Array.from(root.querySelectorAll<HTMLElement>(REVEAL_SELECTOR));
  if (targets.length === 0) return () => {};

  const viewportHeight = window.innerHeight || document.documentElement.clientHeight;

  /*
   * Above the fold at load: never armed, never animated. It is already being
   * read. (On the homepage the hero opts out via `data-seq` as well; this is the
   * general rule that protects every other route.)
   *
   * The height check is what makes this safe in an environment with no layout —
   * a test runner, or a browser that has not performed layout yet. There, every
   * rect is zero, and "top is not below the fold" would silently exclude the
   * entire page from the reveal system. A zero-height rect means we cannot tell
   * where the element is, and observing it is the harmless choice: an element
   * that is genuinely on screen is revealed immediately anyway, which is
   * exactly its resting state.
   */
  const belowFold = targets.filter((el) => {
    const rect = el.getBoundingClientRect();
    if (rect.height === 0) return true;
    return rect.top > viewportHeight * 0.92;
  });

  const armObserver = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const el = entry.target as HTMLElement;
        if (!el.hasAttribute(ARMED) && !el.classList.contains(REVEALED)) {
          el.setAttribute(ARMED, "");
        }
        armObserver.unobserve(el);
      }
    },
    // A 25% lead: a POSITIVE bottom margin grows the root box, so an element
    // that is still a quarter of a viewport below the fold already counts as
    // approaching and gets armed. A negative margin does the opposite — it
    // shrinks the box and fires *after* the element has arrived, which is the
    // sign error that made the first version of this observer useless: every
    // target went from unarmed straight to revealed, with no animation at all.
    { rootMargin: `0px 0px ${Math.round(viewportHeight * 0.25)}px 0px`, threshold: 0 },
  );

  const revealObserver = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const el = entry.target as HTMLElement;
        el.classList.add(el.hasAttribute(SWEEP_ATTR) ? SWEPT : REVEALED);
        el.classList.add(REVEALED);
        revealObserver.unobserve(el);
        armObserver.unobserve(el);
      }
    },
    {
      // Fire slightly before the element is fully on screen so the motion has
      // finished by the time the reader's eye arrives.
      rootMargin: "0px 0px -8% 0px",
      threshold: 0.15,
    },
  );

  for (const el of belowFold) {
    armObserver.observe(el);
    revealObserver.observe(el);
  }

  return () => {
    armObserver.disconnect();
    revealObserver.disconnect();
  };
}

/**
 * The hero's entrance choreography.
 *
 * Elements marked `data-seq="1"`…`data-seq="6"` inside `root` are staged rather
 * than revealed: each one gets `--vc-seq` (its ordinal, used by CSS as an
 * animation-delay multiplier) and the arming attribute, on the next frame after
 * mount, so the whole sequence is scheduled by the compositor in one pass rather
 * than by six timeouts that drift.
 *
 * This deliberately runs even when the hero is above the fold — that is the one
 * place where a load-time animation is the point. It still respects reduced
 * motion, and still leaves the HTML in its final state if it never runs: the
 * stylesheet only animates armed elements.
 */
export function setupHeroSequence(root: ParentNode = document): () => void {
  if (prefersReducedMotion()) return () => {};
  const beats = Array.from(root.querySelectorAll<HTMLElement>(`[${SEQUENCE_ATTR}]`));
  if (beats.length === 0) return () => {};

  for (const el of beats) {
    const ordinal = Number(el.getAttribute(SEQUENCE_ATTR) || "1");
    el.style.setProperty("--vc-seq", String(Number.isFinite(ordinal) ? ordinal : 1));
    el.setAttribute(ARMED, "");
  }

  // One frame later, drop the arming flag so the ambient loop (if any) can take
  // over from the entrance once it has settled.
  const settled = window.setTimeout(() => {
    for (const el of beats) el.setAttribute("data-vc-settled", "");
  }, 2600);

  return () => window.clearTimeout(settled);
}

/**
 * Ambient intensity.
 *
 * The hero's atmosphere is a slow drift, and a drift that never changes is
 * wallpaper. This raises `--vc-ambient-level` on the page's own sections when
 * they occupy the viewport, so atmosphere concentrates where the reader is
 * looking and relaxes elsewhere. One observer, one custom property, no layout.
 *
 * Sections that are not in view sit at the resting level defined in CSS, so this
 * is an enhancement rather than a dependency.
 */
export function setupAmbientFocus(root: ParentNode = document): () => void {
  if (prefersReducedMotion()) return () => {};
  if (typeof IntersectionObserver !== "function") return () => {};

  const sections = Array.from(root.querySelectorAll<HTMLElement>(`[${AMBIENT_ATTR}]`));
  if (sections.length === 0) return () => {};

  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        const el = entry.target as HTMLElement;
        el.style.setProperty("--vc-ambient-level", entry.isIntersecting ? "1" : "0.45");
        /*
         * Park the section's ambient animation while it is off screen.
         *
         * `--vc-ambient-level` dims the atmosphere but does not stop it: the
         * hero's network field kept eight packet tweens and a breath running
         * after the reader had scrolled a full page past it. That is exactly the
         * "perpetual animation" the brief rules out — it costs battery and main
         * thread for something nobody can see, on every section at once.
         *
         * `animation-play-state` is the cheapest possible fix: no new observer,
         * no JS per frame, and the animation resumes exactly where it stopped
         * if the reader scrolls back. Reduced motion never gets here (the early
         * return above), and CSS still holds the static resting frame.
         */
        el.dataset.animState = entry.isIntersecting ? "running" : "paused";
      }
    },
    { threshold: [0, 0.35] },
  );

  for (const el of sections) observer.observe(el);
  return () => observer.disconnect();
}
