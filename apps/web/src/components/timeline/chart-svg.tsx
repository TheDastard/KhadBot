// apps/web/src/components/timeline/chart-svg.tsx
//
// The chart's SVG layer (visx Group), over the row backgrounds and under the markers: the phase bands, the shading of
// each drawn span across every drawn row (raid buffs, damage windows, burn windows, each only while its channel is
// drawn, each over its exact span), tick lines and labels, the cutoff line and its label, the zoomed window. It takes no
// pointer events: the brush that picks a window is the track's (track-gestures.ts). The cutoff's label stands at the top
// of the first row, or on the axis where that row is the tanks', whose bands have names there.
//
// Two parts, so the axis rides the rows' motion (motion.ts) instead of jumping: the body (phases, shading, tick lines,
// cutoff, zoomed window) drawn down to the deepest the rows have reached, in a box that clips it at the axis and whose
// height transitions; and the tick labels, an SVG of their own placed at the axis by a translateY that transitions.
// Nothing here transitions sideways: x follows the zoom at once.

"use client";

import { Group } from "@visx/group";
import { memo, useMemo, useState } from "react";

import type { TimeWindow } from "@/lib/focus";
import { formatClockTenths } from "@/lib/format";
import { cn } from "@/lib/utils";

import { H_PHASE, H_TICKS, type ChartLayout } from "./channel-layout";
import type { BurnMark, CooldownMark, WindowMark } from "./markers";
import { AXIS_MOTION, HEIGHT_MOTION } from "./motion";
import { formatTick, tickTimes, type TimeScale } from "./scale";

/** A tick label's drawn width per character, px. */
const TICK_CHAR_PX = 6.7;

export type Phase = { id: string; name: string | null; start_ms: number; end_ms: number };

export const ChartSvg = memo(function ChartSvg({
  width,
  layout,
  scale,
  tickStep,
  durationMs,
  cutoffMs,
  phases,
  bands,
  windows,
  burns,
  zoom,
}: {
  width: number;
  layout: ChartLayout;
  scale: TimeScale;
  /** Time between ticks, ms: a round step for the time the track's box shows. */
  tickStep: number;
  durationMs: number;
  cutoffMs: number | null;
  phases: readonly Phase[];
  /** Raid buffs (Bloodlust and its kin), shaded across every row; empty while their channel isn't drawn. */
  bands: readonly CooldownMark[];
  /** Damage windows, each shaded over its span; empty while their channel isn't drawn. */
  windows: readonly WindowMark[];
  /** Burn windows, each shaded over its span; empty while their channel isn't drawn. */
  burns: readonly BurnMark[];
  zoom: TimeWindow | null;
}) {
  const ticks = useMemo(() => tickTimes(durationMs, tickStep), [durationMs, tickStep]);
  const bottom = layout.ticks;
  const flag = cutoffMs === null ? null : cutoffFlag(cutoffMs, scale);
  const flagOnAxis = layout.rows[0]?.kind === "tanks";
  // Full-height lines and shading reach the deepest the rows have been; the box around them clips at `bottom` and
  // follows it with the rows' motion, so a shrinking chart never shows them ending short.
  const [reach, setReach] = useState(bottom);
  if (bottom > reach) setReach(bottom);

  return (
    <>
      <div
        aria-hidden
        data-chart-body=""
        className={cn("pointer-events-none absolute inset-x-0 top-0 overflow-hidden", HEIGHT_MOTION)}
        style={{ height: bottom }}
      >
        <svg width={width} height={reach} className="block" aria-hidden="true" focusable="false">
          <ChartBody
            {...{ width, scale, ticks, durationMs, cutoffMs, phases, bands, windows, burns, zoom, reach }}
            flag={flagOnAxis ? null : flag}
          />
        </svg>
      </div>
      <div
        aria-hidden
        data-chart-axis=""
        // Clipped to the track, like the body: the labels never widen the scroll box.
        className={cn("pointer-events-none absolute inset-x-0 top-0 overflow-hidden", AXIS_MOTION)}
        style={{ height: H_TICKS, transform: `translateY(${bottom}px)` }}
      >
        <svg width={width} height={H_TICKS} className="block" aria-hidden="true" focusable="false">
          {ticks.map((t) => {
            const { x, from, to, anchor } = tickLabel(t, scale);
            // The flag names a time of its own, so a tick's label under it goes.
            if (flagOnAxis && flag && to > flag.x && from < flag.x + flag.width) return null;
            return (
              <text
                key={t}
                x={x}
                y={13}
                textAnchor={anchor}
                className="fill-mut"
                style={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
              >
                {formatTick(t)}
              </text>
            );
          })}
          {flagOnAxis && flag ? <Flag {...flag} y={0} /> : null}
        </svg>
      </div>
    </>
  );
});

/** A tick's label, centred on its tick except where the track's start or end would cut it. */
function tickLabel(t: number, scale: TimeScale): { x: number; from: number; to: number; anchor: "start" | "middle" | "end" } {
  const w = formatTick(t).length * TICK_CHAR_PX;
  const x = scale.toX(t);
  if (t === 0) return { x, from: x, to: x + w, anchor: "start" };
  if (x + w / 2 > scale.widthPx) return { x: scale.widthPx, from: scale.widthPx - w, to: scale.widthPx, anchor: "end" };
  return { x, from: x - w / 2, to: x + w / 2, anchor: "middle" };
}

function Flag({ text, x, width, y }: { text: string; x: number; width: number; y: number }) {
  return (
    <g data-cutoff-flag="">
      <rect x={x} y={y} width={width} height={17} rx={2} className="fill-acc" />
      <text x={x + 6} y={y + 12} className="fill-s1" style={{ fontSize: 11, fontWeight: 600 }}>
        {text}
      </text>
    </g>
  );
}

/** The cutoff's label and where it stands: before its line, or after it where the pull has only begun. */
export function cutoffFlag(cutoffMs: number, scale: TimeScale): { text: string; x: number; width: number } {
  const text = `Cutoff ${formatClockTenths(cutoffMs)}`;
  const width = text.length * 6.6 + 12;
  const at = scale.toX(cutoffMs);
  return { text, width, x: at - width - 3 >= 0 ? at - width - 3 : at + 3 };
}

/** Everything above the axis: phases, shading, tick lines, the zoomed window and the cutoff, drawn down to `reach`. */
function ChartBody({
  width,
  scale,
  ticks,
  durationMs,
  cutoffMs,
  phases,
  bands,
  windows,
  burns,
  zoom,
  reach,
  flag,
}: {
  width: number;
  scale: TimeScale;
  ticks: readonly number[];
  durationMs: number;
  cutoffMs: number | null;
  phases: readonly Phase[];
  bands: readonly CooldownMark[];
  windows: readonly WindowMark[];
  burns: readonly BurnMark[];
  zoom: TimeWindow | null;
  reach: number;
  /** The cutoff's label, where it stands over the rows. */
  flag: ReturnType<typeof cutoffFlag> | null;
}) {
  const top = H_PHASE;
  const cutoffX = cutoffMs === null ? 0 : scale.toX(cutoffMs);
  /** A span's x and width, at least 1 px so a one-hit window still shows. */
  const span = (startMs: number, endMs: number) => {
    const x = scale.toX(startMs);
    return { x, w: Math.max(1, scale.toX(Math.min(endMs, durationMs)) - x) };
  };
  return (
      <Group>
        <rect x={0} y={0} width={width} height={H_PHASE} className="fill-s2 stroke-line" />
        {phases.map((p, i) => {
          const x = scale.toX(p.start_ms);
          const w = Math.max(0, scale.toX(p.end_ms) - x);
          return (
            <g key={`${p.id}-${i}`}>
              <rect x={x} y={0} width={w} height={H_PHASE} className={cn(i % 2 ? "fill-s3" : "fill-s2", "stroke-line")} />
              <svg x={x} y={0} width={w} height={H_PHASE}>
                <text x={8} y={19} className="fill-ink" style={{ fontSize: 12, fontWeight: 500 }}>
                  {p.name ?? p.id}
                </text>
              </svg>
            </g>
          );
        })}
        {bands.map((b) => {
          const { x, w } = span(b.tMs, b.endMs);
          return (
            <g key={b.id} data-band={b.spellId}>
              <rect x={x} y={top} width={w} height={reach - top} className="fill-acc" fillOpacity={0.08} />
              {[x, x + w].map((lx) => (
                <line
                  key={lx}
                  x1={lx}
                  x2={lx}
                  y1={top}
                  y2={reach}
                  className="stroke-acc"
                  strokeOpacity={0.45}
                  strokeDasharray="3 3"
                />
              ))}
            </g>
          );
        })}
        {windows.map((m) => {
          const { x, w } = span(m.tMs, m.endMs);
          return (
            <rect
              key={m.id}
              data-window-band={m.id}
              x={x}
              y={top}
              width={w}
              height={reach - top}
              className="fill-bad"
              fillOpacity={0.07}
            />
          );
        })}
        {burns.map((m) => {
          const { x, w } = span(m.tMs, m.endMs);
          return (
            <rect
              key={m.id}
              data-burn-band={m.id}
              x={x}
              y={top}
              width={w}
              height={reach - top}
              className="fill-warn"
              fillOpacity={0.07}
            />
          );
        })}
        {ticks.map((t) => (
          <line key={t} x1={scale.toX(t)} x2={scale.toX(t)} y1={H_PHASE} y2={reach} className="stroke-line" opacity={0.45} />
        ))}
        {zoom && (
          <rect
            data-testid="zoom-window"
            x={scale.toX(zoom.startMs)}
            y={H_PHASE}
            width={Math.max(2, scale.toX(zoom.endMs) - scale.toX(zoom.startMs))}
            height={reach - H_PHASE}
            className="fill-acct stroke-acc"
            fillOpacity={0.6}
          />
        )}
        {cutoffMs !== null && (
          <g>
            <line x1={cutoffX} x2={cutoffX} y1={0} y2={reach} className="stroke-acc" strokeWidth={2} strokeDasharray="5 3" />
            {flag ? <Flag {...flag} y={34} /> : null}
          </g>
        )}
      </Group>
  );
}
