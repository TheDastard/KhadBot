// apps/web/src/components/panel/frame.ts
//
// What the detail window's frame offers the views inside it, without the views knowing which frame they are in, and
// its one way to the timeline. `openInTimeline()` shows a place of the pull there: its span (`?t=start-end`), in the
// preset that draws its channel. The window closes, since on the timeline the record is its marker: still selected,
// ringed, the rest dimmed, with its facts in the marker's tooltip. Pressing the marker opens the window again.
//
// From another tab it opens Replay, the tab with the timeline, as a visit that leaves the reader's own layout alone
// (components/timeline/visit.ts), and Back returns to that tab with the record still selected. On Replay it keeps the
// layout on screen.

"use client";

import { createContext, useContext } from "react";

import { openTab } from "@/components/pull/tab-navigation";
import type { PullTimelineData } from "@/components/replay/moments/marks";
import { timelineModel } from "@/components/timeline/marker-build";
import { revealTimeline } from "@/components/timeline/reveal";
import { presetForRecord, visitParams } from "@/components/timeline/visit";
import { replaceFocus, type TimeWindow } from "@/lib/focus";
import { parsePullPath } from "@/lib/pull-route";

import { closeWindowHolding, windowState } from "./open-request";

export interface Frame {
  /** Whether the record is of the pull on the page: another pull's times have no replay here. */
  ofThisPull: boolean;
}

export const FrameContext = createContext<Frame>({ ofThisPull: true });

export const useFrame = (): Frame => useContext(FrameContext);

/** A place to show on the pull's timeline. */
export interface TimelinePlace {
  span: TimeWindow;
  tMs: number;
  /** Its record, or null for a moment without one. */
  ref: string | null;
}

export function openInTimeline({ span, tMs, ref }: TimelinePlace, timeline: PullTimelineData): void {
  const { onReplay } = windowState();
  closeWindowHolding();
  replaceFocus({ t: span });
  const from = parsePullPath(window.location.pathname)?.tab ?? null;
  openTab("replay", visitParams({ preset: presetForRecord(timelineModel(timeline), ref), from }));
  revealTimeline(onReplay, ref === null ? null : { ref, tMs });
}
