// apps/web/src/components/players/player-page.tsx
//
// One player's pull (/players/{actor id}): a sentence, at most three things to work on, their deaths with the served
// verdicts, a healer's raid cooldown lanes, their failures by mechanic over chances and their cooldown casts. Every verdict, reason, fix line and
// cast's "up for" is the API's; this page counts them and links to where each is shown in full.

"use client";

import { useMemo, type ReactNode } from "react";

import { CHECKS, HIT_WORDS, READY_WORDS, TIME_WORDS } from "@/components/deaths/logic";
import { Killer } from "@/components/deaths/parts";
import { VerdictChip } from "@/components/deaths/verdict-chip";
import { deathNumber } from "@/components/pull/logic";
import { usePull } from "@/components/pull/pull-context";
import { useEncounterNames } from "@/components/pull/queries";
import { SectionCard, TableBox, Th } from "@/components/pull/section-card";
import { TabLink } from "@/components/pull/tab-link";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { MechanicTooltip } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { Words } from "@/components/summary/words";
import { formatClock, formatCompact, pluralGrouped, pluralWord } from "@/lib/format";

import { CooldownsCard } from "./cooldowns-card";
import { HealerLanesCard } from "./healer-lanes-card";
import {
  CARRIED_NOTE,
  deathLabel,
  failedWords,
  headlineOf,
  whoWords,
  WORK_SHOWN,
  workItems,
  type PlayerFacts,
  type WorkItem,
} from "./logic";

const STEP = "rounded-sm border border-line bg-s1 px-3 py-1.5 text-[13px] no-underline hover:bg-s2";

function Nav({ order, at }: { order: readonly PlayerFacts[]; at: number }) {
  const { code, fight } = usePull();
  const step = (p: PlayerFacts | undefined, which: "previous" | "next") =>
    p ? (
      <TabLink code={code} fight={fight} tab="players" subject={String(p.player.actor_id)} data-nav={which} className={STEP}>
        <span className="sr-only">{which === "previous" ? "Previous player: " : "Next player: "}</span>
        {which === "previous" ? <span aria-hidden>‹ </span> : null}
        <PlayerName name={p.player.name} playerClass={p.player.class_name} />
        {which === "next" ? <span aria-hidden> ›</span> : null}
      </TabLink>
    ) : null;
  return (
    <nav aria-label="Players" className="flex flex-wrap items-center justify-between gap-2" data-testid="player-nav">
      <TabLink code={code} fight={fight} tab="players" className="text-[13px]" data-nav="all">
        <span aria-hidden>‹ </span>All players
      </TabLink>
      <span className="flex flex-wrap gap-2">
        {step(order[at - 1], "previous")}
        {step(order[at + 1], "next")}
      </span>
    </nav>
  );
}

function Answer({ p, deathsKnown }: { p: PlayerFacts; deathsKnown: boolean }) {
  const headline = headlineOf(p);
  const name = <PlayerName name={p.player.name} playerClass={p.player.class_name} className="font-semibold" />;
  let sentence: ReactNode;
  if (headline.kind === "died") {
    const d = headline.death;
    sentence = (
      <>
        {name} died {headline.times ? `${headline.times}, first ` : ""}at{" "}
        <TimeLink tMs={d.t_ms} evidenceRef={d.ref} text={formatClock(d.t_ms)} className="font-display" />
        {d.killer_name ? (
          <>
            {" "}
            to <Killer death={d} />
          </>
        ) : null}
        .
      </>
    );
  } else if (headline.kind === "failures") {
    sentence = (
      <>
        {name} {headline.words}.
      </>
    );
  } else if (headline.kind === "diedLate") {
    sentence = <>{name} died only after the wipe was decided.</>;
  } else if (deathsKnown) {
    sentence = <>Nothing stands out this pull.</>;
  } else {
    sentence = <>{name}: this pull&apos;s deaths couldn&apos;t be read.</>;
  }
  return (
    <h2 className="m-0 font-display text-[26px] leading-[1.25] font-semibold" data-testid="player-answer">
      {sentence}
    </h2>
  );
}

/** Who they are and their figures, in one quiet line; named where the sentence above doesn't. */
function Figures({ p, hasFile, named }: { p: PlayerFacts; hasFile: boolean; named: boolean }) {
  const failures = !hasFile
    ? "This boss has no rules yet, so no failure is named."
    : p.failures === 0
      ? "No failure is charged to them."
      : `${pluralGrouped(p.failures, "failure")}, ${
          p.standOut === 0 ? "none standing out" : `${p.standOut} standing out`
        }.`;
  return (
    <p className="m-0 text-[15px] text-mut" data-testid="player-figures">
      {named ? (
        <>
          <PlayerName name={p.player.name} playerClass={p.player.class_name} />.{" "}
        </>
      ) : null}
      {whoWords(p)}. {failures}
      {p.failedDamage > 0 ? ` ${formatCompact(p.failedDamage)} damage from failed mechanics.` : ""}
      {p.afterWipe > 0 ? ` ${pluralGrouped(p.afterWipe, "more failure")} after the wipe, counted apart.` : ""}
    </p>
  );
}

function Fix({ mechanicId }: { mechanicId: string }) {
  const { group } = usePull();
  const fix = useEncounterNames(group?.encounter_id, group?.difficulty).data?.mechanic_info?.[mechanicId]?.fix;
  return fix ? (
    <p className="m-0 text-[13px]" data-testid="player-fix">
      Next pull: {fix.text}
    </p>
  ) : null;
}

function Item({ item }: { item: WorkItem }) {
  const { code, fight, names } = usePull();
  const death = item.kind === "death";
  const subject = death ? String(deathNumber(item.death.ref)) : item.of.mechanic.mechanic_id;
  return (
    <li data-work={item.key} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-line px-2 py-3">
      <div className="flex min-w-0 flex-col gap-0.5">
        <p className="m-0 font-semibold">
          {item.title}
          {death ? null : <UnverifiedTag verified={names.mechanicVerified(subject)} />}
        </p>
        {item.line ? (
          <p className="m-0 text-[13px] text-mut">
            {item.line}
            {!death && item.of.mechanic.rule === "debuff_duration_gt" ? ` ${CARRIED_NOTE}` : ""}
          </p>
        ) : null}
        {death ? null : <Fix mechanicId={subject} />}
      </div>
      <TabLink code={code} fight={fight} tab={death ? "deaths" : "mechanics"} subject={subject} className="text-[13px]">
        {death ? "See the death" : <>See {item.title}</>}
      </TabLink>
    </li>
  );
}

function Work({ p, hasFile, deathsKnown }: { p: PlayerFacts; hasFile: boolean; deathsKnown: boolean }) {
  const items = workItems(p, formatClock);
  const rest = items.length - WORK_SHOWN;
  return (
    <SectionCard title="To work on" testId="player-work">
      {items.length === 0 ? (
        <p className="m-0 text-[13px]">
          {deathsKnown ? "Nothing stands out this pull." : "No failure of theirs stands out. Their deaths couldn't be read."}
          {!hasFile ? <span className="text-mut"> This boss has no rules yet, so only their death could show.</span> : null}
        </p>
      ) : (
        <ul className="m-0 list-none p-0">
          {items.slice(0, WORK_SHOWN).map((item) => (
            <Item key={item.key} item={item} />
          ))}
        </ul>
      )}
      {rest > 0 ? (
        <p className="m-0 text-xs text-mut">
          And {pluralGrouped(rest, "more thing")}, marked in the failures below.
        </p>
      ) : null}
    </SectionCard>
  );
}

function Deaths({ p }: { p: PlayerFacts }) {
  const { code, fight } = usePull();
  if (p.deaths.length === 0) return null;
  return (
    <SectionCard title={pluralWord(p.deaths.length, "Their death")} testId="player-deaths">
      <ul className="m-0 list-none p-0">
        {p.deaths.map((d) => (
          <li key={d.ref} data-death={d.ref} className="flex flex-col gap-1.5 border-t border-line px-2 py-3 text-[13px]">
            <p className="m-0 flex flex-wrap items-center gap-x-2 gap-y-1">
              <span>
                {deathLabel(p, d)} at <TimeLink tMs={d.t_ms} evidenceRef={d.ref} />
                {d.killer_name ? (
                  <>
                    {" "}
                    to <Killer death={d} />
                  </>
                ) : null}
              </span>
              {d.verdict ? <VerdictChip verdict={d.verdict} /> : <span className="text-mut">after the wipe was decided, not judged</span>}
              <TabLink code={code} fight={fight} tab="deaths" subject={String(deathNumber(d.ref))} className="ml-auto">
                See the death
              </TabLink>
            </p>
            <p className="m-0">
              <Words sentence={d.reason} />
            </p>
            {d.verdict ? (
              <dl className="m-0 flex flex-wrap gap-x-5 gap-y-0.5 text-xs text-mut">
                {CHECKS.map((check) => (
                  <div key={check.id} className="flex gap-1.5">
                    <dt>{check.question}</dt>
                    <dd className="m-0 font-medium text-ink">
                      {check.id === "time" ? TIME_WORDS[d.time.answer] : check.id === "ready" ? READY_WORDS[d.ready.answer] : HIT_WORDS[d.hit.answer]}
                    </dd>
                  </div>
                ))}
              </dl>
            ) : null}
          </li>
        ))}
      </ul>
    </SectionCard>
  );
}

function Failures({ p }: { p: PlayerFacts }) {
  const { code, fight, names } = usePull();
  const rows = [...p.mechanics].sort((a, b) => Number(b.standOut > 0) - Number(a.standOut > 0));
  return (
    <SectionCard
      title="Failures by mechanic"
      note="times failed, of their chances where the log shows them"
      testId="player-failures"
      className="@container"
    >
      {rows.length === 0 ? (
        <p className="m-0 text-[13px] text-mut">No failure is charged to them.</p>
      ) : (
        <TableBox minWidth={260} label="Their failures by mechanic">
          <thead>
            <tr>
              <Th>Mechanic</Th>
              <Th>Failed</Th>
              <Th right className="hidden @[460px]:table-cell">
                Damage from it
              </Th>
              <Th right>Stands out</Th>
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => {
              const id = m.mechanic.mechanic_id;
              return (
                <tr key={id} data-mechanic={id} className="border-t border-line">
                  <th scope="row" className="py-2 pr-2 pl-2 text-left font-medium">
                    <MechanicTooltip facts={names.mechanicFacts(id)}>
                      <TabLink code={code} fight={fight} tab="mechanics" subject={id} className="text-ink decoration-line">
                        {m.mechanic.name}
                      </TabLink>
                    </MechanicTooltip>
                    <UnverifiedTag verified={names.mechanicVerified(id)} />
                  </th>
                  <td className="px-2 py-2">
                    {m.failures > 0 ? failedWords(m) : null}
                    {m.afterWipe > 0 ? <span className="block text-xs text-mut">+{m.afterWipe} after the wipe</span> : null}
                    {m.failedDamage > 0 ? (
                      <span className="block text-xs text-mut @[460px]:hidden">{formatCompact(m.failedDamage)} damage</span>
                    ) : null}
                  </td>
                  <td className="hidden px-2 py-2 text-right @[460px]:table-cell">
                    {m.failedDamage > 0 ? formatCompact(m.failedDamage) : "–"}
                  </td>
                  <td className="px-2 py-2 text-right">
                    {m.failures === 0 ? (
                      <span className="text-mut">After the wipe</span>
                    ) : m.standOut === 0 ? (
                      <span className="text-mut">Under the limits</span>
                    ) : m.standOut < m.failures ? (
                      `${m.standOut} of ${m.failures}`
                    ) : (
                      "Yes"
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </TableBox>
      )}
    </SectionCard>
  );
}

export function PlayerPage({
  p,
  order,
  hasFile,
  deathsKnown,
}: {
  p: PlayerFacts;
  order: readonly PlayerFacts[];
  hasFile: boolean;
  deathsKnown: boolean;
}) {
  const at = useMemo(() => order.findIndex((o) => o.player.actor_id === p.player.actor_id), [order, p]);
  return (
    <div className="@container flex flex-col gap-4" data-testid="player-page" data-player={p.player.actor_id}>
      <Nav order={order} at={at} />
      <header className="flex flex-col gap-1.5">
        <Answer p={p} deathsKnown={deathsKnown} />
        <Figures p={p} hasFile={hasFile} named={headlineOf(p).kind === "nothing" && deathsKnown} />
      </header>
      <Work p={p} hasFile={hasFile} deathsKnown={deathsKnown} />
      <Deaths p={p} />
      {p.role === "healer" ? <HealerLanesCard key={p.player.actor_id} name={p.player.name} /> : null}
      <div className="grid items-start gap-4 @[900px]:grid-cols-2">
        {hasFile ? <Failures p={p} /> : null}
        <CooldownsCard key={p.player.actor_id} player={p.player} />
      </div>
    </div>
  );
}
