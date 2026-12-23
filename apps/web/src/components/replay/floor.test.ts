import { describe, expect, it } from "vitest";

import {
  artRect,
  artUv,
  clampView,
  cropBounds,
  floorSources,
  phaseIdAt,
  usableSource,
  gridStepYd,
  makeView,
  samplesBounds,
  scaleBarYd,
  zoomAt,
  type Bounds,
  type ArenaArt,
  type ArenaList,
  type ArenaMoment,
} from "./floor";

const bounds: Bounds = { minX: 0, maxX: 100, minY: 0, maxY: 200 };

describe("samplesBounds", () => {
  const tracks = [
    { x: [10, 20, 999], y: [100, 150, 999], uimap_id: [1, 1, 2] },
    { x: [15], y: [120], uimap_id: [1] },
  ];
  it("crops to the floor's own samples plus the margin, and at least the least span", () => {
    expect(samplesBounds(tracks, 1, 10, 0)).toEqual({ minX: 0, maxX: 30, minY: 90, maxY: 160 });
    // 10 yd of samples across X with no margin grows evenly to 40.
    expect(samplesBounds(tracks, 1, 0, 40)).toEqual({ minX: -5, maxX: 35, minY: 100, maxY: 150 });
  });
  it("is null for a floor with no samples", () => {
    expect(samplesBounds(tracks, 3)).toBeNull();
  });
});

describe("cropBounds", () => {
  const unit = (kind: "player" | "npc", t: number[], x: number[], map = t.map(() => 1)) => ({
    kind,
    track: { t_ms: t, x, y: x.map(() => 0), uimap_id: map },
  });
  it("is where the players stood between two times, from the sample they move from", () => {
    const moving = unit("player", [0, 9_500, 12_000, 30_000], [900, 0, 50, 900]);
    const box = cropBounds([moving, unit("npc", [11_000], [500])], 1, [10_000, 15_000])!;
    expect([box.minX, box.maxX]).toEqual([-6, 56]);
  });
  it("ignores players with no sample in it, and is null when none has one on the floor", () => {
    const dead = unit("player", [1_000], [400]);
    const alive = unit("player", [10_000], [0]);
    const box = cropBounds([dead, alive], 1, [10_000, 15_000])!;
    expect([box.minX, box.maxX]).toEqual([-15, 15]);
    expect(cropBounds([dead], 1, [10_000, 15_000])).toBeNull();
    expect(cropBounds([alive], 2, [10_000, 15_000])).toBeNull();
  });
});

describe("makeView", () => {
  it("puts north up and west left, at one scale both ways", () => {
    const v = makeView(bounds, 400, 400);
    expect(v.pxPerYd).toBe(2);
    // The box's north-west corner (max X, max Y) is the top left; its south-east corner the bottom right.
    expect(v.toScreen(100, 200)).toEqual([0, 100]);
    expect(v.toScreen(0, 0)).toEqual([400, 300]);
    expect(v.toScreen(50, 100)).toEqual([200, 200]);
  });
  it("round-trips through toWorld at any zoom and pan", () => {
    const v = makeView(bounds, 640, 360, { zoom: 2.5, panX: 30, panY: -12 });
    const [sx, sy] = v.toScreen(42, 77);
    const [x, y] = v.toWorld(sx, sy);
    expect(x).toBeCloseTo(42);
    expect(y).toBeCloseTo(77);
  });
});

describe("zoom and pan", () => {
  it("keeps the world point under the pointer while zooming, capped at 4x", () => {
    const before = makeView(bounds, 400, 400);
    const at = before.toWorld(100, 150);
    const state = zoomAt({ zoom: 1, panX: 0, panY: 0 }, 2, 100, 150, bounds, 400, 400);
    const after = makeView(bounds, 400, 400, state);
    const [sx, sy] = after.toScreen(at[0], at[1]);
    expect(sx).toBeCloseTo(100);
    expect(sy).toBeCloseTo(150);
    expect(zoomAt(state, 10, 0, 0, bounds, 400, 400).zoom).toBe(4);
    expect(zoomAt({ zoom: 1, panX: 0, panY: 0 }, 0.5, 0, 0, bounds, 400, 400)).toEqual({ zoom: 1, panX: 0, panY: 0 });
  });
  it("allows no pan at 1x and keeps the floor over the centre when zoomed", () => {
    expect(clampView({ zoom: 1, panX: 50, panY: 50 }, bounds, 400, 400)).toEqual({ zoom: 1, panX: 0, panY: 0 });
    // At 2x the box is 800 px across and 400 down: the pan stops at half of each.
    expect(clampView({ zoom: 2, panX: 5000, panY: -5000 }, bounds, 400, 400)).toEqual({ zoom: 2, panX: 400, panY: -200 });
  });
});

describe("grid and scale", () => {
  it("picks round yards", () => {
    expect(gridStepYd(10)).toBe(5);
    expect(gridStepYd(1)).toBe(50);
    expect(scaleBarYd(8)).toBe(10);
    expect(scaleBarYd(0.5, 100)).toBe(200);
  });
});

describe("arena backgrounds", () => {
  const area = { min_x: 0, min_y: 0, max_x: 100, max_y: 200 };
  const whole: ArenaArt = { encounter_id: 3492, uimap_id: 7, phases: null, bounds: area, url: "/whole.webp" };
  const broken: ArenaArt = { ...whole, phases: ["p3"], url: "/broken.webp" };
  const list = (...arenas: ArenaArt[]): ArenaList => ({ arenas, attribution: "Art: the game client" });
  const boss = { encounterId: 3492, phaseId: null };
  const urls = (l: ArenaList | null, uimapId: number | null, at: ArenaMoment = boss) =>
    floorSources(l, uimapId, at).map((s) => ("url" in s ? s.url : s.kind));

  it("places a world point on the image", () => {
    expect(artUv(area, 100, 200)).toEqual([0, 0]);
    expect(artUv(area, 0, 0)).toEqual([1, 1]);
    expect(artUv(area, 25, 150)).toEqual([0.25, 0.75]);
  });
  it("covers the image's bounds on the canvas", () => {
    expect(artRect(area, makeView(bounds, 400, 400))).toEqual({ x: 0, y: 100, w: 400, h: 200 });
  });

  it("draws the boss's own arena on its floor, else a grid", () => {
    expect(floorSources(list(whole), 7, boss)).toEqual([
      { kind: "arena", url: "/whole.webp", bounds: area },
      { kind: "grid" },
    ]);
    expect(urls(null, 7)).toEqual(["grid"]);
    expect(urls(list(whole), null)).toEqual(["grid"]);
    expect(urls(list(whole), 8)).toEqual(["grid"]);
    expect(urls(list(whole), 7, { encounterId: 1, phaseId: null })).toEqual(["grid"]);
    expect(urls(list(whole), 7, { encounterId: undefined, phaseId: null })).toEqual(["grid"]);
  });

  it("puts the phase's arena before the one for every other phase", () => {
    const both = list(whole, broken);
    expect(urls(both, 7)).toEqual(["/whole.webp", "grid"]);
    expect(urls(both, 7, { ...boss, phaseId: "p1" })).toEqual(["/whole.webp", "grid"]);
    expect(urls(both, 7, { ...boss, phaseId: "p3" })).toEqual(["/broken.webp", "/whole.webp", "grid"]);
  });

  it("skips an image that failed", () => {
    const sources = floorSources(list(whole, broken), 7, { ...boss, phaseId: "p3" });
    expect(usableSource(sources, () => false)).toMatchObject({ url: "/broken.webp" });
    expect(usableSource(sources, (url) => url === "/broken.webp")).toMatchObject({ url: "/whole.webp" });
    expect(usableSource(sources, () => true)).toEqual({ kind: "grid" });
  });

  it("finds the phase of a moment, the last one's end included", () => {
    const phases = [{ id: "p1", start_ms: 0 }, { id: "p3", start_ms: 5000 }];
    expect([-1, 0, 4999, 5000, 9e9].map((ms) => phaseIdAt(phases, ms))).toEqual([null, "p1", "p1", "p3", "p3"]);
  });
});
