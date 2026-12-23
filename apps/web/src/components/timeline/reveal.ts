// apps/web/src/components/timeline/reveal.ts
//
// Bringing the timeline into view for "Open in timeline" (components/panel/frame.ts), and handing focus to the record
// it was opened for.
//
// In Stacked the timeline sits below the replay, off the screen of most laptops. The page scrolls the least that shows
// the whole timeline (or its top, when it is taller than the window), smoothly on the tab the reader is on unless they
// asked for reduced motion, at once on a tab that just opened. Until the page around it has settled (the replay above
// grows as it loads) or the reader does anything, it is held there.
//
// Focus goes to the section's heading as it comes into view, then to the record's marker once the chart has drawn it,
// whose tooltip gives the record's facts. A record with no marker leaves focus on the heading; a reader who has moved
// focus in the meantime keeps it.

"use client";

import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";

/** How long the page may take to settle after the timeline came into view. */
const SETTLE_MS = 4000;

/** The place the timeline was opened for. */
export interface RevealedRecord {
  ref: string;
  /** Its moment: a mechanic's ref has a marker per cluster. */
  tMs: number;
}

let asked: { smooth: boolean; record: RevealedRecord | null } | null = null;
let show: (() => void) | null = null;
/** The record whose marker is still to be focused, and the heading that has focus until then. */
let waiting: { record: RevealedRecord; heading: HTMLElement } | null = null;
let focusRecord: ((record: RevealedRecord) => void) | null = null;

/** Bring the timeline into view, now or when it appears. `smooth`: it is on the page already. */
export function revealTimeline(smooth: boolean, record: RevealedRecord | null): void {
  asked = { smooth, record };
  show?.();
}

/** After the next paint, when a window closing on the press has let go of focus and a new track has taken its scroll. */
function afterPaint(run: () => void): void {
  requestAnimationFrame(() => requestAnimationFrame(run));
}

function focusWaiting(): void {
  if (!waiting || !focusRecord) return;
  const { record, heading } = waiting;
  waiting = null;
  const active = document.activeElement;
  if (heading.isConnected && (!active || active === document.body || active === heading)) focusRecord(record);
}

function reveal(el: HTMLElement, smooth: boolean): () => void {
  const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  const align = (behavior: ScrollBehavior) => {
    const fits = el.getBoundingClientRect().height <= window.innerHeight - 32;
    el.scrollIntoView?.({ block: fits ? "nearest" : "start", behavior });
  };
  const animated = smooth && !still;
  let settled = !animated;
  align(animated ? "smooth" : "instant");
  const wait = animated ? window.setTimeout(() => (settled = true), 700) : 0;
  const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => settled && align("instant"));
  observer?.observe(document.body);
  const inputs = ["wheel", "pointerdown", "keydown", "touchstart"] as const;
  const stop = () => {
    observer?.disconnect();
    window.clearTimeout(wait);
    window.clearTimeout(end);
    inputs.forEach((type) => window.removeEventListener(type, stop, true));
  };
  const end = window.setTimeout(stop, SETTLE_MS);
  inputs.forEach((type) => window.addEventListener(type, stop, true));
  return stop;
}

/** The section's side: it is brought into view when asked for, or as it mounts if it was asked for before. */
export function useTimelineReveal(section: RefObject<HTMLElement | null>, heading: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    let stop: (() => void) | null = null;
    const run = () => {
      if (!asked || !section.current) return;
      const request = asked;
      const { smooth, record } = request;
      stop?.();
      stop = reveal(section.current, smooth);
      afterPaint(() => {
        // Answered now, not before: React's development mode mounts an effect twice, and the second has to ask again.
        if (asked !== request) return;
        asked = null;
        const title = heading.current;
        if (!title) return;
        title.focus({ preventScroll: true });
        waiting = record && { record, heading: title };
        focusWaiting();
      });
    };
    show = run;
    run();
    return () => {
      if (show === run) show = null;
      stop?.();
      waiting = null;
    };
  }, [section, heading]);
}

/** The chart's side: `focus` puts focus on a record's marker, or leaves it where it is when none is drawn. */
export function useRecordFocus(focus: (record: RevealedRecord) => void): void {
  const latest = useRef(focus);
  useLayoutEffect(() => {
    latest.current = focus;
  });
  useEffect(() => {
    const run = (record: RevealedRecord) => latest.current(record);
    focusRecord = run;
    afterPaint(focusWaiting);
    return () => {
      if (focusRecord === run) focusRecord = null;
    };
  }, []);
}
