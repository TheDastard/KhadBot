// apps/web/src/components/mechanics/floor-map.tsx
//
// Where the mechanic's failed hits landed on this pull: a mark per hit, numbered by the time it came up, on the boss's
// arena background or a plain grid. It always says how many of them the log has a place for.

"use client";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { artRect, floorSources, gridStepYd, makeView, phaseIdAt, samplesBounds, usableSource } from "@/components/replay/floor";
import { useArenaList } from "@/components/replay/queries";
import { formatClockTenths } from "@/lib/format";
import { usePullTimeline } from "@/lib/queries";

import { plural } from "./logic";
import { floorHits, type FloorHits } from "./page-logic";
import type { PullMechanic } from "./queries";

const W = 600;
const H = 400;

function Floor({ hits: { placed, uimapId }, phaseId }: { hits: FloorHits; phaseId: string | null }) {
  const { group } = usePull();
  const arenas = useArenaList();
  const floor = uimapId!;
  const track = { x: placed.map((h) => h.x), y: placed.map((h) => h.y), uimap_id: placed.map(() => floor) };
  const view = makeView(samplesBounds([track], floor)!, W, H);
  const source = usableSource(floorSources(arenas, floor, { encounterId: group?.encounter_id, phaseId }), () => false);
  const art = source.kind === "arena" ? artRect(source.bounds, view) : null;
  const step = gridStepYd(view.pxPerYd);
  const [maxX, maxY] = view.toWorld(0, 0);
  const [minX, minY] = view.toWorld(W, H);
  const lines = (lo: number, hi: number) => {
    const from = Math.ceil(lo / step);
    return Array.from({ length: Math.max(0, Math.floor(hi / step) - from + 1) }, (_, i) => (from + i) * step);
  };
  return (
    <div
      role="img"
      aria-label={`Where ${plural(placed.length, "failed hit")} landed`}
      data-keep-clear="chart"
      data-testid="floor-map"
      className="relative aspect-[3/2] w-full overflow-hidden rounded-sm border border-line bg-s2"
    >
      <svg viewBox={`0 0 ${W} ${H}`} aria-hidden className="absolute inset-0 size-full">
        {art ? <image href={source.kind === "arena" ? source.url : undefined} x={art.x} y={art.y} width={art.w} height={art.h} preserveAspectRatio="none" /> : null}
        {art
          ? null
          : [
              ...lines(minY, maxY).map((y) => ({ key: `y${y}`, x1: view.toScreen(0, y)[0], x2: view.toScreen(0, y)[0], y1: 0, y2: H })),
              ...lines(minX, maxX).map((x) => ({ key: `x${x}`, x1: 0, x2: W, y1: view.toScreen(x, 0)[1], y2: view.toScreen(x, 0)[1] })),
            ].map(({ key, ...line }) => <line key={key} {...line} className="stroke-line" />)}
      </svg>
      {placed.map((h) => {
        const [x, y] = view.toScreen(h.x, h.y);
        return (
          <span
            key={h.key}
            title={`${h.player ?? "Charged to no one"}, ${formatClockTenths(h.tMs)}`}
            className="absolute grid size-5 -translate-1/2 place-items-center rounded-full border border-s1 bg-bad font-mono text-[11px] leading-none font-bold text-s1"
            style={{ left: `${(100 * x) / W}%`, top: `${(100 * y) / H}%` }}
          >
            {h.n ?? ""}
          </span>
        );
      })}
      {art ? null : (
        <span aria-hidden className="absolute right-2 bottom-1.5 text-[11px] text-mut">
          Squares are {step} yd
        </span>
      )}
    </div>
  );
}

/** Nothing on a mechanic with no failed hit: a cast or a debuff has no spot on the floor. */
export function FloorSection({ mechanic }: { mechanic: PullMechanic }) {
  const { code, fight, full } = usePull();
  const timeline = usePullTimeline(code, fight).data;
  if (!timeline) return null;
  const hits = floorHits(mechanic, timeline.mechanics, full ? null : timeline.cutoff_ms);
  if (hits.total === 0) return null;
  const { placed, total } = hits;
  return (
    <SectionCard title="Where they were hit" note={`${placed.length} of ${total} placed`} testId="mechanic-floor">
      {placed.length > 0 ? (
        <>
          <Floor hits={hits} phaseId={phaseIdAt(timeline.phases, placed[0]!.tMs)} />
          <p className="m-0 text-xs text-mut">
            The number is which time it came up.
            {placed.length < total ? ` The log has no position on this floor for the other ${total - placed.length}.` : ""}
          </p>
        </>
      ) : (
        <p className="m-0 text-[13px] text-mut">This pull&apos;s log has no positions for these hits.</p>
      )}
    </SectionCard>
  );
}
