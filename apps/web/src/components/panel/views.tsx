// apps/web/src/components/panel/views.tsx
//
// One renderer per evidence kind, from the canvas's "Context panel, every ref kind" artboard: the death moment, the
// mechanic card, a cooldown use, a damage window's coverage and what was ready at it, a burn window's
// stakes and offensives (used, held, spent before), an event row and the pull summary, plus the plan, error
// and loading views. The mechanic card is the mechanic's drill-down: what it is (description, abilities as Wowhead
// links), how it is judged (the failure rule in plain words), how it went (tiles, failures by player, each cluster
// with its blame context, its start time a chip that opens the cluster's first hit) and what it cost (the deaths in
// its window). A strip of the pull (mechanic-strip.tsx) marks each cluster and each failure outside clusters (aura,
// cast and stack failures, listed in their own table); pressing one focuses its row. Opened at a cluster (`?c=`) or a
// failure outside clusters (`?f=`), both of which a timeline marker sets, it highlights that row and scrolls to it; at
// a cluster it also outlines the deaths inside the cluster's window. Either way it offers to zoom the timeline there. At 720 px of its own width (a container query, whatever the frame) it lays
// out in two columns: what it is and who failed on the left, clusters and deaths on the right. A spell that belongs to
// a mechanic stays an AbilityName with the mechanic's chip beside it. A renderer takes the record and a ViewContext (the pull's names) and draws a PanelLayout; none of
// them knows the panel's frame (see parts.tsx). A zoom action goes through `useZoomTimeline` (frame.ts), which lets
// the frame keep the zoomed timeline in sight.

"use client";

import { AbilityName } from "@/components/shared/ability-name";
import {
  AskMark,
  KNOWN_BY_TEXT,
  ReadyMark,
  STAKES_TEXT,
  STAKES_WHY,
  castAtText,
  exactSpent,
  heldIsFinding,
  heldText,
  promptSpent,
  secondsBefore,
} from "@/components/shared/availability";
import { EvidenceChip } from "@/components/shared/evidence-chip";
import { BLAME_STATE, MechanicIcon } from "@/components/shared/mechanic-tip";
import { PlayerName } from "@/components/shared/player-name";
import { StatusBadge } from "@/components/shared/status-badge";
import { UnverifiedTag } from "@/components/pull/unverified-tag";
import { Button } from "@/components/ui/button";
import { spellIdOf, type Names } from "@/components/pull/names";
import { deathNumber } from "@/components/pull/logic";
import { useLazyDigest, useReportAbilities, type EvidenceData } from "@/components/pull/queries";
import { MechanicChip } from "@/components/pull/ref-chip";
import { useFocusActions, useFocusCluster, useFocusFailure, windowAround, type TimeWindow } from "@/lib/focus";
import { usePullTimeline } from "@/lib/queries";
import { formatClockTenths, formatNumber, formatPct } from "@/lib/format";
import { parseRef } from "@/lib/refs";
import { cn } from "@/lib/utils";
import { SkeletonBlock } from "@/components/shared/skeletons";
import { AlertTriangleIcon } from "lucide-react";
import { useEffect, useRef } from "react";

import { useZoomTimeline } from "./frame";
import { MechanicStrip } from "./mechanic-strip";
import { ListRow, ListSection, Muted, PanelLayout, Row, Rows, Tag } from "./parts";

export type EvidenceKindName = EvidenceData["kind"];
export type RecordOf<K extends EvidenceKindName> = Extract<EvidenceData, { kind: K }>["record"];

/** What every renderer receives besides its record. */
export interface ViewProps<K extends EvidenceKindName> {
  record: RecordOf<K>;
  evidenceRef: string;
  /** The report and fight the ref belongs to. */
  code: string;
  fight: number;
  names: Names;
}

/** m:ss.mmm, for a single event's exact time. */
export function formatClockMillis(ms: number): string {
  const total = Math.max(0, Math.round(ms));
  const minutes = Math.floor(total / 60_000);
  const seconds = Math.floor((total % 60_000) / 1000);
  return `${minutes}:${String(seconds).padStart(2, "0")}.${String(total % 1000).padStart(3, "0")}`;
}

function Ability({ id, name }: { id: number | null | undefined; name: string | null | undefined }) {
  return name ? <AbilityName spellId={spellIdOf(id)} name={name} /> : <span>Unknown ability</span>;
}

function MechChip({ code, fight, id, names }: { code: string; fight: number; id: string; names: Names }) {
  return <MechanicChip code={code} fight={fight} facts={names.mechanicFacts(id)} />;
}

/** A spell as a Wowhead link and, when it belongs to a mechanic, that mechanic's chip beside it. */
function AbilityWithMechanic({
  id,
  name,
  mechanicId,
  code,
  fight,
  names,
}: {
  id: number | null | undefined;
  name: string | null | undefined;
  /** The mechanic the record names; otherwise the one the ability belongs to. */
  mechanicId?: string | null;
  code: string;
  fight: number;
  names: Names;
}) {
  const mech = mechanicId ?? names.mechanicOfAbility(spellIdOf(id));
  return (
    <span className="inline-flex flex-wrap items-center justify-end gap-x-2 gap-y-1">
      <Ability id={id} name={name} />
      {mech ? <MechChip code={code} fight={fight} id={mech} names={names} /> : null}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Death moment
// ---------------------------------------------------------------------------

export function DeathView({ record: d, evidenceRef, code, fight, names }: ViewProps<"death">) {
  const zoom = useZoomTimeline();
  const n = /:death:(\d+)$/.exec(evidenceRef)?.[1];
  const seconds = (d.window_ms ?? 10_000) / 1000;
  return (
    <PanelLayout
      kind="death"
      evidenceRef={evidenceRef}
      title={
        <>
          Death {n} · <PlayerName name={d.name} code={code} />
        </>
      }
    >
      <div className="flex flex-wrap gap-1.5">
        <Tag>{formatClockTenths(d.t_ms)}</Tag>
        {d.phase_id ? <Tag>{names.phaseShort(d.phase_id)}</Tag> : null}
        <Tag tone={d.after_cutoff ? "plain" : "bad"}>{d.after_cutoff ? "After cutoff" : "Before cutoff"}</Tag>
      </div>
      <Rows>
        <Row label="Killed by" strong>
          <AbilityWithMechanic
            id={d.killing_ability_id}
            name={d.killing_ability_name}
            code={code}
            fight={fight}
            names={names}
          />
        </Row>
        {d.killer_name ? <Row label="Killer">{d.killer_name}</Row> : null}
        {d.overkill !== null ? <Row label="Overkill">{formatNumber(d.overkill)}</Row> : null}
        {d.time_to_die_ms !== null ? <Row label="Time to die">{(d.time_to_die_ms / 1000).toFixed(1)} s</Row> : null}
        <Row label={`Damage taken, last ${seconds} s`}>{formatNumber(d.window_damage)}</Row>
        {d.window_healing !== null ? (
          <Row label={`Healing received, last ${seconds} s`}>{formatNumber(d.window_healing)}</Row>
        ) : null}
        <Row label="Defensives active">
          {d.active_defensives.length ? d.active_defensives.map((id) => names.spell(id)).join(", ") : "None"}
        </Row>
      </Rows>
      <PersonalsReady
        title="Personals ready, not used"
        why="Known, off cooldown at the death and not cast in its window."
        name="personals-ready"
        items={d.personals_ready ?? []}
      />
      <PersonalsReady
        title="Short cooldowns ready, not used"
        why="Personals with a cooldown under 60 s, which are ready at most deaths."
        name="short-personals-ready"
        items={d.short_personals_ready ?? []}
      />
      {d.top_hits.length ? (
        <div className="flex flex-col gap-1">
          <Muted>Top hits</Muted>
          {d.top_hits.map((h, i) => (
            <div key={i} className="grid grid-cols-[52px_minmax(0,1fr)_auto] gap-2 border-t border-line py-1 text-[13px]">
              <span className="font-mono">{formatClockTenths(h.t_ms)}</span>
              <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <AbilityWithMechanic id={h.ability_id} name={h.ability_name} code={code} fight={fight} names={names} />
                <span className="text-mut">{h.source_name ?? ""}</span>
              </span>
              <span className="text-right font-medium">{formatNumber(h.amount)}</span>
            </div>
          ))}
        </div>
      ) : null}
      {d.mechanic_ids.length ? (
        <div className="flex flex-col gap-1.5">
          <Muted>
            Mechanics that hit <PlayerName name={d.name} code={code} /> in the last {seconds} s
          </Muted>
          <span className="flex flex-wrap gap-1.5">
            {d.mechanic_ids.map((m) => (
              <MechChip key={m} code={code} fight={fight} id={m} names={names} />
            ))}
          </span>
        </div>
      ) : null}
      <Button variant="secondary" size="sm" className="self-start" onClick={() => zoom(windowAround(d.t_ms))}>
        Zoom the timeline to 10 s around this death
      </Button>
    </PanelLayout>
  );
}

// ---------------------------------------------------------------------------
// Mechanic card
// ---------------------------------------------------------------------------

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

/** The shortest zoom a cluster gives: a one-hit cluster still opens a window the timeline can draw. */
const MIN_CLUSTER_ZOOM_MS = 1_000;

/** A cluster's window `[t_ms, end_ms]`, widened about its middle to at least MIN_CLUSTER_ZOOM_MS. */
export function clusterWindow(c: { t_ms: number; end_ms: number }): TimeWindow {
  const start = Math.round(c.t_ms);
  const end = Math.round(Math.max(c.end_ms, c.t_ms));
  if (end - start >= MIN_CLUSTER_ZOOM_MS) return { startMs: start, endMs: end };
  const startMs = Math.max(0, Math.round((start + end - MIN_CLUSTER_ZOOM_MS) / 2));
  return { startMs, endMs: startMs + MIN_CLUSTER_ZOOM_MS };
}

export function MechanicView({ record: m, evidenceRef, code, fight, names }: ViewProps<"mech">) {
  const facts = names.mechanicFacts(m.mechanic_id);
  const description = m.description ?? facts.description;
  const digest = useLazyDigest(code, fight, true, true);
  const deaths = (digest.data?.deaths ?? []).filter((d) => d.mechanic_ids.includes(m.mechanic_id));
  const zoom = useZoomTimeline();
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
    [String(m.hits), `hits in ${m.clusters} ${m.clusters === 1 ? "cluster" : "clusters"}`, false],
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
                <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Clusters">
                  <table className="w-full min-w-[300px] border-collapse text-xs">
                    <thead>
                      <tr className="text-left text-mut">
                        <th scope="col" className="px-1.5 py-1 font-semibold">#</th>
                        <th scope="col" className="px-1.5 py-1 font-semibold">Time</th>
                        <th scope="col" className="px-1.5 py-1 text-right font-semibold">Hits</th>
                        <th scope="col" className="px-1.5 py-1 text-right font-semibold">Fail</th>
                        {blame ? (
                          <>
                            <th scope="col" className="px-1.5 py-1 font-semibold">Charged to</th>
                            <th scope="col" className="px-1.5 py-1 font-semibold">At the hit</th>
                          </>
                        ) : (
                          <th scope="col" className="px-1.5 py-1 font-semibold">Failed</th>
                        )}
                      </tr>
                    </thead>
                    <tbody>
                      {m.cluster_rows.map((c) => {
                        const state = c.blame_state ? BLAME_STATE[c.blame_state] : undefined;
                        const isFocused = c === focused;
                        return (
                          <tr
                            key={c.cluster}
                            ref={isFocused ? focusedRow : undefined}
                            aria-current={isFocused ? "true" : undefined}
                            data-cluster={c.cluster}
                            className={cn("border-t border-line align-top", isFocused && "bg-acct")}
                          >
                            <td className={cn("px-1.5 py-1", isFocused && "font-semibold shadow-[inset_3px_0_0_var(--acc)]")}>
                              {c.cluster}
                            </td>
                            <td className="px-1.5 py-1 font-mono whitespace-nowrap">
                              <EvidenceChip
                                evidenceRef={c.event_ref}
                                label={formatClockTenths(c.t_ms)}
                                className="min-h-0 px-1.5 py-0 font-mono"
                              />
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
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {focused ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    className="self-start"
                    onClick={() => zoom(clusterWindow(focused))}
                  >
                    Zoom to cluster {focused.cluster}
                  </Button>
                ) : null}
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
                <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Failures outside clusters">
                  <table className="w-full min-w-[300px] border-collapse text-xs">
                    <thead>
                      <tr className="text-left text-mut">
                        <th scope="col" className="px-1.5 py-1 font-semibold">#</th>
                        <th scope="col" className="px-1.5 py-1 font-semibold">Time</th>
                        <th scope="col" className="px-1.5 py-1 font-semibold">Charged to</th>
                        <th scope="col" className="px-1.5 py-1 font-semibold">On</th>
                      </tr>
                    </thead>
                    <tbody>
                      {m.failure_rows.map((f) => {
                        const isFocused = f === focusedFailure;
                        return (
                          <tr
                            key={f.failure}
                            ref={isFocused ? focusedRow : undefined}
                            aria-current={isFocused ? "true" : undefined}
                            data-failure={f.failure}
                            className={cn("border-t border-line align-top", isFocused && "bg-acct")}
                          >
                            <td className={cn("px-1.5 py-1", isFocused && "font-semibold shadow-[inset_3px_0_0_var(--acc)]")}>
                              {f.failure}
                            </td>
                            <td className="px-1.5 py-1 font-mono whitespace-nowrap">
                              <EvidenceChip
                                evidenceRef={f.event_ref}
                                label={formatClockTenths(f.t_ms)}
                                className="min-h-0 px-1.5 py-0 font-mono"
                              />
                            </td>
                            <td className="px-1.5 py-1">{f.player ? <PlayerName name={f.player} code={code} /> : "—"}</td>
                            <td className="px-1.5 py-1">{f.target ? <PlayerName name={f.target} code={code} /> : "—"}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {focusedFailure ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    className="self-start"
                    onClick={() => zoom(windowAround(focusedFailure.t_ms))}
                  >
                    Zoom to failure {focusedFailure.failure}
                  </Button>
                ) : null}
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

// ---------------------------------------------------------------------------
// Cooldown use
// ---------------------------------------------------------------------------

export function CooldownView({ record: c, evidenceRef, code, fight, names }: ViewProps<"cd">) {
  const parsed = parseRef(evidenceRef);
  const thisUse = parsed?.kind === "cd" ? parsed.n : null;
  const digest = useLazyDigest(code, fight, true, true);
  const all = [
    ...(digest.data?.defensive_cooldowns ?? []),
    ...(digest.data?.offensive_cooldowns ?? []),
    ...(digest.data?.utility_cooldowns ?? []),
  ].filter((u) => u.spell_id === c.spell_id && u.ref !== evidenceRef);
  const verified = names.spellVerified(c.spell_id);
  return (
    <PanelLayout
      kind="cd"
      evidenceRef={evidenceRef}
      title={`${c.spell_name}${thisUse ? ` · use ${thisUse}` : ""}`}
    >
      <Rows>
        <Row label="Caster" strong>
          <PlayerName name={c.caster} code={code} />
        </Row>
        <Row label="Time · phase">
          {formatClockTenths(c.t_ms)}
          {c.phase_id ? ` · ${names.phaseShort(c.phase_id)}` : ""}
        </Row>
        <Row label="Spell">
          <AbilityName spellId={spellIdOf(c.spell_id)} name={c.spell_name} />{" "}
          <span className="font-mono text-[11px] text-mut">{c.spell_id}</span>
        </Row>
      </Rows>
      {verified === false ? (
        <span className="inline-flex items-center gap-1.5 rounded-sm bg-warnt px-2 py-1.5 text-xs text-warn">
          <AlertTriangleIcon className="size-3.5" aria-hidden />
          Registry entry not yet verified
        </span>
      ) : null}
      {all.length ? (
        <Muted>
          Other uses of this spell:{" "}
          {all
            .map((u) => {
              const p = parseRef(u.ref);
              return `${formatClockTenths(u.t_ms)}${p?.kind === "cd" ? ` (use ${p.n})` : ""}`;
            })
            .join(", ")}
        </Muted>
      ) : null}
    </PanelLayout>
  );
}

// ---------------------------------------------------------------------------
// Cooldown availability (damage windows, deaths, burn windows)
// ---------------------------------------------------------------------------

type ReadyItem = NonNullable<RecordOf<"win">["ready_unused"]>[number];
type SpentItem = NonNullable<RecordOf<"win">["spent_before"]>[number];
type PersonalItem = NonNullable<RecordOf<"death">["personals_ready"]>[number];

const PLAYER_ROW = "96px minmax(0,1fr) auto";

function Known({ by }: { by: ReadyItem["known_by"] }) {
  return <span className="text-right text-xs whitespace-nowrap text-mut">{KNOWN_BY_TEXT[by]}</span>;
}

/**
 * Cooldowns a player had ready and did not use (or held): player, spell, how they know it. Findings by default; with
 * `ask` they are questions (held through an optimal burn window): the dashed "?" and muted rows.
 */
export function ReadyList({
  title,
  why,
  items,
  code,
  name,
  ask = false,
}: {
  title: string;
  why: string;
  items: readonly ReadyItem[];
  code: string;
  name: string;
  ask?: boolean;
}) {
  return (
    <ListSection title={title} count={items.length} why={why} mark={ask ? <AskMark /> : <ReadyMark />} name={name}>
      {items.map((r) => (
        <ListRow key={`${r.player}:${r.spell_id}`} columns={PLAYER_ROW} muted={ask}>
          <PlayerName name={r.player} code={code} className="truncate" />
          <span className="min-w-0">
            <AbilityName spellId={spellIdOf(r.spell_id)} name={r.spell_name} />
          </span>
          <Known by={r.known_by} />
        </ListRow>
      ))}
    </ListSection>
  );
}

/**
 * Spent-before items, measured against `momentMs` (the window's first hit or start): those the build proves were
 * still on cooldown, then the prompts in their own muted "To check" list, each a question (`what` names the moment:
 * "for it", "when the window opened").
 */
export function SpentLists({
  items,
  momentMs,
  why,
  what,
  code,
}: {
  items: readonly SpentItem[];
  momentMs: number;
  why: string;
  what: string;
  code: string;
}) {
  const exact = exactSpent(items);
  const prompt = promptSpent(items);
  return (
    <>
      <ListSection title="On cooldown from a cast before" count={exact.length} why={why} name="spent-before">
        {exact.map((s) => (
          <ListRow key={s.cast_ref} columns={PLAYER_ROW}>
            <PlayerName name={s.player} code={code} className="truncate" />
            <span className="min-w-0">
              <AbilityName spellId={spellIdOf(s.spell_id)} name={s.spell_name} />
            </span>
            <span className="flex items-center justify-end gap-2 text-xs whitespace-nowrap text-mut">
              {secondsBefore(s.before_ms)}
              <EvidenceChip evidenceRef={s.cast_ref} label={castAtText(momentMs, s.before_ms)} />
            </span>
          </ListRow>
        ))}
      </ListSection>
      <ListSection
        title="To check"
        count={prompt.length}
        why="Questions, not failures: these were likely still on cooldown, but something in the build can bring them back sooner."
        mark={<AskMark />}
        name="to-check"
      >
        {prompt.map((s) => (
          <ListRow key={s.cast_ref} columns="16px minmax(0,1fr)" muted>
            <AskMark className="mt-0.5" />
            <span>
              Was <PlayerName name={s.player} code={code} />
              &apos;s <span className="font-medium">{s.spell_name}</span> back {what}? Cast {secondsBefore(s.before_ms)}.{" "}
              <EvidenceChip evidenceRef={s.cast_ref} label={castAtText(momentMs, s.before_ms)} className="text-ink" />
            </span>
          </ListRow>
        ))}
      </ListSection>
    </>
  );
}

/** A player's personal defensives ready at their death and not used: spell, how they know it. */
function PersonalsReady({
  title,
  why,
  name,
  items,
}: {
  title: string;
  why: string;
  name: string;
  items: readonly PersonalItem[];
}) {
  return (
    <ListSection title={title} count={items.length} why={why} mark={<ReadyMark />} name={name}>
      {items.map((r) => (
        <ListRow key={r.spell_id} columns="minmax(0,1fr) auto">
          <span className="min-w-0">
            <AbilityName spellId={spellIdOf(r.spell_id)} name={r.spell_name} />
          </span>
          <Known by={r.known_by} />
        </ListRow>
      ))}
    </ListSection>
  );
}

// ---------------------------------------------------------------------------
// Damage window coverage
// ---------------------------------------------------------------------------

export function WindowView({ record: w, evidenceRef, code, fight, names }: ViewProps<"win">) {
  const digest = useLazyDigest(code, fight, true, true);
  const others = (digest.data?.coverage_windows ?? []).filter((o) => o.window_id === w.window_id && o.ref !== evidenceRef);
  return (
    <PanelLayout kind="win" evidenceRef={evidenceRef} title={`${names.window(w.window_id)} · ${w.occurrence}`}>
      <span className="self-start">
        <StatusBadge status={w.covered ? "covered" : "missed"} />
      </span>
      <Rows>
        <Row label="Starts">{formatClockTenths(w.t_ms)}</Row>
        <Row label="Raid cooldowns active">
          {w.defensive_cooldowns_active.length ? w.defensive_cooldowns_active.map((id) => names.spell(id)).join(", ") : "None"}
        </Row>
        <Row label="Expected">{w.expected_defensive_cooldowns}</Row>
        {(w.defensive_cooldowns_late ?? []).map((l) => (
          <Row key={l.spell_id} label={`${names.spell(l.spell_id)} was late`}>
            {(l.late_ms / 1000).toFixed(1)} s
          </Row>
        ))}
      </Rows>
      <ReadyList
        title="Ready and not used"
        why="Raid and external defensives off cooldown at the first hit, their player alive, not cast on this occurrence."
        items={w.ready_unused ?? []}
        code={code}
        name="ready-unused"
      />
      <SpentLists
        items={w.spent_before ?? []}
        momentMs={w.t_ms}
        why="Cast too shortly before to be back at the first hit, by the build's shortest cooldown."
        what="for it"
        code={code}
      />
      <ListSection
        title="Other occurrences"
        count={others.length}
        why="Raid cooldowns active on each, to compare with this one."
        name="other-occurrences"
      >
        {others.map((o) => {
          const ready = o.ready_unused?.length ?? 0;
          return (
            <ListRow key={o.ref} columns="auto minmax(0,1fr) auto">
              <span className="text-mut whitespace-nowrap tabular-nums">
                {o.occurrence} · {formatClockTenths(o.t_ms)}
              </span>
              <span className="min-w-0">
                {o.defensive_cooldowns_active.length
                  ? o.defensive_cooldowns_active.map((id) => names.spell(id)).join(", ")
                  : "None"}
              </span>
              <span className="flex items-center justify-end gap-2 text-xs whitespace-nowrap text-mut">
                {ready ? `${ready} ready` : null}
                <Tag tone={o.covered ? "plain" : "bad"}>{o.covered ? "Covered" : "Missed"}</Tag>
              </span>
            </ListRow>
          );
        })}
      </ListSection>
    </PanelLayout>
  );
}

// ---------------------------------------------------------------------------
// Burn window
// ---------------------------------------------------------------------------

/** The longest window the timeline zooms to (timeline/scale.ts's MAX_ZOOM_MS; the events route serves 30 s). */
const MAX_BURN_ZOOM_MS = 30_000;

/** A burn occurrence's zoom: its span, cut to the first 30 s when longer. */
export function burnWindow(b: { start_ms: number; end_ms: number }): TimeWindow {
  const startMs = Math.round(b.start_ms);
  return { startMs, endMs: Math.min(Math.round(Math.max(b.end_ms, b.start_ms)), startMs + MAX_BURN_ZOOM_MS) };
}

/** "−12.0 s" or "+0.9 s": a cast's time from the window's start. */
export function fromStart(tMs: number, startMs: number): string {
  const d = tMs - startMs;
  return `${d < 0 ? "−" : "+"}${(Math.abs(d) / 1000).toFixed(1)} s`;
}

export function BurnView({ record: b, evidenceRef, code, names }: ViewProps<"burn">) {
  const zoom = useZoomTimeline();
  const used = [...(b.offensives_used ?? [])].sort((x, y) => x.t_ms - y.t_ms);
  const held = b.held ?? [];
  const spent = b.spent_before ?? [];
  const name = names.burn(b.burn_id);
  const finding = heldIsFinding(b.stakes);
  const heldWords = heldText(b.stakes, held.length);
  return (
    <PanelLayout kind="burn" evidenceRef={evidenceRef} title={`${name} · ${b.occurrence}`}>
      <div className="flex flex-wrap gap-1.5">
        <Tag>
          {formatClockTenths(b.start_ms)} – {formatClockTenths(b.end_ms)}
        </Tag>
        <Tag>{((b.end_ms - b.start_ms) / 1000).toFixed(1)} s</Tag>
        <Tag>{STAKES_TEXT[b.stakes]} window</Tag>
        <Tag tone={held.length && finding ? "warn" : "plain"}>
          {heldWords.charAt(0).toUpperCase() + heldWords.slice(1)}
        </Tag>
      </div>
      <span className="text-xs text-mut" data-stakes={b.stakes}>
        {STAKES_WHY[b.stakes]}
      </span>
      <Rows>
        <Row label="Offensive cooldowns used">{used.length}</Row>
        <Row label="Held">{finding ? held.length : 0}</Row>
        <Row label="On cooldown from a cast before">{exactSpent(spent).length}</Row>
        <Row label="To check">{promptSpent(spent).length + (finding ? 0 : held.length)}</Row>
      </Rows>
      <ReadyList
        title={finding ? "Held" : "To check: held"}
        why={
          finding
            ? "Offensives ready for the whole window, their player alive throughout, not cast in it."
            : "Questions, not failures: offensives ready for the whole window and not cast in it, which the window's stakes leave room for."
        }
        items={held}
        code={code}
        name={finding ? "held" : "held-to-check"}
        ask={!finding}
      />
      <SpentLists
        items={spent}
        momentMs={b.start_ms}
        why="Cast too shortly before to be back when the window opened, by the build's shortest cooldown."
        what="when the window opened"
        code={code}
      />
      <ListSection
        title="Used"
        count={used.length}
        why="Offensives whose effect covered part of the window, by cast time from the window's start."
        name="used"
      >
        {used.map((u) => (
          <ListRow key={u.cast_ref} columns="62px 92px minmax(0,1fr) auto">
            <span className={cn("font-mono", u.t_ms < b.start_ms && "text-mut")}>{fromStart(u.t_ms, b.start_ms)}</span>
            <PlayerName name={u.player} code={code} className="truncate" />
            <span className="min-w-0">
              <AbilityName spellId={spellIdOf(u.spell_id)} name={u.spell_name} />
            </span>
            <EvidenceChip evidenceRef={u.cast_ref} label={`cast ${formatClockTenths(u.t_ms)}`} />
          </ListRow>
        ))}
      </ListSection>
      <Button variant="secondary" size="sm" className="self-start" onClick={() => zoom(burnWindow(b))}>
        Zoom the timeline to this window
      </Button>
    </PanelLayout>
  );
}

// ---------------------------------------------------------------------------
// Event row
// ---------------------------------------------------------------------------

export function EventView({ record: e, evidenceRef, code, fight, names }: ViewProps<"event">) {
  const who = (name: string | null | undefined) => (name ? <PlayerName name={name} code={code} /> : "—");
  return (
    <PanelLayout
      kind="event"
      evidenceRef={evidenceRef}
      title={e.ability ? <Ability id={e.ability_id} name={e.ability} /> : `${e.type} event`}
    >
      <Rows>
        <Row label="Time · phase">
          {formatClockMillis(e.t_ms)}
          {e.phase_id ? ` · ${names.phaseShort(e.phase_id)}` : ""}
        </Row>
        <Row label="Type">{e.type}</Row>
        <Row label="Source → target">
          {e.source ?? "—"} → {who(e.target)}
        </Row>
        {e.ability ? (
          <Row label="Ability">
            <Ability id={e.ability_id} name={e.ability} />{" "}
            {e.ability_id ? <span className="font-mono text-[11px] text-mut">{e.ability_id}</span> : null}
          </Row>
        ) : null}
        <ExtraAbilityRow event={e} code={code} names={names} />
        {e.mechanic_id ? (
          <Row label="Mechanic">
            <MechChip code={code} fight={fight} id={e.mechanic_id} names={names} />
            <UnverifiedTag verified={names.mechanicVerified(e.mechanic_id)} />
          </Row>
        ) : null}
        {e.amount !== null && e.amount !== undefined ? (
          <Row label="Amount · health after">
            {formatNumber(e.amount)}
            {e.hp_pct !== null && e.hp_pct !== undefined ? ` · ${formatPct(e.hp_pct)}` : ""}
          </Row>
        ) : null}
        {e.overkill ? <Row label="Overkill">{formatNumber(e.overkill)}</Row> : null}
      </Rows>
      {e.failure ? (
        <Tag tone="bad">
          Failure{e.blamed ? " · charged to " : ""}
          {e.blamed ? who(e.blamed) : null}
        </Tag>
      ) : null}
    </PanelLayout>
  );
}

/** What a WCL event's second ability is, by its type; another type's extra ability is labelled plainly. */
const EXTRA_ABILITY_LABEL: Record<string, string> = { dispel: "Dispelled", interrupt: "Interrupted" };

/**
 * An event's `extra_ability_id` (the aura a dispel removed, the cast an interrupt stopped) as a Wowhead link named
 * from the report's abilities, with its ID; nothing when the event has none.
 */
function ExtraAbilityRow({ event: e, code, names }: { event: RecordOf<"event">; code: string; names: Names }) {
  const id = e.extra_ability_id;
  const abilities = useReportAbilities(code, typeof id === "number");
  if (typeof id !== "number") return null;
  const name = abilities.data?.abilities.find((a) => a.id === id)?.name ?? names.spell(id);
  return (
    <Row label={EXTRA_ABILITY_LABEL[e.type] ?? "Extra ability"}>
      <AbilityName spellId={spellIdOf(id)} name={name} />{" "}
      <span className="font-mono text-[11px] text-mut">{id}</span>
    </Row>
  );
}

// ---------------------------------------------------------------------------
// Pull summary
// ---------------------------------------------------------------------------

export function PullView({ record: p, evidenceRef, code, names }: ViewProps<"pull">) {
  const kill = p.outcome === "kill";
  return (
    <PanelLayout kind="pull" evidenceRef={evidenceRef} title={`${p.encounter_name} · pull summary`}>
      <Rows>
        <Row label="Outcome · duration">
          {kill ? "Kill" : "Wipe"} · {formatClockTenths(p.duration_ms)}
        </Row>
        <Row label="Fight % · boss health">
          {p.boss_pct === null ? "—" : formatPct(p.boss_pct, 2)} · {p.boss_hp_pct === null ? "—" : formatPct(p.boss_hp_pct, 2)}
        </Row>
        <Row label="Phase reached">{names.phaseShort(p.phase_reached) ?? "—"}</Row>
        <Row label="Cutoff">{p.cutoff_ms === null ? "None" : formatClockTenths(p.cutoff_ms)}</Row>
        <Row label="Deaths · before cutoff">
          {p.deaths} · {p.deaths_before_cutoff}
        </Row>
        <Row label="Coverage · anomalies">
          {p.coverage[0]?.toUpperCase()}
          {p.coverage.slice(1)} · {p.anomalies.length}
        </Row>
      </Rows>
      {p.aggro.length ? (
        <Muted>
          Aggro:{" "}
          {p.aggro.map((a, i) => (
            <span key={a.npc}>
              {i > 0 ? " · " : ""}
              {a.npc} {a.swings} swings
              {a.targets.map((t) => (
                <span key={t.name}>
                  , <PlayerName name={t.name} code={code} /> {formatPct(t.share_pct)}
                </span>
              ))}
            </span>
          ))}
        </Muted>
      ) : null}
    </PanelLayout>
  );
}

// ---------------------------------------------------------------------------
// Plan, error, loading
// ---------------------------------------------------------------------------

export function PlanView({ evidenceRef }: { evidenceRef: string }) {
  return (
    <PanelLayout kind="plan" title="Raid plans aren't available yet" evidenceRef={evidenceRef}>
      <p className="m-0 text-[13px]">
        This link points at a raid-plan entry. Comparing a plan with the pull arrives in a later release, so there&apos;s
        nothing to show yet.
      </p>
    </PanelLayout>
  );
}

export function ErrorView({
  evidenceRef,
  code,
  message,
  unresolvable,
  onRetry,
}: {
  evidenceRef: string;
  code: string;
  message: string;
  unresolvable: boolean;
  onRetry?: () => void;
}) {
  return (
    <PanelLayout
      kind="error"
      title={unresolvable ? "This evidence can't be found" : "This evidence couldn't be loaded"}
      evidenceRef={evidenceRef}
    >
      <div role="alert" className="rounded-sm bg-badt px-2.5 py-2 text-[13px] text-ink">
        <b className="font-semibold text-bad">{code}</b> · {message}
      </div>
      {unresolvable ? (
        <p className="m-0 text-[13px]">The link may be mistyped, or come from data that has since changed.</p>
      ) : onRetry ? (
        <Button variant="secondary" size="sm" className="self-start" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </PanelLayout>
  );
}

export function LoadingView() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading the evidence" className="flex flex-col gap-2.5" data-panel-kind="loading">
      <span className="font-mono text-[11px] font-medium tracking-[0.06em] text-acc uppercase">loading</span>
      <SkeletonBlock width="60%" height={20} />
      <SkeletonBlock width="80%" height={12} />
      <SkeletonBlock height={12} />
      <SkeletonBlock width="90%" height={12} />
      <SkeletonBlock width="70%" height={12} />
    </div>
  );
}
