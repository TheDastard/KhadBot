// apps/web/src/components/replay/moments/key-list.tsx
//
// The Key list: the pull's key moments (key-moments.ts) in time order, each with its time, what it is, a line in the
// API's own words and its verdict as a word. A row selects its moment on the floor and opens no window. What didn't
// fit, and what came after the pull was decided, is counted under the list with the pages that have it.

"use client";

import { memo, useEffect, useRef, type ReactNode } from "react";

import { VerdictChip } from "@/components/deaths/verdict-chip";
import { countsLine, verdictCounts, type Verdict } from "@/components/deaths/logic";
import type { DeathData } from "@/components/deaths/queries";
import { usePlayersById, type KnownPlayer } from "@/components/mechanics/queries";
import type { Names } from "@/components/pull/names";
import { usePull } from "@/components/pull/pull-context";
import { TabLink } from "@/components/pull/tab-link";
import { PlayerName } from "@/components/shared/player-name";
import { SkeletonText } from "@/components/shared/skeletons";
import { StatusBadge } from "@/components/shared/status-badge";
import { refsOf } from "@/components/summary/logic";
import type { StoryData, StoryStep } from "@/components/summary/queries";
import { sentenceText } from "@/components/summary/words";
import { formatClock, pluralRounded } from "@/lib/format";
import { usePlayhead } from "@/lib/playhead";
import { parseRef } from "@/lib/refs";
import { cn } from "@/lib/utils";

import type { FailureMoment, KeyMoment, KeyMoments } from "./key-moments";
import { currentMoment, type PullTimelineData } from "./marks";
import { LIST_HEIGHT } from "../side-panel";

// ---------------------------------------------------------------------------
// Words
// ---------------------------------------------------------------------------

function stepTitle(step: StoryStep, names: Names): string {
  const { kind, id } = step.subject;
  const part = step.sentences.flatMap((s) => s.parts).find((p) => p.kind === kind && p.id === id);
  if (part) return part.text;
  if (kind === "mechanic" && id) return names.mechanic(id);
  if (kind === "window" && id) return names.window(id);
  if (kind === "moment") return "Close call";
  return pluralRounded(refsOf(step.sentences).filter((r) => parseRef(r)?.kind === "death").length, "death");
}

/** What a key moment is, in a few words; a single death's is its player's name and "died". */
export function keyTitle(m: KeyMoment, names: Names): string {
  if (m.kind === "failure") return m.mechanic.name;
  if (m.deaths.length === 1) return `${m.deaths[0]!.player.name} died`;
  return m.kind === "death" ? pluralRounded(m.deaths.length, "death") : stepTitle(m.step, names);
}

/** The players whose failures stand out in it. */
export function whoFailed(m: FailureMoment, player: (id: number) => KnownPlayer): KnownPlayer[] {
  return m.time.players.flatMap((p) => (p.reason !== null && p.actor_id !== null ? [player(p.actor_id)] : []));
}

const NAMED = 3;

/** "Ann, Bo, Cy and 2 more" */
export function namesLine(names: readonly string[]): string {
  const more = names.length - NAMED;
  return more > 0 ? `${names.slice(0, NAMED).join(", ")} and ${more} more` : names.join(", ");
}

function keyLine(m: KeyMoment, player: (id: number) => KnownPlayer): string {
  switch (m.kind) {
    case "step":
      return sentenceText(m.step.sentences[0]!);
    case "failure":
      return namesLine(whoFailed(m, player).map((p) => p.name)) || "The log charges no one.";
    case "death": {
      const killer = m.deaths[0]!.killer_name;
      if (m.deaths.length === 1) return killer === null ? "" : `To ${killer}`;
      const who = namesLine(m.deaths.map((d) => d.player.name));
      return killer === null ? who : `To ${killer}: ${who}`;
    }
  }
}

/** The verdict every one of the deaths got; null when they differ. */
function sharedVerdict(deaths: readonly DeathData[]): Verdict | null {
  const counts = verdictCounts(deaths);
  return counts.length === 1 ? counts[0]!.verdict : null;
}

/** A moment's verdict as a badge: of its deaths, its damage window or its failure. Null when it has none. */
export function KeyBadge({ moment: m, timeline, sure }: { moment: KeyMoment; timeline: PullTimelineData; sure: boolean }) {
  if (m.kind === "failure") return <StatusBadge status="failed" />;
  if (m.kind === "step" && m.step.group === "cause") {
    return <StatusBadge status="failed">{sure ? "Cause" : "Probable cause"}</StatusBadge>;
  }
  const window = m.kind === "step" ? timeline.windows.find((w) => w.ref === m.ref) : undefined;
  if (window) {
    return window.covered ? <StatusBadge status="covered" /> : <StatusBadge status="missed">Not covered</StatusBadge>;
  }
  const verdict = sharedVerdict(m.deaths);
  return verdict && <VerdictChip verdict={verdict} />;
}

/** The verdicts of a row whose deaths got different ones: "2 raid problem, 1 to check". */
export function mixedVerdicts(deaths: readonly DeathData[]): string | null {
  return deaths.length > 1 && !sharedVerdict(deaths) ? countsLine(verdictCounts(deaths)) : null;
}

// ---------------------------------------------------------------------------
// The list
// ---------------------------------------------------------------------------

export interface KeyListProps {
  keys: KeyMoments;
  story: StoryData | undefined;
  timeline: PullTimelineData;
  chosen: KeyMoment | null;
  onChoose: (moment: KeyMoment) => void;
  /** Some of what the list is made of is still being read. */
  loading: boolean;
  /** What couldn't be read, in the reader's words ("the pull's story"). */
  missing: readonly string[];
}

/** Memoized: the replay around it renders for things that change nothing here. */
export const KeyList = memo(function KeyList({ keys, story, timeline, chosen, onChoose, loading, missing }: KeyListProps) {
  const { code, names } = usePull();
  const player = usePlayersById(code);
  const current = currentMoment(keys.moments, usePlayhead(250) ?? 0);
  // The chosen row stays in view in the list: previous and next, or a link, can choose one scrolled away. Only the list
  // scrolls, never the page.
  const list = useRef<HTMLUListElement>(null);
  const chosenId = chosen?.id;
  useEffect(() => {
    const box = list.current;
    const row = chosenId && box?.querySelector('[aria-pressed="true"]');
    if (!box || !row) return;
    const [outer, inner] = [box.getBoundingClientRect(), row.getBoundingClientRect()];
    if (inner.top < outer.top) box.scrollTop -= outer.top - inner.top;
    else if (inner.bottom > outer.bottom) box.scrollTop += inner.bottom - outer.bottom;
  }, [chosenId, loading]);
  if (loading) {
    return (
      <div role="status" aria-busy="true" aria-label="Reading the key moments" className="px-4 py-3">
        <SkeletonText lines={6} />
      </div>
    );
  }
  return (
    <>
      {missing.length > 0 ? (
        <p role="alert" className="m-0 px-4 pt-3 text-[13px] text-warn">
          Some key moments may be missing: {missing.join(" and ")} couldn&apos;t be read.
        </p>
      ) : null}
      {keys.moments.length === 0 ? (
        <p className="m-0 px-4 py-3 text-[13px] text-mut">
          {missing.length > 0 ? "None to show." : "No key moments on this pull."}
        </p>
      ) : (
        <ul
          ref={list}
          className={cn("m-0 flex-1 list-none overflow-auto p-1.5", LIST_HEIGHT)}
          aria-label="Key moments"
          data-testid="replay-moments"
        >
          {keys.moments.map((m) => (
            <KeyRow
              key={m.id}
              moment={m}
              current={current?.id === m.id}
              chosen={chosen?.id === m.id}
              code={code}
              names={names}
              player={player}
              timeline={timeline}
              sure={story?.sure ?? false}
              onChoose={onChoose}
            />
          ))}
        </ul>
      )}
      <LeftOut keys={keys} />
    </>
  );
});

/** One moment of the list. Memoized: a choice or the playhead changes two rows, not all of them. */
const KeyRow = memo(function KeyRow({
  moment: m,
  current,
  chosen,
  code,
  names,
  player,
  timeline,
  sure,
  onChoose,
}: {
  moment: KeyMoment;
  current: boolean;
  chosen: boolean;
  code: string;
  names: Names;
  player: (id: number) => KnownPlayer;
  timeline: PullTimelineData;
  sure: boolean;
  onChoose: (moment: KeyMoment) => void;
}) {
  const one = m.kind === "death" && m.deaths.length === 1 ? m.deaths[0]! : null;
  const line = keyLine(m, player);
  const mixed = m.kind === "failure" ? null : mixedVerdicts(m.deaths);
  return (
    <li>
      <button
        type="button"
        data-key={m.id}
        aria-current={current ? "true" : undefined}
        aria-pressed={chosen}
        onClick={() => onChoose(m)}
        className={cn(
          "grid w-full grid-cols-[38px_minmax(0,1fr)_auto] gap-x-2 gap-y-0.5 rounded-sm px-2.5 py-2 text-left text-[13px] hover:bg-s2",
          current && "bg-s2",
          chosen && "bg-s2 shadow-[inset_3px_0_0_var(--acc)]",
        )}
      >
        <span className="pt-px font-mono text-xs text-mut">{formatClock(m.tMs)}</span>
        <span className="min-w-0 font-semibold break-words">
          {one ? (
            <>
              <PlayerName name={one.player.name} code={code} className="font-semibold" /> died
            </>
          ) : (
            keyTitle(m, names)
          )}
        </span>
        <span className="text-right">
          <KeyBadge moment={m} timeline={timeline} sure={sure} />
        </span>
        {line ? <span className="col-span-2 col-start-2 line-clamp-2 text-xs text-mut">{line}</span> : null}
        {mixed ? <span className="col-span-2 col-start-2 text-xs text-mut">{mixed}</span> : null}
      </button>
    </li>
  );
});

/** Where the rest is: the moments that didn't fit, and what came after the pull was decided. */
function LeftOut({ keys: { left, after } }: { keys: KeyMoments }) {
  const { code, fight } = usePull();
  const more = left.deaths + left.failures;
  const link = (tab: "deaths" | "mechanics", text: string) => (
    <TabLink code={code} fight={fight} tab={tab}>
      {text}
    </TabLink>
  );
  const both = (deaths: ReactNode, failures: ReactNode) => (
    <>
      {deaths}
      {deaths && failures ? " and " : null}
      {failures}
    </>
  );
  if (more + after.deaths + after.failures === 0) return null;
  return (
    <div className="flex flex-col gap-1 border-t border-line px-4 py-2 text-xs text-mut" data-testid="key-left-out">
      {more > 0 ? (
        <p className="m-0" data-left={more}>
          {pluralRounded(more, "more moment")} {more === 1 ? "qualifies" : "qualify"}:{" "}
          {both(
            left.deaths > 0 && <>{left.deaths} of deaths, on {link("deaths", "Deaths")}</>,
            left.failures > 0 && <>{left.failures} of failures, on {link("mechanics", "Mechanics")}</>,
          )}
          .
        </p>
      ) : null}
      {after.deaths + after.failures > 0 ? (
        <p className="m-0" data-after={after.deaths + after.failures}>
          Not counted, from after the pull was decided:{" "}
          {both(
            after.deaths > 0 && link("deaths", pluralRounded(after.deaths, "death")),
            after.failures > 0 && link("mechanics", pluralRounded(after.failures, "failure")),
          )}
          .
        </p>
      ) : null}
    </div>
  );
}
