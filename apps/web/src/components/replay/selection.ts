// apps/web/src/components/replay/selection.ts
//
// What the selected ref (`?ref`, with `?c` or `?f` for a mechanic's cluster or failure outside clusters) is on the replay: its moment and, when its record
// says where it took place, its spots on the floor. Built from the timeline the replay already holds, so a ref chip, a
// finding, an inspector record, a timeline marker or a mark on the floor all land on the same moment and spot:
//
//   death           the death's time, at the player's latest sample (`DeathMarker.place`);
//   mech + cluster  the cluster's first hit, its first hit's place and each failed hit's place; a cluster judged by
//                   position adds the blamed player and the rule's distance (failure-geometry.ts);
//   mech + failure  that failure outside clusters; an enemy cast failure is placed at the caster;
//   mech alone      the cluster or non-hit failure of that mechanic at the playhead (within half a second), else its
//                   earliest;
//   event           a failed hit (by its `event_ref`) or a dispel; any other event has no record here, and the view
//                   takes its time from the evidence record (`eventSelection`);
//   cd, win, burn   the cooldown cast, the damage window's first hit, the burn window's start: a time, no place.
//
// A selection lists the players it involves (by name) for the "This moment" lens (lenses.ts). Nothing is placed
// without a place in its record. Pure, tested in selection.test.ts.

import type { Schema } from "@khadbot/api-client";

import { failureGeometry, type FailureGeometry } from "./failure-geometry";
import type { Place, PullTimelineData } from "./moments/marks";

export type SelectionKind = "cluster" | "failure" | "cast" | "death" | "failed-hit" | "dispel" | "cooldown" | "window" | "burn" | "event";

export type SpotRole = "hit" | "failed" | "death" | "cast" | "blamed";

export interface Spot {
  place: Place;
  role: SpotRole;
  /** Who stood there (the player hit, the dead, the player charged), or the caster's mechanic for a cast. */
  label: string | null;
}

export interface Selection {
  ref: string;
  /** The mechanic's cluster this selection is (1-based); null for anything else. */
  cluster: number | null;
  /** The mechanic's failure outside clusters this selection is (1-based, `?f`); absent for anything else. */
  failure?: number;
  kind: SelectionKind;
  tMs: number;
  /** The mechanic's, the player's, the cooldown's or the window's name. */
  label: string;
  /** Its places on the floor, from its record; empty when it has none. */
  spots: Spot[];
  /** A cluster judged by position: the blamed player and the rule's distance. */
  geometry: FailureGeometry | null;
  /** The players it involves, by name. */
  involved: string[];
}

/** How long around a selection's moment its spots stay drawn: from 1 s before to 5 s after. */
export const SPOT_BEFORE_MS = 1000;
export const SPOT_AFTER_MS = 5000;

/** Whether a selection's spots are drawn at `ms`. */
export function spotsVisibleAt(selection: Pick<Selection, "tMs">, ms: number): boolean {
  return ms >= selection.tMs - SPOT_BEFORE_MS && ms <= selection.tMs + SPOT_AFTER_MS;
}

// ---------------------------------------------------------------------------
// The index
// ---------------------------------------------------------------------------

interface Candidate {
  tMs: number;
  cluster: number | null;
  failure?: number;
  build: () => Selection;
}

export interface RefIndex {
  byRef: ReadonlyMap<string, readonly Candidate[]>;
}

const uniq = (names: ReadonlyArray<string | null | undefined>) => [...new Set(names.filter((n): n is string => !!n))];

type MechanicMarker = PullTimelineData["mechanics"][number];
type FailureMarker = PullTimelineData["failures"][number];

function clusterSelection(m: MechanicMarker, name: string): Selection {
  const failed = m.failed_hits ?? [];
  const spots: Spot[] = [];
  const firstIsFailed = failed.some((f) => f.t_ms === m.t_ms && f.place && m.place && f.place.x === m.place.x && f.place.y === m.place.y);
  if (m.place && !firstIsFailed) spots.push({ place: m.place, role: "hit", label: null });
  for (const f of failed) if (f.place) spots.push({ place: f.place, role: "failed", label: f.target });
  const geometry = failureGeometry(m);
  if (geometry?.blamed) spots.push({ place: geometry.blamed.place, role: "blamed", label: geometry.blamed.player });
  return {
    ref: m.ref,
    cluster: m.cluster,
    kind: "cluster",
    tMs: m.t_ms,
    label: name,
    spots,
    geometry,
    involved: uniq([...m.failed_players, ...failed.flatMap((f) => [f.target, f.player])]),
  };
}

function failedHitSelection(m: MechanicMarker, hit: NonNullable<MechanicMarker["failed_hits"]>[number], name: string): Selection {
  const geometry = failureGeometry({ failed_hits: [hit] });
  const spots: Spot[] = hit.place ? [{ place: hit.place, role: "failed", label: hit.target }] : [];
  if (geometry?.blamed) spots.push({ place: geometry.blamed.place, role: "blamed", label: geometry.blamed.player });
  return {
    ref: hit.event_ref,
    cluster: null,
    kind: "failed-hit",
    tMs: hit.t_ms,
    label: name,
    spots,
    geometry,
    involved: uniq([hit.target, hit.player]),
  };
}

function failureSelection(f: FailureMarker, name: string): Selection {
  return {
    ref: f.ref,
    cluster: null,
    failure: f.failure,
    kind: f.place ? "cast" : "failure",
    tMs: f.t_ms,
    label: name,
    spots: f.place ? [{ place: f.place, role: "cast", label: name }] : [],
    geometry: null,
    involved: uniq([f.player, f.target]),
  };
}

/** Every ref the timeline holds, with what selecting it means. `nameOf` names a mechanic by ID. */
export function buildRefIndex(timeline: PullTimelineData, nameOf: (mechanicId: string) => string = (id) => id): RefIndex {
  const byRef = new Map<string, Candidate[]>();
  const add = (ref: string, c: Candidate) => {
    const list = byRef.get(ref);
    if (list) list.push(c);
    else byRef.set(ref, [c]);
  };
  for (const m of timeline.mechanics) {
    const name = m.name ?? nameOf(m.mechanic_id);
    add(m.ref, { tMs: m.t_ms, cluster: m.cluster, build: () => clusterSelection(m, name) });
    for (const hit of m.failed_hits ?? []) {
      add(hit.event_ref, { tMs: hit.t_ms, cluster: null, build: () => failedHitSelection(m, hit, name) });
    }
  }
  for (const f of timeline.failures) {
    const name = nameOf(f.mechanic_id);
    add(f.ref, { tMs: f.t_ms, cluster: null, failure: f.failure, build: () => failureSelection(f, name) });
  }
  for (const d of timeline.deaths) {
    add(d.ref, {
      tMs: d.t_ms,
      cluster: null,
      build: () => ({
        ref: d.ref,
        cluster: null,
        kind: "death",
        tMs: d.t_ms,
        label: d.name,
        spots: d.place ? [{ place: d.place, role: "death", label: d.name }] : [],
        geometry: null,
        involved: [d.name],
      }),
    });
  }
  const timed = (ref: string, kind: SelectionKind, tMs: number, label: string, involved: string[] = []) =>
    add(ref, { tMs, cluster: null, build: () => ({ ref, cluster: null, kind, tMs, label, spots: [], geometry: null, involved }) });
  for (const d of timeline.dispels) timed(d.event_ref, "dispel", d.t_ms, d.aura ?? d.spell ?? "Dispel", uniq([d.player, d.dispeller]));
  for (const c of timeline.cooldowns) timed(c.ref, "cooldown", c.t_ms, c.spell, uniq([c.caster, c.recipient]));
  for (const w of timeline.windows) timed(w.ref, "window", w.t_ms, w.name ?? w.window_id);
  for (const b of timeline.burns) timed(b.ref, "burn", b.start_ms, b.name ?? b.burn_id);
  for (const list of byRef.values()) list.sort((a, b) => a.tMs - b.tMs);
  return { byRef };
}

const indexes = new WeakMap<PullTimelineData, { nameOf: (mechanicId: string) => string; index: RefIndex }>();

/** `buildRefIndex`, worked out once per timeline: the page's selection and the detail window both read it. */
export function refIndexFor(timeline: PullTimelineData, nameOf: (mechanicId: string) => string): RefIndex {
  const kept = indexes.get(timeline);
  if (kept?.nameOf === nameOf) return kept.index;
  const index = buildRefIndex(timeline, nameOf);
  indexes.set(timeline, { nameOf, index });
  return index;
}

/** Within this of the playhead, a mechanic's record is the one meant by its ref alone. */
const NEAR_MS = 500;

/**
 * What `ref` (and `cluster`, or `failure` outside clusters) selects on the replay, or null when the timeline holds no
 * record of it. A mechanic's ref without either picks its record nearest `nearMs` when one is within half a second,
 * else its earliest.
 */
export function resolveSelection(
  index: RefIndex,
  ref: string | null,
  cluster: number | null,
  nearMs: number | null,
  failure: number | null = null,
): Selection | null {
  if (!ref) return null;
  const candidates = index.byRef.get(ref);
  if (!candidates?.length) return null;
  if (cluster !== null) {
    const hit = candidates.find((c) => c.cluster === cluster);
    if (hit) return hit.build();
  }
  if (failure !== null) {
    const hit = candidates.find((c) => c.failure === failure);
    if (hit) return hit.build();
  }
  if (nearMs !== null) {
    let best: Candidate | null = null;
    for (const c of candidates) {
      const d = Math.abs(c.tMs - nearMs);
      if (d <= NEAR_MS && (!best || d < Math.abs(best.tMs - nearMs))) best = c;
    }
    if (best) return best.build();
  }
  return candidates[0]!.build();
}

export type EventRecord = Schema<"EventRecord">;

/** An event ref the timeline doesn't hold, from its evidence record: its time and the players it names; no place. */
export function eventSelection(record: Pick<EventRecord, "ref" | "t_ms" | "ability" | "type" | "target" | "source">): Selection {
  return {
    ref: record.ref,
    cluster: null,
    kind: "event",
    tMs: record.t_ms,
    label: record.ability ?? record.type,
    spots: [],
    geometry: null,
    involved: uniq([record.target, record.source]),
  };
}

// ---------------------------------------------------------------------------
// The selected moment
// ---------------------------------------------------------------------------

/** What `momentOf` needs of a Moments list entry (marks.ts's Moment). */
export interface MomentLike {
  id: string;
  kind: string;
  tMs: number;
  ref: string;
  cluster?: number;
  failure?: number;
}

/**
 * The Moments row the selection is: `picked` (the row clicked or stepped to) while it still names the selected ref
 * (and its cluster or failure), else the record's own row (not a finding citing it) at the selection's moment, else
 * null.
 */
export function momentOf<M extends MomentLike>(
  moments: readonly M[],
  ref: string | null,
  cluster: number | null,
  selection: Pick<Selection, "tMs"> | null,
  picked: M | null,
  failure: number | null = null,
): M | null {
  if (!ref) return null;
  const same = (m: M) =>
    m.ref === ref &&
    (m.cluster ?? null) === (cluster ?? m.cluster ?? null) &&
    (m.failure ?? null) === (failure ?? m.failure ?? null);
  if (picked && same(picked)) return picked;
  const rows = moments.filter((m) => same(m) && m.kind !== "finding");
  if (!rows.length) return null;
  if (!selection) return rows[0]!;
  return rows.reduce((best, m) => (Math.abs(m.tMs - selection.tMs) < Math.abs(best.tMs - selection.tMs) ? m : best));
}
