// apps/web/src/components/timeline/chart-svg.tsx
//
// The chart's SVG layer (visx Group, scaleLinear, Brush), over the row backgrounds and under the markers: the phase
// bands, the shading of each drawn span across every drawn row (raid buffs, damage windows, burn windows, each only
// while its channel is drawn, each over its exact span), tick lines and labels, the cutoff line and its label, the
// zoomed window, and the brush that picks a window (30 s at most).

"use client";

import { Brush } from "@visx/brush";
import { Group } from "@visx/group";
import { scaleLinear } from "@visx/scale";
import { memo, useMemo } from "react";

import type { TimeWindow } from "@/lib/focus";
import { formatClockTenths } from "@/lib/format";
import { cn } from "@/lib/utils";

import { H_PHASE, type ChartLayout } from "./channel-layout";
import type { BurnMark, CooldownMark, WindowMark } from "./markers";
import { clampWindow, formatTick, tickTimes, type TimeScale } from "./scale";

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
  onZoom,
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
  onZoom: (window: TimeWindow | null) => void;
}) {
  const xScale = useMemo(() => scaleLinear<number>({ domain: [0, durationMs], range: [0, width] }), [durationMs, width]);
  const yScale = useMemo(() => scaleLinear<number>({ domain: [0, layout.ticks], range: [0, layout.ticks] }), [layout.ticks]);
  const ticks = useMemo(() => tickTimes(durationMs, tickStep), [durationMs, tickStep]);
  const top = H_PHASE;
  const bottom = layout.ticks;
  const cutoffLabel = cutoffMs === null ? "" : `Cutoff ${formatClockTenths(cutoffMs)}`;
  const cutoffX = cutoffMs === null ? 0 : scale.toX(cutoffMs);
  const labelW = cutoffLabel.length * 6.6 + 12;
  const labelX = cutoffX - labelW - 3 >= 0 ? cutoffX - labelW - 3 : cutoffX + 3;
  /** A span's x and width, at least 1 px so a one-hit window still shows. */
  const span = (startMs: number, endMs: number) => {
    const x = scale.toX(startMs);
    return { x, w: Math.max(1, scale.toX(Math.min(endMs, durationMs)) - x) };
  };

  return (
    <svg width={width} height={layout.total} className="absolute inset-0 block" aria-hidden="true" focusable="false">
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
              <rect x={x} y={top} width={w} height={bottom - top} className="fill-acc" fillOpacity={0.08} />
              {[x, x + w].map((lx) => (
                <line
                  key={lx}
                  x1={lx}
                  x2={lx}
                  y1={top}
                  y2={bottom}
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
              height={bottom - top}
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
              height={bottom - top}
              className="fill-warn"
              fillOpacity={0.07}
            />
          );
        })}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={scale.toX(t)} x2={scale.toX(t)} y1={H_PHASE} y2={bottom} className="stroke-line" opacity={0.45} />
            <text
              x={scale.toX(t)}
              y={bottom + 13}
              textAnchor={t === 0 ? "start" : "middle"}
              className="fill-mut"
              style={{ fontSize: 11, fontFamily: "var(--font-mono)" }}
            >
              {formatTick(t)}
            </text>
          </g>
        ))}
        {zoom && (
          <rect
            data-testid="zoom-window"
            x={scale.toX(zoom.startMs)}
            y={H_PHASE}
            width={Math.max(2, scale.toX(zoom.endMs) - scale.toX(zoom.startMs))}
            height={bottom - H_PHASE}
            className="fill-acct stroke-acc"
            fillOpacity={0.6}
          />
        )}
        {cutoffMs !== null && (
          <g>
            <line x1={cutoffX} x2={cutoffX} y1={0} y2={bottom} className="stroke-acc" strokeWidth={2} strokeDasharray="5 3" />
            <rect x={labelX} y={34} width={labelW} height={17} rx={2} className="fill-acc" />
            <text x={labelX + 6} y={46} className="fill-s1" style={{ fontSize: 11, fontWeight: 600 }}>
              {cutoffLabel}
            </text>
          </g>
        )}
        <Brush
          xScale={xScale}
          yScale={yScale}
          width={width}
          height={bottom}
          margin={{ top: 0, left: 0, right: 0, bottom: 0 }}
          handleSize={8}
          brushDirection="horizontal"
          resizeTriggerAreas={[]}
          disableDraggingSelection
          resetOnEnd
          selectedBoxStyle={{ fill: "var(--acct)", fillOpacity: 0.5, stroke: "var(--acc)", strokeWidth: 1 }}
          onBrushEnd={(bounds) => {
            if (!bounds) return;
            const next = clampWindow(bounds.x0, bounds.x1, durationMs);
            if (next) onZoom(next);
          }}
        />
      </Group>
    </svg>
  );
});
