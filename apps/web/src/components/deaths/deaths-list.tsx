// apps/web/src/components/deaths/deaths-list.tsx
//
// The pull's deaths in three groups (before the collapse, the collapse, after the collapse), a row a death:
// time, player, killer, verdict and the served reason. Deaths to one killer in the same moment fold into one row,
// which opens to each with its own verdict; when they differ the folded row says so instead of picking one. Deaths
// after the pull was decided have no verdict, and the last group says why once. What was opened is kept (list-state.ts).
//
// Above the groups stands the pull's story in its own words (GET .../story); below them, what was there at deaths and
// decides no verdict, counted.

"use client";

import { ChevronRightIcon } from "lucide-react";
import { useEffect, useId, useRef } from "react";

import { usePull } from "@/components/pull/pull-context";
import { useFocusName } from "@/components/pull/focus-player";
import { RefChip } from "@/components/pull/ref-chip";
import { SectionCard } from "@/components/pull/section-card";
import { FOCUS_BAR, FocusNote } from "@/components/pull/focus-mark";
import { Notice } from "@/components/shared/notice";
import { SkeletonText } from "@/components/shared/skeletons";
import { TimeLink } from "@/components/shared/time-link";
import { usePullStory } from "@/components/summary/queries";
import { Records } from "@/components/summary/records";
import { Words } from "@/components/summary/words";
import { plural } from "@/lib/format";
import { cn } from "@/lib/utils";

import { listState, rememberOpened, useListState } from "./list-state";
import { countsLine, deathGroups, foldDeaths, sharedReason, verdictCounts, type DeathGroupRows } from "./logic";
import { DeathLink, Killer } from "./parts";
import type { DeathData, DeathsData } from "./queries";
import { VerdictChip } from "./verdict-chip";

/**
 * Time, who, killer, verdict, reason on one line. On a narrow card the verdict drops under the name, so a long name
 * keeps its room, and the killer and the reason take the whole width.
 */
const ROW =
  "grid grid-cols-[68px_minmax(0,1fr)] items-baseline gap-x-3 gap-y-1 px-1 py-2 text-[13px] " +
  "@[760px]:grid-cols-[84px_minmax(104px,150px)_minmax(120px,190px)_128px_minmax(0,1fr)]";
const TIME = "col-start-1 row-start-1";
const WHO = "col-start-2 row-start-1 min-w-0 font-medium";
const VERDICT = "col-start-2 row-start-2 @[760px]:col-start-4 @[760px]:row-start-1";
const KILLER = "col-span-2 row-start-3 min-w-0 @[760px]:col-span-1 @[760px]:col-start-3 @[760px]:row-start-1";
const REASON = "col-span-2 row-start-4 min-w-0 @[760px]:col-span-1 @[760px]:col-start-5 @[760px]:row-start-1";

interface RowProps {
  death: DeathData;
  pull: string;
  focused: string | null;
}

/** One death. After the wipe there is no verdict and no reason: the group has said why. */
function DeathRow({ death: d, pull, focused }: RowProps) {
  const mine = focused === d.player.name;
  return (
    <li
      data-death={d.ref}
      data-focus-player={mine || undefined}
      data-keep-clear="row"
      className={cn("border-t border-line", ROW, mine && FOCUS_BAR)}
    >
      <span className={TIME}>
        <TimeLink tMs={d.t_ms} evidenceRef={d.ref} />
      </span>
      <span className={WHO}>
        <DeathLink death={d} onClick={() => rememberOpened(pull, d.ref)} />
        {d.life > 1 ? <span className="ml-1 text-xs font-normal text-mut">again</span> : null}
        {mine ? <FocusNote /> : null}
      </span>
      <span className={KILLER}>
        <Killer death={d} />
      </span>
      <span className={VERDICT}>{d.verdict ? <VerdictChip verdict={d.verdict} /> : null}</span>
      <div className={cn(REASON, "leading-6")}>
        {d.verdict ? (
          <>
            <span data-testid="death-reason">
              <Words sentence={d.reason} />
            </span>
            <Records refs={d.reason.refs} className="ml-2 inline-flex align-middle" />
          </>
        ) : (
          <RefChip evidenceRef={d.ref} label="death" />
        )}
      </div>
    </li>
  );
}

/** Deaths to one killer in the same moment: what they share, and each of them when opened. */
function FoldedRow({ deaths, pull, focused, open, onToggle }: {
  deaths: DeathData[];
  pull: string;
  focused: string | null;
  open: boolean;
  onToggle: () => void;
}) {
  const first = deaths[0]!;
  const id = useId();
  const judged = first.verdict !== null;
  const counts = verdictCounts(deaths);
  const reason = judged ? sharedReason(deaths) : null;
  const mine = deaths.some((d) => d.player.name === focused);
  return (
    <li className="border-t border-line">
      <div
        data-fold={first.ref}
        data-focus-player={mine || undefined}
        data-keep-clear="row"
        className={cn(ROW, mine && FOCUS_BAR)}
      >
        <span className={TIME}>
          <TimeLink tMs={first.t_ms} evidenceRef={first.ref} />
        </span>
        <span className={WHO}>
          <button
            type="button"
            aria-expanded={open}
            aria-controls={open ? id : undefined}
            onClick={onToggle}
            className="inline-flex cursor-pointer items-center gap-1 rounded-sm text-left font-semibold text-ink hover:text-info"
          >
            <ChevronRightIcon className={cn("size-3.5 shrink-0", open && "rotate-90")} aria-hidden />
            {deaths.length} died together
          </button>
          {mine ? <FocusNote /> : null}
        </span>
        <span className={KILLER}>
          <Killer death={first} />
        </span>
        <span className={VERDICT} data-testid="fold-verdict">
          {!judged ? null : counts.length === 1 ? (
            <VerdictChip verdict={counts[0]!.verdict} />
          ) : (
            <span data-verdict="differ" className="inline-block rounded-sm border border-dashed border-mut px-2 py-0.5 text-xs whitespace-nowrap">
              Verdicts differ
            </span>
          )}
        </span>
        <span className={cn(REASON, "flex flex-col gap-1")}>
          {counts.length > 1 ? <span>{countsLine(counts)}</span> : null}
          {reason ? (
            <span>
              <Words sentence={reason} />
            </span>
          ) : null}
          <span className="leading-6">
            {deaths.map((d, i) => (
              <span key={d.ref}>
                {i > 0 ? ", " : null}
                <DeathLink death={d} onClick={() => rememberOpened(pull, d.ref)} />
              </span>
            ))}
          </span>
        </span>
      </div>
      {open ? (
        <ul id={id} aria-label={`The ${deaths.length} deaths`} className="m-0 ml-3 list-none border-l-2 border-line p-0 pl-2">
          {deaths.map((d) => (
            <DeathRow key={d.ref} death={d} pull={pull} focused={focused} />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

const total = (n: number) => plural(n, "death");

function Group({ group, foldMs, pull, focused, open, onToggle, shown, onShow }: {
  group: DeathGroupRows;
  foldMs: number;
  pull: string;
  focused: string | null;
  open: ReadonlySet<string>;
  onToggle: (ref: string) => void;
  /** The after-the-wipe group's fold; the others are always shown. */
  shown: boolean;
  onShow: (shown: boolean) => void;
}) {
  const after = group.id === "after";
  const counts = verdictCounts(group.deaths);
  const id = useId();
  const rows = foldDeaths(group.deaths, foldMs);
  return (
    <SectionCard
      title={group.title}
      note={counts.length ? `${total(group.deaths.length)}: ${countsLine(counts)}` : total(group.deaths.length)}
      testId={`deaths-${group.id}`}
      className="@container"
    >
      {after ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
          <button
            type="button"
            aria-expanded={shown}
            aria-controls={shown ? id : undefined}
            onClick={() => onShow(!shown)}
            className="inline-flex cursor-pointer items-center gap-1 rounded-sm font-semibold hover:text-info"
          >
            <ChevronRightIcon className={cn("size-3.5", shown && "rotate-90")} aria-hidden />
            {shown ? "Hide" : "Show"} {total(group.deaths.length)}
          </button>
          {/* The API's own reason, the same for every one of them: said here once. */}
          <span className="text-mut" data-testid="after-why">
            {group.deaths[0]!.reason.parts.map((p) => p.text).join("")} These get no verdict.
          </span>
        </div>
      ) : null}
      {!after || shown ? (
        <ul id={id} className="m-0 list-none p-0">
          {rows.map((deaths) =>
            deaths.length === 1 ? (
              <DeathRow key={deaths[0]!.ref} death={deaths[0]!} pull={pull} focused={focused} />
            ) : (
              <FoldedRow
                key={deaths[0]!.ref}
                deaths={deaths}
                pull={pull}
                focused={focused}
                open={open.has(deaths[0]!.ref)}
                onToggle={() => onToggle(deaths[0]!.ref)}
              />
            ),
          )}
        </ul>
      ) : null}
    </SectionCard>
  );
}

/** What was there at deaths and never decides a verdict: counted, and listed on each death's page. */
function Uncounted({ data }: { data: DeathsData }) {
  const c = data.counts;
  const lines = [
    [c.short_ready, "a short personal defensive ready"],
    [c.proc_only, "a defensive only a proc could have readied"],
    [c.externals_ready, "a defensive for another player ready in the raid"],
  ] as const;
  const listed = lines.filter(([n]) => n > 0);
  if (listed.length === 0 && c.none === 0) return null;
  return (
    <div className="flex flex-col gap-1 text-xs text-mut" data-testid="deaths-notes">
      {listed.length > 0 ? (
        <p className="m-0">
          Of {total(data.deaths.length)}, {listed.map(([n, what]) => `${n} had ${what}`).join(", ")}. None of these decides a
          verdict; each death&apos;s page lists them.
        </p>
      ) : null}
      {c.none > 0 ? <p className="m-0">No clear answer means the log can&apos;t settle it either way.</p> : null}
    </div>
  );
}

/** The pull's story, above its deaths. A heading stands in if it can't be read. */
function Headline() {
  const { code, fight } = usePull();
  const story = usePullStory(code, fight);
  if (story.isPending) return <SkeletonText lines={2} className="max-w-[640px]" />;
  if (!story.data) return <h2 className="m-0 font-display text-[26px] leading-[1.25] font-semibold">Deaths</h2>;
  return (
    <div className="flex flex-col gap-1" data-testid="deaths-headline">
      <h2 className="m-0 font-display text-[26px] leading-[1.25] font-semibold">
        <Words sentence={story.data.verdict} headline />
      </h2>
      {story.data.detail.length > 0 ? (
        <p className="m-0 text-[15px] text-mut">
          {story.data.detail.map((s, i) => (
            <span key={i}>
              {i > 0 ? " " : null}
              <Words sentence={s} />
            </span>
          ))}
        </p>
      ) : null}
    </div>
  );
}

/** The death opened from the list takes the focus again when the list comes back. */
function useRestoredFocus(pull: string) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const ref = listState(pull).opened;
    if (!ref || document.activeElement !== document.body) return;
    const link = box.current?.querySelector<HTMLElement>(`[data-death-ref="${ref}"]`);
    link?.focus({ preventScroll: true });
    link?.scrollIntoView?.({ block: "nearest" });
  }, [pull]);
  return box;
}

export function DeathsList({ data }: { data: DeathsData }) {
  const { code, fight, full } = usePull();
  const pull = `${code}/${fight}`;
  const state = useListState(pull);
  const focused = useFocusName(code);
  const box = useRestoredFocus(pull);
  const groups = deathGroups(data.deaths);
  return (
    <div ref={box} className="flex flex-col gap-4" data-testid="section-deaths">
      {data.has_encounter_file ? null : (
        <Notice boxed tone="warn">
          No rules for this boss yet, so no death can read Avoidable or Raid problem. Deaths, damage and the replay work
          from the log.
        </Notice>
      )}
      <Headline />
      {groups.length === 0 ? (
        <SectionCard title="Deaths" testId="deaths-none">
          <p className="m-0 text-[13px] text-mut">No one died on this pull.</p>
        </SectionCard>
      ) : (
        groups.map((group) => (
          <Group
            key={group.id}
            group={group}
            foldMs={data.limits.fold_ms}
            pull={pull}
            focused={focused}
            open={state.rows}
            onToggle={state.toggleRow}
            shown={group.id !== "after" || (state.after ?? full)}
            onShow={state.setAfter}
          />
        ))
      )}
      <Uncounted data={data} />
    </div>
  );
}
