import { describe, expect, it } from "vitest";

import { buildFrame, hitTest } from "./draw";
import { makeView } from "./floor";
import type { ActiveMark } from "./marks";
import { DEFAULT_LAYERS, parseLayers, serializeLayers } from "./settings";
import type { Unit } from "./tracks";

const unit = (key: string, kind: "player" | "npc", x: number, y: number, map = 1): Unit => ({
  key,
  actorId: Number(key),
  instance: null,
  name: `U${key}`,
  kind,
  className: kind === "player" ? "Mage" : null,
  track: { t_ms: [0], x: [x], y: [y], uimap_id: [map] },
  health: { t_ms: [0], pct: [50] },
  deaths: [],
});

// 100 x 100 yards on a 400 px canvas: 4 px a yard, world (50, 50) at the centre.
const view = makeView({ minX: 0, maxX: 100, minY: 0, maxY: 100 }, 400, 400);
const units = [unit("1", "player", 50, 50), unit("2", "player", 50, 60), unit("3", "npc", 10, 10), unit("4", "player", 0, 0, 2)];

describe("buildFrame", () => {
  it("places the units on the drawn floor, NPCs only when asked", () => {
    const frame = buildFrame(units, 100, 1, view, true);
    expect(frame.players.map((p) => [p.unit.key, p.sx, p.sy, p.health])).toEqual([
      ["1", 200, 200, 50],
      ["2", 160, 200, 50],
    ]);
    expect(frame.npcs.map((n) => n.unit.key)).toEqual(["3"]);
    expect(buildFrame(units, 100, 1, view, false).npcs).toEqual([]);
  });
});

describe("hitTest", () => {
  const frame = buildFrame(units, 100, 1, view, true);
  const mark = (x: number, y: number): ActiveMark => ({
    mark: { id: "m", kind: "failure", tMs: 0, place: { x, y, uimap_id: 1, sample_age_ms: 0 }, ref: "mech:X:1:a", cluster: 1, label: "A" },
    ageMs: 0,
    opacity: 1,
  });
  const at = (marks: ActiveMark[], sx: number, sy: number) =>
    hitTest({ view, frame, marks, layers: DEFAULT_LAYERS, floor: 1 }, sx, sy);

  it("finds the player dot under the pointer", () => {
    expect(at([], 202, 199)).toMatchObject({ kind: "player", placed: { unit: { key: "1" } } });
    expect(at([], 300, 300)).toBeNull();
  });
  it("prefers a mark's ring, but lets the dot inside it be followed", () => {
    const m = mark(50, 50);
    expect(at([m], 213, 200)).toMatchObject({ kind: "mark", mark: { ref: "mech:X:1:a" } });
    expect(at([m], 200, 200)).toMatchObject({ kind: "player" });
  });
  it("skips hit marks while the layer is off, and marks on other floors", () => {
    const m = mark(50, 50);
    expect(hitTest({ view, frame, marks: [m], layers: { ...DEFAULT_LAYERS, hits: false }, floor: 1 }, 213, 200)).toBeNull();
    expect(at([{ ...m, mark: { ...m.mark, place: { ...m.mark.place!, uimap_id: 2 } } }], 213, 200)).toBeNull();
  });
  it("finds an NPC last", () => {
    expect(at([], 360, 360)).toMatchObject({ kind: "npc" });
  });
});

describe("layer settings", () => {
  it("round-trip and fall back to the defaults", () => {
    expect(parseLayers(serializeLayers({ ...DEFAULT_LAYERS, names: true }))).toEqual({ ...DEFAULT_LAYERS, names: true });
    expect(parseLayers("not json")).toEqual(DEFAULT_LAYERS);
    expect(parseLayers(JSON.stringify({ layers: { trails: "yes", hits: false } }))).toEqual({ ...DEFAULT_LAYERS, hits: false });
    expect(parseLayers(null)).toBe(DEFAULT_LAYERS);
  });
});
