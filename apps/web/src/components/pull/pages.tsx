// apps/web/src/components/pull/pages.tsx
//
// The pages of a pull, one per tab, each a composition of sections: Summary (what ended the
// pull: components/summary/), Mechanics (components/mechanics/), Throughput (damage taken, burn windows and tanks:
// components/throughput/; damage taken has every cooldown use under it) and Replay (the replay and the timeline with
// its zoomed events, in the reader's layout: components/replay/layout.tsx). Each reads the pull from its frame
// (`usePull`).

"use client";

import type { ReactNode } from "react";

import { MechanicPage } from "@/components/mechanics/mechanic-page";
import { MechanicsList } from "@/components/mechanics/mechanics-list";
import { ReplayAndTimeline } from "@/components/replay/layout";
import { useEffectiveLayout } from "@/components/replay/layout-state";
import { ReplayView } from "@/components/replay/replay-view";
import { BurnPage } from "@/components/throughput/burn-page";
import { BurnWindowsPage } from "@/components/throughput/burn-windows";
import { DamageTakenPage } from "@/components/throughput/damage-taken";
import { TanksPage } from "@/components/throughput/tanks";
import { WindowPage } from "@/components/throughput/window-page";
import { PullTimeline } from "@/components/timeline/pull-timeline";
import { parseBurnSubject, parseWindowSubject, VIEW_SUBJECT } from "@/lib/pull-route";

import { LayoutSwitch } from "./layout-switch";
import { usePull } from "./pull-context";
import { CooldownsSection } from "./sections";

export function MechanicsPage({ subject }: { subject: string | null }) {
  return subject === null ? <MechanicsList /> : <MechanicPage id={subject} />;
}

export function ThroughputPage({ subject }: { subject: string | null }) {
  const pull = usePull();
  const window = subject === null ? null : parseWindowSubject(subject);
  if (window) return <WindowPage id={window} />;
  const burn = subject === null ? null : parseBurnSubject(subject);
  if (burn) return <BurnPage id={burn} />;
  if (subject === VIEW_SUBJECT.burns) return <BurnWindowsPage />;
  if (subject === VIEW_SUBJECT.tanks) return <TanksPage />;
  return (
    <>
      <DamageTakenPage />
      <CooldownsSection {...pull} />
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
