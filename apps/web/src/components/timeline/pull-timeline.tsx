// apps/web/src/components/timeline/pull-timeline.tsx
//
// The pull page's timeline section and, under it, the zoomed events. It reads the timeline (one request), loads the
// chart in the browser only (next/dynamic, ssr: false, behind a placeholder of the chart's height), and ties the
// chart to the URL through the focus slices (lib/focus.ts), so the playhead moving doesn't re-render it: the selected
// marker is `?ref=` (and a mechanic marker's cluster `?c=`, set in the same replace, so the panel opens the mechanic at
// that cluster), a brushed or keyed window is `?t=`. What the chart draws is not the URL's either: the channels are saved
// in this browser (channels.ts), and the view toggles (offensives per player, every player's personals) are the
// chart's own state.
//
// Mechanic facts (descriptions, rules, icons) come from the pull page's names lookup (usePullContext, cached), for
// the row labels' and mechanic markers' tooltips and for the mechanic chips beside the zoomed events' abilities.
//
// The panel (components/panel/) reads `?ref=` and `?c=` and may set `t`; this component only reads and writes the
// same parameters, so the two never talk directly, except that its "Open in timeline" brings this section into view
// (reveal.ts).
//
// A link can open the timeline in a preset of its own (visit.ts): the chart shows it in place of the reader's saved
// rows, zoomed to about 40 s around the link's window.//
// In the Beside layout (components/replay/layout.tsx) the chart follows the playhead in a 30 s, 1 min or 2 min window
// (`followMs`), chosen here in the section's header and remembered in this browser with the layout; the header says
// which part of the pull is in view.

"use client";

import { isApiError } from "@khadbot/api-client";
import dynamic from "next/dynamic";
import { useCallback, useMemo, useRef } from "react";

import { ZoomedEvents } from "@/components/events/zoomed-events";
import { usePullContext } from "@/components/pull/use-pull-context";
import { useReplayLayout } from "@/components/replay/layout";
import { FOLLOW_WINDOWS, followWindow, windowLabel } from "@/components/replay/layout-state";
import { ErrorState } from "@/components/shared/error-state";
import { requestLimit } from "@/lib/errors";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { useFocusActions, useFocusRef, useFocusSlice, useFocusWindow } from "@/lib/focus";
import { formatClock } from "@/lib/format";
import { commitPlayhead, usePlayhead } from "@/lib/playhead";
import { cn } from "@/lib/utils";

import { timelineModel } from "./marker-build";
import type { MechanicPlace } from "./marker-links";
import { usePullTimeline } from "./queries";
import { useTimelineReveal } from "./reveal";
import { fitWindow, zoomWindowAround } from "./scale";
import { parseVisit } from "./visit";

// 320 px: about the channel controls and the chart on the default Mechanics preset for a pull with a failing mechanic
// or two (channel-layout.ts gives each row's height), so the section jumps little when the chart arrives.
const CHART_HEIGHT = 320;

// The chart's code is fetched as soon as this module runs in the browser, in parallel with the timeline's data,
// rather than once the data has arrived and the chart first renders.
const loadChart = () => import("./chart/timeline-chart");
if (typeof window !== "undefined") void loadChart();

const TimelineChart = dynamic(loadChart, {
  ssr: false,
  loading: () => <SkeletonBlock height={CHART_HEIGHT} />,
});

export interface PullTimelineProps {
  code: string;
  fight: number;
}

export function PullTimeline({ code, fight }: PullTimelineProps) {
  const section = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  useTimelineReveal(section, heading);
  const timeline = usePullTimeline(code, fight);
  const { names } = usePullContext(code, fight);
  const selectedRef = useFocusRef();
  const timeWindow = useFocusWindow();
  const { setWindow, setRef, setRefAtCluster, setRefAtFailure } = useFocusActions();
  const { layout, windowMs, setWindow: setFollowWindow } = useReplayLayout();
  const followMs = layout === "beside" ? windowMs : null;
  const data = timeline.data;
  const model = data ? timelineModel(data) : null;
  const linked = useFocusSlice((p) => parseVisit(p) !== null);
  const zoom = useMemo(() => (data && timeWindow ? fitWindow(timeWindow, data.duration_ms) : null), [data, timeWindow]);
  const durationMs = data?.duration_ms ?? 0;
  const select = useCallback(
    (ref: string | null, place?: MechanicPlace) => {
      if (!ref || !place) setRef(ref);
      else if ("c" in place) setRefAtCluster(ref, place.c);
      else setRefAtFailure(ref, place.f);
    },
    [setRef, setRefAtCluster, setRefAtFailure],
  );
  const zoomAround = useCallback((at: number) => setWindow(zoomWindowAround(at, durationMs)), [setWindow, durationMs]);
  const clearZoom = useCallback(() => setWindow(null), [setWindow]);
  // A selected death names the player the events table starts filtered to.
  const actor = useMemo(() => {
    if (!model || !selectedRef || !zoom) return null;
    const death = model.deaths.find((d) => d.ref === selectedRef);
    return death && death.tMs >= zoom.startMs && death.tMs <= zoom.endMs ? death.player : null;
  }, [model, selectedRef, zoom]);

  return (
    <>
      <section
        ref={section}
        aria-labelledby="timeline-heading"
        data-slot="pull-timeline"
        data-keep-clear="chart"
        className="flex min-w-0 scroll-my-4 flex-col gap-2 rounded-sm border border-line bg-s1 px-4 py-3.5"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1.5">
          <h2 ref={heading} tabIndex={-1} id="timeline-heading" className="m-0 text-base leading-[1.3]">
            Timeline
          </h2>
          {followMs !== null && (
            <>
              {data && <FollowLabel windowMs={followMs} durationMs={data.duration_ms} />}
              <span className="ml-auto inline-flex items-center gap-2">
                <span id="timeline-window-label" className="text-xs text-mut">
                  Window
                </span>
                <span
                  role="group"
                  aria-labelledby="timeline-window-label"
                  className="inline-flex gap-0.5 rounded-sm border border-line bg-s2 p-0.5"
                  data-testid="timeline-window"
                >
                  {FOLLOW_WINDOWS.map((w) => (
                    <button
                      key={w}
                      type="button"
                      aria-pressed={followMs === w}
                      onClick={() => setFollowWindow(w)}
                      className={cn(
                        "rounded-sm px-2 py-1 font-mono text-xs",
                        followMs === w ? "bg-s3 text-ink" : "text-mut hover:text-ink",
                      )}
                    >
                      {windowLabel(w)}
                    </button>
                  ))}
                </span>
              </span>
            </>
          )}
          <span id="timeline-keys" className={cn("text-xs text-mut", followMs !== null && "basis-full")}>
            click the track to move the replay&apos;s playhead · ← → step through markers · Enter selects · Esc clears · Z zooms to 10 s · scroll or + − to zoom the time axis, 0 for the whole pull · drag the track to pan · drag the phases or the time axis, or Shift+drag, to pick a window (30 s max)
          </span>
        </div>
        {timeline.isError ? (
          <ErrorState
            tone="bad"
            where="Timeline"
            code={isApiError(timeline.error) ? timeline.error.code : "unexpected_error"}
            error={timeline.error}
            title={requestLimit(timeline.error)?.title ?? "The timeline couldn't be shown"}
            body={requestLimit(timeline.error)?.body ?? (timeline.error as Error).message}
            action={{ label: "Try again", onClick: () => void timeline.refetch() }}
          />
        ) : !data || !model ? (
          <div role="status" aria-busy="true" aria-label="Loading the timeline">
            <SkeletonBlock height={CHART_HEIGHT} />
          </div>
        ) : (
          <TimelineChart
            code={code}
            model={model}
            durationMs={data.duration_ms}
            cutoffMs={data.cutoff_ms}
            phases={data.phases}
            selectedRef={selectedRef}
            zoom={zoom}
            onSelect={select}
            onZoom={setWindow}
            onZoomAround={zoomAround}
            onScrub={commitPlayhead}
            mechanics={names.mechanicFacts}
            followMs={followMs}
            openOn={linked ? zoom : null}
          />
        )}
      </section>
      {zoom && <ZoomedEvents code={code} fight={fight} window={zoom} actor={actor} onClear={clearZoom} names={names} />}
    </>
  );
}

/** "0:40 – 1:40, following the playhead": the window in view, re-rendered at most four times a second. */
function FollowLabel({ windowMs, durationMs }: { windowMs: number; durationMs: number }) {
  const ms = usePlayhead(250) ?? 0;
  const w = followWindow(ms, windowMs, durationMs);
  return (
    <span className="text-xs text-mut" data-testid="timeline-follow-label" data-start={Math.round(w.startMs)}>
      {formatClock(w.startMs)} – {formatClock(w.endMs)}, following the playhead
    </span>
  );
}
