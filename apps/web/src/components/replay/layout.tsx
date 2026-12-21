// apps/web/src/components/replay/layout.tsx
//
// How the pull page places the replay beside the timeline, in the reader's layout (layout-state.ts):
//
//   Stacked  the replay at the main column's full width (floor, controls, and the side panel's Moments, Raid and
//            Layers tabs beside the floor), the timeline under it;
//   Beside   one row: the replay (floor, controls, then the Raid frames and Layers tabs under them) and the timeline,
//            which follows the playhead in its window, with the whole-pull strip and the Moments list under it.
//
// Both layouts render the same two children in the same places, the replay and a column holding the timeline and a
// slot for the Moments list, and change only their classes, so a switch moves nothing between React parents: nothing
// remounts and nothing is fetched again. The replay's side panel renders its Moments list into the slot (a portal) in
// Beside, so the one Moments component moves rather than being copied. `useReplayLayout()` gives the replay and the
// timeline the layout, the slot and the following window.

"use client";

import { createContext, useContext, useMemo, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

import {
  DEFAULT_FOLLOW_WINDOW,
  DEFAULT_LAYOUT,
  useLayoutPreference,
  type FollowWindowMs,
  type ReplayLayoutId,
} from "./layout-state";

export interface ReplayLayoutValue {
  layout: ReplayLayoutId;
  /** Where the Moments list goes in Beside; null in Stacked and until the slot has mounted. */
  momentsSlot: HTMLElement | null;
  /** The timeline's following window in Beside. */
  windowMs: FollowWindowMs;
  setWindow: (windowMs: FollowWindowMs) => void;
}

const ReplayLayoutContext = createContext<ReplayLayoutValue>({
  layout: DEFAULT_LAYOUT,
  momentsSlot: null,
  windowMs: DEFAULT_FOLLOW_WINDOW,
  setWindow: () => {},
});

/** The layout the replay and the timeline are drawn in; Stacked outside the pull page. */
export function useReplayLayout(): ReplayLayoutValue {
  return useContext(ReplayLayoutContext);
}

export function ReplayAndTimeline({
  replay,
  timeline,
  layout = DEFAULT_LAYOUT,
}: {
  replay: ReactNode;
  timeline: ReactNode;
  /** The layout drawn (`useEffectiveLayout`: the preference with the narrow-window fallback). */
  layout?: ReplayLayoutId;
}) {
  const { preference, setWindow } = useLayoutPreference();
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const beside = layout === "beside";
  const value = useMemo<ReplayLayoutValue>(
    () => ({ layout, momentsSlot: beside ? slot : null, windowMs: preference.windowMs, setWindow }),
    [layout, beside, slot, preference.windowMs, setWindow],
  );
  return (
    <ReplayLayoutContext.Provider value={value}>
      <div
        data-replay-layout={layout}
        className={cn(
          "min-w-0 gap-4",
          beside ? "grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] items-start gap-3.5" : "flex flex-col",
        )}
      >
        {replay}
        <div className="flex min-w-0 flex-col gap-4">
          {timeline}
          <div ref={setSlot} data-testid="moments-slot" className="min-w-0 empty:hidden" />
        </div>
      </div>
    </ReplayLayoutContext.Provider>
  );
}
