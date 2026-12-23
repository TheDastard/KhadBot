// apps/web/src/components/summary/summary-page.tsx
//
// Summary, the page a pull opens on: what ended it, and what to change before the next one. The answer is the pull's
// story (`GET .../story`), worded by the API; this page lays it out and words nothing about the pull itself.
//
//   a wipe    the verdict; how it ended beside the collapse chart; what to change beside the pulls it compares with
//   a kill    the same places hold its closest calls, what to clean up, and what the wipes got wrong and it didn't
//   a reset   the verdict alone: there is nothing to change
//
// The focus player gets one line, and the review one at the end. The story loads, or fails, on its own: the frame and
// the review don't wait for it.

"use client";

import { Notice } from "@/components/shared/notice";
import { ErrorState } from "@/components/shared/error-state";
import { SkeletonCard } from "@/components/shared/skeletons";
import { isReset } from "@/components/pull/cause";
import { usePull } from "@/components/pull/pull-context";
import { usePullFindings } from "@/components/pull/queries";
import { isApiError } from "@khadbot/api-client";

import { AgainstCard, CleanOnKillCard } from "./against";
import { ChangesCard } from "./changes";
import { CollapseChart } from "./collapse-chart";
import { refsOnlyAbove } from "./logic";
import { useBossMechanics, usePullStory, useRaidHealth, type StoryData } from "./queries";
import { Records } from "./records";
import { ReviewLine } from "./review-line";
import { StepsCard } from "./steps";
import { CARDS_HEIGHT, ROW, SummarySkeleton } from "./summary-skeleton";
import { Words } from "./words";
import { YouLine } from "./you";

function Verdict({ story }: { story: StoryData }) {
  const refs = refsOnlyAbove(story);
  return (
    <div className="flex flex-col gap-1" data-testid="summary-verdict" data-basis={story.basis} data-sure={story.sure}>
      <h2 className="m-0 font-display text-[26px] leading-[1.25] font-semibold">
        <Words sentence={story.verdict} headline />
      </h2>
      {story.detail.length > 0 || refs.length > 0 ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[15px] text-mut">
          {story.detail.length > 0 ? (
            <p className="m-0">
              {story.detail.map((s, i) => (
                <span key={i}>
                  {i > 0 ? " " : null}
                  <Words sentence={s} />
                </span>
              ))}
            </p>
          ) : null}
          <Records refs={refs} />
        </div>
      ) : null}
    </div>
  );
}

function ChartSlot({ story }: { story: StoryData }) {
  const { code, fight } = usePull();
  const health = useRaidHealth(code, fight, true);
  if (health.data) return <CollapseChart health={health.data} steps={story.steps} />;
  if (health.isPending) return <SkeletonCard height={CARDS_HEIGHT} />;
  return (
    <div className="rounded-sm border border-line bg-s1 px-4 py-3.5">
      <Notice tone="warn">The raid&apos;s health couldn&apos;t be read, so there is no chart.</Notice>
    </div>
  );
}

function Story({ story }: { story: StoryData }) {
  const { code, group } = usePull();
  const kill = story.basis === "kill";
  const reset = isReset(story);
  const night = useBossMechanics(code, group?.encounter_id, group?.difficulty, !reset);
  if (reset) {
    return (
      <>
        <Verdict story={story} />
        <p className="m-0 text-[15px] text-mut">Nothing to change. Other pulls aren&apos;t compared with this one.</p>
        <YouLine />
      </>
    );
  }
  return (
    <>
      <Verdict story={story} />
      <YouLine />
      <div className={ROW}>
        <StepsCard story={story} />
        <ChartSlot story={story} />
      </div>
      <div className={ROW}>
        <ChangesCard story={story} night={night.data} />
        {kill ? <CleanOnKillCard night={night.data} failed={night.isError} /> : <AgainstCard story={story} />}
      </div>
    </>
  );
}

export function SummaryPage() {
  const { code, fight } = usePull();
  const story = usePullStory(code, fight);
  const findings = usePullFindings(code, fight);
  return (
    <div className="flex flex-col gap-4" data-testid="summary">
      {story.data ? (
        <Story story={story.data} />
      ) : story.isPending ? (
        <div role="status" aria-busy="true" aria-label="Working out what ended the pull">
          <SummarySkeleton />
        </div>
      ) : (
        <ErrorState
          tone="bad"
          where="Summary"
          code={isApiError(story.error) ? story.error.code : "unexpected_error"}
          error={story.error}
          title="What ended this pull couldn't be read"
          body="The other tabs still work."
          action={{ label: "Try again", onClick: () => void story.refetch() }}
        />
      )}
      <ReviewLine code={code} fight={fight} findings={findings.data} loading={findings.isPending} failed={findings.isError} />
    </div>
  );
}
