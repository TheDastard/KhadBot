import type { Schema } from "@khadbot/api-client";
import { describe, expect, it } from "vitest";

import type { BossMechanic } from "./grid-logic";
import { chargedAt, floorHits, measuredText, nightPlayers, waitsOf } from "./page-logic";
import type { MechanicTime, PullMechanic, Reading } from "./queries";

type Timeline = Schema<"PullTimeline">;

const who = (actor_id: number | null, over: Partial<Reading> = {}) =>
  ({ actor_id, failures: 1, failures_after_wipe: 0, reason: null, hit: true, measured: null, dist_yd: null, ...over }) as Reading;
const time = (over: Partial<MechanicTime> = {}) =>
  ({ n: 1, ref: "ev:A:1:event:1", t_ms: 1000, outcome: "failed", after_wipe: false, measured: null, started: null, players: [], ...over }) as MechanicTime;
const rule = (name: string, value: number | null = null, ms: number | null = null) =>
  ({ rule: name, limit: { value, ms } }) as Pick<PullMechanic, "rule" | "limit">;

describe("the number a rule measured", () => {
  it.each([
    ["casts", rule("cast_completed"), time({ measured: 2, started: 24, players: [who(null, { failures: 2 })] }), "2 of 24 casts finished"],
    ["a cast nobody counted", rule("not_interrupted"), time(), null],
    ["a soak", rule("soak_count_lt", 5), time({ measured: 3 }), "3 in it, 5 needed"],
    ["stacks", rule("debuff_stacks_gt", 1), time({ players: [who(1, { measured: 1 }), who(2, { measured: 2 })] }), "2 stacks, 1 allowed"],
    ["one stack", rule("debuff_stacks_gt", 1), time({ players: [who(1, { measured: 1 })] }), "1 stack, 1 allowed"],
    ["a debuff's time", rule("debuff_duration_gt", null, 8000), time({ players: [who(1, { measured: 16_000 })] }), "16.0 s, 8.0 s allowed"],
    ["a hit's size", rule("hit_amount_gt", 500_000), time({ players: [who(1, { measured: 1_200_000 })] }), "1.2M, 500k allowed"],
    ["an enemy's aura", rule("enemy_aura_applied"), time({ measured: 4200 }), "Kept for 4.2 s"],
    ["a rule that measures nothing", rule("any_hit"), time({ players: [who(1)] }), null],
  ])("of %s", (_, m, o, text) => expect(measuredText(m, o)).toBe(text));
});

describe("who one time was charged to", () => {
  it("is grouped by why it stands out, those under the limits last", () => {
    const o = time({ players: [who(1), who(2, { reason: "repeat" }), who(3, { reason: "killed" }), who(4, { failures: 0 }), who(null, { reason: "raid" })] });
    expect(chargedAt(o).map((g) => [g.words, g.players.map((p) => p.actorId)])).toEqual([
      ["Led to a death", [3]],
      ["Keep failing it", [2]],
      ["Under the limits", [1]],
    ]);
  });

  it("is one group after the wipe, where nothing is sorted", () => {
    const o = time({ after_wipe: true, players: [who(1, { failures: 0, failures_after_wipe: 2 })] });
    expect(chargedAt(o)).toEqual([{ words: "After the wipe", players: [{ actorId: 1, failures: 2 }] }]);
  });
});

it("ranks the night's players, with a rate only where the log has chances, and leaves out who never failed", () => {
  const tally = (actor_id: number, failures: number, over = {}) => ({ actor_id, failures, failed_damage: 0, chances: null, failed_chances: null, ...over });
  const night = {
    players: [tally(1, 1), tally(2, 4, { chances: 5, failed_chances: 3 }), tally(3, 0), tally(4, 1, { failed_damage: 9 })],
    occurrences: [
      { fight: 1, players: [{ actor_id: 2, failures: 1 }, { actor_id: 1, failures: 1 }] },
      { fight: 2, players: [{ actor_id: 2, failures: 3 }, { actor_id: 4, failures: 0 }] },
    ],
  } as unknown as BossMechanic;
  expect(nightPlayers(night).map((p) => [p.actorId, p.failed, p.chances, p.pulls])).toEqual([
    [2, 3, 5, 2],
    [4, null, null, 0],
    [1, null, null, 1],
  ]);
});

describe("how long each debuff stayed on", () => {
  const dispel = (over = {}) => ({ applied_ms: 1050, aura_id: 9, player: "Fay", dispeller: "Hal", ...over }) as Timeline["dispels"][number];
  const m = {
    occurrences: [time({ players: [who(1, { measured: 12_000 }), who(2, { measured: 3000, failures: 0 }), who(3)] })],
  } as PullMechanic;
  const nameOf = (id: number) => ["", "Fay", "Gus"][id] ?? "";

  it("has a bar for each measured debuff, and who dispelled it", () => {
    expect(waitsOf(m, [dispel()], [9], nameOf).map((w) => [w.actorId, w.ms, w.late, w.dispeller])).toEqual([
      [1, 12_000, true, "Hal"],
      [2, 3000, false, null],
    ]);
  });

  it.each([
    ["another aura", { aura_id: 8 }],
    ["another application", { applied_ms: 5000 }],
    ["another player", { player: "Gus" }],
  ])("doesn't credit a dispel of %s", (_, over) => {
    expect(waitsOf(m, [dispel(over)], [9], nameOf)[0]!.dispeller).toBeNull();
  });
});

describe("the failed hits on the floor", () => {
  const hit = (t_ms: number, uimap_id: number | null) => ({
    event_ref: `ev:A:1:event:${t_ms}`,
    t_ms,
    player: "Fay",
    place: uimap_id === null ? null : { x: 1, y: 2, uimap_id },
  });
  const clusters = [
    { mechanic_id: "m", failed_hits: [hit(1000, 7), hit(1100, null), hit(2100, 7), hit(2200, 8), hit(9000, 7)] },
    { mechanic_id: "other", failed_hits: [hit(1000, 7)] },
  ] as unknown as Timeline["mechanics"];
  const m = { mechanic_id: "m", occurrences: [time(), time({ n: 2, t_ms: 2000 })] } as PullMechanic;

  it("counts every one and places those on the floor most landed on", () => {
    const got = floorHits(m, clusters, 5000);
    expect([got.total, got.uimapId]).toEqual([4, 7]);
    expect(got.placed.map((h) => [h.tMs, h.n])).toEqual([[1000, 1], [2100, 2]]);
    expect(floorHits(m, clusters, null).total).toBe(5);
  });

  it("says so when none has a place", () => {
    const none = [{ mechanic_id: "m", failed_hits: [hit(1000, null)] }] as unknown as Timeline["mechanics"];
    expect(floorHits(m, none, null)).toEqual({ total: 1, uimapId: null, placed: [] });
  });
});
