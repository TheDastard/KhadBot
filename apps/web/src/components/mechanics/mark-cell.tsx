// apps/web/src/components/mechanics/mark-cell.tsx
//
// How one time, or one pull, went: a small box told apart by its mark and outline, with colour only repeating it.
//
//   failed        the number of failures, bold on a solid fill
//   clean         a tick, thin outline
//   unresolved    a question mark, dashed outline: the pull ended first
//   none          a dash, no box: it didn't come up
//   blank         nothing: no failure logged, where the log can't show a clean one
//   not ready     three dots, dotted outline: the pull isn't worked out (`mark` null)
//
// After the pull was decided the same mark is muted on hatching, and counts nowhere. The box holds no words for a
// screen reader: whoever draws it names it.

import { cn } from "@/lib/utils";

import type { Mark } from "./logic";

export function MarkCell({
  mark,
  failures = 0,
  afterWipe = false,
  mine = false,
  words,
  className,
}: {
  mark: Mark | null;
  failures?: number;
  afterWipe?: boolean;
  /** The focus player failed it: a second outline. */
  mine?: boolean;
  /** Said beside the mark, where there is room. */
  words?: string;
  className?: string;
}) {
  const text = { failed: String(failures || "×"), clean: "✓", unresolved: "?", none: "–", blank: "" };
  return (
    <span
      aria-hidden
      data-mark={mark ?? "not-ready"}
      data-after-wipe={afterWipe || undefined}
      data-mine={mine || undefined}
      className={cn(
        "inline-flex h-[22px] min-w-[22px] items-center justify-center gap-1 rounded-sm border px-1 font-mono text-xs leading-none",
        mark === null && "border-dotted border-mut text-mut",
        mark === "failed" && !afterWipe && "border-bad bg-bad font-bold text-s1",
        mark === "clean" && "border-line text-ok",
        mark === "unresolved" && "border-dashed border-mut text-mut",
        (mark === "none" || mark === "blank") && "border-transparent text-mut",
        afterWipe && "border-line text-mut [background:repeating-linear-gradient(135deg,var(--s3)_0_3px,transparent_3px_6px)]",
        mine && "ring-2 ring-acc ring-offset-1 ring-offset-s1",
        className,
      )}
    >
      {mark === null ? "···" : text[mark]}
      {words ? " " : null}
      {words ? <span className="font-sans font-medium whitespace-nowrap">{words}</span> : null}
    </span>
  );
}
