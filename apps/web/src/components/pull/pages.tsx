// apps/web/src/components/pull/pages.tsx
//
// The pages of a pull, one per tab, each a composition of sections: Summary (what ended the
// pull: components/summary/), Mechanics (components/mechanics/), Throughput (damage taken:
// components/throughput/; cooldown uses, aggro) and Replay (the replay and the timeline with its zoomed events, in the
// reader's layout: components/replay/layout.tsx). Each reads the pull from its frame (`usePull`).

"use client";

import type { ReactNode } from "react";

import { MechanicPage } from "@/components/mechanics/mechanic-page";
import { MechanicsList } from "@/components/mechanics/mechanics-list";
import { ReplayAndTimeline } from "@/components/replay/layout";
import { useEffectiveLayout } from "@/components/replay/layout-state";
import { ReplayView } from "@/components/replay/replay-view";
import { DamageTakenPage } from "@/components/throughput/damage-taken";
import { WindowPage } from "@/components/throughput/window-page";
import { PullTimeline } from "@/components/timeline/pull-timeline";
import { parseWindowSubject } from "@/lib/pull-route";

import { LayoutSwitch } from "./layout-switch";
import { usePull } from "./pull-context";
import { CooldownsSection } from "./sections";
import { AggroSection } from "./sections-more";

export function MechanicsPage({ subject }: { subject: string | null }) {
  return subject === null ? <MechanicsList /> : <MechanicPage id={subject} />;
}

export function ThroughputPage({ subject }: { subject: string | null }) {
  const pull = usePull();
  const window = subject === null ? null : parseWindowSubject(subject);
  if (window) return <WindowPage id={window} />;
  return (
    <>
      <DamageTakenPage />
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
