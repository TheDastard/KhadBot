// apps/web/src/components/timeline/slice/slice-peaks.tsx
//
// The heavy moments a page points out on a slice's damage taken line (slice.tsx, `peaks`): a dot where the line
// stands, its time and size beside it where there is room, the biggest first. They are the page's own list drawn again,
// so assistive tech skips them here.

import { memo } from "react";

import { H_SERIES, SERIES_PLOT } from "../rows/channel-layout";
import { cutoffFlag } from "../chart/chart-svg";
import { labelPx } from "../marker-packing";
import type { TimeScale } from "../scale";
import type { SeriesModel } from "../series";

export interface SlicePeak {
  tMs: number;
  /** Its time and size, such as "5:00 · 4.1M/s". */
  label: string;
}

/** A dot's reach and the gap to its label, px. */
const DOT = 7;
/** How far down the row the cutoff's label and a peak's beside it reach, px. */
const FLAG_H = 30;

export interface PlacedPeak extends SlicePeak {
  xPx: number;
  side: "before" | "after" | null;
}

type Reach = readonly [from: number, to: number];

/**
 * Which side of its dot each label (given biggest first) has room on; null where another label or dot is, or what
 * `blocked` says else stands at that peak's height.
 */
export function placePeaks(
  peaks: readonly SlicePeak[],
  toPx: (ms: number) => number,
  widthPx: number,
  blocked: (p: SlicePeak) => Reach | null = () => null,
): PlacedPeak[] {
  const taken: Reach[] = peaks.map((p) => [toPx(p.tMs) - DOT / 2, toPx(p.tMs) + DOT / 2]);
  return peaks.map((p) => {
    const xPx = toPx(p.tMs);
    const text = labelPx(p.label);
    const other = blocked(p);
    const free = ([from, to]: Reach) =>
      from >= 0 && to <= widthPx && [...taken, ...(other ? [other] : [])].every(([a, b]) => to <= a || from >= b);
    const sides = { before: [xPx - DOT - text, xPx - DOT], after: [xPx + DOT, xPx + DOT + text] } as const;
    const side = (["before", "after"] as const).find((s) => free(sides[s])) ?? null;
    if (side) taken.push(sides[side]);
    return { ...p, xPx, side };
  });
}

export const SlicePeaks = memo(function SlicePeaks({
  peaks,
  series,
  scale,
  top,
  cutoffMs,
}: {
  /** Biggest first. */
  peaks: readonly SlicePeak[];
  series: SeriesModel;
  /** The track's scale, px. */
  scale: TimeScale;
  /** The series row's top, px. */
  top: number;
  /** The wipe's cutoff, whose label stands at the row's top. */
  cutoffMs: number | null;
}) {
  const plotTop = top + (H_SERIES - SERIES_PLOT) / 2;
  const yOf = (p: SlicePeak) =>
    plotTop + SERIES_PLOT * (1 - (series.taken[Math.floor(p.tMs / 1000)] ?? 0) / Math.max(1, series.top));
  const flag = cutoffMs === null ? null : cutoffFlag(cutoffMs, scale);
  const underFlag = (p: SlicePeak): Reach | null =>
    flag && yOf(p) < top + FLAG_H ? [flag.x, flag.x + flag.width] : null;
  return (
    <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0" data-testid="slice-peaks">
      {placePeaks(peaks, scale.toX, scale.widthPx, underFlag).map((p) => {
        return (
          <span key={p.tMs} data-peak={p.tMs} className="absolute" style={{ left: p.xPx, top: yOf(p) }}>
            <span className="absolute -top-[3px] -left-[3px] size-1.5 rounded-full bg-ink" />
            {p.side ? (
              <span
                className="absolute -top-2 rounded-sm bg-s1/80 px-1 font-mono text-[11px] leading-4 whitespace-nowrap text-ink"
                style={p.side === "after" ? { left: DOT } : { right: DOT }}
              >
                {p.label}
              </span>
            ) : null}
          </span>
        );
      })}
    </div>
  );
});
