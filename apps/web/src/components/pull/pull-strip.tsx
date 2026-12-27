// apps/web/src/components/pull/pull-strip.tsx
//
// The pull strip, under the tabs on every page: the whole pull on one line, with its damage windows (and whether each
// was covered), phase starts, deaths, the point the wipe was decided (wipes only) and the playhead. It is one slider:
// press or drag, or the arrow keys (1 s; with Shift, or Page Up and Down, 10 s; Home and End), move the playhead and
// nothing else. The playhead is drawn by writing to the element from a subscription (lib/playhead.ts), so playback and
// dragging re-render nothing. Its marks come from the digest and the timeline the pull's frame has already loaded; the
// deaths from the timeline, since the digest lists ten at most. On a phone a window's name is its mark and number.

"use client";

import { memo, useCallback, useId, useLayoutEffect, useRef, type KeyboardEvent, type PointerEvent } from "react";

import { formatClock, formatClockTenths } from "@/lib/format";
import { commitPlayhead, currentPlayhead, setLivePlayhead, subscribePlayhead } from "@/lib/playhead";
import { usePullTimeline, type PullDigestData } from "@/lib/queries";
import { cn } from "@/lib/utils";

import type { Names } from "./names";
import { stripKeyTarget, stripTicks, stripWindows } from "./strip-logic";

interface Props {
  code: string;
  fight: number;
  digest: PullDigestData;
  names: Names;
}

export const PullStrip = memo(function PullStrip({ code, fight, digest, names }: Props) {
  const duration = digest.duration_ms;
  const timeline = usePullTimeline(code, fight).data;
  const phases = timeline?.phases ?? [];
  const deaths = timeline?.deaths ?? digest.deaths;
  const slider = useRef<HTMLDivElement>(null);
  const line = useRef<HTMLSpanElement>(null);
  const dragging = useRef(false);
  const describedBy = useId();
  const pct = (ms: number) => (duration > 0 ? (Math.min(duration, Math.max(0, ms)) / duration) * 100 : 0);
  const wipeAt = digest.outcome === "wipe" ? digest.cutoff_ms : null;
  // The wipe's own words stand at the end, so no name runs under them.
  const wipeAtEnd = wipeAt !== null && pct(wipeAt) > 85;
  const windows = stripWindows(
    digest.coverage_windows,
    duration,
    (w) => `${names.window(w.window_id)} #${w.occurrence}`,
    wipeAt,
  );

  useLayoutEffect(() => {
    const draw = () => {
      const ms = currentPlayhead();
      const at = Math.min(duration, Math.max(0, ms ?? 0));
      const el = slider.current;
      el?.setAttribute("aria-valuenow", String(Math.round(at / 1000)));
      el?.setAttribute("aria-valuetext", `${formatClockTenths(at)} of ${formatClock(duration)}`);
      if (line.current) {
        line.current.hidden = ms === null;
        line.current.style.left = `${duration > 0 ? (at / duration) * 100 : 0}%`;
      }
    };
    draw();
    return subscribePlayhead(draw);
  }, [duration]);

  const msAt = (clientX: number) => {
    const rect = slider.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return 0;
    return Math.round(Math.min(1, Math.max(0, (clientX - rect.left) / rect.width)) * duration);
  };
  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    dragging.current = true;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    event.currentTarget.focus({ preventScroll: true });
    setLivePlayhead(msAt(event.clientX));
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (dragging.current) setLivePlayhead(msAt(event.clientX));
  };
  // The address is written once, when the pointer lets go.
  const onPointerUp = useCallback(() => {
    if (!dragging.current) return;
    dragging.current = false;
    commitPlayhead(currentPlayhead() ?? 0);
  }, []);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const next = stripKeyTarget(event.key, event.shiftKey, currentPlayhead() ?? 0, duration);
    if (next === null) return;
    event.preventDefault();
    commitPlayhead(next);
  };

  return (
    <div className="@container px-4 md:px-7" data-testid="pull-strip">
      <div
        ref={slider}
        role="slider"
        tabIndex={0}
        aria-label="Pull timeline"
        aria-describedby={describedBy}
        aria-orientation="horizontal"
        aria-valuemin={0}
        aria-valuemax={Math.round(duration / 1000)}
        aria-valuenow={0}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onKeyDown={onKeyDown}
        className="relative mt-1 h-6 cursor-pointer touch-none overflow-hidden rounded-sm border border-line bg-bg select-none focus-visible:outline-2 focus-visible:outline-info"
      >
        <div aria-hidden className="pointer-events-none absolute inset-0 text-[11px] leading-[14px]">
          {wipeAt !== null ? (
            <span className="absolute inset-y-0 right-0 bg-s2" style={{ left: `${pct(wipeAt)}%` }} />
          ) : null}
          {phases.slice(1).map((p) => (
            <span
              key={`${p.id}-${p.start_ms}`}
              data-strip-phase={p.id}
              className="absolute inset-y-0 border-l border-mut"
              style={{ left: `${pct(p.start_ms)}%` }}
            />
          ))}
          {windows.map((w) => (
            <span key={w.ref}>
              <span
                data-strip-window={w.ref}
                data-covered={w.covered}
                className={cn("absolute inset-y-0 border-l-2", w.covered ? "border-ok bg-okt" : "border-bad bg-badt")}
                style={{ left: `${pct(w.startMs)}%`, width: `max(4px, ${pct(w.endMs) - pct(w.startMs)}%)` }}
              />
              <span
                className={cn("absolute top-0 overflow-hidden px-1 text-ellipsis whitespace-nowrap", w.covered ? "text-mut" : "text-ink")}
                style={
                  w.labelBefore
                    ? { right: wipeAtEnd ? `max(${100 - pct(w.startMs)}%, 68px)` : `${100 - pct(w.startMs)}%`, maxWidth: `${w.roomPct}%` }
                    : { left: `${pct(w.startMs)}%`, maxWidth: `${w.roomPct}%` }
                }
              >
                <span className="@min-[640px]:hidden">{w.short}</span>
                <span className="hidden @min-[640px]:inline">{w.covered ? w.label : `${w.label} not covered`}</span>
              </span>
            </span>
          ))}
          {deaths.map((d) => (
            <span
              key={d.ref}
              data-strip-death={d.ref}
              className={cn(
                "absolute bottom-0 -translate-x-1/2 text-[13px] leading-[9px] font-semibold",
                d.after_cutoff ? "text-mut" : "text-ink",
              )}
              style={{ left: `${pct(d.t_ms)}%` }}
            >
              ×
            </span>
          ))}
          {wipeAt !== null ? (
            <>
              <span className="absolute inset-y-0 border-l border-dashed border-ink" style={{ left: `${pct(wipeAt)}%` }} />
              <span
                data-strip-wipe=""
                className="absolute top-0 bg-s2 px-1 whitespace-nowrap text-ink"
                style={
                  wipeAtEnd
                    ? { right: 0 }
                    : { left: `${pct(wipeAt)}%` }
                }
              >
                Wipe {formatClock(wipeAt)}
              </span>
            </>
          ) : null}
        </div>
        <span ref={line} hidden data-strip-playhead="" aria-hidden className="pointer-events-none absolute inset-y-0 -ml-px w-0.5 bg-acc" />
      </div>
      <div aria-hidden className="relative h-4 font-mono text-[10px] text-mut">
        {stripTicks(duration).map((ms) => (
          <span
            key={ms}
            className={cn(
              "absolute top-0",
              ms === 0 ? "" : ms === duration ? "-translate-x-full" : "-translate-x-1/2",
              ms !== duration && pct(ms) > 86 && "hidden @min-[640px]:inline",
            )}
            style={{ left: `${pct(ms)}%` }}
          >
            {formatClock(ms)}
          </span>
        ))}
      </div>
      <p id={describedBy} className="sr-only">
        {[
          windows.length
            ? `Damage windows: ${windows.map((w) => `${w.label} at ${formatClock(w.startMs)}, ${w.covered ? "covered" : "not covered"}`).join("; ")}.`
            : "No damage windows.",
          phases.length > 1 ? `Phases: ${phases.map((p) => `${p.name ?? p.id} at ${formatClock(p.start_ms)}`).join("; ")}.` : "",
          deaths.length
            ? `Deaths: ${deaths.length}, the first at ${formatClock(deaths[0]!.t_ms)}.`
            : "No deaths.",
          wipeAt !== null ? `Wipe decided at ${formatClock(wipeAt)}.` : "",
          "Arrow keys move the playhead.",
        ]
          .filter(Boolean)
          .join(" ")}
      </p>
    </div>
  );
});
