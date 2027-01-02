// apps/web/src/components/shared/availability.tsx
//
// The words and marks for cooldown availability (ready but unused at a damage window or a death, held through a burn
// window, spent shortly before either), shared by the timeline's tooltips and the detail window's views so both say
// the same thing. A ready or held cooldown is the finding: a warn square, never the failure red, which stays with a
// missed window and a death. A spent-before item is `exact` (the build's shortest cooldown proves it was down) or a
// `prompt`: a proc could have brought it back, so it is asked as a question in its own muted "To check" group, marked
// with a dashed "?", and never counted with the findings.
//
// A burn window's `stakes` decides what a held offensive is. Through a `critical` window (missing it wipes the raid)
// it is a missed use, a finding with the warn square; through an `optimal` one (using it eases or shortens the fight)
// it is a question, shown like a prompt: muted, under "To check", with the dashed "?", never counted as held.

import type { Schema } from "@khadbot/api-client";

import { formatClockTenths, formatSeconds } from "@/lib/format";
import { cn } from "@/lib/utils";

export type Stakes = Schema<"BurnMarker">["stakes"];

/** A burn window's stakes in words: "Critical" or "Optimal". */
export const STAKES_TEXT: Record<Stakes, string> = { critical: "Critical", optimal: "Optimal" };

/** What the stakes mean for an offensive held through the window. */
export const STAKES_WHY: Record<Stakes, string> = {
  critical: "Missing this window wipes the raid, so an offensive held through it is a missed use.",
  optimal: "Using this window eases or shortens the fight, so an offensive held through it is a question, not a failure.",
};

/** Whether a held offensive is a finding (a critical window) rather than a question (an optimal one). */
export function heldIsFinding(stakes: Stakes): boolean {
  return stakes === "critical";
}

/** The held count in words: "2 held" through a critical window, "2 to check" through an optimal one, "none held". */
export function heldText(stakes: Stakes, count: number): string {
  if (!count) return "none held";
  return heldIsFinding(stakes) ? `${count} held` : `${count} to check`;
}

/** How the player knows the spell (`known_by`), in words. */
export const KNOWN_BY_TEXT: Record<"cast" | "talent" | "baseline", string> = {
  cast: "cast this pull",
  talent: "talent",
  baseline: "baseline",
};

/** "59.6 s before". */
export function secondsBefore(beforeMs: number): string {
  return `${formatSeconds(beforeMs)} before`;
}

/** The cast's time, from the moment it was measured against and `before_ms`: "cast 3:44.9". */
export function castAtText(momentMs: number, beforeMs: number): string {
  return `cast ${formatClockTenths(momentMs - beforeMs)}`;
}

/** Items grouped by spell name, groups and items in first-seen order. */
export function bySpell<T extends { spell_name: string }>(items: readonly T[]): Array<[string, T[]]> {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const group = groups.get(item.spell_name);
    if (group) group.push(item);
    else groups.set(item.spell_name, [item]);
  }
  return [...groups];
}

interface Certain {
  certainty: "exact" | "prompt";
}

/** The spent-before items the build proves were on cooldown. */
export function exactSpent<T extends Certain>(items: readonly T[]): T[] {
  return items.filter((i) => i.certainty === "exact");
}

/** The spent-before items a proc could have brought back: questions for the reviewer. */
export function promptSpent<T extends Certain>(items: readonly T[]): T[] {
  return items.filter((i) => i.certainty === "prompt");
}

/** The warn square beside a ready, unused or held group. */
export function ReadyMark({ className }: { className?: string }) {
  return <span aria-hidden data-ready-mark="" className={cn("inline-block size-[7px] shrink-0 rounded-[1px] bg-warn", className)} />;
}

/** The dashed "?" beside a question. */
export function AskMark({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      data-ask-mark=""
      className={cn(
        "inline-flex size-4 shrink-0 items-center justify-center rounded-sm border border-dashed border-mut font-mono text-[11px] font-medium text-mut",
        className,
      )}
    >
      ?
    </span>
  );
}
