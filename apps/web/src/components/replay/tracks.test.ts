import { describe, expect, it } from "vitest";

import {
  buildUnits,
  deathAt,
  floorAt,
  healthAt,
  indexAtOrBefore,
  npcAt,
  npcOpacity,
  playerAt,
  roleName,
  roleShape,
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
});

describe("playerAt", () => {
  const unit = { track: track([[1000, 0, 0], [2000, 10, 20], [5000, 30, 30]]), deaths: [] as number[] };

  it("is nowhere before the first sample", () => {
    expect(playerAt(unit, 999)).toBeNull();
  });

  it("sits on a sample exactly", () => {
    expect(playerAt(unit, 2000)).toMatchObject({ x: 10, y: 20, ageMs: 0, held: false, dead: false });
  });

  it("interpolates linearly between samples at most 1.5 s apart", () => {
    expect(playerAt(unit, 1500)).toMatchObject({ x: 5, y: 10, ageMs: 0, held: false });
  });

  it("holds at the last sample across a longer gap and says how old it is", () => {
    expect(playerAt(unit, 3500)).toMatchObject({ x: 10, y: 20, ageMs: 1500, held: true });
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
    expect(playerAt(u, 1100)).toMatchObject({ dead: false, x: 12.5 });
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

describe("npcAt and npcOpacity", () => {
  const t = track([[1000, 5, 5], [9000, 50, 50]]);
  it("never interpolates an NPC", () => {
    expect(npcAt(t, 500)).toBeNull();
    expect(npcAt(t, 5000)).toMatchObject({ x: 5, y: 5, ageMs: 4000, held: true });
    expect(npcAt(t, 9000)).toMatchObject({ x: 50, ageMs: 0, held: false });
  });
  it("fades past 3 s down to a floor, but not under reduced motion", () => {
    expect(npcOpacity(3000)).toBe(1);
    expect(npcOpacity(8000)).toBeCloseTo(0.65);
    expect(npcOpacity(60_000)).toBeCloseTo(0.3);
    expect(npcOpacity(60_000, true)).toBe(1);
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
      { id: 9, instance: 2, name: "Add", kind: "npc", class_name: null, boss: false },
      { id: 9, instance: 1, name: "Add", kind: "npc", class_name: null, boss: false },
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
    expect(units[2]!.deaths).toEqual([]);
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
