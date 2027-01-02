// apps/web/src/components/mechanics/who-failed.tsx
//
// Players with the times they failed a mechanic; each time shows its moment in the pop-up replay.

"use client";

import { usePull } from "@/components/pull/pull-context";
import { FOCUS_BAR, FocusNote } from "@/components/pull/focus-mark";
import { PlayerLink } from "@/components/pull/player-link";
import { TimeLink } from "@/components/shared/time-link";
import { useFocusFollow } from "@/lib/focus";
import { pluralRounded } from "@/lib/format";
import { cn } from "@/lib/utils";

import { type FailedBy } from "./logic";
import { usePlayersById } from "./queries";

/** One line per player: their name, then every time. Nobody is hidden for the focus player, who is only marked. */
export function FailedByList({ by }: { by: readonly FailedBy[] }) {
  const { code } = usePull();
  const player = usePlayersById(code);
  const follow = useFocusFollow();
  return (
    <ul className="m-0 grid list-none grid-cols-1 gap-x-6 gap-y-0.5 p-0 @[640px]:grid-cols-2">
      {by.map((p) => {
        const who = p.actorId === null ? null : player(p.actorId);
        const mine = p.actorId !== null && p.actorId === follow;
        return (
          <li
            key={p.actorId ?? "none"}
            data-focus-player={mine || undefined}
            className={cn("flex min-w-0 flex-wrap items-baseline gap-x-2 text-[13px]", mine && cn(FOCUS_BAR, "pl-2"))}
          >
            <span className="min-w-28">
              {who ? (
                <PlayerLink name={who.name} className="inline-flex min-h-6 min-w-0 items-center" />
              ) : (
                <span className="text-mut">Charged to no one</span>
              )}
              {mine ? <FocusNote /> : null}
            </span>
            <span className="sr-only">{pluralRounded(p.failures, "failure")}:</span>
            {p.times.map((t) => (
              <span key={t.n} className="whitespace-nowrap">
                <TimeLink tMs={t.tMs} evidenceRef={t.ref} className="min-h-6" />
                {t.failures > 1 ? <span className="pl-1 text-xs text-mut">×{t.failures}</span> : null}
              </span>
            ))}
          </li>
        );
      })}
    </ul>
  );
}
