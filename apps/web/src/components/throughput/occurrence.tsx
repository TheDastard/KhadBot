// apps/web/src/components/throughput/occurrence.tsx
//
// What the pages of one occurrence (a hit of a damage window, a set of a burn window) share: the row back to their list
// and to the occurrences either side, and the card that sets one beside the same one on another pull, the kill or the
// night's best wipe.

"use client";

import Link from "next/link";
import { useMemo, type ReactNode } from "react";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { TabLink } from "@/components/pull/tab-link";
import { withSearch } from "@/components/pull/tab-navigation";
import type { Sentence } from "@/components/summary/queries";
import { sentenceText } from "@/components/summary/words";
import { useFocusCarried } from "@/lib/focus";
import { pullTabPath } from "@/lib/pull-route";

import { sameWindowPull } from "./logic";

const NAV = "rounded-sm border border-line px-3 py-1.5 text-[13px] text-ink no-underline hover:bg-s2";

export function OccurrenceNav<T extends { name: string; occurrence: number }>({ label, allText, allSubject = null, previous, next, subjectOf }: {
  label: string;
  /** The link back to the list, and the list's subject of the Throughput tab. */
  allText: string;
  allSubject?: string | null;
  previous: T | undefined;
  next: T | undefined;
  subjectOf: (x: T) => string;
}) {
  const { code, fight } = usePull();
  const to = (x: T, text: string) => (
    <TabLink code={code} fight={fight} tab="throughput" subject={subjectOf(x)} className={NAV}>
      {text}
    </TabLink>
  );
  return (
    <nav aria-label={label} className="flex flex-wrap items-center justify-between gap-2">
      <TabLink code={code} fight={fight} tab="throughput" subject={allSubject} className="text-sm">
        {allText}
      </TabLink>
      <span className="flex gap-2">
        {previous ? to(previous, `‹ ${previous.name} #${previous.occurrence}`) : null}
        {next ? to(next, `${next.name} #${next.occurrence} ›`) : null}
      </span>
    </nav>
  );
}

/** The pull an occurrence is set beside (`sameWindowPull`); null where there is none. */
export function useOtherPull() {
  const { fight, group } = usePull();
  return useMemo(() => sameWindowPull(group?.pulls ?? [], fight), [group, fight]);
}

export function ElsewhereCard({ name, pull, same, subject, testId, badge }: {
  /** The occurrence: "Venoms #2". */
  name: string;
  pull: NonNullable<ReturnType<typeof useOtherPull>>;
  /** What that pull's answer says of it. */
  same: { answer: Sentence; detail: readonly Sentence[] };
  /** Its page's subject of the Throughput tab. */
  subject: string;
  testId: string;
  badge?: ReactNode;
}) {
  const { code } = usePull();
  const carried = useFocusCarried();
  const on = pull.outcome === "kill" ? "the kill" : "the night's best wipe";
  return (
    <SectionCard title={`${name} on ${on}`} note={pull.label} testId={testId}>
      <div className="flex flex-col items-start gap-2 border-t border-line pt-2 text-sm">
        {badge}
        {/* In plain words: its names and times belong to the other pull. */}
        <p className="m-0">{[same.answer, ...same.detail].map(sentenceText).join(" ")}</p>
        <Link
          href={withSearch(pullTabPath(code, pull.fight, "throughput", subject), carried)}
          prefetch={false}
          className="text-info underline-offset-2 hover:underline"
        >
          Open it on {pull.label}
        </Link>
      </div>
    </SectionCard>
  );
}
