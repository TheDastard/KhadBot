// apps/web/src/components/timeline/chart/whole-pull-strip.tsx
//
// The whole-pull strip: while the axis is zoomed in, a short overview of the whole pull above the chart, so the reader
// sees where the part in view sits and can move it. It is its own dark inset (not a channel row): the phase names,
// every mechanic's activity as a grey density strip and a red tick per failure (mechanics-channel.ts's
// `activityBins` and `failureTicks`, at the whole pull's scale), and a box over the part in view, with a funnel down
// to the chart. Dragging the box moves the view; pressing anywhere else jumps the view there (centred) and keeps
// dragging. The box follows the track's scroll and zoom through the chart's view store (crosshair-store.ts), and the
// chart scrolls the track for every move here (`onMove`, the view's new start), so the two stay in sync both ways.
//
// The box is one focusable slider named for the view ("Visible: 1:40 to 2:40 of 7:57"): arrow keys move it a tenth
// of the view, Page Up and Page Down a whole view, Home and End to the pull's ends (pan.ts, `stepView`). At the whole
// pull the strip folds away (height and fade, with the chart's shared motion, motion.ts; not under reduced motion) and
// is inert.
//
// The zoom buttons sit above the chart, so the strip opens just below the one pressed. When Zoom in opens it and it
// still ends up outside the window (the buttons at the window's bottom edge), `revealStrip` scrolls it into view once
// it has opened, by the least distance, smoothly unless the reader prefers reduced motion.

"use client";

import { memo, useMemo, useRef, type KeyboardEvent, type PointerEvent, type Ref } from "react";

import { cn } from "@/lib/utils";

import type { Phase } from "./chart-svg";
import { useView, type ViewStore } from "../crosshair-store";
import { densityBins } from "../marker-packing";
import type { TimelineModel } from "../markers";
import { activityBins, failureTicks } from "../rows/mechanics-channel";
import { MOTION_MS, STRIP_MOTION, prefersReducedMotion } from "../motion";
import { startCentredOn, stepView, visibleText } from "./pan";

/** The strip's height and the funnel's under it, px. */
export const H_STRIP_BOX = 34;
export const H_FUNNEL = 10;
const ACTIVITY_MAX = 10;

export interface WholePullStripProps {
  model: TimelineModel;
  durationMs: number;
  phases: readonly Phase[];
  view: ViewStore;
  /** Shown only while the axis is zoomed in. */
  zoomed: boolean;
  /** Move the view to start at this time (the chart scrolls the track). */
  onMove: (startMs: number) => void;
  ref?: Ref<HTMLDivElement>;
}

/**
 * Once the strip has opened (one motion, or at once under reduced motion), scrolls it into view if any of it is outside
 * the window: by the least distance (`block: "nearest"`), smoothly unless the reader prefers reduced motion.
 */
export function revealStrip(el: HTMLElement | null): void {
  if (!el || typeof window === "undefined") return;
  const reduced = prefersReducedMotion();
  window.setTimeout(
    () => {
      // The chart may be gone by then (a navigation, a test's teardown).
      if (typeof window === "undefined" || !el.isConnected) return;
      const rect = el.getBoundingClientRect();
      if (rect.top >= 0 && rect.bottom <= window.innerHeight) return;
      el.scrollIntoView?.({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
    },
    reduced ? 0 : MOTION_MS,
  );
}

export const WholePullStrip = memo(function WholePullStrip({
  model,
  durationMs,
  phases,
  view,
  zoomed,
  onMove,
  ref,
}: WholePullStripProps) {
  return (
    <div
      ref={ref}
      data-testid="whole-pull-strip"
      data-shown={zoomed ? "" : undefined}
      inert={!zoomed}
      aria-hidden={!zoomed}
      className={cn(
        "grid min-w-[calc(var(--label-col)_+_610px)]",
        STRIP_MOTION,
        zoomed ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0",
      )}
    >
      <div className="min-h-0 overflow-hidden">
        {/* The chart's label column (its width is the --label-col variable the chart sets), so the box lines up. */}
        <div className="grid grid-cols-[var(--label-col)_minmax(0,1fr)] gap-x-2.5 pt-0.5">
          <div className="flex flex-col justify-center text-[11px] text-mut" style={{ height: H_STRIP_BOX }}>
            <span className="font-mono text-[10.5px] font-medium tracking-[.08em] uppercase">Whole pull</span>
            <span>Drag the box or click to jump</span>
          </div>
          <StripTrack model={model} durationMs={durationMs} phases={phases} view={view} onMove={onMove} />
        </div>
      </div>
    </div>
  );
});

function StripTrack({ model, durationMs, phases, view, onMove }: Omit<WholePullStripProps, "zoomed" | "ref">) {
  const ref = useRef<HTMLDivElement>(null);
  // While a press is held: how far into the view the pointer grabbed it, ms.
  const grab = useRef<number | null>(null);
  const v = useView(view);
  const span = v.endMs - v.startMs;
  const pctOf = (ms: number) => (durationMs > 0 ? (Math.min(durationMs, Math.max(0, ms)) / durationMs) * 100 : 0);
  const msAt = (clientX: number) => {
    const rect = ref.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return 0;
    return Math.min(durationMs, Math.max(0, ((clientX - rect.left) / rect.width) * durationMs));
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    const at = msAt(event.clientX);
    const { startMs, endMs } = view.get();
    const inBox = at >= startMs && at <= endMs;
    grab.current = inBox ? at - startMs : (endMs - startMs) / 2;
    if (!inBox) onMove(startCentredOn(at, endMs - startMs, durationMs));
    event.currentTarget.setPointerCapture?.(event.pointerId);
    ref.current?.querySelector<HTMLElement>("[data-view-box]")?.focus({ preventScroll: true });
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (grab.current === null) return;
    onMove(msAt(event.clientX) - grab.current);
  };
  const onPointerUp = () => {
    grab.current = null;
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const next = stepView(event.key, view.get(), durationMs);
    if (next === null) return;
    event.preventDefault();
    onMove(next);
  };

  const left = pctOf(v.startMs);
  const right = pctOf(v.endMs);
  return (
    <div className="min-w-0">
      <div
        ref={ref}
        data-strip-track=""
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        className="relative cursor-pointer touch-none overflow-hidden rounded-md border border-line bg-bg select-none"
        style={{ height: H_STRIP_BOX }}
      >
        <StripContent model={model} durationMs={durationMs} phases={phases} />
        <div
          data-view-box=""
          role="slider"
          tabIndex={0}
          aria-label={visibleText(v, durationMs)}
          aria-valuemin={0}
          aria-valuemax={Math.round(Math.max(0, durationMs - span) / 1000)}
          aria-valuenow={Math.round(v.startMs / 1000)}
          aria-valuetext={visibleText(v, durationMs)}
          aria-orientation="horizontal"
          onKeyDown={onKeyDown}
          className={cn(
            "absolute inset-y-0 cursor-grab border-x-2 border-info bg-info/15 active:cursor-grabbing",
            "focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-info",
          )}
          style={{ left: `${left}%`, width: `${Math.max(0, right - left)}%` }}
        />
      </div>
      <svg
        aria-hidden
        viewBox={`0 0 100 ${H_FUNNEL}`}
        preserveAspectRatio="none"
        className="block w-full"
        style={{ height: H_FUNNEL }}
      >
        <polygon data-funnel="" points={`${left},0 ${right},0 100,${H_FUNNEL} 0,${H_FUNNEL}`} className="fill-info/10" />
      </svg>
    </div>
  );
}

/** The strip's drawing: phase names, mechanic activity and failure ticks, at the whole pull's scale. */
const StripContent = memo(function StripContent({
  model,
  durationMs,
  phases,
}: {
  model: TimelineModel;
  durationMs: number;
  phases: readonly Phase[];
}) {
  const activity = useMemo(() => activityBins(model, durationMs, densityBins(1)), [model, durationMs]);
  const ticks = useMemo(() => failureTicks(model), [model]);
  const pctOf = (ms: number) => `${durationMs > 0 ? (Math.min(durationMs, Math.max(0, ms)) / durationMs) * 100 : 0}%`;
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0">
      {phases.map((p, i) => (
        <span
          key={`${p.id}-${i}`}
          data-strip-phase={p.id}
          className={cn("absolute top-0 bottom-0 pl-1.5", i > 0 && "border-l border-line")}
          style={{ left: pctOf(p.start_ms) }}
        >
          <span className="font-mono text-[10px] leading-[18px] whitespace-nowrap text-mut">{p.name ?? p.id}</span>
        </span>
      ))}
      {activity.peak > 0 &&
        activity.counts.map((n, i) =>
          n > 0 ? (
            <span
              key={i}
              data-strip-activity=""
              className="absolute bottom-1.5 bg-mut opacity-60"
              style={{
                left: pctOf(i * activity.binMs),
                width: pctOf(activity.binMs),
                height: Math.max(2, Math.round((n / activity.peak) * ACTIVITY_MAX)),
              }}
            />
          ) : null,
        )}
      {ticks.map((m) => (
        <span
          key={m.id}
          data-strip-failure={m.id}
          className="absolute bottom-4 h-2 w-0.5 -translate-x-1/2 bg-bad"
          style={{ left: pctOf(m.tMs) }}
        />
      ))}
    </div>
  );
});
