// apps/web/src/components/mechanics/mechanics-list.tsx
//
// Mechanics: what went wrong on the pull, who did it and whether it keeps happening. The API sorts the failures and
// words them (`GET .../mechanics`); this page lays them out and judges nothing.
//
//   the headline, and right under it how many failures there were, how many stand out and how many don't
//   a row for each mechanic that stands out, the most important first
//   every other mechanic by name, grouped by why it has no row
//
// A boss with no encounter file has its abilities by damage instead.

"use client";

import { isApiError } from "@khadbot/api-client";
import type { ReactNode } from "react";

import { usePull } from "@/components/pull/pull-context";
import { SectionCard } from "@/components/pull/section-card";
import { TabLink } from "@/components/pull/tab-link";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { ErrorState } from "@/components/shared/error-state";
import { MechanicIcon } from "@/components/shared/mechanic-tip";
import { SkeletonBlock, SkeletonCard } from "@/components/shared/skeletons";
import { useBossMechanics } from "@/components/summary/queries";
import { Words } from "@/components/summary/words";
import { formatCompact, pluralRounded } from "@/lib/format";
import { cn } from "@/lib/utils";

import { AbilitiesCard } from "./abilities";
import { restGroups } from "./logic";
import { COLUMNS, MechanicRow } from "./mechanic-row";
import { usePullMechanics, type PullMechanicsData } from "./queries";
import { UnderLimits } from "./under-limits";

/** The pull's mechanics once read; until then a placeholder, or why they couldn't be. */
export function WithMechanics({ children }: { children: (data: PullMechanicsData) => ReactNode }) {
  const { code, fight } = usePull();
  const mechanics = usePullMechanics(code, fight);
  if (mechanics.data) return children(mechanics.data);
  if (mechanics.isPending) {
    return (
      <div role="status" aria-busy="true" aria-label="Reading the pull's mechanics" className="flex flex-col gap-4">
        <SkeletonBlock height={30} width="60%" />
        <SkeletonBlock height={18} width="75%" />
        <SkeletonCard height={260} />
      </div>
    );
  }
  return (
    <ErrorState
      tone="bad"
      where="Mechanics"
      code={isApiError(mechanics.error) ? mechanics.error.code : "unexpected_error"}
      error={mechanics.error}
      title="This pull's mechanics couldn't be read"
      body="The other tabs still work."
      action={{ label: "Try again", onClick: () => void mechanics.refetch() }}
    />
  );
}

function Rows({ data }: { data: PullMechanicsData }) {
  const { code, group } = usePull();
  const rows = data.mechanics.filter((m) => m.group === "listed");
  const query = useBossMechanics(code, group?.encounter_id, group?.difficulty, rows.length > 0);
  const night = query.isError ? null : query.data;
  if (rows.length === 0) return null;
  return (
    <SectionCard title="What stands out" testId="mechanics-rows">
      <div className="@container -mx-1">
        <div aria-hidden className={cn(COLUMNS, "hidden px-3 pb-1.5 text-xs font-semibold text-mut @[860px]:grid")}>
          <span>Mechanic</span>
          <span>Each time it came up</span>
          <span>Who failed it</span>
          <span>Last pulls</span>
        </div>
        <ul className="m-0 list-none p-0">
          {rows.map((m) => (
            <MechanicRow key={m.mechanic_id} mechanic={m} night={night} />
          ))}
        </ul>
      </div>
    </SectionCard>
  );
}

function Rest({ data }: { data: PullMechanicsData }) {
  const { code, fight, names } = usePull();
  const groups = restGroups(data.mechanics);
  if (groups.length === 0) return null;
  return (
    <SectionCard title={data.mechanics.length > groups.flatMap((g) => g.mechanics).length ? "Every other mechanic" : "Every mechanic"} testId="mechanics-rest">
      <dl className="m-0 text-[13px]">
        {groups.map((g) => (
          <div
            key={g.id}
            data-group={g.id}
            className="grid grid-cols-1 gap-x-4 gap-y-1 border-t border-line px-2 py-2.5 sm:grid-cols-[210px_minmax(0,1fr)]"
          >
            <dt>
              {g.title}
              {g.note ? <span className="block text-xs text-mut">{g.note}</span> : null}
            </dt>
            <dd className="m-0 flex flex-wrap gap-x-5 gap-y-1.5">
              {g.mechanics.map((m) => (
                <span key={m.mechanic_id} data-mechanic={m.mechanic_id} className="inline-flex flex-wrap items-center gap-x-1.5">
                  <MechanicIcon facts={names.mechanicFacts(m.mechanic_id)} />
                  <span>
                    <TabLink
                      code={code}
                      fight={fight}
                      tab="mechanics"
                      subject={m.mechanic_id}
                      className="font-medium text-ink decoration-line hover:decoration-info"
                    >
                      {m.name}
                    </TabLink>
                    <UnverifiedTag verified={names.mechanicVerified(m.mechanic_id)} />
                  </span>
                  {g.id === "under" ? (
                    <span className="whitespace-nowrap text-mut">{pluralRounded(m.failures, "failure")}</span>
                  ) : null}
                  {g.id === "no_rule" && m.hits > 0 ? (
                    <span className="whitespace-nowrap text-mut">
                      {pluralRounded(m.hits, "hit")}, {formatCompact(m.damage)}
                    </span>
                  ) : null}
                </span>
              ))}
            </dd>
          </div>
        ))}
      </dl>
    </SectionCard>
  );
}

export function MechanicsList() {
  const { overview } = usePull();
  const cut = overview.outcome !== "kill" && overview.cutoff_ms !== null;
  return (
    <div className="flex flex-col gap-4" data-testid="section-mechanics">
      <WithMechanics>
        {(data) => (
          <>
            <h2
              className="m-0 font-display text-[26px] leading-[1.25] font-semibold"
              data-testid="mechanics-headline"
            >
              <Words sentence={data.headline} headline />
            </h2>
            {data.has_encounter_file ? (
              <>
                <UnderLimits data={data} />
                <Rows data={data} />
                <Rest data={data} />
              </>
            ) : (
              <>
                <p className="m-0 text-[15px] text-mut">
                  <Words sentence={data.summary} />
                </p>
                {data.taken ? (
                  <AbilitiesCard taken={data.taken} note={cut ? "until the wipe was decided" : undefined} />
                ) : null}
              </>
            )}
          </>
        )}
      </WithMechanics>
    </div>
  );
}
