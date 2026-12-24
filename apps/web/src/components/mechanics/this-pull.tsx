// apps/web/src/components/mechanics/this-pull.tsx
//
// Each time the mechanic came up on this pull: when, how it went, the number its rule measured and who it was charged
// to, those that stand out apart from those under the limits. The clean ones are counted and open below the rest, so a
// failure is never past a run of them. Times from after the wipe show with the pull's switch, and are counted without
// it.

"use client";

import { useState } from "react";

import { usePull } from "@/components/pull/pull-context";
import { RefChip } from "@/components/pull/ref-chip";
import { SectionCard, TableBox, Th } from "@/components/pull/section-card";
import { PlayerName } from "@/components/shared/player-name";
import { TimeLink } from "@/components/shared/time-link";
import { useFocusActions, useFocusFollow } from "@/lib/focus";
import { cn } from "@/lib/utils";

import { failuresAt } from "./logic";
import { MarkCell } from "./mark-cell";
import { chargedAt, measuredText } from "./page-logic";
import { usePlayersById, type MechanicTime, type PullMechanic } from "./queries";

const OUTCOME = { failed: "Failed", clean: "Clean", unresolved: "Not settled when the pull ended" };

function Row({ time: o, mechanic, measured }: { time: MechanicTime; mechanic: PullMechanic; measured: boolean }) {
  const { code } = usePull();
  const player = usePlayersById(code);
  const follow = useFocusFollow();
  return (
    <tr data-time={o.n} className={cn("border-t border-line align-top", o.after_wipe && "text-mut")}>
      <td className="px-2 py-2 whitespace-nowrap">
        <TimeLink tMs={o.t_ms} evidenceRef={o.ref} className="min-h-6" />
      </td>
      <td className="px-2 py-2">
        <span className="flex items-center gap-2">
          <MarkCell mark={o.outcome} failures={failuresAt(o)} afterWipe={o.after_wipe} />
          <span>
            {OUTCOME[o.outcome]}
            {o.after_wipe ? ", after the wipe" : ""}
          </span>
        </span>
      </td>
      {measured ? <td className="px-2 py-2 pt-2.5">{measuredText(mechanic, o)}</td> : null}
      {mechanic.charges ? (
        <td className="px-2 py-2 pt-2.5">
          {chargedAt(o).map((g) => (
            <p key={g.words} className="m-0">
              <span className="text-mut">{g.words}: </span>
              {g.players.map((p, i) => {
                const { name, playerClass } = player(p.actorId);
                return (
                  <span key={p.actorId} className={cn(p.actorId === follow && "underline decoration-acc decoration-2 underline-offset-2")}>
                    {i > 0 ? ", " : ""}
                    <PlayerName name={name} playerClass={playerClass} />
                    {p.failures > 1 ? ` ×${p.failures}` : ""}
                  </span>
                );
              })}
            </p>
          ))}
        </td>
      ) : null}
      <td className="px-2 py-2 text-right">
        <RefChip evidenceRef={o.ref} label="event" />
      </td>
    </tr>
  );
}

export function ThisPull({ mechanic }: { mechanic: PullMechanic }) {
  const { full } = usePull();
  const { setFull } = useFocusActions();
  const [withClean, setWithClean] = useState(false);
  const late = mechanic.occurrences.filter((o) => o.after_wipe).length;
  const rows = full ? mechanic.occurrences : mechanic.occurrences.filter((o) => !o.after_wipe);
  const clean = rows.filter((o) => o.outcome === "clean").length;
  const shown = withClean ? rows : rows.filter((o) => o.outcome !== "clean");
  const measured = shown.some((o) => measuredText(mechanic, o) !== null);
  return (
    <SectionCard title="This pull" testId="mechanic-pull">
      {shown.length > 0 ? (
        <TableBox minWidth={mechanic.charges ? 520 : 400} label="Each time it came up on this pull">
          <thead>
            <tr>
              <Th>Time</Th>
              <Th>How it went</Th>
              {measured ? <Th>Measured</Th> : null}
              {mechanic.charges ? <Th>{mechanic.rule === "debuff_duration_gt" ? "On whom" : "Who"}</Th> : null}
              <Th hidden>Evidence</Th>
            </tr>
          </thead>
          <tbody>
            {shown.map((o) => (
              <Row key={o.n} time={o} mechanic={mechanic} measured={measured} />
            ))}
          </tbody>
        </TableBox>
      ) : (
        <p className="m-0 text-[13px] text-mut">
          {mechanic.basis === "failures_only"
            ? "No failure logged. The log shows this mechanic only when it is failed."
            : clean > 0
              ? `Clean ${clean === 1 ? "the one time" : `all ${clean} times`} it came up.`
              : late > 0
                ? "It came up only after the wipe was decided."
                : "It didn’t come up."}
        </p>
      )}
      <div className="flex flex-wrap gap-x-4 px-2 text-[13px] empty:hidden">
        {clean > 0 ? (
          <button type="button" aria-expanded={withClean} onClick={() => setWithClean(!withClean)} className="min-h-6 cursor-pointer text-info hover:underline">
            {withClean ? "Hide" : "Show"} the {clean === 1 ? "clean one" : `${clean} clean ones`}
          </button>
        ) : null}
        {late > 0 && !full ? (
          <button type="button" onClick={() => setFull(true)} className="min-h-6 cursor-pointer text-info hover:underline">
            Show {late} more from after the wipe
          </button>
        ) : null}
      </div>
    </SectionCard>
  );
}
