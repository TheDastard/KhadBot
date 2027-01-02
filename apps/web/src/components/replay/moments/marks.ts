// apps/web/src/components/replay/moments/marks.ts
//
// What the replay draws for the timeline's records, each only where its record says it took place (the markers'
// `place`, world yards, from the row's own position or the player's latest sample):
//
//   - a hit mark at the hit player's place for each cluster's first hit (`hit`) and each failed hit (`failure`, red);
//   - a ring at the caster's place for a failure on an enemy cast row (`cast`), labelled with the mechanic;
//   - a death mark at the player's place (`death`).
//
// A mark lives for its kind's `LIFETIME_MS` from its record's time and fades over it (no fade under reduced motion).
// A record without a place is never drawn: `activeMarks` still returns it, and the view counts the hits among them
// under the floor ("3 hits couldn't be placed"). The Moments list (failures, deaths, findings and enemy casts in one
// list, with filters and previous/next) is built here too. Pure functions, tested in marks.test.ts.

import type { ApiGet, Schema } from "@khadbot/api-client";

import { indexAtOrBefore } from "../tracks";

export type PullTimelineData = ApiGet<"/v1/reports/{code}/pulls/{fight}/timeline">;
export type Place = Schema<"Place">;

export type MarkKind = "hit" | "failure" | "cast" | "death";

export interface Mark {
  id: string;
  kind: MarkKind;
  tMs: number;
  place: Place | null;
  /** The ref a click selects (`?ref`), and for a mechanic its cluster (`?c`) or failure outside clusters (`?f`). */
  ref: string;
  cluster?: number;
  failure?: number;
  /** The mechanic's or the player's name. */
  label: string;
  /** For a hit: the player hit. */
  target?: string | null;
  /** For a failure judged by position: the distance the rule measured, yards. */
  distanceYd?: number | null;
}

export const LIFETIME_MS: Record<MarkKind, number> = { hit: 3000, failure: 3000, cast: 2500, death: 4000 };
const LONGEST_MS = Math.max(...Object.values(LIFETIME_MS));

function samePlace(a: Place | null | undefined, b: Place | null | undefined): boolean {
  if (!a || !b) return !a && !b;
  return a.x === b.x && a.y === b.y && a.uimap_id === b.uimap_id;
}

/**
 * Every mark of the pull, in time order. A cluster's first hit is left out when one of its failed hits is the same
 * hit (same time and place), so a failure is drawn once, in red. `nameOf` names a mechanic by ID.
 */
export function buildMarks(timeline: PullTimelineData, nameOf: (mechanicId: string) => string = (id) => id): Mark[] {
  const marks: Mark[] = [];
  for (const m of timeline.mechanics) {
    const name = m.name ?? nameOf(m.mechanic_id);
    const failed = m.failed_hits ?? [];
    const firstIsFailed = failed.some((f) => f.t_ms === m.t_ms && samePlace(f.place, m.place ?? null));
    if (!firstIsFailed) {
      marks.push({
        id: `hit:${m.ref}:${m.cluster}`,
        kind: "hit",
        tMs: m.t_ms,
        place: m.place ?? null,
        ref: m.ref,
        cluster: m.cluster,
        label: name,
      });
    }
    failed.forEach((f, i) =>
      marks.push({
        id: `fail:${m.ref}:${m.cluster}:${i}`,
        kind: "failure",
        tMs: f.t_ms,
        place: f.place,
        ref: m.ref,
        cluster: m.cluster,
        label: name,
        target: f.target,
        distanceYd: f.distance_yd,
      }),
    );
  }
  timeline.failures.forEach((f, i) => {
    // Only cast rows carry a place (aura and stack rows carry none), so a placed failure is an enemy cast.
    if (!f.place) return;
    marks.push({
      id: `cast:${f.ref}:${i}`,
      kind: "cast",
      tMs: f.t_ms,
      place: f.place,
      ref: f.ref,
      failure: f.failure,
      label: nameOf(f.mechanic_id),
    });
  });
  for (const d of timeline.deaths) {
    marks.push({ id: `death:${d.ref}`, kind: "death", tMs: d.t_ms, place: d.place ?? null, ref: d.ref, label: d.name });
  }
  marks.sort((a, b) => a.tMs - b.tMs || a.id.localeCompare(b.id));
  return marks;
}

export interface ActiveMark {
  mark: Mark;
  ageMs: number;
  /** 1 when it appears, falling to 0 at the end of its life; always 1 under reduced motion. */
  opacity: number;
}

/** The marks alive at `ms` (appeared at or before it, not yet past their lifetime), oldest first. */
export function activeMarks(marks: readonly Mark[], times: readonly number[], ms: number, reducedMotion = false): ActiveMark[] {
  const last = indexAtOrBefore(times, ms);
  const out: ActiveMark[] = [];
  for (let i = last; i >= 0; i--) {
    const mark = marks[i]!;
    const ageMs = ms - mark.tMs;
    if (ageMs > LONGEST_MS) break;
    const life = LIFETIME_MS[mark.kind];
    if (ageMs >= life) continue;
    out.push({ mark, ageMs, opacity: reducedMotion ? 1 : 1 - ageMs / life });
  }
  return out.reverse();
}

/** How many of `active` are hits (first hits and failed hits) without a place. */
export function unplacedHits(active: readonly ActiveMark[]): number {
  return active.filter((a) => (a.mark.kind === "hit" || a.mark.kind === "failure") && !a.mark.place).length;
}

/** A cast ring's radius, px: it grows over its life from `base`, or stays at `base` under reduced motion. */
export function castRadius(ageMs: number, base: number, reducedMotion = false): number {
  return reducedMotion ? base : base + (ageMs / LIFETIME_MS.cast) * base;
}

// ---------------------------------------------------------------------------
// Moments
// ---------------------------------------------------------------------------

export type MomentKind = "failure" | "death" | "finding" | "cast";
export type MomentFilter = "all" | "failures" | "deaths" | "findings" | "casts";

export interface Moment {
  id: string;
  kind: MomentKind;
  tMs: number;
  title: string;
  sub: string;
  ref: string;
  cluster?: number;
  /** A failure outside clusters' number (`?f`). */
  failure?: number;
  /** A failure's or an enemy cast's mechanic. */
  mechanicId?: string;
  /** A finding's confidence. */
  confidence?: string;
}

export interface FindingIn {
  id: string;
  claim: string;
  refs: readonly string[];
  confidence?: string;
}

/**
 * Failures, deaths, findings and enemy casts in time order. A finding is placed at the earliest timeline record it
 * cites (a death, a mechanic's first cluster or a failure); one citing none of them is left out.
 */
export function buildMoments(
  timeline: PullTimelineData,
  findings: readonly FindingIn[],
  nameOf: (mechanicId: string) => string = (id) => id,
): Moment[] {
  const out: Moment[] = [];
  const firstAt = new Map<string, number>();
  const seen = (ref: string, t: number) => firstAt.set(ref, Math.min(t, firstAt.get(ref) ?? Infinity));
  for (const m of timeline.mechanics) {
    seen(m.ref, m.t_ms);
    if (m.failures <= 0) continue;
    const name = m.name ?? nameOf(m.mechanic_id);
    const who = m.failed_players.length ? m.failed_players.join(", ") : `${m.failures} failed`;
    const dist = (m.failed_hits ?? []).find((f) => f.distance_yd !== null)?.distance_yd;
    out.push({
      id: `m:${m.ref}:${m.cluster}`,
      kind: "failure",
      tMs: m.t_ms,
      title: name,
      sub: dist !== undefined && dist !== null ? `${who} · ${dist.toFixed(1)} yd` : who,
      ref: m.ref,
      cluster: m.cluster,
      mechanicId: m.mechanic_id,
    });
  }
  timeline.failures.forEach((f, i) => {
    seen(f.ref, f.t_ms);
    const name = nameOf(f.mechanic_id);
    const who = f.player ?? f.target;
    out.push({
      id: `f:${f.ref}:${i}`,
      kind: f.place ? "cast" : "failure",
      tMs: f.t_ms,
      title: name,
      sub: f.place ? (who ? `Enemy cast · ${who}` : "Enemy cast · at the caster") : (who ?? "Failure"),
      ref: f.ref,
      failure: f.failure,
      mechanicId: f.mechanic_id,
    });
  });
  for (const d of timeline.deaths) {
    seen(d.ref, d.t_ms);
    out.push({ id: `d:${d.ref}`, kind: "death", tMs: d.t_ms, title: d.name, sub: "Died", ref: d.ref });
  }
  for (const f of findings) {
    const times = f.refs.map((r) => firstAt.get(r)).filter((t): t is number => t !== undefined);
    if (!times.length) continue;
    const ref = f.refs.find((r) => firstAt.get(r) === Math.min(...times))!;
    out.push({ id: `n:${f.id}`, kind: "finding", tMs: Math.min(...times), title: f.claim, sub: "Finding", ref, confidence: f.confidence });
  }
  out.sort((a, b) => a.tMs - b.tMs || a.id.localeCompare(b.id));
  return out;
}

/** Whether a moment shows under `filter`; an enemy cast failure counts as a failure and as a cast. */
export function momentMatches(m: Moment, filter: MomentFilter): boolean {
  switch (filter) {
    case "all":
      return true;
    case "failures":
      return m.kind === "failure" || m.kind === "cast";
    case "deaths":
      return m.kind === "death";
    case "findings":
      return m.kind === "finding";
    case "casts":
      return m.kind === "cast";
  }
}

/** The step a previous/next press goes to: the first moment after `ms` (or the last before it), else null. */
export function stepMoment<M extends { tMs: number }>(moments: readonly M[], ms: number, direction: 1 | -1): M | null {
  // A moment within half a second of the playhead counts as the current one, so a press always moves on.
  const EPS = 500;
  if (direction > 0) return moments.find((m) => m.tMs > ms + EPS) ?? null;
  for (let i = moments.length - 1; i >= 0; i--) if (moments[i]!.tMs < ms - EPS) return moments[i]!;
  return null;
}

/** The latest moment at or before `ms` (the row the list highlights), or null. */
export function currentMoment<M extends { tMs: number }>(moments: readonly M[], ms: number): M | null {
  let found: M | null = null;
  for (const m of moments) {
    if (m.tMs <= ms + 50) found = m;
    else break;
  }
  return found;
}
