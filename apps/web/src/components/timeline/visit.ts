// apps/web/src/components/timeline/visit.ts
//
// A visit: the timeline opened by a link in one of its presets, which the reader's own layout doesn't notice. The
// Replay tab's address holds it, beside the time (`?t`):
//
//   preset  the preset shown, e.g. &preset=survival
//   from    the tab the reader came from, for the way back, e.g. &from=throughput
//
// Another pull keeps both, any other tab drops them, which ends the visit (lib/pull-route.ts). What the reader changes
// during a visit is theirs until they leave it (use-timeline-layout.ts). Pure, tested in visit.test.ts.

import type { TimeWindow } from "@/lib/focus";
import { PULL_TABS, type PullTabId } from "@/lib/pull-route";

import { isPresetId, PRESETS, type NamedPresetId } from "./channels";
import { channelOf, type TimelineModel } from "./markers";
import { maxZoom } from "./scale";

export interface Visit {
  preset: NamedPresetId;
  /** The tab it was opened on; null when the link doesn't say. */
  from: PullTabId | null;
}

/** The visit an address asks for; null without a preset that has a name (Custom is the reader's own). */
export function parseVisit(params: URLSearchParams): Visit | null {
  const preset = params.get("preset");
  if (!isPresetId(preset) || preset === "custom") return null;
  const from = params.get("from");
  return { preset, from: PULL_TABS.find((t) => t.id === from && t.id !== "replay")?.id ?? null };
}

/** The parameters of a visit, for the link that opens it. */
export function visitParams({ preset, from }: Visit): Record<string, string> {
  return from ? { preset, from } : { preset };
}

/** `current` in another preset, or without the visit (null). */
export function visitSearch(current: URLSearchParams, preset: NamedPresetId | null): string {
  const next = new URLSearchParams(current);
  if (preset) next.set("preset", preset);
  else ["preset", "from"].forEach((key) => next.delete(key));
  return next.toString();
}

/**
 * The preset to show a record in: the first, in the buttons' order, that draws its channel. Survival for a death, and
 * for whatever the timeline draws no marker for (a hit, a moment, a personal), which is about staying alive.
 */
export function presetForRecord(model: Pick<TimelineModel, "ordered">, ref: string | null): NamedPresetId {
  const marker = ref ? model.ordered.find((m) => m.ref === ref) : undefined;
  if (!marker || marker.lane === "death") return "survival";
  const channel = channelOf(marker);
  return PRESETS.find((p) => (p.enabled as readonly string[]).includes(channel))?.id ?? "survival";
}

/** How much of the pull a visit opens on when its link names a window. */
export const VISIT_VIEW_MS = 40_000;

/** The axis zoom that shows VISIT_VIEW_MS across the track, and the view's start with `window` in its middle. */
export function visitView(window: TimeWindow, durationMs: number): { zoom: number; startMs: number } {
  const zoom = Math.min(maxZoom(durationMs), Math.max(1, durationMs / VISIT_VIEW_MS));
  const span = durationMs / zoom;
  const middle = (window.startMs + window.endMs) / 2;
  return { zoom, startMs: Math.max(0, Math.min(durationMs - span, middle - span / 2)) };
}
