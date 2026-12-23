// apps/web/src/components/timeline/channel-healers.tsx
//
// The Healer cooldowns channel: one lane per healer and raid cooldown (healer-lanes.ts), labelled with the player, each
// cast its spell's icon with a tail as long as the effect lasted and the spell's name. Every lane is drawn, however
// many: a cast folded away here would be the gap a reader is looking for.

"use client";

import { memo } from "react";

import { PlayerName } from "@/components/shared/player-name";

import { CAST_PAD, H_CAST_ROW } from "./channel-layout";
import { CastButton, packedText } from "./marker-button";
import type { MarkerActions } from "./marker-store";
import type { HealerLane } from "./markers";
import type { TimeScale } from "./scale";

export const HealerMarkers = memo(function HealerMarkers({
  lanes,
  scale,
  actions,
  icons,
}: {
  lanes: readonly HealerLane[];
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
            text={packedText(m)}
          />
        )),
      )}
    </>
  );
});

export function HealerLabels({ lanes, code }: { lanes: readonly HealerLane[]; code: string }) {
  return (
    <div className="flex flex-col" style={{ paddingTop: CAST_PAD }}>
      {lanes.map((lane) => (
        <span
          key={lane.key}
          data-healer-lane={lane.caster}
          title={`${lane.caster}, ${lane.spell}`}
          className="flex min-w-0 shrink-0 items-center text-xs"
          style={{ height: H_CAST_ROW }}
        >
          <PlayerName name={lane.caster} code={code} className="truncate" />
        </span>
      ))}
    </div>
  );
}
