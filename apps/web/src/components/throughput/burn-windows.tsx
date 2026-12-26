// apps/web/src/components/throughput/burn-windows.tsx
//
// Throughput, burn windows: how long each set of adds lived and which offensive cooldowns were around each window. The
// answer is the API's (`GET .../burn-windows`), counted and worded there; this page lays it out.
//
//   the sentence     the quickest and the longest set, or how often a window opened
//   the lengths      a bar per set that ends with its adds; one still up has no length
//   each window      when, how long, how many offensive casts were active, and what was kept back or cast before
//   on the pull      the windows, the raid buffs and the offensives on the timeline
//
// Nothing here grades a cooldown: through an optimal window one kept back is a question.

"use client";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard, TableBox, Th } from "@/components/pull/section-card";
import { TabLink } from "@/components/pull/tab-link";
import { AbilityName } from "@/components/shared/ability-name";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { TimelineSlice } from "@/components/timeline/slice";
import { spellIdOf } from "@/components/pull/names";
import { formatClockTenths } from "@/lib/format";
import { burnSubject } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import { lasted, measuredSet, noLength } from "./logic";
import { usePullBurnWindows, type BurnAnswer, type BurnCooldown, type BurnWindowsData } from "./queries";
import { ViewAnswer, ViewHead } from "./view-switch";

const BURN_ROWS = ["burn-windows", "raid-buffs", "offensives"] as const;
/** Cooldowns named in a row before "n more". */
const NAMED = 3;

/** "Venoms #4" where the pull has one kind of window, else its whole name. */
export function setLabel(w: BurnAnswer, all: readonly BurnAnswer[]): string {
  return new Set(all.map((x) => x.burn_id)).size === 1 ? `Set #${w.occurrence}` : `${w.name} #${w.occurrence}`;
}

/** A bar per window that ends with its adds, to one scale; `current` is the page's own. */
export function LifetimeBars({ windows, current = null }: { windows: readonly BurnAnswer[]; current?: string | null }) {
  const { code, fight } = usePull();
  const measured = windows.filter(measuredSet);
  const longest = Math.max(1, ...measured.map((w) => w.length_ms ?? w.end_ms - w.start_ms));
  return (
    <ul className="m-0 flex list-none flex-col gap-1.5 p-0 text-sm">
      {measured.map((w) => {
        const share = ((w.length_ms ?? w.end_ms - w.start_ms) / longest) * 100;
        const mine = w.ref === current;
        return (
          <li
            key={w.ref}
            data-set={w.occurrence}
            data-unfinished={w.unfinished ?? undefined}
            className="grid grid-cols-[minmax(64px,auto)_minmax(0,1fr)_minmax(56px,auto)] items-center gap-2"
          >
            <TabLink
              code={code}
              fight={fight}
              tab="throughput"
              subject={burnSubject(w.burn_id, w.occurrence)}
              aria-current={mine ? "page" : undefined}
              className={cn("text-ink decoration-line", mine && "font-semibold")}
            >
              {setLabel(w, windows)}
            </TabLink>
            <span aria-hidden className="flex h-3">
              <span
                className={cn(
                  "rounded-sm",
                  w.length_ms === null ? "border border-dashed border-mut" : mine ? "bg-acc" : "bg-mut/50",
                )}
                style={{ width: `${share}%` }}
              />
            </span>
            <span className={cn("text-right font-mono text-[13px]", w.length_ms === null && "font-sans text-mut")}>
              {w.length_ms !== null ? lasted(w.length_ms) : w.unfinished === "split" ? "Split in two" : "Still up"}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export function CooldownName({ c }: { c: BurnCooldown }) {
  const { code } = usePull();
  return (
    <span className="whitespace-nowrap">
      <PlayerName name={c.player} code={code} /> <AbilityName spellId={spellIdOf(c.spell_id)} name={c.name} />
    </span>
  );
}

function Named({ of: cooldowns, label }: { of: readonly BurnCooldown[]; label: string }) {
  if (!cooldowns.length) return null;
  const more = cooldowns.length - NAMED;
  return (
    <p className="m-0">
      <span className="text-mut">{label}: </span>
      {cooldowns.slice(0, NAMED).map((c, i) => (
        <span key={`${c.player}:${c.spell_id}`}>
          {i ? ", " : ""}
          <CooldownName c={c} />
        </span>
      ))}
      {more > 0 ? <span className="text-mut"> and {more} more</span> : null}
    </p>
  );
}

function Row({ w }: { w: BurnAnswer }) {
  const { code, fight } = usePull();
  const [kept, before] = [w.held, w.cast_before];
  return (
    <tr data-burn={w.ref} className="border-t border-line align-top">
      <td className="px-2 py-1.5 whitespace-nowrap">
        <TimeLink tMs={w.start_ms} evidenceRef={w.ref} caption={`${w.name} #${w.occurrence} opens`} />{" "}
        <TabLink
          code={code}
          fight={fight}
          tab="throughput"
          subject={burnSubject(w.burn_id, w.occurrence)}
          className="ml-1.5 font-medium text-ink decoration-line"
        >
          {w.name} #{w.occurrence}
        </TabLink>
        {w.after_wipe ? <span className="ml-1.5 text-xs text-mut">After the wipe</span> : null}
      </td>
      <td className="px-2 py-1.5 font-mono whitespace-nowrap">
        {formatClockTenths(w.start_ms)} to {formatClockTenths(w.end_ms)}
      </td>
      <td className="px-2 py-1.5 text-right whitespace-nowrap">
        {w.unfinished ? (
          <span className="text-mut">{noLength(w.unfinished)}</span>
        ) : (
          <span className="font-mono">{lasted(w.end_ms - w.start_ms)}</span>
        )}
      </td>
      <td className="px-2 py-1.5 text-right font-mono">{w.used.length}</td>
      <td className="px-2 py-1.5">
        <Named of={kept} label={w.stakes === "optimal" ? "Kept back, to check" : "Ready and not cast"} />
        <Named of={before} label="Cast before" />
        {kept.length || before.length ? null : <span className="text-mut">Nothing the log can show</span>}
      </td>
    </tr>
  );
}

function WindowsTable({ data }: { data: BurnWindowsData }) {
  // "Adds lived" only where every row is such a result; a column that mixes the two says how long each window lasted.
  const lived = data.windows.every(measuredSet);
  return (
    <SectionCard title="Each window" testId="section-burn-windows">
      <TableBox minWidth={720} label="Each burn window">
        <thead>
          <tr>
            <Th>Window</Th>
            <Th>Span</Th>
            <Th right>{lived ? "Adds lived" : "Lasted"}</Th>
            <Th right>Offensives active</Th>
            <Th>Around it</Th>
          </tr>
        </thead>
        <tbody>
          {data.windows.map((w) => (
            <Row key={w.ref} w={w} />
          ))}
        </tbody>
      </TableBox>
      <p className="m-0 text-xs text-mut">
        Whether a cooldown cast before a window could have waited is uncertain, so none is counted as kept back. A
        cooldown counts as a player&apos;s once they cast it in this pull, or when their talents are known.
      </p>
    </SectionCard>
  );
}

export function BurnWindowsPage() {
  const { code, fight } = usePull();
  const answer = usePullBurnWindows(code, fight);
  const data = answer.data;
  return (
    <>
      <ViewHead view="burns">
        <ViewAnswer
          data={data}
          error={answer.error}
          retry={() => void answer.refetch()}
          testId="burns-answer"
          busy="Working out the burn windows"
          failed="The burn windows couldn't be read"
        />
      </ViewHead>
      {data && data.windows.length > 0 ? (
        <>
          {data.windows.some(measuredSet) ? (
            <SectionCard title="How long each set lived" note="From its start to its last hit" testId="section-lifetimes">
              <LifetimeBars windows={data.windows} />
            </SectionCard>
          ) : null}
          <WindowsTable data={data} />
          <SectionCard title="On the pull" testId="section-burn-timeline">
            <TimelineSlice code={code} fight={fight} label="Burn windows" rows={BURN_ROWS} preset="damage" />
          </SectionCard>
        </>
      ) : null}
    </>
  );
}
