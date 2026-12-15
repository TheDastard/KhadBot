// apps/web/src/components/timeline/channel-deaths.tsx
//
// The Deaths channel: one tall bar per death, or, where deaths closer together than a marker's width stack into rows
// (markers.ts), a short bar in its row, so each death has its own target for the pointer. A death whose player had a
// personal defensive ready and didn't use it gets a warn cap above its bar.

"use client";

import { memo } from "react";

import { cn } from "@/lib/utils";

import { DEATH_PAD, H_DEATH, H_DEATH_ROW } from "./channel-layout";
import { RING, pct, useMarkerButton, type MarkerProps } from "./marker-button";
import type { MarkerActions } from "./marker-store";
import type { DeathMark, TimelineModel } from "./markers";
import { MARKER_MOTION, atY } from "./motion";
import type { TimeScale } from "./scale";

export const DeathsMarkers = memo(function DeathsMarkers({
  model,
  scale,
  actions,
}: {
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
}) {
  const stacked = model.deathRows > 1;
  return (
    <>
      {model.deaths.map((m) => (
        <DeathButton key={m.id} m={m} top={0} stacked={stacked} scale={scale} actions={actions} />
      ))}
    </>
  );
});

/** A death: one tall bar in a lane of its own, or a short one in its row when crowded deaths stack. */
const DeathButton = memo(function DeathButton({
  m,
  top,
  stacked,
  scale,
  actions,
}: MarkerProps<DeathMark> & { stacked: boolean }) {
  const { selected, button } = useMarkerButton(m, actions, "death");
  const place = stacked
    ? { ...atY(top + DEATH_PAD + m.row * H_DEATH_ROW), height: H_DEATH_ROW }
    : { ...atY(top + 2), height: H_DEATH - 6 };
  return (
    <button
      {...button}
      data-row={m.row}
      data-personals-ready={m.personalsReady.length || undefined}
      className={cn(
        "group pointer-events-auto absolute flex w-2 -translate-x-1/2 flex-col items-center justify-end border-0 bg-transparent p-0 outline-none",
        MARKER_MOTION,
      )}
      style={{ ...place, left: pct(scale, m.tMs) }}
    >
      {m.personalsReady.length ? (
        <span
          aria-hidden
          data-cap=""
          className={cn("block shrink-0 rounded-[1px] bg-warn", stacked ? "mb-px size-[5px]" : "mb-0.5 size-[7px]")}
        />
      ) : null}
      <span
        className={cn(
          "block w-[3px] rounded-[1px]",
          m.afterCutoff ? "bg-mut opacity-50" : "bg-bad",
          stacked ? (m.afterCutoff ? "h-2" : "h-3") : m.afterCutoff ? "h-[22px]" : "h-8",
          "group-focus-visible:outline-2 group-focus-visible:outline-offset-[3px] group-focus-visible:outline-info",
          selected && RING,
        )}
      />
    </button>
  );
});
