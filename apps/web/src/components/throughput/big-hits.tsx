// apps/web/src/components/throughput/big-hits.tsx
//
// The heaviest damage outside the known windows: when, how much against the raid's health, and the raid cooldowns that
// met it. What caused it isn't named, because the log and the encounter file don't say. The limits come with the answer.

"use client";

import { SectionCard } from "@/components/pull/section-card";
import { TimeLink } from "@/components/shared/time-link";
import { Records } from "@/components/summary/records";
import { sentenceText } from "@/components/summary/words";
import { formatClock } from "@/lib/format";

import { Sentences } from "./answer";
import { Fold } from "./fold";
import { bigHitGroups } from "./logic";
import type { BigHit, DamageTakenData } from "./queries";

function Rows({ hits }: { hits: readonly BigHit[] }) {
  return (
    <ul className="m-0 flex list-none flex-col p-0">
      {hits.map((h) => (
        <li
          key={h.t_ms}
          data-big-hit={h.t_ms}
          className="grid grid-cols-[76px_minmax(0,1fr)] items-start gap-x-3 gap-y-1 border-t border-line py-2 text-sm sm:grid-cols-[76px_minmax(0,1fr)_auto]"
        >
          <span className="text-[13px] leading-6">
            <TimeLink tMs={h.t_ms} text={formatClock(h.t_ms)} evidenceRef={h.casts[0] ?? null} caption={h.sentences[0] ? sentenceText(h.sentences[0]) : null} />
          </span>
          <p className="m-0 min-w-0 leading-6">
            <Sentences of={h.sentences} />
          </p>
          <Records refs={h.casts} className="col-start-2 max-w-60 self-start sm:col-start-3 sm:justify-end" />
        </li>
      ))}
    </ul>
  );
}

export function BigHitsCard({ data }: { data: DamageTakenData }) {
  const title = data.windows.length > 0 ? "Other big hits" : "Big hits";
  if (data.raid_health === null) {
    return (
      <SectionCard title={title} testId="section-big-hits">
        <p className="m-0 text-[13px] text-mut">
          The log doesn&apos;t show enough health to say which damage was big for this raid, so none is marked.
        </p>
      </SectionCard>
    );
  }
  if (data.big_hits.length === 0) return null;
  const { shown, folded } = bigHitGroups(data.big_hits);
  const { big_share: share, span_s: span } = data.limits;
  return (
    <SectionCard
      title={title}
      note={`No known window covers these · ${Math.round(share * 100)}% of the raid's health or more in ${span} seconds`}
      testId="section-big-hits"
    >
      <Rows hits={shown} />
      {folded.length > 0 ? (
        <Fold label={`${folded.length} smaller`}>
          <Rows hits={folded} />
        </Fold>
      ) : null}
    </SectionCard>
  );
}
