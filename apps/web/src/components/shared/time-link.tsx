// apps/web/src/components/shared/time-link.tsx
//
// A time in the pull that shows its moment: mono text with a small play mark. Pressing it opens the pop-up replay
// there (components/panel/open-request.ts), or on the Replay tab moves that replay; the page's playhead goes to it
// either way. Give it the record the time belongs to, which the window's Evidence view then shows, and what happens
// then when the row says more than the record.
//
// A table can hold hundreds, so it is a plain button: no hooks, subscriptions or requests. Times inside a chip, ranges,
// durations and live clocks are not time links (docs/decisions/web-replay.md, WEB-84).
//
//   <TimeLink tMs={d.t_ms} evidenceRef={d.ref} />

import { openMoment } from "@/components/panel/open-request";
import { formatClockTenths } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface TimeLinkProps {
  /** The moment, fight ms. */
  tMs: number;
  /** The record it belongs to, if any, at a mechanic's cluster or failure outside clusters (1-based). */
  evidenceRef?: string | null;
  cluster?: number | null;
  failure?: number | null;
  /** What happens then, in a sentence. */
  caption?: string | null;
  /** The visible time; m:ss.t unless given. */
  text?: string;
  className?: string;
}

export function TimeLink({ tMs, evidenceRef = null, cluster, failure, caption, text = formatClockTenths(tMs), className }: TimeLinkProps) {
  return (
    <button
      type="button"
      data-time-link={Math.round(tMs)}
      data-time-ref={evidenceRef ?? undefined}
      aria-label={`${text}, show on the replay`}
      title="Show this moment on the replay"
      onClick={() => openMoment({ tMs, ref: evidenceRef, cluster, failure, caption })}
      className={cn(
        "-mx-1 inline-flex cursor-pointer items-center gap-1 rounded-sm px-1 font-mono whitespace-nowrap text-inherit hover:bg-infot hover:text-ink",
        className,
      )}
    >
      <svg width="7" height="8" viewBox="0 0 7 8" aria-hidden className="shrink-0 fill-info">
        <path d="M0 0v8l7-4z" />
      </svg>
      {text}
    </button>
  );
}
