// apps/web/src/components/timeline/chart/chart-rows.tsx
//
// The three layers that repeat for every drawn row, each its own memoized component on one time scale: the backgrounds,
// the labels' column and the markers (channel-rows.tsx picks the channel's component). They draw the rows they are
// given and hold no state, so the chart and anything else that draws rows share them.

"use client";

import { memo } from "react";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { cn } from "@/lib/utils";

import { PersonalLabels } from "../rows/channel-casts";
import type { WipeToggle } from "../rows/channel-deaths";
import { H_PHASE, H_PLAYER_ROW, type ChartLayout } from "../rows/channel-layout";
import type { MechanicsView } from "../rows/channel-mechanics";
import { ChannelLabel, ChannelMarkers } from "../rows/channel-rows";
import type { CrosshairStore } from "../crosshair-store";
import type { MarkerActions } from "../marker-store";
import type { TimelineModel } from "../markers";
import { ENTER_FADE, HEIGHT_MOTION, ROW_MOTION, atY } from "../motion";
import type { DrawnRow } from "./row-presence";
import type { TimeScale } from "../scale";

/** Every channel's markers, each in a box at its row's top, rendered once per model, rows and view. */
export const MarkerLayer = memo(function MarkerLayer({
  rows,
  model,
  scale,
  actions,
  icons,
  offensiveByCaster,
  mechanicsView,
  wipe,
}: {
  rows: readonly DrawnRow[];
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
  /** Cooldown spell icon URLs by spell ID (`GET /v1/art/spells`); undefined until read. */
  icons: Record<string, string> | undefined;
  offensiveByCaster: boolean;
  /** What the Mechanics channel and the wipe's fold need; without them neither is drawn. */
  mechanicsView?: MechanicsView;
  wipe?: WipeToggle;
}) {
  return (
    <>
      {rows.map((row) => (
        <div
          key={row.id}
          {...rowAttrs(row, "data-row-channel")}
          className={cn("absolute inset-x-0", ROW_MOTION, ENTER_FADE, row.leaving && "opacity-0")}
          style={{ ...atY(row.top), height: row.height }}
        >
          <ChannelMarkers
            row={row}
            model={model}
            scale={scale}
            actions={actions}
            icons={icons}
            offensiveByCaster={offensiveByCaster}
            mechanicsView={mechanicsView}
            wipe={wipe}
          />
        </div>
      ))}
    </>
  );
});

/**
 * A row's channel attribute (`data-row-channel`, `data-label-channel`), or `data-leaving-channel` while it collapses on
 * its way out; a leaving row is inert and hidden from assistive tech.
 */
function rowAttrs(row: DrawnRow, name: "data-row-channel" | "data-label-channel") {
  return row.leaving
    ? { "data-leaving-channel": row.id, inert: true, "aria-hidden": true as const }
    : { [name]: row.id };
}

/**
 * Each row's background under the SVG: one shade for every channel, a separator under each, the personal rows
 * warn-tinted. Not alternating: an alternation by place would swap shades the moment a row above leaves, while the
 * rows are still sliding, and the window blocks (`bg-s2`) would vanish on every other row.
 */
export const RowBackgrounds = memo(function RowBackgrounds({ layout, rows }: { layout: ChartLayout; rows: readonly DrawnRow[] }) {
  return (
    <div aria-hidden className="absolute inset-0">
      {rows.map((row) => (
        <div
          key={row.id}
          className={cn(
            "absolute inset-x-0 border-b border-line bg-s1",
            ROW_MOTION,
            ENTER_FADE,
            row.leaving && "opacity-0",
          )}
          style={{ ...atY(row.top), height: row.height }}
        />
      ))}
      {Array.from({ length: layout.personalRows }, (_, i) => (
        <div
          key={`personal-${i}`}
          className={cn("absolute inset-x-0 border-b border-line bg-warnt", ROW_MOTION, ENTER_FADE)}
          style={{ ...atY(layout.personal + i * H_PLAYER_ROW), height: H_PLAYER_ROW }}
        />
      ))}
    </div>
  );
});

/** The label column: one label per row, at the row's height, then the personal rows' players. */
export const RowLabels = memo(function RowLabels({
  layout,
  rows,
  model,
  code,
  offensiveByCaster,
  personalPlayers,
  mechanics,
  mechanicsView,
  crosshair,
  fixed,
}: {
  layout: ChartLayout;
  rows: readonly DrawnRow[];
  model: TimelineModel;
  code: string;
  offensiveByCaster: boolean;
  personalPlayers: readonly string[];
  mechanics?: (id: string) => MechanicFacts;
  mechanicsView?: MechanicsView;
  crosshair: CrosshairStore;
  /** The chart has no zoom (slice.tsx): casts its rows can't hold are in the timeline. */
  fixed?: boolean;
}) {
  return (
    <div className={cn("flex flex-col", HEIGHT_MOTION)} style={{ height: layout.total }}>
      <span className="flex shrink-0 items-center text-xs text-mut" style={{ height: H_PHASE }}>
        Phases
      </span>
      {rows.map((row) => (
        <div
          key={row.id}
          {...rowAttrs(row, "data-label-channel")}
          className={cn("flex shrink-0 flex-col overflow-hidden", ROW_MOTION, ENTER_FADE, row.leaving && "opacity-0")}
          style={{ height: row.height }}
        >
          <ChannelLabel
            row={row}
            model={model}
            code={code}
            mechanics={mechanics}
            offensiveByCaster={offensiveByCaster}
            mechanicsView={mechanicsView}
            crosshair={crosshair}
            fixed={fixed}
          />
        </div>
      ))}
      <PersonalLabels players={personalPlayers} code={code} />
    </div>
  );
});
