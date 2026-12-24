// apps/web/src/components/deaths/death-aside.tsx
//
// Beside a death's page: the replay looping round the moment, and who else the same thing hit: those who died to the
// same killer in the same moment, and those the killing ability hit with them who didn't.

"use client";

import { Fragment, type ReactNode } from "react";

import { openInTimeline } from "@/components/panel/frame";
import { spellIdOf } from "@/components/pull/names";
import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { captionFor } from "@/components/replay/caption";
import { MiniReplay } from "@/components/replay/mini-replay";
import { useRecordSelection } from "@/components/replay/use-selection";
import { AbilityName } from "@/components/shared/ability-name";
import { PlayerName } from "@/components/shared/player-name";
import { SkeletonBlock, SkeletonText } from "@/components/shared/skeletons";
import type { EventRow } from "@/components/events/event-rows";
import { windowAround } from "@/lib/focus";
import { usePlayers, usePullTimeline } from "@/lib/queries";

import { diedWith, killingHit } from "./logic";
import { DeathLink, Killer } from "./parts";
import { useHitByAbility, type DeathData } from "./queries";

export function ReplayCard({ death: d }: { death: DeathData }) {
  const { code, fight, names } = usePull();
  const timeline = usePullTimeline(code, fight);
  const { selection } = useRecordSelection({
    timeline: timeline.data,
    nameOf: names.mechanic,
    ref: d.ref,
    cluster: null,
    failure: null,
  });
  return (
    <section aria-label="Replay of this death" data-testid="death-replay" data-keep-clear="chart" className="overflow-hidden rounded-sm border border-line bg-s1">
      <div className="flex h-[356px] flex-col">
        {timeline.data ? (
          <MiniReplay
            key={d.ref}
            code={code}
            fight={fight}
            timeline={timeline.data}
            tMs={d.t_ms}
            selection={selection}
            caption={captionFor(d.t_ms, selection, timeline.data, null)}
          />
        ) : timeline.isError ? (
          <p role="alert" className="m-auto px-6 text-center text-[13px]">
            The replay couldn&apos;t be shown: the pull&apos;s timeline didn&apos;t load.
          </p>
        ) : (
          <div role="status" aria-busy="true" aria-label="Loading the replay" className="h-full">
            <SkeletonBlock height="100%" />
          </div>
        )}
      </div>
      {timeline.data ? (
        <div className="flex justify-end border-t border-line px-3.5 py-2 text-[13px]">
          <button
            type="button"
            className="cursor-pointer text-info hover:underline"
            onClick={() => openInTimeline({ span: windowAround(d.t_ms), tMs: d.t_ms, ref: d.ref }, timeline.data)}
          >
            Open in timeline
          </button>
        </div>
      ) : null}
    </section>
  );
}

function Names({ label, children, testId }: { label: ReactNode; children: ReactNode[]; testId: string }) {
  return (
    <div className="text-[13px]" data-testid={testId}>
      <p className="m-0 text-mut">{label}</p>
      <p className="m-0 leading-6">
        {children.map((child, i) => (
          <Fragment key={i}>
            {i > 0 ? ", " : null}
            {child}
          </Fragment>
        ))}
      </p>
    </div>
  );
}

/**
 * `rows` are the events on the player, which name the killing ability. The others it hit are those within the served
 * "landed together" limit of the hit that killed them.
 */
export function OthersCard({ death: d, deaths, rows, rowsPending, limits }: {
  death: DeathData;
  deaths: readonly DeathData[];
  rows: readonly EventRow[] | undefined;
  rowsPending: boolean;
  limits: { fold_ms: number; together_ms: number };
}) {
  const { code, fight } = usePull();
  const players = usePlayers(code);
  const kill = rows ? killingHit(rows, d, d.player.name) : null;
  const abilityId = kill?.ability_id ?? null;
  const at = kill?.t_ms ?? d.t_ms;
  const hit = useHitByAbility(code, fight, abilityId, Math.max(0, at - limits.together_ms), at + limits.together_ms);

  const died = diedWith(deaths, d, limits.fold_ms);
  const known = new Set(players.data?.players.map((p) => p.name));
  const dead = new Set([d.player.name, ...died.map((x) => x.player.name)]);
  const lived = [...new Set((hit.data ?? []).map((r) => r.target ?? ""))].filter((n) => known.has(n) && !dead.has(n)).sort();
  const loading = rowsPending || players.isPending || (abilityId !== null && hit.isPending);

  return (
    <SectionCard
      title="Others hit by the same thing"
      note={kill?.ability ? <AbilityName spellId={spellIdOf(kill.ability_id)} name={kill.ability} /> : null}
      testId="death-others"
    >
      {died.length > 0 ? (
        <Names
          testId="died-with"
          label={
            <>
              {died.length === 1 ? "1 other" : `${died.length} others`} died to <Killer death={d} /> in the same moment
            </>
          }
        >
          {died.map((x) => (
            <DeathLink key={x.ref} death={x} />
          ))}
        </Names>
      ) : null}
      {loading ? (
        <SkeletonText lines={2} />
      ) : hit.isError ? (
        <p role="alert" className="m-0 text-[13px] text-warn">
          Who else it hit couldn&apos;t be read.
        </p>
      ) : abilityId === null ? (
        <p className="m-0 text-[13px] text-mut">The log shows no hit that killed them, so there is no one else to list.</p>
      ) : lived.length > 0 ? (
        <Names testId="hit-with" label={`${lived.length} ${died.length > 0 ? "more " : ""}${lived.length === 1 ? "was" : "were"} hit with them, and didn't die then`}>
          {lived.map((name) => (
            <PlayerName key={name} name={name} code={code} />
          ))}
        </Names>
      ) : (
        <p className="m-0 text-[13px] text-mut">The log shows no one else it hit at that moment{died.length > 0 ? " who lived" : ""}.</p>
      )}
    </SectionCard>
  );
}
