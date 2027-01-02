// apps/web/src/components/summary/you.tsx
//
// One line for the focus player: when they died and the failures charged to them on this pull before it was
// decided. The failures come from the night's mechanics, which has every mechanic, and
// are left out while that data can't say. Nothing without a focus player.

"use client";

import { deathNumber } from "@/components/pull/logic";
import { usePull } from "@/components/pull/pull-context";
import { TabLink } from "@/components/pull/tab-link";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { useFocusFollow } from "@/lib/focus";
import { plural } from "@/lib/format";
import { usePlayers } from "@/lib/queries";

import { playerFailures } from "./logic";
import { useBossMechanics } from "./queries";

export function YouLine() {
  const { code, fight, group, overview } = usePull();
  const follow = useFocusFollow();
  const night = useBossMechanics(code, group?.encounter_id, group?.difficulty, follow !== null).data;
  const player = usePlayers(code).data?.players.find((p) => p.id === follow);
  if (!player) return null;
  const deaths = overview.deaths.filter((d) => d.name === player.name);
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
        {failures === null ? null : `, ${failures === 0 ? "no failures" : plural(failures, "failure")}`} on this pull.
      </span>
      <span className="ml-auto flex gap-3">
        {deaths[0] ? (
          <TabLink code={code} fight={fight} tab="deaths" subject={String(deathNumber(deaths[0].ref) ?? 1)}>
            See the death
          </TabLink>
        ) : null}
        <TabLink code={code} fight={fight} tab="players" subject={String(player.id)}>
          See your page
        </TabLink>
      </span>
    </p>
  );
}
