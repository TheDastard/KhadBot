// apps/web/src/components/pull/pull-frame.tsx
//
// What stays on screen while the reader moves between a pull's tabs, filling the route's `pull-body` slot: the pull
// rail (240 px, or a 52 px strip collapsed), the header (one row), the tabs, the pull strip, the page (`children`: pull-view.tsx) and the detail
// window (components/panel/context-panel.tsx, a modal dialog over the dimmed page while a ref is open, so it takes no
// room in the layout and stays open across tabs). It lives in the route's layout: a tab change re-renders only the
// page, and another pull mounts a new frame.
//
// On Replay in the Beside layout (the reader's choice, remembered in this browser, with the narrow-window fallback:
// replay/layout-state.ts) the rail is folded to its strip of pull numbers and can't be opened, so the replay and the
// timeline share the width; every other tab, and Stacked, has the reader's own rail setting. Tables and the timeline
// scroll in their own boxes, so the page itself never scrolls sideways. A phone-wide window holds the rail folded. Collapsing the rail
// (rail-state.ts) gives the main column its 188 px. The width animates only after a toggle on this page, so a reader
// who keeps the rail collapsed never sees it slide shut as the page loads.

"use client";

import { usePathname } from "next/navigation";
import { useCallback, useMemo, useState, type ReactNode } from "react";

import { useMechanicsToLookAt } from "@/components/mechanics/queries";
import { ContextPanel } from "@/components/panel/context-panel";
import { useEffectiveLayout } from "@/components/replay/layout-state";
import { SelectionPlayhead } from "@/components/replay/selection-playhead";
import { ArtFooter } from "@/components/shared/boss-art";
import { uncoveredCount } from "@/components/throughput/logic";
import { FocusSync, useFocusFull, useRememberedFocus } from "@/lib/focus";
import { parsePullPath } from "@/lib/pull-route";
import { usePullTimeline, type PullOverviewData } from "@/lib/queries";
import { cn } from "@/lib/utils";

import { PullHeader } from "./header";
import { deathCounts } from "./logic";
import { PullProvider, type PullValue } from "./pull-context";
import { PullStrip } from "./pull-strip";
import { PullRail } from "./rail";
import { useNarrowWindow, useRailCollapsed, useRailShortcut } from "./rail-state";
import { PullTabs } from "./tabs";
import { usePullContext } from "./use-pull-context";

/** Its own component: a change of the followed player re-renders this, not the page. */
function RememberedFocus({ code }: { code: string }) {
  useRememberedFocus(code);
  return null;
}

export function PullFrame({
  code,
  fight,
  overview,
  children,
}: {
  code: string;
  fight: number;
  overview: PullOverviewData;
  children: ReactNode;
}) {
  const full = useFocusFull();
  const context = usePullContext(code, fight);
  const { group, summary, names } = context;
  // The header's count, from what is loaded already; none until the pull's summary, which says how many came before the wipe, is in.
  const deaths = summary ? deathCounts(overview, summary).counted : undefined;
  const pull = useMemo<PullValue>(
    () => ({ code, fight, overview, group, summary, names, full }),
    [code, fight, overview, group, summary, names, full],
  );
  const tab = parsePullPath(usePathname())?.tab ?? null;
  const mechanics = useMechanicsToLookAt(code, fight, tab === "mechanics");
  const throughput = uncoveredCount(usePullTimeline(code, fight).data);
  const { collapsed: railSetting, toggle } = useRailCollapsed();
  const beside = useEffectiveLayout() === "beside" && tab === "replay";
  const narrow = useNarrowWindow();
  const held = beside || narrow;
  const collapsed = railSetting || held;
  const [animate, setAnimate] = useState(false);
  const toggleRail = useCallback(() => {
    setAnimate(true);
    toggle();
  }, [toggle]);
  useRailShortcut(held ? null : toggleRail);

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
      <RememberedFocus code={code} />
      {/* The replay moves the playhead to a selected ref itself; on the other tabs this does. */}
      {tab === "replay" ? null : <SelectionPlayhead code={code} fight={fight} nameOf={names.mechanic} />}
      <PullRail code={code} fight={fight} collapsed={collapsed} onToggle={held ? null : toggleRail} heldNote={beside ? "Folded beside" : null} />
      <main className="flex min-w-0 flex-col gap-4 px-4 pt-6 pb-16 md:px-7">
        <div className="-mx-4 -mt-6 flex flex-col border-b border-line md:-mx-7">
          <PullHeader code={code} fight={fight} overview={overview} context={context} />
          <PullTabs
            code={code}
            fight={fight}
            current={tab}
            numbers={{ deaths, mechanics, throughput }}
            hasCutoff={overview.outcome !== "kill" && overview.cutoff_ms !== null}
          />
          <PullStrip code={code} fight={fight} overview={overview} names={names} />
        </div>
        <PullProvider value={pull}>{children}</PullProvider>
        <ContextPanel code={code} fight={fight} />
        <ArtFooter spells />
      </main>
    </div>
  );
}
