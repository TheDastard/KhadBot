// apps/web/src/components/pull/header.tsx
//
// The pull header, one row: the boss's portrait, "Encounter" with "Difficulty · P2", Kill, Wipe or Reset, fight % left (the
// primary figure), length, phase (only on a fight with phases) and deaths; at the right the focus player, Copy link,
// the review state and Pull details (pull-details.tsx), which holds the rest. A warning that changes how far the page
// can be trusted stands in the row itself: partial or no mechanic coverage, and events that are missing or cut short.
// The row is the same on every tab, so nothing in it moves between them. Where the page is under about 1240 px wide (a
// 1440 px window with the rail open) the difficulty and pull go under the name, which leaves the row its room.

"use client";

import { useState } from "react";

import { ReviewButton } from "@/components/review";
import { BossPortrait, useBossArt } from "@/components/shared/boss-art";
import { FightPct } from "@/components/shared/fight-pct";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { formatClock } from "@/lib/format";
import { usePullTimeline, type PullOverviewData } from "@/lib/queries";

import { isReset } from "./cause";
import { CoverageBadge } from "./coverage-badge";
import { CopyLinkButton } from "./copy-link";
import { FocusPlayer } from "./focus-player";
import { deathCounts, deathsLine, incompleteData } from "./logic";
import { PullDetails } from "./pull-details";
import { difficultyLabel } from "./rail";
import type { PullContext } from "./use-pull-context";

export const FIGHT_PCT_HELP =
  "WarcraftLogs' fight percentage: how much of the whole fight was left, across every stage. Boss health is the main boss's own health.";

export function PullHeader({
  code,
  fight,
  overview,
  context,
}: {
  code: string;
  fight: number;
  overview: PullOverviewData;
  context: PullContext;
}) {
  const { group, summary, names } = context;
  const [detailsOpen, setDetailsOpen] = useState(false);
  const kill = overview.outcome === "kill";
  const name = group?.encounter_name ?? overview.encounter_name;
  const where = [group ? difficultyLabel(group) : "", summary?.label ?? ""].filter(Boolean).join(" · ");
  const { portraitSrc } = useBossArt(group?.encounter_id);
  const { total, before } = deathCounts(overview, summary);
  const phases = usePullTimeline(code, fight).data?.phases.length ?? 0;
  const phase = phases > 1 ? names.phaseShort(overview.phase_reached) : null;

  return (
    <div className="@container px-4 md:px-7">
      <div className="flex min-h-14 flex-wrap items-center gap-x-3 gap-y-1 py-1" data-testid="pull-header">
        <BossPortrait src={portraitSrc} width={64} />
        <h1 className="m-0 flex flex-col text-[22px] leading-tight @min-[1240px]:flex-row @min-[1240px]:items-baseline @min-[1240px]:gap-2">
          {name}
          {where ? <span className="font-sans text-sm leading-tight font-normal text-mut">{where}</span> : null}
        </h1>
        {summary?.cause && isReset(summary.cause) ? (
          <StatusBadge status="reset">{summary.cause.short}</StatusBadge>
        ) : (
          <StatusBadge status={kill ? "kill" : "wipe"} />
        )}
        {overview.boss_pct !== null && !kill ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <span tabIndex={0} data-testid="fight-pct" className="cursor-help text-sm font-semibold whitespace-nowrap">
                <FightPct pct={overview.boss_pct} kill={kill} /> <span className="font-normal text-mut">left</span>
              </span>
            </TooltipTrigger>
            <TooltipContent>{FIGHT_PCT_HELP}</TooltipContent>
          </Tooltip>
        ) : null}
        <span className="text-sm font-semibold">
          <span className="sr-only">Length </span>
          {formatClock(overview.duration_ms)}
        </span>
        {phase ? (
          <span className="text-sm whitespace-nowrap" title={names.phase(overview.phase_reached) ?? undefined}>
            <span className="sr-only">Phase reached </span>
            {phase}
          </span>
        ) : null}
        <span className="text-sm whitespace-nowrap text-mut" data-testid="deaths-line">
          {deathsLine(total, before)}
        </span>
        {overview.coverage !== "full" ? (
          <CoverageBadge
            code={code}
            fight={fight}
            coverage={overview.coverage}
            overview={overview}
            label={overview.coverage === "none" ? "No encounter file" : "Coverage: partial"}
            focusable
          />
        ) : null}
        {incompleteData(overview.anomalies) ? (
          <button type="button" className="cursor-pointer" onClick={() => setDetailsOpen(true)}>
            <StatusBadge status="stopped">Data incomplete</StatusBadge>
            <span className="sr-only">, open pull details</span>
          </button>
        ) : null}

        <div className="ml-auto flex flex-wrap items-center gap-2">
          <FocusPlayer code={code} />
          <CopyLinkButton />
          {/* Slot: review-button (components/review/): renders only with `features.reviews`. */}
          <ReviewButton code={code} fight={fight} />
          <PullDetails
            fight={fight}
            overview={overview}
            names={names}
            total={total}
            before={before}
            open={detailsOpen}
            onOpenChange={setDetailsOpen}
          >
            <Button variant="outline" size="sm" aria-label="Pull details">
              Details
            </Button>
          </PullDetails>
        </div>
      </div>
    </div>
  );
}
