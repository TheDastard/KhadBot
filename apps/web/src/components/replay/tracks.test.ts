import { describe, expect, it } from "vitest";

import {
  BRIDGE_MAX_YD_S,
  buildUnits,
  deathAt,
  floorAt,
  healthAt,
  indexAtOrBefore,
  MAX_GAP_MS,
  NPC_DEAD_LINGER_MS,
  NPC_FRESH_MS,
  NPC_GONE_LINGER_MS,
  NPC_STALE_CUTOFF_MS,
  npcAt,
  npcMarks,
  playerAt,
  lastDeathMs,
  playersAlive,
  roleName,
  roleShape,
  SMOOTH_MS,
  trailAt,
  type PullPositionsData,
  type Track,
} from "./tracks";

const track = (rows: Array<[number, number, number, number?]>): Track => ({
  t_ms: rows.map((r) => r[0]),
  x: rows.map((r) => r[1]),
  y: rows.map((r) => r[2]),
  uimap_id: rows.map((r) => r[3] ?? 1),
});

describe("indexAtOrBefore", () => {
  const times = [100, 200, 200, 400];
  it("finds the last time at or before", () => {
    expect(indexAtOrBefore(times, 99)).toBe(-1);
    expect(indexAtOrBefore(times, 100)).toBe(0);
    expect(indexAtOrBefore(times, 250)).toBe(2);
    expect(indexAtOrBefore(times, 10_000)).toBe(3);
    expect(indexAtOrBefore([], 5)).toBe(-1);
  });
  it("takes the last of equal times", () => {
    expect(indexAtOrBefore([100, 200, 200, 300], 200)).toBe(2);
  });
});

describe("playerAt", () => {
  const unit = { track: track([[1000, 0, 0], [2000, 10, 20], [5000, 30, 30]]), deaths: [] as number[] };

  it("is nowhere before the first sample", () => {
    expect(playerAt(unit, 999)).toBeNull();
  });

  it("sits exactly on the first and last samples", () => {
    expect(playerAt(unit, 1000)).toMatchObject({ x: 0, y: 0, ageMs: 0, held: false, dead: false });
    expect(playerAt(unit, 5000)).toMatchObject({ x: 30, y: 30, ageMs: 0, held: false, dead: false });
  });

  it("moves in a straight line between samples at most 1.5 s apart", () => {
    const at = playerAt(unit, 1500)!;
    expect(at).toMatchObject({ ageMs: 0, held: false });
    expect([at.x, at.y]).toEqual([expect.closeTo(5), expect.closeTo(10)]);
  });

  it("crosses a longer gap too, but says its place is a guess and how old its sample is", () => {
    const at = playerAt(unit, 3500)!;
    expect(at).toMatchObject({ ageMs: 1500, held: true });
    expect([at.x, at.y]).toEqual([expect.closeTo(20), expect.closeTo(25)]);
  });

  it("holds through a longer gap that only a teleport could cross", () => {
    const far = (BRIDGE_MAX_YD_S * 2000) / 1000;
    const jump = (x: number) => ({ track: track([[0, 0, 0], [2000, x, 0]]), deaths: [] });
    expect(playerAt(jump(far), 1000)!.x).toBeCloseTo(far / 2);
    expect(playerAt(jump(far + 0.1), 1999)).toMatchObject({ x: 0, held: true });
  });

  it("rounds a corner and never jumps from one frame to the next", () => {
    const corner = { track: track([[0, 0, 0], [1000, 7, 0], [2000, 7, 7], [6000, 21, 7]]), deaths: [] };
    const at = playerAt(corner, 1000)!;
    expect(at.x).toBeLessThan(7);
    expect(at.y).toBeGreaterThan(0);
    expect(Math.hypot(at.x - 7, at.y)).toBeLessThan((7 * SMOOTH_MS) / 1000);
    for (let ms = 10; ms <= 6500; ms += 10) {
      const [a, b] = [playerAt(corner, ms - 10)!, playerAt(corner, ms)!];
      expect(Math.hypot(b.x - a.x, b.y - a.y)).toBeLessThan(0.08); // 7 yd/s is 0.07 yd in 10 ms
    }
  });

  it("holds after the last sample", () => {
    expect(playerAt(unit, 6000)).toMatchObject({ x: 30, y: 30, ageMs: 1000, held: true });
  });

  it("never interpolates across a change of floor", () => {
    const u = { track: track([[0, 0, 0, 1], [500, 10, 10, 2]]), deaths: [] };
    expect(playerAt(u, 250)).toMatchObject({ x: 0, y: 0, uimapId: 1, held: true });
  });

  it("holds a dead player at the last sample before the death", () => {
    const u = { track: track([[0, 0, 0], [1000, 10, 0], [1400, 20, 0]]), deaths: [1200] };
    // Until the death they stay where they were last seen: the next sample is from after it.
    expect(playerAt(u, 1100)).toMatchObject({ dead: false, x: 10 });
    // The 1400 sample is after the death, so the player was resurrected by then.
    expect(playerAt(u, 1300)).toMatchObject({ dead: true, x: 10, y: 0, ageMs: 300 });
    expect(playerAt(u, 1500)).toMatchObject({ dead: false, x: 20 });
  });
});

describe("deathAt", () => {
  it("is the latest death with no sample after it", () => {
    const u = { track: track([[0, 0, 0], [900, 0, 0]]), deaths: [500, 1000] };
    expect(deathAt(u, 400)).toBeNull();
    expect(deathAt(u, 600)).toBe(500);
    expect(deathAt(u, 950)).toBeNull();
    expect(deathAt(u, 1200)).toBe(1000);
  });
});

describe("playersAlive", () => {
  it("counts every player from the start, before the log has placed them, and not the NPCs", () => {
    const units = [
      { kind: "player" as const, track: track([[300, 0, 0], [900, 1, 1]]), deaths: [900] },
      { kind: "player" as const, track: track([[1200, 0, 0]]), deaths: [] },
      { kind: "npc" as const, track: track([[0, 0, 0]]), deaths: [] },
    ];
    expect(playersAlive(units, 0)).toEqual({ alive: 2, players: 2 });
    expect(playersAlive(units, 1000)).toEqual({ alive: 1, players: 2 });
  });
});

describe("lastDeathMs", () => {
  it("is the latest death of anyone at or before the moment, and 0 before the first", () => {
    const units = [{ deaths: [1013, 9000] }, { deaths: [5007] }, { deaths: [] }];
    expect([1012, 1013, 5006, 5007, 20_000].map((ms) => lastDeathMs(units, ms))).toEqual([0, 1013, 1013, 5007, 9000]);
  });
});

describe("npcAt", () => {
  const t = track([[1000, 5, 5], [9000, 50, 50]]);
  const npc = (deaths: number[] = []) => ({ track: t, deaths });
  it("moves an NPC across a gap longer than MAX_GAP_MS, with its sample's age", () => {
    expect(npcAt(npc(), 500)).toBeNull();
    const at = npcAt(npc(), 5000)!;
    expect(at).toMatchObject({ ageMs: 4000, held: true, state: "stale" });
    expect([at.x, at.y]).toEqual([expect.closeTo(27.5), expect.closeTo(27.5)]);
    expect(npcAt(npc(), 9000)).toMatchObject({ x: 50, ageMs: 0, held: false, state: "fresh" });
  });
  it("moves an NPC between samples at most MAX_GAP_MS apart on one floor", () => {
    const dense = { track: track([[1000, 0, 0], [1000 + MAX_GAP_MS, 30, 60]]), deaths: [] };
    const mid = npcAt(dense, 1000 + MAX_GAP_MS / 3);
    expect(mid).toMatchObject({ ageMs: 0, held: false, dead: false, state: "fresh", deathMs: null });
    expect(mid!.x).toBeCloseTo(10);
    expect(mid!.y).toBeCloseTo(20);
    const tooFar = { track: track([[1000, 0, 0], [1001 + MAX_GAP_MS, 30, 60]]), deaths: [] };
    expect(npcAt(tooFar, 1500)).toMatchObject({ x: 0, y: 0, ageMs: 500, held: true }); // 67 yd in 1.5 s: a teleport
    const otherFloor = { track: track([[1000, 0, 0, 1], [1500, 30, 60, 2]]), deaths: [] };
    expect(npcAt(otherFloor, 1250)).toMatchObject({ x: 0, y: 0, uimapId: 1, held: true });
  });
  it("stops moving an NPC at its death, even between close samples", () => {
    const dense = { track: track([[1000, 0, 0], [2000, 30, 60]]), deaths: [1500] };
    expect(npcAt(dense, 1750)).toMatchObject({ x: 0, y: 0, dead: true, state: "dead", deathMs: 1500 });
  });
  it("is fresh, then stale past NPC_FRESH_MS, then gone past NPC_STALE_CUTOFF_MS", () => {
    expect(npcAt(npc(), 1000 + NPC_FRESH_MS)?.state).toBe("fresh");
    expect(npcAt(npc(), 1001 + NPC_FRESH_MS)?.state).toBe("stale");
    expect(npcAt(npc(), 9000 + NPC_STALE_CUTOFF_MS)?.state).toBe("stale");
    expect(npcAt(npc(), 9001 + NPC_STALE_CUTOFF_MS)).toBeNull();
  });
  it("is gone NPC_GONE_LINGER_MS after it was last heard of, when it left without dying", () => {
    const left = { ...npc(), goneMs: 10_000 };
    expect(npcAt(left, 10_000 + NPC_GONE_LINGER_MS)).toMatchObject({ x: 50, state: "fresh" });
    expect(npcAt(left, 10_001 + NPC_GONE_LINGER_MS)).toBeNull();
  });
  it("is dead at its last sample at or before the death, then gone NPC_DEAD_LINGER_MS after it", () => {
    const dead = npcAt(npc([4000]), 6000);
    expect(dead).toMatchObject({ x: 5, y: 5, dead: true, state: "dead", deathMs: 4000 });
    expect(npcAt(npc([4000]), 3999)?.state).toBe("fresh"); // not dead before the death
    expect(npcAt(npc([4000]), 4000 + NPC_DEAD_LINGER_MS)?.state).toBe("dead");
    expect(npcAt(npc([4000]), 4001 + NPC_DEAD_LINGER_MS)).toBeNull();
  });
  it("lives again when sampled after a death, and a death before any sample draws nothing", () => {
    expect(npcAt(npc([4000]), 9500)).toMatchObject({ x: 50, state: "fresh", dead: false });
    expect(npcAt(npc([500]), 600)).toBeNull();
  });
});

describe("npcMarks", () => {
  const u = (key: string, name: string, first: number, opts: { boss?: boolean; instance?: number | null; kind?: "npc" | "player" } = {}) => ({
    key,
    kind: opts.kind ?? ("npc" as const),
    name,
    instance: opts.instance ?? null,
    boss: opts.boss ?? false,
    track: track([[first, 0, 0]]),
  });
  it("numbers adds within their name by first appearance, gives each name its own shape, and leaves the boss alone", () => {
    const marks = npcMarks([
      u("10", "Boss", 0, { boss: true }),
      u("11:2", "Coil", 500, { instance: 2 }),
      u("11:1", "Coil", 500, { instance: 1 }),
      u("12", "Spitter", 300),
      u("11:3", "Coil", 100, { instance: 3 }),
      u("1", "Ann", 0, { kind: "player" }),
    ]);
    expect(marks.get("10")).toEqual({ boss: true, number: null, shape: null, accent: null });
    expect(marks.get("11:3")).toEqual({ boss: false, number: 1, shape: "diamond", accent: "warn" });
    expect(marks.get("11:1")).toMatchObject({ number: 2, shape: "diamond" });
    expect(marks.get("11:2")).toMatchObject({ number: 3, shape: "diamond" });
    expect(marks.get("12")).toEqual({ boss: false, number: 1, shape: "triangle", accent: "info" });
    expect(marks.has("1")).toBe(false);
  });
  it("cycles the shapes past four names, so two names never share a shape and an accent before then", () => {
    const marks = npcMarks(["A", "B", "C", "D", "E"].map((n, i) => u(n, n, i)));
    expect(["A", "B", "C", "D", "E"].map((k) => marks.get(k)!.shape)).toEqual(["diamond", "triangle", "square", "hexagon", "diamond"]);
  });
});

describe("healthAt", () => {
  it("is the latest value at or before", () => {
    const u = { health: { t_ms: [0, 1000], pct: [100, 40] } };
    expect(healthAt(u, 999)).toBe(100);
    expect(healthAt(u, 1000)).toBe(40);
    expect(healthAt({ health: { t_ms: [], pct: [] } }, 10)).toBeNull();
  });
});

describe("trailAt", () => {
  it("keeps the last 5 s and breaks at gaps and other floors", () => {
    const t = track([[0, 0, 0], [1000, 1, 0], [2000, 2, 0], [4000, 3, 0], [4200, 4, 0], [4400, 5, 0, 2], [6500, 6, 0]]);
    const now = playerAt({ track: t, deaths: [] }, 6500);
    const runs = trailAt(t, 6500, 1, now);
    // From 1500: [2000] alone before the 2 s gap, then 4000 and 4200; 4400 is on floor 2; 6500 is after a gap.
    expect(runs).toEqual([[[3, 0], [4, 0]]]);
  });
  it("is empty before the first sample", () => {
    expect(trailAt(track([[100, 0, 0]]), 50, 1, null)).toEqual([]);
  });
});

describe("floorAt", () => {
  it("draws the floor most players are on at the playhead", () => {
    const units = [
      { kind: "player" as const, track: track([[0, 0, 0, 1], [1000, 0, 0, 2]]) },
      { kind: "player" as const, track: track([[0, 0, 0, 1], [1000, 0, 0, 2]]) },
      { kind: "player" as const, track: track([[0, 0, 0, 1]]) },
      { kind: "npc" as const, track: track([[0, 0, 0, 3], [1, 0, 0, 3], [2, 0, 0, 3]]) },
    ];
    expect(floorAt(units, 500)).toBe(1);
    expect(floorAt(units, 1500)).toBe(2);
  });
  it("uses the first sample's floor before any player sample, and null without samples", () => {
    expect(floorAt([{ kind: "npc", track: track([[10, 0, 0, 7]]) }], 0)).toBe(7);
    expect(floorAt([], 0)).toBeNull();
  });
});

describe("buildUnits", () => {
  const data: PullPositionsData = {
    pull_key: "X:1",
    positions_hash: "h",
    uimap_ids: [1],
    actors: [
      { id: 2, instance: null, name: "Zed", kind: "player", class_name: "Mage", boss: false },
      { id: 1, instance: null, name: "Ann", kind: "player", class_name: "Priest", role: "healer", boss: false },
      { id: 9, instance: 2, name: "Add", kind: "npc", class_name: null, boss: false, death_ms: [], gone_ms: 700 },
      { id: 9, instance: 1, name: "Add", kind: "npc", class_name: null, boss: false, death_ms: [900, 300] },
    ],
    tracks: [
      { actor_id: 2, instance: null, t_ms: [0, 100], x: [1, 2], y: [1, 2], uimap_id: [0, 1] },
      { actor_id: 1, instance: null, t_ms: [0], x: [1], y: [1], uimap_id: [1] },
      { actor_id: 9, instance: 2, t_ms: [0], x: [1], y: [1], uimap_id: [1] },
      { actor_id: 9, instance: 1, t_ms: [0], x: [1], y: [1], uimap_id: [1] },
    ],
    health: [{ actor_id: 1, instance: null, t_ms: [0], pct: [80] }],
    debuffs: [],
  };
  it("orders players then NPCs, drops UiMap 0 and attaches health and deaths", () => {
    const units = buildUnits(data, [{ name: "Ann", t_ms: 500 }]);
    expect(units.map((u) => u.key)).toEqual(["1", "2", "9:1", "9:2"]);
    expect(units[1]!.track.t_ms).toEqual([100]);
    expect(units[0]!.health.pct).toEqual([80]);
    expect(units[0]!.deaths).toEqual([500]);
    expect(units[2]!.deaths).toEqual([300, 900]); // an NPC's from the route, sorted
    expect(units[3]!.deaths).toEqual([]);
    expect(units.map((u) => u.goneMs)).toEqual([null, null, null, 700]);
    expect(units.map((u) => u.boss)).toEqual([false, false, false, false]);
  });

  it("carries a player's role from the route, none without one", () => {
    const units = buildUnits(data);
    expect(units.map((u) => u.role)).toEqual(["healer", null, null, null]);
  });
});

describe("roles", () => {
  it("draws tanks as the shield, healers as the cross, everyone else as a dot, and names every role", () => {
    expect([roleShape("tank"), roleShape("healer"), roleShape("damage"), roleShape(null), roleShape(undefined)]).toEqual([
      "shield",
      "cross",
      "dot",
      "dot",
      "dot",
    ]);
    expect([roleName("tank"), roleName("healer"), roleName("damage"), roleName(null)]).toEqual(["Tank", "Healer", "Damage", null]);
  });
});
