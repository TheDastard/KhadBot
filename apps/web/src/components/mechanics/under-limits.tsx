// apps/web/src/components/mechanics/under-limits.tsx
//
// What the list leaves out, said before the list itself: how many failures stand out, how many more there were and
// which mechanic has most of them, in the API's words. One press shows every one of them by mechanic, player and time,
// another what the limits are, and a third those from after the pull was decided (the pull's own switch).

"use client";

import { ChevronDownIcon } from "lucide-react";
import { useId, useMemo, useState, type ReactNode } from "react";

import { usePull } from "@/components/pull/pull-context";
import { TabLink } from "@/components/pull/tab-link";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { Words } from "@/components/summary/words";
import { useFocusActions } from "@/lib/focus";
import { pluralRounded } from "@/lib/format";
import { cn } from "@/lib/utils";

import { afterWipe, underLimits, type LeftOut } from "./logic";
import type { PullMechanicsData } from "./queries";
import { FailedByList } from "./who-failed";

function Toggle(props: { open: boolean; onClick: () => void; controls: string; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-expanded={props.open}
      aria-controls={props.open ? props.controls : undefined}
      onClick={props.onClick}
      className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-sm border border-line bg-s1 px-2.5 text-[13px] font-medium text-ink hover:border-info"
    >
      {props.children}
      <ChevronDownIcon
        aria-hidden
        className={cn("size-3.5 text-mut transition-transform motion-reduce:transition-none", props.open && "rotate-180")}
      />
    </button>
  );
}

function Listing({ id, testId, title, note, rows }: { id: string; testId: string; title: string; note: string; rows: readonly LeftOut[] }) {
  const { code, fight, names } = usePull();
  return (
    <section
      id={id}
      aria-label={title}
      data-testid={testId}
      className="@container rounded-sm border border-line bg-s1 px-4 pt-3 pb-1"
    >
      <h3 className="m-0 text-[13px] font-semibold">{title}</h3>
      <p className="m-0 text-[13px] text-mut">{note}</p>
      <ul className="m-0 mt-2 list-none p-0">
        {rows.map(({ mechanic, failures, by }) => {
          const players = by.filter((p) => p.actorId !== null).length;
          return (
            <li key={mechanic.mechanic_id} data-left-out={mechanic.mechanic_id} className="border-t border-line py-2.5">
              <p className="m-0 mb-1 text-[13px]">
                <TabLink
                  code={code}
                  fight={fight}
                  tab="mechanics"
                  subject={mechanic.mechanic_id}
                  className="font-semibold text-ink decoration-line hover:decoration-info"
                >
                  {mechanic.name}
                </TabLink>
                <UnverifiedTag verified={names.mechanicVerified(mechanic.mechanic_id)} />
                <span className="pl-2 text-mut">
                  {pluralRounded(failures, "failure")}
                  {players ? ` by ${pluralRounded(players, "player")}` : ""}
                </span>
              </p>
              <FailedByList by={by} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function UnderLimits({ data }: { data: PullMechanicsData }) {
  const { full } = usePull();
  const { setFull } = useFocusActions();
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState(false);
  const id = useId();
  const left = useMemo(() => underLimits(data.mechanics), [data]);
  const late = useMemo(() => afterWipe(data.mechanics), [data]);
  const { under, after_wipe: after } = data.counts;
  return (
    <div className="flex flex-col gap-2.5" data-testid="under-limits" data-under={under}>
      <p className="m-0 text-[15px] text-mut">
        <Words sentence={data.summary} />
        {data.largest_under ? (
          <>
            {" "}
            <Words sentence={data.largest_under} />
          </>
        ) : null}
      </p>
      <div className="flex flex-wrap gap-2">
        {under > 0 ? (
          <Toggle open={open} onClick={() => setOpen(!open)} controls={`${id}-under`}>
            {open ? "Hide" : "Show"} {under === 1 ? "the one" : `the ${under}`} under the limits
          </Toggle>
        ) : null}
        {after > 0 ? (
          <Toggle open={full} onClick={() => setFull(!full)} controls={`${id}-after`}>
            {after} more came after the wipe
          </Toggle>
        ) : null}
        <Toggle open={asked} onClick={() => setAsked(!asked)} controls={`${id}-limits`}>
          What are the limits?
        </Toggle>
      </div>
      {asked ? (
        <div id={`${id}-limits`} className="rounded-sm border border-line bg-s1 px-4 py-3 text-[13px]">
          <p className="m-0 font-semibold">A failure stands out when one of these is true</p>
          <ul className="m-0 mt-1 flex list-disc flex-col gap-1 pl-5">
            {data.limits_text.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <p className="m-0 mt-1.5 text-mut">Every other failure is still counted, as under the limits.</p>
        </div>
      ) : null}
      {open && under > 0 ? (
        <Listing
          id={`${id}-under`}
          testId="under-limits-list"
          title="Under the limits"
          note="Failures of the mechanics listed below are here too, when that failure doesn't stand out itself."
          rows={left}
        />
      ) : null}
      {full && after > 0 ? (
        <Listing
          id={`${id}-after`}
          testId="after-wipe-list"
          title="After the wipe"
          note="The pull was already decided, so none of these is counted above."
          rows={late}
        />
      ) : null}
    </div>
  );
}
