// apps/web/src/components/pull/coverage-badge.tsx
//
// A pull's mechanic coverage (Full, Partial, None) as a badge with a tooltip listing the top unregistered abilities:
// the damage no encounter-file entry claims, which is what lowers coverage. The tooltip's list comes from the pull's
// overview; a rail row fetches it only when its tooltip opens.

"use client";

import { useState } from "react";

import { StatusBadge } from "@/components/shared/status-badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { formatPct } from "@/lib/format";
import type { PullOverviewData } from "@/lib/queries";

import { useLazyOverview } from "./queries";

/** How many abilities the tooltip names; Pull details lists every one. */
const TOP = 5;

type Coverage = "full" | "partial" | "none";

export function coverageExplanation(coverage: Coverage, unregistered: PullOverviewData["unregistered"] | undefined): string {
  if (coverage === "none") return "No encounter file for this boss and difficulty, so its mechanics aren't checked.";
  if (!unregistered) return "Loading the unregistered abilities…";
  if (unregistered.length === 0) return "No unregistered abilities: every damage source on this pull is claimed.";
  const more = unregistered.length - TOP;
  return `Top unregistered abilities: ${unregistered
    .slice(0, TOP)
    .map((u) => `${u.name ?? `Ability ${u.ability_id}`} ${formatPct(u.share_pct)}`)
    .join(", ")}${more > 0 ? `, and ${more} more` : ""}`;
}

export function CoverageBadge({
  code,
  fight,
  coverage,
  overview,
  prefix,
  label,
  focusable = false,
}: {
  code: string;
  fight: number;
  coverage: Coverage;
  /** The pull's overview when the caller has it; otherwise it is fetched when the tooltip opens. */
  overview?: PullOverviewData;
  /** "Coverage: " in the header; the rail shows the bare word. */
  prefix?: string;
  /** The badge's words in place of the coverage's own. */
  label?: string;
  /** The header's badge is a tab stop so the tooltip reaches the keyboard; a rail badge sits inside a link. */
  focusable?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const lazy = useLazyOverview(code, fight, !overview && open && coverage !== "none");
  const unregistered = (overview ?? lazy.data)?.unregistered;
  const status = `coverage-${coverage}` as const;
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger asChild>
        <span tabIndex={focusable ? 0 : undefined} data-testid="coverage-badge" className="inline-flex">
          <StatusBadge status={status}>{label ?? (prefix ? `${prefix}${coverage}` : undefined)}</StatusBadge>
        </span>
      </TooltipTrigger>
      <TooltipContent>{coverageExplanation(coverage, unregistered)}</TooltipContent>
    </Tooltip>
  );
}
