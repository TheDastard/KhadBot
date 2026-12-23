// apps/web/src/components/pull/cause.ts
//
// What ended a pull, in a few words, for a list of pulls: the rail's second line and the Summary's comparison. The
// words are the pull's story's (`short`), which the API stores with the pull; an answer the story isn't sure of keeps
// its "Probably". A pull whose cause isn't worked out, or was under rules that have changed, says that instead: it is
// not a pull with no clear cause.

import { formatClock } from "@/lib/format";

import type { ReportDetailData } from "./queries";

type PullSummary = ReportDetailData["groups"][number]["pulls"][number];
/** The part of a story, or of a pull's stored cause, that names what ended it. */
export type Cause = Pick<NonNullable<PullSummary["cause"]>, "short" | "basis" | "sure" | "cause">;

/** The kinds of cause whose words are an event ("Tank died"), not the name of a mechanic or ability. */
const EVENTS = new Set(["off", "tanks", "healing"]);

/** "Malignance", or "Probably Malignance" for a cause the story isn't sure of. */
export function causeWords({ short, basis, sure, cause }: Cause): string {
  if (basis !== "cause" || sure) return short;
  return `Probably ${EVENTS.has(cause ?? "") ? short.charAt(0).toLowerCase() + short.slice(1) : short}`;
}

/** The pull was over before it began: a reset, not a wipe to learn from. */
export function isReset({ basis }: Pick<Cause, "basis">): boolean {
  return basis === "short";
}

export interface EndedLine {
  text: string;
  /** `known`: the story's answer, which may be that there is no clear cause. */
  state: "known" | "pending" | "stale";
  /** Said on hover, for the two states that aren't an answer. */
  why?: string;
}

export function endedLine(
  pull: Pick<PullSummary, "outcome" | "duration_ms" | "cause" | "cause_state">,
): EndedLine {
  if (pull.outcome === "kill") return { text: `Killed in ${formatClock(pull.duration_ms)}`, state: "known" };
  if (pull.cause_state === "ready" && pull.cause) return { text: causeWords(pull.cause), state: "known" };
  return pull.cause_state === "stale"
    ? { text: "Cause out of date", state: "stale", why: "Worked out before KhadBot's rules last changed. Open the pull for the current answer." }
    : { text: "Cause not worked out yet", state: "pending", why: "Open the pull for its answer." };
}
