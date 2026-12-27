// apps/web/src/components/pull/strip-logic.ts
//
// The pull strip's pure logic (pull-strip.tsx): the axis's ticks, where each window's name goes and what a key does.

import type { PullDigestData } from "@/lib/queries";

type Window = PullDigestData["coverage_windows"][number];

const STEPS_S = [5, 10, 15, 30, 60, 120, 300];

/** Tick times: 0, round steps (at most eight) and the pull's end; a step too close to the end gives way to it. */
export function stripTicks(durationMs: number): number[] {
  if (durationMs <= 0) return [0];
  const step = (STEPS_S.find((s) => durationMs / (s * 1000) <= 8) ?? 600) * 1000;
  const ticks: number[] = [];
  for (let ms = 0; ms < durationMs - step / 2; ms += step) ticks.push(ms);
  ticks.push(durationMs);
  return ticks;
}

export interface StripWindow {
  ref: string;
  label: string;
  /** Its mark and number, for a strip too narrow for names. */
  short: string;
  covered: boolean;
  startMs: number;
  endMs: number;
  /** The name sits left of its window, ending at it: there is no room after it. */
  labelBefore: boolean;
  /** The room the name has, as a share of the strip. */
  roomPct: number;
}

/** Past this share of the strip a window's name goes before it. */
const LATE_PCT = 82;

/** A name needs about this share of the strip; with less before the wipe's line it goes before its window. */
const NAME_PCT = 12;

/** The windows in time order, each name given the room up to its neighbour or to the wipe's line; two names that share a gap halve it. */
export function stripWindows(
  windows: readonly Window[],
  durationMs: number,
  name: (w: Window) => string,
  wipeMs: number | null = null,
): StripWindow[] {
  const sorted = [...windows].sort((a, b) => a.t_ms - b.t_ms);
  const pct = (ms: number) => (durationMs > 0 ? (Math.min(durationMs, ms) / durationMs) * 100 : 0);
  const toWipeOf = (w: Window) => (wipeMs === null || wipeMs < w.t_ms ? Infinity : pct(wipeMs) - pct(w.t_ms));
  const before = sorted.map((w) => pct(w.t_ms) > LATE_PCT || toWipeOf(w) < NAME_PCT);
  return sorted.map((w, i) => {
    const toWipe = toWipeOf(w);
    const labelBefore = before[i]!;
    const previous = sorted[i - 1];
    const next = sorted[i + 1];
    const shared = labelBefore ? previous && !before[i - 1] : next && before[i + 1];
    const gap = labelBefore
      ? pct(w.t_ms) - (previous ? pct(shared ? previous.t_ms : previous.end_ms) : 0)
      : (next ? pct(next.t_ms) : 100) - pct(w.t_ms);
    const roomPct = Math.min(shared ? gap / 2 : gap, labelBefore ? Infinity : toWipe);
    return {
      ref: w.ref,
      label: name(w),
      short: `${w.covered ? "✓" : "✗"} ${w.occurrence}`,
      covered: w.covered,
      startMs: w.t_ms,
      endMs: w.end_ms,
      labelBefore,
      roomPct: Math.max(0, roomPct),
    };
  });
}

/** Where a key moves the playhead, or null for a key the strip leaves alone. */
export function stripKeyTarget(key: string, shift: boolean, ms: number, durationMs: number): number | null {
  const step = shift ? 10_000 : 1000;
  const to =
    key === "ArrowLeft" || key === "ArrowDown"
      ? ms - step
      : key === "ArrowRight" || key === "ArrowUp"
        ? ms + step
        : key === "PageDown"
          ? ms - 10_000
          : key === "PageUp"
            ? ms + 10_000
            : key === "Home"
              ? 0
              : key === "End"
                ? durationMs
                : null;
  return to === null ? null : Math.min(durationMs, Math.max(0, to));
}
