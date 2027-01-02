// apps/web/src/components/players/healer-lanes-card.tsx
//
// A healer's raid cooldowns against the damage: their own lanes from Throughput, with the same words after each cast,
// over the whole pull. Drawn only when the log shows a raid cooldown of theirs.

"use client";

import { useMemo } from "react";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { DAMAGE_ROWS } from "@/components/throughput/damage-taken";
import { laneNotes } from "@/components/throughput/logic";
import { usePullDamageTaken } from "@/components/throughput/queries";
import { TimelineSlice } from "@/components/timeline/slice/slice";
import { usePullTimeline } from "@/lib/queries";

export function HealerLanesCard({ name }: { name: string }) {
  const { code, fight } = usePull();
  const timeline = usePullTimeline(code, fight);
  const damage = usePullDamageTaken(code, fight);
  const lanes = useMemo(() => ({ notes: laneNotes(damage.data), focus: name, only: name }), [damage.data, name]);
  if (!timeline.data?.cooldowns.some((c) => c.caster === name && c.target === "raid" && c.category === "defensive")) {
    return null;
  }
  return (
    <SectionCard title="Raid cooldowns against the damage" testId="player-lanes">
      <TimelineSlice code={code} fight={fight} label={`${name}'s raid cooldowns`} rows={DAMAGE_ROWS} preset="survival" lanes={lanes} />
    </SectionCard>
  );
}
