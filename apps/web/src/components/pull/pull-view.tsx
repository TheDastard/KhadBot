// apps/web/src/components/pull/pull-view.tsx
//
// The page inside the pull's frame, picked from the path (lib/pull-route.ts). The route is one optional catch-all, so
// changing tab changes only this component; an address under the pull that is no page of it gets a notice.

"use client";

import { usePathname } from "next/navigation";

import { DeathsPage } from "@/components/deaths/deaths-page";
import { PlayersPage } from "@/components/players/players-page";
import { ErrorState } from "@/components/shared/error-state";
import { SummaryPage } from "@/components/summary/summary-page";
import { parsePullPath, pullTabPath } from "@/lib/pull-route";

import { MechanicsPage, ReplayPage, ThroughputPage } from "./pages";
import { usePull } from "./pull-context";
import { useStartAtTop } from "./tab-navigation";

export function PullView() {
  const pathname = usePathname();
  const { code, fight } = usePull();
  const address = parsePullPath(pathname);
  useStartAtTop(pathname);
  switch (address?.tab) {
    case "summary":
      return <SummaryPage />;
    case "deaths":
      return <DeathsPage subject={address.subject} />;
    case "mechanics":
      return <MechanicsPage subject={address.subject} />;
    case "throughput":
      return <ThroughputPage subject={address.subject} />;
    case "players":
      return <PlayersPage subject={address.subject} />;
    case "replay":
      return <ReplayPage />;
    default:
      return (
        <ErrorState
          tone="info"
          where="Pull"
          title="This pull has no such page"
          body="The address may be mistyped, or from another version of KhadBot."
          action={{ label: "Open the summary", href: pullTabPath(code, fight, "summary") }}
        />
      );
  }
}
