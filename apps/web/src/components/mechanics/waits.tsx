// apps/web/src/components/mechanics/waits.tsx
//
// How long each of a mechanic's debuffs stayed on, for a rule that limits it: a bar each from applied to removed, the
// limit as a line across them, and who dispelled it. The carrier isn't who was late, so the bars say "on", not "by".

"use client";

import { PlayerLink } from "@/components/pull/player-link";
import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { TimeLink } from "@/components/shared/time-link";
import { formatSeconds } from "@/lib/format";
import { usePullTimeline } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { waitsOf } from "./page-logic";
import { usePlayersById, type PullMechanic } from "./queries";

export function WaitsSection({ mechanic }: { mechanic: PullMechanic }) {
  const { code, fight, full, names } = usePull();
  const player = usePlayersById(code);
  const dispels = usePullTimeline(code, fight).data?.dispels ?? [];
  const limit = mechanic.limit?.ms ?? null;
  if (mechanic.rule !== "debuff_duration_gt" || limit === null) return null;
  const { abilityIds } = names.mechanicFacts(mechanic.mechanic_id);
  const waits = waitsOf(mechanic, dispels, abilityIds, (id) => player(id).name).filter((w) => full || !w.afterWipe);
  if (waits.length === 0) return null;
  const longest = Math.max(limit, ...waits.map((w) => w.ms)) * 1.05;
  const at = (ms: number) => `${(100 * ms) / longest}%`;
  return (
    <SectionCard title="How long each one stayed on" note={`${formatSeconds(limit)} allowed`} testId="mechanic-waits">
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0 text-[13px]" data-keep-clear="chart">
        {waits.map((w) => {
          const { name } = player(w.actorId);
          return (
            <li key={w.key} className="grid grid-cols-1 items-center gap-x-3 gap-y-1 @[620px]:grid-cols-[190px_minmax(0,1fr)_230px]">
              <span className="flex min-w-0 items-center gap-2">
                <TimeLink tMs={w.tMs} evidenceRef={w.ref} className="min-h-6" />
                <PlayerLink name={name} className="inline-flex min-h-6 min-w-0 items-center" nameClass="truncate" />
              </span>
              <span aria-hidden className="relative h-3.5 rounded-xs bg-s3">
                <span className={cn("absolute inset-y-0 left-0 rounded-xs", w.late ? "bg-bad" : "bg-ok")} style={{ width: at(w.ms) }} />
                <span className="absolute -inset-y-0.5 w-0.5 bg-ink" style={{ left: at(limit) }} />
              </span>
              <span>
                <b className="font-semibold">{formatSeconds(w.ms)}</b>
                {w.late ? ", too long" : ""}
                <span className="text-mut">{w.dispeller ? `, dispelled by ${w.dispeller}` : ", no dispel in the log"}</span>
              </span>
            </li>
          );
        })}
      </ul>
    </SectionCard>
  );
}
