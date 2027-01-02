// apps/web/src/components/timeline/rows/channel-deaths.tsx
//
// The Deaths channel: one tall bar per death, or, where deaths closer together than a marker's width stack into rows
// (marker-packing.ts), a short bar in its row, so each death has its own target for the pointer. A death whose player had a
// personal defensive ready and didn't use it gets a warn cap above its bar.
//
// The wipe (the deaths after the wipe cutoff, `TimelineModel.wipe`) folds into one marker: a muted band over its
// span and a "Wipe · N deaths" button, which unfolds it into a bar per death. Selecting one of its deaths (by the URL
// or the marker list) unfolds it too; folding then waits until that death is no longer selected.

"use client";

import { memo } from "react";

import { formatClockTenths, plural } from "@/lib/format";
import { cn } from "@/lib/utils";

import { DEATH_PAD, H_DEATH, H_DEATH_ROW } from "./channel-layout";
import { RING, pct, useMarkerButton, type MarkerProps } from "./marker-button";
import type { MarkerActions } from "../marker-store";
import { type DeathMark, type TimelineModel, type WipeFold } from "../markers";
import { MARKER_MOTION, atY } from "../motion";
import type { TimeScale } from "../scale";

/** Whether the wipe is open, how to open or fold it, and whether a selected death of it holds it open. */
export interface WipeToggle {
  open: boolean;
  setOpen: (open: boolean) => void;
  locked: boolean;
}

export const DeathsMarkers = memo(function DeathsMarkers({
  model,
  scale,
  actions,
  wipe,
}: {
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
  wipe?: WipeToggle;
}) {
  const stacked = model.deathRows > 1;
  return (
    <>
      {model.wipe && wipe ? <WipeMarker fold={model.wipe} toggle={wipe} scale={scale} stacked={stacked} /> : null}
      {model.deaths.map((m) =>
        m.row < 0 ? null : <DeathButton key={m.id} m={m} top={0} stacked={stacked} scale={scale} actions={actions} />,
      )}
    </>
  );
});

/** The wipe's band over its span, and the button that unfolds it (or folds it again), placed before the band. */
function WipeMarker({
  fold,
  toggle,
  scale,
  stacked,
}: {
  fold: WipeFold;
  toggle: WipeToggle;
  scale: TimeScale;
  stacked: boolean;
}) {
  const span = `${formatClockTenths(fold.startMs)} to ${formatClockTenths(fold.endMs)}`;
  const deaths = plural(fold.count, "death");
  const startPct = scale.toPct(fold.startMs);
  return (
    <>
      <span
        aria-hidden
        data-wipe-band={fold.folded ? "folded" : "open"}
        className={cn(
          "absolute top-1.5 bottom-1.5 rounded-sm border border-mut/40",
          fold.folded ? "bg-mut/15" : "bg-mut/5",
        )}
        style={{ left: `${startPct}%`, width: `max(6px, ${scale.toPct(fold.endMs) - startPct}%)` }}
      />
      {toggle.locked ? null : (
        <button
          type="button"
          data-wipe={fold.folded ? "folded" : "open"}
          aria-expanded={!fold.folded}
          aria-label={
            fold.folded
              ? `Wipe: ${deaths} after the cutoff, ${span}. Show each death`
              : `Wipe: ${deaths} after the cutoff, ${span}. Fold them into one marker`
          }
          onClick={() => toggle.setOpen(fold.folded)}
          className={cn(
            "pointer-events-auto absolute -translate-y-1/2 rounded-sm border border-line bg-s3 px-1.5 py-px text-[11px] whitespace-nowrap text-ink",
            "hover:bg-s2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-info",
            MARKER_MOTION,
          )}
          style={{ right: `calc(${100 - startPct}% + 6px)`, top: stacked || !fold.folded ? "50%" : H_DEATH / 2 }}
        >
          {fold.folded ? `Wipe · ${deaths}` : "Fold wipe"}
        </button>
      )}
    </>
  );
}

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
