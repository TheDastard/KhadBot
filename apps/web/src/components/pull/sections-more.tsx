// apps/web/src/components/pull/sections-more.tsx
//
// The pull's review on Summary: its cached findings with their confidence and "Out of date" (review answer 12).

"use client";

import { StatusBadge } from "@/components/shared/status-badge";
import { parseRef, refShortLabel } from "@/lib/refs";

import type { FindingsData } from "./queries";
import { RefChip } from "./ref-chip";
import { SectionCard } from "./section-card";

// ---------------------------------------------------------------------------
// Findings
// ---------------------------------------------------------------------------

export function FindingsSection({ findings }: { findings: FindingsData }) {
  const entries = findings.findings.filter((f) => f.findings.length > 0);
  return (
    <SectionCard title="Review" testId="section-findings">
      {entries.map((entry) => (
          <div key={entry.cache_key} className="flex flex-col gap-2">
            {entry.stale ? (
              <p className="m-0 flex flex-wrap items-center gap-2 text-[13px] text-mut">
                <StatusBadge status="out-of-date" />
                Out of date: the data or encounter file changed since this was cached.
              </p>
            ) : null}
            {entry.findings.map((f) => (
              <article
                key={f.id}
                className="flex flex-col gap-1.5 rounded-sm border border-line bg-s2 px-3 py-2.5 text-sm"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={`confidence-${f.confidence}`} />
                  {f.scope === "cross_pull" ? <span className="text-xs text-mut">Across pulls</span> : null}
                </div>
                <p className="m-0">{f.claim}</p>
                <div className="flex flex-wrap gap-1.5">
                  {f.refs.map((r) => {
                    const parsed = parseRef(r);
                    return <RefChip key={r} evidenceRef={r} label={parsed ? refShortLabel(parsed) : r} />;
                  })}
                </div>
              </article>
            ))}
            {entry.unknowns.length ? (
              <p className="m-0 text-xs text-mut">Not known: {entry.unknowns.join(" · ")}</p>
            ) : null}
          </div>
        ))}
    </SectionCard>
  );
}
