// apps/web/src/components/summary/changes.tsx
//
// What to change before the next pull, or to clean up after a kill: the story's one to three items, each with why, how
// many of the night's wipes the same mechanic went wrong on, its page and its records. What the log can't settle is
// a question in muted text, never an instruction.

"use client";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { TabLink } from "@/components/pull/tab-link";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { plural } from "@/lib/format";

import { nightCount, refsOf, type NightCount } from "./logic";
import type { BossMechanicsData, StoryData } from "./queries";
import { Records } from "./records";
import { Words } from "./words";

type Change = StoryData["changes"][number];

/** "10 of the night's 16 wipes", and how many wipes aren't in that. */
export function wipesText({ wipes, of, uncounted }: NightCount): string {
  const left = uncounted > 0 ? ` (${uncounted} more not worked out)` : "";
  return `${wipes} of the night's ${plural(of, "wipe")}${left}`;
}

function Item({ change, night }: { change: Change; night: BossMechanicsData | undefined }) {
  const { code, fight, names } = usePull();
  const { mechanic_id: mechanic, window_id: window } = change;
  const count = nightCount(night, mechanic ?? null);
  return (
    <li className="flex flex-col gap-1 border-t border-line px-2 py-2.5 text-[13px]" data-change={mechanic ?? window ?? ""}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h3 className="m-0 min-w-0 flex-1 basis-60 font-sans text-[15px] leading-snug font-semibold">
          {change.text}
          {mechanic ? <UnverifiedTag verified={names.mechanicVerified(mechanic)} /> : null}
        </h3>
        {mechanic ? (
          <TabLink code={code} fight={fight} tab="mechanics" subject={mechanic}>
            See {names.mechanic(mechanic)}
          </TabLink>
        ) : window ? (
          <TabLink code={code} fight={fight} tab="throughput">
            See {names.window(window)}
          </TabLink>
        ) : null}
      </div>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <p className="m-0 min-w-0 flex-1 basis-60 leading-[1.6]">
          <Words sentence={change.why} />
          {count ? (
            <span className="text-mut" data-night-count="">
              {" "}
              It went wrong on {wipesText(count)}.
            </span>
          ) : null}
          {change.check ? (
            <span className="block text-mut" data-check="">
              To check: <Words sentence={change.check} />
            </span>
          ) : null}
        </p>
        <Records refs={refsOf([change.why, ...(change.check ? [change.check] : [])])} mechanicId={mechanic ?? null} />
      </div>
    </li>
  );
}

export function ChangesCard({ story, night }: { story: StoryData; night: BossMechanicsData | undefined }) {
  const { overview } = usePull();
  return (
    <SectionCard title={story.basis === "kill" ? "Clean up" : "Change before the next pull"} testId="summary-changes" className="gap-1.5">
      {story.changes.length > 0 ? (
        <ol className="m-0 list-none p-0">
          {story.changes.map((c) => (
            <Item key={c.text} change={c} night={night} />
          ))}
        </ol>
      ) : (
        <p className="m-0 border-t border-line px-2 pt-2.5 text-[13px] text-mut">
          {overview.coverage === "none"
            ? "KhadBot has no rules for this boss yet, so it can say what killed players but not what to do about it."
            : "KhadBot has no specific change to suggest from this pull."}
        </p>
      )}
    </SectionCard>
  );
}
