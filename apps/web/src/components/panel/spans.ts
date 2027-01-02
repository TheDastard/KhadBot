// apps/web/src/components/panel/spans.ts
//
// The part of the pull "Open in timeline" shows for a place in the detail window: a mechanic's cluster or a burn
// window from its start to its end, anything else the 10 s around its moment. Pure, tested in spans.test.ts.

import type { PullTimelineData } from "@/components/replay/moments/marks";
import type { Selection } from "@/components/replay/selection";
import { windowAround, type TimeWindow } from "@/lib/focus";

/** The shortest span a cluster gives: a one-hit cluster still opens a window the timeline can draw. */
const MIN_CLUSTER_MS = 1_000;
/** The longest window the timeline zooms to (timeline/scale.ts's MAX_ZOOM_MS; the events route serves 30 s). */
const MAX_BURN_MS = 30_000;

/** A cluster's window `[t_ms, end_ms]`, widened about its middle to at least MIN_CLUSTER_MS. */
export function clusterWindow(c: { t_ms: number; end_ms: number }): TimeWindow {
  const start = Math.round(c.t_ms);
  const end = Math.round(Math.max(c.end_ms, c.t_ms));
  if (end - start >= MIN_CLUSTER_MS) return { startMs: start, endMs: end };
  const startMs = Math.max(0, Math.round((start + end - MIN_CLUSTER_MS) / 2));
  return { startMs, endMs: startMs + MIN_CLUSTER_MS };
}

/** A burn occurrence's span, cut to the first 30 s when longer. */
export function burnWindow(b: { start_ms: number; end_ms: number }): TimeWindow {
  const startMs = Math.round(b.start_ms);
  return { startMs, endMs: Math.min(Math.round(Math.max(b.end_ms, b.start_ms)), startMs + MAX_BURN_MS) };
}

/** The span to show for the moment `tMs` of the record `selection` (null for a moment without one). */
export function timelineSpan(
  tMs: number,
  selection: Pick<Selection, "ref" | "cluster" | "kind" | "tMs"> | null,
  timeline: Pick<PullTimelineData, "mechanics" | "burns">,
): TimeWindow {
  // Another moment of the record (a hit before a death) is shown for itself.
  if (selection && selection.tMs === tMs) {
    if (selection.kind === "cluster") {
      const m = timeline.mechanics.find((c) => c.ref === selection.ref && c.cluster === selection.cluster);
      if (m) return clusterWindow(m);
    }
    if (selection.kind === "burn") {
      const b = timeline.burns.find((x) => x.ref === selection.ref);
      if (b) return burnWindow(b);
    }
  }
  return windowAround(tMs);
}
