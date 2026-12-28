// apps/web/src/components/summary/collapse-chart.tsx
//
// The collapse: the raid's average health as a line over the players still alive as steps, each on its own scale and
// one clock, from just before the first step of the story to the pull's end (on a kill, around its closest calls).
// The steps are marked by their numbers in the list beside it; the seconds the story quotes are labelled; what came
// after the wipe was decided is shaded. Both series are the health route's: the dead count as 0 in the average.
//
// Pointing at it, or the arrow keys once it has focus, reads a second out in the card's note.

"use client";

import { useRef, useState, type KeyboardEvent } from "react";

import { SectionCard } from "@/components/pull/section-card";
import { usePull } from "@/components/pull/pull-context";
import { useElementWidth } from "@/components/timeline/use-element-width";
import { formatClock } from "@/lib/format";

import { chartSpan, markGroups, quotedHealth, type Span } from "./logic";
import type { HealthData, StoryStep } from "./queries";

const LEFT = 40;
const RIGHT = 10;
/** The band the step numbers stand in, above the health plot. */
const MARKS = 20;
const HEALTH = 132;
const GAP = 30;
const ALIVE = 56;
const AXIS = 20;

/** Tick times: at most six, on whole 1, 2, 5, 10, 15, 30 or 60 s steps. */
export function chartTicks({ startMs, endMs }: Span): number[] {
  const span = endMs - startMs;
  const step = [1, 2, 5, 10, 15, 30, 60, 120, 300].map((s) => s * 1000).find((s) => span / s <= 6) ?? 600_000;
  const ticks: number[] = [];
  for (let t = Math.ceil(startMs / step) * step; t <= endMs; t += step) ticks.push(t);
  return ticks;
}

/** The health line's path: a second's reading stands at its middle; a second without one breaks the line. */
function healthPath(avg: HealthData["avg_pct"], from: number, to: number, x: (ms: number) => number, y: (pct: number) => number): string {
  let path = "";
  let drawing = false;
  for (let s = from; s <= to; s++) {
    const pct = avg[s];
    if (pct === null || pct === undefined) {
      drawing = false;
      continue;
    }
    path += `${drawing ? "L" : "M"}${x(s * 1000 + 500).toFixed(1)} ${y(pct).toFixed(1)}`;
    drawing = true;
  }
  return path;
}

export function CollapseChart({ health, steps }: { health: HealthData; steps: readonly StoryStep[] }) {
  const { overview } = usePull();
  const box = useRef<HTMLDivElement>(null);
  const width = useElementWidth(box);
  const [read, setRead] = useState<number | null>(null);
  const kill = overview.outcome === "kill";
  const span = chartSpan(steps, overview.duration_ms, kill);
  const from = Math.floor(span.startMs / 1000);
  const to = Math.min(health.avg_pct.length - 1, Math.max(from, Math.ceil(span.endMs / 1000) - 1));
  const alive = health.alive.slice(from, to + 1);
  // Nobody died in the span: a flat line would say nothing the page doesn't.
  const showAlive = alive.some((n) => n !== alive[0]);
  const known = health.avg_pct.some((v) => v !== null);

  const right = Math.max(LEFT + 1, width - RIGHT);
  const x = (ms: number) => LEFT + ((ms - span.startMs) / Math.max(1, span.endMs - span.startMs)) * (right - LEFT);
  const y = (pct: number) => MARKS + HEALTH - (pct / 100) * HEALTH;
  const aliveTop = MARKS + HEALTH + GAP;
  const yAlive = (n: number) => aliveTop + ALIVE - (n / Math.max(1, health.players)) * ALIVE;
  const bottom = showAlive ? aliveTop + ALIVE : MARKS + HEALTH;
  const height = bottom + AXIS;

  const decided = !kill && overview.cutoff_ms !== null && overview.cutoff_ms < span.endMs ? Math.max(span.startMs, overview.cutoff_ms) : null;
  // Its label stands to the right of the shade's edge if there's room, else to the left, clear of "Players alive".
  const decidedAfter = decided !== null && right - x(decided) > 118;
  const decidedLow = decided !== null && showAlive && !decidedAfter && x(decided) < LEFT + 200;
  const numbered = steps.map((s, i) => ({ n: i + 1, t_ms: s.t_ms }));
  const marks = markGroups(numbered, x);
  const quoted = quotedHealth(steps, health);
  const say = (s: number) => {
    const pct = health.avg_pct[s];
    return `${formatClock(s * 1000)}: ${pct === null || pct === undefined ? "health unknown" : `${Math.round(pct)}% average health`}, ${health.alive[s]} of ${health.players} alive`;
  };

  const lowest = health.avg_pct.slice(from, to + 1).reduce<number | null>((a, v, i) => (v !== null && (a === null || v < health.avg_pct[a]!) ? from + i : a), null);
  const label = `The raid's average health and players alive from ${formatClock(span.startMs)} to ${formatClock(span.endMs)}.${
    lowest === null ? "" : ` Health was lowest at ${formatClock(lowest * 1000)}, ${Math.round(health.avg_pct[lowest]!)}%.`
  } ${health.alive[to]} of ${health.players} were alive at the end.`;

  const onKeyDown = (event: KeyboardEvent) => {
    const at = read ?? from - 1;
    const next = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: from, End: to }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setRead(Math.min(to, Math.max(from, next)));
  };

  if (!known) {
    return (
      <SectionCard title={kill ? "Average raid health" : "The collapse"} testId="summary-chart">
        <p className="m-0 text-[13px] text-mut">This pull&apos;s log has no health values, so there is no line to draw.</p>
      </SectionCard>
    );
  }
  return (
    <SectionCard
      title={kill ? "Average raid health" : "The collapse"}
      note={<span data-testid="chart-readout">{read === null ? `${formatClock(span.startMs)} to ${formatClock(span.endMs)}` : say(read)}</span>}
      testId="summary-chart"
    >
      <div
        ref={box}
        role="slider"
        tabIndex={0}
        aria-label={label}
        aria-valuemin={from}
        aria-valuemax={to}
        aria-valuenow={read ?? from}
        aria-valuetext={say(read ?? from)}
        data-keep-clear="chart"
        className="min-w-0 focus-visible:outline-2 focus-visible:outline-info"
        style={{ height }}
        onKeyDown={onKeyDown}
        onBlur={() => setRead(null)}
        onPointerLeave={() => setRead(null)}
        onPointerMove={(event) => {
          const px = event.clientX - event.currentTarget.getBoundingClientRect().left;
          const ms = span.startMs + ((px - LEFT) / (right - LEFT)) * (span.endMs - span.startMs);
          setRead(Math.min(to, Math.max(from, Math.floor(ms / 1000))));
        }}
      >
        {width > 0 ? (
          <svg width={width} height={height} aria-hidden className="block overflow-visible text-[11px]">
            {decided !== null ? (
              <>
                <rect x={x(decided)} y={MARKS} width={right - x(decided)} height={bottom - MARKS} className="fill-s2" />
                <text
                  x={decidedAfter ? x(decided) + 6 : x(decided) - 6}
                  y={decidedLow ? bottom - 6 : aliveTop - 9}
                  textAnchor={decidedAfter ? "start" : "end"}
                  className="fill-mut stroke-s1"
                  strokeWidth={4}
                  paintOrder="stroke"
                >
                  Wipe decided {formatClock(overview.cutoff_ms!)}
                </text>
              </>
            ) : null}
            {[0, 50, 100].map((pct) => (
              <g key={pct}>
                <line x1={LEFT} x2={right} y1={y(pct)} y2={y(pct)} className="stroke-line" />
                <text x={LEFT - 6} y={y(pct) + 4} textAnchor="end" className="fill-mut font-mono">
                  {pct}%
                </text>
              </g>
            ))}
            {marks.map((m) => (
              <g key={m.label} data-chart-step={m.label}>
                {m.marks.map((at) => (
                  <line key={at} x1={at} x2={at} y1={MARKS - 3} y2={bottom} className="stroke-mut" strokeDasharray="2 3" />
                ))}
                <text x={Math.min(right, m.x)} y={12} textAnchor={m.x > right - 14 ? "end" : "middle"} className="fill-ink font-mono font-semibold">
                  {m.label}
                </text>
              </g>
            ))}
            <path d={healthPath(health.avg_pct, from, to, x, y)} className="fill-none stroke-ink" strokeWidth={2} strokeLinejoin="round" />
            {quoted.map(({ second, pct }, i) => {
              const at = x(second * 1000 + 500);
              // A fall is quoted as a pair: its start is labelled above the line, where it fell to below.
              const falls = quoted[i + 1] ? quoted[i + 1]!.pct < pct : false;
              const low = !falls && pct < 14;
              return (
                <g key={second}>
                  <circle cx={at} cy={y(pct)} r={4} className="fill-ink stroke-s1" strokeWidth={2} />
                  <text x={at - 7} y={low ? y(pct) - 7 : y(pct) + (falls ? -7 : 14)} textAnchor="end" className="fill-ink stroke-s1 font-mono" strokeWidth={3} paintOrder="stroke">
                    {Math.round(pct)}%
                  </text>
                </g>
              );
            })}
            {showAlive ? (
              <>
                <text x={LEFT} y={aliveTop - 9} className="fill-mut">
                  Players alive
                </text>
                {[0, health.players].map((n) => (
                  <g key={n}>
                    <line x1={LEFT} x2={right} y1={yAlive(n)} y2={yAlive(n)} className="stroke-line" />
                    <text x={LEFT - 6} y={yAlive(n) + 4} textAnchor="end" className="fill-mut font-mono">
                      {n}
                    </text>
                  </g>
                ))}
                <path
                  d={alive
                    .map((n, i) => {
                      const start = x((from + i) * 1000);
                      const end = Math.min(right, x((from + i + 1) * 1000));
                      return `${i === 0 ? "M" : "L"}${start.toFixed(1)} ${yAlive(n).toFixed(1)}H${end.toFixed(1)}`;
                    })
                    .join("")}
                  className="fill-none stroke-ink"
                  strokeWidth={2}
                />
              </>
            ) : null}
            {read !== null ? (
              <g>
                <line x1={x(read * 1000 + 500)} x2={x(read * 1000 + 500)} y1={MARKS} y2={bottom} className="stroke-info" />
                {typeof health.avg_pct[read] === "number" ? (
                  <circle cx={x(read * 1000 + 500)} cy={y(health.avg_pct[read]!)} r={4} className="fill-info" />
                ) : null}
              </g>
            ) : null}
            {chartTicks(span).map((t) => (
              <text key={t} x={x(t)} y={bottom + 15} textAnchor={x(t) > right - 14 ? "end" : "middle"} className="fill-mut font-mono">
                {formatClock(t)}
              </text>
            ))}
          </svg>
        ) : null}
      </div>
    </SectionCard>
  );
}
