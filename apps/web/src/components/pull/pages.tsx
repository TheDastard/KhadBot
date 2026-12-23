// apps/web/src/components/pull/pages.tsx
//
// The pages of a pull, one per tab, each a composition of sections: Summary (findings, anomalies, unregistered
// abilities), Deaths, Mechanics, Throughput (damage windows, cooldown uses, aggro) and Replay (the replay and the
// timeline with its zoomed events, in the reader's layout: components/replay/layout.tsx). Each reads the pull from its
// frame (`usePull`).

"use client";

import type { ReactNode } from "react";

import { ReplayAndTimeline } from "@/components/replay/layout";
import { useEffectiveLayout } from "@/components/replay/layout-state";
import { ReplayView } from "@/components/replay/replay-view";
import { PullTimeline } from "@/components/timeline/pull-timeline";

import { usePull } from "./pull-context";
import { usePullFindings } from "./queries";
import { CooldownsSection, DeathsSection, MechanicsSection, WindowsSection } from "./sections";
import { AggroSection, AnomaliesSection, FindingsSection, UnregisteredSection } from "./sections-more";
import { SubjectPage } from "./subject";

export function SummaryPage() {
  const { code, fight, digest, names } = usePull();
  const findings = usePullFindings(code, fight);
  return (
    <>
      <FindingsSection findings={findings.data} loading={findings.isPending} />
      <AnomaliesSection digest={digest} names={names} />
      <UnregisteredSection digest={digest} />
    </>
  );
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

export function ThroughputPage() {
  const pull = usePull();
  return (
    <>
      <WindowsSection {...pull} />
      <CooldownsSection {...pull} />
      <AggroSection code={pull.code} digest={pull.digest} />
    </>
  );
}

export function ReplayPage(): ReactNode {
  const { code, fight } = usePull();
  return (
    <ReplayAndTimeline
      layout={useEffectiveLayout()}
      replay={<ReplayView code={code} fight={fight} />}
      timeline={<PullTimeline code={code} fight={fight} />}
    />
  );
}
