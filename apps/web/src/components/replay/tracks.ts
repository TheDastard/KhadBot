// apps/web/src/components/replay/tracks.ts
//
// Where each unit is at the playhead, from the positions route's recorded samples only (`PullPositions`, world yards):
//
//   - a unit moves in a straight line from sample to sample, lightly smoothed (`smoothAt`). Across a gap longer than
//     `MAX_GAP_MS` it still does, but is marked `held` with its sample's age,
//     since where it was meanwhile is a guess; the renderer dims such a player. It holds at the last sample past the
//     end of its track and before a teleport, a death or a change of floor;
//   - a dead player (a timeline death at or before the playhead with no sample after it) is held at the last sample at
//     or before the death, where the renderer draws a grey cross;
//   - an NPC (`npcAt`) moves like a player; in a longer gap it is fresh up to `NPC_FRESH_MS` after its latest sample,
//     then stale (drawn dashed), and is no longer drawn once that sample is `NPC_STALE_CUTOFF_MS` old. One that left
//     without dying (the route's `gone_ms`) goes `NPC_GONE_LINGER_MS` after it was last heard of. An NPC with a recorded
//     death (the route's `death_ms`) and no sample after it is dead at its last sample, and leaves `NPC_DEAD_LINGER_MS`
//     after the death;
//   - adds are numbered within their name by first appearance, and each add name gets a shape and an accent
//     (`npcMarks`); the boss (the route's `boss`) gets neither;
//   - the floor drawn is the one most players' samples are on at the playhead (`floorAt`).
//
// Pure functions over arrays, without the DOM, so they are tested on their own (tracks.test.ts).

import type { ApiGet } from "@khadbot/api-client";

export type PullPositionsData = ApiGet<"/v1/reports/{code}/pulls/{fight}/positions">;
export type Role = NonNullable<PullPositionsData["actors"][number]["role"]>;

/** A player marker's shape: the game's role icons, a shield for a tank and a cross for a healer, else a dot. */
export type RoleShape = "shield" | "cross" | "dot";

/** The shape a role is drawn as, on the floor and on the raid frames (WEB-61: the role is never colour alone). */
export function roleShape(role: Role | null | undefined): RoleShape {
  return role === "tank" ? "shield" : role === "healer" ? "cross" : "dot";
}

/** A role's word, for accessible names: "Tank", "Healer", "Damage", or null without one. */
export function roleName(role: Role | null | undefined): string | null {
  return role === "tank" ? "Tank" : role === "healer" ? "Healer" : role === "damage" ? "Damage" : null;
}

/** Between samples at most this far apart a unit's place is known closely; in a longer gap it is a guess (`held`). */
export const MAX_GAP_MS = 1500;
/** A longer gap that takes more than this speed to cross (twice a player's run) is a teleport, and isn't crossed. */
export const BRIDGE_MAX_YD_S = 14;
/** How far to either side of the playhead a path is averaged, and in how many steps. */
export const SMOOTH_MS = 150;
const SMOOTH_STEPS = 4;
/** An NPC's latest sample is fresh (drawn solid) up to this age; older, it is stale (drawn dashed). */
export const NPC_FRESH_MS = 3000;
/** An NPC with no sample for this long, and no recorded death, is no longer drawn: it left, or died unrecorded. */
export const NPC_STALE_CUTOFF_MS = 20_000;
/** A dead NPC stays on the floor, crossed out, this long after its death, then is no longer drawn. */
export const NPC_DEAD_LINGER_MS = 3000;
/** An NPC that left without dying is drawn this long after the log last has anything of it. */
export const NPC_GONE_LINGER_MS = 500;
/** The followed player's trail. */
export const TRAIL_MS = 5000;

/** One unit's samples, oldest first, in parallel arrays (the route's `PositionTrack`). */
export interface Track {
  t_ms: readonly number[];
  x: readonly number[];
  y: readonly number[];
  uimap_id: readonly number[];
}

export interface Unit {
  /** `actorId` or `actorId:instance`: what the replay keys a unit by. */
  key: string;
  actorId: number;
  instance: number | null;
  name: string;
  kind: "player" | "npc";
  className: string | null;
  /** A player's role from their spec in the pull (the positions route); null or absent without one. */
  role?: Role | null;
  /** True for an NPC the log names as the encounter's boss. */
  boss?: boolean;
  /** An NPC's game ID, which its portrait is listed by; null or absent for a player. */
  gameId?: number | null;
  track: Track;
  /** Health in percent at its sample times (at most one a second); empty without a series. */
  health: { t_ms: readonly number[]; pct: readonly number[] };
  /** Death times, ascending: a player's from the timeline (matched by name), an NPC's from the route. */
  deaths: readonly number[];
  /** When an NPC that left without dying was last heard of (the route's `gone_ms`); null or absent otherwise. */
  goneMs?: number | null;
}

export interface UnitAt {
  x: number;
  y: number;
  uimapId: number;
  /** How old the unit's latest sample is, ms; 0 between samples at most `MAX_GAP_MS` apart. */
  ageMs: number;
  /** True when its place is a guess: in a gap longer than `MAX_GAP_MS`, or past its last sample. */
  held: boolean;
  dead: boolean;
}

/** An NPC at the playhead: where it is, and whether it is fresh, stale or dead. */
export interface NpcAt extends UnitAt {
  state: "fresh" | "stale" | "dead";
  /** The death it is crossed out for, ms from fight start; null unless dead. */
  deathMs: number | null;
}

export function unitKey(actorId: number, instance: number | null | undefined): string {
  return instance === null || instance === undefined ? String(actorId) : `${actorId}:${instance}`;
}

// ---------------------------------------------------------------------------
// Search
// ---------------------------------------------------------------------------

/** The index of the last item at or before `ms` in `items`, ascending by `at`, or -1 when every one is after it. */
export function indexAtOrBeforeBy<T>(items: readonly T[], ms: number, at: (item: T) => number): number {
  let lo = 0;
  let hi = items.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (at(items[mid]!) <= ms) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found;
}

const itself = (ms: number) => ms;

/** The index of the last time at or before `ms` in ascending `times`, or -1 when every time is after it. */
export function indexAtOrBefore(times: readonly number[], ms: number): number {
  return indexAtOrBeforeBy(times, ms, itself);
}

// ---------------------------------------------------------------------------
// Placing units
// ---------------------------------------------------------------------------

/** The latest death at or before `ms`, if the track has no sample after it (a resurrected player moves again). */
export function deathAt(unit: Pick<Unit, "deaths" | "track">, ms: number): number | null {
  const i = indexAtOrBefore(unit.deaths, ms);
  if (i < 0) return null;
  const death = unit.deaths[i]!;
  const j = indexAtOrBefore(unit.track.t_ms, ms);
  if (j >= 0 && unit.track.t_ms[j]! > death) return null;
  return death;
}

/** The latest death of any of `units` at or before `ms`, or 0 without one. */
export function lastDeathMs(units: readonly Pick<Unit, "deaths">[], ms: number): number {
  return units.reduce((last, u) => {
    const i = indexAtOrBefore(u.deaths, ms);
    return i < 0 ? last : Math.max(last, u.deaths[i]!);
  }, 0);
}

/** How many of the pull's players are alive at `ms`; one the log hasn't placed yet is alive, as everyone is at 0:00. */
export function playersAlive(units: readonly Pick<Unit, "kind" | "deaths" | "track">[], ms: number): { alive: number; players: number } {
  const players = units.filter((u) => u.kind === "player");
  return { alive: players.filter((u) => deathAt(u, ms) === null).length, players: players.length };
}

/**
 * True when a unit moves from sample `i` to the next one. It doesn't without a next sample, to another floor, past a
 * death (what comes after it is the unit alive again, elsewhere), or over a long gap only a teleport could cross.
 */
function leadsOn(track: Track, deaths: readonly number[], i: number): boolean {
  const j = i + 1;
  if (j >= track.t_ms.length || track.uimap_id[i] !== track.uimap_id[j]) return false;
  const t0 = track.t_ms[i]!;
  const t1 = track.t_ms[j]!;
  const d = indexAtOrBefore(deaths, t1 - 1);
  if (d >= 0 && deaths[d]! >= t0) return false;
  if (t1 - t0 <= MAX_GAP_MS) return true;
  const yards = Math.hypot(track.x[j]! - track.x[i]!, track.y[j]! - track.y[i]!);
  return (yards * 1000) / (t1 - t0) <= BRIDGE_MAX_YD_S;
}

/** The recorded path at `ms`, in straight lines between samples; `i` is the last sample at or before `ms`. */
function pathAt(track: Track, deaths: readonly number[], i: number, ms: number): [number, number] {
  const x0 = track.x[i]!;
  const y0 = track.y[i]!;
  if (!leadsOn(track, deaths, i)) return [x0, y0];
  const f = (ms - track.t_ms[i]!) / (track.t_ms[i + 1]! - track.t_ms[i]!);
  return [x0 + (track.x[i + 1]! - x0) * f, y0 + (track.y[i + 1]! - y0) * f];
}

/**
 * The path at `ms`, averaged over `SMOOTH_MS` to either side with the middle weighing most, which rounds the corners
 * and evens out the speed between samples. The window narrows towards either end of an unbroken stretch, so a unit
 * starts and stops exactly on its samples and nothing is averaged across a death, a teleport or a change of floor.
 */
function smoothAt(track: Track, deaths: readonly number[], i: number, ms: number): [number, number] {
  const t = track.t_ms;
  let lo = i;
  while (lo > 0 && t[lo]! > ms - SMOOTH_MS && leadsOn(track, deaths, lo - 1)) lo--;
  let hi = i;
  while (t[hi]! < ms + SMOOTH_MS && leadsOn(track, deaths, hi)) hi++;
  const half = Math.min(SMOOTH_MS, ms - t[lo]!, t[hi]! - ms);
  if (half <= 0) return pathAt(track, deaths, i, ms);
  let x = 0;
  let y = 0;
  let weights = 0;
  let k = lo;
  for (let step = -SMOOTH_STEPS; step <= SMOOTH_STEPS; step++) {
    const at = ms + (half * step) / SMOOTH_STEPS;
    while (k < hi && t[k + 1]! <= at) k++;
    const weight = SMOOTH_STEPS + 1 - Math.abs(step);
    const [px, py] = pathAt(track, deaths, k, at);
    x += px * weight;
    y += py * weight;
    weights += weight;
  }
  return [x / weights, y / weights];
}

/** Where a living unit is at `ms`, from sample `i`, the last at or before it. */
function livingAt({ track, deaths }: Pick<Unit, "track" | "deaths">, i: number, ms: number): UnitAt {
  const [x, y] = smoothAt(track, deaths, i, ms);
  const age = ms - track.t_ms[i]!;
  const close = age === 0 || (leadsOn(track, deaths, i) && track.t_ms[i + 1]! - track.t_ms[i]! <= MAX_GAP_MS);
  return { x, y, uimapId: track.uimap_id[i]!, ageMs: close ? 0 : age, held: !close, dead: false };
}

/**
 * Where a player is at `ms`: on their smoothed path, or at their latest sample where nothing leads on from it. Dead
 * players hold at their last sample at or before the death. Null before the first sample.
 */
export function playerAt(unit: Pick<Unit, "track" | "deaths">, ms: number): UnitAt | null {
  const { track } = unit;
  const death = deathAt(unit, ms);
  if (death !== null) {
    const d = indexAtOrBefore(track.t_ms, death);
    if (d < 0) return null;
    return { x: track.x[d]!, y: track.y[d]!, uimapId: track.uimap_id[d]!, ageMs: ms - track.t_ms[d]!, held: true, dead: true };
  }
  const i = indexAtOrBefore(track.t_ms, ms);
  return i < 0 ? null : livingAt(unit, i, ms);
}

/**
 * Where an NPC is at `ms`, placed as a player is. Gone `NPC_GONE_LINGER_MS` after its `goneMs`. Dead (a recorded death with no sample after it) at its last sample at or
 * before the death, until `NPC_DEAD_LINGER_MS` after it; otherwise fresh or stale by the sample's age, until
 * `NPC_STALE_CUTOFF_MS`. Null before the first sample and once it is no longer drawn.
 */
export function npcAt(unit: Pick<Unit, "track" | "deaths" | "goneMs">, ms: number): NpcAt | null {
  const { track } = unit;
  const death = deathAt(unit, ms);
  if (death !== null) {
    if (ms - death > NPC_DEAD_LINGER_MS) return null;
    const d = indexAtOrBefore(track.t_ms, death);
    if (d < 0) return null;
    const ageMs = ms - track.t_ms[d]!;
    return { x: track.x[d]!, y: track.y[d]!, uimapId: track.uimap_id[d]!, ageMs, held: true, dead: true, state: "dead", deathMs: death };
  }
  const i = indexAtOrBefore(track.t_ms, ms);
  if (i < 0) return null;
  if (unit.goneMs != null && ms > unit.goneMs + NPC_GONE_LINGER_MS) return null;
  const at = livingAt(unit, i, ms);
  if (at.ageMs > NPC_STALE_CUTOFF_MS) return null;
  return { ...at, state: at.ageMs > NPC_FRESH_MS ? "stale" : "fresh", deathMs: null };
}

// ---------------------------------------------------------------------------
// Telling enemies apart
// ---------------------------------------------------------------------------

/** The shapes add names take, in order of each name's first appearance; never a disc (the boss) or a player's. */
export const ADD_SHAPES = ["diamond", "triangle", "square", "hexagon"] as const;
export type AddShape = (typeof ADD_SHAPES)[number];
/** The accents add names take, alternating; palette tokens clear of every class colour. The shape differs anyway. */
export const ADD_ACCENTS = ["warn", "info"] as const;
export type AddAccent = (typeof ADD_ACCENTS)[number];

export interface NpcMark {
  /** The boss is a larger disc with its portrait; every other NPC is an add. */
  boss: boolean;
  /** 1, 2, 3 by first appearance among the adds of its name; null for the boss. */
  number: number | null;
  shape: AddShape | null;
  accent: AddAccent | null;
}

/**
 * How each NPC unit is marked, by unit key: bosses as bosses; adds numbered within their name by first sample (then
 * instance), and each add name given the next shape and accent in order of its first appearance in the pull.
 */
export function npcMarks(units: readonly Pick<Unit, "key" | "kind" | "name" | "instance" | "boss" | "track">[]): Map<string, NpcMark> {
  const adds = units
    .filter((u) => u.kind === "npc" && !u.boss)
    .sort((a, b) => (a.track.t_ms[0] ?? 0) - (b.track.t_ms[0] ?? 0) || (a.instance ?? 0) - (b.instance ?? 0) || a.key.localeCompare(b.key));
  const out = new Map<string, NpcMark>();
  for (const u of units) if (u.kind === "npc" && u.boss) out.set(u.key, { boss: true, number: null, shape: null, accent: null });
  const names = new Map<string, number>();
  const counts = new Map<string, number>();
  for (const u of adds) {
    if (!names.has(u.name)) names.set(u.name, names.size);
    const n = (counts.get(u.name) ?? 0) + 1;
    counts.set(u.name, n);
    const k = names.get(u.name)!;
    out.set(u.key, { boss: false, number: n, shape: ADD_SHAPES[k % ADD_SHAPES.length]!, accent: ADD_ACCENTS[k % ADD_ACCENTS.length]! });
  }
  return out;
}

/** A player's health at `ms` (the latest value at or before it), or null without one. */
export function healthAt(unit: Pick<Unit, "health">, ms: number): number | null {
  const i = indexAtOrBefore(unit.health.t_ms, ms);
  return i < 0 ? null : unit.health.pct[i]!;
}

/**
 * The followed player's trail: their samples over the `TRAIL_MS` before `ms`, then where they are now, split into
 * runs wherever two samples are more than `MAX_GAP_MS` apart or change floor (a gap is never drawn across). Only
 * points on `uimapId` are kept.
 */
export function trailAt(track: Track, ms: number, uimapId: number, now: UnitAt | null): Array<Array<[number, number]>> {
  const end = indexAtOrBefore(track.t_ms, ms);
  if (end < 0) return [];
  let start = indexAtOrBefore(track.t_ms, ms - TRAIL_MS) + 1;
  if (start < 0) start = 0;
  const runs: Array<Array<[number, number]>> = [];
  let run: Array<[number, number]> = [];
  let prevT = -Infinity;
  for (let i = start; i <= end; i++) {
    const t = track.t_ms[i]!;
    if (track.uimap_id[i] !== uimapId || t - prevT > MAX_GAP_MS) {
      if (run.length > 1) runs.push(run);
      run = [];
    }
    if (track.uimap_id[i] === uimapId) run.push([track.x[i]!, track.y[i]!]);
    prevT = t;
  }
  if (now && !now.held && now.uimapId === uimapId && track.t_ms[end]! < ms) run.push([now.x, now.y]);
  if (run.length > 1) runs.push(run);
  return runs;
}

/**
 * The floor to draw at `ms`: the one most players' samples are on (their latest at or before it); before any sample,
 * the floor of the first sample. Ties go to the lower UiMap ID. Null when there are no samples at all.
 */
export function floorAt(units: readonly Pick<Unit, "kind" | "track">[], ms: number): number | null {
  const counts = new Map<number, number>();
  let first: { t: number; map: number } | null = null;
  for (const u of units) {
    const t = u.track.t_ms;
    if (!t.length) continue;
    if (!first || t[0]! < first.t) first = { t: t[0]!, map: u.track.uimap_id[0]! };
    if (u.kind !== "player") continue;
    const i = indexAtOrBefore(t, ms);
    if (i < 0) continue;
    const map = u.track.uimap_id[i]!;
    counts.set(map, (counts.get(map) ?? 0) + 1);
  }
  let best: number | null = null;
  let bestN = 0;
  for (const [map, n] of counts) {
    if (n > bestN || (n === bestN && best !== null && map < best)) {
      best = map;
      bestN = n;
    }
  }
  return best ?? first?.map ?? null;
}

// ---------------------------------------------------------------------------
// From the route
// ---------------------------------------------------------------------------

/**
 * The route's payload as units: one per actor with a track, players first (by name), then NPCs (by name and instance).
 * Samples on UiMap 0 are dropped (the route never lists them; a stray one would put a dot at the world's origin).
 * Players' deaths come from the timeline's death markers, matched by name; NPCs' from the route's `death_ms`.
 */
export function buildUnits(data: PullPositionsData, deaths: readonly { name: string; t_ms: number }[] = []): Unit[] {
  const actors = new Map(data.actors.map((a) => [unitKey(a.id, a.instance), a]));
  const health = new Map(data.health.map((h) => [unitKey(h.actor_id, h.instance), h]));
  const deathsByName = new Map<string, number[]>();
  for (const d of deaths) deathsByName.set(d.name, [...(deathsByName.get(d.name) ?? []), d.t_ms]);
  const units: Unit[] = [];
  for (const tr of data.tracks) {
    const key = unitKey(tr.actor_id, tr.instance);
    const actor = actors.get(key) ?? actors.get(unitKey(tr.actor_id, null));
    if (!actor) continue;
    const track = dropMapZero(tr);
    if (!track.t_ms.length) continue;
    const h = health.get(key);
    units.push({
      key,
      actorId: tr.actor_id,
      instance: tr.instance,
      name: actor.name,
      kind: actor.kind,
      className: actor.class_name,
      role: actor.kind === "player" ? (actor.role ?? null) : null,
      boss: actor.kind === "npc" && (actor.boss ?? false),
      gameId: actor.kind === "npc" ? (actor.game_id ?? null) : null,
      track,
      health: h ? { t_ms: h.t_ms, pct: h.pct } : { t_ms: [], pct: [] },
      deaths:
        actor.kind === "player"
          ? [...(deathsByName.get(actor.name) ?? [])].sort((a, b) => a - b)
          : [...(actor.death_ms ?? [])].sort((a, b) => a - b),
      goneMs: actor.kind === "npc" ? (actor.gone_ms ?? null) : null,
    });
  }
  units.sort((a, b) =>
    a.kind !== b.kind
      ? a.kind === "player"
        ? -1
        : 1
      : a.name.localeCompare(b.name) || (a.instance ?? 0) - (b.instance ?? 0),
  );
  return units;
}

function dropMapZero(tr: Track): Track {
  if (!tr.uimap_id.includes(0)) return tr;
  const keep = tr.uimap_id.map((m, i) => (m === 0 ? -1 : i)).filter((i) => i >= 0);
  return {
    t_ms: keep.map((i) => tr.t_ms[i]!),
    x: keep.map((i) => tr.x[i]!),
    y: keep.map((i) => tr.y[i]!),
    uimap_id: keep.map((i) => tr.uimap_id[i]!),
  };
}
