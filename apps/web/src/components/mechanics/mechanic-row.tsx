// apps/web/src/components/mechanics/mechanic-row.tsx
//
// One mechanic that stands out: what it did in the API's words, a cell for each time it came up, who failed it most
// and how the last pulls went. Its name opens its page, a cell its moment in the pop-up replay.

"use client";

import type { ReactNode } from "react";

import { openMoment } from "@/components/panel/open-request";
import { usePull } from "@/components/pull/pull-context";
import { RefChip } from "@/components/pull/ref-chip";
import { FOCUS_BAR, FocusNote } from "@/components/pull/focus-mark";
import { TabLink } from "@/components/pull/tab-link";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { MechanicIcon, MechanicTooltip } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import type { BossMechanicsData } from "@/components/summary/queries";
import { sentenceText, Words } from "@/components/summary/words";
import { useFocusFollow } from "@/lib/focus";
import { pluralWord } from "@/lib/format";
import { buildRef } from "@/lib/refs";
import { cn } from "@/lib/utils";

import { failuresAt, lastPulls, pullMarkLabel, timeLabel } from "./logic";
import { MarkCell } from "./mark-cell";
import { usePlayersById, type PullMechanic } from "./queries";

/** Cells before the rest are counted; the mechanic's page has them all. */
const CELLS = 15;
const PLAYERS = 3;

/** The columns, one under another when the card is narrow. */
export const COLUMNS =
  "grid grid-cols-1 gap-x-5 gap-y-2.5 @[860px]:grid-cols-[minmax(0,1fr)_132px_168px_136px_84px]";

/** A column's cell, its heading said again where the columns are stacked. */
function Column({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="m-0 mb-1 text-xs text-mut @[860px]:sr-only">{title}</p>
      {children}
    </div>
  );
}

function TimeCells({ mechanic: m }: { mechanic: PullMechanic }) {
  const { code, fight } = usePull();
  const follow = useFocusFollow();
  const caption = m.text.map(sentenceText).join(" ") || null;
  const more = m.occurrences.length - CELLS;
  return (
    <div className="flex flex-wrap items-center gap-1">
      {m.occurrences.slice(0, CELLS).map((o) => (
        <button
          key={o.n}
          type="button"
          aria-label={`${timeLabel(o, m)}, show on the replay`}
          title={timeLabel(o, m)}
          onClick={() => openMoment({ tMs: o.t_ms, ref: o.ref, caption })}
          className="flex cursor-pointer rounded-sm hover:outline-2 hover:outline-offset-1 hover:outline-info"
        >
          <MarkCell
            mark={o.outcome}
            failures={failuresAt(o)}
            afterWipe={o.after_wipe}
            mine={follow !== null && o.players.some((p) => p.actor_id === follow && p.failures > 0)}
          />
        </button>
      ))}
      {more > 0 ? (
        <TabLink code={code} fight={fight} tab="mechanics" subject={m.mechanic_id} className="px-1 text-xs">
          {more} more<span className="sr-only"> times, on its page</span>
        </TabLink>
      ) : null}
    </div>
  );
}

function Who({ mechanic: m }: { mechanic: PullMechanic }) {
  const { code, fight } = usePull();
  const player = usePlayersById(code);
  const follow = useFocusFollow();
  if (!m.charges) return <span className="text-[13px] text-mut">No one can be charged</span>;
  const top = m.players.slice(0, PLAYERS);
  const mine = m.players.find((p) => p.actor_id === follow);
  const shown = mine && !top.includes(mine) ? [...top, mine] : top;
  const more = m.players.length - shown.length;
  return (
    <ul className="m-0 flex list-none flex-col gap-0.5 p-0 text-[13px]">
      {shown.map((p) => {
        const { name, playerClass } = player(p.actor_id);
        return (
          <li key={p.actor_id} className="flex min-w-0 items-baseline gap-2">
            <PlayerName name={name} playerClass={playerClass} className="truncate" />
            {p === mine ? <FocusNote /> : null}
            <span className="whitespace-nowrap text-mut">
              {p.chances === null ? p.failures : `${p.occurrences} of ${p.chances}`}
            </span>
          </li>
        );
      })}
      {more > 0 ? (
        <li>
          <TabLink code={code} fight={fight} tab="mechanics" subject={m.mechanic_id} className="text-xs">
            {more} more<span className="sr-only"> {pluralWord(more, "player")}, on its page</span>
          </TabLink>
        </li>
      ) : null}
    </ul>
  );
}

/** `night`: undefined while it is read, null when it couldn't be. */
function LastPulls({ mechanic: m, night }: { mechanic: PullMechanic; night: BossMechanicsData | null | undefined }) {
  const { fight } = usePull();
  if (!night) return <span className="text-[13px] text-mut">{night === null ? "Couldn’t be read" : "Reading…"}</span>;
  return (
    <ul className="m-0 flex list-none gap-1 p-0">
      {lastPulls(night, m.mechanic_id, fight).map((p) => (
        <li key={p.fight} title={pullMarkLabel(p)} className="flex flex-col items-center gap-0.5">
          <MarkCell mark={p.mark} failures={p.failures} />
          <span aria-hidden className={cn("font-mono text-[10px]", p.fight === fight ? "text-ink" : "text-mut")}>
            {p.label}
          </span>
          <span className="sr-only">{pullMarkLabel(p)}</span>
        </li>
      ))}
    </ul>
  );
}

export function MechanicRow({
  mechanic: m,
  night,
}: {
  mechanic: PullMechanic;
  night: BossMechanicsData | null | undefined;
}) {
  const { code, fight, names } = usePull();
  const follow = useFocusFollow();
  const mine = follow !== null && m.players.some((p) => p.actor_id === follow);
  const facts = names.mechanicFacts(m.mechanic_id);
  return (
    <li
      data-mechanic={m.mechanic_id}
      data-keep-clear="row"
      data-focus-player={mine || undefined}
      className={cn(COLUMNS, "border-t border-line px-3 py-3", mine && FOCUS_BAR)}
    >
      <div className="min-w-0">
        <p className="m-0 flex flex-wrap items-center gap-x-1.5">
          <MechanicIcon facts={facts} />
          <MechanicTooltip facts={facts}>
            <TabLink
              code={code}
              fight={fight}
              tab="mechanics"
              subject={m.mechanic_id}
              className="inline-flex min-h-6 items-center text-[15px] font-semibold text-ink decoration-line hover:decoration-info"
            >
              {m.name}
            </TabLink>
          </MechanicTooltip>
          <UnverifiedTag verified={names.mechanicVerified(m.mechanic_id)} />
        </p>
        <p className="m-0 mt-0.5 text-[13px]">
          {m.text.map((s, i) => (
            <span key={i}>
              {i > 0 ? " " : null}
              <Words sentence={s} />
            </span>
          ))}
        </p>
      </div>
      <Column title="Each time it came up">
        <TimeCells mechanic={m} />
      </Column>
      <Column title="Who failed it">
        <Who mechanic={m} />
      </Column>
      <Column title="Last pulls">
        <LastPulls mechanic={m} night={night} />
      </Column>
      <div className="@[860px]:text-right">
        <RefChip
          evidenceRef={buildRef({ kind: "mech", report: code, fight, key: m.mechanic_id })}
          label="mech"
          mechanic={facts}
        />
      </div>
    </li>
  );
}
