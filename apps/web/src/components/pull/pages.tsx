// apps/web/src/components/pull/pages.tsx
//
// The pages of a pull, one per tab, each a composition of sections: Summary (what ended the
// pull: components/summary/), Mechanics (components/mechanics/), Throughput (a slice of the timeline on damage taken,
// damage windows, cooldown uses, aggro) and Replay (the replay and the timeline with its zoomed events, in the reader's
// layout: components/replay/layout.tsx). Each reads the pull from its frame (`usePull`).

"use client";

import type { ReactNode } from "react";

import { MechanicPage } from "@/components/mechanics/mechanic-page";
import { MechanicsList } from "@/components/mechanics/mechanics-list";
import { ReplayAndTimeline } from "@/components/replay/layout";
import { useEffectiveLayout } from "@/components/replay/layout-state";
import { ReplayView } from "@/components/replay/replay-view";
import { PullTimeline } from "@/components/timeline/pull-timeline";
import { TimelineSlice } from "@/components/timeline/slice";

import { LayoutSwitch } from "./layout-switch";
import { usePull } from "./pull-context";
import { CooldownsSection, WindowsSection } from "./sections";
import { AggroSection } from "./sections-more";
import { SectionCard } from "./section-card";

export function MechanicsPage({ subject }: { subject: string | null }) {
  return subject === null ? <MechanicsList /> : <MechanicPage id={subject} />;
}

/** The damage the raid took, and what healed and shielded it. */
const DAMAGE_TAKEN = ["taken-vs-healing", "damage-windows", "healer-cooldowns", "raid-defensives"] as const;

export function ThroughputPage() {
  const pull = usePull();
  return (
    <>
      <SectionCard title="Damage taken" testId="section-damage-taken">
        <TimelineSlice code={pull.code} fight={pull.fight} label="Damage taken" rows={DAMAGE_TAKEN} preset="survival" />
      </SectionCard>
      <WindowsSection {...pull} />
      <CooldownsSection {...pull} />
      <AggroSection code={pull.code} digest={pull.digest} />
    </>
  );
}

export function ReplayPage(): ReactNode {
  const { code, fight } = usePull();
  const layout = useEffectiveLayout();
  return (
    <>
      <div className="flex justify-end">
        <LayoutSwitch />
      </div>
      <ReplayAndTimeline
        layout={layout}
        replay={<ReplayView code={code} fight={fight} />}
        timeline={<PullTimeline code={code} fight={fight} />}
      />
    </>
  );
}
