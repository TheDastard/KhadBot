import { describe, expect, it } from "vitest";

import {
  artRect,
  artUv,
  clampView,
  floorSource,
  gridStepYd,
  makeView,
  samplesBounds,
  scaleBarYd,
  zoomAt,
  type Bounds,
  type FloorArt,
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

describe("floor art", () => {
  const art: FloorArt = {
    uimap_id: 7,
    name: "Floor",
    bounds: { min_x: 0, min_y: 0, max_x: 100, max_y: 200 },
    minimap_url: null,
    world_map_url: "/art/w.png",
  };
  it("places a world point on the cropped image", () => {
    expect(artUv(art.bounds, 100, 200)).toEqual([0, 0]);
    expect(artUv(art.bounds, 0, 0)).toEqual([1, 1]);
    expect(artUv(art.bounds, 25, 150)).toEqual([0.25, 0.75]);
  });
  it("covers the image's bounds on the canvas", () => {
    expect(artRect(art.bounds, makeView(bounds, 400, 400))).toEqual({ x: 0, y: 100, w: 400, h: 200 });
  });
  it("prefers the minimap, then the world map, then a grid", () => {
    expect(floorSource(null, 7)).toEqual({ kind: "grid" });
    const list = (floor: FloorArt) => ({ floors: [floor], arenas: [], attribution: "Art: the game client" });
    expect(floorSource(list(art), 8)).toEqual({ kind: "grid" });
    expect(floorSource(list(art), 7)).toMatchObject({ kind: "world-map", url: "/art/w.png" });
    expect(floorSource(list({ ...art, minimap_url: "/m.png" }), 7)).toMatchObject({ kind: "minimap", url: "/m.png" });
    expect(floorSource(list({ ...art, world_map_url: null }), 7)).toMatchObject({ kind: "not-uploaded" });
    expect(floorSource(list({ ...art, world_map_url: undefined }), 7)).toMatchObject({ kind: "not-uploaded" });
  });
});
