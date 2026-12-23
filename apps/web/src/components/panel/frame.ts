// apps/web/src/components/panel/frame.ts
//
// What the detail window's frame offers the views inside it, without the views knowing which frame they are in, and
// its one way to the timeline. `openInTimeline()` shows a span of the pull there (`?t=start-end`): it opens Replay,
// the tab with the timeline, from any other, scrolls the timeline into view, and keeps the record beside it: a modal
// dialog pops out and a window on Replay turns to its Evidence, since the page's own replay takes over. Back returns
// to the tab the record was opened on.

"use client";

import { createContext, useContext } from "react";

import { openTab } from "@/components/pull/tab-navigation";
import { revealTimeline } from "@/components/timeline/reveal";
import { replaceFocus, type TimeWindow } from "@/lib/focus";

import { setWindowMode, showView, windowState } from "./open-request";

export interface Frame {
  /** Whether the record is of the pull on the page: another pull's times have no replay here. */
  ofThisPull: boolean;
}

export const FrameContext = createContext<Frame>({ ofThisPull: true });

export const useFrame = (): Frame => useContext(FrameContext);

/** Show `span` on the pull's timeline, with the window's record beside it. */
export function openInTimeline(span: TimeWindow): void {
  const { onReplay } = windowState();
  showView("evidence");
  setWindowMode("inspector");
  replaceFocus({ t: span });
  openTab("replay");
  revealTimeline(onReplay);
}
