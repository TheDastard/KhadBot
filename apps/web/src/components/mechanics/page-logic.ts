// apps/web/src/components/mechanics/page-logic.ts
//
// The mechanic page's pure logic: the number a rule measured in words, who was charged for what, the night's players,
// each debuff's wait and the hits that can be placed on the floor. Like logic.ts it judges nothing.

import type { Schema } from "@khadbot/api-client";

import { formatCompact } from "@/lib/format";

import type { BossMechanic } from "./grid-logic";
import { castsFinished, plural } from "./logic";
import type { MechanicTime, PullMechanic, Reading } from "./queries";

type Timeline = Schema<"PullTimeline">;

// ---------------------------------------------------------------------------
// The number a rule measured
// ---------------------------------------------------------------------------

export const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

/** What the rule measured at one time it came up, against the rule's own number; null when it measures nothing. */
export function measuredText(m: Pick<PullMechanic, "rule" | "limit">, o: MechanicTime): string | null {
  const value = m.limit?.value ?? null;
  const ms = m.limit?.ms ?? null;
  const numbers = o.players.flatMap((p) => (p.measured === null ? [] : [p.measured!]));
  const most = numbers.length > 0 ? Math.max(...numbers) : null;
  switch (m.rule) {
    case "cast_completed":
    case "not_interrupted":
      return o.started === null ? null : castsFinished(o);
    case "soak_count_lt":
      return o.measured === null ? null : `${o.measured} in it, ${value} needed`;
    case "enemy_aura_applied":
      return o.measured === null ? null : `Kept for ${seconds(o.measured!)}`;
    case "debuff_stacks_gt":
      return most === null ? null : `${plural(most, "stack")}, ${value} allowed`;
    case "debuff_duration_gt":
      return most === null || ms === null ? null : `${seconds(most)}, ${seconds(ms)} allowed`;
    case "hit_amount_gt":
      return most === null || value === null ? null : `${formatCompact(most)}, ${formatCompact(value)} allowed`;
    default:
      return null;
  }
}

// ---------------------------------------------------------------------------
// Who one time was charged to
// ---------------------------------------------------------------------------

/** Why a failure stands out, in a word; null for one under the limits. */
const REASONS: [Reading["reason"], string][] = [
  ["killed", "Led to a death"],
  ["raid", "Too many at once to be one player's"],
  ["job", "Keeps going wrong"],
  ["repeat", "Keep failing it"],
  [null, "Under the limits"],
];

export interface Charged {
  words: string;
  players: { actorId: number; failures: number }[];
}

/** The players charged at one time, by why it stands out; after the wipe, all of them in one group. */
export function chargedAt(o: MechanicTime): Charged[] {
  const named = o.players.filter((p) => p.actor_id !== null);
  if (o.after_wipe) {
    const late = named.filter((p) => p.failures_after_wipe > 0);
    if (late.length === 0) return [];
    return [
      {
        words: "After the wipe",
        players: late.map((p) => ({ actorId: p.actor_id!, failures: p.failures_after_wipe })),
      },
    ];
  }
  return REASONS.map(([reason, words]) => ({
    words,
    players: named
      .filter((p) => p.failures > 0 && p.reason === reason)
      .map((p) => ({ actorId: p.actor_id!, failures: p.failures })),
  })).filter((g) => g.players.length > 0);
}

// ---------------------------------------------------------------------------
// The night's players
// ---------------------------------------------------------------------------

export interface NightPlayer {
  actorId: number;
  /** Times they failed it, over the times they could have; null where the log can't say. */
  failed: number | null;
  chances: number | null;
  failures: number;
  pulls: number;
  damage: number;
}

/** Everyone charged before a pull was decided, those who failed it most often first. */
export function nightPlayers(m: BossMechanic): NightPlayer[] {
  const pulls = new Map<number, Set<number>>();
  for (const o of m.occurrences) {
    for (const p of o.players) if (p.failures > 0) pulls.set(p.actor_id, (pulls.get(p.actor_id) ?? new Set()).add(o.fight));
  }
  return m.players
    .filter((p) => p.failures > 0)
    .map((p) => ({
      actorId: p.actor_id,
      failed: p.failed_chances,
      chances: p.chances,
      failures: p.failures,
      pulls: pulls.get(p.actor_id)?.size ?? 0,
      damage: p.failed_damage,
    }))
    .sort((a, b) => b.failures - a.failures || b.damage - a.damage || a.actorId - b.actorId);
}

// ---------------------------------------------------------------------------
// Waits: how long each debuff stayed on
// ---------------------------------------------------------------------------

export interface Wait {
  key: string;
  ref: string;
  tMs: number;
  actorId: number;
  ms: number;
  late: boolean;
  afterWipe: boolean;
  /** Who dispelled it; null when the log has no dispel for it. */
  dispeller: string | null;
}

/** A dispel belongs to the debuff applied at the same moment to the same player; rows can be a few ms apart. */
const SAME_MS = 100;

export function waitsOf(
  m: PullMechanic,
  dispels: Timeline["dispels"],
  abilityIds: readonly number[],
  nameOf: (id: number) => string,
): Wait[] {
  return m.occurrences.flatMap((o) =>
    o.players
      .filter((p) => p.actor_id !== null && p.measured !== null)
      .map((p) => {
        const dispel = dispels.find(
          (d) =>
            d.player === nameOf(p.actor_id!) &&
            abilityIds.includes(d.aura_id) &&
            d.applied_ms !== null &&
            Math.abs(d.applied_ms! - o.t_ms) <= SAME_MS,
        );
        return {
          key: `${o.n}-${p.actor_id}`,
          ref: o.ref,
          tMs: o.t_ms,
          actorId: p.actor_id!,
          ms: p.measured!,
          late: p.failures + p.failures_after_wipe > 0,
          afterWipe: o.after_wipe,
          dispeller: dispel?.dispeller ?? null,
        };
      }),
  );
}

// ---------------------------------------------------------------------------
// Failed hits on the floor
// ---------------------------------------------------------------------------

export interface PlacedHit {
  key: string;
  x: number;
  y: number;
  tMs: number;
  player: string | null;
  /** Which time it came up, for the mark's number; null when it falls in none. */
  n: number | null;
}

export interface FloorHits {
  /** Every failed hit, placed or not. */
  total: number;
  uimapId: number | null;
  placed: PlacedHit[];
}

/** The mechanic's failed hits, those with a place on the floor most of them landed on, before `untilMs`. */
export function floorHits(m: PullMechanic, mechanics: Timeline["mechanics"], untilMs: number | null): FloorHits {
  const hits = mechanics
    .filter((c) => c.mechanic_id === m.mechanic_id)
    .flatMap((c) => c.failed_hits ?? [])
    .filter((h) => untilMs === null || h.t_ms <= untilMs);
  const floors = new Map<number, number>();
  for (const { place } of hits) if (place) floors.set(place.uimap_id, (floors.get(place.uimap_id) ?? 0) + 1);
  const uimapId = [...floors].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
  const placed = hits.flatMap((h) =>
    h.place && h.place.uimap_id === uimapId
      ? [
          {
            key: h.event_ref,
            x: h.place.x,
            y: h.place.y,
            tMs: h.t_ms,
            player: h.player,
            n: m.occurrences.findLast((o) => o.t_ms <= h.t_ms)?.n ?? null,
          },
        ]
      : [],
  );
  return { total: hits.length, uimapId, placed };
}
