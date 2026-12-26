// apps/web/src/components/players/players-page.tsx
//
// The Players tab: the list, or one player's page (/players/{actor id}). Both are put together from what the other
// pages read: the pull's mechanics (who was in it, their roles and failures), its death verdicts and its timeline. A
// player keeps their page on another pull; on one they weren't in, the list stands in and says so.

"use client";

import { isApiError } from "@khadbot/api-client";
import { useMemo } from "react";

import { usePullDeathVerdicts } from "@/components/deaths/queries";
import { usePullMechanics } from "@/components/mechanics/queries";
import { usePull } from "@/components/pull/pull-context";
import { SubjectPage } from "@/components/pull/subject";
import { ErrorState } from "@/components/shared/error-state";
import { Notice } from "@/components/shared/notice";
import { SkeletonBlock, SkeletonCard } from "@/components/shared/skeletons";
import { requestLimit } from "@/lib/errors";
import { usePlayers, usePullTimeline } from "@/lib/queries";

import { listOrder, playerFacts } from "./logic";
import { PlayerPage } from "./player-page";
import { PlayersList } from "./players-list";

export function PlayersPage({ subject }: { subject: string | null }) {
  const { code, fight } = usePull();
  const mechanics = usePullMechanics(code, fight);
  const deaths = usePullDeathVerdicts(code, fight);
  const timeline = usePullTimeline(code, fight);
  const report = usePlayers(code).data?.players;
  const facts = useMemo(
    () => (mechanics.data ? playerFacts(mechanics.data, deaths.data?.deaths ?? [], timeline.data?.cooldowns) : null),
    [mechanics.data, deaths.data, timeline.data],
  );

  if (mechanics.isError) {
    const limit = requestLimit(mechanics.error);
    return (
      <ErrorState
        tone={limit ? "warn" : "bad"}
        where="Players"
        code={isApiError(mechanics.error) ? mechanics.error.code : "unexpected_error"}
        error={mechanics.error}
        title={limit?.title ?? "This pull's players couldn't be read"}
        body={limit?.body ?? "The other tabs still work."}
        action={{ label: "Try again", onClick: () => void mechanics.refetch() }}
      />
    );
  }
  // The deaths are waited for, so no page says for a moment that nothing stands out before it knows.
  if (!mechanics.data || !facts || deaths.isPending || timeline.isPending) {
    return (
      <div role="status" aria-busy="true" aria-label="Reading the players" className="flex flex-col gap-4">
        <SkeletonBlock height={33} width="min(560px, 100%)" />
        <SkeletonCard height={320} />
      </div>
    );
  }
  const deathsKnown = !!deaths.data;
  const hasFile = mechanics.data.has_encounter_file;
  const unread = deathsKnown ? null : (
    <Notice boxed tone="warn">
      This pull&apos;s deaths couldn&apos;t be read, so none is shown here.{" "}
      <button type="button" className="cursor-pointer text-info underline" onClick={() => void deaths.refetch()}>
        Try again
      </button>
    </Notice>
  );
  const list = <PlayersList mechanics={mechanics.data} players={facts} deathsKnown={deathsKnown} />;
  if (subject === null) {
    return (
      <>
        {unread}
        {list}
      </>
    );
  }
  const found = facts.find((p) => String(p.player.actor_id) === subject);
  const name = report?.find((p) => String(p.id) === subject)?.name;
  return (
    <>
      {unread}
      <SubjectPage
        found={found ? <PlayerPage p={found} order={listOrder(facts)} hasFile={hasFile} deathsKnown={deathsKnown} /> : null}
        missing={name ? `${name} wasn't in this pull.` : `This pull has no player ${subject}.`}
        list={list}
      />
    </>
  );
}
