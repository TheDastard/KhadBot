// apps/web/src/components/replay/moments/key-moments.ts
//
// The pull's key moments, for the replay's Key list and its Why card: the steps its Summary shows, its deaths, and the
// failures the Mechanics page lists. The API judged and worded all of them (`GET .../story`, `.../deaths`,
// `.../mechanics`); this picks at most twelve, places them in time and counts the rest. It compares no limit of its
// own: a death is judged or it isn't, a failure has a `reason` or it doesn't, and deaths fold by the served `fold_ms`.
//
// Every step is kept. The places left go, in this order, to deaths no step tells of, failures that killed someone or
// were the raid's, the deaths a step already tells of, then failures that only kept happening. Nothing from after the
// pull was decided is a key moment; it is counted apart.
//
// Pure, tested in key-moments.test.ts.

import type { DeathData, DeathsData } from "@/components/deaths/queries";
import { deathGroups, foldDeaths } from "@/components/deaths/logic";
import type { MechanicTime, PullMechanic, PullMechanicsData } from "@/components/mechanics/queries";
import type { StoryData, StoryStep } from "@/components/summary/queries";
import { refsOf, stepRecord } from "@/components/summary/logic";

import { stepMoment, type PullTimelineData } from "./marks";

export const MOST_KEY_MOMENTS = 12;

/** How close to a moment the playhead still counts as on it, as `stepMoment` has it. */
const ON_IT_MS = 500;

interface KeyBase {
  id: string;
  tMs: number;
  /** The record it selects; null for a step that rests on none. */
  ref: string | null;
  cluster?: number;
  failure?: number;
}

export interface StepMoment extends KeyBase {
  kind: "step";
  step: StoryStep;
  /** The deaths it is about, when they are one row of the Deaths list too: said once, here. */
  deaths: DeathData[];
}
/** Deaths to one killer in the same moment, as the Deaths list folds them. */
export interface DeathMoment extends KeyBase {
  kind: "death";
  deaths: DeathData[];
}
/** One time a mechanic was failed. */
export interface FailureMoment extends KeyBase {
  kind: "failure";
  mechanic: PullMechanic;
  time: MechanicTime;
}
export type KeyMoment = StepMoment | DeathMoment | FailureMoment;

export interface KeyMoments {
  /** In time order. */
  moments: KeyMoment[];
  /** How many more qualified, by the page that has them. */
  left: { deaths: number; failures: number };
  /** Deaths and failures from after the pull was decided. */
  after: { deaths: number; failures: number };
}

type Anchor = Pick<KeyBase, "tMs"> & { ref: string; cluster?: number; failure?: number };

/**
 * A mechanic's first failure within a time it came up, as the timeline records it, so selecting it shows its place.
 * A set of casts starts seconds before one is failed, so its own time would point at nothing going wrong.
 */
function failureAnchor(timeline: PullTimelineData, mechanicId: string, time: MechanicTime): Anchor {
  const within = (r: { mechanic_id: string; t_ms: number }) =>
    r.mechanic_id === mechanicId && r.t_ms >= time.t_ms && r.t_ms <= time.end_ms;
  const found: Anchor[] = [
    ...timeline.mechanics.filter((m) => m.failures > 0 && within(m)).map((m) => ({ tMs: m.t_ms, ref: m.ref, cluster: m.cluster })),
    ...timeline.failures.filter(within).map((f) => ({ tMs: f.t_ms, ref: f.ref, failure: f.failure })),
  ];
  return found.sort((a, b) => a.tMs - b.tMs)[0] ?? { tMs: time.t_ms, ref: time.ref };
}

/** A step's record. A failure's own log row has no place of its own; the timeline's marker for it does. */
function stepAnchor(timeline: PullTimelineData, step: StoryStep): Omit<KeyBase, "id"> {
  const ref = stepRecord(step);
  const row = ref === null ? undefined : timeline.failures.find((f) => f.event_ref === ref);
  return row ? { tMs: step.t_ms, ref: row.ref, failure: row.failure } : { tMs: step.t_ms, ref };
}

const sameRefs = (step: StoryStep, deaths: readonly DeathData[]) => {
  const refs = refsOf(step.sentences);
  return step.subject.kind === "deaths" && refs.length === deaths.length && deaths.every((d) => refs.includes(d.ref));
};

/** Whether a step is the one that says this time the mechanic was failed. */
function tells(step: StoryStep, mechanicId: string, time: MechanicTime): boolean {
  if (step.group !== "cause" || step.subject.kind !== "mechanic" || step.subject.id !== mechanicId) return false;
  const said = step.sentences.flatMap((s) => s.parts).filter((p) => p.kind === "time");
  return said.some((p) => typeof p.t_ms === "number" && p.t_ms >= time.t_ms && p.t_ms <= time.end_ms);
}

/** Whether a failure that stands out in it killed someone or was the raid's. */
const grave = (time: MechanicTime) => time.players.some((p) => p.reason === "killed" || p.reason === "raid");

/** Each mechanic's first, in the order given, then each one's second: no mechanic takes every place. */
function inTurns(rows: readonly FailureMoment[]): FailureMoment[] {
  const turn = new Map<string, number>();
  const placed = rows.map((row) => {
    const n = turn.get(row.mechanic.mechanic_id) ?? 0;
    turn.set(row.mechanic.mechanic_id, n + 1);
    return { row, n };
  });
  return placed.sort((a, b) => a.n - b.n).map((p) => p.row);
}

export function keyMoments({
  timeline,
  story,
  deaths,
  mechanics,
}: {
  timeline: PullTimelineData;
  /** Undefined while it loads, or when it couldn't be read; the others still list theirs. */
  story?: StoryData;
  deaths?: DeathsData;
  mechanics?: PullMechanicsData;
}): KeyMoments {
  const all = deaths?.deaths ?? [];
  const steps: StepMoment[] = (story?.steps ?? []).map((step, i) => ({
    id: `step:${i + 1}`,
    kind: "step",
    step,
    deaths: [],
    ...stepAnchor(timeline, step),
  }));

  // Folded within a group, as the Deaths list does.
  const judged = deathGroups(all).filter((g) => g.id !== "after");
  const deathRows: DeathMoment[] = [];
  for (const row of judged.flatMap((g) => foldDeaths(g.deaths, deaths?.limits.fold_ms ?? 0))) {
    const step = steps.find((s) => sameRefs(s.step, row));
    if (step) step.deaths = row;
    else deathRows.push({ id: `death:${row[0]!.ref}`, kind: "death", tMs: row[0]!.t_ms, ref: row[0]!.ref, deaths: row });
  }

  const failures: FailureMoment[] = [];
  for (const mechanic of mechanics?.mechanics ?? []) {
    for (const time of mechanic.occurrences) {
      if (time.after_wipe || !time.players.some((p) => p.reason !== null)) continue;
      if (steps.some((s) => tells(s.step, mechanic.mechanic_id, time))) continue;
      const id = `failure:${mechanic.mechanic_id}:${time.n}`;
      failures.push({ id, kind: "failure", mechanic, time, ...failureAnchor(timeline, mechanic.mechanic_id, time) });
    }
  }

  const told = new Set(steps.flatMap((s) => refsOf(s.step.sentences)));
  const isTold = (m: DeathMoment) => m.deaths.every((d) => told.has(d.ref));
  const ranked: KeyMoment[] = [
    ...steps,
    ...deathRows.filter((m) => !isTold(m)),
    ...inTurns(failures.filter((m) => grave(m.time))),
    ...deathRows.filter(isTold),
    ...inTurns(failures.filter((m) => !grave(m.time))),
  ];
  const most = Math.max(MOST_KEY_MOMENTS, steps.length);
  const over = ranked.slice(most);
  return {
    // The sort is stable: at one time, a step comes before what it tells of.
    moments: ranked.slice(0, most).sort((a, b) => a.tMs - b.tMs),
    left: {
      deaths: over.filter((m) => m.kind === "death").length,
      failures: over.filter((m) => m.kind === "failure").length,
    },
    after: { deaths: all.filter((d) => d.verdict === null).length, failures: mechanics?.counts.after_wipe ?? 0 },
  };
}

// ---------------------------------------------------------------------------
// The chosen one
// ---------------------------------------------------------------------------

/**
 * The key moment the selection is: `picked` while it still names the selected record, else one with that record (the
 * nearest to `nearMs` when several share it) or, for a death folded into a row, the row that holds it.
 */
export function chosenKeyMoment(
  moments: readonly KeyMoment[],
  place: { ref: string | null; cluster: number | null; failure: number | null },
  nearMs: number | null,
  picked: KeyMoment | null,
): KeyMoment | null {
  const is = (m: KeyMoment) =>
    m.ref === place.ref && (m.cluster ?? null) === place.cluster && (m.failure ?? null) === place.failure;
  const again = picked && moments.find((m) => m.id === picked.id);
  if (again && is(again)) return again;
  if (place.ref === null) return null;
  const same = moments.filter(is);
  if (same.length === 0) return moments.find((m) => m.kind !== "failure" && m.deaths.some((d) => d.ref === place.ref)) ?? null;
  if (nearMs === null) return same[0]!;
  return same.reduce((best, m) => (Math.abs(m.tMs - nearMs) < Math.abs(best.tMs - nearMs) ? m : best));
}

/**
 * The key moment previous or next goes to. Several can share a moment (a hit, and who died of it), so from the chosen
 * one the list is walked row by row; from anywhere else it goes by time.
 */
export function stepKeyMoment(
  moments: readonly KeyMoment[],
  chosen: KeyMoment | null,
  ms: number,
  direction: 1 | -1,
): KeyMoment | null {
  const at = chosen ? moments.findIndex((m) => m.id === chosen.id) : -1;
  if (at !== -1 && Math.abs(moments[at]!.tMs - ms) <= ON_IT_MS) return moments[at + direction] ?? null;
  return stepMoment(moments, ms, direction);
}
