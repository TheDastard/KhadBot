// apps/web/src/components/panel/frame.ts
//
// What the detail window's frame offers the views inside it, without the views knowing which frame they are in.
// `useZoomTimeline()` gives a view's zoom action ("Zoom the timeline to 10 s around this death"): it sets `?t=` and
// tells the frame, which pops a modal dialog out into the inspector so the zoomed timeline is visible beside the record,
// and opens Replay, the tab with the timeline, from any other; Back returns to the tab the record was opened on.

"use client";

import { createContext, useCallback, useContext } from "react";

import { openTab } from "@/components/pull/tab-navigation";
import { useFocusActions, type TimeWindow } from "@/lib/focus";

export interface FrameActions {
  /** Called after a view zoomed the timeline behind the window. */
  onZoom: () => void;
}

export const FrameContext = createContext<FrameActions>({ onZoom: () => undefined });

/** Zoom the page's timeline to `t` from inside the detail window. */
export function useZoomTimeline(): (t: TimeWindow) => void {
  const { setWindow } = useFocusActions();
  const { onZoom } = useContext(FrameContext);
  return useCallback(
    (t: TimeWindow) => {
      setWindow(t);
      onZoom();
      openTab("replay");
    },
    [setWindow, onZoom],
  );
}
