// apps/web/src/components/timeline/rows/channel-rows.tsx
//
// Which component draws each channel: the seam between the chart (timeline-chart.tsx, which lays the rows out with
// channel-layout.ts and owns the scale, the marker store, the keyboard, the tooltip and the zoom) and the channels.
// Each drawn row gets a label in the label column (`ChannelLabel`) and its markers in the marker layer
// (`ChannelMarkers`), placed inside a row box of the row's height, so a channel draws from its own top. The chart moves
// and sizes the row boxes (motion.ts); a channel places its markers' rows with `atY` and `MARKER_MOTION`, so a repack
// slides them.
//
// Every channel component gets the model (`TimelineModel`, already laid out for the zoom), the percentage scale, the
// shared marker actions and the spell icons; labels get the model, the report code and the mechanics' facts.
//
// The damage taken vs healing channel (`series`, channel-series.tsx) draws a plot rather than markers; its label reads
// out both lines at the crosshair's second (`CrosshairSeriesLabel`, given the chart's crosshair store; the peak while
// it is hidden). The Dispels channel (channel-dispels.tsx) is a packed cast lane. Healer cooldowns (channel-healers.tsx)
// has a lane per healer and spell; beside it the Raid defensives label says "Other". The Mechanics channel
// (channel-mechanics.tsx) gets its layout and folds (`mechanicsView`, built by the chart from mechanics-channel.ts).

"use client";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { cn } from "@/lib/utils";

import { CHANNEL_BY_ID } from "../channels";
import type { CrosshairStore } from "../crosshair-store";
import { castChannel, type ChannelRow } from "./channel-layout";
import { CastLaneMarkers, OffensiveLabel, OffensiveMarkers, moreText } from "./channel-casts";
import { HealerLabels, HealerMarkers } from "./channel-healers";
import { DeathsMarkers, type WipeToggle } from "./channel-deaths";
import { DispelsMarkers } from "./channel-dispels";
import { MechanicsLabel, MechanicsMarkers, type MechanicsView } from "./channel-mechanics";
import { CrosshairSeriesLabel, SeriesLabel, SeriesMarkers } from "./channel-series";
import { BurnsMarkers, WindowsMarkers } from "./channel-spans";
import { TankLabels, TankMarkers } from "./channel-tanks";
import type { MarkerActions } from "../marker-store";
import type { TimelineModel } from "../markers";
import type { TimeScale } from "../scale";

export interface ChannelMarkersProps {
  row: ChannelRow;
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
  icons: Record<string, string> | undefined;
  offensiveByCaster: boolean;
  /** The Mechanics channel's layout and folds; it draws nothing without them. */
  mechanicsView?: MechanicsView;
  /** Whether the death lane's wipe is open, and how to open or fold it. */
  wipe?: WipeToggle;
}

/** A drawn channel's markers, from the top of its row. */
export function ChannelMarkers(props: ChannelMarkersProps) {
  const { row, model, scale, actions, icons, offensiveByCaster } = props;
  switch (row.kind) {
    case "mechanics":
      return props.mechanicsView ? <MechanicsMarkers view={props.mechanicsView} scale={scale} actions={actions} /> : null;
    case "deaths":
      return <DeathsMarkers model={model} scale={scale} actions={actions} wipe={props.wipe} />;
    case "windows":
      return <WindowsMarkers model={model} scale={scale} actions={actions} />;
    case "burns":
      return <BurnsMarkers model={model} scale={scale} actions={actions} />;
    case "tanks":
      return <TankMarkers model={model} scale={scale} actions={actions} icons={icons} />;
    case "healers":
      return <HealerMarkers lanes={model.healers} scale={scale} actions={actions} icons={icons} />;
    case "casts": {
      const lane = castChannel(row.id);
      return lane ? <CastLaneMarkers lane={model.lanes[lane]} scale={scale} actions={actions} icons={icons} /> : null;
    }
    case "strip":
      return (
        <OffensiveMarkers model={model} scale={scale} actions={actions} icons={icons} byCaster={offensiveByCaster} />
      );
    case "series":
      return <SeriesMarkers model={model} scale={scale} />;
    case "dispels":
      return <DispelsMarkers model={model} scale={scale} actions={actions} icons={icons} />;
    // Locked: no height, so never drawn (channel-layout.ts).
    case "pending":
      return null;
  }
}

/** The row label's tone: the channels that carry findings read stronger. */
const STRONG = new Set(["damage-windows", "raid-defensives", "burn-windows"]);

/** A drawn channel's label in the label column. */
export function ChannelLabel({
  row,
  model,
  code,
  mechanics,
  offensiveByCaster,
  mechanicsView,
  crosshair,
  fixed,
}: {
  row: ChannelRow;
  model: TimelineModel;
  code: string;
  mechanics?: (id: string) => MechanicFacts;
  offensiveByCaster: boolean;
  mechanicsView?: MechanicsView;
  /** The chart's crosshair, which the series label reads out at. */
  crosshair?: CrosshairStore;
  /** Whether the chart has no zoom to show what its rows can't hold. */
  fixed?: boolean;
}) {
  if (row.kind === "mechanics") return mechanicsView ? <MechanicsLabel view={mechanicsView} mechanics={mechanics} /> : null;
  if (row.kind === "strip") return <OffensiveLabel model={model} code={code} byCaster={offensiveByCaster} />;
  if (row.kind === "series")
    return crosshair ? <CrosshairSeriesLabel model={model} crosshair={crosshair} /> : <SeriesLabel model={model} />;
  if (row.kind === "healers") return <HealerLabels lanes={model.healers} code={code} />;
  if (row.kind === "tanks") return <TankLabels model={model} code={code} />;
  // The packed lanes, the casts' and the dispels', say what their rows can't hold.
  const lane = castChannel(row.id);
  const hidden = row.kind === "dispels" ? model.dispelHidden : lane ? model.lanes[lane].hidden : 0;
  const more = moreText(hidden, fixed);
  return (
    <span className="flex h-full min-w-0 flex-col justify-center text-xs">
      <span className={cn("truncate", STRONG.has(row.id) ? "font-medium text-ink" : "text-mut")}>
        {row.id === "raid-defensives" && model.healers.length ? "Other raid defensives" : CHANNEL_BY_ID[row.id].name}
      </span>
      {more ? (
        <span data-more={hidden} className="truncate text-[11px] text-mut">
          {more}
        </span>
      ) : null}
    </span>
  );
}
