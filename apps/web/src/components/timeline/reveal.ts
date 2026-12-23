// apps/web/src/components/timeline/reveal.ts
//
// Bringing the timeline into view for "Open in timeline" (components/panel/frame.ts): in Stacked it sits below the
// replay, off the screen of most laptops. The page scrolls the least that shows the whole timeline (or its top, when it
// is taller than the window), smoothly on the tab the reader is on unless they asked for reduced motion, at once on a
// tab that just opened. Until the page around it has settled (the replay above grows as it loads) or the reader does
// anything, it is held there. The detail window then moves off it (panel/detail-window.tsx).

"use client";

import { useEffect, type RefObject } from "react";

import { placeWindowClearOf } from "@/components/panel/detail-window";

/** How long the page may take to settle after the timeline came into view. */
const SETTLE_MS = 4000;

let asked: { smooth: boolean } | null = null;
let show: (() => void) | null = null;

/** Bring the timeline into view, now or when it appears. `smooth`: it is on the page already. */
export function revealTimeline(smooth: boolean): void {
  asked = { smooth };
  show?.();
}

function reveal(el: HTMLElement, smooth: boolean): () => void {
  const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  const align = (behavior: ScrollBehavior) => {
    const fits = el.getBoundingClientRect().height <= window.innerHeight - 32;
    el.scrollIntoView?.({ block: fits ? "nearest" : "start", behavior });
  };
  const animated = smooth && !still;
  let settled = false;
  const clear = () => {
    settled = true;
    placeWindowClearOf(el);
  };
  align(animated ? "smooth" : "instant");
  if (!animated) clear();
  const wait = animated ? window.setTimeout(clear, 700) : 0;
  const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(() => settled && (align("instant"), clear()));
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

/** The timeline's side: `target` is brought into view when asked for, or as it mounts if it was asked for before. */
export function useTimelineReveal(target: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    let stop: (() => void) | null = null;
    const run = () => {
      if (!asked || !target.current) return;
      const { smooth } = asked;
      asked = null;
      stop?.();
      stop = reveal(target.current, smooth);
    };
    show = run;
    run();
    return () => {
      if (show === run) show = null;
      stop?.();
    };
  }, [target]);
}
