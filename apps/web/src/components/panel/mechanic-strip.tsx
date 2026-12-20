// apps/web/src/components/panel/mechanic-strip.tsx
//
// The mechanic panel's strip of the pull: the phases behind, one tick per cluster (failed ones red, the rest muted)
// and one diamond per failure outside clusters, the focused one outlined. Pressing a tick focuses its row in the
// panel's tables (`?c=` or `?f=`), as a timeline marker does. Every tick names its cluster or failure in words, so
// colour and shape never carry the meaning alone.

import { formatClockTenths } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface StripCluster {
  cluster: number;
  t_ms: number;
  end_ms: number;
  failures: number;
}

export interface StripFailure {
  failure: number;
  t_ms: number;
  player?: string | null;
  target?: string | null;
}

export interface StripPhase {
  id: string;
  start_ms: number;
  end_ms: number;
  /** The phase's short label ("P1"), or null to draw the band without one. */
  label: string | null;
}

export type StripFocus = { c: number } | { f: number } | null;

const pct = (ms: number, durationMs: number) => `${Math.min(100, Math.max(0, (ms / durationMs) * 100))}%`;

function failureText(f: StripFailure): string {
  if (f.player) return `charged to ${f.player}`;
  if (f.target) return `on ${f.target}`;
  return "charged to no one";
}

export function MechanicStrip({
  durationMs,
  phases,
  clusters,
  failures,
  focus,
  onCluster,
  onFailure,
}: {
  durationMs: number;
  phases: readonly StripPhase[];
  clusters: readonly StripCluster[];
  failures: readonly StripFailure[];
  focus: StripFocus;
  onCluster: (n: number) => void;
  onFailure: (n: number) => void;
}) {
  if (durationMs <= 0 || (!clusters.length && !failures.length)) return null;
  const isC = (n: number) => !!focus && "c" in focus && focus.c === n;
  const isF = (n: number) => !!focus && "f" in focus && focus.f === n;
  const tick = "pointer-events-auto absolute top-1/2 -translate-x-1/2 -translate-y-1/2 cursor-pointer";
  const ring = "outline-2 outline-offset-2 outline-acc";
  const keys = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-info";
  return (
    <div className="flex flex-col gap-1" data-testid="mechanic-strip">
      <div
        role="group"
        aria-label="Where on the pull"
        className="relative h-7 overflow-visible rounded-sm border border-line bg-s1"
      >
        {phases.map((p, i) => (
          <span
            key={`${p.id}-${p.start_ms}`}
            aria-hidden
            data-strip-phase={p.id}
            className={cn("absolute inset-y-0 overflow-hidden", i % 2 ? "bg-s2" : "bg-s1")}
            style={{ left: pct(p.start_ms, durationMs), width: pct(p.end_ms - p.start_ms, durationMs) }}
          >
            {p.label ? <span className="absolute top-0 left-1 text-[10px] leading-3 text-mut">{p.label}</span> : null}
          </span>
        ))}
        {clusters.map((c) => {
          const failed = c.failures > 0;
          const on = isC(c.cluster);
          return (
            <button
              key={`c${c.cluster}`}
              type="button"
              data-strip-cluster={c.cluster}
              aria-pressed={on}
              aria-label={`Cluster ${c.cluster}, ${formatClockTenths(c.t_ms)}, ${
                failed ? `${c.failures} ${c.failures === 1 ? "failure" : "failures"}` : "no failures"
              }`}
              onClick={() => onCluster(c.cluster)}
              className={cn(tick, keys, "h-4 w-1.5 rounded-[1px]", failed ? "bg-bad" : "bg-mut/60", on && ring)}
              style={{ left: pct(c.t_ms, durationMs) }}
            />
          );
        })}
        {failures.map((f) => {
          const on = isF(f.failure);
          return (
            <button
              key={`f${f.failure}`}
              type="button"
              data-strip-failure={f.failure}
              aria-pressed={on}
              aria-label={`Failure ${f.failure} outside clusters, ${formatClockTenths(f.t_ms)}, ${failureText(f)}`}
              onClick={() => onFailure(f.failure)}
              className={cn(tick, keys, "size-2.5 rotate-45 bg-bad", on && ring)}
              style={{ left: pct(f.t_ms, durationMs) }}
            />
          );
        })}
      </div>
      <span className="flex justify-between font-mono text-[10px] text-mut" aria-hidden>
        <span>0:00</span>
        <span>{formatClockTenths(durationMs)}</span>
      </span>
    </div>
  );
}
