// apps/web/src/components/mechanics/mechanic-page.tsx
//
// One mechanic: what it is and what to do about it, how it went on every pull tonight, each time on this pull, who
// failed it, and one more section where its rule has something to draw (hits on the floor, or how long debuffs stayed
// on). A mechanic with no failure rule gets a short page, and nothing on it is called a failure.

"use client";

import { ArrowLeftIcon, ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import type { ReactNode } from "react";

import { usePull } from "@/components/pull/pull-context";
import { useEncounterNames } from "@/components/pull/queries";
import { RefChip } from "@/components/pull/ref-chip";
import { SectionCard } from "@/components/pull/section-card";
import { TabLink } from "@/components/pull/tab-link";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { MechanicIcon } from "@/components/shared/mechanic-tip";
import { Notice } from "@/components/shared/notice";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { useBossMechanics, type BossMechanicsData } from "@/components/summary/queries";
import { Words } from "@/components/summary/words";
import { formatCompact, formatNumber } from "@/lib/format";
import { buildRef } from "@/lib/refs";
import { cn } from "@/lib/utils";

import { FloorSection } from "./floor-map";
import { buildGrid } from "./grid-logic";
import { cameLate, plural } from "./logic";
import { MechanicsList, WithMechanics } from "./mechanics-list";
import { BESIDE, NightGrid } from "./night-grid";
import { usePlayersById, type PullMechanic, type PullMechanicsData } from "./queries";
import { ThisPull } from "./this-pull";
import { WaitsSection } from "./waits";
import { WhoCard } from "./who-card";

function Neighbours({ all, at }: { all: PullMechanicsData["mechanics"]; at: number }) {
  const { code, fight } = usePull();
  const link = (m: PullMechanic | undefined, words: string, icon: ReactNode) =>
    m ? (
      <TabLink
        code={code}
        fight={fight}
        tab="mechanics"
        subject={m.mechanic_id}
        aria-label={`${words}: ${m.name}`}
        title={m.name}
        className="inline-flex size-8 items-center justify-center rounded-sm border border-line bg-s1 text-ink hover:border-info"
      >
        {icon}
      </TabLink>
    ) : null;
  return (
    <nav aria-label="Mechanics" className="flex flex-wrap items-center justify-between gap-2 text-[13px]">
      <TabLink code={code} fight={fight} tab="mechanics" className="inline-flex min-h-8 items-center gap-1.5">
        <ArrowLeftIcon aria-hidden className="size-3.5" /> All mechanics
      </TabLink>
      <span className="flex gap-2">
        {link(all[at - 1], "Previous", <ChevronLeftIcon aria-hidden className="size-4" />)}
        {link(all[at + 1], "Next", <ChevronRightIcon aria-hidden className="size-4" />)}
      </span>
    </nav>
  );
}

function About({ mechanic }: { mechanic: PullMechanic }) {
  const { group, names } = usePull();
  const info = useEncounterNames(group?.encounter_id, group?.difficulty).data?.mechanic_info[mechanic.mechanic_id];
  const { failureSummary } = names.mechanicFacts(mechanic.mechanic_id);
  if (!info?.fix && !failureSummary) return null;
  return (
    <SectionCard title="The rule" testId="mechanic-about">
      <dl className="m-0 flex flex-col gap-2 text-[13px]">
        {failureSummary ? (
          <div>
            <dt className="text-xs text-mut">How a failure is counted</dt>
            <dd className="m-0">{failureSummary}</dd>
          </div>
        ) : null}
        {info?.fix ? (
          <div>
            <dt className="text-xs text-mut">What to do</dt>
            <dd className="m-0">{info.fix.text}</dd>
          </div>
        ) : null}
      </dl>
    </SectionCard>
  );
}

function Tonight({ mechanic, night }: { mechanic: PullMechanic; night: BossMechanicsData | null | undefined }) {
  const { code } = usePull();
  const player = usePlayersById(code);
  const mine = night?.mechanics.find((m) => m.mechanic_id === mechanic.mechanic_id);
  const waiting = night?.pulls.filter((p) => p.state !== "ready").length ?? 0;
  return (
    <SectionCard
      title="Tonight"
      note={waiting > 0 ? `${waiting} of ${plural(night!.pulls.length, "pull")} not worked out` : undefined}
      testId="mechanic-tonight"
      className="min-w-0"
    >
      {night === undefined ? (
        <div role="status" aria-busy="true" aria-label="Reading the night">
          <SkeletonBlock height={220} />
        </div>
      ) : night === null ? (
        <p className="m-0 text-[13px] text-mut">The other pulls couldn&apos;t be read.</p>
      ) : mine ? (
        <NightGrid night={night} mechanic={mine} nameOf={(id) => player(id).name} />
      ) : (
        <p className="m-0 text-[13px] text-mut">No pull of tonight is worked out yet.</p>
      )}
    </SectionCard>
  );
}

function Page({ data, mechanic }: { data: PullMechanicsData; mechanic: PullMechanic }) {
  const { code, fight, names, group } = usePull();
  const query = useBossMechanics(code, group?.encounter_id, group?.difficulty, mechanic.rule !== null);
  const night = query.isError ? null : query.data;
  const mine = night?.mechanics.find((m) => m.mechanic_id === mechanic.mechanic_id);
  const facts = names.mechanicFacts(mechanic.mechanic_id);
  const late = cameLate(mechanic);
  const wide = night && mine ? buildGrid(night, mine).columns.length > BESIDE : false;
  const said = [...(mine?.summary ?? []), ...mechanic.text];
  return (
    <div className="flex flex-col gap-4" data-testid="mechanic-page" data-mechanic={mechanic.mechanic_id}>
      <Neighbours all={data.mechanics} at={data.mechanics.indexOf(mechanic)} />
      <header className="flex flex-col gap-1.5">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
          <MechanicIcon facts={facts} size={22} />
          <h2 className="m-0 font-display text-[26px] leading-[1.25] font-semibold">{mechanic.name}</h2>
          <UnverifiedTag verified={names.mechanicVerified(mechanic.mechanic_id)} />
          <RefChip evidenceRef={buildRef({ kind: "mech", report: code, fight, key: mechanic.mechanic_id })} label="mech" mechanic={facts} />
        </div>
        {facts.description ? <p className="m-0 max-w-[80ch] text-[15px] text-mut">{facts.description}</p> : null}
        {mechanic.group === "absent" ? (
          <Notice boxed tone="info">
            {mechanic.name} {late ? "came up only after the wipe was decided." : "didn't happen on this pull."}
          </Notice>
        ) : null}
        {said.length > 0 ? (
          <p className="m-0 text-[15px]" data-testid="mechanic-said">
            {mine && mine.summary.length > 0 ? <span className="text-mut">Tonight: </span> : null}
            {said.map((s, i) => (
              <span key={i}>
                {i > 0 ? " " : null}
                {mine && i === mine.summary.length && i > 0 ? <span className="text-mut">This pull: </span> : null}
                <Words sentence={s} />
              </span>
            ))}
          </p>
        ) : null}
      </header>
      {mechanic.rule === null ? (
        <SectionCard title="This pull" testId="mechanic-pull">
          <p className="m-0 text-[13px]">
            {mechanic.hits > 0
              ? `${formatNumber(mechanic.hits)} ${mechanic.hits === 1 ? "hit" : "hits"} for ${formatCompact(mechanic.damage)} over the whole pull. `
              : null}
            <span className="text-mut">It has no failure rule, so nothing here is called a failure.</span>
          </p>
        </SectionCard>
      ) : (
        <div className="@container">
          <div className={cn("grid grid-cols-1 items-start gap-4", !wide && "@[860px]:grid-cols-[minmax(0,1fr)_340px]")}>
            <Tonight mechanic={mechanic} night={night} />
            <div className={cn("grid min-w-0 grid-cols-1 items-start gap-4", wide && "@[860px]:grid-cols-2")}>
              <About mechanic={mechanic} />
              {mine ? <WhoCard mechanic={mechanic} night={mine} ready={night!.pulls.some((p) => p.state === "ready")} /> : null}
            </div>
          </div>
        </div>
      )}
      {mechanic.rule !== null && (mechanic.group !== "absent" || late) ? (
        <div className="@container">
          <div className="flex flex-col gap-4 @[1000px]:flex-row @[1000px]:flex-wrap @[1000px]:items-start [&>*]:min-w-0 @[1000px]:[&>*]:flex-[1_1_440px]">
            <ThisPull mechanic={mechanic} />
            <FloorSection mechanic={mechanic} />
            <WaitsSection mechanic={mechanic} />
          </div>
        </div>
      ) : null}
    </div>
  );
}

/**
 * The mechanic's page, or the list under a line saying why there is none: the boss has no such mechanic, or it is one
 * without a failure rule and the log shows no hit by it, for which the API sends nothing. That it didn't happen would
 * be a guess: nobody may have been hit.
 */
export function MechanicPage({ id }: { id: string }) {
  const { names } = usePull();
  return (
    <WithMechanics>
      {(data) => {
        const mechanic = data.mechanics.find((m) => m.mechanic_id === id);
        if (mechanic) return <Page key={id} data={data} mechanic={mechanic} />;
        // Without the encounter's names (still loading, or failed) nothing says the boss lacks it.
        const lacks = !data.has_encounter_file || (names.mechanicCount !== null && names.mechanicVerified(id) === null);
        return (
          <>
            <Notice boxed tone="info">
              {lacks ? `This boss has no mechanic called ${names.mechanic(id)}.` : `The log shows no hit by ${names.mechanic(id)} on this pull.`}
            </Notice>
            <MechanicsList />
          </>
        );
      }}
    </WithMechanics>
  );
}
