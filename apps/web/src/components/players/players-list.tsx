// apps/web/src/components/players/players-list.tsx
//
// The list of players: tanks, healers, damage and those whose role isn't known, each in a group of its own with no
// order across groups (logic.ts). A column with nothing to say on this pull isn't drawn. A name opens the player's page.

"use client";

import { ChevronRightIcon } from "lucide-react";
import { useState } from "react";

import { VerdictChip } from "@/components/deaths/verdict-chip";
import { usePull } from "@/components/pull/pull-context";
import { SectionCard, TableBox, Th } from "@/components/pull/section-card";
import { FOCUS_BAR, FocusNote } from "@/components/pull/focus-mark";
import { TabLink } from "@/components/pull/tab-link";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { useFocusFollow } from "@/lib/focus";
import { formatClock, formatCompact, pluralGrouped } from "@/lib/format";
import { cn } from "@/lib/utils";

import {
  columnsOf,
  failureTotals,
  foldRows,
  judgedDeath,
  listAnswer,
  noOneWords,
  playerGroups,
  type Columns,
  type PlayerFacts,
  type PlayerGroup,
} from "./logic";
import type { PullMechanicsData } from "@/components/mechanics/queries";

/** The damage column, and what stands in for it where there is no room: a line under the failures. */
const WIDE = "hidden @[520px]:table-cell";
const NARROW = "@[520px]:hidden";
const CELL = "px-1 @[520px]:px-2";

function DeathCell({ p }: { p: PlayerFacts }) {
  const death = judgedDeath(p) ?? p.deaths[0];
  if (!death) {
    return (
      <>
        <span aria-hidden className="text-mut">
          –
        </span>
        <span className="sr-only">Didn&apos;t die</span>
      </>
    );
  }
  const more = p.deaths.length - 1;
  return (
    <span className="inline-flex flex-col items-end justify-end gap-x-2 gap-y-0.5 @[520px]:flex-row @[520px]:flex-wrap @[520px]:items-center">
      <span className={cn("whitespace-nowrap", death.verdict === null && "text-mut")}>
        Died <TimeLink tMs={death.t_ms} evidenceRef={death.ref} text={formatClock(death.t_ms)} />
      </span>
      {death.verdict === null ? (
        <span className="text-xs text-mut">after the wipe was decided</span>
      ) : (
        <VerdictChip verdict={death.verdict} className="whitespace-normal @[520px]:whitespace-nowrap" />
      )}
      {more > 0 ? <span className="text-xs whitespace-nowrap text-mut">+{pluralGrouped(more, "death")}</span> : null}
    </span>
  );
}

function Row({ p, columns, mine }: { p: PlayerFacts; columns: Columns; mine: boolean }) {
  const { code, fight } = usePull();
  return (
    <tr data-player={p.player.actor_id} data-focus-player={mine || undefined} className="border-t border-line">
      <th scope="row" className={cn("py-2 pr-1 text-left font-medium @[520px]:pr-2", mine ? cn(FOCUS_BAR, "pl-2") : "pl-1")}>
        <TabLink code={code} fight={fight} tab="players" subject={String(p.player.actor_id)} className="inline-flex min-h-6 items-center text-inherit decoration-line">
          <PlayerName name={p.player.name} playerClass={p.player.class_name} />
        </TabLink>
        {mine ? <FocusNote /> : null}
      </th>
      {columns.failures ? (
        <td className={cn(CELL, "py-2")}>
          <span className="font-semibold">{p.failures}</span>
          {p.standOut > 0 ? <span className="ml-2 whitespace-nowrap">{p.standOut} stand{p.standOut === 1 ? "s" : ""} out</span> : null}
          {p.afterWipe > 0 ? <span className="ml-2 text-xs whitespace-nowrap text-mut">+{p.afterWipe} after the wipe</span> : null}
          {columns.damage && p.failedDamage > 0 ? (
            <span className={cn("block text-xs text-mut", NARROW)}>{formatCompact(p.failedDamage)} damage</span>
          ) : null}
        </td>
      ) : null}
      {columns.damage ? (
        <td className={cn("px-2 py-2 text-right", WIDE)}>{p.failedDamage > 0 ? formatCompact(p.failedDamage) : "0"}</td>
      ) : null}
      {columns.death ? (
        <td className={cn(CELL, "py-2 text-right")}>
          <DeathCell p={p} />
        </td>
      ) : null}
    </tr>
  );
}

function Group({ group, columns, ranked }: { group: PlayerGroup; columns: Columns; ranked: boolean }) {
  const follow = useFocusFollow();
  const [open, setOpen] = useState(false);
  const [shown, folded] = foldRows(group, ranked, follow);
  const span = 1 + Number(columns.failures) + Number(columns.damage) + Number(columns.death);
  const [one, many] = group.noun;
  return (
    <tbody data-group={group.id}>
      <tr className="border-t border-line">
        <th scope="rowgroup" colSpan={span} className="pt-3 pb-1 pl-1 text-left text-xs font-semibold text-mut">
          {group.title}
        </th>
      </tr>
      {[...shown, ...(open ? folded : [])].map((p) => (
        <Row key={p.player.actor_id} p={p} columns={columns} mine={p.player.actor_id === follow} />
      ))}
      {folded.length > 0 ? (
        <tr className="border-t border-line">
          <td colSpan={span} className="py-1">
            <button
              type="button"
              aria-expanded={open}
              onClick={() => setOpen(!open)}
              className="flex min-h-6 cursor-pointer items-center gap-2 text-[13px] font-medium hover:text-info"
            >
              <ChevronRightIcon className={cn("size-3 text-mut", open && "rotate-90")} aria-hidden />
              {folded.length} more {folded.length === 1 ? one : many}
            </button>
          </td>
        </tr>
      ) : null}
    </tbody>
  );
}

/** What the rows leave unsaid: how many failures are under the limits, charged to no one or counted apart. */
function Totals({ mechanics, players }: { mechanics: PullMechanicsData; players: readonly PlayerFacts[] }) {
  const { code, fight } = usePull();
  const t = failureTotals(mechanics, players);
  const when = mechanics.outcome === "wipe" ? " before the wipe was decided" : " on this pull";
  return (
    <div data-testid="players-totals" className="flex flex-col gap-1 text-xs text-mut">
      <p className="m-0">
        {pluralGrouped(t.failures, "failure")}{when}: {t.standOut} {t.standOut === 1 ? "stands" : "stand"} out and {t.under}{" "}
        {t.under === 1 ? "is" : "are"} under the limits.
        {t.noOne > 0 ? ` ${noOneWords(t)}` : null}
        {t.afterWipe > 0 ? ` ${pluralGrouped(t.afterWipe, "failure")} after the wipe ${t.afterWipe === 1 ? "is" : "are"} counted apart.` : null}{" "}
        <TabLink code={code} fight={fight} tab="mechanics">
          See Mechanics
        </TabLink>
      </p>
      <details>
        <summary className="min-h-6 cursor-pointer">What makes a failure stand out</summary>
        <ul className="m-0 mt-1 pl-5">
          {mechanics.limits_text.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

export function PlayersList({
  mechanics,
  players,
  deathsKnown,
}: {
  mechanics: PullMechanicsData;
  players: readonly PlayerFacts[];
  deathsKnown: boolean;
}) {
  const { overview } = usePull();
  const columns = columnsOf(mechanics, players);
  const groups = playerGroups(players);
  const unknown = players.filter((p) => p.role === null).length;
  const wipe = mechanics.outcome === "wipe";
  return (
    <div className="@container flex flex-col gap-3" data-testid="players-list">
      <div className="flex flex-col gap-1.5">
        <h2 className="m-0 font-display text-[26px] leading-[1.25] font-semibold">{listAnswer(mechanics, players, deathsKnown, overview.cutoff_ms)}</h2>
        {unknown > 0 ? (
          <p className="m-0 text-sm text-mut" data-testid="roles-unknown">
            {unknown === players.length
              ? "Nobody's role is known on this pull, so players are listed by name."
              : `The role of ${pluralGrouped(unknown, "player")} isn't known on this pull, ` +
                "so they are listed apart, by name."}
          </p>
        ) : null}
        {!mechanics.has_encounter_file ? (
          <p className="m-0 text-sm text-mut">This boss has no rules yet, so nothing here is called a failure.</p>
        ) : null}
      </div>
      <SectionCard title="Each player" note={wipe ? "before the wipe was decided" : undefined} testId="players-table">
        <TableBox minWidth={260} label="Players and how their pull went">
          <thead>
            <tr>
              <Th>Player</Th>
              {columns.failures ? <Th>Failures</Th> : null}
              {columns.damage ? (
                <Th right className={WIDE}>
                  Damage from failed mechanics
                </Th>
              ) : null}
              {columns.death ? <Th right>Death</Th> : null}
            </tr>
          </thead>
          {groups.map((g) => (
            <Group key={g.id} group={g} columns={columns} ranked={columns.failures} />
          ))}
        </TableBox>
        {columns.failures ? <Totals mechanics={mechanics} players={players} /> : null}
      </SectionCard>
    </div>
  );
}
