// apps/web/src/components/timeline/motion.ts
//
// The timeline's one motion: a duration and an easing, defined here once and used by everything in the chart that
// moves. The chart's root carries them as CSS custom properties; the classes below read them, and every transition is
// behind Tailwind's `motion-safe:`, so under `prefers-reduced-motion: reduce` nothing transitions. The one piece of
// motion JS drives (rows kept a moment while they collapse, `useLeavingRows` in row-presence.ts) asks
// `prefersReducedMotion()` and skips it.
//
// Motion answers the reader: the root starts with a 0 ms duration (`MOTION_OFF`) and gets the shared one on the
// reader's first press, key or wheel in the chart (`settleMotion`), so the first render, and what lands just after it
// (the mechanics' facts, which can reshape the Mechanics channel), never animate.
//
// What moves, and by which property:
//   - row boxes, row backgrounds and the Mechanics channel's inner rows: `transform` (translateY, their place), `height`
//     and `opacity` (`ROW_MOTION`); a row label: `height` (the label column is a flex column);
//   - the track and the label column: `height` (`HEIGHT_MOTION`), never `width`, which is the zoom;
//   - markers: `transform` only (`MARKER_MOTION`; their row's offset is a translateY), never `left` or `width`, which
//     follow the zoom at once;
//   - the time axis and the crosshair's foot: `transform` and `height`, so they ride the track's bottom;
//   - the whole-pull strip: `grid-template-rows` and `opacity`.
// A row or inner row that appears once motion has started fades in (`ENTER_FADE`, CSS `@starting-style`, only under
// the root's `data-settled`).

import type { CSSProperties } from "react";

/** The one duration, ms (150 to 250 keeps it brisk). */
export const MOTION_MS = 200;
/** The one easing: fast out of the start, settling gently (a decelerating curve). */
export const MOTION_EASING = "cubic-bezier(0.2, 0, 0, 1)";

/** The custom properties the classes read, on the chart's root once motion has started (`settleMotion`). */
export const MOTION_VARS = {
  "--tl-motion-duration": `${MOTION_MS}ms`,
  "--tl-motion-easing": MOTION_EASING,
} as CSSProperties;
/** The root's custom properties as it first renders: no duration, so nothing moves yet. */
export const MOTION_OFF = { ...MOTION_VARS, "--tl-motion-duration": "0ms" } as CSSProperties;

/**
 * Starts the chart's motion, on the reader's first press, key or wheel in it: the shared duration on its root, and
 * `data-settled`, which lets rows that appear from then on fade in. Written straight to the element, so it costs no
 * render; the root's `style` prop never changes, so React leaves the value alone. Idempotent.
 */
export function settleMotion(root: HTMLElement | null): void {
  if (!root || root.hasAttribute("data-settled")) return;
  root.style.setProperty("--tl-motion-duration", `${MOTION_MS}ms`);
  root.setAttribute("data-settled", "");
}

/** The shared timing, as classes: every transition below uses it. */
export const MOTION_TIMING = "motion-safe:duration-(--tl-motion-duration) motion-safe:ease-(--tl-motion-easing)";

/** A row: its place (translateY), its height and its fade. */
export const ROW_MOTION = `motion-safe:transition-[transform,height,opacity] ${MOTION_TIMING}`;
/** The track, the label column and a row label: height only (the track's width is the zoom and stays instant). */
export const HEIGHT_MOTION = `motion-safe:transition-[height] ${MOTION_TIMING}`;
/** A marker: its row's offset (translateY) only; its x (`left`, `width`) follows the zoom at once. */
export const MARKER_MOTION = `motion-safe:transition-transform ${MOTION_TIMING}`;
/** The axis and the crosshair: they follow the track's bottom. */
export const AXIS_MOTION = `motion-safe:transition-[transform,height] ${MOTION_TIMING}`;
/** The whole-pull strip folding in and out. */
export const STRIP_MOTION = `motion-safe:transition-[grid-template-rows,opacity] ${MOTION_TIMING}`;
/** A row that appears after the first render fades in from transparent. */
export const ENTER_FADE = "motion-safe:in-data-settled:starting:opacity-0";

/** A vertical offset as a transform, so a change moves the element without laying it out again. */
export function atY(y: number): CSSProperties {
  return { top: 0, transform: `translateY(${y}px)` };
}

/** The offset `atY` set, px (tests and the e2e suite read it back). */
export function yOf(el: HTMLElement): number {
  const match = /translateY\((-?[\d.]+)px\)/.exec(el.style.transform);
  return match ? parseFloat(match[1]!) : parseFloat(el.style.top) || 0;
}

/** Whether the reader asked for reduced motion; JS-driven motion checks it. */
export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}
