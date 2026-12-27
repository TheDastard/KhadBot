// apps/web/src/components/mechanics/who-card.tsx
//
// Who failed a mechanic over the night, before each pull was decided: how often, of how many chances where the log can
// say, and the damage those failures did to them. A rule that charges no one says why instead of naming anybody.

"use client";

import { useState } from "react";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { FOCUS_BAR, FocusNote } from "@/components/pull/focus-mark";
import { PlayerName } from "@/components/shared/player-name";
import { useFocusFollow } from "@/lib/focus";
import { formatCompact } from "@/lib/format";
import { cn } from "@/lib/utils";

import type { BossMechanic } from "./grid-logic";
import { plural } from "./logic";
import { nightPlayers } from "./page-logic";
import { usePlayersById, type PullMechanic } from "./queries";

const SHOWN = 8;

export function WhoCard({ mechanic, night, ready }: { mechanic: PullMechanic; night: BossMechanic; ready: boolean }) {
  const { code } = usePull();
  const player = usePlayersById(code);
  const follow = useFocusFollow();
  const [all, setAll] = useState(false);
  const title = mechanic.rule === "debuff_duration_gt" ? "Who carried it" : "Who failed it";
  if (!mechanic.charges) {
    return (
      <SectionCard title={title} testId="mechanic-who">
        <p className="m-0 text-[13px]">
          <b className="font-semibold">No one can be charged.</b> {mechanic.why_no_one}
        </p>
      </SectionCard>
    );
  }
  const players = nightPlayers(night);
  const shown = all ? players : players.filter((p, i) => i < SHOWN || p.actorId === follow);
  const rate = players.some((p) => p.chances !== null);
  return (
    <SectionCard title={title} note="tonight, before each wipe was decided" testId="mechanic-who">
      {mechanic.rule === "debuff_duration_gt" ? (
        <p className="m-0 text-[13px] text-mut">Whoever had it on them, not whoever was late to remove it.</p>
      ) : null}
      {players.length === 0 ? (
        <p className="m-0 text-[13px] text-mut">{!ready ? "No pull is worked out yet." : night.basis === "all" ? "Nobody." : "No failure logged."}</p>
      ) : (
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr className="text-xs text-mut">
              <th scope="col" className="py-1 pr-2 text-left font-semibold">
                Player
              </th>
              <th scope="col" className="px-2 py-1 text-right font-semibold">
                {rate ? "Times" : "Failures"}
              </th>
              <th scope="col" className="py-1 pl-2 text-right font-semibold">
                Damage from it
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((p) => {
              const { name, playerClass } = player(p.actorId);
              const mine = p.actorId === follow;
              return (
                <tr key={p.actorId} data-focus-player={mine || undefined} className="border-t border-line">
                  <th scope="row" className={cn("py-1.5 pr-2 text-left font-medium", mine && cn(FOCUS_BAR, "pl-2"))}>
                    <PlayerName name={name} playerClass={playerClass} />
                    {mine ? <FocusNote /> : null}
                  </th>
                  <td className="px-2 py-1.5 text-right whitespace-nowrap">
                    <b className="font-semibold">{p.failed ?? p.failures}</b>
                    <span className="text-mut">
                      {p.chances === null ? ` in ${plural(p.pulls, "pull")}` : ` of ${p.chances}`}
                    </span>
                  </td>
                  <td className="py-1.5 pl-2 text-right">{p.damage > 0 ? formatCompact(p.damage) : "–"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {players.length > shown.length || all ? (
        <button
          type="button"
          aria-expanded={all}
          onClick={() => setAll(!all)}
          className="min-h-6 cursor-pointer self-start text-[13px] text-info hover:underline"
        >
          {all ? "Show fewer" : `Show ${players.length - shown.length} more`}
        </button>
      ) : null}
    </SectionCard>
  );
}
