// apps/web/src/components/deaths/death-page.tsx
//
// One death: who and when, its verdict, the served reason as the page's sentence with the records behind it, the three
// checks, the 10 seconds before it, and beside them the replay and who else the same thing hit. "All deaths",
// previous and next are links, so they work by keyboard and Back walks them.

"use client";

import { useEffect, useRef } from "react";

import { usePull } from "@/components/pull/pull-context";
import { TabLink } from "@/components/pull/tab-link";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { Records } from "@/components/summary/records";
import { Words } from "@/components/summary/words";
import { formatClock } from "@/lib/format";
import { usePullTimeline } from "@/lib/queries";

import { Checks } from "./checks";
import { OthersCard, ReplayCard } from "./death-aside";
import { HealthGraph } from "./health-graph";
import { rememberOpened } from "./list-state";
import { BEFORE_DEATH_MS, graphMarks } from "./logic";
import { DeathLink } from "./parts";
import { useDeathEvents, usePlayerHealth, type DeathData, type DeathsData } from "./queries";
import { VerdictChip } from "./verdict-chip";

const STEP = "rounded-sm border border-line bg-s1 px-3 py-1.5 text-[13px] no-underline hover:bg-s2";

function Nav({ deaths, at }: { deaths: readonly DeathData[]; at: number }) {
  const { code, fight } = usePull();
  const previous = deaths[at - 1];
  const next = deaths[at + 1];
  return (
    <nav aria-label="Deaths" className="flex flex-wrap items-center justify-between gap-2" data-testid="death-nav">
      <TabLink code={code} fight={fight} tab="deaths" className="text-[13px]" data-nav="all">
        <span aria-hidden>‹ </span>All deaths
      </TabLink>
      <span className="flex flex-wrap gap-2">
        {previous ? (
          <DeathLink death={previous} data-nav="previous" className={STEP}>
            <span className="sr-only">Previous death: </span>
            <span aria-hidden>‹ </span>
            {previous.player.name}, {formatClock(previous.t_ms)}
          </DeathLink>
        ) : null}
        {next ? (
          <DeathLink death={next} data-nav="next" className={STEP}>
            <span className="sr-only">Next death: </span>
            {next.player.name}, {formatClock(next.t_ms)}
            <span aria-hidden> ›</span>
          </DeathLink>
        ) : null}
      </span>
    </nav>
  );
}

export function DeathPage({ data, death: d }: { data: DeathsData; death: DeathData }) {
  const { code, fight } = usePull();
  const fromMs = Math.max(0, d.t_ms - BEFORE_DEATH_MS);
  const health = usePlayerHealth(code, fight, d.player.actor_id, fromMs, d.t_ms);
  const events = useDeathEvents(code, fight, d.player.actor_id, fromMs, d.t_ms);
  const presses = usePullTimeline(code, fight).data?.cooldowns ?? [];
  const marks = graphMarks(events.data ?? [], presses, d, d.player.name, data.limits.together_ms);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    rememberOpened(`${code}/${fight}`, d.ref);
    // Opened from a link that left the page with it: the sentence takes the focus, so the keyboard carries on here.
    if (document.activeElement === document.body) heading.current?.focus({ preventScroll: true });
  }, [code, fight, d.ref]);

  return (
    <div className="@container flex flex-col gap-3" data-testid="death-page" data-death={d.ref}>
      <Nav deaths={data.deaths} at={data.deaths.indexOf(d)} />
      <div className="grid items-start gap-4 @[940px]:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <p className="m-0 flex flex-wrap items-center gap-x-3 gap-y-1 text-[15px]" data-testid="death-who">
              <PlayerName name={d.player.name} code={code} />
              <TimeLink tMs={d.t_ms} evidenceRef={d.ref} />
              {d.verdict ? <VerdictChip verdict={d.verdict} /> : null}
              {d.life > 1 ? <span className="text-xs text-mut">Death after a resurrection</span> : null}
            </p>
            <h2
              ref={heading}
              tabIndex={-1}
              className="m-0 font-display text-[24px] leading-[1.3] font-semibold outline-none focus-visible:outline-2 focus-visible:outline-info"
              data-testid="death-reason-line"
            >
              <Words sentence={d.reason} headline />
            </h2>
            {d.verdict === "none" ? (
              <p className="m-0 text-[13px] text-mut">No clear answer means the log can&apos;t settle it either way.</p>
            ) : null}
            <Records refs={d.reason.refs} />
          </div>
          <Checks death={d} />
          <HealthGraph
            key={d.ref}
            code={code}
            player={d.player.name}
            health={{ data: health.data, isPending: health.isPending, error: health.error, refetch: () => void health.refetch() }}
            events={{ data: events.data, isPending: events.isPending, error: events.error, refetch: () => void events.refetch() }}
            marks={marks}
            deathMs={d.t_ms}
            lowPct={data.limits.low_pct}
          />
        </div>
        <div className="flex min-w-0 flex-col gap-3">
          <ReplayCard death={d} />
          <OthersCard death={d} deaths={data.deaths} rows={events.data} rowsPending={events.isPending} limits={data.limits} />
        </div>
      </div>
    </div>
  );
}
