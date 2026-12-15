// apps/web/src/components/timeline/channel-mechanics.tsx
//
// The Mechanics channel: one row per mechanic (failures first), each cluster a block over its span, red with failures,
// grey without. The row label is the mechanic's icon, its name (KhadBot's compact tooltip when the encounter file
// describes it; names only without `mechanics`) and its failure count. Its height is `channelHeight` in
// channel-layout.ts; the chart mounts it through channel-rows.tsx.

"use client";

import { memo } from "react";

import { IconFallback } from "@/components/shared/ability-name";
import { MechanicIcon, MechanicTooltip, hasMechanicTip, type MechanicFacts } from "@/components/shared/mechanic-tip";
import { cn } from "@/lib/utils";

import { H_MECH } from "./channel-layout";
import { FOCUS_RING, RING, pct, useMarkerButton, type MarkerProps } from "./marker-button";
import type { MarkerActions } from "./marker-store";
import type { MechanicMark, TimelineModel } from "./markers";
import type { TimeScale } from "./scale";

export const MechanicsMarkers = memo(function MechanicsMarkers({
  model,
  scale,
  actions,
}: {
  model: TimelineModel;
  scale: TimeScale;
  actions: MarkerActions;
}) {
  return (
    <>
      {model.rows.flatMap((row, i) =>
        row.marks.map((m) => <MechanicButton key={m.id} m={m} top={i * H_MECH} scale={scale} actions={actions} />),
      )}
    </>
  );
});

export function MechanicsLabel({
  model,
  mechanics,
}: {
  model: TimelineModel;
  mechanics?: (id: string) => MechanicFacts;
}) {
  return (
    <>
      {model.rows.map((row) => (
        <MechanicLabel key={row.mechanicId} row={row} facts={mechanics?.(row.mechanicId)} />
      ))}
    </>
  );
}

/** A mechanic's row label: its icon, its name (KhadBot's compact tooltip when there is more to say) and failures. */
function MechanicLabel({ row, facts }: { row: TimelineModel["rows"][number]; facts: MechanicFacts | undefined }) {
  const tip = !!facts && hasMechanicTip(facts);
  const name = (
    <span
      tabIndex={tip ? 0 : undefined}
      className={cn(
        "min-w-0 flex-1 truncate",
        row.failures ? "font-medium" : "text-mut",
        tip && "cursor-help underline decoration-mut decoration-dotted underline-offset-2",
      )}
      title={tip ? undefined : row.name}
    >
      {row.name}
    </span>
  );
  return (
    <span
      className="flex min-w-0 shrink-0 items-center gap-1.5 text-xs"
      style={{ height: H_MECH }}
      data-lane-label={row.mechanicId}
    >
      {facts ? (
        <MechanicIcon facts={facts} className={row.failures ? "" : "opacity-60"} />
      ) : (
        <IconFallback size={16} className={row.failures ? "" : "opacity-60"} />
      )}
      {tip ? (
        <MechanicTooltip facts={{ ...facts, name: row.name }} side="right">
          {name}
        </MechanicTooltip>
      ) : (
        name
      )}
      {row.failures > 0 && (
        <span className="shrink-0 font-semibold text-bad">
          {row.failures}
          <span className="sr-only"> failures</span>
        </span>
      )}
    </span>
  );
}

const MechanicButton = memo(function MechanicButton({ m, top, scale, actions }: MarkerProps<MechanicMark>) {
  const { selected, button } = useMarkerButton(m, actions, "mechanic");
  const failed = m.failures > 0;
  return (
    <button
      {...button}
      className={cn(
        "pointer-events-auto absolute min-w-[8px] rounded-sm border-0 p-0",
        FOCUS_RING,
        failed ? "bg-bad opacity-90" : "bg-line",
        selected && RING,
      )}
      style={{
        top: top + (failed ? 3 : 8),
        height: failed ? 18 : 8,
        left: pct(scale, m.tMs),
        width: `max(8px, ${scale.toPct(Math.min(m.endMs, scale.durationMs)) - scale.toPct(m.tMs)}%)`,
      }}
    />
  );
});
