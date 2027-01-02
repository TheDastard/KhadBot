// apps/web/src/components/timeline/chart/crosshair.tsx
//
// What the track draws over its rows for the pointer: the crosshair (a 1 px info line from the phases' foot to the
// axis, with a time chip on the axis) and the brush's box while a window is being picked. Both are placed by writing
// their style from a subscription, never by rendering, so a pointer move costs no React render at all. The crosshair
// follows the chart's crosshair store (crosshair-store.ts) and hides while it is null.
// Its height (and the chip, which hangs from its foot) follows the axis with the rows' motion (motion.ts); its x never
// transitions.

"use client";

import { useLayoutEffect, useRef } from "react";

import { formatClock } from "@/lib/format";
import { currentPlayhead, subscribePlayhead } from "@/lib/playhead";
import { cn } from "@/lib/utils";

import type { CrosshairStore } from "../crosshair-store";
import { AXIS_MOTION } from "../motion";

/** The chip's anchor near the track's ends, so it is never cut off: left-aligned, centred or right-aligned. */
export function chipShift(pct: number): string {
  return pct < 2 ? "0%" : pct > 98 ? "-100%" : "-50%";
}

export function Crosshair({
  store,
  durationMs,
  top,
  axis,
}: {
  store: CrosshairStore;
  durationMs: number;
  /** The line's top and the axis's top, px from the track's top. */
  top: number;
  axis: number;
}) {
  const line = useRef<HTMLDivElement>(null);
  const chip = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const draw = () => {
      const el = line.current;
      const label = chip.current;
      if (!el || !label) return;
      const ms = store.get();
      el.hidden = ms === null || durationMs <= 0;
      if (ms === null || durationMs <= 0) return;
      const pct = (Math.min(durationMs, Math.max(0, ms)) / durationMs) * 100;
      el.style.left = `${pct}%`;
      el.dataset.ms = String(Math.round(ms));
      label.textContent = formatClock(ms);
      label.style.transform = `translateX(${chipShift(pct)})`;
    };
    draw();
    return store.subscribe(draw);
  }, [store, durationMs]);
  return (
    <div
      ref={line}
      aria-hidden
      data-testid="crosshair"
      className={cn("pointer-events-none absolute w-px bg-info", AXIS_MOTION)}
      style={{ top, height: Math.max(0, axis - top) }}
    >
      <span
        ref={chip}
        className="absolute left-0 rounded-sm bg-info px-1.5 font-mono text-[11px] leading-4 font-semibold text-bg"
        style={{ top: "calc(100% + 1px)" }}
      />
    </div>
  );
}

/**
 * The playhead the replay shares (lib/playhead.ts): a 2 px accent line across the rows, placed from a subscription
 * like the crosshair, so playback costs no React render. Hidden while there is no playhead (no `?t`).
 */
export function PlayheadLine({ durationMs, top, axis }: { durationMs: number; top: number; axis: number }) {
  const line = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const draw = () => {
      const el = line.current;
      if (!el) return;
      const ms = currentPlayhead();
      el.hidden = ms === null || durationMs <= 0;
      if (ms === null || durationMs <= 0) return;
      el.style.left = `${(Math.min(durationMs, Math.max(0, ms)) / durationMs) * 100}%`;
      el.dataset.ms = String(Math.round(ms));
    };
    draw();
    return subscribePlayhead(draw);
  }, [durationMs]);
  return (
    <div
      ref={line}
      aria-hidden
      hidden
      data-testid="playhead"
      className={cn("pointer-events-none absolute -ml-px w-0.5 bg-acc", AXIS_MOTION)}
      style={{ top, height: Math.max(0, axis - top) }}
    />
  );
}

/** The brush's box: hidden until the brush moves it (`showBrush`). */
export function BrushBox({ boxRef, height }: { boxRef: React.RefObject<HTMLDivElement | null>; height: number }) {
  return (
    <div
      ref={boxRef}
      aria-hidden
      hidden
      data-testid="brush-box"
      className="pointer-events-none absolute top-0 border border-acc bg-acct/50"
      style={{ height }}
    />
  );
}

/** Shows the brush's box over [startMs, endMs], or hides it with null. */
export function showBrush(el: HTMLElement | null, window: { startMs: number; endMs: number } | null, durationMs: number) {
  if (!el) return;
  el.hidden = !window || durationMs <= 0;
  if (!window || durationMs <= 0) return;
  el.style.left = `${(window.startMs / durationMs) * 100}%`;
  el.style.width = `${((window.endMs - window.startMs) / durationMs) * 100}%`;
}
