// apps/web/src/components/timeline/slice.tsx
//
// A fixed slice of the timeline for another page: the rows that page is about, over the whole pull or one span of it,
// and a link to the same rows in the full timeline. It draws with the timeline's own rows, markers and tooltips
// (slice-chart.tsx), and has none of its controls: no presets, channel list, zoom, pan or brush. It neither reads nor
// changes the reader's saved layout.
//
//   <TimelineSlice code fight label="Damage taken" preset="survival" rows={["taken-vs-healing", "damage-windows"]} />
//
// A page can say more on it: `lanes` gives every raid cooldown a lane that says what each cast met (healer-lanes.ts),
// the ones by players not known to be healers folded under the chart, and `peaks` marks moments on the damage line.
//
// Pressing a marker opens the pop-up replay at its moment, as a time does (components/shared/time-link.tsx). The chart's
// code loads in the browser only, as the timeline's does, and it renders once the page around it is on screen, in a
// box of the height it will have, so opening a tab never waits for it.

"use client";

import { isApiError } from "@khadbot/api-client";
import { ChevronRightIcon } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { startTransition, useEffect, useId, useMemo, useState } from "react";

import { freshenHref, openTab, tabHrefNow, withSearch } from "@/components/pull/tab-navigation";
import { ErrorState } from "@/components/shared/error-state";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { requestLimit } from "@/lib/errors";
import { useFocusCarried, type TimeWindow } from "@/lib/focus";
import { parsePullPath, pullTabPath } from "@/lib/pull-route";
import { cn } from "@/lib/utils";

import type { NamedPresetId } from "./channels";
import { othersText, type LaneOptions } from "./healer-lanes";
import { timelineModel } from "./markers";
import { usePullTimeline } from "./queries";
import { revealTimeline } from "./reveal";
import { MAX_ZOOM_MS, zoomWindowAround } from "./scale";
import { sliceHeight, sliceView, type SliceChannel } from "./slice-layout";
import type { SlicePeak } from "./slice-peaks";
import type { TankExtras } from "./tank-lanes";
import { visitParams } from "./visit";

const loadChart = () => import("./slice-chart");
if (typeof window !== "undefined") void loadChart();

const SliceChart = dynamic(loadChart, { ssr: false });

export interface TimelineSliceProps {
  code: string;
  fight: number;
  /** What the slice is about; names its markers for assistive tech. */
  label: string;
  /** The rows, top to bottom; one with nothing on this pull isn't drawn. Keep the array stable between renders. */
  rows: readonly SliceChannel[];
  /** The preset the link opens the timeline in: one that shows these rows. */
  preset: NamedPresetId;
  /** The part of the pull to draw, kept stable between renders; all of it unless given. */
  span?: TimeWindow;
  /** The evidence ref of the record the page is about, ringed. */
  subject?: string;
  /** What each raid cast met and the focus player, kept stable: the Healer cooldowns row then holds all of them. */
  lanes?: LaneOptions;
  /** Moments to mark on the damage taken line, biggest first; kept stable. */
  peaks?: readonly SlicePeak[];
  /** The swap hits and holders' defensives under the Tanks row's bands; kept stable. */
  tanks?: TankExtras;
}

export function TimelineSlice({ code, fight, label, rows, preset, span, subject, lanes, peaks, tanks }: TimelineSliceProps) {
  const timeline = usePullTimeline(code, fight);
  const data = timeline.data;
  const [open, setOpen] = useState(false);
  const view = useMemo(
    () => (data ? sliceView(timelineModel(data), data.duration_ms, rows, span, lanes, open, tanks) : null),
    [data, rows, span, lanes, open, tanks],
  );
  const keys = useId();
  const painted = useAfterPaint();

  if (timeline.isError) {
    const limit = requestLimit(timeline.error);
    return (
      <ErrorState
        tone="bad"
        where="Timeline"
        code={isApiError(timeline.error) ? timeline.error.code : "unexpected_error"}
        error={timeline.error}
        title={limit?.title ?? "The timeline couldn't be shown"}
        body={limit?.body ?? (timeline.error as Error).message}
        action={{ label: "Try again", onClick: () => void timeline.refetch() }}
      />
    );
  }
  if (!data || !view) {
    return (
      <div role="status" aria-busy="true" aria-label={`Loading the timeline: ${label}`}>
        <SkeletonBlock height={sliceHeight(rows, null)} />
      </div>
    );
  }
  if (view.layout.rows.length === 0) {
    return <p className="m-0 text-[13px] text-mut">The timeline has nothing on this for this pull.</p>;
  }
  return (
    // `data-keep-clear`: the window a marker opens leaves the slice in view.
    <div data-slot="timeline-slice" data-keep-clear="chart" className="flex min-w-0 flex-col gap-2">
      <div style={{ minHeight: sliceHeight(rows, view) }}>
        {painted ? (
          <SliceChart
            code={code}
            label={label}
            view={view}
            durationMs={data.duration_ms}
            cutoffMs={data.cutoff_ms}
            phases={data.phases}
            deaths={timelineModel(data).deaths}
            subject={subject ?? null}
            describedBy={keys}
            peaks={peaks}
          />
        ) : null}
      </div>
      {view.others.length > 0 ? (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="flex cursor-pointer items-center gap-2 self-start rounded-sm text-left text-[13px] hover:text-info"
        >
          <ChevronRightIcon className={cn("size-3 shrink-0 text-mut", open && "rotate-90")} aria-hidden />
          {othersText(view.others)}
        </button>
      ) : null}
      {lanes && !lanes.only && !view.healersKnown && view.model.healers.length > 0 ? (
        <p className="m-0 text-[13px] text-mut">The log doesn&apos;t show who the healers are, so every lane is here.</p>
      ) : null}
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-xs text-mut">
        <span id={keys}>← → step through markers · Enter or a click shows the moment on the replay</span>
        <TimelineLink code={code} fight={fight} preset={preset} span={span} durationMs={data.duration_ms} />
      </div>
    </div>
  );
}

/** False until the component's first frame is on screen, then true. */
function useAfterPaint(): boolean {
  const [painted, setPainted] = useState(false);
  useEffect(() => {
    let timer = 0;
    // The frame callback runs just before the paint; a task it queues runs after it.
    const frame = requestAnimationFrame(() => {
      timer = window.setTimeout(() => startTransition(() => setPainted(true)), 0);
    });
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
    };
  }, []);
  return painted;
}

/** "Open in timeline": the Replay tab in the slice's preset, as a visit (visit.ts), at its span when it has one. */
function TimelineLink({
  code,
  fight,
  preset,
  span,
  durationMs,
}: Pick<TimelineSliceProps, "code" | "fight" | "preset" | "span"> & { durationMs: number }) {
  const carried = useFocusCarried();
  const path = pullTabPath(code, fight, "replay");
  const add = (): Record<string, string> => {
    const visit = visitParams({ preset, from: parsePullPath(window.location.pathname)?.tab ?? null });
    if (!span) return visit;
    const middle = (span.startMs + span.endMs) / 2;
    const { startMs, endMs } = zoomWindowAround(middle, durationMs, Math.min(MAX_ZOOM_MS, span.endMs - span.startMs));
    return { ...visit, t: `${startMs}-${endMs}` };
  };
  /** The whole address as the reader reaches for the link: where the page is now, in this preset. */
  const whole = () => {
    const next = new URLSearchParams(tabHrefNow(path).split("?")[1]);
    Object.entries(add()).forEach(([key, value]) => next.set(key, value));
    return withSearch(path, next.toString());
  };
  return (
    <Link
      href={withSearch(path, carried ? `${carried}&preset=${preset}` : `preset=${preset}`)}
      prefetch={false}
      scroll={false}
      {...freshenHref(whole)}
      onNavigate={(event) => {
        event.preventDefault();
        openTab("replay", add());
        revealTimeline(false, null);
      }}
      className="text-info underline-offset-2 hover:underline"
    >
      Open in timeline
    </Link>
  );
}
