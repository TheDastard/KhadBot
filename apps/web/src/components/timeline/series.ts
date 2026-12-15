// apps/web/src/components/timeline/series.ts
//
// The damage taken vs healing channel's numbers, from the payload's per-second arrays (`damage_taken_per_s`,
// `healing_per_s`: index i covers the pull's ms [i*1000, (i+1)*1000)). Pure functions; channel-series.tsx draws them.
//
// - Both lines are a centred 5 s rolling mean (`rollingMean`): second i averages seconds i-2 to i+2, and at the pull's
//   edges only the seconds that exist, so a spike is drawn where it happened and the ends aren't pulled to 0.
// - One shared y scale for both lines, from 0 to a round value at or above the higher line's peak (`seriesTop`).
// - The deficit (`deficitPolygons`): one polygon per run of seconds where the damage taken line is above the healing
//   line, its edges along both lines and its ends where they cross (interpolated between seconds).
// - Points sit at the middle of their second, in seconds, so the SVG's viewBox is the pull's length in seconds wide
//   and lines up with the percentage scale every other row uses.

import { formatClock, formatCompact } from "@/lib/format";

/** The rolling mean's width, seconds. */
export const SERIES_WINDOW_S = 5;

/** The mean of each second with its neighbours: `window` seconds centred on it, fewer at the edges. */
export function rollingMean(values: readonly number[], window = SERIES_WINDOW_S): number[] {
  const half = Math.floor(Math.max(1, window) / 2);
  const prefix = [0];
  for (const v of values) prefix.push(prefix[prefix.length - 1]! + v);
  return values.map((_, i) => {
    const lo = Math.max(0, i - half);
    const hi = Math.min(values.length, i + half + 1);
    return (prefix[hi]! - prefix[lo]!) / (hi - lo);
  });
}

/** A round value at or above `peak` (1, 2, 2.5 or 5 times a power of ten); 1 when there is nothing to draw. */
export function niceCeil(peak: number): number {
  if (!(peak > 0)) return 1;
  const pow = 10 ** Math.floor(Math.log10(peak));
  for (const step of [1, 2, 2.5, 5, 10]) if (step * pow >= peak) return step * pow;
  return 10 * pow;
}

/** The shared y scale's top: a round value at or above both lines' peak. */
export function seriesTop(taken: readonly number[], healing: readonly number[]): number {
  return niceCeil(Math.max(0, ...taken, ...healing));
}

/** "1.2M/s": the scale's top, as the row's corner label. */
export function rateText(value: number): string {
  return `${formatCompact(value)}/s`;
}

/** A point of a line or polygon: x in seconds from the pull's start, the value per second. */
export type SeriesPoint = readonly [x: number, value: number];

/** Second i's point sits at the middle of the second. */
export const pointX = (i: number) => i + 0.5;

/**
 * The runs where damage taken is above healing, each a closed polygon: along the damage taken line from where it
 * rises above the healing line to where it falls back, then back along the healing line. A crossing between two
 * seconds is interpolated; a run at either end of the pull starts or stops at that second.
 */
export function deficitPolygons(taken: readonly number[], healing: readonly number[]): SeriesPoint[][] {
  const n = Math.min(taken.length, healing.length);
  const out: SeriesPoint[][] = [];
  let upper: SeriesPoint[] = [];
  let lower: SeriesPoint[] = [];
  const crossing = (i: number): SeriesPoint => {
    // Between seconds i-1 and i the difference changes sign: where it is 0, both lines meet.
    const d0 = taken[i - 1]! - healing[i - 1]!;
    const d1 = taken[i]! - healing[i]!;
    const f = d0 === d1 ? 0 : d0 / (d0 - d1);
    return [pointX(i - 1) + f, healing[i - 1]! + f * (healing[i]! - healing[i - 1]!)];
  };
  const close = () => {
    if (upper.length) out.push([...upper, ...lower.reverse()]);
    upper = [];
    lower = [];
  };
  for (let i = 0; i < n; i++) {
    const above = taken[i]! > healing[i]!;
    if (above) {
      if (!upper.length && i > 0) {
        const p = crossing(i);
        upper.push(p);
      }
      upper.push([pointX(i), taken[i]!]);
      lower.push([pointX(i), healing[i]!]);
    } else if (upper.length) {
      upper.push(crossing(i));
      close();
    }
  }
  close();
  return out;
}

/** How many whole seconds the damage taken line is above the healing line. */
export function deficitSeconds(taken: readonly number[], healing: readonly number[]): number {
  let n = 0;
  for (let i = 0; i < Math.min(taken.length, healing.length); i++) if (taken[i]! > healing[i]!) n++;
  return n;
}

/** The points as an SVG `points` attribute: x in seconds, y in px from the plot's top (`height` at 0). */
export function svgPoints(points: readonly SeriesPoint[], top: number, height: number): string {
  return points.map(([x, v]) => `${+x.toFixed(3)},${+(height - (v / top) * height).toFixed(2)}`).join(" ");
}

/** A line's points, one per second. */
export function linePoints(values: readonly number[]): SeriesPoint[] {
  return values.map((v, i) => [pointX(i), v]);
}

// ---------------------------------------------------------------------------
// The channel's model
// ---------------------------------------------------------------------------

export interface SeriesModel {
  /** The payload's per-second values. */
  takenPerS: readonly number[];
  healingPerS: readonly number[];
  /** The 5 s means the lines draw. */
  taken: number[];
  healing: number[];
  /** The shared y scale's top. */
  top: number;
  /** The second (index) with the most damage taken in the 5 s mean, -1 when nothing was taken. */
  peakS: number;
  /** Seconds the damage taken line is above the healing line. */
  deficitS: number;
}

export function buildSeries(takenPerS: readonly number[], healingPerS: readonly number[]): SeriesModel {
  const taken = rollingMean(takenPerS);
  const healing = rollingMean(healingPerS);
  let peakS = -1;
  taken.forEach((v, i) => {
    if (v > 0 && (peakS < 0 || v > taken[peakS]!)) peakS = i;
  });
  return {
    takenPerS,
    healingPerS,
    taken,
    healing,
    top: seriesTop(taken, healing),
    peakS,
    deficitS: deficitSeconds(taken, healing),
  };
}

/** Whether there is anything to draw: some second with damage taken or healing. */
export function seriesHasData(s: Pick<SeriesModel, "takenPerS" | "healingPerS">): boolean {
  return s.takenPerS.some((v) => v > 0) || s.healingPerS.some((v) => v > 0);
}

/** The 5 s means at a time (ms from the pull's start), or null outside the pull. */
export function readoutAt(s: SeriesModel, atMs: number): { second: number; taken: number; healing: number } | null {
  const second = Math.floor(atMs / 1000);
  const n = Math.max(s.taken.length, s.healing.length);
  if (!(second >= 0 && second < n)) return null;
  return { second, taken: s.taken[second] ?? 0, healing: s.healing[second] ?? 0 };
}

/** The row's accessible summary: the peak damage taken and its time, and the seconds in deficit. */
export function seriesSummary(s: SeriesModel): string {
  const head = "Damage taken vs healing per second, 5 s average";
  if (s.peakS < 0) return `${head}: no damage taken`;
  const deficit = s.deficitS === 1 ? "1 second" : `${s.deficitS} seconds`;
  return `${head}: damage taken peaks at ${rateText(s.taken[s.peakS]!)} at ${formatClock(s.peakS * 1000)}; above healing for ${deficit}`;
}
