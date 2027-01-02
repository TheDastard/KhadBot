// apps/web/src/components/replay/selection-playhead.tsx
//
// Moves the playhead to a selected ref's moment on the pull's tabs that show no replay, by the replay's own rule
// (use-selection.ts), so Replay opens at the record a reader last looked at. Draws nothing.

"use client";

import { commitPlayhead } from "@/lib/playhead";
import { usePullTimeline } from "@/lib/queries";

import type { PullTimelineData } from "./moments/marks";
import { useReplaySelection } from "./use-selection";

interface Props {
  code: string;
  fight: number;
  nameOf: (mechanicId: string) => string;
}

export function SelectionPlayhead(props: Props) {
  const timeline = usePullTimeline(props.code, props.fight);
  return timeline.data ? <Follow {...props} timeline={timeline.data} /> : null;
}

function Follow({ code, fight, nameOf, timeline }: Props & { timeline: PullTimelineData }) {
  useReplaySelection({ code, fight, timeline, nameOf, onJump: commitPlayhead });
  return null;
}
