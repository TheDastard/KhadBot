// apps/web/src/components/summary/against.tsx
//
// This pull beside the last one and the night's best wipe (resets left out), from the report's pull list; and on a
// kill, what went wrong on the wipes and never on it. A pull whose cause isn't worked out says so: only an answer of
// the story's own reads "No clear cause".

"use client";

import Link from "next/link";
import { useMemo, type ReactNode } from "react";

import { causeWords, endedLine } from "@/components/pull/cause";
import { usePull } from "@/components/pull/pull-context";
import type { ReportDetailData } from "@/components/pull/queries";
import { SectionCard } from "@/components/pull/section-card";
import { TabLink } from "@/components/pull/tab-link";
import { withSearch } from "@/components/pull/tab-navigation";
import { FightPct } from "@/components/shared/fight-pct";
import { TimeLink } from "@/components/shared/time-link";
import { useFocusCarried } from "@/lib/focus";
import { formatClock, formatClockTenths, pluralWord } from "@/lib/format";
import { pullTabPath } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import { wipesText } from "./changes";
import { cleanOnKill, hasPull, otherPulls } from "./logic";
import type { BossMechanicsData, StoryData } from "./queries";

type PullSummary = ReportDetailData["groups"][number]["pulls"][number];

const LINK = "text-info underline decoration-transparent underline-offset-2 hover:decoration-current";

/** The first death: this pull's opens the pop-up replay; another's opens that pull's Replay at it. */
function FirstDeath({ pull, here }: { pull: PullSummary; here: boolean }) {
  const { code } = usePull();
  const carried = useFocusCarried();
  const death = pull.first_death;
  if (!death) return "Nobody died";
  if (here) return <TimeLink tMs={death.t_ms} evidenceRef={death.ref} />;
  const search = new URLSearchParams(carried);
  search.set("t", String(death.t_ms));
  const time = formatClockTenths(death.t_ms);
  return (
    <Link
      href={withSearch(pullTabPath(code, pull.fight, "replay"), search.toString())}
      prefetch={false}
      aria-label={`${time}, show on ${pull.label}'s replay`}
      title={`Show this moment on ${pull.label}'s replay`}
      className="inline-flex items-center gap-1 font-mono text-inherit no-underline hover:bg-infot"
    >
      <svg width="7" height="8" viewBox="0 0 7 8" aria-hidden className="shrink-0 fill-info">
        <path d="M0 0v8l7-4z" />
      </svg>
      {time}
    </Link>
  );
}

export function AgainstCard({ story }: { story: StoryData }) {
  const { code, fight, group } = usePull();
  const carried = useFocusCarried();
  const pulls = useMemo(() => group?.pulls ?? [], [group]);
  const { last, best } = useMemo(() => otherPulls(pulls, fight), [pulls, fight]);
  const here = pulls.find((p) => p.fight === fight);
  if (!here) return null;
  const columns: { name: string; pull: PullSummary }[] = [];
  if (last) columns.push({ name: last === best ? "Last and best" : "Last", pull: last });
  if (best && best !== last && best !== here) columns.push({ name: "Best", pull: best });
  columns.push({ name: best === here ? "This, the best" : "This", pull: here });
  const row = (label: string, cell: (p: PullSummary) => ReactNode) => (
    <tr className="border-t border-line align-top">
      <th scope="row" className="py-2 pr-2 pl-2 text-left font-normal text-mut">
        {label}
      </th>
      {columns.map(({ pull }) => (
        <td key={pull.fight} className="py-2 pr-2 break-words">
          {cell(pull)}
        </td>
      ))}
    </tr>
  );
  return (
    <SectionCard title="Against other pulls" testId="summary-against">
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[13px]">
          <thead>
            <tr>
              <td className="w-20" />
              {columns.map(({ name, pull }) => (
                <th key={pull.fight} scope="col" className={cn("py-1.5 pr-2 text-left text-xs font-semibold", pull !== here && "text-mut")}>
                  {name},{" "}
                  {pull === here ? (
                    pull.label
                  ) : (
                    <Link href={withSearch(pullTabPath(code, pull.fight, "summary"), carried)} prefetch={false} className={LINK}>
                      {pull.label}
                    </Link>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {row("Left", (p) =>
              p.boss_pct === null ? "Unknown" : <FightPct pct={p.boss_pct} kill={p.outcome === "kill"} />,
            )}
            {row("Length", (p) => formatClock(p.duration_ms))}
            {row("Lost to", (p) => {
              // This pull's own answer is the story on this page, which is always current.
              if (p === here) return <span data-lost-to="this">{causeWords(story)}</span>;
              const ended = p.outcome === "kill" ? null : endedLine(p);
              return ended ? (
                <span title={ended.why} className={cn(ended.state !== "known" && "text-mut")}>
                  {ended.text}
                </span>
              ) : (
                "Nothing"
              );
            })}
            {row("First death", (p) => (
              <FirstDeath pull={p} here={p === here} />
            ))}
          </tbody>
        </table>
      </div>
      {columns.length === 1 ? <p className="m-0 px-2 text-[13px] text-mut">No earlier pull or better wipe to compare with.</p> : null}
    </SectionCard>
  );
}

/** Rows before the fold. */
const SHOWN = 3;

export function CleanOnKillCard({ night, failed }: { night: BossMechanicsData | undefined; failed: boolean }) {
  const { code, fight, names } = usePull();
  const rows = useMemo(() => (night ? cleanOnKill(night, fight) : []), [night, fight]);
  const wipes = night?.pulls.filter((p) => p.outcome === "wipe") ?? [];
  const line = (r: (typeof rows)[number]) => (
    <li key={r.id} className="border-t border-line px-2 py-2.5 text-[13px]" data-clean={r.id}>
      <TabLink code={code} fight={fight} tab="mechanics" subject={r.id} className="text-[15px] font-semibold text-ink decoration-line">
        {names.mechanic(r.id)}
      </TabLink>
      <p className="m-0 text-mut">Never went wrong here. It did on {wipesText(r)}.</p>
    </li>
  );
  let empty = "Nothing: every mechanic that went wrong on a wipe went wrong here too.";
  if (failed) empty = "The night's mechanics couldn't be read.";
  else if (!night) empty = "Reading the night's mechanics…";
  else if (wipes.length === 0) empty = "There was no wipe to compare with.";
  else if (night.mechanics.length === 0) empty = "KhadBot has no rules for this boss yet, so it can't compare mechanics.";
  else if (!hasPull(night, fight)) empty = "This pull's mechanics aren't worked out yet.";
  else if (!wipes.some((p) => p.state === "ready")) empty = "The wipes' mechanics aren't worked out yet.";
  return (
    <SectionCard title="What the kill did that the wipes didn't" testId="summary-clean">
      {rows.length === 0 ? (
        <p className="m-0 px-2 text-[13px] text-mut">{empty}</p>
      ) : (
        <>
          <ul className="m-0 list-none p-0">{rows.slice(0, SHOWN).map(line)}</ul>
          {rows.length > SHOWN ? (
            <details className="px-2 text-[13px]">
              <summary className="cursor-pointer text-mut">
                {rows.length - SHOWN} more {pluralWord(rows.length - SHOWN, "mechanic")}
              </summary>
              <ul className="m-0 -mx-2 list-none p-0">{rows.slice(SHOWN).map(line)}</ul>
            </details>
          ) : null}
        </>
      )}
    </SectionCard>
  );
}
