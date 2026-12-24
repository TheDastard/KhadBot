// apps/web/src/components/deaths/health-graph.tsx
//
// The last 10 seconds before a death: the player's health, one point a reading, with the hits that mattered, the
// biggest heal and the cooldowns used marked by number and listed under the graph, each a time the replay can show.
// The dashed line is the served limit below which the player could see they were in danger. Under the list, folded,
// every event on them and every cast of theirs in the same seconds.

"use client";

import { ChevronRightIcon } from "lucide-react";
import { useRef, useState } from "react";

import { rowFlag, type EventRow } from "@/components/events/event-rows";
import { spellIdOf } from "@/components/pull/names";
import { SectionCard, TableBox, Th } from "@/components/pull/section-card";
import { AbilityName } from "@/components/shared/ability-name";
import { PlayerName } from "@/components/shared/player-name";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { TimeLink } from "@/components/shared/time-link";
import { markGroups } from "@/components/summary/logic";
import { useElementWidth } from "@/components/timeline/use-element-width";
import { requestLimit } from "@/lib/errors";
import { formatClock, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

import { BEFORE_DEATH_MS, type GraphMark } from "./logic";

const LEFT = 40;
const RIGHT = 12;
const MARKS = 20;
const PLOT = 150;
const AXIS = 20;
const HEIGHT = MARKS + PLOT + AXIS;

export interface Readings {
  t_ms: readonly number[];
  pct: readonly number[];
}

function Plot({ readings, marks, fromMs, toMs, lowPct, label }: {
  readings: Readings;
  marks: readonly GraphMark[];
  fromMs: number;
  toMs: number;
  lowPct: number;
  label: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const width = useElementWidth(box);
  const right = Math.max(LEFT + 1, width - RIGHT);
  const x = (ms: number) => LEFT + ((ms - fromMs) / Math.max(1, toMs - fromMs)) * (right - LEFT);
  const y = (pct: number) => MARKS + PLOT - (pct / 100) * PLOT;
  const bottom = MARKS + PLOT;
  const points = readings.t_ms.map((t, i) => ({ t, pct: readings.pct[i]! })).filter((p) => p.t <= toMs);
  const line = [...points, { t: toMs, pct: 0 }]
    .map((p, i) => `${i === 0 ? "M" : "L"}${x(p.t).toFixed(1)} ${y(p.pct).toFixed(1)}`)
    .join("");
  const numbered = marks.map((m, i) => ({ ...m, n: i + 1 }));
  const ticks = Array.from({ length: 6 }, (_, i) => toMs - (5 - i) * 2000).filter((t) => t >= fromMs);

  return (
    <div ref={box} role="img" aria-label={label} data-keep-clear="chart" className="min-w-0" style={{ height: HEIGHT }}>
      {width > 0 ? (
        <svg width={width} height={HEIGHT} aria-hidden className="block overflow-visible text-[11px]">
          {[0, 50, 100].map((pct) => (
            <g key={pct}>
              <line x1={LEFT} x2={right} y1={y(pct)} y2={y(pct)} className="stroke-line" />
              <text x={LEFT - 6} y={y(pct) + 4} textAnchor="end" className="fill-mut font-mono">
                {pct}%
              </text>
            </g>
          ))}
          <line data-low-line={lowPct} x1={LEFT} x2={right} y1={y(lowPct)} y2={y(lowPct)} className="stroke-mut" strokeDasharray="4 4" />
          {/* Wide enough apart that two labels, the last one set in from the edge, never run into each other. */}
          {markGroups(numbered, x, 44).map((g) => (
            <g key={g.label}>
              {g.marks.map((at, i) => (
                <line key={i} x1={at} x2={at} y1={MARKS - 4} y2={bottom} className="stroke-mut" strokeDasharray="2 3" opacity={0.6} />
              ))}
              <text x={Math.min(right, g.x)} y={11} textAnchor={g.x > right - 14 ? "end" : "middle"} className="fill-ink font-mono font-semibold">
                {g.label}
              </text>
            </g>
          ))}
          <path d={line} data-health-line={points.length} className="fill-none stroke-ink" strokeWidth={2} strokeLinejoin="round" />
          {numbered.map((m) =>
            m.kind === "death" ? (
              <path
                key={m.n}
                data-mark="death"
                d={`M${x(m.t_ms) - 5} ${y(0) - 5}l10 10m0 -10l-10 10`}
                className="fill-none stroke-bad"
                strokeWidth={2.5}
              />
            ) : m.kind === "press" ? (
              <rect key={m.n} data-mark="press" x={x(m.t_ms) - 4} y={bottom - 8} width={8} height={8} className="fill-info stroke-s1" />
            ) : m.pct === null ? null : (
              <circle
                key={m.n}
                data-mark={m.kind}
                cx={x(m.t_ms)}
                cy={y(m.pct)}
                r={4}
                className={cn("stroke-s1", m.kind === "heal" ? "fill-ok" : "fill-ink")}
                strokeWidth={2}
              />
            ),
          )}
          {ticks.map((t) => (
            <text key={t} x={x(t)} y={bottom + 15} textAnchor={x(t) > right - 14 ? "end" : "middle"} className="fill-mut font-mono">
              {formatClock(t)}
            </text>
          ))}
        </svg>
      ) : null}
    </div>
  );
}

function What({ mark: m, code }: { mark: GraphMark; code: string }) {
  const name = <AbilityName spellId={spellIdOf(m.abilityId)} name={m.name} />;
  switch (m.kind) {
    case "death":
      return <>Died to {m.name}</>;
    case "press":
      return (
        <>
          {name}
          {m.from ? (
            <>
              {" "}
              from <PlayerName name={m.from} code={code} />
            </>
          ) : (
            " pressed"
          )}
        </>
      );
    case "heal":
      return (
        <>
          Heal from {m.from ? <PlayerName name={m.from} code={code} /> : "an unknown source"} ({name}){" "}
          <span className="font-mono text-mut">{formatNumber(m.amount ?? 0)}</span>
        </>
      );
    default:
      return (
        <>
          {name} <span className="font-mono text-mut">{formatNumber(m.amount ?? 0)}</span>
        </>
      );
  }
}

function Marks({ marks, code }: { marks: readonly GraphMark[]; code: string }) {
  return (
    <ol className="m-0 flex list-none flex-col p-0 text-[13px]" aria-label="Marked on the graph" data-testid="graph-marks">
      {marks.map((m, i) => (
        <li
          key={`${m.ref}-${i}`}
          data-kind={m.kind}
          data-keep-clear="row"
          className="grid grid-cols-[18px_68px_minmax(0,1fr)] items-baseline gap-x-2 border-t border-line py-1 @[520px]:grid-cols-[18px_68px_minmax(0,1fr)_auto]"
        >
          <span className="font-mono text-mut">{i + 1}</span>
          <span>
            <TimeLink tMs={m.t_ms} evidenceRef={m.ref} />
          </span>
          <span className="min-w-0">
            <What mark={m} code={code} />
          </span>
          <span className="col-start-3 font-mono text-xs text-mut @[520px]:col-start-4">{m.pct === null || m.kind === "death" ? "" : `${Math.round(m.pct)}% after`}</span>
        </li>
      ))}
    </ol>
  );
}

function EveryEvent({ rows, code }: { rows: readonly EventRow[]; code: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-t border-line pt-2" data-testid="every-event">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="inline-flex cursor-pointer items-center gap-1 rounded-sm text-[13px] hover:text-info"
      >
        <ChevronRightIcon className={cn("size-3.5", open && "rotate-90")} aria-hidden />
        <span className="font-semibold">Every event ({formatNumber(rows.length)})</span>
        <span className="text-mut">before this death</span>
      </button>
      {open ? (
        <div className="mt-2 max-h-[420px] overflow-auto">
          <TableBox minWidth={620} label="Every event before this death">
            <thead>
              <tr>
                <Th>Time</Th>
                <Th>Type</Th>
                <Th>Ability</Th>
                <Th>Source</Th>
                <Th right>Amount</Th>
                <Th right>HP after</Th>
                <Th>Flag</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const flag = rowFlag(row);
                return (
                  <tr key={row.ref} data-ref={row.ref} className={cn("border-t border-line", row.type === "death" && "bg-acct")}>
                    <td className="px-2 py-1">
                      <TimeLink tMs={row.t_ms} evidenceRef={row.ref} />
                    </td>
                    <td className="px-2 py-1">{row.type}</td>
                    <td className="px-2 py-1">
                      {row.ability ? <AbilityName spellId={row.ability_id} name={row.ability} /> : null}
                    </td>
                    <td className="px-2 py-1">{row.source ? <PlayerName name={row.source} code={code} className="font-normal" /> : null}</td>
                    <td className="px-2 py-1 text-right">{row.amount == null ? "" : formatNumber(row.amount)}</td>
                    <td className="px-2 py-1 text-right">{row.hp_pct == null ? "" : `${row.hp_pct.toFixed(1)}%`}</td>
                    <td className={cn("px-2 py-1 text-xs", flag.tone === "bad" ? "font-semibold text-bad" : "text-mut")}>{flag.text}</td>
                  </tr>
                );
              })}
            </tbody>
          </TableBox>
        </div>
      ) : null}
    </div>
  );
}

export interface QueryState<T> {
  data: T | undefined;
  isPending: boolean;
  error: unknown;
  refetch: () => void;
}

function Failed({ what, error, onRetry }: { what: string; error: unknown; onRetry: () => void }) {
  return (
    <p role="alert" className="m-0 flex flex-wrap items-center gap-2 text-[13px] text-warn">
      {requestLimit(error)?.body ?? `${what} couldn't be read.`}
      <button type="button" onClick={onRetry} className="cursor-pointer rounded-sm border border-line bg-s2 px-2.5 py-1 text-xs text-ink hover:bg-s3">
        Try again
      </button>
    </p>
  );
}

export function HealthGraph({ code, player, health, events, marks, deathMs, lowPct }: {
  code: string;
  player: string;
  health: QueryState<Readings | null>;
  events: QueryState<EventRow[]>;
  marks: readonly GraphMark[];
  deathMs: number;
  lowPct: number;
}) {
  const fromMs = Math.max(0, deathMs - BEFORE_DEATH_MS);
  const readings = health.data && health.data.pct.length > 0 ? health.data : null;
  const lowest = readings ? Math.min(...readings.pct) : null;
  return (
    <SectionCard title="The last 10 seconds" note={`Health, a point for each reading. Dashed: ${lowPct}%`} testId="death-graph" className="@container">
      {health.isPending ? (
        <div role="status" aria-busy="true" aria-label="Loading the health readings">
          <SkeletonBlock height={HEIGHT} />
        </div>
      ) : health.error ? (
        <Failed what="The health readings" error={health.error} onRetry={health.refetch} />
      ) : readings ? (
        <Plot
          readings={readings}
          marks={marks}
          fromMs={fromMs}
          toMs={deathMs}
          lowPct={lowPct}
          label={`${player}'s health from ${formatClock(fromMs)} to their death at ${formatClock(deathMs)}: ${readings.pct.length} readings, the first ${Math.round(readings.pct[0]!)}%, the lowest before dying ${Math.round(lowest!)}%.`}
        />
      ) : (
        <p className="m-0 text-[13px] text-mut" data-testid="no-readings">
          The log has no health reading for them in these 10 seconds, so there is no line to draw.
        </p>
      )}
      {events.isPending ? (
        <div role="status" aria-busy="true" aria-label="Loading the events">
          <SkeletonBlock height={96} />
        </div>
      ) : events.error ? (
        <Failed what="The events before this death" error={events.error} onRetry={events.refetch} />
      ) : (
        <>
          <Marks marks={marks} code={code} />
          <EveryEvent rows={events.data ?? []} code={code} />
        </>
      )}
    </SectionCard>
  );
}
