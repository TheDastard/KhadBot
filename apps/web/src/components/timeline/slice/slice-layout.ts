// apps/web/src/components/timeline/slice/slice-layout.ts
//
// What a fixed slice of the timeline draws (slice.tsx): the chosen channels over the whole pull or one span of it.
// Pure: the model with only the span's markers, laid out for the slice's own scale, the rows, and their height, which
// also sizes the placeholder. The reader's channel settings have no part in it.

import type { TimeWindow } from "@/lib/focus";

import {
  CAST_PAD,
  H_CAST_ROW,
  H_DEATH,
  H_PHASE,
  H_SERIES,
  H_SPAN_ROW,
  H_STRIP,
  H_TICKS,
  SPAN_PAD,
  layoutChannels,
  type ChartLayout,
} from "../rows/channel-layout";
import { CHANNEL_BY_ID, type ChannelId, type ChannelKind } from "../channels";
import { isHealerCast, raidLanes, splitHealers, type LaneOptions } from "../rows/healer-lanes";
import { withoutReady, zoomModel } from "../marker-packing";
import type { CastLane, CasterLane, Marker, TimelineModel } from "../markers";
import { H_TANK_BAND, H_TANK_ROW, H_TAUNTS, TANK_PAD, withTankExtras, type TankExtras } from "../tank-lanes";

/** The channels a slice can draw: Mechanics has folds of its own, and damage done isn't fetched. */
export type SliceChannel = Exclude<ChannelId, "mechanics" | "damage-done">;

export interface SliceView {
  model: TimelineModel;
  layout: ChartLayout;
  /** The part of the pull drawn. */
  span: TimeWindow;
  /** How many times the track is wider than the slice's box. */
  zoom: number;
  /** The noted lanes that are folded, or can be, and whether any healer of the pull is known. */
  others: CasterLane[];
  healersKnown: boolean;
}

/** The part of a pull a slice draws: `span` inside the pull, or all of it. */
export function sliceSpan(durationMs: number, span?: TimeWindow): TimeWindow {
  const startMs = Math.max(0, span?.startMs ?? 0);
  const endMs = Math.min(durationMs, span?.endMs ?? durationMs);
  return endMs > startMs ? { startMs, endMs } : { startMs: 0, endMs: durationMs };
}

/** Only the markers that start inside the span; the damage taken and healing lines stay whole. */
function within(model: TimelineModel, { startMs, endMs }: TimeWindow): TimelineModel {
  const only = <T extends Marker>(marks: readonly T[]): T[] => marks.filter((m) => m.tMs >= startMs && m.tMs <= endMs);
  const lane = (l: CastLane): CastLane => ({ ...l, marks: only(l.marks) });
  return {
    ...model,
    ordered: only(model.ordered),
    deaths: only(model.deaths),
    windows: only(model.windows),
    burns: only(model.burns),
    dispels: only(model.dispels),
    cooldowns: only(model.cooldowns),
    tanks: model.tanks.map((r) => ({
      ...r,
      holds: r.holds.filter((h) => h.endMs >= startMs && h.tMs <= endMs),
      taunts: r.taunts.filter((t) => t.tMs >= startMs && t.tMs <= endMs),
    })),
    bands: only(model.bands),
    offensive: only(model.offensive),
    lanes: {
      "raid-defensives": lane(model.lanes["raid-defensives"]),
      externals: lane(model.lanes.externals),
      "raid-buffs": lane(model.lanes["raid-buffs"]),
      utility: lane(model.lanes.utility),
    },
  };
}

/**
 * The slice of `base` the rows and span ask for. Given `lanes`, its Healer cooldowns row holds every raid cast in noted
 * lanes, those not known to be a healer's only while `open`, and its windows leave what was ready to the page.
 */
export function sliceView(
  base: TimelineModel,
  durationMs: number,
  rows: readonly SliceChannel[],
  asked?: TimeWindow,
  lanes?: LaneOptions,
  open = false,
  tanks?: TankExtras,
): SliceView {
  const span = sliceSpan(durationMs, asked);
  const zoom = durationMs > 0 ? durationMs / (span.endMs - span.startMs) : 1;
  const laidOut = zoom > 1 ? zoomModel(within(base, span), durationMs, zoom) : base;
  const noted = lanes ? raidLanes(withoutReady(laidOut, durationMs, zoom), durationMs, lanes, open, zoom) : null;
  const healed = noted?.model ?? (rows.includes("healer-cooldowns") ? splitHealers(laidOut, durationMs, zoom) : laidOut);
  const model = tanks ? withTankExtras(healed, tanks) : healed;
  return {
    model,
    layout: layoutChannels(rows, model, { offensiveByCaster: false }),
    span,
    zoom,
    others: noted?.others ?? [],
    healersKnown: base.lanes["raid-defensives"].marks.some(isHealerCast),
  };
}

/** About what each kind of row comes to, before the pull's own is known. */
const TYPICAL: Record<ChannelKind, number> = {
  mechanics: 0,
  pending: 0,
  series: H_SERIES,
  deaths: H_DEATH,
  strip: H_STRIP,
  windows: H_SPAN_ROW + 2 * SPAN_PAD,
  burns: H_SPAN_ROW + 2 * SPAN_PAD,
  // One boss, a swap mechanic and two holders.
  tanks: H_TANK_BAND + H_TAUNTS + 3 * H_TANK_ROW + 2 * TANK_PAD,
  healers: 5 * H_CAST_ROW + 2 * CAST_PAD,
  casts: 2 * H_CAST_ROW + 2 * CAST_PAD,
  dispels: 2 * H_CAST_ROW + 2 * CAST_PAD,
};

/** The chart's height: the view's own, or about it while the pull's timeline is still on its way (null). */
export function sliceHeight(rows: readonly SliceChannel[], view: SliceView | null): number {
  if (view) return view.layout.total;
  return H_PHASE + rows.reduce((sum, id) => sum + TYPICAL[CHANNEL_BY_ID[id].kind], 0) + H_TICKS;
}
