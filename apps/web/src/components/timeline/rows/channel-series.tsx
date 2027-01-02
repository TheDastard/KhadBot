// apps/web/src/components/timeline/rows/channel-series.tsx
//
// The damage taken vs healing channel: one row with a plot of raid damage taken per second (bad tone) and healing per
// second (ok tone), each a 5 s rolling mean on one shared y scale, and a translucent bad fill wherever damage taken is
// above healing (series.ts works the numbers out). The SVG's viewBox is the pull's length in seconds wide with
// `preserveAspectRatio="none"`, so it stretches with the track as it zooms, and its strokes don't scale
// (`vector-effect: non-scaling-stroke`), so the lines stay crisp. A small label in the corner gives the scale's top.
//
// Screen readers skip the lines: the row is one image whose name is the summary (peak damage taken and when, seconds
// above healing; `seriesSummary`). The row label (`SeriesLabel`) reads out both means at one second: `readoutMs`, the
// time under the chart's crosshair, or with none the second damage taken peaks. `CrosshairSeriesLabel` feeds it from the
// chart's crosshair store, re-rendering only when the crosshair crosses into another second.

"use client";

import { memo, useMemo } from "react";

import { formatClock, formatCompact } from "@/lib/format";
import { cn } from "@/lib/utils";

import { CHANNEL_BY_ID } from "../channels";
import { useCrosshairSecond, type CrosshairStore } from "../crosshair-store";
import { H_SERIES, SERIES_PLOT } from "./channel-layout";
import type { TimelineModel } from "../markers";
import type { TimeScale } from "../scale";
import {
  deficitPolygons,
  linePoints,
  rateText,
  readoutAt,
  seriesSummary,
  svgPoints,
  type SeriesModel,
  type SeriesPoint,
} from "../series";

const PLOT_TOP = (H_SERIES - SERIES_PLOT) / 2;

/** The plot's points, x clipped to the pull's end (the last second can be partial). */
function clip(points: readonly SeriesPoint[], durS: number): SeriesPoint[] {
  return points.map(([x, v]) => [Math.min(x, durS), v]);
}

/** The damage taken vs healing plot, filling its row. */
export const SeriesMarkers = memo(function SeriesMarkers({ model, scale }: { model: TimelineModel; scale: TimeScale }) {
  const s = model.series;
  const durS = Math.max(scale.durationMs / 1000, 1e-3);
  const drawn = useMemo(
    () => ({
      taken: svgPoints(clip(linePoints(s.taken), durS), s.top, SERIES_PLOT),
      healing: svgPoints(clip(linePoints(s.healing), durS), s.top, SERIES_PLOT),
      deficit: deficitPolygons(s.taken, s.healing).map((p) => svgPoints(clip(p, durS), s.top, SERIES_PLOT)),
    }),
    [s, durS],
  );
  return (
    <div
      role="img"
      aria-label={seriesSummary(s)}
      data-testid="series-plot"
      data-deficit-s={s.deficitS}
      className="absolute inset-0"
    >
      <svg
        aria-hidden
        viewBox={`0 0 ${durS} ${SERIES_PLOT}`}
        preserveAspectRatio="none"
        className="absolute inset-x-0 w-full overflow-visible"
        style={{ top: PLOT_TOP, height: SERIES_PLOT }}
      >
        {drawn.deficit.map((points, i) => (
          <polygon key={i} data-deficit="" points={points} className="fill-bad/30" />
        ))}
        <polyline
          data-line="healing"
          points={drawn.healing}
          fill="none"
          strokeWidth={1.5}
          vectorEffect="non-scaling-stroke"
          className="stroke-ok"
        />
        <polyline
          data-line="taken"
          points={drawn.taken}
          fill="none"
          strokeWidth={1.5}
          vectorEffect="non-scaling-stroke"
          className="stroke-bad"
        />
      </svg>
      <span aria-hidden data-series-top="" className="absolute top-0.5 left-1 font-mono text-[10px] text-mut">
        {rateText(s.top)}
      </span>
    </div>
  );
});

/** The readout at a time, or at the peak with none: which second, both means, and which is higher. */
export function seriesReadout(s: SeriesModel, readoutMs: number | null | undefined) {
  const atMs = readoutMs ?? (s.peakS >= 0 ? s.peakS * 1000 : null);
  if (atMs === null) return null;
  const at = readoutAt(s, atMs);
  if (!at) return null;
  return { ...at, peak: readoutMs == null, deficit: at.taken > at.healing };
}

/**
 * The channel's label: its name, and the readout of both 5 s means at `readoutMs` (▼ taken, ▲ healed, in the tone of
 * whichever is higher), or at the second damage taken peaks while `readoutMs` is null or not given.
 */
export function SeriesLabel({ model, readoutMs }: { model: TimelineModel; readoutMs?: number | null }) {
  const r = seriesReadout(model.series, readoutMs);
  return (
    <span className="flex h-full min-w-0 flex-col justify-center text-xs">
      <span className="truncate text-mut">{CHANNEL_BY_ID["taken-vs-healing"].name}</span>
      {r ? (
        <span
          data-readout={r.second}
          className={cn("truncate font-mono text-[11px]", r.deficit ? "text-bad" : "text-ok")}
        >
          <span className="sr-only">
            {`${r.peak ? "Peak, " : ""}${formatClock(r.second * 1000)}: ${rateText(r.taken)} taken, ${rateText(r.healing)} healed`}
          </span>
          <span aria-hidden>
            {r.peak ? <span className="font-sans text-mut">Peak </span> : null}▼{formatCompact(r.taken)} ▲
            {formatCompact(r.healing)}
          </span>
        </span>
      ) : null}
    </span>
  );
}

/** The label, its readout following the chart's crosshair (at the peak while it is hidden); re-renders once a second. */
export function CrosshairSeriesLabel({ model, crosshair }: { model: TimelineModel; crosshair: CrosshairStore }) {
  const second = useCrosshairSecond(crosshair);
  return <SeriesLabel model={model} readoutMs={second === null ? null : second * 1000} />;
}
