import { describe, expect, it } from "vitest";

import type { SceneData } from "./layer";
import { placed } from "./placed";
import { frameAt, radii, source } from "./testing/utility-test-frame";

type Spell = SceneData["placed"][number];
type Spot = Spell["spots"][number];

const spot = (o: Partial<Spot> = {}): Spot => ({
  from_ms: 1000, to_ms: 7000, at: { x: 50, y: 60, uimap_id: 1 }, found: "fitted", fit: "good", misfit_pct: 1, spread_yd: 1, ...o,
}); // prettier-ignore
const spell = (o: Partial<Spell> = {}): Spell => ({
  event_ref: "ev:1", t_ms: 1000, ability_id: 5, by: 1, end_ms: 7000, length_ms: 6000, radius_yd: 13, sizes_yd: [13],
  range_yd: 40, talents_known: false, place: "known", spots: [spot()], reached: null, ...o,
}); // prettier-ignore
const draw = (row: Spell, ms: number, reducedMotion = false) => frameAt(placed, source({ placed: [row] }), ms, { reducedMotion });
const dashed = (calls: readonly string[]) => calls.some((c) => c.startsWith("setLineDash(") && c !== "setLineDash()");

describe("placed spells", () => {
  it("ring a known spot with its size and count its time down", () => {
    const d = draw(spell(), 2500);
    expect(radii(d.calls)).toContain(13);
    expect(d.labels).toMatchObject([{ what: "S5", detail: { leftMs: 4500 }, x: 50, y: 60, gap: 13 }]);
    expect(dashed(d.calls)).toBe(false);
  });
  it("stand only for as long as the log has them", () => {
    for (const ms of [999, 7000]) expect(draw(spell(), ms).calls).toEqual([]);
  });
  it("count from the normal length, not from when it really went", () => {
    const early = spell({ end_ms: 3000, spots: [spot({ to_ms: 3000 })] });
    expect(draw(early, 2500).labels[0]!.detail).toEqual({ leftMs: 4500 });
  });
  it("show no time when the length isn't settled", () => {
    expect(draw(spell({ length_ms: null }), 2500).labels[0]!.detail).toBeNull();
  });
  it("mark a spot with an open size, with no ring", () => {
    const d = draw(spell({ radius_yd: null, sizes_yd: [13, 10] }), 2500);
    expect(radii(d.calls)).toEqual([]);
    expect(d.texts).toEqual(["S5"]);
  });
  it("leave a spell with no known spot off the floor", () => {
    expect(draw(spell({ place: "unknown", spots: [] }), 2500).prepared).toBeNull();
  });
  it("dash a loose fit, ring and mark", () => {
    const loose = spot({ fit: "loose" });
    expect(dashed(draw(spell({ spots: [loose] }), 2500).calls)).toBe(true);
    expect(dashed(draw(spell({ radius_yd: null, spots: [loose] }), 2500).calls)).toBe(true);
  });
  it("follow a moved totem to its second spot", () => {
    const moved = spell({ spots: [spot({ to_ms: 3000 }), spot({ from_ms: 3000, at: { x: 90, y: 60, uimap_id: 1 } })] });
    expect(draw(moved, 2999).labels).toMatchObject([{ x: 50 }]);
    expect(draw(moved, 3000).labels).toMatchObject([{ x: 90 }]);
  });
  it("fade one that is over at once, and hold it still when motion is off", () => {
    const instant = spell({ end_ms: null, length_ms: null, spots: [spot({ to_ms: null, found: "caster", fit: null })] });
    expect(draw(instant, 2000).labels[0]!.alpha).toBeCloseTo(0.6);
    expect(draw(instant, 2000, true).labels[0]!.alpha).toBe(1);
    expect(draw(instant, 3500).calls).toEqual([]);
  });
  it("ripples as it goes down, but not when motion is off", () => {
    expect(radii(draw(spell(), 1100).calls).length).toBe(radii(draw(spell(), 1100, true).calls).length + 1);
  });
});
