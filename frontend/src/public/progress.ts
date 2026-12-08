/**
 * Phase 36.3.2 — scroll-linked progress.
 *
 * ── Why this exists ────────────────────────────────────────────────────────
 *
 * The 36.3.1 page had ~67 elements each running its own small entrance. The
 * owner's judgement was correct: that reads as static despite the movement,
 * because nothing is *coordinated* and nothing responds to where the reader is.
 *
 * Scroll-linked storytelling needs a continuous value — "how far through this
 * section are we", 0 → 1. GSAP's ScrollTrigger is the usual answer and was
 * evaluated and measured (`motion-technology-36.3.2.md`): 45.4 kB gzip for what
 * this page needs is not a good trade, so it is written here instead.
 *
 * ── How it works, and the honest trade-off ─────────────────────────────────
 *
 * An IntersectionObserver decides *whether* any tracked section is near the
 * viewport. While none is, this module does no per-frame work at all: the scroll
 * listener is passive, and its handler returns immediately.
 *
 * While one is near, a passive `scroll` listener schedules a single
 * `requestAnimationFrame` callback that measures the tracked elements and writes
 * one custom property each, `--vc-p` (0 → 1). Measurements happen at most once
 * per frame, and the work is a `getBoundingClientRect` per live section plus one
 * style write — not a layout read per element per event.
 *
 * A `scroll` listener is used, deliberately and narrowly, because there is no way
 * to get a continuous scroll value with an observer alone: an
 * IntersectionObserver fires on threshold crossings, not continuously, so the
 * first version of this file produced a value that was set once and then frozen.
 * The listener is passive (never blocks scrolling), rAF-coalesced (at most one
 * measurement per frame), and inactive unless a tracked section is near the
 * viewport. The existing "no scroll listener" rule in the homepage's tests still
 * holds where it was written: `HomePage.tsx` attaches none.
 *
 * ── The honesty constraints ────────────────────────────────────────────────
 *
 *   * `--vc-p` defaults to `1` in CSS. If this module never runs — reduced
 *     motion, no JS, an exception, an unsupported browser — every scroll-linked
 *     visual renders in its COMPLETE state, never its empty one.
 *   * Reduced motion opts out before any listener is attached.
 *   * Everything is torn down on unmount.
 */

const PROGRESS_ATTR = "data-progress";
/** The property every scroll-linked rule reads. */
const PROP = "--vc-p";
/** How far outside the viewport counts as "near", in px. */
const RANGE = 240;

export function prefersReducedMotion(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return true;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Track every `[data-progress]` element in `root` (and `root` itself, if it
 * carries the attribute) and publish `--vc-p` on it.
 *
 * The value is a linear 0 → 1 mapping of the element's travel across the
 * viewport: 0 when its top edge reaches the bottom of the viewport, 1 when its
 * bottom edge reaches the top. Consumers map it in CSS however they like.
 */
export function setupScrollProgress(root: ParentNode = document): () => void {
  if (prefersReducedMotion()) return () => {};
  if (typeof window === "undefined") return () => {};

  /*
   * `querySelectorAll` searches descendants only. Callers legitimately pass the
   * tracked element itself, and matching only descendants silently produced zero
   * targets — the value stayed at its CSS default and the scroll-linked depth did
   * nothing at all, which looks identical to "working but subtle" unless the
   * computed value is actually read. It was, and it was wrong.
   */
  const sections = Array.from(root.querySelectorAll<HTMLElement>(`[${PROGRESS_ATTR}]`));
  if (root instanceof Element && root.matches(`[${PROGRESS_ATTR}]`)) {
    sections.unshift(root as HTMLElement);
  }
  if (sections.length === 0) return () => {};

  /** Whether any tracked section is near the viewport. Gates all per-frame work. */
  let live = false;
  let frame = 0;
  let stopped = false;

  const measure = () => {
    frame = 0;
    if (stopped || !live) return;
    const height = window.innerHeight || document.documentElement.clientHeight;
    if (height <= 0) return;

    for (const el of sections) {
      const rect = el.getBoundingClientRect();
      // A zero-height rect means layout has not run, or the element is not
      // rendered. Publishing a value would be a guess, so publish nothing and
      // leave the CSS default — the complete state — in place.
      if (rect.height === 0) continue;

      const total = height + rect.height;
      const raw = total > 0 ? (height - rect.top) / total : 1;
      const clamped = raw < 0 ? 0 : raw > 1 ? 1 : raw;
      // Three decimals is below the threshold of visible difference at any
      // realistic section height, and avoids a style write per sub-pixel change.
      el.style.setProperty(PROP, clamped.toFixed(3));
    }
  };

  const schedule = () => {
    if (frame || stopped || !live) return;
    frame = window.requestAnimationFrame(measure);
  };

  const nearest = new Set<HTMLElement>();

  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        const el = entry.target as HTMLElement;
        if (entry.isIntersecting) nearest.add(el);
        else nearest.delete(el);
      }
      live = nearest.size > 0;
      if (live) schedule();
    },
    { rootMargin: `${RANGE}px 0px ${RANGE}px 0px`, threshold: 0 },
  );

  for (const el of sections) observer.observe(el);

  // `passive` so this never delays scrolling; the handler is a single boolean
  // check plus, at most, one rAF request.
  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule, { passive: true });

  // One immediate pass so a section already on screen at load looks right
  // without waiting for the reader to move.
  live = true;
  schedule();

  return () => {
    stopped = true;
    observer.disconnect();
    window.removeEventListener("scroll", schedule);
    window.removeEventListener("resize", schedule);
    if (frame) window.cancelAnimationFrame(frame);
  };
}
