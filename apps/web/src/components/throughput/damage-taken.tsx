// apps/web/src/components/throughput/damage-taken.tsx
//
// Throughput, damage taken: did the raid's cooldowns meet the moments that needed them? The answer is the API's
// (`GET .../damage-taken`), counted and worded there; this page lays it out.
//
//   the sentence     how often a raid cooldown was up as a known window hit
//   the chart        damage taken against healing, the windows, and a lane per player and raid cooldown that says after
//                    each cast what it met; the focus player's lanes first, no one's left out
//   each window      window-rows.tsx, and the other big hits, big-hits.tsx
//
// Only casts and how long they lasted are drawn: when a cooldown was ready is a question the log rarely settles. The
// chart comes from the pull's timeline, so it is there before the answer, and without it.

"use client";

import { isApiError } from "@khadbot/api-client";
import { useMemo } from "react";

import { useFocusName } from "@/components/pull/focus-player";
import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { ErrorState } from "@/components/shared/error-state";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { TimelineSlice } from "@/components/timeline/slice/slice";

import { Answer, Sentences } from "./answer";
import { BigHitsCard } from "./big-hits";
import { laneNotes, peaksOf } from "./logic";
import { usePullDamageTaken, type DamageTakenData } from "./queries";
import { ViewHead } from "./view-switch";
import { WindowsCard } from "./window-rows";

/** The damage the raid took, the windows it came in, and every raid cooldown's lane. */
export const DAMAGE_ROWS = ["taken-vs-healing", "damage-windows", "healer-cooldowns"] as const;

/** What the two lines count, beside their colours. */
export function LinesKey() {
  return (
    <p className="m-0 text-xs text-mut">
      <span aria-hidden className="mr-1.5 inline-block h-0.5 w-4 bg-bad align-middle" />
      Damage taken includes what shields absorbed.{" "}
      <span aria-hidden className="mr-1.5 ml-1 inline-block h-0.5 w-4 bg-ok align-middle" />
      Healing includes those shields, not overheal. Damage a cooldown prevented isn&apos;t in the log.
    </p>
  );
}

function ChartCard({ data }: { data: DamageTakenData | undefined }) {
  const { code, fight } = usePull();
  const focus = useFocusName(code);
  const lanes = useMemo(() => ({ notes: laneNotes(data), focus }), [data, focus]);
  const peaks = useMemo(() => peaksOf(data?.big_hits ?? []), [data]);
  return (
    <SectionCard title="Damage taken" testId="section-damage-taken">
      <LinesKey />
      <TimelineSlice code={code} fight={fight} label="Damage taken" rows={DAMAGE_ROWS} preset="survival" lanes={lanes} peaks={peaks} />
      {data && data.lanes.length > 0 ? (
        <p data-testid="lanes-sentence" className="m-0 border-t border-line pt-2 text-sm">
          <Sentences of={data.lanes} />
          {data.after_wipe.sentence ? (
            <span className="text-mut">
              {" "}
              <Sentences of={[data.after_wipe.sentence]} />
            </span>
          ) : null}
        </p>
      ) : null}
    </SectionCard>
  );
}

export function DamageTakenPage() {
  const { code, fight } = usePull();
  const answer = usePullDamageTaken(code, fight);
  const data = answer.data;
  return (
    <>
      <ViewHead view="damage">
        {data ? (
          <Answer answer={data.answer} detail={data.detail} />
        ) : answer.isPending ? (
          <div role="status" aria-busy="true" aria-label="Working out what the raid's cooldowns met">
            <SkeletonBlock height={62} />
          </div>
        ) : (
          <ErrorState
            tone="bad"
            where="Throughput"
            code={isApiError(answer.error) ? answer.error.code : "unexpected_error"}
            error={answer.error}
            title="What the raid's cooldowns met couldn't be read"
            body="The chart below is still the pull's own."
            action={{ label: "Try again", onClick: () => void answer.refetch() }}
          />
        )}
      </ViewHead>
      <ChartCard data={data} />
      {data ? (
        <>
          <WindowsCard data={data} />
          <BigHitsCard data={data} />
        </>
      ) : null}
    </>
  );
}
