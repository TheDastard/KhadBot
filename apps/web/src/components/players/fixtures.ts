// apps/web/src/components/players/fixtures.ts
//
// A pull's players, mechanics and casts as the API serves them, made up for the tests.

import type { PullMechanic, PullMechanicsData, Reading } from "@/components/mechanics/queries";

import type { PullPlayer, TimelineData } from "./logic";

export const player = (actor_id: number, name: string, role: PullPlayer["role"] = null): PullPlayer => ({
  actor_id,
  name,
  class_name: "Mage",
  role,
});

export const reading = (actor_id: number | null, failures: number, reason: Reading["reason"] = null, late = 0): Reading => ({
  actor_id,
  failures,
  failures_after_wipe: late,
  reason,
  hit: true,
  measured: null,
  dist_yd: null,
});

interface Charged {
  actor_id: number;
  failures: number;
  occurrences?: number;
  chances?: number | null;
  stand_out?: number;
  failed_damage?: number;
}

export function mechanic(
  mechanic_id: string,
  name: string,
  players: Charged[],
  readings: Reading[][] = [],
  over: Partial<PullMechanic> = {},
): PullMechanic {
  return {
    mechanic_id,
    name,
    rule: "hit",
    charges: true,
    players: players.map((p) => ({ occurrences: p.failures, chances: null, stand_out: 0, failed_damage: 0, ...p })),
    occurrences: readings.map((r, i) => ({ n: i + 1, t_ms: (i + 1) * 10_000, players: r })),
    ...over,
  } as unknown as PullMechanic;
}

export function pullMechanics(
  players: PullPlayer[],
  mechanics: PullMechanic[],
  counts: { failures?: number; after_wipe?: number; stand_out?: number } = {},
  over: Partial<PullMechanicsData> = {},
): PullMechanicsData {
  const charged = (key: "failures" | "stand_out") => mechanics.reduce((n, m) => n + m.players.reduce((k, p) => k + p[key], 0), 0);
  const { failures = charged("failures"), stand_out = charged("stand_out"), after_wipe = 0 } = counts;
  return {
    pull_key: "A:2",
    outcome: "wipe",
    has_encounter_file: true,
    limits_text: ["It killed someone."],
    counts: { failures, stand_out, under: failures - stand_out, after_wipe },
    mechanics,
    players,
    ...over,
  } as unknown as PullMechanicsData;
}

export function cast(
  caster: string,
  spell: string,
  spell_id: number,
  t_ms: number,
  over: Partial<TimelineData["cooldowns"][number]> = {},
): TimelineData["cooldowns"][number] {
  return {
    t_ms,
    spell_id,
    spell,
    category: "defensive",
    caster,
    ref: `ev:A:2:cd:${spell_id}:${t_ms}`,
    target: "personal",
    role: null,
    end_ms: t_ms + 8_000,
    recipient: null,
    caster_role: null,
    ...over,
  };
}

export const timeline = (cooldowns: TimelineData["cooldowns"], over: Partial<TimelineData> = {}): TimelineData =>
  ({
    cutoff_ms: 90_000,
    cooldowns,
    windows: [{ window_id: "nova", name: "Nova", occurrence: 2, t_ms: 20_000 }],
    burns: [],
    ...over,
  }) as unknown as TimelineData;
