import { describe, expect, it } from "vitest";

import { buildFrame, hitTest } from "../floor/draw";
import { makeView } from "../floor-geometry";
import { overlaps, type Box } from "../labels";
import type { ActiveMark } from "../moments/marks";
import { DEFAULT_LAYERS } from "../settings";

import { casts, KICKED_MS } from "./casts";
import { buildOverlay } from "./index";
import { paint, source, UNITS, type Painted } from "./testing/painted-floor";
import { AFTER_FINISH_MS } from "./shared";

const cast = (more: Record<string, unknown> = {}) => ({
  event_ref: "ev:a", caster: { actor_id: 9, instance: null }, ability_id: 100, start_ms: 2000, end_ms: 5000,
  ended: "finished", length_ms: 3000, target: null, hit: [], kick: null, ...more,
}); // prettier-ignore

const at = (rows: unknown[], ms: number, more: Parameters<typeof paint>[3] = {}, frontals: Record<number, unknown> = {}) =>
  paint(casts, { casts: rows, mechanics: { frontals } }, ms, more)!;

const words = (p: Painted) => p.paints.filter((x) => x.op === "fillText").map((x) => x.text);
/** Each bar's box: the panel painted under its words. */
const bars = (p: Painted): Box[] =>
  p.paints.filter((x) => x.op === "fillRect" && x.style === "s2").map((x) => ({ x: x.at[0]![0]!, y: x.at[0]![1]!, w: x.at[0]![2]!, h: x.at[0]![3]! }));
const linesTo = (p: Painted) => p.paints.filter((x) => x.op === "stroke" && x.style === "warn" && x.r === undefined);
const rings = (p: Painted) => p.paints.filter((x) => x.op === "stroke" && x.r !== undefined && (x.style === "info" || x.style === "bad"));

describe("a cast's bar", () => {
  it("is never shown before the cast starts, and goes when it ends", () => {
    expect([0, 1999].map((ms) => bars(at([cast()], ms)))).toEqual([[], []]);
    expect(words(at([cast()], 2000))).toEqual(["Ravage", "3.0 s"]);
    expect(words(at([cast()], 3500))).toEqual(["Ravage", "1.5 s"]);
    expect(bars(at([cast()], 5000))).toEqual([]);
  });
  it("sits under its caster", () => {
    const [bar] = bars(at([cast()], 3000));
    expect(bar!.x + bar!.w / 2).toBeCloseTo(200);
    expect(bar!.y).toBeGreaterThan(200);
  });
  it("fills over the usual length, and without one says how long it has been up", () => {
    const fill = at([cast()], 3500).paints.find((x) => x.op === "fillRect" && x.style === "warn")!;
    expect(fill.at[0]![2]).toBeCloseTo(bars(at([cast()], 3500))[0]!.w / 2);
    const unknown = at([cast({ length_ms: null, ended: "caster_died" })], 3500);
    expect(words(unknown)).toEqual(["Ravage", "Up 1.5 s"]);
    expect(unknown.paints.filter((x) => x.style === "warn")).toEqual([]);
  });
  it("is dashed when the log has no ending, and not drawn when nothing says how long it ran", () => {
    const edge = (p: Painted) => p.paints.find((x) => x.op === "strokeRect")!;
    expect(edge(at([cast({ ended: "not_logged" })], 3000)).dash).not.toEqual([]);
    expect(edge(at([cast()], 3000)).dash).toEqual([]);
    expect(bars(at([cast({ ended: "not_logged", end_ms: null, length_ms: null })], 2000))).toEqual([]);
  });
  it("turns green and names the kicker from the kick on, never before", () => {
    const kicked = cast({ ended: "kicked", end_ms: 4000, length_ms: null, kick: { t_ms: 4000, player_id: 2 } });
    expect(words(at([kicked], 3999))).toEqual(["Ravage", "Up 2.0 s"]);
    const after = at([kicked], 4000);
    expect(words(after)).toEqual(["Kicked: Ravage, U2"]);
    expect(after.paints.find((x) => x.op === "strokeRect")!.style).toBe("ok");
    expect(bars(at([kicked], 4000 + KICKED_MS))).toEqual([]);
  });
  it("never overlaps another's, for two casters side by side", () => {
    const both = bars(at([cast(), cast({ event_ref: "ev:b", caster: { actor_id: 8, instance: null }, ability_id: 200 })], 3000));
    expect(both).toHaveLength(2);
    expect(overlaps(both[0]!, both[1]!)).toBe(false);
  });
  it("goes over its caster when the followed player stands where it would be", () => {
    // Player 4 is 5 yd (20 px) south of the boss.
    const [free] = bars(at([cast()], 3000));
    const [moved] = bars(at([cast()], 3000, { followKey: "4" }));
    expect(free!.y).toBeGreaterThan(200);
    expect(moved!.y + moved!.h).toBeLessThan(200);
  });
});

describe("a cast's target and hits", () => {
  const target = { actor_id: 1, instance: null };

  const ends = [[[200, 200], [200, 280]]]; // prettier-ignore
  const reticles = (p: Painted) => p.paints.filter((x) => x.op === "stroke" && x.style === "warn" && x.r !== undefined);

  it("have a dashed line and nothing else while the cast that finished runs", () => {
    const rows = [cast({ target, hit: [1] })];
    for (const ms of [2000, 3000, 4999]) {
      const p = at(rows, ms);
      expect(linesTo(p).map((x) => [x.at, x.dash.length > 0])).toEqual([[ends[0], true]]);
      expect([reticles(p), rings(p), p.labels]).toEqual([[], [], []]);
    }
    expect(linesTo(at(rows, 1999))).toEqual([]);
  });
  it("get a solid line, reticle, name and rings from the finish, for a moment", () => {
    const rows = [cast({ target, hit: [1] })];
    const p = at(rows, 5000);
    expect(linesTo(p).map((x) => [x.at, x.dash])).toEqual([[ends[0], []]]);
    expect(reticles(p)).toHaveLength(4);
    expect(rings(p).map((x) => x.style)).toEqual(["info"]);
    expect(p.labels.map((l) => l.text)).toEqual(["U1"]);
    const gone = at(rows, 5000 + AFTER_FINISH_MS);
    expect([linesTo(gone), reticles(gone), rings(gone)]).toEqual([[], [], []]);
  });
  it("leave the line to the frontals layer until the finish where the cast's aim has a preview", () => {
    const rows = [cast({ target })];
    const aim = { cast_ref: "ev:a", preview_from_ms: 2500, player_id: 1 };
    const during = (aims: unknown[]) => linesTo(paint(casts, { casts: rows, aims }, 3000)!);
    expect(during([aim])).toEqual([]);
    expect(linesTo(paint(casts, { casts: rows, aims: [aim] }, 5000)!)).toHaveLength(1);
    expect(during([{ ...aim, preview_from_ms: null }])).toHaveLength(1);
    expect(during([{ ...aim, cast_ref: "ev:other" }])).toHaveLength(1);
  });
  it("draws no line when the log names no target", () => {
    expect(linesTo(at([cast({ hit: [1] })], 3000))).toEqual([]);
    const p = at([cast({ hit: [1] })], 5000);
    expect(linesTo(p)).toEqual([]);
    expect(p.paints.filter((x) => x.style === "warn")).toEqual([]);
    expect(rings(p)).toHaveLength(1);
  });
  it("marks someone else in a frontal meant for one player, a tank excepted", () => {
    const rows = [cast({ target, hit: [1, 2, 3] })];
    const p = at(rows, 5000, {}, { 100: { meant_for: "target" } });
    expect(rings(p).map((x) => x.style)).toEqual(["info", "bad", "info"]);
    expect(p.labels.map((l) => l.text)).toContain("Hit");
    expect(rings(at(rows, 5000, {}, { 100: { meant_for: "soakers" } })).map((x) => x.style)).toEqual(["info", "info", "info"]);
    expect(rings(at(rows, 5000)).map((x) => x.style)).toEqual(["info", "info", "info"]);
    // A frontal whose finish names an NPC says nothing about which player belonged in it.
    const atAdd = [cast({ target: { actor_id: 8, instance: null }, hit: [1, 2] })];
    expect(rings(at(atAdd, 5000, {}, { 100: { meant_for: "target" } })).map((x) => x.style)).toEqual(["info", "info"]);
  });
  it("leaves a raid-wide hit to the bursts, unless it is meant to be soaked", () => {
    const rows = [cast({ hit: [1, 2, 3, 4, 5, 6, 7] })];
    expect(rings(at(rows, 5000))).toEqual([]);
    expect(rings(at(rows, 5000, {}, { 100: { meant_for: "soakers" } }))).toHaveLength(4); // the four who are placed
  });
  it("has no line or outcome for a cast that never finished", () => {
    const rows = [cast({ ended: "kicked", end_ms: 4000, target, hit: [1] })];
    for (const ms of [3000, 4000]) expect([linesTo(at(rows, ms)), rings(at(rows, ms))]).toEqual([[], []]);
  });
});

describe("a click on a failed cast, which has no ring here", () => {
  const view = makeView({ minX: 0, maxX: 100, minY: 0, maxY: 100 }, 400, 400);
  const frame = buildFrame(UNITS, 5000, 1, view, true);
  const overlay = buildOverlay(source({ casts: [cast()] }), [casts]);
  /** A failed cast whose caster stood at world (x, 50), clicked at a pixel. */
  const click = (x: number, sx: number, sy: number, layers = DEFAULT_LAYERS) => {
    const place = { x, y: 50, uimap_id: 1, sample_age_ms: 0 };
    const mark = { id: "c", kind: "cast", tMs: 5000, place, ref: "ev:a" } as unknown as ActiveMark["mark"];
    return hitTest({ view, frame, marks: [{ mark, ageMs: 0, opacity: 1 }], layers, floor: 1, overlay }, sx, sy);
  };

  it("selects it on the enemy standing there, which hovering still finds", () => {
    expect(click(50, 200, 200)).toMatchObject({ kind: "npc", mark: { id: "c" }, placed: { unit: { key: "9" } } });
  });
  it("selects it on the spot when its caster has gone", () => {
    expect(click(80, 200, 80)).toMatchObject({ kind: "mark", mark: { id: "c" } });
    expect(click(80, 240, 80)).toBeNull();
  });
  it("leaves players to be followed, and selects nothing with the casts switched off", () => {
    expect(click(30, 200, 280)).toMatchObject({ kind: "player" });
    expect(click(80, 200, 80, { ...DEFAULT_LAYERS, casts: false })).toBeNull();
  });
});

it("is left out of a pull with no casts, so the old rings stay", () => {
  expect(paint(casts, { casts: [] }, 0)).toBeNull();
});
