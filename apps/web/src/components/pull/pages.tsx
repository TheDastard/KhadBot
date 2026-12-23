// apps/web/src/components/pull/pages.tsx
//
// The pages of a pull, one per tab, each a composition of sections: Summary (findings), Deaths, Mechanics, Throughput
// (a slice of the timeline on damage taken, damage windows, cooldown uses, aggro) and Replay (the replay and the
// timeline with its zoomed events, in the reader's layout: components/replay/layout.tsx). Each reads the pull from its
// frame (`usePull`).

"use client";

import type { ReactNode } from "react";

import { ReplayAndTimeline } from "@/components/replay/layout";
import { useEffectiveLayout } from "@/components/replay/layout-state";
import { ReplayView } from "@/components/replay/replay-view";
import { PullTimeline } from "@/components/timeline/pull-timeline";
import { TimelineSlice } from "@/components/timeline/slice";

import { LayoutSwitch } from "./layout-switch";
import { usePull } from "./pull-context";
import { usePullFindings } from "./queries";
import { CooldownsSection, DeathsSection, MechanicsSection, WindowsSection } from "./sections";
import { AggroSection, FindingsSection } from "./sections-more";
import { SectionCard } from "./section-card";
import { SubjectPage } from "./subject";

export function SummaryPage() {
  const { code, fight } = usePull();
  const findings = usePullFindings(code, fight);
  return <FindingsSection findings={findings.data} loading={findings.isPending} />;
}

export function DeathsPage({ subject }: { subject: string | null }) {
  const { summary, full, ...section } = usePull();
  const total = summary?.deaths ?? null;
  const list = <DeathsSection {...section} total={total} before={summary?.deaths_before_cutoff ?? null} full={full} />;
  if (subject === null) return list;
  const n = /^[1-9]\d*$/.test(subject) ? Number(subject) : null;
  const known = n !== null && n <= (total ?? section.digest.deaths.length);
  return <SubjectPage found={known ? list : null} missing={`This pull has no death ${subject}.`} list={list} />;
}

export function MechanicsPage({ subject }: { subject: string | null }) {
  const pull = usePull();
  const list = <MechanicsSection {...pull} />;
  if (subject === null) return list;
  const happened = pull.digest.mechanics.some((m) => m.mechanic_id === subject && (m.hits > 0 || m.failures > 0));
  return (
    <SubjectPage
      found={happened ? list : null}
      missing={`${pull.names.mechanic(subject)} didn't happen on this pull.`}
      list={list}
    />
  );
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
