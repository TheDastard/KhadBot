// apps/web/src/components/pull/pull-page.tsx
//
// The pull page, filling the route's `pull-body` slot: the pull rail (240 px, or a 52 px strip collapsed), then the
// main column (header, the replay and the timeline node the route passes in, placed by the replay's layout
// (components/replay/layout.tsx), then the sections at the column's full width). In the Beside layout (the reader's
// choice, remembered in this browser, with the narrow-window fallback: replay/layout-state.ts) the rail is folded to
// its strip of pull numbers and can't be opened, so the replay and the timeline share the width; the reader's own
// rail setting comes back with Stacked. The
// detail window (context-panel.tsx) is a modal dialog over the dimmed page while a ref is open, so it takes no room in
// the layout. Tables and the timeline scroll in their own boxes, so the page itself never scrolls sideways, down to
// about 1024 px. Collapsing the rail (rail-state.ts) gives the main column its 188 px. The width animates only after a
// toggle on this page, so a reader who keeps the rail collapsed never sees it slide shut as the page loads.

"use client";

import { useCallback, useState, type ReactNode } from "react";

import { ContextPanel } from "@/components/panel/context-panel";
import { ReplayAndTimeline } from "@/components/replay/layout";
import { useEffectiveLayout } from "@/components/replay/layout-state";
import { ReplayView } from "@/components/replay/replay-view";
import { ArtFooter } from "@/components/shared/boss-art";
import { FocusSync, useFocusFull } from "@/lib/focus";
import type { PullDigestData } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { PullHeader } from "./header";
import { PullRail } from "./rail";
import { useRailCollapsed, useRailShortcut } from "./rail-state";
import { usePullFindings } from "./queries";
import { AggroSection, AnomaliesSection, FindingsSection, UnregisteredSection } from "./sections-more";
import { CooldownsSection, DeathsSection, MechanicsSection, WindowsSection } from "./sections";
import { usePullContext } from "./use-pull-context";

export function PullPage({
  code,
  fight,
  digest,
  timeline,
}: {
  code: string;
  fight: number;
  digest: PullDigestData;
  /** The timeline and zoomed events (components/timeline/), placed under the header. */
  timeline: ReactNode;
}) {
  const full = useFocusFull();
  const context = usePullContext(code, fight);
  const findings = usePullFindings(code, fight);
  const { names, summary } = context;
  const section = { code, fight, digest, names };
  const { collapsed: railSetting, toggle } = useRailCollapsed();
  const layout = useEffectiveLayout();
  const beside = layout === "beside";
  const collapsed = railSetting || beside;
  const [animate, setAnimate] = useState(false);
  const toggleRail = useCallback(() => {
    setAnimate(true);
    toggle();
  }, [toggle]);
  useRailShortcut(beside ? null : toggleRail);

  return (
    <div
      data-slot="pull-body"
      className={cn(
        "grid min-h-[calc(100vh-57px)] items-stretch",
        collapsed ? "grid-cols-[52px_minmax(0,1fr)]" : "grid-cols-[240px_minmax(0,1fr)]",
        animate &&
          "transition-[grid-template-columns] duration-200 ease-[cubic-bezier(0.2,0,0,1)] motion-reduce:transition-none",
      )}
    >
      <FocusSync />
      <PullRail code={code} fight={fight} collapsed={collapsed} onToggle={beside ? null : toggleRail} />
      <main className="flex min-w-0 flex-col gap-4 px-7 pt-6 pb-16">
        <PullHeader code={code} fight={fight} digest={digest} context={context} />
        <ReplayAndTimeline layout={layout} replay={<ReplayView code={code} fight={fight} />} timeline={timeline} />
        <div className="flex min-w-0 flex-col gap-4">
          <DeathsSection {...section} total={summary?.deaths ?? null} before={summary?.deaths_before_cutoff ?? null} full={full} />
          <MechanicsSection {...section} />
          <WindowsSection {...section} />
          <CooldownsSection {...section} />
          <div className="@container">
            <div className="grid grid-cols-1 items-start gap-4 @[640px]:grid-cols-2">
              <AggroSection code={code} digest={digest} />
              <UnregisteredSection digest={digest} />
            </div>
          </div>
          <AnomaliesSection digest={digest} names={names} />
          <FindingsSection findings={findings.data} loading={findings.isPending} />
        </div>
        <ContextPanel code={code} fight={fight} />
        <ArtFooter spells />
      </main>
    </div>
  );
}
