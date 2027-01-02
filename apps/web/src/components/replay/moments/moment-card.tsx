// apps/web/src/components/replay/moments/moment-card.tsx
//
// The card for a selected moment (`?ref`) that is no key moment (why-card.tsx has those): its kind, title and time (a link back to it, after the replay has moved on); who it involves; the
// rule or check behind it (a mechanic's failure rule in plain words, the distance a position rule measured, a
// finding's confidence, or that the record is a plain recorded event); where it is on the floor, or that its record has
// no place; its ref chip (which opens the record in the detail window like every chip) and "Open evidence", which opens
// it in the inspector beside the replay (panel/open-request.ts). A ref with no moment in the list (a cooldown cast from
// a chip, say) still gets a card from the replay's own selection.

"use client";

import { openEvidence } from "@/components/panel/open-request";
import { EvidenceChip } from "@/components/shared/evidence-chip";
import { TimeLink } from "@/components/shared/time-link";
import { formatClockTenths } from "@/lib/format";
import { parseRef, refShortLabel } from "@/lib/refs";
import { cn } from "@/lib/utils";

import { distanceLabel } from "../failure-geometry";
import type { Moment, MomentKind } from "./marks";
import type { Selection, SelectionKind } from "../selection";

const SELECTION_LABEL: Record<SelectionKind, string> = {
  cluster: "Mechanic",
  failure: "Failure",
  "failed-hit": "Failure",
  cast: "Cast",
  death: "Death",
  dispel: "Dispel",
  cooldown: "Cooldown",
  window: "Damage window",
  burn: "Burn window",
  event: "Event",
};

const MOMENT_LABEL: Record<MomentKind, string> = { failure: "Failure", death: "Death", finding: "Finding", cast: "Cast" };

const TAG: Record<string, string> = {
  Failure: "bg-badt text-bad",
  Death: "border border-line text-ink",
  Finding: "bg-infot text-info",
  Cast: "bg-warnt text-warn",
};

export interface CardFacts {
  kind: string;
  title: string;
  tMs: number | null;
  body: string | null;
  /** The rule or check behind it, in words. */
  check: string;
  /** Where it is on the floor, in words. */
  where: string;
}

/** What the card says, from the selected moment (when the list has one) and the replay's selection. */
export function cardFacts(
  moment: Moment | null,
  selection: Selection | null,
  failureSummary: (mechanicId: string) => string | null,
): CardFacts {
  const kind = moment ? MOMENT_LABEL[moment.kind] : selection ? SELECTION_LABEL[selection.kind] : "Record";
  const title = moment?.title ?? selection?.label ?? "";
  const tMs = moment?.tMs ?? selection?.tMs ?? null;
  let check: string;
  if (moment?.kind === "finding") {
    check = moment.confidence ? `Reviewed finding · ${moment.confidence} confidence` : "Reviewed finding";
  } else if (selection?.geometry) {
    check = `Measured by the rule: ${distanceLabel(selection.geometry.distanceYd)}`;
  } else if (moment?.mechanicId && (moment.kind === "failure" || moment.kind === "cast")) {
    check = failureSummary(moment.mechanicId) ?? "The mechanic's failure rule";
  } else if (moment?.kind === "death" || selection?.kind === "death") {
    check = "Recorded death";
  } else {
    check = "Recorded in the log";
  }
  const placed = selection?.spots.length ?? 0;
  const where = !selection
    ? "No time on the replay: this record isn't on the pull's timeline"
    : placed > 0
      ? `Shown on the floor at ${formatClockTenths(selection.tMs)}`
      : "No place on the floor: its record has no position";
  const body = moment ? (moment.kind === "finding" ? null : moment.sub) : selection?.involved.length ? selection.involved.join(", ") : null;
  return { kind, title, tMs, body, check, where };
}

/** A record's chip, and the button that opens it beside the replay. */
export function RecordLinks({ evidenceRef, cluster, failure }: { evidenceRef: string; cluster: number | null; failure: number | null }) {
  const parsed = parseRef(evidenceRef);
  return (
    <>
      <EvidenceChip evidenceRef={evidenceRef} label={parsed ? refShortLabel(parsed) : undefined} />
      <button
        type="button"
        onClick={() => openEvidence(evidenceRef, cluster, failure)}
        className="ml-auto rounded-sm border border-line px-2.5 py-1 text-[13px] text-ink hover:bg-s3"
      >
        Open evidence
      </button>
    </>
  );
}

export function MomentCard({
  evidenceRef,
  cluster,
  failure = null,
  moment,
  selection,
  failureSummary,
}: {
  evidenceRef: string;
  cluster: number | null;
  failure?: number | null;
  moment: Moment | null;
  selection: Selection | null;
  failureSummary: (mechanicId: string) => string | null;
}) {
  const facts = cardFacts(moment, selection, failureSummary);
  return (
    <section
      aria-label={`Selected moment: ${facts.title}`}
      data-testid="replay-moment-card"
      className="mx-3 mt-2 mb-3 flex flex-col gap-2 rounded-sm border border-line bg-s2 px-3.5 py-3"
    >
      <div className="flex items-center gap-2">
        <span className={cn("rounded-sm px-1.5 py-px font-mono text-[11px]", TAG[facts.kind] ?? "border border-line text-ink")}>
          {facts.kind}
        </span>
        <span className="min-w-0 flex-1 font-semibold break-words">{facts.title}</span>
        {facts.tMs !== null && <TimeLink tMs={facts.tMs} evidenceRef={evidenceRef} cluster={cluster} failure={failure} className="text-xs text-mut" />}
      </div>
      {facts.body && <p className="m-0 text-[13px] leading-[1.45]">{facts.body}</p>}
      <p className="m-0 text-xs text-mut" data-testid="replay-moment-where">
        {facts.where}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-full border border-ok/40 px-2 py-0.5 text-xs text-ok" data-testid="replay-moment-check">
          {facts.check}
        </span>
        <RecordLinks evidenceRef={evidenceRef} cluster={cluster} failure={failure} />
      </div>
    </section>
  );
}
