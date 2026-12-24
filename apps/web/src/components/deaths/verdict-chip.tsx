// apps/web/src/components/deaths/verdict-chip.tsx
//
// A death's verdict as a word, with what the word means on hover. Red is a failure charged to the player and amber a
// cooldown question; "Raid problem" is neutral, since it marks nothing against them, and "No clear answer" is quiet:
// the log can't settle it, which is nobody's error.

import { cn } from "@/lib/utils";

import { VERDICT_MEANS, VERDICT_WORDS, type Verdict } from "./logic";

const TONE: Record<Verdict, string> = {
  avoidable: "bg-badt text-bad font-semibold",
  raid: "border border-line text-ink",
  survivable: "bg-warnt text-warn font-semibold",
  check: "border border-warn/40 text-warn",
  none: "bg-s2 text-mut",
};

export function VerdictChip({ verdict, className }: { verdict: Verdict; className?: string }) {
  return (
    <span
      data-verdict={verdict}
      title={VERDICT_MEANS[verdict]}
      className={cn("inline-block rounded-sm px-2 py-0.5 text-xs whitespace-nowrap", TONE[verdict], className)}
    >
      {VERDICT_WORDS[verdict]}
    </span>
  );
}
