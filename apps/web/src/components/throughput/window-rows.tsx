// apps/web/src/components/throughput/window-rows.tsx
//
// The pull's damage windows, one row each: when it hit, whether enough raid cooldowns were up, and what else was there.
// Those that killed someone come first, then those without enough up; the covered ones are folded, and so are the ones
// that hit once the pull was decided. A window's name opens its page (window-page.tsx). A cooldown that may have been
// back is a question under a muted "To check". The rows name spells and never who held one: the log can't show what a
// ready cooldown was kept for.

"use client";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { TabLink } from "@/components/pull/tab-link";
import { StatusBadge, type Status } from "@/components/shared/status-badge";
import { TimeLink } from "@/components/shared/time-link";
import { refsOf } from "@/components/summary/logic";
import { Records } from "@/components/summary/records";
import { sentenceText, Words } from "@/components/summary/words";
import { windowSubject } from "@/lib/pull-route";

import { Sentences } from "./answer";
import { Fold } from "./fold";
import { windowGroups, windowsTitle } from "./logic";
import type { DamageTakenData, DamageWindow } from "./queries";

/** A window's state as its badge, in the page's own words. */
export const STATE: Record<DamageWindow["state"], { status: Status; word: string }> = {
  covered: { status: "covered", word: "Covered" },
  after: { status: "came-after", word: "Came after" },
  uncovered: { status: "missed", word: "Not covered" },
};

export function StateBadge({ state }: { state: DamageWindow["state"] }) {
  return <StatusBadge status={STATE[state].status}>{STATE[state].word}</StatusBadge>;
}

/** Questions shown in a row before "n more to check". */
const ASKED = 2;

function WindowRow({ w }: { w: DamageWindow }) {
  const { code, fight } = usePull();
  const asked = w.state === "covered" ? [] : w.to_check.flatMap((c) => (c.question ? [c.question] : []));
  return (
    <li
      data-window={w.ref}
      data-state={w.state}
      className="grid grid-cols-[76px_minmax(0,1fr)] items-start gap-x-3 gap-y-1 border-t border-line py-2 text-sm sm:grid-cols-[76px_minmax(96px,auto)_104px_minmax(0,1fr)_auto]"
    >
      <span className="text-[13px] leading-6">
        <TimeLink tMs={w.t_ms} evidenceRef={w.ref} caption={w.row[0] ? sentenceText(w.row[0]) : null} />
      </span>
      <span className="leading-6 font-medium">
        <TabLink code={code} fight={fight} tab="throughput" subject={windowSubject(w.window_id, w.occurrence)} className="text-ink decoration-line">
          {w.name} #{w.occurrence}
        </TabLink>
      </span>
      <span className="col-start-2 leading-6 sm:col-start-3">
        <StateBadge state={w.state} />
      </span>
      <div className="col-start-2 min-w-0 leading-6 sm:col-start-4">
        <p className="m-0">
          <Sentences of={w.row} />
        </p>
        {asked.length > 0 ? (
          <p data-to-check={asked.length} className="m-0 text-[13px] text-mut [&_a]:text-mut">
            <span className="mr-1.5 rounded-sm border border-dashed border-mut px-1.5 text-xs font-medium">To check</span>
            {asked.slice(0, ASKED).map((q, i) => (
              <span key={i}>
                {i > 0 ? " " : null}
                <Words sentence={q} />
              </span>
            ))}
            {asked.length > ASKED ? ` ${asked.length - ASKED} more to check.` : null}
          </p>
        ) : null}
      </div>
      <Records refs={refsOf(w.row).length ? refsOf(w.row) : [w.ref]} className="col-start-2 max-w-60 self-start sm:col-start-5 sm:justify-end" />
    </li>
  );
}

function Rows({ windows }: { windows: readonly DamageWindow[] }) {
  return (
    <ul className="m-0 flex list-none flex-col p-0">
      {windows.map((w) => (
        <WindowRow key={w.ref} w={w} />
      ))}
    </ul>
  );
}

export function WindowsCard({ data }: { data: DamageTakenData }) {
  const { full } = usePull();
  if (data.windows.length === 0) return null;
  const { first, covered, afterWipe } = windowGroups(data.windows);
  const ready = first.some((w) => w.state !== "covered" && w.ready.length > 0);
  return (
    <SectionCard
      title={windowsTitle(data.windows)}
      note={ready ? "The log can't show what a ready cooldown was kept for" : undefined}
      testId="section-windows"
    >
      <Rows windows={first} />
      {covered.length > 0 ? (
        first.length > 0 ? (
          <Fold label={`${covered.length} covered`}>
            <Rows windows={covered} />
          </Fold>
        ) : (
          <Rows windows={covered} />
        )
      ) : null}
      {afterWipe.length > 0 ? (
        <Fold label={`${afterWipe.length} after the wipe`} startOpen={full}>
          <Rows windows={afterWipe} />
        </Fold>
      ) : null}
    </SectionCard>
  );
}
