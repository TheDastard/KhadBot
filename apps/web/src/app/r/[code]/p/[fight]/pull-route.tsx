// apps/web/src/app/r/[code]/p/[fight]/pull-route.tsx
//
// The pull route shell: reads the pull's digest and picks what the page shows.
//
//   digest loading         a skeleton the size of the pull page
//   digest written (200)   the pull's frame (components/pull/pull-frame.tsx) around the tab's page (`children`)
//   not written (404)      pull-not-loaded, when the server can open pulls (`features.ingest_jobs`); otherwise
//                          "Not available on this server yet"
//   any other error        an error state with the API's code
//
// The breadcrumb is "Raids / <code> / fight N" (the code is plain text: the night overview isn't built this round),
// and "Raids / Opening a pull" while a pull loads.

"use client";

import { isApiError } from "@khadbot/api-client";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { PullNotLoaded } from "@/components/open-pull/pull-not-loaded";
import { PullFrame } from "@/components/pull/pull-frame";
import { useNarrowWindow, useRailCollapsed } from "@/components/pull/rail-state";
import { ErrorState } from "@/components/shared/error-state";
import { requestLimit } from "@/lib/errors";
import { NotAvailable } from "@/components/shared/not-available";
import { SkeletonBlock, SkeletonCard } from "@/components/shared/skeletons";
import { Breadcrumb, PageColumn, TopBar } from "@/components/shared/top-bar";
import { usePullStoryEarly } from "@/components/summary/queries";
import { SummarySkeleton } from "@/components/summary/summary-skeleton";
import { usePullDamageTakenEarly } from "@/components/throughput/queries";
import { useFeature } from "@/lib/capabilities";
import { useFocusFull } from "@/lib/focus";
import { parsePullPath } from "@/lib/pull-route";
import { usePullDigest } from "@/lib/queries";

const NOT_LOADED = new Set(["pull_not_found", "report_not_found"]);

/** The fight ID of the route's `[fight]` segment, or null unless it is a whole non-negative number. */
export function parseFightParam(text: string): number | null {
  if (!/^\d{1,9}$/.test(text)) return null;
  return Number(text);
}

export function PullRoute({ code, fightParam, children }: { code: string; fightParam: string; children: ReactNode }) {
  const fight = parseFightParam(fightParam);
  if (fight === null) {
    return (
      <>
        <TopBar breadcrumb={<Breadcrumb items={[{ label: "Raids", href: "/" }, { label: "Not a pull" }]} />} />
        <PageColumn>
          <ErrorState
            tone="info"
            where="Pull"
            title="This isn't a pull's address"
            body="A pull's address is the report code and the fight number, such as /r/H7z1fqDXjRTFnbtg/p/15."
            action={{ label: "Back to Raids", href: "/" }}
          />
        </PageColumn>
      </>
    );
  }
  // Keyed so no pull's state or data ever shows under another's address.
  return (
    <PullRouteFor key={`${code}:${fight}`} code={code} fight={fight}>
      {children}
    </PullRouteFor>
  );
}

function PullRouteFor({ code, fight, children }: { code: string; fight: number; children: ReactNode }) {
  const full = useFocusFull();
  const canOpen = useFeature("ingest_jobs");
  const tab = parsePullPath(usePathname())?.tab;
  const summary = tab === "summary";
  const digest = usePullDigest(code, fight, { full, timelineAfter: summary });
  usePullStoryEarly(code, fight, summary);
  usePullDamageTakenEarly(code, fight, tab === "throughput");

  const pullCrumbs = (
    <Breadcrumb items={[{ label: "Raids", href: "/" }, { label: code, mono: true }, { label: `fight ${fight}` }]} />
  );

  if (digest.isPending) return <PullRouteSkeleton breadcrumb={pullCrumbs} summary={summary} />;

  if (digest.isError) {
    const error = digest.error;
    if (isApiError(error) && error.status === 404 && NOT_LOADED.has(error.code)) {
      if (canOpen) {
        return (
          <>
            <TopBar breadcrumb={<Breadcrumb items={[{ label: "Raids", href: "/" }, { label: "Opening a pull" }]} />} />
            {/* Slot: pull-not-loaded (components/open-pull/). Keyed so another pull starts afresh. */}
            <PullNotLoaded key={`${code}:${fight}`} code={code} fight={fight} />
          </>
        );
      }
      return (
        <>
          <TopBar breadcrumb={pullCrumbs} />
          <PageColumn>
            <NotAvailable
              area="Opening pulls"
              detail={`Fight ${fight} of ${code} isn't loaded on this server, and this server can't load pulls.`}
            />
          </PageColumn>
        </>
      );
    }
    const code_ = isApiError(error) ? error.code : "unexpected_error";
    const unreachable = code_ === "api_unreachable";
    const limit = requestLimit(error);
    return (
      <>
        <TopBar breadcrumb={pullCrumbs} />
        <PageColumn>
          <ErrorState
            tone="bad"
            where="Pull"
            code={code_}
            error={error}
            title={
              limit
                ? limit.title
                : unreachable
                ? "KhadBot isn't responding"
                : code_ === "wcl_unavailable"
                  ? "KhadBot can't connect to WarcraftLogs"
                  : "This pull couldn't be shown"
            }
            body={limit ? limit.body : unreachable ? "Check your connection, then try again." : (error as Error).message}
            action={{ label: unreachable ? "Retry" : "Try again", onClick: () => void digest.refetch() }}
          />
        </PageColumn>
      </>
    );
  }

  return (
    <>
      <TopBar breadcrumb={pullCrumbs} />
      {/* Slot: pull-body, filled by the pull's frame (components/pull/), which places the tab's page. */}
      <PullFrame code={code} fight={fight} digest={digest.data}>
        {children}
      </PullFrame>
    </>
  );
}

/** The pull page's shape while its digest loads: rail, header, then the Summary's shape or a timeline and sections. */
export function PullRouteSkeleton({ breadcrumb, summary = false }: { breadcrumb?: ReactNode; summary?: boolean }) {
  const { collapsed: railSetting } = useRailCollapsed();
  const collapsed = useNarrowWindow() || railSetting;
  return (
    <>
      <TopBar breadcrumb={breadcrumb} />
      <div
        role="status"
        aria-busy="true"
        aria-label="Loading the pull"
        className={collapsed ? "grid grid-cols-[52px_minmax(0,1fr)]" : "grid grid-cols-[240px_minmax(0,1fr)]"}
      >
        <div
          className={`flex min-h-[calc(100vh-57px)] flex-col gap-2 border-r border-line bg-s1 py-5 ${collapsed ? "items-center px-1.5" : "px-3"}`}
        >
          {Array.from({ length: 6 }, (_, i) => (
            <SkeletonBlock key={i} height={collapsed ? 28 : 44} width={collapsed ? 40 : "100%"} />
          ))}
        </div>
        <div className="flex min-w-0 flex-col gap-4 px-4 pt-6 md:px-7">
          <SkeletonCard height={140} />
          {summary ? (
            <SummarySkeleton />
          ) : (
            <>
              <SkeletonBlock height={420} />
              <SkeletonCard height={300} />
            </>
          )}
        </div>
      </div>
    </>
  );
}
