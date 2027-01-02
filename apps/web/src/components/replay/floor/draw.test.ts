import { describe, expect, it } from "vitest";

import { ADD_PORTRAIT_R, BOSS_PORTRAIT_R, buildFrame, DOT_R, drawScene, hitTest, initials, INITIALS_ZOOM, npcNameLabels, npcRadius, playerLabel, RING_R, type Palette, type Placed, type SceneOptions } from "./draw";
import { makeView } from "../floor-geometry";
import { describeNpcStates } from "./stage";
import type { ActiveMark } from "../moments/marks";
import type { NpcPortrait } from "./portraits";
import { DEFAULT_LAYERS, parseLayers, serializeLayers } from "../settings";
import type { Unit } from "../tracks";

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

const portrait = (radiusYd?: number): NpcPortrait => ({ image: {} as HTMLImageElement, radiusYd });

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

describe("NPC states in the frame", () => {
  it("leaves out an NPC past its stale cutoff or after its death, and counts fresh, stale and dead", () => {
    const npc = (key: string, t: number, deaths: number[] = []): Unit => ({ ...unit(key, "npc", 10, 10), track: { t_ms: [t], x: [10], y: [10], uimap_id: [1] }, deaths });
    const frame = buildFrame([npc("5", 29_000), npc("6", 21_000), npc("7", 29_000, [29_500]), npc("8", 0, [1000]), npc("9", 0)], 30_000, 1, view, true);
    expect(frame.npcs.map((n) => [n.unit.key, n.at.state])).toEqual([
      ["5", "fresh"],
      ["6", "stale"],
      ["7", "dead"],
    ]);
    expect(describeNpcStates(frame)).toBe("fresh:1 stale:1 dead:1");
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

describe("NPC name labels", () => {
  it("names each pack once, on its freshest living unit, with the living count", () => {
    const n = (key: string, name: string, ageMs: number, dead = false, boss = false) =>
      ({ unit: { ...unit(key, "npc", 0, 0), name, boss }, at: { x: 0, y: 0, uimapId: 1, ageMs, held: ageMs > 0, dead }, sx: 0, sy: 0, health: null }) as Placed;
    const labels = npcNameLabels([
      n("1", "Coil", 500),
      n("2", "Coil", 0),
      n("3", "Coil", 0, true),
      n("4", "Spitter", 100),
      n("5", "Boss", 0, false, true),
      n("6", "Gone", 0, true),
    ]);
    expect(Object.fromEntries(labels)).toEqual({ "2": "Coil ×2", "4": "Spitter", "5": "Boss" });
  });
});

describe("hitTest on the boss", () => {
  it("uses the boss's larger disc", () => {
    const boss: Unit = { ...unit("9", "npc", 50, 90), boss: true };
    const frame = buildFrame([boss], 100, 1, view, true);
    // World (50, 90) is at (40, 200); 16 px off is inside the boss's disc and outside an add's.
    expect(hitTest({ view, frame, marks: [], layers: DEFAULT_LAYERS, floor: 1 }, 40, 216)).toMatchObject({ kind: "npc" });
    const add = buildFrame([unit("9", "npc", 50, 90)], 100, 1, view, true);
    expect(hitTest({ view, frame: add, marks: [], layers: DEFAULT_LAYERS, floor: 1 }, 40, 216)).toBeNull();
  });
});

describe("hitTest on a portrait", () => {
  it("uses the portrait's larger disc, and only for the NPC that has one", () => {
    const frame = buildFrame([unit("9", "npc", 50, 90)], 100, 1, view, true);
    const at = (npcPortraits?: ReadonlyMap<string, NpcPortrait>) =>
      hitTest({ view, frame, marks: [], layers: DEFAULT_LAYERS, floor: 1, ...(npcPortraits ? { npcPortraits } : {}) }, 40, 215);
    expect(at()).toBeNull();
    expect(at(new Map([["9", portrait()]]))).toMatchObject({ kind: "npc" });
    expect(at(new Map([["8", portrait()]]))).toBeNull();
  });
});

describe("npcRadius", () => {
  const placed = (boss: boolean) => buildFrame([{ ...unit("9", "npc", 50, 50), boss }], 100, 1, view, true).npcs[0]!;
  const radius = (boss: boolean, radiusYd?: number, zoom = 1) =>
    npcRadius(placed(boss), {
      view: makeView({ minX: 0, maxX: 100, minY: 0, maxY: 100 }, 400, 400, { zoom, panX: 0, panY: 0 }),
      zoom,
      npcPortraits: new Map([["9", portrait(radiusYd)]]),
    });

  it("is the creature's real radius on the floor, between the smallest and largest disc", () => {
    expect(radius(true, 7)).toBe(28); // 4 px a yard
    expect(radius(true, 1.5)).toBe(BOSS_PORTRAIT_R.min);
    expect(radius(true, 28)).toBe(BOSS_PORTRAIT_R.max);
    expect(radius(false, 4)).toBe(16);
    expect(radius(false, 28)).toBe(ADD_PORTRAIT_R.max);
  });

  it("keeps the smallest disc when the game gives no size", () => {
    expect(radius(true)).toBe(BOSS_PORTRAIT_R.min);
    expect(radius(false, undefined, 4)).toBe(ADD_PORTRAIT_R.min);
  });

  it("grows with the zoom, its cap too", () => {
    expect(radius(true, 7, 2)).toBe(56);
    expect(radius(true, 28, 2)).toBe(BOSS_PORTRAIT_R.max * 2);
    expect(radius(true, 1.5, 2)).toBe(BOSS_PORTRAIT_R.min);
  });
});

describe("the order players and NPCs are drawn in", () => {
  /** The radius of every circle drawn, in order, for one player standing on a boss. */
  const circles = (o: Partial<SceneOptions> = {}, dead = false) => {
    const drawn: number[] = [];
    const ctx = new Proxy({} as Record<string, unknown>, {
      get: (own, key) => own[key as string] ?? (key === "arc" ? (_x: number, _y: number, r: number) => drawn.push(r) : () => undefined),
    }) as unknown as CanvasRenderingContext2D;
    const boss = { ...unit("9", "npc", 50, 50), boss: true, deaths: dead ? [50] : [] };
    const palette = { cls: {} } as Palette;
    drawScene(ctx, {
      view, floor: 1, frame: buildFrame([unit("1", "player", 50, 50), boss], 100, 1, view, true), marks: [], layers: DEFAULT_LAYERS,
      followKey: null, reducedMotion: false, palette, hoverKey: null, npcPortraits: new Map([["9", portrait()]]), ...o,
    });
    return drawn;
  };
  const ring = [RING_R, RING_R]; // the track, and the health on it
  const disc = BOSS_PORTRAIT_R.min;

  it("puts a boss over a player's health ring and under their dot", () => {
    expect(circles()).toEqual([...ring, disc, DOT_R]);
  });

  it("draws a player being looked at whole, on top", () => {
    const whole = [disc, ...ring, DOT_R];
    expect(circles({ followKey: "1" }).slice(0, 4)).toEqual(whole);
    expect(circles({ linkedKey: "1" }).slice(0, 4)).toEqual(whole);
    expect(circles({ keeps: new Set(["1"]) })).toEqual(whole);
  });

  it("puts a dead boss under everyone", () => {
    expect(circles({}, true)).toEqual([disc, ...ring, DOT_R]);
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
