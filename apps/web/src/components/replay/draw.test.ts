import { describe, expect, it } from "vitest";

import { buildFrame, hitTest, initials, INITIALS_ZOOM, playerLabel, type Placed } from "./draw";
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
  it("finds an enemy cast on its ring, which grows with its age, unless the layer is off", () => {
    const cast: ActiveMark = {
      mark: { id: "c", kind: "cast", tMs: 0, place: { x: 50, y: 80, uimap_id: 1, sample_age_ms: 0 }, ref: "mech:X:1:bolt", label: "Bolt" },
      ageMs: 0,
      opacity: 1,
    };
    // World (50, 80) is at (80, 200); the ring starts 22 px out and is 39.6 px out at 2 s.
    expect(at([cast], 102, 200)).toMatchObject({ kind: "mark", mark: { kind: "cast", ref: "mech:X:1:bolt" } });
    expect(at([{ ...cast, ageMs: 2000 }], 120, 200)).toMatchObject({ kind: "mark" });
    expect(hitTest({ view, frame, marks: [{ ...cast, ageMs: 2000 }], layers: DEFAULT_LAYERS, floor: 1, reducedMotion: true }, 120, 200)).toBeNull();
    expect(hitTest({ view, frame, marks: [cast], layers: { ...DEFAULT_LAYERS, casts: false }, floor: 1 }, 102, 200)).toBeNull();
  });
  it("finds an NPC last", () => {
    expect(at([], 360, 360)).toMatchObject({ kind: "npc" });
  });
});

describe("player labels", () => {
  const placed = (name: string, dead = false) =>
    ({ unit: { ...unit("1", "player", 0, 0), name }, at: { x: 0, y: 0, uimapId: 1, ageMs: 0, held: false, dead } }) as Pick<Placed, "unit" | "at">;
  const opts = { layers: DEFAULT_LAYERS, followKey: null, keeps: null, zoom: 1, linkedKey: null };
  it("writes nothing at the default zoom, and the first two letters in class colour when zoomed in", () => {
    expect(playerLabel(placed("Tankyboi"), opts)).toBeNull();
    expect(playerLabel(placed("Tankyboi"), { ...opts, zoom: INITIALS_ZOOM })).toEqual({ text: "Ta", tone: "class" });
    expect(INITIALS_ZOOM).toBe(2);
    expect(initials(" Ælfric")).toBe("Æl");
    expect(initials("Q")).toBe("Q");
  });
  it("keeps the full name for the names layer, the followed, the linked, the kept and the dead", () => {
    const zoomed = { ...opts, zoom: 3 };
    expect(playerLabel(placed("Healz"), { ...zoomed, layers: { ...DEFAULT_LAYERS, names: true } })).toEqual({ text: "Healz", tone: "ink" });
    expect(playerLabel(placed("Healz"), { ...zoomed, followKey: "1" })).toEqual({ text: "Healz", tone: "ink" });
    expect(playerLabel(placed("Healz"), { ...opts, linkedKey: "1" })).toEqual({ text: "Healz", tone: "ink" });
    expect(playerLabel(placed("Healz"), { ...zoomed, keeps: new Set(["1"]) })).toEqual({ text: "Healz", tone: "ink" });
    expect(playerLabel(placed("Healz", true), zoomed)).toEqual({ text: "Healz · dead", tone: "mut" });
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
