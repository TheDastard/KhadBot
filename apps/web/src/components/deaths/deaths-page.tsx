// apps/web/src/components/deaths/deaths-page.tsx
//
// The Deaths tab: the list, or one death's page (/deaths/{n}). Both read the pull's verdicts (GET .../deaths), which
// is where every word about a death comes from. A pull without the death the address names shows the list and says so.

"use client";

import { isApiError } from "@khadbot/api-client";

import { deathNumber } from "@/components/pull/logic";
import { usePull } from "@/components/pull/pull-context";
import { SubjectPage } from "@/components/pull/subject";
import { ErrorState } from "@/components/shared/error-state";
import { SkeletonBlock, SkeletonCard } from "@/components/shared/skeletons";
import { requestLimit } from "@/lib/errors";

import { DeathPage } from "./death-page";
import { DeathsList } from "./deaths-list";
import { usePullDeathVerdicts } from "./queries";

export function DeathsPage({ subject }: { subject: string | null }) {
  const { code, fight } = usePull();
  const deaths = usePullDeathVerdicts(code, fight);
  if (deaths.isPending) {
    return (
      <div role="status" aria-busy="true" aria-label="Loading the deaths" className="flex flex-col gap-4" data-testid="deaths-loading">
        <SkeletonBlock height={33} width="min(560px, 100%)" />
        <SkeletonCard height={220} />
        <SkeletonCard height={220} />
      </div>
    );
  }
  if (!deaths.data) {
    const limit = requestLimit(deaths.error);
    return (
      <ErrorState
        tone={limit ? "warn" : "bad"}
        where="Deaths"
        code={isApiError(deaths.error) ? deaths.error.code : "unexpected_error"}
        error={deaths.error}
        title={limit?.title ?? "This pull's deaths couldn't be read"}
        body={limit?.body ?? "The other tabs still work."}
        action={{ label: "Try again", onClick: () => void deaths.refetch() }}
      />
    );
  }
  const list = <DeathsList data={deaths.data} />;
  if (subject === null) return list;
  const n = /^[1-9]\d*$/.test(subject) ? Number(subject) : null;
  const death = deaths.data.deaths.find((d) => deathNumber(d.ref) === n);
  return (
    <SubjectPage
      found={death ? <DeathPage data={deaths.data} death={death} /> : null}
      missing={`This pull has no death ${subject}.`}
      list={list}
    />
  );
}
