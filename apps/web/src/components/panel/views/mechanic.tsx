// apps/web/src/components/panel/views/mechanic.tsx
//
// The mechanic card, the mechanic's drill-down: what it is (description, abilities as Wowhead
// links), how it is judged (the failure rule in plain words), how it went (tiles, failures by player, each cluster
// with its blame context, its start time a chip that opens the cluster's first hit) and what it cost (the deaths in
// its window). A strip of the pull (mechanic-strip.tsx) marks each cluster and each failure outside clusters (aura,
// cast and stack failures, listed in their own table); pressing one focuses its row. Opened at a cluster (`?c=`) or a
// failure outside clusters (`?f=`), both of which a timeline marker sets, it highlights that row and scrolls to it; at
// a cluster it also outlines the deaths inside the cluster's window. At 720 px of its own width (a container query,
// whatever the frame) it lays out in two columns: what it is and who failed on the left, clusters and deaths on the
// right.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import { EvidenceChip } from "@/components/shared/evidence-chip";
import { BLAME_STATE, MechanicIcon } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import { spellIdOf, type Names } from "@/components/pull/names";
import { deathNumber } from "@/components/pull/logic";
import { useLazyOverview, useReportAbilities } from "@/components/pull/queries";
import { useFocusActions, useFocusCluster, useFocusFailure } from "@/lib/focus";
import { usePullTimeline } from "@/lib/queries";
import { formatClockTenths, formatNumber, plural } from "@/lib/format";
import { cn } from "@/lib/utils";
import { AlertTriangleIcon } from "lucide-react";
import { useEffect, useRef, type ReactNode, type RefObject } from "react";

import { MechanicStrip } from "../mechanic-strip";
import { Muted, PanelLayout, Tag, type ViewProps } from "../parts";

const KIND_LABEL: Record<string, string> = {
  avoidable: "Avoidable",
  soak: "Soak",
  interrupt: "Interrupt",
  dispel: "Dispel",
  debuff: "Debuff",
  unavoidable: "Unavoidable",
};

/** The mechanic's abilities as Wowhead links, named from the report's abilities (or the registry). */
function MechanicAbilities({ code, abilityIds, names }: { code: string; abilityIds: number[]; names: Names }) {
  const abilities = useReportAbilities(code, abilityIds.length > 0);
  if (!abilityIds.length) return null;
  const byId = new Map((abilities.data?.abilities ?? []).map((a) => [a.id, a.name]));
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs" data-testid="mechanic-abilities">
      <span className="text-mut">Abilities</span>
      {abilityIds.map((id) => (
        <span key={id} className="inline-flex items-baseline gap-1.5">
          <AbilityName spellId={spellIdOf(id)} name={byId.get(id) ?? names.spell(id)} />
          <span className="font-mono text-[11px] text-mut">{id}</span>
        </span>
      ))}
    </div>
  );
}

const SUB_HEAD = "flex justify-between gap-2 text-xs text-mut";

/** One of the card's tables of moments, scrolled sideways in its own named region. */
function MomentTable({ label, columns, right = [], children }: { label: string; columns: string[]; right?: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={label}>
      <table className="w-full min-w-[300px] border-collapse text-xs">
        <thead>
          <tr className="text-left text-mut">
            {columns.map((column) => (
              <th key={column} scope="col" className={cn("px-1.5 py-1 font-semibold", right.includes(column) && "text-right")}>
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

/** A moment's row, numbered; the one the card was opened at is marked, and takes `rowRef` so it can be scrolled to. */
function MomentRow({ n, opened, rowRef, children, ...data }: {
  n: number;
  opened: boolean;
  rowRef: RefObject<HTMLTableRowElement | null>;
  children: ReactNode;
  "data-cluster"?: number;
  "data-failure"?: number;
}) {
  return (
    <tr
      {...data}
      ref={opened ? rowRef : undefined}
      aria-current={opened ? "true" : undefined}
      className={cn("border-t border-line align-top", opened && "bg-acct")}
    >
      <td className={cn("px-1.5 py-1", opened && "font-semibold shadow-[inset_3px_0_0_var(--acc)]")}>{n}</td>
      {children}
    </tr>
  );
}

/** A moment's time, as a chip that opens its log row. */
function TimeChip({ evidenceRef, tMs }: { evidenceRef: string; tMs: number }) {
  return <EvidenceChip evidenceRef={evidenceRef} label={formatClockTenths(tMs)} className="min-h-0 px-1.5 py-0 font-mono" />;
}

export function MechanicView({ record: m, evidenceRef, code, fight, names }: ViewProps<"mech">) {
  const facts = names.mechanicFacts(m.mechanic_id);
  const description = m.description ?? facts.description;
  const overview = useLazyOverview(code, fight, true);
  const deaths = (overview.data?.deaths ?? []).filter((d) => d.mechanic_ids.includes(m.mechanic_id));
  const focusedN = useFocusCluster();
  const focused = focusedN === null ? undefined : m.cluster_rows.find((c) => c.cluster === focusedN);
  const focusedFN = useFocusFailure();
  const focusedFailure = focusedFN === null ? undefined : m.failure_rows.find((f) => f.failure === focusedFN);
  const inFocused = (tMs: number) => !!focused && tMs >= focused.t_ms && tMs <= Math.max(focused.end_ms, focused.t_ms);
  const focusedRow = useRef<HTMLTableRowElement>(null);
  // Opened at a cluster or a failure (or moved to another), bring its row into view; `nearest` leaves a visible row
  // where it is.
  useEffect(() => {
    if (focused || focusedFailure) focusedRow.current?.scrollIntoView?.({ block: "nearest" });
  }, [evidenceRef, focused, focusedFailure]);
  const { setRefAtCluster, setRefAtFailure } = useFocusActions();
  const timeline = usePullTimeline(code, fight);
  const phases = (timeline.data?.phases ?? []).map((p) => ({ ...p, label: names.phaseShort(p.id) }));
  const charged = Object.entries(m.failures_by_player)
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const most = charged[0]?.[1] ?? 0;
  const blame = m.cluster_rows.some((c) => c.blamed || c.blame_state);
  const tiles: Array<[string, string, boolean]> = [
    [String(m.failures), "failures", m.failures > 0],
    [String(m.hits), `hits in ${plural(m.clusters, "cluster")}`, false],
    [String(m.deaths_in_window), "deaths in window", false],
  ];
  return (
    <PanelLayout
      kind="mech"
      evidenceRef={evidenceRef}
      title={
        <span className="inline-flex items-center gap-1.5">
          <MechanicIcon facts={facts} />
          {facts.name}
        </span>
      }
    >
      <div className="@container">
        <div className="grid grid-cols-1 items-start gap-3 @[720px]:grid-cols-2 @[720px]:gap-x-6">
          <div className="flex min-w-0 flex-col gap-3" data-testid="mechanic-left">
            {facts.kind || facts.severity ? (
              <div className="flex flex-wrap gap-1.5">
                {facts.kind ? <Tag>{KIND_LABEL[facts.kind] ?? facts.kind}</Tag> : null}
                {facts.severity ? (
                  <Tag tone={facts.severity === "high" ? "warn" : "plain"}>Severity {facts.severity}</Tag>
                ) : null}
              </div>
            ) : null}
            {description ? <p className="m-0 text-[13px] leading-normal">{description}</p> : null}
            <MechanicAbilities code={code} abilityIds={facts.abilityIds} names={names} />
            {facts.failureSummary ? (
              <div className="flex flex-col gap-1 rounded-sm bg-s2 px-2.5 py-2 text-xs" data-testid="mechanic-rule">
                <span className="font-semibold">How failures count</span>
                <span>{facts.failureSummary}</span>
              </div>
            ) : null}
            <div className="grid grid-cols-3 gap-2 text-center">
              {tiles.map(([value, label, bad]) => (
                <div key={label} className="rounded-sm bg-s2 p-1.5">
                  <b className={cn("block text-lg", bad && "text-bad")}>{value}</b>
                  <span className="text-[11px] text-mut">{label}</span>
                </div>
              ))}
            </div>
            {names.mechanicVerified(m.mechanic_id) === false ? (
              <span className="inline-flex items-center gap-1.5 rounded-sm bg-warnt px-2 py-1.5 text-xs text-warn">
                <AlertTriangleIcon className="size-3.5" aria-hidden />
                Mechanic not yet verified: its rule and counts have not been checked by a person
              </span>
            ) : null}
            <div className="flex flex-col gap-1.5">
              <span className={SUB_HEAD}>
                <span>Failures by player</span>
                <span>Damage taken {formatNumber(m.damage_taken)}</span>
              </span>
              {charged.length ? (
                <ul className="m-0 flex list-none flex-col gap-1 p-0 text-[13px]" aria-label="Failures by player">
                  {charged.map(([name, n]) => (
                    <li key={name} className="grid grid-cols-[96px_minmax(0,1fr)_28px] items-center gap-2">
                      <span className="truncate">
                        <PlayerName name={name} code={code} />
                      </span>
                      <span aria-hidden className="h-2 overflow-hidden rounded-sm bg-s3">
                        <span className="block h-full bg-bad" style={{ width: `${(n / most) * 100}%` }} />
                      </span>
                      <b className="text-right text-bad">{n}</b>
                    </li>
                  ))}
                </ul>
              ) : (
                <Muted>No failures charged to a player.</Muted>
              )}
            </div>
          </div>
          <div className="flex min-w-0 flex-col gap-3" data-testid="mechanic-right">
            <MechanicStrip
              durationMs={timeline.data?.duration_ms ?? 0}
              phases={phases}
              clusters={m.cluster_rows}
              failures={m.failure_rows}
              focus={focused ? { c: focused.cluster } : focusedFailure ? { f: focusedFailure.failure } : null}
              onCluster={(n) => setRefAtCluster(evidenceRef, n)}
              onFailure={(n) => setRefAtFailure(evidenceRef, n)}
            />
            {m.cluster_rows.length ? (
              <div className="flex flex-col gap-1.5">
                <span className={SUB_HEAD}>
                  <span>{focused ? `Clusters · opened at cluster ${focused.cluster}` : "Clusters"}</span>
                  {blame ? <span>blame at the first hit</span> : null}
                </span>
                <MomentTable
                  label="Clusters"
                  columns={["#", "Time", "Hits", "Fail", ...(blame ? ["Charged to", "At the hit"] : ["Failed"])]}
                  right={["Hits", "Fail"]}
                >
                  {m.cluster_rows.map((c) => {
                    const state = c.blame_state ? BLAME_STATE[c.blame_state] : undefined;
                    return (
                      <MomentRow key={c.cluster} n={c.cluster} opened={c === focused} rowRef={focusedRow} data-cluster={c.cluster}>
                        <td className="px-1.5 py-1 font-mono whitespace-nowrap">
                          <TimeChip evidenceRef={c.event_ref} tMs={c.t_ms} />
                          –{formatClockTenths(c.end_ms)}
                        </td>
                        <td className="px-1.5 py-1 text-right">{c.hits}</td>
                        <td className={cn("px-1.5 py-1 text-right font-semibold", c.failures > 0 ? "text-bad" : "text-mut")}>
                          {c.failures}
                        </td>
                        {blame ? (
                          <>
                            <td className="px-1.5 py-1">{c.blamed ? <PlayerName name={c.blamed} code={code} /> : "—"}</td>
                            <td className="px-1.5 py-1">
                              {state ? (
                                <span className="whitespace-nowrap">
                                  <Tag tone={state.tone}>{state.label}</Tag>
                                </span>
                              ) : (
                                "—"
                              )}
                              {typeof c.blame_dist_yd === "number" ? (
                                <span className="block text-mut">
                                  {c.blame_dist_yd.toFixed(1)} yd
                                  {typeof c.blame_reach_yd === "number" ? ` of ${c.blame_reach_yd}` : ""}
                                </span>
                              ) : null}
                            </td>
                          </>
                        ) : (
                          <td className="px-1.5 py-1 text-mut">
                            {c.failed_players.map((p, i) => (
                              <span key={p}>
                                {i > 0 ? ", " : ""}
                                <PlayerName name={p} code={code} />
                              </span>
                            ))}
                          </td>
                        )}
                      </MomentRow>
                    );
                  })}
                </MomentTable>
              </div>
            ) : null}
            {m.failure_rows.length ? (
              <div className="flex flex-col gap-1.5" data-testid="mechanic-failures">
                <span className={SUB_HEAD}>
                  <span>
                    {focusedFailure
                      ? `Failures outside clusters · opened at failure ${focusedFailure.failure}`
                      : "Failures outside clusters"}
                  </span>
                </span>
                <MomentTable label="Failures outside clusters" columns={["#", "Time", "Charged to", "On"]}>
                  {m.failure_rows.map((f) => (
                    <MomentRow key={f.failure} n={f.failure} opened={f === focusedFailure} rowRef={focusedRow} data-failure={f.failure}>
                      <td className="px-1.5 py-1 font-mono whitespace-nowrap">
                        <TimeChip evidenceRef={f.event_ref} tMs={f.t_ms} />
                      </td>
                      <td className="px-1.5 py-1">{f.player ? <PlayerName name={f.player} code={code} /> : "—"}</td>
                      <td className="px-1.5 py-1">{f.target ? <PlayerName name={f.target} code={code} /> : "—"}</td>
                    </MomentRow>
                  ))}
                </MomentTable>
              </div>
            ) : null}
            {deaths.length ? (
              <div className="flex flex-col gap-1.5" data-testid="mechanic-deaths">
                <span className={SUB_HEAD}>Deaths in its window</span>
                <span className="flex flex-wrap gap-1.5">
                  {deaths.map((d) => {
                    const inCluster = inFocused(d.t_ms);
                    const label = `${d.phase_id ? `${names.phaseShort(d.phase_id)} · ` : ""}death ${deathNumber(d.ref) ?? ""} · ${d.name}`;
                    return (
                      <EvidenceChip
                        key={d.ref}
                        evidenceRef={d.ref}
                        label={inCluster ? `${label} · in cluster ${focused!.cluster}` : label}
                        data-in-cluster={inCluster ? "true" : undefined}
                        className={cn(inCluster && "outline-2 outline-offset-1 outline-acc")}
                      />
                    );
                  })}
                </span>
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </PanelLayout>
  );
}
