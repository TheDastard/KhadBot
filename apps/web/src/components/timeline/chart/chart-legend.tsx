// apps/web/src/components/timeline/chart/chart-legend.tsx
//
// The chart's legend, one item per drawn channel's marks (and the selection's dimming), and the two-state buttons for
// what the chart draws beyond the channels ("Offensives per player", "Every player's personals").

"use client";

import { memo } from "react";

import { IconFallback } from "@/components/shared/ability-name";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import type { ChannelId } from "../channels";

export const Legend = memo(function Legend({ drawn }: { drawn: ReadonlySet<ChannelId> }) {
  const item = "inline-flex items-center gap-1.5";
  const casts = (["healer-cooldowns", "raid-defensives", "externals", "utility", "raid-buffs"] as const).some((id) =>
    drawn.has(id),
  );
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-mut">
      {drawn.has("mechanics") && (
        <>
          <span className={item}>
            <span className="inline-flex items-end gap-px">
              <span className="inline-block h-1.5 w-[3px] bg-bad" />
              <span className="inline-block h-3.5 w-[3px] bg-bad" />
            </span>
            Failing cluster, taller the more players failed
          </span>
          <span className={item}>
            <span className="inline-block h-3.5 min-w-3.5 rounded-sm bg-bad px-[3px] text-center font-mono text-[10px] leading-3.5 font-semibold text-s1">
              3
            </span>
            Failures in a cluster (outlined: a failure outside clusters)
          </span>
          <span className={item}>
            <span className="inline-block h-2 w-3.5 bg-mut opacity-50" />
            Mechanic activity, no failures
          </span>
          <span className={item}>
            <span className="inline-block h-[3px] w-5 rounded-[1px] bg-info opacity-75" />
            Debuff, landed to dispelled
          </span>
        </>
      )}
      {drawn.has("deaths") && (
        <>
          <span className={item}>
            <span className="inline-block h-3.5 w-[3px] bg-bad" />
            Death before cutoff
          </span>
          <span className={item}>
            <span className="inline-block h-3.5 w-[3px] bg-mut opacity-50" />
            Death after cutoff
          </span>
          <span className={item}>
            <span className="inline-flex flex-col items-center">
              <span className="mb-0.5 inline-block size-[7px] rounded-[1px] bg-warn" />
              <span className="inline-block h-2.5 w-[3px] bg-bad" />
            </span>
            Death with a personal defensive ready, not used
          </span>
        </>
      )}
      {drawn.has("damage-windows") && (
        <span className={item}>
          <span className="rounded-sm bg-okt px-1.5 font-semibold text-ok shadow-[inset_0_0_0_1px_var(--ok)]">✓ Covered</span>
          <span className="rounded-sm bg-badt px-1.5 font-semibold text-bad shadow-[inset_0_0_0_1px_var(--bad)]">✗ Missed</span>
          Damage window, first hit to last; · n ready: raid and external defensives ready, not used
        </span>
      )}
      {casts && (
        <span className={item}>
          <span className="relative inline-flex h-3.5 w-9 items-center">
            <span className="absolute inset-y-0.5 inset-x-0 rounded-sm bg-info/25" />
            <IconFallback size={16} className="relative" />
          </span>
          Cooldown: icon at the cast, tail for as long as it lasted; +N more: zoom in to see every cast
        </span>
      )}
      {drawn.has("raid-buffs") && (
        <span className={item}>
          <span className="inline-block h-3.5 w-5 border-x border-dashed border-acc bg-acc/10" />
          Raid buff (Bloodlust and its kin)
        </span>
      )}
      {drawn.has("burn-windows") && (
        <span className={item}>
          <span className="rounded-sm bg-warnt px-1.5 font-semibold text-warn shadow-[inset_0_0_0_1px_var(--warn)]">n held</span>
          <span className="rounded-sm bg-s2 px-1.5 font-semibold text-mut">n to check</span>
          <span className="rounded-sm bg-okt px-1.5 font-semibold text-ok">none held</span>
          Burn window: offensives ready the whole window and not cast are held; through an optimal window, a question
        </span>
      )}
      <span className={item}>
        <span className="inline-block h-2.5 w-3.5 rounded-sm border-2 border-acc" />
        Selected; markers it doesn&apos;t link to are dimmed
      </span>
    </div>
  );
});

/** A two-state button for what the chart draws (a pressed button shows a check as well as its colour). */
export function ViewToggle({
  pressed,
  onChange,
  children,
}: {
  pressed: boolean;
  onChange: (next: boolean) => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      type="button"
      variant="secondary"
      size="sm"
      aria-pressed={pressed}
      onClick={() => onChange(!pressed)}
      className={cn(pressed && "border-acc bg-acct")}
    >
      <span aria-hidden className="inline-block w-3 text-center">
        {pressed ? "✓" : ""}
      </span>
      {children}
    </Button>
  );
}
