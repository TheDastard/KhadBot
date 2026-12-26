// apps/web/src/components/players/cooldowns-card.tsx
//
// A player's defensive and offensive cooldown casts on the pull, by spell: each cast's time and what it met. What a
// raid cooldown met is the server's own words, as on its Throughput lane; a personal defensive also says the health it
// was cast at, where the timeline serves it. A buff that procced is no cast, so it is no use of the cooldown here.
// Everything comes from the timeline and damage taken answers: nothing is read per cast.

"use client";

import { useMemo } from "react";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { spellIdOf } from "@/components/pull/names";
import { TabLink } from "@/components/pull/tab-link";
import { AbilityName } from "@/components/shared/ability-name";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { TimeLink } from "@/components/shared/time-link";
import { usePullDamageTaken } from "@/components/throughput/queries";
import { formatClock } from "@/lib/format";
import { usePullTimeline } from "@/lib/queries";

import { cooldownsOf, type Cooldown, type PullPlayer } from "./logic";

function Spell({ cooldown }: { cooldown: Cooldown }) {
  return (
    <li data-cooldown={cooldown.spellId} className="flex flex-col gap-1 border-t border-line py-2">
      <p className="m-0 flex flex-wrap items-center gap-x-2">
        <AbilityName spellId={spellIdOf(cooldown.spellId)} name={cooldown.spell} className="font-medium" />
        <span className="text-mut">
          used {cooldown.used}
          {cooldown.usedAfterWipe > 0 ? `, ${cooldown.usedAfterWipe} more after the wipe` : ""}
        </span>
      </p>
      <ul className="m-0 flex list-none flex-col p-0">
        {cooldown.casts.map((c) => {
          const said = [c.health === null ? null : `cast at ${Math.round(c.health)}% health`, c.met].filter(Boolean).join(", ");
          return (
            <li key={c.ref} data-cast={c.ref} className="flex flex-wrap items-baseline gap-x-3 pl-6">
              <TimeLink tMs={c.tMs} evidenceRef={c.ref} text={formatClock(c.tMs)} className="min-h-6" />
              {said ? <span className={c.afterWipe ? "text-mut" : undefined}>{said}</span> : null}
            </li>
          );
        })}
      </ul>
    </li>
  );
}

export function CooldownsCard({ player }: { player: PullPlayer }) {
  const { code, fight, names } = usePull();
  const timeline = usePullTimeline(code, fight);
  const damage = usePullDamageTaken(code, fight);
  const cooldowns = useMemo(
    () =>
      timeline.data
        ? cooldownsOf(player.name, timeline.data, {
            damage: damage.data,
            windowName: names.window,
            burnName: (id, name) => name ?? names.burn(id),
          })
        : null,
    [player.name, timeline.data, damage.data, names],
  );
  return (
    <SectionCard title="Cooldowns" note="defensives and offensives in the registry" testId="player-cooldowns">
      {cooldowns === null ? (
        timeline.isError ? (
          <p className="m-0 text-[13px] text-mut">The pull&apos;s casts couldn&apos;t be read.</p>
        ) : (
          <div role="status" aria-busy="true" aria-label="Reading their casts">
            <SkeletonBlock height={80} />
          </div>
        )
      ) : cooldowns.length === 0 ? (
        <p className="m-0 text-[13px] text-mut">The log shows no cast of one.</p>
      ) : (
        <>
          <ul className="m-0 list-none p-0 text-[13px]">
            {cooldowns.map((c) => (
              <Spell key={c.spellId} cooldown={c} />
            ))}
          </ul>
          {damage.isError ? (
            <p className="m-0 text-xs text-mut">What the raid cooldowns met couldn&apos;t be read.</p>
          ) : cooldowns.some((c) => c.raid) ? (
            <p className="m-0 text-xs text-mut">
              <TabLink code={code} fight={fight} tab="throughput">
                See the raid&apos;s lanes on Throughput
              </TabLink>
            </p>
          ) : null}
        </>
      )}
    </SectionCard>
  );
}
