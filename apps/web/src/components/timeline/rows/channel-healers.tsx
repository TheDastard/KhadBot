// apps/web/src/components/timeline/rows/channel-healers.tsx
//
// The Healer cooldowns channel: one lane per healer and raid cooldown (healer-lanes.ts), labelled with the player, each
// cast its spell's icon with a tail as long as the effect lasted and the spell's name. Every lane is drawn, however
// many: a cast folded away here would be the gap a reader is looking for.
//
// A noted lane (`raidLanes`, for a slice on a pull's page) links the player and names the spell in its label too, says after each bar what the cast met, and
// at the track's end how often it was cast (`LaneCounts`).

"use client";

import { memo } from "react";

import { PlayerLink } from "@/components/pull/player-link";
import { PlayerName } from "@/components/shared/player-name";
import { cn } from "@/lib/utils";

import { CAST_PAD, H_CAST_ROW } from "./channel-layout";
import { CastButton, packedText } from "./marker-button";
import type { MarkerActions } from "../marker-store";
import type { CasterLane } from "../markers";
import type { TimeScale } from "../scale";

export const HealerMarkers = memo(function HealerMarkers({
  lanes,
  scale,
  actions,
  icons,
}: {
  lanes: readonly CasterLane[];
  scale: TimeScale;
  actions: MarkerActions;
  icons: Record<string, string> | undefined;
}) {
  return (
    <>
      {lanes.flatMap((lane) =>
        lane.marks.map((m) => (
          <CastButton
            key={m.id}
            m={m}
            top={CAST_PAD + m.row * H_CAST_ROW + 1}
            scale={scale}
            actions={actions}
            icon={icons?.[String(m.spellId)]}
            text={lane.noted ? (m.showText ? (m.note?.text ?? undefined) : undefined) : packedText(m)}
          />
        )),
      )}
    </>
  );
});

export function HealerLabels({ lanes, code }: { lanes: readonly CasterLane[]; code: string }) {
  return (
    <div className="flex flex-col" style={{ paddingTop: CAST_PAD }}>
      {lanes.map((lane) => (
        <span
          key={lane.key}
          data-healer-lane={lane.caster}
          data-focus-player={lane.focus || undefined}
          title={`${lane.caster}, ${lane.spell}`}
          className={cn(
            "flex min-w-0 shrink-0 items-center gap-2 text-xs",
            lane.focus && "pl-2 shadow-[inset_3px_0_0_var(--acc)]",
          )}
          style={{ height: H_CAST_ROW }}
        >
          {lane.noted ? (
            <PlayerLink name={lane.caster} className="truncate sm:w-[42%] sm:shrink-0" />
          ) : (
            <PlayerName name={lane.caster} code={code} className="truncate" />
          )}
          {lane.focus ? <span className="sr-only">(your focus player)</span> : null}
          {lane.noted ? <span className="min-w-0 truncate max-sm:sr-only">{lane.spell}</span> : null}
        </span>
      ))}
    </div>
  );
}

/** How often each noted lane's cooldown was cast on the pull. */
export function LaneCounts({ lanes, top }: { lanes: readonly CasterLane[]; top: number }) {
  return (
    <div className="flex flex-col" style={{ paddingTop: top + CAST_PAD }}>
      {lanes.map((lane) => (
        <span key={lane.key} data-lane-count={lane.marks.length} className="flex items-center text-xs whitespace-nowrap text-mut" style={{ height: H_CAST_ROW }}>
          {lane.marks.length === 1 ? "cast once" : `cast ${lane.marks.length} times`}
        </span>
      ))}
    </div>
  );
}
