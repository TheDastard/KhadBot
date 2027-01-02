// apps/web/src/components/summary/records.tsx
//
// The records behind a line, as evidence chips: the first, then how many more there are, which a press shows. A line
// can rest on a dozen deaths, and none of them may be out of reach.

"use client";

import { useState } from "react";

import { usePull } from "@/components/pull/pull-context";
import { RefChip } from "@/components/pull/ref-chip";
import { pluralWord } from "@/lib/format";
import { parseRef, refShortLabel } from "@/lib/refs";
import { cn } from "@/lib/utils";

function Chip({ evidenceRef, mechanicId }: { evidenceRef: string; mechanicId: string | null }) {
  const { names } = usePull();
  const parsed = parseRef(evidenceRef);
  if (parsed?.kind === "mech") {
    const facts = names.mechanicFacts(parsed.key);
    return <RefChip evidenceRef={evidenceRef} label={facts.name} mechanic={facts} />;
  }
  // An event of the line's own mechanic goes by its name; "event" says nothing.
  if (parsed?.kind === "event" && mechanicId) return <RefChip evidenceRef={evidenceRef} label={names.mechanic(mechanicId)} />;
  const label = parsed?.kind === "win" ? `window ${parsed.n}` : parsed ? refShortLabel(parsed) : evidenceRef;
  return <RefChip evidenceRef={evidenceRef} label={label} />;
}

export function Records({
  refs,
  mechanicId = null,
  open: startOpen = false,
  className,
}: {
  refs: readonly string[];
  /** The mechanic the line is about, when it is about one. */
  mechanicId?: string | null;
  /** Show them all from the start. */
  open?: boolean;
  className?: string;
}) {
  const [pressed, setPressed] = useState<boolean | null>(null);
  const open = pressed ?? startOpen;
  if (refs.length === 0) return null;
  const more = refs.length - 1;
  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)} data-records={refs.length}>
      {(open ? refs : refs.slice(0, 1)).map((r) => (
        <Chip key={r} evidenceRef={r} mechanicId={mechanicId} />
      ))}
      {more > 0 ? (
        <button
          type="button"
          aria-expanded={open}
          aria-label={open ? "Show fewer records" : `Show ${more} more ${pluralWord(more, "record")}`}
          onClick={() => setPressed(!open)}
          className="inline-flex min-h-[26px] cursor-pointer items-center rounded-sm px-1.5 text-xs text-mut hover:bg-s2 hover:text-ink"
        >
          {open ? "Fewer" : `+${more}`}
        </button>
      ) : null}
    </div>
  );
}
