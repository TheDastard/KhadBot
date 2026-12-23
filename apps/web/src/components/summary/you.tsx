// apps/web/src/components/summary/you.tsx
//
// One line for the focus player: when they died and the failures charged to them on this pull before it was
// decided. The failures come from the night's mechanics, which has every mechanic (the digest lists only some), and
// are left out while that data can't say. Nothing without a focus player.

"use client";

import { deathNumber } from "@/components/pull/logic";
import { usePull } from "@/components/pull/pull-context";
import { TabLink } from "@/components/pull/tab-link";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { useFocusFollow } from "@/lib/focus";
import { usePlayers } from "@/lib/queries";

import { usePullDeaths } from "./deaths";
import { playerFailures } from "./logic";
import { useBossMechanics } from "./queries";

export function YouLine() {
  const { code, fight, group } = usePull();
  const all = usePullDeaths();
  const follow = useFocusFollow();
  const night = useBossMechanics(code, group?.encounter_id, group?.difficulty, follow !== null).data;
  const player = usePlayers(code).data?.players.find((p) => p.id === follow);
  if (!player) return null;
  const deaths = all.filter((d) => d.name === player.name);
  const failures = playerFailures(night, fight, player.id);
  return (
    <p
      data-testid="summary-you"
      className="m-0 flex flex-wrap items-center gap-x-2 gap-y-1 rounded-sm border border-acc/50 bg-acct px-4 py-2 text-[13px]"
    >
      <b className="font-semibold">
        You, <PlayerName name={player.name} playerClass={player.class_name} />:
      </b>
      <span>
        {deaths.length === 0
          ? "no death"
          : deaths.map((d, i) => (
              <span key={d.ref}>
                {i === 0 ? "died at " : " and "}
                <TimeLink tMs={d.t_ms} evidenceRef={d.ref} />
                {d.after_cutoff ? " after the wipe" : ""}
              </span>
            ))}
        {failures === null ? null : `, ${failures === 0 ? "no failures" : `${failures} ${failures === 1 ? "failure" : "failures"}`}`} on this pull.
      </span>
      <span className="ml-auto flex gap-3">
        {deaths[0] ? (
          <TabLink code={code} fight={fight} tab="deaths" subject={String(deathNumber(deaths[0].ref) ?? 1)}>
            See the death
          </TabLink>
        ) : null}
        {failures ? (
          <TabLink code={code} fight={fight} tab="mechanics">
            See Mechanics
          </TabLink>
        ) : null}
      </span>
    </p>
  );
}
