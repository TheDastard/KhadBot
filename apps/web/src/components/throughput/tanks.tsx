// apps/web/src/components/throughput/tanks.tsx
//
// Throughput, tanks: who held each boss, and what that meant for the hits that swap tanks. The answer is the API's
// (`GET .../tanks`), counted and worded there; this page lays it out.
//
//   the sentence     how many swap hits landed past the limit, or who held the boss
//   the chart        the timeline's Tanks row: a band of holders and the taunts, then each swap hit and the holders'
//                    defensives
//   past the limit   each hit past it, step by step from the player's hit before
//   what to do       the encounter file's line for each mechanic that had one
//
// A player here is one who held a boss in the log; no role is read from class or spec, and nobody is said to have been
// the one to taunt.

"use client";

import { useMemo } from "react";

import { usePull } from "@/components/pull/pull-context";
import { useEncounterNames } from "@/components/pull/queries";
import { SectionCard } from "@/components/pull/section-card";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { Words } from "@/components/summary/words";
import { TimelineSlice } from "@/components/timeline/slice";
import type { TankExtras } from "@/components/timeline/tank-lanes";

import { Fold } from "./fold";
import { tankExtras } from "./logic";
import { usePullTanks, type TankMoment, type TanksData } from "./queries";
import { ViewAnswer, ViewHead } from "./view-switch";

const TANK_ROWS = ["tanks"] as const;

function Swings({ data }: { data: TanksData }) {
  const { code } = usePull();
  return (
    <ul className="m-0 flex list-none flex-col gap-1 p-0 text-sm">
      {data.bosses.map((b) => (
        <li key={b.npc_id} data-boss={b.npc} className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="font-medium">
            {b.npc}: {b.swings} swing{b.swings === 1 ? "" : "s"}
          </span>
          {b.holders.map((h) => (
            <span key={h.player_id} className="whitespace-nowrap">
              <PlayerName name={h.player} code={code} />{" "}
              <span className="text-mut">
                {h.swings} · {h.taunts} taunt{h.taunts === 1 ? "" : "s"}
              </span>
            </span>
          ))}
        </li>
      ))}
    </ul>
  );
}

function Moment({ m }: { m: TankMoment }) {
  return (
    <div data-moment={m.ref} className="flex flex-col gap-1 border-t border-line pt-2 text-sm">
      <h3 className="m-0 font-sans text-sm font-semibold">
        <Words sentence={m.answer} />
      </h3>
      <ol className="m-0 flex list-none flex-col p-0">
        {m.steps.map((s, i) => (
          <li key={`${s.ref}:${i}`} className="grid grid-cols-[72px_minmax(0,1fr)] gap-x-3 py-1">
            <TimeLink tMs={s.t_ms} evidenceRef={s.ref} />
            <span>
              <Words sentence={s.words} />
            </span>
          </li>
        ))}
      </ol>
      {m.note ? (
        <p className="m-0 text-[13px] text-mut">
          <Words sentence={m.note} />
        </p>
      ) : null}
    </div>
  );
}

function Moments({ data }: { data: TanksData }) {
  if (!data.moments.length) return null;
  const [shown, more] = [data.moments.slice(0, data.limits.moments), data.moments.slice(data.limits.moments)];
  return (
    <SectionCard title="Past the limit" testId="tank-moments">
      {shown.map((m) => (
        <Moment key={m.ref} m={m} />
      ))}
      {more.length ? (
        <Fold label={`${more.length} more`}>
          {more.map((m) => (
            <Moment key={m.ref} m={m} />
          ))}
        </Fold>
      ) : null}
    </SectionCard>
  );
}

function WhatToDo({ data }: { data: TanksData }) {
  const { names, group } = usePull();
  const info = useEncounterNames(group?.encounter_id, group?.difficulty).data?.mechanic_info;
  const fix = (id: string) => info?.[id]?.fix?.text;
  const past = data.rules.filter((r) => r.past > 0 && fix(r.mechanic_id));
  if (!past.length) return null;
  return (
    <SectionCard title="What to do" testId="tank-fix">
      {past.map((r) => (
        <div key={r.mechanic_id} className="flex flex-col gap-0.5 border-t border-line pt-2 text-sm">
          <p className="m-0 font-semibold">
            {fix(r.mechanic_id)}
            <UnverifiedTag verified={names.mechanicVerified(r.mechanic_id)} />
          </p>
          <p className="m-0 text-mut">
            {r.name}: {r.past} of {r.hits} past the limit of {r.limit}. The failure is charged to no one.
          </p>
        </div>
      ))}
    </SectionCard>
  );
}

export function TanksPage() {
  const { code, fight } = usePull();
  const answer = usePullTanks(code, fight);
  const data = answer.data;
  const extras: TankExtras | undefined = useMemo(() => (data ? tankExtras(data) : undefined), [data]);
  const more = data ? data.bosses.flatMap((b) => b.holders).length - (extras?.holders.length ?? 0) : 0;
  return (
    <>
      <ViewHead view="tanks">
        <ViewAnswer
          data={data}
          error={answer.error}
          retry={() => void answer.refetch()}
          testId="tanks-answer"
          busy="Working out who held the boss"
          failed="Who held the boss couldn't be read"
        />
      </ViewHead>
      {data && data.threat_read ? (
        <>
          <SectionCard
            title={data.bosses.length === 1 ? `Who held ${data.bosses[0]!.npc}` : "Who held each boss"}
            testId="section-tanks"
          >
            <Swings data={data} />
            <TimelineSlice code={code} fight={fight} label="Tanks" rows={TANK_ROWS} preset="survival" tanks={extras} />
            {more > 0 && extras && extras.holders.length >= data.limits.holders ? (
              <p className="m-0 text-xs text-mut">Defensives are drawn for the {data.limits.holders} who took the most swings.</p>
            ) : null}
          </SectionCard>
          <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Moments data={data} />
            <WhatToDo data={data} />
          </div>
        </>
      ) : null}
    </>
  );
}
